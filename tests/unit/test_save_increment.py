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
# preference. The save now switches the preference off for the call and puts it back
# (also when the save fails), and puts ``<base>.toe`` back as it was (owner-side
# decision: the user's own file is not overwritten behind their back).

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
        self.calls.append(args)
        self.pref_during_save.append(dict.get(self.prefs, "general.inc"))
        path = args[0]
        head, n, ext = path.rsplit(".", 2)
        with open(head + ".toe", "wb") as f:
            f.write(b"rewritten by TouchDesigner")
        if self.raises:
            raise RuntimeError("disk full")
        if dict.get(self.prefs, "general.inc") not in (0, None):
            path = f"{head}.{int(n) + 1}.{ext}"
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


def test_unnumbered_file_is_put_back_byte_for_byte(td_like, tmp_path):
    svc, _ = td_like()
    before = (tmp_path / "x.toe").stat().st_mtime_ns
    d = svc.save_project(mode="increment")["data"]
    assert (tmp_path / "x.toe").read_bytes() == b"the user's own x.toe"
    assert (tmp_path / "x.toe").stat().st_mtime_ns == before
    assert d["unnumbered_rewritten"] is True
    assert d["unnumbered_restored"] is True
    assert d["unnumbered_existed"] is True
    assert "put back" in d["message"]
    # Nothing left over beside the project.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["x.3.toe", "x.4.toe", "x.toe"]


def test_unnumbered_file_made_by_the_save_is_removed(td_like, tmp_path):
    svc, _ = td_like(files={"x.3.toe": b"three"})
    d = svc.save_project(mode="increment")["data"]
    assert not (tmp_path / "x.toe").exists()
    assert d["unnumbered_existed"] is False and d["unnumbered_restored"] is True
    assert sorted(p.name for p in tmp_path.iterdir()) == ["x.3.toe", "x.4.toe"]


def test_open_unnumbered_project_keeps_its_own_file(td_like, tmp_path):
    svc, _ = td_like(name="x.toe", files={"x.toe": b"the user's own x.toe"})
    d = svc.save_project(mode="increment")["data"]
    assert d["path"] == str(tmp_path / "x.1.toe")
    assert (tmp_path / "x.toe").read_bytes() == b"the user's own x.toe"


def test_unnumbered_file_is_put_back_after_a_failed_save_too(td_like, tmp_path):
    svc, proj = td_like(raises=True)
    r = svc.save_project(mode="increment")
    assert r["success"] is False
    assert (tmp_path / "x.toe").read_bytes() == b"the user's own x.toe"
    assert proj.prefs["general.inc"] == 2


def test_a_failed_restore_is_said_and_the_original_kept(td_like, tmp_path, monkeypatch):
    svc, _ = td_like()

    def refuse(*a, **k):
        raise PermissionError("locked")

    monkeypatch.setattr(api, "_put_back", refuse)
    r = svc.save_project(mode="increment")
    assert r["success"] is True  # the save itself worked
    d = r["data"]
    assert d["unnumbered_restored"] is False
    kept = d["unnumbered_kept_at"]
    assert os.path.isfile(kept) and open(kept, "rb").read() == b"the user's own x.toe"
    assert "NOT put back" in d["message"] and kept in d["message"]


def test_no_copy_aside_means_no_save(td_like, tmp_path, monkeypatch):
    svc, proj = td_like()

    def refuse(*a, **k):
        raise PermissionError("no room")

    monkeypatch.setattr(api.shutil, "copy2", refuse)
    r = svc.save_project(mode="increment")
    assert r["success"] is False
    assert "Nothing was saved" in r["error"] and "x.toe" in r["error"]
    assert proj.calls == []
    assert proj.prefs["general.inc"] == 2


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
                unnumbered_existed=True, unnumbered_rewritten=True, unnumbered_restored=True,
                increment_preference={"before": 2, "switched_off": True, "restored": True})


def test_client_says_the_unnumbered_file_was_put_back(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"}, _INC_NEW)
    assert "show.toe" in text and "put back" in text
    assert "older" not in text.lower()


def test_client_says_a_made_unnumbered_file_was_removed(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"},
                    dict(_INC_NEW, unnumbered_existed=False))
    assert "show.toe" in text and "removed" in text


def test_client_is_loud_when_the_restore_failed(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"},
                    dict(_INC_NEW, unnumbered_restored=False, unnumbered_kept_at="C:/p/keep.toe",
                         unnumbered_error="locked"))
    assert "NOT put back" in text and "C:/p/keep.toe" in text and "locked" in text


def test_client_is_loud_when_the_preference_was_not_put_back(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"},
                    dict(_INC_NEW, increment_preference={"before": 2, "switched_off": True,
                                                         "restored": False, "restore_error": "x"}))
    assert "Increment Filename" in text and "2" in text


def test_client_says_an_older_component_overwrites_the_unnumbered_file(monkeypatch):
    text, _ = _save(monkeypatch, {"mode": "increment"}, dict(_INC, unnumbered_path="C:/p/show.toe"))
    assert "older" in text.lower() and "1.10.0" in text
    assert "show.toe" in text and "overw" in text.lower()
