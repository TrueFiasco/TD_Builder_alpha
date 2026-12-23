"""The scripts that move the KB to a new TouchDesigner build: the census
capture, the parameter measurement and the corrections generator.

HERMETIC: no TouchDesigner, no KB. The live bridge is replaced by recorded
answers; every number below is hand-made.

WHY. Moving the KB from 2025.33070 to 2025.33550 (tickets 51 and 52) found three
things these tests now hold:
- the census script printed the reason for a count change and kept it nowhere,
  and crashed after writing when --out was a relative path;
- the measurement of 16 December was made by a script nobody kept;
- the generator had no way to carry what a later build changed, and left menu
  lists from an older capture in place (73 of them, all equal to that capture).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "scripts"), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import capture_td_census as CAP  # noqa: E402
import gen_corrections as G  # noqa: E402
import measure_td_parameters as MEAS  # noqa: E402


# --- census capture --------------------------------------------------------------

def _raw(total=655, build="099.2025.33550"):
    ops = {"CHOP": [f"x{i}CHOP" for i in range(total)]}
    return {"td_build": build, "td_product": "TouchDesigner", "families_seen": ["CHOP"],
            "by_family": {"CHOP": total}, "total_operators": total, "operators": ops,
            "inherits": {n: ["CHOP", "OP"] for n in ops["CHOP"]}, "malformed": [],
            "offline_help_root": "/help", "offline_help_root_exists": True}


@pytest.mark.parametrize("expect, allow, reason, ok", [
    (650, False, None, False),          # the pin: a count change is refused
    (655, False, None, False),          # expecting it is not enough
    (655, True, None, False),           # a reason is required
    (655, True, "five new", True),
    (660, True, "five new", False),     # the capture must have the count expected
    (650, True, "five new", True),      # the older form: pin left, change allowed
])
def test_a_count_change_needs_the_flag_and_a_reason(expect, allow, reason, ok):
    problems = CAP._guard(_raw(), expect, "099.2025.33550", allow, reason, pinned_total=650)
    assert (problems == []) is ok, problems


def test_the_snapshot_records_the_change_and_its_reason():
    """Against the pinned count (CAP.EXPECTED_TOTAL); the reason used to be
    printed and kept nowhere."""
    pinned = CAP.EXPECTED_TOTAL
    snap = CAP.build_snapshot(_raw(total=pinned + 5, build="099.2025.40000"),
                              "  five new operators ")
    assert snap["count_change"] == {
        "from_total": pinned, "from_build": CAP.EXPECTED_BUILD, "to_total": pinned + 5,
        "to_build": "099.2025.40000", "reason": "five new operators"}
    assert "count_change" not in CAP.build_snapshot(_raw(total=pinned)), "no change, no record"


def test_a_relative_out_path_is_written_and_reported(tmp_path, monkeypatch, capsys):
    """It used to write the file and then fail printing a relative path."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CAP, "_exec_in_td", lambda script: _raw(total=CAP.EXPECTED_TOTAL,
                                                                build=CAP.EXPECTED_BUILD))
    monkeypatch.setattr(sys, "argv", ["capture_td_census.py", "--out", "sub/census.json"])
    assert CAP.main() == 0
    written = json.loads((tmp_path / "sub" / "census.json").read_text(encoding="utf-8"))
    assert written["total_operators"] == CAP.EXPECTED_TOTAL and "count_change" not in written
    assert "census.json" in capsys.readouterr().out


# --- the measurement ---------------------------------------------------------------

def _measured(optype, family, label, pars, docked=()):
    return {"opType": optype, "family": family, "label": label, "minInputs": 0,
            "maxInputs": 1, "pages": ["A"], "docked": list(docked), "pars": pars, "seq": {}}


def test_the_measurement_is_shaped_for_the_generator():
    raw = {"noiseTOP": _measured("noiseTOP", "TOP", "Noise", {"seed": {"style": "Float"}}),
           "nvidiaflexTOP": _measured("nvidiaflexTOP", "TOP", "NVIDIA Flex", {}),
           "colormixPOP": _measured("colormixPOP", "POP", "Color Mix", {}, ["textDAT"])}
    names = {("TOP", "noisetop"): "Noise TOP", ("TOP", "nvidiaflextop"): "Nvidia Flex TOP"}
    known, new, inputs, notes = MEAS.shape(raw, names, "099.2025.33550", "2026-12-18")
    assert set(known["operators"]) == {"Noise TOP", "Nvidia Flex TOP"}, "joined on letters and digits"
    assert known["operators"]["Noise TOP"] == {"opType": "noiseTOP", "pars": {"seed": {"style": "Float"}},
                                               "seq": {}}
    assert new["colormixPOP"]["label"] == "Color Mix" and new["colormixPOP"]["docked"] == ["textDAT"]
    assert G._name(new["colormixPOP"]) == "Color Mix POP"
    assert inputs["operators"]["noiseTOP"] == [0, 1] and known["td_build"] == "099.2025.33550"
    assert notes == []


def test_the_measurement_refuses_an_output_folder_inside_the_repository(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["measure_td_parameters.py", "--out-dir", str(REPO / "x"),
                                      "--kb", "kb.json"])
    assert MEAS.main() == 1
    assert "inside the repository" in capsys.readouterr().err


# --- the generator: what a later build changed (edits 15 to 17) --------------------

def _p(style, **kw):
    return {"style": style, "tuplet": kw.pop("tuplet", None), "label": kw.pop("label", "L"),
            "page": kw.pop("page", "A"), "default": kw.pop("default", 0), "hidden": False, **kw}


def test_the_build_delta_adds_drops_and_updates():
    prev = {"deletePOP": {"keep": _p("Menu", default="a"), "old": _p("Int"),
                          "pageindex": _p("Int", default=1)}}
    meas = {"Delete POP": {"opType": "deletePOP", "pars": {
        "keep": _p("Menu", default="b"), "pageindex": _p("Int", default=2),
        "raydirx": _p("XYZW", tuplet="raydir"), "raydiry": _p("XYZW", tuplet="raydir"),
        "secret": dict(_p("Int"), hidden=True), "url": _p("Str", default="")}}}
    after = {"Delete POP": {"keep", "old"}}
    notes: list[str] = []
    d = G.build_delta(meas, prev, after, "live_33550", notes)["Delete POP"]
    assert [r["code"] for r in d["add"]] == ["raydir", "raydirx", "raydiry", "url"]
    assert d["add"][0]["tuple_components"] == ["raydirx", "raydiry"] and d["add"][0]["tuple_group"]
    assert {r["source"] for r in d["add"]} == {"live_33550"}
    assert d["remove_renamed"] == ["old"]
    assert d["update"] == {"keep": {"default": "b"}}, "pageindex is never a KB parameter"
    assert any("hidden" in n and "secret" in n for n in notes)


def test_a_changed_style_retypes_and_a_machine_value_is_left_out():
    prev = {"blobtrackCHOP": {"searchmode": _p("Int", default=0), "net": _p("Str", default="")}}
    meas = {"Blob Track CHOP": {"opType": "blobtrackCHOP", "pars": {
        "searchmode": _p("Menu", default="all"), "net": _p("Str", default="192.0.2.10")}}}
    notes: list[str] = []
    d = G.build_delta(meas, prev, {"Blob Track CHOP": {"searchmode", "net"}}, "live_x", notes)
    assert d["Blob Track CHOP"]["update"] == {"searchmode": {"default": "all", "type": "menu"}}
    assert any("machine value" in n for n in notes)


def test_menu_lists_take_fixed_menus_and_listed_text_menus_only():
    meas = {"Count CHOP": {"opType": "countCHOP", "pars": {
        "output": _p("Menu", menuNames=["off", "zigzag"], menuLabels=["Off", "Zig"]),
        "empty": _p("Menu", menuNames=[], menuLabels=[]),
        "renamefrom": _p("StrMenu", menuNames=["chan1"], menuLabels=["chan1"]),
        "scope": _p("StrMenu", menuNames=["a"], menuLabels=["A"]),
        "localaddress": _p("StrMenu", menuNames=["192.0.2.10"], menuLabels=["x"]),
        "unlisted": _p("Menu", menuNames=["a"], menuLabels=["A"])}}}
    after = {"Count CHOP": {"output", "empty", "renamefrom", "scope", "localaddress"}}
    fixed, text = G.menu_lists(meas, after, {"Count CHOP": {"scope", "localaddress"}})
    assert fixed == {"Count CHOP": {"output": [["off", "zigzag"], ["Off", "Zig"]]}}
    assert text == {"Count CHOP": {"scope": [["a"], ["A"]]}}, "machine menus keep no words"


def test_a_default_other_than_the_measured_one_is_corrected():
    """Ticket 158. Compared by value, so float32 noise is no difference. A menu TouchDesigner
    fills from the machine and a value with a machine's shape stay out of the tracked file."""
    def menu(default, words=("a", "b"), style="Menu"):
        return _p(style, default=default, menuNames=list(words), menuLabels=list(words))
    meas = {"X TOP": {"opType": "xTOP", "pars": {
        "same": menu("a"), "word": menu("b"), "off": menu("auto"), "text": menu("z", style="StrMenu"),
        "noise": _p("Float", default=0.10000000149011612), "rate": _p("Float", default=1000.0),
        "on": _p("Toggle", default=False), "one": _p("Toggle", default=True),
        "folder": _p("Folder", default="C:/somewhere"), "font": menu("b"), "none": menu("b"),
        "changed": menu("b"), "unlisted": menu("auto"), "new": menu("b")}}}
    kb = {"same": "a", "word": "a", "off": "auto", "text": "y", "noise": 0.1, "rate": 60.0,
          "on": True, "one": 1, "folder": "x", "font": "a", "none": None, "changed": "a",
          "gone": "a"}
    records = {"X TOP": [{"code": c, "default": d} for c, d in kb.items()]
               + [{"code": "new", "default": "a"}]}
    after = {"X TOP": {*kb, "new"} - {"gone"}}
    notes: list[str] = []
    out = G.measured_defaults(meas, records, after, {"X TOP": {"changed": {"default": "b"}}}, notes)
    assert out == {"X TOP": {"word": "b", "off": "auto", "text": "z", "rate": 1000.0, "on": False,
                             "new": "b"}}
    assert len(notes) == 1 and "X TOP.folder" in notes[0] and "somewhere" not in notes[0]


def _tries(*reads, start="x"):
    return {"accepted": True, "reads": reads[0],
            "tries": [{"reads": r, "start": start, "set_error": None} for r in reads]}


def test_old_menu_words_count_only_when_they_beat_the_control_word():
    meas = {"Circle POP": {"opType": "circlePOP", "pars": {
        "normal": _p("Menu", menuNames=["none", "point", "vert"])}},
        "Math POP": {"opType": "mathPOP", "pars": {"preoper": _p("Menu", menuNames=["none", "abs"])}},
        "Ouster TOP": {"opType": "ousterTOP", "pars": {"redchannel": _p("Menu", menuNames=["x"])}}}
    tried = {
        "circlePOP": {"normal": {G.CONTROL_WORD: _tries("none", "none"),
                                 "pointNormals": _tries("point", "point"),
                                 "1": _tries("point", "point")}},
        "mathPOP": {"preoper": {G.CONTROL_WORD: _tries("none", "none"),
                                "compsub": _tries("none", "none")}},
        "ousterTOP": {"redchannel": {G.CONTROL_WORD: _tries(G.CONTROL_WORD, G.CONTROL_WORD),
                                     "active": _tries("active", "active")}},
    }
    words, any_word = G.former_words(tried, meas)
    assert words == {"Circle POP": {"normal": {"pointNormals": "point"}}}
    assert any_word == {"Ouster TOP": ["redchannel"]}
    with pytest.raises(SystemExit, match="ousterTOP is not an operator the KB lists"):
        G.former_words({"ousterTOP": tried["ousterTOP"]}, {})
    with pytest.raises(SystemExit, match="no control word"):
        G.former_words({"circlePOP": {"normal": {"pointNormals": _tries("point", "point")}}}, meas)


def test_the_source_mark_names_the_measured_build():
    assert G.live_mark("099.2025.33550") == "live_33550"


# --- the palette harvest reads the census's TouchDesigner ----------------------------

def test_the_palette_harvest_follows_the_census(tmp_path, monkeypatch):
    """It used to read whichever TouchDesigner was running, or resolve_td_tool's
    unversioned folder (2025.33070 on the owner's machine) when none was, and
    stamped every entry 2025.32820."""
    import harvest_palette_components as H
    root = tmp_path / "TouchDesigner.2025.33550"
    (root / "Samples" / "Palette").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "bin" / "toeexpand.exe").write_bytes(b"")
    census = tmp_path / "td_census.json"
    census.write_text(json.dumps({"td_build": "099.2025.33550",
                                  "td_install_root": str(root)}), encoding="utf-8")
    monkeypatch.setattr(H, "CENSUS", census)
    answers = {"build": "099.2025.33550"}
    monkeypatch.setattr(H, "_td_exec", lambda script, timeout=0: {
        "success": True, "data": {"stdout": answers["build"] + "\n"}})
    assert H._samples_palette_dir() == root / "Samples" / "Palette"
    assert H._toeexpand() == root / "bin" / "toeexpand.exe"
    answers["build"] = "099.2025.33070"
    with pytest.raises(SystemExit, match="2025.33070 is running"):
        H._samples_palette_dir()

    def _down(script, timeout=0):
        raise OSError("not running")
    monkeypatch.setattr(H, "_td_exec", _down)
    assert H._samples_palette_dir() == root / "Samples" / "Palette", "offline needs no live TD"
