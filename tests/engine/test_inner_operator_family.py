"""Ticket 257: inside a component an operator without a family was guessed, and nobody was told.

At the top level both tools refuse an operator that names no family. Inside a component
a fixed table of words decided (``null`` a CHOP, ``noise`` and ``out`` TOPs, ``text`` a
DAT), then the name of the component (``audio`` in it made a CHOP of any other word), then
TOP; only the server's log said so. ``noise``, ``null``, ``out`` in a row became a Noise
TOP, a Null CHOP and an Out TOP, and both wires were refused; ``text`` with a ``text``
parameter an empty Text DAT. A ``containers`` entry, a component by its place, got the same
guess: ``"type": "null"`` became a Null CHOP with a camera inside it.

Now, by the owner's ruling of 24 December 2026 (``core/family_guess.py``):

  a word more than one family has     takes the family of the operator at the other end of
  inside a component                  one of its wires; else of the operator listed just
  (``families_to_choose``)            before it; else the builder's guess as before (the
                                      table, the component's name, TOP). Never refused:
                                      both tools say, in one sentence at every depth, the
                                      family, what it came from, the operators it is
                                      connected to and those it could not be connected to
                                      and why (``family_guess.said``); that wire is left out
  the top level                       refused, as before
  a word one family has               that operator in any component (``timer`` in a Base
                                      COMP is the Timer CHOP, not the Timer TOP that does
                                      not exist); a word the KB does not have: as before,
                                      and the type check refuses what is none
  a ``containers`` entry              the component of its word when the KB has one and it
                                      lists something inside it (``null`` is the Null COMP);
                                      else built as before, and said

KB-free: the resolver gets a KB of a few operators (and no inputs counted: an input the
operator does not have is the KB file's, ``test_inner_operator_family_both_tools.py``).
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
from core import family_guess as fg  # noqa: E402
from core import op_types  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

# (FAMILY, a name the design may give) -> the token TouchDesigner writes
_KB = {
    ("CHOP", "null"): "CHOP:null", ("TOP", "null"): "TOP:null", ("COMP", "null"): "COMP:null",
    ("CHOP", "noise"): "CHOP:noise", ("TOP", "noise"): "TOP:noise",
    ("CHOP", "out"): "CHOP:out", ("TOP", "out"): "TOP:out",
    ("DAT", "text"): "DAT:text", ("TOP", "text"): "TOP:text", ("COMP", "text"): "COMP:text",
    ("CHOP", "speed"): "CHOP:speed", ("CHOP", "timer"): "CHOP:timer",
    ("TOP", "ramp"): "TOP:ramp", ("CHOP", "comp"): "CHOP:comp", ("TOP", "comp"): "TOP:comp",
    ("COMP", "base"): "COMP:base", ("COMP", "container"): "COMP:container",
    ("COMP", "camera"): "COMP:cam", ("COMP", "cam"): "COMP:cam",
    ("COMP", "geometry"): "COMP:geo", ("COMP", "geo"): "COMP:geo",
}


@pytest.fixture
def kb(monkeypatch):
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", dict(_KB))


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


@pytest.mark.parametrize("path, family", [
    ("project1/audio_in", "CHOP"), ("project1/AudioFX", "CHOP"), ("project1/visuals", "TOP"),
    ("project1/particle_core", "TOP"), ("project1/c", "TOP")])
def test_the_components_name_guesses_as_before(kb, path, family):
    """A word nobody else places is guessed by the component's name, as before: a CHOP in
    one whose name holds "audio", else a TOP. The KB has none of these, and nothing changes
    for it."""
    assert op_types.resolve("madeup", path) == f"{family}:madeup"
    assert op_types.resolve("XYZ:noise", path) == f"{family}:XYZ:noise"


def test_an_empty_family_part_gives_an_example_of_a_type(kb):
    """``":noise"`` names no family: its example is ``"TOP:noise"``, not ``"TOP::noise"``."""
    said = fg.said("x", ":noise", ("CHOP", "TOP"), "CHOP:noise")
    assert said.endswith('family: "type": "CHOP:noise".'), said
    said = parts.guessed_family("x", ":noise", "CHOP:noise", ("CHOP", "TOP"), "TOP")
    assert said.endswith('e.g. "type": "TOP:noise".'), said
    alone = parts.no_component("x", ":noise", ("CHOP", "TOP"), "", "TOP:noise")
    assert alone.endswith('e.g. "type": "TOP:noise".'), alone
    settled = parts.settle({"operators": [_base({"name": "x1", "type": ":noise"})]})
    assert settled.guesses and "::" not in settled.guesses[0], settled.guesses
    assert settled.guesses[0].endswith('family: "type": "TOP:noise".'), settled.guesses
    from core import wires
    said = wires.two_families(("TOP", "'n' (TOP, a guess)", ":noise"),
                              ("CHOP", "'c' (CHOP)", ""))
    assert 'Give it, e.g. "type": "CHOP:noise"' in said, said


def test_a_retired_type_is_never_the_guess(kb, monkeypatch):
    """Ticket 278: TouchDesigner retired some operators. The one-family rule never picks
    one (a file with it can stop the script that loads it), and one it renamed or replaced
    is no family to choose from, nor an operator."""
    retired = {"CHOP:speed": op_types.Retired("Speed CHOP", "CHOP", "deprecated", None,
                                              None, None),
               "CHOP:noise": op_types.Retired("Noise CHOP", "CHOP", "renamed", "Noise X CHOP",
                                              None, None)}
    monkeypatch.setattr(op_types, "retired", retired.get)
    assert op_types.resolve("speed", "project1/c") == "TOP:speed"   # as on main: no operator
    assert op_types.families_of("speed") == ("CHOP",)               # deprecated: still made
    assert op_types.families_of("noise") == ("TOP",)
    assert not op_types.is_operator("CHOP:noise") and op_types.is_operator("TOP:noise")
    assert op_types.families_to_choose("noise") == ()


def test_a_guess_that_is_an_operator_is_kept(kb):
    """The KB has a Noise CHOP: ``noise`` in an audio component stays the CHOP the name
    gives, and elsewhere the TOP the table gives."""
    assert op_types.resolve("noise", "project1/audio_fx") == "TOP:noise"   # the table first
    assert op_types.resolve("out", "project1/audio_fx") == "TOP:out"
    assert op_types.resolve("speed", "project1/audio_fx") == "CHOP:speed"
    assert op_types.is_operator("CHOP:speed") and not op_types.is_operator("TOP:speed")


# ---------------------------------------------------------------------------
# Said at every level, in one sentence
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


def test_no_switch_refuses_a_guess():
    """The owner ruled (24 December 2026): a guessed family is never refused."""
    assert not hasattr(parts, "REFUSE_A_GUESS") and not hasattr(parts, "unplaced")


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
    assert settled.guesses == [fg.said(label, "null", NULL_FAMILIES, "CHOP:null")]
    assert settled.guesses[0].replace(label, "") == fg.said(
        "X", "null", NULL_FAMILIES, "CHOP:null").replace("X", "", 1)


def test_the_sentence_names_the_family_where_it_came_from_and_the_repair():
    label = "operators[0].operators[1] ('null1')"
    assert fg.said(label, "null", NULL_FAMILIES, "CHOP:null") == (
        "operators[0].operators[1] ('null1'): 'null' names no family, and there is a CHOP, "
        "TOP or COMP of that name: it is built as CHOP:null, the builder's own choice for "
        "that word. Write the type with its family: \"type\": \"CHOP:null\".")
    assert fg.said(label, "null", NULL_FAMILIES, "TOP:null", fg.WIRE, "c/noise1", False,
                   ("c/noise1", "c/out1"), (("c/s1", "that is a CHOP, and a wire joins "
                                              "operators of one family"),)) == (
        "operators[0].operators[1] ('null1'): 'null' names no family, and there is a CHOP, "
        "TOP or COMP of that name: it is built as TOP:null, the family of 'c/noise1', which "
        "feeds it. It is connected to 'c/noise1' and 'c/out1'. It could not be connected to "
        "'c/s1': that is a CHOP, and a wire joins operators of one family; that wire is left "
        "out. Write the type with its family: \"type\": \"TOP:null\".")
    assert "the family of 'c/ramp1', listed just before it." in fg.said(
        label, "null", NULL_FAMILIES, "TOP:null", fg.BEFORE, "c/ramp1")
    assert "the family of 'c/out1', which it feeds." in fg.said(
        label, "null", NULL_FAMILIES, "TOP:null", fg.WIRE, "c/out1", True)


def test_the_top_level_is_left_to_its_own_check(kb):
    """At the top level td_validate's check of a type has the sentence (a refusal); the
    parts check says nothing of it, and writes no family in."""
    design = {"operators": [_null(), {"name": "r", "type": "ramp", "family": "TOP"}],
              "connections": [{"from": "r", "to": "null1"}]}
    settled = parts.settle(copy.deepcopy(design))
    assert settled.guesses == []
    assert not any("has no operator family" in p for p in settled.problems)
    assert settled.design.network == design


def test_a_family_in_any_form_is_enough(kb):
    for kid in ({"name": "n", "type": "null", "family": "TOP"}, {"name": "n", "type": "TOP:null"},
                {"name": "n", "type": "nullTOP"}, {"name": "n", "type": "timer"},
                {"name": "n", "type": "camera"}):
        settled = parts.settle({"operators": [_base(kid)]})
        assert (settled.problems, settled.guesses) == ([], []), kid


# ---------------------------------------------------------------------------
# The order of the guess
# ---------------------------------------------------------------------------
def _in_a_row():
    """The row of ticket 175 (R109): noise, null, out, wired, inside a component."""
    fx = _base({"name": "noise1", "type": "noise"}, _null(), {"name": "out1", "type": "out"})
    fx["connections"] = [{"from": "noise1", "to": "null1"}, {"from": "null1", "to": "out1"}]
    return {"operators": [fx]}


TEXT_FAMILIES = ("TOP", "DAT", "COMP")      # those the made-up KB has


def _text_after_a_top(**text):
    return {"operators": [_base({"name": "noise1", "type": "noise", "family": "TOP"},
                                {"name": "notes", "type": "text", **text})]}


@pytest.mark.parametrize("field", ["content", "text", "script"])
def test_a_dat_s_own_text_makes_it_the_dat_before_the_one_listed_before_it(kb, field):
    """(0) first: a ``text`` listed after a Noise TOP, given its text, is the Text DAT it was
    on ``main``. The operator before it made it a Text TOP, which holds no text, and both
    tools refused the design (the corpus comparison of 25 December: 8 such designs)."""
    settled = parts.settle(_text_after_a_top(**{field: "hello"}))
    assert settled.problems == []
    assert settled.guesses == [fg.said("operators[0].operators[1] ('notes')", "text",
                                       TEXT_FAMILIES, "DAT:text", fg.OWN, field)]
    assert settled.families_guessed == [("c/notes", "DAT:text")]


def test_a_dat_s_own_text_comes_before_its_wire_which_is_left_out(kb):
    design = _text_after_a_top(content="hello")
    design["operators"][0]["connections"] = [{"from": "noise1", "to": "notes"}]
    settled = parts.settle(design)
    assert settled.problems == []
    assert settled.guesses == [fg.said(
        "operators[0].operators[1] ('notes')", "text", TEXT_FAMILIES, "DAT:text", fg.OWN,
        "content", unconnected=(("c/noise1", "that is a TOP, and a wire joins operators of "
                                             "one family"),))]


def test_without_a_text_the_one_listed_before_it_decides(kb):
    settled = parts.settle(_text_after_a_top())
    assert settled.problems == [] and settled.families_guessed == [("c/notes", "TOP:text")]
    assert "the one family whose operator holds" not in settled.guesses[0]
    assert fg.said("x", "text", TEXT_FAMILIES, "DAT:text", fg.OWN, "content").startswith(
        "x: 'text' names no family, and there is a TOP, DAT or COMP of that name: it is built "
        "as DAT:text, the one family whose operator holds the text it gives in \"content\".")


def test_the_repair_is_the_exact_form_of_what_is_built_and_an_entry_s_a_component():
    """The owner: the warning names the exact form to write for each guessed operator, the
    family it is built as; for a containers entry it gives a component's instead."""
    assert fg.said("x", "null", NULL_FAMILIES, "TOP:null").endswith(
        'Write the type with its family: "type": "TOP:null".')
    assert fg.said("x", "select", ("CHOP", "COMP", "DAT", "SOP", "TOP"), "CHOP:select",
                   rather="COMP").endswith(
        'Write the type with its family, e.g. "type": "COMP:select".')


# ---------------------------------------------------------------------------
# One list of every guessed operator, for both answers (the owner's addition)
# ---------------------------------------------------------------------------
def test_every_guessed_operator_is_listed_with_the_family_taken(kb):
    """In the order the design lists them, by the path below the root, with the token each
    is built as; a containers entry built as no component is one of them."""
    settled = parts.settle(_in_a_row())
    assert settled.families_guessed == [("c/noise1", "TOP:noise"), ("c/null1", "TOP:null"),
                                        ("c/out1", "TOP:out")]
    assert fg.listed(settled.families_guessed) == {
        "count": 3,
        "operators": {"c/noise1": "TOP:noise", "c/null1": "TOP:null", "c/out1": "TOP:out"},
        "give": fg.GIVE_EVERY_FAMILY}
    entry = parts.settle({"containers": [{"name": "rig", "type": "noise"}]})
    assert entry.families_guessed == [("rig", "TOP:noise")] and len(entry.guesses) == 1
    assert fg.listed([]) is None and fg.listed(None) is None
    assert parts.settle({"operators": [_base(_null(family="CHOP"))]}).families_guessed == []


def test_a_long_list_gives_the_count_and_the_first_twenty(kb):
    """Every one has its warning, the whole list; the answer's list holds twenty."""
    settled = parts.settle({"operators": [_base(*[_null(f"null{i}") for i in range(25)])]})
    assert len(settled.guesses) == 25 and len(settled.families_guessed) == 25
    listed = fg.listed(settled.families_guessed)
    assert listed["count"] == 25
    assert list(listed["operators"]) == [f"c/null{i}" for i in range(20)]
    assert listed["not_listed"] == ("5 more, in the order the design lists them: each has "
                                    "its warning")


def test_a_refused_design_lists_no_guess(kb):
    """A design refused gives no warning of a guess, and so no list."""
    settled = parts.settle({"operators": [_base(_null(), _null())]})     # one name twice
    assert settled.problems and settled.families_guessed == [] and settled.guesses == []


def _families(settled, scope=0, key="operators"):
    return {o["name"]: o.get("family") for o in settled.design.network[key][scope]["operators"]}


def test_the_three_in_a_row_take_the_family_of_their_wires(kb):
    """``noise1`` has nothing decided at either end and nothing before it: the builder's
    TOP. ``null1`` takes it from the wire, ``out1`` from ``null1``. Both wires are kept,
    where both tools refused them."""
    design = _in_a_row()
    settled = parts.settle(design)
    assert settled.problems == []
    at = [f"operators[0].operators[{i}] ('{n}')" for i, n in enumerate(("noise1", "null1",
                                                                        "out1"))]
    assert settled.guesses == [
        fg.said(at[0], "noise", ("CHOP", "TOP"), "TOP:noise", connected=("c/null1",)),
        fg.said(at[1], "null", NULL_FAMILIES, "TOP:null", fg.WIRE, "c/noise1", False,
                ("c/noise1", "c/out1")),
        fg.said(at[2], "out", ("CHOP", "TOP"), "TOP:out", fg.WIRE, "c/null1", False,
                ("c/null1",))]
    assert _families(settled) == {"noise1": None, "null1": "TOP", "out1": None}
    assert settled.design.network["operators"][0]["connections"] == \
        design["operators"][0]["connections"]
    assert design == _in_a_row()                   # the design passed in is not written to


def test_an_end_decided_later_counts_once_it_is_decided(kb):
    """R05 in ``audio_fx``: ``noise1`` feeds ``comp1``, which ``ramp1`` (a TOP) feeds too.
    ``comp1`` is decided first, by its wire from the TOP; then ``noise1`` by its wire to
    ``comp1``. The component's name made ``comp`` a CHOP, and both wires were refused."""
    design = {"containers": [{"name": "audio_fx", "operators": [
        {"name": "noise1", "type": "noise"}, {"name": "ramp1", "type": "ramp"},
        {"name": "comp1", "type": "comp"}],
        "connections": [{"from": "noise1", "to": "comp1"}, {"from": "ramp1", "to": "comp1"}]}]}
    assert op_types.resolve("comp", "project1/audio_fx") == "CHOP:comp"
    settled = parts.settle(design)
    assert settled.problems == []
    assert settled.guesses == [
        fg.said("containers[0].operators[0] ('noise1')", "noise", ("CHOP", "TOP"), "TOP:noise",
                fg.WIRE, "audio_fx/comp1", True, ("audio_fx/comp1",)),
        fg.said("containers[0].operators[2] ('comp1')", "comp", ("CHOP", "TOP"), "TOP:comp",
                fg.WIRE, "audio_fx/ramp1", False, ("audio_fx/noise1", "audio_fx/ramp1"))]
    assert _families(settled, key="containers") == {"noise1": None, "ramp1": None,
                                                    "comp1": "TOP"}


def test_without_a_wire_the_operator_before_it_decides(kb):
    settled = parts.settle({"operators": [_base({"name": "r", "type": "ramp"}, _null())]})
    assert settled.guesses == [fg.said("operators[0].operators[1] ('null1')", "null",
                                       NULL_FAMILIES, "TOP:null", fg.BEFORE, "c/r")]
    assert _families(settled)["null1"] == "TOP"


def test_a_wire_comes_before_the_operator_before_it(kb):
    settled = parts.settle({"operators": [_base(
        {"name": "r", "type": "ramp"}, {"name": "s", "type": "speed"}, _null(),
        {"name": "t", "type": "timer"})]})
    assert settled.guesses[0].startswith("operators[0].operators[2] ('null1'): ")
    assert "built as CHOP:null, the family of 'c/s', listed just before it." in \
        settled.guesses[0]
    wired = _base({"name": "r", "type": "ramp"}, {"name": "s", "type": "speed"}, _null())
    wired["connections"] = [{"from": "r", "to": "null1"}]
    said = parts.settle({"operators": [wired]}).guesses
    assert "built as TOP:null, the family of 'c/r', which feeds it." in said[0], said


@pytest.mark.parametrize("before", [
    _base(name="inner"),                                       # a component
    {"name": "x", "type": "madeup"},                           # no family of its word
], ids=["a component", "no family of its word"])
def test_an_operator_before_it_that_gives_no_family_of_its_word_is_passed_over(kb, before):
    settled = parts.settle({"operators": [_base(before, _null())]})
    assert any(g.startswith("operators[0].operators[1] ('null1')") and
               "built as CHOP:null, the builder's own choice" in g for g in settled.guesses), \
        settled.guesses


def test_wires_of_two_families_the_first_decides_and_the_other_is_left_out(kb):
    """A Null that feeds an Out TOP, then a Speed CHOP: the first wire decides, and the
    second, between two families, is left out of both tools' design and said."""
    fx = _base(_null(), {"name": "o1", "type": "out", "family": "TOP"},
               {"name": "s1", "type": "speed"})
    fx["connections"] = [{"from": "null1", "to": "o1"}, {"from": "null1", "to": "s1"}]
    settled = parts.settle({"operators": [fx]})
    assert settled.problems == []
    assert settled.guesses == [fg.said(
        "operators[0].operators[0] ('null1')", "null", NULL_FAMILIES, "TOP:null", fg.WIRE,
        "c/o1", True, ("c/o1",),
        (("c/s1", "that is a CHOP, and a wire joins operators of one family"),))]
    assert settled.design.network["operators"][0]["connections"] == [
        {"from": "null1", "to": "o1"}]


def test_a_wire_on_an_input_the_family_taken_has_not_is_left_out(kb):
    """A Null fed by a Noise TOP, then a Ramp TOP: the Null TOP has one input."""
    fx = _base({"name": "n1", "type": "noise", "family": "TOP"},
               {"name": "r1", "type": "ramp"}, _null())
    fx["connections"] = [{"from": "n1", "to": "null1"}, {"from": "r1", "to": "null1"}]
    settled = parts.settle({"operators": [fx]})
    assert settled.problems == []
    assert settled.guesses == [fg.said(
        "operators[0].operators[2] ('null1')", "null", NULL_FAMILIES, "TOP:null", fg.WIRE,
        "c/n1", False, ("c/n1",),
        (("c/r1", "TOP:null has 1 input, and the wire is on input 2"),))]
    assert settled.design.network["operators"][0]["connections"] == [
        {"from": "n1", "to": "null1"}]


def test_a_wire_to_a_family_its_word_does_not_have_is_left_out(kb):
    """A Text fed by a Speed CHOP: there is no Text CHOP. It is the builder's DAT, and the
    wire, which both tools refused, is left out and said."""
    fx = _base({"name": "s1", "type": "speed"}, {"name": "t1", "type": "text"})
    fx["connections"] = [{"from": "s1", "to": "t1"}]
    settled = parts.settle({"operators": [fx]})
    assert settled.problems == []
    assert settled.guesses == [fg.said(
        "operators[0].operators[1] ('t1')", "text", ("TOP", "DAT", "COMP"), "DAT:text",
        unconnected=(("c/s1", "that is a CHOP, and there is no CHOP called 'text'"),))]
    assert settled.design.network["operators"][0]["connections"] == []


def test_a_wire_left_out_of_inputs_leaves_its_input_empty(kb):
    """In an ``inputs`` list the place is the input: a wire left out becomes null, and the
    one after it stays on its input."""
    fx = _base({"name": "n1", "type": "noise", "family": "TOP"},
               {"name": "s1", "type": "speed"},
               {"name": "r1", "type": "ramp"},
               {"name": "c1", "type": "comp", "inputs": ["n1", "s1", "r1"]})
    settled = parts.settle({"operators": [fx]})
    assert settled.problems == []
    assert settled.design.network["operators"][0]["operators"][3]["inputs"] == [
        "n1", None, "r1"]
    assert fx["operators"][3]["inputs"] == ["n1", "s1", "r1"]
    assert "It is connected to 'c/n1' and 'c/r1'. It could not be connected to 'c/s1'" in \
        settled.guesses[0], settled.guesses


def test_a_guessed_end_at_both_ends(kb):
    """Two operators without a family wired to each other, nothing else known: the first
    is the builder's, the second takes it from the wire."""
    fx = _base({"name": "a", "type": "noise"}, _null())
    fx["connections"] = [{"from": "a", "to": "null1"}]
    said = parts.settle({"operators": [fx]}).guesses
    assert "built as TOP:noise, the builder's own choice for that word. It is connected to " \
        "'c/null1'." in said[0], said
    assert "built as TOP:null, the family of 'c/a', which feeds it." in said[1], said


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_the_parent_form_decides_the_same(kb, tox):
    """The ``"parent"`` form: the operators inside a parent are inside a component."""
    design = {"operators": [{"name": "c", "type": "base", "family": "COMP"},
                            {"name": "r", "type": "ramp", "family": "TOP", "parent": "c"},
                            {"name": "null1", "type": "null", "parent": "c"}],
              "connections": [{"from": "r", "to": "null1"}]}
    settled = parts.settle(copy.deepcopy(design), as_tox=tox)
    assert settled.guesses == []      # listed at the top level: td_validate's own check


def test_a_wire_between_two_families_says_the_family_was_guessed(kb):
    """The wire check alone, on a design ``settle`` has not decided: since pull request
    305 the wire from the Noise TOP into the Null CHOP is refused, and the sentence marks
    the guessed families. Both tools read the decided design, where the wire is kept."""
    from core import wires
    misfits = []
    wires.design_wire_problems(_in_a_row(), misfits=misfits)
    said = [m["sentence"] for m in misfits]
    assert said and all("a guess" in s for s in said), said
    assert said[0].startswith("Cannot connect TOP to CHOP: 'c/noise1' (TOP, a guess) feeds "
                              "'c/null1' (CHOP, a guess). A family marked a guess is the "
                              "builder's: the design names none. Give it, e.g. "
                              "\"type\": \"TOP:null\"; otherwise connect TOP -> TOP"), said[0]
    decided = parts.settle(_in_a_row()).design.network
    misfits = []
    wires.design_wire_problems(decided, misfits=misfits)
    assert misfits == []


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
    assert parts.settle(design).guesses == []   # td_validate's wire check refuses them


def test_an_operator_that_lists_an_inside_says_its_family_is_a_guess(kb):
    """One with children inside it is not decided here: the parts check refuses it, as
    before, in the sentence of pull request 258, which names the type the family was
    guessed for."""
    problems = parts.settle({"operators": [_base(_null(operators=[
        {"name": "cam1", "type": "camera"}]))]}).problems
    assert any("'null1' gives \"type\": \"null\" and no \"family\", which is read as "
               "CHOP:null, not a component, so what it lists inside it would not be built: "
               "'cam1'" in p for p in problems), problems


# ---------------------------------------------------------------------------
# A containers entry that lists something inside it is a component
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
    "holding an entry": ({"containers": [{"name": "rig", "type": "null",
                                          "containers": [{"name": "k"}]}]}, "rig"),
    "under network": ({"containers": [{"name": "rig", "type": "null", "network": {
        "operators": [{"name": "cam1", "type": "camera", "family": "COMP"}]}}]}, "rig"),
}


@pytest.mark.parametrize("place", list(ENTRIES))
def test_a_containers_entry_takes_the_components_word(kb, place):
    design, path = ENTRIES[place]
    tokens = {n.rel_path: n.token for n in reader.read(copy.deepcopy(design)).walk()}
    assert tokens[path] == "COMP:null"
    assert parts.settle(copy.deepcopy(design)).problems == []


def _empty_entry(**kw):
    return {"containers": [{"name": "rig", "type": "null", **kw}]}


@pytest.mark.parametrize("extra", [{}, {"parameters": {"ry": 30}}, {"operators": []}],
                         ids=["bare", "parameters", "empty list"])
def test_an_entry_with_nothing_inside_is_built_as_before_and_said(kb, extra):
    """``"type": "null"`` with nothing inside it is the Null CHOP it was (a ``select``
    there with the parameter ``chop`` is the Select CHOP the design gives it a parameter
    of), and the guess is said, the component the example."""
    design = _empty_entry(**extra)
    assert {n.rel_path: n.token for n in reader.read(copy.deepcopy(design)).walk()}["rig"] \
        == "CHOP:null"
    settled = parts.settle(copy.deepcopy(design))
    assert settled.problems == []
    assert settled.guesses == [parts.guessed_family("containers[0] ('rig')", "null",
                                                    "CHOP:null", NULL_FAMILIES, "COMP")]
    assert settled.guesses[0].endswith('e.g. "type": "COMP:null".'), settled.guesses


def test_an_entry_of_one_family_with_nothing_inside_is_silent(kb):
    design = {"containers": [{"name": "rig", "type": "geometry"}]}
    assert {n.rel_path: n.token for n in reader.read(copy.deepcopy(design)).walk()}["rig"] \
        == "COMP:geo"
    settled = parts.settle(design)
    assert (settled.problems, settled.guesses) == ([], [])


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


def test_an_entry_whose_word_no_component_has_is_built_as_before_and_said(kb):
    """``noise`` is no component. With nothing inside it the entry is the Noise TOP it was,
    and both tools say so. With something inside it, it is refused (pull request 258): a
    Noise TOP has no inside to hold it."""
    settled = parts.settle({"containers": [_rig("noise")]})
    assert settled.guesses == []
    assert settled.problems == [
        "'rig' gives \"type\": \"noise\" and no \"family\", which is read as TOP:noise, not a "
        "component, so what it lists inside it would not be built: 'cam1'. Make 'rig' a "
        "component (e.g. \"type\": \"base\", \"family\": \"COMP\") or list them beside it."]
    alone = parts.settle({"containers": [{"name": "rig", "type": "noise"}]})
    assert alone.guesses == [parts.no_component(
        "containers[0] ('rig')", "noise", ("CHOP", "TOP"), "", "TOP:noise")]
    assert alone.problems == [] and len(alone.guesses) == 1
    assert alone.guesses[0].endswith('or list it among the operators with its family, e.g. '
                                     '"type": "TOP:noise".'), alone.guesses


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
    assert fg.said(f"{where} ('null1')", "null", NULL_FAMILIES, "CHOP:null") in b.build_warnings
    written = [f.read_text(encoding="utf-8").split()[0]
               for f in Path(b.project_dir).rglob("null1.n")]
    assert written == ["CHOP:null"]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_write_the_row_in_one_family_and_say_it(kb, tmp_path, tox):
    b = _builder(tmp_path, tox)
    b.build_tox(_in_a_row(), "p") if tox else b.build_from_design(_in_a_row(), "p")
    assert parts.settle(_in_a_row(), as_tox=tox).guesses == [
        w for w in b.build_warnings if "names no family" in w]
    written = {f.stem: f.read_text(encoding="utf-8").split()[0]
               for f in Path(b.project_dir).rglob("*.n")}
    assert (written["noise1"], written["null1"], written["out1"]) == (
        "TOP:noise", "TOP:null", "TOP:out")


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_leave_out_the_wire_they_cannot_keep(kb, tmp_path, tox):
    fx = _base({"name": "s1", "type": "speed"}, {"name": "t1", "type": "text"})
    fx["connections"] = [{"from": "s1", "to": "t1"}]
    b = _builder(tmp_path, tox)
    b.build_tox({"operators": [fx]}, "p") if tox else b.build_from_design(
        {"operators": [fx]}, "p")
    assert any("It could not be connected to 'c/s1'" in w for w in b.build_warnings)
    text = next(Path(b.project_dir).rglob("t1.n")).read_text(encoding="utf-8")
    assert text.split()[0] == "DAT:text" and "s1" not in text


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_write_the_entry_as_the_null_comp(kb, tmp_path, tox):
    tokens = _build(tmp_path, {"containers": [_rig()]}, tox)
    assert [t for path, t in tokens.items() if path.endswith("/rig.n")] == ["COMP:null"]
    assert [t for path, t in tokens.items() if path.endswith("/rig/cam1.n")] == ["COMP:cam"]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_write_an_entry_with_nothing_inside_as_before(kb, tmp_path, tox):
    b = _builder(tmp_path, tox)
    design = _empty_entry()      # no parameter: writing one reads the KB's operators.json
    b.build_tox(copy.deepcopy(design), "p") if tox else b.build_from_design(
        copy.deepcopy(design), "p")
    assert any("'null' names no family" in w for w in b.build_warnings), b.build_warnings
    written = [f.read_text(encoding="utf-8").split()[0]
               for f in Path(b.project_dir).rglob("rig.n")]
    assert written == ["CHOP:null"]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_both_builders_write_an_entry_no_component_has_as_before(kb, tmp_path, tox):
    """With nothing inside it, as before; with something inside it, refused before a file
    is written (pull request 258)."""
    b = _builder(tmp_path, tox)
    design = {"containers": [{"name": "rig", "type": "noise"}]}
    b.build_tox(copy.deepcopy(design), "p") if tox else b.build_from_design(
        copy.deepcopy(design), "p")
    assert any("'noise' is no component" in w for w in b.build_warnings), b.build_warnings
    written = [f.read_text(encoding="utf-8").split()[0]
               for f in Path(b.project_dir).rglob("rig.n")]
    assert written == ["TOP:noise"]
    inside = _builder(tmp_path / "inside", tox)
    with pytest.raises(ValueError, match="what it lists inside it would not be built: 'cam1'"):
        (inside.build_tox if tox else inside.build_from_design)(
            copy.deepcopy({"containers": [_rig("noise")]}), "p")


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("name", ["audio_in", "visuals"])
def test_both_builders_write_the_one_familys_operator_whatever_the_component(
        kb, tmp_path, name, tox):
    tokens = _build(tmp_path, {"containers": [{"name": name, "operators": [
        {"name": "t1", "type": "timer"}, {"name": "r1", "type": "ramp"}]}]}, tox)
    written = {Path(p).stem: t for p, t in tokens.items() if f"/{name}/" in p}
    assert (written["t1"], written["r1"]) == ("CHOP:timer", "TOP:ramp")
