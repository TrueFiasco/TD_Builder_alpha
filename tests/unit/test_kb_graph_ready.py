"""Exact KB lookups answer as soon as the graph is loaded, not after search warm-up.

`_load_kb` has two halves: the knowledge graph (seconds) and the search stack
(embedding model + vector store + reranker; minutes on a cold machine). A long
real-world build lost one exact lookup in four to "still loading" answers that
were only waiting on the second half. These tests hold the loader between its
two halves and check what each kind of tool answers in that window.

Since ticket 228 a question to a KB that is still loading waits for it, up to
KB_WAIT_S (25 s), and is refused only after that. Before, it was refused at
once, which made a second call out of an answer that was seconds away.

Hermetic: the graph and the search adapter are faked at the module-global seams
`_load_kb` uses; the adapter blocks on an Event so the window is deterministic.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

_BASELINE = {
    "_KB_STATUS": "pending",
    "_KB_REASON": "",
    "_DENSE_COUNT": None,
    "knowledge_graph": None,
    "hybrid_search": None,
    "_KB_WARMUP_PLANNED": False,
}
REAL_LIMIT = srv.KB_WAIT_S if hasattr(srv, "KB_WAIT_S") else None


@pytest.fixture(autouse=True)
def _kb_state_reset(monkeypatch):
    # The refusals below come after the wait: a short one here.
    monkeypatch.setattr(srv, "KB_WAIT_S", 0.2, raising=False)
    for k, v in _BASELINE.items():
        setattr(srv, k, v)
    yield
    for k, v in _BASELINE.items():
        setattr(srv, k, v)


class _FakeGraph:
    """Just enough UnifiedGraphQuery for `_load_kb` and `get_operator_info`."""

    def __init__(self, **_kw):
        self.nodes = ["noiseTOP"]

    def get_operator_info(self, name):
        if name.lower() != "noise top":
            return None
        return {"name": "Noise TOP", "family": "TOP", "summary": "Noise.",
                "wiki_parameters": {"amp": {"type": "float", "description": "Amplitude."}}}


@pytest.fixture
def held_loader(monkeypatch, tmp_path):
    """Run `_load_kb` on a thread and park it after the graph half.

    Yields once the graph is published; releasing `gate` lets the search half
    finish (healthy, 1234 documents)."""
    kb = tmp_path / "KB"
    (kb / "vector_db").mkdir(parents=True)
    gp = kb / "knowledge_graph_enhanced.gpickle"
    gp.write_bytes(b"fake")
    monkeypatch.setattr(srv, "enhanced_graph_path", gp)
    monkeypatch.setattr(srv, "graphrag_json_path", kb / "graphrag.json")
    monkeypatch.setattr(srv, "enriched_wiki_path", kb / "operators.json")
    monkeypatch.setattr(srv, "vectordb_path", kb / "vector_db")
    monkeypatch.setattr(srv, "_vector_db_ro_doc_count", lambda p: 1234)
    monkeypatch.setattr(srv, "UnifiedGraphQuery", _FakeGraph)

    gate, entered = threading.Event(), threading.Event()

    def _slow_adapter(**_kw):
        entered.set()
        assert gate.wait(10), "test never released the loader"
        return SimpleNamespace(
            vector_search=SimpleNamespace(doc_count=1234),
            search=lambda q, n_results=5: {"query": q, "semantic_results": []})

    monkeypatch.setattr(srv, "UnifiedSearchAdapter", _slow_adapter)
    t = threading.Thread(target=srv._load_kb, daemon=True)
    t.start()
    assert entered.wait(10), "loader never reached the search half"
    try:
        yield SimpleNamespace(gate=gate, thread=t)
    finally:
        gate.set()
        t.join(10)


def _call(name, args):
    out = asyncio.run(srv.call_tool(name, args))
    return out[0].text


def _together(*calls, then=lambda: None):
    """Several calls in one event loop, as the server runs them: the calls in the order
    they were answered, each (tool, its answer). ``then`` runs once every call but the
    first is answered."""
    done = []

    async def one(name, args):
        done.append((name, (await srv.call_tool(name, args))[0].text))

    async def all_of_them():
        first = asyncio.ensure_future(one(*calls[0]))
        await asyncio.sleep(0)                     # the first call is on its way
        for call in calls[1:]:
            await one(*call)
        assert not first.done(), "the first call did not wait"
        then()
        await first

    asyncio.run(all_of_them())
    return done


def test_a_question_waits_for_the_kb_and_no_other_call_waits_with_it(held_loader, monkeypatch):
    monkeypatch.setattr(srv, "KB_WAIT_S", 10)
    done = _together(("hybrid_search", {"query": "noise"}),
                     ("get_operator_info", {"operator_name": "Noise TOP"}),
                     ("get_server_info", {}), then=held_loader.gate.set)
    assert [name for name, _ in done] == ["get_operator_info", "get_server_info", "hybrid_search"]
    assert json.loads(done[0][1])["name"] == "Noise TOP"
    assert json.loads(done[2][1])["query"] == "noise", "the answer, not a refusal"


def test_a_question_before_the_graph_waits_for_the_graph_only(monkeypatch):
    monkeypatch.setattr(srv, "KB_WAIT_S", 10)
    srv._KB_STATUS = "warming"

    def graph_is_there():
        srv.knowledge_graph = _FakeGraph()
        srv._KB_STATUS = "graph_ready"

    done = _together(("get_operator_info", {"operator_name": "Noise TOP"}),
                     ("get_server_info", {}), then=graph_is_there)
    assert json.loads(done[-1][1])["name"] == "Noise TOP"


@pytest.mark.parametrize("ends, status", [("failed", "kb_failed"), ("partial", "kb_partial")])
def test_a_load_that_fails_ends_the_wait(monkeypatch, ends, status):
    monkeypatch.setattr(srv, "KB_WAIT_S", 10)
    monkeypatch.setattr(srv, "_KB_REASON", "the reason")
    srv._KB_STATUS = "warming"
    done = _together(("hybrid_search", {"query": "noise"}), ("get_server_info", {}),
                     then=lambda: setattr(srv, "_KB_STATUS", ends))
    assert json.loads(done[-1][1])["error"]["status"] == status


def test_the_refusal_after_the_wait_says_how_long_it_was(held_loader):
    err = json.loads(_call("hybrid_search", {"query": "noise"}))["error"]
    assert err["status"] == "kb_warming" and err["waited_seconds"] == 0.2
    assert err["message"].startswith("This call waited 0.2 s."), err


def test_it_waits_from_the_start_of_the_server(monkeypatch):
    """The server starts loading two seconds after it started: a question in that time
    waits too. Where nothing is going to load the KB (a test, a script) none does."""
    err = json.loads(_call("hybrid_search", {"query": "noise"}))["error"]
    assert err["status"] == "kb_warming" and "waited_seconds" not in err
    monkeypatch.setattr(srv, "_KB_WARMUP_PLANNED", True, raising=False)
    err = json.loads(_call("hybrid_search", {"query": "noise"}))["error"]
    assert err["waited_seconds"] == 0.2


def test_the_limit_is_under_the_one_of_the_client():
    """Some clients give up on a call after about 45 s."""
    assert REAL_LIMIT == 25


def test_exact_lookup_answers_while_search_still_loading(held_loader):
    assert srv._KB_STATUS == "graph_ready"

    info = json.loads(_call("get_operator_info", {"operator_name": "Noise TOP"}))
    assert info.get("name") == "Noise TOP"          # a real answer, not an envelope

    hs = json.loads(_call("hybrid_search", {"query": "noise"}))
    assert hs["ok"] is False
    assert hs["error"]["status"] == "kb_warming"
    # The refusal tells the caller exact lookups already work.
    assert "get_operator_info" in hs["error"]["message"]


def test_register_component_still_waits_for_search(held_loader):
    out = json.loads(_call("register_component", {"source_path": "x.tox"}))
    assert out["error"]["status"] == "kb_warming"


def test_get_server_info_reports_graph_ready(held_loader):
    data = json.loads(_call("get_server_info", {}))["data"]
    assert data["kb_status"] == "graph_ready"


def test_loader_finishes_ready_after_release(held_loader):
    held_loader.gate.set()
    held_loader.thread.join(10)
    assert srv._KB_STATUS == "ready"
    assert srv.hybrid_search is not None


def test_before_graph_every_kb_tool_waits():
    srv._KB_STATUS = "warming"
    for tool, args in (("get_operator_info", {"operator_name": "Noise TOP"}),
                       ("hybrid_search", {"query": "noise"})):
        out = json.loads(_call(tool, args))
        assert out["error"]["status"] == "kb_warming", tool


def test_warming_messages_allow_a_live_read_while_loading():
    """Owner ruling (ticket 16): the KB comes first, but while it is still
    loading a live read of the operator is allowed. Both warming answers say
    so, and say to retry after the given seconds."""
    for status, semantic in (("graph_ready", True), ("warming", False)):
        srv._KB_STATUS = status
        err = srv._kb_check(needs_semantic=semantic)
        msg = err["message"]
        assert "fall back" not in msg and "do NOT" not in msg, msg
        assert "live read" in msg and "retry" in msg.lower(), msg
        assert str(err["retry_after_seconds"]) in msg, msg
