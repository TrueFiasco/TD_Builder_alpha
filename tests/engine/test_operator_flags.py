"""The flags a built operator has on (ticket 212).

A Geometry COMP made in TouchDesigner starts with its render and display flags on. The
builder wrote it with both off when the design gave no ``flags``, so a Render TOP that
named it drew nothing: a black picture, with SUCCESS and no warning (seen in TouchDesigner
2025.33550 on 24 December 2026). And a SOP or POP inside it starts with its render flag
off, which draws nothing either: the design has to switch on the one to draw.
"""
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import bootstrap  # noqa: E402
bootstrap.setup()

from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from core import operator_flags  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

ON = {"render": True, "display": True}


def _geo(name="geo1", **more):
    return {"name": name, "type": "geometry", "family": "COMP", **more}


def _sop(name="sphere1", **more):
    return {"name": name, "type": "sphere", "family": "SOP", **more}


def _base(name="outer", **more):
    return {"name": name, "type": "base", "family": "COMP", **more}


def _build(tmp_path, design, kind="toe"):
    """(the builder, the folder its top level is written in)"""
    if kind == "tox":
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None      # only the written folder is read
        b.build_tox(design, "p")
        return b, tmp_path / "p.tox.dir" / "p"
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(design, "p")
    return b, tmp_path / "p.toe.dir" / "project1"


def _flags(root, path="geo1"):
    text = (root / f"{path}.n").read_text(encoding="utf-8")
    line = re.search(r"^flags =  (.*)parlanguage 0$", text, re.M)
    assert line, text
    return line.group(1).strip()


GEO = "render on display on pickable on"       # what a new Geometry COMP has on


# ---- what the design leaves out -------------------------------------------------------

PLACES = {
    "alone at the top": ({"operators": [_geo()]}, "geo1"),
    "with an operator inside": ({"operators": [_geo(operators=[_sop(flags=ON)])]}, "geo1"),
    "inside a component": ({"operators": [_base(operators=[_geo()])]}, "outer/geo1"),
    "inside a component, with an operator inside": (
        {"operators": [_base(operators=[_geo(operators=[_sop(flags=ON)])])]}, "outer/geo1"),
    "in containers": ({"containers": [_geo(operators=[_sop(flags=ON)])]}, "geo1"),
    "flags is null": ({"operators": [_geo(flags=None)]}, "geo1"),
    "flags is empty": ({"operators": [_geo(flags={})]}, "geo1"),
    "written as COMP:geo": ({"operators": [{"name": "geo1", "type": "COMP:geo"}]}, "geo1"),
    "written as geometryCOMP": ({"operators": [{"name": "geo1", "type": "geometryCOMP"}]}, "geo1"),
}


@pytest.mark.parametrize("kind", ["toe", "tox"])
@pytest.mark.parametrize("place", [
    pytest.param(place, marks=[pytest.mark.requires_kb] * (place == "written as geometryCOMP"))
    for place in PLACES])
def test_a_geometry_comp_starts_with_render_and_display_on(tmp_path, place, kind):
    design, path = PLACES[place]
    _, root = _build(tmp_path, design, kind)
    assert _flags(root, path) == GEO


def test_a_geometry_comp_that_operators_name_as_parent(tmp_path):
    _, root = _build(tmp_path, {"operators": [_geo(), _sop(parent="geo1", flags=ON)]}, "tox")
    assert _flags(root) == GEO
    assert _flags(root, "geo1/sphere1") == "render on display on"


@pytest.mark.parametrize("flags, written", [
    ({"viewer": True}, "viewer 1 render on display on pickable on"),
    ({"bypass": True}, "render on display on pickable on bypass on"),
    ({"display": False}, "render on pickable on"),
    ({"render": False}, "display on pickable on"),
    ({"pickable": False}, "render on display on"),
    ({"render": False, "display": False, "pickable": False}, ""),
    ({"render": None}, GEO),
    ({"render": "off"}, "display on pickable on"),
    ({"render": "on", "display": 0}, "render on pickable on"),
    ({"Render": False}, "display on pickable on"),
    ({"expose": False}, "render on display on pickable on expose off"),
    ({"expose": True}, GEO),
    (ON, GEO),
])
@pytest.mark.parametrize("inside", [False, True], ids=["alone", "with an operator inside"])
def test_a_flag_the_design_gives_wins_and_the_others_keep_their_start(
        tmp_path, flags, written, inside):
    geo = _geo(flags=flags, **({"operators": [_sop(flags=ON)]} if inside else {}))
    _, root = _build(tmp_path, {"operators": [geo]})
    assert _flags(root) == written


@pytest.mark.parametrize("value, on", [
    (True, True), (1, True), ("1", True), ("on", True), ("On ", True), ("true", True),
    ("yes", True), (False, False), (0, False), ("0", False), ("OFF", False), ("false", False),
    ("no", False), ("", False)])
def test_the_ways_to_write_on_and_off(value, on):
    assert operator_flags.given({"render": value}) == {"render": on}
    assert operator_flags.unreadable({"render": value}) == []


UNREADABLE = {"a word": ("banana", '"banana"'), "a number": (2, "2"), "a list": ([True], "a list"),
              "an object": ({"value": True}, "an object")}
NOT_A_FLAG = '{} (\'geo1\'): the flag "{}" is {}. Write true or false.'


@pytest.mark.parametrize("kind", ["toe", "tox"])
@pytest.mark.parametrize("value", UNREADABLE)
def test_a_value_no_flag_has_stops_a_build(tmp_path, value, kind):
    """It would be written as on: "banana" is not empty."""
    given, named = UNREADABLE[value]
    with pytest.raises(ValueError) as refused:
        _build(tmp_path, {"operators": [_base(operators=[_geo(flags={"Render": given})])]}, kind)
    assert NOT_A_FLAG.format("operators[0].operators[0]", "Render", named) in str(refused.value)


@pytest.mark.requires_kb
@pytest.mark.parametrize("value", UNREADABLE)
def test_and_is_refused_by_td_validate_in_the_same_words(value):
    given, named = UNREADABLE[value]
    with pytest.raises(DesignError) as refused:
        FormatConverter().from_builder({"operators": [_geo(flags={"render": given, "expose": given})]})
    assert refused.value.problems == [
        NOT_A_FLAG.format("operators[0]", flag, named) for flag in ("render", "expose")]


def test_a_name_that_is_no_flag_of_the_builder_is_not_judged(tmp_path):
    _, root = _build(tmp_path, {"operators": [_geo(flags={"colour": "red"})]})
    assert _flags(root) == GEO


def test_a_sop_is_not_switched_on_for_the_design(tmp_path):
    """TouchDesigner makes one with both off, so the build says so instead."""
    _, root = _build(tmp_path, {"operators": [_geo(operators=[_sop()])]})
    assert _flags(root, "geo1/sphere1") == ""


@pytest.mark.parametrize("kind, family", [("noise", "TOP"), ("base", "COMP"),
                                          ("container", "COMP"), ("sphere", "SOP")])
def test_a_type_that_starts_with_none_is_written_as_before(tmp_path, kind, family):
    _, root = _build(tmp_path, {"operators": [{"name": "x", "type": kind, "family": family}]})
    assert "\nflags =  parlanguage 0\n" in (root / "x.n").read_text(encoding="utf-8")


@pytest.mark.parametrize("kinds, flags", [
    ("actor bulletsolver fbx geotext gltfin gltfout usd", GEO),
    ("blend bone camera camerablend environmentlight handle light null",
     "display on pickable on"),
    ("button slider", "viewer 1"),
    ("annotate", "activate on display on"),
])
@pytest.mark.requires_kb
def test_the_other_types_as_touchdesigner_makes_them(tmp_path, kinds, flags):
    _, root = _build(tmp_path, {"operators": [
        {"name": k, "type": k, "family": "COMP"} for k in kinds.split()]})
    assert {k: _flags(root, k) for k in kinds.split()} == dict.fromkeys(kinds.split(), flags)


def test_a_model_sop_is_not_locked(tmp_path):
    """A new one is, with its content in a file of its own that a build does not have."""
    _, root = _build(tmp_path, {"operators": [{"name": "m", "type": "model", "family": "SOP"}]})
    assert _flags(root, "m") == ""
    data = json.loads(operator_flags.DATA.read_text(encoding="utf-8"))
    assert list(data["held_back"]) == ["SOP:model"]


def test_the_list_names_only_flags_the_builder_writes():
    data = json.loads(operator_flags.DATA.read_text(encoding="utf-8"))
    assert data["td_build"].endswith("2025.33550")
    for token, flags in data["starts_on"].items():
        assert re.fullmatch(r"(COMP|SOP|POP|TOP|CHOP|DAT|MAT):[a-z0-9]+", token), token
        assert flags and set(flags) <= set(operator_flags.NAMES), token
    none_on = {f"{family}:{kind}" for family, kinds in data["none_on"].items() for kind in kinds}
    assert not none_on & {*data["starts_on"], *data["held_back"]}
    assert len(data["starts_on"]) + len(none_on) + len(data["held_back"]) == 494


# ---- the way through td_convert, and files that were read -----------------------------

def _again(design):
    """The design after a trip through td_convert's canonical form."""
    c = FormatConverter()
    canonical = json.loads(json.dumps(c.convert(design, "builder", "canonical")))
    return json.loads(json.dumps(c.convert(canonical, "canonical", "builder")))


@pytest.mark.requires_kb
@pytest.mark.parametrize("flags, on", [
    (None, {"render", "display"}), ({"render": False}, {"display"}),
    ({"render": False, "display": False}, set()), ({"bypass": True}, {"render", "display", "bypass"}),
    ({"pickable": False}, {"render", "display"}), ({"expose": False}, {"render", "display"})])
def test_a_converted_design_builds_with_the_same_flags(tmp_path, flags, on):
    design = {"operators": [_geo(**({} if flags is None else {"flags": flags}))]}
    back = _again(design)
    assert {k for k, v in back["operators"][0]["flags"].items() if v} == on
    assert _again(back) == back
    _, first = _build(tmp_path / "a", design)
    _, second = _build(tmp_path / "b", back)
    assert _flags(first) == _flags(second)


@pytest.mark.requires_kb
@pytest.mark.parametrize("flags", [
    "", "display on ", "render on display on ", "render on display on pickable on ",
    "render on display on pickable on expose off "])
def test_a_file_that_is_read_keeps_its_flags(tmp_path, flags):
    """A Geometry COMP that is off in the file stays off: read, written back, and also
    turned into a design and built."""
    from builders.toe_builder import TOEBuilder
    from parsers.lossless_parser import LosslessParser
    _, root = _build(tmp_path / "made", {"operators": [_geo(flags={"render": False})]})
    file = root / "geo1.n"
    text = file.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^flags =  .*$", f"flags =  {flags}parlanguage 0", text)
    file.write_bytes(text.encode("utf-8"))
    network = LosslessParser(root.parent).parse()
    TOEBuilder(network, verbose=False).build(tmp_path / "back.toe", mode="toe")
    assert (tmp_path / "back.toe.dir" / "project1" / "geo1.n").read_bytes() == file.read_bytes()
    converter = FormatConverter()
    canonical = json.loads(json.dumps(converter.to_canonical(network)))
    for i, read in enumerate((network, converter.from_canonical(canonical))):
        geo = next(o for o in read.operators if o.name == "geo1")
        _, built = _build(tmp_path / f"again{i}", {"operators": [
            {"name": "geo1", "type": "geo", "family": "COMP",
             "flags": converter._operator_to_builder_node(geo)["flags"]}]})
        assert _flags(built) == flags.strip()


@pytest.mark.requires_kb
def test_an_operator_that_was_read_names_no_flag_a_new_one_has_off():
    """The four flags td_convert has always named, and nothing about the others."""
    back = _again({"operators": [{"name": "n1", "type": "noise", "family": "TOP"}, _geo()]})
    assert [set(o["flags"]) for o in back["operators"]] == \
        [{"bypass", "display", "render", "lock"}] * 2


# ---- a Geometry COMP with nothing in it to draw ----------------------------------------

NOT_ON = ("'{0}' (Geometry COMP) will draw nothing: no SOP or POP inside it has its render "
          "flag on, and a new one starts with it off. Give the one to draw, the last of a "
          "chain, \"flags\": {{\"render\": true, \"display\": true}}. Inside it: {1}.")
EMPTY = ("'{0}' (Geometry COMP) will draw nothing: there is no SOP or POP inside it. Put the "
         "shape to draw inside it, with \"flags\": {{\"render\": true, \"display\": true}}.")

SAID = {
    "a sop with no flags": ({"operators": [_geo(operators=[_sop()])]},
                            [NOT_ON.format("geo1", "'sphere1'")]),
    "a pop with no flags": (
        {"operators": [_geo(operators=[{"name": "p1", "type": "POP:sphere"}])]},
        [NOT_ON.format("geo1", "'p1'")]),
    "only the display flag": ({"operators": [_geo(operators=[_sop(flags={"display": True})])]},
                              [NOT_ON.format("geo1", "'sphere1'")]),
    "a chain": ({"operators": [_geo(operators=[_sop(), {"name": "out1", "type": "SOP:null"}],
                                    connections=[{"from": "sphere1", "to": "out1"}])]},
                [NOT_ON.format("geo1", "'sphere1', 'out1'")]),
    "inside a component": ({"operators": [_base(operators=[_geo(operators=[_sop()])])]},
                           [NOT_ON.format("outer/geo1", "'sphere1'")]),
    "nothing inside": ({"operators": [_geo()]}, [EMPTY.format("geo1")]),
    "only a material inside": (
        {"operators": [_geo(operators=[{"name": "m", "type": "MAT:phong"}])]},
        [EMPTY.format("geo1")]),
    "two of them": ({"operators": [_geo(), _geo("geo2", operators=[_sop()])]},
                    [EMPTY.format("geo1"), NOT_ON.format("geo2", "'sphere1'")]),
}
SILENT = {
    "one is on": {"operators": [_geo(operators=[_sop(), _sop("s2", flags={"render": True})])]},
    "switched off on purpose": {"operators": [_geo(flags={"render": False}, operators=[_sop()])]},
    "one in a Geometry COMP inside it": {
        "operators": [_geo(operators=[_geo("inner", operators=[_sop(flags=ON)])])]},
    "a clone": {"operators": [_geo(parameters={"clone": "../geo2"})]},
    "its contents come from a file": {"operators": [_geo(parameters={
        "externaltox": "x.tox", "enableexternaltox": True})]},
    "a palette component inside": {"operators": [_geo(operators=[
        {"name": "x", "palette": "teapotExample"}])]},
    "an FBX COMP inside": {"operators": [_geo(operators=[{"name": "x", "type": "COMP:fbx"}])]},
    "no Geometry COMP": {"operators": [_base(operators=[_sop()])]},
}


def _by_validate(design):
    report = TDRulesValidator().validate(FormatConverter().from_builder(design))
    return [w.message for w in report.warnings if w.code == "GEOMETRY_DRAWS_NOTHING"]


def _by_the_rule(design):
    """What td_validate is given to say, read without a knowledge base."""
    return [said for code, said in operator_flags.design_flag_findings(design)
            if code == "GEOMETRY_DRAWS_NOTHING"]


def _by_build(builder):
    return [w for w in builder.build_warnings if "will draw nothing" in w]


@pytest.mark.parametrize("case", SAID)
def test_both_tools_name_a_geometry_comp_that_draws_nothing(tmp_path, case):
    design, said = SAID[case]
    assert _by_the_rule(design) == said
    for kind in ("toe", "tox"):
        builder, _ = _build(tmp_path / kind, design, kind)
        assert _by_build(builder) == said


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", SAID)
def test_td_validate_says_it_as_a_warning(case):
    design, said = SAID[case]
    assert _by_validate(design) == said


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", SILENT)
def test_neither_tool_speaks_when_it_draws_or_nobody_can_tell(tmp_path, case):
    design = SILENT[case]
    assert _by_validate(design) == []
    builder, _ = _build(tmp_path, design)
    assert _by_build(builder) == []


@pytest.mark.parametrize("kind", ["toe", "tox"])
def test_the_parent_form_is_read_as_the_build_reads_it(tmp_path, kind):
    design = {"operators": [_geo(), _sop(parent="geo1")]}
    builder, _ = _build(tmp_path, design, kind)
    assert _by_the_rule(design) == _by_build(builder) == [NOT_ON.format("geo1", "'sphere1'")]


def test_many_of_them_are_counted_not_listed(tmp_path):
    design = {"operators": [_geo(f"g{i}") for i in range(30)]}
    said = _by_the_rule(design)
    assert len(said) == 9 and said[-1] == (
        "22 more Geometry COMPs will draw nothing for the same reasons: 'g8', 'g9', 'g10', "
        "'g11', 'g12' and 17 more.")
    assert _by_build(_build(tmp_path, design)[0]) == said


# ---- components that load their contents ------------------------------------------------

NO_EFFECT = ("\"flags\" has no effect on {}: a component that is loaded from a .tox takes the "
             "flags saved in that file.")


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind", ["toe", "tox"])
def test_a_palette_component_takes_the_flags_of_its_file(tmp_path, kind):
    """Three stand-ins of a Geometry COMP of the palette, with all flags, without render and
    with none, came out the same in TouchDesigner 2025.33550: as the palette's file has them."""
    design = {"operators": [
        {"name": "t", "palette": "teapotExample"},
        {"name": "off", "palette": "teapotExample", "flags": {"render": False}},
        _base(operators=[{"name": "b", "palette": "bloom", "flags": ON}]),
        {"name": "none", "palette": "bloom", "flags": {}}]}
    builder, root = _build(tmp_path, design, kind)
    assert (root / "t.n").read_text(encoding="utf-8").startswith("COMP:geo\n")
    assert _flags(root, "t") == _flags(root, "off") == _flags(root, "outer/b") == ""
    report = TDRulesValidator().validate(FormatConverter().from_builder(design))
    said = [NO_EFFECT.format("'off', 'outer/b'")]
    assert [w.message for w in report.warnings if w.code == "FLAGS_NO_EFFECT"] == said
    assert [w for w in builder.build_warnings if '"flags"' in w] == said


def test_a_component_with_an_external_tox_too():
    design = {"operators": [{"name": "x", "type": "base", "family": "COMP",
                             "external_tox": "x.tox", "flags": {"viewer": True}}]}
    assert operator_flags.design_flag_findings(design) == \
        [("FLAGS_NO_EFFECT", NO_EFFECT.format("'x'"))]
