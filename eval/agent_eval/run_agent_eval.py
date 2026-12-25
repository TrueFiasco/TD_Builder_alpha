#!/usr/bin/env python3
r"""THE one command for the end-to-end agent eval (design AGENT_EVAL_DESIGN.md).

Two lanes, one scenario set, one scorer:

  Lane M (--lane model)  — the AGENT-GATE: headless `claude -p` subprocess per
      scenario against a per-run strict MCP config. Measures the model in the
      loop. Auth = the maintainer's logged-in Claude subscription ONLY (owner
      decision D-A): ANTHROPIC_API_KEY is actively stripped from the subprocess
      environment; no API-key path exists here.
  Lane R (--lane replay) — the REPLAY-GATE: blessed tool-call traces re-executed
      in-process (tests/measure probe pattern) and scored by the same scorer.
      Deterministic, key-free, minutes-fast — the CI invariant.

  HONESTY RULE (design §2): Lane R must never be reported as "agent eval
  passing" — reports name replay-gate and agent-gate distinctly. A green
  replay lane with a red model lane means "code fine, model path changed".

Budgets (§12 R-1): the pinned CLI (2.1.81) has NO --max-turns — enforcement is
wall-clock timeout per scenario + a sweep-level spend cap; turn counts are
scored post-hoc from the stream-json transcript. Budget/infra faults book as
ERROR, never FAIL (§4 taxonomy).

Usage:
  py -3.11 eval/agent_eval/run_agent_eval.py --lane replay
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model --all --k 3
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model --capture-baseline --n 5
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model --capture-baseline --n 5 \
      --scenario s05_palette_audio        # partial: merges with the committed baseline
  py -3.11 eval/agent_eval/run_agent_eval.py --lane replay --compare eval/agent_eval/baseline.json
  py -3.11 eval/agent_eval/run_agent_eval.py --lane replay --compare eval/agent_eval/baseline.json \
      --min-compared 5                    # the nightly's minimum (kb-full.yml)
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model --scenario s05_palette_audio
  py -3.11 eval/agent_eval/run_agent_eval.py --bless <run-id>

  A/B arms of guidance delivery (model lane only; AB_GUIDANCE.md):
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model --config skills \
      --skill-dir Agents/td-builder-howto [--no-experts] --scenario s01_chop_chain
"""

from __future__ import annotations

import argparse
import functools
import glob as globmod
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

AGENT_EVAL_DIR = Path(__file__).resolve().parent
EVAL_DIR = AGENT_EVAL_DIR.parent
REPO_ROOT = EVAL_DIR.parent

sys.path.insert(0, str(AGENT_EVAL_DIR))
import identity as identity_mod          # noqa: E402
import score as score_mod                # noqa: E402
from score import (EXPERT_TOOL, LIVE_MCP_PREFIX, MCP_PREFIX, OFFLINE_TOOLS,  # noqa: E402
                   SKILL_TOOL, NormalizedRun, ToolCall, load_scenario,
                   parse_stream_json, score_scenario)

CONFIG_PATH = AGENT_EVAL_DIR / "config.json"
GUIDANCE_PATH = AGENT_EVAL_DIR / "guidance.md"
MCP_TMPL_PATH = AGENT_EVAL_DIR / "mcp.eval.json.tmpl"
MCP_LIVE_TMPL_PATH = AGENT_EVAL_DIR / "mcp.eval.live.json.tmpl"
SCENARIOS_DIR = AGENT_EVAL_DIR / "scenarios"
TRACES_DIR = AGENT_EVAL_DIR / "traces"
RUNS_DIR = AGENT_EVAL_DIR / "runs"
BASELINE_PATH = AGENT_EVAL_DIR / "baseline.json"
FIXTURES_DIR = AGENT_EVAL_DIR / "fixtures"
FIXTURES_GENERATED = FIXTURES_DIR / "generated"

# Built-in Claude Code tools removed from the Lane-M surface (design §2:
# KB-first purity — with Read/Grep available the model could answer grounding
# scenarios by reading KB/operators.json off disk — plus hermeticity).
DISALLOWED_BUILTINS = [
    "Bash", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "NotebookRead",
    "Glob", "Grep", "LS", "WebFetch", "WebSearch", "Task", "Agent", "TodoWrite",
    "TodoRead", "KillShell", "BashOutput", "SlashCommand", "Skill",
    "EnterPlanMode", "ExitPlanMode",
]
# The built-ins a Lane-M run may have at all (--tools): only ToolSearch, which
# loads the MCP tools' schemas. The denylist above names known tools, so each new
# CLI release could add one it does not know (Artifact and Monitor did, 2.1.283),
# and a run that used it was booked as ERROR. The denylist stays as a second line.
AVAILABLE_BUILTINS = ("ToolSearch",)

# The Claude Code environment variable that turns auto-memory off (see
# _subprocess_env). Checked against CLI 2.1.283 on 2026-12-18.
AUTO_MEMORY_OFF_ENV = "CLAUDE_CODE_DISABLE_AUTO_MEMORY"

# ---------------------------------------------------------------------------
# The skill arm (A/B of guidance delivery, AB_GUIDANCE.md). Off unless
# --config skills. Everything below was checked on CLI 2.1.283 (2026-12-18)
# against a local stand-in API with a scripted stand-in model, no real model:
#   * Claude Code loads project skills from .claude/skills in the cwd and every
#     parent up to the repository root, and a USER skill (~/.claude/skills)
#     beats a project skill of the same name (docs, "skills" page).
#     td-builder-howto is normally installed at user level, so without the
#     setting below the trial would load THAT copy, not the one under test.
#   * --setting-sources project drops user skills, user-enabled plugins,
#     claude.ai-synced skills and local settings; Claude Code's own bundled
#     skills stay. Loading a user skill then fails "Unknown skill". Every arm
#     passes it since ticket 67 (TRIAL_SETTING_SOURCES below).
#   * Read needs no permission inside the cwd and is refused outside it. So
#     the trial's cwd is a SKILLS HOME holding only .claude/skills: the model
#     can read the skills' files and nothing else, and the scored run dir
#     (work/) stays exactly where, and as empty, as in every other arm.
SKILLS_HOME = "skills_home"
SKILL_ARM_BUILTINS = (SKILL_TOOL, "Read")
# The setting sources EVERY Lane-M trial loads (ticket 67): project only, so no
# arm loads the user's settings.json, i.e. none of its hooks, enabled plugins
# or model settings, and no claude.ai-synced plugins. Until 2026-12 only the
# skill arm passed it. Checked free on CLI 2.1.354 (2026-12-23, preflight.py's
# stand-in API, no model): with the guided arm's old command, hooks in a
# stand-in user config ran on every event and their output reached the model,
# and the maintainer's enabled plugin and a synced plugin loaded; with this
# value neither happens. Still loaded in every arm: Claude Code's own
# "@builtin" plugins, which come with the CLI (cli_version is in the identity).
TRIAL_SETTING_SOURCES = "project"
# Files that would put text in front of the model, or settings, from ABOVE the
# trial: CLAUDE.md is read from every parent directory, project skills,
# commands and settings from every parent up to the repository root. None
# exists above the runs dir today; every arm refuses to run if one appears
# (a CLAUDE.local.md is skipped by the CLI under --setting-sources project).
# Project skills and commands matter only to the skill arm: without the Skill
# tool a trial is shown no skill list and loads no skill.
CONTEXT_FILES_EVERY_ARM = ("CLAUDE.md", "AGENTS.md", ".claude/CLAUDE.md",
                           ".claude/rules", ".claude/settings.json")
CONTEXT_FILES = CONTEXT_FILES_EVERY_ARM + (".claude/skills", ".claude/commands")


@dataclass(frozen=True)
class Arm:
    """Which guidance a model-lane trial gets. The default (guided, experts
    on) is the gate lane; bare is --config bare."""
    config: str = "guided"            # guided | bare | skills
    skill_dirs: tuple = ()            # --skill-dir folders (skills arm only)
    experts: bool = True              # False: get_expert_prompt removed

    @property
    def guided(self) -> bool:
        return self.config == "guided"

    @property
    def skills(self) -> bool:
        return self.config == "skills"

    def run_kwargs(self) -> dict:
        return {"skills": tuple(self.skill_dirs) if self.skills else (),
                "experts": self.experts}

    def describe(self) -> dict:
        out = {"config": self.config, "experts": self.experts}
        if self.skills:
            out["skills"] = sorted(Path(d).name for d in self.skill_dirs)
            # What the model could have read, so ab_report can also count the
            # files no trial opened.
            out["skill_files"] = identity_mod.skill_markdown_files(self.skill_dirs)
        return out

    def identity(self) -> dict:
        """Additive identity fields: empty for the guided and bare arms."""
        out = {}
        if self.skills:
            out.update(identity_mod.skills_identity(self.skill_dirs))
        if not self.experts:
            out["experts"] = "off"
        return out


def arm_from_args(args) -> Arm:
    return Arm(config=getattr(args, "config", "guided") or "guided",
               skill_dirs=tuple(Path(p).resolve()
                                for p in (getattr(args, "skill_dir", None) or ())),
               experts=not getattr(args, "no_experts", False))


def arm_args_error(args) -> str | None:
    """Why these arm flags cannot run, or None."""
    skill_dirs = getattr(args, "skill_dir", None) or []
    is_skills = getattr(args, "config", None) == "skills"
    no_experts = getattr(args, "no_experts", False)
    if skill_dirs and not is_skills:
        return "--skill-dir needs --config skills"
    if not (is_skills or no_experts):
        return None
    if args.lane != "model":
        return "--config skills and --no-experts are model-lane arms (replay has no model)"
    if args.capture_baseline:
        return ("--capture-baseline records the guided arm's yardstick; A/B arms "
                "report under runs/ only (AB_GUIDANCE.md)")
    if is_skills and not skill_dirs:
        return "--config skills needs at least one --skill-dir"
    names = [Path(d).name for d in skill_dirs]
    if len(set(n.casefold() for n in names)) != len(names):
        return f"--skill-dir folder names must differ (they become .claude/skills/<name>): {names}"
    for d in skill_dirs:
        if not (Path(d) / "SKILL.md").is_file():
            return f"--skill-dir {d}: no SKILL.md in that folder"
    return None


def skills_root_for(trial_dir: Path) -> Path:
    """Where a skill-arm trial's skills are staged."""
    return trial_dir / SKILLS_HOME / ".claude" / "skills"


def stage_skills(skill_dirs, trial_dir: Path) -> Path:
    """Copy each skill folder to <trial>/skills_home/.claude/skills/<name>, the
    way a user installs project skills. Returns the CLI cwd (the skills home)."""
    root = skills_root_for(trial_dir)
    root.mkdir(parents=True, exist_ok=True)
    for d in skill_dirs:
        shutil.copytree(Path(d), root / Path(d).name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(*identity_mod.SKILL_COPY_IGNORE))
    return trial_dir / SKILLS_HOME


def context_files_for(skills: bool) -> tuple:
    """The CONTEXT_FILES list that applies to an arm."""
    return CONTEXT_FILES if skills else CONTEXT_FILES_EVERY_ARM


def context_leaks(start: Path, stop: Path | None = None,
                  files: tuple = CONTEXT_FILES) -> list[str]:
    """`files` (default: the skill arm's CONTEXT_FILES) found in `start` or any
    parent of it, up to the filesystem root (or up to and including `stop`, for
    tests). A skill-arm runs dir under the home folder therefore refuses:
    ~/.claude/skills is an ancestor's .claude/skills."""
    start = Path(start).resolve()
    chain = [start, *start.parents]
    if stop is not None:
        stop = Path(stop).resolve()
        chain = chain[:chain.index(stop) + 1] if stop in chain else chain
    return [(d / rel).as_posix() for d in chain
            for rel in files if (d / rel).exists()]


# ---------------------------------------------------------------------------
# Config / environment
# ---------------------------------------------------------------------------
def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def main_tree() -> Path | None:
    parts = REPO_ROOT.parts
    if ".claude" in parts:
        return Path(*parts[: parts.index(".claude")])
    return None


def stage_dir() -> Path:
    mt = main_tree() or REPO_ROOT.parent
    return mt / "New KB build" / "Output" / "agent_eval"


def kb_root() -> Path:
    return REPO_ROOT / "KB"


def _td_reachable(timeout: float = 2.0) -> bool:
    """True when TouchDesigner's WebServer DAT answers (mirror of
    tests/conftest.py::_td_reachable, honoring the TD_API_URL override the
    live client itself uses). A malformed TD_API_URL (schemeless host,
    non-numeric port) reads as NOT reachable — a SKIP with a visible reason
    beats crashing the sweep inside resolve_requires (review F5)."""
    import socket
    from urllib.parse import urlparse
    try:
        url = urlparse(os.environ.get("TD_API_URL", "http://127.0.0.1:9981"))
        host, port = url.hostname, url.port or 9981
        if not host:
            return False
    except ValueError:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


@functools.lru_cache(maxsize=1)
def _known_tool_names() -> frozenset:
    """Every tool name this checkout serves, offline + live (memoized: one probe
    per process — the identity block already pays this cost each sweep)."""
    import inproc
    return frozenset(inproc.tool_names()) | frozenset(inproc.live_tool_names())


def resolve_requires(requires: list) -> tuple[dict, str | None]:
    """Resolve scenario preconditions. Returns (template_vars, skip_reason)."""
    tvars: dict[str, str] = {}
    for req in requires or []:
        if req.startswith("tool:"):
            # A scenario that exercises a tool this checkout may not serve yet
            # (s19-s21 -> register_component, W7/PR #37). SKIP is the honest
            # verdict on a pre-W7 bisect or an older branch: the tool is absent,
            # so the behavior is unmeasurable — not failing. A probe failure
            # SKIPs with the reason rather than killing the sweep (same posture
            # as _td_reachable, review F5).
            want = req.split(":", 1)[1]
            try:
                have = _known_tool_names()
            except Exception as e:                              # pragma: no cover
                return tvars, (f"requires '{req}' unresolved (tool inventory "
                               f"probe failed: {type(e).__name__}: {e})")
            if want not in have:
                return tvars, (f"requires '{req}' not satisfied ('{want}' is not "
                               f"on this checkout's tool surface)")
        elif req == "td_live_running":
            # Live-surface scenarios (s15–s17): a RUNNING TouchDesigner with
            # the WebServer DAT up, PLUS an explicit opt-in. The env gate is
            # load-bearing: these scenarios MUTATE the open TD project (scratch
            # container, cleaned up, never saved — but still), and a scheduled
            # `--all` sweep must never poke a live show file just because TD
            # happened to be open. Auto-SKIP otherwise (hosted CI, TD closed) —
            # same posture as s11's install-conditional SKIP.
            if os.environ.get("TD_EVAL_LIVE") != "1":
                return tvars, (f"requires '{req}' not satisfied (set "
                               "TD_EVAL_LIVE=1 to opt in — live scenarios "
                               "mutate the open TD project)")
            if not _td_reachable():
                return tvars, (f"requires '{req}' not satisfied (TouchDesigner "
                               "WebServer not reachable — open TD with "
                               "mcp_webserver_base.tox imported)")
        elif req == "derivative_bloom_tox":
            # D-D: the REAL Derivative bloom.tox from the local TouchDesigner
            # install (app.samplesFolder convention on disk). Never committed,
            # never staged — s11 auto-SKIPs where TD is absent (hosted CI).
            cand = os.environ.get("TD_BLOOM_TOX")
            if not cand:
                hits = sorted(globmod.glob(
                    r"C:/Program Files/Derivative/TouchDesigner*/Samples/Palette/"
                    r"ImageFilters/bloom.tox"))
                cand = hits[-1] if hits else None
            if not cand or not Path(cand).exists():
                return tvars, f"requires '{req}' not satisfied (no local TouchDesigner install)"
            tvars["BLOOM_TOX"] = Path(cand).as_posix()
        else:
            return tvars, f"unknown requires entry '{req}' (treated as unsatisfied)"
    return tvars, None


# TouchDesigner's command-line file tools, by the replayed tool call that needs
# them: a build collapses its .dir into a .toe/.tox with toecollapse, and
# expand_toe_file runs toeexpand. They ship with TouchDesigner, so a hosted
# runner has neither.
TD_FILE_TOOL_FOR_CALL = {"td_build_project": "toecollapse",
                         "expand_toe_file": "toeexpand"}


def _resolve_td_tool(name: str):
    """paths.resolve_td_tool, behind a seam the tests can patch."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from paths import resolve_td_tool
    return resolve_td_tool(name)


def td_file_tools_skip(scenario: dict, lane: str) -> str | None:
    """SKIP reason when this scenario needs a TouchDesigner file tool that is
    not installed, else None.

    Decided ONLY by looking the tool up (paths.resolve_td_tool), before
    anything runs; never by catching an error. On a machine that has the tools
    a broken build therefore still runs and FAILs (or ERRORs) as before."""
    needed: set[str] = set()
    for n in scenario.get("fixtures") or []:
        if fixture_source(n) is None and n.endswith((".tox", ".toe")):
            needed.add("toecollapse")          # make_fixtures builds it
    trace = TRACES_DIR / f"{scenario['id']}.jsonl"
    if lane == "replay" and trace.exists():
        for ln in trace.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            tool = TD_FILE_TOOL_FOR_CALL.get(json.loads(ln).get("tool"))
            if tool:
                needed.add(tool)
    missing = sorted(t for t in needed if _resolve_td_tool(t) is None)
    if not missing:
        return None
    return (f"needs TouchDesigner's {' and '.join(missing)} to build or expand "
            f"a .toe/.tox, not installed here; install TouchDesigner or set "
            f"TD_BIN_DIR to run it")


def fixture_source(name: str) -> Path | None:
    """Where fixture `name` lives, or None if it must be generated. COMMITTED
    fixtures (fixtures/<name>, e.g. knotgen.tox.dir) win over generated ones —
    they are repo content, not build output, so they are never regenerated."""
    committed = FIXTURES_DIR / name
    return committed if committed.exists() else None


def ensure_fixtures(names: list) -> None:
    todo = [n for n in names or [] if fixture_source(n) is None]
    missing = [n for n in todo if not (FIXTURES_GENERATED / n).exists()]
    if missing:
        sys.path.insert(0, str(AGENT_EVAL_DIR / "fixtures"))
        import make_fixtures
        make_fixtures.main()
    for n in todo:
        if not (FIXTURES_GENERATED / n).exists():
            raise SystemExit(f"fixture '{n}' unavailable after generation")


def stage_fixtures(scenario: dict, work: Path) -> None:
    names = scenario.get("fixtures") or []
    if not names:
        return
    ensure_fixtures(names)
    assets = work / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for n in names:
        src = fixture_source(n) or (FIXTURES_GENERATED / n)
        # Staging under work/assets/ is load-bearing for BLESSED scenarios, not
        # just tidiness: bless() only templates the run dir out of tool args, so
        # a fixture referenced anywhere else would bake an absolute machine path
        # into the committed trace and break hosted replay.
        if src.is_dir():
            shutil.copytree(src, assets / n, dirs_exist_ok=True)
        else:
            shutil.copy2(src, assets / n)


def template_prompt(scenario: dict, work: Path, tvars: dict) -> str:
    p = scenario["prompt"].replace("{{RUN_DIR}}", work.resolve().as_posix())
    for k, v in tvars.items():
        p = p.replace("{{" + k + "}}", v)
    return p


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------
# engine_code_hash covers BOTH trees (issue 18, owner ruling PR7): the engine
# AND meta_agentic/execution, home of ToeBuilderBridge -- the module that
# really builds. Paths are recorded relative to REPO_ROOT.
ENGINE_CODE_ROOTS = (
    REPO_ROOT / "MCP" / "engine",
    REPO_ROOT / "MCP" / "server_core" / "meta_agentic" / "execution",
)


def env_file_identity() -> dict:
    """The names a `.env` in the checkout gives every trial's server; an
    additive identity field, absent when there is no file."""
    found = identity_mod.env_file(REPO_ROOT)
    return {"env_file": found} if found else {}


def env_file_error(allowed: bool, baseline: bool = False) -> str | None:
    """Why no trial may start beside this checkout's `.env`, or None. A baseline
    is never captured beside one that changes a run, allowed or not."""
    found = identity_mod.env_file(REPO_ROOT)
    if (allowed and not baseline) or not identity_mod.env_file_changes_a_run(found):
        return None
    what = ("cannot be read" if found.get("unreadable")
            else f"sets {', '.join(found['settings'])}")
    told = (f"{found['file']} in this checkout {what}. Every trial's server loads that "
            "file, so it would change what is measured. Move it away for the run")
    if baseline:
        return told + ": no baseline is captured beside it."
    return told + (", or pass --allow-env-file: the run's identity then names what the file "
                   "sets (never a value), and the run compares with no other.")


def engine_code_hash_for_repo() -> str | None:
    return identity_mod.engine_code_hash(*ENGINE_CODE_ROOTS, base=REPO_ROOT)


def build_identity(cfg: dict, lane: str, model_id: str | None) -> dict:
    import inproc
    ident = {
        "scenario_set_version": cfg["scenario_set_version"],
        "model_id": model_id if lane == "model" else None,
        "cli_version": identity_mod.cli_version(cfg.get("cli", "claude"))
        if lane == "model" else None,
        "server_version": inproc.server_version(),
        "tool_inventory_hash": identity_mod.tool_inventory_hash(inproc.tool_names()),
        # The separate td-builder-live surface, stamped from its STATIC tool
        # list (no running TD needed). Proven blind spot: the offline hash
        # stayed constant across the live 21→22 get_glsl_status change.
        "live_tool_inventory_hash": identity_mod.tool_inventory_hash(
            inproc.live_tool_names()),
        "guidance_hash": identity_mod.sha256_text(
            GUIDANCE_PATH.read_text(encoding="utf-8")),
        # What every Lane-M trial's CLI loads (model_cli_command); replay
        # starts no CLI.
        "setting_sources": TRIAL_SETTING_SOURCES if lane == "model" else None,
        # Soft-warn tier (AGENT_IDENTITY_WARN_FIELDS): the engine
        # builder/validation code that produced this run (ENGINE_CODE_ROOTS).
        # Closes the server_version blind spot; warns on drift, never refuses.
        "engine_code_hash": engine_code_hash_for_repo(),
        # Informational only — in neither field tuple, never compared.
        "git_sha": identity_mod.git_sha(REPO_ROOT),
    }
    ident.update(identity_mod.kb_identity(kb_root(), extra_roots=(REPO_ROOT,)))
    # user_store (W7, decision ⑥): resolved through the product's own seam
    # (paths.user_components_path / user_index_dir, TD_BUILDER_USER_DIR-aware
    # at call time). ORDER MATTERS: inproc.tool_names() above already booted
    # the in-process server, whose loader (tests/measure/_server.py) force-pins
    # TD_BUILDER_USER_DIR to a fresh empty dir BEFORE the import — so this
    # stamps the store the Lane-R/identity surface actually sees ("absent"
    # when hermetic). Lane-M trials each mint their own fresh empty per-trial
    # dir (run_model_once), the same "absent" semantics.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import paths as paths_mod
    ident["user_store"] = identity_mod.user_store_identity(
        paths_mod.user_components_path(), paths_mod.user_index_dir())
    return ident


# ---------------------------------------------------------------------------
# Lane M — headless claude -p
# ---------------------------------------------------------------------------
def _cli_exe(cfg: dict) -> str:
    exe = shutil.which(cfg.get("cli", "claude"))
    if not exe:
        raise SystemExit("claude CLI not found on PATH (Lane M needs the logged-in CLI)")
    return exe


# What a trial keeps from the shell the harness runs in: the names a program,
# our server and the logged-in CLI need, each written out. Everything else is
# dropped, so a trial is the same from a terminal and from a desktop-app
# session, and a key some other program keeps in the environment does not reach
# it. Until 2026-12-23 this was a list of names to DROP, and each new variable
# of the app passed it unseen; then whole families were kept (TD_*, HF_*, ...),
# and HF_TOKEN passed with them (code review 2026-12-23, findings 20 and 37).
# Two things here can hold a secret: CLAUDE_CODE_OAUTH_TOKEN, the login the
# trial itself runs on, and a proxy address with a password in it.
# Names are compared without case.
TRIAL_ENV_KEPT = frozenset((
    # the subscription token (D-A), where Git Bash is, the CLI's own folder
    "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CONFIG_DIR",
    # Windows
    "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)",
    "COMMONPROGRAMW6432", "COMPUTERNAME", "COMSPEC", "DRIVERDATA", "HOMEDRIVE",
    "HOMEPATH", "LOCALAPPDATA", "LOGONSERVER", "NUMBER_OF_PROCESSORS", "ONEDRIVE", "OS",
    "PATH", "PATHEXT", "PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432",
    "PROCESSOR_IDENTIFIER", "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "PROGRAMDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PSMODULEPATH", "PUBLIC",
    "SESSIONNAME", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "USERDOMAIN",
    "USERDOMAIN_ROAMINGPROFILE", "USERNAME", "USERPROFILE", "WINDIR",
    # macOS, Linux
    "HOME", "LANG", "LANGUAGE", "LC_ALL", "LC_COLLATE", "LC_CTYPE", "LC_MESSAGES",
    "LC_MONETARY", "LC_NUMERIC", "LC_TIME", "LD_LIBRARY_PATH", "LOGNAME", "SHELL", "TMPDIR",
    "TZ", "USER", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
    "XDG_STATE_HOME",
    # a network that needs a proxy or its own certificates
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "NODE_EXTRA_CA_CERTS",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    # every setting our offline server reads (test_trial_isolation.py compares
    # this with its source)
    "EMBEDDING_ALLOW_MISMATCH", "EMBEDDING_MODEL", "EMBEDDING_NORMALIZE",
    "EMBEDDING_PROVIDER", "EMBEDDING_QUERY_PREFIX", "GRAPH_DATA_PATH", "RS_BM25_TOP",
    "RS_CONCEPT_DEMOTE", "RS_DEBUG", "RS_DENSE_TOP", "RS_DISABLE", "RS_OP_PARAM_BOOST",
    "RS_RERANK_TOP", "RS_RRF_K", "RS_RRF_PRIOR", "RS_THREADS", "RS_USER_NOCE_SCALE",
    "RS_USER_TOP", "RS_USE_BM25", "RS_USE_COPY_DEDUP", "RS_USE_DEDUP", "RS_USE_FLOOR",
    "RS_USE_GRAPH", "RS_USE_RERANK", "RS_USE_ROUTER", "TD_ANSWER_MAX_BYTES",
    "TD_BIN_DIR", "TD_BUILDER_ROOT", "TD_BUILDER_TRUST_KB", "TD_BUILDER_USER_DIR",
    "TD_FEEDBACK_DIR", "TD_FEEDBACK_ENABLED", "TD_FEEDBACK_MAX_BYTES",
    "TD_FEEDBACK_RETENTION_DAYS", "TD_HYBRID_SEARCH_MAX_BYTES", "TD_TOECOLLAPSE",
    "TD_TOEEXPAND", "TD_USER_PALETTE_DIR", "UNIFIED_VECTORDB_PATH",
    # its model libraries: where the models are on disk, offline, how many
    # threads. Not HF_TOKEN, which they also look for: the models are local.
    "HF_HOME", "HF_HUB_CACHE", "HF_HUB_OFFLINE", "SENTENCE_TRANSFORMERS_HOME",
    "TRANSFORMERS_OFFLINE", "TOKENIZERS_PARALLELISM", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS",
))
# Only a scenario with "surface": "live" gets these as well: what the
# td-builder-live server reads to reach a running TouchDesigner. The bridge's
# token is among them; most machines keep it in ~/.td_builder/api_token instead,
# and the server finds it there without any of these names.
TRIAL_ENV_KEPT_LIVE = frozenset((
    "TD_API_URL", "TD_API_TOKEN", "TD_API_TOKEN_FILE", "TD_LIVE_ERROR_CHECK",
    "TD_BUILDER_LIVE_ANY_ACCOUNT", "TD_BUILDER_LIVE_MAX_REQUEST_BYTES",
))
# What every trial gets whatever the shell holds.
TRIAL_ENV_SET = {
    # Auto-memory OFF, in every arm (found 2026-12-18 by sending a trial's
    # real request to a local stand-in API). Claude Code keys auto-memory to
    # the git repository, and a trial's cwd sits inside this repo (runs/ under
    # eval/agent_eval), so on a CLI with auto-memory (2.1.283 has it; the
    # 2.1.81 that captured baseline.json did not) every trial got the
    # maintainer's own ~/.claude/projects/<repo>/memory/MEMORY.md in its first
    # message, as instructions that "OVERRIDE any default behavior". The scorer
    # books ERROR when a transcript still reports an auto-memory path
    # (score.py, the auto-memory check), so a CLI that stops honouring this
    # variable cannot contaminate a run quietly.
    AUTO_MEMORY_OFF_ENV: "1",
    # Two minutes for the MCP server to start (milliseconds). Claude Code gives
    # it 30 seconds, then books it as failed and lets the model work with no
    # tool: one of round 2's 48 trials. Reproduced free on 2.1.354 with a server
    # made to need 35 s: "failed" without this, connected with it.
    "MCP_TIMEOUT": "120000",
    # One CLI version for a whole run: the identity records it once.
    "DISABLE_AUTOUPDATER": "1",
}


def trial_keeps_env(name: str, live: bool = False) -> bool:
    """Whether a trial inherits this variable; `live`: a trial with live tools."""
    upper = name.upper()
    return upper in TRIAL_ENV_KEPT or (live and upper in TRIAL_ENV_KEPT_LIVE)


def _subprocess_env(live: bool = False) -> dict:
    """A trial's environment: the kept names of this shell, then TRIAL_ENV_SET.

    D-A: subscription auth only. No key and no model override is on the kept
    list, so the CLI can only use its own login. What inheriting everything
    did (found 2026-12-23, CLI 2.1.354, in the requests the stand-in API
    records): every arm got an extra instruction paragraph and the account
    e-mail, and the skill arm five more bundled skills, which pushed the skill
    list past Claude Code's size limit (about 8,000 characters on a
    200K-context model), so td-builder-howto was listed by name only, without
    the description that says when to load it."""
    env = {k: v for k, v in os.environ.items() if trial_keeps_env(k, live)}
    env.update(TRIAL_ENV_SET)
    return env


def allowed_tools(live: bool) -> list:
    """Lane M --allowedTools names. Offline scenarios: the fixed 18-tool
    surface. Live scenarios additionally allow the td-builder-live tools MINUS
    save_td_project — the PERSISTENCE boundary: everything else a live
    scenario can break is recoverable precisely because the open project is
    never written to disk, so the save tool stays off the allowlist entirely
    (review F2; the scenarios' tool_not_called assertion still scores any
    attempt, but the damage path is removed). Residual soft boundary:
    execute_python_script could call project.save(); the live server's
    non-negotiables forbid it."""
    names = [MCP_PREFIX + t for t in OFFLINE_TOOLS]
    if live:
        import inproc
        names += [LIVE_MCP_PREFIX + t for t in inproc.live_tool_names()
                  if t != "save_td_project"]
    return names


def rule_path(path: Path) -> str:
    """Absolute path in Claude Code permission-rule form: `//` + POSIX path,
    with a Windows drive as `/c/...` (C:\\x -> //c/x). The CLI splits tool lists
    on commas AND spaces, so a path holding either cannot be a rule: refuse."""
    posix = Path(path).as_posix()
    m = re.match(r"^([A-Za-z]):/(.*)$", posix)
    out = f"//{m.group(1).lower()}/{m.group(2)}" if m else "//" + posix.lstrip("/")
    if re.search(r"[\s,]", out):
        raise ValueError(f"cannot express {posix!r} as a CLI permission rule "
                         f"(whitespace or comma)")
    return out


def claude_config_read_deny() -> str:
    """The skill arm's Read deny rule for Claude Code's own folder
    (CLAUDE_CONFIG_DIR, else ~/.claude). Claude Code saves a too-big tool
    answer under <that folder>/projects/<project>/<session>/tool-results/ and
    lets the session Read it without any permission rule (CLI 2.1.283,
    reproduced 2026-12-18: a 2-line Read of the saved get_operator_info answer
    came back and the trial booked ERROR). Without the rule a skill-arm model
    could read in full what every other arm sees only as a 2 KB preview. The
    folder also holds the maintainer's settings, skills and memory."""
    moved = os.environ.get("CLAUDE_CONFIG_DIR")
    return f"Read({rule_path(Path(moved))}/**)" if moved else "Read(~/.claude/**)"


def kb_deny_roots() -> list[Path]:
    """KB directories an opted-in Read must never reach: this checkout's and,
    from a worktree, the main tree's."""
    roots = [kb_root()]
    mt = main_tree()
    if mt is not None and (mt / "KB") not in roots:
        roots.append(mt / "KB")
    return roots


def builtin_tool_flags(scenario: dict, deny_roots,
                       run_dir: Path | None = None) -> tuple[list, list]:
    """(extra --allowedTools rules, --disallowedTools list) for the built-ins.

    Default: nothing allowed, the whole Lane-M denylist. A scenario listing
    `builtin_tools` (Read/Write/Edit only -- load_scenario enforces it) gets
    those tools released from the denylist and allowed ONLY as `Tool(./**)`,
    i.e. under the CLI's cwd, which is the run dir; Read of each KB root is
    denied explicitly on top. score.py re-checks every such call's path
    against the run dir, so this is the first line, not the only one.

    `run_dir` (skill arm only): the CLI's cwd is the skills home, not the run
    dir, so the rules name the run dir by absolute path instead. Outside its
    cwd Claude Code matches Write against Edit rules (2.1.283, 2026-12-18:
    `Write(<dir>/**)` alone was refused, `Edit(<dir>/**)` let the write
    through), so an opted-in Write brings its Edit rule along."""
    opted = [t for t in (scenario.get("builtin_tools") or ())]
    if not opted:
        return [], list(DISALLOWED_BUILTINS)
    if run_dir is None:
        allowed = [f"{t}(./**)" for t in opted]
    else:
        base = rule_path(run_dir)
        allowed = [f"{t}({base}/**)" for t in opted]
        if "Write" in opted and "Edit" not in opted:
            allowed.append(f"Edit({base}/**)")
    disallowed = [t for t in DISALLOWED_BUILTINS if t not in opted]
    if "Read" in opted:
        disallowed += [f"Read({rule_path(r)}/**)" for r in deny_roots]
    return allowed, disallowed


def available_builtins(scenario: dict) -> str:
    """The --tools value: the fixed set plus the scenario's opted-in built-ins."""
    return ",".join([*AVAILABLE_BUILTINS, *(scenario.get("builtin_tools") or ())])


def model_cli_command(exe: str, model_id: str, cfg_path: Path, scenario: dict,
                      live: bool, guided: bool, *, skills: bool = False,
                      experts: bool = True, run_dir: Path | None = None) -> list:
    """The `claude -p` argv for one Lane-M trial. With skills=False and
    experts=True this is the gate lane's command (tests pin it). Every arm
    loads project settings only (TRIAL_SETTING_SOURCES): no user hooks,
    plugins or model settings.

    experts=False: get_expert_prompt leaves --allowedTools and joins
    --disallowedTools, which removes it from the model's context.
    skills=True (cwd = the skills home): the Skill tool and Read join the
    available built-ins, Skill is allowed, Read is allowed under the cwd's
    .claude/skills (already the CLI's default inside its cwd; the rule makes
    it explicit), the KB roots are denied to Read, and
    nothing is pasted (guided must be False). A scenario's opted-in run-dir
    tools then name `run_dir` absolutely (builtin_tool_flags)."""
    extra_allowed, denied = builtin_tool_flags(scenario, kb_deny_roots(),
                                               run_dir=run_dir if skills else None)
    allowed = allowed_tools(live) + extra_allowed
    tools = available_builtins(scenario)
    if not experts:
        expert = MCP_PREFIX + EXPERT_TOOL
        allowed = [t for t in allowed if t != expert]
        denied = denied + [expert]
    if skills:
        if guided:
            raise ValueError("the skill arm pastes no guidance (guided must be False)")
        opted = tuple(scenario.get("builtin_tools") or ())
        tools = ",".join([tools, *(t for t in SKILL_ARM_BUILTINS if t not in opted)])
        allowed = allowed + [SKILL_TOOL, "Read(./.claude/skills/**)"]
        denied = [d for d in denied if d not in SKILL_ARM_BUILTINS]
        if "Read" not in opted:
            denied = denied + [f"Read({rule_path(r)}/**)" for r in kb_deny_roots()]
        denied = denied + [claude_config_read_deny()]
    cmd = [exe, "-p", "--model", model_id,
           "--output-format", "stream-json", "--verbose",
           "--mcp-config", str(cfg_path), "--strict-mcp-config",
           "--tools", tools,
           "--allowedTools", ",".join(allowed), "--disallowedTools", ",".join(denied),
           "--setting-sources", TRIAL_SETTING_SOURCES]
    if guided:
        cmd += ["--append-system-prompt", GUIDANCE_PATH.read_text(encoding="utf-8")]
    return cmd


def run_model_once(scenario: dict, trial_dir: Path, cfg: dict, model_id: str,
                   guided: bool, tvars: dict, *, skills=(),
                   experts: bool = True) -> tuple[NormalizedRun, Path]:
    """One Lane-M trial. `skills` (folders) turns on the skill arm for it;
    experts=False removes get_expert_prompt. The defaults are the gate lane."""
    work = trial_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    stage_fixtures(scenario, work)
    prompt = template_prompt(scenario, work, tvars)
    (trial_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    # Skill arm: the CLI runs from the skills home (see SKILLS_HOME). Every
    # arm refuses to run at all if anything above the trial would add context.
    cwd = stage_skills(skills, trial_dir) if skills else work
    refused = None
    leaks = context_leaks(trial_dir, files=context_files_for(bool(skills)))
    if leaks:
        refused = ("refused: these files above the trial would reach the model: "
                   f"{', '.join(leaks)}")

    # Live-surface scenarios also register td-builder-live and allow its tools;
    # offline scenarios keep the fixed 18-tool surface (hermeticity unchanged).
    live = scenario.get("surface") == "live"
    tmpl = MCP_LIVE_TMPL_PATH if live else MCP_TMPL_PATH
    # W7 hermeticity (W9): a fresh empty USER component dir per TRIAL — minted
    # here beside the per-trial mcp.eval.json so no trial can see another
    # trial's registrations (or the maintainer's real ~/.td_builder).
    user_dir = trial_dir / "user_dir"
    user_dir.mkdir(parents=True, exist_ok=True)
    # ...and a fresh palette root per trial. SEPARATE override: the palette root
    # is NOT under ~/.td_builder, so USER_DIR above does not cover it. Unpinned,
    # paths.user_palette_dir() falls back to the known-folder Documents, i.e. the
    # maintainer's REAL Derivative/Palette — and register_component is in the
    # fixed 18-tool surface (score.py OFFLINE_TOOLS), so EVERY offline trial can
    # reach it, not just the register_* scenarios. An agent that passes
    # save_to_palette=true then copies into that real palette while its registry
    # write lands in the pinned tmp user_dir above: a split state that leaves a
    # stray .tox with no registry entry (observed 2026-07-16). Mirrors the
    # session pin in tests/conftest.py::_user_dir_pin.
    palette_dir = trial_dir / "palette_dir"
    palette_dir.mkdir(parents=True, exist_ok=True)
    mcp_cfg = tmpl.read_text(encoding="utf-8") \
        .replace("{{PYTHON}}", Path(sys.executable).as_posix()) \
        .replace("{{REPO_ROOT}}", REPO_ROOT.as_posix()) \
        .replace("{{USER_DIR}}", user_dir.as_posix()) \
        .replace("{{PALETTE_DIR}}", palette_dir.as_posix())
    # Keep the template/substitution pair honest BY CONSTRUCTION: a token added
    # to a .tmpl without a matching .replace here would be handed to the server
    # as a LITERAL env value — a forgotten {{PALETTE_DIR}} becomes a relative dir
    # named "{{PALETTE_DIR}}" instead of an obvious failure, which is how a
    # hermeticity pin silently stops pinning. Fail loudly instead.
    leftover = sorted(set(re.findall(r"\{\{[A-Z_]+\}\}", mcp_cfg)))
    if leftover:
        raise RuntimeError(
            f"{tmpl.name}: unsubstituted template token(s) {leftover} — every "
            f"token must be replaced before the MCP config is materialized")
    cfg_path = trial_dir / "mcp.eval.json"
    cfg_path.write_text(mcp_cfg, encoding="utf-8")

    try:
        cmd = model_cli_command(_cli_exe(cfg), model_id, cfg_path, scenario, live,
                                guided, skills=bool(skills), experts=experts,
                                run_dir=work)
    except ValueError as e:      # a run dir no permission rule can express
        cmd, refused = None, refused or f"cannot build the CLI command: {e}"

    timeout_s = (scenario.get("budgets") or {}).get("timeout_s",
                                                    cfg["default_timeout_s"])
    t0 = time.time()
    runner_error = refused
    stdout, stderr, rc = "", "", None
    if not refused:
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace",
                                  cwd=str(cwd), env=_subprocess_env(live),
                                  timeout=timeout_s)
            stdout, stderr, rc = proc.stdout, proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as e:
            stdout = (e.stdout or b"").decode("utf-8", "replace") \
                if isinstance(e.stdout, bytes) else (e.stdout or "")
            stderr = (e.stderr or b"").decode("utf-8", "replace") \
                if isinstance(e.stderr, bytes) else (e.stderr or "")
            runner_error = f"timeout after {timeout_s}s (wall-clock budget)"
        except OSError as e:
            runner_error = f"spawn failed: {e}"

    transcript = trial_dir / "transcript.jsonl"
    transcript.write_text(stdout or "", encoding="utf-8")
    (trial_dir / "stderr.log").write_text(stderr or "", encoding="utf-8")

    run = parse_stream_json((stdout or "").splitlines())
    run.lane = "model"
    if run.duration_s is None:
        run.duration_s = round(time.time() - t0, 2)
    if runner_error:
        run.runner_error = runner_error
    elif rc not in (0, None) and run.raw_result_event is None:
        run.runner_error = f"cli exited {rc} with no result event; stderr tail: " \
                           f"{(stderr or '')[-300:]}"
    meta = {
        "scenario": scenario["id"], "returncode": rc,
        "timeout_s": timeout_s, "work_dir": work.resolve().as_posix(),
        "guided": guided, "model_requested": model_id,
        "model_observed": run.model_id,
    }
    # Arm facts only when an arm is on: guided and bare trials write no arm fields.
    if skills:
        meta["skills"] = sorted(Path(d).name for d in skills)
        meta["cwd"] = Path(cwd).resolve().as_posix()
    if not experts:
        meta["experts"] = False
    (trial_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return run, work


# ---------------------------------------------------------------------------
# Lane R — in-process replay of blessed traces
# ---------------------------------------------------------------------------
def _template_args(obj, work: Path, tvars: dict):
    if isinstance(obj, str):
        out = obj.replace("{{RUN_DIR}}", work.resolve().as_posix())
        for k, v in tvars.items():
            out = out.replace("{{" + k + "}}", v)
        return out
    if isinstance(obj, list):
        return [_template_args(x, work, tvars) for x in obj]
    if isinstance(obj, dict):
        return {k: _template_args(v, work, tvars) for k, v in obj.items()}
    return obj


def run_replay_once(scenario: dict, trial_dir: Path, tvars: dict) -> tuple[NormalizedRun, Path]:
    import inproc
    work = trial_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    stage_fixtures(scenario, work)

    trace_path = TRACES_DIR / f"{scenario['id']}.jsonl"
    run = NormalizedRun(lane="replay")
    if not trace_path.exists():
        run.runner_error = f"no blessed trace at {trace_path.name}"
        return run, work

    inproc.ensure_warm()
    probe = inproc.get_probe()

    # Connection barrier, replay-side mirror (R-3): a mandatory
    # get_server_info preamble — positive evidence before any scored call.
    info = probe.call("get_server_info", {})
    if not info.ok:
        run.runner_error = "in-process server failed get_server_info preamble"
        return run, work
    run.connection_evidence = "in_process"

    # Live-surface scenarios replay their live-tool calls against the
    # in-process td-builder-live server (reached only when td_live_running
    # held, i.e. TD is up). Same barrier: positive get_td_info evidence first.
    live_probe, live_names = None, frozenset()
    if scenario.get("surface") == "live":
        live_probe = inproc.get_live_probe()
        live_names = frozenset(inproc.live_tool_names())
        td_info = live_probe.call("get_td_info", {})
        if not td_info.ok:
            run.runner_error = "in-process live server failed get_td_info preamble"
            return run, work
        run.live_connection_evidence = "in_process"

    steps = [json.loads(ln) for ln in
             trace_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    t0 = time.time()
    with inproc.trial_user_store(trial_dir):
        for step in steps:
            if "_meta" in step:
                continue
            args = _template_args(step.get("args") or {}, work, tvars)
            is_live = live_probe is not None and step["tool"] in live_names
            r = (live_probe if is_live else probe).call(step["tool"], args)
            run.tool_calls.append(ToolCall(name=step["tool"], args=args, ok=r.ok,
                                           result_text=r.text, live=is_live))
    run.duration_s = round(time.time() - t0, 2)
    (trial_dir / "replay_calls.json").write_text(json.dumps(
        [{"tool": tc.name, "ok": tc.ok} for tc in run.tool_calls], indent=2),
        encoding="utf-8")
    return run, work


# ---------------------------------------------------------------------------
# Sweep orchestration
# ---------------------------------------------------------------------------
def select_scenarios(args) -> list:
    paths = sorted(SCENARIOS_DIR.glob("s*.json"))
    scenarios = [load_scenario(p) for p in paths]
    if args.scenario:
        wanted = set(args.scenario)
        scenarios = [s for s in scenarios
                     if s["id"] in wanted or s["id"].split("_")[0] in wanted]
        missing = wanted - {s["id"] for s in scenarios} \
            - {s["id"].split("_")[0] for s in scenarios}
        if missing:
            raise SystemExit(f"unknown scenario(s): {sorted(missing)}")
    return scenarios


def _score_one(scenario, run, work, cfg, skills_root: Path | None = None):
    scenario = dict(scenario)
    scenario["_tolerated_builtin_tools"] = cfg.get("tolerated_builtin_tools") or []
    if skills_root is not None:
        scenario["_skills_root"] = str(skills_root)
    return score_scenario(scenario, run, work)


def run_sweep(args, cfg, scenarios, lane, model_id, identity) -> dict:
    run_id = args.run_id or f"{lane}-{time.strftime('%Y%m%d-%H%M%S')}"
    root = Path(args.runs_dir) if args.runs_dir else RUNS_DIR
    sweep_dir = root / run_id
    sweep_dir.mkdir(parents=True, exist_ok=False)
    spend_cap = args.spend_cap if args.spend_cap is not None \
        else cfg["sweep_spend_cap_usd"]
    spent = 0.0
    aborted = None

    n_trials = args.n if args.capture_baseline else args.k
    results: dict[str, list] = {}
    arm = arm_from_args(args)

    def model_trial(sc, trial_dir, tvars):
        run, work = run_model_once(sc, trial_dir, cfg, model_id, arm.guided, tvars,
                                   **arm.run_kwargs())
        root = skills_root_for(trial_dir) if arm.skills else None
        return run, _score_one(sc, run, work, cfg, skills_root=root)

    for sc in scenarios:
        sid = sc["id"]
        tvars, skip_reason = resolve_requires(sc.get("requires"))
        if not skip_reason:
            skip_reason = td_file_tools_skip(sc, lane)
        # Replay lane: a scenario with no blessed trace is a SKIP (precondition
        # absent), never an ERROR — the replay-gate only covers what's blessed.
        if lane == "replay" and not skip_reason \
                and not (TRACES_DIR / f"{sid}.jsonl").exists():
            skip_reason = "no blessed trace (not yet captured via --bless)"
        trials = []
        for t in range(n_trials):
            trial_dir = sweep_dir / (sid if n_trials == 1 else f"{sid}.t{t + 1}")
            trial_dir.mkdir(parents=True, exist_ok=True)
            if skip_reason:
                res = score_mod.ScoreResult(scenario_id=sid, lane=lane,
                                            verdict="SKIP", error=skip_reason)
            elif aborted:
                res = score_mod.ScoreResult(
                    scenario_id=sid, lane=lane, verdict="ERROR",
                    error=f"sweep aborted: {aborted}")
            else:
                if lane == "model":
                    run, res = model_trial(sc, trial_dir, tvars)
                    spent += float(run.cost_usd or 0.0)
                else:
                    run, work = run_replay_once(sc, trial_dir, tvars)
                    res = _score_one(sc, run, work, cfg)
                if spend_cap and spent > spend_cap:
                    # R-1: the spend cap is a sweep-level HARD budget. The run
                    # that crossed it stays scored; everything after is ERROR.
                    aborted = f"spend cap ${spend_cap:.2f} exceeded (${spent:.2f})"
            (trial_dir / "score.json").write_text(
                json.dumps(res.to_json(), indent=2, sort_keys=True), encoding="utf-8")
            trials.append(res)
            print(f"[{lane}] {sid} trial {t + 1}/{n_trials}: {res.verdict}"
                  + (f" ({res.error})" if res.error else ""), file=sys.stderr)

        # Escalation (§5): gate sweeps at k=1 — a FAIL triggers reruns,
        # red iff <2-of-3 pass. Never for baseline capture or ERROR/SKIP, and
        # suppressed by --no-escalation (shakeout sweeps where reruns just burn
        # spend on known rot).
        if (lane == "model" and not args.capture_baseline and n_trials == 1
                and not args.no_escalation
                and trials[0].verdict == "FAIL" and not aborted):
            for r in range(cfg["escalation_reruns"]):
                trial_dir = sweep_dir / f"{sid}.esc{r + 1}"
                trial_dir.mkdir(parents=True, exist_ok=True)
                run, res = model_trial(sc, trial_dir, tvars)
                spent += float(run.cost_usd or 0.0)
                (trial_dir / "score.json").write_text(
                    json.dumps(res.to_json(), indent=2, sort_keys=True),
                    encoding="utf-8")
                trials.append(res)
                print(f"[{lane}] {sid} escalation {r + 1}: {res.verdict}",
                      file=sys.stderr)
        results[sid] = trials

    return {"run_id": run_id, "sweep_dir": sweep_dir, "results": results,
            "spent_usd": round(spent, 4), "aborted": aborted,
            "identity": identity, "lane": lane, "arm": arm.describe(),
            # The compare counts a scenario only where a FAIL is red, and a
            # gate scenario's FAIL is red at any baseline pass rate.
            "gates": sorted(s["id"] for s in scenarios if s.get("gate"))}


def combine_verdict(trials: list) -> str:
    """m-of-k over the SCORED (PASS/FAIL) trials; ERROR/SKIP are excluded from
    the denominator and dominate only when nothing scored.

    FAIL requires FAILs to be a STRICT MAJORITY of scored trials — not merely
    "not a pass-majority". This is load-bearing: an ERROR in an escalation
    rerun must never flip a wash into a FAIL. e.g. [FAIL, PASS, ERROR] scores as
    a 1-1 wash → PASS (don't cry regression on a harness fault), and
    [FAIL, PASS] (tie) → PASS. A lone [FAIL] with no clean rerun → FAIL (the one
    signal we have is FAIL); [FAIL, FAIL, PASS] → FAIL (2-of-3 fail)."""
    scored = [t for t in trials if t.verdict in ("PASS", "FAIL")]
    if not scored:
        if any(t.verdict == "SKIP" for t in trials):
            return "SKIP"
        return "ERROR"
    fails = sum(1 for t in scored if t.verdict == "FAIL")
    return "FAIL" if fails * 2 > len(scored) else "PASS"


def write_outputs(args, cfg, sweep: dict, scenarios: list) -> int:
    sweep_dir: Path = sweep["sweep_dir"]
    results = sweep["results"]
    by_id = {s["id"]: s for s in scenarios}

    combined = {sid: combine_verdict(trials) for sid, trials in results.items()}
    fingerprints = {sid: sorted({fp for t in trials for fp in t.fingerprints})
                    for sid, trials in results.items()}

    # canonical verdict set — NO timing/cost/run-id inside (Lane R determinism
    # is proven by byte-comparing this file across consecutive sweeps)
    verdicts = {
        "lane": sweep["lane"],
        "identity": sweep["identity"],
        "scenarios": {sid: {"verdict": combined[sid],
                            "fingerprints": fingerprints[sid],
                            "trials": [t.verdict for t in results[sid]]}
                      for sid in sorted(results)},
    }
    (sweep_dir / "verdicts.json").write_text(
        json.dumps(verdicts, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    report = {
        "run_id": sweep["run_id"], "lane": sweep["lane"],
        "spent_usd": sweep["spent_usd"], "aborted": sweep["aborted"],
        "identity": sweep["identity"],
        "scenarios": {sid: {
            "verdict": combined[sid],
            "gate_eligible": bool(by_id[sid].get("gate")),
            "trials": [t.to_json() for t in results[sid]],
        } for sid in sorted(results)},
    }
    if sweep["lane"] == "model":
        # Which arm produced the numbers (AB_GUIDANCE.md); the per-trial
        # uptake record is each trial's advisory.guidance. Replay: absent.
        report["arm"] = sweep.get("arm")
    (sweep_dir / "report.json").write_text(json.dumps(report, indent=2),
                                           encoding="utf-8")

    if not args.no_stage:
        _stage_markdown(sweep, combined, fingerprints, by_id)

    n_err = sum(1 for v in combined.values() if v == "ERROR")
    lane_name = "replay-gate" if sweep["lane"] == "replay" else "agent-gate"
    print(f"\n{'=' * 64}\n{lane_name.upper()} — run {sweep['run_id']}")
    for sid in sorted(combined):
        gate = "gate" if by_id[sid].get("gate") else "aspirational"
        fps = f"  [{'; '.join(fingerprints[sid][:3])}]" if fingerprints[sid] else ""
        print(f"  {combined[sid]:5s} {sid:22s} ({gate}){fps}")
    print(f"  spend: ${sweep['spent_usd']:.2f}"
          + (f"  ABORTED: {sweep['aborted']}" if sweep["aborted"] else ""))
    uptake = uptake_summary(results)
    if sweep["lane"] == "model" and uptake:
        print(f"  guidance uptake ({_arm_label(sweep.get('arm'))}): {uptake}")
    skipped = {sid: next((t.error for t in results[sid] if t.error), "")
               for sid, v in combined.items() if v == "SKIP"}
    if skipped:
        print(f"  SKIPPED {len(skipped)} of {len(combined)} (not run, not compared):")
        for sid, why in sorted(skipped.items()):
            print(f"    {sid}: {why}")
    print("=" * 64)
    if sweep["lane"] == "replay":
        print("NOTE: this is the REPLAY-GATE (harness integrity under blessed "
              "traces). It is NOT the agent-gate — no model was measured.")

    gate_reds = [sid for sid, v in combined.items()
                 if v == "FAIL" and by_id[sid].get("gate")]
    if sweep["aborted"] or n_err:
        return 2
    return 1 if gate_reds else 0


def _arm_label(arm: dict | None) -> str:
    """none | pasted | skill, '+experts' or '-experts' (ab_report's labels)."""
    import ab_report
    return ab_report.arm_label(arm)


def uptake_summary(results: dict) -> str | None:
    """One line over every trial that ran: how many loaded a skill (and how
    many of those before their first build) and how many fetched an expert."""
    import ab_report
    gs = [t.advisory["guidance"] for trials in results.values() for t in trials
          if (t.advisory or {}).get("guidance") is not None]
    if not gs:
        return None
    c = ab_report.guidance_counts(gs)
    return (f"skill loaded in {c['skill_loaded']}/{len(gs)} trials "
            f"({c['skill_loaded_before_build']} before the first build); experts fetched "
            f"in {c['expert_trials']}/{len(gs)} trials ({c['expert_calls']} get_expert_prompt calls)")


def _stage_markdown(sweep, combined, fingerprints, by_id):
    sd = stage_dir()
    sd.mkdir(parents=True, exist_ok=True)
    lane_name = "replay-gate" if sweep["lane"] == "replay" else "agent-gate"
    lines = [
        f"# Agent eval — {lane_name} run `{sweep['run_id']}`", "",
        "Lane semantics (honesty rule): **replay-gate** = tool contract + KB + "
        "builder under blessed traces (deterministic, no model); **agent-gate** "
        "= model-in-the-loop. A green replay-gate never counts as the "
        "agent-gate passing.", "",
        "| scenario | verdict | tier | failure fingerprints |", "|---|---|---|---|",
    ]
    for sid in sorted(combined):
        tier = "gate" if by_id[sid].get("gate") else "aspirational"
        lines.append(f"| {sid} | {combined[sid]} | {tier} | "
                     f"{'; '.join(fingerprints[sid]) or '—'} |")
    lines += ["", f"Spend: ${sweep['spent_usd']:.2f}"
              + (f" — **ABORTED: {sweep['aborted']}**" if sweep["aborted"] else ""),
              "", "Identity:", "```json",
              json.dumps(sweep["identity"], indent=2, sort_keys=True), "```"]
    (sd / "AGENT_EVAL.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copy2(sweep["sweep_dir"] / "report.json", sd / "details.json")


# ---------------------------------------------------------------------------
# Baseline capture / compare / bless
# ---------------------------------------------------------------------------
def _scenario_versions_on_disk() -> dict:
    """{id: version} for every scenario file, read leniently — merge
    bookkeeping must not die on a malformed or schema-drifted file."""
    out = {}
    for p in sorted(SCENARIOS_DIR.glob("s*.json")):
        try:
            sc = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if sc.get("id"):
            out[sc["id"]] = sc.get("version")
    return out


def _baseline_membership(rec: dict) -> str | None:
    """Which set a baseline scenario record belongs to, derived from the
    RECORD alone so records reused across a partial recapture keep their
    earned membership. Semantics mirror the fresh-capture rules and
    checkpoint.py: gate is EARNED n/n-PASS (§5); all-SKIP joins no set;
    all-ERROR is unmeasurable (harness fault — NOT "the model can't do it",
    must not hide in aspirational); a checkpoint-shaped record with
    complete=False stays incomplete."""
    verdicts = rec.get("verdicts") or []
    scored = [v for v in verdicts if v in ("PASS", "FAIL")]
    if rec.get("complete") is False or not verdicts:
        return "incomplete_set"
    if all(v == "SKIP" for v in verdicts):
        return None
    if not scored:
        return "unmeasurable_set"
    if rec.get("gate_eligible") and rec.get("pass_rate") == 1.0 \
            and len(scored) == len(verdicts):
        return "gate_set"
    return "aspirational_set"


def capture_baseline(args, cfg, sweep: dict, scenarios: list):
    by_id = {s["id"]: s for s in scenarios}
    prior = json.loads(BASELINE_PATH.read_text(encoding="utf-8")) \
        if BASELINE_PATH.exists() else None
    out = {
        "captured_with": {"lane": sweep["lane"], "n": args.n,
                          "config": args.config, "run_id": sweep["run_id"]},
        "identity": sweep["identity"],
        "scenarios": {}, "gate_set": [], "aspirational_set": [],
        "unmeasurable_set": [], "incomplete_set": [],
    }
    for sid, trials in sorted(sweep["results"].items()):
        verdicts = [t.verdict for t in trials]
        scored = [v for v in verdicts if v in ("PASS", "FAIL")]
        pass_rate = (sum(1 for v in scored if v == "PASS") / len(scored)) \
            if scored else None
        fps: dict[str, int] = {}
        for t in trials:
            for fp in t.fingerprints:
                fps[fp] = fps.get(fp, 0) + 1
        med = {}
        for key in ("turns", "tool_calls", "cost_usd", "wall_s"):
            vals = [t.advisory.get(key) for t in trials
                    if t.advisory.get(key) is not None]
            med[key] = round(statistics.median(vals), 4) if vals else None
        out["scenarios"][sid] = {
            "version": by_id[sid]["version"],
            "gate_eligible": bool(by_id[sid].get("gate")),
            "n": len(trials), "verdicts": verdicts, "pass_rate": pass_rate,
            "failure_fingerprints": dict(sorted(fps.items())),
            "advisory_median": med,
        }

    # B1 (PR #37 post-merge audit): a scenario-SUBSET capture MERGES with the
    # committed baseline — non-swept records are reused verbatim, never
    # silently erased. Before this, the documented partial re-bless
    # (--capture-baseline --scenario s05 ...) dropped baseline.json from 14
    # scenarios to 3 and blinded Lane R's --compare to the other 11.
    recaptured = sorted(out["scenarios"])
    reused, dropped, version_drift, skip_stomped = [], [], [], []
    if prior:
        prior_scenarios = prior.get("scenarios") or {}
        left_out = sorted(set(prior_scenarios) - set(out["scenarios"]))
        if left_out:
            on_disk = _scenario_versions_on_disk()
            for sid in left_out:
                if sid not in on_disk:
                    dropped.append(sid)  # scenario file deleted — record dies
                    continue
                rec = prior_scenarios[sid]
                out["scenarios"][sid] = rec
                reused.append(sid)
                if rec.get("version") != on_disk[sid]:
                    version_drift.append(sid)
        # A recaptured scenario whose trials ALL skipped/errored replaces a
        # prior record with real measurements — legal (it was explicitly
        # swept) but worth a loud flag; baseline.json is git-tracked.
        skip_stomped = [
            sid for sid in recaptured if sid in prior_scenarios
            and not [v for v in out["scenarios"][sid]["verdicts"]
                     if v in ("PASS", "FAIL")]
            and [v for v in (prior_scenarios[sid].get("verdicts") or [])
                 if v in ("PASS", "FAIL")]]

    if reused or dropped:
        out["captured_with"]["partial"] = True
        out["captured_with"]["recaptured"] = recaptured
        # Mixed-snapshot disclosure (same convention as the 2026-07-05
        # capture): reused records carry statistics measured under the PRIOR
        # identity, while the file's top-level identity block describes only
        # this sweep. Record the reuse + any identity drift in _provenance.
        mism, _ = identity_mod.identity_mismatches(
            sweep["identity"],
            identity_mod.with_known_setting_sources(prior.get("identity")),
            identity_mod.AGENT_IDENTITY_FIELDS
            + identity_mod.AGENT_IDENTITY_WARN_FIELDS)
        prov = dict(prior.get("_provenance") or {})
        prov[f"partial_recapture_{sweep['run_id']}"] = {
            "recaptured": recaptured,
            "reused_verbatim": reused,
            "dropped_stale_records": dropped,
            "reused_from_capture": {
                k: (prior.get("captured_with") or {}).get(k)
                for k in ("run_id", "lane", "n")},
            "identity_drift_vs_prior": (
                {f: {"prior": old, "current": cur} for f, old, cur in mism}
                or "none"),
            "note": "reused records carry statistics measured under the PRIOR "
                    "identity; the top-level identity block describes the "
                    "recaptured scenarios only.",
        }
        out["_provenance"] = prov
    elif prior and prior.get("_provenance"):
        print("[capture] full recapture: prior _provenance NOT carried forward "
              "(fresh baseline) — write a fresh provenance note before "
              "committing.")

    for sid in sorted(out["scenarios"]):
        member = _baseline_membership(out["scenarios"][sid])
        if member:
            out[member].append(sid)

    BASELINE_PATH.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    sd = stage_dir()
    sd.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BASELINE_PATH, sd / "baseline.json")
    print(f"\nbaseline captured -> {BASELINE_PATH}\n  gate_set: {out['gate_set']}"
          f"\n  aspirational: {out['aspirational_set']}"
          + (f"\n  UNMEASURABLE (all-ERROR — harness fault, investigate): "
             f"{out['unmeasurable_set']}" if out['unmeasurable_set'] else "")
          + (f"\n  INCOMPLETE (partial-checkpoint records): "
             f"{out['incomplete_set']}" if out['incomplete_set'] else ""))
    if reused:
        print(f"  MERGED with prior baseline: reused {len(reused)} non-swept "
              f"record(s) verbatim: {reused}")
    if dropped:
        print(f"  dropped {len(dropped)} prior record(s) whose scenario file "
              f"no longer exists: {dropped}")
    if version_drift:
        print(f"  WARNING: reused record(s) {version_drift} predate an edit to "
              f"their scenario file (version drift) — those scenarios need "
              f"their own recapture (README § Re-baseline).")
    if skip_stomped:
        print(f"  WARNING: recaptured record(s) {skip_stomped} scored nothing "
              f"(all SKIP/ERROR) but replaced prior records with real "
              f"measurements — restore from git if unintended.")


# --compare's exit code when it compared fewer scenarios than --min-compared
# (ticket 67). With no --min-compared the minimum is 1: a compare that
# compared nothing is never green. Until 2026-12 `compared 0, skipped 21`
# exited 0, and the nightly showed green.
EXIT_TOO_FEW_COMPARED = 4
DEFAULT_MIN_COMPARED = 1


def compare_against(args, sweep: dict) -> int:
    """Diff the sweep's verdicts against a baseline. Exit 0 clean, 1 a
    regression (baseline pass rate 1.0, now FAIL) or a gate scenario FAILed,
    3 refused (identity drift), 4 fewer scenarios compared than the minimum
    (EXIT_TOO_FEW_COMPARED).

    A scenario is COMPARED only when it was scored now (PASS or FAIL), the
    baseline holds a pass rate for it, and a FAIL now would turn the run red:
    its baseline is 5/5 (the FAIL is a regression) or it is a gate scenario
    (sweep["gates"]). One the baseline has no pass rate for (s18: blessed
    trace, never captured), or one recorded below 5/5 that is not a gate
    scenario, is replayed and shown, but cannot fail the run, so it is not
    counted (code review 2026-12-23, finding 14). A model-lane FAIL on a
    scenario recorded at 4/5 is what 4/5 means, so it stays out of the red."""
    prior = json.loads(Path(args.compare).read_text(encoding="utf-8"))
    fields = identity_mod.AGENT_IDENTITY_FIELDS
    if sweep["lane"] == "replay":
        # Cross-lane compare (the documented replay-vs-committed-baseline flow):
        # a replay sweep has NO model or CLI in the loop, so those two fields
        # are structurally None and comparing them to a model-lane baseline
        # would refuse forever. guidance_hash joins the exclusion (PR #37
        # post-merge audit): replay injects no guidance either, but
        # build_identity re-reads guidance.md from disk on every lane, so the
        # field measures an artifact that plays no part in a replay sweep and
        # every guidance.md edit would false-refuse this compare permanently.
        # The comparison still refuses on every environment field replay
        # actually exercises (scenario set, server, KB, tool surfaces).
        # setting_sources joins them: it says what a trial's CLI loaded, and
        # replay starts no CLI.
        fields = tuple(f for f in fields
                       if f not in ("model_id", "cli_version", "guidance_hash",
                                    "setting_sources"))
        print("[compare] replay lane: model_id/cli_version/guidance_hash/"
              "setting_sources excluded from the identity check (model-lane "
              "facts; a replay sweep has no model, no CLI, and injects no "
              "guidance)", file=sys.stderr)
    # A model-lane baseline from before setting_sources loaded the CLI's
    # default sources (identity.with_known_setting_sources): known, so compared.
    prior_identity = identity_mod.with_known_setting_sources(prior.get("identity"))
    mism, unknown = identity_mod.identity_mismatches(
        sweep["identity"], prior_identity, fields)
    # A/B arm fields: compared only when either side carries one, so two runs
    # without an arm compare exactly as before.
    mism += identity_mod.arm_identity_mismatches(sweep["identity"], prior_identity)
    if unknown:
        print(f"[compare] WARNING: prior baseline has no identity for "
              f"{unknown} — treating as unknown, proceeding.", file=sys.stderr)
    if mism:
        print("[compare] identity mismatch vs prior baseline:", file=sys.stderr)
        for f, old, cur in mism:
            print(f"    {f}: prior={old!r} current={cur!r}", file=sys.stderr)
        if not args.allow_identity_drift:
            print("[compare] REFUSING comparison (§7). Re-baseline, or pass "
                  "--allow-identity-drift to proceed marked NON-COMPARABLE.",
                  file=sys.stderr)
            return 3
        print("[compare] NON-COMPARABLE (identity drift overridden)", file=sys.stderr)

    # Soft tier: warn-only, exit-code-neutral by construction. Printed to
    # stdout (unlike the hard-tier stderr lines) so it reaches CI's
    # $GITHUB_STEP_SUMMARY through the tee alongside the DELTA table.
    warn_mism, warn_unknown = identity_mod.identity_mismatches(
        sweep["identity"], prior.get("identity"),
        identity_mod.AGENT_IDENTITY_WARN_FIELDS)
    for f, old, cur in warn_mism:
        print(f"[compare] WARNING (soft identity) {f}: prior={old!r} "
              f"current={cur!r} — the code under test changed since the "
              f"baseline; a FAIL below is a regression in that code. "
              f"Proceeding.")
    if warn_unknown:
        print(f"[compare] WARNING: prior baseline has no soft identity for "
              f"{warn_unknown} — unknown, proceeding (stamped at next capture).")

    combined = {sid: combine_verdict(t) for sid, t in sweep["results"].items()}
    gates = set(sweep.get("gates") or ())
    minimum = getattr(args, "min_compared", None) or DEFAULT_MIN_COMPARED
    print(f"\nDELTA vs {args.compare}:")
    regressions, gate_fails, compared, skipped = [], [], 0, 0
    no_rate, cannot_fail = [], []
    for sid in sorted(combined):
        pr = (prior.get("scenarios") or {}).get(sid, {}).get("pass_rate")
        cur = combined[sid]
        marker = ""
        if cur == "SKIP":
            skipped += 1
            marker = "  (skipped: not compared)"
        elif cur in ("PASS", "FAIL"):
            if pr is None:
                no_rate.append(sid)
                marker = "  (no pass rate in the baseline: not compared)"
            elif pr == 1.0 or sid in gates:
                compared += 1
            else:
                cannot_fail.append(f"{sid} (baseline pass rate {pr}, not a gate scenario)")
                marker = "  (below 5/5 and not a gate scenario: not compared)"
        if pr == 1.0 and cur == "FAIL":
            marker = "  <-- REGRESSION vs 5/5 baseline"
            regressions.append(sid)
        elif pr is not None and sid in gates and cur == "FAIL":
            marker = "  <-- gate scenario FAILED"
            gate_fails.append(sid)
        elif pr not in (None, 1.0) and cur == "PASS":
            marker = "  (improved vs baseline)" + (
                "" if sid in gates else "; below 5/5 and not a gate scenario: not compared")
        print(f"  {sid:22s} baseline_pass_rate={pr}  now={cur}{marker}")
    print(f"\ncompared {compared}, skipped {skipped}, "
          f"regressions {len(regressions)}"
          + (f": {', '.join(regressions)}" if regressions else ""))
    if gate_fails:
        print(f"gate scenarios failed: {', '.join(gate_fails)} (baseline below 5/5; "
              f"a gate scenario's FAIL is red at any pass rate)")
    if no_rate:
        print(f"not compared, no pass rate in the baseline: {', '.join(no_rate)} "
              f"(a capture that records them makes them count)")
    if cannot_fail:
        print(f"not compared, a FAIL cannot turn the run red: {', '.join(cannot_fail)}")
    if compared < minimum:
        # Also when it found a regression: the regression stays in the line
        # above, and the workflow annotates both.
        print(f"TOO FEW COMPARED: {compared} compared, the minimum is {minimum} "
              f"(--min-compared). The scenarios above that were skipped, errored, "
              f"have no baseline pass rate, or are below 5/5 and not a gate "
              f"scenario did not count.")
        return EXIT_TOO_FEW_COMPARED
    # A regression is a red result, not a footnote: exit 1 (main keeps the
    # worst of this and the sweep's own code: 4 too few > 3 refused > 2 error
    # > 1 red; 3 never meets 4, a refused compare counts nothing). A gate
    # scenario's FAIL is red in the sweep's own code too; the compare says so
    # as well, so that "compared" means "a FAIL here is red" in this function.
    return 1 if regressions or gate_fails else 0


def bless(args, cfg):
    root = Path(args.runs_dir) if args.runs_dir else RUNS_DIR
    sweep_dir = root / args.bless
    if not sweep_dir.is_dir():
        raise SystemExit(f"run '{args.bless}' not found under {root}")
    TRACES_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    for score_file in sorted(sweep_dir.glob("*/score.json")):
        data = json.loads(score_file.read_text(encoding="utf-8"))
        if data.get("verdict") != "PASS" or data.get("lane") != "model":
            continue
        trial_dir = score_file.parent
        meta = json.loads((trial_dir / "meta.json").read_text(encoding="utf-8"))
        run = score_mod.load_transcript(trial_dir / "transcript.jsonl")
        work_posix = meta["work_dir"]
        sid = data["scenario"]
        sc_path = SCENARIOS_DIR / f"{sid}.json"
        sc_version = load_scenario(sc_path)["version"] if sc_path.exists() else None
        lines = [json.dumps({"_meta": {
            "scenario": sid, "blessed_from": f"{args.bless}/{trial_dir.name}",
            "scenario_version": sc_version, "note":
                "calls-only trace (tool + args, {{RUN_DIR}}-templated); result "
                "envelopes deliberately NOT stored — replay re-executes and "
                "re-scores (design §7: storing them would leak KB-derived text "
                "into the repo)."}})]
        # Robust {{RUN_DIR}} templating: the model may echo the path with
        # backslashes or a trailing slash. Normalize both the JSON and the
        # needle to forward-slash + strip trailing slash before replacing, and
        # WARN if a build's output_dir failed to template (would hard-code an
        # absolute machine path into the committed trace).
        needle = work_posix.rstrip("/")
        for tc in run.tool_calls:
            args_json = json.dumps({"tool": tc.name, "args": tc.args})
            args_json = args_json.replace("\\\\", "/").replace(needle, "{{RUN_DIR}}")
            lines.append(args_json)
            if tc.name == "td_build_project":
                od = str((tc.args or {}).get("output_dir") or "")
                if od and needle.lower() not in od.replace("\\", "/").lower():
                    print(f"  WARNING: {sid} build output_dir {od!r} does not "
                          f"contain the run dir — trace may hard-code a path")
        out = TRACES_DIR / f"{sid}.jsonl"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        # Guard: no absolute machine path may survive into a committed trace.
        residue = out.read_text(encoding="utf-8")
        if needle.lower() in residue.lower():
            print(f"  WARNING: {sid} trace still contains an absolute path after "
                  f"templating — inspect traces/{sid}.jsonl before committing")
        print(f"blessed {sid} <- {trial_dir.name} ({len(run.tool_calls)} calls)")
        n += 1
    if not n:
        print("nothing blessed (no PASSing model trials in that run)")


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="TD Builder agent eval (two lanes)")
    ap.add_argument("--lane", choices=["model", "replay"], default=None)
    ap.add_argument("--scenario", action="append", default=None,
                    help="run only these scenario ids (repeatable; sNN prefix ok)")
    ap.add_argument("--all", action="store_true",
                    help="(model lane) run all scenarios, not just gate-eligible")
    ap.add_argument("--k", type=int, default=None,
                    help="trials per scenario (default: config gate_k=1 + escalation)")
    ap.add_argument("--n", type=int, default=None,
                    help="baseline-capture trials per scenario (default config baseline_n)")
    ap.add_argument("--capture-baseline", action="store_true")
    ap.add_argument("--compare", default=None,
                    help="prior baseline.json to diff against (refuses on identity mismatch)")
    ap.add_argument("--min-compared", type=int, default=None, metavar="N",
                    help="(with --compare) exit 4 when fewer than N scenarios were "
                         "compared with the baseline (default 1: a compare that "
                         "compared nothing is red). The nightly passes the number "
                         "a runner without TouchDesigner compares (kb-full.yml)")
    ap.add_argument("--allow-identity-drift", action="store_true")
    ap.add_argument("--allow-env-file", action="store_true",
                    help="run although a .env in this checkout gives every trial's "
                         "server settings; the identity names them")
    ap.add_argument("--bless", default=None, metavar="RUN_ID",
                    help="promote a passing model run's tool sequences to traces/")
    ap.add_argument("--config", choices=["guided", "bare", "skills"], default="guided",
                    help="guided = canonical guidance injected (the documented "
                         "product, gates); bare = weakest-client floor (advisory); "
                         "skills = the A/B skill arm: the --skill-dir folders "
                         "installed as the trial's project skills, Skill tool on, "
                         "nothing pasted (AB_GUIDANCE.md)")
    ap.add_argument("--skill-dir", action="append", default=None, metavar="DIR",
                    help="(--config skills) a skill folder holding SKILL.md, "
                         "copied into each trial's .claude/skills/ (repeatable)")
    ap.add_argument("--no-experts", action="store_true",
                    help="(model lane) remove get_expert_prompt from the model's "
                         "tools, for the A/B arms without the expert channel")
    ap.add_argument("--model", default=None,
                    help="model override (pilot/pin-resolution only; the "
                         "committed pin lives in config.json)")
    ap.add_argument("--spend-cap", type=float, default=None)
    ap.add_argument("--no-escalation", action="store_true",
                    help="suppress the FAIL→2-rerun escalation (shakeout sweeps)")
    ap.add_argument("--runs-dir", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--run-id", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--no-stage", action="store_true",
                    help="skip staging the human report to New KB build/Output")
    args = ap.parse_args()
    if args.min_compared is not None:
        if not args.compare:
            ap.error("--min-compared needs --compare")
        if args.min_compared < 1:
            ap.error("--min-compared must be at least 1: a compare that compared "
                     "nothing is never green")

    cfg = load_config()
    if args.bless:
        bless(args, cfg)
        return 0
    if not args.lane:
        ap.error("--lane model|replay is required (or --bless RUN_ID)")
    arm_error = arm_args_error(args)
    if arm_error:
        ap.error(arm_error)
    env_error = env_file_error(args.allow_env_file, baseline=args.capture_baseline)
    if env_error:
        raise SystemExit(env_error)

    args.k = args.k or cfg["gate_k"]
    args.n = args.n or cfg["baseline_n"]

    scenarios = select_scenarios(args)
    if args.lane == "model" and not (args.all or args.scenario
                                     or args.capture_baseline):
        # routine model sweeps default to the gate-eligible set (§5); the
        # weekly full sweep passes --all
        scenarios = [s for s in scenarios if s.get("gate")]

    model_id = None
    if args.lane == "model":
        model_id = args.model or cfg.get("model_id")
        if not model_id:
            raise SystemExit(
                "config.json model_id is unset (D-B pin). Resolve the exact "
                "dated snapshot at pilot time (--model sonnet for the "
                "resolution run, then commit the observed id to config.json).")

    # Read before the server starts in this process: it loads the file as well.
    env_file = env_file_identity()
    identity = build_identity(cfg, args.lane, model_id)
    identity.update(env_file)
    # A/B arm fields, additive: nothing is added for the guided and bare arms.
    identity.update(arm_from_args(args).identity())
    sweep = run_sweep(args, cfg, scenarios, args.lane, model_id, identity)
    rc = write_outputs(args, cfg, sweep, scenarios)

    if args.capture_baseline:
        capture_baseline(args, cfg, sweep, scenarios)
    if args.compare:
        rc = max(rc, compare_against(args, sweep))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
