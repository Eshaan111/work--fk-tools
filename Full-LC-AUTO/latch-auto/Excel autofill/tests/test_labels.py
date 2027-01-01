import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from openpyxl import load_workbook

from label_sizes import LabelSession,load_groups,vertical_name

FIRST='JEAHZ523EBYVRWEG';SECOND='JEAHZ523CF8YYFQS'


def make_group(root,name='001_product',pairs=None):
    folder=root/name;folder.mkdir()
    Image.new('RGB',(160,220),'blue').save(folder/'cover.png')
    rows=[{'size':size,'fsn':fsn,'url':f'https://www.flipkart.com/example/p/itmtest?pid={fsn}&swatchAttr=size',
           'cover_image':'cover.png'} for size,fsn in (pairs or [('28',FIRST),('30',SECOND)])]
    report={'source_url':rows[0]['url'],'variants':rows,'cover':{'path':'cover.png'}}
    path=folder/'sizes.json';path.write_text(json.dumps(report))
    return path


class LabelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.report=make_group(self.root)

    def test_codes_expand_to_seven_verticals_including_gb(self):
        for code,value in [('B E','BEIGE BAGGY'),('bs','BLACK STRAIGHT'),('WS','WHITE STRAIGHT'),
                           ('BB','BLACK BAGGY'),('GB','GREY BAGGY'),('WB','WHITE BAGGY'),('IB','ICE BAGGY')]:
            self.assertEqual(vertical_name(code),value)
        for invalid in ('','GR','unknown'):
            with self.assertRaises(ValueError):vertical_name(invalid)

    def test_excel_has_exactly_three_columns_and_correct_rows(self):
        session=LabelSession(self.root)
        self.assertEqual(session.save_label(session.groups[0],'WB'),2)
        book=load_workbook(session.output,read_only=True)
        self.assertEqual(book.sheetnames,['Labels'])
        self.assertEqual(list(book.active.values),[('FSN','SIZE','VERTICAL'),
            (FIRST,'28','WHITE BAGGY'),(SECOND,'30','WHITE BAGGY')])
        book.close()

    def test_resume_does_not_relabel_completed_group(self):
        session=LabelSession(self.root);session.save_label(session.groups[0],'GB')
        reopened=LabelSession(self.root)
        self.assertEqual(reopened.labels[reopened.groups[0].key],'GB')
        self.assertEqual(reopened.output,session.output)

    def test_changed_source_image_cannot_save_the_old_displayed_mapping(self):
        session=LabelSession(self.root)
        Image.new('RGB',(160,220),'red').save(session.groups[0].cover)
        with self.assertRaisesRegex(ValueError,'changed'):session.save_label(session.groups[0],'BB')
        self.assertFalse(session.output.exists())

    def test_conflicting_size_or_vertical_for_same_fsn_does_not_corrupt_export(self):
        make_group(self.root,'002_product',pairs=[('28',FIRST)])
        session=LabelSession(self.root);session.save_label(session.groups[0],'WB')
        before=session.output.read_bytes()
        with self.assertRaisesRegex(ValueError,'conflicting'):session.save_label(session.groups[1],'BB')
        self.assertEqual(session.output.read_bytes(),before)

    def test_duplicate_identical_fsn_size_vertical_is_exported_once(self):
        make_group(self.root,'002_product',pairs=[('28',FIRST)])
        session=LabelSession(self.root);session.save_label(session.groups[0],'WB')
        self.assertEqual(session.save_label(session.groups[1],'WB'),2)

    def test_missing_cover_report_is_skipped_with_explicit_issue(self):
        bad=make_group(self.root,'002_bad');(bad.parent/'cover.png').unlink()
        groups,issues=load_groups(self.root)
        self.assertEqual(len(groups),1);self.assertEqual(len(issues),1)

    def test_mismatched_stored_fsn_cannot_be_labeled(self):
        data=json.loads(self.report.read_text());data['variants'][0]['fsn']=SECOND
        self.report.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'FSN does not match'):load_groups(self.root)

    def test_unowned_existing_excel_is_not_replaced(self):
        existing=self.root/'labeled_sizes.xlsx';existing.write_bytes(b'user workbook')
        with self.assertRaises(Exception):LabelSession(self.root)
        self.assertEqual(existing.read_bytes(),b'user workbook')

    def test_external_workbook_change_is_not_overwritten(self):
        session=LabelSession(self.root);session.save_label(session.groups[0],'WB')
        session.output.write_bytes(b'new user edit')
        with self.assertRaisesRegex(ValueError,'changed outside'):session.save_label(session.groups[0],'BB')
        self.assertEqual(session.output.read_bytes(),b'new user edit')

    def test_locked_excel_does_not_advance_label_state(self):
        session=LabelSession(self.root)
        with patch('label_sizes.os.replace',side_effect=PermissionError('Excel open')):
            with self.assertRaises(PermissionError):session.save_label(session.groups[0],'BB')
        self.assertEqual(session.labels,{})

    def test_single_report_can_be_opened_directly(self):
        self.assertEqual(len(LabelSession(self.report).groups),1)


@unittest.skipUnless(os.getenv('LABEL_UI_TEST')=='1','Opt-in native labeling UI check')
class LabelUiTests(unittest.TestCase):
    def test_displays_cover_sizes_filename_and_exports_entered_code(self):
        import tkinter as tk
        from tkinter import ttk
        import label_sizes
        original=tk.Tk;checked=[];errors=[]
        with tempfile.TemporaryDirectory() as directory:
            root_path=Path(directory);success=root_path/'results'/'success';success.mkdir(parents=True)
            report_path=make_group(success);report=json.loads(report_path.read_text());report['extraction_status']='success';report_path.write_text(json.dumps(report))
            def children(widget):return [w for c in widget.winfo_children() for w in [c,*children(c)]]
            def make_root():
                root=original();root.withdraw()
                def inspect():
                    try:
                        widgets=children(root)
                        entries=[w for w in widgets if isinstance(w,ttk.Entry)]
                        self.assertEqual(len(entries),1)
                        labels=[w for w in widgets if isinstance(w,ttk.Label)]
                        text=' '.join(str(root.getvar(str(w.cget('textvariable')))) for w in labels if w.cget('textvariable'))
                        self.assertIn('28, 30',text);self.assertIn('cover.png',text)
                        self.assertTrue(any(w.cget('image') for w in labels))
                        entries[0].insert(0,'GB')
                        next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='Save vertical & next').invoke()
                        self.assertTrue((root_path/'results'/'labeled_sizes.xlsx').is_file())
                        checked.append(True)
                    except Exception as exc:errors.append(exc)
                    finally:root.destroy()
                root.after(100,inspect);return root
            with patch('label_sizes.tk.Tk',side_effect=make_root),patch('sys.argv',['label_sizes']),patch('label_sizes.ROOT',root_path),patch('tkinter.filedialog.askdirectory',side_effect=AssertionError('No folder picker allowed')),patch('label_sizes.messagebox.showinfo'):
                label_sizes.main()
        if errors:raise errors[0]
        self.assertEqual(checked,[True])
