"""get_parameter_detail: a wrong parameter name gets the nearest REAL names.

A long real-world build guessed seven parameter names and each one came back as a
bare "Parameter 'X' not found on operator 'Y'", even a one-letter typo of a name
the operator has. The answer now keeps those same opening words (callers match on
them) and adds up to five of the operator's own names that are closest to the
guess, or, when nothing is close, a count line pointing at get_operator_info.

Rule under test everywhere: never suggest a name that is not in that operator's
parameter list. A wrong suggestion is worse than none.

Seams: mcp_server._nearest_param_codes (pure) and the get_parameter_detail branch
of mcp_server._dispatch_tool, driven with a stand-in knowledge graph (KB-free) and
with the real UnifiedGraphQuery (requires_kb).
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import re
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_KB = _REPO / "KB"
_SERVER_CORE = _REPO / "MCP" / "server_core"
if str(_SERVER_CORE) not in sys.path:
    sys.path.insert(0, str(_SERVER_CORE))

import mcp_server as srv  # noqa: E402

_NOT_FOUND = re.compile(r"^Parameter '[^']+' not found on operator '[^']+'")
_SUGGEST = re.compile(r"Closest names on this operator: ([^.]+)\.")


def _suggested(text: str):
    m = _SUGGEST.search(text)
    return [s.strip() for s in m.group(1).split(",")] if m else []


# A stand-in operator: names shaped like the real KB (a tuple-group name, a
# sequence block, a typo-prone long name).
_PARAMS = {c: {"code": c, "display_name": c} for c in (
    "outputresolution", "outputaspect", "resolution", "resmult", "aspect",
    "sampler0name", "sampler0extendu", "sampler0extendv", "sampler0filter",
    "value0", "value1", "name0", "colorr", "alpha", "format",
)}


# --- the pure lookup ------------------------------------------------------------
def test_one_letter_typo_finds_the_real_name_first():
    assert srv._nearest_param_codes(_PARAMS, "outputresolutoin")[0] == "outputresolution"
    assert srv._nearest_param_codes(_PARAMS, "outputresolutio")[0] == "outputresolution"
    assert srv._nearest_param_codes(_PARAMS, "outputtresolution")[0] == "outputresolution"


def test_sequence_block_guess_lists_that_blocks_real_members():
    got = srv._nearest_param_codes(_PARAMS, "sampler0top")
    assert got and all(c.startswith("sampler0") for c in got)


def test_guess_that_extends_a_real_name_finds_it():
    assert "resolution" in srv._nearest_param_codes(_PARAMS, "resolutionh")
    assert "value0" in srv._nearest_param_codes(_PARAMS, "value00")


def test_nothing_close_returns_nothing():
    assert srv._nearest_param_codes(_PARAMS, "cookrate") == []
    assert srv._nearest_param_codes(_PARAMS, "zzznotaparam") == []


def test_at_most_five_and_every_one_is_real():
    many = {f"sampler0x{i}": {} for i in range(12)}
    got = srv._nearest_param_codes(many, "sampler0top")
    assert 0 < len(got) <= 5
    assert set(got) <= set(many)


def test_list_shaped_parameters_and_case_are_handled():
    as_list = [{"code": "outputResolution"}, {"name": "alpha"}]
    assert srv._nearest_param_codes(as_list, "OUTPUTRESOLUTOIN") == ["outputResolution"]
    assert srv._nearest_param_codes({}, "anything") == []
    assert srv._nearest_param_codes(None, "anything") == []


# --- the tool answer, stand-in graph (KB-free) ------------------------------------
class _FakeGraph:
    def __init__(self, params):
        self._params = params

    def get_operator_info(self, name):
        return {"name": name, "wiki_parameters": self._params}


def _detail(monkeypatch, graph, op, param):
    monkeypatch.setattr(srv, "knowledge_graph", graph)
    out = asyncio.run(srv._dispatch_tool(
        "get_parameter_detail", {"operator_name": op, "parameter_name": param}))
    return out[0].text


def test_answer_keeps_the_old_opening_words_and_adds_names(monkeypatch):
    text = _detail(monkeypatch, _FakeGraph(_PARAMS), "Fake TOP", "outputresolutoin")
    assert text.startswith("Parameter 'outputresolutoin' not found on operator 'Fake TOP'")
    assert _suggested(text)[0] == "outputresolution"


def test_no_close_match_gives_the_count_line_and_no_names(monkeypatch):
    text = _detail(monkeypatch, _FakeGraph(_PARAMS), "Fake TOP", "cookrate")
    assert _NOT_FOUND.match(text)
    assert _suggested(text) == []
    assert f"{len(_PARAMS)} parameters" in text and "get_operator_info" in text


def test_compound_parent_note_is_kept(monkeypatch):
    text = _detail(monkeypatch, _FakeGraph(_PARAMS), "Fake TOP", "size1")
    assert "(also checked 'size' as a possible compound parent; not found)" in text


def test_exact_hit_is_unchanged(monkeypatch):
    text = _detail(monkeypatch, _FakeGraph(_PARAMS), "Fake TOP", "outputresolution")
    assert '"code": "outputresolution"' in text and "not found" not in text


# --- the tool answer, real knowledge base ----------------------------------------
@pytest.fixture(scope="module")
def kg():
    if not (_KB / "operators.json").exists():
        pytest.fail("KB not fetched: KB/operators.json is missing")
    import unified_graph_query as ugq
    with contextlib.redirect_stdout(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(_KB / "graphrag.json"),
            enhanced_graph_path=str(_KB / "knowledge_graph_enhanced.gpickle"),
            enriched_wiki_path=str(_KB / "operators.json"),
        )


def _real_codes(kg, op):
    with contextlib.redirect_stdout(io.StringIO()):
        return {c.lower() for c in kg.get_operator_info(op)["wiki_parameters"]}


@pytest.mark.requires_kb
@pytest.mark.parametrize("op, guess", [
    ("Constant TOP", "size1"),
    ("Window COMP", "cookrate"),
    ("Constant TOP", "outputresolutoin"),
    ("glslPOP", "sampler0topp"),
    ("Constant TOP", "resolutionhh"),
])
def test_the_build_reports_guesses_against_the_real_kb(kg, monkeypatch, op, guess):
    with contextlib.redirect_stdout(io.StringIO()):
        text = _detail(monkeypatch, kg, op, guess)
    assert _NOT_FOUND.match(text), text
    names = _suggested(text)
    assert len(names) <= 5
    assert {n.lower() for n in names} <= _real_codes(kg, op), text
    if not names:
        assert "parameters" in text and "get_operator_info" in text, text


@pytest.mark.requires_kb
def test_real_kb_typo_returns_the_real_name(kg, monkeypatch):
    with contextlib.redirect_stdout(io.StringIO()):
        text = _detail(monkeypatch, kg, "Constant TOP", "outputresolutoin")
    assert _suggested(text)[0] == "outputresolution", text


@pytest.mark.requires_kb
def test_real_kb_sequence_guess_lists_real_block_members(kg, monkeypatch):
    with contextlib.redirect_stdout(io.StringIO()):
        text = _detail(monkeypatch, kg, "glslPOP", "sampler0topp")
    names = _suggested(text)
    assert names and all(n.startswith("sampler0") for n in names), text
