# SPDX-License-Identifier: MIT
"""Every addressing mode's bus cycles, written out from docs/start-here.md.

The table under "Every cycle is a bus access" names each mode's cycles; the rows below are those
cycles with numbers in them, across a page and not, and where an address wraps. Reset and the
interrupt entries are "Reset and interrupts" there.
"""

import pytest

from tests.conftest import Host

# One opcode a kind: a read, a write and a read-modify-write.
READ, WRITE, MODIFY = "read", "write", "modify"
MODES = {
    "zero page": {READ: 0xA5, WRITE: 0x85, MODIFY: 0x06},
    "zero page,X": {READ: 0xB5, WRITE: 0x95, MODIFY: 0x16},
    "zero page,Y": {READ: 0xB6, WRITE: 0x96},
    "absolute": {READ: 0xAD, WRITE: 0x8D, MODIFY: 0x0E},
    "absolute,X": {READ: 0xBD, WRITE: 0x9D, MODIFY: 0x1E},
    "absolute,Y": {READ: 0xB9, WRITE: 0x99, MODIFY: 0x1B},
    "(zp,X)": {READ: 0xA1, WRITE: 0x81, MODIFY: 0x03},
    "(zp),Y": {READ: 0xB1, WRITE: 0x91, MODIFY: 0x13},
}
A, OLD, NEW = 0x5C, 0x37, 0x6E  # stored; the byte in memory; the same shifted left

# mode, operand bytes, index, memory set up, the addressing cycles after the operand, the address,
# and whether the last addressing cycle is one that a read spends only across a page.
ROWS = [
    ("zero page", (0x40,), 0, {}, [], 0x0040, False),
    ("zero page", (0xFF,), 0, {}, [], 0x00FF, False),
    ("zero page,X", (0x40,), 0x05, {}, [0x40], 0x0045, False),
    ("zero page,X", (0x80,), 0xFF, {}, [0x80], 0x007F, False),  # page zero wraps
    ("zero page,Y", (0x40,), 0x05, {}, [0x40], 0x0045, False),
    ("zero page,Y", (0x80,), 0xFF, {}, [0x80], 0x007F, False),
    ("absolute", (0x34, 0x12), 0, {}, [], 0x1234, False),
    ("absolute,X", (0x34, 0x12), 0x10, {}, [0x1244], 0x1244, True),
    ("absolute,X", (0x34, 0x12), 0xCB, {}, [0x12FF], 0x12FF, True),  # the page's last byte
    ("absolute,X", (0x34, 0x12), 0xCC, {}, [0x1200], 0x1300, False),
    ("absolute,X", (0xF0, 0xFF), 0x20, {}, [0xFF10], 0x0010, False),  # round the top
    ("absolute,Y", (0x34, 0x12), 0xCB, {}, [0x12FF], 0x12FF, True),
    ("absolute,Y", (0x34, 0x12), 0xCC, {}, [0x1200], 0x1300, False),
    ("absolute,Y", (0xF0, 0xFF), 0x20, {}, [0xFF10], 0x0010, False),
    ("(zp,X)", (0x40,), 5, {0x45: 0x34, 0x46: 0x12}, [0x40, 0x45, 0x46], 0x1234, False),
    ("(zp,X)", (0x80,), 0x7F, {0xFF: 0x34, 0: 0x12}, [0x80, 0xFF, 0x00], 0x1234, False),
    ("(zp,X)", (0x90,), 0x80, {0x10: 0x34, 0x11: 0x12}, [0x90, 0x10, 0x11], 0x1234, False),
    ("(zp),Y", (0x40,), 0xCB, {0x40: 0x34, 0x41: 0x12}, [0x40, 0x41, 0x12FF], 0x12FF, True),
    ("(zp),Y", (0x40,), 0xCC, {0x40: 0x34, 0x41: 0x12}, [0x40, 0x41, 0x1200], 0x1300, False),
    ("(zp),Y", (0xFF,), 0x01, {0xFF: 0x34, 0: 0x12}, [0xFF, 0x00, 0x1235], 0x1235, True),
    ("(zp),Y", (0x40,), 0x20, {0x40: 0xF0, 0x41: 0xFF}, [0x40, 0x41, 0xFF10], 0x0010, False),
]


@pytest.mark.parametrize(
    ("row", "kind"),
    [
        pytest.param(row, kind, id=f"{row[0]}-{row[1][0]:02X}-{row[2]:02X}-{kind}")
        for row in ROWS
        for kind in MODES[row[0]]
    ],
)
def test_a_mode_makes_the_cycles_of_the_table(row: tuple, kind: str) -> None:
    mode, operand, index, pointers, addressing, address, saved = row
    opcode = MODES[mode][kind]
    machine = Host((opcode, *operand), at=0x8000)
    machine.memory[address] = OLD
    for place, value in pointers.items():
        machine.memory[place] = value
    cpu = machine.cpu
    cpu.a, cpu.x, cpu.y = A, 0xEE, 0xEE
    if "X" in mode:
        cpu.x = index
    elif "Y" in mode:
        cpu.y = index
    if kind == WRITE and mode == "zero page,Y":
        cpu.x = A  # STX is the store that indexes by Y

    if kind == READ and saved:
        addressing = addressing[:-1]
    data = {
        READ: [("r", address)],
        WRITE: [("w", address)],
        MODIFY: [("r", address), ("w", address), ("w", address)],
    }[kind]
    fetches = [("r", 0x8000 + at) for at in range(1 + len(operand))]
    wanted = [*fetches, *(("r", place) for place in addressing), *data]

    assert machine.step() == len(wanted)
    assert [access[:2] for access in machine.accesses] == wanted
    if kind == WRITE:
        assert machine.memory[address] == A
    if kind == MODIFY:  # the old value is written back, then the new one
        assert [value for _way, _at, value in machine.accesses[-3:]] == [OLD, OLD, NEW]
    assert cpu.pc == 0x8000 + len(fetches)


def test_the_stack_and_the_jumps() -> None:
    def run(
        program: tuple, *, s: int = 0x80, at: int = 0x8000, memory: dict | None = None
    ) -> tuple:
        machine = Host(program, at=at)
        for place, value in (memory or {}).items():
            machine.memory[place] = value
        machine.cpu.s, machine.cpu.a, machine.cpu.p = s, 0x5C, 0x24
        machine.step()
        bus = " ".join(f"{way}{place:04X}={value:02X}" for way, place, value in machine.accesses)
        return bus, machine.cpu.pc, machine.cpu.s

    # docs/start-here.md: these add dummy reads of PC and of the stack; _control.py spells each
    # out after HM Appendix A (pp. A-10 to A-12).
    assert run((0x48, 0x11)) == ("r8000=48 r8001=11 w0180=5C", 0x8001, 0x7F)  # PHA
    assert run((0x08, 0x11)) == ("r8000=08 r8001=11 w0180=34", 0x8001, 0x7F)  # PHP: B and bit 5
    assert run((0x48, 0x11), s=0) == ("r8000=48 r8001=11 w0100=5C", 0x8001, 0xFF)  # S wraps
    pulled = {0x0180: 0x99, 0x0181: 0x20, 0x0182: 0x34, 0x0183: 0x12}
    assert run((0x68, 0x11), memory=pulled) == ("r8000=68 r8001=11 r0180=99 r0181=20", 0x8001, 0x81)
    assert run((0x68, 0x11), s=0xFF, memory={0x01FF: 0x99, 0x0100: 0x20}) == (
        "r8000=68 r8001=11 r01FF=99 r0100=20", 0x8001, 0x00,
    )  # fmt: skip
    assert run((0x20, 0x34, 0x12), at=0x80FD) == (
        "r80FD=20 r80FE=34 r0180=00 w0180=80 w017F=FF r80FF=12", 0x1234, 0x7E,
    )  # fmt: skip
    returns = {0x0181: 0xFF, 0x0182: 0x12, 0x12FF: 0x77}
    assert run((0x60, 0x11), memory=returns) == (
        "r8000=60 r8001=11 r0180=00 r0181=FF r0182=12 r12FF=77", 0x1300, 0x82,
    )  # fmt: skip
    assert run((0x60, 0x11), memory={0x0181: 0xFF, 0x0182: 0xFF})[1] == 0x0000
    assert run((0x40, 0x11), memory=pulled) == (
        "r8000=40 r8001=11 r0180=99 r0181=20 r0182=34 r0183=12", 0x1234, 0x83,
    )  # fmt: skip
    assert run((0x4C, 0x34, 0x12)) == ("r8000=4C r8001=34 r8002=12", 0x1234, 0x80)
    pointer = {0x12FF: 0x78, 0x1200: 0x56, 0x1300: 0x99}  # its high byte is on the same page
    assert run((0x6C, 0xFF, 0x12), memory=pointer) == (
        "r8000=6C r8001=FF r8002=12 r12FF=78 r1200=56", 0x5678, 0x80,
    )  # fmt: skip
    vector = {0xFFFE: 0x78, 0xFFFF: 0x56}
    assert run((0x00, 0x11), memory=vector) == (
        "r8000=00 r8001=11 w0180=80 w017F=02 w017E=34 rFFFE=78 rFFFF=56", 0x5678, 0x7D,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("at", "offset", "target", "crossing"),
    [
        (0x8000, 0x10, 0x8012, None),
        (0x8000, 0x7F, 0x8081, None),
        (0x8080, 0x80, 0x8002, None),
        (0x80F0, 0x0D, 0x80FF, None),
        (0x80F0, 0x0E, 0x8100, 0x8000),  # one byte into the next page
        (0x8000, 0xFD, 0x7FFF, 0x80FF),  # one byte into the page before
        (0x8000, 0xFE, 0x8000, None),
        (0xFFF0, 0x20, 0x0012, 0xFF12),
        (0x0000, 0x80, 0xFF82, 0x0082),
    ],
)
def test_a_taken_branch_reads_the_next_opcode_and_the_wrong_page(
    at: int, offset: int, target: int, crossing: int | None
) -> None:
    machine = Host((0xD0, offset), at=at)  # BNE
    machine.step()
    wanted = [at, at + 1, at + 2] + ([] if crossing is None else [crossing])
    assert [access[:2] for access in machine.accesses] == [("r", place) for place in wanted]
    assert machine.cpu.pc == target


@pytest.mark.parametrize(
    ("opcode", "flag", "wanted"),
    [
        (0x10, 0x80, 0), (0x30, 0x80, 1), (0x50, 0x40, 0), (0x70, 0x40, 1),
        (0x90, 0x01, 0), (0xB0, 0x01, 1), (0xD0, 0x02, 0), (0xF0, 0x02, 1),
    ],
)  # fmt: skip
def test_each_branch_looks_at_its_flag_alone(opcode: int, flag: int, wanted: int) -> None:
    for p, value in ((0x20 | flag, 1), (0xEF & ~flag, 0)):
        machine = Host((opcode, 0x10))
        machine.cpu.p = p
        assert machine.step() == (3 if value == wanted else 2)
        assert machine.cpu.pc == (0x0212 if value == wanted else 0x0202)
        assert machine.cpu.p == p


@pytest.mark.parametrize(
    ("opcode", "mask", "value"),
    [
        (0x18, 0x01, 0), (0x38, 0x01, 1), (0x58, 0x04, 0), (0x78, 0x04, 1),
        (0xB8, 0x40, 0), (0xD8, 0x08, 0), (0xF8, 0x08, 1), (0xEA, 0x00, 0),
    ],
)  # fmt: skip
def test_each_flag_instruction_moves_its_flag_alone(opcode: int, mask: int, value: int) -> None:
    for before in (0x20, 0xEF):
        machine = Host((opcode, 0x11))
        machine.cpu.p = before
        machine.step()
        assert machine.cpu.p == (before | mask if value else before & ~mask)
        assert [access[1] for access in machine.accesses] == [0x0200, 0x0201]


@pytest.mark.parametrize("pulled", [0x00, 0x10, 0x20, 0xCF, 0xFF])
def test_a_pulled_p_keeps_bit_5_and_loses_b(pulled: int) -> None:
    for opcode in (0x28, 0x40):  # PLP, RTI
        machine = Host((opcode,))
        machine.load(0x0181, (pulled, 0, 0))
        machine.cpu.s = 0x80
        machine.step()
        assert machine.cpu.p == (pulled | 0x20) & 0xEF
        assert machine.memory[0x0181] == pulled


@pytest.mark.parametrize("new", [0, 0x04])
@pytest.mark.parametrize("old", [0, 0x04])
@pytest.mark.parametrize("opcode", [0x58, 0x78, 0x28], ids=["CLI", "SEI", "PLP"])
def test_the_poll_after_cli_sei_and_plp_saw_the_old_i(opcode: int, old: int, new: int) -> None:
    if opcode != 0x28:
        new = 0 if opcode == 0x58 else 0x04
    machine = Host((opcode, 0xEA, 0xEA))
    machine.load(0x0181, (0x20 | new,))
    cpu = machine.cpu
    cpu.s, cpu.p = 0x80, 0x20 | old
    machine.step()
    assert cpu.capture_state().polled_i is bool(old)
    cpu.request_maskable_interrupt()
    machine.step()
    assert (cpu.pc == 0x0202) is bool(old)  # the next instruction ran, or the IRQ came first
    if old:  # that instruction polled the new I
        machine.step()
        assert (cpu.pc == 0x0203) is bool(new)


@pytest.mark.parametrize(("kind", "vector"), [("nmi", 0xFFFA), ("irq", 0xFFFE)])
def test_an_interrupt_entry_wraps_its_stack_and_leaves_the_return_address(
    kind: str, vector: int
) -> None:
    machine = Host((0xEA,), at=0x80FF)
    machine.load(vector, (0x34, 0x12))
    cpu = machine.cpu
    cpu.s, cpu.p = 0x01, 0xEB
    if kind == "nmi":
        cpu.request_non_maskable_interrupt()
    else:
        cpu.request_maskable_interrupt()
    machine.step()
    assert machine.accesses == [
        ("r", 0x80FF, 0xEA), ("r", 0x80FF, 0xEA), ("w", 0x0101, 0x80), ("w", 0x0100, 0xFF),
        ("w", 0x01FF, 0xEB), ("r", vector, 0x34), ("r", vector + 1, 0x12),
    ]  # fmt: skip
    assert (cpu.pc, cpu.s, cpu.p) == (0x1234, 0xFE, 0xEF)


def test_reset_reads_the_stack_and_changes_only_i_s_and_pc() -> None:
    machine = Host((0xEA,), at=0x80FF)
    machine.load(0xFFFC, (0x34, 0x12))
    cpu = machine.cpu
    cpu.a, cpu.x, cpu.y, cpu.s, cpu.p = 1, 2, 3, 0x01, 0xEB
    cpu.request_reset()
    machine.step()
    assert [access[:2] for access in machine.accesses] == [
        ("r", 0x80FF), ("r", 0x80FF), ("r", 0x0101), ("r", 0x0100), ("r", 0x01FF),
        ("r", 0xFFFC), ("r", 0xFFFD),
    ]  # fmt: skip
    assert (cpu.a, cpu.x, cpu.y, cpu.s, cpu.p, cpu.pc) == (1, 2, 3, 0xFE, 0xEF, 0x1234)
