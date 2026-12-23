"""How one parameter value of a design is read.

The two steps the builder applies to a value before it writes the parameter are here
(ticket 104) so that a check of a design reads a value with the code the build writes it
with:

  ``value_and_expr(owner, name, value)``
      one value of a design -> (value, expression or None, may be promoted)
  ``is_expression(text, *names)``
      whether a plain text is written as an expression

And the one definition of ``{"raw": X}``, a value the design asks to have written as it is
(ticket 105): one text or one number, alone in its object. No map, no repair and no
judgement touches it; the name of the parameter is resolved like any other.

  ``plain(value)``                    the value a reader should read: X for the raw form
  ``is_raw(value)``                   whether it is the raw form
  ``raw_problem(owner, name, value)`` the sentence for a form that is not well made

And when a parameter that names an operator counts as set (ticket 174):

  ``is_set(params, name)``            an empty value is left out; ``{"raw": ""}`` is not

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


def _is_empty(value) -> bool:
    if isinstance(value, dict):     # {"value": "", "mode": "constant"}, as td_convert has it
        return ("value" in value and value["value"] is not None and not is_raw(value)
                and not value.get("expr") and not value.get("expression")
                and _is_empty(value["value"]))
    return value is None or (isinstance(value, str) and not value.strip())


def is_set(params: dict, name: str) -> bool:
    """Whether ``params`` names something in the parameter ``name``, in any case. A source
    or a link the design leaves empty (``""``) is one the build may set itself, as if the
    design did not give it; ``{"raw": ""}`` asks for the empty value and counts as set."""
    return any(isinstance(k, str) and k.lower() == name.lower() and not _is_empty(v)
               for k, v in params.items())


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


def is_expression(value: str, *param_names: str) -> bool:
    """True when a plain string param value should auto-promote to a mode-49 expression."""
    if any(n.lower() in NEVER_EXPR_PARAMS for n in param_names):
        return False
    return bool(_EXPR_TOKEN_RE.search(value))


def value_and_expr(owner, pname, v) -> tuple:
    """One parameter value of a design -> (value, expression or None, may be promoted).
    A value is written plainly, as {"expr": ...} / {"expression": ...}, or the way
    td_convert gives it ({"value": ..., "mode": "constant"|"expression"}). {"raw": X} is X,
    never an expression. Any other object would land in the file as its own Python text,
    so it fails the build."""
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
        raise ValueError(
            f"'{owner}': parameter '{pname}' is {str(v)[:80]}. Write the value itself, "
            f"or {{\"expr\": \"absTime.seconds\"}} for an expression; give each "
            f"component of a vector its own parameter or write a list.")
    return value, None, mode != "constant"
