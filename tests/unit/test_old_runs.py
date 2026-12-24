"""pytest deletes the temp folders of old runs, four at a time (tests/old_runs.py, ticket 178)."""
from __future__ import annotations

import os
import threading
from types import SimpleNamespace

import pytest
from _pytest import pathlib as own

import old_runs


@pytest.fixture
def runs(tmp_path):
    """The folders of six runs, 1 to 6, each with four tests; 2 has a lock. ``runs.end()`` is
    the end of the sixth."""
    root = tmp_path / "pytest-of-somebody"
    for run in range(1, 7):
        for test in "abcd":
            folder = root / f"pytest-{run}" / test
            folder.mkdir(parents=True)
            (folder / "file").write_text("x")
    (root / "pytest-2" / ".lock").write_text("1")
    os.utime(root / "pytest-2" / ".lock", (1, 1))       # an old lock is a lock too
    factory = SimpleNamespace(_basetemp=root / "pytest-6", _given_basetemp=None,
                              _retention_count=3)
    config = SimpleNamespace(_tmp_path_factory=factory)
    return SimpleNamespace(root=root, factory=factory,
                           end=lambda: old_runs.pytest_unconfigure(config),
                           left=lambda: sorted(p.name for p in root.iterdir()))


def test_all_but_the_last_three_go_and_none_with_a_lock(runs):
    (runs.root / "pytest-1" / "a" / "file").chmod(0o444)       # may only be read
    runs.end()
    assert runs.left() == ["pytest-2", "pytest-4", "pytest-5", "pytest-6"]
    assert len(list(runs.root.rglob("file"))) == 16


def test_four_test_folders_go_at_the_same_time(runs, monkeypatch):
    four, met = threading.Barrier(4, timeout=60), []

    def delete(folder, ignore_errors):
        if folder.name != ".lock":
            four.wait()                         # comes back when four are here at once
            met.append(folder.name)
    monkeypatch.setattr(old_runs, "shutil", SimpleNamespace(rmtree=delete))
    runs.end()
    assert sorted(met) == sorted("abcd" * 2)    # of the runs 1 and 3


def _fault(*_a, **_k):
    raise RuntimeError("can't start new thread")


def test_without_threads_pytest_s_own_function_does_it_all(runs, monkeypatch):
    monkeypatch.setattr(old_runs, "ThreadPoolExecutor", _fault)
    runs.end()
    assert runs.left() == ["pytest-2", "pytest-4", "pytest-5", "pytest-6"]


def test_a_fault_does_not_change_the_result_of_the_run(runs, monkeypatch):
    monkeypatch.setattr(own, "cleanup_numbered_dir", _fault)
    delete = own.rm_rf
    runs.end()
    assert own.rm_rf is delete and len(runs.left()) == 6


def test_what_a_link_points_at_stays(runs, tmp_path):
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "data").write_text("x")
    link = runs.root / "pytest-1" / "link"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(kept), str(link))
    else:
        link.symlink_to(kept)
    runs.end()
    assert "pytest-1" not in runs.left()
    assert (kept / "data").read_text() == "x"


def test_pytest_still_has_what_is_read_here(runs, request, tmp_path_factory):
    assert request.config._tmp_path_factory is tmp_path_factory
    assert set(vars(runs.factory)) <= set(vars(tmp_path_factory))


def test_a_folder_named_on_the_command_line_has_no_old_runs(runs):
    runs.factory._given_basetemp = runs.root / "pytest-6"
    runs.end()
    assert len(runs.left()) == 6
