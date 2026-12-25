"""One parameter page that stands on several operators is one search result, and the
two ranking weights of ticket 324.

No knowledge base and no model: the stack is made without its loaders.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

from search import retrieval_stack as rs  # noqa: E402


@pytest.fixture
def make_stack(monkeypatch):
    for k in ("RS_USE_COPY_DEDUP", "RS_USE_DEDUP", "RS_USE_ROUTER", "RS_OP_PARAM_BOOST",
              "RS_CONCEPT_DEMOTE"):
        monkeypatch.delenv(k, raising=False)

    def make(rows=(), **env):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        st = rs.RetrievalStack.__new__(rs.RetrievalStack)
        st.cfg = rs.RetrievalConfig()
        st._bm25_texts = [r["content"] for r in rows]
        st._bm25_metas = [r["metadata"] for r in rows]
        return st
    return make


def _page(name, family, page="Common", ctype="parameter_group", codes="one"):
    """A chunk in the words of kb_build/ingest_operators.py."""
    pyc = name.replace(" ", "").lower()[:-len(family)] + family
    return {"id": f"param:{pyc}:{page}",
            "content": f"{name} ({family} operator) '{page}' parameters: One (one). "
                       f"Codes & defaults: one (One). class {pyc}. "
                       f"Hydrate: get_parameter_detail('{name}', <code>).",
            "metadata": {"type": ctype, "name": name, "operator_name": name,
                         "python_class": pyc, "family": family, "parameters": codes}}


NOISE, BLUR, LEVEL = (_page(n, "TOP") for n in ("Noise TOP", "Blur TOP", "Level TOP"))
WAVE = _page("Wave CHOP", "CHOP")
OTHER, OTHER2 = _page("Noise TOP", "TOP", "Transform"), _page("Noise TOP", "TOP", "Output")


def _ids(hits):
    return [h["id"] for h in hits]


def _notes(hits):
    return [h["metadata"].get("also_on_operators") for h in hits]


def _names(hits):
    return [h["metadata"].get("also_on") for h in hits]


# -- the copy key -----------------------------------------------------------------

def test_the_key_leaves_out_the_operator_and_nothing_else():
    keys = [rs._copy_key(c["content"], c["metadata"]) for c in (NOISE, BLUR, WAVE, OTHER)]
    assert keys[0] and keys[0] == keys[1] == keys[2]
    assert keys[3] != keys[0]


def test_the_key_ignores_white_space_and_letter_case():
    spaced = "  " + NOISE["content"].replace("parameters: One", "parameters:\n  ONE") + " "
    assert rs._copy_key(spaced, NOISE["metadata"]) == \
        rs._copy_key(NOISE["content"], NOISE["metadata"])


def test_the_key_needs_no_names_and_no_text():
    assert rs._copy_key("A  page", {"type": "parameter_group", "name": "", "python_class": None}) \
        == "a page"
    assert rs._copy_key(None, {"type": "parameter_group"}) == ""


def test_pages_with_other_parameter_codes_are_not_one_page():
    """The Layout pages of Container COMP and Parameter COMP read alike, and Parameter COMP
    has two codes more (seen on the installed knowledge base). "Also on 1 other operator"
    would lead a caller to a parameter that the other operator lacks."""
    shared = "x|y|w|h|fixedaspect|aspect|depth"
    container = _page("Container COMP", "COMP", "Layout", codes=shared)
    parameter = _page("Parameter COMP", "COMP", "Layout", codes=shared + "|compress|sizefromwindow")
    button = _page("Button COMP", "COMP", "Layout", codes=shared)
    keys = [rs._copy_key(c["content"], c["metadata"]) for c in (container, parameter, button)]
    assert keys[0] == keys[2] != keys[1]


def test_the_order_of_the_codes_does_not_matter():
    a = _page("Noise TOP", "TOP", codes="one|two|three")
    b = _page("Blur TOP", "TOP", codes="three|one|two")
    assert rs._copy_key(a["content"], a["metadata"]) == rs._copy_key(b["content"], b["metadata"])


def test_two_such_pages_stay_two_results(make_stack):
    container = _page("Container COMP", "COMP", "Layout", codes="x|y")
    parameter = _page("Parameter COMP", "COMP", "Layout", codes="x|y|compress")
    out = make_stack([container, parameter])._dedup([container, parameter], 10)
    assert _ids(out) == _ids([container, parameter])
    assert _notes(out) == [None, None]


# -- the results ------------------------------------------------------------------

def test_a_repeated_page_is_shown_once_and_the_first_is_kept(make_stack):
    cands = [BLUR, NOISE, OTHER]
    before = copy.deepcopy(cands)
    out = make_stack()._dedup(cands, 10)
    assert _ids(out) == _ids([BLUR, OTHER])
    assert _notes(out) == [1, None]
    assert _names(out) == ["Noise TOP", None]
    assert "also_on_operators" not in out[1]["metadata"]
    assert "also_on" not in out[1]["metadata"]
    assert cands == before


def test_the_number_comes_from_the_whole_index(make_stack):
    # a second row of one operator is not a further operator; a row may lack metadata
    rows = [NOISE, BLUR, LEVEL, WAVE, WAVE, OTHER, {"content": "x", "metadata": None}]
    st = make_stack(rows)
    assert _notes(st._dedup([NOISE, BLUR, OTHER], 10)) == [3, None]
    # also when no copy was among the candidates, and on a second search
    assert _notes(st._dedup([NOISE], 10)) == [3]


def test_three_of_the_other_operators_are_named_the_skipped_ones_first(make_stack):
    more = [_page(n, "TOP") for n in ("Add TOP", "Edge TOP", "Ramp TOP")]
    st = make_stack([NOISE, BLUR, LEVEL, WAVE, *more])
    # Wave CHOP was a candidate of this question, so it is named before the others by name
    out = st._dedup([NOISE, WAVE], 10)
    assert _notes(out) == [6]
    assert _names(out) == ["Wave CHOP, Add TOP, Blur TOP"]
    assert _names(st._dedup([BLUR], 10)) == ["Add TOP, Edge TOP, Level TOP"]


def test_an_operator_without_a_class_is_counted_by_its_name(make_stack):
    rows = [copy.deepcopy(c) for c in (NOISE, BLUR)]
    for r in rows:
        r["content"] = r["content"].replace(r["metadata"].pop("python_class"), "none")
    assert _notes(make_stack(rows)._dedup([rows[0]], 10)) == [1]


def test_without_the_index_the_skipped_copies_are_counted(make_stack):
    assert _notes(make_stack()._dedup([NOISE, BLUR, OTHER, LEVEL], 10)) == [2, None]


def test_a_stack_whose_index_was_never_set_still_answers(make_stack):
    st = make_stack()
    del st._bm25_texts, st._bm25_metas
    assert _notes(st._dedup([NOISE, BLUR], 10)) == [1]


def test_other_chunk_types_are_not_merged(make_stack):
    cands = [_page(n, "TOP", ctype="operator_overview") for n in ("Noise TOP", "Blur TOP")]
    out = make_stack(cands)._dedup(cands, 10)
    assert out == cands


def test_switched_off_nothing_changes(make_stack):
    cands = [NOISE, BLUR, OTHER]
    out = make_stack([NOISE, BLUR, LEVEL], RS_USE_COPY_DEDUP="0")._dedup(cands, 10)
    assert out == cands
    assert all("also_on_operators" not in h["metadata"] for h in out)


def test_the_old_switch_turns_off_every_removal_of_duplicates(make_stack):
    cands = [NOISE, BLUR, copy.deepcopy(NOISE) | {"id": "other-id"}]
    assert make_stack(RS_USE_DEDUP="0")._dedup(cands, 10) == cands


def test_the_list_is_filled_after_skipping(make_stack):
    out = make_stack()._dedup([NOISE, BLUR, OTHER, OTHER2], 2)
    assert _ids(out) == _ids([NOISE, OTHER])


# -- the weights ------------------------------------------------------------------

@pytest.mark.parametrize("env, boost, concept, palette", [
    ({}, 3.0, 3.0, 6.0),
    ({"RS_OP_PARAM_BOOST": "5", "RS_CONCEPT_DEMOTE": "5"}, 5.0, 5.0, 8.0),
], ids=["as_shipped", "tried_on_the_next_build"])
def test_the_two_weights(make_stack, env, boost, concept, palette):
    """Both stay at 3 until the gate of the next knowledge base confirms 5 (owner's
    condition); the two variables let that gate try 5 without a code change."""
    st = make_stack(**env)
    # no intent in the route: the type steps stay out of the sums
    route = {"named_op": {"name": "Noise TOP", "python_class": "noiseTOP"},
             "intents": set(), "do_param_filter": True, "op_lookup": False}
    assert st._boost_logit(1.0, NOISE["metadata"], route) == 1.0 + boost
    assert st._boost_logit(1.0, BLUR["metadata"], route) == 1.0
    assert st._boost_logit(1.0, {"type": "concept", "term": "Cook"}, route) == 1.0 - concept
    assert st._boost_logit(1.0, {"type": "concept", "term": "Palette:lister"}, route) == \
        1.0 - palette
