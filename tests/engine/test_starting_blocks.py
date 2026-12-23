"""Ticket 102: a design that names no item of a list gets the blocks a new operator starts with.

A Line POP made in TouchDesigner has two points, at (0, 0, 0) and (1, 1, 0). A Point POP
and a Primitive POP have one point, a Layer Mix TOP one layer. An operator loaded from a
built file whose design named none had neither the list nor its parameters (measured on
23 December 2026, TouchDesigner 2025.33550, ticket 92: both read one call after the
operator was made).

The KB build records the number of blocks on the operator's record as
``starts_with_blocks`` ({"pt": 2}), and where a field of a block starts on the field's
parameter as ``starts_at``. Where the KB in use has both, the builders write the list as
if the design had named it. Nothing here is typed into the builder: a KB that says three
points gets three.

The KB is a small one of the test's own, handed to the code: the KB that CI pins has no
such field. KB-free but for the tests marked ``requires_kb``: a build that writes a
parameter of the design reads the KB's parameter lists.
"""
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

from core import item_lists  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402


class _TheModule:
    """``core/starting_values.py`` as the builders hold it (``bridge._STARTS``), looked up
    when a test runs."""

    def __getattr__(self, name):
        return getattr(bridge._STARTS, name)


starts = _TheModule()


def _p(code, default, start=None):
    record = {"code": code, "default": default}
    if start is not None:
        record["starts_at"] = start
    return record


def _op(name, token, blocks, *parameters):
    record = {"type": "operator", "name": name, "family": name.rsplit(" ", 1)[1],
              "build_token": token, "parameters": list(parameters)}
    if blocks is not None:
        record["starts_with_blocks"] = blocks
    return record


# The four operators as ticket 92 measured them, and one without a list.
KB = {
    "metadata": {"td_build": "099.2025.33550", "starts_measured_on": "099.2025.33550"},
    "operators": [
        _op("Line POP", "POP:line", {"attr": 1, "pt": 2},
            _p("pt0posx", 0.0), _p("pt1posx", 0.0, {"val": 1.0}),
            _p("pt1posy", 0.0, {"val": 1.0}), _p("pt1posz", 0.0)),
        _op("Point POP", "POP:point", {"attr": 1, "pt": 1}, _p("pt0posx", 0.0)),
        _op("Primitive POP", "POP:primitive", {"attr": 1, "prim": 1, "pt": 1}),
        _op("Layer Mix TOP", "TOP:layermix", {"lay": 1}, _p("lay0top", "")),
        _op("Constant CHOP", "CHOP:constant", {"const": 1}),
        _op("Lag CHOP", "CHOP:lag", None, _p("timeslice", False, {"val": True})),
    ],
}

POINTS_CPARM = '''?
pages 1 Points
202379544 pt Point Points 0
235942657 pt:pt0pos Position 2 0 "" "" 2 0 "" "" 2 0 "" "" Points 1
?
'''
ITEM = "67108928 "          # how the builder writes the value of a list item
ORIGIN = {"pt0posx": ITEM + "0", "pt0posy": ITEM + "0", "pt0posz": ITEM + "0"}
NEW = {
    "POP:line": {**ORIGIN, "pt1posx": ITEM + "1.0", "pt1posy": ITEM + "1.0",
                 "pt1posz": ITEM + "0"},
    "POP:point": ORIGIN,
    "POP:primitive": ORIGIN,
    "TOP:layermix": {"lay0top": ITEM + '""', "lay0bypass": ITEM + "off"},
}


def _changed(kb, **edits):
    """The KB with other blocks ({"Point POP": {"pt": 3}}; None takes the field away)."""
    kb = copy.deepcopy(kb)
    for record in kb["operators"]:
        if record["name"] in edits:
            record.pop("starts_with_blocks", None)
            if edits[record["name"]] is not None:
                record["starts_with_blocks"] = edits[record["name"]]
    return kb


def _without_the_fields(kb):
    kb = _changed(kb, **{record["name"]: None for record in kb["operators"]})
    kb["metadata"].pop("starts_measured_on", None)
    for record in kb["operators"]:
        for parameter in record["parameters"]:
            parameter.pop("starts_at", None)
    return kb


def _use(monkeypatch, folder, kb):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "operators.json"
    path.write_text(json.dumps(kb), encoding="utf-8")
    monkeypatch.setattr(bridge._STARTS, "kb_source", lambda: path)
    return path


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """The small KB as the KB in use."""
    return _use(monkeypatch, tmp_path / "kb", KB)


@pytest.fixture
def old_kb(tmp_path, monkeypatch):
    """The same KB before the fields existed: what CI pins and what is published today."""
    return _use(monkeypatch, tmp_path / "kb_old", _without_the_fields(KB))


def _build(tmp_path, design, tox):
    """Build up to the collapse step: (the builder, the folder of the top level)."""
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
    before = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    assert design == before, "the builder wrote into the caller's design"
    return b, tmp_path / ("p.tox.dir/p" if tox else "p.toe.dir/project1")


def _parm(top, rel) -> dict:
    """{parameter: the rest of its line}; a parameter written twice fails here."""
    out = {}
    for line in (top / f"{rel}.parm").read_text(encoding="utf-8").split("\n"):
        if line and line != "?":
            name, _, rest = line.partition(" ")
            assert name not in out, f"{name} is written twice in {rel}.parm"
            out[name] = rest
    return out


def _items(top, rel) -> dict:
    return {k: v for k, v in _parm(top, rel).items() if k.startswith(("pt", "lay"))}


def _files(folder) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _node(name, kind, **more):
    return {"name": name, "type": kind, **more}


BOTH = pytest.mark.parametrize("tox", [True, False], ids=["tox", "toe"])
FOUR = {"line1": "POP:line", "point1": "POP:point", "prim1": "POP:primitive",
        "mix1": "TOP:layermix"}
DESIGN = {"operators": [_node(name, token) for name, token in FOUR.items()]}


# --------------------------------------------------------------------------------------
# What is read from the KB
# --------------------------------------------------------------------------------------

def test_the_blocks_are_read_by_token():
    got = starts.read(KB)
    assert got.blocks == {"POP:line": {"attr": 1, "pt": 2}, "POP:point": {"attr": 1, "pt": 1},
                          "POP:primitive": {"attr": 1, "prim": 1, "pt": 1},
                          "TOP:layermix": {"lay": 1}, "CHOP:constant": {"const": 1}}
    # where a field of a block starts: not a line of its own (ticket 101 leaves it out)
    assert got.items == {"POP:line": {"pt1posx": 1.0, "pt1posy": 1.0}}
    assert got.left_out["POP:line"] == {"pt1posx": starts.ITEM, "pt1posy": starts.ITEM}
    assert got.values == {"CHOP:lag": {"timeslice": (True, None)}}


def test_a_kb_without_the_field_names_no_block(tmp_path):
    assert starts.read(_without_the_fields(KB)).blocks == {}
    path = tmp_path / "operators.json"
    path.write_text(json.dumps(_without_the_fields(KB)), encoding="utf-8")
    assert starts.blocks("POP:line", {}, path) == (None, [])
    assert starts.blocks("POP:line", {}, tmp_path / "no such file.json") == (None, [])


def test_a_kb_with_blocks_and_no_starting_value_is_read_from_its_file(tmp_path):
    only = copy.deepcopy(KB)
    for record in only["operators"]:
        for parameter in record["parameters"]:
            parameter.pop("starts_at", None)
    path = tmp_path / "operators.json"
    path.write_text(json.dumps(only), encoding="utf-8")
    assert starts.load(path).blocks["POP:point"] == {"attr": 1, "pt": 1}
    assert starts.blocks("POP:point", {}, path)[1] == [
        ("pt0posx", 0), ("pt0posy", 0), ("pt0posz", 0)]


@pytest.mark.parametrize("blocks", [
    None, [], "2", 2, {"pt": "2"}, {"pt": 2.0}, {"pt": True}, {"pt": 0}, {"pt": -1},
    {"pt": None}, {2: 1},
], ids=repr)
def test_an_entry_that_is_no_count_is_left_out_and_never_stops_a_build(blocks):
    kb = _changed(KB, **{"Point POP": blocks})
    assert "pt" not in starts.read(kb).blocks.get("POP:point", {})
    assert starts.blocks("POP:point", {}, kb) == (None, [])
    assert starts.blocks("POP:line", {}, kb)[0] == POINTS_CPARM      # the others stay


def test_the_first_record_of_a_token_counts():
    kb = copy.deepcopy(KB)
    kb["operators"].append(_op("Point POP", "POP:point", {"pt": 9}))
    assert starts.read(kb).blocks["POP:point"] == {"attr": 1, "pt": 1}


@pytest.mark.parametrize("start", [
    {"expr": "me.digits"}, {"val": 1.0, "expr": "me.digits"}, {"val": [1, 2]}, {"val": None},
    {"val": "a\nb"}, {"val": "./in1", "points_at": "own_operators"}, 5, {},
], ids=repr)
def test_a_field_that_starts_at_no_plain_value_keeps_the_whole_list_back(start):
    """A block is written whole or not at all: one line cannot say an expression's block
    is new, and a wrong point is worse than the list TouchDesigner makes itself."""
    kb = copy.deepcopy(KB)
    kb["operators"][0]["parameters"][1]["starts_at"] = start           # Line POP pt1posx
    assert starts.read(kb).items["POP:line"]["pt1posx"] is None
    assert starts.blocks("POP:line", {}, kb) == (None, [])
    assert starts.blocks("POP:point", {}, kb)[0] == POINTS_CPARM


# --------------------------------------------------------------------------------------
# The list a new operator starts with (core/item_lists.py)
# --------------------------------------------------------------------------------------

def test_the_starting_list_has_the_count_and_the_values_it_is_given():
    cparm, values = item_lists.starting("POP:line", {}, {"pt": 2},
                                        {"pt1posx": 1.0, "pt1posy": 1.0})
    assert cparm == POINTS_CPARM
    assert values == [("pt0posx", 0), ("pt0posy", 0), ("pt0posz", 0),
                      ("pt1posx", 1.0), ("pt1posy", 1.0), ("pt1posz", 0)]
    # nothing about a Line POP is known here: another measurement gives another list
    assert item_lists.starting("POP:line", {}, {"pt": 1}, {})[1] == [
        ("pt0posx", 0), ("pt0posy", 0), ("pt0posz", 0)]
    assert item_lists.starting("POP:point", {}, {"pt": 3}, {"pt2posx": 7.5})[1][6:] == [
        ("pt2posx", 7.5), ("pt2posy", 0), ("pt2posz", 0)]
    cparm, values = item_lists.starting("TOP:layermix", {}, {"lay": 2}, {})
    assert "lay:lay0top" in cparm and "lay:lay0bypass" in cparm
    assert values == [("lay0top", ""), ("lay0bypass", "off"),
                      ("lay1top", ""), ("lay1bypass", "off")]


@pytest.mark.parametrize("td_type, blocks", [
    ("CHOP:constant", {"const": 1}),      # a sequence TouchDesigner makes with the operator
    ("POP:line", {"attr": 1}), ("POP:line", {}), ("POP:line", None),
    ("TOP:layermix", {"pt": 1}), ("POP:point", {"lay": 1}), ("", {"pt": 1}),
    ("POP:line", {"pt": 0}), ("POP:line", {"pt": True}), ("POP:line", {"pt": 2.0}),
    ("POP:line", {"pt": item_lists.MAX_ITEMS + 1}),
])
def test_no_starting_list_where_the_operator_has_none_or_the_count_is_none(td_type, blocks):
    assert item_lists.starting(td_type, {}, blocks, {}) == (None, [])


def test_the_fields_of_a_starting_point_follow_the_operators_settings():
    cparm, values = item_lists.starting(
        "POP:line", {"attr0name": "color", "multiplelinestrips": True}, {"pt": 1}, {})
    assert "pt:pt0linebreak" in cparm and "pt:pt0color" in cparm
    assert values == [("pt0linebreak", "off"), ("pt0posx", 0), ("pt0posy", 0), ("pt0posz", 0),
                      ("pt0colorr", 1), ("pt0colorg", 1), ("pt0colorb", 1), ("pt0colora", 1)]
    # as a design that names the point gets it
    named = item_lists.take("POP:line", {"attr0name": "color", "multiplelinestrips": True,
                                         "pt": 1}, "l1")
    assert named[0] == cparm and named[2][:len(values)] == values


@pytest.mark.parametrize("td_type, params", [
    ("POP:line", {"pt0posx": 1}),                              # the design's own list
    ("POP:line", {"pt": 3}),
    ("POP:line", {"multiplelinestrips": {"expr": "me.digits"}}),     # only TouchDesigner knows
    ("POP:line", {"interpmethod": "B-Spline"}),                # a label: cannot be judged
    ("POP:line", {"Multiple Line Strips": True}),              # a setting given by its label
    ("POP:line", {"attr0name": {"expr": "'color'"}}),
    ("POP:line", {"attr0customname": "glow", "attr0type": "matrix"}),    # storage not known
    ("POP:line", {"attr0customname": "divs", "divmethod": "defpersegment"}),   # a name twice
    ("POP:line", {"attr0name": "color", "attr1customname": "colorr"}),    # one name, two fields
    ("POP:point", {"createp": False}),                         # a point without a field
])
def test_no_starting_list_where_the_fields_cannot_be_told(td_type, params):
    """The file is then as before, and the list is TouchDesigner's to make."""
    assert item_lists.starting(td_type, params, {"pt": 2}, {}) == (None, [])


LAYER = [("lay0top", ""), ("lay0bypass", "off")]


@pytest.mark.parametrize("params", [
    {},
    {"size": "outputres", "operand": "over"},
    {"enablet": False, "enableopac": "off", "enablecrop": 0},
    {"scalemode": "off", "prefit": "fill", "extend": "hold"},
], ids=repr)
def test_a_starting_layer_where_no_setting_gives_a_layer_more_fields(params):
    assert item_lists.starting("TOP:layermix", params, {"lay": 1}, {})[1] == LAYER


@pytest.mark.parametrize("params", [
    *({name: True} for name in ("enablecrop", "enablejust", "enabler", "enablet", "enablep",
                                "enableopac", "enablebright", "enablelevels")),
    {"scalemode": "uniform"}, {"scalemode": "xy"},
    {"prefit": "prefitperlayer"}, {"extend": "extperlayer"}, {"operand": "opperlayer"},
    {"enablet": {"expr": "me.digits"}},          # only TouchDesigner knows
    {"operand": {"expr": "'over'"}},
    {"operand": 0},                              # a number: the menu's first word is per layer
    {"operand": "Per Layer"},                    # a label: cannot be judged
    {"Enable Translate": True},                  # a setting given by its label
], ids=repr)
def test_no_starting_layer_where_a_setting_gives_a_layer_more_fields(params):
    """TouchDesigner's own saved example (layermixTOP.tox of 2025.33550, saved by build
    2025.33450) lists a layer's scale, translate and opacity fields in the .cparm when
    those settings are on. The builder holds the two fields every layer has, and writes no
    list it cannot write whole."""
    assert item_lists.starting("TOP:layermix", params, {"lay": 1}, {}) == (None, [])


# --------------------------------------------------------------------------------------
# What the builders write
# --------------------------------------------------------------------------------------

@BOTH
def test_each_of_the_four_holds_the_blocks_of_a_new_operator(tmp_path, kb, tox):
    b, top = _build(tmp_path, copy.deepcopy(DESIGN), tox)
    for name, token in FOUR.items():
        assert _items(top, name) == NEW[token], name
    for name in ("line1", "point1", "prim1"):
        assert (top / f"{name}.cparm").read_text(encoding="utf-8") == POINTS_CPARM
    layers = (top / "mix1.cparm").read_text(encoding="utf-8")
    assert "lay:lay0top" in layers and "lay:lay0bypass" in layers
    assert not [w for w in b.build_warnings if "addpts" in w or "left out" in w]


@BOTH
def test_a_kb_without_the_field_builds_byte_for_byte_as_before(tmp_path, old_kb, tox,
                                                              monkeypatch):
    design = {"operators": DESIGN["operators"] + [
        _node("geo1", "COMP:geo", operators=[_node("line2", "POP:line")])]}
    _, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    assert not list(top.rglob("*.cparm"))
    monkeypatch.setattr(bridge._STARTS, "blocks", lambda *a, **k: (None, []))  # before the step
    _, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    assert _files(top.parent) == _files(was.parent)


@BOTH
def test_only_the_files_of_the_four_change(tmp_path, kb, tox, monkeypatch):
    design = {"operators": DESIGN["operators"] + [
        _node("const1", "CHOP:constant"), _node("noise1", "TOP:noise"),
        _node("table1", "DAT:table")]}
    _, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    now = _files(top.parent)
    monkeypatch.setattr(bridge._STARTS, "blocks", lambda *a, **k: (None, []))
    _, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    before = _files(was.parent)
    lead = top.relative_to(top.parent).as_posix()
    changed = {k for k in set(now) | set(before) if now.get(k) != before.get(k)}
    cparm = {f"{lead}/{name}.cparm" for name in FOUR}
    assert set(now) - set(before) == cparm
    # the tables of contents list the new files; nothing else differs
    assert {k for k in changed if not k.endswith(".toc")} == cparm | {
        f"{lead}/{name}.parm" for name in FOUR}


@BOTH
def test_at_every_depth(tmp_path, kb, tox):
    design = {"operators": [_node("geo1", "COMP:geo", operators=[
        _node("line1", "POP:line"),
        _node("base1", "COMP:base", operators=[_node("mix1", "TOP:layermix")])])]}
    _, top = _build(tmp_path, design, tox)
    assert _items(top, "geo1/line1") == NEW["POP:line"]
    assert (top / "geo1/line1.cparm").read_text(encoding="utf-8") == POINTS_CPARM
    assert _items(top, "geo1/base1/mix1") == NEW["TOP:layermix"]


@BOTH
def test_the_count_and_the_values_are_the_kbs(tmp_path, monkeypatch, tox):
    """A KB that measured three points with the third elsewhere gets exactly that."""
    other = _changed(KB, **{"Point POP": {"pt": 3}, "Line POP": {"pt": 1}})
    other["operators"][1]["parameters"].append(_p("pt2posy", 0.0, {"val": -2.5}))
    _use(monkeypatch, tmp_path / "kb", other)
    _, top = _build(tmp_path, copy.deepcopy(DESIGN), tox)
    assert _items(top, "line1") == ORIGIN
    assert _items(top, "point1") == {
        **ORIGIN, "pt1posx": ITEM + "0", "pt1posy": ITEM + "0", "pt1posz": ITEM + "0",
        "pt2posx": ITEM + "0", "pt2posy": ITEM + "-2.5", "pt2posz": ITEM + "0"}


@BOTH
def test_a_second_build_of_one_design_is_the_same(tmp_path, kb, tox):
    _, first = _build(tmp_path / "a", copy.deepcopy(DESIGN), tox)
    _, second = _build(tmp_path / "b", copy.deepcopy(DESIGN), tox)
    assert _files(first.parent) == _files(second.parent)


# --- a design that names blocks gets exactly its own ------------------------------------

NAMED = [
    ("POP:line", {"pt0posx": 3}),                       # still two points, as before
    ("POP:line", {"pt": 4}),
    ("POP:line", {"pt2pos": [1, 2, 3], "attr0name": "color", "pt0color": [1, 0, 0]}),
    ("POP:point", {"pt2posx": 5}),
    ("POP:point", {"pt0pos": [0, 0, 0]}),
    ("POP:primitive", {"addpts": True, "pt1posy": 2}),
    ("TOP:layermix", {"lay0top": "noise1", "lay1bypass": True, "size": "outputres"}),
    ("TOP:layermix", {"lay": 3, "size": "outputres"}),
]


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("token, parameters", NAMED, ids=[repr(p) for _, p in NAMED])
def test_a_design_that_names_blocks_gets_exactly_its_own(tmp_path, monkeypatch, tox, token,
                                                         parameters):
    design = {"operators": [_node("noise1", "TOP:noise"),
                            _node("op1", token, parameters=parameters)]}
    _use(monkeypatch, tmp_path / "kb", KB)
    b, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    _use(monkeypatch, tmp_path / "kb_old", _without_the_fields(KB))
    was_b, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    assert _files(top.parent) == _files(was.parent)
    assert b.build_warnings == was_b.build_warnings


@pytest.mark.requires_kb
@BOTH
def test_the_built_list_is_the_one_a_design_gets_that_names_it(tmp_path, monkeypatch, tox):
    """Left out or written out, the same file: the builder has one way to write a list."""
    _use(monkeypatch, tmp_path / "kb", KB)
    _, top = _build(tmp_path / "left_out", copy.deepcopy(DESIGN), tox)
    spelled = {"operators": [
        _node("line1", "POP:line", parameters={"pt0pos": [0, 0, 0], "pt1pos": [1.0, 1.0, 0]}),
        _node("point1", "POP:point", parameters={"pt0pos": [0, 0, 0]}),
        _node("prim1", "POP:primitive", parameters={"pt0pos": [0, 0, 0]}),
        _node("mix1", "TOP:layermix", parameters={"lay0top": "", "lay0bypass": "off"})]}
    _use(monkeypatch, tmp_path / "kb_old", _without_the_fields(KB))
    _, named = _build(tmp_path / "named", spelled, tox)
    assert _files(top.parent) == _files(named.parent)


@pytest.mark.requires_kb
@BOTH
def test_settings_without_a_named_point_still_get_the_starting_points(tmp_path, kb, tox):
    design = {"operators": [
        _node("line1", "POP:line", parameters={"attr0name": "color", "divs": 4}),
        _node("prim1", "POP:primitive", parameters={"prim0type": "linestrip"}),
        _node("mix1", "TOP:layermix", parameters={"size": "outputres"})]}
    b, top = _build(tmp_path, design, tox)
    assert _items(top, "line1") == {
        **NEW["POP:line"],
        **{f"pt{i}color{c}": ITEM + "1" for i in (0, 1) for c in "rgba"}}
    assert "pt:pt0color" in (top / "line1.cparm").read_text(encoding="utf-8")
    assert _parm(top, "line1")["divs"] == "0 4"
    assert _items(top, "prim1") == ORIGIN and _items(top, "mix1") == NEW["TOP:layermix"]
    assert not [w for w in b.build_warnings if "addpts" in w]


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("parameters", [
    {"multiplelinestrips": {"expr": "me.digits > 0"}},
    {"Multiple Line Strips": True},
    {"attr0customname": "glow", "attr0type": "matrix"},
], ids=repr)
def test_where_the_fields_cannot_be_told_the_file_is_as_before(tmp_path, monkeypatch, tox,
                                                               parameters):
    design = {"operators": [_node("line1", "POP:line", parameters=parameters)]}
    _use(monkeypatch, tmp_path / "kb", KB)
    b, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    assert not (top / "line1.cparm").exists() and _items(top, "line1") == {}
    _use(monkeypatch, tmp_path / "kb_old", _without_the_fields(KB))
    was_b, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    assert _files(top.parent) == _files(was.parent)
    assert b.build_warnings == was_b.build_warnings


@pytest.mark.requires_kb
@BOTH
def test_a_layer_mix_with_a_per_layer_setting_is_built_as_before(tmp_path, monkeypatch, tox):
    design = {"operators": [_node("mix1", "TOP:layermix",
                                  parameters={"size": "outputres", "enablet": True})]}
    _use(monkeypatch, tmp_path / "kb", KB)
    b, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    assert not (top / "mix1.cparm").exists() and _items(top, "mix1") == {}
    _use(monkeypatch, tmp_path / "kb_old", _without_the_fields(KB))
    was_b, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    assert _files(top.parent) == _files(was.parent)
    assert b.build_warnings == was_b.build_warnings


@pytest.mark.requires_kb
@BOTH
def test_a_named_field_that_has_no_effect_leaves_the_starting_list(tmp_path, kb, tox):
    """`pt0color` without a colour attribute is left out with a warning, as before; the
    design then names no point, and the operator gets the points of a new one."""
    design = {"operators": [_node("line1", "POP:line", parameters={"pt0color": [1, 0, 0]})]}
    b, top = _build(tmp_path, design, tox)
    assert [w for w in b.build_warnings if "pt0color" in w and "left out" in w]
    assert _items(top, "line1") == NEW["POP:line"]
