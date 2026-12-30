# SPDX-License-Identifier: MIT
"""The disassembler's text for every opcode, against a listing written out here.

The listing was typed out, not printed by the disassembler. On 2026-12-30 all 256 cells were
compared with the documents (docs/validation.md, "Reference documents"; printed page numbers):

- the 151 documented ones with PM Appendix D, "Operation code instruction listing", pp. D-2 to
  D-5, which also marks the other 105 "Future Expansion";
- all 256 with NMS's opcode matrix, p. 1;
- the 105 starred ones with the opcode's own NMS table: SLO p. 7, RLA p. 9, SRE p. 11, RRA p. 14,
  SAX p. 16, LAX p. 19, DCP p. 22, ISC p. 26, ANC p. 28, ALR p. 30, ARR p. 32, SBX p. 35,
  USBC p. 40, LAS p. 41, NOP pp. 43-44, JAM p. 47, SHA p. 50, SHX p. 52, SHY p. 55, TAS p. 58,
  ANE p. 61, LXA p. 64.

No cell differed but in two names: NMS heads $AB "LAX #imm" and $EB "SBC", and gives LXA (p. 64)
and USBC (p. 40) as other names for them. Those are used here, as in docs/disassembly.md.

Two lines are sixteen opcodes. In them ``n`` is one byte, ``nn`` a word and ``e`` a branch.
"""

import re

import pytest

from sixfiveohtwo import disassemble_bytes

#: Undocumented opcodes are marked with a star.
LISTING = """
BRK     | ORA (n,X) | *JAM    | *SLO (n,X) | *NOP n   | ORA n   | ASL n   | *SLO n
PHP     | ORA #n    | ASL A   | *ANC #n    | *NOP nn  | ORA nn  | ASL nn  | *SLO nn
BPL e   | ORA (n),Y | *JAM    | *SLO (n),Y | *NOP n,X | ORA n,X | ASL n,X | *SLO n,X
CLC     | ORA nn,Y  | *NOP    | *SLO nn,Y  | *NOP nn,X| ORA nn,X| ASL nn,X| *SLO nn,X
JSR nn  | AND (n,X) | *JAM    | *RLA (n,X) | BIT n    | AND n   | ROL n   | *RLA n
PLP     | AND #n    | ROL A   | *ANC #n    | BIT nn   | AND nn  | ROL nn  | *RLA nn
BMI e   | AND (n),Y | *JAM    | *RLA (n),Y | *NOP n,X | AND n,X | ROL n,X | *RLA n,X
SEC     | AND nn,Y  | *NOP    | *RLA nn,Y  | *NOP nn,X| AND nn,X| ROL nn,X| *RLA nn,X
RTI     | EOR (n,X) | *JAM    | *SRE (n,X) | *NOP n   | EOR n   | LSR n   | *SRE n
PHA     | EOR #n    | LSR A   | *ALR #n    | JMP nn   | EOR nn  | LSR nn  | *SRE nn
BVC e   | EOR (n),Y | *JAM    | *SRE (n),Y | *NOP n,X | EOR n,X | LSR n,X | *SRE n,X
CLI     | EOR nn,Y  | *NOP    | *SRE nn,Y  | *NOP nn,X| EOR nn,X| LSR nn,X| *SRE nn,X
RTS     | ADC (n,X) | *JAM    | *RRA (n,X) | *NOP n   | ADC n   | ROR n   | *RRA n
PLA     | ADC #n    | ROR A   | *ARR #n    | JMP (nn) | ADC nn  | ROR nn  | *RRA nn
BVS e   | ADC (n),Y | *JAM    | *RRA (n),Y | *NOP n,X | ADC n,X | ROR n,X | *RRA n,X
SEI     | ADC nn,Y  | *NOP    | *RRA nn,Y  | *NOP nn,X| ADC nn,X| ROR nn,X| *RRA nn,X
*NOP #n | STA (n,X) | *NOP #n | *SAX (n,X) | STY n    | STA n   | STX n   | *SAX n
DEY     | *NOP #n   | TXA     | *ANE #n    | STY nn   | STA nn  | STX nn  | *SAX nn
BCC e   | STA (n),Y | *JAM    | *SHA (n),Y | STY n,X  | STA n,X | STX n,Y | *SAX n,Y
TYA     | STA nn,Y  | TXS     | *TAS nn,Y  | *SHY nn,X| STA nn,X| *SHX nn,Y| *SHA nn,Y
LDY #n  | LDA (n,X) | LDX #n  | *LAX (n,X) | LDY n    | LDA n   | LDX n   | *LAX n
TAY     | LDA #n    | TAX     | *LXA #n    | LDY nn   | LDA nn  | LDX nn  | *LAX nn
BCS e   | LDA (n),Y | *JAM    | *LAX (n),Y | LDY n,X  | LDA n,X | LDX n,Y | *LAX n,Y
CLV     | LDA nn,Y  | TSX     | *LAS nn,Y  | LDY nn,X | LDA nn,X| LDX nn,Y| *LAX nn,Y
CPY #n  | CMP (n,X) | *NOP #n | *DCP (n,X) | CPY n    | CMP n   | DEC n   | *DCP n
INY     | CMP #n    | DEX     | *SBX #n    | CPY nn   | CMP nn  | DEC nn  | *DCP nn
BNE e   | CMP (n),Y | *JAM    | *DCP (n),Y | *NOP n,X | CMP n,X | DEC n,X | *DCP n,X
CLD     | CMP nn,Y  | *NOP    | *DCP nn,Y  | *NOP nn,X| CMP nn,X| DEC nn,X| *DCP nn,X
CPX #n  | SBC (n,X) | *NOP #n | *ISC (n,X) | CPX n    | SBC n   | INC n   | *ISC n
INX     | SBC #n    | NOP     | *USBC #n   | CPX nn   | SBC nn  | INC nn  | *ISC nn
BEQ e   | SBC (n),Y | *JAM    | *ISC (n),Y | *NOP n,X | SBC n,X | INC n,X | *ISC n,X
SED     | SBC nn,Y  | *NOP    | *ISC nn,Y  | *NOP nn,X| SBC nn,X| INC nn,X| *ISC nn,X
"""
CELLS = [cell.strip() for row in LISTING.strip().splitlines() for cell in row.split("|")]


def test_the_listing_has_mos_151_opcodes_and_the_105_others() -> None:
    assert len(CELLS) == 256
    assert sum(cell.startswith("*") for cell in CELLS) == 105


@pytest.mark.parametrize("opcode", range(256), ids="{:02X}".format)
def test_the_disassembler_prints_the_listing(opcode: int) -> None:
    cell = CELLS[opcode]
    wanted = cell.lstrip("*")
    operand = wanted.partition(" ")[2]
    size = 3 if "nn" in operand else 2 if re.search("[ne]", operand) else 1
    for low, high in ((0x34, 0x12), (0x85, 0xFE)):  # a branch forwards, and one back
        target = 0x4002 + low - (0x100 if low > 0x7F else 0)
        text = wanted.replace("nn", f"${high:02X}{low:02X}")
        text = re.sub(r"\bn\b", f"${low:02X}", text)
        text = re.sub(r"\be$", f"${target:04X}", text)
        found = disassemble_bytes(bytes((opcode, low, high))[:size], 0x4000)
        assert (found.text, found.size) == (text, size)
        assert found.documented is not cell.startswith("*")
        value = {1: None, 2: low, 3: high << 8 | low}[size]
        if operand.startswith("#"):
            assert found.target is None
        else:
            assert found.target == (target if operand == "e" else value)
    with pytest.raises(ValueError, match=r"runs past|must not be empty"):
        disassemble_bytes(bytes((opcode, 0, 0))[: size - 1], 0x4000)
