# Undocumented behaviour

MOS documented 151 of the NMOS 6502's 256 opcodes. The other 105 are not
errors: each does something, decided by the same decode logic as the
documented ones, and most do it reliably. The core implements all of them as
*No More Secrets* v0.99 (NMS) describes and the SingleStepTests corpus
records; `_undocumented.py` has one handler per instruction, each citing its
NMS page.

| Group | Instructions | NMS |
| --- | --- | --- |
| read-modify-write, then an ALU operation with the result | SLO RLA SRE RRA DCP ISC | pp. 7-27 |
| two registers at once | SAX (A AND X stored), LAX (loads A and X) | pp. 16-21 |
| immediate combinations | ANC ALR ARR SBX, and USBC ($EB = SBC #imm) | pp. 28-40 |
| stack pointer | LAS (M AND S to A, X, S) | p. 41 |
| no effect | NOP in implied, immediate, zero page, zero page,X, absolute, absolute,X forms, each making its operand's reads | pp. 43-46 |
| lock-up | JAM: twelve opcodes that stop the CPU until reset | p. 47 |
| unstable address high byte | SHA SHX SHY TAS: the stored value is ANDed with the address's high byte + 1, and a page crossing corrupts the address | pp. 48-59 |
| magic constant | ANE, LXA: A is ORed with a chip-dependent constant first | pp. 60-66 |

Choices the core makes where the chip is not repeatable are listed in
docs/validation.md, "Divergences": the magic constant is $EE unless the host
sets `ane_constant` or `lxa_constant` on its CPU. The unstable stores' RDY
case (NMS p. 48: a DMA in the cycle before the write drops the AND (H + 1)
from the stored value, not from a page-crossed address) follows
`dma_stalled`, which a host with DMA sets on the stretched read; the core has
no RDY input and never sets it.

**A halted indexed read that crossed a page.** `LDA $02F5,X` with X = $20 reads
$0215, then $0315. Halted by RDY on the first, the chip shows $0215 for one
cycle and $0315 for all the others, the read's own last cycle included: the
carry reaches the address register whether RDY is low or not. It is the only
read, in any opcode, that does not repeat its own address (perfect6502, RDY low
for 1 and 4 cycles on every read cycle of 244 opcodes; Visual 2A03 under a real
DMC DMA; no console test known). The core cannot repeat a read itself, so it
says the address in `halted_address` for the length of that read
(`tests/test_halted_address.py`). One limit: on SHA, SHX, SHY and TAS across a
page the chip repeats the corrupted address it will write to, high byte
value AND (H + 1), where `halted_address` gives H + 1.

Decimal mode applies to the undocumented arithmetic too: RRA adds and ISC
subtracts with the same NMOS decimal rules as ADC and SBC, and ARR has its
own decimal fix-up (NMS pp. 78-80).

After JAM the CPU is stopped: each `step()` reads $FFFF and returns one cycle,
and IRQ and NMI are ignored. `request_reset()` restarts it.
