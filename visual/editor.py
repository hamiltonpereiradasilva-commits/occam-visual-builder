"""Visual editor widgets and reversible model operations for the existing Tk notebook."""
import tkinter as tk
from tkinter import ttk

from .canvas import Canvas, VerticalScrollPane
from .nodes import (ADVANCED_BLOCKS, BLOCKS, CONTAINERS, DECLARATIONS,
                    FOUNDATION_BLOCKS, GUARDS, PROCESSES, SINGLE_CHILD, block)
from .serialization import dumps, loads, semantic_identity
from .validation import validate


def insertion_kinds(parent):
    if parent is None:
        return set()
    allowed = CONTAINERS.get(parent.kind, set()).copy()
    if parent.kind in SINGLE_CHILD and parent.children:
        return set()
    if parent.kind == 'Alternative':
        present = {child.kind for child in parent.children}
        if present & GUARDS:
            allowed -= GUARDS
        if present & PROCESSES:
            allowed -= PROCESSES
    return allowed


class VisualEditor(ttk.Frame):
    def __init__(self, parent, owner):
        super().__init__(parent, padding=6)
        self.owner = owner
        self.doc = None
        self.saved = None
        self.selected = None
        self.undo_stack, self.redo_stack = [], []
        bar = ttk.Frame(self)
        bar.pack(fill='x')
        self.buttons = {}
        for label, command in [('Undo', lambda: self.history(self.undo_stack, self.redo_stack)),
                               ('Redo', lambda: self.history(self.redo_stack, self.undo_stack)),
                               ('Earlier', lambda: self.reorder(-1)), ('Later', lambda: self.reorder(1)),
                               ('Remove', self.remove), ('−', lambda: self.zoom(1 / 1.2)),
                               ('+', lambda: self.zoom(1.2))]:
            button = ttk.Button(bar, text=label, command=command)
            button.pack(side='left')
            self.buttons[label] = button
        self.status = ttk.Label(self, wraplength=650)
        self.status.pack(side='bottom', anchor='w')
        self.palette_scroll = VerticalScrollPane(self, width=220, padding=(0, 6))
        self.palette_scroll.pack(side='left', fill='y')
        shelf = self.palette_scroll.content
        self.palette = {}
        for kind, (label, _, _) in FOUNDATION_BLOCKS.items():
            button = ttk.Button(shelf, text=label, command=lambda key=kind: self.insert(key))
            button.pack(fill='x')
            self.palette[kind] = button
        self.advanced_kinds = {}
        self.advanced = ttk.Combobox(shelf, width=22, state='disabled')
        self.advanced.pack(fill='x', pady=(8, 0))
        self.add_advanced = ttk.Button(shelf, text='Add advanced block',
                                       command=lambda: self.insert(self.advanced_kinds.get(self.advanced.get())))
        self.add_advanced.pack(fill='x')
        self.property_scroll = VerticalScrollPane(self, width=195, padding=6)
        self.property_scroll.pack(side='right', fill='y')
        self.properties = self.property_scroll.content
        self._property_node_id = None
        self.canvas = Canvas(self, self.select, self.move)
        self.canvas.pack(side='left', expand=True, fill='both')
        self.render()

    @property
    def dirty(self):
        return bool(self.doc and dumps(self.doc) != self.saved)

    def load(self, doc, saved=True):
        self.doc = doc
        self.saved = dumps(doc) if doc and saved else None
        self.selected = doc.root.id if doc else None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.render()

    def find(self, node_id=None):
        return next((node for node in self.doc.root.walk() if node.id == (node_id or self.selected)), None) if self.doc else None

    def select(self, node_id):
        self.selected = node_id
        self.render()

    def edit(self, action):
        if not self.doc or not self.owner.ready():
            self.render()
            return
        before = dumps(self.doc)
        semantic = semantic_identity(self.doc)
        action()
        if dumps(self.doc) != before:
            self.undo_stack.append(before)
            self.redo_stack.clear()
            if semantic_identity(self.doc) != semantic:
                self.owner.visual_changed()
        self.render()

    def history(self, source, target):
        if not source or not self.owner.ready():
            return
        before = semantic_identity(self.doc)
        target.append(dumps(self.doc))
        restored = loads(source.pop())
        restored.path = self.doc.path
        self.doc = restored
        if not self.find():
            self.selected = restored.root.id
        if before != semantic_identity(self.doc):
            self.owner.visual_changed()
        self.render()

    def insert(self, kind):
        parent = self.find()
        if kind not in insertion_kinds(parent):
            return
        def insert():
            index = None
            if kind in DECLARATIONS:
                index = sum(child.kind in DECLARATIONS for child in parent.children)
            elif kind in GUARDS:
                index = 0
            node = parent.add(block(kind), index)
            self.selected = node.id
        self.edit(insert)

    def remove(self):
        node = self.find()
        if not node or not node.parent:
            return
        def remove():
            self.selected = node.parent.id
            node.parent.remove(node)
        self.edit(remove)

    def reorder(self, offset):
        node = self.find()
        ordered = {'SequentialProcess', 'Conditional', 'Alternation'}
        if not node or not node.parent or node.parent.kind not in ordered or node.kind in DECLARATIONS:
            return
        siblings = node.parent.children
        index = siblings.index(node) + offset
        if 0 <= index < len(siblings) and siblings[index].kind not in DECLARATIONS:
            self.edit(lambda: node.parent.add(node, index))

    def move(self, node_id, dx, dy):
        node = self.find(node_id)
        if node:
            self.edit(lambda: node.layout.update(x=node.layout.get('x', 0) + dx,
                                                y=node.layout.get('y', 0) + dy))

    def zoom(self, factor):
        self.canvas.scale = max(.5, min(2.4, self.canvas.scale * factor))
        self.render()

    def render(self):
        node = self.find()
        if self.selected != self._property_node_id:
            self.property_scroll.view.yview_moveto(0)
            self._property_node_id = self.selected
        for widget in self.properties.winfo_children():
            widget.destroy()
        errors = validate(self.doc) if self.doc else []
        self.canvas.draw(self.doc.root if self.doc else None, self.selected, errors)
        allowed = insertion_kinds(node)
        for kind, button in self.palette.items():
            button.state(['!disabled' if kind in allowed else 'disabled'])
        self.advanced_kinds = {label: kind for kind, (label, _, _) in ADVANCED_BLOCKS.items() if kind in allowed}
        current = self.advanced.get()
        self.advanced.configure(state='readonly' if self.advanced_kinds else 'disabled',
                                values=list(self.advanced_kinds))
        self.advanced.set(current if current in self.advanced_kinds else next(iter(self.advanced_kinds), ''))
        self.add_advanced.state(['!disabled' if self.advanced_kinds else 'disabled'])
        name = (self.doc.path or 'Untitled') if self.doc else 'Use Visual → New Visual Program'
        if str(self) in self.owner.document_tabs.tabs():
            self.owner.document_tabs.tab(self, text='Visual' + (' *' if self.dirty else ''))
        info = (' · ' + errors[0]['message']) if errors else ''
        self.status.configure(text=name + info)
        if not node:
            return
        ttk.Label(self.properties, text=BLOCKS.get(node.kind, (node.kind,))[0]).pack(anchor='w')
        fields = ({'name': '', 'entry': ''} if node.kind == 'Program'
                  else BLOCKS.get(node.kind, ('', '', {}))[2])
        self.entries = {}
        labels = {'target': 'Destination', 'value': 'Expression', 'condition': 'BOOL condition',
                  'deadline': 'AFTER time (INT)', 'start': 'Initial index (INT)',
                  'count': 'Repetition count (INT)', 'length': 'Array length (constant INT)'}
        if node.kind in GUARDS - {'SkipGuard'}:
            labels['condition'] = 'BOOL prefix (optional)'
        for field in fields:
            ttk.Label(self.properties, text=labels.get(field, field.title())).pack(anchor='w')
            entry = ttk.Entry(self.properties)
            entry.insert(0, node.props.get(field, ''))
            entry.pack(fill='x')
            self.entries[field] = entry
        if set(fields) & {'target', 'channel', 'variable', 'value', 'condition', 'deadline'}:
            ttk.Label(self.properties, text='Array element syntax: name[index]', wraplength=175).pack(anchor='w')
        if node.kind == 'TimerReadGuard':
            ttk.Label(self.properties, text='Native behavior is pending functional verification.',
                      wraplength=175).pack(anchor='w')
        if node.kind == 'Program':
            host = tk.BooleanVar(self, value=bool(self.doc.metadata.get('hostio')))
            ttk.Checkbutton(self.properties, text='T425 HOSTIO entry', variable=host).pack(anchor='w')
            ttk.Label(self.properties, text='Output INTs as characters').pack(anchor='w')
            observed = ttk.Entry(self.properties)
            observations = self.doc.metadata.get('observe', [])
            if isinstance(observations, list):
                observed.insert(0, ', '.join(map(str, observations)))
            observed.pack(fill='x')

        def apply():
            node.props.update((field, entry.get()) for field, entry in self.entries.items())
            if node.kind == 'Program':
                self.doc.metadata.update(hostio=host.get(), observe=[item.strip() for item in observed.get().split(',') if item.strip()])

        if fields:
            self.apply_button = ttk.Button(self.properties, text='Apply', command=lambda: self.edit(apply))
            self.apply_button.pack(anchor='w')
        for error in errors:
            if error['node_id'] == node.id:
                ttk.Label(self.properties, text=error['message'], wraplength=175).pack(anchor='w')
