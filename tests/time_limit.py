"""One thread keeps the time limit of every test (ticket 178).

pytest-timeout ends a run in which a test hangs (`timeout` in pyproject.toml). On Windows it
starts a thread for each test and ends it with the test. On a free computer that costs next to
nothing. On one in full use each thread waits for its turn, and an empty test took about 60 ms
longer: eight minutes for the 8,000 tests of the lane without the KB. Here one thread serves
the whole run. When the time of a test is over it calls what the plugin's thread calls.

The plugin asks its hook `pytest_timeout_set_timer` for the timer, so that a project can bring
its own. Where Python has SIGALRM, as on Linux, the plugin needs no thread and keeps its way.
"""
from __future__ import annotations

import threading
import time

import pytest

LOOK_EVERY = 5.0            # seconds; the end of a longer limit is met to the moment


class Watcher:
    """Calls `stop(test, settings)` when the running test has used up its time."""

    def __init__(self, stop, now=time.monotonic, sleep=time.sleep):
        self._stop, self._now, self._sleep = stop, now, sleep   # kept: some tests replace time's
        self.running = None                     # (when its time is over, the test, its settings)

    def begin(self, test, settings):
        self.running = (self._now() + settings.timeout, test, settings)

    def end(self):
        self.running = None

    def look(self) -> float:
        """Stop the running test when its time is over. Returns the seconds until the next look."""
        running = self.running
        if running is None:
            return LOOK_EVERY
        left = running[0] - self._now()
        if left > 0:
            return min(left, LOOK_EVERY)
        if self.running is running:             # else it ended just now
            self.running = None
            self._stop(*running[1:])
        return LOOK_EVERY

    def start(self):
        threading.Thread(target=self._watch, name="time limit of the tests", daemon=True).start()
        return self

    def _watch(self):
        while True:
            self._sleep(self.look())


watcher = None


@pytest.hookimpl(optionalhook=True)             # the hook is pytest-timeout's, not pytest's
def pytest_timeout_set_timer(item, settings):
    global watcher
    if settings.method != "thread":
        return None                             # the plugin's own way, a signal
    if watcher is None:
        from pytest_timeout import timeout_timer
        watcher = Watcher(timeout_timer).start()
    watcher.begin(item, settings)
    item.cancel_timeout = watcher.end           # the plugin calls it when the test is over
    return True
