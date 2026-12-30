"""The green, cream and gold theme shared visually with Full LC Auto."""
from tkinter import ttk


def apply_theme(root):
    root.configure(bg='#f3efe7')
    style = ttk.Style(root)
    if 'clam' in style.theme_names():
        style.theme_use('clam')
    style.configure('.', font=('Segoe UI', 10))
    style.configure('App.TFrame', background='#f3efe7')
    style.configure('Card.TFrame', background='#fffaf2')
    style.configure('Sidebar.TFrame', background='#17352d')
    style.configure('TLabel', background='#fffaf2', foreground='#17352d', font=('Segoe UI', 10))
    style.configure('Section.TLabel', font=('Segoe UI Semibold', 13))
    style.configure('Muted.TLabel', foreground='#5f665f', font=('Segoe UI', 9))
    style.configure('Hero.TLabel', background='#17352d', foreground='#f7f0e4', font=('Segoe UI Semibold', 27))
    style.configure('Side.TLabel', background='#17352d', foreground='#d7d2c8', font=('Segoe UI', 10))
    style.configure('Count.TLabel', background='#17352d', foreground='#d9b36c', font=('Segoe UI Semibold', 25))
    for name, color, hover in [('App', '#d9b36c', '#c89c4f'), ('Secondary', '#e7ddcf', '#dbcdb9'), ('Stop', '#f0d7cc', '#e4bfb0')]:
        style.configure(name+'.TButton', font=('Segoe UI Semibold', 10), padding=(12, 9),
                        background=color, foreground='#17352d', borderwidth=0)
        style.map(name+'.TButton', background=[('disabled', '#e9e4da'), ('active', hover)],
                  foreground=[('disabled', '#847e73')])
    for name in ('TEntry', 'TCombobox'):
        style.configure(name, fieldbackground='#fffdf8', background='#e7ddcf', foreground='#17352d',
                        bordercolor='#d7c9b4', lightcolor='#d7c9b4', darkcolor='#d7c9b4', padding=6)
        style.map(name, fieldbackground=[('readonly', '#fffdf8')], selectbackground=[('readonly', '#e7ddcf')],
                  selectforeground=[('readonly', '#17352d')])
    style.configure('Queue.Treeview', background='#fffdf8', fieldbackground='#fffdf8', foreground='#17352d',
                    rowheight=32, borderwidth=0, font=('Segoe UI', 9))
    style.configure('Queue.Treeview.Heading', background='#e7ddcf', foreground='#17352d',
                    font=('Segoe UI Semibold', 9), padding=(8, 9), relief='flat')
    style.map('Queue.Treeview', background=[('selected', '#d9b36c')], foreground=[('selected', '#17352d')])
    style.configure('TNotebook', background='#fffaf2', borderwidth=0)
    style.configure('TNotebook.Tab', background='#e7ddcf', foreground='#17352d', padding=(14, 7))
    style.map('TNotebook.Tab', background=[('selected', '#fffaf2')])
    style.configure('App.Horizontal.TProgressbar', background='#d9b36c', troughcolor='#e7ddcf', borderwidth=0)
