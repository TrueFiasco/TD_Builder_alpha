"""A built KB holds its whole vector index (ticket 06): Chroma puts an unsaved rest into the
index again at each start, and a search then finds something else from start to start."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

pytest.importorskip("chromadb")
np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kb_build"))
import common as C  # noqa: E402


def _write(vdb, n, batch=128):
    vectors = np.random.default_rng(3).normal(size=(n, 16)).astype("float32")
    return C.write_collection(vdb, "made_up", [f"id{i}" for i in range(n)], vectors,
                              [f"text {i}" for i in range(n)], [{"n": i} for i in range(n)], batch)


def _saved(vdb):
    db = sqlite3.connect(vdb / "chroma.sqlite3")
    try:
        return dict(db.execute("SELECT s.scope, m.seq_id FROM max_seq_id m JOIN segments s ON s.id = m.segment_id"))
    finally:
        db.close()


@pytest.mark.parametrize("n", [3, 127, 128, 129, 300, 512])
def test_the_index_is_saved_up_to_the_last_chunk(tmp_path, n):
    assert _write(tmp_path, n) == n
    saved = _saved(tmp_path)
    assert saved["VECTOR"] == saved["METADATA"]


@pytest.mark.parametrize("n", [1, 2])
def test_a_collection_too_small_for_an_index_is_written(tmp_path, n):
    assert _write(tmp_path, n) == n


def test_every_chunk_keeps_its_own_text_and_number(tmp_path):
    import chromadb
    _write(tmp_path, 300)
    got = chromadb.PersistentClient(path=str(tmp_path)).get_collection("made_up").get()
    assert sorted(zip(got["ids"], got["documents"], (m["n"] for m in got["metadatas"]))) == sorted(
        (f"id{i}", f"text {i}", i) for i in range(300))


def test_an_index_that_is_not_saved_whole_stops_the_build(tmp_path, monkeypatch):
    import chromadb
    real = chromadb.PersistentClient

    class Forgetful:                    # as Chroma does it when not told otherwise
        def __init__(self, path):
            self.client = real(path=path)

        def create_collection(self, name, metadata=None):
            return self.client.create_collection(name)

    monkeypatch.setattr(chromadb, "PersistentClient", Forgetful)
    with pytest.raises(RuntimeError, match="only up to"):
        _write(tmp_path, 1300)
