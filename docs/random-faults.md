<!-- SPDX-License-Identifier: MIT -->
# Random faults: what the quick tests notice

`scripts/random_faults.py` changes one thing in the package at random, runs the quick tests
(`pytest -m "not slow"`, nothing fetched) and says what they noticed. It measures the tests, not
the core: a missed change is either one that nothing can see or a gap in the tests. Since
2026-12-31 two kinds of change are in one list: one token (an operator, a number, `and` for `or`),
and a slip of thought (a statement removed, a name or an attribute taken for the one most like it).

## The figures, both kinds of change (2026-12-31)

| List | Tests | Caught | Missed | Does not import |
| --- | --- | ---: | ---: | ---: |
| seed 20270105, 100 changes, the first list | as at `789f992`, the round below | 79 | 1 | 20 |
| the same 100 | as at `e309030` | 48 | 32 | 20 |
| **seed 31122029, 200 changes, drawn once after the new tests** | with the new tests | **168** | **5** | 27 |
| the same 200 | as at `789f992` | 168 | 5 | 27 |
| the same 200 | as at `e309030` | 124 | 49 | 27 |
| seed 31122029 again, 200 changes, on this repository's source (`f6a1890`) | with the new tests | 165 | 6 | 29 |

The last line was run where the package is kept: 5,128 possible changes, CPython 3.14.4. The lines
above it are the author's, on their own copy, out of 5,088 possible changes (5,082 for the first
list), CPython 3.13: `789f992` is that copy's commit of the first round, here `1de4a39`, and
its `console.py` is the one before `bf7e828`, so the same seed draws another list here. All on
Linux; the control passed before and after each list.

The new tests (`test_left_behind.py`) do not show in the author's closing list: they answer 21
changes found by trying every slip of thought once, and the list met none of them. What was left before was rare, but not harmless: a branch that remembered an earlier
instruction's stall, `polled_i` left after an entry, a divergence with the wrong record on one side.
Reading the misses also showed one fault of the core: a state with `skipped_poll` and a request
pending took the interrupt at the next boundary, which [cpu-state.md](cpu-state.md) denies. It had
been found and mended here the day before (`8f97d97`).

The five misses of the author's list change nothing that can be observed: two are `^`
for `|` between bits that never meet (`_undocumented.py:88`, `_loads.py:73`), two remove a check whose error comes from the next
one (`trace.py:212`, `:251`), and one only takes the longer way to the same check (`trace.py:350`).
Nor do the six of the last line: five are `^` for `|` between bits that never meet (`_loads.py:92`,
`_undocumented.py:32`, `:108`, `:127`, `:147`), and `console.py:464` prints `maximum` where it
equals `minimum`.

Every slip of thought and every token of `_dispatch.py` and `frame.py` has been tried once and the
misses read (the other tokens in the round below), so the closing list is not independent of that
reading. One of those left is this core's own answer: `note_stall()` called once and not again
(`_control.py:37`), which [start-here.md](start-here.md) does not describe.

## The figures of 2026-12-30, tokens only

| List | Tests | Caught | Missed | Does not import |
| --- | --- | ---: | ---: | ---: |
| seed 20270103, 100 changes, the first list | as at `e309030` | 40 | 33 | 27 |
| **seed 31122026, 200 changes, drawn once after the new tests were written** | with the new tests | **155** | **9** | 36 |
| the same 200 | as at `e309030` | 101 | 63 | 36 |

CPython 3.13 on Linux, 2026-12-30, on the source of `e309030`; the control passed before and after
each list. The same seed draws another list once a file of the package changes, as `console.py`
and `frame.py` since have. The second line is the one to quote: 155 of the 164 that import. The
changes that do not import are nearly all in the opcode table, whose other tables are built from it
at import. The old tests' figures are theirs with nothing fetched: 100 cases an opcode of
SingleStepTests join the quick loop once that is.

Between the two lists every possible change to the files other than `_dispatch.py` was tried once,
2,131 of them, and the misses were read; the new tests come from there. The closing list was drawn
from the same source, so it is not independent of that reading.

All 9 misses of the closing list change nothing that can be observed:

- eight turn `|` into `^` between parts of P, or of a shifted byte, that share no bit
  (`_alu.py:111` and `:131`, `_loads.py:67`, `_shifts.py:17` and `:31`, `_undocumented.py:32`,
  `:80` and `:96`);
- `trace.py:95` moves the limit between a 16-bit and a 24-bit address by one, and no part lies
  between.

## Where the new tests' values come from

| Test | Values |
| --- | --- |
| `test_sst_extract.py` | the SingleStepTests corpus (emulator-derived), a small part in `sst_extract.txt`; the choice of cases never looks at this core |
| `test_arithmetic.py` | the definitions of the flags in [start-here.md](start-here.md), worked out from signed and decimal numbers, over every pair of operands |
| `test_bus_cycles.py` | the table of cycles in start-here.md, with numbers put in, across a page and round the ends of page zero and of memory |
| `test_requests_between_steps.py` | [cpu-state.md](cpu-state.md) and start-here.md, "Reset and interrupts": the four request methods from every state the poll can leave |
| `test_undocumented.py` | [undocumented-behavior.md](undocumented-behavior.md): SLO, RLA, SRE, RRA, DCP and ISC beside the two documented instructions each stands for, the others from their description |
| `test_disasm_listing.py` | a listing of the 256 opcodes, typed out and then compared cell by cell with PM Appendix D (pp. D-2 to D-5) and NMS (p. 1 and each opcode's own table) on 2026-12-30: no cell was wrong |
| `test_left_behind.py` | start-here.md "Reset and interrupts", cpu-state.md, [trace-schema.md](trace-schema.md): what a step, a stall or a state must not leave for the next |
| `test_tool_limits.py` | the limits that the messages, the help and docs/ state. The console's exact lines have no source but the console, and are marked "as printed" |

## What this does not measure

- Changes in one place only. A rule that is missing altogether, or wrong in the corpus and in the
  documents here too, is not found this way.
- Dormann's and Clark's programs and the full corpus are not in the quick tests and took no part.
