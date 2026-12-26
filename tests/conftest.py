"""Shared fixtures for the measurement suite.

Loads the td-builder MCP server once per session (in-process), restores
stdout, exposes a `probe` for sync tool calls + cross-cutting metrics, a
`promote` flag for baseline updates, and a `td_live` reachability probe.
"""
from __future__ import annotations

import contextlib
import functools
import gc
import io
import itertools
import os
import re
import socket
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import pytest

sys.path.insert(0, os.path.dirname(__file__))  # make `measure` importable

from compiled_files import keep_compiled_files  # noqa: E402
keep_compiled_files()       # before the imports below, so that they are kept too

import every_file_runs  # noqa: E402
from every_file_runs import pytest_configure  # noqa: E402,F401
from measure._server import load_server  # noqa: E402
from measure.probe import Probe  # noqa: E402
from old_runs import pytest_unconfigure  # noqa: E402,F401  their folders, four at a time
from time_limit import pytest_timeout_set_timer  # noqa: E402,F401  one thread for all tests

# Python's garbage collector goes through every object alive, again and again, and a run of
# all tests keeps hundreds of thousands: the test files, the tests, the knowledge base. Asked
# less often it takes 4 instead of 28 s of the lane with the KB and 1 instead of 7 s of the
# one without, and the run needs no more memory (measured on GitHub, ticket 178).
gc.set_threshold(50_000, 20, 100)


def pytest_addoption(parser):
    parser.addoption(
        "--promote", action="store_true", default=False,
        help="Update the stored baseline(s) with this run's numbers.",
    )
    every_file_runs.pytest_addoption(parser)


# Anything driving the in-process OFFLINE server needs the fetched KB (the
# `server` and `kg` fixtures fail loudly without it), so the KB-free CI lane must
# deselect those tests via `-m "not requires_kb"`. The LIVE fixtures are
# deliberately not here: MCP/live_server.py imports no KB artifacts (only
# mcp/httpx, both in requirements-light), so live-fixture tests are
# hermetic-lane safe — marking them was a conservative over-mark. Builder
# tests that read the KB directly (no fixture) carry an explicit module-level
# pytestmark instead — fixture inspection cannot see a ToxBuilder(...) call
# inside the test body.
_KB_FIXTURES = {"server", "probe", "kg"}


def pytest_collection_modifyitems(items):
    for item in items:
        if _KB_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.requires_kb)


@pytest.fixture(scope="session", autouse=True)
def _user_dir_pin(tmp_path_factory):
    """W7 hermeticity (belt-and-suspenders): no test may read or write the
    maintainer's real ~/.td_builder OR their real TD palette root. Three
    independent env overrides, both resolved at CALL time, so this session-wide
    pin covers tests/unit + tests/engine too (the measure/_server loader
    force-pins TD_BUILDER_USER_DIR again before the server import):

      * TD_BUILDER_USER_DIR -> paths.user_components_path() / user_index_dir()
      * TD_USER_PALETTE_DIR -> paths.user_palette_dir(), which is NOT under
        ~/.td_builder and so is NOT covered by the pin above. Its unpinned
        fallback is the Windows known-folder Documents, i.e. the maintainer's
        real Documents/Derivative/Palette; register_component(save_to_palette=
        true) mkdirs a folder there before it copies, so an unpinned test that
        fails mid-commit orphans an empty folder in a real user's palette.
      * TD_RESTORE_DIR -> where the webserver component's code copies the project
        file before the first edit, and removes copies older than 30 days
        (~/.td_builder/restore_points without it; ticket 230).

    Tests that need their own dir monkeypatch.setenv over this; the pin is the
    safety net for the ones that forget (tests/unit/test_hermeticity_pins.py
    holds the line structurally rather than by convention)."""
    os.environ["TD_BUILDER_USER_DIR"] = str(tmp_path_factory.mktemp("td_user_pin"))
    os.environ["TD_USER_PALETTE_DIR"] = str(tmp_path_factory.mktemp("td_palette_pin"))
    os.environ["TD_RESTORE_DIR"] = str(tmp_path_factory.mktemp("td_restore_pin"))


def _stand_in_tools():
    """tests/engine/stand_in_tools.py: toecollapse and toeexpand, stood in for."""
    folder = str(Path(__file__).resolve().parent / "engine")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import stand_in_tools
    return stand_in_tools


@pytest.fixture
def stand_in(tmp_path):
    """The path of a program that takes toecollapse's place, with one beside it that takes
    toeexpand's: the build reads every packed file back (ticket 209)."""
    folder = tmp_path / "stand in"
    folder.mkdir()
    return _stand_in_tools().write_programs(folder)


@pytest.fixture
def can_pack(request, monkeypatch):
    """A build in this process reaches its end on a computer without TouchDesigner too. A
    linked build writes the files it links only then (ticket 208). A test that asks for the
    real programs (``requires_toecollapse``) keeps them."""
    if request.node.get_closest_marker("requires_toecollapse") is None:
        _stand_in_tools().install(monkeypatch)


_folder_numbers = itertools.count()


@pytest.fixture
def tmp_path(request, tmp_path_factory) -> Path:
    """A test's own empty folder, as pytest's ``tmp_path`` gives it, without its search.

    pytest reads the names of all test folders of the run for each new one, to find a
    free number: late in a run a folder took four times as long as at its start
    (ticket 178). Here the number is one more than the last one."""
    if request.node.get_closest_marker("ahead"):
        return request.getfixturevalue("_jobs")[request.node][0]
    return _new_folder(request.node, tmp_path_factory)


def _new_folder(test, tmp_path_factory) -> Path:
    name = re.sub(r"\W", "_", test.name)[:28]
    return tmp_path_factory.mktemp(f"{name}-{next(_folder_numbers)}", numbered=False)


@pytest.fixture(scope="module")
def _jobs(request, tmp_path_factory):
    """The jobs of the file's chosen tests, four at a time in the order of the tests:
    test -> (its folder, what the job will give)."""
    environment = dict(os.environ)          # as it is now: a running test may change it
    jobs, pool = {}, ThreadPoolExecutor(4)
    for test in request.session.items:
        mark = test.get_closest_marker("ahead") if test.path == request.path else None
        if mark:
            folder = _new_folder(test, tmp_path_factory)
            values = test.callspec.params if hasattr(test, "callspec") else {}
            jobs[test] = folder, pool.submit(mark.kwargs["job"], folder, environment, **values)
    yield jobs
    pool.shutdown(cancel_futures=True)


@pytest.fixture
def ahead(request, _jobs):
    """What the test's own job gave. A test that starts a program does little but wait for
    it (ticket 178), so it says beforehand what to start:

        @pytest.mark.ahead(job=lambda folder, environment: ...)

    The job gets the test's ``tmp_path``, the environment and the values of a parametrized
    test by name. It runs in a thread, beside the jobs of the file's other chosen tests, and
    starts programs; whatever touches this process belongs into the test."""
    return _jobs[request.node][1].result()


@pytest.fixture(scope="session")
def promote(pytestconfig) -> bool:
    return bool(pytestconfig.getoption("--promote"))


@pytest.fixture(scope="session")
def server():
    """The imported MCP server module (heavy; loaded once)."""
    # A missing KB is operator error, not a reason to silently skip the whole
    # offline gate -- fail loudly with the fix. (Live-TD-down stays a real skip
    # via the separate live_server fixture.)
    repo_root = os.path.dirname(os.path.dirname(__file__))  # tests/ -> repo root
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from paths import KB_OPERATORS
    if not KB_OPERATORS.exists():
        pytest.fail(
            f"KB not fetched (missing {KB_OPERATORS}). "
            "Run `python scripts/fetch_vector_db.py` from the repo root, then re-run.",
            pytrace=False,
        )
    try:
        return load_server()
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"MCP server failed to load: {exc}", pytrace=False)


@pytest.fixture(scope="session")
def kg():
    """The KB as the offline server holds it, loaded once for the run (ticket 178): six test
    files each loaded the graph and the 36 MB of operators.json. The server answers a whole
    session from one such object, and no question changes it: a test must not either."""
    repo = Path(__file__).resolve().parent.parent
    kb, server_core = repo / "KB", str(repo / "MCP" / "server_core")
    if not (kb / "operators.json").exists():
        pytest.fail("KB not fetched: KB/operators.json is missing")
    if server_core not in sys.path:
        sys.path.insert(0, server_core)
    import unified_graph_query as ugq
    with contextlib.redirect_stdout(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(kb / "graphrag.json"),
            enhanced_graph_path=str(kb / "knowledge_graph_enhanced.gpickle"),
            enriched_wiki_path=str(kb / "operators.json"),
        )


@pytest.fixture(scope="session")
def probe(server):
    p = Probe(server)
    # The KB warm-up thread only starts in main(); when the server is imported
    # in-process the tool handlers just report "kb_warming". Trigger the blocking
    # load ourselves so KB-dependent tests see a ready KB (~5-10+ min, one-time).
    ensure = getattr(server, "_ensure_kb", None)
    if callable(ensure):
        try:
            ensure()
        except Exception:
            pass
    yield p
    p.close()


@pytest.fixture
def no_packing(monkeypatch):
    """A build ends with its unpacked folder. For a file whose tests read only that folder:
    ``pytestmark = pytest.mark.usefixtures("no_packing")`` (ticket 178).

    Where TouchDesigner is installed, a build ends by starting its packing program: half a
    second on a free computer, two and more on a busy one, for a file such a test never
    opens. Where it is not installed, as on GitHub, nothing is packed anyway.

    The files a build links are written with the packed one, so here they never are, and "that
    file is as it was" is true of any build. A test about them asks for ``can_pack``; one that
    builds with ``"standalone": false`` is stopped here, since it is about them."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def end_here(self, name):
        from core.design import yes_or_no
        asked = yes_or_no(self._parts.design.network.get("standalone"))
        assert asked is not False, "a linked build under no_packing: ask for can_pack instead"

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", end_here)
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", end_here)


def _is_first_party_module(root: str) -> bool:
    """True when `root` names one of our own modules (a live-server import
    regression), not a third-party dependency."""
    repo = Path(__file__).resolve().parent.parent
    # tests/ is a candidate so `measure` itself (the loader package this
    # fixture imports) counts as first-party, not a missing dependency.
    candidates = (repo / "MCP", repo / "MCP" / "live_client",
                  repo / "MCP" / "server_core", repo / "tests",
                  repo / "tests" / "measure")
    return any((d / f"{root}.py").exists() or (d / root).is_dir()
               for d in candidates)


@pytest.fixture(scope="session")
def live_server():
    """The imported live-TD MCP server module (MCP/live_server.py).

    Only a missing third-party dependency (light-deps env without mcp/httpx)
    is a legitimate skip; a first-party module failing to import, or any other
    load error, is an import regression and must fail loudly — before this
    guard was narrowed, a real regression silently skipped every live test.
    """
    try:
        from measure._server import load_live_server
        return load_live_server()
    except ModuleNotFoundError as exc:
        root = (exc.name or "").split(".")[0]
        if not root or _is_first_party_module(root):
            pytest.fail(f"live server import regression: {exc}", pytrace=False)
        pytest.skip(f"live MCP server unavailable (missing dependency): {exc}")
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"live MCP server failed to load: {exc}", pytrace=False)


@pytest.fixture(scope="session")
def live_probe(live_server):
    p = Probe(live_server)
    yield p
    p.close()


def _td_reachable(timeout: float = 2.0) -> bool:
    """Probe the address the live client really uses (TD_API_URL), so that pointing
    it at an unused port keeps a test run away from an open TouchDesigner."""
    url = urlsplit(os.environ.get("TD_API_URL", "http://127.0.0.1:9981"))
    try:
        with socket.create_connection((url.hostname or "127.0.0.1", url.port or 80),
                                      timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


@pytest.fixture(scope="session")
def td_live() -> bool:
    """True when TouchDesigner's WebServer DAT is reachable (TD_API_URL, default 9981)."""
    return _td_reachable()


@pytest.fixture(scope="session", autouse=True)
def _certificates_read_once():
    """A TLS context reads the whole list of certificates, 0.2 to 0.5 s. A process of the
    live client makes one; here a dozen test files load a client of their own, and each
    would read the list again (ticket 178). The same arguments give the same context."""
    real = ssl.create_default_context
    ssl.create_default_context = functools.lru_cache(maxsize=None)(real)
    yield
    ssl.create_default_context = real


@pytest.fixture(scope="session")
def has_api_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


class _Clock:
    """The module ``time`` for code that waits: ``sleep`` comes back at once and moves
    ``monotonic`` on by what was asked for. Everything else is the real module's."""

    def __init__(self):
        self.now, self._asked, self._due = 0.0, 0, []

    def __getattr__(self, name):
        return getattr(time, name)

    def monotonic(self):
        self._asked += 1
        assert self._asked < 100, "asks for the time again and again and does not sleep"
        return self.now

    def sleep(self, seconds):
        self.now, self._asked = self.now + seconds, 0
        while self._due and self._due[0][0] <= self.now:
            self._due.pop(0)[1]()

    def after(self, seconds, call):
        """``call()`` once ``seconds`` have been slept from now on."""
        self._due.append((self.now + seconds, call))


@pytest.fixture
def clock(monkeypatch):
    """``clock(module)``: the module's own waiting takes no time (ticket 178). It goes by a
    clock that only its ``sleep`` moves: a limit in seconds is reached after the same tries
    as ever, at once and however busy the computer is."""
    def of(module):
        own = _Clock()
        monkeypatch.setattr(module, "time", own)
        return own
    return of
