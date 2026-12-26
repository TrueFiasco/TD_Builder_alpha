"""Names that stand for several parameters, and where a value given under one goes.

The knowledge base lists three kinds of names in one table of an operator:

  a parameter   ``radx`` of the Sphere SOP: a file line under it sets it
  a group       ``rad``: one row of TouchDesigner's dialog that stands for several
                parameters (``tuple_group``, its parts in ``tuple_components``)
  a counter     ``expr`` of the Expression CHOP: the number of blocks of a sequence, whose
                fields are ``expr0expr``, ``expr1expr`` and so on
                (``core/repeating_blocks.py``)

A line under a group's name sets nothing when TouchDesigner loads the file, and a text or
an expression is no number of blocks: such a value was lost while both tools said SUCCESS
(ticket 248). This module says where it goes instead. The parameter walk both builders and
td_validate share (``core/menu_values.py``) asks it for every name it writes:

  ``place(token, name, value, expression)``
      None: written under ``name``, as before. Else a ``Place``: ``PARTS`` (written to each
      of ``names``) or ``NO_PLACE`` (left out; both tools name ``names`` in ``sentence``)
  ``block_zero(token, name)``
      ``vec0name`` for ``vec1name``: the name of block 0 for a name of block N, which is a
      parameter where block 0 has it (td_validate's check of names asks it)
  ``fields(token, name)``
      what a LIST given under ``name`` is split into (ticket 254): a ``Fields`` of a group,
      a counter or a parameter of one field, or None where the KB has no record of the name
      (``menu_values.split_list`` reads it)

The rules, all read from the operator's own records in the KB:

  a group      one value goes to every part where one value has one meaning (a scale, a
               size or a radius whose parts the KB starts at one default, a group of one
               part) and to the first part of the value of a uniform or an attribute, whose
               type says how many parts count (a float uniform reads ``vec0valuex`` alone).
               Anywhere else (``t``, ``color``, ``fromrange``, the radius of a torus, whose
               ``radx`` is the torus's at 1 and ``rady`` its inner ring's at 0.5) one value
               has no one meaning: it is left out. One value for a TOP's ``resolution`` never
               gets here: both tools refuse it first (``menu_values.size_in_one``, ticket
               290), but for ``{"raw": X}``.
  a counter    a whole number is the number of blocks and is written as given. Any other
               value goes to the one field of a block that has one (``expr0expr``,
               ``merge0sop``), else it is left out.
  a parameter  of the same name wins: ``scale`` of a Geometry COMP is one.
  a turn       on an operator with one angle (``core/one_plane.py``, ticket 291): ``rz`` is
               that angle, ``rx`` and ``ry`` are left out. The one rule that also holds for
               a list, and for a Transform TOP without a knowledge base.

A list is no value of this rule: ``menu_values.split_list`` splits it by ``fields`` (ticket
254), but for a list under a counter that is no list of blocks, which is left out here. Nor is
an item of a list operator (``pt0pos`` of a Line POP), which ``core/item_lists.py`` judges.
Without a knowledge base to ask nothing is placed.

``fields`` finds the name as the design gives it, in any letter case, then as the name of
block N (``vec1value``), then as a label in one word (``pivot`` is the Geometry COMP's ``p``).
Of several groups under one label it takes the first in the dialog's order: ``p`` before
``pp``, the pivot of the pre-transform.
"""
from __future__ import annotations

import json
from typing import NamedTuple, Optional

from . import item_lists as _items
from . import one_plane as _one_plane
from . import param_names as _names
from . import repeating_blocks as _blocks

PARTS = "parts"           # written to each of the names
NO_PLACE = "no_place"     # left out: both tools name the names

GROUP = "group"           # ``fields``: a group, its parts
COUNTER = "counter"       # the number of blocks of a sequence, the names of block 0
ONE = "one"               # a parameter of one field

# The labels of the groups whose one value means the same for every part, where the KB starts
# the parts at one default: parts that start apart are different things (a torus and its ring).
EVERY_PART = frozenset(("scale", "size", "radius"))
# The labels of the groups that hold the value of a uniform or an attribute: the first part
# is the value of a one-part type.
FIRST_PART = frozenset(("value", "default value", "start value", "end value"))


class Place(NamedTuple):
    """Where a value given under a group's or a counter's name goes.

    ``kind``    ``PARTS`` or ``NO_PLACE``
    ``names``   ``PARTS``: the parameters it is written to; ``NO_PLACE``: the parts of the
                group, or the fields of the counter's block 0, to give values instead
    ``group``   True for a group, False for a counter
    ``label``   the group's or the sequence's label in the KB
    ``axis``    for a turn on an operator with one angle: the axis the name turns round. Its
                ``label`` is then the operator's token
    """
    kind: str
    names: tuple
    group: bool
    label: str
    axis: str = ""


class Fields(NamedTuple):
    """What a list given under a name is split into (``fields``).

    ``kind``    ``GROUP``, ``COUNTER`` or ``ONE``
    ``code``    the name the KB lists: the group's (``p`` for ``pivot``), the sequence's,
                the parameter's; for block N its own name (``vec1value``)
    ``names``   ``GROUP``: its parts in the dialog's order; ``COUNTER``: the names of block 0,
                its fields and groups (``vec0name``, ``vec0value``, ``vec0valuex`` ...);
                ``ONE``: the parameter alone
    """
    kind: str
    code: str
    names: tuple


_index: dict = {}         # {token: (records, real codes, groups, counters)}
_zeros: dict = {}         # {(token, name): block_zero's answer}
_index_from = None        # the KB they were read from


def _of(td_type: str) -> Optional[tuple]:
    """(the records, the codes that are parameters, {group: (label, parts, whether the KB
    starts every part at one default)}, {counter: (label, the fields of block 0)}) of the
    operator with build token ``td_type``. None without a KB to ask."""
    global _index, _zeros, _index_from
    try:
        kb = _names.load_kb()
        records = _names.records_of(td_type)
    except (OSError, ValueError):
        return None
    if _index_from is not kb:
        _index, _zeros, _index_from = {}, {}, kb
    if td_type not in _index:
        real = {code for code, r in records if not r.get("tuple_group")}
        start = {code: json.dumps(r.get("default"), sort_keys=True, default=str)
                 for code, r in reversed(records) if code in real}
        groups: dict = {}
        for code, r in records:
            parts = tuple(r.get("tuple_components") or ())
            if r.get("tuple_group") and parts and code not in real:
                alike = len({start.get(part) for part in parts}) == 1
                groups.setdefault(code, (str(r.get("display_name") or ""), parts, alike))
        labels = {code: str(r.get("display_name") or "") for code, r in reversed(records)}
        counters = {head: (labels.get(head, ""),
                           tuple(c for c in dict.fromkeys(block) if c not in groups))
                    for head, block in _blocks.sequences(records).items() if head in real}
        _index[td_type] = (records, real, groups, counters)
    return _index[td_type]


def block_zero(td_type: str, name) -> Optional[str]:
    """The name of block 0 for ``name`` of a later block of a sequence of the operator
    ``td_type`` (``vec1name`` -> ``vec0name``), when block 0 has that field. None for any
    other name, block 0's own, and without a KB. A block number too high is not noticed."""
    found = _of(td_type)
    if found is None or not isinstance(name, str):
        return None
    if (td_type, name) not in _zeros:
        records, real, groups, _counters = found
        block = _blocks.block_of(records, name)
        known = block is not None and block.number and (block.first in real
                                                        or block.first in groups)
        _zeros[(td_type, name)] = block.first if known else None
    return _zeros[(td_type, name)]


def _says_one(records, code: str) -> bool:
    """The KB says ``code`` is a parameter of one field: its record has a type. 185 records
    of KB 0.2.2 have none (the SVG TOP's, the Scan CHOP's): there it does not say, and
    the table splits as before (ticket 242 keeps quiet there too)."""
    return any(c == code and not r.get("tuple_group") and r.get("type") for c, r in records)


def _of_code(found: tuple, code: str) -> Optional[Fields]:
    records, real, groups, counters = found
    if code in counters:
        return Fields(COUNTER, code, tuple(_blocks.sequences(records)[code]))
    if code in groups:
        return Fields(GROUP, code, groups[code][1])
    return Fields(ONE, code, (code,)) if code in real and _says_one(records, code) else None


def fields(td_type: str, name) -> Optional[Fields]:
    """What a list given under ``name`` on the operator with build token ``td_type`` is split
    into, as the KB lists the operator (the order of the search is in this module's text).
    None for an item of a list operator, a name of two parameters that differ by case only,
    a label of several parameters and no group, and without a KB."""
    if not isinstance(name, str) or _items.is_item(td_type, name):
        return None
    found = _of(td_type)
    if found is None:
        return None
    records, real, groups, _counters = found
    try:
        codes = _names.codes_of(td_type).get(name.lower(), ())
        labelled = _names.labels_of(td_type).get(_names._one_word(name), ())
    except (OSError, ValueError):
        return None
    if codes:
        return _of_code(found, name if name in codes else codes[0]) if (
            name in codes or len(codes) == 1) else None
    zero = block_zero(td_type, name)
    if zero is not None:
        block = _blocks.block_of(records, name)
        if zero in groups:
            return Fields(GROUP, name, tuple(block.rename(part) for part in groups[zero][1]))
        return Fields(ONE, name, (name,)) if _says_one(records, zero) else None
    among = [code for code in labelled if code in groups and len(groups[code][1]) > 1]
    if among:
        return _of_code(found, among[0])
    # a word or a label leads a list where it leads one value (tickets 261 and 273)
    code = _names.lead(td_type, name, first=False).code
    return fields(td_type, code) if code and code != name else None


def _whole(value) -> bool:
    """A number of blocks: a whole number, also as a text of digits."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return value.is_integer()
    return isinstance(value, str) and value.strip().isdigit()


def place(td_type: str, name, value, expression: Optional[str] = None) -> Optional[Place]:
    """Where ``value`` (with ``expression``, the one it runs on, or None) goes when a design
    gives it under ``name`` on the operator with build token ``td_type``: None when it is
    written under ``name`` as it is, else a ``Place`` (the rules are this module's)."""
    axis = _one_plane.axis(td_type, name)
    if axis and not (axis == "z" and isinstance(value, (list, tuple, dict))):
        return Place(PARTS if axis == "z" else NO_PLACE, (_one_plane.code_of(td_type),),
                     False, td_type, axis)
    if not isinstance(name, str) or isinstance(value, dict) or _items.is_item(td_type, name):
        return None
    found = _of(td_type)
    if found is None:
        return None
    _records, real, groups, counters = found
    if name in counters:
        label, fields = counters[name]
        if isinstance(value, (list, tuple)):        # no list of blocks (menu_values.split_list)
            return Place(NO_PLACE, fields, False, label)
        if expression is None and _whole(value):
            return None
        return Place(PARTS if len(fields) == 1 else NO_PLACE, fields, False, label)
    if isinstance(value, (list, tuple)) or name in real:
        return None
    group = groups.get(name)
    zero = None if group else block_zero(td_type, name)
    if zero in groups:          # a group of block N: the parts of block 0, numbered N
        block = _blocks.block_of(_records, name)
        label, parts, alike = groups[zero]
        group = (label, tuple(block.rename(part) for part in parts), alike)
    if group is None:
        return None
    label, parts, alike = group
    if len(parts) == 1 or (alike and label.lower() in EVERY_PART):
        return Place(PARTS, parts, True, label)
    if label.lower() in FIRST_PART:
        return Place(PARTS, parts[:1], True, label)
    return Place(NO_PLACE, parts, True, label)


def _listed(names, most: int = 8) -> str:
    """"a, b and c"; past ``most`` names "and N more"."""
    names = list(names)
    if len(names) > most:
        return f"{', '.join(names[:most])} and {len(names) - most} more"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _blocks_said(name, fields) -> str:
    """What the blocks of a sequence are called: block 0 has const0name and const0value;
    block 1 is const1name and so on."""
    later = fields[0].replace(f"{name}0", f"{name}1", 1) if fields else ""
    return f"block 0 has {_listed(fields)}" + (f"; block 1 is {later} and so on." if later else ".")


def blocks_of_counter(td_type: str, name) -> Optional[str]:
    """What the blocks of a sequence are called, as the end of a sentence, when ``name`` is
    the counter of one on the operator ``td_type``; else None."""
    where = place(td_type, name, "")
    return None if where is None or where.group else _blocks_said(name, where.names)


def _shown(value, expression) -> str:
    """The value as a sentence names it."""
    if expression:
        return f"the expression {json.dumps(str(expression), ensure_ascii=False)}"
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 60 else text[:57] + "..."


def sentence(owner, given, written, value, expression, where: Place) -> str:
    """The warning both tools give for a value ``where`` leaves out (``NO_PLACE``): ``owner``
    is the operator's place below the root (``c/n1``), ``given`` the name the design gives,
    ``written`` the name it stands for (another one when the design gives a label)."""
    named = f'"{given}"' if str(given) == str(written) else f'"{given}" ({written})'
    shown = _shown(value, expression)
    if where.axis:
        return f"'{owner}': {_one_plane.name_sentence(where.label, named, where.axis, shown)}"
    if where.group:
        return (f"'{owner}': {named} stands for {_listed(where.names)} together, and one "
                f"value has no one meaning for all of them, so {shown} was left out. Give "
                f"each of them its own value.")
    sequence = f" ({where.label})" if where.label else ""
    each = ", ".join(f'"{n[len(written) + 1:]}": ...' for n in where.names[:3]
                     if n.startswith(f"{written}0"))
    blocks = (f"Give a list of blocks, one object for each, as in [{{{each}}}], or give "
              if isinstance(value, (list, tuple)) and each else "Give ")
    return (f"'{owner}': {named} is the number of blocks of a sequence{sequence}, and "
            f"{shown} is no whole number, so it was left out. {blocks}the field meant its "
            f"own value: {_blocks_said(written, where.names)}")
