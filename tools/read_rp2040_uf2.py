"""Copy the installed Pico SDK program from one RP2040 in BOOTSEL to a UF2."""

import argparse
import ctypes as c
from hashlib import sha256
from pathlib import Path
import struct
import sys

from toolchain.linkusb_bulk import BulkLink


FLASH = 0x10000000
FLASH_LIMIT = FLASH + 0x200000
PAGE = 256


class PicoBoot(BulkLink):
    usb_id = (0x2E8A, 0x0003)

    def __init__(self):
        super().__init__(0, None, claim_interface=False)
        self.token = 0

    def read_descriptor(self, size):
        data = (c.c_uint8 * size)()
        received = self.check(
            self.usb.libusb_control_transfer(self.device, 0x80, 6, 0x0200, 0, data, size, 2000),
            "Descritor USB do BOOTSEL",
        )
        if received != size:
            raise ValueError("Descritor USB incompleto.")
        return bytes(data)

    def interface(self):
        header = self.read_descriptor(9)
        size, = struct.unpack_from("<H", header, 2)
        return vendor_interface(self.read_descriptor(size))

    def transfer(self, endpoint, buffer, expected):
        count = c.c_int()
        self.check(self.usb.libusb_bulk_transfer(
            self.device, endpoint, buffer, len(buffer), c.byref(count), 3000,
        ), f"Leitura BOOTSEL, endpoint 0x{endpoint:02x}")
        if expected is not None and count.value != expected:
            raise OSError(f"Transferência BOOTSEL incompleta: {count.value}/{expected} bytes.")

    def prepare_flash_read(self):
        # Like picotool, exit execute-in-place before reading external flash.
        # This changes the boot ROM's flash access mode without writing flash.
        self.token += 1
        command = struct.pack("<IIBBHI16x", 0x431FD10B, self.token, 0x06, 0, 0, 0)
        self.transfer(self.out_endpoint, (c.c_uint8 * len(command)).from_buffer_copy(command), len(command))
        self.transfer(self.in_endpoint, (c.c_uint8 * 1)(), None)

    def read(self, address, length):
        if not (FLASH <= address < address + length <= FLASH_LIMIT):
            raise ValueError("Endereço fora da flash RP2040 de 2 MiB.")
        self.token += 1
        command = struct.pack("<IIBBHIII8x", 0x431FD10B, self.token, 0x84, 8, 0, length, address, length)
        self.transfer(self.out_endpoint, (c.c_uint8 * len(command)).from_buffer_copy(command), len(command))
        buffer = (c.c_uint8 * length)()
        self.transfer(self.in_endpoint, buffer, length)
        # Match picotool: send a one-byte OUT buffer for the read handshake.
        # libusb can report that byte as transferred even though it is not data.
        self.transfer(self.out_endpoint, (c.c_uint8 * 1)(), None)
        return bytes(buffer)


def vendor_interface(config):
    offset = 0
    interface = None
    endpoints = []
    while offset + 2 <= len(config):
        size, kind = config[offset:offset + 2]
        item = config[offset:offset + size]
        if size < 2 or len(item) != size:
            raise ValueError("Descritor USB inválido.")
        if kind == 4 and size >= 9:
            interface = item[2] if item[3] == 0 and item[5] == 0xFF else None
            endpoints = []
        elif kind == 5 and size >= 7 and interface is not None and item[3] & 3 == 2:
            endpoints.append(item[2])
            if len(endpoints) == 2:
                out_endpoint, in_endpoint = sorted(endpoints)
                if out_endpoint < 0x80 <= in_endpoint:
                    return interface, out_endpoint, in_endpoint
        offset += size
    raise ValueError("Interface PICOBOOT não encontrada.")


def program_end(read):
    words = struct.unpack("<64I", read(FLASH + 256, 256))
    for start, first, end, _, finish in zip(words, words[1:], words[2:], words[3:], words[4:]):
        if (start, finish) != (0x7188EBF2, 0xE71AA390):
            continue
        if not (FLASH <= first < end <= FLASH_LIMIT and (end - first) % 4 == 0 and end - first <= 4096):
            raise ValueError("Tabela Pico SDK inválida.")
        for address, in struct.iter_unpack("<I", read(first, end - first)):
            if FLASH <= address <= FLASH_LIMIT - 12:
                kind, tag, field, value = struct.unpack("<HHII", read(address, 12))
                if (kind, tag, field) == (5, 0x5052, 0x68F465DE) and FLASH + 256 < value <= FLASH_LIMIT:
                    return value
    raise ValueError("O Pico SDK não informou o tamanho do programa. Nenhum UF2 foi salvo.")


def encode_uf2(program):
    pages = (len(program) + PAGE - 1) // PAGE
    for index in range(pages):
        payload = program[index * PAGE:(index + 1) * PAGE].ljust(PAGE, b"\xff")
        header = struct.pack("<8I", 0x0A324655, 0x9E5D5157, 0x2000, FLASH + index * PAGE,
                             PAGE, index, pages, 0xE48BFF56)
        yield header + payload + bytes(220) + struct.pack("<I", 0x0AB16F30)


def uf2_pages(path):
    data = path.read_bytes()
    if not data or len(data) % 512:
        raise ValueError("UF2 inválido.")
    pages = {}
    for offset in range(0, len(data), 512):
        a, b, flags, address, size, _, _, family = struct.unpack_from("<8I", data, offset)
        end, = struct.unpack_from("<I", data, offset + 508)
        if (a, b, end) != (0x0A324655, 0x9E5D5157, 0x0AB16F30):
            raise ValueError("Bloco UF2 inválido.")
        if flags & 1:
            continue
        if (not 0 < size <= 476 or not FLASH <= address < address + size <= FLASH_LIMIT
                or (flags & 0x2000 and family != 0xE48BFF56) or address in pages):
            raise ValueError("UF2 fora do mapa de flash RP2040.")
        pages[address] = data[offset + 32:offset + 32 + size]
    if FLASH not in pages:
        raise ValueError("UF2 sem programa no início da flash.")
    return pages


def match_program(read, roots):
    candidates = []
    for root in roots:
        for path in root.rglob("*.uf2") if root.is_dir() else (root,):
            name = path.name.lower()
            if "t425" not in name or "linkusb" in name:
                continue
            try:
                candidates.append((path, uf2_pages(path)))
            except (OSError, ValueError):
                continue
    if not candidates:
        raise ValueError("Nenhum UF2 candidato de T425-SIM encontrado.")

    header = read(FLASH, 512)
    filtered = [
        (path, pages) for path, pages in candidates
        if all(header[address - FLASH:address - FLASH + len(page)] == page
               for address, page in pages.items() if address + len(page) <= FLASH + len(header))
    ]
    if not filtered:
        raise ValueError(f"Nenhum dos {len(candidates)} UF2 corresponde ao início da flash.")

    length = max(address + len(page) for _, pages in filtered for address, page in pages.items()) - FLASH
    installed = read(FLASH, length)
    matches = [path for path, pages in filtered if all(
        installed[address - FLASH:address - FLASH + len(page)] == page
        for address, page in pages.items()
    )]
    if not matches:
        raise ValueError(f"Nenhum dos {len(candidates)} UF2 corresponde à flash instalada.")
    if read(FLASH, length) != installed:
        raise OSError("As duas leituras do programa divergiram.")
    return matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--match", type=Path, nargs="+", metavar="CAMINHO",
                        help="comparar UF2 locais com a flash, sem gerar um backup")
    args = parser.parse_args()
    if bool(args.output) == bool(args.match):
        parser.error("Indique um UF2 de saída ou --match seguido dos caminhos de busca.")
    try:
        if args.output and args.output.suffix.lower() != ".uf2":
            raise ValueError("Indique um arquivo de saída .uf2.")
        with PicoBoot() as link:
            interface, link.out_endpoint, link.in_endpoint = link.interface()
            if link.usb_configuration() == 0:
                link.check(link.usb.libusb_set_configuration(link.device, 1), "Configuração BOOTSEL")
            link.check(link.usb.libusb_claim_interface(link.device, interface), "Interface BOOTSEL")
            try:
                link.prepare_flash_read()
                header = link.read(FLASH, 512)
                stack, entry = struct.unpack_from("<2I", header, 256)
                if not (0x20000000 < stack <= 0x20042000 and FLASH < entry < FLASH_LIMIT and entry & 1):
                    raise ValueError(f"Cabeçalho RP2040 inválido: MSP=0x{stack:08x}, entrada=0x{entry:08x}.")
                print(f"RP2040_FLASH_HEADER=PASS MSP=0x{stack:08x} entrada=0x{entry:08x}")
                if args.match:
                    matches = match_program(link.read, args.match)
                    for path in matches:
                        print(f"RP2040_UF2_MATCH=PASS {sha256(path.read_bytes()).hexdigest()}  {path}")
                    return
                length = program_end(link.read) - FLASH
                program = link.read(FLASH, length)
                if link.read(FLASH, length) != program:
                    raise OSError("As duas leituras do programa divergiram.")
            finally:
                link.usb.libusb_release_interface(link.device, interface)
        uf2 = b"".join(encode_uf2(program))
        with args.output.open("xb") as stream:
            stream.write(uf2)
        print(f"RP2040_BACKUP=PASS programa={length} bytes")
        print(f"{sha256(uf2).hexdigest()}  {args.output}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"RP2040_BACKUP=FAIL — {error}\n")


if __name__ == "__main__":
    main()
