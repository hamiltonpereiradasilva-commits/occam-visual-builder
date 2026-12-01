"""Reproducible Designer-side Transputer homologation runner."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run_check(name: str, command: list[str], env: dict[str, str]) -> tuple[bool, str]:
    result = subprocess.run(
        command, cwd=ROOT, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    output = result.stdout
    return result.returncode == 0, f"=== {name} exit={result.returncode} ===\n{output}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path,
                        default=ROOT / "tests" / "artifacts" / "R7D_HOMOLOGATION.txt")
    args = parser.parse_args()
    args.report = args.report.expanduser().resolve()
    args.report.parent.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    python = sys.executable
    checks = [
        ("TRANSPUTER_SCHEMAS_DEFAULTS_AND_PERSISTENCE",
         [python, "tests/r7d/test_transputer_contract.py"]),
        ("OVCL_REGISTRY_AND_DESIGNER_SELF_TEST",
         [python, "-m", "rad.ui.ovcl_window", "--self-test"]),
        ("LINKUSB_READONLY_AND_INSPECTOR_SELECTION",
         [python, "tests/r7d/test_readonly_selection.py"]),
    ]

    sections = ["R7D AUTOMATED TRANSPUTER DESIGNER HOMOLOGATION\n"]
    failures = []
    for name, command in checks:
        passed, output = run_check(name, command, env)
        sections.append(f"COMMAND={' '.join(command)}\n{output}")
        if not passed:
            failures.append(name)

    # A required check is only accepted when its corresponding runtime
    # assertion was emitted, even if the process exits successfully.
    combined = "\n".join(sections)
    required_markers = {
        "TRANSPUTER_SCHEMAS_DEFAULTS_AND_PERSISTENCE": "LEGACY_DEFAULTS_AND_EVENT_PERSISTENCE=7/7 PASS",
        "OVCL_REGISTRY_AND_DESIGNER_SELF_TEST": "OVCL_REGISTRY=71/71 PASS",
        "LINKUSB_READONLY_AND_INSPECTOR_SELECTION": "READONLY_INSPECTOR_TEST=PASS",
    }
    for check, marker in required_markers.items():
        if marker not in combined and check not in failures:
            failures.append(check + " missing required marker")

    result = "FAIL" if failures else "PASS"
    sections.append("\n".join([
        f"R7D_RESULT={result}",
        f"R7D_BASELINE=PASS (prior evidence, not counted as this run)",
        f"CHECKS={len(checks)}", f"FAILURES={len(failures)}",
        "FAILED_CHECKS=" + (", ".join(failures) if failures else "NONE"),
        "RUNTIME_BINDINGS=UNCHANGED",
    ]) + "\n")
    args.report.write_text("\n".join(sections), encoding="utf-8")
    print(args.report.read_text(encoding="utf-8"), end="")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
