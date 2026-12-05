"""Build and run an OCCAM project using the existing INMOS controller."""

from contextlib import ExitStack
import os
from pathlib import Path
from queue import Empty
import re
import tempfile

from PySide6.QtCore import QObject, QProcess, QTimer
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from project.files import atomic_bytes, project_lock
from project.model import Project
from rad.ui.linkusb_dual import LinkUSBDualPanel
from rad.components.topology import TOPOLOGY_SCHEMA, virtual_topology_inputs
from toolchain.controller import Controller, ProjectBusy, StaleImage, State
from toolchain.linkusb_bulk import ENDPOINTS, USB_BULK


class OccamExecution(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.controller = None
        self.editor = window.editor
        self.console = window.console
        self.loaded_source = b""
        self.editor.clear()
        window.source_node.setHidden(True)
        window.tree.itemClicked.connect(self.select_source)
        self.virtual_process = None
        self.debug_active = False
        self.debug_paused = False
        self.debug_continuous = False
        self.debug_input = bytearray()
        self.debug_snapshot = []
        self.virtual_runner = os.environ.get("OCCAM_VM_RUNNER", "")
        self.run_statistics = None
        self.linkusb_telemetry = None
        self.linkusb_final = False
        window._linkusb_runtime_timer.stop()
        self.virtual_registers = {}
        self.virtual_links = {}
        self.virtual_boot_node = ""
        window.target_selector.setItemText(0, "Virtual — T425-SIM")
        window.target_selector.addItem("Físico — LinkUSB")
        window.target_selector.addItem("Físico — LinkUSB Bulk")
        self.dual_target = window.target_selector.count()
        window.target_selector.addItem("Físico — LinkUSB Bulk · dois T425 (Hello)")
        self.dual_panel = LinkUSBDualPanel(window.workspace)
        self.dual_tab = window.workspace.addTab(self.dual_panel, "LinkUSB · dois T425")
        window.workspace.setTabVisible(self.dual_tab, False)
        self.dual_lock = ExitStack()
        self.dual_panel.completed.connect(self.finish_dual)
        window.target_selector.currentIndexChanged.connect(self.target_changed)
        window.canvas.added.connect(self.refresh_monitor)
        window.canvas.history_changed.connect(self.refresh_telemetry)

        menu = window.menuBar().addMenu("Execução OCCAM")
        self.open_action = menu.addAction("Abrir fonte ou projeto OCCAM…", self.open_project)
        self.build_action = menu.addAction("Compilar projeto", self.build)
        self.run_action = menu.addAction("Executar projeto", self.run)
        self.stop_action = menu.addAction("Cancelar operação", self.stop)
        self.bulk_port_menu = menu.addMenu("Porta LinkUSB Bulk")
        self.bulk_ports = QActionGroup(self)
        for port in range(len(ENDPOINTS)):
            action = self.bulk_port_menu.addAction(f"Link{port}")
            action.setCheckable(True)
            action.setData(port)
            self.bulk_ports.addAction(action)
            action.setChecked(port == 0)

        debug_menu = window.menuBar().addMenu("Depuração VM")
        self.debug_start = debug_menu.addAction("Iniciar pausado…", self.start_debug)
        self.debug_step = debug_menu.addAction("Avançar 1 rodada", self.step_debug)
        self.debug_continue = debug_menu.addAction("Continuar", self.continue_debug)
        self.debug_pause = debug_menu.addAction("Pausar", self.pause_debug)

        self.debug_break = debug_menu.addAction("Definir ponto de parada…", self.set_debug_break)
        self.debug_clear = debug_menu.addAction("Remover ponto de parada…", self.clear_debug_break)
        self.debug_memory = debug_menu.addAction("Ler memória…", self.read_virtual_memory)

        project_menu = window.main_menus["Project"]
        project_menu.clear()
        window.main_menus["Run"].clear()
        for name, label, callback in (
            ("New", "Novo projeto OCCAM", self.new_project),
            ("Open", "Abrir fonte ou projeto OCCAM", self.open_project),
            ("Save", "Salvar fonte principal", self.save_source),
        ):
            action = window.main_actions[name]
            action.setToolTip(label)
            action.triggered.connect(callback)
            project_menu.addAction(action)
        self.toolbar_actions = {
            name: window.main_actions[name] for name in ("Build", "Run", "Stop")
        }
        for name, callback in (("Build", self.build), ("Run", self.run), ("Stop", self.stop)):
            action = self.toolbar_actions[name]
            action.setToolTip(name + " — projeto OCCAM")
            action.triggered.connect(callback)
            window.main_menus["Run"].addAction(action)

        self.editor.document().modificationChanged.connect(self.sync_actions)
        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.poll)
        self.sync_actions()
        self.timer.start()
        window.console.setPlainText(
            "RAD/OVCL — Abra um fonte .occ ou um projeto OCCAM para começar."
        )

    @property
    def busy(self):
        return self.dual_panel.running or self.virtual_process is not None or (
            self.controller is not None and self.controller.busy
        )

    def sync_actions(self):
        busy = self.busy
        self.window.target_selector.setEnabled(not busy)
        self.bulk_port_menu.setEnabled(not busy and self.window.target_selector.currentIndex() == 2)
        self.window.topology_action.setEnabled(self.controller is not None and not busy)
        self.window.generate_pgm_action.setEnabled(self.controller is not None and not busy)
        self.open_action.setEnabled(not busy)
        self.build_action.setEnabled(not busy)
        modified = self.editor.document().isModified()
        self.run_action.setEnabled(not busy and not modified)
        self.editor.setReadOnly(self.controller is None or busy)
        for name in ("New", "Open"):
            self.window.main_actions[name].setEnabled(not busy)
        self.window.main_actions["Save"].setEnabled(self.controller is not None and modified and not busy)
        if self.controller is not None and not self.window.source_node.isHidden():
            label = self.controller.project.source + (" *" if modified else "")
            self.window.workspace.setTabText(1, label)
            self.window.source_node.setText(0, label)
        self.stop_action.setEnabled(busy)
        self.debug_start.setEnabled(not busy)
        self.debug_step.setEnabled(self.debug_paused)
        self.debug_continue.setEnabled(self.debug_paused)
        self.debug_break.setEnabled(self.debug_paused)
        self.debug_clear.setEnabled(self.debug_paused)
        self.debug_memory.setEnabled(self.debug_paused)
        self.debug_pause.setEnabled(self.debug_active and self.debug_continuous)
        for name, action in self.toolbar_actions.items():
            action.setEnabled(busy if name == "Stop" else not busy and (name != "Run" or not modified))

    def open_project(self):
        if self.busy:
            return False

        path, _ = QFileDialog.getOpenFileName(
            self.window, "Abrir fonte ou projeto OCCAM",
            str(self.controller.project.root if self.controller else Path.home()),
            "Fonte ou projeto OCCAM (*.occ *.occam.json);;Projetos (*.occam.json);;Fontes (*.occ);;Arquivos JSON (*.json)",
        )
        if not path or not self.can_close():
            return False

        try:
            return self.open_input(path)
        except (OSError, RuntimeError, ValueError, KeyError, AttributeError, TypeError) as error:
            self.report_error(error)
            return False

    def open_input(self, path):
        source = Path(path).expanduser().resolve()
        if source.suffix.lower() != ".occ":
            self.load_project(Project.open(path))
            return True

        for folder in source.parents:
            manifest = folder / "project.occam.json"
            if manifest.is_file():
                project = Project.open(manifest)
                if project.file(project.source) != source:
                    raise ValueError(
                        f"O fonte principal de {project.name} é {project.source}. "
                        "Abra esse fonte ou o manifesto para compilar o projeto."
                    )
                self.load_project(project)
                return True

        data = source.read_bytes()
        text = data.decode("utf-8")
        directives = re.findall(
            r'^\s*#\s*(?:INCLUDE|USE)\b[ \t]*([^\r\n]*)',
            text, re.MULTILINE | re.IGNORECASE,
        )
        bundled = {'"hostio.inc"', '"hostio.lib"', '"convert.lib"'}
        if any(directive.split("--", 1)[0].strip() not in bundled for directive in directives):
            raise ValueError(
                "Este fonte usa arquivos adicionais. Abra o manifesto do projeto "
                "para carregar o PGM, os includes e as bibliotecas."
            )
        match = re.search(r'^PROC\s+([A-Za-z][A-Za-z0-9.]*)\s*\(', text, re.MULTILINE)
        entry, accepted = QInputDialog.getText(
            self.window, "Importar fonte OCCAM",
            "Procedimento de entrada HOSTIO (CHAN OF SP fs, ts)",
            text=match.group(1) if match else "",
        )
        if not accepted:
            return False
        if not entry.strip():
            raise ValueError("Informe o procedimento de entrada HOSTIO.")
        folder, _ = QFileDialog.getSaveFileName(
            self.window, "Salvar projeto do fonte OCCAM em uma nova pasta",
            str(source.parent / f"{source.stem}-projeto"),
        )
        if not folder:
            return False
        project = Project.create(
            folder, name=source.stem, source_filename=source.name,
            imported_source=data, entry_procedure=entry.strip(),
        )
        self.load_project(project)
        return True

    def load_project(self, project):
        source = project.file(project.source).read_bytes()
        text = source.decode("utf-8")
        self.controller = Controller(project)
        self.loaded_source = source
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.window.project_node.setText(0, project.name)
        self.window.source_node.setHidden(False)
        self.window.workspace.setCurrentIndex(1)
        self.virtual_registers.clear()
        self.virtual_links.clear()
        self.update_monitors(None)
        self.console.appendPlainText(f"Projeto OCCAM: {project.name}")
        self.window.statusBar().showMessage(f"{project.name} · Fonte {project.source} · PGM {project.configuration}")
        self.sync_actions()

    def select_source(self, node, _column):
        if node is self.window.source_node and self.controller is not None:
            self.window.workspace.setCurrentIndex(1)
            self.editor.setFocus()

    def can_close(self):
        if self.busy:
            self.window.statusBar().showMessage(
                "Aguarde a execução ou use Stop antes de fechar.", 5000
            )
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
            self.report_error(error)

    def save_source(self):
        if not self.controller or self.busy:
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
            self.report_error(error)
            return False

    def select_configuration(self, name):
        if self.controller is None or self.busy:
            raise ValueError("Abra um projeto OCCAM e aguarde o término da operação.")
        project = self.controller.project
        previous = project.configuration
        configuration = project.select_configuration(name)
        if configuration != previous:
            self.controller.last_success = None
        self.console.appendPlainText(f"Configuração OCCONF: {configuration}")
        self.window.statusBar().showMessage(f"PGM do projeto: {configuration}", 5000)
        self.sync_actions()

    def uses_generated_host_pgm(self):
        if self.controller is None:
            return False
        project = self.controller.project
        components = self.window.canvas.snapshot()["components"]
        networks = [item for item in components if item["kind"] == "TransputerNetwork"]
        if len(networks) != 1:
            return False
        name = networks[0]["properties"]["ConfigurationFile"].strip()
        if not name or Path(name).as_posix() != project.configuration:
            return False
        try:
            expected = self.window.host_pgm(components, project)
            return project.file(project.configuration).read_bytes() == expected.encode("utf-8")
        except (OSError, ValueError):
            return False

    def report_error(self, error):
        self.window.console.appendPlainText(str(error))
        self.window.output_dock.show()
        QMessageBox.warning(self.window, "Execução OCCAM", str(error))

    def start(self, operation):
        if self.busy or (operation == "run" and self.editor.document().isModified()):
            return
        if operation == "run" and any(item.kind in TOPOLOGY_SCHEMA for item in self.window.canvas.items):
            if self.window.target_selector.currentIndex() != 0:
                self.report_error(
                    "O runtime atual executa projetos OCCAM T425 e ainda não recebe "
                    "a topologia Transputer deste formulário."
                )
                return
            if not self.uses_generated_host_pgm():
                self.run_virtual()
                return
        if self.controller is None and not self.open_project():
            return

        if operation == "build" and not self.save_source():
            return
        self.window.output_dock.show()
        if operation == "run":
            self.virtual_registers.clear()
            self.virtual_links.clear()
            self.refresh_telemetry()
            self.update_monitors(None)
        try:
            if operation == "run" and self.window.target_selector.currentIndex() == self.dual_target:
                self.run_dual()
            elif operation == "run" and self.window.target_selector.currentIndex() == 1:
                self.controller.run(physical=True)
            elif operation == "run" and self.window.target_selector.currentIndex() == 2:
                port = self.bulk_ports.checkedAction().data()
                if port:
                    self.controller.run(physical=USB_BULK, port=port)
                else:
                    self.controller.run(physical=USB_BULK)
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

    def run_dual(self):
        with ExitStack() as lock:
            lock.enter_context(project_lock(self.controller.project))
            image = self.controller.verified_image()
            self.dual_lock = lock.pop_all()
        self.window.workspace.setCurrentWidget(self.dual_panel)
        self.dual_panel.start(image)

    def finish_dual(self):
        self.dual_lock.close()
        self.sync_actions()

    def stop(self):
        if self.dual_panel.running:
            self.dual_panel.stop()
        elif self.virtual_process is not None:
            self.virtual_process.setProperty("cancelled", True)
            self.virtual_process.kill()
        elif self.busy:
            try:
                self.controller.stop()
            except OSError as error:
                self.report_error(error)

    def start_debug(self):
        if self.busy:
            return
        if self.window.target_selector.currentIndex() != 0:
            self.report_error("Selecione o alvo Virtual — T425-SIM para depurar.")
            return
        self.run_virtual(debug=True)

    def step_debug(self):
        self.send_debug_command(b"step\n")

    def continue_debug(self):
        if self.debug_paused:
            self.debug_continuous = True
            self.send_debug_command(b"continue\n")

    def pause_debug(self):
        self.debug_continuous = False
        self.sync_actions()

    def select_debug_node(self, title):
        if not self.debug_paused or self.virtual_process is None:
            return None
        nodes = self.virtual_process.property("node_ids")
        node, accepted = QInputDialog.getItem(self.window, title, "Nó", nodes, 0, False)
        return nodes.index(node) if accepted else None

    def debug_address(self, title):
        address, accepted = QInputDialog.getText(self.window, title, "Endereço hexadecimal")
        if not accepted:
            return None
        address = address.strip()
        if not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,8}", address):
            self.report_error("Informe um endereço hexadecimal de 32 bits.")
            return None
        return int(address, 16)

    def set_debug_break(self):
        title = "Definir ponto de parada"
        node = self.select_debug_node(title)
        if node is None:
            return
        address = self.debug_address(title)
        if address is not None:
            self.send_debug_command(f"break {node} {address:08x}\n".encode("ascii"))

    def clear_debug_break(self):
        node = self.select_debug_node("Remover ponto de parada")
        if node is not None:
            self.send_debug_command(f"clear {node}\n".encode("ascii"))

    def read_virtual_memory(self):
        title = "Ler memória"
        node = self.select_debug_node(title)
        if node is None:
            return
        address = self.debug_address(title)
        if address is None:
            return
        count, accepted = QInputDialog.getInt(self.window, title, "Bytes", 16, 1, 256)
        if accepted:
            self.send_debug_command(f"read {node} {address:08x} {count}\n".encode("ascii"))

    def show_debug_notification(self, process, line):
        event, _, detail = line.partition(" ")
        labels = {
            "OVCL_DEBUG_BREAK_SET": "Ponto definido",
            "OVCL_DEBUG_BREAK_CLEAR": "Ponto removido",
            "OVCL_DEBUG_BREAK_HIT": "Ponto atingido",
            "OVCL_DEBUG_MEMORY": "Memória",
            "OVCL_DEBUG_ERROR": "Erro de depuração",
        }
        if event not in labels:
            return False
        if event == "OVCL_DEBUG_BREAK_HIT":
            self.debug_continuous = False
        nodes = process.property("node_ids")
        match = re.match(r"node=(\d+)\b", detail)
        if match and int(match[1]) < len(nodes):
            detail = nodes[int(match[1])] + detail[match.end():]
        self.window.console.appendPlainText(f"{labels[event]}: {detail}")
        return True

    def send_debug_command(self, command):
        if not self.debug_paused or self.virtual_process is None:
            return
        self.debug_paused = False
        self.virtual_process.write(command)
        self.sync_actions()

    def read_debug_output(self, process):
        if process is not self.virtual_process:
            return
        self.debug_input.extend(bytes(process.readAllStandardOutput()))
        while b"\n" in self.debug_input:
            line, _, tail = self.debug_input.partition(b"\n")
            self.debug_input = tail
            decoded = line.decode("utf-8", errors="replace")
            paused = re.fullmatch(r"OVCL_DEBUG_PAUSED round=(\d+)", decoded)
            if paused is None:
                if not self.show_debug_notification(process, decoded):
                    self.debug_snapshot.append(decoded)
                continue
            if self.debug_snapshot:
                self.apply_virtual_snapshot(process, "\n".join(self.debug_snapshot))
                self.debug_snapshot.clear()
            self.debug_paused = True
            if self.debug_continuous:
                self.send_debug_command(b"continue\n")
            else:
                self.window.statusBar().showMessage(f"VM pausada na rodada {paused[1]}")
                self.sync_actions()

    def apply_virtual_snapshot(self, process, output):
        node_ids = process.property("node_ids")
        self.virtual_boot_node = node_ids[0]
        self.virtual_registers = self.parse_registers(output, node_ids)
        self.virtual_links = self.parse_links(output, node_ids)
        self.refresh_telemetry()

    def run_virtual(self, *, debug=False):
        try:
            manifest, nodes = virtual_topology_inputs(self.window.canvas.snapshot()["components"])
            images = []
            root_mode = None
            for index, node in enumerate(nodes):
                properties = node["properties"]
                boot_mode = properties.get("BootMode", "IMAGE")
                if boot_mode == "LINK":
                    if index == 0:
                        raise ValueError("O nó raiz precisa de uma imagem em BootSource.")
                    images.append("--boot-from-link")
                    continue
                if boot_mode == "PROJECT":
                    if self.editor.document().isModified():
                        raise ValueError("Salve e compile o fonte alterado antes de iniciar a rede.")
                    if index != 0:
                        raise ValueError("Use BootMode=PROJECT somente no nó definido em BootNode.")
                    if self.controller is None:
                        raise ValueError("Abra e compile o projeto OCCAM para iniciar a rede.")
                    images.append(str(self.controller.verified_image()))
                    root_mode = "--hostio"
                    continue
                source = properties["BootSource"].strip()
                if not source:
                    raise ValueError(f"{properties['NodeID']}: informe a imagem em BootSource.")
                path = Path(source).expanduser()
                if not path.is_absolute():
                    if self.window.form_path is None:
                        raise ValueError("Salve o formulário ou use caminhos absolutos em BootSource.")
                    path = self.window.form_path.parent / path
                suffix = path.suffix.lower()
                if suffix in (".boot", ".btl"):
                    if index != 0:
                        raise ValueError(f"A imagem {suffix} deve pertencer ao nó definido em BootNode.")
                    root_mode = "--hostio" if suffix == ".btl" else "--root-bootstrap"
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
                self.window, "Rede virtual T425", "Limite de rodadas da VM",
                100000 if root_mode == "--hostio" else 2000, 1, 1000000,
            )
            if not accepted:
                return
            downloads = Path.home() / "Downloads"
            downloads.mkdir(exist_ok=True)
            report = Path(tempfile.mkdtemp(prefix="occam-rede-", dir=downloads))
            topology = report / "rede.t425vm"
            topology.write_bytes(manifest.encode("ascii"))
        except (OSError, ValueError, StaleImage) as error:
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
        self.debug_active = debug
        self.debug_paused = False
        self.debug_continuous = False
        self.debug_input.clear()
        self.debug_snapshot.clear()
        if debug:
            process.readyReadStandardOutput.connect(lambda: self.read_debug_output(process))
        self.virtual_registers.clear()
        self.virtual_links.clear()
        self.refresh_telemetry()
        self.update_monitors(None)
        self.sync_actions()
        self.window.output_dock.show()
        self.window.console.appendPlainText(f"Rede virtual T425: {len(nodes)} nó(s), {rounds} rodadas.")
        arguments = ["--debug"] if debug else []
        if root_mode:
            arguments.append(root_mode)
        process.start(str(runner), [*arguments, str(topology), str(rounds), *images])

    def finish_virtual(self, process, report, code, exit_status):
        if process is not self.virtual_process:
            return
        if self.debug_active:
            self.debug_continuous = False
            self.read_debug_output(process)
            output = "\n".join(self.debug_snapshot)
            if self.debug_input:
                output += "\n" + self.debug_input.decode("utf-8", errors="replace")
        else:
            output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if not output and exit_status == QProcess.ExitStatus.CrashExit:
            output = process.errorString()
        if process.property("cancelled"):
            result = "CANCELLED"
        elif exit_status == QProcess.ExitStatus.NormalExit and code == 0:
            result = "SUCCESS"
            self.debug_active = False
            self.apply_virtual_snapshot(process, output)
        else:
            result = "FAILED"

        self.virtual_process = None
        self.debug_active = False
        self.debug_paused = False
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

    def target_changed(self):
        dual = self.window.target_selector.currentIndex() == self.dual_target
        self.window.workspace.setTabVisible(self.dual_tab, dual)
        if dual:
            self.window.workspace.setCurrentWidget(self.dual_panel)
        self.sync_actions()
        self.refresh_telemetry()

    def refresh_telemetry(self):
        for item in self.window.canvas.items:
            if item.kind in ("CoreDebugger", "LinkMonitor", "LinkUSB"):
                self.refresh_monitor(item)

    def current_usb_telemetry(self):
        target = self.window.target_selector.currentIndex()
        usb = self.linkusb_telemetry
        if usb and target in (1, 2) and (("port" in usb) == (target == 2)):
            return usb
        return None

    def refresh_monitor(self, item):
        if item.kind == "LinkUSB":
            usb = self.current_usb_telemetry()
            if usb:
                self.window.update_linkusb_telemetry(
                    item, usb["status"], usb["bytes_sent"], usb["bytes_received"],
                )
            else:
                self.window.update_linkusb_telemetry(item)
        elif item.kind == "LinkMonitor":
            node = item.properties.get("NodeID")
            port = item.properties.get("LinkIndex", 0)
            if self.window.target_selector.currentIndex() in (1, 2):
                usb = self.current_usb_telemetry() if not node else None
                statistics = None
                if usb:
                    statistics = usb.get("ports", {}).get(str(port))
                    if port == usb.get("port", 0):
                        statistics = {
                            **(statistics or {}),
                            "tx": usb["bytes_sent"], "rx": usb["bytes_received"],
                        }
                scope = "LinkUSB · Totais da execução" if self.linkusb_final else (
                    "LinkUSB · Conectado" if usb and usb["status"] == "CONNECTED"
                    else "LinkUSB · Desconectado"
                )
                item.control.set_run_statistics(statistics, scope)
            elif self.virtual_registers:
                node = node or self.virtual_boot_node
                item.control.set_run_statistics(self.virtual_links.get((node, port)), f"{node} · Link{port}")
            else:
                item.control.set_run_statistics(self.run_statistics if not node else None)
        elif item.kind == "CoreDebugger":
            node = item.properties.get("NodeID") or self.virtual_boot_node
            item.control.set_registers(
                node, self.virtual_registers.get(node), debugging=self.debug_active,
            )

    def update_monitors(self, statistics):
        self.run_statistics = statistics
        self.linkusb_telemetry = None
        self.linkusb_final = False
        self.refresh_telemetry()

    def deliver_linkusb_event(self, entry):
        name, port = entry["name"], entry["port"]
        details = entry.get("message", "")
        if name == "OnReceive":
            details = f'{entry["count"]} bytes'
        self.console.appendPlainText(f"LinkUSB Link{port} {name} {details}".rstrip())
        for item in self.window.canvas.items:
            if item.kind == "LinkUSB" and item.properties.get("Enabled", True):
                item.control.link_event.emit({
                    **entry, "component": item.name, "procedure": item.events.get(name, ""),
                })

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
            elif kind == "linkusb":
                if event["directory"] == str(self.controller.active_directory):
                    self.linkusb_telemetry = event["telemetry"]
                    self.linkusb_final = False
                    self.refresh_telemetry()
            elif kind == "linkusb_event":
                if event["directory"] == str(self.controller.active_directory):
                    self.deliver_linkusb_event(event["entry"])
            elif kind == "done":
                result = event["result"]
                stages = result.get("stages", ())
                usb = stages[-1].get("linkusb") if stages else None
                if (
                    result["operation"] == "run"
                    and result["status"] == "SUCCESS"
                    and not result.get("physical")
                    and self.controller.state == State.RUN_SUCCESS
                    and self.controller.last_result is result
                ):
                    self.update_monitors(stages[-1].get("statistics") if stages else None)
                elif (result.get("physical") and self.controller.last_result is result
                      and result.get("directory") == str(self.controller.active_directory)):
                    self.linkusb_telemetry = usb
                    self.linkusb_final = True
                    self.refresh_telemetry()
                status = f"{result['operation']}: {result['status']}"
                console.appendPlainText(status)
                if usb is not None:
                    console.appendPlainText(
                        f"LinkUSB: {usb['bytes_sent']} bytes enviados, "
                        f"{usb['bytes_received']} bytes recebidos."
                    )
                if result.get("directory"):
                    console.appendPlainText(f"Relatório: {result['directory']}")
                self.window.statusBar().showMessage(status)
        self.sync_actions()
