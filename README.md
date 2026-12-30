<!-- SPDX-License-Identifier: MIT -->
# 6502-python

> **Lineage:** **6502-python** → 6502-rust → 6502-rust-fast · pinned by the family's 6502
> machines and cores (a2600-python, a5200-python, a7800-python, famicom-python,
> huc6280-python, 65816-python, w65c02-python, pokey-python and others) · fixes start in
> 6502-python and flow down by merges ·
> family charter

[![CI](https://github.com/alewman/6502-python/actions/workflows/ci.yml/badge.svg)](https://github.com/alewman/6502-python/actions/workflows/ci.yml)
[![Oracles](https://github.com/alewman/6502-python/actions/workflows/oracles.yml/badge.svg)](https://github.com/alewman/6502-python/actions/workflows/oracles.yml)

The MOS 6502 is the 8-bit processor of the Apple II and the Atari 2600 and, with its decimal
mode disconnected, of the NES. This repository is that processor written in plain Python as a
reference: each instruction is one ordinary method that cites the manual page its rule comes
from, and every access the chip makes to its bus is made, in the chip's order. It is the
specification the rest of this family's 6502 work is built from, so it is written to be read
and checked, not to be fast.

**Choose this repository** to learn how the 6502 works, to step through a program with a
debugger, or to build a machine in Python. For a Rust program, use
[6502-rust](https://github.com/alewman/6502-rust).

## What works, and what does not

**Works.** All 256 opcodes of the NMOS chip: the 151 MOS documented and the 105 it did not,
including decimal mode, reset, IRQ and NMI. So does `RP2A03`, the NES processor (the same
chip with decimal mode cut). A program sees every bus cycle, the "dummy" reads and writes the
chip makes when it has nothing useful to do included, which matters to a memory-mapped device.
Around the core sit a debugger, a disassembler, state capture and a trace format.

**Not here.** The CMOS 65C02 and the 65816 (they are other repositories), the 6510's I/O
port, the RDY and SO pins (a host that stretches a read says so through two hooks), and
anything finer than a whole cycle. It is version 0.2.0 in development, not on PyPI, and its
API may still change.

**Not known.** No check in this repository was captured from a real chip. The order of bus
accesses rests on an emulator-generated corpus and the manuals agreeing. The exact cycle an
interrupt is noticed rests on a written description and is judged on whole machines, not
here. Two undocumented opcodes (ANE, LXA) depend on a value that differs from chip to chip.

## A short example

Python 3.11 or newer (CPython or PyPy), no dependencies.

```console
git clone https://github.com/alewman/6502-python
cd 6502-python
python3 -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -e '.[dev]'
```

```python
from sixfiveohtwo import MOS6502

memory = bytearray(0x10000)
cpu = MOS6502(memory.__getitem__, memory.__setitem__)  # read_byte, write_byte
memory[0x0200:0x0203] = bytes((0xA9, 0x2A, 0xE8))  # LDA #$2A; INX
cpu.pc = 0x0200
assert cpu.step() == 2  # one instruction; returns the cycles it took
assert cpu.step() == 2
assert (cpu.a, cpu.x) == (0x2A, 1)
```

The host owns the memory and passes it in as two functions; `step()` runs one instruction and
calls them once for each cycle it returns. Registers are plain attributes. (The package is
imported as `sixfiveohtwo` because a Python name cannot start with a digit.)
`examples/minimal_host.py` boots through the reset vector, and this steps a real program in
the debugger once the test programs below are fetched:

```console
python -m sixfiveohtwo --load tests/dormann/bin_files/6502_functional_test.bin@0 \
    --pc 0x0400 --batch -c "step 3" -c "watch 0x0200 w" -c "continue"
```

## How it is tested, and what each test proves

A test is only as good as the place its expected answers came from, so each is named with it.

| Test | Its answers came from | Passing shows | It cannot show |
| --- | --- | --- | --- |
| Klaus Dormann's functional test: a 6502 program that checks itself, 30,646,177 instructions | its author, from the documented behaviour | every documented instruction, addressing mode and flag gives the documented result | cycle counts, bus order, undocumented opcodes, interrupts |
| Bruce Clark's decimal test (in Dormann's suite) | its author, by the NMOS rules | every decimal-mode ADC and SBC result and flag, all 131,072 inputs each | the same |
| SingleStepTests 65x02, sets "6502" and "nes6502": 10,000 cases for each of 256 opcodes, 2,560,000 a set | another emulator, which generated them | this core and that emulator agree on registers, memory, cycle count and the address, value and direction of every bus cycle | that either matches the chip; interrupts (each case is one instruction) |
| `tests/test_sst_extract.py`: 1,955 of those cases, committed, for the quick loop | the same | the same, for a few cases of each opcode | the same, and what the other cases hold |
| `tests/test_bus_cycles.py`, `test_arithmetic.py` | docs/start-here.md's table of cycles; the definitions of the flags, over every operand | the code does what the page says | that the page is the chip |
| This repository's interrupt and stall tests | the NESdev wiki's description, written out cycle by cycle | the code does what the description says | that the description is the chip; machines built on this core test that with hardware test programs |
| `tests/test_readability.py` | the manuals' own page layout | every handler cites the page its rule is on | that the rule was read correctly |

Results: all cases of every row pass. The whole suite is 2,208 tests, 0 skipped, on PyPy 3.11
and CPython 3.14 (commit `a55e10f`, 2026-12-28). The two Dormann programs and SingleStepTests
were each checked to fail on a deliberately broken core (docs/validation.md, "Results"), to
show they can fail; no such run is recorded for the other rows.
[docs/status.md](docs/status.md) has every command and count;
[docs/validation.md](docs/validation.md) has the detail, the seven places where the sources
disagree and which one the core follows, and the limits.

```console
python -m pytest -m "not slow"         # the quick loop, about 15 s; 6 s before the fetches
python scripts/fetch_test_vectors.py   # SingleStepTests: 2.2 GB; needs 3.1 GB free
python scripts/fetch_dormann_tests.py  # Dormann and Clark; the decimal test needs cc65
python -m pytest -m slow               # every case: minutes; PyPy is fastest
```

On Debian or Ubuntu, `apt install cc65` provides cc65.

Continuous integration runs the quick loop on CPython 3.12, 3.13, 3.14 and PyPy 3.11 and both
Dormann programs on every push, and the full corpus weekly.

## Where it sits in the family

This is one of a family of emulators that keeps three versions of each part. The Python one
(this) is the specification, where hardware behaviour is defined and corrected;
[6502-rust](https://github.com/alewman/6502-rust) transcribes it line by line and must match
it on every bus cycle; [6502-rust-fast](https://github.com/alewman/6502-rust-fast) makes that
faster without changing a cycle. A bug found in a Rust version is reported here, fixed here,
and carried down by merges. Machines such as a2600-python and
[famicom-python](https://github.com/alewman/famicom-python) depend on this core at a fixed
commit. All cores in the family have the same shape (the host passes its bus in, `step()`
returns cycles, the same debugger and trace format), first set by
[z80-python](https://github.com/alewman/z80-python).

## More to read

- [Start here](docs/start-here.md): registers, the bus cycles of every addressing mode,
  reset and interrupt timing, how to read a handler.
- [Validation](docs/validation.md), [status](docs/status.md),
  [provenance](docs/provenance.md) and [random faults](docs/random-faults.md): what is
  checked, the current counts, where each behaviour came from, what the tests miss.
- [Undocumented behaviour](docs/undocumented-behavior.md), [CPU state](docs/cpu-state.md),
  [disassembly](docs/disassembly.md), [debug sessions](docs/debug-session.md),
  [trace schema](docs/trace-schema.md), [API stability](docs/api-stability.md).
- [CHANGELOG.md](CHANGELOG.md) (the 0.2.0 API change and its migration) and
  [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence and credits

MIT; see [LICENSE](LICENSE). One thing from outside is committed: 1,955 cases of the
SingleStepTests corpus ([NOTICE.md](NOTICE.md)). The rest of it, the test programs and the
documents are fetched by script.

The behaviour comes from MOS's MCS6500 programming and hardware manuals, groepaz's *No More
Secrets* (the undocumented opcodes and decimal mode), the NESdev wiki (interrupt timing) and
the Breaks wiki (the RP2A03's cut decimal mode). The checks are Klaus Dormann's functional
test and Bruce Clark's decimal test in amb5l's ca65 port (GPL-3.0: fetched and run as
programs, never copied or redistributed) and Thomas Harte's SingleStepTests 65x02 (MIT). No
emulator's source code informed the core; [docs/provenance.md](docs/provenance.md) has the
full record.
