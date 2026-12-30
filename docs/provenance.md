<!-- SPDX-License-Identifier: MIT -->
# Provenance

Where each part of this core's behaviour came from, the licence of that
source, and a verdict. Written for the family's provenance audit (wave 1,
2026-11-13) against the rules in emulator-lineage's `docs/charter.md`
("Licences and provenance") and `docs/methodology.md` ("Provenance in
practice").

Verdicts: **clean** (own work from facts or permissive sources, cited),
**cite** (clean, but a source must be named or a notice kept), **rewrite**
(derived from code we may not take), **unclear** (what would settle it).

The audit read `origin/main` as it was then (`741419a`, which holds
`frame.py` and the tooling hooks) and every other branch's history. The
history rewrite of 2026-11-21 renamed that commit `828b619`, with an
identical tree (`git rev-parse 741419a^{tree} 828b619^{tree}` agree), so
the audit covers main's tree as it stands. This file was first committed on
the stale `dma-stall` branch (`81e0eb6`, whose parent predates the rewrite)
and was carried onto `main` as a new commit on 2026-12-02, with only the
commit names updated and the section "Since wave 1" added.

## Summary

No GPL or LGPL code, and no emulator source of any licence, informed the
core. Its behaviour comes from MOS's manuals, groepaz's *No More Secrets*,
the NESdev wiki and the Breaks wiki (facts, all cited in the code), checked
against SingleStepTests (MIT, fetched) and Klaus Dormann's programs (GPL-3.0,
fetched and run, never committed). Nothing third-party was committed when
the audit read it (all history checked: no binary, fixture or corpus file had
ever been added). Since 2026-12-30 one thing is: `tests/sst_extract.txt`, a
part of SingleStepTests, with its notice in [NOTICE.md](../NOTICE.md).

Counts: 15 clean, 1 cite, 0 rewrite, 0 unclear.

## The core

| Part | Behaviour from | Source licence | Verdict |
| --- | --- | --- | --- |
| `_core.py`: registers, P bits, fetch, every addressing mode's cycles and dummy accesses | MOS MCS6500 Programming Manual (PM) and Hardware Manual (HM) Appendix A; NMS "Unintended memory accesses" | manufacturer documents; NMS "free as in free beer, all rights reversed" | clean |
| `_alu.py` binary ADC/SBC, logic, compares | PM Appendix B | manufacturer document | clean |
| `_alu.py` NMOS decimal ADC/SBC and its flags | NMS "Unintended decimal mode" pp. 70-80 (its rules are backed by test programs run on real C64s, the VICE testprogs) | NMS as above; facts | clean |
| `_loads.py`, `_shifts.py` | PM Appendix B, HM Appendix A | manufacturer documents | clean |
| `_control.py`: branches, stack, JSR/RTS/RTI, BRK, reset | PM, HM, NMS | as above | clean |
| interrupt timing (`_control.py`, `frame.py`): poll at the end of the second-to-last cycle, CLI/SEI/PLP delay, NMI hijack | NESdev wiki "CPU interrupts" (prose; it cites the visual6502 transistor-level simulation) | wiki prose; facts | clean |
| `note_stall` / RDY behaviour (`frame.py`), `halted_address` (`_core.py`) | perfect6502 (MIT) run as a closed box by famicom-python; AccuracyCoin results on a console | MIT; run only | clean |
| `_undocumented.py`: all 105 undocumented opcodes, JAM, SHx/TAS with `dma_stalled` | NMS; ANE/LXA constant `$EE` is SingleStepTests' value and NMS's list | NMS; SST MIT (data) | clean |
| `_dispatch.py`: the 256-entry opcode, mode and cycle table | PM Appendix B/C (documented 151), NMS opcode matrix p. 1 (the other 105) | facts | clean |
| `cpu.py` `RP2A03`: decimal adjust cut | Breaks wiki (`BreakingNESWiki_DeepL/APU/core.md`), traced from a die photograph | wiki prose; facts | clean |
| `frame.py` (`CPUFrame`), `state.py` | own design; the rules above | MIT | clean |
| tooling: `debug.py`, `console.py` (z80-python's command set, same family, MIT), `disasm.py` (PM syntax, NMS names), `trace.py` | own work | MIT | clean |

## Tests, fixtures and scripts

| Part | Source | Licence / terms | Verdict |
| --- | --- | --- | --- |
| SingleStepTests 65x02 `6502` and `nes6502` sets @ `2f6980a2`, fetched by `scripts/fetch_test_vectors.py`, gitignored | Thomas Harte's generated corpus | MIT (GitHub licence field and repository) | clean (detector; data, never committed) |
| `tests/sst_extract.txt`: 1,955 of those cases, one a line, written by `scripts/derive_vector_extract.py`; which cases never depends on this core | the same corpus | MIT | **cite**: notice kept in [NOTICE.md](../NOTICE.md) |
| Klaus Dormann's 6502 functional test (Klaus2m5 @ `7954e2db`, prebuilt `.bin`) and Bruce Clark's decimal test (amb5l's ca65 port @ `966b1a35`), fetched and assembled by `scripts/fetch_dormann_tests.py`, gitignored; run in CI | Klaus Dormann; Bruce Clark | GPL-3.0 (both repositories' licence field) | clean: run as programs, never committed or redistributed (charter rule 6) |
| `tests/test_readability.py` page tables | read from PM and NMS text (`pdftotext`) | facts | clean |

`scripts/fetch_reference_docs.py` fetches PM, HM (archive.org scans) and NMS
(csdb.dk when audited; the Wayback Machine's copy of the same file since
2026-12-03, "Re-hosted pin" below) into the gitignored `reference/`; none is
committed.

## History

All branches searched (`git log --all -p`, added and deleted files, emulator
names, "transcribed", "port of", file extensions). The AFK-era first core
(deleted in `c9e101d`, renamed `69fd806` by the 2026-11-21 rewrite, same
diff) cited no outside code either. Nothing to act on.

## Since wave 1 (2026-12-02)

Checked when this file was carried onto `main`; not a new audit.

- **Author respect** (charter, licences point 8, added 2026-11-26 after this
  audit). None of the sources above is marked "set aside (author's wishes)"
  in emulator-lineage's `docs/sources.md` as of 2026-12-02: NESdev wiki,
  perfect6502, SingleStepTests, Dormann/Clark and the Breaks wiki (under the
  Visual2C02 / Breaknes row) are listed and usable; MOS's manuals and NMS
  have no row there yet. No fact here is known to come through furrtek's
  lineage. This was a check of the names against sources.md, not a fresh
  trace of each source's own sources.
- **Site wishes.** sources.md marks csdb.dk "set aside (site's wishes)"
  (its robots.txt blocks AI crawlers; noted 2026-11-26).
  On 2026-12-02 `scripts/fetch_reference_docs.py` still fetched NMS from
  csdb.dk (the file is pinned by SHA-256 there), and the question was left for
  the author to decide. Settled the next day: "Re-hosted pin" below.

## Owed (not provenance breaches)

- Done. As audited, no source file carried `SPDX-License-Identifier: MIT`
  (charter rule 2). Every code, test, script and CI file has carried it since
  `6be8db2` (2026-12-02).

## Re-hosted pin (2026-12-03)

- NMS (*No More Secrets* v0.99) was pinned from csdb.dk, which sources.md set aside for the
  site's wishes on 2026-11-26 (robots.txt blocks AI crawlers). `scripts/fetch_reference_docs.py`
  now fetches the Wayback Machine's copy (archive.org, snapshot 2025-12-07); its SHA-256 equals
  the 2026-09-21 pin (`d5f42bd5...`), checked by one fetch on 2026-12-03. The author's ruling the
  same day: copies of such documents on other hosts are fine for facts.

## How this was checked

`provenance_check.py` was not run: no permissive emulator source informed
this core, so there is no reference tree to compare against. The audit read
the repository's own comments, docs, fetch scripts and history, the NMS
licence page, and the GitHub licence field of each fetched repository. No
GPL source was opened.
