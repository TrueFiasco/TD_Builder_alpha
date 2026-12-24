"""A ``"parent"`` is followed to the place it names, or refused by both tools (ticket 241).

HERMETIC: td_validate as the server runs it, on a registry of a few operator types, and the
two builder classes writing into a temporary folder. No KB, no model, no TouchDesigner.

WHY. A top-level operator that names a ``"parent"`` is written inside that parent in a
``.tox`` build. The build kept only the last part of what it names and never asked what the
parent is, so three kinds of design were valid and SUCCESS and gave a wrong file:

* ``"parent": "p/q"``, with ``p`` holding a component ``q``: a second ``q`` at the top level,
  holding the operator, and ``p/q`` without it;
* ``"parent": "a/b"``, neither in the design: ``b`` at the top level, no ``a``;
* ``"parent": "x"``, with ``x`` a Noise TOP, a Wave CHOP or a Text DAT: an operator written
  inside an operator that is no component.

Both tools refuse the third. The first two were refused too until ticket 97 let both builds
read the form in one way (core/parent_form.py): the operator goes where the path says.
``/project1/geo1`` and ``project1/geo1`` are still ``geo1``, and so is ``/t/geo1``: a path from
``/`` begins with the top level, whatever its name. A parent the design does not have is
still a Base COMP the build makes for it, one for each part of a path.
"""
import asyncio
import copy
import json
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import mcp_server as srv  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402


class _Registry:
    """A few operator types and their parameters."""
    KNOWN = {("TOP", "noise"): set(), ("TOP", "null"): set(), ("CHOP", "wave"): set(),
             ("DAT", "text"): set(), ("COMP", "base"): set(), ("COMP", "geometry"): set(),
             ("COMP", "container"): set()}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name) in self.KNOWN

    def get_parameters(self, family, type_name):
        return [types.SimpleNamespace(code=c)
                for c in self.KNOWN.get((family.value, type_name), ())]

    def has_parameter(self, family, type_name, name):
        return name in self.KNOWN.get((family.value, type_name), ())

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


@pytest.fixture
def validate(monkeypatch):
    registry = _Registry()
    monkeypatch.setattr(srv, "UNIFIED_SYSTEM_ENABLED", True)
    monkeypatch.setattr(srv, "_converter", FormatConverter(
        registry=registry, component_registry=lambda: {"components": {}, "skipped": []}))
    monkeypatch.setattr(srv, "_validator", ValidationPipeline(registry=registry))

    def answer(design):
        return json.loads(asyncio.run(srv._dispatch_tool(
            "td_validate", {"network": copy.deepcopy(design)}))[0].text)
    return answer


def _build(design, tmp_path, kind="tox"):
    """(the node files the build wrote below its component, the sentence it stopped with)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    out = tmp_path / f"{kind}{len(list(tmp_path.iterdir()))}"
    out.mkdir()
    try:
        if kind == "tox":
            builder = ToxBuilder(str(out), verbose=False)
            builder._collapse_tox = lambda name: None
            builder.build_tox(copy.deepcopy(design), "t")
            below = out / "t.tox.dir" / "t"
        else:
            builder = ToeBuilderBridge(out, verbose=False)
            builder._collapse = lambda name: None
            builder.build_from_design(copy.deepcopy(design), "t")
            below = out / "t.toe.dir" / "project1"
    except ValueError as refused:
        return None, str(refused)
    return sorted(p.relative_to(below).as_posix()[:-2] for p in below.rglob("*.n")), None


def _op(name, type_name="noise", family="TOP", **more):
    return {"name": name, "type": type_name, "family": family, **more}


def _comp(name, type_name="base", **more):
    return _op(name, type_name, "COMP", **more)


KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])


def _refused_alike(validate, tmp_path, design, *words):
    """Both tools refuse ``design``, td_validate in the sentence the build stops with, and
    the sentence holds ``words``."""
    written, refused = _build(design, tmp_path)
    assert refused is not None, written
    answer = validate(design)
    assert answer["valid"] is False
    said = [e["message"] for e in answer["errors"] if e["message"] in refused]
    assert said, (answer["errors"], refused)
    for word in words:
        assert word in said[0], said[0]
    return said[0]


@pytest.mark.parametrize("kind", [("noise", "TOP"), ("wave", "CHOP"), ("text", "DAT")])
def test_a_parent_that_is_no_component_is_refused(validate, tmp_path, kind):
    """Before: valid and SUCCESS, with ``n`` written inside the operator ``x``."""
    token = f"{kind[1]}:{kind[0]}"
    design = {"operators": [_op("x", *kind), _op("n", parent="x")]}
    _refused_alike(validate, tmp_path, design,
                   f"'x' is a {token}, not a component, so what it lists inside it would "
                   f"not be built", "'n'")


def test_the_same_sentence_as_for_an_operator_that_lists_its_own(validate, tmp_path):
    """The words td_validate gives for ``x`` that lists ``n`` in its own "operators"."""
    own = {"operators": [_op("x", operators=[_op("n")])]}
    named = {"operators": [_op("x"), _op("n", parent="x")]}
    first = _refused_alike(validate, tmp_path, own, "not a component")
    second = _refused_alike(validate, tmp_path, named, "not a component")
    assert first.split(": ")[0] == second.split(": ")[0]


@pytest.mark.parametrize("parent", ["p/q", "/project1/p/q", "/t/p/q", "project1/p/q"])
@KINDS
def test_a_path_to_a_component_inside_another_is_followed(validate, tmp_path, parent, kind):
    """Before: a second ``q`` at the top level with ``m`` in it; ``p/q`` without it."""
    design = {"operators": [_comp("p", operators=[_comp("q", operators=[_op("k")])]),
                            _op("m", "null", parent=parent)]}
    assert validate(design)["valid"] is True, validate(design)["errors"]
    written, refused = _build(design, tmp_path, kind)
    assert refused is None, refused
    assert {"p", "p/q", "p/q/k", "p/q/m"} <= set(written) and "q" not in written, written


@KINDS
def test_a_path_to_nothing_is_made_and_said(validate, tmp_path, kind):
    """Before: ``b`` at the top level, and no ``a``."""
    design = {"operators": [_op("n", parent="a/b")]}
    answer = validate(design)
    assert answer["valid"] is True, answer["errors"]
    assert any("no component 'a/b'" in w["message"] for w in answer["warnings"]), answer
    written, refused = _build(design, tmp_path, kind)
    assert refused is None, refused
    assert {"a", "a/b", "a/b/n"} <= set(written) and "b" not in written, written


@pytest.mark.parametrize("parent", ["geo1", "/project1/geo1", "project1/geo1", "/geo1",
                                    "/t/geo1", "/geo1/"])
def test_a_parent_of_the_top_level_by_its_path(validate, tmp_path, parent):
    design = {"operators": [_comp("geo1", "geometry"), _op("n", parent=parent)]}
    answer = validate(design)
    assert answer["valid"] is True, answer["errors"]
    written, refused = _build(design, tmp_path)
    assert refused is None, refused
    assert "geo1/n" in written


@KINDS
@pytest.mark.parametrize("given", [True, False])
def test_a_component_parent_is_still_followed(validate, tmp_path, given, kind):
    """A Base COMP of the design, or one the build makes for a name the design lacks."""
    design = {"operators": ([_comp("p")] if given else []) + [_op("n", parent="p")]}
    assert validate(design)["valid"] is True
    written, refused = _build(design, tmp_path, kind)
    assert refused is None and "p/n" in written, refused


def test_a_toe_build_reads_parent_too(validate, tmp_path):
    """Until ticket 97 a ``.toe`` put ``n`` beside ``x`` and said nothing."""
    design = {"meta": {"mode": "toe"},
              "operators": [_op("x"), _op("n", parent="x"), _op("k", parent="a/b")]}
    said = _refused_alike(validate, tmp_path, design, "'x' is a TOP:noise", "'n'")
    assert said in _build(design, tmp_path, "toe")[1]
