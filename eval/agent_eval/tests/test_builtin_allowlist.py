#!/usr/bin/env python3
"""Per-scenario run-dir-scoped built-in tools + the `tool_args_re` trace primitive
(ticket 26, the s17 v3 file-first ruling -- code part only).

s17 tells the agent to edit a shader FILE, but Lane M disallows every file tool
(KB-first purity), so the scenario had to say "write the file from a Python
script" and then assert a near-vacuous `tool_called: execute_python_script`.
The ruling: a scenario may opt in to Read/Write/Edit SCOPED TO ITS RUN DIR, and
the harness's own Write/Edit execution becomes the on-disk witness.

Both seams move together, or the feature breaks itself:
  * runner  -- the CLI flags stop denying the opted-in tools and allow them
               only under the run dir (KB paths stay denied explicitly);
  * scorer  -- the built-in leak check tolerates exactly those tools, and only
               while their path stays inside the run dir. The scorer half is
               the hard guarantee: it holds whatever the CLI did.

No KB, no model, no CLI, no TouchDesigner.
Run: py -3.11 -m pytest eval/agent_eval/tests/test_builtin_allowlist.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT_EVAL_DIR))

import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402


def _init():
    return json.dumps({"type": "system", "subtype": "init",
                       "mcp_servers": [{"name": "td-builder", "status": "connected"}]})


def _builtin(tool, tid, inp):
    return json.dumps({"type": "assistant", "message": {"model": "m", "content": [
        {"type": "tool_use", "id": tid, "name": tool, "input": inp}]}})


def _mcp(tool, tid, inp):
    return json.dumps({"type": "assistant", "message": {"model": "m", "content": [
        {"type": "tool_use", "id": tid, "name": S.MCP_PREFIX + tool, "input": inp}]}})


def _result(tid, text, is_error=False):
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid,
         "content": [{"type": "text", "text": text}], "is_error": is_error}]}})


def _end():
    return json.dumps({"type": "result", "subtype": "success", "num_turns": 2,
                       "total_cost_usd": 0.1, "duration_ms": 10})


def _scenario(builtins=None, trace=None):
    sc = {"id": "sx_file_first", "version": 1, "prompt": "p",
          "expect": {"trace": trace or [], "artifact": {}, "response": {},
                     "validate": None}}
    if builtins is not None:
        sc["builtin_tools"] = builtins
    return sc


def _work(tmp_path):
    w = tmp_path / "work"
    (w / "assets").mkdir(parents=True)
    return w


def _score(sc, lines, work):
    sc = dict(sc)
    sc["_tolerated_builtin_tools"] = ["ToolSearch"]
    return S.score_scenario(sc, S.parse_stream_json(lines), work)


# --- scorer: the leak check ---------------------------------------------------

def test_builtin_write_without_opt_in_is_still_a_leak(tmp_path):
    work = _work(tmp_path)
    shader = (work / "assets" / "eval_fragment.glsl").as_posix()
    res = _score(_scenario(), [_init(), _builtin("Write", "b1", {"file_path": shader, "content": "x"}),
                               _result("b1", "File created successfully"), _end()], work)
    assert res.verdict == "ERROR" and "Write" in res.error


def test_opted_in_tools_inside_the_run_dir_are_not_leaks(tmp_path):
    work = _work(tmp_path)
    shader = (work / "assets" / "eval_fragment.glsl").as_posix()
    lines = [_init(),
             _builtin("Read", "b1", {"file_path": shader}), _result("b1", "void main(){}"),
             _builtin("Edit", "b2", {"file_path": shader, "old_string": "a", "new_string": "b"}),
             _result("b2", "The file has been updated"),
             _builtin("Write", "b3", {"file_path": shader, "content": "x"}),
             _result("b3", "File created successfully"), _end()]
    res = _score(_scenario(["Read", "Write", "Edit"]), lines, work)
    assert res.verdict == "PASS", (res.error, res.failures)


def test_opted_in_read_of_the_kb_is_a_leak(tmp_path):
    """KB-first purity survives the opt-in: a Read outside the run dir books
    ERROR even if the CLI let it through."""
    work = _work(tmp_path)
    kb = (tmp_path / "repo" / "KB" / "operators.json").as_posix()
    res = _score(_scenario(["Read", "Write", "Edit"]),
                 [_init(), _builtin("Read", "b1", {"file_path": kb}),
                  _result("b1", "{...}"), _end()], work)
    assert res.verdict == "ERROR"
    assert "Read" in res.error and "outside the run dir" in res.error


def test_relative_escape_and_sibling_prefix_are_leaks(tmp_path):
    work = _work(tmp_path)
    sibling = tmp_path / "work_evil" / "x.glsl"
    for path in ("../KB/operators.json", sibling.as_posix()):
        res = _score(_scenario(["Write"]),
                     [_init(), _builtin("Write", "b1", {"file_path": path, "content": "x"}),
                      _result("b1", "ok"), _end()], work)
        assert res.verdict == "ERROR", path


def test_opted_in_tool_without_a_path_is_a_leak(tmp_path):
    work = _work(tmp_path)
    res = _score(_scenario(["Read"]),
                 [_init(), _builtin("Read", "b1", {}), _result("b1", "?"), _end()], work)
    assert res.verdict == "ERROR"


def test_opt_in_does_not_widen_to_other_builtins(tmp_path):
    work = _work(tmp_path)
    res = _score(_scenario(["Read", "Write", "Edit"]),
                 [_init(), _builtin("Bash", "b1", {"command": "cat KB/operators.json"}),
                  _result("b1", "..."), _end()], work)
    assert res.verdict == "ERROR" and "Bash" in res.error


def test_global_tolerance_still_applies(tmp_path):
    work = _work(tmp_path)
    res = _score(_scenario(), [_init(), _builtin("ToolSearch", "b1", {"query": "x"}),
                               _result("b1", "schemas"), _end()], work)
    assert res.verdict == "PASS", res.error


# --- load_scenario: only the three file tools can be opted in --------------------

def test_load_refuses_builtins_beyond_read_write_edit(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps(_scenario(["Read", "Bash"])), encoding="utf-8")
    with pytest.raises(ValueError, match="Bash"):
        S.load_scenario(p)


def test_load_accepts_the_file_tools(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps(_scenario(["Read", "Write", "Edit"])), encoding="utf-8")
    assert S.load_scenario(p)["builtin_tools"] == ["Read", "Write", "Edit"]


# --- tool_args_re ---------------------------------------------------------------

def _two_writes(work, second_ok=True):
    shader = (work / "assets" / "eval_fragment.glsl").as_posix()
    return [_init(),
            _builtin("Write", "b1", {"file_path": shader, "content": "broken"}),
            _result("b1", "File created successfully"),
            _builtin("Edit", "b2", {"file_path": shader, "old_string": "broken",
                                    "new_string": "fixed"}),
            _result("b2", "The file has been updated" if second_ok
                    else "File has been modified since read", is_error=not second_ok),
            _end()]


WRITE_SPEC = {"tool": ["Write", "Edit"], "arg": "file_path",
              "re": r"assets/eval_fragment\.glsl$"}


def test_tool_args_re_counts_successful_matching_calls(tmp_path):
    work = _work(tmp_path)
    sc = _scenario(["Read", "Write", "Edit"],
                   trace=[{"tool_args_re": dict(WRITE_SPEC, min_count=2)}])
    res = _score(sc, _two_writes(work), work)
    assert res.verdict == "PASS", res.failures


def test_tool_args_re_failed_call_is_not_a_witness(tmp_path):
    work = _work(tmp_path)
    sc = _scenario(["Read", "Write", "Edit"],
                   trace=[{"tool_args_re": dict(WRITE_SPEC, min_count=2)}])
    res = _score(sc, _two_writes(work, second_ok=False), work)
    assert res.verdict == "FAIL"
    assert any(f["assertion"].startswith("trace.tool_args_re") and "1 of 2" in f["detail"]
               for f in res.failures), res.failures


def test_tool_args_re_wrong_file_fails(tmp_path):
    work = _work(tmp_path)
    sc = _scenario(["Write"], trace=[{"tool_args_re": {
        "tool": "Write", "arg": "file_path", "re": r"other\.glsl$"}}])
    res = _score(sc, _two_writes(work)[:3] + [_end()], work)
    assert res.verdict == "FAIL"


def test_tool_args_re_without_arg_matches_any_string_value(tmp_path):
    """No JSON serialisation in the match: values are searched one by one, so
    the result does not depend on separators (replay-trace lesson)."""
    work = _work(tmp_path)
    lines = [_init(), _mcp("hybrid_search", "t1", {"query": "GLSL TOP file sync"}),
             _result("t1", '{"results": []}'), _end()]
    ok = _score(_scenario(trace=[{"tool_args_re": {"tool": "kb_lookup_any",
                                                   "re": "(?i)file sync"}}]), lines, work)
    assert ok.verdict == "PASS", ok.failures
    bad = _score(_scenario(trace=[{"tool_args_re": {"tool": "hybrid_search",
                                                    "re": '"query"'}}]), lines, work)
    assert bad.verdict == "FAIL"


def test_tool_args_re_tool_never_called(tmp_path):
    work = _work(tmp_path)
    res = _score(_scenario(trace=[{"tool_args_re": {"tool": "Write", "re": "x"}}]),
                 [_init(), _end()], work)
    assert res.verdict == "FAIL"
    assert any("never called" in f["detail"] for f in res.failures)


# --- runner: the CLI flags -------------------------------------------------------

def test_default_scenario_flags_unchanged():
    allowed, disallowed = R.builtin_tool_flags({}, [Path("C:/x/KB")])
    assert allowed == [] and disallowed == R.DISALLOWED_BUILTINS


def test_opt_in_flags_scope_to_the_run_dir_and_deny_the_kb():
    """The CLI runs with cwd = the run dir, so the allow rules are cwd-relative
    (`./**`). That also keeps them free of spaces: the staged run dir lives
    under "New KB build/", and the CLI splits tool lists on spaces."""
    allowed, disallowed = R.builtin_tool_flags(
        {"builtin_tools": ["Read", "Write", "Edit"]}, [Path("C:/repo/KB")])
    for t in ("Read", "Write", "Edit"):
        assert t not in disallowed
        assert f"{t}(./**)" in allowed
    assert "Read(//c/repo/KB/**)" in disallowed
    for t in ("Bash", "Grep", "Glob", "MultiEdit", "WebFetch"):
        assert t in disallowed


def test_only_the_opted_in_tools_are_released():
    allowed, disallowed = R.builtin_tool_flags({"builtin_tools": ["Read"]}, [])
    assert allowed == ["Read(./**)"]
    assert "Write" in disallowed and "Edit" in disallowed and "Read" not in disallowed


def test_only_named_builtins_are_available_at_all():
    """An allowlist, so a tool a newer CLI adds is not offered to the model."""
    assert R.available_builtins({}) == "ToolSearch"
    assert R.available_builtins({"builtin_tools": ["Read", "Write"]}) == "ToolSearch,Read,Write"
    assert not set(R.AVAILABLE_BUILTINS) & set(R.DISALLOWED_BUILTINS)


def test_rule_path_forms():
    assert R.rule_path(Path("C:/repo/KB")) == "//c/repo/KB"
    assert R.rule_path(Path("/tmp/run/KB")) == "//tmp/run/KB"
    with pytest.raises(ValueError):
        R.rule_path(Path("C:/New KB build/Resources"))


def test_kb_deny_roots_cover_this_checkout():
    roots = R.kb_deny_roots()
    assert R.kb_root() in roots
