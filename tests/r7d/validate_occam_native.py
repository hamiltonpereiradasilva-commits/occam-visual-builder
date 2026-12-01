"""Validate the real Build, Run and Stop actions against a copy of a local OCCAM project."""

import argparse
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from project.model import Project, RUNTIME, RUNTIME_SHA256, sha
from rad.ui.ovcl_window import OVCLWindow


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("report_dir", type=Path)
    parser.add_argument("--build-timeout", type=float, default=1800)
    parser.add_argument("--expect-stdout", default=None)
    parser.add_argument("--stop-only", action="store_true")
    args = parser.parse_args()
    marker = "OVCL_OCCAM_NATIVE_STOP" if args.stop_only else "OVCL_OCCAM_NATIVE"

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
        args.report_dir.mkdir(parents=True, exist_ok=True)
        report = args.report_dir / "rad-console.log"
        copied = project.save_as(args.report_dir / "projeto")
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
            print("Compilando pelo botão Build da RAD/OVCL…", flush=True)
            wait_for_operation(
                app, execution, execution.toolbar_actions["Build"],
                ("OC", "ILIST", "ILINK", "OCCONF", "ICOLLECT"),
                args.build_timeout, report, errors,
            )
            monitor = window.canvas.add_component("LinkMonitor", 24, 24).control
            print("Executando pelo botão Run da RAD/OVCL…", flush=True)
            result = wait_for_operation(
                app, execution, execution.toolbar_actions["Run"], ("RUN",), 150, report, errors,
            )
            stdout = Path(result["stages"][0]["logs"]["stdout"]["path"])
            if args.expect_stdout is not None:
                if args.expect_stdout not in stdout.read_text(errors="replace"):
                    raise RuntimeError(f"Saída esperada ausente. Veja {stdout}")
            stderr = Path(result["stages"][0]["logs"]["stderr"]["path"])
            validate_link_monitor(monitor, stderr)
            print("OVCL_OCCAM_NATIVE=PASS")
            print(f"Relatórios em {args.report_dir}")
        finally:
            window.close()
    except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as error:
        print(f"{marker}=FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
