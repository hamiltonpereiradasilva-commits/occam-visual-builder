"""Test RAD/OVCL execution controls without a local INMOS installation."""

from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from rad.ui.ovcl_window import OVCLWindow
from toolchain.controller import StaleImage, State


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
    active_dir = controller.active_directory = Path("/physical-run")
    other_port = window.canvas.add_component("LinkMonitor", 30, 80)
    other_port.update_properties({"LinkIndex": 1})
    node_monitor = window.canvas.add_component("LinkMonitor", 30, 120)
    node_monitor.update_properties({"NodeID": "Node0"})
    usb = {"status": "CONNECTED", "bytes_sent": 12, "bytes_received": 0}
    controller.events.put({"kind": "linkusb", "directory": "/previous-run", "telemetry": usb})
    execution.poll()
    assert monitor.backend_status == "UNBOUND"
    controller.events.put({"kind": "linkusb", "directory": str(active_dir), "telemetry": usb})
    execution.poll()
    assert monitor.telemetry() == {"TXCount": 12, "RXCount": 0, "ACKCount": None}
    assert monitor.backend_status == "LinkUSB · Conectado"
    assert other_port.control.backend_status == node_monitor.control.backend_status == "UNBOUND"
    usb = {"status": "UNBOUND", "bytes_sent": 30, "bytes_received": 24}
    controller.last_result = {
        "operation": "run", "status": "SUCCESS", "physical": True,
        "directory": str(active_dir), "stages": [{"linkusb": usb}],
    }
    controller.events.put({"kind": "done", "result": controller.last_result})
    execution.poll()
    assert monitor.telemetry() == {"TXCount": 30, "RXCount": 24, "ACKCount": None}
    assert monitor.backend_status == "LinkUSB · Totais da execução"
    assert monitor.table.item(2, 1).text() == "—"
    window.canvas.add_component("T425", 20, 30)
    execution.run_action.trigger()
    execution.report_error.assert_called_once()
    assert "topologia Transputer" in execution.report_error.call_args.args[0]
    assert controller.run.call_count == 3
    window.target_selector.setCurrentIndex(0)
    assert monitor.backend_status == "UNBOUND"
    node = next(item for item in window.canvas.items if item.kind == "T425")
    node.update_properties({"BootMode": "PROJECT"})
    network = window.canvas.add_component("TransputerNetwork", 180, 24)
    network.update_properties({"BootNode": node.properties["NodeID"]})
    execution.toolbar_actions["Build"].trigger()
    assert controller.build.call_count == 2
    controller.busy = False
    execution.poll()
    controller.verified_image.side_effect = StaleImage("Compile novamente.")
    execution.toolbar_actions["Run"].trigger()
    assert str(execution.report_error.call_args.args[0]) == "Compile novamente."
    controller.verified_image.side_effect = None
    with TemporaryDirectory() as folder:
        image = Path(folder) / "compiled.btl"
        controller.verified_image.return_value = image
        execution.virtual_runner = "/bin/sh"
        with (
            patch("rad.ui.occam_execution.QInputDialog.getInt", return_value=(2000, True)),
            patch("rad.ui.occam_execution.Path.home", return_value=Path(folder)),
            patch("rad.ui.occam_execution.QProcess.start") as start,
        ):
            execution.toolbar_actions["Run"].trigger()
        runner, args = start.call_args.args
        assert runner == str(Path("/bin/sh").resolve())
        assert args[0] == "--hostio" and args[-2:] == ["2000", str(image)]
        execution.virtual_process = None
    assert window.close()
    app.processEvents()
    print("OVCL_OCCAM_EXECUTION=PASS")


if __name__ == "__main__":
    main()
