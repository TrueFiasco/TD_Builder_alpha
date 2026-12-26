"""Tickets 264 and 267: a component a design loads from a file (``"external_tox"``).

TouchDesigner reads the file when the project is opened. Three things then come from the
file and not from the design, and TouchDesigner says nothing about any of them: the values
of its parameters, their names, and the In and Out ops a wire can hold on to. Both tools
passed all three without a word. The rule is in ``core/loaded_component.py``, and what a
registered component's entry knows of its file is in ``core/component_registry.py``.

The files' readings are made up here (``_read``), as ``manifest_from_tox`` gives them; the
real round trip through toeexpand is in ``test_external_tox_manifest.py``.
"""
import copy
import logging
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core import component_manifest, component_registry, loaded_component  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
MODES = ["toe", "tox"]
PLACES = ["top", "operator", "container"]
EVERYWHERE = [(mode, place) for mode in MODES for place in PLACES]
AT = pytest.mark.parametrize("mode,place", EVERYWHERE, ids=["-".join(e) for e in EVERYWHERE])


def _registered(**kw):
    return {"source": "derivative", "tox_path": "Tools/glow.tox", "wrapper": False,
            "inner_type": "COMP:base", "harvest": {"method": "live"},
            "inputs": [{"index": 0, "in_op": "in1", "family": "TOP"}],
            "outputs": [{"index": 0, "out_op": "out1", "family": "TOP"}], **kw}


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    found = {"components": {"glow": _registered()}, "skipped": {}}
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: found)
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)
    logging.disable(logging.CRITICAL)
    yield found
    logging.disable(logging.NOTSET)


# ---------------------------------------------------------------------------------------
# A file, a design and what both tools say
# ---------------------------------------------------------------------------------------

def _net(name, *ops):
    """A parsed file: (path below the root, type) of each operator."""
    return types.SimpleNamespace(
        metadata=types.SimpleNamespace(project_name=name, mode="tox"), connections=[],
        operators=[types.SimpleNamespace(path="/".join(filter(None, ["", name, path])),
                                         op_type=kind, parameters={}) for path, kind in ops])


def _read(net, **kw):
    manifest = component_manifest.component_manifest(net)
    return {"manifest": manifest, "inner_type": "COMP:base", "contained_operators": [],
            "subcompname": manifest["interface_path"].split("/")[-1]
            if manifest["wrapper"] else None,
            "parts": component_manifest.components_inside(net), **kw}


PLAIN = _net("fx", ("", "COMP:base"), ("in1", "TOP:in"), ("out1", "TOP:out"))
WRAPPER = _net("fx", ("", "COMP:base"), ("icon", "COMP:base"), ("fx", "COMP:base"),
               ("fx/in1", "TOP:in"), ("fx/out1", "TOP:out"))
PARTS = _net("both", ("", "COMP:base"), ("in1", "TOP:in"), ("out1", "TOP:out"),
             ("part", "COMP:base"), ("part/video", "TOP:in"), ("part/picture", "TOP:out"),
             ("part/deep", "COMP:base"), ("part/deep/out9", "CHOP:out"))
TWO_FAMILIES = _net("fx", ("", "COMP:base"), ("a_sound", "CHOP:in"), ("video", "TOP:in"),
                    ("out1", "TOP:out"))


@pytest.fixture
def tox(tmp_path, monkeypatch):
    """``tox(net)``: the path of a file that reads as ``net``; an exception is raised."""
    def make(net, name="fx.tox"):
        def load(path):
            if isinstance(net, Exception):
                raise net
            return _read(net)
        monkeypatch.setattr(bridge, "_load_external_manifest", load)
        (tmp_path / name).write_text("stub", encoding="utf-8")
        return (tmp_path / name).as_posix()
    return make


def _fx(path, **kw):
    return {"name": "fx", "external_tox": path, **kw}


def _design(fx, *wires, place="top"):
    """``fx`` between a Noise TOP and a Null TOP, at the top level or in a component."""
    inside = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP"}, fx,
                            {"name": "null1", "type": "null", "family": "TOP"}],
              "connections": [{"from": a, "to": b} for a, b in wires]}
    if place == "top":
        return inside
    box = {"name": "box", "type": "base", "family": "COMP", **inside}
    return {"operators": [box]} if place == "operator" else {"containers": [box]}


def _build(folder, design, mode="toe"):
    """(the folder the design's operators are written in, the answer's warnings)."""
    folder.mkdir(exist_ok=True)
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = bridge.ToeBuilderBridge(folder, verbose=False)
        b.build_from_design(copy.deepcopy(design), "p")
    root = b.project_dir / ("p" if mode == "tox" else "project1")
    return (root / "box" if (root / "box").is_dir() else root), b.build_warnings


def _refused(folder, design, mode="toe"):
    with pytest.raises(ValueError) as stopped:
        _build(folder, design, mode)
    return str(stopped.value)


def _checked(design, registry=None):
    """What td_validate's reading and its component stage say: (errors, warnings)."""
    registry = registry or bridge._load_palette_components()
    network = FormatConverter(registry=types.SimpleNamespace(get_operator=lambda *a: None),
                              component_registry=lambda: registry).from_builder(
        copy.deepcopy(design))
    report = ComponentSourceValidator().validate(network)
    return [e.message for e in report.errors], [w.message for w in report.warnings]


def _lines(folder, name="fx"):
    return (folder / f"{name}.parm").read_text(encoding="utf-8").splitlines()


def _at(place):
    return "fx" if place == "top" else "box/fx"


# ---------------------------------------------------------------------------------------
# Ticket 264: the values
# ---------------------------------------------------------------------------------------

@AT
@pytest.mark.parametrize("key", ["parameters", "params"])
def test_values_the_file_replaces_are_said_by_both_tools(tmp_path, tox, mode, place, key):
    design = _design(_fx(tox(PLAIN), **{key: {"Scale": 1.5, "w": 300}}), place=place)
    _folder, built = _build(tmp_path / "out", design, mode)
    _errors, checked = _checked(design)
    said, = [w for w in built if "have no effect" in w]
    assert said in checked
    assert said.startswith(f"'{_at(place)}' loads ") and "['Scale', 'w']" in said


@AT
def test_a_listed_expression_is_such_a_value(tmp_path, tox, mode, place):
    design = _design(_fx(tox(PLAIN), expressions={"Amount": "absTime.seconds"}), place=place)
    _folder, built = _build(tmp_path / "out", design, mode)
    said, = [w for w in built if "have no effect" in w]
    assert "['Amount']" in said and said in _checked(design)[1]


@pytest.mark.parametrize("params", [
    {}, {"subcompname": "fx"}, {"enableexternaltox": True}, {"savebackup": False},
    {"reloadcustom": False, "Scale": 1.5}, {"reloadcustom": "off", "Scale": 1.5},
    {"reloadbuiltin": 0, "w": 300}, {"reloadcustom": 0, "reloadbuiltin": 0, "w": 1, "Scale": 2},
], ids=str)
def test_what_counts_is_not_called_lost(tmp_path, tox, params):
    """The switches of the link, and what the design itself keeps from being reloaded."""
    design = _design(_fx(tox(PLAIN), parameters=params))
    _folder, built = _build(tmp_path / "out", design)
    assert not [w for w in built + _checked(design)[1] if "effect" in w]


@pytest.mark.parametrize("params,lost", [
    ({"reloadcustom": False, "w": 300, "Scale": 1}, "['w']"),
    ({"reloadbuiltin": False, "w": 300, "Scale": 1}, "['Scale']"),
    ({"reloadcustom": True, "Scale": 1}, "['Scale']"),
    ({"reloadcustom": {"expr": "me.digits"}, "Scale": 1}, "['Scale']"),
], ids=str)
def test_each_switch_keeps_its_own_kind(tmp_path, tox, params, lost):
    design = _design(_fx(tox(PLAIN), parameters=params))
    _folder, built = _build(tmp_path / "out", design)
    said, = [w for w in built if "have no effect" in w]
    assert f"its values {lost} have" in said and said in _checked(design)[1]


@AT
def test_its_own_names_stay_as_they_are_given(tmp_path, tox, mode, place):
    """``Scale``, ``Rotate`` and ``Width`` were written as parameters of a placeholder."""
    given = {"Scale": 1.5, "Rotate": 20, "Render": 1, "Width": 300, "Size": 4}
    for kind in ({}, {"type": "container", "family": "COMP"}):
        design = _design(_fx(tox(PLAIN), parameters={"reloadcustom": False, **given}, **kind),
                         place=place)
        folder, _built = _build(tmp_path / f"out{len(kind)}", design, mode)
        written = {line.split(" ")[0] for line in _lines(folder)}
        assert written >= set(given)
        assert not written & {"scale", "r", "rx", "render", "w", "sizex"}


def test_a_list_for_one_of_them_is_not_taken_apart(tmp_path, tox):
    design = _design(_fx(tox(PLAIN), parameters={"Size": [1, 2], "Scale": 1.5}))
    folder, built = _build(tmp_path / "out", design)
    assert not [line for line in _lines(folder) if line.lower().startswith("size")]
    said, = built
    assert "['Scale', 'Size'] have no effect" in said
    # one the design keeps: nobody knows its fields, and that is said
    design = _design(_fx(tox(PLAIN), parameters={"reloadcustom": False, "Size": [1, 2]}))
    folder, built = _build(tmp_path / "kept", design)
    assert 'Size 0 "[1, 2]"' in _lines(folder)
    assert len(built) == 2 and [w for w in built if "'Size' was given a list" in w]


@pytest.mark.parametrize("given", [{"Pivot": [5]}, {"Pivot": [1, 2, 3, 4]}, {"Resolution": [1280]},
                                   {"Color": [1]}], ids=str)
def test_a_list_for_one_of_them_is_not_counted(tmp_path, tox, given):
    """``pivot`` takes three values; how many the file's own ``Pivot`` takes nobody knows
    here, so neither tool refuses the design over their number."""
    from core import design_parts
    design = _design(_fx(tox(PLAIN), parameters=given))
    assert design_parts.settle(copy.deepcopy(design)).problems == []
    said, = _build(tmp_path / "out", design)[1]
    assert f"['{list(given)[0]}'] have no effect" in said


@pytest.mark.requires_kb
@pytest.mark.parametrize("given", [
    {"align": ["horizlr", "vert"]}, {"Align": ["a", "b"]},
    {"t": {"value": [1, 2, 3], "expr": "absTime.seconds"}}], ids=str)
def test_only_the_loss_is_said_of_a_list(tmp_path, tox, given):
    """What the placeholder's type would make of a list (ticket 253) says nothing of
    a value the file replaces."""
    said, = _build(tmp_path / "out", _design(_fx(
        tox(PLAIN), parameters=given, type="container", family="COMP")))[1]
    assert f"['{list(given)[0]}'] have no effect" in said


# What was read in TouchDesigner 2025.33550 on 24 December 2026 (rows losecustom, keepcustom
# and keepbuiltin): a value given in customPars is replaced like any other; with
# "reloadcustom" off as well it stays; "reloadbuiltin" off keeps a built-in one.
DECLARED = [{"name": "Amount", "style": "float", "default": 0.5},
            {"name": "Scale", "style": "float", "default": 1.5}]


@AT
def test_values_declared_with_the_component_are_lost_too(tmp_path, tox, mode, place):
    design = _design(_fx(tox(PLAIN), customPars=DECLARED), place=place)
    _folder, built = _build(tmp_path / "out", design, mode)
    said, = built
    assert "['Amount', 'Scale'] have no effect" in said and said in _checked(design)[1]
    # one with a value in "parameters" is named once, one without any value not at all
    design = _design(_fx(tox(PLAIN), parameters={"Scale": 2},
                         customPars=[DECLARED[1], {"name": "Speed", "style": "float"}]))
    said, = _build(tmp_path / "again", design)[1]
    assert "['Scale'] have no effect" in said and said in _checked(design)[1]


@pytest.mark.parametrize("form", [
    {"customPars": DECLARED}, {"custom_pars": DECLARED},
    {"customPages": [{"name": "Page", "parameters": DECLARED}]}], ids=lambda f: list(f)[0])
def test_what_is_declared_and_kept_is_not_called_lost(tmp_path, tox, form):
    for i, more in enumerate(({}, {"Scale": 2})):
        design = _design(_fx(tox(PLAIN), parameters={"reloadcustom": False, **more}, **form))
        folder, built = _build(tmp_path / f"out{i}", design)
        assert built == [] and _checked(design) == ([], [])
        # 64 marks a custom parameter's line; a default is in the .cparm
        assert ("Scale 64 2" in _lines(folder)) is bool(more)


@pytest.mark.requires_kb
def test_a_declared_one_given_by_its_label(tmp_path, tox):
    """The build writes "Grow" as the declared ``Scale`` (ticket 258), so it is declared."""
    design = _design(_fx(tox(PLAIN), parameters={"reloadcustom": False, "Grow": 2},
                         customPars=[{**DECLARED[1], "label": "Grow"}]))
    folder, built = _build(tmp_path / "out", design)
    assert "Scale 64 2" in _lines(folder)
    assert built == [] and _checked(design) == ([], [])


@AT
def test_a_kept_name_nobody_declares_is_said(tmp_path, tox, mode, place):
    """Not read in TouchDesigner: the project's own component has no such parameter when the
    value is given to it."""
    design = _design(_fx(tox(PLAIN), parameters={"reloadcustom": False, "Amount": 1, "Scale": 2},
                         customPars=[DECLARED[1]]), place=place)
    _folder, built = _build(tmp_path / "out", design, mode)
    said, = built
    assert "['Amount']" in said and '"customPars"' in said and "no effect" not in said
    assert said in _checked(design)[1]


@pytest.mark.parametrize("given,named,absent", [
    ({"Scale": 1}, ['"reloadcustom"', '"customPars"'], ["reloadbuiltin"]),
    ({"w": 300}, ['"reloadbuiltin"'], ["reloadcustom", "customPars"]),
    ({"w": 300, "Scale": 1}, ['"reloadcustom"', '"customPars"', '"reloadbuiltin"'], []),
], ids=str)
def test_the_way_to_keep_them_is_the_one_that_was_read(tmp_path, tox, given, named, absent):
    said, = _build(tmp_path / "out", _design(_fx(tox(PLAIN), parameters=given)))[1]
    assert all(word in said for word in named) and not [w for w in absent if w in said]


def test_the_advice_is_enough(tmp_path, tox):
    """A design that follows the sentence gets no other."""
    design = _design(_fx(tox(PLAIN), customPars=[DECLARED[1]], parameters={
        "w": 300, "reloadbuiltin": False, "reloadcustom": False}))
    assert _build(tmp_path / "out", design)[1] == [] and _checked(design) == ([], [])


@pytest.mark.parametrize("params", [{"Scale": 1}, {"reloadcustom": False, "Scale": 1},
                                    {"enableexternaltox": False, "Scale": 1}], ids=str)
def test_a_design_that_was_not_converted_gets_the_same_words(params):
    design = _design(_fx("a.tox", parameters=params))
    report = ComponentSourceValidator().validate(copy.deepcopy(design))
    said = [w.message for w in report.warnings]
    assert len(said) == 1 and "['Scale']" in said[0] and said == _checked(design)[1]


def test_declared_with_the_link_off(tmp_path, tox):
    """The project's component has them then, so only the others name nothing."""
    design = _design(_fx(tox(PLAIN), customPars=[DECLARED[1]], parameters={
        "enableexternaltox": False, "Amount": 1, "Scale": 2}))
    said, = _build(tmp_path / "out", design)[1]
    assert "its values ['Amount'] name parameters it does not have" in said
    assert said in _checked(design)[1]


def test_nothing_is_said_of_names_its_type_does_not_have(tmp_path, tox):
    """The type is the placeholder's: ``t`` is no parameter of a Base COMP."""
    design = _design(_fx(tox(PLAIN), params={"t": [1, 2, 3], "Speed": 2}))
    _folder, built = _build(tmp_path / "out", design)
    said, = built
    assert "['Speed', 't'] have no effect" in said


@pytest.mark.requires_kb
@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("key", ["parameters", "params"])
def test_td_validate_looks_none_of_its_own_names_up(place, key):
    """``params`` was refused: "Parameter 'Speed' does not exist for COMP:base"."""
    from api.validate import build_validation_stack
    _registry, converter, validator = build_validation_stack()
    given = {"Speed": 2, "Size": [1, 2], "Mode": "hello"}
    for kind in ({}, {"type": "container", "family": "COMP"}):
        design = _design(_fx("a.tox", **{key: given}, **kind), place=place)
        report = validator.validate(converter.from_builder(design), "p")
        assert report.valid, [e.message for e in report.get_errors()]
        said = [w.message for w in report.get_warnings() if "fx" in w.message]
        assert len(said) == 1 and "have no effect" in said[0], said


# ---------------------------------------------------------------------------------------
# Ticket 267: which component is loaded
# ---------------------------------------------------------------------------------------

@AT
@pytest.mark.parametrize("wire", [("fx/out1", "null1"), ("fx/whatever", "null1"),
                                  ("fx", "null1"), ("noise1", "fx/in1"), ("noise1", "fx")])
def test_a_wrapper_with_any_wire_is_refused(tmp_path, tox, mode, place, wire):
    said = _refused(tmp_path / "out", _design(_fx(tox(WRAPPER)), wire, place=place), mode)
    assert "wrapper-style" in said and '{"subcompname": "fx"}' in said


@AT
def test_a_wrapper_without_wires_builds_and_is_said(tmp_path, tox, mode, place):
    _folder, built = _build(tmp_path / "out", _design(_fx(tox(WRAPPER)), place=place), mode)
    said, = built
    assert "wrapper-style" in said and '{"subcompname": "fx"}' in said


@AT
def test_the_wires_are_those_of_the_part_that_is_loaded(tmp_path, tox, mode, place):
    part = {"subcompname": "part"}
    for i, wires in enumerate(([("noise1", "fx"), ("fx", "null1")],
                               [("noise1", "fx/video"), ("fx/picture", "null1")])):
        design = _design(_fx(tox(PARTS), parameters=part), *wires, place=place)
        folder, built = _build(tmp_path / f"out{i}", design, mode)
        assert "\tvideo\n" in (folder / "fx.network").read_text(encoding="utf-8")
        assert "fx/picture\n" in (folder / "null1.n").read_text(encoding="utf-8")
        assert built == []
    for i, wire in enumerate((("noise1", "fx/in1"), ("fx/out1", "null1"))):
        said = _refused(tmp_path / f"no{i}",
                        _design(_fx(tox(PARTS), parameters=part), wire, place=place), mode)
        assert ("['video']" if i == 0 else "['picture']") in said


def test_a_part_in_a_part_and_the_root_by_its_own_name(tmp_path, tox):
    deep = _design(_fx(tox(PARTS), parameters={"subcompname": "part/deep"}),
                   ("fx/out1", "null1"))
    assert "['out9']" in _refused(tmp_path / "a", deep)
    root = _design(_fx(tox(PARTS), parameters={"subcompname": "both"}), ("fx/out1", "null1"))
    assert _build(tmp_path / "b", root)[1] == []


@AT
def test_a_part_the_file_does_not_hold(tmp_path, tox, mode, place):
    fx = _fx(tox(PARTS), parameters={"subcompname": "Part"})
    _folder, built = _build(tmp_path / "out", _design(fx, place=place), mode)
    said, = built
    assert "holds no component 'Part'" in said and "'part'" in said
    for i, wire in enumerate((("fx/out1", "null1"), ("noise1", "fx"))):
        assert "holds no component 'Part'" in _refused(
            tmp_path / f"no{i}", _design(fx, wire, place=place), mode)


@AT
def test_a_part_named_by_an_expression(tmp_path, tox, mode, place):
    fx = _fx(tox(PARTS), parameters={"subcompname": {"expr": "me.var('part')"}})
    folder, built = _build(tmp_path / "a", _design(fx, place=place), mode)
    line, = [x for x in _lines(folder) if x.startswith("subcompname")]
    assert line.split(" ")[1] in ("17", "49") and "me.var('part')" in line and "expr" not in line
    assert built == []
    folder, built = _build(tmp_path / "b", _design(fx, ("fx/out1", "null1"), place=place), mode)
    said, = built
    assert "is an expression" in said and "'fx/out1' -> 'null1'" in said
    assert "is an expression" in _refused(
        tmp_path / "c", _design(fx, ("noise1", "fx"), place=place), mode)


@pytest.mark.parametrize("value", ["part", {"value": "part"}, {"raw": "part"}], ids=str)
def test_the_part_in_each_form_of_a_value(tmp_path, tox, value):
    fx = _fx(tox(PARTS), parameters={"subcompname": value})
    folder, _built = _build(tmp_path / "out", _design(fx, ("fx/picture", "null1")))
    assert "subcompname 0 part" in _lines(folder)


@AT
def test_a_file_that_is_not_there(tmp_path, mode, place):
    fx = _fx("nowhere/fx.tox")
    _folder, built = _build(tmp_path / "a", _design(fx, place=place), mode)
    said, = built
    assert "was not found" in said and "empty" in said and "written without" not in said
    _folder, built = _build(tmp_path / "b", _design(fx, ("fx/out1", "null1"), place=place), mode)
    said, = built
    assert "was not found" in said and "'fx/out1' -> 'null1'" in said
    for i, wire in enumerate((("fx", "null1"), ("noise1", "fx/in1"))):
        assert "was not found" in _refused(tmp_path / f"no{i}", _design(fx, wire, place=place),
                                           mode)


def test_wires_nobody_checked_are_said_once_in_each_form():
    """A component that names its ``"parent"`` stands in the design's own list and is inside
    another one (ticket 97): its wires were named for both places."""
    fx = _fx("nowhere/fx.tox")
    ops = [{"name": "n", "type": "noise", "family": "TOP"}, fx,
           {"name": "t", "type": "null", "family": "TOP"}]
    g = {"name": "g", "type": "base", "family": "COMP"}
    wires = [("n", "fx/in1"), ("fx/out1", "t")]
    inside = {"operators": [{**g, "operators": ops,
                             "connections": [{"from": a, "to": b} for a, b in wires]}]}
    by_name = {"operators": [g, *({**op, "parent": "g"} for op in ops)],
               "connections": [{"from": f"g/{a}", "to": f"g/{b}"} for a, b in wires]}
    said = [[w for w in _checked(design)[1] if "were not checked" in w]
            for design in (inside, by_name)]
    assert len(said[0]) == len(said[1]) == 1
    assert "2 wire(s)" in said[0][0] and "2 wire(s)" in said[1][0]


def test_where_a_missing_file_is_looked_for(tmp_path):
    """Beside the ``.toe``. A ``.tox`` has no folder of its own: read in TouchDesigner, a
    relative path in it begins beside the project that is open."""
    for mode, place in (("toe", "the folder of p.toe"),
                        ("tox", "the folder of the project that loads p.tox")):
        said, = _build(tmp_path / mode, _design(_fx("nowhere/fx.tox")), mode)[1]
        assert f"(a relative one begins in {place})" in said


def _failed(kind):
    e = RuntimeError("the reason")
    e.kind = kind
    return e


@pytest.mark.parametrize("kind,unwired", [("expand_failed", 1), ("timeout", 1),
                                          ("tool_missing", 0)])
def test_a_file_that_cannot_be_read(tmp_path, tox, kind, unwired):
    """Without toeexpand nothing is known to be wrong, so it is said only beside a wire."""
    fx = _fx(tox(_failed(kind)))
    _folder, built = _build(tmp_path / "a", _design(fx))
    assert len(built) == unwired and all("the reason" in w for w in built)
    _folder, built = _build(tmp_path / "b", _design(fx, ("fx/out1", "null1")))
    said, = built
    assert "the reason" in said and "'fx/out1' -> 'null1'" in said


@AT
def test_an_out_op_it_does_not_have_into_a_component(tmp_path, tox, mode, place):
    """Finding R70: into an operator it was refused, into a component of the design not."""
    fx = _fx(tox(PLAIN))
    c = {"name": "c", "type": "base", "family": "COMP",
         "operators": [{"name": "in1", "type": "in", "family": "TOP"}]}
    for out_op, right in (("out1", True), ("nope", False)):
        design = _design(fx, (f"fx/{out_op}", "c/in1"), place=place)
        (design if place == "top" else (design.get("operators") or design["containers"])[0])[
            "operators"].append(c)
        if right:
            _build(tmp_path / out_op, design, mode)
        else:
            assert "no out op named 'nope'" in _refused(tmp_path / out_op, design, mode)


@AT
@pytest.mark.parametrize("off", [False, 0, "off"])
def test_the_design_says_whether_the_file_is_loaded(tmp_path, tox, mode, place, off):
    design = _design(_fx(tox(PLAIN), parameters={"enableexternaltox": off}), place=place)
    folder, built = _build(tmp_path / "out", design, mode)
    line, = [x for x in _lines(folder) if x.startswith("enableexternaltox")]
    assert line in ("enableexternaltox 0 off", "enableexternaltox 0 0")
    said, = built
    assert "does not load" in said and said in _checked(design)[1]


@pytest.mark.parametrize("value,off", [("no", False), ("maybe", False), ({"raw": "no"}, False),
                                       (0.5, True), ("false", True), ("", True)], ids=str)
def test_a_switch_is_off_where_touchdesigner_reads_it_as_off(tmp_path, tox, value, off):
    """Read in 2025.33550 (ticket 247): a word that is none of its two changes no switch, and
    a number below 1 is off. The sentence says what the written line does."""
    design = _design(_fx(tox(PLAIN), parameters={"enableexternaltox": value}))
    _folder, built = _build(tmp_path / "out", design)
    for said in (built, _checked(design)[1]):
        assert bool([w for w in said if "does not load" in w]) is off, said


def _switch_line(folder):
    """The constant in the finished line of the link's switch, None without a line."""
    lines = [x.split(" ", 2) for x in _lines(folder) if x.startswith("enableexternaltox ")]
    assert len(lines) < 2 and all(mode == "0" for _name, mode, _value in lines)
    return lines[0][2] if lines else None


@pytest.mark.parametrize("value", [
    True, False, 0, 1, 0.5, 2, -1, "0", "1", "", "on", "off", "On", "OFF", "true", "False", "yes",
    "no", "No", "maybe", {"raw": "no"}, {"raw": "off"}, {"value": False}], ids=str)
def test_what_is_said_of_the_switch_is_what_its_line_does(tmp_path, tox, value):
    """The sentence is made from the design, TouchDesigner reads the line. A step that writes
    a word another way has to be asked by ``loaded_component._switched_off`` as well."""
    design = _design(_fx(tox(PLAIN), parameters={"enableexternaltox": value}))
    folder, built = _build(tmp_path / "out", design)
    line = _switch_line(folder)         # without one the switch is as on a new Base COMP: on
    off = line is not None and loaded_component.reads_as_off(line)
    for said in (built, _checked(design)[1]):
        assert bool([w for w in said if "does not load" in w]) is off, (line, said)


def _by_parameter(path, **kw):
    """``fx``, a Base COMP that names the file in its own parameter."""
    given = {key: dict(kw.pop(key)) for key in ("parameters", "params") if key in kw}
    return {"name": "fx", "type": "base", "family": "COMP", **kw, **given,
            "parameters": {"externaltox": path, **given.get("parameters", {})}}


@pytest.mark.requires_kb
@AT
def test_a_word_that_is_neither_on_nor_off_is_said_in_both_forms(tmp_path, tox, mode, place):
    """The field was silent: the component is loaded, and nothing said the word did nothing."""
    path, said = tox(PLAIN), []
    for i, form in enumerate((_fx, _by_parameter)):
        design = _design(form(path, parameters={"enableexternaltox": "no"}), place=place)
        folder, built = _build(tmp_path / f"out{i}", design, mode)
        assert _switch_line(folder) == "no"
        said.append([w for w in built if "neither on nor off" in w])
    assert len(said[0]) == 1 and said[0] == said[1]
    assert f"'{_at(place)}'" in said[0][0] and "leaves it as on a new operator" in said[0][0]


@pytest.mark.requires_kb
def test_of_a_loaded_component_only_the_link_is_looked_at(tmp_path, tox):
    """Every other value is replaced or its own, and that is said already."""
    design = _design(_fx(tox(PLAIN), parameters={
        "reloadcustom": "maybe", "w": "wide", "display": "maybe", "Scale": "maybe"}))
    built = _build(tmp_path / "out", design)[1]
    assert [w for w in built if "neither on nor off" in w and "'reloadcustom'" in w]
    assert len(built) == 2 and [w for w in built if "have no effect" in w]


@AT
@pytest.mark.parametrize("off", [False, "off"])
def test_the_built_file_with_the_link_off(tmp_path, tox, mode, place, off):
    """Not refused, since nothing is loaded; but "until it is switched on" was all it said."""
    path = tox(PLAIN)
    own = _design(_fx(f"p.{mode}", parameters={"enableexternaltox": off}), place=place)
    said, = [w for w in _build(tmp_path / "out", own, mode)[1] if "does not load" in w]
    assert f"the new p.{mode} would load itself" in said and "another project_name" in said
    other = _design(_fx(path, parameters={"enableexternaltox": off}), place=place)
    said, = [w for w in _build(tmp_path / "other", other, mode)[1] if "does not load" in w]
    assert "itself" not in said


# ---------------------------------------------------------------------------------------
# The file named by the component's own parameter: "parameters": {"externaltox": ...}
# ---------------------------------------------------------------------------------------

def _lost(said):
    return [w for w in said if "have no effect" in w]


@AT
@pytest.mark.parametrize("key", ["parameters", "params"])
def test_values_beside_the_parameter_are_lost_too(tmp_path, tox, mode, place, key):
    path = tox(PLAIN)
    design = _design(_by_parameter(path, **{key: {"w": 300, "Scale": 1.5}},
                                   customPars=[DECLARED[1]]), place=place)
    _folder, built = _build(tmp_path / "out", design, mode)
    said, = _lost(built)
    assert said.startswith(f"'{_at(place)}' loads '{path}'") and "['Scale', 'w']" in said
    assert _lost(_checked(design)[1]) == [said]
    report = ComponentSourceValidator().validate(copy.deepcopy(design))
    assert _lost(w.message for w in report.warnings) == [said]


@pytest.mark.parametrize("params", [
    {}, {"savebackup": False}, {"w": 1, "reloadbuiltin": False}, {"w": 1, "enableexternaltox": 0},
    {"w": 1, "externaltox": ""}, {"w": 1, "externaltox": {"value": "", "mode": "constant"}}],
    ids=str)
def test_nothing_is_lost_beside_the_parameter(tmp_path, tox, params):
    design = _design(_by_parameter(tox(PLAIN), parameters=params))
    assert not _lost(_build(tmp_path / "out", design)[1] + _checked(design)[1])


def test_a_component_with_operators_and_the_parameter(tmp_path, tox):
    """A component that brings its own content until the file is there: the same."""
    fx = _by_parameter(tox(PLAIN), parameters={"w": 300}, operators=[
        {"name": "inside", "type": "null", "family": "TOP"}])
    said, = _lost(_build(tmp_path / "out", _design(fx))[1])
    assert "['w']" in said and _lost(_checked(_design(fx))[1]) == [said]
    fx["parameters"]["enableexternaltox"] = False       # what it brings is what is there
    assert not [w for w in _build(tmp_path / "off", _design(fx))[1] + _checked(_design(fx))[1]
                if "no effect" in w or "does not load" in w]


def test_the_parameter_as_an_expression(tmp_path, tox):
    tox(PLAIN)
    design = _design(_by_parameter({"expr": "me.name + '.tox'"}, parameters={"w": 300}))
    said, = _lost(_build(tmp_path / "out", design)[1])
    assert "me.name + '.tox'" in said and _lost(_checked(design)[1]) == [said]


@pytest.mark.requires_kb
def test_a_parameter_of_its_type_is_no_name_of_its_own(tmp_path, tox):
    """The build writes ``Scale`` as the ``scale`` a Geometry COMP has, so "reloadbuiltin" is
    the switch that keeps it."""
    fx = {**_by_parameter(tox(PLAIN), parameters={"Scale": 2}), "type": "geometry"}
    said, = _lost(_build(tmp_path / "out", _design(fx))[1])
    assert "['scale']" in said and "reloadbuiltin" in said and "reloadcustom" not in said
    assert _lost(_checked(_design(fx))[1]) == [said]


def test_it_is_loaded_when_the_design_says_nothing(tmp_path, tox):
    folder, built = _build(tmp_path / "out", _design(_fx(tox(PLAIN))))
    assert [x for x in _lines(folder) if x.startswith("enable")] == ["enableexternaltox 0 on"]
    assert built == []


@AT
def test_two_components_on_one_operator(tmp_path, tox, mode, place):
    design = _design(_fx(tox(PLAIN), palette="glow"), place=place)
    said = _refused(tmp_path / "out", design, mode)
    assert 'gives both "palette"' in said
    with pytest.raises(ValueError, match='gives both "palette"'):
        _checked(design)
    for i, nothing in enumerate(("", None)):
        _build(tmp_path / f"ok{i}", _design(_fx(tox(PLAIN), palette=nothing), place=place), mode)


@pytest.mark.parametrize("place", PLACES)
def test_td_validate_says_which_wires_it_did_not_check(tox, place):
    """Finding R125 (e): it said so of the top level only."""
    design = _design(_fx(tox(PLAIN)), ("noise1", "fx/in1"), ("fx/out1", "null1"), place=place)
    _errors, checked = _checked(design)
    said, = [w for w in checked if "were not checked" in w]
    assert said.startswith(f"'{_at(place)}' loads ") and "2 wire(s)" in said
    assert "'noise1' -> 'fx/in1'" in said and "'fx/out1' -> 'null1'" in said


# ---------------------------------------------------------------------------------------
# The In op an advice names
# ---------------------------------------------------------------------------------------

@AT
@pytest.mark.parametrize("wire,number", [(("noise1", "fx"), None), (("noise1", "fx/nope"), None),
                                         (("noise1", "fx"), 1), (("noise1", "fx"), 7)])
def test_the_advice_names_an_in_op_of_the_wires_family(tmp_path, tox, mode, place, wire, number):
    design = _design(_fx(tox(TWO_FAMILIES)), wire, place=place)
    if number is not None:
        (design if place == "top" else (design.get("operators") or design["containers"])[0])[
            "connections"][0]["to_input"] = number
    said = _refused(tmp_path / "out", design, mode)
    assert '"to": "' in said and '/video"' in said and '/a_sound"' not in said


@pytest.mark.parametrize("place", PLACES)
def test_the_advice_is_the_same_in_td_validate(tmp_path, registry, place):
    registry["components"]["two"] = _registered(
        harvest={"method": "offline_manifest"},
        inputs=[{"index": 0, "in_op": "a_sound", "family": "CHOP"},
                {"index": 1, "in_op": "video", "family": "TOP"}])
    design = _design({"name": "fx", "palette": "two"}, ("noise1", "fx"), place=place)
    said = _refused(tmp_path / "out", design)
    assert '/video"' in said and '/a_sound"' not in said
    try:
        checked = " ".join(_checked(design)[0])
    except ValueError as e:         # below the top level the converter refuses it
        checked = str(e)
    assert '/video"' in checked and '/a_sound"' not in checked


def test_the_advice_for_a_component_of_the_design(tmp_path):
    c = {"name": "fx", "type": "base", "family": "COMP", "operators": [
        {"name": "a_sound", "type": "in", "family": "CHOP"},
        {"name": "video", "type": "in", "family": "TOP"}]}
    said = _refused(tmp_path / "out", _design(c, ("noise1", "fx")))
    assert '"to": "fx/video"' in said


# ---------------------------------------------------------------------------------------
# A registered component: its entry and its file
# ---------------------------------------------------------------------------------------

def _entry(path):
    return _registered(source="project", tox_path=path.as_posix(),
                       harvest={"method": "offline_manifest", "date": "2026-12-24"},
                       file=component_registry.file_stamp(path))


def _palette(place="top"):
    return _design({"name": "fx", "palette": "mine"}, ("fx/out1", "null1"), place=place)


@AT
def test_a_file_that_changed_since_it_was_registered(tmp_path, registry, mode, place):
    path = tmp_path / "mine.tox"
    path.write_bytes(b"as it was")
    registry["components"]["mine"] = _entry(path)
    assert not [w for w in _build(tmp_path / "a", _palette(place), mode)[1]
                + _checked(_palette(place))[1] if "registered" in w]
    path.write_bytes(b"as it is now")
    _folder, built = _build(tmp_path / "b", _palette(place), mode)
    said, = [w for w in built if "has changed since it was registered" in w]
    assert "register_component" in said
    assert any("has changed since it was registered" in w for w in _checked(_palette(place))[1])


def test_the_same_size_and_another_content(tmp_path, registry):
    import os
    path = tmp_path / "mine.tox"
    path.write_bytes(b"1234")
    registry["components"]["mine"] = _entry(path)
    os.utime(path, ns=(1, 1))               # a copy: another time, the same content
    assert component_registry.registry_notes("mine", "fx", registry) == []
    path.write_bytes(b"4321")
    os.utime(path, ns=(2, 2))
    assert len(component_registry.registry_notes("mine", "fx", registry)) == 1


@AT
def test_a_registered_file_that_is_gone(tmp_path, registry, mode, place):
    path = tmp_path / "mine.tox"
    path.write_bytes(b"as it was")
    registry["components"]["mine"] = _entry(path)
    path.unlink()
    _folder, built = _build(tmp_path / "a", _palette(place), mode)
    said, = [w for w in built if "is not there" in w]
    assert said in _checked(_palette(place))[1]


@pytest.mark.parametrize("change", [{"file": None}, {"file": "x"}, {"file": {"size": "x"}},
                                    {"tox_path": "tox/mine.tox"}, {"tox_path": ""},
                                    {"source": "derivative"}], ids=str)
def test_an_entry_that_cannot_be_compared_says_nothing(tmp_path, registry, change):
    """Older entries have no stamp; a relative path begins at the project."""
    path = tmp_path / "mine.tox"
    path.write_bytes(b"as it was")
    registry["components"]["mine"] = {**_entry(path), **change}
    path.write_bytes(b"as it is now")
    assert component_registry.registry_notes("mine", "fx", registry) == []


def test_a_component_in_the_users_palette_folder(tmp_path, registry, monkeypatch):
    monkeypatch.setenv("TD_USER_PALETTE_DIR", str(tmp_path))
    path = tmp_path / "mine.tox"
    path.write_bytes(b"as it was")
    registry["components"]["mine"] = {**_entry(path), "source": "user", "tox_path": "mine.tox"}
    assert component_registry.registry_notes("mine", "fx", registry) == []
    path.unlink()
    assert "is not there" in component_registry.registry_notes("mine", "fx", registry)[0]
    monkeypatch.setenv("TD_USER_PALETTE_DIR", str(tmp_path / "another"))
    assert component_registry.registry_notes("mine", "fx", registry) == []


@AT
def test_a_damaged_entry_under_the_name_of_a_shipped_one(tmp_path, monkeypatch, mode, place):
    """Finding R133: TouchDesigner's own component was loaded in its place, unsaid."""
    merged = component_registry.merge_registries(
        {"components": {"glow": _registered()}},
        {"components": {"glow": {"source": "project", "inputs": ["in1"]}}})
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: merged)
    design = _design({"name": "fx", "palette": "glow"}, place=place)
    _folder, built = _build(tmp_path / "out", design, mode)
    said, = built
    assert "was left out because" in said and said in _checked(design, merged)[1]


def test_a_registry_file_nobody_can_read(tmp_path):
    shipped, mine = tmp_path / "shipped.json", tmp_path / "mine.json"
    shipped.write_text('{"components": {"glow": {"source": "derivative", "tox_path": "a.tox", '
                       '"inputs": [], "outputs": []}}}', encoding="utf-8")
    mine.write_text('{"components": {', encoding="utf-8")
    merged = component_registry.load_registry(shipped, mine)
    said, = component_registry.registry_notes("glow", "fx", merged)
    assert "could not be read" in said and "mine.json" in said
    assert "could not be read" in component_registry.unknown_component_message("x", merged)
    # an editor's mark at the start is no damage
    mine.write_bytes(b"\xef\xbb\xbf" + b'{"components": {}}')
    merged = component_registry.load_registry(shipped, mine)
    assert component_registry.registry_notes("glow", "fx", merged) == []


# ---------------------------------------------------------------------------------------
# What is inside a file
# ---------------------------------------------------------------------------------------

def test_the_connectors_of_every_component_in_a_file():
    inside = component_manifest.components_inside(PARTS)
    assert inside["root"] == "both"
    names = {path: ([d["name"] for d in c["inputs"]], [d["name"] for d in c["outputs"]])
             for path, c in inside["components"].items()}
    assert names == {"": (["in1"], ["out1"]), "part": (["video"], ["picture"]),
                     "part/deep": ([], ["out9"])}
    assert component_manifest.components_inside(_net("x", ("a", "TOP:in"))) == {}
