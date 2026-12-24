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
    assert "has unsaved work that is not in it" in data["message"]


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
