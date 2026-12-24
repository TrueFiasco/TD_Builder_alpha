"""Ticket 257: inside a component an operator without a family was guessed, and nobody was told.

At the top level both tools refuse an operator that names no family. Inside a component
a fixed table of words decided (``null`` a CHOP, ``noise`` and ``out`` TOPs, ``text`` a
DAT), then the name of the component (``audio`` in it made a CHOP of any other word), then
TOP; only the server's log said so. ``noise``, ``null``, ``out`` in a row became a Noise
TOP, a Null CHOP and an Out TOP, and ``text`` with a ``text`` parameter an empty Text DAT.
A ``containers`` entry, a component by its place, got the same guess: ``"type": "null"``
became a Null CHOP with a camera inside it.

Now (``core/op_types.py``, beside ``in_family`` and ``type_judged``):

  a word more than one family has     is built as the builder takes it, and both tools say
  (``families_to_choose``)            which family that is and which others there are, in
                                      one sentence at every depth (``guessed_family``).
                                      Whether it is refused instead, in the top level's
                                      sentence (``no_family``), is the owner's decision:
                                      ``design_parts.REFUSE_A_GUESS``, tested both ways
  a word one family has               is that family's operator wherever it stands
                                      (``timer`` is the Timer CHOP in any component)
  a word the KB does not have         TOP, as before, and the type check refuses it
  the component's name                decides nothing
  a ``containers`` entry              a component: its word with the family COMP unless it
                                      names another (``null`` is the Null COMP); a word no
                                      component has (``noise``) is refused
  a wire between two families         says which family was guessed

KB-free: the resolver gets a KB of a few operators. Both tools on the real KB:
``test_inner_operator_family_both_tools.py``.
"""
import copy
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402
from core import design_parts as parts  # noqa: E402
from core import op_types  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

# (FAMILY, a name the design may give) -> the token TouchDesigner writes
_KB = {
    ("CHOP", "null"): "CHOP:null", ("TOP", "null"): "TOP:null", ("COMP", "null"): "COMP:null",
    ("CHOP", "noise"): "CHOP:noise", ("TOP", "noise"): "TOP:noise",
    ("CHOP", "out"): "CHOP:out", ("TOP", "out"): "TOP:out",
    ("DAT", "text"): "DAT:text", ("TOP", "text"): "TOP:text", ("COMP", "text"): "COMP:text",
    ("CHOP", "speed"): "CHOP:speed", ("CHOP", "timer"): "CHOP:timer",
    ("TOP", "ramp"): "TOP:ramp",
    ("COMP", "base"): "COMP:base", ("COMP", "container"): "COMP:container",
    ("COMP", "camera"): "COMP:cam", ("COMP", "cam"): "COMP:cam",
    ("COMP", "geometry"): "COMP:geo", ("COMP", "geo"): "COMP:geo",
}


@pytest.fixture
def kb(monkeypatch):
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", dict(_KB))


@pytest.fixture
def refused(monkeypatch):
    """The other answer to the owner's question: a guess is refused."""
    monkeypatch.setattr(parts, "REFUSE_A_GUESS", True)


NULL_FAMILIES = ("CHOP", "TOP", "COMP")


def _null(name="null1", **kw):
    return {"name": name, "type": "null", **kw}


def _base(*kids, name="c", key="operators"):
    return {"name": name, "type": "base", "family": "COMP", key: list(kids)}


# ---------------------------------------------------------------------------
# The rule, in core/op_types.py
# ---------------------------------------------------------------------------
def test_the_families_of_a_word_are_the_kbs(kb):
    assert op_types.families_of("null") == ("CHOP", "TOP", "COMP")
    assert op_types.families_of("Noise") == ("CHOP", "TOP")
    assert op_types.families_of("timer") == ("CHOP",)
    assert op_types.families_of("cam") == op_types.families_of("camera") == ("COMP",)
    assert op_types.families_of("madeup") == ()


def test_without_the_kb_no_word_has_a_family(monkeypatch):
    monkeypatch.setattr(op_types, "load_build_token_index", lambda: {})
    assert op_types.families_of("null") == ()
    assert op_types.families_to_choose("null") == ()


@pytest.mark.parametrize("kind, family, stated", [
    ("noise", None, ""), ("noise", "", ""), ("noise", "  ", ""),
    ("noise", "TOP", "TOP"), ("noise", "top", "TOP"),
    ("TOP:noise", None, "TOP"), ("top:noise", None, "TOP"),
    ("noiseTOP", None, "TOP"), ("noisetop", None, "TOP"), ("noise_top", None, "TOP"),
    ("XYZ:noise", None, "XYZ"),       # no family: the check that refuses it names it
])
def test_a_family_is_stated_in_any_of_the_three_ways(kind, family, stated):
    assert op_types.stated_family(kind, family) == stated


def test_a_word_more_than_one_family_has_needs_its_family(kb):
    assert op_types.families_to_choose("null") == ("CHOP", "TOP", "COMP")
    assert op_types.families_to_choose("noise") == ("CHOP", "TOP")
    for given in (("noise", "TOP"), ("TOP:noise", None), ("noiseTOP", None)):
        assert op_types.families_to_choose(*given) == ()
    assert op_types.families_to_choose("timer") == ()        # one family has it
    assert op_types.families_to_choose("madeup") == ()       # none: the type check's


@pytest.mark.parametrize("path", ["", "project1", "project1/c", "project1/audio_in",
                                  "project1/visuals", "project1/my_audio/x"])
def test_a_word_one_family_has_is_that_operator_in_any_component(kb, path):
    """``timer`` was a TOP (which does not exist) in any component but one whose name
    holds "audio"."""
    assert op_types.resolve("timer", path) == "CHOP:timer"
    assert op_types.resolve("speed", path) == "CHOP:speed"
    assert op_types.resolve("camera", path) == "COMP:cam"


@pytest.mark.parametrize("path", ["project1/audio_in", "project1/AudioFX",
                                  "project1/visuals", "project1/particle_core"])
def test_the_components_name_decides_nothing(kb, path):
    """A word nobody places is a TOP everywhere: the type check refuses it as a type
    no operator has. It was a CHOP in a component whose name held "audio"."""
    assert op_types.resolve("madeup", path) == "TOP:madeup"
    assert op_types.resolve("XYZ:noise", path) == "TOP:XYZ:noise"


# ---------------------------------------------------------------------------
# Said at every level, in one sentence; refused in the top level's, if the owner says so
# ---------------------------------------------------------------------------
PLACES = {
    # where the design lists it -> (the design, the place its sentence names)
    "one level down": ({"operators": [_base(_null())]}, "operators[0].operators[0]"),
    "two levels down": ({"operators": [_base(_base(_null(), name="d"))]},
                        "operators[0].operators[0].operators[0]"),
    "under children": ({"operators": [_base(_null(), key="children")]},
                       "operators[0].children[0]"),
    "under network": ({"operators": [{"name": "c", "type": "base", "family": "COMP",
                                      "network": {"operators": [_null()]}}]},
                      "operators[0].network.operators[0]"),
    "in a containers entry": ({"containers": [{"name": "k", "operators": [_null()]}]},
                              "containers[0].operators[0]"),
    "in an entry in an entry": (
        {"containers": [{"name": "k", "containers": [{"name": "m", "operators": [_null()]}]}]},
        "containers[0].containers[0].operators[0]"),
}


def _top_level_sentence():
    """What td_validate says of the same operator at the top level (the shared sentence:
    ``test_the_top_levels_sentence_is_the_one_shared`` checks it with the KB)."""
    return parts.no_family("operators[0] ('null1')")


def test_a_guess_is_said_until_the_owner_rules():
    """The owner decides whether a guessed family is refused (ticket 257). Until then it is
    built and said: their answer is this line and this test."""
    assert parts.REFUSE_A_GUESS is False


@pytest.mark.requires_kb      # td_validate's converter reads the operator registry
def test_the_top_levels_sentence_is_the_one_shared():
    said = FormatConverter()._type_problem(_null(), "operators[0]")
    assert said == _top_level_sentence()


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("place", list(PLACES))
def test_a_guess_is_said_in_one_sentence_at_every_level(kb, place, tox):
    design, where = PLACES[place]
    settled = parts.settle(copy.deepcopy(design), as_tox=tox)
    assert settled.problems == []
    label = f"{where} ('null1')"
    assert settled.guesses == [parts.guessed_family(label, "null", "CHOP:null", NULL_FAMILIES)]
    assert settled.guesses[0].replace(label, "") == parts.guessed_family(
        "X", "null", "CHOP:null", NULL_FAMILIES).replace("X", "", 1)


def test_the_sentence_names_the_family_taken_and_the_others():
    said = parts.guessed_family("operators[0].operators[0] ('null1')", "null", "CHOP:null",
                                NULL_FAMILIES)
    assert said == ("operators[0].operators[0] ('null1'): 'null' names no family, and there "
                    "is a CHOP, TOP or COMP of that name: it is built as CHOP:null. Give its "
                    "family if that is not the one, e.g. \"type\": \"TOP:null\".")


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("place", list(PLACES))
def test_with_the_refusal_a_guess_is_refused_at_every_level(kb, refused, place, tox):
    design, where = PLACES[place]
    settled = parts.settle(copy.deepcopy(design), as_tox=tox)
    said = parts.no_family(f"{where} ('null1')")
    assert said in settled.problems and settled.guesses == [], settled.problems
    top = _top_level_sentence()
    assert said.replace(f"{where} ('null1')", "") == top.replace("operators[0] ('null1')", "")


def test_the_top_level_is_left_to_its_own_check(kb):
    """At the top level td_validate's check of a type has the sentence (a refusal); the
    parts check says nothing of it."""
    settled = parts.settle({"operators": [_null()]})
    assert settled.guesses == []
    assert not any("has no operator family" in p for p in settled.problems)


def test_a_family_in_any_form_is_enough(kb):
    for kid in ({"name": "n", "type": "null", "family": "TOP"}, {"name": "n", "type": "TOP:null"},
                {"name": "n", "type": "nullTOP"}, {"name": "n", "type": "timer"},
                {"name": "n", "type": "camera"}):
        settled = parts.settle({"operators": [_base(kid)]})
        assert (settled.problems, settled.guesses) == ([], []), kid


def _in_a_row():
    """The row of ticket 175 (R109): noise, null, out, wired, inside a component."""
    fx = _base({"name": "noise1", "type": "noise"}, _null(), {"name": "out1", "type": "out"})
    fx["connections"] = [{"from": "noise1", "to": "null1"}, {"from": "null1", "to": "out1"}]
    return {"operators": [fx]}


def test_the_three_in_a_row_are_three_guesses(kb):
    settled = parts.settle(_in_a_row())
    assert settled.problems == []
    assert [g.split(":")[0] for g in settled.guesses] == [
        f"operators[0].operators[{i}] ('{n}')" for i, n in enumerate(("noise1", "null1", "out1"))]


def test_with_the_refusal_the_three_are_three_sentences(kb, refused):
    assert parts.settle(_in_a_row()).problems == [
        parts.no_family(f"operators[0].operators[{i}] ('{n}')")
        for i, n in enumerate(("noise1", "null1", "out1"))]


def test_a_wire_between_two_families_says_the_family_was_guessed(kb):
    """Since pull request 305 the wire from the Noise TOP into the Null CHOP is refused, in
    a sentence that spoke of a family the design never named."""
    from core import wires
    misfits = []
    wires.design_wire_problems(_in_a_row(), misfits=misfits)
    said = [m["sentence"] for m in misfits]
    assert said and all("a guess" in s for s in said), said
    assert said[0].startswith("Cannot connect TOP to CHOP: 'c/noise1' (TOP, a guess) feeds "
                              "'c/null1' (CHOP, a guess). A family marked a guess is the "
                              "builder's: the design names none. Give it, e.g. "
                              "\"type\": \"TOP:null\"; otherwise connect TOP -> TOP"), said[0]


def test_the_example_names_an_operator_there_is(kb):
    """A Math CHOP into a Text DAT, both guessed: there is no Text CHOP and no Math DAT, so
    the sentence gives no example rather than a type no operator has."""
    from core import wires
    said = wires.two_families(("CHOP", "'m' (CHOP, a guess)", "math"),
                              ("DAT", "'t' (DAT, a guess)", "text"))
    assert "Give it; otherwise connect CHOP -> CHOP" in said, said
    said = wires.two_families(("TOP", "'n' (TOP, a guess)", "noise"),
                              ("CHOP", "'c' (CHOP)", ""))
    assert 'Give it, e.g. "type": "CHOP:noise"' in said, said


def test_a_wire_between_two_stated_families_says_no_guess(kb):
    from core import wires
    design = _in_a_row()
    for op in design["operators"][0]["operators"]:
        op["family"] = "CHOP" if op["name"] == "null1" else "TOP"
    misfits = []
    wires.design_wire_problems(design, misfits=misfits)
    assert misfits and not any("guess" in m["sentence"] for m in misfits)


def test_an_operator_that_lists_an_inside_says_its_family_is_a_guess(kb):
    problems = parts.settle({"operators": [_base(_null(operators=[
        {"name": "cam1", "type": "camera"}]))]}).problems
    assert any("'null1' is a CHOP:null (a guess: it names no family), not a component" in p
               for p in problems), problems


def test_with_the_refusal_an_inside_is_not_called_a_guessed_family(kb, refused):
    problems = parts.settle({"operators": [_base(_null(operators=[
        {"name": "cam1", "type": "camera"}]))]}).problems
    assert parts.no_family("operators[0].operators[0] ('null1')") in problems
    assert not any("CHOP:null" in p for p in problems), problems


# ---------------------------------------------------------------------------
# A containers entry is a component
# ---------------------------------------------------------------------------
def _rig(kind="null", **kw):
    entry = {"name": "rig", "operators": [{"name": "cam1", "type": "camera", "family": "COMP"}]}
    if kind is not None:
        entry["type"] = kind
    entry.update(kw)
    return entry


ENTRIES = {
    "at the top level": ({"containers": [_rig()]}, "rig"),
    "inside an entry": ({"containers": [{"name": "k", "containers": [_rig()]}]}, "k/rig"),
    "with nothing inside": ({"containers": [{"name": "rig", "type": "null"}]}, "rig"),
}


@pytest.mark.parametrize("place", list(ENTRIES))
def test_a_containers_entry_takes_the_components_word(kb, place):
    design, path = ENTRIES[place]
    tokens = {n.rel_path: n.token for n in reader.read(copy.deepcopy(design)).walk()}
    assert tokens[path] == "COMP:null"
    assert parts.settle(copy.deepcopy(design)).problems == []


@pytest.mark.parametrize("entry, token", [
    (_rig(None), "COMP:container"),                       # no type: a Container COMP
    (_rig("geometry"), "COMP:geo"),
    (_rig("null", family="TOP"), "TOP:null"),             # a family it names stands
    (_rig("TOP:null"), "TOP:null"),
])
def test_an_entry_that_names_its_family_or_no_type(kb, entry, token):
    tree = reader.read({"containers": [entry]})
    assert {n.rel_path: n.token for n in tree.walk()}["rig"] == token


def test_an_entry_joined_with_an_operator_keeps_the_operators_type(kb):
    design = {"operators": [{"name": "rig", "type": "geometry", "family": "COMP"}],
              "containers": [{"name": "rig", "operators": [{"name": "cam1", "type": "camera"}]}]}
    joined = reader.joined(design)[0]
    assert {n.rel_path: n.token for n in reader.read(joined).walk()}["rig"] == "COMP:geo"


def test_an_entry_whose_word_no_component_has_is_refused(kb):
    """``noise`` is no component: the entry is refused, in words that name no family the
    design never gave."""
    problems = parts.settle({"containers": [_rig("noise")]}).problems
    assert len(problems) == 1, problems
    said = problems[0]
    assert said.startswith("containers[0] ('rig')")
    assert "'noise'" in said and "no component" in said and "'cam1'" in said
    assert "COMP:noise" not in said and "TOP:noise" not in said
    alone = parts.settle({"containers": [{"name": "rig", "type": "noise"}]}).problems
    assert len(alone) == 1 and "'cam1'" not in alone[0], alone


# ---------------------------------------------------------------------------
# Both builders, without the server
# ---------------------------------------------------------------------------
def _builder(tmp_path, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
    return b


def _build(tmp_path, design, tox):
    b = _builder(tmp_path, tox)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return {f.relative_to(Path(b.project_dir)).as_posix(): f.read_text(
        encoding="utf-8").split("\n")[0].split()[0] for f in Path(b.project_dir).rglob("*.n")}


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("place", list(PLACES))
def test_both_builders_build_the_guess_and_say_it(kb, tmp_path, place, tox):
    design, where = PLACES[place]
    b = _builder(tmp_path, tox)
    b.build_tox(copy.deepcopy(design), "p") if tox else b.build_from_design(
        copy.deepcopy(design), "p")
    assert parts.guessed_family(f"{where} ('null1')", "null", "CHOP:null",
                                NULL_FAMILIES) in b.build_warnings
    written = [f.read_text(encoding="utf-8").split()[0]
               for f in Path(b.project_dir).rglob("null1.n")]
    assert written == ["CHOP:null"]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("place", list(PLACES))
def test_with_the_refusal_both_builders_refuse_it_at_every_level(kb, refused, tmp_path,
                                                                  place, tox):
    design, where = PLACES[place]
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, tox)
    assert parts.no_family(f"{where} ('null1')") in str(stopped.value)


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_refuse_the_wire_and_say_the_family_was_guessed(kb, tmp_path, tox):
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, _in_a_row(), tox)
    assert "Cannot connect TOP to CHOP" in str(stopped.value)
    assert "(CHOP, a guess)" in str(stopped.value)


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_write_the_entry_as_the_null_comp(kb, tmp_path, tox):
    tokens = _build(tmp_path, {"containers": [_rig()]}, tox)
    assert [t for path, t in tokens.items() if path.endswith("/rig.n")] == ["COMP:null"]
    assert [t for path, t in tokens.items() if path.endswith("/rig/cam1.n")] == ["COMP:cam"]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_refuse_an_entry_no_component_has(kb, tmp_path, tox):
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, {"containers": [_rig("noise")]}, tox)
    assert "no component" in str(stopped.value)


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("name", ["audio_in", "visuals"])
def test_both_builders_write_the_one_familys_operator_whatever_the_component(
        kb, tmp_path, name, tox):
    tokens = _build(tmp_path, {"containers": [{"name": name, "operators": [
        {"name": "t1", "type": "timer"}, {"name": "r1", "type": "ramp"}]}]}, tox)
    written = {Path(p).stem: t for p, t in tokens.items() if f"/{name}/" in p}
    assert (written["t1"], written["r1"]) == ("CHOP:timer", "TOP:ramp")
