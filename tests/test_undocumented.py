# SPDX-License-Identifier: MIT
"""The undocumented opcodes, as docs/undocumented-behavior.md describes them.

It calls the six read-modify-writes "a read-modify-write, then an ALU operation with the result",
LAX a load of A and X, and so on: each is run here beside the documented instructions it stands
for, on a second CPU, over every operand. The rest are worked out from their description. Only the
decimal side of ARR is left to the recorded cases (test_sst_extract.py).
"""

import pytest

from sixfiveohtwo import FLAG_C, FLAG_D, FLAG_N, FLAG_V, FLAG_Z
from tests.conftest import Host

REGISTERS = ("a", "x", "y", "s", "p")
FLAGS = (0x24, 0x25, 0xE6, 0xE7, 0x2C, 0xEF)  # with and without C, D and old N V Z


def _nz(value: int) -> int:
    return (FLAG_N if value > 127 else 0) + (0 if value else FLAG_Z)


@pytest.mark.parametrize(
    ("opcode", "modify", "combine"),
    [
        (0x07, 0x06, 0x05), (0x27, 0x26, 0x25), (0x47, 0x46, 0x45),
        (0x67, 0x66, 0x65), (0xC7, 0xC6, 0xC5), (0xE7, 0xE6, 0xE5),
    ],
    ids=["SLO", "RLA", "SRE", "RRA", "DCP", "ISC"],
)  # fmt: skip
def test_a_read_modify_write_and_an_alu_operation_in_one(
    opcode: int, modify: int, combine: int
) -> None:
    one, two = Host((opcode, 0x40)), Host((modify, 0x40, combine, 0x40))
    for value in range(256):
        for a in {0, 0x01, 0x7F, 0x80, 0xFF, 0x59, value, value ^ 0xFF, (value + 1) % 256}:
            for p in FLAGS:
                for machine in (one, two):
                    machine.memory[0x40] = value
                    machine.cpu.pc, machine.cpu.a, machine.cpu.p = 0x0200, a, p
                one.cpu.step()
                two.cpu.step()
                two.cpu.step()
                assert (one.cpu.a, one.cpu.p, one.memory[0x40]) == (
                    two.cpu.a, two.cpu.p, two.memory[0x40],
                )  # fmt: skip


OPERANDS = (0x00, 0x01, 0x0F, 0x55, 0x7F, 0x80, 0xAA, 0xF0, 0xFE, 0xFF)


def _immediate(opcode: int):
    """Every A with a few operands, X and P: the registers before and after."""
    machine = Host((opcode, 0))
    cpu = machine.cpu
    for a in range(256):
        for value in (*OPERANDS, a):
            for p in FLAGS:
                for x in (0x3C, 0xFF, 0x00, 0xC3):
                    cpu.pc, machine.memory[0x0201] = 0x0200, value
                    cpu.a, cpu.x, cpu.y, cpu.s, cpu.p = a, x, 0x77, 0x88, p
                    cpu.step()
                    assert (cpu.y, cpu.s, cpu.pc) == (0x77, 0x88, 0x0202)
                    yield a, x, value, p, (cpu.a, cpu.x, cpu.p)


KEPT = 0xFF - FLAG_N - FLAG_Z


def test_anc_is_and_with_bit_7_in_c() -> None:
    for opcode in (0x0B, 0x2B):
        for a, x, value, p, after in _immediate(opcode):
            result = a & value
            assert after == (result, x, p & KEPT & ~FLAG_C | _nz(result) | (result > 127))


def test_alr_is_and_then_lsr() -> None:
    for a, x, value, p, after in _immediate(0x4B):
        both = a & value
        assert after == (both // 2, x, p & KEPT & ~FLAG_C | _nz(both // 2) | both % 2)


def test_arr_is_and_then_ror_with_its_own_c_and_v() -> None:
    for a, x, value, p, after in _immediate(0x6B):
        if p & FLAG_D:
            continue
        result = (a & value) // 2 + 128 * (p & FLAG_C)
        bit_6, bit_5 = result // 64 % 2, result // 32 % 2
        wanted = p & KEPT & ~(FLAG_C | FLAG_V) | _nz(result)
        assert after == (result, x, wanted + bit_6 * FLAG_C + (bit_6 != bit_5) * FLAG_V)


def test_sbx_subtracts_from_a_and_x_as_a_compare_does() -> None:
    for a, x, value, p, after in _immediate(0xCB):
        difference = (a & x) - value
        wanted = p & KEPT & ~FLAG_C | _nz(difference % 256) | (difference >= 0)
        assert after == (a, difference % 256, wanted)


def test_usbc_is_sbc() -> None:
    for one, two in zip(_immediate(0xEB), _immediate(0xE9), strict=True):
        assert one == two


@pytest.mark.parametrize(("opcode", "name"), [(0x8B, "ane_constant"), (0xAB, "lxa_constant")])
def test_ane_and_lxa_or_their_constant_into_a(opcode: int, name: str) -> None:
    for constant in (0x00, 0xEE, 0x11):
        machine = Host((opcode, 0))
        cpu = machine.cpu
        setattr(cpu, name, constant)
        for a in range(256):
            for x, value, p in ((0xFF, 0xFF, 0x24), (0x5A, 0xFF, 0xEF), (0xFF, 0xA5, 0x24)):
                cpu.pc, machine.memory[0x0201] = 0x0200, value
                cpu.a, cpu.x, cpu.p = a, x, p
                cpu.step()
                result = (a | constant) & value & (x if opcode == 0x8B else 0xFF)
                assert (cpu.a, cpu.x) == (result, x if opcode == 0x8B else result)
                assert cpu.p == p & KEPT | _nz(result)


def test_lax_las_and_sax() -> None:
    lax, las, sax = Host((0xA7, 0x40)), Host((0xBB, 0x00, 0x03)), Host((0x87, 0x40))
    for value in range(256):
        for p, s in ((0x24, 0xFF), (0xEF, 0x5A), (0x24, 0x00)):
            for machine in (lax, las, sax):
                cpu = machine.cpu
                cpu.pc, cpu.p, cpu.s, cpu.a, cpu.x, cpu.y = 0x0200, p, s, value, 0x9C, 0
                machine.memory[0x40] = machine.memory[0x0300] = value
                cpu.step()
            state = [lax.cpu.a, lax.cpu.x, lax.cpu.y, lax.cpu.s, lax.cpu.p]
            assert state == [value, value, 0, s, p & KEPT | _nz(value)]
            low = value & s
            state = [las.cpu.a, las.cpu.x, las.cpu.y, las.cpu.s, las.cpu.p]
            assert state == [low, low, 0, low, p & KEPT | _nz(low)]
            state = [sax.cpu.a, sax.cpu.x, sax.cpu.y, sax.cpu.s, sax.cpu.p]
            assert (sax.memory[0x40], state) == (value & 0x9C, [value, 0x9C, 0, s, p])


@pytest.mark.parametrize("stalled", [False, True])
@pytest.mark.parametrize(
    ("opcode", "index", "source"),
    [(0x9F, "y", "ax"), (0x93, "y", "ax"), (0x9E, "y", "x"), (0x9C, "x", "y"), (0x9B, "y", "ax")],
    ids=["SHA abs", "SHA ind", "SHX", "SHY", "TAS"],
)
def test_the_unstable_stores(opcode: int, index: str, source: str, stalled: bool) -> None:
    for high in (0x00, 0x12, 0x7F, 0xFE, 0xFF):
        for low, by in ((0x10, 0x05), (0xF0, 0x0F), (0xF0, 0x10), (0x80, 0xFF)):
            for value in (0x00, 0x5B, 0xA5, 0xFF):
                machine = Host((opcode, 0x40, 0) if opcode == 0x93 else (opcode, low, high))
                machine.load(0x40, (low, high))
                cpu = machine.cpu
                cpu.a, cpu.x, cpu.y, cpu.s = 0xF7, value, value, 0x11
                setattr(cpu, index, by)
                cpu.dma_stalled = stalled
                machine.step()
                stored = {"ax": 0xF7 & cpu.x, "x": cpu.x, "y": cpu.y}[source]
                anded = stored & (high + 1) % 256
                # A page crossing puts the ANDed value in the address's high byte; a DMA in the
                # cycle before takes the AND out of the stored value only.
                place = low + by + (high << 8 if low + by < 256 else (anded << 8) - 256)
                assert machine.accesses[-1] == ("w", place, stored if stalled else anded)
                assert (cpu.s, cpu.p) == (stored if opcode == 0x9B else 0x11, 0x24)


def test_the_nops_read_their_operand_and_change_nothing() -> None:
    for opcode in (0x1A, 0x80, 0x04, 0x14, 0x0C, 0x1C):
        machine = Host((opcode, 0x40, 0x03))
        cpu = machine.cpu
        cpu.a, cpu.x, cpu.y, cpu.s, cpu.p = before = (1, 2, 3, 4, 0xEF)
        machine.step()
        assert tuple(getattr(cpu, name) for name in REGISTERS) == before
        last = {0x1A: 0x201, 0x80: 0x201, 0x04: 0x40, 0x14: 0x42, 0x0C: 0x340, 0x1C: 0x342}
        assert machine.accesses[-1][:2] == ("r", last[opcode])


def test_jam_stops_until_reset() -> None:
    for column in (*range(0x02, 0x80, 0x10), 0x92, 0xB2, 0xD2, 0xF2):
        machine = Host((column,))
        cpu = machine.cpu
        machine.step()
        assert cpu.halted
        cpu.request_non_maskable_interrupt()
        assert (machine.step(), machine.accesses[0][:2]) == (1, ("r", 0xFFFF))
        cpu.request_reset()
        assert machine.step() == 7
        assert not cpu.halted
