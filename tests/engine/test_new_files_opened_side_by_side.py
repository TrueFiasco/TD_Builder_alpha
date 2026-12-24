"""Ticket 178: a build opens its new files side by side before they are read one by one.

On Windows the first program to open a new file waits until the virus scanner has looked at
it. The build's own check and toecollapse read the files one after another, and waited for
each. Where nobody makes them wait, the threads would only cost time.

KB-free: an empty design builds without the KB, and toecollapse is faked.
"""
import itertools
import sys
import threading
import time
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import stand_in_tools  # noqa: E402
from meta_agentic.execution import packing  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution import tox_builder as tb  # noqa: E402
from meta_agentic.execution import working_folder as wf  # noqa: E402


@pytest.fixture
def opened(monkeypatch):
    """The files opened ahead, in order, with a scanner that looks at each for 2 ms. The
    second and the third wait for each other: opened one after another, the second would wait
    in vain."""
    files, count, both, real = [], itertools.count(), threading.Barrier(2, timeout=60), wf._open

    def _open(path):
        if next(count) in (1, 2):
            both.wait()
        time.sleep(2 * wf.SCANNED_S)
        real(path)
        files.append(Path(path))

    monkeypatch.setattr(wf, "_open", _open)
    return files


@pytest.mark.parametrize("kind", ["toe", "tox"])
def test_the_files_are_opened_side_by_side_before_the_check_and_the_packing(
        tmp_path, monkeypatch, opened, kind):
    tools = stand_in_tools.install(monkeypatch)
    when = {}

    def note(what, real):
        def call(*args, **kwargs):
            when.setdefault(what, list(opened))
            return real(*args, **kwargs)
        return call

    monkeypatch.setattr(bridge._PARTS, "missing", note("check", bridge._PARTS.missing))
    monkeypatch.setattr(packing.subprocess, "run", note("packing", packing.subprocess.run))

    builder = (bridge.ToeBuilderBridge if kind == "toe" else tb.ToxBuilder)(tmp_path, verbose=False)
    build = builder.build_from_design if kind == "toe" else builder.build_tox
    assert build({"operators": []}, "p") == tmp_path / f"p.{kind}"

    written = sorted(p for p in (tmp_path / f"p.{kind}.dir").rglob("*") if p.is_file())
    assert len(written) > 2
    # A build writes and checks its files in p.<kind>.new, which becomes p.<kind>.dir (271).
    assert sorted(tmp_path / f"p.{kind}.dir" / p.relative_to(tmp_path / f"p.{kind}.new")
                  for p in when["check"]) == written
    assert set(when["packing"][len(written):]) == set(written)     # what changed since is new
    assert tools.calls


def test_nothing_more_is_opened_where_no_scanner_makes_us_wait(tmp_path, monkeypatch):
    now, by = iter(range(100)), []
    monkeypatch.setattr(wf, "time", types.SimpleNamespace(
        perf_counter=lambda: next(now) * wf.SCANNED_S / 2))
    monkeypatch.setattr(wf, "_open", lambda path: by.append(threading.current_thread()))
    wf.open_ahead(tmp_path, [f"{n}.n" for n in range(20)])
    assert by == [threading.current_thread()] * 3


def test_a_file_that_cannot_be_opened_is_left_to_its_reader(tmp_path, opened):
    """It is the reader who knows what a missing file means, and says so."""
    (tmp_path / "there.n").write_text("COMP:base\n", encoding="utf-8")
    (tmp_path / "folder.n").mkdir()
    wf.open_ahead(tmp_path, ["there.n", "gone.n", "folder.n", "no\0name.n"])
    assert sorted(p.name for p in opened) == ["folder.n", "gone.n", "no\0name.n", "there.n"]


def test_the_files_of_a_checksum_are_read_side_by_side(tmp_path, monkeypatch):
    """Ticket 271: a build into the same folder again reads the old unpacked project whole,
    to know that it is its own. Read one after another, the first file would wait in vain."""
    for n in range(4):
        (tmp_path / f"{n}.n").write_text("COMP:base\n", encoding="utf-8")
    alone, both, real = wf.digest(tmp_path), threading.Barrier(2, timeout=20), wf._file_digest

    def _file_digest(path):
        both.wait()
        return real(path)

    monkeypatch.setattr(wf, "_file_digest", _file_digest)
    assert wf.digest(tmp_path) == alone
