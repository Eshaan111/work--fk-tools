import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from cover_image import first_cover_candidates, download_cover, associate_cover, high_res
from extract_sizes import extract_html, main

CDN='https://rukminim2.flixcart.com/image/300/300/test/first.jpg'
BASE='https://www.flipkart.com/example/p/itmtest?pid=JEAHZ523EBYVRWEG'


def picture_bytes(size=(160,220)):
    stream=io.BytesIO();Image.new('RGB',size,'blue').save(stream,'JPEG');return stream.getvalue()


class CoverTests(unittest.TestCase):
    def test_first_real_photo_wins_over_color_thumbnail_video_and_other_photos(self):
        html=f'''<a href="?swatchAttr=color"><img alt="Image" src="{CDN.replace('first','color')}"></a>
        <div class="OfydJ4"><video></video><img alt="Image" src="{CDN.replace('first','video')}"></div>
        <div class="OfydJ4"><picture><img alt="Image" src="{CDN}"></picture></div>
        <div class="OfydJ4"><img alt="Image" src="{CDN.replace('first','second')}"></div>'''
        candidates=first_cover_candidates(html,BASE)
        self.assertEqual(candidates,[('remote',high_res(CDN)),('remote',CDN)])

    def test_color_only_images_are_never_used_as_cover(self):
        with self.assertRaisesRegex(ValueError,'No first product cover'):
            first_cover_candidates(f'<a><img alt="Image" src="{CDN}"></a>',BASE)

    def test_product_metadata_is_valid_fallback(self):
        candidates=first_cover_candidates(f'<meta property="og:image" content="{CDN}">',BASE)
        self.assertEqual(candidates[0],('remote',high_res(CDN)))

    def test_high_resolution_request_preserves_larger_source(self):
        self.assertIn('/1200/1200/',high_res(CDN))
        self.assertIn('/2000/2400/',high_res(CDN.replace('/300/300/','/2000/2400/')))

    def test_download_preserves_original_bytes_and_has_resolution_fallback(self):
        raw=picture_bytes()
        fetch=Mock(side_effect=[OSError('high resolution failed'),raw])
        with tempfile.TemporaryDirectory() as directory:
            result=download_cover([('remote',high_res(CDN)),('remote',CDN)],Path(directory),BASE,fetch)
            self.assertEqual((Path(directory)/result['path']).read_bytes(),raw)
            self.assertEqual(result['width'],160)
            self.assertEqual(result['source'],CDN)
        self.assertEqual(fetch.call_count,2)

    def test_corrupt_or_thumbnail_response_is_not_saved(self):
        for raw in [b'<html>denied</html>',picture_bytes((30,30))]:
            with self.subTest(raw_size=len(raw)), tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError,'download failed'):
                    download_cover([('remote',CDN)],Path(directory),BASE,Mock(return_value=raw))
                self.assertEqual(list(Path(directory).iterdir()),[])

    def test_saved_html_local_cover_uses_only_its_own_asset_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'assets').mkdir()
            photo=root/'assets'/'photo.jpg';photo.write_bytes(picture_bytes())
            html='<div class="OfydJ4"><img alt="Image" src="assets/photo.jpg"></div>'
            candidates=first_cover_candidates(html,BASE,root/'page.htm')
            self.assertEqual(candidates,[('local',str(photo.resolve()))])

    def test_each_fsn_size_pair_gets_its_own_image_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            cover=download_cover([('remote',CDN)],root,BASE,Mock(return_value=picture_bytes()))
            report={'variants':[{'size':'28','fsn':'JEAHZ523JGSDGRGR'},{'size':'30','fsn':'JEAHZ523GBWPKKT7'}]}
            associate_cover(report,root,cover)
            for variant in report['variants']:
                self.assertEqual((root/variant['cover_image']).read_bytes(),(root/cover['path']).read_bytes())
                self.assertEqual(variant['cover_image'],cover['path'])
            self.assertEqual(len(list(root.glob('*.jpg'))),1)
            self.assertFalse((root/'covers').exists())
            self.assertEqual(report['variants'][0]['cover_scope'],'source_product_size_group')

    def test_color_and_parallel_product_links_never_become_size_records(self):
        html='''<a href="/example/p/itmtest?pid=JEAHZ523EBYVRWEG&swatchAttr=size">36</a>
        <a href="/example/p/itmtest?pid=JEAHZ523CF8YYFQS&swatchAttr=color">Blue</a>
        <a href="/example/p/itmtest?pid=JEAHZ523T564GSBG">Black</a>'''
        self.assertEqual([(v.size,v.fsn) for v in extract_html(html,BASE)],[('36','JEAHZ523EBYVRWEG')])

    def test_cli_associates_cover_using_only_synthetic_local_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);photo=root/'photo.jpg';photo.write_bytes(picture_bytes())
            page=root/'page.html'
            page.write_text('<div class="OfydJ4"><img alt="Image" src="photo.jpg"></div>'
                            '<a href="/example/p/itmtest?pid=JEAHZ523EBYVRWEG&swatchAttr=size">36</a>')
            with patch('sys.argv',['extract_sizes','--html',str(page),'--base-url',BASE,'--output',str(root/'results')]), patch('sys.stdout',io.StringIO()):
                self.assertEqual(main(),0)
            report_path=next((root/'results').glob('success/*/sizes.json'))
            report=json.loads(report_path.read_text())
            record=report['variants'][0]
            self.assertEqual(record['size'],'36')
            self.assertEqual((report_path.parent/record['cover_image']).read_bytes(),photo.read_bytes())

    def test_cli_keeps_size_mappings_and_trace_when_cover_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);page=root/'page.html'
            page.write_text('<a href="/example/p/itmtest?pid=JEAHZ523EBYVRWEG&swatchAttr=size">36</a>')
            with patch('sys.argv',['extract_sizes','--html',str(page),'--base-url',BASE,'--output',str(root/'results')]), patch('sys.stderr',io.StringIO()):
                self.assertEqual(main(),1)
            failed=next((root/'results'/'failed').glob('*/*'))
            self.assertTrue((failed/'error.txt').is_file())
            self.assertFalse(list((root/'results'/'success').glob('*/sizes.json')))


if __name__=='__main__':unittest.main()
