"""The index of the KB's menu records (ticket 106; the menu-value specification, sections
4.2 and 4.6): which record a node's parameter has, and whether its list was compared with
TouchDesigner.

HERMETIC but for the tests marked ``requires_kb``: made-up operators in a registry made
here. A failure names operators and parameters, never a value of the installed KB.
"""
from __future__ import annotations

import ast
import collections
import copy
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import bootstrap  # noqa: E402

bootstrap.setup()

import corrections  # noqa: E402  (the KB build's half of the digest)
import paths  # noqa: E402
from core import menu_index as MI  # noqa: E402
from core import menu_rule as R  # noqa: E402

BUILD = "099.2025.33550"


def _menu(code, *words, **more):
    return {"code": code, "type": "menu", "default": words[0], "menuNames": list(words),
            "menuLabels": [w.title() for w in words], **more}


def _operators() -> list[dict]:
    return [
        {"name": "Lamp TOP", "family": "TOP", "build_token": "TOP:lmp", "parameters": [
            _menu("mode", "soft", "hard", former_names=["style", "look"], former_words={"mild": "soft"}),
            {"code": "screen", "type": "menu", "machine_menu": True},
            _menu("channel", "near", "far", keeps_any_word=True),
            {"code": "size", "type": "float", "default": 2.0, "description": "How large.", "min": 0},
            {"code": "note", "default": "x"}]},
        {"name": "Old Lamp DAT", "family": "DAT", "parameters": [_menu("mode", "up", "down")]},
        {"name": "Wide-Lamp 2 COMP", "family": "COMP", "parameters": [_menu("mode", "in", "out")]},
        {"name": "Plain DAT", "family": "DAT", "build_token": "DAT:plain", "parameters": [{"code": "text"}]},
        {"name": "Bare DAT", "family": "DAT", "build_token": "DAT:bare"}]


def _registry(operators=None, **metadata) -> dict:
    """A registry as the KB build writes it: the marks come from the KB build's function."""
    operators = _operators() if operators is None else operators
    marks = {"menus_measured_on": BUILD, "menus_not_measured": ["Old Lamp DAT"],
             "menus_digest": corrections.menus_digest(operators)}
    return {"metadata": {**marks, **metadata}, "operators": operators}


def _find(token, param, operators=None):
    return MI.MenuIndex(_registry(operators)).find(token, param)


# --- finding a record ---------------------------------------------------------------
def test_a_record_is_found_by_the_word_the_build_writes_and_the_parameter():
    found = _find("TOP:lmp", "mode")
    assert (found.operator, found.param, found.measured) == ("Lamp TOP", "mode", True)
    assert found.menu["menuNames"] == ("soft", "hard") and found.menu["menuLabels"] == ("Soft", "Hard")
    assert found.menu["type"] == "menu" and found.menu["default"] == "soft"
    assert found.menu["former_words"] == {"mild": "soft"}


def test_an_entry_without_a_build_word_is_found_by_family_and_name():
    assert _find("DAT:oldlamp", "mode").operator == "Old Lamp DAT"
    assert _find("COMP:widelamp2", "mode").operator == "Wide-Lamp 2 COMP"


@pytest.mark.parametrize("last", [True, False])
def test_a_build_word_is_never_taken_by_another_entrys_name(last):
    owner = {"name": "Lantern DAT", "family": "DAT", "build_token": "DAT:oldlamp",
             "parameters": [_menu("mode", "lit", "dark")]}
    operators = _operators() + [owner] if last else [owner] + _operators()
    assert _find("DAT:oldlamp", "mode", operators).operator == "Lantern DAT"


@pytest.mark.parametrize("token, param", [
    ("", "mode"), ("TOP:lamp", "mode"), ("DAT:lmp", "mode"), ("TOP:lmp", "nosuch"), ("TOP:lmp", ""),
    ("DAT:bare", "mode"), (None, "mode")])
def test_what_the_kb_does_not_have_is_not_found(token, param):
    """An empty word is a palette component: its parameters are not judged."""
    assert _find(token, param) is None


@pytest.mark.parametrize("old", ["style", "look"])
def test_a_record_is_found_by_each_old_parameter_name(old):
    found = _find("TOP:lmp", old)
    assert found.param == "mode" and found.menu["menuNames"] == ("soft", "hard") and found.measured


def test_an_old_name_never_hides_a_current_one():
    for order in (1, -1):
        parameters = [_menu("mode", "soft", "hard", former_names=["style"]), _menu("style", "a", "b")]
        operators = [{"name": "Lamp TOP", "family": "TOP", "build_token": "TOP:lmp",
                      "parameters": parameters[::order]}]
        found = _find("TOP:lmp", "style", operators)
        assert found.param == "style" and found.menu["menuNames"] == ("a", "b")


def test_an_old_name_of_two_parameters_gives_no_single_record():
    operators = [{"name": "Lamp TOP", "family": "TOP", "build_token": "TOP:lmp", "parameters": [
        _menu("mode", "soft", "hard", former_names=["style"]), _menu("look", "a", "b", former_names=["style"])]}]
    assert R.why_silent(_find("TOP:lmp", "style", operators).menu) == R.DISAGREE


def test_two_records_of_one_name_count_as_one_only_when_they_agree():
    def lamp(second):
        return [{"name": "Lamp TOP", "family": "TOP", "build_token": "TOP:lmp",
                 "parameters": [_menu("mode", "soft", "hard"), second]}]
    agreeing = lamp(_menu("mode", "soft", "hard", description="Said again on another page."))
    assert R.why_silent(_find("TOP:lmp", "mode", agreeing).menu) == ""
    for second in (_menu("mode", "soft", "firm"), {**_menu("mode", "soft", "hard"), "default": "hard"},
                   {**_menu("mode", "soft", "hard"), "type": "string"},
                   _menu("mode", "soft", "hard", keeps_any_word=True)):
        found = _find("TOP:lmp", "mode", lamp(second))
        assert R.judge(found.menu, "Hard") == R.Verdict(R.NOTHING, R.DISAGREE)


def test_the_marks_of_a_record_reach_the_rule():
    assert R.why_silent(_find("TOP:lmp", "screen").menu) == R.MACHINE
    assert R.why_silent(_find("TOP:lmp", "channel").menu) == R.ANY_WORD
    assert R.why_silent(_find("TOP:lmp", "size").menu) == R.NO_MENU
    assert R.why_silent(_find("TOP:lmp", "note").menu) == R.UNTYPED


def test_every_parameter_is_listed_once_under_its_current_name():
    listed = [(f.operator, f.param) for f in MI.MenuIndex(_registry()).records()]
    assert listed == [(o["name"], p["code"]) for o in _operators() for p in o.get("parameters", [])]


# --- was the list compared with TouchDesigner? --------------------------------------
def _measured(registry) -> dict:
    return {f"{f.operator}.{f.param}": f.measured for f in MI.MenuIndex(registry).records()
            if f.param == "mode"}


def test_the_lists_are_measured_but_for_the_operators_left_out():
    index = MI.MenuIndex(_registry())
    assert index.td_build == BUILD, "as the KB spells it"
    assert _measured(_registry()) == {
        "Lamp TOP.mode": True, "Old Lamp DAT.mode": False, "Wide-Lamp 2 COMP.mode": True}


@pytest.mark.parametrize("metadata", [
    {"menus_measured_on": None}, {"menus_measured_on": ""}, {"menus_digest": None},
    {"menus_digest": "0" * 64}])
def test_a_missing_or_wrong_mark_leaves_every_list_unmeasured(metadata):
    registry = _registry(**metadata)
    assert not any(_measured(registry).values()) and MI.MenuIndex(registry).td_build == ""


@pytest.mark.parametrize("registry", [
    {}, {"operators": []}, {"metadata": None, "operators": None},
    {"metadata": {"td_build": BUILD}, "operators": _operators()}])
def test_a_kb_that_says_nothing_about_its_lists_has_none_measured(registry):
    """KB 0.2.2 names the TouchDesigner build it describes, which is not this mark."""
    index = MI.MenuIndex(registry)
    assert index.td_build == "" and not any(f.measured for f in index.records())


@pytest.mark.parametrize("change", [
    lambda p: p["menuNames"].__setitem__(1, "firm"), lambda p: p["menuNames"].append("new"),
    lambda p: p["menuLabels"].__setitem__(0, "Other"), lambda p: p.pop("menuLabels")],
    ids=["a word", "a new word", "a label", "no labels"])
@pytest.mark.parametrize("operator", [0, 1, 2])
def test_a_list_changed_after_the_comparison_loses_the_mark_for_all(change, operator):
    registry = _registry()
    change(registry["operators"][operator]["parameters"][0])
    assert not any(_measured(registry).values())


def test_a_change_beside_the_lists_keeps_the_mark():
    registry = _registry()
    registry["operators"][0]["parameters"][0]["default"] = "hard"
    registry["operators"][0]["summary"] = "New words."
    assert _measured(registry)["Lamp TOP.mode"]


# --- the digest ---------------------------------------------------------------------
FROZEN = [
    {"name": "Lamp TOP", "parameters": [
        {"code": "mode", "menuNames": ["soft", "\u00e9"], "menuLabels": ["Soft", "\u00c9"]},
        {"code": "text"}, {"code": "bare", "menuNames": ["a"]},
        {"code": "empty", "menuNames": [], "menuLabels": []}]},
    {"name": "Plain DAT"},
    {"name": "Old DAT", "parameters": [{"code": "mode", "menuLabels": ["Up"]}]}]


@pytest.mark.parametrize("operators", [_operators(), FROZEN, []])
def test_the_digest_is_the_kb_builds(operators):
    """The engine cannot import the KB build, so the function exists twice."""
    assert MI.menus_digest(operators) == corrections.menus_digest(operators)


def test_the_digest_definition_is_frozen():
    """The written-out example of tests/unit/test_kb_menu_marks.py. Do not adapt it."""
    assert MI.menus_digest(FROZEN) == ("ee0edd5b1313cb75edd8ea1c236ea30c"
                                       "61ac295065fa6fec710c162a3a0c7b1a")


# --- reading the installed file -----------------------------------------------------
@pytest.fixture
def kb_file(tmp_path, monkeypatch):
    path = tmp_path / "operators.json"
    monkeypatch.setattr(paths, "KB_OPERATORS", path)
    return path


def test_the_installed_kb_is_read_at_the_first_question_and_once(kb_file, monkeypatch):
    kb_file.write_text(json.dumps(_registry()), encoding="utf-8")
    reads = []
    monkeypatch.setattr(MI, "json", _Counting(reads))
    index = MI.installed()
    assert index.find("TOP:lmp", "mode").measured
    assert MI.installed() is index and len(reads) == 1


class _Counting:
    """The json module, counting what is loaded."""
    dumps = staticmethod(json.dumps)

    def __init__(self, reads):
        self.reads = reads

    def load(self, f):
        self.reads.append(1)
        return json.load(f)


def test_without_a_kb_nothing_is_known_until_there_is_one(kb_file):
    assert MI.installed().find("TOP:lmp", "mode") is None
    kb_file.write_text(json.dumps(_registry()), encoding="utf-8")
    assert MI.installed().find("TOP:lmp", "mode").operator == "Lamp TOP"


@pytest.mark.parametrize("text", ["{", "[]", '"text"'])
def test_a_kb_file_that_cannot_be_read_is_logged_and_knows_nothing(kb_file, text, caplog):
    kb_file.write_text(text, encoding="utf-8")
    assert MI.installed().find("TOP:lmp", "mode") is None
    assert "menu values are not checked" in caplog.text


def test_the_registry_handed_over_is_not_changed():
    registry = _registry()
    before = copy.deepcopy(registry)
    MI.MenuIndex(registry)
    assert registry == before


def test_the_index_imports_only_the_standard_library_and_paths():
    names = set()
    for node in ast.walk(ast.parse(Path(MI.__file__).read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            assert not node.level, "a relative import"
            names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
    assert names - set(sys.stdlib_module_names) == {"paths"}


# --- the hints for the live edit tools (ticket 108; the specification, section 5.3) ---
# Live, the webserver component judges a value by TouchDesigner's own list. Three things
# that list cannot say come from the KB, as a small table sent with each write call.
LAMP_HINTS = {"lamptop": {"old": {"mode": {"mild": "soft"}}, "machine": ["screen"],
                          "any": ["channel"]}}


def test_the_hints_hold_what_touchdesigners_own_list_cannot_say():
    assert MI.hints_of(_registry()) == LAMP_HINTS


@pytest.mark.parametrize("name, key", [("Lamp TOP", "lamptop"),
                                       ("Movie File In TOP", "moviefileintop"),
                                       ("Wide-Lamp 2 COMP", "widelamp2comp")])
def test_a_row_is_filed_under_the_name_in_lower_case_letters_and_digits(name, key):
    """TouchDesigner's own label and family read the same, so the component finds its row
    without a KB."""
    assert MI.hint_key(name) == key


def test_the_hints_follow_from_the_records_whatever_the_lists_are_marked():
    assert MI.hints_of({"operators": _operators()}) == LAMP_HINTS
    assert MI.hints_of(_registry(menus_digest="0" * 64)) == LAMP_HINTS


def test_a_kb_whose_records_carry_no_marks_gives_an_empty_table():
    plain = [{"name": "Plain TOP", "family": "TOP", "parameters": [_menu("mode", "a", "b")]},
             {"name": "Bare DAT", "family": "DAT"}]
    assert MI.hints_of({"operators": plain}) == {}
    assert MI.hints_of({}) == {}


def test_two_records_of_one_name_that_disagree_give_no_hint():
    operators = _operators()
    operators[0]["parameters"].append(_menu("channel", "left", "right"))
    assert MI.hints_of(_registry(operators)) == {
        "lamptop": {"old": {"mode": {"mild": "soft"}}, "machine": ["screen"]}}


def test_the_hints_are_read_at_the_first_call_and_once(kb_file, monkeypatch):
    kb_file.write_text(json.dumps(_registry()), encoding="utf-8")
    reads = []
    monkeypatch.setattr(MI, "json", _Counting(reads))
    table = MI.live_hints()
    assert table == LAMP_HINTS
    assert MI.live_hints() is table and len(reads) == 1


def test_a_caller_that_cannot_import_paths_names_the_file(tmp_path, monkeypatch):
    """The live server has neither the repository root nor the engine on its path."""
    path = tmp_path / "elsewhere.json"
    path.write_text(json.dumps(_registry()), encoding="utf-8")
    monkeypatch.setitem(sys.modules, "paths", None)     # importing it now raises
    assert MI.live_hints(path) == LAMP_HINTS
    assert MI.live_hints(str(path)) is MI.live_hints(path)


def test_without_a_kb_there_are_no_hints_until_there_is_one(kb_file):
    assert MI.live_hints() == {}
    kb_file.write_text(json.dumps(_registry()), encoding="utf-8")
    assert MI.live_hints() == LAMP_HINTS


@pytest.mark.parametrize("text", ["{", "[]", '"text"'])
def test_a_kb_file_that_cannot_be_read_gives_no_hints_and_is_logged(kb_file, text, caplog):
    kb_file.write_text(text, encoding="utf-8")
    assert MI.live_hints() == {}
    assert "no menu hints" in caplog.text


def test_reading_the_hints_keeps_the_table_and_not_the_index(kb_file):
    """The live server never judges: it keeps the few rows, not the 11 MB of records."""
    kb_file.write_text(json.dumps(_registry()), encoding="utf-8")
    kept = MI._installed
    MI.live_hints()
    assert MI._installed is kept


# --- the installed KB ---------------------------------------------------------------
@pytest.fixture(scope="module")
def kb():
    return json.loads(paths.KB_OPERATORS.read_text(encoding="utf-8"))


@pytest.mark.requires_kb
def test_every_parameter_of_the_kb_is_in_exactly_one_class(kb):
    """A3. The classes are read from the file here, apart from the rule, and compared."""
    def numeric(word):
        try:
            return float(word) == float(word)
        except ValueError:
            return False

    records = collections.defaultdict(list)
    for o in kb["operators"]:
        for p in o["parameters"]:
            records[o["name"], p["code"]].append(p)

    def classes(ps):
        p = ps[0]
        facts = {tuple(json.dumps(q.get(k)) for k in ("type", "menuNames", "menuLabels", "default"))
                 for q in ps}
        if len(facts) > 1:
            return [R.DISAGREE]
        if p.get("machine_menu"):
            return [R.MACHINE]
        if p.get("keeps_any_word"):
            return [R.ANY_WORD]
        typed, words = p.get("type") not in (None, "unknown"), p.get("menuNames") or []
        numbers = bool(words) and all(numeric(w) for w in words)
        is_menu = p.get("type") == "menu"
        return [why for why, holds in (
            (R.UNTYPED, not typed), (R.NO_MENU, typed and not is_menu), (R.NO_LIST, is_menu and not words),
            (R.NUMBERS, is_menu and numbers), ("", is_menu and words and not numbers)) if holds]

    counts, wrong = collections.Counter(), []
    found = {(f.operator, f.param): f for f in MI.MenuIndex(kb).records()}
    assert found.keys() == records.keys()
    for place, ps in records.items():
        why = R.why_silent(found[place].menu)
        counts[why or "judged"] += len(ps)
        if not why and not found[place].measured:
            counts["judged, but not measured"] += len(ps)
        if classes(ps) != [why]:
            wrong.append(place)
    print("parameters by class:", dict(counts))
    assert counts["judged"] and not wrong, wrong[:20]


@pytest.mark.requires_kb
def test_no_old_name_of_the_kb_hides_a_current_one_or_is_shared(kb):
    index = MI.MenuIndex(kb)
    for o in kb["operators"]:
        current = {p["code"] for p in o["parameters"]}
        old = collections.Counter(n for p in o["parameters"] for n in p.get("former_names") or ())
        assert not current & old.keys(), o["name"]
        assert set(old.values()) <= {1}, o["name"]
        for p in o["parameters"]:
            for name in p.get("former_names") or ():
                assert index.find(MI.entry_key(o), name).param == p["code"], (o["name"], name)


@pytest.mark.requires_kb
def test_every_entry_is_found_by_the_word_the_design_reader_gives(kb):
    """Also the entries without a build word, spelled by short name and family."""
    from core import design
    index, missed = MI.MenuIndex(kb), []
    for o in kb["operators"]:
        short = o["name"].removesuffix(o["family"]).strip().lower().replace(" ", "")
        node = {"name": "n1", "type": short, "family": o["family"]}
        token = next(iter(design.read({"operators": [node], "connections": []}).walk())).token
        found = index.find(token, o["parameters"][0]["code"]) if o["parameters"] else None
        if o["parameters"] and (found is None or found.operator != o["name"]):
            missed.append(o["name"])
    assert not missed, missed[:20]


@pytest.mark.requires_kb
def test_the_digest_of_the_installed_kb_is_the_kb_builds(kb):
    digest = MI.menus_digest(kb["operators"])
    assert digest == corrections.menus_digest(kb["operators"])
    named = kb["metadata"].get("menus_digest")
    assert named in (None, digest), "the lists were changed after the KB was built"
