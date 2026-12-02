# SPDX-License-Identifier: MIT
"""The SO input and the SYNC output of the NMOS rows.

SO: "This pin sets the overflow flag on a negative transition from TTL one to
TTL zero" (HM section 1.4.2.4). SYNC: high "during phase one of an OP CODE
fetch" and "for the remainder of that cycle" (HM section 1.4.2.3). The cycle
each edge counts in, and SYNC around interrupt entry, reset and JAM, are
perfect6502's (DIE: the visual6502 netlist, MIT, 09fc542, run as a closed box
by scripts/perfect6502_so.c and scripts/perfect6502_sync.c; the tables are in
docs/validation.md, "SO and SYNC against perfect6502").
"""

import pytest

from sixfiveohtwo import FLAG_V, MOS6502, RP2A03
from tests.conftest import Host


class EdgeHost(Host):
    """A RAM host that pulls SO low inside the callback of one chosen cycle.

    ``edge_at`` counts bus accesses from the next one (0) on; ``syncs``
    records ``cpu.sync`` as each callback saw it.
    """

    def __init__(self, program=(), *, at=0x0200, cpu_class=MOS6502):
        super().__init__(program, at=at)
        if cpu_class is not MOS6502:
            self.cpu = cpu_class(self.read_byte, self.write_byte)
            self.cpu.pc = at
        self.edge_at: int | None = None
        self.irq_at: int | None = None
        self.count = 0
        self.syncs: list[bool] = []

    def _cycle(self) -> None:
        self.syncs.append(self.cpu.sync)
        if self.count == self.edge_at:
            self.cpu.set_overflow()
        if self.count == self.irq_at:
            self.cpu.request_maskable_interrupt()
        self.count += 1

    def read_byte(self, address: int) -> int:
        self._cycle()
        return super().read_byte(address)

    def write_byte(self, address: int, value: int) -> None:
        self._cycle()
        super().write_byte(address, value)


# -- SYNC ----------------------------------------------------------------


def test_sync_is_high_in_exactly_the_opcode_fetch() -> None:
    # LDA $1234; BEQ +2 (taken, same page); JSR $0300: 4, 3 and 6 cycles.
    host = EdgeHost([0xAD, 0x34, 0x12, 0xF0, 0x02, 0xEA, 0xEA, 0x20, 0x00, 0x03])
    host.cpu.p |= 0x02  # Z set: the branch is taken
    for cycles in (4, 3, 6):
        host.syncs.clear()
        assert host.cpu.step() == cycles
        assert host.syncs == [True] + [False] * (cycles - 1)
        assert host.cpu.sync is False  # between steps


@pytest.mark.parametrize("kind", ["irq", "nmi"])
def test_sync_is_high_in_the_first_cycle_of_an_interrupt_entry(kind: str) -> None:
    # DIE: perfect6502's NMI entry (the dropped fetch at the return address
    # has SYNC high, the second read of it does not).
    host = EdgeHost([0xEA])
    host.cpu.p &= ~0x04
    if kind == "irq":
        host.cpu.request_maskable_interrupt()
    else:
        host.cpu.request_non_maskable_interrupt()
    assert host.cpu.step() == 7
    assert host.syncs == [True] + [False] * 6


def test_sync_is_high_in_the_first_cycle_of_reset() -> None:
    # DIE: perfect6502 after its power-on reset (the first of the seven).
    host = EdgeHost()
    host.cpu.request_reset()
    assert host.cpu.step() == 7
    assert host.syncs == [True] + [False] * 6


def test_sync_stays_low_while_jam_has_stopped_the_cpu() -> None:
    host = EdgeHost([0x02])  # JAM
    host.cpu.step()
    host.syncs.clear()
    for _ in range(4):
        assert host.cpu.step() == 1
    assert host.syncs == [False] * 4


def test_sync_reaches_a_replaced_bus_callable() -> None:
    # The debugger replaces the callables; the attribute is the CPU's.
    host = Host([0xEA])
    seen = []
    original = host.cpu.read_byte

    def watching(address: int) -> int:
        seen.append(host.cpu.sync)
        return original(address)

    host.cpu.read_byte = watching
    host.cpu.step()
    assert seen == [True, False]


# -- SO: the repro the boards asked for ------------------------------------


def test_a_falling_so_edge_sets_v() -> None:
    # vic20-python's and c64-python's repro: V clear, an SO edge, V set.
    host = Host([0xEA, 0xEA])
    host.cpu.p &= ~FLAG_V
    host.step()
    host.cpu.set_overflow()
    assert host.cpu.p & FLAG_V
    host.step()
    assert host.cpu.p & FLAG_V  # V stays until something clears it


def test_the_1541_byte_ready_loop() -> None:
    # BVC * ; CLV: the drive's wait for "byte ready" (SO), then clearing it.
    host = EdgeHost([0x50, 0xFE, 0xB8, 0xEA])
    host.cpu.p &= ~FLAG_V
    for _ in range(3):
        assert host.cpu.step() == 3  # taken back to itself
        assert host.cpu.pc == 0x0200
    host.cpu.set_overflow()  # between steps: counts in the next fetch
    assert host.cpu.step() == 2  # falls through
    assert host.cpu.pc == 0x0202
    host.cpu.step()  # CLV
    assert not host.cpu.p & FLAG_V


# -- SO: every V reader and writer against perfect6502 ----------------------

# perfect6502 (scripts/perfect6502_so.c): X at $0210 after LDA #0, CLV and
# NOPs; SO pulled low in cycle n of X (n = 0 is X's opcode fetch; both
# half-cycles of a cycle agree). V after X and the NOPs after it, per n.
DIE_V_AFTER = {
    "NOP": ([0xEA], [1, 1, 1, 1, 1, 1, 1]),
    "INC $20": ([0xE6, 0x20], [1, 1, 1, 1, 1, 1, 1]),
    "CLV": ([0xB8], [0, 0, 0, 1, 1, 1, 1]),
    "ADC #0": ([0x69, 0x00], [0, 0, 0, 1, 1, 1, 1]),
    "SBC #0": ([0xE9, 0x00], [0, 0, 0, 1, 1, 1, 1]),
    "USBC #0": ([0xEB, 0x00], [0, 0, 0, 1, 1, 1, 1]),
    "ARR #0": ([0x6B, 0x00], [0, 0, 0, 1, 1, 1, 1]),
    "BIT $0300": ([0x2C, 0x00, 0x03], [0, 0, 0, 0, 1, 1, 1]),
    "PLP": ([0x28], [0, 0, 0, 0, 1, 1, 1]),
    "RTI": ([0x40], [0, 0, 0, 0, 1, 1, 1]),
    "RRA $20": ([0x67, 0x20], [0, 0, 0, 0, 0, 0, 1]),
    "ISC $20": ([0xE7, 0x20], [0, 0, 0, 0, 0, 0, 1]),
}
# Decimal mode, perfect6502 the same: ADC, SBC and ARR with D set.
DIE_V_AFTER_DECIMAL = {
    "ADC #0": ([0x69, 0x00], [0, 0, 0, 1]),
    "SBC #0": ([0xE9, 0x00], [0, 0, 0, 1]),
    "ARR #0": ([0x6B, 0x00], [0, 0, 0, 1]),
}


def _die_host(program: list[int], edge_at: int, decimal: bool) -> EdgeHost:
    host = EdgeHost([0xEA], at=0x020F)
    host.load(0x0210, program)
    host.load(0x0210 + len(program), [0xEA] * 0x20)
    host.memory[0x20] = 0xEA  # the RMW operand: as the harness's memory
    host.load(0x01BE, [0x00, 0x17, 0x02])  # PLP pulls 0; RTI returns to $0217
    cpu = host.cpu
    cpu.a, cpu.s = 0, 0xBD
    cpu.p = 0x24 | (0x08 if decimal else 0)  # V and C clear
    cpu.step()  # a NOP before X: nothing late is pending
    host.count = 0
    host.edge_at = edge_at
    return host


@pytest.mark.parametrize(
    ("name", "edge_at", "expected"),
    [(name, n, v) for name, (_, row) in DIE_V_AFTER.items() for n, v in enumerate(row)],
)
def test_so_edge_against_perfect6502(name: str, edge_at: int, expected: int) -> None:
    host = _die_host(DIE_V_AFTER[name][0], edge_at, decimal=False)
    while host.count <= edge_at + 1:
        host.cpu.step()
    assert bool(host.cpu.p & FLAG_V) == bool(expected)


@pytest.mark.parametrize(
    ("name", "edge_at", "expected"),
    [(name, n, v) for name, (_, row) in DIE_V_AFTER_DECIMAL.items() for n, v in enumerate(row)],
)
def test_so_edge_against_perfect6502_in_decimal_mode(name, edge_at, expected) -> None:
    host = _die_host(DIE_V_AFTER_DECIMAL[name][0], edge_at, decimal=True)
    while host.count <= edge_at + 1:
        host.cpu.step()
    assert bool(host.cpu.p & FLAG_V) == bool(expected)


@pytest.mark.parametrize(("edge_at", "taken"), [(0, True), (1, False), (2, False)])
def test_bvs_sees_an_edge_by_the_end_of_its_opcode_fetch(edge_at: int, taken: bool) -> None:
    # perfect6502: BVS +$1E taken for an edge in cycle 0, not in cycle 1 or later.
    host = _die_host([0x70, 0x1E], edge_at, decimal=False)
    host.cpu.step()
    assert (host.cpu.pc == 0x0230) == taken


@pytest.mark.parametrize(("edge_at", "taken"), [(0, False), (1, True)])
def test_bvc_sees_an_edge_by_the_end_of_its_opcode_fetch(edge_at: int, taken: bool) -> None:
    host = _die_host([0x50, 0x1E], edge_at, decimal=False)
    host.cpu.step()
    assert (host.cpu.pc == 0x0230) == taken


@pytest.mark.parametrize(("edge_at", "pushed_v"), [(0, 1), (1, 1), (2, 0)])
def test_php_pushes_an_edge_by_the_end_of_its_second_cycle(edge_at: int, pushed_v: int) -> None:
    # perfect6502: the pushed byte has V for an edge in cycle 0 or 1, not 2
    # (the push); V is set afterwards either way.
    host = _die_host([0x08], edge_at, decimal=False)
    host.cpu.step()
    assert bool(host.memory[0x01BD] & FLAG_V) == bool(pushed_v)
    assert host.cpu.p & FLAG_V


@pytest.mark.parametrize(("edge_at", "pushed_v"), [(0, 1), (1, 1), (2, 1), (3, 1), (4, 0)])
def test_brk_pushes_an_edge_by_the_end_of_its_pcl_push(edge_at: int, pushed_v: int) -> None:
    # perfect6502: BRK takes P as its P push (cycle 4) starts.
    host = _die_host([0x00, 0x00], edge_at, decimal=False)
    host.cpu.step()
    assert bool(host.memory[0x01BB] & FLAG_V) == bool(pushed_v)
    assert host.cpu.p & FLAG_V


@pytest.mark.parametrize(
    ("edge_at", "pushed_v", "handler_v"),
    [(0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 1, 1), (4, 1, 1), (5, 1, 1), (6, 0, 1)],
)
def test_so_edge_around_an_irq_taken_after_adc(edge_at, pushed_v, handler_v) -> None:
    # perfect6502: an IRQ taken right after ADC #0. Cycle 2 is the entry's
    # first (SYNC high): ADC's late V write lands there and the edge is lost.
    host = _die_host([0x69, 0x00], edge_at, decimal=False)
    host.memory[0xFFFE:0x10000] = bytes((0x00, 0x04))
    host.load(0x0400, [0xEA, 0xEA])
    host.cpu.p &= ~0x04  # I clear (the harness ran CLI)
    host.irq_at = 0  # IRQ falls during ADC's fetch: its poll sees it
    assert host.cpu.step() == 2  # ADC: the IRQ waited behind it
    assert host.cpu.step() == 7  # the entry
    assert bool(host.memory[0x01BB] & FLAG_V) == bool(pushed_v)
    host.cpu.clear_maskable_interrupt()
    host.cpu.step()  # the handler's first instruction (a NOP)
    assert bool(host.cpu.p & FLAG_V) == bool(handler_v)


def test_an_edge_between_steps_after_a_late_writer_is_lost() -> None:
    host = Host([0x69, 0x00, 0xEA])  # ADC #0; NOP
    host.cpu.p &= ~FLAG_V
    host.step()
    host.cpu.set_overflow()  # counts in the NOP's fetch: ADC's V write wins
    assert not host.cpu.p & FLAG_V
    host.step()
    host.cpu.set_overflow()  # after the NOP: set
    assert host.cpu.p & FLAG_V


def test_so_does_not_touch_the_bus() -> None:
    host = Host([0xEA])
    host.cpu.set_overflow()
    assert host.accesses == []


def test_rp2a03_keeps_the_input() -> None:
    # The RP2A03 package's pins are the NES's business; the core keeps the
    # input so a host that wires nothing to it sees no change.
    cpu = RP2A03(bytearray(0x10000).__getitem__, lambda a, v: None)
    cpu.p &= ~FLAG_V
    cpu.set_overflow()
    assert cpu.p & FLAG_V
