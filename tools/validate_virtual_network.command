#!/bin/zsh
set -eu
set -o pipefail

root=${0:A:h:h}
install=${1:-"$HOME/occam-visual-builder"}
baseline="$install/runtime/t425-sim-macos/baseline"
python="$install/.venv-rad/bin/python"

mkdir -p "$HOME/Downloads"
report=$(mktemp -d "$HOME/Downloads/occam-vm.XXXXXX")
printf 'Relatórios em %s\n' "$report"
"$python" "$root/runtime/t425-vm/build_vm.py" "$baseline" "$report/ovcl-t425-vm" \
    >"$report/build.log" 2>&1 || { cat "$report/build.log" >&2; exit 1; }
printf 'OVCL-T425-VM 1\nnodes 2\nlink 0 1 1 2\n' >"$report/rede.t425vm"
printf '\101' >"$report/node0.bin"
printf '\102' >"$report/node1.bin"
"$report/ovcl-t425-vm" "$report/rede.t425vm" 2 "$report/node0.bin" "$report/node1.bin" \
    | tee "$report/execucao.log"
grep -q '^node=0 .*Areg=0x00000001 .*instructions=1 cpu_error=0$' "$report/execucao.log"
grep -q '^node=1 .*Areg=0x00000002 .*instructions=1 cpu_error=0$' "$report/execucao.log"
grep -qx 'OVCL_T425_VM=PASS rounds=2' "$report/execucao.log"
printf 'OVCL_VM_TWO_CORES=PASS\n'
"$python" "$root/runtime/t425-vm/build_vm.py" "$baseline" "$report/test-vm-topology" \
    --test-topology >"$report/build-transporte.log" 2>&1 || {
    cat "$report/build-transporte.log" >&2
    exit 1
}
"$report/test-vm-topology" "$report/rede.t425vm" | tee "$report/transporte.log"
grep -qx 'OVCL_VM_TRANSPORT=PASS' "$report/transporte.log"
grep -qx 'OVCL_VM_DMA_TX=PASS' "$report/transporte.log"
