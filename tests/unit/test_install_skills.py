"""scripts/install_skills.py: install, update, drift and "not ours, left alone" (ticket 23).

Every test works in pytest's temporary folders: a small fake repo with two
skills, and a fake skills folder. The autouse fixture also points
CLAUDE_CONFIG_DIR at a temporary folder, so even a call that forgot --target
could never reach the real skills folder.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import install_skills as I  # noqa: E402

HAS_GIT = shutil.which("git") is not None

ALPHA_SKILL = """---
name: alpha-skill
description: test skill one
---

# Alpha

The rules live in [`docs/RULES.md`](../../docs/RULES.md) (canonical).
See [the reference](reference.md), [a section](#top) and [the web](https://example.com/x).

```python
y = arr[0](../../not/a/link)
```
"""

ALPHA_REFERENCE = "Back to [rules](../../docs/RULES.md#one).\n"

BETA_SKILL = """---
name: beta-skill
description: test skill two, in a folder whose name differs
---

# Beta
"""


@pytest.fixture(autouse=True)
def _no_real_skills_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "default-config"))
    # The fake repo is a git repo only in the test that needs one; stop git from
    # finding a repo above the temporary folder for the others.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test",
                    "-c", "user.email=test@example.invalid", "-c", "core.autocrlf=false",
                    *args], check=True, capture_output=True)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    _write(r / "Agents" / "alpha-skill" / "SKILL.md", ALPHA_SKILL)
    _write(r / "Agents" / "alpha-skill" / "reference.md", ALPHA_REFERENCE)
    _write(r / "Agents" / "beta_folder" / "SKILL.md", BETA_SKILL)
    _write(r / "Agents" / "beta_folder" / "sub" / "notes.md", "notes\n")
    _write(r / "Agents" / "README.md", "not a skill\n")
    _write(r / "docs" / "RULES.md", "rules\n")
    return r


@pytest.fixture
def target(tmp_path) -> Path:
    t = tmp_path / "skills"
    t.mkdir()
    return t


def run(capsys, repo: Path, target: Path, *args: str) -> tuple[int, str]:
    cmd, rest = args[0], list(args[1:])
    rc = I.main([cmd, "--repo", str(repo), "--target", str(target), *rest])
    return rc, capsys.readouterr().out


def manifest(target: Path) -> dict:
    return json.loads((target / I.MANIFEST_NAME).read_text(encoding="utf-8"))


def commit_repo(repo: Path, msg: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)


# --------------------------------------------------------------------------- install

def test_install_writes_every_skill_the_manifest_and_both_changes(capsys, repo, target):
    rc, out = run(capsys, repo, target, "install")
    assert rc == 0, out

    # More than one skill; the folder is named after the frontmatter name.
    assert sorted(p.name for p in target.iterdir() if not p.name.startswith(".")) == [
        "alpha-skill", "beta-skill"]
    assert (target / "beta-skill" / "sub" / "notes.md").read_text(encoding="utf-8") == "notes\n"

    skill = (target / "alpha-skill" / "SKILL.md").read_text(encoding="utf-8")
    lines = skill.split("\n")
    # Change 1: the marker sits right after the frontmatter and its blank line.
    assert lines[:5] == ["---", "name: alpha-skill", "description: test skill one", "---", ""]
    assert lines[5].startswith("<!-- Installed copy, written by scripts/install_skills.py")
    assert "Agents/alpha-skill/SKILL.md in the TD Builder repo" in skill
    assert "--" not in skill[skill.index("<!--") + 4: skill.index("-->")]
    # Change 2: a link out of the skill folder is plain text; others stay links.
    assert "The rules live in `docs/RULES.md` in the TD Builder repo (canonical)." in skill
    assert "](../../docs/RULES.md)" not in skill
    assert "[the reference](reference.md)" in skill
    assert "[a section](#top)" in skill and "[the web](https://example.com/x)" in skill
    assert "y = arr[0](../../not/a/link)" in skill  # fenced code untouched
    ref = (target / "alpha-skill" / "reference.md").read_text(encoding="utf-8")
    assert ref == "Back to rules (`docs/RULES.md` in the TD Builder repo).\n"
    assert "<!--" not in ref  # the marker goes in SKILL.md only

    m = manifest(target)
    assert m["written_by"] == "scripts/install_skills.py"
    assert set(m["skills"]) == {"alpha-skill", "beta-skill"}
    alpha = m["skills"]["alpha-skill"]
    assert alpha["source"] == "Agents/alpha-skill"
    assert m["skills"]["beta-skill"]["source"] == "Agents/beta_folder"
    assert set(alpha["files"]) == {"SKILL.md", "reference.md"}
    for rel, info in alpha["files"].items():
        on_disk = (target / "alpha-skill" / rel).read_bytes()
        assert info["sha256"] == I.sha256(on_disk)
        assert info["source_sha256"] == I.source_sha256(
            (repo / "Agents" / "alpha-skill" / rel).read_bytes())
    # Not a git repo: the copy and the manifest say so instead of guessing.
    assert alpha["commit"] is None and alpha["dirty"] is None
    assert "an unknown commit (no git) on " in skill


@pytest.mark.skipif(not HAS_GIT, reason="git is not installed")
def test_manifest_and_marker_name_the_commit(capsys, repo, target):
    _git(repo, "init", "-q")
    commit_repo(repo, "fake repo")
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    rc, out = run(capsys, repo, target, "install")
    assert rc == 0, out
    alpha = manifest(target)["skills"]["alpha-skill"]
    assert alpha["commit"] == head and alpha["commit_short"] == head[:7]
    assert alpha["dirty"] is False
    text = (target / "alpha-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert f"commit {head[:7]} on " in text and "uncommitted" not in text

    # An uncommitted edit to the skill is installed, and the copy says so.
    _write(repo / "Agents" / "alpha-skill" / "SKILL.md", ALPHA_SKILL + "\nDraft.\n")
    rc, out = run(capsys, repo, target, "install")
    assert rc == 0 and "plus uncommitted changes" in out
    assert manifest(target)["skills"]["alpha-skill"]["dirty"] is True
    assert manifest(target)["skills"]["beta-skill"]["dirty"] is False
    text = (target / "alpha-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert f"commit {head[:7]} plus uncommitted changes on " in text


def test_a_run_asks_git_for_the_commit_once(capsys, repo, target, monkeypatch):
    """... and for uncommitted changes only in the skills it writes (ticket 178). Each
    question starts a program."""
    asked = []

    def git(_repo, *args):
        asked.append(args[0] if args[0] == "rev-parse" else f"{args[0]} {args[-1]}")
        return "1" * 40 + "\n" if args[0] == "rev-parse" else ""

    monkeypatch.setattr(I, "_git", git)
    (repo / ".git").mkdir()
    assert run(capsys, repo, target, "install")[0] == 0
    assert asked == ["rev-parse", "status Agents/alpha-skill", "status Agents/beta_folder"]
    assert [s["commit"] for s in manifest(target)["skills"].values()] == ["1" * 40] * 2

    asked.clear()
    assert run(capsys, repo, target, "install")[0] == 0
    assert asked == ["rev-parse"], "nothing was written"


def test_a_copy_without_its_own_git_folder_has_no_commit(capsys, repo, target, monkeypatch):
    """A copy unpacked inside another repository: git would answer with that one's commit
    (ticket 178)."""
    monkeypatch.setattr(I, "_git", lambda *_a: "1" * 40)
    assert run(capsys, repo, target, "install")[0] == 0
    assert manifest(target)["skills"]["alpha-skill"]["commit"] is None


@pytest.mark.skipif(not HAS_GIT, reason="git is not installed")
def test_a_repo_without_a_commit_yet_has_none(capsys, repo, target):
    _git(repo, "init", "-q")
    assert run(capsys, repo, target, "install")[0] == 0
    assert manifest(target)["skills"]["alpha-skill"]["commit"] is None


def test_dry_run_writes_nothing(capsys, repo, target):
    rc, out = run(capsys, repo, target, "install", "--dry-run")
    assert rc == 0
    assert "would be installed" in out and "nothing was written" in out
    assert list(target.iterdir()) == []


def test_install_again_changes_nothing(capsys, repo, target):
    run(capsys, repo, target, "install")
    before = (target / I.MANIFEST_NAME).read_bytes()
    rc, out = run(capsys, repo, target, "install")
    assert rc == 0
    assert out.count("up to date") == 2
    assert (target / I.MANIFEST_NAME).read_bytes() == before


def test_only_the_named_skill(capsys, repo, target):
    rc, out = run(capsys, repo, target, "install", "--skill", "beta-skill")
    assert rc == 0
    assert set(manifest(target)["skills"]) == {"beta-skill"}
    assert not (target / "alpha-skill").exists()
    rc, out = run(capsys, repo, target, "check")
    assert rc == 0 and "alpha-skill: not installed" in out


# --------------------------------------------------------------------------- update

def test_repo_change_is_drift_and_update_applies_it(capsys, repo, target):
    run(capsys, repo, target, "install")
    _write(repo / "Agents" / "alpha-skill" / "SKILL.md", ALPHA_SKILL + "\nA new rule.\n")

    rc, out = run(capsys, repo, target, "check")
    assert rc == 1
    assert "alpha-skill: DRIFT - REPO CHANGED since the install: SKILL.md" in out
    assert "beta-skill: matches the repo" in out

    rc, out = run(capsys, repo, target, "update")
    assert rc == 0 and "alpha-skill: updated" in out and "beta-skill: up to date" in out
    assert "A new rule." in (target / "alpha-skill" / "SKILL.md").read_text(encoding="utf-8")
    rc, out = run(capsys, repo, target, "check")
    assert rc == 0 and "No drift." in out


def test_update_adds_new_files_and_removes_only_its_own_old_ones(capsys, repo, target):
    run(capsys, repo, target, "install")
    stranger = target / "alpha-skill" / "my-notes.md"
    _write(stranger, "mine\n")
    (repo / "Agents" / "alpha-skill" / "reference.md").unlink()
    _write(repo / "Agents" / "alpha-skill" / "more" / "extra.md", "extra\n")

    rc, out = run(capsys, repo, target, "check")
    assert rc == 1
    assert "new in the repo: more/extra.md" in out
    assert "gone from the repo: reference.md" in out
    assert "files this script did not write (left alone): my-notes.md" in out

    rc, out = run(capsys, repo, target, "install")
    assert rc == 0, out
    assert not (target / "alpha-skill" / "reference.md").exists()
    assert (target / "alpha-skill" / "more" / "extra.md").is_file()
    assert stranger.read_text(encoding="utf-8") == "mine\n"
    assert set(manifest(target)["skills"]["alpha-skill"]["files"]) == {"SKILL.md", "more/extra.md"}


def test_line_endings_alone_are_not_a_repo_change():
    assert I.source_sha256(b"a\r\nb\r\n") == I.source_sha256(b"a\nb\n")
    assert I.source_sha256(b"\0\r\n") != I.source_sha256(b"\0\n")  # binary: bytes as they are


def test_crlf_source_stays_crlf(capsys, repo, target):
    _write(repo / "Agents" / "beta_folder" / "SKILL.md", BETA_SKILL.replace("\n", "\r\n"))
    run(capsys, repo, target, "install")
    data = (target / "beta-skill" / "SKILL.md").read_bytes()
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    assert b"<!-- Installed copy" in data


# --------------------------------------------------------------------------- drift

def test_edited_copy_is_drift_and_is_not_overwritten_without_force(capsys, repo, target):
    run(capsys, repo, target, "install")
    installed = target / "alpha-skill" / "SKILL.md"
    edited = installed.read_text(encoding="utf-8") + "my local edit\n"
    installed.write_text(edited, encoding="utf-8", newline="")

    rc, out = run(capsys, repo, target, "check")
    assert rc == 1 and "alpha-skill: DRIFT - EDITED after the install: SKILL.md" in out

    rc, out = run(capsys, repo, target, "install")
    assert rc == 1 and "edited after the install (SKILL.md); left alone" in out
    assert installed.read_text(encoding="utf-8") == edited

    rc, out = run(capsys, repo, target, "install", "--force")
    assert rc == 0 and "backed up in .td-builder-skills-backups/alpha-skill-" in out
    assert "my local edit" not in installed.read_text(encoding="utf-8")
    zips = list((target / I.BACKUP_DIR_NAME).glob("alpha-skill-*.zip"))
    assert len(zips) == 1
    with zipfile.ZipFile(zips[0]) as z:
        assert z.read("alpha-skill/SKILL.md").decode("utf-8") == edited
    rc, out = run(capsys, repo, target, "check")
    assert rc == 0


def test_missing_file_or_folder_is_drift_and_install_restores_it(capsys, repo, target):
    run(capsys, repo, target, "install")
    (target / "alpha-skill" / "reference.md").unlink()
    for rel in manifest(target)["skills"]["beta-skill"]["files"]:
        (target / "beta-skill" / rel).unlink()
    (target / "beta-skill" / "sub").rmdir()
    (target / "beta-skill").rmdir()

    rc, out = run(capsys, repo, target, "check")
    assert rc == 1
    assert "files gone from the installed copy: reference.md" in out
    assert "beta-skill: MISSING" in out

    rc, out = run(capsys, repo, target, "install")
    assert rc == 0
    rc, out = run(capsys, repo, target, "check")
    assert rc == 0, out


def test_older_render_version_needs_an_update(capsys, repo, target):
    run(capsys, repo, target, "install")
    m = manifest(target)
    m["skills"]["beta-skill"]["render_version"] = 0
    (target / I.MANIFEST_NAME).write_text(json.dumps(m), encoding="utf-8")
    rc, out = run(capsys, repo, target, "check")
    assert rc == 1 and "written by an older version of this script" in out


# --------------------------------------------------------------------------- not ours

def test_folders_it_did_not_install_are_left_alone_and_reported(capsys, repo, target):
    other = target / "someone-elses-skill" / "SKILL.md"
    _write(other, "---\nname: someone-elses-skill\n---\n")
    hand = target / "alpha-skill" / "SKILL.md"  # a hand copy under a repo skill's name
    _write(hand, "hand made\n")
    before = {p: p.read_bytes() for p in (other, hand)}

    rc, out = run(capsys, repo, target, "install")
    assert rc == 1
    assert "alpha-skill: a folder of that name exists but this script did not install it; " \
           "left alone" in out
    assert "someone-elses-skill: not installed by this script; left alone" in out
    assert "beta-skill: installed" in out
    assert {p: p.read_bytes() for p in (other, hand)} == before
    assert set(manifest(target)["skills"]) == {"beta-skill"}
    assert sorted(p.name for p in (target / "alpha-skill").iterdir()) == ["SKILL.md"]

    rc, out = run(capsys, repo, target, "check")
    assert rc == 1
    assert "alpha-skill: NOT OURS" in out and "differs from the repo" in out
    assert "someone-elses-skill: not installed by this script; left alone" in out

    rc, out = run(capsys, repo, target, "uninstall", "--skill", "someone-elses-skill")
    assert rc == 1 and "not installed by this script; left alone" in out
    assert other.read_bytes() == before[other]


def test_a_hand_synced_copy_is_recognised_and_can_be_adopted(capsys, repo, target):
    # What a hand sync produced before this script: its own marker, the link as text.
    rendered = I.render_file(I.discover_skills(repo)[0][0], "SKILL.md",
                             ALPHA_SKILL.encode("utf-8"), None, None)[0].decode("utf-8")
    hand = rendered.replace(
        "---\n\n# Alpha",
        "---\n\n<!-- Installed copy. Source of truth: Agents/alpha-skill/SKILL.md\n"
        "     synced by hand. -->\n\n# Alpha")
    _write(target / "alpha-skill" / "SKILL.md", hand)

    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 1
    assert "matches the repo apart from the marker comment" in out
    assert "install --adopt alpha-skill" in out

    rc, out = run(capsys, repo, target, "install", "--adopt", "alpha-skill")
    assert rc == 0 and "alpha-skill: adopted and updated" in out
    zips = list((target / I.BACKUP_DIR_NAME).glob("alpha-skill-*.zip"))
    with zipfile.ZipFile(zips[0]) as z:
        assert z.read("alpha-skill/SKILL.md").decode("utf-8") == hand
    assert "alpha-skill" in manifest(target)["skills"]
    rc, out = run(capsys, repo, target, "check")
    assert rc == 0, out


def test_uninstall_removes_only_what_it_wrote(capsys, repo, target):
    _write(target / "someone-elses-skill" / "SKILL.md", "theirs\n")
    run(capsys, repo, target, "install")
    _write(target / "beta-skill" / "my-file.txt", "mine\n")

    rc, out = run(capsys, repo, target, "uninstall")
    assert rc == 0, out
    assert not (target / "alpha-skill").exists()
    assert sorted(p.as_posix() for p in (target / "beta-skill").rglob("*")) == [
        (target / "beta-skill" / "my-file.txt").as_posix()]
    assert "left behind (not written by this script): my-file.txt" in out
    assert (target / "someone-elses-skill" / "SKILL.md").read_text(encoding="utf-8") == "theirs\n"
    assert not (target / I.MANIFEST_NAME).exists()


def test_skill_gone_from_repo_is_kept_until_prune(capsys, repo, target):
    run(capsys, repo, target, "install")
    shutil.rmtree(repo / "Agents" / "beta_folder")

    rc, out = run(capsys, repo, target, "check")
    assert rc == 1 and "beta-skill: installed by this script but no longer in the repo" in out
    rc, out = run(capsys, repo, target, "install")
    assert rc == 0 and "Add --prune to remove it" in out
    assert (target / "beta-skill" / "SKILL.md").is_file()

    rc, out = run(capsys, repo, target, "install", "--prune")
    assert rc == 0 and "beta-skill: removed" in out
    assert not (target / "beta-skill").exists()
    assert set(manifest(target)["skills"]) == {"alpha-skill"}


# --------------------------------------------------------------------------- links (ticket 69)
#
# Junctions on this machine have destroyed data before (a recursive delete
# walked through one into the KB). So: every link these tests make sits in
# this test's temporary folder and points at another folder in it; teardown
# removes the link itself (os.rmdir / os.unlink, never a recursive delete) and
# then checks that the files of the folder it pointed at are all still there.

def _in_tmp(p: Path, tmp_path: Path) -> bool:
    try:  # abspath, not resolve: the link does not exist yet
        Path(os.path.abspath(p)).relative_to(os.path.abspath(tmp_path))
        return True
    except ValueError:
        return False


def _create_junction(link: Path, to: Path) -> None:
    try:
        import _winapi
        _winapi.CreateJunction(str(to), str(link))
    except (ImportError, AttributeError):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(to)], check=True,
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


@pytest.fixture(params=["junction", "symlink"])
def make_link(request, tmp_path):
    """``make_link(link, to)``: a folder link of this test's kind at ``link``,
    pointing at the existing folder ``to``. A junction is a real NTFS junction
    (Windows only); a symlink needs the symlink right on Windows. Either kind
    is skipped cleanly where the machine cannot make it."""
    made: list[tuple[Path, Path, list[str]]] = []

    def _make(link: Path, to: Path) -> None:
        assert _in_tmp(link, tmp_path) and _in_tmp(to, tmp_path), "links stay inside tmp_path"
        assert to.is_dir() and not os.path.lexists(link)
        if request.param == "junction":
            if os.name != "nt":
                pytest.skip("junctions are a Windows feature")
            _create_junction(link, to)
        else:
            try:
                os.symlink(to, link, target_is_directory=True)
            except (OSError, NotImplementedError):
                pytest.skip("this machine does not allow symlinks")
        assert I.is_link(link)
        made.append((link, to, sorted(p.relative_to(to).as_posix() for p in to.rglob("*"))))

    yield _make
    for link, to, files in reversed(made):
        if I.is_link(link):
            if os.name == "nt":
                os.rmdir(link)   # removes a junction or folder symlink, not what it points at
            else:
                os.unlink(link)
        assert not os.path.lexists(link)
        left = {p.relative_to(to).as_posix() for p in to.rglob("*")}
        assert set(files) <= left, f"files gone from {to}: {sorted(set(files) - left)}"


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def test_a_linked_skill_folder_is_never_written_through(capsys, repo, target, tmp_path, make_link):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    make_link(target / "alpha-skill", elsewhere)
    rc, out = run(capsys, repo, target, "install")
    assert rc == 1 and "alpha-skill: the folder is a link or junction; left alone" in out
    assert list(elsewhere.iterdir()) == []


LINK_INSIDE = ("beta-skill: sub inside the folder is a link or junction; "
               "left alone (never written or deleted through)")


@pytest.mark.parametrize("command, says", [
    pytest.param("install", LINK_INSIDE, id="install"),
    pytest.param("uninstall", LINK_INSIDE, id="uninstall"),
    pytest.param("install --adopt beta-skill", LINK_INSIDE, id="adopt"),
    pytest.param("check", "beta-skill: sub inside the folder is a link or junction; not checked",
                 id="check"),
])
def test_a_link_inside_a_skill_folder_is_never_written_or_deleted_through(
        capsys, repo, target, tmp_path, make_link, command, says):
    run(capsys, repo, target, "install")
    folder = target / "beta-skill"
    # The installed sub/ becomes a link to a folder holding the same notes.md
    # (so its hash matches the manifest) and a file of someone else's.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "notes.md").write_bytes((folder / "sub" / "notes.md").read_bytes())
    (elsewhere / "keep.txt").write_bytes(b"not the installer's\n")
    (folder / "sub" / "notes.md").unlink()
    (folder / "sub").rmdir()
    make_link(folder / "sub", elsewhere)
    if "--adopt" in command:  # a folder this script did not install
        m = manifest(target)
        del m["skills"]["beta-skill"]
        (target / I.MANIFEST_NAME).write_text(json.dumps(m), encoding="utf-8")
    # A repo change, so that install has something to write.
    _write(repo / "Agents" / "beta_folder" / "sub" / "notes.md", "notes, changed\n")
    there_before = _snapshot(elsewhere)
    skill_before = (folder / "SKILL.md").read_bytes()
    entry_before = manifest(target)["skills"].get("beta-skill")

    rc, out = run(capsys, repo, target, *command.split())

    assert rc == 1, out
    assert says in out, out
    assert _snapshot(elsewhere) == there_before
    assert (folder / "SKILL.md").read_bytes() == skill_before
    assert manifest(target)["skills"].get("beta-skill") == entry_before
    assert not list(target.glob(f"{I.BACKUP_DIR_NAME}/beta-skill-*"))


def test_a_linked_backups_folder_is_never_written_through(capsys, repo, target, tmp_path,
                                                         make_link):
    run(capsys, repo, target, "install")
    installed = target / "alpha-skill" / "SKILL.md"
    edited = installed.read_bytes() + b"my local edit\n"
    installed.write_bytes(edited)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_bytes(b"not the installer's\n")
    make_link(target / I.BACKUP_DIR_NAME, elsewhere)
    before = (target / I.MANIFEST_NAME).read_bytes()

    for command in (["install", "--force"], ["uninstall", "--force"]):
        rc, out = run(capsys, repo, target, *command)
        assert rc == 2, out
        assert (f"Stopped: the backups folder {target / I.BACKUP_DIR_NAME} is a link or "
                "junction; nothing is written through it. Nothing was changed; remove the "
                "link (not what it points at) first.") in out
        assert _snapshot(elsewhere) == {"keep.txt": b"not the installer's\n"}
        assert installed.read_bytes() == edited
        assert (target / I.MANIFEST_NAME).read_bytes() == before


# --------------------------------------------------------------------------- a damaged manifest (ticket 69)

def _tamper(target: Path, tmp_path: Path, where: str) -> tuple[Path, str]:
    """Add one manifest entry that leaves its skill folder, aimed at a
    bystander file whose hash it records (so nothing reads it as edited).
    Returns (the bystander, the text the refusal must contain)."""
    m = manifest(target)
    mpath = target / I.MANIFEST_NAME
    if where == "file ../x":
        bystander, key = target / "x", "../x"
    elif where == "file absolute":
        bystander = tmp_path / "x"
        key = bystander.as_posix()
    elif where == "skill ..":
        bystander, key = tmp_path / "x", ".."
    else:  # "skill absolute"
        bystander = tmp_path / "victim" / "x"
        key = bystander.parent.as_posix()
    _write(bystander, "a bystander\n")
    info = {"sha256": I.sha256(bystander.read_bytes()), "source_sha256": "0"}
    if where.startswith("file"):
        m["skills"]["alpha-skill"]["files"][key] = info
        says = (f"Stopped: the manifest {mpath} lists a file outside the folder of skill "
                f"alpha-skill: {key!r}. Nothing was changed; fix or move that file first.")
    else:
        m["skills"][key] = dict(m["skills"]["beta-skill"], files={"x": info})
        says = (f"Stopped: the manifest {mpath} lists a skill whose name is not a plain "
                f"folder name: {key!r}. Nothing was changed; fix or move that file first.")
    mpath.write_text(json.dumps(m), encoding="utf-8")
    return bystander, says


@pytest.mark.parametrize("command", ["uninstall", "install --prune", "check"])
@pytest.mark.parametrize("where", ["file ../x", "file absolute", "skill ..", "skill absolute"])
def test_a_manifest_entry_outside_its_skill_folder_is_refused(
        capsys, repo, target, tmp_path, where, command):
    run(capsys, repo, target, "install")
    bystander, says = _tamper(target, tmp_path, where)
    before = _snapshot(target)
    # In a child process with a time limit: an absolute entry used to send the
    # parent walk round forever.
    try:
        r = subprocess.run([sys.executable, str(REPO / "scripts" / "install_skills.py"),
                            *command.split(), "--repo", str(repo), "--target", str(target)],
                           capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        pytest.fail(f"{command} did not finish in 60 s")
    assert r.returncode == 2, r.stdout + r.stderr
    assert says in r.stdout, r.stdout
    assert bystander.read_text(encoding="utf-8") == "a bystander\n"
    assert _snapshot(target) == before


def test_removing_a_file_never_leaves_the_folder_or_walks_past_it(tmp_path):
    """The delete helper refuses a path out of its folder on its own, whatever
    its callers checked, and its walk up through empty folders always ends."""
    folder = tmp_path / "skills" / "alpha-skill"
    _write(folder / "a" / "b" / "c.md", "c\n")
    _write(tmp_path / "skills" / "x", "a bystander\n")
    out = ["../x", (tmp_path / "skills" / "x").as_posix(), "a/../../x", "", ".", "a//c.md",
           "/x"]
    if os.name == "nt":  # elsewhere a backslash or "C:" is part of a file name
        # ".. " is the folder itself to Windows, which trims trailing dots and spaces.
        out += [str(tmp_path / "skills" / "x"), "a\\..\\..\\x", "C:x", ".. "]
    for rel in out:
        with pytest.raises(I.UnsafePath):
            I._remove_file_and_empty_parents(folder, rel)
    assert (tmp_path / "skills" / "x").is_file()
    (tmp_path / "skills" / "x").unlink()
    I._remove_file_and_empty_parents(folder, "a/b/c.md")
    # Every folder it emptied is gone, up to and including the skill folder;
    # the skills folder above, now empty too, is not.
    assert not folder.exists() and (tmp_path / "skills").is_dir()


# --------------------------------------------------------------------------- a skill that grew into a folder (ticket 115)
#
# The how-to skill becomes a short SKILL.md with domain files beside it, and
# reference.md is folded into them. These tests grow the fake alpha-skill the
# same way: they never need the real new files.

ALPHA_CORE = """---
name: alpha-skill
description: test skill one, now a core and domain files
---

# Alpha

Read [GLSL](domain/glsl.md) before a shader and [Python](domain/python.md) before a script.
"""


def grow_alpha(repo: Path) -> None:
    """The one-file alpha-skill (SKILL.md + reference.md) becomes a core that
    links two domain files; reference.md is folded into them."""
    _write(repo / "Agents" / "alpha-skill" / "SKILL.md", ALPHA_CORE)
    _write(repo / "Agents" / "alpha-skill" / "domain" / "glsl.md", "glsl detail\n")
    _write(repo / "Agents" / "alpha-skill" / "domain" / "python.md", "python detail\n")
    (repo / "Agents" / "alpha-skill" / "reference.md").unlink()


def test_skill_md_is_written_last(capsys, repo, target, monkeypatch):
    grow_alpha(repo)
    written = []
    real = I._atomic_write

    def recording(path, data):
        written.append(path.relative_to(target).as_posix())
        real(path, data)

    monkeypatch.setattr(I, "_atomic_write", recording)
    rc, out = run(capsys, repo, target, "install", "--skill", "alpha-skill")
    assert rc == 0, out
    assert written == ["alpha-skill/domain/glsl.md", "alpha-skill/domain/python.md",
                       "alpha-skill/SKILL.md", I.MANIFEST_NAME]


def test_a_managed_one_file_copy_updates_to_the_folder(capsys, repo, target):
    run(capsys, repo, target, "install", "--skill", "alpha-skill")
    grow_alpha(repo)

    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 1
    assert "new in the repo: domain/glsl.md, domain/python.md" in out
    assert "gone from the repo: reference.md" in out

    rc, out = run(capsys, repo, target, "install", "--skill", "alpha-skill")
    assert rc == 0, out
    assert "alpha-skill: updated" in out and "removed (not in the repo): reference.md" in out
    installed = target / "alpha-skill"
    assert sorted(p.relative_to(installed).as_posix() for p in installed.rglob("*")
                  if p.is_file()) == ["SKILL.md", "domain/glsl.md", "domain/python.md"]
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 0 and "No drift." in out


def test_a_failed_second_write_leaves_the_old_skill_md(capsys, repo, target, monkeypatch):
    run(capsys, repo, target, "install", "--skill", "alpha-skill")
    old_core = (target / "alpha-skill" / "SKILL.md").read_bytes()
    old_entry = manifest(target)["skills"]["alpha-skill"]
    grow_alpha(repo)

    real = I._atomic_write
    calls = []

    def second_fails(path, data):
        calls.append(path.name)
        if len(calls) == 2:
            raise PermissionError("locked")
        real(path, data)

    monkeypatch.setattr(I, "_atomic_write", second_fails)
    rc, out = run(capsys, repo, target, "install", "--skill", "alpha-skill")
    assert rc == 1
    assert "alpha-skill: writing failed at domain/python.md (locked)" in out
    assert "the copy still has its old SKILL.md" in out
    assert "run install again with --force" in out
    assert (target / "alpha-skill" / "SKILL.md").read_bytes() == old_core
    assert (target / "alpha-skill" / "reference.md").is_file()  # removals come after SKILL.md
    assert manifest(target)["skills"]["alpha-skill"] == old_entry

    monkeypatch.setattr(I, "_atomic_write", real)
    rc, out = run(capsys, repo, target, "install", "--skill", "alpha-skill", "--force")
    assert rc == 0, out
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 0 and "No drift." in out


def test_a_failed_first_install_leaves_no_skill_md(capsys, repo, target, monkeypatch):
    grow_alpha(repo)
    real = I._atomic_write

    def core_fails(path, data):
        if path.name == "SKILL.md":
            raise PermissionError("locked")
        real(path, data)

    monkeypatch.setattr(I, "_atomic_write", core_fails)
    rc, out = run(capsys, repo, target, "install", "--skill", "alpha-skill")
    assert rc == 1
    assert "writing failed at SKILL.md (locked)" in out
    assert "is not there yet, so the folder is not loaded as a skill" in out
    assert "--adopt alpha-skill" in out
    assert not (target / "alpha-skill" / "SKILL.md").exists()


def test_check_names_the_files_a_hand_copied_one_file_folder_lacks(capsys, repo, target):
    grow_alpha(repo)
    _write(target / "alpha-skill" / "SKILL.md", ALPHA_SKILL)      # the old one-file skill
    _write(target / "alpha-skill" / "my-notes.md", "mine\n")
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 1
    assert "alpha-skill: NOT OURS" in out
    assert "its SKILL.md differs from the repo" in out
    assert "it lacks 2 of the repo's 3 files: domain/glsl.md, domain/python.md" in out
    assert "it has 1 file(s) the repo does not: my-notes.md" in out


def test_check_names_a_hand_copied_file_that_differs(capsys, repo, target):
    _write(target / "alpha-skill" / "SKILL.md", ALPHA_SKILL)
    _write(target / "alpha-skill" / "reference.md", "an older reference\n")
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 1
    assert "other files that differ from the repo: reference.md" in out
    assert "lacks" not in out


def test_adopt_removes_the_files_the_repo_does_not_have(capsys, repo, target):
    grow_alpha(repo)
    hand = target / "alpha-skill"
    _write(hand / "SKILL.md", ALPHA_SKILL)
    _write(hand / "reference.md", ALPHA_REFERENCE)           # folded in the repo
    _write(hand / "old" / "notes.md", "old notes\n")
    before = _snapshot(hand)

    rc, out = run(capsys, repo, target, "install", "--adopt", "alpha-skill", "--dry-run")
    assert rc == 0, out
    assert "would remove (not in the repo, kept in the zip): old/notes.md, reference.md" in out
    assert _snapshot(hand) == before

    rc, out = run(capsys, repo, target, "install", "--adopt", "alpha-skill", "--skill",
                  "alpha-skill")
    assert rc == 0, out
    assert "alpha-skill: adopted and updated" in out
    assert "removed (not in the repo, kept in the zip): old/notes.md, reference.md" in out
    assert not (hand / "reference.md").exists() and not (hand / "old").exists()
    zips = list((target / I.BACKUP_DIR_NAME).glob("alpha-skill-*.zip"))
    assert len(zips) == 1
    with zipfile.ZipFile(zips[0]) as z:
        assert {n: z.read(n) for n in z.namelist()} == {
            f"alpha-skill/{rel}": data for rel, data in before.items()}
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 0 and "No drift." in out


def test_adopt_keeps_a_file_whose_name_differs_only_in_case(capsys, repo, target):
    """On Windows REFERENCE.md and reference.md are one file: the write replaces
    it, and removing "REFERENCE.md" afterwards would remove the new file."""
    _write(target / "alpha-skill" / "SKILL.md", ALPHA_SKILL)
    _write(target / "alpha-skill" / "REFERENCE.md", "an older reference\n")
    rc, out = run(capsys, repo, target, "install", "--adopt", "alpha-skill", "--skill",
                  "alpha-skill")
    assert rc == 0, out
    expected = I.render_file(I.discover_skills(repo)[0][0], "reference.md",
                             ALPHA_REFERENCE.encode("utf-8"), None, None)[0]
    assert (target / "alpha-skill" / "reference.md").read_bytes() == expected
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 0, out


def test_check_reports_a_linked_file_that_is_not_there(capsys, repo, target):
    run(capsys, repo, target, "install")
    # The new SKILL.md copied alone over the installed one-file skill.
    (target / "alpha-skill" / "SKILL.md").write_bytes(ALPHA_CORE.encode("utf-8"))
    rc, out = run(capsys, repo, target, "check")
    assert rc == 1
    assert ("alpha-skill: DRIFT - EDITED after the install: SKILL.md; "
            "SKILL.md links 2 file(s) the folder does not have: domain/glsl.md, "
            "domain/python.md") in out
    assert "beta-skill: matches the repo" in out


def test_check_reports_a_missing_linked_file_in_a_copy_it_did_not_install(
        capsys, repo, target):
    _write(target / "alpha-skill" / "SKILL.md", ALPHA_CORE)
    _write(target / "alpha-skill" / "domain" / "glsl.md", "glsl detail\n")
    rc, out = run(capsys, repo, target, "check", "--skill", "alpha-skill")
    assert rc == 1
    assert "alpha-skill: NOT OURS" in out
    assert "SKILL.md links 1 file(s) the folder does not have: domain/python.md" in out


def test_only_links_that_stay_in_the_folder_count(tmp_path):
    folder = tmp_path / "s"
    _write(folder / "here.md", "x\n")
    _write(folder / "sub" / "deep.md", "x\n")
    _write(folder / "SKILL.md", "\n".join([
        "[ok](here.md) [ok too](./sub/deep.md#part) [space](sub%2Fdeep.md)",
        "[gone](gone.md) [gone deeper](sub/../missing.md#x) ![a picture](pic.png)",
        "[out](../../docs/RULES.md) [web](https://example.com/a.md) [anchor](#top)",
        "`docs/NON_NEGOTIABLES.md` in the TD Builder repo",
        "```",
        "[in code](not-there.md)",
        "```",
    ]))
    assert I.missing_linked_files(folder) == ["gone.md", "missing.md", "pic.png"]
    assert I.missing_linked_files(tmp_path / "no-such-folder") == []


# --------------------------------------------------------------------------- guards

def test_a_failed_write_is_reported_and_the_other_skills_are_still_recorded(
        capsys, repo, target, monkeypatch):
    real = I._atomic_write

    def failing(path, data):
        if path.name == "notes.md":
            raise PermissionError("locked")
        real(path, data)

    monkeypatch.setattr(I, "_atomic_write", failing)
    rc, out = run(capsys, repo, target, "install")
    assert rc == 1
    assert "beta-skill: writing failed" in out and "--adopt beta-skill" in out
    assert set(manifest(target)["skills"]) == {"alpha-skill"}


def test_target_inside_the_repo_is_refused(capsys, repo):
    rc = I.main(["install", "--repo", str(repo), "--target", str(repo / "Agents")])
    assert rc == 2
    assert not (repo / "Agents" / I.MANIFEST_NAME).exists()


def test_unreadable_manifest_stops_without_changes(capsys, repo, target):
    (target / I.MANIFEST_NAME).write_text("{not json", encoding="utf-8")
    rc, out = run(capsys, repo, target, "install")
    assert rc == 2 and "Stopped: cannot read the manifest" in out
    assert (target / I.MANIFEST_NAME).read_text(encoding="utf-8") == "{not json"
    assert sorted(p.name for p in target.iterdir()) == [I.MANIFEST_NAME]


def test_default_target_follows_claude_config_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert I.default_target() == tmp_path / "cfg" / "skills"
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setattr(I.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert I.default_target() == tmp_path / "home" / ".claude" / "skills"


def test_unsafe_or_duplicate_skill_names_are_skipped(tmp_path):
    r = tmp_path / "r"
    _write(r / "Agents" / "a" / "SKILL.md", "---\nname: ../escape\n---\n")
    _write(r / "Agents" / "b" / "SKILL.md", "---\nname: same\n---\n")
    _write(r / "Agents" / "c" / "SKILL.md", "---\nname: same\n---\n")
    _write(r / "Agents" / "d" / "SKILL.md", "no frontmatter\n")
    skills, problems = I.discover_skills(r)
    assert [s.name for s in skills] == ["same"]
    assert len(problems) == 3


def test_the_installer_copies_exactly_the_files_the_lint_checks(capsys, repo, target):
    """Ticket 147: one function lists a skill's files for both, so a file the
    lint never saw cannot reach an installed copy."""
    src = repo / "Agents" / "alpha-skill"
    for rel in ("notes.txt", "shader.glsl", "sub/data.json", ".hidden.md", ".cache/x.md",
                "__pycache__/m.cpython-311.pyc", "m.pyc"):
        _write(src / rel, "x\n")
    import skill_lint
    assert I.skill_files is skill_lint.skill_files
    expected = skill_lint.skill_files(src)
    assert expected == ["SKILL.md", "notes.txt", "reference.md", "shader.glsl", "sub/data.json"]

    rc, out = run(capsys, repo, target, "install", "--skill", "alpha-skill")
    assert rc == 0, out
    copy = target / "alpha-skill"
    installed = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file())
    assert installed == expected
    assert sorted(manifest(target)["skills"]["alpha-skill"]["files"]) == expected


# --------------------------------------------------------------------------- the real skills

def test_the_repo_skills_install_with_no_link_left_pointing_out_of_their_folder():
    """Render the repo's own skills: nothing may still link outside the skill
    folder, and the always-on rules link comes out as a hand sync wrote it."""
    skills, problems = I.discover_skills(REPO)
    assert not problems
    names = {s.name for s in skills}
    assert "td-builder-howto" in names
    commit = I.Commit("0" * 40, "0000000", False)
    for skill in skills:
        for rel in skill.files:
            out, _ = I.render_file(skill, rel, (skill.src_dir / rel).read_bytes(), commit,
                                   "2026-12-18")
            if not rel.endswith(".md"):
                continue
            text = out.decode("utf-8")
            again, n = I.rewrite_outside_links(
                text, I.PurePosixPath(skill.rel) / I.PurePosixPath(rel).parent,
                I.PurePosixPath(skill.rel))
            assert n == 0, f"{skill.rel}/{rel} still links out of its folder"
    howto = next(s for s in skills if s.name == "td-builder-howto")
    text = I.render_file(howto, "SKILL.md", (howto.src_dir / "SKILL.md").read_bytes(),
                         commit, "2026-12-18")[0].decode("utf-8")
    assert "`docs/NON_NEGOTIABLES.md` in the TD Builder repo" in text
    assert text.replace("\r\n", "\n").split("\n")[5].startswith("<!-- Installed copy, written by")


def test_the_howto_skill_installs_every_file_it_links_to(tmp_path):
    """Worked detail moved out of SKILL.md into the skill folder (ticket 20)
    must install with it, and SKILL.md's link to it must survive the install
    unchanged, so the installed skill reaches it as the repo copy does."""
    import re
    skills, _ = I.discover_skills(REPO)
    howto = next(s for s in skills if s.name == "td-builder-howto")
    linked = set(re.findall(r"\]\(([a-z0-9_-]+\.md)(?:#[^)]*)?\)",
                            (howto.src_dir / "SKILL.md").read_text(encoding="utf-8")))
    assert linked, "SKILL.md links no file of its own folder"
    assert linked <= set(howto.files), sorted(linked - set(howto.files))

    target = tmp_path / "skills"
    target.mkdir()
    assert I.main(["install", "--target", str(target), "--skill", "td-builder-howto"]) == 0
    installed = target / "td-builder-howto"
    for rel in sorted(linked):
        assert (installed / rel).is_file(), f"{rel} was not installed"
    text = (installed / "SKILL.md").read_text(encoding="utf-8")
    for rel in sorted(linked):
        assert f"]({rel}" in text, f"the link to {rel} did not survive the install"
