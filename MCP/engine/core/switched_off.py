"""A value for a parameter that TouchDesigner has switched off (ticket 220).

An operator reads some of its parameters only while a switch beside them is on: ``bias`` of
an LFO CHOP for a triangle, a square or a Gaussian wave, ``attribscope`` of a SOP to CHOP
while ``custom`` is on. TouchDesigner greys such a parameter out (``par.enable`` is False),
keeps the value and says no word. ``findings`` names it with its switch and the values that
turn it on, for td_validate and for every build. It refuses nothing and switches nothing on:
the parameter that does what was meant may be another one (``HINTS``).

``switched_off.json`` beside this file holds the reading of 24 December 2026, 455 types on the
TouchDesigner build in its ``td_build``: per build token the parameters that are off on a new
operator, and each single setting that switches them on. A switch the design leaves out
stands at its declared default in the built file; for every switch of the reading that is
also where a new operator starts.

Nothing is said where the reading or the design cannot tell:

  - no single setting switches the parameter on (it takes two, or a text or an operator);
  - a numbered block (``attr0value1``): it hangs on two settings of its block together, and
    the reading changed one at a time;
  - the switch runs on an expression, or holds a word that is none of its menu;
  - the KB has no default to compare the value with, or its default for the switch is a value
    that was read to switch the parameter on (``timeslice`` of four CHOPs);
  - the value is the parameter's default, or what a new operator starts with: nothing is lost;
  - a component something else fills (``wires.filled_elsewhere``): its file sets the switches.

Left out on purpose: a parameter that is on at first and that the design's own setting
switches off (``period`` of a Noise CHOP with ``type`` random). The reading holds only what
is off on a new operator.

The size of a TOP has a rule of its own (``menu_values.size_findings``, ticket 214).
"""
from __future__ import annotations

import functools
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional

from . import custom_pars as _custom_pars
from . import design_parts as _parts
from . import item_lists as _item_lists
from . import menu_index as _menu_index
from . import menu_values as _menus
from . import param_names as _names
from . import param_values as _values
from . import wires as _wires

DATA = Path(__file__).with_name("switched_off.json")
WIRE = ""                               # the "switch" that is a wire on the first input
MOST = 6                                # parameters named in one sentence
# {(build token, the parameter that is off): (another parameter of the operator, what it does)}:
# a hint at what may have been meant, no claim. Left out where the design gives that one too.
# The LFO was read: a sine with ``offset`` 0.75 goes round 0.75, with ``bias`` 0.75 round 0.
HINTS = {
    ("CHOP:lfo", "bias"): ("offset", "If the whole wave should move up or down, that is offset."),
}
_BLOCK = re.compile(r"[a-z]+\d+[a-z]")  # attr0value1, instance2customx
_TRUE, _FALSE = ("1", "1.0", "true", "on", "yes"), ("0", "0.0", "false", "off", "no")


class Given(NamedTuple):
    """A parameter of the design: the name to call it by, its value, and whether it runs on
    an expression."""
    name: str
    value: Any
    expression: bool


@functools.lru_cache(maxsize=1)
def reading() -> Dict[str, Dict[str, dict]]:
    """{build token: {parameter: {switch: the values that switch it on}}}."""
    data = json.loads(DATA.read_text(encoding="utf-8"))
    return {token: {code: on for codes, on in entry.get("on_with", ()) for code in codes}
            for token, entry in data["operators"].items()}


_records: dict = {}         # {(token, code): the KB's record}, for what the reading names
_records_from = None        # the KB they were read from


def _kb_records() -> Optional[dict]:
    global _records, _records_from
    try:
        kb = _names.load_kb()
    except (OSError, ValueError):
        return None
    if _records_from is not kb:
        found: dict = {}
        asked = {token: set(off) | {switch for on in off.values() for switch in on}
                 for token, off in reading().items()}
        for op in sorted(kb.get("operators") or [], key=lambda op: not op.get("build_token")):
            token = _menu_index.entry_key(op)
            for p in op.get("parameters") or [] if token in asked else ():
                if p.get("code") in asked[token]:
                    found.setdefault((token, p["code"]), p)
        _records, _records_from = found, kb
    return _records


def _squeezed(value) -> str:
    return "".join(c for c in str(value).lower() if c.isalnum())


def _word(record: dict, value) -> Optional[str]:
    """The menu word ``value`` stands for, given as the word or as its label, or None."""
    names, labels = record.get("menuNames") or [], record.get("menuLabels") or []
    by_word = {str(n).lower(): n for n in names}
    by_label = {_squeezed(label): n for n, label in zip(names, labels)}
    return by_word.get(str(value).strip().lower()) or by_label.get(_squeezed(value))


def _truth(value) -> Optional[bool]:
    text = str(value).strip().lower()
    return True if text in _TRUE else False if text in _FALSE else None


def _same(record: dict, value, other) -> bool:
    """Whether two values of the parameter are one: 5.85 is the 5.849999904632568 of the KB."""
    if other is None:
        return False
    if str(value).strip().lower() == str(other).strip().lower():
        return True
    if record.get("menuNames"):
        word = _word(record, value)
        return word is not None and word == _word(record, other)
    if isinstance(other, bool) or isinstance(value, bool):
        return _truth(value) is not None and _truth(value) == _truth(other)
    try:
        return math.isclose(float(value), float(other), rel_tol=1e-5, abs_tol=1e-9)
    except (TypeError, ValueError):
        return False


def _by_code(node, token: str, op_type: str, asked: dict, resolve) -> Dict[str, Given]:
    """{the name a parameter is written under: what the design gives for it}. What a build
    sets by itself (``design_parts.writer_params``) is no switch of the reading but for the
    size of a TOP and the ``mode`` of a GLSL TOP, which ``findings`` adds."""
    out: Dict[str, Given] = {}
    for entry in _menus.entries(asked, token, op_type, node.name, resolve=resolve, strict=False):
        if entry.kind in (_menus.STEP, _menus.RAW):
            out[str(entry.written)] = Given(entry.given, entry.value, bool(entry.expression))
        elif entry.kind == _menus.PARTS:        # one value for several parameters (ticket 248)
            out.update((name, Given(name, entry.value, bool(entry.expression)))
                       for name in entry.names)
        elif entry.kind in (_menus.RESOLUTION, _menus.VECTOR, _menus.INDEXED):
            # A list: one for each field. Any other kind, also one added later, is left out.
            for code, value in zip(_menus.component_names(entry.given, entry.value, token),
                                   entry.value):
                try:
                    value, expression, _promote = _values.value_and_expr("", code, value)
                except ValueError:      # no value: the build refuses it
                    continue
                out[code] = Given(code, value, bool(expression))
    return out


def _why_off(on: dict, given: Dict[str, Given], wired: bool, records: dict,
             token: str) -> Optional[str]:
    """How every switch of ``on`` stands, when each leaves the parameter off, as the part of
    the sentence after "switched off". None when one is on or cannot be read."""
    stand = []
    for switch, words in on.items():
        if switch == WIRE:
            if wired:
                return None
            continue
        record, said = records.get((token, switch)) or {}, given.get(switch)
        value = record.get("default") if said is None else said.value
        if value is None or (said and said.expression):
            return None
        toggle = isinstance(words[0], bool)
        state = _truth(value) if toggle else _word(record, value)
        if state is None or state in words:
            return None
        shown = ("on" if state else "off") if toggle else f'"{value}"'
        stand.append(f"{switch} is " + (f"left out ({shown})" if said is None else shown))
    if not stand:
        return "without a wire on the first input"
    return "while " + " and ".join(stand) + (
        " and no wire is on the first input" if WIRE in on else "")


def _or(items: List[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} or {items[-1]}"


def _counts_with(on: dict) -> str:
    """The settings that switch it on, as the end of the sentence."""
    if set(on) == {WIRE}:
        return "one"
    ways = [f"{switch} on" if words == [True] else f"{switch} off" if words == [False] else
            f"{switch} at " + _or([f'"{word}"' for word in words])
            for switch, words in on.items() if switch != WIRE]
    return _or(ways + (["a wire on the first input"] if WIRE in on else []))


def findings(design, wired, *, resolve=None) -> List[str]:
    """One sentence for the parameters of one operator that the same switch leaves off, in
    the order of ``design`` (``design.read``). ``wired``: the ``id`` of each design object
    with a wire on its first input (``wires.design_wire_problems``)."""
    said: List[str] = []
    for node in design.in_design_order():
        token = _parts.written_token(node)
        off, op_type = reading().get(token), _menus.design_type(node)
        params = node.params_or_none() or {}
        own = _custom_pars.declared_names(node.raw, params, token)
        asked = {k: v for k, v in params.items()
                 if k not in own and not _item_lists.is_item(token, str(k))}
        if not off or not asked or not isinstance(op_type, str) \
                or _wires.filled_elsewhere(node.raw, node.listed):
            continue
        if _parts.compute_alone(node, design):      # the build switches it on (ticket 276)
            asked["mode"] = "compute"
        records = _kb_records()
        if records is None:
            return said
        given = _by_code(node, token, op_type, asked, resolve)
        lost: Dict[tuple, List[str]] = {}
        hints: Dict[tuple, str] = {}
        for code, (name, value, expression) in given.items():
            on, record = off.get(code), records.get((token, code)) or {}
            if (not on or code in _menus.SIZE or _BLOCK.match(code)
                    or record.get("default") is None):
                continue
            starts = (record.get("starts_at") or {}).get("val")
            if not expression and (_same(record, value, record["default"])
                                   or _same(record, value, starts)):
                continue
            why = _why_off(on, given, id(node.raw) in wired, records, token)
            if why:
                shown = "an expression" if expression else _menus._short(value)
                key = (why, _counts_with(on))
                lost.setdefault(key, []).append(f"{name} ({shown})")
                instead, hint = HINTS.get((token, code), (None, ""))
                if hint and instead not in given:
                    hints[key] = f" {hint}"
        for key, names in lost.items():
            why, with_ = key
            many = len(names) > 1
            shown = names[:MOST] + [f"{len(names) - MOST} more"] * (len(names) > MOST)
            said.append(
                f"'{node.rel_path}': {', '.join(shown[:-1])}{' and ' if many else ''}{shown[-1]} "
                f"{'have' if many else 'has'} no effect. TouchDesigner has "
                f"{'them' if many else 'it'} switched off {why}. "
                f"{'They count' if many else 'It counts'} with {with_}.{hints.get(key, '')}")
    return said
