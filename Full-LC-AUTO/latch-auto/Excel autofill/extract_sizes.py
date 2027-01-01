"""Extract size -> product URL -> FSN from all saved Firefox product tabs or saved HTML."""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import parse_qs, urljoin, urlsplit

from firefox_session import firefox_profiles, prompt_profile, choose_session, read_session, tab_urls
from extraction_trace import ExtractionTrace, capture_html, browser_snapshot
from mapping_validation import validate_size_label, validate_snapshot, SNAPSHOT_SCRIPT
from result_store import existing_fsns, unique_variants, publish, migrate_legacy_successes

ROOT = Path(__file__).resolve().parent
SIZE_SETTLE_SECONDS = 1.0


def product_identity(url):
    parts = urlsplit(url)
    if parts.scheme not in {'http','https'} or parts.hostname not in {'flipkart.com','www.flipkart.com'} or '/p/' not in parts.path:
        raise ValueError('Expected a Flipkart buyer product URL.')
    ids = parse_qs(parts.query,keep_blank_values=True).get('pid', [])
    if len(ids) != 1 or not re.fullmatch('[A-Z0-9]{16}', ids[0]):
        raise ValueError('Product URL must contain one valid 16-character pid (FSN).')
    return ids[0]


@dataclass(frozen=True)
class SizeVariant:
    size: str
    fsn: str
    url: str


def variants_from_links(links, base_url):
    base = urlsplit(base_url)
    sizes = {}
    fsns = {}
    for label, href in links:
        url = urljoin(base_url, href)
        parts = urlsplit(url)
        attributes=parse_qs(parts.query,keep_blank_values=True).get('swatchAttr',[])
        if 'size' in attributes and attributes!=['size']:
            raise ValueError('Ambiguous size/color swatch attributes; mapping rejected.')
        if attributes != ['size']:
            continue
        if base.path and '/p/' in base.path and parts.path != base.path:
            continue  # Exclude size links belonging to recommended products.
        try:
            fsn = product_identity(url)
        except ValueError:
            if parts.hostname in {'flipkart.com','www.flipkart.com'}:
                raise ValueError('Invalid FSN in a size link of the current product; group rejected.')
            continue
        label = ' '.join(label.split())
        if not label or len(label) > 40:
            raise ValueError('A size link has no usable size label; no size was guessed.')
        validate_size_label(label)
        variant = SizeVariant(label, fsn, url)
        if label in sizes:
            if sizes[label].fsn != fsn:
                raise ValueError(f'Size {label} has conflicting FSNs; inspect the saved page.')
            continue
        if fsn in fsns and fsns[fsn] != label:
            raise ValueError(f'FSN {fsn} is assigned to multiple sizes.')
        sizes[label] = variant
        fsns[fsn] = label
    if not sizes:
        raise ValueError('No size links with swatchAttr=size and a valid pid were found. The page may need refreshing.')
    return list(sizes.values())


def extract_html(html, base_url=None):
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(html,'html.parser')
    canonicals=[node.get('href','') for node in soup.select('link[rel="canonical"]')]
    if len(set(canonicals))>1:
        raise ValueError('Conflicting canonical product URLs in saved HTML.')
    reference=base_url or (canonicals[0] if canonicals else None)
    if reference is None:
        paths={urlsplit(urljoin('https://www.flipkart.com/',a['href'])).path
               for a in soup.select('a[href]') if parse_qs(urlsplit(a['href']).query).get('swatchAttr')==['size']}
        if len(paths)!=1:
            raise ValueError('Saved HTML has no unambiguous source product; supply --base-url.')
        reference='https://www.flipkart.com'+next(iter(paths))
    parts=urlsplit(reference)
    if parts.hostname not in {'flipkart.com','www.flipkart.com'} or '/p/' not in parts.path:
        raise ValueError('Invalid source product identity in saved HTML.')
    if canonicals and (urlsplit(canonicals[0]).hostname not in {'flipkart.com','www.flipkart.com'} or
                       urlsplit(canonicals[0]).scheme not in {'http','https'} or
                       urlsplit(canonicals[0]).path!=parts.path):
        raise ValueError('Saved HTML canonical does not match the supplied source product.')
    # Keep each label and href bound to the same DOM node, including nested text.
    links=[(a.get_text(' ',strip=True),a['href']) for a in soup.select('a[href]')]
    return variants_from_links(links,reference)


def product_tab_urls(urls):
    """Collect all open buyer product URLs in tab order, without a tab prompt."""
    products=[]
    seen=set()
    for url in urls:
        try:
            product_identity(url)
        except (ValueError, TypeError):
            continue
        if url not in seen:
            products.append(url)
            seen.add(url)
    if not products:
        raise ValueError('No buyer product tabs with pid found. Wait for Firefox to save its session, then retry.')
    return products


def read_live_size_links(browser, url, trace):
    from selenium.common.exceptions import StaleElementReferenceException
    try:
        snapshot=browser.execute_script(SNAPSHOT_SCRIPT)
    except StaleElementReferenceException as exc:
        trace.event('size_links_rerendered_retry',error=str(exc))
        return False
    if not isinstance(snapshot,dict) or snapshot.get('ready')!='complete' or snapshot.get('busy') is not False:
        trace.event('size_dom_not_ready')
        return False
    if not snapshot.get('links'):return False
    try:
        variants=validate_snapshot(snapshot,url,variants_from_links,product_identity)
    except (ValueError,KeyError,TypeError) as exc:
        trace.event('size_mapping_not_ready',reason=str(exc))
        return False
    trace.snapshot_document=snapshot.get('document_id')
    trace.snapshot_quiet_ms=snapshot.get('quiet_ms',0)
    return variants


def extract_live(url, output, timeout=20, capture_page=False, trace=None, headless=False):
    trace=trace or ExtractionTrace(output,url)
    from selenium import webdriver
    from selenium.webdriver.firefox.service import Service
    from selenium.webdriver.firefox.options import Options
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.common.exceptions import TimeoutException
    driver_path = os.getenv('GECKODRIVER_PATH')
    bundled = ROOT.parent/'dist'/'Latch-Auto'/'drivers'/'geckodriver.exe'
    if not driver_path and bundled.is_file():
        driver_path = str(bundled)
    # The selected saved-session profile is READ ONLY and never supplied here.
    # With options.profile unset, geckodriver creates its own temporary profile.
    options = Options()
    options.add_argument('-no-remote')
    options.add_argument('-new-instance')
    if headless:options.add_argument('-headless')
    trace.step('launch_firefox',temporary_profile=True,driver_path=driver_path,headless=headless)
    service=Service(executable_path=driver_path,log_output=str(trace.folder/'geckodriver.log')) if driver_path else Service(log_output=str(trace.folder/'geckodriver.log'))
    def close_service():
        try:
            if hasattr(service,'process'):
                service.stop()
            elif hasattr(service.log_output,'close'):
                service.log_output.close()
        except Exception as exc:
            trace.event('driver_service_close_failed',error=str(exc))
    try:
        driver=webdriver.Firefox(options=options,service=service)
    except Exception:
        close_service()
        raise
    try:
        trace.event('browser_started',capabilities=driver.capabilities)
        driver.set_page_load_timeout(timeout)
        trace.step('navigate',url=url)
        try:
            driver.get(url)
        except TimeoutException:
            trace.event('navigation_timeout',timeout=timeout)
            driver.execute_script('window.stop();')
        previous=None
        stable_since=None
        def find(browser):
            nonlocal previous,stable_since
            candidates=read_live_size_links(browser,url,trace)
            if not candidates:
                previous=None;stable_since=None
                return False
            signature=(trace.snapshot_document,tuple(sorted((v.size,v.fsn,v.url) for v in candidates)))
            now=time.monotonic()
            if signature!=previous:
                stable_since=now
                trace.event('size_dom_settling',count=len(candidates),seconds=SIZE_SETTLE_SECONDS)
            previous=signature
            return candidates if now-stable_since>=SIZE_SETTLE_SECONDS and trace.snapshot_quiet_ms>=SIZE_SETTLE_SECONDS*1000 else False
        trace.step('extract_size_links')
        result = WebDriverWait(driver,timeout,poll_frequency=.25).until(find)
        (trace.folder/'discovered-sizes.json').write_text(json.dumps({'validation_status':'source_page_links_checked','candidates':[asdict(v) for v in result]},indent=2),encoding='utf-8')
        trace.event('sizes_discovered',count=len(result))
        document_id=trace.snapshot_document
        if capture_page:
            trace.step('capture_html')
            html=capture_html(driver,trace)
            (trace.folder/'page.html').write_text(html,encoding='utf-8',errors='backslashreplace')
        final=read_live_size_links(driver,url,trace)
        if not final or trace.snapshot_document!=document_id or trace.snapshot_quiet_ms<SIZE_SETTLE_SECONDS*1000 or {(v.size,v.fsn,v.url) for v in final}!={(v.size,v.fsn,v.url) for v in result}:
            raise ValueError('Source page changed during capture; no mapping was accepted.')
        (trace.folder/'mapping-verification.json').write_text(json.dumps({
            'status':'source_page_links_checked','method':'same_anchor_atomic_snapshot',
            'source_url':url,'destination_pages_opened':0},indent=2),encoding='utf-8')
        return (result,html) if capture_page else result
    except Exception as exc:
        trace.failure(exc)
        browser_snapshot(driver,trace)
        raise
    finally:
        try:
            driver.quit()
            trace.event('firefox_closed')
        except Exception as exc:
            trace.event('firefox_close_failed',error=str(exc))
        finally:
            close_service()


def process_product(folder, url=None, html_path=None, base_url=None, sizes_only=False, known=None, headless=False):
    trace=ExtractionTrace(folder,url or base_url)
    try:
        return _process_product(folder,url,html_path,base_url,sizes_only,trace,known,headless)
    except Exception as exc:
        trace.failure(exc)
        raise


def _process_product(folder, url, html_path, base_url, sizes_only, trace, known=None, headless=False):
    trace.step('read_saved_html' if html_path else 'start_browser_extraction')
    if html_path:
        html=html_path.read_text(encoding='utf-8-sig')
        variants=extract_html(html,base_url)
    else:
        product_identity(url)
        variants,html=extract_live(url,folder,capture_page=True,trace=trace,headless=headless)
    variants,duplicates=unique_variants(variants,known or {})
    trace.event('extraction_deduplicated',new=len(variants),duplicates=duplicates)
    folder.mkdir(parents=True,exist_ok=True)
    report={'source_url':url or base_url,
            'source_fsn':product_identity(url or base_url) if url or base_url else None,
            'source_html':str(html_path) if html_path else None,
            'captured_at':datetime.now(timezone.utc).isoformat(),'variants':[asdict(v) for v in variants]}
    report['validation_status']='saved_html_links_checked' if html_path else 'source_page_links_checked'
    report['duplicate_count']=duplicates
    if not variants:
        report['extraction_status']='duplicate'
        trace.event('all_fsns_already_extracted')
        return report
    report_path=folder/'sizes.json'
    trace.step('save_size_mappings',count=len(variants))
    report_path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    if not sizes_only:
        from cover_image import first_cover_candidates, download_cover, associate_cover
        try:
            trace.step('identify_first_cover')
            candidates=first_cover_candidates(html,url or base_url,html_path)
            trace.step('download_cover',candidates=candidates)
            cover=download_cover(candidates,folder,url or base_url)
            trace.step('associate_cover')
            associate_cover(report,folder,cover)
        except Exception as exc:
            report['cover_error']=str(exc)
            raise
        finally:
            report_path.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(f'Cover associated with {len(variants)} size/FSN pairs.')
    print('SIZE\tFSN\tURL')
    for variant in variants:print(f'{variant.size}\t{variant.fsn}\t{variant.url}')
    print(f'Saved {len(variants)} {"size mappings"} to {report_path}')
    trace.step('completed',size_count=len(variants))
    return report


def save_error(folder):
    import traceback
    folder.mkdir(parents=True,exist_ok=True)
    if not (folder/'error.txt').is_file():
        (folder/'error.txt').write_text(traceback.format_exc(),encoding='utf-8')


def process_urls(urls, folder, sizes_only=False, headless=False):
    """Publish unique successes and retain only traces for failed extractions."""
    root=Path(folder).resolve().parent;run_id=Path(folder).name
    migrate_legacy_successes(root)
    known=existing_fsns(root)
    summary_folder=root/'traces'/run_id
    summary_folder.mkdir(parents=True,exist_ok=True)
    summary={'total':len(urls),'completed':0,'failed':0,'duplicates':0,'products':[]}
    for index,url in enumerate(urls,1):
        fsn=product_identity(url);name=f'{index:03d}_{fsn}'
        target=root/'.work'/run_id/name
        target.mkdir(parents=True,exist_ok=True)
        entry={'source_url':url,'source_fsn':fsn}
        print(f'\n[{index}/{len(urls)}] {url}')
        try:
            report=process_product(target,url=url,sizes_only=sizes_only,known=known,headless=headless)
            fresh=report['variants']
            additions={row['fsn']:row['size'] for row in fresh}
            success,logs=publish(root,target,run_id,name,report=report)
            summary['duplicates']+=report.get('duplicate_count',0)
            if fresh:
                entry.update(state='completed',size_count=len(fresh))
                summary['completed']+=1
                known.update(additions)
                if success:entry['sizes']=str((success/'sizes.json').relative_to(root))
            else:entry.update(state='duplicate',size_count=0)
            entry['folder']=str((success or logs).relative_to(root))
            entry['log']=str((logs/'trace.log').relative_to(root))
        except Exception as exc:
            save_error(target)
            _,logs=publish(root,target,run_id,name,error=True)
            entry.update(state='failed',error=str(exc),folder=str(logs.relative_to(root)),trace=str((logs/'error.txt').relative_to(root)))
            summary['failed']+=1
            print(f'Failed: {exc}. Continuing to the next URL.',file=sys.stderr)
        summary['products'].append(entry)
        (summary_folder/'batch-summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(f"\nFinished: {summary['completed']} completed, {summary['failed']} failed, {summary['duplicates']} duplicate FSNs skipped. Results: {root}")
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group()
    source.add_argument('--html',type=Path,help='Extract saved HTML without opening Firefox')
    source.add_argument('--url',help='Extract one explicitly provided buyer product URL')
    source.add_argument('--session',type=Path,help='Read all product tabs from this saved Firefox session')
    parser.add_argument('--base-url',help='Original product URL for saved HTML')
    parser.add_argument('--profile',help='Firefox profile name or folder (otherwise prompted)')
    parser.add_argument('--output',type=Path,default=ROOT/'results')
    parser.add_argument('--sizes-only',action='store_true',help='Extract URLs/FSNs without downloading covers')
    parser.add_argument('--headless',action='store_true',help='Run controlled Firefox in background without a browser window')
    args=parser.parse_args()
    folder=args.output/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    try:
        if args.html:
            root=args.output.resolve();run_id=folder.name
            target=root/'.work'/run_id/'saved_html';target.mkdir(parents=True,exist_ok=True)
            try:
                migrate_legacy_successes(root)
                report=process_product(target,html_path=args.html,base_url=args.base_url,sizes_only=args.sizes_only,known=existing_fsns(root))
                success,logs=publish(root,target,run_id,'saved_html',report=report)
                print(f'Published result: {success or logs}')
                return 0
            except Exception:
                save_error(target);publish(root,target,run_id,'saved_html',error=True)
                raise
        if args.url:
            urls=[args.url]
            product_identity(args.url)
        else:
            if args.session:
                session=args.session
            else:
                profiles=firefox_profiles(Path(os.getenv('APPDATA',Path.home()/'AppData/Roaming'))/'Mozilla/Firefox')
                profile=args.profile or prompt_profile(profiles)
                if profile is None:return 0
                session,name=choose_session(profiles,str(profile))
                print(f'Profile: {name}; saved session: {session.name}. Saved tabs can lag behind Firefox.')
            urls=product_tab_urls(tab_urls(read_session(session)))
        print(f'Processing all {len(urls)} product URLs sequentially. Existing Firefox tabs stay untouched.')
        summary=process_urls(urls,folder,args.sizes_only,headless=args.headless)
        return 1 if summary['failed'] else 0
    except Exception as exc:
        error_folder=args.output/'failed'/folder.name/'run'
        ExtractionTrace(error_folder,args.url or args.base_url).failure(exc)
        print(f'Extraction failed: {exc}\nTrace: {error_folder/"error.txt"}',file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(main())
