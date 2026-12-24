"""Ticket 178: TouchDesigner's tools open no terminal window.

toecollapse and toeexpand are console programs. Started by a process without a console, a
server run by pythonw.exe, Windows opens a terminal for each: on a computer in full use that
took 5 and 12 s for a program that takes 0.65 s, with a window in front of the user's work.
A process that has a console, shown or hidden, shares it with the tool; a second one would
double the time of the start (0.55 to 1.05 s there), so then nothing is changed.
"""
import subprocess
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (_REPO_ROOT, Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import bootstrap  # noqa: E402

bootstrap.setup()

import paths  # noqa: E402
import stand_in_tools  # noqa: E402
from core import component_manifest  # noqa: E402
from meta_agentic.execution import packing, tox_builder  # noqa: E402

_ASK = "import sys; sys.path.insert(0, sys.argv[1]); import paths; print(paths.td_tool_flags())"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows opens the terminal")
def test_only_a_process_without_a_console_asks_for_no_window():
    def flags(started_as):
        # The Python itself: the python.exe of a virtual environment starts it as its child.
        done = subprocess.run([sys._base_executable, "-I", "-c", _ASK, str(_REPO_ROOT)],
                              creationflags=started_as, capture_output=True, text=True,
                              timeout=120)
        return done.stdout.strip() or done.stderr

    assert flags(subprocess.DETACHED_PROCESS) == str(subprocess.CREATE_NO_WINDOW)
    assert flags(subprocess.CREATE_NO_WINDOW) == "0"        # it has a console nobody sees


def test_other_systems_have_no_such_flag(monkeypatch):
    monkeypatch.setattr(paths, "os", types.SimpleNamespace(name="posix"))
    assert paths.td_tool_flags() == 0


def test_every_tool_the_server_starts_gets_the_flags(probe, tmp_path, monkeypatch):
    given = []

    def noted(run):
        def call(args, **kwargs):
            given.append((Path(str(args[0])).name, kwargs.get("creationflags")))
            return run(args, **kwargs)
        return call

    def hangs(_args, **_kwargs):
        raise subprocess.TimeoutExpired("toeexpand", 1)

    # A build packs its project and reads it back.
    stand_in_tools.install(monkeypatch)
    monkeypatch.setattr(packing, "td_tool_flags", lambda: 77)
    monkeypatch.setattr(packing.subprocess, "run", noted(packing.subprocess.run))
    assert tox_builder.ToxBuilder(tmp_path, verbose=False).build_tox({"operators": []}, "p")
    assert given == [("toecollapse", 77), ("toeexpand", 77)]

    # The expand tool, and the reading of a component somebody made.
    given.clear()
    monkeypatch.setattr(paths, "td_tool_flags", lambda: 77)
    monkeypatch.setattr(paths, "resolve_td_tool", lambda name: name)
    monkeypatch.setattr(subprocess, "run", noted(hangs))
    probe.call("expand_toe_file", {"toe_path": str(tmp_path / "p.tox")})
    with pytest.raises(component_manifest.ComponentManifestError, match="exceeded"):
        component_manifest.manifest_from_tox(str(tmp_path / "p.tox"))
    assert given == [("toeexpand", 77)] * 2
