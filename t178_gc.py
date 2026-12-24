"""Ticket 178, MEASURING ONLY, never merged: how long Python's garbage collector runs during the
tests. T178_GC=freeze puts everything that is there after the collection of the tests out of the
collector's sight (gc.freeze), so a full collection walks only what the tests themselves made."""
import collections
import gc
import json
import os
import time

import pytest

_now = time.perf_counter
_t0, _began, _where = _now(), [0.0], ["(collection)"]
_sums, _long, _marks = collections.defaultdict(lambda: [0, 0.0]), [], {}


def _watch(phase, info):
    if phase == "start":
        _began[0] = _now()
        return
    took = _now() - _began[0]
    s = _sums[("collection" if _where[0] == "(collection)" else "tests", info["generation"])]
    s[0] += 1
    s[1] += took
    if took > 0.1:
        _long.append([_where[0], info["generation"], round(took, 3)])


gc.callbacks.append(_watch)
if os.environ.get("T178_GC", "").startswith("set-"):      # set-700-10-100: these thresholds
    gc.set_threshold(*map(int, os.environ["T178_GC"].split("-")[1:]))


def _peak():
    """MB: the most memory this process ever had (working set, commit)."""
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("peak_ws", "ws", "a", "b", "c", "d", "page", "peak_page")]
        c = Counters()
        c.cb = ctypes.sizeof(c)
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return [round(c.peak_ws / 2**20), round(c.peak_page / 2**20)]
    except (ImportError, AttributeError, OSError, ValueError):
        import resource
        return [round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), 0]


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session):
    _marks["collection_s"] = round(_now() - _t0, 1)
    _marks["objects"] = len(gc.get_objects())
    if os.environ.get("T178_GC") == "freeze":
        t = _now()
        gc.collect()
        gc.freeze()
        _marks.update(freeze_s=round(_now() - t, 2), frozen=gc.get_freeze_count())
    _where[0] = "(between tests)"


def pytest_runtest_logstart(nodeid, location):
    _where[0] = nodeid


def pytest_terminal_summary(terminalreporter):
    said = {f"{when}, generation {g}": [n, round(s, 1)] for (when, g), (n, s) in sorted(_sums.items())}
    terminalreporter.write_line("t178 gc: " + json.dumps({"threshold": gc.get_threshold(), "peak MB": _peak(), **_marks, **said}))
    terminalreporter.write_line(f"t178 gc: {len(_long)} pauses over 0.1 s, the longest: " + json.dumps(
        sorted(_long, key=lambda x: -x[2])[:12]))
