import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from openpyxl import load_workbook

from extract_sizes import SizeVariant,process_urls,process_product
from result_store import existing_fsns,unique_variants,migrate_legacy_successes
from label_sizes import LabelSession

A='JEAHZ523EBYVRWEG';B='JEAHZ523CF8YYFQS';C='JEAHZ523T564GSBG'
def url(fsn):return f'https://www.flipkart.com/example/p/itmtest?pid={fsn}&swatchAttr=size'
def variants(pairs):return [SizeVariant(size,fsn,url(fsn)) for fsn,size in pairs]
PHOTO='<div class="OfydJ4"><img alt="Image" src="https://rukminim2.flixcart.com/image/300/300/photo.jpg"></div>'
def image_bytes():
    buffer=io.BytesIO();Image.new('RGB',(150,220),'blue').save(buffer,'JPEG');return buffer.getvalue()


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'results'

    def extract(self,urls,run='run1',pairs=None,side_effect=None):
        pairs=pairs or [(A,'28'),(B,'30')]
        with patch('extract_sizes.extract_live',return_value=(variants(pairs),PHOTO),side_effect=side_effect) as live, \
             patch('cover_image.fetch_image',return_value=image_bytes()) as fetch, \
             patch('sys.stdout',io.StringIO()),patch('sys.stderr',io.StringIO()):
            result=process_urls(urls,self.root/run)
        return result,live,fetch

    def test_duplicates_filtered_during_extraction_and_cover_downloaded_once_across_runs(self):
        first,_,fetch=self.extract([url(A),url(B)])
        self.assertEqual((first['completed'],first['failed'],first['duplicates']),(1,0,2))
        self.assertEqual(fetch.call_count,1)
        second,_,fetch=self.extract([url(A)],run='run2')
        self.assertEqual((second['completed'],second['duplicates']),(0,2))
        fetch.assert_not_called()
        self.assertEqual(len(list((self.root/'success').glob('*/sizes.json'))),1)
        self.assertEqual(existing_fsns(self.root),{A:'28',B:'30'})

    def test_partial_overlap_stores_only_new_fsns(self):
        self.extract([url(A)])
        second,_,_=self.extract([url(C)],run='run2',pairs=[(B,'30'),(C,'32')])
        self.assertEqual(second['duplicates'],1)
        newest=json.loads((self.root/second['products'][0]['sizes']).read_text())
        self.assertEqual([(v['fsn'],v['size']) for v in newest['variants']],[(C,'32')])

    def test_conflicting_size_is_failed_trace_only_and_does_not_change_registry(self):
        self.extract([url(A)])
        second,_,fetch=self.extract([url(B)],run='run2',pairs=[(B,'32')])
        self.assertEqual(second['failed'],1);fetch.assert_not_called()
        self.assertEqual(existing_fsns(self.root),{A:'28',B:'30'})
        self.assertTrue(list((self.root/'failed').rglob('error.txt')))

    def test_failed_products_keep_no_images_html_or_partial_mapping_files(self):
        def broken(folder,**kwargs):
            (folder/'page.html').write_text('<html>huge page</html>')
            (folder/'error-page.png').write_bytes(b'image')
            (folder/'sizes.json').write_text('{"variants":[]}')
            (folder/'trace.log').write_text('identify_first_cover failed')
            raise ValueError('cover unavailable')
        self.root.mkdir()
        with patch('extract_sizes.process_product',side_effect=broken),patch('sys.stdout',io.StringIO()),patch('sys.stderr',io.StringIO()):
            summary=process_urls([url(A)],self.root/'run')
        self.assertEqual(summary['failed'],1)
        self.assertTrue(list((self.root/'failed').rglob('trace.log')))
        for extension in ('*.html','*.png','sizes.json'):
            self.assertFalse(list((self.root/'failed').rglob(extension)))
        self.assertFalse(list((self.root/'.work').rglob('page.html')))

    def test_common_workbook_accumulates_multiple_extraction_runs_and_resume_skips_done(self):
        self.extract([url(A)])
        first=LabelSession(self.root);first.save_label(first.groups[0],'WB')
        before=first.output
        self.extract([url(C)],run='run2',pairs=[(C,'32')])
        second=LabelSession(self.root)
        pending=[g for g in second.groups if g.key not in second.labels]
        self.assertEqual(len(pending),1)
        second.save_label(pending[0],'GB')
        self.assertEqual(second.output,before)
        book=load_workbook(second.output,read_only=True)
        rows=list(book.active.values);book.close()
        self.assertEqual(rows[0],('FSN','SIZE','VERTICAL','TEST URL'))
        self.assertEqual([row[:3] for row in rows[1:]],[(A,'28','WHITE BAGGY'),(B,'30','WHITE BAGGY'),(C,'32','GREY BAGGY')])
        self.assertEqual(len(list(self.root.glob('*.xlsx'))),1)
        resumed=LabelSession(self.root)
        self.assertTrue(all(g.key in resumed.labels for g in resumed.groups))

    def test_only_published_successes_are_in_default_labeling_queue(self):
        self.extract([url(A)])
        failed=self.root/'failed'/'run2'/'bad';failed.mkdir(parents=True)
        (failed/'sizes.json').write_text('{"variants":[]}')
        session=LabelSession(self.root)
        self.assertEqual(len(session.groups),1)
        self.assertIn('success',session.groups[0].report.parts)

    def test_common_excel_also_protects_against_duplicate_extraction(self):
        self.extract([url(A)])
        session=LabelSession(self.root);session.save_label(session.groups[0],'BB')
        # Simulate archiving old success folders while retaining the common Excel.
        for report in (self.root/'success').glob('*/sizes.json'):report.unlink()
        self.assertEqual(existing_fsns(self.root),{A:'28',B:'30'})
        _,_,fetch=self.extract([url(A)],run='run2');fetch.assert_not_called()

    def test_legacy_migration_accepts_only_completed_records_with_cover(self):
        self.root.mkdir(parents=True);old=self.root/'oldrun';old.mkdir()
        good=old/'001_good';good.mkdir();(good/'cover.jpg').write_bytes(image_bytes())
        report={'variants':[{'fsn':A,'size':'28','url':url(A),'cover_image':'cover.jpg'}]}
        (good/'sizes.json').write_text(json.dumps(report))
        bad=old/'002_failed';bad.mkdir();(bad/'cover.jpg').write_bytes(image_bytes())
        report['variants'][0]['fsn']=B
        (bad/'sizes.json').write_text(json.dumps(report))
        (old/'batch-summary.json').write_text(json.dumps({'products':[
            {'state':'completed','folder':'001_good','sizes':'001_good/sizes.json'},
            {'state':'failed','folder':'002_failed','sizes':'002_failed/sizes.json'}]}))
        migrate_legacy_successes(self.root);migrate_legacy_successes(self.root)
        self.assertEqual(existing_fsns(self.root),{A:'28'})
        self.assertEqual(len(list((self.root/'success').glob('*/sizes.json'))),1)
        self.assertTrue((good/'sizes.json').is_file())

    def test_legacy_per_fsn_image_copies_are_collapsed_into_one_original_cover(self):
        old=self.root/'oldrun';group=old/'product';group.mkdir(parents=True)
        raw=image_bytes();(group/'cover.jpg').write_bytes(raw)
        rows=[]
        for fsn,size in [(A,'28'),(B,'30')]:
            name=f'{fsn}.jpg';(group/name).write_bytes(raw)
            rows.append({'fsn':fsn,'size':size,'url':url(fsn),'cover_image':name})
        (group/'sizes.json').write_text(json.dumps({'variants':rows,'cover':{'path':'cover.jpg'}}))
        (old/'batch-summary.json').write_text(json.dumps({'products':[{'state':'completed','folder':'product','sizes':'product/sizes.json'}]}))
        migrate_legacy_successes(self.root)
        report_path=next((self.root/'success').glob('*/sizes.json'))
        report=json.loads(report_path.read_text())
        self.assertEqual({v['cover_image'] for v in report['variants']},{'cover.jpg'})
        self.assertEqual(len(list(report_path.parent.glob('*.jpg'))),1)
