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
  the ``"parent"`` form                                                  ``folded``
      a node of the top level that names a ``"parent"`` sits inside that component, in a
      ``.toe`` and in a ``.tox``: the node of that name or path, in any list of the design,
      beside what the component lists itself, or a Base COMP made up for a name the design
      does not describe. ``"/project1"`` and the name of the built file are the top level.
      A wire between two nodes that end up side by side goes where they are.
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
builder writes them (``Design.walk``); ``Design.network`` is the design as it is built,
with every node where it is written. Nothing here writes to the design: a parameter set
is a copy, a node that is joined, moved or given something is copied first
(``Design.own`` knows which object of the design a copy stands for), and reading or
building a design leaves it as it was passed in.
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
# The keys a wire gives its two ends under (core/wires.py reads the wires).
WIRE_SOURCE_KEYS = ("from", "source")
WIRE_TARGET_KEYS = ("to", "target")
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
TOP_KEYS = _BESIDE_THE_WRAPPER + ("resolution", "project", "standalone", "keep_helpers", "meta",
                                    "format_layer")
# The keys that give a component its custom parameters (core/custom_pars.py).
CUSTOM_KEYS = ("customPars", "custom_pars", "customPages")
# Keys only an operator has: at the top of a design they are not a misspelling of another.
_OF_AN_OPERATOR = ("parameters", "params", "type", "family", "flags", "uniforms", "inputs")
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


def truthy(value) -> bool:
    """A design toggle as true or false: ``true``, 1, "on", "true", "1" and "yes" are on."""
    if isinstance(value, str):
        return value.strip().lower() in ("on", "true", "1", "yes")
    return bool(value)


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
    in ``TOP_KEYS`` either, where it would be offered as the key meant. Nor the keys of a
    component's custom parameters, refused as well (``component_at_the_top``)."""
    return [key for key in level if isinstance(key, str) and key not in known
            and key not in REMARK_KEYS and key != "palette" and not key.startswith("_")
            and not (key in CUSTOM_KEYS and level[key])]


def component_at_the_top(level: dict) -> Optional[str]:
    """The sentence for a design that is itself a component with custom parameters, or None
    (ticket 258): the form the designer's guide printed. The operators in it were built, and
    the component, its controls and their values were not."""
    key = next((k for k in CUSTOM_KEYS if level.get(k)), None)
    if key is None:
        return None
    said = {k: level[k] for k in ("name", "type") if isinstance(level.get(k), str)}
    said = {"name": "controls", "type": "base", **said, "family": "COMP"}
    head = ", ".join(f'"{k}": {json.dumps(v, ensure_ascii=False)}' for k, v in said.items())
    more = "".join(f', "{k}": ...' for k in ("parameters", "params", "operators", "connections")
                   if level.get(k))
    return (f'"{key}" at the top of the design has no component to stand on: a build would '
            f'lose the controls it declares and their values. Only a component has custom '
            f'parameters. Give the component as one of the "operators", with everything that '
            f'belongs to it inside: {{"operators": [{{{head}, "{key}": [...]{more}}}]}}.')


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
        if key in _OF_AN_OPERATOR:
            near = None
        elif near is None and isinstance(value, list) and value and isinstance(value[0], dict):
            near = ("connections" if "from" in value[0] and "to" in value[0] else
                    "operators" if "name" in value[0] or "type" in value[0] else None)
        named.append(f'"{key}"' + (f' (did you mean "{near}"?)' if near else ""))
    return ", ".join(named)


def _belongs_on_an_operator(unread: List[str]) -> str:
    theirs = [f'"{key}"' for key in unread if key in ("parameters", "params")]
    return (f' {", ".join(theirs)} belong{"s" if len(theirs) == 1 else ""} on an operator, one '
            f'of the "operators".' if theirs else "")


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
                     f'{"it has" if len(unread) == 1 else "they have"} no effect.'
                     + _belongs_on_an_operator(unread))
    return notes


# The sentence for a design that gives the size of a project and is not built as one.
SIZE_OF_A_TOE = (
    '"resolution" at the top of the design is the size of a .toe\'s project and has no effect '
    'in a .tox. For a component of that size, put the operators into a Container COMP and give '
    'it the parameters "w" and "h".')
_A_SIZE = re.compile(r"\d+(\.\d+)?")


def size_problem(network: dict) -> Optional[str]:
    """The sentence for a ``"resolution"`` at the top of a design that is not two numbers, or
    None (ticket 283). The .toe build took the first two things it held: ``"1920x1080"``
    gave a project 1 wide and 9 high, and ``null`` ended the build in an internal error.
    A number may be given as a text. What stands after two numbers is left out, as before:
    ``size_notes`` says so."""
    if "resolution" not in network:
        return None
    given = network["resolution"]

    def size(one) -> bool:
        if isinstance(one, str):
            return bool(_A_SIZE.fullmatch(one)) and float(one) > 0
        return (isinstance(one, (int, float)) and not isinstance(one, bool)
                and 0 < one < float("inf"))

    if isinstance(given, (list, tuple)) and len(given) > 1 and all(map(size, given[:2])):
        return None
    shown = "null" if given is None else kind_of(given) if isinstance(given, dict) else repr(given)
    return (f'"resolution" at the top of the design is '
            f'{shown if len(shown) <= 60 else shown[:57] + "..."}. It is the size of a .toe\'s '
            f'project, its width and its height: "resolution": [1920, 1080]. Without the key a '
            f'project has that size.')


def size_notes(network: dict, toe: Optional[bool]) -> List[str]:
    """What a ``"resolution"`` a build can use does not do: a sentence each, a warning in both
    tools. ``toe``: the built file is a .toe, False for a .tox, None when it is not known."""
    given = network.get("resolution")
    if given is None:
        return []
    notes = [] if toe else [SIZE_OF_A_TOE]
    if toe is not False and len(given) > 2:
        notes.append(
            f'"resolution" at the top of the design holds {len(given)} values. A project has two, '
            f'its width and its height; the rest is left out. Write "resolution": '
            f'[{given[0]}, {given[1]}].')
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


# Which DATs a build links to a file beside the built one when the design does not say
# ``"standalone"``. THE ONE PLACE for the default (owner ruling of 26 December 2026, ticket
# 336: the text is embedded AND linked). Every build puts the text inside the built file; this
# decides only about the file beside it.
#   "named"   a Text, Table or Execute DAT for which the design names a "file"
#   "helper"  the shader, script and table DATs a build docks to an operator, where the design
#             gives one a text: the build names their files (``design_parts.linked_name``). One
#             that holds only its default text gets no file in any build (owner ruling)
# An empty set is a default of one file. A Text or Table DAT of the design with a text and no
# "file" gets none in any build: nobody has named one.
LINKED_BY_DEFAULT = frozenset(("named", "helper"))


def linked(network: dict, kind: str) -> bool:
    """A build of this design links the DATs of ``kind`` (``LINKED_BY_DEFAULT``) to files
    beside the built one: with ``"standalone": false`` all of them, with ``true`` none. Left
    out and ``null`` are the same."""
    given = network.get("standalone")
    return kind in LINKED_BY_DEFAULT if given is None else yes_or_no(given) is False


def standalone(network: dict) -> bool:
    """A build of this design is one file, with nothing beside it that it links."""
    return not (linked(network, "named") or linked(network, "helper"))


def standalone_problems(network: dict) -> List[str]:
    """The refusal of a ``"standalone"`` that says neither yes nor no, in td_validate and in
    both builds (ticket 271). ``"embed"``, an empty text and a list were read as a no, so the
    text went into files beside the project; a 2 was read as a yes."""
    given = network.get("standalone")
    if given is None or yes_or_no(given) is not None:
        return []
    return [f'"standalone" must be true or false, and it is {json.dumps(given, default=str)[:60]}. '
            f'true puts the text of every shader, script and table into the built file alone; '
            f'false links it to files beside that one as well.']


def not_an_object(design) -> str:
    """The sentence for a design that is no object at all (a list, a text, a number)."""
    return f"The design must be an object such as {DESIGN_FORM}; it is {kind_of(design)}."


def is_parsed_file(value) -> bool:
    """A .toe or .tox read into JSON file by file (``core/lossless_json.py``): what
    ``td_fixture_pipeline.py`` writes and ``expand_toe_file`` answers. It is no design."""
    return isinstance(value, dict) and value.get("format_layer") == "lossless"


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
      - custom parameters at the top, where only a component can have them (ticket 258;
        ``component_at_the_top``);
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
        component = component_at_the_top(level)
        if component:
            return [component]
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
    net = node.get("network")
    net = net if isinstance(net, dict) else {}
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
    """A component (``is_comp_type``) that lists children of its own, operators or nested
    ``containers``: the builder writes it as a container, with the children inside it,
    unless it is an external_tox placeholder. An operator that is not a component is
    written alone, and what it lists under a child key is not written."""
    if not isinstance(op, dict):
        return False
    has_children = (op.get("children", []) or op.get("operators", [])
                    or op.get("network", {}) or op.get("containers", []))
    return bool(has_children and not (op.get("external_tox") or op.get("externaltox"))
                and is_comp_type(op))


# --------------------------------------------------------------------------------------
# Copies: what is read in place of an object of the design
# --------------------------------------------------------------------------------------

def with_lists(node: dict, top: bool, ops: list, nested: list, copies: dict) -> dict:
    """A copy of ``node`` with ``ops`` and ``nested`` in the places ``children`` reads
    its operators and its containers from. ``copies`` receives what it stands for."""
    ops_at, nested_at = child_lists(node, top)
    out = dict(node)
    if isinstance(out.get("network"), dict):
        out["network"] = dict(out["network"])
    for at, key, value in ((ops_at, "operators", ops), (nested_at, "containers", nested)):
        if at:
            (out if at[0] is node else out["network"])[at[1]] = value
        elif value:
            out[key] = value
    copies[id(out)] = (out, node)
    return out


def replaced(network, new: Dict[int, dict], copies: dict):
    """``network`` with ``new[id(node)]`` in the place of each node that has one, at any
    depth. Every level above such a node is a copy; ``copies`` receives what each copy
    stands for."""
    def level(node, top=False):
        ops_at, nested_at = child_lists(node, top)
        lists, changed = [], False
        for at in (ops_at, nested_at):
            before = at[0][at[1]] if at else []
            after = [level(new.get(id(n), n)) if isinstance(n, dict) else n
                     for n in before] if isinstance(before, list) else before
            changed = changed or any(a is not b for a, b in zip(after, before))
            lists.append(after)
        return with_lists(node, top, *lists, copies) if changed else node
    return level(network, True)


# --------------------------------------------------------------------------------------
# A component described twice
# --------------------------------------------------------------------------------------

def child_lists(node: dict, top: bool):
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


def _places(network: dict) -> Dict[int, str]:
    """{id(node object): its place} for every node ``network`` lists, as it is written:
    ``operators[0].operators[2]``, ``containers[1].network.operators[0]``."""
    out: Dict[int, str] = {}

    def level(node, before, top=False):
        for at in child_lists(node, top):
            if at is None or not isinstance(at[0][at[1]], list):
                continue
            via = "" if at[0] is node else "network."
            for idx, child in enumerate(at[0][at[1]]):
                if isinstance(child, dict):
                    out.setdefault(id(child), f"{before}{via}{at[1]}[{idx}]")
                    level(child, f"{before}{via}{at[1]}[{idx}].")

    if isinstance(network, dict):
        level(network, "", top=True)
    return out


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


def _tells_the_inside(entry: dict, op: dict) -> bool:
    """The ``containers`` entry ``entry`` is what goes inside the operator ``op`` of its
    name though only one of them names a ``"parent"``: the operator can hold something and
    lists nothing, the entry does."""
    return (_lists_inside(entry) and not _lists_inside(op)
            and bool(is_comp_type(op) or op.get("palette") or op.get("external_tox")
                     or op.get("externaltox")))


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
        if key in REMARK_KEYS or key == "parent":     # (one place, perhaps in other words)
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


def joined(network, copies: Optional[dict] = None, place=None, named: Optional[dict] = None,
           told=(), as_one: Optional[dict] = None):
    """(``network`` with every component that is described twice read as one, [one
    sentence per pair that cannot be one node]).

    A design may list a component among the operators, with its type and parameters, and
    again, under the same name, among the ``"containers"`` of the same level, for what
    goes inside it. That is one component: the operator, with the entry's operators,
    wires and containers inside it; the entry is not a node of its own. The same at every
    depth. Where the two cannot be one node the pair is left as it is and the sentence
    names both places (``operators[3]`` and ``containers[0]``).

    ``named`` is where the nodes of the top level stand by their ``"parent"``, and ``told``
    the components whose inside an entry without a name lists (``parent_form.named_places``).
    Two nodes in two components are two. Where only one names a parent and the entry, the only
    one of its name, tells what the operator leaves out (``_tells_the_inside``), they are read
    as one component, and ``as_one`` receives {its name: a sentence that says so}: the author
    may mean two.

    The design passed in is not written to: a level that holds such a pair is copied and
    everything else is the same object. A design with no pair comes back as it is, so
    ``joined(d)[0] is d``. ``network`` is the design out of its ``network_design``
    wrapper (``network_of``). ``copies`` receives which object each copy stands for
    (``Design.own``): a joined node stands for its operator. ``place(node)``, when given,
    is where the caller lists a node that has been moved since."""
    problems: List[str] = []
    copies = {} if copies is None else copies
    place, named = place or (lambda node: ""), named or {}

    def pair_of(entry, ops, found, nested) -> Tuple[Optional[int], bool]:
        """(the index of the operator of its name that ``entry`` describes, or None; only
        one of the two names the component they are in)."""
        same = [i for i in found if named.get(id(ops[i]), ()) == named.get(id(entry), ())]
        if same:
            return same[0] if len(same) == 1 else None, False    # (two: two nodes of one name)
        op = ops[found[0]] if len(found) == 1 else None
        apart = op is not None and (id(op) in named) != (id(entry) in named) \
            and _tells_the_inside(entry, op) \
            and named.get(id(op), ()) + (op["name"],) not in told and 1 == sum(
                isinstance(o, dict) and o.get("name") == entry["name"] for o in nested)
        return found[0] if apart else None, apart

    def level(node, where, top=False):
        if not isinstance(node, dict):
            return node
        ops_at, nested_at = child_lists(node, top)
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
            i, apart = pair_of(entry, ops, found, nested)
            if i is None:
                kept.append((j, entry))
                continue
            ats = [place(ops[i]) or f"{ops_where}{ops_key}[{i}]",
                   place(entry) or f"{nested_where}containers[{j}]"]
            one, why = _one_component(ops[i], entry, *ats)
            if why:
                problems.append(why)
                kept.append((j, entry))
            else:
                if apart and as_one is not None:
                    first, other = ats if id(ops[i]) in named else ats[::-1]
                    as_one[entry["name"]] = (
                        f"'{entry['name']}' is described twice, {first} with the \"parent\" "
                        f"'{one['parent']}' and {other} with none: the two are read as one "
                        f"component, in '{one['parent']}'. If two are meant, give {other} "
                        f"\"parent\": \"/{PROJECT_ROOT}\", the top level.")
                copies[id(one)] = (one, ops[i])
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
        return with_lists(node, top, ops, new_nested, copies)

    if not isinstance(network, dict):
        return network, problems
    return level(network, "", top=True), problems


# --------------------------------------------------------------------------------------
# The top level
# --------------------------------------------------------------------------------------

def own_roots(network: dict) -> tuple:
    """The names a design gives the container its top level is written in: ``project1``,
    ``meta.root_comp`` and the project's name."""
    meta = network.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    names = (PROJECT_ROOT, meta.get("root_comp"), meta.get("project_name"),
             network.get("project"))
    return tuple(dict.fromkeys(n for n in names if usable_name(n)))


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
    may be called in a path (``project1``, the name of the built file). A node the design
    lists at the top level with a ``"parent"`` is found by its name alone too, when only
    one has it. ``merged_params`` merges a node's share like the node's own
    ``expressions``."""
    by_node: Dict[int, dict] = {}
    problems: List[str] = []
    at: Dict[str, dict] = {}
    lists = [("", network.get("expressions"))]
    by_name: Dict[str, list] = {}     # name -> the nodes that name a "parent"

    def walk(nodes, scope):
        for n in nodes or []:
            if not isinstance(n, dict) or not n.get("name"):
                continue
            path = "/".join(p for p in (scope, str(n["name"]).strip("/")) if p)
            at[path] = n
            if n.get("parent"):
                by_name.setdefault(str(n["name"]), []).append(n)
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
        named = by_name.get(whole, []) if not scope else []
        return named[0] if len(named) == 1 else None

    for scope, entries in lists:
        if isinstance(entries, dict):      # design level {"viz/level1/opacity": "..."}
            entries = [{"parameter": k, "expression": v} for k, v in entries.items()]
        elif entries and not isinstance(entries, (list, tuple)):    # one entry, unreadable
            entries = [entries]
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

    ``raw``         the object it is written from: the design's own, or a copy where a
                    node was joined, moved or given something (never written to)
    ``given``       the design's own object for it
    ``name``        its name, as text (when it gives none: ``op<index>``, or ``container``
                    for a node the container writer writes)
    ``scope``       the names of the containers above it, below the root: ``()`` at the top
    ``index``       its place in the list it stands in
    ``kind``        ``"operator"`` (listed among operators), ``"container"`` (listed among
                    containers) or ``"parent"`` (made up for a ``"parent"`` nobody
                    describes, core/parent_form.py)
    ``holds``       it is written as a container with children inside it
    ``operators`` / ``containers``   its children, in the order they are written
    ``connections`` the wires listed in it
    """
    __slots__ = ("design", "raw", "name", "scope", "index", "kind", "holds",
                 "operators", "containers", "connections", "_token")

    def __init__(self, design, raw, name, scope, index, kind, holds):
        self.design = design
        self.raw = raw
        self.name = str(name)
        self.scope = tuple(scope)
        self.index = index
        self.kind = kind
        self.holds = holds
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
    def given(self) -> dict:
        """The design's own object for it, as the caller wrote it."""
        return self.design.own(self.raw)

    @property
    def is_container(self) -> bool:
        """It is written by the container writer: a design container, or an operator that
        is a component with children. Neither is one that loads its inside from an
        external .tox."""
        return (self.kind != "operator" and not self.is_external) \
            or is_comp_with_children(self.raw)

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
                self._token = token(self.raw, self.container_path, self.is_container)
            except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
                self._token = ""
        return self._token

    @property
    def written_token(self) -> str:
        """The first line of the ``.n`` file the builder writes for it, or "" when the
        design does not decide it (a palette component is written with the type its
        registry entry gives). An external .tox is loaded into a Base COMP unless the
        design names the family COMP."""
        if self.is_palette:
            return ""
        if self.is_external and not self.is_container and \
                str(self.raw.get("family") or "").upper() != "COMP":
            return "COMP:base"
        return self.token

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

    ``network``   the design as it is built (out of its ``network_design`` wrapper): every
                  component that is described twice joined (``joined``), every node that
                  names a ``"parent"`` inside it (core/parent_form.py). The object passed
                  to ``read`` when nothing had to be changed.
    ``listed_as`` the design with the first of the two only: its top level as the caller
                  listed it.
    ``root``      the path its top level is written in
    ``as_tox``    written in the order of the ``.tox`` builder
    ``top``       the top-level nodes, in the order they are written
    ``connections``  the wires listed at the top level
    ``listed``    {id(node object): {parameter: expression}} (``listed_expressions``)
    ``problems``  one sentence per listed expression that had no effect
    ``described_twice``  one sentence per component the design describes twice in a way
                  that cannot be one node (``joined``); td_validate and the builds
                  refuse such a design
    ``misplaced`` one sentence per ``"parent"`` no build can follow: refused too
    ``remarks``   one sentence per ``"parent"`` that is not where the node is built
    ``read_as_one``  {name: the one of ``remarks`` that says two descriptions were read as
                  that component (``joined``)}
    """

    def __init__(self, network, root, as_tox):
        self.network = network
        self.listed_as = network
        self.given_design = network   # as the caller wrote it: what ``place_of`` counts in
        self._place = None
        self.root = root
        self.as_tox = as_tox
        self.top: List[Node] = []
        self.connections: list = []
        self.listed: Dict[int, dict] = {}
        self.problems: List[str] = []
        self.described_twice: List[str] = []
        self.misplaced: List[str] = []
        self.remarks: List[str] = []
        self.read_as_one: Dict[str, str] = {}
        self.copies: Dict[int, tuple] = {}    # id(a copy) -> (it, what it stands for)
        self.made: Dict[int, dict] = {}       # the components made up for a "parent"
        self._order: List[Node] = []
        self._by_id: Dict[int, Node] = {}
        self._words = None
        self._by_path: Optional[Dict[tuple, Node]] = None

    def walk(self) -> Iterator[Node]:
        """Every node, in the order the builder writes them: a node, then everything in
        it. A ``.toe`` writes the containers of the top level before its operators, a
        ``.tox`` the operators first."""
        return iter(self._order)

    def in_design_order(self) -> Iterator[Node]:
        """Every node, the top-level operators before the top-level containers (the order
        a design lists them, and the order td_validate reports in); below the top level
        the same as ``walk``."""
        tops = ([n for n in self.top if n.kind == "operator"]
                + [n for n in self.top if n.kind != "operator"])
        return (node for top in tops for node in top.walk())

    def node_of(self, raw) -> Optional[Node]:
        """The node read from this object of the design, or None."""
        return self._by_id.get(id(raw))

    def own(self, raw) -> dict:
        """The object of the design, as the caller wrote it, that ``raw`` stands for."""
        while id(raw) in self.copies:
            raw = self.copies[id(raw)][1]
        return raw

    def place_of(self, node) -> str:
        """Where the design lists the node (a ``Node``, or an object of the design), as a
        sentence names it: ``operators[0].operators[2]``. A component described twice is at
        its operator. A component made up for a ``"parent"`` nobody describes has no
        place: "" """
        if self._place is None:
            self._place = _places(self.given_design)
        return self._place.get(id(self.own(node.raw if isinstance(node, Node) else node)), "")

    @property
    def words(self):
        """What the texts of the design may reach by a name (core/design_words.py)."""
        if self._words is None:
            from . import design_words
            self._words = design_words.Words(self.network)
        return self._words

    def said_around(self, raw: dict, key: str):
        """The value of ``key`` for the operator ``raw``: its own, else that of the nearest
        component around it that gives one, else the design's. None when nobody says."""
        if self._by_path is None:
            self._by_path = {node.scope + (node.name,): node for node in self._order}
        node = self.node_of(raw)
        scope = node.scope if node is not None else ()
        around = [self._by_path.get(scope[:n]) for n in range(len(scope), 0, -1)]
        levels = [raw] + [one.raw for one in around if one is not None] + [self.network]
        return next((level[key] for level in levels if level.get(key) is not None), None)

    def scopes(self) -> Dict[tuple, List[Node]]:
        """{scope: its nodes in the order they are written}; ``()`` is the top level."""
        out: Dict[tuple, List[Node]] = {}
        for node in self._order:
            out.setdefault(node.scope, []).append(node)
        return out


def read(design, *, as_tox: bool = False, root: str = PROJECT_ROOT, roots=None,
         adapt=None) -> Design:
    """Read ``design`` once. ``as_tox`` gives its nodes in the order the ``.tox`` builder
    writes them (operators before containers); the nodes are the same. ``root`` is the path
    the top level is written in; ``roots`` are the names a path may call the top level, in
    a ``"parent"`` or a listed expression (``root`` when left out), beside the names the
    design gives it (``own_roots``). Anything that is not an object is left out, as every
    reader of a design skips it.

    ``adapt(design)``, when given, is asked once with the design as read: it returns
    [(a node's object, the object to read in its place)], and the design is read with
    those (core/design_parts.py: a text that names the DAT it is in).

    A design that was read already (a ``Design``) is given back: a check that takes a
    design takes the reading of it too."""
    if isinstance(design, Design):
        return design
    network = network_of(design)
    if not isinstance(network, dict):
        return Design({}, root, as_tox)
    out = Design(network, root, as_tox)
    roots = tuple(dict.fromkeys((*(roots or (root.split("/")[0],)), *own_roots(network))))
    try:
        from . import parent_form
        network = parent_form.out_of_themselves(network, out.copies, out.remarks)
        named, told = parent_form.named_places(network)
        out.listed_as, out.described_twice = joined(
            network, out.copies, named=named, told=told, as_one=out.read_as_one)
        out.remarks.extend(out.read_as_one.values())
    except Exception:  # noqa: BLE001 -- lists that cannot be walked; the build names them
        pass
    out.network = out.listed_as
    try:
        folded = parent_form.folded(out.listed_as, out.copies, out.place_of)
        # (a node moved into a component can be described there once more)
        out.network = folded.network
        if out.network is not out.listed_as and not out.described_twice:
            out.network, out.described_twice = joined(out.network, out.copies, out.place_of)
        out.remarks = out.remarks + folded.remarks
        out.misplaced, out.made = folded.problems, folded.made
    except Exception as e:  # noqa: BLE001 -- a list that cannot be walked, or a fault there
        out.network, out.misplaced = out.listed_as, parent_form.not_read(out.listed_as, e)
    _fill(out, roots)
    change = adapt(out) if adapt else None
    if change:
        new = {id(old): one for old, one in change}
        out.copies.update({id(one): (one, old) for old, one in change})
        out.network = replaced(out.network, new, out.copies)
        _fill(out, roots)
    return out


def _fill(out: Design, roots: tuple) -> None:
    """The nodes of ``out.network``, and the expressions listed apart from them."""
    network, as_tox = out.network, out.as_tox
    out.top, out.connections, out._order, out._by_id = [], [], [], {}
    try:
        out.listed, out.problems = listed_expressions(network, roots)
    except Exception:  # noqa: BLE001 -- lists that cannot be walked; the build names them
        out.listed, out.problems = {}, []

    def make(raw, scope, index, kind):
        """The node of ``raw`` and, when it is written as a container, its tree."""
        # the container writer names a node "container", the operator writer op<index>
        external = raw.get("external_tox") or raw.get("externaltox")
        as_container = (kind == "container" and not external) or is_comp_with_children(raw)
        default = "container" if kind == "container" or as_container else f"op{index}"
        holds = as_container and not raw.get("palette")
        node = Node(out, raw, raw.get("name", default), scope, index,
                    "parent" if id(out.own(raw)) in out.made else kind, holds)
        for known in (raw, node.given):
            out._by_id.setdefault(id(known), node)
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

    conns = network.get("connections")
    out.connections = conns if isinstance(conns, list) else []
    lists = (("containers", "container"), ("operators", "operator"))
    for key, kind in reversed(lists) if as_tox else lists:
        got = network.get(key)
        for idx, raw in enumerate(got if isinstance(got, list) else []):
            if isinstance(raw, dict):
                out.top.append(make(raw, (), idx, kind))
    for node in out.top:
        out._order.extend(node.walk())
