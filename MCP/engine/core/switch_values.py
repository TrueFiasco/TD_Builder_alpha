"""A switch is on or off, and a number is a number (ticket 275).

``threshold`` of a Trigger CHOP is a switch, "Release = Trigger Threshold"; the level is
``threshup``. A design's ``"threshold": 0.3`` went into the file as it was, and nobody said a
word. What TouchDesigner 2025.33550 does with such a line (read on 24 December 2026):

  on a switch   a number of 1 and above is on; one below it (0.3, -1) and an empty text are
                off, also where a new operator has it on; a word it does not know leaves the
                switch as on a new operator, and "yes" and "no" are such words
  on a number   ``on`` and ``true`` are 0. By script ``par.gain = True`` gives 1

So the parameter walk both builders and td_validate share (``core/menu_values.py``) asks here:

  ``is_wrong(token, code, value)``   a value no switch has, given for one: left out
  ``written(token, code, value)``    the value as the file gets it: "yes" on a switch is
                                     ``on``, true on a number is 1, any other is as it was
  ``alike(token, code, given, value)``  the parameters of the operator that sound like this
                                     one and take the value
  ``sentence(...)``                  the words of both tools

The type of a parameter is the KB's. A parameter it does not list, or gives another type, is
not judged, and nothing is without a KB. The callers keep an expression, ``{"raw": X}`` and
the parameters a component declares itself (``core/custom_pars.py`` has a rule for those) away.
A text on a number is no matter of this module.
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple

from . import param_groups as _groups
from . import param_names as _names
from . import repeating_blocks as _blocks

SWITCH, NUMBERS, TEXTS = "toggle", ("float", "int"), ("string", "op")
_WORDS = {"on": "on", "true": "on", "yes": "on", "off": "off", "false": "off", "no": "off"}
_MOST = 3                   # labels named as sounding alike

_made: dict = {}            # {token: (its records in the KB, the parameters among them)}


def _parameters(token) -> Dict[str, dict]:
    """{code: its record} of the operator with build token ``token``, without the groups that
    stand for several; {} for one the KB does not list, and without a KB."""
    try:
        records = _names.records_of(token)
    except (OSError, ValueError):
        return {}
    kept = _made.get(token)
    if kept is None or kept[0] is not records:          # not asked before, or another KB
        found: Dict[str, dict] = {}
        for code, record in records:
            if not record.get("tuple_group"):
                found.setdefault(code, record)
        kept = _made[token] = (records, found)
    return kept[1]


def _record(token, code) -> Tuple[dict, str]:
    """(the record of the parameter, the code it stands under): block 0's for one of a later
    block of a sequence (``attr2isarray``)."""
    listed = _parameters(token)
    if code not in listed:
        code = _groups.block_zero(token, code) if listed else None
    return listed.get(code) or {}, code


def _type(token, code) -> Optional[str]:
    return _record(token, code)[0].get("type")


def _label(token, code) -> str:
    return str(_record(token, code)[0].get("display_name") or "")


def _number(value) -> Optional[float]:
    try:
        return float(value) if isinstance(value, (int, float, str)) else None
    except (ValueError, OverflowError):
        return None


def _on_or_off(value):
    """How a value that is on or off is written, or None for one that is neither."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, str) and value.strip().lower() in _WORDS:
        return _WORDS[value.strip().lower()]
    return value if _number(value) in (0, 1) else None


def is_wrong(token, code, value) -> bool:
    """Whether ``code`` is a switch of the operator ``token`` and ``value`` neither on nor
    off."""
    return _on_or_off(value) is None and _type(token, code) == SWITCH


def is_true_on_a_number(token, code, value) -> bool:
    return isinstance(value, bool) and _type(token, code) in NUMBERS


def written(token, code, value):
    """``value`` as the file gets it under ``code``."""
    if is_true_on_a_number(token, code, value):
        return int(value)
    if isinstance(value, str) and value.strip().lower() in _WORDS and _type(token, code) == SWITCH:
        return _on_or_off(value)
    return value


def alike(token, code, given, value) -> Dict[str, List[str]]:
    """{label: the parameters under it}: those of the operator ``token`` that sound like
    ``code``, which the design calls ``given``, and take ``value``. One sounds like it when
    its name or label holds the name or the label of ``code``: ``threshup`` ("Trigger
    Threshold") for ``threshold``. First the ones that are the same word, then in the KB's
    order. {} for a list and an empty text."""
    own, base = _record(token, code)
    wanted = _wanted(value)
    if not wanted:
        return {}
    words = {word for word in (_names._one_word(text) for text in
                               (given, base, own.get("display_name") or "")) if len(word) > 2}
    later = _blocks.block_of(_names.records_of(token), code) if base != code else None
    found = []
    for other, record in _parameters(token).items():
        label = str(record.get("display_name") or "")
        names = (other.lower(), _names._one_word(label))
        if record.get("type") in wanted and any(word in name for word in words for name in names):
            found.append((not words.intersection(names), label,
                          later.rename(other) if later else other))
    out: Dict[str, List[str]] = {}
    for _apart, label, name in sorted(found, key=lambda one: one[0]):
        out.setdefault(label, []).append(name)
    return dict(list(out.items())[:_MOST])


def _wanted(value) -> tuple:
    """The types of the parameters that take ``value``."""
    if isinstance(value, bool):
        return (SWITCH,)
    if _number(value) is not None:
        return NUMBERS
    return TEXTS if isinstance(value, str) and value.strip() else ()


def _and(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def sentence(owner, token, given, code, value) -> str:
    """The warning both tools give for a value ``is_wrong`` or ``is_true_on_a_number``:
    ``owner`` is the operator's place below the root (``c/n1``), ``given`` the name the design
    gives and ``code`` the parameter it is."""
    label = _label(token, code)
    named = (f'"{given}"' + (f" ({code})" if str(given) != str(code) else ""))
    called = f" ({label})" if label else ""
    shown = json.dumps(value, ensure_ascii=False, default=str)
    shown = shown if len(shown) <= 60 else shown[:57] + "..."
    if isinstance(value, bool):
        said = (f"'{owner}': {named}{called} takes a number, and {shown} is none: it is written "
                f"as {int(value)}. Write the number.")
    else:
        said = (f"'{owner}': {named} is a switch{called}, and {shown} is neither on nor off, so "
                f"it was left out. Write true or false.")
    others = alike(token, code, given, value)
    if others:
        meant = {(SWITCH,): "switch", NUMBERS: "number", TEXTS: "text"}[_wanted(value)]
        said += f" If a {meant} was meant, see " + _and(
            _and(names) + (f" ({name})" if name else "") for name, names in others.items()) + "."
    return said
