"""The owner-approved KB corrections (kb_build/corrections.py) apply exactly
what was approved, and say so loudly when they no longer fit.

HERMETIC: hand-made registries plus the tracked corrections file. No KB, no
installed TouchDesigner (one test that reads the installed help skips without it).

WHY. A rebuild reads an untracked registry from the main tree, so a correction
made only to KB/operators.json is undone by the next build. The approved edits
(for TouchDesigner 2025.33070, carried to 2025.33550 with what that build
changed) are therefore tracked data that every build applies. They must never
delete a name TouchDesigner has, never skip a correction that no longer matches
its input, and carry no Derivative prose; and every menu list of a measured
operator must be TouchDesigner's own, or the build fails.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import corrections as K  # noqa: E402

BUILD = "099.2025.33070"          # the hand-made data below
# The tracked data is for the build the census names.
TRACKED = json.loads((REPO / "eval" / "ground_truth" / "td_census.json")
                     .read_text(encoding="utf-8"))["td_build"]


def _registry() -> list[dict]:
    def par(code, **kw):
        return {"code": code, "display_name": code, "section": "Parameters - A Page", **kw}
    return [
        {"name": "Corner Pin TOP", "family": "TOP", "summary": "Pins corners.",
         "parameters": [par("pinp1", description="old"), par("resmenu"),
                        par("color", default=None), par("colorr", default=1.0),
                        par("level", type="float", default=1.0),
                        par("level", type="float", default=1.0),     # exact copy
                        par("text")],
         "build_instructions": {"menu_parameters": {"x": 1}, "avoid": []}},
        {"name": "Constant TOP", "family": "TOP", "summary": "A colour.",
         "parameters": [par("multrgbbyalpha", description="Multiply RGB by alpha.")]},
        {"name": "Layer TOP", "family": "TOP", "summary": "Layers.", "python_class": None,
         "parameters": [par("a")], "build_token": None},
        {"name": "Layer Mix TOP", "family": "TOP", "summary": "Mixes layers.",
         "parameters": []},
        {"name": "Font SOP", "family": "SOP", "summary": "Makes text.",
         "python_class": "fontSOP_Class", "parameters": [par("text")]},
        {"name": "Text SOP", "family": "SOP", "summary": "Text.", "parameters": []},
        {"name": "wrnchAI CHOP", "family": "CHOP", "summary": "Gone.", "parameters": []},
        {"name": "FreeD CHOP", "family": "CHOP", "summary": "Tracking.",
         "python_class": "freedCHOP_Class", "parameters": [par("port")]},
    ]


def _data() -> dict:
    rec = {"code": "premultrgbbyalpha", "display_name": "Pre-Multiply RGB by Alpha",
           "type": "toggle", "default": True}
    return {
        "td_build": BUILD,
        "operators": {
            "Corner Pin TOP": {
                "family": "TOP", "td_type": "cornerpinTOP",
                "remove_unreal": ["pinp1"], "remove_buttons": ["resmenu"],
                "add": [{"code": "pintoplefty", "display_name": "Pin Top Left",
                         "type": "float", "default": 0.0}],
                "groups": {"color": ["colorr", "colorg", "colorb"]},
                "group_records": [{"code": "colorg", "display_name": "Color", "type": "float",
                                   "default": 1.0}],
                "types": {"text": "string"},
                "former_names": {"brightness": "level"},
                "limits": {"level": [0, 1]},
                "drop_menu_block": True},
            "Constant TOP": {"family": "TOP", "td_type": "constantTOP",
                             "rename": {"multrgbbyalpha": rec}},
        },
        "lifecycle": {
            "wrnchAI CHOP": {"family": "CHOP", "lifecycle": "retired"},
            "FreeD CHOP": {"family": "CHOP", "lifecycle": "renamed",
                           "successor": "FreeD In CHOP"},
            "Layer TOP": {"family": "TOP", "lifecycle": "replaced",
                          "successor": "Layer Mix TOP"},
            "Font SOP": {"family": "SOP", "lifecycle": "deprecated", "successor": "Text SOP"},
        },
        "new_operators": {
            "FreeD In CHOP": {"family": "CHOP", "td_type": "freedinCHOP",
                              "build_token": "CHOP:freedin", "help_key": "freedCHOP",
                              "formerly": "FreeD CHOP", "docked": [],
                              "parameters": [{"code": "port", "type": "int", "default": 40000,
                                              "max": 65535}]},
        },
    }


MEASURED = {"Corner Pin TOP": {"pintoplefty", "colorr", "colorg", "level", "text"}}


def _help_desc(td_type, code):
    return {("cornerpinTOP", "pintoplefty"): "Top left pin.",
            ("freedCHOP", "port"): "The port."}.get((td_type, code))


# The operators the census lists, as (family, name): wrnchAI CHOP is retired.
CENSUS = {("TOP", "Corner Pin TOP"), ("TOP", "Constant TOP"), ("TOP", "Layer Mix TOP"),
          ("SOP", "Text SOP"), ("CHOP", "FreeD In CHOP")}


def _in_census(fam, name):
    return (fam, name) in CENSUS


def _apply(ops, data=None, measured=MEASURED, in_census=_in_census):
    return K.apply(ops, data or _data(), measured, param_description=_help_desc,
                   summary=lambda page: "The FreeD CHOP reads tracking." if page else None,
                   page_of=lambda fam, name: "FreeD_In_CHOP" if name == "FreeD In CHOP" else None,
                   in_census=in_census)


def _by(ops):
    return {o["name"]: o for o in ops}


def _codes(o):
    return [p["code"] for p in o["parameters"]]


def test_every_edit_lands():
    ops = _registry()
    counts, retired = _apply(ops)
    b = _by(ops)
    cp = b["Corner Pin TOP"]
    assert "pinp1" not in _codes(cp) and "resmenu" not in _codes(cp)
    assert _codes(cp).count("level") == 1, "exact copies are dropped"
    added = next(p for p in cp["parameters"] if p["code"] == "pintoplefty")
    assert added["description"] == "Top left pin.", "descriptions come from the installed help"
    color = next(p for p in cp["parameters"] if p["code"] == "color")
    assert color["tuple_group"] is True and color["tuple_components"] == ["colorr", "colorg", "colorb"]
    assert "colorg" in _codes(cp)
    assert next(p for p in cp["parameters"] if p["code"] == "text")["type"] == "string"
    lvl = next(p for p in cp["parameters"] if p["code"] == "level")
    assert (lvl["min"], lvl["max"]) == (0, 1)
    assert lvl["former_names"] == ["brightness"] and counts["former_names"] == 1
    assert "menu_parameters" not in cp["build_instructions"] and "avoid" in cp["build_instructions"]
    ren = next(p for p in b["Constant TOP"]["parameters"])
    assert ren["code"] == "premultrgbbyalpha" and ren["type"] == "toggle"
    assert ren["description"] == "Multiply RGB by alpha.", "a rename keeps the old description"
    assert retired == {("CHOP", "wrnchAI CHOP")} and "wrnchAI CHOP" not in b
    assert counts["unreal"] == counts["buttons"] == counts["renames"] == counts["added"] == 1
    assert counts["duplicates"] == 1 and counts["limits"] == 1 and counts["menu_blocks"] == 1


def test_lifecycle_pointers_and_deprecated():
    ops = _registry()
    _apply(ops)
    b = _by(ops)
    fd, lay, font = b["FreeD CHOP"], b["Layer TOP"], b["Font SOP"]
    assert (fd["lifecycle"], fd["successor"]) == ("renamed", "FreeD In CHOP")
    assert fd["parameters"] == [] and fd["python_class"] is None, "a pointer keeps no parameters"
    assert fd["summary"] == ("FreeD CHOP was renamed to FreeD In CHOP and cannot be created "
                             "in TouchDesigner 2025.33070. Use FreeD In CHOP.")
    assert lay["summary"] == "Layer TOP no longer exists in TouchDesigner 2025.33070. Use Layer Mix TOP."
    assert "renamed" not in lay["summary"], "only claim a rename the operator's own text makes"
    assert font["lifecycle"] == "deprecated" and _codes(font) == ["text"]
    assert font["summary"].startswith("Deprecated: Font SOP cannot be created in "
                                      "TouchDesigner 2025.33070; use Text SOP instead. ")
    assert font["summary"].endswith("Makes text.")
    assert "32820" not in json.dumps(ops)


def test_new_operator_record():
    ops = _registry()
    _apply(ops)
    n = _by(ops)["FreeD In CHOP"]
    assert n["summary"] == "Formerly named FreeD CHOP. The FreeD CHOP reads tracking."
    assert n["build_token"] == "CHOP:freedin" and n["python_class"] == "freedinCHOP_Class"
    assert n["parameters"][0]["description"] == "The port.", "help read under the old type"
    assert n["parameters"][0]["max"] == 65535 and "min" not in n["parameters"][0]


def test_idempotent():
    ops = _registry()
    _apply(ops)
    once = copy.deepcopy(ops)
    counts, _ = _apply(ops)
    assert ops == once
    assert not any(counts.values()), counts


def test_never_retires_an_operator_the_census_lists():
    """Ticket 66: a `retired` entry deletes the operator's whole record. If the
    census still lists it, the entry is wrong (or the census is of another
    build): refuse, and delete nothing."""
    ops = _registry()
    before = copy.deepcopy(ops)
    with pytest.raises(K.CorrectionError, match="wrnchAI CHOP.*census still lists it"):
        _apply(ops, in_census=lambda fam, name: (fam, name) in CENSUS | {("CHOP", "wrnchAI CHOP")})
    assert ops == before, "nothing applied before the refusal"


def test_a_retired_entry_with_no_record_is_still_checked():
    data = _data()
    data["lifecycle"]["Ghost TOP"] = {"family": "TOP", "lifecycle": "retired"}
    with pytest.raises(K.CorrectionError, match="Ghost TOP"):
        _apply(_registry(), data, in_census=lambda fam, name: name == "Ghost TOP")


def test_a_rename_onto_an_existing_record_keeps_the_description():
    """Ticket 66: when the registry has both the old and the real name, the old
    record goes; its description must move to the real one (as it does when
    only the old name is there)."""
    ops = _registry()
    _by(ops)["Constant TOP"]["parameters"].append(
        {"code": "premultrgbbyalpha", "display_name": "Pre-Multiply RGB by Alpha"})
    counts, _ = _apply(ops)
    params = _by(ops)["Constant TOP"]["parameters"]
    assert _codes(_by(ops)["Constant TOP"]) == ["premultrgbbyalpha"]
    assert params[0]["description"] == "Multiply RGB by alpha."
    assert counts["renames"] == 1


def test_a_rename_onto_a_described_record_keeps_its_own_description():
    ops = _registry()
    _by(ops)["Constant TOP"]["parameters"].append(
        {"code": "premultrgbbyalpha", "description": "Its own words."})
    _apply(ops)
    assert _by(ops)["Constant TOP"]["parameters"][0]["description"] == "Its own words."


def test_never_removes_a_measured_name():
    data = _data()
    data["operators"]["Corner Pin TOP"]["remove_unreal"].append("level")
    with pytest.raises(K.CorrectionError, match="measurement lists as real"):
        _apply(_registry(), data)


@pytest.mark.parametrize("mutate, match", [
    (lambda d: d["operators"].__setitem__("Nope TOP", {"family": "TOP"}), "Nope TOP"),
    (lambda d: d["operators"]["Constant TOP"]["rename"].__setitem__(
        "gone", {"code": "alsogone"}), "neither name"),
    (lambda d: d["operators"]["Corner Pin TOP"]["types"].__setitem__("ghost", "string"),
     "ghost"),
    (lambda d: d["operators"]["Corner Pin TOP"]["limits"].__setitem__("ghost", [0, 1]),
     "ghost"),
    (lambda d: d["operators"]["Corner Pin TOP"]["groups"].__setitem__("ghost", ["ghostx"]),
     "group ghost"),
    (lambda d: d["operators"]["Corner Pin TOP"]["groups"].__setitem__("color", []),
     "no members"),
    (lambda d: d["operators"]["Corner Pin TOP"]["groups"].__setitem__("level", ["colorr"]),
     "is itself a parameter"),
    (lambda d: d["operators"]["Corner Pin TOP"]["former_names"].__setitem__("old", "ghost"),
     "former name old -> ghost"),
    (lambda d: d["operators"]["Corner Pin TOP"]["former_names"].__setitem__("text", "level"),
     "text still is a parameter"),
    (lambda d: d["lifecycle"].__setitem__("Nope POP", {"family": "POP",
                                                        "lifecycle": "deprecated"}), "Nope POP"),
    (lambda d: d["lifecycle"]["Layer TOP"].__setitem__("successor", "Nope TOP"), "successor"),
])
def test_a_correction_that_no_longer_fits_raises(mutate, match):
    data = _data()
    mutate(data)
    with pytest.raises(K.CorrectionError, match=match):
        _apply(_registry(), data)


def test_new_operator_without_a_summary_raises():
    with pytest.raises(K.CorrectionError, match="no summary"):
        K.apply(_registry(), _data(), MEASURED, param_description=_help_desc,
                summary=lambda page: None, page_of=lambda fam, name: "FreeD_In_CHOP",
                in_census=_in_census)


def test_summary_from_html_takes_the_summary_section():
    page = ('<h2><span class="mw-headline" id="Summary">Summary</span></h2>'
            '<p>The <a href="x">Text POP</a> makes &amp; draws.</p><table><tr><td>t</td></tr>'
            '</table><h2><span class="mw-headline" id="Parameters">P</span></h2><p>no</p>')
    assert K.summary_from_html(page) == "The Text POP makes & draws. t"
    assert K.summary_from_html("<p>no summary</p>") is None


def test_installed_help_reads_both_help_files_and_experimental_pages(tmp_path):
    cfg = tmp_path / "TD" / "Config"
    cfg.mkdir(parents=True)
    (cfg / "TDParameterHelp.json").write_text(json.dumps({"help": {"CHOPs": {
        "freedCHOP": {"parameters": {"port": {"summary": "Port."}}}}}}), encoding="utf-8")
    (cfg / "TDParameterHelpExperimental.json").write_text(json.dumps({"help": {"POPs": {
        "Experimental:scriptPOP": {"parameters": {"callbacks": {"summary": "Cb."}}}}}}),
        encoding="utf-8")
    off = tmp_path / "help"
    off.mkdir()
    (off / "Experimental-GlTF_In_COMP.htm").write_text(
        '<span class="mw-headline" id="Summary">S</span></h2><p>Imports glTF.</p><h2>',
        encoding="utf-8")
    h = K.InstalledHelp(tmp_path / "TD", off)
    assert h.param_description("freedCHOP", "port") == "Port."
    assert h.param_description("scriptPOP", "callbacks") == "Cb."
    assert h.param_description("scriptPOP", "nothing") is None
    assert h.summary("GlTF_In_COMP") == "Imports glTF."


def test_installed_help_missing_raises(tmp_path):
    with pytest.raises(K.CorrectionError, match="TDParameterHelp.json"):
        K.InstalledHelp(tmp_path, tmp_path)


# --- the tracked data ---------------------------------------------------------

DATA, MEAS = K.load(TRACKED)


def test_tracked_data_matches_the_owner_ruling():
    life = DATA["lifecycle"]
    by = {}
    for name, v in life.items():
        by.setdefault(v["lifecycle"], set()).add(name)
    assert by["retired"] == {"wrnchAI CHOP", "Build a List COMP", "Impulse Force COMP",
                             "Line Thick POP"}
    assert by["renamed"] == {"FreeD CHOP", "Stype CHOP", "Force POP", "Simple Render TOP"}
    assert {n: life[n]["successor"] for n in by["replaced"]} == {
        "CUDA TOP": "CPlusPlus TOP", "GLSL Create POP": "GLSL Advanced POP",
        "Layer TOP": "Layer Mix TOP"}
    assert len(by["deprecated"]) == 12
    new = DATA["new_operators"]
    assert len(new) == 15          # 10 approved on 16 Dec, 5 new in 2025.33550 (7b, 19 Dec)
    assert {new["FreeD In CHOP"]["formerly"], new["Stype In CHOP"]["formerly"]} == \
        {"FreeD CHOP", "Stype CHOP"}
    # The create token TouchDesigner 2025.33550 itself writes (saved, expanded).
    assert {n: new[n]["build_token"] for n in ("Color Mix POP", "Delaunay POP",
                                               "Time Filter POP", "Nuitrack CHOP",
                                               "Nuitrack TOP")} == {
        "Color Mix POP": "POP:colormix", "Delaunay POP": "POP:delaunay",
        "Time Filter POP": "POP:timefilter", "Nuitrack CHOP": "CHOP:nuitrack",
        "Nuitrack TOP": "TOP:nuitrack"}


def test_tracked_data_sizes_are_the_approved_ones():
    ops = DATA["operators"].values()

    def total(key):
        return sum(len(o.get(key, [])) for o in ops)
    assert total("remove_unreal") == 150          # edit 1
    assert total("rename") == 31                  # edit 2
    # edit 3: the approved list has 1,407 groups. 54 are parameters of their own and
    # Divide SOP `angle` is grouped by enrich_tuplets already: not marked here.
    assert total("groups") == 1352
    assert total("group_records") == 3131
    # edit 4, and edit 15: the 38 parameters 2025.33550 added on operators the KB
    # lists (not hidden; the other 2 of the 40 are on glTF Out COMP, a new
    # operator), the records of their 6 groups, and quadreprojop (edit 16)
    assert total("add") == 1516 + 38 + 6 + 1
    # edit 9: pathsop, and 39 more; edit 16: Camera COMP quadreprojsop
    assert total("remove_renamed") == 14 + 39 + 1
    assert total("remove_buttons") == 290         # edit 10
    assert total("types") == 170                  # edit 11
    # edit 13: the measured hard limits on parameters the KB lists (2025.33550
    # also measured Annotate, Button and Slider COMP); the new operators carry
    # their own.
    assert total("limits") == 1866
    assert sum(1 for o in ops if o.get("drop_menu_block")) == 4     # edit 14
    assert total("update") == 4                   # edit 17
    # edit 18; two fewer since typeface on Text TOP and Text COMP is a machine menu
    assert total("menus") == 4885 - 2
    assert total("text_menus") == 3
    assert sum(len(w) for o in ops for w in o.get("former_words", {}).values()) == 11  # edit 19
    # edit 20 (ticket 158): 25 defaults the KB had otherwise, 18 off TouchDesigner's own list
    assert total("defaults") == 25 + 18


def test_tracked_data_carries_no_derivative_prose():
    text = K.data_path(TRACKED).read_text(encoding="utf-8")
    assert '"description"' not in text and '"summary"' not in text
    for o in DATA["operators"].values():
        for key in ("remove_unreal", "remove_buttons", "remove_renamed"):
            assert all(isinstance(c, str) and " " not in c for c in o.get(key, []))


def test_tracked_removals_are_never_measured_names():
    for name, o in DATA["operators"].items():
        for key in ("remove_unreal", "remove_buttons", "remove_renamed"):
            assert not set(o.get(key, [])) & MEAS.get(name, set()), (name, key)


@pytest.mark.parametrize("op, old, new", [
    ("Extrude POP", "inset", "taper"), ("Layout TOP", "maxrows", "numrows"),
    ("Movie File Out TOP", "preset", "qualitymode"),
    ("PBR MAT", "metalnessmapfilter", "metallicmapfilter")])
def test_a_renamed_parameter_goes_under_its_old_name_only(op, old, new):
    """TouchDesigner answers to the old name with the new one (checked live), so
    the KB lists the new one alone."""
    assert old in DATA["operators"][op]["remove_renamed"]
    assert new in MEAS[op] and old not in MEAS[op]
    assert new not in DATA["operators"][op]["remove_renamed"]
    assert DATA["operators"][op]["former_names"][old] == new


def test_tracked_former_names_lead_from_a_removed_name_to_a_real_one():
    pairs = [(op, old, new) for op, o in DATA["operators"].items()
             for old, new in o.get("former_names", {}).items()]
    assert len(pairs) == 99 + 1     # + Camera COMP quadreprojsop (2025.33550)
    for op, old, new in pairs:
        o = DATA["operators"][op]
        assert new in MEAS[op] and old not in MEAS[op], (op, old, new)
        dropped = o.get("remove_unreal", []) + o.get("remove_renamed", []) + list(o.get("rename", {}))
        assert old in dropped, (op, old)
        if old in o.get("rename", {}):      # TouchDesigner agrees with edit 2
            assert o["rename"][old]["code"] == new, (op, old)


def test_start_and_end_angles_are_members_of_their_group():
    for op, group in (("Circle POP", "angle"), ("Torus SOP", "angleu"),
                      ("Circle TOP", "arcangle"), ("Bone COMP", "xrange")):
        o = DATA["operators"][op]
        members = [f"begin{group}", f"end{group}"]
        assert o["groups"][group] == members and set(members) <= MEAS[op]
        assert set(members) <= {r["code"] for r in o["group_records"]}


def test_tracked_limits_are_hard_only_and_well_formed():
    for o in DATA["operators"].values():
        for code, lim in o.get("limits", {}).items():
            assert len(lim) == 2 and any(v is not None for v in lim), code


def test_what_2025_33550_changed_is_in():
    """Edits 15 to 17, measured on 2025.33550 against 2025.33070 (18 Dec 2026)."""
    ops = DATA["operators"]
    added = {n: {r["code"] for r in o.get("add", [])} for n, o in ops.items()}
    assert {"raydir", "raydirx", "raydiry", "raydirz", "hwraytracing"} <= added["Delete POP"]
    assert {"t", "tx", "r", "p", "scale", "splatformat", "xord"} <= added["Point File In POP"]
    assert {"maxqueued", "maxthreads"} <= added["Web Server DAT"]
    assert "legacyorient" in added["Sphere POP"] and "sizefrom" in added["Audio Spectrum CHOP"]
    raydir = next(r for r in ops["Delete POP"]["add"] if r["code"] == "raydir")
    assert raydir["tuple_group"] and raydir["tuple_components"] == ["raydirx", "raydiry", "raydirz"]
    # renamed: the new name listed, the old one recorded as still accepted
    cam = ops["Camera COMP"]
    assert "quadreprojsop" in cam["remove_renamed"] and "quadreprojop" in added["Camera COMP"]
    assert cam["former_names"]["quadreprojsop"] == "quadreprojop"
    meshmode = next(p for p in DATA["new_operators"]["glTF Out COMP"]["parameters"]
                    if p["code"] == "meshmode")
    assert meshmode["former_names"] == ["netmode"]
    assert ops["Video Device Out TOP"]["update"] == {"colorspace": {"default": "rec709"},
                                                     "hdrmetadata": {"default": True}}
    assert ops["Blob Track CHOP"]["update"]["searchmode"] == {"default": "all", "type": "menu"}
    # A record of edit 15 says it was read on 2025.33550; the 16 Dec records keep
    # their own mark (what 2025.33550 changed on them is edit 17).
    for rec in ops["Delete POP"]["add"] + ops["Web Server DAT"]["add"]:
        if rec["code"] in {"raydir", "raydirx", "raydiry", "raydirz", "hwraytracing",
                           "maxqueued", "maxthreads"}:
            assert rec["source"] == "live_33550", rec


def test_every_listed_menu_takes_touchdesigners_words():
    """Edit 18. The 73 lists the 16 Dec corrections left from the older capture
    (all equal to it word for word) now come from the measurement."""
    ops = DATA["operators"]
    assert ops["Count CHOP"]["menus"]["output"][0][-1] == "zigzag"
    normal = ops["Circle POP"]["menus"]["normal"][0]
    assert "point" in normal and "vert" in normal and "pointNormals" not in normal
    assert "luminance" in ops["Math Combine POP"]["menus"]["comb0oper"][0]
    assert "compsub" not in ops["Math Combine POP"]["menus"]["comb0oper"][0]
    assert ops["MIDI In CHOP"]["menus"]["resamplemode"][0] == ["even", "preservetimesteps"]
    assert "deltacast" not in ops["ST2110 Device CHOP"]["menus"]["driver"][0]
    assert ops["Blob Track CHOP"]["menus"]["searchmode"][0] == ["all", "consecutive"]
    for name, o in ops.items():
        for key in ("menus", "text_menus"):
            for code, (words, labels) in o.get(key, {}).items():
                assert words and len(words) == len(labels), (name, code)
                assert code in MEAS[name], (name, code)


def test_old_menu_words_lead_to_listed_ones():
    """Edit 19, tried live on 2025.33550: TouchDesigner still takes these and
    sets the word shown; an unknown word would set the first entry instead."""
    ops = DATA["operators"]
    assert ops["MIDI In CHOP"]["former_words"] == {"resamplemode": {"preserveduty": "preservetimesteps"}}
    assert ops["Circle POP"]["former_words"]["texture"] == {"pointNormals": "point",
                                                            "vertNormals": "vert"}
    assert ops["Render TOP"]["former_words"]["antialias"]["aa16high"] == "aa16"
    for name, o in ops.items():
        for code, pairs in o.get("former_words", {}).items():
            words = o["menus"][code][0]
            assert all(old not in words and new in words for old, new in pairs.items())
    assert "Math POP" not in {n for n, o in ops.items() if o.get("former_words")}, \
        "compsub and compdiv are gone: TouchDesigner sets the first entry for them"


def _menu_data():
    d = _data()
    cp = d["operators"]["Corner Pin TOP"]
    cp["menus"] = {"level": [["a", "b"], ["A", "B"]]}
    cp["defaults"] = {"level": "a"}         # a number until now, with the default 1.0
    return d


def _menu_registry(**level):
    ops = _registry()
    for p in _by(ops)["Corner Pin TOP"]["parameters"]:
        if p["code"] == "level":
            p.update(level)
    return ops


def test_menus_take_the_measured_words_and_make_a_menu():
    ops = _menu_registry(menuNames=["b", "x"], menuLabels=["B", "X"])
    counts, _ = _apply(ops, _menu_data())
    lvl = next(p for p in _by(ops)["Corner Pin TOP"]["parameters"] if p["code"] == "level")
    assert (lvl["menuNames"], lvl["menuLabels"], lvl["type"]) == (["a", "b"], ["A", "B"], "menu")
    assert counts["menu_words"] == 1 and counts["typed_menu"] == 1


def test_update_and_old_words_land():
    d = _menu_data()
    cp = d["operators"]["Corner Pin TOP"]
    cp["update"] = {"text": {"default": "hello", "page": "Text", "section": "Parameters - Text Page"}}
    cp["former_words"] = {"level": {"old": "a"}}
    ops = _registry()
    counts, _ = _apply(ops, d)
    b = {p["code"]: p for p in _by(ops)["Corner Pin TOP"]["parameters"]}
    assert (b["text"]["default"], b["text"]["page"]) == ("hello", "Text") and counts["updated"] == 1
    assert b["level"]["former_words"] == {"old": "a"} and counts["former_words"] == 1
    d["operators"]["Corner Pin TOP"]["former_words"] = {"level": {"a": "b"}}
    with pytest.raises(K.CorrectionError, match="old menu words"):
        _apply(_registry(), d)


@pytest.mark.parametrize("level, why", [
    ({"menuNames": ["a", "b"], "menuLabels": ["A", "other"]}, None),   # apply fixes labels
    ({}, None),                                                        # apply fills it
])
def test_apply_leaves_every_listed_menu_as_measured(level, why):
    ops = _menu_registry(**level)
    _apply(ops, _menu_data())
    assert K.check_menus(ops, _menu_data(), MEASURED) == []


@pytest.mark.parametrize("change, finding", [
    (lambda p: p.update(menuNames=["b", "a"]), "other words or labels"),      # order counts
    (lambda p: p.update(menuLabels=["A", "Bee"]), "other words or labels"),
    (lambda p: [p.pop("menuNames"), p.pop("menuLabels")], "lacks the words"),
])
def test_the_build_check_fails_on_a_menu_that_is_not_the_measured_one(change, finding):
    """Item 4 of ticket 52: a listed menu that differs from the measurement fails
    the build (apply raises CorrectionError; build_kb stops with REFUSED)."""
    ops = _menu_registry()
    _apply(ops, _menu_data())
    lvl = next(p for p in _by(ops)["Corner Pin TOP"]["parameters"] if p["code"] == "level")
    change(lvl)
    found = K.check_menus(ops, _menu_data(), MEASURED)
    assert len(found) == 1 and finding in found[0] and "Corner Pin TOP.level" in found[0]


def test_a_measured_operator_may_not_list_words_touchdesigner_did_not_offer():
    ops = _registry()
    text = next(p for p in _by(ops)["Corner Pin TOP"]["parameters"] if p["code"] == "text")
    text["menuNames"], text["menuLabels"] = ["old"], ["Old"]
    with pytest.raises(K.CorrectionError, match=r"Corner Pin TOP.text lists words TouchDesigner "
                                                r"did not offer"):
        _apply(ops)
    # an operator the measurement does not cover (kept old ones) is not checked
    font = next(p for p in _by(_registry())["Font SOP"]["parameters"])
    assert K.check_menus([{"name": "Font SOP", "parameters": [dict(font, menuNames=["x"])]}],
                         _data(), MEASURED) == []


@pytest.mark.parametrize("default, defaults, finding", [
    ("b", {}, None),
    ("gone", {}, "Corner Pin TOP.level has the default 'gone'"),
    ("gone", {"level": "b"}, None),                 # edit 20 puts the measured one in
    ("auto", {"level": "auto"}, None),              # TouchDesigner's own, not on its list
    (0, {}, "Corner Pin TOP.level has the default 0"),
    (None, {}, None),                               # none known: nothing wrong is said
])
def test_a_menus_default_is_one_of_its_words(default, defaults, finding):
    """Ticket 158: a menu took the measured words and kept a default that was not among them."""
    d = _menu_data()
    d["operators"]["Corner Pin TOP"]["defaults"] = defaults
    ops = _menu_registry(default=default)
    if finding:
        with pytest.raises(K.CorrectionError, match=finding):
            _apply(ops, d)
        return
    _apply(ops, d)
    lvl = next(p for p in _by(ops)["Corner Pin TOP"]["parameters"] if p["code"] == "level")
    assert lvl["default"] == defaults.get("level", default)


def test_the_default_check_covers_every_operator_and_no_other_type():
    """A kept old operator and a new one too. A text menu holds any text, a menu TouchDesigner
    fills from the machine keeps no default, and a new operator's own record is measured."""
    menu = {"code": "m", "type": "menu", "menuNames": ["a"], "menuLabels": ["A"], "default": "x"}
    d = _data()
    d["new_operators"]["FreeD In CHOP"]["parameters"].append(dict(menu, code="own"))

    def found(name, **kw):
        return K.check_defaults([{"name": name, "parameters": [dict(menu, **kw)]}], d)
    assert len(found("Font SOP")) == 1 and len(found("FreeD In CHOP")) == 1
    assert found("FreeD In CHOP", code="own") == []
    assert len(found("FreeD In CHOP", code="own", default="y")) == 1    # not the measured one
    assert found("Font SOP", type="string") == []
    assert found("Font SOP", machine_menu=True) == []


def test_measured_defaults_land_and_must_fit():
    d = _data()
    d["operators"]["Corner Pin TOP"]["defaults"] = {"level": 0.5, "text": ""}
    ops = _registry()
    counts, _ = _apply(ops, d)
    b = {p["code"]: p for p in _by(ops)["Corner Pin TOP"]["parameters"]}
    assert (b["level"]["default"], b["text"]["default"], counts["defaults"]) == (0.5, "", 2)
    assert _apply(ops, d)[0]["defaults"] == 0
    d["operators"]["Corner Pin TOP"]["defaults"] = {"nosuch": 1}
    with pytest.raises(K.CorrectionError, match="default for nosuch: not in the registry"):
        _apply(_registry(), d)


# Edit 20: (operator, parameter): the default the KB had from the capture of December 2025
# (TouchDesigner 2025.31760), and what 2025.33070 and 2025.33550 both declare.
WAS_DECLARED = {
    ("SOP to POP", "polygons"): ("ignore", "fiveandmoretoclosedlinestrip"),
    ("Circle POP", "normal"): ("pointNormals", "point"),
    ("Circle POP", "texture"): ("pointNormals", "point"),
    ("Ouster TOP", "pulseinpolarity"): ("activelow", "activehigh"),
    ("Ouster TOP", "pulseoutpolarity"): ("activelow", "activehigh"),
    ("Screen Grab TOP", "format"): ("rgba8fixed", "useinput"),
    ("Topology POP", "primattrclass"): ("vertex", "primitive"),
    **{(f"{op} POP", "matattr0qualifier"): ("none", "transformMatrix")
       for op in ("Attribute", "GLSL", "GLSL Advanced", "GLSL Copy")}}


@pytest.mark.parametrize("name, code", WAS_DECLARED)
def test_the_defaults_of_the_older_capture_are_corrected(name, code):
    was, declared = WAS_DECLARED[name, code]
    o = DATA["operators"][name]
    assert o["defaults"][code] == declared != was
    assert declared in o["menus"][code][0]


def test_tracked_defaults_are_of_real_parameters_and_no_machine_values():
    import machine_menus as M
    for name, o in DATA["operators"].items():
        for code, value in o.get("defaults", {}).items():
            assert code in MEAS[name], (name, code)
            assert not M.machine_shape(value), (name, code)
            words = o.get("menus", {}).get(code, [[]])[0]
            assert not M.is_machine_menu({"code": code, "menuNames": words}), (name, code)


def test_missing_corrections_say_so():
    with pytest.raises(K.CorrectionError, match="no KB corrections for TouchDesigner"):
        K.load("099.2025.1")


_CENSUS = json.loads((REPO / "eval" / "ground_truth" / "td_census.json").read_text(encoding="utf-8"))
_INSTALL = Path(_CENSUS.get("td_install_root") or "/nonexistent")


@pytest.mark.skipif(not (_INSTALL / "Config" / "TDParameterHelp.json").is_file(),
                    reason="needs the installed TouchDesigner the census was captured on")
def test_installed_help_has_a_summary_for_every_new_operator():
    h = K.InstalledHelp(_INSTALL, Path(_CENSUS["offline_help_root"]))
    types_doc = json.loads((REPO / "eval" / "ground_truth" / "operator_types.json")
                           .read_text(encoding="utf-8"))
    pages = {e["td_create"]: e["name"] for es in types_doc["operators"].values() for e in es}
    for name, n in DATA["new_operators"].items():
        assert h.summary(pages[n["td_type"]]), name


# --- the search chunks --------------------------------------------------------

def test_chunks_name_the_lifecycle_and_hard_limits():
    import ingest_operators

    class _Idn:
        operators = [
            {"name": "Font SOP", "family": "SOP", "summary": "Deprecated: Font SOP cannot "
             "be created in TouchDesigner 2025.33070; use Text SOP instead. Makes text.",
             "lifecycle": "deprecated", "successor": "Text SOP",
             "parameters": [{"code": "fontsize", "display_name": "Size", "type": "float",
                             "default": 1.0, "page": "Font", "min": 0}]},
            {"name": "Level TOP", "family": "TOP", "summary": "Levels.",
             "parameters": [{"code": "opacity", "display_name": "Opacity", "type": "float",
                             "default": 1.0, "page": "Post", "min": 0, "max": 1},
                            {"code": "gain", "display_name": "Gain", "type": "float",
                             "default": 1.0, "page": "Post", "max": 10,
                             "former_names": ["boost"]}]},
        ]

        def identity_meta(self, o):
            return {"name": o["name"], "family": o["family"]}

    rows = {(r["meta"]["name"], r["chunk_type"]): r for r in ingest_operators.build(_Idn())}
    font = rows[("Font SOP", "parameter_group")]
    assert font["text"].startswith("Font SOP (SOP operator, deprecated, use Text SOP) 'Font'")
    assert "fontsize (Size, 1.0) [>=0]" in font["text"]
    assert font["meta"]["lifecycle"] == "deprecated"
    assert "Deprecated: Font SOP cannot be created" in rows[("Font SOP", "operator_overview")]["text"]
    level = rows[("Level TOP", "parameter_group")]["text"]
    assert "opacity (Opacity, 1.0) [0..1]" in level and "gain (Gain, 1.0, formerly boost) [<=10]" in level
    assert "Level TOP (TOP operator) 'Post'" in level


def test_a_real_group_member_the_registry_lacks_raises():
    measured = {"Corner Pin TOP": MEASURED["Corner Pin TOP"] | {"colorb"}}
    with pytest.raises(K.CorrectionError, match=r"members \['colorb'\] are real"):
        _apply(_registry(), measured=measured)


def test_members_injected_from_the_older_capture_go_when_the_build_names_others():
    """enrich_tuplets reads the July capture, where Rectangle POP `size` was
    sizex / sizey; 2025.33070 has sizeu / sizev. The rebuild must not add the
    old pair beside the new one -- but a member the measurement lists stays."""
    def registry():
        ops = _registry()
        cp = _by(ops)["Corner Pin TOP"]
        color = next(p for p in cp["parameters"] if p["code"] == "color")
        color.update(tuple_group=True, tuple_components=["colorx", "colorr"])
        cp["parameters"].append({"code": "colorx", "source": "ground_truth", "default": 0.0})
        return ops
    ops = registry()
    counts, _ = _apply(ops)
    codes = _codes(_by(ops)["Corner Pin TOP"])
    assert "colorx" not in codes and {"colorr", "colorg"} <= set(codes)
    assert counts["stale_members"] == 1
    ops = registry()
    _apply(ops, measured={"Corner Pin TOP": MEASURED["Corner Pin TOP"] | {"colorx"}})
    assert "colorx" in _codes(_by(ops)["Corner Pin TOP"]), "measured as real: never removed"


def test_every_tracked_record_has_its_measured_default():
    """Five group members were listed before TouchDesigner was measured and had
    no default; the generator fills those from the measurement."""
    recs = [(n, r) for n, c in DATA["operators"].items()
            for key in ("add", "group_records") for r in c.get(key, [])]
    assert not [(n, r["code"]) for n, r in recs if r.get("note") or r["source"] == "td_33070_stub"]
    assert "None Page" not in K.data_path(TRACKED).read_text(encoding="utf-8"), "a page-less record has no section"
    sizeu = next(r for n, r in recs if (n, r["code"]) == ("Rectangle POP", "sizeu"))
    assert sizeu["display_name"] == "Size" and sizeu["default"] == 1.0


def test_tracked_groups_are_touchdesigners_own():
    """The first list matched members by the start of their name: Composite TOP
    `r` (Rotate, a parameter) became a group of resolutionw / resolutionh, and
    Camera COMP `p` took in the members of five other groups."""
    g = {n: c.get("groups", {}) for n, c in DATA["operators"].items()}
    assert "r" not in g["Composite TOP"]
    assert g["Composite TOP"]["resolution"] == ["resolutionw", "resolutionh"]
    assert g["Camera COMP"]["p"] == ["px", "py", "pz"]
    assert g["Button COMP"]["resize"] == ["resizel", "resizer", "resizeb", "resizet"]
    assert g["Line POP"]["pt0pos"] == ["pt0posx", "pt0posy", "pt0posz"]
    assert "roll" not in g.get("Geometry COMP", {})
    for name, groups in g.items():
        seen = [m for members in groups.values() for m in members]
        assert len(seen) == len(set(seen)), f"{name}: a parameter belongs to one group only"
        assert not set(groups) & MEAS.get(name, set()), name
        assert all(groups.values()), name


def test_the_generator_trusts_the_list_only_for_fields_of_a_list_item():
    """Line POP has no points when it is created, so `pt0pos` cannot be measured.
    Any other group TouchDesigner does not list stops the generator."""
    import gen_corrections as G
    own = {"t": ["tx", "ty"]}
    assert G.group_members("Line POP", "t", ["tx", "ty", "tstepx"], own, ["pt"]) == ["tx", "ty"]
    pt = ["pt0posx", "pt0posy"]
    assert G.group_members("Line POP", "pt0pos", pt, own, ["attr", "pt"]) == pt
    for code, seqs in (("pt0pos", []), ("pos", ["pt"]), ("ptpos", ["pt"])):
        with pytest.raises(SystemExit, match="not a group TouchDesigner lists"):
            G.group_members("Line POP", code, pt, own, seqs)


def test_loading_the_corrections_refuses_another_installed_version(monkeypatch):
    """Every build command loads them, rebuild_graph.py on its own too."""
    import common as C
    monkeypatch.setattr(K, "InstalledHelp", lambda *a: None)
    monkeypatch.setattr(K, "installed_build", lambda root: "0.99.2025.40000")
    census = REPO / "eval" / "ground_truth" / "td_census.json"
    with pytest.raises(K.CorrectionError, match="2025.40000 is installed"):
        C.load_corrections(census)
    monkeypatch.setattr(K, "installed_build", lambda root: "0.99." + TRACKED.split(".", 1)[1])
    assert C.load_corrections(census)[0]["td_build"] == TRACKED
