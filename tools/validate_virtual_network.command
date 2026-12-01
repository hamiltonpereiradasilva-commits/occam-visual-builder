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

# Build two RAM programs using the T425 instruction encoding.
"$python" - "$report" <<'PY'
from pathlib import Path
import sys

folder = Path(sys.argv[1])
image_start = 0x80000070
buffer = 0x80000090
wait = bytes.fromhex("60 0e")  # j -2

def ldc(value):
    digits = [int(digit, 16) for digit in f"{value:x}"]
    return bytes([*(0x20 + digit for digit in digits[:-1]), 0x40 + digits[-1]])

def transfer(channel, opcode):
    return ldc(buffer) + ldc(channel) + ldc(1) + bytes([opcode])

# OUT Link1, then set Areg to prove the sender resumed.
sender = transfer(0x80000004, 0xFB) + ldc(0x2A) + wait
# IN Link2, then read the received byte from the destination buffer.
receiver = transfer(0x80000018, 0xF7) + ldc(buffer) + bytes([0xF1]) + wait
assert max(len(sender), len(receiver)) <= buffer - image_start
(folder / "envio.bin").write_bytes(sender.ljust(buffer - image_start, bytes(1)) + bytes([0x5A]))
(folder / "recepcao.bin").write_bytes(receiver.ljust(buffer - image_start + 1, bytes(1)))
# The hardware bootstrap places the workspace just past the payload.
# Pad the payload to keep workspace writes clear of the send buffer.
boot = (folder / "envio.bin").read_bytes().ljust(128, bytes(1))
(folder / "raiz.boot").write_bytes(bytes([len(boot)]) + boot)
(folder / "truncado.boot").write_bytes(bytes([len(boot)]) + boot[:-1])
(folder / "nao-lido.boot").write_bytes(bytes([len(boot)]) + boot + bytes([0xFF]))

external = 0x80001000
# Receive two stream bytes on Link0 into external RAM and read them back.
stream = (
    ldc(external) + ldc(0x80000010) + ldc(2) + bytes([0xF7])
    + ldc(external) + bytes([0xF1]) + ldc(external + 1) + bytes([0xF1]) + wait
).ljust(128, bytes(1))
(folder / "fluxo.boot").write_bytes(bytes([len(stream)]) + stream + bytes([0x12, 0xA7]))
PY

"$report/ovcl-t425-vm" "$report/rede.t425vm" 2000 "$report/envio.bin" "$report/recepcao.bin" \
    | tee "$report/programas.log"
grep -q '^node=0 .*Areg=0x0000002a .*cpu_error=0$' "$report/programas.log"
grep -q '^node=1 .*Areg=0x0000005a .*cpu_error=0$' "$report/programas.log"
grep -qx 'OVCL_T425_VM=PASS rounds=2000' "$report/programas.log"
printf 'OVCL_VM_PROGRAM_LINK=PASS\n'

# A core that does not execute IN leaves the received slot pending.
"$report/ovcl-t425-vm" "$report/rede.t425vm" 2000 "$report/envio.bin" "$report/node1.bin" \
    | tee "$report/link-pendente.log"
grep -qx 'link node=0 port=1 tx=1 rx=0 ack=1' "$report/link-pendente.log"
grep -qx 'link node=1 port=2 tx=0 rx=0 ack=0' "$report/link-pendente.log"


QT_QPA_PLATFORM=offscreen PYTHONPATH="$root" "$python" \
    "$root/tests/r7d/test_virtual_execution.py" "$report" | tee "$report/rad-ovcl.log"
grep -qx 'OVCL_VIRTUAL_RUN=PASS' "$report/rad-ovcl.log"
grep -qx 'OVCL_COREDEBUGGER=PASS' "$report/rad-ovcl.log"
grep -qx 'OVCL_LINKMONITOR_PORTS=PASS' "$report/rad-ovcl.log"

if "$report/ovcl-t425-vm" --root-bootstrap "$report/rede.t425vm" 2000 \
    "$report/truncado.boot" "$report/recepcao.bin" >"$report/bootstrap-invalido.log" 2>&1; then
    printf 'O executor aceitou uma imagem de bootstrap truncada.\n' >&2
    exit 1
fi
grep -q 'invalid or unreadable link bootstrap image' "$report/bootstrap-invalido.log"
QT_QPA_PLATFORM=offscreen PYTHONPATH="$root" "$python" \
    "$root/tests/r7d/test_virtual_execution.py" "$report" raiz.boot | tee "$report/bootstrap.log"
grep -qx 'OVCL_VIRTUAL_ROOT_BOOT=PASS' "$report/bootstrap.log"

"$report/ovcl-t425-vm" --root-bootstrap "$report/rede.t425vm" 2000 \
    "$report/fluxo.boot" "$report/node1.bin" | tee "$report/fluxo.log"
grep -q '^node=0 .*Areg=0x000000a7 Breg=0x00000012 .*cpu_error=0$' "$report/fluxo.log"
grep -qx 'OVCL_BOOT_STREAM=PASS bytes=2' "$report/fluxo.log"
if "$report/ovcl-t425-vm" --root-bootstrap "$report/rede.t425vm" 2000 \
    "$report/nao-lido.boot" "$report/recepcao.bin" >"$report/fluxo-nao-lido.log" 2>&1; then
    printf 'O executor aceitou um fluxo com bytes não lidos.\n' >&2
    exit 1
fi
grep -q 'root left unread boot input' "$report/fluxo-nao-lido.log"
printf 'OVCL_VM_EXTERNAL_RAM_STREAM=PASS\n'

QT_QPA_PLATFORM=offscreen PYTHONPATH="$root" "$python" \
    "$root/tests/r7d/test_virtual_execution.py" "$report" --debug | tee "$report/depuracao.log"
grep -qx 'OVCL_VM_DEBUG=PASS' "$report/depuracao.log"
grep -qx 'OVCL_VM_BREAKPOINT=PASS' "$report/depuracao.log"
grep -qx 'OVCL_VM_MEMORY_READ=PASS' "$report/depuracao.log"
