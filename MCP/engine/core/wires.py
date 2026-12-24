"""How a design's wires are read: the one rule set td_build_project and td_validate share.

A design holds wires in two places: ``connections`` lists (at the top and inside any
container, at any depth) and an operator's own ``inputs`` list. A wire may give the input
it goes to as a number (0 = first input). TouchDesigner stores that number itself: an
operator's ``.n`` file lists ``<input number>\\t<source>`` rows, and gaps are real (a saved
file may hold only ``1\\t<source>``). A component's inputs are its In ops, in connector
order: TouchDesigner sorts them by their ``connectororder`` parameter, then by name in
natural order (``in2`` before ``in10``); every saved ``compinputs`` block in the shipped
palette follows that order.

Accepted spellings (anything else in a wire is refused, never dropped):
  * source: ``from`` or ``source``; target: ``to`` or ``target``;
  * input number: ``to_input``, ``target_input``, ``index`` or ``input_index`` (the
    designer expert's spelling); on an ordinary operator the
    target ``"op/in2"`` means input 1 (``in1`` is the first input);
  * output number: ``from_output`` / ``source_output``, 0 only: a ``.n`` row stores the
    source path and no output number (no saved operator in the shipped palette has one),
    so a component's output is chosen by naming its Out op, ``"comp/out2"``;
  * an operator's ``inputs``: ``["noise1", "ramp1"]`` (position = input number, ``null``
    leaves an input empty) or ``[{"src": "noise1", "index": 1}]``;
  * free text beside a wire (``reason``, ``comment``, ``note``, ...) is ignored, and so is
    ``"type": "wire"``; the designer's other connection types (``reference``, ``export``)
    are parameter settings, not wires, and are refused here.

Numbers decide the input. Wires without a number fill the free inputs in the order they
are given, lowest first (0, 1, 2 ... for a design without numbers); two wires
on one input are refused. A component's In ops are known, so a number past them is
refused. How many inputs an ordinary operator type takes comes from TouchDesigner's own
class registry (core/input_limits.py, asked through the caller's ``input_limits``): a wire
to an input past the last one is refused, numbered or placed in order; an operator type
the caller cannot resolve is not judged. Two wires past the last input are not refused,
because TouchDesigner dropping them changes nothing: a wire from an operator the target's
parameters already name (a Render TOP wired from the ``geometry`` it names), and a
conversion operator's first wire, which the builder turns into its source parameter.
Fewer wires than an operator needs is work in progress, never refused: it is reported
only to a caller that asks for ``notes`` (td_validate, as a warning). So is a conversion
operator without a source. Both tools warn of a DAT to SOP that has a table and comes out
empty all the same (``empty_sop_note``).

A wire that names two components and no In or Out op can be their parent wire
(``parent_link``, ticket 231). It is no wire of data: it stands in the target's own
``inputs`` block and starts at the source itself, not at one of its Out ops. What a
parameter puts into a component is not known here: such a component is not called empty, and
a wire between two of them is written as given (``both_filled``).
The ``.tox`` an ``externaltox`` parameter names also decides the type (``typed_by_a_tox``),
and a component that becomes a Base COMP loses its parent wire: both tools say so
(``may_lose_it``, ticket 299).

A conversion operator (``sopto`` CHOP, ``chopto`` TOP, ...) reads the operator its source
parameter names, and the build sets that parameter from the operator's first wire
(ticket 168):
  * by the path the operator sees the source by, ``op('shape/out1')`` (``seen_from``);
  * only where the design leaves the parameter out or empty (``param_values.is_empty``);
  * only from the family the operator reads (``sets_source``): three of these operators have
    an input of their own, CHOP to SOP and DAT to SOP for a SOP and TOP to CHOP for a CHOP
    (ticket 174);
  * not from an operator another of its parameters names: DAT to POP, DAT to SOP and TOP to
    POP read several sources (``primsdat`` beside ``pointsdat``), and a wire sets the first
    of them only (``is_another_source``; ticket 286);
  * a wire and a parameter that name two operators are refused (``two_sources``): only the
    parameter counts, so the wire would be lost without a word;
  * out of a component, also a registered palette component, the operator is the Out op the
    wire takes, and its family the one that counts (``taken``; ticket 238).

A component the design defines (a node with operators listed inside it). TouchDesigner
joins only operators that share a parent, so a wire enters such a component through one
of its In ops and leaves it through one of its Out ops. Refused here, for td_validate and
the build in one sentence (ticket 88; the build said these alone before):
  * a wire that names no In op, where which In op it takes is not clear (``which_in_op``);
  * a wire that names no Out op, out of a component with several Out ops or with none
    (``which_out_op``, ``no_out_ops``);
  * a wire that names an operator inside a component that is not one of its In ops
    (``not_an_in_op``), or takes its source from one that is not one of its Out ops
    (``not_an_out_op``);
  * a wire from a component into itself (``into_itself``).
A number into such a component counts its In ops in connector order. Where that is another
In op than the list has in that place, because the names settled it, the caller is told which
one was reached (``counted_by_name``; ticket 277): a warning in both tools, for the wire is
right in the file.

A component with nothing listed inside it (ticket 236). One of its parameters may name what
fills it when TouchDesigner loads the file (``filled_by``): its outputs are not known here, so
a wire from ``c/out1`` is written as given and both tools say that nobody checked it
(``not_checked``). With nothing to fill it, it has no outputs, and ``c/out1`` is refused
(``no_out_ops``) as ``c`` is (``two_families``); out of a Slider COMP and the others that
TouchDesigner fills when it makes one, with what works (core/built_empty.py). Only of an
ordinary operator is ``/out1`` the operator itself. Whatever family the output of a filled
component has, it is not COMP: into an empty component it is refused as every other wire of
data. Between two filled ones TouchDesigner drops it, so it is refused too (``never_joined``,
ticket 299), for the pairs that were read (``read_as_dropped``). Between any others (an Engine
COMP, a clone beside an ``externaltox``) it is written as given (``both_filled``).

An operator of the design's own list may name the component it goes into, ``"parent": "p"``
(only a ``.tox`` build reads that). Its wires stand in the design's own list too, with its
name alone or as ``"p/a"``. Two operators of one parent are joined under either spelling
(``in_one_parent``). A wire out of ``p`` names an Out op, ``"p/out1"``; the form has no way
to write a wire into ``p`` (``into_a_parent``). Any other wire that crosses the border of
``p`` is refused (ticket 204). One name may stand in two parents (ticket 217): a wire stays
in the parent it stands in, and an operator's own ``inputs`` are read in its parent first
(``wire_parent``, ``in_its_parent``; ticket 235). A bare wire two parents could mean is
refused (``which_parent``).

An end written with ``..`` lies above the list that holds the wire, and TouchDesigner drops
such a wire (read in 2025.33550): refused at both ends (``from_above``, ``to_above``;
ticket 204). ``../a/n`` read inside ``a`` is ``n`` (``own_level``). A conversion operator
keeps its first wire from above, from the family it reads (``sets_source``): the build sets
the source parameter from it, which may name any operator. In the ``"parent"`` form ``../n``
is the ``n`` above, also when the parent holds an ``n`` too, so it crosses the border of the
parent.
A component up there is read by its Out op, ``op('../shape/out1')``: the component's own name
gives TouchDesigner nothing.

A wire joins operators of one family (``two_families``; ticket 216). At a component the
family is that of the In or Out op the wire takes.

Where a wire is (ticket 157): the place the caller wrote it, for td_validate's
``location`` and in brackets after the build's sentence. ``connections[N].from`` / ``.to``
for an entry of the design's own list, ``operators[K].inputs[M]`` for a wire written on an
operator (``inputs_at``; the entry names one operator, so no end is added); inside a
component both by its path: ``/project1/c.connections[N].to``, ``/project1/c/b.inputs[M]``.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import built_empty as _built_empty
from . import design as _design
from . import param_values as _values
from .input_limits import NO_LIMIT as _NO_LIMIT, source_family

SOURCE_KEYS = ("from", "source")
TARGET_KEYS = ("to", "target")
INPUT_KEYS = ("to_input", "target_input", "index", "input_index")
OUTPUT_KEYS = ("from_output", "source_output")
TEXT_KEYS = ("reason", "comment", "comments", "note", "notes", "description", "label", "why")
_WIRE_KEYS = set(SOURCE_KEYS + TARGET_KEYS + INPUT_KEYS + OUTPUT_KEYS + TEXT_KEYS + ("type",))
_ITEM_KEYS = set(("src",) + SOURCE_KEYS + INPUT_KEYS + OUTPUT_KEYS + TEXT_KEYS)

FORM = '{"from": "noise1", "to": "comp1", "to_input": 1}'
INPUTS_FORM = '["noise1", "ramp1"] or [{"src": "noise1", "index": 1}]'

# The child rule lives in core/design.py (one reading of a design); the names stay here
# for the callers that know them.
COMP_TYPES = _design.COMP_TYPES
is_comp_with_children = _design.is_comp_with_children
scope_parts = _design.children
natural_key = _design.natural_key
connector_key = _design.connector_key
_number = _design.whole_number

_INPUTS_ENTRY = re.compile(r"\.inputs\[\d+\]$")
_IN_SUFFIX = re.compile(r"in(?:put)?(\d*)")
_OUT_SUFFIX = re.compile(r"out(?:put)?\d*")


def label(src, dst) -> str:
    return f"'{src}' -> '{dst}'"


def is_reference(node: dict) -> bool:
    """A palette component or an external .tox: what is inside it is not in the design."""
    return bool(node.get("palette") or node.get("external_tox") or node.get("externaltox"))


def _is_off(value) -> bool:
    """Whether this value of a switch, however it is written, is a plain "off"."""
    if isinstance(value, dict) and "value" in value and not (
            value.get("expr") or value.get("expression") or value.get("mode") == "expression"):
        value = value["value"]      # {"value": false}, as td_convert has it
    return str(_values.plain(value)).strip().lower() in ("false", "off", "0", "0.0")


def filled_by(node: dict, listed: Optional[dict] = None) -> Optional[str]:
    """The parameter that names what a COMP gets inside it when TouchDesigner loads the file:
    the .tox it loads (an Engine COMP names it in ``file``), or the COMP it clones. None when
    no parameter does and for an operator that is no COMP, "" when its parameters cannot be
    read; ``is_reference`` is asked apart. A value with nothing in it, however it is written
    (``{"value": ""}``), fills nothing, and neither does an ``externaltox`` whose loading is
    switched off by a plain value; an expression there can come out either way, so it counts
    as filled."""
    try:
        params = _design.merged_params(node, listed)
    except ValueError:      # a parameter key that is not an object: the build refuses it
        return ""
    values = {name: _values.plain(_design.value_of(params, name))
              for name in ("externaltox", "clone", "file")}
    given = [name for name, value in values.items() if value and not _values.is_empty(value)]
    if "externaltox" in given and _is_off(_design.value_of(params, "enableexternaltox")):
        given.remove("externaltox")
    if "clone" in given and _built_empty.clones_nothing(node, values["clone"]):
        given.remove("clone")       # TouchDesigner's own Slider COMP: this one stays empty
    if not given or family_of(node, None) != "COMP":
        return None
    return given[0] if given != ["file"] or _design.base_type(node) == "engine" else None


def typed_by_a_tox(node: dict, listed: Optional[dict] = None) -> bool:
    """Whether TouchDesigner takes the type of this component from the .tox its ``externaltox``
    parameter names. Read in 2025.33550 (ticket 299): a Geometry COMP filled with a Base or a
    Container COMP is one after loading, and a Base COMP filled with a Geometry COMP is a
    Geometry COMP. With the loading switched off it stays what it is, and so does a clone,
    whose master has to be of its type."""
    return filled_by(node, listed) == "externaltox"


def filled_elsewhere(node: dict, listed: Optional[dict] = None) -> bool:
    """A node that gets what is inside it from somewhere else when TouchDesigner loads the
    file: a reference, or a COMP one of whose parameters fills it."""
    return is_reference(node) or filled_by(node, listed) is not None


def parent_homes(design, docked: Optional[Dict[str, str]] = None) -> Dict[str, set]:
    """{name: the places it stands in} of the operators in a ``.tox`` design's own list, and
    of the helper DATs docked beside them (``docked``: core/node_layout.py
    ``docked_paths``): the component each names as its ``"parent"``, None for the top level
    itself. Empty when no operator names one."""
    parents, root, _named = _design.parent_groups(design)
    if not parents:
        return {}
    nested = design.get("containers")
    homes: Dict[str, set] = {str(p): {None} for p in parents}
    for place, ops in [(None, root), (None, nested if isinstance(nested, list) else []),
                       *parents.items()]:
        for o in ops:
            if isinstance(o, dict):
                homes.setdefault(str(o.get("name")), set()).add(place)
    for path in docked or {}:
        place, _, name = path.rpartition("/")
        if not place or place in parents:
            homes.setdefault(name, set()).add(place or None)
    return homes


def parents_of(homes: Dict[str, set]) -> set:
    return {place for places in homes.values() for place in places if place}


def in_one_parent(s: List[str], d: List[str], homes: Dict[str, set]):
    """The two ends of a wire of a ``.tox`` design's own list, split at the slashes:
    (source, target, where the source stands, where the target stands). Ends that stand in
    one parent come back without its name: ``p/a`` is ``a``, as the build writes it.
    An end written ``../n`` is read from inside the parent of the other end: it is the ``n``
    above, never one that stands in that parent too."""
    parents = parents_of(homes)

    def stands(end):
        if len(end) > 1 and end[0] in parents:
            return {end[0]}, end[1:] if end[0] in homes.get(end[1], ()) else end
        return homes.get(end[0], set()), end
    def goes_up(end, other):
        return end[0] == ".." and len(end) > 1 and end[1] != ".." and stands(other)[0] - {None}
    from_up, to_up = goes_up(s, d), goes_up(d, s)
    s, d = s[1:] if from_up else s, d[1:] if to_up else d
    (at, bare_s), (to, bare_d) = stands(s), stands(d)
    if from_up or to_up:
        up, inside = (s, to) if from_up else (d, at)
        above = {up[0]} if up[0] in parents and len(up) > 1 else homes.get(up[0], set()) & {None}
        at, to = (above, inside - {None}) if from_up else (inside - {None}, above)
    if (at & to) - {None}:
        return bare_s, bare_d, at, to
    return s, d, at, to


def wire_parent(at: set, to: set) -> Tuple[Optional[str], List[str]]:
    """Where a wire of a ``.tox`` design's own list stands, from where its ends stand
    (``in_one_parent``; ticket 235): (the parent it stands in, None for the top level; the
    parents it could mean, when more than one could). Ends that share one parent stand in
    it, also when one of them stands at the top level as well. Ends that both stand at the
    top level are the top level's: its own list names its own operators by name. Ends that
    share two parents or more, and not the top level, could mean any of them: a wire is
    kept in its parent, so it is refused (``which_parent``). A source that stands nowhere
    here (above the design, or a name of nothing) leaves it to the target: the place it
    stands in, when it stands in one. Ends that share no place are ``crosses_a_parent``'s."""
    shared = at & to if at or len(to) != 1 else to
    if None in shared or not shared:
        return None, []
    if len(shared) > 1:
        return None, sorted(shared)
    return next(iter(shared)), []


def which_parent(lbl: str, places: List[str], s: List[str], d: List[str]) -> str:
    """A bare wire of the ``"parent"`` form whose two ends stand in more than one parent."""
    src, dst = "/".join(s), "/".join(d)
    return (f"Connection {lbl} could be the wire inside any of the parents {_some(places)}: "
            f"each holds both '{src}' and '{dst}'. Put the parent in front of both ends, e.g. "
            f"{{\"from\": \"{places[0]}/{src}\", \"to\": \"{places[0]}/{dst}\"}}.")


def in_its_parent(node: dict, wire: dict, homes: Dict[str, set]) -> dict:
    """A wire written in the ``inputs`` of an operator of a ``.tox`` design's own list that
    names a ``"parent"`` (``read_op_inputs``), read in that parent first (ticket 235): its
    target is the operator in its parent, ``p/m``, and a source that parent holds is the
    one there, ``p/n``. Any other source is read as written. ``homes``: ``parent_homes``."""
    parent = node.get("parent") if isinstance(node, dict) and homes else None
    if not parent:
        return wire
    home = _design.parent_name(parent)
    source = [p for p in str(wire.get("from") or "").split("/") if p]
    out = dict(wire, to=f"{home}/{wire['to']}")
    if source and home in homes.get(source[0], ()):
        out["from"] = "/".join([home, *source])
    return out


def ups(parts: List[str]) -> int:
    """How many ``..`` a path split at the slashes begins with."""
    return next((i for i, p in enumerate(parts) if p != ".."), len(parts))


def own_level(parts: List[str], scope: Optional[str]) -> List[str]:
    """One end of a wire listed in ``scope`` (the path below the top level, None at the
    top), split at the slashes: ``../a/n`` inside ``a`` comes back as ``n``. An end that
    lies above keeps its ``..``."""
    at, up = ["project1"] + (scope.split("/") if scope else []), ups(parts)
    whole = at[:-up] + parts[up:] if 0 < up <= len(at) else []
    return whole[len(at):] if len(whole) > len(at) and whole[:len(at)] == at else parts


def below_root(parts: List[str], names, scope: Optional[str] = None,
               own: Optional[str] = None) -> List[str]:
    """One end of a wire listed in ``scope`` (as for ``own_level``), without the root in
    front: ``project1/a`` at the top level is ``a``, ``box/a`` inside ``box`` is ``a``. Not
    where a node of that list, ``names``, is called like the root: then the path goes into
    it. The one rule for the build, td_validate and td_convert (tickets 205 and 239).

    ``own`` is the name the design gives its root (``meta.root_comp``). The path an operator
    gives for itself may begin with it as well; a wire may not, since the build knows its
    root as ``project1`` only (ticket 298)."""
    root = "project1" if scope is None else scope.rsplit("/", 1)[-1]
    return parts[1:] if (len(parts) > 1 and parts[0] in (root, own)
                         and parts[0] not in names) else parts


def in_the_root(above: List[str], own: Optional[str]) -> bool:
    """Whether the names above an operator say that it is in the root, where a build puts
    every one of a design's own operators: none, or the root by either of its names."""
    return len(below_root([*above, ""], (), own=own)) == 1


def inputs_at(design) -> Callable[[dict, int], Optional[str]]:
    """A function: (a top-level node, M) -> where entry M of its ``inputs`` stands in
    ``design`` as the caller wrote it (``operators[1].inputs[0]``, ``containers[0].inputs[0]``),
    or None for any other node. ``design`` is the one the caller gave, before a component
    described twice is joined (core/design.py ``joined``): the joined node is a copy, and is
    known by its ``inputs`` list, so a list that came from the ``containers`` entry is named
    there."""
    by_node: Dict[int, str] = {}
    by_list: Dict[int, str] = {}
    for key in ("operators", "containers"):
        nodes = design.get(key) if isinstance(design, dict) else None
        for i, node in enumerate(nodes if isinstance(nodes, list) else []):
            if isinstance(node, dict):
                by_node.setdefault(id(node), f"{key}[{i}]")
                if isinstance(node.get("inputs"), list):
                    by_list.setdefault(id(node["inputs"]), f"{key}[{i}]")

    def at(node, m, _alive=design):    # the ids hold while the design does
        where = by_node.get(id(node)) or by_list.get(id(node.get("inputs")))
        return where and f"{where}.inputs[{m}]"
    return at


def place_of(entry: Optional[str], end: Optional[str] = None) -> Optional[str]:
    """The place of one end (``"from"`` or ``"to"``) of the wire written at ``entry``."""
    if not entry or not end or _INPUTS_ENTRY.search(entry):
        return entry
    return f"{entry}.{end}"


def connection_place(network, idx: int, end: Optional[str] = None) -> str:
    """``place_of`` for wire ``idx`` of the list td_validate judges. A network read from a
    builder design carries the caller's entry for each (``wire_places``, set by
    core/format_converter.py): its list holds the operators' own wires first. Any other
    network's list is the caller's own."""
    places = getattr(network, "wire_places", None) or []
    entry = places[idx] if idx < len(places) else None
    return place_of(entry or f"connections[{idx}]", end)


def with_place(sentence: str, entry: Optional[str], end: Optional[str] = None) -> str:
    """A refusal with the wire's place in brackets, as an operator type's has it."""
    place = place_of(entry, end)
    return f"{sentence.rstrip('.')} ({place})." if place else sentence


def no_such_operator(lbl: str, end: str, name: str, scope: Optional[str], there) -> str:
    """The sentence for the end (``"from"`` or ``"to"``) of a wire that names no operator:
    ``scope`` is the path of the component the wire is in (None at the top level) and
    ``there`` the names of the operators in it. Both tools say it (ticket 153)."""
    what = "source" if end == "from" else "target"
    where = f"inside '{scope}'" if scope else "at the top level"
    names = sorted(there)
    shown = f"{names[:20]}" + (f" and {len(names) - 20} more" if len(names) > 20 else "")
    return (f"Connection {lbl}: the {what} '{name}' names no operator {where}, so "
            f"TouchDesigner would drop the wire. Operators there: {shown if names else 'none'}.")


def names_an_operator(name: str, names, docked_specs: Optional[dict]) -> bool:
    """True when ``name`` is one of ``names`` (the operators of a scope), or a helper DAT
    the builder docks onto one (``<host><suffix>``, e.g. glsl1_pixel). ``docked_specs`` is
    core/node_layout.py ``load_docked_specs``' answer."""
    if name in names:
        return True
    suffixes = {"_info"}
    for specs in (docked_specs or {}).values():
        for spec in specs or []:
            if isinstance(spec, dict) and spec.get("suffix"):
                suffixes.add(spec["suffix"])
    return any(name == host + sfx for host in names for sfx in suffixes)


def _keys(keys) -> str:
    return ", ".join(repr(k) for k in keys) + (" is" if len(keys) == 1 else " are")


_MOST_NAMED = 8    # no component of the shipped palette has more In or Out ops than this


def _some(names: List[str]) -> str:
    """The In or Out ops of a component for a sentence: the first ``_MOST_NAMED``, and how
    many more there are. Every wrong wire into a component repeats them, so 80 of those
    into one with 24 In ops made an answer of 32 KB (ticket 169)."""
    more = len(names) - _MOST_NAMED
    return f"{names[:_MOST_NAMED]} and {more} more" if more > 0 else f"{names}"


def _bad_number(where: str, key: str, value, source=None) -> str:
    """A wire number that is no whole number. ``source``: the wire's "from", for a number
    of an output (``OUTPUT_KEYS``). Only 0 can be built (``output_problem``), so the advice
    is to leave the key out; a component's other output is another of its Out ops, named in
    "from" (ticket 251). Whether the source is a component is not known here: the sentence
    says what to do in either case."""
    if key not in OUTPUT_KEYS:
        return (f"{where}: \"{key}\" must be a whole number 0 or more (0 = the first input), "
                f"got {value!r}. Fix the number or leave it out to take the next free input.")
    src = str(source).strip().strip("/") if isinstance(source, str) else ""
    named = value.strip() if isinstance(value, str) else ""
    out = named if re.fullmatch(r"[A-Za-z_]\w*", named) else "out2"
    head = (f"{where}: \"{key}\" must be a whole number 0 or more (0 = the first output), "
            f"got {value!r}, and only 0 can be built: leave \"{key}\" out. ")
    if "/" in src:
        # "st/out1": an Out op of 'st' already; its other outputs are the other Out ops.
        comp, _, _ = src.rpartition("/")
        return head + (f"If '{src}' is an Out op of component '{comp}', another output of "
                       f"'{comp}' is another of its Out ops, named in \"from\", e.g. "
                       f"\"from\": \"{comp}/{out}\".")
    comp = src or "comp1"
    return head + (f"If '{comp}' is a component, its other outputs are its Out ops: name one "
                   f"in \"from\", e.g. \"from\": \"{comp}/{out}\".")


def output_problem(where: str, key: str, n: int) -> str:
    return (f"{where}: \"{key}\": {n} cannot be built. TouchDesigner stores a wire's "
            f"source by path only, with no output number, so only 0 is possible. To take "
            f"another output of a component, name its Out op, e.g. \"from\": \"comp1/out2\".")


def _one_of(d: dict, keys, where: str, what: str) -> Tuple[Any, Optional[str]]:
    """The one value given under any of ``keys`` (None when none), or a problem when two
    spellings disagree."""
    given = [(k, d[k]) for k in keys if d.get(k) is not None]
    if len({repr(v) for _, v in given}) > 1:
        shown = ", ".join(f"\"{k}\": {v!r}" for k, v in given)
        return None, (f"{where} gives the {what} twice and the values differ ({shown}). "
                      f"Give it once.")
    return (given[0] if given else (None, None)), None


def _read_numbers(d: dict, where: str, input_keys) -> Tuple[Optional[int], Optional[str]]:
    got, problem = _one_of(d, input_keys, where, "input number")
    if problem:
        return None, problem
    key, value = got if got != (None, None) else (None, None)
    if key is None:
        number = None
    else:
        number, ok = _number(value)
        if not ok:
            return None, _bad_number(where, key, value)
    got, problem = _one_of(d, OUTPUT_KEYS, where, "output number")
    if problem:
        return None, problem
    if got != (None, None):
        okey, ovalue = got
        n, ok = _number(ovalue)
        if not ok:
            return None, _bad_number(where, okey, ovalue, d.get("from", d.get("source")))
        if n:
            return None, output_problem(where, okey, n)
    return number, None


def read_wire(conn, where: str) -> Tuple[Optional[dict], Optional[str]]:
    """One ``connections`` entry -> ({"from", "to", "input", "label"}, None) or
    (None, problem). ``input`` is the number the wire gives, or None."""
    if not isinstance(conn, dict):
        return None, f"{where} is not an object. Write each connection as {FORM}."
    kind = conn.get("type")
    if kind is not None and str(kind).strip().lower() != "wire":
        return None, (f"{where} has \"type\": {kind!r}: only wires are connections here, "
                      f"and a wire needs no \"type\". To keep the wire, leave \"type\" out "
                      f"(or write \"wire\"). A reference or an export is no wire: it is a "
                      f"parameter of the target operator, set in that operator's "
                      f"\"parameters\" (e.g. \"instanceop\": \"grid1\", or an expression) "
                      f"in place of this entry.")
    unknown = sorted(str(k) for k in conn if k not in _WIRE_KEYS)
    if unknown:
        return None, (f"{where}: {_keys(unknown)} not part of a connection, so the wire "
                      f"could not be built as meant. A connection takes \"from\" and \"to\" "
                      f"(or \"source\" and \"target\") and an optional input number "
                      f"\"to_input\" (or \"target_input\", \"index\", \"input_index\"), "
                      f"e.g. {FORM}.")
    ends = []
    for keys, what in ((SOURCE_KEYS, "source"), (TARGET_KEYS, "target")):
        got, problem = _one_of(conn, keys, where, what)
        if problem:
            return None, problem
        value = got[1] if got != (None, None) else None
        if not isinstance(value, str) or not value.strip("/").strip():
            if value is not None and not isinstance(value, str):
                return None, (f"{where}: \"{keys[0]}\" must be an operator name or path, "
                              f"e.g. {FORM}.")
            return None, (f"{where} has no {what}, so no wire can be built. Write each "
                          f"connection as {FORM}.")
        ends.append(value)
    number, problem = _read_numbers(conn, where, INPUT_KEYS)
    if problem:
        return None, problem
    return {"from": ends[0], "to": ends[1], "input": number, "label": label(*ends)}, None


def read_op_inputs(op: dict, where: str, name: Optional[str] = None) -> Tuple[List[dict], List[str]]:
    """An operator's own ``inputs`` list -> (wires into it, problems). ``"at"`` is a wire's
    place in that list. ``name`` is what the caller calls the operator, for one that may
    give no name of its own (ticket 215: its wires had no target, and the checks after this
    ended in a Python error)."""
    items = op.get("inputs")
    if items is None or items == []:
        return [], []
    name = name or op.get("name") or op.get("path")
    if not isinstance(items, list):
        return [], [f"{where}: \"inputs\" must be a list of the operators wired into "
                    f"'{name}', in input order: {INPUTS_FORM}."]
    wires, problems = [], []
    for i, item in enumerate(items):
        w = f"{where}.inputs[{i}]"
        if item is None:
            continue  # an empty input
        if isinstance(item, str):
            if not item.strip("/").strip():
                problems.append(f"{w} is empty. Name the source operator, or write null "
                                f"to leave input {i} empty.")
                continue
            wires.append({"from": item, "to": name, "input": i, "label": label(item, name),
                          "at": i})
            continue
        if not isinstance(item, dict):
            problems.append(f"{w} must be a source operator name or an object, e.g. "
                            f"{INPUTS_FORM}.")
            continue
        unknown = sorted(str(k) for k in item if k not in _ITEM_KEYS)
        if unknown:
            problems.append(f"{w}: {_keys(unknown)} not part of an input, so the wire "
                            f"could not be built as meant. Write {INPUTS_FORM}.")
            continue
        got, problem = _one_of(item, ("src",) + SOURCE_KEYS, w, "source")
        src = got[1] if got != (None, None) else None
        if problem or not isinstance(src, str) or not src.strip("/").strip():
            problems.append(problem or f"{w} has no source operator. Write {INPUTS_FORM}.")
            continue
        number, problem = _read_numbers(item, w, INPUT_KEYS)
        if problem:
            problems.append(problem)
            continue
        wires.append({"from": src, "to": name, "input": number, "label": label(src, name),
                      "at": i})
    return wires, problems


def in_suffix(segment: str) -> Tuple[bool, Optional[int], Optional[str]]:
    """``"in2"`` after an ordinary operator's name: (is an input suffix, its number, problem).
    ``in``/``input`` carry no number; ``in1`` is input 0; ``in0`` is refused."""
    m = _IN_SUFFIX.fullmatch(str(segment))
    if not m:
        return False, None, None
    if not m.group(1):
        return True, None, None
    n = int(m.group(1))
    if n == 0:
        return True, None, (f"'{segment}' counts from 1 ('in1' is the first input), so "
                            f"'{segment}' names no input. Use \"to_input\": 0 for the first "
                            f"input.")
    return True, n - 1, None


def suffix_conflict(lbl: str, segment: str, suffix_n: int, n: int) -> str:
    return (f"Connection {lbl}: '{segment}' is input {suffix_n} but the wire also asks for "
            f"input {n}. Give the input once.")


def place(target: str, wires: List[dict]) -> Tuple[List[Tuple[int, dict]], Optional[str]]:
    """Inputs for the wires into one operator -> ([(input number, wire)] by number, problem).
    A numbered wire takes its input; the rest take the free inputs in the order given,
    lowest first. Two wires on one input are refused."""
    taken: Dict[int, dict] = {}
    for w in wires:
        n = w.get("input")
        if n is None:
            continue
        if n in taken:
            return [], two_wires(target, f"input {n}", [taken[n], w])
        taken[n] = w
    nxt = 0
    for w in wires:
        if w.get("input") is not None:
            continue
        while nxt in taken:
            nxt += 1
        taken[nxt] = w
    return sorted(taken.items(), key=lambda kv: kv[0]), None


# More wires than a component has In ops: what to do instead (ticket 251). An In op is
# one input, so a number on the wire does not help. The In ops of a palette or external_tox
# component are the file's: no design gives it another.
def _combine(loaded: bool = False) -> str:
    return ("combine the wires into one before it (a Composite TOP, or a Merge CHOP, SOP or "
            "POP)" + ("" if loaded else ", or give each wire an In op of its own"))


def two_wires(target: str, which: str, wires: List[dict], loaded: bool = False) -> str:
    """Two wires into one input of ``target``. ``which`` is that input: "input 1", or
    "In op 'in1'" of a component; ``loaded``: of a palette or external_tox component."""
    shown = ", ".join(w["label"] for w in wires[:3])
    head = (f"{which[:1].upper()}{which[1:]} of '{target}' is wired {len(wires)} times "
            f"({shown}); ")
    if which.startswith("In op "):
        return head + f"an In op takes one wire: remove one, or {_combine(loaded)}."
    return head + ("an input takes one wire. Give each wire its own \"to_input\" "
                   "(0 = the first input), or remove one.")


def component_input(comp: str, tox: str, in_names: List[str], index_authority: bool,
                    n: int, named: Optional[str], lbl: str,
                    written: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """The In op input ``n`` of a component is -> (In op name, None) or (None, problem).
    ``comp`` is the component as the sentence names it (its path), ``written`` as a wire
    beside it does, when that is another."""
    written = written or comp
    what = f"'{comp}' ({tox})" if tox else f"'{comp}'"
    if not in_names:
        return None, (f"Connection {lbl} asks for input {n} of component {what}, which has "
                      f"no In ops, so it takes no wires. Add an In op inside it or remove "
                      f"the wire.")
    if n >= len(in_names):
        return None, (f"Connection {lbl} asks for input {n} of component {what}, which has "
                      f"{len(in_names)} input(s): {_some(in_names)}, numbered from 0 in that order, "
                      f"one wire each. Use a number below {len(in_names)} or name the In op, "
                      f"e.g. \"to\": \"{written}/{in_names[0]}\"; when wires outnumber its In "
                      f"ops, {_combine(bool(tox))}.")
    if not index_authority and len(in_names) > 1:
        return None, (f"Connection {lbl} asks for input {n} of component {what}, but the "
                      f"order of its In ops {_some(in_names)} is not known before TouchDesigner "
                      f"loads it. Name the In op instead, e.g. \"to\": "
                      f"\"{written}/{in_names[0]}\".")
    name = in_names[n]
    if named and named != name:
        return None, (f"Connection {lbl} names In op '{named}' but asks for input {n}, "
                      f"which is '{name}' on component {what}. Give one of them, or make "
                      f"them agree.")
    return name, None


def into_loaded(comp: str, tox: str, in_names: List[str], index_authority: bool,
                wires: List[dict], written: Optional[str] = None):
    """How the wires INTO a palette or external_tox component are bound to its In ops: the
    one rule the build writes them by and td_validate judges them by. Each wire is a dict
    with ``"in_op"`` (the In op it names, or None) and ``"source"``. Returns
    ``(bound, refused)``:
      bound    {In op name: its wires}, in connector order (two wires on one are the
               caller's to refuse, ``two_wires``);
      refused  [(kind, sentence, wire, the In op to name or None)].
    A wire that names an In op takes it. One that names none takes the first free one
    where the In ops' order is known (index authority), else the only one. One wire
    written twice is one wire: a source that names an In op in another wire, or that
    comes again when no In op is left for it, is not counted a second time.
    ``written``: the component as the wire names it, for the advice."""
    say = written or comp
    if not in_names:
        first = next((w for w in wires if w["in_op"] is None), wires[0])
        return {}, [("no_inputs", f"Cannot wire '{first['source']}' into component '{comp}': "
                     f"'{comp}' ({tox}) contains no in operators; it accepts no wired inputs.",
                     first, None)]
    bound: Dict[str, List[dict]] = {n: [] for n in in_names}
    refused, unknown = [], set()
    for w in wires:
        if w["in_op"] in bound:
            if all(w["source"] != other["source"] for other in bound[w["in_op"]]):
                bound[w["in_op"]].append(w)
        elif w["in_op"] is not None and w["in_op"] not in unknown:
            unknown.add(w["in_op"])
            refused.append(("unknown", f"Connection targets '{comp}/{w['in_op']}', but '{comp}' "
                            f"({tox}) has no in op named '{w['in_op']}'. Its in ops: {in_names}. "
                            f"Use \"to\": \"{say}/{in_names[0]}\".", w, in_names[0]))
    named = {w["source"] for w in wires if w["in_op"] is not None}
    bare = [w for w in wires if w["in_op"] is None and w["source"] not in named]
    free = [n for n in in_names if not bound[n]]
    if len(bare) > len(free):
        bare = list({w["source"]: w for w in reversed(bare)}.values())[::-1]
    if not bare:
        return bound, refused
    if index_authority and len(bare) <= len(free):
        for n, w in zip(free, bare):
            bound[n].append(w)
    elif index_authority:
        # Naming each In op only helps as far as they go (ticket 251).
        refused.append(("too_many", f"Cannot wire {len(bare)} bare input(s) into component "
                        f"'{comp}': '{comp}' ({tox}) has {len(free)} unclaimed in op(s) {free} "
                        f"of {in_names}, one wire each. Name the In op of each wire "
                        f"explicitly, e.g. \"to\": \"{say}/{(free or in_names)[0]}\"; when "
                        f"wires outnumber its In ops, {_combine(True)}.", bare[0], None))
    elif len(in_names) == 1 and len(bare) == 1 and not named:
        bound[in_names[0]].append(bare[0])
    else:
        refused.append(("ambiguous", f"Cannot wire '{bare[0]['source']}' into component '{comp}': "
                        f"'{comp}' ({tox}) has {len(in_names)} in ops: {in_names}. Name the "
                        f"target explicitly, e.g. \"to\": \"{say}/{in_names[0]}\".",
                        bare[0], in_names[0]))
    return bound, refused


def out_of_loaded(comp: str, tox: str, out_names: List[str], index_authority: bool,
                  out_op: Optional[str], consumer, written: Optional[str] = None
                  ) -> Tuple[Optional[str], Optional[str]]:
    """``(Out op, None)``: the one a wire out of a palette or external_tox component comes
    from, the one it names (``out_op``) or, when it names none, the first where their order
    is known, else the only one; or ``(None, sentence)``."""
    who, say = _who(consumer), written or comp
    if out_op is not None:
        if out_op in out_names:
            return out_op, None
        fix = (f"Use \"from\": \"{say}/{out_names[0]}\"." if out_names
               else f"'{comp}' has no Out ops, so nothing can be wired from it.")
        return None, (f"Cannot wire {who} from '{comp}/{out_op}': component '{comp}' ({tox}) has "
                      f"no out op named '{out_op}', so TouchDesigner would drop the wire. Its "
                      f"out ops: {out_names}. {fix}")
    if not out_names:
        return None, (f"Cannot wire {who} from component '{comp}': a component is never itself a "
                      f"data source, and '{comp}' ({tox}) contains no out operators. Add an Out "
                      f"op inside the .tox, or remove this connection.")
    if index_authority or len(out_names) == 1:
        return out_names[0], None
    return None, (f"Cannot wire {who} from component '{comp}': a component is never itself a data "
                  f"source; reference its inner out op. '{comp}' ({tox}) has {len(out_names)} out "
                  f"ops: {out_names}. Use an explicit source, e.g. \"from\": "
                  f"\"{say}/{out_names[0]}\".")


def into_a_parent(lbl: str, comp: str) -> str:
    """A wire into a component that gets its operators by their ``"parent"``."""
    return (f"Connection {lbl} enters component '{comp}' from outside, but the operators in "
            f"'{comp}' name it as their \"parent\", a form no wire can enter. List them in "
            f"the \"operators\" of '{comp}' instead, with an In op, and use \"to\": "
            f"\"{comp}/<In op>\".")


def from_above(lbl: str, source: str, scope: Optional[str]) -> str:
    """A wire whose source lies above the operator's own level."""
    where = f"component '{scope}'" if scope else "the top level of the design"
    way = (f"Give '{scope}' an In op, wire the source into '{scope}' from outside and the "
           f"In op to the target; or put a Select operator in '{scope}' that names "
           f"'{source}' and wire that.") if scope else \
        f"Put a Select operator here that names '{source}' and wire that."
    return (f"Connection {lbl} starts above {where}: a wire joins two operators of one "
            f"component, so TouchDesigner would drop the wire. {way}")


def to_above(lbl: str, scope: Optional[str]) -> str:
    """A wire whose target lies above the list that holds it."""
    where = f"component '{scope}'" if scope else "the top level of the design"
    way = (f"Write it in the list of the component that holds the target; a source inside "
           f"'{scope}' goes out through an Out op of '{scope}'.") if scope else "Remove it."
    return (f"Connection {lbl} ends above {where}: a wire joins two operators of one "
            f"component, so it cannot be written. {way}")


def no_in_ops(comp: str, lbl: str) -> str:
    """A wire that names no input, into a component the design defines with no In ops."""
    return (f"Cannot wire {lbl} into component '{comp}': '{comp}' contains no In operators, "
            f"so it has no inputs. Add an In op inside '{comp}' and wire to it.")


def out_suffix(segment) -> bool:
    """``"out1"`` after an ordinary operator's name. It has one set of connectors, so
    ``"noise1/out1"`` as a source is ``"noise1"``."""
    return bool(_OUT_SUFFIX.fullmatch(str(segment)))


# In the sentences below ``comp`` names the component (by its path when it is not at the
# top level) and ``written`` is that component as the wire wrote it: the example is then
# right for the list the wire stands in.

def which_in_op(comp: str, in_names: List[str], lbl: str,
                written: Optional[str] = None, wires: int = 1) -> str:
    """A wire that names no In op, into a component where it does not have the only In op
    to itself. ``wires``: how many come into the component."""
    if len(in_names) == 1 and wires > 1:
        return (f"Cannot wire {lbl} into component '{comp}': '{comp}' has one In op, "
                f"'{in_names[0]}', so it takes one wire, and {wires} come. Wire one of them "
                f"to it, e.g. \"to\": \"{written or comp}/{in_names[0]}\"; for the others, "
                f"{_combine()}.")
    return (f"Cannot wire {lbl} into component '{comp}': '{comp}' has {len(in_names)} In "
            f"ops: {_some(in_names)}. Name the target explicitly, e.g. \"to\": "
            f"\"{written or comp}/{in_names[0]}\".")


def _stem(name) -> str:
    """A name without its numbers: ``in1`` and ``in2`` say themselves which comes first."""
    return re.sub(r"\d+", "", str(name)).lower()


def counted_by_name(comp: str, reached: List[Tuple[int, str, dict]], as_listed: List[str],
                    written: Optional[str] = None) -> str:
    """Wires that give a number into a component the design defines and reach another In op
    than the one listed in that place. ``reached``: (the number, the In op, the wire) of each;
    ``as_listed``: the names of the In ops as the caller lists them."""
    reached = sorted(reached, key=lambda r: r[0])
    more, (_, first, w) = len(reached) - _MOST_NAMED, reached[0]
    shown = ", ".join(f"input {n} is In op '{name}' ({wire['label']})"
                      for n, name, wire in reached[:_MOST_NAMED])
    places = ", ".join(f"{i} on '{name}'" for i, name in enumerate(as_listed[:_MOST_NAMED]))
    source = w.get("prefix", "") + w["from"]
    return (f"Component '{comp}': {shown}{f', and {more} more' if more > 0 else ''}. "
            f"TouchDesigner counts a component's In ops by their \"connectorder\" parameter, "
            f"then by name, not as they are listed. To be sure of one, name it: write "
            f"{{\"from\": \"{source}\", \"to\": \"{written or comp}/{first}\"}} in "
            f"\"connections\" instead. To go by the list, not by the names, set "
            f"\"connectorder\" to {places}{' and so on' if len(as_listed) > _MOST_NAMED else ''}.")


def not_an_in_op(lbl: str, comp: str, in_names: List[str],
                 written: Optional[str] = None) -> str:
    """A wire that names an operator inside a component that is not one of its In ops."""
    has = _some(in_names) if in_names else "none \u2014 add an In op inside it"
    return (f"Connection {lbl} reaches inside component '{comp}', but a wire enters a "
            f"component only through one of its In ops. '{comp}' In ops: {has}. Use "
            f"\"to\": \"{written or comp}/{in_names[0] if in_names else '<In op>'}\".")


def not_an_out_op(lbl: str, comp: str, out_names: List[str],
                  written: Optional[str] = None) -> str:
    """A wire whose source is inside a component and is not one of its Out ops."""
    return (f"Connection {lbl} takes its source from inside component '{comp}', but a wire "
            f"leaves a component only through one of its Out ops. '{comp}' Out ops: "
            f"{_some(out_names)}. Use \"from\": \"{written or comp}/<Out op>\", adding an Out op "
            f"inside '{comp}' if needed.")


def not_checked(comp: str, parameter: str, labels: List[str]) -> str:
    """The wires out of a component that ``parameter`` fills (``filled_by``)."""
    way = (" Give the file in the \"external_tox\" field instead and the build reads its Out "
           "ops.") if parameter == "externaltox" else ""
    return (f"'{comp}' gets what is inside it from its \"{parameter}\" parameter when "
            f"TouchDesigner loads the file, so its Out ops are not known here and "
            f"{len(labels)} wire(s) were not checked: {', '.join(labels[:5])}"
            f"{' ...' if len(labels) > 5 else ''}. The build writes them as given; "
            f"TouchDesigner drops a wire from an Out op that is not there.{way}")


def _who(consumer) -> str:
    return f"'{consumer}'" if consumer else "consumer"


def which_out_op(consumer, comp: str, out_names: List[str],
                 written: Optional[str] = None) -> str:
    """A wire that names no Out op, out of a component with several."""
    return (f"Cannot wire {_who(consumer)} from component '{comp}': a component is never "
            f"itself a data source; name its Out op. '{comp}' has {len(out_names)} Out ops: "
            f"{_some(out_names)}. Use an explicit source, e.g. \"from\": "
            f"\"{written or comp}/{out_names[0]}\".")


def no_out_ops(consumer, comp: str, written: Optional[str] = None, kind: str = "") -> str:
    """A wire out of a component the design defines with no Out ops. ``kind``: its type, when
    the design lists nothing in it and TouchDesigner fills a new one (core/built_empty.py)."""
    if kind:
        return (f"Cannot wire {_who(consumer)} from component '{comp}': "
                f"{_built_empty.no_output(kind, comp, written or comp)}")
    return (f"Cannot wire {_who(consumer)} from component '{comp}': a component is never "
            f"itself a data source, and '{comp}' contains no Out operators. Add an Out op "
            f"inside '{comp}' and wire from it, e.g. \"from\": \"{written or comp}/out1\".")


# Operators with no input of their own that name the operator they read in a parameter
# (KB parameter type ``op``, on the operator's own page): the advice for a wire into one
# names it (ticket 251): every select operator of the KB with no input, but the Select MAT
# (it names four).
_NAMES_ITS_SOURCE = {
    "selectTOP": "top", "selectSOP": "sops", "objectmergeSOP": "merge0sop",
    "renderselectTOP": "top", "substanceselectTOP": "substance", "cacheselectTOP": "cachetop",
    "cacheselectPOP": "cachepop", "glslselectPOP": "pop", "pointfileselectTOP": "pointfileintop",
    "importselectCHOP": "parent", "importselectPOP": "parent", "importselectSOP": "parent",
    "importselectTOP": "parent", "kinectazureselectTOP": "top", "orbbecselectTOP": "top",
    "ousterselectTOP": "oustertop", "zedselectTOP": "zedtop", "oakselectCHOP": "chop",
    "oakselectPOP": "chop", "oakselectTOP": "chop"}


def two_families(source: Tuple[str, str], target: Tuple[str, str],
                 filled: Tuple[str, str] = ("", "")) -> str:
    """A wire between two families. Each end is (its family, how the sentence names it).
    TouchDesigner 2025.33550 keeps a wire between operators of one family only, and through
    a component's In op it drops any other without an error (all 35 pairs were read).
    ``filled``: (the target's name, the parameter that fills it: ``filled_by``), when it is a
    component that lists nothing."""
    (sf, s), (tf, t) = source, target
    name, by = filled
    if by:      # an Engine COMP that TouchDesigner saved holds its In and Out ops
        end = (f"{{\"name\": \"in1\", \"type\": \"in\", \"family\": \"{sf}\"}}"
               if sf != "an Out op" else "\"in1\" of the source's family")
        way = ("Give the file in the \"external_tox\" field instead and the build reads its In "
               "ops.") if by == "externaltox" else (
            f"List its In and Out ops inside it as well, under the names they have there, e.g. "
            f"{end}, and wire to \"{name}/in1\".")
        return (f"Cannot connect {sf} to {tf}: {s} feeds {t}, which gets what is inside it from "
                f"its \"{by}\" parameter, so its In ops are not known here. {way}")
    way = ("A COMP is wired through an In or Out op listed inside it, or in the .tox its "
           "\"external_tox\" field loads; one that is only named (the Geometry COMP of a "
           "Render TOP) goes into a parameter, without a wire.") \
        if "COMP" in (sf, tf) else (
            f"Connect {sf} -> {sf} (or {tf} -> {tf}), converting between the families with an "
            f"operator made for it if needed.")
    return f"Cannot connect {sf} to {tf}: {s} feeds {t}. {way}"


# What joins two components: the parent wire of a 3D scene, or of panels. Read in
# TouchDesigner 2025.33550 from built files (ticket 231): it stays from object to object and
# from panel to panel, and every other one is dropped without an error. A type that is in no
# list has not been read (Engine, Window, Shared Mem ...). The long words are what a type is
# without the KB.
_OBJECTS = frozenset((
    "actor", "ambient", "ambientlight", "blend", "bone", "cam", "camblend", "camera",
    "camerablend", "constraint", "environment", "environmentlight", "fbx", "force", "geo",
    "geotext", "gltfin", "gltfout", "handle", "light", "null", "usd"))
_PANELS = frozenset(("button", "container", "field", "glsl", "list", "opviewer", "parameter",
                     "select", "slider", "table", "text", "widget"))
_NEITHER = frozenset(("animation", "base", "replicator", "time"))
_TAKE_SEVERAL = frozenset(("blend", "camblend", "camerablend"))     # the others: one parent


def _sort_of(token: str) -> str:
    """"object", "panel" or "neither" for the token of a COMP, "" when it was not read."""
    kind = token.partition(":")[2]
    return next((sort for sort, kinds in (("object", _OBJECTS), ("panel", _PANELS),
                                          ("neither", _NEITHER)) if kind in kinds), "")


UNSEEN = "unseen"


def parent_link(source: Tuple[str, Any, Any], target: Tuple[str, Any, Any]) -> Optional[bool]:
    """Whether a wire that names two components, and no In or Out op, is their parent wire.
    Each end is (its token, whether the design lists operators in it, the Out ops of the
    source, the In ops of the target). None for the second: one of its parameters fills it
    when TouchDesigner loads the file (``filled_elsewhere``), so nobody knows what it holds.

    None: it is a wire of data, by the rules for In and Out ops. That is every wire from a
    component with an Out op into one with an In op. A panel with operators and no Out op,
    or a wire into a panel with an In op, is told what it lacks as before: images are what a
    design moves between panels. Between two objects such a wire is the parent wire, and
    ``no_data`` says what it leaves out. False: TouchDesigner drops it. A type that was not
    read is not judged. ``UNSEEN``: both ends are filled and it is no parent wire: whether an
    Out op and an In op wait for it is not known, so it is written as given (``both_filled``).
    One filled end changes nothing when the other is empty: that one has no such op."""
    (made, full, gives), (into, holds, takes) = source, target
    if gives and takes:
        return None
    a, b = _sort_of(made), _sort_of(into)
    if a == b == "object":
        if into != "COMP:constraint":
            return True
        if gives or takes:
            return None
        return UNSEEN if full is holds is None else False   # it can be a parent, not have one
    if a == b == "panel" and not full and not takes:
        return True
    if full or holds:
        return None
    if full is holds is None:
        return UNSEEN
    return not a or not b


def not_joined(lbl: str, source: Tuple[str, str], target: Tuple[str, str],
               written: Optional[str] = None, kind: str = "") -> str:
    """A wire between two components that TouchDesigner drops. Each end is (its path, its
    token). ``written`` and ``kind``: the source's, as in ``no_out_ops``."""
    (s, made), (t, into) = source, target
    what = {"object": "an object", "panel": "a panel", "neither": "a component that is neither"}
    joins = (f"Connection {lbl} joins two components, from {what[_sort_of(made)]} ('{s}' "
             f"({made})) into {what[_sort_of(into)]} ('{t}' ({into})). ")
    if _sort_of(made) == "object" and into == "COMP:constraint":
        return (f"{joins}A Constraint COMP can be the parent of an object and has none itself, "
                f"so TouchDesigner drops the wire without an error. Remove it. A Constraint "
                f"COMP names the Actor COMPs it holds in its \"actor1\" and \"actor2\" "
                f"parameters.")
    into_t = f"an In op inside '{t.split('/')[-1]}'"
    way = f"To pass data, add {into_t}. {_built_empty.no_output(kind, s, written or s)}" \
        if kind else f"Add an Out op inside '{s.split('/')[-1]}' and {into_t} to pass data."
    return (f"{joins}TouchDesigner keeps such "
            f"a wire, the parent wire, only from an object (Null, Geometry, Camera, Light ...) "
            f"into an object other than a Constraint, or from a panel (Container, Text, "
            f"Button ...) into a panel, and drops any other without an error. {way}")


def _to_know(comps: List[str], by: Optional[str]) -> str:
    """What makes the In and Out ops known of components that one parameter fills: a .tox is
    read when the ``external_tox`` field names it, and nothing else is."""
    many = len(comps) > 1
    named = " and ".join(f"'{c}'" for c in comps)
    if by == "externaltox":
        return (f"give the file{'s' if many else ''} of {named} in the \"external_tox\" field "
                f"instead: the build reads the{'ir' if many else ''} In and Out ops")
    return (f"list the In and Out ops of {named} inside {'them' if many else 'it'} as well, "
            f"under the names they have there")


def no_data(lbl: str, source: str, target: str, outs: List[str], ins: List[str],
            by: Optional[str] = None) -> str:
    """A parent wire that may have been meant for data: the target's In ops, or the source's
    Out ops, stay without a wire (ticket 231). Both tools warn. ``by``: the parameter that
    fills the other end (``filled_by``), whose ops are not known here then."""
    idle, lacks, end = (f"In op {_some(ins)} of '{target}' gets nothing", "Out", source) if ins \
        else (f"Out op {_some(outs)} of '{source}' feeds nothing", "In", target)
    why = (f"because '{end}' has no {lacks} op. If the wire is for data, add an {lacks} op "
           f"inside '{end}'.") if by is None else (
        f"because the {lacks} ops of '{end}' are not known here: its \"{by}\" parameter fills "
        f"it when TouchDesigner loads the file. If the wire is for data, {_to_know([end], by)}.")
    return (f"Connection {lbl} is the parent wire of the two components: '{target}' moves with "
            f"'{source}', and no data goes through it. {idle}, {why}")


def may_lose_it(lbl: str, comps: List[str], said: Optional[str] = None) -> str:
    """The parent wire at components whose type a .tox decides (``typed_by_a_tox``). ``said``:
    what is said of that wire already. Both tools warn (ticket 299)."""
    named = " and ".join(f"'{c}'" for c in comps)
    said = said or f"Connection {lbl} is the parent wire of the two components."
    names, that = ("its \"externaltox\" parameter names", "that") if len(comps) == 1 else (
        "their \"externaltox\" parameters name", "one")
    return (f"{said} TouchDesigner takes the type of {named} from the .tox {names}. If {that} "
            f"holds a Base COMP, as every .tox that td_build_project writes does, the wire is "
            f"gone without an error, for a Base COMP has no parent. It stays when the .tox "
            f"holds a COMP of the type the design gives.")


def _fills(source: Tuple[str, Optional[str]], target: Tuple[str, Optional[str]]) -> str:
    """Which parameters fill two components, each (its path, that parameter)."""
    (s, s_by), (t, t_by) = source, target
    return ((f"the \"{s_by}\" parameter fills both '{s}' and '{t}'" if s_by == t_by else
             f"the \"{s_by}\" parameter fills '{s}' and the \"{t_by}\" parameter '{t}'")
            + " when TouchDesigner loads the file")


# Read in TouchDesigner 2025.33550 (ticket 299): of two components of the same one of these
# types, both filled by ``externaltox`` or both by ``clone``, a wire from an Out op is never
# there after loading. No other pair was read: two types, two parameters, any other type.
_READ_FILLED = frozenset(f"COMP:{k}" for k in ("base", "geo", "null", "blend", "container",
                                               "text"))
# ... and a clone gets its wire when it lists its In and Out ops as well: read for these.
_CLONES_THAT_LIST = frozenset(("COMP:base", "COMP:geo", "COMP:container"))


def read_as_dropped(source: Tuple[str, Optional[str]], target: Tuple[str, Optional[str]]) -> bool:
    """Whether a wire of data between two filled components, each (its token, the parameter
    that fills it), was read to be dropped."""
    return source == target and source[0] in _READ_FILLED and \
        source[1] in ("externaltox", "clone")


def never_joined(lbl: str, source: Tuple[str, Optional[str]], target: Tuple[str, Optional[str]],
                 token: str, example: Tuple[str, str]) -> str:
    """A wire of data between two components that parameters fill (``read_as_dropped``). What
    works was read too: the In op has to be there when TouchDesigner reads the wire, so the
    target's have to be known to the build. Each end as in ``_fills``; ``token``: the target's;
    ``example``: the two ends as a wire writes them."""
    t, by = target
    way = _to_know([t], by) if by != "clone" or token in _CLONES_THAT_LIST else (
        f"save the component that '{t}' clones as a .tox and give that file for '{t}' in the "
        f"\"external_tox\" field, without the clone: the build reads the In and Out ops")
    return (f"Connection {lbl} joins two components that are filled from elsewhere: "
            f"{_fills(source, target)}. TouchDesigner drops a wire of data between them without "
            f"an error. To pass data, {way}. Then wire an Out op to an In op, e.g. "
            f"\"from\": \"{example[0]}\", \"to\": \"{example[1]}\".")


def names_no_out_op(consumer, comp: str, by: Optional[str], example: str) -> str:
    """A wire of data that starts at a component a parameter fills, and at no Out op of it."""
    return (f"Cannot wire {_who(consumer)} from component '{comp}': a component is never "
            f"itself a data source; name its Out op, e.g. \"from\": \"{example}\". The "
            f"\"{by}\" parameter fills '{comp}' when TouchDesigner loads the file, so its Out "
            f"ops are not known here.")


def both_filled(lbl: str, source: Tuple[str, Optional[str]], target: Tuple[str, Optional[str]],
                parent: bool = False) -> str:
    """A wire between two components that parameters fill, of a pair nobody read, or their
    ``parent`` wire, which a design may have meant for data. Each end as in ``_fills``. Both
    tools warn."""
    (s, s_by), (t, t_by) = source, target
    fills = f"{_fills(source, target)}, so their Out and In ops are not known here."
    way = _to_know([s, t], s_by) if s_by == t_by else \
        f"{_to_know([s], s_by)}, and {_to_know([t], t_by)}"
    if parent:
        return (f"Connection {lbl} is the parent wire of the two components, and no data goes "
                f"through it: {fills} If the wire is for data, {way}.")
    return (f"Connection {lbl} was not checked: {fills} The build writes the wire as given; "
            f"TouchDesigner drops it without an error if it does not fit. To have it checked, "
            f"{way}.")


def one_parent(target: str, token: str, slot: int, w: dict, more: int = 0) -> str:
    """A parent wire past the one input a component has for it."""
    others = f" ({more} more wire(s) like it)" if more else ""
    way = ", or join the parents in a Blend COMP, which takes several" \
        if _sort_of(token) == "object" else ""
    return (f"Connection {w['label']} would take input {slot} of '{target}' ({token}), which "
            f"has one parent, at input 0{others}. TouchDesigner drops such a wire without an "
            f"error. Remove it{way}.")


def into_itself(lbl: str, comp: str) -> str:
    return f"Connection {lbl} wires component '{comp}' into itself."


def input_problem(target: str, optype: str, max_inputs: int, slot: int, w: dict,
                  more: int = 0, reference: Optional[str] = None,
                  family: Optional[str] = None) -> str:
    """A wire to an input an ordinary operator does not have. ``family``: of the source,
    when that is why the wire does not set the parameter ``reference`` either."""
    from_core = "takes no inputs" if max_inputs == 0 else (
        f"has {max_inputs} input" + ("" if max_inputs == 1 else "s")
        + f", numbered from 0 (input {max_inputs - 1} is the last)")
    if reference and family:
        from_core += (f" (a {family} sets nothing here: its \"{reference}\" parameter reads a "
                      f"{source_family(optype)})")
    elif reference and max_inputs == 0:
        from_core += (f" (its first wire only sets its \"{reference}\" parameter, so it "
                      f"takes one wire, as input 0)")
    how = (f"asks for input {slot}" if w.get("input") is not None
           else f"is wire {slot + 1} into it (wires without a number take the free inputs "
                f"in order), so it would take input {slot}")
    others = f" ({more} more wire(s) past the last input)" if more else ""
    reads = _NAMES_ITS_SOURCE.get(optype) if max_inputs == 0 else None
    way = (f"wire, and name its source in the \"{reads}\" parameter." if reads else
           "wire, or wire it into an operator that takes more inputs.")
    return (f"Connection {w['label']} {how} of '{target}' ({optype}), which {from_core}; "
            f"that is an input it does not have{others}. TouchDesigner leaves such a wire "
            f"out when the file opens, without an error. Remove the {way}")


def sets_source(family: Optional[str], optype: str) -> bool:
    """Whether a wire from an operator of ``family`` sets the source parameter of the
    conversion operator ``optype`` (its OPType or its token): only the family it reads does
    (``source_family``). A SOP into a CHOP to SOP is the shape it changes, a CHOP into a TOP
    to CHOP its sample positions (ticket 174). A family that is not known here ("", or the
    COMP itself when its Out ops are not known) is taken for the one it reads."""
    return str(family or "").upper() in ("", "COMP", source_family(optype))


def _other_sources(params: dict, optype: str, reference: str) -> List[str]:
    """What a design names in the other source parameters of a conversion operator that reads
    several: ``primsdat``, ``verticesdat`` beside ``pointsdat``, ``input1top`` beside
    ``input0top``. "?" where only TouchDesigner can say. Where the parameter is called by the
    family alone (``top``) there is one source, whatever else ends in that word."""
    reads = source_family(optype).lower()
    if not reads or reference == reads:
        return []
    codes = {str(name).lower() for name in params}
    found = (source_named(_design.value_of(params, code)) for code in codes
             if code.endswith(reads) and code not in (reads, reference))
    return ["?" if named is None else named for named in found if named != ""]


def is_another_source(params: dict, optype: str, reference: str, home: List[str],
                      wired: List[str], top_names) -> bool:
    """Whether a wire repeats what another source parameter of the conversion operator names
    already: it is that source and does not set ``reference`` too. Written as the points of a
    DAT to SOP, the table of its primitives gives another shape without a word (ticket 286).
    ``home`` and ``wired``, where the operator stands and where the wire comes from, are
    names from the design's top level down."""
    return any(named.split("/").count("..") <= len(home)     # above the design: another one
               and _may_be_one(named, home, wired, top_names)
               for named in _other_sources(params, optype, reference))


def seen_from(source: str, scope: str) -> str:
    """A wire's source by the path an operator in ``scope`` sees it by. Both are paths below
    the project, as the builder settles them (``toe_builder_bridge._settle_wire``); ``scope``
    is "" at the top level. The way down to the scope is taken off; all of the rest is the
    path: ``shape/out1``, not ``out1``."""
    if scope and source.startswith(scope + "/"):
        return source[len(scope) + 1:]
    return source


_ONE_OP = re.compile(r"""\s*op\(\s*(['"])([^'"]*)\1\s*\)(?:\.path)?\s*""")
_PATH = re.compile(r"[\w./]+")


def source_named(value) -> Optional[str]:
    """The one operator a source parameter's value names, as the design writes it: a plain
    path, or the path in ``op('...')``. "" for a value with nothing in it, which names none.
    None when only TouchDesigner can say (any other expression, a pattern, a list)."""
    if value is None:
        return ""
    try:
        text, expr, promoted = _values.value_and_expr("", "", value)
    except ValueError:      # an object that is no value: the build says so itself
        return None
    if expr is None and promoted and isinstance(text, str) and _values.is_expression(text):
        expr = text
    if expr is not None:
        found = _ONE_OP.fullmatch(str(expr))
        text = found[2].strip() if found else ""
        return text if _PATH.fullmatch(text) else None
    text = "" if text is None else text
    if not isinstance(text, str):
        return None
    text = text.strip()
    return text if not text or _PATH.fullmatch(text) else None


def _may_be_one(named: str, home: List[str], wired: List[str], top_names) -> bool:
    """Whether the path a source parameter gives, read from an operator in ``home``, can be
    the operator a wire comes from. ``home`` and ``wired`` are names from the design's top
    level down. Yes also where one path is inside the other (``shape`` and ``shape/out1``)
    and where the path leaves the design: what is above it is not known here."""
    parts, at = [p for p in named.split("/") if p and p != "."], list(home)
    if named.startswith("/"):
        parts = below_root(parts, top_names)
        if not parts or parts[0] not in top_names:
            # No path of this design. A .tox is loaded anywhere, so its end decides.
            return any(short and long[-len(short):] == short for long, short in
                       ((parts, wired), (parts[:-1], wired), (parts, wired[:-1])))
        at = []
    for part in parts:
        if part != "..":
            at.append(part)
        elif at:
            at.pop()
        else:
            return True
    return all(a == b for a, b in zip(at, wired))


def two_sources(target: str, optype: str, reference: str, named: str, w: dict,
                out_op: Optional[str] = None) -> str:
    """A conversion operator whose wire and source parameter name two operators. ``out_op``:
    the one the build takes, of a component whose wire names none."""
    source = w["from"] + (f"/{out_op}" if out_op else "")
    return (f"Connection {w['label']} and the \"{reference}\" parameter of '{target}' "
            f"({optype}) name two operators, '{source}' and '{named}'. It reads only the "
            f"one its parameter names, so the wire would do nothing. Remove the wire, or "
            f"leave \"{reference}\" out and the wire sets it.")


_NAME_TOKEN = re.compile(r"[A-Za-z_][\w./]*")


def parameter_names(node: dict, listed: Optional[dict] = None) -> set:
    """Every operator name a node's parameter values mention (plain values, expressions,
    ``op('...')`` paths, space-separated lists), by its last path segment. The parameters
    are the merged set the builder writes (core/design.py): ``params``, ``parameters``,
    the node's ``expressions`` and ``listed``, its share of the expressions listed apart."""
    try:
        params = _design.merged_params(node, listed)
    except ValueError:      # a parameter key that is not an object: the build refuses it
        params = {}
    texts = []
    for v in map(_values.plain, params.values()):
        if isinstance(v, dict):
            texts.extend(x for k, x in v.items() if k in ("value", "expr", "expression"))
        else:
            texts.append(v)
    return {t.rstrip("/").split("/")[-1] for x in texts if isinstance(x, str)
            for t in _NAME_TOKEN.findall(x)}


# A Feedback operator's parameter names the end of its loop; the start comes by a wire.
_LOOP_END = {"feedbackTOP": "top", "feedbackPOP": "targetpop"}


def input_note(target: str, optype: str, min_inputs: int, wired: int) -> str:
    """An ordinary operator with fewer wires than it needs: work in progress, a hint. A
    Feedback operator is told that its parameter is not that wire (ticket 251)."""
    head = (f"'{target}' ({optype}) has {wired} of the {min_inputs} input wire(s) it needs; "
            f"TouchDesigner shows it with an error until it is wired.")
    if optype in _LOOP_END:
        return (f"{head} Its \"{_LOOP_END[optype]}\" parameter names the end of the loop "
                f"only: wire what the loop starts from into input 0 as well.")
    return f"{head} Fine while the network is being built."


def source_note(target: str, optype: str, reference: str, ws: List[dict]) -> str:
    """A conversion operator nothing gives a source: no parameter, and no wire from the
    family it reads. ``ws`` are the wires it does have."""
    reads = source_family(optype)
    wired = (f" {ws[0]['label']} is no {reads}, so it does not set it."
             if len(ws) == 1 else "")
    return (f"'{target}' ({optype}) has no source: its \"{reference}\" parameter names no "
            f"operator and no wire from a {reads} sets it.{wired} Wire a {reads} into it, or "
            f"set \"{reference}\". Fine while the network is being built.")


def layer_mix_note(target: str, node: dict, listed: Optional[dict] = None) -> Optional[str]:
    """A Layer Mix TOP without a wire whose Size is left at "firstinput": it shows nothing but
    an error, also when its layers are named by parameter (lay0top), measured in 2025.33070."""
    size = None
    try:
        params = _design.merged_params(node, listed)
    except ValueError:
        params = {}
    for k, v in params.items():
        if str(k).lower() == "size":
            v = _values.plain(v)
            if isinstance(v, dict) and (v.get("expr") or v.get("expression")):
                return None  # only TouchDesigner can say what it is
            size = v.get("value") if isinstance(v, dict) else v
    if str(size or "firstinput").replace(" ", "").lower() != "firstinput":
        return None
    return (f"'{target}' (layermixTOP) has no wire, and its size \"firstinput\" (the default) is "
            f"taken from the first wire; TouchDesigner shows it with an error. Layers named by "
            f"parameter (lay0top) do not count: set size to \"outputres\", or wire its first "
            f"layer.")


def empty_sop_note(target: str, node: dict, listed: Optional[dict] = None, wired: bool = False,
                   again: Optional[str] = None) -> Optional[str]:
    """A DAT to SOP that comes out empty when it makes its own geometry (read in 2025.33550),
    or None. It takes both tables: with one of points alone and "build" left at "dat", the
    table of primitives, it holds nothing and shows an error; with one of primitives alone it
    holds nothing and shows none. Which shape the points make is the design's to say.
    ``wired``: a wire sets "pointsdat". ``again``: the label of one that does not, because it
    comes from a table that another parameter names. With no table at all: ``source_note``."""
    try:
        params = _design.merged_params(node, listed)
    except ValueError:      # the build refuses it
        return None
    points = _design.value_of(params, "pointsdat")
    if _values.is_raw(points) and _values.is_empty(_values.plain(points)):
        return None         # empty on purpose
    if not wired and _values.is_empty(points):
        if not _other_sources(params, "dattoSOP", "pointsdat"):
            return None
        wire = (f" ({again} comes from a table another parameter names, so it does not set it)"
                if again else "")
        return (f"'{target}' (dattoSOP) names no table of points{wire}: TouchDesigner shows it "
                f"empty, whatever its other tables hold. Name it in \"pointsdat\".")
    if not _values.is_empty(_values.plain(_design.value_of(params, "primsdat"))):
        return None
    build = _values.plain(_design.value_of(params, "build"))
    if isinstance(build, dict):
        if build.get("expr") or build.get("expression"):
            return None     # only TouchDesigner can say what it is
        build = build.get("value")
    if str(build or "dat").replace(" ", "").lower() not in ("dat", "useprimitivedat"):
        return None
    return (f"'{target}' (dattoSOP) names no table of primitives, and its \"build\" is \"dat\" "
            f"(the default), which makes the geometry from that table alone; TouchDesigner "
            f"shows it empty, with an error, whatever points it has. Name the table in "
            f"\"primsdat\", or set \"build\" to the way the points are joined (\"all\": one "
            f"primitive through all of them).")


def family_of(node: dict, scope_name: Optional[str]) -> str:
    """The family of the token the builder writes for an operator, or ""."""
    try:
        return _design.token(node, scope_name or _design.PROJECT_ROOT).partition(":")[0]
    except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
        return ""


def design_wire_problems(design: dict,
                         component_inputs: Optional[Callable[[dict], Any]] = None,
                         input_limits: Optional[Callable[[dict, Optional[str]], Any]] = None,
                         notes: Optional[List[str]] = None,
                         listed: Optional[Dict[int, dict]] = None,
                         missing: Optional[List[dict]] = None,
                         docked_specs: Optional[dict] = None,
                         docked: Optional[Dict[str, str]] = None,
                         written_at: Optional[Callable[[dict, int], Optional[str]]] = None,
                         as_tox: bool = False,
                         misfits: Optional[List[dict]] = None,
                         reached: Optional[set] = None,
                         unchecked: Optional[List[dict]] = None,
                         joined: Optional[List[dict]] = None,
                         counted: Optional[List[dict]] = None,
                         repeated: Optional[set] = None,
                         empty: Optional[List[str]] = None) -> List[str]:
    """Every wire problem in a builder design, at any depth: wires that cannot be read,
    two wires on one input, an input number a component does not have, a wire that
    enters or leaves a component the design defines other than through its In and Out
    ops (see the module text), an input an ordinary operator does not have, a wire and a
    source parameter of a conversion operator that name two operators.
    ``component_inputs(node)`` -> (In op names in connector order, index authority, tox,
    Out op names, the families of the In ops and of the Out ops by name) for a palette /
    external_tox node, or None when they are not known here.
    With it the wires of such a component are judged below the top level
    (``into_loaded``, ``out_of_loaded``); those of the design's own list are the
    component-wiring stage's.
    ``input_limits(node, scope name)`` -> (OPType, minimum, maximum inputs, reference) of
    an ordinary operator, or None when its type is not known (never judged then);
    reference names the parameter a conversion operator's first wire sets (that operator
    then takes one wire though TouchDesigner gives it no input), else None.
    ``notes``, when given, receives one hint per operator with fewer wires than it needs,
    and per conversion operator without a source.
    ``listed`` is the map of the expressions listed apart from their operators
    (core/design.py ``listed_expressions``; read here when not given): a parameter set that
    way counts like any other.
    ``missing``, when given, receives each end of a wire, at any depth, that names no
    operator: {"entry": where the wire is written (inside a component a path below the top
    level), "end": "from" or "to", "nested": whether the entry is such a path, "sentence":
    ``no_such_operator``}. The build stops on them before a file is written; td_validate's
    reference stage reports them all.
    ``docked_specs``: see ``names_an_operator``. ``docked``: the helper DATs the build docks
    (core/node_layout.py ``docked_paths``); with it a source that only looks like one
    (``noise1_pixel``) is missing too. ``written_at``: ``inputs_at`` of the design
    as the caller wrote it, for the wires written on a top-level operator. ``as_tox``: an
    operator that names a ``"parent"`` stands in it, as the ``.tox`` build reads it.
    ``misfits``, when given, receives each wire, at any depth, that joins two families:
    {"entry", "nested"} as in ``missing``, "families": (source's, target's), "sentence":
    ``two_families``}. The build stops on them too; td_validate's logical stage reports
    them (ticket 216).
    ``unchecked``, when given, receives one entry per component a parameter fills that has a
    wire from one of its outputs: {"component": its path below the top level, "nested",
    "sentence": ``not_checked``}. Both tools warn (ticket 236). A wire that ``misfits`` or
    ``missing`` got is not among them.
    ``reached``, when given, receives the ``id`` of each ordinary operator's object with a wire
    on its first input, as TouchDesigner places it; a wire that only sets a source parameter
    (CHOP to TOP) is on none.
    ``joined``, when given, receives each parent wire between two components
    (``parent_link``): {"pair": (the target's path below the top level, the source's, by its
    name alone in the "parent" form), "entry", "nested" as in ``missing``, "sentence":
    ``no_data``, ``both_filled`` or None, "unseen": whether it is the second}. It is written
    into the target's own ``inputs`` and takes no Out op; both tools warn with the sentence
    (ticket 231). A wire from ``s/out1`` between two components that parameters fill is
    reported here too, for its sentence: its "pair" is None, and it is written as any other.
    ``counted``, when given, receives one entry per component whose numbered wires reach
    another In op than its list has in that place: {"entry", "nested"} of the first of them as
    in ``missing``, "sentence": ``counted_by_name``}. Both tools warn of them (ticket 277).
    ``repeated``, when given, receives the ``id`` of each conversion operator's object whose
    first wire comes from what another of its source parameters names
    (``is_another_source``): the build does not set the first one from it (ticket 286).
    ``empty``, when given, receives a sentence for each DAT to SOP that comes out empty though
    a table reaches it (``empty_sop_note``). Both tools warn."""
    problems: List[str] = []
    not_seen: Dict[Tuple[str, str], List[str]] = {}   # (component, what fills it) -> its wires
    turned_down: set = set()    # (its component, its label) of a wire in misfits or missing
    if not isinstance(design, dict):
        return problems
    homes = parent_homes(design, docked) if as_tox else {}
    parents = parents_of(homes)
    if listed is None:
        try:
            listed = _design.listed_expressions(design)[0]
        except Exception:  # noqa: BLE001 -- lists that cannot be walked set nothing
            listed = {}
    top_names: set = set()  # the nodes of the design's own list
    uncounted: set = set()  # names a wire reaches that no input count below includes
    short: List[Tuple[str, str]] = []  # (name, hint) of operators wired below their minimum

    def limits_of(node, scope_name):
        if input_limits is None or not isinstance(node, dict) or node.get("palette") \
                or node.get("external_tox") or node.get("externaltox"):
            return None
        try:
            got = input_limits(node, scope_name)
        except Exception:  # noqa: BLE001 - a type that cannot be resolved is not judged
            return None
        if not got or len(got) != 4 or str(got[0]).endswith("COMP"):
            return None
        return got

    def walk(scope_label, scope_name, ops, conns, nested, top, carried, outer=()):
        nodes: Dict[str, dict] = {}
        name_of: Dict[int, str] = {}    # a node with no name goes by its place in the list
        for key, listed_here in (("operators", ops), ("containers", nested)):
            for i, o in enumerate(listed_here if isinstance(listed_here, list) else []):
                if isinstance(o, dict):
                    name = o.get("name", "container") if key == "containers" else o.get("name")
                    name = name if _design.usable_name(name) else f"{key}[{i}]"
                    name_of[id(o)] = name
                    nodes.setdefault(name, o)
        ops = [o for o in ops if isinstance(o, dict)] if isinstance(ops, list) else []
        nested = [c for c in nested if isinstance(c, dict)] if isinstance(nested, list) else []
        if top:
            top_names.update(nodes)
        nested_ids = {id(c) for c in nested}
        inside = {n for n, o in nodes.items()
                  if not o.get("palette") and (is_comp_with_children(o) or id(o) in nested_ids)}
        defined = set(inside)   # ... whose children the design lists on the node itself
        no_inputs: set = set()  # components already told they have no In ops
        bare: Dict[str, List[dict]] = {}  # wires into a defined component, no In op named
        loaded: Dict[str, Any] = {}     # palette / external_tox component -> its connectors
        into: Dict[str, List[dict]] = {}    # ... and the wires into it, below the top level
        by_name: Dict[str, List[tuple]] = {}    # numbers that reach another In op than listed
        io: Dict[str, tuple] = {}

        def in_out(name):
            """(In op names, Out op names) of a component the design defines, in
            connector order: the builder's own reading (core/design.py)."""
            return tuple([e["name"] for e in found] for found in ends_of(name))

        def ends_of(name):
            if name not in io:
                io[name] = _design.connectors(nodes[name], listed)
            return io[name]

        def as_listed(name):
            """The In ops of such a component as its list has them, ``connectorder`` read."""
            return [e["name"] for e in _design.connectors(nodes[name], listed, True)[0]]

        def connectors_of(name):
            """``component_inputs`` of a palette / external_tox component of this list."""
            node = nodes.get(name) or {}
            if name not in loaded:
                known = component_inputs and name not in inside and is_reference(node)
                loaded[name] = component_inputs(node) if known else None
            return loaded[name]

        def from_parent(w):
            """The operator a wire comes from in the "parent" form: the one of that name in
            the parent the wire says (``p/out1``) or both ends stand in. None outside it."""
            s = w["source"]
            parent, name = s if len(s) == 2 and s[0] in parents else (w.get("home"), s[0])
            return next((o for o in ops if parent and o.get("parent") and o.get("name") == name
                         and _design.parent_name(o["parent"]) == parent), None) if top else None

        def source_of(w):
            """(family, Out op name) of the operator a wire comes from, by ``taken``. The
            family is "" when it is not known. The name is None unless the wire leaves the Out
            op to the build, and there is one it takes."""
            family, outs, _ = taken(w) or ("", (), "")
            left_open = len(w["source"]) == ups(w["source"]) + 1 and len(outs) == 1
            return family or "", outs[0] if left_open else None

        def no_source(node, ws, lim):
            """Whether nothing gives a conversion operator its source. Not said of one that
            reads several and names another of them (a DAT to SOP: ``empty_sop_note``)."""
            try:
                params = _design.merged_params(node, listed.get(id(node)))
            except ValueError:      # the build refuses it
                return False
            return (_values.is_empty(_design.value_of(params, lim[3]))
                    and not _other_sources(params, lim[0], lim[3])
                    and not any(sets_source(source_of(w)[0], lim[0]) for w in ws))

        def standing(name, home):
            """The operator ``name`` a wire's end means: in the "parent" form one name can
            stand in two places (ticket 217), and the ends of ``w`` stand in ``home``."""
            if not (top and parents):
                return nodes.get(name) or {}
            return next((o for o in ops + nested if name_of[id(o)] == name and home == (
                _design.parent_name(o["parent"]) if o.get("parent") else None)), {})

        def family_at(name, home):
            """The family of the operator ``standing`` there, "" when there is none."""
            node = standing(name, home)
            return family_of(node, scope_name) if node else ""

        def is_component(name, home):
            """Whether that operator is a COMP the design writes itself."""
            return family_at(name, home) == "COMP" and not is_reference(standing(name, home))

        def left_empty(node):
            """The type of a component TouchDesigner fills when it makes one and a build
            leaves empty; "" for any other (core/built_empty.py)."""
            return _built_empty.left_empty(node, listed.get(id(node)))

        def lists_some(node):
            """Whether the design lists operators in this very component. ``inside`` goes by
            the name, which another one can have in another parent."""
            return not node.get("palette") and (
                is_comp_with_children(node) or id(node) in nested_ids)

        def taken(w):
            """(family, the Out ops it can be, the path) of the operator a wire comes from, on
            this level or above it. Of a component, that is the Out op the wire takes: of one
            the design defines, of a registered palette component, and of an external .tox the
            build has read. None when it is not known, or said elsewhere."""
            s, up = w["source"], ups(w["source"])
            if up > len(outer) or up == len(s):
                return None     # above the design
            (level, made), (head, *inner) = outer[-up] if up else (nodes, defined), s[up:]
            node = (level.get(head) if up else standing(head, w.get("home"))) or {}
            inner = "/".join(inner)
            shown = "/".join(s[:up + 1]) if up else path_of(head)
            known = component_inputs(node) if component_inputs and is_reference(node) else None
            if head in parents and not up:
                return family_at(inner, head), [inner], shown
            if head in made or (not up and lists_some(node)
                                and not is_reference(nodes.get(head) or {})):
                outs = [e for e in _design.connectors(node, listed)[1]
                        if not inner or e["name"] == inner]
                return outs[0]["family"] if outs else "", [e["name"] for e in outs], shown
            if known:
                name = out_of_loaded(head, "", known[3], known[1], inner or None, "")[0]
                return known[5].get(name), [name] if name else [], shown
            if is_reference(node):
                return None
            family = family_of(node, scope_name) if node else ""
            if not node and ("/".join([*scope_label.split("/")[:-up], head]) in (docked or {})
                             if up else head in helpers):
                family = "DAT"      # a helper DAT the build docks
            if inner and (family == "COMP" or not out_suffix(inner)):
                return None
            return family, [], shown

        def out_end(w):
            """(family, how to name it) of a wire's source; None as ``taken`` says."""
            family, outs, shown = taken(w) or (None, None, None)
            if outs is None:
                return None
            return family, f"'{shown}' (Out op '{outs[0]}' is {family})" if outs else \
                f"'{shown}' ({family})"

        def in_end(name, in_op):
            """``out_end`` for an In op of the component a wire goes into."""
            family = connectors_of(name)[4].get(in_op) if name not in defined else next(
                (e["family"] for e in ends_of(name)[0] if e["name"] == in_op), "")
            return family, f"'{path_of(name)}' (In op '{in_op}' is {family})"

        def judge_families(w, target, lim=None, filled=("", "")):
            """``lim``: ``limits_of`` the target; a conversion operator takes its first wire
            from the family it converts. ``filled``: ``two_families``'s."""
            if w.get("told"):       # refused already, or nobody knows its ends
                return
            reads = lim and lim[3] and source_family(lim[0])
            source = out_end(w) if misfits is not None else None
            head, *inner = w["source"]
            if inner and target[0] == "COMP" and head not in inside \
                    and is_component(head, w.get("home")):
                node = standing(head, w.get("home"))
                if filled_by(node, listed.get(id(node))):   # of any family, but never a COMP
                    source = "an Out op", f"'{path_of(head)}' (Out op '{'/'.join(inner)}')"
            if not source or not source[0] or not target[0] or source[0] in (target[0], reads):
                return
            said = two_families(source, target, filled)
            turned_down.add(("" if top else scope_label, w["label"]))
            if all(m["sentence"] != said for m in misfits):    # a wire written twice: once
                misfits.append({"entry": w.get("entry"), "nested": w.get("nested", False),
                                "families": (source[0], target[0]), "sentence": said})

        def lost(w, target, lim):
            """Whether a wire of this level comes from a conversion operator's own family and
            the operator has no input for it (all but three): it sets no parameter, and
            TouchDesigner drops it. A parameter that names its source is no help: it does
            not read that family (ticket 232)."""
            if not lim or not lim[3] or lim[2] or w["source"][0] == "..":
                return False
            family = (out_end(w) or ("",))[0]
            return bool(family) and family == family_at(target, w.get("home"))

        def sets_a_parameter(w, lim):
            """Whether the build sets a conversion operator's source parameter from this
            wire, its first, whose source lies above: then the wire itself may be dropped.
            Said here too: a source up there that names nothing."""
            s, up = w["source"], ups(w["source"])
            if not lim or not lim[3]:
                return False
            if up > len(outer) or up == len(s):
                return True     # above the design, where nothing is known
            (level, made), above = outer[-up], scope_label.split("/")[:-up]
            node, inner = level.get(s[up]), "/".join(s[up + 1:])
            # The Out op the parameter names, by the rules of a component on this level.
            comp, say, target = "/".join([*above, s[up]]), "/".join(s[:up + 1]), w["to"]
            known = component_inputs(node) if component_inputs and is_reference(node or {}) \
                else None
            if s[up] in made:
                outs = [e["name"] for e in _design.connectors(node, listed)[1]]
                if inner and inner not in outs:
                    problems.append(not_an_out_op(w["label"], comp, outs, say))
                elif not inner and len(outs) != 1:
                    problems.append(which_out_op(target, comp, outs, say) if outs
                                    else no_out_ops(target, comp, say))
            elif known:
                problem = out_of_loaded(comp, known[2], known[3], known[1], inner or None,
                                        target, say)[1]
                if problem:
                    problems.append(with_place(problem, w.get("entry"), "from"))
            by = inner and node and s[up] not in made and not is_reference(node) \
                and filled_by(node, listed.get(id(node)))
            if by:
                not_seen.setdefault((comp, by), []).append(w["label"])
            elif docked is not None and missing is not None \
                    and "/".join([*above, *s[up:]]) not in docked and (
                        node is None or (inner and s[up] not in made and not is_reference(node))):
                names_nothing(w, "from", "/".join(s[up:]), ("/".join(above) or None, level))
            family = (out_end(w) or ("",))[0]
            # One without an input of its own takes no wire: another family is said as such.
            return sets_source(family, lim[0]) or not (lim[2] or lim[0].endswith(family))

        def seat(o):
            """Where an operator of this list stands; in the "parent" form, in the parent it
            names."""
            if top:
                return [p for p in str(o.get("parent") or "").split("/") if p][-1:]
            return scope_label.split("/")

        def wired_from(w, node):
            """The path a wire into ``node`` comes from, from the design's top level down, with
            the Out op it takes; None above the design, where nothing is known."""
            s, up = w["source"], ups(w["source"])
            if up > len(outer) or up == len(s):
                return None
            out_op = source_of(w)[1]
            there = nodes.get(s[0]) if s[0] in parents else from_parent(w) or nodes.get(s[0])
            return ((seat(node)[:-up] if up else seat(there or {})) + s[up:]
                    + ([out_op] if out_op else []))

        def repeats(w, node, lim):
            """``is_another_source`` for a wire into the conversion operator ``node``."""
            try:
                params = _design.merged_params(node, listed.get(id(node)))
            except ValueError:      # the build refuses it
                return False
            wired = wired_from(w, node)
            return bool(wired) and is_another_source(params, lim[0], lim[3], seat(node), wired,
                                                     top_names)

        def disagreement(node, shown, ws, lim):
            """The sentence for a conversion operator with a wire and a source parameter
            that name two operators, or None."""
            try:
                params = _design.merged_params(node, listed.get(id(node)))
            except ValueError:      # a parameter key that is not an object: the build refuses it
                return None
            # of two spellings the one the build writes (ticket 211)
            named = source_named(_design.value_of(params, lim[3]))
            if not named:
                return None

            if named.startswith("/") and top and node.get("parent"):
                return None     # a .toe build does not read "parent": it sits elsewhere there
            for w in ws:
                wired = wired_from(w, node)
                if wired is None:
                    continue
                family, out_op = source_of(w)
                # A wire into an input of the operator's own (sets_source) is no source
                if lim[2] and family != source_family(lim[0]):
                    continue
                if is_another_source(params, lim[0], lim[3], seat(node), wired, top_names):
                    continue
                if not _may_be_one(named, seat(node), wired, top_names):
                    return two_sources(shown, lim[0], lim[3], named, w, out_op)
            return None

        def component_at(name, home, out):
            """A component of this list at the end of a wire, as ``parent_link`` reads it
            (``out``: as the source); None for any other end."""
            node = standing(name, home)
            if not node or is_reference(node):
                return None
            try:
                made = _design.token(node, scope_name or _design.PROJECT_ROOT,
                                     as_container=id(node) in nested_ids)
            except Exception:  # noqa: BLE001 -- a type that cannot be read; the build names it
                return None
            if not made.startswith("COMP:"):
                return None
            # The component itself is asked, not its name: in the "parent" form another one
            # of that name can stand elsewhere, and hold something else.
            full = is_comp_with_children(node) or id(node) in nested_ids or (
                None if filled_elsewhere(node, listed.get(id(node))) else False)
            ends = [e["name"] for e in _design.connectors(node, listed)[out]] if full else []
            if top and not home and name in parents:    # what names it as its "parent"
                full = True
                ends += [e["name"] for e in _design.connectors({"operators": [
                    o for o in ops if o.get("parent")
                    and _design.parent_name(o["parent"]) == name]}, listed)[out]]
            return made, full, ends

        def joins(w, s, d):
            """``parent_link`` for a wire of this list, whose ends are ``s`` and ``d``; False
            when it is refused here."""
            if s[0] == ".." or len(s) > 2 or len(d) > 2:
                return None
            home = w.get("home")
            ends = [component_at(p[0], home, p is s) for p in (s, d)]
            if None in ends:
                return None
            source, target = (placed_at(w, p[0]) for p in (s, d))
            kind = left_empty(standing(s[0], home)) if ends[0][1] is False else ""
            if len(s) + len(d) > 2 or s == d:
                # 'geo1/in1' and 'geo1' to 'geo1', where the design lists nothing in geo1
                for end, parts, comp, (made, full, _ops) in (("from", s, source, ends[0]),
                                                             ("to", d, target, ends[1])):
                    if full is not False or not _sort_of(made) or not (
                            len(parts) > 1 or s == d):
                        continue
                    if s == d:
                        said = into_itself(w["label"], comp)
                    elif parts is s and (kind or len(s) == 2 and out_suffix(s[1])):
                        said = no_out_ops(d[0], comp, written(w, s[0]), kind)
                    else:
                        said = (not_an_out_op if parts is s else not_an_in_op)(
                            w["label"], comp, [], written(w, parts[0]))
                    problems.append(said if s == d else with_place(said, w.get("entry"), end))
                    return False
                return None
            link = parent_link(*ends)
            if link is False:
                # A filled component may have the op; what its empty partner lacks is known.
                # A Constraint COMP has no parent, whatever is in it.
                end, (made, full, _outs), (into, holds, _ins) = "to", *ends
                if None not in (full, holds) or (
                        into == "COMP:constraint" and _sort_of(made) == "object"):
                    said = not_joined(w["label"], (source, made), (target, into),
                                      written(w, s[0]), kind)
                elif full is None:
                    said = no_in_ops(target, w["label"])
                else:
                    said, end = no_out_ops(d[0], source, written(w, s[0]), kind), "from"
                problems.append(with_place(said, w.get("entry"), end))
            elif link:
                groups.setdefault((d[0], home), []).append(
                    dict(w, source=s, parent=ends[1][0], unseen=link == UNSEEN))
                parent_wires.append((w, s[0], d[0], source, target, ends, link))
            return link

        def path_of(name):
            """A node of this list by its path below the top level."""
            return name if top else f"{scope_label}/{name}"

        def placed_at(w, name):
            """... and one that ends ``w``, which can stand in a parent."""
            return f"{w['home']}/{name}" if w.get("home") else path_of(name)

        def written(w, name):
            """... and as the wire wrote it: a wire written in a list above this one
            names the components on the way down."""
            return w.get("prefix", "") + name

        def judged_here(name):
            """The wires of this palette / external_tox component are judged by this walk,
            not by td_validate's component-wiring stage."""
            return (not top or bool(homes.get(name, set()) - {None})) \
                and connectors_of(name) is not None

        def names_nothing(w, end, name, at=None):
            """``at``: the place looked in and the names there, when it is not this list."""
            if missing is None:
                return
            said = no_such_operator(w["label"], end, name, *(at or (scope_label, nodes)))
            turned_down.add(("" if top else scope_label, w["label"]))
            if all(m["sentence"] != said for m in missing):    # a wire written twice: once
                missing.append({"entry": w.get("entry"), "end": end,
                                "nested": w.get("nested", False), "sentence": said})

        def as_data(w, s, d):
            """The two ends as a wire of data writes them, for an example."""
            return ("/".join([written(w, s[0]), *(s[1:] or ["out1"])]),
                    "/".join([written(w, d[0]), *(d[1:] or ["in1"])]))

        def out_of_an_unlisted(w, s, d):
            """A wire from ``c/out1``, where ``c`` is a component that lists nothing: not
            checked when a parameter fills it, else refused; so is ``c`` alone when it is one
            that TouchDesigner fills itself, and into the In op of a filled component. The
            wire, marked when all was said of it."""
            node, target = standing(s[0], w.get("home")), standing(d[0], w.get("home"))
            if lists_some(node):        # only another of its name lists nothing
                outs = [e["name"] for e in _design.connectors(node, listed)[1]]
                if len(outs) == 1 if len(s) == 1 else len(s) == 2 and s[1] in outs:
                    return w
                own = path_of(s[0]), outs, written(w, s[0])
                problems.append(not_an_out_op(w["label"], *own) if len(s) > 1 else
                                which_out_op(d[0], *own) if outs else
                                no_out_ops(d[0], own[0], own[2]))
                return dict(w, told=True)
            by, kind = filled_by(node, listed.get(id(node))), left_empty(node)
            fills = None if is_reference(target) or lists_some(target) \
                else filled_by(target, listed.get(id(target)))
            if by and fills and len(s) + len(d) > 2:    # nobody knows either end
                ends = (placed_at(w, s[0]), by), (placed_at(w, d[0]), fills)
                made, into = ((component_at(p[0], w.get("home"), p is s) or ("",))[0]
                              for p in (s, d))
                example = as_data(w, s, d)
                if len(s) < 3 > len(d) and read_as_dropped((made, by), (into, fills)):
                    problems.append(with_place(never_joined(
                        w["label"], *ends, into, example), w.get("entry"), "to"))
                elif len(s) == 1:
                    problems.append(with_place(names_no_out_op(
                        d[0], *ends[0], example[0]), w.get("entry"), "from"))
                elif joined is not None:
                    joined.append({
                        "pair": None, "entry": w.get("entry"), "nested": w.get("nested", False),
                        "sentence": both_filled(w["label"], *ends), "unseen": True})
                return dict(w, told=True)
            if by and len(s) > 1:
                not_seen.setdefault((path_of(s[0]), by), []).append(w["label"])
            elif by is None and (len(s) == 2 and out_suffix(s[1]) or (
                    len(s) == 1 and (kind or fills))):  # no parent wire: ``joins``
                problems.append(with_place(no_out_ops(
                    d[0], path_of(s[0]), written(w, s[0]), kind), w.get("entry"), "from"))
                return dict(w, told=True)
            return w

        def crosses_a_parent(w, s, d, at, to):
            """What is wrong with a wire of the design's own list in the "parent" form, whose
            ends stand in ``at`` and ``to`` (``in_one_parent``); True when it was said."""
            for end, parts, places in (("from", s, at), ("to", d, to)):
                parent = parts[0] if len(parts) > 1 and parts[0] in parents else None
                if parent and parent not in homes.get(parts[1], ()):    # 'p/x': no x in p
                    names_nothing(w, end, parts[1], (
                        parent, [n for n in nodes if parent in homes.get(n, ())]))
                    return missing is not None
                if not places and parts[0] in homes:    # '../x', and x is only in a parent
                    names_nothing(w, end, parts[0], (
                        None, [n for n in nodes if None in homes.get(n, ())]))
                    return missing is not None
            if not at or not to:
                return False    # an end that names nothing: said below
            if d[0] in parents or (to - {None} and not at & to):
                comp = d[0] if d[0] in parents else sorted(to - {None})[0]
                problems.append(with_place(into_a_parent(w["label"], comp), w.get("entry"), "to"))
                return True
            comp = s[0] if s[0] in parents else sorted(at - {None})[0] if not at & to else None
            if comp is None:
                return False
            outs = [e["name"] for e in _design.connectors(
                {"operators": [o for n, o in nodes.items() if comp in homes.get(n, ())]},
                listed)[1]]
            if len(s) == 1 and s[0] == comp:
                said = which_out_op(d[0], comp, outs) if outs else no_out_ops(d[0], comp)
            elif s[0] != comp or len(s) > 2 or s[1] not in outs:
                said = not_an_out_op(w["label"], comp, outs)
            else:
                return False    # 'p/out1'
            problems.append(with_place(said, w.get("entry"), "from"))
            return True

        if top:
            inside |= parents
        # The helper DATs of this list's own operators, also of one that names a "parent".
        helpers = {path.split("/")[-1] for path, host in (docked or {}).items()
                   if host in nodes and path.rpartition("/")[0] in (
                       {"", *parents} if top else {scope_label})}
        wires = list(carried)
        prefix = "connections" if top else f"{scope_label}.connections"
        for i, conn in enumerate(conns if isinstance(conns, list) else []):
            w, problem = read_wire(conn, f"{prefix}[{i}]")
            if problem:
                problems.append(problem)
            elif w:
                wires.append(dict(w, entry=f"{prefix}[{i}]", nested=not top))
        for o in ops + nested:
            where = f"'{name_of[id(o)]}'" + ("" if top else f" in '{scope_label}'")
            got, probs = read_op_inputs(o, f"operator {where}", name_of[id(o)])
            problems.extend(probs)
            got = [in_its_parent(o, w, homes) for w in got] if top else got
            wires.extend(dict(w, nested=not top, entry=(
                (written_at(o, w["at"]) if written_at else None) if top else
                f"{scope_label}/{name_of[id(o)]}.inputs[{w['at']}]")) for w in got)
        groups: Dict[tuple, List[dict]] = {}
        parent_wires: List[tuple] = []
        gives, takes = set(), set()     # (name, home) of the ends of all other wires
        carry: Dict[str, List[dict]] = {}
        claims: Dict[tuple, List[dict]] = {}
        for w in wires:
            s = [p for p in w["from"].split("/") if p]
            d = [p for p in w["to"].split("/") if p]
            if not s or not d:
                uncounted.update(d)
                continue
            s, d = (below_root(own_level(parts, scope_label), nodes, scope_label)
                    for parts in (s, d))
            if top and parents:
                s, d, at, to = in_one_parent(s, d, homes)
                home, places = wire_parent(at, to)
                w = dict(w, home=home)
                # before crosses_a_parent: a component others name as their "parent" takes
                # a parent wire like any other
                if at & to and not places and joins(w, s, d) is not None:
                    continue
                if crosses_a_parent(w, s, d, at, to):
                    continue
                if places:
                    problems.append(with_place(which_parent(w["label"], places, s, d),
                                               w.get("entry"), "to"))
                    continue
            elif joins(w, s, d) is not None:
                continue
            gives.add((s[0], w.get("home")))
            takes.add((d[0], w.get("home")))
            if d[0] == "..":
                problems.append(with_place(to_above(w["label"], scope_label),
                                           w.get("entry"), "to"))
                continue
            if len(s) > 1 and len(d) > 1 and s[0] == d[0] and s[0] in inside:
                # both ends inside one component: judged with that component's wires, in its
                # list, where no operator names a parent
                carry.setdefault(s[0], []).append(
                    dict(w, **{"from": "/".join(s[1:]), "to": "/".join(d[1:]),
                               "prefix": written(w, s[0]) + "/", "home": None}))
                continue
            if missing is not None and s[0] != "..":
                node = standing(s[0], w.get("home"))
                there = s[0] in nodes or s[0] in helpers
                if not there and s[0] not in inside and (docked is not None or not
                                                         names_an_operator(s[0], nodes, docked_specs)):
                    names_nothing(w, "from", s[0])
                elif there and s[0] not in inside \
                        and (len(s) > 2 or (len(s) == 2 and not out_suffix(s[1]))) \
                        and not filled_elsewhere(node, listed.get(id(node))) \
                        and not lists_some(node):
                    names_nothing(w, "from", "/".join(s))   # 'noise1/x': nothing is in it
            if s[0] not in inside and is_component(s[0], w.get("home")):
                w = out_of_an_unlisted(w, s, d)
            # A wire joins operators that share a parent. The build found each of the
            # faults below as it wrote the component; said here, in its words,
            # td_validate says them too, at any depth and before a file is written. A
            # wire with a fault at its source is still judged at its target: once the
            # source is put right the wire arrives there.
            if s[0] in defined and len(s) > 1:
                outs, kind = in_out(s[0])[1], left_empty(nodes[s[0]])
                if kind:
                    problems.append(with_place(no_out_ops(
                        d[0], path_of(s[0]), written(w, s[0]), kind), w.get("entry"), "from"))
                elif len(s) > 2 or s[1] not in outs:
                    problems.append(not_an_out_op(w["label"], path_of(s[0]), outs,
                                                  written(w, s[0])))
            if judged_here(s[0]):
                comp_io = connectors_of(s[0])
                problem = out_of_loaded(path_of(s[0]), comp_io[2], comp_io[3], comp_io[1],
                                        "/".join(s[1:]) or None, d[0], written(w, s[0]))[1]
                if problem:
                    problems.append(with_place(problem, w.get("entry"), "from"))
            node = nodes.get(d[0])
            if node is None:
                names_nothing(w, "to", d[0])
                uncounted.update(d)
                continue  # an unknown name: the build and the reference stage say so
            if d[0] in defined and s[0] == d[0]:    # fx, or one of its Out ops, to fx
                problems.append(into_itself(w["label"], path_of(d[0])))
                continue
            if len(s) == 1 and s[0] in defined:
                outs = in_out(s[0])[1]
                if len(outs) != 1:  # one Out op: the build takes it
                    source = path_of(s[0]), written(w, s[0])
                    problems.append(which_out_op(d[0], source[0], outs, source[1]) if outs
                                    else no_out_ops(d[0], *source, left_empty(nodes[s[0]])))
            n = w["input"]
            if d[0] in inside or node.get("palette") or node.get("external_tox") \
                    or node.get("externaltox"):
                named = d[1] if len(d) == 2 else None
                enters = d[0] in defined        # from outside, into its In ops
                if s[0] == "..":
                    problems.append(with_place(from_above(w["label"], "/".join(s), scope_label),
                                               w.get("entry"), "from"))
                    continue
                if enters and len(d) > 2:       # with or without a number
                    problems.append(not_an_in_op(w["label"], path_of(d[0]), in_out(d[0])[0],
                                                 written(w, d[0])))
                    continue
                if n is not None:
                    if d[0] in inside:
                        # the In ops the builder finds, in connector order
                        ins = _design.connectors(node, listed)[0]
                        comp_io = ([e["name"] for e in ins], True, "")
                    else:
                        comp_io = connectors_of(d[0])
                    if comp_io is not None:
                        named, problem = component_input(
                            path_of(d[0]), comp_io[2], comp_io[0], comp_io[1], n,
                            "/".join(d[1:]) or None, w["label"], written(w, d[0]))
                        if problem:
                            problems.append(problem)
                            continue
                        if counted is not None and d[0] in inside and len(d) == 1 \
                                and _stem(as_listed(d[0])[n]) != _stem(named):
                            by_name.setdefault(d[0], []).append((n, named, w))
                elif enters and len(d) == 1 and not in_out(d[0])[0]:
                    if d[0] not in no_inputs:
                        no_inputs.add(d[0])
                        problems.append(no_in_ops(path_of(d[0]), w["label"]))
                    continue
                elif enters and named and named not in in_out(d[0])[0]:
                    problems.append(not_an_in_op(w["label"], path_of(d[0]), in_out(d[0])[0],
                                                 written(w, d[0])))
                    continue
                elif enters and len(d) == 1:
                    bare.setdefault(d[0], []).append(dict(w, path=s))
                plain = len(s) == 2 and out_suffix(s[1]) and s[0] not in inside \
                    and not is_reference(nodes.get(s[0]) or {}) \
                    and not is_component(s[0], w.get("home"))       # noise1/out1 is noise1
                w = dict(w, source=s[0] if plain else "/".join(s), path=s)
                if connectors_of(d[0]) is not None:
                    into.setdefault(d[0], []).append(
                        dict(w, in_op=named or "/".join(d[1:]) or None))
                if named:  # an In op takes one wire
                    ws = claims.setdefault((d[0], named), [])
                    # Written twice, one wire is two to the build, except into a palette
                    # or external_tox component: there it writes it once.
                    if enters or all(w["source"] != other["source"] for other in ws):
                        ws.append(w)
                continue
            if len(d) > 2:
                names_nothing(w, "to", "/".join(d))
                uncounted.update(d)
                continue
            if len(d) == 2:
                is_in, sn, problem = in_suffix(d[1])
                if not is_in:
                    names_nothing(w, "to", "/".join(d))
                    uncounted.update(d)
                    continue
                if problem:
                    problems.append(f"Connection {w['label']}: {problem}")
                    continue
                if sn is not None and n is not None and sn != n:
                    problems.append(suffix_conflict(w["label"], d[1], sn, n))
                    continue
                if sn is not None:
                    w = dict(w, input=sn)
            # kept under the place the target stands in: one name may stand in two
            groups.setdefault((d[0], w.get("home")), []).append(dict(w, source=s))
        for w, s, d, source, target, ((a, full, outs), (b, holds, ins)), link in parent_wires:
            home, said = w.get("home"), None
            fed, used = (d, home) in takes, (s, home) in gives
            by, fills = (filled_by(o, listed.get(id(o))) if known is None else None
                         for o, known in ((standing(s, home), full), (standing(d, home), holds)))
            if link == UNSEEN or (full is holds is None and not fed and not used):
                said = both_filled(w["label"], (source, by), (target, fills), link != UNSEEN)
            elif (full is not False and not fed) if ins else outs and not used:
                said = no_data(w["label"], source, target, outs, ins, by if ins else fills)
            typed = [at for at, node in ((source, standing(s, home)), (target, standing(d, home)))
                     if link != UNSEEN and _sort_of(a) == _sort_of(b) != ""     # as read
                     and typed_by_a_tox(node, listed.get(id(node)))]
            if typed:
                said = may_lose_it(w["label"], typed, said)
            if joined is not None:
                joined.append({
                    # as the build keeps it: the target by its place, the source as seen there
                    "pair": (target, path_of(s)), "entry": w.get("entry"),
                    "nested": w.get("nested", False), "sentence": said,
                    "unseen": link == UNSEEN, "typed": bool(typed)})
        for (target, home), ws in groups.items():
            node = standing(target, home)
            shown = f"{home}/{target}" if home else target if top else f"{scope_label}/{target}"
            placed, problem = place(shown, ws)
            if problem:
                problems.append(problem)
                continue
            lim = limits_of(node, scope_name)
            # An operator without a limit has no gap: TouchDesigner puts the wire written on a
            # Composite TOP's second input alone on its first (read on 2025.33550).
            if reached is not None and (lim is None or lim[2]) and (
                    placed[0][0] == 0 or (lim is not None and lim[2] >= _NO_LIMIT)):
                reached.add(id(node))
            # A wire that repeats a reference the operator's parameters already make
            # (a Render TOP's "geometry", a CHOP to POP's "chop") changes nothing when
            # TouchDesigner drops it, so it is not refused.
            most = (max(lim[2], 1) if lim[3] else lim[2]) if lim else len(placed)
            above = [w for slot, w in placed if (slot < most or not lim)
                     and w["source"][0] == ".." and not sets_a_parameter(w, lim)]
            problems.extend(with_place(from_above(w["label"], "/".join(w["source"]), scope_label),
                                       w.get("entry"), "from") for w in above)
            over = [(slot, w) for slot, w in placed if lim and slot >= most]
            if over:
                named = parameter_names(node, listed.get(id(node)))
                over = [(slot, w) for slot, w in over
                        if w["from"].rstrip("/").split("/")[-1] not in named]
            past = [(slot, w) for slot, w in placed if slot and w.get("parent")
                    and _sort_of(w["parent"]) and not w["unseen"]
                    and w["parent"].partition(":")[2] not in _TAKE_SEVERAL]
            if past:
                slot, w = past[0]
                problems.append(with_place(one_parent(shown, w["parent"], slot, w, len(past) - 1),
                                           w.get("entry"), "to"))
            own = [(slot, w) for slot, w in placed if lost(w, target, lim)]
            over = own or over      # without these the others may have their place
            for slot, w in placed:
                if (slot, w) not in over and w not in above and not w.get("parent"):
                    family = family_at(target, home)
                    judge_families(w, (family, f"'{shown}' ({family})"), lim, (
                        f"{home}/{target}" if home else target,
                        filled_by(node, listed.get(id(node))) or ""))
            if lim is None:
                continue
            if over:
                problems.append(input_problem(shown, lim[0], lim[2], over[0][0], over[0][1],
                                              len(over) - 1, lim[3],
                                              out_end(over[0][1])[0] if own else None))
            elif lim[3]:
                problem = disagreement(node, shown, [w for _, w in placed], lim)
                if problem:
                    problems.append(problem)
                elif repeated is not None and repeats(placed[0][1], node, lim):
                    repeated.add(id(node))
        if notes is not None:
            for o in ops:
                name = o.get("name")
                flags = o.get("flags") if isinstance(o.get("flags"), dict) else {}
                if (not isinstance(name, str) or name in inside or o.get("parent")
                        or nodes.get(name) is not o or flags.get("lock")):
                    continue  # a locked operator keeps its content without a wire
                lim = limits_of(o, scope_name)
                wired = len(groups.get((name, None), []))
                shown = name if top else f"{scope_label}/{name}"
                if lim is not None and wired < lim[1]:
                    short.append((name, input_note(shown, lim[0], lim[1], wired)))
                elif lim is not None and lim[3] and no_source(o, groups.get((name, None), []),
                                                              lim):
                    short.append((name, source_note(shown, lim[0], lim[3],
                                                    groups.get((name, None), []))))
                elif lim is not None and lim[0] == "layermixTOP" and not wired:
                    hint = layer_mix_note(shown, o, listed.get(id(o)))
                    if hint:
                        short.append((name, hint))
        for o in ops if empty is not None else ():
            # Both tools say it, and of the "parent" form too, unlike the hints above.
            name, flags = o.get("name"), o.get("flags")
            home = _design.parent_name(o["parent"]) if top and parents and o.get("parent") \
                else None
            lim = limits_of(o, scope_name)
            if (lim is None or lim[0] != "dattoSOP" or standing(name, home) is not o
                    or isinstance(flags, dict) and flags.get("lock")):
                continue
            ws = groups.get((name, home), [])
            if all(source_of(w)[0] == "DAT" for w in ws):   # a SOP is its geometry; "" may be
                again = [w["label"] for w in ws if repeats(w, o, lim)]
                at = home if top else scope_label
                said = empty_sop_note(f"{at}/{name}" if at else name, o, listed.get(id(o)),
                                      len(ws) > len(again), again[0] if again else None)
                if said:
                    empty.append(said)
        for comp, ws in bare.items():
            # A wire that names no In op takes the only one, when no other wire has it.
            ins = in_out(comp)[0]
            if len(ins) != 1 or len(ws) != 1 or claims.get((comp, ins[0])):
                problems.append(which_in_op(
                    path_of(comp), ins, ws[0]["label"], written(ws[0], comp),
                    len(ws) + (len(claims.get((comp, ins[0]), ())) if len(ins) == 1 else 0)))
            else:
                judge_families(dict(ws[0], source=ws[0]["path"]), in_end(comp, ins[0]))
        for comp, got in by_name.items():
            first = min(got, key=lambda r: r[0])[2]
            counted.append({"entry": first.get("entry"), "nested": first.get("nested", False),
                            "sentence": counted_by_name(path_of(comp), got, as_listed(comp),
                                                        written(first, comp))})
        for comp, ws in into.items():
            comp_io = connectors_of(comp)
            bound, refused = into_loaded(path_of(comp), comp_io[2], comp_io[0], comp_io[1], ws,
                                         written(ws[0], comp))
            for _kind, problem, w, _in_op in refused if judged_here(comp) else ():
                problems.append(with_place(problem, w.get("entry"), "to"))
            for in_op, w in ((name, w) for name, taken in bound.items() for w in taken):
                judge_families(dict(w, source=w["path"]), in_end(comp, in_op))
        for (comp, in_op), ws in claims.items():
            for w in ws if comp in defined else ():
                judge_families(dict(w, source=w["path"]), in_end(comp, in_op))
            if len(ws) > 1:
                shown = comp if top else f"{scope_label}/{comp}"
                problems.append(two_wires(shown, f"In op '{in_op}'", ws, comp not in defined))
        for name in sorted(inside):
            node = nodes.get(name)
            if node is not None and node.get("palette"):
                continue
            c_ops, c_conns, c_nested = scope_parts(node or {})    # {}: a parent only named
            walk(name if top else f"{scope_label}/{name}", name, c_ops, c_conns, c_nested,
                 False, carry.get(name, []), outer + ((nodes, defined),))

    walk(None, None, design.get("operators") or [], design.get("connections") or [],
         design.get("containers") or [], True, [])
    if notes is not None:
        notes.extend(hint for name, hint in short if name not in uncounted)
    for (comp, by), labels in not_seen.items() if unchecked is not None else ():
        labels = [label for label in dict.fromkeys(labels)
                  if (comp.rpartition("/")[0], label) not in turned_down]
        if labels:      # "the build writes them as given" is not said of a refused one
            unchecked.append({"component": comp, "nested": "/" in comp,
                              "sentence": not_checked(comp, by, labels)})
    return list(dict.fromkeys(problems))  # one wire written twice is one sentence
