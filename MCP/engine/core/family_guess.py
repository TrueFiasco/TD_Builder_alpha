"""The family an operator inside a component is built as when the design names none, and the
one sentence both tools say of it (ticket 257, the owner's ruling of 24 December 2026).

An operator below the top level whose type names no family and is the name of operators of
more than one (``core/op_types.families_to_choose``: ``null`` names seven) is built as:

  1. the family of the operator at the other end of one of its wires: the first of its
     wires, in the order the wire check reads them, whose other end has a family known and
     its word has that family (the family a conversion operator reads, for a wire into
     one: a Null into a CHOP to TOP is the Null CHOP);
  2. else the family of the operator listed just before it in the same list, when that
     one is an operator, no component, and its word has that family;
  3. else what the builder took before (``core/op_types.resolve``: a table of words, then
     the component's name: ``audio`` in it makes a CHOP, else a TOP).

One operator is decided at a time, the strongest reason first: of those left, the first in
the order the design lists them that (1) decides; when none, the first (2) decides; when
none, the first left by (3). Each one decided is known to the next, so an end that is
itself such an operator counts once it is decided: in a row ``noise``, ``null``, ``out``
the first is decided by (3) and the two after it take its family through their wires; in
``noise`` -> ``comp`` <- ``ramp`` (a TOP) ``comp`` is decided first, by its wire from the
TOP, and ``noise`` then by its wire to ``comp``. When its wires reach two families, the
first decides and the others cannot be kept. A wire to a component's In or Out op counts
that op's family.

Then each wire of such an operator that joins two families, or reaches an input it does not
have, is left out of what both tools read: td_validate judges the design without it and the
build writes none, where both refused the design before. The sentence (``said``) names the
family, what it was taken from, the operators it is connected to and those it could not be
connected to, and why; td_validate gives it as a warning (``FAMILY_GUESSED``) and both
builds in their ``warnings``.

Not here, and as before: the top level, where both tools refuse an operator without a family;
an operator with children listed inside it (``design_parts``: "is a CHOP:null, not a
component"); a ``containers`` entry (``core/design.entry_family``); a word one family has
(that operator) or none (the type check refuses it).
"""
from __future__ import annotations

import copy
from typing import Dict, List, NamedTuple, Tuple

from . import design as _design
from . import input_limits as _input_limits
from . import op_types as _op_types
from . import wires as _wires

WIRE, BEFORE, BUILDER = "wire", "before", "builder"


class Guess(NamedTuple):
    """One operator whose family was guessed, as ``said`` names it."""
    label: str              # "operators[0].operators[1] ('null1')"
    word: str               # "null"
    families: tuple         # ("CHOP", "TOP", ...): those its word has
    token: str              # the token both tools build it as
    basis: str              # WIRE, BEFORE or BUILDER
    by: str                 # the operator the family came from ("fx/noise1"), "" for BUILDER
    feeds: bool             # WIRE: it feeds that operator (else that one feeds it)
    connected: tuple        # the operators it is connected to, by their path below the root
    unconnected: tuple      # (operator, why) of each it could not be connected to


def _one_of(families) -> str:
    names = list(families)
    article = "an" if names and names[0][0] in "AEIOU" else "a"
    return f"{article} {names[0]}" if len(names) == 1 else \
        f"{article} {', '.join(names[:-1])} or {names[-1]}"


def _names(paths) -> str:
    quoted = [f"'{p}'" for p in paths]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


def bare(word: str) -> str:
    """The word an example puts after a family: ``noise`` of ``":noise"``."""
    return word.rpartition(":")[2] or word


def said(label: str, word: str, families, token: str, basis: str = BUILDER, by: str = "",
         feeds: bool = False, connected=(), unconnected=(), rather: str = "") -> str:
    """The sentence for an operator whose family the builder guessed: the family it is built
    as and where it came from, the operators it is connected to and those it could not be
    connected to (``unconnected``: (operator, why)), and the repair: the type with its
    family. ``rather``: the family the example gives instead of the one built, when the word
    has it (COMP for a ``containers`` entry)."""
    taken = token.partition(":")[0]
    if basis == WIRE:
        why = f", the family of '{by}', " + ("which it feeds" if feeds else "which feeds it")
    elif basis == BEFORE:
        why = f", the family of '{by}', listed just before it"
    else:
        why = ", the builder's own choice for that word"
    out = [f"{label}: '{word}' names no family, and there is {_one_of(families)} of that name: "
           f"it is built as {token}{why}."]
    if connected:
        out.append(f"It is connected to {_names(connected)}.")
    for other, reason in unconnected:
        out.append(f"It could not be connected to '{other}': {reason}; that wire is left out.")
    example = rather if rather in families and rather != taken else taken
    out.append(f"Write the type with its family, e.g. \"type\": \"{example}:{bare(word)}\".")
    return " ".join(out)


def sentence(guess: Guess) -> str:
    return said(guess.label, guess.word, guess.families, guess.token, guess.basis, guess.by,
                guess.feeds, guess.connected, guess.unconnected)


def why_not_wired(other: str, other_family: str, word: str, families) -> str:
    """Why a wire between such an operator and ``other`` cannot be kept."""
    if other_family in families:
        return f"that is a {other_family}, and a wire joins operators of one family"
    return f"that is a {other_family}, and there is no {other_family} called '{bare(word)}'"


def why_no_input(token: str, most: int, slot: int) -> str:
    """Why a wire on input ``slot`` (from 0) of such an operator cannot be kept."""
    inputs = "no input" if not most else "1 input" if most == 1 else f"{most} inputs"
    return f"{token} has {inputs}, and the wire is on input {slot + 1}"


# ---------------------------------------------------------------------------
# Deciding
# ---------------------------------------------------------------------------
def decide(design, *, as_tox: bool = False, root: str = _design.PROJECT_ROOT,
           roots=None) -> Tuple[object, List[Guess]]:
    """(the design both tools read and build from, one ``Guess`` per operator whose family
    was guessed, in design order). The design is a copy, out of its ``network_design``
    wrapper, with each family taken written in and each wire that cannot be kept left out
    when anything changes, else the one given: the design passed in is never written to.
    Should deciding fail, the design is given back as it is and each guess is said as the
    builder's own; a design no reader can walk gives no guess: the other checks name what
    is wrong."""
    try:
        return _decide(design, as_tox, root, roots)
    except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
        pass
    try:
        tree = _design.read(design, as_tox=as_tox, root=root, roots=roots)
        return design, [_builders(tree, node) for node in _candidates(tree)
                        if _op_types.is_operator(node.token or "")]
    except Exception:  # noqa: BLE001
        return design, []


def _label(tree, node) -> str:
    name = node.raw.get("name")
    return tree.place_of(node) + (f" ('{name}')" if name else "")


def _builders(tree, node) -> "Guess":
    """The guess of a node said as the builder's own, with no wire named."""
    kind = node.raw["type"]
    return Guess(_label(tree, node), kind.strip(), _op_types.families_to_choose(kind),
                 node.token or "", BUILDER, "", False, (), ())


def _candidates(tree) -> List:
    """The nodes this rule decides, in design order."""
    listed = tree.network.get("operators")
    top = {id(op) for op in listed} if isinstance(listed, list) else set()
    out = []
    for node in tree.in_design_order():
        raw = node.raw
        kind = raw.get("type")
        if node.kind != "operator" or node.parent_form or id(raw) in top \
                or node.is_palette or node.is_external or node.holds \
                or _design.is_comp_with_children(raw) or not isinstance(kind, str) \
                or not (raw.get("family") is None or isinstance(raw.get("family"), str)):
            continue
        if _op_types.families_to_choose(kind, raw.get("family")):
            out.append(node)
    return out


def _limits(node, scope_name):
    """``input_limits`` of an ordinary operator, as both tools ask it."""
    if not isinstance(node, dict) or _design.is_comp_with_children(node):
        return None
    return _input_limits.limits_for_node(node, scope_name)


def _wires_of(network, as_tox) -> Tuple[List[dict], List[dict]]:
    """(every wire whose families are judged, every wire on an input its target lacks), each
    in the order the design lists them (``core/wires.py``, ``seen`` and ``over_wires``)."""
    seen: List[dict] = []
    over: List[dict] = []
    _wires.design_wire_problems(network, None, _limits, misfits=[], seen=seen,
                                over_wires=over, as_tox=as_tox)
    return seen, over


def _decide(design, as_tox, root, roots):
    network = _design.network_of(design)
    if not isinstance(network, dict):
        return design, []
    if not _candidates(_design.read(network, as_tox=as_tox, root=root, roots=roots)):
        return design, []
    # A copy to write in. The ``inputs`` lists of the top-level nodes stay the caller's: a
    # wire written there is named by its list (core/wires.py ``inputs_at``).
    memo = {}
    for key in ("operators", "containers"):
        for node in network.get(key) or [] if isinstance(network.get(key), list) else []:
            if isinstance(node, dict) and isinstance(node.get("inputs"), list):
                memo[id(node["inputs"])] = node["inputs"]
    shared = set(memo)
    work = copy.deepcopy(network, memo)
    tree = _design.read(work, as_tox=as_tox, root=root, roots=roots)
    nodes = _candidates(tree)
    reachable = _reachable(work)
    deciding = {id(n.raw): n for n in nodes if id(n.raw) in reachable}

    seen = _wires_of(work, as_tox)[0]
    # {id(an object): [(the object at the other end of one of its wires, the family that end
    # takes there, it feeds that end)]}, in the order the wire check reads the wires
    ends: Dict[int, List[Tuple[dict, str, bool]]] = {}
    for wire in seen:
        source, target = wire["source"], wire["target"]
        if source and target:
            ends.setdefault(id(source), []).append((target, wire["reads"] or wire["families"][1],
                                                    True))
            ends.setdefault(id(target), []).append((source, wire["families"][0], False))
    decided: Dict[int, str] = {}
    basis: Dict[int, Tuple[str, str, bool]] = {}
    before = _listed_before(tree)
    words = {id(n.raw): (n.raw["type"].strip(), _op_types.families_to_choose(n.raw["type"]))
             for n in nodes}

    def known(raw, given) -> str:
        """The family of a wire's end: its own, or the one decided for it; "" when it is
        such an operator not decided yet."""
        if id(raw) in deciding:
            return decided.get(id(raw), "")
        return given or ""

    def by_wire(node):
        families = words[id(node.raw)][1]
        for other, given, feeds in ends.get(id(node.raw), ()):
            family = known(other, given)
            if family in families:
                return family, WIRE, _path(tree, other), feeds
        return None

    def by_before(node):
        prev = before.get(id(node.raw))
        if prev is None:
            return None
        family = known(prev.raw, (prev.token or "").partition(":")[0])
        made = prev.token if id(prev.raw) not in deciding else _op_types.resolve(
            prev.raw.get("type"), prev.container_path, family)
        if family and family != "COMP" and family in words[id(node.raw)][1] \
                and _op_types.is_operator(made or ""):
            return family, BEFORE, prev.rel_path, False
        return None

    def by_builder(node):
        return (node.token or "").partition(":")[0], BUILDER, "", False

    # One at a time, the strongest reason first: an operator with a wire to an end whose
    # family is known; else one whose operator before it is known; else the first left,
    # as the builder took it. Each one decided is known to the next round.
    waiting = [n for n in nodes if id(n.raw) in deciding]
    while waiting:
        for rule in (by_wire, by_before, by_builder):
            node, choice = next(((n, c) for n in waiting for c in (rule(n),) if c),
                                (None, None))
            if node is not None:
                break
        decided[id(node.raw)] = choice[0]
        basis[id(node.raw)] = choice[1:]
        waiting.remove(node)
    for node in nodes:
        basis.setdefault(id(node.raw), (BUILDER, "", False))

    changed = False
    for node in nodes:
        key = id(node.raw)
        if key in deciding and decided[key] != (node.token or "").partition(":")[0]:
            node.raw["family"] = decided[key]
            changed = True

    # The wires as both tools now read them: those the guess cannot keep are left out.
    seen, over = _wires_of(work, as_tox)
    connected: Dict[int, List[str]] = {}
    unconnected: Dict[int, List[Tuple[str, str]]] = {}
    drop = []
    for wire in seen:
        pair = [(wire["source"], wire["target"], wire["reads"] or wire["families"][1]),
                (wire["target"], wire["source"], wire["families"][0])]
        ours = [(mine, other, of) for mine, other, of in pair if id(mine) in deciding and other]
        if not ours:
            continue
        sf, tf = wire["families"]
        kept = not (sf and tf and sf not in (tf, wire["reads"]))     # as the wire check
        for mine, other, of in ours:
            where = _path(tree, other)
            if kept:
                connected.setdefault(id(mine), []).append(where)
            else:
                word, families = words[id(mine)]
                unconnected.setdefault(id(mine), []).append(
                    (where, why_not_wired(where, of, word, families)))
        if not kept:
            drop.append(wire)
    for wire in over:
        if id(wire["target"]) in deciding:
            token = _token(tree.node_of(wire["target"]))
            source = _path(tree, wire["source"]) if wire["source"] else "?"
            unconnected.setdefault(id(wire["target"]), []).append(
                (source, why_no_input(token, wire["most"], wire["slot"])))
            drop.append(wire)
    changed |= _leave_out(work, drop, shared)

    guesses = []
    for node in nodes:
        key = id(node.raw)
        word, families = words[key]
        token = _token(node) if key in deciding else (node.token or "")
        if not _op_types.is_operator(token):
            continue        # built as no operator: the type check says so, as before
        how, by, feeds = basis[key]
        guesses.append(Guess(_label(tree, node), word, families, token, how, by, feeds,
                             tuple(dict.fromkeys(connected.get(key, ()))),
                             tuple(dict.fromkeys(unconnected.get(key, ())))))
    return (work if changed else design), guesses


def _token(node) -> str:
    """The token both tools build a node as, with the family written in now."""
    if node is None:
        return ""
    raw = node.raw
    return _op_types.resolve(raw.get("type"), node.container_path, raw.get("family"))


def _path(tree, raw) -> str:
    node = tree.node_of(raw)
    return node.rel_path if node is not None else str(raw.get("name") or "?")


def _listed_before(tree) -> Dict[int, object]:
    """{id(an operator's object): the operator listed just before it in the same list}."""
    out = {}
    for node in tree.walk():
        for prev, here in zip(node.operators, node.operators[1:]):
            out[id(here.raw)] = prev
    return out


def _reachable(network) -> set:
    """The ids of every object and list in ``network``: what a write here changes."""
    out, stack = set(), [network]
    while stack:
        item = stack.pop()
        if id(item) in out:
            continue
        out.add(id(item))
        if isinstance(item, dict):
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
        elif isinstance(item, list):
            stack.extend(v for v in item if isinstance(v, (dict, list)))
    return out


def _leave_out(network, wires: List[dict], shared: set) -> bool:
    """Leave the wires out of the lists they are written in: a ``connections`` entry is
    taken out, an entry of an ``inputs`` list becomes null, an empty input, so the wires
    after it keep their inputs. A list the caller still holds (``shared``) is replaced in
    its node by a copy first. Whether anything was left out."""
    by_list: Dict[int, Tuple[list, set, str]] = {}
    for wire in wires:
        own = wire.get("own")
        if own and isinstance(own[0], list):
            by_list.setdefault(id(own[0]), (own[0], set(), own[2]))[1].add(own[1])
    if not by_list:
        return False
    holders = _holders(network)
    for key, (lst, places, kind) in by_list.items():
        target = lst
        if key in shared and key in holders:
            holder, field = holders[key]
            target = holder[field] = list(lst)
        for place in sorted(places, reverse=True):
            if 0 <= place < len(target):
                if kind == "inputs":
                    target[place] = None
                else:
                    del target[place]
    return True


def _holders(network) -> Dict[int, Tuple[dict, str]]:
    """{id(a list): (the object holding it, its field)} of every list in ``network``."""
    out, stack, done = {}, [network], set()
    while stack:
        item = stack.pop()
        if id(item) in done:
            continue
        done.add(id(item))
        if isinstance(item, dict):
            for field, value in item.items():
                if isinstance(value, list):
                    out.setdefault(id(value), (item, field))
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(item, list):
            stack.extend(v for v in item if isinstance(v, (dict, list)))
    return out
