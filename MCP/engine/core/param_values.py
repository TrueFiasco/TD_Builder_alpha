"""How one parameter value of a design is read.

The two steps the builder applies to a value before it writes the parameter, moved here
as they are from ``toe_builder_bridge.py`` (ticket 104) so that a check of a design reads
a value with the code the build writes it with:

  ``value_and_expr(owner, name, value)``
      one value of a design -> (value, expression or None, may be promoted)
  ``is_expression(text, *names)``
      whether a plain text is written as an expression

Nothing else is here, and nothing is read: no KB, no file.
"""
from __future__ import annotations

import re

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
    td_convert gives it ({"value": ..., "mode": "constant"|"expression"}). Any other
    object would land in the file as its own Python text, so it fails the build."""
    if not isinstance(v, dict):
        return v, None, True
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
