import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from extract_sizes import main, process_urls, SizeVariant

FIRST='https://www.flipkart.com/example/p/itmtest?pid=JEAHZ523EBYVRWEG'
SECOND=FIRST.replace('JEAHZ523EBYVRWEG','JEAHZ523CF8YYFQS')


class BatchTests(unittest.TestCase):
    def test_urls_run_sequentially_with_separate_result_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'run'
            with patch('extract_sizes.process_product',side_effect=lambda folder,**kw:{'variants':[{'fsn':kw['url'].split('pid=')[1],'size':'36'}]}) as process, patch('sys.stdout',io.StringIO()):
                summary=process_urls([FIRST,SECOND],root,True)
            self.assertEqual([c.kwargs['url'] for c in process.call_args_list],[FIRST,SECOND])
            self.assertNotEqual(process.call_args_list[0].args[0],process.call_args_list[1].args[0])
            self.assertEqual((summary['completed'],summary['failed']),(2,0))
            self.assertTrue((root.parent/'traces'/'run'/'batch-summary.json').is_file())

    def test_failure_preserves_partial_size_data_and_next_url_still_runs(self):
        def process(folder,**options):
            folder.mkdir(exist_ok=True)
            (folder/'sizes.json').write_text('{"variants":[],"cover_error":"test"}')
            if options['url']==FIRST:raise ValueError('Cover failed')
            return {'variants':[{'fsn':SECOND.split('pid=')[1],'size':'36'}]}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'run'
            with patch('extract_sizes.process_product',side_effect=process), patch('sys.stdout',io.StringIO()), patch('sys.stderr',io.StringIO()):
                result=process_urls([FIRST,SECOND],root)
            self.assertEqual((result['completed'],result['failed']),(1,1))
            first=result['products'][0]
            self.assertTrue((root.parent/first['trace']).is_file())
            self.assertNotIn('sizes',first)
            self.assertFalse(list((root.parent/'failed').rglob('*.html')))
            self.assertEqual(result['products'][1]['state'],'completed')

    def test_session_cli_processes_all_windows_without_asking_for_a_tab(self):
        html='<a href="/example/p/itmtest?pid=JEAHZ523EBYVRWEG&swatchAttr=size">36</a>'
        variants=[SizeVariant('36','JEAHZ523EBYVRWEG',FIRST)]
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);session=root/'session.json'
            session.write_text(json.dumps({'windows':[{'tabs':[{'entries':[{'url':FIRST}]}]},
                                                     {'tabs':[{'entries':[{'url':SECOND}]}]}]}))
            with patch('sys.argv',['extract_sizes','--session',str(session),'--sizes-only','--output',str(root/'results')]), \
                 patch('builtins.input',side_effect=AssertionError('No tab prompt allowed')), \
                 patch('extract_sizes.extract_live',return_value=(variants,html)) as live, patch('sys.stdout',io.StringIO()):
                self.assertEqual(main(),0)
            self.assertEqual([c.args[0] for c in live.call_args_list],[FIRST,SECOND])
            summary=json.loads(next((root/'results').glob('traces/*/batch-summary.json')).read_text())
            self.assertEqual(summary['total'],2)
            self.assertTrue(all(row['state'] in {'completed','duplicate'} for row in summary['products']))
