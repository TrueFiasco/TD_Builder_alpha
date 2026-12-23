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


def test_an_operator_name_that_is_also_a_page_says_so(kg, pages):
    pointed = 0
    for p in pages.pages:
        if p.kind in ("empty", "redirect"):
            continue
        info = kg.get_operator_info(p.page)
        if info is None:
            continue
        d = _ask(operator_name=p.page)
        if info.get("has_wiki_docs") is False and info.get("has_enriched") is False:
            assert d.get("page") == p.page, p.page        # no documentation: the page answers
        else:
            assert "guide:" in d["guide_page"], p.page    # the operator answers, and points
            pointed += 1
    assert pointed >= 20


def test_particle_is_the_sop_and_points_to_the_page():
    d = _ask(operator_name="Particle")
    assert d["family"] == "SOP" and "guide:Particle" in d["guide_page"]
    assert _ask(operator_name="guide:Particle")["page"] == "Particle"
