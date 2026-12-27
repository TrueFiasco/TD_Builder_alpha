"""Save to the next numbered file, never through a dialog (build-review ticket 08).

Owner ruling: scripts may save, as long as the save cannot raise a dialog.
``save_td_project(mode="increment")`` saves unsaved work to the next free numbered
file beside the project (the project moves to it); ``mode="checkpoint"`` (default)
is unchanged. The script tool refuses the dialog-capable forms of ``project.save``.

Known from a long real-world build: a save asked as ``name.N.toe`` landed as N+1 and
TouchDesigner also rewrote the unnumbered ``name.toe``. So N is picked above every
number on disk, the file really written is read back from ``project.name`` /
``project.folder``, and a save that left no file is reported as failed.

All against fakes of ``td.project``; TouchDesigner's real behaviour is an owner check.
"""
from __future__ import annotations

import ast
import asyncio
import copy
import importlib.util
import json
import os
import pickle
import re
import sys
import threading
import time
import types
from unittest import mock

import httpx
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")
_SESSION_PY = os.path.join(_MODULES_DIR, "mcp", "controllers", "session_handlers.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load_api_service():
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location("td_webserver_api_service_save_inc", _API_SERVICE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api_service()


@pytest.fixture(autouse=True)
def _restore_points_in_tmp(monkeypatch, tmp_path):
    """The service writes restore-point copies under TD_RESTORE_DIR, else into the
    user's real ~/.td_builder/restore_points: keep them in this test's folder."""
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "restore_points"))


# ---- fakes ---------------------------------------------------------------------

class _Project:
    """A fake td.project. ``behaviour``:
      "as_asked"  - writes the path asked and moves the project to it;
      "n_plus_one" - writes N+1 instead, rewrites the unnumbered file, moves to N+1;
      "nothing"   - returns False, writes nothing, stays put;
      "raises"    - raises RuntimeError.
    """

    def __init__(self, folder, name, behaviour="as_asked"):
        self.folder, self.name = str(folder), name
        self.behaviour = behaviour
        self.calls = []

    def save(self, *args, **kwargs):
        self.calls.append(args)
        if self.behaviour == "raises":
            raise RuntimeError("disk full")
        if self.behaviour == "nothing":
            return False
        path = args[0]
        if self.behaviour == "n_plus_one":
            head, n, ext = path.rsplit(".", 2)
            path = f"{head}.{int(n) + 1}.{ext}"
            with open(head + ".toe", "wb") as f:
                f.write(b"rewritten")
        with open(path, "wb") as f:
            f.write(b"saved")
        self.folder, self.name = os.path.dirname(path), os.path.basename(path)
        return True


class _Op:
    def __init__(self, path, comp=False, cooking=True, storage=None):
        self.path = path
        self.isCOMP = comp
        self.allowCooking = cooking
        self.storage = storage or {}


class _Root:
    path = "/"

    def __init__(self, ops):
        self.ops = ops

    def findChildren(self, **kw):
        return list(self.ops)


def _touch(folder, *names):
    for n in names:
        (folder / n).write_bytes(b"x")


@pytest.fixture
def setup(monkeypatch, tmp_path):
    """Returns make(name, files, behaviour, ops, webserver) -> (service, project)."""

    def make(name="show.7.toe", files=("show.7.toe",), behaviour="as_asked",
             ops=(), webserver="/mcp_webserver_base"):
        _touch(tmp_path, *files)
        proj = _Project(tmp_path, name, behaviour)
        monkeypatch.setattr(api.td, "project", proj)
        monkeypatch.setattr(api.td, "op", lambda p: _Root(ops) if p == "/" else None)
        monkeypatch.setattr(api.td, "parent", lambda: types.SimpleNamespace(path=webserver))
        return api.TouchDesignerApiService(), proj

    return make


# ---- picking the number ---------------------------------------------------------

def test_saves_to_the_number_above_every_number_on_disk(setup, tmp_path):
    svc, proj = setup(files=("show.7.toe", "show.9.toe", "show.toe", "other.40.toe"))
    r = svc.save_project(mode="increment")
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert d["asked_path"] == str(tmp_path / "show.10.toe")
    assert d["path"] == str(tmp_path / "show.10.toe")
    assert d["landed_as_asked"] is True
    assert d["rebound"] is True and d["previous_path"] == str(tmp_path / "show.7.toe")
    assert proj.calls == [(str(tmp_path / "show.10.toe"),)]


def test_numbers_and_the_next_one_are_both_free(setup, tmp_path):
    svc, _ = setup(name="show.3.toe", files=("show.3.toe", "show.12.toe"))
    d = svc.save_project(mode="increment")["data"]
    assert d["asked_path"] == str(tmp_path / "show.13.toe")
    assert not (tmp_path / "show.14.toe").exists()


def test_an_unnumbered_project_goes_to_number_one(setup, tmp_path):
    svc, _ = setup(name="show.toe", files=("show.toe",))
    d = svc.save_project(mode="increment")["data"]
    assert d["asked_path"] == str(tmp_path / "show.1.toe")


def test_reports_the_file_really_written_not_the_one_asked(setup, tmp_path):
    svc, _ = setup(files=("show.7.toe", "show.toe"), behaviour="n_plus_one")
    r = svc.save_project(mode="increment")
    d = r["data"]
    assert r["success"] is True
    assert d["asked_path"] == str(tmp_path / "show.8.toe")
    assert d["path"] == str(tmp_path / "show.9.toe")
    assert d["landed_as_asked"] is False
    assert d["unnumbered_rewritten"] is True
    assert "show.9.toe" in d["message"] and "show.8.toe" in d["message"]


# ---- refusals ---------------------------------------------------------------------

class _Viewer:
    """The Op Viewer TOP a capture made and did not take away yet."""
    path, valid = "/project1/temp_opviewer_capture_pts", True

    def __init__(self, proj):
        self.proj = proj

    def destroy(self):
        self.valid, self.saves_before = False, len(self.proj.calls)


def test_the_viewers_of_captures_are_gone_before_the_file_is_written(setup, monkeypatch):
    """Ticket 192: one nobody came back for was saved with the project."""
    svc, proj = setup()
    from utils import temp_viewers
    monkeypatch.setattr(temp_viewers, "_viewers", {})
    viewer = _Viewer(proj)
    handle = temp_viewers.remember(viewer)
    assert svc.save_project(mode="increment")["success"] is True
    assert viewer.valid is False and viewer.saves_before == 0
    assert temp_viewers.find(handle) is None


def test_a_save_that_is_refused_leaves_the_viewers_alone(setup, monkeypatch):
    svc, proj = setup(name="untitled.toe", files=())
    from utils import temp_viewers
    monkeypatch.setattr(temp_viewers, "_viewers", {})
    viewer = _Viewer(proj)
    handle = temp_viewers.remember(viewer)
    assert svc.save_project(mode="increment")["success"] is False
    assert temp_viewers.find(handle) is viewer


def test_refuses_an_untitled_project(setup):
    svc, proj = setup(name="NewProject.toe", files=())
    r = svc.save_project(mode="increment")
    assert r["success"] is False and "never been saved" in r["error"]
    assert proj.calls == []


def test_refuses_a_missing_folder(setup, tmp_path, monkeypatch):
    svc, proj = setup()
    proj.folder = str(tmp_path / "gone")
    r = svc.save_project(mode="increment")
    assert r["success"] is False and "folder" in r["error"].lower()
    assert proj.calls == []


def test_refuses_a_target_that_exists(setup, tmp_path, monkeypatch):
    svc, proj = setup(files=("show.7.toe", "show.8.toe"))
    monkeypatch.setattr(api, "_next_numbered_path", lambda folder, base: str(tmp_path / "show.8.toe"))
    r = svc.save_project(mode="increment")
    assert r["success"] is False and "exists" in r["error"]
    assert proj.calls == []


def test_a_save_that_wrote_nothing_is_a_failure(setup):
    svc, proj = setup(behaviour="nothing")
    r = svc.save_project(mode="increment")
    assert r["success"] is False and "failed" in r["error"].lower()
    assert proj.calls


def test_a_save_that_raises_is_a_failure(setup):
    svc, _ = setup(behaviour="raises")
    r = svc.save_project(mode="increment")
    assert r["success"] is False and "disk full" in r["error"]


def test_unknown_mode_is_refused(setup):
    svc, proj = setup()
    r = svc.save_project(mode="overwrite")
    assert r["success"] is False and "checkpoint" in r["error"] and "increment" in r["error"]
    assert proj.calls == []


def test_checkpoint_stays_the_default_and_never_calls_project_save(setup, monkeypatch):
    svc, proj = setup()
    spy = mock.Mock()
    monkeypatch.setattr(api.TouchDesignerApiService, "_snapshot_toe", spy)
    for r in (svc.save_project(), svc.save_project(mode="checkpoint")):
        assert r["success"] is True and r["data"]["captured"] == "last_saved"
    assert spy.call_count == 2
    assert proj.calls == []


# ---- warnings, never blocking -----------------------------------------------------

def test_warnings_name_cooking_off_big_storage_and_the_webserver(setup):
    ops = [
        _Op("/project1/inputs", comp=True, cooking=False),
        _Op("/project1/ok", comp=True),
        _Op("/project1/bench", storage={"frames": b"x" * (3 * 1024 * 1024)}),
        _Op("/project1/small", storage={"a": 1}),
    ]
    svc, proj = setup(ops=ops)
    r = svc.save_project(mode="increment")
    assert r["success"] is True and proj.calls
    text = " ".join(r["data"]["warnings"])
    assert "/project1/inputs" in text and "cooking" in text.lower()
    assert "/project1/ok" not in text
    assert "/project1/bench" in text and "storage" in text.lower()
    assert "/mcp_webserver_base" in text
    assert r["data"]["checks_complete"] is True


def test_checks_stop_at_the_time_limit_and_the_save_still_happens(setup, monkeypatch):
    monkeypatch.setattr(api, "_SAVE_CHECK_SECONDS", 0.0)
    svc, proj = setup(ops=[_Op(f"/p/c{i}", comp=True, cooking=False) for i in range(50)])
    r = svc.save_project(mode="increment")
    assert r["success"] is True and proj.calls
    assert r["data"]["checks_complete"] is False
    assert any("stopped" in w for w in r["data"]["warnings"])


def test_increment_becomes_the_last_snapshot(setup, tmp_path):
    svc, _ = setup()
    svc._dirty_since_snapshot = True
    svc.save_project(mode="increment")
    status = svc.get_mutation_status()["data"]
    assert status["last_snapshot"]["path"] == str(tmp_path / "show.8.toe")
    assert status["last_snapshot"]["captured"] == "in_memory"
    assert status["api_dirty_since_snapshot"] is False


# ---- the script tool's guard --------------------------------------------------------

@pytest.mark.parametrize("script", [
    "project.save()",
    "td.project.save()",
    "x = 1\nif x:\n    project.save()\n",
])
def test_script_save_without_a_path_is_refused(setup, script):
    svc, proj = setup()
    r = svc.exec_python_script(script)
    assert r["success"] is False
    assert 'save_td_project(mode="increment")' in r["error"]
    assert "dialog" in r["error"]
    assert proj.calls == []


def test_script_save_onto_an_existing_literal_path_is_refused(setup, tmp_path):
    svc, proj = setup(files=("show.7.toe", "taken.toe"))
    for script in (f"project.save({str(tmp_path / 'taken.toe')!r})", "project.save('taken.toe')"):
        r = svc.exec_python_script(script)
        assert r["success"] is False, script
        assert "already exists" in r["error"]
    assert proj.calls == []


def test_script_save_to_a_new_explicit_path_is_allowed(setup, tmp_path):
    svc, proj = setup()
    target = str(tmp_path / "fresh.1.toe")
    r = svc.exec_python_script(f"project.save({target!r})")
    assert r["success"] is True, r.get("error")
    assert proj.calls == [(target,)]


# ---- HTTP handler -------------------------------------------------------------------

def _load_session_handlers(monkeypatch, seen):
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    import mcp  # noqa: F401 — the real package; only its .services children are stubbed

    class _Svc:
        def save_project(self, mode="checkpoint"):
            seen.append(mode)
            return {"success": True}

    for name, attrs in (("mcp.services", {}),
                        ("mcp.services.api_service", {"api_service": _Svc()})):
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        monkeypatch.setitem(sys.modules, name, m)
    spec = importlib.util.spec_from_file_location("td_session_handlers_undertest", _SESSION_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_handler_passes_the_mode(monkeypatch):
    seen = []
    h = _load_session_handlers(monkeypatch, seen)
    h.saveProject(body={"mode": "increment"})
    h.saveProject(body='{"mode": "increment"}')
    h.saveProject(body={})
    h.saveProject()
    assert seen == ["increment", "increment", "checkpoint", "checkpoint"]


# ---- client ---------------------------------------------------------------------------

def _load_live():
    spec = importlib.util.spec_from_file_location("td_live_client_save_inc", _LIVE_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load_live()


class _Client:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, endpoint, json=None):
        self.sent.append(json)
        return httpx.Response(200, json={"success": True, "data": self.data})


def _save(monkeypatch, args, data):
    sent = []
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(data, sent))
    return asyncio.run(live.save_td_project(args))[0].text, sent


_INC = {
    "saved": True, "mode": "increment", "captured": "in_memory",
    "asked_path": "C:/p/show.8.toe", "path": "C:/p/show.9.toe", "landed_as_asked": False,
    "previous_path": "C:/p/show.7.toe", "rebound": True, "unnumbered_rewritten": True,
    "warnings": ["COMP /project1/inputs has cooking switched off."], "checks_complete": True,
    "mutation_seq": 3, "message": "m",
}


def test_client_sends_the_mode_and_reports_the_file_written(monkeypatch):
    text, sent = _save(monkeypatch, {"mode": "increment"}, _INC)
    assert sent == [{"mode": "increment"}]
    assert "show.9.toe" in text and "show.8.toe" in text
    assert "/project1/inputs" in text
    assert "now" in text.lower()  # the open project moved


def test_client_says_so_when_an_older_webserver_made_a_checkpoint_instead(monkeypatch):
    old = {"saved": True, "captured": "last_saved", "path": "C:/p/Backup/show.tdbuilder-restore.toe",
           "source_path": "C:/p/show.7.toe", "source_mtime": "t", "rebound": False,
           "mutation_seq": 3}
    text, _ = _save(monkeypatch, {"mode": "increment"}, old)
    assert "not saved" in text.lower() or "does not support" in text.lower()
    assert "checkpoint" in text.lower()


def test_client_checkpoint_default_is_unchanged(monkeypatch):
    old = {"saved": True, "captured": "last_saved", "path": "P", "source_path": "S",
           "source_mtime": "t", "mutation_seq": 1}
    text, sent = _save(monkeypatch, {}, old)
    assert sent == [{}]
    assert text.startswith("## Checkpoint saved")


def test_client_refuses_an_unknown_mode(monkeypatch):
    text, sent = _save(monkeypatch, {"mode": "overwrite"}, _INC)
    assert sent == []
    assert "checkpoint" in text and "increment" in text


def test_client_schema_offers_both_modes():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "save_td_project")
    mode = tool.inputSchema["properties"]["mode"]
    assert mode["enum"] == ["checkpoint", "increment"] and mode["default"] == "checkpoint"


# ---- ticket 15: the Increment Filename preference and <base>.toe ------------------
#
# Measured on 2025.33550 and 2025.33070 (ticket 15 finding): with the preference
# ``ui.preferences['general.inc']`` at 1 or 2, ``project.save(path)`` writes the asked
# number plus one; at 0 it writes exactly the path. Separately, every save to a
# numbered name also writes ``<base>.toe`` (creating it if absent), whatever the
# preference. The save switches the preference off for the call and puts it back
# (also when the save fails); a rewritten ``<base>.toe`` is reported, not undone.

class _Prefs(dict):
    """A fake ``ui.preferences``: records every write; can refuse reads or writes."""

    def __init__(self, value=2, fail_read=False, fail_write=False):
        super().__init__({"general.inc": value})
        self.writes = []
        self.fail_read, self.fail_write = fail_read, fail_write

    def __getitem__(self, key):
        if self.fail_read:
            raise KeyError(key)
        return super().__getitem__(key)

    def __setitem__(self, key, value):
        if self.fail_write:
            raise RuntimeError("preference is read-only")
        self.writes.append(value)
        super().__setitem__(key, value)


class _TDProject(_Project):
    """Behaves as TouchDesigner was measured to: the number written depends on the
    preference, and ``<base>.toe`` is rewritten on every numbered save."""

    def __init__(self, folder, name, prefs, raises=False):
        super().__init__(folder, name, "as_asked")
        self.prefs, self.raises = prefs, raises
        self.pref_during_save = []

    def save(self, *args, **kwargs):
        path = args[0] if args else kwargs["path"]
        self.calls.append((path,))
        self.pref_during_save.append(dict.get(self.prefs, "general.inc"))
        if not os.path.isabs(path):
            path = os.path.join(self.folder, path)
        bump = dict.get(self.prefs, "general.inc") not in (0, None)
        base, n = api._split_numbered(os.path.basename(path))
        folder = os.path.dirname(path)
        unnumbered = os.path.join(folder, f"{base}.toe")
        if n is not None or bump:
            with open(unnumbered, "wb") as f:
                f.write(b"rewritten by TouchDesigner")
        if self.raises:
            raise RuntimeError("disk full")
        if bump:
            # Measured (ticket 15): x.2.toe lands on x.3.toe; x.toe also writes x.1.toe.
            path = os.path.join(folder, f"{base}.{(n or 0) + 1}.toe")
        with open(path, "wb") as f:
            f.write(b"saved")
        self.folder, self.name = os.path.dirname(path), os.path.basename(path)
        return True


@pytest.fixture
def td_like(monkeypatch, tmp_path):
    """make(name, files, prefs, raises) -> (service, project); files map name -> bytes."""

    def make(name="x.3.toe", files=None, prefs=None, raises=False):
        files = {"x.3.toe": b"three", "x.toe": b"the user's own x.toe"} if files is None else files
        for n, data in files.items():
            (tmp_path / n).write_bytes(data)
        prefs = _Prefs() if prefs is None else prefs
        proj = _TDProject(tmp_path, name, prefs, raises=raises)
        monkeypatch.setattr(api.td, "project", proj)
        monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(preferences=prefs))
        monkeypatch.setattr(api.td, "op", lambda p: _Root(()) if p == "/" else None)
        monkeypatch.setattr(api.td, "parent", lambda: types.SimpleNamespace(path="/mcp_webserver_base"))
        return api.TouchDesignerApiService(), proj

    return make


def test_preference_is_off_for_the_save_so_the_number_is_exact(td_like, tmp_path):
    svc, proj = td_like()
    r = svc.save_project(mode="increment")
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert proj.pref_during_save == [0]
    assert d["path"] == d["asked_path"] == str(tmp_path / "x.4.toe")
    assert d["landed_as_asked"] is True
    assert not (tmp_path / "x.5.toe").exists()
    assert proj.prefs["general.inc"] == 2
    assert d["increment_preference"] == {"before": 2, "switched_off": True, "restored": True}


def test_preference_goes_back_when_the_save_raises(td_like):
    svc, proj = td_like(raises=True)
    r = svc.save_project(mode="increment")
    assert r["success"] is False and "disk full" in r["error"]
    assert proj.pref_during_save == [0]
    assert proj.prefs["general.inc"] == 2


def test_preference_already_off_is_left_alone(td_like, tmp_path):
    prefs = _Prefs(value=0)
    svc, proj = td_like(prefs=prefs)
    d = svc.save_project(mode="increment")["data"]
    assert prefs.writes == []
    assert d["path"] == str(tmp_path / "x.4.toe")
    assert d["increment_preference"]["switched_off"] is False


def test_a_preference_that_cannot_be_read_does_not_stop_the_save(td_like, tmp_path):
    prefs = _Prefs(fail_read=True)
    svc, proj = td_like(prefs=prefs)
    r = svc.save_project(mode="increment")
    assert r["success"] is True
    assert prefs.writes == []
    d = r["data"]
    assert d["increment_preference"]["switched_off"] is False
    assert "read_error" in d["increment_preference"]
    # The read-back safety net still reports the file really written.
    assert d["path"] == str(tmp_path / "x.5.toe") and d["landed_as_asked"] is False


def test_rewritten_unnumbered_file_is_reported_not_undone(td_like, tmp_path):
    svc, _ = td_like()
    d = svc.save_project(mode="increment")["data"]
    assert (tmp_path / "x.toe").read_bytes() == b"rewritten by TouchDesigner"
    assert d["unnumbered_rewritten"] is True and d["unnumbered_existed"] is True
    assert "unnumbered_restored" not in d
    assert "also rewrote" in d["message"] and str(tmp_path / "x.toe") in d["message"]
    # No helper files left beside the project.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["x.3.toe", "x.4.toe", "x.toe"]


def test_created_unnumbered_file_is_reported(td_like, tmp_path):
    svc, _ = td_like(files={"x.3.toe": b"three"})
    d = svc.save_project(mode="increment")["data"]
    assert (tmp_path / "x.toe").exists()
    assert d["unnumbered_existed"] is False and d["unnumbered_rewritten"] is True
    assert "also made" in d["message"]


def test_a_preference_left_off_is_said_loudly(td_like, tmp_path, monkeypatch):
    prefs = _Prefs()
    svc, proj = td_like(prefs=prefs)
    real = proj.save

    def save_then_lock(*a, **k):
        out = real(*a, **k)
        prefs.fail_write = True
        return out

    monkeypatch.setattr(proj, "save", save_then_lock)
    d = svc.save_project(mode="increment")["data"]
    assert d["increment_preference"]["restored"] is False
    assert "Increment Filename" in d["message"] and "2" in d["message"]


# ---- ticket 15: client ------------------------------------------------------------

_INC_NEW = dict(_INC, path="C:/p/show.8.toe", landed_as_asked=True, unnumbered_path="C:/p/show.toe",
                unnumbered_existed=True, unnumbered_rewritten=True,
                increment_preference={"before": 2, "switched_off": True, "restored": True})


def test_client_says_touchdesigner_rewrote_the_unnumbered_file(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"}, _INC_NEW)
    assert "Also rewritten by TouchDesigner" in text and "show.toe" in text
    assert "older" not in text.lower() and "put back" not in text


def test_client_says_touchdesigner_created_the_unnumbered_file(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"}, dict(_INC_NEW, unnumbered_existed=False))
    assert "Also created by TouchDesigner" in text and "show.toe" in text


def test_client_is_loud_when_the_preference_was_not_put_back(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"},
                    dict(_INC_NEW, increment_preference={"before": 2, "switched_off": True,
                                                         "restored": False, "restore_error": "x"}))
    assert "Increment Filename" in text and "2" in text


def test_client_says_an_older_component_leaves_the_preference_on(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"}, dict(_INC, unnumbered_path="C:/p/show.toe"))
    assert "older" in text.lower() and "1.10.0" in text and "Increment Filename" in text
    assert "Also rewritten by TouchDesigner" in text and "show.toe" in text


# ---- ticket 64: the script guard checks the file TouchDesigner really writes ------
#
# Code review of 2026-12-20, finding 2. The guard looked only at the file named. With
# the Increment Filename preference at 1 or 2 TouchDesigner writes the number after the
# one asked (ticket 15), so ``project.save('show.3.toe')`` beside an existing
# ``show.4.toe`` passed the guard and landed on ``show.4.toe``: the overwrite dialog,
# which blocks every later request until someone clicks it. The keyword form
# ``project.save(path=...)`` skipped the check entirely. Never run live: the failing
# case IS that dialog.

def _script_save(td_like, tmp_path, script, files, prefs=None):
    svc, proj = td_like(name="other.toe", files=dict({"other.toe": b"open"}, **files), prefs=prefs)
    return svc.exec_python_script(script.replace("<dir>", str(tmp_path).replace("\\", "/"))), proj


@pytest.mark.parametrize("script", [
    "project.save('<dir>/show.3.toe')",          # positional, absolute
    "project.save('show.3.toe')",                # positional, relative to the project folder
    "project.save(path='<dir>/show.3.toe')",     # keyword
    "td.project.save(path='show.3.toe')",
])
def test_script_save_that_would_land_on_the_next_number_is_refused(td_like, tmp_path, script):
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"})
    assert r["success"] is False, "the guard let a save land on an existing file"
    assert proj.calls == []
    assert (tmp_path / "show.4.toe").read_bytes() == b"the user's show.4"
    assert "show.4.toe" in r["error"] and "already exists" in r["error"]
    assert "Increment Filename" in r["error"]
    assert 'save_td_project(mode="increment")' in r["error"]
    assert "dialog" in r["error"]


def test_an_unnumbered_script_save_also_writes_number_one(td_like, tmp_path):
    """Measured (ticket 15): with the preference on, a save to ``x.toe`` writes
    ``x.toe`` and ``x.1.toe``."""
    r, proj = _script_save(td_like, tmp_path, "project.save('<dir>/show.toe')",
                           {"show.1.toe": b"the user's show.1"})
    assert r["success"] is False and proj.calls == []
    assert "show.1.toe" in r["error"] and 'save_td_project(mode="increment")' in r["error"]
    assert (tmp_path / "show.1.toe").read_bytes() == b"the user's show.1"


@pytest.mark.parametrize("script", [
    "project.save(path='<dir>/taken.toe')",
    "project.save(path='taken.toe')",
    "project.save(path='<dir>/taken.toe', saveExternalToxs=True)",
])
def test_the_keyword_form_onto_an_existing_file_is_refused(td_like, tmp_path, script):
    r, proj = _script_save(td_like, tmp_path, script, {"taken.toe": b"taken"}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "already exists" in r["error"]
    assert 'save_td_project(mode="increment")' in r["error"]
    assert (tmp_path / "taken.toe").read_bytes() == b"taken"


def test_a_save_with_only_other_keywords_has_no_path(td_like, tmp_path):
    r, proj = _script_save(td_like, tmp_path, "project.save(saveExternalToxs=True)", {})
    assert r["success"] is False and proj.calls == []
    assert "no path" in r["error"] and 'save_td_project(mode="increment")' in r["error"]


def test_with_the_preference_off_only_the_named_file_counts(td_like, tmp_path):
    r, proj = _script_save(td_like, tmp_path, "project.save('<dir>/show.3.toe')",
                           {"show.4.toe": b"the user's show.4"}, prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")
    assert proj.name == "show.3.toe"
    assert (tmp_path / "show.4.toe").read_bytes() == b"the user's show.4"


def test_a_preference_that_cannot_be_read_counts_as_on(td_like, tmp_path):
    r, proj = _script_save(td_like, tmp_path, "project.save('<dir>/show.3.toe')",
                           {"show.4.toe": b"the user's show.4"}, prefs=_Prefs(fail_read=True))
    assert r["success"] is False and proj.calls == []
    assert "show.4.toe" in r["error"]


def test_a_script_save_with_both_numbers_free_goes_through(td_like, tmp_path):
    r, proj = _script_save(td_like, tmp_path, "project.save(path='<dir>/show.3.toe')", {})
    assert r["success"] is True, r.get("error")
    assert proj.calls == [(str(tmp_path).replace("\\", "/") + "/show.3.toe",)]
    assert proj.name == "show.4.toe"      # the preference is on: TouchDesigner's own bump


# ---- ticket 79: the guard follows the script in order ------------------------------
#
# Code review of 2026-12-23, findings 17 and 19. The guard read the Increment Filename
# preference once, before the script ran, and judged every save in the script with it,
# each against the disk as it was then. So a script that switched the preference off
# for its own save was refused, with a sentence that was not true for it; and a script
# that switched the preference ON before its save, a save to None, and the same new
# file saved twice all passed. Never run live: each failing case is the dialog.

_SWITCHED_OFF = (
    "ui.preferences['general.inc'] = 0\n"
    "project.save('<dir>/show.3.toe')\n"
    "ui.preferences['general.inc'] = 2\n"
)
_SWITCHED_OFF_TRY = (
    "old = ui.preferences['general.inc']\n"
    "ui.preferences['general.inc'] = 0\n"
    "try:\n"
    "    project.save('<dir>/show.3.toe')\n"
    "finally:\n"
    "    ui.preferences['general.inc'] = old\n"
)
_SWITCHED_OFF_IN_TRY = (
    "old = td.ui.preferences['general.inc']\n"
    "try:\n"
    "    td.ui.preferences['general.inc'] = 0\n"
    "    td.project.save(path='<dir>/show.3.toe')\n"
    "finally:\n"
    "    td.ui.preferences['general.inc'] = old\n"
)


@pytest.mark.parametrize("script", [_SWITCHED_OFF, _SWITCHED_OFF_TRY, _SWITCHED_OFF_IN_TRY])
def test_a_script_that_switches_the_preference_off_for_its_save_is_allowed(
        td_like, tmp_path, script):
    """Finding 17: this save writes exactly the name asked, as
    ``save_td_project(mode="increment")`` does itself. 1.14.0 allowed it."""
    prefs = _Prefs(value=2)
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=prefs)
    assert r["success"] is True, r.get("error")
    assert proj.name == "show.3.toe" and proj.pref_during_save == [0]
    assert (tmp_path / "show.4.toe").read_bytes() == b"the user's show.4"
    assert prefs["general.inc"] == 2


def test_the_same_save_without_the_switch_is_still_refused(td_like, tmp_path):
    r, proj = _script_save(td_like, tmp_path, "project.save('<dir>/show.3.toe')",
                           {"show.4.toe": b"the user's show.4"})
    assert r["success"] is False and proj.calls == []
    assert "show.4.toe" in r["error"] and "(it is 2)" in r["error"]


def test_a_save_after_the_script_switched_the_preference_back_on_is_judged_with_it(
        td_like, tmp_path):
    script = _SWITCHED_OFF + "project.save('<dir>/later.7.toe')\n"
    prefs = _Prefs(value=0)
    r, proj = _script_save(td_like, tmp_path, script, {"later.8.toe": b"the user's later.8"},
                           prefs=prefs)
    assert r["success"] is False
    assert proj.calls == [] and prefs.writes == []        # refused before anything ran
    assert "later.8.toe" in r["error"] and "already exists" in r["error"]
    assert "the script sets it to 2 before this save" in r["error"]
    assert "(it is" not in r["error"]                     # not the value read before the script


def test_a_script_that_switches_the_preference_on_and_saves_is_refused(td_like, tmp_path):
    """Finding 19: the mirror of finding 17. The preference read 0 before the script."""
    script = "ui.preferences['general.inc'] = 1\nproject.save('<dir>/show.3.toe')\n"
    prefs = _Prefs(value=0)
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=prefs)
    assert r["success"] is False
    assert proj.calls == [] and prefs.writes == []
    assert (tmp_path / "show.4.toe").read_bytes() == b"the user's show.4"
    assert "show.4.toe" in r["error"] and "the script sets it to 1 before this save" in r["error"]
    assert "(it is" not in r["error"]
    assert 'save_td_project(mode="increment")' in r["error"] and "dialog" in r["error"]


@pytest.mark.parametrize("change", [
    "if True:\n    ui.preferences['general.inc'] = 0",              # in a branch
    "for v in (0,):\n    ui.preferences['general.inc'] = v",        # in a loop
    "def off():\n    ui.preferences['general.inc'] = 0\noff()",     # in a function
    "ui.preferences['general.inc'] = int('0')",                     # not a number written out
    "ui.preferences['general.inc'] -= 2",
    "key = 'general.inc'\nui.preferences[key] = 0",                 # which preference?
    "ui.preferences.resetToDefaults()",
    # a handler ran after however much of the body ran
    "try:\n    ui.preferences['general.inc'] = 0\n    op('/nothing').par.x\nexcept Exception:\n    pass",
])
def test_a_change_of_the_preference_the_guard_cannot_follow_counts_as_on(
        td_like, tmp_path, change):
    script = change + "\nproject.save('<dir>/show.3.toe')\n"
    prefs = _Prefs(value=0)
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=prefs)
    assert r["success"] is False
    assert proj.calls == [] and prefs.writes == []
    assert "show.4.toe" in r["error"] and "cannot follow" in r["error"]
    assert "(it is" not in r["error"]      # no value is named that the script may have changed
    assert 'save_td_project(mode="increment")' in r["error"]


def test_a_save_in_a_handler_is_judged_without_a_value_once_the_body_sets_the_preference(
        td_like, tmp_path):
    script = ("try:\n    ui.preferences['general.inc'] = 0\n    project.save('<dir>/a.1.toe')\n"
              "except Exception:\n    project.save('<dir>/show.3.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "show.4.toe" in r["error"] and "cannot follow" in r["error"]


def test_a_number_set_in_finally_is_the_value_after_the_try(td_like, tmp_path):
    script = ("try:\n    ui.preferences['general.inc'] = 2\nfinally:\n"
              "    ui.preferences['general.inc'] = 0\nproject.save('<dir>/show.3.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=_Prefs(value=2))
    assert r["success"] is True, r.get("error")
    assert proj.name == "show.3.toe"


def test_a_save_in_a_function_is_not_followed_when_the_script_sets_the_preference(
        td_like, tmp_path):
    script = ("def snap():\n    project.save('<dir>/show.3.toe')\n"
              "ui.preferences['general.inc'] = 2\nsnap()\n")
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "show.4.toe" in r["error"] and "cannot follow" in r["error"]


def test_a_change_of_another_preference_is_not_the_guard_s_business(td_like, tmp_path):
    script = "ui.preferences['general.other'] = 1\nproject.save('<dir>/show.3.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")
    assert proj.name == "show.3.toe"


@pytest.mark.parametrize("script, shown", [
    ("project.save(None)", "project.save(None)"),
    ("project.save(path=None)", "project.save(path=None)"),
    ("td.project.save(None, saveExternalToxs=True)", "project.save(None)"),
])
def test_a_save_to_none_is_refused_as_a_save_with_no_path(td_like, tmp_path, script, shown):
    """Finding 19. Not measured in TouchDesigner: if None is taken as no path, the
    measurement is the save this guard exists to stop."""
    r, proj = _script_save(td_like, tmp_path, script, {})
    assert r["success"] is False and proj.calls == []
    assert r["error"].startswith(
        f"{shown} is taken as a save with no path, which is not allowed in "
        "execute_python_script: it can open TouchDesigner's overwrite dialog. Whether "
        "TouchDesigner takes None as no path was not measured; it is refused to be safe. ")
    assert 'save_td_project(mode="increment")' in r["error"]


@pytest.mark.parametrize("value", [0, 2])
@pytest.mark.parametrize("second", ["'<dir>/snap.1.toe'", "'snap.1.toe'", "path='<dir>/snap.1.toe'"])
def test_the_same_new_file_twice_in_one_script_is_refused(td_like, tmp_path, value, second):
    """Finding 19: the file is not there when the script is read; the second save lands
    on the file the first one wrote."""
    script = f"project.save('<dir>/snap.1.toe')\nproject.save({second})\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=value))
    assert r["success"] is False and proj.calls == []
    assert not (tmp_path / "snap.1.toe").exists() and not (tmp_path / "snap.2.toe").exists()
    assert "snap.1.toe" in r["error"]
    assert "an earlier project.save in this script writes" in r["error"]
    assert "already exists" not in r["error"]
    assert 'save_td_project(mode="increment")' in r["error"] and "dialog" in r["error"]


def test_with_the_preference_on_a_numbered_save_writes_the_next_number_not_its_own(
        td_like, tmp_path):
    """Measured (ticket 15): asked for ``snap.2.toe`` TouchDesigner writes ``snap.3.toe``
    and no ``snap.2.toe``. So a second save asked for ``snap.1.toe`` lands on a free
    ``snap.2.toe``: refusing it would say something that is not true."""
    script = "project.save('<dir>/snap.2.toe')\nproject.save('<dir>/snap.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=2))
    assert r["success"] is True, r.get("error")
    assert len(proj.calls) == 2
    assert (tmp_path / "snap.3.toe").exists() and (tmp_path / "snap.2.toe").exists()


def test_with_the_preference_on_a_save_named_after_the_file_an_earlier_one_wrote_is_refused(
        td_like, tmp_path):
    """The first save, asked for ``snap.1.toe``, writes ``snap.2.toe``; the second names
    that file. A save that names a file which is there is refused whatever the
    preference, as for a file on disk."""
    script = "project.save('<dir>/snap.1.toe')\nproject.save('<dir>/snap.2.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=2))
    assert r["success"] is False and proj.calls == []
    assert "targets " in r["error"] and "snap.2.toe, which an earlier project.save in this script writes: the file exists by then" in r["error"]
    assert "already exists" not in r["error"]


@pytest.mark.parametrize("value", [0, 2])
def test_the_unnumbered_file_a_numbered_save_writes_counts_as_written(td_like, tmp_path, value):
    """Measured (ticket 15): every numbered save writes ``<base>.toe`` as well."""
    script = "project.save('<dir>/snap.1.toe')\nproject.save('<dir>/snap.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=value))
    assert r["success"] is False and proj.calls == []
    assert "snap.toe, which an earlier project.save in this script writes" in r["error"]


@pytest.mark.parametrize("value, second", [(0, "snap.1.toe"), (2, "snap.2.toe"), (2, "snap.1.toe")])
def test_the_two_arms_of_a_branch_are_not_compared_with_each_other(
        td_like, tmp_path, value, second):
    """Only one of them runs. Saying "an earlier save writes it" would not be true."""
    script = (f"if len('a') == 1:\n    project.save('<dir>/snap.1.toe')\n"
              f"else:\n    project.save('<dir>/{second}')\n")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=value))
    assert r["success"] is True, r.get("error")
    assert len(proj.calls) == 1


@pytest.mark.parametrize("first", [
    "if len('a') == 2:\n    project.save('<dir>/snap.1.toe')",                 # a branch not taken
    "for _ in ():\n    project.save('<dir>/snap.1.toe')",                      # a loop
    "def snap():\n    project.save('<dir>/snap.1.toe')",                       # a function not called
    "try:\n    project.save('<dir>/snap.1.toe')\nexcept Exception:\n    pass",  # may have stopped short
])
def test_a_file_a_save_may_have_written_is_said_as_may(td_like, tmp_path, first):
    """A save in a branch, a loop, a function, or a ``try`` body with a handler may not
    have run when the next one does. The refusal says "may write", not "writes"."""
    script = first + "\nproject.save('<dir>/snap.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert ("snap.1.toe, which another project.save in this script may write: the file "
            "can exist by then, which can open TouchDesigner's overwrite dialog.") in r["error"]
    assert "an earlier project.save in this script writes" not in r["error"]
    assert 'save_td_project(mode="increment")' in r["error"]


def test_a_handler_s_save_onto_the_file_the_body_asked_for_is_refused_as_may(td_like, tmp_path):
    script = ("try:\n    project.save('<dir>/snap.1.toe')\n"
              "except Exception:\n    project.save('<dir>/snap.1.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "which another project.save in this script may write" in r["error"]


def test_two_handlers_are_not_compared_with_each_other(td_like, tmp_path):
    script = ("try:\n    op('/nothing')\n"
              "except KeyError:\n    project.save('<dir>/snap.1.toe')\n"
              "except Exception:\n    project.save('<dir>/snap.1.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")


def test_a_save_under_a_preference_that_is_not_known_may_write_either_file(td_like, tmp_path):
    """The preference cannot be read: the first save writes ``snap.1.toe`` or
    ``snap.2.toe``. A second save asked for ``snap.2.toe`` may land on it."""
    script = "project.save('<dir>/snap.1.toe')\nproject.save('<dir>/snap.2.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(fail_read=True))
    assert r["success"] is False and proj.calls == []
    assert "snap.2.toe, which another project.save in this script may write" in r["error"]


@pytest.mark.parametrize("value", [0, 2])
def test_two_saves_to_two_free_names_in_one_script_still_pass(td_like, tmp_path, value):
    script = "project.save('<dir>/a.1.toe')\nproject.save('<dir>/b.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=value))
    assert r["success"] is True, r.get("error")
    assert len(proj.calls) == 2


def test_a_relative_path_after_a_save_elsewhere_is_read_from_the_new_folder(td_like, tmp_path):
    """The project moves to the folder of its first save, so the second, relative one
    lands beside it."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    script = "project.save('<dir>/sub/a.1.toe')\nproject.save('b.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "b.1.toe" in r["error"] and "already exists" in r["error"]


# ---- ticket 135, finding 46: a save that may not have run does not move the folder ----
#
# Code review of 2026-12-23, range 8. Since MCP API 1.16.0 the guard read a relative
# path in the folder of the last save it had walked past, also when that save sat in a
# ``try`` body or a handler and may not have run: ``try: risky(); project.save
# ('C:/other/a.toe')`` / ``except: pass`` / ``project.save('b.toe')`` passed with
# ``b.toe`` in the project folder, which 1.15.0 refused. The other way round, a save in
# a branch, a loop or a function never moved the folder, so a relative path was not
# read where that save would have put the project. A save that may or may not have run
# leaves two folders the project can be in; a later relative path is read in both.

_MAY_NOT_HAVE_RUN = [
    "try:\n    op('/nothing')\n    project.save('<dir>/sub/a.1.toe')\nexcept Exception:\n    pass",
    "try:\n    op('/nothing')\nexcept Exception:\n    project.save('<dir>/sub/a.1.toe')",
    "try:\n    op('/nothing')\nexcept Exception:\n    pass\nelse:\n    project.save('<dir>/sub/a.1.toe')",
    "if len('a') == 2:\n    project.save('<dir>/sub/a.1.toe')",
    "for _ in ():\n    project.save('<dir>/sub/a.1.toe')",
    "def snap():\n    project.save('<dir>/sub/a.1.toe')",
    # Ticket 184, finding 65: the manager swallows the error and the script goes on.
    "import contextlib\nwith contextlib.suppress(Exception):\n    op('/nothing')\n"
    "    project.save('<dir>/sub/a.1.toe')",
]


@pytest.mark.parametrize("first", _MAY_NOT_HAVE_RUN)
def test_a_relative_path_is_still_read_in_the_folder_a_save_that_may_not_have_run_left(
        td_like, tmp_path, first):
    """The save to ``sub`` may not have run: the project can still be where it was,
    and ``b.1.toe`` is there."""
    (tmp_path / "sub").mkdir()
    script = first + "\nproject.save('b.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                           prefs=_Prefs(value=0))
    assert r["success"] is False, "a save that may not have run moved the folder"
    assert proj.calls == []
    assert (tmp_path / "b.1.toe").read_bytes() == b"the user's b.1"
    assert os.path.join(str(tmp_path), "b.1.toe") in r["error"]
    assert "already exists" in r["error"]


@pytest.mark.parametrize("first", _MAY_NOT_HAVE_RUN)
def test_a_relative_path_is_also_read_in_the_folder_a_save_that_may_have_run_moved_to(
        td_like, tmp_path, first):
    """The save to ``sub`` may have run: the project can be in ``sub``, and
    ``b.1.toe`` is there."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    script = first + "\nproject.save('b.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False, "a save that may have run did not count for the folder"
    assert proj.calls == []
    assert os.path.join(str(tmp_path), "sub", "b.1.toe") in r["error"]
    assert "already exists" in r["error"]


@pytest.mark.parametrize("first", _MAY_NOT_HAVE_RUN)
def test_a_relative_path_free_in_both_folders_goes_through(td_like, tmp_path, first):
    (tmp_path / "sub").mkdir()
    script = first + "\nproject.save('b.1.toe')\n"
    r, _proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")


def test_the_refusal_says_why_the_file_is_read_in_that_folder(td_like, tmp_path):
    (tmp_path / "sub").mkdir()
    script = _MAY_NOT_HAVE_RUN[0] + "\nproject.save('b.1.toe')\n"
    r, _proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                            prefs=_Prefs(value=0))
    assert r["success"] is False
    there = os.path.join(str(tmp_path), "b.1.toe")
    assert (f"project.save('b.1.toe') can land on {there}, which already exists: an earlier "
            "project.save in this script moves the project to another folder only if it "
            "runs, and a relative path is read in the folder the project is in by then. "
            "That can open TouchDesigner's overwrite dialog.") in r["error"]
    assert 'save_td_project(mode="increment")' in r["error"]


def test_a_save_that_ran_for_sure_makes_the_folder_known_again(td_like, tmp_path):
    """After the ``try`` the project is in one of two folders. The next save, at the
    top level and with a whole path, has run by the time the relative one does: the
    project is in ``other``, and ``b.1.toe`` in the first folder is not in the way."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "other").mkdir()
    script = (_MAY_NOT_HAVE_RUN[0] + "\nproject.save('<dir>/other/x.1.toe')\n"
              "project.save('b.1.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                           prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")
    assert (tmp_path / "other" / "b.1.toe").exists()
    assert (tmp_path / "b.1.toe").read_bytes() == b"the user's b.1"


def test_a_relative_save_after_a_save_that_may_not_have_run_may_write_in_either_folder(
        td_like, tmp_path):
    """``b.1.toe`` lands in the first folder or in ``sub``. A later save with a whole
    path onto either of them may land on it."""
    (tmp_path / "sub").mkdir()
    for folder in ("<dir>", "<dir>/sub"):
        script = (_MAY_NOT_HAVE_RUN[0] + "\nproject.save('b.1.toe')\n"
                  f"project.save('{folder}/b.1.toe')\n")
        r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
        assert r["success"] is False and proj.calls == [], folder
        assert "which another project.save in this script may write" in r["error"], folder


def test_the_same_relative_name_twice_after_such_a_save_is_refused(td_like, tmp_path):
    (tmp_path / "sub").mkdir()
    script = _MAY_NOT_HAVE_RUN[0] + "\nproject.save('b.1.toe')\nproject.save('b.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "may write" in r["error"]


def test_a_relative_path_after_a_top_level_save_elsewhere_is_not_read_in_the_old_folder(
        td_like, tmp_path):
    """The second class the 1.16.0 change allows again (the first: a script that
    switches the preference off for its save). The first save has run by the time the
    second does, so the project is in ``sub``: ``b.1.toe`` in the folder it left is
    not in the way. A component older than 1.16.0 read it there and refused."""
    (tmp_path / "sub").mkdir()
    script = "project.save('<dir>/sub/a.1.toe')\nproject.save('b.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                           prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")
    assert (tmp_path / "sub" / "b.1.toe").exists()
    assert (tmp_path / "b.1.toe").read_bytes() == b"the user's b.1"


def test_a_relative_save_lands_where_touchdesigner_was_measured_to_put_it(td_like, tmp_path):
    """The test above rests on this: after a save to another folder the project is
    there, and a relative path is read there. Measured on 2025.33550 (ticket 135), in
    one script; the stand-in used here does the same, file for file."""
    with open(os.path.join(_REPO_ROOT, "tests", "fixtures", "script_save_measured",
                           "relative_save_2025_33550.json"), encoding="utf-8") as f:
        measured = json.load(f)
    first, second = measured["first"], measured["second"]
    assert measured["before"]["folder"] == "<dir>/start"
    assert first["after"]["folder"] == second["after"]["folder"] == "<dir>/other"
    assert second["new_files"] == ["other/zz_second.2.toe", "other/zz_second.toe"]

    (tmp_path / "other").mkdir()
    script = f"project.save('{first['asked']}')\nproject.save('{second['asked']}')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=2))
    assert r["success"] is True, r.get("error")
    assert sorted("other/" + p.name for p in (tmp_path / "other").iterdir()) == sorted(
        first["new_files"] + second["new_files"])
    assert sorted(p.name for p in tmp_path.glob("zz_*")) == []
    assert proj.name == second["after"]["name"]


def test_a_save_in_a_try_without_a_handler_has_run_by_the_time_the_next_one_does(
        td_like, tmp_path):
    """``try`` / ``finally`` without a handler: had the body stopped, the script
    would have ended there."""
    (tmp_path / "sub").mkdir()
    script = ("try:\n    project.save('<dir>/sub/a.1.toe')\nfinally:\n    pass\n"
              "project.save('b.1.toe')\n")
    r, _proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                            prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")


def test_a_try_inside_a_try_hands_its_folders_on(td_like, tmp_path):
    """The inner body's save may not have run, and neither may the outer body as a
    whole: after both, the first folder and ``sub`` are possible."""
    (tmp_path / "sub").mkdir()
    script = ("try:\n    try:\n        op('/nothing')\n        project.save('<dir>/sub/a.1.toe')\n"
              "    except KeyError:\n        pass\nexcept Exception:\n    pass\n"
              "project.save('b.1.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                           prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    (tmp_path / "b.1.toe").unlink()
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []


# Found by running the review's 99,220 script cases again on the first form of the
# fix: 16 of them, all a ``finally`` after a body that may have stopped short.

_FINALLY = ("try:\n    op('/nothing')\n    project.save('<dir>/sub/a.1.toe')\n"
            "finally:\n    project.save('b.1.toe')\n")


@pytest.mark.parametrize("script", [
    _FINALLY,
    "try:\n" + "".join("    " + line + "\n" for line in _FINALLY.splitlines())
    + "except Exception:\n    pass\n",
])
@pytest.mark.parametrize("where", ["", "sub"])
def test_a_finally_runs_after_however_much_of_the_body_ran(td_like, tmp_path, script, where):
    """Without a handler the body has run to its end by the time the statement AFTER
    the ``try`` does, but not by the time its ``finally`` does: there the project can
    be where it was, or where the body's save put it."""
    (tmp_path / "sub").mkdir()
    (tmp_path / where / "b.1.toe").write_bytes(b"the user's b.1")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False, "a finally was read as if its body had run to the end"
    assert proj.calls == []
    assert os.path.join(str(tmp_path), where, "b.1.toe") in r["error"]


def test_after_a_finally_that_saves_nothing_the_body_has_run(td_like, tmp_path):
    (tmp_path / "sub").mkdir()
    script = ("try:\n    project.save('<dir>/sub/a.1.toe')\nfinally:\n    op('/nothing')\n"
              "project.save('b.1.toe')\n")
    r, _proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                            prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")


# ---- ticket 184: the inside of a branch, a loop or a function is read in order --------
#
# Code review of 2026-12-23, range 13. Finding 65: a ``with`` body counted as run to its
# end, also under ``contextlib.suppress``, which swallows the error that stopped it.
# Finding 66: inside a function, a branch or a loop the deeper saves were judged last, so
# a relative save after a nested one was not read where that one would have put the
# project; and the ``else`` arm of an ``if`` was read as if the other arm had run.

_OWN_LEVEL = "    if len('a') == 2:\n        project.save('<dir>/sub/a.1.toe')\n    project.save('b.1.toe')\n"
_NESTED = ["def snap():\n" + _OWN_LEVEL, "if len('a') == 1:\n" + _OWN_LEVEL,
           "for _ in ():\n" + _OWN_LEVEL, "while len('a') == 2:\n" + _OWN_LEVEL,
           "class Snap:\n" + _OWN_LEVEL]


@pytest.mark.parametrize("script", _NESTED)
@pytest.mark.parametrize("where", ["", "sub"])
def test_a_relative_save_after_a_deeper_one_is_read_in_both_folders(
        td_like, tmp_path, script, where):
    (tmp_path / "sub").mkdir()
    (tmp_path / where / "b.1.toe").write_bytes(b"the user's b.1")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False, "a deeper save was judged after the one that follows it"
    assert proj.calls == []
    assert os.path.join(str(tmp_path), where, "b.1.toe") in r["error"]


@pytest.mark.parametrize("script", [
    "if len('a') == 2:\n    project.save('<dir>/sub/a.1.toe')\nelse:\n    project.save('b.1.toe')\n",
    "if len('a') == 2:\n    project.save('<dir>/sub/a.1.toe')\nelif len('a') == 1:\n"
    "    project.save('b.1.toe')\n",
    "project.save('<dir>/sub/a.1.toe') if len('a') == 2 else project.save('b.1.toe')\n",
    "try:\n    op('/nothing').name\nexcept KeyError:\n    project.save('<dir>/sub/a.1.toe')\n"
    "except Exception:\n    project.save('b.1.toe')\n",
])
def test_each_arm_starts_in_the_folder_the_project_was_in(td_like, tmp_path, script):
    """Only one arm runs: ``b.1.toe`` lands beside the open file, and the one in ``sub``
    is not in the way."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")
    assert proj.calls == [("b.1.toe",)]


def test_the_arms_of_a_match_start_in_the_same_folder(td_like, tmp_path):
    (tmp_path / "sub").mkdir()
    script = ("match len('a'):\n    case 2:\n        project.save('<dir>/sub/a.1.toe')\n"
              "    case _:\n        project.save('b.1.toe')\n")
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")
    r, _ = _script_save(td_like, tmp_path, script + "project.save('b.1.toe')\n", {},
                        prefs=_Prefs(value=0))
    assert r["success"] is False, "after the match the project can be in either folder"


@pytest.mark.parametrize("block", ["if len('a') == 1:\n", "for _ in (1,):\n", "def snap():\n"])
def test_the_same_file_twice_inside_one_block_is_refused(td_like, tmp_path, block):
    """One after the other, not two arms: the second lands on what the first wrote."""
    script = block + 2 * "    project.save('<dir>/snap.1.toe')\n"
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "snap.1.toe, which an earlier project.save in this script writes" in r["error"]


@pytest.mark.parametrize("script", [
    "def snap():\n    project.save('b.1.toe')\nproject.save('<dir>/sub/a.1.toe')\nsnap()\n",
    "snap = lambda: project.save('b.1.toe')\nproject.save('<dir>/sub/a.1.toe')\nsnap()\n",
    "def snap():\n    project.save('b.1.toe')\nproject.save('sub/a.1.toe')\nsnap()\n",
])
def test_a_function_s_save_is_read_in_every_folder_the_script_moves_to(td_like, tmp_path, script):
    """A function runs when it is called, not where it is written down."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert "b.1.toe" in r["error"] and "already exists" in r["error"]


def test_a_preference_switched_off_under_a_manager_that_swallows_errors_is_not_known(
        td_like, tmp_path):
    script = ("import contextlib\nwith contextlib.suppress(Exception):\n    op('/nothing')\n"
              "    ui.preferences['general.inc'] = 0\nproject.save('<dir>/show.3.toe')\n")
    r, proj = _script_save(td_like, tmp_path, script, {"show.4.toe": b"the user's show.4"},
                           prefs=_Prefs(value=2))
    assert r["success"] is False and proj.calls == []
    assert "in a way this check cannot follow" in r["error"]


_INTO_SUB = ":\n    project.save('<dir>/sub/a.1.toe')\nproject.save('b.1.toe')\n"


@pytest.mark.parametrize("script", [
    "with open('<dir>/log.txt', 'w') as log" + _INTO_SUB,
    "import threading\nlock = threading.Lock()\nwith lock" + _INTO_SUB,
    "from threading import RLock as L\nwith L()" + _INTO_SUB,
    "import tempfile, contextlib\nwith contextlib.nullcontext(), tempfile.TemporaryDirectory() as d"
    + _INTO_SUB,
])
def test_a_body_under_a_manager_that_lets_errors_through_has_run(td_like, tmp_path, script):
    """Had the body stopped, the script would have ended there: the project is in ``sub``,
    and ``b.1.toe`` in the folder it left is not in the way."""
    (tmp_path / "sub").mkdir()
    r, _proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                            prefs=_Prefs(value=0))
    assert r["success"] is True, r.get("error")


@pytest.mark.parametrize("script", [
    "with lock" + _INTO_SUB,                                       # made outside the script
    "import threading\nlock = threading.Lock()\nlock = op('/x')\nwith lock" + _INTO_SUB,
    "def open(path):\n    return op(path)\nwith open('/x')" + _INTO_SUB,
    "import contextlib\nwith contextlib.suppress(Exception), contextlib.nullcontext()" + _INTO_SUB,
])
def test_a_manager_the_script_does_not_show_may_swallow_errors(td_like, tmp_path, script):
    (tmp_path / "sub").mkdir()
    r, proj = _script_save(td_like, tmp_path, script, {"b.1.toe": b"the user's b.1"},
                           prefs=_Prefs(value=0))
    assert r["success"] is False and proj.calls == []
    assert os.path.join(str(tmp_path), "b.1.toe") in r["error"]


def test_a_long_expression_does_not_stop_the_guard(td_like, tmp_path):
    """The guard walks into what holds a save, not through every sum of a script."""
    script = "x = " + " + ".join(["1"] * 900) + "\nproject.save('<dir>/a.1.toe')\n"
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(1000)  # Python's own compiler stops at about this depth
    try:
        r, _proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
    finally:
        sys.setrecursionlimit(limit)
    assert r["success"] is True, r.get("error")


def test_what_an_arm_inside_a_body_may_have_written_is_kept(td_like, tmp_path):
    """Found by the random cases: the walk lost the files of a branch inside a body that
    may have stopped early."""
    for body in ("import contextlib\nwith contextlib.suppress(Exception):\n{}",
                 "try:\n{}except Exception:\n    pass\n"):
        script = (body.format("    if len('a') == 2:\n        project.save('<dir>/snap.1.toe')\n")
                  + "project.save('<dir>/snap.1.toe')\n")
        r, proj = _script_save(td_like, tmp_path, script, {}, prefs=_Prefs(value=0))
        assert r["success"] is False and proj.calls == [], script
        assert "may write" in r["error"]


_NOT_SEEN = {
    "a save in a loop that runs twice":
        "for _ in (1, 2):\n    project.save('<dir>/a.1.toe')\n",
    "a function that is called again":
        "def snap():\n    project.save('<dir>/a.1.toe')\nsnap()\nsnap()\n",
    "a function called after a save that stands below it: the project's folder":
        "def snap():\n    project.save('<dir>/sub/a.1.toe')\nproject.save('<dir>/x.1.toe')\n"
        "snap()\nproject.save('b.1.toe')\n",
    "a function called after a save that stands below it: the rewritten <base>.toe":
        "def snap():\n    project.save('<dir>/a.toe')\nproject.save('<dir>/a.3.toe')\nsnap()\n",
    "a path that is computed":
        "project.save('<dir>/sub/' + 'b.1.toe')\n",
    "a save called through another name":
        "p = project\np.save('<dir>/sub/b.1.toe')\n",
}


@pytest.mark.parametrize("what", _NOT_SEEN)
def test_the_readme_s_list_of_what_is_not_seen_matches_the_guard(td_like, tmp_path, what):
    """Each of these can land on a file that is there, and the guard lets it through. A
    form that is seen one day leaves this list and the README's together. Only the guard
    is asked: nothing is run."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.1.toe").write_bytes(b"the user's b.1")
    svc, _proj = td_like(name="other.toe", files={"other.toe": b"open"}, prefs=_Prefs(value=0))
    script = _NOT_SEEN[what].replace("<dir>", str(tmp_path).replace("\\", "/"))
    assert svc._script_save_refusal(ast.parse(script)) is None, what
    with open(os.path.join(_REPO_ROOT, "MCP", "td-webserver", "README.md"), encoding="utf-8") as f:
        text = " ".join(f.read().split())
    listed = text[text.index("Still not seen:"):][:420]
    for words in ("in a loop that runs twice", "a function that is called again",
                  "after a save that stands below it", "project's folder", "`<base>.toe`",
                  "a path that is computed", "a save called through another name"):
        assert words in listed, words


# ---- ticket 221: the guard does not hold TouchDesigner up -----------------------------
#
# It runs on TouchDesigner's main thread, before every script. Each save that may not have
# run can double the folders a relative path is read in, and each reading asks the disk:
# twelve such saves asked it 4,095 times (twice that with the preference on), twenty would
# have asked it a million times. The tests count, they take no times.

def _asked_of_the_guard(td_like, tmp_path, monkeypatch, script, pref=0):
    """``(refusal, disk checks, paths worked out, walks over the script)``."""
    svc, _proj = td_like(name="other.toe", files={"other.toe": b"open"}, prefs=_Prefs(value=pref))
    tree = ast.parse(script.replace("<dir>", str(tmp_path).replace("\\", "/")))
    counts = {"exists": 0, "abspath": 0, "walk": 0}

    def counted(holder, name):
        real = getattr(holder, name)

        def call(*args):
            counts[name] += 1
            return real(*args)
        monkeypatch.setattr(holder, name, call)

    counted(os.path, "exists")
    counted(os.path, "abspath")
    counted(ast, "walk")
    try:
        refusal = svc._script_save_refusal(tree)
    finally:
        monkeypatch.undo()
    return refusal, counts["exists"], counts["abspath"], counts["walk"]


_MAY_NOT_RUN_INTO_ITS_OWN_FOLDER = {
    "if": "if k:\n    project.save('r{i}/b.7.toe')\n",
    "try": "try:\n    project.save('r{i}/b.7.toe')\nexcept Exception:\n    pass\n",
    "suppress": "with contextlib.suppress(Exception):\n    project.save('r{i}/b.7.toe')\n",
    "loop": "for _ in k:\n    project.save('r{i}/b.7.toe')\n",
}


@pytest.mark.parametrize("pref", [0, 2])
@pytest.mark.parametrize("form", _MAY_NOT_RUN_INTO_ITS_OWN_FOLDER)
def test_folders_that_double_are_refused_after_a_few_checks(
        td_like, tmp_path, monkeypatch, form, pref):
    script = "".join(_MAY_NOT_RUN_INTO_ITS_OWN_FOLDER[form].format(i=i) for i in range(10))
    refusal, exists, _, _ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script, pref)
    assert exists <= 2 * 63, f"asked the disk {exists} times"  # 1 + 2 + 4 + ... + 32 folders
    assert refusal and "Give the full path" in refusal and "32 folders" in refusal


def test_functions_are_not_read_in_more_folders_than_that(td_like, tmp_path, monkeypatch):
    """1.21.0 reads a function's relative path in every folder the script moves to."""
    script = "".join(f"def f{i}():\n    project.save('r{i}/b.7.toe')\n"
                     f"project.save('<dir>/d{i}/a.7.toe')\n" for i in range(15))
    refusal, exists, _, _ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    assert exists <= 2 * 32, f"asked the disk {exists} times"
    assert refusal and "Give the full path" in refusal


@pytest.mark.parametrize("moves,goes_through", [(31, True), (32, False)])
def test_a_relative_path_is_read_in_32_folders_and_not_in_33(
        td_like, tmp_path, monkeypatch, moves, goes_through):
    """With the folder the project was in before, ``moves`` saves that may have run make
    ``moves + 1`` folders."""
    script = ("".join(f"if k:\n    project.save('<dir>/d{i}/a.1.toe')\n" for i in range(moves))
              + "project.save('b.1.toe')\n")
    refusal, exists, _, _ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    assert (refusal is None) is goes_through, refusal
    assert exists == moves + (moves + 1 if goes_through else 0)


def test_a_file_in_the_last_of_32_folders_still_refuses_the_save(td_like, tmp_path, monkeypatch):
    (tmp_path / "d30").mkdir()
    (tmp_path / "d30" / "b.1.toe").write_bytes(b"the user's b.1")
    script = ("".join(f"if k:\n    project.save('<dir>/d{i}/a.1.toe')\n" for i in range(31))
              + "project.save('b.1.toe')\n")
    refusal, *_ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    assert refusal and os.path.join("d30", "b.1.toe") in refusal and "already exists" in refusal


def test_full_paths_go_through_however_many_there_are(td_like, tmp_path, monkeypatch):
    """What the refusal asks for. Afterwards one save that surely runs settles the folder,
    and a relative path is read in that one again."""
    script = ("".join(f"if k:\n    project.save('<dir>/r{i}/b.7.toe')\n" for i in range(60))
              + "project.save('<dir>/end/c.1.toe')\nproject.save('d.1.toe')\n")
    refusal, exists, abspath, _ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    assert refusal is None
    assert exists == 62
    assert abspath < 62 * 150, f"{abspath} paths worked out"  # not 60 folders again for each save
    (tmp_path / "end").mkdir()
    (tmp_path / "end" / "d.1.toe").write_bytes(b"the user's d.1")
    refusal, *_ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    assert refusal and "d.1.toe" in refusal


def test_the_folders_for_functions_are_worked_out_once(td_like, tmp_path, monkeypatch):
    def paths_for(functions):
        script = "".join(f"def f{i}():\n    project.save('<dir>/d{i}/a.7.toe')\n"
                         for i in range(functions))
        refusal, exists, abspath, _ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
        assert refusal is None and exists == functions
        return abspath
    few, many = paths_for(40), paths_for(80)
    assert many < 2.5 * few, f"40 functions: {few} paths worked out, 80: {many}"


def test_a_script_without_a_save_is_walked_once(td_like, tmp_path, monkeypatch):
    """Most scripts hold none, and every script passes the guard."""
    script = "x = 1\n" + "for i in (1, 2):\n    x += i\n" * 100
    refusal, exists, _, walks = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    assert refusal is None and exists == 0
    assert walks == 1, f"{walks} walks over a script that saves nothing"


def test_the_preference_is_not_looked_for_again_in_a_script_that_leaves_it_alone(
        td_like, tmp_path, monkeypatch):
    lines = "try:\n    x = 1\nexcept Exception:\n    x = 2\nx += 1\n"
    few = _asked_of_the_guard(td_like, tmp_path, monkeypatch,
                              lines * 5 + "project.save('<dir>/a.1.toe')\n")
    many = _asked_of_the_guard(td_like, tmp_path, monkeypatch,
                               lines * 100 + "project.save('<dir>/a.1.toe')\n")
    assert few[0] is None and many[0] is None
    assert few[3] == many[3], f"{few[3]} walks for 10 statements, {many[3]} for 200"


@pytest.mark.parametrize("script", [
    "if k == 0:\n    pass\n" + "".join(
        f"elif k == {i}:\n    project.save('<dir>/a{i}.1.toe')\n" for i in range(1, 400)),
    "match k:\n" + "".join(
        f"    case {i}:\n        project.save('<dir>/a{i}.1.toe')\n" for i in range(400)),
], ids=["elif", "match"])
def test_a_script_nested_too_deep_for_the_guard_is_refused_with_a_reason(
        td_like, tmp_path, monkeypatch, script):
    """1.21.0 walks such a chain one inside the other, and Python's recursion limit ended the
    call before the script ran, without a word about saves."""
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(1000)
    try:
        refusal, *_ = _asked_of_the_guard(td_like, tmp_path, monkeypatch, script)
    finally:
        sys.setrecursionlimit(limit)
    assert refusal and "too deeply" in refusal and "Nothing was run" in refusal


# ---- ticket 230: a stored value TouchDesigner cannot save ---------------------------
#
# Storage is saved in the file. A value in it that cannot be saved opens a dialog at the
# save, which stops every later request until someone clicks it. So the save looks first,
# at the moment it runs, names the operator and the key, and does not save.

class _ReadAgain:
    """An instance of a class whose DAT was edited since: the name leads to a new class."""


_old = _ReadAgain()


class _ReadAgain:  # noqa: F811
    pass


class _NeverSaved:
    def __reduce_ex__(self, protocol):
        raise RuntimeError("a word of its own")


_NOT_SAVED = {
    "a lock": threading.Lock,
    "a function made in place": lambda: (lambda: 1),
    "a generator": lambda: (n for n in "ab"),
    "a module": lambda: os,
    "deep inside a good one": lambda: {"rows": [1, 2, {"held": threading.Lock()}]},
    "of a class that was edited since": lambda: _old,
    "an error of its own": _NeverSaved,
}


def _bad(path="/project1/logger", key="held", **others):
    return _Op(path, comp=True, storage={**others, key: threading.Lock()})


@pytest.mark.parametrize("kind", _NOT_SAVED)
def test_a_stored_value_that_cannot_be_saved_refuses_the_save_and_is_named(setup, kind):
    held = _Op("/project1/logger", storage={"level": 3, "held": _NOT_SAVED[kind]()})
    svc, proj = setup(ops=[_Op("/project1/fine", storage={"a": [1, "b"]}), held])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    said = r["error"]
    assert "/project1/logger" in said and "'held'" in said and "dialog" in said
    assert said.startswith("Not saved: ") and ".storage.pop('held')" in said
    assert "/project1/fine" not in said and "'level'" not in said
    assert "\n" not in said


def test_the_refusal_says_what_the_value_is_and_what_python_says(setup):
    svc, _ = setup(ops=[_bad()])
    said = svc.save_project(mode="increment")["error"]
    assert ("/project1/logger, key 'held' (_thread.lock, TypeError: cannot pickle "
            "'_thread.lock' object). Take it out") in said
    assert "storeStartupValue" in said and "ask the user to save" in said


class _Secret:
    def __init__(self, error):
        self.error = error

    def __repr__(self):
        return "<hunter2>"

    def __reduce_ex__(self, protocol):
        raise self.error


@pytest.mark.parametrize("error", [
    ValueError("bad value hunter2"), pickle.PicklingError("Can't pickle <hunter2>: no\nhunter2"),
])
@pytest.mark.parametrize("inside", [lambda v: v, lambda v: {"rows": [v]}], ids=["alone", "in a list"])
def test_no_part_of_the_value_is_in_the_answer(setup, error, inside):
    """An error a class raises itself can hold the value. Its type is named, its words are not."""
    svc, _ = setup(ops=[_Op("/project1/logger", storage={"held": inside(_Secret(error))})])
    said = svc.save_project(mode="increment")["error"]
    assert type(error).__name__ in said and "hunter2" not in said and "\n" not in said


def test_python_s_own_words_are_left_out_when_the_class_says_them(setup):
    """``cannot pickle '...' object`` is let through as pickle's own. A class can put its
    value between the quotes."""
    held = _Secret(TypeError("cannot pickle 'hunter2' object"))
    svc, _ = setup(ops=[_Op("/project1/logger", storage={"held": held}), _bad("/project1/b")])
    said = svc.save_project(mode="increment")["error"]
    assert "_Secret, TypeError)" in said and "hunter2" not in said
    assert "cannot pickle '_thread.lock' object" in said


class _ByName(dict):
    """A common way to write ``settings.speed``. ``copy.deepcopy`` asks it for
    ``__deepcopy__`` and gets a KeyError; pickle does not ask."""

    def __getattr__(self, name):
        return self[name]


class _RaisesForEveryName:
    def __getattr__(self, name):
        raise RuntimeError("hunter2 is not here")


class _Polite(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


@pytest.mark.parametrize("made", [_ByName, _RaisesForEveryName])
@pytest.mark.parametrize("inside", [lambda v: v, lambda v: {"rows": [v]}], ids=["alone", "in a list"])
def test_a_value_that_can_be_pickled_and_not_copied_is_refused(setup, made, inside):
    """TouchDesigner copies the storage before it saves it (its dialog names ``deepcopy``)."""
    pickle.dumps(made())
    with pytest.raises((KeyError, RuntimeError)):
        copy.deepcopy(made())
    svc, proj = setup(ops=[_Op("/project1/logger", storage={"held": inside(made())})])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    assert "key 'held'" in r["error"] and "hunter2" not in r["error"]


def test_a_class_that_answers_politely_and_the_usual_values_are_saved(setup):
    held = {"a": _Polite(speed=1), "b": [1, 2.0, "x", None, True, (b"y", {3})], "c": _ReadAgain,
            "d": len}
    svc, proj = setup(ops=[_Op("/project1/logger", storage=held)])
    assert svc.save_project(mode="increment")["success"] is True and proj.calls


class _Nameless(type):
    @property
    def __module__(cls):
        raise RuntimeError("no name")


def test_a_class_without_a_readable_name_is_refused_and_ends_no_look(setup):
    class Odd(metaclass=_Nameless):
        def __reduce_ex__(self, protocol):
            raise RuntimeError("no")
    held = {"held": Odd(), "after": threading.Lock()}
    svc, proj = setup(ops=[_Op("/project1/logger", storage=held)])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    said = r["error"]
    assert said.startswith("Not saved: 2 stored values")
    assert "key 'held' (an object whose class has no readable name, RuntimeError)" in said
    assert "key 'after' (_thread.lock" in said


@pytest.mark.parametrize("error", [SystemExit(1), KeyboardInterrupt(), GeneratorExit()],
                         ids=lambda e: type(e).__name__)
def test_a_value_that_ends_the_program_when_it_is_saved_is_refused(setup, error):
    svc, proj = setup(ops=[_Op("/project1/logger", storage={"held": _Secret(error)})])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    assert "key 'held'" in r["error"] and type(error).__name__ in r["error"]


@pytest.mark.parametrize("key, value", [
    ("k" * 100_000, threading.Lock()),
    ("held", type("Long" * 5000, (_NeverSaved,), {})()),
], ids=["key", "name of the class"])
def test_what_is_long_is_cut(setup, key, value):
    svc, _ = setup(ops=[_Op("/project1/logger", storage={key: value})])
    said = svc.save_project(mode="increment")["error"]
    assert "/project1/logger" in said and "..." in said and len(said) < 1500


def test_many_are_counted_and_the_first_five_named(setup):
    svc, _ = setup(ops=[_bad(f"/project1/c{i}") for i in range(8)])
    said = svc.save_project(mode="increment")["error"]
    assert "8 stored values" in said and "and 3 more" in said
    assert "/project1/c4" in said and "/project1/c5" not in said


def test_the_storage_of_the_root_counts_too(setup, monkeypatch):
    svc, proj = setup()
    root = _Root(())
    root.path, root.storage = "/", {"held": threading.Lock()}
    monkeypatch.setattr(api.td, "op", lambda p: root if p == "/" else None)
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    assert "op('/').storage.pop('held')" in r["error"]


def test_a_save_refused_for_a_stored_value_leaves_the_viewers_alone(setup, monkeypatch):
    gone = []
    monkeypatch.setattr(api.temp_viewers, "remove_all", lambda: gone.append(1))
    svc, _ = setup(ops=[_bad()])
    assert svc.save_project(mode="increment")["success"] is False
    assert gone == []


def test_the_look_keeps_to_the_time_limit(setup, monkeypatch):
    """Past the limit nothing more is read: the save goes ahead and says that it did."""
    monkeypatch.setattr(api, "_SAVE_CHECK_SECONDS", 0.0)
    svc, proj = setup(ops=[_bad()])
    r = svc.save_project(mode="increment")
    assert r["success"] is True and proj.calls
    assert any("stopped" in w and "stored values" in w for w in r["data"]["warnings"])


def _run(td_like, monkeypatch, tmp_path, script, ops):
    svc, proj = td_like(name="other.toe", files={"other.toe": b"open"})
    root = _Root(ops)
    by_path = {"/": root, **{o.path: o for o in ops}}
    monkeypatch.setattr(api.td, "op", by_path.get)
    return svc.exec_python_script(script.replace("<dir>", str(tmp_path).replace("\\", "/"))), proj


@pytest.mark.parametrize("script", [
    "before = 1\nproject.save('<dir>/new.1.toe')",
    "before = 1\ntd.project.save(path='<dir>/new.1.toe')",
    "before = 1\ndone = project.save('new.1.toe')\nresult = done",
    "def keep():\n    project.save('<dir>/new.1.toe')\nkeep()",
    "p = '<dir>/new' + '.1.toe'\nproject.save(p)",
])
def test_a_save_by_script_is_stopped_by_such_a_value(td_like, monkeypatch, tmp_path, script):
    r, proj = _run(td_like, monkeypatch, tmp_path, script, [_bad()])
    assert r["success"] is False and proj.calls == []
    said = r["error"]
    assert "/project1/logger" in said and "'held'" in said and "dialog" in said
    assert "line 2" in said and "project.save" in said


def test_a_script_that_takes_the_value_out_first_may_save(td_like, monkeypatch, tmp_path):
    script = "op('/project1/logger').storage.pop('held')\nproject.save('<dir>/new.1.toe')"
    r, proj = _run(td_like, monkeypatch, tmp_path, script, [_bad(level=3)])
    assert r["success"] is True, r.get("error")
    assert len(proj.calls) == 1


def test_a_script_that_stores_such_a_value_and_saves_is_stopped(td_like, monkeypatch, tmp_path):
    script = ("import threading\nop('/project1/a').storage['held'] = threading.Lock()\n"
              "project.save('<dir>/new.1.toe')")
    r, proj = _run(td_like, monkeypatch, tmp_path, script, [_Op("/project1/a", storage={"n": 1})])
    assert r["success"] is False and proj.calls == [] and "line 3" in r["error"]


def test_of_two_saves_in_a_script_the_second_alone_is_stopped(td_like, monkeypatch, tmp_path):
    script = ("import threading\nproject.save('<dir>/new.1.toe')\n"
              "op('/project1/a').storage['held'] = threading.Lock()\n"
              "project.save('<dir>/later.1.toe')")
    r, proj = _run(td_like, monkeypatch, tmp_path, script, [_Op("/project1/a", storage={"n": 1})])
    assert r["success"] is False and len(proj.calls) == 1
    assert "line 4" in r["error"] and "Nothing was saved" not in r["error"]


def test_a_script_that_catches_the_refusal_still_did_not_save(td_like, monkeypatch, tmp_path):
    script = "try:\n    project.save('<dir>/new.1.toe')\nexcept Exception as e:\n    result = str(e)"
    r, proj = _run(td_like, monkeypatch, tmp_path, script, [_bad()])
    assert r["success"] is True and proj.calls == [] and "/project1/logger" in r["data"]["result"]


def test_the_answer_of_a_save_by_script_is_the_one_touchdesigner_gives(td_like, monkeypatch, tmp_path):
    r, proj = _run(td_like, monkeypatch, tmp_path, "project.save('<dir>/new.1.toe')", [])
    assert r["success"] is True and r["data"]["result"] is True and len(proj.calls) == 1


def test_a_script_without_a_save_looks_at_no_storage(td_like, monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_look_before_save", lambda seconds: pytest.fail("looked"))
    r, _ = _run(td_like, monkeypatch, tmp_path, "result = 1 + 1", [_bad()])
    assert r["success"] is True and r["data"]["result"] == 2


class _NoWord:
    """A key whose text cannot be made."""

    def __repr__(self):
        raise RuntimeError("no word")


@pytest.mark.parametrize("key", [
    "held", "cache*", "cache?", "cache[a]", "it's", ("a", 1), 7, "k" * 500, _NoWord(),
], ids=lambda k: type(k).__name__ if not isinstance(k, str) else k[:9])
def test_the_advice_takes_out_that_entry_and_no_other(setup, key):
    """Ran as it stands. ``unstore`` takes a pattern by TouchDesigner's help, so for the key
    ``cache*`` it would take ``cache_a`` along."""
    held = _Op("/project1/logger", storage={"cache_a": 1, key: threading.Lock(), "cachea": 2})
    svc, proj = setup(ops=[held])
    said = svc.save_project(mode="increment")["error"]
    advice = re.search(r"for example (op\(.*\)), then save again", said).group(1)
    exec(advice, {"op": {"/project1/logger": held}.get})  # noqa: S102 - the point of the test
    assert held.storage == {"cache_a": 1, "cachea": 2}
    assert svc.save_project(mode="increment")["success"] is True and proj.calls


def test_a_key_that_cannot_be_saved_is_refused_too(setup):
    svc, proj = setup(ops=[_Op("/project1/logger", storage={"a": 1, threading.Lock(): 2})])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    assert "/project1/logger" in r["error"] and "the key itself" in r["error"]


class _Unread(_Op):
    """An operator that raises when its storage is read."""

    @property
    def storage(self):
        raise RuntimeError("not now")

    @storage.setter
    def storage(self, value):
        pass


def test_an_error_without_words_is_refused_too(setup):
    svc, proj = setup(ops=[_Op("/project1/logger", storage={"held": _Secret(ValueError(_NoWord()))})])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == []
    assert "/project1/logger" in r["error"] and "ValueError" in r["error"]


def test_an_operator_that_cannot_be_read_is_named_and_the_checks_are_not_complete(setup):
    svc, proj = setup(ops=[_Unread("/project1/odd"), _Op("/project1/fine", storage={"a": 1})])
    r = svc.save_project(mode="increment")
    assert r["success"] is True and proj.calls
    assert r["data"]["checks_complete"] is False
    said = [w for w in r["data"]["warnings"] if "could not be read" in w]
    assert len(said) == 1 and "/project1/odd (RuntimeError)" in said[0]
    assert "/project1/fine" not in said[0]


def test_one_that_cannot_be_read_does_not_hide_a_bad_one(setup):
    svc, proj = setup(ops=[_Unread("/project1/odd"), _bad()])
    r = svc.save_project(mode="increment")
    assert r["success"] is False and proj.calls == [] and "/project1/logger" in r["error"]


def test_a_save_by_script_says_that_the_checks_stopped(td_like, monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_SAVE_CHECK_SECONDS", 0.0)
    r, proj = _run(td_like, monkeypatch, tmp_path, "project.save('<dir>/new.1.toe')", [_bad()])
    assert r["success"] is True and len(proj.calls) == 1
    assert "stopped" in r["data"]["stderr"] and "stored values" in r["data"]["stderr"]
    assert r["data"]["result"] is True and r["data"]["stdout"] == ""


def test_a_save_by_script_names_the_operators_that_could_not_be_read(td_like, monkeypatch, tmp_path):
    r, proj = _run(td_like, monkeypatch, tmp_path, "project.save('<dir>/new.1.toe')",
                   [_Unread("/project1/odd")])
    assert r["success"] is True and len(proj.calls) == 1
    assert "/project1/odd (RuntimeError)" in r["data"]["stderr"]


def test_a_save_by_script_with_nothing_to_say_says_nothing(td_like, monkeypatch, tmp_path):
    """The other warnings are the save tool's; a script that saves often would repeat them."""
    ops = [_Op("/project1/off", comp=True, cooking=False), _Op("/project1/fine", storage={"a": 1})]
    r, _ = _run(td_like, monkeypatch, tmp_path, "project.save('<dir>/new.1.toe')", ops)
    assert r["success"] is True and r["data"]["stderr"] == ""


class _Slow:
    def __init__(self, seconds=0.0):
        self.seconds, self.read = seconds, 0

    def __reduce_ex__(self, protocol):
        self.read += 1
        time.sleep(self.seconds)
        return (list, ())


def test_the_time_limit_holds_between_the_values_of_one_operator(setup, monkeypatch):
    monkeypatch.setattr(api, "_SAVE_CHECK_SECONDS", 0.2)
    first, second = _Slow(0.4), _Slow(0.4)
    svc, _ = setup(ops=[_Op("/project1/a", storage={"1": first, "2": second, "3": threading.Lock()})])
    r = svc.save_project(mode="increment")
    assert (first.read, second.read) == (1, 0)
    assert r["success"] is True and r["data"]["checks_complete"] is False


def test_what_was_found_before_the_limit_still_refuses(setup, monkeypatch):
    monkeypatch.setattr(api, "_SAVE_CHECK_SECONDS", 0.2)
    svc, proj = setup(ops=[_Op("/project1/a", storage={"held": threading.Lock(), "slow": _Slow(0.4)})])
    assert svc.save_project(mode="increment")["success"] is False and proj.calls == []


def test_no_value_is_pickled_twice(setup):
    good = [_Slow(), _Slow()]
    svc, _ = setup(ops=[_Op("/project1/a", storage={"1": good[0], "held": threading.Lock(), "2": good[1]})])
    svc.save_project(mode="increment")
    assert [g.read for g in good] == [1, 1]


def test_a_large_value_is_left_in_the_middle_when_the_time_is_up(setup, monkeypatch):
    clock = iter(range(10_000))
    monkeypatch.setattr(api.time, "monotonic", lambda: next(clock) * 0.1)
    parts = [_Slow() for _ in range(2)]
    large = [parts[0], [f"{n:0200d}" for n in range(100_000)], parts[1]]     # 20 MB
    svc, _ = setup(ops=[_Op("/project1/a", storage={"large": large})])
    r = svc.save_project(mode="increment")
    assert r["success"] is True and r["data"]["checks_complete"] is False
    assert (parts[0].read, parts[1].read) == (1, 0)


def test_the_bytes_of_an_array_are_counted(setup):
    """pickle hands a large buffer over as it is, and that has no ``len()``."""
    class Array:
        def __reduce_ex__(self, protocol):
            return bytearray, (pickle.PickleBuffer(bytearray(3 * 1024 * 1024)),)
    svc, _ = setup(ops=[_Op("/project1/a", storage={"pixels": Array()})])
    r = svc.save_project(mode="increment")
    assert r["success"] is True
    assert any("/project1/a (3072 KB)" in w for w in r["data"]["warnings"]), r["data"]["warnings"]
