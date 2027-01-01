"""Label extracted product groups using their original cover and export 3 columns."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk, ImageOps
from extract_sizes import product_identity, variants_from_links
from result_store import migrate_legacy_successes
from excel_schema import HEADERS,check_headers,test_url

ROOT=Path(__file__).resolve().parent
CODES={'BE':'BEIGE BAGGY','BS':'BLACK STRAIGHT','WS':'WHITE STRAIGHT','BB':'BLACK BAGGY',
       'GB':'GREY BAGGY','WB':'WHITE BAGGY','IB':'ICE BAGGY'}


def vertical_name(code):
    code=''.join(str(code).upper().split())
    if code not in CODES:raise ValueError('Use BE, BS, WS, BB, GB, WB, or IB.')
    return CODES[code]


@dataclass(frozen=True)
class ProductGroup:
    key: str
    report: Path
    cover: Path
    variants: tuple
    fingerprint: str


def load_groups(source, success_only=False):
    source=Path(source).resolve()
    paths=[source] if source.is_file() else sorted(source.glob('*/sizes.json'))
    if source.is_dir() and (source/'sizes.json').is_file():paths.insert(0,source/'sizes.json')
    groups=[];issues=[]
    for path in paths:
        try:
            raw=path.read_bytes();report=json.loads(raw)
            if success_only and report.get('extraction_status')!='success':continue
            variants=report.get('variants',[])
            if not variants:raise ValueError('No completed size mappings.')
            reference=report.get('source_url') or variants[0]['url']
            verified=variants_from_links([(v['size'],v['url']) for v in variants],reference)
            # Never pair independently sorted lists: validate each stored row.
            for row in variants:
                if row['fsn']!=product_identity(row['url']):raise ValueError('Stored FSN does not match its own URL.')
            if len(verified)!=len(variants):raise ValueError('Duplicate or excluded variants in report.')
            cover_names={v.get('cover_image') for v in variants}
            if len(cover_names)!=1 or not next(iter(cover_names)):raise ValueError('One shared original cover is required.')
            cover=(path.parent/next(iter(cover_names))).resolve()
            if not cover.is_relative_to(path.parent.resolve()) or not cover.is_file():raise ValueError('Cover image is missing or outside the product folder.')
            with Image.open(cover) as image:image.verify()
            fingerprint=hashlib.sha256(raw+cover.read_bytes()).hexdigest()
            groups.append(ProductGroup(str(path.resolve()),path,cover,tuple(verified),fingerprint))
        except Exception as exc:issues.append(f'{path}: {exc}')
    if not groups:raise ValueError('No labelable product groups found.\n'+'\n'.join(issues))
    return groups,issues


def build_rows(groups, labels):
    rows=[];seen={}
    for group in groups:
        code=labels.get(group.key)
        if not code:continue
        vertical=vertical_name(code)
        for variant in group.variants:
            value=(variant.size,vertical)
            if variant.fsn in seen:
                if seen[variant.fsn]!=value:raise ValueError(f'FSN {variant.fsn} has a conflicting size or vertical. Correct the labels before exporting.')
                continue
            seen[variant.fsn]=value
            rows.append((variant.fsn,variant.size,vertical))
    return rows


def owned_excel_values(path):
    """Ignore independent E+ cells when detecting external edits."""
    from openpyxl import load_workbook
    path=Path(path)
    if not path.exists():return None
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        sheet=book['Labels']
        return tuple((number,tuple(row)) for number,row in enumerate(
            sheet.iter_rows(min_col=1,max_col=4,values_only=True),1) if any(value is not None for value in row))
    finally:book.close()


def write_excel(path, rows):
    """Update A-D in place; preserve E+, row locations, and existing layout."""
    from openpyxl import Workbook,load_workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils.cell import range_boundaries,get_column_letter
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    before=path.read_bytes() if path.exists() else None
    workbook=load_workbook(path,data_only=False) if before is not None else Workbook()
    temporary=None
    try:
        if before is None:
            sheet=workbook.active;sheet.title='Labels'
        else:
            sheet=workbook['Labels'];check_headers(tuple(cell.value for cell in sheet[1]))
        positions={}
        last=1
        for number in range(2,sheet.max_row+1):
            fsn=sheet.cell(number,1).value
            if fsn:
                if fsn in positions:raise ValueError('Duplicate FSN rows in existing Excel; no rows changed.')
                positions[fsn]=number;last=number
        incoming={row[0] for row in rows}
        if len(incoming)!=len(rows):raise ValueError('Duplicate FSNs in pending save.')
        if not set(positions).issubset(incoming):raise ValueError('Refusing to remove existing FSN rows.')
        for column,header in enumerate(HEADERS,1):
            cell=sheet.cell(1,column)
            if cell.value!=header:
                cell.value=header
                cell.font=Font(name='Calibri',size=11,bold=True,color='FFFFFF')
                cell.fill=PatternFill('solid',fgColor='17352D')
        for row in rows:
            fresh=row[0] not in positions
            if fresh:
                last+=1;positions[row[0]]=last
            number=positions[row[0]]
            link=test_url(row[0])
            for column,value in enumerate(tuple(row)+(link,),1):
                cell=sheet.cell(number,column)
                # Preserve existing user formatting; only values in A-D change.
                cell.value=value
                if fresh:cell.number_format='@'
            cell=sheet.cell(number,4);cell.hyperlink=link;cell.style='Hyperlink'
            cell.alignment=Alignment(wrap_text=True,vertical='center')
            if before is None:sheet.row_dimensions[number].height=32
        if before is None:
            for column,width in [('A',24),('B',12),('C',25),('D',65)]:sheet.column_dimensions[column].width=width
            sheet.freeze_panes='A2'
            sheet.auto_filter.ref=f'A1:D{last}'
        elif sheet.auto_filter.ref:
            min_col,min_row,max_col,max_row=range_boundaries(sheet.auto_filter.ref)
            sheet.auto_filter.ref=f'{get_column_letter(min_col)}{min_row}:{get_column_letter(max_col)}{max(max_row,last)}'
        with tempfile.NamedTemporaryFile(dir=path.parent,suffix='.xlsx',delete=False) as stream:temporary=Path(stream.name)
        workbook.save(temporary)
        current=path.read_bytes() if path.exists() else None
        if current!=before:raise ValueError('Workbook changed during save; newer changes were not overwritten.')
        os.replace(temporary,path);temporary=None
    finally:
        workbook.close()
        if temporary:temporary.unlink(missing_ok=True)


class LabelSession:
    def __init__(self,source=None):
        automatic=source is None
        self.source=Path(source or ROOT/'results').resolve()
        if automatic or (self.source/'success').is_dir():
            migrate_legacy_successes(self.source)
            (self.source/'success').mkdir(parents=True,exist_ok=True)
            self.groups,self.issues=load_groups(self.source/'success',success_only=True)
        else:
            self.groups,self.issues=load_groups(self.source)
        self.folder=self.source.parent if self.source.is_file() else self.source
        self.state_path=self.folder/'label-progress.json'
        self.labels={};self.output=self.folder/'labeled_sizes.xlsx'
        self.existing_rows=[]
        if self.output.is_file():
            from openpyxl import load_workbook
            book=load_workbook(self.output,read_only=True,data_only=False)
            try:
                rows=iter(book.active.values)
                if book.sheetnames!=['Labels']:raise ValueError('Common Excel must have a Labels sheet.')
                check_headers(next(rows,()))
                for record in rows:
                    fsn,size,vertical=record[:3]
                    if not fsn:continue
                    if vertical not in CODES.values():raise ValueError('Unknown vertical in common Excel.')
                    self.existing_rows.append((str(fsn),str(size),vertical))
            finally:book.close()
        if self.state_path.is_file():
            saved=json.loads(self.state_path.read_text(encoding='utf-8'))
            for group in self.groups:
                item=saved.get('labels',{}).get(group.key)
                if item and item.get('fingerprint')==group.fingerprint:
                    vertical_name(item['code']);self.labels[group.key]=item['code']
        existing={fsn:(size,vertical) for fsn,size,vertical in self.existing_rows}
        for group in self.groups:
            if all(v.fsn in existing and existing[v.fsn][0]==v.size for v in group.variants):
                verticals={existing[v.fsn][1] for v in group.variants}
                if len(verticals)==1:
                    self.labels[group.key]=next(code for code,value in CODES.items() if value in verticals)
        self.output_stamp=self.output.read_bytes() if self.output.exists() else None
        self.output_owned=owned_excel_values(self.output)

    def save_label(self,group,code):
        normalized=''.join(code.upper().split());vertical_name(normalized)
        # Ensure the image and mapping shown to the user did not change on disk.
        current=hashlib.sha256(group.report.read_bytes()+group.cover.read_bytes()).hexdigest()
        if current!=group.fingerprint:raise ValueError('The source image/mappings changed. Reopen this extraction before labeling.')
        current_output=self.output.read_bytes() if self.output.exists() else None
        if current_output!=self.output_stamp:
            try:owned=owned_excel_values(self.output)
            except Exception:raise ValueError('The output workbook changed outside this session; it was not overwritten.')
            if owned!=self.output_owned:raise ValueError('The output workbook changed outside this session; it was not overwritten.')
        next_labels={**self.labels,group.key:normalized}
        previous_vertical=vertical_name(self.labels[group.key]) if group.key in self.labels else None
        new_rows=build_rows([group],{group.key:normalized})
        rows=list(self.existing_rows)
        existing={fsn:(size,vertical) for fsn,size,vertical in rows}
        positions={row[0]:index for index,row in enumerate(rows)}
        for fsn,size,vertical in new_rows:
            if fsn in existing:
                old_size,old_vertical=existing[fsn]
                if old_size!=size:raise ValueError(f'FSN {fsn} has a conflicting size in common Excel.')
                if old_vertical!=vertical:
                    if previous_vertical is None or old_vertical!=previous_vertical:
                        raise ValueError(f'FSN {fsn} has a conflicting vertical in common Excel; this product does not own that saved label.')
                    rows[positions[fsn]]=(fsn,size,vertical)
                    existing[fsn]=(size,vertical)
                continue  # Integrity guard; extraction owns duplicate filtering.
            rows.append((fsn,size,vertical));existing[fsn]=(size,vertical)
        write_excel(self.output,rows)
        self.output_stamp=self.output.read_bytes()
        self.output_owned=owned_excel_values(self.output)
        self.labels=next_labels
        self.existing_rows=rows
        state={'output':self.output.name,'labels':{g.key:{'code':self.labels[g.key],'fingerprint':g.fingerprint}
                                                for g in self.groups if g.key in self.labels}}
        temp=self.state_path.with_suffix('.tmp')
        temp.write_text(json.dumps(state,indent=2),encoding='utf-8');os.replace(temp,self.state_path)
        return len(rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',nargs='?',type=Path,help='Extraction batch/product folder or sizes.json')
    args=parser.parse_args()
    root=tk.Tk();root.title('Label sizes');root.geometry('950x780');root.minsize(760,650)
    root.configure(bg='#f3efe7')
    try:session=LabelSession(args.source)
    except Exception as exc:messagebox.showerror('Cannot load extraction',str(exc),parent=root);root.destroy();return
    # Include saved products so mistakes can be corrected after restarting too.
    queue_groups=list(session.groups)
    frame=ttk.Frame(root,padding=18);frame.pack(fill='both',expand=True)
    heading=tk.StringVar();sizes=tk.StringVar();filename=tk.StringVar();code=tk.StringVar();status=tk.StringVar()
    ttk.Label(frame,textvariable=heading,font=('Segoe UI Semibold',16)).pack(anchor='w')
    image_label=ttk.Label(frame,anchor='center');image_label.pack(fill='both',expand=True,pady=12)
    ttk.Label(frame,textvariable=sizes,font=('Segoe UI Semibold',12),wraplength=850).pack(anchor='w')
    ttk.Label(frame,textvariable=filename,wraplength=850).pack(anchor='w',pady=(8,12))
    ttk.Label(frame,text='Vertical code — Enter saves; Left / Right arrows browse products',font=('Segoe UI Semibold',11)).pack(anchor='w')
    entry=ttk.Entry(frame,textvariable=code,font=('Segoe UI',16),width=12);entry.pack(anchor='w',pady=6)
    ttk.Label(frame,text='BE Beige baggy   BS Black straight   WS White straight   BB Black baggy\nGB Grey baggy   WB White baggy   IB Ice baggy',wraplength=850).pack(anchor='w')
    ttk.Label(frame,textvariable=status,wraplength=850).pack(anchor='w',pady=10)
    buttons=ttk.Frame(frame);buttons.pack(fill='x')
    state={'index':next((i for i,g in enumerate(queue_groups) if g.key not in session.labels),0),'photo':None,'drafts':{}}
    def show():
        group=queue_groups[state['index']]
        heading.set(f'Product {state["index"]+1} / {len(queue_groups)} — {group.report.parent.name}')
        sizes.set('Available sizes: '+', '.join(v.size for v in group.variants))
        filename.set(f'Image filename: {group.cover.name}\n{group.cover}')
        with Image.open(group.cover) as image:
            preview=ImageOps.exif_transpose(image).copy();preview.thumbnail((700,420))
        state['photo']=ImageTk.PhotoImage(preview);image_label.configure(image=state['photo'])
        saved=session.labels.get(group.key,'')
        code.set(state['drafts'].get(group.key,saved));entry.focus_set();entry.selection_range(0,'end')
        status.set(f'{len(session.labels)} / {len(session.groups)} labeled. Saved here: {saved or "not labeled"}. Output: {session.output.name}')
    def move(delta):
        state['drafts'][queue_groups[state['index']].key]=code.get()
        state['index']=(state['index']+delta)%len(queue_groups);show()
    def save(event=None):
        editing=queue_groups[state['index']].key in session.labels
        try:count=session.save_label(queue_groups[state['index']],code.get())
        except Exception as exc:messagebox.showerror('Label not saved',str(exc),parent=root);return
        state['drafts'].pop(queue_groups[state['index']].key,None)
        pending=[i for i,g in enumerate(queue_groups) if g.key not in session.labels]
        if pending:
            state['index']=next((i for i in pending if i>state['index']),pending[0]);show()
        else:
            show();status.set(f'{"Correction saved" if editing else "Complete"}: {count} rows in {session.output}. Left / Right to review.')
            if not editing:messagebox.showinfo('Excel saved',f'{count} rows saved.\n{session.output}',parent=root)
    ttk.Button(buttons,text='Previous',command=lambda:move(-1)).pack(side='left')
    ttk.Button(buttons,text='Save vertical & next',command=save).pack(side='left',padx=10)
    ttk.Button(buttons,text='Next',command=lambda:move(1)).pack(side='left')
    ttk.Button(buttons,text='Open Excel',command=lambda:os.startfile(str(session.output)) if session.output.exists() else None).pack(side='right')
    entry.bind('<Return>',save)
    def arrow(delta):
        def navigate(event=None):
            move(delta)
            return 'break'
        return navigate
    for widget in (root,entry):
        widget.bind('<Left>',arrow(-1))
        widget.bind('<Right>',arrow(1))
    show()
    if session.issues:messagebox.showwarning('Some products were skipped','\n'.join(session.issues),parent=root)
    root.mainloop()


if __name__=='__main__':main()
