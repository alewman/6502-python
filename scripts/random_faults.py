# SPDX-License-Identifier: MIT
"""Measure the quick tests: change one token of the package at random, run them, and say what they
notice.

    python scripts/random_faults.py 31122026 200          # seed, how many
    python scripts/random_faults.py 31122026 200 --list   # only show the changes
    python scripts/random_faults.py 1 50 --file _alu.py   # from one file only

A change is a comparison, an arithmetic or logic operator, ``and``/``or``, ``not``, ``min``/``max``,
``any``/``all``, ``True``/``False`` or ``continue`` turned into a neighbour, or an integer made one
larger, one smaller or half as large. Annotations are left alone. The same seed on the same source
draws the same list.

Each change runs in a copy of the repository without the fetched corpora. The verdicts:

    CAUGHT      a test failed; the line names the first one
    MISSED      every test passed
    BREAKS      the package no longer imports, which says nothing about the tests
    NOT JUDGED  the tests hung, were killed, or none ran

The control is the same run with nothing changed, before and after; it has to pass, or the script
stops with no figures."""

from __future__ import annotations

import argparse
import ast
import io
import os
import random
import shutil
import subprocess
import sys
import tempfile
import tokenize
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import SimpleQueue

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = Path("src/sixfiveohtwo")
SECONDS = 60  # far more than the quick tests need
#: Not copied: what the fetch scripts bring (.gitignore), and what a run leaves behind.
LEFT_OUT = {
    ".git", ".venv", "venv", "reference", "tests/6502_test_vectors", "tests/dormann",
}  # fmt: skip

COMPARISONS = {
    "<": ["<=", ">"], "<=": ["<", ">="], ">": [">=", "<"], ">=": [">", "<="],
    "==": ["!="], "!=": ["=="],
}  # fmt: skip
OPERATORS = COMPARISONS | {
    "+": ["-"], "-": ["+"], "*": ["+"], "/": ["*"], "//": ["*"], "<<": [">>"], ">>": ["<<"],
    "&": ["|", "^"], "|": ["&", "^"], "^": ["|", "&"], "~": ["-"], "+=": ["-="], "-=": ["+="],
    "^=": ["|="], "|=": ["&="], ">>=": ["<<="], "<<=": [">>="], "**": ["*"], "%": ["+"],
}  # fmt: skip
NAMES = {
    "True": ["False"], "False": ["True"], "and": ["or"], "or": ["and"], "not": [""],
    "min": ["max"], "max": ["min"], "any": ["all"], "continue": ["pass"],
}  # fmt: skip

Change = tuple[str, int, int, str, str]  # file, line, column, old token, new token


def annotations(tree: ast.AST) -> set[tuple[int, int]]:
    places = set()
    for node in ast.walk(tree):
        for name in ("annotation", "returns"):
            found = getattr(node, name, None)
            if isinstance(found, ast.AST):
                for line in range(found.lineno, found.end_lineno + 1):
                    first = found.col_offset if line == found.lineno else 0
                    last = found.end_col_offset if line == found.end_lineno else 200
                    places |= {(line, column) for column in range(first, last)}
    return places


def numbers(text: str) -> list[str]:
    value = int(text, 0)
    show = hex if text.lower().startswith("0x") else str
    out = [show(value + 1)]
    if value:
        out.append(show(value - 1))
    if value > 2:
        out.append(show(value // 2))
    return out


def replacements(token: tokenize.TokenInfo, before: tokenize.TokenInfo) -> list[str]:
    text = token.string
    if token.type == tokenize.OP:
        if text == "*" and before.string in "(,{[":
            return []  # an unpacking or a keyword-only mark
        if text == "-" and before.type == tokenize.OP and before.string not in ")]":
            return [""]  # a sign
        return OPERATORS.get(text, [])
    if token.type == tokenize.NAME:
        return NAMES.get(text, [])
    return numbers(text) if token.type == tokenize.NUMBER else []


def changes() -> list[Change]:
    out = []
    for path in sorted((ROOT / PACKAGE).glob("*.py"), key=lambda path: path.name):
        source = path.read_text(encoding="utf-8")
        skipped = annotations(ast.parse(source))
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
        for before, token in zip([tokens[-1], *tokens], tokens, strict=False):
            if token.start in skipped:
                continue
            place = (path.name, *token.start, token.string)
            out += [(*place, new) for new in replacements(token, before) if new != token.string]
    return out


def left_out(folder: str, names: list[str]) -> list[str]:
    inside = Path(folder).relative_to(ROOT)
    return [n for n in names if (inside / n).as_posix() in LEFT_OUT or n == "__pycache__"]


def run(copy: Path, *arguments: str) -> subprocess.CompletedProcess | None:
    """Python in the copy; None if it hangs."""
    environment = os.environ | {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(copy / "src")}
    command = [sys.executable, *arguments]
    try:
        return subprocess.run(
            command,
            cwd=copy,
            env=environment,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None


def quick_tests(copy: Path) -> tuple[str, str]:
    """The verdict and what stands behind it."""
    done = run(copy, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-m", "not slow")
    if done is None:
        return "NOT JUDGED", f"no answer in {SECONDS} s"
    if done.returncode == 0:
        return "MISSED", ""
    for line in done.stdout.splitlines():
        if line.startswith(("FAILED ", "ERROR ")) and done.returncode in (1, 2):
            return "CAUGHT", line.split(" ", 1)[1].split(" - ")[0]
    if done.returncode == 4 and "while loading conftest" in done.stderr:
        return "CAUGHT", "tests/conftest.py does not load"
    return "NOT JUDGED", f"pytest ended with {done.returncode}"


def judge(change: Change, copies: SimpleQueue) -> tuple[str, str]:
    name, line, column, old, new = change
    copy = copies.get()
    path = copy / PACKAGE / name
    source = path.read_text(encoding="utf-8")
    try:
        lines = source.splitlines(keepends=True)
        text = lines[line - 1]
        assert text[column:].startswith(old)
        lines[line - 1] = text[:column] + new + text[column + len(old) :]
        path.write_text("".join(lines), encoding="utf-8")
        module = f"{PACKAGE.name}.{path.stem}".removesuffix(".__init__")
        imported = run(copy, "-c", f"import {PACKAGE.name}, {module}")
        if imported is None:
            return "NOT JUDGED", f"the import gave no answer in {SECONDS} s"
        if imported.returncode:
            return "BREAKS", (imported.stderr.strip().splitlines() or ["no message"])[-1]
        return quick_tests(copy)
    finally:
        path.write_text(source, encoding="utf-8")
        copies.put(copy)


def control(copy: Path, when: str) -> None:
    verdict, detail = quick_tests(copy)
    if verdict != "MISSED":
        sys.exit(f"control {when}: the tests do not pass unchanged ({verdict} {detail})")
    print(f"control {when}: the tests pass", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("seed", type=int)
    parser.add_argument("count", type=int)
    parser.add_argument("--list", action="store_true", help="show the changes, run nothing")
    parser.add_argument("--file", help="only this file of the package")
    parser.add_argument("--workers", type=int, default=3)
    options = parser.parse_args()
    possible = [c for c in changes() if options.file in (None, c[0])]
    if not possible or options.count < 1:
        sys.exit("NOT JUDGED: nothing to change")
    drawn = random.Random(options.seed).sample(possible, min(options.count, len(possible)))
    names = [f"{n}:{line}:{at}: {old} -> {new or 'nothing'}" for n, line, at, old, new in drawn]
    if options.list:
        print("\n".join(names))
        return 0
    with tempfile.TemporaryDirectory() as folder:
        copies: SimpleQueue = SimpleQueue()
        for number in range(options.workers):
            copy = Path(folder, str(number))
            shutil.copytree(ROOT, copy, ignore=left_out)
            copies.put(copy)
        control(copy, "before")
        with ThreadPoolExecutor(options.workers) as pool:
            verdicts = []
            judged = pool.map(lambda change: judge(change, copies), drawn)
            for name, verdict in zip(names, judged, strict=True):
                verdicts.append(verdict[0])
                print(f"{verdict[0]:10} {name}  {verdict[1]}".rstrip(), flush=True)
        control(copy, "after")
    counts = ", ".join(
        f"{verdicts.count(kind)} {kind}" for kind in ("CAUGHT", "MISSED", "BREAKS", "NOT JUDGED")
    )
    print(f"seed {options.seed}, {len(drawn)} of {len(possible)} possible changes: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
