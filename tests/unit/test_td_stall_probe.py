"""Ticket 09: when TouchDesigner does not answer, say which known reason it is.

Seams: the pure ``classify(signals)``, and ``diagnose(url, ..., system=)`` with a
fake Windows seam. One Windows-only smoke test runs the real calls against this
test process. No test needs a TouchDesigner, and none sleeps for real.
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import struct
import sys

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_stall_probe.py")
_SAMPLES = os.path.join(_REPO_ROOT, "tests", "fixtures", "stall_probe_samples.json")


def _load():
    mod = sys.modules.get("td_stall_probe")
    if mod is None:
        spec = importlib.util.spec_from_file_location("td_stall_probe", _PY)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


probe = _load()

TD_CLS = "TouchDesigner Window"


def win(title=None, owned=True, cls=TD_CLS, minimized=False, hung=False):
    return dict(cls=cls, title=title, minimized=minimized, hung=hung, owned=owned)


MAIN = win(owned=False)
MAIN_MIN = win(owned=False, minimized=True)


def sig(cpu=0.4, windows=None, responds=None, stage="timeout", **kw):
    s = dict(stage=stage, looked=True, port=9981, listener_known=True,
             listener="TouchDesigner.exe", td_processes=1, cpu=cpu,
             windows=[MAIN] if windows is None else windows, responds=responds)
    s.update(kw)
    return s


def verdict(s):
    return probe.classify(s).verdict


def sentence(s):
    return probe.classify(s).sentence


# ---- the 18 recorded samples --------------------------------------------------

with open(_SAMPLES, encoding="utf-8") as _f:
    SAMPLES = json.load(_f)["samples"]


def test_the_fixture_holds_all_18_samples_and_no_private_detail():
    assert len(SAMPLES) == 18
    raw = open(_SAMPLES, encoding="utf-8").read()
    assert "pid" not in raw and ":/" not in raw and "\\\\" not in raw
    assert all(w["title"] is None for s in SAMPLES for w in s["windows"] if not w["owned"]
               and w["cls"] != "#32770")


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["label"] for s in SAMPLES])
def test_recorded_sample(sample):
    s = sig(cpu=sample["cpu"], windows=sample["windows"], answered=sample["answered"])
    assert verdict(s) == sample["expect"]


# ---- the six made-up cases of the prototype ----------------------------------

MADE_UP = [
    ("cooking off + floating viewer", sig(cpu=0.02, windows=[win("viewer"), MAIN]), "cooking_off"),
    ("minimized + floating viewer", sig(cpu=0.0, windows=[win("viewer"), MAIN_MIN]), "minimized"),
    ("script dialog + floating viewer",
     sig(cpu=0.33, windows=[win("viewer"), win("Script says"), MAIN]), "dialog"),
    ("busy + floating viewer, not yet hung", sig(cpu=1.0, windows=[win("viewer"), MAIN]), "busy"),
    ("closed", sig(cpu=None, windows=[], td_processes=0, listener=None), "closed"),
    ("no answer, nothing explains it", sig(cpu=0.4, windows=[MAIN]), "unknown"),
]


@pytest.mark.parametrize("label,s,want", MADE_UP, ids=[m[0] for m in MADE_UP])
def test_made_up_case(label, s, want):
    assert verdict(s) == want


# ---- busy means the main thread is not handling its window messages ----------

def test_hung_window_at_a_full_core_is_busy_with_a_full_core():
    text = sentence(sig(cpu=1.0, windows=[win(owned=False, hung=True)]))
    assert "busy" in text and "full processor core" in text
    assert "get_td_info" in text


def test_unanswered_noop_at_a_middle_load_is_busy_and_gives_the_number():
    s = sig(cpu=0.55, responds=False)
    assert verdict(s) == "busy"
    text = sentence(s)
    assert "0.55" in text and "full processor core" not in text


def test_unanswered_noop_without_a_processor_sample_is_busy():
    s = sig(cpu=None, responds=False)
    assert verdict(s) == "busy"
    assert "full processor core" not in sentence(s)


def test_full_core_alone_is_busy_when_the_noop_result_is_unknown():
    assert verdict(sig(cpu=0.95, responds=None, windows=[win("viewer"), MAIN])) == "busy"


def test_full_core_alone_is_busy_when_there_are_no_extra_windows():
    assert verdict(sig(cpu=0.95, responds=True)) == "busy"


def test_full_core_but_replying_with_extra_windows_allows_for_the_dialog():
    s = sig(cpu=0.95, responds=True, windows=[win("Example script message"), MAIN])
    assert verdict(s) == "dialog"
    text = sentence(s)
    assert '"Example script message"' in text and "dialog" in text
    assert "is not busy" not in text


# ---- blocked: not handling messages and almost idle --------------------------

def test_blocked_when_not_handling_messages_and_idle():
    s = sig(cpu=0.02, responds=False)
    assert verdict(s) == "blocked"
    text = sentence(s)
    assert "frozen or waiting" in text and "file" in text and "network" in text
    assert "recover" in text and "Ask the user" in text
    assert "full processor core" not in text


def test_hung_and_idle_is_blocked_not_busy():
    assert verdict(sig(cpu=0.0, windows=[win(owned=False, hung=True)])) == "blocked"


# ---- minimized, with several main windows -------------------------------------

def test_all_main_windows_minimized_is_minimized():
    assert verdict(sig(cpu=0.3, windows=[MAIN_MIN, MAIN_MIN])) == "minimized"


def test_one_of_two_minimized_and_idle_is_minimized():
    assert verdict(sig(cpu=0.02, windows=[MAIN_MIN, MAIN])) == "minimized"


def test_one_of_two_minimized_but_working_never_says_not_minimized():
    s = sig(cpu=0.4, windows=[MAIN_MIN, MAIN])
    assert verdict(s) == "unknown"
    assert "not minimized" not in sentence(s)
    s = sig(cpu=0.4, windows=[MAIN_MIN, MAIN, win("Example script message")])
    assert verdict(s) == "dialog"
    assert "minimized or" not in sentence(s) and "not minimized" not in sentence(s)


def test_minimized_sentence():
    text = sentence(sig(cpu=0.0, windows=[MAIN_MIN]))
    assert "minimized" in text and "restore" in text


# ---- the other verdicts -------------------------------------------------------

def test_cooking_off_sentence_gives_the_number():
    text = sentence(sig(cpu=0.02))
    assert "0.02" in text and "Cooking is most likely switched off" in text


def test_unknown_sentence_says_tell_the_owner():
    text = sentence(sig(cpu=0.4))
    assert "0.40" in text and "not one of the known causes" in text


def test_no_windows_found_is_cannot_look_and_claims_nothing_about_windows():
    s = sig(cpu=0.3, windows=[])
    assert verdict(s) == "cannot_look"
    text = sentence(s)
    assert "minimized" not in text and "dialog" not in text


def test_only_extra_windows_and_no_main_window_is_cannot_look():
    assert verdict(sig(cpu=0.3, windows=[win("viewer")])) == "cannot_look"


def test_lost_connection_with_the_process_gone_says_it_crashed():
    s = sig(stage="lost", cpu=None, windows=[], td_processes=0, listener=None)
    assert verdict(s) == "closed"
    text = sentence(s)
    assert "closed or crashed during the call" in text
    assert "unsaved work may be lost" in text


def test_lost_connection_keeps_busy_blocked_and_minimized():
    assert verdict(sig(stage="lost", cpu=0.0, windows=[MAIN_MIN])) == "minimized"
    assert verdict(sig(stage="lost", cpu=1.0, windows=[win(owned=False, hung=True)])) == "busy"
    assert verdict(sig(stage="lost", cpu=0.01, responds=False)) == "blocked"


@pytest.mark.parametrize("s", [
    sig(stage="lost", cpu=0.4),                                   # would be unknown
    sig(stage="lost", cpu=0.02),                                  # would be cooking off
    sig(stage="lost", cpu=0.33, windows=[win("viewer"), MAIN]),   # would be dialog
    sig(stage="lost", cpu=0.3, windows=[]),                       # no window seen
])
def test_lost_connection_alive_and_listening_otherwise_is_dropped(s):
    assert verdict(s) == "dropped"
    assert sentence(s) == ("TouchDesigner is still running and listening, but it dropped this "
                           "connection. Call `get_td_info` once to see whether it answers.")


GONE = ("Nothing listens on port 9981 any more. Either the TouchDesigner that held this "
        "connection closed or crashed, so unsaved work may be lost (a TouchDesigner that is "
        "still open can be another one), or its webserver component was removed or had its "
        "cooking switched off. Ask the user to look.")


@pytest.mark.parametrize("stage", ["lost", "timeout"])
@pytest.mark.parametrize("listener", [None, "node.exe"])
def test_port_gone_while_a_touchdesigner_runs_is_gone(stage, listener):
    s = sig(stage=stage, cpu=None, windows=[], listener=listener, td_processes=1)
    assert verdict(s) == "gone"
    assert sentence(s) == GONE
    assert "still be starting" not in sentence(s)


def test_connect_stage_without_a_process_is_not_running():
    s = sig(stage="connect", cpu=None, windows=[], td_processes=0, listener=None)
    assert verdict(s) == "not_running"


def test_connect_stage_without_a_listener_is_not_listening():
    s = sig(stage="connect", cpu=None, windows=[], listener=None)
    assert verdict(s) == "not_listening"
    assert "still be starting" in sentence(s)


def test_connect_stage_with_a_listener_is_classified_like_a_timeout():
    assert verdict(sig(stage="connect", cpu=0.0, windows=[MAIN_MIN])) == "minimized"
    assert verdict(sig(stage="connect", cpu=0.4)) == "unknown"


def test_connect_stage_samples_processor_use_but_refused_does_not():
    fake = FakeSystem(cpu={100: (1.0, 0.0)}, windows={100: [MAIN_MIN]})
    assert probe.diagnose(URL, stage="connect", system=fake).verdict == "minimized"
    assert "cpu_seconds" in fake.calls


def test_no_sentence_says_owner():
    cases = [sig(cpu=1.0, windows=[win(owned=False, hung=True)]), sig(cpu=0.02, responds=False),
             sig(cpu=0.33, windows=[win("x"), MAIN]), sig(cpu=0.95, responds=True,
             windows=[win("x"), MAIN]), sig(cpu=0.0, windows=[MAIN_MIN]),
             sig(cpu=0.0, windows=[MAIN_MIN, MAIN_MIN]), sig(cpu=0.0, windows=[MAIN_MIN, MAIN]),
             sig(cpu=0.02), sig(cpu=0.4), sig(stage="lost", cpu=None, windows=[], td_processes=0,
             listener=None), sig(stage="lost", cpu=None, windows=[], listener=None),
             sig(stage="refused", cpu=None, windows=[], listener=None)]
    for c in cases:
        assert "owner" not in sentence(c), sentence(c)


def test_refused_and_no_process():
    s = sig(stage="refused", cpu=None, windows=[], td_processes=0, listener=None)
    assert verdict(s) == "not_running"
    assert sentence(s) == "No TouchDesigner process is running."


def test_refused_and_running_but_nothing_listens_may_still_be_starting():
    s = sig(stage="refused", cpu=None, windows=[], listener=None)
    assert verdict(s) == "not_listening"
    text = sentence(s)
    assert text == ("TouchDesigner is running, but nothing listens on port 9981. It may still "
                    "be starting; otherwise the open project has no working webserver "
                    "component, or cooking is switched off on it.")


def test_port_owned_by_another_program():
    for stage in ("refused", "timeout"):
        s = sig(stage=stage, listener="node.exe", td_processes=0)
        assert verdict(s) == "other_program"
        assert sentence(s) == "Port 9981 belongs to node.exe, not TouchDesigner."


def test_answered_is_fine():
    assert verdict(sig(answered=True, cpu=1.0, windows=[win(owned=False, hung=True)])) == "answers"


def test_cannot_look_sentence_is_a_parenthesis_with_the_reason():
    s = dict(stage="timeout", looked=False, why_not="not Windows")
    assert verdict(s) == "cannot_look"
    assert sentence(s) == "(Could not look at TouchDesigner from here: not Windows.)"


# ---- titles: privacy and shape -----------------------------------------------

def test_extra_window_titles_are_cut_quoted_on_one_line_and_at_most_five():
    long_title = "x" * 200
    extras = [win(long_title), win('two\nlines "quoted"'), win("c"), win("d"), win("e"),
              win("f"), win("g"), win("Save as:", cls="#32770")]
    text = sentence(sig(cpu=0.33, windows=extras + [MAIN]))
    assert "x" * 81 not in text and "x" * 77 in text
    assert "\n" not in text
    assert '"two lines \'quoted\'"' in text
    assert "and 3 more" in text
    assert '"f"' not in text


def test_a_standard_dialog_is_marked():
    text = sentence(sig(cpu=0.33, windows=[win("Save as:", cls="#32770"), MAIN]))
    assert '"Save as:" (dialog)' in text


# ---- diagnose() with a fake Windows seam -------------------------------------

class FakeSystem:
    """Stands in for the Windows calls. Records what was asked."""

    def __init__(self, tds=None, listeners=None, names=None, cpu=None, windows=None,
                 responds=True, fail=False):
        self.tds = tds if tds is not None else [100]
        self.listeners = listeners if listeners is not None else {9981: {100}}
        self.names = names or {}
        self.cpu = cpu or {}
        self.wins = windows or {}
        self.respond = responds
        self.fail = fail
        self.calls = []
        self.clock = 0.0

    def _note(self, name):
        self.calls.append(name)
        if self.fail:
            raise OSError("boom")

    def touchdesigner_pids(self):
        self._note("touchdesigner_pids")
        return list(self.tds)

    def listening_pids(self, port):
        self._note("listening_pids")
        return set(self.listeners.get(port, set()))

    def exe_name(self, pid):
        self._note("exe_name")
        return self.names.get(pid, "TouchDesigner.exe" if pid in self.tds else "other.exe")

    def cpu_seconds(self, pid):
        self._note("cpu_seconds")
        start, rate = self.cpu.get(pid, (10.0, 0.4))
        return start + rate * self.clock

    def windows(self, pid):
        self._note("windows")
        return [dict(w, hwnd=i + 1) for i, w in enumerate(self.wins.get(pid, [MAIN]))]

    def responds(self, hwnd, timeout_s):
        self._note("responds")
        return self.respond

    def monotonic(self):
        return self.clock

    def sleep(self, s):
        self.calls.append("sleep")
        self.clock += s


URL = "http://127.0.0.1:9981"


def test_diagnose_samples_processor_use_without_really_sleeping():
    fake = FakeSystem(cpu={100: (5.0, 0.02)})
    d = probe.diagnose(URL, stage="timeout", system=fake)
    assert d.verdict == "cooking_off"
    assert d.signals["cpu"] == pytest.approx(0.02)


def test_diagnose_picks_the_touchdesigner_that_owns_the_port():
    fake = FakeSystem(tds=[100, 200], listeners={9981: {200}},
                      cpu={100: (1.0, 0.4), 200: (1.0, 0.0)},
                      windows={100: [MAIN], 200: [MAIN_MIN]})
    assert probe.diagnose(URL, system=fake).verdict == "minimized"
    fake = FakeSystem(tds=[100, 200], listeners={9981: {100}},
                      cpu={100: (1.0, 0.0), 200: (1.0, 0.4)},
                      windows={100: [MAIN_MIN], 200: [MAIN]})
    assert probe.diagnose(URL, system=fake).verdict == "minimized"
    fake = FakeSystem(tds=[100, 200], listeners={9981: {100}},
                      cpu={100: (1.0, 0.4), 200: (1.0, 0.0)},
                      windows={100: [MAIN], 200: [MAIN_MIN]})
    assert probe.diagnose(URL, system=fake).verdict == "unknown"


def test_diagnose_two_touchdesigners_and_no_known_port_owner_cannot_look():
    fake = FakeSystem(tds=[100, 200], listeners={})
    fake.listening_pids = lambda port: None
    assert probe.diagnose(URL, system=fake).verdict == "cannot_look"


@pytest.mark.parametrize("url", ["http://localhost:9981", "http://127.0.0.1:9981",
                                 "http://[::1]:9981"])
def test_this_machine_names_are_local(url):
    fake = FakeSystem(cpu={100: (1.0, 0.0)}, windows={100: [MAIN_MIN]})
    assert probe.diagnose(url, system=fake).verdict == "minimized"


def test_a_remote_host_cannot_look_and_touches_nothing():
    fake = FakeSystem(fail=True)
    d = probe.diagnose("http://192.168.1.50:9981", system=fake)
    assert d.verdict == "cannot_look"
    assert "another machine" in d.sentence
    assert fake.calls == []


def test_refused_takes_no_processor_sample_and_no_window_look():
    fake = FakeSystem(listeners={})
    d = probe.diagnose(URL, stage="refused", system=fake)
    assert d.verdict == "not_listening"
    assert not {"cpu_seconds", "sleep", "windows", "responds"} & set(fake.calls)


def test_refused_with_no_touchdesigner():
    fake = FakeSystem(tds=[], listeners={})
    assert probe.diagnose(URL, stage="refused", system=fake).verdict == "not_running"


def test_port_owner_is_named_by_program_only():
    fake = FakeSystem(tds=[], listeners={9981: {300}}, names={300: "node.exe"})
    d = probe.diagnose(URL, stage="refused", system=fake)
    assert d.verdict == "other_program" and "node.exe" in d.sentence


def test_diagnose_never_raises():
    d = probe.diagnose(URL, system=FakeSystem(fail=True))
    assert d.verdict == "cannot_look"
    d = probe.diagnose("not a url at all", system=FakeSystem())
    assert d.verdict == "cannot_look"


def test_not_windows_cannot_look(monkeypatch):
    monkeypatch.setattr(probe, "_system", lambda: None)
    d = probe.diagnose(URL)
    assert d.verdict == "cannot_look" and "not Windows" in d.sentence


def test_signals_carry_no_process_id_handle_or_main_window_title():
    fake = FakeSystem(tds=[4242], listeners={9981: {4242}}, cpu={4242: (1.0, 0.33)},
                      windows={4242: [dict(MAIN, title="TouchDesigner 2099: secret/project.toe"),
                                      win("Example script message")]})
    d = probe.diagnose(URL, system=fake)
    dumped = json.dumps(d.signals) + d.sentence
    assert "4242" not in dumped and "secret" not in dumped and "hwnd" not in dumped
    assert d.verdict == "dialog"


def test_unanswered_noop_through_diagnose():
    fake = FakeSystem(cpu={100: (1.0, 0.5)}, responds=False)
    d = probe.diagnose(URL, system=fake)
    assert d.verdict == "busy" and "0.50" in d.sentence


def test_module_imports_and_answers_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    spec = importlib.util.spec_from_file_location("td_stall_probe_linux", _PY)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    d = mod.diagnose(URL)
    assert d.verdict == "cannot_look" and "not Windows" in d.sentence


def test_command_line_prints_json(capsys, monkeypatch):
    monkeypatch.setattr(probe, "_system", lambda: FakeSystem(cpu={100: (1.0, 0.0)},
                                                             windows={100: [MAIN_MIN]}))
    assert probe.main(["--url", URL]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] == "minimized" and out["sentence"] and "signals" in out


# ---- the two lists of Windows, IPv4 and IPv6 ------------------------------------

def _row(length, port_at, pid_at, port, pid):
    row = bytearray(length)
    struct.pack_into("!H", row, port_at, port)          # the port stands in network order
    struct.pack_into("<I", row, pid_at, pid)
    return bytes(row)


@pytest.mark.parametrize("missing, pids, both", [
    ((), {44, 66}, True), (("IPv6",), {44}, False), (("IPv4",), {66}, False),
    (("IPv4", "IPv6"), None, False)], ids=["none missing", "no IPv6", "no IPv4", "neither"])
def test_one_list_of_two_is_not_the_whole_answer(monkeypatch, missing, pids, both):
    api = object.__new__(probe._WinApi)
    rows = {api._AF_INET: ("IPv4", _row(24, 8, 20, 9981, 44)),
            api._AF_INET6: ("IPv6", _row(56, 20, 52, 9981, 66))}

    def table(family):
        name, row = rows[family]
        return None if name in missing else struct.pack("<I", 1) + row

    monkeypatch.setattr(api, "_tcp_table", table, raising=False)
    assert api.listening(9981) == (pids, both)


# ---- the real Windows calls, against this test process ------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="Windows calls")
def test_real_windows_calls_against_this_process():
    real = probe._WinApi()
    me = os.getpid()
    assert real.exe_name(me).lower().endswith(".exe")
    assert "\\" not in real.exe_name(me) and "/" not in real.exe_name(me)
    assert real.cpu_seconds(me) > 0
    assert isinstance(real.windows(me), list)
    assert isinstance(real.touchdesigner_pids(), list)
    sockets = []
    try:
        s4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s4.bind(("127.0.0.1", 0))
        s4.listen(1)
        sockets.append(s4)
        port = s4.getsockname()[1]
        assert me in real.listening_pids(port)
        d = probe.diagnose(f"http://127.0.0.1:{port}", stage="refused", system=real)
        assert d.verdict == "other_program"
        assert f"Port {port} belongs to" in d.sentence and ".exe" in d.sentence
        if socket.has_ipv6:
            try:
                s6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
                s6.bind(("::1", 0))
                s6.listen(1)
                sockets.append(s6)
            except OSError:
                pytest.skip("no IPv6 loopback")
            assert me in real.listening_pids(s6.getsockname()[1])
    finally:
        for s in sockets:
            s.close()
