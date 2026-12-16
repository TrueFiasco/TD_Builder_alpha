"""Point lists (Line, Point and Primitive POP) and the layer list (Layer Mix TOP).

TouchDesigner keeps these lists the way it keeps custom parameters: a `.cparm` file beside
the operator defines the fields of one item, and the `.parm` file holds every item's values.
Without the `.cparm` TouchDesigner drops the values in silence and opens the operator with
its own default items.

GROUND TRUTH: all 1,639 Line, Point and Primitive POPs in the samples TouchDesigner
2025.33070 installs carry that `.cparm`; the Layer Mix TOP was saved from 33070. Built this
way, the values were read back in 33070. `.cparm` must be packed before `.parm` (the
builders' file order does that).
"""
import re

_NUM, _ONE = '2 0 "" ""', '2 1 "" ""'
# field -> (component suffixes, default, TouchDesigner's definition line without its order)
_POINT_FIELDS = {
    "linebreak": (("",), "off", f'235933955 pt:pt0linebreak "Line Break" {_NUM} Points'),
    "pos": (("x", "y", "z"), 0, "235942657 pt:pt0pos Position " + " ".join([_NUM] * 3) + " Points"),
    "color": (("r", "g", "b", "a"), 1,
              "235938817 pt:pt0color Color " + " ".join([_ONE] * 4) + " Points"),
}
_LAYER_FIELDS = {
    "top": (("",), "", f'235933978 lay:lay0top "TOP / Bypass" {_NUM} Layers'),
    "bypass": (("",), "off", f"235933955 lay:lay0bypass Bypass {_NUM} Layers"),
}
# builder token -> (list name, first lines of the .cparm, fields, fields always defined)
_POINTS = ("pt", ["pages 1 Points", "202379544 pt Point Points 0"], _POINT_FIELDS, ("pos",))
LISTS = {
    "POP:line": _POINTS, "POP:point": _POINTS, "POP:primitive": _POINTS,
    "TOP:layermix": ("lay", ["pages 1 Layers", "202379544 lay Layer Layers 0"], _LAYER_FIELDS,
                     ("top", "bypass")),
}


def take(td_type, params, owner):
    """Split the list items off an operator's parameters.

    -> (cparm text or None, the other parameters, [(code, value)], problems). Values are as
    the design gave them; a whole point may be a list (`pt0pos: [1, 2, 3]`), and the bare
    list name with a number (`pt: 3`) asks for that many items."""
    spec = LISTS.get(td_type)
    if not spec or not params:
        return None, params, [], []
    base, head, fields, always = spec
    item = re.compile(rf"{base}(\d+)({'|'.join(fields)})(.*)$", re.I)
    rest, got, problems, count = {}, {}, [], 0
    for code, value in params.items():
        m = item.match(str(code))
        if not m:
            if str(code).lower() == base:
                try:
                    count = int(value)
                    continue
                except (TypeError, ValueError):
                    pass
            rest[code] = value
            continue
        field = m.group(2).lower()
        suffixes, suffix = fields[field][0], m.group(3).lower()
        inner = value.get("value") if isinstance(value, dict) and not (
            value.get("expr") or value.get("expression")) else value
        if suffix in suffixes:
            parts = {suffix: value}
        elif not suffix and isinstance(inner, (list, tuple)) and 0 < len(inner) <= len(suffixes):
            parts = dict(zip(suffixes, inner))
        else:
            problems.append(
                f"'{owner}': '{code}' = {str(value)[:60]} cannot be read. Write "
                + " / ".join(f"{base}{m.group(1)}{field}{s}" for s in suffixes)
                + (" or one list for all of them." if len(suffixes) > 1 else "."))
            continue
        for s, v in parts.items():
            got[(int(m.group(1)), field, s)] = v
    if not got and not count:
        return None, rest, [], problems
    used = [f for f in fields if f in always or any(k[1] == f for k in got)]
    items = max([count] + [k[0] + 1 for k in got])
    values = [(f"{base}{i}{f}{s}", got.get((i, f, s), fields[f][1]))
              for i in range(items) for f in used for s in fields[f][0]]
    lines = ["?"] + head + [f"{fields[f][2]} {n}" for n, f in enumerate(used, 1)] + ["?"]
    return "\n".join(lines) + "\n", rest, values, problems
