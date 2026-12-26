"""What the texts of a design may reach by a name (ticket 337).

A build leaves out a DAT that the design has nothing to do with. A script or a parameter has to
do with one in more ways than by its name: a pattern (``g1_comp*``), a name put together
(``f'{n}_compute'``, ``base = 'g1_'`` with the rest added later), the parameter that names it
(``par.computedat``), or no name at all (``.docked``, ``.children``). ``Words`` reads every text of
a design once and answers for a name and for a parameter. It says yes when in doubt: a DAT too
many does no harm, one that a script looks for and does not find stops the script. The time it
takes grows with the length of the texts, not with its square: a Text DAT can hold megabytes.

It reads the design alone: not the file a DAT is linked to, nor a loaded component.
"""
from __future__ import annotations

import re
from fnmatch import fnmatchcase

_WORD = re.compile(r"\w+")
# what opens and closes a text in quotes; an escaped character is neither
_MARK = re.compile(r"""\\.|['"\n]""")
_JOINS = re.compile(r"\s*(\.join\b|\+)")      # what puts more behind it
# what a script fills in: {n}, {}, %s, %(n)s, %02d
_HOLE = re.compile(r"\{[^{}\n]*\}|%(?:\(\w+\))?[-+#0-9.]*[a-z]")
_BRACKETS = re.compile(r"\[[^\[\]]*\]")
_PATTERN = re.compile(r"[\w*?]+")
# ``op.par.mode``, ``op.par['mode']``, ``op.pars('mode')``, ``getattr(op.par, 'mode')``, and the
# name of a channel or a row that sets it: ``g1:mode``
_PAR = re.compile(r"\bpars?\W{1,6}(\w+)|:(\w+)")
# the parameters under another name: ``p = op('g1').par``
_ALIAS = re.compile(r"\.par\b(?!\s*[.\[])")
# all of them: ``.pars()``, ``.pars('*')``, ``.pars(wanted)``
_ANY_PAR = re.compile(r"\.pars\((?!\s*[fFrRuU]*['\"][^'\"\n]*\w)")
# a DAT without its name: the docked list from either side, all that a component holds
_ANY_DAT = re.compile(r"""\.dock(ed)?\b|(['"])dock(ed)?\2|\.\w*[cC]hildren\b"""
                      r"""|\bops\(\s*(?:[^\s'")]|['"](?:[^'"\n]*/)?\*['"])""")


def _quoted(text: str):
    """(start, end) of each text in quotes, on one line, the quotes with it. A quote that
    nothing closes (the apostrophe of a comment) hides none of the other kind behind it."""
    at, opened = 0, None
    while True:
        mark = _MARK.search(text, at)
        if mark is None or mark.group() == "\n":
            if opened is None and mark is None:
                return
            at = mark.end() if opened is None else opened + 1
            opened = None
            continue
        at = mark.end()
        if len(mark.group()) > 1:
            continue
        if opened is None:
            opened = mark.start()
        elif text[opened] == mark.group():
            yield opened, at
            opened = None


def _added_to(text: str, start: int) -> bool:
    """A ``+`` stands before the quote at ``start`` (and the ``f`` or ``r`` of the quote)."""
    while start and text[start - 1] in "bBfFrRuU":
        start -= 1
    while start and text[start - 1].isspace():
        start -= 1
    return start > 0 and text[start - 1] == "+"


class Words:
    """The texts of ``network``, a design as it is read (``design.read``)."""

    def __init__(self, network):
        self.words, self.said, self.pars = set(), set(), set()
        self.quoted, self.patterns = set(), set()
        self.alias = self.any_par = self.any_dat = False
        left = [(network, False)]
        while left:
            part, is_key = left.pop()
            if isinstance(part, dict):
                left += [(key, True) for key in part]
                left += [(value, False) for value in part.values()]
            elif isinstance(part, (list, tuple)):
                left += [(item, False) for item in part]
            elif isinstance(part, str):
                self.words.update(_WORD.findall(part))
                if not is_key:
                    self._read(part)

    def _read(self, text: str) -> None:
        self.said.update(_WORD.findall(text))
        self.pars.update(name for pair in _PAR.findall(text) for name in pair if name)
        self.alias = self.alias or bool(_ALIAS.search(text))
        self.any_par = self.any_par or bool(_ANY_PAR.search(text))
        self.any_dat = self.any_dat or bool(_ANY_DAT.search(text))
        if "\n" not in text:
            self._patterns(text)
        for start, end in _quoted(text):
            inner = _HOLE.sub("*", text[start + 1:end - 1])
            more = _JOINS.match(text, end)
            joins = more is not None and more.group(1) != "+"
            # a name that starts or ends with "_" is half of one: the rest may come later
            self._patterns(("*" if joins or inner[:1] == "_" or _added_to(text, start) else "")
                           + inner + ("*" if more or inner[-1:] == "_" else ""))
            self.quoted.add(inner)

    def _patterns(self, text: str) -> None:
        """The patterns in ``text``: each word with a ``*``, a ``?`` or a range in it. One that
        fits every name, a lone ``*``, is no word about any of them."""
        for word in _BRACKETS.sub("*", text).split():
            word = word.rsplit("/", 1)[-1].lstrip("^")
            if ("*" in word or "?" in word) and word.strip("*?") and _PATTERN.fullmatch(word):
                self.patterns.add(word)

    def name(self, name: str, suffix: str) -> bool:
        """The design names the helper DAT ``name``, which ends with ``suffix``, or may put
        that name together."""
        ends = (name[at:] for at in range(len(name) - len(suffix) + 1))
        return any(end in self.words for end in ends) \
            or suffix.lstrip("_") in self.quoted or self.any_dat \
            or any(fnmatchcase(name, pattern) for pattern in self.patterns)

    def parameter(self, code: str) -> bool:
        """The design reads or sets the parameter ``code`` in a script, an expression or an
        export, on whatever operator. ``mode`` alone is a word like any other, so it counts
        only beside ``par``, or where a script gives ``.par`` another name. A pattern counts in
        a design whose scripts speak of parameters: ``.pars('*dat')``."""
        return self.any_par or code in self.pars \
            or code in self.said and (code != "mode" or self.alias) \
            or not self.said.isdisjoint(("par", "pars")) \
            and any(fnmatchcase(code, pattern) for pattern in self.patterns)
