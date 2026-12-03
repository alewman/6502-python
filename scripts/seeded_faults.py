# SPDX-License-Identifier: MIT
"""Seeded one-line faults in SO, SYNC and the I/O port: each must fail their tests.

    python scripts/seeded_faults.py WORK_DIR [PYTHON]

Each fault is applied to a fresh copy of this checkout under WORK_DIR (one
folder per fault, nothing deleted), and tests/test_so_sync.py and
tests/test_variants.py run there. Exit status: the number of faults missed.
"""

import shutil
import subprocess
import sys
from pathlib import Path

TREE = Path(__file__).resolve().parent.parent
TESTS = ["tests/test_so_sync.py", "tests/test_variants.py"]
ADC = "        self.a, self.p = add(self.a, self._read(address), p, p & self._decimal_mode)\n"
SYNC_FIRST = (
    "        self.sync = True\n        self._read(pc)\n        self.sync = False\n"
    "        self._v_late = False\n        self._read(pc)\n        if vector"
)
SYNC_SECOND = (
    "        self._read(pc)\n        self.sync = True\n        self._v_late = False\n"
    "        self._read(pc)\n        self.sync = False\n        if vector"
)

#: (name, file, text, replacement): each text occurs exactly once in its file.
FAULTS = [
    (
        "port DDR mask: output bits ignore DDR",
        "src/sixfiveohtwo/variants.py",
        "value = (self._port_output & direction) | ",
        "value = (self._port_output) | ",
    ),
    (
        "port pin mask: P6 given a pin on the 6510",
        "src/sixfiveohtwo/variants.py",
        "port_pins: ClassVar[int] = 0x3F",
        "port_pins: ClassVar[int] = 0x7F",
    ),
    (
        "port: reset leaves DDR",
        "src/sixfiveohtwo/variants.py",
        "        self._port_direction = 0\n",
        "        pass\n",
    ),
    (
        "SO edge: late V write ignored",
        "src/sixfiveohtwo/cpu.py",
        "        if not self._v_late:\n",
        "        if True:\n",
    ),
    (
        "SO edge: ADC not marked late",
        "src/sixfiveohtwo/_alu.py",
        ADC + "        self._v_late = True",
        ADC + "        pass",
    ),
    (
        "SO edge: late flag cleared before the fetch",
        "src/sixfiveohtwo/cpu.py",
        "        self.sync = True\n        opcode",
        "        self.sync = True\n        self._v_late = False\n        opcode",
    ),
    (
        "SYNC phase: high through the whole instruction",
        "src/sixfiveohtwo/cpu.py",
        "        opcode = self._read(pc)\n        self.sync = False",
        "        opcode = self._read(pc)\n        self.sync = True",
    ),
    (
        "SYNC phase: the interrupt entry's second read, not its first",
        "src/sixfiveohtwo/_control.py",
        SYNC_FIRST,
        SYNC_SECOND,
    ),
]


def main() -> int:
    work = Path(sys.argv[1])
    python = sys.argv[2] if len(sys.argv) > 2 else sys.executable
    missed = 0
    for number, (name, relative, old, new) in enumerate(FAULTS, 1):
        copy = work / f"fault-{number}"
        ignore = shutil.ignore_patterns(".git", "__pycache__")
        shutil.copytree(TREE, copy, symlinks=True, ignore=ignore)
        path = copy / relative
        text = path.read_text()
        assert text.count(old) == 1, (name, old)
        path.write_text(text.replace(old, new))
        command = [python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS]
        run = subprocess.run(command, cwd=copy, capture_output=True, text=True, check=False)
        caught = run.returncode != 0
        missed += not caught
        last = run.stdout.strip().splitlines()[-1]
        print(f"{'CAUGHT' if caught else 'MISSED'}  {name}  ({last})")
    print(f"{len(FAULTS) - missed}/{len(FAULTS)} caught")
    return missed


if __name__ == "__main__":
    sys.exit(main())
