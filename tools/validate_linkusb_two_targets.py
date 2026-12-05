"""Boot the same Hello on two T425-SIM targets through one LinkUSB Bulk."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
import subprocess
import termios
from threading import Barrier, Lock

from toolchain.linkusb_bulk import BulkLink, report_b4, serve_console
from tools.rearm_t425_macos import rearm_two_targets


class BenchLink(BulkLink):
    def __init__(self, port, control_lock, **options):
        super().__init__(port, None, **options)
        self.control_lock = control_lock

    def b4_status(self, port=None):
        # Share EP0 between the two workers without overlapping control requests.
        with self.control_lock:
            return super().b4_status(port)


def run_hello(link, image, start):
    streams = {1: BytesIO(), 2: BytesIO()}
    start.wait()
    error = None
    try:
        link.write_boot(image, require_ack=True, block_size=1)
        code = serve_console(link, streams=streams, confirm_exit=True)
        if code != 0 or b"Hello world..." not in streams[1].getvalue():
            raise ValueError(f"HOSTIO encerrou com código {code} ou sem a saída do Hello.")
    except (OSError, ValueError) as failure:
        error = str(failure)
    return tuple(stream.getvalue() for stream in streams.values()), error


def require_initial_state(statuses, *, allow_rearm=False):
    for port, status in enumerate(statuses):
        if not status["started"] or not status["tx_ready"] or any(
            status[key] for key in ("tx_waiting_ack", "data_pending", "tx_queue", "rx_queue")
        ):
            raise ValueError(f"Link{port} com transporte indisponível ou tráfego pendente.")
    used = any(status["usb_out"] or status["usb_in"] for status in statuses)
    if used and allow_rearm:
        for port, status in enumerate(statuses):
            sent = (status["usb_out"], status["tx_enqueued"], status["phy_tx"], status["ack_rx"])
            received = (status["usb_in"], status["rx_enqueued"], status["phy_rx"], status["ack_tx"])
            if len(set(sent)) != 1 or len(set(received)) != 1:
                raise ValueError(f"Link{port} sem confirmação de drenagem. Reinicialize as três placas.")
        return True
    if used:
        print("LINKUSB_DUAL_REARM=REQUIRED", flush=True)
        raise ValueError(
            "LinkUSB ocioso com histórico de tráfego. O boot precisa dos dois T425 em WAIT_CONTROL "
            "e de um LinkUSB no estado inicial. Desligue e religue as três placas juntas."
        )


def validate(image, *, rearm=False):
    control_lock = Lock()
    with BenchLink(0, control_lock) as link0:
        link1 = BenchLink(1, control_lock, claim_interface=False)
        link1.usb, link1.device = link0.usb, link0.device
        link1.check(link1.usb.libusb_claim_interface(link1.device, 1), "Abertura da segunda interface USB")
        try:
            links = (link0, link1)
            initial = [link.b4_status() for link in links]
            for link, status in zip(links, initial):
                report_b4(link, status)
            if require_initial_state(initial, allow_rearm=rearm):
                print("LINKUSB_DUAL_REARM=START", flush=True)
                rearm_two_targets()
                after = [link.b4_status() for link in links]
                if after != initial:
                    raise ValueError("Estado do LinkUSB mudou durante o rearme. Reinicialize as três placas.")
                print("LINKUSB_DUAL_REARM=PASS", flush=True)
            print("LINKUSB_DUAL_RESET=SKIPPED Link0 Link1", flush=True)
            start = Barrier(2)
            with ThreadPoolExecutor(max_workers=2) as executor:
                runs = [executor.submit(run_hello, link, image, start) for link in (link0, link1)]
                results = [run.result() for run in runs]
            for link, (streams, error) in zip((link0, link1), results):
                for name, output in zip(("stdout", "stderr"), streams):
                    if output:
                        print(f"Link{link.port} HOSTIO {name}: {output.decode(errors='replace').rstrip()}")
                if error is None:
                    print(f"LINKUSB_DUAL_LINK{link.port}=PASS boot_ack={len(image)} hostio_exit=0")
                else:
                    print(f"LINKUSB_DUAL_LINK{link.port}=FAIL — {error}", file=sys.stderr)
                    report_b4(link)
            return all(error is None for _, error in results)
        finally:
            link1.usb.libusb_release_interface(link1.device, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--rearm", action="store_true", help="rearmar os dois T425 F289 via USB no macOS")
    args = parser.parse_args()
    try:
        image = args.image.read_bytes()
        if not image or not 2 <= image[0] < len(image):
            raise ValueError("Imagem de boot INMOS ausente ou truncada.")
        print(f"LINKUSB_DUAL_IMAGE bytes={len(image)} sha256={sha256(image).hexdigest()}", flush=True)
        successful = validate(image, rearm=args.rearm and sys.platform == "darwin")
    except (OSError, ValueError, subprocess.SubprocessError, termios.error) as error:
        print(f"LINKUSB_DUAL=FAIL — {error}", file=sys.stderr)
        return 1
    print(f"LINKUSB_DUAL={'PASS' if successful else 'FAIL'}", flush=True)
    return 0 if successful else 1


if __name__ == "__main__":
    sys.exit(main())
