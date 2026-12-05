"""Exercise the normal Run action with the native T425 VM runner."""

from pathlib import Path
import sys
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from rad.ui.ovcl_window import OVCLWindow


def main():
    report = Path(sys.argv[1]).resolve()
    debug = "--debug" in sys.argv
    distributed = "--distributed" in sys.argv
    source = next((arg for arg in sys.argv[2:] if not arg.startswith("--")), "envio.bin")
    app = QApplication([])
    window = OVCLWindow()
    canvas = window.canvas
    snapshot = canvas.snapshot()
    snapshot["components"] = []
    canvas.restore(snapshot)
    window.form_path = report / "rede.ovcl.json"

    receiver = canvas.add_component("T425", 24, 24)
    sender = canvas.add_component("T425", 180, 24)
    if distributed:
        receiver.update_properties({"BootMode": "LINK"})
    else:
        receiver.update_properties({"BootSource": "recepcao.bin"})
    sender.update_properties({"BootSource": source})
    network = canvas.add_component("TransputerNetwork", 24, 120)
    network.update_properties({"BootNode": sender.properties["NodeID"]})
    link = canvas.add_component("Link", 180, 120)
    link.update_properties({
        "SourceNode": sender.properties["NodeID"],
        "SourceLink": 1,
        "DestinationNode": receiver.properties["NodeID"],
        "DestinationLink": 2,
    })

    root_debugger = canvas.add_component("CoreDebugger", 24, 120)
    receiver_debugger = canvas.add_component("CoreDebugger", 266, 120)
    receiver_id = receiver.properties["NodeID"]
    receiver_debugger.update_properties({"NodeID": receiver_id})
    assert root_debugger.control.backend_status == "UNBOUND"

    tx_monitor = canvas.add_component("LinkMonitor", 24, 200)
    tx_monitor.update_properties({"LinkIndex": 1})
    rx_monitor = canvas.add_component("LinkMonitor", 250, 200)
    rx_monitor.update_properties({"NodeID": receiver_id, "LinkIndex": 2})
    unconnected = canvas.add_component("LinkMonitor", 250, 200)

    execution = window.occam_execution
    execution.virtual_runner = str(report / "ovcl-t425-vm")
    errors = []
    execution.report_error = errors.append
    home = report / (f"gui-debug-{source}" if debug else f"gui-{source}")
    home.mkdir()
    def wait_until(predicate):
        deadline = time.monotonic() + 20
        while not predicate() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert predicate(), window.console.toPlainText()

    with (
        patch("rad.ui.occam_execution.Path.home", return_value=home),
        patch("rad.ui.occam_execution.QInputDialog.getInt", return_value=(12000 if distributed else 2000, True)),
    ):
        action = execution.debug_start if debug else execution.toolbar_actions["Run"]
        action.trigger()
        assert execution.busy, errors
        assert execution.toolbar_actions["Stop"].isEnabled()
        if debug:
            wait_until(execution.debug_step.isEnabled)
            assert window.statusBar().currentMessage() == "VM pausada na rodada 0"
            assert root_debugger.control.telemetry()["IPtr"] == "0x80000070"
            execution.debug_step.trigger()
            wait_until(execution.debug_step.isEnabled)
            assert window.statusBar().currentMessage() == "VM pausada na rodada 1"
            assert root_debugger.control.telemetry()["IPtr"] == "0x80000071"
            sender_id = sender.properties["NodeID"]
            with (
                patch("rad.ui.occam_execution.QInputDialog.getItem", return_value=(sender_id, True)),
                patch("rad.ui.occam_execution.QInputDialog.getText", return_value=("80000072", True)),
            ):
                execution.debug_break.trigger()
                wait_until(execution.debug_step.isEnabled)
                assert f"Ponto definido: {sender_id} address=0x80000072" in window.console.toPlainText()
                execution.debug_continue.trigger()
                wait_until(execution.debug_step.isEnabled)
                assert f"Ponto atingido: {sender_id} address=0x80000072" in window.console.toPlainText()
                assert root_debugger.control.telemetry()["IPtr"] == "0x80000072"
                breakpoint_round = int(window.statusBar().currentMessage().split()[-1])
                assert 1 < breakpoint_round < 129
                execution.debug_clear.trigger()
                wait_until(execution.debug_step.isEnabled)
                assert f"Ponto removido: {sender_id}" in window.console.toPlainText()
            execution.debug_continue.trigger()
            assert execution.debug_pause.isEnabled()
            execution.debug_pause.trigger()
            wait_until(execution.debug_step.isEnabled)
            assert window.statusBar().currentMessage() == f"VM pausada na rodada {breakpoint_round + 128}"
            assert receiver_debugger.control.telemetry()["Areg"] == "0x0000005a"
            with (
                patch("rad.ui.occam_execution.QInputDialog.getItem", return_value=(receiver_id, True)),
                patch("rad.ui.occam_execution.QInputDialog.getText",
                      side_effect=[("80000090", True), ("80001000", True)]),
                patch("rad.ui.occam_execution.QInputDialog.getInt", return_value=(1, True)),
            ):
                execution.debug_memory.trigger()
                wait_until(execution.debug_step.isEnabled)
                assert f"Memória: {receiver_id} address=0x80000090 data=5a" in window.console.toPlainText()
                execution.debug_memory.trigger()
                wait_until(execution.debug_step.isEnabled)
                assert "Erro de depuração: memory unavailable" in window.console.toPlainText()
            execution.debug_continue.trigger()
        wait_until(lambda: not execution.busy)

    assert not errors, errors
    logs = list((home / "Downloads").glob("occam-rede-*/execucao.log"))
    assert len(logs) == 1, logs
    output = logs[0].read_text(encoding="utf-8")
    assert "node=0 " in output and "Areg=0x0000002a" in output.splitlines()[0], output
    assert "node=1 " in output and "Areg=0x0000005a" in output.splitlines()[1], output
    assert "run virtual: SUCCESS" in output, output
    assert "run virtual: SUCCESS" in window.console.toPlainText()
    assert not execution.toolbar_actions["Stop"].isEnabled()
    assert root_debugger.control.telemetry()["Areg"] == "0x0000002a"
    assert receiver_debugger.control.telemetry()["Areg"] == "0x0000005a"
    assert receiver_debugger.control.backend_status == f"Estado final · {receiver_id}"
    assert len(receiver_debugger.control.telemetry()["MIR"]) == 118
    assert receiver_debugger.control.telemetry()["MPC"].startswith("0x")
    assert receiver_debugger.control.table.item(2, 1).text() == "0x0000005a"
    transfers = 98 if distributed else 1
    assert tx_monitor.control.telemetry() == {"TXCount": transfers, "RXCount": 0, "ACKCount": transfers}
    assert rx_monitor.control.telemetry() == {"TXCount": 0, "RXCount": transfers, "ACKCount": 0}
    if distributed:
        assert "OVCL_VM_LINK_BOOT node=1 port=2" in output, output
        print("OVCL_GUI_DISTRIBUTED_BOOT=PASS")
    assert rx_monitor.control.backend_status == f"{receiver_id} · Link2"
    assert rx_monitor.control.table.item(1, 1).text() == str(transfers)
    assert unconnected.control.backend_status == "UNBOUND"
    print("OVCL_LINKMONITOR_PORTS=PASS")
    print("OVCL_COREDEBUGGER=PASS")
    window.close()
    if debug:
        print("OVCL_VM_BREAKPOINT=PASS")
        print("OVCL_VM_MEMORY_READ=PASS")
        print("OVCL_VM_DEBUG=PASS")
    else:
        print("OVCL_VIRTUAL_ROOT_BOOT=PASS" if source.endswith(".boot") else "OVCL_VIRTUAL_RUN=PASS")


if __name__ == "__main__":
    main()
