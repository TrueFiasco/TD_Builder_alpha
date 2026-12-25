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
  ``text_of(owner, name, value)``
      the text a value is written as, and whether that is an expression

And the one definition of ``{"raw": X}``, a value the design asks to have written as it is
(ticket 105): one text or one number, alone in its object. No map, no repair and no
judgement touches it; the name of the parameter is resolved like any other.

  ``plain(value)``                    the value a reader should read: X for the raw form
  ``is_raw(value)``                   whether it is the raw form
  ``raw_problem(owner, name, value)`` the sentence for a form that is not well made

And what a value object says beyond what a build reads (ticket 253):

  ``unread_keys(value)``                         the keys of an object no build reads
  ``object_problem(owner, name, value, block)``  the sentence for such an object

And when a source parameter counts as left out (ticket 174):

  ``is_empty(value)``                 a value with nothing in it; ``{"raw": ""}`` is none

And which plain texts are expressions (ticket 259): one Python reads whole.

  ``text_kind(text, number)``         what a plain text is written as, and whether it is said
  ``without_equals(text)``            an expression without the ``=`` of a spreadsheet
  ``text_sentence(owner, name, ...)`` the sentence both tools say of it

Nothing else is here, and nothing is read: no KB, no file.
"""
from __future__ import annotations

import json
import re
from ast import (AST, BinOp, BoolOp, Compare, Constant, Name, UnaryOp, boolop, cmpop, operator,
                 parse, unaryop, walk)
from typing import Any, Optional

RAW = "raw"
# The keys of a value object a build reads, and the two it keeps from what td_convert
# writes; any other key is read by nobody (ticket 253). A mode is constant or expression.
READ_KEYS = ("value", "expr", "expression", "mode")
KEPT_KEYS = ("language", "td_mode")
MODES = ("", "constant", "expression", "expr")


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


def is_expression(value: str, *param_names: str, number: bool = False) -> bool:
    """True when a plain string param value should auto-promote to a mode-49 expression."""
    if any(n.lower() in NEVER_EXPR_PARAMS for n in param_names) or is_extension(*param_names):
        return False
    return text_kind(value, number) in AS_EXPRESSION


# What a plain text is written as (ticket 259). The words above found an expression anywhere
# in a text, so "Trust me. It works" became Python, and missed one that starts with another
# name or stands behind "/" (1/op('lfo1')['chan1'], math.pi), which stayed a text. Measured:
# of about 77,000 ordinary sentences the words take 650, and Python reads none of them whole;
# of 2,389 expression lines in TouchDesigner's own files that they find Python reads every one.
EXPRESSION = "expression"   # Python reads it whole: written as an expression
EQUALS = "equals"           # "=" before such a one: written without it, and said
TEXT = "text"               # written as the text it is
NOT_PYTHON = "not python"   # one of the words, but no Python: written as the text, and said
NO_NUMBER = "no number"     # on a number, neither one nor an expression: the text, and said
AS_EXPRESSION = (EXPRESSION, EQUALS)
_NO_EXPRESSION = ("Name", "Constant", "Tuple", "List", "Dict", "Set")  # a word, a value

# The names TouchDesigner gives an expression: the members of its td module and the standard
# modules that module imports for expressions (its help page "td Module", read on 2025.33550).
# On a number a text Python reads is an expression when it uses one of them, or when it is
# numbers and operators alone (1/20, 2**8); "a + b", "chf('x')" and "image.jpg" are not.
TD_NAMES = frozenset((
    "me", "absTime", "app", "debug", "ext", "families", "fetchStamp", "iop", "ipar",
    "isMainThread", "licenses", "mod", "monitors", "op", "opex", "ops", "parent", "passive",
    "project", "root", "run", "runs", "sysinfo", "tdu", "ui", "var", "varExists", "varOwner",
    "td", "collections", "enum", "inspect", "math", "re", "sys", "traceback", "warnings"))
_ARITHMETIC = (BinOp, UnaryOp, Compare, BoolOp, operator, unaryop, cmpop, boolop)


def _a_number(node) -> bool:
    return isinstance(node, Constant) and type(node.value) in (int, float)


def _number_expression(read: AST) -> bool:
    """Whether the expression ``read`` is one on a number: it uses a name TouchDesigner gives
    (``TD_NAMES``), or it is numbers and operators alone. A bare word or value is none,
    but a bare number Python reads is (0x10)."""
    if _a_number(read):
        return True
    if type(read).__name__ in _NO_EXPRESSION:
        return False
    nodes = list(walk(read))
    return (any(isinstance(n, Name) and n.id in TD_NAMES for n in nodes)
            or all(isinstance(n, _ARITHMETIC) or _a_number(n) for n in nodes))


def _python(text: str) -> Optional[AST]:
    """The expression Python reads ``text`` as, all of it, or None. Nothing is run."""
    try:
        return parse(text.strip(), mode="eval").body
    except Exception:  # noqa: BLE001 -- no Python, a null byte, too deep: no expression
        return None


def _is_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def text_kind(text: str, number: bool = False) -> str:
    """What a plain text of a design is written as. ``number``: the knowledge base calls the
    parameter a number (float or int), and an expression there may also be one the words
    above do not find (``_number_expression``); without it only they find one."""
    if not text.strip() or (number and _is_number(text)):
        return TEXT
    if text.lstrip().startswith("=") and not text.lstrip().startswith("=="):
        rest = text.lstrip()[1:]
        if text_kind(rest, number) == EXPRESSION:
            return EQUALS
    read = _python(text)
    if _EXPR_TOKEN_RE.search(text):
        return EXPRESSION if read is not None else NOT_PYTHON
    if not number:
        return TEXT
    return EXPRESSION if read is not None and _number_expression(read) else NO_NUMBER


def never_expression(*param_names: str) -> bool:
    """Whether a text under one of these names is never written as an expression
    (externaltox): asked of ``is_expression`` itself, so that every name it passes over
    counts. Nothing is said of such a text."""
    return not is_expression("me.time.frame", *param_names)


def without_equals(text):
    """An expression without the "=" a spreadsheet puts before it, when Python reads the
    rest; any other value as it is."""
    if not isinstance(text, str):
        return text
    given = text.lstrip()
    if given.startswith("=") and not given.startswith("==") and _python(given[1:]) is not None:
        return given[1:].strip()
    return text


def text_sentence(owner, pname, text: str, kind: str) -> Optional[str]:
    """The sentence td_validate and the build say of a text of this kind (``text_kind``), or
    None for one that is written as it reads."""
    shown = whole = json.dumps(text, ensure_ascii=False)
    if len(shown) > 80:             # named shortened, but never written so: see ``whole``
        shown, whole = shown[:76] + '..."', "<the same text>"
    if kind == EQUALS:
        return (f"'{owner}': parameter '{pname}' is {shown}. The '=' in front is no Python: "
                f"it is written as the expression {without_equals(text)} without it.")
    if kind == NOT_PYTHON:
        word = _EXPR_TOKEN_RE.search(text).group(0)
        return (f"'{owner}': parameter '{pname}' is {shown}, which holds {word} as an "
                f"expression does, but Python cannot read it as one: it is written as that "
                f"text. For an expression, correct it; for a text, write "
                f"{{\"value\": {whole}, \"mode\": \"constant\"}}.")
    if kind == NO_NUMBER:
        return (f"'{owner}': parameter '{pname}' takes a number, and {shown} is no number, nor "
                f"an expression of numbers or of a name TouchDesigner gives (me, op, parent, "
                f"absTime, math and the others): it is written as that text. Write a number, "
                f"or an expression as {{\"expr\": ...}}, {{\"expr\": \"absTime.seconds\"}}.")
    return None


def no_value(owner, pname, given) -> str:
    """The sentence for a parameter that gives no value: an object nothing reads, or
    ``null``, which says the same as ``{"value": null}``."""
    return (f"'{owner}': parameter '{pname}' is {given}. Write the value itself, "
            f"or {{\"expr\": \"absTime.seconds\"}} for an expression; give each "
            f"component of a vector its own parameter or write a list.")


def unread_keys(value) -> list:
    """The keys of the value object ``value`` that no build reads, in the order given: []
    for every other value, and for an object that uses ``raw`` (``raw_problem``)."""
    if not isinstance(value, dict) or RAW in value:
        return []
    return [k for k in value if k not in READ_KEYS + KEPT_KEYS]


def _unread_mode(value: dict) -> Optional[str]:
    mode = value.get("mode")
    return None if mode is None or str(mode).lower() in MODES else str(mode)


def _and(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def two_expressions(owner, pname, v) -> Optional[str]:
    """The warning for a value object that holds two expressions that differ, ``expr`` and
    ``expression``, or None. A design gives it in one object, or as its ``"expressions"``
    beside an object that has its own: the build writes the first, ``expr``, and the other
    is in no file (ticket 253). Not refused: designs of the corpus give it, and built."""
    if not isinstance(v, dict) or RAW in v:
        return None
    first, second = v.get("expr"), v.get("expression")
    if not first or not second or first == second:
        return None
    shown = (json.dumps(x, default=str) for x in (first, second))
    return (f"'{owner}': parameter '{pname}' is given two expressions, {next(shown)} and "
            f"{next(shown)}. The build writes the first; the second is in no file. Give one.")


def object_problem(owner, pname, v, block=()) -> Optional[str]:
    """The sentence td_validate and the build refuse a value object with when it says more
    than a build reads, or None (ticket 253): a key no build reads, a mode other than
    constant and expression, an expression that is no text. What it says would be lost
    without a word: a bind, an export, the name of a block.

    ``block``: the fields of the block ``pname`` numbers, as the KB lists them for the
    operator ("const0" -> const0name, const0value), or () where nobody knows them. A block
    given as an object is named with its fields; a name that ends in a digit, given a
    ``name``, is taken for one too. An object that holds nothing a build reads and says
    nothing else keeps the sentence of ``no_value``, which says how to write a vector."""
    if not isinstance(v, dict) or RAW in v:
        return None
    keys, mode = unread_keys(v), _unread_mode(v)
    expr = v.get("expr") or v.get("expression")
    lead = f"'{owner}': parameter '{pname}' is {str(v)[:80]}."
    if keys and (block or (str(pname)[-1:].isdigit() and "name" in keys)):
        where = (f"whose fields are {_and(block[:8])}" if block else
                 "whose fields have names of their own")
        example, homeless = _block_example(pname, v, block)
        none = (f"; no field of it takes {_and([repr(k) for k in homeless])}"
                if homeless else "")
        give = (f"give each field under its own name, {example}." if example else
                "give each field you mean under its own name, with its value.")
        return (f"{lead} '{pname}' is no parameter: it numbers a block, {where}. No build "
                f"splits an object into them{none}: {give}")
    if isinstance(expr, (list, tuple, dict)):
        return (f"'{owner}': parameter '{pname}' has an expression that is no text: "
                f"{str(v)[:80]}. An expression is one line of Python, "
                f"{{\"expr\": \"absTime.seconds\"}}; for a list, give each component its "
                f"own: [{{\"expr\": \"me.digits\"}}, 0, 0].")
    value = v.get("value")
    holds = expr or (value is not None and not isinstance(value, dict))
    if mode is None and (not keys or (not holds and _only_components(keys))):
        return None
    if holds and not _binds(keys, mode):
        return None                       # written, with a warning: object_warning
    said = _unread_said(keys, mode)
    lost = len(keys) + (mode is not None)
    if _binds(keys, mode):
        advice = ("A design can neither bind nor export a parameter: write the value "
                  "itself, or an expression that reads the source, "
                  "{\"expr\": \"op('ctl').par.Speed\"} for a parameter or "
                  "{\"expr\": \"op('lfo1')['chan1']\"} for a channel. In the open "
                  "project update_td_node_parameters binds.")
    else:
        advice = ("A value object holds \"value\", or \"expr\" for an expression, and "
                  "\"mode\" constant or expression: {\"value\": 3} or "
                  "{\"expr\": \"absTime.seconds\"}.")
    return (f"{lead} No build reads {' and '.join(said)}; the file would not hold "
            f"{'it' if lost == 1 else 'them'}. {advice}")


def _binds(keys, mode) -> bool:
    """Whether the keys or the mode no build reads ask for a bind or an export."""
    return any(word in str(x).lower() for x in list(keys) + [mode or ""]
               for word in ("bind", "export"))


def _unread_said(keys, mode) -> list:
    return ([("the key " if len(keys) == 1 else "the keys ")
             + _and([repr(k) for k in keys[:5]] + (["more"] if len(keys) > 5 else []))]
            if keys else []) + ([f"mode {mode!r}"] if mode is not None else [])


def object_warning(owner, pname, v, block=()) -> Optional[str]:
    """The warning td_validate and the build give a value object that holds a value or an
    expression a build reads beside keys, or a mode, that no build reads (``{"value": 3,
    "note": "x"}``), or None (ticket 253). The build writes the value, or the expression, as
    before and leaves the rest out; the sentence says so, and gives the object without
    it. What asks for a bind or an export, a block given as one, and an expression that is
    no text stay refusals (``object_problem``); ``block`` is its argument."""
    if not isinstance(v, dict) or RAW in v:
        return None
    keys, mode = unread_keys(v), _unread_mode(v)
    if not keys and mode is None or _binds(keys, mode):
        return None
    if keys and (block or (str(pname)[-1:].isdigit() and "name" in keys)):
        return None
    expr, value = v.get("expr") or v.get("expression"), v.get("value")
    if isinstance(expr, (list, tuple, dict)):
        return None
    if not (expr or (value is not None and not isinstance(value, dict))):
        return None
    kept = {k: x for k, x in v.items() if k not in keys and not (k == "mode" and mode)}
    form = kept["value"] if list(kept) == ["value"] else kept
    lost = len(keys) + (mode is not None)
    return (f"'{owner}': parameter '{pname}' is {str(v)[:80]}. No build reads "
            f"{' and '.join(_unread_said(keys, mode))}: the build writes the "
            f"{'expression' if expr else 'value'} and leaves {'it' if lost == 1 else 'them'} "
            f"out. Give {json.dumps({str(pname): form}, default=str)}.")


def _fields_of(pname, key, block) -> tuple:
    """The fields of ``block`` that the key ``key`` of a block's object stands for: the one
    named so (``name`` -> ``vec0name``), the components of the one named so (``value`` ->
    ``vec0valuex`` ... ``vec0valuew``), or the one component it names (``x`` ->
    ``vec0valuex``, where only one field ends so)."""
    stem = f"{pname}{key}".lower()
    exact = tuple(f for f in block if f.lower() == stem)
    if exact:
        return exact
    parts = tuple(f for f in block if f.lower().startswith(stem))
    if parts:
        return parts
    ends = tuple(f for f in block if f.lower().startswith(str(pname).lower())
                 and f.lower().endswith(str(key).lower()) and len(f) > len(stem))
    return ends if len(ends) == 1 else ()


# The names of a vector's components: an object of them alone keeps the sentence of
# ``no_value``, which says how to write a vector (ticket 166).
_COMPONENTS = frozenset("xyzwrgbauv")


def _only_components(keys) -> bool:
    return all(str(k).lower() in _COMPONENTS for k in keys)


def _block_example(pname, v: dict, block) -> tuple:
    """-> (each key of a block given as an object under the field it belongs to, as a design
    writes it: ``"const0name": "speed", "const0value": 0.5``; the keys no field takes). A list
    goes over the components, one value each. Without the fields, the name alone."""
    if not block:
        return f'"{pname}name": {json.dumps(v.get("name"), default=str)}', []
    said, homeless = [], []
    for key, one in v.items():
        if key in ("mode", "language", "td_mode"):
            continue
        if key in ("expr", "expression"):
            key, one = "value", {"expr": one}
        fields = _fields_of(pname, key, block)
        if not fields:
            homeless.append(key)
        elif isinstance(one, dict) and not set(one) & set(READ_KEYS) and len(fields) > 1:
            # components by name, {"x": 1}: each under the field that ends so
            for part, x in one.items():
                to = [f for f in fields if f.lower().endswith(str(part).lower())]
                if len(to) == 1:
                    said.append(f'"{to[0]}": {json.dumps(x, default=str)}')
                else:
                    homeless.append(f"{key}.{part}")
        elif isinstance(one, (list, tuple)) and len(fields) > 1:
            said += [f'"{f}": {json.dumps(x, default=str)}' for f, x in zip(fields, one)]
            homeless += [f"{key}[{i}]" for i in range(len(fields), len(one))]
        else:
            said.append(f'"{fields[0]}": {json.dumps(one, default=str)}')
    return ", ".join(said), homeless


def value_and_expr(owner, pname, v, block=()) -> tuple:
    """One parameter value of a design -> (value, expression or None, may be promoted).
    A value is written plainly, as {"expr": ...} / {"expression": ...}, or the way
    td_convert gives it ({"value": ..., "mode": "constant"|"expression"}). {"raw": X} is X,
    never an expression. Any other object would land in the file as its own Python text,
    and ``null`` as the word None (ticket 207), so it fails the build. So does an object
    that says more than that (``object_problem``; ``block`` is its argument)."""
    if v is None:
        raise ValueError(no_value(owner, pname, "null"))
    if not isinstance(v, dict):
        return v, None, True
    if is_raw(v):
        return v[RAW], None, False
    problem = raw_problem(owner, pname, v) or object_problem(owner, pname, v, block)
    if problem:
        raise ValueError(problem)
    mode, value = str(v.get("mode") or "").lower(), v.get("value")
    expr = v.get("expr") or v.get("expression")
    if not expr and mode in ("expression", "expr") and isinstance(value, str):
        expr, value = value, 0
    if expr:
        return (0 if value is None else value), without_equals(expr), False
    if value is None or isinstance(value, dict):
        raise ValueError(no_value(owner, pname, str(v)[:80]))
    return value, None, mode != "constant"


def text_of(owner, pname, value) -> tuple:
    """``(the text one parameter value is written as, is it an expression)``; ``(None,
    False)`` for a number and for a value no build writes (another check names it)."""
    try:
        value, expr, promote = value_and_expr(owner, pname, value)
    except ValueError:
        return None, False
    if expr:
        return str(expr), True
    if not isinstance(value, str):
        return None, False
    return value, promote and is_expression(value, str(pname))
