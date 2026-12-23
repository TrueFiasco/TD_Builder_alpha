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

VERSION = "1.2.0"

PAGE = """# What is tested

| Kind | Run |
|---|---|
| Live edits | The acceptance probes P10 and P16–P21. The live eval scenarios (s15–s17). |
| The webserver | MCP API 1.2.0 ran as a second copy. |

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
          scenarios=(1, 15, 16, 17), live=(15, 16, 17), pointers: str | None = None,
          version_line: str | None = f'MCP_API_VERSION = "{VERSION}"\n') -> Path:
    lc = rules["live_coverage"]
    if version_line is not None:
        vf = tmp_path / lc["webserver_version_file"]
        vf.parent.mkdir(parents=True, exist_ok=True)
        vf.write_text(f'"""Version."""\n\n{version_line}\n\ndef get_mcp_api_version():\n'
                      "    return MCP_API_VERSION\n", encoding="utf-8")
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


# ---------------------------------------------------------------------------
# Ticket 129: the page names the webserver version of the branch
# ---------------------------------------------------------------------------
def test_a_new_webserver_version_the_page_does_not_name_fails(tmp_path, rules):
    repo = _repo(tmp_path, rules, version_line='MCP_API_VERSION = "1.3.0"')
    findings = _run(rules, repo)
    assert len(findings) == 1
    sev, rel, _, rid, msg = findings[0]
    assert (sev, rid, rel) == ("error", "live-coverage-named", rules["live_coverage"]["page"])
    assert "MCP API 1.3.0" in msg and rules["live_coverage"]["webserver_version_file"] in msg


def test_a_longer_version_on_the_page_does_not_name_it(tmp_path, rules):
    for named in ("MCP API 1.2.01", "MCP API 1.2.0.1", "MCP API 11.2.0"):
        page = PAGE.replace("MCP API 1.2.0", named)
        assert len(_run(rules, _repo(tmp_path, rules, page=page))) == 1, named


def test_the_version_at_the_end_of_a_sentence_counts(tmp_path, rules):
    page = PAGE.replace("MCP API 1.2.0 ran as a second copy.", "It ran MCP API 1.2.0.")
    assert _run(rules, _repo(tmp_path, rules, page=page)) == []


def test_a_version_file_without_its_line_fails(tmp_path, rules):
    findings = _run(rules, _repo(tmp_path, rules, version_line="VERSION = '1.2.0'"))
    assert len(findings) == 1
    assert findings[0][1] == rules["live_coverage"]["webserver_version_file"]
    assert "no webserver version found" in findings[0][4]


def test_a_missing_version_file_fails(tmp_path, rules):
    findings = _run(rules, _repo(tmp_path, rules, version_line=None))
    assert len(findings) == 1 and "no webserver version found" in findings[0][4]


def test_this_repo_names_every_live_check():
    findings: list = []
    docs_lint.check_live_coverage(REAL_RULES, findings)
    assert findings == []
