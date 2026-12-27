"""The operator token of a design node: the one rule td_build_project and td_validate share.

A design names an operator by ``"type"`` and, optionally, ``"family"``: ``"noise"`` with
``"family": "CHOP"``, ``"CHOP:noise"``, ``"noiseCHOP"``, or an alias such as ``"glsl_top"``.
The builder writes one ``FAMILY:type`` token as the first line of the node's ``.n`` file, and
that token decides what the node is: which helper DATs get docked under it, which
parameters it has, how many inputs it takes. ``resolve`` is the only place that turns the
design's spelling into the token; the builder (``toe_builder_bridge._map_op_type``) and the
layout planner (``node_layout.builder_type``) both call it, so td_validate predicts the
node the build writes.

The order of the rules, first hit wins:
  1. the grounded token: KB/operators.json carries the token TouchDesigner really saves
     for each operator (``build_token``), found by family and name;
  2. ``FAMILY:type`` already written out: kept, the family in capitals;
  3. a name that exists in several families (``AMBIGUOUS_OPERATORS``), or any POP: the
     family the design gives;
  4. the alias table (``OP_TYPE_MAP``): as written, in lower case, without spaces and
     underscores. A word of it with its own family beside it is that word, however the
     family is given (``in_family``);
  5. any other name with a family the design gives;
  6. the ``noiseCHOP`` form;
  7. a family guessed from the name of the container the node is in, else TOP.

Ticket 257: a design that names no family at all (``stated_family``) keeps what these rules
give it whenever that is an operator the KB has. Where it is none and the KB has the word
in one family only, it is that family's operator (``timer`` in a Base COMP: the rules gave
the Timer TOP, which does not exist; it is the Timer CHOP), so no design these rules build
is built otherwise. For a word more than one family has (``families_to_choose``: ``null``,
``noise``, ``text``, ``in``) the rules guess: at the top level it is refused; below it the
family comes first from the operators wired to it and the one listed before it
(``core/family_guess.py``), and these rules only when they give none, and both tools say
it, in one sentence at every depth.
"""
import functools
import logging
import re
from typing import Callable, Dict, NamedTuple, Optional, Tuple

from . import kb_operators as _kb_operators

logger = logging.getLogger(__name__)

# The order the "noiseCHOP" form is tried in.
FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP")

# Operator type mapping (TD Designer type -> TouchDesigner family:type)
OP_TYPE_MAP = {
    # CHOPs - Audio operators (TD internal names are LOWERCASE)
    # CRITICAL: TD requires lowercase internal names like CHOP:audiodevin, not CHOP:audioDeviceIn
    "audiodevicein": "CHOP:audiodevin",
    "audiodeviceinchop": "CHOP:audiodevin",  # OPSnippets/wiki format
    "audioDeviceIn": "CHOP:audiodevin",
    "AudioDeviceIn": "CHOP:audiodevin",
    "audio_device_in": "CHOP:audiodevin",
    "Audio_Device_In": "CHOP:audiodevin",  # Wiki doc format
    "audiodevice": "CHOP:audiodevin",  # Common abbreviation
    "audiodevin": "CHOP:audiodevin",  # Direct TD internal name
    "audiospectrum": "CHOP:audiospect",
    "audiospect": "CHOP:audiospect",  # Direct TD internal name
    "audiofilter": "CHOP:audiofilter",
    "audiofilein": "CHOP:audiofilein",
    "audiofileout": "CHOP:audiofileout",
    "audiodeviceout": "CHOP:audiodevout",
    "audiodevout": "CHOP:audiodevout",  # Direct TD internal name
    "audiobandeq": "CHOP:audiobandeq",
    "audiodynamics": "CHOP:audiodynamics",
    "audioparaeq": "CHOP:audioparaeq",
    "audiorender": "CHOP:audiorender",
    "audiooscillator": "CHOP:audioosci",
    "audioosc": "CHOP:audioosci",
    "analyze": "CHOP:analyze",
    "beat": "CHOP:beat",
    "null": "CHOP:null",  # Default to CHOP, will be overridden by context
    "math": "CHOP:math",
    "lag": "CHOP:lag",
    "filter": "CHOP:filter",
    "select": "CHOP:select",
    "merge": "CHOP:merge",
    "constant_chop": "CHOP:constant",
    "noise_chop": "CHOP:noise",
    "out_chop": "CHOP:out",

    # TOPs
    "noise": "TOP:noise",
    "ramp": "TOP:ramp",
    "constant": "TOP:constant",
    "level": "TOP:level",
    "composite": "TOP:comp",  # TD internal name is "comp", not "composite"
    "feedback": "TOP:feedback",
    "blur": "TOP:blur",
    "displace": "TOP:displace",
    "lookup": "TOP:lookup",
    "hsvadjust": "TOP:hsvadj",
    "hsvAdjust": "TOP:hsvadj",
    "hsvadj": "TOP:hsvadj",  # Direct TD internal name
    "bloom": "TOP:bloom",
    "out": "TOP:out",
    "null_top": "TOP:null",
    "switch": "TOP:switch",
    "threshold": "TOP:threshold",
    "reorder": "TOP:reorder",
    "render": "TOP:render",

    # SOPs
    "sphere": "SOP:sphere",
    "grid": "SOP:grid",
    "box": "SOP:box",
    "transform": "SOP:transform",
    "noise_sop": "SOP:noise",
    "particle": "SOP:particle",
    "force": "SOP:force",
    "add": "SOP:add",
    "limit": "SOP:limit",
    "tube": "SOP:tube",
    "point": "SOP:point",
    "convert": "SOP:convert",
    "circle": "SOP:circle",
    "line": "SOP:line",
    "copy": "SOP:copy",
    "null_sop": "SOP:null",
    "out_sop": "SOP:out",

    # COMPs
    "container": "COMP:container",
    # TD's Geometry COMP OPType is "geo" (NOT "geometry"); writing COMP:geometry makes TD
    # fall back to a base COMP on import (BUG 2). Both aliases resolve to the real token.
    "geo": "COMP:geo",
    "geometry": "COMP:geo",
    "camera": "COMP:camera",
    "light": "COMP:light",
    "base": "COMP:base",

    # CHOPs (additional)
    "lfo": "CHOP:lfo",
    "midiinCHOP": "CHOP:midiin",
    "midiin": "CHOP:midiin",
    "midiIn": "CHOP:midiin",  # Common variant
    "midiinmap": "CHOP:midiinmap",
    "midiout": "CHOP:midiout",

    # Family-specific aliases for ambiguous operators (40+ operators exist in multiple families)
    # These allow explicit type selection: noise_chop, constant_chop, etc.

    # CRITICAL: null (7 families), select (7 families)
    "null_top": "TOP:null",
    "null_chop": "CHOP:null",
    "null_sop": "SOP:null",
    "null_dat": "DAT:null",
    "null_comp": "COMP:null",
    "null_mat": "MAT:null",
    "select_chop": "CHOP:select",
    "select_top": "TOP:select",
    "select_sop": "SOP:select",
    "select_dat": "DAT:select",

    # HIGH: in, out, switch (6 families each)
    "in_chop": "CHOP:in",
    "in_top": "TOP:in",
    "in_sop": "SOP:in",
    "in_dat": "DAT:in",
    "out_chop": "CHOP:out",
    "out_top": "TOP:out",
    "out_sop": "SOP:out",
    "out_dat": "DAT:out",
    "switch_chop": "CHOP:switch",
    "switch_top": "TOP:switch",
    "switch_sop": "SOP:switch",
    "switch_dat": "DAT:switch",

    # MODERATE: blend, merge, noise, transform, script, limit, text, sort, glsl
    "blend_chop": "CHOP:blend",
    "merge_chop": "CHOP:merge",
    "merge_sop": "SOP:merge",
    "noise_chop": "CHOP:noise",
    "noise_sop": "SOP:noise",
    "noise_top": "TOP:noise",
    "transform_sop": "SOP:transform",
    "transform_chop": "CHOP:transform",
    "script_chop": "CHOP:script",
    "script_sop": "SOP:script",
    "limit_chop": "CHOP:limit",
    "limit_sop": "SOP:limit",
    "text_top": "TOP:text",
    "text_sop": "SOP:text",
    "sort_chop": "CHOP:sort",
    "sort_sop": "SOP:sort",
    "sort_dat": "DAT:sort",
    # GLSL operators - many naming variants (Bug #1 fix)
    "glsl_top": "TOP:glsl",
    "glslTOP": "TOP:glsl",  # CamelCase variant
    "glsltop": "TOP:glsl",  # lowercase variant
    "glslTop": "TOP:glsl",  # mixed case variant
    "glsl": "TOP:glsl",     # base name defaults to TOP
    "glslmulti": "TOP:glslmulti",
    "glslmultiTOP": "TOP:glslmulti",
    "glslmulti_top": "TOP:glslmulti",
    "glsl_mat": "MAT:glsl",
    "glslMAT": "MAT:glsl",  # CamelCase variant
    "glslmat": "MAT:glsl",  # lowercase variant
    "cplusplus_chop": "CHOP:cplusplus",
    "cplusplus_top": "TOP:cplusplus",
    "cplusplus_sop": "SOP:cplusplus",
    "cplusplus_dat": "DAT:cplusplus",

    # COMMON: analyze, constant, level, math, lookup, cache, feedback
    "analyze_chop": "CHOP:analyze",
    "analyze_top": "TOP:analyze",
    "constant_chop": "CHOP:constant",
    "constant_top": "TOP:constant",
    "constant_mat": "MAT:constant",
    "level_top": "TOP:level",
    "math_chop": "CHOP:math",
    "lookup_chop": "CHOP:lookup",
    "lookup_top": "TOP:lookup",
    "cache_top": "TOP:cache",
    "cache_sop": "SOP:cache",
    "feedback_chop": "CHOP:feedback",
    "feedback_top": "TOP:feedback",
    "copy_sop": "SOP:copy",
    "delete_chop": "CHOP:delete",
    "delete_sop": "SOP:delete",
    "trail_chop": "CHOP:trail",
    "trail_sop": "SOP:trail",
    "convert_sop": "SOP:convert",
    "circle_sop": "SOP:circle",
    "circle_top": "TOP:circle",
    "line_sop": "SOP:line",
    "line_mat": "MAT:line",
    "clip_chop": "CHOP:clip",
    "clip_sop": "SOP:clip",
    "attribute_chop": "CHOP:attribute",
    "attribute_sop": "SOP:attribute",
    "reorder_chop": "CHOP:reorder",
    "reorder_top": "TOP:reorder",
    "force_sop": "SOP:force",

    # 2 FAMILIES but commonly confused
    # Composite TOP - TD internal name is "comp" (BUG-011 fix)
    "composite_top": "TOP:comp",
    "compositeTOP": "TOP:comp",
    "compTOP": "TOP:comp",
    "comp_top": "TOP:comp",
    "cross_chop": "CHOP:cross",
    "function_chop": "CHOP:function",
    "grid_sop": "SOP:grid",
    "pattern_chop": "CHOP:pattern",
    "render_top": "TOP:render",
    "render_pass": "TOP:renderPass",
    "slope_chop": "CHOP:slope",
    "sphere_sop": "SOP:sphere",

    # TOPs (additional)
    "resolution": "TOP:resolution",

    # DATs
    "text": "DAT:text",
    "table": "DAT:table",
    "script": "DAT:script",
    # DAT aliases for invented/alternate names
    "tabledatcreate": "DAT:table",
    "tabledat": "DAT:table",
    "createtable": "DAT:table",
    "textdat": "DAT:text",
    "scriptdat": "DAT:script",

    # Conversion operators (family-to-family)
    # DAT to CHOP
    "datto": "CHOP:datto",
    "dattochop": "CHOP:datto",
    # SOP to CHOP
    "sopto": "CHOP:sopto",
    "soptochop": "CHOP:sopto",
    # TOP to CHOP
    "topto": "CHOP:topto",
    "toptochop": "CHOP:topto",
    # CHOP to TOP
    "chopto": "TOP:chopto",
    "choptotop": "TOP:chopto",
    # CHOP to SOP
    "choptosop": "SOP:chopto",
    # CHOP to DAT
    "choptodat": "DAT:chopto",
    # SOP to DAT
    "soptodat": "DAT:sopto",

}

# Internal name overrides - user name -> TD internal name (BUG-011 fix)
# These are operators where the user-friendly name differs from TD's internal name
INTERNAL_NAME_MAP = {
    "composite": "comp",  # Composite TOP internal name is "comp"
    "hsvadjust": "hsvadj",  # HSV Adjust TOP
    "audiospectrum": "audiospect",  # Audio Spectrum CHOP
    "audiodevicein": "audiodevin",  # Audio Device In CHOP
    "audiodeviceout": "audiodevout",  # Audio Device Out CHOP
    "audiooscillator": "audioosci",  # Audio Oscillator CHOP
    # POP operators whose TD .n token differs from the wiki/display-derived name
    # (BUG 1). Verified against a live TD save+expand of all 100 POPs: only these 7
    # differ; the rest match their basename. Without these, the builder writes e.g.
    # POP:pointgenerator and TD imports it as a base COMP (dropping numpoints).
    "pointgenerator": "pointgen",   # Point Generator POP
    "glsladvanced": "glsladv",      # GLSL Advanced POP
    "attributecombine": "attcombine",   # Attribute Combine POP
    "attributeconvert": "attconvert",   # Attribute Convert POP
    "lookupattribute": "lookupatt",     # Lookup Attribute POP
    "lookupchannel": "lookupchan",      # Lookup Channel POP
    "lookuptexture": "lookuptex",       # Lookup Texture POP
}

# Operators that exist in multiple families - require explicit family or alias
# CRITICAL (7 families): null, select
# HIGH (6 families): in, out, switch
# MODERATE (4+ families): blend, merge, noise, transform, script, limit, text, sort, glsl
# LOW (3 families): analyze, constant, level, math, lookup, cache, feedback, copy, delete, trail, etc.
AMBIGUOUS_OPERATORS = {
    # Critical - exist in almost all families
    "null", "select",
    # High - 6 families
    "in", "out", "switch",
    # Moderate - 4-5 families
    "blend", "merge", "noise", "transform", "script", "limit", "text", "sort", "glsl", "cplusplus",
    # Common - 3 families
    "analyze", "constant", "level", "math", "lookup", "cache", "feedback", "copy", "delete",
    "trail", "convert", "circle", "line", "clip", "attribute", "reorder", "force",
    # 2 families but commonly confused
    "composite", "cross", "function", "grid", "pattern", "render", "slope", "sphere",
}


def alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


# Build-token grounding index (the SOURCE fix): KB/operators.json carries the live-real
# `.n` token per op as `build_token` (added by the re-grounding step from operator_ground_truth).
# We index (FAMILY, alnum-alias) -> build_token so resolve() can return the live-faithful
# token instead of the wiki-display-derived one. Empty when operators.json predates re-grounding
# (no build_token field) -> grounding is a no-op and resolve() falls back to the older rules
# (fully backward-compatible).
_BUILD_TOKEN_INDEX = None
# Read with the index from the same entries, for what the type check knows beside it
# (ticket 257): (the index they were read with, {(FAMILY, alnum alias): "FAMILY:type"} of
# each operator that has no build token, {"FAMILY:type"} of every operator as the type check
# names it). Asked only together with that index: a test that puts another in place gets
# none of it.
_TYPE_CHECK_NAMES = (None, {}, frozenset())


def load_build_token_index() -> dict:
    global _BUILD_TOKEN_INDEX, _TYPE_CHECK_NAMES
    if _BUILD_TOKEN_INDEX is None:
        _BUILD_TOKEN_INDEX = {}
        untokened, named = {}, set()
        try:
            for o in _kb_operators.entries():
                bt = o.build_token
                fam = o.family
                name = o.name
                if o.type == "operator" and fam in FAMILIES and name:
                    # the type check's name of it (core/operator_registry.py)
                    shown = name[:-len(fam) - 1] if name.endswith(f" {fam}") else name
                    typed = shown.lower().replace(" ", "")
                    if typed:
                        named.add(f"{fam}:{typed}")
                        if not bt or ":" not in bt:
                            untokened.setdefault((fam, alnum(typed)), f"{fam}:{typed}")
                if not bt or not fam or not name or ":" not in bt:
                    continue
                aliases = set()
                base = name[: -len(fam)].strip() if name.endswith(fam) else name
                aliases.add(alnum(base))                       # display-derived token
                aliases.add(alnum(bt.split(":", 1)[1]))        # the build token's own type
                tdc = o.python_class or ""
                if tdc.endswith("_Class"):
                    cls_base = tdc[: -len("_Class")]
                    # strip the family only as a trailing suffix; a global replace would
                    # mangle any class name containing the family string mid-word
                    if cls_base.endswith(fam):
                        cls_base = cls_base[: -len(fam)]
                    aliases.add(alnum(cls_base))               # td_create base
                for a in aliases:
                    if not a:
                        continue
                    key = (fam.upper(), a)
                    prev = _BUILD_TOKEN_INDEX.setdefault(key, bt)   # first-wins
                    if prev != bt:
                        logger.warning(
                            "build_token alias collision: %s -> %s kept, %s (from %r) ignored"
                            " — check python_class grounding in operators.json",
                            key, prev, bt, name)
        except Exception as e:
            logger.error("build_token index not loaded (%s); grounded build tokens DISABLED"
                         " — builder falls back to legacy OP_TYPE_MAP tokens", e)
            _BUILD_TOKEN_INDEX = {}
        _TYPE_CHECK_NAMES = (_BUILD_TOKEN_INDEX, untokened if _BUILD_TOKEN_INDEX else {},
                             frozenset(named) if _BUILD_TOKEN_INDEX else frozenset())
        if not _BUILD_TOKEN_INDEX:
            logger.error("build_token index is EMPTY (operators.json missing build_token"
                         " fields?); grounded build tokens DISABLED — builder falls back"
                         " to legacy OP_TYPE_MAP tokens")
    return _BUILD_TOKEN_INDEX


def _quiet(_msg) -> None:
    return None


def resolve(op_type: str, container_path: str = "", explicit_family: str = None,
            log: Optional[Callable[[str], None]] = None,
            on_default: Optional[Callable[[str, str], None]] = None) -> str:
    """The ``FAMILY:type`` token the builder writes for a design's ``type`` (and ``family``).

    GROUNDING (the source fix): first consult the live-real ``build_token`` index
    (from the re-grounded ``operators.json``). When the op is grounded, return the
    captured live token directly -- this fixes BOTH the abbreviation mismatches
    (Camera ``COMP:camera`` -> ``COMP:cam``) and the wrong-family mismatches
    (Add ``SOP:add`` -> ``TOP:add``, where ``OP_TYPE_MAP`` used to override the
    explicit family). Falls back to the legacy derivation when the op isn't grounded
    (e.g. operators.json predates re-grounding, or a brand-new op).

    The KB is asked twice (ticket 87). First with the family the design names: the
    ``family`` field, the prefix of ``"CHOP:noise"``, or the suffix of TouchDesigner's own
    type name (``"noiseCHOP"``). When the design names none, the rules below place the type
    (the alias table, the container's name, TOP by default), and the KB is asked again
    with the family they chose: for the word they give, then for the design's own word.
    The alias table is written by hand, and a word in it that is not the KB's
    (``"camera"`` -> ``COMP:camera``, the KB says ``COMP:cam``; ``"audiooscillator"`` ->
    ``CHOP:audioosc``, the KB says ``CHOP:audioosci``) is a token TouchDesigner makes no
    such operator from.

    A type that names no family in any of the three ways, whose token by these rules is no
    operator the KB has, and that the KB has in one family only, is that family's operator
    (ticket 257: ``timer`` in a Base COMP was the Timer TOP, which does not exist). Where
    the rules give an operator, it is kept.

    ``container_path`` is the path the node is written in (its last part is the name the
    family may be guessed from). ``log`` receives the builder's progress lines;
    ``on_default(op_type, internal_name)`` is called when nothing names a family and TOP is
    assumed."""
    log = log or _quiet
    grounded = grounded_token(op_type, explicit_family)
    if grounded:
        log(f"  _map_op_type: grounded '{op_type}'/{explicit_family} -> {grounded}")
        return grounded
    placed = resolve_raw(op_type, container_path, explicit_family, log, on_default)
    grounded = grounded_token(placed)
    if not grounded and ":" not in str(op_type):
        # the design's own word; one with a prefix that is no family ("XYZ:noise") stays
        # the made-up type it is, for the type check to refuse
        grounded = grounded_token(op_type, placed.split(":", 1)[0])
    if grounded and grounded != placed:
        log(f"  _map_op_type: grounded {placed} -> {grounded}")
        placed = grounded
    if not stated_family(op_type, explicit_family) and not is_operator(placed):
        only = families_of(op_type)
        better = _operator_of(op_type, only[0]) if len(only) == 1 else None
        if better and retired(better) is None:      # never a retired type nobody named
            log(f"  _map_op_type: {placed} is no operator; '{op_type}' is only a {only[0]}"
                f" -> {better}")
            return better
    return placed


def in_family(word: str, family: str) -> str:
    """The token of a type the design gives with its family: a word of the alias table,
    given with the family the table has for it, is the operator the table says. Any other
    word is written as given.

    Ticket 215: ``"audioosc"`` alone was the Audio Oscillator CHOP, and
    ``"CHOP:audioosc"`` or ``"audiooscCHOP"`` a type TouchDesigner does not have."""
    family = str(family).upper()
    token = OP_TYPE_MAP.get(word)
    return token if token and token.partition(":")[0] == family else f"{family}:{word}"


# A sign no type holds: the pattern of the schema takes letters, digits and "-".
_SIGN = re.compile(r"[^\w\s:-]")


def _name_with_a_sign(word: str, family: str) -> Optional[str]:
    """The type the build writes for a word that is an operator's own name in the KB and
    holds a sign no type may hold: ``"tcp/ip"``, the TCP/IP DAT (``DAT:tcpip``), the one
    such name. The type check knows the word and gives it as advice, and the build takes
    it. None for every other word: ``"tc/pip"`` stays what the design wrote."""
    if not _SIGN.search(word):
        return None
    try:
        for o in _kb_operators.entries():
            if (o.build_token and o.family.upper() == family and o.name.endswith(o.family)
                    and o.name[:-len(o.family)].replace(" ", "").lower() == word):
                return o.build_token.partition(":")[2]
    except (OSError, ValueError):
        pass    # no KB: the word stays as it is written
    return None


def type_judged(word: str, family: str) -> str:
    """The type the type check judges for a word the design gives with its family: the word
    itself, or for a word of the alias table that is no name of the KB (``audioosc``,
    ``glsl_top``, ``dattochop``) the type of the token the builder writes for it. So is a
    name of the KB that holds a sign no type may hold (``_name_with_a_sign``).

    Only such a word, and only with the table's family: ``audioosc`` as a TOP is refused by
    the name the design wrote, as every type is that no operator has. Without the KB's
    tokens nothing says which words are names, and each stays as it is written."""
    token = in_family(word, family)
    if token == f"{family}:{word}":
        return _name_with_a_sign(word, family) or word
    known = load_build_token_index()
    if not known or (word == alnum(word) and (family, word) in known):
        return word
    return resolve(token).partition(":")[2]


def stated_family(op_type, family=None) -> str:
    """The family a design names for a node, in any of its three ways: the ``"family"``
    field, the prefix of ``"CHOP:noise"``, the ending of ``"noiseCHOP"`` (any case, with a
    separator before it). "" when it names none. A field or a prefix that is no family is
    given back as it is written, in capitals: it names one, and the check that refuses a
    family that is none says so (``"XYZ:noise"`` is ``"XYZ"``)."""
    given = str(family or "").strip()
    if given:
        return given.upper()
    text = str(op_type or "").strip()
    if ":" in text:
        return text.split(":", 1)[0].strip().upper()
    return family_suffix(text)[0] or ""


# ({word: its families}, {every token}) of one grounding index, with that index and its
# size: a test may put another index in place, or add to it.
_FAMILIES_OF = (None, 0, {}, frozenset())


def _index_tables():
    """({word: its families}, {every operator's token}) of the KB: the build tokens, and
    with the KB's own index also the operators that have none (the Etherdream CHOP) and
    every operator by the type check's name of it, so that both say what the type check
    says (``core/operator_registry.py``). An operator TouchDesigner renamed or replaced
    (``retired``: the Force POP) is none of them: no build can make one."""
    global _FAMILIES_OF
    index = load_build_token_index()
    seen, size, table, tokens = _FAMILIES_OF
    if seen is not index or size != len(index):
        loaded, untokened, named = _TYPE_CHECK_NAMES
        if loaded is not index:
            untokened, named = {}, frozenset()

        def made(token):
            gone = retired(token)
            return gone is None or not gone.refused

        found = {}
        for key, token in list(index.items()) + list(untokened.items()):
            if made(token):
                found.setdefault(key[1], set()).add(key[0])
        table = {alias: tuple(f for f in FAMILIES if f in fams) for alias, fams in found.items()}
        tokens = frozenset(t for t in (set(index.values()) | set(untokened.values()) | named)
                           if made(t))
        _FAMILIES_OF = (index, len(index), table, tokens)
    return table, tokens


def _operator_of(word, family: str) -> Optional[str]:
    """The token of the operator of ``family`` that ``word``, a type that names no family,
    names: its build token, else the type check's name of it (the Button COMP, which has
    no build token)."""
    found = grounded_token(word, family)
    if found:
        return found
    loaded, untokened, _named = _TYPE_CHECK_NAMES
    if loaded is not load_build_token_index():
        return None
    return untokened.get((family, alnum(word)))


def is_operator(token: str) -> bool:
    """Whether ``token`` is an operator the KB has: a build token, or the type check's name
    of an operator (``CHOP:etherdream``, which has no build token). True for every token
    without the KB: then nothing says which are, and nothing is changed for it."""
    table, tokens = _index_tables()
    return not tokens or token in tokens


def families_of(word) -> tuple:
    """The families the KB has an operator called ``word`` in, in ``FAMILIES`` order:
    ``("CHOP", "TOP", "SOP", "POP")`` for ``"noise"``. ``word`` is any name of it the
    grounding index knows (``"Audio Device In"``, ``"audiodevin"``, ``"camera"``). Empty
    for a word no operator is called, and without the KB: then nothing says which words
    are names, as in ``type_judged``."""
    return _index_tables()[0].get(alnum(word), ())


def families_to_choose(op_type, family=None) -> tuple:
    """The families an operator could be of when the design names none: the type is a word
    the KB has in more than one family (``null``: seven), and nothing names one
    (``stated_family``). Empty when the design names a family, or the KB has the word in
    one family (that is the operator, ``resolve``) or in none (the type check refuses it).

    Ticket 257: inside a component such a word was guessed by a table of words and by the
    component's name, and nobody was told: ``noise``, ``null``, ``out`` in a row became a
    Noise TOP, a Null CHOP and an Out TOP, and ``text`` an empty Text DAT. Such a word now
    takes the family of what it is wired to first, and both tools say the guess
    (``core/family_guess.py``)."""
    if stated_family(op_type, family):
        return ()
    found = families_of(op_type)
    return found if len(found) > 1 else ()


# ---- Operators TouchDesigner retired (ticket 278) ---------------------------------------
# The KB marks 19 operators with ``lifecycle`` and, for 14 of them, a ``successor``. What a
# build of one costs was measured in TouchDesigner 2025.33550:
#   renamed, replaced   no class is left for them. A .tox with a Force POP, loaded by a
#                       script, opened a window "POPs Renamed:" (force1 -> forceradial1) and
#                       TouchDesigner answered nothing until somebody clicked OK. REFUSED
#                       (the semantic stage: td_validate and td_build_project's type check).
#   deprecated          the Python class is still there (loading one was not tried); an
#                       old project may need one (a palette component that ships with
#                       TouchDesigner holds Web DATs). WARNED (``core/design_parts.py``:
#                       td_validate and the build say it alike).
# The lifecycle decides, never a missing build token: Annotate, Button and Slider COMP have
# none and are sound. Without the KB nothing is retired.
REFUSED_LIFECYCLES = ("renamed", "replaced")


class Retired(NamedTuple):
    """An operator TouchDesigner retired, as the KB describes it."""
    name: str                       # "Force POP"
    family: str                     # "POP"
    lifecycle: str                  # "renamed", "replaced" or "deprecated"
    successor: Optional[str]        # "Force Radial POP", or None when the KB names none
    successor_type: Optional[str]   # "forceradial": the word a design gives for it
    successor_family: Optional[str]
    palette: Optional[str] = None   # "webSvg": the palette component its KB page suggests

    @property
    def refused(self) -> bool:
        return self.lifecycle in REFUSED_LIFECYCLES


# A KB page that names a palette component instead ("Try palette:webSvg as an alternative").
_PALETTE_SUGGESTED = re.compile(r"\bpalette:(\w+)")


@functools.lru_cache(maxsize=1)
def retired_table() -> Dict[Tuple[str, str], Retired]:
    """(FAMILY, the type as letters and digits) of every retired operator of the KB: the
    type the registry and the build give it (``"Force POP"``: ``("POP", "force")``)."""
    try:
        entries = _kb_operators.entries()
    except Exception as e:  # noqa: BLE001 -- no KB: nothing is known to be retired
        logger.warning("retired operators not read (%s)", e)
        return {}
    by_name = {o.name: o for o in entries}
    table = {}
    for o in entries:
        if not o.lifecycle or not o.family or not o.name.endswith(o.family):
            continue
        after = by_name.get(o.successor) if o.successor else None
        token = (after.build_token or "") if after else ""
        suggested = _PALETTE_SUGGESTED.search(o.summary or "")
        table[(o.family.upper(), alnum(o.name[:-len(o.family)]))] = Retired(
            o.name, o.family, o.lifecycle, o.successor,
            token.partition(":")[2] or None, token.partition(":")[0] or None,
            suggested.group(1) if suggested else None)
    return table


def retired(token: str) -> Optional[Retired]:
    """The retired operator a ``FAMILY:type`` token stands for, or None."""
    family, _, kind = str(token or "").partition(":")
    return retired_table().get((family.upper(), alnum(kind))) if kind else None


def lifecycle_sentence(name: str, lifecycle: Optional[str], successor: Optional[str]) -> str:
    """What the lookup tools say of an operator TouchDesigner retired ("" for one it did
    not): the core of the sentence both tools give a design that holds one."""
    if lifecycle == "renamed":
        return f"{name} was renamed to {successor}; TouchDesigner cannot create it. Use {successor}."
    if lifecycle == "replaced":
        return f"{name} no longer exists in TouchDesigner. Use {successor}."
    if lifecycle == "deprecated":
        return (f"{name} is deprecated: TouchDesigner cannot create it"
                + (f"; use {successor} instead." if successor else "."))
    return ""


def retired_sentence(where: str, token: str) -> Optional[str]:
    """The sentence for the operator ``where`` whose token is retired, or None. Said by
    td_validate and td_build_project alike: an error for a renamed or replaced type, a
    warning for a deprecated one."""
    gone = retired(token)
    if gone is None:
        return None
    said = lifecycle_sentence(gone.name, gone.lifecycle, gone.successor)
    if gone.successor and gone.successor_type:
        said = (said[:-1] + f' ("type": "{gone.successor_type}", '
                f'"family": "{gone.successor_family}").')
    elif not gone.successor:
        said += " The knowledge base names no operator that replaces it" + (
            f"; its page suggests the palette component {gone.palette}." if gone.palette
            else ".")
    if gone.refused:
        said += (" TouchDesigner 2025.33550 has no such operator any more, and a file that holds"
                 " a retired type can stop the script that loads it: for a Force POP"
                 " TouchDesigner opened a window and answered nothing until somebody clicked OK.")
    else:
        said += (" td_build_project builds it all the same, for an old project that needs it:"
                 " TouchDesigner 2025.33550 still has its Python class, but loading one was not"
                 " tried. Do not load the file by script: a retired type can open a window in"
                 " TouchDesigner that stops every answer until somebody clicks OK.")
    return f"'{where}': {said}"


def family_suffix(op_type: str):
    """(FAMILY, the rest) of a type that carries its family as a suffix, in any case:
    TouchDesigner's own type names do (``geometryCOMP``, ``audiospectrumCHOP``). (None,
    the type) when it ends in no family, or is a family and nothing else."""
    text = str(op_type)
    upper = text.upper()
    for family in FAMILIES:
        if upper.endswith(family) and len(text) > len(family):
            return family, text[:-len(family)]
    return None, text


def named_twice(word: str, family: str):
    """The word before the family ending of a type that names its family twice
    (``"buttonCOMP"`` with ``"family": "COMP"``, or the rest of ``"COMP:buttonCOMP"``):
    ``"button"``. None when ``word`` does not end in ``family``, or is that family and
    nothing else. A separator before the ending goes with it (``"button_comp"``)."""
    fam, stem = family_suffix(word)
    stem = stem.rstrip(" _")
    return stem if fam == str(family).upper() and stem else None


def grounded_token(op_type: str, explicit_family: str = None):
    """Look up the live-real build token for (family, op_type) in the grounding index.
    Returns None when not grounded (index empty or op absent).

    The family is the ``family`` field, else the prefix of ``"CHOP:noise"``, else the
    suffix of TouchDesigner's own type name (``"noiseCHOP"``, ticket 87): the three
    spellings of one operator give one token. A type that names no family in any of the
    three ways is not looked up here; the alias table places it (``resolve_raw``).

    This is the BUILD-TIME half of the grounding override: it rewrites the emitted
    .n token to the captured live token per op. The validation-side half —
    engine/validation/grounding_validator.py (GroundingValidator.ground_design /
    .validate) — reads the SAME KB source (KB/operators.json build_token) so the
    builder and td_validate agree on grounding by construction."""
    idx = load_build_token_index()
    if not idx:
        return None
    fam = (explicit_family or "").upper()
    t = op_type.split(":", 1)[1] if ":" in op_type else op_type
    if not fam and ":" in op_type:
        fam = op_type.split(":", 1)[0].upper()
    if not fam:
        # TouchDesigner's own type name: the family is its suffix. Without this the
        # suffix was cut off further down and the rest written as the token, which for
        # 69 of the KB's 647 operators is not the word TouchDesigner uses
        # ("geometryCOMP" -> COMP:geometry, the KB says COMP:geo).
        fam, t = family_suffix(t)
        if not fam:
            return None
    key = alnum(t)
    hit = idx.get((fam, key))
    if hit:
        return hit
    # OPType-style types carry the family as a suffix ("renameCHOP"); the
    # grounding aliases are family-stripped, so retry without it. Otherwise
    # the lookup misses and the legacy map emits an invalid .n token
    # (proven live: type "renameCHOP" imported as a baseCOMP placeholder).
    if key.endswith(fam.lower()) and len(key) > len(fam):
        return idx.get((fam, key[: -len(fam)]))
    return None


def resolve_raw(op_type: str, container_path: str, explicit_family: str = None,
                log: Optional[Callable[[str], None]] = None,
                on_default: Optional[Callable[[str, str], None]] = None) -> str:
    """Legacy wiki-display-derived resolver (INTERNAL_NAME_MAP + OP_TYPE_MAP + family
    inference). Used as the fallback when grounding has no entry for the op."""
    log = log or _quiet
    families = list(FAMILIES)

    log(f"  _map_op_type: input='{op_type}' family='{explicit_family}'")

    # Normalize input: strip whitespace and convert "Audio Device In" to "audiodevicein"
    op_type_normalized = op_type.replace(" ", "").replace("_", "").strip()

    # Already in FAMILY:type format - return as-is
    for family in families:
        if op_type.upper().startswith(f"{family}:"):
            # Already formatted, just normalize case: "chop:noise" -> "CHOP:noise"
            rest = op_type[len(family)+1:]
            # "COMP:buttonCOMP" names its family twice: the type is "button"
            word = rest if rest in OP_TYPE_MAP else named_twice(rest, family) or rest
            result = in_family(word, family)
            log(f"  _map_op_type: already formatted -> {result}")
            return result

    op_lower = op_type.lower()
    op_normalized_lower = op_type_normalized.lower()

    # A type that names its family twice ("buttonCOMP" with "family": "COMP") is the
    # word before the ending, as "buttonCOMP" alone is further down. Without this the
    # steps below wrote the word as given (COMP:buttonCOMP) for every operator the KB
    # has no build token for, and TouchDesigner loads a Base COMP from that. An alias
    # the table holds with its family ("null_chop", "midiinCHOP") is looked up whole.
    if explicit_family and not ({op_type, op_lower, op_normalized_lower} & OP_TYPE_MAP.keys()):
        stem = named_twice(op_type, explicit_family)
        if stem:
            result = in_family(stem, explicit_family)
            log(f"  _map_op_type: family named twice -> {result}")
            return result

    # PRIORITY 1: Explicit family OVERRIDES OP_TYPE_MAP for ambiguous operators
    # This fixes: {"type": "noise", "family": "CHOP"} -> CHOP:noise (not TOP:noise)
    # BUG 1: also override whenever family is POP. OP_TYPE_MAP has ZERO POP entries, so
    # a POP basename that collides with a mapped SOP/TOP (box/tube/point/particle ->
    # SOP:box ...) would otherwise mis-resolve to the wrong family despite family:"POP".
    if explicit_family and (
        op_lower in AMBIGUOUS_OPERATORS
        or op_normalized_lower in AMBIGUOUS_OPERATORS
        or explicit_family.upper() == "POP"
    ):
        family_upper = explicit_family.upper()
        # BUG-011 FIX: Use internal name if different from user name
        internal_name = INTERNAL_NAME_MAP.get(op_lower, op_type)
        log(f"  Using explicit family {family_upper} for operator '{op_type}' -> {internal_name}")
        return f"{family_upper}:{internal_name}"

    # PRIORITY 2: Direct lookup in OP_TYPE_MAP
    if op_type in OP_TYPE_MAP:
        mapped = OP_TYPE_MAP[op_type]
        mapped_family = mapped.split(":")[0]
        log(f"  _map_op_type: found in OP_TYPE_MAP -> {mapped}")
        # Warn if ambiguous operator used without explicit family
        if op_lower in AMBIGUOUS_OPERATORS and not explicit_family:
            log(f"  [WARN] '{op_type}' exists in multiple families - defaulting to {mapped_family}")
            log(f"         Add 'family' field to specify: CHOP, TOP, SOP, or DAT")
        # Warn if user provided conflicting family for non-ambiguous operator
        elif explicit_family and explicit_family.upper() != mapped_family:
            log(f"  [WARN] '{op_type}' only exists as {mapped_family}, ignoring family='{explicit_family}'")
        return mapped

    # Try lowercase
    if op_lower in OP_TYPE_MAP:
        mapped = OP_TYPE_MAP[op_lower]
        mapped_family = mapped.split(":")[0]
        log(f"  _map_op_type: found lowercase in OP_TYPE_MAP -> {mapped}")
        # Warn if ambiguous operator used without explicit family
        if op_lower in AMBIGUOUS_OPERATORS and not explicit_family:
            log(f"  [WARN] '{op_type}' exists in multiple families - defaulting to {mapped_family}")
            log(f"         Add 'family' field to specify: CHOP, TOP, SOP, or DAT")
        # Warn if user provided conflicting family for non-ambiguous operator
        elif explicit_family and explicit_family.upper() != mapped_family:
            log(f"  [WARN] '{op_type}' only exists as {mapped_family}, ignoring family='{explicit_family}'")
        return mapped

    # Try normalized (spaces/underscores removed): "Audio Device In" -> "audiodevicein"
    if op_normalized_lower in OP_TYPE_MAP:
        mapped = OP_TYPE_MAP[op_normalized_lower]
        mapped_family = mapped.split(":")[0]
        log(f"  _map_op_type: found normalized in OP_TYPE_MAP -> {mapped}")
        return mapped

    # PRIORITY 3: Explicit family for unknown operators (not in map)
    if explicit_family:
        family_upper = explicit_family.upper()
        # BUG-011 FIX: Use internal name if different from user name
        internal_name = INTERNAL_NAME_MAP.get(op_lower, op_type)
        log(f"  Using explicit family {family_upper} for unknown operator '{op_type}' -> {internal_name}")
        return f"{family_upper}:{internal_name}"

    # Handle combined format like "noiseCHOP", "levelTOP", "mathCHOP", etc.
    # Pattern: {operatorName}{FAMILY} -> FAMILY:{operatorName}
    for family in families:
        if op_type.upper().endswith(family):
            base_type = op_type[:-len(family)].rstrip(" _")
            if base_type:
                return in_family(base_type, family)
        # Also check lowercase suffix (e.g., "noiseChop")
        if op_lower.endswith(family.lower()):
            base_type = op_type[:-len(family)].rstrip(" _")
            if base_type:
                return in_family(base_type, family)

    # Infer family from container name
    container_name = container_path.split("/")[-1].lower()
    # BUG-011 FIX: Always use internal name for inferred/default cases
    internal_name = INTERNAL_NAME_MAP.get(op_lower, op_type)

    if "audio" in container_name:
        result = f"CHOP:{internal_name}"
        log(f"  _map_op_type: inferred from container 'audio' -> {result}")
        return result
    elif "particle" in container_name:
        result = f"TOP:{internal_name}"
        log(f"  _map_op_type: inferred from container 'particle' -> {result}")
        return result
    elif any(x in container_name for x in ["visual", "core", "ray", "glitch", "composite"]):
        result = f"TOP:{internal_name}"
        log(f"  _map_op_type: inferred from container name -> {result}")
        return result

    # Default to TOP -- the caller warns loudly (on_default): an ungrounded type with no
    # family silently becomes TOP:* here, which TD imports as a base COMP when the token
    # is wrong (the GAPS BUG-1 symptom).
    if on_default is not None:
        on_default(op_type, internal_name)
    log(f"  [WARN] _map_op_type: '{op_type}' NOT FOUND in OP_TYPE_MAP - defaulting to TOP:{internal_name}")
    return f"TOP:{internal_name}"
