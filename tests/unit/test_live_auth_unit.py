"""Offline unit tests for the live-server security hardening.

No TouchDesigner required. Covers the pure/isolatable pieces:
  - utils/auth.py: token_matches (constant-time, fail-closed) + token_from_request
  - api_service.exec_python_script: AST rewrite runs the script EXACTLY once
    (the old re-eval() double-executed a side-effectful last line)
  - td_live_client._resolve_token: never raises; returns None on any file error, and
    the answer names the file and what to do
  - the OpenAPI schema file loads with stdlib json (no PyYAML dependency)

The TD-side modules import `td`/`tdu`; we inject MagicMock stubs so they load
without TouchDesigner. Modules are loaded by file path under private names so we
don't collide with the installed `mcp` SDK.
"""
from __future__ import annotations

import ast
import asyncio
import errno
import importlib.util
import json
import os
import sys
import threading
import time
import types
from pathlib import Path
from unittest import mock

import pytest

REPO = Path(__file__).resolve().parents[2]
MODULES = REPO / "MCP" / "td-webserver" / "modules"
LIVE_CLIENT = REPO / "MCP" / "live_client"
SCHEMA = MODULES / "td_server" / "openapi_server" / "openapi" / "openapi.yaml"


def _load_by_path(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# auth.py is stdlib-only → load it directly by file path.
auth = _load_by_path("td_auth_under_test", MODULES / "utils" / "auth.py")


@pytest.fixture(scope="module")
def api_service_mod():
    """Import api_service.py offline with td/tdu stubbed."""
    if str(MODULES) not in sys.path:
        sys.path.append(str(MODULES))  # append: keep the real `mcp` SDK winning
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    return _load_by_path(
        "td_api_service_under_test", MODULES / "mcp" / "services" / "api_service.py"
    )


# --------------------------------------------------------------------------
# auth.token_matches — constant-time, fail-closed
# --------------------------------------------------------------------------

def _set_expected(monkeypatch, value):
    """Force get_expected_token() to a known value without touching $HOME."""
    monkeypatch.setattr(auth, "_resolved", True, raising=False)
    monkeypatch.setattr(auth, "_cached_token", value, raising=False)


def test_token_matches_correct(monkeypatch):
    _set_expected(monkeypatch, "s3cr3t-token")
    assert auth.token_matches("s3cr3t-token") is True


def test_token_matches_wrong(monkeypatch):
    _set_expected(monkeypatch, "s3cr3t-token")
    assert auth.token_matches("s3cr3t-tokeX") is False
    assert auth.token_matches("s3cr3t") is False


def test_token_matches_missing_provided(monkeypatch):
    _set_expected(monkeypatch, "s3cr3t-token")
    assert auth.token_matches(None) is False
    assert auth.token_matches("") is False


def test_token_matches_expected_none_fails_closed(monkeypatch):
    # Token subsystem failed to initialize → deny everything.
    _set_expected(monkeypatch, None)
    assert auth.token_matches("anything") is False
    assert auth.token_matches(None) is False


# --------------------------------------------------------------------------
# auth.token_from_request — Authorization: Bearer extraction
# --------------------------------------------------------------------------

@pytest.mark.parametrize("request_dict,expected", [
    ({"Authorization": "Bearer abc123"}, "abc123"),
    ({"authorization": "bearer abc123"}, "abc123"),          # case-insensitive
    ({"Authorization": "  Bearer   abc123  "}, "abc123"),    # whitespace
    ({"headers": {"Authorization": "Bearer nested"}}, "nested"),
    ({"Authorization": "rawtoken"}, "rawtoken"),             # tolerate no scheme
    ({"method": "GET", "uri": "/api/nodes"}, None),          # no auth header
    ({}, None),
    ("not-a-dict", None),
])
def test_token_from_request(request_dict, expected):
    assert auth.token_from_request(request_dict) == expected


# --------------------------------------------------------------------------
# exec_python_script — runs the script EXACTLY once (no double side effect)
# --------------------------------------------------------------------------

@pytest.fixture
def recorder():
    """A module the exec'd script can import + call; counts invocations."""
    rec = types.ModuleType("_exec_recorder")
    state = {"n": 0}

    def hit():
        state["n"] += 1
        return state["n"]

    rec.hit = hit
    rec.state = state
    sys.modules["_exec_recorder"] = rec
    yield rec
    sys.modules.pop("_exec_recorder", None)


def test_exec_last_expr_runs_once(api_service_mod, recorder):
    svc = api_service_mod.TouchDesignerApiService()
    # Last line is a side-effectful bare expression — must run exactly once.
    res = svc.exec_python_script("import _exec_recorder\n_exec_recorder.hit()")
    assert res["success"] is True
    assert recorder.state["n"] == 1, "side-effectful last line executed more than once"
    assert res["data"]["result"] == 1


def test_exec_explicit_result_respected(api_service_mod, recorder):
    svc = api_service_mod.TouchDesignerApiService()
    # Explicit `result` set; trailing bare expr still runs once but must not
    # overwrite the explicit result.
    res = svc.exec_python_script(
        "import _exec_recorder\nresult = 42\n_exec_recorder.hit()"
    )
    assert res["success"] is True
    assert recorder.state["n"] == 1
    assert res["data"]["result"] == 42


def test_exec_single_expression_returns_value(api_service_mod):
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.exec_python_script("1 + 1")
    assert res["success"] is True
    assert res["data"]["result"] == 2


def test_exec_syntax_error_wrapped(api_service_mod):
    svc = api_service_mod.TouchDesignerApiService()
    # F2: a SyntaxError now RETURNS an error_result (the partial-stdout-safe path,
    # consistent with the runtime-exception branch) instead of raising. The message
    # still carries "Script execution failed".
    res = svc.exec_python_script("def (:")
    assert res["success"] is False
    assert "Script execution failed" in res["error"]


def test_script_assigns_result_detection(api_service_mod):
    svc_cls = api_service_mod.TouchDesignerApiService
    assert svc_cls._script_assigns_result(ast.parse("result = 1"))
    assert svc_cls._script_assigns_result(ast.parse("a, result = 1, 2"))
    assert svc_cls._script_assigns_result(ast.parse("result += 1"))
    assert svc_cls._script_assigns_result(ast.parse("result: int = 1"))
    assert not svc_cls._script_assigns_result(ast.parse("x = 1\nop('a')"))
    assert not svc_cls._script_assigns_result(ast.parse("d['result'] = 1"))


# --------------------------------------------------------------------------
# session restore-point: dialog-proof BY CONSTRUCTION (a pure filesystem copy,
# NEVER project.save()) — see api_service._ensure_session_restore_point.
# Offline these prove "project.save is never called + the copy is performed
# correctly + a copy failure is swallowed and made observable". They CANNOT
# prove dialog-freeness or non-rebind against a MagicMock td — that is GATE-B
# (live HITL against the main-tree install).
# --------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def restore_dir(tmp_path, monkeypatch):
    """Redirect restore-point writes into tmp for EVERY test in this module (never the
    real ~/.td_builder) and reset the shared module-scoped `td` mock's project path to a
    non-existent location. autouse because the exec_* tests also fire the restore point
    (exec_python_script → _ensure_session_restore_point) and the module-scoped `td` mock
    leaks td.project.folder/name across tests — without this, running a saved-project test
    before an exec test (any reordering / node-id selection) would copy into the real
    ~/.td_builder. Tests that need the dir take it by name; others still get isolated."""
    d = tmp_path / "restore_points"
    monkeypatch.setenv("TD_RESTORE_DIR", str(d))
    td = sys.modules.get("td")
    if td is not None:
        td.project.folder = str(tmp_path)
        td.project.name = "_no_such_project_.toe"  # absent → restore point skips by default
    return d


def _saved_project(td, tmp_path, name, content=b"toe-bytes"):
    """Put a real on-disk .toe for `name` and point td.project at it; returns src."""
    f = tmp_path / name
    f.write_bytes(content)
    td.project.folder = str(tmp_path)
    td.project.name = name
    td.project.save.reset_mock()
    return str(f)


def test_restore_point_saved_copies_silently(api_service_mod, tmp_path, restore_dir):
    """Saved project → the last-saved .toe is COPIED to the restore dir; project.save
    is NEVER called (no dialog/increment/rebind reachable)."""
    td = sys.modules["td"]
    src = _saved_project(td, tmp_path, "saved.toe", b"hello-toe")
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_session_restore_point()
    td.project.save.assert_not_called()
    dst = svc._restore_point_path(src)
    assert os.path.exists(dst), "restore copy was not created"
    assert Path(dst).read_bytes() == b"hello-toe", "restore copy content mismatch"
    assert svc._restore_point_status.startswith("ok:")


def test_restore_point_untitled_skips(api_service_mod, tmp_path, restore_dir):
    """Genuinely never-saved (no file on disk) → skip: no copy, no save, no raise."""
    td = sys.modules["td"]
    td.project.folder = str(tmp_path)
    td.project.name = "never_saved.toe"  # does NOT exist on disk
    td.project.save.reset_mock()
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_session_restore_point()  # must not raise
    td.project.save.assert_not_called()
    assert not list(restore_dir.glob("*.toe")), "no restore file for a never-saved project"
    assert svc._restore_point_status.startswith("skipped:")


def test_restore_point_untitled_NAME_but_saved_copies(api_service_mod, tmp_path, restore_dir):
    """OWNER CAVEAT: the skip keys on FILE EXISTENCE, not the name. A SAVED project
    merely named untitled.toe / NewProject.1.toe exists on disk → it COPIES."""
    td = sys.modules["td"]
    for name in ("untitled.toe", "NewProject.1.toe"):
        src = _saved_project(td, tmp_path, name)
        svc = api_service_mod.TouchDesignerApiService()
        svc._ensure_session_restore_point()
        td.project.save.assert_not_called()
        assert os.path.exists(svc._restore_point_path(src)), f"{name} should copy, not skip"
        assert svc._restore_point_status.startswith("ok:")


def test_restore_point_increment_target_exists_no_save(api_service_mod, tmp_path, restore_dir):
    """THE BUG CASE: base .toe AND a pre-existing <name>.2.toe both on disk. The old
    no-arg save incremented into .2.toe → overwrite modal → hang. Now project.save is
    called ZERO times (increment path unreachable), the copy goes to the restore dir,
    and .2.toe is left untouched."""
    td = sys.modules["td"]
    src = _saved_project(td, tmp_path, "proj.toe", b"base")
    collide = tmp_path / "proj.2.toe"
    collide.write_bytes(b"pre-existing-increment")
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_session_restore_point()
    td.project.save.assert_not_called()  # the increment/dialog path is never taken
    assert os.path.exists(svc._restore_point_path(src))
    assert collide.read_bytes() == b"pre-existing-increment", ".2.toe must be untouched"
    assert svc._restore_point_status.startswith("ok:")


def test_restore_point_copy_failure_is_swallowed_and_observable(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    """A copy failure (e.g. a deny-read lock) must NOT raise and must NOT block the
    mutation — it is swallowed, recorded as 'unavailable', and surfaced via status."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "saved.toe")

    def boom(*a, **k):
        raise PermissionError("locked")

    monkeypatch.setattr(api_service_mod.shutil, "copyfile", boom)
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_session_restore_point()  # must not raise
    td.project.save.assert_not_called()
    assert svc._restore_point_status.startswith("unavailable:")


def test_restore_point_only_once(api_service_mod, tmp_path, restore_dir, monkeypatch):
    """The flag makes it a no-op after the first call: the snapshot primitive runs at
    most once per instance."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "saved.toe")
    spy = mock.Mock()
    monkeypatch.setattr(api_service_mod.TouchDesignerApiService, "_snapshot_toe", spy)
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_session_restore_point()
    svc._ensure_session_restore_point()
    assert spy.call_count == 1


def test_a_failed_restore_point_is_tried_once_per_edit(api_service_mod, tmp_path, restore_dir, monkeypatch):
    """A failed copy is tried again at the next edit (ticket 201, F17), once per call; how
    long one that fails slowly waits is in test_project_copies.py."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "saved.toe")
    spy = mock.Mock(side_effect=PermissionError("locked"))
    monkeypatch.setattr(api_service_mod.TouchDesignerApiService, "_snapshot_toe", spy)
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_session_restore_point()  # first: raises internally → swallowed
    assert spy.call_count == 1
    monkeypatch.setattr(svc, "_restore_retry_at", 0.0)
    svc._ensure_session_restore_point()  # the next edit
    assert spy.call_count == 2
    assert svc._restore_point_status.startswith("unavailable:")


def test_restore_point_path_disambiguates_same_basename(api_service_mod, tmp_path, restore_dir):
    """Two projects sharing a basename in different folders get DISTINCT restore files
    in the flat dir (abs-path hash), so they never clobber each other."""
    rp = api_service_mod.TouchDesignerApiService._restore_point_path
    a = rp(str(tmp_path / "projA" / "scene.toe"))
    b = rp(str(tmp_path / "projB" / "scene.toe"))
    assert a != b, "same-basename projects must not collide"
    assert os.path.basename(a).startswith("scene.") and a.endswith(".toe")


def test_restore_point_never_calls_project_save(api_service_mod, tmp_path, restore_dir):
    """Core invariant across states: project.save() is NEVER called."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "s.toe")  # saved
    api_service_mod.TouchDesignerApiService()._ensure_session_restore_point()
    td.project.save.assert_not_called()
    td.project.name = "missing.toe"        # untitled (folder still points at tmp_path)
    td.project.save.reset_mock()
    api_service_mod.TouchDesignerApiService()._ensure_session_restore_point()
    td.project.save.assert_not_called()


# --------------------------------------------------------------------------
# D3 (W6a): explicit save_td_project tool — per-state modal-safety matrix.
# Offline these prove: wraps the shared _snapshot_toe (NOT an inline copyfile, and
# NEVER project.save()); fail-fast JSON on untitled/unwritable/locked; correct
# envelope incl. source_mtime == the src's mtime (never now()); sets _last_snapshot
# atomically with clearing _dirty_since_snapshot; never sets _session_saved. Dialog-
# freeness + non-rebind are GATE-B (live) — a MagicMock td cannot prove those.
# EVERY test asserts td.project.save.assert_not_called().
# --------------------------------------------------------------------------

def test_save_project_wraps_snapshot_toe_not_inline_copy(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    td = sys.modules["td"]
    src = _saved_project(td, tmp_path, "proj.toe", b"bytes")
    spy = mock.Mock()
    monkeypatch.setattr(api_service_mod.TouchDesignerApiService, "_snapshot_toe", spy)
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.save_project()
    assert res["success"] is True
    d = res["data"]
    assert d["saved"] is True and d["captured"] == "last_saved" and d["rebound"] is False
    assert "mutation_seq" in d
    # wraps the shared primitive with (src, dst) — proves it is NOT an inline copyfile
    assert spy.call_count == 1
    called_src, called_dst = spy.call_args[0]
    assert called_src == src and called_dst == d["path"]
    # source_mtime is the src's real mtime, never now()
    expected = api_service_mod.TouchDesignerApiService._iso_mtime(os.path.getmtime(src))
    assert d["source_mtime"] == expected
    # primary target = <folder>/Backup/<stem>.tdbuilder-restore.toe
    assert os.path.basename(d["path"]) == "proj.tdbuilder-restore.toe"
    assert os.path.basename(os.path.dirname(d["path"])) == "Backup"
    td.project.save.assert_not_called()


def test_save_project_untitled_fails_fast_json(api_service_mod, tmp_path, restore_dir):
    td = sys.modules["td"]
    td.project.folder = str(tmp_path)
    td.project.name = "never_saved.toe"  # NOT on disk
    td.project.save.reset_mock()
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.save_project()
    assert res["success"] is False and "save" in res["error"].lower()
    td.project.save.assert_not_called()
    assert not (tmp_path / "Backup").exists(), "no target dir created for a never-saved project"


def test_save_project_target_exists_silent_overwrite(api_service_mod, tmp_path, restore_dir):
    td = sys.modules["td"]
    src = _saved_project(td, tmp_path, "proj.toe", b"v1")
    svc = api_service_mod.TouchDesignerApiService()
    r1 = svc.save_project()
    assert r1["success"] is True
    dst = r1["data"]["path"]
    assert Path(dst).read_bytes() == b"v1"
    Path(src).write_bytes(b"v2")
    r2 = svc.save_project()
    assert r2["success"] is True and r2["data"]["path"] == dst
    assert Path(dst).read_bytes() == b"v2", "silent atomic overwrite of the stable target"
    td.project.save.assert_not_called()


def test_save_project_primary_unwritable_falls_back(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    """Row 3: the Backup primary is unwritable -> lands in the fallback restore-dir;
    only if BOTH failed would it error. The raise IS the check (TOCTOU-free)."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    real_copyfile = api_service_mod.shutil.copyfile

    def picky(s, d):
        if "Backup" in d:  # the primary target's colocated <dst>.tmp carries "Backup"
            raise PermissionError("backup dir read-only")
        return real_copyfile(s, d)

    monkeypatch.setattr(api_service_mod.shutil, "copyfile", picky)
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.save_project()
    assert res["success"] is True
    dst = res["data"]["path"]
    assert "Backup" not in dst and str(restore_dir) in dst
    assert dst.endswith(".tdbuilder-restore.toe")
    assert Path(dst).read_bytes() == b"bytes"
    td.project.save.assert_not_called()


def test_save_project_locked_dst_fails_fast_no_partial(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    """Row 3b: os.replace onto a locked dst -> PermissionError -> both targets fail ->
    JSON error, and the primitive's finally leaves NO partial state (.tmp cleaned)."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")

    def boom(a, b):
        raise PermissionError("dst locked")

    monkeypatch.setattr(api_service_mod.os, "replace", boom)
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.save_project()
    assert res["success"] is False
    # R5b: sweep BOTH the project tree and the fallback restore_dir explicitly —
    # restore_dir currently nests under tmp_path, but the sweep must not silently
    # lose the fallback target if the fixture ever moves it elsewhere.
    roots = {tmp_path} | ({restore_dir} if restore_dir.exists() else set())
    leftovers = sorted({p for root in roots for p in root.rglob("*.tdbuilder-restore.toe*")})
    assert leftovers == [], f"partial state left behind: {leftovers}"
    td.project.save.assert_not_called()


def test_save_project_reflects_external_change_before_call(api_service_mod, tmp_path, restore_dir):
    """Row 5: a pre-call external rewrite is reflected in the copy AND disclosed via
    source_mtime (not via the torn-warning, which is only for mid-copy changes)."""
    td = sys.modules["td"]
    src = _saved_project(td, tmp_path, "proj.toe", b"old")
    Path(src).write_bytes(b"new-external-bytes")
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.save_project()
    assert res["success"] is True
    d = res["data"]
    assert Path(d["path"]).read_bytes() == b"new-external-bytes"
    expected = api_service_mod.TouchDesignerApiService._iso_mtime(os.path.getmtime(src))
    assert d["source_mtime"] == expected
    assert "warning" not in d
    td.project.save.assert_not_called()


def test_save_project_torn_snapshot_sets_warning(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    """Row 5b (D-R6): the src mtime changes across the copy (external mid-copy writer)
    -> the post-copy re-stat sets the `warning` field."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    monkeypatch.setattr(
        api_service_mod.os.path, "getmtime", mock.Mock(side_effect=[1000.0, 2000.0])
    )
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.save_project()
    assert res["success"] is True
    assert "warning" in res["data"] and "torn" in res["data"]["warning"].lower()
    td.project.save.assert_not_called()


def test_save_project_state_independent_of_session_and_atomic_snapshot(
    api_service_mod, tmp_path, restore_dir
):
    """save_td_project does NOT set _session_saved (stays independent of the implicit
    restore point) and sets _last_snapshot atomically with clearing the dirty flag."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    assert svc._session_saved is False
    svc._dirty_since_snapshot = True  # pretend a prior API mutation dirtied the session
    res = svc.save_project()
    assert res["success"] is True
    assert svc._session_saved is False, "must NOT satisfy the implicit restore point"
    assert svc._dirty_since_snapshot is False
    assert svc._last_snapshot is not None
    assert svc._last_snapshot["path"] == res["data"]["path"]
    assert svc._last_snapshot["source_mtime"] == res["data"]["source_mtime"]
    assert svc._last_snapshot["at_seq"] == svc._mutation_seq
    td.project.save.assert_not_called()


# --------------------------------------------------------------------------
# D3: restorePoint field-contract, mutator spy, envelope stamping, recovery.
# --------------------------------------------------------------------------

def test_restore_point_field_contract(api_service_mod):
    """Drive _restore_point_status through every form and assert both the frozen
    get_td_info parse and the parallel _restore_point_triple emit {status, path,
    detail} — so a refactor of the status string cannot silently break surfacing."""
    svc = api_service_mod.TouchDesignerApiService()
    cases = {
        "not_run": {"status": "not_run", "path": None, "detail": None},
        "ok: /a/b.toe": {"status": "ok", "path": "/a/b.toe", "detail": "/a/b.toe"},
        "skipped: project not saved to disk":
            {"status": "skipped", "path": None, "detail": "project not saved to disk"},
        "unavailable: locked": {"status": "unavailable", "path": None, "detail": "locked"},
    }
    for status_str, expected in cases.items():
        svc._restore_point_status = status_str
        assert svc._restore_point_triple() == expected, status_str
        assert svc.get_td_info()["data"]["restorePoint"] == expected, status_str


def test_all_five_mutators_invoke_restore_point(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    """A refactor must not drop a restore-point call site. Spy the UNDERLYING frozen
    _ensure_session_restore_point (the tracked wrapper invokes it transitively) and
    confirm each of the 5 mutating service methods reaches it."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    calls = []
    monkeypatch.setattr(
        api_service_mod.TouchDesignerApiService,
        "_ensure_session_restore_point",
        lambda self: calls.append(1),
    )
    invocations = (
        lambda s: s.create_node("/parent", "noiseTOP"),
        lambda s: s.delete_node("/x"),
        lambda s: s.exec_node_method("/x", "cook", [], {}),
        lambda s: s.exec_python_script("result = 1"),
        lambda s: s.update_node("/x", {"foo": 1}),
    )
    for invoke in invocations:
        calls.clear()
        svc = api_service_mod.TouchDesignerApiService()
        try:
            invoke(svc)
        except Exception:
            pass
        assert calls, "mutator did not invoke _ensure_session_restore_point"


def test_mutator_envelope_stamps_seq_and_restore_point(api_service_mod, tmp_path, restore_dir):
    """OBS-1: every mutator success envelope carries mutation_seq + restorePoint, and
    _record_mutation advances the seq / marks dirty / records the last mutation."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    d = svc.create_node("/parent", "noiseTOP")["data"]
    assert d["mutation_seq"] == 1
    assert isinstance(d["restorePoint"], dict) and d["restorePoint"]["status"] == "ok"
    assert svc._dirty_since_snapshot is True
    assert svc._last_mutation["seq"] == 1 and svc._last_mutation["tool"] == "create_td_node"
    d2 = svc.update_node("/x", {"foo": 1})["data"]
    assert d2["mutation_seq"] == 2


def test_get_mutation_status_null_last_snapshot_fallback(api_service_mod, tmp_path, restore_dir):
    """Implicit-only session (no save_td_project): last_snapshot is null and the
    disclosure is computable from restore_point alone (at_seq 0, source_mtime set)."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    svc.create_node("/parent", "noiseTOP")
    ms = svc.get_mutation_status()["data"]
    assert ms["last_committed_seq"] == 1
    assert ms["api_dirty_since_snapshot"] is True
    assert ms["last_snapshot"] is None
    rp = ms["restore_point"]
    assert rp["status"] == "ok" and rp["at_seq"] == 0 and rp["source_mtime"] is not None
    assert ms["last_mutation"]["tool"] == "create_td_node"


def test_get_mutation_status_no_rollback_target_when_skipped(api_service_mod, tmp_path, restore_dir):
    """Untitled project: restore_point.status is skipped and its staleness fields are
    null — the agent must read this as NO rollback target, never a stale number."""
    td = sys.modules["td"]
    td.project.folder = str(tmp_path)
    td.project.name = "never.toe"  # not on disk -> restore point skips
    td.project.save.reset_mock()
    svc = api_service_mod.TouchDesignerApiService()
    svc.create_node("/parent", "noiseTOP")  # fires the (skipped) restore point
    rp = svc.get_mutation_status()["data"]["restore_point"]
    assert rp["status"] == "skipped"
    assert rp["source_mtime"] is None and rp["at_seq"] is None


def test_get_mutation_status_after_explicit_save(api_service_mod, tmp_path, restore_dir):
    """save_td_project populates last_snapshot and clears the dirty flag; a checkpoint
    is NOT itself a mutation (seq unchanged)."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    svc.create_node("/parent", "noiseTOP")  # seq 1, dirty
    save = svc.save_project()
    ms = svc.get_mutation_status()["data"]
    assert ms["api_dirty_since_snapshot"] is False
    assert ms["last_snapshot"] is not None
    assert ms["last_snapshot"]["path"] == save["data"]["path"]
    assert ms["last_snapshot"]["at_seq"] == 1
    assert ms["last_committed_seq"] == 1  # the save did not advance the seq


def test_exec_script_failure_marks_dirty_no_seq_bump(api_service_mod, tmp_path, restore_dir):
    """R1: a script that raises IN-BAND may have half-mutated the graph before the
    exception. The commit receipt must NOT advance (nothing committed), but the
    session must go dirty and last_mutation must record outcome='error' — otherwise
    get_mutation_status reports a clean api_dirty_since_snapshot=false over a
    possibly-torn graph. (F2 reshaped this path to RETURN an error_result rather
    than raise — the dirty-flag contract is identical either way.)"""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    res = svc.exec_python_script("x = 1\nraise RuntimeError('mid-script boom')")
    assert res["success"] is False and "mid-script boom" in res["error"]
    assert svc._mutation_seq == 0, "a failed exec must NOT advance the commit receipt"
    assert svc._dirty_since_snapshot is True, "failed exec may have half-mutated the graph"
    lm = svc._last_mutation
    assert lm["outcome"] == "error" and lm["tool"] == "execute_python_script"
    assert lm["seq"] == 0  # receipt of the last COMMIT, not this failure
    ms = svc.get_mutation_status()["data"]
    assert ms["last_committed_seq"] == 0 and ms["api_dirty_since_snapshot"] is True


def test_exec_script_pre_execution_failure_stays_clean(api_service_mod, tmp_path, restore_dir):
    """R1 boundary: failures BEFORE any user code runs — a parse SyntaxError and the
    time.sleep static guard — cannot have mutated the graph, so they must NOT mark
    the session dirty (only the in-band exec failure path does)."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    assert svc.exec_python_script("def broken(:")["success"] is False
    assert svc.exec_python_script("import time\ntime.sleep(5)")["success"] is False
    assert svc._dirty_since_snapshot is False
    assert svc._last_mutation is None


def test_exec_node_method_failure_marks_dirty_no_seq_bump(
    api_service_mod, tmp_path, restore_dir
):
    """R1 (same contract, effectful-method path): exec_node_method's method call
    raises -> an error answer that names it, seq unchanged, dirty True."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    node = mock.MagicMock(name="node")
    node.valid, node.path = True, "/x"
    node.cook = mock.Mock(side_effect=RuntimeError("cook exploded"))
    with mock.patch.object(td, "op", return_value=node):
        svc = api_service_mod.TouchDesignerApiService()
        res = svc.exec_node_method("/x", "cook", [], {})
    assert res["success"] is False
    assert res["error"] == "/x.cook() raised RuntimeError: cook exploded"
    assert svc._mutation_seq == 0
    assert svc._dirty_since_snapshot is True
    lm = svc._last_mutation
    assert lm["outcome"] == "error" and lm["tool"] == "exec_node_method"
    assert lm["target"] == "/x"


def test_torn_snapshot_warning_persists_to_mutation_status(
    api_service_mod, tmp_path, restore_dir, monkeypatch
):
    """R2: the D-R6 torn-copy warning must survive PAST the one-shot save response —
    get_mutation_status.last_snapshot carries it (the timeout/recovery reader is
    exactly who needs it). The dirty flag still clears: it tracks post-snapshot
    mutations, not snapshot quality."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    monkeypatch.setattr(
        api_service_mod.os.path, "getmtime", mock.Mock(side_effect=[1000.0, 2000.0])
    )
    svc = api_service_mod.TouchDesignerApiService()
    svc._dirty_since_snapshot = True  # pretend a prior mutation dirtied the session
    res = svc.save_project()
    assert res["success"] is True and "warning" in res["data"]
    ms = svc.get_mutation_status()["data"]
    assert ms["last_snapshot"]["warning"] == res["data"]["warning"]
    assert "torn" in ms["last_snapshot"]["warning"].lower()
    assert ms["api_dirty_since_snapshot"] is False
    td.project.save.assert_not_called()


def test_clean_snapshot_has_no_warning_key(api_service_mod, tmp_path, restore_dir):
    """R2 inverse: an untorn checkpoint's last_snapshot must NOT carry a warning key
    (absence is the clean-anchor signal)."""
    td = sys.modules["td"]
    _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    assert svc.save_project()["success"] is True
    assert "warning" not in svc.get_mutation_status()["data"]["last_snapshot"]


def test_restore_point_meta_captured_on_ok(api_service_mod, tmp_path, restore_dir):
    """The tracked wrapper records {source_mtime, at_seq:0} pre-copy when the implicit
    copy lands (the only moment source_mtime exists — copyfile drops mtime)."""
    td = sys.modules["td"]
    src = _saved_project(td, tmp_path, "proj.toe", b"bytes")
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_restore_point_tracked()
    assert svc._restore_point_status.startswith("ok")
    assert svc._restore_point_meta is not None and svc._restore_point_meta["at_seq"] == 0
    expected = api_service_mod.TouchDesignerApiService._iso_mtime(os.path.getmtime(src))
    assert svc._restore_point_meta["source_mtime"] == expected


def test_restore_point_meta_none_when_skipped(api_service_mod, tmp_path, restore_dir):
    td = sys.modules["td"]
    td.project.folder = str(tmp_path)
    td.project.name = "never.toe"  # not on disk -> skipped
    td.project.save.reset_mock()
    svc = api_service_mod.TouchDesignerApiService()
    svc._ensure_restore_point_tracked()
    assert svc._restore_point_status.startswith("skipped")
    assert svc._restore_point_meta is None


# --------------------------------------------------------------------------
# client _resolve_token — never raises; None on any file error
# --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def client_mod():
    if str(LIVE_CLIENT) not in sys.path:
        sys.path.insert(0, str(LIVE_CLIENT))
    return _load_by_path("td_live_client_under_test", LIVE_CLIENT / "td_live_client.py")


def test_resolve_token_env_wins(client_mod, monkeypatch):
    monkeypatch.setenv("TD_API_TOKEN", "env-token")
    assert client_mod._resolve_token() == "env-token"


def test_resolve_token_from_file(client_mod, monkeypatch, tmp_path):
    monkeypatch.delenv("TD_API_TOKEN", raising=False)
    f = tmp_path / "api_token"
    f.write_text("file-token\n", encoding="utf-8")
    monkeypatch.setenv("TD_API_TOKEN_FILE", str(f))
    assert client_mod._resolve_token() == "file-token"


def test_resolve_token_missing_file_returns_none(client_mod, monkeypatch, tmp_path):
    monkeypatch.delenv("TD_API_TOKEN", raising=False)
    monkeypatch.setenv("TD_API_TOKEN_FILE", str(tmp_path / "does_not_exist"))
    assert client_mod._resolve_token() is None


def test_resolve_token_unreadable_returns_none(client_mod, monkeypatch, tmp_path):
    # Point at a directory → read_text raises OSError → must be swallowed → None.
    monkeypatch.delenv("TD_API_TOKEN", raising=False)
    monkeypatch.setenv("TD_API_TOKEN_FILE", str(tmp_path))
    assert client_mod._resolve_token() is None


# --------------------------------------------------------------------------
# the token file as people write it (ticket 198). Made-up tokens, a temporary folder.
# --------------------------------------------------------------------------

MADE_UP = "made-up-token-for-this-test-0123456789"
ENCODINGS = {
    "utf-8": MADE_UP.encode("utf-8") + b"\r\n",
    "utf-8 with a byte order mark (Notepad)": b"\xef\xbb\xbf" + MADE_UP.encode("utf-8") + b"\r\n",
    "utf-16 (PowerShell 5.1 >)": b"\xff\xfe" + (MADE_UP + "\r\n").encode("utf-16-le"),
    "utf-16 big endian": b"\xfe\xff" + (MADE_UP + "\r\n").encode("utf-16-be"),
}
NO_TOKENS = {
    "broken utf-8": b"\x80\x81secret-part",
    "half a utf-16 character": b"\xff\xfes\x00e",
    "utf-16 without a byte order mark": "secret-part".encode("utf-16-le"),
    "utf-32": "secret-part".encode("utf-32"),
    "letters no header can carry": "secret-pärt".encode("utf-8"),
    "two lines": b"secret-part\nsecret-part",
}


@pytest.fixture()
def token_file(monkeypatch, tmp_path):
    monkeypatch.delenv("TD_API_TOKEN", raising=False)
    path = tmp_path / "kept here" / "api_token"
    path.parent.mkdir()
    monkeypatch.setenv("TD_API_TOKEN_FILE", str(path))
    # Not below the home folder, whose name an answer does not show (tested on its own).
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path / "home"))
    return path


@pytest.fixture()
def call_tool(client_mod, monkeypatch):
    """``call_tool(name, arguments)``: the tool's text, from a stand-in TouchDesigner that
    knows MADE_UP. ``call_tool.sent``: the Authorization header of each request. A request
    the client would let go through a proxy fails the test."""
    httpx, real, sent, asked = client_mod.httpx, client_mod.httpx.AsyncClient, [], []

    def answer(request):
        sent.append(request.headers.get("Authorization"))
        known = sent[-1] == f"Bearer {MADE_UP}"
        if request.url.path == "/api/td/server/td":
            project = {"name": "a.toe"} if known else {"withheld": "send the token to see the open project"}
            return httpx.Response(200, json={"success": True, "data": {
                "server": "TouchDesigner", "version": "099.2025.1", "mcpApiVersion": "1.19.0",
                "project": project}})
        if not known:
            return httpx.Response(401, json={"success": False, "error": "Unauthorized"})
        return httpx.Response(200, json={"success": True, "data": {
            "nodes": [], "totalCount": 0, "returnedCount": 0, "truncated": False}})

    def stand_in(**kw):
        asked.append(kw)
        return real(**dict(kw, transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(httpx, "AsyncClient", stand_in)

    def call(name="get_td_nodes", arguments={"parent_path": "/"}):
        content = asyncio.run(client_mod.call_live_tool(name, dict(arguments)))
        # Here, not in the stand-in: the client would turn the error into an answer.
        assert all(dict(trust_env=False).items() <= kw.items() for kw in asked), asked
        return "\n".join(block.text for block in content)
    call.sent = sent
    return call


@pytest.mark.parametrize("raw", ENCODINGS.values(), ids=ENCODINGS)
def test_the_client_reads_the_token_in_every_encoding_people_save_it_in(token_file, call_tool, raw):
    token_file.write_bytes(raw)
    assert "0 of 0 node(s)" in call_tool()
    assert call_tool.sent == [f"Bearer {MADE_UP}"]


@pytest.mark.parametrize("raw", NO_TOKENS.values(), ids=NO_TOKENS)
def test_bytes_that_are_no_token_are_answered_with_the_file_and_what_to_do(token_file, call_tool, raw):
    token_file.write_bytes(raw)
    text = call_tool()
    assert call_tool.sent == [None], "nothing is sent as a token that is none"
    assert text.startswith("TD Error (401): ")
    assert (f"The token file {token_file} holds no token: it must be one line of plain ASCII text, "
            "saved as UTF-8 or UTF-16.") in text
    assert "delete it and restart TouchDesigner, which writes a new one" in text
    assert "secret" not in text and "cooking" not in text


def test_an_empty_file_is_said_too(token_file, call_tool):
    token_file.write_bytes(b"\xef\xbb\xbf\r\n")
    assert f"The token file {token_file} is empty." in call_tool()


def test_a_file_that_cannot_be_read_is_named_with_the_reason(token_file, call_tool, monkeypatch):
    token_file.write_bytes(ENCODINGS["utf-8"])
    real = {name: getattr(Path, name) for name in ("read_bytes", "read_text")}

    def held(name):
        def read(self, *args, **kwargs):
            if self == token_file:
                raise PermissionError(13, "Permission denied", str(self))
            return real[name](self, *args, **kwargs)
        return read
    for name in real:
        monkeypatch.setattr(Path, name, held(name))
    text = call_tool()
    assert text.startswith("TD Error (401): ")
    assert f"The token file {token_file} could not be read (Permission denied)." in text
    for name in real:
        monkeypatch.setattr(Path, name, real[name])
    assert "0 of 0 node(s)" in call_tool(), "the next call reads it again"


def test_a_variable_that_holds_no_token_is_named_and_not_shown(token_file, call_tool, monkeypatch):
    token_file.write_bytes(ENCODINGS["utf-8"])
    monkeypatch.setenv("TD_API_TOKEN", "sécret-part")
    text = call_tool()
    assert call_tool.sent == [None], "the file does not stand in for it: TouchDesigner's rule too"
    assert "TD_API_TOKEN holds no token" in text and "cret-part" not in text


def test_the_health_call_says_it_too(token_file, call_tool):
    """get_td_info needs no token and answers 200: without a word it just withholds the project."""
    token_file.write_bytes(NO_TOKENS["broken utf-8"])
    assert f"The token file {token_file} holds no token" in call_tool("get_td_info", {})
    token_file.write_bytes(ENCODINGS["utf-8"])
    assert "token file" not in call_tool("get_td_info", {})


@pytest.mark.parametrize("raw", [None, b"another-token-0123456789"], ids=["no file", "another token"])
def test_a_401_without_a_fault_in_the_file_keeps_its_sentence(token_file, call_tool, raw):
    if raw:
        token_file.write_bytes(raw)
    text = call_tool()
    assert "The token is most likely wrong" in text and "cooking was switched off" in text


def test_the_default_file_is_named_without_the_home_folder(client_mod, monkeypatch, tmp_path):
    monkeypatch.delenv("TD_API_TOKEN", raising=False)
    monkeypatch.delenv("TD_API_TOKEN_FILE", raising=False)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    (tmp_path / ".td_builder").mkdir()
    (tmp_path / ".td_builder" / "api_token").write_bytes(b"\x80")
    message = client_mod._status_message(client_mod.httpx.Response(401))
    assert "The token file ~/.td_builder/api_token holds no token" in message
    assert str(tmp_path) not in message


# --------------------------------------------------------------------------
# TouchDesigner's side of the same file (ticket 198)
# --------------------------------------------------------------------------

@pytest.fixture()
def start(token_file, monkeypatch):
    """``start()``: the token code as a TouchDesigner that starts now has it. Its clock is
    ``start.clock`` (a list with the time), and waiting costs no time."""
    clock = [1000.0]

    def begin():
        module = _load_by_path(f"td_auth_start_{len(begin.all)}", MODULES / "utils" / "auth.py")
        monkeypatch.setattr(module, "time", types.SimpleNamespace(
            monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)),
            raising=False)
        begin.all.append(module)
        return module
    begin.all, begin.clock = [], clock
    return begin


@pytest.fixture()
def hold(token_file, monkeypatch):
    """``hold(n)``: the next n reads of the token file fail, as when a scanner holds it."""
    real = {name: getattr(Path, name) for name in ("read_bytes", "read_text")}
    left, reads = [0], []

    def reader(name):
        def read(self, *args, **kwargs):
            if self != token_file:
                return real[name](self, *args, **kwargs)
            reads.append(name)
            if left[0]:
                left[0] -= 1
                raise PermissionError(13, "Permission denied", str(self))
            return real[name](self, *args, **kwargs)
        return read
    for name in real:
        monkeypatch.setattr(Path, name, reader(name))

    def set_left(n):
        left[0] = n
    set_left.reads = reads
    return set_left


ALWAYS = 10 ** 9


@pytest.mark.parametrize("raw", ENCODINGS.values(), ids=ENCODINGS)
def test_both_sides_read_the_same_token(token_file, start, client_mod, raw):
    token_file.write_bytes(raw)
    td = start()
    assert td.get_expected_token() == client_mod._resolve_token() == MADE_UP
    assert td.token_matches(MADE_UP) and not td.token_matches(MADE_UP + "x")
    assert token_file.read_bytes() == raw, "the file stays as its owner wrote it"


@pytest.mark.parametrize("raw", NO_TOKENS.values(), ids=NO_TOKENS)
def test_both_sides_refuse_bytes_that_are_no_token(token_file, start, client_mod, raw, capsys):
    token_file.write_bytes(raw)
    td = start()
    assert td.get_expected_token() is None and client_mod._resolve_token() is None
    assert token_file.read_bytes() == raw
    said = capsys.readouterr().out
    assert f"The token file {token_file} holds no token" in said and "secret" not in said
    assert "delete it and restart TouchDesigner" in said


def test_a_file_that_cannot_be_read_at_start_is_kept_and_works_later(token_file, start, hold, capsys):
    """It was taken for a missing one: a new token was written over the shared one, and
    every client that had the old one got 401."""
    token_file.write_bytes(ENCODINGS["utf-8"])
    hold(ALWAYS)
    td = start()
    assert td.get_expected_token() is None and not td.token_matches(MADE_UP)
    said = capsys.readouterr().out
    assert f"The token file {token_file} is there but could not be read (Permission denied)" in said
    hold(0)
    start.clock[0] += 60
    assert token_file.read_bytes() == ENCODINGS["utf-8"]
    assert td.token_matches(MADE_UP)
    assert [p.name for p in token_file.parent.iterdir()] == ["api_token"]


def test_a_file_that_is_held_for_a_moment_costs_nothing(token_file, start, hold, capsys):
    token_file.write_bytes(ENCODINGS["utf-8"])
    hold(2)
    assert start().get_expected_token() == MADE_UP
    assert capsys.readouterr().out == ""


def test_a_file_that_stays_unreadable_is_not_read_at_every_request(token_file, start, hold, capsys):
    """A request is answered on TouchDesigner's main thread, and anybody can send one."""
    token_file.write_bytes(ENCODINGS["utf-8"])
    hold(ALWAYS)
    td = start()
    td.get_expected_token()
    at_start, clock = len(hold.reads), start.clock[0]
    for _ in range(50):
        assert not td.token_matches("somebody's guess")
    assert len(hold.reads) == at_start and start.clock[0] == clock, "neither read nor waited for"
    start.clock[0] += 60
    for _ in range(50):
        td.token_matches(None)                       # no token: nothing to compare with
    assert len(hold.reads) == at_start
    td.token_matches("somebody's guess")
    assert len(hold.reads) == at_start + 1 and start.clock[0] == clock + 60, "one read, no waiting"
    assert capsys.readouterr().out.count("could not be read") == 1, "said once"


@pytest.mark.parametrize("before", [None, b"", b"\xef\xbb\xbf\r\n"], ids=["no file", "empty", "only a mark"])
def test_a_new_token_is_written_once_and_read_by_both(token_file, start, client_mod, before, capsys):
    if before is not None:
        token_file.write_bytes(before)
    td = start()
    token = td.get_expected_token()
    assert len(token) >= 40 and token_file.read_bytes() == token.encode("ascii")
    assert client_mod._resolve_token() == start().get_expected_token() == token
    assert [p.name for p in token_file.parent.iterdir()] == ["api_token"], "nothing is left beside it"
    said = capsys.readouterr().out
    assert said.count("API token created at") == 1 and token not in said


def test_the_folder_is_made_too(token_file, start):
    token_file.parent.rmdir()
    assert start().get_expected_token() == token_file.read_text(encoding="ascii")


def test_a_new_file_is_for_its_owner_only_from_the_start(token_file, start, monkeypatch):
    td = start()
    opened, real = [], os.open

    def spy(path, flags, mode=0o777, **more):
        opened.append((Path(path), bool(flags & os.O_EXCL), mode))
        return real(path, flags, mode, **more)
    monkeypatch.setattr(os, "open", spy)
    td.get_expected_token()
    [(first, exclusive, mode)] = [o for o in opened if o[0].parent == token_file.parent]
    assert first != token_file, "written beside its place, then moved there"
    assert exclusive and mode == 0o600
    if os.name != "nt":
        assert token_file.stat().st_mode & 0o777 == 0o600


class _LikeLinux:
    """The os module with the name it has on Linux: files get their place by a hard link."""
    name = "posix"

    def __getattr__(self, attribute):
        return getattr(os, attribute)


def _place_files_by(way, monkeypatch, *modules):
    if way == "a drive that can do neither":
        def cannot(*args, **kwargs):
            time.sleep(0.002)
            raise OSError(1, "Operation not permitted")
        monkeypatch.setattr(os, "link", cannot)
        monkeypatch.setattr(os, "rename", cannot)
    if way == "a hard link":
        for module in modules:
            monkeypatch.setattr(module, "os", _LikeLinux())


WAYS = ["this system's way", "a hard link", "a drive that can do neither"]


def _all_hold(token_file, held) -> bool:
    """Every start has a token, and it is the one in the file. Kept in a name before the
    assert, so that a failure prints neither."""
    inside = token_file.read_bytes()
    return bool(inside) and all(one and one.encode("ascii") == inside for one in held)


EMPTY_ONES = {"no file": None, "empty": b"", "only a mark": b"\xef\xbb\xbf\r\n"}


@pytest.mark.parametrize("way", WAYS)
def test_a_second_start_in_the_middle_of_the_first_leaves_one_token(token_file, start, monkeypatch, way):
    """Between the first one's look and its file, another TouchDesigner writes its own."""
    first, second = start(), start()
    _place_files_by(way, monkeypatch, first, second)
    real, other = first.secrets.token_urlsafe, []

    def make(n=None):
        if not other:
            other.append(None)
            other[0] = second.get_expected_token()
        return real(n)
    monkeypatch.setattr(first, "secrets", types.SimpleNamespace(
        token_urlsafe=make, token_hex=first.secrets.token_hex))
    mine = first.get_expected_token()
    assert mine == other[0] == token_file.read_text(encoding="ascii")
    assert [p.name for p in token_file.parent.iterdir()] == ["api_token"]


@pytest.mark.parametrize("before", EMPTY_ONES.values(), ids=EMPTY_ONES)
@pytest.mark.parametrize("way", WAYS)
def test_many_starts_at_once_leave_one_token(token_file, start, monkeypatch, way, before):
    parties = [start() for _ in range(8)]
    _place_files_by(way, monkeypatch, *parties)
    for td in parties:
        monkeypatch.setattr(td, "time", time, raising=False)           # the real clock
        if before is not None:
            monkeypatch.setattr(td, "READ_WAIT", 0.02)     # each one waits for an empty file
    for _round in range(10):
        if before is not None:
            token_file.write_bytes(before)
        gate, got = threading.Barrier(len(parties)), []
        for td in parties:
            td._resolved, td._cached_token = False, None

        def run(td):
            gate.wait()
            until = time.monotonic() + 20
            while not (token := td.get_expected_token()) and time.monotonic() < until:
                td._try_again_at = None     # it gave up waiting for the one that writes: ask again
            got.append(token)
        threads = [threading.Thread(target=run, args=(td,)) for td in parties]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        one_token = len(got) == len(parties) and _all_hold(token_file, got)
        assert one_token, f"{len(set(got))} different answers from {len(got)} starts"
        token_file.unlink()


@pytest.fixture()
def after_read(token_file, monkeypatch):
    """``after_read(n, then)``: ``then()`` runs once, right after the n-th read of the token
    file, before the reader knows what it read."""
    real, left = Path.read_bytes, [0, None]

    def read(path):
        raw = real(path)
        if path == token_file and left[0]:
            left[0] -= 1
            if not left[0]:
                left[1]()
        return raw
    monkeypatch.setattr(Path, "read_bytes", read)

    def arm(n, then):
        left[:] = n, then
    arm.left = left
    return arm


@pytest.mark.parametrize("before", [b"", EMPTY_ONES["only a mark"]], ids=["empty", "only a mark"])
@pytest.mark.parametrize("looks", range(1, 9))
def test_an_empty_file_gets_one_token_whenever_the_second_start_comes(
        token_file, start, after_read, looks, before):
    """The first one looks at an empty file eight times before it writes. After the last look
    it wrote whatever had come in between, and the two had a token each."""
    token_file.write_bytes(before)
    first, second, other = start(), start(), []
    assert 2 * first.READ_TRIES == 8
    after_read(looks, lambda: other.append(second.get_expected_token()))
    one_token = _all_hold(token_file, [first.get_expected_token(), *other]) and len(other) == 1
    assert one_token, "the two starts and the file do not hold the same one"
    assert [p.name for p in token_file.parent.iterdir()] == ["api_token"]


def test_a_second_start_while_the_first_one_writes_takes_its_token_later(
        token_file, start, after_read, capsys):
    """The ninth look is the one right before the token is written: nobody else may write
    from there on. The second one says why it has no token yet, and asks again."""
    token_file.write_bytes(b"")
    first, second, other = start(), start(), []
    after_read(9, lambda: other.append(second.get_expected_token()))
    mine = first.get_expected_token()
    none_yet = other == [None]
    assert none_yet, "it neither wrote its own nor invented one"
    said = capsys.readouterr().out
    assert f"Another TouchDesigner is writing the token file {token_file}." in said
    assert "TD_API_TOKEN environment" not in said, "asking again is enough"
    start.clock[0] += 60
    one_token = _all_hold(token_file, [mine, second.get_expected_token()])
    assert one_token


def test_words_written_into_the_empty_file_at_the_last_moment_stay(token_file, start, after_read):
    """Not another TouchDesigner but its owner, who saves the shared token by hand."""
    token_file.write_bytes(b"")
    td = start()
    after_read(8, lambda: token_file.write_bytes(ENCODINGS["utf-8"]))
    kept = td.get_expected_token() == MADE_UP and token_file.read_bytes() == ENCODINGS["utf-8"]
    assert kept, "what was written by hand was replaced"


@pytest.mark.parametrize("before", [b"\xef\xbb\xbf\r\n", b"\r\n", b"\xff\xfe\r\x00\n\x00"],
                         ids=["a mark", "an empty line", "an empty line in utf-16"])
def test_a_read_in_the_middle_of_the_write_is_not_taken_for_the_token(
        token_file, start, monkeypatch, capsys, before):
    """Another start fills the file while this one reads it: the beginning is from before,
    the rest from after, and the first letters of the token are missing."""
    whole = MADE_UP.encode("ascii")
    token_file.write_bytes(whole)
    real, half = Path.read_bytes, [before + whole[len(before):]]
    monkeypatch.setattr(Path, "read_bytes", lambda path: half.pop() if path == token_file and half else real(path))
    right = start().get_expected_token() == MADE_UP
    assert right and not half
    assert capsys.readouterr().out == "", "nothing is wrong with the file"


def test_a_start_that_is_slow_between_the_file_and_its_token_leaves_one(token_file, start, monkeypatch):
    """On a drive that can neither move nor link, the file is there before its token is."""
    first, second, other = start(), start(), []
    _place_files_by("a drive that can do neither", monkeypatch)
    real = os.open

    def slow(path, *args, **kwargs):
        handle = real(path, *args, **kwargs)
        if Path(path) == token_file and not other:
            other.append(None)
            other[0] = second.get_expected_token()
        return handle
    monkeypatch.setattr(os, "open", slow)
    one_token = _all_hold(token_file, [first.get_expected_token(), *other]) and len(other) == 1
    assert one_token, "the two starts and the file do not hold the same one"


@pytest.mark.parametrize("before", EMPTY_ONES.values(), ids=EMPTY_ONES)
def test_a_drive_that_knows_no_locks_gets_a_token_too(token_file, start, client_mod, monkeypatch, before):
    """Some network drives: there the second look has to do."""
    if before is not None:
        token_file.write_bytes(before)
    _place_files_by("a drive that can do neither", monkeypatch)

    def cannot(*args):
        raise OSError(errno.ENOLCK, "No locks available")
    td = start()
    monkeypatch.setattr(td.msvcrt or td.fcntl, "locking" if td.msvcrt else "flock", cannot)
    one_token = _all_hold(token_file, [
        td.get_expected_token(), client_mod._resolve_token(), start().get_expected_token()])
    assert one_token


def test_a_file_that_another_start_is_still_writing_is_waited_for(token_file, start, monkeypatch):
    """Without a move the other one's file is there, and empty, before its token is in it."""
    td, waits = start(), []

    def late(beside, path, token):
        token_file.write_bytes(b"")
        raise FileExistsError(17, "File exists")

    def sleep(seconds):
        waits.append(seconds)
        token_file.write_bytes(MADE_UP.encode("ascii"))
    monkeypatch.setattr(td, "_put_if_none", late)
    monkeypatch.setattr(td, "time", types.SimpleNamespace(monotonic=time.monotonic, sleep=sleep))
    assert td.get_expected_token() == MADE_UP and len(waits) == 1
    assert token_file.read_bytes() == MADE_UP.encode("ascii")


def test_a_link_to_a_drive_that_is_not_there_is_not_replaced(token_file, start, tmp_path, capsys):
    try:
        token_file.symlink_to(tmp_path / "a drive that is not there" / "api_token")
    except OSError:
        pytest.skip("this account may not make links")
    assert start().get_expected_token() is None
    assert token_file.is_symlink() and str(token_file) in capsys.readouterr().out


def test_a_place_that_cannot_be_written_is_said_and_everything_is_refused(token_file, start, capsys):
    token_file.parent.rmdir()
    token_file.parent.write_text("a file where the folder should be", encoding="utf-8")
    td = start()
    assert td.get_expected_token() is None and not td.token_matches("")
    said = capsys.readouterr().out
    assert str(token_file) in said and "TD_API_TOKEN" in said


def test_a_path_that_leads_through_a_file_is_a_missing_file(token_file, start, monkeypatch, capsys):
    """Linux and Mac say "Not a directory" for it, Windows "not found": either way there is
    no token file, and the textport must not say that one is there."""
    real = Path.read_bytes

    def read(path):
        if path == token_file:
            raise NotADirectoryError(20, "Not a directory", str(path))
        return real(path)
    token_file.parent.rmdir()
    token_file.parent.write_text("a file where the folder should be", encoding="utf-8")
    monkeypatch.setattr(Path, "read_bytes", read)
    assert start().get_expected_token() is None
    said = capsys.readouterr().out
    assert "could not be created" in said and "is there" not in said


@pytest.mark.parametrize("by", ["file", "variable"])
def test_a_short_token_gets_one_warning_and_works(token_file, start, monkeypatch, capsys, by):
    token_file.write_bytes(b"fifteen-letters")
    if by == "variable":
        monkeypatch.setenv("TD_API_TOKEN", "fifteen-letters")
    td = start()
    for _ in range(3):
        assert td.token_matches("fifteen-letters")
    [line] = capsys.readouterr().out.splitlines()
    assert "shorter than 16 characters" in line and "fifteen" not in line
    assert ("TD_API_TOKEN" if by == "variable" else str(token_file)) in line


def test_a_token_of_16_characters_gets_none(token_file, start, capsys):
    token_file.write_bytes(b"sixteen-letters!")
    assert start().token_matches("sixteen-letters!")
    assert capsys.readouterr().out == ""


def test_a_variable_that_is_no_token_is_said_and_refuses(token_file, start, monkeypatch, capsys):
    token_file.write_bytes(ENCODINGS["utf-8"])
    monkeypatch.setenv("TD_API_TOKEN", "sécret-part")
    td = start()
    assert td.get_expected_token() is None and not td.token_matches(MADE_UP)
    said = capsys.readouterr().out
    assert "TD_API_TOKEN holds no token" in said and "cret-part" not in said


def test_letters_no_token_has_are_refused_without_an_error(token_file, start):
    token_file.write_bytes(ENCODINGS["utf-8"])
    assert start().token_matches("sécret") is False


# --------------------------------------------------------------------------
# auth-constant cross-process sync — client <-> TD side must agree to
# authenticate at all. Both modules declare the env names + default token
# path independently ("a rename is a one-line change on both sides"); these
# tests are the enforcement that comment promises. Values are compared, not
# symbols: the constant NAMES differ across the modules by design
# (TD_API_TOKEN_ENV vs TOKEN_ENV).
# --------------------------------------------------------------------------

def test_token_env_names_match_across_processes(client_mod):
    assert client_mod.TD_API_TOKEN_ENV == auth.TOKEN_ENV
    assert client_mod.TD_API_TOKEN_FILE_ENV == auth.TOKEN_FILE_ENV


def test_default_token_path_agrees_no_override(client_mod, monkeypatch):
    monkeypatch.delenv(auth.TOKEN_FILE_ENV, raising=False)
    assert client_mod._default_token_path() == auth.default_token_path()
    # The contract both sides derive independently:
    assert auth.default_token_path() == Path.home() / ".td_builder" / "api_token"


def test_default_token_path_agrees_under_override(client_mod, monkeypatch, tmp_path):
    target = tmp_path / "shared" / "api_token"
    # Padded value: both sides must apply the same .strip().
    monkeypatch.setenv(auth.TOKEN_FILE_ENV, f"  {target}  ")
    assert client_mod._default_token_path() == auth.default_token_path() == target


# --------------------------------------------------------------------------
# schema loads with stdlib json (no PyYAML)
# --------------------------------------------------------------------------

def test_schema_loads_as_json():
    with open(SCHEMA, "r", encoding="utf-8") as fh:
        schema = json.load(fh)
    assert isinstance(schema, dict)
    assert "paths" in schema and schema["paths"]


def test_bootstrap_setup_loads_schema_offline(monkeypatch):
    """The boot logic now lives in modules/bootstrap_mcp.py (thin-bootstrap
    restructure), so setup(modules_path) runs offline — no parent()/td. This is
    the stock-TD "schema loads without PyYAML" proof that was previously
    impossible to run offline."""
    bootstrap = _load_by_path("td_bootstrap_mcp_under_test", MODULES / "bootstrap_mcp.py")
    fake_mcp = types.ModuleType("mcp")
    monkeypatch.setitem(sys.modules, "mcp", fake_mcp)
    bootstrap.setup(str(MODULES))
    assert isinstance(fake_mcp.openapi_schema, dict)
    assert fake_mcp.openapi_schema.get("paths")
    assert fake_mcp.schema_load_error is None
