"""Components TouchDesigner fills when it makes one, and a build writes empty (ticket 249).

A new Button, Slider, Field, Table, Animation or Time COMP has operators inside: the label,
the knob, the keys, the Out op. A build writes the component and what the design lists in it.
So a panel of sliders was valid, built with SUCCESS, and opened as bare rectangles. 18 of 98
designs of the kind models send hold such a component. The advice in the sentences is followed
word for word here and in ``test_out1_of_a_component_a_parameter_fills.py``.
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
from core import built_empty, component_registry  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

# What the palette list holds for them today: the one the sentences write out, the others.
BUTTONS = ("buttonToggle", "buttonCheckbox, buttonMomentary, buttonRadio, buttonRocker, "
                           "buttonScript, buttonState")
SLIDERS = ("sliderVert", "slider2D, slider3Hsv, slider3Rgb, slider4Hsva, slider4Rgba, "
                         "sliderHorz, sliderHorzXFade")
FIELDS = ("fieldString", "fieldFileBrowser, fieldFolderBrowser, fieldStringExec, fieldTextArea")

EMPTY = ("'c' ({0} COMP) will be empty: TouchDesigner fills {1} {0} COMP itself when it makes one "
         "({2}), but the build writes only what the design lists. ")
WIDGET = 'Use the palette\'s widget instead, {{"name": "c", "palette": "{0}"}} (or {1})'
AFTER = ": its output is 'valueOut', and its parameters (label, size) are set after the build. "
MOUSE = ('Or list inside it what it should show: a Text COMP with "clickthrough": true is a label. '
         "What the mouse does on it is read without any of this: op('c').panel.{0}, or a Panel CHOP "
         'beside it ("component": "c", "select": "{1}").')
SAVED = ('List those inside it. Or make one in TouchDesigner, save it as a .tox and give that file '
         'in "external_tox".')
TEXT = " Or use a Text COMP: it replaced the Field COMP and needs nothing inside."
ROWS = " Or use a Table DAT, if it is for rows of data."

# What both tools say about one component called "c", per type.
SAYS = {
    "button": EMPTY.format("Button", "a", "a label, an output 'out1'")
    + WIDGET.format(*BUTTONS) + AFTER + MOUSE.format("state", "state"),
    "slider": EMPTY.format("Slider", "a", "a knob, a label, an output 'out1'")
    + WIDGET.format(*SLIDERS) + AFTER + MOUSE.format("u", "u v"),
    "field": EMPTY.format("Field", "a", "the text it shows, an output 'out1'")
    + WIDGET.format(*FIELDS) + AFTER.rstrip() + TEXT,
    "table": EMPTY.format("Table", "a", "the tables that describe its cells, an input 'in1'")
    + SAVED + ROWS,
    "animation": EMPTY.format("Animation", "an", "the tables of its keys, an input 'in', an "
                                                 "output 'out'") + SAVED,
    "time": EMPTY.format("Time", "a", "the operators of its clock") + SAVED,
}
CLONE = 'A "clone" parameter does not fill one when the file opens. '

# ... and about a wire from it into "n".
REFUSED = ("Cannot wire 'n' from component 'c': TouchDesigner fills {1} {0} COMP itself when it "
           "makes one, but the build writes only what the design lists, so 'c' is empty and has no "
           "output. An Out op added alone would carry nothing. ")
FROM = ', and wire from its Out op, a {}: "from": "c/valueOut".'
CHOP = ' Or wire from a Panel CHOP beside it ("component": "c", "select": "{}").'
INSIDE = ("List what makes its data inside 'c' as well, e.g. \"operators\": [{\"name\": \"lfo1\", "
          '"type": "lfo", "family": "CHOP"}, {"name": "out1", "type": "out", "family": "CHOP", '
          '"inputs": ["lfo1"]}], and wire from that: "from": "c/out1".')
NO_WIRE = {
    "button": REFUSED.format("Button", "a") + WIDGET.format(*BUTTONS) + FROM.format("CHOP")
    + CHOP.format("state"),
    "slider": REFUSED.format("Slider", "a") + WIDGET.format(*SLIDERS) + FROM.format("CHOP")
    + CHOP.format("u v"),
    # not "Or use a Text COMP": a wire finds no output there either
    "field": REFUSED.format("Field", "a") + WIDGET.format(*FIELDS) + FROM.format("DAT"),
    "table": REFUSED.format("Table", "a") + INSIDE + ROWS,
    "animation": REFUSED.format("Animation", "an") + INSIDE,
    "time": REFUSED.format("Time", "a") + INSIDE,
}
TYPES = list(SAYS)


def _comp(kind, name="c", **more):
    return {"name": name, "type": f"COMP:{kind}", **more}


def _null(name="n", family="CHOP", **more):
    return {"name": name, "type": f"{family}:null", **more}


def _in(name, *ops, **more):
    return {"name": name, "type": "COMP:container", "operators": list(ops), **more}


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


def _by_build(builder):
    return [w for w in builder.build_warnings if "will be empty" in w]


def _by_the_rule(design, as_tox=False):
    """What td_validate is given to say, read without a knowledge base."""
    return built_empty.design_findings(design, as_tox)


def _network(design):
    return FormatConverter(registry=object()).from_builder(design)


def _wires_into(root, path="n"):
    text = (root / f"{path}.n").read_text(encoding="utf-8")
    found = re.search(r"^inputs\n\{\n(.*?)^\}", text, re.M | re.S)
    return [line.split("\t", 1)[1] for line in found.group(1).splitlines()] if found else []


# ---- the component --------------------------------------------------------------------

PLACES = {
    "at the top": lambda c: {"operators": [c]},
    "inside a component": lambda c: {"operators": [_in("ui", c)]},
    "two components deep": lambda c: {"operators": [_in("ui", _in("row", c))]},
    "in containers": lambda c: {"containers": [c]},
    "in the containers of a component": lambda c: {
        "containers": [{"name": "ui", "type": "COMP:container", "containers": [c]}]},
}


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("comp", TYPES)
def test_both_tools_say_that_it_will_be_empty(tmp_path, comp, place):
    design = PLACES[place](_comp(comp))
    path = {"inside a component": "ui/c", "two components deep": "ui/row/c",
            "in the containers of a component": "ui/c"}.get(place, "c")
    said = [SAYS[comp].replace("'c'", f"'{path}'", 1)]
    assert _by_the_rule(design) == said
    for kind in ("toe", "tox"):
        builder, root = _build(tmp_path / kind, design, kind)
        assert _by_build(builder) == said
        assert (root / f"{path}.n").is_file() and not list((root / path).glob("*.n"))


@pytest.mark.requires_kb
@pytest.mark.parametrize("comp", TYPES)
def test_td_validate_says_it_as_a_warning(comp):
    report = TDRulesValidator().validate(FormatConverter().from_builder({"operators": [
        _comp(comp)]}))
    said = [w for w in report.warnings if w.code == "COMPONENT_BUILT_EMPTY"]
    assert [w.message for w in said] == [SAYS[comp]] and not report.errors


@pytest.mark.parametrize("word", [
    {"type": "slider", "family": "COMP"}, {"type": "sliderCOMP"}, {"type": "slider_comp"},
    {"type": "sliderCOMP", "family": "COMP"}, {"type": "Slider COMP"},
    {"type": "Slider", "family": "COMP"}])
def test_however_the_type_is_spelled(word):
    assert _by_the_rule({"operators": [{"name": "c", **word}]}) == [SAYS["slider"]]


def test_one_sentence_per_type_however_many_there_are(tmp_path):
    design = {"operators": [_in("ui", *[_comp("button", f"b{i}") for i in range(7)],
                                _comp("slider", "speed"))]}
    said = _by_the_rule(design)
    assert len(said) == 2
    assert said[0].startswith("'ui/b0', 'ui/b1', 'ui/b2', 'ui/b3', 'ui/b4' and 2 more "
                              "(Button COMP) will be empty: ")
    assert '{"name": "b0", "palette": "buttonToggle"}' in said[0] and '"component": "b0"' in said[0]
    assert said[1].startswith("'ui/speed' (Slider COMP) will be empty: ")
    assert _by_build(_build(tmp_path, design)[0]) == said


SILENT = {
    "it lists what is inside": {"operators": [
        _comp(kind, kind, operators=[_null()]) for kind in TYPES]},
    "... in containers": {"containers": [
        _comp("slider", containers=[{"name": "knob", "type": "COMP:container"}])]},
    "... in an entry of its name in containers": {
        "operators": [_comp("slider")],
        "containers": [{"name": "c", "operators": [_null()]}]},
    "a palette widget": {"operators": [{"name": "c", "palette": "sliderVert"}]},
    "a .tox of its own": {"operators": [_comp("slider", external_tox="s.tox")]},
    "a parameter loads its .tox": {"operators": [
        _comp("slider", parameters={"externaltox": "s.tox"})]},
    "the clone of a button of the design": {"operators": [
        _comp("button", "master", operators=[_null()]),
        _comp("button", parameters={"clone": "master"})]},
    "a clone, of a type not read": {"operators": [
        _comp(kind, kind, parameters={"clone": "/sys/local/time"})
        for kind in ("field", "table", "animation", "time")]},
    # not a Bone COMP: it is built empty as well, and it is not said yet. For an
    # Annotate COMP: test_annotate_comp.py (ticket 282)
    "types that need nothing inside, or are to be filled": {"operators": [
        _comp(kind, kind) for kind in ("text", "container", "base", "list", "geo", "cam",
                                       "light", "null", "widget")]},
    "operators of another family": {"operators": [
        {"name": "t", "type": "table", "family": "DAT"},
        {"name": "p", "type": "panel", "family": "CHOP"}]},
}


@pytest.mark.parametrize("case", SILENT)
def test_nothing_is_said_when_something_is_in_it_or_nobody_can_tell(case):
    assert _by_the_rule(SILENT[case]) == []


def test_the_parent_form_is_read_as_the_build_reads_it(tmp_path):
    design = {"operators": [_comp("slider"), _null(parent="c")]}
    assert _by_the_rule(design, as_tox=True) == []
    assert _by_build(_build(tmp_path, design, "tox")[0]) == []


@pytest.mark.parametrize("comp", ["button", "slider"])
@pytest.mark.parametrize("master", [
    {"expr": "op.TDTox.op('defaultCOMPs/{}')"}, "/sys/TDTox/defaultCOMPs/{}"], ids=str)
def test_touchdesigners_own_master_does_not_fill_it(comp, master):
    """Read in 2025.33550: both forms find their master, and the component stays empty."""
    clone = {"expr": master["expr"].format(comp)} if isinstance(master, dict) else \
        master.format(comp)
    design = {"operators": [_comp(comp, parameters={"clone": clone, "enablecloning": True})]}
    assert _by_the_rule(design) == [SAYS[comp].replace("lists. ", "lists. " + CLONE, 1)]


@pytest.mark.parametrize("name", ["clone", "externaltox"])
@pytest.mark.parametrize("empty", ["", " ", {"value": ""}, {"value": "", "mode": "constant"},
                                   {"raw": ""}], ids=str)
def test_a_parameter_with_nothing_in_it_does_not_fill_it(empty, name):
    """However the empty value is written (ticket 290), for the warning and for a wire."""
    design = {"operators": [_comp("slider", parameters={name: empty}), _null(inputs=["c/out1"])]}
    assert _by_the_rule(design) == [SAYS["slider"]]
    with pytest.raises(DesignError, match=re.escape(NO_WIRE["slider"][:-1])):
        _network(design)


# ---- which palette widgets --------------------------------------------------------------

def test_the_widgets_come_from_the_palette_list(monkeypatch, tmp_path):
    """A widget that TouchDesigner adds is named as soon as the list holds it. A component of
    the user, one of another folder and one with another output are not."""
    def lists(**widgets):
        listed = tmp_path / f"{len(widgets)}.json"
        listed.write_text(json.dumps({"components": {name: {"tox_path": path, "outputs": [
            {"index": 0, "out_op": out, "family": "CHOP"}]} for name, (path, out) in
            widgets.items()}}), encoding="utf-8")
        monkeypatch.setattr(component_registry, "default_paths", lambda: (listed, None))

    folder, slider = "UI/Basic Widgets", {"operators": [_comp("slider")]}
    more = {"sliderRound": (f"{folder}\\sliderRound.tox", "valueOut"),
            "sliderOther": (f"{folder}/sliderOther.tox", "out1"),
            "sliders": (f"{folder}/sliders.tox", "valueOut"),
            "sliderOld": (f"{folder}/Core/sliderOld.tox", "valueOut"),
            "sliderMine": ("C:/work/sliderMine.tox", "valueOut")}
    lists(sliderVert=(f"{folder}/sliderVert.tox", "valueOut"), **more)
    assert '"palette": "sliderVert"} (or sliderRound): its output' in _by_the_rule(slider)[0]
    lists(**more)       # without the one the sentences show, the first of them
    assert '"palette": "sliderOther"}: its output is \'out1\'' in _by_the_rule(slider)[0]
    lists()             # without any of them that way is left out
    before, _, after = SAYS["slider"].partition("Use the palette")
    assert _by_the_rule(slider) == [before + "L" + after.partition(" Or l")[2]]


@pytest.mark.requires_kb
@pytest.mark.parametrize("comp, widgets", [
    ("button", BUTTONS), ("slider", SLIDERS), ("field", FIELDS)])
def test_each_widget_it_names_builds_with_the_output_it_names(tmp_path, comp, widgets):
    family = "DAT" if comp == "field" else "CHOP"
    names = ", ".join(widgets).split(", ")
    design = {"operators": [{"name": n, "palette": n} for n in names]
              + [_null(f"n{i}", family) for i in range(len(names))],
              "connections": [{"from": f"{n}/valueOut", "to": f"n{i}"}
                              for i, n in enumerate(names)]}
    _network(design)        # td_validate's reading refuses nothing
    builder, root = _build(tmp_path, design)
    assert builder.build_warnings == []
    assert [_wires_into(root, f"n{i}") for i in range(len(names))] == [
        [f"{n}/valueOut"] for n in names]


# ---- a wire out of it ----------------------------------------------------------------

IN_CHOP = {"name": "in1", "type": "in", "family": "CHOP"}

# case -> (the design, the component's path, its type, where the wire is written)
WIRED = {
    **{f"of a {comp}": (
        {"operators": [_comp(comp), _null(family="DAT" if comp == "field" else "CHOP")],
         "connections": [{"from": "c/out1", "to": "n"}]}, "c", comp, "connections[0].from")
       for comp in TYPES},
    "named alone": ({"operators": [_comp("slider"), _null(inputs=["c"])]}, "c", "slider",
                    "operators[1].inputs[0]"),
    "inside a component": ({"operators": [_in(
        "ui", _comp("slider"), _null(), connections=[{"from": "c/out1", "to": "n"}])]},
        "ui/c", "slider", "ui.connections[0].from"),
    "into a CHOP to TOP": ({"operators": [
        _comp("slider"), {"name": "n", "type": "TOP:chopto", "inputs": ["c/out1"]}]}, "c",
        "slider", "operators[1].inputs[0]"),
    "of one in containers": ({"operators": [_null()], "containers": [_comp("slider")],
                              "connections": [{"from": "c/out1", "to": "n"}]}, "c", "slider",
                             "connections[0].from"),
    "of a Slider COMP": ({"operators": [
        {"name": "c", "type": "Slider", "family": "COMP"}, _null(inputs=["c/out1"])]}, "c",
        "slider", "operators[1].inputs[0]"),
    "of one with TouchDesigner's own clone": ({"operators": [
        _comp("slider", parameters={"clone": {"expr": "op.TDTox.op('defaultCOMPs/slider')"}}),
        _null(inputs=["c/out1"])]}, "c", "slider", "operators[1].inputs[0]"),
    # ... into another component. Beside the wire of two panels (below) and of two objects,
    # the parent wire (ticket 231), all of them are wires of data.
    "into the In op of a panel": ({"operators": [_comp("slider"), _in("n", IN_CHOP)],
                                   "connections": [{"from": "c/out1", "to": "n/in1"}]},
                                  "c", "slider", "connections[0].from"),
    "of the parent form, into a panel": ({"operators": [
        _comp("container", "p"), _comp("slider", parent="p"), _in("n", IN_CHOP, parent="p")],
        "connections": [{"from": "p/c/out1", "to": "p/n/in1"}]}, "p/c", "slider",
        "connections[0].from"),
    "by a name nothing has, into a panel": ({"operators": [
        _comp("slider"), _in("n", IN_CHOP, inputs=["c/value"])]}, "c", "slider",
        "operators[1].inputs[0]"),
    "into a component that lists nothing": ({"operators": [
        _comp("animation"), _comp("base", "n", inputs=["c/out1"])]}, "c", "animation",
        "operators[1].inputs[0]"),
    "named alone, into a component a parameter fills": ({"operators": [
        _comp("slider"), _comp("base", "n", parameters={"externaltox": "x.tox"}, inputs=["c"])]},
        "c", "slider", "operators[1].inputs[0]"),
    "named alone, into the In op of one a parameter fills": ({"operators": [
        _comp("slider"), _comp("base", "n", parameters={"externaltox": "x.tox"})],
        "connections": [{"from": "c", "to": "n/in1"}]}, "c", "slider", "connections[0].from"),
}


@pytest.mark.parametrize("case", WIRED)
def test_a_wire_out_of_it_is_refused_with_what_works(tmp_path, case):
    """TouchDesigner drops it. "Add an Out op inside" was no help: that one carries nothing."""
    design, path, comp, place = WIRED[case]
    said = NO_WIRE[comp].replace("'c'", f"'{path}'")[:-1] + f" ({place})."
    if "parent form" in case:       # in the design's list the wire names it by its path
        said = said.replace('"from": "c/', f'"from": "{path}/')
    with pytest.raises(DesignError) as judged:
        _network(design)
    assert str(judged.value) == said
    with pytest.raises(ValueError) as refused:
        _build(tmp_path, design, "tox" if "parent form" in case else "toe")
    assert str(refused.value) == said


def _json_in(sentence, start):
    return json.JSONDecoder().raw_decode(sentence, sentence.index(start))[0]


# How a way out begins -> the design that follows it: the operators in place of the component,
# where the wire into "n" starts then and as what it is written, and the family of "n".
FOLLOWED = {
    "Use the palette's widget": lambda way, comp: (
        [_json_in(way, '{"name"')], _json_in(way, '"c/'), "c/valueOut",
        re.search(r"its Out op, a (\w+)", way).group(1)),
    "List what makes its data": lambda way, comp: (
        [dict(comp, operators=_json_in(way, '[{"name"'))], _json_in(way, '"c/'), "c/out1",
        _json_in(way, '[{"name"')[-1]["family"]),
    "wire from a Panel CHOP": lambda way, comp: (
        [comp, {"name": "p", "type": "panel", "family": "CHOP",
                "parameters": json.loads("{" + re.search(r"\((.*?)\)", way).group(1) + "}")}],
        "p", "p", "CHOP"),
    "use a Table DAT": lambda way, comp: (
        [{"name": "c", "type": "table", "family": "DAT"}], "c/out1", "c", "DAT"),
    "use a Text COMP": lambda way, comp: (
        [{"name": "c", "type": "text", "family": "COMP"}], "c/out1", "c/out1", "DAT"),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("comp", TYPES)
def test_each_way_out_that_the_refusal_names_is_one(tmp_path, comp):
    """Followed word for word, both tools take the design and the wire is written."""
    design, *_ = WIRED[f"of a {comp}"]
    with pytest.raises(DesignError) as judged:
        _network(design)
    ways = str(judged.value).partition(" would carry nothing. ")[2].split(". Or ")
    for i, way in enumerate(ways):
        follow, = (f for begins, f in FOLLOWED.items() if way.startswith(begins))
        operators, source, written, family = follow(way, _comp(comp))
        followed = {"operators": operators + [_null(family=family)],
                    "connections": [{"from": source, "to": "n"}]}
        FormatConverter().from_builder(followed)        # refuses nothing
        _, root = _build(tmp_path / str(i), followed)
        assert _wires_into(root) == [written]
    assert len(ways) == (1 if comp in ("field", "animation", "time") else 2)


def test_into_a_component_without_an_in_op_both_ends_are_told(tmp_path):
    """Neither has a parent (ticket 231), so data is meant: what each of them lacks."""
    design = {"operators": [_comp("slider"), _comp("base", "n", inputs=["c"])]}
    works = "To pass data, add an In op inside 'n'. " + NO_WIRE["slider"].split(": ", 1)[1][:-1]
    with pytest.raises(DesignError, match="^Connection 'c' -> 'n' joins two components") as judged:
        _network(design)
    assert works + " (operators[1].inputs[0])." in str(judged.value)
    with pytest.raises(ValueError) as refused:
        _build(tmp_path, design)
    assert str(refused.value) == str(judged.value)


def test_wired_into_another_panel_it_is_the_parent_wire(tmp_path):
    """A Slider COMP is a panel like the one it is wired into: that wire carries no data and
    TouchDesigner keeps it (ticket 231)."""
    design = {"operators": [_comp("slider"), _comp("container", "n", inputs=["c"])]}
    _network(design)        # nothing is refused
    builder, root = _build(tmp_path, design)
    assert _wires_into(root) == ["c"]
    assert builder.build_warnings == _by_build(builder) == [SAYS["slider"]]


def test_the_name_alone_of_one_in_containers():
    design = {"operators": [_null()], "containers": [_comp("slider")],
              "connections": [{"from": "c", "to": "n"}]}
    with pytest.raises(DesignError) as judged:
        _network(design)
    assert str(judged.value) == NO_WIRE["slider"]


def test_a_component_that_lists_something_is_told_to_add_an_out_op(tmp_path):
    """As before: what it lists inside can feed one."""
    design = {"operators": [_comp("slider", operators=[_null("value")]), _null()],
              "connections": [{"from": "c", "to": "n"}]}
    with pytest.raises(ValueError, match="Add an Out op inside 'c' and wire from it"):
        _build(tmp_path, design)


@pytest.mark.requires_kb        # a build asks the KB for the parameter's name
@pytest.mark.parametrize("comp", ["slider", "time"])
def test_a_wire_out_of_a_clone_nobody_read_is_not_checked(tmp_path, comp):
    """The clone of a master of the design, and any clone of the other types."""
    design = {"operators": [_comp("base", "m", operators=[_null()]),
                            _comp(comp, parameters={"clone": "m"}), _null(inputs=["c/out1"])]}
    builder, root = _build(tmp_path, design)
    assert _wires_into(root) == ["c/out1"] and _by_build(builder) == []
    assert [w for w in builder.build_warnings if 'from its "clone" parameter' in w]


# ---- what the guidance shows ---------------------------------------------------------------

def _patterns():
    yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")
    for path in sorted((REPO / "Agents" / "expertise").glob("td_*.yaml")):
        patterns = yaml.safe_load(path.read_text(encoding="utf-8")).get("design_patterns") or {}
        yield from ((name, p["hierarchy"]) for name, p in patterns.items() if "hierarchy" in p)


def test_no_pattern_shows_an_empty_one():
    """A model copies the patterns. The examples in the expert pages go through both tools in
    ``test_guidance_examples.py``."""
    shown = dict(_patterns())
    assert "control_panel" in shown and len(shown) >= 9
    assert {name: said for name, operators in shown.items()
            if (said := _by_the_rule({"operators": operators}))} == {}


# ---- the ways it names work ----------------------------------------------------------------

@pytest.mark.requires_kb
def test_a_design_that_follows_the_advice_gets_none(tmp_path):
    """What the sentences offer, in one panel: a widget, a label inside a button, a Text COMP,
    a Panel CHOP. Both tools take it, and the only word left is about the slider that is bare."""
    label = {"name": "text1", "type": "text", "family": "COMP",
             "parameters": {"text": "Go", "hmode": "fill", "vmode": "fill", "clickthrough": True}}
    design = {"operators": [_in(
        "ui", {"name": "speed", "palette": "sliderVert"},
        _comp("button", "go", parameters={"buttontype": "momentary"}, operators=[label]),
        {"name": "title", "type": "text", "family": "COMP", "parameters": {"text": "Name"}},
        _comp("slider", "bare"),
        {"name": "mouse", "type": "panel", "family": "CHOP",
         "parameters": {"component": "bare", "select": "u v"}},
        _null("a"), _null("b"),
        connections=[{"from": "speed", "to": "a"}, {"from": "mouse", "to": "b"}])]}
    left = [SAYS["slider"].replace("'c'", "'ui/bare'", 1).replace('"c"', '"bare"').replace(
        "op('c')", "op('bare')")]
    report = TDRulesValidator().validate(FormatConverter().from_builder(design))
    assert not report.errors
    assert [w.message for w in report.warnings if w.code == "COMPONENT_BUILT_EMPTY"] == left
    builder, root = _build(tmp_path, design)
    assert builder.build_warnings == left
    assert _wires_into(root, "ui/a") == ["speed/valueOut"]
    assert _wires_into(root, "ui/b") == ["mouse"]
    assert "clickthrough 0 on" in (root / "ui/go/text1.parm").read_text(encoding="utf-8")
