# Start here

This page is for someone who knows what a CPU is and wants to read, embed or
check this one. It covers the registers, the status byte, the embedding
contract, what the chip does on its bus every cycle, reset and interrupts,
and the documents the code cites.

## Registers

| Register | Width | Attribute | Notes |
| --- | --- | --- | --- |
| A | 8 | `cpu.a` | the accumulator: every ALU result lands here |
| X, Y | 8 | `cpu.x`, `cpu.y` | index registers |
| S | 8 | `cpu.s` | the stack pointer; the stack is page one, `$0100 + S`, and grows down |
| PC | 16 | `cpu.pc` | |
| P | 8 | `cpu.p` | status: N V 1 B D I Z C |

All are plain integers; write them directly. The flag masks are exported as
`FLAG_N` ... `FLAG_C`.

In P, N is bit 7 of the last result, V the signed overflow of ADC or SBC (or
bit 6 of BIT's operand), D selects decimal (BCD) arithmetic for ADC and SBC,
I masks IRQ, Z is "result was zero", C the carry, or "no borrow" after a
subtract or compare. Bit 5 and B are not flip-flops: bit 5 is 1 whenever P is
pushed, and B exists only in the pushed byte (1 from BRK and PHP, 0 from IRQ
and NMI). The core keeps `p` with bit 5 set and B clear.

## The embedding contract

```python
memory = bytearray(0x10000)
cpu = MOS6502(memory.__getitem__, memory.__setitem__)
```

The host passes two callables, `read_byte(address)` and
`write_byte(address, value)`, and owns everything behind them: RAM, ROM,
mirrors, devices. The core always passes a 16-bit address and an 8-bit
value, so a flat host needs no masking. `step()` runs one instruction (or
reset, or an interrupt entry) and returns the cycles it took; the host adds
them to its clock and runs its devices for that long. This is the family's
contract -- z80-python and m6800-python take their bus the same way -- and a
host that decodes addresses is a function:

```python
def read_byte(address: int) -> int:
    if address >= 0xE000:
        return rom[address - 0xE000]
    if 0xD000 <= address < 0xD400:
        return video.read(address & 0x3F)  # a device: reading may acknowledge
    return ram[address & 0x07FF]
```

### Another part on the same frame

`MOS6502` is two layers: `sixfiveohtwo.frame.CPUFrame` (the bus callables,
the interrupt requests and the poll described under "Reset and interrupts",
and `step()`'s skeleton) and the NMOS instruction set on top. A core for
another member of the family subclasses `CPUFrame` directly and brings its own
instructions, inheriting none of the NMOS ones; docs/api-stability.md lists
what it may rely on. A part that is the NMOS 6502 with extras subclasses
`MOS6502` instead: `RP2A03` (decimal adjust cut) and the I/O-port rows
`MOS6510`, `MOS7501` and `MOS8501` ([variants.md](variants.md)).

## Every cycle is a bus access

The 6502 has no idle cycles: in every one it either reads or writes, and
when it has nothing useful to read it reads something anyway. Those dummy
reads, and the dummy write of a read-modify-write, reach devices on a real
board -- reading a status register twice can lose an interrupt -- so the
core makes each of them. `step()` calls the bus exactly once per cycle it
returns, in the chip's order. `_core.py` writes each addressing mode cycle by
cycle:

| Mode | Cycles after the opcode fetch | Dummy accesses |
| --- | --- | --- |
| implied, accumulator | read PC | the byte after the opcode, discarded |
| immediate | read PC (the operand) | none |
| zero page | operand; data | none |
| zero page,X / ,Y | operand; read the unindexed address; data | the unindexed read; page zero wraps |
| absolute | two operand bytes; data | none |
| absolute,X / ,Y read | two operand bytes; read base-page:low; (data again if a page was crossed) | the read at the uncorrected address, only across a page |
| absolute,X / ,Y write or RMW | two operand bytes; read base-page:low; data | the uncorrected read, always |
| (zp,X) | operand; read zp; pointer low; pointer high; data | the read at zp |
| (zp),Y | operand; pointer low; pointer high; then as absolute,Y | as absolute,Y |
| read-modify-write | ...; read; write the old value; write the new | the first write |
| taken branch | operand; read PC; (read PCH:new-PCL across a page) | both |

The stack instructions and JSR/RTS/RTI add their own dummy reads of PC and
of the stack; `_control.py` spells each out. HM Appendix A lists the address
bus for each cycle; NMS "Unintended memory accesses" (pp. 81-93) says which
are dummies. The SingleStepTests corpus checks all of it
(docs/validation.md).

## Reset and interrupts

The host drives three inputs:

- `request_reset()`: at the next boundary the chip runs its start sequence,
  seven cycles with three stack reads and no writes (S ends 3 lower), sets I
  and loads PC from `$FFFC` (PM section 9.2, p. 127). Registers are otherwise
  unchanged; a new `MOS6502` has them at zero with I set.
- `request_maskable_interrupt()` / `clear_maskable_interrupt()`: IRQ is a
  level. While asserted and I clear, each boundary takes it; taking it does
  not clear it, because on a board the device holds the line until its
  handler acknowledges the device.
- `request_non_maskable_interrupt()`: NMI is edge-triggered; call this on the
  edge. The next boundary takes it regardless of I.

An IRQ or NMI entry is seven cycles: two reads of PC, PC and P pushed (B
clear), I set, the vector read ($FFFE for IRQ and BRK, $FFFA for NMI).
Priority at a boundary: reset, then (unless JAM has stopped the CPU) NMI,
then IRQ.

The chip polls its interrupt detectors in an instruction's last cycle, so
what decides the next boundary is the requests as they stood at the end of
the second-to-last cycle (NESdev wiki, "CPU interrupts", which works from the
visual6502 transistor-level simulation). A board raises interrupts from
inside its bus callbacks, at the cycle the device changes the line, and gets
exactly that:

- a request made during an instruction's last bus access is left for the
  next instruction's poll, so one more instruction runs first; an IRQ seen
  by the poll and released in the last cycle is still taken;
- BRK, an interrupt entry and reset do not poll: one instruction runs after
  them before anything requested since is taken (`CPUState.skipped_poll`);
- a request the host makes between steps is taken at the next boundary, as
  if made in time for the last instruction's poll, except after those three.

The requests the poll saw, where they differ from the requests now, are in
`CPUState.polled_maskable_interrupt` and `polled_non_maskable_interrupt`.
The core pays for this only when a request changes during a step: it then
watches for one more bus access, which tells it whether the change came
before the last cycle.

Four more timing rules come from the same poll:

- CLI, SEI and PLP change I after the poll, so the next boundary decides on
  the old I: an IRQ waiting behind a CLI is taken one instruction late, and
  one polled just before SEI is still taken. `CPUState.polled_i` carries
  this across a capture and restore.
- RTI restores P before the poll, so an RTI that clears I lets a waiting IRQ
  in at once.
- A branch polls at the end of cycle 1, which is its second-to-last cycle
  when not taken. Taken, it does not poll at the end of cycle 2, so on the
  same page an interrupt arriving in cycle 2 or 3 waits one more
  instruction; across a page it polls again at the end of cycle 3. An
  interrupt seen at either point is taken.
- A read that RDY stretches (a DMA) is repeated while the chip is halted, and
  its interrupt detectors keep sampling: a request raised during the stall is
  polled at the end of the read it stretched, even the last cycle's or a taken
  branch's (perfect6502, RDY held low for four cycles). One exception: a
  taken branch's next-opcode read takes the requests raised by the start of
  the stall's last halted cycle, not during it (perfect6502; AccuracyCoin
  "Interrupt flag latency" test A, a DMC IRQ raised by that DMA's last cycle).
  The core has no RDY; a host that stalls a read inside its callback calls
  `note_stall()` as the stall begins and after each halted cycle.
- An NMI that arrives by the end of cycle 4 of BRK or an IRQ entry (the PCL
  push) takes it over: the frame already pushed stays, the NMI vector is
  used. One later than that waits for the handler's first instruction.

## SO and SYNC

Two more pins of the 40-pin MCS6502 (HM sections 1.4.2.3 and 1.4.2.4):

- `set_overflow()`: a falling edge on SO sets V. Call it inside the bus
  callback of the cycle the edge falls in, or between steps for an edge
  before the next opcode fetch is over. V is set at once, so the rest of the
  instruction sees it, except that ADC, SBC, USBC, ARR, RRA, ISC and CLV
  write V in the cycle after their last, where an edge is lost under their
  result. A branch on V sees an edge that falls by the end of its opcode
  fetch. The 1541 disk drive waits for "byte ready" this way with `BVC *`.
- `sync`: True inside the callback of an opcode fetch, of the first read of
  an IRQ or NMI entry (the fetch whose opcode is dropped) and of the first
  read of reset; False in every other cycle and between steps. The BBC B+
  switches its shadow RAM on the address of the current opcode fetch.

Both are perfect6502's, cycle by cycle (docs/validation.md, "SO and SYNC
against perfect6502"). The 6510 and 7501 rows have neither pin
([variants.md](variants.md)).

## JAM

Twelve undocumented opcodes stop the processor: it fetches, puts $FFFF on
the bus and never fetches again. `cpu.halted` goes true; each `step()` then
reads $FFFF and returns one cycle, ignoring IRQ and NMI, until a reset.

## Reading a handler

Every handler is a method named `_op_` plus its mnemonic, in the module for
its family: `_alu.py` (ADC SBC AND ORA EOR CMP CPX CPY BIT), `_loads.py`
(loads, stores, transfers, INX/DEX...), `_shifts.py` (the shifts, rotates,
INC and DEC), `_control.py` (branches, jumps, the stack, flags, BRK, RTI,
interrupt entry, reset) and `_undocumented.py`. `_dispatch.py` has the table:
one line per opcode naming the handler, the addressing mode and the base
cycle count.

Each docstring's first line is the mnemonic, the rule, and the source:

```python
def _op_adc(self, address: int) -> None:
    """ADC -- A + M + C -> A, C (PM p. B-3)."""
```

| Key | Document |
| --- | --- |
| PM | MOS MCS6500 Microcomputer Family Programming Manual, 6500-50A, January 1976 |
| HM | MOS MCS6500 Microcomputer Family Hardware Manual, 6500-10A, January 1976 |
| NMS | groepaz, *No More Secrets: NMOS 6510 Unintended Opcodes*, v0.99, 2024 |
| NESdev | the NESdev wiki, "CPU interrupts" (interrupt timing, from visual6502) |
| perfect6502 | the visual6502 netlist simulation (MIT), run as a closed box by `scripts/perfect6502_*.c` |

`python scripts/fetch_reference_docs.py` downloads the first three and
checks their SHA-256 pins; page numbers are the printed ones.
`tests/test_readability.py` checks that each handler cites its own page.
