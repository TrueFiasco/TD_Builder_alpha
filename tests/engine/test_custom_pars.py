"""Custom parameters of a COMP are written the way TouchDesigner writes them.

Before: a menu became a plain number field and lost its entries (a default given by name
crashed the build), an int got a float's type code, an unknown type silently became a
float, the nested `customPages` form wrote one junk parameter named after the page and
lost the rest, labels/pages with quotes were written raw, bad or repeated names went
through, enable expressions were appended unquoted, and td_validate said valid to all of
it. One module (engine/core/custom_pars.py) now decides for td_validate and the builder.

Ground truth for the expected lines: the committed knotgen fixture (a .cparm saved by
TouchDesigner itself) and line shapes counted in the TouchDesigner palette (see the module
notes). Every line written must also read back through kb_build's .cparm parser.
"""
import copy
import functools
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core.custom_pars import (STYLES, check_custom_pars, cparm_text,  # noqa: E402
                              value_entries)
from kb_build.user_components import parse_cparm  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

KNOTGEN = _REPO_ROOT / "eval/agent_eval/fixtures/knotgen.tox.dir/knotgen.cparm"


def _cparm(pars):
    got, pages, problems = check_custom_pars({"customPars": copy.deepcopy(pars)}, "ctl")
    assert problems == []
    return cparm_text(got, pages)


def _problems(op):
    return check_custom_pars(copy.deepcopy(op), "ctl")[2]


# ---------------------------------------------------------------------------
# The written file
# ---------------------------------------------------------------------------
def test_knotgen_is_rewritten_byte_for_byte():
    """A .cparm TouchDesigner saved, re-written from the design that describes it."""
    pars = [
        {"name": "Numpoints", "label": "Num Points", "type": "int", "default": 200,
         "min": 16, "max": 2000, "clampMin": True, "clampMax": True, "page": "Knot"},
        {"name": "Scale", "type": "xyz", "default": [1, 1, 1], "page": "Knot"},
        {"name": "Knottype", "label": "Knot Type", "type": "menu", "page": "Knot",
         "menuNames": ["trefoil", "figure8", "torus", "circle"],
         "menuLabels": ["Trefoil", "Figure-Eight", "Torus (2,3)", "Circle"],
         "default": "trefoil"},
    ]
    want = KNOTGEN.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert _cparm(pars) == want


@pytest.mark.parametrize("style", sorted(STYLES))
def test_every_type_reads_back_through_the_kb_parser(style):
    par = {"name": "Thing", "label": "My \"odd\" label", "type": style, "page": "Two Words"}
    if style[-1].isdigit():
        par.update(type=style[:-1], size=int(style[-1]))
    if STYLES[style][3] in ("menu", "strmenu"):
        par.update(menuNames=["a", "b c"], menuLabels=["A", "B C"], default="b c")
    pages, parsed, warnings = parse_cparm(_cparm([par]))
    assert warnings == [] and pages == ["Two Words"]
    (rec,) = parsed
    assert (rec["name"], rec["label"], rec["page"]) == ("Thing", 'My "odd" label', "Two Words")
    kind = STYLES[style][3]
    assert rec["type_class"] == {
        "none": style, "toggle": "toggle", "text": "string", "menu": "menu", "strmenu": "menu",
        "number": "multi" if len(STYLES[style][2]) > 1 else "number"}[kind]
    if STYLES[style][3] in ("menu", "strmenu"):
        assert rec["menu"] == [{"token": "a", "label": "A"}, {"token": "b c", "label": "B C"}]
        assert rec["default"] == "b c"


def test_codes_layout_and_values_per_type():
    text = _cparm([
        {"name": "Count", "type": "Int", "default": 5, "min": 1, "max": 100},
        {"name": "Tint", "type": "rgb", "default": [1, 0, 0]},
        {"name": "Size", "type": "float", "size": 2, "default": [1, 2]},
        {"name": "Src", "type": "op", "default": "../x"},
        {"name": "Go", "type": "pulse"},
        {"name": "On", "type": "toggle", "default": True},
        {"name": "Ver", "type": "str", "default": "1.4", "enable": "me.par.On == 1",
         "help": "Shown on hover."},
    ])
    lines = text.splitlines()
    assert lines[1] == "pages 1 Custom"
    assert lines[2] == '772804866 Count Count 1 1 1 1 1 100 100 2 5 "" "" Custom 0'
    assert lines[3] == ('772809473 Tint Tint 1 1 0 0 1 1 1 1 0 0 1 1 1 1 0 0 1 1 1 '
                        '2 1 "" "" 2 0 "" "" 2 0 "" "" Custom 1')
    assert lines[4] == ('772805121 Size Size 1 1 0 0 1 1 1 1 0 0 1 1 1 '
                        '2 1 "" "" 2 2 "" "" Custom 2')
    assert lines[5] == '772804878 Src Src 1 1 0 0 1 1 1 2 0 ../x "" Custom 3'
    assert lines[6] == '772804869 Go Go 1 1 0 0 1 1 1 2 0 "" "" Custom 4'
    assert lines[7] == '772804867 On On 1 1 0 0 1 1 1 2 1 "" "" Custom 5'
    # enable (+0x20000) and help (+0x40000) set their flag bits. A text that looks like a
    # number stands without quotation marks, as in the files TouchDesigner saves (ticket 260)
    assert lines[8] == ('773198084 Ver Ver 1 1 0 0 1 1 1 2 0 1.4 "" Custom 6 '
                        '"me.par.On == 1" 1 "Shown on hover."')


@pytest.mark.parametrize("text", ["5", "-5", ".5", "1e3", "5.", "0"])
def test_a_text_that_looks_like_a_number_is_read_back_as_that_text(text):
    """The builder quoted it so that the repo's own reader would not take it for the number
    beside it. The reader goes by the place, so the one writer of a text is enough."""
    pars, pages, problems = check_custom_pars(
        {"custom_pars": [{"name": "Title", "style": "str", "default": text}]}, "c")
    assert problems == []
    written = cparm_text(pars, pages)
    assert f' 2 0 {text} "" ' in written
    assert parse_cparm(written)[1][0]["default"] == text


def test_nested_custom_pages_keep_every_parameter():
    op = {"customPages": [
        {"name": "Controls", "parameters": [
            {"name": "Mode", "type": "menu", "menuNames": ["narrow", "wide"],
             "menuLabels": ["Narrow", "Wide"], "default": "wide"},
            {"name": "Speed", "type": "float", "default": 1.5, "min": 0, "max": 5}]},
        {"name": "About", "parameters": [{"name": "Version", "type": "str", "default": "x"}]}]}
    pars, pages, problems = check_custom_pars(op, "ctl")
    assert problems == [] and pages == ["Controls", "About"]
    assert [(p["name"], p["page"]) for p in pars] == [
        ("Mode", "Controls"), ("Speed", "Controls"), ("Version", "About")]
    text = cparm_text(pars, pages)
    assert "4097 2 narrow Narrow wide Wide 0" in text and "Controls\" 0" not in text


def test_the_taught_forms_still_work():
    """The table in Agents/experts/td_designer/build.md, menuItems included."""
    text = _cparm([
        {"name": "Speed", "type": "Float", "default": 1.0, "min": 0, "max": 10, "page": "Controls"},
        {"name": "Count", "type": "Int", "default": 5},
        {"name": "Active", "type": "Toggle", "default": True, "page": "Controls"},
        {"name": "Label", "type": "String", "default": "Hello"},
        {"name": "Mode", "type": "Menu", "menuItems": ["Off", "On"]},
    ])
    assert "4097 2 Off Off On On" in text
    _pages, parsed, warnings = parse_cparm(text)
    assert warnings == [] and {p["name"] for p in parsed} == {"Speed", "Count", "Active",
                                                             "Label", "Mode"}


# ---------------------------------------------------------------------------
# Refused, with a message that says what to write
# ---------------------------------------------------------------------------
BAD = {
    "unknown type": ({"name": "Bogus", "type": "slider9"}, "Supported: float"),
    "no evidence for xyzw": ({"name": "Quat", "type": "xyzw"}, "no TouchDesigner-written"),
    "int size 3": ({"name": "Cells", "type": "int", "size": 3}, "no TouchDesigner-written"),
    "lower-case first": ({"name": "speed"}, "upper-case letter"),
    "camel case": ({"name": "MyPar"}, "upper-case letter"),
    "two lines": ({"name": "Notes", "type": "str", "default": "a\nb"}, "in 'parameters'"),
    "menu without entries": ({"name": "Mode", "type": "menu"}, "menuNames"),
    "menu default by index": ({"name": "Mode", "type": "menu", "menuNames": ["a", "b"],
                               "default": 1}, "never an index"),
    "menu labels too short": ({"name": "Mode", "type": "menu", "menuNames": ["a", "b"],
                               "menuLabels": ["A"]}, "as long as"),
    "list default on a float": ({"name": "Gain", "type": "float", "size": 1,
                                 "default": [1, 2]}, "holds one value"),
    "wrong count": ({"name": "Tint", "type": "rgb", "default": [1, 0]}, "holds 3"),
    "int not whole": ({"name": "Count", "type": "int", "default": 1.5}, "whole number"),
    "default on a pulse": ({"name": "Go", "type": "pulse", "default": 3}, "no default"),
    "unknown key": ({"name": "Gain", "slider": True}, "unknown key"),
}


@pytest.mark.parametrize("label", sorted(BAD))
def test_bad_definitions_are_refused(label):
    par, hint = BAD[label]
    problems = _problems({"customPars": [par]})
    assert problems and hint in problems[0] and "operator 'ctl'" in problems[0], problems


def test_names_must_be_unique_across_components():
    assert "already taken" in _problems({"customPars": [
        {"name": "Gain"}, {"name": "Gain"}]})[0]
    assert "already taken" in _problems({"customPars": [
        {"name": "Tint", "type": "rgb"}, {"name": "Tintr"}]})[0]


def test_customPages_flat_list_is_the_same_as_customPars():
    a = check_custom_pars({"customPages": [{"name": "Gain", "page": "P"}]}, "c")
    b = check_custom_pars({"customPars": [{"name": "Gain", "page": "P"}]}, "c")
    assert a == b and a[2] == []


# ---------------------------------------------------------------------------
# Values in `parameters`
# ---------------------------------------------------------------------------
def test_values_go_to_the_parm_file_by_name_and_component():
    pars, _p, _ = check_custom_pars({"customPars": [
        {"name": "Mode", "type": "menu", "menuNames": ["narrow", "wide"],
         "menuLabels": ["Narrow", "Wide"]},
        {"name": "Tint", "type": "rgb"}, {"name": "On", "type": "toggle"},
        {"name": "Speed"}]}, "ctl")
    entries, rest, problems = value_entries(pars, {
        "Mode": "Wide", "Tint": [0, 1, 0.5], "On": "on", "Speed": {"expr": "absTime.seconds"},
        "opacity": 0.5}, "ctl")
    assert problems == [] and rest == {"opacity": 0.5}
    assert entries == [("Mode", 64, "wide", None), ("Tintr", 64, 0, None),
                       ("Tintg", 64, 1, None), ("Tintb", 64, 0.5, None),
                       ("On", 64, True, None), ("Speed", 113, 0, "absTime.seconds")]


@pytest.mark.parametrize("params,hint", [
    ({"Mode": "medium"}, "not one of the menu's names"),
    ({"Mode": 1}, "never an index"),
    ({"Tint": [1, 0]}, "list of 3"),
    ({"Tintx": 1}, "Tintr, Tintg, Tintb"),
    ({"Speed": "fast"}, "not a number"),
    ({"On": 7}, "true or false"),
])
def test_bad_values_are_refused(params, hint):
    pars, _p, _ = check_custom_pars({"customPars": [
        {"name": "Mode", "type": "menu", "menuNames": ["narrow", "wide"]},
        {"name": "Tint", "type": "rgb"}, {"name": "On", "type": "toggle"},
        {"name": "Speed"}]}, "ctl")
    problems = value_entries(pars, params, "ctl")[2]
    assert problems and hint in problems[0], problems


# ---------------------------------------------------------------------------
# td_validate and the builder agree (KB)
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def _stack():
    from api.validate import build_validation_stack
    return build_validation_stack()


def _validate(design):
    _reg, conv, pipeline = _stack()
    report = pipeline.validate(conv.from_builder(copy.deepcopy(design)), "t")
    return [e.message for e in report.get_errors()], [w.message for w in report.get_warnings()]


def _toe(tmp_path, design):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    b = ToeBuilderBridge(Path(tmp_path), verbose=False)
    b.build_from_design(copy.deepcopy(design), "c")
    return b


def _comp(**fields):
    return {"operators": [{"name": "ctl", "type": "base", "family": "COMP", **fields}]}


@pytest.mark.requires_kb
@pytest.mark.parametrize("fields", [
    {"customPars": [{"name": "Bogus", "type": "slider9"}]},
    {"customPars": [{"name": "speed"}]},
    {"customPages": [{"name": "C", "parameters": [{"name": "Mode", "type": "menu",
                                                   "menuNames": ["a"], "default": "z"}]}]},
    {"customPars": [{"name": "Mode", "type": "menu", "menuNames": ["a", "b"]}],
     "parameters": {"Mode": "c"}},
])
def test_validator_errors_and_builder_refuses_with_the_same_message(tmp_path, fields):
    design = _comp(**fields)
    errors, _ = _validate(design)
    mine = [e for e in errors if "operator 'ctl'" in e]
    assert mine, errors
    with pytest.raises(ValueError) as exc:
        _toe(tmp_path, design)
    assert str(exc.value) == " ".join(mine)


@pytest.mark.requires_kb
def test_the_reported_design_builds_right(tmp_path):
    design = _comp(parameters={"Mode": "wide", "Speed": 2.5}, customPages=[
        {"name": "Controls", "parameters": [
            {"name": "Mode", "label": "Mode", "type": "menu", "menuNames": ["narrow", "wide"],
             "menuLabels": ["Narrow", "Wide"], "default": "wide"},
            {"name": "Speed", "label": "Speed", "type": "float", "default": 1.5, "min": 0,
             "max": 5},
            {"name": "Title", "type": "str", "default": "hello"},
            {"name": "On", "type": "toggle", "default": True}]}])
    errors, warnings = _validate(design)
    assert not [e for e in errors if "ctl" in e] and not [w for w in warnings if "ctl" in w]
    _toe(tmp_path, design)
    base = tmp_path / "c.toe.dir" / "project1"
    cparm = (base / "ctl.cparm").read_text(encoding="utf-8")
    _pages, parsed, warns = parse_cparm(cparm)
    assert warns == [] and [p["name"] for p in parsed] == ["Mode", "Speed", "Title", "On"]
    parm = (base / "ctl.parm").read_text(encoding="utf-8").splitlines()
    assert "Mode 64 wide" in parm and "Speed 64 2.5" in parm


@pytest.mark.requires_kb
def test_custom_pars_in_a_container_and_on_a_non_comp(tmp_path):
    design = {"operators": [{"name": "n1", "type": "noise", "family": "TOP",
                             "customPars": [{"name": "Gain"}]}],
              "containers": [{"name": "box", "type": "base",
                              "customPars": [{"name": "Gain", "default": 0.5}],
                              "parameters": {"Gain": 0.25},
                              "operators": [{"name": "c1", "type": "constant",
                                             "family": "CHOP"}]}]}
    errors, warnings = _validate(design)
    assert not [e for e in errors if "Gain" in e]
    assert [w for w in warnings if "operator 'n1'" in w and "no effect" in w]
    b = _toe(tmp_path, design)
    assert [w for w in b.build_warnings if "operator 'n1'" in w and "no effect" in w]
    base = tmp_path / "c.toe.dir" / "project1"
    assert "Gain" in (base / "box.cparm").read_text(encoding="utf-8")
    assert "Gain 64 0.25" in (base / "box.parm").read_text(encoding="utf-8")
    assert not (base / "n1.cparm").exists()
