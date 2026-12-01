"""Test RAD/OVCL execution controls without a local INMOS installation."""

from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from rad.ui.ovcl_window import OVCLWindow
from toolchain.controller import State


def main():
    app = QApplication.instance() or QApplication([])
    window = OVCLWindow()
    execution = window.occam_execution
    execution.report_error = Mock()
    controller = Mock()
    controller.project = SimpleNamespace(name="Hello")
    controller.events = Queue()
    controller.busy = False

    def start_build():
        controller.busy = True

    controller.build.side_effect = start_build
    with (
        patch("rad.ui.occam_execution.QFileDialog.getOpenFileName",
              return_value=("hello.occam.json", "")),
        patch("rad.ui.occam_execution.Project.open") as open_project,
        patch("rad.ui.occam_execution.Controller", return_value=controller),
    ):
        execution.toolbar_actions["Build"].trigger()
        open_project.assert_called_once_with("hello.occam.json")
    controller.build.assert_called_once_with()
    assert not execution.open_action.isEnabled()
    assert not execution.toolbar_actions["Run"].isEnabled()
    assert execution.toolbar_actions["Stop"].isEnabled()
    execution.toolbar_actions["Stop"].trigger()
    controller.stop.assert_called_once_with()
    assert not window.close()

    controller.busy = False
    controller.events.put({"kind": "stage", "stage": "OC"})
    controller.events.put({"kind": "output", "text": "Compiler output\n"})
    controller.events.put({
        "kind": "done", "result": {"operation": "build", "status": "SUCCESS"},
    })
    execution.poll()
    assert "Compiler output" in window.console.toPlainText()
    assert "build: SUCCESS" in window.console.toPlainText()
    assert not execution.stop_action.isEnabled()

    execution.run_action.trigger()
    controller.run.assert_called_once_with()
    monitor = window.canvas.add_component("LinkMonitor", 30, 40).control
    controller.last_result = {
        "operation": "run", "status": "SUCCESS",
        "stages": [{"statistics": {"tx": 32, "ack": 31, "read": 30}}],
    }
    controller.state = State.RUN_SUCCESS
    controller.events.put({"kind": "done", "result": controller.last_result})
    execution.poll()
    assert monitor.telemetry() == {"TXCount": 32, "RXCount": None, "ACKCount": 31}
    assert monitor.backend_status == "Totais da execução"
    assert monitor.table.item(1, 1).text() == "—"
    execution.run_action.trigger()
    assert monitor.telemetry() == dict.fromkeys(monitor.telemetry())
    assert monitor.backend_status == "UNBOUND"
    window.target_selector.setCurrentIndex(1)
    execution.run_action.trigger()
    controller.run.assert_called_with(physical=True)
    window.canvas.add_component("T425", 20, 30)
    execution.run_action.trigger()
    execution.report_error.assert_called_once()
    assert "topologia Transputer" in execution.report_error.call_args.args[0]
    assert controller.run.call_count == 3
    assert window.close()
    app.processEvents()
    print("OVCL_OCCAM_EXECUTION=PASS")


if __name__ == "__main__":
    main()
