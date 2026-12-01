import re
import tkinter as tk
from tkinter import font

class OccamEditor(tk.Frame):
    """Plain-text OCCAM editor: syntax colors and line gutter; no formatter."""
    def __init__(self, parent, changed=lambda: None):
        super().__init__(parent, bg='#111827')
        self.changed = changed
        self.modified = False
        self.gutter = tk.Canvas(self, width=52, bg='#111827', highlightthickness=0)
        self.gutter.pack(side='left', fill='y')
        self.text = tk.Text(self, wrap='none', undo=True, bg='#101827', fg='#e5e7eb',
                            insertbackground='#f8fafc', selectbackground='#24466f',
                            font=('Menlo', 13), padx=12, pady=14, borderwidth=0,
                            highlightthickness=0, tabs=('2c',))
        scroll = tk.Scrollbar(self, command=self.scroll)
        scroll.pack(side='right', fill='y')
        self.text.pack(fill='both', expand=True)
        self.text.configure(yscrollcommand=lambda *a: (scroll.set(*a), self.redraw()))
        self.text.tag_configure('keyword', foreground='#7dd3fc')
        self.text.tag_configure('directive', foreground='#c4b5fd')
        self.text.tag_configure('string', foreground='#a7f3d0')
        self.text.tag_configure('comment', foreground='#8295b0')
        self.text.bind('<<Modified>>', self.on_change)
        self.text.bind('<Configure>', lambda e: self.redraw())
        self.text.bind('<Tab>', self.indent)
        self.text.bind('<KeyRelease>', lambda e: self.after_idle(self.redraw))

    def indent(self, event):
        self.text.insert('insert', '  ')
        return 'break'

    def scroll(self, *args): self.text.yview(*args); self.redraw()

    def value(self): return self.text.get('1.0', 'end-1c')

    def load(self, value):
        self.text.delete('1.0', 'end')
        self.text.insert('1.0', value)
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.modified = False
        self.highlight()
        self.after_idle(self.redraw)

    def on_change(self, event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self.modified = True
            self.highlight()
            self.changed()

    def highlight(self):
        value = self.value()
        for tag in ['keyword', 'directive', 'string', 'comment']:
            self.text.tag_remove(tag, '1.0', 'end')
        patterns = {
            'keyword': r'\b(?:PROC|FUNCTION|VAL|INT|BYTE|BOOL|REAL32|REAL64|CHAN|OF|SP|SEQ|PAR|PRI|ALT|IF|WHILE|FOR|FROM|IS|SKIP|STOP|TRUE|FALSE|TIMER|AFTER|RESULT|INITIAL|PLACED|PROCESSOR|CONFIG|NODE|ARC|NETWORK|DO|MAP|ONTO|PLACE|ON|SET|CONNECT|TO|HOST|WITH)\b',
            'directive': r'#[A-Z]+', 'string': r'"[^"\n]*"', 'comment': r'--[^\n]*'}
        for tag, pattern in patterns.items():
            for match in re.finditer(pattern, value):
                self.text.tag_add(tag, f'1.0+{match.start()}c', f'1.0+{match.end()}c')

    def redraw(self):
        self.gutter.delete('all')
        index = self.text.index('@0,0')
        while True:
            box = self.text.dlineinfo(index)
            if box is None: break
            line = index.split('.')[0]
            self.gutter.create_text(42, box[1], text=line, anchor='ne',
                                    font=('Menlo', 11), fill='#8394ad')
            index = self.text.index(index + '+1line')
