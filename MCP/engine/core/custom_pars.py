"""Custom parameters of a COMP (`customPars` / `customPages`): the ONE place that decides
what is valid and how it is written, shared by `td_validate`
(engine/validation/td_rules_validator.py) and the offline builder
(server_core/meta_agentic/execution/toe_builder_bridge.py), so they cannot disagree.
Pure: standard library only, no KB reads.

GROUND TRUTH: the .cparm/.parm files TouchDesigner itself writes -- the 281 palette
components of TouchDesigner 2025.32820 expanded with toeexpand (about 61,000 custom
parameter lines, 4,268 .cparm files) and the committed knotgen fixture. Nothing here is
a guess; a type with no real example is refused.

One .cparm parameter line, as TouchDesigner writes it:

  <code> <Name> <Label> 1 (<cmin> <min> <normmin> <cmax> <max> <normmax>)*n
         (2 <number> <string> <expression>)*n <Page> [<menu>] <order> [<enable>] [1 <help>]

  <code>   a 32-bit word: byte 0 = style (1 Float ... 0x17 POP, table STYLES), byte 1 =
           component layout (0x11 one value; 0x12-0x14 two to four values named 1..4;
           0x23/0x24 RGB/RGBA; 0x32/0x33 XY/XYZ; 0x42 UV; 0x52 WH), byte 2 = 0x10, +0x02
           when an enable expression follows, +0x04 when a help text follows; byte 3 = 0x2e.
           (Bit 0x80 of byte 3 and 0x40 = a menu-source expression also occur; never written.)
  <cmin>/<cmax>  1 = no clamp, 3 = clamp; min/max are the clamp values, normmin/normmax
           the slider range.
  (2 <number> <string> <expression>) per value: numbers/toggles use <number>, text and
           reference types and menus use <string>; <expression> is the default
           expression ("" = none). (An older form "0 <number> <string>" also occurs.)
  <menu>   Menu: 4097 <count> (<name> <label>)*count; StrMenu: 1 <count> (...)*count.
  <order>  the parameter's position on its page, from 0.
A field is double-quoted when it is empty or holds white space or a double quote, which
is escaped \\". TouchDesigner writes a backslash as \\\\; the repo's .cparm reader
(kb_build/user_components.parse_cparm) does not undo that, so text with a backslash is
refused here (use forward slashes) rather than read back wrong.

Values for custom parameters go to the COMP's .parm file: a constant is written with
mode 64 (custom parameter, constant), an expression with 113 (64 + the builder's
expression mode 49); a multi-value parameter is one line per component (Tint -> Tintr,
Tintg, Tintb). Toggles are on/off, menus are written by name.
"""

import json
import re

from . import design as _design
from . import param_values as _values

# style name -> (style byte, components layout byte, component suffixes, kind, evidence)
# evidence = number of palette components (of 281) whose .cparm has that exact form.
# kind: "number" (Float/Int), "toggle", "text" (string slot), "menu", "strmenu", "none".
STYLES = {
    "float":     (0x01, 0x11, ("",), "number", 215),
    "int":       (0x02, 0x11, ("",), "number", 207),
    "toggle":    (0x03, 0x11, ("",), "toggle", 262),
    "str":       (0x04, 0x11, ("",), "text", 263),
    "pulse":     (0x05, 0x11, ("",), "none", 264),
    "object":    (0x06, 0x11, ("",), "text", 13),
    "sop":       (0x07, 0x11, ("",), "text", 7),
    "mat":       (0x08, 0x11, ("",), "text", 4),
    "chop":      (0x09, 0x11, ("",), "text", 23),
    "top":       (0x0a, 0x11, ("",), "text", 111),
    "dat":       (0x0b, 0x11, ("",), "text", 137),
    "panelcomp": (0x0c, 0x11, ("",), "text", 58),
    "comp":      (0x0d, 0x11, ("",), "text", 264),
    "op":        (0x0e, 0x11, ("",), "text", 38),
    "menu":      (0x0f, 0x11, ("",), "menu", 258),
    "file":      (0x10, 0x11, ("",), "text", 111),
    "folder":    (0x11, 0x11, ("",), "text", 14),
    "strmenu":   (0x12, 0x11, ("",), "strmenu", 28),
    "momentary": (0x13, 0x11, ("",), "none", 5),
    "python":    (0x14, 0x11, ("",), "text", 46),
    "header":    (0x15, 0x11, ("",), "none", 45),
    "pop":       (0x17, 0x11, ("",), "text", 1),
    "rgb":       (0x01, 0x23, ("r", "g", "b"), "number", 56),
    "rgba":      (0x01, 0x24, ("r", "g", "b", "a"), "number", 118),
    "xy":        (0x01, 0x32, ("x", "y"), "number", 125),
    "xyz":       (0x01, 0x33, ("x", "y", "z"), "number", 19),
    "uv":        (0x01, 0x42, ("u", "v"), "number", 2),
    "wh":        (0x01, 0x52, ("w", "h"), "number", 62),
    # Float/Int with several values ("size"), components named 1..n
    "float2":    (0x01, 0x12, ("1", "2"), "number", 24),
    "float3":    (0x01, 0x13, ("1", "2", "3"), "number", 11),
    "float4":    (0x01, 0x14, ("1", "2", "3", "4"), "number", 83),
    "int2":      (0x02, 0x12, ("1", "2"), "number", 32),
    "int4":      (0x02, 0x14, ("1", "2", "3", "4"), "number", 7),
}
_WORD_OF = {(code, layout): word for word, (code, layout, *_rest) in STYLES.items()}
# The high half of the layout byte names the letters its components end in, the low half
# counts them (0x33 = three of "xyzw").
_LETTERS = {2: "rgba", 3: "xyzw", 4: "uvw", 5: "wh"}


def style_of(typecode: int) -> tuple:
    """(the word a design uses for the type, how many numbers "size" counts) of the number a
    saved .cparm line begins with. A style no example was seen of is named by its number."""
    code, layout = typecode & 0xFF, typecode >> 8 & 0xFF
    kind, count = layout >> 4, layout & 0xF
    word = _WORD_OF.get((code, 0x11), f"style {code}")
    if word == "float" and kind in _LETTERS:
        return _LETTERS[kind][:count], 1
    return word, max(count, 1)


_ALIASES = {"string": "str", "integer": "int", "bool": "toggle", "boolean": "toggle",
            "button": "pulse"}
SUPPORTED = ("float, int, toggle, str, pulse, momentary, menu, strmenu, file, folder, "
             "python, header, op, comp, object, panelcomp, top, chop, sop, mat, dat, pop, "
             "rgb, rgba, xy, xyz, uv, wh, float with size 2-4, int with size 2 or 4")
_NOT_YET = {"xyzw", "uvw", "sequence", "int3"}

_NAME = re.compile(r"^[A-Z][a-z0-9]*$")
_PAR_KEYS = {"name", "label", "display", "type", "style", "size", "default", "min", "max",
             "normMin", "normMax", "clampMin", "clampMax", "page", "menuNames",
             "menuLabels", "menuItems", "menu_items", "enable", "help"}
_PAGE_KEYS = {"name", "parameters", "pars"}
_MAX_PROBLEMS = 5
CPARM_CONSTANT_MODE = 64
CPARM_EXPRESSION_MODE = 113
RIGHT_FORM = ('[{"name": "Speed", "type": "float", "default": 1, "min": 0, "max": 10, '
              '"page": "Controls"}, {"name": "Mode", "type": "menu", "menuNames": '
              '["soft", "hard"], "menuLabels": ["Soft", "Hard"], "default": "soft"}]')


class _Bad(Exception):
    pass


def _show(v) -> str:
    try:
        t = json.dumps(v)
    except (TypeError, ValueError):
        t = repr(v)
    return t if len(t) <= 100 else t[:97] + "..."


def has_custom_pars(op) -> bool:
    return any(op.get(k) not in (None, [], {}) for k in ("customPars", "custom_pars",
                                                         "customPages"))


_FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP")


def known_family(op_type, family=None) -> str:
    """The family a design states: `family`, a FAMILY:type token or a type ending in the
    family name ("noiseTOP"); "" when it states none (the builder then infers it)."""
    t = str(op_type or "")
    fam = str(family or "").upper()
    if ":" in t:
        fam = fam or t.split(":", 1)[0].upper()
    if not fam:
        low = re.sub(r"[^a-z0-9]", "", t.lower())
        fam = next((f for f in _FAMILIES if low.endswith(f.lower()) and len(low) > len(f)), "")
    return fam


def _text(v, what, name):
    """A text field as str; numbers have one obvious text. Backslashes are refused."""
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise _Bad(f"custom parameter '{name}': {what} {_show(v)} is not text.")
    s = v if isinstance(v, str) else _num_text(v)
    if "\\" in s:
        raise _Bad(f"custom parameter '{name}': {what} {_show(s)} holds a backslash; use "
                   f"forward slashes (TouchDesigner accepts them in paths).")
    if "\n" in s or "\r" in s:
        raise _Bad(f"custom parameter '{name}': {what} {_show(s)} holds a line break.")
    return s


def _num(v, what, name, integer=False):
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, str):
        try:
            v = float(v.strip())
        except ValueError:
            raise _Bad(f"custom parameter '{name}': {what} {_show(v)} is not a number.")
    if not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        raise _Bad(f"custom parameter '{name}': {what} {_show(v)} is not a number.")
    if integer and abs(v) < 1e15:
        if float(v) != int(v):
            raise _Bad(f"custom parameter '{name}': {what} {_show(v)} is not a whole number "
                       f"(the parameter is an int).")
        return int(v)
    return v


def _num_text(v) -> str:
    """A number as TouchDesigner writes it: whole numbers without '.0', huge ones as
    3.40282e+38 (its "no limit" value), others in full."""
    if isinstance(v, bool):
        return str(int(v))
    if abs(v) >= 1e15:
        return "%g" % v
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return repr(v) if isinstance(v, float) else str(v)


def _style_key(par, name):
    raw = par.get("type", par.get("style", "float"))
    if not isinstance(raw, str):
        raise _Bad(f"custom parameter '{name}': type {_show(raw)} is not a type name. "
                   f"Supported: {SUPPORTED}.")
    t = re.sub(r"[^a-z0-9]", "", raw.lower())
    t = _ALIASES.get(t, t)
    size = par.get("size")
    if size is not None:
        if t not in ("float", "int") or isinstance(size, bool) or not isinstance(size, int):
            raise _Bad(f"custom parameter '{name}': 'size' goes with type float or int "
                       f"(a whole number 1-4), not {_show(size)} on '{raw}'.")
        if size > 1:
            t = f"{t}{size}"
    elif t in ("float", "int") and isinstance(par.get("default"), (list, tuple)) \
            and len(par["default"]) > 1:
        t = f"{t}{len(par['default'])}"          # a list default: one obvious size
    if t not in STYLES:
        extra = (" (no TouchDesigner-written example of it was found, so the builder "
                 "cannot write it yet)" if t in _NOT_YET or re.match(r"^(float|int)\d$", t)
                 else "")
        raise _Bad(f"custom parameter '{name}': type '{raw}'"
                   f"{' with size ' + str(size) if size else ''} is not supported{extra}. "
                   f"Supported: {SUPPORTED}.")
    return t


def _menu(par, name, kind):
    names, labels = par.get("menuNames"), par.get("menuLabels")
    items = par.get("menuItems", par.get("menu_items"))
    if items is not None:
        if names is not None:
            raise _Bad(f"custom parameter '{name}': give menuItems or menuNames, not both.")
        if not isinstance(items, list):
            raise _Bad(f"custom parameter '{name}': menuItems {_show(items)} is not a list.")
        names, labels = [], []
        for it in items:
            if isinstance(it, dict) and set(it) <= {"name", "label"} and "name" in it:
                names.append(it["name"])
                labels.append(it.get("label", it["name"]))
            else:
                names.append(it)
                labels.append(it)
    if names is None:
        raise _Bad(f"custom parameter '{name}': a {kind} needs its entries: \"menuNames\" "
                   f"(the tokens) and optionally \"menuLabels\", or \"menuItems\".")
    if not isinstance(names, list) or not names:
        raise _Bad(f"custom parameter '{name}': menuNames {_show(names)} must be a "
                   f"non-empty list.")
    if labels is None:
        labels = list(names)
    if not isinstance(labels, list) or len(labels) != len(names):
        raise _Bad(f"custom parameter '{name}': menuLabels must be a list as long as "
                   f"menuNames ({len(names)}).")
    names = [_text(n, "menu name", name) for n in names]
    labels = [_text(lb, "menu label", name) for lb in labels]
    if any(n == "" for n in names) or len(set(names)) != len(names):
        raise _Bad(f"custom parameter '{name}': menu names must be non-empty and different "
                   f"from each other: {_show(names)}.")
    return names, labels


def _range(par, name, n, integer):
    def get(key, dflt):
        v = par.get(key, dflt)
        if isinstance(v, (list, tuple)):
            raise _Bad(f"custom parameter '{name}': '{key}' is one number for all values.")
        return _num(v, f"'{key}'", name, integer)
    lo, hi = get("min", 0), get("max", 1)
    nlo, nhi = get("normMin", lo), get("normMax", hi)
    cmin = 3 if par.get("clampMin") else 1
    cmax = 3 if par.get("clampMax") else 1
    return [(cmin, lo, nlo, cmax, hi, nhi)] * n


def _one(par, name, page):
    """One checked parameter: {name, label, style, kind, n, suffixes, range, defaults
    (per value: (number, string)), page, menu (names, labels) or None, enable, help}."""
    unknown = sorted(k for k in par if k not in _PAR_KEYS)
    if unknown:
        raise _Bad(f"custom parameter '{name}': unknown key(s) "
                   f"{', '.join(repr(k) for k in unknown)}. Keys: {', '.join(sorted(_PAR_KEYS))}.")
    style = _style_key(par, name)
    code_style, layout, suffixes, kind, _ev = STYLES[style]
    n = len(suffixes)
    label = _text(par.get("label", par.get("display", name)), "label", name)
    rec = {"name": name, "label": label, "style": style, "kind": kind, "n": n,
           "suffixes": suffixes, "page": page, "menu": None, "enable": None, "help": None,
           "code_style": code_style, "layout": layout}
    integer = code_style == 0x02
    rec["range"] = (_range(par, name, n, integer) if kind == "number"
                    else [(1, 0, 0, 1, 1, 1)] * n)
    if kind in ("menu", "strmenu"):
        rec["menu"] = _menu(par, name, style)
    default = par.get("default")
    if kind == "number":
        if default is None:
            default = [0] * n if n > 1 else 0
        if n == 1 and isinstance(default, (list, tuple)):
            raise _Bad(f"custom parameter '{name}': default {_show(default)} is a list but "
                       f"'{style}' holds one value.")
        vals = list(default) if isinstance(default, (list, tuple)) else None
        if vals is None and n > 1:
            raise _Bad(f"custom parameter '{name}': '{style}' holds {n} values; give the "
                       f"default as a list of {n} numbers.")
        vals = vals or [default]
        if len(vals) != n:
            raise _Bad(f"custom parameter '{name}': default {_show(default)} has {len(vals)} "
                       f"values; '{style}' holds {n}.")
        rec["defaults"] = [(_num(v, "default", name, integer), "") for v in vals]
    elif kind == "toggle":
        d = default if default is not None else False
        if isinstance(d, str) and d.strip().lower() in ("on", "off", "true", "false"):
            d = d.strip().lower() in ("on", "true")
        if d not in (True, False, 0, 1):
            raise _Bad(f"custom parameter '{name}': toggle default {_show(default)} must be "
                       f"true or false.")
        rec["defaults"] = [(1 if d else 0, "")]
    elif kind == "menu":
        names, labels = rec["menu"]
        d = names[0] if default is None else default
        if isinstance(d, str) and d not in names and d in labels:
            d = names[labels.index(d)]              # a label names one entry: obvious
        if not isinstance(d, str) or d not in names:
            raise _Bad(f"custom parameter '{name}': menu default {_show(default)} is not one "
                       f"of its names {_show(names)}. Give the name (token), never an index.")
        rec["defaults"] = [(0, d)]
    elif kind in ("text", "strmenu"):
        rec["defaults"] = [(0, "" if default is None else _text(default, "default", name))]
    else:
        if default not in (None, "", 0, False):
            raise _Bad(f"custom parameter '{name}': a {style} has no default value; remove "
                       f"'default'.")
        rec["defaults"] = [(0, "")]
    for key in ("enable", "help"):
        v = par.get(key)
        if v not in (None, ""):
            rec[key] = _text(v, key, name)
    return rec


def _flatten(op):
    """[(par dict, page or None)] from customPars / custom_pars / customPages (flat list
    of parameters, or pages {"name", "parameters": [...]}), or raise _Bad."""
    given = [k for k in ("customPars", "custom_pars", "customPages")
             if op.get(k) not in (None, [], {})]
    if len(given) > 1:
        raise _Bad(f"give custom parameters in one of {', '.join(given)}, not several.")
    if not given:
        return [], []
    raw = op[given[0]]
    if not isinstance(raw, list):
        raise _Bad(f"'{given[0]}' is {_show(raw)}, not a list. Write it as {RIGHT_FORM}.")
    out, pages = [], []
    for entry in raw:
        if isinstance(entry, dict) and ("parameters" in entry or "pars" in entry) \
                and set(entry) <= _PAGE_KEYS:
            # one page holding its parameters: the nested customPages form
            pname = entry.get("name", "Custom")
            plist = entry.get("parameters", entry.get("pars"))
            if not isinstance(plist, list):
                raise _Bad(f"page {_show(pname)}: 'parameters' must be a list.")
            pages.append(pname)
            for p in plist:
                if isinstance(p, dict) and p.get("page") not in (None, pname):
                    raise _Bad(f"custom parameter {_show(p.get('name'))} is listed on page "
                               f"{_show(pname)} but says page {_show(p.get('page'))}.")
                out.append((p, pname))
        else:
            out.append((entry, None))
    return out, pages


def check_custom_pars(op, op_name):
    """Check a COMP's custom parameters. Returns (pars, pages, problems): when problems is
    empty, `pars` is the list of checked parameters in page order and `pages` the page
    names in order; each problem names the operator and what to write instead."""
    try:
        flat, pages = _flatten(op)
    except _Bad as e:
        return [], [], [f"operator '{op_name}': {e}"]
    pars, problems, seen = [], [], {}
    for entry, page in flat:
        try:
            if not isinstance(entry, dict):
                raise _Bad(f"custom parameter entry {_show(entry)} is not a parameter. Write "
                           f"them as {RIGHT_FORM}.")
            name = entry.get("name")
            if not isinstance(name, str) or not _NAME.match(name):
                raise _Bad(f"custom parameter name {_show(name)} is not allowed: TouchDesigner "
                           f"needs an upper-case letter followed only by lower-case letters "
                           f"and digits, e.g. 'Speed', 'Color1'.")
            pg = page if page is not None else entry.get("page", "Custom")
            pg = _text(pg, "page", name)
            if pg == "":
                raise _Bad(f"custom parameter '{name}': the page name is empty.")
            rec = _one(entry, name, pg)
            for full in (name + s for s in rec["suffixes"]):
                if full in seen:
                    raise _Bad(f"custom parameter '{name}': the name '{full}' is already "
                               f"taken by custom parameter '{seen[full]}'.")
            for s in rec["suffixes"]:
                seen[name + s] = name
            seen.setdefault(name, name)
            pars.append(rec)
        except _Bad as e:
            problems.append(f"operator '{op_name}': {e}")
            if len(problems) >= _MAX_PROBLEMS:
                break
    if problems:
        return [], [], problems
    order = list(dict.fromkeys(list(pages) + [p["page"] for p in pars]))
    pars.sort(key=lambda p: order.index(p["page"]))   # stable: design order within a page
    return pars, order, []


def declared_names(op) -> set:
    """The parameter names an operator's custom parameters declare: each parameter's
    name and, for one with several values, the name of each value (``Tint`` of style
    rgb also gives ``Tintr``, ``Tintg``, ``Tintb``). These are the names a COMP's
    ``params`` may set beside the built-in ones (``value_entries`` reads them).

    A declaration with a fault is an error of its own (``check_custom_pars``): its names
    are then given as written, so they are not reported as unknown on top of it."""
    if not isinstance(op, dict) or not has_custom_pars(op):
        return set()
    pars, _pages, problems = check_custom_pars(op, str(op.get("name") or "?"))
    if not problems:
        return {p["name"] + s for p in pars for s in ("",) + tuple(p["suffixes"])}
    try:
        flat, _pages = _flatten(op)
    except _Bad:
        return set()
    return {entry["name"] for entry, _page in flat
            if isinstance(entry, dict) and isinstance(entry.get("name"), str)}


# The styles whose value is the name of an operator.
_OPERATOR_STYLES = {"object", "sop", "mat", "chop", "top", "dat", "panelcomp", "comp", "op",
                    "pop"}


def operator_defaults(op) -> dict:
    """{name: the default it declares} of the custom parameters of ``op`` that take the name
    of an operator."""
    if not has_custom_pars(op):
        return {}
    pars, _pages, _problems = check_custom_pars(op, str(op.get("name") or "?"))
    return {p["name"]: p["defaults"][0][1] for p in pars if p["style"] in _OPERATOR_STYLES}


def loaded_names(op) -> set:
    """The names an operator that loads a .tox (``external_tox``) gives in the form of a
    custom parameter: a capital, then small letters and digits. That .tox declares its
    own custom parameters, which no design lists, so these are taken for them, as a
    palette component's are never looked up (ticket 251). A built-in parameter's name is
    all small letters, and is still looked up."""
    if not isinstance(op, dict) or not (op.get("external_tox") or op.get("externaltox")):
        return set()
    return {k for key in ("params", "parameters") if isinstance(op.get(key), dict)
            for k in op[key] if isinstance(k, str) and _NAME.match(k)}


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def _q(s: str) -> str:
    """A .cparm field the way TouchDesigner writes it (see the module notes)."""
    s = str(s)
    if s == "" or any(c.isspace() for c in s) or '"' in s:
        return '"' + s.replace('"', '\\"') + '"'
    return s


def _q_text(s: str) -> str:
    """A string-slot value: also quoted when it looks like a number, so the repo's reader
    cannot mistake it for the numeric slot (TouchDesigner reads either form)."""
    if re.match(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$", s):
        return '"' + s + '"'
    return _q(s)


def code_of(rec) -> int:
    flags = 0x10 | (0x02 if rec["enable"] else 0) | (0x04 if rec["help"] else 0)
    word = (0x2e << 24) | (flags << 16) | (rec["layout"] << 8) | rec["code_style"]
    return word - (1 << 32) if word >= 1 << 31 else word


def cparm_text(pars, pages) -> str:
    """The whole .cparm file for checked parameters."""
    lines = ["?", f"pages {len(pages)} " + " ".join(_q(p) for p in pages)]
    order = {}
    for p in pars:
        f = [str(code_of(p)), p["name"], _q(p["label"]), "1"]
        for cmin, lo, nlo, cmax, hi, nhi in p["range"]:
            f += [str(cmin), _num_text(lo), _num_text(nlo), str(cmax), _num_text(hi),
                  _num_text(nhi)]
        for number, text in p["defaults"]:
            f += ["2", _num_text(number), _q_text(text), '""']
        f.append(_q(p["page"]))
        if p["menu"]:
            names, labels = p["menu"]
            f += ["4097" if p["kind"] == "menu" else "1", str(len(names))]
            for nm, lb in zip(names, labels):
                f += [_q(nm), _q(lb)]
        k = order.get(p["page"], 0)
        order[p["page"]] = k + 1
        f.append(str(k))
        if p["enable"]:
            f.append(_q(p["enable"]))
        if p["help"]:
            f += ["1", _q(p["help"])]
        lines.append(" ".join(f))
    lines.append("?")
    return "\n".join(lines) + "\n"


def value_entries(pars, params, op_name):
    """Split a COMP's `parameters` into its custom-parameter values and the rest.
    Returns (entries, rest, problems); entries = [(code, mode, value, expression)] for the
    .parm file, mode 64 (constant) or 113 (expression)."""
    by_name = {}
    for p in pars:
        by_name[p["name"]] = (p, None)
        if p["n"] > 1:
            for i, s in enumerate(p["suffixes"]):
                by_name[p["name"] + s] = (p, i)
    entries, rest, problems = [], {}, []
    for key, value in (params or {}).items():
        hit = by_name.get(key)
        if hit is None:
            multi = next((p for p in pars if p["n"] > 1 and isinstance(key, str)
                          and key.startswith(p["name"]) and len(key) == len(p["name"]) + 1),
                         None)
            if multi:
                problems.append(
                    f"operator '{op_name}': custom parameter '{key}' does not exist; the "
                    f"values of '{multi['name']}' are "
                    f"{', '.join(multi['name'] + s for s in multi['suffixes'])}.")
                continue
            rest[key] = value
            continue
        p, comp = hit
        try:
            if comp is None and p["n"] > 1:
                if not isinstance(value, (list, tuple)) or len(value) != p["n"]:
                    raise _Bad(f"custom parameter '{key}': value {_show(value)} must be a "
                               f"list of {p['n']} values "
                               f"({', '.join(key + s for s in p['suffixes'])}).")
                for s, v in zip(p["suffixes"], value):
                    entries.append(_value_entry(p, key + s, v))
            else:
                entries.append(_value_entry(p, key, value))
        except _Bad as e:
            problems.append(f"operator '{op_name}': {e}")
    return entries, rest, problems


def _value_entry(p, code, value):
    where = f"custom parameter '{code}': value {_show(value)}"
    expr = None
    if _values.is_raw(value) and p["kind"] in ("number", "toggle", "menu", "text", "strmenu"):
        # {"raw": X}: X as it is, also a word the design's own menu lacks (ticket 105)
        return (code, CPARM_CONSTANT_MODE, _values.plain(value), None)
    if isinstance(value, dict):
        if not set(value) <= {"expr", "expression", "value"}:
            raise _Bad(f"{where} is not understood; an expression is {{\"expr\": \"...\"}}.")
        expr = value.get("expr") or value.get("expression")
        if not isinstance(expr, str) or not expr:
            raise _Bad(f"{where} has no expression text.")
        _text(expr, "expression", code)
        value = value.get("value", 0 if p["kind"] in ("number", "toggle") else "")
    kind = p["kind"]
    if kind == "number":
        value = _num(value, "value", code, integer=p["code_style"] == 0x02)
    elif kind == "toggle":
        if isinstance(value, str) and value.lower() in ("on", "off", "true", "false"):
            value = value.lower() in ("on", "true")
        if value not in (True, False, 0, 1):
            raise _Bad(f"{where} must be true or false (a toggle).")
        value = bool(value)
    elif kind == "menu":
        names, labels = p["menu"]
        if isinstance(value, str) and value not in names and value in labels:
            value = names[labels.index(value)]
        if expr is None and (not isinstance(value, str) or value not in names):
            raise _Bad(f"{where} is not one of the menu's names {_show(names)}. Give the "
                       f"name (token), never an index.")
        value = _text(value, "value", code)
    elif kind in ("text", "strmenu"):
        value = _text(value, "value", code)
    else:
        raise _Bad(f"custom parameter '{code}' is a {p['style']}; it holds no value.")
    if expr is not None:
        return (code, CPARM_EXPRESSION_MODE, value, expr)
    return (code, CPARM_CONSTANT_MODE, value, None)


def design_custom_par_findings(builder_json, as_tox: bool = False):
    """td_validate's half: [(severity, message)] for every operator of a builder-shape
    design that carries custom parameters, at any depth. "error" = the builder refuses
    the build with this same message; "warning" = they have no effect there. The nodes
    are the ones the builder writes, each with the parameters it merges and the family
    of the token it writes (core/design.py; ``as_tox`` reads the ``"parent"`` form as the
    .tox builder does)."""
    findings = []
    for node in _design.read(builder_json, as_tox=as_tox).in_design_order():
        raw = node.raw
        name = str(raw.get("name") or raw.get("path") or "?")
        if has_custom_pars(raw) and raw.get("palette"):
            findings.append(("warning", no_effect_message(name, f"palette '{raw['palette']}'")))
        elif has_custom_pars(raw):
            pars, _pages, problems = check_custom_pars(raw, name)
            findings.extend(("error", p) for p in problems)
            if not problems:
                params = node.params_or_none() or {}
                findings.extend(("error", p) for p in value_entries(pars, params, name)[2])
            # Only the "no effect" warning needs the family: the one the builder writes.
            if node.family not in ("", "COMP"):
                findings.append(("warning", no_effect_message(name, raw.get("type"))))
    return findings


def no_effect_message(op_name, op_type) -> str:
    return (f"operator '{op_name}' ({op_type}): custom parameters have no effect here; "
            f"only a COMP carries them. Put them on a COMP (e.g. type \"base\").")
