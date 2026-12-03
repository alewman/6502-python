<!-- SPDX-License-Identifier: MIT -->
# Variants and pins

The NMOS 6502 came in many packages and with on-chip extras. This core keeps
one instruction set and bus (`MOS6502`) and adds a row per part a board in the
family needs. A row is a subclass that changes only what its package or its
extras change; every bus cycle of an instruction stays `MOS6502`'s, which the
gate proves (the full SingleStepTests corpus at the counts of `cf77325`,
docs/status.md).

Requested by the boards' Phase 0s (2026-11): c64-python (decision 9 and
`docs/cpu-6510.md`), plus4-python (decision 2, `docs/cpu-7501.md`),
vic20-python (decision 7), bbcmicro-python (decision 8,
`docs/cpu-and-reuse.md`), pet-python (decisions 6 and 7).

## The rows

| Class | Part | Port at $0000/$0001 | Pins of the port | NMI | SO | SYNC | Boards |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `MOS6502` | MCS6502 (40 pins), 6502A, 6512A | none | | yes | yes | yes | the 1541 drive, VIC-20, PET, BBC Micro |
| `RP2A03` | Nintendo's 2A03/2A07: decimal adjust cut | none | | yes | (core keeps it) | (core keeps it) | NES |
| `MOS6510` | MOS 6510 (C64); the C64C's 8500 until a difference is found | yes, 8 bits | P0-P5 (`0x3F`) | yes | no | no | C64 |
| `MOS7501` | MOS 7501 (Plus/4, C16, C116) | yes, 8 bits | P0-P4, P6, P7 (`0xDF`) | no | no | no | Plus/4 |
| `MOS8501` | MOS 8501, the 7501 in HMOS-II: no known difference | as 7501 | as 7501 | no | no | no | Plus/4 |

Pins: the 6510's from its data sheet (6510DS p. 1, pin configurations; the
6510-1 and -2 packages there bring out P0-P7 and drop NMI and RDY, and are not rows);
the 7501's from the TED System Hardware Manual 5.2 as plus4-python read it.
"No SO" and "no NMI" are flags (`has_so_pin`, `has_nmi_pin`): the inputs
raise `TypeError` on a part whose package does not have them, so a board
that wires a missing pin fails loudly. The `sync` attribute is the core's
on every row; on a package without the pin nothing outside can see it.

## SO (Set Overflow) and SYNC: every NMOS row

- `cpu.set_overflow()` is a falling edge on SO. V is set at once, inside the
  bus callback of the cycle the edge falls in, or between steps for an edge
  before the next opcode fetch is over; ADC, SBC, USBC, ARR, RRA, ISC and CLV
  write V in the cycle after their last one, so an edge in that cycle is
  lost. BVC/BVS see an edge that falls by the end of their opcode fetch.
- `cpu.sync` is True inside the opcode fetch's callback, the first read of an
  IRQ/NMI entry and the first read of reset, and False otherwise (JAM
  included).

Evidence: DOC (HM sections 1.4.2.3 and 1.4.2.4) for what the pins are; DIE
(perfect6502, run as a closed box) for every cycle rule; see
docs/validation.md, "SO and SYNC against perfect6502". The repros the boards
asked for are tests: a falling SO edge sets V (vic20-python, c64-python's
1541), `BVC *` waiting for byte ready, and SYNC per cycle for the B+ shadow
PAL (bbcmicro-python) in `tests/test_so_sync.py`.

## The I/O port: `MOS6510`, `MOS7501`, `MOS8501`

One implementation, a pin mask per row (`src/sixfiveohtwo/variants.py`):

| Rule | Evidence |
| --- | --- |
| direction register at $0000, output register at $0001 | DOC: 6510DS p. 1; 7501DS p. 5. The C64 PRG appendix L and the TSHM 5.1 print them reversed (c64-python C1, plus4-python C1): the data sheets win, provisionally for the 7501 until its KERNAL drives the right pins at plus4-python's M1 |
| both registers 0 at power-on and reset | DOC: VICE-testprogs `CPU/cpuport` readme, `initvalue` (a test written against real C64s; its verdict was not captured here) |
| all eight bits of both registers exist, pins or not | DOC: the same readme, (a) and (b) |
| an output bit reads back its output-register bit; an input bit with a pin reads `port_input` | DOC: the readme (b); 6510DS p. 10 |
| an input bit with no pin reads the charge of its last output value, then 0 after `port_fade_cycles` | HYPOTHESIS: the readme's theory ("partially guesswork based on observed behavior"); default 200,000 cycles from its one measurement, "~200000us (gpz, new C64)", against "some hundred microseconds" in the same text (c64-python C2). A row constant to be FITTED by `delaytime` on a real machine |
| the 7501's missing P5 floats like the 6510's P6/P7 | HYPOTHESIS (plus4-python U2: nothing read says) |
| a reset clears the charge | HYPOTHESIS |
| every port access is a bus cycle: reads call the host and answer from the port; writes update the port, then call the host with the CPU's value | DOC: c64-python cpu-6510.md point 2 (the VIC article, section 4); what RAM gets under a port write is the board's |

The fade runs on the CPU's own cycles, counted at its bus; cycles a host
stalls with RDY inside a callback are not counted (a few per cent on a C64
with the screen on), which the HYPOTHESIS tag already covers.

State: `capture_state()` returns a `PortCPUState` (a `CPUState` with the two
registers, the charge and the cycles left in each bit's fade);
`PortDebugSession` and `PortStepRecord` are the debugger and trace types that
carry it. A debugger wraps the host's callables (`cpu.read_byte` is the
host's): an access record at $0000/$0001 shows what the host returned, while
the CPU got the port.

## Later requests (recorded, not built)

| Part | Asked by | What it needs | When |
| --- | --- | --- | --- |
| `MOS6510T` | plus4-python (the 1551 drive) | the 6510's port with the 1551's width (unknown, plus4-python U17) | with the drive work |
| `MOS8502` | this task's brief (the C128; no board asks yet) | not studied | with a C128 board |
| 6504 package row | pet-python decision 6 (the IEEE drives 2040 to SFD-1001) | 13 address lines (the host sees A0-A12: a mask on every address), no NMI, no RDY, no SO | with `cbm-ieee-drives-python`, after pet-python's M6 |
| 6509 | pet-python decision 7 (the CBM-II, `cbm2-python`) | two bank registers at $0000/$0001, one for code and one for `LDA (zp),Y` / `STA (zp),Y` (pet-python cbm-ii.md, HYPOTHESIS there: "the standard account") | with `cbm2-python`, after c64-python's CIA and SID are extracted |
| the C64C's 8500 by name | c64-python cpu-6510.md | an alias of `MOS6510` until a difference is found | when a board row needs the name |

## Which boards can pin what

Until Aubrey merges `cbm-variants`, a board may pin the branch head for:
c64-python (`MOS6510`; the 1541's SO), plus4-python (`MOS7501`/`MOS8501`),
vic20-python and the 1541 board (SO on `MOS6502`), bbcmicro-python (`sync`).
pet-python needs nothing yet (6504 and 6509 above are later).
