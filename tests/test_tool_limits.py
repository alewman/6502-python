# SPDX-License-Identifier: MIT
"""The edges of the console, the debugger, saved states and traces.

Where a limit is written down (the console's help, the messages, docs/), the test holds the code
to it on both sides: the last value taken and the first refused. The console's exact output has no
source but the code that prints it; those lines are marked "as printed".
"""

import json
import re
import zipfile
from dataclasses import FrozenInstanceError, fields, replace
from io import StringIO
from pathlib import Path

import pytest

from sixfiveohtwo import (
    BoundaryKind,
    CommandDebugger,
    CommandError,
    CommandResult,
    CPUState,
    DebugSession,
    Instruction,
    RunResult,
    StopReason,
    TraceDifference,
    TraceDivergence,
    compare_step_records,
    disassemble,
    disassemble_bytes,
    disassemble_range,
    iter_session_steps,
    iter_trace_divergences,
    read_trace,
    step_record_from_dict,
    step_record_to_dict,
    write_trace,
)
from sixfiveohtwo.__main__ import main
from sixfiveohtwo.console import parse_number
from tests.conftest import Host


def _debugger(program: str = "", **options) -> tuple[Host, CommandDebugger]:
    machine = Host(bytes.fromhex(program))
    machine.cpu.s = 0xFF
    options = {"peek_byte": machine.peek, "track_accesses": True} | options
    return machine, CommandDebugger(DebugSession(machine.cpu, **options))


# --- the console ---


@pytest.mark.parametrize(
    ("register", "most"), [("A", 255), ("X", 255), ("Y", 255), ("S", 255), ("PC", 65535)]
)
def test_set_takes_a_register_up_to_its_width(register: str, most: int) -> None:
    machine, debugger = _debugger()
    for number in (most, 0xA5 if most == 255 else 0xA55A):
        debugger.execute(f"set {register} {number}")
        assert getattr(machine.cpu.capture_state(), register.lower()) == number
    before = machine.cpu.capture_state()
    with pytest.raises(CommandError, match=rf"range 0\.\.{most}$"):
        debugger.execute(f"set {register} {most + 1}")
    with pytest.raises(CommandError):
        debugger.execute(f"set {register} -1")
    assert machine.cpu.capture_state() == before


def test_set_p_stops_at_a_byte() -> None:
    with pytest.raises(CommandError, match=r"range 0\.\.255"):
        _debugger()[1].execute("set P 256")


def test_registers_show_every_field_of_the_state() -> None:
    machine, debugger = _debugger()
    state = CPUState(
        a=0x12, x=0x34, y=0x56, s=0x78, pc=0x9ABC, p=0x6A, halted=True, reset_pending=True,
        non_maskable_interrupt_pending=True, polled_i=True,
        polled_maskable_interrupt=True, polled_non_maskable_interrupt=False, skipped_poll=True,
    )  # fmt: skip
    machine.cpu.restore_state(state)
    # As printed.
    assert debugger.execute("r").lines == (
        "PC=9ABC A=12 X=34 Y=56 S=78 P=6A -V--D-Z-",
        "JAM=1 RESET=1 NMI=1 IRQ=0 POLLED_I=1 POLLED_NMI=0 POLLED_IRQ=1 NO_POLL",
    )
    machine.cpu.restore_state(
        replace(state, polled_i=False, polled_maskable_interrupt=None, skipped_poll=False)
    )
    assert debugger.execute("r").lines[1] == ("JAM=1 RESET=1 NMI=1 IRQ=0 POLLED_I=0 POLLED_NMI=0")


@pytest.mark.parametrize(
    ("bit", "letter"), [(7, "N"), (6, "V"), (3, "D"), (2, "I"), (1, "Z"), (0, "C")]
)
def test_each_flag_letter_is_its_bit_of_p(bit: int, letter: str) -> None:
    machine, debugger = _debugger()
    machine.cpu.p = 0x20 | 1 << bit
    letters = debugger.execute("r").lines[0].split()[-1]
    assert letters == "-" * (7 - bit) + letter + "-" * bit


@pytest.mark.parametrize(
    ("text", "value"), [("16", 16), ("0x10", 16), ("$10", 16), ("$0", 0), ("0xffff", 0xFFFF)]
)
def test_numbers_are_decimal_unless_marked(text: str, value: int) -> None:
    assert parse_number(text) == value
    assert parse_number(text, maximum=value) == value
    with pytest.raises(CommandError, match="range"):
        parse_number(text, maximum=value - 1)
    with pytest.raises(CommandError, match="non-negative"):
        parse_number("-1")


@pytest.mark.parametrize(
    "command", ["break", "delete", "watch", "unwatch", "disassemble", "memory"]
)
def test_every_address_command_reaches_ffff_and_no_further(command: str) -> None:
    debugger = _debugger()[1]
    lines = debugger.execute(f"{command} 0xFFFF").lines
    assert "FFFF" in lines[0]
    with pytest.raises(CommandError, match=r"range 0\.\.65535"):
        debugger.execute(f"{command} 0x10000")


@pytest.mark.parametrize(
    ("command", "least", "most"),
    [
        ("quit", 0, 0), ("help", 0, 0), ("registers", 0, 0), ("nmi", 0, 0), ("reset", 0, 0),
        ("breakpoints", 0, 0), ("over", 0, 0), ("continue", 0, 0), ("step", 0, 1),
        ("history", 0, 1), ("run", 1, 2), ("break", 1, 1), ("delete", 1, 1), ("unwatch", 1, 1),
        ("watch", 1, 2), ("disassemble", 0, 2), ("memory", 1, 2), ("set", 2, 2), ("irq", 1, 1),
    ],
)  # fmt: skip
def test_each_command_counts_its_arguments(command: str, least: int, most: int) -> None:
    given = {"set": ["a", "1"], "irq": ["on"], "watch": ["1", "rw"]}.get(command, ["1", "1"])
    expected = str(least) if least == most else f"{least}..{most}"
    for count in range(4):
        arguments = " ".join([*given, "1", "1", "1"][:count])
        debugger = _debugger("02")[1]  # JAM: nothing here runs for long
        if least <= count <= most:
            debugger.execute(f"{command} {arguments}")
        else:
            with pytest.raises(CommandError, match=rf"^{command} expects {re.escape(expected)} "):
                debugger.execute(f"{command} {arguments}")


def test_step_history_disassemble_and_memory_take_their_most() -> None:
    _machine, debugger = _debugger("4c0002", history_limit=20_000)  # JMP $0200
    assert len(debugger.execute("step 10000").lines) == 10_000
    assert len(debugger.execute("history 10000").lines) == 10_000
    assert len(debugger.execute("history").lines) == 16
    assert len(debugger.execute("disassemble 0 256").lines) == 256
    assert len(debugger.execute("memory 0 256").lines) == 16  # the help: up to 256 bytes
    assert debugger.execute("memory 0x3f8").lines == ("03F8 " + " 00" * 16,)
    for command, most in (("step", 10_000), ("history", 10_000), ("d 0", 256), ("m 0", 256)):
        with pytest.raises(CommandError, match=rf"range 0\.\.{most}$"):
            debugger.execute(f"{command} {most + 1}")
        with pytest.raises(CommandError, match="positive"):
            debugger.execute(f"{command} 0")


def test_memory_rows_carry_on_from_each_other_and_wrap() -> None:
    machine, debugger = _debugger()
    machine.load(0xFFE8, bytes(range(24)))
    machine.load(0, bytes(range(24, 48)))
    assert debugger.execute("m 0xFFE8 40").lines == (
        "FFE8  " + " ".join(f"{value:02X}" for value in range(16)),
        "FFF8  " + " ".join(f"{value:02X}" for value in range(16, 32)),
        "0008  " + " ".join(f"{value:02X}" for value in range(32, 40)),
    )


@pytest.mark.parametrize("value", [-1, 0x100, True, None])
def test_memory_refuses_a_peek_that_returns_no_byte(value: object) -> None:
    debugger = _debugger(peek_byte=lambda _address: value)[1]
    with pytest.raises(CommandError, match="non-byte value at 0012"):
        debugger.execute("memory 0x12 1")


def test_memory_shows_bytes_00_and_ff() -> None:
    machine, debugger = _debugger()
    machine.load(0x10, (0xFF, 0x00))
    assert debugger.execute("m 0x10 2").lines == ("0010  FF 00",)


def test_a_run_stops_at_its_cycles_and_steps() -> None:
    debugger = _debugger("eaeaeaeaea")[1]
    assert "cycle_limit steps=2 instructions=2 cycles=4" in debugger.execute("run 9 4").lines[0]
    assert "step_limit steps=1 instructions=1 cycles=2" in debugger.execute("run 1").lines[0]


def test_over_waits_for_the_same_stack_level() -> None:
    # JSR $0203; INX; RTS: the routine starts at the return address itself, so PC is there at once
    # with the stack still deeper; the RTS is what brings it back.
    machine, debugger = _debugger("200302e860")
    lines = debugger.execute("over").lines
    assert (machine.cpu.pc, machine.cpu.s, machine.cpu.x) == (0x0203, 0xFF, 1)
    assert lines[1].startswith("PC=0203 ")


def test_over_stops_at_a_watchpoint() -> None:
    machine, debugger = _debugger("200003")
    machine.load(0x0300, (0x85, 0x40, 0x60))  # STA $40; RTS
    debugger.execute("watch 0x40 w")
    lines = debugger.execute("over").lines
    # As printed.
    assert lines[1] == "stopped=watchpoint steps=1 instructions=1 cycles=3 PC=0302 w 0040=00"
    assert len(lines) == 4


def test_continue_steps_off_a_breakpoint_only_when_on_one() -> None:
    _machine, debugger = _debugger("eaeaea02")
    debugger.execute("break 0x202")
    assert debugger.execute("continue").lines == (
        "stopped=breakpoint steps=2 instructions=2 cycles=4 PC=0202",
    )
    lines = debugger.execute("continue").lines
    assert lines[0].startswith("#2 0202  EA ")
    assert lines[1] == "stopped=halted steps=1 instructions=1 cycles=11 PC=0204"


def test_continue_and_over_have_a_budget_of_a_million_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # docs/debug-session.md, "Bounded control": every run has one. Here each run is noted, not made.
    _machine, debugger = _debugger("200003ea")
    session = debugger.session
    asked = []

    def run(**limits: object) -> RunResult:
        asked.append(limits)
        return result

    monkeypatch.setattr(session, "run", run)
    result = RunResult(StopReason.STEP_LIMIT, 1, 1, 1, session.target.capture_state(), None)
    debugger.execute("continue")
    session.add_breakpoint(0x0200)
    debugger.execute("continue")  # the step off the breakpoint is one of the million
    assert [limits["max_steps"] for limits in asked] == [1_000_000, 999_999]

    asked.clear()
    session.remove_breakpoint(0x0200)
    session.target.pc = 0x0200
    lines = debugger.execute("over").lines  # nothing moves, so the routine never returns
    assert lines[1] == "gave up after 1,000,000 steps"
    assert len(asked) == 1_000_000
    assert asked[0] == asked[-1] == {"max_steps": 1}


def test_every_command_of_the_help_exists_and_is_listed_once() -> None:
    names = set()
    for line in _debugger()[1].execute("help").lines[:-1]:
        usage = re.split(r"\s{2,}", line)[0]
        for part in usage.split(" | "):
            word = part.split()[0]
            if word.islower() or word == "?":
                names.add(word)
    given = {"set": " a 1", "irq": " on", "run": " 1"}
    for name in names:
        one = name in ("break", "delete", "watch", "unwatch", "memory", "m", "b")
        _debugger("02")[1].execute(name + (" 1" if one else given.get(name, "")))
    assert {"step", "over", "run", "continue", "watch", "history", "nmi", "reset", "q"} <= names


def test_a_result_is_frozen_lines() -> None:
    assert CommandResult() == CommandResult((), False)
    assert not hasattr(CommandResult(), "__dict__")
    with pytest.raises(FrozenInstanceError):
        CommandResult().quit = True  # type: ignore[misc]
    with pytest.raises(ValueError, match="tuple of strings"):
        CommandResult((1,))  # type: ignore[arg-type]


# --- python -m sixfiveohtwo ---


def test_an_image_may_end_at_ffff_and_a_zip_path_may_hold_colons(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "a@b.bin").write_bytes(b"\x02\xea")
    main(["--load", f"{tmp_path}/a@b.bin@0xFFFE", "--pc", "0xFFFF", "--batch"])
    assert "FFFF  EA           NOP" in capsys.readouterr().out
    with zipfile.ZipFile(tmp_path / "a:b.zip", "w") as bundle:
        bundle.writestr("rom.bin", b"\xe8\x02")
    main(["--zip", f"{tmp_path}/a:b.zip:rom.bin@0", "--batch", "-c", "watch 0 r", "-c", "s"])
    text = capsys.readouterr().out
    assert text.startswith("6502> registers\nPC=0000 ")
    assert "#0 0000  E8           INX -> PC=0001 +2" in text


def test_an_image_one_byte_too_long_is_refused(tmp_path: Path) -> None:
    (tmp_path / "two").write_bytes(b"\x02\xea")
    (tmp_path / "one").write_bytes(b"\x02")
    main(["--load", f"{tmp_path}/one@0xFFFF", "--batch"])
    with pytest.raises(SystemExit, match="2 bytes do not fit at 0xFFFF"):
        main(["--load", f"{tmp_path}/two@0xFFFF", "--batch"])


def test_memory_reaches_ffff_with_nothing_loaded(capsys: pytest.CaptureFixture[str]) -> None:
    main(["--batch", "-c", "memory 0xFFFF 2"])
    assert capsys.readouterr().out.endswith("FFFF  00 00\n")


def test_the_program_goes_on_after_a_command_it_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--batch", "-c", "bogus", "-c", "set a 7"])
    out = capsys.readouterr().out
    assert "error: unknown command: bogus\n6502> set a 7\nPC=0000 A=07 " in out


# --- the disassembler ---


def test_an_instruction_is_checked() -> None:
    for address in (0, 0xFFFF):
        assert Instruction(address, b"\xea", "NOP").documented
    wrong = {
        "address": (-1, 0x10000, True, 1.0),
        "data": (b"", bytearray(b"\xea")),
        "mnemonic": ("", 1),
        "operands": (["A"], (1,)),
        "mode": ("zero-page",),
    }
    for name, values in wrong.items():
        for value in values:
            with pytest.raises(ValueError, match=name if name != "data" else "at least one byte"):
                Instruction(**{"address": 0, "data": b"\xea", "mnemonic": "NOP"} | {name: value})


def test_a_listing_wraps_at_the_top_of_memory() -> None:
    memory = bytearray(0x10000)
    memory[0xFFFF], memory[0], memory[1], memory[2] = 0xAD, 0x34, 0x12, 0xE8
    listing = disassemble_range(memory.__getitem__, 0xFFFF, 2)
    assert [(item.address, item.text) for item in listing] == [(0xFFFF, "LDA $1234"), (2, "INX")]
    assert listing[0].next_address == 2


def test_the_disassembler_covers_the_whole_address_space() -> None:
    nop = {0x0000: 0xEA, 0x8000: 0xEA, 0xFFFF: 0xEA}.__getitem__
    assert [disassemble(nop, address).next_address for address in (0, 0x8000, 0xFFFF)] == [
        1, 0x8001, 0,
    ]  # fmt: skip
    for address in (-1, 0x10000, True, 1.0):
        with pytest.raises(ValueError, match=r"0x0000\.\.0xFFFF"):
            disassemble(lambda _address: 0xEA, address)  # type: ignore[arg-type]
    assert disassemble_bytes(b"\xea").address == 0
    assert disassemble_bytes(b"\x4c\x34\x12", 0xFFFE).text == "JMP $1234"


def test_a_branch_target_wraps_and_reaches_both_ends() -> None:
    for offset, target in ((0x7F, 0x0281), (0x80, 0x0182), (0xFF, 0x0201), (0x00, 0x0202)):
        assert disassemble_bytes(bytes((0xD0, offset)), 0x0200).target == target
    assert disassemble_bytes(b"\xd0\x7f", 0xFFF0).text == "BNE $0071"
    assert disassemble_bytes(b"\xd0\x80", 0x0000).text == "BNE $FF82"


def test_the_disassembler_takes_only_bytes() -> None:
    assert disassemble(lambda address: (0xA9, 0xFF)[address], 0).text == "LDA #$FF"
    for value in (-1, 0x100, "x"):
        with pytest.raises(ValueError, match="non-byte"):
            disassemble(lambda address, value=value: 0xA9 if address == 0 else value, 0)


# --- sessions ---


def test_session_arguments_are_checked() -> None:
    cpu = Host().cpu
    with pytest.raises(TypeError, match="peek_byte"):
        DebugSession(cpu, peek_byte=1)  # type: ignore[arg-type]
    for limit in (-1, True, 1.0):
        with pytest.raises(ValueError, match="history_limit"):
            DebugSession(cpu, history_limit=limit)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="track_accesses"):
        DebugSession(cpu, track_accesses=1)  # type: ignore[arg-type]
    session = DebugSession(cpu)
    for steps in (True, 1.0, -1):
        with pytest.raises(ValueError, match="max_steps"):
            session.run(max_steps=steps)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="max_cycles"):
            session.run(max_steps=1, max_cycles=steps)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="max_steps"):
            next(iter_session_steps(session, max_steps=steps))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="DebugSession"):
        next(iter_session_steps(cpu, max_steps=1))  # type: ignore[arg-type]
    assert session.run(max_steps=1, max_cycles=1).reason is StopReason.CYCLE_LIMIT
    assert len(tuple(iter_session_steps(session, max_steps=1))) == 1


def test_a_session_keeps_256_records_unless_told() -> None:
    session = DebugSession(Host().cpu)
    session.run(max_steps=300)
    assert [record.sequence for record in session.history] == list(range(44, 300))
    session = DebugSession(Host().cpu, history_limit=1)
    session.run(max_steps=3)
    assert [record.sequence for record in session.history] == [2]


def test_history_is_read_oldest_first() -> None:
    session = DebugSession(Host().cpu)
    session.run(max_steps=3)
    assert tuple(session.iter_history()) == session.history
    assert [record.sequence for record in session.iter_history()] == [0, 1, 2]


def test_a_closed_session_runs_past_its_watchpoints() -> None:
    session = _debugger("eaea")[1].session
    session.add_watchpoint(0x0200)
    session.close()
    assert session.run(max_steps=2).reason is StopReason.STEP_LIMIT


@pytest.mark.parametrize("name", ["add_breakpoint", "remove_breakpoint", "remove_watchpoint"])
def test_session_addresses_are_16_bits(name: str) -> None:
    session = DebugSession(Host().cpu, track_accesses=True)
    for address in (0, 0xFFFF):
        getattr(session, name)(address)
    for address in (-1, 0x10000, True, 1.0):
        with pytest.raises(ValueError, match=r"range 0x0000\.\.0xFFFF"):
            getattr(session, name)(address)


@pytest.mark.parametrize("cycles", [0, -1, True, 2.0, None])
def test_a_target_must_return_its_cycles(cycles: object) -> None:
    class Target:
        capture_state = staticmethod(CPUState)

        def step(self) -> object:
            return cycles

    with pytest.raises(ValueError, match="positive integer cycle count"):
        DebugSession(Target()).step()  # type: ignore[arg-type]


def test_run_totals_add_up_over_interrupts_and_jam() -> None:
    machine, debugger = _debugger("eaea02")
    machine.load(0xFFFA, (0x00, 0x04))
    machine.load(0x0400, (0x40,))  # RTI
    session = debugger.session
    machine.cpu.request_non_maskable_interrupt()
    result = session.run(max_steps=100)
    # NMI 7, RTI 6, NOP 2, NOP 2, and JAM itself, whose cycles are its own.
    assert (result.reason, result.steps, result.instructions) == (StopReason.HALTED, 5, 4)
    jam = result.last_record.cycles
    assert result.cycles == session.total_cycles == 17 + jam
    assert (session.total_steps, session.total_instructions) == (5, 4)
    result = session.run(max_steps=3, stop_on_halt=False)
    assert (result.reason, result.steps, result.instructions, result.cycles) == (
        StopReason.STEP_LIMIT, 3, 0, 3,
    )  # fmt: skip
    assert session.total_cycles == 20 + jam


def test_a_record_checks_its_fields() -> None:
    session = _debugger("ea")[1].session
    record = session.step()
    for access in (("r", 0, 0), ("w", 0xFFFF, 0xFF)):
        assert replace(record, accesses=(access,)).accesses == (access,)
    wrong = [
        ("accesses", access)
        for access in (
            [("r", 0, 0)], (("r", 0),), (["r", 0, 0],), (("r", -1, 0),), (("r", 0x10000, 0),),
            (("r", 0, -1),), (("r", 0, 0x100),), (("r", True, 0),), (("r", 0, True),),
            (("r", 0, 0, 0),), (("r", 0, 0), ("x", 0, 0)),
        )
    ]  # fmt: skip
    wrong += [("sequence", value) for value in (-1, True, 0.0)]
    wrong += [("cycles", value) for value in (0, -1, True, 1.0)]
    wrong += [("kind", "reset"), ("instruction", 1), ("before", None), ("after", None)]
    for name, value in wrong:
        with pytest.raises(ValueError, match=name):
            replace(record, **{name: value})
    assert replace(record, sequence=0, cycles=1).cycles == 1


def test_a_run_result_checks_its_fields() -> None:
    state = CPUState()
    good = RunResult(StopReason.STEP_LIMIT, 1, 1, 0, state, None)
    assert good.hits == ()
    assert replace(good, hits=(("r", 0, 0),)).hits == (("r", 0, 0),)
    for name in ("steps", "instructions", "cycles"):
        for value in (-1, True, 1.0):
            with pytest.raises(ValueError, match=name):
                replace(good, **{name: value})
    for name, value in (
        ("reason", "halted"), ("state", 1), ("state", CPUState), ("last_record", 1),
        ("hits", [("r", 0, 0)]), ("hits", (("r", 0),)), ("hits", (("r", 0, 0.0),)),
        ("hits", ((1, 0, 0),)), ("hits", (("r", 0.0, 0),)), ("hits", (["r", 0, 0],)),
    ):  # fmt: skip
        with pytest.raises(ValueError, match=name):
            replace(good, **{name: value})


def test_every_value_is_frozen_and_has_only_its_fields() -> None:
    record = _record()
    difference = TraceDifference("cycles", 1, 2)
    values = (
        CPUState(), record, record.instruction, CommandResult(), difference,
        RunResult(StopReason.STEP_LIMIT, 0, 0, 0, CPUState(), None),
        TraceDivergence(0, record, record, (difference,)),
    )  # fmt: skip
    for value in values:
        name = fields(value)[0].name
        with pytest.raises(FrozenInstanceError):
            setattr(value, name, getattr(value, name))
        assert not hasattr(value, "__dict__")


# --- saved states ---


def test_state_takes_every_field_to_its_edge() -> None:
    full = CPUState(a=0xFF, x=0xFF, y=0xFF, s=0xFF, pc=0xFFFF, p=0xEF)
    assert full.pc == 0xFFFF
    assert CPUState(p=0x20).p == 0x20
    # A new state: docs/cpu-state.md keeps bit 5 set and B clear, and I is set as after reset.
    assert CPUState() == CPUState(0, 0, 0, 0, 0, 0x24)
    for name in ("a", "x", "y", "s", "p"):
        with pytest.raises(ValueError, match=rf"{name} must .* 0x00\.\.0xFF$"):
            replace(CPUState(), **{name: 0x100})
    with pytest.raises(ValueError, match=r"0x0000\.\.0xFFFF$"):
        CPUState(pc=0x10000)
    for name in ("polled_maskable_interrupt", "polled_non_maskable_interrupt", "skipped_poll"):
        with pytest.raises(ValueError, match=f"{name} must be a bool"):
            replace(CPUState(), **{name: 0})


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("seen", [None, False, True])
def test_a_restored_poll_is_captured_again(held: bool, seen: bool | None) -> None:
    if seen is held:
        seen = None  # docs/cpu-state.md: None when the poll agrees with the request
    for i in (None, False, True):
        for skipped in (False, True):
            state = CPUState(
                maskable_interrupt_pending=held, polled_maskable_interrupt=seen,
                non_maskable_interrupt_pending=not held,
                polled_non_maskable_interrupt=None if seen is None else held,
                polled_i=i, skipped_poll=skipped,
            )  # fmt: skip
            cpu = Host().cpu
            cpu.restore_state(state)
            assert cpu.capture_state() == state


# --- traces ---


def _record(program: str = "a92a"):
    return _debugger(program)[1].session.step()


def test_trace_values_check_their_fields() -> None:
    record = _record()
    difference = TraceDifference("cycles", 1, 2)
    assert difference.as_dict() == {"path": "cycles", "left": 1, "right": 2}
    for path in ("", 1):
        with pytest.raises(ValueError, match="path"):
            TraceDifference(path, 1, 2)  # type: ignore[arg-type]
    divergence = TraceDivergence(0, record, None, (difference,))
    assert divergence.as_dict() == {
        "position": 0, "left_sequence": 0, "right_sequence": None,
        "differences": [difference.as_dict()],
    }  # fmt: skip
    for position in (-1, True, 0.0):
        with pytest.raises(ValueError, match="position"):
            replace(divergence, position=position)
    with pytest.raises(ValueError, match="differences"):
        replace(divergence, differences=())


def test_each_part_of_a_record_has_its_path() -> None:
    record = _record()
    reset = replace(record, kind=BoundaryKind.RESET, instruction=None)
    found = {item.path: (item.left, item.right) for item in compare_step_records(record, reset)}
    assert found == {"kind": ("instruction", "reset"), "instruction": ("present", None)}
    back = {item.path: (item.left, item.right) for item in compare_step_records(reset, record)}
    assert back == {"kind": ("reset", "instruction"), "instruction": (None, "present")}
    assert compare_step_records(reset, reset) == ()
    moved = replace(record, instruction=replace(record.instruction, address=0x0300))
    assert [d.as_dict() for d in compare_step_records(record, moved)] == [
        {"path": "instruction.address", "left": 0x0200, "right": 0x0300}
    ]
    other = replace(record, accesses=(("w", 0x12, 0x3),), cycles=5)
    found = {d.path: (d.left, d.right) for d in compare_step_records(record, other)}
    assert found == {"cycles": (2, 5), "accesses": (("r 0200=A9", "r 0201=2A"), ("w 0012=03",))}
    assert compare_step_records(record, replace(record, accesses=None)) == ()
    for pair in ((record, 1), (1, record)):
        with pytest.raises(TypeError):
            compare_step_records(*pair)  # type: ignore[arg-type]


def test_a_trace_that_ends_first_is_reported_on_either_side() -> None:
    record = _record()
    (left,) = iter_trace_divergences((record, record), (record,))
    assert (left.position, left.left, left.right) == (1, record, None)
    assert left.differences == (TraceDifference("record", "present", None),)
    for traces in (((record,), ()), ((), (record,))):
        assert len(tuple(iter_trace_divergences(*traces))) == 1
    for traces in (((1,), ()), ((), (1,)), ((1,), (record,)), ((record,), (1,))):
        with pytest.raises(TypeError, match="StepRecord"):
            tuple(iter_trace_divergences(*traces))  # type: ignore[arg-type]


def _encoded(**changes) -> dict:
    return json.loads(json.dumps(step_record_to_dict(_record()))) | changes


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"version": True}, "version"), ({"version": 0}, "version"), ({"version": 2}, "version"),
        ({"sequence": True}, "sequence"), ({"cycles": True}, "cycles"), ({"cycles": -1}, "cycles"),
        ({"kind": 1}, "kind must be a string"), ({"instruction": []}, "instruction must be an obj"),
        ({"before": None}, "before must be an object"), ({"after": []}, "after must be an object"),
        ({"accesses": None}, "accesses"), ({"accesses": [["r", 0, 0, 0]]}, "accesses"),
        ({"accesses": [[1, 0, 0]]}, "accesses"), ({"accesses": [{"r": 1}]}, "accesses"),
    ],
)  # fmt: skip
def test_the_schema_holds_every_key_to_its_type(changes: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        step_record_from_dict(_encoded(**changes))
    assert step_record_from_dict(_encoded(sequence=0, cycles=1)).cycles == 1


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"data": 1}, "hexadecimal"), ({"address": True}, r"0x0000\.\.0xFFFF"),
        ({"address": -1}, "address"), ({"address": 0x10000}, "address"),
        ({"operands": "A"}, "operands"), ({"operands": [1]}, "operands"),
        ({"mnemonic": ""}, "invalid instruction"), ({"extra": 1}, "unknown"),
    ],
)  # fmt: skip
def test_the_schema_holds_an_instruction_to_its_types(changes: dict, message: str) -> None:
    value = _encoded()
    for address in (0, 0xFFFF):
        value["instruction"]["address"] = address
        assert step_record_from_dict(value).instruction.address == address
    value["instruction"] |= changes
    with pytest.raises(ValueError, match=message):
        step_record_from_dict(value)


def test_a_refused_instruction_names_the_keys_it_lacks() -> None:
    value = _encoded()
    value["instruction"] = {"address": 0x0200, "mnemonic": "NOP"}
    with pytest.raises(ValueError, match=r"\(missing=\['data', 'operands'\]\)$"):
        step_record_from_dict(value)


def test_a_trace_file_is_one_record_a_line() -> None:
    session = _debugger("eae8ca")[1].session
    records = tuple(session.step() for _ in range(3))
    stream = StringIO()
    assert write_trace(records, stream) == 3
    text = stream.getvalue()
    # docs/trace-schema.md, "File format": \n after each, sorted keys, no whitespace.
    assert (text.count("\n"), text[-1], " " in text) == (3, "\n", False)
    assert list(json.loads(text.split("\n")[0])) == sorted(json.loads(text.split("\n")[0]))
    assert tuple(read_trace(StringIO(text.replace("\n", "\n\n  \n")))) == records
    assert write_trace((), StringIO()) == 0
    with pytest.raises(ValueError, match="line 1:"):
        next(read_trace(StringIO("[]\n")))
    with pytest.raises(TypeError, match="strings"):
        next(read_trace([b"{}"]))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="write"):
        write_trace(records, object())  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="iterable"):
        next(read_trace(1))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="StepRecord"):
        step_record_to_dict(1)  # type: ignore[arg-type]
