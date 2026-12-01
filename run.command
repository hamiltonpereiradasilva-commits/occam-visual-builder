#!/bin/zsh
cd -- "${0:A:h}" || exit 1
if (( $# > 0 )); then
    exec /usr/local/bin/python3.14 -m app.main "$@"
fi

if [[ ! -x .venv-rad/bin/python ]]; then
    print -u2 "Ambiente .venv-rad ausente."
    exit 1
fi
exec .venv-rad/bin/python -m rad.ui.ovcl_window
