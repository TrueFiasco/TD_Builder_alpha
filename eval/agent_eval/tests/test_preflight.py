#!/usr/bin/env python3
"""preflight.py's verdict: what reached the model, read from the request body
the CLI sent to the stand-in API and from the transcript.

The bodies below have the shape CLI 2.1.283 sent on 2026-12-18 (the memory
and skill-list reminders are quoted from those requests, paths replaced).
The stand-in itself is exercised end to end by a short local loop at the end
(no CLI). No KB, no model. Run:
py -3.11 -m pytest eval/agent_eval/tests/test_preflight.py -q
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT_EVAL_DIR))

import preflight as P  # noqa: E402

MEMORY_REMINDER = ("<system-reminder>\nCodebase and user instructions are shown below.\n\n"
                   "Contents of C:\\u\\.claude\\projects\\r\\memory\\MEMORY.md (user's "
                   "auto-memory, persists across conversations):\n\n# Memory index\n"
                   "</system-reminder>")
LISTING = ("<system-reminder>\nThe following skills are available for use with the Skill "
           "tool:\n\n- td-builder-howto: Load when working in or with the TD Builder\n"
           "- mattpocock-skills:tdd\n- td-tutorial-captures\n"
           "- dataviz: Use this skill whenever you are about to create ANY chart\n"
           "</system-reminder>")


def _req(*texts, tools=("ToolSearch",)):
    return {"path": "/v1/messages", "body": {
        "system": [{"type": "text", "text": "You are Claude Code."}],
        "tools": [{"name": t} for t in tools],
        "messages": [{"role": "user", "content": [{"type": "text", "text": t}
                                                  for t in texts]}]}}


def _init(**kw):
    ev = {"type": "system", "subtype": "init", "tools": ["ToolSearch"], "skills": []}
    ev.update(kw)
    return json.dumps(ev)


def _load(mid, tid, name, base=None, ok=True):
    lines = [json.dumps({"type": "assistant", "message": {"id": mid, "content": [
        {"type": "tool_use", "id": tid, "name": "Skill", "input": {"skill": name}}]}}),
             json.dumps({"type": "user", "message": {"content": [
                 {"type": "tool_result", "tool_use_id": tid, "is_error": not ok,
                  "content": [{"type": "text", "text": "Launching skill: " + name if ok
                               else f"Unknown skill: {name}"}]}]}})]
    if base:
        lines.append(json.dumps({"type": "user", "isSynthetic": True, "message": {
            "content": [{"type": "text", "text": f"Base directory for this skill: {base}\n\nx"}]}}))
    return lines


def test_todays_arm_clean():
    r = P.analyse(_req("Say hi."), [_init()], None, [], ["td-builder-howto"])
    assert r["leaks"] == [] and r["skill_tool"] is False and r["skills_listed"] == []


def test_memory_in_the_first_message_is_a_leak():
    r = P.analyse(_req(MEMORY_REMINDER, "Say hi."), [_init()], None, [], [])
    assert r["auto_memory_in_context"] and any("auto-memory" in x for x in r["leaks"])
    r = P.analyse(_req("Say hi."), [_init(memory_paths={"auto": "C:/m/"})], None, [], [])
    assert r["auto_memory_in_context"]


def test_no_request_means_nothing_was_checked():
    r = P.analyse(None, [], None, [], [])
    assert any("nothing was checked" in x for x in r["leaks"])


def test_skill_arm_clean(tmp_path):
    root = tmp_path / "skills_home" / ".claude" / "skills"
    listing = LISTING.replace("- mattpocock-skills:tdd\n- td-tutorial-captures\n", "")
    lines = [_init(tools=["ToolSearch", "Skill", "Read"]),
             *_load("m1", "t1", "td-builder-howto", base=str(root / "td-builder-howto")),
             *_load("m2", "t2", "td-tutorial-captures", ok=False)]
    r = P.analyse(_req(listing, tools=("Skill", "Read")), lines, root, ["td-builder-howto"],
                  ["td-builder-howto", "td-tutorial-captures"])
    assert r["skills_listed"] == ["td-builder-howto", "dataviz"]
    assert r["staged_loaded_from_trial"] == {"td-builder-howto": True}
    assert r["user_skills_loadable"] == [] and r["leaks"] == []


def test_a_staged_skill_listed_without_its_description_fails(tmp_path):
    """CLI 2.1.354, 2026-12-23: with the desktop app's extra bundled skills the
    list passed its size limit and the staged skill came through as a bare
    name; it still loads when asked for, so only the list shows the fault."""
    root = tmp_path / "skills_home" / ".claude" / "skills"
    listing = ("The following skills are available for use with the Skill tool:\n\n"
               "- td-builder-howto\n- dataviz: Use this skill for ANY chart\n</system-reminder>")
    lines = [_init(tools=["ToolSearch", "Skill", "Read"]),
             *_load("m1", "t1", "td-builder-howto", base=str(root / "td-builder-howto"))]

    def report(text):
        return P.analyse(_req(text, tools=("Skill", "Read")), lines, root,
                         ["td-builder-howto"], ["td-builder-howto"])
    cut = report(listing)
    assert cut["staged_loaded_from_trial"] == {"td-builder-howto": True}
    assert cut["staged_without_description"] == ["td-builder-howto"]
    assert len(cut["leaks"]) == 1 and "without its description" in cut["leaks"][0]
    whole = report(listing.replace("- td-builder-howto\n", "- td-builder-howto: Load when\n"))
    assert whole["staged_without_description"] == [] and whole["leaks"] == []
    assert whole["skill_list_chars"] > cut["skill_list_chars"] > 0


def _read(mid, tid, path, text, ok=True):
    return [json.dumps({"type": "assistant", "message": {"id": mid, "content": [
        {"type": "tool_use", "id": tid, "name": "Read", "input": {"file_path": str(path)}}]}}),
            json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": tid, "is_error": not ok,
                 "content": text}]}})]


def test_a_staged_file_the_model_cannot_read_fails(tmp_path):
    """The two answers are the ones CLI 2.1.354 gave on 2026-12-23 for a file
    under a Read deny rule and for a file that is not there."""
    root = tmp_path / "skills_home" / ".claude" / "skills"
    core = root / "td-builder-howto"
    listing = LISTING.replace("- mattpocock-skills:tdd\n- td-tutorial-captures\n", "")
    files = [f"td-builder-howto/{n}" for n in ("SKILL.md", "glsl.md", "live.md", "ui.md")]
    start = [_init(tools=["ToolSearch", "Skill", "Read"]),
             *_load("m1", "t1", "td-builder-howto", base=str(core)),
             *_read("m2", "t2", core / "SKILL.md", "1\t# Core")]

    def report(*more):
        return P.analyse(_req(listing, tools=("Skill", "Read")), [*start, *more], root,
                         ["td-builder-howto"], [], staged_files=files)
    good = report(*_read("m3", "t3", core / "glsl.md", "1\t# GLSL"),
                  *_read("m4", "t4", core / "live.md", "1\t# Live"),
                  *_read("m5", "t5", core / "ui.md", "1\t# UI"))
    assert good["staged_files_read"] == files and good["staged_files_not_read"] == {}
    assert good["leaks"] == []

    bad = report(*_read("m3", "t3", core / "glsl.md",
                        "<tool_use_error>File is in a directory that is denied by your "
                        "permission settings.</tool_use_error>", ok=False),
                 *_read("m4", "t4", core / "live.md", "File does not exist.", ok=False))
    assert bad["staged_files_read"] == ["td-builder-howto/SKILL.md"]
    leak, = bad["leaks"]
    assert "cannot read these files of a staged skill" in leak
    assert "td-builder-howto/glsl.md (Claude Code answered: <tool_use_error>File is in a " \
        "directory that is denied" in leak
    assert "td-builder-howto/live.md (Claude Code answered: File does not exist.)" in leak
    assert "td-builder-howto/ui.md (no answer to the Read)" in leak


def test_the_script_reads_every_markdown_file_of_each_staged_skill(tmp_path):
    for rel in ("core/SKILL.md", "core/glsl.md", "core/more/deep.md", "core/tool.py",
                "core/__pycache__/x.md", "second/SKILL.md"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x", encoding="utf-8")
    files = P.R.identity_mod.skill_markdown_files([tmp_path / "second", tmp_path / "core"])
    assert files == ["core/SKILL.md", "core/glsl.md", "core/more/deep.md", "second/SKILL.md"]
    root = tmp_path / "root"
    script = P.script_for(["core", "second"], files, ["mine", "core"], root)
    assert [s["input"].get("skill") for s in script if s["tool"] == "Skill"] == [
        "core", "second", "mine"]
    assert [Path(s["input"]["file_path"]) for s in script if s["tool"] == "Read"] == [
        root / f for f in files]


def test_skill_arm_with_user_and_plugin_skills_leaks(tmp_path):
    root = tmp_path / "skills_home" / ".claude" / "skills"
    user = tmp_path / "u" / ".claude" / "skills"     # absolute on every OS
    lines = [_init(tools=["ToolSearch", "Skill", "Read"]),
             *_load("m1", "t1", "td-builder-howto", base=str(user / "td-builder-howto")),
             *_load("m2", "t2", "td-tutorial-captures", base=str(user / "td-tutorial-captures"))]
    r = P.analyse(_req(LISTING, tools=("Skill", "Read")), lines, root, ["td-builder-howto"],
                  ["td-builder-howto", "td-tutorial-captures"])
    assert r["plugin_skills_listed"] == ["mattpocock-skills:tdd"]
    assert r["user_skills_listed"] == ["td-tutorial-captures"]
    assert r["staged_loaded_from_trial"] == {"td-builder-howto": False}
    assert r["user_skills_loadable"] == ["td-tutorial-captures"]
    assert len(r["leaks"]) == 3


def test_skill_tool_outside_the_skill_arm_is_a_leak():
    r = P.analyse(_req(LISTING, tools=("Skill",)), [_init()], None, [], [])
    assert any("outside the skill arm" in x for x in r["leaks"])


def test_stand_in_plays_the_script_and_records_bodies():
    srv, port, requests = P.start_stand_in([{"tool": "Skill", "input": {"skill": "a"}}], "m")
    try:
        def post(body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/messages?beta=true",
                                         data=json.dumps(body).encode(), method="POST")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=10) as r:                 # never via a proxy
                return r.read().decode()
        side = post({"model": "small-fast", "messages": []})          # not the trial's model
        first = post({"model": "m", "messages": []})                   # no tools needed
        second = post({"model": "m", "tools": [{"name": "Skill"}], "messages": []})
    finally:
        srv.shutdown()
    assert '"name": "Skill"' in first and '{\\"skill\\": \\"a\\"}' in first
    assert '"stop_reason": "tool_use"' in first
    assert '"text": "done"' in second and '"stop_reason": "end_turn"' in second
    assert '"text": "done"' in side
    assert [r["body"]["model"] for r in requests] == ["small-fast", "m", "m"]


def test_user_skill_names(tmp_path):
    d = tmp_path / ".claude" / "skills"
    (d / "a").mkdir(parents=True)
    (d / "a" / "SKILL.md").write_text("x", encoding="utf-8")
    (d / "synced" / "bucket").mkdir(parents=True)
    assert P.user_skill_names(tmp_path) == ["a"]
    assert P.user_skill_names(tmp_path / "nowhere") == []


# ---------------------------------------------------------------------------
# user settings: plugins and hooks (ticket 67). Shapes from CLI 2.1.354,
# 2026-12-23: the init event lists each plugin with its source; with
# --include-hook-events each hook that runs adds hook_started/hook_response.
# ---------------------------------------------------------------------------
BUILTIN = {"name": "cc-plugin-verbs", "source": "cc-plugin-verbs@builtin", "path": "builtin"}
USER_PLUGIN = {"name": "mattpocock-skills", "source": "mattpocock-skills@mattpocock",
               "path": "C:\\u\\.claude\\plugins\\cache\\mattpocock\\mattpocock-skills\\1.2.0"}
SYNCED = {"name": "cowork-plugin-management", "source": "cowork-plugin-management@synced",
          "path": "C:\\u\\x\\cowork-plugin-management"}


def _hook(event, name=None):
    return [json.dumps({"type": "system", "subtype": sub, "hook_event": event,
                        "hook_name": name or event, "hook_id": "h"})
            for sub in ("hook_started", "hook_response")]


def test_builtin_plugins_alone_are_not_a_leak():
    r = P.analyse(_req("Say hi."), [_init(plugins=[BUILTIN])], None, [], [])
    assert r["builtin_plugins"] == ["cc-plugin-verbs"]
    assert r["plugins_loaded"] == [] and r["leaks"] == []


def test_user_and_synced_plugins_are_a_leak():
    r = P.analyse(_req("Say hi."), [_init(plugins=[USER_PLUGIN, BUILTIN, SYNCED])],
                  None, [], [])
    assert r["plugins_loaded"] == ["cowork-plugin-management@synced",
                                   "mattpocock-skills@mattpocock"]
    assert any("plugins" in x for x in r["leaks"])


def test_a_hook_that_runs_is_a_leak():
    lines = [_init(), *_hook("SessionStart", "SessionStart:startup"), *_hook("Stop")]
    r = P.analyse(_req("Say hi."), lines, None, [], [])
    assert r["hooks_run"] == ["SessionStart", "Stop"]
    assert any("hooks" in x for x in r["leaks"])


def test_hook_output_in_any_request_is_a_leak():
    later = _req("Say hi.", "MARK123-PostToolUse")
    r = P.analyse(_req("Say hi."), [_init()], None, [], [],
                  requests=[_req("Say hi."), later], hook_marker="MARK123")
    assert r["hook_output_in_context"] is True
    assert any("hook output" in x for x in r["leaks"])
    r = P.analyse(_req("Say hi."), [_init()], None, [], [],
                  requests=[_req("Say hi.")], hook_marker="MARK123")
    assert r["hook_output_in_context"] is False and r["leaks"] == []


def test_stand_in_user_config_hooks_every_event_with_the_marker(tmp_path):
    conf = P.write_stand_in_user_config(tmp_path / "config", "MARK123")
    hooks = json.loads((conf / "settings.json").read_text(encoding="utf-8"))["hooks"]
    assert set(P.PROBE_HOOK_EVENTS) <= set(hooks)
    for event, groups in hooks.items():
        (cmd,) = [h["command"] for g in groups for h in g["hooks"]]
        assert "MARK123" in cmd and event in cmd
