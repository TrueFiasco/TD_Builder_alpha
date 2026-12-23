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
  * skill arm: files above the trial that would add context (run_agent_eval
    refuses those trials)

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
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AGENT_EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(AGENT_EVAL_DIR))
import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402

MEMORY_MARKER = "(user's auto-memory"     # how the CLI introduces MEMORY.md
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


def analyse(first_request: dict | None, transcript_lines: list,
            skills_root: Path | None, staged: list, user_skills: list) -> dict:
    """The verdict from the first main-loop request body and the transcript."""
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
    user_loaded = sorted({x["skill"] for x in loads
                          if x["ok"] and x["skill"] in user_skills and x["skill"] not in staged})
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
        "skill_list_chars": len(block),
        "user_skills_loadable": user_loaded,
    }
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
    if skills_root and no_description:
        leaks.append("a staged skill is listed without its description, so the arm tests "
                     f"less than the skill: {no_description} (skill list {len(block)} characters)")
    report["leaks"] = leaks
    return report


def user_skill_names(home: Path | None = None) -> list:
    d = (home or Path.home()) / ".claude" / "skills"
    return sorted(p.name for p in d.iterdir() if (p / "SKILL.md").is_file()) \
        if d.is_dir() else []


# ---------------------------------------------------------------------------
def preflight(arm: "R.Arm", timeout_s: int = 180, keep: bool = False) -> dict:
    cfg = R.load_config()
    trial = R.RUNS_DIR / f"_preflight-{time.strftime('%Y%m%d-%H%M%S')}" / "probe"
    work = trial / "work"
    work.mkdir(parents=True)
    staged = sorted(Path(d).name for d in arm.skill_dirs) if arm.skills else []
    cwd = R.stage_skills(arm.skill_dirs, trial) if arm.skills else work
    skills_root = R.skills_root_for(trial) if arm.skills else None
    mcp = trial / "mcp.empty.json"
    mcp.write_text('{"mcpServers": {}}', encoding="utf-8")
    users = user_skill_names()
    script = []
    if arm.skills:
        script += [{"tool": "Skill", "input": {"skill": n}} for n in staged]
        script += [{"tool": "Skill", "input": {"skill": n}} for n in users if n not in staged]
    script.append({"text": "done"})
    srv, port, requests = start_stand_in(script, cfg["model_id"])
    cmd = R.model_cli_command(R._cli_exe(cfg), cfg["model_id"], mcp, {"id": "preflight"},
                              False, arm.guided, skills=arm.skills, experts=arm.experts,
                              run_dir=work)
    env = R._subprocess_env()
    env.update({"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
                "ANTHROPIC_API_KEY": "sk-ant-preflight-not-a-real-key",
                "CLAUDE_CODE_MAX_RETRIES": "0"})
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
    report = analyse(first, stdout.splitlines(), skills_root, staged, users)
    report.update({"arm": arm.describe(), "cli_version": R.identity_mod.cli_version(
        cfg.get("cli", "claude")), "context_files_above_trial":
        R.context_leaks(trial) if arm.skills else None})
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
    args = ap.parse_args(argv)
    args.lane, args.capture_baseline = "model", False
    err = R.arm_args_error(args)
    if err:
        ap.error(err)
    report = preflight(R.arm_from_args(args), keep=args.keep)
    print(json.dumps(report, indent=2))
    print("\nPREFLIGHT " + ("OK: nothing outside the arm reaches the model"
                            if not report["leaks"] else "LEAK: " + "; ".join(report["leaks"])),
          file=sys.stderr)
    return 1 if report["leaks"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
