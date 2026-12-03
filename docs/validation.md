# Validation

What the core is checked against, how to rerun each check, what it proved on
which revision, and every place the core's behaviour was decided between
sources that disagree. Paths are relative to the repository root.

## Oracles and tiers

An oracle's tier is where its expected values came from. A lower tier
detects disagreements; the highest tier that speaks to a question decides it.

| Tier | Oracle | What it checks | Where |
| --- | --- | --- | --- |
| self-checking program | Klaus Dormann's 6502 functional test | every documented instruction, addressing mode and flag, run as a 30.6-million-instruction program that traps on the first wrong result | `tests/test_dormann.py` |
| self-checking program | the decimal test (Bruce Clark's, in Dormann's suite; amb5l's ca65 port) | every ADC and SBC result and N V Z C in decimal mode, all 131,072 operand and carry combinations each, invalid BCD included, by NMOS rules | `tests/test_dormann.py` |
| emulator-derived | SingleStepTests 65x02, "6502" set | `MOS6502`: 10,000 cases per opcode, all 256: registers, RAM, and every bus cycle's address, value and direction | `tests/test_single_step_tests.py` |
| emulator-derived | SingleStepTests 65x02, "nes6502" set | `RP2A03`: the same, for the NES CPU, whose decimal mode is disconnected | `tests/test_single_step_tests.py` |
| die-derived | perfect6502 (the visual6502 netlist, MIT, `09fc542`), run as a closed box by `scripts/perfect6502_so.c` and `scripts/perfect6502_sync.c` | the cycle an SO edge counts in against every V reader and writer; SYNC through reset, interrupt entry, BRK and JAM | `tests/test_so_sync.py` (its tables below) |
| documentation | the 6510 data sheet (6510DS), the 7501 data sheet and TED System Hardware Manual (through plus4-python's reading), the VICE-testprogs `CPU/cpuport` readme | the I/O port of `MOS6510`, `MOS7501`, `MOS8501` | `tests/test_variants.py`, docs/variants.md |
| die-derived | the Breaks wiki, `BreakingNESWiki_DeepL/APU/core.md` | that the RP2A03's 6502 differs from the NMOS part only in its cut decimal-adjust signals `/DAA` and `/DSA` | `RP2A03`'s docstring |
| documentation | MOS programming manual (PM), hardware manual (HM), *No More Secrets* v0.99 (NMS), NESdev wiki | each handler's rule and each addressing mode's cycles; interrupt timing | `tests/test_readability.py`, `tests/test_interrupts.py` |

No oracle here was captured from a chip; the Breaks wiki was read from one
(a die photograph traced to a netlist), and says only which signals are cut. Dormann's programs compute their own
expected values from the documented behaviour; SingleStepTests was generated
by its author's emulator; the manuals are what MOS and later researchers wrote
down. The bus order in particular has no hardware-captured oracle: it is
checked against SingleStepTests and read against HM Appendix A and NMS
"Unintended memory accesses", and the claim is worded accordingly.

## Results

Recorded 2026-09-21 on this machine (shared; timings are indicative), at the
commit that introduced them and rerun on every commit since:

| Gate | Command | Result | Time |
| --- | --- | --- | --- |
| SingleStepTests, full | `pytest -m slow tests/test_single_step_tests.py` | 2,560,000 / 2,560,000 cases, bus included | 33 s with both exercisers (PyPy); 2 min 54 s (CPython 3.14) |
| SingleStepTests "nes6502", full (`RP2A03`) | same | 2,560,000 / 2,560,000 cases, bus included | both sets and both exercisers 7 min 26 s (PyPy, load average 54, 2026-10-10) |
| SingleStepTests, sample | `pytest -m "not slow"` | 100 cases x 256 opcodes, each set | part of ~10 s |
| Dormann functional | `pytest -m slow tests/test_dormann.py` | success trap `$3469` after 30,646,177 instructions | 4.6 s for both (PyPy) |
| Dormann decimal | same | `ERROR` = 0 at the `$044B` trap | (above) |
| Readability | `pytest tests/test_readability.py` | every handler cites its own PM Appendix B page or NMS section | < 1 s |

Each oracle was also checked to fail: breaking the carry of one CMP case
traps the functional test at `$1CDB`; one wrong BCD sum leaves the decimal
test's `ERROR` at 1; dropping the dummy read of zero page,X fails
SingleStepTests on the bus comparison alone (the cycle count still matched,
which is why the bus is compared). For `RP2A03` (2026-10-10), wiring its
decimal adjust back up fails `nes6502` on 4,732 of `69`'s 10,000 cases, 2,790
of ARR's and thousands of each other affected opcode's; cutting it on
`MOS6502` fails `6502` the same way.

### SingleStepTests

`SingleStepTests/65x02 @ 2f6980a2d95757486c7bee24355c360e40e2a224`, MIT
licensed, fetched with `python scripts/fetch_test_vectors.py` into
`tests/6502_test_vectors/6502/` and `tests/6502_test_vectors/nes6502/`
(gitignored; ~420 MB each). `nes6502` runs on `RP2A03`, `6502` on `MOS6502`. The generated GitHub
archive has no published SHA-256, so none is claimed; the immutable commit
URL is the provenance.

`tests/single_step.py` runs one case: it loads the register image and RAM,
calls `step()` once through a bus that logs every access, and compares A X Y
S PC, P, every RAM byte the case names, the returned cycle count, and the
logged accesses against the case's `cycles` array, entry for entry. P is
compared on every bit but B: the corpus records whatever B its generator
chose, and B is not a flip-flop (see [Divergences](#divergences)). The quick
loop runs the first 100 cases of each opcode, decoding only those; `-m slow`
runs all 10,000.

### Dormann's exercisers

Fetched with `python scripts/fetch_dormann_tests.py` into `tests/dormann/`
(gitignored). The decimal test is assembled from source with cc65's `ca65` and
`ld65`; without them it is skipped with instructions.

| Artifact | Source revision | Path | SHA-256 |
| --- | --- | --- | --- |
| functional image (Klaus2m5) | `7954e2dbb49c469ea286070bf46cdd71aeb29e4b` | `tests/dormann/bin_files/6502_functional_test.bin` | `fa12bfc761e6f9057e4cc01a665a7b800ff01ae91f598af1e39a1201d01953fd` |
| decimal test (amb5l ca65 port) | `966b1a35049f9d8be44ad092ec6d43d5ba1831b3` | `tests/dormann/6502_decimal_test.bin` | `b179ca4c5a305de2d0cde9ccaa04861be965e2a85b9d3d1230dcc47a396ca43f` (cc65 V2.19) |

Both load at `$0000` and start at `$0400`, and each ends in a `JMP *`
self-loop. The functional test passes at `$3469`; any other self-loop is a
failure, and its address locates the failing check in the test's listing. The
decimal test always ends at `$044B`; its `ERROR` byte at `$000B` is 0 on
success. The test pre-fills `ERROR` with `$A5`, so a run that never reached
the code that writes it cannot pass.

### Reference documents

`python scripts/fetch_reference_docs.py` fetches the three documents the
handlers cite into `reference/` (gitignored) and checks these pins:

| Key | Document | SHA-256 |
| --- | --- | --- |
| PM | MOS MCS6500 Microcomputer Family Programming Manual, 6500-50A, Jan 1976 | `5ee2a698e274321bea9189d1f15038f69c13fcc4960026ca593c9229ba6a0973` |
| HM | MOS MCS6500 Microcomputer Family Hardware Manual, 6500-10A, Jan 1976 | `81ea570c9d68deff64d67365bdf24534df93a8c62121e53036aeac6a557cea23` |
| NMS | groepaz, *No More Secrets: NMOS 6510 Unintended Opcodes*, v0.99, 24 Dec 2024 | `d5f42bd5b301c68f774529ca21e95923e00fc1a13e3781afa561ff8d8e341fad` |

Page numbers are the documents' printed ones. The tables in
`tests/test_readability.py` -- which Appendix B page each documented
instruction is on, which NMS page each undocumented one starts on -- were
read from these files' text (`pdftotext -layout`) on 2026-09-21.

## SO and SYNC against perfect6502

perfect6502 (Michael Steil, Brian Silverman, Barry Silverman; MIT,
`mist64/perfect6502` at `09fc542`) simulates the transistor netlist
visual6502 traced from a die photograph. It was built and run as a closed
box (2026-12-02) from famicom-python's pinned checkout with this repository's
two harnesses; nothing of it is copied here. Build:
`gcc -O2 -I$P -o p6502_so scripts/perfect6502_so.c $P/netlist_sim.c $P/perfect6502.c`
with `P` a perfect6502 checkout (likewise `perfect6502_sync.c`).

**SO.** SO is held high and pulled low at one half-cycle; cycle 0 is the
opcode fetch of the instruction X under test (SYNC high), preceded by LDA #0,
CLV and NOPs. Both half-cycles of a cycle gave the same result in every row,
so the table is per cycle n: the V flag once X and the NOPs after it have
run. In the core, "an edge in cycle n" is a `set_overflow()` call inside the
bus callback of X's n-th access.

| X | n = 0 | 1 | 2 | 3 | 4 | 5 | 6 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NOP, INC zp | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| CLV | 0 | 0 | **0** | 1 | 1 | 1 | 1 |
| ADC #0, SBC #0, USBC #0, ARR #0 (binary and D set) | 0 | 0 | **0** | 1 | 1 | 1 | 1 |
| BIT abs (operand bit 6 clear) | 0 | 0 | 0 | 0 | 1 | 1 | 1 |
| PLP (pulls 0) | 0 | 0 | 0 | 0 | 1 | 1 | 1 |
| RTI (pulls P = 0 in cycle 3) | 0 | 0 | 0 | 0 | 1 | 1 | 1 |
| RRA zp, ISC zp | 0 | 0 | 0 | 0 | 0 | **0** | 1 |

The bold cells are the cycle after X's last, the next opcode fetch: there
CLV and the ADC family (which finish their flags in the next instruction's
first cycle) still overwrite V, while BIT, PLP and RTI, which write V in their
own last cycle or earlier, do not. Elsewhere the Python's order gives the
same answers: an edge in a cycle before the handler writes V is overwritten,
one after it stays. The core marks the late writers (`_v_late`), and an edge
in the following fetch is dropped. Other readers:

- BVS +$1E is taken for an edge in cycle 0 and not for one in cycle 1 or
  later; BVC the reverse. The branch decides on V as its opcode fetch ends.
- PHP pushes V for an edge in cycle 0 or 1, not 2 (the push itself); BRK for
  an edge in cycles 0-3, not 4 (its P push); an IRQ entry for an edge in its
  cycles 1-3, not 4 (its P push). The core took P for the push before the PC
  pushes until this branch; it now takes it as the push starts.
- An IRQ taken right after ADC #0: an edge in the entry's first cycle (SYNC
  high) is lost, as in the fetch after ADC.

**SYNC** (`perfect6502_sync.c`, one line per cycle). High in exactly the
opcode-fetch cycle of every instruction; high in the first cycle of the NMI
entry (the fetch whose opcode is dropped; the IR is forced to $00 in the next
cycle) and low in the other six; high in the first of the reset sequence's
seven cycles after perfect6502's power-on reset (the netlist shows one more
cycle at the old PC before them, which the core does not model); low in every
cycle after JAM's opcode fetch and operand read. A reset taken during
execution was not simulated: SYNC in its first cycle is carried over from the
power-on case (HYPOTHESIS).

**Faults.** `scripts/seeded_faults.py` applies eight one-line faults to a
copy of the tree, each run against `tests/test_so_sync.py` and
`tests/test_variants.py`: the port's direction mask, its pin mask, its reset,
the late-V check, ADC's late mark, the late flag cleared before the fetch,
SYNC held through the instruction, SYNC on the interrupt entry's second read
instead of its first. All eight are caught (2026-12-02, `5e403d7` plus this
docs commit).

## Divergences

Every place the sources disagree, and what the core does.

1. **A taken branch's first extra cycle reads PC, not the target.** HM p. A-13
   lists that cycle's address as "PC + 2 + offset (w/o carry)". NMS p. 87 and
   SingleStepTests both read PC + 2, the next opcode, and only the page-crossing
   cycle at the uncorrected target. The core follows NMS and the corpus; HM's
   table appears to show the address formed during the cycle rather than the
   one on the bus.
2. **The second cycle of an IRQ or NMI entry reads PC again.** NMS p. 83 lists
   PC + 1; the NESdev wiki ("CPU interrupts", from the visual6502 simulation)
   says the increment is suppressed and PC is read twice. No executable oracle
   here covers interrupt entry. The core follows NESdev; either way the value
   is discarded, and only a device mapped at PC + 1 could tell.
3. **The reset sequence's first two cycles read PC.** PM p. 127 calls their
   address "don't care"; the core reads PC twice, as NESdev describes reset
   ("the same sequence" as IRQ and NMI, item 2).
   The three stack reads (S, S-1, S-2, nothing written, S left 3 lower) are
   PM's own.
4. **The read-modify-write extra cycle is a write.** HM pp. A-8 and A-9 put the
   operand's address on the bus in that cycle without saying which way the
   data goes; NMS p. 88 says it writes the unmodified byte back, and
   SingleStepTests agrees. The core writes.
5. **B is kept clear in P.** B is not a flip-flop: it exists only in the byte
   BRK and PHP push (set) and IRQ and NMI push (clear) (NMS p. 95). NMS says it
   reads as 1 "during normal program execution"; SingleStepTests leaves B 0
   after PLP and RTI and otherwise carries whatever its generator chose. No
   instruction can observe it, so the core keeps P's bit 4 clear and bit 5 set,
   and compares P with the corpus on the other seven bits.
6. **ANE and LXA use $EE for the magic constant by default.** NMS pp. 60-61:
   the constant varies between chips and with temperature ($EE, $00 and $FF
   are among the values reported). $EE is SingleStepTests' value. It is a
   setting of each CPU, `ane_constant` and `lxa_constant`, so a board can
   model its console: blargg's `instr_test-v5` (CRCs taken on an NES) needs
   LXA's at $FF, and famicom-python sets that. Programs that depend on it do
   not run reliably on real hardware either.
7. **SHA, SHX, SHY and TAS store "AND (H+1)" and, across a page, write to the
   corrupted address.** NMS pp. 48-49 also describes the AND dropping out of
   the stored value when RDY (a DMA) stretches the cycle before the write. The
   core has no RDY input; a host says so by setting `dma_stalled` during that
   read (`tests/test_dma_stall.py`). Its hardware judge is AccuracyCoin's
   unofficial-opcode error codes 7-C, which famicom-python runs.

## Limits

- Interrupt polling follows the chip's: the requests at the end of an
  instruction's second-to-last cycle decide (docs/start-here.md). The rule is
  checked by `tests/test_interrupt_polling.py` against the NESdev
  description, cycle by cycle over fifteen instruction shapes and both kinds
  of taken branch; no oracle here
  can see it, and its board-level judges are blargg's `cpu_interrupts_v2` and
  AccuracyCoin, run by famicom-python. Branches keep their own poll points
  (docs/start-here.md).
- There is no RDY or bus-halt input (a host stretches a read inside its
  callback, and reports it through `dma_stalled` for the unstable stores and
  `note_stall()` for interrupt polling; perfect6502 is the judge of the
  latter, run by famicom-python's `scripts/perfect6502_nmi_branch.c` family).
  SO (`set_overflow()`) and SYNC (`sync`) are below. The 65C02 and 65816 are
  their own cores (w65c02-python, 65816-python); the 6510, 7501 and 8501 are
  rows here (docs/variants.md). The RP2A03 is here only as its 6502
  (`RP2A03`): its APU, DMA and joypad ports are the host's.
- `CPUState` does not record whether the last instruction's late V write is
  still to come (ADC, SBC, USBC, ARR, RRA, ISC, CLV): after a restore an SO
  edge before the next fetch sets V even if one of those ran last. Adding a
  field would change every row's trace format, so it is left as a limit.
- The SO and SYNC rules were simulated on the NMOS 6502's netlist only. The
  6510 and 7501 have neither pin; the 6502A and 6512A are assumed to be the
  same die in this respect (HYPOTHESIS).
- The per-cycle timing within an instruction is the order of bus accesses and
  their count; nothing is claimed about sub-cycle timing.

## Speed

`benchmarks/core_benchmark.py`: four workloads, best of three, on this shared
machine. The 0.1.0 numbers were measured against the old core in the same
process, alternately, the method of `benchmarks/compare_revisions.py`.

| Workload | 0.1.0 CPython 3.14 | 0.2.0 CPython 3.14 | 0.1.0 PyPy 3.11 | 0.2.0 PyPy 3.11 |
| --- | --- | --- | --- | --- |
| base (loads, ALU, indexed store, branch) | 0.137 M/s | 2.24 M/s (x16.4) | 0.465 M/s | 44.9 M/s (x96) |
| rmw (INC/ROR abs,X, ASL/DEC zp) | 0.168 M/s | 1.69 M/s (x10.0) | 0.473 M/s | 39.6 M/s (x84) |
| stack (JSR/RTS, PHA/PLA) | 0.167 M/s | 2.17 M/s (x13.0) | 0.780 M/s | 34.6 M/s (x44) |
| decimal (ADC/SBC with D set) | 0.154 M/s | 2.29 M/s (x14.9) | 0.550 M/s | 33.3 M/s (x61) |

The new core also does more per instruction than the old one did: every dummy
read and dummy write is a real call on the host's bus.

`RP2A03`'s decimal-mode attribute costs the NMOS core one class-attribute
load per ADC, SBC, USBC, RRA, ISC and ARR. Against `25877b3` in one process
(2026-10-10, best of 20): CPython 3.14 x0.973 to x0.997 across the four
workloads; on PyPy 3.11 the ratio moved between x0.87 and x1.14, including on
workloads that never reach the changed code, which at load average ~50 is
the noise floor, so no change is claimed there.

SO and SYNC cost every instruction three attribute stores (SYNC up and down
around the opcode fetch, and clearing the late-V mark) and the late writers
one more. Against `cf77325` in one process (2026-12-02, best of 20, `taskset`
to one core, load from other agents): CPython 3.14 x0.944 to x0.981 across
the four workloads; PyPy 3.11 x0.884 to x1.020, inside the noise floor
recorded above. The specification takes the cost; the Rust tiers carry their
own.
