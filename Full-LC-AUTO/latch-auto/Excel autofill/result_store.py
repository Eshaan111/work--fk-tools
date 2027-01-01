"""Durable successful extractions, trace-only failures, and FSN de-duplication."""
import json
from pathlib import Path
import shutil
import re


def checked_rows(report):
    from extract_sizes import product_identity,variants_from_links
    rows=report.get('variants',[])
    if not rows:raise ValueError('Empty successful extraction.')
    reference=report.get('source_url') or rows[0]['url']
    parsed=variants_from_links([(r['size'],r['url']) for r in rows],reference)
    if len(parsed)!=len(rows):raise ValueError('Duplicate/excluded rows in stored success.')
    for row in rows:
        if product_identity(row['url'])!=row['fsn']:raise ValueError('Stored FSN differs from its own URL.')
    return rows


def existing_fsns(root):
    known={}
    def add(fsn,size):
        size=str(size)
        from mapping_validation import validate_size_label
        if not re.fullmatch('[A-Z0-9]{16}',str(fsn)):raise ValueError('Invalid FSN in saved extraction/common Excel.')
        validate_size_label(size)
        if fsn in known and known[fsn]!=size:raise ValueError(f'Existing results conflict on size for FSN {fsn}.')
        known[fsn]=size
    for path in (Path(root)/'success').glob('*/sizes.json'):
        report=json.loads(path.read_text(encoding='utf-8'))
        for row in checked_rows(report):add(row['fsn'],row['size'])
    workbook=Path(root)/'labeled_sizes.xlsx'
    if workbook.is_file():
        from openpyxl import load_workbook
        book=load_workbook(workbook,read_only=True,data_only=False)
        try:
            rows=iter(book.active.values)
            if next(rows,None)!=('FSN','SIZE','VERTICAL'):raise ValueError('Common Excel must have FSN, SIZE, VERTICAL columns.')
            for fsn,size,vertical in rows:
                if fsn:add(str(fsn),size)
        finally:book.close()
    return known


def unique_variants(variants,known):
    fresh=[];duplicates=0;seen=dict(known)
    for variant in variants:
        if variant.fsn in seen:
            if seen[variant.fsn]!=variant.size:
                raise ValueError(f'FSN {variant.fsn} previously had size {seen[variant.fsn]}, now {variant.size}; result rejected.')
            duplicates+=1
        else:
            fresh.append(variant);seen[variant.fsn]=variant.size
    return fresh,duplicates


def publish(root,stage,run_id,name,report=None,error=False):
    """Keep covers/mappings only for success, text diagnostics separately."""
    root=Path(root).resolve();stage=Path(stage).resolve()
    if not stage.is_relative_to(root) or stage==root:raise ValueError('Unsafe staging location.')
    trace_folder=root/('failed' if error else 'traces')/run_id/name
    trace_folder.mkdir(parents=True,exist_ok=True)
    for path in stage.iterdir():
        if path.is_file() and (path.suffix in {'.log','.txt','.jsonl'} or path.name in {'error.json','mapping-verification.json'}):
            shutil.copy2(path,trace_folder/path.name)
    target=None
    if report is not None and report.get('variants') and not error and report.get('cover',{}).get('path'):
        target=root/'success'/f'{run_id}_{name}'
        target.mkdir(parents=True,exist_ok=False)
        cover=report.get('cover',{}).get('path')
        if cover:
            path=(stage/cover).resolve()
            if not path.is_relative_to(stage) or not path.is_file():raise ValueError('Success cover is missing or invalid.')
            shutil.copy2(path,target/path.name)
        report['extraction_status']='success'
        report['trace_folder']=str(trace_folder.relative_to(root))
        (target/'sizes.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    elif report is not None and report.get('variants') and not error:
        (trace_folder/'sizes-only.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    shutil.rmtree(stage)
    return target,trace_folder


def migrate_legacy_successes(root):
    """Import only explicitly completed old batch items; leave originals intact."""
    root=Path(root)
    for name in ('success','failed','traces'):(root/name).mkdir(parents=True,exist_ok=True)
    known=existing_fsns(root)
    def migration_issue(path,exc):
        with (root/'traces'/'migration.log').open('a',encoding='utf-8') as stream:
            stream.write(f'{path}: {exc}\n')
    for summary_path in root.glob('*/batch-summary.json'):
        if summary_path.parent.name in {'success','failed','traces','.work'}:continue
        try:summary=json.loads(summary_path.read_text(encoding='utf-8'))
        except (ValueError,OSError) as exc:
            migration_issue(summary_path,exc);continue
        for entry in summary.get('products',[]):
            if entry.get('state')!='completed':continue
            path=summary_path.parent/entry.get('sizes',f"{entry['folder']}/sizes.json")
            if not path.resolve().is_relative_to(summary_path.parent.resolve()):continue
            if not path.is_file():continue
            try:report=json.loads(path.read_text(encoding='utf-8'))
            except (ValueError,OSError) as exc:
                migration_issue(path,exc);continue
            if report.get('cover_error') or not report.get('variants'):continue
            try:
                variants=checked_rows(report)
            except (ValueError,KeyError,TypeError):
                continue
            cover_names={v.get('cover_image') for v in variants}
            if not cover_names or None in cover_names:continue
            # Older versions copied the same source cover under every FSN.
            # Collapse those copies only when their bytes actually agree.
            cover=(path.parent/(report.get('cover',{}).get('path') or next(iter(cover_names)))).resolve()
            if not cover.is_relative_to(path.parent.resolve()) or not cover.is_file():continue
            cover_bytes=cover.read_bytes()
            cover_copies=[(path.parent/name).resolve() for name in cover_names]
            if any(not item.is_relative_to(path.parent.resolve()) or not item.is_file() or item.read_bytes()!=cover_bytes for item in cover_copies):continue
            try:
                from PIL import Image
                with Image.open(cover) as image:image.verify()
            except Exception:continue
            fresh=[]
            for row in variants:
                if row['fsn'] in known:
                    if known[row['fsn']]!=row['size']:raise ValueError('Conflicting size in old successful results.')
                else:fresh.append(row)
            if not fresh:continue
            target=root/'success'/f'legacy_{summary_path.parent.name}_{path.parent.name}'
            target.mkdir(parents=True,exist_ok=False)
            shutil.copy2(cover,target/cover.name)
            report['variants']=[{**row,'cover_image':cover.name} for row in fresh]
            report['cover']={'path':cover.name};report['extraction_status']='success'
            (target/'sizes.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            for row in fresh:known[row['fsn']]=row['size']
