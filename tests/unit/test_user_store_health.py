"""hybrid_search reports a failing user component store honestly (AM11).

`_retrieval_backend.user_store_active` only checked that a user store was
loaded, so it stayed true while every query to that store failed and the
user's own components silently dropped out of the results. It now reads false
when this search could not query the store, and `user_store_error` says why.

Hermetic: RetrievalStack and UnifiedSearchAdapter are built without their KB
load; the user collection is faked.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))
sys.path.insert(0, str(REPO / "MCP" / "server_core" / "search"))

import retrieval_stack as rs  # noqa: E402


class _Emb:
    def tolist(self):
        return [0.0]


class _Model:
    def encode(self, *_a, **_k):
        return _Emb()


class _Coll:
    def __init__(self, fail):
        self.fail = fail

    def query(self, **_k):
        if self.fail:
            raise RuntimeError("collection is gone")
        return {"ids": [["u1"]], "documents": [["doc"]], "metadatas": [[{}]],
                "distances": [[0.2]]}

    def get(self, **_k):
        if self.fail:
            raise RuntimeError("collection is gone")
        return {"ids": ["u1"], "documents": ["doc"], "metadatas": [{}]}


def _stack(fail):
    st = rs.RetrievalStack.__new__(rs.RetrievalStack)
    st.model = _Model()
    st.cfg = SimpleNamespace(user_top=5)
    st._user = rs._UserStore(_Coll(fail), 1, {"glowpulse": "h"}, [("glowpulse", "glowpulse")])
    return st


def test_failed_user_queries_are_recorded():
    st = _stack(fail=True)
    st._inject_user({}, "use glowpulse here")
    assert "collection is gone" in (st._user_query_error or "")


def test_a_healthy_user_query_clears_the_error():
    st = _stack(fail=True)
    st._inject_user({}, "use glowpulse here")
    st._user.collection.fail = False
    pool = {}
    st._inject_user(pool, "use glowpulse here")
    assert st._user_query_error is None
    assert "u1" in pool


def test_a_repeated_failure_is_warned_once_per_cause(capsys):
    """The per-query stderr warnings had no once-guard: every search against a
    broken store printed them again. One line per distinct cause."""
    st = _stack(fail=True)
    for _ in range(4):
        st._inject_user({}, "use glowpulse here")
    err = capsys.readouterr().err
    assert err.count("user dense pre-select failed") == 1
    assert err.count("user exact-name injection failed") == 1
    assert "collection is gone" in (st._user_query_error or ""), "still reported"


def _adapter(stack):
    import unified_search as us
    ad = us.UnifiedSearchAdapter.__new__(us.UnifiedSearchAdapter)
    ad.retrieval_stack = stack
    ad.knowledge_graph = None
    return ad


def test_backend_report_says_the_user_store_failed():
    st = _stack(fail=True)
    st.search = lambda q, n: (st._inject_user({}, q), [])[1]
    env = _adapter(st)._enhanced_search("glowpulse", 5, False, 1)
    back = env["_retrieval_backend"]
    assert back["user_store_active"] is False
    assert "collection is gone" in back["user_store_error"]


def test_backend_report_healthy_user_store_is_active():
    st = _stack(fail=False)
    st.search = lambda q, n: (st._inject_user({}, q), [])[1]
    env = _adapter(st)._enhanced_search("glowpulse", 5, False, 1)
    assert env["_retrieval_backend"]["user_store_active"] is True
    assert "user_store_error" not in env["_retrieval_backend"]
