"""How many merged entries the search re-scores (ticket 06, build four).

HERMETIC: a search stack built without its KB, a made-up reranker and made-up chunks.

WHY. The search merges two lists of 40, and the cross-encoder scores only the first
`rerank_top` of the merged list; what stands behind that cut can never come up, however
well it answers. The cut was set to 45 when the KB held 6,332 chunks. Build four holds 7,949 (942
further parameter chunks, ticket 210), and they pushed the only right chunk of the labeled
question bi-10, "convert a SOP to a DAT to read geometry", from 34th to 55th in the merged
list: recall@5 of its category fell under the gate's floor. With 60 it is 3rd again.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

from search import retrieval_stack as rs  # noqa: E402


class _Reranker:
    """Rates one text far above the rest, and keeps what it was asked to score."""

    def __init__(self, best):
        self.best, self.scored = best, []

    def predict(self, pairs, show_progress_bar=False):
        self.scored = [text for _, text in pairs]
        return [12.0 if text == self.best else 2.0 for text in self.scored]


def _search(monkeypatch, best_at: int):
    """A search whose merged list is chunk 1, 2, ... 80; the answer is chunk `best_at`."""
    for k in ("RS_USE_ROUTER", "RS_USE_RERANK", "RS_USE_FLOOR", "RS_USE_DEDUP",
              "RS_USE_GRAPH", "RS_USE_BM25", "RS_RRF_PRIOR", "RS_RRF_K", "RS_DEBUG",
              "RS_DENSE_TOP", "RS_BM25_TOP"):
        monkeypatch.delenv(k, raising=False)
    st = rs.RetrievalStack.__new__(rs.RetrievalStack)
    st.cfg = rs.RetrievalConfig()
    st._reranker = _Reranker(f"text {best_at}")
    st._user = None
    # The two lists share no chunk, so the merged list takes one from each in turn.
    lists = [[{"id": f"c{n}", "content": f"text {n}", "metadata": {"type": "recipe", "name": f"r{n}"}}
              for n in range(first, 81, 2)] for first in (1, 2)]
    monkeypatch.setattr(st, "_dense", lambda q, k: lists[0][:k])
    monkeypatch.setattr(st, "_bm25_search", lambda q, k: lists[1][:k])
    monkeypatch.setattr(st, "_route", lambda q: {"named_op": None, "intents": set(),
                                                 "do_param_filter": False, "op_lookup": False})
    monkeypatch.setattr(st, "_inject_op_chunks", lambda route, pool: None)
    return st, st.search("convert a SOP to a DAT to read geometry", n_results=5)


def test_the_right_answer_at_the_55th_place_of_the_merged_list_comes_first(monkeypatch):
    monkeypatch.delenv("RS_RERANK_TOP", raising=False)
    _st, hits = _search(monkeypatch, best_at=55)
    assert hits[0]["content"] == "text 55"


def test_the_first_sixty_are_scored_and_no_more(monkeypatch):
    """Scoring is nearly all of a search's time, so the cut is also what a search costs."""
    monkeypatch.delenv("RS_RERANK_TOP", raising=False)
    st, hits = _search(monkeypatch, best_at=61)
    assert sorted(st._reranker.scored) == sorted(f"text {n}" for n in range(1, 61))
    assert "text 61" not in [h["content"] for h in hits]


@pytest.mark.parametrize("cut", [45, 80])
def test_the_variable_still_sets_another_cut(monkeypatch, cut):
    monkeypatch.setenv("RS_RERANK_TOP", str(cut))
    st, _hits = _search(monkeypatch, best_at=1)
    assert len(st._reranker.scored) == cut
