"""Ticket 101, the builder half: a parameter a design leaves out starts where a new operator starts.

Measured on 23 December 2026 (590 operators, TouchDesigner 2025.33550): in a built file a
parameter the design leaves out gets the declared default, the KB's ``default``. An operator
made in TouchDesigner starts elsewhere on 203 parameters (time slicing on for 69 CHOPs, a
Camera COMP five units back, a Render TOP at 1280 x 720, an Execute DAT in Python). The KB
build records that value on the parameter as ``starts_at``, an object with ``val`` or
``expr``, and with ``points_at`` where the value names an operator a built file may not
hold. Where the KB in use has it, both builders write it for a parameter the design
leaves out (``core/starting_values.py``, one call in the tail both builders run).

The KB here is a small one of the test's own, handed to the code: the KB that CI pins has
no ``starts_at``. Its tokens, names and values are TouchDesigner's; ``zz_probe`` is made up,
to show which nodes the pass never touches.

KB-free but for the tests marked ``requires_kb``: a build that writes a parameter of the
design reads the KB's parameter lists.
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

from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge, _parm_line  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402


class _TheModule:
    """``core/starting_values.py`` as the builders hold it (``bridge._STARTS``), looked up
    when a test runs."""

    def __getattr__(self, name):
        return getattr(bridge._STARTS, name)


starts = _TheModule()

UI_RED = "ui.colors['parms.dialog.bg'][0]"


def _p(code, default, start=None, **more):
    record = {"code": code, "default": default, **more}
    if start is not None:
        record["starts_at"] = start
    return record


def _op(name, token, *parameters):
    family = name.rsplit(" ", 1)[1]
    record = {"type": "operator", "name": name, "family": family, "parameters": list(parameters)}
    if token:
        record["build_token"] = token
    return record


PROBE = _p("zz_probe", 0, {"val": 1})

KB = {
    "metadata": {"td_build": "099.2025.33550", "starts_measured_on": "099.2025.33550"},
    "operators": [
        _op("Lag CHOP", "CHOP:lag", _p("lag1", 0.2), _p("timeslice", False, {"val": True}),
            _p("snap", True)),
        _op("Camera COMP", "COMP:cam", _p("tx", 0.0), _p("ty", 0.0),
            _p("tz", 0.0, {"val": 5.0})),
        _op("Text DAT", "DAT:text", _p("language", "input", {"val": "text"})),
        _op("Execute DAT", "DAT:execute", _p("language", "input", {"val": "python"})),
        _op("Render TOP", "TOP:render", _p("outputresolution", "custom"),
            _p("resolutionw", 256, {"val": 1280}), _p("resolutionh", 256, {"val": 720})),
        _op("Parameter COMP", "COMP:parameter", _p("w", 400, {"val": 480}),
            _p("h", 300, {"val": 360}), _p("crop", "off", {"val": "on"}),
            _p("bgalpha", 0.0, {"val": 1.0}), _p("bgcolorr", 0.0, {"expr": UI_RED})),
        _op("Table COMP", "COMP:table", _p("w", 400, {"val": 200}),
            _p("tablealign", "verttb", {"val": "horizlr"}),
            _p("attributes", "", {"val": "./cell_attributes"}),
            _p("tableattributes", "", {"val": "./table_attributes"}),
            _p("tablerows", 3, {"expr": "me.op('in1').numRows/2"}),
            _p("tablecols", 3, {"expr": "me.op('in1').numRows/me.par.tablerows"})),
        # the three the published KB has no build token for
        _op("Slider COMP", None, _p("w", 400, {"val": 100}), _p("h", 300, {"val": 20}),
            _p("value0", 0.0, {"val": 0.5}), _p("enablecloning", True, {"val": False}),
            _p("enableexternaltox", True, {"val": False}),
            # (two with the KB's mark, as the KB build writes them; the other entries
            # like them are held back by the look of the value alone)
            _p("top", "", {"val": "./back", "points_at": "own_operators"}),
            _p("clone", "", {"expr": "op.TDTox.op('defaultCOMPs/slider')",
                             "points_at": "touchdesigner"})),
        _op("Button COMP", None, _p("buttontype", "momentary", {"val": "toggledown"}),
            _p("clone", "", {"expr": "op.TDTox.op('defaultCOMPs/button')"})),
        _op("Annotate COMP", None, _p("parentshortcut", "", {"val": "Annotate"}),
            _p("ext0promote", False, {"val": True}),
            _p("opviewer", "./out1", {"val": "./annotation"}),
            _p("ext0object", "", {"val": "op.TDAnnotate.mod.AnnotateExt.AnnotateExt(me)"}),
            _p("clone", "", {"expr": "op.TDAnnotate.op('annotate', includeUtility=True)"}),
            _p("encloseops", True,
               {"expr": "me.EncloseOPs if hasattr(me, 'EncloseOPs') else True"}),
            _p("layerzone", "belowgrid",
               {"expr": "0 if hasattr(me, 'EncloseOPs') and me.EncloseOPs else 1"})),
        _op("Field COMP", "COMP:field", _p("w", 400, {"val": 100}),
            _p("top", "", {"val": "./text"})),
        _op("Animation COMP", "COMP:animation", _p("opviewer", "./out1", {"val": "./out"})),
        _op("Time COMP", "COMP:time", _p("clone", "", {"val": "/sys/local/time"})),
        _op("Bullet Solver COMP", "COMP:bsolver", _p("actors", "*", {"val": "./*"})),
        # a helper DAT's link, should a KB ever carry one
        _op("Script CHOP", "CHOP:script", _p("timeslice", False),
            _p("callbacks", "", {"val": "script1_callbacks"})),
        _op("Script POP", "POP:script", _p("callbacks", "", {"val": "script1_callbacks"})),
        _op("Line POP", "POP:line", _p("pt1posx", 0.0, {"val": 1.0}),
            _p("pt1posy", 0.0, {"val": 1.0})),
        _op("Text TOP", "TOP:text", _p("resmult", True, {"val": False}),
            {"code": "font", "machine_menu": True, "starts_at": {"val": "a font"}}),
        _op("Web Server DAT", "DAT:webserver", _p("language", "input", {"val": "text"}),
            _p("minprotocol", "tls12")),
        _op("MQTT Client DAT", "DAT:mqttclient", _p("maxinflight", 0, {"expr": ""})),
        _op("Audio VST CHOP", "CHOP:audiovst", _p("timeslice", False, {"val": True}),
            _p("tempo", 120.0, {"val": 120.0}), _p("signature1", 4, {"val": 4})),
        _op("GLSL TOP", "TOP:glsl", _p("glslversion", "glsl330", {"val": "glsl430"}),
            _p("pixeldat", "")),
        _op("Ramp TOP", "TOP:ramp", _p("dat", "")),
        _op("Noise TOP", "TOP:noise", _p("period", 1.0)),
        # nodes the build writes itself, and helper DATs: never a design's node
        _op("Table DAT", "DAT:table", PROBE),
        _op("Container COMP", "COMP:container", PROBE),
        _op("Window COMP", "COMP:window", PROBE),
        _op("Base COMP", "COMP:base", PROBE),
    ],
}

# Ticket 100's twelve: a built file starts them at the value of the older build its
# ``.build`` file names. A new operator starts them at the declared default.
OLDER_BUILD = {
    "Extrude POP": ["axis"], "Alembic In POP": ["indexunit", "loadtype", "sampleratemode"],
    "Sphere POP": ["legacyorient"], "Web Server DAT": ["minprotocol"],
    "Texture Map POP": ["outsidenearfaru", "outsidenearfarv", "outsidenearfarw"],
    "SOP to POP": ["polygons"], "Lag CHOP": ["snap"], "Point File In POP": ["splatformat"],
}


def _without_the_field(kb):
    kb = copy.deepcopy(kb)
    kb["metadata"].pop("starts_measured_on", None)
    for record in kb["operators"]:
        for parameter in record["parameters"]:
            parameter.pop("starts_at", None)
    return kb


def _kb_file(folder, kb=KB):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "operators.json"
    path.write_text(json.dumps(kb), encoding="utf-8")
    return path


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """The small KB as the KB in use."""
    path = _kb_file(tmp_path / "kb")
    monkeypatch.setattr(bridge._STARTS, "kb_source", lambda: path)
    return path


@pytest.fixture
def old_kb(tmp_path, monkeypatch):
    """The same KB before the field existed: what CI pins and what is published today."""
    path = _kb_file(tmp_path / "kb_old", _without_the_field(KB))
    monkeypatch.setattr(bridge._STARTS, "kb_source", lambda: path)
    return path


def _builder(tmp_path, tox):
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
    return b


def _build(tmp_path, design, tox):
    """Build up to the collapse step: (the builder, the folder of the top level)."""
    b = _builder(tmp_path, tox)
    before = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    assert design == before, "the builder wrote into the caller's design"
    return b, tmp_path / ("p.tox.dir/p" if tox else "p.toe.dir/project1")


def _lines(path) -> list:
    return [ln for ln in Path(path).read_text(encoding="utf-8").split("\n") if ln and ln != "?"]


def _parm(top, rel) -> dict:
    """{parameter: the rest of its line}; a parameter written twice fails here."""
    out = {}
    for line in _lines(top / f"{rel}.parm"):
        name, _, rest = line.partition(" ")
        assert name not in out, f"{name} is written twice in {rel}.parm"
        out[name] = rest
    return out


def _files(folder) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _node(name, kind, **more):
    return {"name": name, "type": kind, **more}


BOTH = pytest.mark.parametrize("tox", [True, False], ids=["tox", "toe"])
# Ticket 100: a Lag CHOP's `snap`, which the file's build number would start elsewhere, is
# written by the operator's own writer when a design leaves it out, before this pass runs.
SNAP = {"snap": "0 on"}


# --------------------------------------------------------------------------------------
# What is read from the KB
# --------------------------------------------------------------------------------------

def test_the_field_is_read_by_token():
    got = starts.load(KB)
    assert got and got.measured_on == "099.2025.33550"
    assert got.values["CHOP:lag"] == {"timeslice": (True, None)}
    assert got.values["COMP:cam"] == {"tz": (5.0, None)}
    assert got.values["DAT:execute"] == {"language": ("python", None)}
    # an expression keeps the declared default as its constant
    assert got.values["COMP:parameter"]["bgcolorr"] == (0.0, UI_RED)


def test_an_operator_without_a_build_token_is_found_by_its_name():
    got = starts.load(KB)
    assert got.values["COMP:slider"]["w"] == (100, None)
    assert got.values["COMP:button"] == {"buttontype": ("toggledown", None)}


def test_it_is_read_from_a_file_and_again_when_the_file_changes(tmp_path):
    path = _kb_file(tmp_path)
    assert starts.load(path).values["CHOP:lag"] == {"timeslice": (True, None)}
    changed = copy.deepcopy(KB)
    changed["operators"][0]["parameters"][1]["starts_at"] = {"val": False}
    changed["operators"][0]["parameters"][1]["default"] = True
    path.write_text(json.dumps(changed) + "\n", encoding="utf-8")
    assert starts.load(path).values["CHOP:lag"] == {"timeslice": (False, None)}


def test_a_kb_without_the_field_gives_nothing(tmp_path):
    old = _without_the_field(KB)
    assert not starts.load(old) and not starts.load(_kb_file(tmp_path, old))
    assert starts.load(old).values == {} and starts.load(old).measured_on == ""


def test_no_kb_at_all_gives_nothing(tmp_path):
    assert not starts.load(tmp_path / "nothing" / "operators.json")


@pytest.mark.parametrize("start", [None, "text", 5, [], {}, {"val": None}, {"val": [1, 2]},
                                   {"val": {"a": 1}}, {"expr": 7}, {"value": 3},
                                   {"val": "two\nlines"}, {"expr": "   "}])
def test_an_entry_that_is_no_value_is_left_out_and_never_stops_a_build(start):
    record = _op("Noise TOP", "TOP:noise", {"code": "period", "default": 1.0, "starts_at": start})
    got = starts.load({"operators": [record, "junk", {"name": "x"}, {"parameters": "junk"}]})
    assert got.values == {}


# --------------------------------------------------------------------------------------
# What is never written, and why
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("token, code, why", [
    # an operator inside the component, which a built component does not have
    ("COMP:slider", "top", "INSIDE"),
    ("COMP:field", "top", "INSIDE"),
    ("COMP:table", "attributes", "INSIDE"),
    ("COMP:table", "tableattributes", "INSIDE"),
    ("COMP:table", "tablerows", "INSIDE"),
    ("COMP:table", "tablecols", "INSIDE"),
    ("COMP:annotate", "opviewer", "INSIDE"),
    ("COMP:animation", "opviewer", "INSIDE"),
    # a component of TouchDesigner's own, or an extension that comes from one
    ("COMP:slider", "clone", "BUILT_IN"),
    ("COMP:button", "clone", "BUILT_IN"),
    ("COMP:annotate", "clone", "BUILT_IN"),
    ("COMP:annotate", "ext0object", "BUILT_IN"),
    ("COMP:annotate", "encloseops", "BUILT_IN"),
    ("COMP:annotate", "layerzone", "BUILT_IN"),
    ("COMP:time", "clone", "BUILT_IN"),
    # a plain value, but a line of a note: the build adds none (ticket 282)
    ("COMP:annotate", "parentshortcut", "NOTE_LINE"),
    ("COMP:annotate", "ext0promote", "NOTE_LINE"),
    # the link to a helper DAT: the docking table writes it (ticket 103 for the three
    # operators that get no helper)
    ("CHOP:script", "callbacks", "HELPER"),
    ("POP:script", "callbacks", "HELPER"),
    # a field of a sequence block: TouchDesigner makes the block itself (ticket 102)
    ("POP:line", "pt1posx", "ITEM"),
    ("POP:line", "pt1posy", "ITEM"),
    # a menu TouchDesigner fills from the machine
    ("TOP:text", "font", "MACHINE"),
    # what a left-out parameter gets anyway
    ("CHOP:audiovst", "tempo", "SAME"),
    ("CHOP:audiovst", "signature1", "SAME"),
    # an expression with no text
    ("DAT:mqttclient", "maxinflight", "UNREADABLE"),
])
def test_what_is_left_out_says_why(token, code, why):
    got = starts.load(KB)
    assert code not in got.values.get(token, {})
    assert got.left_out[token][code] == getattr(starts, why)


@pytest.mark.parametrize("start, why", [
    ({"val": "back", "points_at": "own_operators"}, "INSIDE"),
    ({"expr": "me.par.w / 2", "points_at": "own_operators"}, "INSIDE"),
    ({"val": "TDTox/defaultCOMPs", "points_at": "touchdesigner"}, "BUILT_IN"),
    ({"val": "back", "points_at": "a word of a later KB"}, "POINTS_AT"),
    ({"val": "back", "points_at": True}, "POINTS_AT"),
])
def test_a_value_the_kb_marks_as_pointing_at_an_operator_is_never_written(start, why):
    """The KB's own mark, ``points_at``, holds a value back whatever it looks like (these
    would all be written by their look alone)."""
    marked = _op("Noise TOP", "TOP:noise", {"code": "panel", "default": "", "starts_at": start},
                 _p("period", 1.0, {"val": 2.0}))
    got = starts.load({"operators": [marked]})
    assert got.values == {"TOP:noise": {"period": (2.0, None)}}
    assert got.left_out == {"TOP:noise": {"panel": getattr(starts, why)}}
    unmarked = copy.deepcopy(marked)
    del unmarked["parameters"][0]["starts_at"]["points_at"]
    assert "panel" in starts.load({"operators": [unmarked]}).values["TOP:noise"]


def test_a_pattern_over_the_inside_is_written():
    # './*' names no operator: it matches whatever the design puts inside
    assert starts.load(KB).values["COMP:bsolver"] == {"actors": ("./*", None)}


def test_the_plain_values_beside_a_left_out_one_are_written():
    got = starts.load(KB)
    assert got.values["COMP:slider"] == {
        "w": (100, None), "h": (20, None), "value0": (0.5, None),
        "enablecloning": (False, None), "enableexternaltox": (False, None)}
    assert got.values["COMP:table"] == {"w": (200, None), "tablealign": ("horizlr", None)}
    # ... but on an Annotate COMP, whose lines the build does not add (ticket 282)
    assert "COMP:annotate" not in got.values
    assert got.values["TOP:text"] == {"resmult": (False, None)}


@pytest.mark.parametrize("equal", [False, True], ids=["no field", "the declared default"])
def test_the_twelve_of_ticket_100_are_not_written(tmp_path, equal):
    """Their difference is the build number in the file, which ticket 100 changes. A new
    operator starts them at the declared default, so the KB has no starting value for
    them; one that repeats the declared default is not written either."""
    defaults = {"axis": "z", "indexunit": "seconds", "loadtype": "nextframe",
                "sampleratemode": "filefps", "legacyorient": False, "minprotocol": "tls12",
                "outsidenearfaru": -1.0, "outsidenearfarv": -1.0, "outsidenearfarw": -1.0,
                "polygons": "fiveandmoretoclosedlinestrip", "snap": True, "splatformat": "auto"}
    assert sorted(defaults) == sorted(c for codes in OLDER_BUILD.values() for c in codes)
    records = [_op(name, None, *[_p(c, defaults[c], {"val": defaults[c]} if equal else None)
                                 for c in codes], _p("zz_probe", 0, {"val": 1}))
               for name, codes in OLDER_BUILD.items()]
    got = starts.load({"operators": records})
    assert len(got.values) == len(OLDER_BUILD)
    for token, values in got.values.items():
        assert values == {"zz_probe": (1, None)}, token


# --------------------------------------------------------------------------------------
# The lines
# --------------------------------------------------------------------------------------

def test_lines_are_added_before_the_closing_mark():
    values = {"timeslice": (True, None), "tz": (5.0, None), "bgcolorr": (0.0, UI_RED)}
    text, wrote = starts.complete("?\nlag1 0 0.5\n?\n", values, _parm_line)
    assert wrote == 3
    assert text == ("?\nlag1 0 0.5\ntimeslice 0 on\ntz 0 5.0\n"
                    f"bgcolorr 49 0.0 {UI_RED}\n?\n")
    assert starts.complete("?\n?\n", {"timeslice": (True, None)}, _parm_line) == (
        "?\ntimeslice 0 on\n?\n", 1)


def test_a_value_with_a_space_is_one_token():
    values = {"label": ("two words", None), "empty": ("", None),
              "rate": (0, "me.time.rate + 1")}
    text, _ = starts.complete("?\n?\n", values, _parm_line)
    assert text == '?\nlabel 0 "two words"\nempty 0 ""\nrate 49 0 "me.time.rate + 1"\n?\n'


@pytest.mark.parametrize("line", ["timeslice 0 off", "timeslice 49 0 me.digits",
                                  "TimeSlice 0 off", 'timeslice 0 "a b"'])
def test_a_name_the_file_already_has_is_never_written(line):
    text = f"?\nlag1 0 0.5\n{line}\n?\n"
    assert starts.complete(text, {"timeslice": (True, None)}, _parm_line) == (text, 0)


def test_the_second_line_of_a_text_is_no_parameter():
    """A title of two lines whose second one begins like a parameter's name (ticket 260)."""
    text, wrote = starts.complete('?\ntext 0 "one\nfont two"\n?\n', {"font": ("Arial", None)},
                                  _parm_line)
    assert (text, wrote) == ('?\ntext 0 "one\nfont two"\nfont 0 Arial\n?\n', 1)


@pytest.mark.parametrize("text", ["", "?\n", "lag1 0 0.5\n", "?\nlag1 0 0.5\n", "?\r\n?\r\n"])
def test_a_file_of_another_shape_is_left_alone(text):
    assert starts.complete(text, {"timeslice": (True, None)}, _parm_line) == (text, 0)


# --------------------------------------------------------------------------------------
# The values the KB build writes (the KB half of the ticket)
# --------------------------------------------------------------------------------------

# kb_build/corrections.py writes this file's values on the parameter records, as they are.
THE_DATA = _REPO_ROOT / "kb_build" / "corrections_data" / "starting-values-2025.33550.json"

# Of its 199 values on 135 operators, the 20 a build never writes.
LEFT_OUT_OF_THE_DATA = {
    "Animation COMP": {"opviewer": "INSIDE"},
    "Annotate COMP": {"opviewer": "INSIDE", "ext0object": "BUILT_IN", "clone": "BUILT_IN",
                      "encloseops": "BUILT_IN", "layerzone": "BUILT_IN",
                      "includeinorder": "NOTE_LINE", "ext0promote": "NOTE_LINE",
                      "parentshortcut": "NOTE_LINE"},
    "Button COMP": {"clone": "BUILT_IN"},
    "Field COMP": {"top": "INSIDE"},
    "Slider COMP": {"top": "INSIDE", "clone": "BUILT_IN"},
    "Table COMP": {"attributes": "INSIDE", "tableattributes": "INSIDE", "tablerows": "INSIDE",
                   "tablecols": "INSIDE"},
    "Time COMP": {"clone": "BUILT_IN"},
    "Line POP": {"pt1posx": "ITEM", "pt1posy": "ITEM"},
}
WRITTEN_PER_FAMILY = {"CHOP": 88, "COMP": 38, "TOP": 35, "DAT": 17, "MAT": 1}


def _the_data() -> dict:
    return json.loads(THE_DATA.read_text(encoding="utf-8"))


def test_each_value_of_the_kb_half_is_written_or_left_out_for_a_reason():
    """The rules of this module against the real values, read as a registry of their own
    (no build tokens: the operator's name gives the token)."""
    data = _the_data()
    records = [{"name": name, "family": name.rsplit(" ", 1)[1],
                "parameters": [{"code": code, "starts_at": start}
                               for code, start in parameters.items()]}
               for name, parameters in data["operators"].items()]
    got = starts.load({"metadata": {"starts_measured_on": data["td_build"]},
                       "operators": records})
    assert got.measured_on == "099.2025.33550"
    token = {record["name"]: starts.token_of(record) for record in records}

    left_out = {name: {code: getattr(starts, why) for code, why in codes.items()}
                for name, codes in LEFT_OUT_OF_THE_DATA.items()}
    assert {name: got.left_out[token[name]] for name in data["operators"]
            if token[name] in got.left_out} == left_out
    written = {}
    for name, parameters in data["operators"].items():
        codes = set(parameters) - set(LEFT_OUT_OF_THE_DATA.get(name, ()))
        assert set(got.values.get(token[name], {})) == codes, name
        family = name.rsplit(" ", 1)[1]
        written[family] = written.get(family, 0) + len(codes)
    assert {family: n for family, n in written.items() if n} == WRITTEN_PER_FAMILY
    assert sum(WRITTEN_PER_FAMILY.values()) == 179 and len(got.values) == 131

    # every value the KB marks as pointing at an operator is among the ones left out
    marked = {(name, code) for name, parameters in data["operators"].items()
              for code, start in parameters.items() if "points_at" in start}
    assert len(marked) == 13
    assert marked <= {(name, code) for name, codes in LEFT_OUT_OF_THE_DATA.items()
                      for code in codes}
    # and the only expressions a build writes read TouchDesigner's own colours
    assert {(t, code): expr for t, values in got.values.items()
            for code, (_, expr) in values.items() if expr} == {
        ("COMP:parameter", f"bgcolor{c}"): f"ui.colors['parms.dialog.bg'][{i}]"
        for i, c in enumerate("rgb")}


@pytest.fixture(scope="module")
def kb_with_the_data(tmp_path_factory):
    """The KB in use with the values laid over it, as the KB build lays them, and one
    node for each of their operators: (the KB file, the nodes, {node: operator name})."""
    from paths import KB_OPERATORS
    data = _the_data()
    kb = json.loads(Path(KB_OPERATORS).read_text(encoding="utf-8"))
    nodes, operator_of = [], {}
    for record in kb["operators"]:
        mine = data["operators"].get(record.get("name"))
        if not mine or record["name"] in operator_of.values():
            continue
        for parameter in record["parameters"]:
            if parameter.get("code") in mine:
                parameter["starts_at"] = mine[parameter["code"]]
        name = "".join(c for c in record["name"].lower() if c.isalnum()) + "1"
        family = record["family"]
        if record.get("build_token"):
            nodes.append(_node(name, record["build_token"]))
        else:       # the three the published KB has no build token for
            nodes.append(_node(name, record["name"][:-len(family)].strip().lower(),
                               family=family))
        operator_of[name] = record["name"]
    return _kb_file(tmp_path_factory.mktemp("kb_with_the_data"), kb), nodes, operator_of


@pytest.mark.requires_kb
@BOTH
def test_a_design_holding_every_operator_of_the_kb_half(tmp_path, monkeypatch,
                                                        kb_with_the_data, tox):
    """One design that holds all 135 operators and sets nothing: 179 values are written,
    the same by both builders, each once."""
    path, nodes, operator_of = kb_with_the_data
    data = _the_data()["operators"]
    assert len(nodes) == len(data) == 135
    monkeypatch.setattr(bridge._STARTS, "kb_source", lambda: path)

    b, top = _build(tmp_path, {"operators": copy.deepcopy(nodes)}, tox)
    per_family = {}
    for name, operator in operator_of.items():
        left_out = set(LEFT_OUT_OF_THE_DATA.get(operator, ()))
        got = set(_parm(top, name))            # (fails on a name written twice)
        assert set(data[operator]) - left_out <= got, operator
        assert not left_out & got, operator
        family = operator.rsplit(" ", 1)[1]
        per_family[family] = per_family.get(family, 0) + len(set(data[operator]) - left_out)
    assert {family: n for family, n in per_family.items() if n} == WRITTEN_PER_FAMILY
    assert b.starting_values == 179
    # among the 135, with nothing inside: a Geometry COMP, and the seven TouchDesigner fills
    bare = [w for w in b.build_warnings if " COMP) will be empty" in w]
    [empty] = [w for w in b.build_warnings if w not in bare]
    assert "(Geometry COMP) will draw nothing" in empty
    assert sorted(w.partition(" COMP) will be empty")[0].partition("(")[2] for w in bare) == [
        "Animation", "Annotate", "Button", "Field", "Slider", "Table", "Time"]


# --------------------------------------------------------------------------------------
# Both builders
# --------------------------------------------------------------------------------------

DESIGN = {"operators": [
    _node("lag1", "CHOP:lag"), _node("cam1", "COMP:cam"), _node("text1", "DAT:text"),
    _node("exec1", "DAT:execute"), _node("render1", "TOP:render"),
    _node("pars1", "COMP:parameter"), _node("noise1", "TOP:noise")]}


@BOTH
def test_a_left_out_parameter_is_written_with_its_starting_value(tmp_path, kb, tox):
    b, top = _build(tmp_path, copy.deepcopy(DESIGN), tox)
    assert _parm(top, "lag1") == {"timeslice": "0 on", **SNAP}
    assert _parm(top, "cam1") == {"tz": "0 5.0"}
    assert _parm(top, "text1") == {"language": "0 text"}
    assert _parm(top, "exec1") == {"language": "0 python"}
    assert _parm(top, "render1") == {"resolutionw": "0 1280", "resolutionh": "0 720"}
    assert _parm(top, "noise1") == {}
    assert b.starting_values == 11


@BOTH
def test_an_expression_is_written_as_an_expression(tmp_path, kb, tox):
    _, top = _build(tmp_path, copy.deepcopy(DESIGN), tox)
    assert _parm(top, "pars1") == {"w": "0 480", "h": "0 360", "crop": "0 on",
                                   "bgalpha": "0 1.0", "bgcolorr": f"49 0.0 {UI_RED}"}


@BOTH
def test_a_kb_without_the_field_builds_byte_for_byte_as_before(tmp_path, old_kb, tox, monkeypatch):
    design = {"operators": DESIGN["operators"] + [
        _node("ramp1", "TOP:ramp"), _node("script1", "CHOP:script"),
        _node("geo1", "COMP:geo", operators=[_node("in1", "SOP:in")])]}
    b, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    assert b.starting_values == 0
    monkeypatch.setattr(bridge._STARTS, "write", lambda *a, **k: 0)     # the build before the pass
    _, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    assert _files(top.parent) == _files(was.parent)


@BOTH
def test_only_the_parm_files_of_design_nodes_change(tmp_path, kb, tox, monkeypatch):
    design = {"operators": DESIGN["operators"] + [
        _node("ramp1", "TOP:ramp"), _node("table1", "DAT:table")]}
    _, top = _build(tmp_path / "now", copy.deepcopy(design), tox)
    monkeypatch.setattr(bridge._STARTS, "write", lambda *a, **k: 0)
    _, was = _build(tmp_path / "before", copy.deepcopy(design), tox)
    now, before = _files(top.parent), _files(was.parent)
    assert sorted(now) == sorted(before)
    changed = sorted(name for name in now if now[name] != before[name])
    root = top.name
    assert changed == sorted(f"{root}/{n}.parm" for n in (
        "lag1", "cam1", "text1", "exec1", "render1", "pars1", "table1"))
    for name in changed:        # the lines of before, in their order, then the new ones
        assert b"\r" not in now[name]
        kept = before[name].decode().split("\n")[:-2]
        assert now[name].decode().split("\n")[:len(kept)] == kept


@BOTH
def test_nodes_the_build_makes_itself_are_not_touched(tmp_path, kb, tox):
    """zz_probe stands on Table DAT, Container, Window and Base COMP in the small KB: the
    design's Table DAT gets it; the keys table docked to a Ramp TOP, the root component,
    the perform window and a parent made up for the "parent" form do not."""
    design = {"operators": [_node("ramp1", "TOP:ramp"), _node("table1", "DAT:table"),
                            _node("lag1", "CHOP:lag", parent="made_up")]}
    b, top = _build(tmp_path, design, tox)
    assert _parm(top, "table1") == {"zz_probe": "0 1"}
    assert "zz_probe" not in _parm(top, "ramp1_keys")
    assert _parm(top, "ramp1")["dat"] == "0 ramp1_keys"
    assert "zz_probe" not in _parm(top.parent, top.name)
    assert _parm(top, "made_up") == {}
    assert _parm(top, "made_up/lag1") == {"timeslice": "0 on", **SNAP}
    if not tox:
        assert "zz_probe" not in _parm(top.parent, "perform")
    assert b.starting_values == 2


@BOTH
def test_every_depth_and_every_writer(tmp_path, kb, tox):
    """A container, an operator that is a component with children, an operator inside
    each, and the parent of the "parent" form."""
    design = {
        "operators": [
            _node("cam1", "COMP:cam", operators=[_node("lag1", "CHOP:lag")]),
            _node("pars1", "COMP:parameter"),
            _node("exec1", "DAT:execute", parent="pars1")],
        "containers": [{"name": "box", "operators": [
            _node("lag2", "CHOP:lag"),
            _node("cam2", "COMP:cam", operators=[_node("text1", "DAT:text")])]}]}
    b, top = _build(tmp_path, design, tox)
    assert _parm(top, "cam1") == {"tz": "0 5.0"}
    assert _parm(top, "cam1/lag1") == {"timeslice": "0 on", **SNAP}
    assert _parm(top, "pars1")["bgcolorr"] == f"49 0.0 {UI_RED}"
    assert _parm(top, "pars1/exec1") == {"language": "0 python"}
    assert _parm(top, "box") == {"zz_probe": "0 1"}          # a design's own container
    assert _parm(top, "box/lag2") == {"timeslice": "0 on", **SNAP}
    assert _parm(top, "box/cam2") == {"tz": "0 5.0"}
    assert _parm(top, "box/cam2/text1") == {"language": "0 text"}
    assert b.starting_values == 12


@BOTH
def test_a_glsl_top_with_uniforms_gets_its_one_line(tmp_path, kb, tox):
    design = {"operators": [_node("g1", "TOP:glsl", shader="out vec4 c; void main(){c=vec4(1);}",
                                  uniforms={"uTime": 1.0})]}
    b, top = _build(tmp_path, design, tox)
    got = _parm(top, "g1")
    assert got["glslversion"] == "0 glsl430" and got["pixeldat"] == "0 g1_pixel"
    assert got["vec0name"] == "0 uTime" and b.starting_values == 1


@BOTH
def test_a_component_loaded_from_a_file_gets_none(tmp_path, kb, tox):
    """Its parameters come with the file it loads."""
    (tmp_path / "comp").mkdir()
    design = {"operators": [
        _node("s1", "slider", family="COMP", external_tox="comp/s.tox"),
        _node("s2", "COMP:slider"),
        {"name": "bloom1", "palette": "bloom"}]}
    b, top = _build(tmp_path, design, tox)
    assert _parm(top, "s1") == {"externaltox": "0 comp/s.tox", "enableexternaltox": "0 on"}
    assert _parm(top, "s2") == {"w": "0 100", "h": "0 20", "value0": "0 0.5",
                                "enablecloning": "0 off", "enableexternaltox": "0 off"}
    assert "w" not in _parm(top, "bloom1") and b.starting_values == 5


@BOTH
def test_a_type_the_kb_does_not_know_gets_none(tmp_path, kb, tox):
    b, top = _build(tmp_path, {"operators": [_node("a", "CHOP:nosuch"), _node("b", "TOP:null")]},
                    tox)
    assert _parm(top, "a") == {} and _parm(top, "b") == {} and b.starting_values == 0


@BOTH
def test_a_second_build_of_one_design_is_the_same(tmp_path, kb, tox):
    design = copy.deepcopy(DESIGN)
    b1, top = _build(tmp_path, design, tox)
    first = _files(top.parent)
    b2, top = _build(tmp_path, design, tox)
    assert _files(top.parent) == first and b1.starting_values == b2.starting_values == 11


def test_a_writer_called_alone_writes_none(tmp_path, kb):
    """The pass is the build's; a direct call of a writer skips it, as it skips the
    build's own check."""
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.project_dir = tmp_path
    b._write_operator(_node("lag1", "CHOP:lag"), "p", 0)
    # ticket 100's line is the writer's own (SNAP); the pass writes nothing
    assert _lines(tmp_path / "p" / "lag1.parm") == ["snap 0 on"] and b.starting_values == 0


# --------------------------------------------------------------------------------------
# A parameter the design sets is never overwritten (the builds read the KB's parameter lists)
# --------------------------------------------------------------------------------------

def _lag(**more):
    return _node("lag1", "lag", family="CHOP", **more)


def _cam(**more):
    return _node("cam1", "camera", family="COMP", **more)


SET = [
    (_lag(parameters={"timeslice": False}), "timeslice", "0 off", 0),
    (_lag(params={"timeslice": False}), "timeslice", "0 off", 0),
    (_lag(parameters={"timeslice": 0}), "timeslice", "0 0", 0),
    (_lag(parameters={"timeslice": "off"}), "timeslice", "0 off", 0),
    (_lag(parameters={"timeslice": True}), "timeslice", "0 on", 0),
    (_lag(parameters={"timeslice": {"value": False}}), "timeslice", "0 off", 0),
    (_lag(params={"timeslice": {"value": False, "mode": "constant"}}), "timeslice", "0 off", 0),
    (_lag(parameters={"timeslice": {"expr": "me.digits"}}), "timeslice", "49 0 me.digits", 0),
    (_lag(params={"timeslice": {"value": "me.digits", "mode": "expression"}}),
     "timeslice", "49 0 me.digits", 0),
    (_lag(expressions={"timeslice": "me.digits"}), "timeslice", "49 0 me.digits", 0),
    (_lag(parameters={"TIMESLICE": False}), "timeslice", "0 off", 0),
    (_lag(parameters={"timeSlice": False}), "timeslice", "0 off", 0),
    (_cam(parameters={"tz": 0}), "tz", "0 0", 0),
    (_cam(parameters={"tz": 0.0}), "tz", "0 0.0", 0),
    (_cam(parameters={"t": [1, 2, 3]}), "tz", "0 3", 0),
    (_cam(parameters={"translate": [1, 2, 0]}), "tz", "0 0", 0),
    (_cam(parameters={"t": [1, 2, {"expr": "me.digits"}]}), "tz", "49 0 me.digits", 0),
    (_cam(expressions={"tz": "absTime.seconds"}), "tz", "49 0 absTime.seconds", 0),
    (_node("render1", "render", family="TOP", parameters={"resolution": [640, 360]}),
     "resolutionh", "0 360", 0),
    (_node("render1", "render", family="TOP", parameters={"resolutionw": 640,
                                                          "resolutionh": 360}),
     "resolutionw", "0 640", 0),
    (_node("text1", "text", family="DAT", parameters={"language": "input"}),
     "language", "0 input", 0),
    (_node("pars1", "parameter", family="COMP", parameters={"bgcolorr": 0.25}),
     "bgcolorr", "0 0.25", 4),
]


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("op, code, line, others", SET,
                         ids=[f"{i}:{row[1]}" for i, row in enumerate(SET)])
def test_a_parameter_the_design_sets_is_never_overwritten(tmp_path, kb, tox, op, code, line,
                                                          others):
    """``others``: the starting values written beside it, for what the design leaves out."""
    b, top = _build(tmp_path, {"operators": [copy.deepcopy(op)]}, tox)
    got = _parm(top, op["name"])              # (fails on a name written twice)
    assert got[code] == line
    assert b.starting_values == others


@pytest.mark.requires_kb
@BOTH
def test_a_name_the_design_reader_refuses_is_a_parameter_left_out(tmp_path, kb, tox):
    """A label the operator does not have: the build says the value was left out, and what is
    left out starts where a new operator starts. (The label it has, "Time Slice", is a name
    like any other since ticket 273.)"""
    b, top = _build(tmp_path, {"operators": [_lag(parameters={"Time Slicing": False})]}, tox)
    assert _parm(top, "lag1") == {"timeslice": "0 on", **SNAP}
    assert b.starting_values == 1
    assert any("'Time Slicing'" in w and "left out" in w for w in b.build_warnings)


@pytest.mark.requires_kb
@BOTH
def test_an_expression_listed_apart_from_its_operator_counts_as_set(tmp_path, kb, tox):
    design = {"operators": [_lag(), _cam()], "expressions": [
        {"operator": "lag1", "param": "timeslice", "expression": "me.digits"},
        {"parameter": "cam1/tz", "expression": "absTime.seconds"}]}
    b, top = _build(tmp_path, design, tox)
    assert _parm(top, "lag1") == {"timeslice": "49 0 me.digits", **SNAP}
    assert _parm(top, "cam1") == {"tz": "49 0 absTime.seconds"}
    assert b.starting_values == 0


@pytest.mark.requires_kb
@BOTH
def test_the_part_of_a_vector_the_design_leaves_out_is_written(tmp_path, kb, tox):
    b, top = _build(tmp_path, {"operators": [_cam(parameters={"t": [1, 2]})]}, tox)
    assert _parm(top, "cam1") == {"tx": "0 1", "ty": "0 2", "tz": "0 5.0"}
    assert b.starting_values == 1


@pytest.mark.requires_kb
@BOTH
def test_a_helper_link_is_the_docking_tables(tmp_path, kb, tox):
    """Script CHOP: the build docks the callbacks DAT and links it. A starting value for
    ``callbacks`` is never written, whether the design names its own DAT or not."""
    design = {"operators": [
        _node("script1", "script", family="CHOP"),
        _node("script2", "script", family="CHOP", parameters={"callbacks": "mine"}),
        _node("mine", "text", family="DAT", content="# mine\n")]}
    _, top = _build(tmp_path, design, tox)
    assert _parm(top, "script1") == {"callbacks": "0 script1_callbacks"}
    assert _parm(top, "script2") == {"callbacks": "0 mine"}
    assert _parm(top, "script1_callbacks")["language"] == "0 python"
    assert _parm(top, "mine") == {"language": "0 text"}


# --------------------------------------------------------------------------------------
# The build's answer
# --------------------------------------------------------------------------------------

@pytest.mark.requires_kb
def test_the_answer_says_how_many(tmp_path, kb):
    import mcp_server as srv
    for mode in ("tox", "toe"):
        for route in ("design", "network_design"):
            args = (None, copy.deepcopy(DESIGN)) if route == "design" else (
                copy.deepcopy(DESIGN), None)
            out = asyncio.run(srv._run_build(*args, None, f"a_{mode}_{route}",
                                             str(tmp_path), mode))
            if out["status"] != "SUCCESS":
                pytest.skip(f"no TouchDesigner file tools here: {out['message'][:80]}")
            assert out["starting_values_written"] == 11, (mode, route)


@pytest.mark.requires_kb
def test_the_answer_is_unchanged_on_a_kb_without_the_field(tmp_path, old_kb):
    import mcp_server as srv
    for mode in ("tox", "toe"):
        out = asyncio.run(srv._run_build(None, copy.deepcopy(DESIGN), None, f"o_{mode}",
                                         str(tmp_path), mode))
        if out["status"] != "SUCCESS":
            pytest.skip(f"no TouchDesigner file tools here: {out['message'][:80]}")
        assert "starting_values_written" not in out
