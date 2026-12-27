"""Nothing a design names is lost: the parts a built file must hold, and the check that it does.

A design names operators and carries text (shaders, scripts, table rows). A build that
leaves one of them out and still answers SUCCESS hands over a file that looks finished
and is not. This module is what td_validate and both builders share so that cannot
happen without a word:

  ``settle(design)``
      reads the design once (``core/design.py``) and works out where every part of it
      is written: each operator with its token, each text with the DAT that holds it.
      What no build writes is a sentence in ``Parts.problems``; td_validate refuses the
      design with it and both builds stop on it before they write a file.
  ``missing(parts, folder, ...)``
      the build's own check. After the last file is written and before the answer, it
      reads the folder back: every operator of the design is there with its token and
      every text is in its DAT. What is not there is named, and the build fails.

What ``settle`` refuses:

  a component described twice that cannot be one node        (``design.joined``)
  a ``"parent"`` nobody can follow                      (``parent_form.folded``)
  two nodes of one name in one place
      the second would be written over the first. Two names that differ only in letter
      case are one file on Windows and macOS (ticket 240), so they are one name here, for
      a helper DAT the build makes too.
  a name TouchDesigner does not take                        (``core/op_names.py``)
  an operator or a wire listed where no build reads it
      under a second key of one node (the same list again is no loss), inside an operator
      that is no component, inside a component that loads its inside from a file, in a key
      that holds something else than a list, or as anything that is not an object.
  parameters that are no object of names, a component's name or file that is no text
  a node whose type nobody can judge
      an operator inside a component with no type, any node with a family that is none or
      with an empty type. (An operator of the top level has its sentence from
      td_validate's own check of a type, which td_build_project asks too.)
  ``"flags"`` that is no object, or a flag whose value says neither on nor off;
  ``"standalone"`` that says neither yes nor no; ``"table_data"`` that is no object of rows.
  an operator with no name
      The build wrote it as ``op0``, a name no wire of the design can know. A
      ``containers`` entry that leaves the name out is named ``container``.
  a number, true or an object where a text belongs (ticket 242)
  a text with half a letter in it, which no file can hold (``half_letters.py``, ticket 260)
  a text with no DAT to hold it
      a text field on a node that has no DAT for it, one text or one table given in two
      places with two contents, rows in ``table_data`` for a name no Table DAT has, rows
      given as objects, rows or a list of lines for a DAT that is no Table DAT.
      The sentence names the field that works: the field of each helper DAT the operator
      has, or a Text DAT named in ``callbacks`` for an operator that has that parameter
      and no helper (ticket 270).
  a text of its own on an OSC Out or UDP Out DAT (``keeps_no_text``)
      TouchDesigner fills these DATs itself and throws the text away (ticket 296). An
      Art-Net DAT was not read: its text is written, with a warning (``Parts.unread_texts``).
  a text as the value of the parameter that names a helper DAT
      ``"parameters": {"callbacks": "def onCook(...):\n ..."}``: a value with a line
      break is no name, no path and no pattern, the build would write it as the
      parameter's value and the operator would get no helper DAT at all (ticket 270).
      With a space or a bracket and no line break it is a warning (``Parts.link_texts``).
  a compute shader where the pixel shader goes, and the name of a file as a text (ticket 268)
      ``"shader"`` of a GLSL TOP is its pixel shader (``_for_compute``), and a shader or a
      script that is one word ending in .frag or .py is no code (``_file_as_text``).
  two texts for one file
      two operators whose links name one DAT, two DATs of a linked build that name one
      ``file``; a cell the file a design names for a table cannot hold.
  a text beside a link that cannot be followed
      an operator that carries a shader and also sets the link parameter of the DAT the
      shader goes in (``pixeldat``, ``computedat``, ``callbacks`` ...). The text belongs
      in the DAT the link names: the build makes it when the design has no operator of
      that name (``Parts.docked_as``), a DAT of the design that has no text takes it
      (``Parts.given``), a DAT with the same text is left alone. A DAT with another
      text, an operator that is no DAT, or a link that is not the name of an operator
      beside it is a refusal.

What ``settle`` reads as the author meant it (``_adapted``; the design is not written to):

  a text field that holds the name of a DAT beside the operator
      ``"callbacks": "timer1_callbacks"`` is the link to that DAT.
  ``table_data`` under the name of a table the build docks to an operator
      ``"ramp1_keys"`` holds the keys of ``ramp1``.

What ``settle`` says and builds (``Parts.guesses``, ticket 257): an operator below the top
level whose type names no family and is the name of operators of more than one
(``"null"``) takes the family of an operator it is wired to, else of the one listed just
before it, else the builder's guess (``core/family_guess.py``, the owner's ruling of 24
December 2026): ``settle`` reads the design with that family written in and each wire it
cannot keep left out, and both tools say it in one sentence at every depth
(``family_guess.said``); never a refusal. A ``containers`` entry that names no family and
lists something inside it is the component of its word (``design.entry_family``:
``"null"`` is the Null COMP); one with nothing inside it is built as before and said
(``guessed_family``), and one whose word no component has (``"noise"``) is built as before,
and said (``no_component``). At the top level such an operator is refused (``no_family``).

The fields a text is read from, and the order, are here once (``docked_text``,
``dat_script``, ``table_places``), and so is what rows a value stands for
(``table_rows``); the builder asks these and no longer reads the fields itself, so what
``settle`` expects is what the builder writes. The build's own check (``missing``) does
not: it splits the design's text and reads the files with code of its own, so that a fault
of the writer is a lost part and not a fault both have.
"""
from __future__ import annotations

import itertools
import json
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import design as _design
from . import family_guess as _family_guess
from . import loaded_component as _loaded
from . import node_layout as _layout
from . import op_names as _op_names
from . import op_paths as _op_paths
from . import op_types as _op_types
from . import operator_flags as _operator_flags
from . import param_names as _param_names
from . import param_values as _values
from . import parm_text as _parm_text
from . import project_name as _project_name

# The seven families in the order the sentences name them.
FAMILY_ORDER = ("CHOP", "TOP", "SOP", "MAT", "DAT", "COMP", "POP")

# Which design fields carry the text of an operator's docked DAT, by the DAT's role. A
# role that is not listed is read from the field of its own name.
ROLE_FIELDS = {
    "pixel":     ["shader", "pixel", "pixelshader", "pixel_shader", "fragment", "frag",
                  "content", "text"],
    "compute":   ["compute", "computeshader", "compute_shader"],
    "vertex":    ["vertex", "vertexshader", "vertex_shader", "vert"],
    "callbacks": ["callbacks", "script", "callback"],
    "rules":     ["rules"],
}
# The compute role of an operator with no pixel DAT (a GLSL POP) also reads these.
GENERIC_FIELDS = ["shader", "content", "text"]
# The fields a DAT's own text is read from, and its rows, each in the order read.
SCRIPT_FIELDS = ("script", "text", "textContent", "content")
ROWS_FIELDS = ("content", "rows", "data", "tableData")
# Those of them that name no place for the text. On a DAT that keeps its script in the
# callbacks DAT beside it (``script_in_callbacks``) one string there is that script.
OWN_TEXT_FIELDS = ("text", "textContent", "content")
# The field a sentence names for the text of a helper DAT, by the DAT's role; a role that
# is not listed is named by the first field it is read from.
NAMED_FIELD = {"pixel": "pixel_shader", "compute": "compute_shader", "vertex": "vertex_shader"}
# The fields a design may mean a script by, on an operator that has no helper DAT for one.
SCRIPT_MEANT = tuple(ROLE_FIELDS["callbacks"]) + OWN_TEXT_FIELDS
# The places a Table DAT is given its rows in on the operator itself: any of the fields
# above as a list of rows, and the script fields also as text with one row a line. A text
# in a field of rows is refused: it may be tabs or commas, and a Table DAT knows only tabs.
# No other DAT holds rows. One was read: TouchDesigner 2025.33550 shows a Text DAT that has a
# table file beside it empty. The rest is inferred: Select, Merge or Null make their own, and
# Script, In, Out or FIFO were not read. (Rows on an Art-Net DAT are written: ``holds_rows``.)
TABLE_FIELDS = tuple(dict.fromkeys(SCRIPT_FIELDS + ROWS_FIELDS))
# Every field a design may carry text or rows in.
TEXT_FIELDS = tuple(sorted({f for fields in ROLE_FIELDS.values() for f in fields}
                           | set(SCRIPT_FIELDS) | set(ROWS_FIELDS)))

_PLAIN_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# --------------------------------------------------------------------------------------
# The fields a text is read from
# --------------------------------------------------------------------------------------

def is_text(value) -> bool:
    """``value`` is text or rows a design carries: a string with something in it, or a
    list that is not empty."""
    return (isinstance(value, str) and bool(value.strip())) or \
        (isinstance(value, list) and bool(value))


def script_in_callbacks(token: str, specs: Optional[dict]) -> bool:
    """The operator a build writes as ``token`` is a DAT whose script TouchDesigner runs
    from the callbacks DAT beside it: a Script DAT, a Web Server DAT, an OSC In DAT and 25
    other kinds. Such a DAT keeps no script of its own, so one string a design gives it in
    ``text``, ``textContent`` or ``content`` is the text of that callbacks DAT (ticket 270:
    it was written into the operator's own text, which nothing runs, and the callbacks DAT
    got the default script). ``specs`` is the docked-DAT table, keyed by token.

    Whoever reads a text field asks here and hands the answer to ``docked_text`` and
    ``dat_script``: td_validate (``settle``), the layout and both builders."""
    return str(token).startswith("DAT:") and any(
        spec.get("role") == "callbacks" and spec.get("dat") == "text"
        for spec in (specs or {}).get(token) or ())


# The DATs with the parameter ``callbacks`` whose content is a list TouchDesigner makes, and
# which get no callbacks DAT from a build: what is in that list.
_LISTS = {"DAT:oscout": "the messages it gets", "DAT:udpout": "the messages it gets",
          "DAT:artnet": "the devices it finds"}
# Of these, the ones nobody has seen load with a text: the Art-Net DAT asks the network for
# devices as soon as it exists.
_NOT_READ = frozenset({"DAT:artnet"})


def keeps_no_text(token: str) -> bool:
    """The operator a build writes as ``token`` is a DAT that cannot hold a text of the
    design: an OSC Out or UDP Out DAT (ticket 296). TouchDesigner 2025.33550 drops their
    ``.text`` file when it loads them, whether it holds a script or rows, and only its log
    says so. Not read: rows in a ``.table`` file."""
    return token in _LISTS and token not in _NOT_READ


def is_no_text(value) -> bool:
    """``value`` is given and can be neither text nor rows: a number (also 0), true, an
    object. No build writes it as a text, so ``settle`` refuses it (ticket 242). ``false``
    says that there is none, as ``null`` and an empty text do."""
    return isinstance(value, (int, float)) and value is not False \
        or isinstance(value, dict) and bool(value)


def _first_text(op: dict, fields) -> Tuple[Optional[str], Any]:
    """(field, value) of the first of ``fields`` that holds a text; where none does, of the
    first that holds a list, then a blank text; or (None, None). None of these, nor what
    ``is_no_text``, hides the text beside it."""
    for holds in (lambda v: isinstance(v, str) and is_text(v),
                  lambda v: isinstance(v, list) and v,
                  lambda v: isinstance(v, str) and v):
        for field in fields:
            if holds(op.get(field)):
                return field, op[field]
    return None, None


def role_fields(role: str, allow_generic: bool = False, in_callbacks: bool = False) -> List[str]:
    fields = list(ROLE_FIELDS.get(role, [role]))
    if allow_generic and role == "compute":
        fields += GENERIC_FIELDS
    if in_callbacks and role == "callbacks":
        fields += OWN_TEXT_FIELDS
    return fields


def named_field(role: str) -> str:
    """The field a sentence tells a design to give the text of the helper DAT of ``role``
    in: ``callbacks``, ``pixel_shader``, ``keys``."""
    return NAMED_FIELD.get(role) or role_fields(role)[0]


def docked_text(op: dict, role: str, allow_generic: bool = False,
                in_callbacks: bool = False) -> Tuple[Optional[str], Any]:
    """(field, value) of the text ``op`` carries for the docked DAT of ``role``, in the
    first of the role's fields that holds one (``_first_text``), or (None, None).

    ``allow_generic``: the compute role also reads ``shader`` / ``content`` / ``text``.
    That is the GLSL POP, a compute-only operator whose shader a design writes under
    ``shader``; it is off for an operator that also has a pixel DAT (a GLSL TOP), whose
    ``shader`` is the pixel shader and must not land in the compute DAT as well.

    ``in_callbacks`` (``script_in_callbacks``): the callbacks role also reads ``text``,
    ``textContent`` and ``content``, after its own fields and only as one string: a list
    there is no script."""
    named = role_fields(role, allow_generic)
    fields = role_fields(role, allow_generic, in_callbacks)
    return _first_text({field: op.get(field) for field in fields
                        if field in named or isinstance(op.get(field), str)}, fields)


def dat_script(op: dict, in_callbacks: bool = False) -> Tuple[Optional[str], Any]:
    """(field, value) of a DAT's own text: the first of ``script``, ``text``,
    ``textContent``, ``content`` that holds one (``_first_text``).

    ``in_callbacks`` (``script_in_callbacks``): of a DAT that keeps its script in a
    callbacks DAT only ``script`` is its own text as well, as it always was; the other three
    belong to the callbacks DAT (``docked_text``)."""
    return _first_text(op, [field for field in SCRIPT_FIELDS
                            if not (in_callbacks and field in OWN_TEXT_FIELDS)])


def table_places(op: dict, table_data, name) -> List[Tuple[str, Any]]:
    """Every place the design gives the rows of the Table DAT ``op``, called ``name``, in
    the order they are read: [(field, value)], the design's own ``table_data`` last. The
    build writes the first; ``settle`` refuses a design in which they are not all the same
    rows, and a text in a field of rows."""
    found = [(field, op.get(field)) for field in TABLE_FIELDS]
    if isinstance(table_data, dict):
        found.append(("table_data", table_data.get(name)))
    return [(field, value) for field, value in found
            if is_text(value) and (field in SCRIPT_FIELDS or isinstance(value, list))]


def plain_name(value) -> bool:
    """``value`` is the name of an operator, as a link parameter gives a DAT beside its
    operator: not a path, not an expression."""
    return isinstance(value, str) and bool(_PLAIN_NAME.match(value))


def tsv_rows(text: str) -> List[List[str]]:
    """The rows of a table given as tab-separated text, one row a line, however its lines
    end (``\\n``, ``\\r\\n`` or ``\\r``: a carriage return is in no cell). A row that begins
    with an empty cell keeps it."""
    lines = str(text).replace("\r\n", "\n").replace("\r", "\n").strip("\n").split("\n")
    return [line.split("\t") for line in lines]


def cell_text(cell) -> str:
    """The text of one cell of a table: ``null`` is an empty cell (ticket 213; it was
    written as the word None)."""
    return "" if cell is None else str(cell)


def table_rows(value) -> List[List[str]]:
    """The rows a value of a design stands for, as lists of cells of text. The one answer
    for every place that takes rows (``rows``, ``content``, ``data``, ``tableData``,
    ``table_data`` in the design or as the tool's argument, ``keys`` and the other tables
    an operator carries for a helper DAT):

      a list of lists               one row each
      a list with no list in it     ONE row, ``["a", "b", "c"]`` (what the builder always
                                    wrote for it)
      a list that mixes the two     one row each; an item that is no list is a row of one
                                    cell, ``null`` an empty row
      text                          one row a line, its cells between tabs, as TouchDesigner
                                    reads the text of a Table DAT (``content``, ``keys``;
                                    ``rows`` and ``table_data`` take a list)
      anything else, and nothing    no rows"""
    if isinstance(value, str):
        return tsv_rows(value) if value.strip() else []
    if not isinstance(value, list) or not value:
        return []
    if not any(isinstance(row, list) for row in value):
        value = [value]
    return [[cell_text(cell) for cell in
             ([] if row is None else row if isinstance(row, list) else [row])]
            for row in value]


def table_file_text(value) -> str:
    """What the file of a linked table holds: text as the design gives it, with one kind of
    line end (a carriage return is in no cell), else the rows, one a line."""
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    return "".join("\t".join(row) + "\n" for row in table_rows(value))


def linked_bytes(value, table: bool, file: str = "") -> bytes:
    """What a linked build writes into ``file``, the file of a helper DAT that holds ``value``."""
    from . import dat_files                      # it reads this module
    return (dat_files.linked_text(file, value) if table else value).encode("utf-8")


def _tabs_in_cells(value) -> bool:
    """Rows a tab-separated file cannot hold: a cell has a tab or a line end in it."""
    return isinstance(value, list) and any(
        c in cell for row in table_rows(value) for cell in row for c in "\t\n\r")


def rows_problem(value, whose: str, where: str) -> Optional[str]:
    """The sentence for rows no build can read, or None: rows given as objects. Whether
    their keys are a row of the table is the author's to say."""
    if not isinstance(value, list) or not any(
            isinstance(cell, dict) for row in value
            for cell in ([row] if not isinstance(row, list) else row)):
        return None
    return (f"The rows of {whose} are given in {where} as objects, and no build can tell "
            f"whether their keys are a row of the table. Write each row as a list of cells, "
            f"the headings first if the table has them, e.g. "
            f"[[\"name\", \"value\"], [\"a\", 1]].")


def _trimmed(rows: List[List[str]]) -> List[List[str]]:
    """Rows without the empty cells and the empty rows at their ends, which a table file
    does not tell apart from none."""
    out = []
    for row in rows:
        row = list(row)
        while row and row[-1] == "":
            row.pop()
        out.append(row)
    while out and not out[-1]:
        out.pop()
    return out


def same_text(a, b) -> bool:
    """Two texts a design carries are the same, or two values stand for the same rows."""
    if isinstance(a, str) and isinstance(b, str) and \
            a.replace("\r\n", "\n") == b.replace("\r\n", "\n"):
        return True
    return same_rows(a, b) if isinstance(a, list) or isinstance(b, list) else False


def own_text(spec: dict, value) -> bool:
    """``value`` is a text of the design's own for the helper DAT of ``spec``, and not the
    default text the DAT has without one. Line ends, and white space at the end of a line or of
    the text, make no other text. The one word on which helper DATs get a file (owner ruling,
    ticket 336; ``design.LINKED_BY_DEFAULT`` says whether a build links any)."""
    def plain(text):
        rows = table_rows(text) if spec["dat"] == "table" else [
            [line] for line in (text or "").replace("\r\n", "\n").split("\n")]
        rows = ["\t".join(map(str, row)).rstrip() for row in rows]
        return "\n".join(rows).rstrip()
    return bool(value) and plain(value) != plain(spec.get("stub"))


def same_rows(a, b) -> bool:
    """Two values, text or lists, stand for the same rows of a table."""
    return _trimmed(table_rows(a)) == _trimmed(table_rows(b))


# --------------------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------------------

def one_file(name: str) -> str:
    """``name`` as Windows and macOS tell file names apart: without its capitals. Each
    node is a file of its own name, so two names that give the same here cannot stand in
    one place."""
    return _project_name.without_capitals(str(name))


def file_key(path) -> str:
    """``path``, below the output folder, in the one spelling of a file."""
    return _project_name.one_spelling(path)


# --------------------------------------------------------------------------------------
# The parts of a design
# --------------------------------------------------------------------------------------

class Text:
    """One text or one set of rows a design carries.

    ``node``    the node that carries it (``None`` for an entry of ``table_data``)
    ``field``   the field it is in
    ``value``   the text, or the rows
    ``dat``     the path of the DAT that holds it in the built file
    ``kind``    ``"text"`` or ``"table"``: the file the DAT keeps it in
    """
    __slots__ = ("node", "field", "value", "dat", "kind")

    def __init__(self, node, field, value, dat, kind):
        self.node, self.field, self.value, self.dat, self.kind = node, field, value, dat, kind

    def __repr__(self):
        return f"<Text {self.field!r} in {self.dat} ({self.kind})>"


class Parts:
    """What a build of one design has to write (``settle``).

    ``design``     the design as read (``core/design.py``); ``design.network`` is what a
                   builder writes from
    ``problems``   one sentence for each part no build would write: td_validate refuses
                   the design with them, a build stops on them
    ``remarks``    one sentence for each thing the build does otherwise than the design
                   says, though nothing is lost: both tools give them as warnings
    ``notes``      one sentence for each entry of ``table_data`` that is ``null`` or an
                   empty text and leaves a table empty: a warning in both tools
    ``left_over``  one sentence for each list with more values than its operator has fields,
                   or written under names it does not have (``menu_values.left_over``,
                   ticket 242): a warning in both tools
    ``texts``      every text and every set of rows, with the DAT that holds it
    ``given``      {id(a DAT of the design): text or rows}: the text of the operator that
                   links this DAT, which carries none of its own; or the helper's default
                   text, when neither of the two carries any
    ``defaulted``  {id(a DAT of the design): name of the operator}: the DATs that hold the
                   default text of that operator's helper (ticket 167)
    ``docked_as``  {(id(an operator), suffix): name}: the helper DAT the build makes
                   under the name the operator's link parameter gives
    ``linked_as``  {(id(an operator), suffix): path}: the file of a helper DAT whose usual
                   file (``linked_name``) holds another text, one of this design or of
                   another project in the output folder
    ``warnings``   one sentence for each parameter whose text finds no operator of the
                   built file (core/op_paths.py, ticket 219): td_validate and both builds
                   say them, and build the design
    ``guesses``    one sentence for each node whose family was guessed because the
                   design names none and more than one has its word (core/family_guess.py;
                   a ``containers`` entry with nothing inside it too), and for each
                   ``containers`` entry whose word no component has (ticket 257): td_validate
                   and both builds
                   say them, and build the design
    ``link_texts`` one sentence for each parameter that names a helper DAT and holds a
                   space or a bracket (ticket 270): the same, a warning in both tools
    ``unread_texts`` one sentence for each Art-Net DAT a text is written into, which
                   TouchDesigner may throw away (ticket 296): a warning in both tools
    ``retired``    one sentence for each operator of a type TouchDesigner deprecated
                   (core/op_types.py, ticket 278): a warning in both tools. A renamed or
                   replaced type is refused by the semantic stage instead
    """

    def __init__(self, design):
        self.design = design
        self.problems: List[str] = []
        self.remarks: List[str] = []
        self.notes: List[str] = []
        self.left_over: List[str] = []
        self.texts: List[Text] = []
        self.given: Dict[int, Any] = {}
        self.defaulted: Dict[int, str] = {}
        self.docked_as: Dict[Tuple[int, str], str] = {}
        self.linked_as: Dict[Tuple[int, str], str] = {}
        self.warnings: List[str] = []
        self.guesses: List[str] = []
        self.guessed: list = []     # core/family_guess.Guess of each, for the build
        # [(path below the root, token built)] of every operator in ``guesses``: the one
        # list both answers give (core/family_guess.listed)
        self.families_guessed: list = []
        self.link_texts: List[str] = []
        self._links_judged: set = set()     # {(id(node), link parameter)} of link_texts
        self.unread_texts: List[str] = []
        self.retired: List[str] = []
        self._beside: Dict[int, dict] = {}
        self._names: set = set()
        try:
            for nodes in design.scopes().values():
                named = {n.name: n for n in nodes}
                self._names.update(named)
                for n in nodes:
                    self._beside[id(n.raw)] = named
        except Exception:  # noqa: BLE001 -- a design no reader can walk
            pass

    def beside(self, raw) -> Optional[set]:
        """The names of the design's nodes on the level of the node ``raw`` (itself
        among them), or None for a dict that is no node of the design."""
        named = self._beside.get(id(raw))
        return None if named is None else set(named)

    def names(self) -> set:
        """The names of all nodes of the design, at every level (not to be changed)."""
        return self._names

    def text_in(self, path: str, kind: str):
        """The text (``kind`` "text") or the rows ("table") the design puts in the DAT at
        ``path``, or None. A build asks for a helper DAT whose operator has no text for it:
        an operator that names its own helper (``"callbacks": "timer1_callbacks"`` on
        ``timer1``) shares the DAT with another one that links it and brings the text."""
        return next((t.value for t in self.texts if t.dat == path and t.kind == kind), None)

    def token_beside(self, raw, name) -> Optional[str]:
        """What the build writes for the design's node called ``name`` on the level of the
        node ``raw``: its token ("DAT:text", "CHOP:constant"), "" for a palette component,
        None when the design has no other node of that name there."""
        node = (self._beside.get(id(raw)) or {}).get(name)
        return None if node is None or node.raw is raw else written_token(node)

    def no_dat_beside(self, raw, name, only: str = "") -> Optional[str]:
        """What stands in the place of the helper DAT ``name`` of the operator ``raw``
        ("CHOP:constant", "palette component"), or None when nothing or a DAT does.

        A helper DAT of an operator is called ``<operator><suffix>``. The design's own DAT
        of that name is the helper; with any other node of that name the operator has no
        such helper, wherever the two stand in the list (tickets 160 and 167).

        ``only`` is the token of a helper that only an operator of its own kind is
        (``node_layout.own_kind_only``, ticket 280): the Info CHOP of an Engine COMP, the
        DMX Map DAT of a DMX Out POP. A DAT of another kind is then no such helper."""
        token = self.token_beside(raw, name)
        if token is None or (token == only if only else token.startswith("DAT:")):
            return None
        return token or "palette component"


def written_token(node) -> str:
    """The first line of the ``.n`` file the builder writes for ``node``
    (``design.Node.written_token``)."""
    return node.written_token


def is_dat(node) -> bool:
    """The build writes ``node`` as a DAT."""
    return (not node.is_container and not node.is_palette
            and written_token(node).startswith("DAT:"))


def holds_text(node) -> bool:
    """``node`` is a DAT that can hold a text of the design (``keeps_no_text``)."""
    return is_dat(node) and not keeps_no_text(written_token(node))


def is_table(node) -> bool:
    return is_dat(node) and "table" in written_token(node).lower()


def holds_rows(op: dict, token: str, table_data, name) -> bool:
    """The build writes the content of the DAT ``op``, called ``name``, as rows: a Table DAT.
    And an Art-Net DAT whose rows are all the design gives it: whether that one keeps them
    is not read (``_NOT_READ``), so it gets what is given, with a warning."""
    if token not in _NOT_READ:
        return token.startswith("DAT:") and "table" in token.lower()
    places = table_places(op, table_data, name)
    return bool(places) and all(
        field == "table_data" or field in ROWS_FIELDS and isinstance(value, list)
        for field, value in places)


def linked_name(spec: dict, child: str, component: str = "") -> str:
    """The file a linked build keeps the text of the helper DAT ``child`` in, below the
    output folder: ``shaders/glsl1_pixel.glsl``. For a .tox it is under the name of its
    ``component``, ``shaders/glow/glsl1_pixel.glsl``: TouchDesigner looks for it beside the
    project that loads the component, and takes whatever file of that name lies there (read on
    2025.33550, ticket 336)."""
    return "/".join(filter(None, (spec["file_dir"], component, f"{child}.{spec['file_ext']}")))


def _table_data(tree) -> dict:
    got = tree.network.get("table_data")
    return got if isinstance(got, dict) else {}


def _names(nodes, limit=5) -> str:
    shown = ", ".join(f"'{n.get('name', '?')}'" for n in nodes[:limit])
    return shown + (f" and {len(nodes) - limit} more" if len(nodes) > limit else "")


def _where(node) -> str:
    return f"inside '{'/'.join(node.scope)}'" if node.scope else "at the top level"


OPERATOR_FORM = '{"name": "noise1", "type": "TOP:noise"}'
COMPONENT_FORM = '{"name": "fx", "palette": "<component name>"}'


def component_not_text(label: str, raw: dict) -> Optional[str]:
    """What is wrong with a node that names its component with something that is no text, or
    None, for td_validate's check of the top level and for ``_form_problems`` at every level
    (ticket 290: the build looked the name up and stopped on a Python error)."""
    for key in ("palette", "external_tox", "externaltox"):
        if raw.get(key) and not isinstance(raw.get(key), str):
            return (f"{label}: \"{key}\" must be a string: a registered component name "
                    f"for \"palette\" (e.g. {COMPONENT_FORM}), a .tox file path for "
                    f"\"external_tox\".")
    return None


def component_problem(label: str, raw: dict) -> Optional[str]:
    """What is wrong with how a node names the component it loads, or None, for both places
    ``component_not_text`` is asked in: that, or two of them at once (ticket 267)."""
    return component_not_text(label, raw) or _loaded.two_components(label, raw)


def not_an_object(where: str, value=None) -> str:
    """The sentence for an entry among the operators or the containers that is no object,
    at any level and for both tools. A name there is the likely one (``value``): the
    operator is listed elsewhere."""
    if where.rpartition(".")[2].startswith("containers["):
        said = (f"{where} is not an object. Write each container as {{\"name\": \"box1\", "
                f"\"operators\": [{OPERATOR_FORM}]}}.")
    else:
        said = (f"{where} is not an object. Write each operator as {OPERATOR_FORM}, or "
                f"{COMPONENT_FORM} for a palette component.")
    if _design.usable_name(value) and "." in where:
        said += (f" An operator that is listed beside the component is put inside it with "
                 f"\"parent\": \"<the component's name>\" on '{value}'; take its name out of "
                 f"this list then.")
    return said


def no_name(where: str) -> str:
    """The sentence for an operator with no usable name, for td_validate's check of the
    top level and for ``_form_problems`` at every level."""
    return (f"{where} has no \"name\". Give every operator a unique name, e.g. "
            f"{{\"name\": \"noise1\", \"type\": \"TOP:noise\"}}.")


def no_rows(value) -> bool:
    """``value``, the rows of a table, is ``null`` or a text with nothing in it: it gives no
    rows, so rows given in another place stand (ticket 215). An empty list is a table that
    is meant to be empty."""
    return value is None or (isinstance(value, str) and not value.strip())


def table_data_problem(value) -> Optional[str]:
    """What is wrong with a ``"table_data"``, in the design or as the tools' argument, or
    None. Its rows were left out without a word when it was no object, and those of a table
    that gives no list (ticket 153). Rows given as text are named here as well: the refusal
    they got said that the Table DAT is no DAT (ticket 215)."""
    if value and not isinstance(value, dict):
        return (f"\"table_data\" is {_design.kind_of(value)}. Write it as an object of "
                f"{{table name: rows}}, e.g. \"table_data\": {{\"table1\": "
                f"[[\"name\", \"value\"], [\"a\", 1]]}}.")
    for name, rows in (value or {}).items():
        if not (no_rows(rows) or rows == {} or isinstance(rows, list)):
            return (f"\"table_data\" gives '{name}' {_design.kind_of(rows)} and no rows. "
                    f"Write them as a list of rows, e.g. \"{name}\": "
                    f"[[\"name\", \"value\"], [\"a\", 1]].")
    return None


def no_family(label: str) -> str:
    """The sentence for an operator that names no family, for td_validate's check of the
    top level and for ``_form_problems`` below it."""
    return (f"{label} has no operator family. Give \"type\": \"TOP:noise\" (or \"type\": "
            f"\"noise\" with \"family\": \"TOP\"); a palette component takes "
            f"\"palette\": \"<name>\" and an external .tox \"external_tox\": "
            f"\"<file>.tox\", with no type.")


def _one_of(families) -> str:
    """"a CHOP, TOP, SOP or POP"."""
    return "a " + (" or ".join(families) if len(families) < 3
                   else ", ".join(families[:-1]) + " or " + families[-1])


def no_component(label: str, word: str, families, inside: str, token: str) -> str:
    """The warning for a ``containers`` entry whose type names no family and is no
    component's word (``"noise"``): an entry is meant to be a component (ticket 257), and
    it is built as ``token``, as before. ``inside`` names what it lists inside it."""
    head = f"{label}: '{word}' is no component (it is {_one_of(families)}), and a containers " \
           f"entry is one"
    give = "Give it a component's type, e.g. \"type\": \"base\" (or no \"type\" for a " \
           "Container COMP)"
    other = "" if inside else (f", or list it among the operators with its family, e.g. "
                               f"\"type\": \"{token.partition(':')[0]}:"
                               f"{_family_guess.bare(word)}\"")
    return (f"{head}: it is built as {token}{f', with {inside} inside it' if inside else ''}"
            f". {give}{other}.")


def guessed_family(label: str, word: str, token: str, families, rather: str = "") -> str:
    """The warning for a ``containers`` entry with nothing inside it whose type names no
    family and is the name of operators of more than one: built as ``token``, as before
    (ticket 257). The sentence is ``core/family_guess.said``'s, the one an operator inside a
    component gets; ``rather`` is the family its example gives (COMP)."""
    return _family_guess.said(label, word, families, token, rather=rather)


def _at_the_top(tree) -> set:
    """The ids of the operators the design lists at its top level: td_validate's check of a
    top-level operator's type judges them."""
    listed = tree.listed_as.get("operators")
    return {id(tree.own(op)) for op in listed} if isinstance(listed, list) else set()


def entry_guesses(tree) -> Dict[int, str]:
    """{id of the entry's own object: its warning} for each ``containers`` entry whose type
    names no family and that is built as before (ticket 257), in design order:

      one whose word no component has, of an operator the KB has (``"noise"``)
          (``no_component``);
      one with nothing inside it whose word several families have, built as no component
          (``guessed_family``: the Select CHOP, the Select COMP the example).

    An entry that lists something inside it and whose word is a component's is that
    component (``core/design.entry_family``). An operator's guess is
    ``core/family_guess.py``'s."""
    top = _at_the_top(tree)
    out: Dict[int, str] = {}
    for node, label, kind, family in _typed_nodes(tree, top):
        if node.kind != "container" or _op_types.stated_family(kind, family):
            continue
        families = _op_types.families_of(kind)
        token = node.token or ""
        if families and "COMP" not in families:
            inside = _names([c.raw for c in node.children()]) if node.children() else ""
            out[id(node.given)] = no_component(label, kind.strip(), families, inside, token or "?")
        elif len(families) > 1 and token.partition(":")[0] in families \
                and token.partition(":")[0] != "COMP" and _op_types.is_operator(token):
            out[id(node.given)] = guessed_family(label, kind.strip(), token, families, "COMP")
    return out


def _typed_nodes(tree, top):
    """(node, how a sentence names it, its type, its family) of each node whose type is
    judged below the top level: no palette, external .tox or parent, a type that is text."""
    for node in tree.in_design_order():
        raw = node.raw
        kind, family = raw.get("type"), raw.get("family")
        if node.kind == "parent" or node.is_palette or node.is_external \
                or id(node.given) in top or not isinstance(kind, str) or not kind.strip() \
                or not (family is None or isinstance(family, str)):
            continue
        name = raw.get("name")
        yield node, tree.place_of(node) + (f" ('{name}')" if name else ""), kind, family


def not_a_family(label: str, family: str, families) -> str:
    return (f"{label}: '{family}' is not an operator family. Use one of "
            f"{', '.join(families)}, e.g. \"type\": \"TOP:noise\".")


def _form_problems(tree) -> List[str]:
    """Nodes a build would write although nobody can say what they are, and ``"flags"``
    that no build can read (tickets 143 and 145). Each sentence starts with the place the
    design lists the node in."""
    out: List[str] = []
    at_the_top = _at_the_top(tree)

    def blank(value) -> bool:
        return value is None or (isinstance(value, str) and not value.strip())

    for node in tree.in_design_order():
        raw = node.raw
        if node.kind == "parent":        # made up for a parent nobody describes
            continue
        entry = node.kind == "container"
        name = raw.get("name")
        label = tree.place_of(node) + (f" ('{name}')" if name else "")
        if not _design.usable_name(name) and not (entry and "name" not in raw):
            out.append(no_name(tree.place_of(node)))
        flags = raw.get("flags")
        if flags is not None and not isinstance(flags, dict):
            out.append(f"{label}: \"flags\" is {_design.kind_of(flags)}. Write it as an "
                       f"object, \"flags\": {{\"viewer\": true}}.")
        for flag, value in _operator_flags.unreadable(flags):
            said = (json.dumps(value, ensure_ascii=False) if isinstance(value, (str, int, float))
                    else _design.kind_of(value))
            out.append(f"{label}: the flag \"{flag}\" is {said}. Write true or false.")
        if node.is_palette or node.is_external:
            wrong = component_problem(label, raw)
            out.extend([wrong] if wrong else [])
            continue
        kind, family = raw.get("type"), raw.get("family")
        if not (blank(kind) or isinstance(kind, str)) or \
                not (blank(family) or isinstance(family, str)):
            continue                     # not text: td_validate's own sentence names it
        if id(node.given) in at_the_top:
            continue                     # judged as a top-level operator's type is
        no_type = (f"{label} has no operator type. Give \"type\": \"TOP:noise\" (or "
                   f"\"type\": \"noise\" with \"family\": \"TOP\")."
                   if not entry else
                   f"{label} has no operator type. Give the component's, e.g. \"type\": "
                   f"\"COMP:base\", or leave \"type\" out for a Container COMP.")
        if entry and "type" not in raw:
            continue                     # a containers entry is a Container COMP
        stated_family = "" if blank(family) else family.strip().upper()
        if stated_family and stated_family not in _op_types.FAMILIES:
            out.append(not_a_family(label, stated_family, FAMILY_ORDER))
        elif blank(kind):
            out.append(no_type if entry or stated_family else no_family(label))
        else:
            written, _, base = node.token.partition(":")
            if written not in _op_types.FAMILIES and written:
                out.append(not_a_family(label, written, FAMILY_ORDER))
            elif not base.strip():
                out.append(no_type)
    return out


def _names_not_taken(tree) -> List[str]:
    """One sentence for each node with a name TouchDesigner does not take
    (``core/op_names.py``), with a name no node beside it has."""
    taken = {scope: {n.name.lower() for n in nodes} for scope, nodes in tree.scopes().items()}
    # the components beside each node whose list a design writes (ticket 251)
    holders = {scope: {n.name for n in nodes if (n.is_container or _design.is_comp_type(n.raw))
                       and not n.is_palette and not n.is_external}
               for scope, nodes in tree.scopes().items()}
    # the components of the top level whose operators name them with "parent"
    parents = {str(n.raw.get("parent")).strip("/") for n in tree.walk()
               if isinstance(n.raw.get("parent"), str)}

    def into_holders(scope, comps) -> bool:
        """``comps`` is a path of components the design writes the list of, from ``scope``
        down (``a/b`` of ``a/b/n``: 'b' inside 'a')."""
        for comp in comps:
            if comp not in holders.get(scope, ()) and not (scope == () and comp in parents):
                return False
            scope += (comp,)
        return True

    out: List[str] = []
    for node in tree.in_design_order():
        if not _design.usable_name(node.raw.get("name", node.name)) \
                or _op_names.is_legal(node.name):       # 5 or ["x"] is no name: ``no_name``
            continue                     # no name: _form_problems says so
        path = _op_names.path_parts(node.name)
        if path and into_holders(node.scope, path[0]):
            out.append(_op_names.path_problem(
                node.name, tree.place_of(node),
                parent_form=node.scope == () and len(path[0]) == 1 and path[0][0] in parents))
            continue
        better = _op_names.free_name(node.name, taken[node.scope])
        taken[node.scope].add(better.lower())
        out.append(_op_names.problem(node.name, tree.place_of(node), better))
    return out


# TouchDesigner 2025.33550 holds two such names in one component; a folder on Windows does not.
ONE_FILE = "differ only in upper and lower case, which is one file on Windows"


def _same_name_problems(tree, helpers) -> List[str]:
    """Two nodes that would be written to one path: of one name, or of two that differ only
    in letter case (ticket 240). An operator and one ``containers`` entry of its name are one
    component, or a sentence of their own (``design.joined``). ``helpers`` are the helper
    DATs the build makes: [(scope, name, operator's name)]."""
    out, how = [], {}       # (how: they came together where two descriptions were read as one)
    at: Dict[tuple, list] = {}
    for node in tree.in_design_order():
        if not _design.usable_name(node.name):    # no name: _form_problems says so
            continue
        at.setdefault((node.scope, one_file(node.name)), []).append(node)
    for nodes in at.values():
        said = len(out)
        names = [f"'{name}'" for name in dict.fromkeys(n.name for n in nodes)]
        if len(names) > 1:
            pair = len(names) == 2
            out.append(f"{', '.join(names[:-1])} and {names[-1]} {_where(nodes[0])} "
                       f"{ONE_FILE}: " + (
                           "one would be written over the other. Rename one of the two, also "
                           "in the wires and expressions that name it." if pair else
                           "each would be written over the one before. Rename all but one, "
                           "also in the wires and expressions that name them."))
        for name in dict.fromkeys(n.name for n in nodes):
            same = [n for n in nodes if n.name == name]
            operators = sum(n.kind == "operator" for n in same)
            if len(same) < 2 or operators == 1:     # a pair ``joined`` named
                continue
            kinds = " and ".join(
                f"{count} {word}{'s' if count > 1 else ''}" for count, word in (
                    (operators, "operator"), (len(same) - operators, "container")) if count)
            out.append(f"'{name}' names {len(same)} nodes {_where(same[0])} ({kinds}): each "
                       "would be written over the one before. Give every node of one place a "
                       "name of its own.")
        if len(out) > said:
            how.update({k: v for k, v in tree.read_as_one.items() if k in nodes[0].scope[-1:]})
    for scope, name, host in helpers:
        for node in at.get((scope, one_file(name)), ()):
            if node.name != name:
                out.append(f"'{node.name}' {_where(node)} and '{name}', the helper DAT the "
                           f"build makes for '{host}', {ONE_FILE}: one would be written over "
                           f"the other. Rename '{node.name}', also in the wires and "
                           f"expressions that name it.")
    return out + list(how.values())


def _not_as_read(design: dict) -> List[str]:
    """What the design holds in the place of a list, or of an operator in it, at any depth:
    no build reads it, and most of it ended one in a Python error."""
    out: List[str] = []

    def no_list(node, key, value):
        what, form = (("wires", '"connections": [{"from": "noise1", "to": "comp1"}]')
                      if key.endswith("connections") else
                      ("operators", '"operators": [{"name": "noise1", "type": "TOP:noise"}]'))
        out.append(f"'{node.get('name')}' gives \"{key}\" as {_design.kind_of(value)}, and no "
                   f"build reads it. The {what} inside a component are a list, e.g. {form}.")

    def level(node, before, top=False):
        net = {} if top else node.get("network")
        if net and isinstance(net, list):
            no_list(node, "network", net)
        for holder, via in ((node, ""), (net if isinstance(net, dict) else {}, "network.")):
            for key in ("operators", "children", "containers", "connections"):
                got = holder.get(key)
                if not got or key == "children" and (top or via):
                    continue            # ("children" is read on a node only)
                if not isinstance(got, list):
                    if top:
                        out.append(f'"{key}" must be a list.')
                    else:
                        no_list(node, via + key, got)
                    continue
                if key == "connections":        # its entries: core/wires.py
                    continue
                for i, child in enumerate(got):
                    where = f"{before}{via}{key}[{i}]"
                    if isinstance(child, dict):
                        level(child, where + ".")
                    else:
                        out.append(not_an_object(where, child))
    level(design, "", top=True)
    return out


def _wires_problem(node) -> Optional[str]:
    """The sentence for wires ``node`` lists where no build reads them, or None: in a node
    that is written with nothing inside it, or in a second list. (The same list again is
    no loss.)"""
    raw, name = node.raw, node.name
    inner = raw.get("network") if isinstance(raw.get("network"), dict) else {}
    mine, second = (got if isinstance(got, list) else [] for got in (
        raw.get("connections"), inner.get("connections")))
    if not mine and not second:
        return None
    if node.holds:
        return None if not mine or not second or mine == second else (
            f"'{name}' lists its wires under both \"connections\" and \"network\": only the "
            f"first list is read, so the wires of the second would not be built. Put them in "
            f"one list.")
    loads = raw.get("palette") or raw.get("external_tox") or raw.get("externaltox")
    if loads:
        return (f"'{name}' loads its inside from '{loads}', so the wires the design lists "
                f"inside it would not be built. Remove them; a wire to or from '{name}' itself "
                f"goes in the \"connections\" of the place it stands in.")
    if not _design.is_comp_type(raw):
        return (f"'{name}' is a {node.token or 'node'}, not a component, so the wires in its "
                f"\"connections\" would not be built. Name the operators wired into it under "
                f"\"inputs\", e.g. \"inputs\": [\"noise1\"], or list the wire in the "
                f"\"connections\" of the place it stands in.")
    return (f"'{name}' lists wires and no operators, so they would not be built. List the "
            f"operators they join under its \"operators\"; wires between operators beside "
            f"'{name}' go in the \"connections\" of the place they stand in.")


def _unread_problems(tree) -> List[str]:
    """Operators and wires a design lists where no build reads them. A list that is given
    twice is one list."""
    out: List[str] = []

    def not_a_component(node, unread):
        kind, family = node.raw.get("type"), node.raw.get("family")
        what, better = f"is a {node.token or 'node'}", (
            f"Make '{node.name}' a component (e.g. \"type\": \"base\", \"family\": \"COMP\")")
        if isinstance(kind, str) and not family and ":" not in kind \
                and not _op_types.family_suffix(kind)[0]:    # the family is the tools' word
            what = f"gives \"type\": \"{kind}\" and no \"family\", which is read as {node.token}"
            if f"COMP:{kind}" in _op_types.OP_TYPE_MAP.values() \
                    or _op_types.grounded_token(kind, "COMP"):
                better = "Give it \"family\": \"COMP\""
        return (f"'{node.name}' {what}, not a component, so what it lists inside it would not "
                f"be built: {_names(unread)}. {better} or list them beside it.")

    def another_type(node):
        """The type of a ``containers`` entry is one and is no component's. (One nobody can
        judge has its sentence from ``_form_problems``.)"""
        return bool(str(node.raw.get("type") or "").strip() and node.base) \
            and node.family in _op_types.FAMILIES and node.family != "COMP"

    def lists(raw):
        net = raw.get("network") if isinstance(raw.get("network"), dict) else {}
        return [(key, got) for key, got in (
            ("operators", raw.get("operators")), ("network", net.get("operators")),
            ("children", raw.get("children")), ("containers", raw.get("containers")),
            ("network", net.get("containers"))) if isinstance(got, list) and got]

    for node in tree.in_design_order():
        raw = node.raw
        wrong = _wires_problem(node)
        out.extend([wrong] if wrong else [])
        if node.holds and node.children() and another_type(node):
            out.append(not_a_component(node, [child.given for child in node.children()]))
            continue
        for key, got in lists(raw):
            read_here = [child.given for child in node.children()]
            unread = [c for c in got if isinstance(c, dict) and tree.node_of(c) is None
                      and not any(c == read for read in read_here)]
            if not unread:
                continue
            name, names = node.name, _names(unread)
            loads = node.raw.get("palette") or node.raw.get("external_tox") \
                or node.raw.get("externaltox")
            if loads:
                out.append(f"'{name}' loads its inside from '{loads}', so what the design "
                           f"lists inside it would not be built: {names}. Remove the "
                           f"list, or build them in a component of their own.")
            elif not node.is_container:
                out.append(not_a_component(node, unread))
            else:
                read = next((k for k, g in lists(raw) if any(
                    isinstance(c, dict) and tree.node_of(c) is not None for c in g)), None)
                out.append(f"'{name}' lists its inside under both \"{read or 'operators'}\" "
                           f"and \"{key}\": only one of them is read, so {names} would "
                           f"not be built. Put them in one list.")
    return out


def _own_text(node, table_data, specs=None):
    """(field, value) of the text or the rows a DAT of the design carries itself."""
    if is_dat(node) and holds_rows(node.raw, written_token(node), table_data, node.name):
        return next(iter(table_places(node.raw, table_data, node.name)), (None, None))
    field, value = dat_script(node.raw, script_in_callbacks(written_token(node), specs))
    return (field, value) if is_text(value) else (None, None)


def named_file(node) -> Optional[str]:
    """The file a DAT of the design holds its own text in (``param_names.text_file``), or
    None: also for a DAT that reads or writes its file while the project runs (ticket 154),
    whose ``file`` is a parameter like any other."""
    return _param_names.text_file(node.params_or_none() or {}, node.raw.get("file"),
                                  written_token(node)) if is_dat(node) else None


def _takes_default_text(host, own, spec: dict, link, table_data) -> bool:
    """``own``, the design's node with the name of a helper of ``host``, is that helper
    and has no text from anywhere: the build gives it the text TouchDesigner puts in a
    new one, as in a helper it makes itself. Not when the design sets the link itself
    (``link``: it then names a DAT of its own), nor for a DAT of another kind or one that
    names a file."""
    if not spec.get("stub") or link:
        return False
    if own is host or own.is_container or written_token(own) != f"DAT:{spec['dat']}":
        return False
    if own.raw.get("file") or any(str(key).lower() == "file" and value for key, value
                                  in (own.params_or_none() or {}).items()):
        return False
    return _own_text(own, table_data)[1] is None


def _helper_specs(node, specs: dict) -> list:
    """The helper DATs with a text or rows that an operator of this token has, or [] for
    a node the build docks nothing to."""
    if node.is_container or node.is_palette:
        return []
    return [s for s in specs.get(written_token(node)) or [] if s.get("dat") in ("text", "table")]


def _helpers(node, specs: dict) -> list:
    """[(helper, what the design links it to, or None)] for ``_helper_specs``: a link set by
    its label in one word (``pixelshader`` for ``pixeldat``) is one too (ticket 172)."""
    helpers = _helper_specs(node, specs)
    params = (node.params_or_none() if helpers else None) or {}
    codes = _param_names.codes_given(params, written_token(node)) if params else {}
    return [(spec, _design.value_of(params, spec["host_param"], codes)
             if spec.get("host_param") else None) for spec in helpers]


def helper_fields(node, specs: dict) -> set:
    """Every field ``node`` may carry the text of one of its helper DATs in: ``"keys"`` on
    a Ramp TOP."""
    return set() if node is None else {
        field for spec in _helper_specs(node, specs)
        for field in role_fields(spec.get("role", ""), _generic(node, specs),
                                 script_in_callbacks(written_token(node), specs))}


def _generic(node, specs: dict) -> bool:
    """The compute role of the operator reads ``shader`` / ``content`` / ``text`` too: it
    has no pixel DAT (``docked_text``)."""
    return not any(s.get("role") == "pixel" for s in specs.get(written_token(node)) or [])


def _by_scope(tree) -> Dict[tuple, dict]:
    return {scope: {n.name: n for n in nodes} for scope, nodes in tree.scopes().items()}


def _adapted(tree, specs: dict) -> list:
    """[(an operator's object, the object read in its place)], for ``design.read``:

      a text field that holds the name of a DAT beside the operator is the link to it:
      ``"callbacks": "timer1_callbacks"`` is ``"parameters": {"callbacks":
      "timer1_callbacks"}``. Not when the operator sets that link to another name;

      ``table_data`` under the name of a table the build docks to the operator is the
      operator's own field for it: ``{"ramp1_keys": rows}`` is ``"keys": rows`` on
      ``ramp1``.

    Quiet: what cannot be read is left as it is, and named by the checks."""
    out = []
    try:
        table_data, scopes = _table_data(tree), _by_scope(tree)
        for node in tree.in_design_order():
            if node.params_or_none() is None:
                continue
            one, generic = node.raw, _generic(node, specs)
            in_callbacks = script_in_callbacks(written_token(node), specs)
            for spec, given in _helpers(node, specs):
                role, link_par = spec.get("role", ""), spec.get("host_param")
                field, text = docked_text(one, role, generic, in_callbacks)
                link = _layout.link_value(given)
                beside = scopes.get(node.scope, {})
                if is_text(text):
                    named = text.strip() if isinstance(text, str) else None
                    dat = beside.get(named) if plain_name(named) else None
                    if dat is None or dat is node or not is_dat(dat) or not link_par \
                            or link not in (None, "", named):
                        continue
                    one = {k: v for k, v in one.items()
                           if k not in role_fields(role, generic, in_callbacks)
                           or v != text}
                    if link != named:
                        one["parameters"] = {**(one.get("parameters") or {}), link_par: named}
                elif spec["dat"] == "table" and (not link or plain_name(link)):
                    child = link or f"{node.name}{spec.get('suffix', '')}"
                    if is_text(table_data.get(child)) and child not in beside:
                        one = {**one, role_fields(role)[0]: table_data[child]}
            if one is not node.raw:
                out.append((node.raw, one))
    except Exception:  # noqa: BLE001 -- a design no reader can walk; the build names it
        return []
    return out


def settle(design, *, as_tox: bool = False, root: str = _design.PROJECT_ROOT,
           roots=None, specs: Optional[dict] = None, place=None,
           toe: Optional[bool] = None) -> Parts:
    """Read ``design`` (``design.read``, same arguments) and work out what a build of it
    writes: ``Parts``. ``specs`` is the docked-DAT table, keyed by token
    (``node_layout.load_docked_specs()`` when left out). ``place`` is what a build asks its
    output folder for a file name (``OutputGuard.place``); td_validate has none. ``toe``:
    the built file is a .toe (True), a .tox (False) or not known (None), for the warnings of
    ``op_paths``, which a design with problems does not get. Quiet: a design that cannot be
    walked gives no parts and no problems, and the other checks name what is wrong.

    The checks walk the design in the order it lists its nodes (``in_design_order``), so a
    ``.toe`` and a ``.tox`` are refused in the same words in the same order."""
    specs = _layout.load_docked_specs() if specs is None else specs
    # Ticket 257: first the family of each operator inside a component that names none, and
    # the wires that family cannot keep (core/family_guess.py); the texts after it, whose
    # helper DATs depend on the family. Every reader after this one reads the design so.
    guessed: list = []
    tree = _design.read(design, as_tox=as_tox, root=root, roots=roots,
                        adapt=(lambda tree: _family_guess.adapt(tree, guessed),
                               lambda tree: _adapted(tree, specs)))
    parts = Parts(tree)
    parts.guessed = guessed
    parts.problems.extend(tree.described_twice)
    parts.problems.extend(tree.misplaced)
    parts.remarks.extend(tree.remarks)
    try:
        parts.problems.extend(_not_as_read(tree.given_design))
        parts.problems.extend(_form_problems(tree))
        parts.problems.extend(_design.standalone_problems(tree.network))
        parts.problems.extend(_names_not_taken(tree))
        from . import dat_files                      # it reads this module
        parts.problems.extend(dat_files.unusable(tree))
        wrong = table_data_problem(tree.network.get("table_data"))
        parts.problems.extend([wrong] if wrong else [])
        parts.problems.extend(_unread_problems(tree))
        parts.problems.extend(_value_problems(tree, parts.left_over))
        helpers = _settle_texts(parts, specs)
        from . import unused_stages                  # it reads this module
        refused, warned = unused_stages.emptied(tree)
        parts.problems.extend(refused)
        parts.link_texts.extend(warned + unused_stages.not_run(tree))
        parts.problems.extend(_same_name_problems(tree, helpers))
        from . import half_letters                   # it reads this module
        half = half_letters.problem(parts)
        parts.problems.extend([half] if half else [])
        dat_files.cut_as_their_files(parts)
        if place or not _design.standalone(tree.network):
            _settle_files(parts, specs, place)
    except Exception:  # noqa: BLE001 -- a design no reader can walk; the build names it
        pass
    if not parts.problems:
        try:
            parts.warnings = _op_paths.findings(tree, toe=toe, judged=parts._links_judged)
        except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
            parts.warnings = []
        try:
            parts.guesses, parts.families_guessed = _in_design_order(
                tree, guessed, entry_guesses(tree))
        except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
            parts.guesses, parts.families_guessed = [], []
    try:
        parts.retired = retired_findings(tree)
    except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
        parts.retired = []
    return parts


def _in_design_order(tree, guessed, entries: Dict[int, str]) -> Tuple[List[str], list]:
    """(the warnings of the operators whose family was guessed (``core/family_guess.py``)
    and of the entries (``entry_guesses``), [(the path below the root of each, the token it
    is built as)]), both in the order the design lists them."""
    by_label = {g.label: g for g in guessed}
    out, pairs = [], []
    for node in tree.in_design_order():
        name = node.raw.get("name")
        label = tree.place_of(node) + (f" ('{name}')" if name else "")
        said = entries.get(id(node.given))
        guess = None if said else by_label.pop(label, None)
        if said or guess:
            out.append(said or _family_guess.sentence(guess))
            pairs.append((node.rel_path, guess.token if guess else node.token or "?"))
    for guess in by_label.values():
        out.append(_family_guess.sentence(guess))
        pairs.append((guess.label, guess.token))
    return out, pairs


def retired_findings(tree) -> List[str]:
    """One warning for each operator of ``tree`` (``design.read``) of a type TouchDesigner
    deprecated and still has (core/op_types.py, ticket 278), by its path below the root."""
    out = []
    for node in tree.walk():
        gone = _op_types.retired(node.token)
        if gone is not None and not gone.refused:
            out.append(_op_types.retired_sentence(node.rel_path, node.token))
    return out


def _value_problems(tree, left_over: List[str]) -> List[str]:
    """One sentence for each parameter value no build reads (core/param_values.py), also as
    a component of a list. Said here, so that td_validate says it whichever key the value
    stands under (ticket 166) and the build refuses it before it writes anything.

    So is ``null``, for a parameter or in a list of components, and a list that has too few
    values for a parameter of several fields (tickets 207 and 213), or too many (ticket 242:
    ``menu_values.left_over``; where that is a warning, the sentence goes to ``left_over``),
    or no list at all for the size of a TOP (ticket 290), and a list the build splits given
    with one expression for all of it (ticket 245: ``menu_values.beside_one_expression``).
    Each field of a list of blocks is judged as a value of its own (ticket 254). So is a
    value object that says more than a build reads, a block given as one, and a list for a
    parameter that takes one word of a menu or one text of operator names (ticket 253).

    ``raw`` in another way than ``{"raw": X}`` is wrong on every node (ticket 105). For the
    rest a value is left alone where the build does not write the parameter from it: a
    palette component (its parameters are dropped with a warning), and what has a rule and
    a sentence of its own (a component's custom parameters, the items of a list operator
    whose list has a fault). Parameters that are no object of names are wrong on every
    node: td_validate called such a design valid, or ended in a Python error."""
    from . import custom_pars, glsl_uniforms, item_lists, menu_values, param_groups, param_names
    said = []
    for node in tree.in_design_order():
        try:
            params = node.params
        except ValueError as e:
            said.append(str(e))
            continue
        rest = {}
        for pname, value in params.items():
            each = value if isinstance(value, (list, tuple)) else [value]
            each = [one for x in each        # the fields of a block, as given by themselves
                    for one in (x.values() if menu_values.block_with_raw(x) else [x])]
            wrong = [p for p in (_values.raw_problem(node.name, pname, x) for x in each) if p]
            said += wrong
            if not wrong:
                rest[pname] = value
        if node.is_palette:
            continue
        if not any(v is None or isinstance(v, (dict, list, tuple))
                   or menu_values.is_resolution(k) for k, v in rest.items()):
            continue
        token = written_token(node)
        own = custom_pars.declared_names(node.raw, params, token)
        renamed, twice = param_names.item_list_names(token, rest)
        items = []
        if not twice:
            _cparm, left, items, faults, _warnings = item_lists.take(token, renamed, node.name)
            rest, items = ((left, items) if not faults else
                           ({k: v for k, v in renamed.items()
                             if not item_lists.is_item(token, str(k))}, []))
        # a value under a uniform's name is judged as one of `uniforms` is (ticket 272)
        uniforms = glsl_uniforms.design_names(node.raw, rest, token)
        own |= uniforms
        for pname, given in [(k, v) for k, v in rest.items() if k in uniforms]:
            for one in given if isinstance(given, (list, tuple)) else [given]:
                left_over.extend(filter(None, (_values.two_expressions(node.name, pname, one),
                                               _values.object_warning(node.name, pname, one))))
        given_lower = {str(k).lower() for k in params}
        def judge(pname, given):
            """The sentences for one parameter value of ``node``. A field of a list of
            blocks comes here too, under its own name (``vec0value``), so it is said of
            as if the design gave it by itself, as both builds write it (``_walk``)."""
            if str(pname) == "uniforms" and isinstance(given, (dict, list)):
                said.append(glsl_uniforms.misplaced(node.name, token, given))
                return
            block = menu_values.block_fields(token, pname) if _values.unread_keys(given) else ()
            twice = _values.two_expressions(node.name, pname, given)
            if twice:
                left_over.append(twice)
            try:
                value, expr, _promote = _values.value_and_expr(node.name, pname, given, block)
            except ValueError as e:
                said.append(str(e))
                return
            # No list here knows the parameters of a component that comes from a file, nor
            # the fields of its own ones (ticket 264).
            loaded = node.is_external and not node.is_container
            unlisted = loaded and _loaded.is_own(pname)
            unread = _values.object_warning(node.name, pname, given, block)
            if unread:
                left_over.append(unread)
            if not isinstance(value, (list, tuple)):
                one = None if _values.is_raw(given) or unlisted \
                    else menu_values.size_in_one(pname, token)
                if one:
                    said.append(f"'{node.name}': parameter '{pname}' is {str(given)[:80]}. {one}")
                return
            split = None if unlisted else menu_values.split_list(pname, value, token)
            # A list and one expression: a list for several fields is refused, by both tools
            # (ticket 245), and one for one field, or the one angle of an operator that turns in
            # one plane (ticket 291), gets the expression with its value (menu_values._walk). A
            # loaded component's file replaces the value: nothing is judged there. (An
            # expression that is no text is refused before, ticket 253.)
            # A list with no place is left out whole, with its own warning (below).
            if expr and split is not None and not loaded \
                    and split.kind not in (menu_values.ONE, param_groups.NO_PLACE):
                said.append(f"'{node.name}': parameter '{pname}' "
                            + menu_values.beside_one_expression(pname, value, expr, token))
                return
            if split is not None and split.kind == menu_values.BLOCKS:
                for name, one in menu_values.block_pairs(pname, value, token):
                    judge(name, one)
                return
            if split is not None and split.kind == param_groups.NO_PLACE:
                return              # left out, with the warning of param_groups.sentence
            needs = None if unlisted else menu_values.list_needs(pname, value, token)
            if needs:
                said.append(f"'{node.name}': parameter '{pname}' is {str(list(value))[:80]}. "
                            f"{needs}")
                return
            more = None if unlisted else menu_values.left_over(pname, value, token)
            if more and (more[1] or not loaded):
                # a warning names the operator by its place below the root (c/n1), as
                # param_groups.sentence does (ticket 254)
                (said if more[1] else left_over).append(
                    f"'{node.name if more[1] else node.rel_path}': parameter '{pname}' "
                    f"{more[0]}")
                if more[1]:
                    return
            names = None if unlisted else menu_values.component_names(pname, value, token)
            # null or an object in the list: no build writes it, as on main (refused below);
            # the sentence gives the form of the parameter
            held = any(x is None or isinstance(x, dict) for x in value)
            one = None if expr or loaded or names is not None else menu_values.list_for_one(
                pname, value, token, menu_values.design_type(node), given_lower,
                written=not held)
            if one:     # a warning, the owner's ruling (24 Dec): the build goes ahead
                (said if held else left_over).append(
                    f"'{node.name}': parameter '{pname}' is {str(list(value))[:80]}. {one}")
                return
            if (expr and names is None) \
                    or not any(x is None or isinstance(x, dict) for x in value):
                return
            if names is None and None in value:
                said.append(_values.no_value(node.name, pname, "a list with null in it"))
                return
            if names is None:
                said.append(
                    f"'{node.name}': parameter '{pname}' is a list with an object in it: "
                    f"{str(value)[:80]}. The build does not split a list for this parameter. "
                    f"Give each component as a parameter under its own name (tx, ty), with "
                    f"its own value or {{\"expr\": \"absTime.seconds\"}}.")
                return
            for name, one in zip(names, value):
                try:
                    _values.value_and_expr(node.name, name, one)
                except ValueError as e:
                    said.append(str(e))
                    continue
                unread = _values.object_warning(node.name, name, one)
                if unread:
                    left_over.append(unread)
        for pname, given in [(k, v) for k, v in rest.items() if k not in own] + list(items):
            judge(pname, given)
    return said


# A text that is no name of an operator, no path to one and no pattern: it holds one of these.
_NO_NAME = re.compile(r"[\s()\[\]{}]")
_OWN_FIELD = "the operator's own field \"{field}\", beside \"name\" and not under \"parameters\""


def _link_finding(node, given_as, link_par: str, given, field: str):
    """(a refusal, a warning) for what a design gives ``link_par``, the parameter that names
    a helper DAT of ``node``, when the operator carries no text for that DAT (ticket 270).
    ``given_as`` is the name the design gives the parameter under; ``field`` the field the
    text of that DAT belongs in.

    The parameter takes the name of a DAT, a path to one or an expression. A value with a
    line break is none of them: the build wrote the whole script or shader as the value and
    docked no helper DAT, so the text was in no DAT, and nothing said so. That is a refusal.
    A space or a bracket and no line break is a warning: a pattern and several names hold
    them too. What the build writes as an expression (``param_values.is_expression``) and
    ``{"raw": X}`` are left alone."""
    if _values.is_raw(given):
        return None, None
    try:
        value, expr, promote = _values.value_and_expr(node.name, link_par, given)
    except ValueError:              # a value no build writes: _value_problems names it
        return None, None
    if expr or not isinstance(value, str):
        return None, None
    own = _OWN_FIELD.format(field=field)
    if "\n" in value or "\r" in value:
        return (f"'{node.name}' sets \"{given_as}\" to a text with a line break in it. The "
                f"parameter takes the name of a DAT, so the text would be in no DAT and "
                f"'{node.name}' would get no helper DAT. Give the text in {own}: the build "
                f"makes the DAT and links it. Or name a DAT of the design that holds it."), None
    if promote and _values.is_expression(value, link_par):
        return None, None
    text = value.strip()
    if not _NO_NAME.search(text):
        return None, None
    shown = text if len(text) <= 60 else text[:57] + "..."
    return None, (f"'{node.name}': \"{given_as}\" is '{shown}', which holds a space or a "
                  f"bracket. The parameter takes the name of a DAT, and the value is written "
                  f"as given. If it is the text itself, give it in {own}: the build makes "
                  f"the DAT and links it.")


def _kept_in(op_specs) -> List[str]:
    """Where an operator keeps the text of each helper DAT a design can fill, as a sentence
    says it: ``its script in "callbacks"``. None for an operator with no such helper."""
    said = []
    for spec in op_specs or ():
        if spec.get("dat") not in ("text", "table"):
            continue
        role = spec.get("role") or ""
        what = {"callbacks": "its script", "pixel": "its pixel shader",
                "compute": "its compute shader", "vertex": "its vertex shader"}.get(role) or (
            f"the rows of its {role} DAT" if spec["dat"] == "table" else
            f"the text of its {role} DAT")
        said.append(f"{what} in \"{named_field(role)}\"")
    return said


def _listed(said: List[str]) -> str:
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def _names_callbacks(token: str) -> bool:
    """The KB lists a parameter ``callbacks`` for the operator written as ``token``. False
    without a KB: the sentences then keep the words that fit every operator."""
    try:
        return "callbacks" in _param_names.codes_of(token)
    except (OSError, ValueError, ImportError):
        return False


_NAME_A_TEXT_DAT = ("Put it in a Text DAT (\"content\") and name that DAT in the parameter: "
                    "\"parameters\": {\"callbacks\": \"<its name>\"}.")


# A compute shader says how many threads run together; no other shader does.
_THREADS = re.compile(r"layout\s*\([^)]*\blocal_size_[xyz]\b[^)]*\)\s*in\s*;")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
# The word of the menu ``mode``, its label in one word and its place in the menu.
_COMPUTE_MODE = ("compute", "computeshader", "1")
# One word that ends as the file of a shader or a script does.
_FILE_NAME = re.compile(r"[^\s()\[\]{};]+\.(?:frag|vert|glsl|comp|py)", re.I)


def _has_both_shaders(op_specs) -> bool:
    """The operator keeps a pixel and a compute shader: a GLSL TOP, a GLSL Multi TOP."""
    return {"pixel", "compute"} <= {spec.get("role") for spec in op_specs or ()}


def _brings(node, role: str, op_specs, params: dict, codes: dict, beside) -> bool:
    """``_has_shader`` of a node of the design (``design.read``)."""
    return _has_shader(node.name, node.raw, role, op_specs, params, codes, beside)


def _has_shader(name: str, raw: dict, role: str, op_specs, params: dict, codes: dict,
                beside) -> bool:
    """The design gives the operator ``raw``, called ``name``, the shader of ``role``: as a
    text, by the parameter that names its DAT, or as a DAT of its own with the helper's name
    (``beside``: the names in the same network). A link that says the helper's own name,
    with no DAT of that name in the design, gives none: what stands there is the helper's
    example or nothing."""
    spec = next(spec for spec in op_specs if spec.get("role") == role)
    helper = f"{name}{spec.get('suffix', '')}"
    if is_text(docked_text(raw, role)[1]) or helper in beside:
        return True
    link = _values.plain(_design.value_of(params, spec["host_param"], codes))
    if isinstance(link, dict) and not (link.get("expr") or link.get("expression")):
        link = link.get("value")
    return not _values.is_empty(link) and link != helper


def compute_alone(node, tree, specs: Optional[dict] = None) -> bool:
    """The design gives a GLSL TOP a compute shader, neither a pixel nor a vertex shader, and
    no ``mode``: only the compute shader can be meant, and the build sets ``mode`` to
    "compute" (ticket 276). TouchDesigner starts at the pixel shader, so without it the
    file showed the picture of the helper DAT's example. ``tree``: the design (``design.read``)."""
    if node.is_container or node.is_palette:
        return False
    token = written_token(node)
    op_specs = (_layout.load_docked_specs() if specs is None else specs).get(token)
    if not _has_both_shaders(op_specs):
        return False
    params = node.params_or_none() or {}
    codes = _param_names.codes_given(params, token)
    beside = {other.name for other in tree.scopes().get(node.scope, ()) if other is not node}
    return _compute_only(node.name, node.raw, op_specs, params, codes, beside)


def _compute_only(name: str, raw: dict, op_specs, params: dict, codes: dict, beside) -> bool:
    """``compute_alone`` of an operator known to keep both shaders."""
    return (not {"mode", "vertexdat"} & set(codes.values())
            and _has_shader(name, raw, "compute", op_specs, params, codes, beside)
            and not _has_shader(name, raw, "pixel", op_specs, params, codes, beside))


def _mode_given(params: dict, codes: dict):
    """What the design gives for ``mode``; None for nothing and for an expression."""
    mode = _values.plain(_design.value_of(params, "mode", codes))
    if isinstance(mode, dict):
        mode = None if mode.get("expr") or mode.get("expression") else mode.get("value")
    return mode


def _is_compute(mode) -> bool:
    return "".join(str(mode).lower().split()) in _COMPUTE_MODE


def runs_compute(name: str, raw: dict, op_specs, params: dict, codes: dict, beside) -> bool:
    """An operator with a pixel and a compute shader is written to run the compute shader:
    ``mode`` says so, or the build sets it (``compute_alone``). For the layout, which puts
    the DAT that runs straight under the operator (ticket 337)."""
    if not _has_both_shaders(op_specs):
        return False
    return _is_compute(_mode_given(params, codes)) \
        or _compute_only(name, raw, op_specs, params, codes, beside)


def _for_compute(node, field: str, text, op_specs, params: dict, codes: dict,
                 beside) -> Optional[str]:
    """The sentence for a compute shader in ``field``, a field without a shader's name that a
    GLSL TOP reads its pixel shader from, or None (ticket 268): the text says it is one, or
    ``mode`` runs the compute shader and the design gives none. An expression for ``mode``
    is not judged, nor a design that gives the compute shader too."""
    if field not in GENERIC_FIELDS or not isinstance(text, str) \
            or not _has_both_shaders(op_specs) \
            or _brings(node, "compute", op_specs, params, codes, beside):
        return None
    mode = _mode_given(params, codes)
    set_it = "" if mode == "compute" else ", with \"parameters\": {\"mode\": \"compute\"}"
    declares = _THREADS.search(_COMMENT.sub(" ", text))
    if not declares and not _is_compute(mode):
        return None
    why = ("The text is a compute shader: it declares local_size_x." if declares else
           "\"mode\" is set to run the compute shader, and the design gives none.")
    return (f"'{node.name}' gives a text in \"{field}\", which is the pixel shader of a "
            f"{written_token(node)}. {why} Give a compute shader in \"compute_shader\"{set_it}"
            + ("." if declares else ", or leave \"mode\" out for a pixel shader."))


def _file_as_text(node, role: str, field: str, text, link_par: Optional[str],
                  beside) -> Optional[str]:
    """The sentence for the name of a file in the place of a shader or a script, or None
    (ticket 268): the build would write the name into the DAT as its text."""
    if role not in ("pixel", "compute", "vertex", "callbacks") or not isinstance(text, str) \
            or not link_par or not _FILE_NAME.fullmatch(text.strip()):
        return None
    from . import dat_files                      # it reads this module
    name = f"{node.name}_text"
    while name in beside:
        name += "_"
    file, refused = dat_files.relative_file(name, text.strip())
    dat = {"name": name, "type": "text", "family": "DAT",
           "file": file.rsplit("/", 1)[-1] if refused else file}
    what = "script" if role == "callbacks" else "shader"
    return (f"'{node.name}' gives \"{field}\" as '{text.strip()[:80]}', the name of a file, and "
            f"no build reads a file there: the name itself would be the {what}. Give the text "
            f"of the {what}, or a Text DAT that takes it from a file in the output folder, "
            f"{json.dumps(dat)}, and name that DAT: \"parameters\": "
            f"{{\"{link_par}\": \"{name}\"}}.")


_A_PLACE_BESIDE = (f"If it is a script: {_NAME_A_TEXT_DAT[0].lower()}{_NAME_A_TEXT_DAT[1:]} "
                   f"Give any other text to a Text DAT beside it, and rows to a Table DAT.")


def _keeps_none(token: str) -> str:
    """What a sentence says of a text given to a DAT that ``keeps_no_text``."""
    return f"keeps no text of its own: it lists {_LISTS[token]}. {_A_PLACE_BESIDE}"


def _say_what_was_not_read(parts: "Parts") -> None:
    """One warning for each DAT of ``_NOT_READ`` that a text of the design is written into."""
    unread = {node.path: node for node in parts.design.walk() if written_token(node) in _NOT_READ}
    told: Dict[str, List[str]] = {}
    for text in parts.texts:
        if text.dat in unread:
            of = f" of '{text.node.name}'" if text.node and text.node.path != text.dat else ""
            told.setdefault(text.dat, []).append(f"\"{text.field}\"{of}")
    for path, fields in told.items():
        node, token = unread[path], written_token(unread[path])
        parts.unread_texts.append(
            f"'{node.rel_path}' is a {token} and gets a text ({', '.join(fields)}). This DAT "
            f"lists {_LISTS[token]}. Whether it keeps a text was not checked in TouchDesigner: "
            f"it may be lost when the file loads. {_A_PLACE_BESIDE}")


def _settle_texts(parts: Parts, specs: dict) -> list:
    """Every text with the DAT that holds it (``Parts.texts``), and a sentence for each
    that has none. Gives back the helper DATs the build makes: [(scope, name, the name of
    its operator)]."""
    tree = parts.design
    table_data, scopes = _table_data(tree), _by_scope(tree)
    used: Dict[int, set] = {}      # id(node) -> the fields whose text has a place
    rivals: Dict[int, dict] = {}   # id(node) -> {field: the field read in its place}
    rows_used = set()
    # (scope, name of a helper DAT) -> [(operator, spec, field, text)]; an operator with no
    # text that names the DAT itself has its link parameter for the field
    made: Dict[tuple, list] = {}

    def chose(node, fields, field):
        used.setdefault(id(node), set()).add(field)
        for other in fields:
            if other != field:
                rivals.setdefault(id(node), {}).setdefault(other, field)

    def rows_are_wrong(value, whose, where) -> bool:
        wrong = rows_problem(value, whose, where)
        if wrong and wrong not in parts.problems:
            parts.problems.append(wrong)
        return bool(wrong)

    for name, rows in table_data.items():
        if rows_are_wrong(rows, f"'{name}'", '"table_data"'):
            rows_used.add(name)
    from_data = {id(rows) for rows in table_data.values()}

    # 1. the text an operator carries for a helper DAT the builder docks to it
    without_text = []   # (a DAT of the design that is a helper, its operator, default text)
    for node in tree.in_design_order():
        generic = _generic(node, specs)
        in_callbacks = script_in_callbacks(written_token(node), specs)
        for spec, given in _helpers(node, specs):
            role, link_par = spec.get("role", ""), spec.get("host_param")
            named = role_fields(role, generic)      # (a list elsewhere is rows: step 3)
            fields = [f for f in role_fields(role, generic, in_callbacks)
                      if f in named or not isinstance(node.raw.get(f), list)]
            field, text = docked_text(node.raw, role, generic, in_callbacks)
            kind = "table" if spec.get("dat") == "table" else "text"
            wrong = (field if kind == "text" and isinstance(text, list) else
                     None if is_text(text) else
                     next((f for f in fields if is_no_text(node.raw.get(f))), None))
            if wrong:
                field = wrong
                chose(node, fields, field)
                parts.problems.append(
                    f"'{node.name}' gives the text of its {role or 'helper'} DAT in "
                    f"\"{field}\" as {_design.kind_of(node.raw[field])}: no build writes it. "
                    f"Give it as {'one string' if kind == 'text' else 'a list of rows'}.")
                continue
            if not is_text(text) and given is not None:
                # no text for the helper, and the link set: a text in the link's place
                params = node.params_or_none() or {}
                codes = _param_names.codes_given(params, written_token(node))
                given_as = [name for name in params
                            if codes.get(name, str(name).lower()) == link_par][-1]
                refused, warned = _link_finding(node, given_as, link_par, given,
                                                named_field(role))
                if refused:
                    parts.problems.append(refused)
                if warned:
                    parts.link_texts.append(warned)
                    parts._links_judged.add((id(node.raw), link_par))
            link = _layout.link_value(given)
            usual = f"{node.name}{spec.get('suffix', '')}"
            beside = scopes.get(node.scope, {})
            if not is_text(text):
                own = beside.get(usual)
                if own is not None and _takes_default_text(node, own, spec, given, table_data):
                    without_text.append((own, node, spec["stub"]))
                elif own is None and not link and not _values.is_raw(given):
                    made.setdefault((node.scope, usual), []).append((node, spec, None, None))
                elif _layout.no_link(node.name, spec, given, beside, parts.names()):
                    made.setdefault((node.scope, usual), []).append((node, spec, link_par, None))
                continue
            chose(node, fields, field)
            if kind == "table" and id(text) not in from_data and \
                    rows_are_wrong(text, f"'{node.name}'", f'"{field}"'):
                continue
            params = node.params_or_none() or {}
            misplaced = _file_as_text(node, role, field, text, link_par, beside) or (
                role == "pixel" and _for_compute(
                    node, field, text, specs.get(written_token(node)), params,
                    _param_names.codes_given(params, written_token(node)), beside))
            if misplaced:
                parts.problems.append(misplaced)
                continue
            what = (f"'{node.name}' carries the text of its {role or 'helper'} DAT in "
                    f"\"{field}\"")
            if (link or _values.is_raw(given)) and not plain_name(link):
                shown = f"'{link}'" if isinstance(link, str) else "an expression"
                parts.problems.append(
                    f"{what} and sets \"{link_par}\" to {shown}, which is not the name "
                    f"of an operator beside it, so no build can tell which DAT the text "
                    f"belongs in. Remove \"{link_par}\" (the build makes the DAT and "
                    f"links it), or put the text in that DAT and drop \"{field}\".")
                continue
            target = link or usual
            dat = beside.get(target)
            dat_path = "/".join((tree.root,) + node.scope + (target,))
            if dat is node:
                parts.problems.append(
                    f"{what} and sets the parameter \"{link_par}\" to its own name, and "
                    f"an operator cannot hold that text itself. Remove the parameter: the "
                    f"build makes the DAT, '{usual}', and links it.")
                continue
            if dat is None:
                if link:        # the build makes the DAT under the name the link gives
                    parts.docked_as[(id(node.raw), spec.get("suffix", ""))] = target
                made.setdefault((node.scope, target), []).append((node, spec, field, text))
                parts.texts.append(Text(node, field, text, dat_path, kind))
                continue
            rows = isinstance(text, list)
            if not holds_text(dat) or rows and not is_table(dat):
                parts.problems.append(
                    f"{what} and " + (f"sets \"{link_par}\" to" if link else "has beside it")
                    + f" '{target}', which is a {written_token(dat) or 'component'} and cannot "
                    + ("hold rows. Name a Table DAT, or " if rows else
                       "hold text. Name a Text DAT, or ")
                    + (f"remove \"{link_par}\" and the build makes one."
                       if link else f"give '{target}' another name."))
                continue
            own_field, own = _own_text(dat, table_data, specs)
            if own is None:
                before = parts.given.get(id(dat.raw))
                if before is None or same_text(before, text):
                    parts.given[id(dat.raw)] = text
                    parts.texts.append(Text(
                        node, field, text, dat.path, "table" if is_table(dat) else "text"))
                else:
                    parts.problems.append(
                        f"{what} for '{target}', and another operator that links '{target}' "
                        f"carries another text for it: one DAT holds one text. Give each of "
                        f"them a DAT of its own.")
            elif not same_text(own, text):
                parts.problems.append(
                    f"{what} and " + (f"links \"{link_par}\" to '{target}'" if link else
                                      f"'{target}' is the DAT that text is written in")
                    + f", which carries another text in \"{own_field}\". Keep one of the "
                    f"two: drop \"{field}\" from '{node.name}' or \"{own_field}\" from "
                    f"'{target}'.")

    for own, node, text in without_text:    # another operator's text goes first
        if id(own.raw) not in parts.given:
            parts.given[id(own.raw)] = text
            parts.defaulted[id(own.raw)] = node.name

    for (scope, name), hosts in made.items():   # two operators that link one helper DAT
        # One that names the DAT itself and has no text takes the text another brings
        # (``Parts.text_in``, ticket 280); one that names nothing gets its default text.
        naming = [h for h in hosts if h[2] and h[3] is None]
        hosts = [h for h in hosts if h not in naming] or naming[:1]
        first, spec, _field, text = hosts[0]
        for other, its_spec, _field, _text in naming:
            if its_spec["dat"] != spec["dat"]:
                parts.problems.append(
                    f"'{other.name}' and '{first.name}' both link the DAT '{name}' the build "
                    f"makes, one for a text and one for rows: one DAT holds one of the two. "
                    f"Give each of them a DAT of its own.")
        for other, its_spec, _field, its_text in hosts[1:]:
            if not same_text(spec.get("stub") if text is None else text,
                             its_spec.get("stub") if its_text is None else its_text):
                parts.problems.append(
                    f"'{first.name}' and '{other.name}' both link the DAT '{name}' the build "
                    f"makes, with two texts: one DAT holds one text. Give each of them a "
                    f"DAT of its own.")

    # 2. the text and the rows a DAT carries itself
    for node in tree.in_design_order():
        if not holds_text(node):
            continue
        if holds_rows(node.raw, written_token(node), table_data, node.name):
            places = table_places(node.raw, table_data, node.name)
            for field, value in places:
                if field == "table_data":
                    rows_used.add(node.name)
                else:
                    used.setdefault(id(node), set()).add(field)
                    rows_are_wrong(value, f"'{node.name}'", f'"{field}"')
            for field, value in places[1:]:
                if not same_rows(places[0][1], value):
                    parts.problems.append(
                        f"'{node.name}' gets its rows twice, from \"{places[0][0]}\" and from "
                        f"\"{field}\", and they differ. Give the rows once.")
                    break
            if places:
                parts.texts.append(Text(node, *places[0], node.path, "table"))
            continue
        in_callbacks = script_in_callbacks(written_token(node), specs)
        field, script = dat_script(node.raw, in_callbacks)
        # Of a DAT that keeps its script in a callbacks DAT, "script" is that script and
        # the operator's own text as well. Beside "callbacks" with another script there
        # would be two, and nothing runs the operator's own: it is no text of this DAT
        # then, and step 3 names it as given twice (ticket 270). What is no script there
        # (a list, a number) has its own sentence from step 1.
        before = rivals.get(id(node), {}).get(field) if in_callbacks else None
        other = node.raw.get(before) if before else None
        if isinstance(script, str) and is_text(script) and not (
                isinstance(other, str) and is_text(other) and not same_text(script, other)):
            chose(node, SCRIPT_FIELDS, field)
            parts.texts.append(Text(node, field, script, node.path, "text"))

    # 3. a text field with nothing to hold it
    for node in tree.in_design_order():
        mine, instead = used.get(id(node), set()), rivals.get(id(node), {})
        in_callbacks = script_in_callbacks(written_token(node), specs)
        for field in TEXT_FIELDS:
            value = node.raw.get(field)
            if not (is_text(value) or is_no_text(value)) or field in mine or \
                    any(same_text(value, node.raw.get(u)) for u in mine):
                continue
            held = _design.kind_of(value) if is_no_text(value) else "text"
            if field in instead:
                parts.problems.append(
                    f"'{node.name}' gives one text twice, in \"{instead[field]}\" and in "
                    f"\"{field}\", with two contents: only \"{instead[field]}\" would be "
                    f"built. Give it once.")
            elif isinstance(value, list) and holds_text(node):
                what = "script" if in_callbacks else "text"
                parts.problems.append(
                    f"'{node.name}' gives \"{field}\" as a list, and only a Table DAT holds "
                    f"rows. " + (
                        f"Its {what} is the one in \"{min(mine)}\". Take \"{field}\" out, or "
                        f"give the rows to a Table DAT of their own (\"type\": \"table\")."
                        if mine else
                        f"Give its {what} in \"{'callbacks' if in_callbacks else 'content'}\" "
                        f"as one string, or make '{node.name}' a Table DAT "
                        f"(\"type\": \"table\")."))
            elif is_dat(node) and not holds_text(node) and field not in ("callbacks", "callback"):
                token = written_token(node)
                parts.problems.append(
                    f"'{node.name}' carries {held} in \"{field}\", and a {token} "
                    f"{_keeps_none(token)}")
            elif holds_text(node) or (is_dat(node) and isinstance(value, str)
                                      and _names_callbacks(written_token(node))):
                token = written_token(node)
                if in_callbacks:
                    goes = f"a {token} keeps its script in \"callbacks\" as one string."
                elif field in SCRIPT_MEANT and isinstance(value, str) \
                        and _names_callbacks(token):
                    goes = (f"a {token} has the parameter \"callbacks\" and no callbacks DAT "
                            f"of the build's. {_NAME_A_TEXT_DAT}")
                else:
                    goes = ("the text of a DAT goes in \"content\" as one string, the rows "
                            "of a table in \"rows\" as a list of rows.")
                parts.problems.append(
                    f"'{node.name}' gives \"{field}\" as {_design.kind_of(value)}, and no build "
                    f"writes it there: {goes}")
            else:
                # The helper DATs of its type, and the parameter `callbacks`, are asked
                # before the sentence says that it has no DAT (ticket 270).
                helpers = not node.is_container and not node.is_palette
                token = written_token(node) if helpers else ""
                kept = _kept_in(specs.get(token)) if helpers else []
                what = ("a component written with operators inside it"
                        if node.is_container and not node.is_palette
                        else f"a {written_token(node) or 'palette component'}")
                if kept:
                    one = len(kept) == 1
                    parts.problems.append(
                        f"'{node.name}' carries {held} in \"{field}\", and no build writes it "
                        f"from there: {what} keeps {_listed(kept)}, "
                        f"{'a field' if one else 'fields'} of the operator beside \"name\". "
                        f"Give it {'there if it is that text' if one else 'in the one it is for'}"
                        f"; the value of a parameter goes under \"parameters\", by the "
                        f"parameter's name.")
                elif helpers and isinstance(value, str) and _names_callbacks(token) \
                        and field in SCRIPT_MEANT:
                    parts.problems.append(
                        f"'{node.name}' carries {held} in \"{field}\", and {what} has no DAT "
                        f"for it: no build writes it. {_NAME_A_TEXT_DAT}")
                else:
                    parts.problems.append(
                        f"'{node.name}' carries {held} in \"{field}\", and {what} has no DAT "
                        f"for it: no build writes it. Put it in a Text DAT (\"content\"); "
                        f"if it is the value of a parameter, give it under \"parameters\".")

    # 4. rows in table_data for a name no Table DAT has, the design's or a helper's; and no
    #    rows for a name
    by_name: Dict[str, list] = {}
    for node in tree.in_design_order():
        by_name.setdefault(node.name, []).append(node)
    tables: Dict[str, list] = {}
    for (_scope, name), hosts in made.items():
        tables.setdefault(name, []).extend(h for h in hosts if h[1]["dat"] == "table")
    for name, rows in table_data.items():
        found = by_name.get(name) or []
        token = written_token(found[0]) if found else ""
        no_dat = (f"which is a {token}, and that keeps no text of its own (it lists "
                  f"{_LISTS[token]})" if keeps_no_text(token)
                  else f"which is a {token or 'component'} and not a DAT" if found
                  else "and the design has no operator of that name")
        if no_rows(rows):
            dats = [node for node in found if holds_text(node)]
            empty = [node for node in dats if id(node.raw) not in parts.given
                     and _own_text(node, table_data, specs)[1] is None]
            if empty or not (dats or tables.get(name)):
                given = "null" if rows is None else "an empty text"
                parts.notes.append(
                    f"\"table_data\" gives '{name}' {given} and no rows, "
                    + (f"so '{name}' is built empty" if empty else no_dat)
                    + f". Give the rows as a list, e.g. \"{name}\": "
                    f"[[\"name\", \"value\"], [\"a\", 1]], or leave the entry out.")
            continue
        if not isinstance(rows, list) or not is_text(rows) or name in rows_used:
            continue        # (rows that are no list: table_data_problem)
        if tables.get(name):
            for host, _spec, field, text in tables[name]:
                if not same_rows(text, rows):
                    parts.problems.append(
                        f"'{name}' gets its rows twice, from \"{field}\" of '{host.name}' and "
                        f"from \"table_data\", and they differ. Give the rows once.")
            continue
        a_dat = next((n for n in found if holds_text(n)), None)
        has = used.get(id(a_dat)) if a_dat else None        # the field its own text is in
        what = "script" if a_dat and script_in_callbacks(written_token(a_dat), specs) else "text"
        parts.problems.append(
            f"\"table_data\" gives rows for '{name}', "
            + (f"{no_dat}: no build writes them. Name a Table DAT of the design, e.g. "
               if not a_dat else
               f"which is a {written_token(a_dat)} and holds a text, not rows. " + (
                   f"Its {what} is the one in \"{min(has)}\". Take '{name}' out of "
                   f"\"table_data\", or give the rows to a Table DAT of their own, e.g. " if has else
                   f"Give it in \"content\", or make '{name}' a Table DAT, e.g. "))
            + f"{{\"name\": \"{'table1' if found and not a_dat or has else name}\", "
              f"\"type\": \"table\", \"family\": \"DAT\"}}.")
    _say_what_was_not_read(parts)
    return [(scope, name, hosts[0][0].name) for (scope, name), hosts in made.items()]


def _settle_files(parts: Parts, specs: dict, place) -> None:
    """The files of a linked build (``design.linked``), which keeps the text of each helper DAT,
    and of each DAT that names a ``file``, in the output folder too. One file holds one text.
    Two components may each have a ``glsl1``: the first keeps the usual name,
    ``shaders/glsl1_pixel.glsl``, and one with another text gets a file under its component's
    path (``Parts.linked_as``). ``place`` (``settle``) has the word on each name: another
    project's file in that folder is left to it (ticket 208).

    A build of one file has none of these. It asks for the names, to say which of an earlier
    linked build it leaves unread; the refusals here are not its own."""
    from . import dat_files                      # it reads this module
    tree = parts.design
    problems = parts.problems if _design.linked(tree.network, "named") else []
    texts = {t.dat: t for t in parts.texts}
    holds: Dict[str, tuple] = {}      # file_key(the file) -> (what is in it, whose)

    def content(text, csv=False):
        rows = text.kind == "table"
        if rows and not csv and _tabs_in_cells(text.value):
            name = text.dat.rpartition("/")[2]
            problems.append(
                f"A cell in the rows of '{name}' holds a tab or a line end, and the file that "
                f"the DAT is linked to is tab-separated and cannot hold it. Give that file the "
                f"ending .csv, or the design \"standalone\": true: the table is then in the "
                f"built file alone.")
        return _trimmed(table_rows(text.value)) if rows else text.value.replace("\r\n", "\n")

    for node in tree.in_design_order():     # the files the design names itself
        named = named_file(node)
        text = texts.get(node.path)
        if not named or text is None:
            continue
        mine = content(text, dat_files.is_csv(named))
        before = holds.setdefault(file_key(named), (mine, node.name))
        if before[0] != mine:
            problems.append(
                f"'{before[1]}' and '{node.name}' both name the file '{named}' and carry two "
                f"texts, and one file holds one text. Give each a file of its own.")
    beside = _by_scope(tree)
    for node in tree.in_design_order():     # the same names in a .toe and in a .tox
        for spec, given in _helpers(node, specs):
            suffix, link = spec.get("suffix", ""), _layout.link_value(given)
            child = parts.docked_as.get((id(node.raw), suffix)) or f"{node.name}{suffix}"
            if child in beside.get(node.scope, {}) or (link and link != child):
                continue              # the design's own DAT: no helper is made
            text = texts.get("/".join((tree.root,) + node.scope + (child,)))
            csv = text is not None and text.kind == "table" and _tabs_in_cells(text.value)
            named = {**spec, "file_ext": "csv"} if csv else spec    # its cells are in quotes there
            mine = content(text, csv) if text is not None else ("default", spec.get("stub", ""))
            data = linked_bytes(spec.get("stub", "") if text is None else text.value,
                                spec["dat"] == "table", linked_name(named, child))
            for name in _names_to_try(named, child, node.scope, tree.root if tree.as_tox else ""):
                path = place(name, data, authored=text is not None) if place else name
                if holds.setdefault(file_key(path), (mine, child))[0] == mine:
                    break
            if path != linked_name(spec, child):
                parts.linked_as[(id(node.raw), suffix)] = path


def _names_to_try(spec: dict, child: str, scope: tuple, component: str):
    """The files a helper DAT may have: the usual one, one under its component's path, then
    numbered ones."""
    yield linked_name(spec, child, component)
    if scope:
        yield linked_name(spec, child, "/".join(filter(None, (component,) + scope)))
    for n in itertools.count(2):
        yield linked_name(spec, f"{child}_{n}", component)


# --------------------------------------------------------------------------------------
# The build's own check
# --------------------------------------------------------------------------------------

# Everything below reads the design's texts and the files for itself. It uses neither the
# writer's code nor ``table_rows`` / ``tsv_rows``: a fault of theirs has to be found here.

def read_text_file(path) -> str:
    """The text of a DAT's ``.text`` file as TouchDesigner lays it out: ``2\\n*``, five
    numbers, the length, the text."""
    raw = Path(path).read_bytes()
    if raw[:3] != b"2\n*":
        return raw.decode("utf-8", "replace")
    (length,) = struct.unpack(">I", raw[23:27])
    return raw[27:27 + length].decode("utf-8", "replace")


def read_table_file(path) -> List[List[str]]:
    """The rows of a DAT's ``.table`` file as TouchDesigner lays it out: ``1\\n*``, then
    numbers of four bytes with the high byte first: 1, the rows, the columns, 0, and for
    each cell its kind (2), its length and its bytes."""
    raw = Path(path).read_bytes()
    if raw[:3] != b"1\n*":
        return _cells_of(raw.decode("utf-8", "replace"))
    _one, rows, cols, _zero = struct.unpack(">4I", raw[3:19])
    at, out = 19, []
    for _row in range(rows):
        cells = []
        for _col in range(cols):
            _kind, length = struct.unpack(">2I", raw[at:at + 8])
            cells.append(raw[at + 8:at + 8 + length].decode("utf-8", "replace"))
            at += 8 + length
        out.append(cells)
    if len(raw) < at:
        raise ValueError("the file ends inside a cell")
    return out


_ROW_END = re.compile("\r\n|\r|\n")


def _shown(cell) -> str:
    return f"{cell}" if cell is not None else ""


def _file_rows(text: str) -> List[List[str]]:
    """The rows of a tab-separated file, one a line."""
    return [row.split("\t") for row in _ROW_END.split(text)]


def _cells_of(value) -> List[List[str]]:
    """The cells a value of the design must give, without the empty ones at the end of a
    row and the empty rows at the end of the table. Blank lines before a table given as
    text are no rows of it."""
    if isinstance(value, str):
        rows = _file_rows(value)
        while rows and rows[0] == [""]:
            rows.pop(0)
    elif any(isinstance(row, list) for row in value):
        rows = [[_shown(cell) for cell in row] if isinstance(row, list) else [_shown(row)]
                for row in value]
    else:
        rows = [[_shown(cell) for cell in value]]
    return _trimmed(rows)


def _linked_file(parm: Path) -> Optional[str]:
    """The file a DAT's ``.parm`` names as a constant, or None."""
    if not parm.is_file():
        return None
    for line in _parm_text.lines(parm.read_bytes().decode("utf-8")):
        texts = [text for text, *_where in _parm_text.fields(line)]
        if texts[:2] == ["file", "0"] and len(texts) == 3:
            return texts[2] or None
    return None


def _holds(text: Text, folder: Path, linked: dict) -> bool:
    """The DAT ``text.dat`` holds ``text.value`` in every place it takes its content from: in
    its own file in the working folder, always (ticket 336), and in the file its ``.parm``
    names, which TouchDesigner loads, when the build writes that one too (``linked``:
    ``{file_key(path): bytes}``)."""
    # (paths by text, as the builder makes them: a name is not checked or cleaned here)
    table = text.kind == "table"
    own = folder / (text.dat + (".table" if table else ".text"))
    if not own.is_file():
        return False
    try:
        found = [read_table_file(own) if table else read_text_file(own)]
        named = _linked_file(folder / (text.dat + ".parm")) if linked else None
        beside = linked.get(file_key(named)) if named else None
        if beside is not None:
            beside = beside.decode("utf-8")
            # a table given as text is linked as it stands, the blank lines before it too
            from . import dat_files                      # it reads this module
            if table and dat_files.is_csv(named):       # cut at commas (ticket 265)
                found.append(_trimmed(dat_files.rows_in(named, beside)))
            else:
                found.append(beside if not table else _cells_of(beside)
                             if isinstance(text.value, str) else _trimmed(_file_rows(beside)))
    except (OSError, ValueError, struct.error, IndexError):
        return False
    if table:
        want = _cells_of(text.value)
        return all(_trimmed(got) == want for got in found)
    want = text.value.replace("\r\n", "\n")
    return all(got.replace("\r\n", "\n") == want for got in found)


def missing(parts: Parts, folder, linked=None) -> List[str]:
    """The parts of the design that are not in the files of ``folder``, the working
    folder of a build, one phrase each: an operator with no ``.n`` file or with another
    token on its first line, a text that is not in its DAT. ``linked`` are the files a
    linked build (``design.linked``) writes beside the built one,
    ``{relative path: bytes}``: they go to disk after this check."""
    folder = Path(folder)
    linked = {file_key(path): data for path, data in (linked or {}).items()}
    out: List[str] = []
    for node in parts.design.walk():
        want = written_token(node)
        node_file = folder / (node.path + ".n")
        if not node_file.is_file():
            out.append(f"the operator '{node.rel_path}'" + (f" ({want})" if want else ""))
            continue
        try:
            first = node_file.read_text(encoding="utf-8", errors="replace").split("\n")[0]
        except OSError:
            first = ""
        if want and first.strip() != want:
            out.append(f"the operator '{node.rel_path}' as a {want} (the file has "
                       f"{first.strip() or 'no type'})")
    for text in parts.texts:
        if _holds(text, folder, linked):
            continue
        name = text.dat.rpartition("/")[2]
        carrier = text.node.name if text.node is not None else None
        out.append(f"the {'rows' if text.kind == 'table' else 'text'} of '{name}' (\""
                   + text.field + "\""
                   + (f" of '{carrier}'" if carrier and carrier != name else "") + ")")
    return out


def lost_parts_message(lost: List[str], artifact: str = "") -> str:
    """The sentence a build stops with when its own check finds parts missing. What the
    design is to blame for was refused before anything was written (``settle``), so this
    is the builder's fault, and it says so."""
    shown = "; ".join(lost[:10]) + (f"; and {len(lost) - 10} more" if len(lost) > 10 else "")
    return (f"Build stopped: {len(lost)} part(s) of the design are not in what was written"
            f"{' for ' + artifact if artifact else ''}: {shown}. No file was made from it. "
            f"Each was read from the design and should have been written: the fault is the "
            f"builder's. Report it with the design.")


def writer_params(node, parts: Parts, *, own=None, linked=None) -> dict:
    """The parameters the builder's parameter writer gets for ``node``: its merged
    parameters without everything the build writes another way or not at all, and with
    the few values the build sets itself. A fresh dictionary, in the order written.

    Both builders take the writer's dictionary from here, and so does a check of the
    design (``menu_values.menu_step``): what a check reads is what the build writes
    (ticket 104). Taken out, as the builder takes them out:

      every parameter of a palette component (it loads with its saved values)
      ``subcompname`` of a component that loads its inside from a file
      a DAT's ``file`` / ``syncfile`` / ``loadonstart`` when it names a file as text
      the values of the custom parameters the node declares (``custom_pars.take``)
      the items of a list operator (``item_lists.take``)
      ``linked``, and on a GLSL TOP with uniforms ``pixeldat`` and ``shader_dat``

    Set by the build, each only where the design gives no value: ``attribscope`` "P" on a
    SOP to CHOP, the point attribute "P" a GLSL POP writes (``output_attrs_default``),
    ``mode`` "compute" on a GLSL TOP with nothing but a compute shader (``compute_alone``,
    ticket 276), ``outputresolution``
    "custom" beside the two numbers of a TOP's size (``menu_values.with_size_menu``, ticket
    214), and ``own``. A value under the name of a uniform the design lists stands under the
    field of that uniform (``glsl_uniforms.settle``, ticket 272).

    ``own``     what the build adds at write time and no reading of the design alone
                gives: a conversion operator's source, taken from its first wire. It
                takes the place of the empty value the design may give (ticket 174).
    ``linked``  the link parameters the build pointed at a helper DAT. Left out, they are
                worked out as the build does it: each link parameter of the operator's
                helpers that the design leaves empty, also when the design's own DAT has
                the helper's name, wherever it stands (ticket 160). Not when a node that
                is no DAT has the name (``no_dat_beside``, ticket 167): the build docks no
                helper then and leaves the link as the design gave it. The build writes
                these links itself, on lines of their own.

    Quiet: this refuses nothing and warns of nothing. Where the build stops on a step (a
    custom value it refuses, a list field given twice) the parameters come back as that
    step found them."""
    from . import custom_pars, glsl_uniforms, item_lists, menu_values, param_names

    params = node.params_or_none()
    if params is None:                      # a parameter key that holds no object
        return {}
    raw, name = node.raw, node.name
    if node.is_palette:
        return {}
    token = written_token(node)

    def without_custom(params):
        return _without_custom(node, token, params)

    if node.is_container:                   # the container writer
        return without_custom(params)

    given = dict(params)                    # as merged, before anything is taken out
    if node.is_external:
        try:
            _loaded.take_part(params)
        except ValueError:                  # no value: _value_problems refuses it
            pass
    if token.startswith("DAT:"):
        param_names.take_file_link(params, raw.get("file"), token)
    params = without_custom(params)
    renamed, twice = param_names.item_list_names(token, params)
    if not twice:
        _cparm, rest, _values, errors, _warnings = item_lists.take(token, renamed, name)
        if not errors:
            params = rest
    if own:
        names = {k.lower() for k in own}
        params = {k: v for k, v in params.items() if str(k).lower() not in names}
        params.update(own)
    host = glsl_uniforms.uniform_host(token)
    codes = param_names.codes_given(params, token)      # the parameter each name is written as
    if token == "CHOP:sopto" and not {"attribscope", "attscope"} & set(codes.values()):
        params["attribscope"] = "P"
    output = output_attrs_default(token, codes)
    if output:
        params[output] = "P"
    if compute_alone(node, parts.design):
        params["mode"] = "compute"
    params = menu_values.with_size_menu(params, token)
    wired = set(_linked(node, parts, token, given) if linked is None else linked)
    uniforms = glsl_uniforms.check_uniforms(raw.get("uniforms"), name, host)[0] if host else []
    if uniforms:
        params = glsl_uniforms.settle(
            uniforms, params, token, str(menu_values.design_type(node)), name).params
        if host == "TOP":
            wired |= {"pixeldat", "shader_dat"}
    return {k: v for k, v in params.items() if codes.get(k, k) not in wired}


# The parameters a GLSL Advanced POP lists the attributes its shader writes in: of the
# points, the primitives and the vertices. A GLSL POP has one, ``outputattrs``.
ADVANCED_OUTPUTS = ("ptoutputattrs", "primoutputattrs", "vertoutputattrs")


def output_attrs_default(token: str, codes: dict) -> Optional[str]:
    """The parameter a build sets to "P" on the GLSL POP it writes as ``token``, or None.

    A GLSL POP made with an empty list of output attributes does not compile a shader that
    writes ``P``, so a build names that one where the design names none. On a GLSL POP the
    list is ``outputattrs``. A GLSL Advanced POP has no such parameter (ticket 280: the
    build wrote it there all the same, and the shader did not compile): its points are
    listed in ``ptoutputattrs``, and a design that lists primitives or vertices alone
    means a shader that writes no point. ``codes`` are the parameters the design gives,
    by the name each is written as (``param_names.codes_given``).

    ``writer_params`` asks here and so does the builder's own step, which serves a direct
    call that settled no design."""
    from . import glsl_uniforms
    if glsl_uniforms.uniform_host(token) != "POP":
        return None
    own = ADVANCED_OUTPUTS if "adv" in str(token).split(":")[-1].lower() else ("outputattrs",)
    return None if set(own) & set(codes.values()) else own[0]


def _without_custom(node, token: str, params: dict) -> dict:
    """``params`` without the values of the custom parameters ``node`` declares
    (``custom_pars.take``); all of them where the build refuses the design."""
    from . import custom_pars

    if not custom_pars.has_custom_pars(node.raw):
        return params
    return custom_pars.take(node.raw, params, node.name, token).rest


def custom_values(node, token: str) -> list:
    """The values the design gives ``node``'s own custom parameters that may be written as an
    expression, [(name, value)], where the build writes them; ``writer_params`` leaves them
    out (ticket 259)."""
    from . import custom_pars

    params = dict(node.params_or_none() or {})
    if node.is_palette or not custom_pars.has_custom_pars(node.raw) \
            or not custom_pars.take(node.raw, params, node.name, token).pars:
        return []
    return custom_pars.expressions_given(node.raw, params, node.name, token)


def writer_items(node, token: str):
    """The items of a list operator the build writes for ``node`` from a text or an object
    of the design, [(code, value)], and the parameters ``item_lists.take`` read them from;
    ([], {}) for none, or where the build refuses the list. ``writer_params`` leaves them
    out (ticket 259)."""
    from . import item_lists, param_names

    params = node.params_or_none()
    if not params or node.is_palette or node.is_container:
        return [], {}
    renamed, twice = param_names.item_list_names(token, _without_custom(
        node, token, dict(params)))
    if twice:
        return [], {}
    _cparm, _rest, values, errors, _warnings = item_lists.take(token, renamed, node.name)
    if errors:
        return [], {}
    return [(code, v) for code, v in values if isinstance(v, (str, dict))], renamed


def _linked(node, parts: Parts, token: str, given: dict) -> List[str]:
    """The link parameters the build points at a helper DAT of ``node`` (``writer_params``)."""
    specs = _layout.load_docked_specs()
    if not specs.get(token):
        return []
    docked = dict(_layout.docked_children(node.raw, node.name, token, specs, node.listed,
                                          parts.beside(node.raw), anywhere=parts.names(),
                                          tree=parts.design))
    codes = _param_names.codes_given(given, token)
    return [spec["host_param"] for slot, spec in enumerate(specs[token])
            if spec.get("host_param") and not _design.value_of(given, spec["host_param"], codes)
            and not parts.no_dat_beside(node.raw, docked.get(slot))]
