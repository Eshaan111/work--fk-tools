import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, PropertyMock, patch

from extraction_trace import ExtractionTrace, capture_html, browser_snapshot
from extract_sizes import extract_live

URL='https://www.flipkart.com/example/p/itmtest?pid=JEAHZ523EBYVRWEG'


class TraceTests(unittest.TestCase):
    def setUp(self):
        patcher=patch('extract_sizes.SIZE_SETTLE_SECONDS',0)
        patcher.start();self.addCleanup(patcher.stop)

    def snapshot(self):
        return {'url':URL,'ready':'complete','busy':False,'document_id':1,'quiet_ms':1000,
                'canonicals':[URL.split('?')[0]],
                'links':[{'label':'36','href':URL+'&swatchAttr=size'}]}

    def test_full_source_hex_escape_failure_falls_back_to_ascii_transport(self):
        with tempfile.TemporaryDirectory() as directory:
            trace=ExtractionTrace(Path(directory),URL)
            driver=Mock()
            type(driver).page_source=PropertyMock(side_effect=RuntimeError('unexpected end of hex escape at line 1 column 886515'))
            expected='<html>Unicode: नमस्ते 😀</html>'
            driver.execute_script.return_value=base64.b64encode(expected.encode()).decode()
            self.assertEqual(capture_html(driver,trace),expected)
            logs=(Path(directory)/'trace.log').read_text()
            self.assertIn('page_source_failed_using_base64_fallback',logs)
            self.assertIn('html_base64_fallback_succeeded',logs)

    def test_snapshot_failures_are_recorded_without_hiding_original_exception(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);trace=ExtractionTrace(root,URL)
            trace.step('capture_html')
            try:raise ValueError('original operation failed')
            except ValueError as exc:trace.failure(exc)
            driver=Mock(current_url=URL)
            type(driver).page_source=PropertyMock(side_effect=RuntimeError('page source unavailable'))
            driver.execute_script.side_effect=RuntimeError('fallback unavailable')
            driver.save_screenshot.return_value=False
            browser_snapshot(driver,trace)
            error=json.loads((root/'error.json').read_text())
            self.assertEqual(error['stage'],'capture_html')
            self.assertEqual(error['message'],'original operation failed')
            records=[json.loads(line) for line in (root/'trace.jsonl').read_text().splitlines()]
            failures=[r for r in records if r['event']=='snapshot_failed']
            self.assertEqual({r['kind'] for r in failures},{'html','screenshot'})

    def test_discovered_sizes_survive_when_both_html_capture_methods_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            driver=Mock(current_url=URL)
            anchor=Mock(text='36');anchor.get_attribute.return_value=URL+'&swatchAttr=size'
            driver.find_elements.return_value=[anchor]
            type(driver).page_source=PropertyMock(side_effect=RuntimeError('hex escape'))
            driver.execute_script.side_effect=lambda script: self.snapshot() if script.startswith('/* SIZE_SNAPSHOT */') else (_ for _ in ()).throw(RuntimeError('fallback failed'))
            with patch('selenium.webdriver.Firefox',return_value=driver):
                with self.assertRaisesRegex(RuntimeError,'fallback failed'):
                    extract_live(URL,root,timeout=0,capture_page=True)
            mappings=json.loads((root/'discovered-sizes.json').read_text())
            self.assertEqual(mappings['candidates'][0]['size'],'36')
            self.assertEqual(mappings['candidates'][0]['fsn'],'JEAHZ523EBYVRWEG')
            error=json.loads((root/'error.json').read_text())
            self.assertEqual(error['stage'],'capture_html')
            self.assertEqual(error['source_url'],URL)
            driver.quit.assert_called_once()

    def test_browser_close_error_does_not_mask_successful_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            driver=Mock();anchor=Mock(text='36')
            anchor.get_attribute.return_value=URL+'&swatchAttr=size'
            driver.find_elements.return_value=[anchor]
            driver.quit.side_effect=RuntimeError('close failed')
            driver.execute_script.side_effect=lambda script:self.snapshot()
            with patch('selenium.webdriver.Firefox',return_value=driver):
                variants=extract_live(URL,root,timeout=0)
            self.assertEqual(variants[0].size,'36')
            self.assertIn('firefox_close_failed',(root/'trace.log').read_text())
