"""The Python classes the KB records, as get_operator_info answers them (ticket 224).

The `classes` list of KB/operators.json holds 592 pages of TouchDesigner's Python help
(Matrix, Par, OP, timerCHOP ...): a description and members, each with its signature, type
and one sentence. No record is the whole class: none has a read-only member (`Channel.owner`,
`OP.path`), so every answer made from one carries `not_whole`. This module indexes them by name and tells a class's own members from
those of the classes above it: a record repeats what it inherits (52 of the 65 members of
an average CHOP class), and an answer that lists them all buries the few that matter.

Pure data and lookups: the answers are built by mcp_server.py, which owns the answer
budget. The graph keeps the records in the form `light_records` gives them: 34,143
members are 750 different ones, so each is kept once.

Names: a class answers to its own name in any letter case, with "Class" behind it
('Channel Class', 'Channel_Class'), with its module ('tdu.Matrix', 'td.Par') and to the
name of its page ('flexTOP' for nvidiaflexTOP). 'class:Project' names the class where an
operator or a guide page has the same name.
"""
from __future__ import annotations

import difflib
import html
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

CLASS_PREFIX = "class:"
FAMILIES = ("CHOP", "COMP", "DAT", "MAT", "POP", "SOP", "TOP")
# The classes of the `tdu` module, as the page "TDU Class" lists them.
IN_TDU = ("ArcBall", "Camera", "Color", "Dependency", "FileInfo", "Matrix", "Position",
          "Quaternion", "Timecode", "Vector")
_INHERITS = re.compile(r"\binherits from the (\w+) class\b", re.I)
_SUFFIX = re.compile(r"^(.*\S)[\s_]+class$", re.I)
_MODULE = re.compile(r"^tdu?\.", re.I)

Member = Tuple[str, str, str]                     # (signature, type, sentence)


def _tidy(text) -> str:
    """Help text without the spaces its links left before a point or a comma."""
    text = html.unescape(str(text or "")).replace("\xa0", " ")
    return re.sub(r" +([.,;:])(?=\s|$)", r"\1", text).strip()


def light_records(records) -> List[tuple]:
    """(name, page file, description, members) of each class record, an equal member
    object shared by every class that holds it. The records' `methods` say nothing their
    `members` do not (all 20,190 are among them), so they are left out."""
    kept: Dict[Member, Member] = {}               # the record's words -> the member
    out = []
    for r in records or []:
        if not isinstance(r, dict) or not r.get("name"):
            continue
        members = []
        for m in r.get("members") or []:
            if isinstance(m, dict) and m.get("name"):
                raw = (m["name"], m.get("return_type"), m.get("description"))
                if raw not in kept:
                    kept[raw] = (_tidy(raw[0]), str(raw[1] or ""), _tidy(raw[2]))
                members.append(kept[raw])
        out.append((str(r["name"]), str(r.get("file") or ""),
                    _tidy(r.get("description")), tuple(members)))
    return out


def _norm(name) -> str:
    return re.sub(r"[^0-9a-z]", "", str(name or "").casefold())


@lru_cache(maxsize=None)
def _word(signature: str) -> str:
    """'numPoints' of 'numPoints(delayed=False)': what tells two members apart. A class
    writes some of what it inherits another way ('unstore(*keys)', 'unstore(keys1, ..)')."""
    return re.split(r"[(\s]", signature, maxsplit=1)[0] or signature


@dataclass(frozen=True)
class PyClass:
    name: str
    file: str
    description: str
    members: Tuple[Member, ...]


class PythonClasses:
    """Every class by name. ``records``: what light_records gives."""

    def __init__(self, records):
        self._by: Dict[str, PyClass] = {}
        aliases = []
        for r in records or []:
            c = PyClass(*r)
            self._by.setdefault(_norm(c.name), c)
            aliases.append((_norm(re.sub(r"_Class\.html?$", "", c.file, flags=re.I)), c))
        for key, c in aliases:
            if key:
                self._by.setdefault(key, c)
        self._common = self._what_children_share()

    def _what_children_share(self) -> Dict[str, Dict[str, Member]]:
        """{class: the members most of the classes right under it hold, word for word}: they
        belong to it also where its own record leaves them out (`ops` is on the page of
        every TOP and not on that of the TOP class). A member each of them has in its own
        way is theirs (`save` of CHOP, TOP and DAT)."""
        children: Dict[str, List[PyClass]] = {}
        for c in dict.fromkeys(self._by.values()):
            p = self._parent_name(c)
            if p:
                children.setdefault(_norm(p), []).append(c)
        out = {}
        for p, cs in children.items():
            if len(cs) < 3:
                continue
            count = Counter(m for c in cs for m in set(c.members))
            out[p] = {_word(m[0]): m for m, n in count.items() if n * 2 > len(cs)}
        return out

    @staticmethod
    def _parent_name(c: PyClass) -> Optional[str]:
        m = _INHERITS.search(c.description)
        if m:
            return m.group(1)
        return "OP" if c.name in FAMILIES else None

    # --- lookups ---------------------------------------------------------------
    @staticmethod
    def strip_prefix(name: str) -> Tuple[str, bool]:
        """('Project', True) for 'class:Project'; (name, False) without the prefix."""
        s = (name or "").strip()
        if s[:len(CLASS_PREFIX)].casefold() == CLASS_PREFIX:
            return s[len(CLASS_PREFIX):].strip(), True
        return s, False

    @staticmethod
    def bare(name: str) -> str:
        """'Channel' of 'Channel Class', 'Matrix' of 'tdu.Matrix'."""
        s = _MODULE.sub("", (name or "").strip())
        m = _SUFFIX.match(s)
        return m.group(1) if m else s

    @classmethod
    def says_class(cls, name: str) -> bool:
        return cls.bare(name) != (name or "").strip()

    def resolve(self, name: str) -> Optional[PyClass]:
        return self._by.get(_norm(self.bare(name)))

    def of_operator(self, info: dict) -> Optional[PyClass]:
        """The class of an operator, from the answer of the graph's get_operator_info."""
        for name in (info.get("op_type"), info.get("type"), info.get("name")):
            c = self.resolve(name) if name else None
            if c:
                return c
        return None

    def suggest(self, name: str, n: int = 3) -> List[str]:
        near = difflib.get_close_matches(_norm(self.bare(name)), list(self._by), n=n, cutoff=0.8)
        return list(dict.fromkeys(self._by[k].name for k in near))

    def family_class(self, name: str) -> Optional[PyClass]:
        """The class every operator of the family has that ends ``name``."""
        s = _norm(self.bare(name))
        return next((self._by.get(f.lower()) for f in FAMILIES
                     if s.endswith(f.lower()) and s != f.lower()), None)

    # --- what a class adds, and what it has from the classes above it ------------
    def bases(self, c: PyClass) -> List[PyClass]:
        """The classes above ``c`` the KB holds, nearest first."""
        out: List[PyClass] = []
        while True:
            name = self._parent_name(c)
            c = self._by.get(_norm(name)) if name else None
            if c is None or c in out:
                return out
            out.append(c)

    def _above(self, c: PyClass) -> Dict[str, Tuple[Member, str]]:
        """{member: (its entry, the class it comes from)} of everything above ``c``."""
        out: Dict[str, Tuple[Member, str]] = {}
        # From the top down: `nodeX` stands on the page of CHOP too, and is OP's.
        for p in reversed(self.bases(c)):
            for word, m in {**self._common.get(_norm(p.name), {}),
                            **{_word(m[0]): m for m in p.members}}.items():
                out.setdefault(word, (m, p.name))
        return out

    def adds(self, c: PyClass) -> List[Member]:
        """The members ``c`` has beyond those of the classes above it."""
        above = self._above(c)
        common = self._common.get(_norm(c.name), {})
        own = [m for m in c.members if _word(m[0]) not in above]
        have = {_word(m[0]) for m in c.members}
        return own + [m for w, m in common.items() if w not in have and w not in above]

    def every(self, c: PyClass) -> List[Tuple[Member, Optional[str]]]:
        """(member, the class it comes from or None for ``c`` itself), its own first."""
        own = [(m, None) for m in self.adds(c)]
        spelled = {_word(m[0]): m for m in c.members}
        return own + [(spelled.get(w, m), p) for w, (m, p) in self._above(c).items()]


def not_whole(name: str) -> str:
    """What an answer made from a record says about itself, and where the class itself is."""
    calls = f"get_td_class_details(class_name={name!r})"
    if name in IN_TDU:                 # that tool looks in the `td` module only
        calls += f" or get_td_module_help(target='tdu.{name}', mode='full')"
    return ("Not the whole class: the knowledge base's record leaves out its read-only members "
            "(owner, path and width are such names). With TouchDesigner open, "
            f"{calls} reads the class itself.")


def call(name: str, **args) -> str:
    """The exact get_operator_info call for this class (Python-literal arguments)."""
    extra = "".join(f", {k}={v}" for k, v in args.items())
    return f"get_operator_info(operator_name={CLASS_PREFIX + name!r}{extra})"
