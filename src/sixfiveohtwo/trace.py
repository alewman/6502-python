# SPDX-License-Identifier: MIT
"""Deterministic boundary traces: write, read, and compare them incrementally.

A trace is a JSON Lines file of :class:`~sixfiveohtwo.debug.StepRecord`
values, one processor boundary per line (docs/trace-schema.md). Two cores
that produce equal traces for the same program and host behave identically as
far as software can tell; ``first_trace_divergence`` finds where they do not
without reading either trace to the end.

The record type (``StepRecord`` or a subclass for another part) gives the
state fields, the boundary kinds and the instruction decoder, so the same
functions read and compare another 65xx-family core's traces: pass its
``record_type`` to :func:`read_trace` and :func:`step_record_from_dict`.
"""

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, fields, replace
from functools import cache
from itertools import zip_longest
from typing import TextIO

from sixfiveohtwo.debug import DebugSession, StepRecord
from sixfiveohtwo.disasm import Instruction

TraceValue = int | bool | str | tuple[str, ...] | None
TRACE_SCHEMA_VERSION = 1
_MISSING = object()


@dataclass(frozen=True, slots=True)
class TraceDifference:
    """One unequal observation within an aligned trace position."""

    path: str
    left: TraceValue
    right: TraceValue

    def __post_init__(self) -> None:
        if type(self.path) is not str or not self.path:
            raise ValueError("path must be a non-empty string")
        if self.left == self.right:
            raise ValueError("a trace difference must contain unequal values")

    def as_dict(self) -> dict[str, TraceValue]:
        """Return a deterministic JSON-compatible representation."""

        return {"path": self.path, "left": self.left, "right": self.right}


@dataclass(frozen=True, slots=True)
class TraceDivergence:
    """All differences at one aligned processor-boundary position."""

    position: int
    left: StepRecord | None
    right: StepRecord | None
    differences: tuple[TraceDifference, ...]

    def __post_init__(self) -> None:
        if type(self.position) is not int or self.position < 0:
            raise ValueError("position must be a non-negative integer")
        if not self.differences:
            raise ValueError("differences must not be empty")

    def as_dict(self) -> dict[str, object]:
        """Return compact deterministic evidence without embedding entire states."""

        return {
            "position": self.position,
            "left_sequence": None if self.left is None else self.left.sequence,
            "right_sequence": None if self.right is None else self.right.sequence,
            "differences": [difference.as_dict() for difference in self.differences],
        }


def compare_step_records(left: StepRecord, right: StepRecord) -> tuple[TraceDifference, ...]:
    """Compare two aligned records while deliberately ignoring session sequence IDs.

    Bus accesses are compared only when both records carry them.
    """

    if not isinstance(left, StepRecord) or not isinstance(right, StepRecord):
        raise TypeError("left and right must be StepRecord values")

    differences: list[TraceDifference] = []
    _append(differences, "kind", left.kind.value, right.kind.value)
    _compare_instruction(differences, left.instruction, right.instruction)
    _append(differences, "cycles", left.cycles, right.cycles)
    _compare_state(differences, "before", left.before, right.before)
    _compare_state(differences, "after", left.after, right.after)
    if left.accesses is not None and right.accesses is not None:
        # Absent means "not recorded", not "no accesses": compare only when both
        # sides tracked them.
        width = 4 if type(left).address_mask <= 0xFFFF else 6
        _append(
            differences,
            "accesses",
            _access_texts(left.accesses, width),
            _access_texts(right.accesses, width),
        )
    return tuple(differences)


def iter_trace_divergences(
    left: Iterable[StepRecord], right: Iterable[StepRecord]
) -> Iterator[TraceDivergence]:
    """Yield unequal aligned positions incrementally until both traces end.

    Alignment uses iterable position rather than ``StepRecord.sequence`` because
    sequence numbers are local to a debug session. Inputs are consumed lazily and
    are never buffered as complete traces.
    """

    for position, pair in enumerate(zip_longest(left, right, fillvalue=_MISSING)):
        left_record, right_record = pair
        if left_record is _MISSING:
            if not isinstance(right_record, StepRecord):
                raise TypeError("right trace must contain only StepRecord values")
            difference = TraceDifference("record", None, "present")
            yield TraceDivergence(position, None, right_record, (difference,))
            continue
        if right_record is _MISSING:
            if not isinstance(left_record, StepRecord):
                raise TypeError("left trace must contain only StepRecord values")
            difference = TraceDifference("record", "present", None)
            yield TraceDivergence(position, left_record, None, (difference,))
            continue
        if not isinstance(left_record, StepRecord) or not isinstance(right_record, StepRecord):
            raise TypeError("traces must contain only StepRecord values")
        differences = compare_step_records(left_record, right_record)
        if differences:
            yield TraceDivergence(position, left_record, right_record, differences)


def first_trace_divergence(
    left: Iterable[StepRecord], right: Iterable[StepRecord]
) -> TraceDivergence | None:
    """Return the first unequal aligned position, or ``None`` for equal traces."""

    return next(iter_trace_divergences(left, right), None)


def iter_session_steps(session: DebugSession, *, max_steps: int) -> Iterator[StepRecord]:
    """Yield a finite number of live session boundaries without buffering them."""

    if not isinstance(session, DebugSession):
        raise TypeError("session must be a DebugSession")
    if type(max_steps) is not int or max_steps <= 0:
        raise ValueError("max_steps must be a positive integer")
    for _ in range(max_steps):
        yield session.step()


def first_session_divergence(
    left: DebugSession,
    right: DebugSession,
    *,
    max_steps: int,
) -> TraceDivergence | None:
    """Advance two sessions in lockstep until they differ or the finite budget ends."""

    return first_trace_divergence(
        iter_session_steps(left, max_steps=max_steps),
        iter_session_steps(right, max_steps=max_steps),
    )


def step_record_to_dict(record: StepRecord) -> dict[str, object]:
    """Return the versioned JSON-compatible representation of one record."""

    if not isinstance(record, StepRecord):
        raise TypeError("record must be a StepRecord")
    instruction = record.instruction
    encoded: dict[str, object] = {
        "version": TRACE_SCHEMA_VERSION,
        "sequence": record.sequence,
        "kind": record.kind.value,
        "cycles": record.cycles,
        "instruction": None
        if instruction is None
        else {
            "address": instruction.address,
            "data": instruction.data.hex(),
            "mnemonic": instruction.mnemonic,
            "operands": list(instruction.operands),
        },
        "before": _state_to_dict(record.before),
        "after": _state_to_dict(record.after),
    }
    if record.accesses is not None:
        encoded["accesses"] = [list(access) for access in record.accesses]
    return encoded


def step_record_from_dict(
    value: object, *, record_type: type[StepRecord] = StepRecord
) -> StepRecord:
    """Reconstruct one strictly validated record from its versioned representation."""

    root = _require_object(value, "record")
    required = {"version", "sequence", "kind", "cycles", "instruction", "before", "after"}
    _require_keys(root, "record", required | ({"accesses"} & set(root)))
    version = root["version"]
    if type(version) is not int or version != TRACE_SCHEMA_VERSION:
        raise ValueError(f"unsupported trace schema version: {version!r}")
    sequence = root["sequence"]
    if type(sequence) is not int or sequence < 0:
        raise ValueError("sequence must be a non-negative integer")
    cycles = root["cycles"]
    if type(cycles) is not int or cycles <= 0:
        raise ValueError("cycles must be a positive integer")
    kind_value = root["kind"]
    if type(kind_value) is not str:
        raise ValueError("kind must be a string")
    try:
        kind = record_type.kind_type(kind_value)
    except ValueError as exc:
        raise ValueError(f"unsupported boundary kind: {kind_value!r}") from exc

    return record_type(
        sequence=sequence,
        kind=kind,
        before=_state_from_dict(root["before"], "before", record_type.state_type),
        after=_state_from_dict(root["after"], "after", record_type.state_type),
        cycles=cycles,
        instruction=_instruction_from_dict(root["instruction"], record_type),
        accesses=_accesses_from_list(root["accesses"]) if "accesses" in root else None,
    )


def write_trace(records: Iterable[StepRecord], stream: TextIO) -> int:
    """Write records incrementally as deterministic JSON Lines and return the count."""

    if not callable(getattr(stream, "write", None)):
        raise TypeError("stream must provide write()")
    count = 0
    for record in records:
        encoded = json.dumps(step_record_to_dict(record), separators=(",", ":"), sort_keys=True)
        stream.write(f"{encoded}\n")
        count += 1
    return count


def read_trace(
    stream: TextIO, *, record_type: type[StepRecord] = StepRecord
) -> Iterator[StepRecord]:
    """Yield strictly validated records lazily from a JSON Lines text stream."""

    if not callable(getattr(stream, "__iter__", None)):
        raise TypeError("stream must be iterable")
    for line_number, line in enumerate(stream, start=1):
        if type(line) is not str:
            raise TypeError("trace stream must yield strings")
        if not line.strip():
            continue
        try:
            value = json.loads(line)
            yield step_record_from_dict(value, record_type=record_type)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid trace record at line {line_number}: {exc}") from exc


def _append(
    differences: list[TraceDifference], path: str, left: TraceValue, right: TraceValue
) -> None:
    if left != right:
        differences.append(TraceDifference(path, left, right))


@cache
def _state_fields(state_type: type) -> tuple[str, ...]:
    return tuple(field.name for field in fields(state_type))


def _compare_state(
    differences: list[TraceDifference], prefix: str, left: object, right: object
) -> None:
    if left == right:
        # The common case in a lockstep diff: one tuple comparison instead of
        # walking the fields.
        return
    for name in _state_fields(type(left)):
        _append(differences, f"{prefix}.{name}", getattr(left, name), getattr(right, name))


def _compare_instruction(
    differences: list[TraceDifference],
    left: Instruction | None,
    right: Instruction | None,
) -> None:
    if left is None or right is None:
        _append(
            differences,
            "instruction",
            None if left is None else "present",
            None if right is None else "present",
        )
        return
    _append(differences, "instruction.address", left.address, right.address)
    _append(differences, "instruction.data", left.data.hex(), right.data.hex())
    _append(differences, "instruction.mnemonic", left.mnemonic, right.mnemonic)
    _append(differences, "instruction.operands", left.operands, right.operands)


def _access_texts(accesses: tuple[tuple[str, int, int], ...], width: int) -> tuple[str, ...]:
    return tuple(f"{kind} {address:0{width}X}={value:02X}" for kind, address, value in accesses)


def _accesses_from_list(value: object) -> tuple[tuple[str, int, int], ...]:
    if type(value) is not list or not all(
        type(item) is list and len(item) == 3 and type(item[0]) is str for item in value
    ):
        raise ValueError("accesses must be a list of [kind, address, value] entries")
    return tuple((kind, address, data) for kind, address, data in value)


def _state_to_dict(state: object) -> dict[str, int | bool | None]:
    return {name: getattr(state, name) for name in _state_fields(type(state))}


def _state_from_dict(value: object, name: str, state_type: type) -> object:
    encoded = _require_object(value, name)
    _require_keys(encoded, name, set(_state_fields(state_type)))
    try:
        return state_type(**encoded)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {name} CPU state: {exc}") from exc


_INSTRUCTION_REQUIRED = {"address", "data"}
_INSTRUCTION_TEXT = {"mnemonic", "operands"}


def _instruction_from_dict(value: object, record_type: type[StepRecord]) -> Instruction | None:
    """Decode a record's instruction from its bytes; keep the text the record gives.

    A trace written by this package carries ``mnemonic`` and ``operands``. An
    external producer (a core in another language) may omit both, supplying only
    ``address`` and ``data``; the text is then this package's own disassembly, so a
    port never has to reproduce its formatting. Either way the mode, target and
    documented flag come from decoding the bytes, so a record read back equals the
    record written.
    """

    if value is None:
        return None
    encoded = _require_object(value, "instruction")
    keys = set(encoded)
    if keys != _INSTRUCTION_REQUIRED and keys != _INSTRUCTION_REQUIRED | _INSTRUCTION_TEXT:
        _require_keys(encoded, "instruction", _INSTRUCTION_REQUIRED | _INSTRUCTION_TEXT)
    data = encoded["data"]
    if type(data) is not str:
        raise ValueError("instruction.data must be a hexadecimal string")
    try:
        instruction_data = bytes.fromhex(data)
    except ValueError as exc:
        raise ValueError("instruction.data must be a hexadecimal string") from exc
    address = encoded["address"]
    mask = record_type.address_mask
    if type(address) is not int or not 0 <= address <= mask:
        width = 4 if mask <= 0xFFFF else 6
        raise ValueError(
            f"instruction.address must be an integer in range 0x{0:0{width}X}..0x{mask:X}"
        )
    try:
        derived = record_type.decode(instruction_data, address)
    except ValueError as exc:
        raise ValueError(f"instruction.data is not a decodable encoding: {exc}") from exc
    if derived.data != instruction_data:
        raise ValueError(
            f"instruction.data {data!r} is not exactly one instruction "
            f"(decoded {derived.data.hex()!r})"
        )
    if "mnemonic" not in encoded:
        return derived
    operands = encoded["operands"]
    if type(operands) is not list or not all(type(operand) is str for operand in operands):
        raise ValueError("instruction.operands must be a list of strings")
    try:
        return replace(derived, mnemonic=encoded["mnemonic"], operands=tuple(operands))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid instruction: {exc}") from exc


def _require_object(value: object, name: str) -> dict[str, object]:
    if type(value) is not dict or not all(type(key) is str for key in value):
        raise ValueError(f"{name} must be an object with string keys")
    return value


def _require_keys(value: dict[str, object], name: str, expected: set[str]) -> None:
    actual = set(value)
    if actual != expected:
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        details = []
        if missing:
            details.append(f"missing={missing}")
        if unknown:
            details.append(f"unknown={unknown}")
        raise ValueError(f"{name} fields do not match schema ({', '.join(details)})")


__all__ = [
    "TRACE_SCHEMA_VERSION",
    "TraceDifference",
    "TraceDivergence",
    "TraceValue",
    "compare_step_records",
    "first_session_divergence",
    "first_trace_divergence",
    "iter_session_steps",
    "iter_trace_divergences",
    "read_trace",
    "step_record_from_dict",
    "step_record_to_dict",
    "write_trace",
]
