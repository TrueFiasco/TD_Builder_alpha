"""Ticket 53: the KB build reads its expertise text from the TRACKED files.

HERMETIC: temporary git repositories and this checkout's own tracked files. No
KB, no ML deps, no build, no TouchDesigner.

WHY. kb_build used to read td_network_patterns.yaml and
palette_semantic_catalog.yaml from ``New KB build/Resources/expertise`` in the
main tree: an untracked copy dated June 2026. A rebuild would have put June's
text back into the KB and lost every later fix to ``Agents/expertise`` (the
Analyze CHOP tokens and the Noise TOP settings of pull request 101, among
others), with every gate green. The build now reads the tracked files of the
checkout it runs from, and its preflight refuses a file that is missing, is
the corpus copy, is not tracked, or carries uncommitted changes.

Ticket 66: the census, operator types and corpus come from the MAIN tree
(common.MAIN), so expertise from any other checkout mixes two trees. A build
from a worktree, or from the main tree on another branch, passed this
preflight. The rule now: the build runs from the main tree itself, on branch
`main`; anything else is refused before a file is checked.
"""
from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
KB_BUILD = REPO / "kb_build"
for p in (str(REPO), str(KB_BUILD)):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_kb  # noqa: E402
import common as C  # noqa: E402

NAME = "td_network_patterns.yaml"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def repo_made_once(tmp_path_factory):
    """A git repository with one committed expertise file. No test works in it: each gets a
    copy (``repo``), which is a dozen small files where making one takes six programs."""
    r = tmp_path_factory.mktemp("expertise") / "repo"
    (r / "Agents" / "expertise").mkdir(parents=True)
    _git(r, "init", "-q", "-b", "main", "--template=")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    _git(r, "config", "core.autocrlf", "false")
    f = r / "Agents" / "expertise" / NAME
    f.write_text("workflows: {}\n", encoding="utf-8")
    _git(r, "add", "--", "Agents/expertise/" + NAME)
    _git(r, "commit", "-q", "-m", "x")
    return r


@pytest.fixture
def repo(tmp_path, repo_made_once):
    """This test's own git repository with one committed expertise file."""
    return Path(shutil.copytree(repo_made_once, tmp_path / "repo"))


def _paths(repo: Path, name: str = NAME) -> dict:
    return {name: repo / "Agents" / "expertise" / name}


# --- where the build reads from ---------------------------------------------

def test_expertise_comes_from_this_checkout_not_the_corpus():
    assert C.EXPERTISE == REPO / "Agents" / "expertise"
    assert C.RES not in C.EXPERTISE.parents
    assert not hasattr(C, "EXPERT"), "the corpus expertise path must not come back"
    for name in C.EXPERTISE_INPUTS:
        assert C.expertise_path(name) == REPO / "Agents" / "expertise" / name


def test_every_build_input_is_a_tracked_file_of_this_checkout():
    for name in C.EXPERTISE_INPUTS:
        rel = f"Agents/expertise/{name}"
        r = subprocess.run(["git", "-C", str(REPO), "ls-files", "--error-unmatch", "--", rel],
                           capture_output=True, text=True)
        assert r.returncode == 0, f"{rel} is not tracked"


@pytest.mark.parametrize("name", ["td_glsl.yaml", "td_glsl_templates.yaml"])
def test_an_unlisted_name_is_refused(name):
    """The GLSL expertise (two files since ticket 118) is no KB-build input."""
    with pytest.raises(KeyError, match=name):
        C.expertise_path(name)


def test_no_quarantined_file_is_a_build_input():
    quarantined = {p.name for p in (REPO / "quarantine" / "guidance_2026_12" / "expertise").glob("*.yaml")}
    assert quarantined, "the quarantine folder moved: update this test"
    assert not quarantined & set(C.EXPERTISE_INPUTS)


# --- preflight_expertise() ----------------------------------------------------

def test_tracked_clean_file_passes(repo):
    assert build_kb.preflight_expertise(_paths(repo), repo, repo) == []


def test_missing_file_refuses(repo):
    problems = build_kb.preflight_expertise(_paths(repo, "palette_semantic_catalog.yaml"), repo, repo)
    assert len(problems) == 1
    assert "palette_semantic_catalog.yaml is missing" in problems[0]


def test_untracked_file_refuses(repo):
    other = "palette_semantic_catalog.yaml"
    (repo / "Agents" / "expertise" / other).write_text("{}\n", encoding="utf-8")
    problems = build_kb.preflight_expertise(_paths(repo, other), repo, repo)
    assert len(problems) == 1
    assert other in problems[0] and "not tracked by git" in problems[0]


def test_uncommitted_change_refuses(repo):
    f = repo / "Agents" / "expertise" / NAME
    f.write_text("workflows: {changed: 1}\n", encoding="utf-8")
    problems = build_kb.preflight_expertise(_paths(repo), repo, repo)
    assert len(problems) == 1
    assert NAME in problems[0] and "uncommitted changes" in problems[0]


def test_staged_but_uncommitted_change_refuses(repo):
    f = repo / "Agents" / "expertise" / NAME
    f.write_text("workflows: {staged: 1}\n", encoding="utf-8")
    _git(repo, "add", "--", "Agents/expertise/" + NAME)
    problems = build_kb.preflight_expertise(_paths(repo), repo, repo)
    assert len(problems) == 1 and "uncommitted changes" in problems[0]


def test_the_untracked_corpus_copy_refuses(tmp_path, repo, monkeypatch):
    res = tmp_path / "main" / "New KB build" / "Resources"
    (res / "expertise").mkdir(parents=True)
    (res / "expertise" / NAME).write_text("workflows: {}\n", encoding="utf-8")
    monkeypatch.setattr(C, "RES", res)
    problems = build_kb.preflight_expertise({NAME: res / "expertise" / NAME}, repo, repo)
    assert len(problems) == 1
    assert NAME in problems[0] and "untracked corpus copy" in problems[0]


def test_a_file_outside_the_repository_refuses(tmp_path, repo):
    elsewhere = tmp_path / "elsewhere" / NAME
    elsewhere.parent.mkdir()
    elsewhere.write_text("workflows: {}\n", encoding="utf-8")
    problems = build_kb.preflight_expertise({NAME: elsewhere}, repo, repo)
    assert len(problems) == 1 and NAME in problems[0] and "outside the repository" in problems[0]


def test_main_refuses_on_an_expertise_problem_before_touching_out(tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setattr(build_kb, "preflight", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_corrections", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_expertise",
                        lambda *a: [f"expertise {NAME} has uncommitted changes: x"])

    def _must_not_run(*a, **k):
        raise AssertionError("build work started after a failed preflight")
    monkeypatch.setattr(C, "Identity", _must_not_run)
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--out", str(out)])
    with pytest.raises(SystemExit) as ei:
        build_kb.main()
    assert ei.value.code == 2
    assert NAME in capsys.readouterr().out
    assert not out.exists()


# --- ticket 66: only the main tree's `main` ------------------------------------

def test_a_worktree_of_the_main_tree_refuses(tmp_path, repo):
    """The build runs from a worktree: its expertise is committed and clean, but
    the census and corpus come from the main tree."""
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "feature", str(wt))
    f = wt / "Agents" / "expertise" / NAME
    f.write_text("workflows: {from_the_worktree: 1}\n", encoding="utf-8")
    _git(wt, "commit", "-q", "-am", "worktree change")
    problems = build_kb.preflight_expertise(_paths(wt), wt, repo)
    assert len(problems) == 1
    assert "not the main tree" in problems[0] and "wt" in problems[0]


def test_the_main_tree_on_an_old_branch_refuses(repo):
    _git(repo, "checkout", "-q", "-b", "old-work")
    problems = build_kb.preflight_expertise(_paths(repo), repo, repo)
    assert len(problems) == 1
    assert "on branch old-work, not main" in problems[0]


def test_the_main_tree_on_a_detached_head_refuses(repo):
    _git(repo, "checkout", "-q", "--detach")
    problems = build_kb.preflight_expertise(_paths(repo), repo, repo)
    assert len(problems) == 1 and "not on a branch" in problems[0]


def test_the_default_check_compares_this_checkout_with_the_main_tree(tmp_path, repo, monkeypatch):
    """With no arguments (as main() calls it) the checkout is common.REPO and
    the main tree common.MAIN: a worktree build is refused, the main tree's
    `main` passes."""
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "feature", str(wt))
    monkeypatch.setattr(C, "MAIN", repo)
    monkeypatch.setattr(C, "REPO", wt)
    monkeypatch.setattr(C, "EXPERTISE", wt / "Agents" / "expertise")
    monkeypatch.setattr(C, "EXPERTISE_INPUTS", {NAME: "ingest_recipes"})
    problems = build_kb.preflight_expertise()
    assert len(problems) == 1 and "not the main tree" in problems[0]
    monkeypatch.setattr(C, "REPO", repo)
    monkeypatch.setattr(C, "EXPERTISE", repo / "Agents" / "expertise")
    assert build_kb.preflight_expertise() == []


# --- guard: nothing reads the corpus expertise again ------------------------------

def _divides(node: ast.AST, word: str) -> bool:
    return (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
            and isinstance(node.right, ast.Constant) and node.right.value == word)


def test_no_kb_build_module_reads_the_corpus_expertise():
    """Every ``... / "expertise"`` in kb_build must be ``... / "Agents" / "expertise"``;
    the one exception is the preflight that names the corpus copy to refuse it.
    And nothing may use a name called EXPERT (the old corpus constant)."""
    bad = []
    for py in sorted(KB_BUILD.glob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        allowed = set()
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "preflight_expertise" \
                    and py.name == "build_kb.py":
                allowed |= {id(n) for n in ast.walk(fn)}
        for node in ast.walk(tree):
            if _divides(node, "expertise") and id(node) not in allowed \
                    and not _divides(node.left, "Agents"):
                bad.append(f"{py.name}:{node.lineno} joins 'expertise' to something other than Agents/")
            if isinstance(node, ast.Attribute) and node.attr == "EXPERT":
                bad.append(f"{py.name}:{node.lineno} reads .EXPERT")
            if isinstance(node, ast.Name) and node.id == "EXPERT":
                bad.append(f"{py.name}:{node.lineno} uses EXPERT")
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and id(node) not in allowed:
                v = node.value.replace("\\", "/")
                if "Resources/expertise" in v and "\n" not in v:   # docstrings may say it
                    bad.append(f"{py.name}:{node.lineno} names Resources/expertise in a string")
    assert not bad, bad


def test_ingest_inputs_name_the_tracked_files():
    import importlib
    for mod_name in set(C.EXPERTISE_INPUTS.values()):
        mod = importlib.import_module(mod_name)
        expertise = [Path(p) for p in mod.INPUTS if "expertise" in Path(p).parts]
        assert expertise, f"{mod_name}.INPUTS lists no expertise file"
        for p in expertise:
            assert p.parent == C.EXPERTISE, f"{mod_name} reads {p}"
            assert p.name in C.EXPERTISE_INPUTS


def test_recipe_rows_come_from_the_tracked_file(monkeypatch):
    """The recipe ingest opens the tracked patterns file, and its rows carry the
    pull request 101 fixes the June copy lacks (Analyze CHOP menu tokens, the
    Noise TOP settings of glsl_particle_swarm)."""
    pytest.importorskip("yaml")
    import ingest_recipes
    opened = []
    real = Path.read_text

    def _spy(self, *a, **k):
        opened.append(Path(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", _spy)
    rows = {r["id"]: r["text"] for r in ingest_recipes._patterns_from_yaml()}
    assert opened == [C.EXPERTISE / NAME]
    audio = rows["pattern:audio_reactive_visuals"]
    assert "analyze.function=['highestpeakvalue', 'rmspower']" in audio
    assert "'Peak'" not in audio
    # The tracked file adds a Noise TOP format entry, with its value (ticket 58).
    assert "noiseTOP.format=rgba32float" in rows["pattern:glsl_particle_swarm"]


def test_no_recipe_key_parameter_comes_out_empty():
    """Ticket 58: recipes write a key parameter's setting as ``typical_values``,
    ``value`` or ``typical_range``; the ingest read only the first, so the
    glsl_particle_swarm settings reached the KB as ``op.param=`` with nothing after.
    Every key parameter shown in a pattern row must carry its setting."""
    pytest.importorskip("yaml")
    import ingest_recipes
    for row in ingest_recipes._patterns_from_yaml():
        text = row["text"]
        if ". Key params: " not in text:
            continue
        shown = text.split(". Key params: ", 1)[1].split(". (validated=", 1)[0]
        for entry in shown.split("; "):
            name, _, value = entry.partition("=")
            assert value.strip(), f"{row['id']}: {name} has no setting"

