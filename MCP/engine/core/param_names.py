"""The name a parameter of a design is written under.

The builder writes a parameter under TouchDesigner's own name for it. A design may give
that name, the parameter's label ("Monochrome" for ``mono``) or one of a few aliases
("freq" for ``frequency`` on an LFO CHOP). This module is the step from the one to the
other, moved here as it is from ``param_name_resolver.py`` and ``toe_builder_bridge.py``
(ticket 104), so that a check of a design names a parameter with the code the build
writes it with:

  ``resolve_param_name(type, family, name)``
      the alias table, then the KB's parameter names and labels of that operator, else
      the name as given
  ``written_name(type, token, name, given names)``
      the same with the operator found by its build token, so that a parameter named in
      another letter case (ticket 156) or by its label in one word (ticket 172) is written
      under its own name on every operator, and with the sibling rule: a name that would
      land on another name the design gives too is kept as given
  ``records_of(token)``
      every parameter record the KB lists for the operator, groups and the names of
      sequences included (``core/param_groups.py`` reads them, ticket 248)
  ``codes_given(parameters, token)``
      the parameter each name of a design is written as, for whoever asks whether the
      design has set one
  ``take_file_link(parameters, file, token)``
      the three file-link names a build takes out of the parameters of a DAT that holds
      its own text in ``file`` (``DATS_WITH_OWN_TEXT_FILE``, ticket 154)
  ``item_list_names(token, parameters)``
      a field of a list operator given by its label, under its own name

The KB is ``KB/operators.json``, parsed once (``load_kb``). ``param_name_resolver.py``
keeps its public names and asks this module.
"""
from __future__ import annotations

import json
import re
from typing import Dict, Optional, Tuple

from . import item_lists as _item_lists
from . import menu_index as _menu_index
from . import param_values as _param_values

# The parsed KB by the path it was read from, and the name map of each operator asked for.
_kb_cache: Dict[str, dict] = {}
_param_cache: Dict[str, Dict[str, str]] = {}
# {build token: {lower-case name: the codes spelled so}} of the KB ``_codes_from``, the
# same with the labels in one word, and with the fields of each parameter (``fields_of``).
_codes_by_token: Dict[str, Dict[str, tuple]] = {}
_labels_by_token: Dict[str, Dict[str, tuple]] = {}
_fields_by_token: Dict[str, Dict[str, tuple]] = {}
_codes_from: Optional[dict] = None

# Parameters new in TouchDesigner 2025.33550 that the builder has measured itself and KB
# 0.2.2 does not list: those of its tables WRITTEN_WHEN_LEFT_OUT and NOT_KEPT_FROM_FILE
# (toe_builder_bridge.py, ticket 100). A test holds this list to the two.
MEASURED_CODES = {
    "POP:sphere": ("legacyorient",),
    "POP:pointfilein": ("splatformat",),
    "POP:texturemap": ("outsidenearfaru", "outsidenearfarv", "outsidenearfarw"),
}

# Names a list is split into (menu_values.VECTOR_PARAMS) that TouchDesigner takes on these
# operators and KB 0.2.2 does not list there (ticket 242). The records of the first eight
# lack a page the operator has, compared with the parameters measured on 2025.33550. The last
# are old names: sizex was read there as sizeu (ticket 43), sizey goes with it.
_XFORM = ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz", "px", "py", "pz")
_LIGHT = _XFORM + ("bgcolorr", "bgcolorg", "bgcolorb", "bgcolora")
TAKEN_BUT_NOT_LISTED = {
    "COMP:ambient": _LIGHT,
    "COMP:environment": _LIGHT,
    "COMP:constraint": _XFORM,
    "COMP:handle": _XFORM[3:],
    "COMP:sharedmemin": _XFORM,
    "COMP:sharedmemout": _XFORM,
    "COMP:select": ("offsetx", "offsety"),
    "POP:pointfilein": _XFORM[:6] + _XFORM[9:],
    "POP:rectangle": ("sizex", "sizey"),
}


def load_kb(path=None) -> dict:
    """``KB/operators.json`` (or the file at ``path``), parsed once per path. Raises what
    ``open`` and ``json.load`` raise when it cannot be read."""
    if path is None:
        from paths import KB_OPERATORS as path  # lazy: repo-root module
    key = str(path)
    if key not in _kb_cache:
        with open(path, 'r', encoding='utf-8') as f:
            _kb_cache[key] = json.load(f)
    return _kb_cache[key]


def codes_of(td_type: str) -> Dict[str, tuple]:
    """The parameters the KB lists for the operator whose build token is ``td_type``
    ("DAT:webserver"): {name in lower case: the codes spelled so}. Two codes under one name
    are two parameters that differ only by case (Annotate COMP ``opviewer``, ``Opviewer``).
    A record without a token (Annotate, Button and Slider COMP in KB 0.2.2) is found by the
    one made from its name (``menu_index.entry_key``)."""
    return _by_token()[0].get(td_type, {})


def labels_of(td_type: str) -> Dict[str, tuple]:
    """The labels the KB lists for the operator whose build token is ``td_type``, in one
    word as a design gives them: {"callbacksdat": the codes with that label}. Several
    codes share one label where TouchDesigner shows them on one line (Size: ``sx``,
    ``sy``)."""
    return _by_token()[1].get(td_type, {})


def fields_of(td_type: str) -> Dict[str, tuple]:
    """The fields of each parameter the KB lists for the operator whose build token is
    ``td_type``, in order: {"size": ("sizeu", "sizev")} for a Plane POP, {"size": ("size",)}
    for a Blur TOP. A parameter whose record does not say is left out."""
    return _by_token()[2].get(td_type, {})


def _one_word(label) -> str:
    """"Callbacks DAT" -> "callbacksdat": a label as a design gives it for a name."""
    return str(label or "").lower().replace(' ', '').replace('-', '').replace('_', '')


def _by_token() -> Tuple[Dict[str, Dict[str, tuple]], ...]:
    """(the codes, the labels, the fields) of every operator of the KB, by build token."""
    global _codes_by_token, _labels_by_token, _fields_by_token, _codes_from
    kb = load_kb()
    if _codes_from is not kb:
        found: Dict[str, Dict[str, tuple]] = {}
        found_labels: Dict[str, Dict[str, tuple]] = {}
        found_fields: Dict[str, Dict[str, tuple]] = {}
        operators = kb.get('operators', []) or []
        for op in sorted(operators, key=lambda op: not op.get('build_token')):
            token = _menu_index.entry_key(op)
            if token in found and not op.get('build_token'):
                continue            # the name of a retired operator is another's token now
            codes, labels = found.setdefault(token, {}), found_labels.setdefault(token, {})
            fields = found_fields.setdefault(token, {})
            for param in op.get('parameters', []) or []:
                code = param.get('code')
                its_fields = param.get('tuple_components') or (param.get('type') and [code])
                if code and its_fields:
                    fields.setdefault(code.lower(), tuple(its_fields))
                if code and code not in codes.get(code.lower(), ()):
                    codes[code.lower()] = codes.get(code.lower(), ()) + (code,)
                label = _one_word(param.get('display_name'))
                if code and label and code not in labels.get(label, ()):
                    labels[label] = labels.get(label, ()) + (code,)
        _codes_by_token, _labels_by_token, _codes_from = found, found_labels, kb
        _fields_by_token = found_fields
    return _codes_by_token, _labels_by_token, _fields_by_token


# {build token: [(code, record)]} of the KB ``_records_from``: every parameter record, in
# the KB's order (``records_of``). Apart from ``_by_token``, which only the names need.
_records_by_token: Dict[str, list] = {}
_records_from: Optional[dict] = None


def records_of(td_type: str) -> list:
    """Every parameter record the KB lists for the operator whose build token is
    ``td_type``, as [(code, record)] in the KB's order: the parameters, the groups that
    stand for several of them (``tuple_group``) and the names that count the blocks of a
    sequence. The operator is found as ``codes_of`` finds it."""
    global _records_by_token, _records_from
    kb = load_kb()
    if _records_from is not kb:
        found: Dict[str, list] = {}
        for op in sorted(kb.get('operators', []) or [], key=lambda op: not op.get('build_token')):
            token = _menu_index.entry_key(op)
            if token in found and not op.get('build_token'):
                continue            # the name of a retired operator is another's token now
            found.setdefault(token, []).extend(
                (param.get('code'), param) for param in op.get('parameters', []) or []
                if param.get('code'))
        _records_by_token, _records_from = found, kb
    return _records_by_token.get(td_type, [])


def _build_param_map(op_name: str, family: str) -> Dict[str, str]:
    """Build parameter mapping for a specific operator."""
    kb = load_kb()

    param_map = {}

    for operator in kb.get('operators', []):
        if operator.get('name', '').lower() == op_name.lower():
            params = operator.get('parameters', [])

            # PASS 1 — code IDENTITIES (code -> code). These WIN: a real TD param code
            # must always resolve to itself, never be shadowed by another param's
            # display-name. (Several ops carry multiple params whose display normalizes
            # to the same token, e.g. Camera COMP has codes s / scale / ps / pscale all
            # labelled "Scale"/"Uniform Scale"; without identity precedence the user's
            # real `scale` was remapped to `ps` and dropped.)
            for param in params:
                code = param.get('code', '')
                if code:
                    param_map[code.lower()] = code

            # PASS 2 — display-name aliases, only where they don't shadow a real code.
            for param in params:
                code = param.get('code', '')
                display_name = param.get('display_name', '')
                if not code or not display_name:
                    continue
                norm = _one_word(display_name)
                if norm and norm not in param_map:
                    param_map[norm] = code
                # Also add without trailing numbers for user convenience (gap-fill only).
                norm_no_num = re.sub(r'\d+$', '', norm)
                if norm_no_num and norm_no_num not in param_map:
                    param_map[norm_no_num] = code

            break

    return param_map


def _get_op_key(op_type: str, family: str) -> str:
    """Get cache key for operator."""
    return f"{op_type.lower()}_{family.lower()}"


def _kb_op_name(op_type: str, op_family: str) -> str:
    """Build the KB operator-name lookup key from a td_create-style op_type.

    Strips a trailing family suffix so "renameCHOP" yields "Rename Chop" (matched
    case-insensitively against the KB's "Rename CHOP") and not the title()-mangled
    "Renamechop Chop". A bare-family op_type ("CHOP") names no specific operator;
    return the family alone so the KB lookup misses cleanly instead of on a
    nonsense "Chop Chop" key. Both resolve_param_name and get_all_aliases MUST
    build their _param_cache entries through this helper: they share the cache,
    so a divergent key construction lets whichever runs first poison the other.
    """
    _ot = op_type
    for _fam in ("CHOP", "TOP", "SOP", "COMP", "DAT", "MAT", "POP"):
        if _ot.lower().endswith(_fam.lower()) and len(_ot) > len(_fam):
            _ot = _ot[:-len(_fam)]
            break
    if _ot.lower() == op_family.lower():
        return op_family
    return f"{_ot} {op_family}".replace('_', ' ').strip().title()


# ============================================================================
# USER-FRIENDLY ALIASES
# These are explicit overrides for common user inputs that don't match
# display names exactly. Manually curated based on common usage patterns.
#
# INVARIANT: an alias TARGET must be a real TD parameter code. An alias whose
# target does not exist silently DROPS the parameter (the builder emits a bogus
# code TD ignores on load). W3a removed three stale blocks that violated this —
# each remapped a real code onto a non-existent one, proven against the live-TD
# capture (build gate Track A):
#   trim_chop  start/end/source -> t0start/t0end/t0source  (Trim CHOP uses start/end)
#   blur_top   size/filtersize  -> filterwidth             (Blur TOP uses size)
#   hsvadjust  hueoffset        -> hueoff                   (HSV Adjust uses hueoffset)
# When adding an alias, verify the target against operator_ground_truth params.
# ============================================================================

USER_FRIENDLY_ALIASES = {
    # LFO CHOP - common abbreviations
    "lfo_chop": {
        "freq": "frequency",
        "amp": "amp",  # already correct
        "type": "wavetype",
    },

    # Level TOP - users say "brightness" meaning brightness1 (Pre page)
    "level_top": {
        "brightness": "brightness1",  # Primary brightness (Pre page)
        "gamma": "gamma1",  # Primary gamma (Pre page)
        # brightness2/gamma2 are on Post page, less commonly used
    },

    # Noise TOP/CHOP - common abbreviations
    "noise_top": {
        "amp": "amp",
        "amplitude": "amp",
        "harmonics": "harmon",
        "roughness": "rough",
        "exponent": "exp",
    },
    "noise_chop": {
        "amp": "amp",
        "amplitude": "amp",
        "harmonics": "harmon",
        "roughness": "rough",
        "exponent": "exp",
    },

    # Transform TOP
    "transform_top": {
        "scale": "sx",  # When user says "scale", they usually mean uniform scale
        "scalex": "sx",
        "scaley": "sy",
        "translatex": "tx",
        "translatey": "ty",
        # no row for a turn: its one angle is core/one_plane.py's (ticket 291)
    },

    # Composite TOP
    "composite_top": {
        "operation": "operand",
        "op": "operand",
    },

    # Constant CHOP
    "constant_chop": {
        "name0": "const0name",
        "value0": "const0value",
        "name1": "const1name",
        "value1": "const1value",
        "name2": "const2name",
        "value2": "const2value",
        "name3": "const3name",
        "value3": "const3value",
    },

    # Audio Device In CHOP
    "audio_device_in_chop": {
        "numchans": "channels",
        "numchannels": "channels",
    },
    "audiodevin_chop": {
        "numchans": "channels",
        "numchannels": "channels",
    },

    # Math CHOP
    "math_chop": {
        "combine": "combine",
        "matchby": "matchby",
    },

    # Circle TOP
    "circle_top": {
        "radius": "radius1",
    },

    # CHOP To TOP
    "chopto_top": {
        "colormap": "colormap",
    },

    # Null TOP - reference parameter
    "null_top": {
        "top": "top",
        "input": "top",
    },

    # Select CHOP - reference parameter
    "select_chop": {
        "chop": "chop",
        "input": "chop",
    },

    # Feedback TOP
    "feedback_top": {
        "targetop": "top",
        "target": "top",
    },

    # Kaleidoscope TOP
    "kaleidoscope_top": {
        "numcopies": "copies",
        "copies": "copies",
    },

    # Displace TOP
    "displace_top": {
        "displaceamplitude": "displaceweight",
        "amplitude": "displaceweight",
    },

    # Bloom TOP
    "bloom_top": {
        "strength": "bloomstrength",
        "threshold": "bloomthresh",
    },
}


def resolve_param_name(op_type: str, op_family: str, user_param: str) -> str:
    """
    Resolve a user-provided parameter name to TD internal name.

    This function uses multiple strategies:
    1. Check user-friendly aliases (explicit overrides)
    2. Check KB-derived mappings (display_name -> code)
    3. Return original if no mapping found

    Args:
        op_type: Operator type (e.g., "lfo", "level", "noise")
        op_family: Operator family (e.g., "CHOP", "TOP", "SOP")
        user_param: User-provided parameter name

    Returns:
        TD internal parameter name

    Examples:
        >>> resolve_param_name("lfo", "CHOP", "freq")
        'frequency'
        >>> resolve_param_name("level", "TOP", "brightness")
        'brightness1'
        >>> resolve_param_name("noise", "TOP", "amplitude")
        'amp'
    """
    op_key = _get_op_key(op_type, op_family)
    param_lower = user_param.lower().strip()

    # 1. Check user-friendly aliases first (highest priority)
    if op_key in USER_FRIENDLY_ALIASES:
        aliases = USER_FRIENDLY_ALIASES[op_key]
        if param_lower in aliases:
            return aliases[param_lower]

    # 2. Check if it's already a valid TD param name (identity)
    # Build KB param map if not cached
    if op_key not in _param_cache:
        _param_cache[op_key] = _build_param_map(_kb_op_name(op_type, op_family), op_family)

    kb_map = _param_cache.get(op_key, {})

    # Check if param is in KB mappings
    if param_lower in kb_map:
        return kb_map[param_lower]

    # 3. Return original if no mapping found
    return user_param


def get_all_aliases(op_type: str, op_family: str) -> Dict[str, str]:
    """
    Get all parameter aliases for an operator.

    Returns combined dict of user-friendly aliases and KB-derived mappings.
    """
    op_key = _get_op_key(op_type, op_family)

    result = {}

    # Add KB mappings
    if op_key not in _param_cache:
        _param_cache[op_key] = _build_param_map(_kb_op_name(op_type, op_family), op_family)

    result.update(_param_cache.get(op_key, {}))

    # Add user-friendly aliases (override KB)
    if op_key in USER_FRIENDLY_ALIASES:
        result.update(USER_FRIENDLY_ALIASES[op_key])

    return result


def written_name(op_type: str, td_type: str, given: str, given_lower, resolve=None) -> str:
    """The name the writer writes parameter ``given`` under, on an operator whose design
    type is ``op_type`` and whose token is ``td_type`` ("CHOP:lfo").

    A name that is a parameter of the operator but for its letter case is written as that
    parameter: TouchDesigner does not read a built-in parameter under another case (seen
    on 2025.33550). The operator is found by its token, since the name made from its type
    word misses every KB name of another make ("Web Server DAT"). A name spelled exactly
    is never changed, and one that fits two parameters is not guessed (ticket 156). A name
    that is no parameter of the operator but the label of exactly one, in one word, is
    written as that parameter, for the same reason: "callbacksdat" on an Ableton Link CHOP
    (ticket 172). A label with its spaces stays as given, and the build names it.

    ``given_lower`` are all the names the design gives for the operator, in lower case.
    The sibling rule: a name whose alias lands on ANOTHER name the design gives too
    (Group POP ``group`` -> ``grname``, both given) is kept as given. Writing both would
    put the same line in the file twice, and TouchDesigner reads the last one only.

    ``resolve`` stands in for ``resolve_param_name`` (the builder hands over its own)."""
    # Extract family from TD type (e.g., "CHOP:analyze" -> "CHOP")
    family = td_type.split(":")[0] if ":" in td_type else None
    op_type_short = op_type.split(':')[-1] if ':' in op_type else op_type
    name = (resolve or resolve_param_name)(op_type_short, family or "", given)
    if str(name).lower() == str(given).lower():
        try:
            spelled = codes_of(td_type).get(str(given).lower(), ())
        except (OSError, ValueError):       # no KB to ask: the resolver's answer stands
            spelled = ()
        if not spelled and str(given).lower() in MEASURED_CODES.get(td_type, ()):
            spelled = (str(given).lower(),)
        if not spelled:
            try:
                spelled = labels_of(td_type).get(str(given).lower(), ())
            except (OSError, ValueError):
                spelled = ()
        if len(spelled) == 1:
            name = spelled[0]
        elif spelled:
            name = given
    if (name != given
            and str(name).lower() in given_lower
            and str(name).lower() != str(given).lower()):
        name = given
    return name


def codes_given(params: dict, td_type: str) -> Dict[str, str]:
    """{name as the design gives it: the parameter it is written as, in lower case} for the
    parameters of one operator (``written_name``). For whoever asks whether the design has
    set a parameter itself: the builder before it docks a helper DAT and links it, the
    layout, and the engine's reading of what a build writes (``design.value_of``)."""
    given_lower = {str(name).lower() for name in params}
    codes = {}
    for name in params:
        code = name
        if isinstance(name, str):
            try:
                code = written_name(td_type, td_type, name, given_lower)
            except (OSError, ValueError, ImportError):      # no KB to ask
                pass
        codes[name] = str(code).lower()
    return codes


# Ticket 17: a DAT's file link. The builder takes these out of the parameters and writes
# the link itself (a linked build) or embeds the file's text (a standalone build).
DAT_FILE_LINK_PARAMS = ("file", "syncfile", "loadonstart")

# Ticket 154: the DATs whose `file` is their own text: TouchDesigner loads the file into
# the DAT, and gives each `syncfile` and `loadonstart` beside `file` (a test holds this
# list against the KB). Only these have a file link. Every other DAT reads or writes its
# `file` at run time (File In, Media File Info, MPCDI, Clip, File Out DAT) and keeps it as
# the design gives it, and so does a DAT this list does not know: nothing is dropped.
DATS_WITH_OWN_TEXT_FILE = frozenset((
    "DAT:text", "DAT:table", "DAT:execute", "DAT:chopexec", "DAT:datexec", "DAT:opexec",
    "DAT:panelexec", "DAT:parexec", "DAT:pargroupexec"))


def constant_file(value) -> Optional[str]:
    """The path a value of ``file`` is, given as a text or as ``{"value": <text>}``; None for
    an expression, for ``{"raw": X}``, which is written as it stands, and for what is no
    text (ticket 265)."""
    if isinstance(value, dict):
        if _param_values.is_raw(value):
            return None
        try:
            value, expr, _promote = _param_values.value_and_expr("", "file", value)
        except ValueError:              # no value at all: the checks of the parameters say so
            return None
        if expr:
            return None
    return value if isinstance(value, str) else None


def text_file(params: dict, op_file, token: str) -> Optional[str]:
    """The file the DAT of build token ``token`` has its own text in, as the design gives it:
    the operator's own ``file`` field, else the parameter ``file``, each only as a constant
    (``constant_file``). None for a DAT that keeps no text of its own in ``file`` and one that
    names none."""
    if token not in DATS_WITH_OWN_TEXT_FILE:
        return None
    under = [value for key, value in params.items() if str(key).lower() == "file"]
    return next(filter(None, map(constant_file, (op_file, *under[-1:]))), None)


def file_expression(params: dict, op_file, token: str) -> bool:
    """Whether the design gives the ``file`` of such a DAT as an expression, and no constant
    path beside it: what it names is known only when it runs."""
    if token not in DATS_WITH_OWN_TEXT_FILE or text_file(params, op_file, token):
        return False
    under = [value for key, value in params.items() if str(key).lower() == "file"]
    return any(isinstance(value, dict) and not _param_values.is_raw(value)
               and constant_file(value) is None for value in (op_file, *under[-1:]) if value)


def take_file_link(params: dict, op_file, token: str) -> Optional[dict]:
    """Take a DAT's file-link parameters out of ``params`` (changed in place).

    -> what was taken, by lower-case name, when the DAT of build token ``token`` holds its
    own text in a file it names (``text_file``; ``op_file`` is the operator's own ``file``
    field); else None, and the parameters taken are put back: at the end and under their
    lower-case names.

    Any other DAT gives up nothing: its ``file`` stays a parameter, and its operator field
    ``file`` becomes the parameter ``file`` unless the design gives that too."""
    if token not in DATS_WITH_OWN_TEXT_FILE:
        if isinstance(op_file, str) and op_file and \
                not any(str(k).lower() == "file" for k in params):
            params["file"] = op_file
        return None
    path = text_file(params, op_file, token)
    taken = {}
    for key in list(params):
        if str(key).lower() in DAT_FILE_LINK_PARAMS:
            taken[str(key).lower()] = params.pop(key)
    if path is None:
        params.update(taken)  # nothing to link (or an expression form): unchanged
        return None
    return taken


def item_list_names(td_type: str, params: dict, resolve=None) -> Tuple[dict, Optional[tuple]]:
    """The parameters of a list operator (the points of a Line POP, the layers of a Layer
    Mix TOP) with each field given by its label ("Position") under its own name
    (``pt0pos``): -> (parameters, None). On any other operator the parameters come back
    as they are.

    A field given both ways is no design a build writes: -> (``params``, (label, name))."""
    if not _item_lists.is_item(td_type, "pt" if td_type.startswith("POP:") else "lay"):
        return params, None
    # a field may be given by its label ("Position"), like any other parameter
    fam, _, kind = td_type.partition(":")
    resolve = resolve or resolve_param_name
    found = {c: resolve(kind, fam, c) for c in params
             if isinstance(c, str) and re.search(r"[A-Z /]", c)
             and not _item_lists.is_item(td_type, c)}
    found = {c: code for c, code in found.items() if _item_lists.is_item(td_type, code)}
    for c, code in found.items():
        if code in params:
            return params, (c, code)
    return {found.get(c, c): v for c, v in params.items()}, None
