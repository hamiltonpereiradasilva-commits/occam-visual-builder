"""Connect the OVCL source editor to the existing OCCAM project controller."""

from pathlib import Path
from queue import Empty

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from project.files import atomic_bytes, project_lock
from project.model import Project
from toolchain.controller import Controller


class ProjectSession(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.editor = window.editor
        self.console = window.console
        self.controller = None
        self.loaded_source = b""
        self.editor.clear()
        self.console.clear()
        window.source_node.setHidden(True)
        window.tree.itemClicked.connect(self.select_source)

        commands = {
            "New": ("Project", "Novo projeto OCCAM", self.new_project),
            "Open": ("Project", "Abrir projeto OCCAM", self.open_project),
            "Save": ("Project", "Salvar fonte principal", self.save_source),
            "Build": ("Run", "Compilar projeto", self.build),
            "Run": ("Run", "Executar imagem compilada", self.run),
            "Stop": ("Run", "Parar operação atual", self.stop),
        }
        self.actions = {}
        for menu in ("Project", "Run"):
            window.main_menus[menu].clear()
        for name, (menu, label, callback) in commands.items():
            action = window.main_actions[name]
            action.setToolTip(label)
            action.triggered.connect(callback)
            window.main_menus[menu].addAction(action)
            self.actions[name] = action

        self.editor.document().modificationChanged.connect(self.update_actions)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self.update_actions()

    def update_actions(self):
        controller = self.controller
        busy = controller is not None and controller.busy
        loaded = controller is not None
        modified = self.editor.document().isModified()
        self.editor.setReadOnly(not loaded or busy)
        self.actions["New"].setEnabled(not busy)
        self.actions["Open"].setEnabled(not busy)
        self.actions["Save"].setEnabled(loaded and modified and not busy)
        self.actions["Build"].setEnabled(loaded and not busy)
        self.window.topology_action.setEnabled(loaded and not busy)
        self.window.generate_pgm_action.setEnabled(loaded and not busy)
        self.actions["Run"].setEnabled(
            loaded and not busy and not modified and bool(controller.last_success)
        )
        self.actions["Stop"].setEnabled(busy and not controller.cancel_event.is_set())
        if loaded:
            name = controller.project.source
            label = name + (" *" if modified else "")
            self.window.workspace.setTabText(1, label)
            self.window.source_node.setText(0, label)

    def select_source(self, node, _column):
        if node is self.window.source_node and self.controller is not None:
            self.window.workspace.setCurrentIndex(1)
            self.editor.setFocus()

    def can_close(self):
        if self.controller and self.controller.busy:
            QMessageBox.information(self.window, "Projeto OCCAM", "Aguarde ou use Stop.")
            return False
        if not self.editor.document().isModified():
            return True
        choice = QMessageBox.question(
            self.window, "Fonte alterado", "Salvar o fonte principal?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice == QMessageBox.StandardButton.Save:
            return self.save_source()
        return choice == QMessageBox.StandardButton.Discard

    def new_project(self):
        folder, _ = QFileDialog.getSaveFileName(
            self.window, "Nome da nova pasta do projeto OCCAM"
        )
        if not folder or not self.can_close():
            return
        try:
            project = Project.create(folder, name=Path(folder).name)
            self.load_project(project)
        except (OSError, ValueError, TypeError) as error:
            self.show_error(error)

    def open_project(self):
        filename, _ = QFileDialog.getOpenFileName(
            self.window, "Abrir projeto OCCAM", "",
            "Projeto OCCAM (*.occam.json);;JSON (*.json)",
        )
        if not filename or not self.can_close():
            return
        try:
            self.load_project(Project.open(filename))
        except (OSError, ValueError, TypeError) as error:
            self.show_error(error)

    def load_project(self, project):
        source = project.file(project.source).read_bytes()
        text = source.decode("utf-8")
        controller = Controller(project)
        self.controller = controller
        self.loaded_source = source
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.window.project_node.setText(0, project.name)
        self.window.source_node.setHidden(False)
        self.window.workspace.setCurrentIndex(1)
        self.console.setPlainText(f"Projeto aberto: {project.name}\n{project.path}")
        self.update_actions()

    def select_configuration(self, name):
        controller = self.controller
        if controller is None or controller.busy:
            raise ValueError("Abra um projeto OCCAM e aguarde o término da operação.")
        project = controller.project
        previous = project.configuration
        configuration = project.select_configuration(name)
        if configuration != previous:
            # A different PGM changes the identity checked before Run.
            controller.last_success = None
        self.console.appendPlainText(f"Configuração OCCONF: {configuration}")
        self.window.statusBar().showMessage(f"PGM do projeto: {configuration}", 5000)
        self.update_actions()

    def save_source(self):
        if not self.controller or self.controller.busy:
            return False
        if not self.editor.document().isModified():
            return True
        project = self.controller.project
        try:
            with project_lock(project):
                path = project.file(project.source)
                if path.read_bytes() != self.loaded_source:
                    raise ValueError("O fonte mudou no disco. Reabra o projeto antes de salvar.")
                text = self.editor.toPlainText()
                if b"\r\n" in self.loaded_source and b"\n" not in self.loaded_source.replace(b"\r\n", b""):
                    text = text.replace("\n", "\r\n")
                source = text.encode("utf-8")
                atomic_bytes(path, source)
                self.loaded_source = source
            self.editor.document().setModified(False)
            return True
        except (OSError, ValueError) as error:
            self.show_error(error)
            return False

    def build(self):
        if self.save_source():
            self.start(self.controller.build)

    def run(self):
        if self.controller and not self.editor.document().isModified():
            self.start(self.controller.run)

    def stop(self):
        if self.controller:
            self.start(self.controller.stop)

    def start(self, operation):
        self.window.output_dock.show()
        try:
            operation()
        except (OSError, ValueError, RuntimeError) as error:
            self.show_error(error)
        self.update_actions()

    def show_error(self, error):
        self.console.appendPlainText(str(error))
        QMessageBox.critical(self.window, "Projeto OCCAM", str(error))

    def poll(self):
        if self.controller is None:
            return
        while True:
            try:
                event = self.controller.events.get_nowait()
            except Empty:
                break
            kind = event["kind"]
            if kind == "output":
                self.console.moveCursor(QTextCursor.MoveOperation.End)
                self.console.insertPlainText(event["text"])
            elif kind == "stage":
                self.console.appendPlainText("Etapa " + event["stage"] + "\n")
            elif kind == "diagnostic":
                self.console.appendPlainText(event["message"])
            elif kind == "done":
                result = event["result"]
                self.console.appendPlainText(
                    f"{result['operation'].upper()}: {result['status']}"
                )
                if result.get("directory"):
                    self.console.appendPlainText(result["directory"])
        self.update_actions()
