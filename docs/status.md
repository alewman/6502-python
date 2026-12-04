<!-- SPDX-License-Identifier: MIT -->
# Status

Every rung, its command, its count, and the commit and date it was measured
(emulator-lineage `docs/methodology.md`, "Documents"). Tier: `x-python`, the
specification of the NMOS 6502 and the RP2A03. The detail of each judge is in
[validation.md](validation.md); where each behaviour came from is in
[provenance.md](provenance.md).

## Rungs

Interpreters: PyPy 3.11 (7.3.20) and CPython 3.14.4, on the shared Linux
machine (three CPUs, under `nice`). SingleStepTests and Dormann's programs
were fetched with `scripts/fetch_test_vectors.py` and
`scripts/fetch_dormann_tests.py` (pins in validation.md); none were skipped.

| Rung | Command | Count | Commit, date |
| --- | --- | --- | --- |
| Whole suite, PyPy | `nice pytest -q` (`slow` included: the full SingleStepTests corpus and both Dormann programs) | 1964 passed, 0 skipped (5 min 34 s) | `828b619`, 2026-12-02 |
| Whole suite, CPython | `nice pytest -q` | 1964 passed, 0 skipped (6 min 1 s) | `828b619`, 2026-12-02 |
| SingleStepTests 65x02, full (inside the suite) | `pytest -m slow tests/test_single_step_tests.py` | 2,560,000 of 2,560,000 cases a set, bus included | `828b619`, 2026-12-02 |
| Dormann functional and Clark decimal (inside the suite) | `pytest -m slow tests/test_dormann.py` | success trap `$3469`; decimal ERROR = 0 | `828b619`, 2026-12-02 |

The suite ran on `828b619` with only `docs/` changed on top (this file and
provenance.md), so the counts hold for the commit that adds them.

## Branches and worktrees

- `main` is the line; it matched `origin/main` (`828b619`) on 2026-12-02.
- `dma-stall` (`81e0eb6`) is kept as history: its one change beyond main,
  `docs/provenance.md`, was carried onto main as a new commit. Retirable.
- Worktrees `6502-python-frame` (`cpu-frame`) and `6502-python-tooling`
  (`tooling-hooks`): both branches are merged in `origin/main` (PR #8, #9).
  Retired 2026-12-04 by moving them aside (not removed) to
  `/data/backup/worktrees-retired-2026-12-04/`, still registered
  (`git worktree list`); the branches are kept. The two untracked
  test-vector folders in `-frame` were symlinks to this checkout's own
  git-ignored `tests/6502_test_vectors` and `tests/dormann`.

## Owed

- SPDX headers on source files (provenance.md, "Owed").
- csdb.dk, set aside for the site's wishes, is still the NMS host in
  `scripts/fetch_reference_docs.py` (provenance.md, "Since wave 1").
