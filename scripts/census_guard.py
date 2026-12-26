#!/usr/bin/env python3
"""Mechanical census drift guard (W3 Census Lock, board GT7).

The ground-truth drift of July 2026 -- KB 663, eval ground truth 685, live
TouchDesigner 647 -- was found BY HAND, in an audit. Nothing was red. This module makes the
next drift fail a gate instead.

Six checks, five against the committed census snapshot and one on the KB alone:

  (a) snapshot identity + self-consistency -- schema, build id, families seen,
      by_family agrees with the lists it summarises, inheritance chains well formed
  (b) per-family creatable counts pinned to the owner ruling
  (c) census - KB is bounded by a named allowlist of known holes, AND the inverse
      (KB - census) equals the named fossil list. Both directions: a fossil
      quietly disappearing is drift too.
  (d) every eval-ground-truth td_create exists in the census (post-GT1 this is
      0 violations by construction -- the generator sources the same registry --
      so any violation means someone hand-edited the ground truth)
  (e) count-truth: the three numbers docs may quote agree with the artifacts.
      The docs-scanning half lives in scripts/docs_lint.py, which runs in a lane
      with no KB; the KB-side half runs in tests/unit/test_census_guard.py.
  (f) the KB's menu lists, per family. The menu check in td_validate can only be
      as good as these lists, and a family whose lists went missing would look
      exactly like a family with nothing to report.

THE THREE NUMBERS, which must never be conflated (owner ruling):
    655 = operators in TouchDesigner   (this census, build 2025.33550)
    655 = KB coverage                  (674 entries minus 19 fossils)
    674 = KB entries                   -- and ONLY where it literally means that
Coverage and census are equal since KB 0.3.0, so KNOWN_HOLES is empty. They part
again when a new TouchDesigner brings operators the KB has no entry for.

Checkers are pure functions returning a list of finding strings, so the negative
tests can doctor a snapshot in memory and assert the exact finding. `--self-test`
runs those same mutations and prints a transcript, which is how the red-green
demonstration is reproduced without ever committing a doctored file.

Stdlib-only. Exit 0 = clean, 1 = at least one finding, 2 = self-error.

Usage:
    python scripts/census_guard.py
    python scripts/census_guard.py --self-test
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[1]
CENSUS_PATH = REPO / "eval" / "ground_truth" / "td_census.json"
GT_PATH = REPO / "eval" / "ground_truth" / "operator_types.json"
KB_OPERATORS_PATH = REPO / "KB" / "operators.json"

EXPECTED_SCHEMA = "td_census/1"
EXPECTED_BUILD = "099.2025.33550"
EXPECTED_KB_ENTRIES = 674
EXPECTED_KB_COVERAGE = 655

# Owner ruling, live-verified 2026-07-17 and re-verified 2026-07-18 at 32820;
# re-captured at 2025.33070 on 2026-12-16 (+glTF In/Out COMP, +Script POP) and at
# 2025.33550 on 2026-12-18 (+Color Mix, Delaunay, Time Filter POP, +Nuitrack CHOP,
# +Nuitrack TOP).
FAMILY_PINS: dict[str, int] = {
    "CHOP": 166, "TOP": 147, "SOP": 112, "DAT": 71,
    "COMP": 42, "MAT": 13, "POP": 104,
}
EXPECTED_TOTAL = sum(FAMILY_PINS.values())  # 655

# Real operators the KB has no entry for at all. Empty since KB 0.3.0. When a new
# TouchDesigner brings operators, they stand here until the change that publishes the
# KB with them: once the KB has them, the anti-rot check below fails until they leave.
KNOWN_HOLES: frozenset[str] = frozenset()

# KB entries that are not creatable in the pinned build -- deprecated classes and
# pre-rename fossils. Keyed (family, name) because that is how the KB identifies
# them; they have no OPType, which is the point. Kept on purpose, each marked
# deprecated or pointing to its successor, so a search for the old name explains
# itself (owner ruling, 2026-12-16).
KNOWN_FOSSILS: frozenset[tuple[str, str]] = frozenset({
    ("CHOP", "Band EQ CHOP"), ("CHOP", "EtherDream CHOP"), ("CHOP", "FreeD CHOP"),
    ("CHOP", "Helios DAC CHOP"), ("CHOP", "Parametric EQ CHOP"),
    ("CHOP", "RealSense CHOP"), ("CHOP", "Scan CHOP"), ("CHOP", "Stype CHOP"),
    ("DAT", "Indices DAT"), ("DAT", "UDT In DAT"),
    ("DAT", "UDT Out DAT"), ("DAT", "Web DAT"), ("POP", "Force POP"),
    ("POP", "GLSL Create POP"), ("SOP", "Font SOP"),
    ("TOP", "CUDA TOP"), ("TOP", "Layer TOP"), ("TOP", "SVG TOP"),
    ("TOP", "Simple Render TOP"),
})

# Check (f). How it counts, over every entry of every operator's `parameters`:
#   menus         type is "menu"
#   without list  a menu whose menuNames is missing or empty
#   words         all menuNames of those menus together, so a list that shrinks shows
#   unknown type  type is null, missing or "unknown": the KB cannot say if it is a menu
#   text + list   not a menu, but has menuNames: a text field that offers words
# The change that publishes a KB rebuild updates these numbers and the list below,
# as it does EXPECTED_KB_ENTRIES: the guard prints every number that moved. Look at a
# drop before you accept it.
MENU_PINS: dict[str, dict[str, int]] = {
    "CHOP": {"menus": 851, "without list": 1, "words": 3197, "unknown type": 141, "text + list": 9},
    "TOP": {"menus": 1704, "without list": 152, "words": 10976, "unknown type": 478, "text + list": 0},
    "SOP": {"menus": 272, "without list": 1, "words": 1067, "unknown type": 207, "text + list": 0},
    "DAT": {"menus": 337, "without list": 0, "words": 2619, "unknown type": 54, "text + list": 0},
    "COMP": {"menus": 883, "without list": 1, "words": 3914, "unknown type": 445, "text + list": 0},
    "MAT": {"menus": 421, "without list": 0, "words": 2346, "unknown type": 37, "text + list": 0},
    "POP": {"menus": 723, "without list": 3, "words": 3853, "unknown type": 272, "text + list": 12},
}

# Menus whose default, as the KB has it, is not a word on the KB's own list. Keyed
# (family, operator, parameter). Whoever refuses words that are not on a list has to
# let these defaults through. A repaired one must leave this list.
KNOWN_DEFAULTS_OFF_LIST: frozenset[tuple[str, str, str]] = frozenset({
    ("COMP", "Actor COMP", "instancerottoorder"),
    ("COMP", "Annotate COMP", "Opvieweroversize"),
    ("COMP", "Geo Text COMP", "instancerottoorder"),
    ("COMP", "Geometry COMP", "instancerottoorder"),
    ("COMP", "Nvidia Flow Emitter COMP", "instancerottoorder"),
    ("COMP", "glTF In COMP", "instancerottoorder"),
    ("COMP", "glTF Out COMP", "instancerottoorder"),
    ("MAT", "GLSL MAT", "glslversion"), ("TOP", "GLSL Multi TOP", "glslversion"),
    ("TOP", "GLSL TOP", "glslversion"), ("TOP", "Movie File Out TOP", "videocodec"),
    ("TOP", "Remap TOP", "interp"), ("TOP", "Text TOP", "antialias"),
    ("SOP", "OpenVR SOP", "model"), ("TOP", "Point File In TOP", "red"),
    ("TOP", "Point File In TOP", "green"), ("TOP", "Point File In TOP", "blue"),
    ("TOP", "SICK TOP", "red"), ("TOP", "SICK TOP", "green"), ("TOP", "SICK TOP", "blue"),
})


def _norm(s: str | None) -> str:
    """Lowercase ASCII alphanumerics -- the operator-name join key.

    A local copy on purpose (this must stay stdlib-only and import-free so it can
    run in the docs lane, which installs nothing), but it MUST stay
    byte-compatible with the other copies -- eval/predicates.py, kb_build/common.py
    and kb_build/gen_operator_types.py all key the SAME name->OPType join, and a
    join that disagrees with itself resolves differently in different tools.

    Specifically `[^a-z0-9]`, not `str.isalnum()`: isalnum() is Unicode-aware and
    would KEEP characters the other three strip, so a name carrying any non-ASCII
    alphanumeric would normalise two ways. tests/unit/test_census_snapshot.py pins
    the agreement.
    """
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


# ---------------------------------------------------------------------------
# (a) snapshot identity + self-consistency
# ---------------------------------------------------------------------------
def check_snapshot(census: dict, expected_build: str = EXPECTED_BUILD) -> list[str]:
    out: list[str] = []
    if census.get("_schema") != EXPECTED_SCHEMA:
        out.append(f"snapshot: _schema is {census.get('_schema')!r}, "
                   f"expected {EXPECTED_SCHEMA!r}")
    if census.get("td_build") != expected_build:
        out.append(f"snapshot: td_build mismatch -- is {census.get('td_build')!r}, "
                   f"expected {expected_build!r}")

    seen = census.get("families_seen") or []
    if sorted(seen) != sorted(FAMILY_PINS):
        out.append(f"snapshot: families_seen is {sorted(seen)}, expected "
                   f"{sorted(FAMILY_PINS)} -- a NEW FAMILY is a real event "
                   f"(POP itself was added once); re-capture and re-pin deliberately")

    ops = census.get("operators") or {}
    for fam, names in sorted(ops.items()):
        claimed = (census.get("by_family") or {}).get(fam)
        if claimed != len(names):
            out.append(f"snapshot: {fam}: list has {len(names)}, "
                       f"by_family says {claimed}")
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            out.append(f"snapshot: {fam}: duplicate entries {dupes[:5]}")
        wrong = [n for n in names if not n.endswith(fam)]
        if wrong:
            out.append(f"snapshot: {fam}: {len(wrong)} name(s) not ending in "
                       f"{fam!r}: {wrong[:5]}")

    total = sum(len(v) for v in ops.values())
    if census.get("total_operators") != total:
        out.append(f"snapshot: total_operators says "
                   f"{census.get('total_operators')}, lists hold {total}")

    # Inheritance chains: every operator resolves to its own family base and
    # terminates at OP. Catches a malformed capture, and pins the data W7c and
    # W4 inherit for the class layer / response dedup.
    inh = census.get("inherits") or {}
    for fam, names in sorted(ops.items()):
        for n in names:
            chain = inh.get(n)
            if chain is None:
                out.append(f"snapshot: {n}: no inheritance chain recorded")
            elif not chain or chain[-1] != "OP":
                out.append(f"snapshot: {n}: chain does not terminate at OP: {chain}")
            elif fam not in chain:
                out.append(f"snapshot: {n}: chain lacks its family base {fam}: {chain}")
    return out


# ---------------------------------------------------------------------------
# (b) per-family pins
# ---------------------------------------------------------------------------
def check_family_pins(census: dict, pins: dict[str, int] | None = None) -> list[str]:
    pins = pins or FAMILY_PINS
    out: list[str] = []
    by_fam = census.get("by_family") or {}
    for fam, expected in sorted(pins.items()):
        actual = by_fam.get(fam)
        if actual != expected:
            out.append(f"family pin: {fam} pinned at {expected}, snapshot has {actual}")
    total = census.get("total_operators")
    if total != sum(pins.values()):
        out.append(f"family pin: total_operators {total} != sum of pins "
                   f"{sum(pins.values())}")
    return out


# ---------------------------------------------------------------------------
# (c) census <-> KB reconciliation
# ---------------------------------------------------------------------------
def resolve_kb_to_census(kb_operators: list[dict], gt: dict) -> tuple[set[str], list[tuple[str, str]]]:
    """Map KB entries into census OPType space via the ground truth's name index.

    Returns (resolved OPTypes, unresolved (family, name) pairs). Unresolved means
    the KB names something the census does not contain -- i.e. a fossil.
    """
    name_idx: dict[tuple[str, str], str] = {}
    for fam, entries in (gt.get("operators") or {}).items():
        for e in entries:
            if e.get("name") and e.get("td_create"):
                name_idx[(fam, _norm(e["name"]))] = e["td_create"]
    resolved: set[str] = set()
    unresolved: list[tuple[str, str]] = []
    for o in kb_operators:
        key = (o.get("family"), _norm(o.get("name")))
        tdc = name_idx.get(key)
        if tdc:
            resolved.add(tdc)
        else:
            unresolved.append((o.get("family"), o.get("name")))
    return resolved, unresolved


def check_kb_reconciliation(census: dict, kb_operators: list[dict], gt: dict,
                            known_holes: frozenset = KNOWN_HOLES,
                            known_fossils: frozenset = KNOWN_FOSSILS) -> list[str]:
    out: list[str] = []
    census_types = {t for names in (census.get("operators") or {}).values() for t in names}
    resolved, unresolved = resolve_kb_to_census(kb_operators, gt)

    holes = census_types - resolved
    for h in sorted(holes - known_holes):
        out.append(f"reconciliation: {h} is in the census but has no KB entry and "
                   f"is not an allowlisted hole -- the KB gap grew")
    # Anti-rot: an allowlisted hole that is no longer a hole must leave the list,
    # or the allowlist silently accumulates dead entries and loses its teeth.
    for h in sorted(known_holes - holes):
        out.append(f"reconciliation: {h} is allowlisted as a KB hole but is no "
                   f"longer one -- remove it from KNOWN_HOLES")

    fossils = set(unresolved)
    for f in sorted(fossils - known_fossils):
        out.append(f"reconciliation: KB entry {f} does not exist in the census and "
                   f"is not an allowlisted fossil -- either a new fossil or a bad name")
    for f in sorted(known_fossils - fossils):
        out.append(f"reconciliation: {f} is allowlisted as a fossil but now resolves "
                   f"to the census -- remove it from KNOWN_FOSSILS")
    return out


# ---------------------------------------------------------------------------
# (d) eval ground truth is a subset of the census
# ---------------------------------------------------------------------------
def check_gt_subset(census: dict, gt: dict) -> list[str]:
    """Every ground-truth td_create must exist in the census.

    Post-GT1 this is 0 by construction (the generator sources the census), so a
    violation means the ground truth was hand-edited or regenerated from
    something else -- exactly the failure this wave removed.
    """
    out: list[str] = []
    census_types = {t for names in (census.get("operators") or {}).values() for t in names}
    census_by_fam = {fam: set(names) for fam, names in (census.get("operators") or {}).items()}
    for fam, entries in sorted((gt.get("operators") or {}).items()):
        for e in entries:
            tdc = e.get("td_create")
            if tdc not in census_types:
                out.append(f"gt-subset: {fam} {e.get('name')!r} -> {tdc!r} is not in "
                           f"the census (phantom operator?)")
            elif tdc not in census_by_fam.get(fam, set()):
                out.append(f"gt-subset: {fam} {e.get('name')!r} -> {tdc!r} exists but "
                           f"in a different family")
    return out


# ---------------------------------------------------------------------------
# (e) count truth (artifact side; the docs side lives in docs_lint.py)
# ---------------------------------------------------------------------------
def check_counts(census: dict, kb_operators: list[dict], gt: dict) -> list[str]:
    out: list[str] = []
    if census.get("total_operators") != EXPECTED_TOTAL:
        out.append(f"counts: census total {census.get('total_operators')} != "
                   f"{EXPECTED_TOTAL} (the 'operators in TD' number)")
    if len(kb_operators) != EXPECTED_KB_ENTRIES:
        out.append(f"counts: KB has {len(kb_operators)} entries != "
                   f"{EXPECTED_KB_ENTRIES} (the 'KB entries' number)")
    resolved, _ = resolve_kb_to_census(kb_operators, gt)
    census_types = {t for names in (census.get("operators") or {}).values() for t in names}
    coverage = len(census_types & resolved)
    if coverage != EXPECTED_KB_COVERAGE:
        out.append(f"counts: KB covers {coverage} of the census != "
                   f"{EXPECTED_KB_COVERAGE} (the 'KB coverage' number)")
    gt_total = sum(len(v) for v in (gt.get("operators") or {}).values())
    if gt_total != EXPECTED_TOTAL:
        out.append(f"counts: ground truth holds {gt_total} entries != "
                   f"{EXPECTED_TOTAL}; it must be the census set exactly")
    return out


# ---------------------------------------------------------------------------
# (f) the KB's menu lists
# ---------------------------------------------------------------------------
def menu_counts(kb_operators: list[dict]) -> dict[str, dict[str, int]]:
    """The numbers MENU_PINS holds, counted from the KB."""
    out: dict[str, dict[str, int]] = {}
    for o in kb_operators:
        c = out.setdefault(o.get("family"), {
            "menus": 0, "without list": 0, "words": 0, "unknown type": 0, "text + list": 0})
        for p in o.get("parameters") or []:
            words = p.get("menuNames") or []
            if p.get("type") == "menu":
                c["menus"] += 1
                c["without list"] += not words
                c["words"] += len(words)
            else:
                c["unknown type"] += p.get("type") in (None, "unknown")
                c["text + list"] += bool(words)
    return out


def check_menu_data(kb_operators: list[dict],
                    pins: dict[str, dict[str, int]] | None = None,
                    known_off_list: frozenset = KNOWN_DEFAULTS_OFF_LIST) -> list[str]:
    pins = MENU_PINS if pins is None else pins
    out: list[str] = []
    counts = menu_counts(kb_operators)
    for fam in sorted(set(pins) | set(counts), key=str):
        want, have = pins.get(fam, {}), counts.get(fam, {})
        for key in {**want, **have}:
            if want.get(key) != have.get(key):
                out.append(f"menu data: {fam} {key}: pinned at {want.get(key)}, "
                           f"KB has {have.get(key)}")

    off_list = set()
    for o in kb_operators:
        for p in o.get("parameters") or []:
            where = (o.get("family"), o.get("name"), p.get("code"))
            words, labels = p.get("menuNames") or [], p.get("menuLabels") or []
            if len(words) != len(labels):
                out.append(f"menu data: {where} has {len(words)} words and "
                           f"{len(labels)} labels")
            if (p.get("type") == "menu" and words and p.get("default") is not None
                    and p["default"] not in words):
                off_list.add(where)
    for w in sorted(off_list - known_off_list):
        out.append(f"menu data: the default of {w} is not on its own list, and that is "
                   f"not a known case")
    for w in sorted(known_off_list - off_list):
        out.append(f"menu data: the default of {w} is a known case but is on its list "
                   f"now, or gone -- remove it from KNOWN_DEFAULTS_OFF_LIST")
    return out


# ---------------------------------------------------------------------------
# Self-test: the red-green demonstration
# ---------------------------------------------------------------------------
def edit_parameters(kb_operators: list[dict], family: str, edit: Callable[[dict], dict | None],
                    limit: int | None = None) -> list[dict]:
    """A copy of the KB list in which `edit` changed up to `limit` parameters of one
    family. `edit` gets a copy of each parameter and returns it, or None to pass."""
    left = [limit]
    out = []
    for o in kb_operators:
        if o.get("family") == family:
            params = []
            for p in o.get("parameters") or []:
                new = edit(dict(p)) if left[0] != 0 else None
                if new is not None and left[0] is not None:
                    left[0] -= 1
                params.append(p if new is None else new)
            o = {**o, "parameters": params}
        out.append(o)
    return out


def _is_listed_menu(p: dict) -> bool:
    return p.get("type") == "menu" and len(p.get("menuNames") or []) > 1


def _mutations(census: dict, gt: dict) -> list[tuple[str, Callable, str, frozenset]]:
    """(label, doctor_fn, substring the resulting finding must contain, the hole
    allowlist to check with). A doctor changes the census and ground truth it gets in
    place; one that doctors the KB returns the changed operator list instead."""
    def wrong_build(c, g, kb):
        c["td_build"] = "099.2025.32460"

    def desync_by_family(c, g, kb):
        c["operators"]["CHOP"].pop()          # list shrinks, by_family untouched

    def break_family_pin(c, g, kb):
        c["operators"]["CHOP"].pop()
        c["by_family"]["CHOP"] -= 1
        c["total_operators"] -= 1

    def unlisted_hole(c, g, kb):
        c["operators"]["CHOP"].append("bogusCHOP")
        c["by_family"]["CHOP"] += 1
        c["total_operators"] += 1
        c["inherits"]["bogusCHOP"] = ["CHOP", "OP"]

    def phantom_in_gt(c, g, kb):
        g["operators"]["POP"].append({"name": "Source_POP", "td_create": "sourcePOP"})

    def stale_allowlist(c, g, kb):
        pass                                  # the allowlist is what is doctored

    def emptied_family(c, g, kb):
        return edit_parameters(kb, "CHOP", lambda p: {**p, "menuNames": [], "menuLabels": []}
                               if _is_listed_menu(p) else None)

    def shortened_list(c, g, kb):
        return edit_parameters(kb, "TOP", lambda p: {
            **p, "menuNames": p["menuNames"][:1], "menuLabels": p["menuLabels"][:1],
            "default": p["menuNames"][0]} if _is_listed_menu(p) else None, limit=1)

    def lost_type(c, g, kb):
        return edit_parameters(kb, "DAT", lambda p: {**p, "type": None}
                               if _is_listed_menu(p) else None, limit=1)

    def lost_label(c, g, kb):
        return edit_parameters(kb, "MAT", lambda p: {**p, "menuLabels": p["menuLabels"][:-1]}
                               if _is_listed_menu(p) else None, limit=1)

    def bad_default(c, g, kb):
        return edit_parameters(kb, "SOP", lambda p: {**p, "default": "no such word"}
                               if _is_listed_menu(p) else None, limit=1)

    def repaired_default(c, g, kb):
        return edit_parameters(kb, "TOP", lambda p: {**p, "default": p["menuNames"][0]}
                               if p.get("code") == "glslversion" else None)

    # An operator the KB does have, so the row works with an empty KNOWN_HOLES too.
    stale = KNOWN_HOLES | {"noiseTOP"}

    return [
        ("td_build changed to the older 32460", wrong_build, "td_build mismatch", KNOWN_HOLES),
        ("a CHOP dropped, by_family left stale", desync_by_family, "by_family says", KNOWN_HOLES),
        ("a CHOP dropped consistently (pin broken)", break_family_pin, "family pin: CHOP", KNOWN_HOLES),
        ("bogusCHOP injected into the census", unlisted_hole, "not an allowlisted hole", KNOWN_HOLES),
        ("phantom Source_POP injected into the GT", phantom_in_gt, "not in the census", KNOWN_HOLES),
        ("noiseTOP allowlisted as a hole (allowlist goes stale)", stale_allowlist, "no longer one", stale),
        ("every CHOP menu list emptied", emptied_family, "menu data: CHOP without list", KNOWN_HOLES),
        ("one TOP list cut to its first word", shortened_list, "menu data: TOP words", KNOWN_HOLES),
        ("one DAT menu lost its type", lost_type, "menu data: DAT unknown type", KNOWN_HOLES),
        ("one MAT list lost a label", lost_label, "labels", KNOWN_HOLES),
        ("one SOP default not on its list", bad_default, "not a known case", KNOWN_HOLES),
        ("a known default repaired (list goes stale)", repaired_default,
         "remove it from KNOWN_DEFAULTS_OFF_LIST", KNOWN_HOLES),
    ]


def run_all(census: dict, kb_operators: list[dict], gt: dict,
            known_holes: frozenset = KNOWN_HOLES) -> list[str]:
    return (check_snapshot(census)
            + check_family_pins(census)
            + check_kb_reconciliation(census, kb_operators, gt, known_holes)
            + check_gt_subset(census, gt)
            + check_counts(census, kb_operators, gt)
            + check_menu_data(kb_operators))


def self_test(census: dict, kb_operators: list[dict], gt: dict) -> int:
    print("census_guard --self-test: each row doctors the snapshot or the KB IN MEMORY and")
    print("asserts the guard produces the expected finding. No file is modified.\n")
    clean = run_all(census, kb_operators, gt)
    print(f"  [green] pristine snapshot -> {len(clean)} finding(s)"
          + (f": {clean}" if clean else ""))
    if clean:
        print("\n  SELF-TEST INVALID: the pristine snapshot is already failing.",
              file=sys.stderr)
        return 2

    failures = 0
    mutations = _mutations(census, gt)
    for label, doctor, expect, holes in mutations:
        c2, g2 = copy.deepcopy(census), copy.deepcopy(gt)
        kb2 = doctor(c2, g2, kb_operators) or kb_operators
        found = run_all(c2, kb2, g2, holes)
        hit = [f for f in found if expect in f]
        status = "red " if hit else "MISS"
        print(f"  [{status}] {label}")
        if hit:
            print(f"          -> {hit[0]}")
        else:
            failures += 1
            print(f"          -> expected a finding containing {expect!r}; "
                  f"got {found[:3] or 'NOTHING'}", file=sys.stderr)

    print()
    if failures:
        print(f"  {failures} mutation(s) did NOT trip the guard -- it is not "
              f"actually guarding.", file=sys.stderr)
        return 1
    print(f"  all {len(mutations)} mutations tripped the guard; pristine snapshot is clean.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--census", type=Path, default=CENSUS_PATH)
    ap.add_argument("--gt", type=Path, default=GT_PATH)
    ap.add_argument("--kb", type=Path, default=KB_OPERATORS_PATH)
    ap.add_argument("--self-test", action="store_true",
                    help="run the doctored-snapshot demonstration and exit")
    args = ap.parse_args()

    try:
        census = json.loads(args.census.read_text(encoding="utf-8"))
        gt = json.loads(args.gt.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"census_guard: cannot read tracked inputs: {exc}", file=sys.stderr)
        return 2

    if not args.kb.exists():
        print(f"census_guard: KB/operators.json absent ({args.kb}).\n"
              f"  The KB-dependent checks (reconciliation, counts) need it; run "
              f"`python scripts/fetch_vector_db.py` or use the KB-bearing lane.",
              file=sys.stderr)
        return 2
    try:
        kb_operators = json.loads(args.kb.read_text(encoding="utf-8"))["operators"]
    except Exception as exc:  # noqa: BLE001
        print(f"census_guard: cannot parse KB operators: {exc}", file=sys.stderr)
        return 2

    if args.self_test:
        return self_test(census, kb_operators, gt)

    findings = run_all(census, kb_operators, gt)
    print(f"  census  : {census.get('total_operators')} operators @ "
          f"{census.get('td_build')}")
    print(f"  KB      : {len(kb_operators)} entries")
    print(f"  gt      : {sum(len(v) for v in (gt.get('operators') or {}).values())} entries")
    menus = menu_counts(kb_operators).values()
    print(f"  menus   : {sum(c['menus'] for c in menus)}, of which "
          f"{sum(c['without list'] for c in menus)} without a list")
    if findings:
        print(f"\ncensus_guard: {len(findings)} finding(s) --", file=sys.stderr)
        for f in findings:
            print(f"  - {f}", file=sys.stderr)
        return 1
    print("\n  clean: census, KB, menu lists and eval ground truth agree.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
