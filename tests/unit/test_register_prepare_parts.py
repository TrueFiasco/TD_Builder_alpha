"""CM1 — register_component(prepare=true) stays under the 24 KB answer budget.

A prepare answer lists one interface skeleton per component, and directory=
expands to every .tox in a folder; real many-parameter components run to
~13 KB each, so two of them already passed the budget. Over budget the answer
now comes in parts of whole skeletons (the same mechanism the KB lookups use):
each part fits, says which part it is and gives the exact call for the next.
Under budget the answer is unchanged.

Hermetic: the registration engine is faked at the module seam the handler
loads it from; the real dispatch is driven.
"""
from __future__ import annotations

import asyncio
import json
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024  # pinned literal, independent of the server constant


def _skeleton(i):
    return {"name": f"comp{i:02d}", "tox_path": f"comp{i:02d}.tox", "ok": True,
            "custom_parameters": [{"name": f"Par{k}", "label": "L" * 40,
                                   "menu": [{"token": f"t{j}", "label": "x" * 20}
                                            for j in range(6)]}
                                  for k in range(30)]}


@pytest.fixture()
def engine(monkeypatch):
    eng = types.ModuleType("td_user_components_engine")
    eng.prepare_specs = lambda specs: [_skeleton(i) for i in range(len(specs))]
    monkeypatch.setitem(sys.modules, "td_user_components_engine", eng)
    return eng


def _call(args):
    return asyncio.run(srv._dispatch_tool("register_component", args))[0].text


def _specs(n):
    return [{"tox_path": f"comp{i:02d}.tox"} for i in range(n)]


def test_small_prepare_answer_is_unchanged(engine):
    out = json.loads(_call({"specs": _specs(1), "prepare": True}))
    assert out["ok"] is True and "_part" not in out
    assert [p["name"] for p in out["prepared"]] == ["comp00"]


def test_large_prepare_answer_comes_in_parts_that_each_fit(engine):
    args = {"specs": _specs(12), "prepare": True}
    first = _call(args)
    assert len(first.encode("utf-8")) <= BUDGET
    head = json.loads(first)["_part"]
    assert head["of"] > 1 and "part=2" in head["next"]
    assert "register_component(" in head["next"]
    names = []
    for k in range(1, head["of"] + 1):
        text = _call(dict(args, part=k))
        assert len(text.encode("utf-8")) <= BUDGET, f"part {k}"
        out = json.loads(text)
        assert out["ok"] is True and out["_part"]["part"] == k
        names += [p["name"] for p in out["prepared"]]
    assert names == [f"comp{i:02d}" for i in range(12)], "parts join to the whole"


def test_a_part_out_of_range_is_an_error_that_says_the_range(engine):
    out = json.loads(_call({"specs": _specs(12), "prepare": True, "part": 99}))
    assert out["ok"] is False and out["error"]["kind"] == "bad_part"
    assert "part 1 of" in out["error"]["message"]
