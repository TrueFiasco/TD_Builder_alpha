#!/usr/bin/env python3
"""Skill lint (CI docs-lint job; ticket 21 of the 2026-12-18 TDMCP comparison).

Fails when a skill in the repo is malformed. A skill is a folder holding a
SKILL.md; every such folder under the repo is checked (the folders in the
rules file's exclude list are skipped). The checks:

  * front-matter        -- SKILL.md opens with a readable ``---`` block
  * required-field      -- the block has a ``name`` and a ``description``
  * name-format         -- the name is 1-64 lowercase letters, digits and
                           single hyphens (Agent Skills specification)
  * name-matches-folder -- the name is the skill folder's own name
  * description-length  -- the description fits the limits the clients state
  * link-inside-skill   -- no link in the skill's Markdown leaves its folder:
                           an installed copy carries only that folder
  * link-resolves       -- every link inside the folder finds its file
  * file-reached        -- every Markdown file in the folder is reached by
                           links from SKILL.md (directly or through another
                           reached file): detail moved out of SKILL.md must
                           stay where an agent following its links finds it
  * size-budget         -- SKILL.md stays within the budget the rules state

Every limit, and where it comes from, lives in scripts/skill_lint_rules.json.
Faults the repo has today and that other work removes are listed there under
``known_faults``: each names the exact fault (rule, skill folder, the value
that is wrong), so the lint passes with them and fails on any new fault, even
one of the same kind. An entry whose fault has gone is itself an error
(``rules-stale``), so the list cannot outlive the faults it excuses.

Stdlib only (runs before any pip install), cross-platform. Exit 0 = clean,
exit 1 = at least one fault, exit 2 = the lint itself cannot run (bad rules).

Usage:
    python scripts/skill_lint.py [--root DIR] [--rules FILE]
"""
from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

REPO = Path(__file__).resolve().parents[1]
DEFAULT_RULES = REPO / "scripts" / "skill_lint_rules.json"


@dataclass(frozen=True)
class Finding:
    rule: str      # rule id, e.g. "link-inside-skill"
    path: str      # repo-relative file the fault is in
    line: int      # 1-based line, 0 when the fault is about the whole file
    skill: str     # repo-relative skill folder ("" for repo-level faults)
    detail: str    # the exact wrong value; known_faults match on this
    message: str   # what is wrong and what to do about it


class RulesError(Exception):
    """The rules file is missing a key or holds a malformed entry."""


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def _read(path: Path) -> str:
    """Text with one newline convention, so sizes match on every checkout
    (git gives Windows CRLF and Linux LF for the same file)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def find_skills(root: Path, rules: dict) -> list[Path]:
    """Every folder under root that holds the skill file, sorted."""
    skill_file = rules["scan"]["skill_file"]
    excl = {e.lower() for e in rules["scan"]["exclude_dirs"]}
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in excl)
        if skill_file in filenames:
            found.append(Path(dirpath))
    return sorted(found)


# ---------------------------------------------------------------------------
# Front matter (the small YAML subset skill headers use; stdlib has no YAML)
# ---------------------------------------------------------------------------
_KEY = re.compile(r"^([A-Za-z0-9_-]+):(?:\s+(.*)|\s*)$")
_BLOCK = re.compile(r"^([|>])([+-]?)\d*$")


class FrontMatterError(Exception):
    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line = line


def _unquote_double(raw: str, line: int) -> str:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise FrontMatterError(line, f"cannot read the double-quoted value {raw[:60]!r}")


def parse_front_matter(text: str) -> dict[str, tuple[str, int]]:
    """Top-level ``key: value`` pairs of the opening ``---`` block.

    Returns {key: (value, line)}. Handles plain, single- and double-quoted
    scalars (folded over indented continuation lines) and ``|``/``>`` block
    scalars; a nested list or mapping is kept as its raw indented text.
    Raises FrontMatterError when the block is missing, unclosed or holds a
    line that is not ``key: value``.
    """
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        raise FrontMatterError(1, "SKILL.md must open with a '---' front-matter line")
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() in ("---", "...")), None)
    if end is None:
        raise FrontMatterError(1, "the front matter opened on line 1 is never closed with '---'")

    fields: dict[str, tuple[str, int]] = {}
    i = 1
    while i < end:
        line = lines[i]
        lineno = i + 1
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0] in " \t":
            raise FrontMatterError(lineno, f"indented line outside any key: {line.strip()[:60]!r}")
        m = _KEY.match(line)
        if not m:
            raise FrontMatterError(lineno, f"line is not 'key: value': {line.strip()[:60]!r}")
        key, first = m.group(1), (m.group(2) or "").strip()
        if key in fields:
            raise FrontMatterError(lineno, f"key {key!r} appears twice")

        # The indented lines that belong to this key.
        j = i + 1
        cont: list[str] = []
        while j < end and (not lines[j].strip() or lines[j][0] in " \t"):
            cont.append(lines[j])
            j += 1
        while cont and not cont[-1].strip():
            cont.pop()

        block = _BLOCK.match(first)
        if block:
            body = [c.strip() for c in cont]
            if block.group(1) == "|":
                value = "\n".join(body)
            else:  # folded: lines join with a space, a blank line is a newline
                paras: list[list[str]] = [[]]
                for b in body:
                    if b:
                        paras[-1].append(b)
                    else:
                        paras.append([])
                value = "\n".join(" ".join(p) for p in paras)
            if block.group(2) != "-" and value:
                value += "\n"
        elif first.startswith('"'):
            raw = " ".join([first] + [c.strip() for c in cont])
            if not raw.endswith('"') or len(raw) < 2:
                raise FrontMatterError(lineno, f"double-quoted value of {key!r} is never closed")
            value = _unquote_double(raw, lineno)
        elif first.startswith("'"):
            raw = " ".join([first] + [c.strip() for c in cont])
            if not raw.endswith("'") or len(raw) < 2:
                raise FrontMatterError(lineno, f"single-quoted value of {key!r} is never closed")
            value = raw[1:-1].replace("''", "'")
        else:
            value = " ".join([first] + [c.strip() for c in cont if c.strip()]).strip()
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        fields[key] = (value, lineno)
        i = j
    return fields


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_CODE_SPAN = re.compile(r"(`+).*?\1")
# [text](target "title") and ![alt](target); text may hold one level of [].
_INLINE_LINK = re.compile(
    r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*(<[^>]*>|[^)\s]+)"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
)
_REF_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)")
_HTML_LINK = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
# A URL scheme has two or more letters ("http:", "mailto:"); one letter and a
# colon is a Windows drive ("C:"), which is a path, not a URL.
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]+:")


def iter_links(text: str):
    """(line, target) for each link in Markdown text, skipping code."""
    fence: str | None = None
    for lineno, line in enumerate(text.split("\n"), 1):
        m = _FENCE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        visible = _CODE_SPAN.sub("", line)
        for rx in (_INLINE_LINK, _REF_DEF, _HTML_LINK):
            for lm in rx.finditer(visible):
                yield lineno, lm.group(1)


def resolve_link(target: str, md_rel: str) -> tuple[str, str | None]:
    """Classify a link target found in the skill file at ``md_rel`` (a path
    relative to the skill folder).

    Returns (kind, path): kind "skip" for URLs and in-page anchors, "outside"
    for anything that leaves the skill folder, "inside" with the
    skill-relative path it points at.
    """
    t = target.strip()
    if t.startswith("<") and t.endswith(">"):
        t = t[1:-1].strip()
    if not t or t.startswith("#") or t.startswith("//") or _SCHEME.match(t):
        return "skip", None
    t = unquote(t.split("#", 1)[0].split("?", 1)[0]).replace("\\", "/")
    if not t:
        return "skip", None
    if t.startswith("/") or re.match(r"^[A-Za-z]:", t):
        return "outside", None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(md_rel), t))
    if joined == ".." or joined.startswith("../"):
        return "outside", None
    return "inside", joined


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
def _check_front_matter(text: str, md: str, skill: str, folder: str, rules: dict,
                        findings: list[Finding]) -> None:
    try:
        fm = parse_front_matter(text)
    except FrontMatterError as exc:
        findings.append(Finding("front-matter", md, exc.line, skill, str(exc),
                                f"front matter cannot be read: {exc}"))
        return

    for key in ("name", "description"):
        if not fm.get(key, ("", 0))[0].strip():
            findings.append(Finding("required-field", md, fm.get(key, ("", 1))[1], skill, key,
                                    f"front matter has no {key!r}: every skill needs a name "
                                    f"and a description"))

    nr = rules["name"]
    name, name_line = fm.get("name", ("", 0))
    if name:
        if len(name) > nr["max_chars"] or not re.fullmatch(nr["pattern"], name):
            findings.append(Finding(
                "name-format", md, name_line, skill, name,
                f"name {name!r} is not 1-{nr['max_chars']} lowercase letters, digits and "
                f"single hyphens, with no hyphen at either end"))
        if name != folder:
            findings.append(Finding(
                "name-matches-folder", md, name_line, skill, name,
                f"name {name!r} differs from its folder name {folder!r}: rename one so "
                f"they match (the Agent Skills specification requires it, and an "
                f"installer that copies by folder name gives the skill another name)"))

    dr = rules["description"]
    desc, desc_line = fm.get("description", ("", 0))
    if desc and len(desc) > dr["max_chars"]:
        findings.append(Finding(
            "description-length", md, desc_line, skill, "description",
            f"description is {len(desc)} characters; the Agent Skills specification "
            f"allows {dr['max_chars']}. Put the use case first and cut the rest"))
    listed = [fm[k][0] for k in dr["listing_fields"] if fm.get(k, ("", 0))[0]]
    listed_len = len(" ".join(listed))
    if listed_len > dr["listing_max_chars"]:
        fields = " + ".join(dr["listing_fields"])
        findings.append(Finding(
            "description-length", md, desc_line, skill, fields,
            f"{fields} come to {listed_len} characters; Claude Code cuts this text at "
            f"{dr['listing_max_chars']} in its skill listing, so the end is never seen"))


def _check_size(text: str, md: str, skill: str, rules: dict, findings: list[Finding]) -> None:
    sb = rules["size_budget"]
    budget = sb["per_skill"].get(skill, sb["default"])
    where = ("its own budget in size_budget.per_skill" if skill in sb["per_skill"]
             else "the default budget")
    n_lines, n_chars = len(text.splitlines()), len(text)
    if n_lines > budget["max_lines"]:
        findings.append(Finding(
            "size-budget", md, 0, skill, "lines",
            f"SKILL.md has {n_lines} lines; {where} is {budget['max_lines']}. Move detail "
            f"into files the skill links to, or raise the budget in "
            f"scripts/skill_lint_rules.json on purpose"))
    if n_chars > budget["max_chars"]:
        findings.append(Finding(
            "size-budget", md, 0, skill, "chars",
            f"SKILL.md has {n_chars} characters; {where} is {budget['max_chars']}. Move "
            f"detail into files the skill links to, or raise the budget in "
            f"scripts/skill_lint_rules.json on purpose"))


def _check_links(root: Path, skill_dir: Path, skill: str, rules: dict,
                 findings: list[Finding]) -> None:
    lr = rules["links"]
    skill_file = rules["scan"]["skill_file"]
    links_from: dict[str, set[str]] = {}   # skill-relative .md -> .md files it links to
    for dirpath, dirnames, filenames in os.walk(skill_dir):
        dirnames.sort()
        for fname in sorted(filenames):
            if not fname.lower().endswith(".md"):
                continue
            path = Path(dirpath) / fname
            md = _rel(root, path)
            md_in_skill = _rel(skill_dir, path)
            links_from[md_in_skill] = set()
            for lineno, target in iter_links(_read(path)):
                kind, inner = resolve_link(target, md_in_skill)
                if kind == "inside" and inner.lower().endswith(".md"):
                    links_from[md_in_skill].add(inner)
                if kind == "outside" and lr["must_stay_inside_skill"]:
                    findings.append(Finding(
                        "link-inside-skill", md, lineno, skill, target.strip(),
                        f"links to {target.strip()!r}, outside the skill folder {skill}: an "
                        f"installed copy carries only that folder, so the link breaks there. "
                        f"Write the path as plain text, or move the file into the skill folder"))
                elif kind == "inside" and lr["must_resolve"] and not (skill_dir / inner).exists():
                    findings.append(Finding(
                        "link-resolves", md, lineno, skill, target.strip(),
                        f"links to {target.strip()!r}, but {skill}/{inner} does not exist"))

    if lr["every_markdown_file_reached"] and skill_file in links_from:
        reached, todo = {skill_file}, [skill_file]
        while todo:
            for nxt in links_from.get(todo.pop(), ()):
                if nxt in links_from and nxt not in reached:
                    reached.add(nxt)
                    todo.append(nxt)
        for md_in_skill in sorted(set(links_from) - reached):
            findings.append(Finding(
                "file-reached", f"{skill}/{md_in_skill}", 0, skill, md_in_skill,
                f"no link from {skill_file} reaches {md_in_skill} (directly or through "
                f"another file it links to), so an agent reading the skill never finds "
                f"it: link it from {skill_file} or a file {skill_file} links to"))


def lint(root: Path, rules: dict) -> tuple[list[Finding], list[tuple[Finding, dict]], int]:
    """Run every check under root.

    Returns (faults, known, skills_checked): faults fail the lint; known are
    (finding, known_faults entry) pairs the rules excuse.
    """
    _validate_rules(rules)
    skill_file = rules["scan"]["skill_file"]
    skills = find_skills(root, rules)
    findings: list[Finding] = []

    if len(skills) < rules["scan"]["min_skills"]:
        findings.append(Finding(
            "skills-found", "", 0, "", str(len(skills)),
            f"found {len(skills)} skill(s), expected at least {rules['scan']['min_skills']}: "
            f"a skill was removed or moved out of the scan (lower min_skills in "
            f"scripts/skill_lint_rules.json only if that was meant)"))

    skill_rels = set()
    for skill_dir in skills:
        skill = _rel(root, skill_dir)
        skill_rels.add(skill)
        md = _rel(root, skill_dir / skill_file)
        text = _read(skill_dir / skill_file)
        _check_front_matter(text, md, skill, skill_dir.name, rules, findings)
        _check_size(text, md, skill, rules, findings)
        _check_links(root, skill_dir, skill, rules, findings)

    for skill in rules["size_budget"]["per_skill"]:
        if skill not in skill_rels:
            findings.append(Finding(
                "rules-stale", "scripts/skill_lint_rules.json", 0, skill, skill,
                f"size_budget.per_skill names {skill!r}, which is no longer a skill folder: "
                f"move or remove the entry"))

    known_by_key = {(k["rule"], k["skill"], k["detail"]): k for k in rules["known_faults"]}
    faults: list[Finding] = []
    known: list[tuple[Finding, dict]] = []
    used: set[tuple[str, str, str]] = set()
    for f in findings:
        key = (f.rule, f.skill, f.detail)
        if key in known_by_key:
            known.append((f, known_by_key[key]))
            used.add(key)
        else:
            faults.append(f)
    for key, entry in known_by_key.items():
        if key not in used:
            faults.append(Finding(
                "rules-stale", "scripts/skill_lint_rules.json", 0, entry["skill"], entry["detail"],
                f"known fault [{entry['rule']}] {entry['detail']!r} in {entry['skill']} no longer "
                f"occurs ({entry['removed_by']}): remove its entry from known_faults"))
    return faults, known, len(skills)


def _validate_rules(rules: dict) -> None:
    try:
        rules["scan"]["skill_file"], rules["scan"]["exclude_dirs"], rules["scan"]["min_skills"]
        rules["name"]["max_chars"], re.compile(rules["name"]["pattern"])
        rules["description"]["max_chars"], rules["description"]["listing_max_chars"]
        rules["description"]["listing_fields"]
        rules["links"]["must_stay_inside_skill"], rules["links"]["must_resolve"]
        rules["links"]["every_markdown_file_reached"]
        budgets = [rules["size_budget"]["default"], *rules["size_budget"]["per_skill"].values()]
        for b in budgets:
            int(b["max_lines"]), int(b["max_chars"])
        for entry in rules["size_budget"]["per_skill"].values():
            if not str(entry.get("reason", "")).strip():
                raise RulesError("every size_budget.per_skill entry needs a 'reason'")
        for entry in rules["known_faults"]:
            for key in ("rule", "skill", "detail", "reason", "removed_by"):
                if not str(entry.get(key, "")).strip():
                    raise RulesError(f"known_faults entry {entry!r} has no {key!r}")
    except (KeyError, TypeError, ValueError, re.error) as exc:
        raise RulesError(f"rules file is missing or mistypes {exc}") from exc


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(REPO), help="folder to scan (default: the repo)")
    ap.add_argument("--rules", default=str(DEFAULT_RULES))
    args = ap.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    try:
        rules = json.loads(Path(args.rules).read_text(encoding="utf-8"))
        faults, known, n_skills = lint(Path(args.root).resolve(), rules)
    except (OSError, json.JSONDecodeError, RulesError) as exc:
        print(f"skill_lint: cannot run ({exc})", file=sys.stderr)
        return 2

    def loc(f: Finding) -> str:
        where = f.path or f.skill or "(repo)"
        return f"{where}:{f.line}" if f.line else where

    for f in sorted(faults, key=lambda f: (f.path, f.line, f.rule)):
        print(f"ERROR {loc(f)} [{f.rule}] {f.message}")
    for f, entry in sorted(known, key=lambda p: (p[0].path, p[0].line)):
        print(f"KNOWN {loc(f)} [{f.rule}] {f.detail!r}: {entry['reason']} "
              f"Removed by: {entry['removed_by']}")
    print(f"skill_lint: {n_skills} skill(s) checked, {len(faults)} fault(s), "
          f"{len(known)} known fault(s)")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
