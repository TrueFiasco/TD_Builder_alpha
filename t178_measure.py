"""Ticket 178, MEASURING ONLY: where the time of a test lane goes. Never merged.

    python -m pytest tests/engine tests/unit -q -p t178_measure

Writes T178_OUT (json): for every test its set-up, call and tear-down time; for every test
file the time spent below each function (a sampler looks at the main thread every 5 ms);
every parse of a large JSON text and every child process, with the test and the place in
the repository it came from; and how many files each test file opened for writing.
"""
import collections
import hashlib
import json
import os
import re
import sys
import threading
import time

import pytest

OUT = os.environ.get("T178_OUT", "t178.json")
REPO = os.path.dirname(os.path.abspath(__file__))
ME = os.path.abspath(__file__)
EVERY = 0.005

_now = time.perf_counter
_start = _now()
_current = ["(start)", ""]              # the test file, the test
_phases = {}                            # nodeid -> [setup, call, teardown]
_parses, _children = [], []
_writes = collections.Counter()
_imports = {}                           # test file -> seconds to collect it
_incl = collections.defaultdict(lambda: collections.defaultdict(float))
_leaf = collections.defaultdict(lambda: collections.defaultdict(float))
_short = {}


def _name(path):
    got = _short.get(path)
    if got is None:
        if path.startswith(REPO):
            got = os.path.relpath(path, REPO).replace("\\", "/")
        else:
            got = "<" + "/".join(path.replace("\\", "/").split("/")[-2:]) + ">"
        _short[path] = got
    return got


def _where(skip, n=4):
    f, got = sys._getframe(skip), []
    while f is not None and len(got) < n:
        path = f.f_code.co_filename
        if path.startswith(REPO) and path != ME:
            got.append(f"{_name(path)}:{f.f_code.co_name}")
        f = f.f_back
    return got


_loads = json.loads


def _timed_loads(s, *a, **k):
    if len(s) < 500_000:
        return _loads(s, *a, **k)
    t = _now()
    try:
        return _loads(s, *a, **k)
    finally:
        _parses.append([_current[0], _current[1], len(s), round(_now() - t, 4), _where(2)])


json.loads = _timed_loads


def _audit(event, args):
    if event == "open":
        mode = args[1]
        if isinstance(mode, str) and ("w" in mode or "a" in mode or "x" in mode):
            _writes[_current[0]] += 1
    elif event == "subprocess.Popen":
        said = args[1]
        said = said if isinstance(said, str) else " ".join(str(x) for x in (said or ()))
        said = re.sub(r"[A-Za-z]:\\[^\s\"]*\\", "", said)       # no folder names in the log
        _children.append([_current[0], _current[1], round(_now() - _start, 2), said[:160], _where(2)])


sys.addaudithook(_audit)


# Which design each test builds or checks, and how long that takes: [file, test, what, digest of
# the design, seconds]. The digest is taken before the call (a build may write into the design).
_work, _kb_tests, _watched = [], [], set()
_WATCH = {
    ("meta_agentic.execution.toe_builder_bridge", "ToeBuilderBridge", "build_from_design"): "toe",
    ("meta_agentic.execution.tox_builder", "ToxBuilder", "build_tox"): "tox",
    ("validation.pipeline", "ValidationPipeline", "validate"): "check",
    ("core.operator_registry", "OperatorRegistry", "__init__"): "registry",
    ("validation.grounding_validator", "GroundingValidator", "__init__"): "grounding",
}


def _watch():
    for (module, cls, method), what in _WATCH.items():
        mod = sys.modules.get(module)
        if mod is None or (module, method) in _watched or not hasattr(mod, cls):
            continue
        _watched.add((module, method))
        kind, real = getattr(mod, cls), getattr(getattr(mod, cls), method)

        def timed(self, *a, _real=real, _what=what, **k):
            try:
                said = json.dumps([a[:2] if _what != "registry" else 0, k], default=repr)
            except Exception:
                said = repr(a)[:200]
            digest, t = hashlib.sha1(said.encode("utf-8", "replace")).hexdigest()[:12], _now()
            try:
                return _real(self, *a, **k)
            finally:
                _work.append([_current[0], _current[1], _what, digest, round(_now() - t, 4)])
        setattr(kind, method, timed)


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session):
    _kb_tests.extend(i.nodeid for i in session.items if i.get_closest_marker("requires_kb"))


class _Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="t178-sampler")
        self.go = True

    def run(self):
        main, last = threading.main_thread().ident, _now()
        while self.go:
            time.sleep(EVERY)
            frame = sys._current_frames().get(main)
            t = _now()
            dt, last = t - last, t
            incl, seen, first = _incl[_current[0]], set(), True
            while frame is not None:
                code = frame.f_code
                key = (code.co_filename, code.co_name)
                if key not in seen:
                    seen.add(key)
                    incl[key] += dt
                    if first:
                        _leaf[_current[0]][key] += dt
                        first = False
                frame = frame.f_back
            frame = None


_sampler = _Sampler()
_sampler.start()


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    t = _now()
    if isinstance(collector, pytest.Module):
        _current[:] = [f"(collect) {collector.nodeid}", ""]
    yield
    if isinstance(collector, pytest.Module):
        _imports[collector.nodeid] = round(_now() - t, 3)
        _current[:] = ["(collect)", ""]


def pytest_runtest_logstart(nodeid, location):
    _current[:] = [nodeid.split("::")[0], nodeid]
    if len(_watched) < len(_WATCH):
        _watch()


def pytest_runtest_logreport(report):
    got = _phases.setdefault(report.nodeid, [0.0, 0.0, 0.0])
    got[("setup", "call", "teardown").index(report.when)] += report.duration


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    _sampler.go = False
    by_file = collections.defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    for nodeid, (a, b, c) in _phases.items():
        row = by_file[nodeid.split("::")[0]]
        row[0] += 1
        row[1] += a
        row[2] += b
        row[3] += c

    def top(table, n):
        return {f: [[f"{_name(k[0])}:{k[1]}", round(v, 2)] for k, v in
                    sorted(rows.items(), key=lambda kv: -kv[1])[:n] if v >= 0.05]
                for f, rows in table.items()}

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({
            "wall": round(_now() - _start, 1), "python": sys.version.split()[0],
            "cpus": os.cpu_count(),
            "tests": {k: [round(x, 4) for x in v] for k, v in _phases.items()},
            "imports": _imports, "parses": _parses, "children": _children,
            "work": _work, "kb_tests": _kb_tests,
            "writes": dict(_writes), "incl": top(_incl, 160), "leaf": top(_leaf, 60)}, f)
    _summary.append(sorted(by_file.items(), key=lambda kv: -sum(kv[1][1:])))


_summary = []


@pytest.hookimpl(trylast=True)
def pytest_terminal_summary(terminalreporter):
    if not _summary:
        return
    w = terminalreporter.write_line
    total = sum(sum(v[1:]) for _f, v in _summary[0]) or 1.0
    w("T178 file | tests | seconds | share | set-up | parses (s) | children")
    for f, v in _summary[0][:45]:
        secs = sum(v[1:])
        parses = [p for p in _parses if p[0] == f]
        w(f"T178 {f} | {v[0]} | {secs:.1f} | {100 * secs / total:.1f} % | {v[1]:.1f} | "
          f"{len(parses)} ({sum(p[3] for p in parses):.1f}) | "
          f"{sum(1 for c in _children if c[0] == f)}")
    w(f"T178 all files: {total:.1f} s in tests, {len(_parses)} large parses "
      f"({sum(p[3] for p in _parses):.1f} s), {len(_children)} child processes")
