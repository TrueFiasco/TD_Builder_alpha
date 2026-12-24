"""Two projects with the component both start on port 9981, without an error, and one of them
gets every call. ``get_td_info`` says so, and which project it is, before anything is edited
(ticket 318).

HERMETIC: made-up answers from Windows, and the recorded-answers harness for TouchDesigner.
One test asks the real Windows about two programs of its own.
"""
from __future__ import annotations

import socket
import subprocess
import sys

import pytest

import live_answers_harness as harness
from live_answer_cases import TD_INFO

live = harness.load_client()
probe = live.td_stall_probe
HERE = "http://127.0.0.1:9981"
TD = "TouchDesigner.exe"


class System:
    """Windows with these programs listening on port 9981: ``{pid: program}``."""

    def __init__(self, programs):
        self.programs = programs

    def listening_pids(self, port):
        return None if self.programs is None else set(self.programs) if port == 9981 else set()

    def exe_name(self, pid):
        return self.programs[pid]


@pytest.mark.parametrize("programs, said", [
    ({}, []),
    ({7: TD}, [TD]),
    ({9: TD, 7: TD}, [TD, TD]),
    ({7: "python.exe", 9: TD}, [TD, "python.exe"]),      # TouchDesigner first
    ({7: TD, 9: None}, [TD, "another program"]),         # Windows does not tell its name
    (None, []),                                          # Windows does not tell who listens
])
def test_the_programs_on_the_port_are_named(programs, said):
    assert probe.listeners(HERE, System(programs)) == said


@pytest.mark.parametrize("url", [
    "http://192.0.2.7:9981", "http://td-machine:9981", "http://127.0.0.1:9982", "nonsense", ""])
def test_nothing_is_said_of_another_computer_or_another_port(url):
    assert probe.listeners(url, System({7: TD, 9: TD})) == []


def test_a_look_that_fails_or_is_not_possible_says_nothing(monkeypatch):
    class Broken(System):
        def exe_name(self, pid):
            raise OSError("made up")
    assert probe.listeners(HERE, Broken({7: TD})) == []
    monkeypatch.setattr(probe, "_system", lambda: None)      # not Windows
    assert probe.listeners(HERE) == []


def info(listeners, **changed):
    outcome = harness.run_case(live, {
        "id": "x", "tool": "get_td_info", "arguments": {},
        "replies": [{"data": {**TD_INFO, **changed}}], "set": {"listeners": listeners}})
    assert outcome["failure"] is False
    return outcome["content"][0]["text"]


def test_two_touchdesigners_are_said_with_the_project_that_answers():
    said = info([TD, TD])
    assert said.startswith(info([TD]))                        # what it says otherwise stays
    note = said[len(info([TD])):]
    assert "2 TouchDesigners listen on port 9981" in note
    assert "only one gets the calls: the one with `D:/work/show/show.12.toe` open" in note
    assert "TD_API_URL" in note and "Two projects at once" in note
    assert len(note) < 650


@pytest.mark.parametrize("project, named", [
    ({"folder": None, "name": None}, "the one that gave this answer"),
    ({"withheld": "no token"}, "the one that gave this answer"),
    (None, "the one that gave this answer"),                 # an older component
])
def test_a_project_without_a_name_is_the_one_that_answers(project, named):
    assert named in info([TD, TD], project=project)


def test_another_program_on_the_port_is_named():
    said = info([TD, "python.exe"])
    assert "`python.exe` listens on port 9981 too" in said and "TouchDesigners" not in said
    assert "`a.exe` and `b.exe` listen on port 9981 too" in info([TD, "a.exe", "b.exe"])


@pytest.mark.parametrize("listeners", [[], [TD], ["python.exe"]])
def test_one_program_or_none_known_changes_nothing(listeners):
    assert "port 9981" not in info(listeners)


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_names_two_programs_on_one_port_number():
    """This program on 127.0.0.1 and another one on ::1: two owners of one port number."""
    windows = probe._WinApi()        # conftest.py keeps every other test away from it
    with socket.create_server(("127.0.0.1", 0)) as mine:
        port = mine.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        other = subprocess.Popen(
            [sys.executable, "-c",
             "import socket, sys\n"
             f"s = socket.create_server(('::1', {port}), family=socket.AF_INET6)\n"
             "print('ready', flush=True)\nsys.stdin.read()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            if other.stdout.readline().strip() != "ready":
                pytest.skip("this computer has no ::1")
            assert len(probe.listeners(url, windows)) == 2
        finally:
            other.communicate("", timeout=20)
        assert len(probe.listeners(url, windows)) == 1
