"""The name a parameter of a design is written under.

The builder writes a parameter under TouchDesigner's own name for it. A design may give
that name, the parameter's label ("Monochrome" for ``mono``) or one of a few aliases
("freq" for ``frequency`` on an LFO CHOP). This module is the step from the one to the
other, moved here as it is from ``param_name_resolver.py`` and ``toe_builder_bridge.py``
(ticket 104), so that a check of a design names a parameter with the code the build
writes it with:

  ``name_step(type, token, name, given names)``
      where a name leads, as a ``Lead``: the parameter it is written as, or why its value is
      left out. The one place both tools ask (tickets 261 and 273)
  ``lead(token, name, value)``
      the same for one name by itself: the table of words, then the KB's names and labels of
      the operator with that build token, else the name as given
  ``written_name(type, token, name, given names)``, ``resolve_param_name(type, family, name)``
      the name alone, as text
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
from typing import Dict, NamedTuple, Optional, Tuple

from . import item_lists as _item_lists
from . import menu_index as _menu_index
from . import menu_rule as _menu_rule
from . import op_types as _op_types
from . import param_values as _param_values
from . import repeating_blocks as _blocks

# The parsed KB by the path it was read from, and what ``_words_of`` made of it.
_kb_cache: Dict[str, dict] = {}
_param_cache: Dict[str, tuple] = {}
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
    return re.sub(r"[\s_-]+", "", str(label or "").lower())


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


# ============================================================================
# THE TABLE OF WORDS
# Words people write for a parameter that are neither its name nor its label, by the
# operator's build token, so that every spelling of a type ("lfo" with a family, "CHOP:lfo",
# "lfoCHOP") finds them (ticket 261). Asked before the knowledge base, so they hold without
# one too.
#
# RULE: a word leads to a parameter of that operator, or to a row of several that
# ``core/param_groups.py`` has a place or a sentence for. A word that is a parameter's own
# label needs no row where the knowledge base is there. A line under a name the operator does
# not have is dropped by TouchDesigner without a word; 19 of 53 rows led to one until ticket
# 261. ``tests/engine/test_words_for_a_parameter.py`` holds each row against the knowledge
# base. The one angle of an operator that turns in one plane is ``core/one_plane.py``'s.
# ============================================================================

_NOISE = {"amplitude": "amp", "harmonics": "harmon", "roughness": "rough", "exponent": "exp"}
USER_FRIENDLY_ALIASES = {
    "CHOP:lfo": {"freq": "frequency", "type": "wavetype"},
    "TOP:level": {"brightness": "brightness1", "gamma": "gamma1"},      # those of the Pre page
    "TOP:noise": _NOISE,
    "CHOP:noise": _NOISE,
    "TOP:transform": {"scalex": "sx", "scaley": "sy", "translatex": "tx", "translatey": "ty"},
    "TOP:comp": {"operation": "operand", "op": "operand"},
    "CHOP:constant": {f"{field}{n}": f"const{n}{field}"
                      for n in range(4) for field in ("name", "value")},
    "CHOP:audiodevin": {"numchans": "numchan", "numchannels": "numchan"},
    "CHOP:select": {"input": "chops"},
    "TOP:feedback": {"target": "top", "targetop": "top"},
    "TOP:displace": {"amplitude": "displaceweight", "displaceamplitude": "displaceweight"},
    "TOP:bloom": {"strength": "bloomintensity", "threshold": "bloomthreshold"},
}

# Words that lead nowhere on their operator, with what does what they ask for: the value is
# left out, and both tools say this behind the word and the value.
_WIRE_IT = ("A Null TOP takes its picture from a wire: name the operator in \"connections\", "
            "{\"from\": \"<its name>\", \"to\": \"<this one>\"}.")
LEADS_NOWHERE = {
    "TOP:null": {"top": _WIRE_IT, "input": _WIRE_IT},
    "CHOP:math": {"combine": "chanop combines the channels of each CHOP, chopop the CHOPs with "
                             "each other: give the value to the one meant."},
    "TOP:chopto": {"colormap": "Its colours are the channels of the CHOP (dataformat). A Lookup "
                               "TOP wired behind it gives them the colours of another picture."},
}


class Lead(NamedTuple):
    """Where a name given in a design leads on its operator.

    ``code``    the parameter, row or counter it is written as; None: its value is left out
    ``why``     for a value left out: the end of the sentence both tools say, behind the
                operator's place
    ``names``   for a value left out: the parameters of the operator the sentence names
    """
    code: Optional[str]
    why: str = ""
    names: tuple = ()


class Unjudged(NamedTuple):
    """A value nobody can judge before TouchDesigner has it, so it fits every parameter: an
    expression, ``{"raw": X}``. ``shown`` is what a sentence calls it."""
    shown: str


ANY = Unjudged("its value")     # for a caller that asks about a name alone

_words_from: Optional[dict] = None      # the KB ``_param_cache`` was made of


def _words_of(td_type: str) -> tuple:
    """({name: its first record}, {old name: the current one}, {label without its number: the
    first parameter with it}) of the operator with build token ``td_type``."""
    global _param_cache, _words_from
    kb = load_kb()
    if _words_from is not kb:
        _param_cache, _words_from = {}, kb
    if td_type not in _param_cache:
        records, former, numbered = {}, {}, {}
        for code, record in records_of(td_type):
            records.setdefault(code, record)
            for old in record.get("former_names") or ():
                former.setdefault(str(old).lower(), code)
            label = _one_word(record.get("display_name"))
            short = re.sub(r"\d+$", "", label)
            if short and short != label:
                numbered.setdefault(short, code)
        _param_cache[td_type] = (records, former, numbered)
    return _param_cache[td_type]


_SWITCH = ("on", "off", "true", "false", "0", "1")
_NUMBERS, _TEXTS = ("int", "float"), ("string", "op")


def _fits(record: dict, value) -> bool:
    """Whether ``value`` can belong to the parameter of ``record``, as far as the KB says."""
    kind = record.get("type")
    if isinstance(value, Unjudged) or record.get("tuple_group") or kind not in (
            "toggle", "menu", *_NUMBERS, *_TEXTS):
        return True
    if kind == "toggle":
        return isinstance(value, bool) or (isinstance(value, (int, float)) and value in (0, 1)) \
            or str(value).strip().lower() in _SWITCH
    if kind == "menu":
        if isinstance(value, bool):                 # written as on or off
            value = "on" if value else "off"
        verdict = _menu_rule.judge(record, value)
        if verdict.kind == _menu_rule.NOTHING:      # no list to ask, or no text and no number
            return verdict.why != _menu_rule.NO_VALUE
        return verdict.kind in (_menu_rule.ACCEPT, _menu_rule.REPAIR) \
            and verdict.why != _menu_rule.POSITION
    if kind in _NUMBERS:
        try:
            return not isinstance(value, bool) and float(value) == float(value)
        except (TypeError, ValueError):
            return False
    return isinstance(value, str)


def _a_position(record: dict, value) -> bool:
    """Whether ``value`` is the place of a word in the menu of ``record``, counted from 0.
    TouchDesigner reads such a number in a file as that word."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return False
    try:
        place = float(value)
    except ValueError:
        return False
    return place.is_integer() and 0 <= place < len(record.get("menuNames") or ())


def _label_codes(td_type: str, word: str) -> tuple:
    """The parameters with the label ``word`` (in one word), each row of several in place of
    its parts: ``s`` for Scale of a Transform TOP, not ``sx`` and ``sy``."""
    codes = labels_of(td_type).get(word, ())
    if len(codes) < 2:
        return codes
    records = _words_of(td_type)[0]
    rows = [(code, set(r.get("tuple_components") or ())) for code, r in records.items()
            if r.get("tuple_group")]
    for code, parts in rows:        # a row whose own label is spelled another way
        if parts and set(codes) <= parts:
            return (code,)
    inside = {part for code, parts in rows if code in codes for part in parts}
    return tuple(code for code in codes if code not in inside)


def _the_wires_own(td_type: str, codes) -> bool:
    """Whether one of ``codes`` is the parameter a wire sets on a conversion operator
    (``input0top`` of a TOP to POP). The rules for wires know it by its own name alone (ticket
    211), so a label it shares ("TOP") does not lead to it."""
    from . import input_limits
    return (input_limits.conversion_params().get(td_type) or {}).get("required") in codes


def _all_parts(records: dict, codes) -> tuple:
    """``codes`` with the parameters of each row of several in its place."""
    return tuple(dict.fromkeys(part for code in codes for part in (
        records[code].get("tuple_components") or (code,)
        if records[code].get("tuple_group") else (code,))))


def _listed(names, most: int = 12) -> str:
    names = list(names)
    if len(names) > most:
        return f"{', '.join(names[:most])} and {len(names) - most} more"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _shown(value) -> str:
    if isinstance(value, Unjudged):
        return value.shown
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 60 else text[:57] + "..."


def _shared(td_type: str, given, value, records: dict, codes) -> Lead:
    """The label ``given`` of several parameters. The number of blocks of a sequence is not
    named: a value for it makes no block when a file loads (ticket 248)."""
    blocks = _blocks.sequences(records_of(td_type))
    names = _all_parts(records, [code for code in codes if code not in blocks])
    left_out = f"so {_shown(value)} was left out."
    if not names:
        names = tuple(field for code in codes for field in blocks[code])
        return Lead(None, f"\"{given}\" is the label of the number of blocks of several sequences, "
                          f"{_listed(codes)}, {left_out} Give the field meant its own value: "
                          f"{_listed(names)}.", names)
    if len(names) == 1:
        return Lead(None, f"\"{given}\" is the label of several parameters, {left_out} Only "
                          f"{names[0]} of them takes a value: give it under that name.", names)
    return Lead(None, f"\"{given}\" is the label of several parameters, {_listed(names)}, "
                      f"{left_out} Give the value to the one meant, under its own name.", names)


def _does_not_fit(td_type: str, given, value, records: dict, code: str, shown=None) -> Lead:
    """The label ``given`` of a switch or a menu, with a value that is none of its own: the
    sentence names the parameters that carry the word and can take the value, and shows
    ``shown`` in its place."""
    word, record = _one_word(given), records[code]
    if record.get("type") == "toggle":
        what, own = f"the switch {code}, which is on or off", f"Give {code} true or false."
    else:
        words = [str(w) for w in record.get("menuNames") or ()]
        what = f"the menu {code}, which has no such word"
        own = f"The words of {code} are {_listed(words)}."
    blocks = _blocks.sequences(records_of(td_type))     # the number of blocks takes no value
    carry = [c for c, r in records.items()
             if len(word) > 2 and c not in blocks and r.get("type") in _NUMBERS + _TEXTS and _fits(r, value)
             and (word in c.lower() or word in _one_word(r.get("display_name")))]
    advice = (f"With that word in the name {td_type} has {_listed(carry, 6)}: give the value to "
              f"the one meant, under its own name." if len(carry) > 1 else
              f"With that word in the name {td_type} has {carry[0]}: give the value under that "
              f"name if it is the one meant." if carry else own)
    return Lead(None, f"\"{given}\" is the label of {what}, so "
                      f"{_shown(value if shown is None else shown)} was left out. "
                      f"{advice}", tuple(carry) or (code,))


def list_misfit(td_type: str, given, value) -> Lead:
    """``lead`` for the list ``value`` given for a parameter of one field, which gets the
    first of it (``menu_values.split_list``, ticket 254). What the label of a switch does not
    take is left out whole, so the sentence shows the list."""
    return lead(td_type, given, value_to_judge(value[0]),
                shown=None if len(value) == 1 else list(value))


def lead(td_type: str, given, value=ANY, *, first=True, shown=None) -> Lead:
    """Where the name ``given`` leads on the operator with build token ``td_type``.

    In this order: the table of words; a parameter's own name, in any letter case (ticket
    156: TouchDesigner does not read it under another), an old name it still takes, whatever
    the value and whoever has it for a label, one the KB is known to lack; the same without spaces, hyphens and underscores, unless that is the
    label of another ("Slider 1" of a Joystick CHOP is ``slider0``); a label, in one word or
    as the dialog shows it ("Filter Size"); a label without its number ("Texture" for the
    first of four; not with ``first`` off, for a list). A name found nowhere comes back as
    given.

    ``value`` decides about a label (ticket 273). It leads to a switch or a menu only when the
    value is one of theirs, or a place in the menu: ``folder`` with a path is not the switch
    ``foldercol`` of a Folder DAT. Of several parameters with one label it leads to the one the value fits, else the
    value is left out and all are named; so is one that a wire sets (``_the_wires_own``). An ``Unjudged`` value fits everywhere. A list is
    judged by the rules for lists (``list_misfit``; ``menu_values.list_for_one`` for a menu).
    ``shown`` is what a sentence shows in place of ``value``.

    Raises what ``load_kb`` raises when there is no KB and the table does not know the word."""
    name, word = str(given).strip().lower(), _one_word(given)
    code = USER_FRIENDLY_ALIASES.get(td_type, {}).get(word)
    if code:
        return Lead(code)
    if word in LEADS_NOWHERE.get(td_type, {}):
        return Lead(None, f"\"{given}\" is no parameter of {td_type}, so {_shown(value)} was left "
                          f"out. {LEADS_NOWHERE[td_type][word]}")
    codes = codes_of(td_type)
    records, former, numbered = _words_of(td_type)
    known = (*MEASURED_CODES.get(td_type, ()), *TAKEN_BUT_NOT_LISTED.get(td_type, ()))
    labelled = labels_of(td_type).get(word, ())
    anothers = labelled and not set(codes.get(word, ())) & set(labelled)
    for spelled in (name,) if anothers else (name, word):
        if spelled in codes:        # one that fits two parameters is not guessed
            return Lead(codes[spelled][0] if len(codes[spelled]) == 1 else given)
        if spelled in known or (spelled in former and former[spelled] not in labelled):
            return Lead(spelled)
        if spelled in former and spelled == name:       # the label is the same word
            return Lead(spelled if len(labelled) > 1 else former[spelled])
    found = _label_codes(td_type, word)
    if len(found) > 1:              # a button beside another parameter is no place for a value
        found = tuple(c for c in found if records[c].get("type") != "pulse") or found
        if not _the_wires_own(td_type, found):
            found = tuple(c for c in found if _fits(records[c], value)) or found
        if len(found) > 1:
            return _shared(td_type, given, value if shown is None else shown, records, found)
    code = found[0] if found else numbered.get(word) if first else None
    if code is None:
        return Lead(given)
    if records[code].get("type") in ("toggle", "menu") \
            and not isinstance(value, (list, tuple)) and not _fits(records[code], value) \
            and not _a_position(records[code], value):
        return _does_not_fit(td_type, given, value, records, code, shown)
    return Lead(code)


def _token_of(op_type: str, op_family: str) -> str:
    """The build token of a design's type word and family ("lfoCHOP", "CHOP" -> "CHOP:lfo")."""
    return _op_types.resolve(op_type, explicit_family=str(op_family).upper())


def resolve_param_name(op_type: str, op_family: str, user_param: str) -> str:
    """The name of TouchDesigner's own that ``user_param`` leads to on an operator, whatever
    the value (``lead``); as given where it leads to none, or to several.

    Examples:
        >>> resolve_param_name("lfo", "CHOP", "freq")
        'frequency'
        >>> resolve_param_name("level", "TOP", "brightness")
        'brightness1'
        >>> resolve_param_name("noiseTOP", "TOP", "amplitude")
        'amp'
    """
    return lead(_token_of(op_type, op_family), user_param).code or user_param


resolve_param_name.asks_the_engine = True       # name_step knows it for its own


def get_all_aliases(op_type: str, op_family: str) -> Dict[str, str]:
    """{word: the parameter} for every word that leads to one on an operator: its parameters'
    names, their labels in one word, the words of the table."""
    token = _token_of(op_type, op_family)
    words = (*codes_of(token), *labels_of(token), *_words_of(token)[2],
             *USER_FRIENDLY_ALIASES.get(token, {}))
    return {word: found.code for word in words for found in [lead(token, word)] if found.code}


def name_step(op_type: str, td_type: str, given: str, given_lower, resolve=None,
              value=ANY) -> Lead:
    """``lead`` for one name among those a design gives an operator (``given_lower``, all in
    lower case), whose design type is ``op_type`` and whose token is ``td_type`` ("CHOP:lfo").

    A word or a label beside the parameter's own name (``amplitude`` and ``amp``) is left out,
    and said: the own name counts, and a second line for it would be the one TouchDesigner
    reads.

    ``resolve`` stands in for ``resolve_param_name`` (a test hands its own over, or puts it in
    that one's place): what it changes is its answer. The builder's own (``asks_the_engine``)
    is this step."""
    found = None
    if resolve is None or getattr(resolve, "asks_the_engine", False):
        resolve = resolve_param_name
    its_own = getattr(resolve, "asks_the_engine", False)
    if not its_own:
        family = td_type.split(":")[0] if ":" in td_type else ""
        name = resolve(op_type.split(":")[-1], family, given)
        if name != given:
            found = Lead(name)
    if found is None:
        try:
            found = lead(td_type, given, value)
        except (OSError, ValueError):
            if its_own:
                raise
            found = Lead(given)     # no KB, and the stand-in knows no better
    code = str(found.code).lower()
    if found.code and code in given_lower and code != str(given).lower():
        return Lead(None, f"\"{given}\" is another word for {found.code}, which the design gives "
                          f"too, so {_shown(value)} was left out: {found.code} counts.",
                    (found.code,))
    return found


def written_name(op_type: str, td_type: str, given: str, given_lower, resolve=None,
                 value=ANY) -> str:
    """The name the writer writes parameter ``given`` under (``name_step``), ``given`` itself
    where the value is left out."""
    return name_step(op_type, td_type, given, given_lower, resolve, value).code or given


def value_to_judge(value):
    """``value`` as a design gives it, as ``lead`` takes it: the constant, or an ``Unjudged``
    for one that runs on an expression, for ``{"raw": X}`` and for what is no value."""
    raw = _param_values.is_raw(value)
    try:
        value, expression, promote = _param_values.value_and_expr("", "", value)
    except ValueError:
        return ANY
    if not expression and promote and isinstance(value, str) \
            and _param_values.is_expression(value):
        expression = value
    if expression:
        return Unjudged(f"the expression {json.dumps(str(expression), ensure_ascii=False)}")
    return Unjudged(_shown(value)) if raw or value is None else value


def codes_given(params: dict, td_type: str) -> Dict[str, str]:
    """{name as the design gives it: the parameter it is written as, in lower case} for the
    parameters of one operator (``written_name``). For whoever asks whether the design has
    set a parameter itself: the builder before it docks a helper DAT and links it, the
    layout, and the engine's reading of what a build writes (``design.value_of``)."""
    given_lower = {str(name).lower() for name in params}
    codes = {}
    for name, value in params.items():
        code = name
        if isinstance(name, str):
            try:
                code = written_name(td_type, td_type, name, given_lower,
                                    value=value_to_judge(value))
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
    found = {}
    for c in params:
        if not isinstance(c, str) or _item_lists.is_item(td_type, c):
            continue
        if resolve is None or getattr(resolve, "asks_the_engine", False):
            try:
                own = _one_word(c) in codes_of(td_type) or c.lower() in codes_of(td_type)
                labelled = () if own else _label_codes(td_type, _one_word(c))
            except (OSError, ValueError):       # no KB to ask
                continue
            # a label names the first item: Position of a Line POP is pt0pos, not pt1pos
            code = labelled[0] if labelled and all(
                _item_lists.is_item(td_type, one) for one in labelled) else c
        else:
            code = resolve(td_type.partition(":")[2], td_type.partition(":")[0], c)
        if _item_lists.is_item(td_type, code):
            found[c] = code
    for c, code in found.items():
        if code in params:
            return params, (c, code)
    return {found.get(c, c): v for c, v in params.items()}, None
