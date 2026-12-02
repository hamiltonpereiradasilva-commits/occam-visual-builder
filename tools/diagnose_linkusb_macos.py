"""Identify where a macOS LinkUSB run fails, using an existing Hello build."""

import argparse
import ctypes
from ctypes.util import find_library
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
from xml.parsers.expat import ExpatError


LEGACY_ID = (0x2E8A, 0x000A)
BULK_ID = (0x1209, 0x4250)


def usb_devices(node):
    if isinstance(node, list):
        for child in node:
            yield from usb_devices(child)
        return
    if not isinstance(node, dict):
        return
    vendor, product = node.get("idVendor"), node.get("idProduct")
    if type(vendor) is int and type(product) is int:
        name = node.get("USB Product Name") or node.get("IORegistryEntryName", "")
        yield vendor, product, name if isinstance(name, str) else ""
    yield from usb_devices(node.get("IORegistryEntryChildren", []))


def inventory(report):
    try:
        reading = subprocess.run(
            ["/usr/sbin/ioreg", "-a", "-p", "IOUSB", "-l"],
            capture_output=True, timeout=10, check=True,
        )
        root = plistlib.loads(reading.stdout)
        if not isinstance(root, (list, dict)):
            raise ValueError("Estrutura inesperada no inventário do ioreg.")
        devices = list(usb_devices(root))
    except (OSError, ValueError, ExpatError, subprocess.SubprocessError) as error:
        print(f"Inventário USB indisponível: {error}")
        return []
    matches = sum((vid, pid) == LEGACY_ID for vid, pid, _ in devices)
    print(f"Dispositivos USB 2e8a:000a detectados pelo Mac: {matches}", flush=True)
    lines = [f"{vid:04x}:{pid:04x} {name}" for vid, pid, name in devices
             if (vid, pid) == BULK_ID or vid == LEGACY_ID[0]
             or re.search(r"LinkUSB|Pico|RP2040|FTDI|serial", name, re.I)]
    (report / "usb.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        print(line)
    return devices


def load_libusb():
    candidates = (find_library("usb-1.0"), "/usr/local/lib/libusb-1.0.dylib",
                  "/opt/homebrew/lib/libusb-1.0.dylib")
    for path in candidates:
        if path:
            try:
                return ctypes.CDLL(path)
            except OSError:
                continue
    raise OSError("Biblioteca libusb-1.0 não encontrada.")


def probe_bulk_status():
    usb = load_libusb()
    ptr = ctypes.c_void_p
    byte = ctypes.c_uint8
    word = ctypes.c_uint16
    usb.libusb_init.argtypes = [ctypes.POINTER(ptr)]
    usb.libusb_exit.argtypes = [ptr]
    usb.libusb_exit.restype = None
    usb.libusb_open_device_with_vid_pid.argtypes = [ptr, word, word]
    usb.libusb_open_device_with_vid_pid.restype = ptr
    usb.libusb_close.argtypes = [ptr]
    usb.libusb_close.restype = None
    usb.libusb_control_transfer.argtypes = [ptr, byte, byte, word, word,
                                            ctypes.POINTER(byte), word, ctypes.c_uint]
    usb.libusb_error_name.argtypes = [ctypes.c_int]
    usb.libusb_error_name.restype = ctypes.c_char_p

    def error_name(code):
        return usb.libusb_error_name(code).decode("ascii", errors="replace")

    context = ptr()
    status = usb.libusb_init(ctypes.byref(context))
    if status < 0:
        raise OSError(f"Inicialização do libusb: {error_name(status)}")
    try:
        device = usb.libusb_open_device_with_vid_pid(context, *BULK_ID)
        if not device:
            raise OSError("libusb não abriu o dispositivo 1209:4250.")
        try:
            # B2 is a device-to-host read of the masks configured on both links.
            masks = (byte * 2)()
            result = usb.libusb_control_transfer(device, 0xC0, 0xB2, 0, 0, masks, len(masks), 2000)
            if result < 0:
                raise OSError(f"Leitura B2: {error_name(result)}")
            if result != len(masks):
                raise OSError(f"Leitura B2 retornou {result} bytes. Esperados {len(masks)}.")
            return tuple(masks)
        finally:
            usb.libusb_close(device)
    finally:
        usb.libusb_exit(context)


def hello_image(directory):
    image = directory / "work/hello-new.btl"
    if image.is_file():
        return image

    launch = directory / "logs/RUN.launch.json"
    if launch.is_file():
        reading = json.loads(launch.read_text(encoding="utf-8"))
        if not isinstance(reading, dict) or reading.get("stage") != "RUN" or not isinstance(reading.get("cwd"), str):
            raise ValueError(f"Registro de Run inválido: {launch}")
        work = Path(reading["cwd"]).resolve()
        if work.name != "work" or work.parent.parent != directory.parent:
            raise ValueError(f"O Run aponta para fora da pasta de builds: {work}")
        image = work / "hello-new.btl"
        if image.is_file():
            return image
    raise FileNotFoundError(f"Imagem ausente: {image}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attempt", type=Path, help="diretório do Run ou do Build do Hello")
    args = parser.parse_args()
    directory = args.attempt.resolve()
    try:
        image = hello_image(directory)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    runtime = directory.parents[3] / "ovcl/runtime/t425-sim-macos/build/macos/t425-sim"
    if not runtime.is_file():
        parser.error(f"Runtime da cópia de teste ausente: {runtime}")

    downloads = Path.home() / "Downloads"
    downloads.mkdir(exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix="occam-linkusb-", dir=downloads))
    print(f"Relatórios em {report}", flush=True)
    print(f"Imagem do Build: {image}", flush=True)
    devices = inventory(report)
    if any((vid, pid) == BULK_ID for vid, pid, _ in devices):
        print("O LinkUSB Bulk usa um protocolo diferente do backend USB_VENDOR do Run.")
        try:
            link0, link1 = probe_bulk_status()
            status = f"LINKUSB_BULK_EP0=PASS Link0=0x{link0:02x} Link1=0x{link1:02x}"
        except OSError as error:
            status = f"LINKUSB_BULK_EP0=FAIL — {error}"
        print(status)
        (report / "bulk-status.log").write_text(status + "\n", encoding="utf-8")
        return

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
                cwd=image.parent, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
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
