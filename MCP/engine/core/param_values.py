"""How one parameter value of a design is read.

The two steps the builder applies to a value before it writes the parameter are here
(ticket 104) so that a check of a design reads a value with the code the build writes it
with:

  ``value_and_expr(owner, name, value)``
      one value of a design -> (value, expression or None, may be promoted)
  ``on_or_off(value)``
      how a value that says on or off is written on a switch, None for one that says
      neither (ticket 275)
  ``is_expression(text, *names)``
      whether a plain text is written as an expression
  ``is_extension(*names)``
      whether the parameter holds a component's extension, whose text is never one
      (ticket 246)

And the one definition of ``{"raw": X}``, a value the design asks to have written as it is
(ticket 105): one text or one number, alone in its object. No map, no repair and no
judgement touches it; the name of the parameter is resolved like any other.

  ``plain(value)``                    the value a reader should read: X for the raw form
  ``is_raw(value)``                   whether it is the raw form
  ``raw_problem(owner, name, value)`` the sentence for a form that is not well made

And when a source parameter counts as left out (ticket 174):

  ``is_empty(value)``                 a value with nothing in it; ``{"raw": ""}`` is none

Nothing else is here, and nothing is read: no KB, no file.
"""
from __future__ import annotations

import re
from typing import Any, Optional

RAW = "raw"


def is_raw(value) -> bool:
    """``{"raw": X}`` with X one text or one number."""
    return (isinstance(value, dict) and set(value) == {RAW}
            and isinstance(value[RAW], (str, int, float)) and not isinstance(value[RAW], bool))


def plain(value) -> Any:
    """X for ``{"raw": X}``; any other value as it is. For a reader that asks what a
    parameter's value says (a connector's place, the DAT a link names)."""
    return value[RAW] if is_raw(value) else value


def is_empty(value) -> bool:
    """Whether a source parameter with this value (``design.value_of``) is left to the build
    to set: not given, or given with nothing in it. ``{"raw": ""}`` asks for the empty value,
    so it is none."""
    if isinstance(value, dict):     # {"value": "", "mode": "constant"}, as td_convert has it
        return ("value" in value and value["value"] is not None and not value.get("expr")
                and not value.get("expression") and is_empty(value["value"]))
    return value is None or (isinstance(value, str) and not value.strip())


_ON_OR_OFF = {"on": "on", "true": "on", "yes": "on", "off": "off", "false": "off", "no": "off"}


def on_or_off(value) -> Any:
    """How a value that says on or off is written on a switch: true and false, and the words
    for them in any letter case, as ``on`` and ``off``; 0 and 1 as they are given, in a text
    too. None for a value that says neither. TouchDesigner 2025.33550 leaves a switch as on a
    new operator when a file gives it a word it does not know, "yes" and "no" too."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, str) and value.strip().lower() in _ON_OR_OFF:
        return _ON_OR_OFF[value.strip().lower()]
    return value if number(value) in (0, 1) else None


def number(value) -> Optional[float]:
    """The number ``value`` is or is the text of, else None."""
    try:
        return float(value) if isinstance(value, (int, float, str)) else None
    except (ValueError, OverflowError):
        return None


def raw_problem(owner, pname, value) -> Optional[str]:
    """What is wrong with a value that uses ``raw`` in another way than ``{"raw": X}``, as
    the sentence td_validate and the build refuse the design with; None for a well-made
    form and for every value that does not use it."""
    if not isinstance(value, dict) or is_raw(value):
        return None
    inside = value.get("value")
    if RAW not in value and not (isinstance(inside, dict) and RAW in inside):
        return None
    inner = value.get(RAW)
    more = (' For a toggle write true or false itself, or {"raw": "on"}.'
            if isinstance(inner, bool) else
            " For a list, write each component as its own value."
            if isinstance(inner, (list, tuple)) else "")
    return (f"'{owner}': parameter '{pname}' is {str(value)[:80]}. {{\"raw\": ...}} stands alone "
            f"and holds one text or one number, which is written as it is: "
            f"{{\"raw\": \"word\"}} or {{\"raw\": 3}}.{more}")


# Auto-promotion of plain-string params to mode-49 expressions. The old check was a
# loose substring list ('ext.', 'me.', 'op(', ...) that corrupted constant file paths:
# 'C:/components/text.tox' contains 'ext.', 'Tools/theme.tox' contains 'me.' -- both
# were silently emitted as Python expressions and the external tox never loaded. The
# lookbehind excludes identifier, filename and path characters (the ``\\`` covers
# ``C:\`` paths -- load-bearing, do not simplify away), so a TD global only counts
# when it starts a token: 'me.time.frame' promotes, 'theme.tox' does not.
_EXPR_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\:])"
    r"(?:(?:op|parent|chop)\s*\(|(?:me|parent|mod|ext|iop|ipar|tdu|absTime)\.)"
)

# File-path params are never auto-promoted, even for values that START with a TD
# global token ('ext.assets/x.tox', 'me.tox'). Explicit {"expr": ...} remains the
# escape hatch for expression-driven paths (e.g. app.samplesFolder-relative loads).
NEVER_EXPR_PARAMS = {"externaltox"}

# Nor is a component's extension (ticket 246): `ext0object`, and `extension1` as older files
# name it. It holds Python as its *text*, op('./MyExt').module.MyExt(me), and TouchDesigner
# runs that text itself. As an expression it gives the object, the component comes up without
# its extension, and errors() and warnings() stay empty (read on 2025.33550).
_EXTENSION = re.compile(r"ext\d+object|extension\d+", re.IGNORECASE)


def is_extension(*param_names: str) -> bool:
    """Whether one of these names, as given or as written, is the parameter that holds a
    component's extension."""
    return any(_EXTENSION.fullmatch(str(n)) for n in param_names)


def is_expression(value: str, *param_names: str) -> bool:
    """True when a plain string param value should auto-promote to a mode-49 expression."""
    if any(n.lower() in NEVER_EXPR_PARAMS for n in param_names) or is_extension(*param_names):
        return False
    return bool(_EXPR_TOKEN_RE.search(value))


def no_value(owner, pname, given) -> str:
    """The sentence for a parameter that gives no value: an object nothing reads, or
    ``null``, which says the same as ``{"value": null}``."""
    return (f"'{owner}': parameter '{pname}' is {given}. Write the value itself, "
            f"or {{\"expr\": \"absTime.seconds\"}} for an expression; give each "
            f"component of a vector its own parameter or write a list.")


def value_and_expr(owner, pname, v) -> tuple:
    """One parameter value of a design -> (value, expression or None, may be promoted).
    A value is written plainly, as {"expr": ...} / {"expression": ...}, or the way
    td_convert gives it ({"value": ..., "mode": "constant"|"expression"}). {"raw": X} is X,
    never an expression. Any other object would land in the file as its own Python text,
    and ``null`` as the word None (ticket 207), so it fails the build."""
    if v is None:
        raise ValueError(no_value(owner, pname, "null"))
    if not isinstance(v, dict):
        return v, None, True
    if is_raw(v):
        return v[RAW], None, False
    problem = raw_problem(owner, pname, v)
    if problem:
        raise ValueError(problem)
    mode, value = str(v.get("mode") or "").lower(), v.get("value")
    expr = v.get("expr") or v.get("expression")
    if not expr and mode in ("expression", "expr") and isinstance(value, str):
        expr, value = value, 0
    if expr:
        return (0 if value is None else value), expr, False
    if value is None or isinstance(value, dict):
        raise ValueError(no_value(owner, pname, str(v)[:80]))
    return value, None, mode != "constant"
