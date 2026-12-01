"""Visual document lifecycle and integration with the existing application window."""
from pathlib import Path
import tkinter as tk

from app.dialogs import choice
from project.files import atomic_bytes, directory, filename, project_lock
from visual.codegen import generate
from visual.editor import VisualEditor
from visual.integration import generate_project
from visual.model import Document
from visual.serialization import dumps, open_document, save, semantic_identity
from visual.validation import validate


class VisualManagement:
    def setup_management(self):
        super().setup_management()
        self.visual = VisualEditor(self.document_tabs, self)
        self.document_tabs.add(self.visual, text='Visual')
        self.document_tabs.bind('<<NotebookTabChanged>>', lambda event: self.update_buttons())
        menu = tk.Menu(self.root.nametowidget(self.root.cget('menu')), tearoff=False)
        parent = self.root.nametowidget(self.root.cget('menu'))
        parent.add_cascade(label='Visual', menu=menu)
        self.visual_menu = menu
        self.buttons['save'].configure(command=lambda: self.invoke_shortcut('save'))
        self.buttons['saveas'].configure(command=lambda: self.invoke_shortcut('saveas'))
        for label, action in [
            ('New Visual Program', self.new_visual), ('Open Visual Program', self.open_visual),
            ('Save Visual Program', self.save_visual), ('Save Visual Program As', self.save_visual_as),
            ('Preview Source', self.preview_visual), ('Export Source', self.export_visual),
            ('Generate Source', self.generate_visual),
        ]:
            menu.add_command(label=label, command=lambda callback=action: self.safe(callback))

    def invoke_shortcut(self, key):
        if self.visual_selected():
            actions = {'save': self.save_visual, 'saveas': self.save_visual_as,
                       'close_document': self.close_visual}
            if key in actions:
                self.safe(actions[key])
                return 'break'
        return super().invoke_shortcut(key)

    def close_visual(self):
        if self.ready() and self.can_leave_visual():
            self.visual.load(None)
            self.document_tabs.select(self.document_panel)
            return True
        return False

    def visual_selected(self):
        return self.document_tabs.select() == str(self.visual)

    def visual_changed(self):
        if self.bound_visual():
            self.controller.invalidate()
        self.update_buttons()

    def bound_visual(self):
        return bool(self.project and self.project.visual_document and self.visual.doc and self.visual.doc.path
                    and Path(self.visual.doc.path) == self.project.file(self.project.visual_document['path']))

    def visual_execution_ready(self):
        linked = self.bound_visual()
        if self.visual_selected() and not linked:
            return False
        return not linked or semantic_identity(self.visual.doc) == self.project.visual_document['semantic_sha256']

    def build(self):
        if self.visual_execution_ready():
            return super().build()
        self.diagnostic('Generate Source from the active visual model before building.')

    def run(self):
        if self.visual_execution_ready():
            return super().run()
        self.diagnostic('Generate Source and build the current visual model before running.')

    def update_buttons(self):
        super().update_buttons()
        if not hasattr(self, 'visual'):
            return
        if self.visual_selected():
            enabled = bool(self.visual.doc and not (self.controller and self.controller.busy))
            for key in ('save', 'saveas'):
                self.buttons[key].configure(state='normal' if enabled else 'disabled')
        if not self.visual_execution_ready():
            for key in ('build', 'run'):
                self.buttons[key].configure(state='disabled')
            for key, menu, index in self.menu_entries:
                if key in ('build', 'run'):
                    menu.entryconfigure(index, state='disabled')

    def can_leave_visual(self):
        if not self.visual.dirty:
            return True
        answer = choice(self, 'visual_unsaved', 'Unsaved visual document', 'Save visual changes before continuing?',
                        [('save', 'Save'), ('discard', 'Discard'), ('cancel', 'Cancel')])
        return answer == 'discard' or answer == 'save' and self.save_visual() is True

    def load_project(self, project):
        if not self.ready() or not self.can_leave_visual():
            return False
        bound = None
        error = None
        if project.visual_document:
            try:
                bound = open_document(project.file(project.visual_document['path']))
            except (OSError, ValueError) as problem:
                error = problem
        if super().load_project(project):
            self.visual.load(bound)
            if error:
                self.diagnostic(f'Unable to open linked visual document: {error}')
            self.document_tabs.select(self.document_panel)
            self.update_buttons()
            return True
        return False

    def close_project(self):
        if self.ready() and self.can_leave_visual() and super().close_project():
            self.visual.load(None)
            self.document_tabs.select(self.document_panel)
            return True
        return False

    def close(self):
        if self.can_leave_visual():
            return super().close()

    def refresh_tree(self):
        super().refresh_tree()
        if not self.project:
            return
        for path in sorted(self.project.root.rglob('*.occvis.json')):
            relative = path.relative_to(self.project.root)
            if path.is_file() and '.ovb' not in relative.parts:
                self.files.insert('', 'end', iid='@visual:' + str(relative), text=str(relative))

    def select_file(self, event=None):
        selected = self.files.selection()
        if selected and selected[0].startswith('@visual:'):
            if self.ready(True):
                path = self.project.file(selected[0][len('@visual:'):])
                self.safe(lambda: self.show_visual(path))
            return
        super().select_file(event)

    def open_file(self, path):
        result = super().open_file(path)
        self.document_tabs.select(self.document_panel)
        return result

    def new_visual(self):
        if not self.ready() or not self.can_leave_visual():
            return
        doc = Document()
        doc.metadata['hostio'] = True
        self.visual.load(doc, saved=False)
        self.document_tabs.select(self.visual)
        self.update_buttons()
        return True

    def show_visual(self, path):
        if not str(path).endswith('.occvis.json'):
            raise ValueError('Choose an .occvis.json document.')
        path = Path(path).expanduser().resolve()
        if not self.visual.doc or self.visual.doc.path != str(path):
            if not self.can_leave_visual():
                return False
            self.visual.load(open_document(path))
        self.document_tabs.select(self.visual)
        self.update_buttons()
        return True

    def open_visual(self):
        if self.ready():
            return self.form('visual_open', 'Open Visual Program',
                             [('path', 'Document', str(self.project.root if self.project else Path.home()), None)],
                             lambda values: self.show_visual(values['path']), 'Open')

    def write_visual(self, path):
        if self.project and path.is_relative_to(self.project.root):
            if '.ovb' in path.relative_to(self.project.root).parts:
                raise ValueError('Choose a directory outside the build output.')
            with project_lock(self.project):
                save(self.visual.doc, path)
        else:
            save(self.visual.doc, path)
        self.visual.saved = dumps(self.visual.doc)
        self.visual.render()
        self.refresh_tree()
        self.update_buttons()
        return True

    def save_visual(self):
        if not self.visual.doc or not self.ready():
            return False
        if self.visual.doc.path:
            return self.safe(lambda: self.write_visual(Path(self.visual.doc.path)))
        return self.save_visual_as()

    def target_form(self, kind, title, default, callback):
        def submit(values):
            parent = directory(values['directory'])
            name = values['filename'].strip()
            if kind == 'visual_save_as':
                if not name or Path(name).name != name or name in {'.', '..'} or '\\' in name:
                    raise ValueError('Enter a filename.')
                if not name.endswith('.occvis.json'):
                    name += '.occvis.json'
            else:
                name = filename(name)
                if not name.endswith('.occ'):
                    raise ValueError('Choose an .occ source filename.')
            path = parent / name
            if path.exists() and choice(self, 'visual_overwrite', 'Replace existing file?', str(path),
                                        [('yes', 'Replace'), ('no', 'Cancel')]) != 'yes':
                return False
            return callback(path)
        return self.form(kind, title, [('filename', 'Filename', default.name, None),
                                       ('directory', 'Directory', str(default.parent), None)], submit, 'Save')

    def save_visual_as(self):
        if not self.visual.doc or not self.ready():
            return False
        default = Path(self.visual.doc.path) if self.visual.doc.path else (
            (self.project.root if self.project else Path.home()) / 'program.occvis.json')
        return self.target_form('visual_save_as', 'Save Visual Program As', default, self.write_visual)

    def source_from_visual(self):
        if not self.visual.doc:
            raise ValueError('Open or create a visual document.')
        for error in validate(self.visual.doc):
            self.diagnostic(f"{error['node_id']}: {error['message']}")
        return generate(self.visual.doc)

    def preview_visual(self):
        source, _ = self.source_from_visual()
        dialog = tk.Toplevel(self.root)
        dialog.title('Visual OCCAM source preview')
        text = tk.Text(dialog, width=84, height=28)
        text.insert('1.0', source)
        text.configure(state='disabled')
        text.pack(fill='both', expand=True)

    def export_visual(self):
        if not self.ready():
            return
        source, _ = self.source_from_visual()
        folder = self.project.root if self.project else Path.home()
        def export(path):
            active = path.resolve() == self.current_file
            if active and not self.discard_or_save():
                return False
            if self.project and path.resolve().is_relative_to(self.project.root):
                if '.ovb' in path.resolve().relative_to(self.project.root).parts:
                    raise ValueError('Choose a directory outside the build output.')
                with project_lock(self.project):
                    atomic_bytes(path, source.encode('utf-8'))
                self.controller.invalidate()
            else:
                atomic_bytes(path, source.encode('utf-8'))
            if active:
                self.open_file(path)
            self.refresh_tree()
            return True
        return self.target_form('visual_export', 'Export Source', folder / 'generated.occ', export)

    def generate_visual(self):
        if not self.ready(True) or not self.discard_or_save():
            return
        self.source_from_visual()
        if not self.visual.doc.path:
            raise ValueError('Save the visual document inside this project first.')
        def commit(path):
            self.visual_source_map = generate_project(self.project, self.visual.doc, path)
            self.visual.saved = dumps(self.visual.doc)
            self.visual.render()
            self.controller.invalidate()
            self.open_file(path)
            self.refresh_tree()
            return True
        target = self.project.file(self.project.source if self.bound_visual() else 'generated.occ')
        return self.target_form('visual_generate', 'Generate Source', target, commit)
