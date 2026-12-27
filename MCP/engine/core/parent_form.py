"""The ``"parent"`` form: what is inside a component, listed beside it.

A design may list a component's inside as nodes of the top level that name it::

    {"operators": [{"name": "geo1", "type": "COMP:geo"},
                   {"name": "sphere1", "type": "SOP:sphere", "parent": "geo1"}]}

That is the design that lists ``sphere1`` in ``geo1``'s own ``"operators"``, and ``folded``
reads it as that one, once, for td_validate and for both builders (``design.read`` calls
it). Nothing after it knows the form.

Which component a ``"parent"`` names:

  its name, ``"geo1"``, or its path, ``"/project1/viz/geo1"``
      ``project1`` and the names the design gives its root (``design.own_roots``) in front
      of a path are the top level itself; a ``"parent"`` that is only such a name leaves
      the node at the top. So is the first name of any path that starts at ``/``, unless the
      design has a node of that name or gives it as a ``"parent"``: ``"/my_tox/geo1"`` is
      ``geo1`` whatever the file is called, which td_validate is not told. Where a node has the
      name, ``v/my_tox``, the path goes through that one. The file can have it as well, and one
      thing says so: the design describes a component at the very place the rest of the path
      gives from the top level, ``geo1`` beside ``v``. With a ``v/my_tox/geo1`` there too,
      nobody can say which is meant. (Where the top level has a component ``my_tox``, described
      or made up, the name is that one's.) Every other name of a path counts: ``"viz/geo1"`` is
      no ``geo1`` of the top level, whether the design has a ``viz`` or not. It is refused, and
      the sentence says where ``geo1`` is. So is ``"../geo1"``: nothing is above the top level,
      where a ``"parent"`` is read from.
  whatever the component is
      an operator, a ``containers`` entry, a node that names a parent of its own, a
      component listed inside another. It keeps its type, its parameters and the nodes it
      lists itself; the nodes that name it come after those.
  a component nobody describes
      is a Base COMP made up for it, at the top level or in a component the design does
      describe, and both tools say so: it may be another component's name, written wrong.
      A path with two such names in it (``"a/b"``, and the design has neither) is a guess,
      and is refused. A path that goes on below a node that takes nothing in (a file, an
      operator that is no component) means that node.
  the node itself
      A node is not inside itself. ``geo1`` with ``"parent": "geo1"`` stands where the rest
      of that path says, at the top level. (The path a node gives for itself is read as it is
      written: with ``"/my_tox/geo1"`` it is in the ``v/my_tox`` above, whatever the top level
      has.) An operator ``geo1`` and a ``containers`` entry ``geo1`` are one component,
      whichever of them says so (``design.joined``); two operators, or two entries, are
      ``geo1`` and ``geo1/geo1``.

A ``containers`` entry that gives a ``"parent"`` and nothing else of itself, not even a name,
is no component of its own: what it lists is the inside of that parent.

A ``"parent"`` nobody can follow is a refusal: a name two components have, a component that
loads its inside from a file, an operator that is no component, two nodes inside each other,
a value that is not text.

The wires follow. A wire of the design's list is read from the top level first, as in any
design; where that has not both its ends, from the component that has. Several can: then the
wire is refused with their names, unless one of its ends says which (its path, or a name that
only one of them has; ticket 235). An end with its path says which also where the top level has
both, and no wire from there can join them: ``geo1/sphere1`` to ``null1`` is the wire inside
``geo1``, with a second ``null1`` at the top level or without, and both tools say how it was
read. ``geo1/out1`` to ``null1`` leaves ``geo1`` through its Out op, and an end written from
the root, ``/project1/null1``, is the node at the top level. An operator's ``inputs`` are read
in its own component first.

A name without a path is a node beside the wire, never one inside a component the wire goes
into or comes out of: ``src`` to ``in1``, the In op of ``geo1``, is refused as in the design
that lists ``in1`` in ``geo1``, and the sentence gives the path to write.

Two ends side by side in a component are written with their paths (``geo1/sphere1``) at the
wire's own place in the list. A wire that crosses the edge of a component is judged by the wire
rules (core/wires.py), as in a design that lists the nodes inside: it enters through an In op,
leaves through an Out op, or is refused. An end written ``../x`` is read from inside the
component the other end stands in, as in that component's own list (ticket 204).
"""
from __future__ import annotations

from typing import Dict, List, NamedTuple, Optional, Tuple

from . import design as _design
from . import wires as _wires

LISTS = ("operators", "containers")


class Folded:
    """What ``folded`` made of a design.

    ``network``   the design with every node inside the component it names
    ``problems``  one sentence for each ``"parent"`` no build can follow, and for each wire
                  that more than one component can hold or that needs the path of an end
    ``remarks``   one sentence for each ``"parent"`` that is not where the node is built,
                  for each component made up for one, and for each wire with an end that
                  could be another node
    ``made``      {id(node object): node object}: the components made up for a name the
                  design does not describe
    """

    def __init__(self, network):
        self.network = network
        self.problems: List[str] = []
        self.remarks: List[str] = []
        self.made: Dict[int, dict] = {}


class Spot(NamedTuple):
    """A component a ``"parent"`` can mean."""
    path: Tuple[str, ...]    # where the design says it is
    node: dict
    top: dict                # the node of the top level it is, or is inside of
    below: Tuple[str, ...]   # the names from that one down to it


def folded(network: dict, copies: Optional[dict] = None, place=None) -> Folded:
    """``network`` with every node of the top level that names a ``"parent"`` inside that
    component (``Folded``). ``copies`` receives what each copy stands for
    (``design.Design.own``); ``place(node)`` is where the design lists a node, for the
    sentences.

    The design passed in is not written to. One without the form comes back as it is, and
    so does a folded one."""
    return _Fold(network, {} if copies is None else copies, place).fold()


def out_of_themselves(network: dict, copies: dict, remarks: list) -> dict:
    """``network`` with the place of each node of the top level whose ``"parent"`` is the node
    itself (``_Fold._own_place``) written as its ``"parent"``, before the two descriptions of
    a component are joined by their places (``design.joined``). ``remarks`` receives a
    sentence for each. A design with no such node comes back as it is.

    The paths of the other nodes are read as they are written, too: whether the first name of
    one is the file's depends on where the nodes stand that get their places here."""
    fold = _Fold(network, {}, None)
    fold._read_parents(as_written=True)
    new: Dict[int, dict] = {}
    for node in fold.tops:
        place = fold._own_place(node)
        if place is None:
            continue
        name, path = fold.names[id(node)], "/".join(place)
        remarks.append(
            f"'{name}' gives its own name as its \"parent\" ('{node['parent']}'), and no node is "
            f"inside itself: it is built " + (f"in '{path}'" if path else "at the top level")
            + (f". If a second '{name}' inside '{name}' is meant, list it in the \"operators\" "
               f"of the first." if fold._can_hold(node) else "."))
        one = new[id(node)] = {**node, "parent": path or "/"}
        copies[id(one)] = (one, node)
    return _design.replaced(network, new, copies) if new else network


def named_places(network: dict) -> Tuple[Dict[int, tuple], set]:
    """({id(node): the path of the component it is in, by its ``"parent"``, () for the top
    level} for every node of the top level that names one, {the path of each component whose
    inside an entry without a name lists (``_only_an_inside``)}).

    Two nodes of one name that write one path are in one place, also where one of them writes it
    from the root and its first name is the file's: ``"/my_tox/geo1"`` and ``"my_tox/geo1"``. A
    path that can mean two components stays as it is written, and ``folded`` refuses it."""
    fold = _Fold(network, {}, None)
    fold._read_parents()
    says = {id(n): (fold.names[id(n)], fold.paths[id(n)][0]) for n in fold.tops}
    read = {says[id(n)]: fold.want[id(n)] for n in fold.tops
            if fold.paths[id(n)][1] and len(fold._find(fold.want[id(n)], n)) < 2}
    return ({id(n): read.get(says[id(n)], fold.paths[id(n)][0]) for n in fold.tops
             if isinstance(n.get("parent"), str) and not _blank(n["parent"])},
            {fold.want[i] for i in fold.insides})


def not_read(network: dict, error: Exception) -> List[str]:
    """The refusal of a design whose ``"parent"``s could not be followed (``folded`` raised
    ``error``): built as it is listed, each node would stand beside its component. Nothing
    for a design without the form."""
    names = [f"'{n.get('name')}'" for key in LISTS for n in (
        network.get(key) if isinstance(network.get(key), list) else [])
        if isinstance(n, dict) and not _blank(n.get("parent"))]
    return [f"The \"parent\" of {', '.join(names[:5])}"
            + (f" and {len(names) - 5} more" if len(names) > 5 else "")
            + f" could not be read ({type(error).__name__}: {error}). List these operators in "
              f"the \"operators\" of the component they belong in."] if names else []


def _loads(node: dict):
    """The file or the palette component a node loads its inside from, or None."""
    return node.get("palette") or node.get("external_tox") or node.get("externaltox")


def _ends_with(path: tuple, names: tuple) -> bool:
    """``path`` leads to the place ``names`` gives: its name, or the end of its path."""
    return bool(names) and path[-len(names):] == names


def _shared(a: tuple, b: tuple) -> int:
    """How many names two paths have in common when one is the end of the other; else 0."""
    n = min(len(a), len(b))
    return n if n and a[-n:] == b[-n:] else 0


def _listed(node) -> List[dict]:
    """The nodes a node lists inside itself."""
    ops, _wires, nested = _design.children(node)
    return [c for group in (ops, nested) if isinstance(group, list)
            for c in group if isinstance(c, dict)]


def _all_inside(node) -> List[dict]:
    """The nodes a node lists inside itself, at any depth."""
    return [n for c in _listed(node) for n in (c, *_all_inside(c))]


def _parts(value: str) -> List[str]:
    """The names of a path as it is written."""
    return [p for p in (part.strip() for part in value.split("/")) if p not in ("", ".")]


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _only_an_inside(entry: dict) -> bool:
    """A ``containers`` entry says nothing of itself but its ``"parent"``: no name, no type,
    no parameter. (One that gives any of them is a component, called ``container``.)"""
    lists = _design.children(entry)
    says = [key for key, value in entry.items() if value and not _blank(value)
            and key not in _design.INSIDE_KEYS + _design.REMARK_KEYS]
    return says == ["parent"] and any(lists) and all(isinstance(group, list) for group in lists)


class _Fold:
    def __init__(self, network, copies, place):
        self.out = Folded(network)
        self.network, self.copies = network, copies
        self.roots = _design.own_roots(network)
        self.place = place or (lambda node: "")
        self.listed = {key: network.get(key) if isinstance(network.get(key), list) else []
                       for key in LISTS}
        self.tops = [n for key in LISTS for n in self.listed[key] if isinstance(n, dict)]
        self.entries = {id(n) for n in self.listed["containers"]}     # and those further down
        self.names = {id(n): str(n.get("name", "container" if id(n) in self.entries else
                                       f"op{i}")) for i, n in enumerate(self.tops)}
        self.top_names = set(self.names.values())
        self.known: set = set()      # the names of all nodes, and what a "viz/geo1" begins with
        self.on_top: set = set()     # those of the components the design describes at the top
        self.made_up: set = set()    # those of the components a "parent" makes up there
        self._find_the_top()
        self.paths: Dict[int, Tuple[tuple, tuple]] = {}     # each "parent" (_path_named)
        self.want: Dict[int, tuple] = {}         # the one of the two it is read as
        self.insides: Dict[int, dict] = {}       # entries that only list what is in a parent
        self.spots: Dict[str, List[Spot]] = {}   # name -> the components that have it
        self.held: Dict[int, Spot] = {}          # id(node) -> the component it goes in

    def _find_the_top(self):
        """``known``, ``on_top`` and ``made_up``. A ``"parent"`` of one name makes a component up
        when nothing it can mean has the name but the node that gives it and what is inside that
        node: a ``p`` in ``"p"`` is in another ``p`` (``out_of_themselves`` came before). Where
        nobody describes a ``p``, the one a longer path makes up (``"viz/p"``) is meant."""
        said = [n["parent"] if isinstance(n.get("parent"), str) else "" for n in self.tops]
        every = [(self.names.get(id(node), str(node.get("name"))), node, i)
                 for i, top in enumerate(self.tops) for node in (top, *_all_inside(top))]
        self.known.update(name for name, _node, _i in every)
        self.known.update(_parts(value)[0] for value in said if _parts(value) and (
            len(_parts(value)) == 1 or not value.strip().startswith("/")))
        paths = [self._path_of(value)[0] for value in said]
        # (an operator and an entry with one name and one "parent" are one component)
        who = [(self.names[id(top)], path) for top, path in zip(self.tops, paths)]
        have: Dict[str, set] = {}       # name -> who has it, or a component of that name inside
        for name, node, i in every:
            if node is self.tops[i] or self._is_component(node):
                have.setdefault(name, set()).add(who[i])
        longer = {path[-1] for path in paths if len(path) > 1}
        for top, me, path in zip(self.tops, who, paths):
            if not path and self._is_component(top):
                self.on_top.add(me[0])
            elif len(path) == 1 and (have[path[0]] <= {me} if path[0] in have
                                     else path[0] not in longer):
                self.made_up.add(path[0])

    # ---- the steps -------------------------------------------------------------------
    def fold(self) -> Folded:
        self._read_parents()
        members = [n for n in self.tops if self.want[id(n)]]
        if members:
            self._place_members(members)
            self._stop_circles(members)
            self._stop_shortened(members)
        self._remark_on_the_rest()
        if self.held:
            self._rebuild()
        return self.out

    def _read_parents(self, as_written=False):
        """The place each ``"parent"`` gives, and every component one can mean, in the order of the
        design's lists. ``as_written``, for ``out_of_themselves``: no name that a node of the
        design has is taken for the file's. Nor is it in a path that ends in the node's own name:
        whether that is its own was asked there, of the whole path."""
        for node in self.tops:
            self.paths[id(node)] = self._path_named(node) if node.get("parent") else ((), ())
        self.insides = {id(n): n for n in self.tops if id(n) in self.entries
                        and self.paths[id(n)][0] and _only_an_inside(n)}
        # (a component that stands at the rest of a path has a shorter one itself, or none)
        for node in sorted(self.tops, key=lambda n: len(self.paths[id(n)][1])):
            whole, rest = self.paths[id(node)]
            keep = as_written or whole[-1:] == (self.names[id(node)],)
            self.want[id(node)] = rest if rest and not keep and self._stands(rest) else whole
            self._note_top(node)
        # (of two that describe one component the first is meant, not the one read first)
        self.spots.clear()
        for node in self.tops:
            self._note_top(node)

    def _note_top(self, node):
        want = self.want[id(node)]      # (one that goes up is no place: where it is listed)
        self._note(Spot((() if ".." in want else want) + self._step(node), node, node, ()))

    def _own_place(self, node) -> Optional[tuple]:
        """The place of a node whose ``"parent"`` is its own name or path, or None when that
        is another component. A ``containers`` entry and a component of that name among the
        operators are not two but one, told in two lists. An operator that holds nothing
        leaves the name to the others that give it as their ``"parent"``."""
        want, name, entry = self.want[id(node)], self.names[id(node)], id(node) in self.entries
        if not want or want[-1] != name or ".." in want or id(node) in self.insides:
            return None
        twin = next((n for n in self.tops if self.names[id(n)] == name and self.want[id(n)] == want
                     and (id(n) in self.entries) != entry), None)
        # (a shorter path may go on above when it starts with a "parent" of its own)
        others = [s for s in self._find(want, node) if s.top is not twin
                  and (len(s.path) >= len(want) or self.want[id(s.top)])]
        if not others:
            alone = self._can_hold(node) or not any(
                self.want[id(n)][:len(want)] == want for n in self.tops if n is not node)
            return want[:-1] if alone else None
        other = others[0].node
        one = twin is None and len(others) == 1 and (id(other) in self.entries) != entry \
            and self._can_hold(other if entry else node)
        return others[0].path[:-1] if one else None

    def _path_named(self, node) -> Tuple[tuple, tuple]:
        value = node["parent"]
        if not isinstance(value, str):
            self.out.problems.append(
                f"{self._label(node)}: \"parent\" is {_design.kind_of(value)}. Write the "
                f"name or the path of the component it sits in, e.g. \"parent\": \"geo1\".")
            return (), ()
        return self._path_of(value)

    def _path_of(self, value: str) -> Tuple[tuple, tuple]:
        """(the names of a path, from the design's top level down; those after the first, where
        that one can be the file's though a node has it, and else none)."""
        given = _parts(value)
        parts = list(given)
        while parts and parts[0] in self.roots and parts[0] not in self.top_names:
            del parts[0]
        path = tuple(parts)
        if parts != given or len(path) < 2 or not value.strip().startswith("/"):
            return path, ()
        if path[0] not in self.known:     # the root, by a name the design does not give it
            return path[1:], ()
        return path, () if path[0] in self.on_top | self.made_up else path[1:]

    def _stands(self, path: tuple) -> bool:
        """The design describes a component at ``path``, read from the top level."""
        if len(path) == 1:
            return path[0] in self.on_top
        return path[0] in self.on_top | self.made_up and any(
            s.path == path and self._is_component(s.node) for s in self.spots.get(path[-1], ()))

    def _note(self, spot: Spot):
        """Remember ``spot``, and every node inside it."""
        node = spot.node
        if id(node) not in self.insides:
            self.spots.setdefault(spot.path[-1], []).append(spot)
        if _loads(node) or not (id(node) in self.entries or _design.is_comp_type(node)):
            return
        ops, _wires, nested = _design.children(node)
        for group, entry in ((ops, False), (nested, True)):
            for child in group if isinstance(group, list) else []:
                if isinstance(child, dict) and _design.usable_name(child.get("name")):
                    name = child["name"]
                    self.entries.update([id(child)] if entry else [])
                    self._note(Spot(spot.path + (name,), child, spot.top,
                                    spot.below + (name,)))

    def _find(self, want: tuple, me: dict) -> List[Spot]:
        """The components ``want`` can mean, the path in the ``"parent"`` of ``me`` or its
        beginning: ``_nearest``. Where its first name was taken for the file's, also those it
        leads to with that name (``v/main/geo1`` for ``/main/geo1``)."""
        found, (whole, rest) = self._nearest(want, me), self.paths[id(me)]
        return found if want != rest else found + [
            s for s in self._nearest(whole, me)
            if self._is_component(s.node) and _ends_with(s.path, whole)]

    def _nearest(self, want: tuple, me: dict) -> List[Spot]:
        """The component with the very path ``want``, else those whose path has the longest
        ending in common with it. An operator that is no component is one of them only when no
        component has the path, and one inside a component only by its very path: the sentence
        is about it then."""
        best: List[Spot] = []
        score = (False, False, False, 0)
        for spot in self.spots.get(want[-1], ()):
            shared, very = _shared(spot.path, want), spot.path == want
            component = self._is_component(spot.node)
            if spot.top is me or not shared or spot.below and not (component or very):
                continue
            holds = shared == len(want) and component
            got = (holds and very, holds, very, shared)
            if got > score:
                best, score = [spot], got
            elif got == score and spot.path != best[0].path:
                best.append(spot)
        return best

    def _component(self, want: tuple, me: dict) -> Tuple[List[Spot], tuple]:
        """(the component ``want`` names, made up when the design describes none; the names of
        ``want`` that go on below it). More than one: nobody can say which. One that takes
        nothing in, though the path goes on below it: there is no place. An empty list: two
        names of the path are not described, or the path goes up (``..``)."""
        found = self._find(want, me)
        if found or ".." in want:
            return found, ()
        above, known = [], want
        while len(known) > 1 and not above:
            known = known[:-1]
            above = self._find(known, me)
        if len(above) > 1 or above and not self._takes_in(above[0].node):
            return above, want[len(known):]
        if len(want) > 1 + (_shared(above[0].path, known) if above else 0):
            return [], ()
        made = {"name": want[-1], "type": "base", "family": "COMP", "operators": []}
        self.out.made[id(made)] = made
        self.names[id(made)] = want[-1]
        spot = Spot(want, made, made, ())
        self.spots.setdefault(want[-1], []).append(spot)
        if above:
            self.held[id(made)] = above[0]
        return [spot], ()

    def _place_members(self, members):
        cannot: Dict[int, tuple] = {}      # a node that takes nothing in -> those that name it
        unknown: Dict[tuple, list] = {}    # a path with two names nobody describes -> the same
        # a path before a name: a component made up for "a/b" is the one "b" means
        for node in sorted(members, key=lambda n: -len(self.want[id(n)])):
            found, below = self._component(self.want[id(node)], node)
            if not found:
                unknown.setdefault(self.want[id(node)], []).append(node)
                continue
            spot = found[0]
            if len(found) > 1:
                paths = ", ".join(f"'{'/'.join(s.path)}'" for s in found)
                name = f"named '{spot.path[-1]}'" if below else "of that name"
                self.out.problems.append(
                    f"{self._label(node)} names the parent '{node['parent']}', and the "
                    f"design has {len(found)} components {name}: {paths}. Give the "
                    f"path {'through' if below else 'of'} the one that is meant, e.g. "
                    f"\"parent\": \"{'/'.join(spot.path + below)}\".")
            elif self._takes_in(spot.node):
                self.held[id(node)] = spot
            else:
                cannot.setdefault(id(spot.node), (spot, []))[1].append(node)
        self.out.problems.extend(self._no_place(*one) for one in cannot.values())
        self.out.problems.extend(
            f"{self._named(nodes)}: the design describes no component '{'/'.join(want)}' "
            f"(\"parent\": \"{nodes[0]['parent']}\")" + (
                f", and nothing is above its top level, where a \"parent\" is read from. Give "
                f"the name or the path of the component that is meant, without '..', or take "
                f"\"parent\" out to stay at the top level." if ".." in want else
                f" and no '{'/'.join(want[:-1])}' to hold it. A Base COMP is made for one name "
                f"nobody describes; a path of two is a guess. Add the components of that path to "
                f"\"operators\", each with the one above it as its \"parent\", or give the name "
                f"of the component that is meant.") for want, nodes in unknown.items())

    def _no_place(self, spot: Spot, inside: list) -> str:
        """The refusal of the ``"parent"`` of the nodes ``inside``: ``spot``, or a component
        further down its path."""
        holder, names, one = spot.node, self._named(inside), len(inside) == 1
        name = "/".join(spot.path) if spot.below else self.names[id(holder)]
        it = "it" if any(_shared(spot.path, self.want[id(n)]) for n in inside) \
            else "a component inside it"
        if _loads(holder):
            place = self.place(holder)
            return (f"{f'{place} ({name!r})' if place else repr(name)} loads its inside from "
                    f"'{_loads(holder)}', so the operators that name {it} as \"parent\" would "
                    f"not be built: {names}. Take their \"parent\" out, or name a component of "
                    f"the design.")
        return (f"'{name}' is a {_design.token(holder)}, not a component, so what it lists "
                f"inside it would not be built: {names}, which "        # (ticket 241's words)
                f"{f'names {it} as its' if one else f'name {it} as their'} \"parent\". Make "
                f"'{name}' a component (e.g. \"type\": \"base\", \"family\": \"COMP\") or "
                f"take \"parent\" off {'it' if one else 'them'}.")

    def _is_component(self, node) -> bool:
        return bool(_loads(node)) or self._can_hold(node)

    def _takes_in(self, node) -> bool:
        """What a design lists inside ``node`` is built there."""
        return self._can_hold(node) and not _loads(node)

    def _can_hold(self, node) -> bool:
        """A ``containers`` entry is a component whatever it says. An operator without a
        type, or with one that is no text, has a sentence of its own, the one it has in the
        design that lists the nodes inside it. That is no reason for a second one here."""
        kind = node.get("type")
        return (id(node) in self.entries or _design.is_comp_type(node)
                or (_blank(kind) and _blank(node.get("family")))
                or not (kind is None or isinstance(kind, str)))

    def _stop_circles(self, members):
        """Two nodes that name each other as ``"parent"`` have no place."""
        for node in members:
            ring, at = [node], node
            while id(at) in self.held:
                at = self.held[id(at)].top
                if at is node:
                    names = " and ".join(f"'{self.names[id(n)]}'" for n in ring)
                    self.out.problems.append(
                        f"{names} are inside each other by their \"parent\": no build can "
                        f"place them. Take one \"parent\" out.")
                    for n in ring:
                        self.held.pop(id(n), None)
                    break
                if any(at is n for n in ring):
                    break                       # a ring further up, found from its own nodes
                ring.append(at)

    def _stop_shortened(self, members):
        """A path that ends with the name of a component standing somewhere else is a
        refusal. Building in that one would drop the names in front (ticket 241). Where the
        component has no place itself, its own sentence is the one to follow."""
        elsewhere: Dict[tuple, list] = {}   # (the path given, the path of the component)
        for node in members:
            if id(node) in self.held and not self._followed(node):
                top = node
                while id(top) in self.held:
                    top = self.held[id(top)].top
                if not self.want.get(id(top)):
                    where = self.paths[id(node)][0], self._above(node)
                    elsewhere.setdefault(where, []).append(node)
        self.out.problems.extend(self._stands_elsewhere(want, path, nodes)
                                 for (want, path), nodes in elsewhere.items())

    def _followed(self, node) -> bool:
        """The component a top-level node goes in stands at the path its ``"parent"`` gives."""
        return self._leads_to(self._above(node), *self.paths[id(node)])

    @staticmethod
    def _leads_to(path: tuple, whole: tuple, rest: tuple) -> bool:
        """What ``_path_of`` gives leads to the component at ``path``."""
        return _ends_with(path, whole) or path == rest

    def _stands_elsewhere(self, want: tuple, path: tuple, nodes: list) -> str:
        """The refusal of the ``"parent"`` of ``nodes``, the path ``want`` to a component that
        is at ``path``: where it stands, and both ways to write what may be meant."""
        same = next(n for n in range(1, len(want)) if want[-n - 1:] != path[-n - 1:])
        first, above, front = want[-same], path[:-same], want[:-same]
        holders = [s for s in self.spots.get(front[-1], ())
                   if id(s.node) not in self.out.made and _ends_with(self._place(s), front)]
        open_ = [self._place(s) for s in holders if self._takes_in(s.node)]
        fronts, moved, up = "/".join(front), "", ".." in front     # (no component is "..")
        if not up and (open_ or not holders):
            home = "/".join(open_[0] if len(open_) > 1 else front)
            by_parent = any(self._home(n) == above + (first,) for n in self.tops
                            if id(n) not in self.insides)
            moved = ", or " + (
                "" if holders else f"add '{fronts}' to \"operators\" and " if len(front) == 1 else
                f"add what is missing of '{fronts}' to \"operators\", each with the one above it "
                f"as its \"parent\", and ") + (
                f"give '{first}' \"parent\": \"{home}\"" if by_parent
                else f"list '{first}' in '{home}'")
        return (f"{self._named(nodes)}: the design has no component '{'/'.join(want)}' "
                f"(\"parent\": \"{nodes[0]['parent']}\"). Its '{first}' is "
                + (f"in '{'/'.join(above)}'" if above else "at the top level")
                + ("" if up else f", not in '{fronts}'" if holders
                   else f", and it describes no '{fronts}'")
                + f". Write \"parent\": \"{'/'.join(path)}\" if that one is meant{moved}.")

    def _place(self, spot: Spot) -> tuple:
        """Where the component ``spot`` stands in the folded design."""
        return self._home(spot.top) + spot.below

    def _step(self, node) -> tuple:
        """What a top-level node adds to the path of the component it is in: its name."""
        return () if id(node) in self.insides else (self.names[id(node)],)

    def _above(self, node) -> tuple:
        """The path of the component a top-level node is in, in the folded design."""
        spot = self.held.get(id(node))
        return () if spot is None else self._place(spot)

    def _home(self, node) -> tuple:
        """The path of a top-level node in the folded design."""
        return self._above(node) + self._step(node)

    # ---- the sentences ---------------------------------------------------------------
    def _label(self, node) -> str:
        where, name = self.place(node), self.names[id(node)]
        return where if where and id(node) in self.insides else \
            f"{where} ('{name}')" if where else f"'{name}'"

    def _named(self, nodes) -> str:
        """The names of some nodes, for a sentence: ``'a', 'b' and 3 more``."""
        names = [name for n in nodes for name in (
            [str(c.get("name")) for c in _listed(n)] if id(n) in self.insides
            else [self.names[id(n)]])]
        shown = ", ".join(f"'{name}'" for name in names[:5])
        return shown + (f" and {len(names) - 5} more" if len(names) > 5 else "")

    def _remark_on_the_rest(self):
        """A ``"parent"`` the design does not describe, and one of a node that is listed
        somewhere else."""
        for made in self.out.made.values():
            inside = [n for n in self.tops if id(n) in self.held
                      and self.held[id(n)].node is made]
            if inside:
                other = next((s for s in self.spots[made["name"]]
                              if not self._is_component(s.node)), None)
                self.out.remarks.append(
                    f"{self._named(inside)}: the design describes no component "
                    f"'{'/'.join(self._home(made))}', the \"parent\" given there"
                    + ("" if other is None else
                       f" (its '{'/'.join(other.path if other.below else other.path[-1:])}' is a "
                       f"{_design.token(other.node)})")
                    + ", so a Base COMP is made for it. Add it to \"operators\" to choose its "
                      "type, or give the name of the component that is meant.")
        for node in self.insides.values():
            if id(node) in self.held and id(self.held[id(node)].node) not in self.out.made \
                    and self._followed(node):
                path = "/".join(self._home(node))
                self.out.remarks.append(
                    f"{self._label(node)} gives the \"parent\" '{node['parent']}' and no "
                    f"\"name\" or type of its own: what it lists is built in '{path}' itself. "
                    f"Give it a \"name\" if a component inside '{path}' is meant.")

        def walk(node, path):
            for child in _listed(node):
                value, name = child.get("parent"), str(child.get("name", "?"))
                if value and not (isinstance(value, str)
                                  and self._leads_to(path, *self._path_of(value))):
                    self.out.remarks.append(
                        f"'{name}' is listed inside '{'/'.join(path)}' and names the parent "
                        f"{value!r}: it is built where it is listed, and \"parent\" has no "
                        f"effect. List it in the component it belongs in.")
                if not _loads(child):
                    walk(child, path + (name,))
        for node in self.tops:
            if not _loads(node) and (id(node) in self.entries or _design.is_comp_type(node)):
                walk(node, self._home(node))

    # ---- the folded design -----------------------------------------------------------
    def _rebuild(self):
        first = {id(n): i for i, n in enumerate(self.tops)}

        def rank(node):      # a made-up component stands where the first node naming it does
            return first[id(node)] if id(node) in first else min(
                (rank(n) for n in [*self.tops, *self.out.made.values()]
                 if self.held.get(id(n)) and self.held[id(n)].node is node),
                default=len(first))

        everyone = [*self.tops, *sorted(self.out.made.values(), key=rank)]
        self.adds: Dict[int, list] = {}
        for node in sorted((n for n in everyone if id(n) in self.held), key=rank):
            self.adds.setdefault(id(self.held[id(node)].node), []).append(node)
        self.homes: Dict[str, List[tuple]] = {}
        self.places: Dict[tuple, dict] = {}         # every node by its path
        for node in everyone:
            home = self._home(node)
            for one, at in [(c, home + (str(c.get("name")),)) for c in _listed(node)] \
                    if id(node) in self.insides else [(node, home)]:
                homes = self.homes.setdefault(at[-1], [])
                homes.extend([at] if at not in homes else [])
                self._put(one, at)

        ops, nested = ([self._built(n) if isinstance(n, dict) else n
                        for n in self.listed[key] if id(n) not in self.held] for key in LISTS)
        nested += [self._built(n) for n in everyone
                   if id(n) in self.out.made and id(n) not in self.held]
        network = _design.with_lists(self.network, True, ops, nested, self.copies)
        if isinstance(self.network.get("connections"), list):
            network["connections"] = [w for i, wire in enumerate(self.network["connections"])
                                      for w in self._rewired(wire, f"connections[{i}]")]
        self.out.network = network

    def _built(self, node: dict) -> dict:
        """``node`` with every node that goes inside it, at any depth."""
        given, node = node, self._with_inputs(node)
        added = self.adds.get(id(given), [])
        found = _design.child_lists(node, False)
        lists = [at[0][at[1]] if at else [] for at in found]
        if _loads(node) or not all(isinstance(group, list) for group in lists):
            return node
        ops, nested = ([self._built(n) if isinstance(n, dict) else n for n in group]
                       for group in lists)
        wires: list = []
        for child in added:
            if id(child) in self.insides:       # what it lists, and not the entry
                for group, more in zip((ops, wires, nested), _design.children(self._built(child))):
                    group.extend(more)
            else:
                (nested if id(child) in self.entries or id(child) in self.out.made
                 else ops).append(self._built(child))
        if id(node) in self.out.made:
            node.update({"operators": ops}, **({"containers": nested} if nested else {}),
                        **({"connections": wires} if wires else {}))
            return node
        if not wires and len(ops) == len(lists[0]) and len(nested) == len(lists[1]) and all(
                a is b for a, b in zip([*ops, *nested], [*lists[0], *lists[1]])):
            return node
        one = _design.with_lists(node, False, ops, nested, self.copies)
        own = _design.children(one)[1]
        if wires and isinstance(own, list):     # after its own, in the list that is read
            (one if one.get("connections") or not own else one["network"])["connections"] = \
                [*own, *wires]
        return one

    # ---- the wires -------------------------------------------------------------------
    def _put(self, node: dict, path: tuple):
        """Remember that ``node`` stands at ``path``, and what it lists inside itself."""
        self.places[path] = node
        if _loads(node):
            return
        ops, _wires, nested = _design.children(node)
        for child in [c for group in (ops, nested) if isinstance(group, list) for c in group]:
            if isinstance(child, dict):
                self._put(child, path + (str(child.get("name")),))

    def _is_there(self, path: tuple) -> bool:
        """The folded design has a node at ``path``, or its build makes one: a helper DAT
        beside its operator, what a component's file holds."""
        name = path[-1]
        return path in self.places or \
            any(_loads(self.places.get(path[:n], {})) for n in range(1, len(path))) or \
            any(path[:-1] + (name[:i],) in self.places for i, c in enumerate(name) if c == "_")

    def _drawn_in(self, source: tuple, target: tuple) -> set:
        """The components a wire between the two places can be drawn in: side by side, or
        over the edge of a component through its Out op or its In op."""
        def levels(path, base):       # the components the node can be an end of a wire in
            above = self.places.get(path[:-1], {})
            through = _loads(above) or _design.base_type(self.places.get(path, {})) == base
            return {path[:-1], path[:-2] if len(path) > 1 and through else path[:-1]}
        return levels(source, "out") & levels(target, "in")

    def _too_deep(self, source: tuple, target: tuple) -> list:
        """Which of the two ends (``_ends``) of a wire that can be drawn are read from inside
        a component the wire comes out of (0) or goes into (1). None where it can be drawn
        beside what its two names mean."""
        return min(([i for i, (home, _path) in enumerate((source, target))
                     if home != above[:len(home)]]
                    for above in self._drawn_in(source[1], target[1])), key=len)

    def _ends(self, value) -> List[Tuple[tuple, tuple]]:
        """(the component it is read from, the path) of what an end of a wire can name, the
        places that are there before all others; nothing for a name the top level never
        had. An end with the root in front (``/project1/a``) is the one at the top level,
        where that has one."""
        parts = self._wire_parts(value)
        if not parts or parts[0] == "..":
            return []
        homes = self.homes.get(parts[0])
        if homes is None:         # a helper DAT is beside its operator: glsl1_pixel
            hosts = [n for n in self.homes if parts[0].startswith(n + "_")]
            homes = [h[:-1] + (parts[0],) for h in self.homes[max(hosts, key=len)]] \
                if hosts else []
        ends = [(home[:-1], home + tuple(parts[1:])) for home in homes]
        ends = [end for end in ends if self._is_there(end[1])] or ends
        return self._from_root(value) and [end for end in ends if end[0] == ()] or ends

    def _wire_parts(self, value) -> list:
        return _wires.below_root(_wires.own_level([p for p in value.split("/") if p], None),
                                 self.homes) if isinstance(value, str) else []

    def _from_root(self, value: str) -> bool:
        """An end of a wire has the root in front."""
        return self._wire_parts(value) != [p for p in value.split("/") if p]

    def _beside(self, value, others) -> List[Tuple[tuple, tuple]]:
        """``_ends`` of an end no node of the top level has: it is looked for in each
        component the other end is in, and ``../x`` from inside that one."""
        parts, places = self._wire_parts(value), [(at, at) for at, _path in others]
        up = _wires.ups(parts)
        if up:      # an end given by its path is in the component that path goes down to
            places = [(at, path[:-1] if path in self.homes.get(path[-1], ()) else at)
                      for at, path in others]
            places = [p for p in places if len(p[1]) >= up] or places
        ends = [(at, home + tuple(_wires.own_level(parts, "/".join(home))))
                for at, home in places] if parts else []
        return ends if up or len(ends) == 1 else [e for e in ends if self._is_there(e[1])]

    def _rewired(self, wire, at: str) -> list:
        """The wire where its two ends are now: itself, or one with their paths. ``at`` is its
        place in the design. No wire where several components can hold it: a refusal."""
        if not isinstance(wire, dict):
            return [wire]
        given = [next((wire[k] for k in keys if wire.get(k) is not None), None)
                 for keys in (_design.WIRE_SOURCE_KEYS, _design.WIRE_TARGET_KEYS)]
        sources, targets = map(self._ends, given)
        if not sources:
            sources = self._beside(given[0], targets)
        elif not targets:
            targets = self._beside(given[1], sources)
        pairs = [(s, d) for s in sources for d in targets]
        both = [p for p in pairs if p[0][0] == p[1][0]]          # read from one component
        drawn = [p for p in pairs if self._drawn_in(p[0][1], p[1][1])]
        deep = [p for p in drawn if self._too_deep(*p)]          # an end needs its path
        drawn = [p for p in drawn if p not in deep]
        top = [p for p in both if p[0][0] == ()]                 # the top level has both
        beside = [p for p in drawn if () in (p[0][0], p[1][0])]  # it has one, beside the other
        settled = beside if top and not any(p in drawn for p in top) else []
        readings = (settled, top,
                    [p for p in both if p in drawn],             # a component that has both
                    beside, drawn, deep, both, pairs if len(pairs) == 1 else [])  # the wire rules name it
        meant = next(filter(None, readings), [])
        if len(meant) > 1 and all(".." in path or self._is_there(path)
                                  for ends in meant for _from, path in ends):
            self.out.problems.append(self._several(given, meant, at))
            return []
        if settled:
            self.out.remarks.append(self._settled(given, meant[0], top[0], at))
        elif meant and meant is deep:
            self.out.problems.append(self._by_its_path(given, meant[0], (), at))
        out = []
        for ends in meant:      # (more than one only of ends that are nowhere: no wire is built)
            changed = {}
            for keys, value, end in zip((_design.WIRE_SOURCE_KEYS, _design.WIRE_TARGET_KEYS),
                                        given, ends):
                if list(end[1]) != self._wire_parts(value):
                    changed.update({k: "/".join(end[1]) for k in keys
                                    if wire.get(k) is not None})
            one = {**wire, **changed} if changed else wire
            if one is not wire:
                self.copies[id(one)] = (one, wire)
            out.append(one)
        return out or [wire]

    def _settled(self, given: list, meant: tuple, top: tuple, at: str) -> str:
        """What both tools say of a wire read beside the end that has its path (``meant``),
        and not from the top level, which has both its ends (``top``) and cannot draw it."""
        end = 0 if meant[0] != top[0] else 1
        way, through = (("from", "an In op"), ("to", "an Out op"))[end]
        home, path = ("/".join(p) for p in meant[end])
        return _wires.with_place(
            f"Connection {_wires.label(*given)} is read as the wire inside '{home}', {way} "
            f"'{path}'. The '{given[end]}' at the top level is another node: a wire {way} that "
            f"one goes through {through} of '{home}'.", at, way)

    def _by_its_path(self, given: list, meant: tuple, scope: tuple, at: str) -> str:
        """The refusal of a wire that names a node inside a component without its path, from
        the list of ``scope``."""
        deep = [(("from", "to")[i], given[i], "/".join(meant[i][1])) for i in self._too_deep(*meant)]
        return _wires.with_place(
            _wires.by_its_path(_wires.label(*given), "/".join(scope), deep), at,
            deep[0][0] if len(deep) == 1 else None)

    def _several(self, given: list, meant: list, at: str) -> str:
        """The refusal of a wire each pair of places in ``meant`` could be."""
        meant = sorted(meant)
        # an end from above (../x) follows the other one, and an end by its path is settled
        open_ = [self._wire_parts(value)[0] != ".." and len({path for _from, path in ends}) > 1
                 for value, ends in zip(given, zip(*meant))]
        places = list(dict.fromkeys("/".join(end[0]) for ends in meant
                                    for end, is_open in zip(ends, open_) if is_open))
        example = tuple("/".join(end[1]) if is_open else value
                        for value, end, is_open in zip(given, meant[0], open_))
        names = [value for value, is_open in zip(given, open_) if is_open]
        return _wires.with_place(
            _wires.which_parent(_wires.label(*given), places, names, example), at,
            "to" if open_[1] else "from")

    def _with_inputs(self, node: dict) -> dict:
        """``node`` with the sources of its own ``inputs`` as they are named where it is
        now: by name beside it, by path from the top level."""
        if id(node) not in self.names or not isinstance(node.get("inputs"), list):
            return node
        me = self._home(node)
        here = me[:-1]

        def named(value, i):
            ends = sorted(self._ends(value), key=lambda e: (e[0] != here, e[0] != ()))
            drawn = [e for e in ends if self._drawn_in(e[1], me)]
            end = next((e for e in drawn if not self._too_deep(e, (here, me))), None) \
                or next(iter(drawn or (ends if len(ends) == 1 else ())), None)
            if end is None:
                return value                       # the wire rules name it
            path = end[1]
            rooted = bool(here) and self._from_root(value)      # no name inside a component
            if path[:len(here)] != here or path == here:        # outside: they name it too
                return "/".join([".."] * len(here) + list(path)) if rooted else value
            if end in drawn and self._too_deep(end, (here, me)):
                at = f"{self.place(node)}.inputs[{i}]"
                meant = [(e, (here, me)) for e in drawn if e[1][:len(here)] == here]
                self.out.problems.append(
                    self._several([value, me[-1]], meant, at) if len(meant) > 1 else
                    self._by_its_path([value, me[-1]], meant[0], here, at))
            told = list(path[len(here):])
            return "/".join(told) if rooted or told != self._wire_parts(value) else value

        inputs = []
        for i, item in enumerate(node["inputs"]):
            if isinstance(item, dict):
                keys = [k for k in ("src",) + _design.WIRE_SOURCE_KEYS if item.get(k) is not None]
                new = {k: named(item[k], i) for k in keys}
                item = {**item, **new} if any(new[k] is not item[k] for k in keys) else item
            elif isinstance(item, str):
                item = named(item, i)
            inputs.append(item)
        if all(a is b for a, b in zip(inputs, node["inputs"])):
            return node
        one = dict(node, inputs=inputs)
        self.copies[id(one)] = (one, node)
        return one
