"""Custom parameters of a COMP (`customPars` / `customPages`): the ONE place that decides
what is valid and how it is written, shared by `td_validate`
(engine/validation/td_rules_validator.py) and the offline builder
(server_core/meta_agentic/execution/toe_builder_bridge.py), so they cannot disagree.
``take(op, params, name, token)`` is the whole of it for one operator: both tools, and
whatever reads a design as the build writes it (core/design_parts.writer_params), call it.
The knowledge base is asked one thing only: whether a name the design does not spell as it
declared it is a built-in parameter of the operator (``meant``).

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
           A Python parameter has its default there, never as a text ("" None when it has
           none; 25 of 25 lines), and its value as an expression in the .parm: a text put in
           the text slot arrives empty (read in TouchDesigner 2025.33550).
  <menu>   Menu: 4097 <count> (<name> <label>)*count; StrMenu: 1 <count> (...)*count.
  <order>  the parameter's position on its page, from 0.
A field is double-quoted when it is empty or holds white space or a double quote, which
is escaped \\". TouchDesigner writes a backslash as \\\\; the repo's .cparm reader
(kb_build/user_components.parse_cparm) does not undo that, so text with a backslash is
refused here (use forward slashes) rather than read back wrong. An expression is not: it
stands in the .parm, as one of a built-in parameter does.

Values for custom parameters go to the COMP's .parm file: a constant is written with
mode 64 (custom parameter, constant), an expression with 113 (64 + the builder's
expression mode 49); a multi-value parameter is one line per component (Tint -> Tintr,
Tintg, Tintb). Toggles are on/off, menus are written by name.
"""

import json
import re
from typing import NamedTuple

from . import design as _design
from . import operator_flags as _flags
from . import param_names as _names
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
# Two spellings of one key: the second is read where the first is not given.
_SAME_KEY = (("type", "style"), ("label", "display"), ("menuItems", "menu_items"))
_MENU_KEYS = ("menuNames", "menuLabels", "menuItems", "menu_items")
_PAGE_LISTS = ("parameters", "pars", "params")
# The styles whose value names an operator: a text that is an expression is one there.
OPERATOR_STYLES = frozenset(("op", "comp", "object", "panelcomp", "top", "chop", "sop", "mat",
                             "dat", "pop"))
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


# The keys of an operator that declare custom parameters.
KEYS = _design.CUSTOM_KEYS


def has_custom_pars(op) -> bool:
    return any(op.get(k) not in (None, [], {}) for k in KEYS)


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
    """A text field as str; numbers have one obvious text. Backslashes are refused (not for
    an expression: ``_value_entry``)."""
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
    names, labels, listed = par.get("menuNames"), par.get("menuLabels"), "menuNames"
    items = par.get("menuItems", par.get("menu_items"))
    if items is not None:
        listed = "menuItems"
        if names is not None:
            raise _Bad(f"custom parameter '{name}': give menuItems or menuNames, not both.")
        if not isinstance(items, list):
            raise _Bad(f"custom parameter '{name}': menuItems {_show(items)} is not a list.")
        names, own, labelled = [], [], False
        for it in items:
            if isinstance(it, dict) and set(it) <= {"name", "label"} and "name" in it:
                names.append(it["name"])
                own.append(it.get("label", it["name"]))
                labelled = labelled or "label" in it
            else:
                names.append(it)
                own.append(it)
        if labels is None:
            labels = own
        elif labelled:
            raise _Bad(f"custom parameter '{name}': its menuItems hold labels already; give "
                       f"them there or in menuLabels, not both.")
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
                   f"{listed} ({len(names)}).")
    names = [_text(n, "menu name", name) for n in names]
    labels = [_text(lb, "menu label", name) for lb in labels]
    if any(n == "" for n in names) or len(set(names)) != len(names):
        raise _Bad(f"custom parameter '{name}': menu names must be non-empty and different "
                   f"from each other: {_show(names)}.")
    return names, labels


def _menu_word(value, names, labels):
    """The entry of a menu a value names: by its name, by its label, or as a number for a
    name that is one (256); any other value as it is."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) \
            and _num_text(value) in names:
        return _num_text(value)
    if isinstance(value, str) and value not in names and value in labels:
        return names[labels.index(value)]
    return value


def _clamp(par, name, key, limit) -> int:
    """3 (clamped) or 1, from a yes or no in the words a flag takes. The limit itself is
    another key's: ``"clampMax": 10`` clamped at 1."""
    given = par.get(key)
    on = None if isinstance(given, (int, float)) and not isinstance(given, bool) \
        else _flags.yes_or_no(given)
    if given is not None and on is None:
        advice = "."
        if isinstance(given, (int, float)):
            # a limit that is given stays: ``"max": 10, "clampMax": 1`` was held at 10
            advice = f": {_show({limit: given, key: True})}." if par.get(limit) is None else \
                f", which is {_show(par[limit])} here: {_show({key: given != 0})}."
        raise _Bad(f"custom parameter '{name}': '{key}' is {_show(given)}. It says whether the "
                   f"value is held at the limit, true or false; the limit goes in \"{limit}\""
                   + advice)
    return 3 if on else 1


def _range(par, name, n, integer):
    def get(key, dflt):
        v = par.get(key, dflt)
        if isinstance(v, (list, tuple)):
            raise _Bad(f"custom parameter '{name}': '{key}' is one number for all values.")
        return _num(v, f"'{key}'", name, integer)
    lo, hi = get("min", 0), get("max", 1)
    nlo, nhi = get("normMin", lo), get("normMax", hi)
    cmin, cmax = _clamp(par, name, "clampMin", "min"), _clamp(par, name, "clampMax", "max")
    return [(cmin, lo, nlo, cmax, hi, nhi)] * n


def _one(par, name, page):
    """One checked parameter: {name, label, style, kind, n, suffixes, range, defaults
    (per value: (number, string)), default_expr (the expression its default is, or None),
    page, menu (names, labels) or None, enable, help}."""
    unknown = sorted(k for k in par if k not in _PAR_KEYS)
    if unknown:
        raise _Bad(f"custom parameter '{name}': unknown key(s) "
                   f"{', '.join(repr(k) for k in unknown)}. Keys: {', '.join(sorted(_PAR_KEYS))}.")
    for one, other in _SAME_KEY:
        if one in par and other in par and par[one] != par[other]:
            raise _Bad(f"custom parameter '{name}': '{one}' and '{other}' are two spellings of "
                       f"one key; give one: {_show(par[one])} or {_show(par[other])}.")
    style = _style_key(par, name)
    code_style, layout, suffixes, kind, _ev = STYLES[style]
    n = len(suffixes)
    label = _text(par.get("label", par.get("display", name)), "label", name)
    rec = {"name": name, "label": label, "style": style, "kind": kind, "n": n,
           "suffixes": suffixes, "page": page, "menu": None, "enable": None, "help": None,
           "default_expr": None, "default_given": None,
           "code_style": code_style, "layout": layout}
    integer = code_style == 0x02
    rec["range"] = (_range(par, name, n, integer) if kind == "number"
                    else [(1, 0, 0, 1, 1, 1)] * n)
    if kind in ("menu", "strmenu"):
        rec["menu"] = _menu(par, name, style)
    elif any(par.get(k) is not None for k in _MENU_KEYS):
        given = next(k for k in _MENU_KEYS if par.get(k) is not None)
        raise _Bad(f"custom parameter '{name}': '{given}' is for a menu, and this is a {style}"
                   f"{'' if 'type' in par or 'style' in par else ' (no type given)'}. Write "
                   f"\"type\": \"menu\", or \"strmenu\" for a menu that takes other texts too.")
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
        d = names[0] if default is None else _menu_word(default, names, labels)
        if not isinstance(d, str) or d not in names:
            raise _Bad(f"custom parameter '{name}': menu default {_show(default)} is not one "
                       f"of its names {_show(names)}. Give the name (token), never an index.")
        rec["defaults"] = [(0, d)]
    elif kind in ("text", "strmenu"):
        text = "" if default is None else _text(default, "default", name)
        if text and (style == "python" or (style in OPERATOR_STYLES
                                           and _values.is_expression(text, name))):
            rec["default_given"], text = text, ""
            rec["default_expr"] = _values.without_equals(rec["default_given"])
        rec["defaults"] = [(0, text)]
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


def _page(entry):
    """(the page's name, its parameters) of an entry that is a page holding its parameters,
    or None for an entry that is a parameter."""
    if not isinstance(entry, dict):
        return None
    lists = [k for k in _PAGE_LISTS if k in entry]
    if not lists:
        return None
    name = entry.get("name", "Custom")
    if not isinstance(name, (str, int, float)) or isinstance(name, bool) or name == "":
        raise _Bad(f"a page of custom parameters is named {_show(name)}; give it a text: "
                   f"{{\"name\": \"Controls\", \"parameters\": [...]}}.")
    more = sorted(str(k) for k in entry if k != "name" and k != lists[0])
    if more:
        raise _Bad(f"page {_show(name)}: a page holds \"name\" and \"parameters\" only, not "
                   f"{', '.join(repr(k) for k in more)}.")
    if not isinstance(entry[lists[0]], list):
        raise _Bad(f"page {_show(name)}: '{lists[0]}' must be a list.")
    return _text(name, "page", "?"), entry[lists[0]]


def _flatten(op):
    """[(par dict, page or None)] from customPars / custom_pars / customPages (flat list
    of parameters, or pages {"name", "parameters": [...]}), or raise _Bad."""
    given = [k for k in KEYS if op.get(k) not in (None, [], {})]
    if len(given) > 1:
        raise _Bad(f"give custom parameters in one of {', '.join(given)}, not several.")
    if not given:
        return [], []
    raw = op[given[0]]
    if not isinstance(raw, list):
        raise _Bad(f"'{given[0]}' is {_show(raw)}, not a list. Write it as {RIGHT_FORM}.")
    out, pages = [], []
    for entry in raw:
        page = _page(entry)     # the nested customPages form
        if page is None:
            out.append((entry, None))
            continue
        pname, plist = page
        pages.append(pname)
        for p in plist:
            if isinstance(p, dict) and p.get("page") not in (None, pname):
                raise _Bad(f"custom parameter {_show(p.get('name'))} is listed on page "
                           f"{_show(pname)} but says page {_show(p.get('page'))}.")
            out.append((p, pname))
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


def declared_names(op, params=None, token="") -> set:
    """The parameter names an operator's custom parameters declare: each parameter's
    name and, for one with several values, the name of each value (``Tint`` of style
    rgb also gives ``Tintr``, ``Tintg``, ``Tintb``). These are the names a COMP's
    ``params`` may set beside the built-in ones (``take`` reads them). With ``params``, the
    parameters given for the operator whose ``.n`` file starts with ``token``, also those
    names in it that go to a declared parameter in another spelling (``meant``).

    A declaration with a fault is an error of its own (``check_custom_pars``): its names
    are then given as written, so they are not reported as unknown on top of it."""
    if not isinstance(op, dict) or not has_custom_pars(op):
        return set()
    pars, _pages, problems = check_custom_pars(op, str(op.get("name") or "?"))
    if not problems:
        found, faults = meant(pars, params or {}, token)
        return {p["name"] + s for p in pars for s in ("",) + tuple(p["suffixes"])} \
            | set(found) | set(faults)
    try:
        flat, _pages = _flatten(op)
    except _Bad:
        return set()
    return {entry["name"] for entry, _page in flat
            if isinstance(entry, dict) and isinstance(entry.get("name"), str)}


def names_of(op) -> set:
    """``declared_names`` of an operator of a design with the parameters it gives itself."""
    try:
        params, token = _design.merged_params(op), _design.token(op)
    except Exception:  # noqa: BLE001 -- a type or a parameter key no build can read
        params, token = {}, ""
    return declared_names(op, params, token)


# ---------------------------------------------------------------------------
# Which parameter a name means
# ---------------------------------------------------------------------------
def _by_name(pars) -> dict:
    """{name: (parameter, the place of the value in it or None for the whole)}."""
    out = {}
    for p in pars:
        out[p["name"]] = (p, None)
        if p["n"] > 1:
            for i, s in enumerate(p["suffixes"]):
                out[p["name"] + s] = (p, i)
    return out


def built_in(token, name, given=()):
    """The built-in parameter of an operator whose ``.n`` file starts with ``token`` that a
    build writes ``name`` as, or None when it has none; ``name`` itself when it is spelled
    so. ``given``: the parameters of the design. A name whose value there is a list the build
    splits (``translate`` into ``tx``, ``ty`` and ``tz``: ``menu_values.split_list``) is one
    too, in small letters, where the operator has every field the list has a value for.
    Raises OSError or ValueError when there is no knowledge base to ask."""
    def spelled(code):
        return (code in _names.codes_of(token).get(code.lower(), ())
                or code in _names.MEASURED_CODES.get(token, ())
                or code in _names.TAKEN_BUT_NOT_LISTED.get(token, ()))
    if _splits(token, name, given.get(name) if isinstance(given, dict) else None, spelled):
        return name.lower()
    if spelled(name):
        return name
    code = _names.written_name(token, token, name, {str(k).lower() for k in given} or {name.lower()})
    return code if spelled(code) else None


def _splits(token, name, value, has) -> bool:
    """Whether the build writes the list ``value`` for ``name`` to parameters of the operator
    (``has``). ``pivot`` of a Geometry COMP is none: it would be ``pivotx``, and it has ``px``."""
    from . import menu_values                   # it asks this module
    try:
        value = _values.value_and_expr("", name, value)[0]
    except ValueError:                          # no value: the build says so
        return False
    fields = menu_values.component_names(name, value, token)
    return bool(fields) and all(map(has, fields[:len(value)]))


def meant(pars, params, token=""):
    """({name given: name of the declared parameter it goes to}, {name given: the end of a
    sentence that refuses it}) for the names in ``params`` that mean one of the declared
    ``pars`` (ticket 258). A name spelled as declared does. A built-in parameter of exactly
    that name goes before any other spelling: ``tx`` is not the declared ``Tx``, nor is
    ``translate`` with a list the declared ``Translate``. Else a name
    that is a declared one but for its letter case, or the label of one, is that parameter:
    written as given it would be a parameter that does not exist. One that fits two is not
    guessed, two declared ones or a declared and a built-in; where the design gives the
    declared one a value of its own, the other is meant. Without a knowledge base only the
    exact names count: nobody can say what is built in."""
    by_name, found, faults = _by_name(pars), {}, {}
    for key in params:
        if key in by_name:
            found[key] = key
            continue
        if not isinstance(key, str):
            continue
        fits = [n for n in by_name if n.lower() == key.lower()]
        fits += [p["name"] for p in pars if p["name"] not in fits
                 and _names._one_word(p["label"]) == _names._one_word(key)]
        multi = next((p for p in pars if p["n"] > 1 and len(key) == len(p["name"]) + 1
                      and key.lower().startswith(p["name"].lower())), None)
        if not fits and not multi:
            continue
        try:
            other = built_in(token, key, params)
        except (OSError, ValueError):
            if not multi or not key.startswith(multi["name"]):
                continue
            fits, other = [], None
        if other == key or (other and all(n in params for n in fits)):
            continue
        if not fits:
            if other is None:
                faults[key] = (f"custom parameter '{key}' does not exist; the values of "
                               f"'{multi['name']}' are "
                               f"{', '.join(multi['name'] + s for s in multi['suffixes'])}.")
        elif len(fits) > 1 or other:
            both = " and ".join([f"'{n}'" for n in fits] + ([f"the built-in '{other}'"]
                                                           if other else []))
            faults[key] = (f"parameter '{key}' fits {both}. Give the value under the exact "
                           f"name of the one you mean.")
        else:
            found[key] = fits[0]
    return found, faults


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
        # TouchDesigner writes the word None for a Python parameter without a default
        expr = _q(p["default_expr"] or ("None" if p["style"] == "python" else ""))
        for number, text in p["defaults"]:
            f += ["2", _num_text(number), _q_text(text), expr]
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


def given_for(op, params, token="") -> dict:
    """{the .parm name of a declared value: the names ``params`` gives it under, in order}.
    Empty where the declaration has a fault, which is refused."""
    if not has_custom_pars(op):
        return {}
    pars, _pages, problems = check_custom_pars(op, str(op.get("name") or "?"))
    by_name, out = _by_name(pars), {}
    for key, name in ({} if problems else meant(pars, params, token)[0]).items():
        p, comp = by_name[name]
        whole = comp is None and p["n"] > 1
        for code in [name + s for s in p["suffixes"]] if whole else [name]:
            out.setdefault(code, []).append(key)
    return out


def value_entries(pars, params, op_name, token=""):
    """Split a COMP's `parameters` into its custom-parameter values and the rest.
    Returns (entries, rest, problems); entries = [(code, mode, value, expression)] for the
    .parm file, mode 64 (constant) or 113 (expression), one for each value: of one given
    twice the last counts, as for a built-in parameter (``menu_values.given_twice`` says so).
    ``token``: the first line of the operator's ``.n`` file, for ``meant``."""
    by_name = _by_name(pars)
    found, faults = meant(pars, params or {}, token)
    entries, rest, problems = {}, {}, []

    def give(p, code, value):
        entries.pop(code, None)
        entries[code] = _value_entry(p, code, value)

    for key, value in (params or {}).items():
        if key in faults:
            problems.append(f"operator '{op_name}': {faults[key]}")
            continue
        if key not in found:
            rest[key] = value
            continue
        name = found[key]
        p, comp = by_name[name]
        try:
            if comp is None and p["n"] > 1:
                each = value.get("value") if isinstance(value, dict) else value
                if not isinstance(each, (list, tuple)) or len(each) != p["n"]:
                    raise _Bad(f"custom parameter '{name}': value {_show(value)} must be a "
                               f"list of {p['n']} values "
                               f"({', '.join(name + s for s in p['suffixes'])}).")
                if isinstance(value, dict):         # {"value": [...]}, and nothing lost
                    _read(name, value)
                for s, v in zip(p["suffixes"], each):
                    give(p, name + s, v)
            else:
                give(p, name, value)
        except _Bad as e:
            problems.append(f"operator '{op_name}': {e}")
    # A default that is an expression is given as the value too, where the design gives none:
    # the .parm line is the form that is known to set it.
    for p in pars:
        if p["default_expr"] and p["name"] not in entries:
            entries[p["name"]] = (p["name"], CPARM_EXPRESSION_MODE, "", p["default_expr"])
    return list(entries.values()), rest, problems


def _read(code, value):
    """``param_values.value_and_expr``, the reading a built-in parameter's value gets."""
    try:
        return _values.value_and_expr("", code, value)
    except ValueError as e:
        raise _Bad("custom " + str(e).partition(": ")[2])


def _value_entry(p, code, value):
    where, kind = f"custom parameter '{code}': value {_show(value)}", p["kind"]
    if kind == "none":
        raise _Bad(f"custom parameter '{code}' is a {p['style']}; it holds no value.")
    if _values.is_raw(value):
        # {"raw": X}: X as it is, also a word the design's own menu lacks (ticket 105)
        return (code, CPARM_CONSTANT_MODE, _values.plain(value), None)
    # the constant a design writes beside an expression ({"expr": ..., "value": 3})
    beside = isinstance(value, dict) and value.get("value") is not None \
        and bool(value.get("expr") or value.get("expression"))
    value, expr, may_promote = _read(code, value)
    if expr is not None:
        if not isinstance(expr, str):
            raise _Bad(f"{where} has no expression text.")
        if not beside:
            value = 0 if kind in ("number", "toggle") else ""
    elif p["style"] == "python" and value != "":        # a number too, as its default is
        value, expr = "", _read(code, {"expr": _text(value, "value", code)
                                       if not isinstance(value, str) else value})[1]
    elif kind == "text" and isinstance(value, str) and value and may_promote \
            and p["style"] in OPERATOR_STYLES and _values.is_expression(value, code):
        value, expr = "", _read(code, {"expr": value})[1]
    elif kind in ("number", "toggle", "menu") and isinstance(value, str) \
            and _values.is_expression(value, code):
        raise _Bad(f"{where} is a text. As an expression it is {{\"expr\": {_show(value)}}}.")
    if expr is not None and ("\n" in expr or "\r" in expr):
        raise _Bad(f"custom parameter '{code}': expression {_show(expr)} holds a line break.")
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
        value = _menu_word(value, names, labels)
        if expr is None and (not isinstance(value, str) or value not in names):
            raise _Bad(f"{where} is not one of the menu's names {_show(names)}. Give the "
                       f"name (token), never an index.")
        value = _text(value, "value", code)
    elif kind in ("text", "strmenu"):
        value = _text(value, "value", code)
    if expr is not None:
        return (code, CPARM_EXPRESSION_MODE, value, expr)
    return (code, CPARM_CONSTANT_MODE, value, None)


def expressions_given(op, params, op_name, token="") -> list:
    """[(name written, value)] of the declared parameters' values and defaults a build may
    write as an expression, in a form ``value_and_expr`` reads. Not in it: a plain text of a
    kind that names no operator, which is the text it is. What such a text becomes and the
    sentence for it are ``param_values.text_kind``'s (ticket 259)."""
    pars, _pages, problems = check_custom_pars(op, op_name)
    if problems:
        return []
    by_name, out = _by_name(pars), []
    for key, name in meant(pars, params, token)[0].items():
        p, comp = by_name[name]
        value, codes = params[key], [name]
        if comp is None and p["n"] > 1:
            value, codes = _values.plain(value), [name + s for s in p["suffixes"]]
        for code, one in zip(codes, value if len(codes) > 1 else [value]):
            text, expr, _promote = _read(code, one)
            if p["style"] == "python" and expr is None and isinstance(text, str):
                one = {"expr": text}
            if expr is not None or p["style"] == "python" or p["style"] in OPERATOR_STYLES:
                out.append((code, one))
    return out + [(p["name"], {"expr": p["default_given"]}) for p in pars if p["default_given"]]


class Taken(NamedTuple):
    """What ``take`` says of one operator.

    ``pars``, ``pages``  the checked parameters and their pages for ``cparm_text``; empty
                         where no build writes them
    ``entries``          (code, mode, value, expression) for its .parm file
    ``rest``             the parameters that are not custom ones
    ``renamed``          [(name given, name written)] of the values read under another spelling
    ``problems``         the sentences both tools refuse the design with
    ``warnings``         the sentences both tools say
    """
    pars: list
    pages: list
    entries: list
    rest: dict
    renamed: list
    problems: list
    warnings: list


def take(op, params, op_name, token) -> Taken:
    """The custom parameters of the operator ``op`` of a design, whose ``.n`` file starts with
    ``token``, and their values taken out of ``params``, its parameters (not written to)."""
    params = params or {}
    if not isinstance(op, dict) or not has_custom_pars(op):
        return Taken([], [], [], dict(params), [], [], [])
    pars, pages, problems = check_custom_pars(op, op_name)
    if problems:
        return Taken([], [], [], dict(params), [], problems, [])
    entries, rest, problems = value_entries(pars, params, op_name, token)
    if problems:
        return Taken([], [], [], dict(params), [], problems, [])
    found = meant(pars, params, token)[0]
    if token.startswith("COMP:") or not token:
        return Taken(pars, pages, entries, rest,
                     [(given, name) for given, name in found.items() if given != name], [], [])
    # No component: the values of what is not there are no parameters either. One whose name
    # is a parameter of the operator is written, as it is without the declaration.
    def has(name):
        try:
            return built_in(token, name, params) is not None
        except (OSError, ValueError):
            return False
    lost = [given for given in found if not has(given)]
    return Taken([], [], [], {k: v for k, v in params.items() if k not in lost}, [], [],
                 [no_effect_message(op_name, token, lost)])


def design_custom_par_findings(builder_json):
    """td_validate's half: [(severity, message)] for every operator of a builder-shape
    design that carries custom parameters, at any depth. "error" = the builder refuses
    the build with this same message; "warning" = they have no effect there. The nodes
    are the ones the builder writes, each with the parameters it merges and the
    token it writes (core/design.py: an external .tox is a Base COMP, which
    carries them)."""
    return findings_in(_design.read(builder_json))


def findings_in(design):
    """``design_custom_par_findings`` of a design that is read already (``design.read``). A
    build asks it for the errors before it writes a file."""
    findings = []
    for node in design.in_design_order():
        raw = node.raw
        name = str(raw.get("name") or raw.get("path") or "?")
        if has_custom_pars(raw) and raw.get("palette"):
            findings.append(("warning", no_effect_message(name, f"palette '{raw['palette']}'")))
        elif has_custom_pars(raw):
            taken = take(raw, node.params_or_none(), name, node.written_token)
            findings.extend(("error", p) for p in taken.problems)
            findings.extend(("warning", w) for w in taken.warnings)
    return findings


# What a Script operator's callbacks hold to give it a parameter of its own.
# Read in TouchDesigner 2025.33550 from a loaded .tox with a Script CHOP: the control was there
# without a press of Setup Parameters, and a text without onCook left an error on the operator.
SCRIPT_FORM = ("def onCook(scriptOp):\n\treturn\n\ndef onSetupParameters(scriptOp):"
               "\n\tpage = scriptOp.appendCustomPage('Controls')"
               "\n\tpage.appendFloat('Speed')\n\treturn\n")


def no_effect_message(op_name, op_type, values=()) -> str:
    """The sentence for custom parameters no build writes. ``op_type``: the token of the
    operator ("TOP:noise"), or "palette 'bloom'". ``values``: the names under which the design
    gives them values, which are left out with them."""
    lead = f"operator '{op_name}' ({op_type}): custom parameters have no effect here"
    lost = (f" The values given for them ({', '.join(str(v) for v in values)}) are left out."
            if values else "")
    if str(op_type).startswith("palette "):
        return (f"{lead}; the component comes with its own, which its file declares. Put "
                f"yours on a component around it (e.g. type \"base\").{lost}")
    if str(op_type).lower().endswith(":script"):
        return (f"{lead}; a build writes them for a component only. A Script operator makes "
                f"its own in onSetupParameters, in its callbacks: "
                f"\"callbacks\": {json.dumps(SCRIPT_FORM)}. Keep an onCook in that text: without "
                f"one the operator has an error. Where the controls are not there after the "
                f"load, press Setup Parameters on the operator.{lost}")
    return (f"{lead}; a build writes them for a component only. Put them on a COMP "
            f"(e.g. type \"base\").{lost}")
