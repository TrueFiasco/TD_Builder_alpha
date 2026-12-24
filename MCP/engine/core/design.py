"""One reading of a builder design: the nodes td_validate checks are the nodes the build writes.

A design is what td_validate checks and td_build_project builds: operators, containers and
wires as JSON. One node can be spelled several ways, and every part of the product that
walks a design has to read the spellings the same way, or td_validate checks a node the
build never writes and misses one it does. This module is that one reading; the builder
(``toe_builder_bridge.py``, ``tox_builder.py``), td_validate (``format_converter.py``) and
the rule modules they share (``wires``, ``node_layout``, ``item_lists``, ``custom_pars``,
``glsl_uniforms``) ask it instead of reading the design's keys themselves.

The spellings, and the rule for each:

  the children of a node                                              ``children``
      ``"operators"``, else ``"network": {"operators": ...}``, else ``"children"``: the
      first of the three that holds anything, never two of them together. Its wires and
      its nested containers likewise (``"connections"`` / ``"containers"``, on the node or
      under ``"network"``).
  a component with children                               ``is_comp_with_children``
      an operator that is a component (``is_comp_type``: the token the builder writes
      for it is ``COMP:...``, however the design spells the type) and lists children is
      written as a container, with those children inside it; an ``external_tox``
      placeholder is not.
  a component described twice                                             ``joined``
      an operator and an entry of ``"containers"`` with the same name at the same level
      are one component: the operator, with the entry's operators, wires and containers
      inside it. A pair that cannot be one node (two types, an operator that is no
      component, two lists of what is inside, one key with two values) is a refusal
      that names both places.
  the ``"parent"`` form                                           ``parent_groups``
      a top-level operator that names a ``"parent"`` sits inside that parent in a
      ``.tox`` build (the parent is the operator of that name, or a container made up
      for it). The ``.toe`` builder does not read ``"parent"``.
  the parameters of a node                                        ``merged_params``
      ``"params"``, ``"parameters"`` over it, then the node's own ``"expressions"`` and
      the expressions listed apart from it (``listed_expressions``: a list at design
      level or on a container). An expression is kept beside the constant value of
      the same name.
  the operator's token                                                    ``token``
      ``core/op_types.resolve``: the first line of the node's ``.n`` file.
  a component's connectors                                        ``connector_key``
      its In ops and its Out ops in TouchDesigner's order: the constant ``connectorder``
      parameter (of the merged parameters), then the name in natural order.

``read(design)`` does all of it once and gives the nodes as a tree, in the order the
builder writes them (``Design.walk``). Nothing here writes to the design: a parameter set
is a copy, a level that holds a component described twice is copied before the two are
joined, and reading or building a design leaves it as it was passed in.
"""
from __future__ import annotations

import difflib
import json
import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import op_types as _op_types
from . import param_values as _values

# The container the top level of a design is written in, in a .toe.
PROJECT_ROOT = "project1"

# Type names the builder has always written as a container when the node lists children,
# whatever family the token resolver finds for them ("window" with no family resolves to
# a TOP). Every other spelling of a component is found by its token (``is_comp_type``).
COMP_TYPES = ("container", "panel", "geo", "geometry", "base", "light", "camera",
              "null_comp", "window", "widget", "field", "button", "slider", "list")

# The keys a node's parameters are read from, in the order they are merged.
PARAM_KEYS = ("params", "parameters", "expressions")
# The keys a node's children can be listed under.
CHILD_KEYS = ("operators", "network", "children")
# The keys that say what is inside a node: its children, their wires, its containers.
INSIDE_KEYS = CHILD_KEYS + ("connections", "containers")
# Keys that only remark on a node. Nothing is written from them.
REMARK_KEYS = ("id", "role", "purpose", "reason", "comment", "comments", "note", "notes",
               "description", "label", "why")


# --------------------------------------------------------------------------------------
# The child rule
# --------------------------------------------------------------------------------------

# The lists a design gives its nodes and wires in. An object with none of them names
# nothing to build.
DESIGN_LISTS = ("operators", "containers", "connections")
# What a build reads at the top of a design and would lose beside the wrapper.
_BESIDE_THE_WRAPPER = DESIGN_LISTS + ("table_data", "expressions")
# Every key td_validate or a build reads at the top of a design. Any other one is named
# (``wrapper_problems``, ``unread_notes``): a misspelt "operators" was an empty design.
TOP_KEYS = _BESIDE_THE_WRAPPER + ("resolution", "project", "standalone", "meta", "format_layer")
# What a canonical file (td_convert's compact form) always has, an empty project's too.
CANONICAL_LISTS = ("string_table", "compressed_nodes")
DESIGN_FORM = ('{"operators": [{"name": "noise1", "type": "noise", "family": "TOP"}], '
               '"connections": []}')
_WRAPPERS_READ = 8  # more wrappers around one design than this are not looked through
# The sentence for a "palette" key at the top of a design, in td_validate and in a build.
PALETTE_AT_THE_TOP = (
    "'palette' is a per-operator field, not a design-level key. "
    "Use {\"operators\": [{\"name\": \"glow\", \"palette\": \"bloom\"}], ...} — "
    "names come from KB/palette_components.json (277 registered components).")
# Keys that look like the name of the file. It is an argument of the build, and none of its
# keys names it (ticket 271).
_FILE_NAME_KEYS = ("project_name", "name")
# What a design may write for a yes and for a no, in any letter case.
_YES, _NO = ("true", "yes", "on", "1"), ("false", "no", "off", "0")


def network_of(design: dict) -> dict:
    """The design itself, taken out of the ``{"network_design": {...}}`` wrapper some
    callers pass, however often it is wrapped (both builders looked through two). One of
    its lists given as ``null`` is one it does not give, so it comes back without that key
    (ticket 207), as a copy: the design passed in is not written to."""
    for _ in range(_WRAPPERS_READ):
        if not (isinstance(design, dict) and isinstance(design.get("network_design"), dict)):
            break
        design = design["network_design"]
    if isinstance(design, dict) and any(design.get(key, "") is None for key in DESIGN_LISTS):
        design = {key: value for key, value in design.items()
                  if value is not None or key not in DESIGN_LISTS}
    return design


def usable_name(value) -> bool:
    """True for a name a build can write and a wire can give: text that is not blank."""
    return isinstance(value, str) and bool(value.strip("/").strip())


def kind_of(value) -> str:
    """What a value of a design is, in the words a sentence uses."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, dict):
        return "an object"
    return type(value).__name__


def near_key(key: str, known) -> Optional[str]:
    """The key of ``known`` that ``key`` is a misspelling of, or None."""
    near = difflib.get_close_matches(key.replace("_", "").lower(),
                                     [k.lower() for k in known], 1, 0.7)
    return next((k for k in sorted(known) if near and k.lower() == near[0]), None)


def _unread(level: dict, known=TOP_KEYS) -> List[str]:
    """The keys at the top of a design that are neither in ``known`` nor a remark. Not
    ``palette``: it is refused in a sentence of its own (``PALETTE_AT_THE_TOP``), and is not
    in ``TOP_KEYS`` either, where it would be offered as the key meant."""
    return [key for key in level if isinstance(key, str) and key not in known
            and key not in REMARK_KEYS and key != "palette" and not key.startswith("_")]


def _with_the_key_meant(level: dict, keys: List[str]) -> str:
    """``"operator" (did you mean "operators"?), "x"``: by the spelling, else by what a list
    holds (wires, or operators)."""
    named = []
    for key in keys:
        if key in _FILE_NAME_KEYS:
            named.append(f'"{key}" (the name of the file is the argument project_name of '
                         f'td_build_project)')
            continue
        near, value = near_key(key, TOP_KEYS), level[key]
        if near is None and isinstance(value, list) and value and isinstance(value[0], dict):
            near = ("connections" if "from" in value[0] and "to" in value[0] else
                    "operators" if "name" in value[0] or "type" in value[0] else None)
        named.append(f'"{key}"' + (f' (did you mean "{near}"?)' if near else ""))
    return ", ".join(named)


def unread_notes(design) -> List[str]:
    """What a design holds at its top that neither td_validate nor a build reads, in one
    sentence, and one for each ``network_design`` wrapper around it that has such a key
    beside the design (ticket 164). A warning in both tools: ``{"operators": [...],
    "connection": [...]}`` was valid and built without its wires. A design that is lost
    whole for such a key is refused (``wrapper_problems``)."""
    notes, level = [], design
    for _ in range(_WRAPPERS_READ):
        if not (isinstance(level, dict) and isinstance(level.get("network_design"), dict)):
            break
        beside = [key for key in _unread(level, ("network_design",))
                  if level[key] or key not in _BESIDE_THE_WRAPPER]
        if beside:
            names = ", ".join(f'"{key}"' for key in beside)
            notes.append(f'Only what is inside "network_design" is read, so what stands beside '
                         f'it has no effect: {names}.')
        level = level["network_design"]
    unread = _unread(level) if isinstance(level, dict) else []
    if unread:
        notes.append(f'At the top of the design, neither td_validate nor a build reads '
                     f'{_with_the_key_meant(level, unread)}, so '
                     f'{"it has" if len(unread) == 1 else "they have"} no effect.')
    return notes


def file_names_held(design) -> List[Tuple[str, str]]:
    """The names a design holds for the file it is to become, with the key of each. No build
    takes one of them (ticket 271): the name is the call's ``project_name``, and a build
    without one makes up a name. ``untitled`` is what td_convert writes for a design that
    has no name."""
    held, level = [], design
    for _ in range(_WRAPPERS_READ):
        if not isinstance(level, dict):
            break
        meta = level.get("meta")
        held += [(f'"{key}"', level.get(key)) for key in (*_FILE_NAME_KEYS, "project")]
        held += [('"project_name" in "meta"', meta.get("project_name")
                  if isinstance(meta, dict) else None)]
        level = level.get("network_design")
    return [(key, name) for key, name in held
            if isinstance(name, str) and name.strip() and name.strip().lower() != "untitled"]


def yes_or_no(value) -> Optional[bool]:
    """``value`` read as a yes or a no, and None when it says neither."""
    if isinstance(value, str):
        word = value.strip().lower()
        return True if word in _YES else False if word in _NO else None
    return bool(value) if isinstance(value, (bool, int, float)) and value in (0, 1) else None


def standalone(network: dict) -> bool:
    """A build of this design puts the text of its DATs into the built file: yes, unless the
    design says no. Left out and ``null`` are the same."""
    given = network.get("standalone")
    return given is None or yes_or_no(given) is not False


def standalone_problems(network: dict) -> List[str]:
    """The refusal of a ``"standalone"`` that says neither yes nor no, in td_validate and in
    both builds (ticket 271). ``"embed"``, an empty text and a list were read as a no, so the
    text went into files beside the project; a 2 was read as a yes."""
    given = network.get("standalone")
    if given is None or yes_or_no(given) is not None:
        return []
    return [f'"standalone" must be true or false, and it is {json.dumps(given, default=str)[:60]}. '
            f'true, as when it is left out, puts the text of every shader, script and table into '
            f'the built file; false links it as files beside it.']


def not_an_object(design) -> str:
    """The sentence for a design that is no object at all (a list, a text, a number)."""
    return f"The design must be an object such as {DESIGN_FORM}; it is {kind_of(design)}."


def is_parsed_file(value) -> bool:
    """A .toe or .tox read into JSON file by file (``core/lossless_json.py``): what
    ``td_fixture_pipeline.py`` writes and ``expand_toe_file`` answers. It is no design."""
    return isinstance(value, dict) and value.get("format_layer") == "lossless"


def canonical_problems(given) -> List[str]:
    """The refusal of what is no canonical file, or an empty list (ticket 274). Its two lists
    were taken for empty ones when they are not there, so a builder design given as canonical
    was a valid empty project whatever it held, and one with wires "a fault in the
    validator". ``FormatConverter.from_canonical`` asks this, for td_validate, td_convert and
    their command lines."""
    if not isinstance(given, dict):
        return [f'A canonical file must be an object with the lists "string_table" and '
                f'"compressed_nodes"; it is {kind_of(given)}.']
    lacks = [key for key in CANONICAL_LISTS if not isinstance(given.get(key), list)]
    if not lacks:
        return []
    if is_parsed_file(given):
        return wrapper_problems(given)
    lists = " and no ".join(f'"{key}"' for key in lacks)
    if len(lacks) == len(CANONICAL_LISTS) and any(
            given.get(key) for key in ("operators", "containers", "network_design")):
        return [f'This is a builder design, not a canonical file (it has no {lists}), and '
                f'nothing of it would be read: give it as "builder".']
    return [f'This is no canonical file, which td_convert writes: it has no {lists}.']


def wrapper_problems(design) -> List[str]:
    """The sentences for a design no build would read whole because of what it is wrapped
    in (ticket 151). Both builders and ``FormatConverter.from_builder`` ask this before
    anything else, so td_validate and a build refuse the same designs in the same words:

      - ``"network_design"`` that is no object;
      - a part of a design (``operators``, ``table_data``, ...) beside ``network_design``:
        only what is inside would be built;
      - a parsed .toe or .tox (``is_parsed_file``). It lists operators, in a form no
        build reads: 44 of 45 tried were refused for a fault that was not theirs, and an
        empty project was built with two operators more (ticket 185);
      - a ``palette`` key where only an operator can have one (ticket 207: td_validate
        called the design valid and the build refused it);
      - an object that holds none of ``operators``, ``containers``, ``connections``, or
        holds them as ``null`` only, which says that they are not given (ticket 207). The
        sentence names the key the design is inside when there is one (``"network"``, the
        name of td_validate's own argument, is the likely one). Both tools called such a
        design valid and built an empty project;
      - a design that lists no operator and no container beside a key nothing reads
        (ticket 164): ``{"operator": [...]}``, or an empty list beside the key the design
        is in. The sentence names that key and the one meant.

    ``{"operators": []}`` is a design that is meant to be empty and is no problem, alone or
    beside a key that is read or remarks (``TOP_KEYS``, ``REMARK_KEYS``). What is no object
    at all is left to the caller, which has its own sentence for it."""
    if not isinstance(design, dict):
        return []
    level = design
    for _ in range(_WRAPPERS_READ):
        if "palette" in level:
            return [PALETTE_AT_THE_TOP]
        if "network_design" not in level:
            break
        inner = level["network_design"]
        if not isinstance(inner, dict):
            return [f'"network_design" must be an object such as {DESIGN_FORM}; '
                    f'it is {kind_of(inner)}.']
        beside = [key for key in _BESIDE_THE_WRAPPER if level.get(key)]
        if beside:
            names = ", ".join(f'"{key}"' for key in beside)
            return [f'The design holds {names} beside "network_design": a build reads only '
                    f'what is inside "network_design", so '
                    f'{"it" if len(beside) == 1 else "they"} would not be built. Put the '
                    'whole design in one place.']
        level = inner
    if is_parsed_file(level):
        return ['This is a parsed .toe or .tox ("format_layer": "lossless"), not a design, '
                'and no build reads it as one. To write the file back as it was, run '
                '"Tools/offline Builder tools/td_build.py" on it with --format lossless.']
    unread = _unread(level)
    if any(level.get(key) is not None for key in DESIGN_LISTS) \
            and (level.get("operators") or level.get("containers") or not unread):
        return []
    inside = [key for key in unread if isinstance(level[key], dict)
              and (any(k in level[key] for k in DESIGN_LISTS) or "network_design" in level[key])]
    if inside:
        return [f'The design is inside "{inside[0]}", a key neither td_validate nor a build '
                f'reads: nothing of it would be built. Pass the design itself, {DESIGN_FORM}.']
    # a list given as null is said to be null; an empty one is no thing the design holds
    held = ", ".join([f'"{key}": null' if value is None else f'"{key}"'
                      for key, value in level.items()
                      if value or value is None or key not in DESIGN_LISTS][:6])
    lists = ('"operators" or "containers"' if level.get("connections") else
             '"operators", "containers" or "connections"')
    return [f'The design lists no {lists} ('
            + (f"it holds {held}" if held else "it is empty") + "): nothing would be built. "
            + (f"Neither td_validate nor a build reads {_with_the_key_meant(level, unread)}. "
               if unread else "")
            + f'Write it as {DESIGN_FORM}; a design that is meant to be empty is '
              '{"operators": []}.']


def children(node: dict) -> Tuple[list, list, list]:
    """(operators, connections, nested containers) of a container, as the builder reads
    them: ``"operators"``, else ``"network": {"operators"}``, else ``"children"``."""
    net = node.get("network", {}) or {}
    ops = node.get("operators", []) or net.get("operators", []) or node.get("children", [])
    conns = node.get("connections", []) or net.get("connections", [])
    nested = node.get("containers", []) or net.get("containers", [])
    return ops or [], conns or [], nested or []


def is_comp_type(op) -> bool:
    """The operator is a component: the token the builder writes for it is ``COMP:...``.

    The token resolver (``core/op_types.resolve``) reads every spelling a design can use:
    ``"base"`` with ``"family": "COMP"``, ``"COMP:base"``, ``"baseCOMP"``, ``"basecomp"``,
    an alias such as ``"geometry"``. The names in ``COMP_TYPES`` and a stated family COMP
    count too, whatever token they get. The container the node is written in plays no
    part: the resolver guesses a family from it only for a type nothing else places, and
    never guesses COMP."""
    if not isinstance(op, dict):
        return False
    kind = op.get("type", "null")
    family = op.get("family")
    lowered = str(kind).lower()
    if (lowered in COMP_TYPES or lowered.startswith("comp:")
            or (family and str(family).upper() == "COMP")):
        return True
    try:
        return _op_types.resolve(kind, "", family).startswith("COMP:")
    except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
        return False


def is_comp_with_children(op) -> bool:
    """A component (``is_comp_type``) that lists children of its own: the builder writes
    it as a container, with the children inside it, unless it is an external_tox
    placeholder. An operator that is not a component is written alone, and what it lists
    under a child key is not written."""
    if not isinstance(op, dict):
        return False
    has_children = op.get("children", []) or op.get("operators", []) or op.get("network", {})
    return bool(has_children and not (op.get("external_tox") or op.get("externaltox"))
                and is_comp_type(op))


# --------------------------------------------------------------------------------------
# A component described twice
# --------------------------------------------------------------------------------------

def _child_lists(node: dict, top: bool):
    """Where ``node`` keeps its operators and its containers, as ``children`` reads them:
    ((holder, key) or None, (holder, key) or None). The top level of a design lists them
    under ``"operators"`` and ``"containers"`` only."""
    net = node.get("network") if not top and isinstance(node.get("network"), dict) else {}
    ops_at = nested_at = None
    if node.get("operators"):
        ops_at = (node, "operators")
    elif net.get("operators"):
        ops_at = (net, "operators")
    elif not top and node.get("children"):
        ops_at = (node, "children")
    if node.get("containers"):
        nested_at = (node, "containers")
    elif net.get("containers"):
        nested_at = (net, "containers")
    return ops_at, nested_at


def _places(network: dict):
    """({id(node object): its place}, {the names from the top level to it: its place}) for
    every node ``network`` lists, as it is written: ``operators[0].operators[2]``,
    ``containers[1].network.operators[0]``; and the places of the entries that are no
    object, which no reader gives a node (ticket 213). Read before ``joined`` takes an entry
    out of a list, so the numbers are the design's own."""
    by_id: Dict[int, str] = {}
    by_names: Dict[tuple, str] = {}
    no_object: List[str] = []

    def level(node, before, names, top=False):
        for at, entry in zip(_child_lists(node, top), (False, True)):
            if at is None or not isinstance(at[0][at[1]], list):
                continue
            via = "" if at[0] is node else "network."
            for idx, child in enumerate(at[0][at[1]]):
                place = f"{before}{via}{at[1]}[{idx}]"
                if not isinstance(child, dict):
                    no_object.append(place)
                    continue
                default = "container" if entry or is_comp_with_children(child) else f"op{idx}"
                inner = names + (str(child.get("name", default)),)
                by_id.setdefault(id(child), place)
                by_names.setdefault(inner, place)
                level(child, place + ".", inner)

    level(network, "", (), top=True)
    return by_id, by_names, no_object


def _lists_inside(node: dict) -> bool:
    ops, conns, nested = children(node)
    return bool(ops or conns or nested)


def _type_readings(node: dict, default: str) -> set:
    """The tokens a node's type can be read as: the one the builder writes, and, for a
    type with the family as a suffix (``geometryCOMP``), the one the family spelling
    gives (``COMP:geo``). With the KB the two are one token (``op_types.grounded_token``
    reads the suffix, ticket 87); without it the builder writes the suffix form as
    ``COMP:geometry``, and an operator the KB does not have yet is read that way too. Two
    descriptions of one component name the same type when a reading of each agrees."""
    kind, family = node.get("type", default), node.get("family")
    out = set()
    try:
        out.add(_op_types.resolve(kind, "", family))
    except Exception:  # noqa: BLE001 -- a type that is not text
        return out
    fam, rest = _op_types.family_suffix(kind)
    if fam and ":" not in str(kind):
        try:
            out.add(_op_types.resolve(rest, "", fam))
        except Exception:  # noqa: BLE001
            pass
    return out


def _one_component(op: dict, entry: dict, at_op: str, at_entry: str):
    """(the operator ``op`` with the inside of the ``containers`` entry ``entry``, None),
    or (None, the sentence that says why the two cannot be one node)."""
    name = op.get("name")
    twice = f"'{name}' is described twice"
    loads = op.get("palette") or op.get("external_tox") or op.get("externaltox")
    try:
        tok = _op_types.resolve(op.get("type", "null"), "", op.get("family"))
    except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
        tok = ""
    if loads:
        return None, (
            f"{twice} and the two cannot be one node: {at_op} loads its inside from "
            f"'{loads}', {at_entry} lists what is inside it. Leave the inside to that "
            f"file, or build the listed operators in a component with a name of its own.")
    if not is_comp_type(op):
        return None, (
            f"{twice} and the two cannot be one node: {at_op} is a {tok or 'node'} and "
            f"cannot hold operators, {at_entry} lists what is inside it. Give one of them "
            f"another name, or make {at_op} a component, e.g. "
            f"\"type\": \"base\", \"family\": \"COMP\".")
    if "type" in entry:
        mine, theirs = _type_readings(op, "null"), _type_readings(entry, "container")
        if not (mine & theirs):
            entry_tok = sorted(theirs)[0] if theirs else repr(entry.get("type"))
            return None, (f"{twice} with two types: {at_op} says {tok}, {at_entry} says "
                          f"{entry_tok}. Give the type once, in {at_op}.")
    elif entry.get("family") and str(entry["family"]).upper() != tok.partition(":")[0]:
        return None, (f"{twice} with two families: {at_op} says {tok}, {at_entry} says "
                      f"family {entry['family']}. Give the type once, in {at_op}.")
    if _lists_inside(op) and _lists_inside(entry):
        return None, (f"{twice} and both descriptions list what is inside it ({at_op} "
                      f"and {at_entry}). List the inside once, in either of them.")
    one = dict(op)
    for key, value in entry.items():
        if key in ("name", "type", "family"):
            continue
        if key in INSIDE_KEYS:
            if value:
                one[key] = value
            continue
        if key in REMARK_KEYS:
            one.setdefault(key, value)
            continue
        if key not in op:
            one[key] = value
            continue
        mine = op[key]
        if mine == value:
            continue
        if key in PARAM_KEYS and isinstance(mine, dict) and isinstance(value, dict):
            clash = sorted(p for p in value if p in mine and mine[p] != value[p])
            if clash:
                p = clash[0]
                return None, (
                    f"{twice} and the two disagree on the parameter '{p}' (\"{key}\"): "
                    f"{at_op} says {mine[p]!r}, {at_entry} says {value[p]!r}. Give it once.")
            one[key] = {**mine, **value}
            continue
        return None, (f"{twice} and the two disagree on \"{key}\": {at_op} says "
                      f"{str(mine)[:80]}, {at_entry} says {str(value)[:80]}. Give it once.")
    return one, None


def joined(network):
    """(``network`` with every component that is described twice read as one, [one
    sentence per pair that cannot be one node]).

    A design may list a component among the operators, with its type and parameters, and
    again, under the same name, among the ``"containers"`` of the same level, for what
    goes inside it. That is one component: the operator, with the entry's operators,
    wires and containers inside it; the entry is not a node of its own. The same at every
    depth. Where the two cannot be one node the pair is left as it is and the sentence
    names both places (``operators[3]`` and ``containers[0]``).

    The design passed in is not written to: a level that holds such a pair is copied and
    everything else is the same object. A design with no pair comes back as it is, so
    ``joined(d)[0] is d``. ``network`` is the design out of its ``network_design``
    wrapper (``network_of``)."""
    problems: List[str] = []

    def level(node, where, top=False):
        if not isinstance(node, dict):
            return node
        ops_at, nested_at = _child_lists(node, top)
        ops = ops_at[0][ops_at[1]] if ops_at else []
        nested = nested_at[0][nested_at[1]] if nested_at else []
        if not isinstance(ops, list) or not isinstance(nested, list):
            return node            # the build names a list that is no list
        ops, changed = list(ops), False
        ops_where = where + ("network." if ops_at and ops_at[0] is not node else "")
        nested_where = where + ("network." if nested_at and nested_at[0] is not node else "")
        ops_key = ops_at[1] if ops_at else "operators"
        by_name: Dict[str, List[int]] = {}
        for i, op in enumerate(ops):
            if isinstance(op, dict) and isinstance(op.get("name"), str):
                by_name.setdefault(op["name"], []).append(i)
        kept = []
        for j, entry in enumerate(nested):
            found = by_name.get(entry.get("name"), []) \
                if isinstance(entry, dict) and isinstance(entry.get("name"), str) else []
            if len(found) != 1:    # no operator of that name (or two: two nodes of one name)
                kept.append((j, entry))
                continue
            i = found[0]
            one, why = _one_component(ops[i], entry, f"{ops_where}{ops_key}[{i}]",
                                      f"{nested_where}containers[{j}]")
            if why:
                problems.append(why)
                kept.append((j, entry))
            else:
                ops[i], changed = one, True
        for i, op in enumerate(ops):
            new = level(op, f"{ops_where}{ops_key}[{i}].")
            if new is not op:
                ops[i], changed = new, True
        new_nested = []
        for j, entry in kept:
            new = level(entry, f"{nested_where}containers[{j}].")
            changed = changed or new is not entry
            new_nested.append(new)
        if not changed:
            return node
        out = dict(node)
        if isinstance(out.get("network"), dict):
            out["network"] = dict(out["network"])

        def put(at, value):
            holder = out if at[0] is node else out["network"]
            holder[at[1]] = value
        if ops_at:
            put(ops_at, ops)
        if nested_at:
            put(nested_at, new_nested)
        return out

    if not isinstance(network, dict):
        return network, problems
    return level(network, "", top=True), problems


# --------------------------------------------------------------------------------------
# The "parent" form (the .tox builder)
# --------------------------------------------------------------------------------------

def parent_name(value) -> str:
    """The parent an operator names: the last part of what it writes
    (``"/project1/geo1"`` and ``"geo1/"`` are ``geo1``). A path of more parts below the top
    level is refused before a build (``parent_path``; ticket 241)."""
    return (parent_path(value) or [""])[-1]


def parent_path(value) -> List[str]:
    """The path below the top level a ``"parent"`` names, split at the slashes:
    ``"geo1"``, ``"/project1/geo1"`` and ``"project1/geo1"`` are ``["geo1"]``, ``"p/q"`` is
    ``["p", "q"]``. A path from ``/`` begins with the top level itself, by a name not known
    here (``project1``, or a ``.tox``'s own name): ``"/p/geo1"`` is ``["geo1"]`` too. The
    ``"parent"`` form puts an operator in a component of the top level only, so a path of
    two parts or more is one the build cannot follow (ticket 241)."""
    text = str(value)
    parts = [p for p in text.split("/") if p]
    if len(parts) > 1 and (text.startswith("/") or parts[0] == PROJECT_ROOT):
        return parts[1:]
    return parts


def uses_parent_form(design) -> bool:
    """A top-level operator of ``design`` names a ``"parent"``: the form only the ``.tox``
    builder reads (it puts the operator inside that parent)."""
    design = network_of(design)
    if not isinstance(design, dict):
        return False
    ops = design.get("operators")
    return isinstance(ops, list) and any(isinstance(op, dict) and op.get("parent") for op in ops)


def parent_groups(network: dict):
    """The top-level operators of a design as the ``.tox`` builder groups them:
    ({parent name: [the operators that name it]}, [the operators that name none],
    {name: operator} of the second list)."""
    parents: Dict[str, list] = {}
    root, named = [], {}
    ops = network.get("operators") or []
    for op in ops if isinstance(ops, list) else []:
        if not isinstance(op, dict):
            continue
        parent = op.get("parent")
        if parent:
            parents.setdefault(parent_name(parent), []).append(op)
        else:
            root.append(op)
            if usable_name(op.get("name")):     # a list or an object cannot be a key
                named[op["name"]] = op
    return parents, root, named


# --------------------------------------------------------------------------------------
# Parameters
# --------------------------------------------------------------------------------------

def merged_params(node: dict, listed: Optional[dict] = None) -> dict:
    """The parameters an operator or container asks for, as a copy: ``params`` (td_convert's
    and td_validate's spelling), ``parameters`` over it, with its own ``expressions``
    ({"sx": "op('null1')['scale']"}) and the ones listed elsewhere in the design
    (``listed``, this node's share of ``listed_expressions``) merged in. An expression is
    kept beside an existing constant value: {"expr": ..., "value": ...}. ``null`` or an
    empty text says that no expression is given: what the design gives beside it stands,
    and with nothing beside it the parameter has no value, which is refused by name
    (ticket 213: it was written as 0).

    ``file`` beside the name of a DAT, as anything but a text, is its parameter ``file``
    (ticket 237: it was dropped); one given under ``parameters`` stays. A text there is
    ``param_names.take_file_link``'s.

    Raises ValueError, with the sentence the build fails with, when one of the keys holds
    something that is not an object of parameter names."""
    out: Dict[str, Any] = {}
    for key in PARAM_KEYS + ("listed",):
        got = listed if key == "listed" else node.get(key)
        if not got or (key == "expressions" and isinstance(got, (list, tuple))):
            continue      # a list was read by listed_expressions
        if not isinstance(got, dict):
            raise ValueError(
                f"'{node.get('name')}': \"{key}\" must be an object of parameter names, e.g. "
                + ('{"tx": "absTime.seconds"}' if key == "expressions" else '{"period": 2}')
                + f"; got {type(got).__name__}.")
        if key not in ("expressions", "listed"):
            out.update(got)
            continue
        for pname, expr in got.items():
            if expr is None or expr == "":
                out.setdefault(pname, {"expr": expr})
                continue
            old = out.get(pname, 0)
            # an existing constant value is kept beside the expression
            out[pname] = (dict(old, expr=expr) if isinstance(old, dict)
                          else {"expr": expr, "value": old})
    own = node.get("file")
    if not (own is None or own is False or isinstance(own, str)) and is_dat(node) \
            and not any(str(k).lower() == "file" for k in out):
        out["file"] = own
    return out


def is_dat(node: dict) -> bool:
    """The build writes ``node``, an operator of a design, as a DAT."""
    try:
        return not (node.get("palette") or node.get("external_tox") or node.get("externaltox")) \
            and token(node).startswith("DAT:")
    except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
        return False


def value_of(params: dict, code: str, codes: Optional[dict] = None):
    """What ``params`` (``merged_params``) gives for the built-in parameter ``code``, which
    the builder looks for itself, or None: the build writes a name in any letter case as
    the parameter it is (ticket 156). Given more than once, the last one counts.

    ``codes`` is the parameter each name is written as (``param_names.codes_given``), for a
    parameter whose label is another word: "pixelshader" is ``pixeldat`` (ticket 172)."""
    got = None
    for name, value in params.items():
        if (codes or {}).get(name, str(name).lower()) == code:
            got = value
    return got


def listed_expressions(network: dict, roots=(PROJECT_ROOT,)) -> Tuple[Dict[int, dict], List[str]]:
    """Every expression listed apart from its operator, handed to that operator:
    ({id(node): {parameter: expression}}, [one sentence per entry that had no effect]).

    The list may stand at design level or on a container. An entry is what the designer
    expert writes, {"operator": "viz/level1", "param": "opacity", "expression": "..."}, or
    {"parameter": "viz/level1/opacity", "expression": "..."}; at design level an object
    {"viz/level1/opacity": "..."} is read the same. ``roots`` are the names the top level
    may be called in a path (``project1``, the name of the built file). ``merged_params``
    merges a node's share like the node's own ``expressions``."""
    by_node: Dict[int, dict] = {}
    problems: List[str] = []
    at: Dict[str, dict] = {}
    lists = [("", network.get("expressions"))]
    by_parent: Dict[str, list] = {}   # name -> its operators in the flat "parent" form

    def walk(nodes, scope):
        for n in nodes or []:
            if not isinstance(n, dict) or not n.get("name"):
                continue
            parent = str(n.get("parent") or "").strip("/") if not scope else ""
            path = "/".join(p for p in (scope, parent, str(n["name"]).strip("/")) if p)
            at[path] = n
            if parent:
                by_parent.setdefault(str(n["name"]), []).append(n)
            if isinstance(n.get("expressions"), (list, tuple)):
                lists.append((path, n["expressions"]))
            ops, _, nested = children(n)
            walk(list(ops) + list(nested), path)

    walk(list(network.get("operators") or []) + list(network.get("containers") or []), "")

    def find(scope, path):
        segs = [p for p in str(path).split("/") if p]
        whole = "/".join(segs)
        if scope and f"{scope}/{whole}" in at:
            return at[f"{scope}/{whole}"]
        # the full path, with or without the project's own root in front; a list on a
        # container speaks of that container only
        for full in (whole, "/".join(segs[1:]) if segs and segs[0] in roots else ""):
            if full in at and (not scope or f"{full}/".startswith(f"{scope}/")):
                return at[full]
        flat = by_parent.get(whole, []) if not scope else []
        return flat[0] if len(flat) == 1 else None

    for scope, entries in lists:
        if isinstance(entries, dict):      # design level {"viz/level1/opacity": "..."}
            entries = [{"parameter": k, "expression": v} for k, v in entries.items()]
        for e in entries or []:
            node = par = expr = None
            if isinstance(e, dict):
                expr = e.get("expression") or e.get("expr")
                par, path = e.get("param") or e.get("parameter"), e.get("operator") or e.get("op")
                if isinstance(par, str) and not path:
                    path, par = par.rpartition("/")[::2]
                node = find(scope, path) if path else at.get(scope)
            if node is None or not isinstance(par, str) or not par or not isinstance(expr, str):
                problems.append(
                    f"expression {str(e)[:160]} had no effect: "
                    + ("no operator of the design has that path."
                       if isinstance(e, dict) and par and isinstance(expr, str) else
                       "it cannot be read.")
                    + ' Write {"operator": "viz/level1", "param": "opacity", "expression": "..."}.')
                if node is not None and isinstance(par, str) and par and not expr \
                        and any(e.get(key, 0) in (None, "") for key in ("expression", "expr")):
                    by_node.setdefault(id(node), {}).setdefault(par, None)
                continue
            by_node.setdefault(id(node), {})[par] = expr
    return by_node, problems


# --------------------------------------------------------------------------------------
# The operator token
# --------------------------------------------------------------------------------------

def token(node: dict, container_path: str = PROJECT_ROOT, as_container: bool = False) -> str:
    """The token the builder writes for a node in the container at ``container_path``
    (``core/op_types.resolve``): its ``type`` and ``family``, the type ``"container"`` for
    a node written as a container that gives none, ``"null"`` for an operator that gives
    none. Quiet. Raises what the resolver raises on a type it cannot read (a type that is
    not text); ``Node.token`` gives "" for such a node."""
    return _op_types.resolve(node.get("type", "container" if as_container else "null"),
                             container_path, node.get("family"))


def base_type(node: dict, container_path: str = PROJECT_ROOT) -> str:
    """The part of a node's token after the family (``"in"`` for an In TOP however the
    design spells it), or "" when its type cannot be read."""
    try:
        return token(node, container_path).partition(":")[2]
    except Exception:  # noqa: BLE001 -- a type that is not text
        return ""


# --------------------------------------------------------------------------------------
# Connector order
# --------------------------------------------------------------------------------------

def whole_number(value) -> Tuple[Optional[int], bool]:
    """(number, ok): a whole number 0 or more, as an int, a whole float or a digit string."""
    if value is None:
        return None, True
    if isinstance(value, bool):
        return None, False
    if isinstance(value, int):
        return (value, True) if value >= 0 else (None, False)
    if isinstance(value, float):
        return (int(value), True) if value.is_integer() and value >= 0 else (None, False)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip()), True
    return None, False


def natural_key(name) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(name))]


def connector_key(op: dict, listed: Optional[dict] = None, name=None) -> tuple:
    """Where an In / Out op sits among its component's connectors: its constant
    ``connectorder`` parameter (0 when not set, or set by an expression), then its name
    in natural order. The parameter is read from the merged set (``merged_params``), the
    one the builder writes; ``name`` stands in for a node that gives none."""
    try:
        params = merged_params(op, listed)
    except ValueError:
        params = {}
    order = _values.plain(value_of(params, "connectorder"))
    if isinstance(order, dict):
        order = order.get("value", 0) if not (order.get("expr") or order.get("expression")) else 0
    n, ok = whole_number(order)
    if not ok:
        try:
            n = float(order)
        except (TypeError, ValueError):
            n = 0
    return (n or 0, natural_key(op.get("name", "") if name is None else name))


def connectors(component: dict, listed: Optional[Dict[int, dict]] = None,
               as_listed: bool = False):
    """The In ops and the Out ops directly inside a component the design defines, each in
    connector order: ([{"name", "family", "node"}, ...], [...]). An In / Out op is an
    ordinary operator whose token is ``<FAMILY>:in`` / ``<FAMILY>:out``, however the
    design spells its type; a component, a palette or an external .tox inside it is not
    one. ``listed`` is the whole map ``listed_expressions`` gives. ``as_listed``: those with
    the same ``connectorder`` in the order of the list, where TouchDesigner goes by name."""
    name = str(component.get("name", "container"))
    ops = children(component)[0]
    ins, outs = [], []
    for idx, o in enumerate(ops if isinstance(ops, list) else []):
        if (not isinstance(o, dict) or is_comp_with_children(o) or o.get("palette")
                or o.get("external_tox") or o.get("externaltox")):
            continue
        try:
            family, _, base = _op_types.resolve(
                str(o.get("type", "null")), name, o.get("family")).partition(":")
        except Exception:  # noqa: BLE001 -- a type the resolver cannot read is no connector
            continue
        if base in ("in", "out"):
            (ins if base == "in" else outs).append(
                {"name": o.get("name", f"op{idx}"), "family": family, "node": o})

    def key(entry):
        at = connector_key(entry["node"], (listed or {}).get(id(entry["node"])),
                           entry["name"])
        return at[:1] if as_listed else at
    return sorted(ins, key=key), sorted(outs, key=key)


# --------------------------------------------------------------------------------------
# The node tree
# --------------------------------------------------------------------------------------

class Node:
    """One node of a design as the builder writes it.

    ``raw``         the design's own object for it (never written to; ``{}`` for a parent
                    container made up for a ``"parent"`` nobody defines)
    ``name``        its name, as text (when it gives none: ``op<index>``, or ``container``
                    for a node the container writer writes)
    ``scope``       the names of the containers above it, below the root: ``()`` at the top
    ``index``       its place in the list it stands in
    ``kind``        ``"operator"`` (listed among operators), ``"container"`` (listed among
                    containers) or ``"parent"`` (made up for the ``"parent"`` form)
    ``holds``       it is written as a container with children inside it
    ``parent_form`` it is a parent some top-level operator names (the ``.tox`` reading)
    ``operators`` / ``containers``   its children, in the order they are written
    ``connections`` the wires listed in it
    """
    __slots__ = ("design", "raw", "name", "scope", "index", "kind", "holds", "parent_form",
                 "operators", "containers", "connections", "_token")

    def __init__(self, design, raw, name, scope, index, kind, holds, parent_form=False):
        self.design = design
        self.raw = raw
        self.name = str(name)
        self.scope = tuple(scope)
        self.index = index
        self.kind = kind
        self.holds = holds
        self.parent_form = parent_form   # a parent some operator names (.tox reading)
        self.operators: List[Node] = []
        self.containers: List[Node] = []
        self.connections: list = []
        self._token = None

    def __repr__(self):
        return f"<Node {self.path} {self.kind}{' +children' if self.holds else ''}>"

    @property
    def path(self) -> str:
        """Its path from the root the design is written in: ``project1/outer/name``."""
        return "/".join((self.design.root,) + self.scope + (self.name,))

    @property
    def rel_path(self) -> str:
        """Its path below the root: ``outer/name``."""
        return "/".join(self.scope + (self.name,))

    @property
    def container_path(self) -> str:
        """The path of the container it is written in."""
        return "/".join((self.design.root,) + self.scope)

    @property
    def is_container(self) -> bool:
        """It is written by the container writer: a design container, an operator that
        is a component with children, or a parent of the ``"parent"`` form."""
        return (self.kind != "operator" or self.parent_form
                or is_comp_with_children(self.raw))

    @property
    def is_palette(self) -> bool:
        return bool(self.raw.get("palette"))

    @property
    def is_external(self) -> bool:
        return bool(self.raw.get("external_tox") or self.raw.get("externaltox"))

    @property
    def listed(self) -> dict:
        """Its share of the expressions listed apart from the nodes."""
        return self.design.listed.get(id(self.raw)) or {}

    @property
    def params(self) -> dict:
        """Its merged parameters (``merged_params``), a fresh copy each time. Raises
        ValueError when a parameter key does not hold an object."""
        return merged_params(self.raw, self.listed)

    def params_or_none(self) -> Optional[dict]:
        """``params``, or None when a parameter key does not hold an object (the build
        refuses such a design; a check that only gives advice skips the node)."""
        try:
            return self.params
        except ValueError:
            return None

    @property
    def token(self) -> str:
        """The token the builder writes for it, or "" when its type cannot be read."""
        if self._token is None:
            try:
                if self.kind == "parent":
                    self._token = "COMP:base"
                elif self.parent_form:     # the .tox builder: a base COMP unless it says
                    self._token = _op_types.resolve(
                        self.raw.get("type", "base"), self.container_path,
                        self.raw.get("family", "COMP"))
                else:
                    self._token = token(self.raw, self.container_path, self.is_container)
            except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
                self._token = ""
        return self._token

    @property
    def family(self) -> str:
        """The family of its token (``"TOP"``), or ""."""
        return self.token.partition(":")[0]

    @property
    def base(self) -> str:
        """Its token without the family (``"glsl"``), or ""."""
        return self.token.partition(":")[2]

    def children(self) -> List["Node"]:
        """Its children in the order they are written: operators, then containers."""
        return self.operators + self.containers

    def walk(self) -> Iterator["Node"]:
        """The node, then everything inside it, in the order the builder writes them."""
        yield self
        for child in self.children():
            yield from child.walk()


class Design:
    """A design read once (``read``).

    ``network``   the design object (out of its ``network_design`` wrapper)
    ``root``      the path its top level is written in
    ``as_tox``    read as the ``.tox`` builder reads it (the ``"parent"`` form)
    ``top``       the top-level nodes, in the order they are written
    ``connections``  the wires listed at the top level
    ``listed``    {id(node object): {parameter: expression}} (``listed_expressions``)
    ``problems``  one sentence per listed expression that had no effect
    ``described_twice``  one sentence per component the design describes twice in a way
                  that cannot be one node (``joined``); td_validate and the builds
                  refuse such a design

    ``network`` is the design with every component that is described twice joined
    (``joined``): the object passed to ``read`` when it holds no such pair.
    """

    def __init__(self, network, root, as_tox):
        self.network = network
        self.given = network          # before ``joined``: what ``place_of`` counts in
        self._place = None
        self.root = root
        self.as_tox = as_tox
        self.top: List[Node] = []
        self.connections: list = []
        self.listed: Dict[int, dict] = {}
        self.problems: List[str] = []
        self.described_twice: List[str] = []
        self._order: List[Node] = []
        self._by_id: Dict[int, Node] = {}

    def walk(self) -> Iterator[Node]:
        """Every node, in the order the builder writes them. A ``.toe``: each container
        with everything in it, then the operators. A ``.tox``: the parents some operator
        names, the other operators, the children inside their parents, the containers."""
        return iter(self._order)

    def in_design_order(self) -> Iterator[Node]:
        """Every node, the top-level operators before the top-level containers (the order
        a design lists them, and the order td_validate reports in); below the top level,
        and for the ``.tox`` reading, the same as ``walk``."""
        if self.as_tox:
            return iter(self._order)
        tops = ([n for n in self.top if n.kind == "operator"]
                + [n for n in self.top if n.kind != "operator"])
        return (node for top in tops for node in top.walk())

    def node_of(self, raw) -> Optional[Node]:
        """The node read from this object of the design, or None."""
        return self._by_id.get(id(raw))

    def place_of(self, node) -> str:
        """Where the design lists the node, as a sentence names it:
        ``operators[0].operators[2]``. A component described twice is at its operator. A
        parent nobody describes (the ``"parent"`` form) has no place: "" """
        by_id, by_names, _ = self._read_places()
        return by_id.get(id(node.raw)) or by_names.get(node.scope + (node.name,), "")

    def no_object_places(self) -> List[str]:
        """Where the design lists something that is no object among its operators or
        containers, at any depth: such an entry is no node."""
        return self._read_places()[2]

    def _read_places(self):
        if self._place is None:
            self._place = _places(self.given) if isinstance(self.given, dict) else ({}, {}, [])
        return self._place

    def scopes(self) -> Dict[tuple, List[Node]]:
        """{scope: its nodes in the order they are written}; ``()`` is the top level."""
        out: Dict[tuple, List[Node]] = {}
        for node in self._order:
            out.setdefault(node.scope, []).append(node)
        return out


def counted(design, *, as_tox: bool = False) -> Tuple[int, int]:
    """(the operators, the wires) a design lists, at any depth: what a build's answer and the
    report of td_validate.py count. A ``containers`` entry is not counted itself."""
    tree = read(design, as_tox=as_tox)
    nodes = list(tree.walk())
    return (sum(1 for node in nodes if node.kind == "operator"),
            sum(1 for level in (tree, *nodes) for wire in level.connections
                if isinstance(wire, dict)))


def read(design, *, as_tox: bool = False, root: str = PROJECT_ROOT, roots=None) -> Design:
    """Read ``design`` once. ``as_tox`` reads it as the ``.tox`` builder does: an operator
    that names a ``"parent"`` sits inside that parent, and operators are written before
    containers. ``root`` is the path the top level is written in; ``roots`` are the names
    a listed expression may call the top level (``project1`` and ``root`` when left out).
    Anything that is not an object is left out, as every reader of a design skips it."""
    network = network_of(design)
    if not isinstance(network, dict):
        return Design({}, root, as_tox)
    given = network
    try:
        network, twice = joined(network)
    except Exception:  # noqa: BLE001 -- lists that cannot be walked; the build names them
        twice = []
    out = Design(network, root, as_tox)
    out.given = given
    out.described_twice = twice
    try:
        out.listed, out.problems = listed_expressions(
            network, tuple(roots) if roots else tuple({PROJECT_ROOT, root.split("/")[0]}))
    except Exception:  # noqa: BLE001 -- lists that cannot be walked; the build names them
        out.listed, out.problems = {}, []

    def remember(node):
        out._by_id.setdefault(id(node.raw), node)
        return node

    def make(raw, scope, index, kind):
        """The node of ``raw`` and, when it is written as a container, its tree."""
        # the container writer names a node "container", the operator writer op<index>
        as_container = kind == "container" or is_comp_with_children(raw)
        default = "container" if as_container else f"op{index}"
        holds = as_container and not raw.get("palette")
        node = remember(Node(out, raw, raw.get("name", default), scope, index, kind, holds))
        if holds:
            fill(node, *children(raw))
        return node

    def fill(node, ops, conns, nested):
        inner = node.scope + (node.name,)
        node.connections = conns if isinstance(conns, list) else []
        for idx, op in enumerate(ops if isinstance(ops, list) else []):
            if isinstance(op, dict):
                node.operators.append(make(op, inner, idx, "operator"))
        for idx, c in enumerate(nested if isinstance(nested, list) else []):
            if isinstance(c, dict):
                node.containers.append(make(c, inner, idx, "container"))

    def listed_under(key):
        got = network.get(key)
        return got if isinstance(got, list) else []

    conns = network.get("connections")
    out.connections = conns if isinstance(conns, list) else []
    if as_tox:
        parents, root_ops, named = parent_groups(network)
        made: Dict[str, Node] = {}
        late: List[Node] = []
        for parent, members in parents.items():        # each parent's own node file
            raw = named.get(parent)
            node = remember(Node(out, raw if raw is not None else {}, parent, (), len(made),
                                 "operator" if raw is not None else "parent", True, True))
            made[parent] = node
            out.top.append(node)
            out._order.append(node)
        for idx, op in enumerate(root_ops):            # the other top-level operators
            if not usable_name(op.get("name")) or op["name"] not in parents:
                node = make(op, (), idx, "operator")
                out.top.append(node)
                out._order.extend(node.walk())
        for parent, members in parents.items():        # the children, inside their parents
            node = made[parent]
            for idx, op in enumerate(members):
                child = make(op, (parent,), idx, "operator")
                node.operators.append(child)
                out._order.extend(child.walk())
        for idx, c in enumerate(listed_under("containers")):
            if isinstance(c, dict):
                late.append(make(c, (), idx, "container"))
        for node in late:
            out.top.append(node)
            out._order.extend(node.walk())
        return out
    for idx, c in enumerate(listed_under("containers")):
        if isinstance(c, dict):
            out.top.append(make(c, (), idx, "container"))
    for idx, op in enumerate(listed_under("operators")):
        if isinstance(op, dict):
            out.top.append(make(op, (), idx, "operator"))
    for node in out.top:
        out._order.extend(node.walk())
    return out
