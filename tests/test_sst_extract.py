# SPDX-License-Identifier: MIT
"""A small part of the SingleStepTests corpus, in the repository, for the quick tests.

``sst_extract.txt`` holds a few cases of every opcode and more of those whose flags take most
care; scripts/derive_vector_extract.py says which, and how to read a line. The expected values
are the corpus's own (emulator-derived: docs/validation.md). The whole corpus is
test_single_step_tests.py's.
"""

import importlib.util
from pathlib import Path

import pytest

from tests.single_step import SETS, run_case

ROOT = Path(__file__).resolve().parents[1]


def _script():
    path = ROOT / "scripts" / "derive_vector_extract.py"
    spec = importlib.util.spec_from_file_location("derive_vector_extract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = _script()


def _memory(text: str) -> dict[int, int]:
    return {int(entry[:4], 16): int(entry[4:], 16) for entry in text.split()}


def _case(line: str) -> dict:
    """A line as the case the corpus holds."""
    name, registers, loaded, changed, stored, bus = (part.strip() for part in line.split("|"))
    before = dict(zip(SCRIPT.REGISTERS, (int(v, 16) for v in registers.split()), strict=True))
    after = {field: int(value, 16) for field, value in (c.split("=") for c in changed.split())}
    memory = _memory(loaded)
    ways = {"r": "read", "w": "write"}
    return {
        "name": name,
        "initial": before | {"ram": list(memory.items())},
        "final": before | after | {"ram": list((memory | _memory(stored)).items())},
        "cycles": [[int(b[1:5], 16), int(b[5:], 16), ways[b[0]]] for b in bus.split()],
    }


CASES = [
    _case(line)
    for line in SCRIPT.EXTRACT.read_text(encoding="utf-8").splitlines()
    if not line.startswith("#")
]


def test_every_opcode_of_the_corpus_is_there() -> None:
    names = {case["name"].split("#")[0] for case in CASES}
    assert len([name for name in names if name.startswith("6502 ")]) == 256
    assert {int(name[-2:], 16) for name in names if name.startswith("nes")} == SCRIPT.DECIMAL


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"].replace(" ", "-"))
def test_the_core_does_as_the_corpus_says(case: dict) -> None:
    assert not run_case(case, SETS[case["name"].split()[0]])


@pytest.mark.slow
def test_the_extract_is_a_fresh_derivation_from_the_corpus() -> None:
    if not SCRIPT.CORPUS.is_dir():
        pytest.skip("run scripts/fetch_test_vectors.py to enable vector tests")
    assert SCRIPT.EXTRACT.read_text(encoding="utf-8") == SCRIPT.derive()
