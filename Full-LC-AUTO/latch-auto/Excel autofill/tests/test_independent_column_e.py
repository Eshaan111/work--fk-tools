from copy import copy
from pathlib import Path
import tempfile
import unittest

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font,PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from excel_schema import check_headers
from label_sizes import LabelSession
from result_store import existing_fsns
from test_labels import make_group,FIRST,SECOND


def snapshot_e(path):
    book=load_workbook(path,data_only=False);sheet=book['Labels']
    try:
        return {'cells':[(cell.coordinate,cell.value,copy(cell._style),
                          cell.comment.text if cell.comment else None,
                          cell.hyperlink.target if cell.hyperlink else None)
                         for cells in sheet.iter_rows(min_col=5,max_col=5) for cell in cells],
                'width':sheet.column_dimensions['E'].width,'freeze':sheet.freeze_panes,
                'validation':str(sheet.data_validations),'row_height':sheet.row_dimensions[2].height}
    finally:book.close()


class IndependentColumnETests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);make_group(self.root)
        self.session=LabelSession(self.root)
        self.session.save_label(self.session.groups[0],'GB')

    def add_external_column(self):
        book=load_workbook(self.session.output);sheet=book['Labels']
        sheet['E1']='COPIED';sheet['E2']=1;sheet['E3']='=IF(C3="ICE BAGGY",1,0)'
        sheet['E2'].fill=PatternFill('solid',fgColor='FFFF00')
        sheet['E2'].font=Font(bold=True,color='FF0000')
        sheet['E2'].number_format='0'
        sheet['E2'].comment=Comment('Owned by another workflow','User')
        sheet['E2'].hyperlink='https://example.com/copied'
        sheet['E10']='Independent note below the last FSN'
        sheet.column_dimensions['E'].width=37;sheet.freeze_panes='A3'
        sheet.row_dimensions[2].height=48
        sheet.auto_filter.ref='A1:E10'
        validation=DataValidation(type='whole',operator='between',formula1=0,formula2=1)
        sheet.add_data_validation(validation);validation.add('E2:E9')
        book.save(self.session.output);book.close()

    def test_headers_ignore_independent_column_e_without_weakening_a_to_d_checks(self):
        for extra in ('COPIED',None,'anything',123):
            check_headers(('FSN','SIZE','VERTICAL','TEST URL',extra))
        check_headers(('FSN','SIZE','VERTICAL',None,'COPIED'))
        with self.assertRaises(ValueError):check_headers(('FSN','WRONG','VERTICAL','TEST URL','COPIED'))
        with self.assertRaises(ValueError):check_headers(('FSN','SIZE','VERTICAL','WRONG','COPIED'))

    def test_external_e_only_change_does_not_block_saved_label_correction(self):
        self.add_external_column();before=snapshot_e(self.session.output)
        self.session.save_label(self.session.groups[0],'IB')
        self.assertEqual(snapshot_e(self.session.output),before)
        book=load_workbook(self.session.output,read_only=True)
        try:self.assertEqual(book['Labels']['C2'].value,'ICE BAGGY')
        finally:book.close()

    def test_restart_and_duplicate_registry_accept_e_and_do_not_modify_workbook(self):
        self.add_external_column();before=self.session.output.read_bytes()
        reopened=LabelSession(self.root)
        self.assertEqual(len(reopened.existing_rows),2)
        self.assertEqual(existing_fsns(self.root),{FIRST:'28',SECOND:'30'})
        self.assertEqual(self.session.output.read_bytes(),before)

    def test_appending_new_product_preserves_e_rows_and_notes(self):
        self.add_external_column()
        make_group(self.root,'002_product',pairs=[('32','JEAHZ523T564GSBG')])
        reopened=LabelSession(self.root);before=snapshot_e(reopened.output)
        reopened.save_label(reopened.groups[1],'WB')
        self.assertEqual(snapshot_e(reopened.output),before)
        book=load_workbook(reopened.output,read_only=True)
        try:
            self.assertEqual(book['Labels']['A4'].value,'JEAHZ523T564GSBG')
            self.assertEqual(book['Labels']['E10'].value,'Independent note below the last FSN')
        finally:book.close()

    def test_external_owned_column_change_still_blocks_overwrite(self):
        self.add_external_column()
        book=load_workbook(self.session.output);book['Labels']['C2']='BLACK BAGGY'
        book.save(self.session.output);book.close()
        before=self.session.output.read_bytes()
        with self.assertRaisesRegex(ValueError,'changed outside'):
            self.session.save_label(self.session.groups[0],'IB')
        self.assertEqual(self.session.output.read_bytes(),before)
