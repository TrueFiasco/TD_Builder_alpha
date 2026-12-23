#!/usr/bin/env python3
r"""Shared environment-identity stamp for BOTH eval harnesses (design §7/§8).

Imported by eval/agent_eval/run_agent_eval.py and (via importlib, to avoid a
module-name collision on sys.path) by eval/run_eval.py. Stdlib-only on purpose:
this module must be importable in every lane, including the light-deps CI lanes.

The identity block answers "what exactly produced this number?". Comparisons
across differing identity REFUSE by default (--allow-identity-drift overrides,
marking the report NON-COMPARABLE). A missing identity (pre-§8 baselines) is
"unknown": warn and proceed, never refuse.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

# Fields whose mismatch makes two RETRIEVAL results non-comparable (run_eval).
KB_IDENTITY_FIELDS = ("kb_manifest_version", "kb_sha")

# Fields whose mismatch makes two AGENT-EVAL results non-comparable (§7).
# live_tool_inventory_hash (added 2026-07-14, PR #24/#26 re-bless): the offline
# tool_inventory_hash is BLIND to the separate td-builder-live surface (proven:
# it stayed 1c81e8b4… across the 21→22 get_glsl_status change), so the live
# inventory is stamped as its own field. Pre-existing baselines lack it — that
# reads as "unknown" (warn, don't refuse) by design.
# user_store (added 2026-07-16, W7 re-bless, owner decision ⑥): what USER
# component store the run could see — "absent" for a hermetic (pinned-empty)
# run, else a content sha. The W7 pins (mcp.eval.json.tmpl per-trial,
# _server.py pre-import) should make every eval run "absent"; a deliberately
# dirty run (or a pin regression) therefore REFUSES --compare instead of
# silently measuring KB ∪ user-store under a KB-only identity.
# setting_sources (added 2026-12-23, code review 2026-12-23 range 2): the
# settings files a Lane-M trial's CLI loads (`--setting-sources`). From pull
# request 139 every arm loads the project's only; before it the guided and
# bare arms passed no flag, so the CLI loaded its default sources, the
# maintainer's user settings (hooks, plugins) among them, while the skill arm
# passed "project" from its first day. A model-lane identity WITHOUT the field
# therefore has a known value, not an unknown one: with_known_setting_sources
# fills it in, so a compare across the change refuses instead of proceeding.
# None on the replay lane, which starts no CLI (excluded there, like model_id).
AGENT_IDENTITY_FIELDS = (
    "scenario_set_version", "model_id", "cli_version",
    "kb_manifest_version", "kb_sha", "tool_inventory_hash",
    "live_tool_inventory_hash", "guidance_hash", "user_store",
    "setting_sources",
)
# What `claude -p` loads with no --setting-sources: the user's, the project's
# and the local settings, in the flag's own spelling.
CLI_DEFAULT_SETTING_SOURCES = "user,project,local"

# Soft-warn tier (hygiene bundle H4b): mismatch prints a WARNING in --compare
# but NEVER refuses and never touches the exit code. engine_code_hash flips on
# ANY *.py edit under MCP/engine OR MCP/server_core/meta_agentic/execution
# (the builder, ToeBuilderBridge -- widened per issue 18's PR7 ruling),
# comments included -- acceptable ONLY because this tier warns; it is not fit
# for the refuse tuple. It closes the
# server_version blind spot: a hand-bumped constant that stayed "0.2.0" across
# builder changes that materially altered behavior (baseline _provenance
# mixed_snapshot_disclosure: s01-s09 captured on a 4-stage validation
# pipeline, s10-s14 on a 6-stage one, identity blind to the difference).
# Those two numbers are HISTORY and stay as written -- they describe the
# pipeline each snapshot actually ran on. Current main runs SEVEN stages
# (MCP/engine/validation/pipeline.py appends 7); the "2.5"/"3.5" stage labels
# in that file's comments are why 5 and 6 keep being miscounted.
# server_version joined this tier at the 0.2.1 bump: it is the release label of
# the code under test, not part of the yardstick. In the refuse tier every
# version bump switched the nightly replay compare off until a hand refresh,
# though the replay re-measures exactly that code; engine_code_hash, the finer
# code fingerprint, already only warns.
AGENT_IDENTITY_WARN_FIELDS = ("engine_code_hash", "server_version")

# A/B guidance arms (2026-12-18, AB_GUIDANCE.md). Stamped ONLY when an arm is
# on, so a run without one carries none of them and its identity block, and
# every comparison of it, is exactly what it was before. Compared whenever
# EITHER side has the field: a skill-arm run against a run without skills (or
# with other skill files) refuses like any hard-tier drift. `skills` (the
# folder names) rides along for the human reader and is never compared.
AGENT_IDENTITY_ARM_FIELDS = ("skills_hash", "experts")


def skills_identity(skill_dirs) -> dict:
    """{"skills": [folder names], "skills_hash": sha256} for the skill folders a
    skill-arm trial is given. The hash covers every file of every folder,
    each recorded as <folder name>/<relative path>, bytes with CRLF
    normalized to LF (stable across core.autocrlf), sorted by that path; so
    an edit, an added reference file or a renamed folder all change it."""
    dirs = [Path(d) for d in skill_dirs]
    h = hashlib.sha256()
    entries = []
    for d in dirs:
        for f in d.rglob("*"):
            if f.is_file() and not _skill_file_skipped(f, d):
                entries.append((f"{d.name}/{f.relative_to(d).as_posix()}", f))
    for rel, f in sorted(entries):
        content = hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        h.update(rel.encode("utf-8") + b"\0" + content.encode("ascii") + b"\n")
    return {"skills": sorted(d.name for d in dirs), "skills_hash": h.hexdigest()}


def skill_markdown_files(skill_dirs) -> list:
    """Every Markdown file of the skill folders, as a trial's model finds them:
    "<folder name>/<relative path>", sorted. Same folders left out as above."""
    return sorted(f"{d.name}/{f.relative_to(d).as_posix()}"
                  for d in map(Path, skill_dirs) for f in d.rglob("*")
                  if f.is_file() and f.suffix.lower() == ".md"
                  and not _skill_file_skipped(f, d))


# Never part of a skill: version-control and Python cache folders.
SKILL_COPY_IGNORE = (".git", "__pycache__")


def _skill_file_skipped(f: Path, root: Path) -> bool:
    return any(part in SKILL_COPY_IGNORE for part in f.relative_to(root).parts)


def with_known_setting_sources(ident: dict | None) -> dict | None:
    """`ident`, with setting_sources filled in where an identity from before
    the field has a known value: a model-lane identity (it has a model_id)
    loaded the CLI's default sources, or the project's only if it was a skill
    arm (skills_hash). Any other identity comes back unchanged."""
    if not ident or ident.get("setting_sources") or not ident.get("model_id"):
        return ident
    return dict(ident, setting_sources=(
        "project" if ident.get("skills_hash") else CLI_DEFAULT_SETTING_SOURCES))


def arm_identity_mismatches(current: dict, prior: dict | None) -> list:
    """[(field, prior, current)] over AGENT_IDENTITY_ARM_FIELDS, comparing a
    field only when at least one side carries it (absent = no arm). A run with
    settings from a `.env` file matches no other run, not even one with the same
    names: the values are not stored, so nobody can say they were the same."""
    prior = prior or {}
    out = [(f, prior.get(f), current.get(f)) for f in AGENT_IDENTITY_ARM_FIELDS
           if (f in current or f in prior) and current.get(f) != prior.get(f)]
    if any(env_file_changes_a_run(i.get("env_file")) for i in (current, prior)):
        out.append(("env_file", prior.get("env_file"), current.get("env_file")))
    return out


# Where the offline server looks for a settings file, below the checkout's root;
# it loads the first one there is (MCP/server_core/config/__init__.py). The live
# server loads none.
ENV_FILE_PLACES = (".env", "MCP/server_core/.env")
# The names our servers and their model libraries read, by their first word.
_SETTING = re.compile(r"(?:TD|RS|EMBEDDING|UNIFIED|GRAPH|HF|TRANSFORMERS|SENTENCE_TRANSFORMERS|"
                      r"TOKENIZERS|TORCH|CUDA|OMP|MKL|OPENBLAS|NUMEXPR)(?:_[A-Z0-9]+)+", re.I)
_PLAIN_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def is_setting(name: str) -> bool:
    return bool(_SETTING.fullmatch(name))


def env_file(repo_root: Path) -> dict | None:
    """The settings file of this checkout that every trial's server loads, by
    name only; None when there is none.

    {"file", "settings": names our servers or their model libraries read,
    "others": other names, "names_not_shown": how many more}. The server takes
    everything before a line's first "=" for a name, so the last line of a key
    pasted over several lines is one too: a name that does not look like one is
    counted and never shown. {"file", "unreadable": True} when it cannot be read."""
    for place in ENV_FILE_PLACES:
        path = Path(repo_root) / place
        if not path.exists():
            continue
        try:
            lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
        except (OSError, UnicodeDecodeError):
            return {"file": place, "unreadable": True}
        names = {ln.partition("=")[0].strip() for ln in lines
                 if "=" in ln and not ln.startswith("#")} - {""}
        settings = sorted(n for n in names if is_setting(n))
        others = sorted(n for n in names if not is_setting(n) and _PLAIN_NAME.fullmatch(n))
        return {"file": place, "settings": settings, "others": others,
                "names_not_shown": len(names) - len(settings) - len(others)}
    return None


def env_file_changes_a_run(found: dict | None) -> bool:
    return bool(found and (found.get("settings") or found.get("unreadable")))


def redact_path(p, extra_roots: tuple[Path, ...] = ()) -> str:
    """Tree-relative form of a provenance path for COMMITTED files.

    Mirrors eval/run_eval.py::redact_path (absolute local paths must not leak
    into committed baselines): inside a worktree strip the
    .claude/worktrees/<name>/ prefix; else relativize against any provided
    root; else fall back to the basename.
    """
    p = Path(p)
    parts = list(p.parts)
    if ".claude" in parts:
        i = parts.index(".claude")
        rel = parts[i + 3:] if len(parts) > i + 2 and parts[i + 1] == "worktrees" else parts[i:]
        return "/".join(rel) or p.name
    for root in extra_roots:
        try:
            return p.relative_to(root).as_posix()
        except ValueError:
            pass
    return p.name


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def kb_identity(kb_root: Path, extra_roots: tuple[Path, ...] = ()) -> dict:
    """KB identity: manifest version + sha256(manifest.json + operators.json).

    kb_sha covers the two files that define what the retrieval/build layers
    can know: a KB rebuild rotates operators.json, a re-release rotates the
    manifest. (Hashing the whole vector_db would be slow and adds nothing:
    it is rebuilt from these inputs and pinned by the release sha.)
    """
    kb_root = Path(kb_root)
    manifest = kb_root / "manifest.json"
    operators = kb_root / "operators.json"
    version = None
    if manifest.exists():
        try:
            version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
        except (ValueError, OSError):
            version = None
    h = hashlib.sha256()
    for f in (manifest, operators):
        if f.exists():
            h.update(sha256_file(f).encode("ascii"))
        else:
            h.update(b"ABSENT:" + f.name.encode("ascii"))
    return {
        "kb_manifest_version": version,
        "kb_sha": h.hexdigest(),
        "kb_root": redact_path(kb_root, extra_roots),
    }


def cli_version(cli: str = "claude") -> str | None:
    """`claude --version` for the identity block; None when the CLI is absent."""
    try:
        out = subprocess.run([cli, "--version"], capture_output=True, text=True,
                             timeout=30, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    v = (out.stdout or "").strip()
    return v or None


def tool_inventory_hash(tool_names) -> str:
    """sha256 of the sorted tool-name list (P01b's inventory, hashed)."""
    return sha256_text("\n".join(sorted(tool_names)))


def user_store_identity(components_json: Path, index_dir: Path) -> str:
    """Identity of the USER component store a run can see (W7, decision ⑥).

    Returns the literal string "absent" when neither the user registry
    (user_components.json) nor the user index manifest (user_index/
    manifest.json) exists — the hermetic state every pinned eval run must be
    in. Otherwise returns a sha256 over the bytes of whichever of the two
    exists (registry first), so ANY visible user store — even an empty or
    malformed registry file — flips the field and refuses --compare. The
    chroma payload under user_index/ is deliberately NOT hashed (sqlite bytes
    are not deterministic); the registry + self-signed manifest are the
    durable content of record. Stdlib-only, mirrors kb_identity's shape.
    """
    components_json, index_dir = Path(components_json), Path(index_dir)
    manifest = index_dir / "manifest.json"
    present = [f for f in (components_json, manifest) if f.exists()]
    if not present:
        return "absent"
    h = hashlib.sha256()
    for f in present:
        h.update(f.name.encode("utf-8") + b":")
        h.update(sha256_file(f).encode("ascii"))
    return h.hexdigest()


def engine_code_hash(*roots: Path, base: Path | None = None) -> str | None:
    """sha256 over sorted (posix-relpath, file-sha256) pairs of <root>/**/*.py.

    Soft-warn identity field (AGENT_IDENTITY_WARN_FIELDS): "did the
    builder/validation code change since the baseline?". The eval passes two
    trees (issue 18, owner ruling PR7): MCP/engine AND
    MCP/server_core/meta_agentic/execution, where ToeBuilderBridge -- the
    module that really builds -- lives.

    Every path is recorded relative to `base` (default: the roots' common
    parent; the eval passes the repo root), so a file that moves between
    trees changes the hash and two files with the same name in different
    trees cannot collide. Files are sorted by that recorded path, so the
    order of `roots` does not matter; a file reachable from two roots counts
    once. With one root and no `base` the value equals the old single-tree
    hash. File bytes are hashed with CRLF normalized to LF so the value is
    stable across checkout newline conventions (core.autocrlf). Returns None
    when no .py files are found (partial checkout) -- reads as "unknown"
    downstream (warn, never refuse). Stdlib-only: pathlib + hashlib.
    """
    roots = tuple(Path(r) for r in roots)
    if not roots:
        return None
    base = Path(base) if base is not None else Path(os.path.commonpath(roots))
    by_rel: dict[str, Path] = {}
    for root in roots:
        for p in root.rglob("*.py"):
            if p.is_file():
                by_rel[p.relative_to(base).as_posix()] = p
    if not by_rel:
        return None
    h = hashlib.sha256()
    for rel in sorted(by_rel):
        content = hashlib.sha256(
            by_rel[rel].read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        h.update(rel.encode("utf-8") + b"\0" + content.encode("ascii") + b"\n")
    return h.hexdigest()


def git_sha(repo_root: Path) -> str | None:
    """`git rev-parse --short HEAD`; None when git/repo is unavailable.

    INFORMATIONAL ONLY: stored in the identity dict for the human reading a
    report or baseline, present in NEITHER field tuple, never compared
    (identity_mismatches only inspects tuple fields). At --capture-baseline
    time it will agree with the hand-written _provenance.captured_git_sha.
    """
    try:
        out = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=30, shell=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    v = (out.stdout or "").strip()
    return v if out.returncode == 0 and v else None


def identity_mismatches(current: dict, prior: dict | None, fields) -> tuple[list, list]:
    """Compare two identity blocks over `fields`.

    Returns (mismatched, unknown): `mismatched` = [(field, prior, current)]
    where both sides have a value and they differ; `unknown` = fields absent
    on the prior side (pre-identity baselines -> warn, don't refuse).
    """
    mismatched, unknown = [], []
    prior = prior or {}
    for f in fields:
        cur, old = current.get(f), prior.get(f)
        if old in (None, ""):
            unknown.append(f)
        elif cur != old:
            mismatched.append((f, old, cur))
    return mismatched, unknown
