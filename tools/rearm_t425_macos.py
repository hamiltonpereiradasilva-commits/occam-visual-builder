"""Return the two F289 targets to WAIT_CONTROL over USB, without BOOTSEL."""

import ctypes as c
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import plistlib
import subprocess
import termios
import time

from toolchain.linkusb_bulk import load_libusb
from tools.inspect_t425_cdc_macos import query


def find_targets():
    result = subprocess.run(
        ["/usr/sbin/ioreg", "-a", "-l", "-w", "0", "-r", "-c", "IOUSBHostDevice"],
        check=True, capture_output=True, timeout=5,
    )
    registry = plistlib.loads(result.stdout)

    def descendants(node):
        yield node
        for child in node.get("IORegistryEntryChildren", ()):
            yield from descendants(child)

    targets = {}
    for root in registry:
        for device in descendants(root):
            if (device.get("idVendor"), device.get("idProduct")) != (0x2E8A, 0x000A):
                continue
            serial = device.get("USB Serial Number") or device.get("kUSBSerialNumberString")
            if not isinstance(serial, str) or not serial:
                continue
            for item in descendants(device):
                port = item.get("IOCalloutDevice")
                if isinstance(port, str) and port.startswith("/dev/cu.usbmodem"):
                    targets[serial] = port
    return targets


def wait_control(status):
    return (status.get("startup_stage") == "RUNNING" and status.get("guest_ready") is True
            and status.get("failure_reason") is None and status.get("boot_state") == 2
            and status.get("reset_diagnostic", {}).get("reset_active") == 0)


def read_targets(targets, timeout):
    with ThreadPoolExecutor(max_workers=2) as pool:
        readings = {serial: pool.submit(query, port, timeout) for serial, port in targets.items()}
        return {serial: reading.result() for serial, reading in readings.items()}


class DeviceDescriptor(c.Structure):
    _fields_ = [("header", c.c_uint8 * 8), ("vendor", c.c_uint16),
                ("product", c.c_uint16), ("revision", c.c_uint16),
                ("manufacturer", c.c_uint8), ("product_name", c.c_uint8),
                ("serial", c.c_uint8), ("configurations", c.c_uint8)]


def flash_reboot(serials):
    usb = load_libusb()
    ptr, byte, word, integer = c.c_void_p, c.c_uint8, c.c_uint16, c.c_int
    for name, args, result in (
        ("init", [c.POINTER(ptr)], integer), ("exit", [ptr], None),
        ("get_device_list", [ptr, c.POINTER(c.POINTER(ptr))], c.c_ssize_t),
        ("free_device_list", [c.POINTER(ptr), integer], None),
        ("get_device_descriptor", [ptr, c.POINTER(DeviceDescriptor)], integer),
        ("open", [ptr, c.POINTER(ptr)], integer), ("close", [ptr], None),
        ("get_string_descriptor_ascii", [ptr, byte, c.POINTER(byte), integer], integer),
        ("claim_interface", [ptr, integer], integer), ("release_interface", [ptr, integer], integer),
        ("control_transfer", [ptr, byte, byte, word, word, c.POINTER(byte), word, c.c_uint], integer),
    ):
        method = getattr(usb, f"libusb_{name}")
        method.argtypes, method.restype = args, result

    ctx = ptr()
    if usb.libusb_init(c.byref(ctx)) < 0:
        raise OSError("Não foi possível inicializar USB para o rearme dos T425.")
    with ExitStack() as session:
        session.callback(usb.libusb_exit, ctx)
        devices = c.POINTER(ptr)()
        count = usb.libusb_get_device_list(ctx, c.byref(devices))
        if count < 0:
            raise OSError(f"Falha ao enumerar USB ({count}).")
        session.callback(usb.libusb_free_device_list, devices, 1)
        targets = {}
        for index in range(count):
            descriptor = DeviceDescriptor()
            device = devices[index]
            if usb.libusb_get_device_descriptor(device, c.byref(descriptor)) < 0:
                continue
            if (descriptor.vendor, descriptor.product) != (0x2E8A, 0x000A) or not descriptor.serial:
                continue
            handle = ptr()
            if usb.libusb_open(device, c.byref(handle)) < 0:
                continue
            session.callback(usb.libusb_close, handle)
            buffer = (byte * 255)()
            size = usb.libusb_get_string_descriptor_ascii(handle, descriptor.serial, buffer, len(buffer))
            serial = bytes(buffer[:size]).decode("ascii", errors="replace") if size > 0 else ""
            if serial not in serials:
                continue
            # Match the F289's Pico SDK reset interface (2, alternate 0, FF/00/01).
            size = usb.libusb_control_transfer(handle, 0x80, 6, 0x0200, 0, buffer, len(buffer), 1000)
            if size < 9 or b"\x09\x04\x02\x00\x00\xff\x00\x01" not in bytes(buffer[:size]):
                raise OSError(f"Interface de reinício F289 ausente no T425 {serial}.")
            if serial in targets or usb.libusb_claim_interface(handle, 2) < 0:
                raise OSError(f"Não foi possível reservar de forma exclusiva o reinício do T425 {serial}.")
            session.callback(usb.libusb_release_interface, handle, 2)
            targets[serial] = handle
        if targets.keys() != serials:
            raise OSError("Nem todos os T425 selecionados pelo diagnóstico CDC estão acessíveis pelo USB.")
        results = {}
        for serial, handle in targets.items():
            # The SDK arms a watchdog without completing the USB status stage.
            # Darwin can report IO, NO_DEVICE or TIMEOUT as the Pico disappears.
            code = usb.libusb_control_transfer(handle, 0x21, 0x02, 0, 2, None, 0, 1000)
            results[serial] = code
            print(f"T425_REARM_USB serial={serial} retorno={code}", flush=True)
        return results


def rearm_two_targets():
    targets = find_targets()
    if len(targets) != 2:
        raise OSError("O rearme requer exatamente dois T425 F289 com CDC acessível no Mac.")
    readings = read_targets(targets, 2)
    if any(status.get("protocol") != 1 or status.get("version") != 2
           or not isinstance(status.get("reset_diagnostic"), dict)
           for status in readings.values()):
        raise ValueError("Os dois dispositivos precisam responder com o diagnóstico F271 versão 2.")
    reboot = {serial for serial, status in readings.items() if not wait_control(status)}
    if not reboot:
        return
    results = flash_reboot(reboot)
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        ports = find_targets()
        if targets.keys() <= ports.keys():
            try:
                readings = read_targets({serial: ports[serial] for serial in targets}, 1)
                if all(wait_control(status) for status in readings.values()):
                    return
            except (OSError, termios.error):
                pass
        time.sleep(0.3)
    details = ", ".join(
        f"{serial} USB={results.get(serial, 'sem pedido')} boot_state={readings[serial].get('boot_state')}"
        for serial in targets
    )
    raise TimeoutError(f"Os dois T425 não confirmaram WAIT_CONTROL após o rearme USB. Última leitura: {details}.")
