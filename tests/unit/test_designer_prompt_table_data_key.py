"""What the designer's prompt says about a `table_data` key that names no operator is
what the build says (TDMCP comparison ticket 152, last criterion).

The prompt said "If the key doesn't match, the table stays empty". No file is built from
such a design: the build refuses it, and td_validate refuses it with the same sentence
(ticket 88). That both tools give the sentence is held, with the KB, by
`tests/engine/test_validate_and_build_agree_on_wires.py`
(`test_rows_for_a_name_no_dat_has_are_refused_by_both`). Here the prompt is held to the
sentence, which is written in `MCP/engine/core/design_parts.py`, the module both tools ask.

Nothing is typed twice: the two designs are the prompt's own CORRECT and WRONG examples,
read out of its JSON block, and the sentence is what `settle` gives for the WRONG one.

Hermetic: files and the engine's reader of a design; no KB, no TouchDesigner.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "MCP"), str(REPO / "MCP" / "engine")):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import design_parts  # noqa: E402

PROMPT = REPO / "Agents" / "experts" / "td_designer" / "build.md"

OLD = ("**Why this matters**: The builder uses `table_data` keys to look up which operator "
       "to populate. If the key doesn't match, the table stays empty.")


def key_rule(text: str) -> str:
    """The prompt's rule on the keys of `table_data`: from its "RULE 2" to its "RULE 3"."""
    found = re.search(r"^\*\*RULE 2\b.*?(?=^\*\*RULE 3\b)", text, re.S | re.M)
    assert found, "the designer's prompt has no RULE 2 before a RULE 3 in its table section"
    assert "table_data" in found.group(0), "RULE 2 is no longer the rule on `table_data` keys"
    return found.group(0)


def examples(rule: str) -> tuple[dict, dict]:
    """(the design the rule calls CORRECT, the one it calls WRONG), from its JSON block.
    The block is JSON with `//` remarks; none of its strings holds two slashes."""
    block = re.search(r"```json\n(.*?)\n```", rule, re.S)
    assert block, "the rule on `table_data` keys has no JSON block"
    halves = re.split(r"^// WRONG[^\n]*$", block.group(1), maxsplit=1, flags=re.M)
    assert len(halves) == 2 and "// CORRECT" in halves[0], (
        "the block no longer has a CORRECT and then a WRONG design")
    right, wrong = halves

    def design(part: str) -> dict:
        return json.loads(re.sub(r"//[^\n]*", "", part))

    return design(right), design(wrong)


def refused_with(design: dict) -> list[str]:
    """What no build writes of `design`, as td_validate and the build say it."""
    return list(design_parts.settle(copy.deepcopy(design)).problems)


def says_the_table_is_built_empty(text: str) -> bool:
    return bool(re.search(r"\btable (?:stays|is left|is built|will be|ends up) empty\b", text, re.I))


def _rule() -> str:
    return key_rule(PROMPT.read_text(encoding="utf-8"))


def test_the_two_examples_are_what_the_rule_says_they_are():
    right, wrong = examples(_rule())
    for design in (right, wrong):
        assert len(design["operators"]) == 1 and len(design["table_data"]) == 1
    assert set(right["table_data"]) == {right["operators"][0]["name"]}
    assert set(wrong["table_data"]).isdisjoint({wrong["operators"][0]["name"]})


def test_the_correct_example_is_not_refused():
    right, _ = examples(_rule())
    assert refused_with(right) == []


def test_the_wrong_example_is_refused_with_one_sentence():
    _, wrong = examples(_rule())
    said = refused_with(wrong)
    (key,) = wrong["table_data"]
    assert len(said) == 1 and f"'{key}'" in said[0], said


def test_the_prompt_quotes_the_refusal_of_its_own_wrong_example():
    rule = _rule()
    _, wrong = examples(rule)
    (sentence,) = refused_with(wrong)
    assert sentence in rule, (
        "the designer's prompt does not quote what the build says of its WRONG example:\n"
        + sentence)


def test_the_remark_in_the_wrong_example_uses_the_refusals_words():
    rule = _rule()
    _, wrong = examples(rule)
    (key,) = wrong["table_data"]
    (sentence,) = refused_with(wrong)
    remark = re.search(rf'^\s*"{re.escape(key)}":.*//\s*REFUSED: (.+?)\s*$', rule, re.M)
    assert remark, "the WRONG key carries no `// REFUSED: ...` remark"
    assert remark.group(1) in sentence, (remark.group(1), sentence)


def test_the_prompt_names_both_tools_beside_the_sentence():
    # Both give it: tests/engine/test_validate_and_build_agree_on_wires.py holds that.
    rule = _rule()
    why = rule[rule.index("**Why this matters**"):]
    assert "`td_validate`" in why and "`td_build_project`" in why


def test_the_check_reads_the_old_sentence():
    assert says_the_table_is_built_empty(OLD)


def test_the_prompt_no_longer_says_the_table_is_built_empty():
    text = PROMPT.read_text(encoding="utf-8")
    assert OLD not in text
    assert not says_the_table_is_built_empty(key_rule(text))
