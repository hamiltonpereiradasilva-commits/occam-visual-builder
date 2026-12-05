"""Read the T425 firmware's F271 status over its USB serial device."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import select
import struct
import termios
import time
import tty


def query(port, timeout=3):
    with open(port, "r+b", buffering=0, opener=lambda path, flags: os.open(
        path, flags | os.O_NOCTTY | os.O_NONBLOCK,
    )) as stream:
        fd = stream.fileno()
        previous = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            settings = termios.tcgetattr(fd)
            settings[4] = settings[5] = termios.B115200
            termios.tcsetattr(fd, termios.TCSANOW, settings)
            fcntl.ioctl(fd, termios.TIOCMBIS, struct.pack("i", termios.TIOCM_DTR | termios.TIOCM_RTS))
            termios.tcflush(fd, termios.TCIFLUSH)
            stream.write(b"F271?\n")
            deadline = time.monotonic() + timeout
            pending = bytearray()
            while (remaining := deadline - time.monotonic()) > 0:
                readable, _, _ = select.select([fd], [], [], remaining)
                if not readable:
                    break
                chunk = stream.read(4096)
                if not chunk:
                    break
                pending.extend(chunk)
                while b"\n" in pending:
                    line, _, tail = pending.partition(b"\n")
                    pending = bytearray(tail)
                    try:
                        status = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(status, dict) and "boot_state" in status:
                        return status
            raise TimeoutError("O T425 não respondeu à consulta F271? por USB CDC.")
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, previous)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", nargs="?", help="Dispositivo CDC do T425, por exemplo /dev/cu.usbmodem…")
    args = parser.parse_args()
    port = args.port
    if port is None:
        ports = sorted(Path("/dev").glob("cu.usbmodem*"))
        if len(ports) != 1:
            found = ", ".join(map(str, ports)) or "nenhuma"
            parser.error(f"Indique a porta do T425. Portas USB CDC encontradas: {found}.")
        port = ports[0]
    try:
        status = query(port)
    except OSError as error:
        parser.exit(1, f"T425_CDC=FAIL — {error}\n")
    print(f"T425_CDC=PASS {port}")
    print(json.dumps(status, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
