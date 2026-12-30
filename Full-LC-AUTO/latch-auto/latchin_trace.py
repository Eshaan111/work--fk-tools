"""Persistent local run events and diagnostic snapshots on failure."""

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import time
import traceback


class RunTrace:
    def __init__(self, directory: Path):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.folder=self.directory/'runs'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.folder.mkdir(parents=True)
        self.log_path=self.folder/'trace.log'
        self.json_path=self.folder/'trace.jsonl'
        self.started=time.monotonic()
        self.step='starting'
        self.failures=0
        self.entered_skus={}
        self.lock=threading.RLock()
        (self.directory/'latest_run.txt').write_text(str(self.folder),encoding='utf-8')

    def task_data(self,task):
        if task is None:return {}
        row=task.row
        return {'account':task.account,'row':row.number,'fsn':row.fsn,'size':row.size,'vertical':row.vertical,'brand':row.brand}

    def event(self,kind,task=None,value=None):
        with self.lock:
            if kind=='step':
                self.step=str(value)
                if task is not None and self.step.startswith('sku_entered:'):
                    self.entered_skus[(task.account,task.row.number)]=self.step.split(':',1)[1]
            record={'time':datetime.now(timezone.utc).isoformat(),'elapsed_seconds':round(time.monotonic()-self.started,3),
                    'event':kind,'step':self.step,**self.task_data(task)}
            if value is not None:
                record['detail']=asdict(value) if is_dataclass(value) else str(value)
            line=json.dumps(record,ensure_ascii=False,default=str)
            with self.json_path.open('a',encoding='utf-8') as file:file.write(line+'\n')
            context=' / '.join(str(record[key]) for key in ('account','fsn','size') if key in record)
            with self.log_path.open('a',encoding='utf-8') as file:
                file.write(f"{record['time']} [{kind.upper()}] [{self.step}] {context}\n")
                if value is not None:file.write(str(record['detail'])+'\n')

    def failure(self,driver,task,kind,message,exception=None):
        self.failures+=1
        name=f'{self.failures:03d}_{task.account if task else "run"}_row{task.row.number if task else 0}'
        name=re.sub(r'[^A-Za-z0-9_-]','_',name)
        folder=self.folder/name
        folder.mkdir()
        detail={'event':kind,'step':self.step,'message':str(message),**self.task_data(task)}
        if task is not None:
            detail['entered_sku']=self.entered_skus.get((task.account,task.row.number),'')
        if exception is not None:
            detail['exception_type']=type(exception).__name__
            detail['traceback']=''.join(traceback.format_exception(type(exception),exception,exception.__traceback__))
        snapshot_errors=[]
        if driver is not None:
            for label,operation in (
                ('url',lambda:detail.update(url=driver.current_url)),
                ('html',lambda:(folder/'page.html').write_text(driver.page_source,encoding='utf-8')),
                ('screenshot',lambda:driver.save_screenshot(str(folder/'page.png'))),
            ):
                try:operation()
                except Exception as exc:snapshot_errors.append(f'{label}: {type(exc).__name__}: {exc}')
        if snapshot_errors:detail['snapshot_errors']=snapshot_errors
        (folder/'error.json').write_text(json.dumps(detail,indent=2,ensure_ascii=False,default=str),encoding='utf-8')
        text=(f"Step: {self.step}\nAccount: {detail.get('account','')}\nFSN: {detail.get('fsn','')}\n"
              f"Size: {detail.get('size','')}\nSKU: {detail.get('entered_sku','')}\n\n{message}\n\n{detail.get('traceback','')}\nTrace: {self.log_path}\nSnapshots: {folder}\n")
        (folder/'error.txt').write_text(text,encoding='utf-8')
        with (self.folder/'errors-summary.txt').open('a',encoding='utf-8') as summary:
            summary.write(text+'\n'+'-'*60+'\n')
        (self.directory/'last_run_error.txt').write_text(text,encoding='utf-8')
        self.event('failure_trace',task,text)
        return text
