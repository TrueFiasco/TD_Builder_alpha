"""Ticket 154: a DAT's ``file`` that is not its text is kept.

Ticket 17's link (ticket 72: embedded by default) took the ``file`` parameter of every DAT
as the DAT's own text file. That is right for the DATs whose ``file`` TouchDesigner loads
into the DAT (Text DAT, Table DAT, the Execute DATs: each has ``syncfile`` and
``loadonstart`` beside ``file``). A File In DAT or a Media File Info DAT reads its ``file``
at run time: a standalone build dropped the parameter, warned "text embedded", and the
build answer said self-contained.

The DATs that hold their own text in ``file`` are an explicit list in the engine
(``core/param_names.DATS_WITH_OWN_TEXT_FILE``), held against the KB here. Every other DAT
keeps ``file`` as the design gives it, and ticket 128's rule lists the file.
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

from core import file_parameters, param_names  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402

BOTH = pytest.mark.parametrize("tox", [True, False], ids=["tox", "toe"])
OWN_TEXT = {"DAT:text", "DAT:table", "DAT:execute", "DAT:chopexec", "DAT:datexec",
            "DAT:opexec", "DAT:panelexec", "DAT:parexec", "DAT:pargroupexec"}


# --------------------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------------------

def test_the_list_of_dats_with_their_own_text_in_file():
    assert param_names.DATS_WITH_OWN_TEXT_FILE == OWN_TEXT
    # Each is in the measured list of parameters that name a file (ticket 128).
    for token in OWN_TEXT:
        assert file_parameters.style(token, "file") == "File", token


@pytest.mark.requires_kb
def test_every_dat_of_the_kb_with_a_file_parameter_is_on_one_side():
    """A DAT holds its own text in ``file`` exactly when TouchDesigner gives it the two
    parameters that keep the text and the file together, ``syncfile`` and
    ``loadonstart``; every other DAT with ``file`` reads or writes a file of its own."""
    from core import kb_operators, starting_values
    own, other = set(), set()
    for rec in kb_operators.entries():
        if rec.type != "operator" or rec.family.upper() != "DAT":
            continue
        codes = {p.code for p in rec.parameters}
        if "file" in codes:
            token = starting_values.token_of(rec._asdict())
            (own if {"syncfile", "loadonstart"} <= codes else other).add(token)
    assert own == param_names.DATS_WITH_OWN_TEXT_FILE
    # The other side, named: none of them is taken as a text file.
    assert {"DAT:filein", "DAT:mediafileinfo", "DAT:mpcdi", "DAT:clip", "DAT:fileout"} <= other
    assert not other & param_names.DATS_WITH_OWN_TEXT_FILE


@pytest.mark.parametrize("token, params, op_file, taken, left", [
    # a DAT with its own text: taken as before
    ("DAT:text", {"File": "a.txt", "syncfile": True, "x": 1}, None,
     {"file": "a.txt", "syncfile": True}, {"x": 1}),
    # a DAT that reads its file: nothing taken, the parameter stays as given
    ("DAT:filein", {"file": "media/a.txt", "x": 1}, None, None,
     {"file": "media/a.txt", "x": 1}),
    ("DAT:mediafileinfo", {"File": "media/clip.mov"}, None, None, {"File": "media/clip.mov"}),
    # its operator field becomes the parameter, unless the parameter is given too
    ("DAT:filein", {"x": 1}, "media/a.txt", None, {"x": 1, "file": "media/a.txt"}),
    ("DAT:filein", {"File": "media/b.txt"}, "media/a.txt", None, {"File": "media/b.txt"}),
    # a DAT the list does not know: nothing is dropped
    ("DAT:nosuch", {"file": "a.txt"}, None, None, {"file": "a.txt"}),
])
def test_only_a_dat_with_its_own_text_gives_up_its_file(token, params, op_file, taken, left):
    assert param_names.take_file_link(params, op_file, token) == taken
    assert list(params.items()) == list(left.items())


# --------------------------------------------------------------------------------------
# The build
# --------------------------------------------------------------------------------------

def _build(tmp_path, operators, tox, **extra):
    """Build up to the collapse step; the builder."""
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox({"operators": copy.deepcopy(operators), **extra}, "p")
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design({"operators": copy.deepcopy(operators), **extra}, "p")
    return b


def _parm(tmp_path, name):
    return next(Path(tmp_path).rglob(f"{name}.parm")).read_text(encoding="utf-8")


def _where(tox):
    return "beside the .toe that loads p.tox" if tox else "beside p.toe"


def _embedded(b):
    return [w for w in b.build_warnings if "is not linked" in w]


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("op, code", [
    ({"name": "in1", "type": "filein", "family": "DAT",
      "parameters": {"file": "media/data.txt"}}, "file"),
    ({"name": "in1", "type": "filein", "family": "DAT", "file": "media/data.txt"}, "file"),
    ({"name": "in1", "type": "mediafileinfo", "family": "DAT",
      "parameters": {"file": "media/data.txt"}}, "file"),
], ids=["File In DAT", "File In DAT, the operator field", "Media File Info DAT"])
def test_a_dat_that_reads_its_file_keeps_it(tmp_path, tox, op, code):
    for place, way in (("both", {}), ("one", {"standalone": True})):
        b = _build(tmp_path / place, [op], tox, **way)
        lines = _parm(tmp_path / place, "in1").splitlines()
        assert "file 0 media/data.txt" in lines and not [ln for ln in lines if "syncfile" in ln]
        assert _embedded(b) == [] and b._linked_files == []     # not taken for its own text
        assert b.files_needed() == (f"the 1 file(s) and folder(s) its parameters name by "
                                    f"relative path, {_where(tox)}: 'media/data.txt' (in1 file)")


@pytest.mark.requires_kb
@BOTH
def test_its_file_by_a_path_that_is_not_relative_is_kept_and_flagged(tmp_path, tox):
    """A text file must sit in the output folder (ticket 17's check); a file a DAT reads
    is the design's to name, and ticket 128's rule flags a path that is not relative."""
    op = {"name": "in1", "type": "filein", "family": "DAT",
          "parameters": {"file": "C:/media/data.txt"}}
    b = _build(tmp_path, [op], tox)
    assert "file 0 C:/media/data.txt" in _parm(tmp_path, "in1").splitlines()
    assert "by a path that is not relative" in b.files_needed()
    assert "'C:/media/data.txt' (in1 file)" in b.files_needed()


@pytest.mark.requires_kb
@BOTH
def test_a_linked_build_keeps_it_as_a_parameter_too(tmp_path, tox):
    op = {"name": "in1", "type": "filein", "family": "DAT",
          "parameters": {"file": "media/data.txt"}}
    b = _build(tmp_path, [op], tox, standalone=False)
    assert "file 0 media/data.txt" in _parm(tmp_path, "in1").splitlines()
    assert b.files_not_written() == []          # nothing is held for it either (ticket 208)
    assert not (Path(tmp_path) / "media" / "data.txt").exists()   # nothing is written for it
    assert "'media/data.txt' (in1 file)" in b.files_needed()


@pytest.mark.requires_kb
@BOTH
def test_a_text_dat_of_a_standalone_build_embeds_its_file(tmp_path, tox):
    """Ticket 72's case: the Text DAT's file is its text."""
    op = {"name": "t1", "type": "text", "family": "DAT", "file": "media/notes.txt",
          "text": "hello"}
    b = _build(tmp_path, [op], tox, standalone=True)
    assert "file " not in _parm(tmp_path, "t1")
    assert len(_embedded(b)) == 1
    assert b.files_needed().startswith("none: ")
