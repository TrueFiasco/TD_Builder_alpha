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

import ast
import json
import re
import sys
import types
from pathlib import Path

import pytest

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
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
    # D-A untouched. Names only: a failed `not in env` would print every value.
    assert "ANTHROPIC_API_KEY" not in sorted(env)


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


# Read on 2026-12-23 inside a desktop-app session (names only): what it sets
# beyond the CLAUDE_CODE_* family and a freshly started program does not have.
APP_SESSION_NAMES = (
    "AI_AGENT", "API_TIMEOUT_MS", "BUN_ENABLE_CRASH_REPORTING", "COREPACK_ENABLE_AUTO_PIN",
    "DISABLE_MICROCOMPACT", "GIT_ASKPASS", "GIT_CEILING_DIRECTORIES", "GIT_EDITOR",
    "GIT_TERMINAL_PROMPT", "MCP_CONNECTION_NONBLOCKING", "MCP_SERVER_CONNECTION_BATCH_SIZE",
    "NO_COLOR", "NODE_USE_SYSTEM_CA", "PYTHONDONTWRITEBYTECODE", "USE_LOCAL_OAUTH",
    "USE_STAGING_OAUTH")


def test_a_trial_gets_only_the_names_it_needs(monkeypatch):
    """Code review 2026-12-23, finding 20: a list of names to drop let the
    names above through. A name nobody listed must not arrive either, nor a
    key some other program keeps in the environment."""
    unlisted = APP_SESSION_NAMES + ("SOME_FUTURE_APP_SWITCH", "MAX_THINKING_TOKENS",
                                    "ENABLE_TOOL_SEARCH", "OTHER_SERVICE_API_KEY")
    needed = ("SYSTEMROOT", "TEMP", "HTTPS_PROXY", "NODE_EXTRA_CA_CERTS", "HF_HOME",
              "EMBEDDING_MODEL", "TD_BIN_DIR", "OMP_NUM_THREADS", "CLAUDE_CONFIG_DIR")
    for name in unlisted + needed:
        monkeypatch.setenv(name, "from-the-shell")
    env = R._subprocess_env()
    assert [n for n in unlisted if n in env] == []
    assert [n for n in needed if env.get(n) != "from-the-shell"] == []
    # The whole environment, not only the names this test knows.
    set_by_harness = set(R.TRIAL_ENV_SET)
    assert [n for n in env if n not in set_by_harness and not R.trial_keeps_env(n)] == []


# Names with a secret's form that a trial may get, and why: the CLI's own login,
# and in a live scenario the bridge's token (or the file that holds it).
SECRET_FORM = re.compile(r"TOKEN(?!IZERS_)|KEY|SECRET|PASSW|CREDENTIAL")
LOGIN = {"CLAUDE_CODE_OAUTH_TOKEN"}
BRIDGE = {"TD_API_TOKEN", "TD_API_TOKEN_FILE"}


def test_no_secret_reaches_a_trial_whatever_its_name_begins_with(monkeypatch):
    """Code review 2026-12-23, finding 37: whole families of names were kept
    (TD_, HF_, EMBEDDING_, ...), and HF_TOKEN came with them. Tried here: every
    first word on the lists and every family that was kept before."""
    listed = R.TRIAL_ENV_KEPT | R.TRIAL_ENV_KEPT_LIVE
    assert {n for n in listed if SECRET_FORM.search(n)} == LOGIN | BRIDGE
    families = {n.split("_")[0] for n in listed} | {
        "COMMONPROGRAM", "PROCESSOR", "PROGRAMFILES", "PROGRAMW", "USERDOMAIN", "LC", "XDG",
        "TD", "EMBEDDING", "RS", "UNIFIED", "HF", "TRANSFORMERS", "SENTENCE_TRANSFORMERS",
        "TOKENIZERS", "TORCH", "CUDA"}
    secrets = {f"{family}_{form}" for family in families for form in (
        "TOKEN", "API_TOKEN", "KEY", "API_KEY", "ApiKey", "SECRET", "CLIENT_SECRET",
        "PASSWORD", "TOKEN_PATH")} - BRIDGE
    for name in secrets:
        monkeypatch.setenv(name, "from-the-shell")
    upper = {n.upper() for n in secrets}
    for live in (False, True):
        assert sorted(n for n in R._subprocess_env(live) if n.upper() in upper) == []


@pytest.mark.parametrize("surface", ["offline", "live"])
def test_only_a_live_trial_gets_the_bridges_address_and_token(tmp_path, monkeypatch, surface):
    """Through the one call that starts a trial's process."""
    for name in R.TRIAL_ENV_KEPT_LIVE:
        monkeypatch.setenv(name, "from-the-shell")
    given = []

    def run(cmd, **kwargs):
        given.extend(kwargs["env"])
        return types.SimpleNamespace(stdout=_init() + "\n" + _end(), stderr="", returncode=0)

    monkeypatch.setattr(R, "_cli_exe", lambda cfg: "claude")
    monkeypatch.setattr(R, "context_leaks", lambda *a, **k: [])   # pytest's folder is under home
    monkeypatch.setattr(R.subprocess, "run", run)
    R.run_model_once({**_scenario(), "surface": surface}, tmp_path,
                     {"default_timeout_s": 5}, "m", True, {})
    assert "PATH" in {n.upper() for n in given}
    assert BRIDGE | {"TD_API_URL"} <= R.TRIAL_ENV_KEPT_LIVE
    wanted = sorted(R.TRIAL_ENV_KEPT_LIVE) if surface == "live" else []
    assert sorted(R.TRIAL_ENV_KEPT_LIVE & set(given)) == wanted


def _setting_names(*files) -> set:
    """The settings these files name: each whole string that looks like one of
    ours or of the model libraries, and each name read directly."""
    ours = re.compile(r"(?:TD|RS|EMBEDDING|UNIFIED|HF|TRANSFORMERS)(?:_[A-Z0-9]+)+")
    direct = re.compile(r"""(?:environ(?:\.get|\.setdefault)?\s*[\[(]|getenv\()\s*["']([A-Za-z0-9_]+)["']""")
    names = set()
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        names |= set(direct.findall(text)) | {
            n.value for n in ast.walk(ast.parse(text))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and ours.fullmatch(n.value)}
    return names


def test_a_trials_servers_get_every_setting_they_read_and_no_other():
    """The trial's MCP servers inherit the trial's environment. A setting they
    read and a trial drops would change a run without a word. The webserver
    folder is left out: it runs inside TouchDesigner."""
    mcp = R.REPO_ROOT / "MCP"
    live_files = {mcp / "live_server.py", *(mcp / "live_client").rglob("*.py")}
    offline_files = {f for f in mcp.rglob("*.py")
                     if not {"tests", "td-webserver"} & set(f.relative_to(mcp).parts)} - live_files
    offline = _setting_names(R.REPO_ROOT / "paths.py", *offline_files)
    live = _setting_names(*live_files)
    assert {"EMBEDDING_MODEL", "RS_BM25_TOP", "TD_BIN_DIR", "TD_ANSWER_MAX_BYTES"} <= offline
    assert sorted(offline - R.TRIAL_ENV_KEPT) == []
    assert sorted(live - offline - R.TRIAL_ENV_KEPT_LIVE) == []
    ours = {n for n in R.TRIAL_ENV_KEPT | R.TRIAL_ENV_KEPT_LIVE
            if n.startswith(("TD_", "RS_", "EMBEDDING_", "UNIFIED_"))}
    assert sorted(ours - offline - live) == []


def test_a_slow_server_start_gets_two_minutes_and_the_cli_stays_one_version(monkeypatch):
    """Round 2, one trial: the td-builder server needed more than Claude
    Code's 30 seconds, the CLI booked it as failed and the model worked
    without a single tool. And no CLI update in the middle of a round."""
    monkeypatch.setenv("MCP_TIMEOUT", "5")
    monkeypatch.delenv("DISABLE_AUTOUPDATER", raising=False)
    env = R._subprocess_env()
    assert env["MCP_TIMEOUT"] == "120000"
    assert env["DISABLE_AUTOUPDATER"] == "1"


def test_the_clis_own_no_such_tool_answer_is_no_sign_of_a_server(tmp_path):
    """The server never connected and the model called a td-builder tool by
    name (the skill's text names them). Claude Code answers such a call
    itself; the trial was booked as the model's FAIL."""
    call = {"type": "assistant", "message": {"id": "m1", "content": [
        {"type": "tool_use", "id": "t1", "name": "mcp__td-builder__td_validate", "input": {}}]}}
    answer = {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "is_error": True,
         "content": "<tool_use_error>Error: No such tool available: "
                    "mcp__td-builder__td_validate</tool_use_error>"}]}}
    failed = _init(mcp_servers=[{"name": "td-builder", "status": "failed"}])
    run = S.parse_stream_json([failed, json.dumps(call), json.dumps(answer), _end()])
    assert run.connection_evidence is None
    assert S.score_scenario(_scenario(), run, tmp_path).verdict == "ERROR"
    # An error the server itself sent still proves it was there.
    answer["message"]["content"][0]["content"] = "Error: design is missing"
    run = S.parse_stream_json([failed, json.dumps(call), json.dumps(answer), _end()])
    assert run.connection_evidence == "tool_result"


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


# That these tests run on every pull request is checked in
# tests/unit/test_ci_eval_steps.py: here, it ran only inside the step it
# guards (code review 2026-12-23, range 2, nit 16).
