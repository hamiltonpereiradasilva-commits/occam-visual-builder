"""Build and run an OVCL-generated HOSTIO PGM with the installed toolchain."""

import argparse
import os
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from project.model import Project
from rad.ui.ovcl_window import OVCLWindow


def verify_operation(session, app, action_name, directory):
    action = session.toolbar_actions[action_name]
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
    log.write_text(session.window.console.toPlainText(), encoding="utf-8")
    if result.get("status") != "SUCCESS":
        raise RuntimeError(f"{action_name}: {result.get('error', 'falha')}. Log: {log}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation-only", action="store_true")
    args = parser.parse_args()
    directory = Path(mkdtemp(prefix="ovcl-pgm-"))
    print(f"Projeto de teste e logs: {directory}", flush=True)
    app = QApplication([])
    window = OVCLWindow()
    session = window.occam_execution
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

    errors = []
    with patch.object(session, "report_error", side_effect=errors.append):
        window.generate_pgm_action.trigger()
        if errors:
            raise RuntimeError(str(errors[-1]))
        saved = Project.open(project.path)
        pgm = saved.file(saved.configuration)
        if saved.configuration != "ovcl-host.pgm" or not pgm.is_file():
            raise RuntimeError("O projeto não selecionou o PGM gerado.")
        if b'#USE "hello.cah"' not in pgm.read_bytes():
            raise RuntimeError("O PGM não referencia o módulo do projeto.")
        if args.generation_only:
            original = project.file(project.source).read_bytes()
            session.editor.setPlainText(original.decode("utf-8") + "\n")
            session.editor.document().setModified(True)
            if session.toolbar_actions["Run"].isEnabled():
                raise RuntimeError("Run está habilitado com o fonte alterado.")
            with patch.object(session.controller, "build") as build:
                session.toolbar_actions["Build"].trigger()
                build.assert_called_once_with()
            if project.file(project.source).read_bytes() != original + b"\n":
                raise RuntimeError("Build não salvou o fonte alterado.")
            with patch.object(session.controller, "run") as run:
                session.toolbar_actions["Run"].trigger()
                run.assert_called_once_with()
            print("OVCL_PGM_GENERATION=PASS", flush=True)
            window.close()
            return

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
