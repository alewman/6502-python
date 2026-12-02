"""Public NMOS 6502 CPU class.

The host owns memory and every device: it passes ``read_byte(address)`` and
``write_byte(address, value)`` in, calls :meth:`MOS6502.step`, and adds the
returned cycle count to its own clock. See docs/start-here.md, "The embedding
contract".
"""

from sixfiveohtwo._alu import ALUMixin
from sixfiveohtwo._control import ControlMixin
from sixfiveohtwo._core import (
    STACK,
    B,
    C,
    CoreMixin,
    D,
    I,
    N,
    ReadByte,
    U,
    V,
    WriteByte,
    Z,
)
from sixfiveohtwo._dispatch import Entry, build_table
from sixfiveohtwo._loads import LoadMixin
from sixfiveohtwo._shifts import ShiftMixin
from sixfiveohtwo._undocumented import UndocumentedMixin
from sixfiveohtwo.frame import CPUFrame
from sixfiveohtwo.state import CPUState

FLAG_N, FLAG_V, FLAG_U, FLAG_B, FLAG_D, FLAG_I, FLAG_Z, FLAG_C = N, V, U, B, D, I, Z, C


class MOS6502(
    ALUMixin,
    LoadMixin,
    ShiftMixin,
    ControlMixin,
    UndocumentedMixin,
    CoreMixin,
    CPUFrame,
):
    """An NMOS 6502 instruction core whose memory is two callables supplied by a host.

    ``read_byte(address)`` and ``write_byte(address, value)`` are the bus.
    The core always passes a 16-bit address and an 8-bit value, so a flat
    host is two arguments::

        memory = bytearray(0x10000)
        cpu = MOS6502(memory.__getitem__, memory.__setitem__)

    Every cycle is a bus access, so ``step()`` calls the bus once per cycle it
    returns, dummy reads and read-modify-write dummy writes included, in the
    chip's order. Memory-mapped devices therefore see what they would see on
    a board.

    Registers are plain attributes: ``a``, ``x``, ``y``, ``s`` (8-bit), ``pc``
    (16-bit) and ``p``, which keeps bit 5 set and B clear. The two bus
    callables are attributes too and may be replaced later (the debugger's
    access tracking does exactly that); the core keeps sampling the
    interrupt requests at each access of the replacement. A new CPU has
    zeroed registers and I set; :meth:`request_reset` runs the chip's start
    sequence.

    The bus, the interrupt requests, their poll and ``step()``'s skeleton
    are :class:`~sixfiveohtwo.frame.CPUFrame`'s; this class is the NMOS
    instruction set and sequences on top of it.
    """

    _table: list[Entry]

    #: The chip-dependent constant ANE ($8B) and LXA ($AB) OR into A before
    #: their AND: (A OR CONST) AND X AND #imm, and (A OR CONST) AND #imm (NMS
    #: pp. 60-64). It varies between chips and with temperature; $EE is the
    #: value SingleStepTests records. A host modelling a particular console
    #: sets the instance's attributes (docs/undocumented-behavior.md).
    ane_constant = 0xEE
    lxa_constant = 0xEE

    #: Set by a host whose bus callback stretched the current read cycle with
    #: RDY low (a DMA), cleared by it on the next read that is not. SHA, SHX,
    #: SHY and TAS look at it on their write: after a stretched cycle N the
    #: value is stored without its AND (H + 1), so SHY becomes a true STY; the
    #: page-crossing address is unchanged (NMS p. 48, table). The core has no
    #: RDY input, so it never sets this itself (docs/undocumented-behavior.md).
    dma_stalled = False

    def __init__(self, read_byte: ReadByte, write_byte: WriteByte) -> None:
        super().__init__(read_byte, write_byte)
        self._init_core()
        cls = type(self)
        if "_table" not in cls.__dict__:
            cls._table = build_table(cls)

    def _execute(self) -> int:
        pc = self.pc
        # SYNC is high for exactly the opcode fetch (DOC: HM section 1.4.2.3;
        # DIE: perfect6502, docs/validation.md).
        self.sync = True
        opcode = self._read(pc)
        self.sync = False
        self._v_late = False  # the last instruction's late V write is done
        self.pc = (pc + 1) & 0xFFFF
        handler, mode, cycles = self._table[opcode]
        if mode is None:
            handler(self)
        else:
            handler(self, mode(self))
        extra = self._extra
        if extra:
            self._extra = 0
            return cycles + extra
        return cycles

    def _halted(self) -> int:
        # JAM has stopped the processor: it reads $FFFF every cycle until reset.
        # SYNC stays low (DIE: perfect6502, docs/validation.md).
        self._read(0xFFFF)
        return 1

    # -- the SO input ----------------------------------------------------

    #: Whether the package has an SO pin. The 40-pin MCS6502 does (HM section
    #: 1.4.2.4); a variant whose package leaves it out (``MOS6510``,
    #: ``MOS7501``) says False, and :meth:`set_overflow` refuses.
    has_so_pin = True

    def set_overflow(self) -> None:
        """A falling edge on SO, the Set Overflow input: set V.

        "This pin sets the overflow flag on a negative transition from TTL one
        to TTL zero" (HM section 1.4.2.4); the arithmetic still writes V too.
        Call it from inside the bus callback of the cycle in which the edge
        falls, or between steps for an edge that falls before the next opcode
        fetch is over (it counts as falling in that fetch). V is set at once,
        so the rest of the instruction sees it, with one exception: ADC, SBC,
        USBC, ARR, RRA, ISC and CLV write V in the cycle after their last (the
        next opcode fetch, or an interrupt entry's first cycle), and an edge
        in that cycle is lost under their result. Every other instruction
        writes V in its own cycles, which the order of the Python already
        gives: an edge before the write is overwritten, one after it stays.
        DIE: perfect6502 (MIT, 09fc542) run as a closed box, every V-reading
        and V-writing instruction against an edge in each half-cycle
        (docs/validation.md, "SO and SYNC against perfect6502").

        The 1541 disk drive wires "byte ready" here and waits with
        ``BVC *``: a branch sees an edge that falls by the end of its opcode
        fetch, not one in its operand fetch (DIE, as above).
        """
        if not self.has_so_pin:
            raise TypeError(f"{type(self).__name__} has no SO pin")
        if not self._v_late:
            self.p |= V

    # -- state -----------------------------------------------------------

    def capture_state(self) -> CPUState:
        """Return an immutable snapshot of all CPU-owned state.

        No host reads, no side effects. Memory and devices are the host's and
        are not included (docs/cpu-state.md).
        """
        return CPUState(
            a=self.a,
            x=self.x,
            y=self.y,
            s=self.s,
            pc=self.pc,
            p=self.p,
            **self._poll_fields(),
        )

    def restore_state(self, state: CPUState) -> None:
        """Restore a captured CPU state without touching the host.

        Restoring the processor alone does not restore memory or devices.
        """
        if type(state) is not CPUState:
            raise TypeError("state must be a CPUState")
        self.a, self.x, self.y, self.s, self.pc, self.p = (
            state.a,
            state.x,
            state.y,
            state.s,
            state.pc,
            state.p,
        )
        self._restore_poll(state)
        self._extra = 0
        # Not in CPUState: whether the last instruction's V write is still to
        # come (set_overflow). A restore assumes it is done, so an SO edge
        # between a restore and the next fetch sets V even after ADC.
        self.sync = False
        self._v_late = False


class RP2A03(MOS6502):
    """The NMOS 6502 inside Nintendo's RP2A03 and RP2A07: decimal mode disconnected.

    The NES and Famicom CPU is this core with the decimal adjust cut out of
    the die ("cutting 5 pieces of polysilicon"; the instruction decoder is
    otherwise identical: the Breaks wiki, ``BreakingNESWiki_DeepL/APU/core.md``,
    die-derived). D is still a flag that SED, CLD, PHP, PLP and RTI set,
    clear, push and pull, but ADC, SBC, USBC, RRA, ISC and ARR compute in
    binary with binary flags whatever it says. SingleStepTests ``nes6502``
    checks this part as ``6502`` checks :class:`MOS6502`
    (docs/validation.md).

    The APU, DMA and the rest of the chip are the host's, like every device.
    """

    _decimal_mode = 0


__all__ = [
    "FLAG_B",
    "FLAG_C",
    "FLAG_D",
    "FLAG_I",
    "FLAG_N",
    "FLAG_U",
    "FLAG_V",
    "FLAG_Z",
    "MOS6502",
    "RP2A03",
    "STACK",
    "CPUState",
    "ReadByte",
    "WriteByte",
]
