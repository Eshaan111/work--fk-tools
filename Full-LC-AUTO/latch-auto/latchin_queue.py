"""Automatic two-account latching with confirmed DONE tracking."""

from dataclasses import dataclass
from pathlib import Path
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

from latchin_automation import PROJECT_ROOT, VariantAlreadyExists, load_profiles, run_latchin_flow
from latchin_form import EXCEL_INPUT_CACHE, TEMPLATE_PATH
from latchin_jobs import ACCOUNTS, DEFAULT_QUEUE_PATH, QUEUE_INPUT_CACHE, build_plan, mark_task_done, mark_task_already_exists, refresh_task
from latchin_submit import close_success_popup, submit_with_mrp_retry
from latchin_trace import RunTrace


def account_profiles(profiles: dict[str, Path], laptop: str, accounts=ACCOUNTS) -> dict[str, Path]:
    result = {}
    for account in accounts:
        key = f'{laptop} / {account}'
        path = profiles.get(key)
        if path is None or not path.is_dir():
            raise ValueError(f'Firefox profile missing for {key}. No other account will be substituted.')
        result[account] = path
    return result


class BrowserSetupError(RuntimeError):
    def __init__(self,driver,error):
        super().__init__(f'Firefox opened but setup failed: {error}')
        self.driver=driver


def create_firefox(profile: Path, account: str):
    options = Options()
    options.add_argument('-profile')
    options.add_argument(str(profile))
    if os.getenv('FIREFOX_BINARY'):
        options.binary_location = os.environ['FIREFOX_BINARY']
    arguments = {'log_output': str(PROJECT_ROOT / 'run_helpers' / f'latchin_{account}_firefox.log')}
    if os.getenv('GECKODRIVER_PATH'):
        arguments['executable_path'] = os.environ['GECKODRIVER_PATH']
    driver = webdriver.Firefox(options=options, service=Service(**arguments))
    try:
        driver.maximize_window()
        driver.set_page_load_timeout(60)
        return driver
    except Exception as exc:
        raise BrowserSetupError(driver,exc) from exc


@dataclass(frozen=True)
class RunSummary:
    completed: int
    failed: int
    skipped: int
    stopped: bool
    halt_reason: str = ''


def run_automatic_queue(tasks, queue_path, input_path, profiles, emit, stop,
                        driver_factory=create_firefox, execute=run_latchin_flow,
                        submitter=submit_with_mrp_retry, done_writer=mark_task_done,
                        popup_closer=close_success_popup, on_failure=None,
                        existing_writer=mark_task_already_exists):
    """Fill, submit, save DONE, close success, and advance without manual input."""
    driver = None
    active_account = None
    completed = failed = skipped = 0
    halt_reason = ''
    def failure(kind,task,message,exception=None):
        emit(kind,task,message)
        if on_failure is not None:
            on_failure(driver,task,kind,message,exception)
    try:
        for task in tasks:
            if stop.is_set():
                break
            emit('starting', task, None)
            emit('step',task,'read_queue_and_inputs')
            try:
                current = refresh_task(task, QUEUE_INPUT_CACHE.load(queue_path), EXCEL_INPUT_CACHE.load(input_path))
            except Exception as exc:
                halt_reason = f'Queue or input data needs attention: {exc}'
                failed += 1
                failure('error', task, halt_reason, exc)
                break
            if current is None:
                skipped += 1
                emit('skipped', task, 'Account is now DONE in Excel.')
                continue
            try:
                emit('step',current,'open_account_browser')
                if driver is not None and active_account != current.account:
                    driver.quit()
                    driver = None
                if driver is None:
                    driver = driver_factory(profiles[current.account], current.account)
                    active_account = current.account
            except Exception as exc:
                if isinstance(exc,BrowserSetupError):driver=exc.driver
                halt_reason = f'Could not start the {current.account.upper()} browser: {exc}'
                failed += 1
                failure('error', task, halt_reason, exc)
                break
            if stop.is_set():
                break
            try:
                progress=lambda step:emit('step',current,step)
                if execute is run_latchin_flow:
                    result = execute(driver, current.row.fsn, current.row.size, dict(current.values),progress=progress)
                else:
                    result = execute(driver, current.row.fsn, current.row.size, dict(current.values))
                entered_sku=getattr(result,'entered_sku','')
                if not isinstance(entered_sku,str) or not entered_sku.strip():
                    raise ValueError('The entered seller SKU was not captured. This task will not be submitted.')
                emit('filled', current, result)
            except VariantAlreadyExists as exc:
                emit('step', current, 'confirmed_existing_variant')
                try:
                    emit('step', current, 'save_existing_account_done')
                    existing_writer(queue_path, current)
                except Exception as save_error:
                    halt_reason = f'Variant already exists, but DONE could not be saved: {save_error}'
                    failure('tracking_error', current, halt_reason, save_error)
                    break
                completed += 1
                emit('already_exists', current, str(exc))
                # The next task opens its own tab; this task needs no submit
                # or newly generated SKU.
                continue
            except Exception as exc:
                failed += 1
                failure('error', task, str(exc), exc)
                continue
            if stop.is_set():
                break
            emit('submitting', current, None)
            try:
                submitted = submitter(driver, stop_requested=stop.is_set,progress=progress)
            except Exception as exc:
                failed += 1
                halt_reason = f'Submit failed or its result is unknown: {exc}. No automatic repeat.'
                failure('submit_error', task, halt_reason, exc)
                break
            if submitted.success_confirmed is not True:
                failed += 1
                emit('submitted', task, submitted)
                failure('submission_paused',task,submitted.message or f'Submission {submitted.state}; success not confirmed.')
                if submitted.state == 'blocked' and not stop.is_set():
                    continue
                halt_reason = submitted.message or 'Submission result was not confirmed. DONE is unchanged.'
                break
            # Even if Stop was clicked while Submit was pending, persist the
            # confirmed result and close its popup before leaving this task.
            try:
                emit('step',current,'save_account_done')
                done_writer(queue_path, current,entered_sku)
            except Exception as exc:
                halt_reason = f'Listing success confirmed for SKU {entered_sku}, but DONE/SKU could not be saved: {exc}. Do not resubmit this listing.'
                failure('tracking_error', task, halt_reason, exc)
                break
            completed += 1
            emit('completed', task, submitted)
            try:
                emit('step',current,'close_success_popup')
                popup_closer(driver)
            except Exception as exc:
                halt_reason = f'DONE is saved, but the success popup could not be closed: {exc}'
                failure('popup_error', task, halt_reason, exc)
                break
            emit('popup_closed', task, None)
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception as exc:
                if not halt_reason:
                    halt_reason = f'Browser cleanup failed: {exc}'
    return RunSummary(completed, failed, skipped, stop.is_set(), halt_reason)


def main():
    root = tk.Tk()
    root.title('LATCHIN AUTOMATION — account queue')
    root.geometry('1140x660')
    frame = ttk.Frame(root, padding=14)
    frame.pack(fill='both', expand=True)
    try:
        profiles, _ = load_profiles()
    except (ValueError, OSError, KeyError) as exc:
        messagebox.showerror('LATCHIN AUTOMATION', f'Could not load seller profiles:\n{exc}', parent=root)
        root.destroy()
        return
    laptops = sorted({key.split(' / ')[0] for key in profiles})
    laptop = tk.StringVar(value='ASUS' if 'ASUS' in laptops else laptops[0])
    account = tk.StringVar(value='Both')
    queue_path = tk.StringVar(value=str(DEFAULT_QUEUE_PATH))
    input_path = tk.StringVar(value=str(TEMPLATE_PATH))
    status = tk.StringVar(value='Load the queue. DONE accounts are skipped; input lookup uses Vertical + Size.')
    events = queue.Queue()
    stop = threading.Event()
    error_release = threading.Event()
    state = {'tasks': (), 'busy': False, 'closing': False, 'details': {}, 'trace': None, 'last_error': ''}
    file_widgets = []

    def file_row(row, label, variable):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=(0, 10))
        entry = ttk.Entry(frame, textvariable=variable)
        entry.grid(row=row, column=1, columnspan=3, sticky='ew', pady=4)
        def choose():
            selected = filedialog.askopenfilename(parent=root, filetypes=[('Excel workbooks', '*.xlsx')])
            if selected:
                variable.set(selected)
        browse = ttk.Button(frame, text='Browse', command=choose)
        browse.grid(row=row, column=4, padx=(8, 0))
        file_widgets.extend([entry, browse])

    file_row(0, 'Latch queue', queue_path)
    file_row(1, 'Field inputs', input_path)
    ttk.Label(frame, text='Computer').grid(row=2, column=0, sticky='w')
    laptop_box = ttk.Combobox(frame, textvariable=laptop, values=laptops, state='readonly', width=15)
    laptop_box.grid(row=2, column=1, sticky='w', pady=6)
    ttk.Label(frame, text='Accounts').grid(row=2, column=2, sticky='e')
    account_box = ttk.Combobox(frame, textvariable=account, values=['Both', 'SEEMA', 'PRABHU'], state='readonly', width=15)
    account_box.grid(row=2, column=3, sticky='w', padx=8)
    ttk.Label(frame, textvariable=status, wraplength=1050).grid(row=4, column=0, columnspan=5, sticky='w', pady=10)
    columns = ('row', 'account', 'fsn', 'size', 'vertical', 'brand', 'state')
    tree = ttk.Treeview(frame, columns=columns, show='headings')
    for name, width in zip(columns, (45, 75, 175, 50, 145, 115, 235)):
        tree.heading(name, text=name.title())
        tree.column(name, width=width)
    tree.grid(row=5, column=0, columnspan=5, sticky='nsew')
    scrollbar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
    scrollbar.grid(row=5, column=5, sticky='ns')
    tree.configure(yscrollcommand=scrollbar.set)
    frame.columnconfigure(1, weight=1)
    frame.columnconfigure(3, weight=1)
    frame.rowconfigure(5, weight=1)
    error_frame=ttk.LabelFrame(frame,text='Error details — kept open until you stop the run',padding=8)
    error_frame.grid(row=6,column=0,columnspan=6,sticky='ew',pady=(10,0))
    error_text=tk.Text(error_frame,height=8,wrap='word',state='disabled')
    error_text.pack(side='left',fill='both',expand=True)
    error_scroll=ttk.Scrollbar(error_frame,command=error_text.yview)
    error_scroll.pack(side='right',fill='y')
    error_text.configure(yscrollcommand=error_scroll.set)

    def display_error(text):
        state['last_error']=str(text)
        error_text.config(state='normal')
        error_text.delete('1.0','end')
        error_text.insert('1.0',str(text))
        error_text.config(state='disabled')

    def open_trace():
        trace=state['trace']
        target=trace.log_path if trace is not None else None
        if target is None:
            candidates=sorted((PROJECT_ROOT/'run_helpers'/'runs').glob('*/trace.log'))
            target=candidates[-1] if candidates else None
        if target is not None and target.is_file():
            os.startfile(str(target))
        else:
            messagebox.showinfo('Run trace','No application trace has been saved yet.',parent=root)

    def pause_on_failure(driver,task,kind,message,exception):
        context=f'{task.account.upper()} / {task.row.fsn} / size {task.row.size}\n' if task else ''
        detail=context+str(message)
        try:
            if state['trace'] is not None:
                detail=state['trace'].failure(driver,task,kind,message,exception)
        except Exception as exc:
            detail+=f'\n\nCould not save all diagnostics: {exc}'
        emit('paused',task,detail+'\nFirefox stays open. Click Stop / close browser when you have finished inspecting the error.')
        error_release.wait()

    def task_id(task):
        return f'{task.account}-{task.row.number}'

    def show_state(task, value):
        tree.set(task_id(task), 'state', value)

    def emit(kind, task, value):
        try:
            if state['trace'] is not None:state['trace'].event(kind,task,value)
        except Exception as exc:
            events.put(('trace_error',task,f'Could not append run trace: {exc}'))
        events.put((kind, task, value))

    def selected_accounts():
        return ACCOUNTS if account.get() == 'Both' else (account.get().lower(),)

    def set_busy(value):
        state['busy'] = value
        load_button.config(state='disabled' if value else 'normal')
        start_button.config(state='disabled' if value or not state['tasks'] else 'normal')
        laptop_box.config(state='disabled' if value else 'readonly')
        account_box.config(state='disabled' if value else 'readonly')
        stop_button.config(state='normal' if value else 'disabled')
        for widget in file_widgets:
            widget.config(state='disabled' if value else 'normal')

    def load():
        if state['busy']:
            return
        source, template, accounts = Path(queue_path.get()), Path(input_path.get()), selected_accounts()
        set_busy(True)
        status.set('Reading Excel and joining pending account rows to Vertical + Size inputs…')
        def read():
            try:
                tasks = build_plan(QUEUE_INPUT_CACHE.load(source), EXCEL_INPUT_CACHE.load(template), accounts)
                emit('loaded', None, tasks)
            except Exception as exc:
                emit('load_error', None, str(exc))
        threading.Thread(target=read, daemon=True).start()

    def start():
        if state['busy']:
            return
        source, template = Path(queue_path.get()), Path(input_path.get())
        try:
            state['trace']=RunTrace(PROJECT_ROOT/'run_helpers')
            state['trace'].event('run_config',value={'queue':str(source),'inputs':str(template),'computer':laptop.get(),'accounts':selected_accounts()})
            # Rebuild before starting so newly DONE rows are not processed.
            tasks = build_plan(QUEUE_INPUT_CACHE.load(source), EXCEL_INPUT_CACHE.load(template), selected_accounts())
            paths = account_profiles(profiles, laptop.get(), tuple(dict.fromkeys(t.account for t in tasks)))
        except Exception as exc:
            detail=str(exc)
            if state['trace'] is not None:
                try:detail=state['trace'].failure(None,None,'preflight_error',str(exc),exc)
                except Exception:pass
            display_error(detail)
            messagebox.showerror('Queue could not start', str(exc), parent=root)
            return
        populate(tasks)
        stop.clear()
        error_release.clear()
        display_error('')
        set_busy(True)
        def work():
            try:
                summary = run_automatic_queue(tasks, source, template, paths, emit, stop,on_failure=pause_on_failure)
            except Exception as exc:
                emit('run_error', None, str(exc))
                pause_on_failure(None,None,'run_error',str(exc),exc)
                summary = RunSummary(0, 1, 0, stop.is_set(), str(exc))
            emit('finished', None, summary)
        threading.Thread(target=work, daemon=True).start()

    def populate(tasks):
        state['tasks'] = tasks
        state['details'] = {}
        tree.delete(*tree.get_children())
        for task in tasks:
            row = task.row
            tree.insert('', 'end', iid=task_id(task), values=(row.number, task.account.upper(), row.fsn, row.size, row.vertical, row.brand, 'PENDING'))

    def stop_work():
        stop.set()
        error_release.set()
        status.set('Stopping at the next safe step…')

    def task_details(event=None):
        selected = tree.selection()
        if selected:
            messagebox.showinfo('Task details', state['details'].get(selected[0], 'This task has not run yet.'), parent=root)

    tree.bind('<Double-1>', task_details)

    def poll():
        try:
            while True:
                kind, task, value = events.get_nowait()
                if kind == 'loaded':
                    populate(value)
                    counts = {a: sum(t.account == a for t in value) for a in ACCOUNTS}
                    status.set(f'{len(value)} pending tasks: SEEMA {counts["seema"]}, PRABHU {counts["prabhu"]}. DONE is saved only after the Listing added successfully screen.')
                    set_busy(False)
                elif kind in ('load_error', 'run_error'):
                    if kind == 'load_error':
                        state['tasks'] = ()
                        set_busy(False)
                    status.set(f'FAIL: {value}')
                    display_error(value)
                elif kind == 'step':
                    status.set(f'{task.account.upper()} / {task.row.fsn}: {value}')
                elif kind == 'starting':
                    show_state(task, 'OPENING')
                    tree.selection_set(task_id(task))
                    tree.see(task_id(task))
                    status.set(f'{task.account.upper()}: {task.row.fsn}, {task.row.vertical}, size {task.row.size}')
                elif kind == 'filled':
                    state['details'][task_id(task)] = f'{task.account.upper()} / {task.row.fsn} / size {task.row.size}\n{value.title}\nSKU: {value.entered_sku}\n{len(value.filled_fields)} fields filled. Not submitted. Excel remains NOT DONE.'
                    show_state(task, f'FILLED: {len(value.filled_fields)} fields; NOT DONE')
                    status.set('Form filled. Submitting automatically; an allowed MRP correction will be retried once if needed.')
                elif kind == 'submitting':
                    show_state(task, 'SUBMITTING / MRP CHECK')
                    status.set(f'{task.account.upper()}: submitting {task.row.fsn}, size {task.row.size}…')
                elif kind == 'error':
                    state['details'][task_id(task)] = f'{task.account.upper()} / {task.row.fsn} / size {task.row.size}\nFAIL: {value}'
                    show_state(task, 'FAILED — NOT DONE')
                    status.set(f'FAIL: {value}')
                    display_error(state['details'][task_id(task)])
                elif kind in ('paused','submission_paused'):
                    if task is not None:state['details'][task_id(task)]=str(value)
                    display_error(value)
                    status.set('PAUSED ON ERROR. Firefox is still open. Inspect the page, then click Stop / close browser.')
                elif kind == 'submitted':
                    correction = f'MRP changed to {value.adjusted_mrp}. ' if value.adjusted_mrp is not None else ''
                    summary = correction + (value.message or 'Success detector matched.')
                    state['details'][task_id(task)] = summary
                    show_state(task, f'SUBMIT {value.submits}: {value.state.upper()} — DONE unchanged')
                    status.set(summary)
                elif kind == 'submit_error':
                    state['details'][task_id(task)] = f'Submit failed or its result is unknown: {value}. No automatic repeat. DONE unchanged.'
                    show_state(task, 'SUBMIT ERROR — DONE unchanged')
                    status.set(state['details'][task_id(task)])
                    display_error(state['details'][task_id(task)])
                elif kind == 'already_exists':
                    state['details'][task_id(task)] = str(value) + '\nThis account is now DONE. Existing SKU cells were preserved.'
                    show_state(task, f'DONE — {task.account.upper()} variant already exists')
                    status.set(state['details'][task_id(task)])
                elif kind == 'completed':
                    state['details'][task_id(task)] += '\nListing added successfully. This account is now DONE and its entered SKU is saved in Excel.'
                    show_state(task, f'DONE — {task.account.upper()} saved')
                    status.set(state['details'][task_id(task)])
                elif kind == 'tracking_error':
                    state['details'][task_id(task)] = value
                    show_state(task, 'SUCCESS — DONE SAVE FAILED')
                    status.set(value)
                    display_error(value)
                elif kind == 'popup_closed':
                    status.set('Success popup closed. Moving to the next pending task…')
                elif kind == 'popup_error':
                    state['details'][task_id(task)] = value
                    show_state(task, 'DONE — POPUP CLOSE FAILED')
                    status.set(value)
                    display_error(value)
                elif kind == 'trace_error':
                    display_error(str(value)+'\n'+state['last_error'])
                elif kind == 'skipped':
                    show_state(task, 'SKIPPED — DONE in Excel')
                elif kind == 'finished':
                    set_busy(False)
                    reason = f' Halted: {value.halt_reason}' if value.halt_reason else (' Stopped by user.' if value.stopped else '')
                    status.set(f'Run ended. DONE: {value.completed}, failed: {value.failed}, skipped: {value.skipped}.{reason}')
        except queue.Empty:
            pass
        if state['closing'] and not state['busy']:
            root.destroy()
            return
        root.after(150, poll)

    def close():
        state['closing'] = True
        stop_work()

    load_button = ttk.Button(frame, text='Load queue', command=load)
    load_button.grid(row=3, column=0, pady=8, sticky='w')
    start_button = ttk.Button(frame, text='Start automatic latching', command=start, state='disabled')
    start_button.grid(row=3, column=1, sticky='w')
    stop_button = ttk.Button(frame, text='Stop / close browser', command=stop_work, state='disabled')
    stop_button.grid(row=3, column=4)
    ttk.Button(frame,text='Open run trace',command=open_trace).grid(row=3,column=2,sticky='w')
    root.protocol('WM_DELETE_WINDOW', close)
    root.after(150, poll)
    root.mainloop()


if __name__ == '__main__':
    main()
