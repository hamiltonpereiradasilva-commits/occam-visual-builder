"""Boot an INMOS image over the 1209:4250 LinkUSB Bulk adapter."""

import argparse
import ctypes as c
from ctypes.util import find_library
import hashlib
import json
import os
from pathlib import Path
import signal
import struct
import sys
import time

from project.model import atomic_json


USB_BULK = "USB_BULK"
VID, PID = 0x1209, 0x4250
ENDPOINTS = ((0x02, 0x86), (0x04, 0x88))
USB_PACKET_SIZE = 64
USB_TIMEOUT_MS = 5000
LIBUSB_ERROR_PIPE = -9
MAX_HOSTIO_BODY = 1038


class B4Unavailable(OSError):
    pass


def load_libusb():
    for path in (find_library("usb-1.0"), "/usr/local/lib/libusb-1.0.dylib",
                 "/opt/homebrew/lib/libusb-1.0.dylib"):
        if path:
            try:
                return c.CDLL(path)
            except OSError:
                continue
    raise OSError("Biblioteca libusb-1.0 não encontrada.")


class BulkLink:
    usb_id = (VID, PID)

    def __init__(self, port, report, *, claim_interface=True):
        self.usb = load_libusb()
        pointer, byte, word = c.c_void_p, c.c_uint8, c.c_uint16
        signatures = {
            "init": ([c.POINTER(pointer)], c.c_int),
            "exit": ([pointer], None),
            "open_device_with_vid_pid": ([pointer, word, word], pointer),
            "close": ([pointer], None),
            "get_configuration": ([pointer, c.POINTER(c.c_int)], c.c_int),
            "set_configuration": ([pointer, c.c_int], c.c_int),
            "claim_interface": ([pointer, c.c_int], c.c_int),
            "release_interface": ([pointer, c.c_int], c.c_int),
            "reset_device": ([pointer], c.c_int),
            "control_transfer": ([pointer, byte, byte, word, word, c.POINTER(byte), word, c.c_uint], c.c_int),
            "bulk_transfer": ([pointer, byte, c.POINTER(byte), c.c_int, c.POINTER(c.c_int), c.c_uint], c.c_int),
            "error_name": ([c.c_int], c.c_char_p),
        }
        for name, (args, result) in signatures.items():
            method = getattr(self.usb, f"libusb_{name}")
            method.argtypes, method.restype = args, result

        self.port = port
        self.claim_interface = claim_interface
        self.out_endpoint, self.in_endpoint = ENDPOINTS[port]
        self.report = report
        self.context = pointer()
        self.device = None
        self.sent = self.received = 0
        self.pending = bytearray()
        self.baseline = {}
        self.port_counters = {}

    def event(self, name, **details):
        if self.report:
            append_linkusb_event(self.report, name, self.port, **details)

    def sample_ports(self, *, baseline=False):
        for port in range(len(ENDPOINTS)) if baseline else self.baseline:
            try:
                status = self.b4_status(port)
            except (OSError, ValueError):
                self.port_counters.pop(port, None)
                continue
            if baseline:
                self.baseline[port] = status
            else:
                before = self.baseline[port]
                self.port_counters[port] = {
                    key: (status[field] - before[field]) & 0xffffffff
                    for key, field in (("tx", "usb_out"), ("rx", "usb_in"), ("ack", "ack_rx"))
                }

    def check(self, code, operation):
        if code < 0:
            detail = self.usb.libusb_error_name(code).decode("ascii", errors="replace")
            raise OSError(f"{operation} no Link{self.port}: {detail}")
        return code

    def publish(self, status):
        if self.report:
            atomic_json(self.report, {
                "status": status, "bytes_sent": self.sent, "bytes_received": self.received,
                "port": self.port,
                "ports": self.port_counters,
            })

    def usb_configuration(self):
        value = (c.c_uint8 * 1)()
        size = self.usb.libusb_control_transfer(self.device, 0x80, 8, 0, 0, value, 1, 1000)
        self.check(size, "Leitura GET_CONFIGURATION")
        if size != 1:
            raise OSError(f"GET_CONFIGURATION incompleto no Link{self.port}: {size}/1 byte.")
        return value[0]

    def claim_bulk_interface(self):
        configuration_error = None
        try:
            config = self.usb_configuration()
        except OSError as error:
            cached = c.c_int(-1)
            code = self.usb.libusb_get_configuration(self.device, c.byref(cached))
            if code != 0 or cached.value not in (0, 1):
                raise OSError(f"{error}; configuração em cache indisponível "
                              f"(retorno={code}, valor={cached.value}).") from error
            config = cached.value
            configuration_error = error
            print(f"LINKUSB_BULK_USB_CONFIGURATION=CACHED_{config} Link{self.port}", flush=True)

        try:
            if config == 0:
                self.check(self.usb.libusb_set_configuration(self.device, 1), "Seleção da configuração USB 1")
                print(f"LINKUSB_BULK_USB_CONFIGURATION=1 Link{self.port}", flush=True)
            self.check(self.usb.libusb_claim_interface(self.device, self.port), "Abertura da interface USB")
        except OSError as error:
            if configuration_error is not None:
                raise OSError(f"{configuration_error}; {error}") from error
            raise

    def __enter__(self):
        self.check(self.usb.libusb_init(c.byref(self.context)), "Inicialização USB")
        try:
            self.device = self.usb.libusb_open_device_with_vid_pid(self.context, *self.usb_id)
            if not self.device:
                vendor, product = self.usb_id
                raise OSError(f"Não foi possível abrir o dispositivo USB {vendor:04x}:{product:04x}.")
            if self.claim_interface:
                self.claim_bulk_interface()
        except BaseException:
            if self.device:
                self.usb.libusb_close(self.device)
            self.usb.libusb_exit(self.context)
            raise
        return self

    def __exit__(self, _kind, error, _traceback):
        try:
            if self.report:
                if error is not None:
                    self.event("OnError", message=str(error))
                if not isinstance(error, (InterruptedError, KeyboardInterrupt)):
                    self.sample_ports()
        finally:
            if self.claim_interface:
                self.usb.libusb_release_interface(self.device, self.port)
            self.usb.libusb_close(self.device)
            self.usb.libusb_exit(self.context)
        self.publish("UNBOUND")
        self.event("OnDisconnect")

    def reset(self):
        def mask(value):
            status = self.usb.libusb_control_transfer(
                self.device, 0x40, 0xB3, value, self.port, None, 0, 2000,
            )
            self.check(status, "RESET")
        try:
            mask(1)
            time.sleep(0.05)
            asserted = self.pin_status()
        finally:
            mask(0)
        time.sleep(0.05)
        released = self.pin_status()
        print(f"LINKUSB_BULK_RESET Link{self.port} asserted=0x{asserted:02x} released=0x{released:02x}",
              flush=True)
        if not asserted & 0x01 or released & 0x01:
            raise OSError(f"O LinkUSB não confirmou o pulso de RESET no Link{self.port}.")

    def pin_status(self):
        masks = (c.c_uint8 * 2)()
        result = self.usb.libusb_control_transfer(self.device, 0xC0, 0xB2, 0, 0, masks, len(masks), 2000)
        self.check(result, "Leitura B2")
        if result != len(masks):
            raise OSError(f"Leitura B2 incompleta: {result}/{len(masks)} bytes.")
        return masks[self.port]

    def reset_usb(self):
        code = self.usb.libusb_reset_device(self.device)
        if code == -5:  # LIBUSB_ERROR_NOT_FOUND requires reopening the handle.
            print("LINKUSB_BULK_USB_RESET=REENUMERATE", flush=True)
        else:
            self.check(code, "Reinicialização USB")
            print("LINKUSB_BULK_USB_RESET=PASS", flush=True)

    def b4_status(self, port=None):
        port = self.port if port is None else port
        data = (c.c_uint8 * 56)()
        result = self.usb.libusb_control_transfer(self.device, 0xC0, 0xB4, 0, port, data, len(data), 1000)
        if result == LIBUSB_ERROR_PIPE:
            raise B4Unavailable(f"Leitura B4 no Link{port}: LIBUSB_ERROR_PIPE")
        self.check(result, "Leitura B4")
        if result != len(data) or bytes(data[:6]) != b"F271\x01" + bytes([port]):
            raise ValueError("Resposta B4 incompatível com o formato F271.")
        flags = data[6]
        usb_out, tx_enqueued, phy_tx, ack_rx, phy_rx, ack_tx, rx_enqueued, usb_in = struct.unpack_from(
            "<8I", data, 8,
        )
        tx_queue, rx_queue, malformed_words, tx_ready = struct.unpack_from("<2H2I", data, 40)
        return {
            "started": int(bool(flags & 1)),
            "tx_waiting_ack": int(bool(flags & 2)),
            "data_pending": int(bool(flags & 4)),
            "usb_out": usb_out,
            "usb_in": usb_in,
            "tx_enqueued": tx_enqueued,
            "rx_enqueued": rx_enqueued,
            "phy_tx": phy_tx,
            "phy_rx": phy_rx,
            "ack_rx": ack_rx,
            "ack_tx": ack_tx,
            "tx_queue": tx_queue,
            "rx_queue": rx_queue,
            "malformed_words": malformed_words,
            "tx_ready": tx_ready,
        }

    def write(self, data):
        for offset in range(0, len(data), USB_PACKET_SIZE):
            chunk = data[offset:offset + USB_PACKET_SIZE]
            buffer = (c.c_uint8 * len(chunk)).from_buffer_copy(chunk)
            transferred = c.c_int()
            code = self.usb.libusb_bulk_transfer(
                self.device, self.out_endpoint, buffer, len(chunk), c.byref(transferred), USB_TIMEOUT_MS,
            )
            self.sent += transferred.value
            self.check(code, "Bulk OUT")
            if transferred.value != len(chunk):
                raise OSError(f"Bulk OUT parcial no Link{self.port}: {transferred.value}/{len(chunk)}.")

    def wait_for_boot_ack(self, previous_ack, count, offset):
        return self.wait_for_ack(previous_ack, count, "Boot", offset)

    def wait_for_ack(self, previous_ack, count, phase, offset=0):
        deadline = time.monotonic() + USB_TIMEOUT_MS / 1000
        confirmed = 0
        stall = None
        while time.monotonic() < deadline:
            try:
                status = self.b4_status()
            except B4Unavailable as error:
                # Retry EP0 only. The byte may already have reached the physical link.
                if stall is None:
                    marker = "BOOT_B4_RETRY" if phase == "Boot" else "HOSTIO_B4_RETRY"
                    print(f"LINKUSB_BULK_{marker} Link{self.port} byte={offset + 1}",
                          file=sys.stderr, flush=True)
                stall = error
                time.sleep(0.05)
                continue
            except OSError as error:
                if stall is not None:
                    raise OSError(f"Leitura B4 falhou após STALL no Link{self.port}, "
                                  f"byte {offset + 1}: {error}") from error
                raise
            confirmed = (status["ack_rx"] - previous_ack) & 0xffffffff
            if confirmed > count:
                raise OSError(f"{phase}: ACK adicional no byte {offset + 1}.")
            if confirmed == count and not (status["tx_queue"] or status["tx_waiting_ack"]):
                return status["ack_rx"]
            time.sleep(0.005)
        detail = f"o bloco recebeu {confirmed}/{count} ACK"
        if stall is not None:
            detail += "; houve STALL durante a consulta B4"
        raise TimeoutError(f"{phase} no Link{self.port} parou no byte {offset + confirmed + 1}; {detail}.")

    def write_boot(self, image, *, require_ack=False, block_size=USB_PACKET_SIZE):
        try:
            status = self.b4_status()
        except B4Unavailable as error:
            if require_ack:
                raise
            print(f"LINKUSB_BULK_BOOT_ACK=UNAVAILABLE — {error}", file=sys.stderr, flush=True)
            self.write(image)
            return
        if status["tx_queue"] or status["tx_waiting_ack"]:
            raise OSError(f"Link{self.port} ocupado antes do boot: fila TX={status['tx_queue']}, "
                          f"aguardando ACK={status['tx_waiting_ack']}.")

        ack = status["ack_rx"]
        self.write(image[:1])
        ack = self.wait_for_boot_ack(ack, 1, 0)
        print("LINKUSB_BULK_FIRST_BYTE_ACK=PASS", flush=True)
        for offset in range(1, len(image), block_size):
            chunk = image[offset:offset + block_size]
            self.write(chunk)
            ack = self.wait_for_boot_ack(ack, len(chunk), offset)
        print(f"LINKUSB_BULK_BOOT_ACK=PASS bytes={len(image)}", flush=True)

    def read(self, size):
        buffer = (c.c_uint8 * 64)()
        deadline = time.monotonic() + USB_TIMEOUT_MS / 1000
        while len(self.pending) < size:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                raise TimeoutError(f"Sem resposta HOSTIO no Link{self.port}.")
            transferred = c.c_int()
            code = self.usb.libusb_bulk_transfer(
                self.device, self.in_endpoint, buffer, len(buffer), c.byref(transferred), remaining,
            )
            self.pending.extend(buffer[:transferred.value])
            self.received += transferred.value
            if transferred.value:
                self.event("OnReceive", count=transferred.value)
            if code == -7 and len(self.pending) >= size:  # LIBUSB_ERROR_TIMEOUT with enough data
                break
            self.check(code, "Bulk IN")
        data = bytes(self.pending[:size])
        del self.pending[:size]
        return data


def append_linkusb_event(report, name, port, **details):
    with report.with_name("linkusb.events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"name": name, "port": port, **details}) + "\n")


def serve_console(link, *, streams=None, confirm_exit=False):
    if streams is None:
        streams = {1: sys.stdout.buffer, 2: sys.stderr.buffer}
    while True:
        length, = struct.unpack("<H", link.read(2))
        if not 2 <= length <= MAX_HOSTIO_BODY or length % 2:
            raise ValueError(f"Tamanho inválido de pacote HOSTIO: {length}.")
        body = link.read(length)
        tag = body[0]
        status, count, exit_code = 1, 0, None  # SP.UNIMPLEMENTED
        if tag in (13, 15) and length >= 7:  # SP.WRITE / SP.PUTS
            handle, size = struct.unpack_from("<IH", body, 1)
            if size > length - 7:
                status = 141
            elif handle not in streams:
                status = 135
            else:
                stream = streams[handle]
                count = stream.write(body[7:7 + size])
                if tag == 15:
                    stream.write(b"\n")
                stream.flush()
                status = 0 if count == size else 129
        elif tag in (16, 35) and length >= 5:  # SP.FLUSH / SP.EXIT
            argument, = struct.unpack_from("<I", body, 1)
            if tag == 35:
                status, exit_code = 0, 0 if argument in (0, 999999999) else 1
            elif argument in streams:
                streams[argument].flush()
                status = 0
            else:
                status = 135
        elif tag == 40:  # SP.COMMAND
            status = 0
        elif tag in (13, 15, 16, 35):
            status = 141

        reply = struct.pack("<H B H x", 4, status, count) if tag in (13, 40) else struct.pack("<H B x", 2, status)
        if exit_code is not None and confirm_exit:
            ack = link.b4_status()["ack_rx"]
            link.write(reply)
            link.wait_for_ack(ack, len(reply), "Resposta SP.EXIT")
            print(f"LINKUSB_BULK_HOSTIO_EXIT_ACK=PASS Link{link.port}", flush=True)
        else:
            link.write(reply)
        link.publish("CONNECTED")
        if exit_code is not None:
            return exit_code


def interrupt(_signum, _frame):
    raise InterruptedError("Run LinkUSB Bulk interrompido.")


def report_b4(link, status=None):
    try:
        if status is None:
            status = link.b4_status()
    except (OSError, ValueError) as error:
        print(f"LINKUSB_BULK_B4=UNAVAILABLE — {error}", file=sys.stderr, flush=True)
        return
    values = " ".join(f"{key}={value}" for key, value in status.items())
    print(f"LINKUSB_BULK_B4=PASS Link{link.port} {values}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, nargs="?")
    parser.add_argument("--inspect", action="store_true", help="ler B2/B4 sem enviar dados de boot")
    parser.add_argument("--claim-interface", action="store_true",
                        help="reservar a interface Bulk durante a inspeção")
    parser.add_argument("--reset-usb", action="store_true", help="reinicializar o adaptador no barramento USB antes da inspeção")
    parser.add_argument("--no-reset", action="store_true",
                        help="enviar o boot sem acionar RESET e exigir ACK físico por B4")
    parser.add_argument("--boot-block-size", type=int, choices=range(1, USB_PACKET_SIZE + 1),
                        metavar="1..64", default=USB_PACKET_SIZE,
                        help="máximo de bytes por bloco de boot após o primeiro byte")
    parser.add_argument("--port", type=int, choices=range(len(ENDPOINTS)), default=0)
    report_path = os.environ.get("T425_LINKUSB_TELEMETRY_FILE")
    report = Path(report_path) if report_path else None
    args = parser.parse_args()
    if args.inspect == (args.image is not None):
        parser.error("Use --inspect ou informe uma imagem de boot.")
    if args.no_reset and args.inspect:
        parser.error("--no-reset requer uma imagem de boot.")
    if args.claim_interface and not args.inspect:
        parser.error("--claim-interface requer --inspect.")
    if args.reset_usb and not args.inspect:
        parser.error("--reset-usb requer --inspect.")
    signal.signal(signal.SIGTERM, interrupt)
    link = None
    try:
        if args.inspect:
            if args.reset_usb:
                with BulkLink(args.port, None, claim_interface=False) as link:
                    link.reset_usb()
                time.sleep(1)
            with BulkLink(args.port, None, claim_interface=args.claim_interface) as link:
                try:
                    config = link.usb_configuration()
                    print(f"LINKUSB_BULK_GET_CONFIGURATION={config}", flush=True)
                except OSError as error:
                    print(f"LINKUSB_BULK_GET_CONFIGURATION=UNAVAILABLE — {error}", file=sys.stderr, flush=True)
                try:
                    pins = f"0x{link.pin_status():02x}"
                except OSError as error:
                    pins = f"indisponível ({error})"
                print(f"LINKUSB_BULK_PINS Link{args.port}={pins}", flush=True)
                report_b4(link)
            return 0
        image = args.image.read_bytes()
        if not image or image[0] < 2 or len(image) <= image[0]:
            raise ValueError("Imagem de boot INMOS ausente ou truncada.")
        with BulkLink(args.port, report) as link:
            link.event("OnConnect")
            link.publish("CONNECTED")
            print(f"LINKUSB_BULK_CONNECTED Link{args.port}", flush=True)
            print(f"LINKUSB_BULK_IMAGE bytes={len(image)} sha256={hashlib.sha256(image).hexdigest()}", flush=True)
            phase = "RESET"
            try:
                if args.no_reset:
                    print(f"LINKUSB_BULK_RESET=SKIPPED Link{args.port}", flush=True)
                else:
                    link.reset()
                if report:
                    link.sample_ports(baseline=True)
                phase = "BOOT"
                link.write_boot(image, require_ack=args.no_reset, block_size=args.boot_block_size)
                link.sample_ports()
                link.publish("CONNECTED")
                print(f"LINKUSB_BULK_BOOT bytes={len(image)}", flush=True)
                phase = "HOSTIO"
                code = serve_console(link)
                if code:
                    link.event("OnError", message=f"HOSTIO encerrou com código {code}.")
            except InterruptedError:
                raise
            except (OSError, ValueError):
                try:
                    pins = f"0x{link.pin_status():02x}"
                except OSError as probe_error:
                    pins = f"indisponível ({probe_error})"
                print(f"LINKUSB_BULK_DIAGNOSTIC phase={phase} tx={link.sent} rx={link.received} pins={pins}",
                      file=sys.stderr, flush=True)
                report_b4(link)
                raise
    except (OSError, ValueError, KeyboardInterrupt) as error:
        if report and link is None and not args.inspect:
            append_linkusb_event(report, "OnError", args.port, message=str(error))
        print(f"LINKUSB_BULK=FAIL — {error}", file=sys.stderr)
        return 1
    print(f"LINKUSB_BULK={'PASS' if code == 0 else 'FAIL'} (exit with {code})", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
