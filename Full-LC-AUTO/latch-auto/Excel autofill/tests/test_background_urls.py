import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from openpyxl import load_workbook,Workbook

from excel_schema import HEADERS,test_url as seller_url
from extract_sizes import main,extract_live,SizeVariant
from label_sizes import write_excel
from result_store import existing_fsns

FSN='JEAHHG9CPHEZSFJG'
BUYER=f'https://www.flipkart.com/example/p/itmtest?pid={FSN}'


class BackgroundTests(unittest.TestCase):
    def test_headless_flag_reaches_batch_without_prompting_or_opening_urls(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('sys.argv',['extract_sizes','--url',BUYER,'--headless','--output',directory]), \
             patch('extract_sizes.process_urls',return_value={'failed':0}) as process,patch('sys.stdout',io.StringIO()):
            self.assertEqual(main(),0)
        self.assertTrue(process.call_args.kwargs['headless'])
        self.assertEqual(process.call_args.args[0],[BUYER])

    def test_headless_mode_uses_temporary_profile_and_background_launch_argument(self):
        driver=Mock()
        snapshot={'url':BUYER,'ready':'complete','busy':False,'quiet_ms':1000,'document_id':1,
                  'canonicals':[BUYER.split('?')[0]],'links':[{'label':'28','href':BUYER+'&swatchAttr=size'}]}
        driver.execute_script.return_value=snapshot
        with tempfile.TemporaryDirectory() as directory,patch('extract_sizes.SIZE_SETTLE_SECONDS',0), \
             patch('selenium.webdriver.Firefox',return_value=driver) as launch:
            result=extract_live(BUYER,Path(directory),timeout=0,headless=True)
        options=launch.call_args.kwargs['options']
        self.assertIn('-headless',options.arguments)
        self.assertIn('-no-remote',options.arguments)
        self.assertIsNone(options.profile)
        self.assertEqual(result[0].fsn,FSN)
        driver.get.assert_called_once_with(BUYER);driver.quit.assert_called_once()


class TestUrlTests(unittest.TestCase):
    def test_supplied_url_is_exactly_reproduced_for_the_given_fsn(self):
        self.assertEqual(seller_url(FSN),f'https://seller.flipkart.com/index.html#dashboard/listings/product/na?fsn={FSN}&marketPlaceFilter=FLIPKART')

    def test_invalid_fsn_cannot_inject_another_query(self):
        for fsn in ['',FSN+'&account=other','=bad','INVALID']:
            with self.assertRaises(ValueError):seller_url(fsn)

    def test_excel_links_are_clickable_and_belong_to_their_own_row(self):
        rows=[(FSN,'28','BLACK BAGGY'),('JEAHZ523CF8YYFQS','30','WHITE BAGGY')]
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'labeled_sizes.xlsx';write_excel(output,rows)
            book=load_workbook(output)
            try:
                sheet=book['Labels'];self.assertEqual(tuple(c.value for c in sheet[1]),HEADERS)
                for number,row in enumerate(rows,2):
                    self.assertEqual(tuple(sheet.cell(number,col).value for col in range(1,4)),row)
                    self.assertEqual(sheet.cell(number,4).value,seller_url(row[0]))
                    self.assertEqual(sheet.cell(number,4).hyperlink.target,seller_url(row[0]))
            finally:book.close()
            self.assertEqual(existing_fsns(Path(directory)),{FSN:'28','JEAHZ523CF8YYFQS':'30'})

    def test_old_three_column_excel_still_supports_extraction_duplicate_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'labeled_sizes.xlsx'
            book=Workbook();sheet=book.active;sheet.title='Labels'
            sheet.append(('FSN','SIZE','VERTICAL'));sheet.append((FSN,'28','BLACK BAGGY'))
            book.save(path);book.close()
            self.assertEqual(existing_fsns(Path(directory)),{FSN:'28'})
