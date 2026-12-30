"""Optional hidden-window check of the actual queue Load button and task table."""

import os
from pathlib import Path
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

import latchin_queue
from latchin_jobs import QueueInputs, QueueRow
from test_latchin_form import example_values


def clean_root_callbacks(root):
    original_destroy=root.destroy
    def destroy():
        for callback in root.tk.call('after','info'):
            root.after_cancel(callback)
        original_destroy()
    root.destroy=destroy
    return root


@unittest.skipUnless(os.getenv('LATCHIN_UI_TEST') == '1', 'Opt-in native Tkinter UI test')
class QueueUiTests(unittest.TestCase):
    def test_overlay_is_topmost_updates_resets_and_is_destroyed_with_app(self):
        from latchin_ui import CounterOverlay
        root=tk.Tk();root.withdraw()
        try:
            overlay=CounterOverlay(root)
            root.update_idletasks()
            self.assertTrue(overlay.window.overrideredirect())
            self.assertTrue(overlay.window.attributes('-topmost'))
            overlay.update(12,3)
            self.assertEqual(overlay.success.get(),'12')
            self.assertEqual(overlay.failed.get(),'3')
            self.assertEqual(overlay.window.winfo_y(),8)
            overlay.update(0,0)
            self.assertEqual((overlay.success.get(),overlay.failed.get()),('0','0'))
            destroyed=[]
            overlay.window.bind('<Destroy>', lambda event: destroyed.append(True) if event.widget is overlay.window else None)
            root.destroy()
            self.assertTrue(destroyed)
        finally:
            try:root.destroy()
            except tk.TclError:pass

    def test_failure_is_logged_and_worker_returns_without_user_stop(self):
        original_tk=tk.Tk; errors=[]; checked=[]; completed=[]
        data=QueueInputs(Path('queue.xlsx'),'Sheet1',(
            QueueRow(2,'JEAHJGX5FSRTAVUX','28','WearWorld','WHITE BAGGY',False,True),
        ))
        inputs=Mock();inputs.get_row.return_value=example_values()
        trace=Mock()
        trace.failure.return_value='Step: fill:mrp\nValueError: MRP field missing\nTrace: fixture trace.log'
        def children(widget):
            return [item for child in widget.winfo_children() for item in [child,*children(child)]]
        def fake_run(tasks,source,template,profiles,emit,stop,**options):
            task=tasks[0]
            emit('error',task,'MRP field missing')
            options['on_failure'](Mock(),task,'error','MRP field missing',ValueError('MRP field missing'))
            completed.append(True)
            return latchin_queue.RunSummary(0,1,0,False)
        def make_root():
            root=clean_root_callbacks(original_tk());root.withdraw();deadline=time.monotonic()+8
            def tick(started=False):
                try:
                    widgets=children(root)
                    start=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='Start automatic latching')
                    tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
                    text=next(w for w in widgets if isinstance(w,tk.Text)).get('1.0','end')
                    if not started and tree.get_children() and str(start.cget('state'))=='normal':
                        start.invoke();root.after(50,lambda:tick(True));return
                    if started and completed and str(start.cget('state'))=='normal':
                        self.assertIn('MRP field missing',text)
                        self.assertIn('fill:mrp',text)
                        self.assertIn('Diagnostics captured',text)
                        self.assertNotIn('Firefox stays open',text)
                        notebook=next(w for w in widgets if isinstance(w,ttk.Notebook))
                        self.assertEqual(notebook.tab(notebook.select(),'text'),'Error details')
                        checked.append(True);root.destroy();return
                    if time.monotonic()>deadline:raise AssertionError('Worker did not continue automatically after logging failure.')
                    root.after(50,lambda:tick(started))
                except Exception as exc:
                    errors.append(exc);root.destroy()
            def load():
                next(w for w in children(root) if isinstance(w,ttk.Button) and w.cget('text')=='Load queue').invoke()
                root.after(50,tick)
            root.after(20,load)
            return root
        profiles={f'ASUS / {account}':Path.cwd() for account in ('seema','prabhu')}
        with patch('latchin_queue.tk.Tk',side_effect=make_root), \
             patch('latchin_queue.load_profiles',return_value=(profiles,'ASUS / seema')), \
             patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=data), \
             patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=inputs), \
             patch('latchin_queue.run_automatic_queue',side_effect=fake_run), \
             patch('latchin_queue.RunTrace',return_value=trace):
            latchin_queue.main()
        if errors:raise errors[0]
        self.assertEqual(checked,[True])
        trace.failure.assert_called_once()

    def test_start_button_runs_automatic_queue_and_returns_to_idle_without_next(self):
        original_tk=tk.Tk
        errors=[]; checked=[]
        data=QueueInputs(Path('queue.xlsx'),'Sheet1',(
            QueueRow(2,'JEAHJGX5FSRTAVUX','28','WearWorld','WHITE BAGGY',False,True),
        ))
        inputs=Mock(); inputs.get_row.return_value=example_values()
        def children(widget):
            return [item for child in widget.winfo_children() for item in [child,*children(child)]]
        def fake_run(tasks,source,template,profiles,emit,stop,**options):
            task=tasks[0]
            emit('starting',task,None)
            emit('filled',task,Mock(title='Jeans',filled_fields=('SKU',)))
            emit('submitting',task,None)
            emit('completed',task,Mock(success_confirmed=True))
            emit('popup_closed',task,None)
            return latchin_queue.RunSummary(1,0,0,False)
        auto=Mock(side_effect=fake_run)
        def make_root():
            root=clean_root_callbacks(original_tk()); root.withdraw(); deadline=time.monotonic()+8
            def tick(started=False):
                try:
                    widgets=children(root)
                    tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
                    start=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='Start automatic latching')
                    if not started and tree.get_children() and str(start.cget('state'))=='normal':
                        start.invoke(); root.after(50,lambda:tick(True)); return
                    if started and tree.get_children() and str(tree.set(tree.get_children()[0],'state')).startswith('DONE') and str(start.cget('state'))=='normal':
                        count=next(w for w in widgets if isinstance(w,ttk.Label) and w.cget('style')=='Count.TLabel')
                        self.assertEqual(root.getvar(str(count.cget('textvariable'))),'1 / 1')
                        progress=next(w for w in widgets if isinstance(w,ttk.Progressbar))
                        self.assertEqual(float(progress.cget('value')),1)
                        activity=[w for w in widgets if isinstance(w,tk.Text)][1].get('1.0','end')
                        self.assertIn('COMPLETED',activity)
                        overlay=next(w for w in widgets if isinstance(w,tk.Toplevel))
                        overlay_labels=[w for w in children(overlay) if isinstance(w,tk.Label) and w.cget('textvariable')]
                        self.assertEqual([root.getvar(str(w.cget('textvariable'))) for w in overlay_labels],['1','0'])
                        checked.append(True); root.destroy(); return
                    if time.monotonic()>deadline:raise AssertionError('Automatic Start did not complete without a Next action.')
                    root.after(50,lambda:tick(started))
                except Exception as exc:
                    errors.append(exc);root.destroy()
            def load():
                next(w for w in children(root) if isinstance(w,ttk.Button) and w.cget('text')=='Load queue').invoke()
                root.after(50,tick)
            root.after(20,load)
            return root
        profiles={f'ASUS / {account}':Path.cwd() for account in ('seema','prabhu')}
        with patch('latchin_queue.tk.Tk',side_effect=make_root), \
             patch('latchin_queue.load_profiles',return_value=(profiles,'ASUS / seema')), \
             patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=data), \
             patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=inputs), \
             patch('latchin_queue.run_automatic_queue',auto), \
             patch('latchin_queue.RunTrace'):
            latchin_queue.main()
        if errors:raise errors[0]
        self.assertEqual(checked,[True]);auto.assert_called_once()

    def test_load_button_shows_only_pending_account_and_enables_start(self):
        original_tk = tk.Tk
        errors = []
        checked = []
        data = QueueInputs(Path('queue.xlsx'), 'Sheet1', (
            QueueRow(2,'JEAHJGX5FSRTAVUX','28','WearWorld','WHITE BAGGY',False,True),
        ))
        inputs = Mock()
        inputs.get_row.return_value = example_values()

        def children(widget):
            result = []
            for child in widget.winfo_children():
                result.append(child)
                result.extend(children(child))
            return result

        def make_root():
            root = clean_root_callbacks(original_tk())
            root.withdraw()
            deadline = time.monotonic()+8

            def inspect():
                try:
                    widgets = children(root)
                    tree = next(w for w in widgets if isinstance(w,ttk.Treeview))
                    if not tree.get_children():
                        if time.monotonic() < deadline:
                            root.after(50,inspect)
                            return
                        raise AssertionError('Load did not populate the queue table within 8 seconds.')
                    self.assertEqual(len(tree.get_children()),1)
                    values = tree.item(tree.get_children()[0],'values')
                    self.assertEqual(values[1],'SEEMA')
                    self.assertEqual(values[4],'WHITE BAGGY')
                    start = next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='Start automatic latching')
                    self.assertEqual(str(start.cget('state')),'normal')
                    buttons = [w.cget('text') for w in widgets if isinstance(w,ttk.Button)]
                    self.assertNotIn('Next task (leave NOT DONE)',buttons)
                    self.assertNotIn('Submit + MRP check',buttons)
                    count=next(w for w in widgets if isinstance(w,ttk.Label) and w.cget('style')=='Count.TLabel')
                    self.assertEqual(root.getvar(str(count.cget('textvariable'))),'0 / 1')
                    style=ttk.Style(root)
                    self.assertEqual(style.lookup('Sidebar.TFrame','background'),'#17352d')
                    self.assertIn('27',str(style.lookup('Hero.TLabel','font')))
                    computer=next(w for w in widgets if isinstance(w,ttk.Combobox) and 'ASUS' in w.cget('values'))
                    computer.set('HP')
                    computer.event_generate('<<ComboboxSelected>>')
                    self.assertEqual(tree.get_children(),())
                    self.assertEqual(str(start.cget('state')),'disabled')
                    queue_entry=next(w for w in widgets if isinstance(w,ttk.Entry) and w.get().endswith('LATCH DATA.xlsx'))
                    self.assertEqual(Path(queue_entry.get()),Path('G:/Other computers/My Laptop/work-mom/LISTING IMAGES AUTOMATED/LATCH DATA.xlsx'))
                    checked.append(True)
                except Exception as exc:
                    errors.append(exc)
                root.destroy()

            def load():
                try:
                    button = next(w for w in children(root) if isinstance(w,ttk.Button) and w.cget('text')=='Load queue')
                    button.invoke()
                    root.after(50,inspect)
                except Exception as exc:
                    errors.append(exc)
                    root.destroy()

            root.after(20,load)
            return root

        profiles = {f'ASUS / {account}':Path.cwd() for account in ('seema','prabhu')}
        with patch('latchin_queue.tk.Tk',side_effect=make_root), \
             patch('latchin_queue.load_profiles',return_value=(profiles,'ASUS / seema')), \
             patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=data), \
             patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=inputs):
            latchin_queue.main()
        if errors:
            raise errors[0]
        self.assertEqual(checked,[True])


if __name__ == '__main__':
    unittest.main()
