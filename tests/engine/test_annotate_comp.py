"""An Annotate COMP: what a build of one loses is said, its size is written (ticket 282).

The knowledge base lists ``Titletext``, ``Bodytext``, ``Backcolorr`` ... as parameters of the
Annotate COMP. In TouchDesigner they come with a clone of its own component, and a build writes
no line that asks for it. So a title was written for a parameter the component does not have:
valid, SUCCESS, and the note was empty (read in 2025.33550: "Skipping unrecognized parameter",
in the log alone). A build does not write the lines TouchDesigner saves with a note: a file with
nine notes that held them crashed it while it loaded, cause unknown.

The third and fourth number of a ``position`` were dropped: the tile was 130 x 90 whatever the
design said. And a note laid round a node was reported as an overlap, with the advice to move
it, though lying round nodes is what it is for.

The sentences are in ``core/annotate.py``, the size in ``core/node_layout.py``.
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

from core import node_layout  # noqa: E402
from core.format_converter import DesignError  # noqa: E402

pytestmark = [pytest.mark.usefixtures("no_packing"), pytest.mark.requires_kb]

BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
CLONE = {"expr": "op.TDAnnotate.op('annotate', includeUtility=True)"}
EXT = "op('./AnnotateExt').module.AnnotateExt(me)"
TEXTS = {"Titletext": "Audio part", "Bodytext": "Reads the microphone"}
EMPTY = "will be empty"


def _note(name="note1", **kw):
    return {"name": name, "type": "annotate", "family": "COMP", **kw}


def _noise(name="n1", **kw):
    return {"name": name, "type": "noise", "family": "TOP", **kw}


def _build(tmp_path, design, tox=False):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    b = (ToxBuilder if tox else ToeBuilderBridge)(str(tmp_path), verbose=False)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return b, b.project_dir / ("p" if tox else "project1")


@functools.lru_cache(maxsize=None)
def _stack():
    """The checks of td_validate, read from the KB once for this file."""
    from api.validate import build_validation_stack
    return build_validation_stack()


def _td_validate(design, tox=False):
    design = dict(design, metadata={"mode": "tox" if tox else "toe"})
    _registry, converter, pipeline = _stack()
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as refused:
        return False, list(refused.problems), []
    report = pipeline.validate(network, "t")
    return (report.valid, [e.message for s in report.stages for e in s.errors],
            [w.message for s in report.stages for w in s.warnings])


def _both_say(tmp_path, design, tox=False) -> list:
    """The warnings about notes, the same from td_validate and from the build."""
    valid, errors, warned = _td_validate(design, tox)
    assert valid, errors
    b, _where = _build(tmp_path, design, tox)
    said = [w for w in warned if "Annotate COMP" in w]
    assert said == [w for w in b.build_warnings if "Annotate COMP" in w]
    return said


def _tile(where, name):
    return next(line for line in (where / f"{name}.n").read_text(encoding="utf-8").split("\n")
                if line.startswith("tile "))


# -- the names that come with the clone -------------------------------------------------
@BOTH
@pytest.mark.parametrize("key", ["parameters", "params"])
def test_a_title_and_a_text_are_named_by_both_tools(tmp_path, key, tox):
    said = _both_say(tmp_path, {"operators": [_note(**{key: TEXTS})]}, tox)
    assert len(said) == 1, said
    for word in ("'note1'", EMPTY, '"Titletext"', '"Bodytext"', "Text DAT"):
        assert word in said[0], (word, said[0])


@pytest.mark.parametrize("given", [
    {"Backcolorr": 0.2}, {"Mode": "networkbox"}, {"Bodyfontsize": 14}, {"titletext": "x"},
    {"Titletext": {"expr": "me.name"}}, {"Titletext": {"value": "x"}}],
    ids=["colour", "mode", "size", "other letter case", "expression", "value object"])
def test_every_name_of_the_clone_counts(tmp_path, given):
    said = _both_say(tmp_path, {"operators": [_note(parameters=given)]})
    assert len(said) == 1 and EMPTY in said[0]
    assert next(iter(given)).lower() in said[0].lower()


@BOTH
def test_inside_a_component_and_several_at_once(tmp_path, tox):
    """One sentence, each note by its path."""
    design = {"operators": [
        _note("a1", parameters=TEXTS),
        {"name": "box", "type": "base", "family": "COMP",
         "operators": [_note("a2", parameters={"Mode": "comment"})]}]}
    said = _both_say(tmp_path, design, tox)
    assert len(said) == 1 and "'a1'" in said[0] and "'box/a2'" in said[0]


def test_one_with_no_value_is_named_as_empty_too(tmp_path):
    """It shows nothing either: a new one holds a title, "Annotate"."""
    said = _both_say(tmp_path, {"operators": [_note()]})
    assert len(said) == 1 and EMPTY in said[0] and "Titletext" not in said[0]


@pytest.mark.parametrize("note", [
    _note(external_tox="C:/x/note.tox"),
    _note(parameters={"externaltox": "C:/x/note.tox"}),
    _note(parameters={"clone": "../master", "Titletext": "x"}),
    _note(parameters={"clone": CLONE, "parentshortcut": "Annotate", "ext0object": EXT, **TEXTS}),
    _note(operators=[{"name": "t", "type": "text", "family": "DAT", "content": "x"}])],
    ids=["loaded from a file", "a parameter loads it", "the clone of another",
         "with the shortcut and the extension", "a design's own inside"])
def test_one_that_something_fills_is_not_named(tmp_path, note):
    assert _both_say(tmp_path, {"operators": [note]}) == []


def test_the_clone_alone_does_not_make_it_whole(tmp_path):
    """Read in 2025.33550: the inside is there and reports errors, no text is shown."""
    said = _both_say(tmp_path, {"operators": [_note(parameters={"clone": CLONE, **TEXTS})]})
    assert len(said) == 1 and "'note1'" in said[0] and "reports errors" in said[0]
    assert 'Leave "clone" out' in said[0] and EMPTY not in said[0]


@pytest.mark.parametrize("shortcut", ["Annotate", {"value": "Annotate"}], ids=["text", "object"])
@BOTH
def test_nor_do_the_clone_and_the_shortcut(tmp_path, shortcut, tox):
    """Read in 2025.33550: other errors stay inside (``TitleColor``, ``Editing``). A note saved
    by TouchDesigner has the lines of its extension as well. The texts were lost with
    ``clone 49 ""``; the builder writes another form, so of them nothing is claimed."""
    said = _both_say(tmp_path, {"operators": [_note(
        parameters={"clone": CLONE, "parentshortcut": shortcut, **TEXTS})]}, tox)
    assert len(said) == 1 and "'note1'" in said[0] and "reports errors" in said[0], said
    assert "not checked in TouchDesigner" in said[0] and "will show no text" not in said[0]
    assert 'Leave "clone" and "parentshortcut" out' in said[0] and EMPTY not in said[0]


def test_an_extension_without_the_shortcut_is_not_enough(tmp_path):
    """The inside asks for ``parent.Annotate``, and that is the shortcut."""
    said = _both_say(tmp_path, {"operators": [_note(
        parameters={"clone": CLONE, "ext0object": EXT})]})
    assert len(said) == 1 and "reports errors" in said[0]


def test_two_forms_of_the_clone_in_one_sentence(tmp_path):
    said = _both_say(tmp_path, {"operators": [
        _note("a1", parameters={"clone": CLONE}),
        _note("a2", parameters={"clone": CLONE, "parentshortcut": "Annotate"})]})
    assert len(said) == 1 and "'a1'" in said[0] and "'a2'" in said[0]


@pytest.mark.parametrize("name, meant", [("Tittletext", "Titletext"), ("Bodytxt", "Bodytext")])
def test_a_misspelt_name_is_not_a_lost_value(tmp_path, name, meant):
    """TouchDesigner's inside would not bring it either: the name meant is offered."""
    said = _both_say(tmp_path, {"operators": [_note(parameters={name: "x", "Mode": "comment"})]})
    assert len(said) == 1 and f'"{name}" of \'note1\' (did you mean "{meant}"?)' in said[0], said
    lost = said[0].split("Lost in the built file: ")[1]
    assert lost.startswith('"Mode" of \'note1\'.')


def test_a_name_like_no_other_is_not_a_lost_value(tmp_path):
    said = _both_say(tmp_path, {"operators": [_note(parameters={"Zork": 1})]})
    assert len(said) == 1 and '"Zork" of \'note1\'' in said[0]
    assert "Lost in the built" not in said[0] and "did you mean" not in said[0]


@pytest.mark.parametrize("given", [{}, TEXTS, {"clone": CLONE}, {"enablecloning": True}],
                         ids=["nothing", "texts", "clone", "enablecloning"])
@BOTH
def test_the_build_adds_no_line_for_the_clone(tmp_path, given, tox):
    """Until it is known what crashed TouchDesigner: only what the design gives is written."""
    _b, where = _build(tmp_path, {"operators": [_note(parameters=given)]}, tox)
    text = (where / "note1.parm").read_text(encoding="utf-8")
    assert [line.split(" ")[0] for line in text.split("\n")[1:-2]] == list(given)


@BOTH
def test_values_beside_operators_inside_are_lost_and_named(tmp_path, tox):
    said = _both_say(tmp_path, {"operators": [_note(parameters=TEXTS, operators=[_noise("t")])]},
                     tox)
    assert len(said) == 1 and '"Titletext"' in said[0] and EMPTY not in said[0]


@BOTH
def test_a_note_another_operator_names_as_its_parent(tmp_path, tox):
    """The operator stands inside it in both builds (ticket 97), so it is not empty: its
    values are lost all the same, and its size is taken."""
    design = {"operators": [_note(parameters=TEXTS, position=[0, 0, 600, 400]),
                            _noise(parent="note1")]}
    said = _both_say(tmp_path, design, tox)
    assert len(said) == 1 and '"Titletext"' in said[0] and EMPTY not in said[0]
    _b, where = _build(tmp_path / "x", design, tox)
    assert _tile(where, "note1") == "tile 0 0 600 400" and (where / "note1" / "n1.n").exists()


def test_a_name_the_design_declares_is_its_own(tmp_path):
    """The value is in the component then, and only the sentence about its inside is left."""
    said = _both_say(tmp_path, {"operators": [_note(
        customPars=[{"name": "Titletext", "style": "Str"}], parameters={"Titletext": "x"})]})
    assert len(said) == 1 and "Titletext" not in said[0]


def test_followed_the_words_are_in_a_text_dat(tmp_path):
    design = {"operators": [{"name": "about", "type": "text", "family": "DAT",
                             "content": "Audio part\nReads the microphone"}]}
    assert _both_say(tmp_path, design) == []
    _b, where = _build(tmp_path / "x", design)
    assert (where / "about.text").exists()


def test_another_component_is_not_meant(tmp_path):
    assert _both_say(tmp_path, {"operators": [
        {"name": "b", "type": "base", "family": "COMP"}]}) == []


# -- the size ---------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("position", [
    [10, -20, 600, 400], {"tile": [10, -20, 600, 400]}, {"x": 10, "y": -20, "w": 600, "h": 400},
    {"x": 10, "y": -20, "width": 600, "height": 400}, ["10", -20, "600", 400.0]],
    ids=["list", "tile", "x y w h", "x y width height", "quoted"])
def test_the_size_of_a_note_is_written(tmp_path, position, tox):
    b, where = _build(tmp_path, {"operators": [_note(position=position)]}, tox)
    assert _tile(where, "note1") == "tile 10 -20 600 400"
    design = {"operators": [_note(position=position)]}
    assert node_layout.design_layout(design, as_tox=tox) == b._placed


@BOTH
def test_the_size_of_one_with_operators_inside_too(tmp_path, tox):
    inside = [_noise("t")]
    design = {"operators": [_note(position=[0, 0, 600, 400], operators=inside),
                            {"name": "b", "type": "base", "family": "COMP",
                             "operators": [_note("deep", position=[5, 5, 300, 200])]}]}
    b, where = _build(tmp_path, design, tox)
    assert _tile(where, "note1") == "tile 0 0 600 400"
    assert _tile(where / "b", "deep") == "tile 5 5 300 200"
    assert node_layout.design_layout(design, as_tox=tox) == b._placed


def test_the_size_of_a_parent_of_the_parent_form(tmp_path):
    design = {"operators": [_note(position=[0, 0, 600, 400]), _noise("t", parent="note1")]}
    b, where = _build(tmp_path, design, tox=True)
    assert _tile(where, "note1") == "tile 0 0 600 400"
    assert node_layout.design_layout(design, as_tox=True) == b._placed


@pytest.mark.parametrize("position", [
    [10, -20], [10, -20, 0, 400], [10, -20, -5, 400], [10, -20, None, None], [10, -20, 600],
    [10, -20, True, 400], {"x": 10, "y": -20}, [10, -20, float("nan"), 400]], ids=str)
def test_without_a_size_that_can_be_read_it_is_the_usual_tile(tmp_path, position):
    _b, where = _build(tmp_path, {"operators": [_note(position=position)]})
    assert _tile(where, "note1") == "tile 10 -20 130 90"


@BOTH
def test_every_other_operator_keeps_its_tile(tmp_path, tox):
    """td_convert hands over the size of every node; only a note's says something."""
    design = {"operators": [
        _noise(position=[0, 0, 600, 400]),
        {"name": "b", "type": "base", "family": "COMP", "position": {"tile": [900, 0, 600, 400]}},
        {"name": "c", "type": "base", "family": "COMP", "position": [1800, 0, 600, 400],
         "operators": [_noise("i")]}]}
    _b, where = _build(tmp_path, design, tox)
    assert (_tile(where, "n1"), _tile(where, "b"), _tile(where, "c")) == (
        "tile 0 0 130 90", "tile 900 0 130 90", "tile 1800 0 200 150")


def test_there_and_back_through_td_convert(tmp_path):
    _registry, converter, _pipeline = _stack()
    network = converter.from_builder({"operators": [_note(position={"tile": [10, -20, 600, 400]})]})
    back = converter.to_builder(network)
    _b, where = _build(tmp_path, back)
    assert _tile(where, "note1") == "tile 10 -20 600 400"


# -- overlaps ---------------------------------------------------------------------------
def _overlaps(tmp_path, design, tox=False) -> list:
    _valid, _errors, warned = _td_validate(design, tox)
    b, _where = _build(tmp_path, design, tox)
    said = [w for w in warned if "on top of each other" in w]
    assert said == [w for w in b.build_warnings if "on top of each other" in w]
    return said


@BOTH
def test_a_note_laid_round_nodes_is_no_overlap(tmp_path, tox):
    design = {"operators": [_note(position=[0, 0, 600, 400]), _note("small", position=[40, 40]),
                            _noise(position=[50, 50]), _noise("n2", position=[250, 50])]}
    assert _overlaps(tmp_path, design, tox) == []


@BOTH
def test_nodes_on_top_of_each_other_inside_one_are_still_named(tmp_path, tox):
    design = {"operators": [_note(position=[0, 0, 600, 400]),
                            _noise(position=[50, 50]), _noise("n2", position=[60, 60])]}
    said = _overlaps(tmp_path, design, tox)
    assert len(said) == 1 and "'n1' and 'n2'" in said[0] and "note1" not in said[0]


@BOTH
def test_a_node_with_no_position_is_not_put_onto_a_note(tmp_path, tox):
    """The place the builder chooses lies outside, so the note does not seem to be about it."""
    design = {"operators": [_note(position=[0, -100, 900, 400]), _noise(), _noise("n2")]}
    b, _where = _build(tmp_path, design, tox)
    top = b._placed[""]
    assert not node_layout.overlap_groups(top), top


# -- a number no file holds -------------------------------------------------------------
HUGE = 10 ** 400        # valid JSON, and more than a float can be


@BOTH
@pytest.mark.parametrize("size", [
    [HUGE, 400], [600, HUGE], [str(HUGE), 400], [10 ** 300, 400], [1e300, 400], ["1e999", 400]],
    ids=["width", "height", "quoted", "a whole number", "a float", "infinite"])
def test_a_size_beyond_all_measure_is_none(tmp_path, size, tox):
    """The build stopped with "OverflowError: int too large to convert to float" on a design
    td_validate called valid. Such a size is left out, as 0 or a text is."""
    design = {"operators": [_note(position=[0, 0, *size]), _note("a2", position=[0, 0, *size]),
                            _noise(position=[0.5, 0.5]), _noise("n2")]}
    assert len(_both_say(tmp_path, design, tox)) == 1
    _b, where = _build(tmp_path / "x", design, tox)
    assert _tile(where, "note1") == "tile 0 0 130 90"


@BOTH
@pytest.mark.parametrize("node", [_note, _noise], ids=["a note", "any other"])
def test_a_place_beyond_all_measure_is_said_by_both_tools(tmp_path, node, tox):
    """The same number as x: one sentence, and the node is placed for you."""
    design = {"operators": [node("far", position=[HUGE, 0]), _noise("n2")]}
    valid, errors, warned = _td_validate(design, tox)
    assert valid, errors
    b, where = _build(tmp_path, design, tox)
    for said in (warned, b.build_warnings):
        assert len([w for w in said if "'far': position" in w and "is not [x, y]" in w]) == 1
    assert _tile(where, "far").endswith(" 130 90") and len(_tile(where, "far")) < 40
