"""A test that hangs still ends the run, with one thread for all tests (tests/time_limit.py,
ticket 178)."""
from __future__ import annotations

import io
import os
import signal
import threading
import time
from types import SimpleNamespace

import pytest
from _pytest._io import TerminalWriter

pytest_timeout = pytest.importorskip("pytest_timeout")
import time_limit  # noqa: E402


def test_this_test_has_its_limit_and_no_thread_of_its_own(request):
    limit = float(request.config.getini("timeout"))
    if hasattr(signal, "SIGALRM"):
        assert 0 < signal.getitimer(signal.ITIMER_REAL)[0] <= limit     # the plugin's own way
        return
    over, test, settings = time_limit.watcher.running
    assert test is request.node
    assert settings.timeout == limit
    assert 0 < over - time.monotonic() <= limit
    names = [t.name for t in threading.enumerate()]
    assert names.count("time limit of the tests") == 1
    assert not [n for n in names if n.startswith("pytest_timeout")]


@pytest.fixture
def at():
    """A watcher without its thread: ``at(second)`` is its look at that moment."""
    def look(second):
        look.second = second
        return look.watcher.look()
    look.second, look.stopped = 1000, []
    look.watcher = time_limit.Watcher(lambda *test: look.stopped.append(test),
                                      now=lambda: look.second)
    return look


def test_a_test_is_stopped_once_when_its_time_is_over(at):
    settings = SimpleNamespace(timeout=600)
    at.watcher.begin("a test", settings)
    assert at(1000) == time_limit.LOOK_EVERY
    assert at(1599) == 1, "the last look comes at the very end of the limit"
    assert at.stopped == []
    at(1600), at(1601)
    assert at.stopped == [("a test", settings)]


def test_a_test_that_ended_is_not_stopped(at):
    at.watcher.begin("a test", SimpleNamespace(timeout=600))
    at.watcher.end()
    assert at(9000) == time_limit.LOOK_EVERY
    at.watcher.begin("the next one", SimpleNamespace(timeout=600))
    at(9001)
    assert at.stopped == []


def test_the_run_ends_and_shows_where_the_test_hangs(monkeypatch):
    """The plugin's own last step, called from another thread; only the exit is held back."""
    shown, codes, ended = io.StringIO(), [], threading.Event()
    config = SimpleNamespace(get_terminal_writer=lambda: TerminalWriter(shown),
                             pluginmanager=SimpleNamespace(getplugin=lambda name: None))
    monkeypatch.setattr(os, "_exit", lambda code: (codes.append(code), ended.set()))
    watcher = time_limit.Watcher(pytest_timeout.timeout_timer)
    watcher.begin(SimpleNamespace(config=config),
                  pytest_timeout.Settings(0.01, "thread", False, False))

    def watch():                        # what the watcher's thread does, until the exit
        while not codes:
            time.sleep(watcher.look())

    threading.Thread(target=watch).start()
    assert ended.wait(60)               # here the test hangs
    assert codes == [1]
    assert "Timeout" in shown.getvalue()
    assert "assert ended.wait(60)               # here the test hangs" in shown.getvalue()
