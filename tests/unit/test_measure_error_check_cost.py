"""The timing script for an automatic error check, checked without TouchDesigner.

``eval/build_gate/measure_error_check_cost.py`` sends small scripts to a running
TouchDesigner. Here the scripts run against stand-ins: the guard that keeps it
out of every project but the named ones, the clean-up after a failure, the
before/after comparison and the frame look-up.
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import os
import sys
import types

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SCRIPT = os.path.join(_REPO_ROOT, "eval", "build_gate", "measure_error_check_cost.py")


def _load():
    spec = importlib.util.spec_from_file_location("measure_error_check_cost", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


m = _load()


def _step(script: str) -> str:
    return next(line.split(":", 1)[1].strip() for line in script.splitlines()
                if line.startswith("# step:"))


class _Fake:
    """Answers each step with made-up numbers and keeps every script it was sent."""

    def __init__(self, fail_at=None, seen_without_cook=True):
        self.scripts, self.gets = [], []
        self.fail_at, self.seen = fail_at, seen_without_cook
        self.clock = 100.0
        self.checks = 0

    async def exec(self, script):
        ast.parse(script)                      # every script must at least compile
        self.scripts.append(script)
        step = _step(script)
        if step == self.fail_at:
            raise RuntimeError("Script execution failed: made-up failure")
        self.clock += 1.0
        t0 = self.clock
        scan = {"t0": t0, "errors_ms": 1.0, "warnings_ms": 2.0, "script_errors_ms": 3.0,
                "keying_ms": 0.5, "total_ms": 6.5, "lines": 4, "own_interface_lines": 3,
                "chars": 200, "has_script_errors": True}
        if step == "whoami":
            return {"project": "allowed.toe", "cook_rate": 60.0, "realtime": True,
                    "build": "2025.1", "version": "099", "host": "/project1",
                    "scratch_exists": False}
        if step == "setup":
            return {"scratch": "/project1/s", "small": "/project1/s/small",
                    "large": "/project1/s/large"}
        if step == "grow":
            return {"t0": t0, "ms": 40.0, "groups": 5}
        if step in ("mark", "edit_ok", "edit_bad", "edit_fix", "cook"):
            return {"t0": t0, "ms": 0.1}
        if step == "pull":
            return {"pull": []}
        if step == "count":
            if "want_interface" in script:      # never: the flag is filled in
                raise AssertionError("unfilled template")
            out = {"nodes": 5123}
            if "if True:" in script:
                out["interface_nodes"] = {"ui": 22000, "sys": 9000}
            return out
        if step in ("scan", "snap"):
            return scan
        if step == "check":
            self.checks += 1
            # per node: harmless, breaking, (forced cook,) repair
            per_node = 3 if self.seen else 4
            place = (self.checks - 1) % per_node
            new = 1 if place == (1 if self.seen else 2) and self.checks <= 4 * per_node else 0
            return dict(scan, diff_ms=0.01, new_count=new, gone_count=0,
                        new=["E broken (/project1/s/small/math0)"] * new)
        if step == "frames":
            marks = ast.literal_eval(
                script.split("_marks = ", 1)[1].split("\n", 1)[0])
            return {"recorded_frames": 999, "marks": [16.0 + i for i in range(len(marks))],
                    "windows": [{"frames": 120, "median_ms": 16.7, "p95_ms": 17.0,
                                 "max_ms": 18.0, "long_frames": 2}],
                    "perform": {"fps": 60.0}}
        if step == "cleanup":
            return {"destroyed": True, "left_behind": False}
        raise AssertionError(f"unexpected step {step}")

    async def get(self, endpoint, params=None):
        self.gets.append((endpoint, params))
        return 1234


def _measure(fake, **kw):
    kw.setdefault("pause", 0)
    kw.setdefault("idle_seconds", 0)
    kw.setdefault("say", lambda *_: None)
    return asyncio.run(m.measure(fake, ["allowed.toe"], **kw))


def test_every_script_starts_with_the_guard_and_avoids_what_scripts_must_not_do():
    fake = _Fake()
    _measure(fake)
    guard = m.GUARD.format(only_in=("allowed.toe",), scratch=m.SCRATCH)
    assert len(fake.scripts) > 40
    for script in fake.scripts:
        assert script.startswith(guard)
        body = script.replace(m.RECORDER, "")
        for bad in ("time.sleep", "ui.", ".save(", "project.load", "quit("):
            assert bad not in body, (bad, _step(script))


class _Op:
    def __init__(self, path="/x", children=None):
        self.path, self._children, self.storage = path, children or {}, {}
        self.errors_text = self.warnings_text = ""
        self.script_errors = []

    def op(self, name):
        return self._children.get(name)

    def errors(self, recurse=True):
        return self.errors_text

    def warnings(self, recurse=True):
        return self.warnings_text

    def scriptErrors(self, recurse=True):  # noqa: N802 - TouchDesigner's name
        return self.script_errors


def _run_in_fake_td(script, project_name, host, ops=None):
    ops = dict(ops or {}, **{"/project1": host})
    space = {"project": types.SimpleNamespace(name=project_name, cookRate=60.0),
             "app": types.SimpleNamespace(build="2025.1", version="099"),
             "op": lambda path: ops.get(path)}
    exec(compile(script, "<script>", "exec"), space)
    return space.get("result")


def test_in_another_project_the_guard_stops_before_anything_is_created():
    created = []
    host = _Op("/project1")
    host.create = lambda *a: created.append(a)
    script = m._script(m.SETUP, ["allowed.toe"], with_chain=True, recorder=m.RECORDER)
    with pytest.raises(RuntimeError, match="other.toe.*Nothing was created or changed"):
        _run_in_fake_td(script, "other.toe", host)
    assert created == []


def test_a_refused_first_step_sends_nothing_more():
    fake = _Fake(fail_at="whoami")
    with pytest.raises(RuntimeError):
        _measure(fake)
    assert [_step(s) for s in fake.scripts] == ["whoami"]
    assert fake.gets == []


@pytest.mark.parametrize("fail_at", ["setup", "grow", "scan", "edit_bad", "frames"])
def test_the_scratch_component_is_destroyed_after_a_failure(fail_at):
    fake = _Fake(fail_at=fail_at)
    with pytest.raises(RuntimeError, match="made-up failure"):
        _measure(fake)
    assert _step(fake.scripts[-1]) == "cleanup"


def test_the_large_component_is_built_a_hundred_nodes_a_request():
    fake = _Fake()
    report = _measure(fake, large_nodes=400)
    grows = [s for s in fake.scripts if _step(s) == "grow"]
    assert len(grows) == 4
    assert ["range(%d, %d + 5)" % (f, f) in g for f, g in zip((0, 5, 10, 15), grows)] == [True] * 4
    assert report["scopes"]["large"]["nodes"] == 401
    assert report["scopes"]["small"]["nodes"] == 13


def test_the_report_has_each_scope_with_times_frames_and_tool_round_trips():
    fake = _Fake()
    report = _measure(fake, repeats=3)
    assert report["frame_budget_ms"] == pytest.approx(16.667, abs=0.001)
    assert report["idle"]["median_ms"] == 16.7
    for name in ("small", "large", "project", "project_own"):
        row = report["scopes"][name]
        assert row["total_ms"] == {"n": 3, "median": 6.5, "max": 6.5}
        assert row["frame_ms"]["n"] == 3
    for name in ("small", "large", "project"):
        assert report["scopes"][name]["get_td_node_errors"]["bytes"] == 1234
    assert "get_td_node_errors" not in report["scopes"]["project_own"]
    assert ("/api/nodes/errors", {"nodePath": m.OWN}) not in fake.gets
    assert "get_cook_errors" in report["scopes"]["project"]
    # the whole project's size is counted; the scratch components' sizes are known
    assert report["scopes"]["project"]["nodes"] == 5123
    assert report["scopes"]["project"]["interface_nodes"] == {"ui": 22000, "sys": 9000}
    assert "interface_nodes" not in report["scopes"]["project_own"]
    text = m.summary(report)
    assert "the whole project, from / (5123 nodes, plus TouchDesigner's own /ui 22000 and /sys 9000):" in text
    assert "the project without TouchDesigner's own /ui and /sys (5123 nodes):" in text
    assert "get_error_summary" in report["scopes"]["project"]
    assert ("/api/feedback/errors/cook", {"include_interface": "false"}) in fake.gets
    # no local path leaves the report: components are named, not located
    assert report["scopes"]["small"]["path"] == "small"
    assert report["cleanup"] == {"destroyed": True, "left_behind": False}


def test_a_broken_reference_seen_one_request_later_is_said_so():
    fake = _Fake(seen_without_cook=True)
    report = _measure(fake)
    assert list(report["edits"]) == [
        "small, node in use", "small, node nothing uses",
        "large, node in use", "large, node nothing uses",
        "project", "project without /ui and /sys"]
    small = report["edits"]["small, node in use"]
    assert small["check_after_harmless"]["new_count"] == 0
    assert small["seen_without_a_cook"] is True
    assert "check_after_forced_cook" not in small
    text = m.summary(report)
    assert "after a broken reference: seen one request later" in text
    assert "it reads (1 lines): E broken" in text
    # the node in use is the one whose output the recorder reads every frame
    pull = next(s for s in fake.scripts if _step(s) == "pull")
    assert "'/project1/s/small/null0'" in pull and "'/project1/s/large/g0/null0'" in pull
    edited = [s.split("_p = op('")[1].split("')")[0] for s in fake.scripts
              if _step(s) == "edit_bad"]
    assert edited == ["/project1/s/small/math0", "/project1/s/small/math1",
                      "/project1/s/large/g0/math0", "/project1/s/large/g0/math1"]
    assert "The scratch component is gone again" in text


def test_a_broken_reference_seen_only_after_a_cook_is_said_so():
    fake = _Fake(seen_without_cook=False)
    report = _measure(fake)
    small = report["edits"]["small, node nothing uses"]
    assert small["seen_without_a_cook"] is False and small["seen_after_a_cook"] is True
    assert "NOT seen one request later; seen after its node was made to cook" in m.summary(report)


def test_a_failed_clean_up_is_shouted():
    report = _measure(_Fake())
    report["cleanup"] = {"destroyed": True, "left_behind": True}
    assert "CLEAN-UP FAILED" in m.summary(report)


def test_the_check_reports_only_what_the_kept_state_did_not_have():
    scratch = _Op("/project1/s")
    host = _Op("/project1", {m.SCRATCH: scratch})
    target = _Op("/project1/s/small")
    target.errors_text = "old error (/project1/s/small/a)\n"
    target.warnings_text = "a warning (/ui/dialogs/x)\n"
    ops = {"/project1/s/small": target}
    snap = _run_in_fake_td(m._script(m.SNAP, ["a.toe"], path="/project1/s/small"),
                           "a.toe", host, ops)
    assert snap["lines"] == 2 and snap["own_interface_lines"] == 1
    assert snap["has_script_errors"] is True

    check = m._script(m.CHECK, ["a.toe"], path="/project1/s/small")
    same = _run_in_fake_td(check, "a.toe", host, ops)
    assert same["new_count"] == 0 and same["gone_count"] == 0

    target.errors_text += "new error (/project1/s/small/b)\n"
    target.script_errors = ["Error: callback failed"]
    more = _run_in_fake_td(check, "a.toe", host, ops)
    assert more["new_count"] == 2
    assert more["new"] == ["E new error (/project1/s/small/b)", "S Error: callback failed"]

    target.errors_text = ""
    target.script_errors = []
    fixed = _run_in_fake_td(check, "a.toe", host, ops)
    assert fixed["new_count"] == 0 and fixed["gone_count"] == 3


def test_the_project_without_its_interface_leaves_out_ui_and_sys():
    project1, local = _Op("/project1"), _Op("/local")
    ui, sys_ = _Op("/ui"), _Op("/sys")
    project1.name, local.name, ui.name, sys_.name = "project1", "local", "ui", "sys"
    project1.errors_text = "broken (/project1/a)\n"
    ui.warnings_text = "interface warning (/ui/x)\n"
    root = _Op("/")
    root.children = [project1, local, ui, sys_]
    scratch = _Op("/project1/s")
    host = _Op("/project1", {m.SCRATCH: scratch})
    own = _run_in_fake_td(m._script(m.SCAN, ["a.toe"], path=m.OWN), "a.toe", host, {"/": root})
    assert own["lines"] == 1 and own["own_interface_lines"] == 0
    root.errors_text, root.warnings_text = project1.errors_text, ui.warnings_text
    everything = _run_in_fake_td(m._script(m.SCAN, ["a.toe"], path="/"), "a.toe", host,
                                 {"/": root})
    assert everything["lines"] == 2 and everything["own_interface_lines"] == 1


def test_frame_lengths_are_looked_up_by_time_stamp():
    rec = _Op("/project1/s/rec")
    # frames start at 0, 16, 32, 132 (a 100 ms frame), 148 ms
    rec.storage["T"] = [0.0, 0.016, 0.032, 0.132, 0.148]
    scratch = _Op("/project1/s", {"rec": rec})
    host = _Op("/project1", {m.SCRATCH: scratch})
    script = m._script(m.FRAMES, ["a.toe"], marks=[0.020, 0.050, 0.5, -1.0],
                       windows=[[0.0, 0.04], [0.0, 0.2], [5.0, 6.0]], long_ms=25.0)
    out = _run_in_fake_td(script, "a.toe", host)
    assert out["recorded_frames"] == 5
    assert out["marks"][0] == pytest.approx(16.0)
    assert out["marks"][1] == pytest.approx(100.0)      # the long frame
    assert out["marks"][2] is None and out["marks"][3] is None
    assert out["windows"][0]["frames"] == 2 and out["windows"][0]["max_ms"] == pytest.approx(16.0)
    assert out["windows"][1]["max_ms"] == pytest.approx(100.0)
    assert out["windows"][0]["long_frames"] == 0 and out["windows"][1]["long_frames"] == 1
    assert out["windows"][2] is None
    assert out["perform"] == {}


def test_the_recorder_keeps_one_time_stamp_a_frame_and_reads_the_nodes_in_use():
    me = _Op("/rec")
    read = []

    class _Chan:
        def eval(self):
            read.append("null0")

    space = {"me": me, "op": lambda path: [_Chan()] if path == "/s/null0" else None}
    exec(compile(m.RECORDER, "<recorder>", "exec"), space)
    me.storage["pull"] = ["/s/null0", "/s/gone"]       # a missing one must not stop it
    for frame in range(3):
        space["onFrameStart"](frame)
    stamps = me.storage["T"]
    assert len(stamps) == 3 and stamps == sorted(stamps)
    assert read == ["null0"] * 3


def test_it_refuses_to_run_without_the_list_of_allowed_projects(capsys):
    with pytest.raises(SystemExit):
        m.main([])
    assert "--only-in" in capsys.readouterr().err
