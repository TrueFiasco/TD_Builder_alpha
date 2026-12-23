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
them differ in one default that an expression sets there). What the samples lack (attribute
types, which settings go together) and the Layer Mix TOP were measured in 33070 itself, and
built points and layers were read back there. `.cparm` must be packed before `.parm` (the
builders' file order does that).

A design that names no item gets the list a new operator starts with (`starting`), where
the KB in use says how many blocks that is. Read one call after the operator was made, an
operator made by script had those blocks and one loaded from a built file that left the
list out had none (ticket 102; measured on TouchDesigner 2025.33550, ticket 92).
"""
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import design as _design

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
# The settings of a Layer Mix TOP that give each layer fields `_LAYER` does not hold ("Adds
# translation parameters to each layer"): the eight toggles when on, `scalemode` at any
# word but "off", and three menus at the word that makes the setting one per layer.
_LAYER_TOGGLES = frozenset(("enablecrop", "enablejust", "enabler", "enablet", "enablep",
                            "enableopac", "enablebright", "enablelevels"))
_PER_LAYER = {"prefit": "prefitperlayer", "extend": "extperlayer", "operand": "opperlayer"}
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
            fields.setdefault(name, _ATTRIBUTES[name])
            continue
        custom = low.get(f"attr{i}customname", "").lower() if name == "custom" else name
        if not custom:
            continue
        kind = low.get(f"attr{i}type", "").lower() or "float"
        size = str(_TYPES.get(kind) or low.get(f"attr{i}numcomps", "") or 1)
        if name != "custom" or kind not in _TYPES or size not in _123:
            unknown.append(custom)
            continue
        # A new point takes the value of its custom attribute (measured; the attributes in
        # _ATTRIBUTES keep their own defaults, and a Point POP has no such setting). A Line
        # POP's definition holds it as well.
        n = int(size)
        value = [0 if td_type == "POP:point" else _number(low.get(f"attr{i}value{c}"))
                 for c in range(n)]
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
            elif known in _FIXED and known != "pos" and td_type != "POP:line":
                why = "only the points of a Line POP have it"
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


def _only_the_layer_fields(params) -> bool:
    """Whether every layer of a Layer Mix TOP with these settings has the fields of
    `_LAYER` and no other. False as well where that cannot be judged here: a setting that
    is an expression, a number or a label."""
    for code, value in params.items():
        code, text = str(code), _plain(value).lower()
        if re.search(r"[A-Z /]", code):
            return False                # a setting by its label: it may be one of these
        if code in _LAYER_TOGGLES:
            if _TOGGLE.get(text) is not False:
                return False
        elif code == "scalemode":
            if text != "off":
                return False
        elif code in _PER_LAYER:
            if not re.fullmatch(r"[a-z][a-z0-9]*", text) or text == _PER_LAYER[code]:
                return False
    return True


# every name a design could use for a field of a point: with all of them "used",
# point_fields() also gives the fields whose setting cannot be judged
_EVERY_NAME = frozenset(n + s for n, f in _FIXED.items() for s in ("", *f.suffixes))


def starting(td_type: str, params: Optional[Dict[str, Any]], blocks: Optional[Dict[str, int]],
             values: Optional[Dict[str, Any]] = None
             ) -> Tuple[Optional[str], List[Tuple[str, Any]]]:
    """The list of an operator whose design names no item, as a new operator has it.

    ``blocks``  how many blocks each sequence of a new operator has ({"pt": 2})
    ``values``  where a field of a block starts when that is not the default of its
                definition ({"pt1posx": 1.0}); None for a field no line can carry
    Both are measurements and are handed in (core/starting_values.py reads them from the
    KB in use): this module knows the fields of an item, never how many items are new.

    -> (.cparm text, [(code, value)]) as take() gives them, or (None, []) where nothing
    is written: the operator has no such list, the measurement names no block of it, or
    the fields cannot be told for certain from ``params`` (a setting that is an expression
    or a label, an attribute whose storage is not known, a name used twice, a field that
    starts at no plain value, a Layer Mix TOP whose settings give a layer more fields than
    `_LAYER` holds). The file is then as it was before the list was written, and the list
    is TouchDesigner's to make."""
    layers = td_type == "TOP:layermix"
    base = "lay" if layers else "pt" if td_type in POINT_POPS else None
    count = (blocks or {}).get(base) if base else None
    if type(count) is not int or not 1 <= count <= MAX_ITEMS:
        return None, []
    params = params or {}
    if any(is_item(td_type, c) for c in params):
        return None, []                 # the design's own list: take() writes it
    if layers:
        if not _only_the_layer_fields(params):
            return None, []             # its layers have fields this module does not hold
        fields = _LAYER
    else:
        if any(re.search(r"[A-Z /]", str(c)) for c in params) \
                or any(re.match(r"attr\d", str(k), re.I) and _plain(v) == _EXPRESSION
                       for k, v in params.items()):
            return None, []             # a setting by its label, or one only TouchDesigner knows
        fields, unknown = point_fields(td_type, params)
        ends = [f + s for f, spec in fields.items() for s in spec.suffixes]
        if unknown or _taken_names(params, fields) or len(ends) != len(set(ends)) \
                or fields.keys() != point_fields(td_type, params, _EVERY_NAME)[0].keys():
            return None, []
    starts = {str(k).lower(): v for k, v in (values or {}).items()}
    out = []
    for item in range(count):
        for name, spec in fields.items():
            for n, end in enumerate(spec.suffixes):
                code = f"{base}{item}{name}{end}"
                value = starts[code] if code in starts else spec.defaults[n]
                if value is None:
                    return None, []
                out.append((code, value))
    return (cparm_text(base, fields), out) if out else (None, [])


def cparm_text(base: str, fields: Dict[str, Field]) -> str:
    lines = ["?"] + _HEADS[base] + [f"{spec.line(name)} {n}" for n, (name, spec)
                                    in enumerate(fields.items(), 1)] + ["?"]
    return "\n".join(lines) + "\n"


def design_item_list_findings(builder_json,
                              token_of: Optional[Callable[[dict], Optional[str]]] = None,
                              as_tox: bool = False):
    """td_validate's half: [("error" | "warning", message)] for every list in a builder-shape
    design, at any depth, in the builder's words. The nodes are the ones the builder
    writes, each with the parameters it merges and the token it writes (core/design.py;
    ``as_tox`` reads the ``"parent"`` form as the .tox builder does). ``token_of(node)``
    -> "POP:line" or None, when given, stands in for the token."""
    findings = []
    for node in _design.read(builder_json, as_tox=as_tox).in_design_order():
        params = node.params_or_none()     # None: the build refuses the node itself
        if params and not node.is_palette:
            name = str(node.raw.get("name") or node.raw.get("path") or "?")
            token = token_of(node.raw) if token_of else node.token
            _c, _r, _v, errors, warnings = take(token or "", params, name)
            findings.extend([("error", e) for e in errors]
                            + [("warning", w) for w in warnings])
    return findings
