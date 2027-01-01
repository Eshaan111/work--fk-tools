"""Per-product stage logs and recoverable Firefox HTML capture."""
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import traceback


class ExtractionTrace:
    def __init__(self, folder, url=None):
        self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True)
        self.url=url;self.stage='starting'

    def event(self, event, **details):
        record={'time':datetime.now(timezone.utc).isoformat(),'stage':self.stage,
                'event':event,'source_url':self.url,**details}
        with (self.folder/'trace.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(record,ensure_ascii=True,default=str)+'\n')
        with (self.folder/'trace.log').open('a',encoding='utf-8',errors='backslashreplace') as stream:
            stream.write(f"{record['time']} [{self.stage}] {event} {details}\n")

    def step(self, name, **details):
        self.stage=name;self.event('step',**details)

    def failure(self, exc):
        detail={'stage':self.stage,'source_url':self.url,'exception_type':type(exc).__name__,
                'message':str(exc),'traceback':''.join(traceback.format_exception(type(exc),exc,exc.__traceback__))}
        (self.folder/'error.json').write_text(json.dumps(detail,indent=2,ensure_ascii=True),encoding='utf-8')
        (self.folder/'error.txt').write_text(f'Stage: {self.stage}\nURL: {self.url}\n\n'+detail['traceback'],encoding='utf-8',errors='backslashreplace')
        self.event('failure',**detail)


def capture_html(driver, trace):
    try:
        return driver.page_source
    except Exception as exc:
        trace.event('page_source_failed_using_base64_fallback',error=str(exc),exception_type=type(exc).__name__)
    # Avoid passing raw DOM Unicode through Firefox's failing page-source JSON
    # serialization. TextEncoder handles Unicode, including unpaired surrogates.
    encoded=driver.execute_script('''
        const bytes = new TextEncoder().encode(document.documentElement.outerHTML);
        let binary = '';
        for (let i = 0; i < bytes.length; i += 8192) {
            binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
        }
        return btoa(binary);
    ''')
    if not isinstance(encoded,str):raise ValueError('Firefox HTML fallback did not return base64 text.')
    html=base64.b64decode(encoded,validate=True).decode('utf-8')
    trace.event('html_base64_fallback_succeeded',characters=len(html))
    return html


def browser_snapshot(driver, trace):
    for label, operation in (
        ('current_url',lambda:trace.event('browser_state',current_url=driver.current_url)),
        ('html',lambda:(trace.folder/'error-page.html').write_text(capture_html(driver,trace),encoding='utf-8',errors='backslashreplace')),
        ('screenshot',lambda:driver.save_screenshot(str(trace.folder/'error-page.png'))),
    ):
        try:
            result=operation()
            if label=='screenshot' and result is False:raise RuntimeError('Firefox returned false while saving screenshot.')
            trace.event('snapshot_saved',kind=label)
        except Exception as exc:
            trace.event('snapshot_failed',kind=label,error=str(exc))
