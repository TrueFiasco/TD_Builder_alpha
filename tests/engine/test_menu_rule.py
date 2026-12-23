"""The rule for one value of a menu parameter (ticket 106; the menu-value specification,
sections 4.5, 4.6, 4.9 and 4.11).

HERMETIC but for the three tests marked ``requires_kb``. The hermetic ones judge against a
small KB made here and handed to the index, marked as compared with TouchDesigner: the
published KB carries no such mark, so nothing is ever refused on it. The lists are cut-down
copies of real ones; no list here is filled from a machine.
"""
from __future__ import annotations

import ast
import collections
import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import menu_index as MI  # noqa: E402
from core import menu_rule as R  # noqa: E402

BUILD = "2025.33550"
NUMBER, WORD = "MENU_INDEX_NOT_TOKEN", "INVALID_MENU_VALUE"


# --- the small KB -------------------------------------------------------------------
def menu(code: str, *entries, **more) -> dict:
    """A KB record: ``entries`` are (word, label)."""
    return {"code": code, "type": "menu", "default": entries[0][0] if entries else None,
            "menuNames": [w for w, _ in entries], "menuLabels": [l for _, l in entries], **more}


def operator(token: str, name: str, *parameters) -> dict:
    return {"type": "operator", "name": name, "family": token.split(":")[0],
            "build_token": token, "parameters": list(parameters)}


ANTIALIAS = [("aa1", "1x (Off)"), ("aa2", "2x"), ("aa4", "4x"), ("aa8", "8x"),
             ("aa16", "16x"), ("aa32", "32x")]
OPERAND = [(w, w.title()) for w in (
    "add atop average brightest burncolor burnlinear chromadifference color colorburn colordodge "
    "darkercolor").split()] + [("diff", "Difference"), ("hardlight", "Hard Light")]
OPERATORS = [
    operator("CHOP:lfo", "LFO CHOP", menu(
        "wavetype", ("sin", "Sine"), ("normal", "Gaussian"), ("tri", "Triangle"), ("ramp", "Ramp"),
        ("square", "Square"), ("pulse", "Pulse"))),
    operator("TOP:render", "Render TOP", menu(
        "antialias", *ANTIALIAS, default="aa4",
        former_words={"aa16mid": "aa8", "aa8mid": "aa4", "gone": "aa64"})),
    operator("TOP:comp", "Composite TOP", menu("operand", *OPERAND)),
    operator("TOP:edge", "Edge TOP", menu(
        "extend", ("hold", "Hold"), ("zero", "Zero"), ("repeat", "Repeat"), ("mirror", "Mirror"))),
    operator("CHOP:resample", "Resample CHOP", menu(
        "method", ("nointerp", "No Interpolation"), ("lin", "Linear"), ("cubic", "Cubic"))),
    operator("SOP:openvr", "OpenVR SOP", menu(
        "model", ("None", "None"), ("left", "Left Hand"), default="none")),
    operator("TOP:moviefileout", "Movie File Out TOP", menu(
        "codec", ("mjpeg", "Motion JPEG"), ("png", "PNG"), default="hapq"),
        menu("profile", ("low", "Low"), ("high", "High"), default="")),
    operator("CHOP:facetrack", "Face Track CHOP", menu(
        "landmarks", ("none", "None"), ("low", "63"), ("all", "126"))),
    # "kind" lists a word twice, as four menus of the KB do.
    operator("DAT:twice", "Twice DAT", menu(
        "kind", ("auto", "Auto"), ("fast", "Fast"), ("fast", "Faster"), default="best",
        former_words={"quick": "fast"})),
    operator("TOP:noise", "Noise TOP", menu(
        "type", ("sparse", "Sparse"), ("perlin2d", "Perlin 2D (GPU)"), ("perlin3d", "Perlin 3D (GPU)"),
        ("perlin4d", "Perlin 4D (GPU)"), ("random", "Random (GPU)")),
        menu("alpha", ("noise", "Noise"), ("input", "Input"), ("multiply", "Input * Noise"),
             ("add", "Input + Noise"))),
    operator("COMP:geo", "Geometry COMP", menu(
        "rord", *((o, f"Rotate {o.title()}") for o in ("xyz", "xzy", "yxz", "yzx", "zxy", "zyx"))),
        menu("axis", ("posx", "+X"), ("posy", "+Y"), ("negx", "-X"))),
    operator("TOP:add", "Add TOP", menu(
        "format", ("useinput", "Use Input"), ("rgba8fixed", "8-bit fixed (RGBA)"),
        ("rgba16float", "16-bit float (RGBA)"), ("mono8fixed", "8-bit fixed (Mono)"),
        ("rg8fixed", "8-bit fixed (RG)"), ("a8fixed", "8-bit fixed (A)"),
        ("rgb8fixed", "8-bit fixed (RGB)"), ("mono16fixed", "16-bit fixed (Mono)"),
        ("mono32float", "32-bit float (Mono)"))),
    operator("DAT:web", "Web DAT", menu("fetch", ("sync", "Synchronous"), ("async", "Asynchronous"))),
    # Everything the rule has nothing to say about.
    operator("TOP:quiet", "Quiet TOP",
             {"code": "device", "type": "menu", "machine_menu": True},
             menu("channel", ("near", "Near"), ("far", "Far"), keeps_any_word=True),
             {"code": "odd", "menuNames": ["a", "b"]},
             {"code": "odder", "type": "unknown", "menuNames": ["a", "b"]},
             {"code": "text", "type": "string", "menuNames": ["a", "b"], "menuLabels": ["A", "B"]},
             {"code": "size", "type": "float", "default": 1.0},
             {"code": "chanmask", "type": "menu", "default": "rgba"},
             menu("depth", ("8", "8-bit"), ("16", "16-bit"), ("-1.5", "Half")),
             menu("two", ("near", "Near")), menu("two", ("far", "Far"))),
]


def small_kb(**metadata) -> MI.MenuIndex:
    """The KB above, compared with TouchDesigner as far as its metadata goes."""
    known = {"menus_measured_on": f"099.{BUILD}", "menus_not_measured": ["Web DAT"],
             "menus_digest": MI.menus_digest(OPERATORS)}
    return MI.MenuIndex({"metadata": {**known, **metadata}, "operators": OPERATORS})


MARKED = small_kb()
UNMARKED = MI.MenuIndex({"metadata": {"td_build": f"099.{BUILD}"}, "operators": OPERATORS})


def judge(place: str, value, kb=MARKED) -> R.Verdict:
    token, _, param = place.partition(" ")
    found = kb.find(token, param)
    return R.judge(found.menu, value, measured=found.measured) if found else R.judge(None, value)


def refused(place: str, value, kb=MARKED):
    verdict = judge(place, value, kb)
    assert verdict.kind == R.REFUSE, verdict
    assert not verdict.word, "a refusal writes nothing"
    return verdict.code, verdict.candidates


def repaired(place: str, value, kb=MARKED):
    verdict = judge(place, value, kb)
    assert verdict.kind == R.REPAIR, verdict
    return verdict.why, verdict.word


def message(place: str, value, node="node1") -> str:
    token, _, param = place.partition(" ")
    found = MARKED.find(token, param)
    return R.refusal_message(R.judge(found.menu, value, found.measured), found.menu, value,
                             node=node, operator=found.operator, param=param,
                             build=MARKED.td_build)


# --- what is accepted ---------------------------------------------------------------
@pytest.mark.parametrize("place, value", [
    ("CHOP:lfo wavetype", "sin"), ("CHOP:lfo wavetype", "normal"),
    ("TOP:render antialias", "aa16"), ("COMP:geo rord", "zyx"), ("DAT:twice kind", "fast")])
def test_a_listed_word_is_accepted(place, value):
    assert judge(place, value) == R.Verdict(R.ACCEPT, R.LISTED)


@pytest.mark.parametrize("place, value", [
    ("TOP:moviefileout codec", "hapq"), ("TOP:moviefileout profile", ""), ("DAT:twice kind", "best")])
def test_the_kbs_own_default_is_accepted_though_the_list_lacks_it(place, value):
    assert judge(place, value) == R.Verdict(R.ACCEPT, R.OWN_DEFAULT)


# --- what is repaired ---------------------------------------------------------------
def test_an_old_word_becomes_the_current_one():
    assert repaired("TOP:render antialias", "aa16mid") == (R.OLD_WORD, "aa8")


def test_an_old_word_whose_current_word_is_not_on_the_list_is_no_old_word():
    """The live half gets the old words from the KB and the list from the running build."""
    assert judge("TOP:render antialias", "gone").kind == R.REFUSE


@pytest.mark.parametrize("place, value, word", [
    ("CHOP:lfo wavetype", "SIN", "sin"), ("CHOP:lfo wavetype", " Normal ", "normal"),
    # Case comes before the KB's own default, here "none".
    ("SOP:openvr model", "none", "None")])
def test_a_wrong_case_is_repaired(place, value, word):
    assert repaired(place, value) == (R.CASE, word)


@pytest.mark.parametrize("place, value, word", [
    ("CHOP:lfo wavetype", "Gaussian", "normal"), ("CHOP:lfo wavetype", " sine ", "sin"),
    ("TOP:comp operand", "Hard Light", "hardlight"), ("TOP:render antialias", "4X", "aa4"),
    # A number that is one entry's whole label is that entry.
    ("CHOP:facetrack landmarks", 126, "all"), ("CHOP:facetrack landmarks", "126", "all"),
    ("CHOP:facetrack landmarks", 126.0, "all")])
def test_a_whole_label_leads_to_its_word(place, value, word):
    assert repaired(place, value) == (R.LABEL, word)


@pytest.mark.parametrize("value", [2, 2.0, "2", " 2 ", "02"])
def test_a_number_no_entry_carries_is_the_position(value):
    assert repaired("CHOP:lfo wavetype", value) == (R.POSITION, "tri")


def test_a_number_the_entry_at_that_position_carries_too_is_the_position():
    """Two entries carry a 2, and the entry at position 2 is one of them."""
    kb = MI.MenuIndex({"operators": [operator("TOP:x", "X TOP", menu(
        "level", ("off", "Off"), ("l1", "Level 1"), ("l2", "Level 2"), ("b2", "Band 2")))]})
    assert R.judge(kb.find("TOP:x", "level").menu, 2) == R.Verdict(R.REPAIR, R.POSITION, "l2")


@pytest.mark.parametrize("place, value, word", [
    ("TOP:comp operand", "hard_light", "hardlight"), ("TOP:comp operand", "Hard-Light", "hardlight"),
    ("TOP:noise type", "Perlin 2D", "perlin2d"), ("TOP:noise type", "perlin_2d_gpu", "perlin2d"),
    ("CHOP:resample method", "no interpolation!", "nointerp")])
def test_the_same_letters_and_digits_are_the_same_word(place, value, word):
    assert repaired(place, value) == (R.LETTERS, word)


def test_touchdesigners_own_stray_spaces_do_no_harm():
    """Boolean SOP lists a word that ends in a tab, Function TOP labels that start with spaces."""
    odd = {"type": "menu", "menuNames": ["union", "aedge\t"], "menuLabels": ["Union", "    A Edge"]}
    assert R.judge(odd, "aedge\t").kind == R.ACCEPT
    for value in ("aedge", "A Edge", "a_edge"):
        verdict = R.judge(odd, value)
        assert verdict.word == "aedge\t" and R.to_paste(verdict, "op") == '"op": "aedge\\t"'
    text = R.refusal_message(R.judge(odd, "zz"), odd, "zz", node="n", operator="N SOP", param="op",
                             build=BUILD)
    assert "Its words: union (Union), aedge\t (A Edge). Only" in text


def test_letters_of_any_alphabet_count_as_letters():
    """Live, a component's own menu may be written in any language."""
    own = {"type": "menu", "menuNames": ["gr", "kl"], "menuLabels": ["Größe A", "Größe B"]}
    assert R.judge(own, "größe_b").word == "kl"
    assert R.judge(own, "grö").kind == R.REFUSE, "ö is a letter, so this is not 'gr'"


# --- what is refused ----------------------------------------------------------------
@pytest.mark.parametrize("value", [4, 4.0, "4"])
def test_a_number_another_entry_carries_is_refused_and_both_are_named(value):
    """Render TOP antialias 4: position 4 is aa16, and an entry aa4 exists."""
    verdict = judge("TOP:render antialias", value)
    assert verdict == R.Verdict(R.REFUSE, R.OTHER_ENTRY, "", NUMBER, ("aa16", "aa4"))


def test_the_position_comes_first_then_three_entries_that_carry_the_number():
    assert refused("TOP:add format", 8) == (
        NUMBER, ("mono32float", "rgba8fixed", "mono8fixed", "rg8fixed"))


@pytest.mark.parametrize("value, candidates", [
    (16, ("aa16",)), ("32", ("aa32",)), (99, ()), (-1, ()), (6, ()), (10 ** 30, ()), (1e300, ())])
def test_a_number_outside_the_list_is_refused_and_names_the_one_entry_that_carries_it(
        value, candidates):
    verdict = judge("TOP:render antialias", value)
    assert verdict == R.Verdict(R.REFUSE, R.OUTSIDE, "", NUMBER, candidates)


def test_a_number_outside_the_list_that_several_entries_carry_names_none():
    assert refused("TOP:add format", 16) == (NUMBER, ())


@pytest.mark.parametrize("value", [1.5, math.nan, math.inf, -math.inf])
def test_a_number_that_is_not_whole_is_refused(value):
    assert judge("CHOP:lfo wavetype", value) == R.Verdict(R.REFUSE, R.FRACTION, "", NUMBER)


def test_a_text_of_more_digits_than_python_reads_is_refused_not_raised():
    assert refused("CHOP:lfo wavetype", "9" * 5000) == (NUMBER, ())


@pytest.mark.parametrize("value, code", [
    ("FAST", WORD), ("Auto", WORD), ("quick", WORD), ("wobble", WORD), (0, NUMBER), ("1", NUMBER)])
def test_a_menu_that_lists_a_word_twice_repairs_nothing(value, code):
    """Not a case, a label, an old word or a position."""
    assert judge("DAT:twice kind", value) == R.Verdict(R.REFUSE, R.TWICE, "", code)


@pytest.mark.parametrize("place, value, why, candidates", [
    ("TOP:edge extend", "mirrorslope", R.STARTS, ("mirror",)),
    ("TOP:edge extend", "rep", R.STARTS, ("repeat",)),
    ("TOP:noise type", "perlin", R.STARTS, ("perlin2d", "perlin3d", "perlin4d")),
    ("TOP:noise alpha", "input_noise", R.STARTS, ("input",)),     # two labels are "inputnoise"
    ("CHOP:resample method", "interp", R.CLOSEST, ("nointerp",)),
    ("CHOP:lfo wavetype", "sqare", R.CLOSEST, ("square",)),
    ("TOP:edge extend", "re", R.NO_WORD, ()),                     # too short for a start
    ("CHOP:lfo wavetype", "wobble", R.NO_WORD, ()),
    ("CHOP:lfo wavetype", "", R.NO_WORD, ()),
    ("CHOP:lfo wavetype", "?!", R.NO_WORD, ())])
def test_any_other_text_is_refused_and_a_likely_word_is_named_not_written(
        place, value, why, candidates):
    assert judge(place, value) == R.Verdict(R.REFUSE, why, "", WORD, candidates)


def test_the_closest_words_are_at_most_two():
    assert refused("TOP:add format", "gb8fixed")[1] == ("rgb8fixed", "rgba8fixed")


@pytest.mark.parametrize("place, value", [("COMP:geo rord", "xxz"), ("COMP:geo axis", "nosx")])
def test_an_axis_or_order_menu_names_no_closest_word(place, value):
    assert refused(place, value) == (WORD, ())


def test_an_axis_menu_still_names_a_word_that_starts_alike():
    assert refused("COMP:geo axis", "posxy") == (WORD, ("posx",))


@pytest.mark.parametrize("words, labels, value, verdict", [
    (("off", "2"), ("Off", "Two"), 2, R.Verdict(R.ACCEPT, R.LISTED)),           # 2 is a word here
    (("plus", "minus"), ("+", "-x"), "?!", R.Verdict(R.REFUSE, R.NO_WORD, "", WORD)),
    (("in", "out"), ("In", "Out"), "inwards", R.Verdict(R.REFUSE, R.NO_WORD, "", WORD)),
    (("x", "square"), ("X", "Square"), "sqare", R.Verdict(R.REFUSE, R.CLOSEST, "", WORD, ("square",)))],
    ids=["a number that is a word", "a label without letters", "a word too short for a start",
         "one axis word makes no axis menu"])
def test_the_edges_of_the_steps(words, labels, value, verdict):
    assert R.judge({"type": "menu", "menuNames": words, "menuLabels": labels}, value) == verdict


# --- a list that was not compared with TouchDesigner --------------------------------
CHANGED = small_kb(menus_digest="0" * 64)


@pytest.mark.parametrize("kb", [UNMARKED, CHANGED], ids=["no mark", "another digest"])
def test_on_a_list_that_is_not_measured_nothing_is_refused(kb):
    for place, value in [
            ("TOP:render antialias", 4), ("TOP:render antialias", 99), ("CHOP:lfo wavetype", 2),
            ("CHOP:lfo wavetype", "2"), ("CHOP:lfo wavetype", 1.5), ("CHOP:lfo wavetype", "wobble"),
            ("TOP:edge extend", "mirrorslope"), ("DAT:twice kind", "FAST"), ("DAT:twice kind", 1)]:
        assert judge(place, value, kb) == R.Verdict(R.NOTHING, R.NOT_MEASURED), (place, value)


@pytest.mark.parametrize("kb", [UNMARKED, CHANGED], ids=["no mark", "another digest"])
def test_on_a_list_that_is_not_measured_the_certain_repairs_are_made(kb):
    assert judge("CHOP:lfo wavetype", "sin", kb).kind == R.ACCEPT
    assert judge("TOP:moviefileout codec", "hapq", kb).kind == R.ACCEPT
    assert judge("DAT:twice kind", "best", kb).kind == R.ACCEPT
    assert repaired("TOP:render antialias", "aa16mid", kb) == (R.OLD_WORD, "aa8")
    assert repaired("CHOP:lfo wavetype", "SIN", kb) == (R.CASE, "sin")
    assert repaired("CHOP:lfo wavetype", "Sine", kb) == (R.LABEL, "sin")
    assert repaired("CHOP:facetrack landmarks", 126, kb) == (R.LABEL, "all")
    assert repaired("TOP:comp operand", "hard_light", kb) == (R.LETTERS, "hardlight")


def test_an_operator_the_comparison_left_out_is_not_measured():
    assert judge("DAT:web fetch", "wobble") == R.Verdict(R.NOTHING, R.NOT_MEASURED)
    assert repaired("DAT:web fetch", "Synchronous") == (R.LABEL, "sync")


# --- what the rule has nothing to say about -----------------------------------------
@pytest.mark.parametrize("place, why", [
    ("TOP:quiet device", R.MACHINE), ("TOP:quiet channel", R.ANY_WORD), ("TOP:quiet odd", R.UNTYPED),
    ("TOP:quiet odder", R.UNTYPED), ("TOP:quiet text", R.NO_MENU), ("TOP:quiet size", R.NO_MENU),
    ("TOP:quiet chanmask", R.NO_LIST), ("TOP:quiet depth", R.NUMBERS), ("TOP:quiet two", R.DISAGREE),
    ("TOP:quiet nosuch", R.UNKNOWN), ("TOP:nosuch operand", R.UNKNOWN), (" operand", R.UNKNOWN)])
@pytest.mark.parametrize("value", ["a", "near", "zz_no_word", 0, 99, 1.5, "8"])
def test_nothing_is_said_where_nothing_is_known(place, why, value):
    assert judge(place, value) == R.Verdict(R.NOTHING, why)


@pytest.mark.parametrize("value", [
    True, False, None, ["sin"], ("sin",), {"raw": "wobble"}, {"expr": "me.time.frame"}, b"sin"])
def test_nothing_is_said_about_a_value_that_is_no_text_and_no_number(value):
    """Which values reach the rule at all is the value reading's business; it hands on a
    plain text or number, and the rule says nothing about anything else."""
    assert judge("CHOP:lfo wavetype", value) == R.Verdict(R.NOTHING, R.NO_VALUE)


def test_a_list_from_touchdesigner_itself_needs_no_kb():
    """What the live half hands over: the operator's own words and labels."""
    live = {"type": "menu", "menuNames": ("sin", "normal"), "menuLabels": ("Sine", "Gaussian")}
    assert R.judge(live, "Gaussian").word == "normal"
    assert R.judge(live, "wobble").kind == R.REFUSE
    assert R.judge({"type": "menu", "menuNames": ("sin", "normal")}, "Gaussian").kind == R.REFUSE


# --- the rollback -------------------------------------------------------------------
@pytest.mark.parametrize("constant, turned, kept", [
    ("REFUSE_NUMBER", 4, "wobble"), ("REFUSE_WORD", "wobble", 4)])
def test_one_constant_turns_the_refusals_of_one_code_into_warnings(
        monkeypatch, constant, turned, kept):
    before = judge("TOP:render antialias", turned)
    monkeypatch.setattr(R, constant, False)
    assert judge("TOP:render antialias", turned) == before._replace(kind=R.WARN)
    assert judge("TOP:render antialias", kept).kind == R.REFUSE
    assert repaired("TOP:render antialias", "4x") == (R.LABEL, "aa4")


def test_the_named_values():
    assert (R.RULE_VERSION, R.REFUSE_NUMBER, R.REFUSE_WORD) == (1, True, True)
    assert (R.CLOSE_CUTOFF, R.MIN_START, R.MAX_WORDS, R.MAX_CANDIDATES) == (0.7, 3, 12, 4)
    assert (R.NUMBER_CODE, R.WORD_CODE) == (NUMBER, WORD)


# --- the sentences (4.9) ------------------------------------------------------------
WAY_OUT = (" Only if TouchDesigner really takes this value here, for example on another build "
           "or in a list a device fills: ")


def test_the_message_for_a_word_the_menu_lacks():
    assert message("CHOP:lfo wavetype", "wobble", "lfo1") == (
        "lfo1 (LFO CHOP): 'wavetype' has no word 'wobble' in TouchDesigner 2025.33550. "
        "Its words: sin (Sine), normal (Gaussian), tri (Triangle), ramp (Ramp), square (Square), "
        "pulse (Pulse). Only if TouchDesigner really takes this value here, for example on "
        "another build or in a list a device fills: {\"raw\": \"wobble\"}.")


def test_the_message_for_a_number_that_means_two_entries():
    assert message("TOP:render antialias", 4, "render1") == (
        "render1 (Render TOP): 'antialias' is a menu and takes one of its words, not the number 4. "
        "Position 4 of this menu is aa16 (16x), and aa4 (4x) carries the number 4; write the word "
        "you mean. Its words in TouchDesigner 2025.33550: aa1 (1x (Off)), aa2 (2x), aa4 (4x), "
        "aa8 (8x), aa16 (16x), aa32 (32x). Only if TouchDesigner really takes this value here, for "
        "example on another build or in a list a device fills: {\"raw\": 4}.")


@pytest.mark.parametrize("place, value, hint", [
    ("TOP:edge extend", "mirrorslope",
     ' Likely meant: mirror (Mirror); if so, write "extend": "mirror". Its words: '),
    ("TOP:noise type", "perlin",
     " Likely one of: perlin2d (Perlin 2D (GPU)), perlin3d (Perlin 3D (GPU)), "
     "perlin4d (Perlin 4D (GPU)). Its words: "),
    ("COMP:geo rord", "xxz", " This menu's words differ only in the order of their letters, so no "
                             "closest word is named. Its words: "),
    ("COMP:geo axis", "posxy",
     ' Likely meant: posx (+X); if so, write "axis": "posx". Its words: '),
    ("DAT:twice kind", "FAST", " Its words: ")])
def test_the_message_leads_with_the_likely_word(place, value, hint):
    assert f"has no word {value!r} in TouchDesigner {BUILD}.{hint}" in message(place, value)


@pytest.mark.parametrize("place, value, why", [
    ("CHOP:lfo wavetype", 99, "not the number 99. The menu has 6 words, positions 0 to 5. Its words"),
    ("TOP:render antialias", "16", "not the number 16. The menu has 6 words, positions 0 to 5. "
                                   "aa16 (16x) carries the number 16. Its words"),
    ("DAT:twice kind", 1, "not the number 1. This menu lists a word twice, so a position names no "
                          "single word. Its words"),
    ("CHOP:lfo wavetype", 1.5, "not the number 1.5. It is not a whole number. Its words"),
    ("TOP:add format", 8,
     "Position 8 of this menu is mono32float (32-bit float (Mono)), and rgba8fixed (8-bit fixed "
     "(RGBA)), mono8fixed (8-bit fixed (Mono)), rg8fixed (8-bit fixed (RG)) and 2 more carry the "
     "number 8; write the word you mean. Its words")])
def test_the_message_says_why_a_number_is_refused(place, value, why):
    assert why in message(place, value)


def test_two_entries_that_carry_the_number_are_joined_by_and():
    two = {"type": "menu", "menuNames": ["a", "b", "c", "d2", "e2"]}
    assert ("and d2 and e2 carry the number 2; write the word you mean." in R.refusal_message(
        R.judge(two, 2), two, 2, node="n", operator="N TOP", param="p", build=BUILD))


@pytest.mark.parametrize("build, shown", [
    ("099.2025.33550", "2025.33550"), ("2025.33550", "2025.33550"), ("2026.10000.1 beta", "2026.10000.1 beta")])
def test_the_build_is_printed_as_people_know_it(build, shown):
    """The KB writes 099.2025.33550, a running TouchDesigner says 2025.33550."""
    menu_ = {"type": "menu", "menuNames": ["on", "off"]}
    for value in ("zz", 7):
        text = R.refusal_message(R.judge(menu_, value), menu_, value, node="n", operator="N TOP",
                                 param="p", build=build)
        assert f"in TouchDesigner {shown}{'.' if value == 'zz' else ':'} " in text


def test_at_most_twelve_words_are_printed_and_the_call_for_the_rest():
    text = message("TOP:comp operand", "wobble")
    listed = text.split("Its words: ")[1].split(WAY_OUT)[0]
    assert listed.count("), ") == 11 and "colordodge (Colordodge)" in listed
    assert listed.endswith(
        'diff (Difference) (12 of 13; all of them: '
        'get_parameter_detail(operator="Composite TOP", parameter="operand")).')
    assert "of 13" in text and "hardlight" not in text
    twelve = {"type": "menu", "menuNames": [f"w{chr(97 + i)}" for i in range(12)]}
    assert "get_parameter_detail" not in R.refusal_message(
        R.judge(twelve, "zz"), twelve, "zz", node="n", operator="N TOP", param="p", build=BUILD)


def test_at_most_four_likely_words_are_named():
    many = {"type": "menu", "menuNames": [f"blend{c}" for c in "abcdef"]}
    verdict = R.judge(many, "blend")
    assert len(verdict.candidates) == 6, "the verdict has them all"
    assert "Likely one of: blenda, blendb, blendc, blendd and 2 more. Its words" in R.refusal_message(
        verdict, many, "blend", node="n", operator="N TOP", param="p", build=BUILD)


@pytest.mark.parametrize("place, value, raw", [
    ("CHOP:lfo wavetype", "wobble", '{"raw": "wobble"}'), ("CHOP:lfo wavetype", 99, '{"raw": 99}'),
    ("CHOP:lfo wavetype", "99", '{"raw": "99"}'), ("CHOP:lfo wavetype", 1.5, '{"raw": 1.5}'),
    ("CHOP:lfo wavetype", 'say "ü"', '{"raw": "say \\"ü\\""}'), ("DAT:twice kind", 0, '{"raw": 0}'),
    ("COMP:geo rord", "xxz", '{"raw": "xxz"}'), ("TOP:comp operand", "wobble", '{"raw": "wobble"}'),
    ("TOP:edge extend", "mirrorslope", '{"raw": "mirrorslope"}')])
def test_every_refusal_ends_with_the_way_out_and_names_the_build(place, value, raw):
    text = message(place, value)
    assert text.endswith(WAY_OUT + raw + ".")
    assert text.count(f"TouchDesigner {BUILD}") == 1


@pytest.mark.parametrize("place, value, line", [
    ("CHOP:lfo wavetype", "Sine", "lfo1: wavetype value 'Sine' written as 'sin' (the label of that word)"),
    ("CHOP:lfo wavetype", 0,
     "lfo1: wavetype value 0 written as 'sin' (position 0 of the menu; write the word)"),
    ("CHOP:lfo wavetype", " 2 ",
     "lfo1: wavetype value ' 2 ' written as 'tri' (position 2 of the menu; write the word)"),
    ("CHOP:lfo wavetype", "SIN", "lfo1: wavetype value 'SIN' written as 'sin' (case)"),
    ("TOP:render antialias", "aa8mid",
     "lfo1: antialias value 'aa8mid' written as 'aa4' (an old word of this menu)"),
    ("TOP:comp operand", "hard_light",
     "lfo1: operand value 'hard_light' written as 'hardlight' (the same letters and digits)")])
def test_the_line_for_a_repair_says_what_was_written_and_why(place, value, line):
    assert R.repair_line(judge(place, value), value, node="lfo1", param=place.split()[1]) == line


@pytest.mark.parametrize("place, value, piece", [
    ("TOP:edge extend", "mirrorslope", '"extend": "mirror"'), ("TOP:render antialias", 16, '"antialias": "aa16"'),
    ("CHOP:lfo wavetype", "Sine", '"wavetype": "sin"'), ("TOP:render antialias", 4, ""),
    ("TOP:noise type", "perlin", ""), ("CHOP:lfo wavetype", "wobble", ""), ("CHOP:lfo wavetype", "sin", "")])
def test_the_piece_to_paste_is_there_when_one_word_is_meant(place, value, piece):
    assert R.to_paste(judge(place, value), place.split()[1]) == piece


def test_a_refused_build_says_how_much_was_checked():
    assert R.share_checked(3, 14) == (
        "Checked 3 of the 14 parameters this design sets; the others are not menus with a known "
        "word list. Nothing was written.")


# --- the file itself ----------------------------------------------------------------
def test_the_rule_imports_nothing_but_the_standard_library():
    """The webserver component holds a copy of the file and has no engine beside it."""
    source = Path(R.__file__).read_text(encoding="utf-8")
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            assert not node.level, "a relative import"
            names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
    assert names <= set(sys.stdlib_module_names), names
    assert "__import__" not in source and "importlib" not in names


def test_the_file_works_on_its_own_and_unregistered():
    """TouchDesigner compiles a module from text; it need not be in sys.modules."""
    spec = importlib.util.spec_from_file_location("a_copy_of_the_rule", R.__file__)
    copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copy)
    assert copy.judge(MARKED.find("CHOP:lfo", "wavetype").menu, "Sine").word == "sin"


# --- the installed KB (acceptance A1 and A2) ----------------------------------------
@pytest.fixture(scope="module")
def installed():
    index = MI.installed()
    assert index.td_build or not any(f.measured for f in index.records())
    return index


@pytest.mark.requires_kb
def test_the_rule_refuses_none_of_the_kbs_own_defaults(installed):
    """A1, over every record of the file, judged as if every list were measured."""
    from paths import KB_OPERATORS
    kb, seen, wrong = json.loads(KB_OPERATORS.read_text(encoding="utf-8")), collections.Counter(), []
    for entry in kb["operators"]:
        for p in entry["parameters"]:
            if p.get("default") is not None:
                found = installed.find(MI.entry_key(entry), p["code"])
                verdict = R.judge(found.menu, p["default"], measured=True)
                seen[verdict.kind, verdict.why] += 1
                wrong += [(entry["name"], p["code"])] * (verdict.kind == R.REFUSE)
    print("own defaults:", dict(seen))
    assert seen[R.ACCEPT, R.LISTED] and not wrong, wrong[:20]


@pytest.mark.requires_kb
def test_every_word_label_and_old_word_of_the_kb_leads_to_its_own_word(installed):
    """A2, as if every list were measured. A failure names operators and parameters only."""
    seen, wrong = collections.Counter(), []
    for f in installed.records():
        if R.why_silent(f.menu):
            continue
        words, labels = f.menu["menuNames"], f.menu.get("menuLabels") or ()
        twice = len(set(words)) < len(words)
        asked = [("word", w, w) for w in words] + [("label", l, w) for w, l in zip(words, labels)]
        asked += [("old word", old, new) for old, new in f.menu.get("former_words", {}).items()]
        for what, value, word in asked:
            verdict = R.judge(f.menu, value, measured=True)
            seen[what, verdict.kind, "twice" if twice else ""] += 1
            if verdict.kind == R.ACCEPT:
                right = value == word or twice
            elif twice:
                right = verdict.kind == R.REFUSE and what != "word"
            else:
                right = verdict.kind == R.REPAIR and verdict.word == word and what != "word"
            if not right:
                wrong.append((f.operator, f.param, what))
    print("words, labels, old words:", dict(seen))
    assert seen["word", R.ACCEPT, ""] and not wrong, wrong[:20]
