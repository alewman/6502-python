# SPDX-License-Identifier: MIT
"""What one step, one stall or one state must not leave behind for the next.

Values: docs/start-here.md "Reset and interrupts" (a branch polls at the end of cycle 1; what
changes while RDY holds a read is polled at that read's end), docs/cpu-state.md for the fields of
a state, docs/trace-schema.md for the records.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from sixfiveohtwo import MOS6502, CPUState
from sixfiveohtwo.console import CommandDebugger
from sixfiveohtwo.debug import BoundaryKind, DebugSession, StepRecord, next_boundary
from sixfiveohtwo.frame import IRQ_LINE, CPUFrame
from sixfiveohtwo.trace import (
    compare_step_records,
    iter_trace_divergences,
    step_record_from_dict,
    step_record_to_dict,
)
from tests.test_interrupt_polling import IRQ_HANDLER, NMI_HANDLER, ScriptedHost

Act = Callable[[MOS6502], None]
IRQ: Act = MOS6502.request_maskable_interrupt
RELEASE: Act = MOS6502.clear_maskable_interrupt
CLI, LDA_ZP, BEQ = 0x58, 0xA5, 0xF0


class Stalling(ScriptedHost):
    """RDY holds read ``at`` for one cycle per entry of ``during``, which runs in that cycle."""

    at = 0
    during: tuple[Act | None, ...] = ()

    def read_byte(self, address: int) -> int:
        if len(self.accesses) + 1 == self.at:
            self.cpu.note_stall()
            for act in self.during:
                if act is not None:
                    act(self.cpu)
                self.cpu.note_stall()
        return super().read_byte(address)


def test_an_earlier_instructions_stall_is_no_business_of_a_branch() -> None:
    machine = Stalling((LDA_ZP, 0x10, BEQ, 0x02))
    machine.at, machine.during = 2, (IRQ, None)
    machine.step(cycle_2=RELEASE)  # raised in the stall, gone by the poll
    machine.at = 0
    assert machine.step() == 3  # A = 0: taken
    assert machine.step() == 2 and machine.cpu.pc == 0x0207


def test_an_irq_released_while_the_operand_of_a_taken_branch_is_held() -> None:
    machine = Stalling((BEQ, 0x02))
    machine.cpu.p = 0x22
    machine.at, machine.during = 2, (RELEASE,)
    assert machine.step(cycle_1=IRQ) == 3
    machine.at = 0
    assert machine.step() == 2 and machine.cpu.pc == 0x0205


@pytest.mark.parametrize("at", [2, 3])
def test_a_stall_that_holds_nothing_changes_nothing(at: int) -> None:
    machine = Stalling((BEQ, 0x02))
    machine.cpu.p = 0x22
    machine.at = at
    assert machine.step() == 3 and machine.cpu.pc == 0x0204


def test_the_old_i_is_forgotten_by_an_entry_and_by_reset() -> None:
    """``polled_i`` is there "after CLI, SEI or PLP" and None otherwise."""
    for ask, vector in (
        (MOS6502.request_non_maskable_interrupt, NMI_HANDLER),
        (MOS6502.request_reset, 0x0500),
    ):
        machine = ScriptedHost((CLI,))
        machine.cpu.p = 0x24
        machine.step()
        assert machine.cpu.capture_state().polled_i is True
        ask(machine.cpu)
        assert machine.step() == 7 and machine.cpu.pc == vector
        assert machine.cpu.capture_state().polled_i is None


def test_a_restored_state_owes_nothing_to_a_step_the_host_broke_off() -> None:
    machine = ScriptedHost((0xBD, 0xFF, 0x02))  # LDA $02FF,X: a page crossed, one cycle more
    machine.cpu.x = 1

    def fail(cpu: MOS6502) -> None:
        raise OSError

    with pytest.raises(OSError):
        machine.step(cycle_5=fail)
    machine.cpu.restore_state(CPUState(pc=0x0210, p=0x20))
    assert machine.step() == 2


def test_a_frame_without_a_part_says_so() -> None:
    frame = CPUFrame(lambda address: 0, lambda address, value: None)
    for hook in (frame._accept_reset, frame._halted, frame._execute):
        with pytest.raises(NotImplementedError):
            hook()
    with pytest.raises(NotImplementedError):
        frame._enter_interrupt(IRQ_LINE)


def _record(tracked: bool = True) -> StepRecord:
    machine = ScriptedHost((0xE8,))
    return DebugSession(machine.cpu, track_accesses=tracked).step()


def test_accesses_are_compared_only_when_both_sides_have_them() -> None:
    tracked, bare = _record(), _record(tracked=False)
    assert tracked.accesses is not None and bare.accesses is None
    assert compare_step_records(tracked, bare) == compare_step_records(bare, tracked) == ()


def test_a_divergence_keeps_each_record_on_its_own_side() -> None:
    left = _record()
    right = replace(left, cycles=3, accesses=None)
    (found,) = iter_trace_divergences([left], [right])
    assert found.left is left and found.right is right
    for pair in (([left], [None]), ([None], [left])):
        with pytest.raises(TypeError, match=r"^traces must contain only StepRecord values$"):
            list(iter_trace_divergences(*pair))


def test_what_is_wrong_with_a_record_is_said_with_its_names() -> None:
    record = _record()
    with pytest.raises(ValueError, match=r"^kind must be a BoundaryKind$"):
        replace(record, kind="instruction")
    with pytest.raises(ValueError, match=r"^instruction must be an Instruction or None$"):
        replace(record, instruction="INX")
    value = step_record_to_dict(record)
    with pytest.raises(ValueError, match=r"^unsupported boundary kind: 'nap'$"):
        step_record_from_dict(value | {"kind": "nap"})


def test_unwatch_takes_the_watchpoint_away() -> None:
    session = DebugSession(ScriptedHost((0xE8,)).cpu, track_accesses=True)
    debugger = CommandDebugger(session)
    debugger.execute("watch 0x10")
    assert set(session.watchpoints) == {0x10}
    debugger.execute("unwatch 0x10")
    assert not session.watchpoints


@pytest.mark.parametrize("old_i", [None, False, True])
@pytest.mark.parametrize(("irq", "nmi"), [(True, False), (False, True), (True, True)])
def test_a_state_that_skipped_the_poll_takes_nothing_at_the_next_boundary(
    irq: bool, nmi: bool, old_i: bool | None
) -> None:
    """docs/cpu-state.md ``skipped_poll``; trace-schema.md puts it before the requests."""
    state = CPUState(
        pc=0x0200,
        s=0xFF,
        p=0x20,
        skipped_poll=True,
        maskable_interrupt_pending=irq,
        non_maskable_interrupt_pending=nmi,
        polled_i=old_i,
    )
    machine = ScriptedHost(())
    machine.cpu.restore_state(state)
    assert machine.cpu.capture_state() == state
    assert next_boundary(state) is BoundaryKind.INSTRUCTION
    assert machine.step() == 2 and machine.cpu.pc == 0x0201
    assert machine.step() == 7 and machine.cpu.pc == (NMI_HANDLER if nmi else IRQ_HANDLER)


def test_over_stays_where_a_breakpoint_or_a_watchpoint_stopped_it() -> None:
    for command, pc in (("break 0x301", 0x0301), ("watch 0x10", 0x0303)):
        machine = ScriptedHost((0x20, 0x00, 0x03))  # JSR $0300
        machine.load(0x0300, (0xEA, 0x85, 0x10, 0xEA, 0x60))  # NOP; STA $10; NOP; RTS
        session = DebugSession(machine.cpu, peek_byte=machine.peek, track_accesses=True)
        debugger = CommandDebugger(session)
        debugger.execute(command)
        debugger.execute("over")
        assert machine.cpu.pc == pc
