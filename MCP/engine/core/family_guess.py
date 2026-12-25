"""The family an operator inside a component is built as when the design names none, and the
one sentence both tools say of it (ticket 257, the owner's ruling of 24 December 2026).

An operator below the top level whose type names no family and is the name of operators of
more than one (``core/op_types.families_to_choose``: ``null`` names seven) is built as:

  0. a DAT, when its word has one and the design gives it a DAT's own text or rows
     (``content``, ``text``, ``script``, ``rows``: ``design_parts.TABLE_FIELDS``): no other
     family holds them, and a build refused the design where the guess took another
     (``text`` listed after a Noise TOP, with ``"content"``: the Text DAT it was);
  1. the family of the operator at the other end of one of its wires: the first of its
     wires, in the order the wire check reads them, whose other end has a family known and
     its word has that family (the family a conversion operator reads, for a wire into
     one: a Null into a CHOP to TOP is the Null CHOP);
  2. else the family of the operator listed just before it in the same list, when that
     one is an operator, no component, and its word has that family;
  3. else what the builder took before (``core/op_types.resolve``: a table of words, then
     the component's name: ``audio`` in it makes a CHOP, else a TOP).

One operator is decided at a time, the strongest reason first: of those left, the first in
the order the design lists them that (0) decides; when none, (1); when none, (2); when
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

from typing import Dict, List, NamedTuple, Optional, Tuple

from . import design as _design
from . import input_limits as _input_limits
from . import op_types as _op_types
from . import wires as _wires

OWN, WIRE, BEFORE, BUILDER = "own", "wire", "before", "builder"


class Guess(NamedTuple):
    """One operator whose family was guessed, as ``said`` names it."""
    label: str              # "operators[0].operators[1] ('null1')"
    word: str               # "null"
    families: tuple         # ("CHOP", "TOP", ...): those its word has
    token: str              # the token both tools build it as
    basis: str              # OWN, WIRE, BEFORE or BUILDER
    by: str                 # the operator the family came from ("fx/noise1"); for OWN the
                            # field it holds ("content"); "" for BUILDER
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
    if basis == OWN:
        why = f", the one family whose operator holds the text it gives in \"{by}\""
    elif basis == WIRE:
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
    if rather in families and rather != taken:
        out.append(f"Write the type with its family, e.g. \"type\": \"{rather}:{bare(word)}\".")
    else:       # the exact form that builds what is built now
        out.append(f"Write the type with its family: \"type\": \"{taken}:{bare(word)}\".")
    return " ".join(out)


def sentence(guess: Guess) -> str:
    return said(guess.label, guess.word, guess.families, guess.token, guess.basis, guess.by,
                guess.feeds, guess.connected, guess.unconnected)


# The one list both tools answer with, beside the warnings (the owner, 24 December 2026:
# "be told ... which ops were guessed and what they were guessed as").
MOST_LISTED = 20
GIVE_EVERY_FAMILY = (
    "Each of these operators names no family, and its type is the name of operators of more "
    "than one: it is built as the one shown. Give every operator its family: \"family\": "
    "\"CHOP\", or the type as \"FAMILY:type\" (\"CHOP:null\"). Each one's warning says what "
    "its family was taken from.")


def listed(guessed, most: int = MOST_LISTED) -> Optional[dict]:
    """``families_guessed`` of td_validate's and td_build_project's answers: how many
    operators had their family guessed, and the first ``most`` of them, {path below the
    root: the token it is built as}, in the order the design lists them; ``not_listed`` when
    there are more (each has its warning, the build's whole list). None when there is none.
    ``guessed``: [(path, token)] (core/design_parts.py, ``Parts.families_guessed``)."""
    if not guessed:
        return None
    out = {"count": len(guessed), "operators": dict(guessed[:most])}
    if len(guessed) > most:
        out["not_listed"] = (f"{len(guessed) - most} more, in the order the design lists them: "
                             f"each has its warning")
    out["give"] = GIVE_EVERY_FAMILY
    return out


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
def adapt(tree, guesses: list) -> list:
    """For ``design.read`` (its ``adapt``, core/design_parts.py ``settle``): [(an object of
    the design as read, the object read in its place)]: each operator decided, with the
    family taken written in, and each node or level a wire that family cannot keep is
    written in, with that wire left out. ``guesses`` receives one ``Guess`` per operator
    whose family was guessed, in design order. Should deciding fail, nothing is changed and
    each guess is said as the builder's own; a design no reader can walk gives no guess: the
    other checks name what is wrong."""
    try:
        pairs, found = _decide(tree)
    except Exception:  # noqa: BLE001 -- advice must never stop a build or a check
        pairs = []
        try:
            found = [_builders(tree, node) for node in _candidates(tree)
                     if _op_types.is_operator(node.token or "")]
        except Exception:  # noqa: BLE001
            found = []
    guesses.extend(found)
    return pairs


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
    listed = tree.listed_as.get("operators")
    top = {id(tree.own(op)) for op in listed} if isinstance(listed, list) else set()
    out = []
    for node in tree.in_design_order():
        raw = node.raw
        kind = raw.get("type")
        if node.kind != "operator" or id(node.given) in top \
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


def _wires_of(network, listed) -> Tuple[List[dict], List[dict]]:
    """(every wire whose families are judged, every wire on an input its target lacks), each
    in the order the design lists them (``core/wires.py``, ``seen`` and ``over_wires``), of
    ``network`` as both tools read it (``Design.network``)."""
    seen: List[dict] = []
    over: List[dict] = []
    _wires.design_wire_problems(network, None, _limits, None, listed, misfits=[], seen=seen,
                                over_wires=over)
    return seen, over


def _decide(tree):
    from . import design_parts as _parts     # it imports this module: asked when deciding
    nodes = _candidates(tree)
    if not nodes:
        return [], []
    deciding = {id(n.raw): n for n in nodes}
    seen = _wires_of(tree.network, tree.listed)[0]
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

    def by_own(node):
        raw = node.raw
        if "DAT" in words[id(raw)][1]:
            held = next((f for f in _parts.TABLE_FIELDS if _parts.is_text(raw.get(f))), None)
            if held:
                return "DAT", OWN, held, False
        return None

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
    waiting = list(nodes)
    while waiting:
        for rule in (by_own, by_wire, by_before, by_builder):
            node, choice = next(((n, c) for n in waiting for c in (rule(n),) if c),
                                (None, None))
            if node is not None:
                break
        decided[id(node.raw)] = choice[0]
        basis[id(node.raw)] = choice[1:]
        waiting.remove(node)

    # The objects read in place of the operators whose family is written in now
    new: Dict[int, dict] = {}
    for node in nodes:
        if decided[id(node.raw)] != (node.token or "").partition(":")[0]:
            new[id(node.raw)] = dict(node.raw, family=decided[id(node.raw)])
    back = {id(one): deciding[key].raw for key, one in new.items()}

    def own(raw):
        """An object of the trial reading below, as ``tree`` has it."""
        return back.get(id(raw), raw) if raw else raw

    # The wires as both tools now read them: those the guess cannot keep are left out.
    trial = _design.replaced(tree.network, new, {}) if new else tree.network
    seen, over = _wires_of(trial, tree.listed)
    connected: Dict[int, List[str]] = {}
    unconnected: Dict[int, List[Tuple[str, str]]] = {}
    drop = []
    for wire in seen:
        source, target = own(wire["source"]), own(wire["target"])
        pair = [(source, target, wire["reads"] or wire["families"][1]),
                (target, source, wire["families"][0])]
        ours = [(mine, other, of) for mine, other, of in pair if mine and id(mine) in deciding
                and other]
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
        target = own(wire["target"])
        if target and id(target) in deciding:
            token = _token(deciding[id(target)], decided)
            source = _path(tree, own(wire["source"])) if wire["source"] else "?"
            unconnected.setdefault(id(target), []).append(
                (source, why_no_input(token, wire["most"], wire["slot"])))
            drop.append(wire)
    new.update(_left_out(tree, drop, new))

    guesses = []
    for node in nodes:
        key = id(node.raw)
        word, families = words[key]
        token = _token(node, decided)
        if not _op_types.is_operator(token):
            continue        # built as no operator: the type check says so, as before
        how, by, feeds = basis[key]
        guesses.append(Guess(_label(tree, node), word, families, token, how, by, feeds,
                             tuple(dict.fromkeys(connected.get(key, ()))),
                             tuple(dict.fromkeys(unconnected.get(key, ())))))
    raws = {id(n.raw): n.raw for n in tree.walk()}
    raws[id(tree.network)] = tree.network
    return [(raws[key], one) for key, one in new.items() if key in raws], guesses


def _token(node, decided: Dict[int, str]) -> str:
    """The token both tools build a node as, with the family decided for it."""
    raw = node.raw
    return _op_types.resolve(raw.get("type"), node.container_path,
                             decided.get(id(raw)) or raw.get("family"))


def _path(tree, raw) -> str:
    node = tree.node_of(raw) if raw else None
    return node.rel_path if node is not None else str((raw or {}).get("name") or "?")


def _listed_before(tree) -> Dict[int, object]:
    """{id(an operator's object): the operator listed just before it in the same list}."""
    out = {}
    for node in tree.walk():
        for prev, here in zip(node.operators, node.operators[1:]):
            out[id(here.raw)] = prev
    return out


def _left_out(tree, wires: List[dict], new: Dict[int, dict]) -> Dict[int, dict]:
    """{id of an object of ``tree.network``: the object read in its place}, with the wires
    left out of the lists they are written in: a ``connections`` entry is taken out, an entry
    of an ``inputs`` list becomes null, an empty input, so the wires after it keep their
    inputs. The object of a node is its own, with what ``new`` writes in already; the top
    level is ``tree.network``. Nothing is written to: each list changed is a copy."""
    places: Dict[int, Tuple[list, set, str]] = {}
    for wire in wires:
        own = wire.get("own")
        if own and isinstance(own[0], list):
            places.setdefault(id(own[0]), (own[0], set(), own[2]))[1].add(own[1])
    if not places:
        return {}
    holders = _holders(tree)
    out: Dict[int, dict] = {}
    for key, (lst, at, kind) in places.items():
        if key not in holders:
            continue        # a list no node holds: the wire check refuses, as before
        holder, path = holders[key]
        one = out.get(id(holder)) or new.get(id(holder)) or holder
        one = dict(one)
        inner = one
        for field in path[:-1]:
            inner[field] = dict(inner[field])
            inner = inner[field]
        kept = list(lst)
        for place in sorted(at, reverse=True):
            if 0 <= place < len(kept):
                if kind == "inputs":
                    kept[place] = None
                else:
                    del kept[place]
        inner[path[-1]] = kept
        out[id(holder)] = one
    return out


def _holders(tree) -> Dict[int, Tuple[dict, tuple]]:
    """{id(a list of wires): (the object of the node it is written in, or ``tree.network``
    for the top level's, the fields that lead to it)}."""
    out: Dict[int, Tuple[dict, tuple]] = {}
    for holder in [tree.network, *(n.raw for n in tree.walk())]:
        if not isinstance(holder, dict):
            continue
        for path in (("inputs",), ("connections",), ("network", "connections")):
            at = holder
            for field in path:
                at = at.get(field) if isinstance(at, dict) else None
            if isinstance(at, list):
                out.setdefault(id(at), (holder, path))
    return out
