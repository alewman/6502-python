# SPDX-License-Identifier: MIT
"""The 6502 with an on-chip I/O port: the 6510 (C64) and the 7501/8501 (Plus/4, C16).

Both are the NMOS 6502 with a bidirectional port inside the chip: the
data-direction register at $0000 and the output register at $0001. "The
internal processor architecture is identical to the Commodore Semiconductor
Group 6502" (6510DS p. 1), so every instruction, bus cycle and undocumented
opcode is :class:`~sixfiveohtwo.MOS6502`'s; what differs is the port, which
pins the package brings out, and which inputs it has. One implementation
serves both parts; a row is its pin mask and its flags.

Sources, by key: **6510DS** the Commodore Semiconductor Group 6510 data sheet
(pin configurations p. 1, I/O port pp. 7 and 10); **7501DS** the 7501
preliminary data sheet; **TSHM** the TED System Hardware Manual, section 5;
**CPUPORT** the readme of VICE-testprogs ``CPU/cpuport`` (a test collection
written against real C64s; its theory is "partially guesswork based on
observed behavior", in its own words); **c64-python** and **plus4-python**
the boards' Phase 0 documents (``docs/cpu-6510.md``, ``docs/cpu-7501.md``),
which hold the conflicts named C1, C2, U2 below.

The port is pin-shaped. The host says what the outside world drives onto the
pins (:attr:`port_input`) and reads what the CPU drives
(:attr:`port_direction`, :attr:`port_output`); what the pins are wired to (the
C64's PLA lines and datasette, the Plus/4's serial bus and cassette) is the
board's. Every port access is still a bus cycle: a read of $0000 or $0001
calls the host's ``read_byte`` and then answers from the port, and a write
updates the port and then calls the host's ``write_byte`` with the CPU's
value (c64-python cpu-6510.md, point 2: on the C64 the data bus floats on
those writes and the RAM underneath gets the VIC's byte, which only the board
knows). A board that must react to a port write (re-mapping memory) does so
in its own ``write_byte``, where the port already holds the new value.
"""

from dataclasses import dataclass
from typing import Any, ClassVar

from sixfiveohtwo.cpu import MOS6502
from sixfiveohtwo.debug import DebugSession, StepRecord
from sixfiveohtwo.frame import CPUFrame
from sixfiveohtwo.state import CPUState, _require_int

#: The port's two addresses. DOC: 6510DS p. 1 ("Output Register at Address
#: 0001 and the Data-Direction Register at Address 0000"); 7501DS p. 5 the
#: same. The C64 Programmer's Reference Guide (appendix L) and the TSHM (5.1)
#: print them the other way round (c64-python C1, plus4-python C1); the data
#: sheets, the 6508 sheet and the KERNALs' own stores agree on this order.
PORT_DIRECTION = 0x0000
PORT_OUTPUT = 0x0001

_BITS = tuple(1 << bit for bit in range(8))


@dataclass(frozen=True, slots=True)
class PortCPUState(CPUState):
    """:class:`CPUState` plus the I/O port of a ``MOS6510`` or ``MOS7501``.

    ``port_fade`` holds, for each bit, the cycles left before the charge an
    unconnected bit holds fades (0: faded, or never charged).
    """

    port_direction: int = 0
    port_output: int = 0
    port_charge: int = 0
    port_fade: tuple[int, ...] = (0,) * 8

    def __post_init__(self) -> None:
        CPUState.__post_init__(self)
        for name in ("port_direction", "port_output", "port_charge"):
            _require_int(name, getattr(self, name), 0xFF)
        fade = self.port_fade
        if isinstance(fade, list):  # as a JSON trace stores it
            fade = tuple(fade)
            object.__setattr__(self, "port_fade", fade)
        if (
            type(fade) is not tuple
            or len(fade) != 8
            or not all(type(value) is int and value >= 0 for value in fade)
        ):
            raise ValueError("port_fade must be eight non-negative integers")


class MOS6510(MOS6502):
    """The MOS 6510: an NMOS 6502 with a six-pin I/O port at $0000/$0001 (the C64's CPU).

    The register file is eight bits wide, but only P0-P5 reach pins (6510DS
    p. 1, pin configuration of the 40-pin 6510); the package has NMI, RDY and
    AEC but no SO and no SYNC pin. The C64C's 8500 is the HMOS version of the
    same part and uses this class until a difference is found (c64-python
    cpu-6510.md).

    The host's view of the port:

    - :attr:`port_input`: the levels the outside world drives on P0-P7. An
      input bit with a pin reads it; the board puts its pull-ups here (the
      C64's on P0-P2 and P4 make the port read $17 after reset: CPUPORT,
      ``initvalue``).
    - :attr:`port_direction` and :attr:`port_output`: the two registers. A pin
      is driven by the CPU where its direction bit is 1, at its output bit.
    - :attr:`port_pins`: the bits that have a pin, this row's mask.

    A bit with no pin, set as an input, reads the charge left by its last
    output value until it fades to 0 (:attr:`port_fade_cycles`).
    """

    has_so_pin = False

    #: The bits that reach a pin: P0-P5. DOC: 6510DS p. 1.
    port_pins: ClassVar[int] = 0x3F
    #: Whether the package has an NMI input. DOC: 6510DS p. 1 (pin 4).
    has_nmi_pin: ClassVar[bool] = True
    #: Cycles an unconnected bit (no pin), switched from output to input, keeps
    #: reading its last output value before it reads 0. HYPOTHESIS: CPUPORT
    #: describes the fade ("some hundred microseconds") and records one
    #: measurement, "~200000us (gpz, new C64)", in the same text (c64-python
    #: C2); this takes the measurement, at one cycle a microsecond. It varies
    #: with the chip and its temperature; a board row sets its own, and
    #: CPUPORT's ``delaytime`` program run on a real machine would settle it.
    port_fade_cycles: int = 200_000

    def __init__(self, read_byte: Any, write_byte: Any) -> None:
        super().__init__(read_byte, write_byte)
        self.port_input = 0
        self._init_port()

    def _init_port(self) -> None:
        # Both registers are 0 at power-on and after reset: every bit an
        # input. DOC: CPUPORT, ``initvalue`` ("DDR and DATA are both
        # initialized to 0 on powerup/reset"). The charge of unconnected bits
        # cleared too: HYPOTHESIS (nothing read says what a reset does to it).
        self._port_direction = 0
        self._port_output = 0
        self._port_charge = 0
        # The CPU's own cycles, counted at the bus: the clock the fade runs on.
        # Cycles a host stalls with RDY (note_stall) are not counted.
        self._port_clock = 0
        self._port_fade_at = [0] * 8

    # -- the bus, with the port in front of it ---------------------------

    @property
    def read_byte(self) -> Any:
        """The host's ``read_byte(address)``, as passed in or last assigned."""
        return self._host_read_byte

    @read_byte.setter
    def read_byte(self, read_byte: Any) -> None:
        self._host_read_byte = read_byte
        CPUFrame.read_byte.fset(self, self._port_read)

    @property
    def write_byte(self) -> Any:
        """The host's ``write_byte(address, value)``, as passed in or last assigned."""
        return self._host_write_byte

    @write_byte.setter
    def write_byte(self, write_byte: Any) -> None:
        self._host_write_byte = write_byte
        CPUFrame.write_byte.fset(self, self._port_write)

    def _port_read(self, address: int) -> int:
        self._port_clock += 1
        value = self._host_read_byte(address)  # the cycle happens on the bus
        if address > PORT_OUTPUT:
            return value
        if address == PORT_DIRECTION:
            # All eight bits are implemented, pins or not. DOC: CPUPORT (a).
            return self._port_direction
        return self.port_value

    def _port_write(self, address: int, value: int) -> None:
        self._port_clock += 1
        if address == PORT_DIRECTION:
            self._set_direction(value)
        elif address == PORT_OUTPUT:
            # All eight bits latch; a bit set as an input keeps its charge.
            # DOC: CPUPORT (b) and its test1 ("charged only when the bit is in
            # output mode").
            self._port_output = value
        self._host_write_byte(address, value)

    def _set_direction(self, value: int) -> None:
        # An unconnected bit switched from output to input takes the charge of
        # the value it drove, which then fades. DOC: CPUPORT (b), a "floating
        # pin that behaves similar to a capacitor"; HYPOTHESIS beyond that.
        released = self._port_direction & ~value & ~self.port_pins & 0xFF
        if released:
            deadline = self._port_clock + self.port_fade_cycles
            for bit, mask in enumerate(_BITS):
                if released & mask:
                    self._port_charge = (self._port_charge & ~mask) | (self._port_output & mask)
                    self._port_fade_at[bit] = deadline
        self._port_direction = value

    # -- the host's view of the port ---------------------------------------

    @property
    def port_direction(self) -> int:
        """The data-direction register ($0000): 1 = output, 0 = input."""
        return self._port_direction

    @property
    def port_output(self) -> int:
        """The output register ($0001) as last written, all eight bits."""
        return self._port_output

    @property
    def port_value(self) -> int:
        """What a read of $0001 returns now, without making a bus cycle.

        An output bit reads its output register bit (DOC: CPUPORT (b), "any
        value written to it can be read back"); an input bit with a pin reads
        :attr:`port_input` (DOC: 6510DS p. 10, inputs let peripherals "change
        the contents of address 0001"); an input bit with no pin reads its
        charge until it fades.
        """
        direction = self._port_direction
        value = (self._port_output & direction) | (self.port_input & self.port_pins & ~direction)
        floating = ~direction & ~self.port_pins & 0xFF
        charge = self._port_charge & floating
        if charge:
            clock = self._port_clock
            for bit, mask in enumerate(_BITS):
                if charge & mask and clock >= self._port_fade_at[bit]:
                    charge &= ~mask
                    self._port_charge &= ~mask
            value |= charge
        return value

    # -- reset, NMI, state -------------------------------------------------

    def _accept_reset(self) -> int:
        self._init_port_registers()
        return super()._accept_reset()

    def _init_port_registers(self) -> None:
        clock = self._port_clock
        self._init_port()
        self._port_clock = clock

    def request_non_maskable_interrupt(self) -> None:
        """Latch an NMI edge, on a part whose package has the input."""
        if not self.has_nmi_pin:
            raise TypeError(f"{type(self).__name__} has no NMI pin")
        super().request_non_maskable_interrupt()

    def capture_state(self) -> PortCPUState:  # type: ignore[override]
        """Return the CPU's state and its port's, without touching the host."""
        clock = self._port_clock
        fade = tuple(
            max(0, self._port_fade_at[bit] - clock) if self._port_charge & mask else 0
            for bit, mask in enumerate(_BITS)
        )
        return PortCPUState(
            a=self.a,
            x=self.x,
            y=self.y,
            s=self.s,
            pc=self.pc,
            p=self.p,
            **self._poll_fields(),
            port_direction=self._port_direction,
            port_output=self._port_output,
            port_charge=self._port_charge,
            port_fade=fade,
        )

    def restore_state(self, state: PortCPUState) -> None:  # type: ignore[override]
        """Restore a captured state, port included, without touching the host."""
        if type(state) is not PortCPUState:
            raise TypeError("state must be a PortCPUState")
        base = CPUState(**{name: getattr(state, name) for name in CPUState.__dataclass_fields__})
        super().restore_state(base)
        self._port_direction = state.port_direction
        self._port_output = state.port_output
        self._port_charge = state.port_charge
        clock = self._port_clock
        self._port_fade_at = [clock + remaining for remaining in state.port_fade]


class MOS7501(MOS6510):
    """The MOS 7501: the 6510's port with seven pins and no NMI (the Plus/4 and C16 CPU).

    "An HMOS version of the 6502 family or more specifically the 6510"
    (TSHM 5.1). Its port has pins P0-P4, P6 and P7 and no P5 (TSHM 5.2; the
    7501DS's "7-Bit Bi-Directional I/O Port"), and its package has no NMI, no
    SO and no SYNC (TSHM 5.2). What P5 reads is not documented anywhere read
    (plus4-python U2); it is modelled as the 6510's unconnected bits are, with
    the same fade: HYPOTHESIS.
    """

    #: P0-P4, P6, P7. DOC: TSHM 5.2 pinout (plus4-python cpu-7501.md).
    port_pins: ClassVar[int] = 0xDF
    #: No NMI pin. DOC: TSHM 5.2.
    has_nmi_pin: ClassVar[bool] = False


class MOS8501(MOS7501):
    """The MOS 8501, the 7501 in HMOS-II: no difference is known (plus4-python U3)."""


@dataclass(frozen=True, slots=True)
class PortStepRecord(StepRecord):
    """A debugger step record whose states are :class:`PortCPUState` values."""

    state_type: ClassVar[type] = PortCPUState


class PortDebugSession(DebugSession):
    """The debugger for ``MOS6510`` and ``MOS7501``: its records carry the port."""

    record_type = PortStepRecord


__all__ = [
    "MOS6510",
    "MOS7501",
    "MOS8501",
    "PORT_DIRECTION",
    "PORT_OUTPUT",
    "PortCPUState",
    "PortDebugSession",
    "PortStepRecord",
]
