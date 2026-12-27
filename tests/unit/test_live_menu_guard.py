"""The webserver component judges a menu value before it writes it (ticket 108; the
menu-value specification, section 5).

``update_td_node_parameters`` and ``create_td_node`` with ``parameters`` write through
``_write_properties``. Since MCP API 1.17.0 a plain value for a menu with a fixed list goes
through the component's copy of the rule first, against TouchDesigner's own list at that
moment: a listed word is written, a value whose word is certain is written as that word, and
anything else is NOT written and named with the menu's words.

HERMETIC: stand-ins for TouchDesigner. ``_Par`` treats a value the way TouchDesigner
2025.33550 does when a script sets it (ticket 93: a listed word is kept, a recorded old word
is converted, a whole number inside the list is the entry at that position, anything else
becomes the FIRST entry), so a test that sees no write proves the refusal and not the menu.
No list here is one a machine fills.
"""
from __future__ import annotations

import enum
import importlib.util
import os
import sys
import types

import pytest
from live_fakes import load_webserver_module, neighbours_of_the_handlers

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_SERVICES = os.path.join(_MODULES, "mcp", "services")
_CONTROLLERS = os.path.join(_MODULES, "mcp", "controllers")

api = load_webserver_module(os.path.join(_SERVICES, "api_service.py"), "api_service_menu_guard")
rule = getattr(api, "menu_rule", None)     # None until the component has its copy

WAY_OUT = (" Only if TouchDesigner really takes this value here, for example on another build "
           "or in a list a device fills: ")


class _Mode(enum.Enum):
    CONSTANT = 0
    EXPRESSION = 1
    BIND = 2
    EXPORT = 3


class _Par:
    """One parameter, as TouchDesigner 2025.33550 treats a value set by script."""

    def __init__(self, name, words=None, labels=None, style="Menu", val=None, default=None,
                 keeps_any_word=False, converts=None):
        self.name, self.style = name, style
        self.menuNames = list(words) if words is not None else None
        if labels is None and words:
            labels = [w.title() for w in words]
        self.menuLabels = list(labels) if labels is not None else None
        self._val = val if val is not None else (words[0] if words else "")
        self.default = self._val if default is None else default
        self.mode, self.expr = _Mode.CONSTANT, ""
        self._keeps, self._converts = keeps_any_word, dict(converts or {})
        self.writes = []            # every value handed to ``val``, in order
        self.follows = None         # called after each write (a list that follows this one)

    @property
    def isMenu(self):
        return self.style in ("Menu", "StrMenu")

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, value):
        self.writes.append(value)
        if self.style != "Menu" or self._keeps or not self.menuNames:
            self._val = value
        else:
            text = str(value)
            if text in self.menuNames:
                self._val = text
            elif text in self._converts:
                self._val = self._converts[text]
            elif text.isdecimal() and int(text) < len(self.menuNames):
                self._val = self.menuNames[int(text)]
            else:
                self._val = self.menuNames[0]
        if self.follows:
            self.follows(self._val)


class _Node:
    valid = True
    nodeX = nodeY = 0

    def __init__(self, label, family, name, **pars):
        self.label, self.family = label, family
        self.OPType = label.lower().replace(" ", "") + family
        self.name, self.path = name, f"/project1/{name}"
        self.par = types.SimpleNamespace(**pars)
        self.docked = []


WAVES = ["sin", "normal", "tri", "ramp", "square", "pulse"]
WAVE_LABELS = ["Sine", "Gaussian", "Triangle", "Ramp", "Square", "Pulse"]
ANTIALIAS = ["aa1", "aa2", "aa4", "aa8", "aa16", "aa32"]
ANTIALIAS_LABELS = ["1x (Off)", "2x", "4x", "8x", "16x", "32x"]


def lfo(**more):
    return _Node("LFO", "CHOP", "lfo1",
                 wavetype=_Par("wavetype", WAVES, WAVE_LABELS),
                 amp=_Par("amp", style="Float", val=1.0), **more)


def render(**more):
    return _Node("Render", "TOP", "render1",
                 antialias=_Par("antialias", ANTIALIAS, ANTIALIAS_LABELS, val="aa4",
                                converts={"aa16mid": "aa8"}), **more)


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setattr(api.td, "app", types.SimpleNamespace(version="2025", build="33550"))
    monkeypatch.setattr(api, "_bridge_refusal", lambda *a, **k: None)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    service = api.TouchDesignerApiService()
    monkeypatch.setattr(service, "_ensure_restore_point_tracked", lambda: None)
    return service


def update(svc, monkeypatch, node, properties, **more):
    monkeypatch.setattr(api.td, "op", lambda path: node)
    return svc.update_node(node.path, properties, **more)


# --- refused ------------------------------------------------------------------------
def test_a_word_the_menu_does_not_have_is_not_written_and_the_reason_names_its_words(
        svc, monkeypatch):
    node = _Node("Level", "TOP", "level1",
                 clamp=_Par("clamp", ["none", "low", "high", "both"],
                            ["None", "Low", "High", "Low and High"]),
                 opacity=_Par("opacity", style="Float", val=1.0))
    d = update(svc, monkeypatch, node, {"clamp": "cpr", "opacity": 0.5})["data"]
    assert node.par.clamp.writes == [] and node.par.clamp.val == "none"
    assert d["updated"] == ["opacity"] and node.par.opacity.val == 0.5
    assert d["failed"] == [{"name": "clamp", "reason": (
        "level1 (Level TOP): 'clamp' has no word 'cpr' in TouchDesigner 2025.33550. Its words: "
        "none (None), low (Low), high (High), both (Low and High)." + WAY_OUT
        + '{"raw": "cpr"}.')}]
    assert d["menuChecked"] == 0 and d["menuRepaired"] == {}
    assert d["readBackChecked"] == 1 and d["readBackDiffers"] == {}


def test_a_refusal_names_the_likely_word_and_writes_none(svc, monkeypatch):
    node = lfo()
    r = update(svc, monkeypatch, node, {"wavetype": "squar"})
    assert r["success"] is False and node.par.wavetype.writes == []
    assert 'Likely meant: square (Square); if so, write "wavetype": "square".' in r["error"]
    assert r["failed"][0]["name"] == "wavetype"


def test_a_number_another_entry_carries_is_refused(svc, monkeypatch):
    node = render()
    r = update(svc, monkeypatch, node, {"antialias": 4})
    assert r["success"] is False and node.par.antialias.writes == []
    assert ("'antialias' is a menu and takes one of its words, not the number 4. Position 4 of "
            "this menu is aa16 (16x), and aa4 (4x) carries the number 4; write the word you "
            "mean. Its words in TouchDesigner 2025.33550: aa1 (1x (Off))") in r["error"]


def test_an_old_word_is_refused_without_the_hints_and_not_rewritten(svc, monkeypatch):
    node = render()
    r = update(svc, monkeypatch, node, {"antialias": "aa16mid"})
    assert r["success"] is False
    assert node.par.antialias.writes == [] and node.par.antialias.val == "aa4"
    assert "has no word 'aa16mid'" in r["error"]


# --- written ------------------------------------------------------------------------
def test_a_listed_word_is_written_and_counted(svc, monkeypatch):
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": "tri", "amp": 2})["data"]
    assert node.par.wavetype.writes == ["tri"] and node.par.amp.val == 2
    assert d["updated"] == ["wavetype", "amp"] and d["failed"] == []
    assert d["menuRule"] == rule.RULE_VERSION
    assert d["menuChecked"] == 1 and d["menuRepaired"] == {}
    assert d["readBackDiffers"] == {}


@pytest.mark.parametrize("asked, written, by", [
    ("Gaussian", "normal", "the label of that word"),
    ("SQUARE", "square", "case"),
    ("s q u a r e", "square", "the same letters and digits"),
    (2, "tri", "position 2 of the menu; write the word"),
    ("2", "tri", "position 2 of the menu; write the word"),
])
def test_a_value_whose_word_is_certain_is_written_as_that_word(svc, monkeypatch, asked,
                                                               written, by):
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": asked})["data"]
    assert node.par.wavetype.writes == [written]
    assert d["updated"] == ["wavetype"] and d["menuChecked"] == 1
    assert d["menuRepaired"] == {"wavetype": {"asked": asked, "written": written, "by": by}}
    # The read-back compares with the word written, not with the value asked.
    assert d["readBackChecked"] == 1 and d["readBackDiffers"] == {}


def test_an_old_word_with_the_hints_is_written_as_the_current_word(svc, monkeypatch):
    node = render()
    hints = {"rendertop": {"old": {"antialias": {"aa16mid": "aa8"}}}}
    d = update(svc, monkeypatch, node, {"antialias": "aa16mid"}, menu_hints=hints)["data"]
    assert node.par.antialias.writes == ["aa8"]
    assert d["menuRepaired"] == {"antialias": {"asked": "aa16mid", "written": "aa8",
                                               "by": "an old word of this menu"}}


def test_an_old_word_is_not_repaired_to_a_word_this_touchdesigner_does_not_list(
        svc, monkeypatch):
    node = render()
    hints = {"rendertop": {"old": {"antialias": {"aa16mid": "aa64"}}}}
    r = update(svc, monkeypatch, node, {"antialias": "aa16mid"}, menu_hints=hints)
    assert r["success"] is False and node.par.antialias.writes == []


def test_the_hints_of_another_operator_change_nothing(svc, monkeypatch):
    node = render()
    hints = {"renderpasstop": {"old": {"antialias": {"aa16mid": "aa8"}}, "any": ["antialias"]}}
    r = update(svc, monkeypatch, node, {"antialias": "aa16mid"}, menu_hints=hints)
    assert r["success"] is False and node.par.antialias.writes == []


# Ticket 135, from ticket 108's live try 11 (2025.33550). Two menus have a default of
# their own that their own list lacks: the Remap TOP's ``interp`` ("zero") and the GLSL
# TOP's ``glslversion``. The rule accepts a menu's own default (owner's ruling, ticket
# 07 question 6: it is never refused). TouchDesigner then holds what a new operator of
# that type holds, which is another word and not the menu's first entry. So the value
# is written, it counts as checked, nothing counts as repaired, and the read back
# names the word TouchDesigner holds.
def _remap():
    return _Node("Remap", "TOP", "remap1",
                 interp=_Par("interp", ["nearest", "linear", "mipmap"], val="mipmap",
                             default="zero", converts={"zero": "linear"}))


def test_a_menu_s_own_default_its_list_lacks_is_written_and_the_read_back_says_what_is_held(
        svc, monkeypatch):
    node = _remap()
    d = update(svc, monkeypatch, node, {"interp": "zero"})["data"]
    assert node.par.interp.writes == ["zero"], "the menu's own default was not written as asked"
    assert d["updated"] == ["interp"] and d["failed"] == []
    assert d["menuChecked"] == 1 and d["menuRepaired"] == {}
    assert d["readBackChecked"] == 1 and d["readBackDiffers"] == {"interp": "linear"}


def test_the_same_word_on_a_menu_whose_default_is_another_is_refused(svc, monkeypatch):
    """It is the default that is accepted, not the word."""
    node = _remap()
    node.par.interp.default = "linear"
    r = update(svc, monkeypatch, node, {"interp": "zero"})
    assert r["success"] is False and node.par.interp.writes == []


def test_a_script_gets_the_same_answer_for_a_menu_s_own_default(svc, monkeypatch):
    node = _remap()
    assert api.set_menu(node, "interp", "zero") == "zero"
    assert node.par.interp.writes == ["zero"] and node.par.interp.val == "linear"


# Ticket 159, measured on 2025.33550: a component's own custom menu keeps no word its list
# lacks. Set by script, nothing is raised and the next call reads the first entry, for a
# list typed in and for one that comes from a table. So it is judged like any other menu.
@pytest.mark.parametrize("words, before", [
    (["one", "two", "three"], "two"), (["red", "green", "blue"], "green")])
def test_a_component_s_own_custom_menu_is_judged_like_any_other(svc, monkeypatch, words, before):
    par = _Par("Fixedmenu", words, val=before, default=words[0])
    par.isCustom = True
    node = _Node("Base", "COMP", "custom1", Fixedmenu=par)
    r = update(svc, monkeypatch, node, {"Fixedmenu": "zz_other_word"})
    assert r["success"] is False and par.writes == [] and par.val == before
    assert "'Fixedmenu' has no word 'zz_other_word'" in r["error"] and words[1] in r["error"]
    assert update(svc, monkeypatch, node, {"Fixedmenu": words[2]})["data"]["menuChecked"] == 1
    assert par.val == words[2]


# --- written as today: nothing is judged ---------------------------------------------
def _as_today(svc, monkeypatch, node, name, value, **more):
    d = update(svc, monkeypatch, node, {name: value}, **more)["data"]
    assert getattr(node.par, name).writes == [value]
    assert d["updated"] == [name] and d["failed"] == []
    assert d["menuChecked"] == 0 and d["menuRepaired"] == {}
    return d


def test_a_text_menu_takes_any_text(svc, monkeypatch):
    node = _Node("Info", "CHOP", "info1",
                 scope=_Par("scope", ["cook", "cpu"], style="StrMenu"))
    _as_today(svc, monkeypatch, node, "scope", "anything at all")


@pytest.mark.parametrize("words", [None, []])
def test_a_menu_without_entries_is_written_as_today(svc, monkeypatch, words):
    node = _Node("Level", "TOP", "level1", chanmask=_Par("chanmask", words, val=15))
    _as_today(svc, monkeypatch, node, "chanmask", "zz")


def test_a_menu_with_no_list_at_all_is_written_as_today_by_each_way_in(svc, monkeypatch):
    """Ticket 135, from ticket 108's live try 12 (2025.33550): one parameter of the
    Movie File Out TOP has the style ``Menu`` and no list at all (``menuNames`` and
    ``menuLabels`` are None, not empty). There is nothing to judge a value by: the
    update tool, the create tool's parameters and the script helper write it as
    before MCP API 1.17.0."""
    def movie_out():
        par = _Par("stylemenu", None, None, val="held")
        assert par.menuNames is None and par.menuLabels is None and par.style == "Menu"
        return _Node("Movie File Out", "TOP", "moviefileout1", stylemenu=par)

    node = movie_out()
    d = _as_today(svc, monkeypatch, node, "stylemenu", "anyword")
    assert node.par.stylemenu.val == "anyword" and d["readBackDiffers"] == {}
    node = movie_out()
    assert api.set_menu(node, "stylemenu", "anyword") == "anyword"
    assert node.par.stylemenu.writes == ["anyword"]
    node = movie_out()
    monkeypatch.setattr(api.td, "op", lambda path: _Parent(node))
    monkeypatch.setattr(api, "_child_named", lambda parent, name: None)
    report = svc.create_node("/project1", "moviefileoutTOP", "moviefileout1",
                             parameters={"stylemenu": "anyword"})["data"]["parameters"]
    assert node.par.stylemenu.writes == ["anyword"]
    assert report["set"] == ["stylemenu"] and report["failed"] == []
    assert report["menuChecked"] == 0 and report["menuRepaired"] == {}


def test_a_menu_of_numbers_is_written_as_today(svc, monkeypatch):
    node = _Node("Audio Device Out", "CHOP", "out1",
                 rate=_Par("rate", ["44100", "48000"], ["44100", "48000"]))
    _as_today(svc, monkeypatch, node, "rate", 96000)


def test_a_menu_touchdesigner_fills_from_the_machine_is_written_as_today(svc, monkeypatch):
    """By its name alone: no hint is needed, and its values are nobody's business."""
    assert "device" in rule.MACHINE_NAMES
    node = _Node("Audio Device Out", "CHOP", "out1",
                 device=_Par("device", ["first", "second"], keeps_any_word=True))
    _as_today(svc, monkeypatch, node, "device", "third")


@pytest.mark.parametrize("mark", ["machine", "any"])
def test_a_menu_the_hints_mark_is_written_as_today(svc, monkeypatch, mark):
    node = _Node("OpenColorIO", "TOP", "ocio1",
                 view=_Par("view", ["first", "second"], keeps_any_word=True))
    _as_today(svc, monkeypatch, node, "view", "third",
              menu_hints={"opencoloriotop": {mark: ["view"]}})


def test_the_same_menu_without_the_hint_is_judged(svc, monkeypatch):
    node = _Node("OpenColorIO", "TOP", "ocio1",
                 view=_Par("view", ["first", "second"], keeps_any_word=True))
    r = update(svc, monkeypatch, node, {"view": "third"})
    assert r["success"] is False and node.par.view.writes == []


@pytest.mark.parametrize("hints", [None, "x", 7, [], {"lfochop": "x"}, {"lfochop": {"any": 3}},
                                   {"lfochop": {"old": ["x"]}}, {"lfochop": {"old": {"wavetype": 1}}}])
def test_hints_that_are_not_a_table_are_ignored(svc, monkeypatch, hints):
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": "Sine"}, menu_hints=hints)["data"]
    assert node.par.wavetype.writes == ["sin"] and d["menuChecked"] == 1


def test_a_value_that_is_no_text_and_no_number_is_written_as_today(svc, monkeypatch):
    node = lfo()
    _as_today(svc, monkeypatch, node, "wavetype", True)


def test_a_parameter_that_is_no_menu_is_written_as_today(svc, monkeypatch):
    node = lfo()
    _as_today(svc, monkeypatch, node, "amp", 0.25)


# --- {"raw": value} ------------------------------------------------------------------
def test_raw_is_written_as_it_is(svc, monkeypatch):
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": {"raw": "wobble"}})["data"]
    assert node.par.wavetype.writes == ["wobble"]
    assert d["updated"] == ["wavetype"] and d["failed"] == []
    assert d["menuChecked"] == 0 and d["menuRepaired"] == {}
    # TouchDesigner made it the first entry; the read-back says so, against the inner value.
    assert d["readBackDiffers"] == {"wavetype": "sin"}


def test_raw_of_a_listed_word_reads_back_as_asked(svc, monkeypatch):
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": {"raw": "tri"}, "amp": {"raw": 3}})["data"]
    assert node.par.wavetype.writes == ["tri"] and node.par.amp.val == 3
    assert d["readBackChecked"] == 2 and d["readBackDiffers"] == {}


def test_a_name_the_call_lists_as_raw_is_written_as_it_is(svc, monkeypatch):
    """The client sends ``{"raw": value}`` as the plain value plus the name in ``menu_raw``,
    which a component older than MCP API 1.17.0 writes as it is too."""
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": "Sine"}, menu_raw=["wavetype"])["data"]
    assert node.par.wavetype.writes == ["Sine"]
    assert d["menuChecked"] == 0 and d["menuRepaired"] == {}
    assert d["readBackDiffers"] == {"wavetype": "sin"}      # no word: the first entry


@pytest.mark.parametrize("raw", ["wavetype", 3, {"wavetype": 1}, [3, None]])
def test_a_raw_list_that_is_not_a_list_of_names_is_ignored(svc, monkeypatch, raw):
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": "Sine"}, menu_raw=raw)["data"]
    assert node.par.wavetype.writes == ["sin"] and d["menuChecked"] == 1


# --- the constant object, and the other modes ----------------------------------------
@pytest.mark.parametrize("key", ["val", "value"])
def test_the_constant_object_is_judged_like_a_plain_value(svc, monkeypatch, key):
    node = lfo()
    node.par.wavetype.mode = _Mode.EXPRESSION
    d = update(svc, monkeypatch, node, {"wavetype": {"mode": "constant", key: "Gaussian"}})["data"]
    assert node.par.wavetype.writes == ["normal"] and node.par.wavetype.mode is _Mode.CONSTANT
    assert d["menuRepaired"] == {"wavetype": {"asked": "Gaussian", "written": "normal",
                                              "by": "the label of that word"}}
    assert d["readBackDiffers"] == {}


def test_the_constant_object_with_no_word_of_the_menu_changes_nothing(svc, monkeypatch):
    node = lfo()
    node.par.wavetype.mode = _Mode.EXPRESSION
    r = update(svc, monkeypatch, node, {"wavetype": {"mode": "constant", "val": "wobble"}})
    assert r["success"] is False
    assert node.par.wavetype.writes == [] and node.par.wavetype.mode is _Mode.EXPRESSION


def test_an_expression_is_written_as_today(svc, monkeypatch):
    node = lfo()
    d = update(svc, monkeypatch, node,
               {"wavetype": {"mode": "expression", "expr": "'wobble'"}})["data"]
    assert node.par.wavetype.mode is _Mode.EXPRESSION and node.par.wavetype.expr == "'wobble'"
    assert d["updated"] == ["wavetype"] and d["menuChecked"] == 0


# --- a list that follows another parameter of the same call ---------------------------
def _recorder():
    codec = _Par("codec", ["jpeg", "png"])
    kind = _Par("kind", ["image", "movie"])

    def follow(now):
        codec.menuNames = ["h264", "prores"] if now == "movie" else ["jpeg", "png"]
        codec.menuLabels = [w.title() for w in codec.menuNames]
        if codec._val not in codec.menuNames:
            codec._val = codec.menuNames[0]

    kind.follows = follow
    return _Node("Recorder", "TOP", "rec1", codec=codec, kind=kind,
                 quality=_Par("quality", ["low", "high"]))


def test_a_refused_value_is_judged_again_after_the_others_are_written(svc, monkeypatch):
    node = _recorder()
    d = update(svc, monkeypatch, node, {"codec": "prores", "kind": "movie"})["data"]
    assert node.par.codec.writes == ["prores"] and node.par.codec.val == "prores"
    assert d["updated"] == ["codec", "kind"] and d["failed"] == []
    assert d["menuChecked"] == 2 and d["readBackChecked"] == 2 and d["readBackDiffers"] == {}


def test_refused_again_it_is_named_with_the_list_as_it_is_then(svc, monkeypatch):
    node = _recorder()
    d = update(svc, monkeypatch, node,
               {"codec": "webm", "quality": "zz", "kind": "movie", "nosuch": 1})["data"]
    assert node.par.codec.writes == [] and node.par.quality.writes == []
    assert d["updated"] == ["kind"]
    # In the order of the call, whenever each was decided.
    assert [f["name"] for f in d["failed"]] == ["codec", "quality", "nosuch"]
    assert "Its words: h264 (H264), prores (Prores)." in d["failed"][0]["reason"]


# --- the reply ------------------------------------------------------------------------
def test_a_call_without_a_menu_says_which_rule_and_that_it_judged_nothing(svc, monkeypatch):
    node = lfo()
    d = update(svc, monkeypatch, node, {"amp": 0.5})["data"]
    assert (d["menuRule"], d["menuChecked"], d["menuRepaired"]) == (rule.RULE_VERSION, 0, {})


def test_a_refusal_alone_carries_the_reasons_and_the_rule(svc, monkeypatch):
    node = lfo()
    r = update(svc, monkeypatch, node, {"wavetype": "wobble"})
    assert r["success"] is False
    assert r["error"].startswith("Failed to update any properties (wavetype: lfo1 (LFO CHOP): ")
    assert r["failed"] == [{"name": "wavetype", "reason": r["failed"][0]["reason"]}]
    assert r["menuRule"] == rule.RULE_VERSION


class _Parent:
    valid = True
    path = "/project1"

    def __init__(self, made):
        self.made = made

    def create(self, node_type, name=None):
        return self.made

    @property
    def children(self):
        return []


def test_create_judges_its_parameters_the_same_way(svc, monkeypatch):
    node = lfo()
    monkeypatch.setattr(api.td, "op", lambda path: _Parent(node))
    monkeypatch.setattr(api, "_child_named", lambda parent, name: None)
    d = svc.create_node("/project1", "lfoCHOP", "lfo1",
                        parameters={"wavetype": "Gaussian", "amp": 2},
                        menu_hints={"lfochop": {}})["data"]
    report = d["parameters"]
    assert node.par.wavetype.writes == ["normal"]
    assert report["set"] == ["wavetype", "amp"] and report["failed"] == []
    assert report["menuRule"] == rule.RULE_VERSION and report["menuChecked"] == 1
    assert report["menuRepaired"] == {"wavetype": {"asked": "Gaussian", "written": "normal",
                                                   "by": "the label of that word"}}
    assert report["readBackDiffers"] == {}


def test_create_keeps_the_node_and_names_the_value_it_did_not_set(svc, monkeypatch):
    node = lfo()
    monkeypatch.setattr(api.td, "op", lambda path: _Parent(node))
    monkeypatch.setattr(api, "_child_named", lambda parent, name: None)
    r = svc.create_node("/project1", "lfoCHOP", "lfo1",
                        parameters={"wavetype": "wobble", "amp": 2})
    report = r["data"]["parameters"]
    assert r["success"] is True and node.par.wavetype.writes == []
    assert report["set"] == ["amp"] and report["failed"][0]["name"] == "wavetype"
    assert "has no word 'wobble' in TouchDesigner 2025.33550" in report["failed"][0]["reason"]


def test_create_without_parameters_says_nothing_about_menus(svc, monkeypatch):
    node = lfo()
    monkeypatch.setattr(api.td, "op", lambda path: _Parent(node))
    monkeypatch.setattr(api, "_child_named", lambda parent, name: None)
    d = svc.create_node("/project1", "lfoCHOP", "lfo1")["data"]
    assert "parameters" not in d and "menuRule" not in d


# --- the names --------------------------------------------------------------------------
def test_the_hint_row_is_found_by_touchdesigners_label_and_family(svc, monkeypatch):
    node = _Node("Movie File In", "TOP", "moviefilein1",
                 play=_Par("play", ["on", "off"], keeps_any_word=True))
    _as_today(svc, monkeypatch, node, "play", "later",
              menu_hints={"moviefileintop": {"any": ["play"]}})


def test_an_old_parameter_name_reaches_the_marks_of_the_current_one(svc, monkeypatch):
    """TouchDesigner answers an old parameter name with the parameter itself, whose
    ``name`` is the current one; the hints know only current names."""
    view = _Par("view", ["first", "second"], keeps_any_word=True)
    node = _Node("OpenColorIO", "TOP", "ocio1", view=view, look=view)
    _as_today(svc, monkeypatch, node, "look", "third",
              menu_hints={"opencoloriotop": {"any": ["view"]}})


def test_a_node_without_a_label_is_named_by_its_type(svc, monkeypatch):
    node = lfo()
    node.label = None
    r = update(svc, monkeypatch, node, {"wavetype": "wobble"})
    assert "lfo1 (lfoCHOP): 'wavetype' has no word 'wobble'" in r["error"]


def test_a_fault_in_the_check_never_stops_a_write(svc, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no rule today")

    monkeypatch.setattr(rule, "judge", broken)
    node = lfo()
    d = update(svc, monkeypatch, node, {"wavetype": "tri"})["data"]
    assert node.par.wavetype.writes == ["tri"] and d["menuChecked"] == 0


# --- the helper a script gets ---------------------------------------------------------
def test_a_script_sets_a_menu_through_the_same_rule(svc, monkeypatch):
    node = lfo()
    monkeypatch.setattr(api.td, "op", lambda path: node if path == node.path else None)
    assert api.set_menu(node, "wavetype", "Gaussian") == "normal"
    assert api.set_menu(node.path, "wavetype", "tri") == "tri"
    assert node.par.wavetype.writes == ["normal", "tri"]


def test_the_helper_raises_where_the_tool_refuses_and_writes_nothing(svc, monkeypatch):
    node = lfo()
    with pytest.raises(ValueError) as said:
        api.set_menu(node, "wavetype", "wobble")
    assert node.par.wavetype.writes == []
    assert str(said.value).startswith(
        "lfo1 (LFO CHOP): 'wavetype' has no word 'wobble' in TouchDesigner 2025.33550.")


def test_the_helper_writes_what_is_no_fixed_menu_as_given(svc, monkeypatch):
    node = lfo()
    assert api.set_menu(node, "amp", 0.5) == 0.5 and node.par.amp.val == 0.5


@pytest.mark.parametrize("target, name, words", [
    ("/project1/gone", "wavetype", "no operator at /project1/gone"),
    (None, "wavetype", "no operator"),
    ("node", "nosuch", "lfo1 has no parameter 'nosuch'"),
])
def test_the_helper_says_what_it_could_not_find(svc, monkeypatch, target, name, words):
    node = lfo()
    monkeypatch.setattr(api.td, "op", lambda path: None)
    with pytest.raises(ValueError) as said:
        api.set_menu(node if target == "node" else target, name, "tri")
    assert words in str(said.value)


def test_a_script_gets_the_helper(svc, monkeypatch):
    node = lfo()
    monkeypatch.setattr(api.td, "op", lambda path: node)
    monkeypatch.setattr(api.follow_editor, "switch_state", lambda *a, **k: "off")
    r = svc.exec_python_script("result = set_menu('/project1/lfo1', 'wavetype', 'Pulse')")
    assert r["success"] is True and r["data"]["result"] == "pulse"
    assert node.par.wavetype.writes == ["pulse"]


# --- the request ------------------------------------------------------------------------
@pytest.fixture
def handlers(monkeypatch):
    """The request handlers with a stand-in service that records what it is handed."""
    seen = {}
    import mcp  # noqa: F401 - the real package; only its .services children are stood in for

    class _Service:
        def update_node(self, node_path, properties, **more):
            seen.update(node_path=node_path, properties=properties, **more)
            return {"success": True}

        def create_node(self, **kwargs):
            seen.update(kwargs)
            return {"success": True}

    for name, attrs in (("mcp.services", {}),
                        ("mcp.services.api_service", {"api_service": _Service()})):
        module = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(module, key, value)
        monkeypatch.setitem(sys.modules, name, module)
    neighbours_of_the_handlers()
    spec = importlib.util.spec_from_file_location(
        "generated_handlers_menu_guard", os.path.join(_CONTROLLERS, "generated_handlers.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, seen


def test_the_update_route_hands_over_what_the_call_knows_about_menus(handlers):
    module, seen = handlers
    hints = {"lfochop": {"any": ["wavetype"]}}
    module.update_node(body={"nodePath": "/project1/lfo1", "properties": {"wavetype": "x"},
                             "menuHints": hints, "menuRaw": ["wavetype"]})
    assert seen["menu_hints"] == hints and seen["menu_raw"] == ["wavetype"]


def test_the_create_route_hands_over_what_the_call_knows_about_menus(handlers):
    module, seen = handlers
    hints = {"lfochop": {"any": ["wavetype"]}}
    module.create_node(body={"parentPath": "/project1", "nodeType": "lfoCHOP",
                             "parameters": {"wavetype": "x"}, "menuHints": hints,
                             "menuRaw": ["wavetype"]})
    assert seen["menu_hints"] == hints and seen["menu_raw"] == ["wavetype"]


def test_a_request_without_them_is_served_as_before(handlers):
    module, seen = handlers
    module.update_node(body={"nodePath": "/project1/lfo1", "properties": {"amp": 1}})
    assert seen["menu_hints"] is None and seen["menu_raw"] is None
    seen.clear()
    module.create_node(body={"parentPath": "/project1", "nodeType": "lfoCHOP"})
    assert seen["menu_hints"] is None and seen["menu_raw"] is None
