#!/usr/bin/env python3
"""What a Lane-M trial may see besides the scenario: auto-memory, user settings.

Found 2026-12-18 by running the real `claude -p` (2.1.283) with the harness's
own flags against a local stand-in API that recorded the request: the first
user message carried the maintainer's whole MEMORY.md for this repository
(Claude Code keys auto-memory to the git repository, and every trial's cwd is
inside it). The runner now turns auto-memory off for every arm, and the scorer
books ERROR when a transcript's init event still reports an auto-memory path.

User settings (ticket 67, code review 2026-12-20 finding 11): only the skill
arm passed --setting-sources, so the guided and bare arms loaded the user's
settings.json. Checked free on 2026-12-23 (CLI 2.1.354, preflight's stand-in
API, no model): with today's guided command, hooks in a stand-in user config
ran on every event and their output reached the model in 4 places, and the
maintainer's enabled plugin and a claude.ai-synced plugin loaded. With
--setting-sources project neither happens; Claude Code's own @builtin plugins
still load in every arm (they come with the CLI, whose version the identity
records). preflight.py now checks both on every run.

No KB, no model, no CLI, no TouchDesigner.
Run: py -3.11 -m pytest eval/agent_eval/tests/test_trial_isolation.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_EVAL_DIR.parents[1]
sys.path.insert(0, str(AGENT_EVAL_DIR))

import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402


def _init(**extra):
    ev = {"type": "system", "subtype": "init", "cwd": "C:/runs/x/work",
          "tools": ["ToolSearch"],
          "mcp_servers": [{"name": "td-builder", "status": "connected"}]}
    ev.update(extra)
    return json.dumps(ev)


def _end():
    return json.dumps({"type": "result", "subtype": "success", "num_turns": 1,
                       "total_cost_usd": 0.01, "duration_ms": 10})


def _scenario():
    return {"id": "sx", "version": 1, "prompt": "p",
            "expect": {"trace": [], "artifact": {}, "response": {}, "validate": None}}


def test_runner_turns_auto_memory_off_for_every_arm(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-used")
    env = R._subprocess_env()
    assert env[R.AUTO_MEMORY_OFF_ENV] == "1"
    assert R.AUTO_MEMORY_OFF_ENV == "CLAUDE_CODE_DISABLE_AUTO_MEMORY"
    assert "ANTHROPIC_API_KEY" not in env          # D-A untouched


def test_a_surrounding_claude_session_does_not_reach_a_trial(monkeypatch):
    """Started from the desktop app, a trial inherited that session's
    variables: more bundled skills (which pushed the staged skill's description
    out of the skill list), an extra instruction paragraph, the account e-mail."""
    host = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_CHILD_SESSION",
            "CLAUDE_CODE_USER_EMAIL", "CLAUDE_CODE_SOME_FUTURE_SWITCH", "CLAUDE_EFFORT",
            "CLAUDE_PID", "CLAUDE_AGENT_SDK_VERSION", "CLAUDE_PREVIEW_CLASSIFIER_FLOOR")
    kept = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CONFIG_DIR",
            "TD_BUILDER_ROOT")
    for name in host + kept:
        monkeypatch.setenv(name, "from-the-shell")
    env = R._subprocess_env()
    assert [n for n in host if n in env] == []
    assert [n for n in kept if env.get(n) != "from-the-shell"] == []
    assert env[R.AUTO_MEMORY_OFF_ENV] == "1" and "PATH" in {k.upper() for k in env}


def test_parser_reads_the_auto_memory_path():
    run = S.parse_stream_json([_init(memory_paths={"auto": "C:/u/.claude/projects/r/memory/"}),
                               _end()])
    assert run.auto_memory_path == "C:/u/.claude/projects/r/memory/"
    assert S.parse_stream_json([_init(), _end()]).auto_memory_path is None
    assert S.parse_stream_json([_init(memory_paths=None), _end()]).auto_memory_path is None
    assert S.parse_stream_json([_init(memory_paths={}), _end()]).auto_memory_path is None


def test_a_run_with_auto_memory_on_is_an_error_not_a_measurement(tmp_path):
    run = S.parse_stream_json([_init(memory_paths={"auto": "C:/u/.claude/projects/r/memory/"}),
                               _end()])
    res = S.score_scenario(_scenario(), run, tmp_path)
    assert res.verdict == "ERROR"
    assert "auto-memory" in res.error and "MEMORY.md" in res.error


def test_a_run_without_auto_memory_scores_as_before(tmp_path):
    res = S.score_scenario(_scenario(), S.parse_stream_json([_init(), _end()]), tmp_path)
    assert res.verdict == "PASS", res.error


def test_replay_runs_never_trip_the_memory_check(tmp_path):
    run = S.NormalizedRun(lane="replay", connection_evidence="in_process")
    assert S.score_scenario(_scenario(), run, tmp_path).verdict == "PASS"


# ---------------------------------------------------------------------------
# user settings: no arm loads them
# ---------------------------------------------------------------------------
ARMS = {"guided": dict(guided=True), "bare": dict(guided=False),
        "bare-no-experts": dict(guided=False, experts=False),
        "skills": dict(guided=False, skills=True, run_dir=Path("C:/t/work"))}


@pytest.mark.parametrize("live", [False, True], ids=["offline", "live"])
@pytest.mark.parametrize("arm", list(ARMS))
def test_every_arm_loads_project_settings_only(arm, live):
    kw = dict(ARMS[arm])
    guided = kw.pop("guided")
    cmd = R.model_cli_command("claude", "m", Path("C:/t/mcp.eval.json"), {"id": "sx"},
                              live, guided, **kw)
    assert cmd.count("--setting-sources") == 1
    assert cmd[cmd.index("--setting-sources") + 1] == R.TRIAL_SETTING_SOURCES == "project"
    assert "--settings" not in cmd and "--plugin-dir" not in cmd


def test_these_tests_run_on_every_pull_request():
    """They need no KB, yet ran only in the nightly KB job, so a pull request
    that deleted the auto-memory isolation passed pull-request CI."""
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    hermetic = ci.split("\n  hermetic:", 1)[1].split("\n  engine-kb:", 1)[0]
    assert "python -m pytest eval/agent_eval/tests" in hermetic
