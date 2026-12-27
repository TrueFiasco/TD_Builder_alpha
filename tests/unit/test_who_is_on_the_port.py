"""Before a call goes out with the token, the client looks who is on the port (ticket 321).

On Windows, when TouchDesigner is on this computer, every program that listens on the port has to
run under the account of this client. On every system the first call of a process, and the first
one after the connection was refused, asks the open route without the token: what answers has to
be the webserver component. ``MCP/live_client/port_check.py``.

The same look lets ``get_td_info`` say, before anything is edited, that a second TouchDesigner
listens on the port, and which project answers (ticket 318).

The calls go through ``call_live_tool``; httpx's MockTransport stands in for the port, and Windows
for itself by ``_Windows`` below. The last test asks the real Windows about this test's own port.
"""
from __future__ import annotations

import asyncio
import functools
import importlib.util
import os
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "td_live_client_port_check_test", REPO / "MCP" / "live_client" / "td_live_client.py")
live = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = live
_spec.loader.exec_module(live)
port_check, probe = live.port_check, live.td_stall_probe

_REAL_ASYNC_CLIENT = httpx.AsyncClient
_REAL_SYSTEM = probe._WinApi if sys.platform == "win32" else None
TOKEN = "made-up-token-for-this-test"
OPEN = "/api/td/server/td"
NODES = {"nodes": [], "totalCount": 0, "returnedCount": 0, "truncated": False}


class _Windows:
    """Windows' answers about the port: {pid: (program, runs under this account)}. True, False,
    or None when the account cannot be read. ``programs=None``: Windows does not say who listens.
    ``whole=False``: it gives only one of its two lists, for IPv4 and for IPv6."""

    def __init__(self, programs, whole=True):
        self.programs, self.whole = programs, whole

    def listening(self, port):
        assert port == 9981
        return (None, False) if self.programs is None else (set(self.programs), self.whole)

    def exe_name(self, pid):
        return self.programs[pid][0]

    def own_account(self, pid):
        return self.programs[pid][1]

    def touchdesigner_pids(self):
        return [pid for pid, (name, _own) in (self.programs or {}).items()
                if probe.is_touchdesigner(name)]


class _Port:
    """What answers on the port. ``sent``: [(method, path, Authorization header or None)]."""

    def __init__(self):
        self.sent = []
        self.answer = self.bridge

    @staticmethod
    def bridge(request):
        data = NODES if request.url.path != OPEN else {
            "server": "TouchDesigner", "version": "099.2025.1", "mcpApiVersion": "1.27.0"}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    def handle(self, request):
        self.sent.append((request.method, request.url.path, request.headers.get("Authorization")))
        return self.answer(request)

    @property
    def tokens(self):
        return [token for _method, _path, token in self.sent if token]


@pytest.fixture()
def port(monkeypatch):
    there = _Port()
    monkeypatch.setenv("TD_API_TOKEN", TOKEN)
    monkeypatch.setenv("TD_LIVE_ERROR_CHECK", "0")
    monkeypatch.delenv(port_check.ANY_ACCOUNT_ENV, raising=False)
    monkeypatch.setattr(live, "TD_API_URL", "http://127.0.0.1:9981")
    monkeypatch.setattr(port_check, "_ANSWERED", {})        # a new process
    monkeypatch.setattr(httpx, "AsyncClient", functools.partial(
        _REAL_ASYNC_CLIENT, transport=httpx.MockTransport(there.handle)))
    return there


@pytest.fixture()
def windows(monkeypatch):
    def says(programs, whole=True):
        monkeypatch.setattr(probe, "_system", lambda: _Windows(programs, whole))
    return says


def call(tool="get_td_nodes", arguments={"parent_path": "/"}):
    content = asyncio.run(live.call_live_tool(tool, dict(arguments)))
    return isinstance(content, live.LiveFailure), "\n".join(block.text for block in content)


SCRIPT = ("execute_python_script", {"script": "print(1)"})


# --------------------------------------------------------------------------
# Which programs listen on the port (Windows)
# --------------------------------------------------------------------------

@pytest.mark.parametrize("own", [False, None], ids=["another account", "an account not to be read"])
@pytest.mark.parametrize("beside", [True, False], ids=["beside TouchDesigner", "alone"])
def test_every_program_on_the_port_has_to_run_under_this_account(port, windows, own, beside):
    programs = {4242: ("other.exe", own)}
    if beside:
        programs[77] = ("TouchDesigner.exe", True)
    windows(programs)
    for ask in (("get_td_nodes", {"parent_path": "/"}), SCRIPT, ("get_td_info", {})):
        failed, said = call(*ask)
        assert failed and port.sent == [], ask
        assert "9981" in said and "other.exe" in said and "not sent" in said.lower()
        assert "TouchDesigner.exe" not in said and "may still" not in said
        assert "another Port" in said and "TD_API_URL" in said and port_check.ANY_ACCOUNT_ENV in said
        assert "started as administrator" in said


def test_a_program_whose_account_windows_does_not_tell_counts_as_another(port, windows):
    windows({4: (None, None)})
    failed, said = call()
    assert failed and port.sent == [] and "9981" in said and "None" not in said


def test_two_touchdesigners_of_this_account_are_fine(port, windows):
    windows({77: ("TouchDesigner.exe", True), 78: ("TouchDesigner.exe", True)})
    failed, said = call()
    assert not failed, said
    assert port.tokens == [f"Bearer {TOKEN}"]


def test_a_program_that_is_meant_to_be_there_can_be_allowed(port, windows, monkeypatch):
    """TouchDesigner under another account, or a port that Windows itself forwards."""
    windows({4242: ("svchost.exe", False)})
    monkeypatch.setenv(port_check.ANY_ACCOUNT_ENV, "1")
    failed, said = call()
    assert not failed, said
    monkeypatch.setenv(port_check.ANY_ACCOUNT_ENV, "0")
    assert call()[0] is True


def test_the_look_is_taken_before_every_call(port, windows):
    windows({77: ("TouchDesigner.exe", True)})
    assert call()[0] is False
    windows({77: ("TouchDesigner.exe", True), 4242: ("other.exe", False)})
    before = len(port.sent)
    assert call()[0] is True and len(port.sent) == before


@pytest.mark.parametrize("host", [
    "localhost", "LOCALHOST", "localhost.", "127.0.0.1", "127.0.0.2", "127.1", "2130706433",
    "0x7f.1", "[::1]", "[::ffff:127.0.0.1]", "0.0.0.0", "[::]", "this-computer", "This-Computer."])
def test_every_name_of_this_computer_is_looked_at(port, windows, monkeypatch, host):
    monkeypatch.setattr(socket, "gethostname", lambda: "This-Computer")
    windows({4242: ("other.exe", False)})
    monkeypatch.setattr(live, "TD_API_URL", f"http://{host}:9981")
    failed, said = call()
    assert failed and port.sent == [] and "other.exe" in said


@pytest.mark.parametrize("host", ["td.example", "192.0.2.7", "[2001:db8::7]", "127.0.0.1.example"])
def test_another_address_is_not_looked_at_and_get_td_info_says_so(port, windows, monkeypatch, host):
    windows({4242: ("other.exe", False)})
    monkeypatch.setattr(live, "TD_API_URL", f"http://{host}:9981")
    failed, said = call("get_td_info", {})
    assert not failed
    assert f"| Port check | not done: {host.strip('[]')} is not known as this computer" in said


def test_when_windows_gives_one_list_of_two_get_td_info_says_so(port, windows):
    windows({77: ("TouchDesigner.exe", True)}, whole=False)
    failed, said = call("get_td_info", {})
    assert not failed and "| Port check | not done: Windows did not say which programs" in said
    windows({77: ("TouchDesigner.exe", True), 4242: ("other.exe", False)}, whole=False)
    failed, said = call()
    assert failed and "other.exe" in said               # what it does say still counts


@pytest.mark.parametrize("fails", [False, True], ids=["no answer", "the look fails"])
def test_when_windows_does_not_say_who_listens_get_td_info_says_so(port, windows, monkeypatch, fails):
    windows(None)
    if fails:
        def broken(self, port):
            raise OSError("no such call in this Windows")
        monkeypatch.setattr(_Windows, "listening", broken)
    failed, said = call("get_td_info", {})
    assert not failed and "| Port check | not done: Windows did not say which programs" in said
    monkeypatch.setattr(_Windows, "listening", lambda self, port: ({77}, True))
    windows({77: ("TouchDesigner.exe", True)})
    assert "Port check" not in call("get_td_info", {})[1]


# --------------------------------------------------------------------------
# What answers on the port (every system)
# --------------------------------------------------------------------------

def test_the_open_route_is_asked_once_and_without_the_token(port):
    for _ in range(3):
        assert call()[0] is False
    assert port.sent == [("GET", OPEN, None)] + [("GET", "/api/nodes", f"Bearer {TOKEN}")] * 3


def _html(code, body="<html>nothing here</html>"):
    return lambda request: httpx.Response(code, text=body)


OTHERS = {
    "404 to everything": _html(404), "a page": _html(200), "an error page": _html(500),
    "a redirect": lambda request: httpx.Response(302, headers={"Location": "http://127.0.0.1:1/"}),
    "JSON of its own": lambda request: httpx.Response(200, json={"status": "ok"}),
    "a JSON list": lambda request: httpx.Response(200, json=["success"]),
}


@pytest.mark.parametrize("answer", OTHERS.values(), ids=OTHERS)
def test_what_answers_has_to_be_the_component(port, windows, answer):
    windows({4242: ("devserver.exe", True)})
    port.answer = answer
    for ask in (("get_td_nodes", {"parent_path": "/"}), SCRIPT, ("get_td_info", {})):
        failed, said = call(*ask)
        assert failed and port.tokens == [], said
        assert "devserver.exe" in said and "9981" in said and "not sent" in said
        assert "modules" not in said and "may still" not in said
    assert {(method, path) for method, path, _ in port.sent} == {("GET", OPEN)}


@pytest.mark.parametrize("answer", OTHERS.values(), ids=OTHERS)
def test_what_answers_has_to_be_the_component_on_every_system(port, answer):
    port.answer = answer
    failed, said = call()
    assert failed and port.tokens == [] and "not sent" in said, said


def test_the_error_check_before_an_edit_does_not_hide_it(port, windows, monkeypatch):
    monkeypatch.setenv("TD_LIVE_ERROR_CHECK", "1")
    windows({4242: ("devserver.exe", True)})
    port.answer = _html(404)
    failed, said = call(*SCRIPT)
    assert failed and port.tokens == [] and "devserver.exe" in said


def test_a_plain_401_names_cooking(port):
    """2025.32820 was seen to answer so while cooking was switched off. 2025.33070 and 2025.33550
    give no answer then, so with cooking on it is not the component that answers."""
    port.answer = _html(401, "")
    failed, said = call()
    assert failed and port.tokens == []
    assert "401" in said and "cooking" in said and "not sent" in said
    assert "2025.32820" in said and "another Port" in said


@pytest.mark.parametrize("code, error", [
    (503, "TD Builder webserver failed to load: SyntaxError: invalid syntax"),
    (403, "Forbidden: this TouchDesigner is locked to its own machine")])
def test_what_the_component_itself_refuses_is_shown_as_it_is(port, code, error):
    port.answer = lambda request: httpx.Response(
        code, json={"success": False, "data": None, "error": error, "errorCategory": "EXTERNAL"})
    failed, said = call()
    assert failed and port.tokens == [] and str(code) in said and error in said


def test_an_older_component_that_found_no_modules_is_still_told_so(port, windows):
    windows({77: ("TouchDesigner.exe", True)})
    port.answer = _html(404)
    failed, said = call()
    assert failed and port.tokens == []
    assert "Python modules were not found" in said


@pytest.mark.parametrize("data", [{"server": "TouchDesigner", "version": "099.2025.1"}, None])
def test_an_older_component_counts_as_the_component(port, data):
    """One from before the version was sent, and one whose open route fails."""
    port.answer = lambda request: httpx.Response(200, json=(
        {"success": bool(data), "data": data} if request.url.path == OPEN
        else {"success": True, "data": NODES}))
    assert call()[0] is False and port.tokens == [f"Bearer {TOKEN}"]


@pytest.mark.parametrize("error, words", [
    (httpx.ConnectError, "TouchDesigner not running"),
    (httpx.ConnectTimeout, "could not open a connection")])
def test_after_a_failed_connection_the_next_call_starts_anew(port, error, words):
    def refused(request):
        raise error("no connection")
    port.answer = refused
    failed, said = call()
    assert failed and words in said
    assert port.sent == [("GET", OPEN, None)]           # one try, as before
    port.answer = port.bridge                           # TouchDesigner is started
    assert call()[0] is False
    port.answer = refused                               # and closed again
    call()
    port.answer = _html(404)                            # not the component's answer
    before = len(port.tokens)
    assert call()[0] is True and len(port.tokens) == before


def test_another_process_on_the_port_is_asked_again(port, windows):
    windows({77: ("TouchDesigner.exe", True)})
    call(), call()
    windows({78: ("TouchDesigner.exe", True)})          # restarted; no call saw it closed
    call()
    assert [path for _m, path, _t in port.sent] == [
        OPEN, "/api/nodes", "/api/nodes", OPEN, "/api/nodes"]


def test_a_component_that_does_not_answer_in_time_got_no_call(port):
    def stuck(request):
        raise httpx.ReadTimeout("")
    port.answer = stuck
    failed, said = call(*SCRIPT)
    assert failed and port.tokens == []
    assert "did not answer in 20 s" in said             # not the script's own 120 s
    assert "The call was not sent" in said and "may still be running" not in said


def test_without_a_token_nothing_is_asked_first(port, monkeypatch):
    """The call goes out at once, and the 401 says what is missing."""
    monkeypatch.setattr(live, "_token_or_fault", lambda: (None, ""))
    assert call()[0] is False
    assert port.sent == [("GET", "/api/nodes", None)]


# --------------------------------------------------------------------------
# TouchDesigner is not alone on its port (ticket 318)
# --------------------------------------------------------------------------

TD = ("TouchDesigner.exe", True)


def info(port, project=None):
    data = {"server": "TouchDesigner", "mcpApiVersion": "1.27.0", "project": project}
    port.answer = lambda request: httpx.Response(200, json={"success": True, "data": data})
    failed, said = call("get_td_info", {})
    assert not failed, said
    return said


def test_with_two_touchdesigners_get_td_info_names_the_project_that_answers(port, windows):
    project = {"folder": "D:/work/show", "name": "show.12.toe"}
    windows({7: TD})
    alone = info(port, project)
    assert "9981" not in alone
    windows({7: TD, 9: TD})
    said = info(port, project)
    assert said.startswith(alone)                       # what it says otherwise stays
    note = said[len(alone):]
    assert "2 TouchDesigners listen on port 9981" in note
    assert "only one gets the calls: the one with `D:/work/show/show.12.toe` open" in note
    assert "TD_API_URL" in note and "Two projects at once" in note and len(note) < 700


@pytest.mark.parametrize("project", [
    {"folder": None, "name": None}, {"withheld": "no token"}, None],
    ids=["never saved", "withheld", "an older component"])
def test_a_project_without_a_name_is_the_one_that_gave_the_answer(port, windows, project):
    windows({7: TD, 9: TD})
    assert "the one that gave this answer" in info(port, project)


@pytest.mark.parametrize("others, said", [
    ([("python.exe", True)], "python.exe listens on port 9981 too"),
    ([("a.exe", True), ("b.exe", True)], "a.exe and b.exe listen on port 9981 too"),
    ([(None, True)], "a program that Windows does not name listens on port 9981 too"),
])
def test_another_program_beside_touchdesigner_is_named(port, windows, others, said):
    windows(dict(enumerate([*others, TD])))
    answer = info(port)
    assert said in answer and "TouchDesigners" not in answer


def test_what_is_said_of_the_port_never_disagrees(port, windows):
    """Windows gives one list of its two, and two TouchDesigners are in it: "Windows did not say
    which programs listen on the port" beside "2 TouchDesigners listen" would be one too many."""
    windows({7: TD, 9: TD}, whole=False)
    said = info(port)
    assert "2 TouchDesigners listen on port 9981" in said
    assert "Windows did not name every program on the port" in said and "Port check" not in said


def test_the_port_is_looked_at_once_for_an_answer(port, windows, monkeypatch):
    windows({7: TD, 9: TD})
    looks, look = [], probe.who_listens
    monkeypatch.setattr(probe, "who_listens", lambda url: looks.append(url) or look(url))
    assert "2 TouchDesigners" in info(port) and len(looks) == 1


@pytest.mark.parametrize("url", ["http://192.0.2.7:9981", "http://td.example:9981"])
def test_nothing_is_said_of_two_on_another_computer(port, windows, monkeypatch, url):
    windows({7: TD, 9: TD})
    monkeypatch.setattr(live, "TD_API_URL", url)
    assert "TouchDesigners" not in info(port)


# --------------------------------------------------------------------------
# The real Windows
# --------------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_names_two_programs_on_one_port_number():
    """This program on 127.0.0.1 and another one on ::1: two owners of one port number."""
    system = _REAL_SYSTEM()
    with socket.create_server(("127.0.0.1", 0)) as mine:
        number = mine.getsockname()[1]
        url = f"http://127.0.0.1:{number}"
        other = subprocess.Popen(
            [sys.executable, "-c",
             "import socket, sys\n"
             f"s = socket.create_server(('::1', {number}), family=socket.AF_INET6)\n"
             "print('ready', flush=True)\nsys.stdin.read()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            if other.stdout.readline().strip() != "ready":
                pytest.skip("this computer has no ::1")
            assert len(probe.who_listens(url, system=system).names) == 2
        finally:
            other.communicate("", timeout=20)
        assert len(probe.who_listens(url, system=system).names) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_knows_this_tests_own_port_and_tells_another_account_apart():
    system = _REAL_SYSTEM()
    assert system.own_account(os.getpid()) is True
    assert system.own_account(4) is not True            # Windows' own "System"
    with socket.create_server(("127.0.0.1", 0)) as server:
        number = server.getsockname()[1]
        found = probe.who_listens(f"http://127.0.0.1:{number}", system=system)
    assert found.pids == {os.getpid()} and found.strangers == []
