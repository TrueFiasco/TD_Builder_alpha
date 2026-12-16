"""How many inputs an operator type takes, as TouchDesigner itself reports it.

``op_inputs.json`` beside this file holds ``[minimum, maximum]`` per OPType
(``levelTOP``, ``pointgeneratorPOP``, ...), read from TouchDesigner's class registry
(``minInputs`` / ``maxInputs``) by scripts/capture_op_inputs.py; 9999 = no limit. It
ships with the engine, so the check needs no knowledge base.

A design names a type in several spellings; each side resolves it the way it already
does (the builder through ``map_op_type``, td_validate through the operator registry) and
asks here with the result:

  * ``limits_for_token("POP:pointgen")`` -- a ``FAMILY:type`` token. A token the knowledge
    base records (as ``build_token`` or as the registry's display-derived type) is taken
    to its operator's OPType through that operator's TouchDesigner class name or display
    name ("Point Generator POP" -> ``pointgeneratorPOP``); any other token only when
    ``type + FAMILY`` is itself an OPType in the file;
  * ``limits_for_name("Level TOP")`` -- a knowledge-base display name.

A conversion operator TouchDesigner gives no inputs (``soptoCHOP``, ``choptoTOP``, ...)
takes its source as a parameter; the builder sets that parameter from the operator's first
wire (the ``conversion_operator_params`` the builder reads from
Agents/expertise/td_network_building.yaml). ``reference_param(optype)`` names that
parameter, and the wire rules then accept that one wire.

Anything not found answers None: an operator type this file does not know (a newer
TouchDesigner) is never judged. COMPs answer None too: their inputs are their In ops,
judged by the component check (core/wires.py).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

DATA = Path(__file__).with_name("op_inputs.json")
NO_LIMIT = 9999
FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "MAT", "POP", "COMP")

_table: Optional[Dict[str, Tuple[int, int]]] = None
_by_lower: Dict[str, str] = {}
_build: str = ""
_kb: Optional[Dict[str, str]] = None  # token / "name:<display name>" -> OPType


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def table() -> Dict[str, Tuple[int, int]]:
    """OPType -> (minimum, maximum); empty when the file cannot be read."""
    global _table, _build
    if _table is None:
        _table = {}
        try:
            data = json.loads(DATA.read_text(encoding="utf-8"))
            _build = str(data.get("td_build") or "")
            for name, pair in (data.get("operators") or {}).items():
                _table[name] = (int(pair[0]), int(pair[1]))
        except (OSError, ValueError, TypeError, IndexError):
            _table = {}
        _by_lower.clear()
        _by_lower.update({k.lower(): k for k in _table})
    return _table


def td_build() -> str:
    table()
    return _build


def _optype(base, family: str) -> Optional[str]:
    """The OPType ``base + FAMILY`` names in the file, or None."""
    table()
    b = _alnum(base)
    if b.endswith(family.lower()) and len(b) > len(family):
        b = b[: -len(family)]
    return _by_lower.get(b + family.lower()) if b else None


def _kb_index(kb_operators_path=None) -> Dict[str, str]:
    """token / display name -> OPType, from the knowledge base's operator entries."""
    global _kb
    if _kb is not None and kb_operators_path is None:
        return _kb
    index: Dict[str, str] = {}
    try:
        if kb_operators_path is None:
            from paths import KB_OPERATORS as kb_operators_path  # lazy: repo-root module
        data = json.loads(Path(kb_operators_path).read_text(encoding="utf-8"))
        entries = data.get("operators", [])
    except Exception:  # noqa: BLE001 - no knowledge base: only the file itself answers
        entries = []
    resolved = []
    for o in entries:
        if not isinstance(o, dict) or o.get("type") != "operator":
            continue
        fam = str(o.get("family") or "").upper()
        name = str(o.get("name") or "")
        if fam not in FAMILIES or not name:
            continue
        base = name[: -len(fam)].strip() if name.endswith(fam) else name
        token = str(o.get("build_token") or "")
        cls = str(o.get("python_class") or "")
        found = None
        for cand in ((cls[: -len("_Class")] if cls.endswith("_Class") else ""), base,
                     token.split(":", 1)[1] if ":" in token else ""):
            found = cand and _optype(cand, fam)
            if found:
                break
        if found:
            resolved.append((name, fam, base, token, found))
    # A recorded build token first, then the display name, then the operator registry's
    # display-derived type ("Noise CHOP" -> "CHOP:noise"): a token never loses its own
    # operator to another one's display spelling.
    for name, fam, base, token, found in resolved:
        if ":" in token:
            index.setdefault(token, found)
    for name, fam, base, token, found in resolved:
        index.setdefault(f"name:{name}", found)
    for name, fam, base, token, found in resolved:
        index.setdefault(f"{fam}:{base.lower().replace(' ', '')}", found)
    if kb_operators_path is None or _kb is None:
        _kb = index
    return index


def _answer(optype: Optional[str]) -> Optional[Tuple[str, int, int]]:
    if not optype or optype.endswith("COMP"):
        return None
    lo, hi = table()[optype]
    return optype, lo, hi


def limits_for_token(token) -> Optional[Tuple[str, int, int]]:
    """(OPType, minimum, maximum) for a ``FAMILY:type`` token, or None when unknown."""
    if not isinstance(token, str) or ":" not in token:
        return None
    fam, _, typ = token.partition(":")
    fam = fam.strip().upper()
    if fam not in FAMILIES or fam == "COMP" or not typ.strip():
        return None
    token = f"{fam}:{typ.strip()}"
    found = _kb_index().get(token)
    if found is None:
        found = _optype(typ, fam)
    return _answer(found)


def limits_for_name(name) -> Optional[Tuple[str, int, int]]:
    """(OPType, minimum, maximum) for a knowledge-base display name, or None."""
    return _answer(_kb_index().get(f"name:{name}"))


_refs: Optional[Dict[str, str]] = None


def reference_param(optype) -> Optional[str]:
    """The source parameter the builder sets from a conversion operator's first wire
    (``soptoCHOP`` -> ``"sop"``), read from the expertise file the builder reads; None
    for any other operator or when that file cannot be read."""
    global _refs
    if _refs is None:
        _refs = {}
        try:
            import yaml
            from paths import REPO_ROOT  # lazy: repo-root module
            path = REPO_ROOT / "Agents" / "expertise" / "td_network_building.yaml"
            rules = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(
                "build_rules", [])
            for rule in rules:
                if isinstance(rule, dict) and "conversion_operator_params" in rule:
                    for info in (rule["conversion_operator_params"] or {}).values():
                        if isinstance(info, dict) and info.get("td_type") \
                                and info.get("required_param"):
                            got = limits_for_token(str(info["td_type"]))
                            if got:
                                _refs[got[0]] = str(info["required_param"])
                    break
        except Exception:  # noqa: BLE001 - unreadable: no wire is taken as a reference
            _refs = {}
    return _refs.get(optype) if isinstance(optype, str) else None
