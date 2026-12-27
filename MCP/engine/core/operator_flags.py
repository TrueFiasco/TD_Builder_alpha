"""Which flags a built operator has on, and a Geometry COMP that draws nothing (ticket 212).

TouchDesigner reads the flags of an operator from its ``.n`` file; one the file does not
name is off (``expose`` alone is on). An operator made in TouchDesigner does not start with
all of them off: a new Geometry COMP has render, display and pickable on. The builder wrote
only the flags a design gives, so a Render TOP that named a built Geometry COMP drew
nothing, without a warning anywhere.

``starting_flags.json`` beside this file holds, per build token (``COMP:geo``), the flags a
new operator has on, read in TouchDesigner. It ships with the engine, so a build needs no
knowledge base for it.

  ``settled(token, flags)``
      the flags one node of a design gets: its starting ones, with the ones the design
      gives in their place. Both builders write this, and the converter reads a design
      with it, so a design that goes through td_convert builds with the same flags. A file
      that was read is not a design: its flags are taken as they stand in it.
  ``tokens(token, flags)``
      the same as the words of the ``.n`` file's flags line.
  ``yes_or_no(value)``
      what one value says: on, off or neither. A clamp of a custom parameter takes the same
      words (core/custom_pars.py)
  ``unreadable(flags)``
      the values that say neither on nor off; both tools refuse them (design_parts).
  ``findings(design)``
      what both tools warn about, as (code, sentence): every Geometry COMP that has nothing
      to draw, the flags given to a component that is loaded from a ``.tox``, and the flags
      no build writes (``unknown``).

A SOP or POP starts with its render flag off, also inside a Geometry COMP. It is not
switched on here: which one of a chain is to be drawn is the design's to say.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import design as _design
from . import wires as _wires

logger = logging.getLogger(__name__)

DATA = Path(__file__).with_name("starting_flags.json")
# The flags a build writes when they are on. TouchDesigner saves them in this order (it
# puts ``lock`` first, which it reads just as well here).
NAMES = ("current", "viewer", "activate", "render", "display", "pickable", "bypass", "lock")
SHOWN = "expose"                       # on unless the file says off
_OFF_WORDS = {"", "0", "off", "false", "no"}
_ON_WORDS = {"1", "on", "true", "yes"}

_starts_on: Optional[Dict[str, tuple]] = None


def starts_on() -> Dict[str, tuple]:
    """{build token: the flags a new operator of that type has on}. A type that has none
    on, or was not read, is not in it."""
    global _starts_on
    if _starts_on is None:
        try:
            _starts_on = {token: tuple(flags) for token, flags in
                          json.loads(DATA.read_text(encoding="utf-8"))["starts_on"].items()}
        except (OSError, ValueError, KeyError, AttributeError) as exc:
            logger.warning("%s not read (%s): an operator gets only the flags its design "
                           "gives", DATA.name, exc)
            _starts_on = {}
    return _starts_on


def starting(token: str) -> Dict[str, bool]:
    """The flags a new operator of that type has on: {name: True}."""
    return dict.fromkeys(starts_on().get(token, ()) + (SHOWN,), True)


def yes_or_no(value) -> Optional[bool]:
    """What a switch of a design says: true or false, 1 or 0, or one of the words for them;
    None for a value that says neither."""
    if isinstance(value, str):
        word = value.strip().lower()
        return True if word in _ON_WORDS else False if word in _OFF_WORDS else None
    if isinstance(value, (bool, int, float)) and value in (0, 1):
        return bool(value)
    return None


def is_on(value) -> bool:
    """A flag's value as the design means it: ``"off"`` is off."""
    return value.strip().lower() not in _OFF_WORDS if isinstance(value, str) else bool(value)


def given(flags) -> Dict[str, bool]:
    """The flags a design gives a node, by their names in lower case. One that is null is
    not given; one spelled in the exact name goes before another spelling of it."""
    out: Dict[str, bool] = {}
    if isinstance(flags, dict):
        for name, value in sorted(flags.items(), key=lambda kv: str(kv[0]) == str(kv[0]).lower()):
            if value is not None:
                out[str(name).lower()] = is_on(value)
    return out


def unreadable(flags) -> List[Tuple[str, object]]:
    """The flags of ``flags`` whose value says neither on nor off, as (name, value). Every
    build refuses them by name (design_parts): ``"banana"`` would be written as on. A name
    the build does not write is not judged."""
    return [(name, value) for name, value in flags.items()
            if str(name).lower() in NAMES + (SHOWN,)
            and value is not None and yes_or_no(value) is None] \
        if isinstance(flags, dict) else []


def settled(token: str, flags) -> Dict[str, bool]:
    """The flags a node of a design gets: {name: on}; one that is not in it is off."""
    return {**starting(token), **given(flags)}


def tokens(token: str, flags) -> List[str]:
    """The words a build writes for them: ``render on``, but ``viewer 1``."""
    on = settled(token, flags)
    return ([f"{name} 1" if name == "viewer" else f"{name} on"
             for name in NAMES if on.get(name)]
            + ([] if on[SHOWN] else [f"{SHOWN} off"]))


# --------------------------------------------------------------------------------------
# A Geometry COMP that draws nothing
# --------------------------------------------------------------------------------------

# Components that draw nothing themselves and hold only what the design lists in them.
# Any other one inside a Geometry COMP may bring something to draw (an FBX COMP, a
# Replicator COMP), so nothing is said about the Geometry COMP then.
_PLAIN = {"COMP:geo", "COMP:base", "COMP:container", "COMP:null", "COMP:blend", "COMP:cam",
          "COMP:light", "COMP:ambient", "COMP:environment"}
_FLAGS_TEXT = '"flags": {"render": true, "display": true}'
MOST = 8


def _loads_its_contents(node) -> bool:
    """What is inside ``node`` is not only what the design lists."""
    return _wires.filled_elsewhere(node.raw, node.listed)


def _renders(node) -> bool:
    return settled(node.token, node.raw.get("flags")).get("render", False)


def _nothing_to_draw(node) -> Optional[str]:
    """The sentence for one Geometry COMP, or None: something in it is drawn, its own
    render flag was switched off by the design, or nobody can tell from the design."""
    if not _renders(node) or _loads_its_contents(node):
        return None
    shapes = []
    for below in list(node.walk())[1:]:
        if _loads_its_contents(below) or (below.family == "COMP" and below.token not in _PLAIN):
            return None
        if below.family in ("SOP", "POP"):
            if _renders(below):
                return None
            shapes.append(below.rel_path[len(node.rel_path) + 1:])
    label = f"'{node.rel_path}' (Geometry COMP) will draw nothing"
    if not shapes:
        return (f"{label}: there is no SOP or POP inside it. Put the shape to draw inside it, "
                f"with {_FLAGS_TEXT}.")
    return (f"{label}: no SOP or POP inside it has its render flag on, and a new one starts "
            f"with it off. Give the one to draw, the last of a chain, {_FLAGS_TEXT}. "
            f"Inside it: {_listed(shapes)}.")


def _listed(names: List[str], most: int = 5) -> str:
    more = f" and {len(names) - most} more" if len(names) > most else ""
    return ", ".join(f"'{n}'" for n in names[:most]) + more


def draws_nothing(design) -> List[str]:
    """One sentence for every Geometry COMP of ``design`` (``design.read``) that a Render TOP
    would draw nothing of; past the first ones their names only. A warning, never an
    error: a component may be built to be filled later."""
    said, names = [], []
    for node in design.in_design_order():
        if node.kind != "parent" and node.token == "COMP:geo":
            sentence = _nothing_to_draw(node)
            if sentence:
                said.append(sentence)
                names.append(node.rel_path)
    if len(said) <= MOST + 1:
        return said
    return said[:MOST] + [f"{len(said) - MOST} more Geometry COMPs will draw nothing for the "
                          f"same reasons: {_listed(names[MOST:])}."]


def without_effect(design) -> Optional[str]:
    """The sentence for flags given to a palette component or an ``external_tox``. Seen on both
    in 2025.33550: whatever flags its stand-in is written with, it has those of its own file."""
    names = [node.rel_path for node in design.in_design_order()
             if (node.is_palette or node.is_external) and given(node.raw.get("flags"))]
    return (f'"flags" has no effect on {_listed(names)}: a component that is loaded from a .tox '
            "takes the flags saved in that file.") if names else None


def unknown(design) -> Optional[str]:
    """The one sentence for the flags of a design that no build writes, with the operators
    that give each (ticket 250), or None. ``false`` asks for what is so anyway, but for the
    flag that lets an operator cook, which is on. A component loaded from a file has its own
    sentence (``without_effect``)."""
    found: Dict[str, List[str]] = {}
    for node in design.in_design_order():
        if node.is_palette or node.is_external or not isinstance(node.raw.get("flags"), dict):
            continue
        for name, value in node.raw["flags"].items():
            if str(name).lower() not in NAMES + (SHOWN,) and value is not None and (
                    is_on(value) or "cooking" in str(name).lower()):
                found.setdefault(str(name), []).append(node.rel_path)
    if not found:
        return None
    shown = []
    for name, owners in found.items():
        near = _design.near_key(name, NAMES + (SHOWN,))
        meant = f' (did you mean "{near}"?)' if near else ""
        shown.append(f'"{name}"{meant} on {_listed(owners)}')
    return (f'"flags": no build writes {"; ".join(shown)}, so '
            f'{"it has" if len(found) == 1 else "they have"} no effect. The flags a build '
            f'writes are {", ".join(NAMES)} and {SHOWN}.')


def findings(design) -> List[Tuple[str, str]]:
    """What both tools warn about: [(td_validate's code, the sentence)]."""
    lost, not_written = without_effect(design), unknown(design)
    return ([("GEOMETRY_DRAWS_NOTHING", said) for said in draws_nothing(design)]
            + ([("FLAGS_NO_EFFECT", lost)] if lost else [])
            + ([("FLAG_NOT_WRITTEN", not_written)] if not_written else []))


def design_flag_findings(builder_json) -> List[Tuple[str, str]]:
    """td_validate's half: ``findings`` of a builder-shape design, or of one that was read
    already (``design.Design``)."""
    return findings(_design.read(builder_json))
