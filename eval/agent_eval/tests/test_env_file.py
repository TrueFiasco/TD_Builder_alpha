#!/usr/bin/env python3
"""A `.env` in the checkout reaches every trial's server (ticket 136).

The offline server loads it (MCP/server_core/config/__init__.py), and a trial's
server runs from this checkout, so a file there changed a run (a line that
switches the search off) or carried the bridge's token into it, and the run's
record said nothing. Names only: no value may be printed, logged or stored.

No KB, no model, no CLI, no TouchDesigner.
Run: py -3.11 -m pytest eval/agent_eval/tests/test_env_file.py -q
"""
from __future__ import annotations

import ast
import json
import sys
import types
from pathlib import Path

import pytest

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT_EVAL_DIR))

import ab_report as A  # noqa: E402
import identity as I  # noqa: E402
import preflight as P  # noqa: E402
import run_agent_eval as R  # noqa: E402

VALUE = "value-that-must-not-show"
SERVER_CONFIG = R.REPO_ROOT / "MCP" / "server_core" / "config" / "__init__.py"


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "REPO_ROOT", tmp_path)
    return tmp_path


def _write(root: Path, text: str, where: str = ".env") -> None:
    f = root / where
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def _runner(monkeypatch, *argv):
    """main() up to its first trial: the run's identity, or why it stopped."""
    class Reached(Exception):
        pass

    def sweep(args, cfg, scenarios, lane, model_id, identity):
        raise Reached(identity)

    monkeypatch.setattr(R, "build_identity", lambda *a: {})
    monkeypatch.setattr(R, "run_sweep", sweep)
    monkeypatch.setattr(sys, "argv", ["run_agent_eval.py", *argv])
    try:
        R.main()
    except Reached as r:
        return r.args[0]
    except SystemExit as e:
        return str(e.code)
    raise AssertionError("main() came back without running")


@pytest.mark.parametrize("line", ["RS_DISABLE", "TD_API_TOKEN", "rs_bm25_top", "HF_TOKEN"])
def test_a_setting_in_the_file_stops_the_preflight_by_name(checkout, monkeypatch, capsys, line):
    _write(checkout, f"# mine\n{line}={VALUE}\n")
    monkeypatch.setattr(P, "preflight", lambda *a, **k: pytest.fail("the preflight ran"))
    assert P.main([]) == 1
    out = capsys.readouterr()
    assert ".env" in out.err and line in out.err and "--allow-env-file" in out.err
    assert VALUE not in out.out + out.err


@pytest.mark.parametrize("lane", ["model", "replay"])
def test_a_setting_in_the_file_stops_a_run_in_both_lanes(checkout, monkeypatch, capsys, lane):
    argv = ["--lane", lane, "--scenario", "s09_kb_only"] if lane == "replay" else ["--lane", lane]
    monkeypatch.setattr(R, "select_scenarios", lambda args: [])
    _write(checkout, f"RS_DISABLE={VALUE}\n")
    told = _runner(monkeypatch, *argv)
    out = capsys.readouterr()
    assert ".env" in told and "RS_DISABLE" in told and VALUE not in told + out.out + out.err
    assert _runner(monkeypatch, *argv, "--allow-env-file") == {
        "env_file": {"file": ".env", "settings": ["RS_DISABLE"], "others": [],
                     "names_not_shown": 0}}
    baseline = _runner(monkeypatch, *argv, "--allow-env-file", "--capture-baseline")
    assert "no baseline" in baseline and VALUE not in baseline
    (checkout / ".env").unlink()
    assert _runner(monkeypatch, *argv) == {}


def test_a_name_that_is_no_setting_is_recorded_and_stops_nothing(checkout):
    _write(checkout, f"MY_EDITOR={VALUE}\n")
    assert R.env_file_error(allowed=False) is None
    assert I.env_file(checkout) == {"file": ".env", "settings": [], "others": ["MY_EDITOR"],
                                    "names_not_shown": 0}


def test_a_pasted_key_is_counted_and_never_shown(checkout):
    """The server takes everything before the first "=" for a name, so the last
    line of a pasted key would be shown as one."""
    _write(checkout, "TD_API_TOKEN=x\nqL8vPz3kWmT1==\nexport RS_DISABLE=1\n")
    found = I.env_file(checkout)
    assert found == {"file": ".env", "settings": ["TD_API_TOKEN"], "others": [],
                     "names_not_shown": 2}


def test_a_file_that_cannot_be_read_stops_the_run(checkout):
    (checkout / ".env").write_bytes(b"\xff\xfeR\x00S\x00")
    assert "cannot be read" in R.env_file_error(allowed=False)
    assert R.env_file_error(allowed=True) is None


def test_the_runs_identity_and_the_ab_report_show_the_names(checkout, capsys, tmp_path):
    _write(checkout, f"RS_DISABLE={VALUE}\nMY_EDITOR={VALUE}\n")
    ident = R.env_file_identity()
    assert ident["env_file"]["settings"] == ["RS_DISABLE"]
    assert ident["env_file"]["others"] == ["MY_EDITOR"]
    assert VALUE not in json.dumps(ident)
    run = tmp_path / "runs" / "run-1"
    run.mkdir(parents=True)
    (run / "report.json").write_text(json.dumps(
        {"identity": ident, "arm": {"config": "bare", "experts": True}, "scenarios": {}}),
        encoding="utf-8")
    assert A.main(["run-1", "--runs-dir", str(run.parent)]) == 0
    out = capsys.readouterr().out
    assert "run-1: .env in the checkout set RS_DISABLE, MY_EDITOR;" in out
    (checkout / ".env").unlink()
    assert R.env_file_identity() == {}
    assert A.env_file_note("run-1", {"identity": {}}) is None


def test_the_preflights_report_names_an_allowed_file(checkout, monkeypatch, capsys):
    _write(checkout, f"RS_DISABLE={VALUE}\n")
    monkeypatch.setattr(P, "preflight", lambda *a, **k: {"leaks": []})
    assert P.main(["--allow-env-file"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["env_file"]["settings"] == ["RS_DISABLE"]
    assert VALUE not in out.out + out.err


def test_a_run_with_such_a_file_equals_no_other_run():
    """The same names can hold other values, and no value is stored."""
    file = {"env_file": {"file": ".env", "settings": ["RS_BM25_TOP"], "others": [],
                         "names_not_shown": 0}}
    harmless = {"env_file": {"file": ".env", "settings": [], "others": ["MY_EDITOR"],
                             "names_not_shown": 0}}
    for a, b in ((file, {}), ({}, file), (file, file)):
        assert [m[0] for m in I.arm_identity_mismatches(a, b)] == ["env_file"]
    for a, b in ((harmless, {}), ({}, harmless), ({}, {}), ({}, None)):
        assert I.arm_identity_mismatches(a, b) == []


@pytest.mark.parametrize("files", [
    {".env": "RS_A=1\n"}, {"MCP/server_core/.env": "RS_B=1\n"},
    {".env": "RS_A=1\n", "MCP/server_core/.env": "RS_B=1\n"},
    {".env": "# RS_X=1\n\n RS_A = 1\nRS_C='x=y'\n=5\nnothing\nRS_A=2\n"},
    {".env": "﻿RS_A=1\nRS_B=2\n"}, {}])
def test_the_harness_reads_the_file_as_the_server_does(tmp_path, files):
    """The server's own loader and its own list of places, run on the same files."""
    for where, text in files.items():
        _write(tmp_path, text, where)
    env: dict = {}
    parts = [n for n in ast.parse(SERVER_CONFIG.read_text(encoding="utf-8")).body
             if (isinstance(n, ast.FunctionDef) and n.name == "_load_env_file")
             or (isinstance(n, ast.For) and getattr(n.target, "id", "") == "_env_path")]
    assert len(parts) == 2
    exec(compile(ast.Module(parts, []), "server config", "exec"), {   # noqa: S102
        "os": types.SimpleNamespace(environ=env), "Path": Path, "_ROOT": tmp_path,
        "__file__": str(tmp_path / "MCP" / "server_core" / "config" / "__init__.py")})
    found = I.env_file(tmp_path)
    assert (found is None) == (not files)
    if found:
        assert (tmp_path / found["file"]).is_file()
        shown = set(found["settings"]) | set(found["others"])
        assert shown <= set(env) and len(env) == len(shown) + found["names_not_shown"]


def test_every_setting_the_harness_lists_counts_as_one():
    kept = R.TRIAL_ENV_KEPT | R.TRIAL_ENV_KEPT_LIVE
    template = (AGENT_EVAL_DIR.parents[1] / "Config" / ".env.template").read_text(encoding="utf-8")
    named = {ln.lstrip("# ").split("=")[0] for ln in template.splitlines()
             if "=" in ln and ln.lstrip("# ").split("=")[0].isupper()}
    assert {"TD_API_TOKEN", "EMBEDDING_MODEL", "GRAPH_DATA_PATH"} <= named & kept
    assert sorted(n for n in named if not I.is_setting(n)) == []
    system = {"PATH", "HOME", "TEMP", "LANG", "APPDATA", "HTTP_PROXY", "CLAUDE_CONFIG_DIR"}
    assert not [n for n in system if I.is_setting(n)]
    ours = {n for n in kept if n.split("_")[0] in {
        "TD", "RS", "EMBEDDING", "UNIFIED", "GRAPH", "HF", "SENTENCE", "TRANSFORMERS",
        "TOKENIZERS", "OMP", "MKL", "OPENBLAS", "NUMEXPR"}}
    assert len(ours) > 40 and sorted(n for n in ours if not I.is_setting(n)) == []
