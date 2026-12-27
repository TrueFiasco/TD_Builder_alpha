"""A built KB holds its whole vector index (ticket 06): Chroma puts an unsaved rest into the
index again at each start, and a search then finds something else from start to start. And
the index looks far enough to find the nearest chunks, wherever the KB is opened."""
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


def test_a_search_in_a_new_process_reads_the_build_s_setting(tmp_path):
    """The server opens the collection without a word about it, in a process of its own."""
    import subprocess
    _write(tmp_path, 300)
    out = subprocess.run(
        [sys.executable, "-c", "import chromadb, sys; print(chromadb.PersistentClient(path=sys.argv[1])"
         ".get_collection('made_up').configuration_json['hnsw']['ef_search'])", str(tmp_path)],
        capture_output=True, text=True, check=True).stdout
    assert int(out) == C.INDEX_SEARCH_EF > 100


def test_the_nearest_chunks_are_found(tmp_path):
    """Vectors on which Chroma's own 100 misses some of the nearest 40."""
    import chromadb
    n, rng = 6000, np.random.default_rng(5)
    vectors = rng.normal(size=(n, 64)).astype("float32")
    asked = rng.normal(size=(20, 64)).astype("float32")
    C.write_collection(tmp_path / "ours", "made_up", [str(i) for i in range(n)], vectors,
                       ["t"] * n, [{"n": i} for i in range(n)])
    nearest = [set(map(str, np.argsort(((vectors - q) ** 2).sum(1))[:40])) for q in asked]

    def missed(coll):
        got = coll.query(query_embeddings=asked.tolist(), n_results=40)["ids"]
        return sum(len(want - set(ids)) for want, ids in zip(nearest, got))

    plain = chromadb.PersistentClient(path=str(tmp_path / "plain")).create_collection("made_up")
    for i in range(0, n, 1000):
        plain.add(ids=[str(k) for k in range(i, i + 1000)], embeddings=vectors[i:i + 1000].tolist())
    ours = missed(chromadb.PersistentClient(path=str(tmp_path / "ours")).get_collection("made_up"))
    theirs = missed(plain)
    assert ours * 4 < theirs, (ours, theirs)


def test_a_chroma_that_drops_the_setting_stops_the_build(tmp_path, monkeypatch):
    import chromadb
    real = chromadb.PersistentClient

    class Deaf:
        def __init__(self, path):
            self.client = real(path=path)

        def create_collection(self, name, metadata=None):
            return self.client.create_collection(
                name, metadata={k: v for k, v in metadata.items() if k != "hnsw:search_ef"})

    monkeypatch.setattr(chromadb, "PersistentClient", Deaf)
    with pytest.raises(RuntimeError, match="ef_search is 100"):
        _write(tmp_path, 300)
