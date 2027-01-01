from copy import deepcopy
from itertools import chain,repeat
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from selenium.common.exceptions import TimeoutException
from extract_sizes import product_identity,variants_from_links,extract_live,extract_html
from mapping_validation import validate_snapshot,validate_size_label,SNAPSHOT_SCRIPT

URL='https://www.flipkart.com/example/p/itmtest?pid=JEAHZ523EBYVRWEG'
OTHER=URL.replace('JEAHZ523EBYVRWEG','JEAHZ523CF8YYFQS')
def snapshot():
    return {'url':URL,'canonicals':[URL.split('?')[0]],'ready':'complete','busy':False,'document_id':1,'quiet_ms':1000,
            'links':[{'label':'36','href':URL+'&swatchAttr=size'},
                     {'label':'28','href':OTHER+'&swatchAttr=size'}]}

class ValidationTests(unittest.TestCase):
    def test_label_and_url_are_read_from_same_anchor_in_one_dom_operation(self):
        self.assertIn('.map(a=>({label:a.textContent.trim(),href:a.href}))',SNAPSHOT_SCRIPT)
        values=validate_snapshot(snapshot(),URL,variants_from_links,product_identity)
        self.assertEqual([(v.size,v.fsn) for v in values],[('36','JEAHZ523EBYVRWEG'),('28','JEAHZ523CF8YYFQS')])

    def test_source_redirect_missing_canonical_or_missing_original_fsn_rejects(self):
        cases=[]
        data=snapshot();data['url']=OTHER;cases.append(data)
        data=snapshot();data['canonicals']=[];cases.append(data)
        data=snapshot();data['canonicals']=['https://www.flipkart.com/other/p/itmother'];cases.append(data)
        data=snapshot();data['links']=data['links'][1:];cases.append(data)
        for data in cases:
            with self.subTest(data=data),self.assertRaises(ValueError):
                validate_snapshot(data,URL,variants_from_links,product_identity)

    def test_ambiguous_label_blank_duplicate_pid_and_parallel_swatch_are_rejected(self):
        for label in ['Blue','28 30','28 sold out','Size 28','28/30','']:
            with self.subTest(label=label),self.assertRaises(ValueError):validate_size_label(label)
        for suffix in ['&pid=','&pid=JEAHZ523EBYVRWEG']:
            with self.assertRaises(ValueError):product_identity(URL+suffix)
        with self.assertRaises(ValueError):variants_from_links([('36',URL+'&swatchAttr=size&swatchAttr=color')],URL)

    def test_many_sizes_keep_their_own_href_independent_of_order(self):
        data=snapshot()
        for order in [data['links'],list(reversed(data['links']))]:
            result=variants_from_links([(r['label'],r['href']) for r in order],URL)
            self.assertEqual({v.size:v.fsn for v in result},{'36':'JEAHZ523EBYVRWEG','28':'JEAHZ523CF8YYFQS'})

    def test_nested_malformed_buttons_and_unscoped_product_groups_are_not_guessed(self):
        nested=f'<a href="{URL}&swatchAttr=size">36<a href="{OTHER}&swatchAttr=size">28</a></a>'
        with self.assertRaises(ValueError):extract_html(nested,URL)
        mixed=f'<a href="{URL}&swatchAttr=size">36</a><a href="{OTHER.replace("/example/","/other/")}&swatchAttr=size">28</a>'
        with self.assertRaises(ValueError):extract_html(mixed)

    def test_untrusted_canonical_is_rejected_even_if_path_looks_identical(self):
        html=f'<link rel="canonical" href="https://evil.example/example/p/itmtest"><a href="{URL}&swatchAttr=size">36</a>'
        with self.assertRaises(ValueError):extract_html(html,URL)

class ReadyTests(unittest.TestCase):
    def run_sequence(self,sequence,capture=False,timeout=20):
        self.clock=0;self.samples=0
        snapshots=iter(chain(sequence,repeat(sequence[-1])))
        self.driver=Mock(page_source='<html>source cover</html>')
        def script(code):
            if code.startswith('/* SIZE_SNAPSHOT */'):
                self.samples+=1;return next(snapshots)
            return None
        self.driver.execute_script.side_effect=script
        owner=self
        class Wait:
            def __init__(self,driver,*args,**kwargs):self.driver=driver
            def until(self,fn):
                for _ in range(12):
                    owner.clock+=.25
                    result=fn(self.driver)
                    if result:return result
                raise TimeoutException()
        with tempfile.TemporaryDirectory() as directory,patch('selenium.webdriver.Firefox',return_value=self.driver),patch('selenium.webdriver.support.ui.WebDriverWait',Wait),patch('extract_sizes.time.monotonic',side_effect=lambda:self.clock):
            result=extract_live(URL,Path(directory),capture_page=capture,timeout=timeout)
            status=json.loads((Path(directory)/'mapping-verification.json').read_text())
            self.assertEqual(status['destination_pages_opened'],0)
        return result

    def test_waits_for_complete_not_busy_and_one_second_unchanged(self):
        loading=snapshot();loading['ready']='loading'
        busy=snapshot();busy['busy']=True
        result=self.run_sequence([loading,busy,snapshot()])
        self.assertEqual(len(result),2)
        self.assertGreaterEqual(self.samples,8)
        self.driver.get.assert_called_once_with(URL)
        self.driver.switch_to.new_window.assert_not_called()

    def test_growing_group_restarts_settling_and_does_not_omit_late_size(self):
        partial=snapshot();partial['links']=partial['links'][:1]
        result=self.run_sequence([partial,partial,snapshot()])
        self.assertEqual(len(result),2)
        self.assertGreaterEqual(self.samples,8)

    def test_document_reload_restarts_settling(self):
        newer=snapshot();newer['document_id']=2
        self.run_sequence([snapshot(),snapshot(),newer])
        self.assertGreaterEqual(self.samples,8)

    def test_never_ready_times_out_instead_of_accepting_partial_mapping(self):
        busy=snapshot();busy['busy']=True
        with self.assertRaises(TimeoutException):self.run_sequence([busy])

    def test_captures_original_html_and_never_navigates_to_size_destinations(self):
        result,html=self.run_sequence([snapshot()],capture=True)
        self.assertEqual(html,'<html>source cover</html>')
        self.driver.get.assert_called_once_with(URL)
        self.assertEqual(len(result),2)

    def test_mapping_waits_for_section_mutations_to_stop(self):
        changing=snapshot();changing['quiet_ms']=0
        with self.assertRaises(TimeoutException):self.run_sequence([changing])

    def test_change_during_html_capture_rejects_mapping(self):
        changed=snapshot();changed['links'][1]['label']='30'
        with self.assertRaisesRegex(ValueError,'changed during capture'):
            self.run_sequence([snapshot()]*5+[changed],capture=True)
