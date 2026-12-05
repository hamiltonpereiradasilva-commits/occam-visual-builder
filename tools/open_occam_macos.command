#!/bin/zsh
set -eu

cd -- "${0:A:h:h}"
export OVCL_MAC_INSTALL="${OVCL_MAC_INSTALL:-$HOME/occam-visual-builder}"
python="$OVCL_MAC_INSTALL/.venv-rad/bin/python"
if [[ ! -x "$python" ]]; then
    print -u2 "Python da RAD não encontrado em $python"
    exit 1
fi

if (( $# > 0 )); then
    exec "$python" -m rad.ui.ovcl_window --project "$1"
fi

folder="$HOME/Documents/OccamProjects/Hello-LinkUSB"
project="$folder/project.occam.json"
"$python" - "$folder" <<'PY'
from pathlib import Path
import sys

from project.model import Project

folder = Path(sys.argv[1])
manifest = folder / "project.occam.json"
try:
    if not manifest.exists():
        Project.create(folder)
except (OSError, ValueError) as error:
    sys.exit(f"Não foi possível preparar {manifest} · {error}")
PY
exec "$python" -m rad.ui.ovcl_window --linkusb-dual-project "$project"
