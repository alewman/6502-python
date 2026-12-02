# SPDX-License-Identifier: MIT
"""MOS6510, MOS7501 and MOS8501: the 6502 with an on-chip I/O port.

The port's registers and pins are the data sheets' (6510DS, 7501DS, TSHM);
reset values and the unconnected bits' charge are CPUPORT's (the readme of
VICE-testprogs ``CPU/cpuport``, a test collection written against real
C64s); src/sixfiveohtwo/variants.py tags each rule.
"""

import io

import pytest

from sixfiveohtwo import (
    FLAG_V,
    MOS6502,
    MOS6510,
    MOS7501,
    MOS8501,
    PortCPUState,
    PortDebugSession,
    PortStepRecord,
    read_trace,
    write_trace,
)
from tests.conftest import Host
from tests.single_step import FETCH_HINT, corpus_present, load_cases, run_case


class PortHost(Host):
    """The shared RAM host with a port CPU in place of the MOS6502."""

    def __init__(self, program=(), *, at=0x0200, cpu_class=MOS6510):
        super().__init__(program, at=at)
        self.cpu = cpu_class(self.read_byte, self.write_byte)
        self.cpu.pc = at


ROWS = [MOS6510, MOS7501, MOS8501]


# -- the registers and the bus -------------------------------------------


@pytest.mark.parametrize("cpu_class", ROWS)
def test_reads_of_the_port_make_a_bus_cycle_and_return_the_port(cpu_class) -> None:
    # LDA $00; LDX $01. RAM under the port holds $AA/$55: the bus sees the
    # cycles, the CPU gets the registers (all inputs after power-on).
    host = PortHost([0xA5, 0x00, 0xA6, 0x01], cpu_class=cpu_class)
    host.memory[0:2] = b"\xaa\x55"
    host.cpu.port_input = 0x17
    host.step()
    assert host.accesses[-1] == ("r", 0x0000, 0xAA)
    assert host.cpu.a == 0x00  # DDR: all inputs
    host.step()
    assert host.accesses[-1] == ("r", 0x0001, 0x55)
    assert host.cpu.x == 0x17 & cpu_class.port_pins


@pytest.mark.parametrize("cpu_class", ROWS)
def test_writes_reach_the_port_first_and_then_the_bus(cpu_class) -> None:
    seen = []

    class Watching(PortHost):
        def write_byte(self, address: int, value: int) -> None:
            seen.append((address, value, self.cpu.port_direction, self.cpu.port_output))
            super().write_byte(address, value)

    # The C64 KERNAL's port set-up: LDA #$E7; STA $01; LDA #$2F; STA $00.
    host = Watching([0xA9, 0xE7, 0x85, 0x01, 0xA9, 0x2F, 0x85, 0x00], cpu_class=cpu_class)
    for _ in range(4):
        host.step()
    assert seen == [(0x0001, 0xE7, 0x00, 0xE7), (0x0000, 0x2F, 0x2F, 0xE7)]
    assert host.memory[0:2] == b"\x2f\xe7"  # what RAM gets is the board's call


def test_the_c64_power_on_port() -> None:
    # CPUPORT initvalue: DDR $00; DATA $17 with the C64's pull-ups on P0-P2
    # and P4; after DDR = $FF, DATA $00.
    host = PortHost([0xA5, 0x00, 0xA5, 0x01, 0xA9, 0xFF, 0x85, 0x00, 0xA5, 0x01])
    host.cpu.port_input = 0x17
    values = []
    for opcode_steps in (1, 1, 2, 1):
        for _ in range(opcode_steps):
            host.step()
        values.append(host.cpu.a)
    assert values == [0x00, 0x17, 0xFF, 0x00]


def test_the_kernal_configuration_reads_back() -> None:
    host = PortHost([0xA9, 0xE7, 0x85, 0x01, 0xA9, 0x2F, 0x85, 0x00, 0xA5, 0x01])
    host.cpu.port_input = 0x17  # P4 (cassette sense) pulled up: no key down
    for _ in range(5):
        host.step()
    # Outputs P0-P3, P5 at the output register's bits; P4 the input; P6-P7
    # inputs with no pin and no charge.
    assert host.cpu.a == (0xE7 & 0x2F) | (0x17 & 0x10)


def test_the_direction_register_keeps_all_eight_bits() -> None:
    host = PortHost([0xA9, 0xC5, 0x85, 0x00, 0xA5, 0x00])
    for _ in range(3):
        host.step()
    assert host.cpu.a == 0xC5  # CPUPORT (a)


def test_only_the_rows_pins_read_the_outside() -> None:
    c64 = PortHost([0xA5, 0x01])
    c64.cpu.port_input = 0xFF
    c64.step()
    assert c64.cpu.a == 0x3F  # P6, P7: no pin
    plus4 = PortHost([0xA5, 0x01], cpu_class=MOS7501)
    plus4.cpu.port_input = 0xFF
    plus4.step()
    assert plus4.cpu.a == 0xDF  # P5: no pin


@pytest.mark.parametrize("cpu_class", ROWS)
def test_output_bits_read_the_output_register(cpu_class) -> None:
    host = PortHost([0xA9, 0xFF, 0x85, 0x00, 0xA9, 0xA5, 0x85, 0x01, 0xA5, 0x01])
    host.cpu.port_input = 0x5A  # ignored where the CPU drives
    for _ in range(5):
        host.step()
    assert host.cpu.a == 0xA5


def test_reset_clears_both_registers() -> None:
    host = PortHost([0xA9, 0xFF, 0x85, 0x00, 0x85, 0x01])
    host.memory[0xFFFC:0x10000] = b"\x00\x02"
    for _ in range(3):
        host.step()
    assert (host.cpu.port_direction, host.cpu.port_output) == (0xFF, 0xFF)
    host.cpu.request_reset()
    host.step()
    assert (host.cpu.port_direction, host.cpu.port_output) == (0, 0)


# -- the unconnected bits' charge (HYPOTHESIS: CPUPORT's theory) --------------


def _charged(cpu_class=MOS6510, fade=10) -> PortHost:
    # DDR = $C0 | $20, DATA = $E0, then DDR = $00: P6, P7 (and the 7501's P5)
    # float holding 1.
    host = PortHost(
        [0xA9, 0xE0, 0x85, 0x01, 0x85, 0x00, 0xA9, 0x00, 0x85, 0x00] + [0xEA] * 40 + [0xA5, 0x01],
        cpu_class=cpu_class,
    )
    host.cpu.port_fade_cycles = fade
    for _ in range(5):
        host.step()
    return host


def test_an_unconnected_bit_holds_its_last_output_until_it_fades() -> None:
    host = _charged(fade=10)
    assert host.cpu.port_value == 0xC0
    for _ in range(4):  # 8 cycles since the release: still held
        host.step()
    assert host.cpu.port_value == 0xC0
    host.step()  # 10 cycles: faded
    assert host.cpu.port_value == 0x00


def test_the_7501s_missing_p5_floats_like_the_6510s_p6_and_p7() -> None:
    host = _charged(MOS7501, fade=10)
    assert host.cpu.port_value == 0x20  # P6, P7 have pins on the 7501
    for _ in range(5):
        host.step()
    assert host.cpu.port_value == 0x00


def test_writing_data_while_an_input_does_not_charge() -> None:
    # CPUPORT test1: charged only in output mode.
    host = PortHost([0xA9, 0xFF, 0x85, 0x01, 0xA5, 0x01])
    for _ in range(3):
        host.step()
    assert host.cpu.a == 0x00


def test_charge_and_fade_survive_capture_and_restore() -> None:
    host = _charged(fade=10)
    host.step()  # 2 cycles of the 10
    state = host.cpu.capture_state()
    assert isinstance(state, PortCPUState)
    assert state.port_charge == 0xC0
    assert state.port_fade[6:] == (8, 8)
    other = PortHost()
    other.cpu.restore_state(state)
    assert other.cpu.port_value == 0xC0
    assert other.cpu.capture_state() == state
    with pytest.raises(TypeError):
        other.cpu.restore_state(MOS6502(bytearray(0x10000).__getitem__, print).capture_state())


# -- the inputs each package has ---------------------------------------------


@pytest.mark.parametrize("cpu_class", ROWS)
def test_no_so_pin(cpu_class) -> None:
    host = PortHost(cpu_class=cpu_class)
    with pytest.raises(TypeError, match="no SO pin"):
        host.cpu.set_overflow()
    assert not host.cpu.p & FLAG_V


def test_the_6510_has_nmi_and_the_7501_does_not() -> None:
    host = PortHost([0xEA])
    host.memory[0xFFFA:0xFFFC] = b"\x00\x03"
    host.cpu.request_non_maskable_interrupt()
    assert host.step() == 7
    assert host.cpu.pc == 0x0300
    for cpu_class in (MOS7501, MOS8501):
        with pytest.raises(TypeError, match="no NMI pin"):
            PortHost(cpu_class=cpu_class).cpu.request_non_maskable_interrupt()


def test_sync_is_still_the_cores() -> None:
    # No SYNC pin on these packages, but the attribute is the core's.
    host = PortHost([0xEA])
    seen = []
    original = host.cpu.read_byte
    host.cpu.read_byte = lambda address: (seen.append(host.cpu.sync), original(address))[1]
    host.step()
    assert seen == [True, False]


# -- the 6502 underneath ---------------------------------------------------------


def test_the_debugger_wraps_the_hosts_callables() -> None:
    host = PortHost([0xA5, 0x01, 0xEA])
    host.cpu.port_input = 0x17
    session = PortDebugSession(host.cpu, track_accesses=True)
    record = session.step()
    assert isinstance(record, PortStepRecord)
    assert record.accesses == (("r", 0x0200, 0xA5), ("r", 0x0201, 0x01), ("r", 0x0001, 0x00))
    assert host.cpu.a == 0x17  # the CPU still read the port
    stream = io.StringIO()
    write_trace([record, session.step()], stream)
    stream.seek(0)
    assert next(read_trace(stream, record_type=PortStepRecord)) == record
    session.close()
    assert host.cpu.read_byte == host.read_byte


@pytest.mark.skipif(not corpus_present(), reason=FETCH_HINT)
def test_the_6510_makes_the_6502s_bus_cycles() -> None:
    # A sample of SingleStepTests "6502" (20 cases of every opcode) on the
    # 6510, every case that leaves $0000 and $0001 alone: registers, RAM and
    # every bus cycle as the 6502's.
    checked = 0
    for opcode in range(256):
        for case in load_cases(opcode, limit=20):
            touched = {address for address, _, _ in case["cycles"]}
            touched |= {address for address, _ in case["initial"]["ram"]}
            if touched & {0x0000, 0x0001}:
                continue
            assert run_case(case, MOS6510) == []
            checked += 1
    assert checked > 4500
