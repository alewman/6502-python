# SPDX-License-Identifier: MIT
import io

import pytest

from scripts import fetch_reference_docs


class _Interrupted(io.BytesIO):
    def read(self, size=-1):
        if chunk := super().read(size):
            return chunk
        raise ConnectionResetError("connection lost")


def test_an_interrupted_download_leaves_no_file_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reference_docs, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(
        fetch_reference_docs.urllib.request,
        "urlopen",
        lambda request, timeout: _Interrupted(b"half a document"),
    )
    with pytest.raises(SystemExit, match="unable to download"):
        fetch_reference_docs.fetch("PM", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_mismatch_says_what_to_do(tmp_path):
    (tmp_path / fetch_reference_docs.DOCUMENTS["PM"][1]).write_bytes(b"half a document")
    with pytest.raises(SystemExit, match="delete it and run this script again"):
        fetch_reference_docs.fetch("PM", tmp_path)
