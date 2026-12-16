"""capture_top_output honours its ``resolution`` argument (build-review ticket 12, part D).

The server used to take ``resolution`` and never read it: every TOP capture came
back at the TOP's own size. It now scales so the longest side is the size asked
for (aspect kept, never enlarged) through a temporary Select TOP, reports the
delivered and the original size, and refuses a size that makes no sense.

Stub lane: drives the pure Python of capture_service with a fake ``td``. The
scaling calls themselves (Select TOP, custom output resolution, same-frame
saveByteArray from another COMP) were proven live on TD 099.2025.33070.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_CAPTURE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "capture_service.py")
_HANDLERS_PY = os.path.join(_MODULES_DIR, "mcp", "controllers", "feedback_handlers.py")


class FakeTop:
    family = "TOP"
    OPType = "noiseTOP"

    def __init__(self, path, width, height, parent=None):
        self.path = path
        self.name = path.rsplit("/", 1)[-1]
        self.valid = True
        self.width = width
        self.height = height
        self._parent = parent

    def cook(self, force=False):
        pass

    def saveByteArray(self, ext, quality=1.0):
        return b"o" * 100

    def parent(self):
        return self._parent


class FakeScaler:
    """A temporary Select TOP: its size is whatever its custom resolution says."""

    OPType = "selectTOP"

    def __init__(self, host, name, fail_save=False):
        self.path = f"{host.path}/{name}"
        self.name = name
        self.valid = True
        self.par = types.SimpleNamespace()
        self._host = host
        self._fail_save = fail_save
        self.destroyed = False

    @property
    def width(self):
        return self.par.resolutionw

    @property
    def height(self):
        return self.par.resolutionh

    def cook(self, force=False):
        pass

    def saveByteArray(self, ext, quality=1.0):
        if self._fail_save:
            raise RuntimeError("readback failed")
        return b"s" * 10

    def destroy(self):
        self.destroyed = True
        self.valid = False
        self._host.children.pop(self.name, None)


class FakeComp:
    def __init__(self, path, fail_save=False):
        self.path = path
        self.valid = True
        self.children = {}
        self.created = []
        self._fail_save = fail_save

    def op(self, name):
        return self.children.get(name)

    def create(self, optype, name):
        assert optype == "selectTOP"
        s = FakeScaler(self, name, fail_save=self._fail_save)
        self.children[name] = s
        self.created.append(s)
        return s


def _load(monkeypatch, registry, server_comp):
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    td_stub = types.ModuleType("td")
    td_stub.op = lambda path: registry.get(path)
    if isinstance(server_comp, Exception):
        def _parent():
            raise server_comp
        td_stub.parent = _parent
    else:
        td_stub.parent = lambda: server_comp
    monkeypatch.setitem(sys.modules, "td", td_stub)
    spec = importlib.util.spec_from_file_location("td_capture_size_undertest", _CAPTURE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CaptureService()


def _setup(monkeypatch, width=1280, height=720, fail_save=False, server_comp=None):
    server = FakeComp("/mcp_webserver_base", fail_save=fail_save)
    user_parent = FakeComp("/project1", fail_save=fail_save)
    top = FakeTop("/project1/noise1", width, height, parent=user_parent)
    registry = {top.path: top}
    svc = _load(monkeypatch, registry, server if server_comp is None else server_comp)
    return svc, server, user_parent, top


@pytest.mark.parametrize("value", ["original", None, ""])
def test_original_keeps_full_size_and_creates_nothing(monkeypatch, value):
    svc, server, user_parent, _ = _setup(monkeypatch)
    r = svc.capture_top_output("/project1/noise1", value)
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert (d["width"], d["height"]) == (1280, 720)
    assert (d["original_width"], d["original_height"]) == (1280, 720)
    assert d["scaled"] is False
    assert not server.created and not user_parent.created


@pytest.mark.parametrize("value", [512, "512", " 512 ", 512.0])
def test_landscape_scales_longest_side_keeps_aspect(monkeypatch, value):
    svc, server, user_parent, top = _setup(monkeypatch)
    r = svc.capture_top_output("/project1/noise1", value)
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert (d["width"], d["height"]) == (512, 288)
    assert (d["original_width"], d["original_height"]) == (1280, 720)
    assert d["scaled"] is True
    assert d["bytes_raw"] == 10  # the scaled image, not the original
    # Built in the server's own component, never the user's network, and removed.
    assert len(server.created) == 1 and not user_parent.created
    scaler = server.created[0]
    assert scaler.par.top == top.path
    assert scaler.par.outputresolution == "custom"
    assert scaler.destroyed is True and not server.children


def test_portrait_scales_height_to_the_size(monkeypatch):
    svc, server, _, _ = _setup(monkeypatch, width=400, height=900)
    d = svc.capture_top_output("/project1/noise1", "512")["data"]
    assert (d["width"], d["height"]) == (228, 512)
    assert (d["original_width"], d["original_height"]) == (400, 900)


@pytest.mark.parametrize("width,height,value", [(1280, 720, 1280), (1280, 720, 2048), (640, 480, "1024")])
def test_never_enlarges(monkeypatch, width, height, value):
    svc, server, _, _ = _setup(monkeypatch, width=width, height=height)
    r = svc.capture_top_output("/project1/noise1", value)
    d = r["data"]
    assert d["scaled"] is False
    assert (d["width"], d["height"]) == (d["original_width"], d["original_height"])
    assert not server.created


@pytest.mark.parametrize("bad", [0, -5, "0", "abc", "640x400", "12.5", 1.5, True, [512]])
def test_nonsense_size_is_refused_in_words(monkeypatch, bad):
    svc, server, user_parent, _ = _setup(monkeypatch)
    r = svc.capture_top_output("/project1/noise1", bad)
    assert r["success"] is False
    assert "resolution" in r["error"] and "original" in r["error"]
    assert not server.created and not user_parent.created


def test_temp_operator_removed_when_capture_fails(monkeypatch):
    svc, server, _, _ = _setup(monkeypatch, fail_save=True)
    r = svc.capture_top_output("/project1/noise1", 256)
    assert r["success"] is False
    assert server.created and server.created[0].destroyed is True
    assert not server.children


def test_stale_scaler_from_a_crashed_call_is_replaced(monkeypatch):
    svc, server, _, _ = _setup(monkeypatch)
    svc.capture_top_output("/project1/noise1", 256)
    name = server.created[0].name
    stale = FakeScaler(server, name)
    server.children[name] = stale
    r = svc.capture_top_output("/project1/noise1", 256)
    assert r["success"] is True
    assert stale.destroyed is True and not server.children


def test_falls_back_to_target_parent_when_server_comp_unknown(monkeypatch):
    svc, server, user_parent, _ = _setup(monkeypatch, server_comp=RuntimeError("no parent"))
    d = svc.capture_top_output("/project1/noise1", 256)["data"]
    assert (d["width"], d["height"]) == (256, 144)
    assert user_parent.created and user_parent.created[0].destroyed is True
    assert not user_parent.children


# ---- HTTP handler: a falsy size must reach the service, not become "original" ----

def _load_handlers(monkeypatch, seen):
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    import mcp  # the real package; only its .services children are stubbed

    def _stub(name, **attrs):
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        monkeypatch.setitem(sys.modules, name, m)
        return m

    class _Svc:
        def capture_top_output(self, operator_path, resolution, format="jpeg", quality=0.85):
            seen.append(resolution)
            return {"success": True}

    _stub("mcp.services")
    _stub("mcp.services.capture_service", capture_service=_Svc())
    _stub("mcp.services.error_monitor", error_monitor=object())
    _stub("mcp.services.glsl_status", glsl_status_service=object())
    spec = importlib.util.spec_from_file_location("td_feedback_handlers_undertest", _HANDLERS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_handler_passes_a_zero_size_through(monkeypatch):
    seen = []
    h = _load_handlers(monkeypatch, seen)
    h.captureTopOutput(body={"operator_path": "/a", "resolution": 0})
    h.captureTopOutput(body={"operator_path": "/a", "resolution": 512})
    h.captureTopOutput(body={"operator_path": "/a"})
    assert seen == [0, 512, "original"]


# ---- client: the answer states the delivered and the original size ----------

def _load_live_client():
    path = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")
    spec = importlib.util.spec_from_file_location("td_live_client_capture_size", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_client_note_names_original_size():
    note = _load_live_client()._top_capture_size_note
    assert note({"original_width": 1280, "original_height": 720, "scaled": True}) == \
        " (scaled from the original 1280x720)"
    kept = note({"original_width": 640, "original_height": 480, "scaled": False,
                 "requested_resolution": 1024})
    assert "640x480" in kept and "1024" in kept and "never enlarged" in kept
    assert note({"original_width": 640, "original_height": 480, "scaled": False,
                 "requested_resolution": "original"}) == " (the original size)"
    # An older webserver sends no original size: say nothing extra.
    assert note({"width": 640, "height": 480}) == ""
