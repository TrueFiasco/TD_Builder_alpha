"""Ticket 71: a rebuild into a folder a sync tool watches works, or stops with a message
that names what is locked and what to do. Never a bare Windows error, and never a damaged
earlier build.

Every build leaves its working folder (<name>.toe.dir / <name>.tox.dir) and its .toc beside
the output: the agent-eval scorer, the build-gate scripts and the builder tests read the
written .n / .parm files there. The next build with the same name removes them first. In a
OneDrive folder that removal was refused on clock.toe.dir/perform with "[WinError 5] Access
is denied": OneDrive marks the folders it syncs read-only, and Windows will not remove a
read-only folder. Both ways a sync tool blocks the removal are reproduced here without
OneDrive, in pytest temporary folders only: the read-only mark on the folders, and a handle
held open on a file inside.

KB-free: an empty design builds without the KB, and toecollapse is faked.
"""
import errno
import os
import stat
import subprocess as _sp
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from meta_agentic.execution import output_guard as og  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution import tox_builder as tb  # noqa: E402
from meta_agentic.execution import working_folder as wf  # noqa: E402

WINDOWS = pytest.mark.skipif(sys.platform != "win32",
                             reason="Windows file locks and read-only folders")
KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
FIRST = b"FIRST-BUILD-OUTPUT" * 10
SECOND = b"SECOND-BUILD-OUTPUT" * 10


@pytest.fixture
def collapse(monkeypatch):
    """toecollapse faked for both builders: writes `collapse.output` as <name>.<kind>
    beside the .toc it is given."""
    state = types.SimpleNamespace(output=FIRST)

    def run(args, **_kw):
        Path(args[1]).with_suffix("").write_bytes(state.output)   # p.toe.toc -> p.toe
        return types.SimpleNamespace(returncode=0, stderr="")

    for module in (bridge, tb):
        monkeypatch.setattr(module, "resolve_td_tool", lambda *_a, **_k: "toecollapse")
        monkeypatch.setattr(module, "subprocess",
                            types.SimpleNamespace(run=run, TimeoutExpired=_sp.TimeoutExpired))
    return state


def _build(out_dir, kind):
    if kind == "toe":
        b = bridge.ToeBuilderBridge(Path(out_dir), verbose=False)
        return b.build_from_design({"operators": []}, "p")
    b = tb.ToxBuilder(str(out_dir), verbose=False)
    return b.build_tox({"operators": []}, "p")


def _first_build(tmp_path, kind, collapse):
    collapse.output = FIRST
    out = _build(tmp_path, kind)
    assert out == tmp_path / f"p.{kind}" and out.read_bytes() == FIRST
    collapse.output = SECOND
    return tmp_path / f"p.{kind}.dir"


def _snapshot(tmp_path, kind):
    """What a failed rebuild must leave as it was: the built file, its .toc, the record."""
    return {name: (tmp_path / name).read_bytes()
            for name in (f"p.{kind}", f"p.{kind}.toc", og.RECORD_NAME)}


# ---------------------------------------------------------------------------
# What a build leaves (the triage: the working folder is read after the build)
# ---------------------------------------------------------------------------
@KINDS
def test_a_build_leaves_its_working_folder_beside_the_output(tmp_path, collapse, kind):
    _first_build(tmp_path, kind, collapse)
    assert _build(tmp_path, kind).read_bytes() == SECOND, "a plain rebuild must work"
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        [og.RECORD_NAME, f"p.{kind}", f"p.{kind}.dir", f"p.{kind}.toc"])


# ---------------------------------------------------------------------------
# The OneDrive case: read-only folders are removed and the rebuild works
# ---------------------------------------------------------------------------
@WINDOWS
@KINDS
def test_a_read_only_working_folder_does_not_stop_the_rebuild(tmp_path, collapse, kind):
    d = _first_build(tmp_path, kind, collapse)
    (d / "left_by_the_first_build.txt").write_text("old", encoding="utf-8")
    folders = [d] + [p for p in d.rglob("*") if p.is_dir()]
    for f in folders:                       # as OneDrive marks the folders it syncs
        os.chmod(f, stat.S_IREAD)
    assert all(os.stat(f).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY for f in folders)

    out = _build(tmp_path, kind)

    assert out.read_bytes() == SECOND
    assert d.is_dir() and not (d / "left_by_the_first_build.txt").exists()


# ---------------------------------------------------------------------------
# A file held open inside the working folder
# ---------------------------------------------------------------------------
@WINDOWS
@KINDS
def test_a_held_file_stops_the_rebuild_with_the_path_and_what_to_do(
        tmp_path, collapse, monkeypatch, clock, kind):
    monkeypatch.setattr(wf, "WAIT_S", 0.3)
    clock(wf)
    d = _first_build(tmp_path, kind, collapse)
    before = _snapshot(tmp_path, kind)
    held = sorted(d.rglob("*.n"))[0]
    with open(held, "rb"):                  # no FILE_SHARE_DELETE: Windows refuses the delete
        with pytest.raises(wf.WorkingFolderLocked) as exc:
            _build(tmp_path, kind)
    msg = str(exc.value)
    assert str(d) in msg and str(held.relative_to(d)) in msg, msg
    assert "still refused after 0.3 s" in msg and "OneDrive" in msg, msg
    assert "output_dir outside the synced folder" in msg, msg
    assert f"The previous 'p.{kind}' was not touched" in msg, msg
    assert "[WinError" not in msg, "a bare Windows error must not be the answer"
    assert _snapshot(tmp_path, kind) == before, "the first build must be left as it was"


@WINDOWS
@KINDS
def test_a_brief_hold_is_waited_out(tmp_path, collapse, clock, kind):
    d = _first_build(tmp_path, kind, collapse)
    fh = open(sorted(d.rglob("*.n"))[0], "rb")
    clock(wf).after(0.3, fh.close)          # a sync tool letting go after a moment
    try:
        out = _build(tmp_path, kind)
    finally:
        fh.close()
    assert out.read_bytes() == SECOND


# ---------------------------------------------------------------------------
# Every platform: the retry, the give-up, and the first build kept
# ---------------------------------------------------------------------------
def _refuse(monkeypatch, times):
    """Make the removal refuse `times` times (every time for None)."""
    real, calls = wf._remove, []

    def remove(path):
        calls.append(path)
        if times is None or len(calls) <= times:
            raise PermissionError(errno.EACCES, "Permission denied", str(Path(path) / "perform"))
        real(path)

    monkeypatch.setattr(wf, "_remove", remove)
    return calls


@KINDS
def test_a_refusal_is_tried_again(tmp_path, collapse, monkeypatch, clock, kind):
    clock(wf)
    d = _first_build(tmp_path, kind, collapse)
    calls = _refuse(monkeypatch, times=2)
    assert _build(tmp_path, kind).read_bytes() == SECOND
    assert calls[:3] == [d, d, d], "the folder is tried three times before it goes"


@KINDS
def test_a_failed_second_build_leaves_the_first_build_intact(
        tmp_path, collapse, monkeypatch, clock, kind):
    monkeypatch.setattr(wf, "WAIT_S", 0.2)
    clock(wf)
    d = _first_build(tmp_path, kind, collapse)
    before = _snapshot(tmp_path, kind)
    _refuse(monkeypatch, times=None)
    with pytest.raises(wf.WorkingFolderLocked) as exc:
        _build(tmp_path, kind)
    msg = str(exc.value)
    assert f"'{d}'" in msg and "'perform' inside it still refused" in msg, msg
    assert _snapshot(tmp_path, kind) == before
    assert d.is_dir(), "no new working folder may be made in place of a refused one"


def test_a_missing_working_folder_is_nothing_to_remove(tmp_path):
    wf.clear(tmp_path / "never_built.toe.dir", "never_built.toe")
    wf.clear(tmp_path / "never_built.toe.toc", "never_built.toe")
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Ticket 178: the folder of a file is made when there is none, and not asked for before.
# ---------------------------------------------------------------------------
NESTED = {"operators": [
    {"name": "a", "type": "null", "family": "TOP"},
    {"name": "outer", "type": "base", "family": "COMP", "operators": [
        {"name": "b", "type": "null", "family": "TOP"},
        {"name": "inner", "type": "base", "family": "COMP", "operators": [
            {"name": "t", "type": "text", "family": "DAT", "content": "one line"},
            {"name": "r", "type": "table", "family": "DAT", "rows": [["a", "b"]]}]}]}]}


def _builder(out_dir, kind):
    return (bridge.ToeBuilderBridge(Path(out_dir), verbose=False) if kind == "toe"
            else tb.ToxBuilder(str(out_dir), verbose=False))


@KINDS
def test_a_build_asks_for_each_folder_once(tmp_path, collapse, monkeypatch, kind):
    """Before each of its files a build asked for the file's folder: half of its disk calls."""
    asked, real = [], os.mkdir
    monkeypatch.setattr(os, "mkdir", lambda path, *a, **k: (asked.append(Path(path)),
                                                            real(path, *a, **k))[1])
    b = _builder(tmp_path, kind)
    assert (b.build_from_design if kind == "toe" else b.build_tox)(NESTED, "p")
    monkeypatch.undo()
    work = tmp_path / f"p.{kind}.dir"
    made = [d for d in work.rglob("*") if d.is_dir()]
    files = [f for f in work.rglob("*") if f.is_file()]
    assert len(made) >= 3 and len(files) > 3 * len(made)      # the count below says something
    twice = sorted({p.relative_to(tmp_path).as_posix() for p in asked if asked.count(p) > 1})
    assert twice == []


@KINDS
def test_a_file_without_a_folder_gets_one(tmp_path, kind):
    b = _builder(tmp_path, kind)
    b.project_dir, b.toc_entries, b._placed = tmp_path / "p.dir", [], {}
    b._write_file("one/two/n.n", "TOP:null\nend\n")
    b._write_binary_text("three/t.text", "x")
    b._write_binary_table("four/r.table", [["a"]])
    assert b.toc_entries == ["one/two/n.n", "three/t.text", "four/r.table"]
    assert all((b.project_dir / rel).is_file() for rel in b.toc_entries)
    assert (b.project_dir / "one/two/n.n").read_bytes() == b"TOP:null\nend\n"
