"""Tickets 106 (part B) and 107: both tools judge every menu value of a design by one rule.

td_validate said "valid" for a Composite TOP with ``operand: "wobble"``, and the build wrote
the word into the file, where TouchDesigner keeps it without a word and shows another entry.
What the build did repair came from a word table that knew the parameter's name and not the
operator.

Now one pass (``core/menu_values.design_findings``) judges each value the writer sends
through its menu step, by ``core/menu_rule.py`` and the operator's own list in the knowledge
base. td_validate reports it (stage 2.6, ``menu_values``). The build asks the same pass
before it writes a file: a value the rule refuses stops it with every refusal in one
answer, a value the rule repairs is written as the menu's word and named in ``adjusted``.
On a list the knowledge base does not mark as compared with TouchDesigner nothing is
refused.

Each test hands the menu index a small knowledge base with or without that mark. How a
name is read still comes from the installed one.
"""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import design_parts, menu_index, menu_rule, menu_values  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from tests import design_tools as tools  # noqa: E402

pytestmark = pytest.mark.requires_kb
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
STAGE = "menu_values"
BUILD = "099.2025.33550"            # as a knowledge base spells the TouchDesigner it was read on

_OPERAND = ("add", "atop", "difference", "hardlight", "maximum", "minimum", "multiply", "over",
            "screen", "softlight", "subtract", "subtractive", "under", "xor")
_OPERAND_LABELS = ("Add", "Atop", "Difference", "Hard Light", "Maximum", "Minimum", "Multiply",
                   "Over", "Screen", "Soft Light", "Subtract", "Subtractive", "Under", "Xor")


def _menu(code, words, labels, default, **more):
    return {"code": code, "type": "menu", "default": default, "menuNames": list(words),
            "menuLabels": list(labels), **more}


def _operators():
    """A few records as KB/operators.json has them."""
    return [
        {"name": "Composite TOP", "family": "TOP", "build_token": "TOP:comp", "parameters": [
            _menu("operand", _OPERAND, _OPERAND_LABELS, "multiply")]},
        {"name": "Math CHOP", "family": "CHOP", "build_token": "CHOP:math", "parameters": [
            _menu("chopop", ("off", "add", "sub", "mul"), ("Off", "Add", "Subtract", "Multiply"),
                  "off")]},
        {"name": "Render TOP", "family": "TOP", "build_token": "TOP:render", "parameters": [
            _menu("antialias", ("aa1", "aa2", "aa4", "aa8", "aa16", "aa32"),
                  ("1x (Off)", "2x", "4x", "8x", "16x", "32x"), "aa4")]},
        {"name": "Container COMP", "family": "COMP", "build_token": "COMP:container",
         "parameters": [_menu("align", ("none", "horizlr", "verttb"),
                              ("None", "Left to Right", "Top to Bottom"), "none")]},
        {"name": "Blur TOP", "family": "TOP", "build_token": "TOP:blur", "parameters": [
            {"code": "chanmask", "type": "menu", "default": "15"}]},
        {"name": "Screen Grab TOP", "family": "TOP", "build_token": "TOP:screengrab",
         "parameters": [{"code": "source", "type": "menu", "machine_menu": True}]},
        {"name": "Attribute POP", "family": "POP", "build_token": "POP:attribute",
         "parameters": [_menu("attr0name", ("custom", "n", "color"), ("Custom", "N", "Color"),
                              "custom")]},
    ]


def _kb(mark):
    operators = _operators()
    said = {"marked": {"menus_measured_on": BUILD,
                       "menus_digest": menu_index.menus_digest(operators)},
            "no mark": {},
            "another digest": {"menus_measured_on": BUILD, "menus_digest": "0" * 64},
            "entries named": {"menus_measured_on": BUILD,
                              "menus_digest": menu_index.menus_digest(operators),
                              "menus_not_measured": ["Composite TOP", "Math CHOP",
                                                     "Render TOP"]}}[mark]
    return menu_index.MenuIndex({"metadata": said, "operators": operators})


@pytest.fixture
def kb(monkeypatch):
    """``kb(mark)`` hands the menu index a small knowledge base; the marked one to begin
    with."""
    def hand(mark="marked"):
        index = _kb(mark)
        monkeypatch.setattr(menu_index, "installed", lambda: index)
        return index
    hand()
    return hand


NOT_MARKED = pytest.mark.parametrize("mark", ["no mark", "another digest", "entries named"])


def _op(name, kind, family, **params):
    return {"name": name, "type": kind, "family": family, "parameters": params}


def _composite(value, name="comp1"):
    return {"operators": [_op(name, "composite", "TOP", operand=value)]}


def _menu_findings(verdict):
    """td_validate's findings of stage 2.6: (its errors, its warnings)."""
    return ([e for e in verdict.get("errors") or [] if e.get("stage") == STAGE],
            [w for w in verdict.get("warnings") or [] if w.get("stage") == STAGE])


def _told(answer):
    """The warnings of a build's answer as texts."""
    return [w["message"] if isinstance(w, dict) else w for w in answer.get("warnings") or []]


def _line(folder, mode, name, code):
    top = Path(folder) / f"p.{mode}.dir" / ("p" if mode == "tox" else "project1")
    return tools.parm(top / f"{name}.parm").get(code)


# ---------------------------------------------------------------------------
# td_validate (ticket 106, part B)
# ---------------------------------------------------------------------------
def test_a_label_is_a_warning_that_names_the_word_the_build_writes(server, kb):
    verdict = tools.validate(server, _composite("Hard Light"))
    errors, (warning,) = _menu_findings(verdict)
    assert verdict["valid"] is True and errors == []
    assert warning == {
        "stage": STAGE, "severity": "warning", "code": "INVALID_MENU_VALUE",
        "message": "comp1: operand value 'Hard Light' written as 'hardlight' (the label of "
                   "that word)",
        "location": "comp1.parameters.operand", "path": "comp1",
        "suggestion": '"operand": "hardlight"'}


def test_a_text_that_is_no_word_is_an_error_that_names_the_words_and_the_build(server, kb):
    verdict = tools.validate(server, _composite("wobble"))
    (error,), warnings = _menu_findings(verdict)
    assert verdict["valid"] is False and warnings == []
    assert error["code"] == "INVALID_MENU_VALUE" and error["severity"] == "error"
    assert error["location"] == "comp1.parameters.operand" and error["path"] == "comp1"
    assert error["message"].startswith(
        "comp1 (Composite TOP): 'operand' has no word 'wobble' in TouchDesigner 2025.33550. "
        "Its words: add (Add), atop (Atop), difference (Difference), hardlight (Hard Light), ")
    assert '(12 of 14; all of them: get_parameter_detail(operator="Composite TOP", ' \
           'parameter="operand"))' in error["message"]
    assert error["message"].endswith('{"raw": "wobble"}.')
    assert "suggestion" not in error            # no one word to say


def test_a_components_own_menu_is_not_the_operators(server, kb, tmp_path):
    """A Container COMP has a menu ``align``; a custom parameter ``Align`` with words of its
    own is another parameter, and is not asked about against that list."""
    design = {"operators": [{
        "name": "c1", "type": "container", "family": "COMP",
        "customPars": [{"name": "Align", "type": "menu", "menuNames": ["left", "right"],
                        "menuLabels": ["Left", "Right"], "default": "left"}],
        "parameters": {"Align": "left", "align": "verttb"}}]}
    assert _menu_findings(tools.validate(server, design)) == ([], [])
    parts = design_parts.settle(copy.deepcopy(design))
    assert list(menu_values.design_findings(parts).verdicts) == [("c1", "align", "align")]
    for mode, top in tools.built(server, tmp_path, design).items():
        lines = tools.parm(top / "c1.parm")
        assert lines["align"] == "0 verttb" and lines["Align"].endswith(" left"), mode


def test_the_new_fields_are_there_only_where_they_hold_something(server, kb):
    """``code``, ``path`` and ``suggestion`` come with a finding of this stage that has
    them; a finding of another stage is as it was."""
    verdict = tools.validate(server, {"operators": [
        _op("comp1", "composite", "TOP", operand="Hard Light"),
        _op("blur1", "blur", "TOP", chanmask="rgb"),
        {"name": "x1", "type": "nosuchoperator", "family": "TOP"}]})
    _errors, (repair, note) = _menu_findings(verdict)
    assert set(repair) == {"stage", "severity", "message", "location", "code", "path",
                           "suggestion"}
    assert note == {"stage": STAGE, "severity": "warning", "code": "MENU_VALUES_NOT_CHECKED",
                    "location": "parameters",
                    "message": "Menu values not checked, no list known: blur1.chanmask."}
    others = [f for f in verdict["errors"] + verdict["warnings"] if f["stage"] != STAGE]
    assert others
    for finding in others:
        assert set(finding) <= {"stage", "severity", "message", "location"}, finding


def test_the_stage_never_stops_the_others_and_can_be_asked_alone(kb):
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    network = converter.from_builder(_composite("wobble"))
    report = pipeline.validate(network)
    stages = [stage.stage for stage in report.stages]
    assert STAGE in stages and stages.index(STAGE) < len(stages) - 1    # the later ones ran
    assert report.stages[stages.index(STAGE)].status == "FAIL" and not report.valid
    alone = pipeline.validate_stage(STAGE, network)
    assert [e.code for e in alone.errors] == ["INVALID_MENU_VALUE"]


# ---------------------------------------------------------------------------
# The build (ticket 107)
# ---------------------------------------------------------------------------
@BOTH_MODES
def test_a_number_outside_the_list_stops_the_build_before_it_writes(server, kb, tmp_path,
                                                                     mode):
    out = tmp_path / "out"
    assert tools.build(server, out, _composite("over"), mode)["status"] == "SUCCESS"
    before = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*")
              if p.is_file()}
    assert before
    answer = tools.build(server, out, _composite(99), mode)
    assert answer["status"] == "ERROR", answer
    (error,), _warnings = _menu_findings(tools.validate(server, _composite(99)))
    assert error["code"] == "MENU_INDEX_NOT_TOKEN"
    assert answer["message"] == f"{error['message']} {menu_rule.share_checked(1, 1)}"
    assert "not the number 99. The menu has 14 words, positions 0 to 13." in error["message"]
    assert answer["message"].endswith(" Nothing was written.")
    refused, = answer["refused"]
    assert refused == {
        "code": "MENU_INDEX_NOT_TOKEN", "severity": "error", "node": "comp1", "path": "comp1",
        "operator": "Composite TOP", "param_given": "operand", "param": "operand",
        "offered": 99, "offered_type": "number", "words": list(_OPERAND[:12]),
        "labels": list(_OPERAND_LABELS[:12]), "total": 14, "rule": menu_rule.OUTSIDE,
        "td_build": BUILD}
    after = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*")
             if p.is_file()}
    assert after == before                      # the build before it is as it was


@BOTH_MODES
def test_a_label_is_written_as_the_menus_word_and_the_answer_says_so(server, kb, tmp_path,
                                                                     mode):
    answer = tools.build(server, tmp_path, _composite("Hard Light"), mode)
    assert answer["status"] == "SUCCESS", answer
    assert _line(tmp_path, mode, "comp1", "operand") == "0 hardlight"
    _errors, (warning,) = _menu_findings(tools.validate(server, _composite("Hard Light")))
    assert answer["adjusted"] == [warning["message"]]
    assert not any("Menu values" in told for told in _told(answer))


@BOTH_MODES
def test_a_word_of_the_menu_is_written_as_given_and_nothing_is_said(server, kb, tmp_path, mode):
    answer = tools.build(server, tmp_path, _composite("multiply"), mode)
    assert answer["status"] == "SUCCESS" and not answer.get("adjusted"), answer
    assert _line(tmp_path, mode, "comp1", "operand") == "0 multiply"
    assert _menu_findings(tools.validate(server, _composite("multiply"))) == ([], [])


@BOTH_MODES
def test_another_letter_case_is_repaired_and_called_case(server, kb, tmp_path, mode):
    design = {"operators": [_op("math1", "math", "CHOP", chopop="Add")]}
    answer = tools.build(server, tmp_path, design, mode)
    assert answer["status"] == "SUCCESS", answer
    assert _line(tmp_path, mode, "math1", "chopop") == "0 add"
    assert answer["adjusted"] == ["math1: chopop value 'Add' written as 'add' (case)"]


@BOTH_MODES
def test_a_number_two_entries_could_mean_is_refused_and_both_are_named(server, kb, tmp_path,
                                                                       mode):
    design = {"operators": [_op("render1", "render", "TOP", antialias=4)]}
    answer = tools.build(server, tmp_path, design, mode)
    assert answer["status"] == "ERROR" and not list(tmp_path.rglob("*.parm")), answer
    assert "aa16 (16x)" in answer["message"] and "aa4 (4x)" in answer["message"]
    assert answer["refused"][0]["candidates"] == ["aa16", "aa4"]
    (error,), _warnings = _menu_findings(tools.validate(server, design))
    assert error["message"] in answer["message"] and error["code"] == "MENU_INDEX_NOT_TOKEN"


def test_every_refusal_of_a_design_is_in_one_answer(server, kb, tmp_path):
    """Up to 20 by name, the rest counted, and what share of the design was checked."""
    design = {"operators": [_op(f"comp{i}", "composite", "TOP", operand="wobble")
                            for i in range(23)] + [_op("over1", "over", "TOP")]}
    errors, _warnings = _menu_findings(tools.validate(server, design))
    assert len(errors) == 23
    answer = tools.build(server, tmp_path, design, "tox")
    assert answer["status"] == "ERROR" and len(answer["refused"]) == 20
    assert [r["path"] for r in answer["refused"]] == [f"comp{i}" for i in range(20)]
    for error in errors[:20]:
        assert error["message"] in answer["message"]
    assert errors[20]["message"] not in answer["message"]
    assert answer["message"].endswith(
        "(3 more.) " + menu_rule.share_checked(23, 23))


# ---------------------------------------------------------------------------
# A knowledge base whose lists were not compared with TouchDesigner
# ---------------------------------------------------------------------------
@NOT_MARKED
def test_on_a_list_that_was_not_compared_nothing_is_refused(server, kb, tmp_path, mark):
    kb(mark)
    design = {"operators": [
        _op("comp1", "composite", "TOP", operand="Hard Light"),
        _op("math1", "math", "CHOP", chopop="Add"),
        _op("comp2", "composite", "TOP", operand=99),
        _op("comp3", "composite", "TOP", operand="wobble"),
        _op("render1", "render", "TOP", antialias=4)]}
    verdict = tools.validate(server, design)
    errors, warnings = _menu_findings(verdict)
    assert verdict["valid"] is True and errors == []
    answer = tools.build(server, tmp_path, design, "tox")
    assert answer["status"] == "SUCCESS" and "refused" not in answer, answer
    written = {name: _line(tmp_path, "tox", name, code) for name, code in (
        ("comp1", "operand"), ("math1", "chopop"), ("comp2", "operand"), ("comp3", "operand"),
        ("render1", "antialias"))}
    assert written == {"comp1": "0 hardlight", "math1": "0 add",            # still repaired
                       "comp2": "0 99", "comp3": "0 wobble", "render1": "0 4"}   # as given
    assert answer["adjusted"] == [
        "comp1: operand value 'Hard Light' written as 'hardlight' (the label of that word)",
        "math1: chopop value 'Add' written as 'add' (case)"]
    said, = [told for told in _told(answer) if told.startswith("Menu values not checked")]
    assert said in [w["message"] for w in warnings]         # td_validate's sentence
    if mark == "entries named":
        assert said.startswith("Menu values not checked: the KB's menu lists of Composite "
                               "TOP, Math CHOP, Render TOP were not compared with "
                               "TouchDesigner.")
    else:
        assert said.startswith(menu_values.NOT_COMPARED_SAID)
    assert said.endswith(" Not among the words the KB lists there: comp2.operand, "
                         "comp3.operand, render1.antialias.")


# ---------------------------------------------------------------------------
# What is not judged
# ---------------------------------------------------------------------------
def test_a_menu_without_a_list_is_named_once_by_both_tools(server, kb, tmp_path):
    design = {"operators": [_op("blur1", "blur", "TOP", chanmask="rgb"),
                            _op("blur2", "blur", "TOP", chanmask="a")]}
    said = "Menu values not checked, no list known: blur1.chanmask, blur2.chanmask."
    _errors, warnings = _menu_findings(tools.validate(server, design))
    assert [w["message"] for w in warnings] == [said]
    answer = tools.build(server, tmp_path, design, "toe")
    assert answer["status"] == "SUCCESS" and said in _told(answer)
    assert _line(tmp_path, "toe", "blur1", "chanmask") == "0 rgb"


@pytest.mark.parametrize("value", [
    {"expr": "'wob' + 'ble'"}, True, ["over"], {"raw": "wobble"},
    {"value": "over", "expr": "me.digits"}], ids=str)
def test_an_expression_a_switch_a_list_and_a_raw_value_are_not_judged(kb, value):
    parts = design_parts.settle(_composite(value))
    judged = menu_values.design_findings(parts)
    assert judged.findings == () and judged.checked == 0
    assert all(v.kind == menu_rule.NOTHING for v in judged.verdicts.values())


def test_a_menu_the_computer_fills_is_never_judged(server, kb, tmp_path):
    design = {"operators": [_op("grab1", "screengrab", "TOP", source="made up")]}
    assert _menu_findings(tools.validate(server, design)) == ([], [])
    judged = menu_values.design_findings(design_parts.settle(copy.deepcopy(design)))
    assert [(v.kind, v.why) for v in judged.verdicts.values()] == [
        (menu_rule.NOTHING, menu_rule.MACHINE)]
    answer = tools.build(server, tmp_path, design, "tox")
    assert answer["status"] == "SUCCESS" and "refused" not in answer
    assert not any("Menu values" in told for told in _told(answer))


# ---------------------------------------------------------------------------
# One judgement: the pass, the writer and td_validate
# ---------------------------------------------------------------------------
_MIXED = {"operators": [
    _op("comp1", "composite", "TOP", operand="Hard Light"),
    _op("math1", "math", "CHOP", chopop=1),
    _op("blur1", "blur", "TOP", chanmask="rgb"),
    _op("comp2", "composite", "TOP", operand={"raw": "wobble"}),
    {"name": "c1", "type": "container", "family": "COMP", "parameters": {"align": "Top to Bottom"},
     "operators": [_op("comp3", "composite", "TOP", Operation="SUBTRACT")]}]}


@BOTH_MODES
def test_td_validate_and_the_build_report_the_same(server, kb, tmp_path, mode):
    _errors, warnings = _menu_findings(tools.validate(server, _MIXED))
    answer = tools.build(server, tmp_path, _MIXED, mode)
    assert answer["status"] == "SUCCESS", answer
    repairs = [w for w in warnings if w.get("suggestion")]
    assert [w["message"] for w in repairs] == [
        "comp1: operand value 'Hard Light' written as 'hardlight' (the label of that word)",
        "math1: chopop value 1 written as 'add' (position 1 of the menu; write the word)",
        "c1: align value 'Top to Bottom' written as 'verttb' (the label of that word)",
        "c1/comp3: Operation value 'SUBTRACT' written as 'subtract' (case)"]
    assert [w["code"] for w in repairs] == ["INVALID_MENU_VALUE", "MENU_INDEX_NOT_TOKEN",
                                            "INVALID_MENU_VALUE", "INVALID_MENU_VALUE"]
    for w in repairs:
        assert w["message"] in answer["adjusted"]
    once = [w["message"] for w in warnings if not w.get("suggestion")]
    assert once == ["Menu values not checked, no list known: blur1.chanmask."]
    for said in once + ["Written unchecked, as asked: comp2.operand."]:   # the build's own
        assert said in _told(answer)
    top = tmp_path / f"p.{mode}.dir" / ("p" if mode == "tox" else "project1")
    for w in repairs:                           # the file holds the word td_validate names
        code, word = json.loads("{" + w["suggestion"] + "}").popitem()
        assert tools.parm(top / f"{w['path']}.parm")[code] == f"0 {word}"
    assert tools.parm(top / "comp2.parm")["operand"] == "0 wobble"


def test_the_writer_takes_its_word_from_the_pass_and_stops_without_one(kb, tmp_path,
                                                                        monkeypatch):
    """A value the writer sends through the menu step that the pass did not judge is a fault
    of this program: the build stops and does not guess."""
    real = tb._MENU.design_findings

    def blind(parts, **more):
        judged = real(parts, **more)
        return judged._replace(verdicts={})
    monkeypatch.setattr(tb._MENU, "design_findings", blind)
    with pytest.raises(AssertionError, match="comp1.operand was not judged"):
        tools.run(tmp_path, _composite("over"), tox=True)


def test_a_menu_of_a_later_block_of_a_list_is_not_judged(server, kb, tmp_path):
    """The knowledge base holds the record of a list's first block only (``attr0name``), so
    the same menu in a later block (``attr1name``) has no list to be judged by: both tools
    say nothing and the build writes the value as given, as before the check. Judging block
    N by block 0's record is its own ticket; until then this is how it stands."""
    def design(**params):
        return {"operators": [_op("a", "attribute", "POP", **params)]}
    later = design(attr0name="color", attr1name="Cd")
    assert _menu_findings(tools.validate(server, later)) == ([], [])
    answer = tools.build(server, tmp_path / "a", later, "tox")
    assert answer["status"] == "SUCCESS" and not answer.get("adjusted")
    assert _line(tmp_path / "a", "tox", "a", "attr1name") == "0 Cd"
    first = design(attr0name="Cd")
    assert [e["code"] for e in _menu_findings(tools.validate(server, first))[0]] == [
        "INVALID_MENU_VALUE"]
    assert tools.build(server, tmp_path / "b", first, "tox")["status"] == "ERROR"


def test_an_empty_text_is_refused_and_named_as_what_was_offered(server, kb, tmp_path):
    """An empty text is no word of a menu. It is a value all the same: the entry of
    ``refused`` says that it was the one offered."""
    design = _composite("")
    error, = _menu_findings(tools.validate(server, design))[0]
    assert error["code"] == "INVALID_MENU_VALUE" and "has no word ''" in error["message"]
    answer = tools.build(server, tmp_path / "a", design, "tox")
    assert answer["status"] == "ERROR"
    refused, = answer["refused"]
    assert refused["offered"] == "" and refused["param"] == "operand"
    assert "repair" not in refused          # an empty field of another kind stays out


@BOTH_MODES
def test_without_a_knowledge_base_the_answer_names_the_missing_file(server, tmp_path,
                                                                  monkeypatch, mode):
    """No knowledge base, no judgement: the build must end as it did before the menu check,
    with the file that is missing, and not as a fault of this program."""
    from core import param_names
    from meta_agentic.execution import param_name_resolver as resolver
    missing = tmp_path / "KB" / "operators.json"

    def no_file(path=None):
        raise FileNotFoundError(2, "No such file or directory", str(missing))
    monkeypatch.setattr(param_names, "load_kb", no_file)
    monkeypatch.setattr(resolver, "_kb_cache", None)
    monkeypatch.setattr(menu_index, "installed", lambda: menu_index.MenuIndex({}))
    design = {"operators": [_op("a", "lfo", "CHOP", freq=2),
                            _op("c1", "composite", "TOP", operand="Hard Light")]}
    answer = tools.build(server, tmp_path / "a", design, mode)
    assert answer["status"] == "ERROR"
    said = json.dumps(answer)
    assert "operators.json" in said and "No such file" in said
    assert "was not judged" not in said and "AssertionError" not in said
    assert "internal error" not in said.lower()


# ---------------------------------------------------------------------------
# The advice of a refusal, followed word by word
# ---------------------------------------------------------------------------
def test_the_word_a_refusal_names_builds(server, kb, tmp_path):
    answer = tools.build(server, tmp_path / "a", _composite("mult"), "tox")
    assert answer["status"] == "ERROR"
    paste, = re.findall(r'Likely meant: multiply \(Multiply\); if so, write ("operand": '
                        r'"multiply")\.', answer["message"])
    assert answer["refused"][0]["repair"] == paste
    assert answer["refused"][0]["candidates"] == ["multiply"]
    design = {"operators": [{"name": "comp1", "type": "composite", "family": "TOP",
                             "parameters": json.loads("{" + paste + "}")}]}
    assert _menu_findings(tools.validate(server, design)) == ([], [])
    again = tools.build(server, tmp_path / "b", design, "tox")
    assert again["status"] == "SUCCESS" and not again.get("adjusted")
    assert _line(tmp_path / "b", "tox", "comp1", "operand") == "0 multiply"


def test_the_raw_form_a_refusal_names_is_written_as_given_and_said(server, kb, tmp_path):
    answer = tools.build(server, tmp_path / "a", _composite("wobble"), "tox")
    raw, = re.findall(r'in a list a device fills: (\{"raw": "wobble"\})\.', answer["message"])
    design = _composite(json.loads(raw))
    said = "Written unchecked, as asked: comp1.operand."
    verdict = tools.validate(server, design)
    assert verdict["valid"] is True and _menu_findings(verdict) == ([], [])
    again = tools.build(server, tmp_path / "b", design, "tox")
    assert again["status"] == "SUCCESS" and said in _told(again)
    assert _line(tmp_path / "b", "tox", "comp1", "operand") == "0 wobble"


class _Graph:
    """Stands for the loaded knowledge base behind get_parameter_detail."""
    nodes = ["x"]

    def get_operator_info(self, name):
        return name == "Composite TOP" and {
            "name": name, "family": "TOP", "wiki_parameters": {"operand": {
                "type": "menu", "label": "Operation", "default": "multiply",
                "menuNames": list(_OPERAND), "menuLabels": list(_OPERAND_LABELS)}}}


def _the_call_named(server, folder, monkeypatch):
    """(the call a refusal names for the whole list, a function that makes a call)"""
    import asyncio
    answer = tools.build(server, folder, _composite("wobble"), "tox")
    call, = re.findall(r"all of them: get_parameter_detail\(([^)]+)\)", answer["message"])
    monkeypatch.setattr(server, "_KB_STATUS", "ready")
    monkeypatch.setattr(server, "knowledge_graph", _Graph())
    return call, lambda **arguments: asyncio.run(
        server.call_tool("get_parameter_detail", arguments))[0].text


def test_the_tool_a_refusal_names_lists_every_word(server, kb, tmp_path, monkeypatch):
    call, ask = _the_call_named(server, tmp_path, monkeypatch)
    operator, parameter = re.findall(r'="([^"]+)"', call)
    listed = ask(operator_name=operator, parameter_name=parameter)
    assert all(f'"{word}"' in listed for word in _OPERAND), listed


@pytest.mark.xfail(strict=True, reason=(
    "The refusal writes the call as get_parameter_detail(operator=..., parameter=...); the "
    "tool's arguments are operator_name and parameter_name, so the call as written finds "
    "nothing. The sentence is menu_rule.refusal_message, merged with ticket 106 part A, and "
    "a copy of that file is built into the live component: correcting it needs the "
    "component rebuilt, which is a follow-up of tickets 106 and 107 and not part of them."))
def test_the_call_a_refusal_names_works_as_it_is_written(server, kb, tmp_path, monkeypatch):
    call, ask = _the_call_named(server, tmp_path, monkeypatch)
    listed = ask(**dict(re.findall(r'(\w+)="([^"]+)"', call)))
    assert all(f'"{word}"' in listed for word in _OPERAND), listed


def test_the_word_a_repair_names_is_taken_as_it_is(server, kb, tmp_path):
    _errors, (warning,) = _menu_findings(tools.validate(server, _composite("Hard Light")))
    design = {"operators": [{"name": "comp1", "type": "composite", "family": "TOP",
                             "parameters": json.loads("{" + warning["suggestion"] + "}")}]}
    assert _menu_findings(tools.validate(server, design)) == ([], [])
    answer = tools.build(server, tmp_path, design, "tox")
    assert answer["status"] == "SUCCESS" and not answer.get("adjusted")


# ---------------------------------------------------------------------------
# The build gate (Track A) builds from a capture that holds made-up menu texts
# ---------------------------------------------------------------------------
def test_track_a_sends_its_made_up_menu_texts_unchecked(kb, monkeypatch):
    for folder in ("eval", "eval/build_gate"):
        monkeypatch.syspath_prepend(str(_REPO_ROOT / folder))
    import track_a_offline

    def sent(**params):
        design = {"operators": [_op("op0", "composite", "TOP", **params)], "connections": []}
        return track_a_offline.made_up_as_raw(design), design["operators"][0]["parameters"]
    assert sent(operand="over_perturbed", resmult=True) == (
        ["operand"], {"operand": {"raw": "over_perturbed"}, "resmult": True})
    # a word of the menu, and a refusal that is no made-up text of the capture, stay
    assert sent(operand="over") == ([], {"operand": "over"})
    assert sent(operand="wobble") == ([], {"operand": "wobble"})
    assert sent(operand=99) == ([], {"operand": 99})


def test_the_gate_knows_what_the_menu_rule_does_to_its_capture(monkeypatch):
    """The capture is older than the knowledge base: a value the build repairs is not the
    captured one, and one it refuses builds nothing. Each such operator is named; anything
    else on them is still a failure."""
    for folder in ("eval", "eval/build_gate"):
        monkeypatch.syspath_prepend(str(_REPO_ROOT / folder))
    import gate_common

    def kind(op, verdict, built=None, said=None):
        return gate_common.classify_residual({
            "op": op, "verdict": verdict, "build_error": said,
            "params": {"value_mismatches": [{"code": code, "built": line}
                                            for code, line in (built or {}).items()]}})["kind"]
    refusal = "exception: op0 (ST2110 Device CHOP): 'driver' has no word 'deltacast' in ..."
    assert kind("ST2110 Device CHOP", "BUILD_FAIL", said=refusal) == "expected"
    assert kind("ST2110 Device CHOP", "BUILD_FAIL", said="exception: no folder") == "principled"
    assert kind("ST2110 Device CHOP", "PARAM_VALUE", {"driver": "0 aja"}) == "principled"
    assert kind("Render TOP", "PARAM_VALUE", {"antialias": "0 aa4"}) == "expected"
    # only the word the rule writes there: another value on the same parameter is a failure
    assert kind("Render TOP", "PARAM_VALUE", {"antialias": "0 aa8"}) == "principled"
    assert kind("Render TOP", "PARAM_VALUE", {"antialias": "0 aa4",
                                              "camera": "0 cam1"}) == "principled"
    assert kind("Render TOP", "BUILD_FAIL") == "principled"
    assert kind("Circle POP", "PARAM_VALUE", {"tangent": "0 point",
                                              "texture": "0 vert"}) == "expected"
    assert kind("Circle POP", "PARAM_VALUE", {"tangent": "0 vert"}) == "principled"
    assert kind("Blob Track CHOP", "PARAM_VALUE", {"searchmode": "0 consecutive"}) == "expected"
    assert kind("Blob Track CHOP", "PARAM_VALUE", {"searchmode": "0 1"}) == "principled"
    assert kind("Noise TOP", "PARAM_VALUE", {"type": "0 sparse"}) == "principled"
    assert kind("Lookup DAT", "PARAM_DROPPED", {"valuelocation": "0 x"}) == "expected"


# ---------------------------------------------------------------------------
# The way back: the two switches of the rule
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("switch, value, code", [
    ("REFUSE_NUMBER", 99, "MENU_INDEX_NOT_TOKEN"), ("REFUSE_WORD", "wobble",
                                                    "INVALID_MENU_VALUE")])
def test_a_switch_that_is_off_turns_its_refusals_into_warnings(server, kb, tmp_path,
                                                               monkeypatch, switch, value, code):
    other = 99 if value == "wobble" else "wobble"
    monkeypatch.setattr(menu_rule, switch, False)
    verdict = tools.validate(server, _composite(value))
    errors, (warning,) = _menu_findings(verdict)
    assert verdict["valid"] is True and errors == []
    assert warning["code"] == code and warning["severity"] == "warning"
    assert "suggestion" not in warning
    answer = tools.build(server, tmp_path, _composite(value), "tox")
    assert answer["status"] == "SUCCESS" and "refused" not in answer, answer
    assert warning["message"] in _told(answer) and not answer.get("adjusted")
    assert _line(tmp_path, "tox", "comp1", "operand") == f"0 {value}"
    (error,), _warnings = _menu_findings(tools.validate(server, _composite(other)))
    assert error["severity"] == "error"         # the other switch is still on
