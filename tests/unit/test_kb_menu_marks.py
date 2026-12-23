"""What the KB says about its own menu lists (ticket 95): which lists follow the machine,
which menus keep any word, and which TouchDesigner build the lists were compared with.

HERMETIC: made-up records and the tracked corrections. No KB, no TouchDesigner. A failure
names operators and parameters; every menu word below is made up.

WHY. A check that refuses a menu value is right only where the list is TouchDesigner's and
TouchDesigner holds the menu to it. The KB has to carry both facts, and has to lose the
second one when somebody rewrites a list.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_kb  # noqa: E402
import common as C  # noqa: E402
import corrections as K  # noqa: E402
import machine_menus as M  # noqa: E402
import wiki_pages  # noqa: E402

TRACKED = json.loads((REPO / "eval" / "ground_truth" / "td_census.json")
                     .read_text(encoding="utf-8"))["td_build"]
CHANNELS = ["alphachannel", "bluechannel", "greenchannel", "redchannel"]
KNOWN = {"Ouster TOP": CHANNELS, "Ouster Select TOP": CHANNELS}
MEASURED = {"Lamp TOP": {"screen", "mode", "channel"}}


def _registry() -> list[dict]:
    def menu(code, *words):
        return {"code": code, "type": "menu", "default": words[0], "menuNames": list(words),
                "menuLabels": [w.title() for w in words]}
    return [{"name": "Lamp TOP", "family": "TOP", "parameters": [
                {"code": "screen", "type": "string", "default": "one of this machine's"},
                menu("mode", "soft", "hard"), menu("channel", "near", "far")]},
            {"name": "Old DAT", "family": "DAT", "parameters": [menu("mode", "up", "down")]},
            {"name": "Plain DAT", "family": "DAT", "parameters": [{"code": "text"}]}]


def _data() -> dict:
    return {"td_build": TRACKED, "operators": {"Lamp TOP": {"family": "TOP", "menus": {
                "mode": [["soft", "hard"], ["Soft", "Hard"]],
                "channel": [["near", "far"], ["Near", "Far"]]}}},
            "machine_menus": {"Lamp TOP": ["screen"]},
            "keeps_any_word": {"Lamp TOP": ["channel"]}}


def _apply(ops, data=None):
    return K.apply(ops, data or _data(), MEASURED, param_description=lambda t, c: None,
                   summary=lambda page: None, page_of=lambda fam, name: None,
                   in_census=lambda fam, name: True)[0]


# --- the two marks ------------------------------------------------------------------
def test_the_marks_land_on_the_named_parameters_only():
    ops, before = _registry(), _registry()
    counts = _apply(ops)
    screen, mode, channel = ops[0]["parameters"]
    assert screen == {"code": "screen", "type": "menu", M.MARK: True}, "no list, no default"
    assert channel == {**before[0]["parameters"][2], "keeps_any_word": True}, "it keeps its list"
    assert mode == before[0]["parameters"][1] and ops[1:] == before[1:]
    assert (counts["machine_menus"], counts["any_word"]) == (1, 1)
    once = copy.deepcopy(ops)
    counts = _apply(ops)
    assert ops == once and not any(counts.values())


@pytest.mark.parametrize("key", ["machine_menus", "keeps_any_word"])
@pytest.mark.parametrize("menus", [{"Lamp TOP": ["gone"]}, {"Gone TOP": ["mode"]}])
def test_a_mark_for_a_parameter_the_registry_lacks_raises(key, menus):
    with pytest.raises(K.CorrectionError, match=f"{key}: .* is not in the registry"):
        _apply(_registry(), {**_data(), key: menus})


# --- where the any-word menus come from ---------------------------------------------
@pytest.fixture
def result_file(tmp_path, monkeypatch):
    """Where the build looks for ticket 93's result; nothing is there yet."""
    path = tmp_path / K.any_word_path(TRACKED).name
    monkeypatch.setattr(K, "any_word_path", lambda td_build: path)
    return path


def _write(path, menus, td_build=TRACKED):
    path.write_text(json.dumps({"td_build": td_build, "ticket": 93, "control_word": "zz",
                                "keeps_any_word": menus, "not_in_kb": {"xTOP": ["y"]}}),
                    encoding="utf-8")


def test_without_the_result_file_the_eight_known_menus_are_marked(result_file):
    assert K.load(TRACKED)[0]["keeps_any_word"] == KNOWN
    assert result_file not in K.input_paths(TRACKED)


def test_the_result_file_adds_to_the_known_menus(result_file):
    """It has no Ouster TOP (a device operator, not measured again), whose four stay."""
    _write(result_file, {"Ouster Select TOP": CHANNELS, "Lamp TOP": ["mode"]})
    assert K.load(TRACKED)[0]["keeps_any_word"] == {**KNOWN, "Lamp TOP": ["mode"]}
    assert result_file in K.input_paths(TRACKED), "the lock names it"


@pytest.mark.parametrize("text, match", [
    (json.dumps({"td_build": "099.2025.1", "keeps_any_word": {}}), "is for TouchDesigner 099.2025.1"),
    (json.dumps({"td_build": TRACKED}), "has no 'keeps_any_word' list"),
    ("{", "is not JSON"),
])
def test_a_result_file_that_does_not_fit_is_refused(result_file, text, match):
    result_file.write_text(text, encoding="utf-8")
    with pytest.raises(K.CorrectionError, match=match):
        K.load(TRACKED)


def test_the_tracked_result_file_fits_the_corrections_and_is_in_the_lock(tmp_path):
    path = K.any_word_path(TRACKED)
    result = json.loads(path.read_text(encoding="utf-8"))["keeps_any_word"]
    data, measured = K.load(TRACKED)
    unknown = {f"{name}: {code}" for name, codes in result.items() for code in codes
               if code not in measured.get(name, ())}
    assert not unknown, "the corrections do not know these"
    marks = data["keeps_any_word"]
    assert {n: marks[n] for n in result} == {n: sorted(c) for n, c in result.items()}
    assert set(marks) - set(result) == {"Ouster TOP"}, "not tried again; it keeps its four"
    build_kb.write_sources_lock(K.input_paths(TRACKED), tmp_path, TRACKED)
    lock = json.loads((tmp_path / "sources.lock.json").read_text(encoding="utf-8"))
    assert [r["sha256"] for r in lock["inputs"] if Path(r["path"]).name == path.name] == [
        hashlib.sha256(path.read_bytes()).hexdigest()]


def test_the_tracked_result_file_holds_names_only():
    """Files of a measurement stay outside the repository: they hold the machine's values.
    This one is tracked because it has none, so nothing may join it unnoticed."""
    doc = json.loads(K.any_word_path(TRACKED).read_text(encoding="utf-8"))
    menus, not_in_kb = doc.pop("keeps_any_word"), doc.pop("not_in_kb")
    assert doc == {"td_build": TRACKED, "ticket": 93, "control_word": "zz_not_a_word"}
    assert all(re.fullmatch(r"[A-Za-z ]+ (CHOP|COMP|DAT|MAT|POP|SOP|TOP)", n) for n in menus)
    assert all(re.fullmatch(r"[a-z]+(CHOP|COMP|DAT|MAT|POP|SOP|TOP)", n) for n in not_in_kb)
    codes = [c for group in (menus, not_in_kb) for cs in group.values() for c in cs]
    assert all(re.fullmatch(r"[a-z][a-z0-9]*", c) for c in codes)


# --- what the lists were compared with ----------------------------------------------
def _staged(tmp_path, change=lambda ops: None) -> dict:
    """The operators.json a build writes for the made-up registry."""
    raw = {"metadata": {"menus_digest": "an earlier build's"}, "operators": _registry()}
    source = tmp_path / "source.json"
    source.write_text(json.dumps(raw), encoding="utf-8")
    _apply(raw["operators"])
    record = K.menu_record(raw["operators"], _data(), MEASURED)
    change(raw["operators"])
    idn = types.SimpleNamespace(raw=raw, operators=raw["operators"], source_path=source,
                                menu_record=record)
    build_kb.stage_registry(idn, tmp_path, TRACKED, wiki_pages.refresh([], C.WIKI_DOCS))
    return json.loads((tmp_path / "operators.json").read_text(encoding="utf-8"))


def test_the_build_writes_what_its_menu_lists_were_compared_with(tmp_path):
    kb = _staged(tmp_path)
    assert kb["metadata"]["menus_measured_on"] == TRACKED
    assert kb["metadata"]["menus_not_measured"] == ["Old DAT"], "not Plain DAT: it has no menu"
    assert kb["metadata"]["menus_digest"] == K.menus_digest(kb["operators"])


def test_the_digest_definition_is_frozen():
    """A check of menu values computes it with its own copy. The text below is the definition
    written out; its hash was taken with sha256sum. Do not adapt this test to a changed
    function: a KB published before the change would lose its mark."""
    ops = [{"name": "Lamp TOP", "parameters": [
                {"code": "mode", "menuNames": ["soft", "\u00e9"], "menuLabels": ["Soft", "\u00c9"]},
                {"code": "text"}, {"code": "bare", "menuNames": ["a"]},
                {"code": "empty", "menuNames": [], "menuLabels": []}]},
           {"name": "Plain DAT"},
           {"name": "Old DAT", "parameters": [{"code": "mode", "menuLabels": ["Up"]}]}]
    # sha256 of [["Lamp TOP","mode",["soft","\u00e9"],["Soft","\u00c9"]],
    #   ["Lamp TOP","bare",["a"],[]],["Old DAT","mode",[],["Up"]]]   (one line, no spaces)
    assert K.menus_digest(ops) == ("ee0edd5b1313cb75edd8ea1c236ea30c"
                                   "61ac295065fa6fec710c162a3a0c7b1a")


@pytest.mark.parametrize("change", [
    lambda p: p["menuNames"].reverse(), lambda p: p["menuNames"].append("new"),
    lambda p: p["menuLabels"].__setitem__(0, "Other"), lambda p: p.pop("menuNames"),
    lambda p: p.update(code="renamed"),
])
@pytest.mark.parametrize("operator", [0, 1])
def test_a_list_changed_after_the_build_no_longer_gives_the_digest(tmp_path, change, operator):
    kb = _staged(tmp_path)
    change(kb["operators"][operator]["parameters"][-1])
    assert K.menus_digest(kb["operators"]) != kb["metadata"]["menus_digest"]


def test_a_change_beside_the_lists_keeps_the_digest(tmp_path):
    kb = _staged(tmp_path)
    kb["operators"][0]["summary"] = "New words."
    kb["operators"][0]["parameters"][1]["default"] = "hard"
    assert K.menus_digest(kb["operators"]) == kb["metadata"]["menus_digest"]


def test_the_build_stops_when_a_later_step_changes_a_list(tmp_path):
    with pytest.raises(RuntimeError, match="menu list changed after it was compared"):
        _staged(tmp_path, lambda ops: ops[0]["parameters"][1]["menuNames"].reverse())
    assert not (tmp_path / "operators.json").exists()
