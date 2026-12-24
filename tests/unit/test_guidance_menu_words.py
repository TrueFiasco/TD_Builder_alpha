"""The guidance gives a menu parameter's value as a word of that menu (ticket 223).

``td_design_patterns_scripting.yaml`` taught whole numbers for the DAT to CHOP ("INTEGER
REQUIRED ... TD expects integers"), against the first rule every session gets, and the Math
CHOP's section taught ``chanop=7`` as "normalize": the menu has no such entry, and its
number 7 is ``max``. Neither td_validate nor the build objects to such a value yet (tickets
106 and 107), so the text alone decides what reaches the file.

Two checks. The first reads the text, for the few parameters whose name means one menu
wherever our texts use it; it needs no KB. The second reads every value that a YAML file or
a code block gives an operator, and asks the KB's menu lists.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

REPO = Path(__file__).resolve().parents[2]
AGENTS = REPO / "Agents"

# parameter -> (the operator the texts mean by it, the words of its menu)
MENUS = {
    "firstrow": ("DAT to CHOP", ("ignored", "names", "values")),
    "firstcolumn": ("DAT to CHOP", ("ignored", "names", "values")),
    "chanop": ("Math CHOP", ("off", "add", "sub", "mul", "div", "avg", "min", "max", "len")),
    "dataformat": ("CHOP to TOP", ("r", "rg", "rgb", "rgba", "a", "legacy")),
    "operand": ("Composite TOP", (
        "add", "atop", "average", "brightest", "burncolor", "burnlinear", "chromadifference",
        "color", "darkercolor", "difference", "dimmest", "divide", "dodge", "exclude", "freeze",
        "glow", "hardlight", "hardmix", "heat", "hue", "inside", "insideluminance", "inverse",
        "lightercolor", "luminancedifference", "maximum", "minimum", "multiply", "negate",
        "outside", "outsideluminance", "over", "overlay", "pinlight", "reflect", "screen",
        "softlight", "linearlight", "stencilluminance", "subtract", "subtractive", "under",
        "vividlight", "xor", "yfilm", "zfilm")),
}
GIVEN = re.compile(r"\b(%s)[\"'`]?\s*[:=]+\s*[\"'`]?(-?\w+)" % "|".join(MENUS))
# "output" is a word of plain English as well, so only a number after it counts.
OUTPUT_NUMBER = re.compile(r"\boutput[\"'`]?\s*[:=]+\s*[\"'`]?(-?\d+)\b")
TEACHES_NUMBERS = re.compile(r"\bformat:\s*integer\b|\bINTEGER (REQUIRED|values?)\b"
                             r"|expects integers", re.I)
# Quoted as menu words, and no menu that our texts speak of has them.
NO_WORDS = re.compile(r"[\"'`](ignore|mono|chanperval)[\"'`]|\bchanperval\b")
# A row of a table of mistakes: | `"firstrow": 1` | `"firstrow": "names"` |
MISTAKE_ROW = re.compile(r"^\|\s*`\"\w+\": \d+`\s*\|")


def _guidance_files():
    """Every file an agent can be given: expertise YAML, expert prompts, skills."""
    return sorted(list((AGENTS / "expertise").glob("*.yaml")) + list(AGENTS.rglob("*.md")))


def _name(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def text_faults(text: str) -> list[str]:
    """The lines that give one of ``MENUS`` something other than a word of its menu."""
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        line = MISTAKE_ROW.sub("|", line)
        for param, value in GIVEN.findall(line):
            if value not in MENUS[param][1]:
                bad.append(f"line {n}: {param} {value!r} is no word of the {MENUS[param][0]}'s menu")
        bad += [f"line {n}: output {v} is a number" for v in OUTPUT_NUMBER.findall(line)]
        if TEACHES_NUMBERS.search(line):
            bad.append(f"line {n}: teaches numbers for a menu: {line.strip()[:80]}")
        bad += [f"line {n}: no menu has this word: {m.group(0)}" for m in NO_WORDS.finditer(line)]
    return bad


@pytest.mark.parametrize("old", [
    '        param: "firstrow"\n        note: "INTEGER REQUIRED: 0=ignore, 1=names, 2=values"\n',
    "        firstrow: 1\n",
    "        params: \"firstrow: values, firstcolumn: 2\"\n",
    "        ├── output: 1 (chanperrow/cpr)\n",
    "      CRITICAL_NOTE: \"Use INTEGER values, not strings! output=1 not output='cpr'\"\n",
    "      format: integer  # BUG-013: Integer values for match\n",
    '      normalize_values: "chanop=7 (normalize)"\n',
    '| Row 0 | Garbage to skip | `firstrow: "ignore"` |\n',
    '- [ ] All `dataformat` values are strings ("rgb", "rgba", "mono", etc.)\n',
    '          3: {name: "chanperval", meaning: "Channel Per Single Value"}\n',
    '| `"operand": 0` | `"operand": 31` |\n',
])
def test_the_text_check_catches_the_old_lines(old):
    assert text_faults(old) != []


def test_the_text_check_passes_words_and_the_table_of_mistakes():
    good = ('| `"firstrow": 1` | `"firstrow": "names"` |\n'
            "        firstrow: ignored\n        output: chanpercol\n"
            "fix: \"Set firstrow='names' if the first row holds channel names\"\n"
            'example: \'"chop": "null1", "dataformat": "rgb"\'\n'
            "output: \"Frequency bins with magnitude\"\n    format: string\n")
    assert text_faults(good) == []


def test_every_yaml_file_of_the_guidance_can_be_read():
    """An unquoted ``: `` in a sentence of td_network_building.yaml made the whole file
    unreadable. The builder reads its conversion operators there, fell back to its own list
    and only logged it."""
    files = sorted(AGENTS.rglob("*.yaml"))
    bad = []
    for path in files:
        try:
            yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            bad.append(f"{_name(path)}: {e}")
    assert len(files) > 20 and bad == [], "\n  ".join(["no YAML:", *bad])


@pytest.mark.parametrize("path", _guidance_files(), ids=_name)
def test_the_guidance_gives_menu_words(path):
    bad = text_faults(path.read_text(encoding="utf-8"))
    assert bad == [], f"{_name(path)}:\n  " + "\n  ".join(bad)


# --- the values given to an operator, held against the KB ----------------------

def values_given(node, where="$"):
    """(place, operator, family or None, parameter, value) for every value that a mapping
    gives an operator: ``{operator, param, value}``, a node with ``parameters``, and an
    operator's ``<name>_parameter`` with the ``values`` it can have."""
    if isinstance(node, list):
        for i, item in enumerate(node):
            yield from values_given(item, f"{where}[{i}]")
        return
    if not isinstance(node, dict):
        return
    if {"operator", "param", "value"} <= set(node):
        yield where, node["operator"], None, node["param"], node["value"]
    kind = node.get("type") or node.get("canonical_type")
    for key in ("parameters", "params"):
        if isinstance(kind, str) and isinstance(node.get(key), dict):
            for param, value in node[key].items():
                yield f"{where}.{key}", kind, node.get("family"), param, value
    for key, spec in node.items():
        if node.get("canonical_type") and str(key).endswith("_parameter") \
                and isinstance(spec, dict) and spec.get("values"):
            words = list(spec["values"])
            for use in (spec.get("common_uses") or {}).values():
                words += use if isinstance(use, list) else [use]
            for word in words:
                yield (f"{where}.{key}", node["canonical_type"], None,
                       key[:-len("_parameter")], word)
        yield from values_given(spec, f"{where}.{key}")


def _documents():
    """(file, line, data) for each YAML file and each code block that is YAML or JSON."""
    for path in _guidance_files():
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".yaml":
            yield _name(path), 1, yaml.safe_load(text)
            continue
        for block in re.finditer(r"```(\w*)\n(.*?)```", text, re.S):
            try:
                data = yaml.safe_load(block.group(2))
            except yaml.YAMLError:
                continue        # Python, a shader, or JSON with remarks: the text check reads it
            yield _name(path), text[:block.start()].count("\n") + 1, data


@pytest.fixture(scope="module")
def kb_menus():
    """find(operator, family, parameter) -> the menu's words, or None: not a menu the KB has."""
    path = REPO / "KB" / "operators.json"
    if not path.exists():
        pytest.skip("KB/operators.json is not in this checkout")
    by_name = {}
    for op in json.loads(path.read_text(encoding="utf-8"))["operators"]:
        family = op.get("family") or ""
        token = (op.get("build_token") or "").lower()       # "CHOP:datto"
        names = [op.get("name") or "", token, token.partition(":")[2] + family]
        for name in names:
            by_name.setdefault(name.replace(" ", "").lower(), op)

    def find(operator, family, param):
        name = str(operator).replace(" ", "").lower()
        op = by_name.get(name) or by_name.get(f"{name}{str(family or '').lower()}")
        for record in (op or {}).get("parameters") or []:
            if record["code"].lower() == str(param).lower():
                return record.get("menuNames")
        return None
    return find


def menu_faults(data, find) -> tuple[list[str], int]:
    """(the values that are no word of their menu, how many menu values were read)."""
    bad, read = [], 0
    for where, operator, family, param, value in values_given(data):
        words = find(operator, family, param)
        if not words or (isinstance(value, dict) and not isinstance(value.get("value"), str)):
            continue
        read += 1
        value = value["value"] if isinstance(value, dict) else value
        if value not in words:
            bad.append(f"{where}: {operator} {param} {value!r}, the menu has {', '.join(words[:12])}")
    return bad, read


@pytest.mark.requires_kb
def test_the_words_above_are_the_kbs(kb_menus):
    for param, (operator, words) in MENUS.items():
        assert tuple(kb_menus(operator, None, param)) == words, param
    assert kb_menus("dattoCHOP", None, "output") == kb_menus("datto", "CHOP", "output") \
        == ["single", "chanperrow", "chanpercol", "chanpervalue"]


@pytest.mark.requires_kb
def test_the_value_check_catches_a_number_a_label_and_a_made_up_word(kb_menus):
    data = {"math_chop": {"canonical_type": "CHOP:math", "chanop_parameter": {
                "values": {7: {"name": "normalize"}, "max": "Largest"}}},
            "parameters": [{"operator": "dattoCHOP", "param": "output", "value": 2},
                           {"operator": "analyzeCHOP", "param": "function", "value": "rms"}],
            "operators": [{"name": "n", "type": "noise", "family": "TOP",
                           "parameters": {"type": "perlin", "period": 4}}]}
    bad, read = menu_faults(data, kb_menus)
    assert read == 5 and len(bad) == 4, bad


@pytest.mark.requires_kb
def test_every_menu_value_given_to_an_operator_is_a_word_of_its_menu(kb_menus):
    bad, read = [], 0
    for name, line, data in _documents():
        faults, n = menu_faults(data, kb_menus)
        bad += [f"{name}:{line} {fault}" for fault in faults]
        read += n
    assert read >= 100, f"the check read only {read} menu values: it has gone quiet"
    assert bad == [], "\n  ".join(["not what the menu takes:", *bad])
