"""What a capture reads and what it says about it (ticket 199).

* The minimum, maximum and average of a CHOP's channel were those of its first 1,000
  samples, without a word: a channel of 5,000 samples, zeros and then ones, had the
  maximum 0. They are those of all samples now; where a channel cannot be read at once,
  the answer says which samples they are of.
"""
from __future__ import annotations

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
