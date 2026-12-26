"""Operators that turn in one plane: the one angle they have (ticket 291).

A Transform TOP turns a picture, so it has one parameter for its turn, ``rotate``, where a
Geometry COMP has ``rx``, ``ry`` and ``rz``. A Composite TOP's one angle is ``r``. The build
wrote the three names on them too, and TouchDesigner 2025.33550 (read live on 24 December
2026) takes them badly: ``rx`` and ``ry`` on a Transform TOP open a window "Backwards
Compatibility Issue", which stops the live connection when a script loads the file, and on a
Circle, Rectangle and Mirror TOP none of the three sets anything.

  ``code_of(token)``
      the name of the one angle (``rotate``, ``r``), None for an operator that turns in space
      or not at all
  ``turn(token, name, value)``
      where a list for a turn goes: ``[x, y, z]`` gives its z, the turn seen from the front, as
      TouchDesigner itself reads ``rz`` on a Transform TOP. ``core/menu_values.py`` asks it
      for every list it splits
  ``unusable(token, name, value)``
      what is wrong with a list no angle can be read from: both tools refuse the design
  ``axis(token, name)``
      "z" for ``rz``, ``rotatez`` and the other one of ``rotate`` and ``r``, which are the one
      angle, "x" and "y" for the names that have no place. ``core/param_groups.py`` asks it
      for every name it places

So the only line for a turn on such an operator is the one of its angle, whatever the spelling,
and both tools name what was left out in the same words. Which operators they are is read from
the knowledge base; the one whose lines open a window is known without it (``MEASURED``).
"""
from __future__ import annotations

import json
from typing import Any, NamedTuple, Optional

from . import param_names as _names
from . import param_values as _values

# The operator TouchDesigner answers with a window, for a build without a knowledge base.
MEASURED = {"TOP:transform": "rotate"}
# The names of a turn. They are also the codes of the one angle.
LISTS = ("rotate", "r")
# The names a list of three angles, or of the one, is given under.
_ANGLES = (*LISTS, "rz", "rotatez")
_IN_SPACE = ("rx", "ry", "rz")
_AXIS = {**{name: name[-1] for name in _IN_SPACE},
         **{f"rotate{axis}": axis for axis in "xyz"}}


class Turn(NamedTuple):
    """Where a list for a turn goes.

    ``code``    the operator's one angle
    ``value``   the item of the list it gets, as the design gives it; 0 for ``[x, y]``
    ``left``    ((axis, item), ...) of the items with no place that are not 0
    """
    code: str
    value: Any
    left: tuple


def code_of(token: str) -> Optional[str]:
    """The one angle of the operator with build token ``token``, or None. By the knowledge
    base: it lists ``rotate`` or ``r`` as one field, labels it "Rotate", and has none of
    ``rx``, ``ry``, ``rz``."""
    try:
        codes, fields = _names.codes_of(token), _names.fields_of(token)
        labelled = _names.labels_of(token).get("rotate", ())
    except (OSError, ValueError):
        return MEASURED.get(token)
    if any(name in codes for name in _IN_SPACE):
        return None
    return next((code for code in LISTS if fields.get(code) == (code,) and code in labelled),
                MEASURED.get(token))


def axis(token: str, name) -> Optional[str]:
    """The axis ``name`` turns round ("x", "y", "z"), on an operator with one angle. None for
    any other name and operator, and for the angle's own name."""
    lower = str(name).lower()
    found = _AXIS.get(lower) or ("z" if lower in LISTS else None)
    code = code_of(token) if found else None
    return found if code and lower != code else None


def reads(token: str, name) -> bool:
    """Whether this rule knows what to do with parameter ``name`` of the operator."""
    return bool((str(name).lower() in LISTS or str(name).lower() in _AXIS) and code_of(token))


def _nothing(item) -> bool:
    """An angle of 0, however it is written. What is no value is refused elsewhere."""
    try:
        value, expression, _promote = _values.value_and_expr("", "", item)
    except ValueError:
        return True
    try:
        return not expression and float(value) == 0
    except (TypeError, ValueError):
        return False


def turn(token: str, name, value) -> Optional[Turn]:
    """Where the list ``value`` given under ``name`` goes on an operator with one angle: a
    list of one is the angle, one of two or three is x, y and z. None for an operator that
    turns in space, another name, and a list of any other length."""
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 3 \
            or str(name).lower() not in _ANGLES:
        return None
    code = code_of(token)
    if code is None:
        return None
    if len(value) == 1:
        return Turn(code, value[0], ())
    return Turn(code, value[2] if len(value) == 3 else 0,
                tuple(pair for pair in zip("xy", value) if not _nothing(pair[1])))


def unusable(token: str, name, value) -> Optional[str]:
    """What is wrong with the list ``value`` when no angle can be read from it, as the end of a
    sentence: an empty one, one with a list where the angle is, and more than three values. None
    for any other, and for four values under ``rotate`` and ``r``: a list for x, y and z has a
    sentence for its left-over values (``menu_values.left_over``)."""
    code = code_of(token) if str(name).lower() in _ANGLES else None
    if code is None:
        return None
    found = turn(token, name, value)
    if found is None:
        usable = bool(value) and str(name).lower() in LISTS
    else:
        try:
            usable = not isinstance(_values.value_and_expr("", "", found.value)[0], (list, tuple))
        except ValueError:      # no value at all: refused in the words for one
            usable = True
    return None if usable else (f"{token} turns in one plane: write its one angle without the "
                                f"list: {{\"{code}\": 45}}.")


def _shown(item) -> str:
    text = json.dumps(item, ensure_ascii=False, default=str)
    return text if len(text) <= 60 else text[:57] + "..."


def list_sentence(token: str, found: Turn) -> str:
    """The end of the warning for a list that turns round x or y too, behind the operator and
    the parameter."""
    left = " and ".join(f"{_shown(item)} ({at})" for at, item in found.left)
    return (f"is a list for x, y and z, and {token} turns in one plane only: its one angle, "
            f"{found.code}, gets {_shown(found.value)}. Left out: {left}.")


def name_sentence(token: str, named: str, at: str, shown: str) -> str:
    """The end of the warning for a turn round x or y given by its own name, behind the
    operator: ``named`` is the name as the design gives it, in quotes, ``shown`` its value."""
    return (f"{named} turns an operator round {at}, and {token} turns in one plane only, by "
            f"its one angle, {code_of(token)}, so {shown} was left out.")
