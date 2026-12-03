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

### Branch `cbm-variants` (SO, SYNC, `MOS6510`, `MOS7501`, `MOS8501`)

Measured 2026-12-02 in a worktree of `cbm-variants` at `5e403d7` plus the
docs and `scripts/seeded_faults.py` commit (no source or test changed after
`5e403d7`), corpora linked from the shared checkout's fetched copies, under
`nice -n 10 taskset -c 24-31`, PyPy with `PYPY_GC_NURSERY=1M`.

| Rung | Command | `cf77325` (main) | branch |
| --- | --- | --- | --- |
| Quick loop, CPython 3.14 | `pytest -m "not slow"` | 1450 passed, 514 deselected | 1608 passed, 514 deselected |
| Quick loop, PyPy 3.11 | same | (not run) | 1608 passed, 514 deselected |
| Slow corpus, PyPy 3.11 (full SingleStepTests both sets, Dormann, decimal) | `pytest -m slow` | 514 passed (4 min 4 s) | 514 passed (4 min 31 s) |
| Seeded faults (port DDR mask, pin mask, reset; SO late-V x3; SYNC phase x2) | `python scripts/seeded_faults.py WORK_DIR` | | 8 of 8 caught |

The 158 new quick tests: `tests/test_so_sync.py` (128, including the
perfect6502 tables), `tests/test_variants.py` (25, including a 6510 run of
a SingleStepTests sample), and six new public names in
`tests/test_public_api.py`. The slow count is unchanged: no existing row's
bus trace moved.

## Branches and worktrees

- `main` is the line; it matched `origin/main` (`828b619`) on 2026-12-02,
  plus `cf77325` (docs) locally.
- `cbm-variants` (from `cf77325`): SO, SYNC and the I/O-port rows for the
  Commodore and Acorn boards (docs/variants.md). Local only, for Aubrey to
  review, push and merge.
- `dma-stall` (`81e0eb6`) is kept as history: its one change beyond main,
  `docs/provenance.md`, was carried onto main as a new commit. Retirable.
- Worktrees `/data/emu/6502-python-frame` (`cpu-frame`) and
  `/data/emu/6502-python-tooling` (`tooling-hooks`): both branches are merged
  in `origin/main` (PR #8, #9). Retirable with `git worktree remove`
  (Aubrey's call; `6502-python-frame` holds two untracked test-vector
  folders).

## Owed

- SPDX headers on source files (provenance.md, "Owed").
- Later variant requests, recorded not built: `MOS6510T`, `MOS8502`, the 6504
  package row, the 6509 (docs/variants.md).
- csdb.dk, set aside for the site's wishes, is still the NMS host in
  `scripts/fetch_reference_docs.py` (provenance.md, "Since wave 1").
