"""Menus TouchDesigner fills from the computer it runs on (ticket 325): its network addresses,
fonts, devices, ports, windows.

The knowledge base keeps no list of such a menu: the list of the computer that was measured is
wrong on every other one (kb_build/machine_menus.py). So a design's value cannot be checked and
is written as given. ``finding`` says so, for td_validate and for every build in the same words,
once for a whole design, with the two ways out: read the list from the running TouchDesigner,
or leave the parameter out. Nothing is refused and nothing is filled in here.

``is_one`` is the one rule for which parameters count; the look-up tools ask it too. The
knowledge base marks some (``machine_menu``). Of most it knows only a text, because
TouchDesigner's menu there takes any text; those go by their name (``menu_rule.MACHINE_NAMES``).

Not named, because the value is right on every computer, or none is there: nothing in it, the
parameter's own default, a loopback or an "every interface" address, an expression, and a value
the design marks ``{"raw": ...}``, which the build names in a sentence of its own.
"""
from __future__ import annotations

import ipaddress
from typing import Optional

from . import design_parts as _parts
from . import menu_index as _menu_index
from . import menu_rule as _menu_rule
from . import menu_values as _menus
from . import param_names as _names

CODE = "MACHINE_FILLED_MENU"            # td_validate's
MOST = 6                                # parameters named in the sentence
# How the list is read. The live tools' answers do not hold a menu's words; when one of them
# does, its call goes here, before the script line.
READ_IT = "execute_python_script with op('<path>').par.{code}.menuNames"
# Named like one of them and none: (operator as menu_index.hint_key spells it, parameter).
_ONLY_ALIKE = frozenset({
    ("leapmotiontop", "camera"),            # the left or the right one of the device
    ("sicktop", "port"),                    # a port number
    ("syphonspoutouttop", "sendername"),    # the name this operator gives itself
})


def is_one(operator: str, code: str, record: Optional[dict]) -> bool:
    """Whether TouchDesigner fills parameter ``code`` of ``operator`` ("Text TOP") from the
    computer it runs on ("TOP:text" will do). ``record`` is the knowledge base's: a parameter it holds as a number
    or an operator ("port" of an OSC In CHOP, "camera" of a Render TOP) is none."""
    if not record:
        return False
    if record.get("machine_menu"):
        return True
    family, colon, kind = (operator or "").partition(":")
    spelled = _menu_index.hint_key(kind + family if colon else operator or "")
    return (code in _menu_rule.MACHINE_NAMES and record.get("type") in ("string", "menu")
            and (spelled, code) not in _ONLY_ALIKE)


def _on_every_computer(value, token: str, code: str) -> bool:
    text = str(value).strip()
    if not text or text.lower() == "localhost":
        return True
    # The index keeps the default of a menu only, so it is asked of the whole record.
    if any(text == str(record.get("default"))
           for name, record in _names.records_of(token) if name == code):
        return True
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def finding(parts, *, resolve=None) -> Optional[str]:
    """The one sentence for a design (``parts``, ``design_parts.settle``) that sets such
    parameters, or None. They are named as the design names them, in its order; a value is
    never quoted. Without a knowledge base nothing is known, so nothing is said."""
    index = _menu_index.installed()
    names, first = [], ""
    for node in parts.design.in_design_order():
        token, op_type = _parts.written_token(node), _menus.design_type(node)
        if not token or not isinstance(op_type, str):
            continue
        try:
            steps = list(_menus.entries(_parts.writer_params(node, parts), token, op_type,
                                        node.name, resolve=resolve, strict=False))
        except OSError:                 # no knowledge base: no name can be read
            return None
        for step in steps:
            if step.kind != _menus.STEP or step.raw or step.expression is not None \
                    or isinstance(step.value, bool) \
                    or not isinstance(step.value, (str, int, float)):
                continue
            found = index.find(token, step.written)
            if found is None or not is_one(found.operator, found.param, found.menu) \
                    or _on_every_computer(step.value, token, found.param):
                continue
            names.append(f"'{node.rel_path}'.{step.given}")
            first = first or found.param
    if not names:
        return None
    many = len(names) > 1
    shown = names[:MOST] + [f"{len(names) - MOST} more"] * (len(names) > MOST)
    named = f"{', '.join(shown[:-1])} and {shown[-1]}" if many else shown[0]
    return (f"{named} {'take values' if many else 'takes a value'} that only the computer "
            f"TouchDesigner runs on can list (its addresses, fonts, devices or ports). "
            f"{'They were' if many else 'It was'} not checked and "
            f"{'are' if many else 'is'} written as given. To see what that computer offers, "
            f"with TouchDesigner open: {READ_IT.format(code=first)}"
            f"{', and so for the others' if many else ''}. If you do not know the right "
            f"value, leave the parameter{'s' if many else ''} out: TouchDesigner then gives "
            f"{'them their' if many else 'it its'} own starting value when it opens the file.")


def look_up_note(code: str) -> str:
    """What a look-up says of such a parameter, beside its record."""
    return ("TouchDesigner fills this menu from the machine it runs on (its network addresses, "
            "installed fonts or attached devices), so the knowledge base keeps no list. Any "
            "value that machine offers is valid. With TouchDesigner open, read them: "
            f"{READ_IT.format(code=code)}. If you do not know the value, leave the parameter "
            "out of the design: TouchDesigner then gives it its own starting value when it "
            "opens the file.")
