#!/usr/bin/env python3
r"""Identity two-tier tests (hygiene bundle H4b) — pure, KB-free, no model.

Pins the warn-tier contract: AGENT_IDENTITY_WARN_FIELDS mismatches WARN and
proceed (exit-code-neutral); only AGENT_IDENTITY_FIELDS mismatches refuse.
engine_code_hash is deterministic, newline-invariant, and edit/rename
sensitive. git_sha is informational — in neither tuple, never compared.

Run: py -3.11 -m pytest eval/agent_eval/tests/test_identity_tiers.py -q
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT_EVAL_DIR))

import identity  # noqa: E402
import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402


# ---------------------------------------------------------------------------
# Tier declarations
# ---------------------------------------------------------------------------
def test_warn_and_hard_tiers_disjoint():
    overlap = set(identity.AGENT_IDENTITY_WARN_FIELDS) & set(identity.AGENT_IDENTITY_FIELDS)
    assert not overlap, (
        f"{overlap} in BOTH tiers — a field is either refuse-worthy or "
        f"warn-worthy, never both"
    )


def test_git_sha_in_neither_tier():
    for tier in (identity.AGENT_IDENTITY_FIELDS, identity.AGENT_IDENTITY_WARN_FIELDS):
        assert "git_sha" not in tier, "git_sha is informational only — never compared"


# ---------------------------------------------------------------------------
# engine_code_hash
# ---------------------------------------------------------------------------
def _seed(root: Path, files: dict[str, bytes]):
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)


def test_engine_code_hash_stable_and_edit_sensitive(tmp_path):
    _seed(tmp_path, {"core/a.py": b"x = 1\n", "validation/b.py": b"y = 2\n"})
    h1 = identity.engine_code_hash(tmp_path)
    assert h1 == identity.engine_code_hash(tmp_path), "not deterministic"

    (tmp_path / "core" / "a.py").write_bytes(b"x = 1  # comment\n")
    assert identity.engine_code_hash(tmp_path) != h1, "blind to a file edit"


def test_engine_code_hash_rename_sensitive(tmp_path):
    _seed(tmp_path, {"core/a.py": b"x = 1\n"})
    h1 = identity.engine_code_hash(tmp_path)
    (tmp_path / "core" / "a.py").rename(tmp_path / "core" / "a2.py")
    assert identity.engine_code_hash(tmp_path) != h1, "blind to a rename (relpath is hashed)"


def test_engine_code_hash_newline_invariant(tmp_path):
    _seed(tmp_path, {"core/a.py": b"x = 1\ny = 2\n"})
    h_lf = identity.engine_code_hash(tmp_path)
    (tmp_path / "core" / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    assert identity.engine_code_hash(tmp_path) == h_lf, (
        "CRLF checkout flips the hash — autocrlf would make the warn tier cry wolf"
    )


def test_engine_code_hash_empty_reads_unknown(tmp_path):
    assert identity.engine_code_hash(tmp_path) is None
    # None on the CURRENT side vs a stamped prior is a mismatch (warn); None
    # on the PRIOR side is 'unknown' (warn). Neither can refuse — warn tier.


# ---------------------------------------------------------------------------
# engine_code_hash over BOTH trees (issue 18, owner ruling PR7): the module
# that really builds (ToeBuilderBridge) lives in
# MCP/server_core/meta_agentic/execution, outside MCP/engine.
# ---------------------------------------------------------------------------
_ENGINE = "MCP/engine"
_EXEC = "MCP/server_core/meta_agentic/execution"


def _two_trees(repo: Path):
    return repo / _ENGINE, repo / _EXEC


def test_engine_code_hash_sees_builder_tree_edit(tmp_path):
    _seed(tmp_path, {f"{_ENGINE}/core/a.py": b"x = 1\n",
                     f"{_EXEC}/toe_builder_bridge.py": b"b = 1\n"})
    roots = _two_trees(tmp_path)
    h1 = identity.engine_code_hash(*roots, base=tmp_path)
    (tmp_path / _EXEC / "toe_builder_bridge.py").write_bytes(b"b = 2\n")
    assert identity.engine_code_hash(*roots, base=tmp_path) != h1, (
        "blind to a builder (meta_agentic/execution) edit"
    )


def test_engine_code_hash_move_between_trees_changes_hash(tmp_path):
    _seed(tmp_path, {f"{_ENGINE}/core/a.py": b"x = 1\n",
                     f"{_EXEC}/m.py": b"m = 1\n"})
    roots = _two_trees(tmp_path)
    h1 = identity.engine_code_hash(*roots, base=tmp_path)
    (tmp_path / _EXEC / "m.py").rename(tmp_path / _ENGINE / "m.py")
    assert identity.engine_code_hash(*roots, base=tmp_path) != h1, (
        "a file moved between the two trees left the hash unchanged"
    )


def test_engine_code_hash_same_relname_in_both_trees_no_collision(tmp_path):
    # Same relative name, contents swapped between the trees: if paths were
    # recorded relative to each tree, both layouts would hash identically.
    _seed(tmp_path, {f"{_ENGINE}/util.py": b"A\n", f"{_EXEC}/util.py": b"B\n"})
    roots = _two_trees(tmp_path)
    h1 = identity.engine_code_hash(*roots, base=tmp_path)
    _seed(tmp_path, {f"{_ENGINE}/util.py": b"B\n", f"{_EXEC}/util.py": b"A\n"})
    assert identity.engine_code_hash(*roots, base=tmp_path) != h1, (
        "same-named files in the two trees collide"
    )


def test_engine_code_hash_two_trees_newline_invariant_and_order_free(tmp_path):
    _seed(tmp_path, {f"{_ENGINE}/a.py": b"x = 1\n", f"{_EXEC}/b.py": b"y = 2\n"})
    eng, exe = _two_trees(tmp_path)
    h = identity.engine_code_hash(eng, exe, base=tmp_path)
    assert identity.engine_code_hash(exe, eng, base=tmp_path) == h, (
        "argument order changed the hash"
    )
    (tmp_path / _EXEC / "b.py").write_bytes(b"y = 2\r\n")
    assert identity.engine_code_hash(eng, exe, base=tmp_path) == h


def test_engine_code_hash_two_trees_empty_reads_unknown(tmp_path):
    assert identity.engine_code_hash(*_two_trees(tmp_path), base=tmp_path) is None


def test_build_identity_hashes_both_trees():
    # The real call site must cover the builder tree, not only MCP/engine.
    repo = R.REPO_ROOT
    expected = identity.engine_code_hash(
        repo / "MCP" / "engine",
        repo / "MCP" / "server_core" / "meta_agentic" / "execution",
        base=repo,
    )
    assert expected is not None
    assert R.engine_code_hash_for_repo() == expected


# ---------------------------------------------------------------------------
# git_sha never compared
# ---------------------------------------------------------------------------
def test_identities_differing_only_in_git_sha_match():
    a = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS + identity.AGENT_IDENTITY_WARN_FIELDS}
    b = dict(a)
    a["git_sha"], b["git_sha"] = "aaa1111", "bbb2222"
    for tier in (identity.AGENT_IDENTITY_FIELDS, identity.AGENT_IDENTITY_WARN_FIELDS):
        mism, unknown = identity.identity_mismatches(a, b, tier)
        assert mism == [] and unknown == [], (tier, mism, unknown)


# ---------------------------------------------------------------------------
# compare_against: warn tier is exit-neutral, hard tier still refuses
# ---------------------------------------------------------------------------
def _replay_sweep_and_baseline(tmp_path, *, diverge_field, diverge_value):
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS
             + identity.AGENT_IDENTITY_WARN_FIELDS}
    ident["model_id"] = None      # structurally None on the replay lane
    ident["cli_version"] = None
    ident["engine_code_hash"] = "engine-old"
    # One scenario compared clean, so only the identity tier can move the
    # exit code (a compare that compares nothing exits 4, ticket 67).
    baseline = {"identity": dict(ident), "scenarios": {"s09": {"pass_rate": 1.0}}}
    sweep_ident = dict(ident)
    sweep_ident[diverge_field] = diverge_value
    sweep = {"lane": "replay", "identity": sweep_ident, "results": {
        "s09": [S.ScoreResult(scenario_id="s09", lane="replay", verdict="PASS")]}}
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    args = argparse.Namespace(compare=str(baseline_path), allow_identity_drift=False)
    return args, sweep


def test_compare_warn_tier_is_exit_neutral(tmp_path, capsys):
    args, sweep = _replay_sweep_and_baseline(
        tmp_path, diverge_field="engine_code_hash", diverge_value="engine-new")
    rc = R.compare_against(args, sweep)
    out = capsys.readouterr().out  # stdout: warn lines must reach the CI step summary
    assert rc == 0, f"warn tier changed the exit code: rc={rc}"
    assert "WARNING (soft identity) engine_code_hash" in out, out


def test_compare_hard_tier_still_refuses(tmp_path, capsys):
    args, sweep = _replay_sweep_and_baseline(
        tmp_path, diverge_field="kb_sha", diverge_value="kb-drifted")
    rc = R.compare_against(args, sweep)
    assert rc == 3, f"hard-tier mismatch must refuse with exit 3: rc={rc}"


def test_compare_missing_soft_identity_warns_and_proceeds(tmp_path, capsys):
    args, sweep = _replay_sweep_and_baseline(
        tmp_path, diverge_field="engine_code_hash", diverge_value="engine-new")
    prior = json.loads(Path(args.compare).read_text(encoding="utf-8"))
    del prior["identity"]["engine_code_hash"]  # pre-H4b baseline shape
    Path(args.compare).write_text(json.dumps(prior), encoding="utf-8")
    rc = R.compare_against(args, sweep)
    out = capsys.readouterr().out
    assert rc == 0, f"unknown soft identity must not refuse: rc={rc}"
    assert "no soft identity for ['engine_code_hash']" in out, out


# ---------------------------------------------------------------------------
# guidance_hash: replay-lane exclusion (PR #37 post-merge audit) — replay
# injects no guidance, but build_identity re-reads guidance.md on every lane,
# so without the exclusion every guidance.md edit false-refused Lane R's
# --compare permanently.
# ---------------------------------------------------------------------------
def test_compare_replay_guidance_hash_excluded(tmp_path, capsys):
    args, sweep = _replay_sweep_and_baseline(
        tmp_path, diverge_field="guidance_hash", diverge_value="guidance-edited")
    rc = R.compare_against(args, sweep)
    assert rc == 0, \
        f"guidance_hash drift false-refused the replay compare: rc={rc}"


def test_compare_model_lane_guidance_hash_still_refuses(tmp_path):
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS}
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(
        json.dumps({"identity": dict(ident), "scenarios": {}}),
        encoding="utf-8")
    args = argparse.Namespace(compare=str(baseline_path),
                              allow_identity_drift=False)
    sweep = {"lane": "model", "results": {},
             "identity": dict(ident, guidance_hash="guidance-edited")}
    rc = R.compare_against(args, sweep)
    assert rc == 3, \
        "guidance_hash is a model-lane fact and must still refuse there"


# ---------------------------------------------------------------------------
# setting_sources (code review 2026-12-23, range 2): from pull request 139 no
# arm loads the maintainer's user settings (`--setting-sources project`). The
# committed baseline and A/B round 1 ran the guided arm without the flag, so
# with the user's hooks and plugins. A model-lane compare across that change
# is refused, like any other drift in what produced the numbers.
# ---------------------------------------------------------------------------
def _model_ident(**fields):
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS}
    ident.update(fields)
    return {k: v for k, v in ident.items() if v is not None}


def _model_compare(tmp_path, prior_ident, cur_ident, *, allow=False):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"identity": prior_ident,
                                "scenarios": {"s09": {"pass_rate": 1.0}}}),
                    encoding="utf-8")
    args = argparse.Namespace(compare=str(path), allow_identity_drift=allow)
    sweep = {"lane": "model", "identity": cur_ident, "results": {
        "s09": [S.ScoreResult(scenario_id="s09", lane="model", verdict="PASS")]}}
    return R.compare_against(args, sweep)


def test_setting_sources_is_a_hard_identity_field():
    assert "setting_sources" in identity.AGENT_IDENTITY_FIELDS


def test_build_identity_stamps_the_trial_setting_sources_on_the_model_lane(monkeypatch):
    fake = SimpleNamespace(server_version=lambda: "0", tool_names=lambda: ["a"],
                           live_tool_names=lambda: ["b"])
    monkeypatch.setitem(sys.modules, "inproc", fake)
    monkeypatch.setattr(identity, "cli_version", lambda cli="claude": "2.1.354")
    cfg = {"scenario_set_version": "v", "cli": "claude"}
    model = R.build_identity(cfg, "model", "claude-x")
    cmd = R.model_cli_command("claude", "claude-x", Path("C:/t/mcp.eval.json"),
                              {"id": "sx"}, live=False, guided=True)
    assert model["setting_sources"] == cmd[cmd.index("--setting-sources") + 1] == "project"
    assert R.build_identity(cfg, "replay", None)["setting_sources"] is None


def test_a_model_baseline_from_before_the_change_is_refused(tmp_path, capsys):
    """A model-lane identity without the field predates it: its guided and
    bare trials loaded the CLI's default sources, the user's among them."""
    prior = _model_ident(setting_sources=None)
    rc = _model_compare(tmp_path, prior, _model_ident(setting_sources="project"))
    err = capsys.readouterr().err
    assert rc == 3, err
    assert "setting_sources: prior='user,project,local' current='project'" in err, err
    assert _model_compare(tmp_path, prior, _model_ident(setting_sources="project"),
                          allow=True) == 0
    assert "NON-COMPARABLE" in capsys.readouterr().err


def test_a_skill_arm_baseline_from_before_the_change_loaded_project_settings_only(
        tmp_path):
    """The skill arm passed --setting-sources project from its first day."""
    prior = _model_ident(setting_sources=None, skills_hash="h")
    cur = _model_ident(setting_sources="project", skills_hash="h")
    assert _model_compare(tmp_path, prior, cur) == 0


def test_two_model_runs_after_the_change_compare(tmp_path):
    same = _model_ident(setting_sources="project")
    assert _model_compare(tmp_path, same, dict(same)) == 0


def test_the_replay_compare_is_not_refused_on_setting_sources(tmp_path, capsys):
    """Replay starts no CLI, so the field is None there: the nightly compares
    against the committed (pre-change, model-lane) baseline as before."""
    prior = _model_ident(setting_sources=None)
    sweep_ident = dict(prior, model_id=None, cli_version=None, setting_sources=None)
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"identity": prior,
                                "scenarios": {"s09": {"pass_rate": 1.0}}}),
                    encoding="utf-8")
    args = argparse.Namespace(compare=str(path), allow_identity_drift=False)
    sweep = {"lane": "replay", "identity": sweep_ident, "results": {
        "s09": [S.ScoreResult(scenario_id="s09", lane="replay", verdict="PASS")]}}
    assert R.compare_against(args, sweep) == 0, capsys.readouterr().err


def test_the_committed_baseline_records_project_settings_only():
    """The committed baseline is the 0.3.0 release capture: every arm passed
    --setting-sources project and the identity says so. The same identity
    without the field, as the July captures had it, reads as the CLI's
    default sources."""
    committed = json.loads(R.BASELINE_PATH.read_text(encoding="utf-8"))["identity"]
    assert committed.get("model_id") and committed["setting_sources"] == "project"
    assert identity.with_known_setting_sources(committed)["setting_sources"] == "project"
    before = {k: v for k, v in committed.items() if k != "setting_sources"}
    assert identity.with_known_setting_sources(before)["setting_sources"] == \
        identity.CLI_DEFAULT_SETTING_SOURCES == "user,project,local"
