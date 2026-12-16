"""Point lists (Line, Point and Primitive POP) and the layer list (Layer Mix TOP).

TouchDesigner keeps these lists the way it keeps custom parameters: a `.cparm` file beside
the operator defines the fields of one item, and the `.parm` file holds every item's values.
Without the `.cparm` TouchDesigner drops the values in silence and opens the operator with
its own default items. One rule set for the builder and td_validate.

Which fields a point has follows from the operator's own settings: a colour needs an
attribute named `color`, a line break needs `multiplelinestrips`, and so on. A value for a
field the settings do not switch on cannot arrive, so it is a warning that names the setting.

GROUND TRUTH: from the operator's settings `point_fields` gives exactly the `.cparm` of the
1,639 Line, Point and Primitive POPs in the samples TouchDesigner 2025.33070 installs (3 of
them differ in one default that an expression sets there); the Layer Mix TOP was saved from
33070. `.cparm` must be packed before `.parm` (the builders' file order does that).
Not in the samples, so refused as unknown: attributes named pointscale or linewidth, the
types color, dir and quat (and their doubles), and the repeat count per point.
"""
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

MAX_ITEMS = 10000  # more is a typo in a number; a Grid or Point Generator POP makes many points
POINT_POPS = {"POP:line", "POP:point", "POP:primitive"}
_HEADS = {"pt": ["pages 1 Points", "202379544 pt Point Points 0"],
          "lay": ["pages 1 Layers", "202379544 lay Layer Layers 0"]}
_XYZ, _123 = ("x", "y", "z"), ("1", "2", "3", "4")


class Field:
    """One field of an item: the parameter name ends of its values, their defaults, and
    TouchDesigner's definition line without the order number at its end."""

    def __init__(self, code, label, suffixes, defaults, base="pt", page="Points", menu="",
                 ranged=""):
        self.suffixes, self.defaults = tuple(suffixes), tuple(defaults)
        parts = ranged or " ".join(f'2 {d if isinstance(d, (int, float)) else 0} "" ""' for d in defaults)
        self.line = lambda name: f"{code} {base}:{base}0{name} {label} {parts} {page}{menu}"


_FIXED = {
    "divs": Field(772804866, "Divisions", [""], [1], ranged='1 3 1 1 1 1 10 2 1 "" ""'),
    "linebreak": Field(235933955, '"Line Break"', [""], ["off"]),
    "pos": Field(235942657, "Position", _XYZ, [0, 0, 0]),
    "weight": Field(772804865, "Weight", [""], [1], ranged='1 3 0.0001 0.0001 1 1 10 2 1 "" ""'),
    "method": Field(235933967, "Method", [""], ["linear"], menu=(
        ' 4097 4 linear Linear cardinal "Cardinal (Interpolating)" bspline BSpline '
        'cubicbeziertang "Cubic Bezier With Tangents"')),
    "taninconstraint": Field(235933967, '"In Tangent Constraint"', [""], ["sym"],
                             ranged='2 1 "" ""',
                             menu=" 4097 3 none None sym Symmetric aligned Aligned"),
    "tanin": Field(235942657, '"Tangent In"', _XYZ, [-0.5, 0, 0]),
    "tanout": Field(235942657, '"Tangent Out"', _XYZ, [0.5, 0, 0]),
}
_ATTRIBUTES = {
    "color": Field(235938817, "Color", "rgba", [1, 1, 1, 1]),
    "tex": Field(235934465, "Tex", _123[:3], [0, 0, 0]),
    "n": Field(235934465, "N", _123[:3], [0, 0, 1]),
}
_LAYER = {
    "top": Field(235933978, '"TOP / Bypass"', [""], [""], "lay", "Layers"),
    "bypass": Field(235933955, "Bypass", [""], ["off"], "lay", "Layers"),
}
# field -> what switches it on, for the warning
_HOW = {
    "divs": 'set divmethod to "defpersegment"', "linebreak": "switch multiplelinestrips on",
    "weight": "switch enableweights on", "method": "switch interpmethodpersegment on",
    "taninconstraint": 'set interpmethod to "cubicbeziertang"',
    "tanin": 'set interpmethod to "cubicbeziertang"',
    "tanout": 'set interpmethod to "cubicbeziertang"', "pos": "switch createp on",
    "color": 'give it an attribute: attr0name "color"',
    "tex": 'give it an attribute: attr0name "tex"', "n": 'give it an attribute: attr0name "n"',
}


_EXPRESSION = "\0expression"
# the setting's value -> whether it switches a field on; any other value (an expression, a
# label) cannot be judged here, and the field then exists when the design uses it
_TOGGLE = {"on": True, "1": True, "true": True, "off": False, "0": False, "false": False}
_TANGENT = {"cubicbeziertang": True, **dict.fromkeys(
    ("linear", "cardinal", "bspline", "cubicbezier", "quadraticbezier"), False)}
_DIVIDED = {"defpersegment": True, **dict.fromkeys(
    ("none", "linestrip", "segment", "distseg"), False)}


def _plain(value) -> str:
    """A setting as text; _EXPRESSION when only TouchDesigner can say what it is."""
    if isinstance(value, dict):
        if value.get("expr") or value.get("expression") \
                or str(value.get("mode") or "").lower() in ("expression", "expr"):
            return _EXPRESSION
        value = value.get("value")
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str("" if value is None else value).strip()


def _number(text):
    try:
        value = float(text)
        return int(value) if value.is_integer() else value
    except (TypeError, ValueError, OverflowError):
        return 0


def point_fields(td_type: str, params: Dict[str, Any],
                 used: frozenset = frozenset()) -> Tuple[Dict[str, Field], List[str]]:
    """The fields one point has under these operator parameters, in TouchDesigner's order,
    and the names of attributes whose storage is not known. ``used``: the field names and
    value names the design gives; they decide where a setting cannot be judged."""
    low = {str(k).lower(): _plain(v) for k, v in (params or {}).items()}
    line = td_type == "POP:line"

    def on(code, values=_TOGGLE, default=False):
        text = low.get(code, "").lower()
        return default if not text else values.get(text)       # None = cannot be judged

    tangents = on("interpmethod", _TANGENT)
    show = {"divs": on("divmethod", _DIVIDED)
            if low.get("output", "").lower() != "ctrlpoints" else False,
            "linebreak": on("multiplelinestrips"), "weight": on("enableweights"),
            "method": on("interpmethodpersegment"),
            "taninconstraint": tangents, "tanin": tangents, "tanout": tangents}
    show = {n: line and s for n, s in show.items()}
    show["pos"] = td_type != "POP:point" or on("createp", default=True)
    fields = {n: f for n, f in _FIXED.items()
              if show[n] or (show[n] is None and used & {n, *(n + s for s in f.suffixes)})}
    unknown = []
    for i in sorted({int(m.group(1)) for m in (re.match(r"attr(\d+)", k) for k in low) if m}):
        name = low.get(f"attr{i}name", "").lower() or "custom"
        if name in _ATTRIBUTES:
            fields.setdefault(name, _ATTRIBUTES[name])
            continue
        custom = low.get(f"attr{i}customname", "").lower() if name == "custom" else name
        if not custom:
            continue
        kind = low.get(f"attr{i}type", "").lower() or "float"
        size = low.get(f"attr{i}numcomps", "") or "1"
        if name != "custom" or kind not in ("float", "double", "int", "uint") \
                or size not in _123:
            unknown.append(custom)
            continue
        n = int(size)
        defaults = [_number(low.get(f"attr{i}value{c}")) if line else 0 for c in range(n)]
        fields.setdefault(custom, Field(
            235933697 + 256 * n + (kind in ("int", "uint")), custom.capitalize(),
            _123[:n] if n > 1 else [""], defaults))
    return fields, unknown


def is_item(td_type: str, code) -> bool:
    """Whether a parameter name belongs to this operator's list."""
    base = "pt" if td_type in POINT_POPS else "lay" if td_type == "TOP:layermix" else None
    return bool(base) and re.match(rf"{base}(\d|$)", str(code), re.I) is not None


def take(td_type: str, params: Dict[str, Any], owner: str):
    """Split the list items off an operator's parameters.

    -> (cparm text or None, the other parameters, [(code, value)], errors, warnings).
    Values are as the design gave them. A whole point may be a list (`pt0pos: [1, 2, 3]`),
    and the bare list name with a number (`pt: 3`) asks for at least that many items."""
    if not params or not any(is_item(td_type, c) for c in params):
        return None, params, [], [], []
    layers = td_type == "TOP:layermix"
    base = "lay" if layers else "pt"
    what = "layer" if layers else "point"
    rest, got, errors, warnings, count = {}, {}, [], [], 0
    used = frozenset(re.sub(rf"^{base}\d*", "", str(c).lower()) for c in params
                     if is_item(td_type, c))
    fields, unknown = (_LAYER, []) if layers else point_fields(td_type, params, used)
    # every value name one item can have -> (field, name end); None = the whole field
    ends = {}
    for f, spec in fields.items():
        for s in spec.suffixes:
            if f + s in ends:
                errors.append(f"'{owner}': the attributes '{ends[f + s][0]}' and '{f}' of its "
                              f"points would both use the parameter {base}0{f + s}; rename one.")
            ends[f + s] = (f, s)
    for f in fields:
        ends.setdefault(f, (f, None))
    guess = any(re.match(r"attr\d", str(k), re.I) and _plain(v) == _EXPRESSION
                for k, v in params.items())

    def give(item, field, suffix, value, code):
        if (item, field, suffix) in got:
            errors.append(f"'{owner}': {base}{item}{field}{suffix} is given twice "
                          f"(again by '{code}').")
        got[(item, field, suffix)] = value

    for code, value in params.items():
        if not is_item(td_type, code):
            rest[code] = value
            continue
        m = re.match(rf"{base}(\d*)(.*)$", str(code), re.I | re.S)
        inner = value.get("value") if isinstance(value, dict) and not (
            value.get("expr") or value.get("expression")) else value
        if not m.group(1):
            number = str(int(inner) if isinstance(inner, float) and inner.is_integer()
                         else inner).strip()
            if isinstance(inner, bool) or not number.isdecimal() \
                    or not 1 <= int(number) <= MAX_ITEMS:
                errors.append(f"'{owner}': '{code}' = {str(value)[:60]} is not a number of "
                              f"{what}s; write a whole number from 1 to {MAX_ITEMS}.")
            else:
                count = int(number)
            continue
        item, end = int(m.group(1)), m.group(2).lower()
        if item >= MAX_ITEMS:
            errors.append(f"'{owner}': '{code}' asks for {what} {item}; the builder writes at "
                          f"most {MAX_ITEMS}.")
            continue
        field, suffix = ends.get(end, (None, None))
        if field is None:
            known = next((f for f in _HOW if not layers and end in
                          [f] + [f + s for s in {**_FIXED, **_ATTRIBUTES}[f].suffixes]), None)
            if guess:
                why = ("an attribute setting of this operator is an expression, so the builder "
                       "cannot tell which fields a point has; write it as a plain value")
            elif known and (known != "pos" or td_type == "POP:point"):
                why = (f"a {what} of this operator has it only once the operator is set up for "
                       f"it: {_HOW[known]}")
            elif any(end.startswith(u) for u in unknown):
                why = (f"the builder does not know how TouchDesigner stores the attribute '{end}' "
                       f"with this name or type")
            else:
                why = (f"a {what} of this operator has no such field; it has "
                       + (", ".join(f"{base}{item}{e}" for e in ends) or "none"))
            warnings.append(f"'{owner}': '{code}' has no effect, it was left out: {why}.")
            continue
        spec = fields[field]
        if suffix is not None and not isinstance(inner, (list, tuple)):
            give(item, field, suffix, value, code)
        elif suffix in (None, "") and isinstance(inner, (list, tuple)) \
                and 0 < len(inner) <= len(spec.suffixes):
            for s, v in zip(spec.suffixes, inner):
                give(item, field, s, v, code)
        else:
            errors.append(
                f"'{owner}': '{code}' = {str(value)[:60]} cannot be read. Write "
                + " / ".join(f"{base}{item}{field}{s}" for s in spec.suffixes)
                + (f", or {base}{item}{field} with a list of up to {len(spec.suffixes)}."
                   if len(spec.suffixes) > 1 else "."))
    if not got and not count:
        return None, rest, [], errors, warnings
    if td_type == "POP:primitive" and _plain(
            {str(k).lower(): v for k, v in params.items()}.get("addpts")).lower() \
            not in ("on", "1", "true"):
        warnings.append(f"'{owner}': its points are written, but a Primitive POP makes them only "
                        f"while addpts is on.")
    # A new Line POP has two points, and TouchDesigner puts point i at (i, i, 0).
    is_line = td_type == "POP:line"
    items = max([count, 2 if is_line else 1] + [k[0] + 1 for k in got])

    def default(item, field, n):
        if is_line and field == "pos" and n < 2:
            return item
        return fields[field].defaults[n]

    values = [(f"{base}{i}{f}{s}", got.get((i, f, s), default(i, f, n)))
              for i in range(items) for f, spec in fields.items()
              for n, s in enumerate(spec.suffixes)]
    return cparm_text(base, fields), rest, values, errors, warnings


def cparm_text(base: str, fields: Dict[str, Field]) -> str:
    lines = ["?"] + _HEADS[base] + [f"{spec.line(name)} {n}" for n, (name, spec)
                                    in enumerate(fields.items(), 1)] + ["?"]
    return "\n".join(lines) + "\n"


def design_item_list_findings(builder_json, token_of: Callable[[dict], Optional[str]]):
    """td_validate's half: [("error" | "warning", message)] for every list in a builder-shape
    design, at any depth, in the builder's words. ``token_of(node)`` -> "POP:line", or None."""
    findings = []

    def walk(nodes):
        for node in nodes if isinstance(nodes, list) else []:
            if not isinstance(node, dict):
                continue
            params = {}        # merged as the builder does
            for key in ("params", "parameters"):
                params.update(node[key] if isinstance(node.get(key), dict) else {})
            if isinstance(node.get("expressions"), dict):
                params.update({k: {"expr": e} for k, e in node["expressions"].items()})
            if params and not node.get("palette"):
                name = str(node.get("name") or node.get("path") or "?")
                _c, _r, _v, errors, warnings = take(token_of(node) or "", params, name)
                findings.extend([("error", e) for e in errors]
                                + [("warning", w) for w in warnings])
            inner = node.get("network") if isinstance(node.get("network"), dict) else {}
            for key in ("operators", "containers"):
                walk(node.get(key) or inner.get(key))
            walk(node.get("children"))

    if isinstance(builder_json, dict):
        walk(builder_json.get("operators"))
        walk(builder_json.get("containers"))
    return findings
