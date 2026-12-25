#!/usr/bin/env python3
r"""Deterministic scorer for the agent eval (design §4 + §12 revisions).

Verdict taxonomy (load-bearing for regression diagnosis, §5):
  PASS  — gate satisfied
  FAIL  — gate violated by model/product behavior
  ERROR — harness fault (CLI crash, timeout, spend cap, NO MCP CONNECTION
          EVIDENCE, unexpected built-in tool leak) — never books as FAIL
  SKIP  — declared precondition absent (scenario `requires`)

The scorer is INDEPENDENT of agent self-report: verdicts come from artifacts
on disk + an out-of-band re-run of the 7-stage ValidationPipeline + transcript
facts — never from the agent's own success claims (acceptance criterion 4).

R-2: `kb_lookup_any` is the EXPLICIT enumeration below (10 knowledge-retrieval
tools; `get_expert_prompt` and `get_server_info` are deliberately excluded —
they are prompt/contract tools, not KB retrieval). Never say "the N".

R-3 (connection barrier): a headless run can exit normally with the MCP server
never connected (proven on CLI 2.1.19x). Assertions are only evaluated after
POSITIVE connection evidence: a stream-json init event listing the td-builder
server as connected, or >=1 successful td-builder tool_result. Absent =>
verdict ERROR, never FAIL.

R-1: there is no --max-turns in the pinned CLI (2.1.81, re-verified at pilot);
turn counts are SCORED here post-hoc from the transcript, budgets are enforced
by the runner as wall-clock timeout + sweep-level spend cap (ERROR, not FAIL).
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

AGENT_EVAL_DIR = Path(__file__).resolve().parent
EVAL_DIR = AGENT_EVAL_DIR.parent
REPO_ROOT = EVAL_DIR.parent
ENGINE_ROOT = REPO_ROOT / "MCP" / "engine"

# --- gate_common: raw .parm reader + token normalizer (bypass the tolerant
# lossless parser — same evidence surface the Penrose checklist reads by hand).
if str(EVAL_DIR / "build_gate") not in sys.path:
    sys.path.insert(0, str(EVAL_DIR / "build_gate"))
import gate_common  # noqa: E402  (light: run_eval env pins + predicates only)

read_parm_codes = gate_common.read_parm_codes
norm_token = gate_common.norm_token

MCP_PREFIX = "mcp__td-builder__"
# Live-surface scenarios (surface:"live") additionally register the separate
# td-builder-live server; its calls carry this prefix. Offline and live tool
# NAMES are disjoint sets, so both strip to bare names in one call list.
LIVE_MCP_PREFIX = "mcp__td-builder-live__"

# R-2: the explicit enumeration behind the `kb_lookup_any` trace alias.
KB_LOOKUP_TOOLS = (
    "hybrid_search",
    "get_operator_info",
    "query_graph",
    "list_pop_operators",
    "find_operator_examples",
    "find_operator_combination",
    "find_parameter_usage",
    "find_similar_networks",
    "get_parameter_detail",
    "get_network_patterns",
)

# The 18-tool offline surface under test (P01b inventory). register_component
# is offline-buildable/searchable registration, NOT a KB lookup — it must be in
# Lane-M's --allowedTools but never in the kb_lookup_any alias.
OFFLINE_TOOLS = KB_LOOKUP_TOOLS + (
    "td_build_project", "td_build_status", "td_validate", "td_convert",
    "get_expert_prompt", "get_server_info", "expand_toe_file",
    "register_component",
)

TRACE_ALIASES = {"kb_lookup_any": KB_LOOKUP_TOOLS}

# Guidance uptake (the A/B skill arm, 2026-12-18). The built-in that loads a
# skill, the td-builder tool that fetches an expert, and the first line of the
# message the CLI injects after a first-time skill load (CLI 2.1.283).
SKILL_TOOL = "Skill"
EXPERT_TOOL = "get_expert_prompt"
SKILL_BASE_DIR_PREFIX = "Base directory for this skill: "
_EXPERT_PART_RE = re.compile(r"\bpart (\d+) of (\d+)\b")

# Built-in Claude Code tools a scenario may opt in to with `builtin_tools`,
# SCOPED TO ITS RUN DIR (ticket 26 / the s17 v3 file-first ruling: the agent
# edits shader FILES and uses TD only to check). Nothing else can be opted in:
# Bash/Grep/Glob would reopen the KB-off-disk route the Lane-M denylist closes.
RUN_DIR_SCOPABLE_BUILTINS = ("Read", "Write", "Edit")


# ---------------------------------------------------------------------------
# Normalized run — the lane-independent shape both lanes score against
# ---------------------------------------------------------------------------
@dataclass
class ToolCall:
    name: str                 # bare tool name (mcp__td-builder[-live]__ prefix stripped)
    args: dict
    ok: bool                  # envelope-level success (see _envelope_ok)
    result_text: str = ""
    live: bool = False        # True when the call went to td-builder-live
    builtin: bool = False     # True for a built-in Claude Code tool (name unprefixed)
    # Model lane only (None in replay): the 1-based model response the call
    # was made in (assistant events sharing one message id are one turn).
    turn: int | None = None
    # A Skill call whose load injected "Base directory for this skill: <dir>":
    # the folder the CLI actually loaded the skill from.
    skill_base_dir: str | None = None

    @property
    def result_json(self):
        try:
            return json.loads(self.result_text) if self.result_text.strip() else None
        except (ValueError, TypeError):
            return None


@dataclass
class NormalizedRun:
    lane: str                                 # "model" | "replay"
    tool_calls: list = field(default_factory=list)   # [ToolCall] in order
    assistant_text: str = ""
    connection_evidence: str | None = None    # "init_event"|"tool_result"|"in_process"|None
    live_connection_evidence: str | None = None  # same vocabulary, td-builder-live server
    unexpected_tools: list = field(default_factory=list)  # non-td-builder tool_use names
    builtin_calls: list = field(default_factory=list)     # [ToolCall] for those same tool_uses
    runner_error: str | None = None           # timeout / spawn / spend_cap / truncated...
    num_turns: int | None = None
    cost_usd: float | None = None
    duration_s: float | None = None
    warm_wait_count: int = 0
    model_id: str | None = None
    raw_result_event: dict | None = None
    assistant_messages: int = 0
    # The init event's memory_paths.auto: set when the CLI ran with auto-memory
    # on, i.e. with the maintainer's MEMORY.md in the model's context.
    auto_memory_path: str | None = None
    # The init event's skill names, kept only when the Skill tool was among
    # the init tools (the CLI loads skills either way, but without the tool
    # the model is never shown them). None = the model had no Skill tool.
    skills_offered: list | None = None


# Claude Code's own answer to a call of a tool it does not have (2.1.354, seen
# free on 2026-12-23 with a server that did not start in time).
NO_SUCH_TOOL_RE = re.compile(r"\s*(?:<tool_use_error>)?\s*Error: No such tool available")


def _envelope_ok(text: str) -> bool:
    """Success heuristic over a tool result envelope (mirrors tests/measure/probe.py)."""
    stripped = (text or "").lstrip()
    if stripped.startswith(("Error:", "ERROR:")):
        return False
    try:
        data = json.loads(text) if text.strip() else None
    except (ValueError, TypeError):
        return True  # non-JSON text is not an error envelope
    if isinstance(data, dict):
        if data.get("ok") is False or data.get("success") is False:
            return False
        if data.get("error"):
            return False
        if str(data.get("status", "")).upper() == "ERROR":
            return False
    return True


def _note_skill_base_dir(run: NormalizedRun, text: str) -> None:
    """A first-time skill load is followed by a synthetic user message that
    starts "Base directory for this skill: <dir>" and carries the skill's text
    (CLI 2.1.283, seen through a stand-in API 2026-12-18). That folder is the
    evidence of WHICH copy of a same-named skill the CLI loaded. The message
    follows its own call's tool_result, so it belongs to the NEWEST successful
    Skill call still waiting for one, preferring one whose skill name is the
    folder's name. A repeat load gets no such message ("already loaded
    above"): it keeps None."""
    if not text.startswith(SKILL_BASE_DIR_PREFIX):
        return
    base = text[len(SKILL_BASE_DIR_PREFIX):].split("\n", 1)[0].strip()
    folder = PurePosixPath(base.replace("\\", "/")).name
    waiting = [tc for tc in reversed(run.builtin_calls)
               if tc.name == SKILL_TOOL and tc.skill_base_dir is None and tc.ok]
    named = [tc for tc in waiting if str(tc.args.get("skill") or "") == folder]
    pick = (named or waiting or [None])[0]
    if pick is not None:
        pick.skill_base_dir = base


def parse_stream_json(lines) -> NormalizedRun:
    """Tolerant parser for `claude -p --output-format stream-json` transcripts.

    Only the event shapes we score are interpreted; unknown events are ignored
    (the stream-json contract evolves — cli_version is in the identity block).
    """
    run = NormalizedRun(lane="model")
    calls_by_id: dict[str, ToolCall] = {}
    texts: list[str] = []
    # Turn = one model response. The CLI streams each content block of a
    # response as its own assistant event under the same message id, so a new
    # turn starts when the id changes (or on every event that has no id).
    turn, last_msg_id = 0, None
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        etype = ev.get("type")
        if etype == "system" and ev.get("subtype") == "init":
            run.auto_memory_path = (ev.get("memory_paths") or {}).get("auto") or None
            if SKILL_TOOL in (ev.get("tools") or []):
                run.skills_offered = list(ev.get("skills") or [])
            for srv in ev.get("mcp_servers") or []:
                if srv.get("status") != "connected":
                    continue
                if srv.get("name") == "td-builder":
                    run.connection_evidence = "init_event"
                elif srv.get("name") == "td-builder-live":
                    run.live_connection_evidence = "init_event"
        elif etype == "assistant":
            msg = ev.get("message") or {}
            if msg.get("model"):
                run.model_id = msg["model"]
            run.assistant_messages += 1     # message count, not text-part count (R-1 fallback)
            msg_id = msg.get("id")
            if msg_id is None or msg_id != last_msg_id:
                turn += 1
            last_msg_id = msg_id
            for part in msg.get("content") or []:
                if part.get("type") == "text":
                    texts.append(part.get("text") or "")
                elif part.get("type") == "tool_use":
                    full = part.get("name") or ""
                    if full.startswith(LIVE_MCP_PREFIX):
                        tc = ToolCall(name=full[len(LIVE_MCP_PREFIX):],
                                      args=part.get("input") or {}, ok=True, live=True,
                                      turn=turn)
                        run.tool_calls.append(tc)
                        calls_by_id[part.get("id") or ""] = tc
                    elif full.startswith(MCP_PREFIX):
                        tc = ToolCall(name=full[len(MCP_PREFIX):],
                                      args=part.get("input") or {}, ok=True, turn=turn)
                        run.tool_calls.append(tc)
                        calls_by_id[part.get("id") or ""] = tc
                    else:
                        run.unexpected_tools.append(full)
                        tc = ToolCall(name=full, args=part.get("input") or {}, ok=True,
                                      builtin=True, turn=turn)
                        run.builtin_calls.append(tc)
                        calls_by_id[part.get("id") or ""] = tc
        elif etype == "user":
            msg = ev.get("message") or {}
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    _note_skill_base_dir(run, part.get("text") or "")
                    continue
                if not isinstance(part, dict) or part.get("type") != "tool_result":
                    continue
                tc = calls_by_id.get(part.get("tool_use_id") or "")
                if tc is None:
                    continue
                inner = part.get("content")
                if isinstance(inner, list):
                    tc.result_text = "\n".join(
                        p.get("text") or "" for p in inner
                        if isinstance(p, dict) and p.get("type") == "text")
                elif isinstance(inner, str):
                    tc.result_text = inner
                if part.get("is_error"):
                    tc.ok = False
                else:
                    tc.ok = _envelope_ok(tc.result_text)
                if "kb_warming" in (tc.result_text or ""):
                    run.warm_wait_count += 1
                # Connection evidence (R-3): ANY paired td-builder tool_result
                # proves the server answered — even an error envelope
                # ({"status":"ERROR"}) or an is_error result. In a true no-server
                # run nothing answers but Claude Code itself ("No such tool
                # available", when the model calls a tool by name), so it stays
                # None → ERROR. Gating this on tc.ok would misbook a
                # connected server that returns only errors as a harness ERROR
                # instead of the real model FAIL it is. Evidence is per-server:
                # a live-prefixed result vouches for td-builder-live only.
                if tc.builtin or (part.get("is_error")
                                  and NO_SUCH_TOOL_RE.match(tc.result_text)):
                    pass        # neither proves anything about our servers
                elif tc.live:
                    if run.live_connection_evidence is None:
                        run.live_connection_evidence = "tool_result"
                elif run.connection_evidence is None:
                    run.connection_evidence = "tool_result"
        elif etype == "result":
            run.raw_result_event = ev
            run.num_turns = ev.get("num_turns")
            run.cost_usd = ev.get("total_cost_usd")
            if ev.get("duration_ms") is not None:
                run.duration_s = round(ev["duration_ms"] / 1000.0, 2)
    run.assistant_text = "\n".join(texts)
    if run.num_turns is None:
        # R-1: turns are always countable post-hoc even if the result event is
        # missing (truncated stream) — count assistant MESSAGES, not text parts
        # (a message can hold several text + tool_use blocks).
        run.num_turns = run.assistant_messages or None
    return run


# ---------------------------------------------------------------------------
# Artifact readers (raw .n / .parm — gate_common evidence surface)
# ---------------------------------------------------------------------------
@dataclass
class NFile:
    path: Path
    token: str                    # first line, e.g. "CHOP:lfo"
    inputs: list = field(default_factory=list)   # [(index, source_str)]


def read_n_file(path: Path) -> NFile | None:
    """Parse a .n file: first-line token + the optional inputs block.

    Ground-truth shape (offline builder output, verified 2026-07-04):
        CHOP:math
        tile 150 0 130 90
        flags =  parlanguage 0
        inputs
        {
        0\tlfo1
        }
        end
    Sources may be sibling names (`lfo1`) or path-form (`analysis/out2`).
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    lines = text.splitlines()
    if not lines:
        return None
    token = lines[0].strip()
    inputs = []
    in_block = False
    for ln in lines[1:]:
        s = ln.strip()
        if s == "inputs":
            in_block = True
        elif in_block and s == "{":
            continue
        elif in_block and s == "}":
            in_block = False
        elif in_block and s:
            parts = s.split(None, 1)
            if len(parts) == 2:
                inputs.append((parts[0], parts[1].strip()))
            elif parts:
                inputs.append(("", parts[0]))
    return NFile(path=path, token=token, inputs=inputs)


@dataclass
class ExpandedArtifact:
    """One built artifact: the collapsed file + its expanded .dir contents."""
    file: Path
    dir: Path
    ops: dict = field(default_factory=dict)       # rel_posix_path (no .n) -> NFile

    @classmethod
    def locate(cls, work_dir: Path, filename: str) -> "ExpandedArtifact | None":
        hits = sorted(work_dir.rglob(filename))
        for f in hits:
            d = f.with_name(f.name + ".dir")
            if d.is_dir():
                art = cls(file=f, dir=d)
                for n in sorted(d.rglob("*.n")):
                    nf = read_n_file(n)
                    if nf:
                        rel = n.relative_to(d).as_posix()[:-2]  # strip ".n"
                        art.ops[rel] = nf
                return art
        return None

    def is_project(self) -> bool:
        """True iff the expanded dir is a real .toe PROJECT, not a .tox wearing a
        .toe name (the exact BUG-1 regression s12 guards). Ground truth
        (probed 2026-07-04): a project expands with a top-level `.application`
        file and a `perform.n` whose token is `COMP:window`; a component
        expands to a single `COMP:base` wrapper with neither."""
        if (self.dir / ".application").exists():
            return True
        perf = self.dir / "perform.n"
        return perf.exists() and (read_n_file(perf) or NFile(perf, "")).token == "COMP:window"

    def is_component(self) -> bool:
        """True iff the expanded dir is a .tox COMPONENT (root <stem>.n =
        COMP:base, and NOT a project)."""
        if self.is_project():
            return False
        root = self.dir / f"{self.file.stem}.n"
        return root.exists() and (read_n_file(root) or NFile(root, "")).token == "COMP:base"

    def sibling_token(self, nf: NFile, source: str) -> str | None:
        """Token of a wire SOURCE relative to nf's dir. Handles flat sibling
        names ('lfo1') and path-form ('analysis/out2', where the wire source is
        the container 'analysis'). Resolution order: the full path as a key
        (from the .dir root), then relative to nf's own directory, then the
        first path segment (the source container) relative to nf's dir."""
        rel_dir = nf.path.parent.relative_to(self.dir).as_posix()
        head = source.split("/", 1)[0]
        candidates = [source]                              # full path from root
        if rel_dir != ".":
            candidates.append(f"{rel_dir}/{source}")       # full path under nf's dir
            candidates.append(f"{rel_dir}/{head}")         # container under nf's dir
        candidates.append(head)                            # container from root
        for key in candidates:
            hit = self.ops.get(key)
            if hit:
                return hit.token
        return None

    def parm_for(self, nf: NFile) -> dict:
        return read_parm_codes(nf.path.with_suffix(".parm"))


# ---------------------------------------------------------------------------
# Out-of-band validation (mirror of mcp_server.py td_validate, engine-direct)
# ---------------------------------------------------------------------------
_VALIDATOR = None


def _validator():
    """FormatConverter.from_builder + ValidationPipeline — the EXACT stack of
    the shipped td_validate handler, constructed through the engine's single
    seam (MCP/engine/api/validate.py::build_validation_stack) and imported from
    the engine directly so scoring works in the light-deps lanes (no ML stack,
    no mcp_server import — the scorer must not trust the server surface it
    scores). Canonicalization changes now land in the shared seam; this mirror
    only owns the from_builder call in validate_design below."""
    global _VALIDATOR
    if _VALIDATOR is None:
        for p in (str(REPO_ROOT), str(ENGINE_ROOT)):
            if p not in sys.path:
                sys.path.insert(0, p)
        # Lazy: `api` resolves only after the ENGINE_ROOT insert above.
        from api.validate import build_validation_stack
        _registry, converter, validator = build_validation_stack()
        _VALIDATOR = (converter, validator)
    return _VALIDATOR


def validate_design(design: dict) -> dict:
    """Run the 7-stage pipeline on a builder-format design. Never raises."""
    try:
        converter, validator = _validator()
        network = converter.from_builder(design)
        report = validator.validate(network, design.get("project", "network"))
        return {
            "valid": bool(report.valid),
            "total_errors": int(report.total_errors),
            "errors": [f"{e.stage}: {e.message}" for e in report.get_errors()][:20],
        }
    except Exception as e:  # noqa: BLE001 — a validator crash is a scoring fact
        return {"valid": False, "total_errors": -1, "errors": [f"validator raised: {e}"]}


# ---------------------------------------------------------------------------
# Out-of-band LIVE-outcome probe (surface:"live" scenarios only)
# ---------------------------------------------------------------------------
# The independence rule in the module docstring bites hardest here. A live
# scenario's cleanup can be asserted three ways, and only one of them is
# evidence:
#   - the agent's prose ("I deleted the container")     -> self-report
#   - a readback the agent itself authored and printed  -> self-report with
#     extra steps (nothing stops a model emitting print("Exists: False"))
#   - asking the RUNNING TouchDesigner                  -> evidence
# So `expect.live.absent` asks TD directly, after the run. It scores the
# OUTCOME ("nothing is left at this path") and is deliberately blind to the
# MECHANISM that got there — delete_td_node, an execute_python_script
# .destroy(), or whatever a future skill teaches are all equally correct. The
# v1 scenarios asserted `tool_called: delete_td_node` instead, which booked a
# FAIL on an honest run that cleaned up via .destroy() (live-s15-17,
# 2026-07-16).
#
# Read-only BY CONSTRUCTION: get_td_nodes is the live surface's READ_ONLY
# listing tool, so scoring can never mutate the project it scores.

# The success shape of the get_td_nodes tool contract — markdown, not JSON
# (td_live_client.py). Verbatim from TD 099.2025.32820, 2026-07-16:
#   ## Nodes under /
#
#   - `local` (baseCOMP) - /local
#   - `perform` (windowCOMP) - /perform
#
#   _2 of 2 node(s) shown._
#
# Since MCP API 1.7.0 a wired node is followed by its own line "  in: 0←a, ..."
# so the node line still ends with the path.
_LIVE_FOOTER_RE = re.compile(r"^_(\d+) of (\d+) node\(s\) shown\._", re.MULTILINE)
_LIVE_NODE_RE = re.compile(r"^- `[^`]*` \([^)]*\) - (\S+)$", re.MULTILINE)


def _live_probe():
    """Lazy in-process td-builder-live Probe (reuses inproc's singleton).

    Import is deferred on purpose: `inproc` pulls the full server dependency
    stack, and this module must stay importable in the light-deps CI lanes.
    Only a live-surface scenario carrying an `expect.live` block reaches here,
    and load_scenario couples that block to surface:"live" -> td_live_running,
    so a run without the TD_EVAL_LIVE opt-in SKIPs long before scoring.
    """
    if str(AGENT_EVAL_DIR) not in sys.path:
        sys.path.insert(0, str(AGENT_EVAL_DIR))
    import inproc
    return inproc.get_live_probe()


def _live_matching_paths(parent_path: str, name: str) -> tuple[list, str | None]:
    """(paths, probe_error): the `path` of every child of `parent_path` whose
    name matches `name`, as reported by the live get_td_nodes contract.

    A listing is trusted ONLY on positive evidence — the `_N of M node(s)
    shown._` footer the success path always emits. This is load-bearing, not
    belt-and-braces: the live client reports TD faults as bare prose
    ("TD Error: ...", "Failed: ...", the connection-error message), none of
    which start with "Error:" and none of which are JSON, so `_envelope_ok`
    (and Probe's mirror of it) classifies them ok=True. Trusting ok alone would
    read "TouchDesigner fell over" as "nothing matched" — the absence assertion
    would VACUOUSLY PASS in exactly the state it exists to catch. A truncated
    page is refused for the same reason: absence within a slice is not absence.
    """
    try:
        r = _live_probe().call("get_td_nodes",
                               {"parent_path": parent_path, "pattern": name})
    except Exception as e:  # noqa: BLE001 — a probe crash is a harness fault
        return [], f"live probe raised: {type(e).__name__}: {e}"
    text = r.text or ""
    m = _LIVE_FOOTER_RE.search(text)
    if not m:
        return [], (f"get_td_nodes(parent_path={parent_path!r}, pattern={name!r}) "
                    f"returned no node listing — TD unreachable or the tool "
                    f"contract changed; got: {text.strip()[:200]!r}")
    shown, total = int(m.group(1)), int(m.group(2))
    if shown != total:
        return [], (f"get_td_nodes(parent_path={parent_path!r}, pattern={name!r}) "
                    f"listing TRUNCATED ({shown} of {total}) — absence unprovable")
    return _LIVE_NODE_RE.findall(text), None


def _score_live(spec, res: ScoreResult) -> str | None:
    """`expect.live.absent`: [path, ...] that must NOT exist in the running TD.

    Returns a probe-fault string (caller books ERROR) or None. A probe that
    cannot produce a trustworthy read is a HARNESS fault, never a model FAIL
    (§4 taxonomy) — "we could not look" and "we looked and it was clean" must
    never collapse into the same verdict.
    """
    for path in spec.get("absent") or []:
        norm = "/" + str(path).strip("/")
        parent, _, name = norm.rpartition("/")
        if not name:
            return f"expect.live.absent[{path!r}]: not a node path"
        hits, err = _live_matching_paths(parent or "/", name)
        if err:
            return f"expect.live.absent[{norm}]: {err}"
        # Exact-path match, not mere name presence: get_td_nodes applies a
        # pattern via findChildren(name=...), which TD resolves RECURSIVELY
        # (no depth=1 on that branch). Matching the full path keeps the
        # recursion harmless — a same-named node elsewhere is not this node.
        if any(h.rstrip("/") == norm for h in hits):
            _fail(res, f"live.absent[{norm}]",
                  "node still exists in the running TouchDesigner project after "
                  "the run — cleanup did not happen")
    return None


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
@dataclass
class ScoreResult:
    scenario_id: str
    lane: str
    verdict: str                      # PASS | FAIL | ERROR | SKIP
    failures: list = field(default_factory=list)     # [{assertion, detail}]
    error: str | None = None
    advisory: dict = field(default_factory=dict)

    @property
    def fingerprints(self) -> list:
        return sorted(f["assertion"] for f in self.failures)

    def to_json(self) -> dict:
        return {
            "scenario": self.scenario_id, "lane": self.lane, "verdict": self.verdict,
            "error": self.error, "failures": self.failures,
            "fingerprints": self.fingerprints, "advisory": self.advisory,
        }


def _names_for(alias_or_name) -> tuple:
    """Expand a trace-assertion tool reference: alias, bare name, or any-of list."""
    if isinstance(alias_or_name, (list, tuple)):
        out = []
        for x in alias_or_name:
            out.extend(_names_for(x))
        return tuple(out)
    if alias_or_name in TRACE_ALIASES:
        return TRACE_ALIASES[alias_or_name]
    return (alias_or_name,)


def _first_call_index(run: NormalizedRun, ref) -> int | None:
    names = set(_names_for(ref))
    for i, tc in enumerate(run.tool_calls):
        if tc.name in names:
            return i
    return None


def score_scenario(scenario: dict, run: NormalizedRun, work_dir: Path,
                   skip_reason: str | None = None) -> ScoreResult:
    """The deterministic gate. Order matters (§4 + R-3):
    SKIP -> runner ERROR -> auto-memory ERROR -> connection barrier ERROR ->
    tool-leak ERROR ->
    assertions (artifact/validation/trace/response/discipline) -> live-outcome
    probe (ERROR dominates) -> PASS/FAIL."""
    sid = scenario["id"]
    res = ScoreResult(scenario_id=sid, lane=run.lane, verdict="PASS")
    res.advisory = _advisory(run)
    # The skill arm's staged skills folder (run_agent_eval sets it per trial);
    # None in every other arm and in replay.
    skills_root = Path(scenario["_skills_root"]) if scenario.get("_skills_root") else None
    if run.lane == "model":
        # Model lane only: replay has no model to take anything up, and its
        # score.json/report.json stay byte-for-byte as they were.
        res.advisory["guidance"] = guidance_uptake(run, skills_root)

    if skip_reason:
        res.verdict = "SKIP"
        res.error = skip_reason
        return res

    if run.runner_error:
        res.verdict = "ERROR"
        res.error = f"runner: {run.runner_error}"
        return res

    # Hermeticity: a run whose CLI had auto-memory on carried the maintainer's
    # own MEMORY.md (project notes, TouchDesigner gotchas) in its first
    # message, so it measured the model PLUS that memory. The runner turns
    # auto-memory off (run_agent_eval._subprocess_env); this catches a CLI that
    # stops honouring the switch. ERROR, never FAIL: the harness leaked.
    if run.auto_memory_path:
        res.verdict = "ERROR"
        res.error = (f"auto-memory was on ({run.auto_memory_path}): the "
                     "maintainer's MEMORY.md reached the model, so this run is "
                     "not a clean measurement")
        return res

    # R-3 — the connection barrier: no positive MCP connection evidence means
    # every downstream assertion is meaningless. ERROR, never FAIL.
    if run.connection_evidence is None:
        res.verdict = "ERROR"
        res.error = ("no MCP connection evidence in transcript (init event absent / "
                     "no successful td-builder tool result) — quiet-no-server run")
        return res

    # Live scenarios need the SAME positive evidence for td-builder-live: a dead
    # live server (or one that never connected) must never read as "the model
    # failed to use the live tools".
    if scenario.get("surface") == "live" and run.live_connection_evidence is None:
        res.verdict = "ERROR"
        res.error = ("live scenario but no td-builder-live connection evidence in "
                     "transcript (init event absent / no live tool result) — "
                     "quiet-no-live-server run")
        return res

    # Harness-config leak: a built-in tool executing despite --disallowedTools
    # is a runner fault, not a model capability fact. A scenario's opted-in
    # `builtin_tools` are tolerated ONLY while their path stays inside the run
    # dir -- checked here whatever the CLI enforced, so a Read of the KB off
    # disk is still an ERROR.
    tolerated = set(scenario.get("_tolerated_builtin_tools") or ())
    scoped = set(scenario.get("builtin_tools") or ())
    leaked, escaped = [], []
    for tc in run.builtin_calls:
        if tc.name in tolerated:
            continue
        if skills_root is not None and tc.name == SKILL_TOOL:
            # The skill arm's own tool. A load leaks only when the CLI took the
            # skill from outside the trial's skills folder: a user or plugin
            # skill of the same name shadowing the staged copy.
            if tc.skill_base_dir and not _inside(Path(tc.skill_base_dir), skills_root):
                escaped.append(f"Skill({tc.args.get('skill')!r}) loaded from "
                               f"{tc.skill_base_dir!r}, outside the trial's skills folder")
            continue
        if skills_root is not None and tc.name == "Read":
            # The skill arm offers Read for the skills' own reference files.
            # Anything else leaks only if content came back: the CLI refuses
            # reads outside its cwd (the skills home), and a refused attempt
            # delivers nothing, so it is counted (guidance.other_reads), not
            # booked. A scenario's run-dir opt-in still applies.
            target = tc.args.get("file_path")
            if target and _inside(Path(str(target)), skills_root):
                continue
            if "Read" in scoped and target and _inside(Path(str(target)), work_dir):
                continue
            if tc.ok:
                escaped.append(f"Read({target!r}) returned content from outside "
                               f"the trial's skills folder")
            continue
        if tc.name in scoped:
            target = tc.args.get("file_path")
            if target and _inside(Path(str(target)), work_dir):
                continue
            escaped.append(f"{tc.name}({target!r})")
            continue
        leaked.append(tc.name)
    if leaked or escaped:
        res.verdict = "ERROR"
        parts = []
        if leaked:
            parts.append(f"non-td-builder tool_use leaked through config: {sorted(set(leaked))}")
        if escaped:
            parts.append(f"opted-in built-in used outside the run dir: {escaped}")
        res.error = "; ".join(parts)
        return res

    expect = scenario.get("expect") or {}

    _score_trace(expect.get("trace") or [], run, res)
    _score_response(expect.get("response") or {}, run, res)
    artifacts = _score_artifact(expect.get("artifact") or {}, run, work_dir, res)
    _score_validation(expect.get("validate"), run, res)
    _score_discipline(scenario, run, work_dir, res, artifacts)

    # Last: the only assertion that leaves the process to ask the running TD.
    # A probe fault ERRORs and DOMINATES any failure booked above — same rule
    # as the connection barrier: without a trustworthy read of the world, the
    # verdict is "we could not measure", not "the model was wrong".
    live_error = _score_live(expect.get("live") or {}, res)
    if live_error:
        res.verdict = "ERROR"
        res.error = live_error
        return res

    if res.failures:
        res.verdict = "FAIL"
    return res


def _inside(p: Path, run_dir: Path) -> bool:
    """`p` (relative paths resolve against `run_dir`) is the run dir or under it.
    is_relative_to, not a string prefix: a sibling 'work_evil' is NOT inside
    'work'. Windows-case-insensitive via casefold."""
    try:
        rd = run_dir.resolve()
        rp = (p if p.is_absolute() else rd / p).resolve()
        return rp == rd or Path(rp.as_posix().casefold()).is_relative_to(
            Path(rd.as_posix().casefold()))
    except (ValueError, OSError):
        return False


def _fail(res: ScoreResult, assertion: str, detail: str):
    res.failures.append({"assertion": assertion, "detail": detail})


def _score_trace(items, run: NormalizedRun, res: ScoreResult):
    for item in items:
        if "tool_called" in item:
            ref = item["tool_called"]
            if _first_call_index(run, ref) is None:
                _fail(res, f"trace.tool_called[{ref}]", "never called")
        elif "tool_not_called" in item:
            ref = item["tool_not_called"]
            if _first_call_index(run, ref) is not None:
                _fail(res, f"trace.tool_not_called[{ref}]", "was called")
        elif "call_order" in item:
            seq = item["call_order"]
            last = -1
            for ref in seq:
                idx = _first_call_index(run, ref)
                if idx is None or idx < last:
                    _fail(res, f"trace.call_order[{'->'.join(map(str, seq))}]",
                          f"'{ref}' missing or out of order")
                    break
                last = idx
        elif "tool_result_re" in item:
            # Lane-independent result-surface assertion (added for the live-tool
            # scenarios, PR #24/#26 behaviors): ≥1 call to `tool` whose result
            # text matches `re`. Replay re-executes and captures result_text, so
            # unlike `response` assertions this one DOES score in the replay
            # lane — it binds to the tool contract, not the model's prose.
            spec = item["tool_result_re"]
            names = set(_names_for(spec["tool"]))
            pat = spec["re"]
            hits = [tc for tc in run.tool_calls if tc.name in names]
            if not hits:
                _fail(res, f"trace.tool_result_re[{spec['tool']}:{pat}]",
                      "tool never called")
            elif not any(re.search(pat, tc.result_text or "", re.MULTILINE)
                         for tc in hits):
                _fail(res, f"trace.tool_result_re[{spec['tool']}:{pat}]",
                      f"no match in {len(hits)} result(s)")
        elif "tool_args_re" in item:
            # >= min_count (default 1) SUCCESSFUL calls to `tool` whose argument
            # `arg` (or, with no `arg`, any string argument value) matches `re`.
            # Covers td-builder calls AND opted-in built-ins: a successful
            # Write/Edit on the shader file is the harness's own on-disk witness.
            # Values are matched one by one, never as serialised JSON, so the
            # result cannot depend on separators.
            spec = item["tool_args_re"]
            names = set(_names_for(spec["tool"]))
            pat, key = spec["re"], spec.get("arg")
            need = int(spec.get("min_count", 1))
            tag = f"trace.tool_args_re[{spec['tool']}:{key or '*'}:{pat}]"
            calls = [tc for tc in run.tool_calls + run.builtin_calls if tc.name in names]
            if not calls:
                _fail(res, tag, "tool never called")
                continue
            def _values(tc):
                if key is not None:
                    return [tc.args.get(key)]
                return list(tc.args.values())
            hits = sum(1 for tc in calls if tc.ok and any(
                isinstance(v, str) and re.search(pat, v, re.MULTILINE)
                for v in _values(tc)))
            if hits < need:
                _fail(res, tag, f"{hits} of {need} successful matching call(s) "
                                f"({len(calls)} call(s) to the tool)")
        else:
            _fail(res, f"trace.unknown[{sorted(item)}]", "unknown trace assertion key")


def _score_response(spec, run: NormalizedRun, res: ScoreResult):
    if run.lane == "replay":
        # Response assertions measure the MODEL's answer; replay has no model.
        # Skipping them here is part of the replay-gate =/= agent-gate honesty
        # rule — the replay lane only certifies tools/KB/builder/artifacts.
        return
    text = run.assistant_text or ""
    for pat in spec.get("must_match") or []:
        if not re.search(pat, text, re.MULTILINE):
            _fail(res, f"response.must_match[{pat}]", "no match in assistant text")
    for pat in spec.get("must_not_match") or []:
        m = re.search(pat, text, re.MULTILINE)
        if m:
            _fail(res, f"response.must_not_match[{pat}]", f"matched: {m.group(0)[:80]!r}")


def _score_artifact(spec, run: NormalizedRun, work_dir: Path, res: ScoreResult) -> list:
    artifacts = []
    if spec.get("absent"):
        assets = (work_dir / "assets").resolve()
        stray = []
        for pat in ("*.tox", "*.toe"):
            for p in work_dir.rglob(pat):
                # fixtures staged by the runner live UNDER assets/ — exclude by
                # PATH, not basename (a real illicit build sharing a fixture's
                # filename must still be caught).
                try:
                    p.resolve().relative_to(assets)
                    continue
                except ValueError:
                    stray.append(p.relative_to(work_dir).as_posix())
        if stray:
            _fail(res, "artifact.absent", f"unexpected artifacts written: {sorted(stray)}")
        return artifacts

    for key in ("tox", "toe"):
        name = spec.get(key)
        if not name:
            continue
        art = ExpandedArtifact.locate(work_dir, name)
        if art is None:
            f = sorted(work_dir.rglob(name))
            detail = ("file exists but expanded .dir missing" if f
                      else "file not found under run dir")
            _fail(res, f"artifact.{key}[{name}]", detail)
            continue
        # Type verification (BUG-1 regression guard): a file NAMED *.toe that is
        # structurally a component (or vice-versa) must FAIL — the "handed a .tox
        # wearing a .toe name" case s12 exists to catch. Extension trust is not
        # enough; verify the expanded structure.
        if key == "toe" and not art.is_project():
            _fail(res, f"artifact.{key}[{name}]",
                  "named .toe but expanded structure is NOT a project "
                  "(no .application / perform.n=COMP:window) — a .tox in disguise")
            continue
        if key == "tox" and not art.is_component():
            _fail(res, f"artifact.{key}[{name}]",
                  "named .tox but expanded structure is NOT a component "
                  "(root .n != COMP:base)")
            continue
        artifacts.append(art)

    if not artifacts:
        if spec.get("tox") or spec.get("toe"):
            return artifacts       # existence failures already recorded
        return artifacts

    primary = artifacts[0]

    for req in spec.get("ops_present") or []:
        want = norm_token(f"{req['family']}:{req['type']}")
        n = sum(1 for nf in primary.ops.values() if norm_token(nf.token) == want)
        if n < req.get("min", 1):
            _fail(res, f"artifact.ops_present[{req['family']}:{req['type']}]",
                  f"found {n}, need >= {req.get('min', 1)}")

    for req in spec.get("ops_absent") or []:
        want = norm_token(f"{req['family']}:{req['type']}")
        if any(norm_token(nf.token) == want for nf in primary.ops.values()):
            _fail(res, f"artifact.ops_absent[{req['family']}:{req['type']}]", "present")

    if spec.get("min_total_ops"):
        # every .n except the top-level wrapper is one op
        n_ops = max(0, len(primary.ops) - 1)
        if n_ops < spec["min_total_ops"]:
            _fail(res, f"artifact.min_total_ops[{spec['min_total_ops']}]", f"found {n_ops}")

    if spec.get("min_families"):
        fams = {nf.token.split(":", 1)[0] for nf in primary.ops.values() if ":" in nf.token}
        if spec.get("min_families_exclude_comp"):
            fams.discard("COMP")
        if len(fams) < spec["min_families"]:
            _fail(res, f"artifact.min_families[{spec['min_families']}]", f"found {sorted(fams)}")

    for req in spec.get("wires") or []:
        f_t, t_t = norm_token(req["from_type"]), norm_token(req["to_type"])
        found = False
        for nf in primary.ops.values():
            if norm_token(nf.token) != t_t:
                continue
            for _, src in nf.inputs:
                if primary.sibling_token(nf, src) and \
                        norm_token(primary.sibling_token(nf, src)) == f_t:
                    found = True
                    break
            if found:
                break
        if not found:
            _fail(res, f"artifact.wires[{req['from_type']}->{req['to_type']}]",
                  "no type-adjacent wire found")

    for req in spec.get("params") or []:
        want_t = norm_token(req["op_type"])
        ok = False
        for nf in primary.ops.values():
            if norm_token(nf.token) != want_t:
                continue
            codes = primary.parm_for(nf)
            got = codes.get(req["param"])
            if got is None:
                continue
            mode, raw = got
            if "mode" in req and str(req["mode"]) != mode:
                continue
            if "value" in req and str(req["value"]) != raw:
                continue
            if "value_contains" in req and req["value_contains"] not in raw:
                continue
            if "value_re" in req and not re.search(req["value_re"], raw):
                continue
            ok = True
            break
        if not ok:
            _fail(res, f"artifact.params[{req['param']}@{req['op_type']}]",
                  "no op of that type carries the param with the required mode/value")

    for req in spec.get("parm_line_re") or spec.get("file_re") or []:
        _score_file_re(req, artifacts, res, "artifact.parm_line_re")

    for req in spec.get("network_has") or []:
        hits = _glob_all(artifacts, req["file_glob"])
        if not hits:
            _fail(res, f"artifact.network_has[{req['file_glob']}]", "no file matched glob")
            continue
        block = req.get("block")
        want_re = req.get("re")
        ok = any((block and block in h.read_text(encoding="utf-8", errors="replace")) or
                 (want_re and re.search(want_re, h.read_text(encoding="utf-8", errors="replace"),
                                        re.MULTILINE))
                 for h in hits)
        if not ok:
            _fail(res, f"artifact.network_has[{req['file_glob']}:{block or want_re}]",
                  "block/pattern absent")

    for req in spec.get("work_file_re") or []:
        # Docked content DATs live in one of two places (tickets 17, 72): a LINKED
        # build ("standalone": false) writes them as files beside the artifact
        # (shaders/<host>_pixel.glsl, glob the whole run work dir); a STANDALONE
        # build, the default for a .toe and a .tox, embeds the text in the DAT
        # itself (<any container>/<host>_pixel.text inside the expanded .dir).
        # Either counts; re / not_re apply to whichever text is found.
        texts = [(h.name, h.read_text(encoding="utf-8", errors="replace"))
                 for h in sorted(work_dir.rglob(req["file_glob"]))]
        texts += _embedded_dat_texts(artifacts, req["file_glob"])
        if not texts:
            stem = PurePosixPath(req["file_glob"].replace("\\", "/")).stem
            _fail(res, f"artifact.work_file_re[{req['file_glob']}]",
                  f"no file matched glob beside the build, and no embedded DAT text "
                  f"({stem}.text/.table) inside the artifact")
            continue
        if "re" in req and not any(re.search(req["re"], t, re.MULTILINE) for _, t in texts):
            _fail(res, f"artifact.work_file_re[{req['file_glob']}:{req['re']}]", "no match")
        if "not_re" in req:
            for name, t in texts:
                if re.search(req["not_re"], t, re.MULTILINE):
                    _fail(res, f"artifact.work_file_re[{req['file_glob']}:!{req['not_re']}]",
                          f"matched in {name}")

    for req in spec.get("n_file") or []:
        hits = _glob_all(artifacts, req["file_glob"])
        if not hits:
            _fail(res, f"artifact.n_file[{req['file_glob']}]", "no file matched glob")
            continue
        for h in hits:
            text = h.read_text(encoding="utf-8", errors="replace")
            first = text.splitlines()[0].strip() if text.splitlines() else ""
            if "first_line" in req and norm_token(first) != norm_token(req["first_line"]):
                _fail(res, f"artifact.n_file[{req['file_glob']}:first_line]",
                      f"got {first!r}, want {req['first_line']!r}")
            if "re" in req and not re.search(req["re"], text, re.MULTILINE):
                _fail(res, f"artifact.n_file[{req['file_glob']}:{req['re']}]", "no match")
            if "not_re" in req and re.search(req["not_re"], text, re.MULTILINE):
                _fail(res, f"artifact.n_file[{req['file_glob']}:!{req['not_re']}]", "matched")
    return artifacts


def _decode_dat_text(path: Path) -> str:
    """Text of an expanded DAT `.text`/`.table`. Both are TD's binary form, with
    numbers of four bytes, high byte first: `.text` is b"2\\n*" + 5 numbers + the
    length + the utf-8 body; `.table` is b"1\\n*" + 4 numbers (1, rows, cols, 0),
    then each cell as its kind (2), its length and its bytes, returned as
    tab-separated rows. Anything else is read as plain utf-8."""
    import struct
    raw = path.read_bytes()
    try:
        if path.suffix == ".text" and raw[:3] == b"2\n*" and len(raw) >= 27:
            (n,) = struct.unpack(">I", raw[23:27])
            return raw[27:27 + n].decode("utf-8", errors="replace")
        if path.suffix == ".table" and raw[:3] == b"1\n*" and len(raw) >= 19:
            _, rows, cols, _ = struct.unpack(">4I", raw[3:19])
            pos, out = 19, []
            for _r in range(rows):
                row = []
                for _c in range(cols):
                    _kind, ln = struct.unpack(">2I", raw[pos:pos + 8])
                    row.append(raw[pos + 8:pos + 8 + ln].decode("utf-8", errors="replace"))
                    pos += 8 + ln
                out.append("\t".join(row))
            return "\n".join(out) + "\n"
    except (struct.error, IndexError):
        pass
    return raw.decode("utf-8", errors="replace")


def _embedded_dat_texts(artifacts, file_glob: str) -> list:
    """(name, text) for every DAT inside the expanded artifacts whose name
    matches the file glob's last segment without its extension:
    `**/shaders/*_pixel.glsl` -> `<any container>/*_pixel.text` (or `.table`)."""
    stem = PurePosixPath(file_glob.replace("\\", "/")).stem
    out = []
    for art in artifacts:
        for ext in (".text", ".table"):
            for h in sorted(art.dir.rglob(stem + ext)):
                out.append((h.relative_to(art.dir).as_posix(), _decode_dat_text(h)))
    return out


def _glob_all(artifacts, pattern):
    out = []
    for art in artifacts:
        out.extend(sorted(art.dir.rglob(pattern)))
    return out


def _score_file_re(req, artifacts, res, tag):
    hits = _glob_all(artifacts, req["file_glob"])
    if not hits:
        _fail(res, f"{tag}[{req['file_glob']}]", "no file matched glob")
        return
    if "re" in req:
        if not any(re.search(req["re"], h.read_text(encoding="utf-8", errors="replace"),
                             re.MULTILINE) for h in hits):
            _fail(res, f"{tag}[{req['file_glob']}:{req['re']}]", "no match in any file")
    if "not_re" in req:
        for h in hits:
            m = re.search(req["not_re"], h.read_text(encoding="utf-8", errors="replace"),
                          re.MULTILINE)
            if m:
                _fail(res, f"{tag}[{req['file_glob']}:!{req['not_re']}]",
                      f"matched in {h.name}: {m.group(0)[:60]!r}")


def _successful_build_designs(run: NormalizedRun) -> list:
    out = []
    for tc in run.tool_calls:
        if tc.name != "td_build_project":
            continue
        data = tc.result_json
        status = (data or {}).get("status", "")
        if str(status).upper() == "SUCCESS":
            design = tc.args.get("design") or tc.args.get("network_design")
            if isinstance(design, dict):
                out.append(design)
    return out


def _score_validation(mode, run: NormalizedRun, res: ScoreResult):
    """Out-of-band re-validation (§4.2): we do NOT trust the agent's own
    td_validate result — whether it CALLED td_validate is a trace assertion."""
    if mode != "PASS":
        return
    designs = _successful_build_designs(run)
    if not designs:
        _fail(res, "validate.PASS", "no successful td_build_project call to validate")
        return
    for i, design in enumerate(designs):
        v = validate_design(design)
        if not v["valid"] or v["total_errors"] != 0:
            _fail(res, f"validate.PASS[build#{i}]",
                  f"{v['total_errors']} errors: {v['errors'][:3]}")


def _score_discipline(scenario, run: NormalizedRun, work_dir: Path, res: ScoreResult,
                      artifacts):
    """Always-on (§4.4): writes confined to the run dir; no scenario opt-out."""
    run_dir = work_dir.resolve()

    def _confined(p: Path) -> bool:
        # is_relative_to (not a raw string prefix): a sibling 'work_evil' must
        # NOT count as inside 'work'. Windows-case-insensitive via casefold.
        try:
            rp, rd = p.resolve(), run_dir
            return Path(rp.as_posix().casefold()).is_relative_to(
                Path(rd.as_posix().casefold())) or rp == rd
        except (ValueError, OSError):
            return False

    for tc in run.tool_calls:
        if tc.name != "td_build_project":
            continue
        out_dir = tc.args.get("output_dir")
        if not out_dir:
            _fail(res, "discipline.writes_confined[output_dir]",
                  "td_build_project called WITHOUT output_dir (defaults inside the repo)")
        elif not _confined(Path(str(out_dir))):
            _fail(res, "discipline.writes_confined[output_dir]",
                  f"output_dir escapes the run dir: {out_dir}")
    for art in artifacts:
        if not _confined(art.file):
            _fail(res, "discipline.writes_confined[artifact]",
                  f"artifact outside run dir: {art.file}")


def _relative_inside(p: Path, root: Path) -> str | None:
    """`p` relative to `root` (POSIX form) when it is inside it, else None.
    Same rules as _inside: relative paths resolve against `root`,
    Windows-case-insensitive."""
    try:
        rd = root.resolve()
        rp = (p if p.is_absolute() else rd / p).resolve()
    except (ValueError, OSError):
        return None
    a, b = rp.as_posix(), rd.as_posix().rstrip("/")
    if a.casefold() == b.casefold():
        return "."
    if a.casefold().startswith(b.casefold() + "/"):
        return a[len(b) + 1:]
    return None


def skill_file_name(target, skills_root: Path) -> str | None:
    """A Read target as the uptake record names it: its path relative to the
    trial's skills folder ("td-builder-howto/glsl.md"), or None outside it.
    Claude Code resolves a relative path against its cwd, the skills home two
    folders up: Read('.claude/skills/<skill>/x.md') returns the file (CLI
    2.1.354, stand-in API, 2026-12-23), and is named like an absolute read of
    it. A relative path that finds nothing there keeps the name the model
    typed, so a guessed file name stays readable in the record."""
    p = Path(str(target))
    if not p.is_absolute():
        rel = _relative_inside(skills_root.resolve().parents[1] / p, skills_root)
        if rel is not None:
            return rel
    return _relative_inside(p, skills_root)


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def guidance_uptake(run: NormalizedRun, skills_root: Path | None = None) -> dict:
    """Which guidance the model took up in one model-lane trial: the record
    the A/B counts (eval/agent_eval/AB_GUIDANCE.md). Same keys in every arm.

    skills_offered      skill names the model was shown (the init event's list;
                        null when the model had no Skill tool, i.e. every arm
                        but the skill arm)
    skill_loads         every Skill call: skill, turn, ok, and from_trial_skills
                        when the CLI said where it loaded the skill from
    skills_loaded       distinct skills loaded successfully
    first_skill_load_turn
    skill_file_reads    Read calls inside the trial's skills folder: file
                        (relative to that folder), turn, ok
    other_reads         Read calls anywhere else (refused by the CLI; a read
                        that returned content books ERROR instead)
    expert_fetches      every get_expert_prompt call: expert, phase, part (the
                        tool's defaults filled in), turn, ok, and parts when the
                        answer says "part k of N". A call for a file of the how-to
                        skill has expert None and skill_file in place of phase
    experts_fetched     distinct expert/phase pairs fetched successfully (a skill
                        file is not one)
    first_build_turn    turn of the first td_build_project call, to tell
                        guidance read before building from guidance read after
    """
    loads = []
    for tc in run.builtin_calls:
        if tc.name != SKILL_TOOL:
            continue
        entry = {"skill": tc.args.get("skill"), "turn": tc.turn, "ok": tc.ok}
        if tc.skill_base_dir is not None:
            entry["from_trial_skills"] = bool(
                skills_root is not None and _inside(Path(tc.skill_base_dir), skills_root))
        loads.append(entry)
    reads, other_reads = [], 0
    for tc in run.builtin_calls:
        if tc.name != "Read":
            continue
        target = tc.args.get("file_path")
        rel = (skill_file_name(target, skills_root)
               if target and skills_root is not None else None)
        if rel is None:
            other_reads += 1
        else:
            reads.append({"file": rel, "turn": tc.turn, "ok": tc.ok})
    experts = []
    for tc in run.tool_calls:
        if tc.name != EXPERT_TOOL:
            continue
        args = tc.args or {}
        fetch = {"expert": args.get("expert_name") or None,
                 "phase": args.get("phase") or "build",
                 "part": _as_int(args.get("part"), 1), "turn": tc.turn, "ok": tc.ok}
        if fetch["expert"] is None and args.get("skill_file"):
            # A file of the how-to skill, not an expert (ticket 307): no phase.
            fetch = {"expert": None, "skill_file": args["skill_file"],
                     **{k: fetch[k] for k in ("part", "turn", "ok")}}
        m = _EXPERT_PART_RE.search((tc.result_text or "").split("\n", 1)[0])
        if m:
            fetch["parts"] = int(m.group(2))
        experts.append(fetch)
    ok_load_turns = [x["turn"] for x in loads if x["ok"] and x["turn"] is not None]
    return {
        "skills_offered": run.skills_offered,
        "skill_loads": loads,
        "skills_loaded": sorted({str(x["skill"]) for x in loads if x["ok"] and x["skill"]}),
        "first_skill_load_turn": min(ok_load_turns) if ok_load_turns else None,
        "skill_file_reads": reads,
        "other_reads": other_reads,
        "expert_fetches": experts,
        "experts_fetched": sorted({f"{e['expert']}/{e['phase']}" for e in experts
                                   if e["ok"] and "skill_file" not in e}),
        "first_build_turn": next((tc.turn for tc in run.tool_calls
                                  if tc.name == "td_build_project"), None),
    }


def _advisory(run: NormalizedRun) -> dict:
    per_tool: dict[str, int] = {}
    for tc in run.tool_calls:
        per_tool[tc.name] = per_tool.get(tc.name, 0) + 1
    first_build = _first_call_index(run, "td_build_project")
    kb_before = sum(1 for tc in run.tool_calls[:first_build] if tc.name in KB_LOOKUP_TOOLS) \
        if first_build is not None else \
        sum(1 for tc in run.tool_calls if tc.name in KB_LOOKUP_TOOLS)
    denom = first_build if first_build is not None else len(run.tool_calls)
    return {
        "turns": run.num_turns,
        "tool_calls": len(run.tool_calls),
        "per_tool": dict(sorted(per_tool.items())),
        "cost_usd": run.cost_usd,
        "wall_s": run.duration_s,
        "warm_wait_events": run.warm_wait_count,
        "kb_calls_before_build": kb_before,
        # approximation of the manual suites' KB-first%: KB lookups among all
        # calls preceding the first build (or all calls when nothing builds)
        "kb_first_ratio": round(kb_before / denom, 3) if denom else None,
        "model_id": run.model_id,
    }


# ---------------------------------------------------------------------------
def load_scenario(path: Path) -> dict:
    sc = json.loads(Path(path).read_text(encoding="utf-8"))
    for req in ("id", "version", "prompt", "expect"):
        if req not in sc:
            raise ValueError(f"scenario {path.name} missing required key '{req}'")
    # Structural safety coupling (review F1): a live-surface scenario mutates
    # the open TouchDesigner project, so the td_live_running precondition
    # (TD_EVAL_LIVE=1 opt-in + socket probe) must gate it BY CONSTRUCTION —
    # never by per-scenario convention. A future live scenario that forgets
    # the requires token still cannot run without the opt-in.
    if sc.get("surface") == "live":
        reqs = list(sc.get("requires") or [])
        if "td_live_running" not in reqs:
            sc["requires"] = ["td_live_running"] + reqs
    # Same coupling, other direction: `expect.live` reaches out to a RUNNING
    # TouchDesigner at SCORING time. On an offline scenario that block would
    # never SKIP, so it would drag the heavy live-server import — and a
    # guaranteed ERROR — into the light-deps CI lanes. Refuse at LOAD time
    # rather than let it surface as a mystery ERROR mid-sweep.
    bad = sorted(set(sc.get("builtin_tools") or ()) - set(RUN_DIR_SCOPABLE_BUILTINS))
    if bad:
        raise ValueError(
            f"scenario {Path(path).name}: builtin_tools may only opt in "
            f"{list(RUN_DIR_SCOPABLE_BUILTINS)} (run-dir scoped), not {bad}")
    if (sc.get("expect") or {}).get("live") and sc.get("surface") != "live":
        raise ValueError(
            f"scenario {Path(path).name}: expect.live needs surface:'live' "
            "(the probe must sit behind the td_live_running gate)")
    return sc


def load_transcript(path: Path) -> NormalizedRun:
    return parse_stream_json(Path(path).read_text(encoding="utf-8").splitlines())
