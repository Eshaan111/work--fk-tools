"""Download only the source product's first photo; never color thumbnails."""
import io
from pathlib import Path
import re
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from PIL import Image


def is_image_cdn(url):
    parts=urlsplit(url)
    return parts.scheme in {'http','https'} and bool(re.fullmatch(
        r'(?:rukminim\d*\.flixcart\.com|img\.fkcdn\.com)', parts.hostname or ''))


def high_res(url):
    # Same resolution preference as flipkart-local-downloader; no image resizing.
    return re.sub(r'/image/(\d+)/(\d+)/',
                  lambda m:f'/image/{max(1200,int(m[1]))}/{max(1200,int(m[2]))}/',url,count=1)


def first_cover_candidates(html, page_url=None, html_path=None):
    soup=BeautifulSoup(html,'html.parser')
    candidates=[]
    # Scope to the real product photograph cards, never arbitrary img elements.
    for card in soup.select('.OfydJ4'):
        if card.select_one('video, .WTuzrs'):
            continue
        image=card.select_one('img[alt="Image"]')
        if image is None:
            continue
        sets=[image.get('srcset','')]+[s.get('srcset','') for s in card.select('picture source')]
        raw=[part.strip().split()[0] for group in sets for part in group.split(',') if part.strip()]
        raw.reverse()  # Prefer the larger responsive source of this FIRST photo.
        raw += [image.get('data-src'),image.get('src')]
        for value in raw:
            if not value:continue
            if html_path and not urlsplit(value).scheme and not value.startswith('//'):
                root=Path(html_path).resolve().parent
                local=(root/unquote(value)).resolve()
                if local.is_relative_to(root) and local.is_file():
                    candidates.append(('local',str(local)))
            remote=urljoin(page_url or 'https://www.flipkart.com/',value)
            if is_image_cdn(remote):
                candidates.extend([('remote',high_res(remote)),('remote',remote)])
        # Never substitute the second product photo if the first one is broken.
        break
    if not candidates:
        # Product metadata is a fallback when a saved page lacks usable photo URLs.
        for meta in soup.select('meta[property="og:image"]'):
            url=meta.get('content','')
            if is_image_cdn(url):
                candidates.extend([('remote',high_res(url)),('remote',url)])
                break
    if not candidates:
        raise ValueError('No first product cover photo found; color thumbnails and unrelated images are not used.')
    return list(dict.fromkeys(candidates))


def fetch_image(url, referer):
    if not is_image_cdn(url):raise ValueError('Image URL is not a Flipkart image CDN.')
    request=Request(url,headers={'Referer':referer or 'https://www.flipkart.com/',
                                 'User-Agent':'Mozilla/5.0'})
    with urlopen(request,timeout=25) as response:
        if not is_image_cdn(response.geturl()):raise ValueError('Unexpected image redirect destination.')
        raw=response.read(25*1024*1024+1)
    if len(raw)>25*1024*1024:raise ValueError('Cover image exceeds 25 MB.')
    return raw


def download_cover(candidates, folder, referer=None, fetcher=None):
    fetcher=fetcher or fetch_image
    errors=[]
    for kind,source in candidates:
        try:
            raw=Path(source).read_bytes() if kind=='local' else fetcher(source,referer)
            with Image.open(io.BytesIO(raw)) as image:
                width,height=image.size
                fmt=image.format
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
            if min(width,height)<120:raise ValueError(f'Cover is only {width}x{height}px.')
            extension={'JPEG':'jpg','PNG':'png','WEBP':'webp'}.get(fmt)
            if not extension:raise ValueError(f'Unsupported cover format {fmt}.')
            folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
            path=folder/f'cover.{extension}'
            path.write_bytes(raw)  # Preserve original image bytes/format.
            return {'path':path.name,'source':source,'width':width,'height':height}
        except Exception as exc:
            errors.append(f'{source}: {exc}')
    raise ValueError('First cover download failed: '+'; '.join(errors))


def associate_cover(report, folder, cover):
    folder=Path(folder)
    source=folder/cover['path']
    for variant in report['variants']:
        variant['cover_image']=source.relative_to(folder).as_posix()
        variant['cover_scope']='source_product_size_group'
    report['cover']=cover
