"""The copies of a project file: what they hold, and how long they stay (ticket 201).

* F11: a checkpoint copies the last SAVED file. Its answer says how many edits made with
  the tools since that save are not in the copy.
* F17: a restore copy that failed is tried again at the next edit.
* F16: restore copies older than 30 days are removed, and only those the component made.
* F18: a folder that cannot be written is found out before TouchDesigner is asked to save.

Files in a temporary folder only; ``td`` is a stand-in.
"""
from __future__ import annotations

import os
import time
import types
from pathlib import Path
from unittest import mock

import pytest
from live_fakes import MODULES_DIR, load_webserver_module

DAY = 24 * 3600


@pytest.fixture
def api(monkeypatch, tmp_path):
    """The service module, with a project saved as ``show/show.3.toe``; copies go to
    ``copies`` in the same temporary folder."""
    folder = tmp_path / "show"
    folder.mkdir()
    (folder / "show.3.toe").write_bytes(b"saved")
    td = mock.MagicMock(name="td")
    td.project = types.SimpleNamespace(folder=str(folder), name="show.3.toe", modified=[])
    td.parent = lambda: None
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "copies"))
    return load_webserver_module(os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
                                 "api_project_copies", monkeypatch, td)


@pytest.fixture
def service(api):
    return api.TouchDesignerApiService()


def _save(api, data=b"saved again"):
    """What Ctrl+S does to the file, at a time of its own."""
    path = os.path.join(api.td.project.folder, api.td.project.name)
    with open(path, "wb") as f:
        f.write(data)
    later = os.path.getmtime(path) + 5
    os.utime(path, (later, later))


# ---- F11: a checkpoint -------------------------------------------------------------

def test_a_checkpoint_says_how_many_edits_are_not_in_it(api, service):
    for _ in range(3):
        service._record_mutation("create_td_node", "/project1/a")
    data = service.save_project()["data"]
    assert data["edits_not_in_copy"] == 3
    assert "3 edits made with these tools since that save are not in it" in data["message"]
    assert 'mode="increment"' in data["message"]
    kept = service.get_mutation_status()["data"]["last_snapshot"]
    assert kept["edits_not_in_copy"] == 3, "a later reader is told too"


def test_edits_the_user_has_saved_are_in_it(api, service):
    service._record_mutation("create_td_node", "/project1/a")
    _save(api)
    data = service.save_project()["data"]
    assert data["edits_not_in_copy"] == 0 and "not in it" not in data["message"]
    service._record_mutation("create_td_node", "/project1/b")
    data = service.save_project()["data"]
    assert data["edits_not_in_copy"] == 1
    assert "1 edit made with these tools since that save is not in it" in data["message"]


def test_a_second_checkpoint_of_the_same_file_misses_the_same_edits(service):
    service._record_mutation("create_td_node", "/project1/a")
    service.save_project()
    assert service.save_project()["data"]["edits_not_in_copy"] == 1


def test_an_edit_that_failed_halfway_counts(service):
    service._record_failed_mutation("execute_python_script", "script")
    assert service.save_project()["data"]["edits_not_in_copy"] == 1


def test_edits_by_hand_are_said_without_a_number(api, service):
    api.td.project.modified = ["/project1/a"]
    data = service.save_project()["data"]
    assert data["edits_not_in_copy"] == 0
    assert "What was changed by hand since that save, if anything, is not in it" in data["message"]


def test_a_component_made_by_hand_since_a_save_is_unsaved_work(api, service):
    """The list holds many names in a project nobody touched: what is new in it counts."""
    api.td.project.modified = ["/", "/project1"]
    api.td.ui.undo = types.SimpleNamespace(undoStack=[], globalState=True)
    service._remember_saved()
    assert "not in it" not in service.save_project()["data"]["message"]
    api.td.project.modified = ["/", "/project1", "/project1/a"]
    assert "has unsaved work that is not in it" in service.save_project()["data"]["message"]


def test_the_client_shows_it(live_server, monkeypatch):
    live = live_server.td_live_client
    base = {"saved": True, "captured": "last_saved", "path": "/b/x.toe", "source_path": "/x.toe",
            "source_mtime": "2026-12-24T10:00:00+00:00", "rebound": False, "mutation_seq": 7}

    def answer(**more):
        [block] = live._answer_save_td_project({"data": {**base, **more}}, {}, {})
        return block.text
    said = answer(edits_not_in_copy=3, not_in_copy="3 edits since that save are not in it.")
    assert "- **Not in it**: 3 edits since that save are not in it.\n" in said
    assert "Not in it" not in answer(edits_not_in_copy=0)
    assert "Not in it" not in answer(), "an older component does not say"


# ---- F17: a copy that failed -------------------------------------------------------

@pytest.fixture
def clock(api, monkeypatch):
    """``clock[0]``: what the service reads as ``time.monotonic()``; the rest of ``time`` is
    the real one. With the real clock a copy that fails takes long on a loaded computer."""
    now = [100.0]

    class Time:
        monotonic = staticmethod(lambda: now[0])

        def __getattr__(self, name):
            return getattr(time, name)
    monkeypatch.setattr(api, "time", Time())
    return now


def _copies(tmp_path):
    return sorted(p.name for p in (tmp_path / "copies").glob("*"))


def test_a_copy_that_failed_is_tried_again_at_the_next_edit(
        api, service, tmp_path, monkeypatch, clock):
    real, broken = api.shutil.copyfile, [True]

    def copyfile(src, dst):
        if broken[0]:
            raise PermissionError(13, "Permission denied")
        return real(src, dst)
    monkeypatch.setattr(api.shutil, "copyfile", copyfile)
    service._ensure_restore_point_tracked()
    assert service._restore_point_triple()["status"] == "unavailable"
    service._record_mutation("create_td_node", "/project1/a")
    service._record_mutation("create_td_node", "/project1/b")
    broken[0] = False
    service._ensure_restore_point_tracked()
    now = service._restore_point_extended()
    assert now["status"] == "ok" and len(_copies(tmp_path)) == 1
    assert now["at_seq"] == 2, "it is a copy from after two edits, not from before the first"
    service._ensure_restore_point_tracked()
    assert service._restore_point_extended()["at_seq"] == 2, "one that landed is made once"


def test_a_copy_that_fails_slowly_does_not_slow_every_edit(api, service, monkeypatch, clock):
    """A full disk is found out after most of a big project has been written."""
    tries = []

    def copyfile(src, dst):
        tries.append(clock[0])
        clock[0] += 3.0
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(api.shutil, "copyfile", copyfile)
    for _ in range(5):
        service._ensure_restore_point_tracked()
        clock[0] += 1.0
    assert len(tries) == 1
    clock[0] += 60.0
    service._ensure_restore_point_tracked()
    assert len(tries) == 2


# ---- F16: old copies ---------------------------------------------------------------

def _aged(folder, name, days):
    folder.mkdir(exist_ok=True)
    f = folder / name
    f.write_bytes(b"x")
    then = time.time() - days * DAY
    os.utime(f, (then, then))
    return name


KEY = "0123456789abcdef"


def test_only_old_copies_the_component_made_are_removed(service, tmp_path):
    copies = tmp_path / "copies"
    gone = [_aged(copies, f"show.2.{KEY}.toe", 31), _aged(copies, f"a b.c.{KEY}.toe", 400),
            _aged(copies, f"show.2.{KEY}.toe.tmp", 31)]
    stay = [
        _aged(copies, f"new.{KEY}.toe", 29),
        _aged(copies, f"show.{KEY}.tdbuilder-restore.toe", 90),     # asked for: a checkpoint
        _aged(copies, "show.12.toe", 90),                            # somebody's project
        _aged(copies, f"show.{KEY.upper()}.toe", 90),
        _aged(copies, f"show.{KEY}.tox", 90),
        _aged(copies, "notes.txt", 90)]
    (copies / f"folder.{KEY}.toe").mkdir()
    os.utime(copies / f"folder.{KEY}.toe", (1, 1))
    service._ensure_restore_point_tracked()
    left = _copies(tmp_path)
    assert not set(gone) & set(left)
    assert set(stay) <= set(left) and f"folder.{KEY}.toe" in left
    assert len(left) == len(stay) + 2, "and the copy just made"


def test_nothing_is_removed_when_the_new_copy_failed(api, service, tmp_path, monkeypatch):
    """The old one is all there is then."""
    old = _aged(tmp_path / "copies", f"show.2.{KEY}.toe", 90)
    monkeypatch.setattr(api.shutil, "copyfile", mock.Mock(side_effect=OSError(28, "full")))
    service._ensure_restore_point_tracked()
    assert _copies(tmp_path) == [old]


def test_a_copy_that_cannot_be_removed_stops_nothing(api, service, tmp_path, monkeypatch):
    old = _aged(tmp_path / "copies", f"show.2.{KEY}.toe", 90)
    monkeypatch.setattr(api.os, "remove", mock.Mock(side_effect=PermissionError(13, "in use")))
    service._ensure_restore_point_tracked()
    assert service._restore_point_triple()["status"] == "ok" and old in _copies(tmp_path)


# ---- F18: a folder that cannot be written ------------------------------------------

def test_a_folder_that_cannot_be_written_is_found_out_before_the_save(api, service, monkeypatch):
    saves = []
    api.td.project.save = lambda *a, **k: saves.append(a)
    folder, real = api.td.project.folder, os.open

    def refuse(path, flags, *more, **named):
        if os.path.dirname(os.fspath(path)) == folder:
            raise PermissionError(13, "Permission denied", path)
        return real(path, flags, *more, **named)
    monkeypatch.setattr(os, "open", refuse)
    r = service.save_project("increment")
    assert r["success"] is False and saves == []
    assert folder in r["error"] and "Permission denied" in r["error"]
    assert "Nothing was saved" in r["error"]


def test_the_check_uses_one_name_and_a_file_left_behind_stops_nothing(api, tmp_path, monkeypatch):
    """One name, so that a TouchDesigner that ends in the middle leaves one file at most; the
    next check takes it away and does not read it as a folder that cannot be written."""
    folder, made, real = tmp_path / "project", [], os.open
    folder.mkdir()

    def note(path, *more, **named):
        made.append(os.fspath(path))
        return real(path, *more, **named)
    monkeypatch.setattr(os, "open", note)
    assert [api._cannot_write_in(str(folder)) for _ in range(3)] == ["", "", ""]
    [name] = set(made)
    Path(name).write_bytes(b"")
    assert api._cannot_write_in(str(folder)) == "" and os.listdir(folder) == []


def test_a_file_left_behind_in_a_folder_now_closed_is_no_yes(api, tmp_path, monkeypatch):
    monkeypatch.setattr(os, "open", mock.Mock(side_effect=FileExistsError(17, "File exists")))
    monkeypatch.setattr(os, "remove", mock.Mock(side_effect=PermissionError(13, "Permission denied")))
    assert api._cannot_write_in(str(tmp_path)) == "Permission denied"


def test_the_check_leaves_nothing_in_the_folder(api, service):
    def save(path):
        assert os.listdir(api.td.project.folder) == ["show.3.toe"]
        with open(path, "wb") as f:
            f.write(b"new")
        api.td.project.name = os.path.basename(path)
    api.td.project.save = save
    assert service.save_project("increment")["success"] is True
    assert sorted(os.listdir(api.td.project.folder)) == ["show.3.toe", "show.4.toe"]
