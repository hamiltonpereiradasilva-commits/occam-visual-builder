"""Build the OVCL VM runner from the local T425-SIM source baseline."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CORE_UNIT = "source/t425_core/src/t425_core.c"
UNBRACED_CORE_BLOCK = b"""    if ((interface_control & 0x20u) != 0u &&
        (interface_control & 0x04u) == 0u)
        if ((interface_control & 0x10u) != 0u &&
            data_reg_from_byte_shifter != 0u)
            core->cpu.A = core->datapath.byte_upshifter_output;
        else
            core->cpu.A = core->data_in_reg;
"""
BRACED_CORE_BLOCK = b"""    if ((interface_control & 0x20u) != 0u &&
        (interface_control & 0x04u) == 0u) {
        if ((interface_control & 0x10u) != 0u &&
            data_reg_from_byte_shifter != 0u) {
            core->cpu.A = core->datapath.byte_upshifter_output;
        } else {
            core->cpu.A = core->data_in_reg;
        }
    }
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="T425-SIM baseline directory")
    parser.add_argument("output", type=Path, help="destination for the runner binary")
    parser.add_argument("--test-topology", action="store_true", help="build the native topology and transport test")
    args = parser.parse_args()
    baseline = args.baseline.resolve()
    units = json.loads((baseline / "tools/t425_sim/units.json").read_text())
    vm_units = {
        "source/t425_vm/src/t425_vm_topology.c",
        "source/t425_vm/src/t425_vm_transport.c",
        "source/t425_vm/src/t425_vm_exec.c",
        "source/t425_vm/src/t425_vm_host_adapter.c",
        "source/t425_vm/src/t425_vm_memory_manager.c",
        "source/t425_vm/src/t425_vm_user_link.c",
        "source/t425_vm/platform/posix/pico_queue.c",
        "source/t425_phy/rp2040/core_adapter/t425_core_phy_ipc.c",
    }
    sources = [baseline / name for name in units
               if name.startswith("source/t425_core/") or name in vm_units]
    source = baseline / "source"
    includes = [source / name for name in (
        "t425_vm/include", "t425_vm/platform/posix/include",
        "t425_phy/rp2040/core_adapter",
        *(f"t425_core/{name}" for name in (
            "include", "channel", "process", "scheduler", "timer", "microcode", "phy",
        )),
    )]
    entry = "test_ovcl_topology.c" if args.test_topology else "run_ovcl_vm.c"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ovcl-t425-build-") as staging:
        core = baseline / CORE_UNIT
        core_source = core.read_bytes()
        quote_include = []
        if core_source.count(UNBRACED_CORE_BLOCK) == 1:
            # Keep the baseline intact and preserve the original else binding.
            staged_core = Path(staging) / core.name
            staged_core.write_bytes(core_source.replace(UNBRACED_CORE_BLOCK, BRACED_CORE_BLOCK, 1))
            sources[sources.index(core)] = staged_core
            quote_include = ["-iquote", str(core.parent)]
        subprocess.run([
            os.environ.get("CC", "cc"), "-std=c11", "-O2", "-pthread",
            "-include", "stdlib.h", "-D_DEFAULT_SOURCE", "-D_POSIX_C_SOURCE=200809L",
            *quote_include,
            *(f"-I{path}" for path in includes),
            *(str(path) for path in sources),
            str(HERE / "ovcl_topology.c"), str(HERE / "ovcl_vm_tx.c"),
            str(HERE / "ovcl_hostio.c"), str(HERE / entry),
            "-o", str(args.output),
        ], check=True)


if __name__ == "__main__":
    main()
