from pathlib import Path
from queue import Empty
import json, re, time, tkinter as tk
from tkinter import ttk
from editor.occam import OccamEditor
from project.model import Project, ASSETS, sha
from toolchain.controller import Controller, State


class OperationProgress:
    """GUI-independent progress state."""

    STAGES = (
        'OC', 'ILIST', 'ILINK',
        'OCCONF', 'ICOLLECT'
    )

    def __init__(self):
        self.reset()

    def reset(self):
        self.operation = None
        self.started = None
        self.finished = None
        self.completed = set()
        self.stage = ''
        self.state = 'IDLE'

    def begin(self, operation, started):
        self.reset()
        self.operation = operation
        self.started = started
        self.state = (
            'BUILDING' if operation == 'build'
            else 'RUNNING'
        )

    def consume(self, event, now):
        kind = event.get('kind')

        if kind == 'stage':
            self.stage = event.get('stage', '')

        elif kind == 'stage_done':
            result = event.get('result', {})

            if (
                self.operation == 'build'
                and result.get('success')
                and result.get('stage') in self.STAGES
            ):
                self.completed.add(result['stage'])

        elif kind == 'done':
            result = event.get('result', {})

            if result.get('operation') != self.operation:
                return

            status = result.get('status')

            if status == 'SUCCESS':
                self.state = 'SUCCESS'
            elif status == 'CANCELLED':
                self.state = 'CANCELLED'
            else:
                self.state = 'ERROR'

            self.finished = now

        elif kind == 'clean':
            self.reset()

        elif kind == 'state':
            state = event.get('state')

            if state == 'IDLE':
                self.reset()

            elif state in ('BUILD_FAILED', 'RUN_FAILED'):
                self.state = 'ERROR'
                self.finished = now

            elif state == 'CANCELLED':
                self.state = 'CANCELLED'
                self.finished = now

    @property
    def percent(self):
        if self.state == 'SUCCESS':
            return 100

        if self.operation == 'build':
            # Reserve 100% for definitive success.
            return min(
                99,
                int(100 * len(self.completed)
                    / len(self.STAGES))
            )

        return 0

    def elapsed(self, now):
        if self.started is None:
            return 0

        end = (
            self.finished
            if self.finished is not None
            else now
        )

        return max(0, int(end - self.started))


class BaseWindow:
    def __init__(self, root, project=None):
        self.root = root
        self.project = None
        self.controller = None
        self.current_file = None
        self.ticks = 0
        self.event_history = []
        self.diagnostic_messages = []
        self.structured_diagnostics = []
        self.root.title('OCCAM Visual Builder')
        self.root.geometry('1280x860')
        self.root.minsize(920, 540)
        self.root.configure(bg='#111827')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', background='#172235', foreground='#e2e8f0', fieldbackground='#111827', font=('Helvetica', 11))
        style.configure('TButton', padding=(10, 7))
        style.map('TButton', background=[('active', '#304663'), ('disabled', '#172235')], foreground=[('disabled', '#65758a')])
        style.configure('Treeview', background='#111827', fieldbackground='#111827', rowheight=28)
        style.map('Treeview', background=[('selected', '#24466f')])
        style.configure('Title.TLabel', font=('Helvetica', 17, 'bold'))
        style.configure('Accent.TButton', background='#215c9e')
        header = ttk.Frame(root, padding=(16, 14))
        header.pack(fill='x')
        ttk.Label(header, text='OCCAM VISUAL BUILDER', style='Title.TLabel').pack(side='left')
        ttk.Label(header, text='T425  •  macOS x86_64').pack(side='right')
        toolbar = ttk.Frame(root, padding=(12, 4))
        toolbar.pack(fill='x')
        self.buttons = {}
        for key, title, callback in [('new', 'Novo projeto', self.new_project), ('open', 'Abrir projeto', self.open_project),
                                     ('save', 'Salvar', self.save_project), ('saveas', 'Salvar como', self.save_as),
                                     ('build', 'Build', self.build), ('run', 'Run', self.run),
                                     ('stop', 'Stop', self.stop), ('clean', 'Clean Build', self.clean)]:
            button = ttk.Button(toolbar, text=title, command=callback,
                                style='Accent.TButton' if key in ['build', 'run'] else 'TButton')
            button.pack(side='left', padx=3)
            self.buttons[key] = button
        split = ttk.Panedwindow(root, orient='horizontal')
        split.pack(fill='both', expand=True, padx=14, pady=12)
        left = ttk.Frame(split, width=220)
        split.add(left, weight=0)
        self.project_label = ttk.Label(left, text='Nenhum projeto aberto', padding=8, wraplength=200)
        self.project_label.pack(fill='x')
        self.files = ttk.Treeview(left, show='tree', selectmode='browse')
        self.files.pack(fill='both', expand=True)
        self.files.bind('<<TreeviewSelect>>', self.select_file)
        ttk.Label(left, text='Fontes OCCAM e configuração\nBuilds e logs ficam em .ovb/', padding=8,
                  wraplength=205).pack(fill='x')
        self.editor_split = ttk.Panedwindow(split, orient='vertical')
        split.add(self.editor_split, weight=1)
        top = ttk.Frame(self.editor_split)
        self.editor_split.add(top, weight=3)
        self.file_label = ttk.Label(top, text='Editor OCCAM', padding=8)
        self.file_label.pack(fill='x')
        self.document_tabs = ttk.Notebook(top)
        self.document_tabs.pack(fill='both', expand=True)
        self.document_panel = ttk.Frame(self.document_tabs)
        self.document_tabs.add(self.document_panel, text='Nenhum documento')
        self.editor = OccamEditor(self.document_panel, self.modified)
        self.editor.pack(fill='both', expand=True)
        self.editor.text.configure(state='disabled')
        bottom = ttk.Notebook(self.editor_split)
        self.editor_split.add(bottom, weight=1)
        console_frame = ttk.Frame(bottom)
        bottom.add(console_frame, text='Console')
        self.console = tk.Text(console_frame, height=6, wrap='none', state='disabled',
                               bg='#0c1321', fg='#b9c9dd', font=('Menlo', 10), borderwidth=0)
        self.console.pack(fill='both', expand=True)
        diag_frame = ttk.Frame(bottom)
        bottom.add(diag_frame, text='Diagnósticos')
        self.diagnostics = tk.Listbox(diag_frame, height=6, bg='#101827', fg='#fda4af',
                                      font=('Menlo', 10), borderwidth=0)
        self.diagnostics.pack(fill='both', expand=True)
        self.diagnostics.bind('<Double-1>', self.goto_diagnostic)
        art_frame = ttk.Frame(bottom)
        bottom.add(art_frame, text='Artefatos')
        self.artifacts = ttk.Treeview(art_frame, height=6, columns=('bytes', 'hash'), show='tree headings')
        self.artifacts.heading('#0', text='Arquivo gerado')
        self.artifacts.heading('bytes', text='Bytes')
        self.artifacts.heading('hash', text='SHA256')
        self.artifacts.column('bytes', width=80, stretch=False)
        self.artifacts.column('hash', width=260)
        self.artifacts.pack(fill='both', expand=True)

        self.operation_progress = OperationProgress()
        self.progress_controller = None
        self.progress_started = None
        self.progress_animating = False

        self.progress_text = tk.StringVar(
            value='Pronto'
        )
        self.progress_detail = tk.StringVar(
            value='Aguardando operação'
        )
        self.progress_clock = tk.StringVar(
            value='00:00:00'
        )
        self.progress_percent = tk.StringVar(
            value=''
        )

        for name, color in (
            ('Build', '#398bdf'),
            ('Build0', '#64748b'),
            ('Build20', '#3b82f6'),
            ('Build40', '#06b6d4'),
            ('Build60', '#eab308'),
            ('Build80', '#84cc16'),
            ('Build99', '#16a34a'),
            ('Run', '#398bdf'),
            ('Success', '#22c55e'),
            ('Error', '#ef4444'),
            ('Cancelled', '#f97316'),
            ('Idle', '#65758a'),
        ):
            style.configure(
                name + '.Horizontal.TProgressbar',
                background=color,
                troughcolor='#304057',
                bordercolor='#172235',
                lightcolor=color,
                darkcolor=color,
                thickness=12
            )

        progress_panel = ttk.Frame(
            root, padding=(18, 4)
        )
        self.progress_panel = progress_panel
        progress_panel.pack(
            side='bottom', fill='x', before=split
        )

        progress_header = ttk.Frame(progress_panel)
        progress_header.pack(fill='x')

        ttk.Label(
            progress_header,
            textvariable=self.progress_text
        ).pack(side='left')

        ttk.Label(
            progress_header,
            textvariable=self.progress_percent
        ).pack(side='right')

        self.progress_bar = ttk.Progressbar(
            progress_panel,
            orient='horizontal',
            mode='determinate',
            maximum=100,
            style='Idle.Horizontal.TProgressbar'
        )
        self.progress_bar.pack(fill='x', pady=(4, 4), ipady=3)

        progress_footer = ttk.Frame(progress_panel)
        progress_footer.pack(fill='x')

        ttk.Label(
            progress_footer,
            textvariable=self.progress_detail
        ).pack(side='left')

        ttk.Label(
            progress_footer,
            textvariable=self.progress_clock
        ).pack(side='right')

        self.status = tk.StringVar(value='IDLE · Abra ou crie um projeto')
        self.status_label = ttk.Label(
            root, textvariable=self.status,
            padding=(18, 9)
        )
        self.status_label.pack(
            side='bottom', fill='x',
            before=self.progress_panel
        )
        self.setup_management()
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.after(75, self.poll)
        if project: self.load_project(Project.open(project))

    def diagnostic(self, message):
        self.diagnostic_messages.append(str(message))
        match = re.search(r'(Error|Warning|Fatal)-(\w+)-(.+?)\((\d+)\)-\s*(.*)', str(message), re.I)
        if match:
            severity, tool, file, line, detail = match.groups()
            self.structured_diagnostics.append(dict(severity=severity.upper(), tool=tool, file=file, line=int(line), message=detail, original=str(message)))
        self.diagnostics.insert('end', str(message))
        self.diagnostics.see('end')

    def safe(self, callback):
        try: return callback()
        except Exception as error: self.diagnostic(error); return None










    def modified(self):
        if self.controller: self.controller.invalidate()
        self.show_file_name()
        self.update_buttons()


    def run(self):
        if not self.controller: return
        if not self.current_file or not self.current_file.is_relative_to(self.project.root):
            self.diagnostic('Documento externo: abra o fonte do projeto antes de executar.'); return
        if self.editor.modified:
            self.diagnostic('Há alterações não salvas. Salve e compile antes de executar.')
            return
        self.safe(self.controller.run)

    def stop(self):
        if self.controller: self.controller.stop()

    def clean(self):
        if self.controller:
            self.safe(self.controller.clean)
            self.refresh_artifacts()


    def choose_project_file(self, field, pattern, title):
        if not self.project or self.controller.busy: return
        if not self.discard_or_save(): return
        p = filedialog.askopenfilename(title=title, initialdir=self.project.root,
                                       filetypes=[(title, pattern)], parent=self.root)
        if not p: return
        def apply():
            relative = str(Path(p).resolve().relative_to(self.project.root))
            setattr(self.project, field, relative)
            self.project.save()
            self.controller.invalidate()
            self.open_file(Path(p))
        self.safe(apply)


    def goto_diagnostic(self, event=None):
        if not self.diagnostics.curselection(): return
        text = self.diagnostics.get(self.diagnostics.curselection()[0])
        match = re.search(r'(?:Error|Warning|Fatal)-\w+-(.+?\.occ)\((\d+)\)', text, re.I) or re.search(r'([\w./-]+\.occ)[(:]\s*(\d+)', text)
        if match and self.project and self.ready() and self.discard_or_save():
            self.safe(lambda: self.open_file(self.project.file(match[1])))
            self.editor.text.mark_set('insert', 'end-1c' if 'end of file' in text.lower() else match[2] + '.0')
            self.editor.text.see('insert')
            self.editor.text.focus_set()

    def refresh_artifacts(self):
        self.artifacts.delete(*self.artifacts.get_children())
        if not self.controller: return
        record = self.controller.last_result
        if (not record or record.get('operation') == 'run') and self.controller.last_success:
            path = Path(self.controller.last_success['build']) / 'result.json'
            if path.exists(): record = json.loads(path.read_text())
        for stage in (record or {}).get('stages', []):
            for a in stage.get('artifacts', []):
                if Path(a['path']).exists():
                    self.artifacts.insert('', 'end', text=Path(a['path']).name,
                                          values=(a['bytes'], a['sha256']))



    def sync_operation_progress(self):
        controller = self.controller
        progress = self.operation_progress

        if controller is not self.progress_controller:
            progress.reset()
            self.progress_controller = controller
            self.progress_started = None

        if controller is None:
            return

        started = controller.started

        if (
            started is not None
            and started != self.progress_started
        ):
            self.progress_started = started

            state = controller.state

            if state in (
                State.BUILDING,
                State.BUILD_SUCCESS,
                State.BUILD_FAILED
            ):
                operation = 'build'

            elif state in (
                State.RUNNING,
                State.RUN_SUCCESS,
                State.RUN_FAILED
            ):
                operation = 'run'

            else:
                result = controller.last_result or {}
                operation = result.get('operation')

            if operation in ('build', 'run'):
                progress.begin(operation, started)

    def render_operation_progress(self):
        progress = self.operation_progress
        controller = self.controller

        state = progress.state
        stage = progress.stage
        now = time.monotonic()

        cancelling = bool(
            controller
            and controller.busy
            and controller.cancel_event.is_set()
        )

        if cancelling:
            label = 'Cancelamento solicitado'
            color = 'Cancelled'

        elif state == 'BUILDING':
            label = (
                'Compilando · ' + stage
                if stage else 'Preparando compilação'
            )
            percent = progress.percent

            if percent >= 99:
                color = 'Build99'
            elif percent >= 80:
                color = 'Build80'
            elif percent >= 60:
                color = 'Build60'
            elif percent >= 40:
                color = 'Build40'
            elif percent >= 20:
                color = 'Build20'
            else:
                color = 'Build0'

        elif state == 'RUNNING':
            label = 'Executando T425-SIM'
            color = 'Run'

        elif state == 'SUCCESS':
            label = (
                'Compilação concluída'
                if progress.operation == 'build'
                else 'Execução concluída'
            )
            color = 'Success'

        elif state == 'ERROR':
            label = (
                'Falha · ' + stage
                if stage else 'Falha na operação'
            )
            color = 'Error'

        elif state == 'CANCELLED':
            label = 'Operação cancelada'
            color = 'Cancelled'

        else:
            label = 'Pronto'
            color = 'Idle'

        animate = (
            state == 'RUNNING'
            or (
                cancelling
                and progress.operation == 'run'
            )
        )

        if animate and not self.progress_animating:
            self.progress_bar.configure(
                mode='indeterminate'
            )
            self.progress_bar.start(15)
            self.progress_animating = True

        elif not animate and self.progress_animating:
            self.progress_bar.stop()
            self.progress_bar.configure(
                mode='determinate'
            )
            self.progress_animating = False

        self.progress_bar.configure(
            style=color + '.Horizontal.TProgressbar'
        )

        if not animate:
            self.progress_bar.configure(
                value=progress.percent
            )

        self.progress_text.set(label)

        if progress.operation == 'build':
            self.progress_detail.set(
                f'{len(progress.completed)} de '
                f'{len(progress.STAGES)} etapas concluídas'
            )
            self.progress_percent.set(
                f'{progress.percent}%'
            )

        elif animate:
            self.progress_detail.set(
                'Progresso indeterminado'
            )
            self.progress_percent.set('')

        elif state == 'SUCCESS':
            self.progress_detail.set(
                'Execução finalizada'
            )
            self.progress_percent.set('100%')

        elif state in ('ERROR', 'CANCELLED'):
            self.progress_detail.set(
                'Consulte o console e os diagnósticos'
            )
            self.progress_percent.set('')

        else:
            self.progress_detail.set(
                'Aguardando operação'
            )
            self.progress_percent.set('')

        seconds = progress.elapsed(now)
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)

        self.progress_clock.set(
            f'{hours:02d}:{minutes:02d}:{seconds:02d}'
        )

    def poll(self):
        self.ticks += 1
        self.sync_operation_progress()
        if self.controller:
            for _ in range(120):
                try: event = self.controller.events.get_nowait()
                except Empty: break
                self.operation_progress.consume(
                    event, time.monotonic()
                )
                if event['kind'] == 'output':
                    self.console.configure(state='normal')
                    self.console.insert('end', event['text'])
                    if int(self.console.index('end-1c').split('.')[0]) > 2500:
                        self.console.delete('1.0', '500.0')
                    self.console.see('end')
                    self.console.configure(state='disabled')
                else:
                    self.event_history.append(event)
                    if event['kind'] == 'diagnostic': self.diagnostic(event['message'])
                    if event['kind'] in ['done', 'stage_done', 'clean']: self.refresh_artifacts()
            elapsed = time.monotonic() - self.controller.started if self.controller.started else 0
            self.status.set(f'{self.controller.state.value}  ·  {self.controller.current_stage}  ·  {int(elapsed)} s  ·  {self.project.name}')
        self.render_operation_progress()
        self.update_buttons()
        self.root.after(75, self.poll)


from app.management import Management

from app.visual import VisualManagement


class Window(VisualManagement, Management, BaseWindow):
    """Application window with shared transactional document management."""
    pass
