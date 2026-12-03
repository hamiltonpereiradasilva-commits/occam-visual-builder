"""Build and run an OVCL-generated HOSTIO PGM with the installed toolchain."""

import os
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from project.model import Project
from rad.ui.ovcl_window import OVCLWindow


def verify_operation(session, app, action_name, directory):
    action = session.actions[action_name]
    if not action.isEnabled():
        raise RuntimeError(f"Ação indisponível: {action_name}")
    print(f"{action_name}: iniciado", flush=True)
    action.trigger()
    controller = session.controller
    try:
        while controller.busy:
            app.processEvents()
            controller.wait(0.25)
    except KeyboardInterrupt:
        controller.stop()
        controller.wait()
        raise
    session.poll()
    result = controller.last_result or {}
    log = directory / f"{action_name.lower()}.log"
    log.write_text(session.console.toPlainText(), encoding="utf-8")
    if result.get("status") != "SUCCESS":
        raise RuntimeError(f"{action_name}: {result.get('error', 'falha')}. Log: {log}")
    return result


def main():
    directory = Path(mkdtemp(prefix="ovcl-pgm-"))
    print(f"Projeto de teste e logs: {directory}", flush=True)
    app = QApplication([])
    window = OVCLWindow()
    session = window.project_session
    project = Project.create(directory / "hello", name="Hello OVCL")
    session.load_project(project)
    design = window.canvas.snapshot()
    design["components"] = []
    window.canvas.restore(design)
    window.canvas.add_component("T425", 20, 20)
    window.canvas.add_component("TransputerNetwork", 160, 20)
    design = window.canvas.snapshot()
    design["components"][0]["properties"]["MemoryBytes"] = 2 * 1024 * 1024
    design["components"][1]["properties"]["ConfigurationFile"] = "ovcl-host.pgm"
    window.canvas.restore(design)
    form = project.root / "host.ovcl.json"
    window.canvas.save_form(form)
    window.canvas.load_form(form)

    # Surface GUI errors in the terminal instead of blocking on an offscreen dialog.
    def report_error(_parent, _title, message):
        print(message, flush=True)
        return QMessageBox.StandardButton.Ok

    with patch.object(QMessageBox, "critical", side_effect=report_error):
        window.generate_pgm_action.trigger()
        saved = Project.open(project.path)
        if saved.configuration != "ovcl-host.pgm" or not saved.file(saved.configuration).is_file():
            raise RuntimeError("O projeto não selecionou o PGM gerado.")

        build = verify_operation(session, app, "Build", directory)
        occconf = [stage for stage in build["stages"] if stage["stage"] == "OCCONF"]
        if len(occconf) != 1 or saved.configuration not in occconf[0]["command"]:
            raise RuntimeError("O OCCONF não recebeu o PGM gerado.")
        if (Path(occconf[0]["cwd"]) / saved.configuration).read_bytes() != saved.file(saved.configuration).read_bytes():
            raise RuntimeError("O PGM no snapshot difere do PGM gerado.")
        print("OVCL_PGM_OCCONF=PASS", flush=True)

        run = verify_operation(session, app, "Run", directory)
        stdout = Path(run["stages"][-1]["logs"]["stdout"]["path"]).read_text(errors="replace")
        if "Hello world..." not in stdout:
            raise RuntimeError("A saída real do programa não contém Hello world...")

    print(f"OVCL_PGM_HELLO=PASS | Logs: {directory}", flush=True)
    window.close()


if __name__ == "__main__":
    main()
