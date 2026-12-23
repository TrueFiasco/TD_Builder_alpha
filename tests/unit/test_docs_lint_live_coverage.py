"""Docs lint rule `live-coverage-named` (scripts/docs_lint.py, tickets 49 and 63).

docs/WHAT_IS_TESTED.md says a pull request that adds or removes live coverage
updates it. The lint checks what it can see: every live acceptance probe and
every live eval scenario is named on the page, the page keeps its rule, and the
pages where an author meets the rule still point to it.

Each case builds a small repo in a temporary folder with the real rule entry,
so the names under test are the names CI checks. The last test runs the rule
on this repo. Hermetic: stdlib and files only.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_SCRIPT = REPO / "scripts" / "docs_lint.py"
_RULES = REPO / "scripts" / "docs_lint_rules.json"


def _load():
    mod = sys.modules.get("docs_lint")
    if mod is None:
        spec = importlib.util.spec_from_file_location("docs_lint", _SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


docs_lint = _load()
REAL_RULES = json.loads(_RULES.read_text(encoding="utf-8"))

PAGE = """# What is tested

| Kind | Run |
|---|---|
| Live edits | The acceptance probes P10 and P16–P21. The live eval scenarios (s15–s17). |

## When this page changes

A pull request that adds live coverage updates this page.
"""

PROBES = """
def test_p01_server_identity(probe):
    pass

def test_p10_td_python_class_docs(live_probe, td_live):
    pass

{more}
""" + "\n".join(
    f"def test_p{n}_live_thing(live_probe, td_live):\n    pass\n" for n in range(16, 22))


@pytest.fixture
def rules():
    r = copy.deepcopy(REAL_RULES)
    r["live_coverage"]["min_live_probes"] = 7
    r["live_coverage"]["min_live_scenarios"] = 3
    return r


def _repo(tmp_path: Path, rules: dict, *, page: str = PAGE, more_probes: str = "",
          scenarios=(1, 15, 16, 17), live=(15, 16, 17), pointers: str | None = None) -> Path:
    lc = rules["live_coverage"]
    (tmp_path / lc["page"]).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / lc["page"]).write_text(page, encoding="utf-8")
    for rel in lc["pointer_files"]:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        text = pointers if pointers is not None else f"See [{Path(lc['page']).name}](x).\n"
        p.write_text(text, encoding="utf-8")
    probe = tmp_path / lc["probe_file"]
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text(PROBES.format(more=more_probes), encoding="utf-8")
    sd = tmp_path / lc["scenario_dir"]
    sd.mkdir(parents=True, exist_ok=True)
    for n in scenarios:
        req = [lc["live_requirement"]] if n in live else []
        (sd / f"s{n:02d}_case.json").write_text(json.dumps({"requires": req}), encoding="utf-8")
    return tmp_path


def _run(rules: dict, repo: Path) -> list:
    findings: list = []
    docs_lint.check_live_coverage(rules, findings, repo=repo)
    return findings


def test_a_page_naming_every_live_check_passes(tmp_path, rules):
    assert _run(rules, _repo(tmp_path, rules)) == []


def test_a_new_live_probe_the_page_does_not_name_fails(tmp_path, rules):
    repo = _repo(tmp_path, rules,
                 more_probes="def test_p22_live_new(live_probe, td_live):\n    pass\n")
    findings = _run(rules, repo)
    assert len(findings) == 1
    sev, rel, _, rid, msg = findings[0]
    assert (sev, rid) == ("error", "live-coverage-named")
    assert rel == rules["live_coverage"]["probe_file"]
    assert "P22" in msg and "test_p22_live_new" in msg and "WHAT_IS_TESTED.md" in msg


def test_a_range_on_the_page_names_every_probe_in_it(tmp_path, rules):
    page = PAGE.replace("P16–P21", "P16–P22")
    repo = _repo(tmp_path, rules, page=page,
                 more_probes="def test_p22_live_new(live_probe, td_live):\n    pass\n")
    assert _run(rules, repo) == []


def test_an_offline_probe_need_not_be_named(tmp_path, rules):
    repo = _repo(tmp_path, rules,
                 more_probes="def test_p23_offline_new(probe):\n    pass\n")
    assert _run(rules, repo) == []


def test_a_new_live_scenario_the_page_does_not_name_fails(tmp_path, rules):
    repo = _repo(tmp_path, rules, scenarios=(1, 15, 16, 17, 22), live=(15, 16, 17, 22))
    findings = _run(rules, repo)
    assert len(findings) == 1
    assert "s22" in findings[0][4]
    assert findings[0][1].endswith("s22_case.json")


def test_the_page_must_keep_its_rule(tmp_path, rules):
    page = PAGE.replace("## When this page changes", "## Later")
    findings = _run(rules, _repo(tmp_path, rules, page=page))
    assert [f[3] for f in findings] == ["live-coverage-named"]
    assert "When this page changes" in findings[0][4]


def test_each_pointer_file_must_name_the_page(tmp_path, rules):
    findings = _run(rules, _repo(tmp_path, rules, pointers="Nothing here.\n"))
    assert sorted(f[1] for f in findings) == sorted(rules["live_coverage"]["pointer_files"])


def test_a_parse_that_finds_too_few_live_probes_fails(tmp_path, rules):
    rules["live_coverage"]["live_fixture"] = "renamed_fixture"
    findings = _run(rules, _repo(tmp_path, rules))
    assert len(findings) == 1 and "found 0 live probe(s)" in findings[0][4]


def test_this_repo_names_every_live_check():
    findings: list = []
    docs_lint.check_live_coverage(REAL_RULES, findings)
    assert findings == []
