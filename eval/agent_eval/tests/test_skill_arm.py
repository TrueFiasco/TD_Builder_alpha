#!/usr/bin/env python3
"""The A/B skill arm of the model lane, and the guidance-uptake record.

--config skills copies named skill folders into each trial's own
skills_home/.claude/skills/, runs the CLI from that skills home with the Skill
tool on and only project settings loaded, and pastes nothing. Every model-lane
trial (any arm) records which skills were offered and loaded and every
get_expert_prompt call, in score.json advisory.guidance.

The transcript shapes below are the ones CLI 2.1.283 produced on 2026-12-18
when driven by a scripted stand-in model through a local stand-in API (no
real model): a skill load is a `Skill` tool_use with {"skill": name}, its
tool_result says "Launching skill: name", and a synthetic user message follows
that starts "Base directory for this skill: <folder>".

The stand-in runner replaces subprocess.run: no KB, no model, no CLI, no
TouchDesigner.
Run: py -3.11 -m pytest eval/agent_eval/tests/test_skill_arm.py -q
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_EVAL_DIR.parents[1]
for p in (str(AGENT_EVAL_DIR), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import identity as I  # noqa: E402
import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402

EXPERT = S.MCP_PREFIX + S.EXPERT_TOOL


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _scenario(**extra):
    sc = {"id": "sx_skill", "version": 1, "prompt": "Build into {{RUN_DIR}}",
          "expect": {"trace": [{"tool_called": "td_build_project"}], "artifact": {},
                     "response": {}, "validate": None}}
    sc.update(extra)
    return sc


def _skill(tmp_path, name="td-builder-howto", body="# Working in TD Builder\n",
           extra_files=None):
    d = tmp_path / "skills_src" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_bytes(                        # LF exactly, on any OS
        f"---\nname: {name}\ndescription: x\n---\n{body}".encode("utf-8"))
    for rel, text in (extra_files or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text, encoding="utf-8")
    return d


def _legacy_command(exe, model_id, cfg_path, scenario, guided):
    """The argv run_model_once built before the skill arm (main @ 693bf41),
    offline surface, plus `--setting-sources project`, which every arm passes
    since ticket 67 (no user settings: no hooks, no user plugins). Today's arms
    must keep producing exactly this."""
    extra_allowed, denied = R.builtin_tool_flags(scenario, R.kb_deny_roots())
    cmd = [exe, "-p", "--model", model_id,
           "--output-format", "stream-json", "--verbose",
           "--mcp-config", str(cfg_path), "--strict-mcp-config",
           "--tools", R.available_builtins(scenario),
           "--allowedTools", ",".join(R.allowed_tools(False) + extra_allowed),
           "--disallowedTools", ",".join(denied),
           "--setting-sources", "project"]
    if guided:
        cmd += ["--append-system-prompt", R.GUIDANCE_PATH.read_text(encoding="utf-8")]
    return cmd


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


class T:
    """Stream-json lines in the CLI 2.1.283 shapes."""

    @staticmethod
    def init(tools=("ToolSearch", "Skill", "Read"), skills=("td-builder-howto", "debug"),
             **extra):
        ev = {"type": "system", "subtype": "init", "cwd": "C:/x", "tools": list(tools),
              "skills": list(skills),
              "mcp_servers": [{"name": "td-builder", "status": "connected"}]}
        ev.update(extra)
        return json.dumps(ev)

    @staticmethod
    def call(msg_id, tid, name, inp, text_before=None):
        content = [{"type": "text", "text": text_before}] if text_before else []
        content.append({"type": "tool_use", "id": tid, "name": name, "input": inp})
        return [json.dumps({"type": "assistant", "message": {
            "id": msg_id, "model": "claude-sonnet-4-6", "content": [part]}})
            for part in content]          # one event per content block, same id

    @staticmethod
    def result(tid, text, is_error=False):
        return json.dumps({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid,
             "content": [{"type": "text", "text": text}], "is_error": is_error}]}})

    @staticmethod
    def skill_text(base_dir, body="# Working in TD Builder"):
        return json.dumps({"type": "user", "isSynthetic": True, "message": {
            "role": "user", "content": [{"type": "text", "text":
                                         f"Base directory for this skill: {base_dir}\n\n{body}"}]}})

    @staticmethod
    def end(cost=0.25):
        return json.dumps({"type": "result", "subtype": "success", "num_turns": 4,
                           "total_cost_usd": cost, "duration_ms": 1000})


def _skill_arm_transcript(skills_root: Path) -> list:
    base = skills_root / "td-builder-howto"
    return [
        T.init(),
        *T.call("m1", "t1", "Skill", {"skill": "td-builder-howto"}),
        T.result("t1", "Launching skill: td-builder-howto"),
        T.skill_text(str(base).replace("/", "\\")),
        *T.call("m2", "t2", "Read", {"file_path": (base / "glsl.md").as_posix()}),
        T.result("t2", "1\t# GLSL"),
        *T.call("m3", "t3", EXPERT, {"expert_name": "td_glsl_expert", "part": 2}),
        T.result("t3", "[get_expert_prompt td_glsl_expert/build: part 2 of 3. The prompt is "
                       "60000 bytes ...]\nbody"),
        *T.call("m4", "t4", S.MCP_PREFIX + "td_build_project",       # <trial>/work
                {"design": {}, "output_dir": (skills_root.parents[2] / "work").as_posix()},
                text_before="Building now."),
        T.result("t4", '{"status": "SUCCESS"}'),
        T.end(),
    ]


def _score(scenario, lines, work, skills_root=None):
    sc = dict(scenario, _tolerated_builtin_tools=["ToolSearch"])
    if skills_root is not None:
        sc["_skills_root"] = str(skills_root)
    return S.score_scenario(sc, S.parse_stream_json(lines), work)


# ---------------------------------------------------------------------------
# the command: today's arms unchanged, the skill arm as designed
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("guided", [True, False])
@pytest.mark.parametrize("builtins", [None, ["Read", "Write", "Edit"]])
def test_todays_arms_build_todays_command(guided, builtins):
    sc = _scenario(**({"builtin_tools": builtins} if builtins else {}))
    cmd = R.model_cli_command("claude", "m", Path("C:/t/mcp.eval.json"), sc, False, guided)
    assert cmd == _legacy_command("claude", "m", Path("C:/t/mcp.eval.json"), sc, guided)
    assert _flag(cmd, "--setting-sources") == "project" and EXPERT in _flag(cmd, "--allowedTools")


def test_todays_command_literals():
    cmd = R.model_cli_command("claude", "m", Path("C:/t/mcp.eval.json"), _scenario(),
                              False, False)
    assert _flag(cmd, "--tools") == "ToolSearch"
    denied = _flag(cmd, "--disallowedTools").split(",")
    assert "Skill" in denied and "Read" in denied
    assert "Skill" not in _flag(cmd, "--allowedTools").split(",")


def test_skill_arm_command():
    cmd = R.model_cli_command("claude", "m", Path("C:/t/mcp.eval.json"), _scenario(),
                              False, False, skills=True, run_dir=Path("C:/t/work"))
    assert _flag(cmd, "--tools") == "ToolSearch,Skill,Read"
    allowed = _flag(cmd, "--allowedTools").split(",")
    assert allowed[-2:] == ["Skill", "Read(./.claude/skills/**)"]
    assert EXPERT in allowed
    denied = _flag(cmd, "--disallowedTools").split(",")
    assert "Skill" not in denied and "Read" not in denied
    for root in R.kb_deny_roots():
        assert f"Read({R.rule_path(root)}/**)" in denied
    assert "Bash" in denied and "Grep" in denied and "Glob" in denied
    assert _flag(cmd, "--setting-sources") == "project"
    assert "--append-system-prompt" not in cmd


def test_skill_arm_never_pastes_guidance():
    with pytest.raises(ValueError):
        R.model_cli_command("claude", "m", Path("C:/t/c.json"), _scenario(), False, True,
                            skills=True, run_dir=Path("C:/t/work"))


def test_skill_arm_names_the_run_dir_for_opted_tools(tmp_path):
    work = tmp_path / "work"
    sc = _scenario(builtin_tools=["Read", "Write", "Edit"])
    cmd = R.model_cli_command("claude", "m", tmp_path / "c.json", sc, False, False,
                              skills=True, run_dir=work)
    base = R.rule_path(work)
    allowed = _flag(cmd, "--allowedTools").split(",")
    for t in ("Read", "Write", "Edit"):
        assert f"{t}({base}/**)" in allowed and f"{t}(./**)" not in allowed
    assert _flag(cmd, "--tools") == "ToolSearch,Read,Write,Edit,Skill"


def test_opted_write_outside_the_cwd_brings_its_edit_rule(tmp_path):
    allowed, _ = R.builtin_tool_flags({"builtin_tools": ["Write"]}, [],
                                      run_dir=tmp_path / "work")
    base = R.rule_path(tmp_path / "work")
    assert allowed == [f"Write({base}/**)", f"Edit({base}/**)"]
    assert R.builtin_tool_flags({"builtin_tools": ["Write"]}, [])[0] == ["Write(./**)"]


@pytest.mark.parametrize("skills", [False, True])
def test_no_experts_removes_only_the_expert_tool(skills):
    kw = dict(skills=skills, run_dir=Path("C:/t/work"))
    on = R.model_cli_command("claude", "m", Path("C:/t/c.json"), _scenario(), False, False, **kw)
    off = R.model_cli_command("claude", "m", Path("C:/t/c.json"), _scenario(), False, False,
                              experts=False, **kw)
    a_on, a_off = _flag(on, "--allowedTools").split(","), _flag(off, "--allowedTools").split(",")
    assert EXPERT in a_on and EXPERT not in a_off
    assert [t for t in a_on if t != EXPERT] == a_off
    assert EXPERT in _flag(off, "--disallowedTools").split(",")
    assert _flag(off, "--tools") == _flag(on, "--tools")


# ---------------------------------------------------------------------------
# arguments, identity
# ---------------------------------------------------------------------------
def _args(tmp_path, **kw):
    base = dict(lane="model", config="guided", skill_dir=None, no_experts=False,
                capture_baseline=False)
    base.update(kw)
    return argparse.Namespace(**base)


def test_arm_argument_rules(tmp_path):
    good = str(_skill(tmp_path))
    assert R.arm_args_error(_args(tmp_path)) is None
    assert R.arm_args_error(_args(tmp_path, config="bare")) is None
    assert R.arm_args_error(_args(tmp_path, config="skills", skill_dir=[good])) is None
    assert R.arm_args_error(_args(tmp_path, no_experts=True)) is None
    assert "needs --config skills" in R.arm_args_error(_args(tmp_path, skill_dir=[good]))
    assert "at least one" in R.arm_args_error(_args(tmp_path, config="skills"))
    assert "model-lane" in R.arm_args_error(
        _args(tmp_path, lane="replay", config="skills", skill_dir=[good]))
    assert "model-lane" in R.arm_args_error(_args(tmp_path, lane="replay", no_experts=True))
    assert "capture-baseline" in R.arm_args_error(
        _args(tmp_path, config="skills", skill_dir=[good], capture_baseline=True))
    assert "capture-baseline" in R.arm_args_error(
        _args(tmp_path, no_experts=True, capture_baseline=True))
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "no SKILL.md" in R.arm_args_error(
        _args(tmp_path, config="skills", skill_dir=[str(empty)]))
    other = tmp_path / "other" / "td-builder-howto"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("x", encoding="utf-8")
    assert "must differ" in R.arm_args_error(
        _args(tmp_path, config="skills", skill_dir=[good, str(other)]))


def test_todays_arms_add_nothing_to_identity(tmp_path):
    assert R.arm_from_args(_args(tmp_path)).identity() == {}
    assert R.arm_from_args(_args(tmp_path, config="bare")).identity() == {}
    # and the sweep namespaces older tests build (no arm attributes at all)
    assert R.arm_from_args(argparse.Namespace(config="guided")) == R.Arm()


def test_skill_arm_identity(tmp_path):
    d = _skill(tmp_path)
    ident = R.arm_from_args(_args(tmp_path, config="skills", skill_dir=[str(d)])).identity()
    assert ident["skills"] == ["td-builder-howto"] and len(ident["skills_hash"]) == 64
    assert "experts" not in ident
    off = R.arm_from_args(_args(tmp_path, config="skills", skill_dir=[str(d)],
                                no_experts=True)).identity()
    assert off["experts"] == "off" and off["skills_hash"] == ident["skills_hash"]
    assert R.arm_from_args(_args(tmp_path, no_experts=True)).identity() == {"experts": "off"}


def test_skills_hash_tracks_content_not_line_endings(tmp_path):
    d = _skill(tmp_path, body="line one\nline two\n")
    h0 = I.skills_identity([d])["skills_hash"]
    (d / "SKILL.md").write_bytes((d / "SKILL.md").read_bytes().replace(b"\n", b"\r\n"))
    assert I.skills_identity([d])["skills_hash"] == h0
    (d / "__pycache__").mkdir()
    (d / "__pycache__" / "x.pyc").write_bytes(b"\0")
    assert I.skills_identity([d])["skills_hash"] == h0
    (d / "references").mkdir()
    (d / "references" / "glsl.md").write_text("new", encoding="utf-8")
    h1 = I.skills_identity([d])["skills_hash"]
    assert h1 != h0
    (d / "references" / "glsl.md").write_text("newer", encoding="utf-8")
    assert I.skills_identity([d])["skills_hash"] != h1


def test_arm_fields_compare_only_when_present():
    assert I.arm_identity_mismatches({"kb_sha": "a"}, {"kb_sha": "b"}) == []
    assert I.arm_identity_mismatches({"skills_hash": "h"}, {}) == [("skills_hash", None, "h")]
    assert I.arm_identity_mismatches({}, {"experts": "off"}) == [("experts", "off", None)]
    assert I.arm_identity_mismatches({"skills_hash": "h"}, {"skills_hash": "h"}) == []
    assert not set(I.AGENT_IDENTITY_ARM_FIELDS) & set(I.AGENT_IDENTITY_FIELDS)


def _write_prior(tmp_path, ident):
    p = tmp_path / "prior.json"
    p.write_text(json.dumps({"identity": ident, "scenarios": {}}), encoding="utf-8")
    return p


def test_compare_refuses_skill_arm_against_a_run_without_skills(tmp_path, capsys):
    ident = {f: "x" for f in I.AGENT_IDENTITY_FIELDS}
    args = argparse.Namespace(compare=str(_write_prior(tmp_path, ident)),
                              allow_identity_drift=False)
    same = {"lane": "model", "identity": dict(ident), "results": {}}
    assert R.compare_against(args, same) == R.EXIT_TOO_FEW_COMPARED   # not refused
    assert "skills_hash" not in capsys.readouterr().err
    skill = {"lane": "model", "identity": dict(ident, skills_hash="h", skills=["a"]),
             "results": {}}
    assert R.compare_against(args, skill) == 3
    assert "skills_hash: prior=None current='h'" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# staging and the ancestor guard
# ---------------------------------------------------------------------------
def test_stage_skills_installs_each_folder_as_a_project_skill(tmp_path):
    a = _skill(tmp_path, "core", extra_files={"references/glsl.md": "g"})
    b = _skill(tmp_path, "glsl")
    (a / "__pycache__").mkdir()
    (a / "__pycache__" / "x.pyc").write_bytes(b"\0")
    trial = tmp_path / "runs" / "r" / "s01"
    home = R.stage_skills([a, b], trial)
    assert home == trial / "skills_home"
    root = R.skills_root_for(trial)
    assert root == home / ".claude" / "skills"
    assert (root / "core" / "SKILL.md").is_file()
    assert (root / "core" / "references" / "glsl.md").read_text(encoding="utf-8") == "g"
    assert (root / "glsl" / "SKILL.md").is_file()
    assert not (root / "core" / "__pycache__").exists()
    assert sorted(p.name for p in home.iterdir()) == [".claude"]


def test_context_leaks_finds_files_above_the_trial(tmp_path):
    top = tmp_path / "repo"
    trial = top / "eval" / "runs" / "r" / "s01"
    trial.mkdir(parents=True)
    assert R.context_leaks(trial, stop=tmp_path) == []
    (top / "CLAUDE.md").write_text("x", encoding="utf-8")
    (top / ".claude" / "skills" / "x").mkdir(parents=True)
    (top / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
    found = R.context_leaks(trial, stop=tmp_path)
    assert found == [(top / "CLAUDE.md").resolve().as_posix(),
                     (top / ".claude" / "skills").resolve().as_posix()]


def test_context_leaks_for_the_arms_without_the_skill_tool(tmp_path):
    """Without the Skill tool, project skills and commands above the trial
    never reach the model; CLAUDE.md and project settings still do."""
    top = tmp_path / "repo"
    trial = top / "eval" / "runs" / "r" / "s01"
    trial.mkdir(parents=True)
    (top / ".claude" / "skills" / "x").mkdir(parents=True)
    (top / ".claude" / "commands").mkdir(parents=True)
    assert R.context_leaks(trial, stop=tmp_path, files=R.CONTEXT_FILES_EVERY_ARM) == []
    (top / "CLAUDE.md").write_text("x", encoding="utf-8")
    (top / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    assert R.context_leaks(trial, stop=tmp_path, files=R.CONTEXT_FILES_EVERY_ARM) == [
        (top / "CLAUDE.md").resolve().as_posix(),
        (top / ".claude" / "settings.json").resolve().as_posix()]
    assert set(R.CONTEXT_FILES_EVERY_ARM) < set(R.CONTEXT_FILES)


# ---------------------------------------------------------------------------
# parser, uptake record, leak rules
# ---------------------------------------------------------------------------
def test_parser_turns_follow_model_responses():
    run = S.parse_stream_json(_skill_arm_transcript(Path("C:/t/skills_home/.claude/skills")))
    assert [(tc.name, tc.turn) for tc in run.builtin_calls] == [("Skill", 1), ("Read", 2)]
    assert [(tc.name, tc.turn) for tc in run.tool_calls] == [
        (S.EXPERT_TOOL, 3), ("td_build_project", 4)]   # text + tool_use of m4 = one turn
    assert run.skills_offered == ["td-builder-howto", "debug"]
    assert run.builtin_calls[0].skill_base_dir.endswith("td-builder-howto")


def test_skills_offered_is_null_without_the_skill_tool():
    """Today's arms: the CLI still lists the maintainer's skills in init, but
    the model has no Skill tool and is never shown them."""
    run = S.parse_stream_json([T.init(tools=("ToolSearch",), skills=("td-builder-howto",)),
                               T.end()])
    assert run.skills_offered is None


def test_uptake_record_of_a_skill_arm_trial(tmp_path):
    root = tmp_path / "skills_home" / ".claude" / "skills"
    res = _score(_scenario(), _skill_arm_transcript(root), tmp_path / "work", root)
    assert res.verdict == "PASS", (res.error, res.failures)
    g = res.advisory["guidance"]
    assert g == {
        "skills_offered": ["td-builder-howto", "debug"],
        "skill_loads": [{"skill": "td-builder-howto", "turn": 1, "ok": True,
                         "from_trial_skills": True}],
        "skills_loaded": ["td-builder-howto"],
        "first_skill_load_turn": 1,
        "skill_file_reads": [{"file": "td-builder-howto/glsl.md", "turn": 2, "ok": True}],
        "other_reads": 0,
        "expert_fetches": [{"expert": "td_glsl_expert", "phase": "build", "part": 2,
                            "turn": 3, "ok": True, "parts": 3}],
        "experts_fetched": ["td_glsl_expert/build"],
        "first_build_turn": 4,
    }
    json.dumps(res.to_json())                    # the record serializes as is


def test_a_skill_file_read_by_a_relative_path_keeps_its_name(tmp_path):
    """Claude Code resolves a relative path against its cwd, the skills home:
    '.claude/skills/<skill>/glsl.md' returns the file, 'glsl.md' finds nothing
    (CLI 2.1.354, stand-in API, 2026-12-23). The record names the first like an
    absolute read, or the A/B report would book an expected file as not read,
    and keeps the guessed name of the second."""
    root = tmp_path / "skills_home" / ".claude" / "skills"
    (root / "td-builder-howto").mkdir(parents=True)
    (root / "td-builder-howto" / "glsl.md").write_text("g", encoding="utf-8")
    lines = [T.init(),
             *T.call("m1", "t1", "Read",
                     {"file_path": ".claude/skills/td-builder-howto/glsl.md"}),
             T.result("t1", "1\tg"),
             *T.call("m2", "t2", "Read", {"file_path": "glsl.md"}),
             T.result("t2", "File does not exist.", is_error=True),
             *T.call("m3", "t3", "Read", {"file_path": "../work/look.tox"}),
             T.result("t3", "Claude requested permissions to read", is_error=True),
             T.end()]
    res = _score(_scenario(expect={"trace": []}), lines, tmp_path / "work", root)
    assert res.verdict == "PASS", res.error
    g = res.advisory["guidance"]
    assert g["skill_file_reads"] == [
        {"file": "td-builder-howto/glsl.md", "turn": 1, "ok": True},
        {"file": "glsl.md", "turn": 2, "ok": False}]
    assert g["other_reads"] == 1


def test_uptake_record_of_todays_arms(tmp_path):
    lines = [T.init(tools=("ToolSearch",)),
             *T.call("m1", "t1", EXPERT, {"expert_name": "critic", "phase": "plan"}),
             T.result("t1", "ERROR: no such phase"),
             T.end()]
    res = _score(_scenario(expect={"trace": []}), lines, tmp_path)
    assert res.verdict == "PASS"
    g = res.advisory["guidance"]
    assert g["skills_offered"] is None and g["skill_loads"] == [] and g["skills_loaded"] == []
    assert g["expert_fetches"] == [{"expert": "critic", "phase": "plan", "part": 1,
                                    "turn": 1, "ok": False}]
    assert g["experts_fetched"] == [] and g["first_build_turn"] is None


def test_a_skill_file_fetched_through_the_tool_is_not_an_expert(tmp_path):
    """get_expert_prompt(skill_file=...) sends a file of the how-to skill to a client
    that cannot load skills (ticket 307). The record names the file, and no expert
    counts as fetched for it."""
    lines = [T.init(tools=("ToolSearch",)),
             *T.call("m1", "t1", EXPERT, {"skill_file": "list"}),
             T.result("t1", "Files of the skill\nSKILL.md\nglsl.md"),
             *T.call("m2", "t2", EXPERT, {"skill_file": "glsl.md", "part": 2}),
             T.result("t2", "[get_expert_prompt skill_file=glsl.md: part 2 of 2. The file "
                            "is 30000 bytes ...]\nbody"),
             *T.call("m3", "t3", EXPERT, {"expert_name": "critic"}),
             T.result("t3", "You are the critic."),
             T.end()]
    res = _score(_scenario(expect={"trace": []}), lines, tmp_path)
    assert res.verdict == "PASS", res.error
    g = res.advisory["guidance"]
    assert g["expert_fetches"] == [
        {"expert": None, "skill_file": "list", "part": 1, "turn": 1, "ok": True},
        {"expert": None, "skill_file": "glsl.md", "part": 2, "turn": 2, "ok": True,
         "parts": 2},
        {"expert": "critic", "phase": "build", "part": 1, "turn": 3, "ok": True}]
    assert g["experts_fetched"] == ["critic/build"]


def test_replay_runs_carry_no_uptake_record(tmp_path):
    run = S.NormalizedRun(lane="replay", connection_evidence="in_process")
    run.tool_calls.append(S.ToolCall(name=S.EXPERT_TOOL, args={"expert_name": "critic"},
                                     ok=True))
    res = S.score_scenario(_scenario(expect={"trace": []}), run, tmp_path)
    assert "guidance" not in res.advisory
    assert run.tool_calls[0].turn is None


def test_a_skill_loaded_from_outside_the_trial_is_a_leak(tmp_path):
    root = tmp_path / "skills_home" / ".claude" / "skills"
    # A user-level copy: an absolute path on every OS (a "C:\\..." string is
    # a relative name on Linux, which the hermetic ubuntu lane runs).
    outside = tmp_path / "home" / ".claude" / "skills" / "td-builder-howto"
    lines = [T.init(),
             *T.call("m1", "t1", "Skill", {"skill": "td-builder-howto"}),
             T.result("t1", "Launching skill: td-builder-howto"),
             T.skill_text(str(outside)),
             T.end()]
    res = _score(_scenario(expect={"trace": []}), lines, tmp_path / "work", root)
    assert res.verdict == "ERROR"
    assert "outside the trial's skills folder" in res.error
    assert res.advisory["guidance"]["skill_loads"][0]["from_trial_skills"] is False


def test_skill_tool_outside_the_skill_arm_is_still_a_leak(tmp_path):
    lines = [T.init(tools=("ToolSearch",)),
             *T.call("m1", "t1", "Skill", {"skill": "td-builder-howto"}),
             T.result("t1", "Launching skill: td-builder-howto"), T.end()]
    res = _score(_scenario(expect={"trace": []}), lines, tmp_path)
    assert res.verdict == "ERROR" and "Skill" in res.error


def test_refused_reads_are_counted_returned_content_is_a_leak(tmp_path):
    root = tmp_path / "skills_home" / ".claude" / "skills"
    kb = (tmp_path / "repo" / "KB" / "operators.json").as_posix()
    refused = [T.init(), *T.call("m1", "t1", "Read", {"file_path": kb}),
               T.result("t1", "File is in a directory that is denied by your permission "
                              "settings.", is_error=True), T.end()]
    res = _score(_scenario(expect={"trace": []}), refused, tmp_path / "work", root)
    assert res.verdict == "PASS", res.error
    assert res.advisory["guidance"]["other_reads"] == 1
    leaked = [T.init(), *T.call("m1", "t1", "Read", {"file_path": kb}),
              T.result("t1", '1\t{"ops": {}}'), T.end()]
    res = _score(_scenario(expect={"trace": []}), leaked, tmp_path / "work", root)
    assert res.verdict == "ERROR" and "returned content" in res.error


def test_base_dirs_attach_to_the_right_load():
    root = Path("C:/t/skills_home/.claude/skills")
    lines = [T.init(),
             *T.call("m1", "t1", "Skill", {"skill": "core"}),
             T.result("t1", "Launching skill: core"),
             T.skill_text(str(root / "core")),
             *T.call("m2", "t2", "Skill", {"skill": "core"}),     # repeat: no message
             T.result("t2", "Launching skill: core"),
             *T.call("m3", "t3", "Skill", {"skill": "nope"}),
             T.result("t3", "<tool_use_error>Unknown skill: nope</tool_use_error>", True),
             *T.call("m4", "t4", "Skill", {"skill": "glsl"}),
             T.result("t4", "Launching skill: glsl"),
             T.skill_text(str(root / "glsl")),
             T.end()]
    run = S.parse_stream_json(lines)
    got = [(tc.args["skill"], tc.ok, tc.skill_base_dir and Path(tc.skill_base_dir).name)
           for tc in run.builtin_calls]
    assert got == [("core", True, "core"), ("core", True, None),
                   ("nope", False, None), ("glsl", True, "glsl")]
    g = S.guidance_uptake(run, root)
    assert g["skills_loaded"] == ["core", "glsl"]
    assert [x.get("from_trial_skills") for x in g["skill_loads"]] == [True, None, None, True]


# ---------------------------------------------------------------------------
# the stand-in runner: run_sweep -> run_model_once -> score, no CLI
# ---------------------------------------------------------------------------
@pytest.fixture
def stand_in(monkeypatch, tmp_path):
    """subprocess.run replaced by a recorder that answers with a transcript.
    The ancestor guard is pointed at the test tree (pytest's temp folder sits
    under the home folder, whose ~/.claude/skills it would rightly refuse)."""
    calls = []

    def fake_run(cmd, **kw):
        calls.append({"cmd": cmd, **kw})
        cwd = Path(kw["cwd"])
        root = cwd / ".claude" / "skills"
        lines = (_skill_arm_transcript(root) if root.is_dir()
                 else [T.init(tools=("ToolSearch",)),
                       *T.call("m1", "t1", S.MCP_PREFIX + "td_build_project",
                               {"design": {}, "output_dir": cwd.as_posix()}),
                       T.result("t1", '{"status": "SUCCESS"}'), T.end()])
        return subprocess.CompletedProcess(cmd, 0, "\n".join(lines) + "\n", "")

    monkeypatch.setattr(R.subprocess, "run", fake_run)
    monkeypatch.setattr(R, "_cli_exe", lambda cfg: "claude")
    real_leaks = R.context_leaks
    monkeypatch.setattr(R, "context_leaks",
                        lambda start, stop=None, **kw: real_leaks(start, tmp_path, **kw))
    return calls


def _sweep_args(tmp_path, **kw):
    base = dict(run_id="t", runs_dir=str(tmp_path / "runs"), spend_cap=None,
                capture_baseline=False, k=1, n=1, no_escalation=True, config="guided",
                skill_dir=None, no_experts=False, no_stage=True)
    base.update(kw)
    return argparse.Namespace(**base)


def test_stand_in_skill_arm_trial_end_to_end(stand_in, tmp_path, capsys):
    skill = _skill(tmp_path, extra_files={"glsl.md": "g", "notes.txt": "n",
                                          ".git/x.md": "never copied"})
    args = _sweep_args(tmp_path, config="skills", skill_dir=[str(skill)])
    sc = [_scenario()]
    sweep = R.run_sweep(args, R.load_config(), sc, "model", "m", {})
    trial = tmp_path / "runs" / "t" / "sx_skill"
    res = sweep["results"]["sx_skill"][0]
    assert res.verdict == "PASS", (res.error, res.failures)

    call, = stand_in
    assert Path(call["cwd"]) == trial / "skills_home"
    assert (trial / "skills_home" / ".claude" / "skills" / "td-builder-howto" /
            "glsl.md").is_file()
    assert call["env"][R.AUTO_MEMORY_OFF_ENV] == "1"
    assert _flag(call["cmd"], "--setting-sources") == "project"
    assert "--append-system-prompt" not in call["cmd"]
    assert "{{RUN_DIR}}" not in call["input"] and (trial / "work").as_posix() in call["input"]

    meta = json.loads((trial / "meta.json").read_text(encoding="utf-8"))
    assert meta["skills"] == ["td-builder-howto"] and meta["guided"] is False
    assert meta["cwd"] == (trial / "skills_home").resolve().as_posix()
    score = json.loads((trial / "score.json").read_text(encoding="utf-8"))
    assert score["advisory"]["guidance"]["skills_loaded"] == ["td-builder-howto"]
    assert score["advisory"]["guidance"]["skill_file_reads"][0]["file"] == \
        "td-builder-howto/glsl.md"

    assert R.write_outputs(args, R.load_config(), sweep, sc) == 0
    report = json.loads((tmp_path / "runs" / "t" / "report.json").read_text(encoding="utf-8"))
    assert report["arm"] == {
        "config": "skills", "experts": True, "skills": ["td-builder-howto"],
        "skill_files": ["td-builder-howto/SKILL.md", "td-builder-howto/glsl.md"]}
    assert report["scenarios"]["sx_skill"]["trials"][0]["advisory"]["guidance"][
        "first_skill_load_turn"] == 1
    out = capsys.readouterr().out
    assert "guidance uptake (skill+experts): skill loaded in 1/1 trials (1 before the first build)" in out
    assert "experts fetched in 1/1 trials (1 get_expert_prompt calls)" in out


def test_stand_in_todays_arm_is_unchanged(stand_in, tmp_path):
    args = _sweep_args(tmp_path)
    sweep = R.run_sweep(args, R.load_config(), [_scenario()], "model", "m", {})
    trial = tmp_path / "runs" / "t" / "sx_skill"
    assert sweep["results"]["sx_skill"][0].verdict == "PASS"
    call, = stand_in
    assert Path(call["cwd"]) == trial / "work"
    assert call["cmd"] == _legacy_command("claude", "m", trial / "mcp.eval.json",
                                          _scenario(), True)
    assert not (trial / "skills_home").exists()
    meta = json.loads((trial / "meta.json").read_text(encoding="utf-8"))
    assert sorted(meta) == ["guided", "model_observed", "model_requested", "returncode",
                            "scenario", "timeout_s", "work_dir"]
    assert sweep["arm"] == {"config": "guided", "experts": True}


def test_stand_in_refuses_when_something_above_the_trial_would_leak(stand_in, tmp_path):
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "CLAUDE.md").write_text("house rules", encoding="utf-8")
    skill = _skill(tmp_path)
    args = _sweep_args(tmp_path, config="skills", skill_dir=[str(skill)])
    sweep = R.run_sweep(args, R.load_config(), [_scenario()], "model", "m", {})
    res = sweep["results"]["sx_skill"][0]
    assert res.verdict == "ERROR" and "CLAUDE.md" in res.error
    assert stand_in == []                       # the CLI never started


@pytest.mark.parametrize("config", ["guided", "bare"])
def test_stand_in_todays_arms_refuse_a_claude_md_above_the_trial(stand_in, tmp_path,
                                                                 config):
    """With project settings only (ticket 67), a CLAUDE.md or a project
    settings file above the runs folder is what would still reach the model,
    so every arm refuses it, not just the skill arm."""
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "CLAUDE.md").write_text("house rules", encoding="utf-8")
    sweep = R.run_sweep(_sweep_args(tmp_path, config=config), R.load_config(),
                        [_scenario()], "model", "m", {})
    res = sweep["results"]["sx_skill"][0]
    assert res.verdict == "ERROR" and "CLAUDE.md" in res.error
    assert "skill arm" not in res.error
    assert stand_in == []                       # the CLI never started


def test_stand_in_todays_arms_ignore_project_skills_above_the_trial(stand_in, tmp_path):
    (tmp_path / "runs" / ".claude" / "skills" / "x").mkdir(parents=True)
    sweep = R.run_sweep(_sweep_args(tmp_path), R.load_config(), [_scenario()],
                        "model", "m", {})
    assert sweep["results"]["sx_skill"][0].verdict == "PASS"
    assert len(stand_in) == 1


def test_stand_in_no_experts_arm(stand_in, tmp_path):
    args = _sweep_args(tmp_path, config="bare", no_experts=True)
    sweep = R.run_sweep(args, R.load_config(), [_scenario()], "model", "m", {})
    call, = stand_in
    assert EXPERT not in _flag(call["cmd"], "--allowedTools").split(",")
    assert EXPERT in _flag(call["cmd"], "--disallowedTools").split(",")
    meta = json.loads((tmp_path / "runs" / "t" / "sx_skill" / "meta.json").read_text(
        encoding="utf-8"))
    assert meta["experts"] is False and meta["guided"] is False
    assert sweep["arm"] == {"config": "bare", "experts": False}
    assert R._arm_label(sweep["arm"]) == "none-experts"


# ---------------------------------------------------------------------------
# Claude Code's own folder (the saved-tool-result defect, found in the first
# A/B round, 2026-12-18)
# ---------------------------------------------------------------------------
# When a tool answer is too big, Claude Code saves it under
# <config dir>/projects/<project>/<session>/tool-results/ and tells the model
# to Read it. Claude Code lets a session read its OWN saved results without a
# permission rule (CLI 2.1.283, reproduced free with the real CLI, the real
# td-builder server and the stand-in API: a 2-line Read returned content and
# the scorer booked the trial ERROR). In the skill arm Read exists, so the
# model could read what every other arm only sees as a 2 KB preview. The arm
# denies Read on the whole config folder; with the rule the same read was
# refused and the trial scored PASS.
def _skill_cmd(**kw):
    return R.model_cli_command("claude", "m", Path("C:/t/c.json"), _scenario(**kw), False,
                               False, skills=True, run_dir=Path("C:/t/work"))


def test_skill_arm_denies_read_of_claude_codes_own_folder(monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    assert "Read(~/.claude/**)" in _flag(_skill_cmd(), "--disallowedTools").split(",")
    # also when a scenario opts in its own Read of the run dir
    opted = _skill_cmd(builtin_tools=["Read", "Write", "Edit"])
    assert "Read(~/.claude/**)" in _flag(opted, "--disallowedTools").split(",")


def test_a_moved_config_folder_is_denied_where_it_is(monkeypatch, tmp_path):
    moved = tmp_path / "claude-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(moved))
    denied = _flag(_skill_cmd(), "--disallowedTools").split(",")
    assert f"Read({R.rule_path(moved)}/**)" in denied
    assert "Read(~/.claude/**)" not in denied


@pytest.mark.parametrize("guided", [True, False])
def test_todays_arms_get_no_config_folder_rule(guided):
    cmd = R.model_cli_command("claude", "m", Path("C:/t/c.json"), _scenario(), False, guided)
    assert not any(".claude" in d for d in _flag(cmd, "--disallowedTools").split(","))
