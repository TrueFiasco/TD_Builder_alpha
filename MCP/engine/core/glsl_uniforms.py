"""GLSL `uniforms` on a design operator: the ONE place that decides what is valid.

`td_validate` (engine/validation/td_rules_validator.py) and the offline builder
(server_core/meta_agentic/execution/toe_builder_bridge.py) both call this module, so
the validator can never pass a `uniforms` value the builder then drops, zeroes or
renames. The shape of a value is judged without a KB (``check_uniforms``); which block a
uniform takes, and what an operator without `uniforms` has instead, asks it.

  ``check_uniforms``  the value of `uniforms`, entry by entry
  ``settle``          `uniforms` and the parameters beside them as one set (ticket 272)
  ``misplaced``       `uniforms` given under ``"parameters"``
  ``design_uniform_findings``  what td_validate says about all of it

Accepted forms (both write one Vectors-page slot per uniform, vec{N}name/value{x..w}):
  * dict form  {"uScale": 1.5, "uColor": [1, 0, 0, 1]}
               a value may also be {"value": 0, "expr": "absTime.seconds"}
  * list form  [{"name": "uTime", "value": 0, "expr": "absTime.seconds"}, ...]
               keys: name, value, expr (or expression), type
A value is a number or 1-4 numbers; an expression is a string (one per component as a
list, or a {"x"/"y"/"z"/"w": ...} dict). With a ``type`` one number alone fills the vector,
as vec3(1.0) does in GLSL; any other number of components than the type has is refused
(ticket 268). Anything else is refused with a message that names the operator, the bad
entry, and the right form.
"""

import ast
import json
import math
import re
from typing import Dict, List, NamedTuple, Tuple

from . import design as _design
from . import param_values as _values

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENTRY_KEYS = ("name", "value", "expr", "expression", "type")
_VALUE_KEYS = ("value", "expr", "expression", "type")
_COMPS = ("x", "y", "z", "w")
_FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP")

# The GLSL POP Vectors page `vec{N}type` menu (KB operators.json, GLSL POP), with the
# number of components each type holds. The GLSL TOP has no type menu: its four float
# fields are read as whatever the shader declares, so `type` is only checked there.
UNIFORM_TYPES = {
    "float": 1, "vec2": 2, "vec3": 3, "vec4": 4,
    "double": 1, "dvec2": 2, "dvec3": 3, "dvec4": 4,
    "int": 1, "ivec2": 2, "ivec3": 3, "ivec4": 4,
    "uint": 1, "uvec2": 2, "uvec3": 3, "uvec4": 4,
}

# Operators whose `uniforms` the builder writes, keyed (FAMILY, alnum type).
_HOSTS = {
    ("TOP", "glsl"): "TOP", ("TOP", "glslmulti"): "TOP",
    ("POP", "glsl"): "POP", ("POP", "glsladv"): "POP", ("POP", "glsladvanced"): "POP",
}

RIGHT_FORM = ('{"uScale": 1.5, "uColor": [1, 0, 0, 1]} or '
              '[{"name": "uTime", "value": 0, "expr": "absTime.seconds"}]')
_MAX_PROBLEMS = 5


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def uniform_host(op_type, family=None):
    """'TOP' or 'POP' when the builder writes this operator's `uniforms` onto its
    Vectors page (GLSL TOP, GLSL Multi TOP, GLSL POP, GLSL Advanced POP), else None.
    Takes a builder token ("TOP:glsl") or a design's type/family ("glslTOP", "glsl"+"TOP")."""
    t = str(op_type or "")
    fam = str(family or "").upper()
    if ":" in t:
        pre, t = t.split(":", 1)
        fam = fam or pre.upper()
    key = _alnum(t)
    if not fam:
        fam = next((f for f in _FAMILIES if key.endswith(f.lower()) and len(key) > len(f)), "")
    if fam and key.endswith(fam.lower()) and len(key) > len(fam):
        key = key[: -len(fam)]
    if not fam and key in ("glsl", "glslmulti"):
        fam = "TOP"  # the builder's type map: a bare "glsl"/"glslmulti" is the TOP
    return _HOSTS.get((fam, key))


def has_uniforms(uniforms) -> bool:
    """True when a design operator carries a non-empty `uniforms` value."""
    return uniforms not in (None, "", [], {})


def _show(entry) -> str:
    try:
        text = json.dumps(entry)
    except (TypeError, ValueError):
        text = repr(entry)
    return text if len(text) <= 100 else text[:97] + "..."


def _number(v):
    """A JSON number (or a numeric string / bool, which have one obvious meaning) as a
    number, else None."""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, str):
        try:
            v = float(v.strip())
        except ValueError:
            return None
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def _entries(uniforms, op_name):
    """The design value as [(shown, entry dict)], or raise _Bad for a wrong container."""
    if isinstance(uniforms, dict):
        if "name" in uniforms and set(uniforms) <= set(_ENTRY_KEYS):
            # A single list-form entry passed without its list: one obvious meaning.
            return [(_show(uniforms), dict(uniforms))]
        out = []
        for k, v in uniforms.items():
            if isinstance(v, dict) and v and set(v) <= set(_VALUE_KEYS):
                out.append((_show({k: v}), {"name": k, **v}))
            else:
                out.append((_show({k: v}), {"name": k, "value": v}))
        return out
    if isinstance(uniforms, list):
        return [(_show(u), u) for u in uniforms]
    raise _Bad(f"operator '{op_name}': `uniforms` is {_show(uniforms)}, not a dict or a list "
               f"of uniforms. Write it as {RIGHT_FORM}.")


class _Bad(Exception):
    pass


_SAMPLER = re.compile(r"[iu]?sampler\w*")
# noise1, ../noise1, project1/noise1; not 1/60
_PLACE = re.compile(r"(?=.*[A-Za-z_])(?:\w+|[\w.]*/[\w./]*)")
_PICTURE = re.compile(r".+\.(?:png|jpe?g|tiff?|exr|hdr|bmp|gif|mov|mp4)", re.I)


def _is_code(text) -> bool:
    """A text that is a Python expression to work out: absTime.seconds, 1/60, sin(x). Not a
    number, a list of numbers, a name, nor a GLSL constructor: vec3(1.0)."""
    if _values.is_expression(text):
        return True
    try:
        body = ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return False
    return not isinstance(body, (ast.Constant, ast.Tuple, ast.List, ast.Name)) and not (
        isinstance(body, ast.Call) and isinstance(body.func, ast.Name)
        and body.func.id in UNIFORM_TYPES)


def _texture_way(name, source, op_name, host) -> str:
    """Where a texture goes on an operator of ``host``, which is never `uniforms`."""
    if not isinstance(source, str) or not _PLACE.fullmatch(source) or _PICTURE.fullmatch(source):
        source = "moviefilein1"
    if host == "POP":
        return (f"a texture goes on the Samplers page: \"parameters\": {{\"sampler0name\": "
                f"\"{name}\", \"sampler0top\": \"{source}\"}}")
    return (f"a texture is no uniform of a GLSL TOP: wire it in, {{\"from\": \"{source}\", "
            f"\"to\": \"{op_name}\"}}, and read it in the shader as sTD2DInputs[0], the first "
            f"wire")


def _text_hint(name, text, op_name, host) -> str:
    """What to write in place of the text ``text``, given as the value of a uniform."""
    if _PLACE.fullmatch(text.strip()) or _PICTURE.fullmatch(text.strip()):
        return _texture_way(name, text.strip(), op_name, host)
    if _is_code(text):
        return (f"put an expression in 'expr': [{{\"name\": \"{name}\", \"value\": 0, "
                f"\"expr\": {json.dumps(text)}}}]")
    return (f"write the numbers themselves, up to four: {{\"{name}\": [1, 0, 0, 1]}} (an "
            f"expression goes in 'expr')")


def _components(shown, entry, op_name, host="TOP"):
    """(values, exprs) for one entry, or raise _Bad."""
    name = entry["name"]
    if isinstance(entry.get("type"), str) and _SAMPLER.fullmatch(entry["type"]):
        raise _Bad(f"operator '{op_name}': uniform {shown} is a texture, not a number; "
                   f"{_texture_way(name, entry.get('value'), op_name, host)}.")
    expr = entry.get("expr")
    alt = entry.get("expression")
    if expr not in (None, "") and alt not in (None, "") and expr != alt:
        raise _Bad(f"operator '{op_name}': uniform {shown} gives both 'expr' and 'expression' "
                   f"with different text. Keep one.")
    if expr in (None, ""):
        expr = alt

    value = entry.get("value")
    if value is None:
        values = []
    elif isinstance(value, (list, tuple)):
        values = [_number(v) for v in value]
        if not value or any(v is None for v in values) or len(value) > 4:
            why = ("has more than four components" if len(value) > 4
                   else "is not a list of 1 to 4 numbers")
            raise _Bad(f"operator '{op_name}': uniform '{name}' value {_show(value)} {why}. "
                       f"A uniform holds a number or up to four numbers, e.g. "
                       f"{{\"{name}\": [1, 0, 0, 1]}}.")
    else:
        n = _number(value)
        if n is None:
            hint = (_text_hint(name, value, op_name, host) if isinstance(value, str)
                    else f"write it as {RIGHT_FORM}")
            raise _Bad(f"operator '{op_name}': uniform {shown} has a value that is not a "
                       f"number; {hint}.")
        values = [n]

    exprs = []
    if isinstance(expr, str):
        exprs = [expr or None]
    elif isinstance(expr, (list, tuple)):
        if len(expr) > 4 or any(e is not None and not isinstance(e, str) for e in expr):
            raise _Bad(f"operator '{op_name}': uniform '{name}' expr {_show(expr)} must be a "
                       f"string, or a list of at most four strings (null to leave a component "
                       f"constant).")
        exprs = [e or None for e in expr]
    elif isinstance(expr, dict):
        bad = [k for k in expr if k not in _COMPS]
        if bad or any(e is not None and not isinstance(e, str) for e in expr.values()):
            raise _Bad(f"operator '{op_name}': uniform '{name}' expr {_show(expr)} must map "
                       f"components x, y, z, w to expression strings.")
        last = max((_COMPS.index(k) for k, e in expr.items() if e), default=-1)
        exprs = [expr.get(c) or None for c in _COMPS[: last + 1]]
    elif expr is not None:
        raise _Bad(f"operator '{op_name}': uniform '{name}' expr {_show(expr)} is not an "
                   f"expression string.")
    while exprs and exprs[-1] is None:
        exprs.pop()

    if not values and not exprs:
        raise _Bad(f"operator '{op_name}': uniform {shown} has no value. Give a number, up to "
                   f"four numbers, or an expression, e.g. {RIGHT_FORM}.")
    n = max(len(values), len(exprs))
    values = values + [0] * (n - len(values))
    exprs = exprs + [None] * (n - len(exprs))

    utype = entry.get("type")
    if utype is not None:
        size = UNIFORM_TYPES.get(utype) if isinstance(utype, str) else None
        if size is None:
            raise _Bad(f"operator '{op_name}': uniform '{name}' type {_show(utype)} is not one "
                       f"of {', '.join(UNIFORM_TYPES)}; leave 'type' out to infer it from the "
                       f"number of components.")
        if size < n:
            raise _Bad(f"operator '{op_name}': uniform '{name}' type '{utype}' holds {size} "
                       f"component(s) but the uniform gives {n}. Use a wider type or fewer "
                       f"components.")
        if n < size and n == 1 and not any(exprs):      # as vec3(1.0) in GLSL
            values, exprs = values * size, exprs * size
        elif n < size:
            each = ("an expression for each, null for one that stays a number: \"expr\": "
                    + json.dumps([e or None for e in exprs] + [None] * (size - n))
                    if any(exprs) else "one number, which fills them all")
            raise _Bad(f"operator '{op_name}': uniform '{name}' type '{utype}' holds {size} "
                       f"component(s) but the uniform gives {n}. Give {size} numbers, or "
                       f"{each}.")
    return values, exprs, utype


def check_uniforms(uniforms, op_name, host="TOP"):
    """Check a design operator's `uniforms` for an operator whose Vectors page the builder
    writes (``host``: ``uniform_host``'s answer). Returns (uniforms, problems): `uniforms` is a list of
    {"name", "values", "exprs", "type"} (values/exprs per component, 1-4 long; exprs hold
    None for a constant component; type None unless given) when `problems` is empty.
    `problems` is a list of messages, each naming the operator, the bad entry and the
    right form; the builder refuses the build with them, td_validate reports them."""
    if not has_uniforms(uniforms):
        return [], []
    try:
        entries = _entries(uniforms, op_name)
    except _Bad as e:
        return [], [str(e)]
    out, problems, seen = [], [], set()
    for shown, entry in entries:
        try:
            if not isinstance(entry, dict):
                raise _Bad(f"operator '{op_name}': uniforms entry {shown} is not a uniform. "
                           f"Write uniforms as {RIGHT_FORM}.")
            unknown = [k for k in entry if k not in _ENTRY_KEYS]
            if unknown or "name" not in entry:
                why = (f"unknown key(s) {', '.join(repr(k) for k in unknown)}" if unknown
                       else "no 'name'")
                raise _Bad(f"operator '{op_name}': uniforms entry {shown} is not understood "
                           f"({why}). Write uniforms as {RIGHT_FORM}.")
            name = entry["name"]
            if not isinstance(name, str) or not _IDENT.match(name):
                raise _Bad(f"operator '{op_name}': uniform name {_show(name)} in {shown} is not "
                           f"a GLSL identifier (letters, digits, '_', not starting with a "
                           f"digit).")
            if name in seen:
                raise _Bad(f"operator '{op_name}': uniform '{name}' is given twice. Keep one "
                           f"entry per uniform name.")
            seen.add(name)
            values, exprs, utype = _components(shown, entry, op_name, host)
            out.append({"name": name, "values": values, "exprs": exprs, "type": utype})
        except _Bad as e:
            problems.append(str(e))
            if len(problems) >= _MAX_PROBLEMS:
                break
    return (out if not problems else []), problems


class Settled(NamedTuple):
    """`uniforms` and the parameters beside them, as one set (``settle``)."""
    params: dict            # the parameters, a value given under a uniform's name in its block
    lines: List[tuple]      # (parameter, value, expression or None) the uniforms add to them
    adjusted: List[tuple]   # (a uniform's name in the parameters, the parameters it became)
    lost: List[str]         # one sentence for each value given twice, of which one is lost
    problems: List[str]     # one sentence for each value under a uniform's name no build reads


_FIELD = re.compile(r"vec(\d+)(name|type|value([xyzw]))")


def named_keys(uniforms, params, token) -> Dict[str, dict]:
    """{name: uniform} of the names in ``params`` that are a listed uniform's and no parameter
    of the operator: the design means that uniform (ticket 272). ``npasses`` beside a uniform
    of that name stays the parameter. ``uniforms`` as ``check_uniforms`` returns them."""
    from . import param_names
    by_name = {u["name"]: u for u in uniforms}
    asked = [k for k in params if k in by_name]
    if not asked:
        return {}
    codes = param_names.codes_given(params, token)
    try:
        listed = param_names.codes_of(token)
    except (OSError, ValueError):       # no KB to ask: the uniform is what the design lists
        listed = {}
    return {k: by_name[k] for k in asked if codes[k] not in listed}


def design_names(raw, params, token) -> set:
    """``named_keys`` for an operator of a design (``raw``), as a set of names."""
    host = uniform_host(token)
    if not host or not params or not has_uniforms(raw.get("uniforms")):
        return set()
    return set(named_keys(check_uniforms(raw["uniforms"], "", host)[0], params, token))


def _entry_of(name, given) -> dict:
    """A value given under a uniform's name among the parameters, as an entry of `uniforms`."""
    one = given if isinstance(given, (list, tuple)) else [given]
    values, exprs = [], []
    for v in one:
        expr = None
        if _values.is_raw(v):
            v = _values.plain(v)
        elif isinstance(v, dict):
            expr, mode = v.get("expr") or v.get("expression"), str(v.get("mode") or "").lower()
            v = v.get("value")
            if not expr and mode.startswith("expr") and isinstance(v, str):
                expr, v = v, 0
        elif isinstance(v, str) and _values.is_expression(v):
            expr, v = v, 0
        values.append(0 if expr and v is None else v)
        exprs.append(expr)
    if not isinstance(given, (list, tuple)):    # {"expr": [...]} keeps its own list
        return {"name": name, "value": values[0], **({"expr": exprs[0]} if exprs[0] else {})}
    return {"name": name, "value": values, **({"expr": exprs} if any(exprs) else {})}


def _fields_given(params, token, op_type, op_name) -> Dict[str, tuple]:
    """{vec0valuex: (the name the design gives it under, value, expression or None)} of the
    uniform fields in ``params``, as the build writes them."""
    from . import menu_values as menus
    out: Dict[str, tuple] = {}
    try:
        walked = list(menus.entries(params, token, op_type, op_name, strict=False))
    except OSError:                             # no KB to ask: each name is what it says
        walked = list(menus.entries(params, token, op_type, op_name, strict=False,
                                    resolve=lambda _type, _family, name: name))
    for entry in walked:
        names = menus.component_names(entry.given, entry.value, token)
        if entry.kind in (menus.STEP, menus.RAW):
            each = [(entry.written, entry.value, entry.expression)]
        elif entry.kind == menus.PARTS:
            each = [(code, entry.value, entry.expression) for code in entry.names]
        elif names:                             # a list the build splits
            each = []
            for code, value in zip(names, entry.value):
                try:
                    value, expr, promote = _values.value_and_expr(op_name, code, value)
                except ValueError:          # the build refuses it
                    continue
                if promote and isinstance(value, str) and _values.is_expression(value, code):
                    value, expr = 0, value
                each.append((code, value, expr))
        else:
            continue
        out.update((str(code).lower(), (entry.given, value, expr))
                   for code, value, expr in each if _FIELD.fullmatch(str(code).lower()))
    return out


def _same(value, expr, other, other_expr) -> bool:
    if expr or other_expr:
        return expr == other_expr
    a, b = _number(value), _number(other)
    return a == b if a is not None and b is not None else str(value) == str(other)


def settle(uniforms, params, token, op_type, op_name) -> Settled:
    """One set out of the three places a design describes a uniform in (ticket 272): its
    `uniforms` (``check_uniforms``'s list), the fields of the Vectors page among the
    parameters (``vec0name``, ``vec0valuex``) and a parameter or an expression under the
    uniform's own name (``"expressions": {"uTime": "absTime.seconds"}``).

    A uniform takes the block whose ``vecNname`` gives its name; every other one the first
    block with no name, so a value for ``vec0valuex`` alone belongs to the uniform that ends
    up there. What the parameters give counts before what `uniforms` gives, since an
    expression can only be given apart in the first way; a number that loses to another
    value is named in ``lost``, but not one beside an expression, which only holds its place.
    Nobody's dictionary is changed."""
    host = uniform_host(token)
    if not uniforms or not host:
        return Settled(params, [], [], [], [])
    keys = named_keys(uniforms, params, token)
    plain = {k: v for k, v in params.items() if k not in keys}
    given = _fields_given(plain, token, op_type, op_name)

    # 1. the block of each uniform
    names, taken = {}, set()
    for code, (_given_as, value, expr) in given.items():
        block, field = _FIELD.fullmatch(code).group(1, 2)
        if field == "name" and (expr or str(value).strip()):
            taken.add(int(block))
            if not expr:
                names.setdefault(str(value), int(block))
    blocks, free = {}, 0
    for uni in uniforms:
        if uni["name"] in names:
            blocks[uni["name"]] = names[uni["name"]]
            continue
        while free in taken:
            free += 1
        blocks[uni["name"]] = free
        taken.add(free)

    # An empty name names nothing: the uniform's own goes there.
    unnamed = {f"vec{n}name" for n in blocks.values()} - {f"vec{n}name" for n in names.values()}
    dropped = {given.pop(code)[0] for code in unnamed & set(given)}

    # 2. a value under a uniform's name, in the fields of its block
    lost, problems, adjusted, out = {}, [], [], {}

    def lose(uni, value, expr, code, kept_as, kept, kept_expr, place="uniforms"):
        lost.setdefault((uni["name"], place, kept_as), []).append(
            (code, _show(expr or value), _show(kept_expr or kept)))

    for key, value in params.items():
        uni = keys.get(key)
        if uni is None:
            if key not in dropped:
                out[key] = value
            continue
        entry = _entry_of(key, value)
        if uni["type"]:
            entry["type"] = uni["type"]
        try:
            values, exprs, _type = _components(_show({key: value}), entry, op_name, host)
        except _Bad as e:
            problems.append(str(e))
            continue
        became = []
        for i, (one, expr) in enumerate(zip(values, exprs)):
            if any(exprs) and not expr and not isinstance(value, (list, tuple)):
                continue                # only the components an expression was given for
            code = f"vec{blocks[key]}value{_COMPS[i]}"
            if code in given:           # its field is given too: that is the parameter
                if not _same(one, expr, *given[code][1:]):
                    lose(uni, one, expr, code, *given[code], place=key)
                continue
            if expr and not one and i < len(uni["values"]):
                one = uni["values"][i]
            given[code] = (key, one, expr)
            out[code] = {"expr": expr, "value": one} if expr else one
            became.append(code)
        if became:
            adjusted.append((key, became))

    # 3. what is left for each uniform to say itself
    lines = []
    for uni in uniforms:
        block, values, exprs = f"vec{blocks[uni['name']]}", uni["values"], uni["exprs"]
        size = max([len(values)] + [i + 1 for i, c in enumerate(_COMPS)
                                    if f"{block}value{c}" in given])
        if f"{block}name" not in given:
            lines.append((f"{block}name", uni["name"], None))
        if host == "POP" and f"{block}type" not in given:
            lines.append((f"{block}type", uni["type"] or _TYPE_OF[size], None))
        elif host == "POP" and uni["type"] and not _same(
                uni["type"], None, *given[f"{block}type"][1:]):
            lose(uni, uni["type"], None, f"{block}type", *given[f"{block}type"])
        for i in range(4 if host == "TOP" else size):
            code = f"{block}value{_COMPS[i]}"
            value, expr = (values[i], exprs[i]) if i < len(values) else (0, None)
            if code not in given:
                lines.append((code, value, expr))
            elif i < len(values) and not _same(value, expr, *given[code][1:]) and not (
                    not expr and (given[code][2] or (not value and any(exprs)))):
                lose(uni, value, expr, code, *given[code])
    return Settled(out, lines, adjusted, [_twice(op_name, *of, fields) for of, fields in
                                          lost.items()], problems)


def _twice(op_name, uniform, place, kept_as, fields) -> str:
    """The sentence for a uniform with two values: ``fields`` as (parameter, the value that is
    lost, the one that is written)."""
    codes, old, new = (", ".join(dict.fromkeys(part)) for part in zip(*fields))
    return (f"'{op_name}': the uniform {uniform} is given twice: {old} in \"{place}\" and {new} "
            f"under \"{kept_as}\"{'' if kept_as == codes else f' ({codes})'}. Only the second is "
            f"written. Give it in one place.")


# The type a GLSL POP declares a uniform with, by its number of components, when the design
# leaves it out.
_TYPE_OF = {1: "float", 2: "vec2", 3: "vec3", 4: "vec4"}


def _instead(token) -> str:
    """What an operator whose `uniforms` no build writes has for them, as sentences, from the
    KB's list of its parameters."""
    from . import param_names
    try:
        listed = param_names.codes_of(str(token or ""))
    except (OSError, ValueError):
        listed = {}
    if "vec0name" in listed:
        value = "vec0valuex" if "vec0valuex" in listed else "vec0value0"
        return (f"Set this operator's uniform parameters by name in `parameters` "
                f"(e.g. \"vec0name\", \"{value}\").")
    if listed and "glsl" not in str(token).lower():
        return ("This operator has no uniforms: set its own parameters, which "
                "get_operator_info lists.")
    return ("Set this operator's uniform parameters by name in `parameters`; "
            "get_operator_info lists them.")


def no_effect_message(op_name, op_type, token=None) -> str:
    """Warning for `uniforms` on an operator the builder does not write them for. ``token``:
    its build token where ``op_type`` is another word for it (a palette component)."""
    palette = str(op_type).startswith("palette ")
    return (f"operator '{op_name}' ({op_type}): `uniforms` has no effect here; the builder "
            f"writes uniforms only for a GLSL TOP, GLSL Multi TOP, GLSL POP or GLSL Advanced "
            f"POP. " + ("A palette component loads with its saved values; set them once the "
                        "file is open." if palette else _instead(token or op_type)))


def misplaced(op_name, token, given) -> str:
    """The sentence td_validate and the build refuse `uniforms` under ``"parameters"`` with
    (ticket 268): it is a field of the operator, and no parameter."""
    if uniform_host(token):
        shown = _show(given)
        shown = shown if len(shown) < 100 else "..."
        return (f"operator '{op_name}': \"uniforms\" is no parameter. It stands beside "
                f"\"name\", not under \"parameters\": {{\"name\": \"{op_name}\", "
                f"\"uniforms\": {shown}}}.")
    return f"operator '{op_name}' ({token}): \"uniforms\" is no parameter. {_instead(token)}"


def design_uniform_findings(builder_json, as_tox: bool = False):
    """td_validate's half: [(severity, message)] for every operator in a builder-shape
    design that carries `uniforms`, at any depth. "error" = the builder would refuse the
    build with this same message; "warning" = `uniforms` has no effect, or a value of them
    is given twice and lost (``settle``). The nodes are the
    ones the builder writes, each judged by the token it writes (core/design.py; ``as_tox``
    reads the ``"parent"`` form as the .tox builder does)."""
    findings = []
    for node in _design.read(builder_json, as_tox=as_tox).in_design_order():
        raw = node.raw
        if "uniforms" not in raw:
            continue
        name = str(raw.get("name") or raw.get("path") or "?")
        uniforms = raw.get("uniforms")
        host = None if raw.get("palette") else uniform_host(node.token)
        if host:
            from . import menu_values
            listed, problems = check_uniforms(uniforms, name, host)
            settled = settle(listed, node.params_or_none() or {}, node.token,
                             str(menu_values.design_type(node)), name)
            findings.extend(("error", p) for p in problems + settled.problems)
            findings.extend(("warning", said) for said in settled.lost)
        elif has_uniforms(uniforms):
            label = (f"palette '{raw['palette']}'" if raw.get("palette")
                     else node.token
                     or f"{raw.get('family') or ''}:{raw.get('type') or ''}".strip(":"))
            findings.append(("warning", no_effect_message(name, label)))
    return findings
