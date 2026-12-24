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
  two nodes of one name in one place
      the second would be written over the first.
  an operator listed where no build reads it
      under a second child key of one node, inside an operator that is no component,
      inside a component that loads its inside from a file, for a ``.tox`` inside a
      parent of the ``"parent"`` form, or in a child key given as an object.
  a node whose type nobody can judge
      an operator inside a component with no type, any node with a family that is none or
      with an empty type, a parent of the ``"parent"`` form that is no component. (An
      operator of the top level has its sentence from td_validate's own check of a type,
      which td_build_project asks too.)
  ``"flags"`` that is no object, or a flag whose value says neither on nor off;
  ``"table_data"`` that is no object of rows.
  an operator with no name
      The build wrote it as ``op0``, a name no wire of the design can know. A
      ``containers`` entry that leaves the name out is named ``container``.
  a number, true or false, or an object where a text belongs (ticket 242)
  a text with no DAT to hold it
      a text field on a node that has no DAT for it, the same text given in two fields
      with two contents, rows in ``table_data`` for a name no DAT has. The sentence names
      the field that works: the field of each helper DAT the operator has, or a Text DAT
      named in ``callbacks`` for an operator that has that parameter and no helper
      (ticket 270).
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
  a text beside a link that cannot be followed
      an operator that carries a shader and also sets the link parameter of the DAT the
      shader goes in (``pixeldat``, ``computedat``, ``callbacks`` ...). The text belongs
      in the DAT the link names: the build makes it when the design has no operator of
      that name (``Parts.docked_as``), a DAT of the design that has no text takes it
      (``Parts.given``), a DAT with the same text is left alone. A DAT with another
      text, an operator that is no DAT, or a link that is not the name of an operator
      beside it is a refusal.

The fields a text is read from, and the order, are here once (``docked_text``,
``dat_script``, ``dat_rows``); the builder asks these and no longer reads the fields
itself, so what ``settle`` expects is what the builder writes.
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import design as _design
from . import node_layout as _layout
from . import op_names as _op_names
from . import op_paths as _op_paths
from . import op_types as _op_types
from . import operator_flags as _operator_flags
from . import param_names as _param_names
from . import param_values as _values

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
    """(field, value) of the first of ``fields`` that holds text or a list, or (None, None).
    What ``is_no_text`` does not hide the text beside it."""
    for field in fields:
        value = op.get(field)
        if value and not is_no_text(value):
            return field, value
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
    """(field, value) of the text ``op`` carries for the docked DAT of ``role``: the
    first of the role's fields that holds text or a list, or (None, None).

    ``allow_generic``: the compute role also reads ``shader`` / ``content`` / ``text``.
    That is the GLSL POP, a compute-only operator whose shader a design writes under
    ``shader``; it is off for an operator that also has a pixel DAT (a GLSL TOP), whose
    ``shader`` is the pixel shader and must not land in the compute DAT as well.

    ``in_callbacks`` (``script_in_callbacks``): the callbacks role also reads ``text``,
    ``textContent`` and ``content``, after its own fields and only as one string: a list
    there stays the operator's rows."""
    named = role_fields(role, allow_generic)
    fields = role_fields(role, allow_generic, in_callbacks)
    return _first_text({field: op.get(field) for field in fields
                        if field in named or isinstance(op.get(field), str)}, fields)


def dat_script(op: dict, in_callbacks: bool = False) -> Tuple[Optional[str], Any]:
    """(field, value) of a DAT's own text: the first of ``script``, ``text``,
    ``textContent``, ``content`` that holds text or a list.

    ``in_callbacks`` (``script_in_callbacks``): of a DAT that keeps its script in a
    callbacks DAT only ``script`` is its own text as well, as it always was; the other three
    belong to the callbacks DAT (``docked_text``)."""
    return _first_text(op, [field for field in SCRIPT_FIELDS
                            if not (in_callbacks and field in OWN_TEXT_FIELDS)])


def dat_rows(op: dict, table_data, name) -> Tuple[Optional[str], Any]:
    """(field, value) of a DAT's rows: the first of ``content``, ``rows``, ``data``,
    ``tableData`` that holds text or a list, else the design's ``table_data`` entry of its
    name (the field is then ``"table_data"``)."""
    field, value = _first_text(op, ROWS_FIELDS)
    if field:
        return field, value
    value = table_data.get(name) if isinstance(table_data, dict) else None
    return ("table_data", value) if value else (None, None)


def plain_name(value) -> bool:
    """``value`` is the name of an operator, as a link parameter gives a DAT beside its
    operator: not a path, not an expression."""
    return isinstance(value, str) and bool(_PLAIN_NAME.match(value))


def tsv_rows(text: str) -> List[List[str]]:
    """The rows of a table given as tab-separated text, one row a line. The builder
    writes a table from text with this, so a row that begins with an empty cell keeps
    it."""
    return [line.split("\t") for line in str(text).strip("\n").split("\n")]


def cell_text(cell) -> str:
    """The text of one cell of a table: ``null`` is an empty cell (ticket 213; it was
    written as the word None)."""
    return "" if cell is None else str(cell)


def table_cells(rows) -> List[List[str]]:
    """The rows a build writes into a table, each cell as text. ``null`` in the place of a
    row is an empty row; a list with no row first is one row."""
    if any(isinstance(row, list) for row in rows):
        rows = [[] if row is None else row for row in rows]
    if not isinstance(rows[0], list):
        rows = [rows]
    return [[cell_text(cell) for cell in row] for row in rows]


def _rows(value) -> List[List[str]]:
    if isinstance(value, str):
        value = tsv_rows(value)
    out = []
    for row in value if isinstance(value, list) else []:
        cells = [cell_text(c) for c in (row if isinstance(row, list) else [row])]
        while cells and cells[-1] == "":
            cells.pop()
        out.append(cells)
    while out and not out[-1]:
        out.pop()
    return out


def same_text(a, b) -> bool:
    """Two texts (or two sets of rows) a design carries are the same."""
    if isinstance(a, str) and isinstance(b, str):
        return a.replace("\r\n", "\n") == b.replace("\r\n", "\n")
    if isinstance(a, list) and isinstance(b, list):
        return _rows(a) == _rows(b)
    return False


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

    ``design``     the design as read (``core/design.py``), components described twice
                   joined; ``design.network`` is what a builder writes from
    ``problems``   one sentence for each part no build would write: td_validate refuses
                   the design with them, a build stops on them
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
    ``warnings``   one sentence for each parameter whose text finds no operator of the
                   built file (core/op_paths.py, ticket 219): td_validate and both builds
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
        self.notes: List[str] = []
        self.left_over: List[str] = []
        self.texts: List[Text] = []
        self.given: Dict[int, Any] = {}
        self.defaulted: Dict[int, str] = {}
        self.docked_as: Dict[Tuple[int, str], str] = {}
        self.warnings: List[str] = []
        self.link_texts: List[str] = []
        self._links_judged: set = set()     # {(id(node), link parameter)} of link_texts
        self.unread_texts: List[str] = []
        self.retired: List[str] = []
        self._beside: Dict[int, dict] = {}
        try:
            for nodes in design.scopes().values():
                named = {n.name: n for n in nodes}
                for n in nodes:
                    self._beside[id(n.raw)] = named
        except Exception:  # noqa: BLE001 -- a design no reader can walk
            pass

    def beside(self, raw) -> Optional[set]:
        """The names of the design's nodes on the level of the node ``raw`` (itself
        among them), or None for a dict that is no node of the design."""
        named = self._beside.get(id(raw))
        return None if named is None else set(named)

    def token_beside(self, raw, name) -> Optional[str]:
        """What the build writes for the design's node called ``name`` on the level of the
        node ``raw``: its token ("DAT:text", "CHOP:constant"), "" for a palette component,
        None when the design has no other node of that name there."""
        node = (self._beside.get(id(raw)) or {}).get(name)
        return None if node is None or node.raw is raw else written_token(node)

    def no_dat_beside(self, raw, name) -> Optional[str]:
        """What stands in the place of the helper DAT ``name`` of the operator ``raw``
        ("CHOP:constant", "palette component"), or None when nothing or a DAT does.

        A helper DAT of an operator is called ``<operator><suffix>``. The design's own DAT
        of that name is the helper; with any other node of that name the operator has no
        such helper, wherever the two stand in the list (tickets 160 and 167)."""
        token = self.token_beside(raw, name)
        if token is None or token.startswith("DAT:"):
            return None
        return token or "palette component"


def written_token(node) -> str:
    """The first line of the ``.n`` file the builder writes for ``node``, or "" when the
    design does not decide it (a palette component is written with the type its
    registry entry gives)."""
    if node.is_palette:
        return ""
    if node.is_external and not node.is_container and \
            str(node.raw.get("family") or "").upper() != "COMP":
        return "COMP:base"         # an external .tox is loaded into a Base COMP
    return node.token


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


def not_an_object(where: str) -> str:
    """The sentence for an entry among the operators or the containers that is no object,
    for td_validate's check of the top level and for ``_form_problems`` at every level."""
    if where.rpartition(".")[2].startswith("containers["):
        return (f"{where} is not an object. Write each container as {{\"name\": \"box1\", "
                f"\"operators\": [{OPERATOR_FORM}]}}.")
    return (f"{where} is not an object. Write each operator as {OPERATOR_FORM}, or "
            f"{COMPONENT_FORM} for a palette component.")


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


def not_a_family(label: str, family: str, families) -> str:
    return (f"{label}: '{family}' is not an operator family. Use one of "
            f"{', '.join(families)}, e.g. \"type\": \"TOP:noise\".")


def _form_problems(tree) -> List[str]:
    """Nodes a build would write although nobody can say what they are, and ``"flags"``
    that no build can read (tickets 143 and 145). Before them the entries that are no
    object (ticket 213). Each sentence starts with the place the design lists the node in."""
    out: List[str] = [not_an_object(place) for place in tree.no_object_places()]
    listed = tree.network.get("operators")
    at_the_top = {id(op) for op in listed} if isinstance(listed, list) else set()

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
            wrong = component_not_text(label, raw)
            out.extend([wrong] if wrong else [])
            continue
        kind, family = raw.get("type"), raw.get("family")
        if not (blank(kind) or isinstance(kind, str)) or \
                not (blank(family) or isinstance(family, str)):
            continue                     # not text: td_validate's own sentence names it
        if id(raw) in at_the_top:
            # Its type is judged as a top-level operator's. The one thing that reading
            # does not see: the .tox build writes a parent as a component whatever it is.
            if node.parent_form and not blank(kind) and node.family == "COMP" \
                    and not _design.is_comp_type(raw):
                inside = _names([child.raw for child in node.operators])
                stated = _op_types.resolve(kind, "", family)
                out.append(f"{label} is a {stated}, not a component, and a .tox build puts "
                           f"the operators that name it as \"parent\" inside it: {inside}. "
                           f"Make it a component (e.g. \"type\": \"base\", \"family\": "
                           f"\"COMP\"), or take their \"parent\" out.")
            continue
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


def _same_name_problems(tree) -> List[str]:
    """Two nodes that would be written to one path. An operator and one ``containers``
    entry of its name are one component, or a sentence of their own (``design.joined``)."""
    at: Dict[str, list] = {}
    for node in tree.walk():
        if _design.usable_name(node.name):    # no name: _form_problems says so
            at.setdefault(node.path, []).append(node)
    out = []
    for nodes in at.values():
        operators = sum(n.kind == "operator" for n in nodes)
        if len(nodes) < 2 or operators == 1:    # one operator: a pair ``joined`` named
            continue
        kinds = " and ".join(
            f"{count} {word}{'s' if count > 1 else ''}" for count, word in (
                (operators, "operator"), (len(nodes) - operators, "container")) if count)
        out.append(f"'{nodes[0].name}' names {len(nodes)} nodes {_where(nodes[0])} "
                   f"({kinds}): each would be written over the one before. Give every "
                   f"node of one place a name of its own.")
    return out


def _unread_problems(tree) -> List[str]:
    """Operators a design lists where no build reads them."""
    out: List[str] = []

    def lists(raw):
        net = raw.get("network") if isinstance(raw.get("network"), dict) else {}
        return [(key, got) for key, got in (
            ("operators", raw.get("operators")), ("network", net.get("operators")),
            ("children", raw.get("children")), ("containers", raw.get("containers")),
            ("network", net.get("containers"))) if isinstance(got, list) and got]

    for node in tree.walk():
        raw = node.raw
        inner = raw.get("network") if isinstance(raw.get("network"), dict) else {}
        for key, got in (("operators", raw.get("operators")), ("children", raw.get("children")),
                         ("network", inner.get("operators"))):
            if isinstance(got, dict) and got:
                out.append(f"'{node.name}' gives \"{key}\" as an object, and what is inside "
                           f"a node is a list: no build reads it. List the operators, e.g. "
                           f"\"operators\": [{{\"name\": \"noise1\", \"type\": "
                           f"\"TOP:noise\"}}].")
        for key, got in lists(raw):
            unread = [c for c in got if isinstance(c, dict) and tree.node_of(c) is None]
            if not unread:
                continue
            name, names = node.name, _names(unread)
            loads = node.raw.get("palette") or node.raw.get("external_tox") \
                or node.raw.get("externaltox")
            if loads:
                out.append(f"'{name}' loads its inside from '{loads}', so what the design "
                           f"lists inside it would not be built: {names}. Remove the "
                           f"list, or build them in a component of their own.")
            elif node.parent_form:
                out.append(f"'{name}' is the parent other operators name with "
                           f"\"parent\", and a .tox build writes only those inside it: "
                           f"what '{name}' lists itself would not be built: {names}. Use "
                           f"one form: list every operator of '{name}' inside it, or give "
                           f"each of them \"parent\": \"{name}\".")
            elif not node.is_container:
                out.append(f"'{name}' is a {node.token or 'node'}, not a component, so "
                           f"what it lists inside it would not be built: {names}. Make "
                           f"'{name}' a component (e.g. \"type\": \"base\", \"family\": "
                           f"\"COMP\") or list them beside it.")
            else:
                read = next((k for k, g in lists(raw) if any(
                    isinstance(c, dict) and tree.node_of(c) is not None for c in g)), None)
                out.append(f"'{name}' lists its inside under both \"{read or 'operators'}\" "
                           f"and \"{key}\": only one of them is read, so {names} would "
                           f"not be built. Put them in one list.")
    return out


def _parent_problems(tree) -> List[str]:
    """What the ``"parent"`` form of a ``.tox`` build cannot follow (ticket 241): a parent
    given as a path, which the build cut to its last part (``"p/q"`` became a second ``q`` at
    the top level), and a parent that is an operator but no component, which cannot hold
    what names it. Said in the words given for an operator that lists its own inside."""
    out: List[str] = []
    for node in tree.top if tree.as_tox else ():
        if not node.parent_form:
            continue
        paths: Dict[str, list] = {}
        named = []
        for child in node.operators:
            value = child.raw.get("parent")
            if len(_design.parent_path(value)) > 1:
                paths.setdefault(str(value), []).append(child.raw)
            else:
                named.append(child.raw)
        for value, children in paths.items():
            parts = _design.parent_path(value)
            names, one = _names(children), len(children) == 1
            inside = f"'{parts[-1]}'" + "".join(f" inside '{p}'" for p in reversed(parts[:-1]))
            there = "in a new" if node.kind == "parent" else "in the"
            out.append(f"{names} name{'s' if one else ''} \"parent\": \"{value}\", a path. A "
                       f".tox build puts an operator only in a component of the top level, "
                       f"by its name, and would write {'it' if one else 'them'} {there} "
                       f"'{parts[-1]}' of the top level. List {'it' if one else 'them'} in "
                       f"the \"operators\" of {inside} instead, or give \"parent\": "
                       f"\"{parts[-1]}\" for a component '{parts[-1]}' of the top level.")
        token = node.token if node.kind == "operator" else ""
        if named and token and not token.startswith("COMP:"):
            one = len(named) == 1
            out.append(f"'{node.name}' is a {token}, not a component, so what it lists "
                       f"inside it would not be built: {_names(named)}, which "
                       f"{'names it as its' if one else 'name it as their'} \"parent\". "
                       f"Make '{node.name}' a component (e.g. \"type\": \"base\", "
                       f"\"family\": \"COMP\") or take \"parent\" off "
                       f"{'it' if one else 'them'}.")
    return out


def _own_text(node, table_data, specs=None):
    """(field, value) of the text or the rows a DAT of the design carries itself."""
    field, value = dat_script(node.raw, script_in_callbacks(written_token(node), specs))
    if is_text(value):
        return field, value
    field, value = dat_rows(node.raw, table_data, node.name)
    return (field, value) if is_text(value) else (None, None)


def _takes_default_text(host, own, spec: dict, link, table_data) -> bool:
    """``own``, the design's node with the name of a helper of ``host``, is that helper
    and has no text from anywhere: the build gives it the text TouchDesigner puts in a
    new one, as in a helper it makes itself. Not when the design sets the link itself
    (``link``: it then names a DAT of its own), nor for a DAT of another kind or one that
    names a file."""
    if host.parent_form or not spec.get("stub") or link:
        return False
    if own is host or own.is_container or written_token(own) != f"DAT:{spec['dat']}":
        return False
    if own.raw.get("file") or any(str(key).lower() == "file" and value for key, value
                                  in (own.params_or_none() or {}).items()):
        return False
    return _own_text(own, table_data)[1] is None


def settle(design, *, as_tox: bool = False, root: str = _design.PROJECT_ROOT,
           roots=None, specs: Optional[dict] = None, toe: Optional[bool] = None) -> Parts:
    """Read ``design`` (``design.read``, same arguments) and work out what a build of it
    writes: ``Parts``. ``specs`` is the docked-DAT table, keyed by token
    (``node_layout.load_docked_specs()`` when left out). ``toe``: the built file is a .toe
    (True), a .tox (False) or not known (None), for the warnings of ``op_paths``, which a
    design with problems does not get. Quiet: a design that cannot be walked gives no parts
    and no problems, and the other checks name what is wrong."""
    tree = _design.read(design, as_tox=as_tox, root=root, roots=roots)
    parts = Parts(tree)
    parts.problems.extend(tree.described_twice)
    try:
        parts.problems.extend(_form_problems(tree))
        parts.problems.extend(_names_not_taken(tree))
        from . import dat_files                      # it reads this module
        parts.problems.extend(dat_files.unusable(tree))
        wrong = table_data_problem(tree.network.get("table_data"))
        parts.problems.extend([wrong] if wrong else [])
        parts.problems.extend(_same_name_problems(tree))
        parts.problems.extend(_unread_problems(tree))
        parts.problems.extend(_parent_problems(tree))
        parts.problems.extend(_value_problems(tree, parts.left_over))
        _settle_texts(parts, _layout.load_docked_specs() if specs is None else specs)
    except Exception:  # noqa: BLE001 -- a design no reader can walk; the build names it
        pass
    if not parts.problems:
        try:
            parts.warnings = _op_paths.findings(tree, toe=toe, judged=parts._links_judged)
        except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
            parts.warnings = []
    try:
        parts.retired = retired_findings(tree)
    except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
        parts.retired = []
    return parts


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
    or no list at all for the size of a TOP (ticket 290).

    ``raw`` in another way than ``{"raw": X}`` is wrong on every node (ticket 105). For the
    rest a value is left alone where the build does not write the parameter from it: a
    palette component (its parameters are dropped with a warning), and what has a rule and
    a sentence of its own (a component's custom parameters, the items of a list operator
    whose list has a fault)."""
    from . import custom_pars, glsl_uniforms, item_lists, menu_values, param_names
    said = []
    for node in tree.walk():
        params = node.params_or_none() or {}
        rest = {}
        for pname, value in params.items():
            each = value if isinstance(value, (list, tuple)) else [value]
            wrong = [p for p in (_values.raw_problem(node.name, pname, x) for x in each) if p]
            said += wrong
            if not wrong:
                rest[pname] = value
        if node.is_palette and not node.parent_form:
            continue
        if not any(v is None or isinstance(v, (dict, list, tuple))
                   or menu_values.is_resolution(k) for k, v in rest.items()):
            continue
        own = custom_pars.declared_names(node.raw)
        token = node.token if node.parent_form else written_token(node)
        renamed, twice = param_names.item_list_names(token, rest)
        items = []
        if not twice:
            _cparm, left, items, faults, _warnings = item_lists.take(token, renamed, node.name)
            rest, items = ((left, items) if not faults else
                           ({k: v for k, v in renamed.items()
                             if not item_lists.is_item(token, str(k))}, []))
        # a value under a uniform's name is judged as one of `uniforms` is (ticket 272)
        own |= glsl_uniforms.design_names(node.raw, rest, token)
        for pname, given in [(k, v) for k, v in rest.items() if k not in own] + list(items):
            if str(pname) == "uniforms" and isinstance(given, (dict, list)):
                said.append(glsl_uniforms.misplaced(node.name, token, given))
                continue
            try:
                value, expr, _promote = _values.value_and_expr(node.name, pname, given)
            except ValueError as e:
                said.append(str(e))
                continue
            names = menu_values.component_names(pname, value, token)
            if expr and names:      # the list is split, and its expression fits no part of it
                what, advice = (("a list of expressions", "each expression to its own field")
                                if isinstance(expr, (list, tuple)) else
                                ("one expression", "the expression to the field it is for"))
                left_over.append(
                    f"'{node.name}': parameter '{pname}' has a list of values and {what}, "
                    f"{str(expr)[:60]!r}: only the values are written. Give {advice}: "
                    f"{', '.join(names)}.")
            if not isinstance(value, (list, tuple)):
                one = None if _values.is_raw(given) else menu_values.size_in_one(pname, token)
                if one:
                    said.append(f"'{node.name}': parameter '{pname}' is {str(given)[:80]}. {one}")
                continue
            needs = menu_values.list_needs(pname, value)
            if needs:
                said.append(f"'{node.name}': parameter '{pname}' is {str(list(value))[:80]}. "
                            f"{needs}")
                continue
            more = menu_values.left_over(pname, value, token)
            if more:
                (said if more[1] else left_over).append(
                    f"'{node.name}': parameter '{pname}' {more[0]}")
                if more[1]:
                    continue
            names = menu_values.component_names(pname, value, token)
            if (expr and names is None) \
                    or not any(x is None or isinstance(x, dict) for x in value):
                continue
            if names is None and None in value:
                said.append(_values.no_value(node.name, pname, "a list with null in it"))
                continue
            if names is None:
                said.append(
                    f"'{node.name}': parameter '{pname}' is a list with an object in it: "
                    f"{str(value)[:80]}. The build does not split a list for this parameter. "
                    f"Give each component as a parameter under its own name (tx, ty), with "
                    f"its own value or {{\"expr\": \"absTime.seconds\"}}.")
                continue
            for name, one in zip(names, value):
                try:
                    _values.value_and_expr(node.name, name, one)
                except ValueError as e:
                    said.append(str(e))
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


def _read_before(node, field: str, specs: dict) -> Optional[str]:
    """The field that is read before ``field`` for the same helper DAT of ``node`` and holds
    no text (``"shader": "  "`` beside a real ``"pixel_shader"``), or None. The text in
    ``field`` is then not read, and the reason is not that the operator has no DAT for it."""
    if node.is_container or node.is_palette:
        return None
    token = written_token(node)
    op_specs = specs.get(token) or []
    has_pixel = any(s.get("role") == "pixel" for s in op_specs)
    in_callbacks = script_in_callbacks(token, specs)
    for spec in op_specs:
        role = spec.get("role", "")
        if spec.get("dat") not in ("text", "table") \
                or field not in role_fields(role, not has_pixel, in_callbacks):
            continue
        first, text = docked_text(node.raw, role, not has_pixel, in_callbacks)
        if first and first != field and not is_text(text):
            return first
    return None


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
    """The design gives ``node`` the shader of ``role``: as a text, by the parameter that
    names its DAT, or as a DAT of its own with the helper's name (``beside``: the names in
    the same network). A link that says the helper's own name, with no DAT of that name in
    the design, gives none: what stands there is the helper's example or nothing."""
    spec = next(spec for spec in op_specs if spec.get("role") == role)
    helper = f"{node.name}{spec.get('suffix', '')}"
    if is_text(docked_text(node.raw, role)[1]) or helper in beside:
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
    if node.is_container or node.is_palette or node.parent_form:
        return False
    token = written_token(node)
    op_specs = (_layout.load_docked_specs() if specs is None else specs).get(token)
    if not _has_both_shaders(op_specs):
        return False
    params = node.params_or_none() or {}
    codes = _param_names.codes_given(params, token)
    beside = {other.name for other in tree.scopes().get(node.scope, ()) if other is not node}
    return (not {"mode", "vertexdat"} & set(codes.values())
            and _brings(node, "compute", op_specs, params, codes, beside)
            and not _brings(node, "pixel", op_specs, params, codes, beside))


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
    mode = _values.plain(_design.value_of(params, "mode", codes))
    if isinstance(mode, dict):
        mode = None if mode.get("expr") or mode.get("expression") else mode.get("value")
    set_it = "" if mode == "compute" else ", with \"parameters\": {\"mode\": \"compute\"}"
    declares = _THREADS.search(_COMMENT.sub(" ", text))
    if not declares and "".join(str(mode).lower().split()) not in _COMPUTE_MODE:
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


def _settle_texts(parts: Parts, specs: dict) -> None:
    tree = parts.design
    table_data = tree.network.get("table_data")
    table_data = table_data if isinstance(table_data, dict) else {}
    scopes = {scope: {n.name: n for n in nodes} for scope, nodes in tree.scopes().items()}
    used: Dict[int, set] = {}      # id(node) -> the fields whose text has a place
    rivals: Dict[int, dict] = {}   # id(node) -> {field: the field read in its place}
    rows_used = set()

    def chose(node, fields, field):
        used.setdefault(id(node), set()).add(field)
        for other in fields:
            if other != field:
                rivals.setdefault(id(node), {}).setdefault(other, field)

    def own_token(node) -> str:
        return "" if node.is_container or node.is_palette else written_token(node)

    def is_dat(node) -> bool:       # one that can hold a text
        token = own_token(node)
        return token.startswith("DAT:") and not keeps_no_text(token)

    # 1. the text an operator carries for a helper DAT the builder docks to it
    without_text = []   # (a DAT of the design that is a helper, its operator, default text)
    for node in tree.walk():
        if node.is_container or node.is_palette:
            continue
        op_specs = specs.get(written_token(node)) or []
        has_pixel = any(s.get("role") == "pixel" for s in op_specs)
        in_callbacks = script_in_callbacks(written_token(node), specs)
        params = node.params_or_none() or {}
        codes = _param_names.codes_given(params, written_token(node)) if op_specs else {}
        for spec in op_specs:
            if spec.get("dat") not in ("text", "table"):
                continue
            role = spec.get("role", "")
            link_par = spec.get("host_param")
            given = _design.value_of(params, link_par, codes) if link_par else None
            fields = role_fields(role, not has_pixel, in_callbacks)
            field, text = docked_text(node.raw, role, not has_pixel, in_callbacks)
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
                given_as = [name for name in params
                            if codes.get(name, str(name).lower()) == link_par][-1]
                refused, warned = _link_finding(node, given_as, link_par, given,
                                                named_field(role))
                if refused:
                    parts.problems.append(refused)
                if warned:
                    parts.link_texts.append(warned)
                    parts._links_judged.add((id(node.raw), link_par))
            if not is_text(text):
                own = scopes.get(node.scope, {}).get(f"{node.name}{spec.get('suffix', '')}")
                if own is not None and _takes_default_text(node, own, spec, given, table_data):
                    without_text.append((own, node, spec["stub"]))
                continue
            chose(node, fields, field)
            named = scopes.get(node.scope, {})
            misplaced = _file_as_text(node, role, field, text, link_par, named) or (
                role == "pixel" and _for_compute(
                    node, field, text, op_specs, params, codes, named))
            if misplaced:
                parts.problems.append(misplaced)
                continue
            link = _values.plain(given)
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
            target = link or f"{node.name}{spec.get('suffix', '')}"
            dat = scopes.get(node.scope, {}).get(target)
            dat_path = "/".join((tree.root,) + node.scope + (target,))
            if dat is None or dat is node:
                if link:        # the build makes the DAT under the name the link gives
                    parts.docked_as[(id(node.raw), spec.get("suffix", ""))] = target
                parts.texts.append(Text(node, field, text, dat_path, kind))
                continue
            if not is_dat(dat):
                parts.problems.append(
                    f"{what} and " + (f"sets \"{link_par}\" to" if link else "has beside it")
                    + f" '{target}', which is a {written_token(dat) or 'component'} and "
                    f"cannot hold text. Name a Text DAT, or "
                    + (f"remove \"{link_par}\" and the build makes one."
                       if link else f"give '{target}' another name."))
                continue
            own_field, own = _own_text(dat, table_data, specs)
            if own is None:
                parts.given[id(dat.raw)] = text
                parts.texts.append(Text(node, field, text, dat.path, (
                    "table" if "table" in written_token(dat).lower()
                    or isinstance(text, list) else "text")))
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

    # 2. the text and the rows a DAT carries itself
    for node in tree.walk():
        if not is_dat(node):
            continue
        is_table = "table" in written_token(node).lower()
        in_callbacks = script_in_callbacks(written_token(node), specs)
        field, script = dat_script(node.raw, in_callbacks)
        rows_field, rows = dat_rows(node.raw, table_data, node.name)
        has_script = isinstance(script, str) and is_text(script)
        has_rows = isinstance(rows, list) and is_text(rows)
        # Of a DAT that keeps its script in a callbacks DAT, "script" is that script and
        # the operator's own text as well. Beside "callbacks" with another script there
        # would be two, and nothing runs the operator's own: it is no text of this DAT
        # then, and step 3 names it as given twice (ticket 270). What is no script there
        # (a list, a number) has its own sentence from step 1.
        before = rivals.get(id(node), {}).get(field) if in_callbacks and has_script else None
        other = node.raw.get(before) if before else None
        if isinstance(other, str) and is_text(other) and not same_text(script, other):
            has_script = False
        if has_rows:
            chose(node, ROWS_FIELDS, rows_field)
            if rows_field == "table_data":
                rows_used.add(node.name)
            parts.texts.append(Text(node, rows_field, rows, node.path, "table"))
        if has_script and not (is_table and has_rows and not same_text(tsv_rows(script), rows)):
            # (a table's rows are written last: tab-separated text beside other rows
            #  would be written over, and is named below)
            chose(node, SCRIPT_FIELDS, field)
            parts.texts.append(Text(node, field, script, node.path,
                                    "table" if is_table else "text"))
        elif has_script:
            rivals.setdefault(id(node), {})[field] = rows_field
        listed = table_data.get(node.name)      # (text: table_data_problem)
        if has_rows and rows_field != "table_data" and isinstance(listed, list) and listed \
                and not same_text(listed, rows):
            parts.problems.append(
                f"'{node.name}' gets its rows twice, from its own \"{rows_field}\" and "
                f"from \"table_data\", and they differ: only \"{rows_field}\" would be "
                f"built. Give the rows once.")
            rows_used.add(node.name)
        elif has_rows and rows_field != "table_data":
            rows_used.add(node.name)

    # 3. a text field with nothing to hold it
    for node in tree.walk():
        mine, instead = used.get(id(node), set()), rivals.get(id(node), {})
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
            elif _read_before(node, field, specs):
                first = _read_before(node, field, specs)
                parts.problems.append(
                    f"'{node.name}' carries {held} in \"{field}\", and no build writes it: "
                    f"\"{first}\" is read before it for the same DAT and holds no text. "
                    f"Take \"{first}\" out, or give the text there.")
            elif keeps_no_text(own_token(node)) and field not in ("callbacks", "callback"):
                token = own_token(node)
                parts.problems.append(
                    f"'{node.name}' carries {held} in \"{field}\", and a {token} "
                    f"{_keeps_none(token)}")
            elif is_dat(node) or (keeps_no_text(own_token(node)) and isinstance(value, str)
                                  and _names_callbacks(own_token(node))):
                token = written_token(node)
                if script_in_callbacks(token, specs):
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

    # 4. rows in table_data for a name no DAT has, and no rows for a name
    by_name: Dict[str, list] = {}
    for node in tree.walk():
        by_name.setdefault(node.name, []).append(node)
    for name, rows in table_data.items():
        found = by_name.get(name) or []
        dats = [node for node in found if is_dat(node)]
        token = written_token(found[0]) if found else ""
        no_dat = (f"which is a {token}, and that keeps no text of its own (it lists "
                  f"{_LISTS[token]})" if keeps_no_text(token)
                  else f"which is a {token or 'component'} and not a DAT" if found
                  else "and the design has no operator of that name")
        if no_rows(rows):
            empty = [node for node in dats if id(node.raw) not in parts.given
                     and _own_text(node, table_data, specs)[1] is None]
            if empty or not dats:
                given = "null" if rows is None else "an empty text"
                parts.notes.append(
                    f"\"table_data\" gives '{name}' {given} and no rows, "
                    + (f"so '{name}' is built empty" if empty else no_dat)
                    + f". Give the rows as a list, e.g. \"{name}\": "
                    f"[[\"name\", \"value\"], [\"a\", 1]], or leave the entry out.")
            continue
        if not isinstance(rows, list) or not is_text(rows) or name in rows_used:
            continue        # (rows that are no list: table_data_problem)
        parts.problems.append(
            f"\"table_data\" gives rows for '{name}', {no_dat}"
            f": no build writes them. Name a Table DAT of the design, e.g. "
            f"{{\"name\": \"{name if not found else 'table1'}\", \"type\": \"table\", "
            f"\"family\": \"DAT\"}}.")
    _say_what_was_not_read(parts)


# --------------------------------------------------------------------------------------
# The build's own check
# --------------------------------------------------------------------------------------

def read_text_file(path) -> str:
    """The text of a DAT's ``.text`` file as the builder writes it: ``2\\n*``, five
    numbers, the length, the text."""
    raw = Path(path).read_bytes()
    if raw[:3] != b"2\n*":
        return raw.decode("utf-8", "replace")
    (length,) = struct.unpack(">I", raw[23:27])
    return raw[27:27 + length].decode("utf-8", "replace")


def read_table_file(path) -> List[List[str]]:
    """The rows of a DAT's ``.table`` file as the builder writes it."""
    raw = Path(path).read_bytes()
    if raw[:3] != b"1\n*":
        return tsv_rows(raw.decode("utf-8", "replace"))
    _one, rows, cols, _zero = struct.unpack("<4I", raw[6:22])
    at, out = 22, []
    for _row in range(rows):
        cells = []
        for _col in range(cols):
            length = raw[at + 4]
            cells.append(raw[at + 5:at + 5 + length].decode("utf-8", "replace"))
            at += 5 + length + 3
        out.append(cells)
    return out


def _holds(text: Text, folder: Path, linked) -> bool:
    """The DAT ``text.dat`` holds ``text.value``: in its own file in the working folder,
    or, in a linked build, in the file the builder links it to."""
    # (paths by text, as the builder makes them: a name is not checked or cleaned here)
    as_text, as_table = folder / (text.dat + ".text"), folder / (text.dat + ".table")
    name = text.dat.rpartition("/")[2]
    try:
        if text.kind == "text" and as_text.is_file():
            return same_text(read_text_file(as_text), text.value)
        if as_table.is_file() and _rows(read_table_file(as_table)) == _rows(text.value):
            return True
        if text.kind == "table":
            return False
    except (OSError, ValueError, struct.error, IndexError):
        return False
    return any(Path(rel).stem == name and same_text(data.decode("utf-8", "replace"), text.value)
               for rel, data in (linked or {}).items())


def missing(parts: Parts, folder, linked=None) -> List[str]:
    """The parts of the design that are not in the files of ``folder``, the working
    folder of a build, one phrase each: an operator with no ``.n`` file or with another
    token on its first line, a text that is not in its DAT. ``linked`` are the files a
    linked build (``"standalone": false``) writes beside the built one in place of
    embedding them, ``{relative path: bytes}``: they go to disk after this check."""
    folder = Path(folder)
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
    """The sentence a build stops with when its own check finds parts missing."""
    shown = "; ".join(lost[:10]) + (f"; and {len(lost) - 10} more" if len(lost) > 10 else "")
    return (f"Build stopped: {len(lost)} part(s) of the design are not in what was written"
            f"{' for ' + artifact if artifact else ''}: {shown}. No file was made from it. "
            f"Each was read from the design and should have been written. A name that "
            f"cannot be a file name (one with ':', '*', '?', '\"', '<', '>' or '|') does "
            f"this: rename it. Otherwise the fault is the builder's: report it with the "
            f"design.")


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
      the values of a component's own custom parameters (``custom_pars.value_entries``)
      the items of a list operator (``item_lists.take``)
      ``linked``, and on a GLSL TOP with uniforms ``pixeldat`` and ``shader_dat``

    Set by the build, each only where the design gives no value: ``attribscope`` "P" on a
    SOP to CHOP, ``outputattrs`` "P" on a GLSL POP, ``mode`` "compute" on a GLSL TOP with
    nothing but a compute shader (``compute_alone``, ticket 276), ``outputresolution``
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
    as_parent = node.parent_form            # written by the .tox builder, whatever it names
    if node.is_palette and not as_parent:
        return {}
    token = node.token if as_parent else written_token(node)

    def without_custom(params):
        if not custom_pars.has_custom_pars(raw) or not token.startswith("COMP:"):
            return params
        pars, _pages, problems = custom_pars.check_custom_pars(raw, name)
        if problems:
            return params
        _entries, rest, problems = custom_pars.value_entries(pars, params, name)
        return params if problems else rest

    if node.is_container:                   # the container writer
        return without_custom(params)

    given = dict(params)                    # as merged, before anything is taken out
    if node.is_external:
        for key in list(params):
            if isinstance(key, str) and key.lower() == "subcompname":
                del params[key]
                break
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
    if host == "POP" and "outputattrs" not in codes.values():
        params["outputattrs"] = "P"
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


def _linked(node, parts: Parts, token: str, given: dict) -> List[str]:
    """The link parameters the build points at a helper DAT of ``node`` (``writer_params``)."""
    if node.parent_form:        # written by the .tox builder, which docks nothing to it
        return []
    specs = _layout.load_docked_specs()
    if not specs.get(token):
        return []
    docked = dict(_layout.docked_children(node.raw, node.name, token, specs, node.listed,
                                          parts.beside(node.raw)))
    codes = _param_names.codes_given(given, token)
    return [spec["host_param"] for slot, spec in enumerate(specs[token])
            if spec.get("host_param") and not _design.value_of(given, spec["host_param"], codes)
            and not parts.no_dat_beside(node.raw, docked.get(slot))]
