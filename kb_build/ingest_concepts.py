"""
§6.5 Concepts / Glossary — concept chunks (vocabulary grounding).

One chunk per term from concept_semantic_descriptions.yaml (clean Haiku
definitions), with ≤5 canonical related operators derived by inverting
operators.json `.concepts` (so related ops are guaranteed canonical names, not
the ~40% non-canonical fragments the old related_operators field carried).

Concept chunks carry meta.term (not name/python_class), so bears_identity is
False and they pass the name-integrity gate untouched.
"""
from __future__ import annotations

import yaml

import common as C


# Checked facts added to a concept's chunk (ticket 05; "C4 n" is the row of the check).
# Kept here because the definitions come from an untracked corpus file. A term that
# file does not hold stops the build: the note would reach nobody.
CONCEPT_NOTES: dict[str, str] = {
    "Cook":  # C4 19, 36
        "NOTE: a CHOP that nothing pulls does not cook, and a viewer flag on an operator "
        "nobody is looking at does not make it cook.",
    "Optimized Python Expressions":  # C4 35
        "NOTE: simple references and maths are cheaper than conditionals or function calls "
        "(about 2x in an Expression CHOP). An expression is re-run when what it reads "
        "changes, so every frame only if it reads time or something that changes every "
        "frame.",
    "Pattern Matching":  # C4 23
        "NOTE: in CHOP parameters use * (any text), ? (one character), [xyz] (tx ty tz from "
        "t[xyz]), [0-2] (0 1 2), [0-6:2] (0 2 4 6), a space or | for \"or\", and ~ to exclude "
        "(* ~chan1 is all but chan1). No spaces inside brackets. ^ does not exclude there.",
    # --- tickets 42 to 47, seen on 2025.33550 alone ---
    "Parameter":  # T42 F10
        "NOTE: a menu parameter set from Python takes one of its menuNames. Any other word, "
        "the right word in the wrong case included, raises no error and picks the first "
        "entry, so read the value back.",
    "Extensions":  # T46 F2, F6, F11
        "NOTE: a component can hold more than four extensions. One is made when it is first "
        "used, and again whenever its DAT's text or an extension parameter changes.",
    "lister COMP":  # T47 F2, F4, F5, F26, F27; Lister 1.22.4
        "NOTE: the palette's lister.tox unpacks to a Base COMP holding lister (the List COMP "
        "with the parameters), listerConfig (tables and looks) and help. Leave its callbacks "
        "parameter at ./internalCallbacks: your functions go in the DAT that Callbackdat "
        "names. Exact names: Refresh, Inputtabledat, Inputtablehasheaders, "
        "Refreshoninputchange, Autosyncinputtable, Autodefinecols (on by default), Rawdata, "
        "Header, Sizablecols, Clickableheader (a menu: Off, Set Sort and Filter Column, Set "
        "Sort Column, Set Filter Column), Selectablerows, Multiplerowselect, "
        "Dragtoreorderrows, Rowstriping, Selectedrows, Sortcols, Sortreverse, Filterstring, "
        "Filtercols, Advancedcallbacks, Lockconfigs, Configcomp. The looks (master, header, "
        "rowSelect, button and others) are Text COMPs, except btnImage*, which are TOPs; the row "
        "height is the h of master. The "
        "define table holds colours as r g b a.",
    "Palette:treeLister":  # T47 F2, F6, F32
        "NOTE: treeLister.tox unpacks to a Base COMP holding treeLister (a Container COMP with "
        "the parameters, a lister inside it) and treeListerConfig. Its Tree page: "
        "Collapseall, Expandall, Reloadinput, Treeinputtabledat, Inputmode (Callbacks_Only, "
        "JSON, a table with a path column, the default, or one with path, wirePath and "
        "parentPath columns), Pathseparator, Numericpath, Usedefaultroots, Roots, Showroots, "
        "Clickcornertorefresh, Hscrollbar, Vscrollbar, Alphabetizetree. JSON "
        "input is a Text DAT named in Treeinputtabledat; row ids are then tuples of keys, and "
        "ExpandAll() raised KeyError there on 2025.33550, while ToggleExpand(id) and Refresh() worked.",
}


def _concept_to_ops(idn: C.Identity) -> dict[str, list[str]]:
    inv: dict[str, set] = {}
    for o in idn.operators:
        nm = o.get("name")
        for c in (o.get("concepts") or []):
            inv.setdefault(C._norm(c), set()).add(nm)
    return {k: sorted(v) for k, v in inv.items()}


def build(idn: C.Identity) -> list[dict]:
    rows: list[dict] = []
    inv = _concept_to_ops(idn)
    cs = yaml.safe_load((C.HAIKU / "concept_semantic_descriptions.yaml").read_text(encoding="utf-8")) or {}
    unknown = sorted(set(CONCEPT_NOTES) - set(cs))
    if unknown:
        raise ValueError(f"CONCEPT_NOTES names concepts the corpus does not hold: "
                         f"{', '.join(unknown)}")
    for term, definition in cs.items():
        d = " ".join(str(definition or "").split())
        related = inv.get(C._norm(term), [])[:5]
        rel = f" Related operators: {', '.join(related)}." if related else ""
        note = f" {CONCEPT_NOTES[term]}" if term in CONCEPT_NOTES else ""
        text = f"CONCEPT: {term} — {d}{rel}{note} [hydrate: operators.json#concepts]"
        rows.append(C.make_row(
            f"concept:{C.slug(term)}", text, "concept", C.STORE_CONCEPT,
            {"term": term, "license_tier": "public"}))
    return rows


INPUTS = [C.HAIKU / "concept_semantic_descriptions.yaml"]
