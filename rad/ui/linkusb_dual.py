"""Physical LinkUSB Hello monitor embedded in the RAD workspace."""

import re
import sys

from PySide6.QtCore import QProcess, Signal

from project.model import ROOT
from PySide6.QtWidgets import (
    QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget,
)


class LinkUSBDualPanel(QWidget):
    completed = Signal()
    running = False

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.bridge = QLabel()
        layout.addWidget(self.bridge)
        targets = QHBoxLayout()
        layout.addLayout(targets)
        self.status = []
        self.hostio = []
        for port in range(2):
            panel = QGroupBox(f"Link{port}  ↔  T425-SIM {port + 1}")
            target_layout = QVBoxLayout(panel)
            status = QLabel("Aguardando execução")
            status.setWordWrap(True)
            console = QPlainTextEdit(readOnly=True)
            console.setPlaceholderText("Saída HOSTIO")
            target_layout.addWidget(status)
            target_layout.addWidget(console)
            self.status.append(status)
            self.hostio.append(console)
            targets.addWidget(panel)

        self.log = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.log)
        self.bridge.setText("LinkUSB Bulk 1209:4250 · aguardando execução")
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.process_finished)
        self.process.errorOccurred.connect(self.process_error)
        self.pending = bytearray()
        self.can_rearm = False

    def start(self, image):
        self.running = True
        self.cancelled = False
        self.rearm_required = False
        self.pending.clear()
        self.log.clear()
        self.bridge.setText("LinkUSB Bulk 1209:4250 · abrindo interfaces USB")
        for status, console in zip(self.status, self.hostio):
            status.setText("Aguardando LinkUSB")
            console.clear()
        arguments = ["-u", "-m", "tools.validate_linkusb_two_targets", str(image)]
        if sys.platform == "darwin" and self.can_rearm:
            arguments.append("--rearm")
        self.process.start(sys.executable, arguments)
        self.can_rearm = False

    def read_output(self):
        self.pending.extend(bytes(self.process.readAllStandardOutput()))
        lines = self.pending.split(b"\n")
        self.pending = lines.pop()
        for line in lines:
            self.show_line(line.decode(errors="replace").rstrip("\r"))

    def show_line(self, line):
        self.log.appendPlainText(line)
        if line.startswith("LINKUSB_DUAL_RESET=SKIPPED"):
            self.bridge.setText("LinkUSB conectado · boot simultâneo sem RESET")
            for status in self.status:
                status.setText("Executando")
        if line == "LINKUSB_DUAL_REARM=START":
            self.bridge.setText("LinkUSB ocioso · rearmando os dois T425 pelo USB")
        if line == "LINKUSB_DUAL_REARM=REQUIRED":
            self.rearm_required = True
        result = re.fullmatch(r"LINKUSB_DUAL_LINK([01])=PASS boot_ack=(\d+) hostio_exit=(\d+)", line)
        if result:
            port, count, code = result.groups()
            self.status[int(port)].setText(f"Aprovado · {count} bytes confirmados · saída {code}")
        failure = re.match(r"LINKUSB_DUAL_LINK([01])=FAIL — (.*)", line)
        if failure:
            port, message = failure.groups()
            self.status[int(port)].setText(f"Falhou · {message}")
        output = re.match(r"Link([01]) HOSTIO (stdout|stderr): (.*)", line)
        if output:
            port, stream, message = output.groups()
            self.hostio[int(port)].appendPlainText(message if stream == "stdout" else f"stderr · {message}")

    def process_finished(self, code, exit_status):
        self.read_output()
        if self.pending:
            self.show_line(self.pending.decode(errors="replace"))
            self.pending.clear()
        passed = code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        result = "dois T425 aprovados" if passed else "execução incompleta · consulte o log"
        if self.rearm_required:
            result = "novo boot requer reinicializar as três placas"
        if self.cancelled:
            result = "execução cancelada"
        self.bridge.setText(f"LinkUSB Bulk · {result}")
        for status in self.status:
            if status.text() in {"Aguardando LinkUSB", "Executando"}:
                status.setText("Sem resultado")
        self.can_rearm = passed and not self.cancelled
        self.running = False
        self.completed.emit()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.log.appendPlainText(self.process.errorString())
            self.process_finished(1, QProcess.ExitStatus.CrashExit)

    def stop(self):
        self.cancelled = True
        self.process.kill()
