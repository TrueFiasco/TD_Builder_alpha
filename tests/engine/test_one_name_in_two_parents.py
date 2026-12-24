"""One name in two parents of the ``"parent"`` form: one answer from both tools (ticket 217).

HERMETIC: td_validate as the server runs it, on a registry of three operator types, and the
two builder classes writing into a temporary folder. No KB, no model, no TouchDesigner.

WHY. In a ``.tox`` build an operator that names a ``"parent"`` sits inside it, so ``a`` in
``p`` and ``a`` in ``q`` are two operators, ``p/a`` and ``q/a``, and the build writes both.
td_validate gave every top-level operator the path ``/a`` whatever its parent, and so
refused the design as "Duplicate operator path: '/a' appears 2 times", and judged the
custom parameters of one ``a`` by the other's. One name twice in ONE place is a refusal of
both tools, in the build's sentence (core/design_parts.py), and so is any design read as a
``.toe``, whose builder does not read ``"parent"``.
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
    """Three operator types and their parameters."""
    KNOWN = {("TOP", "noise"): {"seed", "period"}, ("TOP", "null"): set(),
             ("COMP", "base"): {"externaltox"}}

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


def _build(design, tmp_path, kind):
    """(the files the build wrote below its component, the sentence it stopped with)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    out = tmp_path / kind
    out.mkdir()
    try:
        if kind == "tox":
            builder = ToxBuilder(str(out), verbose=False)
            builder._collapse_tox = lambda name: None
            builder.build_tox(copy.deepcopy(design), "t")
        else:
            builder = ToeBuilderBridge(out, verbose=False)
            builder._collapse = lambda name: None
            builder.build_from_design(copy.deepcopy(design), "t")
    except ValueError as refused:
        return None, str(refused)
    return sorted(p.relative_to(out).as_posix() for p in out.rglob("*.n")), None


def _op(name, type_name="noise", family="TOP", **more):
    return {"name": name, "type": type_name, "family": family, **more}


def _comp(name, **more):
    return _op(name, "base", "COMP", **more)


TWO_PARENTS = {
    "the parents are operators": {"operators": [
        _comp("p"), _comp("q"), _op("a", parent="p"), _op("a", parent="q")]},
    "the parents are made up": {"operators": [_op("a", parent="p"), _op("a", parent="q")]},
    "one at the top level, one in a parent": {"operators": [
        _comp("p"), _op("a"), _op("a", parent="p")]},
    "two types under one name": {"operators": [
        _comp("p"), _comp("q"), _op("a", parent="p"), _op("a", "null", parent="q")]},
    "three parents": {"operators": [
        _comp("p"), _comp("q"), _comp("r"),
        _op("a", parent="p"), _op("a", parent="q"), _op("a", parent="r")]},
}


@pytest.mark.parametrize("case", list(TWO_PARENTS))
def test_one_name_in_two_parents_is_valid_as_the_tox_build_writes_it(validate, tmp_path, case):
    design = TWO_PARENTS[case]
    answer = validate(design)
    assert answer["valid"] is True, answer["errors"]
    assert not any("Duplicate" in e["message"] for e in answer["errors"])
    files, refused = _build(design, tmp_path, "tox")
    assert refused is None
    for op in design["operators"]:
        where = "/".join(p for p in (op.get("parent"), op["name"]) if p)
        assert f"t.tox.dir/t/{where}.n" in files, (where, files)


@pytest.mark.parametrize("case", list(TWO_PARENTS))
def test_as_a_toe_both_tools_refuse_it_with_one_sentence(validate, tmp_path, case):
    """The .toe builder does not read "parent": all of them are top-level operators."""
    design = {"meta": {"mode": "toe"}, **copy.deepcopy(TWO_PARENTS[case])}
    _files, refused = _build(design, tmp_path, "toe")
    assert refused and "'a' names" in refused and "at the top level" in refused
    answer = validate(design)
    assert answer["valid"] is False
    said = [e["message"] for e in answer["errors"]]
    assert said and all(s in refused for s in said), (said, refused)


def test_one_name_twice_in_one_parent_is_refused_by_both_in_one_sentence(validate, tmp_path):
    design = {"operators": [_comp("p"), _comp("q"), _op("a", parent="p"),
                            _op("a", "null", parent="p")]}
    _files, refused = _build(design, tmp_path, "tox")
    assert refused and "'a' names 2 nodes inside 'p'" in refused
    answer = validate(design)
    assert [e["message"] for e in answer["errors"]] == [refused]


def test_each_operator_s_custom_parameters_are_its_own(validate, tmp_path):
    """Two components named ``a``, each with a custom parameter of its own and a value for it:
    the build writes each value on its own component; td_validate judged both by the last
    one's list and said the first one's parameter does not exist."""
    design = {"operators": [
        _comp("p"), _comp("q"),
        _comp("a", parent="p", customPars=[{"name": "Speed"}], params={"Speed": 2}),
        _comp("a", parent="q", customPars=[{"name": "Size"}], params={"Size": 3})]}
    answer = validate(design)
    assert answer["valid"] is True, answer["errors"]
    files, refused = _build(design, tmp_path, "tox")
    assert refused is None and {"t.tox.dir/t/p/a.n", "t.tox.dir/t/q/a.n"} <= set(files)
    written = {where: (tmp_path / "tox" / f"t.tox.dir/t/{where}/a.parm").read_text(encoding="utf-8")
               for where in ("p", "q")}
    assert "Speed" in written["p"] and "Size" not in written["p"]
    assert "Size" in written["q"] and "Speed" not in written["q"]


def test_a_custom_parameter_of_the_other_a_is_still_unknown(validate):
    """Keyed by operator, not by name: ``Size`` set on the ``a`` that declares only ``Speed``
    is a parameter that component does not have, and is said for that operator."""
    design = {"operators": [
        _comp("p"), _comp("q"),
        _comp("a", parent="p", customPars=[{"name": "Speed"}], params={"Size": 2}),
        _comp("a", parent="q", customPars=[{"name": "Size"}], params={"Size": 3})]}
    answer = validate(design)
    assert answer["valid"] is False
    assert [(e["message"], e.get("location")) for e in answer["errors"]] == [
        ("Parameter 'Size' does not exist for COMP:base", "operators[2].parameters.Size")]


def test_a_network_in_path_form_still_has_its_paths_counted():
    """A network given with its paths (not read from a builder design) is judged by them."""
    from validation.reference_validator import ReferenceValidator
    report = ReferenceValidator().validate({"operators": [
        {"path": "/project1/a", "family": "TOP"}, {"path": "/project1/a", "family": "TOP"}]})
    assert [e.code for e in report.errors] == ["DUPLICATE_OPERATOR_PATH"]
