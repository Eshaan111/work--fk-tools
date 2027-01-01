from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from selenium.common.exceptions import StaleElementReferenceException,TimeoutException
from extract_sizes import read_live_size_links,extract_live

URL='https://www.flipkart.com/example/p/itmtest?pid=JEAHZ523EBYVRWEG'

def snapshot():
    return {'url':URL,'canonicals':[URL.split('?')[0]],'ready':'complete','busy':False,'document_id':1,'quiet_ms':1000,
            'links':[{'label':'36','href':URL+'&swatchAttr=size'}]}

class StaleSizeTests(unittest.TestCase):
    def test_snapshot_retry_discards_stale_read_without_element_handles(self):
        driver=Mock();trace=Mock()
        driver.execute_script.side_effect=[StaleElementReferenceException('rerender'),snapshot()]
        self.assertIs(read_live_size_links(driver,URL,trace),False)
        self.assertEqual(read_live_size_links(driver,URL,trace)[0].size,'36')
        driver.find_elements.assert_not_called()
        self.assertEqual(trace.event.call_args.args[0],'size_links_rerendered_retry')

    def test_persistent_rerender_times_out_and_keeps_diagnostics(self):
        driver=Mock(page_source='<html>loading</html>')
        driver.execute_script.side_effect=StaleElementReferenceException('rerender')
        with tempfile.TemporaryDirectory() as directory,patch('selenium.webdriver.Firefox',return_value=driver):
            with self.assertRaises(TimeoutException):extract_live(URL,Path(directory),timeout=0)
            self.assertTrue((Path(directory)/'error.json').is_file())
            self.assertFalse((Path(directory)/'mapping-verification.json').exists())
        driver.quit.assert_called_once()
