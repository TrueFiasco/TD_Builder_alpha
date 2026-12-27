"""Which keys of an operator do something there, and the way that works for one that does not.

A design writes an operator as an object: ``name``, ``type``, ``parameters``, ``position``
and a few more. A key that no build reads is dropped, and the file looks finished without
it (tickets 250 and 281). What an operator reads depends on the operator: ``sync`` only a
DAT, ``keys`` only an operator that has that helper DAT, ``operators`` only a component. The
build compared every operator with one list for all of them, td_validate with none, and the
hint could name a key that does nothing either.

``findings(parts)`` is asked by td_validate and by both builders, so they say the same
sentences. All of them are warnings. Operators and wires under a key nobody reads are more
than that, parts of the design that would be missing from the file, and
``design_parts.settle`` refuses them (``design_parts.listed_unread``).

  ``KEY_NOT_READ``          one sentence for each operator that has such keys: all of them by
                            name, then what to write in their place. It names only what this
                            operator reads, never a remark (``design.REMARK_KEYS``), and the
                            design's own values, so that it can be followed word by word.
  ``TEXT_AMONG_PARAMETERS`` a shader, a script or rows under ``parameters``, where a line of
                            that name does nothing.
  ``PLACE_IN_THE_SCENE``    three numbers for ``position``, which has two: the place in the
                            network and not the one in the scene.
  ``TABLE_IN_ONE_COLUMN``   the text of a Table DAT with commas in place of tabs.

What needs the knowledge base (is this a parameter of the operator?) is left out without
one; the keys are named all the same.
"""
from __future__ import annotations

import csv
import difflib
import json
from typing import Any, List, Optional, Tuple

from . import custom_pars as _custom_pars
from . import dat_files as _dat_files
from . import design as _design
from . import design_parts as _parts
from . import item_lists as _item_lists
from . import menu_values as _menus
from . import node_layout as _layout
from . import operator_flags as _flags
from . import param_names as _names
from . import unused_stages as _stages

# Read on every operator, or judged by a rule of its own (``uniforms`` by glsl_uniforms,
# ``file`` by dat_files, ``keep_helpers`` by unused_stages, the fields of a text and the
# lists of what is inside by design_parts).
_READ = frozenset((
    "name", "type", "family", "parent", "position", "flags", "parameters", "params",
    "expressions", "inputs", "uniforms", "palette", "external_tox", "externaltox",
    "customPars", "custom_pars", "customPages", "file", _stages.KEEP,
    *_design.INSIDE_KEYS, *_parts.TEXT_FIELDS))
# What td_convert writes beside them, and what older tools did.
_WRITTEN_BY_TOOLS = frozenset(("path", "td", "extra_files", "python_class", "build_token"))
# Words for a key a design means by another one. A word for a text is in ``_FOR_A_TEXT``.
_MEANT = {"optype": "type", "operatortype": "type", "pars": "parameters",
          "pos": "position", "externaltoxpath": "external_tox", "embedtox": "external_tox",
          "toxpath": "external_tox", "wiredto": "inputs"}
_FOR_A_TEXT = ("code", "source", "python", "glsl", "glslcode", "shadercode", "shadertext",
               "fragmentshader", "pixelcode")
_HEADINGS = ("header", "headers", "headings", "columns", "columnnames")
_NEAR = 0.8         # how alike two words are for one to be a misspelling of the other
_COORDINATES = ("nodex", "nodey", "x", "y")


def _squeezed(key) -> str:
    return str(key).replace("_", "").replace("-", "").replace(" ", "").lower()


def _named(keys) -> str:
    keys = list(keys)
    return keys[0] if len(keys) == 1 else f"{', '.join(keys[:-1])} and {keys[-1]}"


def _pairs(pairs) -> str:
    """``"period": 2, "amp": 1``: as the design would write them; a long value is left out."""
    said = []
    for key, value in pairs:
        text = json.dumps(value, ensure_ascii=False, default=str)
        said.append(f'"{key}": {text}' if len(text) <= 60 else f'"{key}"')
    return ", ".join(said)


# --------------------------------------------------------------------------------------
# What an operator reads
# --------------------------------------------------------------------------------------

def _known(node, specs) -> set:
    """The keys this operator reads, those another rule judges, remarks and the tools'."""
    known = set(_READ | _WRITTEN_BY_TOOLS) | set(_design.REMARK_KEYS)
    known |= _parts.helper_fields(node, specs)
    return known | {"sync"} if _parts.is_dat(node) else known


def _offered(node, specs) -> set:
    """The keys a hint may name: they do something on this operator."""
    loads = node.is_palette or node.is_external
    comp = node.is_container or node.written_token.startswith("COMP:")
    offered = {"name", "type", "family", "parent", "position", "inputs", "palette"}
    if not node.is_palette:
        offered |= {"parameters", "params", "expressions"}
        offered |= {"customPars"} if comp else set()
    if not loads:
        offered |= {"flags"} | _parts.helper_fields(node, specs)
        offered |= {"operators", "connections", "containers", "external_tox"} if comp else set()
    return offered | {"file", "sync", *_parts.SCRIPT_FIELDS} if _parts.is_dat(node) else offered


def _parameter(node, key: str, value) -> Optional[str]:
    """The name to write ``key`` under among the parameters of this operator, or None: a
    parameter, a list the build splits into some, or the label of one."""
    token = node.written_token
    if not token:
        return None
    low = str(key).lower()
    if key in _custom_pars.declared_names(node.raw) or _item_lists.is_item(token, str(key)):
        return key
    try:
        codes = _names.codes_of(token)
    except (OSError, ValueError):
        return None
    if len(codes.get(low, ())) == 1:
        return codes[low][0]
    if low in codes or low in _names.TAKEN_BUT_NOT_LISTED.get(token, ()):
        return key
    split = _menus.component_names(key, value, token)
    if split and (split[0] in codes or _menus.is_resolution(key) and token.startswith("TOP:")):
        return key
    written = _names.written_name(token, token, str(key), {low})
    return written if str(written).lower() in codes else None


# --------------------------------------------------------------------------------------
# The keys nobody reads
# --------------------------------------------------------------------------------------

def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _instead(parts, node, key: str, value, specs, offered, under, flags) -> Tuple[str, str]:
    """(what stands behind the key in the sentence, a sentence of advice), either may be "".
    A parameter or a flag goes to ``under`` or ``flags``, which are said together."""
    word, token = _squeezed(key), node.written_token
    if word == "tile" or word in ("nodex", "nodey"):
        place = value if word == "tile" and isinstance(value, list) else None
        if node.raw.get("position") is not None:
            return "", 'Its "position" is read.'
        if place and len(place) >= 2 and all(map(_is_number, place[:2])):
            return "", f'Write {_pairs([("position", place[:2])])} beside "name".'
        return "", 'Write "position": [x, y] beside "name", with both numbers.'
    if word in _flags.NAMES + (_flags.SHOWN,) and "flags" in offered:
        flags.append((word, value))
        return "", (f'"{word}" is a parameter of this operator too, which goes under '
                    f'"parameters".' if _parameter(node, word, value) else "")
    if word in _HEADINGS and _parts.is_table(node):
        return "", 'The headings of a table are the first row of its "rows".'
    name = _parameter(node, key, value)
    if name is not None:
        if _menus.is_pulse(token, name):
            return "", _menus.pulse_advice(node.name, name)
        under.append((name, value))
        return "", ""
    if word in ("x", "y") and node.raw.get("position") is None:
        return "", 'Write "position": [x, y] beside "name", with both numbers.'
    if word.endswith("dat") and isinstance(value, str):
        link = _parts.link_parameter(node, word[:-3], specs)
        if link:
            under.append((link, value))
            return "", ""
    if isinstance(value, str) and word.endswith(("path", "file", "filename")):
        if "file" in offered:
            return "", f'Write {_pairs([("file", value)])} beside "name".'
        file = _parameter(node, "file", value)
        if file:
            under.append((file, value))
            return "", ""
        if not (node.is_palette or node.is_external):
            return "", _dat_files.instead_of_file(parts, node, value).strip()
    if word in _FOR_A_TEXT:
        field = _parts.text_field(node, "", value, specs)
        return (f" (did you mean '{field}'?)", "") if field else ("", "")
    meant = _MEANT.get(word) or ("customPars" if "custom" in word else _near(key, offered))
    if meant is None and isinstance(value, dict) and any(
            _parameter(node, k, v) for k, v in value.items() if isinstance(k, str)):
        meant = "parameters"
    return (f" (did you mean '{meant}'?)", "") if meant in offered and meant != key else ("", "")


def _near(key: str, offered) -> Optional[str]:
    near = difflib.get_close_matches(_squeezed(key), [_squeezed(k) for k in offered], 1, _NEAR)
    return next((k for k in sorted(offered) if near and _squeezed(k) == near[0]), None)


def _unread(node, specs) -> List[str]:
    """The keys of ``node`` that do nothing there. ``null`` says that a thing is not given."""
    raw, known = node.raw, _known(node, specs)
    placed = _layout.placed_by_node_xy(raw)
    unread = []
    for key, value in raw.items():
        if not isinstance(key, str) or key.startswith("_") or value is None:
            continue
        if key == "network" and value and not isinstance(value, dict):
            unread.append(key)
        elif key in ("nodeX", "nodeY") and placed:
            continue
        elif key == "sync" and not value or key == "palette_runtime" and (
                not value or node.is_palette):
            continue
        elif key not in known:
            unread.append(key)
        elif key == "label" and value and not node.is_palette and _parameter(node, key, value):
            unread.append(key)          # a remark on most operators, the text on a Button COMP
    return unread


def _keys_of(parts, node, specs) -> Optional[str]:
    """The sentence for the keys of ``node`` that do nothing, or None."""
    unread = _unread(node, specs)
    if not unread:
        return None
    offered, shown, ways, under, flags = _offered(node, specs), [], [], [], []
    for key in unread:
        behind, way = _instead(parts, node, key, node.raw[key], specs, offered, under, flags)
        shown.append(f"'{key}'{behind}")
        ways.append(way)
    ways = ([f'Write {_pairs(under)} under "parameters".'] if under else []) + (
        [f'Write {_pairs(flags)} under "flags".'] if flags else []) + ways
    ways = " ".join(dict.fromkeys(way for way in ways if way))
    return (f"'{node.rel_path}': the builder does not read {_named(shown)}, so "
            f"{'it has' if len(unread) == 1 else 'they have'} no effect.{ways and ' ' + ways}")


# --------------------------------------------------------------------------------------
# A text under "parameters"
# --------------------------------------------------------------------------------------

def _texts_among_parameters(node, specs) -> List[str]:
    """One sentence for each shader, script or list of rows ``node`` gives as a parameter it
    does not have. The line is written as given and does nothing."""
    token = node.written_token
    params = node.params_or_none() if token else None
    if not params:
        return []
    try:
        known = bool(_names.codes_of(token))        # not every operator is in the KB
    except (OSError, ValueError):
        known = False
    said = []
    for key, value in params.items():
        rows = _parts.is_rows(key, value)
        if not rows and not _parts.is_text_among_parameters(key, value) and not (
                _squeezed(key) in _FOR_A_TEXT and isinstance(value, str) and value.strip()):
            continue
        name = _parameter(node, key, value)     # "rows" of a Table DAT is one number
        if (name or not known) and not rows:
            continue
        field = _parts.text_field(node, key, value, specs)
        beside = field and _parts.text_beside(node, field, specs)
        way = (f'Take it out: the one that is used stands beside "name", as "{beside}".'
               if beside else f'Write it beside "name", as "{field}".' if field else
               'This operator holds no text: put it in a Text DAT, as its "content".')
        why = f"\"{name}\" of a {token} holds one value" if name else \
            f"\"{key}\" is no parameter of a {token}"
        said.append(f"'{node.rel_path}': {why}, so the "
                    f"{'rows' if rows else 'text'} under \"parameters\" "
                    f"{'have' if rows else 'has'} no effect. {way}")
    return said


# --------------------------------------------------------------------------------------
# A place in the scene
# --------------------------------------------------------------------------------------

def _place_in_the_scene(node) -> Optional[str]:
    """The sentence for a third number of ``position``, or None. The four numbers td_convert
    writes, under ``tile`` or not, are the place and the size of the tile."""
    at = node.raw.get("position")
    if isinstance(at, dict) and "tile" not in at:
        at = [at.get("x"), at.get("y"), at.get("z")]
    if not isinstance(at, (list, tuple)) or len(at) != 3 or not all(map(_is_number, at)) \
            or not any(at):
        return None
    said = (f"'{node.rel_path}': \"position\" is the place in the network, two numbers, so "
            f"{_short(at[2])} is not read.")
    if node.is_palette or not _has_depth(node.written_token):
        return said if at[2] else None
    return (f"{said} The place in the scene is under \"parameters\": "
            f"{_pairs(zip(('tx', 'ty', 'tz'), at))}.")


def _short(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _has_depth(token: str) -> bool:
    if not token.startswith("COMP:"):
        return False
    if "tz" in _names.TAKEN_BUT_NOT_LISTED.get(token, ()):
        return True
    try:
        return "tz" in _names.codes_of(token)
    except (OSError, ValueError):
        return False


# --------------------------------------------------------------------------------------
# A table with commas
# --------------------------------------------------------------------------------------

def _in_one_column(node, table_data) -> Optional[str]:
    """The sentence for the text of a Table DAT that is cut at commas, or None: every line
    of it has one, none has a tab, and they are not the commas of a sentence. The text of a
    DAT that names a .csv is that file's."""
    if not _parts.is_table(node) or str(_parts.named_file(node) or "").lower().endswith(".csv"):
        return None
    field, text = next(iter(_parts.table_places(node.raw, table_data, node.name)), (None, None))
    if not isinstance(text, str) or "\t" in text:
        return None
    lines = [line for line in text.splitlines() if line.strip()]
    if not all("," in line for line in lines) or all(
            line.count(",") == 1 and ", " in line for line in lines):
        return None
    rows = list(csv.reader(lines[:2], skipinitialspace=True))
    more = ", ..." if len(lines) > 2 else ""
    example = f"[{', '.join(json.dumps(row, ensure_ascii=False) for row in rows)}{more}]"
    return (f"'{node.rel_path}': the text in \"{field}\" has commas and no tab. The cells of a "
            f"Table DAT stand between tabs, so the table has one column. Give a list for each "
            f"row in place of \"{field}\", \"rows\": {example}, or put tabs between the cells.")


def findings(parts) -> List[Tuple[str, str]]:
    """What both tools warn about: [(td_validate's code, the sentence)], in the order of
    the design. Nothing for a design that no build writes."""
    if parts.problems:
        return []
    specs, said = _layout.load_docked_specs(), []
    table_data: Any = parts.design.network.get("table_data")
    for node in parts.design.in_design_order():
        if node.kind == "parent":               # made up for a "parent" nobody describes
            continue
        said += [("KEY_NOT_READ", _keys_of(parts, node, specs))]
        said += [("TEXT_AMONG_PARAMETERS", one) for one in _texts_among_parameters(node, specs)]
        said += [("PLACE_IN_THE_SCENE", _place_in_the_scene(node)),
                 ("TABLE_IN_ONE_COLUMN", _in_one_column(node, table_data))]
    return [(code, sentence) for code, sentence in said if sentence]
