# SPDX-License-Identifier: MIT
"""``halted_address``: where the chip's address goes while RDY holds an indexed read's first cycle.

perfect6502 with RDY held low for 1 and for 4 cycles on every read cycle of the 244
opcodes that do not stop the CPU (famicom-python's
``scripts/perfect6502_rdy_reads.c``, 2026-12-28): a halted read repeats its own address,
but for one: the read of base-page:low that comes before the carry reaches the high byte.
From the second cycle on the bus shows the corrected address, in the 64 opcodes below.
Visual 2A03 agrees for LDA and STA abs,X under a real DMC DMA.
"""

import pytest

from tests.conftest import Host

ABSOLUTE = bytes.fromhex(  # the dummy read is the 4th access
    "19 1B 1C 1D 1E 1F 39 3B 3C 3D 3E 3F 59 5B 5C 5D 5E 5F 79 7B 7C 7D 7E 7F"
    "99 9B 9C 9D 9E 9F B9 BB BC BD BE BF D9 DB DC DD DE DF F9 FB FC FD FE FF"
)
INDIRECT_Y = bytes.fromhex("11 13 31 33 51 53 71 73 91 93 B1 B3 D1 D3 F1 F3")  # the 5th
JAM = bytes.fromhex("02 12 22 32 42 52 62 72 92 B2 D2 F2")


class Watching(Host):
    def __init__(self, program: tuple[int, ...]) -> None:
        super().__init__(program)
        self.seen: list[tuple[int, int, int | None]] = []

    def read_byte(self, address: int) -> int:
        self.seen.append((len(self.accesses) + 1, address, self.cpu.halted_address))
        return super().read_byte(address)


def _halted(opcode: int, low: int) -> list[tuple[int, int, int | None]]:
    """Step ``opcode`` $02``low`` with X = Y = $20: its reads with a halted address."""
    host = Watching((opcode, low, 0x02))
    for pointer in (low, low + 0x20 & 0xFF):
        host.memory[pointer], host.memory[pointer + 1] = low, 0x02
    host.cpu.x = host.cpu.y = 0x20
    host.cpu.step()
    assert host.cpu.halted_address is None  # never left behind for the next read
    return [entry for entry in host.seen if entry[2] is not None]


@pytest.mark.parametrize("opcode", [op for op in range(256) if op not in JAM])
def test_only_a_page_crossing_first_read_moves_on_while_halted(opcode: int) -> None:
    crossing = _halted(opcode, 0xF5)
    if opcode in ABSOLUTE:
        assert crossing == [(4, 0x0215, 0x0315)]
    elif opcode in INDIRECT_Y:
        assert crossing == [(5, 0x0215, 0x0315)]
    else:
        assert crossing == []
    # Without a crossing the address, if there is a first read at all, is the same one.
    assert all(address == halted for _, address, halted in _halted(opcode, 0x45))
