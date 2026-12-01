"""Structured canvas view. Dragging updates only a node's visual offset."""
import tkinter as tk
from tkinter import ttk

from .nodes import BLOCKS


class VerticalScrollPane(ttk.Frame):
    """Give packed controls their natural height inside a vertical viewport."""

    def __init__(self, parent, *, width, padding):
        super().__init__(parent)
        self.view = tk.Canvas(self, width=width, height=1, borderwidth=0,
                              highlightthickness=0, background='#172235')
        self.scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.view.yview)
        self.view.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side='right', fill='y')
        self.view.pack(side='left', fill='both', expand=True)

        self.content = ttk.Frame(self.view, padding=padding)
        self._window = self.view.create_window(0, 0, anchor='nw', window=self.content)
        self.view.bind('<Configure>', self._resize_view)
        self.content.bind('<Configure>', self._update_region)

    def _resize_view(self, event):
        self.view.itemconfigure(self._window, width=event.width)
        self._update_region(event)

    def _update_region(self, _event):
        height = max(self.view.winfo_height(), self.content.winfo_height())
        self.view.configure(scrollregion=(0, 0, self.view.winfo_width(), height))


class Canvas(ttk.Frame):
    def __init__(self, parent, select, move):
        super().__init__(parent)
        self.select, self.move = select, move
        self.scale = 1.0
        self.drag = None
        self.view = tk.Canvas(self, background='#0c1321', highlightthickness=0)
        horizontal = ttk.Scrollbar(self, orient='horizontal', command=self.view.xview)
        vertical = ttk.Scrollbar(self, orient='vertical', command=self.view.yview)
        self.view.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.view.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.view.bind('<ButtonPress-1>', self.press)
        self.view.bind('<B1-Motion>', self.motion)
        self.view.bind('<ButtonRelease-1>', self.release)
        self.view.bind('<ButtonPress-2>', lambda event: self.view.scan_mark(event.x, event.y))
        self.view.bind('<B2-Motion>', lambda event: self.view.scan_dragto(event.x, event.y, gain=1))

    def draw(self, root, selected, diagnostics):
        self.view.delete('all')
        error_ids = {error['node_id'] for error in diagnostics}
        rows = []

        def visit(node, depth, order):
            props = node.props
            label, color, _ = BLOCKS.get(node.kind, (node.kind, '#334155', {}))
            x = (20 + 34 * depth + node.layout.get('x', 0)) * self.scale
            y = (20 + 44 * len(rows) + node.layout.get('y', 0)) * self.scale
            details = '  '.join(str(v) for v in props.values() if v)
            rows.append((node, x, y, f'{order}{label}  {details}', color))
            for index, child in enumerate(node.children, 1):
                visit(child, depth + 1, f'{index}. ')

        if root:
            visit(root, 0, '')
        positions = {node.id: (x, y) for node, x, y, _, _ in rows}
        for node, x, y, _, _ in rows:
            if node.parent and node.parent.id in positions:
                px, py = positions[node.parent.id]
                self.view.create_line(px + 12 * self.scale, py + 32 * self.scale,
                                      px + 12 * self.scale, y + 16 * self.scale,
                                      x, y + 16 * self.scale, fill='#64748b')
        for node, x, y, label, color in rows:
            tag = 'node:' + node.id
            text = self.view.create_text(x + 9 * self.scale, y + 16 * self.scale,
                                         text=label, anchor='w', fill='white', tags=(tag,),
                                         font=('Helvetica', max(7, round(11 * self.scale))))
            width = max(165 * self.scale, self.view.bbox(text)[2] - x + 9 * self.scale)
            outline = '#fda4af' if node.id in error_ids else '#93c5fd' if node.id == selected else color
            card = self.view.create_rectangle(x, y, x + width, y + 32 * self.scale,
                                              fill=color, outline=outline, width=2, tags=(tag,))
            self.view.tag_lower(card, text)
        x1, y1, x2, y2 = self.view.bbox('all') or (0, 0, 300, 300)
        self.view.configure(scrollregion=(min(x1 - 20, 0), min(y1 - 20, 0), x2 + 30, y2 + 30))

    def press(self, event):
        tags = self.view.gettags('current')
        tag = next((tag for tag in tags if tag.startswith('node:')), None)
        if tag:
            self.select(tag[5:])
            self.drag = (tag, event.x, event.y, event.x, event.y)
        else:
            self.view.scan_mark(event.x, event.y)

    def motion(self, event):
        if not self.drag:
            self.view.scan_dragto(event.x, event.y, gain=1)
            return
        tag, start_x, start_y, x, y = self.drag
        self.view.move(tag, event.x - x, event.y - y)
        self.drag = (tag, start_x, start_y, event.x, event.y)

    def release(self, event):
        if self.drag:
            tag, x, y, _, _ = self.drag
            self.drag = None
            self.move(tag[5:], (event.x - x) / self.scale, (event.y - y) / self.scale)
