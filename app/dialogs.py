"""Editable, modal Tk dialogs; no native file picker ambiguity on Tk 9/macOS."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk

class Form:
    def __init__(self, owner, kind, title, fields, submit, accept='Confirmar'):
        self.owner, self.kind, self.submit = owner, kind, submit
        self.previous = getattr(owner, 'active_dialog', None)
        self.window = tk.Toplevel(owner.root)
        self.window.title(title); self.window.transient(owner.root)
        self.window.resizable(True, False)
        self.variables, self.entries, self.buttons = {}, {}, {}
        body = ttk.Frame(self.window, padding=18); body.pack(fill='both', expand=True)
        for row, (key, label, value, choices) in enumerate(fields):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky='w', padx=6, pady=6)
            var = tk.StringVar(value=value); self.variables[key] = var
            widget = ttk.Combobox(body, textvariable=var, values=choices, state='readonly') if choices else ttk.Entry(body, textvariable=var, width=60)
            widget.grid(row=row, column=1, sticky='ew', padx=6, pady=6); self.entries[key] = widget
            if key == 'directory':
                button = ttk.Button(body, text='Procurar…', command=lambda: self.browse())
                button.grid(row=row, column=2); self.buttons['browse'] = button
        body.columnconfigure(1, weight=1)
        self.error = tk.StringVar()
        ttk.Label(body, textvariable=self.error, wraplength=580).grid(row=len(fields), column=0, columnspan=3, sticky='w')
        bar = ttk.Frame(body); bar.grid(row=len(fields)+1, column=0, columnspan=3, sticky='e', pady=12)
        self.buttons['accept'] = ttk.Button(bar, text=accept, command=self.accept)
        self.buttons['accept'].pack(side='left', padx=5)
        self.buttons['cancel'] = ttk.Button(bar, text='Cancelar', command=self.cancel)
        self.buttons['cancel'].pack(side='left')
        self.window.bind('<Return>', lambda e: self.accept())
        self.window.bind('<Escape>', lambda e: self.cancel())
        self.window.protocol('WM_DELETE_WINDOW', self.cancel)
        self.result = None
        owner.active_dialog = self
        self.window.update_idletasks(); self.window.grab_set()
        self.window.after(50, self.focus)

    def focus(self):
        if self.entries:
            widget = next(iter(self.entries.values()))
            widget.focus_force(); widget.selection_range(0, 'end')

    def browse(self):
        def selected(values):
            path = Path(values['directory']).expanduser().resolve()
            if not path.is_dir(): raise ValueError('Selecione um diretório existente.')
            self.variables['directory'].set(str(path)); return True
        Form(self.owner, 'directory', 'Selecionar diretório', [('directory','Diretório',self.variables['directory'].get(),None)],selected).show()

    def accept(self):
        try:
            result = self.submit({key: var.get() for key, var in self.variables.items()})
            if result is False: return
            self.result = result; self.finish()
        except Exception as error:
            self.error.set(str(error)); self.owner.diagnostic(error)

    def cancel(self): self.result = None; self.finish()

    def finish(self):
        if hasattr(self.owner, 'dialog_history'):
            self.owner.dialog_history.append({'kind':self.kind,'title':self.window.title(),
                'fields':{k:{'value':v.get(),'state':str(self.entries[k].cget('state'))} for k,v in self.variables.items()},
                'result':str(self.result),'error':self.error.get(),'buttons':list(self.buttons)})
        self.owner.active_dialog = self.previous
        self.window.destroy()
        if self.previous and self.previous.window.winfo_exists(): self.previous.window.grab_set(); self.previous.focus()
        else: self.owner.editor.text.focus_set()

    def show(self): self.owner.root.wait_window(self.window); return self.result


def choice(owner, kind, title, message, options):
    dialog = Form(owner, kind, title, [], lambda values: True)
    ttk.Label(dialog.window, text=message, wraplength=580, padding=15).pack(before=dialog.window.winfo_children()[0])
    for button in dialog.buttons.values(): button.destroy()
    dialog.buttons = {}
    bar = ttk.Frame(dialog.window, padding=12); bar.pack()
    def select(value): dialog.result = value; dialog.finish()
    for value, label in options:
        button = ttk.Button(bar, text=label, command=lambda v=value: select(v)); button.pack(side='left', padx=5)
        dialog.buttons[value] = button
    dialog.window.unbind('<Return>')
    return dialog.show()
