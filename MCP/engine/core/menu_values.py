"""Which values of a design reach the builder's menu step.

The builder writes most parameters one way: it reads the value, finds the name the
parameter is written under and sends the value through its menu step (which writes the
menu's own word, ``sin``, for the label ``Sine``). Some never get there: a ``resolution`` given as a list, a vector (``t: [1, 2, 3]``), a numbered list
(``fromrange: [0, 1]``) and a name that is no parameter name at all leave before it.

A check of a design's menu values must judge a value if and only if the build writes it
as one. So the walk is here once (ticket 104), moved as it is out of the builder's
``_param_lines``, which now consumes it:

  ``entries(parameters, token, type, owner)``
      one ``Entry`` for each parameter, in the order written, saying which way it goes
  ``menu_step(node, parts)``
      for a node of a design: every (name as given, name as written, value) that reaches
      the menu step. The parameters are the ones the writer gets
      (``design_parts.writer_params``).
  ``left_out_sentence(owner, token, entry)`` and ``stands_for_several(parts)``
      the warning for a value given under a name that stands for several parameters and
      left out (``core/param_groups.py``, ticket 248): the build says it as it walks the
      parameters, td_validate for every node beforehand, in the same words
  ``split_list(name, value, token)``
      where a list goes (ticket 254), as the KB lists the operator: a group's list to its
      parts (``"lag": [0.05, 0.6]`` is ``lag1``, ``lag2``), also under its label
      (``"pivot"`` is ``p`` of a Geometry COMP), a colour's fourth value to the alpha the
      operator has (``fontalpha``); a list of blocks under the name of a sequence to the
      fields of each block (``"const": [{"name": "speed", "value": 0.5}]`` is
      ``const0name``, ``const0value``); a list for a parameter of one field to it, the
      first value (the rest is named by ``left_over``). The table below is for a name the
      operator has no record of, and for every name without a KB.

  ``design_findings(parts)``
      the judgement of every value ``menu_step`` yields (tickets 106 and 107), by the rule
      in ``core/menu_rule.py`` and the lists in ``core/menu_index.py``: td_validate reports
      it (stage 2.6), and both builders ask it before they write a file, refuse the design
      on a value the rule refuses, and write the word of each repair. The writer takes its
      verdict from that one pass (``Judged.verdict``); there is no second judgement.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator, List, NamedTuple, Optional

from . import custom_pars as _custom_pars
from . import design_parts as _parts
from . import item_lists as _item_lists
from . import loaded_component as _loaded
from . import menu_index as _menu_index
from . import menu_rule as _rule
from . import one_plane as _one_plane
from . import op_paths as _op_paths
from . import param_groups as _groups
from . import param_names as _names
from . import param_values as _values
from . import parm_text as _parm_text

# The ways a parameter goes (``Entry.kind``).
STEP = "step"                # through the name step, then the menu step
RAW = "raw"                  # {"raw": X}: through the name step, then written as it is
RESOLUTION = "resolution"    # ``resolution: [w, h]`` -> resolutionw, resolutionh
VECTOR = "vector"            # ``t: [1, 2, 3]`` -> tx, ty, tz
INDEXED = "indexed"          # ``fromrange: [0, 1]`` -> fromrange1, fromrange2
NO_LABEL = "no_label"        # a name with a space that is no label: left out, with a warning
TWICE = "twice"              # given again further on: left out (``given_twice`` names it)
# A name that stands for several parameters (core/param_groups.py, ticket 248):
PARTS = _groups.PARTS        # ``rad: 0.5`` -> radx, rady, radz; ``expr: "..."`` -> expr0expr
NO_PLACE = _groups.NO_PLACE  # ``t: 0.5``: left out (``stands_for_several`` names the parts)

# Vector parameter expansion: t, r, s, p, pivot -> tx/ty/tz, rx/ry/rz, etc.
VECTOR_PARAMS = {
    # 3-component vectors (XYZ)
    't': ['tx', 'ty', 'tz'],
    'r': ['rx', 'ry', 'rz'],
    's': ['sx', 'sy', 'sz'],
    'p': ['px', 'py', 'pz'],
    'pivot': ['pivotx', 'pivoty', 'pivotz'],
    # NOTE: 'scale' intentionally NOT expanded -- on many ops (Camera COMP,
    # Transform COMP, ...) `scale` is a SCALAR "Uniform Scale" param; mapping it
    # to sx/sy/sz clobbered/dropped it (gate finding). Use 's' for a 3-vector.
    'translate': ['tx', 'ty', 'tz'],
    'rotate': ['rx', 'ry', 'rz'],
    'center': ['centerx', 'centery', 'centerz'],
    'size': ['sizex', 'sizey', 'sizez'],
    # 4-component vectors (RGBA)
    'color': ['colorr', 'colorg', 'colorb', 'colora'],
    'rgb': ['colorr', 'colorg', 'colorb'],
    'rgba': ['colorr', 'colorg', 'colorb', 'colora'],
    'bgcolor': ['bgcolorr', 'bgcolorg', 'bgcolorb', 'bgcolora'],
    # 2-component vectors (UV, WH)
    'uv': ['u', 'v'],
    'offset': ['offsetx', 'offsety'],
}
# Indexed params: fromrange, torange -> fromrange1/2, torange1/2. ``const`` and ``fills``
# were here and wrote ``const1``, which no Constant CHOP has: they are sequences, whose
# blocks the KB lists (ticket 254).
INDEXED_PARAMS = {
    'fromrange': 'fromrange',
    'torange': 'torange',
}
BLOCKS = "blocks"            # ``const: [{"name": "a"}]`` -> const0name ... (``split_list``)
# ``period: [2]``: the one field, written as if given alone; ``rotate: [0, 0, 45]`` on an
# operator with one angle (core/one_plane.py, ticket 291): the one value that list gives.
ONE = "one"


class Entry(NamedTuple):
    """One parameter on its way into the file.

    ``kind``        which way it goes (``STEP`` ...; ``RAW``: past the menu step)
    ``given``       its name as the design gives it
    ``written``     the name it is written under (``STEP``, ``RAW``, ``TWICE``; for
                    ``NO_LABEL`` the name that was refused; for ``PARTS`` and ``NO_PLACE``
                    the group's or the counter's own name, ``rad`` for ``radius``, under
                    which nothing is written; for ``RESOLUTION``, ``VECTOR`` and ``BLOCKS``
                    the name the KB lists the list under, ``p`` for ``pivot``, and "" where
                    the table splits it), else ""
    ``value``       its value, read (``param_values.value_and_expr``). ``STEP``: what the
                    menu step gets, which beside an expression is the constant written
                    with it (0 unless the design gives one). ``PARTS``, ``NO_PLACE``: one
                    value, never a list (a list is ``RESOLUTION``, ``VECTOR``, ``INDEXED``
                    or ``STEP``); ``PARTS`` writes it, or ``expression``, to each of
                    ``names``, ``NO_PLACE`` nowhere
    ``expression``  the expression it runs on, or None
    ``names``       ``RESOLUTION``, ``VECTOR``: the names of its components, in order;
                    ``INDEXED``: the name the numbers are put behind; ``PARTS``: the
                    parameters the one value is written to; ``NO_PLACE``: the parameters
                    to give values instead; ``BLOCKS``: the fields of every block, which
                    come after it, each as an entry of its own (``whole`` says whose)
    ``raw``         ``PARTS``: given as ``{"raw": X}``, so written as it is
    ``why``         ``NO_PLACE``: the end of its sentence where the name itself leads to no
                    one parameter for this value (``param_names.name_step``), else ""
    ``whole``       for an entry of one field of a list of blocks: the name of the list as
                    the design gives it (``const``), else ""
    """
    kind: str
    given: Any
    written: Any
    value: Any
    expression: Optional[str]
    names: tuple = ()
    raw: bool = False
    why: str = ""
    whole: str = ""


def is_resolution(param_name) -> bool:
    """The parameter whose list is a width and a height."""
    return str(param_name).lower() == "resolution"


# Names of VECTOR_PARAMS that are a parameter of one field on other operators: the size of a
# Blur TOP, the rotate of a Transform TOP, the offset of an LFO CHOP.
_ALSO_ONE_FIELD = ("size", "rotate", "offset")


def list_needs(param_name, value, token: str = "") -> Optional[str]:
    """What a list given for a parameter of several fields has too few values for, as the
    end of a sentence, or None. A vector of the table takes two values and more: ``t`` of a
    Transform TOP has two fields, and a colour may leave its alpha out. With fewer the build
    would write the list as text under a name that is no parameter (ticket 213). The fields
    named are the operator's ``token`` where the KB lists them (``split_list``); a list of one
    value for a parameter of one field there is no fault. An operator (``token``) with one angle
    takes a list of one for it (ticket 291)."""
    lower = str(param_name).lower()
    unusable = _one_plane.unusable(token, param_name, value)
    if unusable or _one_plane.turn(token, param_name, value):
        return unusable
    split = split_list(param_name, value, token) if value else None
    if split is not None and split.kind in (ONE, BLOCKS, _groups.NO_PLACE):
        return None
    if is_resolution(param_name) and len(value) < 2:
        return "It needs two numbers, the width and the height: [1280, 720]."
    if lower in VECTOR_PARAMS and len(value) < 2:
        fields = split.names if split is not None and split.code else VECTOR_PARAMS[lower]
        alone = (f"without the list: {{\"{lower}\": 5}}" if lower in _ALSO_ONE_FIELD
                 and not (split is not None and split.code) else
                 f"without the list, under its own name: {{\"{fields[0]}\": 5}}")
        return (f"A list for it needs {len(fields)} values, one for each of "
                f"{', '.join(fields)}. Write a single value {alone}.")
    if lower in INDEXED_PARAMS and not value:
        base = INDEXED_PARAMS[lower]
        return (f"A list for it needs at least one value: they are written as {base}1, "
                f"{base}2 and so on.")
    return None


def size_in_one(param_name, token: str) -> Optional[str]:
    """What is wrong with one value (a text, a number, an expression) given for the size of
    a TOP, as the end of a sentence, or None. No TOP has a parameter called "resolution": the
    value would be a line TouchDesigner drops (ticket 290). A ZED SOP and a ZED POP have one."""
    if not is_resolution(param_name) or not str(token).startswith("TOP:"):
        return None
    return ("The size of a TOP is two numbers, the parameters resolutionw and resolutionh. Write "
            "a list, \"resolution\": [1280, 720], or give each under its own name; that is "
            "also the place for an expression.")


def _limit(param_name) -> Optional[int]:
    """How many values the table splits a list of this name into at most, None for no limit
    (a numbered list) and for a name it does not have."""
    lower = str(param_name).lower()
    if is_resolution(param_name):
        return 2
    return len(VECTOR_PARAMS[lower]) if lower in VECTOR_PARAMS else None


def _fields_here(param_name, names, token: str) -> tuple:
    """(those of ``names`` the operator ``token`` has, all its fields for the parameter), as
    the KB lists them: twice ``tx`` and ``ty`` for ``t`` of a Transform TOP; none and
    ``size`` for ``size`` of a Blur TOP. Both empty where the KB does not say, or lists
    only a later one of the names (``v`` of the Point SOP). Asked only for a list the table
    splits (``split_list``)."""
    if str(param_name).lower() in _one_plane.LISTS and _one_plane.code_of(token):
        return (), (_one_plane.code_of(token),)
    try:
        listed, its_own = _names.codes_of(token), _names.fields_of(token)
    except (OSError, ValueError):
        return (), ()
    here = tuple(name for name in names if name in listed)
    if here and here == tuple(names)[:len(here)]:
        return here, here
    return (), its_own.get(str(param_name).lower(), ())


def left_over(param_name, value, token: str) -> Optional[tuple]:
    """(the end of a sentence, whether it refuses the design) for a list with more values
    than the parameter has fields, or None (ticket 242). More than the table gives the name
    on any operator: no build writes the rest, so the design is refused, as with too few
    (``list_needs``). More than the operator ``token`` has, which only the KB says: a warning,
    since the KB's lists of parameters do not refuse a design yet (ruling of 23 December
    2026, ticket 83); the build writes the fields there are. So is a list the table splits
    that fits but is written under names the KB does not list for the operator
    (``_not_listed``). The sentence names the fields this operator has, or says how the build
    splits the list where the KB does not know them. A list under the name of a sequence has
    no fields to count (``split_list``). A list for a turn on an operator with one angle has
    a sentence of its own (``core/one_plane.py``, ticket 291): a warning."""
    turn = _one_plane.turn(token, param_name, value)
    if turn is not None:
        return (_one_plane.list_sentence(token, turn), False) if turn.left else None
    split = split_list(param_name, value, token)
    if split is None or split.kind in (BLOCKS, _groups.NO_PLACE):
        return None
    if split.kind == ONE and _names.list_misfit(token, param_name, value).why:
        return None         # left out whole, and said (ticket 273)
    short = _too_short(param_name, value, split)
    if short:
        return short, False
    names = component_names(param_name, value, token)
    if names is None:
        return None
    if split.code:          # the KB's fields
        limit = _limit(param_name)
        fields, refuses = names, limit is not None and len(value) > limit
        if len(value) <= len(fields):
            return None
    else:
        here, fields = _fields_here(param_name, names, token)
        refuses = len(value) > len(names)
        if not refuses and not (here and len(value) > len(here)):
            said = _not_listed(param_name, value, names[:len(value)], token)
            return said and (said, False)
    has = "has" if fields else "is split into"
    fields = fields or names
    said = f"{has} {len(fields)} field{'s' if len(fields) > 1 else ''}, {', '.join(fields)}, and "
    rest = value[len(fields):]
    if not rest:        # a field for each value, and the build knows others (Texture Map POP)
        each = ", ".join(f'"{name}": {_short(one)}' for name, one in zip(fields, value))
        return said + ("no build splits a list into them. Give each value under its own name: "
                       f"{{{each}}}."), refuses
    said += (f"the list gives {len(value)} values. Left over: "
             f"{', '.join(_short(one) for one in rest[:5])}"
             + (f" and {len(rest) - 5} more." if len(rest) > 5 else "."))
    return (said if refuses else said + _what_to_write(param_name, value, fields, token)), refuses


def _too_short(param_name, value, split) -> Optional[str]:
    """The end of a warning for an empty list given for a group of fields the KB lists, or
    None: nothing is written for it. Only for a name the old table does not have: its names
    (``VECTOR_PARAMS``, ``INDEXED_PARAMS``) keep their rule (``list_needs``, ticket 213). A
    list with fewer values than the fields says nothing, as before: the values given are
    written, and the rest keep theirs (a vec3 in a GLSL TOP's ``vec0value`` of four fields is
    the normal form). Which groups may not be shorter is ticket 334's. A warning, as the KB
    alone says it (the ruling of 24 December)."""
    lower = str(param_name).lower()
    if split.kind != VECTOR or not split.code or lower in VECTOR_PARAMS \
            or lower in INDEXED_PARAMS or is_resolution(param_name) or value:
        return None
    return "is an empty list: nothing is written for it."


# The KB's types of a parameter that takes names: of operators (a Render TOP's "geometry", a
# Select CHOP's "chops") or of channels and the like (a Select CHOP's "channames").
_NAMES = ("op", "string")


def _what_to_write(param_name, value, fields, token: str) -> str:
    """The advice of a warning for a list with more values than the operator has fields: the
    list of what the build wrote, or the one value. For a list of names under a parameter
    that takes one operator (a Select TOP's "top"), one name; under one of the KB's type
    ``string`` (a Select CHOP's "channames"), also the one text the names go in where it
    takes several, with a space between: the build joins no such list itself, as nobody has
    read whether every such parameter wants the joined text. (Several operators for a
    parameter that takes them never come here: ``op_paths.names_as_text`` joins them,
    ticket 251.) Each form builds as it reads, and none gives back a value the build refuses
    (null, an object nothing reads): that one keeps its own refusal."""
    shown = lambda one: json.dumps(one, ensure_ascii=False, default=str)  # noqa: E731
    if len(fields) > 1:
        if not all(_builds(one) for one in value[:len(fields)]):
            return (f" Give one value for each field, {', '.join(fields[:-1])} and "
                    f"{fields[-1]}, in one list.")
        return (f" Give one value for each field: {{\"{param_name}\": "
                f"{shown(list(value[:len(fields)]))}}}.")
    try:
        kind = next((r.get("type") for code, r in _names.records_of(token)
                     if code == fields[0]), None)
    except (OSError, ValueError):
        kind = None
    names = [one.strip() for one in value if isinstance(one, str) and one.strip()]
    if kind in _NAMES and len(names) == len(value) and not any(" " in n for n in names):
        if kind == "op" and not _menu_index.installed().takes_several(token, fields[0]):
            return f" Give it one name: {{\"{param_name}\": {shown(names[0])}}}."
        return (f" Give one name, {{\"{param_name}\": {shown(names[0])}}}; where the "
                f"parameter takes several, give them in one text with a space between: "
                f"{{\"{param_name}\": {shown(' '.join(names))}}}.")
    one = value[0]
    while isinstance(one, (list, tuple)) and one:     # followed, it must be no list again
        one = one[0]
    if isinstance(one, (list, tuple)) or not _builds(one):
        return " Give it one value in place of the list."
    return f" Give it one value: {{\"{param_name}\": {shown(one)}}}."


def _builds(one) -> bool:
    """Whether the build writes ``one`` as a parameter's value (``param_values.value_and_expr``,
    the check that refuses null and an object nothing reads)."""
    try:
        _values.value_and_expr("", "", one)
    except ValueError:
        return False
    return True


def _not_listed(param_name, value, names: tuple, token: str) -> Optional[str]:
    """The end of a sentence for a list written under ``names`` of which the KB lists none for
    the operator ``token``, with the place its record has for the values; else None. None too
    where the KB is known to be behind (``param_names.TAKEN_BUT_NOT_LISTED``) and where its
    record says nothing of any field (SVG TOP): the names may be right there."""
    try:
        listed, its_own = _names.codes_of(token), _names.fields_of(token)
        labels = _names.labels_of(token)
    except (OSError, ValueError):
        return None
    taken = _names.TAKEN_BUT_NOT_LISTED.get(token, ())
    if not its_own or any(name in listed or name in taken for name in names):
        return None
    code = str(param_name).lower()
    blocks = _groups.blocks_of_counter(token, code)
    fields = [its_own[code]] if code in its_own else [
        f for f in (its_own.get(c.lower(), ()) for c in labels.get(code, ())) if len(f) > 1]
    if blocks:
        advice = (f"'{code}' is the number of blocks of a sequence there. Give the field meant "
                  f"its own value: {blocks}")
    elif len(fields) == 1 and len(fields[0]) > 1:
        each = ", ".join(f'"{name}": {_short(one)}' for name, one in zip(fields[0], value))
        advice = f"Give each value under its own name: {{{each}}}."
        rest = value[len(fields[0]):]
        advice += f" Left over: {', '.join(map(_short, rest))}." if rest else ""
    elif len(fields) == 1:
        advice = f"Its one field is {fields[0][0]}: give it one value, not a list."
    elif fields:
        advice = (f"Its fields for it are {' or '.join(', '.join(f) for f in fields)}: give each "
                  f"value under its own name.")
    else:
        advice = "get_operator_info names the parameters it has."
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return (f"is written as {', '.join(names[:5])}{more}, and the knowledge base lists no such "
            f"parameter for {token}. {advice}")


# The alpha of a colour, where the operator has it under a name of its own.
_ALPHA_ALONE = {"colora": "alpha", "bgcolora": "bgalpha"}


def table_fields(param_name, token: str) -> tuple:
    """The fields the old table splits a list under ``param_name`` into on the operator
    ``token``, with a colour's alpha (``pivot``: pivotx, pivoty, pivotz), or () for a name it
    does not have. Ticket 258 asks it whether a built-in list name or a declared parameter
    is meant, as it did before ticket 254."""
    lower = str(param_name).lower()
    return _with_its_alpha(tuple(VECTOR_PARAMS[lower]), token) if lower in VECTOR_PARAMS else ()


def as_the_table_wrote(param_name, names, token: str) -> bool:
    """Whether a list under ``param_name`` goes to the fields ``names`` that the old table
    wrote it to as well (``translate`` of a Geometry COMP: tx, ty, tz, also for two values;
    a colour with its alpha): then the build says nothing of where it went, as before."""
    table = table_fields(param_name, token)
    return bool(table) and bool(names) and tuple(names) == table[:len(names)]


def _with_its_alpha(names: tuple, token: str) -> tuple:
    """The names of a colour's components on the operator ``token``: a Constant TOP has
    ``colorr``, ``colorg``, ``colorb`` and ``alpha``, a Text TOP ``bgalpha`` behind
    ``bgcolorb``. As they are where the KB cannot be read or does not list it so."""
    own = _ALPHA_ALONE.get(names[-1])
    if not own:
        return names
    try:
        listed = _names.codes_of(token)
    except (OSError, ValueError):
        return names
    return (*names[:-1], own) if names[0] in listed and names[-1] not in listed \
        and own in listed else names


class Split(NamedTuple):
    """How the build splits a list (``split_list``).

    ``kind``    ``RESOLUTION``, ``VECTOR`` or ``INDEXED`` (as ``Entry.kind``); ``ONE``: a
                parameter of one field, which gets the first value, or the one angle of an
                operator that turns in one plane (ticket 291); ``BLOCKS``: a list of
                blocks; ``NO_PLACE``: a list under the name of a sequence that is no list of
                blocks, left out (``param_groups.place`` says why)
    ``names``   as ``Entry.names`` has them; ``BLOCKS``: each block's names in turn, one for
                each value ``block_values`` gives; ``NO_PLACE``: the fields of block 0
    ``code``    the name the KB lists the list under (``p`` for ``pivot``); "" where the
                table splits it
    """
    kind: str
    names: tuple
    code: str = ""


def _with_alpha_of(code: str, parts: tuple, token: str) -> tuple:
    """A colour group's parts and the alpha the operator has under a name of its own:
    ``fontcolor`` of a Text COMP is ``fontcolorr``, ``fontcolorg``, ``fontcolorb`` and
    ``fontalpha``, a Camera COMP's ``bgcolor`` has its ``bgcolora`` among its parts."""
    own = code[:-len("color")] + "alpha"
    if not code.lower().endswith("color") or not parts or parts[-1] != f"{code}b":
        return parts
    try:
        listed = _names.codes_of(token)
    except (OSError, ValueError):
        return parts
    return (*parts, own) if own in listed.get(own.lower(), ()) else parts


def block_values(code: str, block_zero: tuple, value) -> Optional[list]:
    """[(name, value)] for a list of blocks given under the sequence ``code``, whose block 0
    has the names ``block_zero``: each block an object whose keys are names of block 0
    without ``<code>0`` (``{"name": "speed", "value": 0.5}``), in any letter case. None for
    any other list."""
    if not isinstance(value, (list, tuple)) or not value:
        return None
    by_key = {name[len(code) + 1:].lower(): name for name in block_zero
              if name.startswith(f"{code}0") and len(name) > len(code) + 1}
    out = []
    for number, block in enumerate(value):
        if not isinstance(block, dict) or not block \
                or not all(isinstance(k, str) and k.lower() in by_key for k in block):
            return None
        out += [(f"{code}{number}{by_key[k.lower()][len(code) + 1:]}", one)
                for k, one in block.items()]
    return out


def block_pairs(param_name, value, token: str) -> Optional[list]:
    """[(name, value)] for each field of each block of a list of blocks given under
    ``param_name`` on the operator ``token`` (``block_values``), or None where it is none."""
    found = _groups.fields(token, param_name)
    if found is None or found.kind != _groups.COUNTER:
        return None
    return block_values(found.code, found.names, value)


def split_list(param_name, value, token: str) -> Optional[Split]:
    """How the build splits a list given for a parameter of the operator ``token`` (a
    ``Split``), as this module's text says. None for a value that is no list, and for a list
    the build writes as one text."""
    if not isinstance(value, (list, tuple)):
        return None
    lower = str(param_name).lower()
    # an operator with one angle first: its list is that angle (core/one_plane.py, ticket
    # 291), or a Circle TOP's [0, 0, 45] would get the first value, 0
    turn = _one_plane.turn(token, param_name, value)
    if turn is not None:
        return Split(ONE, (turn.code,), turn.code)
    found = _groups.fields(token, param_name)
    if found is not None and found.kind == _groups.COUNTER:
        pairs = block_values(found.code, found.names, value)
        if pairs is None:
            return Split(_groups.NO_PLACE, found.names, found.code)
        return Split(BLOCKS, tuple(name for name, _one in pairs), found.code)
    if found is not None and found.kind == _groups.ONE:
        # Several operators for a parameter that takes them are one text, the names with a
        # space between (op_paths.names_as_text, ticket 251): no list to split.
        if not value or _op_paths.names_as_text(token, found.code, value) is not None:
            return None
        # One word of a menu or one text of operator names keeps main's rules: a name of the
        # old table is split by it, as before, and any other list is ticket 253's (written as
        # text with a warning, list_for_one; null or an object in it refused). Only a field
        # that holds a value is split here.
        try:
            one_word = _one_of(token, found.code)[0] is not None
        except Exception:  # noqa: BLE001 -- no KB, or a node no lookup can read
            one_word = False
        if not one_word:
            return Split(ONE, found.names, found.code)
        found = None
    if found is not None:
        if found.names == ("resolutionw", "resolutionh"):
            return Split(RESOLUTION, found.names, found.code)
        return Split(VECTOR, _with_alpha_of(found.code, found.names, token), found.code)
    if is_resolution(param_name):
        return Split(RESOLUTION, ("resolutionw", "resolutionh"))
    if lower in VECTOR_PARAMS and len(value) > 1:
        return Split(VECTOR, _with_its_alpha(tuple(VECTOR_PARAMS[lower]), token))
    if lower in INDEXED_PARAMS:
        return Split(INDEXED, (INDEXED_PARAMS[lower],))
    return None


def beside_one_expression(param_name, value, expression, token: str = "") -> str:
    """The end of the sentence that refuses a list given with one expression for all of it
    (``"t": {"expr": "...", "value": [1, 2, 3]}``, or the list with the expression under the
    same name in ``expressions``): the build split the list and lost the expression, silently
    (ticket 245). Both tools refuse it where the list goes to several fields
    (``design_parts``). For a parameter of one field the expression is that field's
    (``_walk``), as the build wrote it before. (A list of expressions beside the list is an
    expression that is no text, refused before: ``param_values``, ticket 253.) For a list of
    blocks of the operator ``token`` the advice puts the expression on a field of the first
    block, beside its value, so that followed it builds (``_block_with_expression``)."""
    shown = json.dumps(str(expression), ensure_ascii=False)
    blocks = _block_with_expression(param_name, value, str(expression), token) if token else None
    if blocks is not None:
        return (f"is a list of blocks, {_short(list(value), 80)}, with one expression for all "
                f"of it, {shown}, and no build writes both. Put the expression in a block, on "
                f"the field it is for, as in {json.dumps(blocks, ensure_ascii=False)}, or leave "
                f"out one of the two.")
    example = [{"expr": str(expression)}, *list(value)[1:]]      # whole: followed, it builds
    return (f"is a list, {_short(list(value), 80)}, with one expression for all of it, {shown}, "
            f"and no build writes both. Put the expression in the list in the place of the "
            f"field it is for, as in {json.dumps(example, ensure_ascii=False)}, or leave out "
            f"one of the two.")


def _block_with_expression(param_name, value, expression: str, token: str) -> Optional[list]:
    """The list of blocks ``value`` with ``expression`` on one field of its first block: the
    first whose value is a number, the expression beside it, else its last key. A key that
    stands for a group of fields (``value`` of a GLSL TOP's ``vec``) gives way to the group's
    first part (``valuex``). None where ``value`` is no list of blocks."""
    pairs = block_pairs(param_name, value, token)
    found = _groups.fields(token, param_name)
    if not pairs or found is None:
        return None
    first = dict(value[0])
    number = [k for k, v in first.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    key = number[0] if number else list(first)[-1]
    beside = first.pop(key)
    group = _groups.fields(token, f"{found.code}0{key}")
    if group is not None and group.kind == _groups.GROUP and group.names:
        key = group.names[0][len(found.code) + 1:]
    first[key] = ({"expr": expression, "value": beside} if number else {"expr": expression})
    return [first, *list(value)[1:]]          # the whole list: followed, it builds


# The last letter of a parameter that is one field of several (tx, colorr, fromrange1).
_FIELD_ENDS = frozenset("xyzwrgbauv1234")


def list_left_as_text(owner: str, given, token: str, code: str, text) -> Optional[str]:
    """The build's warning for a list it writes as one text (``split_list`` has no form for
    it, and it is no list of operators for a parameter that takes them): it names the
    fields to set when the KB lists them, and says that the parameter takes one value when
    the KB knows it as one, or one operator (a Select TOP's "top"; ticket 251). None for a
    parameter of one menu word or of operator names: both tools say ``list_for_one`` of it
    (ticket 253)."""
    try:
        if _one_of(token, code)[0] is not None:
            return None
    except Exception:  # noqa: BLE001 -- no KB: the sentence below stands
        pass
    index = _menu_index.installed()
    codes = index.codes(token)
    fields = [c for c in codes if len(c) == len(code) + 1 and c.startswith(code)
              and c[-1] in _FIELD_ENDS]
    head = (f"'{owner}': '{given}' was given a list, which the builder cannot split for this "
            f"parameter; it was written as the text {str(text)[:60]!r}.")
    if fields:
        return f"{head} Set each component by its own name: {', '.join(fields)}."
    if _op_paths.takes_an_operator(index, token, code):
        return f"{head} '{code}' takes one operator: give it one name."
    if code in codes:
        return f"{head} '{code}' takes one value: give it one."
    return f"{head} Set each component by its own name."


def component_names(param_name, value, token: str) -> Optional[tuple]:
    """The name each component of a list is written under, or None (``split_list``). A
    vector has as many as TouchDesigner gives it: a list with more is refused
    (``left_over``)."""
    split = split_list(param_name, value, token)
    if split is None or split.kind == _groups.NO_PLACE:
        return None
    kind, names, _code = split
    if kind == ONE and _one_plane.turn(token, param_name, value) is not None:
        return names * len(value)      # every value of the list is the one angle's
    return tuple(f"{names[0]}{i + 1}" for i in range(len(value))) if kind == INDEXED else names


def block_fields(token: str, param_name) -> tuple:
    """The fields of the block whose number ends ``param_name`` ("const0" -> const0name,
    const0value), as the KB lists them for the operator ``token``; () for a name that numbers
    no block, that is a parameter itself, and without a KB (ticket 253). A vector's own name
    is left out where the KB lists its fields too (``vec0value`` beside ``vec0valuex``): a
    file holds the fields. A later block (``vec1``) has block 0's fields, renumbered."""
    name = str(param_name).lower()
    if not name[-1:].isdigit():
        return ()
    try:
        listed = _names.codes_of(token)
    except Exception:  # noqa: BLE001 -- no KB, or none to read: the plain sentence stands
        return ()
    if name in listed:
        return ()
    fields = _fields_under(listed, name)
    head = re.sub(r"\d+$", "", name)
    if not fields and head and head + "0" != name:
        # the KB lists block 0 only: a later block's fields are block 0's, renumbered,
        # where the KB's sequence says so (param_groups.block_zero)
        number = str(param_name)[len(head):]
        fields = [str(param_name)[:len(head)] + number + code[len(head) + 1:]
                  for code in _fields_under(listed, head + "0")]
        fields = [f for f in fields if _groups.block_zero(token, f)]
    return tuple(code for code in fields if not any(
        len(other) == len(code) + 1 and other.lower().startswith(code.lower())
        for other in fields))


def _fields_under(listed, name: str) -> list:
    return [code for codes in listed.values() for code in codes
            if code.lower().startswith(name) and code[len(name):].isalpha()]


def _one_of(token: str, written) -> tuple:
    """-> (the KB record of parameter ``written`` when it takes one word of a menu or one
    text of operator names, else None; whether it takes several operators). Raises without
    a KB, and for a node no lookup can read."""
    index = _menu_index.installed()
    found = index.find(token, written)
    if not found or found.menu.get("type") not in ("menu", "op"):
        return None, False
    return found, index.takes_several(token, written)


def list_for_one(param_name, value, token: str, op_type: str, given_lower, *,
                 written: bool = True) -> Optional[str]:
    """The end of the warning for a list given for a parameter that takes one word of a menu
    or one text of operator names, as the KB says, or None (ticket 253). Such a list is
    written as the Python text ``['a', 'b']``, which is no word of the menu and names no
    operator; names the build writes as one text (``op_paths.names_as_text``) are left
    alone. The build goes ahead, and td_validate and the build say this
    sentence (the owner's ruling, 24 Dec); the builder's own ``list_left_as_text`` is then
    silent. ``given_lower``: all names the design gives the operator, in lower case
    (``param_names.written_name``). Nothing is said without a KB, or for a parameter it
    does not know, and nothing raises: it runs inside ``design_parts.settle``, where an
    error would hide every later sentence. ``written`` False: the list holds null or an
    object, which no build writes (a refusal, as on main); the sentence then gives only the
    form the parameter takes."""
    if split_list(param_name, value, token) is not None:
        return None
    try:
        code = _names.written_name(str(op_type or ""), token, param_name, given_lower)
        found, several = _one_of(token, code)
        joined = found is not None and found.menu.get("type") == "op" \
            and _op_paths.names_as_text(token, code, value) is not None
    except Exception:  # noqa: BLE001 -- no KB, or a node no lookup can read (type null)
        return None
    if found is None or joined:     # names the build writes as one text (ticket 251)
        return None
    words = [one for one in value if isinstance(one, str)]
    head = f"It is written as the text {json.dumps(str(list(value)))}, which "
    menu = found.menu.get("type") == "menu"
    lead = ("" if not written else f"{head}is no word of the menu. " if menu
            else f"{head}names no operator. ")
    if menu:
        word = (words[0] if words else
                str(found.menu.get("default") or (found.menu.get("menuNames") or ("word",))[0]))
        return (f"{lead}A menu takes one of its words, not a list: "
                f"{{\"{param_name}\": {json.dumps(word)}}}.")
    if several:
        names = " ".join(words) if words and len(words) == len(value) else "a b"
        return (f"{lead}It takes one text, not a list: the name of an operator, or several "
                f"with a space between them, {{\"{param_name}\": {json.dumps(names)}}}.")
    name = words[0] if words else "a"           # one operator: ticket 251's reading
    return (f"{lead}'{code}' takes one operator: give it one name. "
            f"Write {{\"{param_name}\": {json.dumps(name)}}}.")


def entries(params: dict, td_type: str, op_type: str, owner: str, *, resolve=None,
            strict: bool = True) -> Iterator[Entry]:
    """Each parameter of ``params`` on its way into the file, in the order written, and no
    parameter twice (ticket 156): when several names of the design are the same one
    ("Period" and "period"), the last is written (``STEP`` or ``RAW``) and the others are
    ``TWICE``. TouchDesigner too reads the last of two equal lines in a file (measured on
    2025.33550, ticket 167), but the builder writes one. A line holds what one name gives:
    the value of one is never written beside the expression of the other (ticket 211). The
    other arguments, and what ``strict`` does, are ``_walk``'s."""
    walked = list(_walk(params, td_type, op_type, owner, resolve=resolve, strict=strict))
    last = {entry.written: i for i, entry in enumerate(walked) if entry.kind in (STEP, RAW)}
    for i, entry in enumerate(walked):
        dropped = entry.kind in (STEP, RAW) and last[entry.written] != i
        yield entry._replace(kind=TWICE) if dropped else entry


def _walk(params: dict, td_type: str, op_type: str, owner: str, *, resolve=None,
          strict: bool = True, fed=None, whole: str = "") -> Iterator[Entry]:
    """Each parameter of ``params``, one after the other, as the design gives it.

    ``td_type`` is the operator's token (``"TOP:noise"``), ``op_type`` its type as the
    design gives it, ``owner`` its name (for the message of a value that is no value).
    ``resolve`` stands in for ``param_names.resolve_param_name``.

    A component loaded from a file (``loaded_component.LOADED`` as ``op_type``) has
    parameters of its own that no list here knows: each keeps the name the design gives it,
    and a list for one is not taken apart (ticket 264).

    The writer reads strictly: a value no build can write raises ``ValueError`` when the
    walk gets to it (``param_values.value_and_expr``). With ``strict`` off such a
    parameter is passed over, and so is a name that is not text.

    A list of blocks walks its fields after its ``BLOCKS`` entry, each as if the design gave
    it by itself (``whole`` and ``fed`` hand on the list's name and the names given)."""
    # Sibling-collision guard: the set of codes the design fed verbatim. A fed code
    # whose KB alias remaps it onto ANOTHER fed sibling (e.g. Group POP `group` ->
    # `grname`, which is also fed) is a spurious remap -- emitting both writes the same
    # .parm line twice and TD's last-wins parse silently zeroes the real value. When
    # that happens we keep the code as-is (identity). Normal single-form aliasing
    # (only the display name fed, not the real code) is untouched.
    fed_codes_lower = fed if fed is not None else {str(k).lower() for k in params}

    for param_name, param_value in params.items():
        if not strict and not isinstance(param_name, str):
            continue
        raw, as_given = _values.is_raw(param_value), param_value
        try:
            param_value, inline_expression, promote = _values.value_and_expr(
                owner, param_name, param_value)
        except ValueError:
            if strict:
                raise
            continue
        if op_type == _loaded.LOADED and _loaded.is_own(param_name):
            if promote and isinstance(param_value, str) \
                    and _values.is_expression(param_value, param_name):
                inline_expression, param_value = param_value, 0
            yield Entry(RAW if raw else STEP, param_name, str(param_name), param_value,
                        inline_expression)
            continue
        split = split_list(param_name, param_value, td_type)
        if split is not None and split.kind == ONE:
            # a parameter of one field: the first value, as if given alone; on an operator
            # with one angle the angle the list gives (core/one_plane.py, ticket 291). The
            # rest is named by left_over. One expression for the list is the one field's,
            # and that value is the constant beside it.
            turn = _one_plane.turn(td_type, param_name, param_value)
            first = turn.value if turn is not None else param_value[0]
            beside = inline_expression
            if turn is None and not isinstance(beside, str):
                found = _names.list_misfit(td_type, param_name, param_value)
                if found.why:       # the label of a switch, and a value that is none of its
                    yield Entry(NO_PLACE, param_name, param_name, param_value, None,
                                found.names, raw, found.why)
                    continue
            raw = _values.is_raw(first) and not isinstance(beside, str)
            try:
                param_value, inline_expression, promote = _values.value_and_expr(
                    owner, param_name, first)
            except ValueError:
                if strict:
                    raise
                continue
            # the list's own expression in the place of the field comes first, as on main
            if isinstance(beside, str) and inline_expression is None:
                inline_expression, promote = beside, False
        elif split is not None and split.kind == BLOCKS:
            yield Entry(BLOCKS, param_name, split.code, param_value, inline_expression,
                        split.names)
            pairs = block_pairs(param_name, param_value, td_type)
            yield from _walk(dict(pairs), td_type, op_type, owner, resolve=resolve,
                             strict=strict, fed=fed_codes_lower | {n.lower() for n, _ in pairs},
                             whole=str(param_name))
            continue
        elif split is not None:
            yield Entry(split.kind, param_name, split.code, param_value, inline_expression,
                        split.names)
            continue

        # The name it is written under: the KB-derived resolver, then the sibling rule
        # (core/param_names.py). A turn on an operator with one angle needs neither, so it has
        # its place without a KB too (ticket 291).
        if split is not None:
            td_param_name = split[1][0]
        elif _one_plane.axis(td_type, param_name):
            td_param_name = param_name
        else:
            found = _names.name_step(td_type if op_type == _loaded.LOADED else op_type, td_type,
                                     param_name, fed_codes_lower, resolve,
                                     _names.value_to_judge(as_given))
            if found.why:       # a word or a label with no one parameter for this value
                yield Entry(NO_PLACE, param_name, param_name, param_value, inline_expression,
                            found.names, raw, found.why)
                continue
            td_param_name = found.code

        if re.search(r"\s", str(td_param_name)):
            # no parameter of TouchDesigner has a space in its name: the line would be junk
            yield Entry(NO_LABEL, param_name, td_param_name, param_value, inline_expression,
                        whole=whole)
            continue

        # Several operators for a parameter that takes them: one text, as TouchDesigner
        # writes it (core/op_paths.py, ticket 251).
        if inline_expression is None:
            joined = _op_paths.names_as_text(td_type, td_param_name, param_value)
            if joined is not None:
                yield Entry(STEP, param_name, td_param_name, joined, None)
                continue

        # {"expr": "...", "value": ...} was taken apart above (value_and_expr).
        if promote and isinstance(param_value, str):
            # A plain text that Python reads whole, or on a number one that uses a name
            # TouchDesigner gives or is numbers and operators
            # (ticket 259); both the raw and resolved names are asked for, so a constant
            # file path (externaltox) and a component's extension (ext0object, ticket 246)
            # are never promoted. Whether it is a number is asked of the field the text
            # goes to: a counter's text is no number of blocks (ticket 248, "merge"), and a
            # group's is the number of its first part ("radius" -> radx).
            where = _groups.place(td_type, td_param_name, param_value)
            under = where.names[0] if where is not None and where.names else td_param_name
            expression = text_expression(param_value, td_type, param_name, td_param_name,
                                         under)
            if expression is not None:
                inline_expression = expression
                param_value = 0  # Default value for expression parameters

        # A name that stands for several parameters: a group's or a counter's (ticket 248).
        where = _groups.place(td_type, td_param_name, param_value, inline_expression)
        if where is not None:
            yield Entry(where.kind, param_name, td_param_name, param_value, inline_expression,
                        where.names, raw, whole)
            continue

        if raw:         # {"raw": X}: written as it is (ticket 105)
            yield Entry(RAW, param_name, td_param_name, param_value, None, whole=whole)
            continue

        yield Entry(STEP, param_name, td_param_name, param_value, inline_expression,
                    whole=whole)


def given_twice(design, *, resolve=None) -> List[str]:
    """One sentence for each parameter ``design`` (``design.read``) gives a node more than
    once, in two spellings (``Period``, ``period``) or in a list and by itself (``t``,
    ``tx``): every name with its value, and the last, which is the one a build writes.
    td_validate and both builders say it in these words (ticket 211).

    The custom parameters a component declares are counted among themselves (``Speed`` beside
    a built-in ``speed`` is another one; ``custom_pars.meant``). Not looked at: a palette
    component (its parameters are not written) and the items of a list operator (given twice
    they are refused). Without a knowledge base no name can be read, and nothing is said."""
    said = []
    for node in design.walk():
        token = _parts.written_token(node)
        op_type, given = design_type(node), node.params_or_none() or {}
        if node.is_palette or len(given) < 2 or not isinstance(op_type, str):
            continue
        own = _custom_pars.declared_names(node.raw, given, token)
        for code, names in _custom_pars.given_for(node.raw, given, token).items():
            if len(names) > 1:
                said.append(_twice_sentence(node, given, names, [code]))
        given = {k: v for k, v in given.items()
                 if k not in own and not _item_lists.is_item(token, str(k))}
        by_name: dict = {}          # {name written: the names given for it, in order}
        try:
            for entry in entries(given, token, op_type, node.name, resolve=resolve, strict=False):
                names = (component_names(entry.given, entry.value, token)[:len(entry.value)]
                         if entry.kind in (RESOLUTION, VECTOR, INDEXED)
                         else entry.names if entry.kind == PARTS
                         else () if entry.kind in (NO_LABEL, NO_PLACE, BLOCKS)
                         else (entry.written,))
                for name in names:      # a field of a list of blocks by the list's name
                    by_name.setdefault(name, []).append(entry.whole or entry.given)
        except OSError:
            return said
        together: dict = {}         # tx, ty and tz of two lists are one sentence
        for name, names in by_name.items():
            if len(names) > 1:
                together.setdefault(tuple(names), []).append(name)
        said += [_twice_sentence(node, given, names, codes) for names, codes in together.items()]
    return said


def _twice_sentence(node, given: dict, names, codes) -> str:
    shown = ", ".join(f'"{n}": {_short(given[n])}' for n in names)
    return (f"'{node.rel_path}': the parameter{'s' if len(codes) > 1 else ''} "
            f"{', '.join(codes)} {'are' if len(codes) > 1 else 'is'} given more "
            f"than once: {shown}. Only the last, \"{names[-1]}\", counts.")


def left_out_sentence(owner: str, td_type: str, entry: Entry) -> str:
    """The sentence for a ``NO_PLACE`` entry of the operator at ``owner``, its place below the
    root (``c/n1``; of the type ``td_type``), the words both builders say as they leave it out
    and td_validate says beforehand (``stands_for_several``), from ``param_groups.sentence``
    (ticket 248) or ``param_names.lead`` (tickets 261 and 273). The same for a ``NO_LABEL``
    entry."""
    if entry.kind == NO_LABEL:
        return (f"'{owner}': no parameter with the label '{entry.given}' was found, so it was "
                f"left out. Use the parameter's own name (get_operator_info lists them).")
    if entry.why:
        return f"'{owner}': {entry.why}"
    where = _groups.place(td_type, entry.written, entry.value, entry.expression)
    return _groups.sentence(owner, entry.given, entry.written, entry.value, entry.expression,
                            where)


def stands_for_several(parts, *, resolve=None) -> List[str]:
    """td_validate's sentence for each value of the design (``parts.design``) given under a
    name that stands for several parameters where it has no place (``param_groups.place``):
    the build leaves it out and says the same as it walks the parameters (ticket 248). The
    parameters are the ones the writer gets (``design_parts.writer_params``), walked as the
    writer walks them; a palette component has no type the build writes, and its parameters
    are not written, so not judged. A value that goes to the parts is written there and named in the build's
    ``adjusted`` lines, as a name written another way is."""
    said = []
    for node in parts.design.walk():
        token = _parts.written_token(node)
        op_type = design_type(node)
        if not token or not isinstance(op_type, str):
            continue
        try:
            for entry in entries(_parts.writer_params(node, parts), token, op_type, node.name,
                                 resolve=resolve, strict=False):
                if entry.kind in (NO_PLACE, NO_LABEL):
                    said.append(left_out_sentence(node.rel_path, token, entry))
        except OSError:
            return said
    return said


def names_written(params: dict, td_type: str, op_type: str) -> dict:
    """{name as given: the names a build writes it under} for the parameters of one operator:
    () for a value it leaves out because it has no one place, which td_validate says
    (``stands_for_several``); the name itself for a word that is no parameter at all. For the
    check of names (``semantic_validator``), which judges what the build would write (ticket
    273)."""
    written = {}
    for entry in entries(params, td_type, op_type, "", strict=False):
        if entry.kind in (RESOLUTION, VECTOR, INDEXED):
            names = component_names(entry.given, entry.value, td_type)[:len(entry.value)]
        elif entry.kind == PARTS:
            names = entry.names
        elif entry.kind == NO_PLACE:
            names = () if entry.names else (entry.given,)
        else:
            names = (entry.written,)
        written[entry.given] = names
    return written


def _short(value, most: int = 60) -> str:
    """A value as the design writes it, cut to ``most`` letters."""
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= most else text[:most - 3] + "..."


def in_a_files_form(design, most: int = 8) -> Optional[str]:
    """One sentence that names the values of ``design`` (``design.read``) that look like a
    field of a .parm file ('"Play Sound"', '""'), or None. They are written letter for
    letter; before ticket 260 the build took their quotation marks for the file's own, and
    the answers of this project showed values in that form. td_validate and both builders
    say it. Not looked at: ``{"raw": X}``, a palette component (its parameters are not
    written)."""
    found = []
    for node in design.walk():
        # The parameters of one that some "parent" names are written. Ticket 97 takes that
        # form out of the reader, and the field with it.
        if node.is_palette and not getattr(node, "parent_form", False):
            continue
        for pname, value in (node.params_or_none() or {}).items():
            for one in value if isinstance(value, (list, tuple)) else [value]:
                if _values.is_raw(one):
                    continue
                given, is_code = _values.text_of(node.name, pname, one)
                text = _parm_text.stands_for(given or "")
                # "Hello" and 'C:\\media' are good Python: an expression counts when its
                # double quotes go and an expression is left.
                if text is None or (is_code and not ('"' in given
                                                     and _values.is_expression(text))):
                    continue
                found.append((f"{node.name}.{pname} {_short(given)}", _short(text), given))
    if not found:
        return None
    several = len(found) > 1
    shown = [f.replace(_parm_text.MARK, "\\ufeff") for f, _text, _given in found[:most]]
    if len(found) > most:
        shown.append(f"and {len(found) - most} more")
    texts = list(dict.fromkeys(text for _f, text, _given in found))[:most]
    signs = [what for sign, what in (('"', "quotation marks"), ("\\", "backslashes"),
                                     (_parm_text.MARK, "byte order mark \\ufeff"))
             if any(sign in given for _f, _text, given in found)]
    return (f"{'These values are' if several else 'This value is'} written letter for letter, "
            f"{'their' if several else 'its'} {' and '.join(signs)} too: "
            f"{', '.join(shown)}. If {'they were' if several else 'it was'} copied from a file, "
            f"give the {'texts themselves' if several else 'text itself'}: {', '.join(texts)}.")


def written_unchecked(parts, *, resolve=None) -> List[str]:
    """Every parameter the design gives as ``{"raw": X}`` and a build writes, as
    ``operator.parameter`` with the name the design gives it, in the design's order. A list
    with such a component counts once. Not named, because not written from the value: the
    parameters of a palette component, the link of a DAT that names its file, a name that
    is no parameter, and a value given again further on."""
    names = []
    for node in parts.design.walk():
        if node.is_palette:
            continue
        params = node.params_or_none() or {}
        asked = [k for k, v in params.items()
                 if any(_values.is_raw(x) or block_with_raw(x)
                        for x in (v if isinstance(v, (list, tuple)) else [v]))]
        if not asked:
            continue
        token = _parts.written_token(node)
        out = set()
        if token.startswith("DAT:") and _names.take_file_link(dict(params), node.raw.get("file"), token):
            out = {k for k in asked if str(k).lower() in _names.DAT_FILE_LINK_PARAMS}
        op_type = design_type(node)
        if isinstance(op_type, str):
            out |= {e.given for e in entries(_parts.writer_params(node, parts), token, op_type,
                                             node.name, resolve=resolve, strict=False)
                    if e.kind in (NO_LABEL, TWICE, NO_PLACE)}
        names += [f"{node.name}.{k}" for k in asked if k not in out]
    return names


def block_with_raw(item) -> bool:
    """A block of a list of blocks with a field given as ``{"raw": X}``: no value object
    holds one inside it (``param_values.raw_problem``), so its fields are judged."""
    return isinstance(item, dict) and not _values.is_raw(item) \
        and any(_values.is_raw(one) for one in item.values())


def unchecked_sentence(names, most: int = 8) -> Optional[str]:
    """The one entry of ``warnings`` that names them, or None when there is none."""
    if not names:
        return None
    more = f", and {len(names) - most} more" if len(names) > most else ""
    return f"Written unchecked, as asked: {', '.join(names[:most])}{more}."


class Step(NamedTuple):
    """A value that reaches the menu step.

    ``given``       the parameter's name as the design gives it
    ``written``     the name it is written under
    ``value``       the value the menu step gets
    ``expression``  None for a constant. Else the parameter runs on this expression and
                    ``value`` is only the constant written beside it
    """
    given: str
    written: str
    value: Any
    expression: Optional[str]


def design_type(node):
    """The type the name step is asked with for ``node``: the design's own word for it,
    or what its writer takes when the design gives none."""
    if node.is_container:
        return node.raw.get("type", "container")
    if node.is_external:
        return _loaded.LOADED
    return node.raw.get("type", "null")


def menu_step(node, parts, *, own=None, linked=None, resolve=None) -> Iterator[Step]:
    """Every value of ``node`` that reaches the builder's menu step, in the order written.

    ``node`` is a node of ``parts.design`` (``design_parts.settle``). The parameters are
    the ones the writer gets for it (``design_parts.writer_params``; ``own`` and
    ``linked`` are handed on to it), walked as the writer walks them (``entries``). A node
    the build writes no parameter for, or whose type cannot be read, yields nothing; a
    value no build can write is passed over (the build refuses the design on it), and so is
    ``{"raw": X}``, which never gets there."""
    token = _parts.written_token(node)
    op_type = design_type(node)
    if not token or not isinstance(op_type, str):
        return
    params = _parts.writer_params(node, parts, own=own, linked=linked)
    yield from _steps(params, token, op_type, node.name, resolve)


def _steps(params: dict, token: str, op_type: str, owner: str, resolve) -> Iterator[Step]:
    """``menu_step`` for the dictionary the writer gets."""
    for entry in entries(params, token, op_type, owner, resolve=resolve, strict=False):
        if entry.kind == STEP:
            yield Step(entry.given, entry.written, entry.value, entry.expression)
        elif entry.kind == PARTS and not entry.raw:     # each part as its own parameter
            for part in entry.names:
                yield Step(entry.given, part, entry.value, entry.expression)


# ---------------------------------------------------------------------------------------
# The judgement of every value that reaches the menu step (tickets 106 and 107)
# ---------------------------------------------------------------------------------------
MOST_PLACES = 8         # places named in one of the sentences said once for a design
MOST_REFUSED = 20       # refusals a refused build names

_REPAIRS = (_rule.OLD_WORD, _rule.CASE, _rule.LABEL, _rule.LETTERS, _rule.POSITION)
NO_LIST_SAID = "Menu values not checked, no list known: "
NOT_COMPARED_SAID = ("Menu values not checked: the installed KB's menu lists were not compared "
                     "with TouchDesigner. Update the KB to have them checked.")


class Finding(NamedTuple):
    """One value the rule refuses (``severity`` "error") or writes as another word
    ("warning"; also a refusal whose switch in ``menu_rule`` is off, which is written as
    given). Each caller takes the fields its answer has room for."""
    code: str               # menu_rule.NUMBER_CODE or WORD_CODE
    severity: str
    node: str               # the node's name
    path: str               # its place below the root, "c/lfo1"
    operator: str           # the KB entry's name, "LFO CHOP"
    param_given: str        # the parameter as the design names it
    param: str              # its current name in TouchDesigner
    offered: Any            # the value as given
    offered_type: str       # "number" or "text"
    words: tuple            # at most menu_rule.MAX_WORDS of the menu's words
    labels: tuple           # their labels
    total: int              # how many words the menu has
    candidates: tuple       # the word written (a repair), or the likely ones (a refusal)
    rule: str               # how the rule got there (menu_rule's reasons)
    repair: str             # the piece of a design that says the one word, or ""
    td_build: str           # the TouchDesigner build the list is from, as the KB spells it
    message: str

    @property
    def repaired(self) -> bool:
        """The build writes another word than the design gives (not: refuses, or warns)."""
        return self.rule in _REPAIRS

    def as_answer(self) -> dict:
        """The finding for a refused build's ``refused`` list: every field that holds
        something, without the sentence, which stands in the answer's ``message``. What was
        offered is always there: an empty text is a value too, and it is the one refused."""
        return {k: list(v) if isinstance(v, tuple) else v
                for k, v in self._asdict().items()
                if k != "message" and (k == "offered" or v not in ("", ()))}


class Judged(NamedTuple):
    """What ``design_findings`` found in one design."""
    findings: tuple = ()    # in the design's order
    verdicts: dict = {}     # {(place below the root, name given, name written): Verdict}
    notes: tuple = ()       # the sentences said once for the design
    checked: int = 0        # values the rule judged
    total: int = 0          # parameters the build writes from the design

    @property
    def refused(self) -> tuple:
        return tuple(f for f in self.findings if f.severity == "error")

    def verdict(self, path: str, given, written):
        """The verdict on the value the writer is about to send through the menu step, or
        None when the pass did not see it."""
        return self.verdicts.get((path, given, written))

    def refusal(self) -> str:
        """The whole text of a refused build: every refusal, and what share was checked."""
        refused = self.refused
        said = [f.message for f in refused[:MOST_REFUSED]]
        if len(refused) > MOST_REFUSED:
            said.append(f"({len(refused) - MOST_REFUSED} more.)")
        return " ".join(said + [_rule.share_checked(self.checked, self.total)])


class Refused(ValueError):
    """A build stopped on menu values, before it wrote a file. ``refused`` is the list for
    the answer (``Finding.as_answer``), at most ``MOST_REFUSED``."""

    def __init__(self, judged: Judged):
        super().__init__(judged.refusal())
        self.judged = judged
        self.refused = [f.as_answer() for f in judged.refused[:MOST_REFUSED]]


def is_judged(value, expression=None) -> bool:
    """The menu step judges ``value``: a text or a number the parameter holds as a
    constant. True and false are written as on and off, a list as its text, and beside an
    expression the value is only the constant the file keeps for it."""
    return (expression is None and not isinstance(value, bool)
            and isinstance(value, (str, int, float)))


def repair_said(verdict, value, path: str, given) -> str:
    """The line for a value written as another word: the build's ``adjusted`` and
    td_validate's warning."""
    return _rule.repair_line(verdict, value, node=path, param=given)


def _places(places, most: int = MOST_PLACES) -> str:
    more = f" and {len(places) - most} more" if len(places) > most else ""
    return ", ".join(places[:most]) + more


def design_findings(parts, *, resolve=None) -> Optional[Judged]:
    """The judgement of every value of the design (``parts``, ``design_parts.settle``) that
    reaches the menu step: the one both tools read (tickets 106 and 107).

    A value is judged if and only if the writer sends it through the menu step
    (``menu_step``), against the record the KB has for the word and the name the build
    writes (``menu_index``), by ``menu_rule.judge``. Not judged: an expression, true and
    false, a list, ``{"raw": X}`` (which never gets there), a menu TouchDesigner fills
    from the computer it runs on (``machine_filled.is_one``), one that keeps any word, a
    parameter the KB does not know as a menu with a list of words.

    On a list the KB does not mark as compared with TouchDesigner nothing is refused (the
    owner's ruling of 23 December 2026): what follows from the KB's own data is repaired,
    everything else is written as given and named in a note.

    None where the knowledge base cannot be read: no name can be told, so nothing is judged.
    td_validate then says nothing in this stage, and a build writes as it did before the
    check, which ends where it reads the knowledge base itself, with the file's name."""
    from . import machine_filled as _machine    # it reads this module
    index = _menu_index.installed()
    findings, verdicts = [], {}
    no_list, not_compared, misfits = [], [], []
    checked = total = 0
    for node in parts.design.in_design_order():
        token, op_type = _parts.written_token(node), design_type(node)
        if not token or not isinstance(op_type, str):
            continue
        params = _parts.writer_params(node, parts)
        try:
            steps = list(_steps(params, token, op_type, node.name, resolve))
        except OSError:                 # no knowledge base: no name can be read
            return None
        total += len(params)
        for step in steps:
            if not is_judged(step.value, step.expression):
                continue
            found = index.find(token, step.written)
            machine = found is not None and _machine.is_one(found.operator, found.param,
                                                             found.menu)
            verdict = (_rule.Verdict(_rule.NOTHING, _rule.MACHINE) if machine else
                       _rule.judge(found.menu if found else None, step.value,
                                   found.measured if found else True))
            verdicts[(node.rel_path, step.given, step.written)] = verdict
            place = f"{node.rel_path}.{step.written}"
            if verdict.kind == _rule.NOTHING:
                if verdict.why == _rule.NO_LIST:
                    no_list.append(place)
                elif verdict.why == _rule.NOT_MEASURED:
                    misfits.append(place)
                else:
                    continue
            else:
                checked += 1
            if found is not None and not machine and not found.measured \
                    and not _rule.why_silent(found.menu):
                not_compared.append(found.operator)
            if verdict.kind in (_rule.REPAIR, _rule.REFUSE, _rule.WARN):
                findings.append(_finding(node, step, found, verdict, index.td_build))
    notes = []
    if no_list:
        notes.append(f"{NO_LIST_SAID}{_places(no_list)}.")
    if not_compared:
        said = NOT_COMPARED_SAID
        if index.td_build:      # the KB is a compared one: only these operators are not
            names = list(dict.fromkeys(not_compared))
            said = (f"Menu values not checked: the KB's menu lists of {_places(names)} were "
                    f"not compared with TouchDesigner.")
        if misfits:
            said += f" Not among the words the KB lists there: {_places(misfits)}."
        notes.append(said)
    return Judged(tuple(findings), verdicts, tuple(notes), checked, total)


def _finding(node, step, found, verdict, td_build: str) -> Finding:
    words = tuple(str(w) for w in found.menu.get("menuNames") or ())
    labels = tuple(str(x).strip() for x in found.menu.get("menuLabels") or ())
    labels = labels if len(labels) == len(words) else ("",) * len(words)
    number = not isinstance(step.value, str) or step.value.strip().isdecimal()
    if verdict.kind == _rule.REPAIR:
        code = _rule.NUMBER_CODE if number else _rule.WORD_CODE
        message = repair_said(verdict, step.value, node.rel_path, step.given)
        candidates = (verdict.word,)
    else:
        code, candidates = verdict.code, verdict.candidates
        message = _rule.refusal_message(verdict, found.menu, step.value, node=node.rel_path,
                                        operator=found.operator, param=found.param,
                                        build=td_build)
    return Finding(
        code=code, severity="error" if verdict.kind == _rule.REFUSE else "warning",
        node=node.name, path=node.rel_path, operator=found.operator,
        param_given=str(step.given), param=found.param, offered=step.value,
        offered_type="number" if number else "text",
        words=words[:_rule.MAX_WORDS], labels=labels[:_rule.MAX_WORDS], total=len(words),
        candidates=tuple(candidates), rule=verdict.why,
        repair=_rule.to_paste(verdict, found.param), td_build=td_build, message=message)


# An expression that reaches a class through a DAT's module (op('./MyExt').module.MyExt(me),
# me.mod.MyExt.MyExt(me)) gives the extension object itself. One that builds the text names a
# module inside quotes only, which are taken out before the look.
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
_MODULE = re.compile(r"\b(?:module|mod)\b")


def extension_findings(parts, *, resolve=None) -> List[str]:
    """One sentence for each extension of a component that the design (``parts``,
    ``design_parts.settle``) asks for as an expression, ``{"expr": ...}``, that gives the
    object: td_validate and both builders say it in these words, and it is written as asked
    (ticket 246). TouchDesigner does not build the extension from such a one, and does from an
    expression that gives the text (both read on 2025.33550), so nothing is said of that. Nor
    of the text given plainly, which is written as it is (``param_values.is_extension``), and
    nothing at all without a knowledge base, where no name can be read."""
    said = []
    for node in parts.design.walk():
        # only an object holds an expression by name ("expressions" is merged as one)
        if not any(isinstance(v, dict) for v in (node.params_or_none() or {}).values()):
            continue
        try:
            steps = list(menu_step(node, parts, resolve=resolve))
        except OSError:
            return said
        for step in steps:
            if not (step.expression and _values.is_extension(step.given, step.written)
                    and _MODULE.search(_QUOTED.sub("''", str(step.expression)))):
                continue
            said.append(
                f"'{node.name}': parameter '{step.given}' is an expression that gives the "
                f"extension object. TouchDesigner wants the text and runs it itself: from this "
                f"expression the component comes up without its extension, and errors() stays "
                f"empty. Give it as plain text: "
                f"\"{step.given}\": {_short(step.expression, 200)}")
    return said


# --- the size of a TOP (ticket 214) -----------------------------------------------------
# A TOP takes its size from the wire on its first input unless its Output Resolution menu says
# that the two numbers count. A TOP with no wire works from its own numbers: it has their size
# at "useinput", and half of it at "half". The sizes were read of files this build wrote, on
# 2025.33550. Which TOPs work another way is known from when TouchDesigner switches the two
# numbers off (`par.enable`, ticket 220: 93 of the 147 TOPs with the menu, one setting or a
# wire on the first input at a time).
SIZE_MENU, CUSTOM = "outputresolution", "custom"
SIZE = ("resolutionw", "resolutionh")
# The entries that leave the two numbers unused, by word or label (small letters and digits).
# "fit" and "limit" use them, as "custom" does.
_FROM_INPUT = frozenset(("useinput", "eighth", "quarter", "half", "2x", "4x", "8x"))
_FROM_PANEL = frozenset(("parpanel", "parentpanelsize"))
# The numbers are off, and so is the menu, whatever is set: no size of their own (a Null TOP
# has its input's, a Script TOP the one its script gives it).
_NO_SIZE = frozenset("TOP:" + t for t in (
    "analyze", "blobtrack", "cubemap", "depth", "importselect", "in", "null", "opticalflow",
    "out", "pack", "prefiltermap", "renderpass", "renderselect", "script", "spectrum"))
# The file, the CHOP or the TOP a parameter names stands for the wire. The numbers of the two
# select TOPs stay switched on, but the size read was the named TOP's.
_SOURCE_DECIDES = frozenset("TOP:" + t for t in (
    "cacheselect", "chopto", "moviefilein", "opview", "pointfilein", "pointfileselect", "select"))
# Not judged: the numbers of the two Render TOPs are never off, and a POP to TOP's hang on
# another parameter (`layout`).
_NOT_JUDGED = frozenset(("TOP:popto", "TOP:render", "TOP:rendersimple"))

_size_menus: dict = {}          # {token: (the menu's declared default, its value left out)}
_size_menus_from = None         # the KB they were read from


def _size_menu(td_type: str) -> Optional[tuple]:
    """(the declared default of the Output Resolution menu, the value it has in a built file
    that leaves it out: ``starting_values``) of the operator with build token ``td_type``.
    None for one without the menu, and without a KB to ask."""
    global _size_menus, _size_menus_from
    try:
        kb = _names.load_kb()
    except (OSError, ValueError):
        return None
    if _size_menus_from is not kb:
        found: dict = {}
        for op in sorted(kb.get("operators") or [], key=lambda op: not op.get("build_token")):
            for p in op.get("parameters") or []:
                if p.get("code") == SIZE_MENU:
                    start = p.get("starts_at") or {}
                    found.setdefault(_menu_index.entry_key(op),
                                     (p.get("default"), start.get("val", p.get("default"))))
        _size_menus, _size_menus_from = found, kb
    return _size_menus.get(td_type)


def _given_size(params: dict) -> tuple:
    """(the names ``params`` give a size by, the numbers of it they give, the name they give
    the menu by or None). Of two spellings the last counts, as in the file (``given_twice``
    names the other). A list may stand in an object, ``{"value": [64, 32]}``."""
    by, menu = {}, None             # {number: the name that gives it}
    for name, value in params.items():
        code = str(name).lower()
        if is_resolution(name):
            try:
                value = _values.value_and_expr("", name, value)[0]
            except ValueError:      # no value: the build refuses it
                continue
            if isinstance(value, (list, tuple)):
                by.update(dict.fromkeys(SIZE, name))
        elif code in SIZE:
            by[code] = name
        elif "".join(code.split()) == SIZE_MENU:
            menu = name
    return [name for name in params if name in by.values()], set(by), menu


def with_size_menu(params: dict, td_type: str) -> dict:
    """``params``, and the menu at ``custom`` when they give both numbers of a size and no
    menu: what they ask for is that size. ``writer_params`` calls it, so every build does.

    One number alone gets no menu: the other would be the 256 a file starts with, a size the
    design does not ask for (``size_findings`` names it). Nor does an operator without the
    menu, one whose menu is at ``custom`` in every file that leaves it out (Render TOP), or
    one that has no size of its own (Null TOP): the menu would change nothing there."""
    _said, numbers, menu = _given_size(params)
    if menu is not None or len(numbers) < len(SIZE) or td_type in _NO_SIZE:
        return params
    known = _size_menu(td_type)
    return params if known is None or known[0] == CUSTOM else {**params, SIZE_MENU: CUSTOM}


def with_menu_of_a_file(params: dict, td_type: str) -> dict:
    """``params``, read out of a file, as a design gives them: with the menu at its declared
    default where the file leaves it out beside both numbers. A file leaves out what stands at
    its default, so there it says that the TOP keeps its input's size; in a design the same
    two numbers alone ask for the size (``with_size_menu``)."""
    if with_size_menu(params, td_type) is params:       # a build writes no menu either
        return params
    return {**params, SIZE_MENU: _size_menu(td_type)[0]}


def _the_same_once(said: List[tuple], most: int = 5) -> List[str]:
    """One sentence for each thing said, (place, rest) in ``said``, after the places it holds
    for: a design read out of a file can have it many times."""
    places: dict = {}
    for place, rest in said:
        places.setdefault(rest, []).append(f"'{place}'")
    return [", ".join(at[:most]) + (f" and {len(at) - most} more" if len(at) > most else "")
            + f": {rest}" for rest, at in places.items()]


def size_findings(design, wired) -> List[str]:
    """What to say of the TOPs of ``design`` (``design.read``) whose size counts for nothing
    in TouchDesigner, the same thing once with the places of the TOPs. td_validate and both
    builders say it in these words.

    ``wired`` holds the ``id`` of each design object with a wire on its first input
    (``wires.design_wire_problems``): without one the numbers of most TOPs count at any menu
    value but the parent panel's size. A menu that runs on an expression is not judged."""
    said = []
    for node in design.in_design_order():
        token = _parts.written_token(node)
        if node.is_palette or not token.startswith("TOP:") or token in _NOT_JUDGED:
            continue
        params = node.params_or_none() or {}
        names, numbers, menu = _given_size(params)
        if not names:
            continue
        both, source = len(numbers) == len(SIZE), token in _SOURCE_DECIDES
        from_input = source or id(node.raw) in wired
        whose = "its source's size" if source else "the input's size"
        lost = (f"{' and '.join(map(str, names))} "
                f"{'count' if len(names) > 1 else 'counts'} for nothing. ")
        if token in _NO_SIZE:
            said.append((node.rel_path, f"{lost}This type ({token}) has no size of its own: "
                         f"TouchDesigner switches the numbers off there, whatever {SIZE_MENU} "
                         f"is. Give the size to a TOP before or after it."))
            continue
        if menu is None:
            known = _size_menu(token)
            if both or not from_input or known is None or known[1] == CUSTOM:
                continue
            other, = set(SIZE) - numbers
            said.append((node.rel_path, f"{lost}It is one number of a size, so {SIZE_MENU} "
                         f"stays at \"{known[1]}\", and the TOP has {whose}. "
                         f"Give {other} too, or \"resolution\": [width, height]."))
            continue
        try:
            value, expression, _promote = _values.value_and_expr(node.name, menu, params[menu])
        except ValueError:          # no value: the build refuses it
            continue
        word = "".join(c for c in str(value).lower() if c.isalnum())
        if expression or not (word in _FROM_PANEL or (word in _FROM_INPUT and from_input)):
            continue
        whose = "the parent panel's size" if word in _FROM_PANEL else whose
        said.append((node.rel_path,
                     f"{lost}{SIZE_MENU} is \"{value}\", so TouchDesigner works from {whose}. "
                     + (f"For the size given, set {SIZE_MENU} to \"{CUSTOM}\" or leave it out "
                        f"(the build then writes \"{CUSTOM}\")." if both else
                        f"For a size of its own, set {SIZE_MENU} to \"{CUSTOM}\" and give both "
                        f"numbers.")))
    return _the_same_once(said)


# --- plain texts and expressions (ticket 259) -------------------------------------------
# A plain text is written as an expression when Python reads it whole, and on a parameter
# the knowledge base calls a number also when it is no number but Python and more than a
# word (core/param_values.text_kind). The builder asks ``text_expression`` for every plain
# text it writes, in a list too; ``text_findings`` says, in the words of both tools, what it
# decided where the design may have meant something else.
NUMBER_TYPES = ("float", "int")


def takes_number(token, code) -> bool:
    """Whether the KB calls parameter ``code`` of a node whose ``.n`` file starts with
    ``token`` a number. False without a KB, for a parameter it does not know or gives no
    type, and for anything no lookup can read: nothing raises. A field of a later block of
    a sequence (``vec1valuex``, ``const5value``) is asked as block 0's, which is all the KB
    lists (``param_groups.block_zero``)."""
    try:
        index = _menu_index.installed()
        found = index.find(str(token or ""), str(code or ""))
        if not found:
            zero = _groups.block_zero(str(token or ""), str(code or ""))
            found = index.find(str(token or ""), zero) if zero else found
    except Exception:  # noqa: BLE001 -- no KB, or a node no lookup can read
        return False
    return bool(found) and found.menu.get("type") in NUMBER_TYPES


def text_expression(text: str, token, *names, number: Optional[bool] = None) -> Optional[str]:
    """The expression a plain text given for a parameter (``names``: as given, then as
    written) of a node whose ``.n`` file starts with ``token`` is written as, or None for a
    text written as it is. ``number``: whether the parameter takes a number, where the
    caller knows it (an item of a list operator); else the KB is asked of ``names[-1]``."""
    if number is None:
        number = takes_number(token, names[-1]) if names else False
    if not _values.is_expression(text, *names, number=number):
        return None
    return _values.without_equals(text)


def _text_said(owner, pname, value, token, *names, number: Optional[bool] = None
               ) -> Optional[str]:
    """The sentence for one value the build writes (``value_and_expr`` reads it), or None.
    ``number`` as for ``text_expression``."""
    try:
        text, expr, promote = _values.value_and_expr(owner, pname, value)
    except ValueError:
        return None                 # a value no build writes: the build refuses it
    if expr is not None:
        given = value.get("expr") or value.get("expression") or value.get("value")
        if isinstance(given, str) and given != expr and _values.without_equals(given) == expr:
            return _values.text_sentence(owner, pname, given, _values.EQUALS)
        return None
    if not promote or not isinstance(text, str) or _values.never_expression(*names):
        return None
    if number is None:
        number = takes_number(token, names[-1])
    return _values.text_sentence(owner, pname, text, _values.text_kind(text, number))


def _elsewhere_said(node, token) -> List[str]:
    """The sentences for the values the build writes apart from the parameter writer: the
    items of a list operator (``design_parts.writer_items``) and the values of a component's
    own parameters that may be an expression (``custom_pars.expressions_given``)."""
    said = []
    items, params = _parts.writer_items(node, token)
    for code, value in items:
        one = _text_said(node.name, code, value, token, code,
                         number=_item_lists.takes_number(token, params, code))
        said += [one] if one else []
    for code, value in _parts.custom_values(node, token):
        one = _text_said(node.name, code, value, token, code, number=False)
        said += [one] if one else []
    return said


def text_findings(parts, *, resolve=None) -> List[str]:
    """One sentence for each value of the design (``parts``, ``design_parts.settle``) that a
    build writes as a text although it holds a word of an expression or is given for a number,
    or as an expression without the "=" in front of it (``param_values.text_sentence``).
    td_validate and both builders say it in these words (ticket 259). A palette component's
    parameters are not written, and nothing is said of them; a node no lookup can read
    hides no sentence of another."""
    said = []
    for node in parts.design.walk():
        try:
            # a node of the "parent" form, where the reader still keeps that form apart
            form = getattr(node, "parent_form", False)
            token = node.token if form else _parts.written_token(node)
            op_type = design_type(node)
            if (node.is_palette and not form) or not token or not isinstance(op_type, str):
                continue
            params = _parts.writer_params(node, parts)
            for entry in entries(params, token, op_type, node.name, resolve=resolve,
                                 strict=False):
                if entry.kind == STEP:
                    one = _text_said(node.name, entry.given, params[entry.given], token,
                                     entry.given, entry.written)
                    said += [one] if one else []
                elif entry.kind == PARTS and not entry.raw:     # once, under its name
                    one = _text_said(node.name, entry.given, params[entry.given], token,
                                     entry.given, entry.written, *entry.names[:1])
                    said += [one] if one else []
                elif entry.kind in (RESOLUTION, VECTOR, INDEXED):
                    for code, value in zip(component_names(entry.given, entry.value, token)
                                           or (), entry.value):
                        one = _text_said(node.name, code, value, token, code)
                        said += [one] if one else []
            said += _elsewhere_said(node, token)
        except OSError:
            return said
        except Exception:  # noqa: BLE001 -- a node no lookup can read; the others are said
            continue
    return said
