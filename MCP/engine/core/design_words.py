"""What the texts of a design may reach by a name (ticket 337).

A build leaves out a DAT that the design has nothing to do with. A script or a parameter has to
do with one in more ways than by its name: a pattern (``g1_comp*``), a name put together
(``f'{n}_compute'``, ``n + '_compute'``), the parameter that names it (``par.computedat``) or the
operator's list of docked DATs. ``Words`` reads every text of a design once and answers for a
name and for a parameter. It says yes when in doubt: a DAT too many does no harm, one that a
script looks for and does not find stops the script.

It reads the design alone: not the file a DAT is linked to, nor a loaded component.
"""
from __future__ import annotations

import re
from fnmatch import fnmatchcase

_WORD = re.compile(r"\w+")
# a text in quotes, on one line
_QUOTED = re.compile(r"""(['"])((?:\\.|(?!\1)[^\\\n])+)\1""")
# what a script fills in: {n}, {}, %s, %(n)s, %02d
_HOLE = re.compile(r"\{[^{}\n]*\}|%(?:\(\w+\))?[-+#0-9.]*[a-z]")
_BRACKETS = re.compile(r"\[[^\[\]]*\]")
_PATTERN = re.compile(r"[\w*?]*\w[\w*?]*")
# ``op.par.mode``, ``op.par['mode']``, ``op.pars('mode')``, ``getattr(op.par, 'mode')``, and the
# name of a channel or a row that sets it: ``g1:mode``
_PAR = re.compile(r"\bpars?\W{1,6}(\w+)|:(\w+)")
_DOCKED = re.compile(r"\.docked\b")


class Words:
    """The texts of ``network``, a design as it is read (``design.read``)."""

    def __init__(self, network):
        self.words, self.said, self.pars = set(), set(), set()
        self.quoted, self.patterns, self.docked = set(), set(), False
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
        self.docked = self.docked or bool(_DOCKED.search(text))
        if "\n" not in text:
            self._patterns(text)
        for found in _QUOTED.finditer(text):
            inner = _HOLE.sub("*", found.group(2))
            before = text[:found.start()].rstrip("bBfFrRuU").rstrip()
            after = text[found.end():].lstrip()
            joins = after.startswith(".join")
            inner = ("*" if joins or before.endswith("+") else "") + inner \
                + ("*" if joins or after.startswith("+") else "")
            self.quoted.add(inner)
            self._patterns(inner)

    def _patterns(self, text: str) -> None:
        """The patterns in ``text``: each word with a ``*``, a ``?`` or a range in it. One that
        fits every name, a lone ``*``, is no word about any of them."""
        for word in _BRACKETS.sub("*", text).split():
            word = word.rsplit("/", 1)[-1].lstrip("^")
            if ("*" in word or "?" in word) and _PATTERN.fullmatch(word):
                self.patterns.add(word)

    def name(self, name: str, suffix: str) -> bool:
        """The design names the helper DAT ``name``, which ends with ``suffix``, or may put
        that name together."""
        ends = (name[at:] for at in range(len(name) - len(suffix) + 1))
        return any(end in self.words for end in ends) \
            or suffix.lstrip("_") in self.quoted or self.docked \
            or any(fnmatchcase(name, pattern) for pattern in self.patterns)

    def parameter(self, code: str) -> bool:
        """The design reads or sets the parameter ``code`` in a script, an expression or an
        export, on whatever operator. ``mode`` alone is a word like any other, so it counts
        only beside ``par``."""
        return code in self.pars or code != "mode" and code in self.said
