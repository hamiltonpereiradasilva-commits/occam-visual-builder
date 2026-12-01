"""Build and run an OCCAM project using the existing INMOS controller."""

from queue import Empty

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox, QToolBar

from project.model import Project
from rad.components.topology import TOPOLOGY_SCHEMA
from toolchain.controller import Controller, ProjectBusy, StaleImage, State


class OccamExecution(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.controller = None
        self.run_statistics = None
        window.target_selector.setItemText(0, "Virtual — T425-SIM")
        window.target_selector.addItem("Físico — LinkUSB")
        window.canvas.added.connect(self.refresh_monitor)

        menu = window.menuBar().addMenu("Execução OCCAM")
        self.open_action = menu.addAction("Abrir projeto OCCAM…", self.open_project)
        self.build_action = menu.addAction("Compilar projeto", self.build)
        self.run_action = menu.addAction("Executar projeto", self.run)
        self.stop_action = menu.addAction("Cancelar operação", self.stop)

        callbacks = {"Build": self.build, "Run": self.run, "Stop": self.stop}
        self.toolbar_actions = {}
        for toolbar in window.findChildren(QToolBar):
            for action in toolbar.actions():
                name = action.text()
                if name in callbacks:
                    self.toolbar_actions[name] = action
                    action.setToolTip(name + " — projeto OCCAM")
                    action.triggered.connect(callbacks[name])

        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.poll)
        self.sync_actions()
        self.timer.start()
        window.console.setPlainText(
            "RAD/OVCL — Abra um projeto no menu Execução OCCAM para compilar ou executar."
        )

    @property
    def busy(self):
        return self.controller is not None and self.controller.busy

    def sync_actions(self):
        busy = self.busy
        self.window.target_selector.setEnabled(not busy)
        self.open_action.setEnabled(not busy)
        self.build_action.setEnabled(not busy)
        self.run_action.setEnabled(not busy)
        self.stop_action.setEnabled(busy)
        for name, action in self.toolbar_actions.items():
            action.setEnabled(busy if name == "Stop" else not busy)

    def open_project(self):
        if self.busy:
            return False

        path, _ = QFileDialog.getOpenFileName(
            self.window, "Abrir projeto OCCAM", "",
            "Projetos OCCAM (*.occam.json);;Arquivos JSON (*.json)",
        )
        if not path:
            return False

        try:
            controller = Controller(Project.open(path))
        except (OSError, RuntimeError, ValueError, KeyError, AttributeError, TypeError) as error:
            self.report_error(error)
            return False

        self.controller = controller
        self.update_monitors(None)
        self.window.console.appendPlainText(f"Projeto OCCAM: {controller.project.name}")
        self.window.statusBar().showMessage(f"Projeto aberto: {controller.project.name}")
        return True

    def report_error(self, error):
        self.window.console.appendPlainText(str(error))
        self.window.output_dock.show()
        QMessageBox.warning(self.window, "Execução OCCAM", str(error))

    def start(self, operation):
        if self.busy:
            return
        if any(item.kind in TOPOLOGY_SCHEMA for item in self.window.canvas.items):
            self.report_error(
                "O runtime atual executa projetos OCCAM T425 e ainda não recebe "
                "a topologia Transputer deste formulário."
            )
            return
        if self.controller is None and not self.open_project():
            return

        self.window.output_dock.show()
        if operation == "run":
            self.update_monitors(None)
        try:
            if operation == "run" and self.window.target_selector.currentIndex() == 1:
                self.controller.run(physical=True)
            else:
                getattr(self.controller, operation)()
        except (ProjectBusy, StaleImage, OSError, ValueError) as error:
            self.report_error(error)
        finally:
            self.sync_actions()

    def build(self):
        self.start("build")

    def run(self):
        self.start("run")

    def stop(self):
        if self.busy:
            try:
                self.controller.stop()
            except OSError as error:
                self.report_error(error)

    def refresh_monitor(self, item):
        if item.kind == "LinkMonitor":
            item.control.set_run_statistics(self.run_statistics)

    def update_monitors(self, statistics):
        self.run_statistics = statistics
        for item in self.window.canvas.items:
            self.refresh_monitor(item)

    def poll(self):
        if self.controller is None:
            return

        console = self.window.console
        for _ in range(100):
            try:
                event = self.controller.events.get_nowait()
            except Empty:
                break
            kind = event["kind"]
            if kind == "output":
                console.insertPlainText(event["text"])
            elif kind == "stage":
                console.appendPlainText(f"[{event['stage']}]")
            elif kind == "diagnostic":
                console.appendPlainText(event["message"])
            elif kind == "done":
                result = event["result"]
                stages = result.get("stages", ())
                if (
                    result["operation"] == "run"
                    and result["status"] == "SUCCESS"
                    and not result.get("physical")
                    and self.controller.state == State.RUN_SUCCESS
                    and self.controller.last_result is result
                ):
                    self.update_monitors(stages[-1].get("statistics") if stages else None)
                status = f"{result['operation']}: {result['status']}"
                console.appendPlainText(status)
                usb = stages[-1].get("linkusb") if stages else None
                if usb is not None:
                    console.appendPlainText(
                        f"LinkUSB: {usb['bytes_sent']} bytes enviados, "
                        f"{usb['bytes_received']} bytes recebidos."
                    )
                if result.get("directory"):
                    console.appendPlainText(f"Relatório: {result['directory']}")
                self.window.statusBar().showMessage(status)
        self.sync_actions()
