"""Search may use several processor threads, but never more than it was given.

Reranking is nearly all of a search's time and was held to one thread. The limit
is now a ceiling: it speeds up the server, and leaves the eval harness's
one-thread pin (which keeps its runs reproducible) alone.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

from search import retrieval_stack as rs  # noqa: E402


@pytest.mark.parametrize("available, setting, expected", [
    (6, None, 4),     # a normal machine: the default ceiling
    (2, None, 2),     # fewer cores than the ceiling
    (1, None, 1),     # the eval harness's pin survives
    (6, "2", 2),      # RS_THREADS lowers it
    (6, "12", 6),     # ... and cannot raise it past what torch has
    (6, "0", 1),      # never below one
])
def test_thread_ceiling(monkeypatch, tmp_path, available, setting, expected):
    asked = []
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        get_num_threads=lambda: available, set_num_threads=asked.append))
    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(CrossEncoder=lambda path: "reranker"))
    if setting is None:
        monkeypatch.delenv("RS_THREADS", raising=False)
    else:
        monkeypatch.setenv("RS_THREADS", setting)
    model = tmp_path / "models" / "ms-marco-MiniLM-L-6-v2"
    model.mkdir(parents=True)
    (model / "config.json").write_text("{}")

    stack = rs.RetrievalStack.__new__(rs.RetrievalStack)
    stack.kb_root, stack.cfg = tmp_path, rs.RetrievalConfig()
    stack._reranker, stack._reranker_failed = None, False
    stack._load_reranker()

    assert asked == [expected]
    assert stack._reranker == "reranker"
