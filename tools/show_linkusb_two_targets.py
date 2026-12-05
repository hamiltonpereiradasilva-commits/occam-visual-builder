"""Open a Qt window for the physical two-target LinkUSB validation."""

import argparse
from pathlib import Path
import re
import sys

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (
    QApplication, QDialog, QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)


class LinkUSBWindow(QDialog):
    def __init__(self, image):
        super().__init__()
        self.image = image.resolve()
        self.setWindowTitle("RAD/OVCL — LinkUSB e dois T425-SIM")
        self.resize(760, 460)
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
        self.start_button = QPushButton("Executar nos dois T425")
        self.start_button.clicked.connect(self.start)
        layout.addWidget(self.start_button)
        self.bridge.setText("LinkUSB Bulk 1209:4250 · aguardando execução")
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.process_finished)
        self.process.errorOccurred.connect(self.process_error)
        self.pending = bytearray()

    def start(self):
        self.start_button.setEnabled(False)
        self.pending.clear()
        self.log.clear()
        self.bridge.setText("LinkUSB Bulk 1209:4250 · abrindo interfaces USB")
        for status, console in zip(self.status, self.hostio):
            status.setText("Aguardando LinkUSB")
            console.clear()
        self.process.start(sys.executable, [
            "-u", "-m", "tools.validate_linkusb_two_targets", str(self.image),
        ])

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
        self.bridge.setText(f"LinkUSB Bulk · {result}")
        for status in self.status:
            if status.text() in {"Aguardando LinkUSB", "Executando"}:
                status.setText("Sem resultado")
        self.start_button.setEnabled(True)

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.log.appendPlainText(self.process.errorString())
            self.process_finished(1, QProcess.ExitStatus.CrashExit)

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            event.ignore()
        else:
            super().closeEvent(event)

    def reject(self):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            super().reject()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    window = LinkUSBWindow(args.image)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
