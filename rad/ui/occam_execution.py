"""Build and run an OCCAM project using the existing INMOS controller."""

import os
from pathlib import Path
from queue import Empty
import re
import tempfile

from PySide6.QtCore import QObject, QProcess, QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QToolBar

from project.model import Project
from rad.components.topology import TOPOLOGY_SCHEMA, virtual_topology_inputs
from toolchain.controller import Controller, ProjectBusy, StaleImage, State


class OccamExecution(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.controller = None
        self.virtual_process = None
        self.virtual_runner = os.environ.get("OCCAM_VM_RUNNER", "")
        self.run_statistics = None
        self.virtual_registers = {}
        self.virtual_links = {}
        self.virtual_boot_node = ""
        window.target_selector.setItemText(0, "Virtual — T425-SIM")
        window.target_selector.addItem("Físico — LinkUSB")
        window.canvas.added.connect(self.refresh_monitor)
        window.canvas.history_changed.connect(self.refresh_telemetry)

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
        return self.virtual_process is not None or (
            self.controller is not None and self.controller.busy
        )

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
        self.virtual_registers.clear()
        self.virtual_links.clear()
        self.refresh_telemetry()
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
            if operation == "run" and self.window.target_selector.currentIndex() == 0:
                self.run_virtual()
                return
            self.report_error(
                "O runtime atual executa projetos OCCAM T425 e ainda não recebe "
                "a topologia Transputer deste formulário."
            )
            return
        if self.controller is None and not self.open_project():
            return

        self.window.output_dock.show()
        if operation == "run":
            self.virtual_registers.clear()
            self.virtual_links.clear()
            self.refresh_telemetry()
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
        if self.virtual_process is not None:
            self.virtual_process.setProperty("cancelled", True)
            self.virtual_process.kill()
        elif self.busy:
            try:
                self.controller.stop()
            except OSError as error:
                self.report_error(error)

    def run_virtual(self):
        try:
            manifest, nodes = virtual_topology_inputs(self.window.canvas.snapshot()["components"])
            images = []
            root_bootstrap = False
            for index, node in enumerate(nodes):
                properties = node["properties"]
                source = properties["BootSource"].strip()
                if not source:
                    raise ValueError(f"{properties['NodeID']}: informe a imagem em BootSource.")
                path = Path(source).expanduser()
                if not path.is_absolute():
                    if self.window.form_path is None:
                        raise ValueError("Salve o formulário ou use caminhos absolutos em BootSource.")
                    path = self.window.form_path.parent / path
                suffix = path.suffix.lower()
                if suffix == ".btl":
                    raise ValueError(f"{properties['NodeID']}: imagens INMOS .btl ainda requerem o IServer.")
                if suffix == ".boot":
                    if index != 0:
                        raise ValueError("A imagem .boot deve pertencer ao nó definido em BootNode.")
                    root_bootstrap = True
                if not path.is_file():
                    raise ValueError(f"{properties['NodeID']}: imagem não encontrada: {path}")
                images.append(str(path.resolve()))

            if not self.virtual_runner:
                runner, _ = QFileDialog.getOpenFileName(
                    self.window, "Selecionar executor ovcl-t425-vm",
                    str(Path.home() / "Downloads"),
                )
                if not runner:
                    return
                self.virtual_runner = runner
            runner = Path(self.virtual_runner).expanduser().resolve()
            if not runner.is_file() or not os.access(runner, os.X_OK):
                self.virtual_runner = ""
                raise ValueError(f"Executor inválido: {runner}")

            rounds, accepted = QInputDialog.getInt(
                self.window, "Rede virtual T425", "Rodadas da VM", 2000, 1, 1000000,
            )
            if not accepted:
                return
            downloads = Path.home() / "Downloads"
            downloads.mkdir(exist_ok=True)
            report = Path(tempfile.mkdtemp(prefix="occam-rede-", dir=downloads))
            topology = report / "rede.t425vm"
            topology.write_bytes(manifest.encode("ascii"))
        except (OSError, ValueError) as error:
            self.report_error(error)
            return

        process = QProcess(self)
        process.setProperty("node_ids", [node["properties"]["NodeID"] for node in nodes])
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.finished.connect(lambda code, status: self.finish_virtual(process, report, code, status))
        process.errorOccurred.connect(
            lambda error: self.finish_virtual(process, report, 1, QProcess.ExitStatus.CrashExit)
            if error == QProcess.ProcessError.FailedToStart else None
        )
        self.virtual_process = process
        self.virtual_registers.clear()
        self.virtual_links.clear()
        self.refresh_telemetry()
        self.update_monitors(None)
        self.sync_actions()
        self.window.output_dock.show()
        self.window.console.appendPlainText(f"Rede virtual T425: {len(nodes)} nó(s), {rounds} rodadas.")
        arguments = ["--root-bootstrap"] if root_bootstrap else []
        process.start(str(runner), [*arguments, str(topology), str(rounds), *images])

    def finish_virtual(self, process, report, code, exit_status):
        if process is not self.virtual_process:
            return
        output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if not output and exit_status == QProcess.ExitStatus.CrashExit:
            output = process.errorString()
        if process.property("cancelled"):
            result = "CANCELLED"
        elif exit_status == QProcess.ExitStatus.NormalExit and code == 0:
            result = "SUCCESS"
            node_ids = process.property("node_ids")
            self.virtual_boot_node = node_ids[0]
            self.virtual_registers = self.parse_registers(output, node_ids)
            self.virtual_links = self.parse_links(output, node_ids)
            self.refresh_telemetry()
        else:
            result = "FAILED"

        self.virtual_process = None
        process.deleteLater()
        self.sync_actions()
        self.window.console.appendPlainText(output.rstrip())
        self.window.console.appendPlainText(f"run virtual: {result}")
        self.window.statusBar().showMessage(f"run virtual: {result}")
        try:
            log = report / "execucao.log"
            log.write_text(output + f"\nrun virtual: {result}\n", encoding="utf-8")
            self.window.console.appendPlainText(f"Relatório: {log}")
        except OSError as error:
            self.report_error(error)

    @staticmethod
    def parse_registers(output, node_ids):
        register_names = ("IPtr", "Wdesc", "Areg", "Breg", "Creg", "MPC", "MIR")
        by_id = {}
        for line in output.splitlines():
            match = re.fullmatch(r"node=(\d{1,3}) (.+) instructions=\d+ cpu_error=0", line)
            if match is None:
                continue
            index = int(match[1])
            if index >= len(node_ids):
                continue
            values = dict(re.findall(r"(\w+)=([^ ]+)", match[2]))
            record = {}
            for name in register_names:
                value = values.get(name, "")
                pattern = r"[01]{118}" if name == "MIR" else r"0x[0-9A-Fa-f]{1,8}"
                if re.fullmatch(pattern, value):
                    record[name] = value
            if all(name in record for name in register_names[:5]):
                by_id[index] = record
        return {node_ids[index]: by_id[index] for index in sorted(by_id)}

    @staticmethod
    def parse_links(output, node_ids):
        links = {}
        for match in re.finditer(
            r"^link node=(\d{1,3}) port=([0-3]) tx=(\d{1,8}) rx=(\d{1,8}) ack=(\d{1,8})$",
            output, re.MULTILINE,
        ):
            node, port, tx, rx, ack = map(int, match.groups())
            if node < len(node_ids):
                links[node_ids[node], port] = {"tx": tx, "rx": rx, "ack": ack}
        return links

    def refresh_telemetry(self):
        for item in self.window.canvas.items:
            if item.kind in ("CoreDebugger", "LinkMonitor"):
                self.refresh_monitor(item)

    def refresh_monitor(self, item):
        if item.kind == "LinkMonitor":
            node = item.properties.get("NodeID")
            port = item.properties.get("LinkIndex", 0)
            if self.virtual_registers:
                node = node or self.virtual_boot_node
                item.control.set_run_statistics(self.virtual_links.get((node, port)), f"{node} · Link{port}")
            else:
                item.control.set_run_statistics(self.run_statistics if not node else None)
        elif item.kind == "CoreDebugger":
            node = item.properties.get("NodeID") or self.virtual_boot_node
            item.control.set_registers(node, self.virtual_registers.get(node))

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
