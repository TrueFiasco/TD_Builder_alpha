"""Ticket 207: ``null`` and short lists in a design get one answer from both tools (review of
23 December 2026, findings 73 and 74).

td_validate called these designs valid, and the build ended on them with "internal error ...
This is a fault in TD Builder", or wrote the word None into the file:

  a list of the design given as ``null``     is one the design does not give. Beside operators
                                             it is nothing; a design that gives no other list
                                             is refused as one that lists nothing.
  ``resolution`` with fewer than two numbers is refused.
  ``palette`` at the top of a design         is refused by td_validate in the build's sentence.
  ``null`` for a parameter                   is refused in the sentence ``{"value": null}`` has:
                                             both say that no value was given.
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

from core import design as reader  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name="n1", kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


OPS = [_op("a"), _op("b", "level")]
SOUND = {"operators": OPS, "connections": [{"from": "a", "to": "b"}]}
BOX = [{"name": "box", "operators": [_op("n1")]}]

# label -> (a design with a list given as null, the same design without that key)
AS_NOT_GIVEN = {
    "connections": ({"operators": OPS, "connections": None}, {"operators": OPS}),
    "containers": ({**SOUND, "containers": None}, SOUND),
    "operators": ({"operators": None, "containers": BOX}, {"containers": BOX}),
    "two of them": ({"operators": OPS, "containers": None, "connections": None},
                    {"operators": OPS}),
    "beside an empty list": ({"operators": [], "connections": None}, {"operators": []}),
}
LISTS_NOTHING = {
    "operators": {"operators": None},
    "all three": {"operators": None, "containers": None, "connections": None},
    "beside a project name": {"containers": None, "project": "p"},
}
WRAPPED = {"itself": lambda d: d, "in network_design": lambda d: {"network_design": d}}

# The parameters a design gives -> the parameter its refusal names
NULLS = {
    "a number": ({"period": None}, "period"),
    "a menu": ({"type": None}, "type"),
    "a toggle": ({"mono": None}, "mono"),
    "one entry of a vector": ({"t": [1, None, 0]}, "ty"),
    "one entry of a numbered list": ({"fromrange": [0, None]}, "fromrange2"),
    "one entry of a resolution": ({"resolution": [None, 720]}, "resolutionw"),
    # A name the noise TOP has no record of: its list is written as one text, so a null in it
    # would be the word None. ``period``'s list goes to its one field since tickets 254 and 245,
    # and a null left over is named in a warning (test_lists_split_by_the_operators_fields.py)
    "a list the build does not split": ({"nosuchpar": [1, None]}, "nosuchpar"),
    "a resolution": ({"resolution": None}, "resolution"),
}
SHORT = {"one number": [1280], "none": []}
PLACES = {
    "parameters": lambda params: {"operators": [_op(parameters=params)]},
    "params": lambda params: {"operators": [_op(params=params)]},
    "inside a component": lambda params: {"operators": [
        _op("c", "base", "COMP", operators=[_op(parameters=params)])]},
    "in containers": lambda params: {"containers": [
        {"name": "c", "operators": [_op(params=params)]}]},
}


def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _refused(design):
    with pytest.raises(DesignError) as stop:
        _converted(design)
    return list(stop.value.problems)


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _class_build(folder, design, mode):
    """The builder class itself, without the tool in front of it. Nothing is packed."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if mode == "tox":
        builder = ToxBuilder(str(folder), verbose=False)
        builder._collapse_tox = lambda name: None
        builder.build_tox(copy.deepcopy(design), "p")
    else:
        builder = ToeBuilderBridge(str(folder), verbose=False)
        builder._collapse = lambda name: None
        builder.build_from_design(copy.deepcopy(design), "p")
    return _files(folder)


# ---------------------------------------------------------------------------
# A list given as null
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(AS_NOT_GIVEN))
def test_a_list_given_as_null_is_one_the_design_does_not_give(label, wrap):
    null, without = AS_NOT_GIVEN[label]
    given = WRAPPED[wrap](null)
    before = copy.deepcopy(given)
    assert reader.wrapper_problems(given) == []
    assert reader.network_of(given) == without
    assert given == before                      # the design passed in is not written to
    network, plain = _converted(given), _converted(without)
    assert [o.path for o in network.operators] == [o.path for o in plain.operators]
    assert len(network.connections) == len(plain.connections)


def test_a_design_without_null_is_handed_on_as_it_is():
    assert reader.network_of(SOUND) is SOUND
    assert reader.network_of({"network_design": SOUND}) is SOUND


@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(LISTS_NOTHING))
def test_a_design_that_gives_no_other_list_lists_nothing(label, wrap):
    design = LISTS_NOTHING[label]
    problem, = reader.wrapper_problems(WRAPPED[wrap](design))
    assert "nothing would be built" in problem and '{"operators": []}' in problem
    assert f'"{next(iter(design))}": null' in problem      # it says what it found
    assert _refused(WRAPPED[wrap](design)) == [problem]


@BOTH_MODES
@pytest.mark.parametrize("label", list(AS_NOT_GIVEN))
def test_both_builders_write_the_files_of_the_design_without_the_key(tmp_path, label, mode):
    null, without = AS_NOT_GIVEN[label]
    assert _class_build(tmp_path / "null", null, mode) \
        == _class_build(tmp_path / "without", without, mode) != {}


# ---------------------------------------------------------------------------
# A palette key at the top of the design
# ---------------------------------------------------------------------------
PALETTE = {
    "beside operators": {**SOUND, "palette": "bloom"},
    "alone": {"palette": "bloom"},
    "in network_design": {"network_design": {**SOUND, "palette": "bloom"}},
    "beside network_design": {"network_design": SOUND, "palette": "bloom"},
}


@pytest.mark.parametrize("label", list(PALETTE))
def test_the_converter_refuses_a_palette_key_in_the_build_s_sentence(label):
    import design_build
    said = design_build.reject_design_level_palette({"palette": "bloom"})["message"]
    assert _refused(PALETTE[label]) == [said]


# ---------------------------------------------------------------------------
# A parameter's value
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(NULLS))
def test_null_for_a_parameter_is_refused_by_name(label, place):
    params, named = NULLS[label]
    problem, = _refused(PLACES[place](params))
    assert problem.startswith(f"'n1': parameter '{named}' is "), problem
    assert "null" in problem and "None" not in problem, problem


def test_null_has_the_sentence_of_a_value_that_is_null():
    plain, = _refused(PLACES["parameters"]({"period": None}))
    wrapped, = _refused(PLACES["parameters"]({"period": {"value": None}}))
    assert plain.split(". ", 1)[1] == wrapped.split(". ", 1)[1]


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(SHORT))
def test_a_resolution_needs_two_numbers(label, place):
    problem, = _refused(PLACES[place]({"resolution": SHORT[label]}))
    assert problem.startswith("'n1': parameter 'resolution' is ") and "width" in problem
    assert "height" in problem, problem


@BOTH_MODES
@pytest.mark.parametrize("params", [{"period": None}, {"t": [1, None, 0]}, {"resolution": [1280]}],
                         ids=["null", "null in a list", "short"])
def test_the_builder_refuses_before_a_file_is_written(tmp_path, params, mode):
    design = PLACES["parameters"](params)
    with pytest.raises(ValueError) as stop:
        _class_build(tmp_path, design, mode)
    assert [str(stop.value)] == _refused(design)
    assert _files(tmp_path) == {}


def test_every_null_of_a_design_is_named():
    said = _refused({"operators": [_op("a", parameters={"period": None, "mono": None}),
                                   _op("b", params={"seed": None})]})
    assert [s.split(" is ")[0] for s in said] == [
        "'a': parameter 'period'", "'a': parameter 'mono'", "'b': parameter 'seed'"]


def test_null_where_a_design_gives_no_value_yet_is_as_before():
    """Not a parameter's value: the node simply does not have it."""
    for key in ("parameters", "params", "inputs", "flags", "position", "expressions"):
        assert len(_converted({"operators": [_op(**{key: None})]}).operators) == 1


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------
def _through_the_tools(server, monkeypatch, folder, design, mode):
    """(td_validate's answer, the build's answer, the files written)"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    return (ask("td_validate", network=design),
            ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                mode=mode), _files(folder))


REFUSED_BY_BOTH = {
    **{f"null for {k}": PLACES["parameters"](v[0]) for k, v in NULLS.items()},
    "null under params": PLACES["params"]({"t": [1, None, 0]}),
    "null inside a component": PLACES["inside a component"]({"period": None}),
    "null for a file": {"operators": [_op("d", "text", "DAT", parameters={"file": None})]},
    **{f"a resolution of {k}": PLACES["parameters"]({"resolution": v}) for k, v in SHORT.items()},
    **{f"palette {k}": v for k, v in PALETTE.items()},
    **{f"null lists, {k}": v for k, v in LISTS_NOTHING.items()},
}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(REFUSED_BY_BOTH))
def test_both_tools_refuse_in_one_sentence(server, tmp_path, monkeypatch, label, mode):
    verdict, answer, files = _through_the_tools(
        server, monkeypatch, tmp_path / "out", REFUSED_BY_BOTH[label], mode)
    assert verdict["valid"] is False
    said, = [e["message"] for e in verdict["errors"]]
    assert answer["status"] == "ERROR" and answer["message"] == said, answer
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(AS_NOT_GIVEN))
def test_both_tools_take_a_design_with_a_null_list(server, tmp_path, monkeypatch, label, mode):
    null, without = AS_NOT_GIVEN[label]
    asked = [_through_the_tools(server, monkeypatch, tmp_path / name, design, mode)
             for name, design in (("null", null), ("without", without))]
    assert asked[0][0] == asked[1][0] and asked[0][0]["valid"] is True
    assert [a["status"] for _, a, _ in asked] == ["SUCCESS", "SUCCESS"], asked[0][1]
    assert asked[0][1]["operators"] == asked[1][1]["operators"]
    assert asked[0][2] == asked[1][2] != {}
