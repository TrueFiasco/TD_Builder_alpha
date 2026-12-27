"""Tickets 261 and 273: a word or a label a design gives for a parameter.

A design may name a parameter by a word people use (``freq`` for ``frequency`` on an LFO
CHOP) or by its label in the dialog ("Filter Size" for ``size`` on a Blur TOP). Three things
went wrong on the way to the parameter's own name:

  * 19 of the 53 words of the hand-written table led to a name the operator does not have,
    and ``adjusted`` reported each as a repair;
  * the table and the labels were looked up by the design's spelling of the type, so
    ``"type": "lfoCHOP"`` found nothing;
  * a label with a space was never found, a label of a switch took any value, a label of
    several parameters went to the first, and ``params`` was checked against the word.

Now one step (``core/param_names.name_step``), asked by the parameter walk both builders and
td_validate share. The first part runs on a made-up knowledge base shaped like the real
records; the tests marked ``requires_kb`` ask the real one and the tool.
"""
from __future__ import annotations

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

from core import (menu_index, menu_values, op_types, param_groups, param_names,  # noqa: E402
                  repeating_blocks)
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.semantic_validator import SemanticValidator  # noqa: E402

both = pytest.mark.parametrize("mode", ["toe", "tox"])
deep = pytest.mark.parametrize("deep", [False, True], ids=["top level", "in a component"])


def _p(code, label, kind="float", **kw):
    return {"code": code, "display_name": label, "type": kind, **kw}


def _menu(code, label, *words, **kw):
    return _p(code, label, "menu", menuNames=list(words),
              menuLabels=[w.capitalize() for w in words], **kw)


def _row(code, label, *parts):
    return {"code": code, "display_name": label, "tuple_group": True,
            "tuple_components": list(parts)}


def _op_record(name, token, *params):
    return {"name": name, "build_token": token, "family": token.split(":")[0],
            "parameters": list(params)}


# The records as KB 0.2.2 has them, cut to what the cases need.
_FAKE_KB = {"operators": [
    _op_record("LFO CHOP", "CHOP:lfo", _menu("wavetype", "Type", "sin", "tri", "square"),
               _p("frequency", "Frequency"), _p("amp", "Amplitude"),
               _menu("srselect", "Sample Rate", "first", "max")),
    _op_record("Circle TOP", "TOP:circle", _row("radius", "Radius", "radiusx", "radiusy"),
               _p("radiusx", "Radius"), _p("radiusy", "Radius"),
               _row("bgcolor", "Backgound Color", "bgcolorr", "bgcolorg", "bgcolorb"),
               *(_p(f"bgcolor{c}", "Background Color") for c in "rgb")),
    _op_record("Bloom TOP", "TOP:bloom", _p("bloomthreshold", "Bloom Threshold"),
               _p("bloomintensity", "Bloom Intensity")),
    _op_record("Transform TOP", "TOP:transform", _row("t", "Translate", "tx", "ty"),
               _p("rotate", "Rotate"), _row("s", "Scale", "sx", "sy"), _p("tx", "Translate"),
               _p("ty", "Translate"), _p("sx", "Scale"), _p("sy", "Scale")),
    _op_record("Displace TOP", "TOP:displace",
               _row("displaceweight", "Displace Weight", "displaceweightx", "displaceweighty",
                    "displaceweightz"),
               *(_p(f"displaceweight{c}", "Displace Weight") for c in "xyz")),
    _op_record("Audio Device In CHOP", "CHOP:audiodevin",
               _p("numchan", "Number of Channels", "int")),
    _op_record("Math CHOP", "CHOP:math", _menu("chanop", "Combine Channels", "off", "add"),
               _menu("chopop", "Combine CHOPs", "off", "add"),
               _menu("match", "Match by", "index", "name")),
    _op_record("CHOP to TOP", "TOP:chopto", _p("chop", "CHOP", "op"),
               _menu("dataformat", "Data Format", "r", "rgb")),
    _op_record("Null TOP", "TOP:null", _p("npasses", "Passes", "int")),
    _op_record("Noise TOP", "TOP:noise", _p("mono", "Monochrome", "toggle"),
               _p("amp", "Amplitude")),
    _op_record("Select CHOP", "CHOP:select", _p("chops", "CHOPs", "op", former_names=["chop"])),
    _op_record("Feedback TOP", "TOP:feedback", _p("top", "Target TOP", "op")),
    _op_record("Composite TOP", "TOP:comp", _menu("operand", "Operation", "add", "over")),
    _op_record("Constant CHOP", "CHOP:constant", _p("const", "Constant", "int"),
               _p("const0name", "Name", "string"), _p("const0value", "Value")),
    _op_record("Blur TOP", "TOP:blur", _p("size", "Filter Size", "int"),
               _p("prescale", "Pre-Shrink")),
    _op_record("Folder DAT", "DAT:folder", _p("rootfolder", "Folder Path", "string"),
               _p("foldercol", "Folder", "toggle"), _p("folders", "Include Folders", "toggle"),
               _p("callbacks", "Callbacks DAT", "op"),
               _p("mindepth", "Minimum Depth", "int"), _p("maxdepth", "Maximum Depth", "int"),
               _p("depthcol", "Depth", "toggle")),
    # an old name that is also the label, of one parameter and of two
    _op_record("OpenColorIO TOP", "TOP:ocio",
               _p("preincs", "In Color Space", "string", former_names=["incolorspace"]),
               _p("postincs", "In Color Space", "string")),
    _op_record("Line MAT", "MAT:line", _menu("vecstartcaptype", "Vector Start Cap Type",
                                            "round", "square", former_names=["vectorstartcaptype"])),
    _op_record("Timer CHOP", "CHOP:timer", _p("maxcycles", "Maximum Cycles", "int"),
               _p("outcycle", "Cycles", "toggle"), _p("outdone", "Done", "toggle")),
    _op_record("Replicator COMP", "COMP:replicator",
               _p("domaxops", "Maximum Operators", "toggle"),
               _p("maxops", "Maximum Operators", "int")),
    _op_record("Geometry COMP", "COMP:geo", _row("t", "Translate", "tx", "ty", "tz"),
               *(_p(f"t{c}", "Translate") for c in "xyz"), _p("scale", "Uniform Scale"),
               _p("pscale", "Uniform Scale")),
    _op_record("Phong MAT", "MAT:phong", _p("texture1", "Texture 1", "op"),
               _p("texture2", "Texture 2", "op")),
    _op_record("Line POP", "POP:line", _row("pt0pos", "Position", "pt0posx", "pt0posy",
                                            "pt0posz"),
               _row("pt1pos", "Position", "pt1posx", "pt1posy", "pt1posz"),
               *(_p(f"pt{n}pos{c}", "Position") for n in (0, 1) for c in "xyz")),
    _op_record("Render TOP", "TOP:render", _menu("antialias", "Anti-Alias", "aa1", "aa8")),
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step, the rules behind it and the builder read ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(resolver, "_kb_cache", None)
    # nor the starting values the KB in use may hold (0.3.0 has them, 0.2.2 had none)
    monkeypatch.setattr(tb._STARTS, "load", lambda source=None: tb._STARTS.read(_FAKE_KB))
    # The menu check reads the same records, marked as compared with TouchDesigner, so that a
    # case gives one answer with a knowledge base on the disk and without (tickets 106, 107).
    index = menu_index.MenuIndex({"operators": _FAKE_KB["operators"], "metadata": {
        "menus_measured_on": "099.2025.33550",
        "menus_digest": menu_index.menus_digest(_FAKE_KB["operators"])}})
    monkeypatch.setattr(menu_index, "installed", lambda: index)


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _design(*ops, deep=False, **kw):
    if deep:
        return {"operators": [_op("c", "COMP", "base", operators=list(ops), **kw)]}
    return {"operators": list(ops), **kw}


def _build(folder, design, mode="toe"):
    """-> (the folder of the design's files, the builder)."""
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        return folder / "p.tox.dir" / "p", b
    b = tb.ToeBuilderBridge(folder, verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(copy.deepcopy(design), "p")
    return folder / "p.toe.dir" / "project1", b


# What the build writes beside the design's own parameters: a helper's link, a starting value.
_OWN = ("callbacks", "pixeldat")


def _parm(root, op):
    path = root / f"{op}.parm"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    return [ln for ln in text.splitlines()
            if ln not in ("?", "") and ln.split(" ", 1)[0] not in _OWN]


def _said(messages):
    return [m for m in messages if "was left out" in m]


class _Registry:
    """The operators of ``_FAKE_KB`` for the converter and the semantic stage."""

    def _codes(self, family, type_name):
        token = op_types.resolve(type_name, explicit_family=family.value)
        return next(({p["code"] for p in op["parameters"]} for op in _FAKE_KB["operators"]
                     if op["build_token"] == token), None)

    def validate_operator_type(self, family, type_name):
        return self._codes(family, type_name) is not None or type_name == "base"

    def get_parameters(self, family, type_name):
        return [types.SimpleNamespace(code=c) for c in self._codes(family, type_name) or ()]

    def has_parameter(self, family, type_name, name):
        return name in (self._codes(family, type_name) or ())

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def _converted(design):
    return FormatConverter(registry=_Registry(), component_registry=lambda: {
        "components": {}, "skipped": []}).from_builder(copy.deepcopy(design))


def _checked(design):
    """What td_validate's converter says of the values a build leaves out."""
    return _said(getattr(_converted(design), "several_findings", None) or [])


def _unknown(design):
    """The names the semantic stage calls unknown, for ``params`` of a top-level operator."""
    report = SemanticValidator(_Registry()).validate(_converted(design))
    return [e.message for e in report.errors if e.code == "UNKNOWN_PARAMETER"]


# ---------------------------------------------------------------------------------------
# Ticket 261: each of the 19 words
# ---------------------------------------------------------------------------------------

WRITTEN = [
    ("circle", "TOP", {"radius": 0.3}, ["radiusx 0 0.3", "radiusy 0 0.3"]),
    ("bloom", "TOP", {"strength": 2}, ["bloomintensity 0 2"]),
    ("bloom", "TOP", {"threshold": 0.4}, ["bloomthreshold 0 0.4"]),
    ("transform", "TOP", {"scale": 2}, ["sx 0 2", "sy 0 2"]),
    ("transform", "TOP", {"rotatez": 45}, ["rotate 0 45"]),
    ("audiodevin", "CHOP", {"numchans": 2}, ["numchan 0 2"]),
    ("audio_device_in", "CHOP", {"numchannels": 2}, ["numchan 0 2"]),
    ("math", "CHOP", {"matchby": "name"}, ["match 0 name"]),
]


@both
@deep
@pytest.mark.parametrize("kind, family, given, lines", WRITTEN,
                         ids=[f"{c[0]} {list(c[2])[0]}" for c in WRITTEN])
def test_a_word_is_written_as_a_parameter_the_operator_has(tmp_path, fake_kb, mode, deep, kind,
                                                           family, given, lines):
    design = _design(_op("op1", family, kind, parameters=given), deep=deep)
    assert _checked(design) == []
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "c/op1" if deep else "op1") == lines
    assert _said(b.build_warnings) == []


LEFT_OUT = [
    ("transform", "TOP", "rotatex", 45, ["rotate"]),
    ("transform", "TOP", "rotatey", 45, ["rotate"]),
    ("displace", "TOP", "amplitude", 0.2, ["displaceweightx", "displaceweighty"]),
    ("displace", "TOP", "displaceamplitude", 0.2, ["displaceweightx", "displaceweighty"]),
    ("null", "TOP", "top", "noise1", ["connections"]),
    ("null", "TOP", "input", "noise1", ["connections"]),
    ("math", "CHOP", "combine", "add", ["chanop", "chopop"]),
    ("chopto", "TOP", "colormap", "ramp1", ["Lookup TOP"]),
]


@both
@deep
@pytest.mark.parametrize("kind, family, word, value, named", LEFT_OUT,
                         ids=[f"{c[0]} {c[2]}" for c in LEFT_OUT])
def test_a_word_that_is_no_parameter_is_left_out_and_both_tools_say_so(
        tmp_path, fake_kb, mode, deep, kind, family, word, value, named):
    design = _design(_op("op1", family, kind, parameters={word: value}), deep=deep)
    root, b = _build(tmp_path, design, mode)
    place = "c/op1" if deep else "op1"
    assert _parm(root, place) == []
    said = _said(b.build_warnings)
    assert len(said) == 1 and said == _checked(design)
    assert said[0].startswith(f"'{place}': \"{word}\"") and json.dumps(value) in said[0]
    assert all(name in said[0] for name in named)
    assert not any(word in line for line in b.adjusted())


def test_the_kaleidoscope_top_is_no_operator_and_has_no_row():
    """The last two of the 19: a block for a type TouchDesigner does not have."""
    assert not any("kaleidoscope" in token.lower() for token in param_names.USER_FRIENDLY_ALIASES)


SPELLINGS = [("lfo", "CHOP"), ("CHOP:lfo", None), ("lfoCHOP", None), ("lfoCHOP", "CHOP")]


@both
@pytest.mark.parametrize("kind, family", SPELLINGS)
def test_every_spelling_of_the_type_finds_the_table_and_the_labels(tmp_path, fake_kb, mode, kind,
                                                                   family):
    op = {"name": "lfo1", "type": kind,
          "parameters": {"freq": 2, "type": "square", "Amplitude": 3}}
    if family:
        op["family"] = family
    root, _b = _build(tmp_path, _design(op), mode)
    assert _parm(root, "lfo1") == ["frequency 0 2", "wavetype 0 square", "amp 0 3"]


@pytest.mark.parametrize("kind, family, given, line", [
    ("feedbackTOP", None, {"target": "level1"}, "top 0 level1"),
    ("comp", "TOP", {"op": "add"}, "operand 0 add"),
    ("compositeTOP", None, {"operation": "add"}, "operand 0 add"),
    ("constantCHOP", None, {"value2": 5}, "const2value 0 5"),
    ("selectCHOP", None, {"input": "noise1"}, "chops 0 noise1"),
    # a former name TouchDesigner still takes is not a wrong one
    ("select", "CHOP", {"chop": "noise1"}, "chop 0 noise1"),
])
def test_the_sound_rows_hold_for_every_spelling(tmp_path, fake_kb, kind, family, given, line):
    op = {"name": "op1", "type": kind, "parameters": given}
    if family:
        op["family"] = family
    root, _b = _build(tmp_path, _design(op))
    assert _parm(root, "op1") == [line]


def test_the_table_needs_no_knowledge_base(monkeypatch):
    def gone(path=None):
        raise OSError("no KB")
    monkeypatch.setattr(param_names, "load_kb", gone)
    assert param_names.lead("CHOP:lfo", "freq", 2).code == "frequency"
    assert param_names.lead("TOP:null", "input", "a").code is None


@both
def test_a_word_beside_the_parameters_own_name_is_left_out_and_said(tmp_path, fake_kb, mode):
    """It was a line of its own under a name the operator does not have."""
    design = _design(_op("lfo1", "CHOP", "lfo", parameters={"amp": 1, "amplitude": 3}))
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "lfo1") == ["amp 0 1"]
    assert _said(b.build_warnings) == _checked(design) == [
        "'lfo1': \"amplitude\" is another word for amp, which the design gives too, so 3 was "
        "left out: amp counts."]


# ---------------------------------------------------------------------------------------
# Ticket 273: labels
# ---------------------------------------------------------------------------------------

@both
@pytest.mark.parametrize("given", ["Filter Size", "filter size", "filter_size", "FilterSize",
                                   "Filter-Size", "filtersize"])
def test_a_label_is_found_as_the_dialog_shows_it(tmp_path, fake_kb, mode, given):
    design = _design(_op("blur1", "TOP", "blur", parameters={given: 9}))
    assert _checked(design) == []
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "blur1") == ["size 0 9"]
    assert _said(b.build_warnings) == []
    assert any(line == f"blur1: {given} written as size" for line in b.adjusted())


def test_a_label_with_a_hyphen_and_a_name_with_an_underscore(fake_kb):
    assert param_names.lead("TOP:render", "Anti-Alias", "aa8").code == "antialias"
    assert param_names.lead("TOP:bloom", "bloom_threshold", 1).code == "bloomthreshold"


@both
def test_a_name_with_a_space_that_is_no_label_is_said_by_both_tools(tmp_path, fake_kb, mode):
    design = _design(_op("blur1", "TOP", "blur", parameters={"No Such Label": 9}), deep=True)
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "c/blur1") == []
    assert _said(b.build_warnings) == _checked(design) == [
        "'c/blur1': no parameter with the label 'No Such Label' was found, so it was left out. "
        "Use the parameter's own name (get_operator_info lists them)."]


@pytest.mark.parametrize("value, written", [(True, "on"), (False, "off"), ("on", "on"),
                                            ("False", "off"), (1, "1"), (0, "0"), ("1", "1")])
def test_a_label_of_a_switch_takes_a_value_of_a_switch(tmp_path, fake_kb, value, written):
    root, b = _build(tmp_path, _design(_op("noise1", "TOP", "noise",
                                           parameters={"monochrome": value})))
    [line] = _parm(root, "noise1")
    assert line.lower().replace("false", "off") == f"mono 0 {written}"
    assert _said(b.build_warnings) == []


MISFITS = [
    ("folder", "DAT", "folder", "media/clips", "the switch foldercol", ["rootfolder"]),
    ("timer", "CHOP", "cycles", 3, "the switch outcycle", ["maxcycles"]),
    ("folder", "DAT", "depth", 3, "the switch depthcol", ["mindepth and maxdepth"]),
    ("timer", "CHOP", "done", 7, "the switch outdone", ["Give outdone true or false"]),
    ("lfo", "CHOP", "samplerate", 120, "the menu srselect", ["first and max"]),
    ("lfo", "CHOP", "Sample Rate", "fast", "the menu srselect", ["first and max"]),
]


@both
@deep
@pytest.mark.parametrize("kind, family, label, value, what, named", MISFITS,
                         ids=[f"{c[0]} {c[2]}" for c in MISFITS])
def test_a_label_of_a_switch_or_a_menu_takes_no_other_value(tmp_path, fake_kb, mode, deep, kind,
                                                            family, label, value, what, named):
    design = _design(_op("op1", family, kind, parameters={label: value}), deep=deep)
    root, b = _build(tmp_path, design, mode)
    place = "c/op1" if deep else "op1"
    assert _parm(root, place) == []
    said = _said(b.build_warnings)
    assert len(said) == 1 and said == _checked(design)
    assert said[0].startswith(f"'{place}': \"{label}\" is the label of {what}")
    assert json.dumps(value) in said[0] and all(name in said[0] for name in named)
    assert not any(label in line for line in b.adjusted())


@pytest.mark.parametrize("value, line", [("first", "srselect 0 first"), ("Max", "srselect 0 max")])
def test_a_label_of_a_menu_takes_its_words_and_their_labels(tmp_path, fake_kb, value, line):
    """A label of a word is written as the word since the menu check (tickets 106 and 107);
    before it the line kept the label, which TouchDesigner does not read."""
    root, b = _build(tmp_path, _design(_op("lfo1", "CHOP", "lfo",
                                           parameters={"Sample Rate": value})))
    assert _parm(root, "lfo1") == [line] and _said(b.build_warnings) == []


@both
@pytest.mark.parametrize("value", [0, 1, "1"])
@pytest.mark.parametrize("label", ["Sample Rate", "samplerate"])
def test_a_label_of_a_menu_takes_a_position_as_its_own_name_does(tmp_path, fake_kb, mode, label,
                                                                 value):
    """A number is a position in the menu, so the label gives the line and the sentences the
    parameter's own name gives: the word at that position (the menu check, tickets 106 and
    107; before it the number itself was written)."""
    got = []
    for name in (label, "srselect"):
        folder = tmp_path / name.replace(" ", "_")
        folder.mkdir()
        root, b = _build(folder, _design(_op("lfo1", "CHOP", "lfo", parameters={name: value})), mode)
        got.append((_parm(root, "lfo1"), b.build_warnings))
    word = ("first", "max")[int(value)]
    assert got[0] == got[1] == ([f"srselect 0 {word}"], [])


@pytest.mark.requires_kb
def test_a_number_for_a_menu_and_a_number_with_one_label_is_the_numbers():
    """"Sample Rate" of an Audio Oscillator CHOP is ``rate`` and the menu ``srselect``."""
    assert param_names.lead("CHOP:audioosci", "Sample Rate", 1).code == "rate"


@both
@pytest.mark.parametrize("value", [1, "square", "nosuch"])
def test_an_old_name_is_the_parameters_own_name(tmp_path, fake_kb, mode, value):
    """TouchDesigner still takes an old name, so nothing about its value is judged that is not
    judged under the current one. It is the parameter's label as well. Since the menu check
    (tickets 106 and 107) a position is written as its word and a text that is no word stops
    the build, under either name."""
    got = []
    for name in ("vectorstartcaptype", "vecstartcaptype"):
        folder = tmp_path / name
        folder.mkdir()
        design = _design(_op("l1", "MAT", "line", parameters={name: value}))
        try:
            root, b = _build(folder, design, mode)
        except menu_values.Refused as refused:
            got.append([(f.code, f.param, f.offered) for f in refused.judged.refused])
        else:
            got.append((_parm(root, "l1"), b.build_warnings))
    assert got[0] == got[1] == {
        1: (["vecstartcaptype 0 square"], []),
        "square": (["vecstartcaptype 0 square"], []),
        "nosuch": [("INVALID_MENU_VALUE", "vecstartcaptype", "nosuch")]}[value]


@both
def test_an_old_name_goes_before_a_label_two_parameters_share(tmp_path, fake_kb, mode):
    """``incolorspace`` of an OpenColorIO TOP is the old name of ``preincs``. As a label, which
    has its spaces, it is that of ``postincs`` too."""
    design = _design(_op("o1", "TOP", "ocio", parameters={"incolorspace": "raw"}))
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "o1") == ["incolorspace 0 raw"]
    assert _said(b.build_warnings) == _checked(design) == []
    assert param_names.lead("TOP:ocio", "In Color Space", "raw").names == ("preincs", "postincs")


@pytest.mark.requires_kb
def test_every_old_name_leads_to_a_parameter_whatever_the_value():
    """All old names of the knowledge base, with values of every kind."""
    lost = [(token, old, value) for op in param_names.load_kb()["operators"]
            for token in [op.get("build_token")] if token
            for p in op.get("parameters") or () for old in p.get("former_names") or ()
            for value in (0, 1, 7, 0.5, True, "a", "off")
            if param_names.lead(token, old, value).code not in (old, old.lower(), p["code"])]
    assert lost == []


@pytest.mark.parametrize("value, line", [
    ({"expr": "me.digits"}, "foldercol 49 0 me.digits"), ({"raw": "yes"}, "foldercol 0 yes"),
    ({"value": True}, "foldercol 0 on"),
])
def test_what_nobody_can_judge_goes_where_the_label_leads(tmp_path, fake_kb, value, line):
    root, _b = _build(tmp_path, _design(_op("f1", "DAT", "folder", parameters={"folder": value})))
    assert _parm(root, "f1") == [line]


@both
def test_a_label_of_several_parameters_is_left_out_and_names_them(tmp_path, fake_kb, mode):
    design = _design(_op("geo1", "COMP", "geo", parameters={"Uniform Scale": 2}))
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "geo1") == []
    assert _said(b.build_warnings) == _checked(design) == [
        "'geo1': \"Uniform Scale\" is the label of several parameters, scale and pscale, so 2 "
        "was left out. Give the value to the one meant, under its own name."]


@pytest.mark.parametrize("value, code", [(8, "maxops"), (True, "domaxops"), (1, None)])
def test_of_several_with_one_label_the_one_the_value_fits(fake_kb, value, code):
    found = param_names.lead("COMP:replicator", "Maximum Operators", value)
    assert found.code == code
    assert found.names == (() if code else ("domaxops", "maxops"))


def test_a_row_and_its_parts_are_one_label(fake_kb):
    assert param_names.lead("TOP:transform", "Scale", 2).code == "s"
    # the row's own label is spelled another way in the knowledge base
    assert param_names.lead("TOP:circle", "Background Color", 1).code == "bgcolor"


def test_a_label_without_its_number_is_the_first_as_before(fake_kb):
    assert param_names.lead("MAT:phong", "texture", "a").code == "texture1"


@pytest.mark.requires_kb
@both
@pytest.mark.parametrize("wire", [False, True], ids=["alone", "beside a wire"])
def test_a_label_the_wires_parameter_shares_does_not_lead_to_it(tmp_path, mode, wire):
    """"TOP" of a TOP to POP is ``input0top``, which a wire sets, and ``input``. The rules for
    wires know the first by its own name alone (ticket 211), so nothing is guessed."""
    design = _design(_op("noise1", "TOP", "noise"),
                     _op("p1", "POP", "topto", parameters={"TOP": "noise1"}),
                     connections=[{"from": "noise1", "to": "p1"}] if wire else [])
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "p1") == (["input0top 49 0 op('noise1')"] if wire else [])
    assert _said(b.build_warnings) == _checked(design) == [
        "'p1': \"TOP\" is the label of several parameters, so \"noise1\" was left out. Only "
        "input0top of them takes a value: give it under that name."]


@pytest.mark.requires_kb
@both
def test_the_advice_for_the_wires_parameter_builds(tmp_path, mode):
    design = _design(_op("noise1", "TOP", "noise"),
                     _op("p1", "POP", "topto", parameters={"input0top": "noise1"}))
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "p1") == ["input0top 0 noise1"]
    assert b.build_warnings == _checked(design) == []


@pytest.mark.requires_kb
def test_no_advice_names_the_number_of_blocks_of_a_sequence():
    """A value for it makes no block when a file loads, so it is no advice."""
    named = 0
    for op in param_names.load_kb()["operators"]:
        token = op.get("build_token")
        counters = set(repeating_blocks.sequences(param_names.records_of(token))) if token else ()
        for word in param_names.labels_of(token) if counters else ():
            for value in ("a b", 0.5, 7):
                found = param_names.lead(token, word, value)
                if found.why:
                    named += 1
                    assert not counters & set(found.names), (token, word, value)
    assert named > 5


# A list goes to the fields its name has (tickets 254 and 245), whatever the name is
@both
@pytest.mark.parametrize("kind, family, given, lines", [
    ("displace", "TOP", {"amplitude": [0.1, 0.2, 0.3]},
     ["displaceweightx 0 0.1", "displaceweighty 0 0.2", "displaceweightz 0 0.3"]),
    ("displace", "TOP", {"Displace Weight": [0.1, 0.2, 0.3]},
     ["displaceweightx 0 0.1", "displaceweighty 0 0.2", "displaceweightz 0 0.3"]),
    ("transform", "TOP", {"Scale": [2, 3]}, ["sx 0 2", "sy 0 3"]),
    ("circle", "TOP", {"Background Color": [1, 0, 0]},
     ["bgcolorr 0 1", "bgcolorg 0 0", "bgcolorb 0 0"]),
    ("audiodevin", "CHOP", {"numchans": [2]}, ["numchan 0 2"]),
    ("blur", "TOP", {"Filter Size": [9]}, ["size 0 9"]),
    ("folder", "DAT", {"folder": [True]}, ["foldercol 0 on"]),
])
def test_a_list_under_a_word_or_a_label_goes_to_the_same_fields(tmp_path, fake_kb, mode, kind,
                                                                family, given, lines):
    design = _design(_op("op1", family, kind, parameters=given))
    assert _checked(design) == []
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "op1") == lines and b.build_warnings == []


@both
@pytest.mark.parametrize("value, shown", [(["media/clips"], '"media/clips"'),
                                          (["a", "b"], '["a", "b"]'),
                                          (["folder", "b"], '["folder", "b"]')])
def test_a_list_for_the_label_of_a_switch_is_left_out_whole(tmp_path, fake_kb, mode, value,
                                                            shown):
    """The first of the list was written to the switch, past the rule for one value."""
    design = _design(_op("f1", "DAT", "folder", parameters={"folder": value}))
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "f1") == []
    assert _said(b.build_warnings) == _checked(design) == b.build_warnings
    assert b.build_warnings[0].startswith("'f1': \"folder\" is the label of the switch foldercol")
    assert f"so {shown} was left out" in b.build_warnings[0]
    assert "rootfolder" in b.build_warnings[0]


@pytest.mark.requires_kb
def test_a_label_in_one_word_that_is_another_parameters_name():
    """"Slider 1" of a Joystick CHOP is ``slider0``; ``slider1`` is the parameter after it."""
    assert param_names.lead("CHOP:joystick", "Slider 1", 1).code == "slider0"
    assert param_names.lead("CHOP:joystick", "slider1", 1).code == "slider1"
    assert param_groups.fields("CHOP:joystick", "Slider 1").code == "slider0"
    said = param_names.lead("CHOP:oscin", "Sample Rate", 120)
    assert said.code is None and "samplerate" in said.names


# ---------------------------------------------------------------------------------------
# The names under "params", and the first point of a Line POP
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, family, params", [
    ("lfo", "CHOP", {"freq": 2, "Amplitude": 1}), ("geometry", "COMP", {"translate": [0, 1, 0]}),
    ("feedback", "TOP", {"target": "level1"}), ("circle", "TOP", {"Radius": 1}),
    ("blur", "TOP", {"Filter Size": 9}), ("constant", "CHOP", {"name1": "a", "value1": 2}),
    ("geometry", "COMP", {"Uniform Scale": 2}),     # left out, and said by the td_rules stage
    ("folder", "DAT", {"folder": "media/clips"}),
])
def test_params_is_judged_by_the_name_the_build_writes(fake_kb, kind, family, params):
    assert _unknown(_design(_op("op1", family, kind, params=params))) == []


@pytest.mark.parametrize("kind, family, name", [
    ("lfo", "CHOP", "nosuch"), ("lfo", "CHOP", "No Such"), ("math", "CHOP", "combine"),
    ("null", "TOP", "input"),
])
def test_params_still_refuses_what_is_no_parameter(fake_kb, kind, family, name):
    [said] = _unknown(_design(_op("op1", family, kind, params={name: 1})))
    assert f"'{name}' does not exist" in said


@both
@pytest.mark.parametrize("label", ["position", "Position", "POSITION"])
def test_the_first_point_by_its_label_in_any_letter_case(tmp_path, fake_kb, mode, label):
    design = _design(_op("line1", "POP", "line",
                         parameters={label: [0, 1, 0], "pt1pos": [1, 0, 0]}))
    assert _converted(design).item_list_findings == []
    root, b = _build(tmp_path, design, mode)
    values = {ln.split()[0]: ln.split()[-1] for ln in _parm(root, "line1")}
    assert values == {"pt0posx": "0", "pt0posy": "1", "pt0posz": "0",
                      "pt1posx": "1", "pt1posy": "0", "pt1posz": "0"}
    assert b.build_warnings == []


@pytest.mark.parametrize("params", [{"Position": [0, 1, 0, 5]},
                                    {"position": [0, 1, 0], "pt0pos": [1, 1, 1]}])
def test_a_point_no_build_writes_is_refused_by_both_tools(tmp_path, fake_kb, params):
    design = _design(_op("line1", "POP", "line", parameters=params))
    with pytest.raises((ValueError, DesignError)) as built:
        _build(tmp_path, design)
    assert _errors(design) == [str(built.value)]


def _errors(design):
    try:
        return [m for kind, m in _converted(design).item_list_findings if kind == "error"]
    except DesignError as e:
        return [str(e)]


# ---------------------------------------------------------------------------------------
# The real knowledge base, and the tools
# ---------------------------------------------------------------------------------------

ROWS = [(token, word, code) for token, rows in param_names.USER_FRIENDLY_ALIASES.items()
        for word, code in rows.items()] if all(
            ":" in token for token in param_names.USER_FRIENDLY_ALIASES) else []


@pytest.mark.requires_kb
def test_every_row_of_the_table_leads_to_a_parameter_of_its_operator():
    """The test that finds all 19: a target is a parameter the knowledge base lists, one of a
    later block, or a row of several that has a place or a sentence of its own. No word is a
    parameter's own name, which it would hide."""
    assert len(ROWS) > 25
    for token, word, code in ROWS:
        records = dict(param_names.records_of(token))
        assert records, f"{token} is no operator of the knowledge base"
        assert word not in param_names.codes_of(token), (token, word)
        own = records.get(code) or records.get(param_groups.block_zero(token, code))
        assert own is not None, f"{token} has no {code} (for {word})"
        assert not own.get("tuple_group") or param_groups.place(token, code, 1), (token, code)
    for token, rows in param_names.LEADS_NOWHERE.items():
        for word in rows:
            assert word not in param_names.codes_of(token), (token, word)
            assert word not in param_names.labels_of(token), (token, word)


@pytest.mark.requires_kb
def test_every_label_leads_to_a_parameter_or_names_some():
    """For each operator and label: a name of the operator, or a sentence that names some."""
    seen = shared = 0
    for op in param_names.load_kb()["operators"]:
        token = op.get("build_token")
        for label in {p.get("display_name") for p in op["parameters"]} if token else ():
            if not param_names._one_word(label):
                continue
            found = param_names.lead(token, label)
            codes = param_names.codes_of(token)
            seen += 1
            shared += found.code is None
            assert (str(found.code).lower() in codes if found.code
                    else found.names and all(n.lower() in codes for n in found.names)
                    or param_names._one_word(label) in param_names.LEADS_NOWHERE.get(token, {})
                    ), (token, label, found)
    assert seen > 10000 and 0 < shared < seen / 10


def _ask(server, tool, **arguments):
    return json.loads(asyncio.run(server.call_tool(tool, arguments))[0].text)


@pytest.mark.requires_kb
@pytest.mark.parametrize("key", ["parameters", "params"])
@pytest.mark.parametrize("kind, family, given, lines, said", [
    ("circleTOP", None, {"radius": 0.3}, ["radiusx 0 0.3", "radiusy 0 0.3"], 0),
    ("transform", "TOP", {"scale": 2}, ["sx 0 2", "sy 0 2"], 0),
    ("lfoCHOP", None, {"freq": 2}, ["frequency 0 2"], 0),
    ("blur", "TOP", {"Filter Size": 9}, ["size 0 9"], 0),
    ("audioosci", "CHOP", {"Sample Rate": 44100}, ["rate 0 44100"], 0),
    ("replicator", "COMP", {"maximumoperators": 8}, ["maxops 0 8"], 0),
    ("folder", "DAT", {"folder": "media/clips"}, [], 1),
    ("timer", "CHOP", {"cycles": 3}, [], 1),
    ("analyze", "CHOP", {"samplerate": 120}, [], 1),
])
def test_both_tools_on_the_real_knowledge_base(server, tmp_path, key, kind, family, given, lines,
                                               said):
    op = {"name": "op1", "type": kind, key: given}
    if family:
        op["family"] = family
    answer = _ask(server, "td_validate", network=_design(op))
    assert answer["valid"] is True, answer
    checked = _said(w["message"] for w in answer["warnings"])
    root, b = _build(tmp_path, _design(op))
    got = _parm(root, "op1")
    assert [ln for ln in got if ln in lines] == lines
    assert not any(ln.split()[0].lower() in {str(k).lower() for k in given} for ln in got)
    assert len(checked) == said and checked == _said(b.build_warnings)


ADVICE = [      # (the design's operator, the advice taken word by word, the line it gives)
    (("folder", "DAT", {"folder": "media/clips"}), {"rootfolder": "media/clips"},
     "rootfolder 0 media/clips"),
    (("timer", "CHOP", {"cycles": 3}), {"maxcycles": 3}, "maxcycles 0 3"),
    (("analyze", "CHOP", {"samplerate": 120}), {"srselect": "max"}, "srselect 0 max"),
    (("math", "CHOP", {"combine": "add"}), {"chopop": "add"}, "chopop 0 add"),
    (("displace", "TOP", {"amplitude": 0.2}), {"displaceweightx": 0.2}, "displaceweightx 0 0.2"),
    (("geo", "COMP", {"UniformScale": 2}), {"scale": 2}, "scale 0 2"),
]


@pytest.mark.requires_kb
@both
@pytest.mark.parametrize("wrong, right, line", ADVICE, ids=[a[0][0] for a in ADVICE])
def test_the_advice_builds_as_it_reads(tmp_path, mode, wrong, right, line):
    kind, family, given = wrong
    _root, b = _build(tmp_path / "a", _design(_op("op1", family, kind, parameters=given)), mode)
    [said] = _said(b.build_warnings)
    [name] = right
    assert name in said
    root, b = _build(tmp_path / "b", _design(_op("op1", family, kind, parameters=right)), mode)
    assert line in _parm(root, "op1") and _said(b.build_warnings) == []


@pytest.mark.requires_kb
def test_the_advice_for_a_null_top_wires_it(tmp_path):
    ops = [_op("noise1", "TOP", "noise"), _op("null1", "TOP", "null")]
    _root, b = _build(tmp_path / "a", _design(
        ops[0], {**ops[1], "parameters": {"input": "noise1"}}))
    assert '"connections", {"from": "<its name>", "to": "<this one>"}' in _said(
        b.build_warnings)[0]
    root, b = _build(tmp_path / "b", _design(*ops, connections=[{"from": "noise1",
                                                                 "to": "null1"}]))
    assert "noise1" in (root / "null1.n").read_text(encoding="utf-8")


@pytest.mark.requires_kb
def test_a_script_under_the_label_of_a_callbacks_dat_is_refused_as_under_its_name(server,
                                                                                  tmp_path):
    """Ticket 270's refusal. The label was not found, and the script was lost."""
    design = _design(_op("s1", "CHOP", "script",
                         parameters={"Callbacks DAT": "def onCook(scriptOp):\n    return\n"}))
    with pytest.raises((ValueError, DesignError), match="own field \"callbacks\""):
        _build(tmp_path, design)
    assert _ask(server, "td_validate", network=design)["valid"] is False


def test_the_walk_says_which_names_a_build_writes(fake_kb):
    assert menu_values.names_written(
        {"freq": 2, "nosuch": 1, "samplerate": 120}, "CHOP:lfo", "lfo") == {
            "freq": ("frequency",), "nosuch": ("nosuch",), "samplerate": ()}
