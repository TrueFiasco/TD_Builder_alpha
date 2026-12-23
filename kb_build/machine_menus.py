"""Menus whose values come from the machine TouchDesigner runs on.

TouchDesigner fills some menus from the machine at run time: its network
addresses (``localaddress``), its installed fonts (``font``), the devices
attached to it (``device``, ``sensor``, ``camera``), its serial ports. A
measurement records the list of the machine it ran on. Kept in the KB, that
list publishes details of that machine, and it is wrong on every other one: a
check of menu values built on it would refuse correct values elsewhere.

A menu depends on the machine when either test holds:

- its parameter name is one TouchDesigner fills from the machine (``NAMES``);
- any of its values looks like a machine value (``machine_shape``).

Such a parameter keeps its code, type, page and limits. It loses
``menuNames``, ``menuLabels`` and ``default`` (ticket 66: the default is one of
the machine's values too: its first address, a font, a device) and carries
``machine_menu: true``. A menu whose default alone looks like a machine value
loses the default too.

Only a record that lists values is judged: the KB has ``port`` as a number on
network operators, ``camera`` and ``device`` as operator references on others,
and Syphon Spout Out's ``sendername`` is a name the user types. So the mark
means "TouchDesigner offered this machine's values here and the KB keeps
none", never a guess from the name alone. The menus in ``UNLISTED`` get the
mark by operator, from the corrections data.

Used by gen_corrections.py (nothing machine-filled reaches the tracked data),
by corrections.apply() (every KB build, whatever its sources), and by the test
that reads every tracked data file (tests/unit/test_kb_machine_menus.py).
"""
from __future__ import annotations

import ipaddress
import re
from typing import Iterable, Optional

# Each is a picker in TouchDesigner 2025.33070 on every operator that has it
# as a menu (measured 2026-12-16): localaddress on 25 network operators,
# targetaddress on Ouster TOP, font on the Text operators, device on the audio,
# video and DMX devices, port and serialport on the serial and DMX operators,
# sensor on the Kinect, OAK and RealSense operators, camera on ZED and Leap
# Motion TOP, sendername on Syphon Spout In TOP. typeface (Text TOP, COMP and POP)
# lists the faces of the chosen font.
NAMES = frozenset({"localaddress", "targetaddress", "font", "typeface", "device", "port",
                   "serialport", "sensor", "camera", "sendername"})

# Menus of this kind whose record (in the registry, or on the approved edit list) has
# no values, so nothing in it says so. By operator: `source` is something else on 14 others.
# gen_corrections.py writes them into the corrections (``machine_menus``).
UNLISTED = {"Screen Grab TOP": ["source"], "Text COMP": ["typeface"],
            "Text TOP": ["typeface"]}

MARK = "machine_menu"
VALUE_KEYS = ("menuNames", "menuLabels")

_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_SHAPES = (
    ("a drive path", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")),
    ("a network share", re.compile(r"^\\\\")),
    ("a URL", re.compile(r"://")),
    ("a serial port", re.compile(r"\bCOM\d+\b")),
    ("a device path", re.compile(r"(?:^|\s)/dev/\w")),
    ("a GUID", re.compile(r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                          r"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b")),
    # TouchDesigner joins the parts of a device id with '|||'.
    ("a device id", re.compile(r"\|\|\||\b(?:VID|PID)_[0-9A-Fa-f]{4}\b")),
    ("a hardware address", re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")),
)


def _is_this_machine_only(addr) -> bool:
    """Loopback and 'every interface' are the same on every machine."""
    return addr.is_loopback or addr.is_unspecified


def machine_shape(value) -> Optional[str]:
    """What machine value ``value`` looks like ('a network address', ...), or None."""
    text = str(value)
    for m in _IPV4.finditer(text):
        try:
            addr = ipaddress.IPv4Address(m.group(0))
        except ValueError:          # an octet over 255: not an address
            continue
        if not _is_this_machine_only(addr):
            return "a network address"
    for token in re.split(r"[\s,;()\[\]]+", text):
        if token.count(":") >= 2:
            try:
                addr = ipaddress.IPv6Address(token)
            except ValueError:
                continue
            if not _is_this_machine_only(addr):
                return "a network address"
    for what, pattern in _SHAPES:
        if pattern.search(text):
            return what
    return None


def _values(param: dict) -> list:
    return [v for k in VALUE_KEYS for v in (param.get(k) or [])]


def is_machine_menu(param: dict) -> bool:
    """True when ``param`` lists values and they come from the machine."""
    values = _values(param)
    if not values:
        return False
    return param.get("code") in NAMES or any(machine_shape(v) for v in values)


def _is_menu(param: dict) -> bool:
    return bool(_values(param)) or bool(param.get(MARK))


def strip(param: dict) -> bool:
    """Drop the values and the default of a machine-filled menu and mark it, in
    place; on any other menu drop a default that looks like a machine value.
    A record marked earlier that still keeps a default loses it. True when
    ``param`` changed."""
    if is_machine_menu(param) or param.get(MARK):
        changed = not param.get(MARK) or any(k in param for k in VALUE_KEYS + ("default",))
        for k in VALUE_KEYS + ("default",):
            param.pop(k, None)
        param[MARK] = True
        return changed
    if _is_menu(param) and machine_shape(param.get("default")):
        param.pop("default")
        return True
    return False


def strip_all(params: Iterable[dict]) -> int:
    """strip() every record; the number changed."""
    return sum(strip(p) for p in params if isinstance(p, dict))


def why(param: dict) -> Optional[str]:
    """Why ``param`` must not be kept as it is (no value quoted), or None: it
    lists a machine-filled menu's values, keeps such a menu's default, or is a
    menu whose default looks like a machine value."""
    if is_machine_menu(param):
        shapes = sorted({s for s in map(machine_shape, _values(param)) if s})
        if shapes:
            return f"values look like {', '.join(shapes)}"
        return "TouchDesigner fills this menu from the machine"
    if param.get(MARK) and "default" in param:
        return "keeps a default"
    if _is_menu(param):
        shape = machine_shape(param.get("default"))
        if shape:
            return f"default looks like {shape}"
    return None
