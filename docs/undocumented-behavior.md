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

Decimal mode applies to the undocumented arithmetic too: RRA adds and ISC
subtracts with the same NMOS decimal rules as ADC and SBC, and ARR has its
own decimal fix-up (NMS pp. 78-80).

After JAM the CPU is stopped: each `step()` reads $FFFF and returns one cycle,
and IRQ and NMI are ignored. `request_reset()` restarts it.

## SO against the instructions that write V

No MOS document says in which cycle an SO edge counts against an instruction
that writes V itself. perfect6502 (the netlist, run as a closed box) says:
an edge in any cycle up to the one in which the instruction writes V is
overwritten, and ADC, SBC, USBC, ARR, RRA, ISC and CLV write V in the cycle
after their last (the next opcode fetch), so an edge there is lost too; BIT,
PLP and RTI write it in their own cycles. BVC and BVS decide on V as their
opcode fetch ends; PHP, BRK and the interrupt entries take P as their P push
starts. `set_overflow()` follows all of it (docs/validation.md, "SO and SYNC
against perfect6502").
