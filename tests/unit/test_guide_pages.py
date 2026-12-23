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


def _load_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "check_guide_stubs", REPO / "scripts" / "check_guide_stubs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check = _load_check()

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
    _record("Books", "Books.htm", [_sec("Main Content", 40, "book")]),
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
    "Books.htm": {"page": "Books", "use": "not useful", "when": "never for building networks",
                  "stub": "A list of published books about TouchDesigner. Holds no technique.",
                  "text_sha256": _sha(RECORDS[6]["full_content"])},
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


def test_guide_prefix_forces_the_page():
    assert _ask(operator_name="guide:Particle")["page"] == "Particle"


def test_a_stub_written_from_older_text_is_served_and_the_answer_says_nothing_of_it():
    # Particle's stub was written from another text (its hash differs): the agent gets
    # the stub as it is; the check script is where a person sees it (see below)
    d = _ask(operator_name="guide:Particle")
    assert d["stub"].startswith("Particles in TouchDesigner")
    assert "stub_note" not in d and "older" not in json.dumps(d)


# --- a page marked not useful keeps its stub and its text ----------------------
def test_a_page_marked_not_useful_keeps_a_stub_and_returns_its_text_on_request():
    d = _ask(operator_name="Books")
    assert d["use"] == "not useful" and d["stub"].startswith("A list of published books")
    sec = _ask(operator_name="guide:Books", section=1)
    assert sec["text"] == RECORDS[6]["sections"][0]["content"]
    whole = _ask(operator_name="guide:Books", compact=False)
    assert [s["text"] for s in whole["sections"]] == [RECORDS[6]["sections"][0]["content"]]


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
    assert "Extensions" in d["guide_suggestions"] and len(d["guide_suggestions"]) <= 5
    assert "guide:" in d["hint"]
    miss = _ask(operator_name="guide:Extensoins")
    assert miss["found"] is False and "Extensions" in miss["guide_suggestions"]


def test_suggestions_stay_a_handful_however_many_names_are_close():
    recs = [_record(f"Extension {c}", f"Extension_{c}.htm", [_sec("Main", 5)]) for c in "ABCDEFGHIJ"]
    pages = gp.GuidePages(recs, {}, None)
    assert 1 <= len(pages.suggest("Extension")) <= 5


# --- a rebuilt KB numbers its index_ files afresh -------------------------------
def _palette(name, file):
    return _record("COMP", file, [{"title": "Main Content",
                                   "content": f"The {name} COMP does {name} things."}])


def _entry(page, stub, **extra):
    return {"page": page, "use": "useful", "when": "w", "stub": stub, **extra}


def test_a_numbered_file_holding_another_page_never_gets_the_wrong_stub():
    # the stub file knows index_27 as alpha; this KB's index_27 is beta
    stubs = {"pages": {"index_27.htm": _entry("Palette:alpha", "alpha stub. Read when alpha."),
                       "index_26.htm": _entry("Palette:beta", "beta stub. Read when beta.",
                                              source="index_31.htm")}}
    pages = gp.GuidePages([_palette("beta", "index_27.htm")], stubs, None)
    page = pages.resolve("Palette:beta")
    assert page.key == "index_27.htm"
    assert pages.stub(page)[0] == "beta stub. Read when beta."      # found by its name


def test_a_rebuilt_record_named_by_its_source_file_finds_its_stub():
    stubs = {"pages": {"index_26.htm": _entry("Palette:beta", "beta stub. Read when beta.",
                                              source="Palette-beta.htm")}}
    rec = _record("Palette:beta", "Palette-beta.htm", [_sec("Main", 30, "b")])
    pages = gp.GuidePages([rec], stubs, None)
    assert pages.stub(pages.resolve("beta"))[0] == "beta stub. Read when beta."


def test_a_file_whose_page_title_changed_never_keeps_the_stub_of_its_old_title():
    """One rule for every file, the one the KB build follows too: a stub only for the
    page whose title it names. The page opens with its first words until a stub is written."""
    stubs = {"pages": {"Binding.htm": _entry("Binding", "binding stub. Read when binding.")}}
    rec = _record("Parameter Binding", "Binding.htm", [_sec("Main", 30, "b")])
    pages = gp.GuidePages([rec], stubs, None)
    stub, note = pages.stub(pages.resolve("Parameter Binding"))
    assert not stub.startswith("binding stub") and note


def test_a_file_that_now_holds_another_page_takes_that_pages_stub():
    """The build's help copy: Palette-webSvg.htm holds the Palette:SVG page."""
    stubs = {"pages": {"Palette-SVG.htm": _entry("Palette:SVG", "SVG stub. Read when SVG."),
                       "Palette-webSvg.htm": _entry("Palette:webSvg", "webSvg stub. Read when web.")}}
    recs = [_record("Palette:SVG", "Palette-SVG.htm", [_sec("Main", 30, "s")]),
            _record("Palette:SVG", "Palette-webSvg.htm", [_sec("Main", 30, "s")])]
    pages = gp.GuidePages(recs, stubs, None)
    copy = [p for p in pages.pages if p.key == "Palette-webSvg.htm"][0]
    assert copy.title == "Palette:SVG"
    assert pages.stub(copy)[0] == "SVG stub. Read when SVG."


def test_a_second_copy_keeps_the_stub_written_under_its_suffixed_name():
    stubs = {"pages": {"EXR.htm": _entry("OpenEXR", "EXR stub. Read when EXR."),
                       "OpenEXR.htm": _entry("OpenEXR (OpenEXR)", "Second stub. Read when EXR.")}}
    recs = [_record("OpenEXR", "EXR.htm", [_sec("Main", 30, "e")]),
            _record("OpenEXR", "OpenEXR.htm", [_sec("Main", 30, "e")])]
    pages = gp.GuidePages(recs, stubs, None)
    assert [pages.stub(p)[0] for p in pages.pages] == ["EXR stub. Read when EXR.",
                                                        "Second stub. Read when EXR."]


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


# --- a rebuilt KB: the entry already holds the stub and the call -----------------
_REBUILT = ("CONCEPT: Extensions — The stub the build wrote. Related operators: Base COMP. "
            "NOTE: a checked fact. [read: get_operator_info(operator_name='guide:Extensions')]")


def test_a_hit_from_the_rebuilt_kb_gives_the_same_answer_as_one_from_todays():
    """Today's entry: a model's line and a dead pointer, rewritten at answer time. A rebuilt
    entry already holds its stub and the call: its text is left as the build wrote it (no
    second stub) and the call is the read field, so the answer has one shape on both KBs."""
    pages = gp.GuidePages.load(RECORDS)
    today = {"content": ("CONCEPT: Extensions — An old one-line definition. Related operators: "
                         "Base COMP. NOTE: a checked fact. [hydrate: operators.json#concepts]"),
             "metadata": {"type": "concept", "term": "Extensions"}}
    rebuilt = {"content": _REBUILT, "metadata": {"type": "concept", "term": "Extensions"}}
    for hit in (today, rebuilt):
        gp.rewrite_hit(hit, pages)
        assert hit["read"] == "get_operator_info(operator_name='guide:Extensions')"
        assert "[read:" not in hit["content"] and "hydrate" not in hit["content"]
        assert hit["content"].endswith(" Related operators: Base COMP. NOTE: a checked fact.")
    assert today["content"].startswith("CONCEPT: Extensions — Extensions: Python classes on a COMP.")
    assert rebuilt["content"] == _REBUILT.split(" [read: ")[0]


def test_a_rebuilt_hit_is_left_alone_however_often_it_is_rewritten():
    pages = gp.GuidePages.load(RECORDS)
    hit = {"content": _REBUILT, "metadata": {"type": "concept", "term": "Extensions"}}
    gp.rewrite_hit(hit, pages)
    once = json.dumps(hit, sort_keys=True)
    gp.rewrite_hit(hit, pages)
    assert json.dumps(hit, sort_keys=True) == once
    # a rebuilt entry of a term that is no page carries no pointer and stays as it is
    plain = {"content": "CONCEPT: .tog — A geometry file.", "metadata": {"type": "concept", "term": ".tog"}}
    gp.rewrite_hit(plain, pages)
    assert plain == {"content": "CONCEPT: .tog — A geometry file.",
                     "metadata": {"type": "concept", "term": ".tog"}}


# --- the tool says how to use it; the count stays 18 ----------------------------
def test_the_tool_offers_section_and_part_and_says_so():
    tools = {t.name: t for t in asyncio.run(srv.list_tools())}
    assert len(tools) == 18
    t = tools["get_operator_info"]
    props = t.inputSchema["properties"]
    assert props["section"]["type"] == "integer" and props["part"]["type"] == "integer"
    assert "guide:" in t.description and "section" in t.description


# --- the check script: copied words, data, older text ---------------------------
def test_the_copy_check_finds_a_run_of_eight_words_and_not_of_seven():
    page = "Alpha beta gamma delta epsilon zeta eta theta iota kappa."
    assert check.copied_run("so ALPHA, beta gamma delta epsilon zeta eta theta!", page)
    assert check.copied_run("alpha beta gamma delta epsilon zeta eta, and more", page) is None


def test_the_data_check_names_addresses_and_mail_without_quoting_them():
    doc = {"pages": {"a.htm": {"stub": "listens on 10.1.2.3 here", "text_sha256": "1" * 64},
                     "b.htm": {"stub": "mail someone@example.com", "when": "see https://x.y"},
                     "c.htm": {"stub": "files in C:\\Users\\me\\Documents"}}}
    found = check.data_findings(doc)
    assert any(f.startswith("a.htm stub:") for f in found)
    assert any(f.startswith("b.htm stub:") for f in found)
    assert any(f.startswith("b.htm when:") for f in found)
    assert any(f.startswith("c.htm stub:") for f in found)
    assert not any("10.1.2.3" in f or "someone@" in f for f in found)


def test_the_tracked_stub_file_holds_no_machine_or_personal_data_shapes():
    doc = json.loads((REPO / "KB" / "guide_stubs.json").read_text(encoding="utf-8"))
    assert check.data_findings(doc) == []


def test_a_changed_source_file_marks_the_stub_as_older_in_the_check_only(tmp_path):
    raw = tmp_path / "help" / "Extensions.htm"
    raw.parent.mkdir()
    raw.write_bytes(b"<html>Extensions as written</html>")
    doc = json.loads(json.dumps(STUBS))
    e = doc["pages"]["Extensions.htm"]
    e["source"] = "Extensions.htm"
    e["source_sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    pages = gp.GuidePages(RECORDS, doc, tmp_path)
    page = pages.resolve("Extensions")
    assert check.older_text(pages, raw.parent, REPO)[0] == [
        ("Particle", "Particle.htm", "parsed text changed")]     # no source: by its text
    raw.write_bytes(b"<html>Extensions, revised</html>")
    older, _ = check.older_text(pages, raw.parent, REPO)
    assert ("Extensions", "Extensions.htm", "source file changed") in older
    assert pages.stub(page) == (e["stub"], None)                  # still served, no note
    skipped = check.older_text(pages, tmp_path / "absent", REPO)[1]
    assert "not checked" in skipped


def test_the_check_script_fails_on_a_copied_run_and_passes_on_own_words(tmp_path):
    doc = json.loads(json.dumps(STUBS))
    pages = gp.GuidePages(RECORDS, doc, tmp_path)
    assert check.run_checks(pages, doc, None, REPO)["copied"] == []
    doc["pages"]["Books.htm"]["stub"] = " ".join(f"book{i}" for i in range(3, 12))
    pages = gp.GuidePages(RECORDS, doc, tmp_path)
    assert [c[0] for c in check.run_checks(pages, doc, None, REPO)["copied"]] == ["Books"]
    doc = json.loads(json.dumps(STUBS))                      # a note is checked too
    doc["pages"]["OSC.htm"] = {"page": "OSC", "use": "useful", "when": "osc work",
                               "stub": "Own words. Read when sending OSC.",
                               "note": " ".join(f"osc{i}" for i in range(10, 19))}
    pages = gp.GuidePages(RECORDS, doc, tmp_path)
    assert [c[0] for c in check.run_checks(pages, doc, None, REPO)["copied"]] == ["OSC"]


# --- the tracked stub file -----------------------------------------------------
def test_the_tracked_stub_file_is_well_formed():
    doc = json.loads((REPO / "KB" / "guide_stubs.json").read_text(encoding="utf-8"))
    pages = doc["pages"]
    assert len(pages) >= 700
    with_source = 0
    for key, e in pages.items():
        assert e["use"] in ("useful", "situational", "not useful"), key
        assert re.fullmatch(r"[0-9a-f]{64}", e["text_sha256"]), key
        if "source" in e:
            with_source += 1
            assert re.fullmatch(r"[0-9a-f]{64}", e["source_sha256"]), key
            assert not re.match(r"^([A-Za-z]:|/|\\)", e["source"]) and ".." not in e["source"], key
        assert "\n" not in e["stub"] and len(e["stub"]) <= 480, key
        assert len(e["when"]) < 130, key
        if e["use"] != "not useful" and e["kind"] not in ("redirect", "empty"):
            assert 200 <= len(e["stub"]) and "Read when" in e["stub"], key
        else:
            assert e["stub"].strip(), key           # a minimal stub, never none
    assert with_source >= len(pages) * 0.9


# --- ticket 85: an operator's name written without its spaces ---------------------
# `chromakey` is Chroma Key TOP without its spaces (its type is chromakeyTOP), and the
# palette page Palette:chromaKey answers to it too. The graph knows `chromakey` only from
# example networks, so before this the page answered alone, with no word of the operator.
_CHROMA = _record("COMP", "Palette-chromaKey.htm", [_sec("Main Content", 30, "key")])
_LEAP = _record("Leap Motion", "Leap_Motion.htm", [_sec("Main Content", 30, "hand")])
_JOINED = {"chromakey": ["Chroma Key TOP"], "leapmotion": ["Leap Motion CHOP", "Leap Motion TOP"]}


class _GraphWithJoinedNames(_FakeGraph):
    guide_records = RECORDS + [_CHROMA, _LEAP]

    def get_operator_info(self, name):
        if name.lower() == "chroma key top":
            return {"name": "Chroma Key TOP", "family": "TOP", "op_type": "chromakeyTOP",
                    "summary": "Keys.", "wiki_parameters": {}}
        if name.lower() in _JOINED:          # known only from example networks
            return {"name": name, "summary": "No documentation ...", "has_wiki_docs": False,
                    "has_enriched": False, "has_examples": True}
        return super().get_operator_info(name)

    def documented_without_spaces(self, name):
        return list(_JOINED.get(name.lower(), []))


def test_an_operators_name_without_spaces_answers_with_the_operator_and_names_the_page(monkeypatch):
    monkeypatch.setattr(srv, "knowledge_graph", _GraphWithJoinedNames())
    d = _ask(operator_name="chromakey")
    assert d["name"] == "Chroma Key TOP" and "page" not in d
    assert "get_operator_info(operator_name='guide:Palette:chromaKey')" in d["guide_page"]
    assert "Chroma Key TOP" == _ask(operator_name="chromakey", compact=False)["name"]
    assert _ask(operator_name="guide:Palette:chromaKey")["page"] == "Palette:chromaKey"


def test_a_name_of_several_operators_without_spaces_names_each_beside_the_page(monkeypatch):
    monkeypatch.setattr(srv, "knowledge_graph", _GraphWithJoinedNames())
    d = _ask(operator_name="leapmotion")
    assert d["page"] == "Leap Motion" and d["stub"]
    assert d["operators"] == ["get_operator_info(operator_name='Leap Motion CHOP')",
                              "get_operator_info(operator_name='Leap Motion TOP')"]


def test_a_name_no_documented_operator_has_still_answers_with_the_page_alone(monkeypatch):
    monkeypatch.setattr(srv, "knowledge_graph", _GraphWithJoinedNames())
    d = _ask(operator_name="OSC")
    assert d["page"] == "OSC" and "operators" not in d


def test_only_an_operators_own_name_or_type_counts_as_its_name_without_spaces():
    import types
    import unified_graph_query as ugq

    def op(name, fam, cls, token):
        return {"operator_name": name, "family": fam, "python_class": cls, "build_token": token}

    g = ugq.UnifiedGraphQuery.__new__(ugq.UnifiedGraphQuery)
    g.wiki_data, g.enhanced_graph_query = {}, types.SimpleNamespace(nodes={})
    g.enriched_wiki = {
        "chroma key top": op("Chroma Key TOP", "TOP", "chromakeyTOP_Class", "TOP:chromakey"),
        "composite top": op("Composite TOP", "TOP", "compositeTOP_Class", "TOP:comp"),
        "nvidia flex top": op("Nvidia Flex TOP", "TOP", "flexTOP_Class", "TOP:flex"),
        "leap motion chop": op("Leap Motion CHOP", "CHOP", "leapmotionCHOP_Class", "CHOP:leapmotion"),
        "leap motion top": op("Leap Motion TOP", "TOP", "leapmotionTOP_Class", "TOP:leapmotion"),
    }
    assert g.documented_without_spaces("chromakey") == ["Chroma Key TOP"]
    assert g.documented_without_spaces("Chroma Key") == ["Chroma Key TOP"]
    assert g.documented_without_spaces("flex") == ["Nvidia Flex TOP"]      # its type, flexTOP
    assert g.documented_without_spaces("leapmotion") == ["Leap Motion CHOP", "Leap Motion TOP"]
    assert g.documented_without_spaces("comp") == []      # TOP:comp is a token, not a name
    assert g.documented_without_spaces("osc") == [] and g.documented_without_spaces("") == []


# --- ticket 85: a stub file of the wrong shape counts as missing --------------------
_WRONG_SHAPES = ['["x"]', '"pages"', "7", '{"pages": "none"}', '{"pages": 7}']


def _log_lines(capsys):
    return [ln for ln in capsys.readouterr().err.splitlines() if str(gp.STUBS_PATH) in ln]


@pytest.mark.parametrize("content", _WRONG_SHAPES)
def test_a_stub_file_of_the_wrong_shape_counts_as_missing(content, capsys):
    gp.STUBS_PATH.write_text(content, encoding="utf-8")
    assert _ask(operator_name="Particle")["name"] == "Particle SOP"       # operators answer
    d = _ask(operator_name="Extensions")                                  # pages: first words
    assert d["stub"].startswith("intro0 intro1") and "no stub" in d["stub_note"]
    assert len(_log_lines(capsys)) == 1                                   # said once, with the file


def test_a_stub_file_nested_too_deep_counts_as_missing(capsys):
    """Python's JSON reader raises RecursionError on a file nested deep enough, not a
    ValueError: every get_operator_info answered "internal error" (ticket 133, item 6)."""
    gp.STUBS_PATH.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    assert _ask(operator_name="Particle")["name"] == "Particle SOP"
    d = _ask(operator_name="Extensions")
    assert d["stub"].startswith("intro0 intro1") and "no stub" in d["stub_note"]
    lines = _log_lines(capsys)
    assert len(lines) == 1 and "cannot be read as JSON" in lines[0], lines


def test_a_stub_entry_of_the_wrong_shape_counts_as_no_stub_for_its_page_alone(capsys):
    doc = json.loads(json.dumps(STUBS))
    doc["pages"]["Extensions.htm"] = "a text"
    doc["pages"]["Books.htm"]["stub"] = 7
    gp.STUBS_PATH.write_text(json.dumps(doc), encoding="utf-8")
    assert "no stub" in _ask(operator_name="Extensions")["stub_note"]
    assert "no stub" in _ask(operator_name="Books")["stub_note"]
    assert _ask(operator_name="guide:Particle")["stub"].startswith("Particles in TouchDesigner")
    assert len(_log_lines(capsys)) == 1


@pytest.mark.parametrize("doc", [json.loads(c) for c in _WRONG_SHAPES]
                         + [{"pages": {"Extensions.htm": "a text"}}])
def test_no_shape_of_stub_file_breaks_a_search_hit(doc):
    pages = gp.GuidePages(RECORDS, doc, None)
    hit = {"content": "CONCEPT: Extensions — old. [hydrate: operators.json#concepts]",
           "metadata": {"type": "concept", "term": "Extensions"}}
    gp.rewrite_hit(hit, pages)
    assert hit["read"] == "get_operator_info(operator_name='guide:Extensions')"
    assert hit["content"].startswith("CONCEPT: Extensions — intro0 intro1")


def test_a_good_stub_file_logs_nothing(capsys):
    assert _ask(operator_name="Extensions")["stub"].startswith("Extensions: Python classes")
    assert _log_lines(capsys) == []
