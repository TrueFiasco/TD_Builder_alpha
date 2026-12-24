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
      the node at the top. So is the first name of any path that starts at ``/``, unless
      the design has a node of that name or gives it as a ``"parent"``: ``"/my_tox/geo1"``
      is ``geo1`` whatever the file is called, which td_validate is not told.
  whatever the component is
      an operator, a ``containers`` entry, a node that names a parent of its own, a
      component listed inside another. It keeps its type, its parameters and the nodes it
      lists itself; the nodes that name it come after those.
  a component nobody describes
      is a Base COMP made up for it, one for each part of a path, and both tools say so:
      it may be another component's name, written wrong. A path that goes on below a node
      that takes nothing in (a file, an operator that is no component) means that node.
  the node itself
      A node is not inside itself. ``geo1`` with ``"parent": "geo1"`` stands where the rest
      of that path says, at the top level. An operator ``geo1`` and a ``containers`` entry
      ``geo1`` are one component, whichever of them says so (``design.joined``); two
      operators, or two entries, are ``geo1`` and ``geo1/geo1``.

A ``containers`` entry that gives a ``"parent"`` and nothing else of itself, not even a name,
is no component of its own: what it lists is the inside of that parent.

Two more forms say the same (ticket 266), and ``with_parents`` reads them as a ``"parent"``
before anything else looks at the design: ``"path": "/project1/fx/noise1"``, which td_convert
writes on every operator, and a name that is a path, ``"name": "fx/noise1"``. Two things are
stricter there, since a path says the whole place: a component the design does not describe is
a refusal and none is made up, and so is one that stands somewhere else than the path says. A
path of one level is the top level, as before. A ``containers`` entry that gives a ``"path"``
and no name is the component of that path (ticket 256).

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

Two ends side by side in a component are written with their paths (``geo1/sphere1``) at the
wire's own place in the list. A wire that crosses the edge of a component is judged by the wire
rules (core/wires.py), as in a design that lists the nodes inside: it enters through an In op,
leaves through an Out op, or is refused. An end written ``../x`` is read from inside the
component the other end stands in, as in that component's own list (ticket 204).
"""
from __future__ import annotations

import json
from typing import Dict, List, NamedTuple, Optional, Tuple

from . import design as _design
from . import op_names as _op_names
from . import wires as _wires

LISTS = ("operators", "containers")


class Folded:
    """What ``folded`` made of a design.

    ``network``   the design with every node inside the component it names
    ``problems``  one sentence for each ``"parent"`` no build can follow, and for each wire
                  that more than one component can hold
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


def with_parents(network: dict, copies: dict, problems: list, remarks: list) -> dict:
    """``network`` with the place that a node of the top level gives by its ``"path"``, or by a
    name that is a path, written as its ``"parent"`` (ticket 266). ``copies`` receives what
    each copy stands for, ``problems`` a sentence for each node that gives two places, and
    ``remarks`` one for each path that ends in another name than the node's. A design with no
    such node comes back as it is."""
    places, meta, as_given = _design.places(network), network.get("meta"), _Fold(
        network, copies, None)
    own = meta.get("root_comp") if isinstance(meta, dict) else None
    listed = [(key, n) for key in LISTS for n in (
        network.get(key) if isinstance(network.get(key), list) else []) if isinstance(n, dict)]
    # (what stands at the top level: an operator called like the root further down is not meant)
    names = {n["name"] for _key, n in listed if isinstance(n.get("name"), str)
             and _design.blank(n.get("parent")) and len(as_given._way(n.get("path"))) < 2}
    new: Dict[int, dict] = {}
    other_end = []                  # (a node, its path, which ends in another name)

    def give(node, name, given):
        """Write the one place that ``given``, [(key, the names above the node)], gives."""
        above, said = max((way for _key, way in given), key=len, default=()), node.get("parent")
        if above and isinstance(said, str) and not _design.blank(said):
            given = given + [("parent", as_given._path_of(said))]
            above = max((way for _key, way in given), key=len)
        # one that says less, "parent": "fx" beside "viz/fx/noise1", says the same
        apart = next((key for key, way in given if _shared(way, above) != len(way)
                      or key == "parent" and not way), None)
        if apart is not None:
            first = next(key for key, way in given if way == above)
            problems.append(
                f"{places.get(id(node))} ('{name}') gives two places: \"{first}\" "
                f"'{node[first]}' and \"{apart}\" '{node[apart]}'. Give the one that is meant, "
                f"e.g. \"name\": \"{name}\" with \"parent\": \"{'/'.join(above)}\""
                + (" and no \"path\"." if "path" in node else "."))
            above = ()                          # (its name alone: one sentence is enough)
        one = {**node, "name": name, **({"parent": "/".join(above)} if above else {})}
        if one != node:
            new[id(node)] = one
            copies[id(one)] = (one, node)

    for key, node in listed:
        name, path = node.get("name"), node.get("path")
        given = []
        if isinstance(name, str) and "/" in name and _is_a_path(name):
            way = _wires.below_root(_parts(name), names)
            name, given = way[-1], [("name", tuple(way[:-1]))]
        way = as_given._way(path)
        if way and way in ((_design.PROJECT_ROOT,), (own,)) and way[0] != name:
            way = ()                        # the root itself
            if key == "containers" and "name" not in node:
                problems.append(
                    f"{places.get(id(node))} gives the path of the root, '{path}', and no "
                    f"\"name\". What stands at the top level is listed in the \"operators\" of "
                    f"the design itself: list it there, or give the entry a \"name\" if a "
                    f"component is meant.")
                continue
        if way and key == "containers" and "name" not in node:
            name = way[-1]
        if not way or not isinstance(name, str) or way[-1] == name:
            if way and isinstance(name, str):
                given.append(("path", way[:-1]))
            if name is not node.get("name") or any(above for _key, above in given):
                give(node, name, given)
        else:
            other_end.append((node, name, given, way))
    if other_end:
        fold = _Fold(_design.replaced(network, new, copies) if new else network, copies, None)
        fold._read_parents()
        for node, name, given, way in other_end:
            # the path of the component it is in, or the operator's own under another name
            inside = any(s.path == way and s.top is not node and (
                fold._can_hold(s.node) or _loads(s.node)) for s in fold.spots.get(way[-1], ()))
            above = way if inside else way[:-1]
            remarks.append(
                f"{places.get(id(node))} ('{name}') gives the path '{node['path']}', which ends "
                f"in another name: " + (
                    f"it is built in '{'/'.join(way)}'." if inside else
                    f"it is built as '{'/'.join((*above, name))}'"
                    + ("" if above else ", at the top level") + ". Give the same name in both, "
                    "or the path of a component of the design that it is to stand in."))
            give(node, name, given + [("path", above)])
    return _design.replaced(network, new, copies) if new else network


def _is_a_path(name: str) -> bool:
    """A name with a slash is the path of an operator when TouchDesigner takes each part."""
    parts = _parts(name)
    return bool(parts) and all(_op_names.is_legal(part) for part in parts)


def out_of_themselves(network: dict, copies: dict, remarks: list) -> dict:
    """``network`` with the place of each node of the top level whose ``"parent"`` is the node
    itself (``_Fold._own_place``) written as its ``"parent"``, before the two descriptions of
    a component are joined by their places (``design.joined``). ``remarks`` receives a
    sentence for each. A design with no such node comes back as it is."""
    fold = _Fold(network, copies, None)
    fold._read_parents()
    new: Dict[int, dict] = {}
    for node in fold.tops:
        place = fold._own_place(node) if fold._told(node)[0] == "parent" else None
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


def named_places(network: dict, copies: Optional[dict] = None
                 ) -> Tuple[Dict[int, tuple], set]:
    """({id(node): the path of the component it is in, by its ``"parent"``, () for the top
    level} for every node of the top level that names one, and for each that has the name of
    one placed by its path (``with_parents``: a path leaves nothing open about which of the
    two is meant), {the path of each component whose inside an entry without a name lists
    (``_only_an_inside``)})."""
    fold = _Fold(network, copies or {}, None)
    fold._read_parents()
    by_path = {fold.names[id(n)] for n in fold.tops if fold._told(n)[0] != "parent"}
    return ({id(n): fold.want[id(n)] for n in fold.tops if fold.names[id(n)] in by_path
             or isinstance(n.get("parent"), str) and not _design.blank(n["parent"])},
            {fold.want[i] for i in fold.insides})


def not_read(network: dict, error: Exception) -> List[str]:
    """The refusal of a design whose ``"parent"``s could not be followed (``folded`` raised
    ``error``): built as it is listed, each node would stand beside its component. Nothing
    for a design without the form."""
    names = [f"'{n.get('name')}'" for key in LISTS for n in (
        network.get(key) if isinstance(network.get(key), list) else [])
        if isinstance(n, dict) and not _design.blank(n.get("parent"))]
    return [f"The \"parent\" of {', '.join(names[:5])}"
            + (f" and {len(names) - 5} more" if len(names) > 5 else "")
            + f" could not be read ({type(error).__name__}: {error}). List these operators in "
              f"the \"operators\" of the component they belong in."] if names else []


def _loads(node: dict):
    """The file or the palette component a node loads its inside from, or None."""
    return node.get("palette") or node.get("external_tox") or node.get("externaltox")


def _shared(a: tuple, b: tuple) -> int:
    """How many names two paths have in common when one is the end of the other; else 0."""
    n = min(len(a), len(b))
    return n if n and a[-n:] == b[-n:] else 0


def _listed(node) -> List[dict]:
    """The nodes a node lists inside itself."""
    ops, _wires, nested = _design.children(node)
    return [c for group in (ops, nested) if isinstance(group, list)
            for c in group if isinstance(c, dict)]


def _names_inside(node) -> List[str]:
    """The names of everything a node lists inside itself, at any depth."""
    inside = _listed(node)
    return [str(c.get("name")) for c in inside] + [n for c in inside for n in _names_inside(c)]


def _parts(value: str) -> List[str]:
    """The names of a path as it is written."""
    return [p for p in (part.strip() for part in value.split("/")) if p not in ("", ".")]


def _only_an_inside(entry: dict) -> bool:
    """A ``containers`` entry says nothing of itself but its ``"parent"``: no name, no type,
    no parameter. (One that gives any of them is a component, called ``container``.)"""
    lists = _design.children(entry)
    says = [key for key, value in entry.items() if value and not _design.blank(value)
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
        self.inner_names = {name for n in self.tops for name in _names_inside(n)}
        for value in [n.get("parent") for n in self.tops]:      # "viz", "viz/geo1"
            if isinstance(value, str) and (len(_parts(value)) == 1
                                           or not value.strip().startswith("/")):
                self.inner_names.update(_parts(value)[:1])
        self.want: Dict[int, tuple] = {}         # the path each "parent" gives
        self.insides: Dict[int, dict] = {}       # entries that only list what is in a parent
        self.spots: Dict[str, List[Spot]] = {}   # name -> the components that have it
        self.held: Dict[int, Spot] = {}          # id(node) -> the component it goes in
        self.lost: List[tuple] = []     # (a node, components of that name in other places)

    # ---- the steps -------------------------------------------------------------------
    def fold(self) -> Folded:
        self._read_parents()
        members = [n for n in self.tops if self.want[id(n)]]
        if members:
            self._place_members(members)
            self._stop_circles(members)
            self._stand_where_the_path_says(members)
            for node, elsewhere in self.lost:       # (now that every other has its place)
                self._not_there(node, elsewhere)
        self._remark_on_the_rest()
        if self.held:
            self._rebuild()
        return self.out

    def _way(self, path) -> tuple:
        """The names of the ``"path"`` a node gives, from the design's top level down."""
        meta = self.network.get("meta")
        return tuple(_wires.below_root(_parts(path), (), own=meta.get("root_comp") if isinstance(
            meta, dict) else None)) if isinstance(path, str) else ()

    def _told(self, node) -> Tuple[str, object]:
        """(the key a top-level node says its place by, what it says there): ``"parent"``, or
        the ``"path"`` or ``"name"`` that ``with_parents`` read as one."""
        own = node
        while id(own) in self.copies:
            own = self.copies[id(own)][1]
        if node.get("parent") == own.get("parent") or _design.blank(node.get("parent")):
            return "parent", node.get("parent")
        return self._by_path(own) or ("parent", node["parent"])

    def _by_path(self, node) -> Optional[Tuple[str, str]]:
        """("path" or "name", what it says) of a node that gives a place inside a component by
        one of them, also beside a ``"parent"``; else None."""
        while id(node) in self.copies:
            node = self.copies[id(node)][1]
        name = node.get("name")
        if len(self._way(node.get("path"))) > 1:
            return "path", node["path"]
        if isinstance(name, str) and len(_wires.below_root(_parts(name), self.top_names)) > 1:
            return "name", name
        return None

    def _read_parents(self):
        """The place each ``"parent"`` gives, and every component one can mean."""
        for node in self.tops:
            self.want[id(node)] = self._path_named(node) if node.get("parent") else ()
        self.insides = {id(n): n for n in self.tops if id(n) in self.entries
                        and self.want[id(n)] and _only_an_inside(n)}
        for node in self.tops:
            self._note(Spot(self.want[id(node)] + self._step(node), node, node, ()))

    def _own_place(self, node) -> Optional[tuple]:
        """The place of a node whose ``"parent"`` is its own name or path, or None when that
        is another component. A ``containers`` entry and a component of that name among the
        operators are not two but one, told in two lists. An operator that holds nothing
        leaves the name to the others that give it as their ``"parent"``."""
        want, name, entry = self.want[id(node)], self.names[id(node)], id(node) in self.entries
        if not want or want[-1] != name or id(node) in self.insides:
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

    def _path_named(self, node) -> tuple:
        value = node["parent"]
        if not isinstance(value, str):
            self.out.problems.append(
                f"{self._label(node)}: \"parent\" is {_design.kind_of(value)}. Write the "
                f"name or the path of the component it sits in, e.g. \"parent\": \"geo1\".")
            return ()
        return self._path_of(value)

    def _path_of(self, value: str) -> tuple:
        """The names of a path, from the design's top level down."""
        given = _parts(value)
        parts = list(given)
        while parts and parts[0] in self.roots and parts[0] not in self.top_names:
            del parts[0]
        if parts == given and len(parts) > 1 and value.strip().startswith("/") \
                and parts[0] not in self.top_names | self.inner_names:
            del parts[0]                  # the root, by a name the design does not give it
        return tuple(parts)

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
        """The components ``want`` can mean: the one with that very path, else those whose
        path has the longest ending in common with it. An operator that is no component is
        one of them only when no component has the path, and one inside a component only by
        its very path: the sentence is about it then."""
        best: List[Spot] = []
        score = (False, False, False, 0)
        for spot in self.spots.get(want[-1], ()):
            shared, very = _shared(spot.path, want), spot.path == want
            component = bool(_loads(spot.node)) or self._can_hold(spot.node)
            if spot.top is me or not shared or spot.below and not (component or very):
                continue
            holds = shared == len(want) and component
            got = (holds and very, holds, very, shared)
            if got > score:
                best, score = [spot], got
            elif got == score and spot.path != best[0].path:
                best.append(spot)
        return best

    def _component(self, want: tuple, me: dict) -> List[Spot]:
        """The component ``want`` names, made up when the design describes none. More than
        one: nobody can say which. One that takes nothing in, though the path goes on below
        it: there is no place."""
        found = self._find(want, me)
        if found:
            return found
        above = self._component(want[:-1], me) if len(want) > 1 else []
        if len(above) > 1 or above and not self._takes_in(above[0].node):
            return above
        made = {"name": want[-1], "type": "base", "family": "COMP", "operators": []}
        self.out.made[id(made)] = made
        self.names[id(made)] = want[-1]
        spot = Spot(want, made, made, ())
        self.spots.setdefault(want[-1], []).append(spot)
        if above:
            self.held[id(made)] = above[0]
        return [spot]

    def _place_members(self, members):
        cannot: Dict[int, tuple] = {}      # a node that takes nothing in -> those that name it
        # a path before a name: a component made up for "a/b" is the one "b" means
        told = {id(n): self._told(n)[0] != "parent" for n in members}
        for node in sorted(members, key=lambda n: (told[id(n)], -len(self.want[id(n)]))):
            if told[id(node)]:                  # a path: nothing is made up for it
                found = self._find(self.want[id(node)], node)
                if len(found) != 1:
                    self.lost.append((node, found))
                    continue
            else:
                found = self._component(self.want[id(node)], node)
            spot = found[0]
            if len(found) > 1:
                paths = ", ".join(f"'{'/'.join(s.path)}'" for s in found)
                self.out.problems.append(
                    f"{self._label(node)} names the parent '{node['parent']}', and the "
                    f"design has {len(found)} components of that name: {paths}. Give the "
                    f"path of the one that is meant, e.g. \"parent\": "
                    f"\"{'/'.join(spot.path)}\".")
            elif self._takes_in(spot.node):
                self.held[id(node)] = spot
            else:
                cannot.setdefault(id(spot.node), (spot, []))[1].append(node)
        self.out.problems.extend(self._no_place(*one) for one in cannot.values())

    def _stand_where_the_path_says(self, members):
        """A node placed by its path in a component that stands somewhere else."""
        for node in members:
            spot = self.held.get(id(node))
            if spot and self._by_path(node) and self._above(node) != self.want[id(node)]:
                del self.held[id(node)]
                self.lost.append((node, [spot]))

    def _not_there(self, node, found: List[Spot]):
        """The refusal of a node whose path goes through a component the design does not have
        there. ``found``: components of that name in other places."""
        (key, value), want = self._by_path(node) or self._told(node), self.want[id(node)]
        homes = {self._home(s.top) + s.below for spots in self.spots.values() for s in spots}
        name, by_path = self.names[id(node)], key == "path"
        gone = next((want[:n] for n in range(1, len(want) + 1) if want[:n] not in homes), want)
        said = (f"{self._label(node)} gives the {key} '{value}', and the design has no "
                f"component '{'/'.join(gone)}'")
        there = [self._home(s.top) + s.below for s in found]
        if by_path and _parts(value)[0] == want[0] and value.strip().startswith("/") \
                and gone == want[:1] and (len(want) == 1 or want[1:] in homes):
            there, why = [want[1:]], f"if '{want[0]}' is the root of a file"
        elif there:
            said += f" (it has {', '.join(repr('/'.join(path)) for path in there)})"
            why = "if that one is meant" if len(there) == 1 else "for the first of them"
        ways = [f"write \"{key}\": \"" + "/".join(
            ([f"/{_design.PROJECT_ROOT}"] if by_path else []) + [*there[0], name])
            + f"\" {why}"] if there else []
        if all(_op_names.is_legal(part) for part in want):
            add = ", ".join(json.dumps({
                "name": path[-1], "type": "base", "family": "COMP",
                **({"parent": "/".join(path[:-1])} if path[:-1] else {})})
                for path in (want[:n] for n in range(len(gone), len(want) + 1))
                if path not in homes)
            ways.append(f"add {add} to \"operators\"")
        ways.append(f"list '{name}' in the \"operators\" of the component it belongs in")
        if not by_path:
            ways.append(f"name it '{_op_names.legal_name(value.strip('/'))}' if no path is meant, "
                        f"also in the wires and expressions that name it")
        ways = "; or ".join(ways)
        self.out.problems.append(f"{said}. {ways[0].upper()}{ways[1:]}.")

    def _no_place(self, spot: Spot, inside: list) -> str:
        """The refusal of the ``"parent"`` of the nodes ``inside``: ``spot``, or a component
        further down its path."""
        holder, names, one = spot.node, self._named(inside), len(inside) == 1
        name = "/".join(spot.path) if spot.below else self.names[id(holder)]
        it = "it" if any(_shared(spot.path, self.want[id(n)]) for n in inside) \
            else "a component inside it"
        by_path = any(self._told(n)[0] != "parent" for n in inside)
        if by_path:                             # (its "parent" is with_parents' word for it)
            they = f"{names}, whose place is inside it. "
            if _loads(holder):
                return (f"'{name}' loads its inside from '{_loads(holder)}', so what the design "
                        f"puts inside it would not be built: {they}Give {'it' if one else 'them'} "
                        f"another place.")
            return (f"'{name}' is a {_design.token(holder)}, not a component, so what the design "
                    f"puts inside it would not be built: {they}Make '{name}' a component (e.g. "
                    f"\"type\": \"base\", \"family\": \"COMP\") or give "
                    f"{'it' if one else 'them'} another place.")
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

    def _takes_in(self, node) -> bool:
        """What a design lists inside ``node`` is built there."""
        return self._can_hold(node) and not _loads(node)

    def _can_hold(self, node) -> bool:
        """An operator that gives no type and no family is a Base COMP when it is a
        parent; a ``containers`` entry is a component whatever it says. A type that is no
        text has a sentence of its own, which is no reason for a second one here."""
        kind = node.get("type")
        return (id(node) in self.entries or _design.is_comp_type(node)
                or (_design.blank(kind) and _design.blank(node.get("family")))
                or not (kind is None or isinstance(kind, str)))

    def _stop_circles(self, members):
        """Two nodes that name each other as ``"parent"`` have no place."""
        for node in members:
            ring, at = [node], node
            while id(at) in self.held:
                at = self.held[id(at)].top
                if at is node:
                    names = " and ".join(f"'{self.names[id(n)]}'" for n in ring)
                    by_path = any(self._told(n)[0] != "parent" for n in ring)
                    self.out.problems.append(
                        f"{names} are inside each other by their "
                        + ("paths: no build can place them. Give one of them another place."
                           if by_path else
                           "\"parent\": no build can place them. Take one \"parent\" out."))
                    for n in ring:
                        self.held.pop(id(n), None)
                    break
                if any(at is n for n in ring):
                    break                       # a ring further up, found from its own nodes
                ring.append(at)

    def _step(self, node) -> tuple:
        """What a top-level node adds to the path of the component it is in: its name."""
        return () if id(node) in self.insides else (self.names[id(node)],)

    def _above(self, node) -> tuple:
        """The path of the component a top-level node is in, in the folded design."""
        spot = self.held.get(id(node))
        return () if spot is None else self._home(spot.top) + spot.below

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
        """A ``"parent"`` the design does not describe, and one that says another place than
        the one the node is built in."""
        def differs(want, path):
            shared = _shared(want, path)
            return not shared or any(p in self.spots for p in want[:-shared])

        for made in self.out.made.values():
            inside = [n for n in self.tops if id(n) in self.held
                      and self.held[id(n)].node is made]
            if inside:
                other = next((s for s in self.spots[made["name"]]
                              if not (_loads(s.node) or self._can_hold(s.node))), None)
                self.out.remarks.append(
                    f"{self._named(inside)}: the design describes no component "
                    f"'{'/'.join(self._home(made))}', the \"parent\" given there"
                    + ("" if other is None else
                       f" (its '{'/'.join(other.path if other.below else other.path[-1:])}' is a "
                       f"{_design.token(other.node)})")
                    + ", so a Base COMP is made for it. Add it to \"operators\" to choose its "
                      "type, or give the name of the component that is meant.")
        for node in self.insides.values():
            if id(node) in self.held and id(self.held[id(node)].node) not in self.out.made:
                path = "/".join(self._home(node))
                self.out.remarks.append(
                    f"{self._label(node)} gives the \"parent\" '{node['parent']}' and no "
                    f"\"name\" or type of its own: what it lists is built in '{path}' itself. "
                    f"Give it a \"name\" if a component inside '{path}' is meant.")
        for node in self.tops:
            if id(node) in self.held:
                want, path = self.want[id(node)], self._above(node)
                if differs(want, path):
                    self.out.remarks.append(
                        f"{self._label(node)} names the parent '{node['parent']}', and the "
                        f"design has that component at '{'/'.join(path)}': it is built "
                        f"there. Give '{path[-1]}' the \"parent\" it belongs in if that is "
                        f"not meant.")

        def walk(node, path):
            for child in _listed(node):
                value, name = child.get("parent"), str(child.get("name", "?"))
                if value and (not isinstance(value, str)
                              or differs(self._path_of(value), path)):
                    self.out.remarks.append(
                        f"'{name}' is listed inside '{'/'.join(path)}' and names the parent "
                        f"{value!r}: it is built where it is listed, and \"parent\" has no "
                        f"effect. List it in the component it belongs in.")
                way = self._way(child.get("path"))[:-1]
                if way and differs(way, path):
                    self.out.remarks.append(
                        f"'{name}' is listed inside '{'/'.join(path)}' and gives the path "
                        f"'{child['path']}': it is built where it is listed, and \"path\" has no "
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
        if added and id(given) not in self.entries and _design.blank(one.get("type")):
            one["type"], one["family"] = "base", "COMP"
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

    def _drawable(self, source: tuple, target: tuple) -> bool:
        """A wire can be drawn between the two places: side by side, or over the edge of a
        component through its Out op or its In op."""
        def levels(path, base):       # the components the node can be an end of a wire in
            above = self.places.get(path[:-1], {})
            through = _loads(above) or _design.base_type(self.places.get(path, {})) == base
            return {path[:-1], path[:-2] if len(path) > 1 and through else path[:-1]}
        return bool(levels(source, "out") & levels(target, "in"))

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
        drawn = [p for p in pairs if self._drawable(p[0][1], p[1][1])]
        top = [p for p in both if p[0][0] == ()]                 # the top level has both
        beside = [p for p in drawn if () in (p[0][0], p[1][0])]  # it has one, beside the other
        settled = beside if top and not any(p in drawn for p in top) else []
        readings = (settled, top,
                    [p for p in both if p in drawn],             # a component that has both
                    beside, drawn, both, pairs if len(pairs) == 1 else [])   # the wire rules name it
        meant = next(filter(None, readings), [])
        if len(meant) > 1 and all(".." in path or self._is_there(path)
                                  for ends in meant for _from, path in ends):
            self.out.problems.append(self._several(given, meant, at))
            return []
        if settled:
            self.out.remarks.append(self._settled(given, meant[0], top[0], at))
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

        def named(value):
            ends = sorted(self._ends(value), key=lambda e: (e[0] != here, e[0] != ()))
            path = next((p for _at, p in ends if self._drawable(p, me)),
                        ends[0][1] if len(ends) == 1 else None)
            if path is None:
                return value                       # the wire rules name it
            rooted = bool(here) and self._from_root(value)      # no name inside a component
            if path[:len(here)] != here or path == here:        # outside: they name it too
                return "/".join([".."] * len(here) + list(path)) if rooted else value
            told = list(path[len(here):])
            return "/".join(told) if rooted or told != self._wire_parts(value) else value

        inputs = []
        for item in node["inputs"]:
            if isinstance(item, dict):
                keys = [k for k in ("src",) + _design.WIRE_SOURCE_KEYS if item.get(k) is not None]
                new = {k: named(item[k]) for k in keys}
                item = {**item, **new} if any(new[k] is not item[k] for k in keys) else item
            elif isinstance(item, str):
                item = named(item)
            inputs.append(item)
        if all(a is b for a, b in zip(inputs, node["inputs"])):
            return node
        one = dict(node, inputs=inputs)
        self.copies[id(one)] = (one, node)
        return one
