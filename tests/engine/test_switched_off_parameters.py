"""Ticket 220: a value for a parameter that TouchDesigner has switched off is named.

``"bias": 0.75`` on an LFO CHOP with a sine is written, the parameter holds 0.75, and the wave
goes round 0 as if nothing had been set: ``bias`` counts for a triangle, a square and a Gaussian
wave only (read on 2025.33550, 24 December 2026). A Table DAT with ``rows`` 6 and ``cols`` 3 has
one cell, a SOP to CHOP with ``attribscope`` "N" gives the positions. TouchDesigner greys such a
parameter out and says no word, and neither did td_validate or the build.

Which parameter hangs on which switch was read on new operators (``core/switched_off.json``).
Both tools now say it in one sentence. Nothing is refused, and nothing is switched on: a sine
that should move up or down wants ``offset``, and the sentence for ``bias`` hints at it. Silent
where the design cannot be judged: a switch on an expression, a parameter no single setting
switches on, a numbered block, the size of a TOP (ticket 214), a palette component or one that
something else fills.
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

DATA = _REPO_ROOT / "MCP" / "engine" / "core" / "switched_off.json"
needs_kb = pytest.mark.requires_kb
HINT = " If the whole wave should move up or down, that is offset."
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name, kind, family, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _lfo(**params):
    return _op("lfo1", "lfo", "CHOP", parameters=params)


def _through_the_tools(server, monkeypatch, folder, design, mode="toe"):
    """(td_validate's answer, the build's answer, {name of an operator: its .parm lines})"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    return (ask("td_validate", network=design),
            ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                mode=mode),
            {p.stem: p.read_text(encoding="utf-8").splitlines()
             for p in Path(folder).rglob("*.parm")})


def _said(answer):
    texts = [w["message"] if isinstance(w, dict) else w for w in answer.get("warnings") or []]
    return [t for t in texts if "no effect" in t and "switched off" in t]


def _findings(design, as_tox=False):
    """What the rule says of a design, without the two tools."""
    from core import design_parts, node_layout, switched_off, wires
    design = copy.deepcopy(design)
    reached: set = set()
    wires.design_wire_problems(design, lambda node: None, lambda node: None, [],
                               docked_specs=node_layout.load_docked_specs(), as_tox=as_tox,
                               reached=reached)
    return switched_off.findings(design_parts.settle(design, as_tox=as_tox).design, reached)


# ---------------------------------------------------------------------------
# Both tools say it, once, in one sentence
# ---------------------------------------------------------------------------
LOST = {
    "a menu left out": (
        _lfo(bias=0.75),
        "'lfo1': bias (0.75) has no effect. TouchDesigner has it switched off while wavetype is "
        "left out (\"sin\"). It counts with wavetype at \"normal\", \"tri\" or \"square\"." + HINT),
    "a menu at a word that leaves it off": (
        _lfo(bias=0.75, wavetype="ramp"),
        "'lfo1': bias (0.75) has no effect. TouchDesigner has it switched off while wavetype is "
        "\"ramp\". It counts with wavetype at \"normal\", \"tri\" or \"square\"." + HINT),
    "the label of such a word": (
        _lfo(Bias=0.75, Wavetype="Sine"),
        "'lfo1': Bias (0.75) has no effect. TouchDesigner has it switched off while wavetype is "
        "\"Sine\". It counts with wavetype at \"normal\", \"tri\" or \"square\"." + HINT),
    "a toggle left out": (
        _op("lfo1", "sopto", "CHOP", parameters={"sop": "box1", "attribscope": "N"}),
        "'lfo1': attribscope (\"N\") has no effect. TouchDesigner has it switched off while "
        "custom is left out (off). It counts with custom on."),
    "a toggle that is off": (
        _op("lfo1", "sopto", "CHOP", parameters={"attribscope": "N", "custom": False}),
        "'lfo1': attribscope (\"N\") has no effect. TouchDesigner has it switched off while "
        "custom is off. It counts with custom on."),
    "an expression": (
        _lfo(bias={"expr": "absTime.seconds % 1"}),
        "'lfo1': bias (an expression) has no effect. TouchDesigner has it switched off while "
        "wavetype is left out (\"sin\"). It counts with wavetype at \"normal\", \"tri\" or "
        "\"square\"." + HINT),
    "a value past the checks": (
        _lfo(bias={"raw": 0.75}),
        "'lfo1': bias (0.75) has no effect. TouchDesigner has it switched off while wavetype is "
        "left out (\"sin\"). It counts with wavetype at \"normal\", \"tri\" or \"square\"." + HINT),
    "two that hang on one switch": (
        _op("lfo1", "sopto", "CHOP", parameters={"attribscope": "N", "renamescope": "nx"}),
        "'lfo1': attribscope (\"N\") and renamescope (\"nx\") have no effect. TouchDesigner has "
        "them switched off while custom is left out (off). They count with custom on."),
}


@needs_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(LOST))
def test_both_tools_name_the_switch_in_one_sentence(server, tmp_path, monkeypatch, label, mode):
    node, sentence = LOST[label]
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", {
        "operators": [_op("box1", "box", "SOP"), node]}, mode)
    assert _said(verdict) == [sentence] == _said(answer)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert "lfo1" in parms


@needs_kb
def test_two_switches_are_two_sentences_and_the_file_stays_as_given(server, tmp_path,
                                                                    monkeypatch):
    """A Table DAT: one way to fill it reads only ``rows``, another only ``cols``. Nothing is
    switched on: the file holds the lines the design asked for."""
    design = {"operators": [_op("t1", "table", "DAT", parameters={"rows": 6, "cols": 3})]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    rows, cols = _said(verdict)
    assert _said(answer) == [rows, cols]
    assert rows.startswith("'t1': rows (6) has no effect.") and '"fillbycol"' in rows
    assert cols.startswith("'t1': cols (3) has no effect.") and '"fillbyrow"' in cols
    assert "rows 0 6" in parms["t1"] and "cols 0 3" in parms["t1"]
    assert not any(line.startswith("fill ") for line in parms["t1"])


@needs_kb
@pytest.mark.parametrize("place", [
    {"operators": [_op("c", "base", "COMP", operators=[_lfo(bias=0.75)])]},
    {"containers": [{"name": "c", "operators": [_lfo(bias=0.75)]}]},
    {"operators": [_op("c", "base", "COMP", operators=[
        {"name": "lfo1", "type": "lfo", "family": "CHOP",
         "expressions": {"bias": "me.digits"}}])]},
], ids=["in a component", "in containers", "listed as an expression"])
def test_the_place_of_the_operator_is_named(server, tmp_path, monkeypatch, place):
    verdict, answer, _parms = _through_the_tools(server, monkeypatch, tmp_path / "out", place)
    said, = _said(verdict)
    assert _said(answer) == [said] and said.startswith("'c/lfo1': bias ("), said


@needs_kb
@BOTH_MODES
def test_a_list_is_judged_by_its_components(server, tmp_path, monkeypatch, mode):
    """A list is split into its fields by the rule the build splits it by, which asks for the
    operator too: ``menu_values.component_names``. A design with any list went through it."""
    design = {"operators": [
        _op("s1", "scurve", "CHOP", parameters={"fromrange": [0.2, {"expr": "me.digits"}]}),
        _op("n1", "noise", "TOP", parameters={"t": [1, 2, 3], "resolution": [64, 32]})]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert _said(verdict) == _said(answer) == [
        "'s1': fromrange1 (0.2) and fromrange2 (an expression) have no effect. TouchDesigner has "
        "them switched off without a wire on the first input. They count with one."]
    assert {"tx 0 1", "ty 0 2", "tz 0 3", "resolutionw 0 64"} <= set(parms["n1"])


@needs_kb
@BOTH_MODES
def test_one_value_for_several_parameters_is_judged_for_each(server, tmp_path, monkeypatch, mode):
    """``"s": 2`` is written for ``sx``, ``sy`` and ``sz`` (ticket 248), so it is named as
    those are. One value that no build writes (``t`` of a TOP) is not judged."""
    def through(name, **params):
        design = {"operators": [_op("p1", "primitive", "SOP", parameters=params),
                                _op("n1", "noise", "TOP", parameters={"t": 0.5})]}
        verdict, answer, parms = _through_the_tools(
            server, monkeypatch, tmp_path / name, design, mode)
        assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
        assert {"sx 0 2", "sy 0 2", "sz 0 2"} <= set(parms["p1"])
        assert _said(verdict) == _said(answer)
        return _said(verdict)

    assert through("one", s=2) == through("each", sx=2, sy=2, sz=2) == [
        "'p1': sx (2), sy (2) and sz (2) have no effect. TouchDesigner has them switched off "
        "while doxform is left out (off). They count with doxform on."]
    assert through("on", s=2, doxform=True) == []


@needs_kb
def test_a_way_of_giving_a_value_that_is_not_known_here_is_left_out(monkeypatch):
    """``menu_values`` may learn another kind of entry, whose value is no list. The rule reads
    the kinds it knows, and what else the design gives is judged as before."""
    from core import menu_values
    own = menu_values.entries

    def with_one_more(*args, **kwargs):
        yield menu_values.Entry("a kind of tomorrow", "several", "", 0.5, False, ("bias", "phase"))
        yield from own(*args, **kwargs)

    design = {"operators": [_lfo(bias=0.75)]}
    before = _findings(design)
    assert len(before) == 1 and "bias (0.75)" in before[0]
    monkeypatch.setattr(menu_values, "entries", with_one_more)
    assert _findings(design) == before


@needs_kb
@pytest.mark.parametrize("name", ["offset", "Offset"])
def test_the_hint_is_left_out_where_the_design_follows_it_already(name):
    said, = _findings({"operators": [_lfo(bias=0.75, **{name: 0.5})]})
    assert said.startswith("'lfo1': bias (0.75) has no effect.") and HINT not in said


@needs_kb
def test_a_hint_names_a_parameter_of_the_same_operator_that_is_never_off():
    from core import menu_index, switched_off
    kb = json.loads((_REPO_ROOT / "KB" / "operators.json").read_text(encoding="utf-8"))
    codes = {}
    for op in kb["operators"]:
        codes.setdefault(menu_index.entry_key(op), set()).update(
            p.get("code") for p in op.get("parameters") or [])
    for (token, lost), (instead, sentence) in switched_off.HINTS.items():
        entry = _data()["operators"][token]
        assert lost in switched_off.reading()[token] and instead in codes[token]
        assert instead not in switched_off.reading()[token]
        assert instead not in entry.get("no_single_setting", []) and instead in sentence


# ---------------------------------------------------------------------------
# Nothing is said
# ---------------------------------------------------------------------------
QUIET = {
    "the switch is set": _lfo(bias=0.75, wavetype="tri"),
    "the switch is set by its label": _lfo(bias=0.75, wavetype="Triangle"),
    "the switch in another letter case": _lfo(bias=0.75, WaveType="square"),
    "the switch is on": _op("n1", "sopto", "CHOP", parameters={"attribscope": "N", "custom": 1}),
    "the switch is on, in a word": _op(
        "n1", "sopto", "CHOP", parameters={"attribscope": "N", "custom": "on"}),
    "the switch runs on an expression": _lfo(bias=0.75, wavetype={"expr": "me.name"}),
    "the switch listed as an expression": {**_lfo(bias=0.75),
                                           "expressions": {"wavetype": "me.name"}},
    "a word nobody knows, on the switch": _op("n1", "sopto", "CHOP", parameters={
        "attribscope": "N", "custom": {"raw": "maybe"}}),
    "the declared default": _lfo(bias=0),
    "the declared default, rounded as in a file": _op(
        "n1", "audiopara", "CHOP", parameters={"bandwidth3": 5.85}),
    "no single setting switches it on": _lfo(timeslice=True),
    "a numbered block": _op("n1", "attribute", "POP", parameters={
        "attr0name": "custom", "attr0customname": "Speed", "attr0numcomps": 3, "attr0value1": 2}),
    "the reading and the KB disagree about the switch": _op(
        "n1", "resample", "CHOP", parameters={"method": "samefreq"}),
    "a type that was not read": _op("n1", "webclient", "DAT", parameters={"url": "x"}),
    "what the build sets by itself": _op("n1", "sopto", "CHOP", parameters={"sop": "box1"}),
}


@needs_kb
@pytest.mark.parametrize("label", list(QUIET))
def test_nothing_is_said(server, tmp_path, monkeypatch, label):
    verdict, answer, _parms = _through_the_tools(server, monkeypatch, tmp_path / "out", {
        "operators": [_op("box1", "box", "SOP"), QUIET[label]]})
    assert _said(verdict) == _said(answer) == []


@needs_kb
def test_the_size_of_a_top_is_left_to_its_own_rule(server, tmp_path, monkeypatch):
    """Ticket 214 judges it by the sizes read, not by what is switched off."""
    design = {"operators": [_op("in1", "constant", "TOP"), _op("l1", "level", "TOP", inputs=[
        "in1"], parameters={"resolution": [64, 32], "outputresolution": "useinput"})]}
    verdict, answer, _parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(verdict) == _said(answer) == []


@needs_kb
def test_a_wire_on_the_first_input_can_be_the_switch(server, tmp_path, monkeypatch):
    """The threshold switch of a Trigger CHOP counts for a channel that comes in."""
    def design(wired):
        ops = [_op("lfo1", "lfo", "CHOP"), _op("t1", "trigger", "CHOP", parameters={
            "threshold": False})]
        return {"operators": ops, "connections": [{"from": "lfo1", "to": "t1"}] * wired}
    verdict, answer, _parms = _through_the_tools(server, monkeypatch, tmp_path / "a", design(0))
    said, = _said(verdict)
    assert _said(answer) == [said]
    assert said == ("'t1': threshold (false) has no effect. TouchDesigner has it switched off "
                    "without a wire on the first input. It counts with one.")
    verdict, answer, _parms = _through_the_tools(server, monkeypatch, tmp_path / "b", design(1))
    assert _said(verdict) == _said(answer) == []


@needs_kb
@pytest.mark.parametrize("filled", [
    {"palette": "bloom"}, {"external_tox": "parts/fx.tox"}], ids=["palette", "external"])
def test_a_component_that_is_loaded_is_not_judged(filled):
    """Its own file says how its switches stand."""
    lost = {"instancetx": "tx"}
    plain = _op("g1", "geo", "COMP", parameters=lost)
    said, = _findings({"operators": [plain]})
    assert said.startswith("'g1': instancetx") and "instancing" in said
    assert _findings({"operators": [{**plain, **filled}]}) == []
    for name in ("externaltox", "clone"):
        given = {**plain, "parameters": {**lost, name: "x"}}
        assert _findings({"operators": [given]}) == []


def test_without_a_knowledge_base_nothing_is_said(monkeypatch):
    from core import param_names

    def none():
        raise OSError("no KB")
    monkeypatch.setattr(param_names, "load_kb", none)
    assert _findings({"operators": [_lfo(bias=0.75)]}) == []


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------
def _data():
    return json.loads(DATA.read_text(encoding="utf-8"))


def test_the_data_holds_names_and_words_only():
    data = _data()
    assert data["td_build"] == "099.2025.33550" and len(data["operators"]) == 455
    for token, entry in data["operators"].items():
        assert set(entry) <= {"on_with", "no_single_setting"} and ":" in token, token
        seen = [p for pars, _on in entry.get("on_with", []) for p in pars]
        assert len(seen + entry.get("no_single_setting", [])) == len(
            set(seen) | set(entry.get("no_single_setting", []))), token
        for pars, on in entry.get("on_with", []):
            assert pars and on, token
            for switch, words in on.items():
                assert words and switch not in pars, (token, switch)
                assert all(isinstance(w, (bool, str)) for w in words), (token, switch)


def test_what_a_build_sets_by_itself_switches_nothing_but_a_size():
    """``design_parts.writer_params`` sets these where the design gives no value. The rule does
    not ask for them, so none may be the switch of a parameter it judges."""
    set_by_the_build = {"outputresolution", "attribscope", "outputattrs"}
    hang_on_them = {p for entry in _data()["operators"].values()
                    for pars, on in entry.get("on_with", []) if set_by_the_build & set(on)
                    for p in pars}
    assert hang_on_them == {"resolutionw", "resolutionh"}


@needs_kb
def test_no_word_in_the_data_comes_from_a_menu_a_machine_fills():
    """Pull request 103's rule: no name of a device, a font or an address in a tracked file."""
    from core import menu_index
    from kb_build import machine_menus
    kb = json.loads((_REPO_ROOT / "KB" / "operators.json").read_text(encoding="utf-8"))
    records = {}
    for op in sorted(kb["operators"], key=lambda op: not op.get("build_token")):
        for p in op.get("parameters") or []:
            records.setdefault((menu_index.entry_key(op), p.get("code")), p)
    checked = 0
    for token, entry in _data()["operators"].items():
        for _pars, on in entry.get("on_with", []):
            for switch, words in on.items():
                record = records.get((token, switch)) or {}
                for word in words:
                    if isinstance(word, str):
                        checked += 1
                        assert not machine_menus.is_machine_menu(record), (token, switch)
                        assert not machine_menus.machine_shape(word), (token, switch)
    assert checked > 1000
