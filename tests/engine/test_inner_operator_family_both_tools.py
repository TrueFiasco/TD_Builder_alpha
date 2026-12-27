"""Ticket 257 in both tools, on the real KB: td_validate and td_build_project (.toe and .tox).

The rows of the ticket (ticket 175's findings R109, R05, R162) and the same operator at
the top level (refused, as before), one and two levels down and in a ``containers`` entry:
one sentence at every level below the top, in both tools, and the same tokens written. The
rule itself, KB-free: ``test_inner_operator_family.py``.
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

pytestmark = pytest.mark.requires_kb

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design_parts as parts  # noqa: E402
from core import family_guess as fg  # noqa: E402
from core import op_types  # noqa: E402

MODES = ("toe", "tox")


def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


def _build(server, tmp_path, design, mode):
    """td_build_project's answer and {path below the project: first line of the .n file}.
    The collapse step, which needs TouchDesigner's file tool, writes a placeholder."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    out = tmp_path / mode
    try:
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(out), "mode": mode}))[0].text)
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep
    root = next(out.glob("p.*.dir"), None)
    tokens = {} if root is None else {
        f.relative_to(root).with_suffix("").as_posix().split("/", 1)[-1]:
            f.read_text(encoding="utf-8").split("\n")[0].strip() for f in root.rglob("*.n")}
    return answer, tokens


def _errors(answer):
    return [e["message"] for e in answer.get("errors", [])]


def _warnings(answer):
    """td_validate's warnings of a guessed family (code FAMILY_GUESSED in its stage)."""
    return [w["message"] for w in answer.get("warnings", []) if "names no family" in w["message"]]


def _both_refuse(server, tmp_path, design, sentences):
    """td_validate refuses ``design`` with exactly ``sentences``, and both builds with
    them and the hint to give the family."""
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    assert _errors(verdict) == sentences, _errors(verdict)
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "ERROR", (mode, answer)
        assert answer["message"] == " ".join(sentences), (mode, answer["message"])
        assert "Give the family" in answer["hint"], (mode, answer)
        assert "Cannot connect" not in json.dumps(answer), (mode, answer)
        assert tokens == {}, (mode, tokens)            # nothing is written


def _both_say(server, tmp_path, design, guesses, written):
    """td_validate calls ``design`` valid and warns with exactly ``guesses``; both builds
    write it with the tokens ``written`` ({path below the project: token}) and warn with
    the same sentences."""
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _errors(verdict)
    assert _warnings(verdict) == guesses, verdict.get("warnings")
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "SUCCESS", (mode, answer)
        assert [w for w in answer.get("warnings", []) if w in guesses] == guesses, (mode, answer)
        assert {p: tokens[p] for p in written} == written, (mode, tokens)


def _guess(label, word, token, *how, **kw):
    """The sentence of an operator whose family was guessed (core/family_guess.py)."""
    return fg.said(label, word, op_types.families_of(word), token, *how, **kw)


def _base(*kids, name="fx"):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(kids)}


# ---------------------------------------------------------------------------
# The rows of the ticket
# ---------------------------------------------------------------------------
def _in_a_row():
    fx = _base({"name": "noise1", "type": "noise"}, {"name": "null1", "type": "null"},
               {"name": "out1", "type": "out"})
    fx["connections"] = [{"from": "noise1", "to": "null1"}, {"from": "null1", "to": "out1"}]
    return {"operators": [fx]}


def test_noise_null_out_in_a_row(server, tmp_path):
    """R109: a Noise TOP, a Null CHOP and an Out TOP, whose two wires both tools refused
    since pull request 305. Now ``noise1`` is the builder's TOP, ``null1`` takes the family
    of the wire from it and ``out1`` of the wire from ``null1``: all three TOPs, wired."""
    _both_say(server, tmp_path, _in_a_row(), [
        _guess("operators[0].operators[0] ('noise1')", "noise", "TOP:noise",
               connected=("fx/null1",)),
        _guess("operators[0].operators[1] ('null1')", "null", "TOP:null", fg.WIRE,
               "fx/noise1", False, ("fx/noise1", "fx/out1")),
        _guess("operators[0].operators[2] ('out1')", "out", "TOP:out", fg.WIRE, "fx/null1",
               False, ("fx/null1",))],
        {"fx/noise1": "TOP:noise", "fx/null1": "TOP:null", "fx/out1": "TOP:out"})


def test_a_text_inside_a_component(server, tmp_path):
    """R109: an empty Text DAT with a line ``text 0 Hello``, and nobody said it."""
    _both_say(server, tmp_path, {"operators": [_base(
        {"name": "title", "type": "text", "parameters": {"text": "Hello"}})]},
        [_guess("operators[0].operators[0] ('title')", "text", "DAT:text")],
        {"fx/title": "DAT:text"})


def _r05(name):
    return {"containers": [{"name": name, "operators": [
        {"name": "noise1", "type": "noise"}, {"name": "ramp1", "type": "ramp"},
        {"name": "comp1", "type": "comp"}],
        "connections": [{"from": "noise1", "to": "comp1"}, {"from": "ramp1", "to": "comp1"}]}]}


@pytest.mark.parametrize("name", ["visuals", "audio_visuals"])
def test_r05_takes_the_family_of_the_wires(server, tmp_path, name):
    """R05: ``comp1`` takes the family of the wire from ``ramp1`` (a TOP), and ``noise1``
    of its wire to ``comp1``. In ``audio_visuals`` the component's name made both CHOPs on
    ``main``, and the two wires from the TOPs were refused; in ``visuals`` the same TOPs as
    on ``main``, now said."""
    _both_say(server, tmp_path, _r05(name), [
        _guess("containers[0].operators[0] ('noise1')", "noise", "TOP:noise", fg.WIRE,
               f"{name}/comp1", True, (f"{name}/comp1",)),
        _guess("containers[0].operators[2] ('comp1')", "comp", "TOP:comp", fg.WIRE,
               f"{name}/ramp1", False, (f"{name}/noise1", f"{name}/ramp1"))],
        {f"{name}/noise1": "TOP:noise", f"{name}/comp1": "TOP:comp"})


def test_a_word_in_an_audio_component_takes_the_chop_it_is_wired_to(server, tmp_path):
    """``trail`` fed by an Audio File In CHOP in ``audio_fx`` is the Trail CHOP, as on
    ``main``, now by its wire (the review's design)."""
    design = {"operators": [{"name": "audio_fx", "type": "base", "family": "COMP", "operators": [
        {"name": "a", "type": "audiofilein", "family": "CHOP"}, {"name": "x", "type": "trail"},
        {"name": "z", "type": "null", "family": "CHOP"}],
        "connections": [{"from": "a", "to": "x"}, {"from": "x", "to": "z"}]}]}
    _both_say(server, tmp_path, design, [
        _guess("operators[0].operators[1] ('x')", "trail", "CHOP:trail", fg.WIRE, "audio_fx/a",
               False, ("audio_fx/a", "audio_fx/z"))],
        {"audio_fx/x": "CHOP:trail"})


def test_a_wire_of_another_family_is_left_out_and_said(server, tmp_path):
    """A Text fed by a Math CHOP: there is no Text CHOP. Both tools refused the wire; now
    the Text is the builder's DAT, the wire is left out of the build, and both say so."""
    design = {"operators": [_base({"name": "m", "type": "math", "family": "CHOP"},
                                  {"name": "t", "type": "text"})]}
    design["operators"][0]["connections"] = [{"from": "m", "to": "t"}]
    said = _guess("operators[0].operators[1] ('t')", "text", "DAT:text", unconnected=(
        ("fx/m", "that is a CHOP, and there is no CHOP called 'text'"),))
    _both_say(server, tmp_path, design, [said], {"fx/t": "DAT:text"})


def test_a_wire_on_an_input_the_operator_has_not_is_left_out_and_said(server, tmp_path):
    """A Null fed by two TOPs: the Null TOP has one input. Both tools refused the second."""
    design = {"operators": [_base({"name": "a", "type": "noise", "family": "TOP"},
                                  {"name": "b", "type": "ramp", "family": "TOP"},
                                  {"name": "n", "type": "null"})]}
    design["operators"][0]["connections"] = [{"from": "a", "to": "n"}, {"from": "b", "to": "n"}]
    said = _guess("operators[0].operators[2] ('n')", "null", "TOP:null", fg.WIRE, "fx/a",
                  False, ("fx/a",), (("fx/b", "TOP:null has 1 input, and the wire is on "
                                              "input 2"),))
    _both_say(server, tmp_path, design, [said], {"fx/n": "TOP:null"})


def test_a_conversion_operator_gives_the_family_it_reads(server, tmp_path):
    """A Null into a CHOP to TOP is the Null CHOP the CHOP to TOP reads, not a TOP."""
    design = {"operators": [_base({"name": "n", "type": "null"},
                                  {"name": "c", "type": "choptotop", "family": "TOP"})]}
    design["operators"][0]["connections"] = [{"from": "n", "to": "c"}]
    said = _guess("operators[0].operators[0] ('n')", "null", "CHOP:null", fg.WIRE, "fx/c",
                  True, ("fx/c",))
    _both_say(server, tmp_path, design, [said], {"fx/n": "CHOP:null"})


def test_without_a_wire_the_operator_before_it_decides(server, tmp_path):
    design = {"operators": [_base({"name": "r", "type": "ramp", "family": "TOP"},
                                  {"name": "n", "type": "null"})]}
    _both_say(server, tmp_path, design, [_guess(
        "operators[0].operators[1] ('n')", "null", "TOP:null", fg.BEFORE, "fx/r")],
        {"fx/n": "TOP:null"})


@pytest.mark.parametrize("name", ["audio_in", "visuals", "c"])
def test_a_word_one_family_has_is_built_in_any_component(server, tmp_path, name):
    """``timer`` is the Timer CHOP wherever it stands; it was a CHOP only in a component
    whose name held "audio", and refused as a Timer TOP everywhere else."""
    design = {"containers": [{"name": name, "operators": [{"name": "t1", "type": "timer"}]}]}
    _both_say(server, tmp_path, design, [], {f"{name}/t1": "CHOP:timer"})


# ---------------------------------------------------------------------------
# A containers entry that lists something inside it is a component
# ---------------------------------------------------------------------------
def _rig(kind):
    return {"containers": [{"name": "rig", "type": kind, "parameters": {"ry": 30},
                            "operators": [{"name": "cam1", "type": "camera", "family": "COMP",
                                           "parameters": {"tz": 5}}]}]}


@pytest.mark.parametrize("word", ["null", "select", "table", "text", "glsl", "force",
                                  "opviewer", "sharedmemin", "sharedmemout"])
def test_an_entry_of_a_word_several_families_have_is_that_component(server, tmp_path, word):
    """R162: ``"type": "null"`` was a Null CHOP with the camera below it; the same for
    the eight other words some component has beside an operator of another family."""
    token = op_types.load_build_token_index()[("COMP", op_types.alnum(word))]
    design = _rig(word)
    if word != "null":
        design["containers"][0].pop("parameters")    # a parameter of the Null COMP only
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _errors(verdict)
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "SUCCESS", (mode, answer)
        assert (tokens["rig"], tokens["rig/cam1"]) == (token, "COMP:cam"), (mode, tokens)


@pytest.mark.parametrize("design, path", [
    ({"containers": [{"name": "b", "type": "button"}]}, "b"),
    ({"containers": [{"name": "c1", "operators": [{"name": "x1", "type": "slider"}]}]}, "c1/x1"),
], ids=["an entry", "in a component"])
def test_a_word_only_a_component_has_is_that_component(server, tmp_path, design, path):
    """The KB has the Button and Slider COMPs without a build token: ``button`` was the
    Button TOP, which does not exist, and both tools refused it. It is the Button COMP, by
    the type check's name of it, and nothing is said: no other family has the word."""
    word = "button" if "b" == path else "slider"
    assert op_types.families_of(word) == ("COMP",)
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _errors(verdict)
    assert _warnings(verdict) == []
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "SUCCESS", (mode, answer)
        assert tokens[path] == f"COMP:{word}", (mode, tokens)


def test_a_word_only_a_retired_type_has_is_refused_as_before(server, tmp_path):
    """``web``: the KB has the Web DAT, which TouchDesigner deprecated, and no other. In a
    component it stays the Web TOP that does not exist, refused as on ``main``: a guess
    never builds a retired type (ticket 278)."""
    assert op_types.families_of("web") == ("DAT",) and op_types.retired("DAT:web")
    design = {"operators": [_base({"name": "w", "type": "web"})]}
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    assert any("TOP:web" in e and "does not exist" in e for e in _errors(verdict)), _errors(verdict)
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "ERROR" and "TOP:web" in answer["message"], (mode, answer)


def test_an_entry_with_nothing_inside_is_built_as_before_and_said(server, tmp_path):
    """``"type": "select"`` with nothing inside it and the parameter ``chop`` is the Select
    CHOP ``main`` builds, with the same warning of the name it finds no operator for; the
    guess is said too, the Select COMP the example."""
    design = {"containers": [{"name": "s", "type": "select", "parameters": {"chop": "x"}}]}
    families = op_types.families_to_choose("select")
    said = parts.guessed_family("containers[0] ('s')", "select", "CHOP:select", families, "COMP")
    assert said.endswith('e.g. "type": "COMP:select".'), said
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _errors(verdict)
    messages = [w["message"] for w in verdict["warnings"]]
    assert said in messages and any("finds no operator" in m for m in messages), messages
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "SUCCESS" and said in answer.get("warnings", []), (mode, answer)
        assert tokens["s"] == "CHOP:select", (mode, tokens)


@pytest.mark.parametrize("inside", [True, False])
def test_an_entry_whose_word_no_component_has_is_built_as_before_and_said(server, tmp_path,
                                                                          inside):
    """``"type": "noise"`` in ``containers`` is the Noise TOP ``main`` builds, and both tools
    say that an entry is meant to be a component. With something inside it both refuse it
    (pull request 258): a Noise TOP has no inside to hold it."""
    entry = {"name": "rig", "type": "noise"}
    if inside:
        entry["operators"] = [{"name": "cam1", "type": "camera", "family": "COMP"}]
        refused = ("what it lists inside it would not be built: 'cam1'")
        verdict = _validate(server, {"containers": [entry]})
        assert verdict["valid"] is False and any(refused in e for e in _errors(verdict)), \
            _errors(verdict)
        for mode in MODES:     # the answer shortens the sentence in its middle
            answer, _tokens = _build(server, tmp_path, {"containers": [entry]}, mode)
            assert answer.get("status") != "SUCCESS" and str(answer.get("message", "")).startswith(
                "'rig' gives \"type\": \"noise\" and no \"family\""), (mode, answer)
        return
    said = parts.no_component("containers[0] ('rig')", "noise", ("CHOP", "TOP", "SOP", "POP"),
                              "", "TOP:noise")
    verdict = _validate(server, {"containers": [entry]})
    assert verdict["valid"] is True, _errors(verdict)
    assert [w["message"] for w in verdict["warnings"] if "no component" in w["message"]] == [said]
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, {"containers": [entry]}, mode)
        assert answer["status"] == "SUCCESS" and said in answer.get("warnings", []), (mode, answer)
        assert tokens["rig"] == "TOP:noise", (mode, tokens)


def test_a_text_with_its_content_after_a_top_is_the_text_dat_it_was(server, tmp_path):
    """The corpus comparison of 25 December: the operator listed before it made such a
    ``text`` a Text TOP, which holds no text, and both tools refused a design ``main``
    builds. Its own text decides first."""
    design = {"operators": [_base({"name": "noise1", "type": "noise", "family": "TOP"},
                                  {"name": "notes", "type": "text", "content": "hello"})]}
    _both_say(server, tmp_path, design, [
        _guess("operators[0].operators[1] ('notes')", "text", "DAT:text", fg.OWN, "content")],
        {"fx/notes": "DAT:text"})


def test_both_tools_list_every_guessed_operator_with_the_family_taken(server, tmp_path):
    """The owner's addition: one list beside the warnings, the same in td_validate's answer
    and in both builds'; none when no family was guessed."""
    want = {"count": 3,
            "operators": {"fx/noise1": "TOP:noise", "fx/null1": "TOP:null", "fx/out1": "TOP:out"},
            "give": fg.GIVE_EVERY_FAMILY}
    assert _validate(server, _in_a_row())["families_guessed"] == want
    for mode in MODES:
        answer, _tokens = _build(server, tmp_path, _in_a_row(), mode)
        assert answer["status"] == "SUCCESS" and answer["families_guessed"] == want, (mode, answer)
    plain = {"operators": [_base({"name": "noise1", "type": "noise", "family": "TOP"})]}
    assert "families_guessed" not in _validate(server, plain)
    for mode in MODES:
        answer, _tokens = _build(server, tmp_path / "plain", plain, mode)
        assert answer["status"] == "SUCCESS" and "families_guessed" not in answer, (mode, answer)


def test_the_command_line_lists_them_as_the_tool_does(server, tmp_path, monkeypatch, capsys):
    """``td_validate.py --json`` (MCP/engine/cli) gives the same list as the tool."""
    import importlib
    cli = importlib.import_module("cli.td_validate")
    monkeypatch.setattr(cli, "build_validation_stack",
                        lambda: (None, server._converter, server._validator))
    path = tmp_path / "design.json"
    path.write_text(json.dumps(_in_a_row()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["td_validate.py", str(path), "--json"])
    capsys.readouterr()
    assert cli.main() == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["families_guessed"] == _validate(server, _in_a_row())["families_guessed"]
    assert answer["families_guessed"]["count"] == 3


def test_an_entry_without_a_type_is_a_container_comp(server, tmp_path):
    design = {"containers": [{"name": "box", "operators": [
        {"name": "n1", "type": "noise", "family": "TOP"}]}]}
    for mode in MODES:
        answer, tokens = _build(server, tmp_path, design, mode)
        assert answer["status"] == "SUCCESS" and tokens["box"] == "COMP:container", mode


# ---------------------------------------------------------------------------
# One sentence at every level
# ---------------------------------------------------------------------------
TOP_LEVEL = {"operators": [{"name": "null1", "type": "null"}]}
LEVELS = {
    "one level down": ({"operators": [_base({"name": "null1", "type": "null"})]},
                       "operators[0].operators[0]", "fx/null1"),
    "two levels down": ({"operators": [_base(_base({"name": "null1", "type": "null"},
                                                   name="d"))]},
                        "operators[0].operators[0].operators[0]", "fx/d/null1"),
    "in a containers entry": ({"containers": [{"name": "k", "operators": [
        {"name": "null1", "type": "null"}]}]}, "containers[0].operators[0]", "k/null1"),
}


def test_the_top_level_is_refused_as_before(server, tmp_path):
    _both_refuse(server, tmp_path, TOP_LEVEL, [parts.no_family("operators[0] ('null1')")])


@pytest.mark.parametrize("level", list(LEVELS))
def test_the_same_sentence_at_every_level(server, tmp_path, level):
    design, where, path = LEVELS[level]
    _both_say(server, tmp_path, design, [_guess(f"{where} ('null1')", "null", "CHOP:null")],
              {path: "CHOP:null"})


def test_the_tool_description_says_when_a_family_is_needed(server):
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    text = tools["td_build_project"].description
    assert "places the type itself" not in text
    assert "more than one family" in text and "containers" in text, text
    assert "family of an operator wired to it, else of the one listed just before it" in text
    assert "a top-level operator is refused" in text
