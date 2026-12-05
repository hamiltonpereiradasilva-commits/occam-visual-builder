#!/bin/zsh
set -eu
set -o pipefail

root=${0:A:h:h}
mode=()
reused_project=''
if [[ "${1:-}" == "--stop-only" ]]; then
    mode=(--stop-only)
    shift
elif [[ "${1:-}" == "--generated-pgm" ]]; then
    mode=(--generated-pgm)
    shift
elif [[ "${1:-}" == "--distributed" ]]; then
    mode=(--distributed-runner)
    shift
elif [[ "${1:-}" == "--physical" || "${1:-}" == "--physical-bulk" ]]; then
    mode=("$1")
    shift
elif [[ "${1:-}" == "--physical-bulk-link1" ]]; then
    mode=(--physical-bulk --linkusb-port 1)
    shift
elif [[ "${1:-}" == "--physical-bulk-run-only" || "${1:-}" == "--physical-bulk-link1-run-only" ]]; then
    if [[ -z "${2:-}" ]]; then
        printf 'Informe o caminho do project.occam.json do Build anterior.\n' >&2
        exit 2
    fi
    mode=(--physical-bulk --reuse-build)
    if [[ "$1" == "--physical-bulk-link1-run-only" ]]; then
        mode+=(--linkusb-port 1)
    fi
    reused_project=$2
    shift 2
fi
local_install=${1:-"$HOME/occam-visual-builder"}
project=${reused_project:-${2:-"$local_install/examples/hello/project.occam.json"}}
if [[ "${mode[1]:-}" == "--distributed-runner" ]]; then
    project="$root/examples/distributed/project.occam.json"
fi
python="$local_install/.venv-rad/bin/python"
relative_runtime=runtime/t425-sim-macos/build/macos/t425-sim

for file in "$python" "$project" "$local_install/$relative_runtime"; do
    if [[ ! -f "$file" ]]; then
        printf 'Arquivo necessário ausente: %s\n' "$file" >&2
        exit 1
    fi
done

mkdir -p "$HOME/Downloads"
report=$(mktemp -d "$HOME/Downloads/occam-execucao.XXXXXX")
printf 'Cópia de teste e relatórios em %s\n' "$report"

# Preserve both the local installation and the downloaded checkout.
copy="$report/ovcl"
mkdir "$copy"
git -C "$root" archive HEAD | tar -x -C "$copy"

mkdir -p "$copy/${relative_runtime:h}"
cp -p "$local_install/$relative_runtime" "$copy/$relative_runtime"
"$python" - "$local_install/toolchain/inmos" "$copy/toolchain/inmos" <<'PY'
import json
from pathlib import Path
from shutil import copy2
import sys

source, dest = map(Path, sys.argv[1:])
for name in json.loads((dest / "manifest.json").read_text()):
    if not (dest / name).is_file():
        copy2(source / name, dest / name)
PY

cd "$copy"
export QT_QPA_PLATFORM=offscreen PYTHONPATH="$copy"
"$python" tests/r7d/test_occam_execution.py | tee "$report/controles.log"
if [[ "${mode[1]:-}" == "--generated-pgm" ]]; then
    "$python" -m tests.r7d.verify_generated_pgm | tee "$report/pgm-hostio.log"
    exit 0
fi
expected=()
if [[ "${mode[1]:-}" == "--distributed-runner" ]]; then
    runner="$report/ovcl-t425-vm"
    "$python" runtime/t425-vm/build_vm.py "$local_install/runtime/t425-sim-macos/baseline" "$runner" \
        2>&1 | tee "$report/build-vm.log"
    mode+=("$runner")
elif [[ "$project" == "$local_install/examples/hello/project.occam.json" || -n "$reused_project" ]]; then
    expected=(--expect-stdout 'Hello world...')
fi
"$python" tests/r7d/validate_occam_native.py "$project" "$report" "${expected[@]}" "${mode[@]}" \
    2>&1 | tee "$report/execucao.log"
