"""A parameter a design leaves out starts where a new operator starts.

TouchDesigner gives a parameter that a file leaves out its declared default, the KB's
``default``. An operator made in TouchDesigner, by script or by hand, starts elsewhere on
some parameters: time slicing is on for a new Lag CHOP, a new Camera COMP stands five
units back, a new Render TOP is 1280 x 720, a new Execute DAT is set to Python. So a
design built to a file and the same design made live did not start alike (ticket 101,
measured on TouchDesigner 2025.33550).

The KB build records that value on the parameter's record in KB/operators.json as
``starts_at``, an object with ``val`` (a constant) or ``expr`` (the text of an
expression); ``default`` stays the declared default, and ``metadata`` names the
TouchDesigner build it was measured on (``starts_measured_on``). The object also holds
``points_at`` where the value names an operator a built file may not hold:
``own_operators`` or ``touchdesigner``. A KB without the field changes nothing here:
``load`` gives nothing and ``write`` leaves every file as it is.

  ``load(source)``
      the starting values of the KB in use, by operator token, and what is left out
      with the reason.
  ``write(parts, folder, parm_line)``
      the build's pass. After the last operator is written, each node of the design
      gets a line for every starting value its ``.parm`` file has no line for. Both
      builders call it once, in the tail they share.

A parameter the design sets is never written again, whatever way the design sets it,
because the pass reads the finished ``.parm`` file and not the design: a name that has a
line there keeps it. That covers what the builder writes on its own as well (the link to
a docked DAT, a file link, the uniforms of a GLSL TOP).

A switch that starts off is not written beside the parameter it is for (``SWITCH_FOR``). A
new Button or Slider COMP has ``enablecloning`` and ``enableexternaltox`` off; written beside
the ``clone`` or ``externaltox`` a design gives, they would keep TouchDesigner from filling
the component (ticket 319). Left out, the switch gets its declared default, on. What fills a
component is ``wires.filled_by``'s to say; this pass looks at the finished file only.

Never written, each for the reason ``Starts.left_out`` gives:

  ``MACHINE``     a menu TouchDesigner fills from the machine (``machine_menu``).
  ``HELPER``      the link to a helper DAT (``callbacks``, ``pixeldat``, ...). The docking
                  table makes the DAT and writes the link under the operator's own name.
  ``ITEM``        a field of a sequence block (the points of a Line POP). TouchDesigner
                  makes the block itself, with a new operator's values, as soon as the
                  loaded operator may cook (seen on 2025.33550, ticket 102); a value
                  written without its block is dropped (``core/item_lists.py``).
  ``INSIDE``      a value that names one operator inside the component (``./back`` on a
                  Slider COMP, ``me.op('in1')`` on a Table COMP). TouchDesigner makes
                  those operators with the component; a built component holds only what
                  the design lists, so the reference would point at nothing.
  ``BUILT_IN``    a value that points at a component of TouchDesigner's own
                  (``op.TDTox``, ``/sys/local/time``) or reads an extension that comes
                  from one (``me.EncloseOPs``).
  ``NOTE_LINE``   any value of an Annotate COMP. Its lines are the ones TouchDesigner saves
                  with a note, and a file with nine such notes crashed it for a reason not
                  known: the build adds none of its own (``core/annotate.py``, ticket 282).
  ``POINTS_AT``   marked ``points_at`` in the KB with a word this module does not know.
  ``SAME``        a value equal to the declared default: a left-out parameter gets it
                  anyway.
  ``UNREADABLE``  an entry that holds no value one line can carry.

``INSIDE`` and ``BUILT_IN`` follow the KB's mark, ``points_at``, and the shape of the
value as well, so a KB made before the mark, or a value the mark misses, is still held back.

A node whose parameters come from a file is skipped as a whole: a palette component and
an ``external_tox`` placeholder. So is a node the build makes without the design asking
(the root, a helper DAT, a parent made up for the ``"parent"`` form).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from . import design_parts as _parts
from . import item_lists as _item_lists
from . import node_layout as _layout
from . import op_types as _op_types
from . import parm_text as _parm_text

logger = logging.getLogger(__name__)

FIELD = "starts_at"
MARK = "points_at"                     # inside FIELD: what the value points at
MEASURED_ON = "starts_measured_on"
# The mode numbers of a ``.parm`` line: a constant, a Python expression.
CONSTANT, EXPRESSION = 0, 49

MACHINE = "a menu TouchDesigner fills from the machine"
HELPER = "the link to a helper DAT, which the docking table writes"
ITEM = "a field of a sequence block, which TouchDesigner makes itself"
INSIDE = "names an operator inside the component, which a built component does not have"
BUILT_IN = ("points at a component of TouchDesigner's own, or reads an extension that "
            "comes from one")
NOTE_LINE = "a line of an Annotate COMP, to which a build adds none (ticket 282)"
POINTS_AT = "marked in the KB as pointing at an operator a built file may not hold"
SAME = "equal to the declared default, which a left-out parameter gets anyway"
UNREADABLE = "not a value one line can carry"

# {a switch: the parameter that does nothing while it is off}
SWITCH_FOR = {"enablecloning": "clone", "enableexternaltox": "externaltox"}

# './back': one operator below the component. './*' is a pattern and names none.
_ONE_INSIDE = re.compile(r"^\./[^\s*?\[\]]+$")
# TouchDesigner's own components: the trees no project file holds, and the global
# shortcuts that lead into them (op.TDTox, op.TDAnnotate, op.TDResources ...).
_OWN_TREE = re.compile(r"^/(?:sys|ui)(?:/|$)")
_OWN_SHORTCUT = re.compile(r"\bop\.TD[A-Za-z]\w*")
# An expression that reads a member with a capital letter reads an extension or a custom
# parameter (TouchDesigner's own members start in lower case); ext., iop., ipar. and a
# parent shortcut need a component around the node that the design may not have.
_MEMBER = re.compile(r"\b(?:me|parent\(\))\.[A-Z]\w*|\b(?:ext|iop|ipar|parent)\.[A-Za-z_]\w*")
# An expression that looks an operator up by name.
_LOOKUP = re.compile(r"\bops?\s*\(|\bme\.(?:findChildren|children)\b")

Value = Tuple[Any, Optional[str]]      # (the constant, the expression or None)


class Starts:
    """The starting values of one KB.

    ``values``       {token: {parameter: (constant, expression or None)}}: what a build
                     writes for a parameter the design leaves out
    ``left_out``     {token: {parameter: reason}}: recorded in the KB, never written
    ``measured_on``  the TouchDesigner build the values were measured on, or ""

    False when the KB has no value to write.
    """

    def __init__(self):
        self.values: Dict[str, Dict[str, Value]] = {}
        self.left_out: Dict[str, Dict[str, str]] = {}
        self.measured_on = ""

    def __bool__(self) -> bool:
        return bool(self.values)

    def __repr__(self):
        return (f"<Starts {sum(map(len, self.values.values()))} values on "
                f"{len(self.values)} operators, measured on {self.measured_on or '?'}>")


# --------------------------------------------------------------------------------------
# Reading the KB
# --------------------------------------------------------------------------------------

def kb_source() -> Path:
    """The file of the KB in use."""
    from paths import KB_OPERATORS  # lazy: no import-time repo dependency
    return Path(KB_OPERATORS)


def helper_links() -> frozenset:
    """Every parameter name that links a helper DAT somewhere in the docking table."""
    names = set()
    for specs in _layout.load_docked_specs().values():
        for spec in specs if isinstance(specs, list) else []:
            if isinstance(spec, dict) and isinstance(spec.get("host_param"), str):
                names.add(spec["host_param"].lower())
    return frozenset(names)


def token_of(record: dict) -> str:
    """The token the builder writes for the operator of a KB record: its ``build_token``,
    or, for a record without one, the family and the name without its spaces."""
    token = record.get("build_token")
    if isinstance(token, str) and ":" in token:
        return token
    family, name = record.get("family"), record.get("name")
    if not (isinstance(family, str) and isinstance(name, str) and family and name):
        return ""
    base = name[:-len(family)] if name.endswith(family) else name
    return f"{family.upper()}:{_op_types.alnum(base)}"


def _scalar(value) -> bool:
    return isinstance(value, (bool, int, float, str))


def _equal(a, b) -> bool:
    """Two values a ``.parm`` line would carry alike: numbers by value, a toggle as its
    0 or 1, text letter for letter."""
    if isinstance(a, str) or isinstance(b, str):
        return isinstance(a, str) and isinstance(b, str) and a == b
    if isinstance(a, bool) or isinstance(b, bool):
        return _scalar(a) and _scalar(b) and a in (0, 1) and b in (0, 1) and bool(a) == bool(b)
    return _scalar(a) and _scalar(b) and a == b


def _judge(token: str, record: dict, links: frozenset) -> Tuple[Optional[Value], Optional[str]]:
    """(what is written for the parameter of ``record``, None) or (None, the reason it
    is not)."""
    code, start, default = str(record.get("code")), record.get(FIELD), record.get("default")
    if record.get("machine_menu"):
        return None, MACHINE
    if not isinstance(start, dict):
        return None, UNREADABLE
    if start.get(MARK) is not None:
        return None, {"own_operators": INSIDE, "touchdesigner": BUILT_IN}.get(
            start[MARK] if isinstance(start[MARK], str) else "", POINTS_AT)
    if code.lower() in links:
        return None, HELPER
    if _item_lists.is_item(token, code):
        return None, ITEM
    expr, value = start.get("expr"), start.get("val")
    if expr is not None and not (isinstance(expr, str) and (expr.strip() or "val" in start)):
        return None, UNREADABLE
    if isinstance(expr, str) and expr.strip():
        if "\n" in expr or "\r" in expr:
            return None, UNREADABLE
        if _OWN_SHORTCUT.search(expr) or _MEMBER.search(expr):
            return None, BUILT_IN
        if _LOOKUP.search(expr):
            return None, INSIDE
        # the constant kept under the expression: the one given, else the declared default
        constant = value if _scalar(value) else default if _scalar(default) else 0
        if isinstance(constant, str) and ("\n" in constant or "\r" in constant):
            constant = 0
        return (constant, expr), None
    if not _scalar(value):
        return None, UNREADABLE
    if isinstance(value, str):
        if "\n" in value or "\r" in value:
            return None, UNREADABLE
        if _OWN_SHORTCUT.search(value) or _OWN_TREE.match(value):
            return None, BUILT_IN
        if _ONE_INSIDE.match(value):
            return None, INSIDE
    if "default" in record and _equal(value, default):
        return None, SAME
    return (value, None), None


def read(kb) -> Starts:
    """The starting values of a KB given as the object KB/operators.json holds."""
    out = Starts()
    if not isinstance(kb, dict):
        return out
    meta = kb.get("metadata")
    if isinstance(meta, dict) and isinstance(meta.get(MEASURED_ON), str):
        out.measured_on = meta[MEASURED_ON]
    links = None
    operators = kb.get("operators")
    for record in operators if isinstance(operators, list) else []:
        parameters = record.get("parameters") if isinstance(record, dict) else None
        if not isinstance(parameters, list):
            continue
        token = None
        for parameter in parameters:
            if not isinstance(parameter, dict) or parameter.get(FIELD) is None \
                    or not isinstance(parameter.get("code"), str):
                continue
            if token is None:
                token = token_of(record)
                links = helper_links() if links is None else links
            if not token or parameter["code"] in out.values.get(token, {}) \
                    or parameter["code"] in out.left_out.get(token, {}):
                continue            # no token to find it by, or the token's second record
            value, why = _judge(token, parameter, links)
            if why is None and token == _layout.NOTE:
                why = NOTE_LINE
            if why:
                out.left_out.setdefault(token, {})[parameter["code"]] = why
            else:
                out.values.setdefault(token, {})[parameter["code"]] = value
    return out


_CACHE: Dict[str, Any] = {}


def load(source=None) -> Starts:
    """The starting values of the KB in use: ``kb_source()``, or ``source``, a path or
    the object the file holds. A file is read once and again when it changes. A KB that
    is missing, cannot be read or has no ``starts_at`` gives nothing: a build then writes
    what it wrote before the field existed."""
    if isinstance(source, dict):
        return read(source)
    path = Path(source) if source is not None else Path(kb_source())
    try:
        stat = path.stat()
    except OSError:
        return Starts()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _CACHE.get("key") != key:
        got = Starts()
        try:
            raw = path.read_bytes()
            # (most KBs in use have no such field: no need to parse 37 MB to learn that)
            if b'"' + FIELD.encode() + b'"' in raw:
                got = read(json.loads(raw))
        except (OSError, ValueError) as exc:
            logger.warning("starting values not read from %s (%s): a parameter a design "
                           "leaves out gets its declared default", path.name, exc)
        _CACHE["key"], _CACHE["starts"] = key, got
    return _CACHE["starts"]


# --------------------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------------------

def complete(text: str, values: Dict[str, Value],
             parm_line: Callable[..., str]) -> Tuple[str, int]:
    """``text``, the ``.parm`` file of one node, with a line for every parameter of
    ``values`` it has no line for: (the text, the number of lines added). A switch of
    ``SWITCH_FOR`` that starts off gets none beside its parameter's own line. The lines go
    after the ones that are there, before the closing ``?``. ``parm_line(name, mode,
    value, expr=None)`` is the builder's one way to write a line. A text that is not a
    ``.parm`` file as the builder writes it is given back as it is."""
    if not values or not (text.startswith("?\n") and text.endswith("\n?\n")):
        return text, 0
    there = {line.split(None, 1)[0].lower()
             for line in _parm_text.lines(text[2:-2]) if line.strip()}
    new = [parm_line(code, EXPRESSION, value, expr) if expr else
           parm_line(code, CONSTANT, value)
           for code, (value, expr) in values.items() if code.lower() not in there
           and not (value is False and not expr and SWITCH_FOR.get(code.lower()) in there)]
    if not new:
        return text, 0
    return text[:-2] + "".join(line + "\n" for line in new) + "?\n", len(new)


def write(parts, folder, parm_line: Callable[..., str], source=None) -> int:
    """The build's pass: give each node of the design (``parts``, from
    ``design_parts.settle``) its starting values in the working folder ``folder``, and
    say how many were written. Run it after the last operator is written."""
    if parts is None or folder is None:
        return 0
    starts = load(source)
    if not starts:
        return 0
    wrote = 0
    for node in parts.design.walk():
        if node.kind == "parent" or node.is_palette or node.is_external:
            continue
        values = starts.values.get(_parts.written_token(node))
        if not values:
            continue
        path = Path(folder) / (node.path + ".parm")
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue                # the build's own check names a node that is missing
        text, added = complete(text, values, parm_line)
        if added:
            path.write_bytes(text.encode("utf-8"))
            wrote += added
    return wrote
