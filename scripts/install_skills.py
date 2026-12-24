#!/usr/bin/env python3
"""Install TD Builder's skills into a skills folder, keep them up to date, and
report drift (ticket 23).

This script copies each skill into the user's skills folder, records what it
did, and can tell afterwards whether the copy still matches.

What it installs: every folder ``Agents/<folder>/`` that holds a ``SKILL.md``.
The installed folder is named after the skill's ``name:`` in its frontmatter
(``scripts/skill_lint.py`` makes that the source folder's name as well). A later
split into several skills therefore needs no change here.

What it changes in the copy:

  1. A marker comment right after the frontmatter of ``SKILL.md``, naming the
     source file, the commit and the date of the install.
  2. Every relative link that leaves the skill folder becomes plain text naming
     the repo path, because the installed copy has no repo beside it. Example:
     ``[`docs/NON_NEGOTIABLES.md`](../../docs/NON_NEGOTIABLES.md)`` becomes
     ``` `docs/NON_NEGOTIABLES.md` in the TD Builder repo```.

What it records: a manifest, ``.td-builder-skills.json``, in the skills folder.
It lists each skill it installed, the files, the commit, and two hashes per
file: of the repo file it was made from and of the copy it wrote.

What it never does:

  * touch a skill folder that is not in its manifest. A folder it did not
    install is left alone and reported. ``--adopt NAME`` takes over one such
    folder on purpose (its files are backed up first);
  * overwrite a copy someone edited after the install, unless ``--force``
    (the edited files are backed up first);
  * delete a file it did not write, or delete a whole folder in one go. The one
    exception is ``--adopt``: after the folder's files are in the zip backup,
    the ones the repo does not have are removed, so no stale file stays;
  * write or delete in a skill folder that is, or holds anywhere inside it, a
    link or junction, or write a backup through a linked backups folder;
  * follow a manifest entry out of its skill folder: a manifest that lists a
    file outside its skill's folder, or a skill that is not a plain folder
    name, stops the run before anything is changed;
  * write inside the repo it reads from.

Backups are zip files in ``.td-builder-skills-backups/`` in the skills folder.
A zip file is not a skill, so the client never loads one.

``SKILL.md`` is written last and files the repo dropped are removed after it,
so a copy that stops part-way still has its old ``SKILL.md`` and no file it
links to was removed (a file both versions have may already hold the new
text). ``check`` also reports a link in an installed ``SKILL.md`` to a file of
the skill folder that is not there (a ``SKILL.md`` copied alone).

Commands:
    install (alias update)   install missing skills, update changed ones
    check                    report drift, write nothing; exit 1 on drift
    uninstall                remove skills this script installed

Usage (from the repo folder):
    py -3.11 scripts/install_skills.py install --dry-run
    py -3.11 scripts/install_skills.py install
    py -3.11 scripts/install_skills.py check
    py -3.11 scripts/install_skills.py install --target D:\\some\\skills --skill td-builder-howto

The default skills folder is ``~/.claude/skills`` (``$CLAUDE_CONFIG_DIR/skills``
when that variable is set).

Stdlib only. Exit 0 = done / no drift, 1 = something was refused or drift was
found, 2 = usage or self error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import difflib
import hashlib
import json
import os
import urllib.parse
import posixpath
import re
import stat
import subprocess
import sys
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath, PureWindowsPath

# One list of a skill's files for the lint and this script (ticket 147): it
# copies exactly the files scripts/skill_lint.py checks, so a file the lint never
# saw cannot reach an installed copy. Both scripts are stdlib only.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_lint import skill_files  # noqa: E402

REPO = Path(__file__).resolve().parents[1]

MANIFEST_NAME = ".td-builder-skills.json"
BACKUP_DIR_NAME = ".td-builder-skills-backups"
MANIFEST_FORMAT = 1
# Bump when the changes made to an installed copy change: installed skills
# written under an older value then report as needing an update.
RENDER_VERSION = 1
WRITTEN_BY = "scripts/install_skills.py"

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

# [text](target "title") and ![alt](target). Targets with spaces are not links
# in CommonMark unless wrapped in <>, which the skills do not use.
_LINK_RE = re.compile(r'(!?)\[([^\]\n]*)\]\(([^)\s]+)((?:\s+"[^"\n]*")?)\)')
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_FENCE_RE = re.compile(r"^\s{0,3}(```|~~~)")
_MARKER_START = "<!-- Installed copy, written by "
# Any marker, including the one a hand sync wrote before this script existed.
_ANY_MARKER = "<!-- Installed copy"


class InstallerError(Exception):
    """A problem that stops the whole run (bad manifest, bad target)."""


class UnsafePath(OSError):
    """A write or delete that would leave a skill folder or go through a link.
    An OSError, so a command reports it for that skill like any failed write."""


# ---------------------------------------------------------------------------
# Repo side: which skills exist, which files they have, which commit
# ---------------------------------------------------------------------------

@dataclass
class RepoSkill:
    name: str            # from the frontmatter; the installed folder's name
    src_dir: Path        # absolute folder in the repo
    rel: str             # repo-relative folder, posix ("Agents/td-builder-howto")
    files: list[str]     # skill-relative posix paths, sorted


@dataclass
class Commit:
    full: str | None
    short: str | None
    dirty: bool | None   # uncommitted changes in the skill's folder


def frontmatter_name(text: str) -> str | None:
    """The ``name:`` of a SKILL.md frontmatter block, or None."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            return None
        m = re.match(r"^name:\s*(.+?)\s*$", line)
        if m:
            return m.group(1).strip().strip("'\"")
    return None


def discover_skills(repo: Path) -> tuple[list[RepoSkill], list[str]]:
    """Every ``Agents/<folder>/SKILL.md`` in the repo. Returns (skills, problems)."""
    skills: list[RepoSkill] = []
    problems: list[str] = []
    seen: dict[str, str] = {}
    agents = repo / "Agents"
    if not agents.is_dir():
        return skills, [f"no Agents/ folder in {repo}"]
    for skill_md in sorted(agents.glob("*/SKILL.md")):
        src_dir = skill_md.parent
        rel = src_dir.relative_to(repo).as_posix()
        name = frontmatter_name(skill_md.read_text(encoding="utf-8", errors="replace"))
        if not name:
            problems.append(f"{rel}/SKILL.md has no name: in its frontmatter; skipped")
            continue
        if not SKILL_NAME_RE.match(name):
            problems.append(f"{rel}/SKILL.md: name {name!r} is not a safe folder name "
                            "(lowercase letters, digits, hyphens); skipped")
            continue
        if name in seen:
            problems.append(f"{rel} and {seen[name]} both call themselves {name!r}; "
                            f"{rel} skipped")
            continue
        seen[name] = rel
        skills.append(RepoSkill(name, src_dir, rel, skill_files(src_dir)))
    return skills, problems


def _git(repo: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def head_commit(repo: Path) -> Commit:
    """The commit the repo is at, asked once per run. Whether files are changed is
    each skill's own (``source_commit``). A folder without a ``.git`` of its own has no
    commit: git would name the one of a repository around it."""
    full = (_git(repo, "rev-parse", "HEAD") or "").strip() if (repo / ".git").exists() else ""
    return Commit(full or None, full[:7] or None, None)


def source_commit(repo: Path, rel: str, head: Commit) -> Commit:
    """``head``, and whether the folder ``rel`` has uncommitted changes."""
    if not head.full:
        return head
    status = _git(repo, "status", "--porcelain", "--", rel)
    return replace(head, dirty=None if status is None else bool(status.strip()))


# ---------------------------------------------------------------------------
# The installed copy: hashes and the two changes
# ---------------------------------------------------------------------------

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_text(data: bytes) -> bool:
    if b"\0" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def source_sha256(data: bytes) -> str:
    """Hash of a repo file with line endings made LF first, so a checkout with
    ``core.autocrlf`` and one without agree on whether the source changed."""
    if _is_text(data):
        data = data.replace(b"\r\n", b"\n")
    return sha256(data)


def marker_text(skill_rel_file: str, commit: Commit, date: str) -> str:
    if commit.short:
        where = f"commit {commit.short}"
        if commit.dirty:
            where += " plus uncommitted changes"
    else:
        where = "an unknown commit (no git)"
    # No double hyphen anywhere: it is not allowed inside an HTML comment.
    return (
        f"{_MARKER_START}{WRITTEN_BY}. Source of truth:\n"
        f"     {skill_rel_file} in the TD Builder repo, installed from\n"
        f"     {where} on {date}. Edit the repo copy, not this one; run\n"
        f"     `py -3.11 {WRITTEN_BY} check` in the repo to see drift. -->"
    )


def insert_marker(text: str, marker: str) -> str:
    """Put ``marker`` after the frontmatter (and the blank line after it, if
    any), followed by one blank line. Text without frontmatter gets it first."""
    lines = text.split("\n")
    at = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                at = i + 1
                break
        if at < len(lines) and lines[at].strip() == "":
            at += 1
    return "\n".join(lines[:at] + marker.split("\n") + [""] + lines[at:])


def strip_marker(text: str) -> str:
    """Undo ``insert_marker`` (used to compare a copy this script did not write)."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(_ANY_MARKER):
            for j in range(i, len(lines)):
                if lines[j].rstrip().endswith("-->"):
                    end = j + 1
                    if end < len(lines) and lines[end].strip() == "":
                        end += 1
                    return "\n".join(lines[:i] + lines[end:])
            break
    return text


def rewrite_outside_links(text: str, file_dir: PurePosixPath,
                          skill_rel: PurePosixPath) -> tuple[str, int]:
    """Turn links that leave the skill folder into plain text naming the repo
    path. ``file_dir`` is the repo-relative folder of the file being rewritten;
    ``skill_rel`` the repo-relative skill folder. Fenced code is left alone."""
    count = 0

    def _sub(m: re.Match) -> str:
        nonlocal count
        bang, label, target = m.group(1), m.group(2), m.group(3)
        if target.startswith("#") or target.startswith("/") or _SCHEME_RE.match(target):
            return m.group(0)
        path = target.split("#", 1)[0].split("?", 1)[0]
        if not path:
            return m.group(0)
        resolved = posixpath.normpath(str(file_dir / path))
        skill = posixpath.normpath(str(skill_rel))
        if resolved == skill or resolved.startswith(skill + "/"):
            return m.group(0)
        count += 1
        repo_path = path if resolved.startswith("..") else resolved
        if label.strip().strip("`").strip() == repo_path:
            return f"`{repo_path}` in the TD Builder repo"
        shown = label if label.strip() else repo_path
        if bang:
            return f"{shown} (image `{repo_path}` in the TD Builder repo)"
        return f"{shown} (`{repo_path}` in the TD Builder repo)"

    out = []
    in_fence = False
    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        out.append(line if in_fence else _LINK_RE.sub(_sub, line))
    return "\n".join(out), count


def render_file(skill: RepoSkill, relpath: str, data: bytes, commit: Commit | None,
                date: str | None) -> tuple[bytes, int]:
    """The bytes to install for one repo file, and how many links were rewritten.
    ``commit=None`` renders without the marker (for comparisons)."""
    if not relpath.lower().endswith(".md") or not _is_text(data):
        return data, 0
    text = data.decode("utf-8")
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    skill_rel = PurePosixPath(skill.rel)
    file_dir = skill_rel / PurePosixPath(relpath).parent
    text, links = rewrite_outside_links(text, file_dir, skill_rel)
    if relpath == "SKILL.md" and commit is not None:
        text = insert_marker(text, marker_text(f"{skill.rel}/SKILL.md", commit, date or ""))
    if crlf:
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8"), links


# ---------------------------------------------------------------------------
# The skills folder: manifest, links, backups, writes
# ---------------------------------------------------------------------------

def default_target() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "skills"


def is_link(p: Path) -> bool:
    """A symlink or (on Windows) a junction or other reparse point."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # REPARSE_POINT


def stays_inside(folder: Path, rel: object) -> bool:
    """Whether ``rel``, a manifest file entry, names a file inside ``folder``:
    a relative posix path with no empty, ``.`` or ``..`` part and no root or
    drive, that the operating system also reads as a path below ``folder``,
    not the folder itself (``os.path.abspath`` applies Windows' own trimming
    of trailing dots and spaces: ``".. "`` reads as the folder). Links are not
    looked at here; see ``managed_path``."""
    if not isinstance(rel, str) or not rel or "\0" in rel:
        return False
    if rel.startswith("/") or any(part in ("", ".", "..") for part in rel.split("/")):
        return False
    if os.name == "nt" and ("\\" in rel or PureWindowsPath(rel).anchor):
        return False
    base = os.path.normcase(os.path.abspath(folder)).rstrip(os.sep) + os.sep
    full = os.path.normcase(os.path.abspath(os.path.join(folder, rel))).rstrip(os.sep)
    return full.startswith(base)


def managed_path(folder: Path, rel: str) -> Path:
    """``folder / rel``, for a file this script writes or deletes. Raises
    UnsafePath when ``rel`` leaves ``folder``, or when ``folder`` or anything
    on the way down to the file, the file included, is a link or junction."""
    if not stays_inside(folder, rel):
        raise UnsafePath(f"{rel!r} is outside the skill folder {folder}")
    steps = [folder]
    for part in rel.split("/"):
        steps.append(steps[-1] / part)
    for p in steps:
        if is_link(p):
            raise UnsafePath(f"{p} is a link or junction; nothing is written or "
                             "deleted through it")
    return steps[-1]


def scan(folder: Path) -> tuple[list[str], list[str]]:
    """(files, links) under ``folder``, as sorted folder-relative posix paths.
    A link or junction goes in ``links`` and is never walked into. Not
    ``os.walk``: on Windows it walks into junctions even with followlinks=False."""
    files: list[str] = []
    links: list[str] = []
    if is_link(folder) or not folder.is_dir():
        return files, links
    todo = [folder]
    while todo:
        with os.scandir(todo.pop()) as entries:
            for e in entries:
                p = Path(e.path)
                rel = p.relative_to(folder).as_posix()
                if is_link(p):
                    links.append(rel)
                elif e.is_dir(follow_symlinks=False):
                    todo.append(p)
                else:
                    files.append(rel)
    return sorted(files), sorted(links)


def link_refusal(folder: Path) -> str | None:
    """Why a skill folder must be left alone, or None. Nothing is written or
    deleted in a folder that is, or holds anywhere inside it, a link or
    junction: a write or delete there could land outside the folder."""
    if is_link(folder):
        return "the folder is a link or junction"
    links = scan(folder)[1]
    if not links:
        return None
    what = "is a link or junction" if len(links) == 1 else "are links or junctions"
    return f"{_list(links)} inside the folder {what}"


def load_manifest(target: Path) -> dict:
    path = target / MANIFEST_NAME
    if not path.exists():
        return {"format": MANIFEST_FORMAT, "written_by": WRITTEN_BY, "skills": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise InstallerError(f"cannot read the manifest {path}: {e}. Nothing was changed; "
                             "fix or move that file first.")
    if not isinstance(data, dict) or not isinstance(data.get("skills"), dict):
        raise InstallerError(f"the manifest {path} is not in the expected shape. "
                             "Nothing was changed.")
    if data.get("format", 0) > MANIFEST_FORMAT:
        raise InstallerError(f"the manifest {path} was written by a newer installer "
                             f"(format {data.get('format')}). Nothing was changed.")
    # A damaged or edited manifest must not steer a delete out of the skill
    # folders: every name and file it lists is checked before anything runs.
    for name, entry in data["skills"].items():
        if not SKILL_NAME_RE.fullmatch(name):
            raise InstallerError(f"the manifest {path} lists a skill whose name is not a "
                                 f"plain folder name: {name!r}. Nothing was changed; fix or "
                                 "move that file first.")
        files = entry.get("files", {}) if isinstance(entry, dict) else None
        if not isinstance(files, dict) or not all(isinstance(i, dict) for i in files.values()):
            raise InstallerError(f"the manifest {path} is not in the expected shape "
                                 f"(skill {name}). Nothing was changed.")
        for rel in files:
            if not stays_inside(target / name, rel):
                raise InstallerError(f"the manifest {path} lists a file outside the folder "
                                     f"of skill {name}: {rel!r}. Nothing was changed; fix "
                                     "or move that file first.")
    return data


def refuse_linked_backups_folder(target: Path) -> None:
    bdir = target / BACKUP_DIR_NAME
    if is_link(bdir):
        raise InstallerError(f"the backups folder {bdir} is a link or junction; nothing is "
                             "written through it. Nothing was changed; remove the link (not "
                             "what it points at) first.")


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_manifest(target: Path, manifest: dict) -> Path:
    manifest["format"] = MANIFEST_FORMAT
    manifest["written_by"] = WRITTEN_BY
    path = target / MANIFEST_NAME
    _atomic_write(path, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return path


def _files_on_disk(folder: Path) -> list[str]:
    return scan(folder)[0]


def backup(target: Path, name: str, folder: Path, files: list[str], stamp: str) -> Path:
    bdir = target / BACKUP_DIR_NAME
    if is_link(bdir):  # the commands refuse this up front; this is the backstop
        raise UnsafePath(f"the backups folder {bdir} is a link or junction")
    bdir.mkdir(parents=True, exist_ok=True)
    zpath = bdir / f"{name}-{stamp}.zip"
    n = 1
    while zpath.exists():
        n += 1
        zpath = bdir / f"{name}-{stamp}-{n}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            p = folder / rel
            if p.is_file() and not is_link(p):
                z.write(p, f"{name}/{rel}")
    return zpath


def _remove_file_and_empty_parents(folder: Path, rel: str) -> None:
    """Delete ``folder / rel``, a file this script wrote, then each folder
    above it, up to and including ``folder``, that this leaves empty. Raises
    UnsafePath for a path out of ``folder`` or through a link, whatever the
    caller checked. The walk up takes one step per part of ``rel``, so it ends."""
    p = managed_path(folder, rel)
    if p.is_file():
        p.unlink()
    parts = rel.split("/")
    for i in range(len(parts) - 1, -1, -1):
        d = folder.joinpath(*parts[:i])
        try:
            if d.exists():
                if any(d.iterdir()):
                    break
                d.rmdir()
        except OSError:
            break


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Drift: compare one managed skill with its manifest entry and the repo
# ---------------------------------------------------------------------------

@dataclass
class Drift:
    edited: list[str] = field(default_factory=list)        # copy differs from manifest
    missing: list[str] = field(default_factory=list)       # manifest file gone
    extra: list[str] = field(default_factory=list)         # file we did not write
    repo_changed: list[str] = field(default_factory=list)  # repo file differs from installed source
    repo_added: list[str] = field(default_factory=list)
    repo_removed: list[str] = field(default_factory=list)
    older_render: bool = False

    @property
    def copy_ok(self) -> bool:
        return not (self.edited or self.missing)

    @property
    def repo_ok(self) -> bool:
        return not (self.repo_changed or self.repo_added or self.repo_removed
                    or self.older_render)


def drift_of(entry: dict, folder: Path, skill: RepoSkill | None) -> Drift:
    d = Drift()
    recorded = entry.get("files", {})
    for rel, info in sorted(recorded.items()):
        p = folder / rel
        if not p.is_file():
            d.missing.append(rel)
        elif sha256(p.read_bytes()) != info.get("sha256"):
            d.edited.append(rel)
    if folder.is_dir():
        d.extra = [rel for rel in _files_on_disk(folder) if rel not in recorded]
    if skill is not None:
        for rel in skill.files:
            if rel not in recorded:
                d.repo_added.append(rel)
            elif source_sha256((skill.src_dir / rel).read_bytes()) != recorded[rel].get("source_sha256"):
                d.repo_changed.append(rel)
        d.repo_removed = [rel for rel in recorded if rel not in skill.files]
        d.older_render = entry.get("render_version") != RENDER_VERSION
    return d


def _list(items: list[str]) -> str:
    return ", ".join(items)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

@dataclass
class Context:
    repo: Path
    target: Path
    skills: list[RepoSkill]
    head: Commit
    out: list[str] = field(default_factory=list)
    now: _dt.datetime = field(default_factory=lambda: _dt.datetime.now().astimezone())

    def say(self, line: str = "") -> None:
        self.out.append(line)

    @property
    def stamp(self) -> str:
        return self.now.strftime("%Y%m%d-%H%M%S")

    def by_name(self) -> dict[str, RepoSkill]:
        return {s.name: s for s in self.skills}


def _select(ctx: Context, wanted: list[str] | None) -> tuple[list[RepoSkill], list[str]]:
    if not wanted:
        return list(ctx.skills), []
    names = ctx.by_name()
    return [names[w] for w in wanted if w in names], [w for w in wanted if w not in names]


def _foreign_folders(ctx: Context, manifest: dict) -> list[str]:
    if not ctx.target.is_dir():
        return []
    return sorted(p.name for p in ctx.target.iterdir()
                  if p.is_dir() and not p.name.startswith(".")
                  and p.name not in manifest["skills"])


def write_order(files: list[str]) -> list[str]:
    """``files`` with ``SKILL.md`` moved to the end. It names the other files, so
    it goes last: a copy that stops part-way keeps its old ``SKILL.md``, never a
    new one that names files not written yet."""
    return [rel for rel in files if rel != "SKILL.md"] + (["SKILL.md"] if "SKILL.md" in files else [])


def _write_skill(ctx: Context, skill: RepoSkill, folder: Path, commit: Commit,
                 dry_run: bool, done: list[str] | None = None) -> tuple[dict, int]:
    """Write every file of ``skill`` into ``folder``, ``SKILL.md`` last. Returns
    (files entry, links). Each file written is appended to ``done``, so a caller
    whose write failed knows which file it was."""
    date = ctx.now.date().isoformat()
    entry_files: dict[str, dict] = {}
    links = 0
    for rel in write_order(skill.files):
        data = (skill.src_dir / rel).read_bytes()
        out, n = render_file(skill, rel, data, commit, date)
        links += n
        entry_files[rel] = {"sha256": sha256(out), "source_sha256": source_sha256(data)}
        if not dry_run:
            _atomic_write(managed_path(folder, rel), out)
        if done is not None:
            done.append(rel)
    return entry_files, links


def _same_file_as_written(folder: Path, rel: str, written: dict) -> bool:
    """Whether ``rel``, a name not among ``written``, is one of the files just
    written under a name that differs only in case (one file on Windows and
    macOS). Removing it would remove the new file."""
    p = folder / rel
    for w in written:
        if w.casefold() == rel.casefold() and p.exists():
            try:
                if os.path.samefile(p, folder / w):
                    return True
            except OSError:
                return True   # cannot tell: keep it
    return False


def _write_failed(skill: RepoSkill, done: list[str], had_skill_md: bool, err: OSError,
                  again: str) -> str:
    """What a failed install left, and what to do: the message for one skill."""
    order = write_order(skill.files)
    if len(done) < len(order):
        where = f"writing failed at {order[len(done)]} ({err})"
        if had_skill_md:
            left = ("SKILL.md is written last, so the copy still has its old SKILL.md; "
                    "some other files may already be new")
        else:
            left = ("SKILL.md is written last and is not there yet, so the folder is not "
                    "loaded as a skill")
    else:
        where = f"removing a file the repo no longer has failed ({err})"
        left = "every file is new, SKILL.md included"
    return f"{where}. {left}. Fix the cause, then run install again with {again}."


def cmd_install(ctx: Context, wanted: list[str] | None, adopt: list[str], force: bool,
                prune: bool, dry_run: bool) -> int:
    manifest = load_manifest(ctx.target)
    refuse_linked_backups_folder(ctx.target)
    selected, unknown = _select(ctx, wanted)
    refused = bool(unknown)
    changed = False
    verb = "would be" if dry_run else ""
    for w in unknown:
        ctx.say(f"  {w}: no skill of that name in the repo")
    for a in adopt:
        if a not in {s.name for s in selected}:
            ctx.say(f"  --adopt {a}: not among the skills being installed; ignored")

    for skill in selected:
        folder = ctx.target / skill.name
        entry = manifest["skills"].get(skill.name)
        label = f"  {skill.name}:"

        why = link_refusal(folder)
        if why:
            ctx.say(f"{label} {why}; left alone (never written or deleted through)")
            refused = True
            continue

        backup_note = ""
        to_back_up: tuple[str, list[str]] | None = None   # (which, files)
        if entry is None:
            if folder.exists():
                if skill.name not in adopt:
                    ctx.say(f"{label} a folder of that name exists but this script did not "
                            "install it; left alone. Add --adopt "
                            f"{skill.name} to take it over (its files are backed up first).")
                    refused = True
                    continue
                on_disk = _files_on_disk(folder)
                to_back_up = ("old", on_disk)
                action = "adopted and updated"
                # Backed up first; the ones the repo does not have go after the writes.
                old_files: dict = {rel: {} for rel in on_disk}
            else:
                action = "installed"
                old_files = {}
        else:
            d = drift_of(entry, folder, skill)
            if d.edited and not force:
                ctx.say(f"{label} the installed copy was edited after the install "
                        f"({_list(d.edited)}); left alone. Add --force to overwrite it "
                        "(the edited files are backed up first).")
                refused = True
                continue
            if d.copy_ok and d.repo_ok:
                ctx.say(f"{label} up to date (commit {entry.get('commit_short') or 'unknown'})")
                continue
            if d.edited:
                to_back_up = ("edited", d.edited)
            action = "updated"
            old_files = entry.get("files", {})

        commit = source_commit(ctx.repo, skill.rel, ctx.head)
        done: list[str] = []
        had_skill_md = (folder / "SKILL.md").is_file()
        gone: list[str] = []
        try:
            if to_back_up and not dry_run:
                z = backup(ctx.target, skill.name, folder, to_back_up[1], ctx.stamp)
                backup_note = (f"; the {to_back_up[0]} files are backed up in "
                               f"{z.relative_to(ctx.target).as_posix()}")
            files, links = _write_skill(ctx, skill, folder, commit, dry_run, done)
            # After SKILL.md: files this script wrote before, or on --adopt the
            # folder's files (all in the zip), that the repo no longer has. An edited
            # one was refused above, or backed up with --force.
            gone = [rel for rel in old_files
                    if rel not in files and not _same_file_as_written(folder, rel, files)]
            for rel in gone:
                if not dry_run:
                    _remove_file_and_empty_parents(folder, rel)
        except OSError as e:
            again = f"--adopt {skill.name}" if entry is None else "--force"
            ctx.say(f"{label} {_write_failed(skill, done, had_skill_md, e, again)}")
            refused = True
            continue
        manifest["skills"][skill.name] = {
            "source": skill.rel,
            "commit": commit.full,
            "commit_short": commit.short,
            "dirty": commit.dirty,
            "installed": ctx.now.isoformat(timespec="seconds"),
            "render_version": RENDER_VERSION,
            "files": files,
        }
        changed = True
        extra = f", {links} link(s) out of the skill folder made plain text" if links else ""
        dirty = " plus uncommitted changes" if commit.dirty else ""
        removed = ""
        if gone:
            kept = ", kept in the zip" if entry is None else ""
            removed = (f"; {'would remove' if dry_run else 'removed'} (not in the repo"
                       f"{kept}): {_list(gone)}")
        ctx.say(f"{label} {verb + ' ' if verb else ''}{action} from commit "
                f"{commit.short or 'unknown'}{dirty} ({len(files)} file(s){extra})"
                f"{backup_note}{removed}")

    # Skills this script installed that the repo no longer has.
    repo_names = {s.name for s in ctx.skills}
    for name in sorted(n for n in list(manifest["skills"]) if n not in repo_names):
        if not prune:
            ctx.say(f"  {name}: installed by this script but no longer in the repo; "
                    "kept. Add --prune to remove it.")
            continue
        if _remove_managed(ctx, manifest, name, force, dry_run):
            changed = True
        else:
            refused = True

    for name in _foreign_folders(ctx, manifest):
        if name not in {s.name for s in selected}:
            ctx.say(f"  {name}: not installed by this script; left alone")

    if changed and not dry_run:
        manifest["source_root"] = str(ctx.repo)
        path = save_manifest(ctx.target, manifest)
        ctx.say(f"Manifest written: {path}")
    elif dry_run:
        ctx.say("Dry run: nothing was written.")
    return 1 if refused else 0


def _remove_managed(ctx: Context, manifest: dict, name: str, force: bool, dry_run: bool) -> bool:
    entry = manifest["skills"][name]
    folder = ctx.target / name
    label = f"  {name}:"
    why = link_refusal(folder)
    if why:
        ctx.say(f"{label} {why}; left alone (never written or deleted through)")
        return False
    d = drift_of(entry, folder, None)
    if d.edited and not force:
        ctx.say(f"{label} the installed copy was edited after the install ({_list(d.edited)}); "
                "left alone. Add --force to remove it (the edited files are backed up first).")
        return False
    note = ""
    if not dry_run:
        try:
            if d.edited:
                z = backup(ctx.target, name, folder, d.edited, ctx.stamp)
                note = f"; the edited files are backed up in {z.relative_to(ctx.target).as_posix()}"
            for rel in entry.get("files", {}):
                _remove_file_and_empty_parents(folder, rel)
        except OSError as e:
            ctx.say(f"{label} removing failed ({e}); some of its files may be gone already. "
                    "Fix the cause, then run the command again.")
            return False
        if folder.exists():
            try:
                folder.rmdir()
            except OSError:
                pass
    del manifest["skills"][name]
    left = f"; left behind (not written by this script): {_list(d.extra)}" if d.extra else ""
    ctx.say(f"{label} {'would be ' if dry_run else ''}removed{left}{note}")
    return True


def cmd_uninstall(ctx: Context, wanted: list[str] | None, force: bool, dry_run: bool) -> int:
    manifest = load_manifest(ctx.target)
    refuse_linked_backups_folder(ctx.target)
    names = wanted or sorted(manifest["skills"])
    refused = False
    changed = False
    if not names:
        ctx.say("  nothing installed by this script here")
    for name in names:
        if name not in manifest["skills"]:
            ctx.say(f"  {name}: not installed by this script; left alone")
            refused = True
            continue
        if _remove_managed(ctx, manifest, name, force, dry_run):
            changed = True
        else:
            refused = True
    if changed and not dry_run:
        mpath = ctx.target / MANIFEST_NAME
        if manifest["skills"]:
            save_manifest(ctx.target, manifest)
            ctx.say(f"Manifest written: {mpath}")
        elif mpath.exists():
            mpath.unlink()
            ctx.say("Manifest removed (no skills left)")
    elif dry_run:
        ctx.say("Dry run: nothing was written.")
    return 1 if refused else 0


def _compare_skill_md(skill: RepoSkill, folder: Path) -> str:
    p = folder / "SKILL.md"
    if not p.is_file():
        return "it has no SKILL.md"
    installed = strip_marker(p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n"))
    data = (skill.src_dir / "SKILL.md").read_bytes()
    repo_text = render_file(skill, "SKILL.md", data, None, None)[0]
    repo_text = repo_text.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if installed == repo_text:
        return "its SKILL.md matches the repo apart from the marker comment"
    a, b = installed.split("\n"), repo_text.split("\n")
    changed = sum(1 for line in difflib.ndiff(a, b) if line[:1] in "+-")
    return f"its SKILL.md differs from the repo ({changed} line(s) added or removed)"


def _compare_unmanaged(skill: RepoSkill, folder: Path) -> str:
    """How a copy this script did not write compares with the repo, file by file:
    its ``SKILL.md``, the repo's files it lacks, the files it has that the repo
    does not, and the other files that differ (line endings aside)."""
    notes = [_compare_skill_md(skill, folder)]
    on_disk = set(_files_on_disk(folder))
    lacks = [rel for rel in skill.files if rel not in on_disk]
    if lacks:
        notes.append(f"it lacks {len(lacks)} of the repo's {len(skill.files)} files: {_list(lacks)}")
    extra = sorted(on_disk - set(skill.files))
    if extra:
        notes.append(f"it has {len(extra)} file(s) the repo does not: {_list(extra)}")
    differ = []
    for rel in skill.files:
        if rel == "SKILL.md" or rel not in on_disk:
            continue
        repo_bytes = render_file(skill, rel, (skill.src_dir / rel).read_bytes(), None, None)[0]
        if source_sha256((folder / rel).read_bytes()) != source_sha256(repo_bytes):
            differ.append(rel)
    if differ:
        notes.append(f"other files that differ from the repo: {_list(differ)}")
    return "; ".join(notes)


def missing_linked_files(folder: Path) -> list[str]:
    """Files of the skill folder that ``folder/SKILL.md`` links to and that are
    not there, as folder-relative posix paths, sorted. Only links that stay in
    the folder count (a link out of it is plain text in an installed copy);
    fenced code is skipped, as the install's own link rewrite skips it."""
    p = folder / "SKILL.md"
    if not p.is_file():
        return []
    text = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    missing: set[str] = set()
    in_fence = False
    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for m in _LINK_RE.finditer(line):
            target = m.group(3)
            if target.startswith("#") or target.startswith("/") or _SCHEME_RE.match(target):
                continue
            path = urllib.parse.unquote(target.split("#", 1)[0].split("?", 1)[0])
            rel = posixpath.normpath(path) if path else ""
            if not rel or rel == "." or rel.startswith("../") or rel == "..":
                continue
            if not stays_inside(folder, rel) or not (folder / rel).exists():
                missing.add(rel)
    return sorted(missing)


def _missing_links_note(folder: Path) -> str | None:
    missing = missing_linked_files(folder)
    if not missing:
        return None
    return f"SKILL.md links {len(missing)} file(s) the folder does not have: {_list(missing)}"


def cmd_check(ctx: Context, wanted: list[str] | None) -> int:
    manifest = load_manifest(ctx.target)
    selected, unknown = _select(ctx, wanted)
    drift = bool(unknown)
    for w in unknown:
        ctx.say(f"  {w}: no skill of that name in the repo")
    repo_names = ctx.by_name()
    recorded_root = manifest.get("source_root")

    for skill in selected:
        folder = ctx.target / skill.name
        entry = manifest["skills"].get(skill.name)
        label = f"  {skill.name}:"
        if entry is None:
            if folder.exists():
                broken = _missing_links_note(folder)
                ctx.say(f"{label} NOT OURS - a folder of that name exists but this script did "
                        f"not install it; {_compare_unmanaged(skill, folder)}"
                        f"{'; ' + broken if broken else ''}. "
                        f"`install --adopt {skill.name}` takes it over.")
                drift = True
            else:
                ctx.say(f"{label} not installed")
            continue
        why = link_refusal(folder)
        if why:
            ctx.say(f"{label} {why}; not checked")
            drift = True
            continue
        if not folder.is_dir():
            ctx.say(f"{label} MISSING - in the manifest, but the folder is gone")
            drift = True
            continue
        d = drift_of(entry, folder, skill)
        notes = []
        if d.edited:
            notes.append(f"EDITED after the install: {_list(d.edited)}")
        if d.missing:
            notes.append(f"files gone from the installed copy: {_list(d.missing)}")
        if d.repo_changed:
            notes.append(f"REPO CHANGED since the install: {_list(d.repo_changed)}")
        if d.repo_added:
            notes.append(f"new in the repo: {_list(d.repo_added)}")
        if d.repo_removed:
            notes.append(f"gone from the repo: {_list(d.repo_removed)}")
        if d.older_render:
            notes.append("written by an older version of this script")
        if d.extra:
            notes.append(f"files this script did not write (left alone): {_list(d.extra)}")
        broken = _missing_links_note(folder)
        if broken:
            notes.append(broken)
        if not d.copy_ok or not d.repo_ok or broken:
            drift = True
            ctx.say(f"{label} DRIFT - " + "; ".join(notes))
        else:
            tail = f" ({notes[0]})" if notes else ""
            ctx.say(f"{label} matches the repo (installed from commit "
                    f"{entry.get('commit_short') or 'unknown'}){tail}")

    for name in sorted(n for n in manifest["skills"] if n not in repo_names):
        folder = ctx.target / name
        broken = None if link_refusal(folder) else _missing_links_note(folder)
        ctx.say(f"  {name}: installed by this script but no longer in the repo "
                f"(`install --prune` removes it){'; ' + broken if broken else ''}")
        drift = True
    for name in _foreign_folders(ctx, manifest):
        if name not in repo_names:
            ctx.say(f"  {name}: not installed by this script; left alone")
    if recorded_root and Path(recorded_root) != ctx.repo:
        ctx.say(f"Note: the last install ran from another copy of the repo ({recorded_root}).")
    ctx.say("Drift found." if drift else "No drift.")
    return 1 if drift else 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="install_skills.py",
        description="Install or update TD Builder's skills in a skills folder, "
                    "and report drift. Touches only skills it installed.")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--target", type=Path, default=None,
                       help="skills folder (default: ~/.claude/skills, or "
                            "$CLAUDE_CONFIG_DIR/skills when that is set)")
        p.add_argument("--repo", type=Path, default=REPO,
                       help="TD Builder repo to install from (default: this script's repo)")
        p.add_argument("--skill", action="append", metavar="NAME",
                       help="only this skill (repeatable; default: every skill in the repo)")

    p = sub.add_parser("install", aliases=["update"],
                       help="install missing skills and update changed ones")
    common(p)
    p.add_argument("--adopt", action="append", default=[], metavar="NAME",
                   help="take over an existing folder this script did not install "
                        "(its files are backed up first)")
    p.add_argument("--force", action="store_true",
                   help="overwrite an installed copy that was edited after the install "
                        "(the edited files are backed up first)")
    p.add_argument("--prune", action="store_true",
                   help="remove skills this script installed that the repo no longer has")
    p.add_argument("--dry-run", action="store_true", help="say what would happen, write nothing")

    p = sub.add_parser("check", help="report drift; writes nothing; exit 1 on drift")
    common(p)

    p = sub.add_parser("uninstall", help="remove skills this script installed")
    common(p)
    p.add_argument("--force", action="store_true",
                   help="also remove a copy that was edited after the install "
                        "(the edited files are backed up first)")
    p.add_argument("--dry-run", action="store_true", help="say what would happen, write nothing")
    return ap


def main(argv: list[str] | None = None, now: _dt.datetime | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = args.repo.resolve()
    target = (args.target or default_target()).expanduser().resolve()
    if _inside(target, repo):
        print(f"Refused: the skills folder {target} is inside the repo {repo}.", file=sys.stderr)
        return 2
    if args.command in ("install", "update", "uninstall") and target.exists() and not target.is_dir():
        print(f"Refused: {target} is not a folder.", file=sys.stderr)
        return 2
    skills, problems = discover_skills(repo)
    ctx = Context(repo, target, skills, head_commit(repo))
    if now is not None:
        ctx.now = now
    ctx.say(f"Skills folder: {target}")
    ctx.say(f"Repo: {repo} (commit {ctx.head.short or 'unknown'})")
    for prob in problems:
        ctx.say(f"  problem: {prob}")
    try:
        if args.command in ("install", "update"):
            rc = cmd_install(ctx, args.skill, args.adopt, args.force, args.prune, args.dry_run)
        elif args.command == "check":
            rc = cmd_check(ctx, args.skill)
        else:
            rc = cmd_uninstall(ctx, args.skill, args.force, args.dry_run)
    except InstallerError as e:
        ctx.say(f"Stopped: {e}")
        rc = 2
    print("\n".join(ctx.out))
    if problems and rc == 0 and args.command != "uninstall":
        rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
