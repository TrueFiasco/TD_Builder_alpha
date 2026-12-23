"""Skill lint (scripts/skill_lint.py, tickets 21 and 114).

Each test builds a small repo in a temporary folder, writes one skill into it
and runs the lint with the real rules file, so the limits under test are the
limits CI applies. One good skill passes; one bad skill per rule fails with
that rule's id. The rules for a skill that is a folder (ticket 114: budgets per
file, linked from SKILL.md itself, anchors, the map, tables of contents,
repeated lines) have a section each. The last tests run the lint on this repo:
it passes with nothing excused.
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

## Which file to read

| The task involves | Read | It holds |
|---|---|---|
| Testing the lint | [the reference](references/detail.md) | The detail |
| Drawing the layout | [the diagram](images/diagram.png) | A picture |

Read [its section](references/detail.md#part) before you start. See also
[the docs](https://example.com/docs), [this part](#use) and ![a picture](images/diagram.png).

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


# The good skill's one file beside SKILL.md; GOOD_BODY links its "## Part".
DETAIL = "# Detail\n\n## Part\n\nThe detail.\n"


def map_body(*files: str, extra: str = "") -> str:
    """A SKILL.md body whose map gives each file one row."""
    rows = "".join(f"| Task {i} | [{f}]({f}) | Its subject |\n" for i, f in enumerate(files, 1))
    return ("\n# Skill\n\n## Which file to read\n\n| The task involves | Read | It holds |\n"
            "|---|---|---|\n" + rows + "\n## Rules\n\n" + extra)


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
    default_files = ({"references/detail.md": DETAIL, "images/diagram.png": "png"}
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
    make_skill(tmp_path, files={"references/detail.md": DETAIL + "[up](../../escape.md)\n",
                                "images/diagram.png": "png"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-inside-skill"]
    assert faults[0].path == "Agents/good-skill/references/detail.md"


def test_link_inside_the_folder_to_a_missing_file(tmp_path, rules):
    make_skill(tmp_path, body="\n# Skill\n\n[gone](references/missing.md)\n")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-resolves"]
    assert faults[0].line == 8


def test_a_file_not_linked_from_skill_md(tmp_path, rules):
    # Detail moved out of SKILL.md must be linked from it, or no agent reads it.
    make_skill(tmp_path, files={"references/detail.md": DETAIL, "images/diagram.png": "png",
                                "orphan.md": "# Nobody links me\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["linked-from-skill", "map"]
    linked = next(f for f in faults if f.rule == "linked-from-skill")
    assert linked.detail == "orphan.md"
    assert linked.path == "Agents/good-skill/orphan.md"
    assert next(f for f in faults if f.rule == "map").detail == "no row: orphan.md"


def test_a_file_linked_only_through_another_file_fails(tmp_path, rules):
    # Until ticket 114 a file reached through another file counted; now the
    # link must be in SKILL.md itself (one level deep).
    make_skill(tmp_path, files={"references/detail.md": DETAIL + "See [more](more.md).\n",
                                "references/more.md": "# More\n",
                                "images/diagram.png": "png"})
    faults, _, _ = run(tmp_path, rules)
    linked = [f.detail for f in faults if f.rule == "linked-from-skill"]
    assert linked == ["references/more.md"]


def test_files_that_link_only_each_other_fail(tmp_path, rules):
    make_skill(tmp_path, files={"references/detail.md": DETAIL, "images/diagram.png": "png",
                                "a.md": "[b](b.md)\n", "b.md": "[a](a.md)\n"})
    faults, _, _ = run(tmp_path, rules)
    assert sorted(f.detail for f in faults if f.rule == "linked-from-skill") == ["a.md", "b.md"]


def test_a_link_in_code_does_not_count(tmp_path, rules):
    body = map_body(extra="`[detail](detail.md)`\n")
    make_skill(tmp_path, body=body, files={"detail.md": "# Detail\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["linked-from-skill", "map"]


def test_linked_from_skill_md_can_be_switched_off(tmp_path, rules):
    rules["folder"]["linked_from_skill_file"]["enabled"] = False
    rules["folder"]["map"]["enabled"] = False
    make_skill(tmp_path, files={"references/detail.md": DETAIL,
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
# Ticket 114: budgets for the default and for every file beside SKILL.md
# ---------------------------------------------------------------------------
def test_default_budget_is_16000_characters(tmp_path, rules):
    # 20,000 until ticket 114; the measured 3.5 characters a token makes it 16,000.
    assert rules["size_budget"]["default"]["max_chars"] == 16000
    make_skill(tmp_path, body="\n" + "y" * 16100 + "\n")
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["size-budget"]
    assert faults[0].detail == "chars"


def _detail_of(n_chars: int) -> str:
    head = "# Detail\n\n## Part\n\n"
    return head + "z" * (n_chars - len(head) - 1) + "\n"


def test_a_file_beside_skill_md_at_its_budget_passes(tmp_path, rules):
    budget = rules["size_budget"]["other_markdown_files"]["max_chars"]
    make_skill(tmp_path, files={"references/detail.md": _detail_of(budget),
                                "images/diagram.png": "png"})
    assert run(tmp_path, rules)[0] == []


def test_a_file_beside_skill_md_over_its_budget(tmp_path, rules):
    budget = rules["size_budget"]["other_markdown_files"]["max_chars"]
    assert budget == 16000
    make_skill(tmp_path, files={"references/detail.md": _detail_of(budget + 1),
                                "images/diagram.png": "png"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["file-budget"]
    assert faults[0].detail == "references/detail.md"
    assert "16001" in faults[0].message


def test_the_file_budget_can_be_switched_off(tmp_path, rules):
    rules["size_budget"]["other_markdown_files"]["enabled"] = False
    make_skill(tmp_path, files={"references/detail.md": _detail_of(20000),
                                "images/diagram.png": "png"})
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# Ticket 114: a link's #section names a heading
# ---------------------------------------------------------------------------
LIVE = "# Working live\n\n## Saving often\n\nText.\n\n## Saving often\n\nAgain.\n"


def test_a_link_to_a_heading_that_is_not_there(tmp_path, rules):
    body = map_body("live.md", extra="See [saving](live.md#no-such-heading).\n")
    make_skill(tmp_path, body=body, files={"live.md": LIVE})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-anchor"]
    assert faults[0].detail == "live.md#no-such-heading"
    assert "saving-often" in faults[0].message


@pytest.mark.parametrize("link", [
    "[saving](live.md#saving-often)",
    "[the second](live.md#saving-often-1)",     # a repeated heading gets -1
    "[rules](#rules)",                          # within the same file
    "[top](live.md#working-live)",
])
def test_links_to_headings_that_are_there(tmp_path, rules, link):
    make_skill(tmp_path, body=map_body("live.md", extra=link + "\n"), files={"live.md": LIVE})
    assert run(tmp_path, rules)[0] == []


def test_an_anchor_within_the_same_file_that_is_not_there(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md", extra="[gone](#gone)\n"),
               files={"live.md": LIVE})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-anchor"]


def test_an_anchor_in_a_file_beside_skill_md_is_checked(tmp_path, rules):
    files = {"live.md": LIVE + "\nSee [the GLSL check](glsl.md#the-check).\n",
             "glsl.md": "# GLSL\n\n## Compile check\n"}
    make_skill(tmp_path, body=map_body("live.md", "glsl.md"), files=files)
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-anchor"]
    assert faults[0].path == "Agents/good-skill/live.md"


def test_headings_with_code_and_punctuation_slug_as_on_github():
    assert skill_lint.github_slug("Rule 1 \u2014 exec scope") == "rule-1--exec-scope"
    assert skill_lint.github_slug("`get_glsl_status` (MCP API 1.12.0)") == \
        "get_glsl_status-mcp-api-1120"
    assert skill_lint.github_slug("[Live](live.md) **work**") == "live-work"


def test_anchors_can_be_switched_off(tmp_path, rules):
    rules["links"]["anchors_match_a_heading"] = False
    body = map_body("live.md", extra="[x](live.md#no-such-heading)\n")
    make_skill(tmp_path, body=body, files={"live.md": LIVE})
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# Ticket 114: the map
# ---------------------------------------------------------------------------
def test_a_folder_with_a_map_passes(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md", "glsl.md"),
               files={"live.md": "# Live\n", "glsl.md": "# GLSL\n"})
    assert run(tmp_path, rules)[0] == []


def test_a_file_with_no_row_in_the_map(tmp_path, rules):
    body = map_body("live.md", extra="Also see [glsl](glsl.md).\n")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n", "glsl.md": "# GLSL\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["map"]
    assert faults[0].detail == "no row: glsl.md"
    assert "add one" in faults[0].message


def test_a_file_in_two_rows_of_the_map(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md", "live.md"), files={"live.md": "# Live\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["map"]
    assert faults[0].detail == "rows: live.md"


def test_a_map_row_with_an_empty_first_cell(tmp_path, rules):
    body = map_body("live.md").replace("| Task 1 |", "|  |")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["map"]
    assert faults[0].detail == "empty first cell: live.md"


def test_a_folder_with_no_map(tmp_path, rules):
    make_skill(tmp_path, body="\n# Skill\n\nRead [live](live.md).\n", files={"live.md": "# Live\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["map"]
    assert faults[0].detail == "heading: Which file to read"


def test_a_map_row_whose_file_is_missing_fails_as_link_resolves(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md", "gone.md"), files={"live.md": "# Live\n"})
    assert rule_ids(run(tmp_path, rules)[0]) == ["link-resolves"]


def test_a_table_under_another_heading_is_not_the_map(tmp_path, rules):
    body = map_body("live.md").replace("## Which file to read", "## Files")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n"})
    faults, _, _ = run(tmp_path, rules)
    assert [f.detail for f in faults] == ["heading: Which file to read"]


def test_a_one_file_skill_needs_no_map(tmp_path, rules):
    make_skill(tmp_path, body="\n# Skill\n\nOne file is the whole skill.\n")
    assert run(tmp_path, rules)[0] == []


def test_the_map_can_be_switched_off(tmp_path, rules):
    rules["folder"]["map"]["enabled"] = False
    make_skill(tmp_path, body="\n# Skill\n\nRead [live](live.md).\n", files={"live.md": "# Live\n"})
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# Ticket 114: a table of contents in a long file
# ---------------------------------------------------------------------------
def _long_file(toc: str, sections=("Saving often", "Checking errors"), lines: int = 101) -> str:
    text = "# Live\n\n" + toc
    for s in sections:
        text += f"\n## {s}\n\n"
    filler = lines - len(text.splitlines())
    return text + "".join(f"Line {i}.\n" for i in range(filler))


def test_a_long_file_with_no_table_of_contents(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md"), files={"live.md": _long_file("")})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["table-of-contents"]
    assert faults[0].detail == "live.md"
    assert "Saving often; Checking errors" in faults[0].message


@pytest.mark.parametrize("toc", [
    "- [Saving often](#saving-often)\n- [Checking errors](#checking-errors)\n",
    "Sections: \n\n1. Saving often\n2. Checking errors, after each edit\n",
], ids=["links", "words"])
def test_a_long_file_with_a_table_of_contents(tmp_path, rules, toc):
    make_skill(tmp_path, body=map_body("live.md"), files={"live.md": _long_file(toc)})
    assert run(tmp_path, rules)[0] == []


def test_a_table_of_contents_that_misses_a_section(tmp_path, rules):
    toc = "- [Saving often](#saving-often)\n"
    make_skill(tmp_path, body=map_body("live.md"), files={"live.md": _long_file(toc)})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["table-of-contents"]
    assert "missing: Checking errors" in faults[0].message


def test_a_table_of_contents_below_line_20_does_not_count(tmp_path, rules):
    toc = "".join(f"Intro {i}.\n" for i in range(25)) + "- Saving often\n- Checking errors\n"
    make_skill(tmp_path, body=map_body("live.md"), files={"live.md": _long_file(toc)})
    assert rule_ids(run(tmp_path, rules)[0]) == ["table-of-contents"]


def test_a_file_of_100_lines_needs_no_table_of_contents(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md"), files={"live.md": _long_file("", lines=100)})
    assert run(tmp_path, rules)[0] == []


def test_skill_md_itself_needs_no_table_of_contents(tmp_path, rules):
    body = map_body("live.md", extra="".join(f"Line {i}.\n" for i in range(120)) + "\n## Late\n")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n"})
    assert run(tmp_path, rules)[0] == []


def test_the_table_of_contents_can_be_switched_off(tmp_path, rules):
    rules["folder"]["table_of_contents"]["enabled"] = False
    make_skill(tmp_path, body=map_body("live.md"), files={"live.md": _long_file("")})
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# Ticket 114: one home per fact
# ---------------------------------------------------------------------------
FACT = "A script's parameter writes land on the next frame, so read them back in a separate call."


def test_the_same_long_line_in_two_files(tmp_path, rules):
    assert len(FACT) >= 80
    make_skill(tmp_path, body=map_body("live.md", extra=FACT + "\n"),
               files={"live.md": "# Live\n\n" + FACT + "\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["repeated-line"]
    assert faults[0].detail == FACT
    assert "SKILL.md:" in faults[0].message and "live.md:3" in faults[0].message


def test_a_line_of_79_characters_may_repeat(tmp_path, rules):
    short = FACT[:79]
    make_skill(tmp_path, body=map_body("live.md", extra=short + "\n"),
               files={"live.md": "# Live\n\n" + short + "\n"})
    assert run(tmp_path, rules)[0] == []


def test_a_repeat_in_fenced_code_does_not_count(tmp_path, rules):
    code = "```python\n" + "x = 1  # " + "y" * 80 + "\n```\n"
    make_skill(tmp_path, body=map_body("live.md", extra=code),
               files={"live.md": "# Live\n\n" + code})
    assert run(tmp_path, rules)[0] == []


def test_a_repeat_within_one_file_does_not_count(tmp_path, rules):
    make_skill(tmp_path, body=map_body("live.md"),
               files={"live.md": "# Live\n\n" + FACT + "\n\n" + FACT + "\n"})
    assert run(tmp_path, rules)[0] == []


def test_repeated_lines_can_be_switched_off(tmp_path, rules):
    rules["folder"]["repeated_lines"]["enabled"] = False
    make_skill(tmp_path, body=map_body("live.md", extra=FACT + "\n"),
               files={"live.md": "# Live\n\n" + FACT + "\n"})
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# Ticket 147: every file of the folder, of any kind, and the installer's list
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["notes.txt", "data.json", "helper.py", "shader.glsl",
                                  "more.markdown", "more.mdx", "images/diagram.png"])
def test_a_file_of_any_kind_needs_its_row_in_the_map(tmp_path, rules, name):
    files = {"live.md": "# Live\n", name: "x\n"}
    make_skill(tmp_path / "without", body=map_body("live.md"), files=files)
    faults, _, _ = run(tmp_path / "without", rules)
    assert rule_ids(faults) == ["linked-from-skill", "map"]
    assert {f.detail for f in faults} == {name, f"no row: {name}"}

    make_skill(tmp_path / "with", body=map_body("live.md", name), files=files)
    assert run(tmp_path / "with", rules)[0] == []


def test_a_one_file_skill_with_any_other_file_needs_the_map(tmp_path, rules):
    make_skill(tmp_path, body="\n# Skill\n\nOne file, and some data.\n", files={"data.json": "{}\n"})
    faults, _, _ = run(tmp_path, rules)
    assert sorted(f.detail for f in faults) == ["data.json", "heading: Which file to read"]


def test_the_lint_checks_the_files_the_installer_copies(tmp_path):
    """One list: what the installer leaves out (dotfiles, dot folders, compiled
    Python) the lint leaves out too, and nothing else."""
    skill_dir = make_skill(tmp_path, body=map_body("a.md"), files={
        "a.md": "# A\n", "sub/b.txt": "b\n", ".notes.md": "n\n", ".git/config": "c\n",
        "__pycache__/m.cpython-311.pyc": "", "c.pyc": "", "d.pyo": ""})
    assert skill_lint.skill_files(skill_dir) == ["SKILL.md", "a.md", "sub/b.txt"]
    scripts = str(REPO / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import install_skills
    skills, problems = install_skills.discover_skills(tmp_path)
    assert problems == []
    assert skills[0].files == skill_lint.skill_files(skill_dir)


def test_a_link_to_a_file_the_installer_leaves_out(tmp_path, rules):
    body = map_body("live.md", extra="Notes for us: [here](.notes.md).\n")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n", ".notes.md": "n\n"})
    faults, _, _ = run(tmp_path, rules)
    assert rule_ids(faults) == ["link-resolves"]
    assert faults[0].detail == ".notes.md"
    assert "does not copy" in faults[0].message


def test_a_markdown_file_by_another_name_gets_the_text_rules(tmp_path, rules):
    files = {"big.markdown": "# Big\n\n" + "x" * 16001 + "\n"}
    make_skill(tmp_path, body=map_body("big.markdown"), files=files)
    assert rule_ids(run(tmp_path, rules)[0]) == ["file-budget"]


MAP_IN_A_COMMENT = """
# Skill

<!--
## Which file to read

| The task involves | Read | It holds |
|---|---|---|
| Working live | [live](live.md) | Live work |
-->

## Rules
"""


def test_a_map_inside_an_html_comment_does_not_count(tmp_path, rules):
    """Claude Code strips block-level HTML comments from CLAUDE.md before the
    model reads it; for a skill file it documents neither way. A map in a
    comment is hidden from one reader or the other, so it is no map."""
    make_skill(tmp_path, body=MAP_IN_A_COMMENT, files={"live.md": "# Live\n"})
    faults, _, _ = run(tmp_path, rules)
    assert sorted(f.detail for f in faults) == ["heading: Which file to read", "live.md"]


def test_a_link_in_an_inline_comment_does_not_count(tmp_path, rules):
    body = map_body("live.md", extra="Read <!-- [glsl](glsl.md) --> the rest.\n")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n", "glsl.md": "# GLSL\n"})
    faults, _, _ = run(tmp_path, rules)
    assert sorted(f.detail for f in faults) == ["glsl.md", "no row: glsl.md"]


def test_comment_marks_in_code_open_no_comment(tmp_path, rules):
    """`<!--` in inline code or a fence is text; a comment closed on its line
    hides only itself."""
    body = ("\n# Skill\n\nA comment starts with `<!--` in HTML.\n\n```html\n<!-- in code\n```\n\n"
            "## Which file to read\n\n| The task involves | Read | It holds |\n|---|---|---|\n"
            "| Working live | <!-- x --> [live](live.md) | Live work |\n")
    make_skill(tmp_path, body=body, files={"live.md": "# Live\n"})
    assert run(tmp_path, rules)[0] == []


# ---------------------------------------------------------------------------
# This repo
# ---------------------------------------------------------------------------
def test_repo_skills_pass_with_no_known_faults():
    """Both skills pass and nothing is excused: a fault that came back would fail
    here rather than hide in known_faults."""
    assert REAL_RULES["known_faults"] == []
    faults, known, n = skill_lint.lint(REPO, REAL_RULES)
    assert faults == [], "\n".join(f"{f.path}:{f.line} [{f.rule}] {f.message}" for f in faults)
    assert known == [] and n == 2
    howto = REPO / "Agents" / "td-builder-howto"
    assert len(list(howto.rglob("*.md"))) >= 2, "the worked detail moved out of SKILL.md is gone"


def test_the_network_analysis_skill_needs_no_exception():
    rules = copy.deepcopy(REAL_RULES)
    rules["known_faults"] = []
    faults, _, _ = skill_lint.lint(REPO, rules)
    assert [f for f in faults if f.skill == "Agents/td-network-analysis"] == []
