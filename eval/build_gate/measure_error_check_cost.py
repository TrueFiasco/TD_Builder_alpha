"""Measure what an automatic error check after each live edit would cost.

Decision input, not a feature: nothing here checks anything for a session. It
answers, with numbers from a running TouchDesigner:

1. How long does an error scan block TouchDesigner's main thread, for a small
   component, a large one and the whole project? (``errors``, ``warnings`` and
   ``scriptErrors``, each with ``recurse=True``, timed inside TouchDesigner.)
2. How long is the frame in which the scan ran, against a normal frame: does
   the scan cost a frame?
3. How long does the check take as a session sees it: the round trip of the
   tools that exist today (``get_td_node_errors``, ``get_cook_errors``,
   ``get_error_summary``) against the cheapest request.
4. Before and after an edit: the cost of a "before" state (a second scan, or
   the kept result of the last one), whether a harmless edit reports nothing,
   and whether a broken reference shows up one request later. Two nodes are
   tried: one in use (something reads its output every frame, so it cooks) and
   one nothing uses (it cooks only when made to).

Run it with TouchDesigner open on a project you may change::

    py -3.11 eval/build_gate/measure_error_check_cost.py --only-in <project file name> [...]

``--only-in`` is required: the file names of the projects it may run in (what
``project.name`` gives, with the extension). Every script it sends starts by
comparing ``project.name`` with that list and stops when it differs, so in any
other project nothing is created or changed.

What it does in the project: creates ONE Base COMP, ``tdb_errcheck_scratch``,
under ``/project1`` (or ``/`` when there is no ``/project1``), fills it with
CHOPs in batches of 100 nodes, reads errors, changes one parameter of its own
nodes, and destroys the COMP at the end (also after a failure). It opens no
dialog and saves nothing; the project is left marked as changed. It reads the
rest of the project (the whole-project scan) and changes nothing there.

Each step is its own request, because results land a frame later: a check that
ran in the same request as the edit would read the state from before it.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRATCH = "tdb_errcheck_scratch"
NODES_PER_GROUP = 20          # one Base COMP + 6 x (Constant, Math, Null) + 1 Text DAT
GROUPS_PER_CALL = 5           # 100 nodes a request: small batches keep TouchDesigner responsive
SMALL_NODES = 13              # the "small" COMP + 4 x (Constant, Math, Null)

# ---- the scripts sent to TouchDesigner --------------------------------------
# Every script starts with GUARD. No time.sleep (the server refuses it), no ui.*,
# no save: waiting is done on this side, between requests.

GUARD = '''\
_ONLY_IN = {only_in!r}
if project.name not in _ONLY_IN:
    raise RuntimeError("measure_error_check_cost: the open project is %r, not one of %r. "
                       "Nothing was created or changed." % (project.name, sorted(_ONLY_IN)))
import time
_host = op('/project1') or op('/')
_scr = _host.op({scratch!r})
'''

CHAIN = '''\
def _chain(parent, i, y):
    c = parent.create(constantCHOP, 'const%d' % i); c.nodeX, c.nodeY = 0, y
    m = parent.create(mathCHOP, 'math%d' % i); m.nodeX, m.nodeY = 200, y
    n = parent.create(nullCHOP, 'null%d' % i); n.nodeX, n.nodeY = 400, y
    m.inputConnectors[0].connect(c)
    n.inputConnectors[0].connect(m)
'''

# The frame recorder: one time stamp per frame, kept on the DAT itself. It also
# reads the output of the operators listed under 'pull' every frame, which keeps
# their chains cooking: those are the nodes "in use".
RECORDER = '''\
import time


def onFrameStart(frame):
    stamps = me.storage.setdefault('T', [])
    if len(stamps) < 200000:
        stamps.append(time.perf_counter())
    for path in me.storage.get('pull', ()):
        try:
            op(path)[0].eval()
        except Exception:
            pass
    return
'''

PULL = '''\
# step: pull
_scr.op('rec').storage['pull'] = {paths!r}
result = {{"pull": {paths!r}}}
'''

WHOAMI = '''\
# step: whoami
result = {{
    "project": project.name,
    "cook_rate": float(project.cookRate),
    "realtime": bool(getattr(project, 'realTime', True)),
    "build": str(app.build),
    "version": str(app.version),
    "host": _host.path,
    "scratch_exists": _scr is not None,
}}
'''

SETUP = '''\
# step: setup
if _scr is not None:
    _scr.destroy()
_scr = _host.create(baseCOMP, {scratch!r})
_scr.nodeX, _scr.nodeY = -1400, -1400
small = _scr.create(baseCOMP, 'small'); small.nodeX, small.nodeY = 0, 0
large = _scr.create(baseCOMP, 'large'); large.nodeX, large.nodeY = 300, 0
for _i in range(4):
    _chain(small, _i, -150 * _i)
rec = _scr.create(executeDAT, 'rec'); rec.nodeX, rec.nodeY = 0, -300
rec.text = {recorder!r}
rec.par.framestart = True
rec.par.active = True
perf = _scr.create(performCHOP, 'perf'); perf.nodeX, perf.nodeY = 300, -300
result = {{"scratch": _scr.path, "small": small.path, "large": large.path}}
'''

GROW = '''\
# step: grow
_t0 = time.perf_counter()
large = _scr.op('large')
for _g in range({first}, {first} + {groups}):
    grp = large.create(baseCOMP, 'g%d' % _g)
    grp.nodeX, grp.nodeY = 250 * (_g % 10), -200 * (_g // 10)
    for _i in range(6):
        _chain(grp, _i, -150 * _i)
    note = grp.create(textDAT, 'note'); note.nodeX, note.nodeY = 0, -950
result = {{"t0": _t0, "ms": (time.perf_counter() - _t0) * 1000.0,
          "groups": len(large.children)}}
'''

# The project without TouchDesigner's own interface: every operator at the top except
# /ui and /sys. A scan of / reads those too, and they hold tens of thousands of operators.
OWN = "/ without /ui and /sys"


def _targets_expr(path: str) -> str:
    """The Python expression, run in TouchDesigner, for the operators a scope scans."""
    if path == OWN:
        return "[_c for _c in op('/').children if _c.name not in ('ui', 'sys')]"
    return f"[op({path!r})]"


# How many operators a scope holds, asked once and outside the timed scans. For / it
# also counts TouchDesigner's own /ui and /sys, which findChildren from / leaves out.
COUNT = '''\
# step: count
try:
    _targets = {targets}
    if len(_targets) == 1:
        result = {{"nodes": len(_targets[0].findChildren())}}
    else:
        result = {{"nodes": sum(1 + len(_x.findChildren()) for _x in _targets)}}
    if {want_interface!r}:
        result["interface_nodes"] = {{_n: len(op('/' + _n).findChildren())
                                     for _n in ('ui', 'sys') if op('/' + _n) is not None}}
except Exception as _error:
    result = {{"nodes": None, "error": str(_error)[:200]}}
'''

MARK = '''\
# step: mark
result = {{"t0": time.perf_counter()}}
'''

# One scan, each part timed; `state` is what a check would compare: one entry a line.
SCAN_BODY = '''\
_targets = {targets}
_t0 = time.perf_counter()
_e = '\\n'.join((_x.errors(recurse=True) or '') for _x in _targets)
_t1 = time.perf_counter()
_w = '\\n'.join((_x.warnings(recurse=True) or '') for _x in _targets)
_t2 = time.perf_counter()
_s_lines = []
_has_s = False
for _x in _targets:
    if not hasattr(_x, 'scriptErrors'):
        continue
    _has_s = True
    _s = _x.scriptErrors(recurse=True)
    if _s is None:
        continue
    if isinstance(_s, str):
        _s_lines.extend(_s.splitlines())
    else:
        _s_lines.extend(str(_y) for _y in _s)
_t3 = time.perf_counter()
state = set()
for _kind, _lines in (('E', _e.splitlines()), ('W', _w.splitlines()), ('S', _s_lines)):
    for _ln in _lines:
        _ln = _ln.strip()
        if _ln:
            state.add(_kind + ' ' + _ln)
_t4 = time.perf_counter()
_own = sum(1 for _ln in state if '(/ui/' in _ln or '(/sys/' in _ln or '(/local/' in _ln)
scan = {{
    "t0": _t0,
    "errors_ms": (_t1 - _t0) * 1000.0,
    "warnings_ms": (_t2 - _t1) * 1000.0,
    "script_errors_ms": (_t3 - _t2) * 1000.0,
    "keying_ms": (_t4 - _t3) * 1000.0,
    "total_ms": (_t4 - _t0) * 1000.0,
    "lines": len(state),
    "own_interface_lines": _own,
    "chars": len(_e) + len(_w) + sum(len(x) for x in _s_lines),
    "has_script_errors": _has_s,
}}
'''

SCAN = "# step: scan\n" + SCAN_BODY + "result = scan\n"

# The "before" state: a scan whose result is kept for the next check.
SNAP = "# step: snap\n" + SCAN_BODY + '''\
_scr.storage['state:' + {path!r}] = state
result = scan
'''

# The check: scan again, report only what the kept state did not have, keep the new state.
CHECK = "# step: check\n" + SCAN_BODY + '''\
_old = _scr.storage.get('state:' + {path!r}, set())
_t5 = time.perf_counter()
_new = sorted(state - _old)
_gone = len(_old - state)
_t6 = time.perf_counter()
_scr.storage['state:' + {path!r}] = state
scan["diff_ms"] = (_t6 - _t5) * 1000.0
scan["new_count"] = len(_new)
scan["gone_count"] = _gone
scan["new"] = [x[:200] for x in _new[:5]]
result = scan
'''

EDIT_OK = '''\
# step: edit_ok
_t0 = time.perf_counter()
op({node!r}).par.gain = 2
result = {{"t0": _t0, "ms": (time.perf_counter() - _t0) * 1000.0}}
'''

# A reference to an operator that does not exist, as a rename elsewhere would leave it.
EDIT_BAD = '''\
# step: edit_bad
_t0 = time.perf_counter()
_p = op({node!r}).par.gain
_p.expr = "op('tdb_no_such_op')['chan1']"
_p.mode = ParMode.EXPRESSION
result = {{"t0": _t0, "ms": (time.perf_counter() - _t0) * 1000.0}}
'''

COOK = '''\
# step: cook
_t0 = time.perf_counter()
op({node!r}).cook(force=True)
result = {{"t0": _t0, "ms": (time.perf_counter() - _t0) * 1000.0}}
'''

EDIT_FIX = '''\
# step: edit_fix
_t0 = time.perf_counter()
_p = op({node!r}).par.gain
_p.mode = ParMode.CONSTANT
_p.val = 1
result = {{"t0": _t0, "ms": (time.perf_counter() - _t0) * 1000.0}}
'''

# Frame lengths: for each time stamp in `marks` the frame it fell in, and for each
# [from, to] in `windows` the frames wholly inside it.
FRAMES = '''\
# step: frames
_rec = _scr.op('rec') if _scr is not None else None
_T = list(_rec.storage.get('T', [])) if _rec is not None else []
_marks = {marks!r}
_windows = {windows!r}


def _frame_of(t):
    lo, hi = 0, len(_T) - 1
    if hi < 1 or t < _T[0] or t >= _T[hi]:
        return None
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if _T[mid] <= t:
            lo = mid
        else:
            hi = mid
    return (_T[hi] - _T[lo]) * 1000.0


def _window(a, b):
    d = sorted((_T[i + 1] - _T[i]) * 1000.0 for i in range(len(_T) - 1)
               if _T[i] >= a and _T[i + 1] <= b)
    if not d:
        return None
    return {{"frames": len(d), "median_ms": d[len(d) // 2],
            "p95_ms": d[min(len(d) - 1, int(len(d) * 0.95))], "max_ms": d[-1],
            "long_frames": sum(1 for x in d if x > {long_ms!r})}}


_perf = _scr.op('perf') if _scr is not None else None
_chans = {{}}
if _perf is not None:
    try:
        for _c in _perf.chans():
            _chans[_c.name] = float(_c.eval())
    except Exception as _error:
        _chans = {{"error": str(_error)[:200]}}
result = {{
    "recorded_frames": len(_T),
    "marks": [_frame_of(t) for t in _marks],
    "windows": [_window(a, b) for a, b in _windows],
    "perform": _chans,
}}
'''

CLEANUP = '''\
# step: cleanup
_had = _scr is not None
if _had:
    _scr.destroy()
result = {{"destroyed": _had, "left_behind": _host.op({scratch!r}) is not None}}
'''


# ---- talking to TouchDesigner ------------------------------------------------

def _load_live_client():
    path = REPO / "MCP" / "live_client" / "td_live_client.py"
    spec = importlib.util.spec_from_file_location("td_live_client_for_measure", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class LiveTransport:
    """The webserver component over HTTP, with the live client's token handling."""

    def __init__(self, url: str | None = None):
        self._live = _load_live_client()
        self._url = url

    async def __aenter__(self):
        self._client = self._live.TDClient(base_url=self._url, read_timeout=60.0)
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *a):
        await self._client.__aexit__(*a)

    async def exec(self, script: str):
        response = await self._client.post("/api/td/server/exec", json={"script": script})
        return _unwrap(response)["result"]

    async def get(self, endpoint: str, params: dict | None = None):
        response = await self._client.get(endpoint, params=params)
        _unwrap(response)
        return len(response.content)


def _unwrap(response):
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}: {response.text[:300]}")
    body = response.json()
    if not body.get("success"):
        raise RuntimeError(str(body.get("error"))[:600])
    return body.get("data") or {}


# ---- the run -----------------------------------------------------------------

def _stats(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"n": len(values), "median": round(statistics.median(values), 3),
            "max": round(max(values), 3)}


def _script(template: str, only_in, with_chain: bool = False, **fields) -> str:
    if "path" in fields:
        fields.setdefault("targets", _targets_expr(fields["path"]))
    head = GUARD.format(only_in=tuple(sorted(set(only_in))), scratch=SCRATCH)
    body = template.format(scratch=SCRATCH, **fields)
    return head + (CHAIN if with_chain else "") + body


async def measure(transport, only_in, large_nodes: int = 400, repeats: int = 5,
                  pause: float = 0.25, idle_seconds: float = 2.0, say=print) -> dict:
    """Run every step and return the report. The scratch COMP is destroyed at the
    end, also when a step fails; a refusal by the guard happens before anything
    is created."""
    only_in = sorted(set(only_in))

    async def run(template, with_chain=False, **fields):
        result = await transport.exec(_script(template, only_in, with_chain, **fields))
        await asyncio.sleep(pause)
        return result

    async def timed_get(endpoint, params=None):
        t = time.perf_counter()
        size = await transport.get(endpoint, params)
        ms = (time.perf_counter() - t) * 1000.0
        await asyncio.sleep(pause)
        return ms, size

    report = {"only_in": only_in, "repeats": repeats}
    # The guard speaks first: in any other project this raises and nothing follows.
    who = await run(WHOAMI)
    report["td"] = who
    budget = 1000.0 / who["cook_rate"] if who.get("cook_rate") else None
    report["frame_budget_ms"] = round(budget, 3) if budget else None
    say(f"Project {who['project']}, {who['cook_rate']:g} frames a second.")

    marks, windows = [], []      # time stamps to look up frame lengths for, in order

    def mark(t0) -> int:
        marks.append(t0)
        return len(marks) - 1

    try:
        made = await run(SETUP, with_chain=True, recorder=RECORDER)
        scratch = made["scratch"]
        groups = max(1, round(large_nodes / NODES_PER_GROUP))
        grow = []
        for first in range(0, groups, GROUPS_PER_CALL):
            step = await run(GROW, with_chain=True, first=first,
                             groups=min(GROUPS_PER_CALL, groups - first))
            grow.append({"ms": step["ms"], "frame": mark(step["t0"])})
        large_count = 1 + groups * NODES_PER_GROUP
        say(f"Scratch component built: small {SMALL_NODES} nodes, large {large_count} nodes.")

        # One chain in each component is "in use" from here on.
        in_use = {"small": f"{made['small']}/null0", "large": f"{made['large']}/g0/null0"}
        await run(PULL, paths=sorted(in_use.values()))

        # A quiet stretch: what a frame costs when nothing is asked.
        a = (await run(MARK))["t0"]
        await asyncio.sleep(idle_seconds)
        b = (await run(MARK))["t0"]
        windows.append([a, b])

        # The cheapest request: its frame and its round trip are the floor.
        floor = {"frame": [], "round_trip_ms": []}
        for _ in range(repeats):
            floor["frame"].append(mark((await run(MARK))["t0"]))
            floor["round_trip_ms"].append((await timed_get("/api/td/server/td"))[0])

        scopes = {
            "small": {"path": made["small"], "nodes": SMALL_NODES},
            "large": {"path": made["large"], "nodes": large_count},
            "project": {"path": "/", "nodes": None},
            "project_own": {"path": OWN, "nodes": None},
        }
        for name, scope in scopes.items():
            counted = await run(COUNT, path=scope["path"], want_interface=scope["path"] == "/")
            scope["counted"] = counted.get("nodes")
            scope["interface_nodes"] = counted.get("interface_nodes")
            scans = []
            for _ in range(repeats):
                s = await run(SCAN, path=scope["path"])
                s["frame"] = mark(s.pop("t0"))
                scans.append(s)
            scope["scans"] = scans
            if scope["path"] != OWN:       # no single operator to ask the tool about
                trips, sizes = [], []
                for _ in range(repeats):
                    ms, size = await timed_get("/api/nodes/errors", {"nodePath": scope["path"]})
                    trips.append(ms)
                    sizes.append(size)
                scope["get_td_node_errors"] = {"round_trip_ms": trips, "bytes": max(sizes)}
            say(f"Scanned {name}.")
        project_tools = {}
        for tool, endpoint, params in (
            ("get_cook_errors", "/api/feedback/errors/cook", {"include_interface": "false"}),
            ("get_error_summary", "/api/feedback/errors/summary", None),
        ):
            trips, sizes = [], []
            for _ in range(repeats):
                ms, size = await timed_get(endpoint, params)
                trips.append(ms)
                sizes.append(size)
            project_tools[tool] = {"round_trip_ms": trips, "bytes": max(sizes)}
        scopes["project"]["tools"] = project_tools

        # Before and after an edit, in the small and the large component: first on a
        # node in use (math0, read every frame through null0), then on one nothing uses.
        edits = {}
        for name, used, idle in (
            ("small", f"{made['small']}/math0", f"{made['small']}/math1"),
            ("large", f"{made['large']}/g0/math0", f"{made['large']}/g0/math1"),
        ):
            path = scopes[name]["path"]
            for label, node in ((f"{name}, node in use", used), (f"{name}, node nothing uses", idle)):
                e = {}
                snap = await run(SNAP, path=path)
                e["before_scan"] = {"total_ms": snap["total_ms"], "frame": mark(snap["t0"])}
                ok = await run(EDIT_OK, node=node)
                e["harmless_edit"] = {"ms": ok["ms"], "frame": mark(ok["t0"])}
                chk = await run(CHECK, path=path)
                e["check_after_harmless"] = _check_row(chk, mark)
                bad = await run(EDIT_BAD, node=node)
                e["breaking_edit"] = {"ms": bad["ms"], "frame": mark(bad["t0"])}
                chk = await run(CHECK, path=path)
                e["check_after_breaking"] = _check_row(chk, mark)
                e["seen_without_a_cook"] = chk["new_count"] > 0
                if not e["seen_without_a_cook"]:
                    await run(COOK, node=node)
                    chk = await run(CHECK, path=path)
                    e["check_after_forced_cook"] = _check_row(chk, mark)
                    e["seen_after_a_cook"] = chk["new_count"] > 0
                await run(EDIT_FIX, node=node)
                await run(COOK, node=node)
                chk = await run(CHECK, path=path)
                e["check_after_repair"] = _check_row(chk, mark)
                edits[label] = e
            say(f"Edit checks done in {name}.")
        # The whole project as the scope (renames, deletes): nothing changed, so nothing new.
        for label, path in (("project", "/"), ("project without /ui and /sys", OWN)):
            snap = await run(SNAP, path=path)
            chk = await run(CHECK, path=path)
            edits[label] = {
                "before_scan": {"total_ms": snap["total_ms"], "frame": mark(snap["t0"])},
                "check_nothing_changed": _check_row(chk, mark),
            }

        frames = await run(FRAMES, marks=marks, windows=windows,
                           long_ms=round(1.5 * budget, 3) if budget else 25.0)
        report["frames_recorded"] = frames["recorded_frames"]
        report["perform_chop"] = frames["perform"]
        report["idle"] = frames["windows"][0]
        frame_ms = frames["marks"]

        def frame(i):
            return frame_ms[i] if i is not None and i < len(frame_ms) else None

        report["build"] = {"grow_ms": [g["ms"] for g in grow],
                           "grow_frame_ms": [frame(g["frame"]) for g in grow]}
        report["request_floor"] = {
            "round_trip_ms": _stats(floor["round_trip_ms"]),
            "frame_ms": _stats([frame(i) for i in floor["frame"]]),
        }
        out_scopes = {}
        for name, scope in scopes.items():
            scans = scope["scans"]
            row = {"path": scope["path"] if name.startswith("project") else name,
                   "nodes": scope["nodes"] or scope.get("counted")}
            if scope.get("interface_nodes"):
                row["interface_nodes"] = scope["interface_nodes"]
            for key in ("errors_ms", "warnings_ms", "script_errors_ms", "keying_ms", "total_ms"):
                row[key] = _stats([s[key] for s in scans])
            row["frame_ms"] = _stats([frame(s["frame"]) for s in scans])
            row["lines"] = scans[-1]["lines"]
            row["own_interface_lines"] = scans[-1]["own_interface_lines"]
            row["chars"] = scans[-1]["chars"]
            row["has_script_errors"] = scans[-1]["has_script_errors"]
            tool = scope.get("get_td_node_errors")
            if tool:
                row["get_td_node_errors"] = {"round_trip_ms": _stats(tool["round_trip_ms"]),
                                             "bytes": tool["bytes"]}
            for tool_name, tool in (scope.get("tools") or {}).items():
                row[tool_name] = {"round_trip_ms": _stats(tool["round_trip_ms"]),
                                  "bytes": tool["bytes"]}
            out_scopes[name] = row
        report["scopes"] = out_scopes
        for e in edits.values():
            for value in e.values():
                if isinstance(value, dict) and "frame" in value:
                    value["frame_ms"] = frame(value.pop("frame"))
        report["edits"] = edits
    finally:
        try:
            report["cleanup"] = await transport.exec(_script(CLEANUP, only_in))
        except Exception as error:  # noqa: BLE001 - the first failure matters more
            report["cleanup"] = {"error": str(error)[:300]}
    return report


def _check_row(chk: dict, mark) -> dict:
    return {"total_ms": chk["total_ms"], "diff_ms": chk["diff_ms"],
            "new_count": chk["new_count"], "gone_count": chk["gone_count"],
            "new": chk["new"], "frame": mark(chk["t0"])}


# ---- the report in words -----------------------------------------------------

def _ms(stat) -> str:
    if not stat:
        return "not measured"
    return f"{stat['median']:.2f} ms (longest {stat['max']:.2f})"


def summary(report: dict) -> str:
    """The numbers as plain lines, for a person."""
    lines = []
    td = report.get("td", {})
    budget = report.get("frame_budget_ms")
    lines.append(f"Project {td.get('project')}, TouchDesigner build {td.get('build')}, "
                 f"{td.get('cook_rate')} frames a second: one frame may take {budget} ms.")
    idle = report.get("idle")
    if idle:
        lines.append(f"A frame with nothing asked: {idle['median_ms']:.2f} ms, longest "
                     f"{idle['max_ms']:.2f} ms, over {idle['frames']} frames; "
                     f"{idle.get('long_frames', 0)} of them took more than one and a half frames.")
    else:
        lines.append("Frame lengths were not recorded (the frame recorder gave nothing).")
    floor = report.get("request_floor", {})
    lines.append(f"The cheapest request: round trip {_ms(floor.get('round_trip_ms'))}, "
                 f"its frame {_ms(floor.get('frame_ms'))}.")
    lines.append("")
    labels = {"project": "the whole project, from /",
              "project_own": "the project without TouchDesigner's own /ui and /sys"}
    for name, row in (report.get("scopes") or {}).items():
        nodes = f"{row['nodes']} nodes" if row.get("nodes") else "size not counted"
        if row.get("interface_nodes"):
            nodes += ", plus TouchDesigner's own " + " and ".join(
                f"/{k} {v}" for k, v in row["interface_nodes"].items())
        lines.append(f"{labels.get(name, name)} ({nodes}):")
        lines.append(f"  scan inside TouchDesigner {_ms(row['total_ms'])}: errors "
                     f"{_ms(row['errors_ms'])}, warnings {_ms(row['warnings_ms'])}, failed "
                     f"callbacks {_ms(row['script_errors_ms'])}, sorting {_ms(row['keying_ms'])}")
        lines.append(f"  the frame the scan ran in: {_ms(row['frame_ms'])}")
        lines.append(f"  it found {row['lines']} lines, {row['own_interface_lines']} of them "
                     "from TouchDesigner's own interface")
        for tool in ("get_td_node_errors", "get_cook_errors", "get_error_summary"):
            if tool in row:
                lines.append(f"  {tool}: round trip {_ms(row[tool]['round_trip_ms'])}, "
                             f"answer {row[tool]['bytes']} bytes")
    lines.append("")
    for name, e in (report.get("edits") or {}).items():
        if "check_nothing_changed" in e:
            c = e["check_nothing_changed"]
            lines.append(f"{name}: before state {e['before_scan']['total_ms']:.2f} ms; check with "
                         f"nothing changed {c['total_ms']:.2f} ms, comparing {c['diff_ms']:.3f} ms, "
                         f"{c['new_count']} new lines.")
            continue
        h, b = e["check_after_harmless"], e["check_after_breaking"]
        lines.append(f"{name}: before state {e['before_scan']['total_ms']:.2f} ms.")
        lines.append(f"  after a harmless edit: check {h['total_ms']:.2f} ms, comparing "
                     f"{h['diff_ms']:.3f} ms, {h['new_count']} new lines (0 is right).")
        seen = "seen one request later" if e["seen_without_a_cook"] else (
            "NOT seen one request later; " + (
                "seen after its node was made to cook" if e.get("seen_after_a_cook")
                else "not seen after its node was made to cook either"))
        lines.append(f"  after a broken reference: {seen}. Check {b['total_ms']:.2f} ms.")
        shown = (b if e["seen_without_a_cook"] else e.get("check_after_forced_cook") or {}).get("new")
        if shown:
            lines.append(f"    it reads ({len(shown)} lines): " + " | ".join(shown)[:300])
        r = e["check_after_repair"]
        lines.append(f"  after the repair: {r['gone_count']} lines gone, {r['new_count']} new.")
    cleanup = report.get("cleanup", {})
    lines.append("")
    if cleanup.get("left_behind") or cleanup.get("error"):
        lines.append(f"CLEAN-UP FAILED: delete the component {SCRATCH} by hand. {cleanup}")
    else:
        lines.append("The scratch component is gone again. Nothing was saved; the project is "
                     "marked as changed.")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only-in", nargs="+", required=True, metavar="PROJECT_FILE",
                        help="project file names it may run in, as project.name gives them")
    parser.add_argument("--large", type=int, default=400,
                        help="nodes in the large component (default 400, built 100 a request)")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--url", default=None,
                        help="webserver address (default: TD_API_URL, else http://127.0.0.1:9981)")
    parser.add_argument("--out", default=None, help="write the full report here as JSON")
    args = parser.parse_args(argv)

    async def go():
        async with LiveTransport(args.url) as transport:
            return await measure(transport, args.only_in, large_nodes=args.large,
                                 repeats=args.repeats)

    try:
        report = asyncio.run(go())
    except Exception as error:  # noqa: BLE001 - one line for a person, not a traceback
        print(f"Not measured: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print()
    print(summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
