"""GLSL `uniforms` on a design operator: the ONE place that decides what is valid.

`td_validate` (engine/validation/td_rules_validator.py) and the offline builder
(server_core/meta_agentic/execution/toe_builder_bridge.py) both call this module, so
the validator can never pass a `uniforms` value the builder then drops, zeroes or
renames. Pure: no imports beyond the standard library, no KB reads.

Accepted forms (both write one Vectors-page slot per uniform, vec{N}name/value{x..w}):
  * dict form  {"uScale": 1.5, "uColor": [1, 0, 0, 1]}
               a value may also be {"value": 0, "expr": "absTime.seconds"}
  * list form  [{"name": "uTime", "value": 0, "expr": "absTime.seconds"}, ...]
               keys: name, value, expr (or expression), type; its value may be an
               object as in the dict form (ticket 251)
A value is a number or 1-4 numbers; an expression is a string (one per component as a
list, or a {"x"/"y"/"z"/"w": ...} dict). Anything else is refused with a message that
names the operator, the bad entry, and the right form.
"""

import json
import math
import re

from . import design as _design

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
        return [(_show(u), _opened(u, op_name)) for u in uniforms]
    raise _Bad(f"operator '{op_name}': `uniforms` is {_show(uniforms)}, not a dict or a list "
               f"of uniforms. Write it as {RIGHT_FORM}.")


class _Bad(Exception):
    pass


def _opened(entry, op_name):
    """A list entry whose value is an object of the dict form ({"value": {"expr": ...}}),
    with that object's keys beside its name, as the dict form reads it (ticket 251). A key
    given inside and beside the object with another value is refused."""
    inner = entry.get("value") if isinstance(entry, dict) else None
    if not (isinstance(inner, dict) and inner and set(inner) <= set(_VALUE_KEYS)):
        return entry
    out = {k: v for k, v in entry.items() if k != "value"}
    for key, value in inner.items():
        if out.get(key) not in (None, "") and out[key] != value:
            raise _Bad(f"operator '{op_name}': uniform {_show(entry)} gives '{key}' inside "
                       f"its value and beside it, with another value. Give it once.")
        out[key] = value
    return out


def _components(shown, entry, op_name):
    """(values, exprs) for one entry, or raise _Bad."""
    name = entry["name"]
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
            hint = (f"put an expression in 'expr': [{{\"name\": \"{name}\", \"value\": 0, "
                    f"\"expr\": {json.dumps(value)}}}]" if isinstance(value, str)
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
    return values, exprs, utype


def check_uniforms(uniforms, op_name):
    """Check a design operator's `uniforms` for an operator whose Vectors page the builder
    writes. Returns (uniforms, problems): `uniforms` is a list of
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
            values, exprs, utype = _components(shown, entry, op_name)
            out.append({"name": name, "values": values, "exprs": exprs, "type": utype})
        except _Bad as e:
            problems.append(str(e))
            if len(problems) >= _MAX_PROBLEMS:
                break
    return (out if not problems else []), problems


def no_effect_message(op_name, op_type) -> str:
    """Warning for `uniforms` on an operator the builder does not write them for."""
    return (f"operator '{op_name}' ({op_type}): `uniforms` has no effect here; the builder "
            f"writes uniforms only for a GLSL TOP, GLSL Multi TOP, GLSL POP or GLSL Advanced "
            f"POP. Set this operator's uniform parameters by name in `parameters` "
            f"(e.g. \"vec0name\", \"vec0valuex\").")


def design_uniform_findings(builder_json, as_tox: bool = False):
    """td_validate's half: [(severity, message)] for every operator in a builder-shape
    design that carries `uniforms`, at any depth. "error" = the builder would refuse the
    build with this same message; "warning" = `uniforms` has no effect. The nodes are the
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
            findings.extend(("error", p) for p in check_uniforms(uniforms, name)[1])
        elif has_uniforms(uniforms):
            label = (f"palette '{raw['palette']}'" if raw.get("palette")
                     else f"{raw.get('family') or ''}:{raw.get('type') or ''}".strip(":"))
            findings.append(("warning", no_effect_message(name, label)))
    return findings
