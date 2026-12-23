"""Census <-> KB <-> ground-truth reconciliation (board GT7) -- checks (c), (d), (e) --
and the KB's menu lists, check (f).

REQUIRES THE KB, in two ways that must BOTH be respected:

  1. The module-level `requires_kb` mark is LOAD-BEARING. This module reads
     KB/operators.json DIRECTLY, with no `server`/`probe` fixture, so
     tests/conftest.py's fixture-driven automark cannot see the dependency (its
     docstring says exactly this). Without the mark, the hermetic lane -- which
     ci.yml actively guarantees has no KB -- would try to run these.

  2. The KB read is DEFERRED into _kb_operators(), never done at module scope.
     The marker alone is NOT enough: pytest IMPORTS a module before applying
     `-m`, so a module-level `json.loads(KB/operators.json)` raises
     FileNotFoundError during COLLECTION on a KB-free runner. That is
     "Interrupted: 1 error during collection", not a clean deselect, and it takes
     down both the hermetic test step and the collection-floor step (which runs
     `--co -q`). Verified by reproduction, and note the local Gate-G check
     (`-m "not requires_kb" --co | grep census_guard` = 0 hits) CANNOT catch this
     on a machine that has the KB. Tracked files may be read at module scope;
     gitignored ones may not.

THE THREE NUMBERS, never to be conflated (owner ruling), all asserted here
against the artifacts rather than quoted:
    655 = operators in TouchDesigner   (the census, build 2025.33550)
    650 = KB coverage                  (669 entries minus 19 fossils)
    669 = KB entries
669 - 19 + 5 = 655: the five operators 2025.33550 added are KNOWN_HOLES until the
next KB rebuild adds them (then 674 - 19 + 0 = 655).
"""
from __future__ import annotations

import copy
import functools
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "scripts"), str(REPO / "MCP")):
    if p not in sys.path:
        sys.path.insert(0, p)

import census_guard as G  # noqa: E402

pytestmark = pytest.mark.requires_kb

# TRACKED files -- safe to read at import time; they exist in every checkout.
CENSUS = json.loads(
    (REPO / "eval" / "ground_truth" / "td_census.json").read_text(encoding="utf-8"))
GT = json.loads(
    (REPO / "eval" / "ground_truth" / "operator_types.json").read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def _kb_operators() -> list[dict]:
    """KB/operators.json is GITIGNORED. Read it lazily -- see point 2 of the
    module docstring: a module-scope read errors collection on a KB-free runner
    despite the requires_kb mark, because pytest imports before it filters."""
    return json.loads(
        (REPO / "KB" / "operators.json").read_text(encoding="utf-8"))["operators"]


# --------------------------------------------------------------------------
# (c) reconciliation, both directions
# --------------------------------------------------------------------------
def test_reconciliation_is_clean():
    assert G.check_kb_reconciliation(CENSUS, _kb_operators(), GT) == []


def test_the_gap_is_exactly_the_known_holes():
    census_types = {t for names in CENSUS["operators"].values() for t in names}
    resolved, _ = G.resolve_kb_to_census(_kb_operators(), GT)
    assert census_types - resolved == set(G.KNOWN_HOLES)


def test_kb_entries_absent_from_the_census_are_exactly_the_19_fossils():
    _, unresolved = G.resolve_kb_to_census(_kb_operators(), GT)
    assert set(unresolved) == set(G.KNOWN_FOSSILS)


def test_the_owner_arithmetic_closes():
    """669 KB entries - 19 fossils + 5 holes = 655 census, derived rather than
    asserted -- this is the ruling reproduced from the artifacts. The holes are
    the five operators TouchDesigner 2025.33550 added, until a rebuild adds them."""
    resolved, unresolved = G.resolve_kb_to_census(_kb_operators(), GT)
    assert len(_kb_operators()) == 669
    assert len(unresolved) == 19
    assert G.KNOWN_HOLES == {"colormixPOP", "delaunayPOP", "nuitrackCHOP", "nuitrackTOP",
                             "timefilterPOP"}
    assert len(_kb_operators()) - len(unresolved) + len(G.KNOWN_HOLES) == 655
    assert CENSUS["total_operators"] == 655


# --------------------------------------------------------------------------
# (d) ground truth is a subset of the census
# --------------------------------------------------------------------------
def test_ground_truth_is_a_subset_of_the_census():
    """Post-GT1 this is 0 violations BY CONSTRUCTION -- the generator sources the
    same registry. A violation means the file was hand-edited."""
    assert G.check_gt_subset(CENSUS, GT) == []


# --------------------------------------------------------------------------
# (e) count truth, artifact side
# --------------------------------------------------------------------------
def test_counts_are_clean():
    assert G.check_counts(CENSUS, _kb_operators(), GT) == []


def test_kb_coverage_is_the_census_less_the_known_holes():
    census_types = {t for names in CENSUS["operators"].values() for t in names}
    resolved, _ = G.resolve_kb_to_census(_kb_operators(), GT)
    assert len(census_types & resolved) == 650          # 655 once the rebuild adds the holes


def test_len_kb_operators_is_the_only_honest_entry_count():
    """STANDING TRAP PIN. `len(OperatorRegistry().operators)` is larger than 669 --
    the registry additionally keys every operator under its build_token alias
    (operator_registry.py:129-139). A count-truth check written against the
    registry would pin a fiction and pass while lying.

    This test exists so that "simplifying" the loader to use the registry turns
    something red instead of silently changing what 669 means.
    """
    from engine.core.operator_registry import OperatorRegistry

    reg = OperatorRegistry()
    assert len(_kb_operators()) == 669
    assert len(reg.operators) > len(_kb_operators()), (
        "the registry is expected to be alias-inflated; if this fails the alias "
        "keying changed and the 669 number must be re-derived deliberately")
    assert reg.get_statistics()["total_operators"] == len(reg.operators)


# --------------------------------------------------------------------------
# (f) the KB's menu lists (menu-token ticket 12). Each case goes through run_all,
# the whole guard: what matters is that a hollowed-out KB cannot pass it.
# --------------------------------------------------------------------------
def _with_menus(family: str, edit, limit: int | None = None) -> list[dict]:
    """The KB list with `edit` applied to the first `limit` menus of one family that
    have a list of two words or more (all of them by default)."""
    out, done = [], 0
    for o in _kb_operators():
        params = []
        for p in o.get("parameters") or []:
            if (o["family"] == family and p.get("type") == "menu"
                    and len(p.get("menuNames") or []) > 1
                    and (limit is None or done < limit)):
                p, done = {**p, **edit(p)}, done + 1
            params.append(p)
        out.append({**o, "parameters": params})
    assert done, f"no {family} menu to change"
    return out


@pytest.mark.parametrize("family", sorted(G.FAMILY_PINS))
def test_a_family_that_lost_its_menu_lists_is_caught(family):
    kb = _with_menus(family, lambda p: {"menuNames": [], "menuLabels": []})
    findings = G.run_all(CENSUS, kb, GT)
    assert any(f"{family} without list" in f for f in findings), findings


def test_one_list_cut_short_is_caught():
    kb = _with_menus("TOP", lambda p: {"menuNames": p["menuNames"][:1],
                                       "menuLabels": p["menuLabels"][:1],
                                       "default": p["menuNames"][0]}, limit=1)
    findings = G.run_all(CENSUS, kb, GT)
    assert len(findings) == 1 and "TOP words" in findings[0], findings


def test_a_menu_that_lost_its_type_is_caught():
    kb = _with_menus("DAT", lambda p: {"type": None}, limit=1)
    findings = G.run_all(CENSUS, kb, GT)
    assert any("DAT unknown type: pinned at" in f for f in findings), findings


def test_a_default_that_is_not_on_its_list_is_caught_and_named():
    kb = _with_menus("SOP", lambda p: {"default": "no such word"}, limit=1)
    findings = G.run_all(CENSUS, kb, GT)
    assert len(findings) == 1 and "('SOP', " in findings[0], findings
    assert "not a known case" in findings[0]


def test_a_repaired_default_has_to_leave_the_known_list():
    fixed = ("TOP", "Remap TOP", "interp")
    kb = [{**o, "parameters": [
              {**p, "default": p["menuNames"][0]}
              if (o["family"], o["name"], p.get("code")) == fixed else p
              for p in o.get("parameters") or []]} for o in _kb_operators()]
    findings = G.run_all(CENSUS, kb, GT)
    assert len(findings) == 1 and str(fixed) in findings[0], findings
    assert "remove it from KNOWN_DEFAULTS_OFF_LIST" in findings[0]


def test_the_menu_lists_of_the_kb_in_use_are_the_pinned_ones():
    assert G.check_menu_data(_kb_operators()) == []


# --------------------------------------------------------------------------
# NEGATIVES -- red-green, kept in CI forever
# --------------------------------------------------------------------------
def test_an_unlisted_census_only_operator_is_caught():
    c = copy.deepcopy(CENSUS)
    c["operators"]["CHOP"].append("bogusCHOP")
    c["by_family"]["CHOP"] += 1
    c["total_operators"] += 1
    findings = G.check_kb_reconciliation(c, _kb_operators(), GT)
    assert any("bogusCHOP" in f and "not an allowlisted hole" in f for f in findings)


def test_a_phantom_reintroduced_into_the_ground_truth_is_caught():
    g = copy.deepcopy(GT)
    g["operators"]["POP"].append({"name": "Source_POP", "td_create": "sourcePOP"})
    findings = G.check_gt_subset(CENSUS, g)
    assert any("sourcePOP" in f and "not in the census" in f for f in findings)


def test_an_operator_filed_under_the_wrong_family_is_caught():
    g = copy.deepcopy(GT)
    g["operators"]["SOP"].append({"name": "Text_POP", "td_create": "textPOP"})
    findings = G.check_gt_subset(CENSUS, g)
    assert any("different family" in f for f in findings)


def test_a_stale_hole_allowlist_is_caught():
    """Anti-rot. An allowlisted hole that is no longer a hole must be removed, or
    the allowlist accumulates dead entries and the check quietly loses teeth."""
    findings = G.check_kb_reconciliation(CENSUS, _kb_operators(), GT,
                                         known_holes=G.KNOWN_HOLES | {"noiseTOP"})
    assert any("noiseTOP" in f and "no longer one" in f for f in findings)


def test_a_wrong_count_is_caught():
    c = copy.deepcopy(CENSUS)
    c["total_operators"] = 656
    assert any("656" in f and "655" in f for f in G.check_counts(c, _kb_operators(), GT))


def test_self_test_harness_reports_every_mutation_red():
    """The guard's own red-green demonstration, run as a test so the receipts in
    the PR are not a one-off transcript."""
    assert G.self_test(CENSUS, _kb_operators(), GT) == 0
