#!/usr/bin/env python3
"""Generate the tracked KB corrections file from the approved edit list.

The owner approved a list of knowledge base edits for TouchDesigner 2025.33070
(16 Dec 2026), each with its before and after value, plus a measurement of every
parameter of every creatable operator read from a running TouchDesigner. This
script turns those into ``kb_build/corrections_data/kb_<build>.json``, which
``kb_build/corrections.py`` applies during every KB build. Re-run it to repeat
the step; ``--check`` verifies the tracked file without writing.

The corrections are for the build the measurement was made on (its td_build).
For a later build, measure it (scripts/measure_td_parameters.py) and pass the
measurement of the build the list was approved on as --previous-measured: what
TouchDesigner changed between the two goes in as edits 15 to 17 below, and the
edits approved on the earlier build are checked against the new measurement.

Only what was approved goes in, and no prose from Derivative: parameter
descriptions and operator summaries are read from the installed TouchDesigner at
build time. Names, types, defaults, menu words and limits are kept, except the
words and the default of a menu TouchDesigner fills from the measuring machine
(its network addresses, fonts or devices): kb_build/machine_menus.py drops those
and marks the parameter, so nothing about that machine reaches the tracked file.

The approved edits, by number:
  1  remove parameter names TouchDesigner does not have     -> remove_unreal
  2  rename parameters to their real name                    -> rename
  3  grouped parameters: mark the group, add its members     -> groups, group_records
  4  add real parameters that are missing                    -> add
  6  operators that no longer exist                          -> lifecycle
  7  operators the KB does not have                          -> new_operators
 7b  the five 2025.33550 added (approved 19 Dec 2026)        -> new_operators
  9  pathsop became pathop, and 39 more names this build
     renamed or dropped (approved 17 Dec 2026)               -> remove_renamed
     the current name of each old one TouchDesigner still
     accepts (approved 17 Dec 2026)                          -> former_names
 10  resmenu / armenu are buttons, not parameters            -> remove_buttons
 11  missing types (duplicates are dropped generically)      -> types
 13  hard limits (clampMin / clampMax)                       -> limits
 14  the unused menu block of build_instructions             -> drop_menu_block

What a later build changed (--previous-measured), and the menus; for
2025.33550 all approved 19 Dec 2026 ("approve all 6", with 7b above):
 15  parameters the build added (not hidden), with the
     records of their groups                                  -> add
 16  parameters the build renamed or removed; the old name
     TouchDesigner still accepts                              -> remove_renamed,
                                                                 former_names
 17  defaults, types, labels and pages the build changed      -> update
 18  every fixed menu (style Menu) lists the words and labels
     TouchDesigner offers and is a menu; a text menu (StrMenu)
     the KB lists words for takes them from the measurement   -> menus, text_menus
 19  old menu words TouchDesigner still accepts, and the word
     each becomes (--menu-words, tried live)                  -> former_words

Ticket 158 (23 Dec 2026):
 20  the declared default of a parameter whose record has
     another (from the capture of December 2025), and of a
     fixed menu whose own list lacks it                       -> defaults

And two marks on single menus, for a check of menu values (ticket 95):
     a menu TouchDesigner fills from the machine whose record
     in the KB lists no values (machine_menus.UNLISTED)       -> machine_menus
     a menu that keeps any word set on it (--menu-words)      -> keeps_any_word

Usage (the inputs are not tracked; pass their paths). 2025.33550:
  py -3.11 kb_build/gen_corrections.py --edits edits.json \\
      --measured measured-parameters-2025.33550.json \\
      --measured-new measured-new-operators-2025.33550.json \\
      --previous-measured measured-parameters-33070.json \\
      --previous-measured-new measured-new-operators-33070.json \\
      --old-names measured-old-names-2025.33550.json \\
      --menu-words tried-menu-words-2025.33550.json \\
      --tokens new-operator-tokens-2025.33550.txt \\
      --kb "New KB build/Output/build_gate/operators.regrounded.json" [--check]
The 2025.33070 file (17 Dec 2026, in git history) took --measured-groups
measured-groups-button-slider-33070.json and no --previous-measured.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import corrections
import machine_menus

HERE = Path(__file__).resolve().parent
DATA_DIR = corrections.DATA_DIR

# Edit 6, as the owner ruled it (16 Dec 2026). "renamed" only where the
# operator's own text says so; "replaced" says "no longer exists, use X".
RETIRED = ("wrnchAI CHOP", "Build a List COMP", "Impulse Force COMP", "Line Thick POP")
RENAMED = ("FreeD CHOP", "Stype CHOP", "Force POP", "Simple Render TOP")
REPLACED = {"CUDA TOP": "CPlusPlus TOP", "GLSL Create POP": "GLSL Advanced POP",
            "Layer TOP": "Layer Mix TOP"}

# Edit 7: the two successors that carry their old name.
FORMERLY = {"FreeD In CHOP": "FreeD CHOP", "Stype In CHOP": "Stype CHOP"}
# Their parameter help sits under the old operator type in TDParameterHelp.json.
HELP_KEY = {"freedinCHOP": "freedCHOP", "stypeinCHOP": "stypeCHOP"}

# Measured parameter style -> the KB's parameter type words.
STYLE_TYPE = {
    "Menu": "menu", "StrMenu": "string", "Toggle": "toggle", "Momentary": "toggle",
    "Pulse": "pulse", "Int": "int", "Sequence": "int", "Header": "header",
    "Str": "string", "File": "string", "FileSave": "string", "Folder": "string",
    "Python": "string", None: "float",
}
for _s in ("Float", "XY", "XYZ", "XYZW", "UV", "UVW", "RGB", "RGBA", "WH", "LRBT"):
    STYLE_TYPE[_s] = "float"
for _s in ("OP", "COMP", "PanelCOMP", "Object", "TOP", "TOPMulti", "CHOP", "SOP",
           "POP", "DAT", "MAT"):
    STYLE_TYPE[_s] = "op"

_CODE = re.compile(r"code='([^']+)'")

# The unknown word tried beside the others on each menu (measure_td_parameters).
CONTROL_WORD = "zz_not_a_word"


def _code(where: str) -> str:
    return _CODE.search(where).group(1)


def _num(v):
    """A measured limit without float32 noise (0.0010000000474974513 -> 0.001)."""
    v = float(f"{float(v):.7g}")
    return int(v) if v.is_integer() else v


def _name(meas: dict) -> str:
    """The KB name of a measured new operator: its label and family."""
    return f"{meas['label']} {meas['family']}"


def _no_prose(rec: dict) -> dict:
    """A record as it may be tracked: no Derivative prose, and no menu values the
    measuring machine filled in (machine_menus.py)."""
    out = {k: v for k, v in rec.items() if k != "description" and v is not None}
    machine_menus.strip(out)
    return out


def live_mark(td_build: str) -> str:
    """The source mark of a value read from a running TouchDesigner of this build:
    '099.2025.33550' -> 'live_33550'."""
    return "live_" + str(td_build).rsplit(".", 1)[-1]


def _machine_menu(code: str, spec: dict) -> bool:
    """Is the measured parameter ``spec`` a menu TouchDesigner fills from the machine?"""
    return machine_menus.is_machine_menu({"code": code, "menuNames": spec.get("menuNames"),
                                          "menuLabels": spec.get("menuLabels")})


def _record(code: str, spec: dict, live: str) -> dict:
    """A parameter record from its measured values (no limits: edit 13 carries
    them; no menu words: edit 18 does). A menu filled from the machine is marked
    and keeps no default (machine_menus)."""
    page = spec.get("page")
    rec = {"code": code, "display_name": spec.get("label") or code,
           "type": STYLE_TYPE[spec.get("style")], "default": spec.get("default"),
           "page": page, "readOnly": spec.get("readOnly"),
           "section": f"Parameters - {page} Page" if page else None,
           "source": live}
    if _machine_menu(code, spec):
        rec[machine_menus.MARK] = True
    return _no_prose(rec)


def _measured(rec: dict, spec: dict | None, live: str = "live_33070") -> dict:
    """A record listed from the type stubs alone (name and kind, no default) with
    its values from the measurement; any other record unchanged."""
    if rec.get("source") != "td_33070_stub" or not spec:
        return rec
    return _record(rec["code"], spec, live)


def _limits(spec: dict):
    if not (spec.get("clampMin") or spec.get("clampMax")):
        return None
    return [_num(spec["min"]) if spec.get("clampMin") else None,
            _num(spec["max"]) if spec.get("clampMax") else None]


def _new_operator(label: str, meas: dict, build_token: str, docked: list,
                  live: str = "live_33070", former: dict | None = None) -> dict:
    """A full record for a new operator from the measurement (edit 7).
    ``former``: {current code: [old codes TouchDesigner still accepts]}."""
    pars = {c: p for c, p in meas["pars"].items() if c != "pageindex"}
    members: dict[str, list[str]] = {}
    for c, p in pars.items():
        t = p.get("tuplet") or c
        if t != c:
            members.setdefault(t, []).append(c)
    params: list[dict] = []
    for c, p in pars.items():
        t = p.get("tuplet") or c
        page = p.get("page")
        if t in members and members[t][0] == c and t not in pars:
            params.append({"code": t, "display_name": p.get("label") or t, "page": page,
                           "section": f"Parameters - {page} Page" if page else None,
                           "source": live, "tuple_group": True,
                           "tuple_components": members[t]})
        if p.get("style") not in STYLE_TYPE:
            raise SystemExit(f"gen_corrections: no KB type for style {p.get('style')!r} "
                             f"({label}.{c})")
        rec = {"code": c, "display_name": p.get("label") or c,
               "type": STYLE_TYPE[p.get("style")], "default": p.get("default"),
               "page": page, "readOnly": p.get("readOnly"),
               "section": f"Parameters - {page} Page" if page else None,
               "source": live}
        if (former or {}).get(c):
            rec["former_names"] = sorted(former[c])
        if p.get("style") in ("Menu", "StrMenu") and p.get("menuNames"):
            rec["menuNames"] = p["menuNames"]
            rec["menuLabels"] = p.get("menuLabels") or []
            machine_menus.strip(rec)
        lim = _limits(p)
        if lim:
            if lim[0] is not None:
                rec["min"] = lim[0]
            if lim[1] is not None:
                rec["max"] = lim[1]
        params.append({k: v for k, v in rec.items() if v is not None})
    return {"family": meas["family"], "td_type": meas["opType"], "build_token": build_token,
            "docked": docked, "parameters": params}


def _tuplets(measured: dict, extra: dict) -> dict[str, dict[str, list[str]]]:
    """{operator: {group: its parameters}} as TouchDesigner groups them."""
    out: dict[str, dict[str, list[str]]] = {}
    for name, m in measured.items():
        t = out.setdefault(name, {})
        for code, p in m["pars"].items():
            t.setdefault(p.get("tuplet") or code, []).append(code)
    for name, groups in extra.items():
        out.setdefault(name, {}).update(groups)
    return out


def group_members(name: str, code: str, listed: list[str], own: dict[str, list[str]],
                  sequences) -> list[str]:
    """The parameters of group ``code``: TouchDesigner's own grouping. The list is
    trusted only for a field of a list item (Line POP `pt0pos`), which exists once
    the item does and so is never in a measurement of new operators."""
    if code in own:
        return own[code]
    if any(re.match(rf"{re.escape(s)}\d+", code) for s in sequences):
        return listed
    raise SystemExit(f"gen_corrections: {name}.{code} is not a group TouchDesigner lists")


# Fields a later build may change on a parameter the KB lists (edit 17).
# pageindex is the open page, never a parameter the KB lists.
_UPDATE_FIELDS = (("label", "display_name"), ("default", "default"), ("page", "page"))


def by_optype(measured: dict, measured_new: dict) -> dict[str, dict]:
    """{OPType: parameters} of one measurement (both of its files)."""
    out = {m["opType"]: m["pars"] for m in measured["operators"].values()}
    out.update({t: m["pars"] for t, m in measured_new.items()})
    return out


def build_delta(meas: dict, prev: dict[str, dict], after: dict[str, set], live: str,
                notes: list[str]) -> dict[str, dict]:
    """What TouchDesigner changed between the build the edits were approved on
    (``prev``, by OPType) and the measured one, on the operators the KB lists:
    {KB name: {"add": [...], "remove_renamed": [...], "update": {code: {...}}}}.

    Edit 15 adds a parameter the build added unless it is hidden (the KB does not
    list hidden ones), with the record of its group when it has one; edit 16
    drops one the build removed; edit 17 takes a changed label, default, page or
    style of one the KB lists. An operator the earlier measurement lacks is left
    out: nothing is known about what changed on it."""
    out: dict[str, dict] = {}
    unmeasured, hidden = [], []
    for name, m in sorted(meas.items()):
        p0 = prev.get(m["opType"])
        if p0 is None:
            unmeasured.append(name)
            continue
        p1, listed = m["pars"], after.get(name, set())
        rec: dict = {}
        added = [c for c in p1 if c not in p0 and c not in listed and c != "pageindex"]
        for c in added:
            if p1[c].get("hidden"):
                hidden.append(f"{name}.{c}")
                continue
            if p1[c].get("style") not in STYLE_TYPE:
                raise SystemExit(f"gen_corrections: no KB type for style "
                                 f"{p1[c].get('style')!r} ({name}.{c})")
            t = p1[c].get("tuplet") or c
            members = [x for x in p1 if (p1[x].get("tuplet") or x) == t]
            if t != c and t not in p1 and t not in listed and members[0] == c:
                page = p1[c].get("page")
                rec.setdefault("add", []).append(_no_prose({
                    "code": t, "display_name": p1[c].get("label") or t, "page": page,
                    "section": f"Parameters - {page} Page" if page else None,
                    "source": live, "tuple_group": True, "tuple_components": members}))
            rec.setdefault("add", []).append(_record(c, p1[c], live))
        gone = sorted(c for c in p0 if c not in p1 and c in listed)
        if gone:
            rec["remove_renamed"] = gone
        for c in sorted(set(p0) & set(p1) & listed):
            a, b, upd = p0[c], p1[c], {}
            if c == "pageindex":
                continue
            # A machine-filled menu's default is the machine's, not TouchDesigner's.
            machine = _machine_menu(c, a) or _machine_menu(c, b)
            for field, key in _UPDATE_FIELDS:
                if machine and key == "default":
                    continue
                if a.get(field) != b.get(field) and b.get(field) is not None:
                    if machine_menus.machine_shape(b.get(field)):
                        notes.append(f"{name}.{c}: the new {field} looks like a machine "
                                     f"value and is left out")
                        continue
                    upd[key] = b[field]
            if upd.get("page"):
                upd["section"] = f"Parameters - {upd['page']} Page"
            if a.get("style") != b.get("style"):
                upd["type"] = STYLE_TYPE[b.get("style")]
                if not machine:
                    upd.setdefault("default", b.get("default"))
            if upd:
                rec.setdefault("update", {})[c] = upd
        if rec:
            out[name] = rec
    if unmeasured:
        notes.append(f"{len(unmeasured)} operators were not in the earlier measurement, so "
                     f"what changed on them is not known: {', '.join(unmeasured)}")
    if hidden:
        notes.append(f"{len(hidden)} parameters the build added are hidden and left out, "
                     f"as the KB lists no hidden one: {', '.join(hidden)}")
    return out


def menu_lists(meas: dict, after: dict[str, set], listed_words: dict[str, set]
               ) -> tuple[dict[str, dict], dict[str, dict]]:
    """Edit 18: ({KB name: {code: [words, labels]}} of every fixed menu the KB
    lists, {KB name: {code: [words, labels]}} of every text menu the KB lists
    words for), both as measured. A menu TouchDesigner fills from the machine
    (machine_menus) keeps no words, and an empty list (filled from an input once
    there is one) is not a list."""
    fixed: dict[str, dict] = {}
    text: dict[str, dict] = {}
    for name, m in sorted(meas.items()):
        for c, p in m["pars"].items():
            words = p.get("menuNames")
            if not words or c not in after.get(name, set()):
                continue
            if machine_menus.is_machine_menu({"code": c, "menuNames": words,
                                              "menuLabels": p.get("menuLabels")}):
                continue
            pair = [list(words), list(p.get("menuLabels") or [])]
            if p.get("style") == "Menu":
                fixed.setdefault(name, {})[c] = pair
            elif p.get("style") == "StrMenu" and c in listed_words.get(name, set()):
                text.setdefault(name, {})[c] = pair
    return fixed, text


def _same(a, b) -> bool:
    """Two defaults alike, a number by its value: float32 noise is no difference."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    return a == b


def measured_defaults(meas: dict, records: dict[str, list], after: dict[str, set],
                      updates: dict[str, dict], notes: list[str]) -> dict[str, dict]:
    """Edit 20: {KB name: {code: the default TouchDesigner declares}} where a record the KB
    lists has another default (``updates``, edit 17, counted in), and for a fixed menu whose
    own list lacks its default, so that corrections.check_defaults knows it is the measured
    one. A record without a default stays without. A menu TouchDesigner fills from the
    machine, and a value with a machine's shape, are left out."""
    out: dict[str, dict] = {}
    left_out = set()
    for name, m in sorted(meas.items()):
        for rec in records.get(name, []):
            c = rec["code"]
            spec = m["pars"].get(c)
            have = updates.get(name, {}).get(c, {}).get("default", rec.get("default"))
            if (spec is None or c not in after.get(name, set()) or have is None
                    or spec.get("default") is None or _machine_menu(c, spec)
                    or c in machine_menus.UNLISTED.get(name, ())):
                continue
            default, words = spec["default"], spec.get("menuNames")
            off_list = spec.get("style") == "Menu" and bool(words) and default not in words
            if _same(have, default) and not off_list:
                continue
            if machine_menus.machine_shape(default):
                left_out.add(f"{name}.{c}")
                continue
            out.setdefault(name, {})[c] = default
    if left_out:
        notes.append(f"{len(left_out)} measured defaults look like machine values and are left "
                     f"out: {', '.join(sorted(left_out))}")
    return out


def former_words(tried: dict, meas: dict) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """(edit 19: {KB name: {code: {old word: the word it becomes}}}, {KB name: [codes
    of menus that keep any word]}) from the words tried live
    (scripts/measure_td_parameters.py --menu-words). A word TouchDesigner
    does not know sets the menu to its first entry: a tried word counts as
    accepted only when it reads back differently from the unknown control word
    tried beside it, on both tries, as a word the menu lists. A menu that keeps
    the control word as it is accepts any word: none of the words tried on it is an old one."""
    by_type = {m["opType"]: name for name, m in meas.items()}
    out: dict[str, dict] = {}
    any_word: dict[str, list[str]] = {}
    for optype, codes in sorted(tried.items()):
        name = by_type.get(optype)
        if name is None:
            raise SystemExit(f"gen_corrections: {optype} is not an operator the KB lists")
        for code, words in sorted(codes.items()):
            control = words.get(CONTROL_WORD)
            if not control:
                raise SystemExit(f"gen_corrections: {optype}.{code}: no control word "
                                 f"{CONTROL_WORD!r} was tried beside the others")
            ctl = [t["reads"] for t in control["tries"]]
            if ctl == [CONTROL_WORD] * len(ctl):
                any_word.setdefault(name, []).append(code)
                continue
            current = set(meas[name]["pars"].get(code, {}).get("menuNames") or [])
            for word, rec in sorted(words.items()):
                reads = [t["reads"] for t in rec["tries"]]
                if (word == CONTROL_WORD or word.isdigit() or word in current
                        or reads == ctl or len(set(reads)) != 1 or reads[0] not in current
                        or any(t.get("set_error") for t in rec["tries"])):
                    continue
                out.setdefault(name, {}).setdefault(code, {})[word] = reads[0]
    return out, any_word


def generate(edits: dict, measured: dict, measured_new: dict, tokens: str, kb: dict,
             measured_groups: dict, old_names: dict, previous: dict | None = None,
             tried_words: dict | None = None) -> tuple[dict, str, list[str]]:
    """Returns (corrections document, measured-names text, notes).

    ``previous``: {OPType: parameters} of the build the edits were approved on,
    when the measurement is of a later one (edits 15 to 17). ``tried_words``: the
    menu words tried live (edit 19)."""
    notes: list[str] = []
    kb_ops = {o["name"]: o for o in kb["operators"]}
    meas = measured["operators"]
    live = live_mark(measured["td_build"])
    ops: dict[str, dict] = {}

    def op(name: str) -> dict:
        if name not in kb_ops:
            raise SystemExit(f"gen_corrections: {name!r} is not in the KB given with --kb")
        rec = {"family": kb_ops[name]["family"]}
        if name in meas:            # the operator type keys its parameter help
            rec["td_type"] = meas[name]["opType"]
        return ops.setdefault(name, rec)

    for key, group in (("remove_unreal", "remove_ghost_params"),
                       ("remove_buttons", "remove_resmenu_armenu"),
                       ("remove_renamed", "remove_gone_params")):
        for x in edits[group]:
            op(x["op"]).setdefault(key, []).append(_code(x["where"]))
    for x in edits["version_check"]:                     # edit 9: of these only pathsop
        if x["code"] == "pathsop":
            op(x["op"]).setdefault("remove_renamed", []).append("pathsop")
    for x in edits["rename_params"]:
        op(x["op"]).setdefault("rename", {})[_code(x["where"])] = _no_prose(x["after"])
    for x in edits["add_missing_params"]:
        op(x["op"]).setdefault("add", []).append(_no_prose(x["after"]))
    for x in edits["tuple_groups"]:
        o = op(x["op"])
        for r in x["after"]["add_component_records"]:
            o.setdefault("group_records", []).append(_measured(
                _no_prose(r), meas.get(x["op"], {}).get("pars", {}).get(r["code"]), live))
    for x in edits["type_backfill"]:
        op(x["op"]).setdefault("types", {})[_code(x["where"])] = x["after"]
    for name in ("CHOP to TOP", "Composite TOP", "DAT to CHOP", "Table DAT"):  # edit 14
        op(name)["drop_menu_block"] = True

    for group in edits.values():          # td_type where no measurement names it
        for x in group if isinstance(group, list) else []:
            if x.get("td_type") and x.get("op") in ops:
                ops[x["op"]].setdefault("td_type", x["td_type"])

    # Never remove a name the measurement says is real.
    for name, o in ops.items():
        real = set((meas.get(name) or {}).get("pars", {}))
        for key in ("remove_unreal", "remove_buttons", "remove_renamed"):
            bad = sorted(set(o.get(key, [])) & real)
            if bad:
                raise SystemExit(f"gen_corrections: {name}: {key} would remove {bad}, "
                                 f"which TouchDesigner has")

    # Edit 13: hard limits, on codes the KB has once the edits above are in.
    after: dict[str, set] = {n: {p["code"] for p in o["parameters"]} for n, o in kb_ops.items()}
    for name, o in ops.items():
        s = after[name]
        for key in ("remove_unreal", "remove_buttons", "remove_renamed"):
            s.difference_update(o.get(key, []))
        for old, rec in o.get("rename", {}).items():
            s.discard(old)
            s.add(rec["code"])
        s.update(r["code"] for r in o.get("add", []) + o.get("group_records", []))

    # Edits 15 to 17: what a later build changed.
    if previous is not None:
        for name, d in build_delta(meas, previous, after, live, notes).items():
            o = op(name)
            o.setdefault("add", []).extend(d.get("add", []))
            if d.get("remove_renamed"):
                o.setdefault("remove_renamed", []).extend(d["remove_renamed"])
            if d.get("update"):
                o["update"] = d["update"]
            after[name].difference_update(d.get("remove_renamed", []))
            after[name].update(r["code"] for r in d.get("add", []))

    # Edit 3: the list named each group; which parameters are in it is
    # TouchDesigner's own grouping. (The list matched members by the start of
    # their name, so Composite TOP `r`, Rotate, took in resolutionw.)
    tuplets = _tuplets(meas, measured_groups["operators"])
    itself, unlisted, changed = [], [], []
    for x in edits["tuple_groups"]:
        name, code, listed = x["op"], _code(x["where"]), x["after"]["tuple_components"]
        own = tuplets.get(name)
        if own is None:
            raise SystemExit(f"gen_corrections: no measured groups for {name}")
        if code in (meas.get(name) or {}).get("pars", {}):
            itself.append(f"{name}.{code}")
            continue
        members = group_members(name, code, listed, own, (meas.get(name) or {}).get("seq") or ())
        if set(members) - after[name]:
            unlisted.append(f"{name}.{code} ({' '.join(members)})")
            continue
        if sorted(members) != sorted(listed):
            changed.append(f"{name}.{code}")
        op(name).setdefault("groups", {})[code] = members
    for what, names_ in (("are parameters themselves and are not marked as groups", itself),
                         ("have real names that are not on the approved list and are left "
                          "unmarked", unlisted),
                         ("take their members from the measurement instead of the list",
                          changed)):
        if names_:
            notes.append(f"{len(names_)} listed groups {what}: {', '.join(names_)}")

    # Old names TouchDesigner still answers to, asked of a running one: op.par.inset
    # on an Extrude POP is the parameter `taper`.
    by_type = {m["opType"]: name for name, m in meas.items()}
    new_former: dict[str, dict[str, list[str]]] = {}
    unlisted_pairs = []
    for optype, pairs in old_names["operators"].items():
        name = by_type.get(optype)
        for old, new in sorted(pairs.items()):
            if new is None:
                continue
            if name is None:                    # an operator the KB gets under edit 7
                if optype not in measured_new or new not in measured_new[optype]["pars"]:
                    raise SystemExit(f"gen_corrections: {optype}: {old} is now {new}, which "
                                     f"the measurement does not have")
                new_former.setdefault(optype, {}).setdefault(new, []).append(old)
                continue
            if old in after[name]:
                raise SystemExit(f"gen_corrections: {name}: {old} is now {new}, but the KB "
                                 f"keeps {old}")
            if new not in after[name]:          # hidden under both names: nothing to say
                unlisted_pairs.append(f"{name}.{old}")
                continue
            op(name).setdefault("former_names", {})[old] = new
    if unlisted_pairs:
        notes.append(f"{len(unlisted_pairs)} old names lead to a parameter the KB does not "
                     f"list (hidden) and are left out: {', '.join(unlisted_pairs)}")

    # Edit 18: the words of every menu the KB lists, as measured.
    listed_words: dict[str, set] = {}
    for name, o in kb_ops.items():
        listed_words[name] = {p["code"] for p in o.get("parameters") or [] if p.get("menuNames")}
    for name, o in ops.items():
        for r in (o.get("add", []) + o.get("group_records", [])
                  + list(o.get("rename", {}).values())):
            if r.get("menuNames"):
                listed_words.setdefault(name, set()).add(r["code"])
    fixed, text = menu_lists(meas, after, listed_words)
    for name, menus in fixed.items():
        op(name)["menus"] = menus
    for name, menus in text.items():
        op(name)["text_menus"] = menus

    # Edit 20: the declared defaults the KB has otherwise.
    records = {name: o.get("parameters", []) + [
                   r for key in ("add", "group_records") for r in ops.get(name, {}).get(key, [])]
               + list(ops.get(name, {}).get("rename", {}).values()) for name, o in kb_ops.items()}
    updates = {name: o.get("update", {}) for name, o in ops.items()}
    for name, codes in measured_defaults(meas, records, after, updates, notes).items():
        op(name)["defaults"] = dict(sorted(codes.items()))

    # Edit 19: old menu words TouchDesigner still accepts.
    any_word: dict[str, list[str]] = {}
    if tried_words is not None:
        words, any_word = former_words(tried_words, meas)
        for name, codes in words.items():
            for code, pairs in codes.items():
                if code not in (fixed.get(name) or {}):
                    raise SystemExit(f"gen_corrections: {name}.{code}: old words for a "
                                     f"menu the KB does not list")
            op(name)["former_words"] = codes

    skipped = []
    for name, m in sorted(meas.items()):
        for code, spec in m["pars"].items():
            lim = _limits(spec)
            if not lim:
                continue
            if code in after.get(name, set()):
                op(name).setdefault("limits", {})[code] = lim
            else:
                skipped.append(f"{name}.{code}" + (" (hidden)" if spec.get("hidden") else ""))
    if skipped:
        notes.append(f"{len(skipped)} hard limits sit on parameters the KB does not list "
                     f"and are left out: {', '.join(skipped)}")

    # Edit 6.
    life: dict[str, dict] = {}
    for x in edits["operator_lifecycle"]:
        name = x["op"]
        fam = kb_ops[name]["family"]
        if name in RETIRED:
            life[name] = {"family": fam, "lifecycle": "retired"}
        elif name in RENAMED:
            life[name] = {"family": fam, "lifecycle": "renamed", "successor": x["successor"]}
        elif name in REPLACED:
            life[name] = {"family": fam, "lifecycle": "replaced", "successor": REPLACED[name]}
        else:
            life[name] = {"family": fam, "lifecycle": "deprecated",
                          "successor": x["after"].get("successor")}
    if len(life) != 23 or sum(v["lifecycle"] == "deprecated" for v in life.values()) != 12:
        raise SystemExit("gen_corrections: the lifecycle list no longer matches the ruling")

    # Edit 7.
    tok: dict[str, str] = {}
    for line in tokens.splitlines():
        if "->" in line:
            left, right = (s.strip() for s in line.split("->"))
            tok[left] = right
    new: dict[str, dict] = {}
    for optype, m in sorted(measured_new.items(), key=lambda kv: _name(kv[1])):
        name = _name(m)
        host = f"x_{optype}"
        docked = []
        for left, right in sorted(tok.items()):
            if left.startswith(host + "_"):
                fam, t = right.split(":")
                docked.append({"suffix": left[len(host):], "optype": f"{t}{fam}",
                               "kind": t, "language": "python", "host_params": []})
        if len(docked) != len(m.get("docked") or []):
            raise SystemExit(f"gen_corrections: {optype}: measured {m.get('docked')} docked "
                             f"operators, the token file names {len(docked)}")
        rec = _new_operator(name, m, tok[host], docked, live, new_former.get(optype))
        if optype in HELP_KEY:
            rec["help_key"] = HELP_KEY[optype]
        if name in FORMERLY:
            rec["formerly"] = FORMERLY[name]
        new[name] = rec

    doc = {
        "_about": {
            "what": "Approved KB corrections for one TouchDesigner build; applied by "
                    "kb_build/corrections.py during every KB build. Generated by "
                    "kb_build/gen_corrections.py; do not edit by hand.",
            "keys": {
                "remove_unreal": "edit 1", "rename": "edit 2 (old code -> new record)",
                "groups": "edit 3 (group code -> member codes)",
                "group_records": "edit 3 (member records to add)", "add": "edit 4",
                "lifecycle": "edit 6", "new_operators": "edit 7",
                "remove_renamed": "edit 9", "remove_buttons": "edit 10",
                "types": "edit 11 (exact duplicates are dropped without a list)",
                "former_names": "edit 9 (old code TouchDesigner still accepts -> current code)",
                "limits": "edit 13: [min, max], null where not hard",
                "drop_menu_block": "edit 14",
                "update": "edit 17: fields a later build changed (code -> {field: value})",
                "menus": "edit 18: the words and labels of a fixed menu, as measured "
                         "(code -> [words, labels]); the parameter is a menu",
                "text_menus": "edit 18: the same for a text menu the KB lists words for",
                "former_words": "edit 19: old words of a menu TouchDesigner still accepts "
                                "(code -> {old word: the word it becomes})",
                "defaults": "edit 20: the default TouchDesigner declares, where the KB had "
                            "another or the menu's own list lacks it (code -> default)",
                "machine_menus": "menus filled from the machine whose record in the KB "
                                 "lists no values (operator -> codes)",
                "keeps_any_word": "menus that keep a word that is not on their list "
                                  "(operator -> codes)",
            },
            "no_prose": "descriptions and summaries come from the installed "
                        "TouchDesigner at build time",
        },
        "td_build": measured["td_build"],
        "operators": dict(sorted(ops.items())),
        "lifecycle": dict(sorted(life.items())),
        "new_operators": new,
        "machine_menus": machine_menus.UNLISTED,
        corrections.ANY_WORD: any_word,
    }
    names = "".join(
        f"{n}\t{' '.join(sorted(m['pars']))}\n"
        for n, m in sorted(list(meas.items()) + [(_name(v), v) for v in measured_new.values()]))
    return doc, names, notes


def dumps(doc: dict) -> str:
    """JSON with one operator per line, so a diff names the operator it changes."""
    out = ["{"]
    top = list(doc.items())
    for i, (k, v) in enumerate(top):
        comma = "," if i < len(top) - 1 else ""
        if k in ("operators", "lifecycle", "new_operators"):
            out.append(f"  {json.dumps(k)}: {{")
            items = list(v.items())
            for j, (name, rec) in enumerate(items):
                c = "," if j < len(items) - 1 else ""
                out.append(f"    {json.dumps(name, ensure_ascii=False)}: "
                           f"{json.dumps(rec, ensure_ascii=False, separators=(',', ':'))}{c}")
            out.append(f"  }}{comma}")
        else:
            out.append(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}{comma}")
    out.append("}")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for a in ("--edits", "--measured", "--measured-new", "--old-names", "--tokens", "--kb"):
        ap.add_argument(a, type=Path, required=True)
    ap.add_argument("--measured-groups", type=Path,
                    help="groups of operators the measurement lacks (2025.33070: Button and "
                         "Slider COMP)")
    ap.add_argument("--previous-measured", type=Path,
                    help="the measurement of the build the edits were approved on")
    ap.add_argument("--previous-measured-new", type=Path,
                    help="its new-operators file")
    ap.add_argument("--menu-words", type=Path, help="menu words tried live (edit 19)")
    ap.add_argument("--out-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--check", action="store_true", help="compare, write nothing")
    args = ap.parse_args()

    def load(p: Path):
        return json.loads(p.read_text(encoding="utf-8"))

    measured = load(args.measured)
    previous = None
    if args.previous_measured:
        previous = by_optype(load(args.previous_measured),
                             load(args.previous_measured_new) if args.previous_measured_new
                             else {})
    groups = load(args.measured_groups) if args.measured_groups else {"operators": {}}
    tried = load(args.menu_words)["operators"] if args.menu_words else None
    doc, names, notes = generate(load(args.edits), measured, load(args.measured_new),
                                 args.tokens.read_text(encoding="utf-8"), load(args.kb),
                                 groups, load(args.old_names), previous, tried)
    td = measured["td_build"]
    targets = {args.out_dir / corrections.data_path(td).name: dumps(doc),
               args.out_dir / corrections.measured_names_path(td).name: names}
    for n in notes:
        print(f"  note: {n}")
    stale = 0
    for path, text in targets.items():
        if args.check:
            ok = path.exists() and path.read_text(encoding="utf-8") == text
            print(f"  {'up to date' if ok else 'STALE'}: {path.name}")
            stale += not ok
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"  wrote {path.name} ({len(text.encode('utf-8')) // 1024} KB)")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
