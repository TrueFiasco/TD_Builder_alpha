"""Ticket 298: td_validate reads the root in front of an operator's ``path`` as td_convert does.

A build never reads ``path``, and its root is ``project1`` whatever ``meta.root_comp`` says. So
``/project1/a`` is an operator of the root in a design that calls its root ``show``, just as
``/show/a`` is: it builds, and td_convert carries it. td_validate knew the design's own name
for the root alone, in two of its stages:

* the reference stage refused the design, "Parent '/project1' does not exist";
* the component-wiring stage did not find the component a wire names, so a connector that the
  component does not have went by without a word, and a wire into it was taken for one from the
  component itself. The first fault hid the second: with that alone repaired, td_validate
  passes a design the build refuses.

Both ask ``core/wires.py`` now (``below_root``, ``in_the_root``), the one rule for the root.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")


def _op(name, kind="TOP:noise", **more):
    return {"name": name, "type": kind, **more}


A, C = _op("a"), _op("c", "TOP:null")
OUT = _op("b", "COMP:base", operators=[_op("n"), _op("out1", "TOP:out")])
BLOOM = {"name": "p1", "palette": "bloom"}

# (the operators, a wire, whether it builds)
DESIGNS = {
    "a wire": ((A, C), ("a", "c"), True),
    "a wire by paths": ((A, C), ("/project1/a", "/project1/c"), True),
    "a component as the source": ((OUT, C), ("b", "c"), True),
    "a connector of a component": ((OUT, C), ("b/out1", "c"), True),
    "a palette component": ((BLOOM, C), ("p1", "c"), True),
    "an out op a palette component lacks": ((BLOOM, C), ("p1/nope", "c"), False),
    "an in op a palette component lacks": ((BLOOM, A), ("a", "p1/nope"), False),
    "an external .tox": ((_op("x", "COMP:base", external_tox="fx.tox"), C), ("x/out1", "c"), None),
    "an operator called project1": ((_op("project1"), A, C), ("a", "c"), True),
}


def _design(case, root, **meta):
    """The design ``case`` with every operator given a ``path`` under ``root``, or none."""
    operators, (src, dst), _ = DESIGNS[case]
    operators = copy.deepcopy(list(operators))
    for op in operators if root else ():
        op["path"] = f"/{root}/{op['name']}"
    return {"meta": {"root_comp": "show", **meta}, "operators": operators,
            "connections": [{"from": src, "to": dst}]}


def _validate(server, design, layer="builder"):
    return json.loads(asyncio.run(server.call_tool("td_validate", {
        "network": copy.deepcopy(design), "format_layer": layer}))[0].text)


def _build(design, folder):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    folder.mkdir()
    if design["meta"].get("mode") == "tox":
        ToxBuilder(str(folder), verbose=False).build_tox(copy.deepcopy(design), "p")
    else:
        ToeBuilderBridge(folder, verbose=False).build_from_design(copy.deepcopy(design), "p")


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(DESIGNS))
def test_the_answer_is_the_same_under_either_name_of_the_root(server, case):
    """... and the same as for operators that give no path at all."""
    plain, own, builds = (_validate(server, _design(case, r)) for r in (None, "show", "project1"))
    assert builds == own == plain


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
@pytest.mark.parametrize("case", [c for c, (_, _, builds) in DESIGNS.items() if builds is not None])
def test_the_check_and_the_build_agree(server, case, mode, tmp_path):
    design, builds = _design(case, "project1", mode=mode), DESIGNS[case][2]
    assert _validate(server, design)["valid"] is builds
    if builds:
        _build(design, tmp_path / "out")
    else:
        with pytest.raises(ValueError, match="nope"):
            _build(design, tmp_path / "out")


@pytest.mark.requires_kb
def test_the_file_td_convert_writes_of_it_is_valid_too(server):
    file = FormatConverter().convert(_design("a wire", "project1"), "builder", "canonical")
    assert _validate(server, file, "canonical")["valid"] is True


@pytest.mark.requires_kb
@pytest.mark.parametrize("path, component, meta", [
    ("/project1/b/n", "b", {"root_comp": "show"}),
    ("/show/b/n", "b", {"root_comp": "show"}),
    ("/other/n", "other", {"root_comp": "show"}),
    ("/show/n", "show", {}),
])
def test_a_path_into_a_component_that_is_not_there_stays_an_error(server, path, component, meta):
    """Both tools say it since ticket 266; it was td_validate's "Parent ... does not exist"."""
    design = {"meta": meta, "operators": [_op("n", path=path)]}
    said = _validate(server, design)
    assert len(said["errors"]) == 1
    words = f"gives the path '{path}', and the design has no component '{component}'"
    assert words in said["errors"][0]["message"], said["errors"]
    with pytest.raises(DesignError, match=words):
        FormatConverter().convert(design, "builder", "canonical")


@pytest.mark.requires_kb
@pytest.mark.parametrize("root", ["project1", "show"])
def test_a_component_called_like_the_root_is_judged_like_any_other(server, root):
    """Its path was taken for the root, so the note any other component gets was not given."""
    def answer(name):
        design = {"meta": {"root_comp": root}, "operators": [dict(OUT, name=name), C],
                  "connections": [{"from": name, "to": "c"}]}
        return json.loads(json.dumps(_validate(server, design)).replace(name, "NAME"))

    assert answer(root) == answer("box")
    assert "is a component, not a data source" in answer(root)["warnings"][0]["message"]


def test_one_rule_for_the_root_of_a_path():
    # a wire's end: the build knows its root by one name
    assert wires.below_root(["show", "a"], ()) == ["show", "a"]
    # a path: by the design's own as well, and once
    assert wires.below_root(["show", "a"], (), own="show") == ["a"]
    assert wires.below_root(["project1", "a"], (), own="show") == ["a"]
    assert wires.below_root(["show", "project1", "a"], (), own="show") == ["project1", "a"]
    assert wires.below_root(["show"], (), own="show") == ["show"]
    assert [wires.in_the_root(above, "show") for above in (
        [], ["show"], ["project1"], ["other"], ["show", "b"], ["project1", "b"])] == \
        [True, True, True, False, False, False]
