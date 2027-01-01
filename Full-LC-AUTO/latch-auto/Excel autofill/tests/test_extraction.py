from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from extract_sizes import extract_html, variants_from_links, product_identity, product_tab_urls, extract_live
from firefox_session import read_session, tab_urls

BASE='https://www.flipkart.com/jeans/p/itmtest?pid=JEAHZ523EBYVRWEG'
def link(size, fsn='JEAHZ523EBYVRWEG', extra='swatchAttr=size'):
    return size,f'/jeans/p/itmtest?pid={fsn}&{extra}'


class ExtractionTests(unittest.TestCase):
    def test_sample_extracts_all_five_sizes_with_correct_unique_fsns(self):
        html=(Path(__file__).parent/'fixtures'/'size_links.html').read_text()
        result=extract_html(html)
        self.assertEqual([v.size for v in result],['28','30','32','34','36'])
        self.assertEqual([v.fsn for v in result],['JEAHZ523JGSDGRGR','JEAHZ523GBWPKKT7','JEAHZ523T564GSBG','JEAHZ523CF8YYFQS','JEAHZ523EBYVRWEG'])
        self.assertTrue(all(v.url.startswith('https://www.flipkart.com/') for v in result))

    def test_dynamic_non_numeric_sizes_and_html_entities(self):
        html='<a href="/jeans/p/itmtest?pid=JEAHZ523EBYVRWEG&amp;swatchAttr=size"><div> XL </div></a>'
        result=extract_html(html,BASE)
        self.assertEqual(result[0].size,'XL')
        self.assertNotIn('&amp;',result[0].url)

    def test_duplicate_rendered_links_are_deduplicated(self):
        self.assertEqual(len(variants_from_links([link('36'),link('36')],BASE)),1)

    def test_conflicting_fsns_for_same_size_fail(self):
        with self.assertRaisesRegex(ValueError,'conflicting'):
            variants_from_links([link('36'),link('36','JEAHZ523CF8YYFQS')],BASE)

    def test_same_fsn_for_different_sizes_fails(self):
        with self.assertRaisesRegex(ValueError,'multiple sizes'):
            variants_from_links([link('34'),link('36')],BASE)

    def test_other_product_color_external_and_invalid_links_are_excluded(self):
        links=[link('36'),link('Black',extra='swatchAttr=color'),('30','https://evil.example/jeans/p/itmtest?pid=JEAHZ523CF8YYFQS&swatchAttr=size'),
               ('32','/other/p/itmelse?pid=JEAHZ523T564GSBG&swatchAttr=size')]
        self.assertEqual([v.size for v in variants_from_links(links,BASE)],['36'])

    def test_invalid_current_product_size_link_rejects_the_whole_group(self):
        with self.assertRaisesRegex(ValueError,'Invalid FSN'):
            variants_from_links([link('36'),link('28','INVALID')],BASE)

    def test_missing_links_or_blank_size_fail_clearly(self):
        for links in ([],[link(' ')]):
            with self.assertRaises(ValueError):variants_from_links(links,BASE)

    def test_invalid_or_ambiguous_source_ids_fail(self):
        for url in [BASE+'&pid=JEAHZ523CF8YYFQS','https://evil.example/p/x?pid=JEAHZ523EBYVRWEG']:
            with self.assertRaises(ValueError):product_identity(url)

    def test_collects_all_product_urls_without_prompting_and_deduplicates_exact_urls(self):
        other=BASE.replace('JEAHZ523EBYVRWEG','JEAHZ523CF8YYFQS')
        with patch('builtins.input',side_effect=AssertionError('Must not prompt for a tab')):
            self.assertEqual(product_tab_urls(['about:blank',BASE,other,BASE]),[BASE,other])
        with self.assertRaises(ValueError):product_tab_urls(['about:blank'])


class SessionTests(unittest.TestCase):
    def test_only_open_nonprivate_tabs_current_history_entry_are_used(self):
        data={'windows':[{'tabs':[{'entries':[{'url':'old'},{'url':BASE}],'index':2},
              {'entries':[{'url':'private'}],'isPrivate':True},{'entries':[{'url':'bad'}],'index':9}],
              '_closedTabs':[{'entries':[{'url':'closed'}]}]}, {'isPrivate':True,'tabs':[{'entries':[{'url':'private window'}]}]}]}
        self.assertEqual(list(tab_urls(data)),[BASE])

    def test_reads_plain_session_without_modifying_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'session.json';path.write_text(json.dumps({'windows':[]}))
            before=path.read_bytes();self.assertEqual(read_session(path),{'windows':[]})
            self.assertEqual(path.read_bytes(),before)

    def test_reads_compressed_firefox_session(self):
        import lz4.block
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'recovery.jsonlz4'
            path.write_bytes(b'mozLz40\0'+lz4.block.compress(b'{"windows":[]}'))
            self.assertEqual(read_session(path),{'windows':[]})


class BrowserExtractionTests(unittest.TestCase):
    def setUp(self):
        patcher=patch('extract_sizes.SIZE_SETTLE_SECONDS',0)
        patcher.start();self.addCleanup(patcher.stop)

    def test_controlled_firefox_never_uses_the_already_open_source_profile(self):
        driver=self.driver()
        with tempfile.TemporaryDirectory() as directory, patch('selenium.webdriver.Firefox',return_value=driver) as launch:
            extract_live(BASE,Path(directory),timeout=0)
        options=launch.call_args.kwargs['options']
        self.assertIsNone(options.profile)
        self.assertIn('-no-remote',options.arguments)
        self.assertIn('-new-instance',options.arguments)
        self.assertNotIn('-profile',options.arguments)
        driver.quit.assert_called_once()

    def driver(self):
        driver=Mock(page_source='<html>refresh requested</html>')
        size=Mock(text='36')
        size.is_displayed.return_value=True
        size.get_attribute.return_value=BASE+'&swatchAttr=size'
        driver.find_elements.return_value=[size]
        def script(source):
            if source.startswith('/* SIZE_SNAPSHOT */'):
                return {'url':BASE,'ready':'complete','busy':False,'document_id':1,'quiet_ms':1000,
                        'canonicals':[BASE.split('?')[0]],
                        'links':[{'label':a.text,'href':a.get_attribute('href')} for a in driver.find_elements.return_value]}
            return None
        driver.execute_script.side_effect=script
        return driver

    def test_reads_size_href_without_clicking_or_opening_per_size_tabs(self):
        driver=self.driver()
        with tempfile.TemporaryDirectory() as directory, patch('selenium.webdriver.Firefox',return_value=driver):
            result=extract_live(BASE,Path(directory),timeout=0)
        self.assertEqual(result[0].fsn,'JEAHZ523EBYVRWEG')
        driver.get.assert_called_once_with(BASE)
        driver.quit.assert_called_once()
        driver.find_elements.return_value[0].click.assert_not_called()
        driver.switch_to.new_window.assert_not_called()

    def test_navigation_timeout_can_still_extract_loaded_size_links(self):
        from selenium.common.exceptions import TimeoutException
        driver=self.driver();driver.get.side_effect=TimeoutException()
        with tempfile.TemporaryDirectory() as directory, patch('selenium.webdriver.Firefox',return_value=driver):
            result=extract_live(BASE,Path(directory),timeout=0)
        self.assertEqual(result[0].size,'36')
        driver.execute_script.assert_any_call('window.stop();')
        driver.quit.assert_called_once()

    def test_missing_size_links_save_error_page_before_closing_owned_browser(self):
        driver=self.driver();driver.find_elements.return_value=[]
        with tempfile.TemporaryDirectory() as directory, patch('selenium.webdriver.Firefox',return_value=driver):
            with self.assertRaises(Exception):extract_live(BASE,Path(directory),timeout=0)
            self.assertIn('refresh requested',(Path(directory)/'error-page.html').read_text())
            driver.save_screenshot.assert_called_once()
        driver.quit.assert_called_once()


if __name__=='__main__':unittest.main()
