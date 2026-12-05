"""Test RAD/OVCL execution controls without a local INMOS installation."""

import ctypes as c
import json
import os
from pathlib import Path
from queue import Queue
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from project.model import Project, sha
from rad.ui.ovcl_window import OVCLWindow
from toolchain.controller import Controller, StaleImage, State
from toolchain.linkusb_bulk import B4Unavailable, BulkLink, USB_BULK, main as bulk_main


def validate_b4_counters():
    link = BulkLink.__new__(BulkLink)
    link.port = 0
    link.device = None
    link.baseline = {}
    link.port_counters = {}
    samples = {
        0: [0xfffffffe, 100, 4],
        1: [50, 20, 3],
    }

    def control_transfer(_device, request, code, value, port, data, size, _timeout):
        assert (request, code, value, size) == (0xC0, 0xB4, 0, 56)
        data[:7] = b"F271" + bytes([1, port, 5])
        data[24:36] = struct.pack("<3I", 7, 8, 9)
        data[44:52] = struct.pack("<2I", 11, 1)
        for offset, counter in zip((8, 36, 20), samples[port]):
            data[offset:offset + 4] = struct.pack("<I", counter)
        return size

    link.usb = Mock()
    link.usb.libusb_control_transfer.side_effect = control_transfer
    reading = link.b4_status(1)
    assert reading["started"] == reading["data_pending"] == reading["tx_ready"] == 1
    assert (reading["phy_rx"], reading["ack_tx"], reading["rx_enqueued"], reading["malformed_words"]) == (7, 8, 9, 11)
    link.sample_ports(baseline=True)
    samples.update({0: [2, 103, 8], 1: [50, 21, 3]})
    link.sample_ports()
    assert link.port_counters == {
        0: {"tx": 4, "rx": 3, "ack": 4}, 1: {"tx": 0, "rx": 1, "ack": 0}
    }


def validate_b4_retry_after_first_byte():
    link = BulkLink.__new__(BulkLink)
    link.port = 1
    link.write = Mock()
    initial = {"ack_rx": 8, "tx_queue": 0, "tx_waiting_ack": 0}
    link.b4_status = Mock(side_effect=[
        initial, B4Unavailable("STALL"), {**initial, "ack_rx": 9},
        {**initial, "ack_rx": 11},
    ])
    with patch("toolchain.linkusb_bulk.time.sleep"):
        link.write_boot(b"abc")
    assert [call.args for call in link.write.call_args_list] == [(b"a",), (b"bc",)]


def validate_short_boot_blocks():
    link = BulkLink.__new__(BulkLink)
    link.write = Mock()
    link.b4_status = Mock(return_value={"ack_rx": 0, "tx_queue": 0, "tx_waiting_ack": 0})
    link.wait_for_boot_ack = Mock(side_effect=lambda previous, count, _offset: previous + count)
    image = bytes(range(74))
    link.write_boot(image, require_ack=True, block_size=32)
    assert [call.args[0] for call in link.write.call_args_list] == [
        image[:1], image[1:33], image[33:65], image[65:],
    ]
    assert [call.args for call in link.wait_for_boot_ack.call_args_list] == [
        (0, 1, 0), (1, 32, 1), (33, 32, 33), (65, 9, 65),
    ]


def validate_boot_without_reset():
    with TemporaryDirectory() as folder:
        image = Path(folder) / "test.btl"
        image.write_bytes(b"\x02abc")
        link = Mock()
        with (
            patch.dict(os.environ, {"T425_LINKUSB_TELEMETRY_FILE": ""}),
            patch.object(sys, "argv", ["linkusb_bulk", "--no-reset", "--boot-block-size", "32", str(image)]),
            patch("toolchain.linkusb_bulk.signal.signal"),
            patch("toolchain.linkusb_bulk.BulkLink") as bulk,
            patch("toolchain.linkusb_bulk.serve_console", return_value=0),
        ):
            bulk.return_value.__enter__.return_value = link
            assert bulk_main() == 0
        link.reset.assert_not_called()
        link.write_boot.assert_called_once_with(image.read_bytes(), require_ack=True, block_size=32)

    link = BulkLink.__new__(BulkLink)
    link.write = Mock()
    link.b4_status = Mock(side_effect=B4Unavailable("STALL"))
    try:
        link.write_boot(b"abc", require_ack=True)
    except B4Unavailable:
        pass
    else:
        raise AssertionError("O modo sem RESET precisa confirmar o ACK por B4.")
    link.write.assert_not_called()


def validate_usb_configuration_before_claim():
    for initial, claim in ((0, True), (1, True), (0, False)):
        usb = Mock()
        usb.libusb_init.return_value = 0
        usb.libusb_open_device_with_vid_pid.return_value = 1
        usb.libusb_set_configuration.return_value = 0
        usb.libusb_claim_interface.return_value = 0

        def get_configuration(_device, request_type, request, value, index, buffer, size, _timeout):
            assert (request_type, request, value, index, size) == (0x80, 8, 0, 0, 1)
            buffer[0] = initial
            return 1

        usb.libusb_control_transfer.side_effect = get_configuration
        with patch("toolchain.linkusb_bulk.load_libusb", return_value=usb):
            with BulkLink(1, None, claim_interface=claim):
                pass
        if claim and initial == 0:
            usb.libusb_set_configuration.assert_called_once_with(1, 1)
            names = [record[0] for record in usb.method_calls]
            assert names.index("libusb_set_configuration") < names.index("libusb_claim_interface")
        else:
            usb.libusb_set_configuration.assert_not_called()
        if not claim:
            usb.libusb_claim_interface.assert_not_called()


def validate_usb_claim_with_cached_configuration():
    for initial in (0, 1):
        usb = Mock()
        usb.libusb_error_name.return_value = b"LIBUSB_ERROR_PIPE"
        usb.libusb_control_transfer.return_value = -9
        usb.libusb_set_configuration.return_value = 0
        usb.libusb_claim_interface.return_value = 0

        def cached_configuration(_device, config):
            c.cast(config, c.POINTER(c.c_int))[0] = initial
            return 0

        usb.libusb_get_configuration.side_effect = cached_configuration
        with patch("toolchain.linkusb_bulk.load_libusb", return_value=usb):
            link = BulkLink(1, None)
        link.device = 1
        link.claim_bulk_interface()
        usb.libusb_claim_interface.assert_called_once_with(1, 1)
        if initial == 0:
            usb.libusb_set_configuration.assert_called_once_with(1, 1)
        else:
            usb.libusb_set_configuration.assert_not_called()


def validate_bulk_failure_event():
    with TemporaryDirectory() as folder:
        report = Path(folder) / "linkusb.json"
        image = report.with_name("test.btl")
        image.write_bytes(b"\x02abc")
        usb = Mock()
        usb.libusb_init.return_value = 0
        usb.libusb_open_device_with_vid_pid.return_value = 1
        usb.libusb_claim_interface.return_value = 0
        usb.libusb_control_transfer.return_value = 1
        usb.libusb_set_configuration.return_value = 0
        with (
            patch.dict(os.environ, {"T425_LINKUSB_TELEMETRY_FILE": str(report)}),
            patch.object(sys, "argv", ["linkusb_bulk", str(image)]),
            patch("toolchain.linkusb_bulk.signal.signal"),
            patch("toolchain.linkusb_bulk.load_libusb", return_value=usb),
            patch.object(BulkLink, "reset", side_effect=TimeoutError("reset timeout")),
            patch.object(BulkLink, "pin_status", return_value=0),
            patch.object(BulkLink, "b4_status", side_effect=OSError("B4 unavailable")),
        ):
            assert bulk_main() == 1
        events = [json.loads(line) for line in report.with_name("linkusb.events.jsonl").read_text().splitlines()]
        assert [event["name"] for event in events] == ["OnConnect", "OnError", "OnDisconnect"]
        assert events[1]["message"] == "reset timeout"
        assert json.loads(report.read_text())["status"] == "UNBOUND"
        usb.libusb_release_interface.assert_called_once_with(1, 0)
        usb.libusb_close.assert_called_once_with(1)


def validate_bulk_routing():
    window = OVCLWindow()
    execution = window.occam_execution
    with TemporaryDirectory() as folder:
        project = Project(Path(folder) / "project.occam.json")
        controller = Controller(project)
        execution.controller = controller
        window.target_selector.setCurrentIndex(2)
        execution.bulk_ports.actions()[1].trigger()
        item = window.canvas.add_component("LinkUSB", 160, 24)
        item.events["OnReceive"] = "read.data"
        received = []
        item.control.link_event.connect(received.append)
        image = project.root / "hello-new.btl"
        image.touch()
        popen = subprocess.Popen
        child = (
            "import json, os, pathlib; "
            "report = pathlib.Path(os.environ['T425_LINKUSB_TELEMETRY_FILE']); "
            "report.write_text(json.dumps(dict(status='UNBOUND', bytes_sent=20, "
            "bytes_received=12, port=1, ports={'0': dict(tx=0, rx=1, ack=0), "
            "'1': dict(tx=20, rx=12, ack=20)}))); "
            "events = [dict(name='OnConnect', port=1), dict(name='OnReceive', port=1, count=12), "
            "dict(name='OnDisconnect', port=1)]; "
            "report.with_name('linkusb.events.jsonl').write_text("
            "''.join(json.dumps(event) + '\\n' for event in events)); "
            "print('LINKUSB_BULK=PASS (exit with 0)')"
        )

        def start_process(command, **options):
            assert command == [
                sys.executable, "-m", "toolchain.linkusb_bulk", image.name,
                "--no-reset", "--port", "1", "--boot-block-size", "1",
            ]
            assert options["env"]["T425_VM09_BACKEND"] == USB_BULK
            return popen([sys.executable, "-c", child], **options)

        with (
            patch.object(project, "identity", return_value=("test", {})),
            patch.object(controller, "verified_image", return_value=image),
            patch("toolchain.controller.RUNTIME", image),
            patch("toolchain.controller.RUNTIME_SHA256", sha(image)),
            patch("toolchain.controller.subprocess.Popen", side_effect=start_process),
        ):
            execution.toolbar_actions["Run"].trigger()
            controller.wait(timeout=5)
            assert controller.last_result["status"] == "SUCCESS", controller.last_result
        monitor0 = window.canvas.add_component("LinkMonitor", 24, 24)
        monitor1 = window.canvas.add_component("LinkMonitor", 24, 150)
        monitor1.update_properties({"LinkIndex": 1})
        execution.poll()
        assert monitor0.control.telemetry() == {"TXCount": 0, "RXCount": 1, "ACKCount": 0}
        assert monitor1.control.telemetry() == {"TXCount": 20, "RXCount": 12, "ACKCount": 20}
        assert [entry["name"] for entry in received] == ["OnConnect", "OnReceive", "OnDisconnect"]
        assert received[1]["procedure"] == "read.data" and received[1]["count"] == 12
        assert window._component_property_values(item)["BytesReceived"] == "12"
        assert window._component_property_values(item)["Status"] == "UNBOUND"
    assert window.close()


def main():
    validate_b4_counters()
    validate_b4_retry_after_first_byte()
    validate_boot_without_reset()
    validate_short_boot_blocks()
    validate_usb_configuration_before_claim()
    validate_usb_claim_with_cached_configuration()
    validate_bulk_failure_event()
    app = QApplication.instance() or QApplication([])
    window = OVCLWindow()
    execution = window.occam_execution
    execution.report_error = Mock()
    controller = Mock()
    project = Mock(spec=Project)
    project.name = "Hello"
    project.source = "hello.occ"
    project.path = Path("hello.occam.json")
    project.file.return_value.read_bytes.return_value = b"PROC hello()"
    controller.project = project
    controller.events = Queue()
    controller.busy = False

    def start_build():
        controller.busy = True

    controller.build.side_effect = start_build
    with (
        patch("rad.ui.occam_execution.QFileDialog.getOpenFileName",
              return_value=("hello.occam.json", "")),
        patch("rad.ui.occam_execution.Project.open", return_value=project) as open_project,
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
    validate_bulk_routing()
    app.processEvents()
    print("OVCL_OCCAM_EXECUTION=PASS")


if __name__ == "__main__":
    main()
