"""Skill lint (scripts/skill_lint.py, ticket 21).

Each test builds a small repo in a temporary folder, writes one skill into it
and runs the lint with the real rules file, so the limits under test are the
limits CI applies. One good skill passes; one bad skill per rule fails with
that rule's id. The last tests run the lint on this repo: it passes today,
and only because of the one fault listed as known.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_SCRIPT = REPO / "scripts" / "skill_lint.py"
_RULES = REPO / "scripts" / "skill_lint_rules.json"


def _load():
    mod = sys.modules.get("skill_lint")
    if mod is None:
        spec = importlib.util.spec_from_file_location("skill_lint", _SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod  # dataclasses look the module up by name
        spec.loader.exec_module(mod)
    return mod


skill_lint = _load()
REAL_RULES = json.loads(_RULES.read_text(encoding="utf-8"))


@pytest.fixture
def rules():
    """The real limits, with the repo's own exceptions taken out."""
    r = copy.deepcopy(REAL_RULES)
    r["known_faults"] = []
    r["size_budget"]["per_skill"] = {}
    r["scan"]["min_skills"] = 1
    return r


GOOD_BODY = """
# Good skill

Read [the reference](references/detail.md) and [its section](references/detail.md#part)
before you start. See also [the docs](https://example.com/docs), [this part](#use)
and ![a picture](images/diagram.png).

[ref]: references/detail.md

## Use

Code is not a link: `[x](../../outside.md)` and

```python
rows = table[0](../not/a/link.md)
```

~~~
[still code](../../also_outside.md)
~~~
"""


def make_skill(root: Path, folder: str = "good-skill", *, name: str | None = None,
               description: str = "Use when testing the skill lint.",
               body: str = GOOD_BODY, extra_front: str = "",
               files: dict[str, str] | None = None, newline: str = "\n") -> Path:
    skill_dir = root / "Agents" / folder
    skill_dir.mkdir(parents=True)
    front = ["---", f"name: {folder if name is None else name}"]
    if description is not None:
        front.append(f"description: {description}")
    if extra_front:
        front.append(extra_front.rstrip("\n"))
    front.append("---")
    text = "\n".join(front) + "\n" + body
    (skill_dir / "SKILL.md").write_bytes(text.replace("\n", newline).encode("utf-8"))
    # The good body links both default files; another body gets none unless asked.
    default_files = ({"references/detail.md": "# Detail\n", "images/diagram.png": "png"}
                     if body is GOOD_BODY else {})
    for rel, content in (default_files if files is None else files).items():
        p = skill_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return skill_dir


def run(root: Path, rules: dict):
    faults, known, n = skill_lint.lint(root, rules)
    return faults, known, n


def rule_ids(faults) -> list[str]:
    return sorted(f.rule for f in faults)


# ---------------------------------------------------------------------------
# The good skill
# ---------------------------------------------------------------------------
def test_good_skill_passes(tmp_path, rules):
    make_skill(tmp_path)
    faults, known, n = run(tmp_path, rules)
    assert faults == []
    assert known == []
    assert n == 1


def test_crlf_and_lf_measure_the_same(tmp_path, rules):
    a, b = tmp_path / "a", tmp_path / "b"
    make_skill(a, newline="\n")
    make_skill(b, newline="\r\n")
    ta = skill_lint._read(a / "Agents" / "good-skill" / "SKILL.md")
    tb = skill_lint._read(b / "Agents" / "good-skill" / "SKILL.md")
    assert ta == tb


# ---------------------------------------------------------------------------
# Name
# ---------------------------------------------------------------------------
def test_name_differs_from_folder(tmp_path, rules):
    make_skill(tmp_path, folder="good_skill", name="good-skill")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["name-matches-folder"]
    assert faults[0].detail == "good-skill"
    assert faults[0].line == 2


@pytest.mark.parametrize("bad", ["Good-Skill", "good_skill", "good--skill", "-good",
                                 "good-", "a" * 65],
                         ids=["upper", "underscore", "double-hyphen", "leading-hyphen",
                              "trailing-hyphen", "too-long"])
def test_name_format(tmp_path, rules, bad):
    make_skill(tmp_path, folder=bad, name=bad)
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["name-format"]


def test_name_of_64_characters_is_allowed(tmp_path, rules):
    make_skill(tmp_path, folder="a" * 64)
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# Description
# ---------------------------------------------------------------------------
def test_description_at_the_spec_limit_passes(tmp_path, rules):
    make_skill(tmp_path, description="d" * rules["description"]["max_chars"])
    assert run(tmp_path, rules)[0] == []


def test_description_over_the_spec_limit(tmp_path, rules):
    make_skill(tmp_path, description="d" * (rules["description"]["max_chars"] + 1))
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["description-length"]
    assert faults[0].detail == "description"
    assert "1025" in faults[0].message


def test_description_and_when_to_use_over_the_listing_cap(tmp_path, rules):
    # Each field alone is fine; together they pass Claude Code's listing cap.
    make_skill(tmp_path, description="d" * 1000, extra_front="when_to_use: " + "w" * 600)
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["description-length"]
    assert faults[0].detail == "description + when_to_use"


def test_folded_description_is_measured_as_parsed(tmp_path, rules):
    # A '>' block folds its lines with spaces: 3 lines of 400 = 1202 characters
    # plus the final newline, over the 1024 limit, though no line is long.
    make_skill(tmp_path, description=">\n  " + "\n  ".join(["x" * 400] * 3))
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["description-length"]


# ---------------------------------------------------------------------------
# Front matter
# ---------------------------------------------------------------------------
def test_no_front_matter(tmp_path, rules):
    skill_dir = make_skill(tmp_path, files={})
    (skill_dir / "SKILL.md").write_text("# No header\n", encoding="utf-8")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["front-matter"]


def test_unclosed_front_matter(tmp_path, rules):
    skill_dir = make_skill(tmp_path, files={})
    (skill_dir / "SKILL.md").write_text("---\nname: good-skill\n# body\n", encoding="utf-8")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["front-matter"]


def test_missing_description(tmp_path, rules):
    make_skill(tmp_path, description=None)
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["required-field"]
    assert faults[0].detail == "description"


@pytest.mark.parametrize("raw,expected", [
    ("plain words  # a comment", "plain words"),
    ('"double: quoted \\u2014 text"', "double: quoted \u2014 text"),
    ("'single ''quoted'' text'", "single 'quoted' text"),
    ("|-\n  line one\n  line two", "line one\nline two"),
    (">\n  folded one\n  folded two\n\n  next", "folded one folded two\nnext\n"),
    ("plain start\n  continued here", "plain start continued here"),
])
def test_front_matter_value_forms(raw, expected):
    fm = skill_lint.parse_front_matter(f"---\nname: n\ndescription: {raw}\n---\nbody\n")
    assert fm["description"][0] == expected


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("link", [
    "[rules](../../docs/RULES.md)",
    "[rules](../other-skill/SKILL.md)",
    "[rules](/etc/rules.md)",
    "[rules](C:/rules.md)",
    "[rules](<../../docs/RULES.md>)",
    "see [rules] below\n\n[rules]: ../../docs/RULES.md",
    '<a href="../../docs/RULES.md">rules</a>',
    "[rules](references/../../outside.md)",
])
def test_link_outside_the_skill_folder(tmp_path, rules, link):
    # The target exists in the repo, so the fault is leaving the folder, not
    # a missing file: an installed copy carries only the skill folder.
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "RULES.md").write_text("# rules\n", encoding="utf-8")
    make_skill(tmp_path, body=f"\n# Skill\n\n{link}\n")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-inside-skill"]


def test_link_outside_from_a_file_in_a_subfolder(tmp_path, rules):
    make_skill(tmp_path, files={"references/detail.md": "[up](../../escape.md)\n",
                                "images/diagram.png": "png"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-inside-skill"]
    assert faults[0].path == "Agents/good-skill/references/detail.md"


def test_link_inside_the_folder_to_a_missing_file(tmp_path, rules):
    make_skill(tmp_path, body="\n# Skill\n\n[gone](references/missing.md)\n")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-resolves"]
    assert faults[0].line == 8


def test_a_markdown_file_no_link_reaches(tmp_path, rules):
    # Detail moved out of SKILL.md must stay reachable from it, or no agent reads it.
    make_skill(tmp_path, files={"references/detail.md": "# Detail\n",
                                "images/diagram.png": "png",
                                "orphan.md": "# Nobody links me\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["file-reached"]
    assert faults[0].detail == "orphan.md"
    assert faults[0].path == "Agents/good-skill/orphan.md"


def test_a_file_reached_through_another_file_counts(tmp_path, rules):
    make_skill(tmp_path, files={"references/detail.md": "See [more](more.md).\n",
                                "references/more.md": "# More\n",
                                "images/diagram.png": "png"})
    faults, _, _ = run(tmp_path, rules)
    assert faults == []


def test_a_link_only_from_an_unreached_file_does_not_count(tmp_path, rules):
    make_skill(tmp_path, files={"references/detail.md": "# Detail\n",
                                "images/diagram.png": "png",
                                "a.md": "[b](b.md)\n", "b.md": "[a](a.md)\n"})
    faults, _, _ = run(tmp_path, rules)
    assert sorted(f.detail for f in faults if f.rule == "file-reached") == ["a.md", "b.md"]


def test_a_link_in_code_does_not_reach(tmp_path, rules):
    body = "\n# Skill\n\n`[detail](detail.md)`\n"
    make_skill(tmp_path, body=body, files={"detail.md": "# Detail\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["file-reached"]


def test_reach_can_be_switched_off(tmp_path, rules):
    rules["links"]["every_markdown_file_reached"] = False
    make_skill(tmp_path, files={"references/detail.md": "# Detail\n",
                                "images/diagram.png": "png", "orphan.md": "x\n"})
    faults, _, _ = run(tmp_path, rules)
    assert faults == []


# ---------------------------------------------------------------------------
# Size budget
# ---------------------------------------------------------------------------
def test_over_the_line_budget(tmp_path, rules):
    lines = rules["size_budget"]["default"]["max_lines"]
    make_skill(tmp_path, body="\n" + "x\n" * lines)
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["size-budget"]
    assert faults[0].detail == "lines"


def test_over_the_character_budget(tmp_path, rules):
    chars = rules["size_budget"]["default"]["max_chars"]
    make_skill(tmp_path, body="\n" + ("y" * 99 + "\n") * (chars // 100 + 1))
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["size-budget"]
    assert faults[0].detail == "chars"


def test_a_skill_budget_replaces_the_default(tmp_path, rules):
    chars = rules["size_budget"]["default"]["max_chars"]
    make_skill(tmp_path, body="\n" + ("y" * 99 + "\n") * (chars // 100 + 1))
    rules["size_budget"]["per_skill"]["Agents/good-skill"] = {
        "max_lines": 500, "max_chars": chars * 2, "reason": "test"}
    assert run(tmp_path, rules)[0] == []
    rules["size_budget"]["per_skill"]["Agents/good-skill"]["max_chars"] = 100
    assert rule_ids(run(tmp_path, rules)[0]) == ["size-budget"]


def test_a_budget_for_a_skill_that_is_gone(tmp_path, rules):
    make_skill(tmp_path)
    rules["size_budget"]["per_skill"]["Agents/renamed"] = {
        "max_lines": 500, "max_chars": 1000, "reason": "test"}
    assert rule_ids(run(tmp_path, rules)[0]) == ["rules-stale"]


# ---------------------------------------------------------------------------
# Known faults
# ---------------------------------------------------------------------------
def _known(rule, skill, detail):
    return {"rule": rule, "skill": skill, "detail": detail,
            "reason": "test", "removed_by": "test"}


def test_a_known_fault_is_excused(tmp_path, rules):
    make_skill(tmp_path, folder="good_skill", name="good-skill")
    rules["known_faults"] = [_known("name-matches-folder", "Agents/good_skill", "good-skill")]
    faults, known, _ = run(tmp_path, rules)
    assert faults == []
    assert [f.rule for f, _ in known] == ["name-matches-folder"]


def test_a_new_fault_of_a_known_kind_still_fails(tmp_path, rules):
    make_skill(tmp_path, body="\n[a](../../a.md)\n[b](../../b.md)\n")
    rules["known_faults"] = [_known("link-inside-skill", "Agents/good-skill", "../../a.md")]
    faults, known, _ = run(tmp_path, rules)
    assert [f.detail for f in faults] == ["../../b.md"]
    assert [f.detail for f, _ in known] == ["../../a.md"]


def test_a_known_fault_in_another_skill_does_not_excuse(tmp_path, rules):
    make_skill(tmp_path, body="\n[a](../../a.md)\n")
    rules["known_faults"] = [_known("link-inside-skill", "Agents/elsewhere", "../../a.md")]
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-inside-skill", "rules-stale"]


def test_a_known_fault_that_is_gone_fails(tmp_path, rules):
    make_skill(tmp_path)
    rules["known_faults"] = [_known("name-matches-folder", "Agents/good-skill", "old-name")]
    assert rule_ids(run(tmp_path, rules)[0]) == ["rules-stale"]


def test_a_known_fault_needs_a_reason(tmp_path, rules):
    make_skill(tmp_path)
    entry = _known("name-matches-folder", "Agents/good-skill", "x")
    entry["reason"] = ""
    rules["known_faults"] = [entry]
    with pytest.raises(skill_lint.RulesError):
        run(tmp_path, rules)


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------
def test_too_few_skills_fails(tmp_path, rules):
    make_skill(tmp_path)
    rules["scan"]["min_skills"] = 2
    assert rule_ids(run(tmp_path, rules)[0]) == ["skills-found"]


def test_excluded_folders_are_not_scanned(tmp_path, rules):
    make_skill(tmp_path)
    bad = tmp_path / "quarantine" / "old" / "SKILL.md"
    bad.parent.mkdir(parents=True)
    bad.write_text("no front matter\n", encoding="utf-8")
    faults, _, n = run(tmp_path, rules)
    assert faults == [] and n == 1


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def test_exit_codes(tmp_path, rules, capsys):
    make_skill(tmp_path)
    rules_file = tmp_path / "rules.json"
    rules_file.write_text(json.dumps(rules), encoding="utf-8")
    assert skill_lint.main(["--root", str(tmp_path), "--rules", str(rules_file)]) == 0

    make_skill(tmp_path, folder="bad_one", name="bad-one")
    assert skill_lint.main(["--root", str(tmp_path), "--rules", str(rules_file)]) == 1
    assert "[name-matches-folder]" in capsys.readouterr().out

    del rules["links"]
    rules_file.write_text(json.dumps(rules), encoding="utf-8")
    assert skill_lint.main(["--root", str(tmp_path), "--rules", str(rules_file)]) == 2


# ---------------------------------------------------------------------------
# This repo
# ---------------------------------------------------------------------------
def test_repo_skills_pass_today():
    faults, known, n = skill_lint.lint(REPO, REAL_RULES)
    assert faults == [], "\n".join(f"{f.path}:{f.line} [{f.rule}] {f.message}" for f in faults)
    assert n == 2
    # Every listed known fault is still there (else it would be rules-stale).
    assert len(known) == len(REAL_RULES["known_faults"])


def test_repo_known_faults_are_real_faults():
    """Without its known-faults list the repo fails, on exactly that one."""
    rules = copy.deepcopy(REAL_RULES)
    rules["known_faults"] = []
    faults, _, _ = skill_lint.lint(REPO, rules)
    got = sorted((f.rule, f.skill, f.detail) for f in faults)
    assert got == [
        ("name-matches-folder", "Agents/td_network_analysis", "td-network-analysis"),
    ]


def test_the_howto_skill_links_nothing_outside_its_folder():
    """Fixed 2026-12-19 (the always-on rules path is plain text now): the fault
    is gone and is no longer excused, so it cannot come back unnoticed."""
    rules = copy.deepcopy(REAL_RULES)
    rules["known_faults"] = []
    faults, _, _ = skill_lint.lint(REPO, rules)
    assert [f for f in faults if f.rule == "link-inside-skill"] == []
    assert not [k for k in REAL_RULES["known_faults"] if k["rule"] == "link-inside-skill"]


def test_the_howto_skill_reaches_every_file_it_holds():
    skill = REPO / "Agents" / "td-builder-howto"
    files = sorted(p.relative_to(skill).as_posix() for p in skill.rglob("*.md"))
    assert len(files) >= 2, "the worked detail moved out of SKILL.md is gone"
    faults, _, _ = skill_lint.lint(REPO, REAL_RULES)
    assert [f for f in faults if f.skill == "Agents/td-builder-howto"] == []


def test_the_howto_skill_links_land_on_a_heading():
    """The lint checks a link's file; this checks its #section too, for the
    links into the files beside SKILL.md (GitHub's heading slugs)."""
    import re
    skill = REPO / "Agents" / "td-builder-howto"
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(([a-z0-9_-]+\.md)#([^)]+)\)", text)
    assert links, "SKILL.md links no section of a file beside it"
    for rel, frag in links:
        heads = re.findall(r"^#{1,6} (.+?)\s*$", (skill / rel).read_text(encoding="utf-8"), re.M)
        slugs = {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}
        assert frag in slugs, f"{rel}#{frag}: no such heading (have {sorted(slugs)})"
