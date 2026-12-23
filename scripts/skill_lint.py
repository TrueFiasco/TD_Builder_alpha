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
  * link-resolves       -- every link inside the folder finds its file, among
                           the files the installer copies
  * link-anchor         -- a link's #section names a heading of its file
  * size-budget         -- SKILL.md stays within the budget the rules state
  * file-budget         -- every other Markdown file stays within its budget

A skill folder that holds more than SKILL.md (ticket 114) also gets:

  * linked-from-skill   -- every other file is linked from SKILL.md itself,
                           not only through another file
  * map                 -- SKILL.md has the map table the rules name, and
                           every other file, of any kind, has exactly one row
  * table-of-contents   -- a long file lists its sections near its top
  * repeated-line       -- no long line stands in two files of one skill

A skill's files are what skill_files() lists, and scripts/install_skills.py
copies exactly that list (ticket 147): a file the lint never saw cannot reach an
installed copy. Markdown (.md, .markdown, .mdx) also gets the text rules: links,
budgets, contents, repeats. Text inside fenced code or an HTML comment is no
heading, link or map: a renderer hides a comment, and Claude Code strips them
from CLAUDE.md before the model reads it.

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
# The files of a skill: one list for the lint and the installer (ticket 147)
# ---------------------------------------------------------------------------
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo"}
MARKDOWN_SUFFIXES = (".md", ".markdown", ".mdx")


def skill_files(skill_dir: Path) -> list[str]:
    """Every file of a skill folder, as sorted skill-relative posix paths: the
    files the lint checks and the files scripts/install_skills.py copies. Left
    out: dot files and dot folders, __pycache__, compiled Python, and links
    (never followed)."""
    out = []
    for root, dirs, files in os.walk(skill_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for f in files:
            p = Path(root) / f
            if f.startswith(".") or p.suffix in SKIP_SUFFIXES or p.is_symlink():
                continue
            out.append(p.relative_to(skill_dir).as_posix())
    return sorted(out)


def is_markdown(rel: str) -> bool:
    return rel.lower().endswith(MARKDOWN_SUFFIXES)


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


def _cut_comments(line: str, in_comment: bool) -> tuple[str | None, bool]:
    """``line`` with its HTML comments cut out, and whether a comment is still
    open at its end. None when the whole line is inside a comment. A ``<!--``
    in inline code is text."""
    marks = _CODE_SPAN.sub(lambda m: " " * len(m.group(0)), line)  # same length
    kept: list[str] = []
    i = 0
    while True:
        if in_comment:
            j = marks.find("-->", i)
            if j < 0:
                return ("".join(kept) if kept else None), True
            i, in_comment = j + 3, False
        else:
            j = marks.find("<!--", i)
            if j < 0:
                kept.append(line[i:])
                return "".join(kept), False
            kept.append(line[i:j])
            i, in_comment = j + 4, True


def visible_lines(text: str):
    """(line, text) for each line of Markdown a reader sees: fenced code left
    out, HTML comments cut out (a fence mark inside a comment is text)."""
    fence: str | None = None
    in_comment = False
    for lineno, line in enumerate(text.split("\n"), 1):
        if not in_comment:
            m = _FENCE.match(line)
            if fence is not None:
                if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                    fence = None
                continue
            if m:
                fence = m.group(1)
                continue
        kept, in_comment = _cut_comments(line, in_comment)
        if kept is not None:
            yield lineno, kept


def links_in_line(line: str) -> list[str]:
    """Link targets in one line of Markdown, skipping inline code."""
    visible = _CODE_SPAN.sub("", line)
    return [lm.group(1) for rx in (_INLINE_LINK, _REF_DEF, _HTML_LINK)
            for lm in rx.finditer(visible)]


def iter_links(text: str):
    """(line, target) for each link in Markdown text, skipping code and comments."""
    for lineno, line in visible_lines(text):
        for target in links_in_line(line):
            yield lineno, target


def link_fragment(target: str) -> str:
    """The ``#section`` part of a link target, decoded; "" when it has none."""
    t = target.strip()
    if t.startswith("<") and t.endswith(">"):
        t = t[1:-1].strip()
    return unquote(t.split("#", 1)[1]) if "#" in t else ""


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
# Headings, anchors and tables
# ---------------------------------------------------------------------------
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_HTML_ID = re.compile(r"""<a\s[^>]*\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?$")


def headings(text: str) -> list[tuple[int, int, str]]:
    """(line, level, text) for each ATX heading outside fenced code and comments."""
    out = []
    for lineno, line in visible_lines(text):
        m = _HEADING.match(line)
        if m:
            out.append((lineno, len(m.group(1)), m.group(2).strip()))
    return out


def _plain(text: str) -> str:
    """Heading or list text without link syntax, code ticks and emphasis."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text.replace("`", "").replace("*", "")).strip()


def github_slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped
    (hyphens and underscores kept), each space a hyphen."""
    return re.sub(r"[^\w\- ]", "", _plain(heading).lower()).replace(" ", "-")


def anchor_ids(text: str) -> set[str]:
    """Every anchor a link may name in this file: heading slugs (a repeated
    heading gets -1, -2, ... as on GitHub) and explicit <a id=...> anchors."""
    ids: set[str] = set()
    seen: dict[str, int] = {}
    for _, _, head in headings(text):
        slug = github_slug(head)
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        ids.add(slug if n == 0 else f"{slug}-{n}")
    for _, line in visible_lines(text):
        ids.update(m.group(1).lower() for m in _HTML_ID.finditer(line))
    return ids


def table_rows_under(text: str, heading: str) -> list[tuple[int, list[str], str]] | None:
    """Data rows of the tables in the section headed ``heading``.

    Returns (line, cells, raw line) per row, the header row and the separator
    row left out; None when no heading of that text exists.
    """
    lines = text.split("\n")
    found = [(ln, lvl) for ln, lvl, head in headings(text) if _plain(head) == heading]
    if not found:
        return None
    start, level = found[0]
    later = [ln for ln, lvl, _ in headings(text) if ln > start and lvl <= level]
    end = later[0] if later else len(lines) + 1
    rows: list[tuple[int, list[str], str]] = []
    block: list[tuple[int, str]] = []

    def flush():
        sep = next((i for i, (_, s) in enumerate(block) if _TABLE_SEPARATOR.match(s)), None)
        for ln, s in block[(sep + 1) if sep is not None else 0:]:
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", s.strip().strip("|"))]
            rows.append((ln, cells, s))
        block.clear()

    for lineno, line in visible_lines(text):
        if start < lineno < end and line.strip().startswith("|"):
            block.append((lineno, line.strip()))
        elif block:
            flush()
    if block:
        flush()
    return rows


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


def skill_markdown(skill_dir: Path, listed: list[str] | None = None) -> dict[str, str]:
    """The Markdown files among a skill's files: {skill-relative path: text}, sorted."""
    listed = skill_files(skill_dir) if listed is None else listed
    return {rel: _read(skill_dir / rel) for rel in listed if is_markdown(rel)}


def _check_file_budget(files: dict[str, str], skill: str, rules: dict,
                       findings: list[Finding]) -> None:
    fb = rules["size_budget"]["other_markdown_files"]
    if not fb["enabled"]:
        return
    for md_in_skill, text in files.items():
        if md_in_skill == rules["scan"]["skill_file"] or len(text) <= fb["max_chars"]:
            continue
        findings.append(Finding(
            "file-budget", f"{skill}/{md_in_skill}", 0, skill, md_in_skill,
            f"{md_in_skill} has {len(text)} characters; a file beside SKILL.md may have "
            f"{fb['max_chars']}, so that one read returns it whole. Move a section to the "
            f"file of its subject, or split the file and give the new one a row in the map"))


def _check_links(skill_dir: Path, skill: str, files: dict[str, str], listed: list[str],
                 rules: dict, findings: list[Finding]) -> None:
    lr = rules["links"]
    ids_of: dict[str, set[str]] = {}

    def ids(md_in_skill: str) -> set[str]:
        if md_in_skill not in ids_of:
            ids_of[md_in_skill] = anchor_ids(files[md_in_skill])
        return ids_of[md_in_skill]

    for md_in_skill, text in files.items():
        md = f"{skill}/{md_in_skill}"
        for lineno, target in iter_links(text):
            kind, inner = resolve_link(target, md_in_skill)
            shown = target.strip()
            if kind == "outside" and lr["must_stay_inside_skill"]:
                findings.append(Finding(
                    "link-inside-skill", md, lineno, skill, shown,
                    f"links to {shown!r}, outside the skill folder {skill}: an "
                    f"installed copy carries only that folder, so the link breaks there. "
                    f"Write the path as plain text, or move the file into the skill folder"))
                continue
            if kind == "inside" and lr["must_resolve"]:
                where = skill_dir / inner
                if not where.exists():
                    findings.append(Finding(
                        "link-resolves", md, lineno, skill, shown,
                        f"links to {shown!r}, but {skill}/{inner} does not exist"))
                    continue
                if not where.is_dir() and inner not in listed:
                    same = [f for f in listed if f.lower() == inner.lower()]
                    why = (f"the file is {same[0]}: a name differing in case breaks on a "
                           f"case-sensitive disk" if same else
                           "the installer does not copy it (it leaves out dot files, dot "
                           "folders, __pycache__, compiled Python and links)")
                    findings.append(Finding(
                        "link-resolves", md, lineno, skill, shown,
                        f"links to {shown!r}, but {why}, so the link breaks in an "
                        f"installed copy. Link the file by its name, or move it out of "
                        f"the left-out places"))
                    continue
            # The #section part: a link inside the folder, or one within this file.
            fragment = link_fragment(target)
            if not lr["anchors_match_a_heading"] or not fragment:
                continue
            if kind == "inside":
                points_at = inner
            elif shown.lstrip("<").startswith("#"):
                points_at = md_in_skill
            else:
                continue  # a URL: its anchors are not ours to check
            if points_at not in files:
                continue  # not Markdown (an image, a script): no headings to match
            if fragment.lower() not in ids(points_at):
                have = ", ".join(sorted(ids(points_at))[:12]) or "none"
                findings.append(Finding(
                    "link-anchor", md, lineno, skill, shown,
                    f"links to {shown!r}, but {points_at} has no heading whose anchor is "
                    f"{fragment!r} (its anchors: {have}). Point the link at a heading "
                    f"that exists, or give the heading back its old wording"))


def _check_folder(skill: str, files: dict[str, str], listed: list[str], rules: dict,
                  findings: list[Finding]) -> None:
    """The rules for a skill folder that holds more than SKILL.md (ticket 114):
    every other file, of any kind, is linked from SKILL.md and has its map row
    (ticket 147); the Markdown ones also get the contents and repeat rules."""
    fr = rules["folder"]
    skill_file = rules["scan"]["skill_file"]
    others = [f for f in listed if f != skill_file]
    core = files.get(skill_file)
    if core is None or not others:
        return
    core_md = f"{skill}/{skill_file}"

    # Linked from SKILL.md itself.
    if fr["linked_from_skill_file"]["enabled"]:
        linked = set()
        for _, target in iter_links(core):
            kind, inner = resolve_link(target, skill_file)
            if kind == "inside":
                linked.add(inner)
        for md_in_skill in others:
            if md_in_skill not in linked:
                findings.append(Finding(
                    "linked-from-skill", f"{skill}/{md_in_skill}", 0, skill, md_in_skill,
                    f"{skill_file} does not link {md_in_skill} itself. A file reached only "
                    f"through another file may be read in part or not at all: link it from "
                    f"{skill_file}, in its row of the map"))

    # The map.
    mr = fr["map"]
    if mr["enabled"]:
        heading = mr["heading"]
        rows = table_rows_under(core, heading)
        if rows is None:
            findings.append(Finding(
                "map", core_md, 0, skill, f"heading: {heading}",
                f"{skill_file} has no section headed {heading!r}. A skill of more than one "
                f"file needs that table: one row per file beside {skill_file}, its first "
                f"cell saying when to read the file"))
        else:
            rows_of: dict[str, list[int]] = {f: [] for f in others}
            for lineno, cells, raw in rows:
                in_row = sorted({inner for t in links_in_line(raw)
                                 for kind, inner in [resolve_link(t, skill_file)]
                                 if kind == "inside" and inner in rows_of})
                for f in in_row:
                    rows_of[f].append(lineno)
                if not cells or not cells[0]:
                    named = ", ".join(in_row) or "(no file)"
                    findings.append(Finding(
                        "map", core_md, lineno, skill, f"empty first cell: {named}",
                        f"the map row for {named} says nothing in its first cell: write "
                        f"there what a task involves when it needs this file"))
            for f, lines in rows_of.items():
                if not lines:
                    findings.append(Finding(
                        "map", core_md, 0, skill, f"no row: {f}",
                        f"{f} has no row in the {heading!r} table of {skill_file}: add one, "
                        f"saying when to read it, or the model never learns the file is there"))
                elif len(lines) > 1:
                    findings.append(Finding(
                        "map", core_md, lines[1], skill, f"rows: {f}",
                        f"{f} is linked in {len(lines)} rows of the {heading!r} table (lines "
                        f"{', '.join(map(str, lines))}): give it one row, so the model reads "
                        f"one place to decide"))

    # A table of contents in a long file.
    tr = fr["table_of_contents"]
    if tr["enabled"]:
        for md_in_skill in (f for f in others if f in files):
            text = files[md_in_skill]
            if len(text.splitlines()) <= tr["min_lines"]:
                continue
            items = [m.group(1) for ln, line in visible_lines(text)
                     if ln <= tr["within_first_lines"] for m in [_LIST_ITEM.match(line)] if m]
            item_frags = {link_fragment(t).lower() for item in items for t in links_in_line(item)}
            item_text = [_plain(i).lower() for i in items]
            missing = [head for _, lvl, head in headings(text) if lvl == tr["heading_level"]
                       and github_slug(head) not in item_frags
                       and not any(_plain(head).lower() in t for t in item_text)]
            if missing:
                findings.append(Finding(
                    "table-of-contents", f"{skill}/{md_in_skill}", 0, skill, md_in_skill,
                    f"{md_in_skill} has {len(text.splitlines())} lines, more than "
                    f"{tr['min_lines']}, and its first {tr['within_first_lines']} lines list "
                    f"not all of its {'#' * tr['heading_level']} sections (missing: "
                    f"{'; '.join(missing)}). Add a list of them near the top, so a read that "
                    f"stops early still shows what the file holds"))

    # One home per fact: a long line in two files.
    rr = fr["repeated_lines"]
    if rr["enabled"]:
        places: dict[str, list[tuple[str, int]]] = {}
        for md_in_skill, text in files.items():
            for lineno, line in visible_lines(text):
                s = line.strip()
                if len(s) >= rr["min_chars"] and re.search(r"[^\W\d_]", s):
                    places.setdefault(s, []).append((md_in_skill, lineno))
        for s, where in places.items():
            if len({f for f, _ in where}) < 2:
                continue
            first = where[0]
            second = next(p for p in where if p[0] != first[0])
            listed = ", ".join(f"{f}:{ln}" for f, ln in where)
            findings.append(Finding(
                "repeated-line", f"{skill}/{second[0]}", second[1], skill, s,
                f"this line of {len(s)} characters stands in more than one file ({listed}). "
                f"One home per fact: keep it in the file of its subject and cut the other "
                f"copy, or point to that file instead"))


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
        listed = skill_files(skill_dir)
        files = skill_markdown(skill_dir, listed)
        text = files.get(skill_file, _read(skill_dir / skill_file))
        _check_front_matter(text, md, skill, skill_dir.name, rules, findings)
        _check_size(text, md, skill, rules, findings)
        _check_file_budget(files, skill, rules, findings)
        _check_links(skill_dir, skill, files, listed, rules, findings)
        _check_folder(skill, files, listed, rules, findings)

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
        rules["links"]["anchors_match_a_heading"]
        budgets = [rules["size_budget"]["default"], *rules["size_budget"]["per_skill"].values()]
        for b in budgets:
            int(b["max_lines"]), int(b["max_chars"])
        ob = rules["size_budget"]["other_markdown_files"]
        ob["enabled"], int(ob["max_chars"])
        fr = rules["folder"]
        for part in ("linked_from_skill_file", "map", "table_of_contents", "repeated_lines"):
            fr[part]["enabled"]
        if not str(fr["map"]["heading"]).strip():
            raise RulesError("folder.map.heading is empty")
        tr = fr["table_of_contents"]
        int(tr["min_lines"]), int(tr["within_first_lines"]), int(tr["heading_level"])
        int(fr["repeated_lines"]["min_chars"])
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
