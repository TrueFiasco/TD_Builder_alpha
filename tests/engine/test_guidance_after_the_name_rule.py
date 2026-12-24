"""The guidance says what TouchDesigner does with a name in a parameter (ticket 234).

Ticket 219 read the rule on 2025.33550: a name is looked up in the network the operator
stands in, ``../`` goes one network up from there and ``./`` is the operator itself
(``MCP/engine/core/op_paths.py``). Three texts still said otherwise: the designer expert's
"never use ``./``", and two lists in the expertise that give ``op('./child/name')`` as the
general form for a child. Each example here is resolved by ``op_paths.finds``.

The rule stands in three places that different readers get: the how-to skill (the agent),
``td_parameters.yaml`` (every expert that lists it) and the designer expert's ``build.md``.
A pointer from one to another would not reach a reader who gets only one of them, so the
three stay, and the test below holds them to the same three facts.

The ``data_viz`` pattern wired a SOP into an empty Geometry COMP, which draws nothing
(ticket 212 warns about it). It is read here into a design by a fixed rule and goes
through td_validate and td_build_project without that warning.
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import re
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import bootstrap  # noqa: E402

bootstrap.setup()
from core import op_paths  # noqa: E402

EXPERTISE = _REPO_ROOT / "Agents" / "expertise"
BUILD_MD = _REPO_ROOT / "Agents" / "experts" / "td_designer" / "build.md"
SKILL_MD = _REPO_ROOT / "Agents" / "td-builder-howto" / "SKILL.md"

# An operator x in a container c at the top level, and the operators the texts point at
X = ("project1", "c", "x")


def _yaml(name):
    return yaml.safe_load((EXPERTISE / name).read_text(encoding="utf-8"))


def _path_syntax() -> str:
    text = BUILD_MD.read_text(encoding="utf-8")
    start = text.index("### Path Syntax")
    return text[start:text.index("---", start)]


# ---------------------------------------------------------------------------
# The three guidance lines
# ---------------------------------------------------------------------------

def test_the_designer_expert_says_where_dot_slash_leads():
    lines = _path_syntax()
    assert "NO `./` prefix" not in lines            # it said: never use './'
    assert '`"./instdata"` is a child of the component that holds the parameter' in lines
    assert '`"container/op"`, not `"./container/op"`' in lines
    geo1 = ("project1", "geo1")
    assert op_paths.finds(geo1, "./instdata") == geo1 + ("instdata",)
    assert op_paths.finds(geo1, "container/op") == ("project1", "container", "op")
    assert op_paths.finds(geo1, "./container/op") == geo1 + ("container", "op")


# What each relative form of td_python.yaml finds, written from the operator X
PYTHON_FORMS = {
    "op('name')": ("Sibling (same container)", ("project1", "c", "name")),
    "op('../name')": ("Parent's sibling", ("project1", "name")),
    "op('../../name')": ("Grandparent's sibling", ("name",)),
    "op('comp1/name')": ("Child of a sibling component", ("project1", "c", "comp1", "name")),
    "op('./name')": ("Inside the operator itself (written from a component)",
                     X + ("name",)),
    "op('../sibling/child')": ("Cousin (sibling's child)", ("project1", "sibling", "child")),
}


def test_the_python_paths_say_what_each_form_finds():
    listed = {p["pattern"]: p["scope"] for p in
              _yaml("td_python.yaml")["referencing"]["relative_paths"]}
    assert listed == {form: scope for form, (scope, _) in PYTHON_FORMS.items()}
    for form, (_, target) in PYTHON_FORMS.items():
        text = re.fullmatch(r"op\('(.*)'\)", form).group(1)
        assert op_paths.finds(X, text) == target, form


def test_the_scripting_pattern_gives_a_child_by_the_rule():
    patterns = _yaml("td_design_patterns_scripting.yaml")
    found = [p for p in _walk(patterns) if isinstance(p, dict) and "path_types" in p]
    assert len(found) == 1
    syntax = {t["type"]: t["syntax"] for t in found[0]["path_types"]}
    assert "relative child" not in syntax            # it gave op('./child/name') for one
    assert syntax["child of a component beside"] == "op('comp1/name')"
    assert syntax["inside the operator itself (from a component)"] == "op('./name')"
    assert op_paths.finds(X, "comp1/name") == ("project1", "c", "comp1", "name")


def _walk(node):
    yield node
    if isinstance(node, dict):
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


# ---------------------------------------------------------------------------
# Three places, one rule
# ---------------------------------------------------------------------------

# Each place says: a sibling is its bare name; '../name' does not find it; './' is the
# operator itself. The words of each, as they stand.
SAME_RULE = {
    SKILL_MD: ["In a parameter a sibling is its bare name (`cloudSurf`)",
               "`../cloudSurf` climbs out of the op's network and finds nothing",
               "`./name` in a parameter is a child of that operator"],
    EXPERTISE / "td_parameters.yaml": ["'mat1' finds the mat1 beside the operator, not '../mat1'",
                                       "'./' the operator itself"],
    BUILD_MD: ['An operator beside this one is its bare name (`"mat1"`), never `"../mat1"`, '
               'which finds nothing',
               '`./` is the operator itself'],
}


@pytest.mark.parametrize("place", list(SAME_RULE), ids=lambda p: p.name)
def test_the_three_places_say_the_same_rule(place):
    text = " ".join(place.read_text(encoding="utf-8").split())
    for words in SAME_RULE[place]:
        assert " ".join(words.split()) in text, (place.name, words)


def test_what_the_three_places_say_is_the_rule():
    geo1, mat1 = ("project1", "geo1"), ("project1", "mat1")
    assert op_paths.finds(geo1, "mat1") == mat1
    assert op_paths.finds(geo1, "../mat1") != mat1
    assert op_paths.finds(geo1, "./name") == geo1 + ("name",)


# ---------------------------------------------------------------------------
# The data_viz pattern, as a design, through both tools
# ---------------------------------------------------------------------------

def _pattern_design(pattern: dict) -> dict:
    """The design a pattern describes: its ``hierarchy`` (``children`` inside a
    component, ``flags`` as given), each of its ``parameters`` on the operator of that
    type, and each ``connections`` entry of type ``wire``."""
    params_of = {}
    for p in pattern.get("parameters", []):
        params_of.setdefault(p["operator"], {})[p["param"]] = p["value"]

    def node(entry):
        out = {"name": entry["name"], "type": entry["type"]}
        if entry["type"] in params_of:
            out["parameters"] = dict(params_of[entry["type"]])
        if entry.get("flags"):
            out["flags"] = dict(entry["flags"])
        if entry.get("children"):
            out["children"] = [node(c) for c in entry["children"]]
        return out

    design = {"operators": [node(e) for e in pattern["hierarchy"]]}
    wires = [{"from": c["from"], "to": c["to"]} for c in pattern.get("connections") or []
             if c.get("type") == "wire"]
    if wires:
        design["connections"] = wires
    return design


def _data_viz() -> dict:
    return _pattern_design(_yaml("td_design_patterns_systems.yaml")["design_patterns"]["data_viz"])


def test_the_data_viz_pattern_draws_its_shape_inside_the_geometry_comp():
    design = _data_viz()
    geo1, = [n for n in design["operators"] if n["name"] == "geo1"]
    shape, = geo1["children"]
    assert shape["flags"] == {"render": True, "display": True}
    assert shape["parameters"]["chop"] == "../datToChop1"
    assert op_paths.finds(("project1", "geo1", "chopToSop1"), "../datToChop1") == (
        "project1", "datToChop1")
    assert "connections" not in design          # every link is a parameter, none a wire


@contextlib.contextmanager
def _no_collapse():
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _said_about_drawing_or_names(messages):
    return [m for m in messages if "will draw nothing" in m or "finds no operator" in m
            or "leaves the component" in m]


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_the_data_viz_pattern_validates_and_builds_without_that_warning(server, tmp_path, mode):
    design = dict(_data_viz(), meta={"mode": mode})
    verdict = json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)
    assert verdict["valid"] is True, verdict
    assert _said_about_drawing_or_names([w["message"] for w in verdict["warnings"]]) == []
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "dv", "output_dir": str(tmp_path), "mode": mode,
            "network_design": copy.deepcopy(design)}))[0].text)
    assert answer["status"] == "SUCCESS", answer
    assert _said_about_drawing_or_names(answer.get("warnings") or []) == [], answer
