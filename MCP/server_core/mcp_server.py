#!/usr/bin/env python3
"""
TouchDesigner MCP Server with Multi-Agent System
Spawns specialized engineer agents for knowledge extraction
"""

import sys
import json
import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import Any, Sequence, Dict, Callable, List, Optional, Union
import base64
import collections
import contextlib
import threading
from io import TextIOWrapper
import time

sys.path.insert(0, str(Path(__file__).parent))

# Add unified_system to path for validation and format conversion
UNIFIED_SYSTEM_ROOT = Path(__file__).resolve().parent.parent / "engine"
sys.path.insert(0, str(UNIFIED_SYSTEM_ROOT))

# Physical repo root (<root>/MCP/server_core/mcp_server.py -> parents[2]) so the
# root-seam module `paths` is importable regardless of launcher: MCP/server.py's
# bootstrap normally provides this; direct imports (tests, tools) get it here.
# Deliberately the PHYSICAL location (chicken-and-egg: `paths` isn't importable
# yet, so we cannot ask it). The SEMANTIC root — which honors the TD_BUILDER_ROOT
# relocation knob — is paths.REPO_ROOT, imported below as _RELEASE_ROOT.
_REPO_PHYS = Path(__file__).resolve().parents[2]
if str(_REPO_PHYS) not in sys.path:
    sys.path.insert(0, str(_REPO_PHYS))

# --------------------------------------------------------------------------
# Stdout-pollution guard
# --------------------------------------------------------------------------
# MCP uses stdout for the JSON-RPC protocol channel. Diagnostic prints from
# imported modules (unified_graph_query, enhanced_graph_query, search
# adapters, sentence-transformers etc.) use bare print() which would write
# to stdout and pollute the protocol — Claude Desktop then surfaces those
# as "Unexpected token ... is not valid JSON" warnings to the user.
#
# Solution: sys.stdout is sys.stderr from here on, for the life of the
# process. Only stdio_server() gets the real stdout, as a private stream
# (main()), so a print() during any later call cannot land between answers.
#
# mcp_server.py's own prints already use file=sys.stderr explicitly, so
# this change doesn't affect them. It only catches the bare print() calls
# in the imported third-party modules.
_real_stdout = sys.stdout
sys.stdout = sys.stderr

try:
    import anyio  # the mcp package's own async layer
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent, ImageContent, ToolAnnotations
except ImportError:
    print("ERROR: MCP package not installed", file=sys.stderr)
    print("Install with: pip install mcp", file=sys.stderr)
    sys.exit(1)

# Output budgets for the two flood-prone tools (W4b). server_core is on sys.path
# (inserted above); output_budget is a pure json/os module — safe to import here.
from output_budget import budget_hybrid_results, fit_search_answer  # noqa: E402,F401
import search_answer  # noqa: E402  (ticket 324: hybrid_search's short form; pure)
from output_budget import _cap as _budget_cap, sized as _sized  # noqa: E402
from stdio_input import take_stdin  # noqa: E402
import guide_pages  # noqa: E402  (ticket 56: the KB's wiki pages, by name; pure)
import python_classes  # noqa: E402  (ticket 224: the KB's Python class records, by name; pure)
from core import machine_filled  # noqa: E402  (ticket 325: menus the computer fills; pure)
import skill_pages  # noqa: E402  (ticket 307: the how-to skill's files, by name; pure)
from core import repeating_blocks  # noqa: E402  (ticket 224: block N of a repeating block; pure)

# One budget for a DEFAULT answer a session must be able to read in full
# (bytes, measured with output_budget.sized like the other budgets). In a long
# real-world build, answers of 16 KB were read and answers of 42-59 KB were
# not (the client spilled them to a file). Applies to expand_toe_file's
# summary mode and to get_expert_prompt; get_operator_info's compact default
# sits far under it (7.5 KB worst case across the KB). Env-tunable.
ANSWER_MAX_BYTES = _budget_cap("TD_ANSWER_MAX_BYTES", 24 * 1024)
# Room left for the {ok, data, meta} envelope around a budgeted payload.
_ENVELOPE_MARGIN = 1024

# hybrid_search proactively caps how many wiki_parameters it hydrates per hit, so a
# multi-hit envelope stays small even when it is under HYBRID_SEARCH_MAX_BYTES (the
# reactive shed only fires once the WHOLE envelope is oversized). The TRUE counts are
# always preserved; `parameters_capped` flags any hit whose dict was truncated.
PARAM_HYDRATE_CAP = 12

# TD Live Client tools live SOLELY on the separate `td-builder-live` server
# (MCP/live_server.py). This offline `td-builder` server never co-loads them, so
# its tool surface is a fixed 18 regardless of ambient import state — co-loading
# would make the count depend on whether MCP/live_client happened to be importable
# (it isn't on this server's sys.path). The three symbols stay defined (pinned
# off) because scope_for_server() and get_server_info still read them.
TD_LIVE_ENABLED = False
TD_LIVE_TOOLS = []
TD_LIVE_HANDLERS = {}
print("Offline server: live TD tools are served separately by td-builder-live.", file=sys.stderr)

try:
    import importlib.util

    # Load unified graph query engine (wiki docs + enhanced examples)
    spec = importlib.util.spec_from_file_location("unified_graph_query", str(Path(__file__).parent / "unified_graph_query.py"))
    unified_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(unified_module)
    UnifiedGraphQuery = unified_module.UnifiedGraphQuery
    print("Loaded unified graph query (wiki + examples)", file=sys.stderr)

    # Load unified search adapter (enhanced with multiple embedding providers).
    # Deliberately no fallback: hybrid_search.py's HybridGraphRAG is the eval
    # harness's frozen A/B baseline (eval/run_eval.py --backend legacy), not a
    # server backend — a broken unified_search import is an install defect that
    # must fail loudly. Missing optional deps (sentence-transformers, vector DB)
    # surface later, in _load_kb(), as a partial-KB degrade.
    try:
        spec = importlib.util.spec_from_file_location("unified_search", str(Path(__file__).parent / "search" / "unified_search.py"))
        search_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(search_module)
        UnifiedSearchAdapter = search_module.UnifiedSearchAdapter
        print("Loaded unified search adapter with enhanced embedding support", file=sys.stderr)
    except Exception as e:
        print(f"ERROR: Could not load unified search adapter (search/unified_search.py): {e}", file=sys.stderr)
        sys.exit(1)

except Exception as e:
    print(f"ERROR: Could not load unified graph query: {e}", file=sys.stderr)
    sys.exit(1)

# The build itself: one function for td_build_project (sync and async) and the offline
# command line (design_build.py). Its flag says whether the two builders could be loaded,
# and is not coupled to any other module's importability.
from design_build import (
    EXPERT_WORKFLOW_ENABLED,
    lists_beside_an_empty_design as _lists_beside_an_empty_design,
    lists_beside_the_design as _lists_beside_the_design,
    no_design_given as _no_design_given,
    refused_name as _refused_name,
    run_build as _run_build,
    td_build_project,  # noqa: F401  (the simple .tox road, called by name in the tests)
    the_design_itself as _the_design_itself,
    type_refusal,
    what_failed as _what_failed,
    with_table_data as _with_table_data,
)
if EXPERT_WORKFLOW_ENABLED:
    print("META_AGENTIC_TOOL expert workflow enabled", file=sys.stderr)

# Import unified_system components for validation and format conversion
try:
    from api.validate import build_validation_stack
    from api.validate import refused_answer as _refused_answer
    from api.validate import validate_finding as _validate_finding

    # Initialize validation/conversion components via the engine's single
    # construction seam (api/validate.py).
    _registry, _converter, _validator = build_validation_stack()
    UNIFIED_SYSTEM_ENABLED = True
    print("Unified system validation/conversion enabled", file=sys.stderr)
except (ImportError, FileNotFoundError) as e:
    # FileNotFoundError: the KB (operators.json) isn't fetched yet. Degrade
    # gracefully (the build/validate/convert tools emit their own unavailable
    # message) instead of crashing the whole MCP import.
    UNIFIED_SYSTEM_ENABLED = False
    _registry = None
    _converter = None
    _validator = None
    print(f"WARNING: Unified system not available: {e}", file=sys.stderr)

# Release root: delegated to the repo-root `paths` module — the single source
# of truth for the documented TD_BUILDER_ROOT relocation knob (see MCP/README.md
# / Config/SETTINGS.md). Everything the offline server resolves on disk
# (Agents/, KB/) hangs off this. Do not re-derive either root locally; the
# drift guard in tests/engine/test_root_resolution.py pins this delegation.
from paths import KB_ROOT as _KB_ROOT, REPO_ROOT as _RELEASE_ROOT  # noqa: E402

# Expert prompts for td_designer, network_builder, etc.
EXPERTS_DIR = _RELEASE_ROOT / "Agents" / "experts"

# The how-to skill's folder: the files scripts/install_skills.py copies to a client
# that loads skills, and get_expert_prompt(skill_file=...) sends to one that cannot
# (ticket 307). Read at call time; the server keeps no copy.
HOWTO_SKILL_DIR = _RELEASE_ROOT / "Agents" / skill_pages.SKILL

AVAILABLE_EXPERTS = {
    "td_designer": {
        "description": "Create TouchDesigner network specifications from creative briefs. Knows operator types, parameters, and TD conventions.",
        "files": ["build.md", "plan.md"]
    },
    "network_builder": {
        "description": "Build .toe/.tox files from network specifications. Handles parameter values, connections, and file generation.",
        "files": ["build.md", "plan.md"]
    },
    "td_glsl_expert": {
        "description": "Write and optimize GLSL shaders for TouchDesigner. Knows GLSL TOP patterns and uniforms.",
        "files": ["build.md", "plan.md"]
    },
    "td_python_expert": {
        "description": "Write Python scripts for TouchDesigner automation. Knows TD Python API.",
        "files": ["build.md", "plan.md"]
    },
    "ui_expert": {
        "description": "Design TouchDesigner UI and control panels. Knows widget patterns.",
        "files": ["build.md", "plan.md"]
    },
    "critic": {
        "description": "Review and score outputs. Flags issues and suggests improvements.",
        "files": ["build.md"]
    },
}
# Roster cleanup (H1/M20/M21): three legacy multi-agent-era expert ids were
# registered here historically but never invoked by V2-V6 strategies and not
# reachable via the standard expert loader; they were removed from this roster.

# The phases get_expert_prompt offers: one <phase>.md per expert folder. The
# tool schema and load_expert_prompt both read this list, and
# tests/unit/test_expert_guidance_reachable.py fails on a phase file that is
# not in it (a file the tool can never return reaches no agent).
EXPERT_PHASES = ("build", "plan", "self_improve")

# The two limits of _load_expert_expertise, in characters. A file past the first is cut
# with a "[truncated ...]" line; a file that would take the block past the second is
# left out with "further expertise omitted". Neither happens to a listed file today:
# a long file is split by section instead (tickets 118 and 130), and
# tests/unit/test_expert_prompt_parts.py fails when one would happen again.
EXPERTISE_FILE_CAP = 16000
EXPERTISE_TOTAL_CAP = 72000  # 48,000 until ticket 130, which left four files unsent


def _load_expert_expertise(expert_name: str, per_file_cap: int = EXPERTISE_FILE_CAP,
                           total_cap: int = EXPERTISE_TOTAL_CAP) -> str:
    """Load the curated expertise YAMLs an expert declares in its config.yaml
    `expertise_inputs:` and return them as an appendable prompt block (Round-4 #3 slice),
    in the order the config lists them.

    The block can be far longer than one answer: get_expert_prompt sends a long prompt
    in parts (ANSWER_MAX_BYTES each, see _expert_prompt_part) that the agent fetches
    one call at a time, so the limits here guard against a runaway catalogue, not the
    size of an answer. Since ticket 130 every listed file arrives whole. The MCP tools
    (get_operator_info / find_operator_examples / hybrid_search) remain the source for
    exhaustive operator/param facts."""
    config_path = EXPERTS_DIR / expert_name / "config.yaml"
    if not config_path.exists():
        return ""
    try:
        import yaml as _yaml
        cfg = _yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return ""
    inputs = cfg.get("expertise_inputs") or []
    repo_root = EXPERTS_DIR.parent.parent  # <root>/Agents/experts -> <root>
    chunks, total = [], 0
    for i, item in enumerate(inputs):
        if not isinstance(item, dict):
            continue
        rel = item.get("path")
        if not rel:
            continue
        f = repo_root / rel
        if not f.exists():
            continue
        try:
            content = f.read_text(encoding="utf-8")
        except Exception:
            continue
        if len(content) > per_file_cap:
            content = content[:per_file_cap] + (
                f"\n# ...[truncated to {per_file_cap} chars - full file at {rel}; "
                "use the KB tools for exhaustive operator/param facts]")
        chunk = f"### {Path(rel).name} - {item.get('purpose', '')}\n{content}"
        if total + len(chunk) > total_cap:
            remaining = ", ".join(
                Path(x.get("path", "")).name for x in inputs[i:] if isinstance(x, dict))
            chunks.append(f"### (further expertise omitted to fit context: {remaining})")
            break
        chunks.append(chunk)
        total += len(chunk)
    if not chunks:
        return ""
    return ("\n\n## Curated expertise (configured for this expert)\n"
            "Use these alongside the live MCP tools for operator/param facts.\n\n"
            + "\n\n".join(chunks))


def load_expert_prompt(expert_name: str, phase: str = "build") -> str:
    """Load expert prompt from meta_agentic/experts/{expert}/{phase}.md, with the expert's
    declared expertise YAMLs appended (Round-4 #3 slice)."""
    if phase not in EXPERT_PHASES:
        return (f"ERROR: Phase '{phase}' is not offered; the phases are "
                + ", ".join(EXPERT_PHASES) + ".")
    expert_dir = EXPERTS_DIR / expert_name
    if not expert_dir.exists():
        return f"ERROR: Expert '{expert_name}' not found"

    prompt_file = expert_dir / f"{phase}.md"
    if not prompt_file.exists():
        return f"ERROR: Phase '{phase}' not found for expert '{expert_name}'"

    try:
        base = prompt_file.read_text(encoding='utf-8')
    except Exception as e:
        return f"ERROR reading {prompt_file}: {e}"

    return base + _load_expert_expertise(expert_name)




def _split_text(text: str, max_bytes: int) -> List[str]:
    """Split ``text`` into consecutive pieces of at most ``max_bytes`` UTF-8 bytes,
    at line ends where possible. ``"".join(pieces) == text``."""
    pieces: List[str] = []
    cur, cur_b = [], 0
    for line in text.splitlines(keepends=True):
        b = len(line.encode("utf-8"))
        while b > max_bytes:  # a single over-long line: cut it by characters
            if cur:
                pieces.append("".join(cur))
                cur, cur_b = [], 0
            cut = max_bytes
            while len(line[:cut].encode("utf-8")) > max_bytes:
                cut -= 1
            pieces.append(line[:cut])
            line = line[cut:]
            b = len(line.encode("utf-8"))
        if cur_b + b > max_bytes and cur:
            pieces.append("".join(cur))
            cur, cur_b = [], 0
        cur.append(line)
        cur_b += b
    if cur or not pieces:
        pieces.append("".join(cur))
    return pieces


def _part_number(part) -> int:
    """The part a paged tool was asked for (``part=``); 0 when it is not a number."""
    try:
        return int(part or 1)
    except (TypeError, ValueError):
        return 0


def _pack_parts(entries, cost, room) -> list:
    """Whole entries packed in order into parts of at most ``room`` (``cost(e)`` each);
    an entry bigger than a part gets a part of its own. Never empty."""
    parts, cur, used = [], [], 0
    for e in entries:
        c = cost(e)
        if cur and used + c > room:
            parts.append(cur)
            cur, used = [], 0
        cur.append(e)
        used += c
    if cur or not parts:
        parts.append(cur)
    return parts


def _text_part(text: str, label: str, call: str, noun: str, part=1, index=None) -> str:
    """One answer of a text get_expert_prompt returns (answer budget, ticket 11).

    A text under the budget is returned unchanged. Over it, the text is split
    into parts; each answer is one header line + that part's text, and the
    parts joined give back the whole text, byte for byte. The header says which
    part this is and the call that returns the next. ``label`` names the text in
    the header, ``call`` holds the arguments that ask for it again, ``noun`` is
    what the header calls it, and ``index(parts)`` adds words to part 1's header.
    """
    total = len(text.encode("utf-8"))
    if total < ANSWER_MAX_BYTES and part in (1, None, "1"):
        return text
    parts = _split_text(text, ANSWER_MAX_BYTES - _ENVELOPE_MARGIN - 512)
    k = _part_number(part)
    n = len(parts)
    if not 1 <= k <= n:
        return (f"ERROR: part {part!r} out of range: {label} comes in "
                f"part 1 of {n} to part {n} of {n}.")
    nxt = (f"Next: get_expert_prompt({call}, part={k + 1})." if k < n
           else "This is the last part.")
    head = (f"[get_expert_prompt {label}: part {k} of {n}. The {noun} is "
            f"{total} bytes, over the {ANSWER_MAX_BYTES}-byte answer budget, so it comes "
            f"in parts; read them all. {nxt}")
    if k == 1 and index is not None:
        head += index(parts)
    return head + "]\n" + parts[k - 1]


def _expert_prompt_part(text: str, expert_name: str, phase: str, part=1) -> str:
    """One readable answer of an expert prompt (answer budget, ticket 11).

    A prompt under the budget is returned unchanged. Over it, the prompt is
    split into parts; each answer is one header line + that part's text, and
    the parts joined give back the whole prompt (nothing is trimmed — the
    curated expertise must still reach the expert). The header says which
    part this is, how to get the next, and where each expertise file starts.
    """
    def expertise_starts(parts) -> str:
        starts = []
        for i, body in enumerate(parts, 1):
            for m in re.finditer(r"^### (\S+\.ya?ml)\b", body, re.M):
                starts.append(f"{m.group(1)} (part {i})")
        return " Curated expertise: " + ", ".join(starts) + "." if starts else ""

    return _text_part(text, f"{expert_name}/{phase}",
                      f"expert_name='{expert_name}', phase='{phase}'", "prompt", part,
                      expertise_starts)


def _skill_file_answer(name, part=1) -> str:
    """One answer of get_expert_prompt(skill_file=...) (ticket 307): a file of the
    how-to skill for a client that cannot load skills, or, for ``'list'``, the names.

    The names are the installer's list and the text is the file in the skill's
    folder as it is now (skill_pages.py). A file or a list over the answer budget
    comes in parts, as an expert prompt does. A name that is not in the list is
    answered with the list, and no file is opened for it."""
    skill = skill_pages.SKILL
    ask = "get_expert_prompt(skill_file='<name>')"
    try:
        names = skill_pages.names(HOWTO_SKILL_DIR)
        if name == skill_pages.LIST:
            listing = (f'Files of the "{skill}" skill, for a client that cannot load '
                       "skills. Read SKILL.md first: it says which other file a task "
                       f"needs. One file per call: {ask}.\n" + "\n".join(names))
            return _text_part(listing, f"skill_file={skill_pages.LIST}",
                              f"skill_file={skill_pages.LIST!r}", "list", part)
        if not isinstance(name, str) or name not in names:
            shown = repr(name)
            if len(shown) > 200:
                shown = shown[:200] + "..."
            error = (f'ERROR: {shown} is not a file of the "{skill}" skill. Its files: '
                     + ", ".join(names) + f". Ask for one with {ask}.")
            if len(error.encode("utf-8")) < ANSWER_MAX_BYTES - _ENVELOPE_MARGIN:
                return error
            return (f'ERROR: {shown} is not a file of the "{skill}" skill, which has '
                    f"{len(names)} files; get_expert_prompt(skill_file="
                    f"{skill_pages.LIST!r}) names them.")
        return _text_part(skill_pages.text(HOWTO_SKILL_DIR, name), f"skill_file={name}",
                          f"skill_file={name!r}", "file", part)
    except skill_pages.SkillFilesUnavailable as e:
        return f"ERROR: {e}."


def _emitted_bytes(obj) -> int:
    """Bytes of ``obj`` as the KB-lookup handlers emit it (``json.dumps`` defaults)."""
    return len(json.dumps(obj, default=str).encode("utf-8"))


def _entry_label(item) -> str:
    """A short name for one entry of a paged answer, for the part index."""
    if isinstance(item, tuple):  # (bucket or key, value)
        key, val = item
        return _entry_label(val) if isinstance(val, dict) and (
            "example_id" in val or "example" in val) else str(key)
    if isinstance(item, dict):
        ex = item.get("example")
        if isinstance(ex, dict) and "operator_instance" in item:
            return f"{item['operator_instance']} in {ex.get('example_id')}"
        for k in ("example_id", "name", "code", "title"):
            if item.get(k):
                return str(item[k])
    return "?"


def _paged_answer(result, tool: str, arguments: dict, part=1, note: str = "",
                  max_bytes: Optional[int] = None, list_key: Optional[str] = None):
    """One readable answer of a KB lookup that can outgrow the answer budget (TE1).

    The ``get_expert_prompt`` part mechanism, for JSON answers: an answer under
    ``ANSWER_MAX_BYTES`` (and ``part`` 1) is returned unchanged. Over it, the
    entries are packed in order into parts that each fit, and the answer is
    ``{"_part": {...}, "results": <this part's entries, in the full answer's
    shape>}``. Entries are never cut, so every example keeps its operators'
    names, types and parameter values; joined, the parts are the full answer.
    ``_part`` says which part this is, the exact call that returns the next, and,
    in part 1, which entries each part holds (``index``). ``note`` names a smaller form
    of the same answer, if the tool has one.

    Shapes: a list (entries = items), a dict whose ``list_key`` holds a list
    (entries = that list's items; every part keeps the dict's other keys), a
    ``results_by_family`` dict (entries = examples, regrouped by family per
    part) or any other dict (entries = its key/value pairs). Returns the
    payload to emit, or an ``ERROR:`` string for a part out of range.
    """
    limit = (ANSWER_MAX_BYTES - _ENVELOPE_MARGIN) if max_bytes is None else max_bytes
    full_bytes = _emitted_bytes(result)
    if full_bytes < limit and part in (1, None, "1"):
        return result
    if list_key and isinstance(result, dict) and isinstance(result.get(list_key), list):
        entries = list(result[list_key])

        def rebuild(chunk):
            return {**result, list_key: list(chunk)}
    elif isinstance(result, list):
        entries = list(result)

        def rebuild(chunk):
            return list(chunk)
    elif isinstance(result, dict) and isinstance(result.get("results_by_family"), dict):
        entries = [(fam, ex) for fam, exs in result["results_by_family"].items()
                   for ex in (exs or [])]

        def rebuild(chunk):
            out = {k: v for k, v in result.items() if k != "results_by_family"}
            groups: Dict[str, list] = {}
            for fam, ex in chunk:
                groups.setdefault(fam, []).append(ex)
            out["results_by_family"] = groups
            return out
    elif isinstance(result, dict):
        entries = list(result.items())

        def rebuild(chunk):
            return dict(chunk)
    else:
        return result

    def _cost(e):
        return _emitted_bytes(list(e) if isinstance(e, tuple) else e) + 2

    # Room for the header: its fixed text plus an index naming every entry.
    labels = [_entry_label(e) for e in entries]
    index_bytes = _emitted_bytes(labels) + 64
    header_bytes = 1024 + len(note.encode("utf-8")) + index_bytes
    if list_key and isinstance(result, dict):
        header_bytes += _emitted_bytes({k: v for k, v in result.items() if k != list_key})
    parts = _pack_parts(entries, _cost, max(limit - header_bytes, 1024))
    n = len(parts)
    k = _part_number(part)
    if not 1 <= k <= n:
        return (f"ERROR: part {part!r} out of range: this {tool} answer comes in "
                f"part 1 of {n} to part {n} of {n}.")

    call_args = ", ".join(f"{a}={v!r}" for a, v in arguments.items()
                          if a != "part" and v is not None)
    nxt = (f"{tool}({call_args}{', ' if call_args else ''}part={k + 1})"
           if k < n else None)
    index, i = {}, 0
    for p_no, chunk in enumerate(parts, 1):
        index[str(p_no)] = labels[i:i + len(chunk)]
        i += len(chunk)
    text = (f"Part {k} of {n}. The full answer is {full_bytes} bytes, over the "
            f"{ANSWER_MAX_BYTES}-byte answer budget, so it comes in parts of whole "
            f"entries" + ("; `index` lists what each part holds. " if k == 1 else ". ")
            + (f"Next: {nxt}." if nxt else "This is the last part."))
    if note:
        text += " " + note
    meta = {"part": k, "of": n, "full_bytes": full_bytes,
            "max_bytes": ANSWER_MAX_BYTES, "next": nxt, "note": text}
    if k == 1:
        meta["index"] = index
    return {"_part": meta, "results": rebuild(parts[k - 1])}


def _paged_text(result, tool: str, arguments: dict, note: str = "",
                list_key: Optional[str] = None) -> str:
    """``_paged_answer`` as the handler's text (a part out of range stays an ERROR line)."""
    out = _paged_answer(result, tool, arguments, arguments.get("part", 1), note,
                        list_key=list_key)
    return out if isinstance(out, str) else json.dumps(out)


# --------------------------------------------------------------------------
# Guide pages (ticket 56): the KB's wiki pages, read through get_operator_info
# --------------------------------------------------------------------------
# By default a page answers with its stub, when to read it and its outline; one
# section, or the whole page in parts of whole sections, on request. The pages
# and their stubs: guide_pages.py (data), KB/guide_stubs.json (own-words stubs).
GUIDE_OUTLINE_MAX = 40          # outline entries the default answer lists by name
_GUIDE_PIECE_BYTES = 12 * 1024  # a longer section is cut (at line ends) into pieces
_GUIDE_PAGES = None             # (the knowledge_graph it was built from, GuidePages)


def _guide_pages():
    """The page index of the loaded KB, built on first use. None for a graph that has
    no concepts list (the unit tests' fakes): no page answers there."""
    global _GUIDE_PAGES
    kg = knowledge_graph
    records = getattr(kg, "guide_records", None)
    if records is None:
        return None
    if _GUIDE_PAGES is None or _GUIDE_PAGES[0] is not kg:
        _GUIDE_PAGES = (kg, guide_pages.GuidePages.load(records))
    return _GUIDE_PAGES[1]


def _guide_head(gp, page) -> dict:
    stub, note = gp.stub(page)
    e = gp.entry(page)
    out = {"found": True, "page": page.page}
    for k in ("use", "when"):
        if e.get(k):
            out[k] = e[k]
    out["stub"] = stub
    if note:
        out["stub_note"] = note
    if e.get("note"):
        out["page_note"] = e["note"]
    return out


def _guide_whole(gp, page) -> dict:
    """The whole page: every section, a long one cut into numbered pieces."""
    secs = []
    for n, (title, text) in enumerate(page.sections, 1):
        pieces = _split_text(text, _GUIDE_PIECE_BYTES)
        for i, piece in enumerate(pieces, 1):
            secs.append({"section": n,
                         "title": title if len(pieces) == 1 else f"{title} ({i} of {len(pieces)})",
                         "text": piece})
    return {**_guide_head(gp, page), "sections": secs}


def _guide_whole_args(page) -> dict:
    return {"operator_name": guide_pages.GUIDE_PREFIX + page.page, "compact": False}


def _guide_default(gp, page) -> dict:
    """Stub, outline with sizes, and the calls that read one section or all of it."""
    out = _guide_head(gp, page)
    outline = [f"{n}. {t} ({len(x):,} chars)" for n, (t, x) in enumerate(page.sections, 1)]
    out["size"] = f"{page.chars:,} characters in {len(page.sections)} section(s)"
    out["outline"] = outline[:GUIDE_OUTLINE_MAX]
    if len(outline) > GUIDE_OUTLINE_MAX:
        out["outline_more"] = (f"sections {GUIDE_OUTLINE_MAX + 1} to {len(outline)} not listed; "
                               "the whole page's first part names them all")
    whole = _paged_answer(_guide_whole(gp, page), "get_operator_info", _guide_whole_args(page),
                          1, list_key="sections")
    n_parts = whole["_part"]["of"] if isinstance(whole, dict) and "_part" in whole else 1
    out["read"] = {
        "one_section": guide_pages.call(page, section="N"),
        "whole_page": guide_pages.call(page, compact=False) + (
            f" (in {n_parts} parts; each names the next)" if n_parts > 1 else " (one answer)"),
    }
    return out


def _guide_section(gp, page, section, part) -> str:
    n_secs = len(page.sections)
    try:
        k = int(section)
    except (TypeError, ValueError):
        k = 0
    if not 1 <= k <= n_secs:
        return (f"ERROR: section {section!r} out of range: '{page.page}' has sections 1 to "
                f"{n_secs}; {guide_pages.call(page)} lists them.")
    title, text = page.sections[k - 1]
    out = {"found": True, "page": page.page, "section": k, "of": n_secs, "title": title}
    pieces = _split_text(text, _GUIDE_PIECE_BYTES)
    if len(pieces) > 1 or part not in (1, None, "1"):
        p = _part_number(part)
        if not 1 <= p <= len(pieces):
            return (f"ERROR: part {part!r} out of range: section {k} of '{page.page}' comes "
                    f"in part 1 of {len(pieces)} to part {len(pieces)} of {len(pieces)}.")
        out["text"] = pieces[p - 1]
        out["_part"] = {
            "part": p, "of": len(pieces),
            "next": guide_pages.call(page, section=k, part=p + 1) if p < len(pieces) else None,
            "note": (f"Section {k} is {len(text.encode('utf-8')):,} bytes, over the answer "
                     "budget, so it comes in parts cut at line ends; join them in order."),
        }
    else:
        out["text"] = text
    if k < n_secs:
        out["next_section"] = guide_pages.call(page, section=k + 1)
    return json.dumps(out, ensure_ascii=False)


def _guide_answer(gp, page, arguments: dict, operators=(), python_class=None) -> str:
    """The answer for a guide page: default, one section, or the whole page in parts.
    ``operators``: the documented operators the name asked also names (ticket 85); the
    default answer gives the call of each. ``python_class``: the line that names the class
    of the same name (ticket 224)."""
    if arguments.get("section") is not None:
        return _guide_section(gp, page, arguments["section"], arguments.get("part", 1))
    if arguments.get("compact", True) is False:
        out = _paged_answer(_guide_whole(gp, page), "get_operator_info", _guide_whole_args(page),
                            arguments.get("part", 1), list_key="sections")
        return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
    out = _guide_default(gp, page)
    if operators:
        out["operators"] = [f"get_operator_info(operator_name={n!r})" for n in operators]
    if python_class:
        out["python_class"] = python_class
    return json.dumps(out, ensure_ascii=False)


def _guide_pointer(gp, operator_name: str) -> Optional[str]:
    """For an operator answer: the guide page an operator of the same name hides."""
    page = gp.clash(operator_name) if gp else None
    return (f"A guide page is also named '{page.page}': {guide_pages.call(page)}"
            if page is not None else None)


# --------------------------------------------------------------------------
# Python classes (ticket 224): the KB's class records, read through get_operator_info
# --------------------------------------------------------------------------
# By default the members a class adds to the classes above it, each with its type and
# sentence; every recorded member, in parts, on request. The records lack the read-only
# members, and each answer says so. A documented operator and a guide page keep their name
# and point at the class of the same name.
_PYTHON_CLASSES = None          # (the knowledge_graph it was built from, PythonClasses)


def _python_classes():
    """The class index of the loaded KB, built on first use. None for a graph that has no
    class records (the unit tests' fakes): no class answers there."""
    global _PYTHON_CLASSES
    kg = knowledge_graph
    records = getattr(kg, "class_records", None)
    if records is None:
        return None
    if _PYTHON_CLASSES is None or _PYTHON_CLASSES[0] is not kg:
        _PYTHON_CLASSES = (kg, python_classes.PythonClasses(records))
    return _PYTHON_CLASSES[1]


def _class_answer(pc, gp, c, arguments: dict) -> str:
    """The answer for a Python class: what it adds, or every recorded member in parts."""
    bases = pc.bases(c)
    out = {"found": True, "python_class": c.name, "description": c.description,
           "incomplete": python_classes.not_whole(c.name)}
    if bases:
        out["inherits"] = [p.name for p in bases]
    refs = []
    # Not for a family's own class: `COMP` is also the build token of the Composite TOP.
    if (c.name.endswith(python_classes.FAMILIES) and c.name not in python_classes.FAMILIES
            and hasattr(knowledge_graph, "resolve_operator")):
        refs = [r for r in knowledge_graph.resolve_operator(c.name).get("operators") or []
                if r.get("documented") is not False]
    if refs:
        out["operator"] = f"get_operator_info(operator_name={refs[0]['name']!r})"
    page = gp.clash(c.name) if gp else None
    if page is not None:
        out["guide_page"] = f"A guide page is also named '{page.page}': {guide_pages.call(page)}"
    if arguments.get("compact", True) is False:
        out["members"] = [
            {"name": sig, "type": kind, "text": text, **({"from": origin} if origin else {})}
            for (sig, kind, text), origin in pc.every(c)]
        return _paged_text(out, "get_operator_info", {
            "operator_name": python_classes.CLASS_PREFIX + c.name, "compact": False,
            "part": arguments.get("part", 1)}, list_key="members")
    adds = pc.adds(c)
    out["members"] = {sig: f"{kind}: {text}" for sig, kind, text in adds}
    if bases:
        out["_note"] = (
            (f"The members its record adds to those of {' and '.join(out['inherits'])}. "
             if adds else
             f"The record adds no member to those of {' and '.join(out['inherits'])}. ")
            + "Those: " + ", ".join(python_classes.call(p.name) for p in bases)
            + f". All {len(pc.every(c))} recorded: {python_classes.call(c.name, compact=False)}.")
    elif not adds:
        out["_note"] = "The record names no member of this class."
    return json.dumps(out)


def _class_pointer(pc, name: str, info: Optional[dict] = None) -> Optional[str]:
    """For the answer of an operator (``info``) or of a guide page: the class of the name
    asked ('Project' is Project SOP and the class Project), else the operator's own."""
    if pc is None:
        return None
    own = pc.of_operator(info) if info else None
    c = pc.resolve(name)
    if c is not None and c is not own and not (info and pc.bases(c)):
        return f"'{c.name}' is also a Python class: {python_classes.call(c.name)}"
    if own is None:
        return None
    n = len(pc.adds(own))
    if n:
        return (f"{own.name}, with {n} recorded member{'s' if n > 1 else ''} of its own: "
                f"{python_classes.call(own.name)}")
    bases = pc.bases(own)
    return (f"{own.name}, whose record adds no member to that of {bases[0].name}: "
            f"{python_classes.call(bases[0].name)}" if bases else None)


def _no_class(pc, name: str) -> dict:
    """What a not-found answer says about classes: near names, and for an operator the KB
    has no class record of (176 of them) the class every operator of its family has."""
    out = {}
    if pc is None:
        return out
    near = pc.suggest(name)
    if near:
        out["class_suggestions"] = near
    family = pc.family_class(name) if pc.says_class(name) else None
    if family is not None:
        out["message"] = (
            f"The knowledge base has no record of the class '{pc.bare(name)}'. Members "
            f"every {family.name} has: {python_classes.call(family.name)}.")
    return out


# --------------------------------------------------------------------------
# Short KB answers and answers that say why they are empty
# --------------------------------------------------------------------------
def _unknown_operator(query: str, suggestions) -> dict:
    """The answer for an operator name the knowledge base does not know."""
    sugg = list(suggestions or [])
    return {
        "_resolution": "unknown-operator",
        "_query": query,
        "suggestions": sugg,
        "message": (
            f"'{query}' is not an operator the knowledge base knows"
            + (f"; did you mean {', '.join(sugg)}?" if sugg else ".")
            + " Name it as 'Noise TOP', 'noiseTOP' or 'TOP:noise'; "
              "query_graph(command='family', family=<FAMILY>) lists a family's names."),
    }


def _conn_text(c: dict) -> str:
    """'a -> b' for an example wire; ':N' marks the target input when it is not 0."""
    to_in = str(c.get("to_input", "0") or "0")
    return f"{c.get('from')} -> {c.get('to')}" + ("" if to_in == "0" else f":{to_in}")


def _short_value(v, keep: int = 200):
    if isinstance(v, str) and len(v) > keep:
        return v[:keep] + f"… ({len(v) - keep} more chars)"
    return v


def _example_brief(ex: dict, tokens) -> dict:
    """One example network without the full parameter dump: what it shows, every
    operator (name: type), the wiring, and the queried operator's own settings."""
    if not isinstance(ex, dict):
        return ex
    toks = {str(t).lower() for t in tokens or []}
    ops = ex.get("operators") or []
    out = {"example_id": ex.get("example_id")}
    for k in ("label", "topic"):
        if ex.get(k):
            out[k] = ex[k]
    text = (ex.get("text_explanation") or "").strip()
    if text:
        out["explanation"] = _short_value(text, 300)
    out["operators"] = {o.get("name"): o.get("type") for o in ops if isinstance(o, dict)}
    out["connections"] = [_conn_text(c) for c in ex.get("connections") or []
                          if isinstance(c, dict)]
    own = {o.get("name"): {p: _short_value(v) for p, v in (o.get("parameters") or {}).items()}
           for o in ops if isinstance(o, dict)
           and str(o.get("type", "")).lower() in toks and o.get("parameters")}
    if own:
        out["parameters"] = own
    for k in ("match", "matched_operator"):
        if k in ex:
            out[k] = ex[k]
    return out


# hybrid_search attaches up to two example networks to each of its top operators.
# Most are small (median about 2 KB); one this big goes out in short form instead,
# with the call that returns it in full, so one large example (163 operators) cannot
# make every search that meets its operator too long for the client to accept.
SAMPLE_EXAMPLE_MAX_BYTES = 4 * 1024


def _shorten_sample_examples(relationships) -> None:
    """Replace each oversized ``sample_examples`` entry, in place: the brief form,
    and when even that is too long, counts per operator type instead of the lists."""
    if not isinstance(relationships, dict):
        return
    for op_name, rel in relationships.items():
        examples = rel.get("sample_examples") if isinstance(rel, dict) else None
        if not isinstance(examples, list):
            continue
        tokens = None  # the operator's create tokens, resolved once when first needed
        for i, ex in enumerate(examples):
            if not isinstance(ex, dict) or _emitted_bytes(ex) <= SAMPLE_EXAMPLE_MAX_BYTES:
                continue
            if tokens is None:
                refs = knowledge_graph.resolve_operator(op_name).get("operators") or []
                tokens = [t for r in refs for t in r.get("tokens", [])]
            brief = _example_brief(ex, tokens)
            if _emitted_bytes(brief) > SAMPLE_EXAMPLE_MAX_BYTES:
                types = collections.Counter(brief.pop("operators").values())
                brief["operator_types"] = dict(types.most_common(20))
                brief["operator_count"] = sum(types.values())
                brief["connection_count"] = len(brief.pop("connections"))
                if _emitted_bytes(brief) > SAMPLE_EXAMPLE_MAX_BYTES:
                    brief.pop("parameters", None)
            brief["_note"] = (f"Short form of a large example. In full: find_operator_examples("
                              f"operator='{op_name}', example_id='{ex.get('example_id')}')")
            examples[i] = brief


def _examples_short(result, tokens, operator: str, display: Optional[str]):
    """find_operator_examples' default answer: every example in brief."""
    call_op = display or operator
    note = (
        "Short form: each example's operators (name: type), its wiring ('a -> b', "
        "':N' = input N) and the settings of the queried operator's own instances. "
        f"One example in full, with every operator's parameters: "
        f"find_operator_examples(operator='{call_op}', example_id='<example_id>'). "
        "compact=false returns every example in full (large; comes in parts).")
    if isinstance(result, list):
        out = {"operator": call_op,
               "examples": [_example_brief(e, tokens) for e in result]}
        if not result:
            out["message"] = (f"No example network in the knowledge base shows "
                              f"'{operator}'. get_operator_info gives its parameters.")
        out["_note"] = note
        return out
    if isinstance(result, dict) and isinstance(result.get("results_by_family"), dict):
        out = dict(result)
        out["results_by_family"] = {
            fam: [_example_brief(e, tokens) for e in exs or []]
            for fam, exs in result["results_by_family"].items()}
        out["_note"] = note
        return out
    return result


def _used_in_other_examples(operator_name: str) -> int:
    """How many examples of other operators hold an operator that has none of its own
    (find_operator_examples names them)."""
    refs = knowledge_graph.resolve_operator(operator_name).get("operators") or [] \
        if hasattr(knowledge_graph, "examples_that_use") else []
    return len(knowledge_graph.examples_that_use(refs[0])) if len(refs) == 1 else 0


def _param_known_on(wiki_params, parameter_name: str) -> bool:
    """Whether the operator documents `parameter_name` (or it is a compound
    parent/leaf of a documented one)."""
    for name in (parameter_name, _strip_compound_leaf_suffix(parameter_name)):
        codes, old = _params_meant(wiki_params, name)
        if codes and not old:
            return True
    if _param_of_a_later_block(wiki_params, parameter_name):
        return True
    want = parameter_name.lower()
    return any(c.lower().startswith(want)
               and re.fullmatch(r"[xyzwrgbauv]|\d+", c.lower()[len(want):])
               for c in _param_codes_of(wiki_params))


def _why_no_usage(ref: dict, summary: dict, parameter_name: Optional[str], wiki: dict) -> None:
    """Say, in `summary`, why it lists no parameters: the operator is in no
    example, the parameter is never changed in them, or it does not exist. `wiki` is
    the operator's documented parameters."""
    name, n = ref["name"], summary["used_in"]["instances"]
    if n == 0:
        summary["_resolution"] = "no-examples"
        summary["message"] = (
            f"No example network in the knowledge base uses {name}; this is a gap in "
            f"the examples, not a failed search. get_operator_info('{name}') lists its "
            f"parameters; get_parameter_detail gives one parameter's default and menu tokens.")
        return
    if not parameter_name:
        summary["message"] = (f"{name} appears {n} time(s) in the examples, but none "
                              f"changes any parameter from its default.")
        return
    if not wiki:
        summary["_resolution"] = "parameter-not-set"
        summary["message"] = (
            f"None of the {n} use(s) of {name} in the example networks sets "
            f"'{parameter_name}', and the KB has no parameter list for {name} to check "
            f"the name against.")
        return
    if _param_known_on(wiki, parameter_name):
        summary["_resolution"] = "parameter-not-set"
        summary["message"] = (
            f"'{parameter_name}' is a parameter of {name}, but none of its {n} use(s) "
            f"in the example networks sets it (an example records only values changed "
            f"from the default). get_parameter_detail('{name}', '{parameter_name}') "
            f"gives its default, range and menu tokens.")
        return
    current = _current_param_code(wiki, parameter_name)
    if current:
        summary["_resolution"] = "renamed-parameter"
        summary["message"] = (
            f"'{parameter_name}' on {name} is now called '{current}'. None of its {n} use(s) "
            f"in the example networks sets it under either name. "
            f"get_parameter_detail('{name}', '{current}') gives its default, range and menu "
            f"tokens.")
        return
    nearest = _nearest_param_codes(wiki, parameter_name)
    summary["_resolution"] = "unknown-parameter"
    summary["nearest"] = nearest
    summary["message"] = (
        f"{name} has no parameter '{parameter_name}'."
        + (f" Closest names on this operator: {', '.join(nearest)}." if nearest else
           f" No close match among its {len(_param_codes_of(wiki))} parameters; "
           f"get_operator_info('{name}') lists them."))


def _usage_by_any_name(ref: dict, parameter_name: Optional[str]):
    """(parameter_usage_summary, the operator's documented parameters), knowing the
    parameters TouchDesigner renamed: an older example sets `maxrows` on a Layout TOP
    where the parameter is now `numrows`. Asked for one name, the other is looked up
    too; an old name listed says what it is now."""
    s = knowledge_graph.parameter_usage_summary(ref, parameter_name)
    info = knowledge_graph.get_operator_info(ref["name"]) or {}
    wiki = info.get("wiki_parameters") or {}
    if parameter_name and not s["parameters"]:
        current = _current_param_code(wiki, parameter_name)
        detail = _find_param_code(wiki, parameter_name) or {}
        for other in [current] if current else detail.get("former_names") or []:
            t = knowledge_graph.parameter_usage_summary(ref, other)
            if t["parameters"]:
                s = t
                s["message"] = (f"'{parameter_name}' is now called '{current}'." if current else
                                f"The examples set '{parameter_name}' under its old name "
                                f"'{other}'.")
                break
    for p in s["parameters"]:
        now = _current_param_code(wiki, p["name"])
        if now:
            p["now_called"] = now
    return s, wiki


def _parameter_usage_short(refs, query: str, parameter_name: Optional[str]) -> dict:
    """find_parameter_usage's default answer: per operator, which
    parameters the examples set, how often, the common values and example ids."""
    summaries = []
    for ref in refs:
        s, wiki = _usage_by_any_name(ref, parameter_name)
        if not s["parameters"]:
            _why_no_usage(ref, s, parameter_name, wiki)
        summaries.append(s)
    first = refs[0]["name"]
    note = (
        "Short form: the parameters the example networks change on this operator "
        "(set_on = how many of its used_in.instances change it), the commonest values "
        "with counts, and up to 3 example ids. One example in full: "
        f"find_operator_examples(operator='{first}', example_id='<example_id>'). "
        "Every hit with its whole example network: compact=false (large; comes in parts).")
    if len(summaries) == 1:
        ans = {"parameter_name": parameter_name, **summaries[0]}
    else:
        names = [r["name"] for r in refs]
        ans = {
            "_resolution": "multi-family",
            "_query": query,
            "_families": [r["family"] for r in refs],
            "message": (f"'{query}' names {len(names)} operators ({', '.join(names)}); "
                        f"this answer covers each of them. Name one (e.g. '{first}') "
                        f"to ask about a single operator."),
            "parameter_name": parameter_name,
            "by_operator": summaries,
        }
    ans["_note"] = note
    # Answer budget: drop the least-used parameters, saying how many and how to ask.
    room = ANSWER_MAX_BYTES - _ENVELOPE_MARGIN
    while _emitted_bytes(ans) > room:
        biggest = max(summaries, key=lambda s: len(s["parameters"]))
        if not biggest["parameters"]:
            break
        drop = max(1, len(biggest["parameters"]) // 4)
        del biggest["parameters"][-drop:]
        biggest["parameters_omitted"] = biggest.get("parameters_omitted", 0) + drop
        biggest["omitted_hint"] = ("The least-used parameters are left out to fit the "
                                   "answer budget; pass parameter_name='<name>' for one.")
    return ans


# --------------------------------------------------------------------------
# Lazy knowledge-base init  (FAST STARTUP — fixes Desktop init timeouts)
# --------------------------------------------------------------------------
# The enhanced graph (~40k nodes) + ChromaDB + sentence-transformers take about
# half a minute to load. Doing that at import blocks the MCP `initialize` handshake,
# so trivial tools (get_server_info) and the client connection itself time out
# in Claude/ChatGPT Desktop — especially with multiple servers contending.
# Fix: resolve bundle paths now (cheap) and DEFER the heavy construction to
# the first KB-dependent tool call via _ensure_kb().
try:
    # Prefer the consolidated alpha KB/ bundle (release-root/KB); fall back to
    # the legacy META_AGENTIC_TOOL/data layout (pre_alpha baseline).
    _kb = _KB_ROOT
    _data = Path(__file__).parent / "data"
    if (_kb / "operators.json").exists():
        enhanced_graph_path = _kb / "knowledge_graph_enhanced.gpickle"
        graphrag_json_path = _kb / "graphrag.json"
        enriched_wiki_path = _kb / "operators.json"
        vectordb_path = _kb / "vector_db"
    else:
        enhanced_graph_path = _data / "td_knowledge_graph_enhanced.gpickle"
        graphrag_json_path = _data / "td_graphrag.json"
        enriched_wiki_path = _data / "wiki_docs" / "td_universal_parsed_enriched.json"
        vectordb_path = _data / "vector_db_merged"
except Exception as e:
    print(f"WARNING: Could not resolve KB paths: {e}", file=sys.stderr)
    enhanced_graph_path = graphrag_json_path = enriched_wiki_path = vectordb_path = Path("___missing___")

# KB identity for get_server_info: SERVER_VERSION is a code constant decoupled
# from the installed KB, and that decoupling has already caused version
# confusion (server reported one version while the KB was another). Surface the
# version of the KB whose files are there next to it (compat.installed_kb: the manifest
# comes with the code, the files with the download). (_KB_ROOT comes from `paths` above.)
_KB_MANIFEST_VERSION = None
_KB_TD_BUILD = None  # informational (the KB's TouchDesigner build pin); never compared
try:
    _kb_manifest = json.loads((_KB_ROOT / "manifest.json").read_text(encoding="utf-8"))
    from compat import installed_kb as _installed_kb  # noqa: E402
    _KB_MANIFEST_VERSION, _KB_TD_BUILD = _installed_kb(_KB_ROOT, _kb_manifest)
except Exception as _e:
    print(f"WARNING: KB manifest unreadable at {_KB_ROOT / 'manifest.json'} ({_e}); "
          f"get_server_info will report kb_version=null", file=sys.stderr)

knowledge_graph = None
hybrid_search = None
# _KB_STATUS values:
#   "pending" | "warming" | "graph_ready" | "ready" | "partial" | "failed"
#   pending  — warmup hasn't started yet
#   warming  — _load_kb() is running, knowledge_graph not loaded yet
#   graph_ready — _load_kb() is still running, but knowledge_graph is loaded
#              (seconds after start) while the search stack (embedding model,
#              vector store, reranker; minutes) is still being built. Graph-only
#              tools answer; _SEMANTIC_TOOLS wait (_kb_wait). Transient:
#              the loader always moves on to ready | partial.
#   ready    — both knowledge_graph AND hybrid_search loaded
#   partial  — knowledge_graph loaded but hybrid_search is None (semantic search
#              unavailable: vector_db missing OR present-but-EMPTY (0 documents —
#              loads "successfully" then returns empty results forever) OR
#              semantic init exception). Graph-only tools still work.
#   failed   — knowledge_graph could not be loaded. No KB tools work.
# _KB_REASON: human-readable detail for partial/failed states. Empty otherwise.
# _DENSE_COUNT: vector-store document count measured at load. None = not measured
#              (pending/warming, vector_db missing, graph failed), 0 = measured
#              empty (the trap above), N>0 = documents counted (healthy, or the
#              search adapter failed to open them: kb_status says which).
#              Surfaced by get_server_info with a dense_count_note.
_KB_STATUS = "pending"
_KB_REASON: str = ""
_DENSE_COUNT: Optional[int] = None
_kb_lock = threading.Lock()  # serializes warm-up thread vs first KB tool call
# How long a question waits for a KB that is loading before it is told to come back
# (ticket 228). Loading takes about half a minute, and some clients give up on a call
# after about 45 s.
KB_WAIT_S = 25.0
_KB_WARMUP_PLANNED = False   # main() is going to load the KB: "pending" ends by itself


def _kb_repair_message(problem: str) -> str:
    """Compose the loud, actionable KB repair message for _KB_REASON.

    The release coordinates come from scripts/vector_db_release.json AT CALL
    TIME — never hardcoded — so the message cannot go stale when a new KB
    release ships (the manifest is the single source; see its _note). Fix-first
    ordering: even a clipped preview of the message shows the repair step.
    Never raises; a missing/unreadable manifest degrades to the generic fix
    line (e.g. a relocated TD_BUILDER_ROOT install without scripts/).
    """
    lines = [
        problem,
        "Fix: run  python scripts/fetch_vector_db.py  from the repo root, "
        "then restart the MCP server.",
    ]
    try:
        manifest = json.loads(
            (_RELEASE_ROOT / "scripts" / "vector_db_release.json")
            .read_text(encoding="utf-8"))
        repo, tag, asset = manifest["repo"], manifest["tag"], manifest["asset"]
        url = manifest.get("url") or (
            f"https://github.com/{repo}/releases/download/{tag}/{asset}")
        lines.append(f"Or download {asset} manually from {url} "
                     f"and extract it into KB/.")
        lines.append(f"Release page: https://github.com/{repo}/releases/tag/{tag}")
    except Exception:
        pass  # generic fix line above already covers it
    return "\n".join(lines)


def _ensure_kb():
    """Build the knowledge graph + unified search on first use (idempotent).

    BLOCKING — used by the warmup thread at startup. Tool handlers use
    _kb_wait() instead, which leaves the server free for other calls while it
    waits and ends in a structured "warming" response at the latest after
    KB_WAIT_S.
    """
    if _KB_STATUS in ("ready", "partial", "failed"):
        return
    with _kb_lock:
        if _KB_STATUS in ("ready", "partial", "failed"):  # double-check after wait
            return
        _load_kb()


async def _kb_wait(needs_semantic: bool = False) -> Optional[Dict[str, Any]]:
    """``_kb_check`` for a tool call: a KB that is still loading is waited for, up to
    KB_WAIT_S, before the call is refused (ticket 228). Other calls are answered
    meanwhile: the server runs each in a task of its own, and this one only sleeps.

    A KB nobody is loading (this module imported by a test or a script) is not waited
    for."""
    began = time.monotonic()
    while True:
        err = _kb_check(needs_semantic)
        if err is None or err["status"] != "kb_warming" \
                or (_KB_STATUS == "pending" and not _KB_WARMUP_PLANNED):
            return err
        left = began + KB_WAIT_S - time.monotonic()
        if left <= 0:
            return {**err, "waited_seconds": KB_WAIT_S,
                    "message": f"This call waited {KB_WAIT_S:g} s. {err['message']}"}
        await asyncio.sleep(min(left, 0.1))


def _kb_check(needs_semantic: bool = False) -> Optional[Dict[str, Any]]:
    """Non-blocking KB readiness check for tool handlers.

    Returns None if the tool can proceed, or a structured error dict
    (status + actionable message) to return to the caller as-is.

    needs_semantic=True means the tool requires hybrid_search (semantic
    vector search) — the _SEMANTIC_TOOLS set (hybrid_search itself, plus
    register_component, whose ingest/reload needs the search adapter); every
    other KB tool only needs the knowledge_graph (graph-only).
    """
    if _KB_STATUS == "ready":
        return None
    if _KB_STATUS == "graph_ready":
        if not needs_semantic:
            return None  # the graph is loaded; exact lookups need nothing else
        return {
            "status": "kb_warming",
            "message": (
                "Semantic search is still loading (usually under a minute "
                "after server start). Exact lookups already work: use "
                "get_operator_info, get_parameter_detail, query_graph, "
                "find_operator_examples now, and retry this call after 30 s. "
                "While the KB is still loading, a live read of the operator is allowed."
            ),
            "retry_after_seconds": 30,
        }
    if _KB_STATUS in ("pending", "warming"):
        return {
            "status": "kb_warming",
            "message": (
                "KB is still loading. Wait and retry after 10 s; exact lookups "
                "answer within seconds of server start, semantic search usually "
                "within a minute. While the KB is still loading, a live read "
                "of the operator is allowed."
            ),
            "retry_after_seconds": 10,
        }
    if _KB_STATUS == "partial":
        if not needs_semantic:
            return None  # graph-only tools still work
        return {
            "status": "kb_partial",
            "message": _KB_REASON,
            "actionable": True,
        }
    # failed
    return {
        "status": "kb_failed",
        "message": _KB_REASON or "KB unavailable; see server stderr.",
        "actionable": True,
    }


def _dense_count_note() -> str:
    """One sentence saying what get_server_info's dense_count (and a null) means now."""
    n, st = _DENSE_COUNT, _KB_STATUS
    if n is None:
        if st in ("pending", "warming", "graph_ready"):
            return ("null: not measured yet, the semantic-search store is still loading; "
                    "ask again in 30 s.")
        if st == "failed":
            return "null: not measured, the KB failed to load; kb_reason says why."
        return ("null: no store to count (vector_db or its chroma.sqlite3 is missing); "
                "semantic search is off. kb_reason says how to fetch it.")
    if n == 0:
        return ("0: the store exists but holds no documents, so semantic search would "
                "find nothing; it is off. kb_reason says how to re-fetch it.")
    if st == "ready":
        return f"{n} documents in the semantic-search store; semantic search is on."
    return (f"{n} documents counted in the store, but semantic search did not start "
            f"(kb_status '{st}'); kb_reason says why and how to repair it.")


def _vector_db_ro_doc_count(vdb):
    """KF1 boot-side probe: td_unified row count via STDLIB read-only sqlite —
    deliberately NOT chromadb (PersistentClient is create-if-missing and holds
    the file open for process life; booting against an absent/empty store
    manufactured the ~188KB stub behind all 3 vector_db kills). Runs before
    anything chromadb-shaped touches the path. Contract mirrors
    scripts/fetch_vector_db.py::_vector_db_doc_count and
    search_docs.chroma_store_doc_count — keep the three in sync:
    None = chroma.sqlite3 absent; 0 = present but empty/unreadable; N>0 rows.
    (stdlib-only so hermetic tests can call/fake it without chromadb.)"""
    import sqlite3
    db = Path(vdb) / "chroma.sqlite3"
    if not db.exists():
        return None
    try:
        with contextlib.closing(
                sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM embeddings e"
                " JOIN segments s ON e.segment_id = s.id"
                " WHERE s.collection ="
                "   (SELECT id FROM collections WHERE name = ?)",
                ("td_unified",),
            ).fetchone()[0]
    except Exception:
        return 0


def _load_kb():
    """One-time KB + search construction. Always runs under _kb_lock.

    Sets _KB_STATUS to one of: ready | partial | failed (passing through
    warming -> graph_ready on the way; graph_ready opens the graph-only tools
    while the search stack is still building). Sets _KB_REASON
    with an actionable message for partial/failed states so callers can
    surface a useful next step instead of a confusing AttributeError.
    """
    global knowledge_graph, hybrid_search, _KB_STATUS, _KB_REASON, _DENSE_COUNT
    _KB_STATUS = "warming"
    _DENSE_COUNT = None
    # CRITICAL stdout-pollution guard: KB/search submodules
    # (UnifiedGraphQuery / UnifiedSearchAdapter / sentence-transformers /
    # chromadb) emit bare print() progress like "🔍 Loading ..." to stdout.
    # main() keeps the JSON-RPC channel private, so in the server such a print
    # already goes to stderr; this swap covers a process that imports this
    # module with its own stdout in place (tests, scripts).
    _saved_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        # --- pre-flight: check files exist before construction so we can give
        # actionable error messages instead of opaque construction failures ---
        if not enhanced_graph_path.exists():
            _KB_STATUS = "failed"
            _KB_REASON = _kb_repair_message(
                f"Knowledge graph file not found at {enhanced_graph_path}."
            )
            print(f"WARNING: {_KB_REASON}", file=sys.stderr)
            return
        if not graphrag_json_path.exists():
            # graphrag.json is OPTIONAL, not a boot blocker. UnifiedGraphQuery wraps
            # its load in try/except and runs ENRICHED-ONLY (operators.json supersedes
            # the wiki dump for params/identity). The v0.2 KB ships WITHOUT the ~58MB
            # graphrag.json, so a fresh install must still boot — warn and continue.
            # (The gpickle check above stays fatal: the enhanced graph IS required.)
            print(
                f"INFO: graphrag.json not found at {graphrag_json_path}; running "
                f"enriched-only (operators.json). Expected for a v0.2 KB bundle.",
                file=sys.stderr,
            )

        # --- load knowledge_graph (required) ---
        try:
            print("Loading unified knowledge graph (wiki + examples)", file=sys.stderr)
            knowledge_graph = UnifiedGraphQuery(
                graphrag_json_path=str(graphrag_json_path),
                enhanced_graph_path=str(enhanced_graph_path),
                enriched_wiki_path=str(enriched_wiki_path),
            )
            print(f"Loaded unified TD knowledge graph with {len(knowledge_graph.nodes)} nodes", file=sys.stderr)
            # Open the graph-only tools now (ticket: exact lookups waited minutes
            # on the search stack below). Safe while the search half is still
            # building: graph-only handlers read only knowledge_graph, which is
            # complete here; hybrid_search stays None until it passes the health
            # gate. The stdout->stderr swap above does not reach tool answers —
            # stdio_server wrapped the real stdout's buffer at startup, before
            # this thread runs — and any stray handler print lands on stderr.
            _KB_STATUS = "graph_ready"
        except Exception as e:
            _KB_STATUS = "failed"
            _KB_REASON = (
                f"Knowledge graph init error: {e}. "
                f"Check server stderr for the full traceback. "
                f"Common causes: corrupt gpickle file, mismatched Python version, "
                f"missing networkx/numpy. Try reinstalling: `pip install -e \".[api,dev]\"`."
            )
            print(f"WARNING: {_KB_REASON}", file=sys.stderr)
            import traceback
            traceback.print_exc()
            return

        # --- load hybrid_search (optional — degrade to partial, not failed) ---
        if not vectordb_path.exists():
            _KB_STATUS = "partial"
            _KB_REASON = _kb_repair_message(
                f"Semantic search unavailable: vector DB missing at "
                f"{vectordb_path}. Graph tools still work."
            )
            print(f"WARNING: {_KB_REASON}", file=sys.stderr)
            return
        # KF1 refuse-before-create: probe the store READ-ONLY before any
        # chromadb construction. A PersistentClient pointed at a dir whose
        # chroma.sqlite3 is missing/empty CREATES a bare stub store in its
        # place — this boot path racing an empty/mid-restore vector_db is the
        # confirmed root cause of the machine's 3 vector_db kills. Refuse to
        # construct and leave the directory byte-untouched.
        _ro_count = _vector_db_ro_doc_count(vectordb_path)
        if not _ro_count:
            _KB_STATUS = "partial"
            _DENSE_COUNT = _ro_count
            _KB_REASON = _kb_repair_message(
                f"Semantic search unavailable: vector DB at {vectordb_path} "
                + ("has no Chroma store (chroma.sqlite3 missing)"
                   if _ro_count is None else
                   "is EMPTY (0 td_unified documents, measured read-only)")
                + " — REFUSING to open it: a chromadb open would create a bare"
                  " stub store in its place. Graph tools still work."
            )
            print(f"WARNING: {_KB_REASON}", file=sys.stderr)
            return
        try:
            _adapter = UnifiedSearchAdapter(
                graph_path=str(enhanced_graph_path),
                vectordb_path=str(vectordb_path),
                use_legacy=False,
                # W7: auto-on user-component search on the live server (a no-op
                # until the first register_component commit creates the store).
                # Every eval/gate adapter passes user_search=False explicitly.
                user_search=True,
                # operators.json is parsed once: the graph above has read it
                operators_from=knowledge_graph,
            )
        except Exception as e:
            _KB_STATUS = "partial"
            # The store WAS measured (read-only, above); keep that count rather
            # than leaving null, which reads as "never measured".
            _DENSE_COUNT = _ro_count
            _KB_REASON = _kb_repair_message(
                f"Semantic search init error: {e}. Graph tools still work. "
                f"Check server stderr for the full traceback. The most common "
                f"cause is an incomplete or corrupt KB extract."
            )
            print(f"WARNING: {_KB_REASON}", file=sys.stderr)
            import traceback
            traceback.print_exc()
            return
        # HEALTH GATE: an empty vector store constructs "successfully" and then
        # returns empty semantic_results forever — dir-existence alone said
        # "ready" while hybrid_search was useless (a trap this machine actually
        # hit). Gate on the measured document count, and publish the adapter to
        # the module global only after it passes, so un-gated readers
        # (get_server_info) never see a doomed adapter.
        _DENSE_COUNT = getattr(getattr(_adapter, "vector_search", None),
                               "doc_count", None)
        if not _DENSE_COUNT:
            _KB_STATUS = "partial"
            _KB_REASON = _kb_repair_message(
                f"Vector DB at {vectordb_path} is EMPTY (documents: "
                f"{_DENSE_COUNT!r}) — semantic search would return no results. "
                f"Graph tools still work."
            )
            print(f"WARNING: {_KB_REASON}", file=sys.stderr)
            return
        hybrid_search = _adapter
        print("Loaded unified search", file=sys.stderr)
        _KB_STATUS = "ready"
        _KB_REASON = ""
    finally:
        sys.stdout = _saved_stdout

# D2 (harness item 3b): the single-sourced non-negotiables are passed as the
# server's always-on `instructions=` channel (delivered verbatim on Claude Code /
# cowork; see docs/NON_NEGOTIABLES.md). SCOPE FOLLOWS TOOLS SERVED: this offline
# `td-builder` server serves no live tools (TD_LIVE_ENABLED is pinned off — the 24
# live tools live only on td-builder-live), so scope_for_server() resolves to the
# offline scope ([always] rules only). The helper stays the single scope-follows-
# tools source: a server that DID serve the live tools would ship the live scope,
# incl. the catastrophic-silent rules (GLSL-invisible, next-frame-reads). The
# loader fails soft to a baked-in minimal string, so a partial install still starts.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # MCP/ (for server_instructions)
from server_instructions import load_instructions, scope_for_server  # noqa: E402
# D4 feedback spine (opt-in, local-only). Pure module; a cheap no-op when the flag
# is off. MCP/ is on sys.path (inserted just above), same as server_instructions.
import feedback_classify  # noqa: E402
from feedback import feedback_recorded  # noqa: E402

# TD_LIVE_ENABLED is pinned False on this offline server (co-load removed), so this
# always resolves to scope_for_server(False) -> "offline". The True branch is
# production-unreachable here by design but retained as canary-tested defensive code
# (test_scope_follows_tools_served) for any future live-serving server.
_NON_NEGOTIABLES = load_instructions(
    _RELEASE_ROOT, scope=scope_for_server(bool(TD_LIVE_ENABLED and TD_LIVE_TOOLS)))
app = Server("touchdesigner-mcp-server", instructions=_NON_NEGOTIABLES)

SERVER_NAME = "touchdesigner-mcp-server"
SERVER_VERSION = "0.3.0"

# Server <-> KB version-compat check (Wave 5). Computed here because it needs both
# SERVER_VERSION (just defined) and the KB manifest version/td_build (loaded above).
# WARN-not-fail: a version-mismatched KB still boots (degraded). Policy + semver-minor
# comparison live in compat.py; the result is surfaced in get_server_info.compat.
from compat import compat_status as _compat_status  # noqa: E402
_COMPAT = _compat_status(SERVER_VERSION, _KB_MANIFEST_VERSION, _KB_TD_BUILD)
if _COMPAT["compatible"] is False:
    print(f"WARNING: KB/server version mismatch, running degraded. {_COMPAT['what_to_do']} "
          f"(get_server_info.compat has details)", file=sys.stderr)

# Tools that need the heavy knowledge graph / vector search. Only these
# trigger the one-time _ensure_kb() lazy load; everything else (get_server_info,
# live-TD, validate/convert/build, spawn_*, expert prompts) stays instant.
_KB_DEPENDENT_TOOLS = {
    "hybrid_search", "get_operator_info", "query_graph", "list_pop_operators",
    "find_operator_examples", "find_operator_combination", "find_parameter_usage",
    "find_similar_networks", "get_parameter_detail", "get_network_patterns",
    "register_component",
}

# Tools that require the SEMANTIC half (hybrid vector search), not just the
# knowledge graph: a partial-KB install must return the structured `kb_partial`
# envelope for these instead of an unstructured crash (W7 #31/#43).
_SEMANTIC_TOOLS = {"hybrid_search", "register_component"}


def _build_menu_options(param: Dict[str, Any]) -> List[Dict[str, str]]:
    """Zip menuNames + menuLabels into [{code, label}, ...] for menu parameters.

    The enriched wiki stores menu choices as two parallel arrays — menuNames
    (the code used in .par files and Python) and menuLabels (the human-facing
    display label). Returns [] if neither field is populated. Falls back to a
    legacy `options` field if some record uses that shape.
    """
    names = param.get("menuNames") or []
    labels = param.get("menuLabels") or []
    if not names and not labels:
        legacy = param.get("options") or []
        return legacy if isinstance(legacy, list) else []
    n = max(len(names), len(labels))
    return [
        {
            "code":  names[i]  if i < len(names)  else (labels[i] if i < len(labels) else ""),
            "label": labels[i] if i < len(labels) else (names[i]  if i < len(names)  else ""),
        }
        for i in range(n)
    ]


_COMPOUND_LEAF_LETTER_SUFFIXES = ("x", "y", "z", "w", "r", "g", "b", "a")


def _strip_compound_leaf_suffix(name: str):
    """Return the candidate compound-parent code for a leaf-looking miss, or None.

    Only strips ONE trailing letter-suffix (x/y/z/w/r/g/b/a) or a trailing digit run
    (1-4), and only if >=2 chars remain, so short/ambiguous codes are left alone. Used
    ONLY as a fallback after an exact-match miss (get_parameter_detail), so it can never
    regress a currently-working lookup.
    """
    if not name or len(name) < 3:
        return None
    if name[-1] in _COMPOUND_LEAF_LETTER_SUFFIXES:
        return name[:-1]
    stripped = name.rstrip("1234")
    if stripped != name and len(stripped) >= 2:
        return stripped
    return None


# W-C — param family collapse (applied BEFORE the hydration cap). TD serializes a
# transform as the tuplet codes t/r/s/p (+ a uniform ``scale``); some ops/pages use
# the split tx/ty/tz form. Either way, folding them — and other standard component
# triplets/quads (xyz / rgba) and the boilerplate Common page — into ONE
# self-describing entry each means the ``cap`` slots carry DISTINGUISHING params
# instead of 13 near-identical transform components. True counts are never touched.
_TRANSFORM_MEMBERS = {
    "t", "r", "s", "p", "scale",                       # tuplet form (TD ground truth)
    "tx", "ty", "tz", "rx", "ry", "rz",                # split form (some wiki/pages)
    "sx", "sy", "sz", "px", "py", "pz",
}
_TRANSFORM_LABEL = "3D transform (t/r/s/p, scale)"
_XYZ_SUFFIXES = ("x", "y", "z", "w")
_RGBA_SUFFIXES = ("r", "g", "b", "a")
_COMMON_LABEL = "Common page params"

# W-C addendum — TD sequence-block params: <prefix><N><suffix>, e.g. GLSL uniform
# blocks (vec0name/vec0type/vec0valuex..w, vec1...), Attribute POP (att0name/
# att0val), Constant CHOP (name0/value0/name1...), Dimension POP (dim0num),
# multi-input refs (input0pop/input1pop). One generic rule folds a whole sequence
# into a single reconstructible entry instead of N*fields hydration slots.
_SEQ_RE = re.compile(r"^([a-z]{2,}?)(\d+)([a-z0-9]*)$")


def _sequence_label(prefix: str, idxs: list, sufs: list) -> str:
    """Compact, reconstructible label for a sequence block, e.g.
    ``vec[0-15]{name,type,valuex,valuey,valuez,valuew}`` or ``name[0-3]``."""
    lo, hi = min(idxs), max(idxs)
    rng = f"[{lo}]" if lo == hi else f"[{lo}-{hi}]"
    fields = [s for s in sufs if s]
    shown = ",".join(fields[:8]) + (f",+{len(fields) - 8} more" if len(fields) > 8 else "")
    return f"{prefix}{rng}" + (f"{{{shown}}}" if fields else "")


def _collapsed_descriptor(label: str, members: list) -> dict:
    """A self-describing stand-in for a collapsed param family — lists the member
    codes so nothing is hidden (the caller can still get_parameter_detail any one).
    Big sequence blocks list a bounded sample: the label already encodes the full
    prefix/index-range/field pattern, so every member code is reconstructible."""
    d = {
        "collapsed_family": label,
        "member_count": len(members),
        "note": (
            f"{len(members)} related params folded into one entry to conserve "
            f"hydration slots; call get_parameter_detail for any member."
        ),
    }
    if len(members) <= 12:
        d["members"] = list(members)
    else:
        d["members_sample"] = list(members[:6])
    return d


def _collapse_param_families(items: list) -> list:
    """Collapse known parameter families in an ordered ``[(code, value), ...]`` list.

    Groups (priority order, each code joins at most one): the 3D transform tuplet/
    split set + uniform scale; sequence blocks ``<prefix><N><suffix>`` (GLSL uniform
    vec-blocks, att0name/att0val, name0/value0, input0pop, ...); generic component
    triplets/quads (``<base>{x,y,z,w}`` and colorish ``<base>{r,g,b,a}`` with r+g+b
    present); and — last, over whatever is left — params on the Common page. A group
    must have >=2 members to collapse (folding one adds no value). Order is
    preserved; each collapsed group is emitted at its first member's position.
    Returns the input unchanged when nothing groups.
    """
    items = list(items)
    codes = [c for c, _ in items]
    lower = {c: str(c).lower() for c in codes}

    assigned: dict = {}            # code -> group label
    members_by_group: dict = {}    # group label -> [codes in order]
    seq_labels: set = set()        # labels that are TD sequence blocks

    # 1. Transform tuplet/split + uniform scale (fold only with >=2 members AND at
    #    least one real t/r/s/p component, so a lone "scale" is never swallowed).
    transform = [c for c in codes if lower[c] in _TRANSFORM_MEMBERS]
    real = [c for c in transform if lower[c] != "scale"]
    if len(transform) >= 2 and len(real) >= 1:
        for c in transform:
            assigned[c] = _TRANSFORM_LABEL
        members_by_group[_TRANSFORM_LABEL] = transform

    # 2. Sequence blocks (<prefix><N><suffix>) — runs BEFORE the xyz/rgba buckets so
    #    vec0valuex folds into the vec-block, not a spurious "vec0value (xyz)" group.
    #    A prefix qualifies with >=2 distinct indices (a real sequence) OR one index
    #    but >=2 field suffixes (wiki pages often document only block 0, e.g.
    #    att0name/att0val). A lone indexed code never folds.
    seq_buckets: dict = {}
    for c in codes:
        if c in assigned:
            continue
        m = _SEQ_RE.match(lower[c])
        if m:
            prefix, idx, suf = m.group(1), int(m.group(2)), m.group(3)
            seq_buckets.setdefault(prefix, []).append((c, idx, suf))
    for prefix, entries in seq_buckets.items():
        idxs = sorted({idx for _, idx, _ in entries})
        sufs = []
        for _, _, s in entries:
            if s not in sufs:
                sufs.append(s)
        if len(entries) < 2 or (len(idxs) < 2 and len(sufs) < 2):
            continue
        label = _sequence_label(prefix, idxs, sufs)
        group = [c for c, _, _ in entries]
        for c in group:
            assigned[c] = label
        members_by_group[label] = group
        seq_labels.add(label)

    # 3. Generic component groups by <base><suffix>.
    xyz_buckets: dict = {}
    rgba_buckets: dict = {}
    for c in codes:
        if c in assigned:
            continue
        cl = lower[c]
        if len(cl) < 2:
            continue
        base, suf = cl[:-1], cl[-1]
        if suf in _XYZ_SUFFIXES:
            xyz_buckets.setdefault(base, []).append(c)
        elif suf in _RGBA_SUFFIXES:
            rgba_buckets.setdefault(base, []).append(c)
    for base, group in xyz_buckets.items():
        if len(group) >= 2:
            present = {lower[c][-1] for c in group}
            label = f"{base} ({''.join(s for s in _XYZ_SUFFIXES if s in present)})"
            for c in group:
                assigned[c] = label
            members_by_group[label] = group
    for base, group in rgba_buckets.items():
        sufs = {lower[c][-1] for c in group}
        if len(group) >= 2 and {"r", "g", "b"} <= sufs:   # require a real color (r+g+b)
            label = f"{base} ({''.join(s for s in _RGBA_SUFFIXES if s in sufs)})"
            for c in group:
                assigned[c] = label
            members_by_group[label] = group

    # 4. Common-page params (optional): fold the boilerplate common page into one.
    common = []
    for c, v in items:
        if c in assigned:
            continue
        page = str(v.get("page") or "").strip().lower() if isinstance(v, dict) else ""
        if page == "common":
            common.append(c)
    if len(common) >= 2:
        for c in common:
            assigned[c] = _COMMON_LABEL
        members_by_group[_COMMON_LABEL] = common

    if not assigned:
        return items

    out = []
    emitted: set = set()
    for c, v in items:
        label = assigned.get(c)
        if label is None:
            out.append((c, v))
        elif label not in emitted:
            emitted.add(label)
            desc = _collapsed_descriptor(label, members_by_group[label])
            if label in seq_labels:
                desc["sequenced"] = True
                desc["note"] += (
                    " TD sequence block: the live op replicates these fields per"
                    " index (the wiki typically documents block 0 only)."
                )
            out.append((label, desc))
    return out


def _hydrate_hit_params(result: dict, full_info: dict, compact: bool,
                        cap: int = PARAM_HYDRATE_CAP) -> None:
    """Attach bounded parameter data from ``full_info`` onto a hybrid_search hit.

    Always stamps the TRUE counts (``parameter_count``/``ground_truth_param_count``)
    and ``parameter_names`` — the full post-collapse name list (plain codes literally,
    families/sequences as reconstructible labels) so every param is visible in BOTH
    modes. ``compact=True`` omits the (large) per-hit ``parameters`` dict entirely;
    otherwise known param families are collapsed (W-C) and the result is capped to
    ``cap`` items, with ``parameters_capped`` flagging any POST-collapse truncation.
    Mutates ``result`` in place. No-op when ``full_info`` carries no ``wiki_parameters``.
    """
    if not full_info or 'wiki_parameters' not in full_info:
        return
    wiki_params = full_info['wiki_parameters']
    if isinstance(wiki_params, dict):
        items = list(wiki_params.items())
        full_count = len(items)
    elif isinstance(wiki_params, list):
        items = wiki_params
        full_count = len(items)
    else:
        return
    result['parameter_count'] = full_count
    if full_info.get('ground_truth_param_count'):
        result['ground_truth_param_count'] = full_info['ground_truth_param_count']
    # Collapse families BEFORE the cap so the slots carry distinguishing params. The
    # TRUE full_count above is left untouched; parameters_capped reflects whether the
    # post-collapse list was still longer than the cap (i.e. genuinely truncated).
    if isinstance(wiki_params, dict):
        pairs = items
    else:
        pairs = [
            ((p.get('name') or p.get('code') or str(i)) if isinstance(p, dict) else str(i), p)
            for i, p in enumerate(items)
        ]
    collapsed = _collapse_param_families(pairs)
    # W-C addendum: EVERY param name is visible pre-hydration, in BOTH modes — plain
    # codes literally, families/sequences as reconstructible labels (the cap below
    # only bounds the hydrated detail, never name visibility).
    result['parameter_names'] = [c for c, _ in collapsed]
    if compact:
        result.pop('parameters', None)
        return
    if isinstance(wiki_params, dict):
        result['parameters'] = dict(collapsed[:cap])
    else:
        result['parameters'] = [v for _, v in collapsed[:cap]]
    if len(collapsed) > cap:
        result['parameters_capped'] = True


def _lifecycle_warning(name: str, info: dict) -> str:
    """One sentence for an operator TouchDesigner no longer creates, or '': the core of
    what td_validate and td_build_project say of a design that holds one (ticket 278)."""
    from core.op_types import lifecycle_sentence
    return lifecycle_sentence(name, info.get("lifecycle"), info.get("successor"))


def _is_group(p: dict) -> bool:
    """One row in TouchDesigner's dialog that stands for several parameters
    (Rectangle POP ``size``: ``sizeu``, ``sizev``). ``op.par`` has only those."""
    return bool(p.get("tuple_group") and p.get("tuple_components"))


def _param_type(p: dict) -> str:
    """A documented parameter's type; "group" for a dialog row of several."""
    return p.get("type") or ("group" if _is_group(p) else "unknown")


def _starts_elsewhere(p: dict):
    """(declared default, starting value, where it points) in words, for a parameter that a
    new operator does not start at its declared default; None where the KB does not say so.

    The KB's `starts_at` holds `val` or `expr`, and `points_at` when the value names an
    operator (kb_build/README.md). No field says nothing: the device and window operators
    were not measured."""
    starts = p.get("starts_at")
    if not isinstance(starts, dict) or not ("val" in starts or "expr" in starts):
        return None

    def words(v):
        return repr(v) if isinstance(v, str) else json.dumps(v)

    where = ""
    if starts.get("points_at"):
        names = {"own_operators": "an operator inside the component itself",
                 "touchdesigner": "a component built into TouchDesigner",
                 }.get(starts["points_at"], "an operator")
        where = f" It names {names}, which a built file may not hold."
    return (words(p.get("default")),
            words(starts["val"]) if "val" in starts else f"the expression {starts['expr']}",
            where)


def _starts_build() -> str:
    """The TouchDesigner build the starting values were read on, as people know it
    ("2025.33550"); "" when the KB does not name one."""
    build = getattr(knowledge_graph, "starts_measured_on", "") or ""
    return build.removeprefix("099.")


def _default_note(p: dict) -> dict:
    """get_parameter_detail's line beside `default`, or nothing."""
    found = _starts_elsewhere(p)
    if not found:
        return {}
    default, start, where = found
    build = _starts_build()
    measured = f" (measured on TouchDesigner {build})" if build else ""
    return {"default_note": f"Declared default {default}; a new operator starts at "
                            f"{start}{measured}.{where}"}


# The KB's `file_style` (TouchDesigner's own style word) in the words of an answer.
_FILE_STYLE_SAYS = {"File": "takes a file", "Folder": "takes a folder",
                    "FileSave": "names a file the operator writes"}


def _file_note(p: dict) -> Optional[str]:
    """What a parameter that names a file or a folder takes; None for any other, and for
    every parameter of a KB without the field."""
    return _FILE_STYLE_SAYS.get(str(p.get("file_style")))


def _params_meant(wiki_params, name: Optional[str]):
    """(codes, old): the parameters ``name`` can mean, and whether by an old name of theirs.

    A name spelled exactly so wins, a current one before an old one. Only when there is
    none does case not count. Several codes: the name fits them all (Annotate COMP has
    `opviewer` and `Opviewer`), and the caller says so instead of taking the first."""
    if not name:
        return [], False
    current = [(c, c) for c in _param_codes_of(wiki_params)]
    former = [(o, c) for c, p in _param_records(wiki_params) for o in p.get("former_names") or []]
    for spelled in (str, str.lower):
        for names, old in ((current, False), (former, True)):
            codes = list(dict.fromkeys(c for n, c in names if spelled(n) == spelled(name)))
            if codes:
                return codes, old
    return [], False


def _find_param_code(wiki_params, code: str, operator: str = ""):
    """The parameter ``code`` names in a wiki_parameters dict OR list (`_params_meant`).

    Returns the same ``param_detail`` dict shape get_parameter_detail serializes today,
    or None on a miss, for an old name, and for a name that fits several parameters.
    ``operator``, its name, tells a menu the computer fills from one that only sounds so.
    """
    codes, old = _params_meant(wiki_params, code)
    if old or len(codes) != 1:
        return None
    [found] = codes

    def _detail(found_code, p):
        if isinstance(p, dict):
            return {
                "code": found_code,
                "name": p.get("display_name", found_code),
                "type": _param_type(p),
                **({"file_note": _file_note(p)} if _file_note(p) else {}),
                "description": p.get("description", "No description available"),
                "section": p.get("section", ""),
                "default": p.get("default"),
                **_default_note(p),
                "options": _build_menu_options(p),
                "range": p.get("range"),
                # Hard limits only (TouchDesigner clamps outside them).
                **{k: p[k] for k in ("min", "max") if p.get(k) is not None},
                # Set these, not the group's own name.
                **({"members": p["tuple_components"]} if _is_group(p) else {}),
                **({"former_names": p["former_names"]} if p.get("former_names") else {}),
                **({"machine_menu": True,
                    "options_note": machine_filled.look_up_note(found_code)}
                   if machine_filled.is_one(operator, found_code, p)
                   and not p.get("menuNames") else {}),
            }
        return {"code": found_code, "value": str(p)}

    if isinstance(wiki_params, dict):
        return _detail(found, wiki_params[found])
    return next(_detail(c, p) for c, p in _param_records(wiki_params) if c == found)


def _param_records(wiki_params) -> list:
    """(code, record) of a wiki_parameters dict OR list."""
    items = (wiki_params.items() if isinstance(wiki_params, dict) else
             [(p.get("code", p.get("name", "")), p) for p in wiki_params or []
              if isinstance(p, dict)])
    return [(c, p) for c, p in items if isinstance(p, dict)]


def _starting_values(wiki_params) -> dict:
    """The short get_operator_info's list: the parameters a new operator does not start at
    their declared default, each with both values."""
    out = {}
    for code, p in _param_records(wiki_params):
        found = _starts_elsewhere(p)
        if found:
            default, start, where = found
            out[code] = f"{start} (declared default {default})" + (f".{where}" if where else "")
    return out


def _param_by_any_name(wiki_params, name: Optional[str], operator: str = ""):
    """(detail or None, compound parent also looked for or None): the parameter ``name``
    names, under its own name, an old one, or as a component of a compound parameter."""
    detail = _find_param_code(wiki_params, name, operator)
    if detail is not None:
        return detail, None
    # An old name TouchDesigner still accepts: answer with the current one.
    current = _current_param_code(wiki_params, name)
    if current:
        detail = _find_param_code(wiki_params, current, operator)
        detail["requested_parameter"] = name
        detail["_note"] = (
            f"'{name}' is now called '{current}'. Use '{current}': "
            f"TouchDesigner still accepts the old name, but what it means and its "
            f"menu words can differ.")
        return detail, None
    if len(_params_meant(wiki_params, name)[0]) > 1:
        return None, None
    # The compound-parent fallback: TD exposes compound params (color, pt0pos, vec0value,
    # ...) as per-component leaves (pt0posx/y/z, colorr/g/b/a) that have no separate KB
    # entry. Retry against the stripped parent and, on a hit, annotate the response as a
    # heuristic leaf match.
    candidate = _strip_compound_leaf_suffix(name)
    detail = _find_param_code(wiki_params, candidate, operator) if candidate else None
    if detail is not None:
        detail["requested_parameter"] = name
        detail["leaf_of_compound"] = True
        detail["_note"] = (
            f"'{name}' has no separate KB entry; TouchDesigner "
            f"exposes it as a component (.x/.y/.z/.w or .r/.g/.b/.a or "
            f"numeric) of the compound parameter '{candidate}'. Showing the "
            f"parent's details -- the per-component default/range is not "
            f"tracked separately yet."
        )
    return detail, candidate


def _param_of_a_later_block(wiki_params, name: Optional[str], operator: str = ""):
    """The parameter ``name`` of block N ('const3value') from the KB's entry of block 0, or
    None where the operator has no such repeating block or block 0 no such field."""
    block = repeating_blocks.block_of(_param_records(wiki_params), name)
    if block is None or block.number == 0:
        return None
    detail, _ = _param_by_any_name(wiki_params, block.first, operator)
    if detail is None:
        return None
    entry, more = detail["code"], detail.pop("_note", "")
    detail.pop("default_note", None)          # read on a new operator, so of block 0
    detail["code"] = block.rename(entry)
    for key in ("requested_parameter", "options_note"):
        if key in detail:
            detail[key] = block.rename(detail[key])
    if "members" in detail:
        detail["members"] = [block.rename(m) for m in detail["members"]]
    n, seq = block.number, block.sequence
    detail["_note"] = (
        f"Block {n} of the repeating block '{seq}', from the entry of block 0 ('{entry}'), "
        f"its default included. The operator has block {n} once op('x').seq.{seq}.numBlocks "
        f"is {n + 1} or more." + (f" {block.rename(more)}" if more else ""))
    return detail


def _count_of_blocks(wiki_params, operator_name: str, name: Optional[str]) -> Optional[dict]:
    """The answer for 'numconst' and 'numblocks', which are no parameters: the sequence
    and where its number of blocks is read and set. None where the operator has none."""
    records = _param_records(wiki_params)
    seqs = repeating_blocks.count_meant(records, name)
    if not seqs:
        return None
    blocks, entries = repeating_blocks.sequences(records), dict(records)
    return {
        "found": False, "requested_parameter": name,
        "sequences": {s: {**({"about": entries[s]["description"]}
                             if (entries.get(s) or {}).get("description") else {}),
                          "block_0": blocks[s],
                          "number_of_blocks": f"op('x').seq.{s}.numBlocks"} for s in seqs},
        "_note": (f"{operator_name} has no parameter '{name}': the number of repeating blocks "
                  f"belongs to the sequence. Read or set it in Python: "
                  f"op('x').seq.{seqs[0]}.numBlocks = 3 gives blocks 0, 1 and 2.")}


def _current_param_code(wiki_params, old: Optional[str]) -> Optional[str]:
    """What TouchDesigner calls a parameter it renamed: 'inset' on an Extrude POP is
    'taper'. None when ``old`` is not a former name on this operator, or one of several
    parameters."""
    codes, is_old = _params_meant(wiki_params, old)
    return codes[0] if is_old and len(codes) == 1 else None


def _param_codes_of(wiki_params) -> list:
    """The parameter codes of a wiki_parameters dict OR list (the shapes _find_param_code reads)."""
    if isinstance(wiki_params, dict):
        return [c for c in wiki_params if c]
    if isinstance(wiki_params, list):
        return [c for c in (p.get("code", p.get("name", "")) for p in wiki_params
                            if isinstance(p, dict)) if c]
    return []


def _edit_distance(a: str, b: str) -> int:
    """Edit distance counting a swap of two neighbouring letters as one edit."""
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if (prev2 is not None and i > 1 and j > 1
                    and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]):
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[len(b)]


def _nearest_param_codes(wiki_params, guess: str, limit: int = 5) -> list:
    """Up to ``limit`` of the operator's own parameter codes nearest to ``guess``.

    Used only after get_parameter_detail misses. Every result is drawn from the
    operator's parameter list, never built from the guess. Four kinds of near, in
    this order (the second and third are ticket 224):
      1. a small edit distance (one letter dropped, doubled or swapped; two for
         longer names): 'outputresolutoin' -> 'outputresolution';
      2. the fields of a repeating block with the number behind them, as older versions
         had it: 'value0' -> 'const0value';
      3. a shared opening of at least 4 letters and half the guess: 'sampler0top'
         -> the 'sampler0...' block, 'size1' -> 'size...' names, 'resolutionh' ->
         'resolution';
      4. a shared ending of the same measure: 'fillcolorr' -> 'fontcolorr'.
    Returns [] when nothing is near; the caller then says how many names exist.
    """
    if not guess:
        return []
    g = guess.lower()
    max_edits = 1 if len(g) <= 5 else 2
    by_edit, by_prefix, by_end = [], [], []
    for code in _param_codes_of(wiki_params):
        c = code.lower()
        if c == g:
            continue
        shared = len(os.path.commonprefix([c, g]))
        d = _edit_distance(g, c) if abs(len(c) - len(g)) <= max_edits else max_edits + 1
        if d <= max_edits:
            by_edit.append((d, -shared, code))
        elif shared >= 4 and shared * 2 >= len(g):
            by_prefix.append((-shared, abs(len(c) - len(g)), code))
        else:
            end = len(os.path.commonprefix([c[::-1], g[::-1]]))
            if end >= 4 and end * 2 >= len(g):
                by_end.append((-end, -shared, abs(len(c) - len(g)), code))
    in_block = repeating_blocks.fields_in(_param_records(wiki_params), guess)
    ranked = ([code for *_, code in sorted(by_edit)] + in_block
              + [code for *_, code in sorted(by_prefix)] + [code for *_, code in sorted(by_end)])
    return list(dict.fromkeys(ranked))[:limit]


# ---------------------------------------------------------------------------
# Build core + async job registry (Round-3 Stream 3, R2-A)
# ---------------------------------------------------------------------------
# Shared by the synchronous td_build_project path and the opt-in async path. The background
# pattern mirrors the KB warm-up thread: a daemon thread, a lock, and a module-level state
# dict keyed by job id, polled via the td_build_status tool.
_build_jobs = {}            # job_id -> {status, result?/error?, started, finished?}
_build_lock = threading.Lock()


def _prune_build_jobs(limit=50):
    """Keep the registry bounded (oldest-first eviction). Call under _build_lock."""
    if len(_build_jobs) > limit:
        oldest = sorted(_build_jobs.items(), key=lambda kv: kv[1].get("started", 0))
        for jid, _ in oldest[:len(_build_jobs) - limit]:
            _build_jobs.pop(jid, None)


def _type_refusal(design: Dict) -> Optional[dict]:
    """The build's type check (design_build.type_refusal), with this server's stack."""
    return type_refusal(design, _converter, _validator)


_VALIDATE_NOT_LISTED = (
    "The lists stop where the answer would pass the answer budget of {limit} bytes, "
    "errors first. total_errors and total_warnings count every finding. Fix the listed "
    "ones and run td_validate again to see the rest.")


def _shortened(finding: dict, longest: int) -> dict:
    """The finding, its message and its place (``location``) each at most ``longest`` bytes
    as JSON: the start, how long it was, and the end. The end is kept because the reason
    can stand there: the schema stage writes the value it refuses and then what is wrong
    with it. The place holds the design's own names, so it can be as long as they are."""
    def cut(text: str, room: int, end: bool) -> str:
        text = text[-room:] if end else text[:room]
        while (size := len(json.dumps(text)) - 2) > room:    # a letter can take 12 bytes
            keep = len(text) * room // size
            text = text[-keep:] if end else text[:keep]
        return text

    for part, name in (("message", "message"), ("location", "place")):
        text = finding.get(part)
        if not text or len(json.dumps(text)) <= longest:
            continue
        mark = f" ... [shortened: the {name} has {len(text)} characters] ... "
        room = longest - len(mark) - 2
        finding = {**finding, part: (cut(text, room * 3 // 4, end=False) + mark
                                     + cut(text, room // 4, end=True))}
    return finding


def _validate_lists_that_fit(answer: dict) -> dict:
    """td_validate's answer with its two lists held to the answer budget (ticket 150).

    An answer that fits ``ANSWER_MAX_BYTES`` comes back as it is. A longer one keeps
    ``valid``, the totals and the stage results whole and true, lists the findings that
    fit, every error before any warning and each list in its order, and says in
    ``not_listed`` how many more errors and warnings there are. How many fit is measured
    on the answer itself, so it follows the budget: 400 operators of a type that does not
    exist answered with 62 KB, where a session reads 24,576 bytes whole and the client
    cuts the rest in the middle. One finding is shaped by ``api.validate.validate_finding``
    (``_validate_finding`` here), which the command line uses too.

    In such an answer no message and no place takes more than a sixteenth of the budget
    (1,536 bytes; 400 at the least): a longer one is ``_shortened`` (tickets 206 and 243). A
    Table DAT with 900 rows under ``params`` has one error of 30 KB, and a shader written as
    a key a place as long. It was left out, and every error after it with it: ``valid``
    false and not one reason. A finding that does not fit does not stop the
    ones after it. When all of them fit once the long ones are shortened, there is no
    ``not_listed``.

    What says how the design stands is never cut. It is 352 bytes for 400 errors and 780
    with the seven stage results, which do not grow with the design. Only a budget set
    near that or under it (``TD_ANSWER_MAX_BYTES``) has no room for one finding: the lists
    are then empty, ``not_listed`` counts every finding, and the answer is that fixed part,
    which can be longer than such a budget. An answer with no finding has nothing to leave out and is never
    changed."""
    def size(part) -> int:
        return len(json.dumps(part))      # ASCII: json.dumps escapes the rest

    limit = ANSWER_MAX_BYTES
    if size(answer) <= limit or not (answer["errors"] or answer["warnings"]):
        return answer
    cut = {**answer, "errors": [], "warnings": [],
           "not_listed": {"errors": len(answer["errors"]), "warnings": len(answer["warnings"]),
                          "note": _VALIDATE_NOT_LISTED.format(limit=limit)}}
    # The room the findings have: the answer without one, its two counts at their longest.
    room = limit - size(cut)
    for kind in ("errors", "warnings"):
        for finding in answer[kind]:
            finding = _shortened(finding, max(limit // 16, 400))
            needs = size(finding) + 2     # ", " between two
            if needs <= room:
                room -= needs
                cut[kind].append(finding)
        cut["not_listed"][kind] = len(answer[kind]) - len(cut[kind])
        if cut["not_listed"][kind]:       # an error that is not listed keeps the warnings out
            break
    if not (cut["not_listed"]["errors"] or cut["not_listed"]["warnings"]):
        del cut["not_listed"]
    return cut


def _start_build_job(network_design, design, table_data, project_name, output_dir, mode,
                     **more) -> str:
    """Spawn a daemon thread that runs _run_build and records the result in _build_jobs.
    Returns the new job id immediately (poll with td_build_status)."""
    job_id = uuid.uuid4().hex[:12]
    with _build_lock:
        _build_jobs[job_id] = {"status": "running", "started": time.time()}
        _prune_build_jobs()

    def _worker():
        try:
            res = asyncio.run(_run_build(network_design, design, table_data,
                                         project_name, output_dir, mode, **more))
            with _build_lock:
                if job_id in _build_jobs:
                    _build_jobs[job_id].update({"status": "done", "result": res,
                                                "finished": time.time()})
        except Exception as e:  # noqa: BLE001
            failed = _what_failed("td_build_project", e)
            with _build_lock:
                if job_id in _build_jobs:
                    _build_jobs[job_id].update({"status": "error", "error": failed,
                                                "finished": time.time()})

    threading.Thread(target=_worker, name=f"build-{job_id}", daemon=True).start()
    return job_id


# MCP risk annotations (W4b, audit cluster C3). These are the machine-readable tiers
# the client's approval layer gates on — the prerequisite for D3 live-authorization
# tiering. Owner-decided: ship only the three named hints (openWorldHint omitted).
# destructiveHint/idempotentHint are meaningful only when readOnlyHint is false.
#   READ_ONLY      — no environment change (all KB lookup / validate / convert / expand
#                    / status tools; expand only writes a temp dir it cleans up).
#   WRITE_ADDITIVE — creates a file/artifact, never the live graph (td_build_project).
#                    idempotentHint=False: re-running a build can mint new outputs.
#   WRITE_ADDITIVE_IDEMPOTENT — same additive class, but the write is a delete-then-
#                    upsert against stable name-keyed targets, so re-running it has
#                    the same effect (register_component: user registry + user Chroma
#                    + manifest + optional palette copy). Honest idempotentHint=True,
#                    per the owner-approved D3 precedent (the live save tool shipped
#                    the analogous honest-True hints as its own WRITE_CHECKPOINT
#                    class — a checkpoint OVERWRITE of a stable target, live-side;
#                    this constant is the offline additive-upsert counterpart, a
#                    separate name because the offline vocabulary is test-pinned).
#   (No DESTRUCTIVE tools on this offline server — all live-graph mutation and
#    arbitrary-exec tools are on the separate td-builder-live surface.)
# Shared singletons — never mutated. See docs/TOOL_RISK_ANNOTATIONS.md.
READ_ONLY = ToolAnnotations(readOnlyHint=True)
WRITE_ADDITIVE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False
)
WRITE_ADDITIVE_IDEMPOTENT = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True
)


@app.list_tools()
async def list_tools() -> list[Tool]:
    """List available tools"""

    tools = [
        Tool(
            annotations=READ_ONLY,
            name="hybrid_search",
            description=search_answer.TOOL_DESCRIPTION,
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language question about TouchDesigner"
                    },
                    "n_results": {
                        "type": "integer",
                        "description": "Number of results to return (default: 5)",
                        "default": 5
                    },
                    "compact": {
                        "type": "boolean",
                        "description": search_answer.COMPACT_ARGUMENT,
                        "default": True
                    }
                },
                "required": ["query"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="get_operator_info",
            description=(
                "Get info about a TouchDesigner operator. By default returns the compact form: "
                "name, family, type, summary and every parameter name with its type (always small). "
                "For one parameter's description, menu tokens and default use get_parameter_detail; "
                "compact=false returns everything incl. every parameter's description (up to ~86 KB "
                "on the heaviest operators). Also reads the KB's guide pages (Extensions, "
                "Palette:lister, Write a GLSL TOP...): a page name, or 'guide:<page>' when an "
                "operator has the same name, gives the page's stub, when to read it and its "
                "outline; section=N returns one section, compact=false the whole page. "
                "And Python classes: 'Matrix', 'Channel Class', 'class:Project' give the "
                "recorded members with type and meaning (read-only ones are not recorded); "
                "compact=false adds the inherited ones."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "operator_name": {
                        "type": "string",
                        "description": ("Name of the operator (e.g., 'Grid SOP', 'Audio File In CHOP') "
                                        "of a guide page ('Extensions', 'guide:Particle') or of "
                                        "a Python class ('Par', 'class:timerCHOP')")
                    },
                    "compact": {
                        "type": "boolean",
                        "description": (
                            "Default true: parameter names + types only. false = the full record "
                            "with every parameter's description (large)."
                        ),
                        "default": True
                    },
                    "section": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Guide pages only: return section N of the page's outline."
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": (
                            "Long guide pages and sections come in parts; the answer's `_part` "
                            "gives the exact call for the next one."
                        )
                    }
                },
                "required": ["operator_name"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="query_graph",
            description=(
                "Query the TouchDesigner knowledge graph. Short by default: 'family' gives "
                "the family's operator names, 'params' each parameter's type, default and "
                "menu tokens, 'related' related operators. compact=false gives the full "
                "records (large; comes in parts)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "enum": ["params", "related", "family"],
                        "description": "Type of query: 'params' (operator parameters), 'related' (related operators), 'family' (operators in family)"
                    },
                    "operator": {
                        "type": "string",
                        "description": "Operator name (required for 'params' and 'related')"
                    },
                    "family": {
                        "type": "string",
                        "description": "Operator family (required for 'family' command): SOP, CHOP, TOP, DAT, COMP, MAT, POP"
                    },
                    "compact": {
                        "type": "boolean",
                        "description": (
                            "Default true: 'family' = operator names, 'params' = type, "
                            "default and menu tokens per parameter. false = full records."
                        ),
                        "default": True
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": (
                            "Answers over the ~24 KB answer budget come in parts of whole "
                            "entries; the answer's `_part` says 'part k of N' and gives the "
                            "exact call for the next."
                        )
                    }
                },
                "required": ["command"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="list_pop_operators",
            description="List all POP (Point) operators available in TouchDesigner",
            inputSchema={
                "type": "object",
                "properties": {},
                "required": []
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="find_operator_examples",
            description=(
                "Find real example networks demonstrating how to use a specific operator. "
                "Short by default: per example what it shows, its operators (name: type), "
                "its wiring and the queried operator's own settings. Pass `example_id` for "
                "one example in full (every operator's parameters); compact=false returns "
                "every example in full.\n"
                "\n"
                "Disambiguation: pass `family='TOP'` (etc.), or use the colon-form "
                "('TOP:noise') / family-suffixed ('noiseTOP') / space-separated ('noise TOP') "
                "in `operator`.\n"
                "\n"
                "Response shape (Wave 5 W5.2):\n"
                "  - Single-family resolution (family supplied OR bare name matches one family) "
                "    → {operator, examples: [...], _note} (compact=false: a flat list).\n"
                "  - Bare name matching MULTIPLE families → bucketed dict:\n"
                "      {_resolution: 'multi-family', _query: ..., _families: [...],\n"
                "       results_by_family: {CHOP: [...], TOP: [...], ...}}\n"
                "    Each bucket is capped at `limit`. Caller should pick a family or iterate "
                "    `results_by_family` explicitly."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "operator": {
                        "type": "string",
                        "description": "Operator name. Bare ('noise'), colon-form ('TOP:noise'), suffixed ('noiseTOP'), or space-separated ('noise TOP'). Bare names matching multiple families return a per-family bucketed dict (W5.2)."
                    },
                    "family": {
                        "type": "string",
                        "enum": ["CHOP", "TOP", "SOP", "MAT", "DAT", "COMP", "POP"],
                        "description": "Optional family scope. Overrides any family inferred from `operator`. Supplying this forces single-family flat-list response."
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of examples to return (default: 10). For bucketed multi-family responses, this is per-bucket.",
                        "default": 10
                    },
                    "compact": {
                        "type": "boolean",
                        "default": True,
                        "description": (
                            "Default true: each example without the full parameter dump. "
                            "false = every example in full (large; comes in parts)."
                        )
                    },
                    "example_id": {
                        "type": "string",
                        "description": (
                            "Return this one example in full (e.g. 'TOP/noiseTOP/example1', "
                            "from a short answer)."
                        )
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": (
                            "Answers over the ~24 KB answer budget come in parts of whole "
                            "entries; the answer's `_part` says 'part k of N' and gives the "
                            "exact call for the next."
                        )
                    }
                },
                "required": ["operator"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="find_operator_combination",
            description=(
                "Find examples that use specific operator combinations. Useful for learning "
                "how operators work together (e.g., 'CHOP:noise + CHOP:analyze', "
                "'TOP:feedback + TOP:level').\n"
                "\n"
                "Each entry is an operator name in any form the other lookups accept: "
                "'Noise TOP', 'noiseTOP', 'TOP:noise', the create token ('COMP:geo'), or "
                "'ALL:noise' to match every family. A bare name ('geometry') is accepted "
                "when it names one operator; one that names several ('noise') is refused "
                "with the operators it could mean. Unknown names come back with the "
                "nearest real ones; no match says whether the operators are used apart "
                "but never together."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "operator_types": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Operators to find together, e.g. ['Noise TOP', 'Level TOP'] or ['TOP:noise', 'TOP:level']. 'ALL:noise' opts into every family; a bare name that names several operators is refused."
                    },
                    "require_connection": {
                        "type": "boolean",
                        "description": "Whether operators must be connected (default: true)",
                        "default": True
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of examples to return (default: 5)",
                        "default": 5
                    }
                },
                "required": ["operator_types"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="find_parameter_usage",
            description=(
                "How the KB's example networks set an operator's parameters. Short by "
                "default: which parameters they change, how often, the commonest values "
                "with counts, and example ids. An empty answer says why (operator unknown, "
                "in no example, parameter never changed, or no such parameter with the "
                "nearest real names). compact=false returns every hit with its whole "
                "example network (large; comes in parts)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "operator_type": {
                        "type": "string",
                        "description": (
                            "Operator: 'Noise TOP', 'noiseTOP', 'TOP:noise' or a bare name "
                            "('noise' covers every family that has one, and says so)."
                        )
                    },
                    "parameter_name": {
                        "type": "string",
                        "description": (
                            "Optional parameter name (e.g. 'type'); exact, plus compound "
                            "leaves ('t' -> tx/ty/tz). Omit for every parameter."
                        )
                    },
                    "limit": {
                        "type": "integer",
                        "description": "compact=false only: maximum number of hits (default: 10)",
                        "default": 10
                    },
                    "compact": {
                        "type": "boolean",
                        "description": (
                            "Default true: parameters, values, counts and example ids. "
                            "false = every hit with its full example network."
                        ),
                        "default": True
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": (
                            "Answers over the ~24 KB answer budget come in parts of whole "
                            "entries; the answer's `_part` says 'part k of N' and gives the "
                            "exact call for the next."
                        )
                    }
                },
                "required": ["operator_type"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="find_similar_networks",
            description="Find examples with similar network patterns to a given example. Useful for finding alternative implementations or related techniques.",
            inputSchema={
                "type": "object",
                "properties": {
                    "example_id": {
                        "type": "string",
                        "description": "Example ID (e.g., 'analyzeCHOP/example1')"
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of similar examples to return (default: 5)",
                        "default": 5
                    }
                },
                "required": ["example_id"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="get_parameter_detail",
            description="Get full description and options for a specific parameter. Use after get_operator_info(compact=true) to drill down into specific params.",
            inputSchema={
                "type": "object",
                "properties": {
                    "operator_name": {
                        "type": "string",
                        "description": "Operator name (e.g., 'Noise CHOP', 'Level TOP')"
                    },
                    "parameter_name": {
                        "type": "string",
                        "description": ("Parameter code name (e.g., 'amp', 'period', 'invert'; "
                                        "'const3value' for block 3 of a repeating block)")
                    }
                },
                "required": ["operator_name", "parameter_name"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="get_network_patterns",
            description="Get common network patterns found across TouchDesigner examples. Shows frequently-used operator combinations and connection patterns.",
            inputSchema={
                "type": "object",
                "properties": {
                    "min_frequency": {
                        "type": "integer",
                        "description": "Minimum number of times pattern must appear (default: 5)",
                        "default": 5
                    }
                },
                "required": []
            }
        ),
        Tool(
            annotations=WRITE_ADDITIVE,
            name="td_build_project",
            description=(
                "Build a TouchDesigner project (.toe, mode='toe') or component (.tox, mode='tox') from a network design.\n"
                "Required args: `design` (or `network_design` for containers). "
                "Operators take `{name, type, family?, parameters?, uniforms?}`. "
                "Connections take `{from, to}`; `to_input` picks the input (0 = first; of a "
                "component, the first In op by `connectorder`, then by name; "
                "wires without it take the free inputs in order). "
                "Use `table_data` to populate Table DATs.\n"
                "Caveats:\n"
                "1. Give every operator its family: `family`, the colon form "
                "`'CHOP:noise'` or the suffix `'noiseCHOP'`. Without one a top-level "
                "operator is refused. Inside a component a name only one family has is "
                "that operator (`timer` is the Timer CHOP); a name more than one family "
                "has (`null`, `noise`, `text`, `in`) is a DAT when it is given a DAT's text "
                "(`content`), else takes the family of an operator wired "
                "to it, else of the one listed just before it, else the builder's guess "
                "(`audio` in the component's name makes a CHOP, else a TOP), and both "
                "tools warn which, and of each wire that family cannot keep (left out); "
                "the answer's `families_guessed` lists every one with the family taken. "
                "A `containers` "
                "entry that lists operators inside it is the component of its word "
                "(`\"type\": \"null\"` there is the Null COMP).\n"
                "2. Look up operator-specific parameter values via `get_operator_info` "
                "or `find_parameter_usage` rather than guessing. A type that does not "
                "exist is refused, in the sentence `td_validate` gives for it.\n"
                "3. Pre-built components: give an operator a `palette` field naming a "
                "registered component (e.g. {\"name\": \"an\", \"palette\": \"audioAnalysis\"}) — "
                "it loads from the user's own TD install at open time, arrives fully wired "
                "(wire to/from it like any op; `\"from\": \"an/out2\"` selects a second "
                "output), and exposes its real custom parameter pages. 277 Derivative "
                "palette items are registered in KB/palette_components.json; unknown names "
                "fail with the registered-name hint. For an unregistered .tox file use "
                "`external_tox` with a path instead (`embed_tox` is removed): the file is "
                "manifest-parsed at build time when it exists — a bare `{\"from\": \"comp\"}` "
                "wire auto-resolves only when the component has exactly one inner out/in op; "
                "otherwise name the inner op explicitly (`\"comp/<outOp>\"` / "
                "`\"comp/<inOp>\"`) — a component is never itself a data source. Every wire "
                "is checked against the component TouchDesigner loads (the one "
                "`parameters.subcompname` names, else the file's root); a wrapper-style .tox "
                "needs `subcompname`. With a missing/unreadable .tox only wires out of a named "
                "Out op are written, with a warning. Values set on it are lost: the .tox's "
                "saved ones win.\n"
                "4. Shader/script/table text: every build, .toe or .tox, embeds it in its DATs "
                "and links each text you give to a file beside the project too (relative path, sync on). A file "
                "that is there wins over the text inside; without it the project still runs. "
                "`files_needed` lists them; `\"standalone\": true` gives one file, no links. GLSL ops take the shader in "
                "`shader`/`pixel_shader`, `compute_shader` (a GLSL TOP runs it with `mode` "
                "`compute`, set when it has no pixel shader), a GLSL MAT `vertex_shader` (unknown names "
                "get the stub shader). The DAT of a stage that does not run is left out (`left_out` names it); "
                "`\"keep_helpers\": true` on the operator, a component around it or the design keeps all helper DATs. Custom parameters of a COMP go in `customPars`. A Text, Table or Execute DAT may take `\"file\": \"my_fx/sim.glsl\"` "
                "(synced unless `\"sync\": false`; components that name one path share the file). The path "
                "is relative to the output folder; with no text in the design the file has to be "
                "there before the build. A Table DAT's `.csv` is cut at commas, any other file "
                "at tabs. Absolute, drive or `..` paths are refused. Any other DAT's `file` (File In, "
                "Media File Info) is its parameter, written as given.\n"
                "Non-negotiables (KB-first params, string menu tokens, place/save, relative "
                "paths): see docs/NON_NEGOTIABLES.md or the td-builder-howto skill."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "design": {
                        "type": "object",
                        "description": "Network design with 'operators', 'connections', and optional 'containers'. Operators have: name, type, family (give it, or the type as 'FAMILY:type', for every operator), position (optional), parameters (optional), uniforms (for GLSL). Example: {\"operators\": [{\"name\": \"noise1\", \"type\": \"noise\", \"family\": \"CHOP\"}, {\"name\": \"null1\", \"type\": \"nullCHOP\"}], \"connections\": [{\"from\": \"noise1\", \"to\": \"null1\"}]}"
                    },
                    "network_design": {
                        "type": "object",
                        "description": "Advanced network design with containers and hierarchical paths. Takes precedence over 'design' if both provided. Operators and containers may carry a 'palette' field naming a registered pre-built component, or 'external_tox' with a .tox path (see caveat 3: bare wires auto-resolve only single-connector comps — name inner ops explicitly otherwise); 'embed_tox' is removed."
                    },
                    "table_data": {
                        "type": "object",
                        "description": "{Table DAT name: rows}. Rows are a list of rows, each a list of cells. A flat list of cells is ONE row; null is an empty cell."
                    },
                    "project_name": {
                        "type": "string",
                        "description": "Optional project name: the name of the file alone, without a folder (that is output_dir) and without .toe or .tox. Auto-generated if not provided; a name inside the design is not used. Any other characters a file name can have: the component inside a .tox gets an underscore for each one TouchDesigner does not allow ('My Show.tox' holds 'My_Show')."
                    },
                    "output_dir": {
                        "type": "string",
                        "description": "Optional output directory. A relative one begins in the folder the server was started in, `~` is the user's folder; the answer's `output_file` is the whole path. Defaults to MCP/server_core/output."
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["toe", "tox"],
                        "default": "tox",
                        "description": "Build mode: toe (project) or tox (component)"
                    },
                    "async_build": {
                        "type": "boolean",
                        "default": False,
                        "description": "If true, build in the background and return immediately with a job_id; poll td_build_status. Use for large builds that may exceed the client's tool-call timeout."
                    }
                },
                "required": []
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="td_build_status",
            description=(
                "Poll an async build started with td_build_project(async_build=true). "
                "Returns {status: running|done|error, result?/error?, elapsed}. Job ids are "
                "in-memory and not persisted across server restarts."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "job_id": {
                        "type": "string",
                        "description": "The job_id returned by td_build_project(async_build=true)."
                    }
                },
                "required": ["job_id"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="td_validate",
            description=(
                "Validate a TouchDesigner network JSON against the unified 7-stage validation pipeline. "
                "Returns validation report with errors, warnings, and suggestions. "
                "Stages: Schema -> Semantic -> Grounding -> Reference -> Component wiring "
                "-> Logical -> TD Rules. Give `family` (or the type as `FAMILY:type`) for "
                "every operator: inside a component one without it is guessed, warned of "
                "(FAMILY_GUESSED) and listed in the answer's `families_guessed`."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "network": {
                        "type": "object",
                        "description": "TD network JSON (builder or canonical format)"
                    },
                    "format_layer": {
                        "type": "string",
                        "enum": ["builder", "canonical"],
                        "default": "builder",
                        "description": "Input format layer"
                    },
                    "verbose": {
                        "type": "boolean",
                        "default": False,
                        "description": "Include detailed validation stages"
                    },
                    "table_data": {
                        "type": "object",
                        "description": "The table_data you will pass to td_build_project "
                                       "({table name: rows}), checked as the build reads it"
                    }
                },
                "required": ["network"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="td_convert",
            description=(
                "Convert TouchDesigner network JSON between format layers. "
                "Supports: builder (AI-friendly) <-> canonical (compact). "
                "Conversion passes through the internal in-memory Extended representation "
                "(TDNetwork) as hub; 'extended' is not an importable/exportable JSON layer. "
                "Canonical holds top-level operators, their `params` and wires: a design with "
                "more (containers, shader text) is refused and the parts are named."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "network": {
                        "type": "object",
                        "description": "TD network JSON to convert"
                    },
                    "source_layer": {
                        "type": "string",
                        "enum": ["builder", "canonical"],
                        "description": "Source format layer"
                    },
                    "target_layer": {
                        "type": "string",
                        "enum": ["builder", "canonical"],
                        "description": "Target format layer"
                    }
                },
                "required": ["network", "source_layer", "target_layer"]
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="get_expert_prompt",
            description="Get the full prompt/instructions for a specialized TD expert. Use this before complex builds to get the expert's complete knowledge. Or, for a client that cannot load skills, get a file of the \"td-builder-howto\" skill: skill_file='list' names the files, skill_file='SKILL.md' is its core (skill_file goes without expert_name). Available experts: td_designer (network specs), network_builder (file generation), td_glsl_expert (shaders), td_python_expert (scripts), ui_expert (control panels), critic (review).",
            inputSchema={
                "type": "object",
                "properties": {
                    "expert_name": {
                        "type": "string",
                        "enum": ["td_designer", "network_builder", "td_glsl_expert", "td_python_expert", "ui_expert", "critic"],
                        "description": "Name of the expert to load"
                    },
                    "phase": {
                        "type": "string",
                        "enum": list(EXPERT_PHASES),
                        "default": "build",
                        "description": "Which phase prompt to load (build is most common)"
                    },
                    "skill_file": {
                        "type": "string",
                        "description": (
                            "Instead of expert_name: a file of the \"td-builder-howto\" skill, "
                            "for a client that cannot load skills. 'list' names the files; "
                            "'SKILL.md' is the core and says which other file a task needs."
                        )
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": (
                            "A prompt or skill file over the ~24 KB answer budget comes in "
                            "parts; the first line of each answer says 'part k of N' and "
                            "how to get the next."
                        )
                    }
                }
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="get_server_info",
            description=(
                "Return runtime identity of this MCP server: working directory, absolute "
                "script path, version, server name, Python version, and whether the "
                "live-TD client is enabled. Use this to confirm which copy/install of the "
                "server is actually running. KB health: kb_status, kb_reason, and "
                "retrieval_backend.dense_count (documents in the semantic-search store; "
                "dense_count_note says what the number, or null, means)."
            ),
            inputSchema={
                "type": "object",
                "properties": {},
                "additionalProperties": False
            }
        ),
        Tool(
            annotations=READ_ONLY,
            name="expand_toe_file",
            description=(
                "Expand a TouchDesigner .toe/.tox file (via toeexpand.exe) and parse it OFFLINE. "
                "mode='summary' (default) returns each node's op_type plus its NON-DEFAULT parameters "
                "with value + mode (constant/expression/reference/bind), how many custom parameters "
                "it has (component='<path>' lists them), and the connection list (`in_op`: the "
                "wire goes into a component, to that In operator inside it) — "
                "ideal for understanding/explaining an existing network. `incomplete` beside `data`, "
                "when it is there, says what of the file the answer is without. A summary over the ~24 KB answer "
                "budget comes back as an overview instead (counts, component tree with operator counts, "
                "interface manifest); then pass component='<path>' to open one component at a time. "
                "mode='full' returns the complete "
                "lossless JSON (operator positions + raw files + .toc) that round-trips back into a "
                ".toe.dir/.tox; over the budget it comes in parts of whole entries (`_part` "
                "names the next call), and component='<path>' narrows it to one component. "
                "Also accepts an already-expanded .toe.dir/.tox.dir (skips toeexpand)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "toe_path": {
                        "type": "string",
                        "description": "Absolute path to a .toe/.tox file, or to an already-expanded .toe.dir/.tox.dir."
                    },
                    "path": {
                        "type": "string",
                        "description": "Alias for toe_path."
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["summary", "full"],
                        "default": "summary",
                        "description": "summary = node/connection map with non-default params; full = complete round-trippable lossless JSON."
                    },
                    "component": {
                        "type": "string",
                        "description": (
                            "The absolute path of one COMP (e.g. '/project1/scene'): "
                            "summary or full JSON of that component and everything under it. "
                            "Use a path from the overview's component_tree or full mode's "
                            "`components` list."
                        )
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": (
                            "mode='full' only: a full JSON over the ~24 KB answer budget "
                            "comes in parts; `_part` says 'part k of N' and gives the next call."
                        )
                    }
                },
                "required": []
            }
        ),
        Tool(
            annotations=WRITE_ADDITIVE_IDEMPOTENT,
            name="register_component",
            description=(
                "Register the user's own .tox component(s) so they become SEARCHABLE "
                "(hybrid_search) and BUILDABLE ({\"palette\": \"<name>\"}) exactly like "
                "Derivative palette components — single, several, or a whole directory.\n"
                "Two-step flow: 1) call with prepare=true — each .tox is parsed offline "
                "and you get back its interface skeleton (in/out ops, contained "
                "operators, custom parameters with defaults + menu tokens). 2) author a "
                "discriminating one-line `summary` (+ optional `use_cases` and one-line "
                "per-parameter `parameter_descriptions`) and call again with "
                "prepare=false to commit: the registry entry is written, the comp's "
                "2–3 search chunks are embedded incrementally into a separate user "
                "store (the shipped KB is never touched), and the result carries "
                "retrievable:true once the live search index has reloaded — same "
                "session, no restart. Commits re-parse the .tox (stateless; "
                "operator_count is echoed so a prepare/commit mismatch is visible).\n"
                "save_to_palette=true copies each .tox into TouchDesigner's user "
                "palette root (app.userPaletteFolder — by default "
                "Documents/Derivative/Palette; override with the "
                "TD_USER_PALETTE_DIR env var) under /<folder>/, and registers it "
                "palette-relative "
                "(source 'user'); existing files are refused unless overwrite=true, "
                "and a name that shadows a shipped Derivative palette component "
                "additionally requires confirm_shadow=true (shadowed builds resolve "
                "to YOUR component). Editing summary/use_cases/parameter descriptions "
                "in user_components.json afterwards requires a re-commit (or engine "
                "reindex_all) to reach search — the store flags stale entries loudly "
                "until then. Commit again after changing the .tox too: a build wires by the "
                "registered In/Out ops and warns when the file has changed or is gone. On installs without the reranker bundle, user hits rank "
                "by scaled dense score (score_kind 'dense_fallback'). For large "
                "directories, batch ~10–20 comps per call — a 100-comp prepare "
                "payload plus 100 authored summaries risks context exhaustion."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "specs": {
                        "type": "array",
                        "description": (
                            "1..N component specs: {tox_path (required), name? "
                            "(default: the file name without '.tox'; each result "
                            "names the one used), "
                            "source? ('project' default), category?, summary? "
                            "(required at commit), use_cases?: [str], "
                            "parameter_descriptions?: {parName: one-liner}}."
                        ),
                        "items": {"type": "object"}
                    },
                    "directory": {
                        "type": "string",
                        "description": "Alternative to specs: expand to one spec per *.tox in this directory."
                    },
                    "prepare": {
                        "type": "boolean",
                        "default": False,
                        "description": "true = parse only and return skeletons for authoring; false = commit (requires summary per spec)."
                    },
                    "save_to_palette": {
                        "type": "boolean",
                        "default": False,
                        "description": "Copy each .tox into the user palette root (app.userPaletteFolder, default Documents/Derivative/Palette; TD_USER_PALETTE_DIR overrides) under /<folder>/ and register it palette-relative (source 'user')."
                    },
                    "folder": {
                        "type": "string",
                        "default": "TD_Builder",
                        "description": "Palette subfolder for save_to_palette (bare name, no separators)."
                    },
                    "overwrite": {
                        "type": "boolean",
                        "default": False,
                        "description": "Allow save_to_palette to replace an existing .tox (reported as 'replaced'), and allow a name already registered from a different file to be replaced (reported as 'replaced_component_file')."
                    },
                    "confirm_shadow": {
                        "type": "boolean",
                        "default": False,
                        "description": "Required for save_to_palette adds whose name shadows a shipped Derivative palette component."
                    },
                    "part": {
                        "type": "integer",
                        "default": 1,
                        "description": "prepare=true only: a prepare answer over the 24 KB answer budget comes in parts of whole component skeletons; its _part field gives the exact call for the next part."
                    }
                },
                "required": []
            }
        )
    ]

    # The 24 live-TD tools are served by the separate td-builder-live server, never
    # co-loaded here — this offline server's surface is a fixed 18 (see the pinned-off
    # TD_LIVE_* constants at module top).
    return tools


_SEQ_PARAM_RE = re.compile(r"^(\D*?)(\d+)(.*)$")

# toeexpand hang-guard (Round-3 Stream 2). Generous: the MCP client's own ~45s tool-call
# timeout may fire first — this only stops a genuinely stuck toeexpand from blocking forever.
EXPAND_TIMEOUT_S = 180

# Cross-project reference lint (Round-3 Stream 2). _OP_REF_RE matches an op('/abs/path')
# expression; _WHOLE_ABS_RE matches a param whose entire value is an absolute TD path. A ref
# whose first path segment != the component root is "foreign" (e.g. a dormant /project1/...
# reference that shipped inside a saved .tox).
_OP_REF_RE = re.compile(r"""op\(\s*['"](/[^'"]+)['"]""")
_WHOLE_ABS_RE = re.compile(r"^/[A-Za-z_]\w*(?:/[A-Za-z_.\w]+)*$")


def _scan_foreign_refs(network):
    """Flag cross-project references that leave the component root (Round-3 Stream 2).

    Scans each operator's param values + expressions for `op('/abs/path')` refs and for param
    values that are themselves an absolute TD path; a ref whose first segment !=
    `network.metadata.project_name` is foreign. Conservative (only clear op() refs /
    whole-value absolute paths) to avoid false positives. Returns [{path, param, ref}], empty
    when clean."""
    from core.models import ParameterValue
    root = (getattr(network.metadata, "project_name", "") or "").strip("/")
    found = []
    for op in network.operators:
        for pname, pval in (getattr(op, "parameters", None) or {}).items():
            value_str = None
            expr_str = None
            if isinstance(pval, ParameterValue):
                if isinstance(pval.value, str):
                    value_str = pval.value
                expr_str = pval.expression
            elif isinstance(pval, str):
                value_str = pval
            refs = []
            if expr_str:
                refs += _OP_REF_RE.findall(expr_str)
            if value_str:
                refs += _OP_REF_RE.findall(value_str)
                if _WHOLE_ABS_RE.match(value_str.strip()):
                    refs.append(value_str.strip())
            for ref in dict.fromkeys(refs):  # dedupe, preserve order
                first = ref.lstrip("/").split("/")[0]
                if root and first and first != root:
                    found.append({"path": op.path, "param": pname, "ref": ref})
    return found


def _collapse_seq_params(params, family_threshold: int = 2, keep_per_family: int = 1):
    """Collapse long repeated TD sequence-param families in a summary.

    TD sequence params look like ``attr0name, attr1name, …`` / ``vec0name, vec1name, …`` /
    ``sampler0extendu, …`` — a glslPOP's Create-Attributes + Vectors pages alone can emit
    dozens of rows, which blew the expand_toe_file(mode='summary') token budget. This keeps
    the first ``keep_per_family`` index of each family and replaces the rest with an
    explicit marker ``{name, collapsed: <count>, note}``. Families with
    ``<= family_threshold`` members (e.g. fromrange1/2) and non-sequence params pass through
    untouched. The omitted count is always reported — never a silent truncation.
    """
    buckets = {}      # family -> [(idx, param)], first-appearance order preserved via `rendered`
    rendered = []     # ("plain", param) | ("seq", family)
    for p in params:
        m = _SEQ_PARAM_RE.match(p.get("name", ""))
        if not m:
            rendered.append(("plain", p))
            continue
        family = f"{m.group(1)}#{m.group(3)}"
        if family not in buckets:
            buckets[family] = []
            rendered.append(("seq", family))
        buckets[family].append((int(m.group(2)), p))

    out = []
    for kind, val in rendered:
        if kind == "plain":
            out.append(val)
            continue
        members = sorted(buckets[val], key=lambda t: t[0])
        if len(members) <= family_threshold:
            out.extend(p for _, p in members)
        else:
            out.extend(p for _, p in members[:keep_per_family])
            omitted = len(members) - keep_per_family
            out.append({
                "name": val,
                "collapsed": omitted,
                "note": f"{omitted} repeated sequence params omitted in summary; use mode='full'",
            })
    return out


# Component interface manifest (Round-4 #1b): moved to engine/core/component_manifest.py
# so the offline builder can manifest-parse external_tox components at build time (BUG-3)
# without a circular import (this module imports ToeBuilderBridge). Re-exported under the
# original name — tests and the harvest script read `_component_manifest` off this module.
from core.component_manifest import component_manifest as _component_manifest  # noqa: E402
from core.component_manifest import saved_parameter as _saved_parameter  # noqa: E402


SUMMARY_TREE_DEPTH = 3  # component-tree levels shown when a summary is over budget


def _summary_view(summary: dict, component: Optional[str] = None,
                  max_bytes: int = ANSWER_MAX_BYTES,
                  tree_depth: int = SUMMARY_TREE_DEPTH) -> Optional[dict]:
    """The readable view of an expand_toe_file summary.

    ``component`` scopes the summary to one COMP (its path and everything under
    it); ``None`` if no operator has that path. A view under ``max_bytes`` is
    returned with full per-operator detail (the whole-network view unchanged).
    Over budget it becomes an overview — counts, by-family totals, the
    interface manifest, the component tree to ``tree_depth`` levels with the
    operator count under each component, the top-level operators (name and
    type), and a ``_truncated`` block saying how much was left out and how to
    open one component at a time. Never a silent cut.
    """
    view = summary
    scope = None
    if component:
        scope = "/" + component.strip().strip("/")
        ops = [o for o in summary.get("operators", [])
               if o["path"] == scope or o["path"].startswith(scope + "/")]
        if not ops:
            return None
        paths = {o["path"] for o in ops}
        conns = [c for c in summary.get("connections", [])
                 if c.get("from") in paths or c.get("to") in paths]
        fam: Dict[str, int] = {}
        for o in ops:
            f = (o.get("op_type") or "").split(":")[0]
            if f:
                fam[f] = fam.get(f, 0) + 1
        view = {
            "project_name": summary.get("project_name"),
            "mode": summary.get("mode"),
            "component": scope,
            "node_count": len(ops),
            "connection_count": len(conns),
            "by_family": fam,
            "operators": ops,
            "connections": conns,
            "foreign_refs": [r for r in summary.get("foreign_refs", [])
                             if r.get("path") in paths],
        }
    custom = summary.get("custom_params") or []
    if custom:
        view["custom_params"] = custom

    full_bytes = _sized(view)
    if full_bytes <= max_bytes:
        return view

    ops = view.get("operators", [])
    base = scope.count("/") if scope else 0

    def _depth(path):
        return path.count("/") - base

    comps = [o for o in ops if (o.get("op_type") or "").startswith("COMP")]
    all_paths = sorted(o["path"] for o in ops)
    import bisect

    def _under(path):  # operators strictly inside `path`
        lo = bisect.bisect_left(all_paths, path + "/")
        hi = bisect.bisect_left(all_paths, path + "0")  # '0' sorts right after '/'
        return hi - lo

    tree_all = sorted(
        ({"path": c["path"], "op_type": c["op_type"], "operators": _under(c["path"]),
          **{k: c[k] for k in ("custom_param_count",) if k in c},
          "_d": _depth(c["path"])} for c in comps),
        key=lambda c: (c["_d"], c["path"]))
    # Top-level operators: directly inside the scoped component, or inside the
    # root component(s) of the whole network. COMPs are already in the tree.
    top_depth = 1 if scope else 2
    top_all = [{"path": o["path"], "op_type": o["op_type"]} for o in ops
               if 0 < _depth(o["path"]) <= top_depth
               and not (o.get("op_type") or "").startswith("COMP")]

    foreign = view.get("foreign_refs", [])
    header = {k: view[k] for k in ("project_name", "mode", "component", "node_count",
                                   "connection_count", "by_family", "manifest")
              if k in view}
    header["foreign_refs"] = foreign[:20]
    if len(foreign) > 20:
        header["foreign_ref_count"] = len(foreign)

    where = f"component='{scope}'" if scope else "the whole network"
    hint = (
        f"The summary of {where} is {full_bytes} bytes, over the {max_bytes}-byte "
        "answer budget, so per-operator parameters and the connection list are left "
        "out. Open one component at a time: expand_toe_file(toe_path=..., "
        "component='<a path from component_tree>'). mode='full' returns the lossless "
        "JSON (in parts when over the budget; component= narrows it too)."
    )

    def _build(tree, top):
        out = dict(header)
        out["component_tree"] = [{k: v for k, v in c.items() if k != "_d"} for c in tree]
        out["component_tree_depth"] = max((c["_d"] for c in tree), default=0)
        out["top_level_operators"] = top
        out["_truncated"] = {
            "full_bytes": full_bytes, "max_bytes": max_bytes,
            "component_tree_omitted": len(tree_all) - len(tree),
            "top_level_operators_omitted": len(top_all) - len(top),
            "hint": hint,
        }
        return out

    floor = 1 if scope else 2
    out = None
    for d in range(max(tree_depth, floor), floor - 1, -1):
        tree = [c for c in tree_all if c["_d"] <= d]
        cand = _build(tree, top_all)
        if _sized(cand) <= max_bytes:
            out = cand
            break
    if out is None:
        # Still over at the floor depth: keep the shallowest entries that fit.
        tree = [c for c in tree_all if c["_d"] <= floor]
        top = top_all
        while _sized(_build(tree, top)) > max_bytes and (tree or top):
            if len(top) >= len(tree) and top:
                top = top[: len(top) // 2]
            else:
                tree = tree[: len(tree) // 2]
        out = _build(tree, top)

    if scope:
        # An opened component that is still over budget: fill what is left of
        # the budget with its operators in full detail (path order), so even a
        # leaf component full of heavy operators shows real parameters. Any
        # operator's own path works as `component` to open it alone. Its custom
        # parameters come first, and take half of the room at most.
        out["operators"] = []
        listed = 0
        room = max_bytes - _sized(out) - 256  # slack for the omitted counts
        if custom:
            out["custom_params"], left = [], room // 2
            for c in custom:
                left -= _sized(c) + 2
                if left < 0:
                    break
                out["custom_params"].append(c)
            lost = len(custom) - len(out["custom_params"])
            if lost:
                out["_truncated"]["custom_params_omitted"] = lost
                out["_truncated"]["hint"] += (
                    f" Its custom parameters go on in mode='full': the raw file "
                    f"'{scope[1:]}.cparm'.")
            room -= _sized(out["custom_params"]) + 160
        for o in ops:
            cost = _sized(o) + 2
            if cost > room:
                break
            out["operators"].append(o)
            room -= cost
            listed += 1
        out["_truncated"]["operators_omitted"] = len(ops) - listed
        out["_truncated"]["hint"] += (
            " Operators are listed in full detail until the budget runs out; open a "
            "sub-component, or a single operator, by passing its path as component.")
    return out


def _scope_lossless(data: dict, component: str) -> Optional[dict]:
    """The lossless JSON of one component and everything under it.

    Files (raw_files / toc entries) whose project-relative path is the COMP's
    own ('proj/scene.n') or under it ('proj/scene/...'), its operators, and the
    connections touching them. None when no operator has that path."""
    comp = "/" + component.strip().strip("/")
    ops = data.get("operators") or []
    if not any(isinstance(o, dict) and o.get("path") == comp for o in ops):
        return None
    rel = comp[1:]

    def in_file(k: str) -> bool:
        k = str(k)
        if k.startswith(rel + "/"):
            return True
        return k.startswith(rel + ".") and "/" not in k[len(rel) + 1:]

    def in_op(p) -> bool:
        return p == comp or str(p).startswith(comp + "/")

    ld = data.get("lossless_data") or {}
    scoped_ld = {
        "raw_files": {k: v for k, v in (ld.get("raw_files") or {}).items() if in_file(k)},
        "toc_order": [k for k in ld.get("toc_order") or [] if in_file(k)],
        "toc_raw_lines": [ln for ln in ld.get("toc_raw_lines") or []
                          if str(ln).startswith("#") or in_file(ln)],
        "toc_disk_paths": {k: v for k, v in (ld.get("toc_disk_paths") or {}).items()
                           if in_file(k)},
    }
    out = {k: data[k] for k in ("format_version", "format_layer", "metadata") if k in data}
    out["component"] = comp
    out["_scope"] = ("The lossless files of one component and everything under it: "
                     "a part of the project, not a standalone .toe.dir.")
    out["lossless_data"] = scoped_ld
    out["operators"] = [o for o in ops if isinstance(o, dict) and in_op(o.get("path"))]
    out["connections"] = [c for c in data.get("connections") or []
                          if isinstance(c, dict)
                          and (in_op(c.get("source")) or in_op(c.get("target")))]
    return out


def _full_view(data: dict, part=1, arguments: Optional[dict] = None,
               max_bytes: Optional[int] = None):
    """expand_toe_file(mode='full') within the answer budget.

    Under the budget (and part 1) the lossless JSON is returned unchanged. Over
    it, the answer comes in parts of whole entries, like the KB lookups: the
    top-level fields, each toc line, each raw file, each operator record and
    each connection is one entry; a single file bigger than a part comes in
    pieces, one in each part (`_chunk: [i, n]`, concatenate `content`). Joined in
    order (lists concatenate, dicts merge), the parts are the full JSON.
    Part 1 also lists the biggest components, to open one with `component=`.
    Returns the payload, or an ``ERROR:`` string for a part out of range.
    """
    room = (ANSWER_MAX_BYTES - _ENVELOPE_MARGIN) if max_bytes is None else max_bytes
    full_bytes = _emitted_bytes(data)
    if full_bytes <= room and part in (1, None, "1"):
        return data
    arguments = dict(arguments or {})
    body = max(room - 3072, room // 2)  # the rest: _part header, index, components
    chunk_chars = max(body // 6, 1024)  # worst case: every char escaped as \uXXXX

    entries = []  # (section, key, value)
    for k in ("format_version", "format_layer", "metadata", "component", "_scope",
              "statistics"):
        if k in data:
            entries.append((k, None, data[k]))
    ld = data.get("lossless_data") or {}
    for k in ("toc_order", "toc_raw_lines"):
        for i, v in enumerate(ld.get(k) or []):
            entries.append((f"lossless_data.{k}", i, v))
    for k, v in (ld.get("toc_disk_paths") or {}).items():
        entries.append(("lossless_data.toc_disk_paths", k, v))
    for k, v in (ld.get("raw_files") or {}).items():
        content = v.get("content") if isinstance(v, dict) else None
        if isinstance(content, str) and _emitted_bytes(v) > body:
            pieces = [content[i:i + chunk_chars] for i in range(0, len(content), chunk_chars)]
            for i, piece in enumerate(pieces, 1):
                entries.append(("lossless_data.raw_files", k,
                                {**v, "content": piece, "_chunk": [i, len(pieces)]}))
        else:
            entries.append(("lossless_data.raw_files", k, v))
    for i, o in enumerate(data.get("operators") or []):
        if _emitted_bytes(o) > body:
            o = {"path": o.get("path") if isinstance(o, dict) else None,
                 "_omitted": (f"this parsed operator record is {_emitted_bytes(o)} bytes, over "
                              f"one part; its files are in lossless_data.raw_files")}
        entries.append(("operators", i, o))
    for i, c in enumerate(data.get("connections") or []):
        entries.append(("connections", i, c))

    parts = _pack_parts(entries, lambda e: _emitted_bytes(e[2]) + len(str(e[1])) + 8, body)
    # The pieces of a file that share a part are one there, and its pieces are counted again:
    # each took the place of the one before, and the numbers had gaps (ticket 252).
    pieces_of: Dict[str, list] = {}
    for p in parts:
        whole: list = []
        for sec, key, val in p:
            if isinstance(val, dict) and "_chunk" in val:
                if whole and whole[-1][:2] == (sec, key):
                    whole[-1][2]["content"] += val["content"]
                    continue
                pieces_of.setdefault(key, []).append(val)
            whole.append((sec, key, val))
        p[:] = whole
    for held in pieces_of.values():
        for i, val in enumerate(held, 1):
            val["_chunk"] = [i, len(held)]
    n = len(parts)
    k = _part_number(part)
    if not 1 <= k <= n:
        return (f"ERROR: part {part!r} out of range: this expand_toe_file answer comes "
                f"in part 1 of {n} to part {n} of {n}.")

    def label(e):
        return e[0] if e[1] is None else f"{e[0]}[{e[1]!s}]"

    def rebuild(chunk):
        out: Dict[str, Any] = {}
        for sec, key, val in chunk:
            if key is None:
                out[sec] = val
                continue
            node = out
            *heads, last = sec.split(".")
            for h in heads:
                node = node.setdefault(h, {})
            if isinstance(key, int):
                node.setdefault(last, []).append(val)
            else:
                node.setdefault(last, {})[key] = val
        return out

    call = ", ".join(f"{a}={v!r}" for a, v in arguments.items()
                     if a != "part" and v is not None)
    nxt = f"expand_toe_file({call}, part={k + 1})" if k < n else None
    text = (f"Part {k} of {n}. The full lossless JSON is {full_bytes} bytes, over the "
            f"{ANSWER_MAX_BYTES}-byte answer budget, so it comes in parts of whole "
            f"entries (lists concatenate in part order, dicts merge; a file bigger than "
            f"a part comes in pieces, one in each part: `_chunk`: [2, 5] is the second of "
            f"five, and their `content` joined in order is the file). "
            + (f"Next: {nxt}. " if nxt else "This is the last part. ")
            + ("" if data.get("component") else
               "To read less, pass component='<COMP path>' for one component; "
               "mode='summary' gives the node/connection map."))
    meta: Dict[str, Any] = {"part": k, "of": n, "full_bytes": full_bytes,
                            "max_bytes": ANSWER_MAX_BYTES, "next": nxt, "note": text}
    if k == 1:
        meta["index"] = {str(i): f"{label(p[0])} .. {label(p[-1])}" if p else ""
                         for i, p in enumerate(parts, 1)}
        if len(json.dumps(meta["index"])) > 1500:
            meta["index"] = {"first": meta["index"]["1"], "last": meta["index"][str(n)]}
        if not data.get("component"):
            sizes: Dict[str, int] = {}
            comps = [o.get("path") for o in data.get("operators") or []
                     if isinstance(o, dict) and str(o.get("family", "")).upper() == "COMP"
                     and str(o.get("path", "")).count("/") <= 3]
            fsize = {f: _emitted_bytes(v) for f, v in (ld.get("raw_files") or {}).items()}
            for c in comps:
                rel = str(c).strip("/")
                sizes[c] = sum(b for f, b in fsize.items()
                               if f.startswith(rel + "/") or f.startswith(rel + "."))
            top = sorted(sizes.items(), key=lambda kv: -kv[1])[:20]
            meta["components"] = [{"path": p, "bytes": b} for p, b in top]
    return {"_part": meta, "data": rebuild(parts[k - 1])}


def _user_components_engine():
    """kb_build/user_components.py, loaded by FILE path relative to this module (the engine
    ships with the code; it self-bootstraps its own sys.path). Lazy and memoized: never
    imported at server boot."""
    import importlib.util
    eng = sys.modules.get("td_user_components_engine")
    if eng is None:
        # Ships-with-the-code module: physical root, not paths.REPO_ROOT
        # (same value as the old parents[2] — pinned by the root AST guard).
        eng_path = _REPO_PHYS / "kb_build" / "user_components.py"
        spec = importlib.util.spec_from_file_location(
            "td_user_components_engine", str(eng_path))
        eng = importlib.util.module_from_spec(spec)
        sys.modules["td_user_components_engine"] = eng
        spec.loader.exec_module(eng)
    return eng


def _custom_parameters(op, network) -> list:
    """The custom parameters an operator of a parsed file declares: name, type and page of
    each, from its .cparm file (ticket 252). A line that cannot be read goes to
    `network.not_read`."""
    cparm = (getattr(op, "extra_files", None) or {}).get("cparm")
    if cparm is None or cparm.is_binary:
        return []
    listed, skipped = _user_components_engine().custom_parameter_list(cparm.content)
    if skipped:
        network.not_read += [f"'{line}' in '{op.path[1:]}.cparm'" for line in skipped]
    return listed


def _summarize_td_network(network, component: Optional[str] = None) -> dict:
    """Compact node/connection summary of a parsed TDNetwork.

    Lists each operator's op_type ("FAMILY:type") and only its NON-DEFAULT
    parameters (TouchDesigner writes only changed params to .parm), each with
    its value and mode (constant/expression/reference/bind), and how many custom
    parameters it has. `component` is the path of the one whose custom parameters
    are listed ("custom_params").
    """
    from core.models import ParameterValue

    scope = "/" + component.strip().strip("/") if component else None
    custom_params: list = []
    operators = []
    for op in network.operators:
        custom = _custom_parameters(op, network)
        own_names = {c["name"] for c in custom}
        params = []
        for pname, pval in (op.parameters or {}).items():
            if isinstance(pval, ParameterValue):
                label, value = _saved_parameter(pval)
            else:
                label, value = "constant", pval
            params.append({"name": pname, "value": value, "mode": label})
            # TouchDesigner's own names are all lower case, and Tint is saved as Tintr, Tintg,
            # Tintb. An Audio VST CHOP's parameters are custom ones in lower case.
            if pname[:1].isupper() or pname in own_names:
                params[-1]["custom"] = True
        record = {
            "path": op.path,
            "op_type": op.op_type or (f"{op.family.value}:{op.type}" if op.family else op.type),
            "params": _collapse_seq_params(params),
        }
        if custom:
            record["custom_param_count"] = len(custom)
            if op.path == scope:
                custom_params = custom
        operators.append(record)

    connections = [
        {"from": c.source, "to": c.target,
         "source_output": c.source_output, "target_input": c.target_input,
         **({"in_op": c.in_op} if c.in_op else {})}
        for c in network.connections
    ]
    by_family = network.statistics.by_family if (network.statistics and network.statistics.by_family) else {}
    return {
        "project_name": network.metadata.project_name,
        "mode": network.metadata.mode,
        "node_count": len(network.operators),
        "connection_count": len(network.connections),
        "by_family": by_family,
        "operators": operators,
        "connections": connections,
        "foreign_refs": _scan_foreign_refs(network),
        "manifest": _component_manifest(network),
        **({"custom_params": custom_params} if custom_params else {}),
    }


def _feedback_tool_names():
    """The registered tool-name inventory, for the feedback identity hash. Resolved
    ONCE at import: asyncio.run is safe here because decoration runs during import,
    before the server's event loop exists. Fail-soft to () (hash simply omitted)."""
    try:
        import asyncio as _asyncio
        return tuple(sorted(t.name for t in _asyncio.run(list_tools())))
    except Exception:
        return ()


@feedback_recorded(
    server="td-builder",
    server_version=SERVER_VERSION,
    kb_root=_KB_ROOT,
    instructions_text=_NON_NEGOTIABLES,
    tool_names=_feedback_tool_names(),
)
async def call_tool(name: str, arguments: dict) -> Sequence[Union[TextContent, ImageContent]]:
    """Handle tool calls: KB readiness gate → dispatch → partial-health advisory."""
    # KB readiness check for KB-dependent tools.
    # If the background warmup hasn't finished yet, wait for it (graph-only tools
    # are let through as soon as the graph half is loaded — status "graph_ready"),
    # but not past KB_WAIT_S: then return a structured "kb_warming" response, so the
    # caller can retry instead of hitting the client timeout. Other calls are
    # answered meanwhile.
    # If the KB partially or fully failed to load (missing files, missing
    # deps, init exception), return a structured error naming the fix.
    if name in _KB_DEPENDENT_TOOLS:
        kb_err = await _kb_wait(needs_semantic=(name in _SEMANTIC_TOOLS))
        if kb_err is not None:
            return [TextContent(
                type="text",
                text=json.dumps({
                    "ok": False,
                    "data": None,
                    "error": kb_err,
                    "meta": {"tool": name, "server": SERVER_NAME},
                }),
            )]

    result = await _dispatch_tool(name, arguments)

    # A "partial" KB is a broken install that still half-works: graph tools
    # proceed on the loaded knowledge_graph, but every KB-dependent response
    # must carry the repair message so the degradation is impossible to miss
    # (owner decision D1, 2026-07-16). Appended as a separate content block so
    # each tool's own payload shape (index 0) stays untouched.
    if name in _KB_DEPENDENT_TOOLS and _KB_STATUS == "partial":
        result = list(result) + [TextContent(
            type="text",
            text=json.dumps({
                "kb_health": {"status": "kb_partial", "message": _KB_REASON},
            }),
        )]
    return result


class ToolFailed(Exception):
    """A failed call on its way to the client: the MCP library answers a raised
    exception with ``isError: true`` and ``str(exception)`` as the text."""


def _is_failed_answer(content) -> bool:
    """True when the answer says the call itself failed. A design found invalid, an
    empty search or a name the KB lacks (``found: false``) is a result, not a failure."""
    text = getattr(content[0], "text", None) if content else None
    if not isinstance(text, str):
        return False
    if text.startswith(("ERROR", "Error:")):
        return True
    if not text.startswith("{"):
        return False
    try:
        data = json.loads(text)
    except ValueError:
        return False
    if data.get("status") == "done" and isinstance(data.get("result"), dict):
        data = data["result"]                          # td_build_status: the build's own
    return (data.get("ok") is False or data.get("success") is False or bool(data.get("error"))
            or str(data.get("status", "")).upper() in ("ERROR", "NOT_IMPLEMENTED"))


@app.call_tool()
async def answer_call(name: str, arguments: dict) -> Sequence[Union[TextContent, ImageContent]]:
    """The one place an answer becomes an MCP result: a failed call is marked as an
    error (same text), so the caller cannot mistake it for a result. In-process
    callers (tests, the evals) use call_tool and read the text themselves."""
    content = await call_tool(name, arguments)
    if _is_failed_answer(content):
        raise ToolFailed("\n\n".join(getattr(c, "text", "") for c in content))
    return content


async def _dispatch_tool(name: str, arguments: dict) -> Sequence[Union[TextContent, ImageContent]]:
    """The tool dispatch body (KB gate and health advisory live in call_tool)."""
    try:
        if name == "hybrid_search":
            query = arguments["query"]
            n_results = arguments.get("n_results", 5)
            compact = arguments.get("compact", True)   # the short form (search_answer)

            if not hybrid_search:
                return [TextContent(type="text", text="ERROR: Hybrid search not initialized")]

            results = hybrid_search.search(query, n_results=n_results)

            # Enrich results with full parameter data from knowledge_graph.
            # hybrid_search.search() returns a dict {query, semantic_results, relationships, ...};
            # the list of per-document hits lives under 'semantic_results', and the operator name
            # lives in each hit's 'metadata' dict.
            #
            # Hydration is bounded so a multi-hit envelope cannot blow up UNDER the reactive
            # HYBRID_SEARCH_MAX_BYTES cap: compact=true omits the parameter dicts entirely;
            # otherwise each hit's dict is capped to PARAM_HYDRATE_CAP items. In BOTH modes
            # the true full counts (parameter_count/ground_truth_param_count) are preserved.
            if knowledge_graph and isinstance(results, dict):
                for result in results.get('semantic_results', []):
                    if not isinstance(result, dict):
                        continue
                    meta = result.get('metadata') if isinstance(result.get('metadata'), dict) else {}
                    op_name = meta.get('operator_name') or result.get('operator_name') or result.get('name')
                    if op_name:
                        try:
                            full_info = knowledge_graph.get_operator_info(op_name)
                            _hydrate_hit_params(result, full_info, compact)
                        except Exception:
                            pass

                if compact:
                    search_answer.short_form(results)
                _shorten_sample_examples(results.get('relationships'))

                # A hit on a guide page (ticket 56): the page's stub and the call that
                # reads it, in place of the old definition and its dead pointer.
                gp = _guide_pages()
                if gp is not None:
                    for result in results.get('semantic_results', []):
                        if isinstance(result, dict):
                            guide_pages.rewrite_hit(result, gp)

            # Output budget (W4b): if the enriched envelope is oversized, shed the
            # per-result parameter lists and add a non-error `_truncation` signal.
            # semantic_results is preserved (test_p03); scorer envelope stays ok.
            if isinstance(results, dict):
                results, _ = fit_search_answer(results, compact)

            return [TextContent(
                type="text",
                text=json.dumps(results)
            )]

        elif name == "register_component":
            # This tool runs the heavy ingest machinery (chromadb +
            # sentence-transformers via the user-components engine, then
            # reload_user_store), which prints. Same stdout->stderr swap as
            # _load_kb, for a process that imports this module.
            _saved_stdout = sys.stdout
            sys.stdout = sys.stderr
            try:
                eng = _user_components_engine()

                def _reg_err(kind, message):
                    return [TextContent(type="text", text=json.dumps({
                        "ok": False, "data": None,
                        "error": {"kind": kind, "message": message},
                        "meta": {"tool": name, "server": SERVER_NAME},
                    }))]

                specs = arguments.get("specs")
                directory = arguments.get("directory")
                if directory and not specs:
                    d = Path(directory)
                    if not d.is_dir():
                        return _reg_err("bad_directory", f"not a directory: {d}")
                    specs = [{"tox_path": str(p)} for p in sorted(d.glob("*.tox"))]
                    if not specs:
                        return _reg_err("empty_directory", f"no .tox files in {d}")
                if not specs or not isinstance(specs, list):
                    return _reg_err("bad_spec",
                                    "'specs' (a list of {tox_path, ...}) or 'directory' "
                                    "is required")

                if arguments.get("prepare", False):
                    try:
                        prepared = eng.prepare_specs(specs)
                    except Exception as e:
                        return _reg_err(getattr(e, "kind", "prepare_failed"), str(e))
                    # CM1: a folder of components can outgrow the answer
                    # budget; whole skeletons come in parts (never cut), like
                    # the other KB answers, and the answer names the next call.
                    paged = _paged_answer(prepared, name, arguments,
                                          arguments.get("part", 1))
                    if isinstance(paged, str):
                        return _reg_err("bad_part", paged)
                    answer = {
                        "ok": True,
                        "prepared": paged if paged is prepared else paged["results"],
                        "next": ("author a discriminating one-line 'summary' (+ optional "
                                 "'use_cases' and per-parameter one-line "
                                 "'parameter_descriptions') for each spec, then call "
                                 "register_component again with prepare=false to commit"),
                        "meta": {"tool": name, "server": SERVER_NAME},
                    }
                    if paged is not prepared:
                        answer["_part"] = paged["_part"]
                    return [TextContent(type="text", text=json.dumps(
                        answer, ensure_ascii=False))]

                # Commit. Pass the server's query encoder into the engine — it unwraps
                # the raw sentence-transformer itself (passages must NEVER be embedded
                # through the _QueryEncoder's prefix/normalize, W7 #24/#43).
                model = getattr(getattr(hybrid_search, "vector_search", None), "model", None)
                try:
                    results = eng.commit_specs(
                        specs,
                        save_to_palette=bool(arguments.get("save_to_palette", False)),
                        folder=arguments.get("folder", "TD_Builder"),
                        overwrite=bool(arguments.get("overwrite", False)),
                        confirm_shadow=bool(arguments.get("confirm_shadow", False)),
                        model=model,
                    )
                except Exception as e:
                    return _reg_err(getattr(e, "kind", "commit_failed"), str(e))

                # In-session searchability (BLOCKER A): reload the live store; only a
                # successful reload may stamp retrievable:true. A failed reload (e.g.
                # RS_DISABLE dense-only mode) still leaves the commit valid —
                # buildable ≠ searchable — and carries the reason.
                committed = [r for r in results if r.get("ok")]
                if committed:
                    reload_ok, reload_reason = hybrid_search.reload_user_store()
                else:
                    reload_ok, reload_reason = False, "no components committed"
                for r in committed:
                    r["retrievable"] = bool(reload_ok)
                    if not reload_ok:
                        r["retrievable_reason"] = reload_reason
                return [TextContent(type="text", text=json.dumps({
                    "ok": bool(committed),
                    "results": results,
                    "meta": {"tool": name, "server": SERVER_NAME},
                }, ensure_ascii=False))]
            finally:
                sys.stdout = _saved_stdout

        elif name == "get_operator_info":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Tools not initialized")]

            operator_name = arguments["operator_name"]
            # Compact by default (an answer too big to read is a spent call): the
            # full form runs to ~86 KB on the heaviest operators.
            compact = arguments.get("compact", True)

            # Guide pages (ticket 56): 'guide:<page>' reads a page even where an
            # operator has the same name; a plain name reads a page no operator answers.
            gp = _guide_pages()
            page_name, forced = guide_pages.GuidePages.strip_prefix(operator_name)
            if forced:
                page = gp.resolve(page_name) if gp else None
                if page is not None:
                    return [TextContent(type="text", text=_guide_answer(gp, page, arguments))]
                sugg = gp.suggest(page_name) if gp else []
                return [TextContent(type="text", text=json.dumps({
                    "found": False,
                    "operator_name": operator_name,
                    "message": f"No guide page named '{page_name}'.",
                    "guide_suggestions": sugg,
                    "hint": ("hybrid_search finds pages by topic; a page's own name (or "
                             "'guide:<page>') reads it."),
                }))]

            # Python classes (ticket 224): 'class:<name>' reads a class even where an
            # operator or a page has the name.
            pc = _python_classes()
            class_name, forced = python_classes.PythonClasses.strip_prefix(operator_name)
            if forced:
                c = pc.resolve(class_name) if pc else None
                if c is not None:
                    return [TextContent(type="text", text=_class_answer(pc, gp, c, arguments))]
                return [TextContent(type="text", text=json.dumps({
                    "found": False,
                    "operator_name": operator_name,
                    "message": f"No Python class named '{class_name}'.",
                    **_no_class(pc, class_name + " Class"),
                }))]

            # Use knowledge_graph (UnifiedGraphQuery) for comprehensive operator info
            info = knowledge_graph.get_operator_info(operator_name)

            # A page answers a name no operator answers, and a name the graph knows
            # only from example networks (an answer with no documentation: 'CHOP',
            # 'OSC'), when the page has text. Not alone where the name is a documented
            # operator's written without its spaces (ticket 85): 'chromakey' is Chroma
            # Key TOP, whose answer names the page; a name of several operators
            # ('leapmotion') answers with the page and the call of each.
            shell = (info is not None and info.get("has_wiki_docs") is False
                     and info.get("has_enriched") is False)
            if pc and (info is None or shell) and not (gp and gp.resolve(operator_name)):
                c = pc.resolve(operator_name)
                if c is not None:
                    return [TextContent(type="text", text=_class_answer(pc, gp, c, arguments))]
            if gp is not None and (info is None or shell):
                page = gp.resolve(operator_name)
                if page is not None and (info is None or page.kind not in guide_pages.NO_TEXT):
                    joined = getattr(knowledge_graph, "documented_without_spaces", None)
                    ops = joined(operator_name) if joined else []
                    if len(ops) == 1:
                        info = knowledge_graph.get_operator_info(ops[0])
                    else:
                        return [TextContent(type="text", text=_guide_answer(
                            gp, page, arguments, operators=ops,
                            python_class=_class_pointer(pc, operator_name)))]

            # On a KB miss, return an explicit, self-describing not-found object instead of
            # the literal JSON `null` (which every downstream json.dumps(info) would emit).
            # Placed before the compact branch so both modes get the same shape.
            if info is None:
                import difflib
                # Union both name sources: this KB build ships with the 58MB graphrag
                # dump dropped, so wiki_data is empty and enriched_wiki carries the names
                # (both are lower-cased keys; KB lookup is case-insensitive).
                candidates = list({
                    *getattr(knowledge_graph, "wiki_data", {}).keys(),
                    *getattr(knowledge_graph, "enriched_wiki", {}).keys(),
                })
                suggestions = (
                    difflib.get_close_matches(operator_name.lower(), candidates, n=3, cutoff=0.6)
                    if candidates else []
                )
                not_found = {
                    "found": False,
                    "operator_name": operator_name,
                    "message": f"No KB entry found for operator '{operator_name}'.",
                    "suggestions": suggestions,
                    "hint": (
                        "Check spelling/family suffix (e.g. 'GLSL POP'); call "
                        "list_pop_operators for the POP family, or "
                        "query_graph(command='family', family=<FAMILY>) to list valid names "
                        "in another family."
                    ),
                }
                guide_sugg = gp.suggest(operator_name) if gp else []
                if guide_sugg:
                    not_found["guide_suggestions"] = guide_sugg
                    not_found["hint"] += (" Close guide page names are in guide_suggestions; "
                                          "read one with operator_name='guide:<page>'.")
                not_found.update(_no_class(pc, operator_name))
                return [TextContent(type="text", text=json.dumps(not_found))]

            guide_pointer = _guide_pointer(gp, operator_name)
            class_pointer = _class_pointer(pc, operator_name, info)

            # Compact mode: return essential fields + all params with types
            if compact and info:
                # Extract all parameters with their types
                params_compact = {}
                wiki_params = info.get("wiki_parameters", {})

                # Handle both dict and list formats
                if isinstance(wiki_params, dict):
                    # Dict format: {"param_code": {"description": ..., ...}}
                    for code, p in wiki_params.items():
                        if isinstance(p, dict):
                            ptype = _param_type(p)
                            desc = p.get("description", "")
                            # Infer type from description if not explicit
                            if ptype == "unknown":
                                desc_lower = desc.lower()
                                if "menu" in desc_lower or "dropdown" in desc_lower:
                                    ptype = "menu"
                                elif "toggle" in desc_lower or "on/off" in desc_lower:
                                    ptype = "toggle"
                                elif any(x in desc_lower for x in ["float", "decimal", "0.0"]):
                                    ptype = "float"
                                elif any(x in desc_lower for x in ["integer", "whole number"]):
                                    ptype = "int"
                            params_compact[code] = ptype
                        else:
                            params_compact[code] = str(type(p).__name__)
                elif isinstance(wiki_params, list):
                    for p in wiki_params:
                        if isinstance(p, dict):
                            code = p.get("code", p.get("name", ""))
                            ptype = _param_type(p)
                            # Normalize type names
                            if "menu" in ptype.lower():
                                ptype = "menu"
                            elif "float" in ptype.lower() or ptype in ["XY", "XYZ", "UV", "RGB", "RGBA"]:
                                ptype = "float"
                            elif "int" in ptype.lower():
                                ptype = "int"
                            elif "str" in ptype.lower():
                                ptype = "str"
                            elif "toggle" in ptype.lower() or "bool" in ptype.lower():
                                ptype = "toggle"
                            params_compact[code] = ptype

                compact_info = {
                    "name": info.get("name"),
                    "family": info.get("family"),
                    "type": info.get("op_type") or info.get("type"),
                    "summary": info.get("summary") or info.get("description", "")[:200],
                    "parameters": params_compact,
                }
                files = {c: _file_note(p) for c, p in _param_records(wiki_params)
                         if _file_note(p)}
                if files:
                    compact_info["file_parameters"] = files
                starts = _starting_values(wiki_params)
                if starts:
                    compact_info["new_operator_starts_at"] = starts
                # Whether exemplars exist is cheap and steers the next call
                # (find_operator_examples); carry it when the KB has it.
                for _k in ("example_count", "has_examples", "lifecycle", "successor"):
                    if _k in info:
                        compact_info[_k] = info[_k]
                if info.get("example_count") == 0:
                    uses = _used_in_other_examples(operator_name)
                    if uses:
                        compact_info["used_in_other_examples"] = uses
                compact_info["_note"] = (
                    "Compact form. For one parameter's description, menu tokens and "
                    "default: get_parameter_detail(operator_name, parameter_name). "
                    "For everything (every parameter's description, can be large): "
                    "get_operator_info(..., compact=false)."
                )
                if starts:
                    build = _starts_build()
                    compact_info["_note"] += (
                        " new_operator_starts_at: these parameters of an operator just made in "
                        f"TouchDesigner{' ' + build if build else ''} do not stand at their "
                        "declared default.")
                if guide_pointer:
                    compact_info["guide_page"] = guide_pointer
                if class_pointer:
                    compact_info["python_class"] = class_pointer
                return [TextContent(
                    type="text",
                    text=json.dumps(compact_info)
                )]

            if guide_pointer:
                info = {**info, "guide_page": guide_pointer}
            if class_pointer:
                info = {**info, "python_class": class_pointer}
            return [TextContent(
                type="text",
                text=json.dumps(info)
            )]
        
        elif name == "query_graph":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]

            command = arguments["command"]
            # Short by default: the long forms run to ~23-34 KB in parts.
            compact = arguments.get("compact", True)

            if command in ("params", "related"):
                operator = arguments.get("operator")
                if not operator:
                    return [TextContent(type="text", text=f"Error: 'operator' required for '{command}' command")]
                params = knowledge_graph.get_operator_parameters(operator)
                if params is None:
                    # An unknown name is said to be unknown, never `null` / `[]`.
                    res = knowledge_graph.resolve_operator(operator)
                    return [TextContent(type="text", text=json.dumps(
                        _unknown_operator(operator, res.get("suggestions"))))]
                if command == "params":
                    result = params
                    if compact and isinstance(params, dict):
                        short = {}
                        for code, p in params.items():
                            p = p if isinstance(p, dict) else {}
                            entry = {k: p[k] for k in ("type", "default") if k in p}
                            if p.get("menuNames"):
                                entry["menu"] = p["menuNames"]
                            elif machine_filled.is_one(operator, code, p):
                                entry["machine_menu"] = True
                            short[code] = entry
                        note = ("Short form: each parameter's type, default and menu "
                                "tokens. get_parameter_detail(operator_name, "
                                "parameter_name) gives one parameter's description; "
                                "compact=false gives every full record (large).")
                        if any(e.get("machine_menu") for e in short.values()):
                            note += (" machine_menu: TouchDesigner fills that menu from the "
                                     "machine it runs on, so the knowledge base keeps no list.")
                        return [TextContent(type="text", text=json.dumps({
                            "operator": operator,
                            "parameters": short,
                            "_note": note,
                        }, default=str))]
                else:
                    result = knowledge_graph.get_related_operators(operator)

            elif command == "family":
                family = arguments.get("family")
                if not family:
                    return [TextContent(type="text", text="Error: 'family' required for 'family' command")]
                if str(family).strip().upper() not in ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP"):
                    return [TextContent(type="text", text=(
                        f"Error: unknown family '{family}'. Use one of CHOP, TOP, SOP, "
                        f"DAT, COMP, MAT, POP."))]

                # Compact (default): the family's documented operator names.
                if compact and hasattr(knowledge_graph, "operator_names_by_family"):
                    names = knowledge_graph.operator_names_by_family(family)
                    if names["operators"]:
                        out = {"family": family.upper(),
                               "count": len(names["operators"]),
                               "operators": names["operators"]}
                        if names["retired"]:
                            out["retired"] = names["retired"]
                        out["_note"] = (
                            "Names only. get_operator_info(name) gives one operator's "
                            "parameters. 'retired' lists the names TouchDesigner renamed, "
                            "replaced or deprecated and what replaced each (null: "
                            "nothing); build the replacement, not them. compact=false "
                            "gives the raw records (large; comes in parts).")
                        return [TextContent(type="text", text=json.dumps(out))]

                result = knowledge_graph.get_operators_by_family(family)
                # Legacy compact (documentation not loaded): names grouped by a name heuristic
                if compact and isinstance(result, list):
                    # Group by function/category based on operator name patterns
                    categories = {}
                    for op in result:
                        if isinstance(op, dict):
                            name = op.get("name", "")
                            # Extract category from name suffix (e.g., "Noise TOP" -> generator)
                            cat = "other"
                            name_lower = name.lower()
                            if any(x in name_lower for x in ["noise", "ramp", "constant", "pattern", "circle", "rectangle"]):
                                cat = "generators"
                            elif any(x in name_lower for x in ["blur", "level", "edge", "sharpen", "hsv", "composite"]):
                                cat = "filters"
                            elif any(x in name_lower for x in ["math", "logic", "trigger", "count", "compare"]):
                                cat = "math"
                            elif any(x in name_lower for x in ["in", "out", "null", "select", "switch"]):
                                cat = "utilities"
                            elif any(x in name_lower for x in ["file", "movie", "audio", "video"]):
                                cat = "io"
                            elif any(x in name_lower for x in ["transform", "crop", "tile", "flip"]):
                                cat = "transform"
                            elif any(x in name_lower for x in ["render", "geo", "light", "camera"]):
                                cat = "3d"
                            elif any(x in name_lower for x in ["chop", "top", "sop", "dat"]):
                                cat = "conversion"
                            if cat not in categories:
                                categories[cat] = []
                            categories[cat].append(name)

                    compact_result = {
                        "family": family,
                        "count": len(result),
                        "categories": {k: sorted(v) for k, v in sorted(categories.items())},
                        "_note": "Use compact=false for full operator details"
                    }
                    return [TextContent(
                        type="text",
                        text=json.dumps(compact_result)
                    )]

            else:
                return [TextContent(type="text", text=f"Error: Unknown command '{command}'")]

            # Answer budget (TE1): over it, the answer comes in parts.
            note = {
                "family": "compact=true (the default) gives the family's operator names in one answer.",
                "params": ("compact=true (the default) gives every parameter's type, default "
                           "and menu tokens in one answer; get_parameter_detail(operator_name, "
                           "parameter_name) gives one parameter."),
            }.get(command, "")
            return [TextContent(
                type="text",
                text=_paged_text(result, "query_graph", arguments, note)
            )]
        
        elif name == "list_pop_operators":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            # B22 — delegate to the canonical enumeration used by query_graph(family='POP').
            # Previously this inline-iterated knowledge_graph.nodes (enhanced graph only) and
            # missed wiki-side operators, returning 95 while query_graph(family='POP') returned 100.
            # B28 — drop meta entries (`masterPOP`, `_conceptsPOP` etc.) that aren't real operators.
            ops = knowledge_graph.get_operators_by_family("POP") or []
            result = [
                {
                    "name": op.get("name", ""),
                    "family": (op.get("data") or {}).get("family", "POP"),
                }
                for op in ops
                if op.get("name", "")
                and not op.get("name", "").startswith("_")
                and not op.get("name", "").lower().startswith("master")
            ]
            return [TextContent(
                type="text",
                text=json.dumps(result)
            )]

        elif name == "find_operator_examples":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            # One named example in full (the follow-up the short form points to).
            example_id = (arguments.get("example_id") or "").strip()
            if example_id:
                ex = knowledge_graph.get_example(example_id)
                if ex is None:
                    return [TextContent(type="text", text=json.dumps({
                        "_resolution": "unknown-example",
                        "example_id": example_id,
                        "message": (f"No example network has the id '{example_id}'. Ids look "
                                    f"like 'TOP/noiseTOP/example1'; "
                                    f"find_operator_examples(operator=...) lists them."),
                    }))]
                return [TextContent(type="text", text=_paged_text(
                    ex, "find_operator_examples", arguments))]
            # Accept both `operator` (schema) and `operator_name` (consistent with
            # get_operator_info/get_parameter_detail) so callers using either work.
            operator = arguments.get("operator") or arguments.get("operator_name")
            if not operator:
                return [TextContent(type="text", text="Error: 'operator' (or 'operator_name') is required")]
            limit = arguments.get("limit", 10)
            # B24 — optional `family` disambiguates bare names. Also accepts
            # colon-form ('TOP:noise') / suffixed-form ('noiseTOP') in the
            # `operator` arg itself; the backend normalises both.
            family = arguments.get("family")
            result = knowledge_graph.find_examples_by_operator(
                operator, limit, family=family,
            )
            if arguments.get("compact", True):
                # Short by default; one example in full by example_id.
                res = knowledge_graph.resolve_operator(operator, family)
                refs = res.get("operators") or []
                tokens = [t for r in refs for t in r.get("tokens", [])]
                display = refs[0]["name"] if len(refs) == 1 else None
                return [TextContent(type="text", text=_paged_text(
                    _examples_short(result, tokens, operator, display),
                    "find_operator_examples", arguments,
                    "A smaller `limit` returns fewer examples in one answer.",
                    list_key="examples"))]
            # Answer budget (TE1): over it, whole examples come in parts.
            return [TextContent(
                type="text",
                text=_paged_text(result, "find_operator_examples", arguments,
                                 "A smaller `limit` returns fewer examples in one answer.")
            )]

        elif name == "find_operator_combination":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            operator_types = arguments.get("operator_types", [])
            require_connection = arguments.get("require_connection", True)
            limit = arguments.get("limit", 5)
            result = knowledge_graph.find_examples_by_operator_combination(
                operator_types, require_connection, limit
            )
            return [TextContent(
                type="text",
                text=_paged_text(result, "find_operator_combination", arguments,
                                 "A smaller `limit` returns fewer examples in one answer.")
            )]

        elif name == "find_parameter_usage":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            operator_type = arguments.get("operator_type")
            parameter_name = (arguments.get("parameter_name") or "").strip() or None
            limit = arguments.get("limit", 10)
            # Short by default: the long form runs to ~20-50 KB in parts.
            compact = arguments.get("compact", True)
            if not operator_type:
                return [TextContent(type="text", text=(
                    "Error: 'operator_type' is required, e.g. 'Noise TOP', 'noiseTOP' "
                    "or 'TOP:noise'."))]
            # Same name resolution as get_operator_info / find_operator_examples:
            # 'Noise TOP', 'noiseTOP' and 'TOP:noise' all name the operator.
            res = knowledge_graph.resolve_operator(operator_type)
            refs = res.get("operators") or []
            if res.get("status") == "unknown" or not refs:
                return [TextContent(type="text", text=json.dumps(
                    _unknown_operator(operator_type, res.get("suggestions"))))]
            if compact:
                return [TextContent(type="text", text=json.dumps(
                    _parameter_usage_short(refs, operator_type, parameter_name),
                    default=str))]
            tokens = [t for r in refs for t in r.get("tokens", [])]
            result = knowledge_graph.find_parameter_usage(
                operator_type, parameter_name, limit, op_tokens=tokens
            )
            if not result:
                # Say why it is empty (no examples / parameter never set / no such
                # parameter) instead of a bare [].
                return [TextContent(type="text", text=json.dumps(
                    _parameter_usage_short(refs, operator_type, parameter_name),
                    default=str))]
            if len(refs) > 1:
                names = [r["name"] for r in refs]
                result = {
                    "_resolution": "multi-family",
                    "_query": operator_type,
                    "_families": [r["family"] for r in refs],
                    "message": (f"'{operator_type}' names {len(names)} operators "
                                f"({', '.join(names)}); these hits cover all of them. "
                                f"Name one (e.g. '{names[0]}') to narrow them."),
                    "results": result,
                }

            # Answer budget (TE1): over it, whole hits come in parts.
            return [TextContent(
                type="text",
                text=_paged_text(result, "find_parameter_usage", arguments,
                                 "compact=true (the default) gives the parameters, "
                                 "values, counts and example ids in one answer.",
                                 list_key="results")
            )]

        elif name == "find_similar_networks":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            example_id = arguments.get("example_id")
            limit = arguments.get("limit", 5)
            result = knowledge_graph.find_similar_networks(example_id, limit)
            if not result and hasattr(knowledge_graph, "get_example") \
                    and knowledge_graph.get_example(example_id or "") is None:
                result = {
                    "_resolution": "unknown-example",
                    "example_id": example_id,
                    "similar": [],
                    "message": (f"No example network has the id '{example_id}'. Ids look "
                                f"like 'CHOP/analyzeCHOP/example1'; find_operator_examples "
                                f"lists them."),
                }
            return [TextContent(
                type="text",
                text=json.dumps(result)
            )]

        elif name == "get_parameter_detail":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            operator_name = arguments.get("operator_name")
            parameter_name = arguments.get("parameter_name")

            # Get operator info
            info = knowledge_graph.get_operator_info(operator_name)
            if not info:
                sugg = (knowledge_graph.suggest_operator_names(operator_name or "")
                        if hasattr(knowledge_graph, "suggest_operator_names") else [])
                return [TextContent(type="text", text=(
                    f"Operator '{operator_name}' not found"
                    + (f"; did you mean {', '.join(sugg)}?" if sugg else ".")
                    + " Name it as 'Noise TOP', 'noiseTOP' or 'TOP:noise'."))]

            # Find the specific parameter - handle both dict and list formats.
            wiki_params = info.get("wiki_parameters", {})

            # 1) The parameter of that name, of an old name, or the compound parameter it is
            #    a component of; a name that fits several is answered below.
            param_detail, candidate = _param_by_any_name(
                wiki_params, parameter_name, operator_name)
            fits, by_old_name = _params_meant(wiki_params, parameter_name)

            # 2) A repeating block (ticket 224): block N answers with the entry of block 0,
            #    the only one the KB holds; 'numconst' with the sequence.
            if param_detail is None and len(fits) < 2:
                param_detail = _param_of_a_later_block(
                    wiki_params, parameter_name, operator_name)
                if param_detail is None:
                    counts = _count_of_blocks(wiki_params, operator_name, parameter_name)
                    if counts:
                        return [TextContent(type="text", text=json.dumps(counts))]

            warning = _lifecycle_warning(operator_name, info)
            if not param_detail and len(fits) > 1:
                names = ", ".join(f"'{c}'" for c in fits)
                msg = (f"'{parameter_name}' is an old name of {len(fits)} parameters of "
                       f"'{operator_name}': {names}. Ask again with one of these names."
                       if by_old_name else
                       f"'{parameter_name}' fits {len(fits)} parameters of '{operator_name}' "
                       f"whose names differ only by case: {names}. Ask again with the exact "
                       f"spelling of one.")
                return [TextContent(type="text", text=f"{msg} {warning}".strip())]
            if not param_detail:
                msg = f"Parameter '{parameter_name}' not found on operator '{operator_name}'"
                if warning and not _param_codes_of(wiki_params):
                    # A pointer keeps no parameters: say where they went.
                    return [TextContent(type="text", text=f"{msg}. {warning}")]
                if candidate:
                    msg += f" (also checked '{candidate}' as a possible compound parent; not found)"
                # Ticket 19: offer the operator's own nearest names (never invented ones),
                # or say how many there are, so a typo is not a dead end.
                nearest = _nearest_param_codes(wiki_params, parameter_name)
                if nearest:
                    msg += f". Closest names on this operator: {', '.join(nearest)}."
                else:
                    msg += (f". No close match among its {len(_param_codes_of(wiki_params))} "
                            f"parameters; call get_operator_info for the full list.")
                if warning:
                    msg += f" {warning}"
                return [TextContent(type="text", text=msg)]

            if warning:
                param_detail["operator_lifecycle"] = info.get("lifecycle")
                param_detail["successor"] = info.get("successor")
                param_detail["warning"] = warning
            return [TextContent(
                type="text",
                text=json.dumps(param_detail)
            )]

        elif name == "get_network_patterns":
            if not knowledge_graph:
                return [TextContent(type="text", text="ERROR: Knowledge graph not available")]
            min_frequency = arguments.get("min_frequency", 5)
            result = knowledge_graph.get_network_patterns(min_frequency)
            return [TextContent(
                type="text",
                text=json.dumps(result)
            )]

        elif name == "td_build_project":
            # Support both 'design' (simple) and 'network_design' (advanced with containers)
            network_design = arguments.get("network_design")
            design = arguments.get("design", {})
            table_data = arguments.get("table_data", {})
            project_name = arguments.get("project_name")
            output_dir = arguments.get("output_dir")
            mode = arguments.get("mode", "tox")

            # Ticket 151: no design, or one no build would read whole, is refused here,
            # before its types are judged and before a background build starts.
            refusal = (_no_design_given(arguments)
                       or _the_design_itself(network_design or design)[1]
                       or _lists_beside_an_empty_design(arguments)
                       or _with_table_data({}, table_data)[1])
            if refusal:
                return [TextContent(type="text", text=json.dumps(refusal))]

            # B08 — pre-validate operator types against OperatorRegistry. Catches
            # invented type strings (e.g. "POP:sourcePOP") before producing a broken .tox.
            # At any depth, and judged as td_validate judges them (ticket 84).
            if UNIFIED_SYSTEM_ENABLED:
                refusal = _type_refusal(network_design or design)
                if refusal:
                    return [TextContent(type="text", text=json.dumps(refusal))]

            # Ticket 271: a name that is more than a name, before a background build starts.
            refusal = _refused_name(project_name)
            if refusal:
                return [TextContent(type="text", text=json.dumps(refusal))]

            # Ticket 164: lists given beside the design, which the build's answer names.
            loose = _lists_beside_the_design(arguments)
            more = {"not_read": loose} if loose else {}

            # Opt-in async (R2-A): run the build in a background thread and return a job id
            # immediately, so a long build never hits the MCP client's ~45s tool-call timeout.
            # Pre-validation above already ran synchronously, so bad input still fails fast.
            if bool(arguments.get("async_build")):
                job_id = _start_build_job(network_design, design, table_data,
                                          project_name, output_dir, mode, **more)
                return [TextContent(type="text", text=json.dumps({
                    "status": "STARTED",
                    "job_id": job_id,
                    "hint": "Poll td_build_status with this job_id; the .tox completes on disk.",
                }))]

            # Synchronous (default, unchanged behavior).
            result = await _run_build(network_design, design, table_data,
                                      project_name, output_dir, mode, **more)
            # Result-envelope pull pointer (D2 / item 3b): cheap reminder that
            # rides the build result to surfaces where instructions= is dropped.
            if isinstance(result, dict):
                result.setdefault("non_negotiables", "docs/NON_NEGOTIABLES.md")
            return [TextContent(type="text", text=json.dumps(result))]

        elif name == "td_build_status":
            job_id = arguments.get("job_id")
            if not job_id:
                return [TextContent(type="text", text=json.dumps({
                    "status": "ERROR", "message": "Missing required argument 'job_id'."}))]
            with _build_lock:
                job = _build_jobs.get(job_id)
                snapshot = dict(job) if job else None
            if snapshot is None:
                return [TextContent(type="text", text=json.dumps({
                    "status": "ERROR",
                    "message": f"Unknown job_id: {job_id}",
                    "hint": "Job ids are not persisted across server restarts.",
                }))]
            started = snapshot.get("started")
            if started is not None:
                end = snapshot.get("finished") or time.time()
                snapshot["elapsed"] = round(end - started, 2)
            return [TextContent(type="text", text=json.dumps(snapshot, default=str))]

        elif name == "td_validate":
            if not UNIFIED_SYSTEM_ENABLED:
                return [TextContent(type="text", text=json.dumps({
                    "error": "Unified system validation not available",
                    "hint": "Check unified_system imports"
                }))]

            try:
                network_json = arguments.get("network")
                if not network_json:
                    return [TextContent(type="text", text="Error: 'network' is required")]

                format_layer = arguments.get("format_layer", "builder")
                verbose = arguments.get("verbose", False)

                # Ticket 88: the rows of the `table_data` argument, read as the build
                # reads them (the same merge, the same refusal).
                # Ticket 151: the design itself first, out of its "network_design"
                # wrapper, as the build takes it. A wrapper no build would read whole
                # is left as it is: from_builder refuses it below, as the build does
                # before it looks at any rows.
                from core import design as design_reader
                not_read = design_reader.unread_notes(network_json)    # the wrapper's too
                if format_layer == "builder" and not design_reader.wrapper_problems(network_json):
                    network_json = design_reader.network_of(network_json)
                    merged, refused = _with_table_data(
                        network_json, arguments.get("table_data"))
                    if refused:
                        return [TextContent(type="text", text=json.dumps({
                            "valid": False, "total_errors": 1, "total_warnings": 0,
                            "errors": [{"stage": "schema", "message": refused["message"],
                                        "severity": "error"}],
                            "warnings": [],
                        }))]
                    network_json = merged

                # Convert to TDNetwork if needed. 'extended' exists only as the
                # in-memory TDNetwork hub — there is no Extended JSON (de)serializer,
                # so refuse it honestly instead of silently parsing as builder.
                if format_layer == "builder":
                    network = _converter.from_builder(network_json)
                    network.unread_key_findings = not_read
                elif format_layer == "canonical":
                    network = _converter.from_canonical(network_json)
                else:
                    return [TextContent(type="text", text=json.dumps({
                        "status": "NOT_IMPLEMENTED",
                        "error": f"format_layer '{format_layer}' is not implemented in this release.",
                        "hint": "Use 'builder' or 'canonical'. 'extended' is the internal in-memory "
                                "representation and has no JSON form to validate.",
                    }))]

                # Validate
                meta = network_json.get("meta") if isinstance(network_json, dict) else None
                project_name = (meta.get("project_name") if isinstance(meta, dict) else None) or "network"
                report = _validator.validate(network, project_name)

                # Build response
                result = {
                    "valid": report.valid,
                    "total_errors": report.total_errors,
                    "total_warnings": report.total_warnings,
                    "errors": [_validate_finding(e) for e in report.get_errors()],
                    "warnings": [_validate_finding(w) for w in report.get_warnings()]
                }

                # Ticket 257: every operator whose family was guessed, with the family taken
                # (the build answers with the same list)
                from core import family_guess as _family_guess
                guessed = _family_guess.listed(getattr(network, "family_guess_list", None))
                if guessed:
                    result["families_guessed"] = guessed

                if verbose:
                    result["stages"] = {}
                    for stage_report in report.stages:
                        result["stages"][stage_report.stage] = {
                            "passed": stage_report.status == "PASS",
                            "errors": len(stage_report.errors),
                            "warnings": len(stage_report.warnings)
                        }

                return [TextContent(type="text", text=json.dumps(_validate_lists_that_fit(result)))]
            except Exception as e:
                # A design that cannot be read is an ordinary verdict, one error per fault,
                # each naming the node and the form to use. It stops where any other answer
                # does (ticket 169).
                problems = getattr(e, "problems", None)
                if problems:
                    return [TextContent(type="text", text=json.dumps(
                        _validate_lists_that_fit(_refused_answer(problems))))]
                # Anything else is a fault of td_validate itself: the trace goes to the
                # server log, never to the caller (it names local folders).
                import traceback
                from feedback import scrub_text
                print(f"td_validate failed:\n{traceback.format_exc()}", file=sys.stderr)
                return [TextContent(type="text", text=json.dumps({
                    "error": scrub_text(f"Validation error ({type(e).__name__}): {e}")[:2000],
                    "hint": "td_validate could not check this design; this is a fault in the "
                            "validator, not necessarily in the design. Fix any error it names, "
                            "else build with td_build_project, which checks the design again.",
                }))]

        elif name == "td_convert":
            if not UNIFIED_SYSTEM_ENABLED:
                return [TextContent(type="text", text=json.dumps({
                    "error": "Unified system format converter not available",
                    "hint": "Check unified_system imports"
                }))]

            try:
                network_json = arguments.get("network")
                if not network_json:
                    return [TextContent(type="text", text="Error: 'network' is required")]

                source_layer = arguments.get("source_layer")
                target_layer = arguments.get("target_layer")

                if not source_layer or not target_layer:
                    return [TextContent(type="text", text="Error: 'source_layer' and 'target_layer' are required")]

                # 'extended' is the internal in-memory hub (TDNetwork) — there is no
                # Extended JSON (de)serializer, so refuse it with a clear error
                # instead of mislabeling builder JSON as extended.
                if source_layer not in ("builder", "canonical") or target_layer not in ("builder", "canonical"):
                    bad = source_layer if source_layer not in ("builder", "canonical") else target_layer
                    return [TextContent(type="text", text=json.dumps({
                        "status": "NOT_IMPLEMENTED",
                        "error": f"format layer '{bad}' is not implemented in this release.",
                        "hint": "Use 'builder' or 'canonical'. Conversion already passes through the "
                                "internal Extended (TDNetwork) hub; it has no JSON form to emit or ingest.",
                    }))]

                # Through the Extended hub (in-memory); a design the canonical form cannot
                # hold whole is refused by name, never cut down (ticket 186).
                result_json = _converter.convert(network_json, source_layer, target_layer)

                return [TextContent(type="text", text=json.dumps(result_json))]
            except Exception as e:
                return [TextContent(type="text", text=json.dumps({
                    "error": f"Conversion error: {_what_failed('td_convert', e)}",
                }))]

        elif name == "get_expert_prompt":
            # An argument sent empty counts as not sent: some clients send every one.
            expert_name = arguments.get("expert_name") or None
            skill_file = arguments.get("skill_file")
            if skill_file is None or skill_file == "":
                skill_file = None
            if expert_name is not None and skill_file is not None:
                prompt_content = ("ERROR: give expert_name or skill_file, not both: an "
                                  "expert's prompt and a skill file are separate answers.")
            elif skill_file is not None:
                prompt_content = _skill_file_answer(skill_file, arguments.get("part", 1))
            elif expert_name is None:
                prompt_content = (
                    "ERROR: give expert_name (" + ", ".join(AVAILABLE_EXPERTS) + ") or "
                    f'skill_file (a file of the "{skill_pages.SKILL}" skill; '
                    f"skill_file={skill_pages.LIST!r} names them).")
            else:
                phase = arguments.get("phase", "build")
                prompt_content = load_expert_prompt(expert_name, phase)
                if not prompt_content.startswith("ERROR"):
                    prompt_content = _expert_prompt_part(
                        prompt_content, expert_name, phase, arguments.get("part", 1))
            return [TextContent(
                type="text",
                text=prompt_content
            )]

        elif name == "get_server_info":
            # Diagnose a degraded retrieval install (reranker/BM25 missing => hybrid_search
            # scores are rank-fusion only) without reading server stdout. Guarded so a
            # not-yet-initialized adapter never raises here.
            _rs = getattr(hybrid_search, "retrieval_stack", None) if hybrid_search else None
            info = {
                "ok": True,
                "data": {
                    "server_name": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "kb_version": _KB_MANIFEST_VERSION,
                    "compat": _COMPAT,
                    # KB health in one call (owner D3, 2026-07-16). kb_status:
                    # pending|warming|graph_ready|ready|partial|failed
                    # (graph_ready = exact lookups work, semantic search still
                    # loading); kb_reason carries
                    # the repair message (null when healthy). dense_count is
                    # the vector-store document count measured at KB load
                    # (null = not measured yet; 0 = present but EMPTY — the
                    # trap where semantic search returns nothing forever).
                    "kb_status": _KB_STATUS,
                    "kb_reason": _KB_REASON or None,
                    "retrieval_backend": {
                        "reranker_active": getattr(_rs, "_reranker", None) is not None,
                        "bm25_active": getattr(_rs, "_bm25", None) is not None,
                        "dense_count": _DENSE_COUNT,
                        "dense_count_note": _dense_count_note(),
                        "vector_db_present": vectordb_path.exists(),
                    },
                    "kb_root": str(_KB_ROOT),
                    "script_path": str(Path(__file__).resolve()),
                    "cwd": os.getcwd(),
                    "python": sys.version.split()[0],
                    "td_live_enabled": TD_LIVE_ENABLED,
                    # Pull-side delivery of the non-negotiables (D2 / item 3b): the
                    # only channel that reaches surfaces where `instructions=` is
                    # dropped (Claude Desktop chat, Cursor). This is the offline
                    # server, so it returns the offline-scoped payload (== this
                    # server's own instructions=) so the model can recover the
                    # rules after compaction.
                    "non_negotiables": _NON_NEGOTIABLES,
                    "non_negotiables_file": "docs/NON_NEGOTIABLES.md",
                },
                "meta": {"tool": "get_server_info", "server": SERVER_NAME},
            }
            return [TextContent(type="text", text=json.dumps(info))]

        elif name == "expand_toe_file":
            import shutil as _shutil
            import subprocess as _subprocess
            import tempfile as _tempfile
            from core.unpacking import half_expanded, not_taken_in, unpack

            incomplete = None     # what toeexpand or the parser left out (tickets 228, 252)

            def _expand_err(msg, hint=None):
                err = {"message": msg}
                if hint:
                    err["hint"] = hint
                if incomplete:
                    err["incomplete"] = incomplete
                return [TextContent(type="text", text=json.dumps({
                    "ok": False, "data": None, "error": err,
                    "meta": {"tool": "expand_toe_file", "server": SERVER_NAME},
                }))]

            toe_path_arg = arguments.get("toe_path") or arguments.get("path")
            out_mode = (arguments.get("mode") or "summary").lower()
            if not toe_path_arg:
                return _expand_err("Missing required argument 'toe_path' (or 'path').")
            if out_mode not in ("summary", "full"):
                return _expand_err(f"Invalid mode '{out_mode}'. Use 'summary' or 'full'.")
            component_arg = (arguments.get("component") or "").strip() or None
            src = Path(toe_path_arg)
            if not src.exists():
                return _expand_err(f"Path not found: {src}",
                                   "Pass an absolute path to a .toe/.tox file or an expanded .toe.dir/.tox.dir.")

            cleanup_dir = exe = own_name = None
            expander_said = b""
            if src.is_dir() and src.name.endswith(".dir"):
                toe_dir = src
            elif src.is_file() and src.suffix.lower() in (".toe", ".tox"):
                from paths import resolve_td_tool
                exe = resolve_td_tool("toeexpand")
                if not exe:
                    return _expand_err(
                        "toeexpand not found.",
                        "Install TouchDesigner (it provides toeexpand), set TD_TOEEXPAND/TD_BIN_DIR, "
                        "or pass an already-expanded .toe.dir.")
                cleanup_dir = work = Path(_tempfile.mkdtemp(prefix="tdb_"))
                own_name = src.name
                try:
                    toe_dir, proc = unpack(src, exe, work, EXPAND_TIMEOUT_S)
                except _subprocess.TimeoutExpired:
                    _shutil.rmtree(work, ignore_errors=True)
                    return _expand_err(
                        f"toeexpand exceeded {EXPAND_TIMEOUT_S}s and was aborted.",
                        "The .toe/.tox may be very large; note the MCP client's own ~45s "
                        "tool-call timeout may also fire first.")
                expander_said = proc.stderr or b""
                if toe_dir is None:
                    _shutil.rmtree(work, ignore_errors=True)
                    return _expand_err(
                        f"toeexpand produced no .dir output (rc={proc.returncode}).",
                        (expander_said or proc.stdout or b"").decode(
                            "utf-8", errors="replace").strip()[:500] or None)
            else:
                return _expand_err(f"Unsupported input: {src}",
                                   "Expected a .toe/.tox file or an expanded .toe.dir/.tox.dir.")

            expand_truncated = False
            part_meta = None
            try:
                incomplete = half_expanded(toe_dir, expander_said, exe, own_name)
                from parsers.lossless_parser import parse_toe_lossless
                network = parse_toe_lossless(toe_dir, registry=None, verbose=False,
                                             name=own_name)
                summary = (None if out_mode == "full"
                           else _summarize_td_network(network, component_arg))
                incomplete = " ".join(filter(None, [
                    incomplete, not_taken_in(network.not_read)])) or None
                room = ANSWER_MAX_BYTES - _ENVELOPE_MARGIN - len(json.dumps(incomplete or ""))
                if out_mode == "full":
                    from core.lossless_json import to_lossless_json_dict
                    data = to_lossless_json_dict(network)
                    if component_arg:
                        data = _scope_lossless(data, component_arg)
                        if data is None:
                            return _expand_err(
                                f"No operator at component path '{component_arg}'.",
                                "Use a COMP path from mode='summary' (its component_tree) "
                                "or from part 1's `components` list, e.g. '/project1/scene'.")
                    # Answer budget: over it, the lossless JSON comes in
                    # parts of whole entries (never withheld); joined, the parts
                    # are the full round-trippable JSON.
                    view = _full_view(data, arguments.get("part", 1), arguments, room)
                    if isinstance(view, str):
                        return _expand_err(view.removeprefix("ERROR: "))
                    if "_part" in view:
                        part_meta, data = view["_part"], view["data"]
                    else:
                        data = view
                else:
                    # Answer budget: over it, the summary becomes an overview
                    # that says how to open one component at a time.
                    data = _summary_view(summary, component=component_arg, max_bytes=room)
                    if data is None:
                        return _expand_err(
                            f"No operator at component path '{component_arg}'.",
                            "Call expand_toe_file without 'component' and use a path from "
                            "the overview's component_tree (absolute, e.g. '/project1/scene').")
                    expand_truncated = "_truncated" in data
            except Exception as pe:
                return _expand_err(f"Failed to parse expanded network: {pe}")
            finally:
                if cleanup_dir is not None:
                    _shutil.rmtree(cleanup_dir, ignore_errors=True)

            _meta = {"tool": "expand_toe_file", "server": SERVER_NAME, "mode": out_mode}
            if expand_truncated:
                _meta["truncated"] = True
            envelope = {"ok": True}
            if incomplete:
                envelope["incomplete"] = incomplete
            if part_meta is not None:
                envelope["_part"] = part_meta
            envelope.update({"data": data, "meta": _meta})
            return [TextContent(type="text", text=json.dumps(envelope, default=str))]

        # (Live-TD tools are dispatched by the separate td-builder-live server;
        # this offline server has no live handlers.)
        else:
            return [TextContent(
                type="text",
                text=f"Error: Unknown tool '{name}'"
            )]
            
    except Exception as e:
        return [TextContent(type="text", text=f"Error: {_what_failed(name, e)}")]


async def main():
    """Run the MCP server"""
    # The real stdout belongs to the JSON-RPC protocol alone: it is wrapped for
    # stdio_server() the way the library wraps it, and sys.stdout stays stderr.
    # See top-of-file stdout-pollution guard.
    protocol_out = TextIOWrapper(_real_stdout.buffer, encoding="utf-8")
    print(
        f"[td-builder] {SERVER_NAME} v{SERVER_VERSION} starting | "
        f"script={Path(__file__).resolve()} | cwd={os.getcwd()} | "
        f"td_live={TD_LIVE_ENABLED}",
        file=sys.stderr,
    )
    # Warm the KB in the background so the first KB-dependent tool call
    # doesn't pay for the load (about half a minute) on a silent socket.
    # Non-blocking: get_server_info / live-TD stay instant; a first
    # KB call either finds it already warm or waits for it (_kb_wait).
    #
    # Delay 2s before kicking off the load, so the MCP `initialize` answer is
    # out before the imports compete for the interpreter (clients give the
    # handshake 60s).
    def _delayed_kb_warmup():
        time.sleep(2.0)
        _ensure_kb()
    # Before the warm-up and before the first read: on Windows the load would
    # otherwise stop whenever the client is quiet (see stdio_input).
    private_stdin = take_stdin()
    global _KB_WARMUP_PLANNED
    _KB_WARMUP_PLANNED = True
    threading.Thread(target=_delayed_kb_warmup, name="kb-warmup", daemon=True).start()
    try:
        async with stdio_server(
            stdin=anyio.wrap_file(private_stdin) if private_stdin is not None else None,
            stdout=anyio.wrap_file(protocol_out),
        ) as (read_stream, write_stream):
            await app.run(
                read_stream,
                write_stream,
                app.create_initialization_options()
            )
    finally:
        # Give the stream back: dropping the wrapper would close the real stdout.
        with contextlib.suppress(OSError, ValueError):
            protocol_out.detach()

if __name__ == "__main__":
    asyncio.run(main())
