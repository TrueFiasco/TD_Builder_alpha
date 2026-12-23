"""What a component costs to run (ticket 40, MCP API 1.13.0).

``get_cook_performance`` ranks the operators under a path by their own cook time
(CPU and GPU), gives each one's share of the frame (1000 / cook rate ms) and how
long ago it last cooked (the same age ``get_top_info`` gives, ticket 13), caps the
list with the totals and the count left out, and lists the components directly
under the path with their whole cost (own plus children) so a large project can be
read one branch at a time. Read-only: no undo step, the edit counter does not move.

Measured on TouchDesigner 2025.33550: reading ``cookTime``, ``cpuCookTime``,
``gpuCookTime`` or ``cookAbsFrame`` does not make an operator cook; one that
stopped cooking keeps its last numbers.

Seams: the capture service with a stand-in ``td``; the client with a fake HTTP
client.
"""
from __future__ import annotations

import asyncio
import os
import types
from unittest import mock

import pytest
from live_fakes import GetClient, load_webserver_module

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_CAPTURE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "capture_service.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


cap = load_webserver_module(_CAPTURE_PY, "td_capture_service_cook_perf")
live = load_webserver_module(_LIVE_PY, "td_live_client_cook_perf")

NOW = 1000


class _Op:
    valid = True

    def __init__(self, path, optype="noiseTOP", cpu=0.0, gpu=0.0, last=NOW, parent=None,
                 children_cpu=0.0, children_gpu=0.0):
        self.path = path
        self.name = path.rsplit("/", 1)[-1] or "/"
        self.OPType = optype
        self.family = next((f for f in ("CHOP", "COMP", "TOP", "SOP", "DAT", "MAT", "POP")
                            if optype.endswith(f)), "TOP")
        self.isCOMP = self.family == "COMP"
        self.cpuCookTime, self.gpuCookTime = cpu, gpu
        self.cookTime = cpu
        self.cookAbsFrame = last
        self.childrenCPUCookTime, self.childrenGPUCookTime = children_cpu, children_gpu
        self.children = []
        self.cooks = 0
        if parent is not None:
            parent.children.append(self)

    def cook(self, *a, **k):  # the tool must never make anything cook
        self.cooks += 1

    def findChildren(self, maxDepth=None, **kw):
        out = []
        for c in self.children:
            out.append(c)
            if maxDepth is None or maxDepth > 1:
                out.extend(c.findChildren(None if maxDepth is None else maxDepth - 1))
        return out


def _tree():
    root = _Op("/", "baseCOMP")
    ui = _Op("/ui", "baseCOMP", parent=root)
    _Op("/ui/heavy_ui", "textDAT", cpu=99.0, parent=ui)
    proj = _Op("/project1", "containerCOMP", cpu=0.05, parent=root,
               children_cpu=10.0, children_gpu=6.0)
    _Op("/project1/blur1", "blurTOP", cpu=0.2, gpu=8.0, parent=proj)
    _Op("/project1/noise1", "noiseTOP", cpu=0.1, gpu=0.5, parent=proj)
    _Op("/project1/script1", "scriptCHOP", cpu=9.0, parent=proj)
    _Op("/project1/old", "noiseTOP", cpu=50.0, gpu=1.0, last=NOW - 624, parent=proj)
    _Op("/project1/never", "nullTOP", cpu=0.0, gpu=0.0, last=-1, parent=proj)
    fx = _Op("/project1/fx", "baseCOMP", cpu=0.01, parent=proj, children_cpu=1.5, children_gpu=0.25)
    _Op("/project1/fx/level1", "levelTOP", cpu=1.5, gpu=0.25, parent=fx)
    return root


@pytest.fixture
def perf(monkeypatch):
    def run(tree=None, **kw):
        tree = tree or _tree()
        index = {o.path: o for o in [tree] + tree.findChildren()}
        undo = mock.MagicMock(name="ui.undo")
        monkeypatch.setattr(cap.td, "op", lambda p: index.get(p))
        monkeypatch.setattr(cap.td, "absTime", types.SimpleNamespace(frame=NOW), raising=False)
        monkeypatch.setattr(cap.td, "project", types.SimpleNamespace(cookRate=60), raising=False)
        monkeypatch.setattr(cap.td, "ui", types.SimpleNamespace(undo=undo), raising=False)
        r = cap.CaptureService().get_cook_performance(**kw)
        run.undo, run.index = undo, index
        return r
    return run


def _ok(r):
    assert r["success"] is True, r
    return r["data"]


def test_ranked_by_cpu_plus_gpu_with_shares_and_ages(perf):
    d = _ok(perf(path="/project1"))
    paths = [r["path"] for r in d["rows"]]
    assert paths[:3] == ["/project1/old", "/project1/script1", "/project1/blur1"]
    blur = next(r for r in d["rows"] if r["path"] == "/project1/blur1")
    assert blur["cpu_ms"] == 0.2 and blur["gpu_ms"] == 8.0
    assert blur["gpu_share"] == pytest.approx(48.0)  # 8 ms of a 16.67 ms frame
    assert blur["frames_since_cook"] == 0 and blur["cooked_recently"] is True
    old = d["rows"][0]
    assert old["frames_since_cook"] == 624 and old["cooked_recently"] is False
    assert d["budget_ms"] == pytest.approx(1000 / 60) and d["cook_rate"] == 60


def test_every_family_is_covered(perf):
    d = _ok(perf(path="/project1"))
    fams = {r["family"] for r in d["rows"]}
    assert {"TOP", "CHOP", "COMP"} <= fams


ONE_OF_EACH = {"TOP": "noiseTOP", "CHOP": "lfoCHOP", "SOP": "boxSOP", "DAT": "textDAT",
               "MAT": "phongMAT", "POP": "gridPOP", "COMP": "baseCOMP"}


def test_every_family_is_ranked_and_each_filter_gives_its_own(perf):
    """Ticket 40's 'every operator family is covered', for all seven (ticket 133): the
    tree above has TOPs, CHOPs and COMPs only."""
    assert set(ONE_OF_EACH) == set(cap._COOK_PERF_FAMILIES)

    def tree():
        root = _Op("/", "baseCOMP")
        proj = _Op("/project1", "containerCOMP", parent=root)
        for i, optype in enumerate(ONE_OF_EACH.values()):
            _Op(f"/project1/{optype}1", optype, cpu=0.1 * (i + 1), parent=proj)
        return root
    d = _ok(perf(tree=tree(), path="/project1"))
    assert {r["family"] for r in d["rows"] if r["path"] != "/project1"} == set(ONE_OF_EACH)
    for fam, optype in ONE_OF_EACH.items():
        d = _ok(perf(tree=tree(), path="/project1", family=fam.lower()))
        assert [r["path"] for r in d["rows"] if r["path"] != "/project1"] == [
            f"/project1/{optype}1"], fam


def test_capped_with_totals_and_the_count_left_out(perf):
    d = _ok(perf(path="/project1", limit=2))
    assert len(d["rows"]) == 2 and d["returned"] == 2
    assert d["measured"] == 7   # every operator with a cook time; 'never' has none
    assert d["left_out"] == 5 and d["next_offset"] == 2
    assert d["never_cooked"] == 1 and d["stale"] == 1
    # The frame total counts only what cooked recently: an old number is not a cost now.
    assert d["recent_cpu_ms"] == pytest.approx(0.05 + 0.2 + 0.1 + 9.0 + 0.01 + 1.5)
    assert d["recent_gpu_ms"] == pytest.approx(8.0 + 0.5 + 0.25)
    assert d["recent_cpu_share"] == pytest.approx(d["recent_cpu_ms"] / (1000 / 60) * 100)


def test_touchdesigners_own_flag_counts_as_recent_after_a_slow_frame(perf):
    tree = _tree()
    blur = next(o for o in tree.findChildren() if o.path == "/project1/blur1")
    blur.cookAbsFrame = NOW - 2          # absTime.frame jumped after a slow frame
    blur.cookedPreviousFrame = True
    d = _ok(perf(tree=tree, path="/project1"))
    row = next(r for r in d["rows"] if r["path"] == "/project1/blur1")
    assert row["cooked_recently"] is True and row["frames_since_cook"] == 2
    assert d["recent_gpu_ms"] == pytest.approx(8.0 + 0.5 + 0.25)


def test_pages(perf):
    d = _ok(perf(path="/project1", limit=2, offset=2))
    assert [r["rank"] for r in d["rows"]] == [3, 4]
    assert d["left_out"] == 3 and d["next_offset"] == 4
    last = _ok(perf(path="/project1", limit=10, offset=6))
    assert last["returned"] == 1 and "next_offset" not in last and last["left_out"] == 0


def test_sort_by_gpu(perf):
    d = _ok(perf(path="/project1", sort="gpu", limit=1))
    assert d["rows"][0]["path"] == "/project1/blur1" and d["sort"] == "gpu"


def test_family_filter(perf):
    d = _ok(perf(path="/project1", family="chop"))
    assert [r["path"] for r in d["rows"]] == ["/project1/script1"]
    assert d["filter"] == {"family": "CHOP"}


def test_branches_sum_what_cooked_recently_inside_each_component(perf):
    d = _ok(perf(path="/project1"))
    b = {x["path"]: x for x in d["branches"]}
    assert b["/project1/fx"]["cpu_ms"] == pytest.approx(0.01 + 1.5)
    assert b["/project1/fx"]["gpu_ms"] == pytest.approx(0.25)
    assert b["/project1/fx"]["operators"] == 2 and b["/project1/fx"]["stale"] == 0


def test_branches_do_not_trust_touchdesigners_children_totals(perf):
    tree = _tree()
    fx = next(o for o in tree.findChildren() if o.path == "/project1/fx")
    fx.childrenCPUCookTime = 99.0  # measured: it can keep an old total
    d = _ok(perf(tree=tree, path="/project1"))
    assert {x["path"]: x for x in d["branches"]}["/project1/fx"]["cpu_ms"] == pytest.approx(1.51)


def test_the_root_leaves_out_touchdesigners_interface(perf):
    d = _ok(perf(path="/"))
    assert all(not r["path"].startswith(("/ui", "/sys")) for r in d["rows"])
    assert d["interface_left_out"] is True


def test_the_serving_webserver_component_is_left_out(perf, monkeypatch):
    tree = _tree()
    proj = next(o for o in tree.children if o.path == "/project1")
    ws = _Op("/project1/mcp_webserver_base", "baseCOMP", parent=proj)
    _Op("/project1/mcp_webserver_base/mcp_webserver_script", "textDAT", cpu=115.0, parent=ws)
    monkeypatch.setattr(cap.td, "parent", lambda *a: ws, raising=False)
    d = _ok(perf(tree=tree, path="/project1"))
    assert all("mcp_webserver_base" not in r["path"] for r in d["rows"])
    assert all("mcp_webserver_base" not in b["path"] for b in d["branches"])
    assert d["bridge_left_out"] == 2 and d["bridge"] == "/project1/mcp_webserver_base"


def test_read_only_no_undo_no_cook_no_edit_count(perf):
    d = _ok(perf(path="/project1"))
    assert perf.undo.startBlock.call_count == 0 and perf.undo.endBlock.call_count == 0
    assert all(o.cooks == 0 for o in perf.index.values())
    assert "mutation_seq" not in d


def test_refusals(perf):
    assert perf(path="/nowhere")["success"] is False
    r = perf(path="/project1", sort="memory")
    assert r["success"] is False and "cpu" in r["error"]
    r = perf(path="/project1", family="XYZ")
    assert r["success"] is False and "POP" in r["error"]
    r = perf(path="/project1", limit=0)
    assert r["success"] is False


def test_limit_is_held_to_the_cap(perf):
    d = _ok(perf(path="/project1", limit=10_000))
    assert d["limit"] == cap.COOK_PERF_MAX_LIMIT


# ---- the client -----------------------------------------------------------------

def _text(monkeypatch, payload, **args):
    client = GetClient(payload)
    monkeypatch.setattr(live, "TDClient", lambda **kw: client)
    out = asyncio.run(live.call_live_tool("get_cook_performance", args or {"path": "/project1"}))
    return "\n".join(c.text for c in out), client


def test_client_renders_ranked_rows_age_and_what_was_left_out(monkeypatch, perf):
    d = _ok(perf(path="/project1", limit=3))
    text, client = _text(monkeypatch, {"success": True, "data": d}, path="/project1", limit=3)
    assert client.calls[0][0] == "/api/feedback/cook/performance"
    assert client.calls[0][1]["path"] == "/project1" and client.calls[0][1]["limit"] == 3
    assert text.index("/project1/old") < text.index("/project1/script1") < text.index("/project1/blur1")
    assert "624 frames ago" in text and "48.0 %" in text
    assert "4 more" in text and "offset=3" in text
    assert "1 never cooked" in text
    assert "/project1/fx" in text  # the branch table


def test_client_on_an_older_component_says_so(monkeypatch):
    text, _ = _text(monkeypatch, {"success": False,
                                  "error": "No route matched: GET /api/feedback/cook/performance"})
    assert "older than 1.13.0" in text and "cpuCookTime" in text


def test_the_tool_is_read_only():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "get_cook_performance")
    assert tool.annotations.readOnlyHint is True
