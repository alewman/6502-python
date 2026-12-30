# SPDX-License-Identifier: MIT
"""The adder, the compares and the shifts over every operand, against their definitions.

docs/start-here.md, "Registers", says what each flag is: N is bit 7 of the result, V the signed
overflow, Z a zero result, C the carry, or "no borrow" after a subtract or compare. Here those are
worked out from the numbers themselves (a signed result out of range, a sum above 255), not from
bits as the core does it. Decimal digits above 9 have no such definition: for those, and for N, V
and Z in decimal mode, the recorded cases of test_sst_extract.py are the check.
"""

from collections.abc import Iterator

import pytest

from sixfiveohtwo import FLAG_C, FLAG_D, FLAG_N, FLAG_V, FLAG_Z
from sixfiveohtwo._alu import add, subtract
from tests.conftest import Host

KEPT = 0x24 | FLAG_D  # bits of P an operation in these tests must leave alone


def _signed(value: int) -> int:
    return value - 256 if value > 127 else value


def _flags(result: int, *, c: bool, v: bool = False) -> int:
    return (
        (FLAG_N if result > 127 else 0)
        + (FLAG_V if v else 0)
        + (0 if result else FLAG_Z)
        + (FLAG_C if c else 0)
    )


def _pairs() -> Iterator[tuple[int, int, int]]:
    return ((a, m, c) for a in range(256) for m in range(256) for c in (0, 1))


def test_binary_addition_for_every_pair() -> None:
    for a, m, c in _pairs():
        total = a + m + c
        v = not -128 <= _signed(a) + _signed(m) + c <= 127
        wanted = _flags(total % 256, c=total > 255, v=v)
        # The other flags go in both ways: old N V Z are lost, the rest kept.
        assert add(a, m, 0x24 | c, 0) == (total % 256, 0x24 | wanted)
        if m == a ^ 0x5A:
            assert add(a, m, 0xEE | c, 0) == (total % 256, KEPT | wanted)


def test_binary_subtraction_for_every_pair() -> None:
    for a, m, c in _pairs():
        difference = a - m - (1 - c)
        v = not -128 <= _signed(a) - _signed(m) - (1 - c) <= 127
        wanted = _flags(difference % 256, c=difference >= 0, v=v)
        assert subtract(a, m, 0x24 | c, 0) == (difference % 256, 0x24 | wanted)
        if m == a ^ 0x5A:
            assert subtract(a, m, 0xEE | c, 0) == (difference % 256, KEPT | wanted)


def test_decimal_arithmetic_for_every_pair_of_two_digit_numbers() -> None:
    def bcd(number: int) -> int:
        return int(str(number), 16)

    for left in range(100):
        for right in range(100):
            for c in (0, 1):
                p = 0x24 | FLAG_D | c
                total = left + right + c
                result, flags = add(bcd(left), bcd(right), p, FLAG_D)
                assert (result, flags & FLAG_C) == (bcd(total % 100), total >= 100)
                difference = left - right - (1 - c)
                result, flags = subtract(bcd(left), bcd(right), p, FLAG_D)
                assert (result, flags & FLAG_C) == (bcd(difference % 100), difference >= 0)


@pytest.mark.parametrize(("opcode", "register"), [(0xC9, "a"), (0xE0, "x"), (0xC0, "y")])
def test_compares_for_every_pair(opcode: int, register: str) -> None:
    machine = Host((opcode, 0))
    cpu, memory = machine.cpu, machine.memory
    for value in range(256):
        for m in {
            0,
            1,
            0x7F,
            0x80,
            0xFF,
            value,
            (value + 1) % 256,
            (value - 1) % 256,
            value ^ 0x80,
        }:
            for before in (0x24, 0xEF):
                cpu.pc, cpu.p, memory[0x201] = 0x200, before, m
                setattr(cpu, register, value)
                cpu.step()
                wanted = _flags((value - m) % 256, c=value >= m)
                assert cpu.p == before & (KEPT | FLAG_V) | wanted
                assert getattr(cpu, register) == value


@pytest.mark.parametrize("opcode", [0x29, 0x09, 0x49, 0x24], ids=["AND", "ORA", "EOR", "BIT"])
def test_logic_for_every_pair(opcode: int) -> None:
    machine = Host((opcode, 0x01 if opcode == 0x24 else 0))
    cpu, memory = machine.cpu, machine.memory
    place = 0x01 if opcode == 0x24 else 0x201
    for a in range(256):
        for m in (*(1 << bit for bit in range(8)), 0, 0xFF, a, 255 - a, 0x5A):
            for before in (0x24, 0xEF):
                cpu.pc, cpu.a, cpu.p, memory[place] = 0x200, a, before, m
                cpu.step()
                pairs = [(a >> bit & 1, m >> bit & 1) for bit in range(8)]
                if opcode == 0x24:  # Z from A AND M; N and V are bits 7 and 6 of the operand
                    z = not any(p == q == 1 for p, q in pairs)
                    wanted = (m // 128) * FLAG_N + (m // 64 % 2) * FLAG_V + z * FLAG_Z
                    assert (cpu.a, cpu.p) == (a, before & (KEPT | FLAG_C) | wanted)
                    continue
                accept = {0x29: (2,), 0x09: (1, 2), 0x49: (1,)}[opcode]
                result = sum(1 << bit for bit, pair in enumerate(pairs) if sum(pair) in accept)
                wanted = _flags(result, c=False)
                assert (cpu.a, cpu.p) == (result, before & (KEPT | FLAG_C | FLAG_V) | wanted)


@pytest.mark.parametrize("memory_form", [False, True], ids=["accumulator", "memory"])
@pytest.mark.parametrize("name", ["ASL", "ROL", "LSR", "ROR"])
def test_shifts_for_every_value(name: str, memory_form: bool) -> None:
    opcode = {"ASL": 0x0A, "ROL": 0x2A, "LSR": 0x4A, "ROR": 0x6A}[name] - 4 * memory_form
    machine = Host((opcode, 0x40))
    cpu, memory = machine.cpu, machine.memory
    for value in range(256):
        for before in (0x24, 0x25, 0xEE, 0xEF):
            carry = before % 2 if name[0] == "R" else 0
            if name in ("ASL", "ROL"):
                result, c = (value * 2 + carry) % 256, value > 127
            else:
                result, c = value // 2 + 128 * carry, value % 2 == 1
            cpu.pc, cpu.p, cpu.a, memory[0x40] = 0x200, before, value, value
            cpu.step()
            assert (memory[0x40] if memory_form else cpu.a) == result
            assert cpu.p == before & (KEPT | FLAG_V) | _flags(result, c=c)


@pytest.mark.parametrize(
    ("opcode", "source", "target", "by"),
    [
        (0xE8, "x", "x", 1), (0xCA, "x", "x", -1), (0xC8, "y", "y", 1), (0x88, "y", "y", -1),
        (0xAA, "a", "x", 0), (0xA8, "a", "y", 0), (0x8A, "x", "a", 0), (0x98, "y", "a", 0),
        (0xBA, "s", "x", 0), (0x9A, "x", "s", 0),
    ],
)  # fmt: skip
def test_counts_and_transfers_for_every_value(
    opcode: int, source: str, target: str, by: int
) -> None:
    machine = Host((opcode,))
    cpu = machine.cpu
    for value in range(256):
        for before in (0x24, 0xEF):
            for name in "axys":
                setattr(cpu, name, 0x33)
            cpu.pc, cpu.p = 0x200, before
            setattr(cpu, source, value)
            cpu.step()
            result = (value + by) % 256
            assert {name: getattr(cpu, name) for name in "axys"} == (
                dict.fromkeys("axys", 0x33) | {source: value} | {target: result}
            )
            kept = before & (KEPT | FLAG_V | FLAG_C)
            assert cpu.p == (before if opcode == 0x9A else kept | _flags(result, c=False))


@pytest.mark.parametrize(("opcode", "by"), [(0xE6, 1), (0xC6, -1)], ids=["INC", "DEC"])
def test_memory_counts_for_every_value(opcode: int, by: int) -> None:
    machine = Host((opcode, 0x40))
    cpu, memory = machine.cpu, machine.memory
    for value in range(256):
        for before in (0x24, 0xEF):
            cpu.pc, cpu.p, memory[0x40] = 0x200, before, value
            cpu.step()
            result = (value + by) % 256
            assert memory[0x40] == result
            assert cpu.p == before & (KEPT | FLAG_V | FLAG_C) | _flags(result, c=False)


@pytest.mark.parametrize("opcode", [0xA9, 0xA2, 0xA0, 0x68], ids=["LDA", "LDX", "LDY", "PLA"])
def test_loads_set_n_and_z_for_every_value(opcode: int) -> None:
    machine = Host((opcode, 0))
    cpu, memory = machine.cpu, machine.memory
    register = {0xA2: "x", 0xA0: "y"}.get(opcode, "a")
    for value in range(256):
        for before in (0x24, 0xEF):
            cpu.pc, cpu.p, cpu.s = 0x200, before, 0x7F
            memory[0x201] = memory[0x180] = value
            cpu.step()
            assert getattr(cpu, register) == value
            assert cpu.p == before & (KEPT | FLAG_V | FLAG_C) | _flags(value, c=False)
