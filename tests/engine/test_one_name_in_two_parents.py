"""One name in two parents of the ``"parent"`` form: one answer from both tools (ticket 217).

HERMETIC: td_validate as the server runs it, on a registry of a few operator types, and the
two builder classes writing into a temporary folder. No KB, no model, no TouchDesigner.

WHY. In a ``.tox`` build an operator that names a ``"parent"`` sits inside it, so ``a`` in
``p`` and ``a`` in ``q`` are two operators, ``p/a`` and ``q/a``, and the build writes both.
td_validate gave every top-level operator the path ``/a`` whatever its parent, and so
refused the design as "Duplicate operator path: '/a' appears 2 times", and judged the
custom parameters of one ``a`` by the other's. One name twice in ONE place is a refusal of
both tools, in the build's sentence (core/design_parts.py), and so is any design read as a
``.toe``, whose builder does not read ``"parent"``.

Ticket 235: the wires of such a design. ``p/n`` to ``p/m`` and ``q/n`` to ``q/m`` were joined
under the bare names, ``n`` to ``m``, by the check and by the build alike, so every ``m``
got the wires of both parents: two wires ``n``, ``n`` in each Composite TOP, valid and
SUCCESS, and a Null TOP's second wire refused. A wire stays in its parent now: an
operator's ``"inputs"`` are read in its own parent first, the wires of a target are kept
under its place, and a bare name that could mean two parents is refused with them.
"""
import asyncio
import copy
import json
import random
import re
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
    KNOWN = {("TOP", "noise"): {"seed", "period"}, ("TOP", "null"): set(),
             ("COMP", "base"): {"externaltox"}, ("TOP", "ramp"): set(),
             ("TOP", "composite"): set(), ("TOP", "switch"): set(), ("TOP", "chopto"): {"chop"},
             ("CHOP", "wave"): set(), ("CHOP", "noise"): set(), ("CHOP", "math"): set()}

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



# ---------------------------------------------------------------------------
# Ticket 235: a wire of the "parent" form stays in its parent
# ---------------------------------------------------------------------------
def _inputs(design, tmp_path):
    """{the place of each operator the .tox build wrote: the sources its inputs block
    names, in input order}, or the sentence the build stopped with."""
    from meta_agentic.execution.tox_builder import ToxBuilder
    out = tmp_path / f"tox{len(list(tmp_path.iterdir()))}"
    out.mkdir()
    builder = ToxBuilder(str(out), verbose=False)
    builder._collapse_tox = lambda name: None
    try:
        builder.build_tox(copy.deepcopy(design), "t")
    except ValueError as refused:
        return str(refused)
    found = {}
    below = out / "t.tox.dir" / "t"
    for n in sorted(below.rglob("*.n")):
        block = re.search(r"inputs\n\{\n(.*?)\}", n.read_text(encoding="utf-8"), re.S)
        found[n.relative_to(below).as_posix()[:-2]] = [
            line.split("\t", 1)[1] for line in (block[1].splitlines() if block else ())]
    return found


def _two(kind="composite", family="TOP", *, wires="paths", first="noise", second="ramp"):
    """``n`` and ``m`` in ``p`` and in ``q``, each ``n`` wired to its own ``m``."""
    if family == "CHOP":
        first, second = "wave", "noise"
    ops = [_op("n", first, family, parent="p"), _op("m", kind, family, parent="p"),
           _op("n", second, family, parent="q"), _op("m", kind, family, parent="q")]
    if wires == "inputs":
        for o in ops[1::2]:
            o["inputs"] = ["n"]
        return {"operators": ops}
    number = {"to_input": 0} if wires == "numbers" else {}
    return {"operators": ops, "connections": [
        {"from": f"{p}/n", "to": f"{p}/m", **number} for p in ("p", "q")]}


ONE_EACH = {f"{kind} {family}, {wires}": _two(kind, family, wires=wires)
            for kind, family in (("composite", "TOP"), ("null", "TOP"), ("switch", "TOP"),
                                 ("math", "CHOP"))
            for wires in ("paths", "inputs", "numbers")}


@pytest.mark.parametrize("case", list(ONE_EACH))
def test_each_target_gets_the_wire_of_its_own_parent(validate, tmp_path, case):
    """Before: two wires ``n``, ``n`` in each multi-input ``m``, valid and SUCCESS; and a
    refusal of the Null TOP's "second" wire and of the ``inputs`` form."""
    design = ONE_EACH[case]
    answer = validate(design)
    assert answer["valid"] is True, answer["errors"]
    built = _inputs(design, tmp_path)
    assert isinstance(built, dict), built
    assert (built["p/m"], built["q/m"]) == (["n"], ["n"])


def test_three_parents_with_two_wires_each(validate, tmp_path):
    ops = [_op(name, kind, parent=p) for p in "pqr"
           for name, kind in (("a", "noise"), ("b", "ramp"), ("m", "composite"))]
    design = {"operators": ops, "connections": [
        {"from": f"{p}/{s}", "to": f"{p}/m"} for p in "pqr" for s in "ab"]}
    assert validate(design)["valid"] is True
    built = _inputs(design, tmp_path)
    assert [built[f"{p}/m"] for p in "pqr"] == [["a", "b"]] * 3


@pytest.mark.parametrize("wires", ["paths", "inputs"])
def test_one_name_at_the_top_level_and_in_a_parent(validate, tmp_path, wires):
    """A bare name of the top level's own list is the top level's operator."""
    ops = [_op("n"), _op("m", "composite"), _op("n", "ramp", parent="p"),
           _op("m", "composite", parent="p")]
    if wires == "inputs":
        ops[1]["inputs"], ops[3]["inputs"] = ["n"], ["n"]
        design = {"operators": ops}
    else:
        design = {"operators": ops, "connections": [
            {"from": "n", "to": "m"}, {"from": "p/n", "to": "p/m"}]}
    assert validate(design)["valid"] is True
    built = _inputs(design, tmp_path)
    assert (built["m"], built["p/m"]) == (["n"], ["n"])


def test_a_bare_wire_whose_source_settles_the_parent(validate, tmp_path):
    """``n`` stands in ``p`` only, ``m`` in ``p`` and at the top level: ``n`` to ``m`` is
    the wire in ``p``. Before, the ``m`` at the top got a wire from an ``n`` not there."""
    design = {"operators": [_op("n", parent="p"), _op("m", "null", parent="p"),
                            _op("m", "null")],
              "connections": [{"from": "n", "to": "m"}]}
    assert validate(design)["valid"] is True
    built = _inputs(design, tmp_path)
    assert (built["p/m"], built["m"]) == (["n"], [])


def test_only_the_operator_that_lists_an_input_is_wired(validate, tmp_path):
    design = {"operators": [_op("n", parent="p"), _op("m", "null", parent="p"),
                            _op("n", "ramp", parent="q"),
                            _op("m", "null", parent="q", inputs=["n"])]}
    assert validate(design)["valid"] is True
    built = _inputs(design, tmp_path)
    assert (built["p/m"], built["q/m"]) == ([], ["n"])


def test_a_conversion_operator_in_each_parent(validate, tmp_path, monkeypatch):
    """A CHOP to TOP in ``p`` wired to its ``n``; the one in ``q`` names its source by
    parameter and has no wire."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names as written
        from meta_agentic.execution import toe_builder_bridge as bridge
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    both = {"operators": [_op("n", "wave", "CHOP", parent="p"),
                          _op("c", "chopto", parent="p", inputs=["n"]),
                          _op("n", "noise", "CHOP", parent="q"),
                          _op("c", "chopto", parent="q", inputs=["n"])]}
    assert validate(both)["valid"] is True
    built = _inputs(both, tmp_path)
    assert (built["p/c"], built["q/c"]) == (["n"], ["n"])
    one = {"operators": [_op("n", "wave", "CHOP", parent="p"),
                         _op("c", "chopto", parent="p", inputs=["n"]),
                         _op("w", "noise", "CHOP", parent="q"),
                         _op("c", "chopto", parent="q", parameters={"chop": "w"})]}
    assert validate(one)["valid"] is True
    built = _inputs(one, tmp_path)
    assert (built["p/c"], built["q/c"]) == (["n"], [])


def test_a_bare_name_that_could_mean_two_parents_is_refused(validate, tmp_path):
    """``n`` to ``m`` where ``p`` and ``q`` both hold an ``n`` and an ``m``: both tools
    refuse it in one sentence that names both places."""
    design = dict(_two(), connections=[{"from": "n", "to": "m"}])
    refused = _inputs(design, tmp_path)
    assert isinstance(refused, str) and "'p'" in refused and "'q'" in refused, refused
    answer = validate(design)
    assert answer["valid"] is False
    assert any(e["message"] in refused for e in answer["errors"]), (answer["errors"], refused)


def _random_design(rng):
    """(the "parent" form, the same groups as components with their own "operators"):
    two to four parents of one to four operators each, the same names in each, and wires
    inside each parent, written as paths or as ``inputs``."""
    names = ["a", "b", "c", "d"][:rng.randint(1, 4)]
    parents = ["p", "q", "r", "s"][:rng.randint(2, 4)]
    flat, comps, wires = [], [], []
    for p in parents:
        inside, own = [], []
        for name in names:
            sources = [s for s in names if s != name and rng.random() < 0.4]
            # an operator with wires takes any number of them
            node = _op(name, rng.choice(["composite", "switch"] if sources else
                                        ["noise", "ramp", "composite"]))
            for s in sources:
                form = rng.choice(["path", "inputs"])
                if form == "inputs":
                    node.setdefault("inputs", []).append(s)
                else:
                    wires.append({"from": f"{p}/{s}", "to": f"{p}/{name}"})
                    own.append({"from": s, "to": name})
            inside.append(node)
        flat += [dict(copy.deepcopy(o), parent=p) for o in inside]
        listed = [dict(o, inputs=list(o["inputs"])) if "inputs" in o else dict(o)
                  for o in inside]
        comps.append(_op(p, "base", "COMP", operators=listed, connections=own))
    return {"operators": flat, "connections": wires}, {"operators": comps}


@pytest.mark.parametrize("seed", range(16))
def test_the_parent_form_builds_the_wires_of_components(validate, tmp_path, seed):
    """Designs written once in the "parent" form and once as components with their own
    "operators" build the same wires."""
    as_parents, as_components = _random_design(random.Random(seed))
    assert validate(as_parents)["valid"] is True, validate(as_parents)["errors"]
    assert validate(as_components)["valid"] is True
    built = _inputs(as_parents, tmp_path), _inputs(as_components, tmp_path)
    assert isinstance(built[0], dict) and isinstance(built[1], dict), built
    assert built[0] == built[1]
