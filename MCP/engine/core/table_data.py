"""Which table an entry of ``"table_data"`` fills (ticket 255). One entry fills one table.

``reach(tree, specs)`` is asked once for a design, by ``design_parts.settle``, so
td_validate and both builders have one answer. The tables are the Table DATs a design lists,
at every level and in every form (``"parent"`` too), and those the build makes for an
operator (``ramp1_keys``). A key is read

  as a path from the top of the design
      ``"a/cfg"``, ``"/project1/a/cfg"``; ``"cfg"`` is the path of a table at the top level.
      What may stand in front is what a ``"parent"`` takes there (``parent_form.from_the_top``).
  then as a name
      ``"cfg"`` is the one table called ``cfg``, however deep. Where several are, a table
      with rows of its own, and one another entry names by its path, are left out. One that
      remains takes the rows, and a note says which it is. Several are a refusal with their
      paths: nobody can say which one is meant.

A key that finds no table is a refusal with the path, or the operator, that works.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from . import design as _design
from . import design_parts as _parts
from . import parent_form as _parent_form
from . import param_values as _values

Path = Tuple[str, ...]


class Seat(NamedTuple):
    """A table of the built file."""
    path: Path       # its names, from the top of the design down
    own: Any         # the rows the design gives it elsewhere than in "table_data", or None


class Reach:
    """What the entries of ``"table_data"`` reach.

    ``rows``      {path of a table: its rows}
    ``problems``  one sentence for each entry with rows that no table takes, and for two
                  entries that give one table two sets of rows
    ``notes``     one sentence for each entry whose name other tables have too: which one
                  takes the rows
    ``instead``   {path of a table that has rows: the end of the sentence that refuses the
                  entry's as a second set, where another table of that name has none}
    """

    def __init__(self, tree, seats: List[Seat]):
        self.rows: Dict[Path, Any] = {}
        self.problems: List[str] = []
        self.notes: List[str] = []
        self.instead: Dict[Path, str] = {}
        self._seats = {seat.path: seat for seat in seats}
        self._nodes: Dict[Path, Any] = {}
        for node in tree.in_design_order():
            self._nodes.setdefault(node.scope + (node.name,), node)
        self._roots = _design.own_roots(tree.network)
        self._tops = {path[0] for path in self._nodes if len(path) == 1}
        self._inner = {path[-1] for path in self._nodes if len(path) > 1}

    def path_of(self, key: str) -> Path:
        """The names of ``key`` read as a path from the top of the design."""
        return _parent_form.from_the_top(key, self._roots, self._tops, self._inner)

    def meant(self, key: str) -> Tuple[List[Path], list]:
        """(the tables, the nodes of the design) ``key`` can mean: the table with that path,
        else those of that name, else what is no table by the same two readings."""
        path = self.path_of(key)
        tables = [path] if path in self._seats else [] if is_path(key) else self._called(key)
        if tables:
            return tables, [self._nodes[at] for at in tables if at in self._nodes]
        if path in self._nodes:
            return [], [self._nodes[path]]
        return [], [] if is_path(key) else [
            node for at, node in self._nodes.items() if at[-1] == key]

    def _called(self, name: str) -> List[Path]:
        return [path for path in self._seats if path[-1] == name]


def is_path(key: str) -> bool:
    return "/" in key


def form(name: str) -> str:
    """The Table DAT ``name`` as a design lists it."""
    return json.dumps({"name": name, "type": "table", "family": "DAT"}, ensure_ascii=False)


def _shown(paths, limit: int = 5) -> str:
    """'a/cfg', 'b/cfg' and 'c/cfg'."""
    said = [f"'{'/'.join(path)}'" for path in paths[:limit]]
    if len(paths) > limit:
        said.append(f"{len(paths) - limit} more")
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def _seats(tree, specs: dict) -> List[Seat]:
    """Every table of the built file, in the order the design lists them."""
    scopes = _parts._by_scope(tree)
    tables: Dict[Path, Any] = {}            # path -> the rows on the Table DAT itself
    filled: Dict[Path, Any] = {}            # path -> the rows an operator gives for it
    for node in tree.in_design_order():
        if _parts.is_table(node):
            own = next((rows for _, rows in _parts.table_places(node.raw)), None)
            tables.setdefault(node.scope + (node.name,), own)
        beside = scopes.get(node.scope, {})
        for spec, given in _parts._helpers(node, specs):
            text = _parts.helper_text(node, spec, specs)[1]
            link = _values.plain(given)
            linked = _parts.dat_named(node, spec, text, link, beside)
            if linked:                      # the text is the name of the DAT that holds it
                text, link = None, linked
            if link and not _parts.plain_name(link):
                continue
            name = link or f"{node.name}{spec.get('suffix', '')}"
            path = node.scope + (name,)
            if spec["dat"] == "table" and name not in beside:
                tables.setdefault(path, None)
            if _parts.is_text(text):
                filled.setdefault(path, text)
    return [Seat(path, filled.get(path) if own is None else own) for path, own in tables.items()]


def reach(tree, specs: dict) -> Reach:
    """See the module's text. An entry without rows (``null``, an empty list) and one whose
    rows no build can read reach nothing; ``design_parts`` has a sentence for them."""
    data = _parts._table_data(tree)
    got = Reach(tree, _seats(tree, specs) if data else [])
    entries = [(str(key), rows) for key, rows in data.items()
               if isinstance(rows, list) and _parts.is_text(rows)
               and not _parts.rows_problem(rows, "", "")]
    by_name = []
    keys: Dict[Path, str] = {}
    for key, rows in entries:               # a path goes before a name
        path = got.path_of(key)
        if path in got._seats:
            _take(got, keys, path, key, rows)
        else:
            by_name.append((key, rows))
    paths = set(got.rows)
    for key, rows in by_name:
        called = [] if is_path(key) else got._called(key)
        if not called:
            got.problems.append(_finds_nothing(got, key))
            continue
        free = [path for path in called if path not in paths and got._seats[path].own is None]
        if len(free) > 1:
            got.problems.append(
                f"\"table_data\" gives rows for '{key}', and {len(free)} tables of that name "
                f"have none yet, {_shown(free)}: no build can tell which one is meant. Write "
                f"the path of the table as the key, with an entry for each.")
        elif free or len(called) == 1:
            path = (free or called)[0]
            _take(got, keys, path, key, rows)
            if len(called) > 1:
                got.notes.append(
                    f"\"table_data\" gives rows for '{key}', and {len(called)} tables have "
                    f"that name: they go to {_shown([path])}, the one without rows of its "
                    f"own. That path as the key names it alone.")
        elif not any(_parts.same_rows(rows, got.rows.get(path, got._seats[path].own))
                     for path in called):
            got.problems.append(
                f"\"table_data\" gives rows for '{key}', and each table of that name, "
                f"{_shown(called)}, has other rows of its own. Give the rows of a table once.")
    for key, _rows in entries:
        _say_of_the_others(got, keys, key)
    return got


def _take(got: Reach, keys: Dict[Path, str], path: Path, key: str, rows) -> None:
    if path in got.rows and not _parts.same_rows(got.rows[path], rows):
        got.problems.append(
            f"'{'/'.join(path)}' gets its rows twice, from \"{keys[path]}\" and from \"{key}\" "
            f"in \"table_data\", and they differ. Give the rows once.")
    else:
        got.rows.setdefault(path, rows)
        keys.setdefault(path, key)


def _say_of_the_others(got: Reach, keys: Dict[Path, str], key: str) -> None:
    """``key`` is the path of a table and could be the name of another one that gets no rows:
    a bare name, or a path whose first name was taken for the root."""
    path, given = got.path_of(key), _parent_form._parts(key)
    for_the_root = len(given) > len(path) and given[0] not in got._roots
    if keys.get(path) != key or is_path(key) and not for_the_root:
        return
    others = [other for other in got._called(path[-1])
              if other != path and other not in got.rows and got._seats[other].own is None]
    if not others:
        return
    own = got._seats[path].own
    if own is not None and not _parts.same_rows(own, got.rows[path]):
        got.instead[path] = (f" If they are for {_shown(others)}, write that path as the key."
                             if len(others) == 1 else
                             f" If they are for one of {_shown(others)}, write its path as the "
                             f"key.")
        return
    where = f"'{path[-1]}' at the top level" if len(path) == 1 else _shown([path])
    got.notes.append(
        f"\"table_data\" gives the rows of '{key}' to {where} only. {_shown(others)} "
        f"{'has' if len(others) == 1 else 'have'} the same name and "
        f"{'gets' if len(others) == 1 else 'get'} none of them: for rows there, give an entry "
        f"with that path as its key.")


def _finds_nothing(got: Reach, key: str) -> str:
    """The refusal of an entry whose key finds no table, with what works."""
    path = got.path_of(key)
    says = f"\"table_data\" gives rows for '{key}', "
    if not path:
        return says + "which is no table: no build writes them. Write the path of a Table DAT."
    name = path[-1]
    same = got.meant(key)[1]
    there = next((node for node in same if _parts.is_dat(node)), same[0] if same else None)
    if there is not None and _parts.is_dat(there):
        return (f"{says}which is a {_parts.written_token(there)} and holds a text, not rows. "
                f"Give it in \"content\", or make '{key}' a Table DAT, e.g. {form(name)}.")
    if there is not None:
        return (f"{says}which is a {_parts.written_token(there) or 'component'} and not a DAT: "
                f"no build writes them. Name a Table DAT of the design, e.g. {form('table1')}.")
    if not is_path(key):
        return (f"{says}and the design has no operator of that name: no build writes them. "
                f"Name a Table DAT of the design, e.g. {form(name)}.")
    says += "and the design has no operator at that path: no build writes them. "
    called = got._called(name)
    if called:
        return says + (f"It has a table of that name at {_shown(called)}: write that path as "
                       f"the key." if len(called) == 1 else
                       f"It has tables of that name at {_shown(called)}: write the path of one "
                       f"as the key.")
    if len(path) == 1:
        return f"{says}Add the Table DAT at the top level: {form(name)}."
    above = got._nodes.get(path[:-1])
    if above is not None and above.is_container and not (above.is_palette or above.is_external):
        return (f"{says}Add the Table DAT in the \"operators\" of '{'/'.join(path[:-1])}': "
                f"{form(name)}.")
    return (f"{says}'{'/'.join(path[:-1])}' is no component whose inside the design lists. Add "
            f"the Table DAT where the design lists operators, e.g. at the top level, "
            f"{form(name)} with the key \"{name}\".")
