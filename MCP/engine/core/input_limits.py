"""How many inputs an operator type takes, as TouchDesigner itself reports it.

``op_inputs.json`` beside this file holds ``[minimum, maximum]`` per OPType
(``levelTOP``, ``pointgeneratorPOP``, ...), read from TouchDesigner's class registry
(``minInputs`` / ``maxInputs``) by scripts/capture_op_inputs.py; 9999 = no limit. It
ships with the engine, so the check needs no knowledge base.

A design names a type in several spellings. The builder and td_validate both ask with the
node itself, and the answer goes by the token the builder writes for it (core/design.py):

  * ``limits_for_node(node, scope name)`` -- (OPType, minimum, maximum, the source
    parameter a conversion operator's first wire sets, or None).
  * ``limits_for_token("POP:pointgen")`` -- a ``FAMILY:type`` token. A token the knowledge
    base records (as ``build_token`` or as the registry's display-derived type) is taken
    to its operator's OPType through that operator's TouchDesigner class name or display
    name ("Point Generator POP" -> ``pointgeneratorPOP``); any other token only when
    ``type + FAMILY`` is itself an OPType in the file.

A conversion operator TouchDesigner gives no inputs (``soptoCHOP``, ``choptoTOP``, ...)
takes its source as a parameter; the builder sets that parameter from the operator's first
wire (the ``conversion_operator_params`` of Agents/expertise/td_network_building.yaml,
read here by ``conversion_params``, with built-in defaults when that file cannot be
read). The wire rules then accept that one wire.

Anything not found answers None: an operator type this file does not know (a newer
TouchDesigner) is never judged. COMPs answer None too: their inputs are their In ops,
judged by the component check (core/wires.py).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import design as _design
from . import kb_operators as _kb_operators

logger = logging.getLogger(__name__)

DATA = Path(__file__).with_name("op_inputs.json")
NO_LIMIT = 9999
FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "MAT", "POP", "COMP")

_table: Optional[Dict[str, Tuple[int, int]]] = None
_by_lower: Dict[str, str] = {}
_kb: Optional[Dict[str, str]] = None  # FAMILY:type token -> OPType


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def table() -> Dict[str, Tuple[int, int]]:
    """OPType -> (minimum, maximum); empty when the file cannot be read."""
    global _table
    if _table is None:
        _table = {}
        try:
            data = json.loads(DATA.read_text(encoding="utf-8"))
            for name, pair in (data.get("operators") or {}).items():
                _table[name] = (int(pair[0]), int(pair[1]))
        except (OSError, ValueError, TypeError, IndexError):
            _table = {}
        _by_lower.clear()
        _by_lower.update({k.lower(): k for k in _table})
    return _table


def _optype(base, family: str) -> Optional[str]:
    """The OPType ``base + FAMILY`` names in the file, or None."""
    table()
    b = _alnum(base)
    if b.endswith(family.lower()) and len(b) > len(family):
        b = b[: -len(family)]
    return _by_lower.get(b + family.lower()) if b else None


def _kb_index() -> Dict[str, str]:
    """token -> OPType, from the knowledge base's operator entries."""
    global _kb
    if _kb is not None:
        return _kb
    index: Dict[str, str] = {}
    try:
        entries = _kb_operators.entries()
    except Exception:  # noqa: BLE001 - no knowledge base: only the file itself answers
        entries = ()
    resolved = []
    for o in entries:
        if o.type != "operator":
            continue
        fam = str(o.family or "").upper()
        name = str(o.name or "")
        if fam not in FAMILIES or not name:
            continue
        base = name[: -len(fam)].strip() if name.endswith(fam) else name
        token = str(o.build_token or "")
        cls = str(o.python_class or "")
        found = None
        for cand in ((cls[: -len("_Class")] if cls.endswith("_Class") else ""), base,
                     token.split(":", 1)[1] if ":" in token else ""):
            found = cand and _optype(cand, fam)
            if found:
                break
        if found:
            resolved.append((name, fam, base, token, found))
    # A recorded build token first, then the operator registry's display-derived type
    # ("Noise CHOP" -> "CHOP:noise"): a token never loses its own operator to another
    # one's display spelling.
    for name, fam, base, token, found in resolved:
        if ":" in token:
            index.setdefault(token, found)
    for name, fam, base, token, found in resolved:
        index.setdefault(f"{fam}:{base.lower().replace(' ', '')}", found)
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


# The conversion operators and the source parameter each takes its first wire as, when the
# expertise file cannot be read or lists none.
CONVERSION_DEFAULTS = {
    "CHOP:sopto": {"required": "sop", "description": "SOP operator path to convert"},
    "CHOP:topto": {"required": "top", "description": "TOP operator path to convert"},
    "CHOP:datto": {"required": "dat", "description": "DAT operator path to convert"},
    "TOP:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
    "SOP:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
    "DAT:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
    "DAT:sopto": {"required": "sop", "description": "SOP operator path to convert"},
    "POP:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
    "POP:sopto": {"required": "sop", "description": "SOP operator path to convert"},
    "POP:topto": {"required": "input0top", "description": "First TOP operator path to convert"},
    "POP:datto": {"required": "pointsdat", "description": "DAT operator path with the points"},
    "SOP:datto": {"required": "pointsdat", "description": "DAT operator path with the points"},
    "CHOP:popto": {"required": "pop", "description": "POP operator path to convert"},
    "SOP:popto": {"required": "pop", "description": "POP operator path to convert"},
    "TOP:popto": {"required": "pop", "description": "POP operator path to convert"},
    "DAT:popto": {"required": "pop", "description": "POP operator path to convert"},
}
_MADE_FOR_TWO = re.compile(r"(?:[A-Z]+:)?(chop|sop|top|dat|pop)to(?:[A-Z]+)?")

_conversions: Optional[Dict[str, dict]] = None
_refs: Optional[Dict[str, str]] = None


def conversion_params(reload: bool = False) -> Dict[str, dict]:
    """{builder token: {"required": parameter, "description": text}} of the conversion
    operators, whose first wire the builder turns into that parameter: the
    ``conversion_operator_params`` of Agents/expertise/td_network_building.yaml, or
    ``CONVERSION_DEFAULTS`` when the file cannot be read or lists none. The builder and
    td_validate read the one answer."""
    global _conversions, _refs
    if _conversions is None or reload:
        found: Dict[str, dict] = {}
        try:
            import yaml
            from paths import REPO_ROOT  # lazy: repo-root module
            path = REPO_ROOT / "Agents" / "expertise" / "td_network_building.yaml"
            if path.exists():
                expertise = yaml.safe_load(path.read_text(encoding="utf-8"))
                for rule in expertise.get("build_rules", []):
                    if "conversion_operator_params" in rule:
                        for info in rule["conversion_operator_params"].values():
                            td_type = info.get("td_type", "")
                            required = info.get("required_param", "")
                            if td_type and required:
                                found[td_type] = {"required": required,
                                                  "description": info.get("description", "")}
                        break
        except Exception as e:  # noqa: BLE001 - unreadable: the defaults
            logger.warning(f"Could not load expertise: {e}, using defaults")
            found = {}
        _conversions = found or {k: dict(v) for k, v in CONVERSION_DEFAULTS.items()}
        _refs = None
    return _conversions


def reference_param(optype) -> Optional[str]:
    """The source parameter the builder sets from a conversion operator's first wire
    (``soptoCHOP`` -> ``"sop"``), from ``conversion_params``; None for any other operator."""
    global _refs
    if _refs is None:
        refs: Dict[str, str] = {}
        for token, info in conversion_params().items():
            got = limits_for_token(str(token))
            if got:
                refs[got[0]] = str(info["required"])
        _refs = refs
    return _refs.get(optype) if isinstance(optype, str) else None


def source_family(optype) -> str:
    """The family a conversion operator reads, by its OPType or its builder token
    (``toptoPOP``, ``POP:topto`` -> ``"TOP"``); "" for any other operator. Its source
    parameter does not say it: a TOP to POP has ``input0top``, a DAT to SOP ``pointsdat``."""
    made = _MADE_FOR_TWO.fullmatch(str(optype or ""))
    return made[1].upper() if made else ""


def limits_for_node(node: dict, scope_name=None):
    """(OPType, minimum, maximum inputs, source parameter set from the first wire or None)
    of an ordinary operator of a design, by the token the builder writes for it in the
    container called ``scope_name`` (core/design.py); None when that type is not known
    here (never judged). Raises what the token resolver raises on a type it cannot read."""
    token = _design.token(node, scope_name or "")
    got = limits_for_token(token)
    if not got:
        return None
    return got + ((conversion_params().get(token) or {}).get("required"),)
