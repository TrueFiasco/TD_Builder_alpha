"""What the KB knows about one parameter of a node, for the rule in ``menu_rule``.

A record is found by the word the build writes for the node ("TOP:comp") and the name it
writes for the parameter, never by family: "operand" or "format" has other words on another
operator.

The index also says whether a menu's list was compared with TouchDesigner. The KB build
records that in ``operators.json`` together with a digest of all lists; when the lists in the
file no longer give that digest, somebody changed them afterwards and the record is void.

Standard library and ``paths`` only, so a process without the rest of the engine can use it.
"""

import hashlib
import json
import logging
import os
import re
import threading
from typing import Dict, Iterator, NamedTuple, Optional

logger = logging.getLogger(__name__)

# The fields of a KB record the rule reads, by the KB's names.
_LISTS = ("menuNames", "menuLabels")
_FIELDS = ("type", "default", "former_words", "machine_menu", "keeps_any_word")


class Found(NamedTuple):
    operator: str       # the entry's name, "Composite TOP"
    param: str          # the parameter's current name; the one asked for may be an old one
    menu: dict          # the record, as menu_rule.judge takes it
    measured: bool      # its list was compared with TouchDesigner


class _Entry(NamedTuple):
    name: str
    menus: Dict[str, dict]      # current parameter name -> record
    old_names: Dict[str, str]   # old parameter name -> current one, or "" when two claim it
    several: frozenset = frozenset()    # parameters that take several operators


# A parameter of the type ``op`` takes several operators when its label is a plural (Select
# CHOP "CHOPs", Render TOP "Camera(s)", "Lights") or its text names patterns (Render TOP
# "Geometry": "You can use Pattern Matching"). The plurals below are each one DAT or text.
_ONE_EACH = ("callbacks", "directives", "types", "attributes", "vertices", "ss", "us", "is")
_PATTERN = re.compile(r"\bpatterns?\b", re.I)


def _takes_several(p: dict) -> bool:
    label = str(p.get("display_name") or "").strip().lower()
    plural = label.endswith(("s", "(s)")) and not label.endswith(_ONE_EACH)
    return plural or bool(_PATTERN.search(str(p.get("description") or "")))


class MenuIndex:
    """The menu records of one registry (the parsed ``operators.json``). It keeps only what the
    rule reads: about 11 MB, where the parsed file takes some 70."""

    def __init__(self, registry: dict):
        operators = registry.get("operators") or []
        said = registry.get("metadata") or {}
        measured_on = str(said.get("menus_measured_on") or "")
        if measured_on and said.get("menus_digest") != menus_digest(operators):
            logger.warning("KB/operators.json: the menu lists are not the ones compared with "
                           "TouchDesigner %s; none counts as measured", measured_on)
            measured_on = ""
        self.td_build = measured_on     # as the KB spells it, "099.2025.33550"; "" if void
        self._not_measured = frozenset(said.get("menus_not_measured") or ())
        self._entries: Dict[str, _Entry] = {}
        # Build words first: a name never takes the place of another entry's build word.
        for op in sorted(operators, key=lambda op: not op.get("build_token")):
            self._entries.setdefault(entry_key(op), _entry(op))
        self._order = list(dict.fromkeys(map(entry_key, operators)))

    def find(self, token: str, param: str) -> Optional[Found]:
        """What the KB knows about ``param`` of a node whose ``.n`` file starts with ``token``,
        or None. An old parameter name leads to the current record: TouchDesigner still
        loads a value under it."""
        entry = self._entries.get(token)
        if entry is None:
            return None
        if param in entry.menus:
            return self._found(entry, param)
        if param not in entry.old_names:
            return None
        current = entry.old_names[param]
        if not current:
            return Found(entry.name, param, _DISAGREE, False)
        return self._found(entry, current)

    def takes_several(self, token: str, param: str) -> bool:
        """The KB says parameter ``param`` (or the one it is an old name of) of the node
        written as ``token`` takes several operators, written with a space between
        (``_takes_several``; ticket 251)."""
        entry = self._entries.get(token)
        if entry is None:
            return False
        return entry.old_names.get(param, param) in entry.several

    def codes(self, token: str) -> tuple:
        """The current parameter names of the operator written as ``token``, in the order
        of the file; empty when the KB does not know it."""
        entry = self._entries.get(token)
        return tuple(entry.menus) if entry else ()

    def records(self) -> Iterator[Found]:
        """Every parameter once, under its current name, in the order of the file."""
        for key in self._order:
            entry = self._entries[key]
            for param in entry.menus:
                yield self._found(entry, param)

    def _found(self, entry: _Entry, param: str) -> Found:
        measured = bool(self.td_build) and entry.name not in self._not_measured
        return Found(entry.name, param, entry.menus[param], measured)


def entry_key(op: dict) -> str:
    """The word an entry is filed under: its build word, else one made of family and name
    ("Band EQ CHOP" -> "CHOP:bandeq"), which is what a design that uses it resolves to."""
    if op.get("build_token"):
        return op["build_token"]
    family, name = str(op.get("family") or ""), str(op.get("name") or "")
    short = name.removesuffix(family).lower()
    return f"{family}:{''.join(c for c in short if c.isalnum())}"


_DISAGREE = {"records_disagree": True}


def _entry(op: dict) -> _Entry:
    menus: Dict[str, dict] = {}
    old_names: Dict[str, str] = {}
    several = set()
    for p in op.get("parameters") or ():
        code = p.get("code")
        if p.get("type") == "op" and _takes_several(p):
            several.add(code)
        record = {k: p[k] for k in _FIELDS if p.get(k) is not None}
        record.update((k, tuple(p[k])) for k in _LISTS if p.get(k))
        menus[code] = record if menus.setdefault(code, record) == record else _DISAGREE
        for old in p.get("former_names") or ():
            old_names[old] = code if old_names.setdefault(old, code) == code else ""
    # Compared with their defaults; only a menu's default is of use from here on.
    for record in menus.values():
        if record.get("type") != "menu":
            record.pop("default", None)
    return _Entry(str(op.get("name") or ""), menus, old_names, frozenset(several))


def menus_digest(operators) -> str:
    """The digest the KB build recorded, computed again from the file's lists: the second copy
    of ``kb_build/corrections.py::menus_digest``, whose definition is frozen."""
    lists = [[op.get("name"), p.get("code"), p.get("menuNames") or [], p.get("menuLabels") or []]
             for op in operators for p in op.get("parameters") or []
             if p.get("menuNames") or p.get("menuLabels")]
    text = json.dumps(lists, separators=(",", ":"))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


# --- the hints for the live edit tools ------------------------------------------------
# Live, the webserver component judges a value by TouchDesigner's own list at that moment.
# Three things that list cannot say come from the KB, and the live client sends them with
# each write call: a menu's old words, that the machine fills it, that it keeps any word.
def hint_key(name) -> str:
    """The key of an operator's row: its name in lower-case letters and digits ("Movie File
    In TOP" -> "moviefileintop"). TouchDesigner's own label and family read the same, so
    the component finds its row without a KB."""
    return "".join(c for c in str(name).lower() if c.isalnum())


def hints_of(registry: dict) -> Dict[str, dict]:
    """``{operator key: {"old": {parameter: {old word: current word}}, "machine":
    [parameter, ...], "any": [parameter, ...]}}`` for every operator that has any of the
    three; a row holds only what it has. They follow from the records themselves, whether
    or not the lists were compared with TouchDesigner. Two records of one name that
    disagree give nothing."""
    table: Dict[str, dict] = {}
    for op in registry.get("operators") or ():
        entry = _entry(op)
        row = table.get(hint_key(entry.name), {})
        for param, menu in entry.menus.items():
            if menu.get("former_words"):
                row.setdefault("old", {})[param] = dict(menu["former_words"])
            if menu.get("machine_menu"):
                row.setdefault("machine", []).append(param)
            if menu.get("keeps_any_word"):
                row.setdefault("any", []).append(param)
        if row:
            table[hint_key(entry.name)] = row
    return table


_lock = threading.Lock()        # one read of the file at a time
_hints = (None, None)           # (the file, its table)


def live_hints(path=None) -> Dict[str, dict]:
    """``hints_of`` the installed KB, read at the first call (2 to 3 s, a peak of some 340 MB
    that is released) and kept: the few rows, not the index. Without a KB file the table is
    empty and the next call looks again. ``path``: the registry file, for a caller that
    cannot import ``paths`` (the live server has neither the repository root nor the engine
    on its path)."""
    global _hints
    if path is None:
        from paths import KB_OPERATORS as path  # lazy: repo-root module
    path = os.fspath(path)
    with _lock:
        kept, table = _hints
        if kept == path:
            return table
        try:
            with open(path, encoding="utf-8") as f:
                table = hints_of(json.load(f))
        except FileNotFoundError:
            return {}
        except Exception as e:  # noqa: BLE001 - a broken KB file is the KB check's to report
            logger.error("KB/operators.json cannot be read (%s); the live tools get no menu "
                         "hints", e)
            table = {}
        _hints = (path, table)
        return table


# --- the installed KB ---------------------------------------------------------------
_installed = (None, None)       # (the file, its index)


def installed() -> MenuIndex:
    """The index of the installed KB, read at the first call (1.5 to 3 s) and kept. Without a
    KB it is empty, and the next call looks again."""
    global _installed
    from paths import KB_OPERATORS  # lazy: repo-root module
    with _lock:
        path, index = _installed
        if path == KB_OPERATORS:
            return index
        try:
            with open(KB_OPERATORS, encoding="utf-8") as f:
                index = MenuIndex(json.load(f))
        except FileNotFoundError:
            return MenuIndex({})
        except Exception as e:  # noqa: BLE001 - a broken KB file is the KB check's to report
            logger.error("KB/operators.json cannot be read (%s); menu values are not checked", e)
            index = MenuIndex({})
        _installed = (KB_OPERATORS, index)
        return index
