#!/usr/bin/env python3
"""USER custom-component engine (Wave 7): parse → author → commit.

One unified, name-keyed record per component in user_components.json:
  structural — component_manifest.offline_entry(...) + the engine's own
               harvest stamp (method="offline_manifest": the builder applies the
               strict NAME-authority wiring policy; see toe_builder_bridge);
  semantic   — LLM-authored summary/use_cases + the interface-scoped
               contained_operators inventory + custom parent parameters parsed
               from the interface COMP's .cparm (Δ7).

Retrieval side: 2–3 block chunks per component are upserted INCREMENTALLY into a
separate user Chroma store at paths.user_index_dir()/vector_db (collection
td_unified, same embedding regime as the shipped KB — resolved via
search_docs._resolve_embedding so the stores share one embedding space). There is
deliberately NO user BM25 / pickle: user chunks reach ranking by candidate
injection in the retrieval stack, never by rank fusion.

Integrity wording (W7 #46): user_index/manifest.json is SELF-SIGNED —
corruption/torn-write detection in the local trust domain ONLY, ZERO tamper
resistance (consistent with kb_integrity.py's documented scope). The
semantic_hash map inside it is the staleness guard: edits to summary/use_cases/
custom-parameter descriptions in user_components.json after ingest trip a loud
warning at store load until re-commit/reindex_all.

Import surface (W7 #44/#47): the three chunk-text templates are COPIED from
kb_build/ingest_palette.py §6.4 (the template source of truth) and the pure
helpers (make_row / slug / coerce_meta / STORE_BLOCK) are lifted from
kb_build/common.py, so this runtime module never imports kb_build.common (whose
module body hardcodes a dev-tree root). chromadb / sentence-transformers imports
stay LAZY (inside functions) for hermetic import hygiene.

Concurrency: every commit-side mutation (registry write + chroma upsert +
manifest write) runs under a lockfile at <user_dir>/.locks/user_index.lock —
deliberately OUTSIDE the guarded user_index/ tree (a lock inside it deadlocks
maintenance and pins the dir open on Windows).
"""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO = Path(__file__).resolve().parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
import bootstrap  # noqa: E402

bootstrap.setup()

from paths import (  # noqa: E402
    KB_ROOT, kb_palette_components_path, user_components_path, user_index_dir,
    user_palette_dir, user_palette_dir_info)
from core.component_manifest import (  # noqa: E402
    ComponentManifestError, manifest_from_tox)
from core.component_manifest import offline_entry as _offline_entry  # noqa: E402
from core.component_manifest import parm_quoted_fields as _parm_quoted_fields  # noqa: E402
from core.component_manifest import quoted_lines as _quoted_lines  # noqa: E402
from core.component_registry import file_stamp  # noqa: E402
from core.custom_pars import STYLES as _STYLES, style_of as _style_of  # noqa: E402
from core.unpacking import in_short as _in_short  # noqa: E402

USER_COLLECTION = "td_unified"

REGISTRY_SKELETON = {
    "version": 1,
    "description": ("TD Builder USER component registry (kb_build/user_components.py). "
                    "Merged over KB/palette_components.json at load; user entries win "
                    "on name collision. Offline-grounded: NAME authority only. "
                    "summary/use_cases/custom-parameter descriptions are editable, but "
                    "edits require re-commit (register_component) or reindex_all() to "
                    "reach search — the user_index manifest's semantic_hash flags "
                    "stale entries loudly until then."),
    "components": {},
}


class UserComponentError(Exception):
    """Engine-level registration failure with a machine-readable kind."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


# ---------------------------------------------------------------------------
# Helpers lifted from kb_build/common.py (pure; lifted so the runtime tool has
# zero dependency on common.py's hardcoded dev-tree root). Keep byte-compatible.
# ---------------------------------------------------------------------------
STORE_BLOCK = "td_block"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def make_row(rid: str, text: str, ctype: str, store: str,
             meta: Optional[dict] = None, parent: Optional[str] = None) -> dict:
    m = dict(meta or {})
    m["type"] = ctype
    m["__source_store"] = store
    m["parent_chunk"] = parent
    return {"id": rid, "text": text, "chunk_type": ctype, "parent_chunk": parent, "meta": m}


def coerce_meta(meta: dict) -> dict:
    """Chroma metadata coercion — byte-compatible with the shipped pipeline."""
    out: Dict[str, Any] = {}
    for k, v in (meta or {}).items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            out[k] = v
        elif isinstance(v, (list, tuple, set)):
            out[k] = "|".join(str(x) for x in v)
        elif isinstance(v, dict):
            out[k] = json.dumps(v, ensure_ascii=False, sort_keys=True)
        else:
            out[k] = str(v)
    return out


# ---------------------------------------------------------------------------
# .cparm mini-parser (Δ7) — custom parent parameter definitions.
#
# Ground truth: offline toeexpand of real palette comps on TD 2025.32820
# (bloom.tox, moviePlayer.tox; W1 widened to masterRadioMenu / noise /
# graphPlot / changeColor + a 277-comp sweep). Observed line grammar:
#   <typecode> <Name> <"Label"> <value fields...> <Page>
#       [<menuflags> <menucount> (<token> <label>)*] <order>
#       [2 <menu-source-expr>] [<enable-expr>] [1 <help>]
# Multi-word page names arrive QUOTED on the par line (and in the pages
# header); a quoted default embeds a quote of the active kind as \q. The
# value-field count varies by save format (bloom: one trailing string slot;
# moviePlayer: two) and by type (multi-component pars repeat
# (<int> <default> <""×n>) groups). The parser is type-aware and CONSERVATIVE:
# it extracts name/label/page/order, menu token+label pairs (tokens VERBATIM),
# a best-effort default (on/off for a switch), and min/max for the simple
# single-component number layout;
# anything it cannot prove degrades to {name, label[, page]} with a warning —
# a registration NEVER fails over an exotic par line.
#
# The tail's help STRING is validated (the [1 <help>] marker form, confirmed
# on graphPlot) but deliberately not emitted as a field yet. The string slots after
# a single value are its text and, in the newer save form, its default expression
# (the line layout in MCP/engine/core/custom_pars.py); no "help" is guessed from them.
# ---------------------------------------------------------------------------
_NUM_RE = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
_INT_RE = re.compile(r"^-?\d+$")

# What a parameter is, by the low byte of its typecode. The other bytes say how many
# values it has, whether an enable expression or a help text follows, and which save
# format wrote it, so the whole code never decides. The table is the builder's own
# (STYLES in MCP/engine/core/custom_pars.py). Menus and numbers are not listed here:
# their lines are told apart by structure. A button or a header holds no value, so
# no saved constant becomes its default; one that a saved expression or binding sets
# keeps that expression as its default (custom_parameters_from_skeleton looks at the
# expressions first). A reference (to an operator, a file, a folder) is text.
_CLASS_OF_STYLE = {
    code: {"none": style, "toggle": "toggle", "text": "string"}[kind]
    for style, (code, _layout, _suffixes, kind, _count) in _STYLES.items()
    if kind in ("none", "toggle", "text")}
_NO_VALUE_CLASSES = {style for style, spec in _STYLES.items() if spec[3] == "none"}

# A switch's definition stores its value as 0 or 1, the .parm file as off or on.
_SWITCH_VALUES = {"0": "off", "1": "on", "off": "off", "on": "on"}


# Quote-aware tokenizer: [(token, was_quoted)] — the engine's parm_quoted_fields
# is the SINGLE SOURCE for TD's quoting convention (double/single quoting, \q
# escapes for the active quote kind, all other backslashes literal). The .parm
# override seam (component_manifest) and this .cparm parser must never fork on
# escaping (A1/A2), so this is a binding, not a copy.
_cparm_tokens = _parm_quoted_fields


def _num(s: str):
    return int(s) if _INT_RE.match(s) else float(s)


def _tail_rest_ok(rest: List[str], rest_q: List[bool]) -> bool:
    """What may follow <order>:  [2 <menu-source-expr>] [<enable-expr>] [1 <help>]
    — every element optional. Ground truth (TD 2025.32820): the leading 2 is a
    MARKER (menu source is an expression: tdu.ParMenu / op('...').par.x — noise
    'Format', masterRadioMenu 'Font'/'Value0', moviePlayer 'Audiodriver'), NOT a
    count, and 1 marks a trailing help string (graphPlot 'Rangeoctavesy'). The
    old int-N-then-N-tokens reading was generalized from the one shape it
    happened to fit ([2 src enable]) and rejected every other real tail."""
    i, n = 0, len(rest)
    if i < n and not rest_q[i] and rest[i] == "2" and i + 1 < n:
        i += 2                                     # 2 <menu-source-expr>
    if i < n and not (not rest_q[i] and rest[i] == "1" and i + 1 < n):
        i += 1                                     # <enable-expr>
    if i + 1 < n and not rest_q[i] and rest[i] == "1":
        i += 2                                     # 1 <help>
    return i == n


def _parse_cparm_tail(tail: List[str], tail_q: List[bool]):
    """Validate + parse everything after the Page token. Returns
    (menu_pairs, order) or None when the tail doesn't match a known form:
      <order> [rest]  |  <flags> <count> (<tok> <lab>)*count <order> [rest]
    where [rest] is per _tail_rest_ok."""
    if not tail or tail_q[0] or not _INT_RE.match(tail[0]):
        return None
    # menu form first (an exact-length match is unambiguous)
    if len(tail) >= 2 and not tail_q[1] and _INT_RE.match(tail[1]):
        cnt = int(tail[1])
        base = 2 + 2 * cnt                          # flags count (tok lab)*cnt
        if cnt > 0 and len(tail) > base and not tail_q[base] \
                and _INT_RE.match(tail[base]) \
                and _tail_rest_ok(tail[base + 1:], tail_q[base + 1:]):
            pairs = [{"token": tail[2 + 2 * k], "label": tail[3 + 2 * k]}
                     for k in range(cnt)]
            return (pairs, int(tail[base]))
    if _tail_rest_ok(tail[1:], tail_q[1:]):
        return ([], int(tail[0]))
    return None


def _extract_default(rec: dict, V: List[str], VQ: List[bool], typecode: int,
                     menu: List[dict]) -> Optional[str]:
    """Best-effort default (+ min/max/type_class) from the value fields V.
    Mutates rec; returns a warning string or None. A switch's default is the word
    'on' or 'off', as TouchDesigner saves it, and it has no min/max."""
    if menu:
        rec["type_class"] = "menu"
        rec["menu"] = menu
        tokens = {m["token"] for m in menu}
        for v in reversed(V):
            if v == "":
                continue
            if v in tokens:
                rec["default"] = v
                return None
            if _NUM_RE.match(v):
                return None      # reached the numeric zone — legitimately no default
            return (f".cparm par '{rec['name']}': default {v!r} is not among "
                    f"the menu tokens — omitted")
        return None

    # trailing slot zone: empty / quoted / non-numeric tokens. An UNQUOTED
    # literal `None` is TD's empty-slot placeholder in some save formats
    # (graphPlot 'Rangeoctavesy', typecode 773198338) — committing it as a
    # string default would be silent-wrong, so it counts as empty; a QUOTED
    # "None" stays a deliberate string value.
    k = len(V) - 1
    slot_pairs: List[Tuple[str, bool]] = []
    while k >= 0 and (V[k] == "" or VQ[k] or not _NUM_RE.match(V[k])):
        slot_pairs.append((V[k], VQ[k]))
        k -= 1
    nonempty = [s for s, q in reversed(slot_pairs)
                if s != "" and (q or s != "None")]

    known = _CLASS_OF_STYLE.get(typecode & 0xFF)
    if known:
        rec["type_class"] = known
    if known in _NO_VALUE_CLASSES:
        return None
    if known == "toggle":
        if nonempty:                             # a switch holds no text: an expression
            rec["default"], rec["default_is_expression"] = nonempty[-1], True
            return None
        value = _SWITCH_VALUES.get(V[k]) if k >= 0 else None
        if value is None:
            return f".cparm par '{rec['name']}': no on/off default recognized"
        rec["default"] = value
        return None
    if known == "string":
        # one value: 1 <6 range fields> <marker> <number> <text> [<default expression>].
        # The text is read at its place, so one that looks like a number stays text.
        if len(V) not in (10, 11):
            return (f".cparm par '{rec['name']}': text layout not recognized — "
                    f"default omitted")
        text, expr = (["" if s == "None" and not q else s
                       for s, q in zip(V[9:], VQ[9:])] + [""])[:2]
        rec["default"] = text or expr
        if (expr and not text) or _EXPR_DEFAULT_RE.match(text):
            rec["default_is_expression"] = True             # AM5
        return None
    if nonempty:
        rec["type_class"] = "string"
        rec["default"] = nonempty[0]
        if _EXPR_DEFAULT_RE.match(rec["default"]):
            rec["default_is_expression"] = True             # AM5
        return None
    if k < 0:
        return f".cparm par '{rec['name']}': no default field recognized"

    if len(V) > 11:
        # multi-component layout: repeated (<int> <default> <""×s>) groups from
        # the right (s = save-format slot count, 1 or 2). Anything that doesn't
        # match cleanly degrades to no default.
        j = len(V) - 1
        s = 0
        while j >= 0 and V[j] == "":
            s += 1
            j -= 1
        defaults: List[Any] = []
        if s in (1, 2):
            while j >= 1 and _NUM_RE.match(V[j]) and _NUM_RE.match(V[j - 1]):
                defaults.append(_num(V[j]))
                j -= 2
                s2 = 0
                while j >= 0 and V[j] == "":
                    s2 += 1
                    j -= 1
                if s2 != s:
                    break
        if len(defaults) >= 2:
            rec["type_class"] = "multi"
            rec["default"] = list(reversed(defaults))
            return None
        return (f".cparm par '{rec['name']}': multi-component layout not "
                f"recognized — default omitted")

    # simple single-component layout (10/11 fields): default is the last numeric
    # before the slot zone; min/max sit at fixed offsets 3 and 6 (both formats).
    rec["type_class"] = "number"
    rec["default"] = _num(V[k])
    if len(V) in (10, 11) and _NUM_RE.match(V[3]) and _NUM_RE.match(V[6]):
        lo, hi = _num(V[3]), _num(V[6])
        if lo <= hi:
            rec["min"], rec["max"] = lo, hi
    return None


def parse_cparm(text: str) -> Tuple[List[str], List[dict], List[str]]:
    """Parse a .cparm file's text → (pages, pars, warnings). Pars are sorted by
    (page order per the header, UI order field, name) for deterministic output."""
    pages, pars, warnings = _cparm_records(text)
    for r in pars:
        r.pop("_typecode")
    return pages, pars, warnings


def custom_parameter_list(text: str) -> Tuple[List[dict], List[str]]:
    """What expand_toe_file says of a .cparm file: ([{"name", "type", "page"}, ...] in the
    order of the dialog, the lines that could not be read). `type` is the word a design uses
    for it, with "size" where there are several numbers in a row. A parameter whose page
    could not be told apart has none."""
    _pages, pars, warnings = _cparm_records(text)
    out = []
    for r in pars:
        word, size = _style_of(r["_typecode"])
        out.append({"name": r["name"], "type": word, **({"size": size} if size > 1 else {}),
                    **({"page": r["page"]} if "page" in r else {})})
    return out, [w for w in warnings if w.startswith(_UNPARSEABLE)]


_UNPARSEABLE = "unparseable .cparm line skipped"


def _cparm_records(text: str) -> Tuple[List[str], List[dict], List[str]]:
    """parse_cparm, each record with its `_typecode`."""
    pages: List[str] = []
    pars: List[dict] = []
    warnings: List[str] = []
    for raw in _quoted_lines(text or ""):
        line = raw.strip()
        if not line or line == "?":
            continue
        toks = _cparm_tokens(line)
        vals = [t for t, _ in toks]
        quoted = [q for _, q in toks]
        if vals[0] == "pages":
            pages = vals[2:] if len(vals) >= 3 else []
            continue
        if len(vals) < 5 or not _INT_RE.match(vals[0]):
            warnings.append(f"{_UNPARSEABLE}: {_in_short(' '.join(line.split()))}")
            continue
        typecode = int(vals[0])
        rec: dict = {"name": vals[1], "label": vals[2], "_typecode": typecode}
        # page scan is LEFT-to-right with tail validation (the page always
        # precedes the menu block; a value field that collides with a page name
        # fails tail validation and the scan continues). Quoted tokens ARE
        # candidates: TD quotes multi-word page names on the par line
        # ("Change Color", "X Units") — skipping them degraded every par on
        # such pages (A3).
        parsed = None
        page_hint = None
        for i in range(3, len(vals) - 1):
            if vals[i] not in pages:
                continue
            if page_hint is None:
                page_hint = vals[i]
            got = _parse_cparm_tail(vals[i + 1:], quoted[i + 1:])
            if got is not None:
                parsed = (i, got)
                break
        if parsed is None:
            # degrade contract: {name, label[, page]} — the page rides along
            # when a page token is present even though the tail failed.
            if page_hint is not None:
                rec["page"] = page_hint
            warnings.append(f".cparm par '{rec['name']}': page/tail not recognized — "
                            f"degraded to name/label"
                            f"{'/page' if page_hint is not None else ''} only")
            pars.append(rec)
            continue
        i, (menu, order) = parsed
        rec["page"] = vals[i]
        rec["_order"] = order
        warn = _extract_default(rec, vals[3:i], quoted[3:i], typecode, menu)
        if warn:
            warnings.append(warn)
        pars.append(rec)

    page_rank = {p: n for n, p in enumerate(pages)}
    pars.sort(key=lambda r: (page_rank.get(r.get("page"), 1 << 20),
                             r.get("_order", 1 << 20), r["name"]))
    for r in pars:
        r.pop("_order", None)
    return pages, pars, warnings


# AM5: a string default of this shape is a Python EXPRESSION TD evaluates (the
# relative_path_guard's app.samplesFolder/app.userPaletteFolder roots, me./op()/
# parent() references, ...), not a literal value. A bare word such as 'app' or
# 'operator' does not match: the root must be followed by '.', '(' or '['.
_EXPR_DEFAULT_RE = re.compile(
    r"^\s*(app|project|me|parent|op|ipar|iop|tdu|mod|ui|root|var|ext|absTime)"
    r"\s*[.(\[]")

# AM3: TD saves a multi-component custom parameter as one .parm line per
# component, the base name plus a suffix (Tint -> Tintr/Tintg/Tintb).
_MULTI_SUFFIX_SETS = ("xyzw", "rgba", "uvw", "wh")


def _multi_override(rec: dict, overrides: Dict[str, str], declared: set):
    """(value list | None, warning | None) for a multi-component par from its
    suffixed .parm lines. A complete suffix set is reassembled; a partial one
    means the saved value is known to differ but cannot be rebuilt, so the
    default is omitted (Δ7 degrade contract) rather than left stale."""
    name, n = rec["name"], len(rec.get("default") or [])
    sets = [ss[:n] for ss in _MULTI_SUFFIX_SETS if len(ss) >= n]
    sets.append([str(k) for k in range(1, n + 1)])
    for ss in sets:
        keys = [name + sfx for sfx in ss]
        if all(k in overrides and k not in declared for k in keys):
            return ([_num(overrides[k]) if _NUM_RE.match(overrides[k])
                     else overrides[k] for k in keys], None)
    stray = sorted(k for k in overrides
                   if k not in declared and k.startswith(name)
                   and len(k) == len(name) + 1
                   and (k[-1] in "xyzwrgbauvh" or k[-1].isdigit()))
    if stray:
        return None, (f"custom par '{name}': saved component value(s) "
                      f"{', '.join(stray)} do not form a complete set — "
                      f"default omitted")
    return None, None


def custom_parameters_from_skeleton(skeleton: dict) -> Tuple[List[dict], List[str]]:
    """Custom parent parameters with EFFECTIVE defaults: the .cparm definition
    default, overridden by the interface COMP's saved .parm value when the .tox
    carries a non-default (values live in .parm, definitions in .cparm). A par
    that runs on an expression records that expression as its default
    (default_is_expression), never the cached constant beside it. A par at its
    constant records the constant, also when a text is saved beside it."""
    files = skeleton.get("interface_files") or {}
    text = files.get("cparm")
    if not text:
        return [], []
    _pages, pars, warnings = parse_cparm(text)
    overrides = files.get("parm_values") or {}
    # AM4: pars that run on the expression (or binding) of their saved .parm line.
    # Their constant is TD's stale cache of the last value, never the truth.
    exprs = files.get("parm_expressions") or {}
    declared = {rec["name"] for rec in pars}
    for rec in pars:
        if rec.get("type_class") == "multi":
            by_expr = sorted(k for k in exprs
                             if k not in declared and k.startswith(rec["name"])
                             and len(k) == len(rec["name"]) + 1)
            if by_expr:
                rec.pop("default", None)
                warnings.append(f"custom par '{rec['name']}': component(s) "
                                f"{', '.join(by_expr)} are set by expression — "
                                f"default omitted")
                continue
            vals, warn = _multi_override(rec, overrides, declared)
            if vals is not None:
                rec["default"] = vals
            elif warn:
                rec.pop("default", None)
                warnings.append(warn)
            continue
        expr = exprs.get(rec["name"])
        if expr is not None:
            rec["default"] = expr                    # the expression, verbatim
            rec["default_is_expression"] = True
            continue
        ov = overrides.get(rec["name"])
        if ov is not None and rec.get("type_class") not in _NO_VALUE_CLASSES:
            if rec.get("type_class") == "toggle":
                ov = _SWITCH_VALUES.get(ov, ov)
                if ov not in ("on", "off"):
                    rec.pop("default", None)
                    rec.pop("default_is_expression", None)
                    warnings.append(f"custom par '{rec['name']}': saved value {ov!r} "
                                    f"is not on or off — default omitted")
                    continue
            if rec.get("type_class") == "number" and not _NUM_RE.match(ov):
                # a number par cannot hold a word: never commit an impossible
                # record (number with default 'off') — omit, and say so
                rec.pop("default", None)
                warnings.append(f"custom par '{rec['name']}': saved value {ov!r} "
                                f"is not a number — default omitted")
                continue
            rec["default"] = _num(ov) if rec.get("type_class") == "number" else ov
            rec.pop("default_is_expression", None)   # a saved constant wins
    return pars, warnings


# ---------------------------------------------------------------------------
# Parse → entry
# ---------------------------------------------------------------------------
def parse_component(tox_path) -> dict:
    """toeexpand + parse a .tox (or expanded .dir) → registration skeleton:
    the full manifest_from_tox return plus parsed custom_parameters."""
    skeleton = manifest_from_tox(tox_path)
    skeleton["file"] = file_stamp(tox_path)     # which file this is a reading of
    pars, warnings = custom_parameters_from_skeleton(skeleton)
    skeleton["custom_parameters"] = pars
    skeleton["parse_warnings"] = warnings
    return skeleton


def _complexity_bucket(op_count) -> Optional[str]:
    """Op-count buckets (owner decision 5)."""
    if not isinstance(op_count, int):
        return None
    return "simple" if op_count <= 10 else ("moderate" if op_count <= 40 else "complex")


def relative_path_guard(source: str, tox_path: str) -> None:
    """G6 (single home = the engine): 'user'/'derivative' sources emit an
    app.userPaletteFolder/app.samplesFolder-relative EXPRESSION; an absolute
    tox_path there produces a broken `app.userPaletteFolder + '/C:/...'`."""
    if source not in ("user", "derivative"):
        return
    p = str(tox_path).replace("\\", "/")
    if Path(p).is_absolute() or (len(p) > 1 and p[1] == ":"):
        root = "app.userPaletteFolder" if source == "user" else "app.samplesFolder"
        raise UserComponentError(
            "absolute_tox_path",
            f"source '{source}' emits a {root}-relative expression, so tox_path "
            f"must be RELATIVE to that palette root (got '{p}'). Pass e.g. "
            f"'<name>.tox' (or use save_to_palette=true, which computes it), or "
            f"use source 'project' for a plain absolute path constant.")


def build_entry(skeleton: dict, *, source: str, tox_path: str,
                category: Optional[str] = None, summary: str,
                use_cases: Optional[List[str]] = None,
                parameter_descriptions: Optional[Dict[str, str]] = None
                ) -> Tuple[dict, List[str]]:
    """Unified registry record (structural + semantic) from a parse skeleton.
    Returns (entry, warnings). Stamps harvest.method itself (offline_entry does
    NOT — without the stamp the builder defaults to index-authority over
    NAME-SORTED indexes: silent BUG-3-class mis-wiring on multi-connector comps)."""
    emitted = str(tox_path).replace("\\", "/")
    relative_path_guard(source, emitted)

    entry = _offline_entry(skeleton["manifest"], skeleton["inner_type"],
                           source=source, tox_path=emitted, category=category,
                           subcompname=skeleton.get("subcompname"))
    entry["harvest"] = {"method": "offline_manifest",
                        "date": datetime.date.today().isoformat()}
    if skeleton.get("file"):    # so that a build can say when the file is another one
        entry["file"] = dict(skeleton["file"])

    warnings: List[str] = list(skeleton.get("parse_warnings") or [])
    entry["summary"] = " ".join(str(summary or "").split())
    if not entry["summary"]:
        raise UserComponentError("missing_summary",
                                 "a non-empty 'summary' is required at commit "
                                 "(run prepare=true first and author one)")
    entry["use_cases"] = [str(u).strip() for u in (use_cases or []) if str(u).strip()]
    entry["contained_operators"] = list(skeleton.get("contained_operators") or [])
    entry["complexity"] = _complexity_bucket(entry.get("operator_count"))

    pars = [dict(p) for p in (skeleton.get("custom_parameters") or [])]
    descs = dict(parameter_descriptions or {})
    by_name = {p["name"]: p for p in pars}
    for pname, desc in descs.items():
        d = str(desc or "").strip()
        if not d:
            continue
        if pname in by_name:
            by_name[pname]["description"] = d
        else:
            warnings.append(f"description for unknown custom parameter '{pname}' "
                            f"dropped (not found on re-parse)")
    if pars:
        entry["custom_parameters"] = pars
    return entry, warnings


def semantic_hash_of_entry(entry: dict) -> str:
    """Content hash over the SEMANTIC fields — the staleness basis recorded in
    user_index/manifest.json. Covers custom-parameter names + descriptions (Δ7).
    Copied (with cross-reference) into retrieval_stack's user-store loader —
    both sides must stay in lockstep."""
    basis = {
        "summary": entry.get("summary") or "",
        "use_cases": list(entry.get("use_cases") or []),
        "contained_operators": list(entry.get("contained_operators") or []),
        "custom_parameters": [[p.get("name") or "", p.get("description") or ""]
                              for p in (entry.get("custom_parameters") or [])],
    }
    return hashlib.sha256(json.dumps(basis, sort_keys=True,
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Registry I/O (atomic tmp + os.replace)
# ---------------------------------------------------------------------------
def _registry_path(registry_path=None) -> Path:
    return Path(registry_path) if registry_path else user_components_path()


def load_registry(registry_path=None) -> dict:
    reg_path = _registry_path(registry_path)
    if reg_path.is_file():
        try:
            spec = json.loads(reg_path.read_text(encoding="utf-8-sig"))
            if not isinstance(spec.get("components"), dict):
                raise ValueError('missing "components" object')
            return spec
        except Exception as e:
            raise UserComponentError(
                "registry_unreadable",
                f"existing registry {reg_path} is unreadable ({e}); fix or "
                f"remove it first") from e
    return json.loads(json.dumps(REGISTRY_SKELETON))


def _write_registry(spec: dict, registry_path=None) -> Path:
    reg_path = _registry_path(registry_path)
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = reg_path.with_name(reg_path.name + ".tmp")
    tmp.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, reg_path)
    return reg_path


def upsert_registry_entry(name: str, entry: dict, registry_path=None) -> bool:
    """Atomic upsert; returns True when an existing entry was replaced."""
    spec = load_registry(registry_path)
    replaced = name in spec["components"]
    spec["components"][name] = entry
    _write_registry(spec, registry_path)
    return replaced


def shipped_component_names() -> set:
    """Names in the SHIPPED KB/palette_components.json (shadow detection)."""
    try:
        spec = json.loads(kb_palette_components_path().read_text(encoding="utf-8"))
        comps = spec.get("components")
        return set(comps) if isinstance(comps, dict) else set()
    except Exception:
        return set()


# ---------------------------------------------------------------------------
# Commit lockfile — <user_dir>/.locks/user_index.lock, OUTSIDE user_index/.
# ---------------------------------------------------------------------------
_LOCK_STALE_S = 600.0


def _lock_path(registry_path=None) -> Path:
    """The lock sits beside the registry it guards (AM10): every writer of one
    registry — server, CLI, maintenance — contends on the same file."""
    return _registry_path(registry_path).parent / ".locks" / "user_index.lock"


@contextlib.contextmanager
def commit_lock(timeout_s: float = 30.0, registry_path=None):
    """O_CREAT|O_EXCL lockfile with stale-lock age-out. Two concurrent commits
    would otherwise interleave a lost update (comp searchable but vanished from
    the build registry). Not re-entrant: upsert_registry_entry does NOT take it
    (its in-process callers already hold it); a separate-process writer such
    as the CLI must wrap its call in this lock."""
    lock = _lock_path(registry_path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    fd = None
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.time():.0f}\n".encode("ascii"))
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > _LOCK_STALE_S:
                    lock.unlink(missing_ok=True)   # stale holder — age it out
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise UserComponentError(
                    "locked",
                    f"another registration holds {lock}; retry shortly (stale "
                    f"locks age out after {int(_LOCK_STALE_S)}s)")
            time.sleep(0.2)
    try:
        yield
    finally:
        try:
            os.close(fd)
        finally:
            lock.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Block chunks — templates COPIED from kb_build/ingest_palette.py §6.4 (source
# of truth), adjusted for the USER story: `user:`-namespaced ids,
# license_tier="user", builder-instantiation wording, the shadow-override
# sentence (4c), and the Δ7 custom-parameter sentence in block_io (menu tokens
# VERBATIM — they feed the string-menu-token build rule).
# ---------------------------------------------------------------------------
def _format_custom_par(p: dict) -> str:
    bits: List[str] = []
    if p.get("label") and p["label"] != p["name"]:
        bits.append(str(p["label"]))
    if p.get("menu"):
        bits.append("menu tokens: " + "|".join(m["token"] for m in p["menu"]))
    if p.get("default") not in (None, ""):
        d = p["default"]
        shown = ", ".join(str(x) for x in d) if isinstance(d, list) else str(d)
        # AM5: an expression default must not read as a literal value to copy
        bits.append(("default expression: " if p.get("default_is_expression")
                     else "default ") + shown)
    if p.get("min") is not None and p.get("max") is not None:
        bits.append(f"range {p['min']}..{p['max']}")
    s = p["name"] + (f" ({'; '.join(bits)})" if bits else "")
    if p.get("description"):
        s += f" — {p['description']}"
    return s


def component_block_rows(name: str, entry: dict,
                         shadows_shipped: bool = False) -> List[dict]:
    """block_overview / block_usecase / block_io rows for ONE user component."""
    category = entry.get("category") or "User"
    summary = entry.get("summary") or f"{name} user-registered component."
    use_cases = [u for u in (entry.get("use_cases") or []) if u]
    contained = [c for c in (entry.get("contained_operators") or []) if c]
    custom_pars = entry.get("custom_parameters") or []
    op_count = entry.get("operator_count")
    ins = [d.get("in_op") for d in (entry.get("inputs") or [])]
    outs = [d.get("out_op") for d in (entry.get("outputs") or [])]

    base_meta = {
        "name": name,
        "palette_name": name,
        "category": category,
        "has_ui": False,
        "complexity": entry.get("complexity"),
        "operator_count": op_count,
        "tox_path": entry.get("tox_path"),
        "wiki_url": None,
        "license_tier": "user",
    }
    oid = f"user:block:{slug(name)}:overview"
    shadow_txt = (" Overrides the Derivative palette component of the same name "
                  "at build time." if shadows_shipped else "")

    uc = f" Use for: {'; '.join(use_cases)}." if use_cases else ""
    cx = entry.get("complexity")
    detail = (f" ({op_count} inner operators{', ' + cx if cx else ''})"
              if op_count else "")
    ov = (f"USER COMPONENT: {name} [{category}] — {summary}"
          f" User-registered prebuilt component{detail}."
          f"{uc}{shadow_txt}"
          f" Instantiate via the builder: {{\"palette\": \"{name}\"}} — it loads "
          f"from your registered .tox at open time (do not hand-build).")
    rows = [make_row(oid, ov, "block_overview", STORE_BLOCK, dict(base_meta))]

    tags = ", ".join(use_cases) if use_cases else category
    usecase_txt = (f"USER USE-CASE: {name} ({category}). {summary} "
                   f"When you need {tags.lower()}, use the registered {name} "
                   f"component rather than building it from scratch. Tags: {tags}.")
    rows.append(make_row(f"user:block:{slug(name)}:usecase", usecase_txt,
                         "block_usecase", STORE_BLOCK, dict(base_meta), parent=oid))

    # Template deviation vs shipped §6.4 (noted): the shipped block_io gates on
    # lossless `contained` only; the user block_io is emitted when EITHER the
    # inventory OR custom parameters are non-empty (Δ7 — for many user comps the
    # custom pars ARE the primary interface).
    if contained or custom_pars:
        head = (f"USER COMPONENT I/O: {name} ({category}) —"
                f" in ops: {ins or 'none'}; out ops: {outs or 'none'}.")
        if contained:
            head += (f" Internal network of {op_count} operators"
                     f" ({', '.join(contained[:18])}).")
        # A5 honesty: the builder does NOT apply parameter values to a
        # {"palette"} placeholder (it loads the .tox at open time with its
        # saved defaults) — the old imperative "Set menu parameters by
        # string token" induced exactly that silently-dropped call. Keep
        # the verbatim-token rule; route value-setting to AFTER the build.
        rules = (". Menu values by string TOKEN (verbatim, never "
                 "index). The builder does not apply custom parameter "
                 "values to {\"palette\"} instantiations — set them "
                 "after the build (e.g. update_td_node_parameters).")
        wire = (f" Wire inner ops explicitly ('{name}/<op>'); a component "
                f"is never itself a data source.")
        pars_txt = [_format_custom_par(p) for p in custom_pars]
        io_meta = dict(base_meta)
        if contained:
            io_meta["contained_operators"] = contained
        texts = _io_texts(name, category, head, pars_txt, rules, wire)
        io_meta["io_parts"] = len(texts)     # AM13: marks the split layout
        for k, text in enumerate(texts, 1):
            rows.append(make_row(f"user:block:{slug(name)}:io" + (str(k) if k > 1 else ""),
                                 text, "block_io", STORE_BLOCK, dict(io_meta),
                                 parent=oid))
    return rows


# AM13: the embedding model reads at most 256 wordpieces of a chunk (the
# cross-encoder truncates too); text past that is silently ignored, so the late
# parameters of a many-parameter component could never be found. A block_io
# text over IO_PART_TOKENS (estimated) is split into parts that each name the
# component. Text that fits is byte-identical to the unsplit form. Measured
# against the real tokenizer, the estimate runs 0-20% above the real count on
# plain words and about even on code-like names and numbers, so 245 estimated
# tokens stays inside the window.
IO_PART_TOKENS = 245
_TOKEN_PIECE_RE = re.compile(r"[A-Za-z]+|\d+|[^\sA-Za-z\d]")


def approx_tokens(text: str) -> int:
    """Wordpiece estimate without a tokenizer: one token per punctuation mark,
    one per started 4 letters of a word, one per started 2 digits."""
    return sum(-(-len(w) // 2) if w.isdigit() else
               -(-len(w) // 4) if w.isalpha() else 1
               for w in _TOKEN_PIECE_RE.findall(text or ""))


def _io_texts(name: str, category: str, head: str, pars_txt: List[str],
              rules: str, wire: str) -> List[str]:
    """The block_io text, split into parts of <= IO_PART_TOKENS (estimated)
    when the whole is longer. Part 1 keeps the I/O summary, the rules and the
    first parameters; later parts carry only parameters. A single parameter
    longer than a part gets a part of its own (it is never cut)."""
    if not pars_txt:
        return [head + wire]
    whole = head + " Custom parameters: " + "; ".join(pars_txt) + rules + wire
    if approx_tokens(whole) <= IO_PART_TOKENS:
        return [whole]

    def cont_head(k, n):
        return (f"USER COMPONENT I/O, part {k} of {n}: {name} ({category}) — "
                f"custom parameters, continued: ")
    cont_tail = ". Menu values by string TOKEN (verbatim, never index)."
    more = " (list continues in part 2 of 99)"
    budgets = [IO_PART_TOKENS - approx_tokens(head + " Custom parameters: " + more
                                              + rules + wire),
               IO_PART_TOKENS - approx_tokens(cont_head(99, 99) + cont_tail)]
    groups: List[List[str]] = [[]]
    used = 0
    for t in pars_txt:
        cost = approx_tokens(t) + 1
        room = budgets[0] if len(groups) == 1 else budgets[1]
        if groups[-1] and used + cost > room:
            groups.append([])
            used = 0
        groups[-1].append(t)
        used += cost
    n = len(groups)
    if n == 1:
        return [whole]
    out = [head + " Custom parameters: " + "; ".join(groups[0])
           + f" (list continues in part 2 of {n})" + rules + wire]
    for k, g in enumerate(groups[1:], 2):
        out.append(cont_head(k, n) + "; ".join(g) + cont_tail)
    return out


# ---------------------------------------------------------------------------
# Incremental ingest into the user Chroma store
# ---------------------------------------------------------------------------
def _search_docs_mod():
    """File-relative import of MCP/server_core/search_docs.py (regime resolver)."""
    import importlib.util
    mod = sys.modules.get("td_user_search_docs")
    if mod is None:
        p = _REPO / "MCP" / "server_core" / "search_docs.py"
        spec = importlib.util.spec_from_file_location("td_user_search_docs", str(p))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["td_user_search_docs"] = mod
        spec.loader.exec_module(mod)
    return mod


def _kb_sha() -> Optional[str]:
    """kb_sha of the shipped KB (informational provenance in the user manifest)."""
    try:
        import importlib.util
        p = _REPO / "MCP" / "env_identity.py"
        spec = importlib.util.spec_from_file_location("td_user_env_identity", str(p))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.kb_identity(KB_ROOT)["kb_sha"]
    except Exception:
        return None


def _resolve_user_regime() -> dict:
    return _search_docs_mod()._resolve_embedding(KB_ROOT)


def _open_user_collection(create: bool = False):
    """(client, collection) for the user store, or (None, None) when absent.

    KF1: the READ path (create=False) must never create — chromadb's
    PersistentClient is create-if-missing, so opening an absent/empty store
    would manufacture a bare stub in its place. Probe read-only first; a
    missing store OR an empty collection reads as absent (the W2 degrade
    contract: count 0 == store-absent). Only the commit path (create=True)
    may create."""
    import chromadb                                    # lazy (hermetic CI)
    vdb = user_index_dir() / "vector_db"
    if not create:
        if not _search_docs_mod().chroma_store_doc_count(vdb, USER_COLLECTION):
            return None, None                          # None or 0 rows
        client = chromadb.PersistentClient(path=str(vdb))
        return client, client.get_collection(USER_COLLECTION)
    vdb.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(vdb))
    coll = client.get_or_create_collection(USER_COLLECTION)  # default L2 space
    return client, coll


def _write_user_manifest(semantic_hash: Dict[str, str], regime: dict) -> Path:
    mpath = user_index_dir() / "manifest.json"
    manifest = {
        "_comment": ("Self-signed user-store manifest: corruption/torn-write "
                     "detection in the LOCAL trust domain only — zero tamper "
                     "resistance. Regime must match the shipped KB or the "
                     "retrieval stack refuses the store loudly."),
        "embedding_model": regime["model_id"],
        "normalize": bool(regime["normalize"]),
        "query_prefix": regime["query_prefix"] or "",
        "collection": USER_COLLECTION,
        "kb_sha": _kb_sha(),
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "semantic_hash": dict(sorted(semantic_hash.items())),
    }
    mpath.parent.mkdir(parents=True, exist_ok=True)
    tmp = mpath.with_name(mpath.name + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, mpath)
    return mpath


def _read_user_manifest() -> dict:
    mpath = user_index_dir() / "manifest.json"
    if mpath.is_file():
        try:
            return json.loads(mpath.read_text(encoding="utf-8")) or {}
        except Exception:
            return {}
    return {}


def _raw_model(model):
    """Defensive unwrap: NEVER embed passages through the server's _QueryEncoder
    (it applies query_prefix + normalize; passages must not be prefixed). The
    wrapper exposes the wrapped sentence-transformer as `_model`."""
    return getattr(model, "_model", model)


def _load_embedder(regime: dict):
    from sentence_transformers import SentenceTransformer  # lazy
    return SentenceTransformer(regime["model_id"])


def _regime_differs(manifest: dict, regime: dict) -> bool:
    """True if the store manifest's recorded regime differs from `regime` on any
    of the three fields the boot guard compares (model_id casefolded, normalize,
    query_prefix). Mirrors retrieval_stack's user-store health check EXACTLY so
    ingest refuses on precisely the mismatches the boot guard would refuse."""
    return (str(manifest.get("embedding_model") or "").casefold()
                != str(regime["model_id"]).casefold()
            or bool(manifest.get("normalize")) != bool(regime["normalize"])
            or (manifest.get("query_prefix") or "") != (regime["query_prefix"] or ""))


def _manifest_regime_or_current(manifest: dict) -> dict:
    """Regime for a manifest REWRITE, resolved all-or-nothing (AN1): preserve the
    manifest's regime verbatim when it records ALL THREE fields, else fall back to
    the current KB regime as a UNIT. Never synthesise a mixed regime — a preserved
    model_id paired with a defaulted normalize/query_prefix could spuriously pass
    or fail the boot guard's three-field compare."""
    if (manifest.get("embedding_model")
            and "normalize" in manifest and "query_prefix" in manifest):
        return {"model_id": manifest["embedding_model"],
                "normalize": bool(manifest["normalize"]),
                "query_prefix": manifest.get("query_prefix") or ""}
    return _resolve_user_regime()


def _user_store_vector_count() -> int:
    """Number of vectors in the user collection (0 if the store is absent)."""
    _client, coll = _open_user_collection(create=False)
    if coll is None:
        return 0
    return len(coll.get().get("ids") or [])


def _guard_regime_change(regime: dict, allow_regime_change: bool) -> None:
    """Refuse-hard (A8) if adopting `regime` would CHANGE an existing store's
    recorded regime without authorisation — BEFORE any embed or write, so the
    manifest stays byte-unchanged and no vectors are upserted. Incremental ingest
    must never mix embedding spaces: one re-commit after a regime change would
    otherwise flip the boot guard from REFUSED to ACCEPTED while every
    un-recommitted component keeps stale-regime vectors.

    A regime change is authorised ONLY for an explicit reindex
    (allow_regime_change=True) AND only when the store holds zero vectors — the
    flag is independently VERIFIED against the store, never merely trusted, so a
    regressed caller cannot silently re-open the hole. First ingest (no manifest
    regime) and a same-regime re-commit are no-ops. The default (no-flag) path is
    a pure manifest read — no chromadb. Regime change is exclusively
    reindex_all's job."""
    prev = _read_user_manifest()
    if not prev.get("embedding_model") or not _regime_differs(prev, regime):
        return
    if not allow_regime_change:
        raise UserComponentError(
            "regime_mismatch",
            f"user store was built under embedding regime "
            f"{prev.get('embedding_model')!r} but the current KB regime is "
            f"{regime['model_id']!r}. Incremental ingest cannot mix embedding "
            f"spaces (the un-recommitted components would keep stale-regime "
            f"vectors and every retrieval would be geometrically wrong). Re-embed "
            f"the whole user store: `py -3.11 kb_build/register_user_component.py "
            f"--reindex-all` (or call kb_build.user_components.reindex_all()).")
    n = _user_store_vector_count()
    if n:
        raise UserComponentError(
            "regime_mismatch",
            f"allow_regime_change set on a NON-EMPTY user store ({n} vectors): a "
            f"regime change must drop every existing vector first. Use "
            f"reindex_all(), which wipes before it re-embeds.")


def ingest_incremental(rows: List[dict], semantic_hashes: Dict[str, str],
                       model=None, *, allow_regime_change: bool = False
                       ) -> Dict[str, int]:
    """Embed + upsert the given block rows into the user store; name-scoped
    delete first (never delete by the NEW rows' ids — that strands stale chunks
    when a re-registered comp's chunk count shrinks); manifest updated with the
    regime + merged semantic_hash map. Caller holds the commit lock.

    Refuses (A8) BEFORE any write if adopting the current regime would change an
    existing store's regime without authorisation — regime change is exclusively
    reindex_all's job (it passes allow_regime_change=True after wiping the store).

    Returns {name: chunk_count}."""
    regime = _resolve_user_regime()
    _guard_regime_change(regime, allow_regime_change)  # refuse-hard BEFORE any write
    by_name: Dict[str, List[dict]] = {}
    for r in rows:
        by_name.setdefault(r["meta"]["name"], []).append(r)

    _client, coll = _open_user_collection(create=True)
    emb_model = _raw_model(model) if model is not None else _load_embedder(regime)

    texts = [r["text"] for r in rows]
    embs = emb_model.encode(texts, convert_to_numpy=True, show_progress_bar=False,
                            batch_size=256,
                            normalize_embeddings=bool(regime["normalize"]))
    emb_by_id = {r["id"]: e for r, e in zip(rows, embs)}

    for name, nrows in by_name.items():
        coll.delete(where={"name": name})
        coll.upsert(
            ids=[r["id"] for r in nrows],
            embeddings=[emb_by_id[r["id"]].tolist() for r in nrows],
            documents=[r["text"] for r in nrows],
            metadatas=[{**coerce_meta(r["meta"]), "orig_id": r["id"]} for r in nrows],
        )

    merged = dict((_read_user_manifest().get("semantic_hash") or {}))
    merged.update(semantic_hashes)
    _write_user_manifest(merged, regime)
    return {name: len(nrows) for name, nrows in by_name.items()}


def remove_component(name: str, registry_path=None) -> dict:
    """Full lifecycle removal: registry entry + the comp's chunks + its
    semantic_hash manifest entry, all under the commit lock. Empty-store branch
    is DEGRADE-IN-PLACE (rows deleted, semantic_hash map empty) — the directory
    is NEVER deleted while handles may be open (Windows WinError 32)."""
    with commit_lock(registry_path=registry_path):
        spec = load_registry(registry_path)
        existed = name in spec["components"]
        if existed:
            del spec["components"][name]
            _write_registry(spec, registry_path)

        chunks_deleted = False
        _client, coll = _open_user_collection(create=False)
        if coll is not None:
            coll.delete(where={"name": name})
            chunks_deleted = True
            manifest = _read_user_manifest()
            hashes = dict(manifest.get("semantic_hash") or {})
            hashes.pop(name, None)
            # AN1: preserve the stored regime all-or-nothing — never pair the
            # current model_id with defaulted normalize/query_prefix (a mix).
            regime = _manifest_regime_or_current(manifest)
            _write_user_manifest(hashes, regime)
    return {"name": name, "removed_from_registry": existed,
            "chunks_deleted": chunks_deleted}


def reindex_all(model=None, registry_path=None) -> dict:
    """Recovery path (regime change, manifest corruption, bulk summary edits):
    drop every row in the user collection and re-embed the whole registry."""
    with commit_lock(registry_path=registry_path):
        spec = load_registry(registry_path)
        comps = spec.get("components") or {}
        _client, coll = _open_user_collection(create=True)
        existing = coll.get().get("ids") or []
        if existing:
            coll.delete(ids=existing)
        shipped = shipped_component_names()
        rows: List[dict] = []
        hashes: Dict[str, str] = {}
        for name, entry in comps.items():
            rows.extend(component_block_rows(name, entry,
                                             shadows_shipped=name in shipped))
            hashes[name] = semantic_hash_of_entry(entry)
        counts: Dict[str, int] = {}
        if rows:
            # the store was just wiped above — this is the ONE authorised path
            # allowed to adopt a changed regime (verified empty by the guard).
            counts = ingest_incremental(rows, hashes, model=model,
                                        allow_regime_change=True)
        else:
            _write_user_manifest({}, _resolve_user_regime())
    return {"components": len(comps), "chunks": sum(counts.values())}


# ---------------------------------------------------------------------------
# High-level prepare / commit (shared by the MCP tool and the CLI)
# ---------------------------------------------------------------------------
_CONTAINMENT_RE = re.compile(r"[\\/]|\.\.")


def _containment_check(kind: str, value: str) -> None:
    if _CONTAINMENT_RE.search(value or "") or not (value or "").strip():
        raise UserComponentError(
            "containment",
            f"{kind} '{value}' must be a bare name (no path separators or '..')")


def _file_component_name(tox) -> str:
    """A6: the name a spec without 'name' gets — the file name minus only its
    trailing '.tox' / '.tox.dir' (particle.v2.tox -> 'particle.v2'; the CLI's
    Path.stem rule). The old cut at the FIRST dot gave particle.v2.tox and
    particle.v3.tox the same name, so the second replaced the first."""
    n = Path(str(tox)).name
    for suf in (".tox.dir", ".tox", ".dir"):
        if n.lower().endswith(suf) and len(n) > len(suf):
            return n[:-len(suf)]
    return n


def _load_location(source: Optional[str], tox_path) -> str:
    """Where a registry entry loads its .tox from, comparable across entries:
    a palette-relative path is resolved against the palette root, an absolute
    project path is resolved, and case/separators are normalized."""
    p = str(tox_path or "").replace("\\", "/")
    try:
        if source == "user":
            p = str((user_palette_dir() / p).resolve())
        elif (source or "project") == "project" and (
                Path(p).is_absolute() or (len(p) > 1 and p[1] == ":")):
            p = str(Path(p).resolve())
    except (OSError, ValueError):
        pass
    return os.path.normcase(p.replace("\\", "/"))


def _same_component_file(entry, source: Optional[str], tox_path) -> bool:
    """True when a registered entry loads from the same file as (source, tox_path)."""
    if not isinstance(entry, dict):
        return False
    return (_load_location(entry.get("source") or "derivative", entry.get("tox_path"))
            == _load_location(source, tox_path))


def _spec_names(specs: List[dict], registered: dict, save_to_palette: bool = False
                ) -> List[Tuple[Optional[str], Optional[str]]]:
    """(name, note) per spec. A given 'name' is used as is. Otherwise the name
    comes from the file name (_file_component_name) — except that a file
    registered before this rule under its first-dot name (a project
    registration of the SAME file) keeps that name, so re-registering it stays
    an update. The note tells the caller which name was used and why."""
    out: List[Tuple[Optional[str], Optional[str]]] = []
    for spec in specs:
        tox = spec.get("tox_path")
        if spec.get("name") or not tox:
            out.append((spec.get("name") or None, None))
            continue
        name = _file_component_name(tox)
        legacy = Path(str(tox)).name.split(".")[0]
        note = (f"named '{name}' after its file (no 'name' given); build it with "
                f"{{\"palette\": \"{name}\"}}")
        if legacy and legacy != name and legacy in registered:
            try:
                here = spec.get("registry_tox_path") or str(Path(tox).resolve())
            except OSError:
                here = str(tox)
            if not save_to_palette and _same_component_file(
                    registered[legacy], spec.get("source") or "project", here):
                name = legacy
                note = (f"kept the name '{legacy}' this file is already registered "
                        f"under; build it with {{\"palette\": \"{legacy}\"}}")
            else:
                note += (f". The registered component '{legacy}' (names used to "
                         f"stop at the first dot) is another file and is unchanged")
        out.append((name, note))
    return out


def prepare_specs(specs: List[dict]) -> List[dict]:
    """prepare=true: parse only. Returns per-spec skeleton summaries for the
    session assistant to author summary / use_cases / per-parameter descriptions."""
    shipped = shipped_component_names()
    try:
        registered = load_registry()["components"]
    except UserComponentError:
        registered = {}
    out = []
    for spec, (name, name_note) in zip(specs, _spec_names(specs, registered)):
        tox = spec.get("tox_path")
        item: dict = {"name": name, "tox_path": tox}
        if name and tox and name in registered:
            try:
                here = spec.get("registry_tox_path") or str(Path(tox).resolve())
            except OSError:
                here = str(tox)
            if not (_same_component_file(registered[name],
                                         spec.get("source") or "project", here)
                    or _same_component_file(registered[name], "project",
                                            str(Path(tox).resolve()))):
                name_note = (f"'{name}' is already registered from another file "
                             f"({registered[name].get('tox_path')}); the commit will "
                             f"refuse this spec unless you give it its own 'name' "
                             f"or pass overwrite=true to replace that component")
        if name_note:
            item["name_note"] = name_note
        try:
            if not tox:
                raise UserComponentError("bad_spec", "spec is missing 'tox_path'")
            sk = parse_component(Path(tox))
            man = sk["manifest"]
            item.update({
                "ok": True,
                "wrapper": bool(man.get("wrapper")),
                "subcompname": sk.get("subcompname"),
                "inner_type": sk.get("inner_type"),
                "operator_count": man.get("operator_count"),
                "inputs": [d["name"] for d in man.get("inputs", [])],
                "outputs": [d["name"] for d in man.get("outputs", [])],
                "contained_operators": sk.get("contained_operators") or [],
                "custom_parameters": sk.get("custom_parameters") or [],
                "parse_warnings": sk.get("parse_warnings") or [],
                "shadows_shipped": name in shipped,
            })
        except Exception as e:              # AM6: never sink the other specs
            item.update({"ok": False, "error": _spec_error(e)})
        out.append(item)
    return out


def _spec_error(e: BaseException) -> dict:
    """Per-spec error record (AM6). Engine errors keep their kind; anything else
    is still reported on ITS spec, named, instead of escaping and sinking the
    whole batch into one opaque failure."""
    kind = getattr(e, "kind", None)
    if not kind:
        kind = "os_error" if isinstance(e, OSError) else "unexpected_error"
        return {"kind": kind, "message": f"{type(e).__name__}: {e}"}
    return {"kind": kind, "message": str(e)}


def _name_collisions(names: List[Optional[str]], registered) -> Dict[int, str]:
    """A6: chunk ids are `user:block:<slug(name)>:...`, so two names with the
    same slug ('Pulse Glow' / 'pulse_glow', 'Glow' / 'glow') would share one id
    namespace and the second commit would overwrite the first's search chunks.
    Returns {spec index: reason} for every spec whose name slug-collides with a
    DIFFERENT registered name, or with any other spec in this batch (including
    the same name twice — e.g. particle.v2.tox and particle.v3.tox both derive
    'particle'; which one was meant is not knowable, so neither is committed)."""
    by_slug: Dict[str, List[int]] = {}
    for i, n in enumerate(names):
        if n:
            by_slug.setdefault(slug(n), []).append(i)
    reg_by_slug: Dict[str, List[str]] = {}
    for rn in registered:
        reg_by_slug.setdefault(slug(rn), []).append(rn)
    out: Dict[int, str] = {}
    for s_, idxs in by_slug.items():
        if len(idxs) > 1:
            others = ", ".join(repr(names[j]) for j in idxs)
            for i in idxs:
                out[i] = (f"specs {others} in this call resolve to the same "
                          f"component name / search-chunk ids ('{s_}'); give each "
                          f"a distinct 'name' (names that differ only in case or "
                          f"punctuation count as the same)")
        for i in idxs:
            if i in out:
                continue
            clash = [rn for rn in reg_by_slug.get(s_, []) if rn != names[i]]
            if clash:
                out[i] = (f"'{names[i]}' and the registered component "
                          f"{clash[0]!r} resolve to the same search-chunk ids "
                          f"('{s_}'); committing it would overwrite that "
                          f"component's search entries. Choose another name, or "
                          f"remove {clash[0]!r} first (remove_component)")
    return out


def _atomic_copy(src: Path, target: Path) -> None:
    """AN2: copy into a temporary file beside the target, then os.replace — a
    kill or a full disk mid-copy leaves the previous file whole (at worst a
    stray hidden '.tmp' next to it), never a truncated .tox."""
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _palette_relative(path: Path) -> Optional[str]:
    """AM8: the path of `path` relative to TouchDesigner's palette folder, when
    the file lies inside it — then the registry can store the portable
    app.userPaletteFolder-relative form instead of an absolute machine path."""
    try:
        root = user_palette_dir().resolve()
        return path.resolve().relative_to(root).as_posix()
    except (OSError, ValueError):
        return None


def _failed_answer_notes(results: List[dict]) -> List[dict]:
    """A7: a failed result must not claim a change. The shadow note promised
    that builds 'now resolve to your component' — false once nothing was
    registered; say what is true instead."""
    for res in results:
        if res.get("ok"):
            continue
        if res.pop("shadow_note", None) is not None:
            res["shadow_note"] = (f"nothing was registered, so builds of "
                                  f"{{palette: '{res.get('name')}'}} resolve as "
                                  f"before")
        res.pop("tox_path_note", None)
        res.pop("palette_target", None)
    return results


class _CommitFailed(Exception):
    """One component's commit failed after its transaction began."""

    def __init__(self, cause: BaseException, rollback_errors: List[str]):
        super().__init__(str(cause))
        self.cause = cause
        self.rollback_errors = rollback_errors


def _commit_one(coll, emb_model, regime: dict, name: str, entry: dict,
                rows: List[dict], palette_copy: Optional[Tuple[Path, Path]]
                ) -> bool:
    """Commit ONE component as a unit (A7): embed → claim-check the chunk ids →
    palette copy → store write → manifest → registry, the registry LAST. Any
    failure after the first write restores the previous chunks (re-upserted
    from their saved embeddings — no re-embed), the previous manifest bytes and
    the palette file, then raises _CommitFailed; nothing names the component in
    the registry unless all of it landed. Caller holds the commit lock.
    Returns True when an existing registry entry was replaced."""
    ids = [r["id"] for r in rows]
    # 1. embed first — the commonest failure (model not cached offline) then
    #    happens before anything is written.
    try:
        embs = emb_model.encode([r["text"] for r in rows], convert_to_numpy=True,
                                show_progress_bar=False, batch_size=256,
                                normalize_embeddings=bool(regime["normalize"]))
        vecs = [[float(v) for v in e] for e in embs]
    except Exception as e:
        raise _CommitFailed(e, [])

    # 2. A6 last line of defence: an id already held by ANOTHER name (a store
    #    written before the collision check, or an orphan the registry no longer
    #    lists) is never overwritten.
    held = coll.get(ids=ids, include=["metadatas"])
    for hid, meta in zip(held.get("ids") or [], held.get("metadatas") or []):
        other = (meta or {}).get("name")
        if other != name:
            raise UserComponentError(
                "name_collision",
                f"search-chunk id {hid!r} already belongs to component {other!r}; "
                f"committing '{name}' would overwrite it. Choose another name, or "
                f"remove {other!r} first (remove_component / "
                f"register_user_component.py --remove)")

    # 3. snapshot what a rollback must restore
    snap = coll.get(where={"name": name},
                    include=["embeddings", "documents", "metadatas"])
    mpath = user_index_dir() / "manifest.json"
    manifest_before = mpath.read_bytes() if mpath.is_file() else None
    backup_dir: Optional[str] = None
    copied = False
    try:
        try:
            if palette_copy is not None:
                src, target = palette_copy
                if target.exists():
                    backup_dir = tempfile.mkdtemp(prefix="td_reg_backup_")
                    shutil.copy2(target, Path(backup_dir) / target.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                copied = True
                _atomic_copy(src, target)                     # AN2
            coll.delete(where={"name": name})
            coll.upsert(
                ids=ids, embeddings=vecs, documents=[r["text"] for r in rows],
                metadatas=[{**coerce_meta(r["meta"]), "orig_id": r["id"]}
                           for r in rows])
            hashes = dict(_read_user_manifest().get("semantic_hash") or {})
            hashes[name] = semantic_hash_of_entry(entry)
            _write_user_manifest(hashes, regime)
            return upsert_registry_entry(name, entry)      # LAST
        except Exception as e:
            errs: List[str] = []
            try:
                coll.delete(ids=ids)
                coll.delete(where={"name": name})
                if snap.get("ids"):
                    coll.upsert(
                        ids=list(snap["ids"]),
                        embeddings=[[float(v) for v in x]
                                    for x in snap["embeddings"]],
                        documents=list(snap["documents"]),
                        metadatas=list(snap["metadatas"]))
            except Exception as re_:
                errs.append(f"search chunks not restored ({type(re_).__name__}: {re_})")
            try:
                if manifest_before is None:
                    mpath.unlink(missing_ok=True)
                else:
                    tmp = mpath.with_name(mpath.name + ".tmp")
                    tmp.write_bytes(manifest_before)
                    os.replace(tmp, mpath)
            except Exception as re_:
                errs.append(f"manifest not restored ({type(re_).__name__}: {re_})")
            if copied:
                src, target = palette_copy
                try:
                    if backup_dir is not None:
                        _atomic_copy(Path(backup_dir) / target.name, target)
                    else:
                        target.unlink(missing_ok=True)
                except Exception as re_:
                    errs.append(f"palette file {target} not restored "
                                f"({type(re_).__name__}: {re_})")
            raise _CommitFailed(e, errs)
    finally:
        if backup_dir is not None:
            shutil.rmtree(backup_dir, ignore_errors=True)


def commit_specs(specs: List[dict], *, save_to_palette: bool = False,
                 folder: str = "TD_Builder", overwrite: bool = False,
                 confirm_shadow: bool = False, model=None) -> List[dict]:
    """Commit: per spec — checks + parse + build_entry (no writes); then, under
    ONE commit lock, each component is committed as its own all-or-nothing unit
    (_commit_one: palette copy, chunks, manifest, registry LAST, rolled back on
    failure). Stateless: each commit re-parses its .tox (the authored summary
    describes whatever is committed; operator_count is echoed so a gross
    prepare/commit mismatch is visible).

    Every per-spec failure is reported on that spec (AM6) — `ok:false` with an
    `error` {kind, message}; an ingest failure is kind `ingest_failed` with
    `rolled_back` (A7). Only batch-wide refusals raise: the lock, an unreadable
    registry, and an embedding-regime change (A8).

    The caller is responsible for the post-commit reload_user_store() and for
    stamping `retrievable` onto the results."""
    shipped = shipped_component_names()
    results: List[dict] = []
    # (result, name, entry, rows, palette_copy)
    staged: List[Tuple[dict, str, dict, List[dict], Optional[Tuple[Path, Path]]]] = []

    registered = load_registry()["components"]
    named = _spec_names(specs, registered, save_to_palette)
    names = [n for n, _note in named]
    collisions = _name_collisions(names, set(registered))

    for idx, spec in enumerate(specs):
        tox = spec.get("tox_path")
        name = names[idx]
        res: dict = {"name": name, "ok": False}
        if named[idx][1]:
            res["name_note"] = named[idx][1]
        results.append(res)
        try:
            if not tox:
                raise UserComponentError("bad_spec", "spec is missing 'tox_path'")
            if idx in collisions:
                raise UserComponentError("name_collision", collisions[idx])
            src_file = Path(tox)
            shadows = name in shipped
            res["shadows_shipped"] = shadows
            if shadows:
                res["shadow_note"] = (f"builds of {{palette: '{name}'}} now resolve "
                                      f"to your component, not Derivative's")

            source = spec.get("source") or "project"
            emitted = spec.get("registry_tox_path")
            palette_copy = None
            if save_to_palette:
                if shadows and not confirm_shadow:
                    raise UserComponentError(
                        "shadow_unconfirmed",
                        f"'{name}' shadows a shipped Derivative palette component; "
                        f"palette-saved adds require confirm_shadow=true to proceed")
                _containment_check("name", name)
                _containment_check("folder", folder)
                pal_dir, pal_note = user_palette_dir_info()
                pal_root = pal_dir.resolve()
                if pal_note:
                    res["palette_note"] = pal_note     # AM7: a guessed root
                target = (pal_root / folder / f"{name}.tox").resolve()
                if pal_root not in target.parents:
                    raise UserComponentError(
                        "containment", f"palette target {target} escapes {pal_root}")
                if target.exists() and not overwrite:
                    raise UserComponentError(
                        "palette_collision",
                        f"{target} already exists; pass overwrite=true to replace "
                        f"it (every overwrite is reported as 'replaced')")
                if not src_file.exists():
                    raise UserComponentError("bad_spec", f"not found: {src_file}")
                if target.exists():
                    res["replaced"] = str(target)
                palette_copy = (src_file, target)   # copied inside the commit unit
                source = "user"
                emitted = f"{folder}/{name}.tox"
                res["palette_target"] = str(target)  # AM8: where the file goes
            elif emitted is None:
                # AM8: a file already inside the palette folder gets TD's own
                # portable form (app.userPaletteFolder-relative, like a
                # palette save); anywhere else only an absolute path can name
                # it, and the answer says what that means for a built .toe.
                rel = None if spec.get("source") else _palette_relative(src_file)
                if rel is not None:
                    source, emitted = "user", rel
                    res["tox_path_note"] = (
                        f"the file is inside TouchDesigner's palette folder, so it "
                        f"is registered palette-relative ('{rel}'); a built .toe "
                        f"finds it wherever that palette folder is")
                else:
                    emitted = str(src_file.resolve())
                    res["tox_path_note"] = (
                        "registered by its absolute path on this machine: a .toe "
                        "built with it loads the component only where that file "
                        "exists. save_to_palette=true copies it into the palette "
                        "folder and registers a portable palette-relative path")
            # G6 fail-fast (mirrors the old CLI): reject a bad source/tox_path
            # combination BEFORE the expensive toeexpand parse.
            relative_path_guard(source, emitted)
            # A6: a name already registered from ANOTHER file is never replaced
            # silently; the same file again is an update (replaced_registry_entry).
            prev = registered.get(name)
            if prev is not None and not (
                    _same_component_file(prev, source, emitted)
                    or _same_component_file(prev, "project", str(src_file.resolve()))):
                if not overwrite:
                    raise UserComponentError(
                        "name_taken",
                        f"'{name}' is already registered from another file "
                        f"({prev.get('tox_path') if isinstance(prev, dict) else prev}); "
                        f"nothing was changed. Give this spec its own 'name', or pass "
                        f"overwrite=true to replace the registered component")
                res["replaced_component_file"] = (prev.get("tox_path")
                                                  if isinstance(prev, dict) else None)

            skeleton = parse_component(src_file)
            entry, warnings = build_entry(
                skeleton, source=source, tox_path=emitted,
                category=spec.get("category") or (folder if save_to_palette else "User"),
                summary=spec.get("summary") or "",
                use_cases=spec.get("use_cases"),
                parameter_descriptions=spec.get("parameter_descriptions"))
            rows = component_block_rows(name, entry, shadows_shipped=shadows)
            staged.append((res, name, entry, rows, palette_copy))
            res.update({
                "operator_count": entry.get("operator_count"),
                "entry_summary": entry["summary"],
                "chunk_count": len(rows),
                "warnings": warnings,
            })
        except Exception as e:              # AM6: never sink the other specs
            res.pop("replaced", None)
            res.pop("replaced_component_file", None)
            res["error"] = _spec_error(e)

    if not staged:
        return _failed_answer_notes(results)

    with commit_lock():
        # A8: refuse a regime-changing commit up front — before any write.
        regime = _resolve_user_regime()
        _guard_regime_change(regime, allow_regime_change=False)
        load_registry()      # unreadable registry: refuse the batch before writes
        _client, coll = _open_user_collection(create=True)
        emb_model = None
        load_error: Optional[BaseException] = None
        try:
            emb_model = (_raw_model(model) if model is not None
                         else _load_embedder(regime))
        except Exception as e:              # e.g. model not cached, offline
            load_error = e

        for res, name, entry, rows, palette_copy in staged:
            try:
                if load_error is not None:
                    raise _CommitFailed(load_error, [])
                replaced = _commit_one(coll, emb_model, regime, name, entry,
                                       rows, palette_copy)
                res["ok"] = True
                res["replaced_registry_entry"] = replaced
            except _CommitFailed as cf:
                res.pop("replaced", None)
                res.pop("replaced_component_file", None)
                err = _spec_error(cf.cause)
                res["error"] = {
                    "kind": "ingest_failed",
                    "message": (f"{err['message']} — not registered; any earlier "
                                f"registration of '{name}' is unchanged"
                                + ("" if not cf.rollback_errors else
                                   "; ROLLBACK INCOMPLETE: "
                                   + "; ".join(cf.rollback_errors)
                                   + " — run register_user_component.py "
                                     "--reindex-all")),
                    "rolled_back": not cf.rollback_errors,
                }
            except Exception as e:          # claim-check refusal etc.
                res.pop("replaced", None)
                res.pop("replaced_component_file", None)
                res["error"] = _spec_error(e)
    return _failed_answer_notes(results)
