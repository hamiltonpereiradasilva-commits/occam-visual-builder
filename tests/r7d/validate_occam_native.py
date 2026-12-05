"""Validate the real Build, Run and Stop actions against a copy of a local OCCAM project."""

import argparse
from collections import deque
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from project.model import Project, RUNTIME, RUNTIME_SHA256, sha
from rad.ui.ovcl_window import OVCLWindow
from toolchain.controller import read_linkusb_telemetry


def print_log_tail(path, label):
    with Path(path).open(encoding="utf-8", errors="replace") as stream:
        lines = deque((line.rstrip() for line in stream if line.strip()), maxlen=20)
    if lines:
        print(f"\n--- {label} ---", file=sys.stderr)
        print("\n".join(lines), file=sys.stderr, flush=True)


def wait_for_operation(app, execution, action, stages, timeout, report, errors):
    controller = execution.controller
    previous_result = controller.last_result
    errors.clear()
    deadline = time.monotonic() + timeout

    try:
        action.trigger()
        while controller.busy:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Tempo limite atingido em {action.text()}.")
            app.processEvents()
            time.sleep(0.05)
    finally:
        if controller.busy:
            controller.stop()
            controller.wait(timeout=15)
        execution.poll()
        while not controller.busy and not controller.events.empty():
            execution.poll()
        report.write_text(execution.window.console.toPlainText(), encoding="utf-8")

    result = controller.last_result
    if result is previous_result or result is None:
        detail = errors[-1] if errors else "operação não iniciada"
        raise RuntimeError(f"{action.text()}: {detail}\nRelatório em {report}")
    if result["status"] != "SUCCESS":
        detail = result.get("error", result["status"])
        path = result.get("directory", report)
        stages_run = result["stages"]
        if stages_run and not stages_run[-1]["success"]:
            failed = stages_run[-1]
            for stream in ("stdout", "stderr"):
                log = failed["logs"].get(stream)
                if log:
                    print_log_tail(log["path"], f"{failed['stage']} {stream}")
        raise RuntimeError(f"{action.text()}: {detail}\nRelatório em {path}")

    actual = tuple(stage["stage"] for stage in result["stages"] if stage["success"])
    if actual != stages:
        raise RuntimeError(f"Etapas esperadas {stages}, obtidas {actual}.")
    print(f"{action.text()}=PASS ({', '.join(actual)})", flush=True)
    return result


def validate_link_monitor(monitor, stderr):
    final_lines = re.findall(
        r"^T425SIM_FINAL ([^\n]+)$",
        stderr.read_text(encoding="utf-8", errors="replace"),
        re.MULTILINE,
    )
    if not final_lines:
        raise RuntimeError(f"Estatísticas finais ausentes em {stderr}.")
    counters = dict(re.findall(r"\b(tx|ack)=(\d+)\b", final_lines[-1]))
    if set(counters) != {"tx", "ack"}:
        raise RuntimeError(f"Contadores TX e ACK ausentes em {stderr}.")
    expected = {
        "TXCount": int(counters["tx"]),
        "RXCount": None,
        "ACKCount": int(counters["ack"]),
    }
    actual = {
        monitor.table.item(row, 0).text(): monitor.table.item(row, 1).text()
        for row in range(monitor.table.rowCount())
    }
    displayed = {key: "—" if value is None else str(value) for key, value in expected.items()}
    if monitor.telemetry() != expected or actual != displayed:
        raise RuntimeError(f"LinkMonitor diverge dos contadores nativos: {actual}.")
    print(f"OVCL_LINKMONITOR_NATIVE=PASS (TX={counters['tx']}, ACK={counters['ack']})")


def validate_stop(app, execution, report, errors):
    controller = execution.controller
    deadline = time.monotonic() + 30
    process = None
    try:
        execution.toolbar_actions["Build"].trigger()
        while controller.busy and time.monotonic() < deadline:
            app.processEvents()
            candidate = controller.process
            stop = execution.toolbar_actions["Stop"]
            if candidate is not None and candidate.poll() is None and stop.isEnabled():
                process = candidate
                stop.trigger()
                break
            time.sleep(0.05)
        if process is None:
            detail = errors[-1] if errors else (controller.last_result or {}).get(
                "error", "Nenhum processo do compilador ativo."
            )
            raise RuntimeError(str(detail))
        deadline = time.monotonic() + 15
        while controller.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.05)
        result = controller.last_result or {}
        stages = result.get("stages", ())
        if (controller.busy or process.poll() is None or result.get("status") != "CANCELLED"
                or not stages or stages[-1]["stage"] != "OC" or not stages[-1]["cancelled"]):
            raise RuntimeError(f"Stop não confirmou o cancelamento de OC. Veja {report}")
    finally:
        if controller.busy:
            controller.stop()
            controller.wait(timeout=15)
        execution.poll()
        report.write_text(execution.window.console.toPlainText(), encoding="utf-8")


def validate_distributed_run(app, execution, report_dir, errors):
    report = report_dir / "rad-console.log"
    errors.clear()
    deadline = time.monotonic() + 120
    try:
        with (
            patch("rad.ui.occam_execution.Path.home", return_value=report_dir),
            patch("rad.ui.occam_execution.QInputDialog.getInt", return_value=(1000000, True)),
        ):
            execution.toolbar_actions["Run"].trigger()
            while execution.busy and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.05)
        if execution.busy:
            raise TimeoutError("Tempo limite atingido no Run da rede virtual.")
    finally:
        if execution.virtual_process is not None:
            process = execution.virtual_process
            execution.stop()
            process.waitForFinished(2000)
        report.write_text(execution.window.console.toPlainText(), encoding="utf-8")

    logs = list((report_dir / "Downloads").glob("occam-rede-*/execucao.log"))
    if errors or len(logs) != 1:
        detail = errors[-1] if errors else "Relatório de execução da VM ausente."
        raise RuntimeError(f"{detail}\nVeja {report}")
    output = logs[0].read_text(encoding="utf-8")
    expected = {
        "Distributed OCCAM: 90 -> 91",
        "OVCL_VM_LINK_BOOT node=1 port=2",
        "OVCL_HOSTIO=PASS exit=0",
        "run virtual: SUCCESS",
    }
    if not expected.issubset(output.splitlines()):
        print_log_tail(logs[0], "Run da rede virtual")
        raise RuntimeError(f"Boot, resposta do segundo nó ou encerramento ausente. Veja {logs[0]}")
    for node, port in ((0, 1), (1, 2)):
        match = re.search(rf"^link node={node} port={port} tx=(\d+) rx=(\d+) ack=(\d+)$",
                          output, re.MULTILINE)
        if not match or not all(int(count) > 0 for count in match.groups()):
            print_log_tail(logs[0], "Run da rede virtual")
            raise RuntimeError(f"Tráfego bidirecional ausente no nó {node}, Link{port}. Veja {logs[0]}")
    print("OVCL_INMOS_DISTRIBUTED=PASS", flush=True)


def validate_physical_monitor(monitor, result):
    usb = result["stages"][0].get("linkusb")
    if not result.get("physical") or not usb:
        raise RuntimeError("O Run físico não registrou telemetria do LinkUSB.")
    report = Path(usb["report"])
    if usb != read_linkusb_telemetry(report):
        raise RuntimeError(f"O resultado do controlador diverge do relatório LinkUSB {report}.")
    selected = usb.get("ports", {}).get(str(usb.get("port", 0)), {})
    expected = {"TXCount": usb["bytes_sent"], "RXCount": usb["bytes_received"],
                "ACKCount": selected.get("ack")}
    if monitor.telemetry() != expected or monitor.backend_status != "LinkUSB · Totais da execução":
        raise RuntimeError(f"LinkMonitor diverge dos contadores físicos. Veja {report}")
    print(f"OVCL_LINKUSB_PHYSICAL_MONITOR=PASS (TX={usb['bytes_sent']}, RX={usb['bytes_received']})")


def validate_bulk_events(entries, peer_monitor, result, port):
    stage = result["stages"][0]
    usb = stage["linkusb"]
    events = stage.get("linkusb_events", [])
    delivered = [{key: value for key, value in entry.items() if key not in ("component", "procedure")}
                 for entry in entries]
    names = [event["name"] for event in events]
    if (delivered != events or not names or names[0] != "OnConnect"
            or names[-1] != "OnDisconnect" or set(names[1:-1]) != {"OnReceive"}
            or any(event["port"] != port for event in events)
            or sum(event["count"] for event in events if event["name"] == "OnReceive") != usb["bytes_received"]):
        raise RuntimeError("Eventos LinkUSB incompletos, fora de ordem ou divergentes do tráfego.")
    print("OVCL_LINKUSB_EVENTS=PASS")
    peer = usb.get("ports", {}).get(str(1 - port))
    if peer is None or str(port) not in usb.get("ports", {}):
        print("OVCL_LINKUSB_B4_PORTS=UNAVAILABLE", flush=True)
        return
    expected = {"TXCount": peer["tx"], "RXCount": peer["rx"], "ACKCount": peer["ack"]}
    if peer_monitor.telemetry() != expected:
        raise RuntimeError("O LinkMonitor da segunda porta diverge do relatório B4.")
    print("OVCL_LINKUSB_B4_PORTS=PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("report_dir", type=Path)
    parser.add_argument("--build-timeout", type=float, default=1800)
    parser.add_argument("--expect-stdout", default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stop-only", action="store_true")
    mode.add_argument("--distributed-runner", type=Path)
    mode.add_argument("--physical", action="store_true")
    mode.add_argument("--physical-bulk", action="store_true")
    parser.add_argument("--reuse-build", action="store_true")
    parser.add_argument("--linkusb-port", type=int, choices=(0, 1), default=0)
    args = parser.parse_args()
    if args.linkusb_port and not args.physical_bulk:
        parser.error("--linkusb-port requer --physical-bulk.")
    if args.reuse_build and not args.physical_bulk:
        parser.error("--reuse-build requer --physical-bulk.")
    marker = "OVCL_OCCAM_NATIVE_STOP" if args.stop_only else "OVCL_OCCAM_NATIVE"
    if args.distributed_runner:
        marker = "OVCL_INMOS_DISTRIBUTED"
    if args.physical or args.physical_bulk:
        marker = "OVCL_LINKUSB_PHYSICAL"

    try:
        project = Project.open(args.project)
        if not RUNTIME.is_file():
            raise FileNotFoundError(f"Runtime ausente: {RUNTIME}")
        actual_hash = sha(RUNTIME)
        if actual_hash != RUNTIME_SHA256:
            raise ValueError(
                "O executável local difere do runtime aprovado no código.\n"
                f"Esperado: {RUNTIME_SHA256}\nEncontrado: {actual_hash}"
            )
        args.report_dir = args.report_dir.resolve()
        args.report_dir.mkdir(parents=True, exist_ok=True)
        report = args.report_dir / "rad-console.log"
        copied = project if args.reuse_build else project.save_as(args.report_dir / "projeto")
        copied.identity()

        app = QApplication.instance() or QApplication([])
        window = OVCLWindow()
        execution = window.occam_execution

        errors = []
        execution.report_error = errors.append
        with patch(
            "rad.ui.occam_execution.QFileDialog.getOpenFileName",
            return_value=(str(copied.path), ""),
        ):
            execution.open_action.trigger()
        if execution.controller is None:
            detail = errors[-1] if errors else "A interface não abriu o projeto."
            raise RuntimeError(str(detail))
        try:
            if args.stop_only:
                print("Iniciando OC pela RAD/OVCL para testar o Stop…", flush=True)
                validate_stop(app, execution, report, errors)
                print("OVCL_OCCAM_NATIVE_STOP=PASS", flush=True)
                print(f"Relatórios em {args.report_dir}")
                return 0
            if args.distributed_runner:
                form = project.root / "network.ovcl.json"
                window.canvas.load_form(form)
                window.form_path = form
                execution.virtual_runner = str(args.distributed_runner.resolve())
            if args.reuse_build:
                image = execution.controller.verified_image()
                print(f"Imagem verificada do Build anterior: {image}", flush=True)
            else:
                print("Compilando pelo botão Build da RAD/OVCL…", flush=True)
                wait_for_operation(
                    app, execution, execution.toolbar_actions["Build"],
                    ("OC", "ILIST", "ILINK",
                     *(f"ILINK_{entry}" for entry in copied.additional_entry_procedures),
                     "OCCONF", "ICOLLECT"),
                    args.build_timeout, report, errors,
                )
            if args.distributed_runner:
                print("Executando a imagem INMOS da rede pelo botão Run…", flush=True)
                validate_distributed_run(app, execution, args.report_dir, errors)
                print(f"Relatórios em {args.report_dir}")
                return 0
            monitor = window.canvas.add_component("LinkMonitor", 24, 24)
            if args.physical_bulk:
                window.target_selector.setCurrentIndex(2)
                execution.bulk_ports.actions()[args.linkusb_port].trigger()
                monitor.update_properties({"LinkIndex": args.linkusb_port})
                peer = window.canvas.add_component("LinkMonitor", 24, 144)
                peer.update_properties({"LinkIndex": 1 - args.linkusb_port})
                linkusb = window.canvas.add_component("LinkUSB", 200, 24)
                entries = []
                linkusb.control.link_event.connect(entries.append)
            elif args.physical:
                window.target_selector.setCurrentIndex(1)
            print("Executando pelo botão Run da RAD/OVCL…", flush=True)
            result = wait_for_operation(
                app, execution, execution.toolbar_actions["Run"], ("RUN",), 150, report, errors,
            )
            stdout = Path(result["stages"][0]["logs"]["stdout"]["path"])
            output = stdout.read_text(errors="replace")
            if args.expect_stdout is not None and args.expect_stdout not in output:
                raise RuntimeError(f"Saída esperada ausente. Veja {stdout}")
            if args.physical or args.physical_bulk:
                if args.physical_bulk and result["stages"][0]["environment"]["T425_VM09_BACKEND"] != "USB_BULK":
                    raise RuntimeError("O Run físico não acionou o backend LinkUSB Bulk.")
                validate_physical_monitor(monitor.control, result)
                if args.physical_bulk:
                    if (f"LINKUSB_BULK_RESET=SKIPPED Link{args.linkusb_port}" not in output.splitlines()
                            or not re.search(r"^LINKUSB_BULK_BOOT_ACK=PASS bytes=[1-9][0-9]*$", output, re.MULTILINE)):
                        raise RuntimeError(f"O Run Bulk não confirmou o boot com ACK físico sem RESET. Veja {stdout}")
                    print("OVCL_LINKUSB_NO_RESET=PASS")
                    validate_bulk_events(entries, peer.control, result, args.linkusb_port)
            else:
                stderr = Path(result["stages"][0]["logs"]["stderr"]["path"])
                validate_link_monitor(monitor.control, stderr)
            print(f"{marker}=PASS")
            print(f"Relatórios em {args.report_dir}")
        finally:
            window.close()
    except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as error:
        print(f"{marker}=FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
