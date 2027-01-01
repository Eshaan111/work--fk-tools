from dataclasses import replace
from pathlib import Path
import tempfile
import os
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock,patch

from latchin_jobs import build_plan,limit_latching_tasks
from latchin_queue import RunSummary
from test_latchin_jobs import queue_data,row
from test_latchin_form import example_values


class QueueLimitTests(unittest.TestCase):
    def setUp(self):
        self.inputs=Mock();self.inputs.get_row.return_value=example_values()
        self.queue=queue_data(*(row(number=i+2,size=str(28+i)) for i in range(30)))
        self.tasks=build_plan(self.queue,self.inputs)

    def test_top_ten_and_fifty_keep_exact_current_order(self):
        for count in (10,50):
            self.assertEqual(limit_latching_tasks(self.tasks,count),self.tasks[:count])
        self.assertEqual(len(self.tasks),60)

    def test_limit_combines_accounts_rather_than_multiplying_per_account(self):
        selected=limit_latching_tasks(self.tasks,35)
        self.assertEqual(len(selected),35)
        self.assertEqual(sum(t.account=='seema' for t in selected),30)
        self.assertEqual(sum(t.account=='prabhu' for t in selected),5)

    def test_missing_input_records_do_not_consume_the_limit(self):
        tasks=(replace(self.tasks[0],skip_reason='No exact input'),)+self.tasks[1:]
        self.assertEqual(limit_latching_tasks(tasks,10),self.tasks[1:11])

    def test_all_zero_large_and_invalid_limits(self):
        self.assertEqual(limit_latching_tasks(self.tasks),self.tasks)
        self.assertEqual(limit_latching_tasks(self.tasks,0),())
        self.assertEqual(limit_latching_tasks(self.tasks,1000),self.tasks)
        for invalid in (-1,2.5,'10',True):
            with self.assertRaises(ValueError):limit_latching_tasks(self.tasks,invalid)

    def test_newly_done_rows_are_removed_before_applying_limit(self):
        queue=queue_data(replace(self.queue.rows[0],seema_done=True),*self.queue.rows[1:])
        selected=limit_latching_tasks(build_plan(queue,self.inputs),10)
        self.assertEqual(selected[0].row.number,3)
        self.assertTrue(all(t.account=='seema' for t in selected))
        self.assertEqual(len(selected),10)


@unittest.skipUnless(os.getenv('LATCHIN_UI_TEST')=='1','Opt-in native slider workflow')
class LimitUiTests(unittest.TestCase):
    def test_slider_previews_and_starts_only_top_three_then_locks_during_run(self):
        import latchin_queue
        from test_latchin_queue_ui import clean_root_callbacks
        original=tk.Tk;errors=[];checked=[];captured=[]
        running=threading.Event();release=threading.Event()
        queue=queue_data(*(row(number=i+2,size=str(28+i*2)) for i in range(4)))
        inputs=Mock();inputs.get_row.return_value=example_values()
        def children(w):return [x for c in w.winfo_children() for x in [c,*children(c)]]
        def execute(tasks,*args,**kwargs):
            captured.extend(tasks);running.set();release.wait(4)
            return RunSummary(0,0,0,False)
        def make_root():
            root=clean_root_callbacks(original());root.withdraw();deadline=time.monotonic()+8
            def tick(stage=0):
                try:
                    widgets=children(root)
                    slider=next(w for w in widgets if isinstance(w,ttk.Scale))
                    tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
                    start=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='Start automatic latching')
                    if stage==0 and len(tree.get_children())==8:
                        slider.set(3)
                        self.assertEqual(len(tree.get_children()),3)
                        self.assertEqual([tree.item(i,'values')[1] for i in tree.get_children()],['SEEMA']*3)
                        start.invoke();root.after(50,lambda:tick(1));return
                    if stage==1 and running.is_set():
                        self.assertIn('disabled',slider.state())
                        self.assertEqual(len(captured),3)
                        self.assertEqual([t.row.number for t in captured],[2,3,4])
                        release.set();root.after(50,lambda:tick(2));return
                    if stage==2 and str(start.cget('state'))=='normal':
                        self.assertNotIn('disabled',slider.state())
                        checked.append(True);root.destroy();return
                    if time.monotonic()>deadline:raise AssertionError('Slider did not limit the run correctly.')
                    root.after(50,lambda:tick(stage))
                except Exception as exc:
                    errors.append(exc);release.set();root.destroy()
            def load():
                next(w for w in children(root) if isinstance(w,ttk.Button) and w.cget('text')=='Load queue').invoke()
                root.after(50,tick)
            root.after(20,load);return root
        profiles={f'ASUS / {a}':Path.cwd() for a in ('seema','prabhu')}
        with patch('latchin_queue.tk.Tk',side_effect=make_root),patch('latchin_queue.load_profiles',return_value=(profiles,'ASUS / seema')), \
             patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=queue),patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=inputs), \
             patch('latchin_queue.run_automatic_queue',side_effect=execute),patch('latchin_queue.RunTrace'):
            latchin_queue.main()
        if errors:raise errors[0]
        self.assertEqual(checked,[True])
