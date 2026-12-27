"""How a text stands in a .parm, .cparm or .n file, both ways: the one place that writes a
field and the one that reads it (ticket 260).

Read from files TouchDesigner itself saved: a component made for it in 2025.33550
(tests/engine/test_a_text_keeps_every_letter.py holds its lines), 1,694 parameter files of
its palette and 1,837 of single operators. ``written`` gives back each of their fields.

- A double quote and a backslash have a backslash before them, wherever they stand.
- A field that is empty or holds white space stands in double quotes; a line break in it is
  a line break. A single quote is a letter like any other: every field of those files that
  begins with one is code ('left').
- A text without white space that begins with a double quote is the one form in which
  ``written`` differs: it puts quotes around it, TouchDesigner saves \\"Hello\\" bare. (So it
  does with a non-breaking blank.) TouchDesigner reads the form with quotes as the text it
  stands for, read in 2025.33550 with 130 other texts from a file of this builder, and
  ``read`` takes both.
- A field with a letter outside ASCII has the mark before it, before its opening quote too.
  Without the mark TouchDesigner takes each of its bytes for a letter of the computer's own
  code page: "10 °C" came out garbled. Saved files have it since 2022 at the latest.

A backslash before any other letter stands for itself. TouchDesigner does not write one, but
it reads the files built before this rule that way, and so does this module.

Standard library only: the answers of the knowledge base load it by its file path.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

MARK = "\ufeff"

_ESCAPED = re.compile(r'\\(["\\])')
# A field in quotes, from where a field can begin to where one can end. A quote that never
# closes, or closes in the middle of a word ("a"+str(b), from an older build), is a letter.
_IN_QUOTES = r'(?<![^ \t\r\n])\ufeff?"[^"\\]*(?:\\.[^"\\]*)*"(?=[ \t\r\n]|\Z)'
_QUOTED = re.compile(_IN_QUOTES, re.S)
_FIELD = re.compile(rf"({_IN_QUOTES})|[^ \t\r\n]+", re.S)
_FIELD_OR_LINE_END = re.compile(rf"{_IN_QUOTES}|\n", re.S)


def _escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def written(text) -> str:
    """The field a file has for a text."""
    s = str(text)
    field = _escaped(s)
    if not s or s[0] == '"' or any(c.isspace() for c in s):
        field = f'"{field}"'
    return field if s.isascii() else MARK + field


def read(field: str) -> str:
    """The text of one field as a file has it."""
    s = str(field).removeprefix(MARK)
    if s[:1] == '"' and _QUOTED.fullmatch(s):
        s = s[1:-1]
    return _ESCAPED.sub(r"\1", s) if "\\" in s else s


def stands_for(value: str) -> Optional[str]:
    """The text ``value`` would be if it were a field of a file: 'Play Sound' for
    '"Play Sound"', one backslash for each two. None for a value that does not look like one
    (say "hi", a network path that begins with two backslashes)."""
    text = read(value)
    bare = value.removeprefix(MARK)
    looks_like_one = _QUOTED.fullmatch(value) or (
        bare == _escaped(text) and not any(c.isspace() for c in bare))
    return text if text != value and looks_like_one else None


def fields(line: str) -> List[Tuple[str, bool, int, int]]:
    """The fields of one line, ``[(text, was it in quotes, start, end)]``;
    ``line[start:end]`` is the field as the file has it."""
    return [(read(m.group()), m.group(1) is not None, *m.span())
            for m in _FIELD.finditer(line)]


def lines(text: str) -> List[str]:
    """The lines of a file. A field in quotes goes on over a line end (a title of two
    lines); only a line feed ends a line."""
    out, start = [], 0
    for m in _FIELD_OR_LINE_END.finditer(text):
        if m.group() == "\n":
            out.append(text[start:m.start()])
            start = m.end()
    return out + [text[start:]] if start < len(text) else out
