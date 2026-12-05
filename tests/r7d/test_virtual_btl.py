"""Validate the .btl BootSource path through the normal RAD/OVCL Run action."""

import argparse
from pathlib import Path
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from rad.ui.ovcl_window import OVCLWindow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runner", type=Path)
    parser.add_argument("image", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("expected_output")
    args = parser.parse_args()

    app = QApplication([])
    window = OVCLWindow()
    canvas = window.canvas
    empty = canvas.snapshot()
    empty["components"] = []
    canvas.restore(empty)
    node = canvas.add_component("T425", 24, 24)
    node.update_properties({"BootSource": str(args.image.resolve())})
    network = canvas.add_component("TransputerNetwork", 180, 24)
    network.update_properties({"BootNode": node.properties["NodeID"]})

    execution = window.occam_execution
    execution.virtual_runner = str(args.runner.resolve())
    errors = []
    execution.report_error = errors.append

    report = args.report.resolve()
    report.mkdir()
    with (
        patch("rad.ui.occam_execution.Path.home", return_value=report),
        patch("rad.ui.occam_execution.QInputDialog.getInt", return_value=(1000000, True)),
    ):
        execution.toolbar_actions["Run"].trigger()
        assert execution.busy, errors
        assert execution.toolbar_actions["Stop"].isEnabled()
        deadline = time.monotonic() + 60
        while execution.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)

    if execution.busy:
        process = execution.virtual_process
        execution.stop()
        process.waitForFinished(2000)
        raise AssertionError("A execução da imagem .btl não terminou.")

    assert not errors, errors
    output = window.console.toPlainText()
    for expected in (args.expected_output, "OVCL_HOSTIO=PASS exit=0", "run virtual: SUCCESS"):
        assert expected in output, output
    logs = list((report / "Downloads").glob("occam-rede-*/execucao.log"))
    assert len(logs) == 1, logs
    log = logs[0].read_text(encoding="utf-8")
    assert args.expected_output in log and "OVCL_HOSTIO=PASS exit=0" in log, log
    window.close()
    print("OVCL_VIRTUAL_BTL_RUN=PASS")


if __name__ == "__main__":
    main()
