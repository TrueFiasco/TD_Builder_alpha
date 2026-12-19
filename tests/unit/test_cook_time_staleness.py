"""A cook time says how old it is (ticket 13).

Measured on TouchDesigner 2025.33550 (2026-12-19): an operator nothing views or
uses stops cooking and keeps its last ``cookTime`` (a Noise TOP that cooked once
showed 50.3 ms 624 frames later); one that never cooked has ``cookAbsFrame`` -1
and ``cookTime`` 0.0. Reading ``cookTime`` or ``gpuMemory`` does not make it
cook; reading ``width``, ``height``, ``aspect`` or ``pixelFormat`` does (when it
needs one). So ``get_top_info`` takes the age BEFORE it reads the size, says
whether its own read made the operator cook (the cook time is then that cook),
and the client says plainly when the number is not the operator's cost now.
Existing fields are unchanged. An older component gives no age; the client says
the cook time may be old.

Seams: the capture service with a stand-in ``td``; the client with a fake HTTP
client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import types
from unittest import mock

import httpx
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_CAPTURE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "capture_service.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load(name, path):
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cap = _load("td_capture_service_cook_age", _CAPTURE_PY)
live = _load("td_live_client_cook_age", _LIVE_PY)

OLD_KEYS = {"operator_path", "width", "height", "aspect", "pixel_format", "gpu_memory", "cook_time"}


class _Top:
    aspect = 1.0
    pixelFormat, gpuMemory = "rgba8fixed", 262144

    def __init__(self, cook_abs_frame, cook_time, cooks_on_read=False, now=1000):
        self.cookAbsFrame, self.cookTime = cook_abs_frame, cook_time
        self._cooks_on_read, self._now = cooks_on_read, now

    @property
    def width(self):  # like TouchDesigner: reading the size cooks a TOP that needs it
        if self._cooks_on_read:
            self.cookAbsFrame, self.cookTime = self._now, 0.5
        return 256

    height = 256


@pytest.fixture
def info(monkeypatch):
    def run(top, now=1000, rate=60):
        monkeypatch.setattr(cap.td, "op", lambda p: top)
        monkeypatch.setattr(cap.td, "absTime", types.SimpleNamespace(frame=now), raising=False)
        monkeypatch.setattr(cap.td, "project", types.SimpleNamespace(cookRate=rate), raising=False)
        r = cap.CaptureService().get_top_info("/project1/noise1")
        assert r["success"] is True, r
        return r["data"]
    return run


def test_old_fields_are_unchanged(info):
    d = info(_Top(1000, 0.25))
    assert OLD_KEYS <= set(d)
    assert d["cook_time"] == 0.25 and d["width"] == 256


def test_cooking_every_frame_is_current(info):
    d = info(_Top(1000, 0.25), now=1000)
    assert d["cook_abs_frame"] == 1000 and d["frames_since_cook"] == 0
    assert d["cooked_recently"] is True and d["cook_rate"] == 60


def test_stopped_cooking_says_how_long_ago(info):
    d = info(_Top(376, 50.3), now=1000)
    assert d["frames_since_cook"] == 624 and d["cooked_recently"] is False


def test_never_cooked(info):
    d = info(_Top(-1, 0.0))
    assert d["cook_abs_frame"] == -1 and d["frames_since_cook"] is None
    assert d["cooked_recently"] is False


def test_the_age_is_taken_before_reading_the_size_cooks_it(info):
    d = info(_Top(376, 50.3, cooks_on_read=True, now=1000), now=1000)
    assert d["frames_since_cook"] == 624 and d["cooked_recently"] is False
    assert d["cooked_by_this_call"] is True
    assert d["cook_time"] == 0.5  # the field as before: read after the size


def test_a_never_cooked_top_cooked_by_the_call(info):
    d = info(_Top(-1, 0.0, cooks_on_read=True, now=1000), now=1000)
    assert d["frames_since_cook"] is None and d["cooked_by_this_call"] is True


def test_a_missing_attribute_never_breaks_the_answer(info):
    top = _Top(5, 1.0)
    del top.cookAbsFrame
    d = info(top)
    assert d["frames_since_cook"] is None and "cook_time" in d


# ---- the client -----------------------------------------------------------------

class _Client:
    def __init__(self, data):
        self.data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        return httpx.Response(200, json={"success": True, "data": self.data})


def _text(monkeypatch, data):
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(data))
    return asyncio.run(live.get_top_info({"operator_path": "/project1/noise1"}))[0].text


_BASE = {"operator_path": "/project1/noise1", "width": 256, "height": 256, "aspect": 1.0,
         "pixel_format": "rgba8fixed", "gpu_memory": 262144, "cook_time": 50.3}


def test_client_current_cook(monkeypatch):
    text = _text(monkeypatch, {**_BASE, "cook_abs_frame": 1000, "frames_since_cook": 0,
                               "cooked_recently": True, "cook_rate": 60})
    assert "50.300 ms" in text and "this frame" in text
    assert "⚠️" not in text


def test_client_stale_cook_says_so(monkeypatch):
    text = _text(monkeypatch, {**_BASE, "cook_abs_frame": 376, "frames_since_cook": 624,
                               "cooked_recently": False, "cook_rate": 60})
    assert "624 frames ago" in text and "10.4 s" in text
    assert "not cooked recently" in text and "not its cost now" in text


def test_client_cook_made_by_this_call(monkeypatch):
    text = _text(monkeypatch, {**_BASE, "cook_time": 0.5, "cook_abs_frame": 376,
                               "frames_since_cook": 624, "cooked_recently": False,
                               "cooked_by_this_call": True, "cook_rate": 60})
    assert "0.500 ms" in text and "this call" in text
    assert "624 frames ago" in text and "10.4 s" in text
    assert "not its cost" in text


def test_client_never_cooked_before_this_call(monkeypatch):
    text = _text(monkeypatch, {**_BASE, "cook_time": 0.5, "cook_abs_frame": -1,
                               "frames_since_cook": None, "cooked_recently": False,
                               "cooked_by_this_call": True})
    assert "never cooked before" in text and "this call" in text


def test_client_never_cooked(monkeypatch):
    text = _text(monkeypatch, {**_BASE, "cook_time": 0.0, "cook_abs_frame": -1,
                               "frames_since_cook": None, "cooked_recently": False})
    assert "never cooked" in text


def test_client_older_component_says_the_age_is_unknown(monkeypatch):
    text = _text(monkeypatch, dict(_BASE))
    assert "50.300 ms" in text
    assert "older" in text and "may be old" in text
