"""Concept entries rank lower in the search, `Palette:` ones lower still (ticket 86).

HERMETIC: a search stack built without its KB, a made-up reranker that scores every
text alike, and made-up chunks. No KB, no model.

WHY. The page entries a rebuilt KB holds (652 concept entries that carry a written stub
and the call that reads the page) filled the top-10 lists of python questions, and
`Palette:` page entries the lists of questions not about the palette. Build two failed
the nightly gate on python (0.6366 against a floor of 0.6548). Measured on build two's
stored lists, then by the nightly command: a concept entry less TYPE_DEMOTE on every
question gives python 0.6731, and a `Palette:` entry less another TYPE_DEMOTE brings
`Palette:` entries in the top-10 lists from 76 to 21, and in the top 5 of questions not
about the palette from 24 to 0 (build one: 13 and 1). The rule is a nudge on the ranking
sum: no entry leaves the index or a list it is the best answer for, and a page stays
reachable by name through get_operator_info(operator_name='guide:<page>').
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

from search import retrieval_stack as rs  # noqa: E402

# Every chunk type a KB build writes, beside the concept entries.
OTHER_TYPES = ("recipe", "pattern", "guide", "lesson_pattern", "real_example",
               "operator_overview", "parameter_group", "class_method", "python_pattern",
               "python_class_overview", "callback", "block_overview", "block_usecase",
               "block_io", "build_instruction", "docked_dat")
ROUTES = ("none",) + tuple(i for i in rs.INTENT_TYPES if i != "operator_lookup_strict") + ("strict",)


class _Reranker:
    """Scores a text by the table it is given, every other text alike."""

    def __init__(self, logits=None, default=2.0):
        self.logits, self.default = dict(logits or {}), default

    def predict(self, pairs, show_progress_bar=False):
        return [self.logits.get(text, self.default) for _, text in pairs]


def _stack(monkeypatch, reranker=None, rerank=True):
    for k in ("RS_USE_ROUTER", "RS_USE_RERANK", "RS_USE_FLOOR", "RS_USE_DEDUP",
              "RS_USE_GRAPH", "RS_USE_BM25", "RS_RRF_PRIOR", "RS_DEBUG",
              # a gate trial may leave these set in the shell (ticket 324)
              "RS_CONCEPT_DEMOTE", "RS_OP_PARAM_BOOST", "RS_USE_COPY_DEDUP"):
        monkeypatch.delenv(k, raising=False)
    st = rs.RetrievalStack.__new__(rs.RetrievalStack)
    st.cfg = rs.RetrievalConfig()
    st.cfg.use_rerank = rerank
    st._reranker = (reranker or _Reranker()) if rerank else None
    st._user = None
    return st


def _route(name: str) -> dict:
    r = {"named_op": None, "intents": set(), "do_param_filter": False, "op_lookup": False}
    if name == "strict":
        r.update(intents={"operator_lookup"}, op_lookup=True, strict_oplookup=True)
    elif name != "none":
        r["intents"] = {name}
    return r


def _chunk(cid: str, ctype: str, **meta) -> dict:
    return {"id": cid, "content": f"text of {cid}", "rrf": 0.02,
            "metadata": {"type": ctype, **meta}}


def _demoted(route: dict, ctype: str) -> bool:
    intents = set(route["intents"]) | ({"operator_lookup_strict"} if route.get("strict_oplookup") else set())
    return any(ctype in rs.INTENT_TYPES[i][1] for i in intents)


@pytest.mark.parametrize("rerank", [True, False], ids=["reranked", "rank_fusion_only"])
@pytest.mark.parametrize("route_name", ROUTES)
def test_a_concept_entry_ranks_under_an_equal_chunk_of_another_type(monkeypatch, route_name, rerank):
    st = _stack(monkeypatch, rerank=rerank)
    route = _route(route_name)
    cands = [_chunk(t, t) for t in OTHER_TYPES] + [_chunk("concept", "concept", term="Cook")]
    ranked = {c["id"]: c["_rank"] for c in st._score_candidates("q", cands, route)}
    for t in OTHER_TYPES:
        if _demoted(route, t):
            # the question demotes that type already: the two meet at the same place
            assert ranked[t] >= ranked["concept"], (route_name, t)
        else:
            assert ranked[t] > ranked["concept"], (route_name, t)


@pytest.mark.parametrize("rerank", [True, False], ids=["reranked", "rank_fusion_only"])
@pytest.mark.parametrize("route_name", ROUTES)
def test_a_palette_entry_ranks_under_an_equal_concept_entry(monkeypatch, route_name, rerank):
    st = _stack(monkeypatch, rerank=rerank)
    route = _route(route_name)
    cands = [_chunk("pal", "concept", term="Palette:lister"),
             _chunk("plain", "concept", term="Pattern Matching"),
             _chunk("lower", "concept", term="palette:bloom")]
    order = [c["id"] for c in st._score_candidates("q", cands, route)]
    assert order.index("plain") < order.index("pal")
    assert order.index("plain") < order.index("lower")


def test_the_two_steps_are_type_demote_each(monkeypatch):
    """The measured sizes: 3.0 for a concept entry, another 3.0 for a `Palette:` one."""
    st = _stack(monkeypatch)
    route = _route("none")
    base = st._boost_logit(1.0, {"type": "recipe"}, route)
    assert base == 1.0                                   # no type takes a step on this route
    assert st._boost_logit(1.0, {"type": "concept", "term": "Cook"}, route) == 1.0 - rs.TYPE_DEMOTE
    assert st._boost_logit(1.0, {"type": "concept", "term": "Palette:lister"}, route) == \
        1.0 - 2 * rs.TYPE_DEMOTE
    # only a concept entry: a palette block or a recipe of that name keeps its place
    assert st._boost_logit(1.0, {"type": "block_overview", "term": "Palette:lister"}, route) == 1.0


def test_with_the_router_off_the_reranker_alone_ranks(monkeypatch):
    """RS_USE_ROUTER=0 measures the reranker without any nudge: concept entries too."""
    st = _stack(monkeypatch)
    st.cfg.use_router = False
    assert st._boost_logit(1.0, {"type": "concept", "term": "Palette:lister"}, _route("none")) == 1.0


def _search_over(monkeypatch, chunks, logits=None):
    st = _stack(monkeypatch, _Reranker(logits))
    hits = [{"id": c["id"], "content": c["content"], "metadata": c["metadata"]} for c in chunks]
    monkeypatch.setattr(st, "_dense", lambda q, k: hits[:k])
    monkeypatch.setattr(st, "_bm25_search", lambda q, k: [])
    monkeypatch.setattr(st, "_route", lambda q: _route("none"))
    monkeypatch.setattr(st, "_inject_op_chunks", lambda route, pool: None)
    return st


def test_no_concept_entry_leaves_a_list_it_is_alone_in(monkeypatch):
    chunks = [_chunk(f"c{i}", "concept", term=("Palette:p%d" % i) if i % 2 else f"Term {i}")
              for i in range(8)]
    res = _search_over(monkeypatch, chunks).search("what is a cook", n_results=8)
    assert sorted(r["metadata"]["term"] for r in res) == sorted(c["metadata"]["term"] for c in chunks)


def test_a_concept_entry_far_the_best_answer_still_comes_first(monkeypatch):
    """A nudge, not a filter: a page entry the reranker rates far above the rest keeps first place,
    and the score it reports is the reranker's, so a list does not abstain because of the rule."""
    chunks = [_chunk("best", "concept", term="Palette:lister"),
              _chunk("r1", "recipe"), _chunk("o1", "operator_overview")]
    st = _search_over(monkeypatch, chunks, {"text of best": 12.0})
    res = st.search("the palette's lister component", n_results=3)
    assert res[0]["metadata"]["term"] == "Palette:lister"
    assert res[0]["score"] == pytest.approx(rs._sigmoid(12.0 - rs.SCORE_SHIFT), abs=1e-6)
