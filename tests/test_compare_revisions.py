# SPDX-License-Identifier: MIT
import subprocess

import pytest

from benchmarks import compare_revisions


@pytest.mark.parametrize(
    ("new", "message"), [("no-such-revision", "is not a commit"), ("HEAD", "two different")]
)
def test_a_bad_revision_leaves_no_worktree_behind(tmp_path, monkeypatch, new, message):
    def git(*arguments):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        command = ["git", "-C", str(tmp_path), *identity, "-c", "commit.gpgsign=false", *arguments]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "one")
    monkeypatch.setattr(compare_revisions, "REPO", tmp_path)

    with pytest.raises(SystemExit, match=message):
        compare_revisions.compare("HEAD", new, rounds=1, instructions=100)

    assert len(git("worktree", "list").splitlines()) == 1
