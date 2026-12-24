"""An Annotate COMP is built whole, and in the size of the design (ticket 282).

The knowledge base lists ``Titletext``, ``Bodytext``, ``Backcolorr`` ... as parameters of the
Annotate COMP. In TouchDesigner they come with a clone of its own component, and a build wrote
no line that asks for it. So a title was written for a parameter the component did not have:
valid, SUCCESS, and the note was empty (read in 2025.33550: "Skipping unrecognized parameter",
in the log alone). With TouchDesigner's nine lines and ``enablecloning`` everything arrives,
read there too; what is not built whole is said by both tools.

The third and fourth number of a ``position`` were dropped: the tile was 130 x 90 whatever the
design said. And a note laid round a node was reported as an overlap, with the advice to move
it, though lying round nodes is what it is for.

The lines and the sentences are in ``core/annotate.py``, the size in ``core/node_layout.py``.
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


# -- the lines ------------------------------------------------------------------------------
# What stands at the head of the .parm file. This text was read in TouchDesigner 2025.33550,
# with the values of BOX after it: title, text, mode, colours and sizes arrived, without an
# error. The nine without the last one lost every value.
HEAD = """?
opviewer 288 ./annotation
encloseops 273 on "me.EncloseOPs if hasattr(me, 'EncloseOPs') else True"
includeinorder 0 on
layerzone 49 belowgrid "0 if hasattr(me, 'EncloseOPs') and me.EncloseOPs else 1"
ext0object 256 op.TDAnnotate.mod.AnnotateExt.AnnotateExt(me)
ext0name 256 ""
ext0promote 256 on
parentshortcut 256 Annotate
clone 49 "" "op.TDAnnotate.op('annotate', includeUtility=True)"
enablecloning 0 on
"""
BOX = {"Mode": "networkbox", "Backcolorr": 0.2, "Backcolorg": 0.6, "Backcolorb": 0.4,
       "Bodyfontsize": 14, "Titleheight": 40}


def _parm(where, name):
    return (where / f"{name}.parm").read_text(encoding="utf-8")


@BOTH
@pytest.mark.parametrize("key", ["parameters", "params"])
def test_a_note_is_built_with_the_lines_that_were_read(tmp_path, key, tox):
    design = {"operators": [_note(**{key: {**TEXTS, **BOX}})]}
    assert _both_say(tmp_path, design, tox) == []
    _b, where = _build(tmp_path / "x", design, tox)
    assert _parm(where, "note1") == HEAD + """Titletext 0 "Audio part"
Bodytext 0 "Reads the microphone"
Mode 0 networkbox
Backcolorr 0 0.2
Backcolorg 0 0.6
Backcolorb 0 0.4
Bodyfontsize 0 14
Titleheight 0 40
?
"""


@BOTH
def test_one_with_no_value_and_one_inside_a_component_too(tmp_path, tox):
    design = {"operators": [
        _note(), {"name": "box", "type": "base", "family": "COMP",
                  "operators": [_note("deep", parameters=TEXTS)]}],
        "containers": [{"name": "c", "operators": [_note("third")]}]}
    assert _both_say(tmp_path, design, tox) == []
    _b, where = _build(tmp_path / "x", design, tox)
    assert _parm(where, "note1") == HEAD + "?\n"
    assert _parm(where / "box", "deep").startswith(HEAD + "Titletext ")
    assert _parm(where / "c", "third").startswith(HEAD)


@pytest.mark.parametrize("name, value, line", [
    ("layerzone", "belownetwork", "layerzone 0 belownetwork"),
    ("clone", CLONE, "clone 49 "), ("enablecloning", True, "enablecloning 0 on"),
    ("Clone", CLONE, "clone 49 "), ("opviewer", "./mine", "opviewer 0 ./mine")])
def test_a_line_the_design_gives_is_kept_and_written_once(tmp_path, name, value, line):
    """Also TouchDesigner's own clone: alone it gave a note with errors inside."""
    design = {"operators": [_note(parameters={**TEXTS, name: value})]}
    assert _both_say(tmp_path, design) == []
    _b, where = _build(tmp_path / "x", design)
    lines = _parm(where, "note1").split("\n")
    codes = [x.split(" ")[0] for x in lines[1:-2]]
    assert codes == [x.split(" ")[0] for x in HEAD.split("\n")[1:-1]] + list(TEXTS)
    assert lines[1 + codes.index(name.lower())].startswith(line)


def test_a_text_of_several_lines_stays_below_the_head(tmp_path):
    _b, where = _build(tmp_path, {"operators": [_note(parameters={
        "Bodytext": "clone 0 a\nenablecloning 0 off", "Titletext": 'a "b"'})]})
    text = _parm(where, "note1")
    assert text.startswith(HEAD + "Bodytext ") and text.count("\nTitletext ") == 1


@pytest.mark.parametrize("note", [
    _note(external_tox="C:/x/note.tox"),
    _note(parameters={"externaltox": "C:/x/note.tox"}),
    _note(parameters={"clone": "../master", "Titletext": "x"}),
    _note(parameters={"clone": CLONE, **TEXTS}, operators=[_noise("t")])],
    ids=["loaded from a file", "a parameter loads it", "the clone of another", "both"])
def test_one_that_something_else_fills_is_left_as_it_is(tmp_path, note):
    design = {"operators": [note, _note("master")]}
    assert _both_say(tmp_path, design) == []
    _b, where = _build(tmp_path / "x", design)
    assert "AnnotateExt" not in _parm(where, "note1")
    assert _parm(where, "master") == HEAD + "?\n"


@BOTH
def test_another_component_gets_none_of_it(tmp_path, tox):
    design = {"operators": [{"name": "b", "type": "base", "family": "COMP"},
                            {"name": "t", "type": "text", "family": "COMP"}]}
    _b, where = _build(tmp_path, design, tox)
    for name in "bt":
        assert "clone" not in _parm(where, name) and "Annotate" not in _parm(where, name)


# -- what is not built whole --------------------------------------------------------------
@BOTH
def test_values_beside_operators_inside_are_lost_and_named(tmp_path, tox):
    inside = [{"name": "t", "type": "text", "family": "DAT", "content": "x"}]
    design = {"operators": [_note(parameters=TEXTS, operators=inside),
                            _note("quiet", operators=inside)]}
    said = _both_say(tmp_path, design, tox)
    assert len(said) == 1 and "quiet" not in said[0], said
    for word in ("'note1'", '"Titletext"', '"Bodytext"', "beside it", '"position"'):
        assert word in said[0], (word, said[0])
    _b, where = _build(tmp_path / "x", design, tox)
    assert "clone" not in _parm(where, "note1")


def test_a_parent_of_the_parent_form_has_operators_inside(tmp_path):
    design = {"operators": [_note(parameters=TEXTS), _noise("t", parent="note1")]}
    said = _both_say(tmp_path, design, tox=True)
    assert len(said) == 1 and '"Titletext"' in said[0]


@pytest.mark.parametrize("given", [
    {"Backcolorr": 0.2}, {"titletext": "x"}, {"Titletext": {"expr": "me.name"}},
    {"Titletext": {"value": "x"}}], ids=["colour", "letter case", "expression", "object"])
def test_every_name_of_the_clone_counts_as_lost(tmp_path, given):
    said = _both_say(tmp_path, {"operators": [_note(parameters=given,
                                                    operators=[_noise("t")])]})
    assert len(said) == 1 and next(iter(given)).lower() in said[0].lower()
    assert _both_say(tmp_path / "x", {"operators": [_note(
        parameters={"display": True}, operators=[_noise("t")])]}) == []


@BOTH
def test_declared_parameters_take_the_place_of_its_own(tmp_path, tox):
    """Read in 2025.33550, with the lines and without: nothing is shown."""
    design = {"operators": [_note(parameters=TEXTS, customPars=[
        {"name": "Titletext", "style": "Str"}, {"name": "Bodytext", "style": "Str"}])]}
    said = _both_say(tmp_path, design, tox)
    assert len(said) == 1 and EMPTY in said[0] and '"customPars"' in said[0]
    _b, where = _build(tmp_path / "x", design, tox)
    assert "clone" not in _parm(where, "note1")
    # followed: without them the note is whole
    del design["operators"][0]["customPars"]
    assert _both_say(tmp_path / "y", design, tox) == []


@pytest.mark.parametrize("off", [
    {"enablecloning": False}, {"enablecloning": 0}, {"enablecloning": "off"},
    {"enablecloning": {"value": False}}, {"clone": ""}], ids=str)
def test_one_whose_clone_is_switched_off_is_empty(tmp_path, off):
    design = {"operators": [_note("a1", parameters={**TEXTS, **off}),
                            _note("a2", parameters=off)]}
    said = _both_say(tmp_path, design)
    assert len(said) == 1 and EMPTY in said[0] and "'a1', 'a2'" in said[0], said
    _b, where = _build(tmp_path / "x", design)
    assert "AnnotateExt" not in _parm(where, "a1")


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
