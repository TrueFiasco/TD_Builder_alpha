"""Ticket 275: a number or a wrong word on a switch, and true or false on a number.

``threshold`` of a Trigger CHOP is a switch ("Release = Trigger Threshold"); the level is
``threshup``. A design with ``"threshold": 0.3`` was valid and SUCCESS, the file held
``threshold 0 0.3``, and TouchDesigner 2025.33550 switched it off without a word. A word it
does not know leaves the switch as on a new operator, "yes" and "no" too, so ``"no"`` left on
what starts on. In a number ``on`` is 0, so ``"gain": true`` gave 0.

Now one rule (``core/switch_values.py``), asked by the parameter walk both builders and
td_validate share:

  a switch   on, off, true, false, yes, no (any letter case), 0 and 1 are written so that
             TouchDesigner reads them; any other value is left out, and both tools name the
             switch by its label and the parameters of the operator that sound like it and
             take what was given
  a number   true is written as 1 and false as 0, and both tools say so

An expression and ``{"raw": X}`` are never judged, nor a parameter the KB does not list or
gives another type. The first part runs on a made-up KB shaped like the real records; the
tests marked ``requires_kb`` ask the real one and the tools.
"""
from __future__ import annotations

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

from core import design_parts, menu_values, param_names, switch_values  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
kb = pytest.mark.requires_kb
both = pytest.mark.parametrize("mode", ["toe", "tox"])
deep = pytest.mark.parametrize("deep", [False, True], ids=["top level", "in a component"])
key = pytest.mark.parametrize("key", ["parameters", "params"])


def _p(code, label, kind, **kw):
    return {"code": code, "display_name": label, "type": kind, **kw}


def _group(code, label, *parts):
    return {"code": code, "display_name": label, "tuple_group": True,
            "tuple_components": list(parts)}


def _record(name, token, *params):
    return {"name": name, "build_token": token, "parameters": list(params)}


# The records as KB 0.2.2 has them.
_FAKE_KB = {"operators": [
    _record("Trigger CHOP", "CHOP:trigger",
            _p("threshold", "Release = Trigger Threshold", "toggle", default=True),
            _p("threshup", "Trigger Threshold", "float", default=0.0),
            _p("threshdown", "Release Threshold", "float", default=0.0),
            _p("triggeron", "Trigger On", "menu", default="increase",
               menuNames=["increase", "decrease"])),
    _record("Trail CHOP", "CHOP:trail",
            _p("resample", "Resample", "toggle"), _p("samples", "Resample", "int"),
            _p("setrate", "Rate", "toggle"), _p("rate", "Sample Rate", "float")),
    _record("Beat CHOP", "CHOP:beat", _p("beat", "Beat", "toggle"),
            _p("period", "Period", "float")),
    _record("Math CHOP", "CHOP:math", _p("gain", "Multiply", "float", default=1.0),
            _p("align", "Align", "menu", menuNames=["auto", "none"])),
    _record("Folder DAT", "DAT:folder", _p("rootfolder", "Root", "string"),
            _p("folders", "Folders", "string"), _p("foldercol", "Folder", "toggle"),
            _p("namecol", "Name", "toggle"), _p("maxdepth", "Folder Depth", "int")),
    _record("Phong MAT", "MAT:phong", _p("darknessemit", "Darkness Emit", "toggle"),
            _group("darknessemitcolor", "Darkness Emit Color", "darknessemitcolorr",
                   "darknessemitcolorg", "darknessemitcolorb"),
            _p("darknessemitcolorr", "Darkness Emit Color", "float"),
            _p("darknessemitcolorg", "Darkness Emit Color", "float"),
            _p("darknessemitcolorb", "Darkness Emit Color", "float")),
    _record("Limit POP", "POP:limit", _group("positive", "Positive", "positive0"),
            _p("positive0", "Positive", "toggle")),
    _record("Attribute POP", "POP:attribute",
            _p("attr", "Attribute", "int", description="Sequence of Attribute"),
            _p("attr0isarray", "Array", "toggle"),
            _p("attr0arraysize", "Array Size", "int")),
    _record("Geometry COMP", "COMP:geo", _group("s", "Scale", "sx", "sy", "sz"),
            _p("sx", "Scale", "float", default=1.0), _p("sy", "Scale", "float", default=1.0),
            _p("sz", "Scale", "float", default=1.0), _p("render", "Render", "toggle"),
            _p("instancing", "Instancing", "toggle"), _p("mystery", "Mystery", "unknown"),
            _p("cookpulse", "Cook", "pulse")),
    _record("Base COMP", "COMP:base", _p("opacity", "Opacity", "float")),
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step, this rule and the builder read ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)
    # nor the starting values the KB in use may hold (0.3.0 has them, 0.2.2 had none)
    monkeypatch.setattr(tb._STARTS, "load", lambda source=None: tb._STARTS.read(_FAKE_KB))


def _op(kind, params, *, key="parameters", name="n1"):
    family, type_name = kind.split(":")
    return {"name": name, "type": type_name, "family": family, key: params}


def _design(*ops, deep=False):
    if deep:
        return {"operators": [{"name": "c", "type": "base", "family": "COMP",
                               "operators": list(ops)}]}
    return {"operators": list(ops)}


def _build(folder, design, mode):
    """-> (the folder of the design's files, the builder's warnings, its ``adjusted``)."""
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        root = folder / "p.tox.dir" / "p"
    else:
        b = tb.ToeBuilderBridge(folder, verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
        root = folder / "p.toe.dir" / "project1"
    return root, _about(b.build_warnings), list(b._adjusted)


def _about(messages):
    """Those with this ticket's words. A text on a number has others (ticket 259)."""
    return [m for m in messages if "neither on nor off" in m
            or "takes a number, and true" in m or "takes a number, and false" in m]


def _checked(design, mode):
    """What td_validate says of the design's switches and numbers."""
    parts = design_parts.settle(copy.deepcopy(design), as_tox=mode == "tox")
    return menu_values.switch_findings(parts)


def _build_each(folder, cases, mode):
    """One build of an operator for each (type, parameters) of ``cases``, named n0, n1 ...:
    (its parameter lines, one list for each; its warnings, the same as td_validate's)."""
    design = _design(*(_op(kind, params, name=f"n{i}") for i, (kind, params) in enumerate(cases)))
    root, said, _adjusted = _build(folder, design, mode)
    assert said == _checked(design, mode)
    return [_parm(root, f"n{i}") for i in range(len(cases))], said


def _parm(root, op="n1"):
    text = (root / f"{op}.parm").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line not in ("?", "")]


NEITHER = [0.3, 2, -1, 0.9, "0.3", "2", "-1", "", "nosuch", "disabled", "on off", []]


@both
def test_what_is_neither_on_nor_off_is_left_out_and_both_tools_say_the_same(
        tmp_path, fake_kb, mode):
    lines, said = _build_each(
        tmp_path, [("CHOP:trigger", {"threshold": value}) for value in NEITHER], mode)
    assert lines == [[]] * len(NEITHER)
    assert [m.split(" If a ")[0] for m in said] == [
        f"'n{i}': \"threshold\" is a switch (Release = Trigger Threshold), and "
        f"{json.dumps(value)} is neither on nor off, so it was left out. Write true or false."
        for i, value in enumerate(NEITHER)]


@both
def test_a_list_with_values_is_judged_by_its_first_value(tmp_path, fake_kb, mode):
    """A list for a parameter of one field is its first value (ticket 254): that value is
    judged as if it were given alone, and the rest of the list has its own warning."""
    lines, said = _build_each(tmp_path, [("CHOP:trigger", {"threshold": value})
                                         for value in ([1], [0, 1], [True], [0.3])], mode)
    assert lines == [["threshold 0 1"], ["threshold 0 0"], ["threshold 0 on"], []]
    assert [m.split(" If a ")[0] for m in said] == [
        "'n3': \"threshold\" is a switch (Release = Trigger Threshold), and 0.3 is neither on "
        "nor off, so it was left out. Write true or false."]


@both
@deep
@key
def test_it_holds_in_both_files_under_both_keys_and_one_level_down(
        tmp_path, fake_kb, mode, deep, key):
    design = _design(_op("CHOP:trigger", {"threshold": 0.3, "threshup": 0.5}, key=key), deep=deep)
    root, said, _adjusted = _build(tmp_path, design, mode)
    assert _parm(root / "c" if deep else root) == ["threshup 0 0.5"]
    assert said == _checked(design, mode)
    assert [m.split(":")[0] for m in said] == ["'c/n1'" if deep else "'n1'"]


ON_OR_OFF = [
    (True, "on"), (False, "off"), (1, "1"), (0, "0"), (1.0, "1.0"), (0.0, "0.0"),
    ("on", "on"), ("off", "off"), ("1", "1"), ("0", "0"),
    # words TouchDesigner does not know, or was not read with, and other spellings
    ("true", "on"), ("False", "off"), ("yes", "on"), ("no", "off"), ("No", "off"),
    ("ON", "on"), (" off ", "off"), ({"value": "no", "mode": "constant"}, "off"),
    ({"value": True}, "on"),
]


@both
def test_what_is_on_or_off_is_written_so_that_touchdesigner_reads_it(tmp_path, fake_kb, mode):
    lines, said = _build_each(
        tmp_path, [("CHOP:trigger", {"threshold": value}) for value, _written in ON_OR_OFF], mode)
    assert lines == [[f"threshold 0 {written}"] for _value, written in ON_OR_OFF]
    assert said == []


def test_a_word_written_another_way_is_named_as_adjusted(tmp_path, fake_kb):
    _root, _said, adjusted = _build(
        tmp_path, _design(_op("CHOP:trigger", {"threshold": "no"})), "toe")
    assert adjusted == ["n1: threshold value 'no' written as 'off'"]


NOT_JUDGED = [
    ("CHOP:trigger", {"threshold": {"expr": "me.time.frame > 3"}},
     'threshold 49 0 "me.time.frame > 3"'),
    ("CHOP:trigger", {"threshold": "me.time.play"}, "threshold 49 0 me.time.play"),
    # the value behind an expression, which does not count
    ("CHOP:trigger", {"threshold": {"value": 0.3, "expr": "me.digits"}},
     "threshold 49 0.3 me.digits"),
    ("CHOP:trigger", {"threshold": {"value": "no", "expr": "me.digits"}},
     "threshold 49 no me.digits"),
    ("CHOP:math", {"gain": {"value": True, "expr": "me.digits"}}, "gain 49 on me.digits"),
    ("CHOP:trigger", {"threshold": {"raw": 0.3}}, "threshold 0 0.3"),
    ("CHOP:trigger", {"threshold": {"raw": "yes"}}, "threshold 0 yes"),
    ("CHOP:trigger", {"triggeron": "no"}, "triggeron 0 no"),           # a menu
    ("CHOP:trigger", {"nosuchname": 0.3}, "nosuchname 0 0.3"),         # the KB lists none
    ("COMP:geo", {"mystery": 0.3}, "mystery 0 0.3"),                   # of no known type
    ("COMP:geo", {"cookpulse": True}, "cookpulse 0 on"),
    ("CHOP:math", {"gain": {"raw": "on"}}, "gain 0 on"),
    ("SOP:nosuch", {"threshold": 0.3}, "threshold 0 0.3"),
]


@both
def test_what_is_not_judged_is_written_as_before(tmp_path, fake_kb, mode):
    lines, said = _build_each(tmp_path, [case[:2] for case in NOT_JUDGED], mode)
    assert lines == [[case[2]] for case in NOT_JUDGED]
    assert said == []


def test_a_custom_parameter_with_the_name_of_a_switch_is_another_one(tmp_path, fake_kb):
    """``Render`` a component declares is its own; its values have a rule of their own."""
    design = _design({"name": "n1", "type": "geo", "family": "COMP",
                      "customPars": [{"name": "Render", "style": "Float"}],
                      "parameters": {"Render": 0.3}})
    root, said, _adjusted = _build(tmp_path, design, "toe")
    assert said == _checked(design, "toe") == [] and _parm(root) == ["Render 64 0.3"]


@pytest.fixture
def no_kb(monkeypatch, tmp_path):
    def missing(path=None):
        raise FileNotFoundError("KB/operators.json")
    monkeypatch.setattr(param_names, "load_kb", missing)
    monkeypatch.setattr(param_names, "_param_cache", {})


def test_without_a_knowledge_base_nothing_is_judged(no_kb):
    assert switch_values.is_wrong("CHOP:trigger", "threshold", 0.3) is False
    assert switch_values.written("CHOP:trigger", "threshold", "no") == "no"
    assert switch_values.written("CHOP:math", "gain", True) is True
    design = _design(_op("CHOP:trigger", {"threshold": 0.3}))
    assert _checked(design, "toe") == []


# ---------------------------------------------------------------------------------------
# The parameters that sound like it
# ---------------------------------------------------------------------------------------

ALIKE = [
    ("CHOP:trigger", "threshold", 0.3,
     "If a number was meant, see threshup (Trigger Threshold) and threshdown (Release Threshold)."),
    ("CHOP:trigger", "threshold", "0.3",
     "If a number was meant, see threshup (Trigger Threshold) and threshdown (Release Threshold)."),
    ("CHOP:trail", "resample", 200, "If a number was meant, see samples (Resample)."),
    ("CHOP:trail", "setrate", 30, "If a number was meant, see rate (Sample Rate)."),
    ("DAT:folder", "foldercol", "media/clips",
     "If a text was meant, see rootfolder (Root) and folders (Folders)."),
    ("DAT:folder", "foldercol", 3, "If a number was meant, see maxdepth (Folder Depth)."),
    ("MAT:phong", "darknessemit", 0.5,
     "If a number was meant, see darknessemitcolorr, darknessemitcolorg and "
     "darknessemitcolorb (Darkness Emit Color)."),
    ("POP:attribute", "attr0isarray", 4, "If a number was meant, see attr0arraysize (Array Size)."),
    ("POP:attribute", "attr2isarray", 4, "If a number was meant, see attr2arraysize (Array Size)."),
    ("CHOP:beat", "beat", 4, None),             # nothing sounds like it
    ("CHOP:trail", "resample", "fast", None),   # nothing that takes a text
    ("CHOP:trail", "resample", "", None),
    # a list of one value is that value (ticket 254), so it is a number here
    ("CHOP:trail", "resample", [200], "If a number was meant, see samples (Resample)."),
]


def test_the_sentence_names_what_sounds_like_it_and_takes_the_value(tmp_path, fake_kb):
    _lines, said = _build_each(tmp_path, [(kind, {name: v}) for kind, name, v, _end in ALIKE], "toe")
    assert [m.partition("Write true or false.")[2].strip() or None for m in said] == [
        case[3] for case in ALIKE]


def test_another_name_the_design_gives_is_named_with_the_switch_it_is(fake_kb):
    [said] = _checked(_design(_op("DAT:folder", {"FolderCol": "media"})), "toe")
    assert said.startswith("'n1': \"FolderCol\" (foldercol) is a switch (Folder), and \"media\" is")


def test_a_name_that_stands_for_one_switch_is_judged_as_that_switch(tmp_path, fake_kb):
    design = _design(_op("POP:limit", {"positive": 0.3}), _op("POP:limit", {"positive": "no"},
                                                              name="n2"))
    root, said, _adjusted = _build(tmp_path, design, "toe")
    assert _parm(root) == [] and _parm(root, "n2") == ["positive0 0 off"]
    assert said == _checked(design, "toe") and len(said) == 1
    assert said[0].startswith("'n1': \"positive\" (positive0) is a switch (Positive), and 0.3")


# ---------------------------------------------------------------------------------------
# true and false on a number
# ---------------------------------------------------------------------------------------

@both
def test_true_and_false_on_a_number_are_1_and_0_and_both_tools_say_so(tmp_path, fake_kb, mode):
    """TouchDesigner reads ``on`` in a number as 0, and gives 1 to ``par.gain = True``."""
    lines, said = _build_each(
        tmp_path, [("CHOP:math", {"gain": True}), ("CHOP:math", {"gain": False})], mode)
    assert lines == [["gain 0 1"], ["gain 0 0"]]
    assert said == [f"'n{i}': \"gain\" (Multiply) takes a number, and {word} is none: it is "
                    f"written as {number}. Write the number."
                    for i, (word, number) in enumerate((("true", 1), ("false", 0)))]


def test_a_switch_that_sounds_like_the_number_is_named(fake_kb):
    [said] = _checked(_design(_op("CHOP:trail", {"samples": True})), "toe")
    assert said.endswith("Write the number. If a switch was meant, see resample (Resample).")


def test_one_true_for_several_numbers_is_said_once(tmp_path, fake_kb):
    design = _design(_op("COMP:geo", {"s": True}))
    root, said, _adjusted = _build(tmp_path, design, "toe")
    assert _parm(root) == ["sx 0 1", "sy 0 1", "sz 0 1"]
    assert said == _checked(design, "toe") and len(said) == 1


# ---------------------------------------------------------------------------------------
# Beside the other rules of the walk
# ---------------------------------------------------------------------------------------

def test_a_value_that_is_left_out_does_not_count_as_given_twice(tmp_path, fake_kb):
    design = _design(_op("CHOP:trigger", {"threshold": False, "Threshold": 0.3}))
    parts = design_parts.settle(copy.deepcopy(design), as_tox=False)
    assert menu_values.given_twice(parts.design) == []
    root, said, _adjusted = _build(tmp_path, design, "toe")
    assert _parm(root) == ["threshold 0 off"] and len(said) == 1


def test_the_menu_step_yields_what_the_file_gets(fake_kb):
    parts = design_parts.settle(_design(
        _op("CHOP:trigger", {"threshold": "no", "threshup": True, "triggeron": "increase"}),
        _op("CHOP:trigger", {"threshold": 0.3}, name="n2")), as_tox=False)
    steps = [[(s.written, s.value) for s in menu_values.menu_step(node, parts)]
             for node in parts.design.walk()]
    assert steps == [[("threshold", "off"), ("threshup", 1), ("triggeron", "increase")], []]


def test_a_component_that_is_not_built_from_its_parameters_is_not_judged(fake_kb):
    """A palette component's parameters are not written."""
    design = _design({"name": "p1", "type": "base", "family": "COMP", "palette": "probe",
                      "parameters": {"opacity": True}})
    assert _checked(design, "toe") == []


# ---------------------------------------------------------------------------------------
# The real knowledge base and the tools
# ---------------------------------------------------------------------------------------

def _tool(name, **arguments):
    import mcp_server as srv
    return json.loads(asyncio.run(srv.call_tool(name, arguments))[0].text)


REAL = [
    ("trigger", "CHOP", "threshold", 0.3, "threshup"),
    ("count", "CHOP", "threshold", 0.5, "threshup"),
    ("timer", "CHOP", "cycle", 8, "maxcycles"),
    ("trail", "CHOP", "resample", 200, "samples"),
    ("trail", "CHOP", "setrate", 30, "rate (Sample Rate)"),
    ("beat", "CHOP", "beat", 4, None),
    ("text", "SOP", "extrude", 0.2, "extrudedepth"),
    ("folder", "DAT", "foldercol", "media/clips", "rootfolder"),
]


@kb
def test_td_validate_and_both_builds_say_it_of_every_example_of_the_ticket(tmp_path):
    design = _design(*(_op(f"{family}:{kind}", {name: value}, name=f"n{i}")
                       for i, (kind, family, name, value, _see) in enumerate(REAL)))
    checked = _tool("td_validate", network=design)
    said = [w["message"] for w in checked["warnings"] if "is a switch" in w["message"]]
    assert checked["valid"] and len(said) == len(REAL)
    for message, (_kind, _family, name, _value, see) in zip(said, REAL):
        assert f'"{name}"' in message and "is a switch (" in message
        assert (see in message) if see else message.endswith("Write true or false.")
    for mode in ("toe", "tox"):
        root, built, _adjusted = _build(tmp_path / mode, design, mode)
        assert built == said
        for i, case in enumerate(REAL):
            assert not [line for line in _parm(root, f"n{i}") if line.split()[0] == case[2]], case


@kb
@both
def test_the_label_of_a_switch_with_a_path_is_no_switch(tmp_path, mode):
    """``folder`` of a Folder DAT is the label of ``foldercol``. How a label leads to a
    parameter is ticket 273's; whatever it says, the path does not go on the switch."""
    design = _design(_op("DAT:folder", {"folder": "media/clips"}))
    root = _build(tmp_path, design, mode)[0]
    assert not [line for line in _parm(root) if line.startswith("foldercol")]


@kb
def test_every_switch_the_knowledge_base_lists_takes_on_and_off_and_nothing_else():
    """And what sounds like it is a parameter of the same operator that takes the value."""
    switches = named = 0
    for token in param_names._by_token()[0]:
        types = {}
        for code, record in param_names.records_of(token):
            if not record.get("tuple_group"):
                types.setdefault(code, record.get("type"))
        for code, kind in types.items():
            if kind != "toggle":
                continue
            switches += 1
            assert switch_values.is_wrong(token, code, 0.3), (token, code)
            assert switch_values.written(token, code, "no") == "off"
            for value, wanted in ((0.3, ("float", "int")), ("a", ("string", "op"))):
                alike = [c for codes in switch_values.alike(token, code, code, value).values()
                         for c in codes]
                named += bool(alike)
                assert all(types[c] in wanted for c in alike), (token, code, alike)
    assert switches > 3000 and 150 < named < 400, (switches, named)
