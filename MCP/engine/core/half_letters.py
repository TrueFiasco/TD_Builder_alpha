"""Half a letter: a text no file can hold (ticket 260).

JSON writes a letter outside the first 65,536, such as an emoji, as two halves
(``\\ud83d\\ude42``). A text cut between them keeps one, and Python's reader of JSON hands it on
without a word. Every file of a build is UTF-8, which has no form for one: td_validate called
such a design valid, and the build stopped with part of its files written and Python's own
error, "'utf-8' codec can't encode character".

``problem(parts)``  one sentence that names the texts with half a letter among all a build of
                    the design writes, for ``design_parts.settle``, which both tools ask.
                    What no build writes may hold one: a remark, a key nobody reads, the
                    parameters of a palette component, custom parameters off a COMP. A
                    name of an operator has its own rule (core/op_names.py).
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator, List, Optional, Tuple

from . import custom_pars as _custom_pars
from . import design_parts as _parts
from . import glsl_uniforms as _uniforms
from . import operator_flags as _flags
from . import param_names as _names
from . import param_values as _values

_HALF = re.compile("[\ud800-\udfff]")
_MOST = 8               # places one sentence names


def _texts(value) -> Iterator[str]:
    """Every text in ``value``, at any depth, the keys of its objects too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, one in value.items():
            yield from _texts(key)
            yield from _texts(one)
    elif isinstance(value, (list, tuple)):
        for one in value:
            yield from _texts(one)


def _cut(value) -> Optional[str]:
    """The first text in ``value`` with half a letter in it."""
    return next((t for t in _texts(value) if not t.isascii() and _HALF.search(t)), None)


def _shown(text: str, beside: int = 20) -> str:
    """The half and the letters beside it as JSON writes them, the half by its number."""
    at = _HALF.search(text).start()
    start, end = max(0, at - beside), at + 1 + beside
    near = json.dumps(text[start:end], ensure_ascii=False)
    near = _HALF.sub(lambda half: f"\\u{ord(half.group()):04x}", near)
    return ("..." if start else "") + near + ("..." if end < len(text) else "")


def _external(node) -> bool:
    """Is the file in its "external_tox" written? An entry of ``containers`` has none."""
    return node.is_external and node.kind != "container"


def _parameters(node, linked: bool) -> Iterator[Tuple[str, Any]]:
    """The parameters of ``node`` a build writes, with every text of each value."""
    params = dict(node.params_or_none() or {})
    token = _parts.written_token(node)
    if _external(node):                 # the line of its file comes after it and wins
        params = {n: v for n, v in params.items() if str(n).lower() != "externaltox"}
    if token.startswith("DAT:"):        # the file it has its text from is read, not written
        file = _names.text_file(params, node.raw.get("file"), token)
        _names.take_file_link(params, node.raw.get("file"), token)
        if linked:
            yield "\"file\"", file
    for name, given in params.items():
        yield "the name of a parameter", name
        for one in given if isinstance(given, (list, tuple)) else [given]:
            try:
                value, expr, _promote = _values.value_and_expr(node.name, name, one)
            except ValueError:          # a value no build writes: _value_problems names it
                continue
            yield f"parameter '{name}'", (value, expr)


def _written(node, texts, linked: bool) -> Iterator[Tuple[str, Any]]:
    """(what the design calls it, what it gives) of all a build writes from ``node`` that
    may be any text."""
    raw = node.raw
    if node.is_palette and not getattr(node, "parent_form", False):
        return                          # loaded as it was saved
    yield from _parameters(node, linked)
    if _parts.written_token(node).startswith("COMP:"):          # no other operator has them
        pars, pages, _problems = _custom_pars.check_custom_pars(raw, node.name)
        for par in pars:
            yield f"custom parameter '{par['name']}'", par
        used = {par["page"] for par in pars}
        yield "a page of custom parameters", [page for page in pages if page not in used]
    if _uniforms.uniform_host(node.token):
        for uniform in _uniforms.check_uniforms(raw.get("uniforms"), node.name)[0]:
            yield f"uniform '{uniform['name']}'", uniform
    for text in texts:
        yield f"\"{text.field}\"", text.value
    if _external(node):
        yield "\"external_tox\"", raw.get("external_tox") or raw.get("externaltox")


def problem(parts) -> Optional[str]:
    """The sentence for ``parts`` (``design_parts.settle``), or None."""
    tree = parts.design
    if _cut(tree.network) is None:
        return None
    linked = not _flags.is_on(tree.network.get("standalone", True))
    texts = {}
    for text in parts.texts:
        texts.setdefault(id(text.node), []).append(text)
    found: List[str] = []
    for node in tree.in_design_order():
        said = {}
        for what, value in _written(node, texts.get(id(node), ()), linked):
            text = _cut(value)
            if text is not None:
                said.setdefault(what, f"'{node.rel_path}': {what} {_shown(text)}")
        found += said.values()
    if not found:
        return None
    more = f" and {len(found) - _MOST} more" if len(found) > _MOST else ""
    return (f"Half a letter (a lone surrogate) stands in {'; '.join(found[:_MOST])}{more}. No "
            f"file can hold one: JSON writes an emoji as two halves, \"\\ud83d\\ude42\", and a "
            f"text cut between them keeps one. Give the whole letter, or take the half out.")
