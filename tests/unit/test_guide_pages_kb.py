"""Guide pages on the real KB (ticket 56): every page reachable, every answer readable.

Drives the real call_tool over the real knowledge graph and KB/guide_stubs.json
(requires_kb). Written to hold on today's KB and on a rebuilt one: it pins what an
agent must be able to rely on, not today's page count.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.requires_kb

REPO = Path(__file__).resolve().parents[2]
KB = REPO / "KB"
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024


@pytest.fixture(scope="module")
def kg():
    if not (KB / "operators.json").exists():
        pytest.fail("KB not fetched: KB/operators.json is missing")
    import unified_graph_query as ugq
    with contextlib.redirect_stdout(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(KB / "graphrag.json"),
            enhanced_graph_path=str(KB / "knowledge_graph_enhanced.gpickle"),
            enriched_wiki_path=str(KB / "operators.json"),
        )


@pytest.fixture(autouse=True)
def server_on_real_graph(kg, monkeypatch):
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", kg)


@pytest.fixture(scope="module")
def pages(kg):
    return srv.guide_pages.GuidePages.load(kg.guide_records)   # what the server builds


def _text(args):
    with contextlib.redirect_stdout(io.StringIO()):
        text = asyncio.run(srv.call_tool("get_operator_info", args))[0].text
    assert len(text.encode("utf-8")) < BUDGET, (args, len(text))
    return text


def _ask(**args):
    return json.loads(_text(args))


def test_almost_every_page_with_text_has_its_stub(pages):
    with_text = [p for p in pages.pages if p.kind not in ("empty", "redirect")]
    missing = [p.page for p in with_text if not pages.entry(p).get("stub")]
    assert len(with_text) >= 600
    assert len(missing) <= len(with_text) // 20, missing[:20]


def test_every_default_answer_is_short(pages):
    for p in pages.pages:
        d = _ask(operator_name="guide:" + p.page)
        assert d["page"] == p.page and d["stub"]
        assert len(json.dumps(d, ensure_ascii=False).encode("utf-8")) < 4096, p.page


def test_extensions_answers_with_its_stub_and_outline():
    d = _ask(operator_name="Extensions")
    assert d["use"] == "useful" and "Read when" in d["stub"]
    assert len(d["outline"]) >= 10 and d["read"]["whole_page"].startswith(
        "get_operator_info(operator_name='guide:Extensions', compact=False)")


def test_the_longest_pages_come_whole_in_parts(pages):
    for p in sorted(pages.pages, key=lambda p: -p.chars)[:6]:
        got, part = {}, 1
        while True:
            d = _ask(operator_name="guide:" + p.page, compact=False, part=part)
            for s in (d["results"] if "_part" in d else d)["sections"]:
                got.setdefault(s["section"], []).append(s["text"])
            if "_part" not in d or not d["_part"]["next"]:
                break
            part += 1
        assert ["".join(got[n]) for n in sorted(got)] == [t for _, t in p.sections], p.page


def _shell(info):
    """An answer with no documentation: the graph knows the name from example networks."""
    return info is not None and info.get("has_wiki_docs") is False and info.get("has_enriched") is False


def test_an_operator_name_that_is_also_a_page_says_so(kg, pages):
    pointed = 0
    for p in pages.pages:
        if p.kind in ("empty", "redirect"):
            continue
        info = kg.get_operator_info(p.page)
        if info is None:
            continue
        d = _ask(operator_name=p.page)
        if _shell(info) and len(kg.documented_without_spaces(p.page)) != 1:
            if "members" in d:                            # ... or its class, and points (224)
                assert "guide:" in d["guide_page"] and d["members"], p.page
                continue
            assert d.get("page") == p.page, p.page        # no documentation: the page answers
        else:
            assert "guide:" in d["guide_page"], p.page    # the operator answers, and points
            pointed += 1
    assert pointed >= 20


# Ticket 85. The names the no-documentation rule answers with a page alone on this KB:
# the graph knows them only from example networks, a page answers to them, and no
# documented operator has the name without its spaces. Keyed as the page index keys them
# (lower case, letters and digits only). A KB rebuild that moves a name in or out fails
# here: look at each name that moved, then write the new list.
# Ticket 224 moved four, each a page marked "not useful" beside a Python class with
# members: channel (215 characters), comp (10), op (108), pane (how a person uses panes).
# The class answers, and names the page.
PAGE_ALONE = sorted("""
    3d ableton chop dat dmx flex frame generator h import link mat midi mqtt
    multitouch oakd osc pargroup pipe polygon pop renderstream sample socket sop
    spline sync tag tog top tuio viewer vst wire
""".split())
CLASS_ALONE = ["channel", "comp", "op", "pane"]


@pytest.fixture(scope="module")
def reached(kg, pages):
    """(name, the graph's answer) for every page name the no-documentation rule reaches:
    no operator answers it, or the graph knows it only from example networks."""
    out = []
    for key in pages.lookup_names():
        with contextlib.redirect_stdout(io.StringIO()):
            info = kg.get_operator_info(key)
        if info is None or _shell(info):
            out.append((key, info))
    return out


def test_the_names_the_no_documentation_rule_answers_with_a_page_alone(reached):
    alone, a_class = [], []
    for key, info in reached:
        if _shell(info):
            d = _ask(operator_name=key)
            if "page" in d and "operators" not in d:
                alone.append(key)
            elif "members" in d:
                a_class.append(key)
    assert sorted(alone) == PAGE_ALONE
    assert sorted(a_class) == CLASS_ALONE


def test_no_operators_name_without_spaces_is_answered_by_a_page_alone(kg, pages, reached):
    joined = 0
    for key, info in reached:
        ops = kg.documented_without_spaces(key)
        if not ops:
            continue
        joined += 1
        d = _ask(operator_name=key)
        if len(ops) == 1:
            assert d["name"] == ops[0], key                   # the operator answers ...
            if pages.clash(key) is not None:
                assert "guide:" in d["guide_page"], key       # ... and names the page
        else:
            assert d["operators"] == [f"get_operator_info(operator_name={n!r})" for n in ops], key
    assert joined >= 4          # chromakey, opticalflow, pointgenerator, pointtransform


def test_particle_is_the_sop_and_points_to_the_page():
    d = _ask(operator_name="Particle")
    assert d["family"] == "SOP" and "guide:Particle" in d["guide_page"]
    assert _ask(operator_name="guide:Particle")["page"] == "Particle"


def _load_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "check_guide_stubs", REPO / "scripts" / "check_guide_stubs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_stub_shares_a_run_of_eight_words_with_its_page(pages):
    # the stubs are a tracked, public file: own words about someone else's pages
    check = _load_check()
    doc = json.loads((KB / "guide_stubs.json").read_text(encoding="utf-8"))
    found = check.run_checks(pages, doc, None, REPO)
    assert found["copied"] == [], found["copied"][:10]
    assert found["data"] == [], found["data"][:10]


def test_every_page_marked_not_useful_keeps_a_stub_and_returns_its_text(pages):
    marked = [p for p in pages.pages if pages.entry(p).get("use") == "not useful"
              and p.kind not in ("empty", "redirect")]
    assert len(marked) >= 100
    for p in marked:
        assert pages.entry(p)["stub"].strip(), p.page
        d = _ask(operator_name="guide:" + p.page, section=1)
        assert d["text"] or len(p.sections[0][1]) == 0, p.page


# --- the search entries of the KB's own index (ticket 86, review finding 36) -------------
@pytest.fixture(scope="module")
def entries():
    """The concept entries of the KB's word index: (text, metadata), as the search has them."""
    import kb_integrity
    data, verdict = kb_integrity.load_verified_pickle(KB / "lexical_index" / "bm25.pkl", KB)
    if data is None:
        pytest.fail(f"the KB's word index does not load: {verdict.reason}")
    return [(t, dict(m)) for t, m in zip(data["texts"], data["metas"]) if (m or {}).get("type") == "concept"]


def _read_page(text: str):
    m = srv.guide_pages._READ.search(text)
    return m.group(1).split("guide:", 1)[1].rsplit("'", 1)[0] if m else None


def test_the_server_leaves_every_entry_of_a_rebuilt_kb_as_the_build_wrote_it(entries, pages):
    """One rule for the page of an entry (finding 36): an entry that ends in the call keeps
    its text and the call becomes its read field; one the build left without a call is not
    pointed at a page at answer time. Build two, made before the rule, fails it on 11."""
    if not any(_read_page(t) for t, _ in entries):
        pytest.skip("this KB was built before its entries ended in the call (KB 0.2.2): "
                    "the server reads every concept hit by its term")
    rewritten = []
    for text, meta in entries:
        hit = {"content": text, "metadata": dict(meta)}
        srv.guide_pages.rewrite_hit(hit, pages)
        m = srv.guide_pages._READ.search(text)
        if m:
            assert hit["read"] == m.group(1) and hit["content"] == text[:m.start()], meta["term"]
        elif "read" in hit or hit["content"] != text:
            rewritten.append(meta["term"])
    assert rewritten == []


def test_every_page_a_search_entry_reads_answers_by_name(entries, pages):
    """Concept entries rank lower in the search (ticket 86); none leaves the index, and the
    page each one reads answers get_operator_info(operator_name='guide:<page>')."""
    assert len(entries) > 500
    read = set()
    for text, meta in entries:
        name = _read_page(text)
        page = pages.entry_page(name) if name else pages.entry_page(str(meta.get("term") or ""))
        assert page is not None or name is None, (meta["term"], name)
        if page is not None:
            read.add(page.page)
    palette = {n for n in read if n.startswith("Palette:")}
    assert len(read) > 300 and len(palette) > 40
    for name in sorted(read):
        d = _ask(operator_name="guide:" + name)
        assert d.get("found") and d.get("page") == name and d.get("stub"), name
