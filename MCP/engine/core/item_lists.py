"""Point lists (Line, Point and Primitive POP) and the layer list (Layer Mix TOP).

TouchDesigner keeps these lists the way it keeps custom parameters: a `.cparm` file beside
the operator defines the fields of one item, and the `.parm` file holds every item's values.
Without the `.cparm` TouchDesigner drops the values in silence and opens the operator with
its own default items. One rule set for the builder and td_validate.

A design that names no point and no layer gets no list, and needs none: TouchDesigner makes
the items of a new operator itself (two points on a Line POP, one layer on a Layer Mix TOP)
as soon as the loaded operator may cook. While cooking is off it reads without them, where
one made by script has them at once (2025.33550, ticket 102).

Which fields a point has follows from the operator's own settings: a colour needs an
attribute named `color`, a line break needs `multiplelinestrips`, and so on. A value for a
field the settings do not switch on cannot arrive, so it is a warning that names the setting.

GROUND TRUTH: from the operator's settings `point_fields` gives exactly the `.cparm` of the
1,639 Line, Point and Primitive POPs in the samples TouchDesigner 2025.33070 installs (3 of
them differ in one default that an expression sets there). What the samples lack (attribute
types, which settings go together) and the Layer Mix TOP were measured in 33070 itself, and
built points and layers were read back there. One thing changed since: from 2025.33550 on a
Line POP's point takes `attrNvalue` for the built-in attributes too (`_starting_value`), where
older builds, and so the samples, gave it a fixed value (ticket 163). `.cparm` must be packed
before `.parm` (the builders' file order does that).
"""
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import design as _design
from . import param_values as _values

MAX_ITEMS = 10000  # more is a typo in a number; a Grid or Point Generator POP makes many points
POINT_POPS = {"POP:line", "POP:point", "POP:primitive"}
_HEADS = {"pt": ["pages 1 Points", "202379544 pt Point Points 0"],
          "lay": ["pages 1 Layers", "202379544 lay Layer Layers 0"]}
_XYZ, _123 = ("x", "y", "z"), ("1", "2", "3", "4")


class Field:
    """One field of an item: the parameter name ends of its values, what a value is when the
    design leaves it out, and TouchDesigner's definition line without the order number at its
    end. ``initial``: those values where they differ from the definition's defaults."""

    def __init__(self, code, label, suffixes, defaults, base="pt", page="Points", menu="",
                 ranged="", initial=None):
        self.code, self.label = code, label
        self.suffixes, self.defaults = tuple(suffixes), tuple(initial or defaults)
        parts = ranged or " ".join(f'2 {d if isinstance(d, (int, float)) else 0} "" ""' for d in defaults)
        self.line = lambda name: f"{code} {base}:{base}0{name} {label} {parts} {page}{menu}"


_ONE_TO_TEN = '1 3 1 1 1 1 10 2 1 "" ""'
_FIXED = {
    "linebreak": Field(235933955, '"Line Break"', [""], ["off"]),
    "divs": Field(772804866, "Divisions", [""], [1], ranged=_ONE_TO_TEN),
    "pos": Field(235942657, "Position", _XYZ, [0, 0, 0]),
    "method": Field(235933967, "Method", [""], ["linear"], menu=(
        ' 4097 4 linear Linear cardinal "Cardinal (Interpolating)" bspline BSpline '
        'cubicbeziertang "Cubic Bezier With Tangents"')),
    "weight": Field(772804865, "Weight", [""], [1], ranged='1 3 0.0001 0.0001 1 1 10 2 1 "" ""'),
    "taninconstraint": Field(235933967, '"In Tangent Constraint"', [""], ["sym"],
                             ranged='2 1 "" ""',
                             menu=" 4097 3 none None sym Symmetric aligned Aligned"),
    "tanin": Field(235942657, '"Tangent In"', _XYZ, [-0.5, 0, 0]),
    "tanout": Field(235942657, '"Tangent Out"', _XYZ, [0.5, 0, 0]),
    "pointrepeat": Field(772804866, '"Point Repeat"', [""], [1], ranged=_ONE_TO_TEN),  # last
}
# What a point of a Point or Primitive POP holds; on a Line POP `_starting_value` decides.
_ATTRIBUTES = {
    "color": Field(235938817, "Color", "rgba", [1, 1, 1, 1]),
    "tex": Field(235934465, "Tex", _123[:3], [0, 0, 0]),
    "n": Field(235934465, "N", _123[:3], [0, 0, 1]),
    "pointscale": Field(235933953, "Pointscale", [""], [1]),
    "linewidth": Field(235933953, "Linewidth", [""], [1]),
}
# attribute type -> its number of components, None = attrNnumcomps says
_TYPES = {**dict.fromkeys(("float", "double", "int", "uint")), "dir": 3, "ddir": 3,
          **dict.fromkeys(("color", "dcolor", "quat", "dquat"), 4)}
_LAYER = {
    "top": Field(235933978, '"TOP / Bypass"', [""], [""], "lay", "Layers"),
    "bypass": Field(235933955, "Bypass", [""], ["off"], "lay", "Layers"),
}
# field -> what switches it on, for the warning
_HOW = {
    "divs": 'set divmethod to "defpersegment", with output "subdivlines"',
    "linebreak": "switch multiplelinestrips on",
    "weight": ('switch enableweights on, with interpmethod "cardinal", "bspline", "cubicbezier" '
               'or "quadraticbezier", or with interpmethodpersegment on'),
    "method": "switch interpmethodpersegment on",
    "pointrepeat": ('switch enablepointrepeat on, with interpmethod "bspline" or with '
                    'interpmethodpersegment on'),
    "pos": "switch createp on",
    **dict.fromkeys(("taninconstraint", "tanin", "tanout"), (
        'set interpmethod to "cubicbeziertang", or switch interpmethodpersegment and '
        'enabletangent on')),
    **{name: f'give it an attribute: attr0name "{name}"' for name in _ATTRIBUTES},
}


def _free_attribute(params, told=None) -> int:
    """The first attribute number neither the design uses (attr0name, attr1name, ...) nor
    the advice has given another missing attribute (``told``: field -> number). Two missing
    attributes get two numbers: one attribute holds one (ticket 251)."""
    used = {int(m.group(1)) for m in (re.match(r"attr(\d+)", str(k), re.I) for k in params)
            if m} | set((told or {}).values())
    return next(i for i in range(len(used) + 1) if i not in used)


def _how(field: str, params, told: dict) -> str:
    if field in _ATTRIBUTES:
        if field not in told:
            told[field] = _free_attribute(params, told)
        return f'give it an attribute: attr{told[field]}name "{field}"'
    return _HOW[field]


_EXPRESSION = "\0expression"
# the setting's value -> whether it switches a field on; any other value (an expression, a
# label) cannot be judged here, and the field then exists when the design uses it
_TOGGLE = {"on": True, "1": True, "true": True, "off": False, "0": False, "false": False}
_OUTPUT = {"subdivlines": True, "ctrlpoints": False}
_METHODS = ("linear", "cardinal", "bspline", "cubicbeziertang", "cubicbezier", "quadraticbezier")
_DIVIDED = {"defpersegment": True, **dict.fromkeys(
    ("none", "linestrip", "segment", "distseg"), False)}


def _plain(value) -> str:
    """A setting as text; _EXPRESSION when only TouchDesigner can say what it is."""
    value = _values.plain(value)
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


def _all(*parts):
    """`and` over True, False and None (cannot be judged)."""
    return False if False in parts else None if None in parts else True


def _any(*parts):
    return True if True in parts else None if None in parts else False


def _number(text):
    try:
        value = float(text)
        return int(value) if value.is_integer() else value
    except (TypeError, ValueError, OverflowError):
        return 0


_ATTRIBUTE_STARTS = (0, 0, 0, 1)      # attrNvalue0 to 3 of a new attribute


def _starting_value(low: Dict[str, str], i: int, size: int, colour=False) -> list:
    """The value a new point takes from attribute ``i``: its attrNvalue parameters, as the
    design sets them or as they start. The ``color`` attribute is multiplied by its alpha,
    also with premultcolor off: that decides what the geometry gets. Read in 2025.33550."""
    value = [_number(low[code]) if low.get(code) not in (None, "", _EXPRESSION) else start
             for code, start in ((f"attr{i}value{c}", _ATTRIBUTE_STARTS[c]) for c in range(size))]
    if colour:
        value[:3] = [_number(round(v * value[3], 9)) for v in value[:3]]
    return value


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

    def curve(*methods):
        return on("interpmethod", {m: m in methods for m in _METHODS}, "linear" in methods)

    each = on("interpmethodpersegment")          # every segment has a curve type of its own
    tangents = _any(_all(each, on("enabletangent")),
                    _all(None if each is None else not each, curve("cubicbeziertang")))
    show = {"linebreak": on("multiplelinestrips"),
            "divs": _all(on("divmethod", _DIVIDED), on("output", _OUTPUT, True)),
            "method": each,
            "weight": _all(on("enableweights"), _any(each, curve(
                "cardinal", "bspline", "cubicbezier", "quadraticbezier"))),
            "taninconstraint": tangents, "tanin": tangents, "tanout": tangents,
            "pointrepeat": _all(on("enablepointrepeat"), _any(each, curve("bspline")))}
    show = {n: line and state for n, state in show.items()}
    show["pos"] = td_type != "POP:point" or on("createp", default=True)
    fields = {n: f for n, f in _FIXED.items()
              if show[n] or (show[n] is None and used & {n, *(n + s for s in f.suffixes)})}
    last = fields.pop("pointrepeat", None)
    unknown = []
    for i in sorted({int(m.group(1)) for m in (re.match(r"attr(\d+)", k) for k in low) if m}):
        name = low.get(f"attr{i}name", "").lower() or "custom"
        if name in _ATTRIBUTES:
            field = _ATTRIBUTES[name]
            if line:
                field = Field(field.code, field.label, field.suffixes, _starting_value(
                    low, i, len(field.suffixes), name == "color"))
            fields.setdefault(name, field)
            continue
        custom = low.get(f"attr{i}customname", "").lower() if name == "custom" else name
        if not custom:
            continue
        kind = low.get(f"attr{i}type", "").lower() or "float"
        size = str(_TYPES.get(kind) or low.get(f"attr{i}numcomps", "") or 1)
        if name != "custom" or kind not in _TYPES or size not in _123:
            unknown.append(custom)
            continue
        # A new point takes the value of its custom attribute (measured; a Point POP has no
        # such setting). A Line POP's definition holds it as well.
        n = int(size)
        value = [0] * n if td_type == "POP:point" else _starting_value(low, i, n)
        fields.setdefault(custom, Field(
            235933697 + 256 * n + (kind in ("int", "uint")), custom.capitalize(),
            _123[:n] if n > 1 else [""], value if line else [0] * n, initial=value))
    if last:
        fields.pop("pointrepeat", None)
        fields["pointrepeat"] = last
    return fields, unknown


def _taken_names(params, fields) -> List[str]:
    """Custom attributes named like a field the points already have for another setting."""
    low = {str(k).lower(): _plain(v) for k, v in params.items()}
    names = [v.lower() for k, v in low.items() if re.fullmatch(r"attr\d+customname", k)
             and (low.get(k[:-len("customname")] + "name", "").lower() or "custom") == "custom"]
    return [n for n in names if n in _FIXED and fields.get(n) is _FIXED[n]]


def is_item(td_type: str, code) -> bool:
    """Whether a parameter name belongs to this operator's list."""
    base = "pt" if td_type in POINT_POPS else "lay" if td_type == "TOP:layermix" else None
    return bool(base) and re.match(rf"{base}(\d|$)", str(code), re.I) is not None


def _used(td_type: str, params, base: str) -> frozenset:
    """The field names and value names the design gives its items (``point_fields``)."""
    return frozenset(re.sub(rf"^{base}\d*", "", str(c).lower()) for c in params
                     if is_item(td_type, c))


def takes_number(td_type: str, params: Dict[str, Any], code) -> bool:
    """Whether the value ``code`` of an item (``pt3posx``) takes a number under these
    operator parameters: a position, a weight, a component of an attribute; not a toggle,
    a menu, nor a layer's TOP (ticket 259). Asked of the fields themselves, since the KB
    lists the first points only."""
    m = re.match(r"pt\d+(.*)$", str(code), re.I | re.S)
    if td_type not in POINT_POPS or m is None:
        return False
    fields, _unknown = point_fields(td_type, params, _used(td_type, params, "pt"))
    end = m.group(1).lower()
    return any(f + s == end and type(d) in (int, float)
               for f, spec in fields.items() for s, d in zip(spec.suffixes, spec.defaults))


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
    fields, unknown = (_LAYER, []) if layers else point_fields(td_type, params,
                                                               _used(td_type, params, base))
    for name in [] if layers else _taken_names(params, fields):
        errors.append(f"'{owner}': its attribute '{name}' and a setting of its points would both "
                      f"use the parameter pt0{name}; rename the attribute.")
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
    told: dict = {}       # a missing attribute -> the number the advice gave it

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
        inner = _values.plain(value)
        if isinstance(inner, dict) and not (inner.get("expr") or inner.get("expression")):
            inner = inner.get("value")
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
            elif known in _FIXED and known != "pos" and td_type != "POP:line":
                why = "only the points of a Line POP have it"
            elif known and (known != "pos" or td_type == "POP:point"):
                why = (f"a {what} of this operator has it only once the operator is set up for "
                       f"it: {_how(known, params, told)}")
            elif any(end.startswith(u) for u in unknown):
                why = (f"the builder does not know how TouchDesigner stores the attribute '{end}' "
                       f"with this name or type")
            elif layers:
                why = (f"the build writes only {base}{item}top and {base}{item}bypass of a layer. "
                       f"Its other fields (opacity, place, scale) come with a switch of the "
                       f"operator such as enableopac, and the build does not know their names: "
                       f"set them once the file is open")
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


def same_field(owner: str, label: str, code: str) -> str:
    """The refusal of a field given under its label ("Position") and under its name."""
    return f"'{owner}': '{label}' and '{code}' are the same parameter; give it once."


def cparm_text(base: str, fields: Dict[str, Field]) -> str:
    lines = ["?"] + _HEADS[base] + [f"{spec.line(name)} {n}" for n, (name, spec)
                                    in enumerate(fields.items(), 1)] + ["?"]
    return "\n".join(lines) + "\n"


def design_item_list_findings(builder_json,
                              token_of: Optional[Callable[[dict], Optional[str]]] = None):
    """td_validate's half: [("error" | "warning", message)] for every list in a builder-shape
    design, at any depth, in the builder's words. The nodes are the ones the builder
    writes, each with the parameters it merges and the token it writes (core/design.py).
    ``token_of(node)`` -> "POP:line" or None, when given, stands in for the token."""
    from .param_names import item_list_names        # which asks this module for the fields
    findings = []
    for node in _design.read(builder_json).in_design_order():
        params = node.params_or_none()     # None: the build refuses the node itself
        if params and not node.is_palette:
            name = str(node.raw.get("name") or node.raw.get("path") or "?")
            token = (token_of(node.raw) if token_of else node.token) or ""
            try:
                params, twice = item_list_names(token, params)
            except OSError:                       # no KB to look a label up in
                twice = None
            if twice:
                findings.append(("error", same_field(name, *twice)))
                continue
            _c, _r, _v, errors, warnings = take(token, params, name)
            findings.extend([("error", e) for e in errors]
                            + [("warning", w) for w in warnings])
    return findings
