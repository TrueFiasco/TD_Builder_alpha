#!/usr/bin/env python3
r"""What would a model-lane trial's model see? Answered with no model, free.

Runs the real `claude -p` with the harness's own command for one arm, but
points it at a local stand-in for the Messages API (ANTHROPIC_BASE_URL =
127.0.0.1, a fake API key): no request leaves this machine and no real
credential is used. The stand-in records each request body (never headers)
and plays a scripted stand-in model, so the CLI really executes the scripted
calls. Then it reports:

  * whether auto-memory text (the maintainer's MEMORY.md) is in the context
  * whether the model has a Skill tool, and which skills it is shown
  * skill arm: whether each staged skill is listed WITH its description (Claude
    Code cuts descriptions when the skill list is too long, and says nothing)
  * skill arm: whether each staged skill loads FROM the trial's skills folder,
    and whether each skill in ~/.claude/skills can be loaded (it must not)
  * skill arm: whether the model can Read every Markdown file of each staged
    skill (one scripted Read per file)
  * files above the trial that would add context (run_agent_eval refuses
    those trials, in every arm)
  * which plugins load (Claude Code's own "@builtin" ones are expected; one
    from the user's settings or a claude.ai sync is a leak) and whether any
    hook runs (the CLI is run with --include-hook-events)
  * a second run with a stand-in USER config folder (CLAUDE_CONFIG_DIR, a
    temporary folder) whose settings.json hooks every event with an echo of a
    random marker, and a scripted tool call: no hook may run and the marker
    may reach no request. The real user settings are never touched.
  * the names in this shell's environment that an offline trial does not get
    (names only). One your machine needs belongs in run_agent_eval.TRIAL_ENV_KEPT,
    written out; a secret does not.

  py -3.11 eval/agent_eval/preflight.py                           # today's gate arm
  py -3.11 eval/agent_eval/preflight.py --config bare --no-experts
  py -3.11 eval/agent_eval/preflight.py --config skills --skill-dir Agents/td-builder-howto

Exit 0 when nothing leaks, 1 when something does. Run it after a Claude Code
update and before spending model allowance on an A/B round (AB_GUIDANCE.md).
It starts no MCP server (empty config), so it says nothing about the tools.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AGENT_EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(AGENT_EVAL_DIR))
import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402

MEMORY_MARKER = "(user's auto-memory"     # how the CLI introduces MEMORY.md
BUILTIN_PLUGIN_SUFFIX = "@builtin"         # init event: Claude Code's own plugins
# The hook events the stand-in user config hooks (ticket 67): the ones that run
# in a one-prompt trial with one tool call. SessionStart and UserPromptSubmit
# output becomes context; PreToolUse/PostToolUse/Stop run around the call.
PROBE_HOOK_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
                     "Stop")
LISTING_MARKER = "skills are available for use with the Skill tool"
_LISTED_RE = re.compile(r"^- ([A-Za-z0-9][A-Za-z0-9:_.-]*)(?::|$)", re.MULTILINE)


# ---------------------------------------------------------------------------
# the stand-in API + scripted model
# ---------------------------------------------------------------------------
def _sse(step: dict, model: str, k: int) -> bytes:
    evs = [("message_start", {"type": "message_start", "message": {
        "id": f"msg_preflight{k}", "type": "message", "role": "assistant", "model": model,
        "content": [], "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1}}})]
    if "tool" in step:
        block = {"type": "tool_use", "id": f"toolu_preflight{k}", "name": step["tool"],
                 "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(step["input"])}
        stop = "tool_use"
    else:
        block, delta = {"type": "text", "text": ""}, {"type": "text_delta",
                                                      "text": step["text"]}
        stop = "end_turn"
    evs += [("content_block_start", {"type": "content_block_start", "index": 0,
                                     "content_block": block}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": delta}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {
                "stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}}),
            ("message_stop", {"type": "message_stop"})]
    return "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in evs).encode()


def start_stand_in(script: list, main_model: str):
    """(server, port, requests): main-loop requests (those for the trial's
    model; side requests use another) get the next scripted step; anything
    else gets an error or a final text. A main request need not carry tools:
    with no MCP server and only ToolSearch it carries none."""
    requests, steps, counter = [], list(script), [0]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            try:
                req = json.loads(body or b"{}")
            except ValueError:
                req = {}
            requests.append({"path": self.path, "body": req})
            if "/messages" not in self.path or "count_tokens" in self.path:
                return self._send(400, "application/json", json.dumps({
                    "type": "error", "error": {"type": "invalid_request_error",
                                               "message": "preflight stand-in"}}).encode())
            counter[0] += 1
            main = req.get("model") == main_model
            step = steps.pop(0) if (main and steps) else {"text": "done"}
            self._send(200, "text/event-stream",
                       _sse(step, req.get("model") or "stand-in", counter[0]))

        def do_GET(self):
            self._send(404, "application/json", b"{}")

        def _send(self, code, ctype, data):
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1], requests


# ---------------------------------------------------------------------------
# reading what the CLI sent and did
# ---------------------------------------------------------------------------
def _texts(body: dict) -> tuple[str, str]:
    system = body.get("system")
    sys_text = "\n".join(b.get("text", "") for b in system) if isinstance(system, list) \
        else (system or "")
    msg_texts = []
    for m in body.get("messages") or []:
        content = m.get("content")
        for part in (content if isinstance(content, list) else [{"text": content}]):
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                msg_texts.append(part["text"])
    return sys_text, "\n".join(msg_texts)


def _init_event(transcript_lines: list) -> dict:
    for ln in transcript_lines:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "system" and ev.get("subtype") == "init":
            return ev
    return {}


def _hooks_run(transcript_lines: list) -> list:
    """Hook events that ran (the CLI's --include-hook-events lines)."""
    out = set()
    for ln in transcript_lines:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "system" \
                and str(ev.get("subtype", "")).startswith("hook_"):
            out.add(ev.get("hook_event") or ev.get("hook_name") or "?")
    return sorted(out)


def analyse(first_request: dict | None, transcript_lines: list,
            skills_root: Path | None, staged: list, user_skills: list, *,
            staged_files: list = (), requests: list | None = None,
            hook_marker: str | None = None) -> dict:
    """The verdict from the first main-loop request body and the transcript.
    `staged_files`: the skill files the script read ("<skill>/<path>").
    `requests` (every request body) and `hook_marker` (the stand-in user
    config's marker): whether a hook's output reached any request."""
    body = (first_request or {}).get("body") or {}
    sys_text, msg_text = _texts(body)
    listed, block = [], ""
    i = msg_text.find(LISTING_MARKER)
    if i >= 0:
        block = msg_text[i:].split("</system-reminder>", 1)[0]
        listed = _LISTED_RE.findall(block)
    tools = [t.get("name") for t in body.get("tools") or []]
    run = S.parse_stream_json(transcript_lines)
    loads = S.guidance_uptake(run, skills_root)["skill_loads"]
    no_description = [n for n in staged
                      if not re.search(rf"^- {re.escape(n)}: *\S", block, re.MULTILINE)]
    staged_ok = {name: any(x["skill"] == name and x.get("from_trial_skills") for x in loads)
                 for name in staged}
    unread = _unread_files(run, skills_root, staged_files)
    user_loaded = sorted({x["skill"] for x in loads
                          if x["ok"] and x["skill"] in user_skills and x["skill"] not in staged})
    plugins = [p for p in (_init_event(transcript_lines).get("plugins") or [])
               if isinstance(p, dict)]
    builtin = sorted(p.get("name") or "?" for p in plugins
                     if str(p.get("source", "")).endswith(BUILTIN_PLUGIN_SUFFIX))
    loaded = sorted(p.get("source") or p.get("name") or "?" for p in plugins
                    if not str(p.get("source", "")).endswith(BUILTIN_PLUGIN_SUFFIX))
    report = {
        "request_seen": first_request is not None,
        "auto_memory_in_context": MEMORY_MARKER in sys_text + msg_text
        or bool(run.auto_memory_path),
        "skill_tool": "Skill" in tools,
        "skills_listed": listed,
        "plugin_skills_listed": [n for n in listed if ":" in n],
        "user_skills_listed": [n for n in listed if n in user_skills and n not in staged],
        "staged_loaded_from_trial": staged_ok,
        "staged_without_description": no_description,
        "staged_files_read": [f for f in staged_files if f not in unread],
        "staged_files_not_read": unread,
        "skill_list_chars": len(block),
        "user_skills_loadable": user_loaded,
        "builtin_plugins": builtin,
        "plugins_loaded": loaded,
        "hooks_run": _hooks_run(transcript_lines),
    }
    if hook_marker is not None:
        # The whole body, not only its text parts: a tool hook's output may
        # sit inside a tool_result. The marker is random, so a hit is a hit.
        report["hook_output_in_context"] = any(
            hook_marker in json.dumps((r or {}).get("body") or {})
            for r in (requests or []))
    leaks = []
    if not report["request_seen"]:
        leaks.append("no request reached the stand-in: nothing was checked")
    if report["auto_memory_in_context"]:
        leaks.append("auto-memory (MEMORY.md) is in the model's context")
    if not skills_root and (report["skill_tool"] or listed):
        leaks.append("the model has a Skill tool or a skill list outside the skill arm")
    if report["plugin_skills_listed"] or report["user_skills_listed"]:
        leaks.append("user or plugin skills are shown to the model")
    if user_loaded:
        leaks.append(f"user skills can be loaded: {user_loaded}")
    if skills_root and not all(staged_ok.values()):
        leaks.append(f"a staged skill did not load from the trial: {staged_ok}")
    if unread:
        leaks.append("the model cannot read these files of a staged skill: "
                     + "; ".join(f"{f} ({why})" for f, why in unread.items()))
    if skills_root and no_description:
        leaks.append("a staged skill is listed without its description, so the arm tests "
                     f"less than the skill: {no_description} (skill list {len(block)} characters)")
    if loaded:
        leaks.append(f"plugins from user settings or a claude.ai sync load: {loaded}")
    if report["hooks_run"]:
        leaks.append(f"hooks from settings run in the trial: {report['hooks_run']}")
    if report.get("hook_output_in_context"):
        leaks.append("hook output from user settings reached the model's context")
    report["leaks"] = leaks
    return report


def _unread_files(run, skills_root: Path | None, files) -> dict:
    """{file: why} for the skill files whose scripted Read brought no content."""
    answers = {S.skill_file_name(tc.args.get("file_path"), skills_root): tc
               for tc in run.builtin_calls if tc.name == "Read"} if files else {}
    out = {}
    for f in files:
        tc = answers.get(f)
        if tc is None or not tc.result_text:
            out[f] = "no answer to the Read"
        elif not tc.ok:
            out[f] = "Claude Code answered: " + " ".join(tc.result_text.split())[:160]
    return out


def script_for(staged: list, staged_files: list, user_skills: list,
               skills_root: Path) -> list:
    """The skill arm's scripted calls: load each staged skill, read each of its
    Markdown files (by absolute path, as the model builds it from the skill's
    "Base directory" line), then try to load each of the user's own skills."""
    return ([{"tool": "Skill", "input": {"skill": n}} for n in staged]
            + [{"tool": "Read", "input": {"file_path": str(skills_root / f)}}
               for f in staged_files]
            + [{"tool": "Skill", "input": {"skill": n}} for n in user_skills
               if n not in staged])


def write_stand_in_user_config(folder: Path, marker: str) -> Path:
    """A stand-in user config folder (for CLAUDE_CONFIG_DIR) whose settings.json
    hooks each PROBE_HOOK_EVENTS event with `echo <marker>-<event>` (valid in
    the shells Claude Code runs hooks in). Returns the folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    hooks = {ev: [{"matcher": "*", "hooks": [
        {"type": "command", "command": f"echo {marker}-{ev}"}]}] for ev in PROBE_HOOK_EVENTS}
    (folder / "settings.json").write_text(json.dumps({"hooks": hooks}, indent=2),
                                          encoding="utf-8")
    return folder


def user_skill_names(home: Path | None = None) -> list:
    d = (home or Path.home()) / ".claude" / "skills"
    return sorted(p.name for p in d.iterdir() if (p / "SKILL.md").is_file()) \
        if d.is_dir() else []


# ---------------------------------------------------------------------------
def _run_cli(arm: "R.Arm", cfg: dict, trial: Path, script: list, timeout_s: int,
             config_dir: Path | None = None) -> tuple:
    """One CLI run of the arm's harness command against the stand-in:
    (first main-loop request, every request, transcript lines)."""
    work = trial / "work"
    cwd = trial / R.SKILLS_HOME if arm.skills else work
    mcp = trial / "mcp.empty.json"
    srv, port, requests = start_stand_in(script, cfg["model_id"])
    cmd = R.model_cli_command(R._cli_exe(cfg), cfg["model_id"], mcp, {"id": "preflight"},
                              False, arm.guided, skills=arm.skills, experts=arm.experts,
                              run_dir=work) + ["--include-hook-events"]
    env = R._subprocess_env()
    env.update({"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
                "ANTHROPIC_API_KEY": "sk-ant-preflight-not-a-real-key",
                "CLAUDE_CODE_MAX_RETRIES": "0"})
    if config_dir is not None:
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    try:
        proc = subprocess.run(cmd, input="Preflight check: reply with one word.",
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=str(cwd), env=env, timeout=timeout_s)
        stdout = proc.stdout or ""
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) \
            else (e.stdout or "")
    finally:
        srv.shutdown()
    first = next((r for r in requests
                  if (r["body"] or {}).get("model") == cfg["model_id"]), None)
    return first, list(requests), stdout.splitlines()


def preflight(arm: "R.Arm", timeout_s: int = 180, keep: bool = False) -> dict:
    cfg = R.load_config()
    trial = R.RUNS_DIR / f"_preflight-{time.strftime('%Y%m%d-%H%M%S')}" / "probe"
    work = trial / "work"
    work.mkdir(parents=True)
    staged = sorted(Path(d).name for d in arm.skill_dirs) if arm.skills else []
    staged_files = R.identity_mod.skill_markdown_files(arm.skill_dirs) if arm.skills else []
    if arm.skills:
        R.stage_skills(arm.skill_dirs, trial)
    skills_root = R.skills_root_for(trial) if arm.skills else None
    (trial / "mcp.empty.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    users = user_skill_names()
    script = script_for(staged, staged_files, users, skills_root) if arm.skills else []
    script.append({"text": "done"})
    first, _, lines = _run_cli(arm, cfg, trial, script, timeout_s)
    report = analyse(first, lines, skills_root, staged, users, staged_files=staged_files)

    # The same command with hooks on every event in a stand-in user config,
    # and one tool call so the tool hooks have something to run around.
    marker = f"PREFLIGHT-HOOK-{uuid.uuid4().hex[:12]}"
    conf = write_stand_in_user_config(trial.parent / "user_config", marker)
    probe_script = [{"tool": "ToolSearch", "input": {"query": "select:Read"}},
                    {"text": "done"}]
    p_first, p_requests, p_lines = _run_cli(arm, cfg, trial, probe_script, timeout_s,
                                            config_dir=conf)
    probe = analyse(p_first, p_lines, skills_root, [], [], requests=p_requests,
                    hook_marker=marker)
    report["user_settings_probe"] = {k: probe[k] for k in (
        "request_seen", "hooks_run", "hook_output_in_context", "plugins_loaded")}
    report["leaks"] += [f"stand-in user settings: {x}" for x in probe["leaks"]
                        if "hook" in x or "plugins" in x or "nothing was checked" in x]

    report.update({"arm": arm.describe(), "cli_version": R.identity_mod.cli_version(
        cfg.get("cli", "claude")), "context_files_above_trial":
        R.context_leaks(trial, files=R.context_files_for(arm.skills)),
        "shell_names_dropped": sorted(n for n in os.environ if not R.trial_keeps_env(n))})
    if report["context_files_above_trial"]:
        report["leaks"].append("files above the trial would add context: "
                               f"{report['context_files_above_trial']}")
    if not keep:
        shutil.rmtree(trial.parent, ignore_errors=True)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="free check of what a trial's model sees")
    ap.add_argument("--config", choices=["guided", "bare", "skills"], default="guided")
    ap.add_argument("--skill-dir", action="append", default=None)
    ap.add_argument("--no-experts", action="store_true")
    ap.add_argument("--keep", action="store_true", help="keep the probe folder under runs/")
    ap.add_argument("--allow-env-file", action="store_true",
                    help="go on although a .env in this checkout gives every trial's server settings")
    args = ap.parse_args(argv)
    args.lane, args.capture_baseline = "model", False
    err = R.arm_args_error(args)
    if err:
        ap.error(err)
    env_error = R.env_file_error(args.allow_env_file)
    if env_error:
        print(f"PREFLIGHT STOPPED: {env_error}", file=sys.stderr)
        return 1
    report = preflight(R.arm_from_args(args), keep=args.keep)
    report.update(R.env_file_identity())
    print(json.dumps(report, indent=2))
    print("\nPREFLIGHT " + ("OK: nothing outside the arm reaches the model"
                            if not report["leaks"] else "LEAK: " + "; ".join(report["leaks"])),
          file=sys.stderr)
    return 1 if report["leaks"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
