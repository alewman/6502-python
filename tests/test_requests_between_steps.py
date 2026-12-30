# SPDX-License-Identifier: MIT
"""The six request methods called between two steps, from every state the last poll can leave.

docs/cpu-state.md: ``polled_*`` is what the last poll saw when that is not what is requested now,
and ``skipped_poll`` says it did not poll. The methods' own promises (docs/start-here.md, "Reset
and interrupts"): a request made between steps is taken at the next boundary, unless the step
before did not poll; clearing cancels a request, even one already polled.
"""

import itertools

import pytest

from sixfiveohtwo import BoundaryKind, CPUState
from sixfiveohtwo.debug import next_boundary
from tests.conftest import Host

NMI, IRQ, NEXT = 0x0400, 0x0300, 0x0201


def _states():
    for irq, nmi, saw_irq, saw_nmi, skipped in itertools.product((False, True), repeat=5):
        if skipped and (saw_irq or saw_nmi):
            continue  # nothing was polled, so it saw nothing
        yield irq, nmi, saw_irq, saw_nmi, skipped


def _machine(irq: bool, nmi: bool, saw_irq: bool, saw_nmi: bool, skipped: bool) -> Host:
    machine = Host((0xEA, 0xEA))
    machine.load(0xFFFA, (0x00, 0x04, 0x00, 0x05, 0x00, 0x03))
    machine.cpu.restore_state(
        CPUState(
            pc=0x0200, p=0x20, s=0xFF,
            maskable_interrupt_pending=irq, non_maskable_interrupt_pending=nmi,
            polled_maskable_interrupt=None if saw_irq is irq else saw_irq,
            polled_non_maskable_interrupt=None if saw_nmi is nmi else saw_nmi,
            skipped_poll=skipped,
        )
    )  # fmt: skip
    return machine


def _goes(saw_nmi: bool, saw_irq: bool, nmi: bool) -> int:
    if saw_irq and nmi:
        return NMI  # one waiting by the entry's cycle 4 takes the IRQ over
    return NMI if saw_nmi else IRQ if saw_irq else NEXT


@pytest.mark.parametrize("action", ["none", "irq on", "irq off", "nmi on", "nmi off"])
def test_a_request_between_steps(action: str) -> None:
    for state in _states():
        irq, nmi, saw_irq, saw_nmi, skipped = state
        machine = _machine(*state)
        cpu = machine.cpu
        if action == "irq on":
            cpu.request_maskable_interrupt()
            irq = saw_irq = True
        elif action == "irq off":
            cpu.clear_maskable_interrupt()
            irq = saw_irq = False
        elif action == "nmi on":
            cpu.request_non_maskable_interrupt()
            nmi = saw_nmi = True
        elif action == "nmi off":
            cpu.clear_non_maskable_interrupt()
            nmi = saw_nmi = False
        assert (cpu.maskable_interrupt_pending, cpu.non_maskable_interrupt_pending) == (irq, nmi)

        machine.step()
        if skipped:  # one instruction runs, and it polls what is requested now
            assert cpu.pc == NEXT, state
            machine.step()
            assert cpu.pc == (_goes(nmi, irq, nmi) if nmi or irq else NEXT + 1), state
        else:
            assert cpu.pc == _goes(saw_nmi, saw_irq, nmi), state


def test_every_state_that_can_be_written_down_takes_what_next_boundary_says() -> None:
    """Hand-made states too: one with ``skipped_poll`` set and a request that ``polled_*`` does
    not mention takes nothing (docs/cpu-state.md), though the core never captures such a state."""
    seen = (None, False, True)
    for irq, nmi, skipped, i in itertools.product((False, True), repeat=4):
        for saw_irq, saw_nmi, saw_i in itertools.product(seen, repeat=3):
            state = CPUState(
                pc=0x0200, p=0x24 if i else 0x20, s=0xFF,
                maskable_interrupt_pending=irq, non_maskable_interrupt_pending=nmi,
                polled_maskable_interrupt=saw_irq, polled_non_maskable_interrupt=saw_nmi,
                polled_i=saw_i, skipped_poll=skipped,
            )  # fmt: skip
            machine = _machine(False, False, False, False, False)
            machine.cpu.restore_state(state)
            kind = next_boundary(state)
            if skipped:
                assert kind is BoundaryKind.INSTRUCTION
            machine.step()
            wanted = _goes(kind is BoundaryKind.NMI, kind is BoundaryKind.IRQ, nmi)
            assert machine.cpu.pc == wanted, state
            assert machine.cpu.capture_state().polled_i is None, state


def test_a_reset_can_be_taken_back() -> None:
    machine = _machine(False, False, False, False, False)
    machine.cpu.request_reset()
    assert machine.cpu.reset_pending
    machine.cpu.clear_reset()
    assert not machine.cpu.reset_pending
    machine.step()
    assert machine.cpu.pc == NEXT
    machine.cpu.request_reset()
    machine.step()
    assert (machine.cpu.pc, machine.cpu.reset_pending) == (0x0500, False)


@pytest.mark.parametrize("method", ["read", "write"])
@pytest.mark.parametrize("action", ["on", "off"])
@pytest.mark.parametrize("line", ["irq", "nmi"])
def test_a_change_during_the_last_cycle_comes_after_the_poll(
    line: str, action: str, method: str
) -> None:
    """docs/cpu-state.md: "when a bus callback changed it in the instruction's last cycle"."""
    machine = Host((0xA5 if method == "read" else 0x85, 0x40, 0xEA, 0xEA))  # LDA $40, STA $40
    machine.load(0xFFFA, (0x00, 0x04, 0x00, 0x05, 0x00, 0x03))
    cpu = machine.cpu
    cpu.p = 0x20
    name = "maskable_interrupt" if line == "irq" else "non_maskable_interrupt"
    turn_on, turn_off = getattr(cpu, f"request_{name}"), getattr(cpu, f"clear_{name}")
    old_read, old_write = cpu.read_byte, cpu.write_byte

    def change(address: int) -> None:
        if address == 0x40:
            (turn_on if action == "on" else turn_off)()

    def read(address: int) -> int:
        if address == 0x0201 and action == "off":
            turn_on()  # in cycle 2, which is polled
        change(address)
        return old_read(address)

    def write(address: int, value: int) -> None:
        change(address)
        old_write(address, value)

    cpu.read_byte, cpu.write_byte = read, write
    machine.step()
    state = cpu.capture_state()
    assert getattr(state, f"{name}_pending") is (action == "on")
    assert getattr(state, f"polled_{name}") is (action == "off")


@pytest.mark.parametrize("when", ["last cycle", "cycle before", "between steps"])
def test_an_nmi_cleared_after_its_poll_is_still_taken_unless_between_steps(when: str) -> None:
    """clear_non_maskable_interrupt: called in the last cycle, it is too late for that poll."""
    machine = Host((0xA5, 0x40, 0xEA))  # LDA $40, three cycles
    machine.load(0xFFFA, (0x00, 0x04))
    cpu = machine.cpu
    old_read = cpu.read_byte

    def read(address: int) -> int:
        if address == 0x0200:
            cpu.request_non_maskable_interrupt()
        if address == {"last cycle": 0x40, "cycle before": 0x0201}.get(when):
            cpu.clear_non_maskable_interrupt()
        return old_read(address)

    cpu.read_byte = read
    machine.step()
    if when == "between steps":
        cpu.clear_non_maskable_interrupt()
    assert not cpu.non_maskable_interrupt_pending
    machine.step()
    assert cpu.pc == (NMI if when == "last cycle" else 0x0203)
