"""The build looks once more at the parameter lines it has written (ticket 247).

The other checks at the end of a build prove that every operator, text, row and wire of the
design is in the working folder. None asked whether a line's name is a parameter of its
operator or whether its value fits, so a value under a name that is no parameter counted as
success. This one reads the finished ``.parm`` files of the design's operators and asks of
each line, whatever step wrote it:

  1. Is the name a parameter of this operator? Three answers are a loss:
       ``fontcolor``      a row of the dialog: fontcolorr, fontcolorg and fontcolorb together
       ``expr``           the number of blocks a sequence has: none is made from it
       ``bloomstrength``  a name the *builder* made of the design's and the KB does not list
  2. Can the value belong to it? A switch is on or off, a number is a number.
  3. Does the value end where its line ends? Not a text in quotes whose last character is a
     backslash, nor one with a quote mark that ends it too early.

``findings(parts, folder)`` gives the sentences for the build's ``warnings``, the ones of
question 3 first and no more than ``MOST`` in full. Both builders ask once, after the last
line is written: what a design left out and the build set itself is looked at too.
``td_validate`` reads a design and no files, so it does not say this; its half comes with
the steps that write a value right (tickets 242 and 248 have two; 254, 261 and 275 are next).

What each does was read in TouchDesigner 2025.33550 on 24 December 2026, from files built for
it. It names a name or a word it cannot use only while it loads the file (the warning on the
operator is gone after the first cook), and says nothing of a number on a switch, a text in a
number and a sequence's number.

  * A row's name leaves its parameters as they were. Not so a row of ONE parameter (``amp``
    of a Noise POP, which is ``amp0``): that one takes the value.
  * A sequence has the blocks whose parameters have a line. A line for its number adds none:
    with ``expr`` 3, ``1+2`` or a text the parameter takes the number (3, 3, and 3 of "3
    channels"), and one block is there, cooked or not. Read on an Expression CHOP and, with
    ``merge`` 0.5, on an Object Merge SOP; of the other sequences only that TouchDesigner
    saves no such line (2,017 files of its own looked through).
  * Of the builder's names centerx, bloomstrength and const1 changed nothing. Two are former
    names: ``rz`` of a Transform TOP sets ``rotate`` (not so on a Circle, Rectangle and Mirror
    TOP), and ``radius1`` of a Circle TOP the width alone, ``radiusx``. ``rx`` and ``ry`` of a
    Transform TOP are said to be removed, in a window that waits for a click (ticket 291).
  * A switch goes on with 2 and off with -1, 0.9 and an empty text; a word ("yes", "no")
    leaves it as on a new operator.
  * A number takes the one before the first blank ("60 frames" is 60) and is 0 with any other
    text, "1,5" and "50%" too.
  * A path that ends in a backslash took in the next files of the component, up to the next
    quote mark. A text with a backslash before a quote mark ended there, an expression
    ``"clip"+str(7)`` was ``clip``, and the line after either was lost.

Question 3 is asked of every line. The other two are not asked

  * of a name the KB does not know that stands so in the design (the owner's ruling of 23
    December 2026: the KB may be the older one of the two), nor of one TouchDesigner is known
    to take (``Operator.read``)
  * of a palette component and an operator the KB does not list; of one loaded from a file but
    for the switches of the link itself (``loaded_component.LINK``), the only ones of its
    values that count; of the parameters a component declares itself; of the points and layers
    of a list operator
  * of ``{"raw": X}``, which is written unchecked as asked
  * of a list the builder cannot split, of the values left over in one, of a value another
    warning of the build shows and of a DAT's "file" that one of them says nothing reads:
    each is said once (``_is_said``)
  * without a KB

and question 2 neither of a value that runs on an expression nor of a menu: which words a
menu has is the rule of ``core/menu_values.py``. A further block of a sequence is judged as
the first, the one the KB lists. No line is read of the project component (its size is the
design's ``resolution``) and of the DATs the build docks to an operator; and nobody asks
whether a text arrives letter by letter (ticket 260).
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

from . import component_manifest as _saved
from . import custom_pars as _custom_pars
from . import design_parts as _parts
from . import item_lists as _item_lists
from . import loaded_component as _loaded
from . import menu_values as _menu
from . import param_names as _names
from . import param_values as _values
from . import repeating_blocks as _blocks

# What can be wrong with a line. The last three: its value does not end where the line ends,
# because it ends in a backslash, holds one before a quote mark, or begins with a quote mark.
ROW, COUNTER, UNKNOWN, SWITCH, NUMBER = "row", "counter", "unknown", "switch", "number"
NO_END = SLASH, SLASH_INSIDE, QUOTE = "slash", "slash inside", "quote"
MOST = 12           # sentences of one build; the lines beyond them are counted


# --------------------------------------------------------------------------------------
# Reading a .parm file as TouchDesigner does
# --------------------------------------------------------------------------------------
# Not ``component_manifest.parm_quoted_fields``, which splits one line of a saved component:
# a text in quotes may run over several lines, and here the question is whether it ends.

class Line(NamedTuple):
    """One parameter of a ``.parm`` file. ``value`` is its constant and ``expression`` the
    text it runs on (None for a constant), both without the file's quotes. ``ends`` is False
    when a text in quotes does not end where its line does; ``value`` is then that text as
    the builder wrote it, quotes included."""
    name: str
    mode: int
    value: str
    expression: Optional[str] = None
    ends: bool = True


# TouchDesigner puts a mark (EF BB BF) before each text with a letter outside ASCII, outside
# its quotes, and a backslash before each quote and each backslash of a text (read from a
# component it saved, ticket 260). So a text in quotes ends at the next quote mark with an
# even number of backslashes before it, whoever wrote the file.
_BLANKS, _WORD, _MARK = re.compile(r"[^\S\n]*"), re.compile(r"\S*"), "\ufeff"
_ESCAPED = re.compile(r'\\(["\\])')
_END_OF_TEXT = re.compile(r'(?<!\\)(?:\\\\)*"')
_MODE = re.compile(r"[0-9]{1,11}")
# What can stand behind a line: the next one (a name, the number of its mode and a value; the
# name is whatever the design gives, an empty one too), the mark "?", the end of the file.
_BEGINS = re.compile(r'(?:\?|([^\s"]*) [0-9]{1,11} .*)(?:\n|\Z)|\Z')


class _Field(NamedTuple):
    text: str                       # without its quotes
    begin: int                      # its place; at a quote mark or TouchDesigner's own mark
    in_quotes: bool                 #   when it stands in quotes


def _fields(text: str, at: int) -> Tuple[List[_Field], int, bool]:
    """The fields of the line that begins at ``at``, the place after it, and True; False when
    a text in quotes does not end at a blank or a line end: it is the last field then."""
    out: List[_Field] = []
    while True:
        at = _BLANKS.match(text, at).end()
        if at >= len(text) or text[at] == "\n":
            return out, at + 1, True
        begin = at
        if text[at] == _MARK:
            at += 1
        if text.startswith('"', at):
            closing = _END_OF_TEXT.search(text, at + 1)
            stop = closing.end() if closing else len(text)
            out.append(_Field(text[at + 1:stop - 1], begin, True))
            if closing is None or text[stop:stop + 1].strip():
                return out, stop, False
        else:                                       # quotes further on belong to the word
            stop = _WORD.match(text, at).end()
            out.append(_Field(text[at:stop], begin, False))
        at = stop


def _places(fields: List[_Field]) -> int:
    """How many fields the line of a parameter has that begins like this: a name, a mode, a
    constant, and the texts the mode says are saved with it. 0 when it is no such line."""
    if len(fields) < 3 or not _MODE.fullmatch(fields[1].text):
        return 0
    mode = int(fields[1].text)
    return 3 + sum(1 for bit in _saved._PARM_TEXT_BITS if mode & bit)


def read(text: str, known: Optional[Callable[[str], bool]] = None) -> List[Line]:
    """The parameters of a ``.parm`` file, in its order. One whose value does not end takes
    in what follows, up to the next line that begins with a name ``known`` says yes to
    (without it, any name): a line of its own text is no parameter."""
    lines, at = [], 0
    while at < len(text):
        fields, after, whole = _fields(text, at)
        if whole and [field.text for field in fields] in ([], ["?"]):
            at = after
        elif whole and len(fields) == _places(fields) and _BEGINS.match(text, after):
            name, mode, *values = (_ESCAPED.sub(r"\1", field.text) for field in fields)
            lines.append(Line(name, int(mode), *values[:2]))
            at = after
        else:
            line = text[at:_where_it_was_meant_to_end(text, at, known)]
            at += len(line) + 1
            fields, _after, _whole = _fields(line, 0)
            at_fault = [field for field in fields[2:_places(fields)] if field.in_quotes]
            if at_fault:                            # else it is no parameter's line
                lines.append(Line(fields[0].text, int(fields[1].text),
                                  line[at_fault[-1].begin:], None, False))
    return lines


def _where_it_was_meant_to_end(text: str, at: int, known) -> int:
    stop = text.find("\n", at)
    while stop >= 0:
        begins = _BEGINS.match(text, stop + 1)
        if begins and (begins[1] is None or known is None or known(begins[1])):
            return stop
        stop = text.find("\n", stop + 1)
    return len(text)


def _why_it_does_not_end(value: str) -> str:
    """``value``: the text as the file has it, its first quote mark included."""
    closing = _END_OF_TEXT.search(value, value.index('"') + 1)
    if closing is None:
        return SLASH if value.endswith('\\"') else QUOTE
    return SLASH_INSIDE if closing.group() != '"' else QUOTE


# --------------------------------------------------------------------------------------
# What the KB lists for an operator
# --------------------------------------------------------------------------------------

class Operator:
    """The parameters the KB lists for one operator (``param_names.records_of``).

    ``types``    {parameter: its type in the KB}, with the rows of one parameter: such a
                 row's name is another name of it
    ``rows``     {the name of a row of the dialog: the parameters in it, two or more}
    ``blocks``   {the parameter that counts the blocks of a sequence: the fields of the first}
    ``read``     names TouchDesigner reads though no parameter of the KB has them"""

    # Where TouchDesigner 2025.33550 differs from KB 0.2.2, beside what ``param_names`` holds:
    # ``rz`` is a former name of ``rotate``, and a menu is a number in the KB.
    _READ = {"TOP:transform": ("rz",)}
    _TYPES = {"CHOP:blobtrack": {"searchmode": "menu"}}

    def __init__(self, listed: list, token: str):
        self.types: Dict[str, str] = {}
        self.rows: Dict[str, tuple] = {}
        self._dialog: List[Tuple[str, str, tuple]] = []     # (name, label, its parameters)
        self.read = {name for table in (_names.TAKEN_BUT_NOT_LISTED, self._READ)
                     for name in table.get(token, ())}
        self._found: Dict[str, tuple] = {}      # {name: the answer of ``find``}
        for code, p in listed:
            self.read.update(p.get("former_names") or ())
            if p.get("tuple_group") and p.get("tuple_components"):
                self.rows[code] = tuple(p["tuple_components"])
            else:
                self.types.setdefault(code, str(p.get("type") or ""))
        in_rows = {name for row in self.rows.values() for name in row}
        for code, p in listed:
            if code not in in_rows:             # a row, or a parameter that stands in none
                self._dialog.append((code, str(p.get("display_name") or ""),
                                     self.rows.get(code, (code,))))
        self.types.update(self._TYPES.get(token, {}))
        blocks = _blocks.sequences(listed)
        self.blocks = {counter: tuple(field for field in fields if field in self.types)
                       for counter, fields in blocks.items() if counter in self.types}
        in_blocks = {name for counter in blocks for name in (counter, *blocks[counter])}
        self._repeating = [(code, p) for code, p in listed if code in in_blocks]
        for code in [code for code, row in self.rows.items() if len(row) == 1]:
            [parameter] = self.rows.pop(code)
            self.types.setdefault(code, self.types.get(parameter, ""))

    def find(self, name: str) -> Tuple[Optional[str], Optional[_blocks.Block]]:
        """(the parameter or row of the KB that ``name`` is, None), or for one of a further
        block of a sequence (the same in its first block, its block)."""
        if name in self.types or name in self.rows:
            return name, None
        if name not in self._found:
            block = _blocks.block_of(self._repeating, name)
            known = block is not None and (block.first in self.types or block.first in self.rows)
            self._found[name] = (block.first, block) if known else (None, None)
        return self._found[name]

    def knows(self, name: str) -> bool:
        return self.find(name)[0] is not None or name in self.read

    def row(self, name: str) -> tuple:
        """The parameters the row ``name`` stands for, in the block it names; () for a
        name that is no row."""
        code, block = self.find(name)
        names = self.rows.get(code, ())
        return names if block is None else tuple(map(block.rename, names))

    def like(self, name: str, several: bool) -> tuple:
        """The parameters somebody can mean who gives a value, or ``several`` in a list, to
        ``name``: those of this name, else of this label, else all with the word in the label
        ("Font Color" and "Background Color" for ``color``) or in the name, else one spelled
        nearly so. () when there is none: a name that is only a little alike leads astray."""
        word = _names._one_word(name)
        its_own = self.row(word) or self.blocks.get(word) or tuple({word} & self.types.keys())
        if its_own:
            return its_own
        near = difflib.get_close_matches(word, [code for code, *_ in self._dialog], 1, 0.85)
        found = ([names for _code, label, names in self._dialog
                  if _names._one_word(label) == word]
                 or [names for code, label, names in self._dialog
                     if (len(names) > 1) == several and (
                         word in label.lower().split() or len(word) > 5 and word in code)]
                 or [names for code, _label, names in self._dialog if code in near])
        return tuple(dict.fromkeys(one for names in found for one in names))


# {build token: (its records in the KB, the operator read from them)}, for those asked so far
_made: Dict[str, Tuple[list, Operator]] = {}


def operator(token: str) -> Optional[Operator]:
    """What the KB in use lists for the operator of build token ``token`` ("TOP:text"). None
    for one it does not list, and without a KB to ask."""
    try:
        records = _names.records_of(token)
    except (OSError, ValueError):
        return None
    if not records:
        return None
    kept = _made.get(token)
    if kept is None or kept[0] is not records:          # another KB
        kept = _made[token] = (records, Operator(records, token))
    return kept[1]


# --------------------------------------------------------------------------------------
# Judging one line
# --------------------------------------------------------------------------------------

_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_ON_OR_OFF = frozenset(("on", "off", "true", "false"))


def _number(text) -> Optional[float]:
    """The number ``text`` is, or None."""
    text = str(text).strip()
    return float(text) if _NUMBER.fullmatch(text) else None


def judge(op: Operator, line: Line, lines=()) -> Optional[str]:
    """What is wrong with the name or the value of ``line`` on the operator ``op``, or None.
    ``lines`` are all of its file, which say how many blocks a sequence has. It knows no
    design: a name the KB does not list is ``UNKNOWN``, whoever gave it."""
    code, _block = op.find(line.name)
    if code is None:
        return None if line.name in op.read else UNKNOWN
    if code in op.rows:
        return ROW
    number = _number(line.value)
    if code in op.blocks:
        there = 1 + max((block.number for _first, block in (op.find(one.name) for one in lines)
                         if block is not None and block.sequence == code), default=0)
        said = line.expression is None and number is not None and number.is_integer()
        return None if said and number <= there else COUNTER
    if line.expression is not None:
        return None
    kind = op.types[code]
    if kind == "toggle" and line.value.lower() not in _ON_OR_OFF and number not in (0, 1):
        return SWITCH
    if kind in ("float", "int") and number is None:
        return NUMBER
    return None


def instead(op: Operator, kind: str, written: str, given=None, several=False) -> tuple:
    """The names to use in place of ``written``, which the design gave as ``given`` with one
    value or ``several``: the parameters of a row, the fields of a sequence's first block,
    and for a name nobody knows the ones like it."""
    if kind == ROW:
        return op.row(written)
    if kind == COUNTER:
        return op.blocks[op.find(written)[0]]
    if kind != UNKNOWN:
        return ()
    return given is not None and op.like(given, several) or op.like(written, several)


# --------------------------------------------------------------------------------------
# The whole build
# --------------------------------------------------------------------------------------

class _Fault(NamedTuple):
    """What is wrong with one parameter, as ``_sentence`` says it of an operator."""
    kind: str
    token: str                  # of the operator, "TOP:text"
    given: Optional[str]        # the name the design gives it; None: the build set it itself
    written: Tuple[str, ...]    # the names its value was written under
    value: str
    use: Tuple[str, ...]        # the names to use

    @property
    def name(self) -> str:
        return self.written[0] if self.given is None else self.given


class _From(NamedTuple):
    """Where a line comes from."""
    entry: _menu.Entry
    value: object               # what the design gives for it: one value of a list it split
    names: Tuple[str, ...]      # the names the parts of such a list are written under, else ()


def findings(parts, folder, *, said_already=(), resolve=None) -> List[str]:
    """One sentence for each parameter line in the working folder ``folder`` that
    TouchDesigner cannot use, for the nodes of ``parts`` (``design_parts.settle``). The same
    fault on several operators is one sentence. ``said_already`` are the warnings the build
    has so far; ``resolve`` stands in for ``param_names.resolve_param_name`` (the builder
    hands over its own)."""
    if parts is None or folder is None:
        return []
    said: Dict[_Fault, list] = {}       # {what a sentence says: the operators it is about}
    for node in parts.design.walk():
        if node.kind == "parent":
            continue
        try:
            text = (Path(folder) / (node.path + ".parm")).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue                    # the build's own check names a node that is missing
        if not text.strip("?\n"):
            continue
        for fault in _of_one(node, parts, text, said_already, resolve):
            said.setdefault(fault, []).append(node.rel_path)
    # A value that does not end takes other parameters and operators with it: first.
    ordered = sorted(said.items(), key=lambda item: item[0].kind not in NO_END)
    sentences = [_sentence(fault, names) for fault, names in ordered]
    if len(sentences) > MOST + 1:       # one more is said as soon as it is counted
        rest = [f"{name}.{fault.name}" for fault, names in ordered[MOST:] for name in names]
        sentences[MOST:] = [f"{len(rest)} more parameters have a line like these: "
                            f"{_listed(rest, 8)}."]
    return sentences


def _of_one(node, parts, text: str, said_already, resolve) -> List[_Fault]:
    """What is wrong in the ``.parm`` file ``text`` of one node."""
    token = _parts.written_token(node)
    # A palette component, and one loaded from a file, brings parameters of its own. The
    # switches of the link are read before the file is, so those are looked at.
    op = None if node.is_palette else operator(token)
    own = _custom_pars.declared_names(node.raw)
    asked = node.params_or_none() or {}
    own_words = {str(name).lower() for name in asked}
    lines_of: dict = {}                 # {name written: where it comes from}, once asked for

    def comes_from(name: str) -> Optional[_From]:
        if not lines_of:
            lines_of.update(_by_name(node, parts, token, resolve))
            lines_of.setdefault("", None)       # asked, also when there is none
        return lines_of.get(name)

    def known(name: str) -> bool:       # asked only behind a value that does not end
        listed = op or operator(token)
        return (listed is None or listed.knows(name) or name in own
                or comes_from(name) is not None)

    faults: Dict[tuple, _Fault] = {}
    lines = read(text, known)
    for line in lines:
        kind = None if line.ends else _why_it_does_not_end(line.value)
        if kind is None and op is not None and line.name not in own and \
                not _item_lists.is_item(token, line.name) and \
                (not node.is_external or line.name in _loaded.LINK):
            kind = judge(op, line, lines)
        if kind is None or kind == UNKNOWN and line.name.lower() in own_words:
            continue
        origin = comes_from(line.name)
        given = str(origin.entry.given) if origin else None
        if kind not in NO_END and (_is_raw(origin)
                                   or _is_said(node, line, origin, kind, said_already)):
            continue
        use = instead(op, kind, line.name, given, bool(origin and origin.names)) if op else ()
        if kind == UNKNOWN and origin is None and own_words.intersection(use):
            continue                    # the design gives the right one itself
        # said once: the names of one list, and those one value was written to
        one = (kind, given if given and (kind == UNKNOWN or origin.entry.kind == _menu.PARTS)
               else line.name)
        if one in faults:
            faults[one] = faults[one]._replace(written=(*faults[one].written, line.name))
            continue
        faults[one] = _Fault(kind, token, given, (line.name,),
                             "" if kind in (ROW, UNKNOWN) else _in_words(line, origin), use)
    return list(faults.values())


def _by_name(node, parts, token: str, resolve) -> Dict[str, _From]:
    """{name written: where it comes from}, for the parameters the design gives the node. A
    name that is not in it is one the build set itself."""
    found: Dict[str, _From] = {}
    op_type = _menu.design_type(node)
    asked = node.params_or_none() or {}
    if not isinstance(op_type, str):
        return found
    try:
        for entry in _menu.entries(_parts.writer_params(node, parts), token, op_type,
                                   node.name, resolve=resolve, strict=False):
            if entry.given not in asked:
                continue
            names = tuple(entry.names)
            if entry.kind == _menu.INDEXED:
                names = tuple(f"{names[0]}{i + 1}" for i in range(len(entry.value)))
            if entry.kind == _menu.PARTS:       # one value for each of them
                found.update((name, _From(entry, entry.value, ())) for name in names)
            elif entry.kind != _menu.NO_PLACE:  # that one is written nowhere
                found.update((name, _From(entry, value, names))
                             for name, value in zip(names, entry.value if names else ()))
            if entry.written:                   # a row's own name too, beside its parts
                found[entry.written] = _From(entry, entry.value, ())
    except OSError:                     # no KB to ask
        pass
    return found


def _is_raw(origin: Optional[_From]) -> bool:
    """The value is written unchecked, as the design asks: {"raw": X}."""
    return origin is not None and (origin.entry.kind == _menu.RAW or origin.entry.raw
                                   or _values.is_raw(origin.value))


def _is_said(node, line: Line, origin: Optional[_From], kind: str, said_already) -> bool:
    """A warning of the build, under the operator's name or its place, has told it already.
    Of a list, one that names it: it could not be split and is one line; or it has more
    values than the operator has fields (``menu_values.left_over``), which says all there is
    to say of the names nobody knows and nothing of the other ones. Of one value, one that
    names the parameter and shows the value. Of a line that comes from no parameter of the
    design, one that says there is no such parameter (a DAT's "file", ticket 237)."""
    given = origin.entry.given if origin else None
    if origin is None:
        names, shown = (f'has no parameter "{line.name}"',), ""
    elif isinstance(origin.entry.value if kind == UNKNOWN else origin.value, (list, tuple)):
        names, shown = (f"'{given}'", f'"{given}"'), ""
    else:
        names = (f"'{line.name if origin.names else given}'",)
        shown = json.dumps(origin.value, ensure_ascii=False, default=str)[:40]
    return any(w.startswith((f"'{node.name}'", f"'{node.rel_path}'")) and shown in w
               and any(name in w for name in names) for w in said_already)


def _in_words(line: Line, origin: Optional[_From]) -> str:
    """The value as the design gives it, where it gives one, else as the file has it."""
    value = line.expression if line.expression is not None else line.value
    if origin is not None and isinstance(origin.value, bool):
        return str(origin.value).lower()                # "true", not "on"
    if not line.ends and origin is not None:
        return str(origin.entry.expression or origin.value)
    return value


def _listed(names, most: int = 6) -> str:
    """"a", "a and b", "a, b and c", "a, b and 4 more"."""
    names = list(names)
    if len(names) > most:
        names = names[:most] + [f"{len(names) - most} more"]
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def _what_a_switch_does(value: str) -> str:
    """... in TouchDesigner with a text that is neither on nor off; "" where nobody read it."""
    if not value or _number(value) is not None:
        return ": TouchDesigner switches it " + (
            "off" if _loaded.reads_as_off(value) else "on")
    return ": TouchDesigner leaves it as on a new operator" if value.isalpha() else ""


def _sentence(fault: _Fault, nodes: list) -> str:
    kind, token, given, written, value, use = fault
    where = f"{_listed(map(repr, nodes), 5)} ({token})"
    asked, names = fault.name, _listed(map(repr, written))
    name = f"'{asked}'" if (asked,) == written else f"'{asked}' (written as {names})"
    shown = re.sub(r"\s*\n\s*", " ", value)
    shown = shown if len(shown) <= 60 else shown[:28] + "..." + shown[-29:]
    if kind == ROW:
        return (f"{where}: {name} stands for {_listed(use)} together and is no parameter: "
                f"TouchDesigner does not use the value. Give each of them its own value.")
    if kind == COUNTER:
        return (f"{where}: {name} is the number of blocks of a sequence, and TouchDesigner "
                f"makes no block from it when it loads a file: '{shown}' adds none (read on an "
                f"Expression CHOP and an Object Merge SOP). A block is there once one of its "
                f"own parameters has a value; block 0 has {_listed(use)}.")
    if kind == UNKNOWN:
        wrote = names if given is None else f"'{asked}' as {names}"
        what = "a parameter" if len(written) == 1 else "parameters"
        lists = f"It lists {_listed(use)}" if use else "get_operator_info names its parameters"
        return (f"{where}: the build wrote {wrote}, {what} the knowledge base does not list "
                f"for this operator: TouchDesigner may not use the value. {lists}.")
    if kind == SWITCH:
        return (f"{where}: {name} is a switch, and '{shown}' is neither on nor off"
                f"{_what_a_switch_does(value)}. Write true or false.")
    if kind == NUMBER:
        first = value.split(None, 1)[0] if value.strip() else ""
        return (f"{where}: {name} is a number, and '{shown}' is none: TouchDesigner reads "
                f"{first if _number(first) is not None else 0}. Write a number, or "
                f"{{\"expr\": \"...\"}} for Python.")
    if kind == SLASH:
        return (f"{where}: the value of {name} ends in a backslash: '{shown}'. TouchDesigner "
                f"takes the quote mark behind it for a part of the text and reads on into the "
                f"lines and files after it. Write forward slashes, or leave the last one out.")
    if kind == SLASH_INSIDE:
        return (f"{where}: the value of {name} has a backslash before a quote mark: "
                f"'{shown}'. TouchDesigner ends the text there and loses the rest of it and "
                f"the line after it. Write forward slashes, or leave that backslash out.")
    return (f"{where}: the value of {name} begins with a quote mark: '{shown}'. TouchDesigner "
            f"ends the text at the next one, wherever that is, and loses what follows. Write "
            f"single quotes.")
