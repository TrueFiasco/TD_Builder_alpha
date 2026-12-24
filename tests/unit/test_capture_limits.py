"""What a capture reads and what it says about it (ticket 199).

* The minimum, maximum and average of a CHOP's channel were those of its first 1,000
  samples, without a word: a channel of 5,000 samples, zeros and then ones, had the
  maximum 0. They are those of all samples now; where a channel cannot be read at once,
  the answer says which samples they are of.
* The size of a capture, the depth of a network layout and the columns of a captured
  table have an upper limit, named in the tool text and in the refusal or the answer.
"""
from __future__ import annotations

import asyncio
import os
import types

import pytest
from live_fakes import MODULES_DIR, load_webserver_module

np = pytest.importorskip("numpy")
_CAPTURE = os.path.join(MODULES_DIR, "mcp", "services", "capture_service.py")


@pytest.fixture
def capture(monkeypatch):
    """``capture(node)``: the capture service in a project that holds this node."""
    def make(node):
        td = types.ModuleType("td")
        td.op = {node.path: node}.get
        td.parent = lambda: None
        return load_webserver_module(_CAPTURE, "capture_limits", monkeypatch, td)
    return make


# ---- a CHOP's numbers --------------------------------------------------------------

class _Chan:
    def __init__(self, name, values, whole=True):
        self.name, self._values, self._whole = name, values, whole
        self.single_reads = 0

    def __getitem__(self, i):
        self.single_reads += 1
        return float(self._values[i])

    def eval(self):
        return float(self._values[-1])

    def numpyArray(self):
        if not self._whole:
            raise RuntimeError("not cooked")
        return np.asarray(self._values, dtype=np.float32)


def _chop(*chans):
    samples = len(chans[0]._values)
    chop = types.SimpleNamespace(path="/project1/wave", name="wave", family="CHOP",
                                 OPType="patternCHOP", numChans=len(chans),
                                 numSamples=samples, rate=60.0)

    class Chop(types.SimpleNamespace):
        def __getitem__(self, i):
            return chans[i]
    return Chop(**vars(chop))


def _data(service, node):
    r = service.CaptureService().capture_op_viewer(node.path)
    assert r["success"] is True, r
    return r["data"]


ZEROS_THEN_ONES = [0.0] * 2500 + [1.0] * 2500


def _said(live_server, data):
    return "\n".join(c.text for c in live_server.td_live_client._render_op_capture(data))


@pytest.mark.parametrize("whole", [True, False])
def test_only_an_older_component_is_said_to_leave_samples_out(capture, live_server, whole):
    """An older one read the first 1,000 samples and gave the numbers as the channel's."""
    chop = _chop(_Chan("tx", ZEROS_THEN_ONES, whole))
    data = _data(capture(chop), chop)
    assert "older than MCP API" not in _said(live_server, data)
    older = {k: v for k, v in data.items() if k != "min_max_avg_of"}
    older["channels"] = [{k: v for k, v in c.items() if k != "min_max_avg_of"}
                         for c in data["channels"]]
    text = _said(live_server, older)
    assert "older than MCP API 1.22.0" in text and "first 1,000 samples" in text
    assert "older than" not in _said(live_server, {**older, "num_samples": 1000})


def test_the_numbers_of_a_long_channel_are_those_of_all_its_samples(capture):
    chan = _Chan("chan1", ZEROS_THEN_ONES)
    node = _chop(chan)
    data = _data(capture(node), node)
    [row] = data["channels"]
    assert (row["min"], row["max"], row["avg"]) == (0.0, 1.0, 0.5)
    assert all(type(row[k]) is float for k in ("min", "max", "avg")), "plain numbers for JSON"
    assert data["min_max_avg_of"] == "all 5,000 samples"
    assert chan.single_reads == 0, "read at once, not sample by sample"
    assert "samples" not in row


def test_a_channel_that_cannot_be_read_at_once_says_how_far_its_numbers_go(capture):
    node = _chop(_Chan("a", ZEROS_THEN_ONES), _Chan("b", ZEROS_THEN_ONES, whole=False))
    data = _data(capture(node), node)
    assert [c["max"] for c in data["channels"]] == [1.0, 0.0]
    assert data["min_max_avg_of"] == "all 5,000 samples"
    assert "min_max_avg_of" not in data["channels"][0]
    assert data["channels"][1]["min_max_avg_of"] == "the first 1,000 of 5,000 samples"


@pytest.mark.parametrize("whole", [True, False])
def test_a_short_channel_still_comes_with_its_samples(capture, whole):
    node = _chop(_Chan("chan1", [0.0, 0.5, 2.0], whole))
    data = _data(capture(node), node)
    [row] = data["channels"]
    assert row["samples"] == [0.0, 0.5, 2.0] and (row["min"], row["max"]) == (0.0, 2.0)
    assert "min_max_avg_of" not in row


# ---- the size of a capture ---------------------------------------------------------

@pytest.mark.parametrize("family", ["TOP", "SOP"])
@pytest.mark.parametrize("asked", [4097, "4097", 100000.0])
def test_a_size_over_the_limit_is_refused_before_anything_is_made(capture, family, asked):
    made = []
    host = types.SimpleNamespace(path="/project1", op=lambda n: None,
                                 create=lambda *a: made.append(a))
    node = types.SimpleNamespace(path="/project1/n", name="n", family=family, OPType="x",
                                 width=8192, height=8192, parent=lambda: host,
                                 cook=lambda force=False: None, valid=True)
    service = capture(node).CaptureService()
    r = service.capture_op_viewer(node.path, resolution=asked, prime_only=True)
    assert r["success"] is False and "up to 4096" in r["error"] and str(asked) in r["error"]
    if family == "TOP":
        r = service.capture_top_output(node.path, asked)
        assert r["success"] is False and "up to 4096" in r["error"]
    assert made == []


def test_the_limit_itself_is_taken(capture):
    module = capture(types.SimpleNamespace(path="/x"))
    assert module._parse_capture_size(4096) == module._parse_capture_size("4096") == 4096


# ---- the columns of a table --------------------------------------------------------

class _Table(types.SimpleNamespace):
    family, OPType = "DAT", "tableDAT"

    def __getitem__(self, at):
        self.reads.append(at)
        return types.SimpleNamespace(val=f"r{at[0]}c{at[1]}")


def _table(rows, cols, text="t"):
    return _Table(path="/project1/t", name="t", numRows=rows, numCols=cols, text=text, reads=[])


def test_a_wide_table_comes_with_its_first_columns_and_says_so(capture):
    node = _table(3, 5000)
    data = _data(capture(node), node)
    assert [len(row) for row in data["table"]] == [50, 50, 50]
    assert data["table"][2][49] == "r2c49" and data["cols"] == 5000
    assert data["truncated"] is True and data["cut"] == "the first 50 of 5,000 columns"
    assert len({c for _r, c in node.reads}) == 50, "the rest is not read"


def test_everything_left_out_of_a_dat_is_named(capture):
    node = _table(120, 60, "x" * 5001)
    assert _data(capture(node), node)["cut"] == (
        "the first 100 of 120 rows; the first 50 of 60 columns; "
        "the first 5,000 of 5,001 characters of the text")


def test_a_table_that_fits_is_whole(capture):
    node = _table(100, 50)
    data = _data(capture(node), node)
    assert data["truncated"] is False and "cut" not in data
    assert len(data["table"]) == 100 and len(data["table"][0]) == 50


# ---- the depth of a layout ---------------------------------------------------------

def _comp(asked):
    def find(**how):
        asked.append(how)
        return []
    return types.SimpleNamespace(path="/project1", findChildren=find, op=lambda n: None)


@pytest.mark.parametrize("depth", [11, "11", 0, -1, "all", 2.5, None, True])
def test_a_depth_outside_the_limits_is_refused(capture, depth):
    asked = []
    r = capture(_comp(asked)).CaptureService().capture_network_layout("/project1", depth=depth)
    assert r["success"] is False and "from 1 to 10" in r["error"] and repr(depth) in r["error"]
    assert asked == []


@pytest.mark.parametrize("depth,read", [(1, 1), ("3", 3), (10, 10), (2.0, 2)])
def test_a_depth_inside_them_is_read(capture, depth, read):
    asked = []
    assert capture(_comp(asked)).CaptureService().capture_network_layout(
        "/project1", depth=depth)["success"] is True
    assert asked == [{"maxDepth": read}]


# ---- the client --------------------------------------------------------------------

def _schemas(live):
    return {t.name: t.inputSchema["properties"] for t in live.TD_LIVE_TOOLS}


def test_the_tool_texts_name_the_limits_of_the_component(live_server, capture):
    live = live_server.td_live_client
    module = capture(types.SimpleNamespace(path="/x"))
    assert live.MAX_CAPTURE_SIZE == module.MAX_CAPTURE_SIZE == 4096
    assert live.MAX_LAYOUT_DEPTH == module.MAX_LAYOUT_DEPTH == 10
    tools = _schemas(live)
    assert "up to 4096" in tools["capture_top_output"]["resolution"]["description"]
    assert "up to 4096" in tools["capture_op_viewer"]["resolution"]["description"]
    assert tools["capture_op_viewer"]["resolution"]["maximum"] == 4096
    depth = tools["capture_network_layout"]["depth"]
    assert "up to 10" in depth["description"] and (depth["minimum"], depth["maximum"]) == (1, 10)
    [viewer] = [t for t in live.TD_LIVE_TOOLS if t.name == "capture_op_viewer"]
    assert f"{module.MAX_TABLE_ROWS} rows, {module.MAX_TABLE_COLUMNS} columns" in viewer.description


@pytest.mark.parametrize("tool,arguments,words", [
    ("capture_top_output", {"operator_path": "/a", "resolution": 5000}, "up to 4096"),
    ("capture_op_viewer", {"operator_path": "/a", "resolution": 5000}, "up to 4096"),
    ("capture_network_layout", {"comp_path": "/a", "depth": 11}, "from 1 to 10"),
])
def test_the_client_refuses_them_too_since_an_older_component_does_not(
        live_server, monkeypatch, tool, arguments, words):
    """The schema check of the installed ``mcp`` does it first; the oldest one allowed has none."""
    live = live_server.td_live_client

    def no_request(*args, **kwargs):
        raise AssertionError("nothing may be sent")
    monkeypatch.setattr(live, "TDClient", no_request)
    answer = asyncio.run(live.call_live_tool(tool, arguments))
    assert isinstance(answer, live.LiveFailure) and words in answer[0].text
