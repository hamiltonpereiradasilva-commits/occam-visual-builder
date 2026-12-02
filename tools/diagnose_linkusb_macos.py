"""Identify where a macOS LinkUSB run fails, using an existing Hello build."""

import argparse
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile


def usb_devices(nodes):
    for node in nodes:
        vendor, product = node.get("idVendor"), node.get("idProduct")
        if type(vendor) is int and type(product) is int:
            name = node.get("USB Product Name") or node.get("IORegistryEntryName", "")
            yield vendor, product, name
        yield from usb_devices(node.get("IORegistryEntryChildren", []))


def inventory(report):
    try:
        reading = subprocess.run(
            ["/usr/sbin/ioreg", "-a", "-p", "IOUSB", "-l"],
            capture_output=True, timeout=10, check=True,
        )
        devices = list(usb_devices(plistlib.loads(reading.stdout)))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Inventário USB indisponível: {error}")
        return
    expected = (0x2E8A, 0x000A)
    matches = sum((vid, pid) == expected for vid, pid, _ in devices)
    print(f"Dispositivos USB 2e8a:000a detectados pelo Mac: {matches}", flush=True)
    lines = [f"{vid:04x}:{pid:04x} {name}" for vid, pid, name in devices
             if vid == expected[0] or re.search(r"LinkUSB|Pico|RP2040|FTDI|serial", name, re.I)]
    (report / "usb.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        print(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="diretório do Build aprovado")
    args = parser.parse_args()
    build = args.build.resolve()
    work = build / "work"
    image = work / "hello-new.btl"
    if not image.is_file():
        parser.error(f"Imagem ausente: {image}")
    runtime = build.parents[3] / "ovcl/runtime/t425-sim-macos/build/macos/t425-sim"
    if not runtime.is_file():
        parser.error(f"Runtime da cópia de teste ausente: {runtime}")

    downloads = Path.home() / "Downloads"
    downloads.mkdir(exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix="occam-linkusb-", dir=downloads))
    print(f"Relatórios em {report}", flush=True)
    inventory(report)

    telemetry = report / "linkusb.json"
    env = os.environ.copy()
    env.pop("T425_SIM_SMOKE_ON_COMMAND", None)
    env.update(IBOARDSIZE="#400000", T425_ISERVER_SPID_PROFILE="compat-v14",
               T425_VM09_BACKEND="USB_VENDOR", T425_LINKUSB_TELEMETRY_FILE=str(telemetry),
               LIBUSB_DEBUG="4")
    stdout = report / "run.stdout"
    stderr = report / "run.stderr"
    with stdout.open("wb") as output, stderr.open("wb") as errors:
        try:
            run = subprocess.run(
                [str(runtime), "-sz", "-sl", "T425SIM0", "-sb", image.name],
                cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                timeout=30,
            )
            print(f"Código de saída do Run: {run.returncode}")
        except subprocess.TimeoutExpired:
            print("Run interrompido após 30 segundos.")

    print("\nSaída do Run")
    for line in stdout.read_text(errors="replace").splitlines()[-12:]:
        print(line)
    print("\nDiagnóstico USB")
    diagnostics = re.compile(
        r"2e8a|000a|claim|bulk|timed? ?out|busy|denied|exclusive|error|warn|iserver",
        re.I,
    )
    for line in [s for s in stderr.read_text(errors="replace").splitlines()
                 if diagnostics.search(s)][-30:]:
        print(line)
    print("\nTelemetria LinkUSB")
    print(telemetry.read_text().strip() if telemetry.is_file() else "Relatório ausente.")


if __name__ == "__main__":
    if sys.platform != "darwin":
        sys.exit("Execute este diagnóstico no Mac conectado ao LinkUSB.")
    main()
