"""Guide pages reach the agent through get_operator_info (ticket 56).

The KB keeps about 700 wiki pages (the `concepts` list of KB/operators.json and
the markdown GLSL guides) that no tool returned: a search hit named them with a
pointer no tool followed. A lookup of a page name now answers, by default, with
the page's stub, its outline (sections with sizes) and the exact calls that
fetch one section or the whole page; the whole page comes in parts of whole
sections when it is long. An operator name wins over a page name; `guide:Name`
forces the page, and an operator answer whose name is also a page says so.

Hermetic: the knowledge graph and the stub file are fakes; the real call_tool runs.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import guide_pages as gp  # noqa: E402
import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024  # pinned literal, independent of the server constant


def _sec(title, n, word="lorem"):
    return {"title": title + " [ edit ]", "content": " ".join(f"{word}{i}" for i in range(n))}


def _record(name, file, sections):
    return {"type": "concept", "name": name, "file": file, "sections": sections,
            "full_content": "\n\n".join(s["content"] for s in sections),
            "related_operators": [], "related_concepts": []}


RECORDS = [
    _record("Extensions", "Extensions.htm", [
        _sec("Contents", 60, "intro"),
        _sec("Extension Parameters", 300, "param"),
        _sec("Promoting Extensions", 5200, "promo"),       # one section over the budget
        _sec("The ext Member", 400, "ext"),
    ]),
    _record("Particle", "Particle.htm", [_sec("Main Content", 80, "spark")]),
    _record("COMP", "Palette-lister.htm", [_sec("Contents", 90, "row")]),
    _record("Nvidia Flex TOP", "index_56.htm", [{"title": "Main Content", "content": "Redirect to:"}]),
    _record("Write a GLSL TOP", "Write_a_GLSL_TOP.htm", [_sec("Overview", 20, "old")]),
    _record("OSC", "OSC.htm", [_sec("Main Content", 70, "osc")]),
]


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


MD = ("# Write a GLSL TOP\n\n## Overview\n\nA shader guide.\n\n### Inputs\n\n"
      "Sampler names here.\n\n## Uniforms\n\nUniform text.\n")

STUBS = {"pages": {
    "Extensions.htm": {"page": "Extensions", "use": "useful",
                       "when": "adding Python to a component",
                       "stub": "Extensions: Python classes on a COMP. Read when adding methods.",
                       "text_sha256": _sha(RECORDS[0]["full_content"])},
    "Particle.htm": {"page": "Particle", "use": "useful", "when": "particle systems",
                     "stub": "Particles in TouchDesigner. Read when building particles.",
                     "text_sha256": "0" * 64},                      # written from older text
    "Palette-lister.htm": {"page": "Palette:lister", "use": "useful", "when": "tables in a UI",
                           "stub": "lister, a palette list COMP. Read when showing rows.",
                           "text_sha256": _sha(RECORDS[2]["full_content"])},
    "Write_a_GLSL_TOP.md": {"page": "Write a GLSL TOP", "use": "useful",
                            "when": "writing a GLSL TOP shader",
                            "stub": "GLSL TOP guide: sTD2DInputs, vUV. Read when writing a shader.",
                            "text_sha256": _sha(MD)},
}}


class _FakeGraph:
    nodes = ["x"]
    guide_records = RECORDS

    def get_operator_info(self, name):
        # 'Particle' resolves to an operator by name + family, as the real lookup does
        if name.lower() in ("particle", "particle sop"):
            return {"name": "Particle SOP", "family": "SOP", "op_type": "particleSOP",
                    "summary": "Particles.", "wiki_parameters": {}}
        if name.lower() == "nvidia flex top":
            return {"name": "Nvidia Flex TOP", "family": "TOP", "op_type": "flexTOP",
                    "summary": "Flex.", "wiki_parameters": {}}
        if name.lower() == "osc":
            # what the real graph gives for a name it knows only from example networks
            return {"name": "OSC", "family": "DAT", "summary": "No documentation ...",
                    "has_wiki_docs": False, "has_enriched": False, "has_examples": False}
        return None


@pytest.fixture(autouse=True)
def fake_kb(monkeypatch, tmp_path):
    (tmp_path / "Write_a_GLSL_TOP.md").write_text(MD, encoding="utf-8")
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(json.dumps(STUBS), encoding="utf-8")
    monkeypatch.setattr(gp, "STUBS_PATH", stubs)
    monkeypatch.setattr(gp, "SUPPL_DIR", tmp_path)
    monkeypatch.setattr(srv, "_GUIDE_PAGES", None)
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", _FakeGraph())


def _call(tool, args):
    text = asyncio.run(srv.call_tool(tool, args))[0].text
    assert len(text.encode("utf-8")) < BUDGET, (tool, args, len(text))
    return text


def _ask(**args):
    return json.loads(_call("get_operator_info", args))


def _run_call(call: str):
    """Run a call as an answer spells it: get_operator_info(operator_name='...', part=2)."""
    m = re.fullmatch(r"get_operator_info\((.*)\)", call)
    assert m, call
    return _ask(**eval(f"dict({m.group(1)})"))        # the answer's own words, nothing added


# --- the default answer: stub, outline, the calls ----------------------------
def test_a_page_name_gives_stub_outline_and_the_calls():
    d = _ask(operator_name="Extensions")
    assert d["found"] is True and d["page"] == "Extensions"
    assert d["stub"].startswith("Extensions: Python classes") and d["use"] == "useful"
    assert d["when"] == "adding Python to a component"
    assert [o.split(". ", 1)[1].rsplit(" (", 1)[0] for o in d["outline"]] == [
        "Contents", "Extension Parameters", "Promoting Extensions", "The ext Member"]
    assert re.fullmatch(r"3\. Promoting Extensions \([\d,]+ chars\)", d["outline"][2])
    assert d["read"]["one_section"] == "get_operator_info(operator_name='guide:Extensions', section=N)"
    assert d["read"]["whole_page"].startswith(
        "get_operator_info(operator_name='guide:Extensions', compact=False)")
    assert "parts" in d["read"]["whole_page"]          # long: it says it comes in parts
    assert "promo1 " not in json.dumps(d)              # no page text in the default answer
    assert len(json.dumps(d)) < 2000


def test_the_guide_prefix_and_any_case_find_the_page():
    assert _ask(operator_name="guide:extensions")["page"] == "Extensions"
    assert _ask(operator_name="GUIDE: Extensions")["page"] == "Extensions"


# --- one section, and a long section in parts ---------------------------------
def test_a_section_comes_whole_with_the_next_call():
    d = _ask(operator_name="guide:Extensions", section=2)
    assert d["section"] == 2 and d["of"] == 4 and d["title"] == "Extension Parameters"
    assert d["text"] == RECORDS[0]["sections"][1]["content"]
    assert d["next_section"] == "get_operator_info(operator_name='guide:Extensions', section=3)"


def test_a_section_over_the_budget_comes_in_parts_that_join_to_it():
    d = _ask(operator_name="guide:Extensions", section=3)
    texts = [d["text"]]
    assert d["_part"]["part"] == 1 and d["_part"]["of"] >= 2
    while d["_part"]["next"]:
        d = _run_call(d["_part"]["next"])
        texts.append(d["text"])
    assert "".join(texts) == RECORDS[0]["sections"][2]["content"]


def test_a_section_out_of_range_is_an_error_that_names_the_range():
    out = asyncio.run(srv.call_tool("get_operator_info",
                                    {"operator_name": "guide:Extensions", "section": 9}))
    assert srv._is_failed_answer(out)
    assert "1 to 4" in out[0].text


# --- the whole page, in parts of whole sections --------------------------------
def test_the_whole_page_comes_in_parts_that_join_to_the_page():
    d = _ask(operator_name="guide:Extensions", compact=False)
    assert d["_part"]["part"] == 1 and d["_part"]["of"] >= 2 and "index" in d["_part"]
    got = list(d["results"]["sections"])
    while d["_part"]["next"]:
        d = _run_call(d["_part"]["next"])
        got += d["results"]["sections"]
    by_n = {}
    for s in got:                                     # a split section keeps its number
        by_n.setdefault(s["section"], []).append(s["text"])
    assert sorted(by_n) == [1, 2, 3, 4]
    for n, sec in enumerate(RECORDS[0]["sections"], 1):
        assert "".join(by_n[n]) == sec["content"]


def test_a_short_page_comes_whole_in_one_answer():
    d = _ask(operator_name="guide:Palette:lister", compact=False)
    assert "_part" not in d and d["page"] == "Palette:lister"
    assert [s["text"] for s in d["sections"]] == [RECORDS[2]["sections"][0]["content"]]


# --- names: clashes, palette pages, the markdown guides ------------------------
def test_an_operator_name_wins_and_its_answer_names_the_page():
    d = _ask(operator_name="Particle")
    assert d["name"] == "Particle SOP"
    assert "get_operator_info(operator_name='guide:Particle')" in d["guide_page"]
    full = _ask(operator_name="Particle", compact=False)
    assert "guide:Particle" in full["guide_page"]


def test_guide_prefix_forces_the_page_and_an_old_stub_says_so():
    d = _ask(operator_name="guide:Particle")
    assert d["page"] == "Particle" and "older text" in d["stub_note"]


def test_an_operator_answer_with_no_documentation_yields_to_the_page():
    d = _ask(operator_name="OSC")
    assert d["page"] == "OSC" and "outline" in d


def test_a_redirect_page_is_never_pointed_to():
    assert "guide_page" not in _ask(operator_name="Nvidia Flex TOP")


def test_palette_pages_carry_their_own_name():
    assert _ask(operator_name="Palette:lister")["page"] == "Palette:lister"
    assert _ask(operator_name="lister")["page"] == "Palette:lister"


def test_a_markdown_guide_replaces_the_stored_record_of_the_same_name():
    d = _ask(operator_name="Write a GLSL TOP")
    assert d["stub"].startswith("GLSL TOP guide") and "stub_note" not in d
    assert [o.split(". ", 1)[1].rsplit(" (", 1)[0] for o in d["outline"]] == [
        "Overview", "Overview > Inputs", "Uniforms"]
    sec = _ask(operator_name="guide:Write a GLSL TOP", section=2)
    assert "Sampler names here." in sec["text"]


def test_a_page_without_a_stub_opens_with_its_first_words():
    stubs = dict(STUBS["pages"])
    del stubs["Palette-lister.htm"]
    pages = gp.GuidePages(RECORDS, {"pages": stubs}, None)
    page = pages.resolve("Palette:lister")
    stub, note = pages.stub(page)
    assert stub.startswith("row0 row1") and "no stub" in note


def test_a_miss_suggests_close_page_names():
    d = _ask(operator_name="Extensoins")
    assert d["found"] is False
    assert "Extensions" in d["guide_suggestions"]
    assert "guide:" in d["hint"]


# --- hybrid_search: the stub and the real call, not the dead pointer -----------
class _FakeSearch:
    def search(self, query, n_results=5):
        return {"query": query, "relationships": [], "semantic_results": [
            {"content": ("CONCEPT: Extensions — An old one-line definition. Related operators: "
                         "Base COMP. NOTE: a checked fact. [hydrate: operators.json#concepts]"),
             "metadata": {"type": "concept", "term": "Extensions"}, "score": 0.9},
            {"content": "GUIDE: Write a GLSL TOP — Uniforms. Uniform text. (wiki: x)",
             "metadata": {"type": "guide", "guide_name": "Write a GLSL TOP",
                          "section": "Uniforms"}, "score": 0.8},
            {"content": "RECIPE — a raymarch.",
             "metadata": {"type": "recipe", "hydrate": "Write_a_GLSL_TOP"}, "score": 0.7},
            {"content": "CONCEPT: Nowhere — no page. [hydrate: operators.json#concepts]",
             "metadata": {"type": "concept", "term": "Nowhere"}, "score": 0.6},
        ]}


def test_search_hits_show_the_stub_and_name_the_real_call(monkeypatch):
    monkeypatch.setattr(srv, "hybrid_search", _FakeSearch())
    monkeypatch.setattr(srv, "_kb_check", lambda needs_semantic=False: None)
    hits = json.loads(_call("hybrid_search", {"query": "extensions"}))["semantic_results"]
    concept, guide, recipe, nowhere = hits
    assert concept["content"] == ("CONCEPT: Extensions — Extensions: Python classes on a COMP. "
                                  "Read when adding methods. Related operators: Base COMP. "
                                  "NOTE: a checked fact.")
    assert concept["read"] == "get_operator_info(operator_name='guide:Extensions')"
    assert guide["read"] == "get_operator_info(operator_name='guide:Write a GLSL TOP', section=3)"
    assert recipe["read"] == "get_operator_info(operator_name='guide:Write a GLSL TOP')"
    assert "hydrate" not in nowhere["content"] and "read" not in nowhere


# --- the tool says how to use it; the count stays 18 ----------------------------
def test_the_tool_offers_section_and_part_and_says_so():
    tools = {t.name: t for t in asyncio.run(srv.list_tools())}
    assert len(tools) == 18
    t = tools["get_operator_info"]
    props = t.inputSchema["properties"]
    assert props["section"]["type"] == "integer" and props["part"]["type"] == "integer"
    assert "guide:" in t.description and "section" in t.description


# --- the tracked stub file -----------------------------------------------------
def test_the_tracked_stub_file_is_well_formed():
    doc = json.loads((REPO / "KB" / "guide_stubs.json").read_text(encoding="utf-8"))
    pages = doc["pages"]
    assert len(pages) >= 700
    for key, e in pages.items():
        assert e["use"] in ("useful", "situational", "not useful"), key
        assert re.fullmatch(r"[0-9a-f]{64}", e["text_sha256"]), key
        assert "\n" not in e["stub"] and len(e["stub"]) <= 480, key
        assert len(e["when"]) < 130, key
        if e["use"] != "not useful" and e["kind"] not in ("redirect", "empty"):
            assert 200 <= len(e["stub"]) and "Read when" in e["stub"], key
