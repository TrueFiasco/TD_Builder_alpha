"""W7 Δ7 — hermetic end-to-end over the committed own-content fixtures.

tests/fixtures/user_components/ holds two HAND-AUTHORED expanded component dirs
(own content, deliberately NOT a Derivative palette comp — license):

  pulseglow.tox.dir — plain (non-wrapper) comp; .cparm defines a float par
      (min/max/default), a menu par (token+label pairs), a string par with an
      expression default, and a pulse; its .parm overrides Rate (4 -> 12), so
      the EFFECTIVE default must come from .parm.
  wrapglow.tox.dir  — Derivative-style wrapper (connector-less root + icon +
      same-name inner COMP); the .cparm sits on the INNER comp, which is where
      the parser must read it from.

manifest_from_tox accepts an expanded .dir directly (no TD binary, no
toecollapse), so this whole file is hermetic -> CI-blocking in both lanes.
Also covers the bridge seam: an engine-written registry entry merges with
index_authority=False (the harvest stamp drives the strict NAME-authority
wiring policy — the BUG-3 class guard).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

from kb_build import user_components as uc  # noqa: E402

FIXTURES = REPO / "tests" / "fixtures" / "user_components"


# ---------------------------------------------------------------------------
# parse_component — skeleton fidelity
# ---------------------------------------------------------------------------
def test_pulseglow_skeleton_and_effective_defaults():
    sk = uc.parse_component(FIXTURES / "pulseglow.tox.dir")
    man = sk["manifest"]
    assert man["wrapper"] is False and man["interface_path"] == "/pulseglow"
    assert [i["name"] for i in man["inputs"]] == ["in1"]
    assert [o["name"] for o in man["outputs"]] == ["out1"]
    assert sk["inner_type"] == "COMP:base" and sk["subcompname"] is None
    # interface-scoped inventory: everything under /pulseglow, NOT the comp itself
    assert sk["contained_operators"] == ["CHOP:in", "CHOP:lfo", "CHOP:out"]
    assert sk["parse_warnings"] == []

    by = {p["name"]: p for p in sk["custom_parameters"]}
    # float par: .cparm default is 4, but the saved .parm carries Rate=12 —
    # the EFFECTIVE default must be the .parm override (Δ7)
    assert by["Rate"]["default"] == 12
    assert by["Rate"]["min"] == 0.1 and by["Rate"]["max"] == 30
    assert by["Rate"]["type_class"] == "number"
    # menu par: tokens VERBATIM, in file order, with labels
    assert [m["token"] for m in by["Wavetype"]["menu"]] == ["sine", "square", "saw"]
    assert by["Wavetype"]["menu"][0]["label"] == "Sine"
    assert by["Wavetype"]["default"] == "sine"
    # string par with an expression default
    assert by["Source"]["default"] == "app.samplesFolder + '/Audio/track.wav'"
    assert by["Source"]["type_class"] == "string"
    # pulse: no default ever
    assert by["Help"]["type_class"] == "pulse" and "default" not in by["Help"]


def test_wrapglow_wrapper_pars_come_from_inner_comp():
    sk = uc.parse_component(FIXTURES / "wrapglow.tox.dir")
    man = sk["manifest"]
    assert man["wrapper"] is True
    assert man["interface_path"] == "/wrapglow/wrapglow"
    assert sk["subcompname"] == "wrapglow"
    # icon plumbing excluded from the interface-scoped inventory
    assert sk["contained_operators"] == ["TOP:in", "TOP:out", "TOP:ramp"]
    by = {p["name"]: p for p in sk["custom_parameters"]}
    assert by["Amount"]["default"] == 0.5
    assert [m["token"] for m in by["Mode"]["menu"]] == ["soft", "hard"]


def test_quotefont_parm_overrides_are_quote_aware():
    """A2 — the .parm override seam must undo TD's field quoting instead of
    committing a truncated, quote-mangled default (moviePlayer.tox 'File'
    shape: an expression-mode line whose quoted constant contains spaces used
    to commit as '"C:/Users/greg/Desktop/Media/VJ').

    quotefont.tox.dir also carries the other real-TD serialization shapes the
    Δ7 fixtures used to omit (board CM2): a multi-word QUOTED page name (A3),
    a backslash-escaped-quote default (A1), and a marker-form dynamic-menu
    tail (A4)."""
    sk = uc.parse_component(FIXTURES / "quotefont.tox.dir")
    assert sk["parse_warnings"] == []
    by = {p["name"]: p for p in sk["custom_parameters"]}

    # A2 expression-mode line: full constant, unquoted, spaces intact ...
    assert sk["interface_files"]["parm_values"]["Source"] == \
        "C:/media/my clip file.mov"
    # ... but that constant is only TD's cached value (AM4): the par's default
    # is its expression, marked as one
    assert by["Source"]["default"] == "app.samplesFolder + '/x.mov'"
    assert by["Source"]["default_is_expression"] is True
    # A2 mode-0 quoted override with spaces: unquoted verbatim
    assert by["Labels"]["default"] == "Up Down"
    # plain token / numeric overrides keep working (regression guards)
    assert by["Face"]["default"] == "Serif"
    assert by["Mix"]["default"] == 0.75

    # the fixture's other real-TD shapes parse fully (A1/A3/A4 in one comp)
    assert by["Labels"]["page"] == "Type Setup"          # A3 multi-word page
    assert [m["token"] for m in by["Face"]["menu"]] == ["Sans", "Serif"]  # A4


def test_am4_expression_bound_number_par_records_its_expression(tmp_path):
    """AM4 — the stock iop-binding idiom on a number par: the saved line holds
    a stale cached word ('off') and the expression. The record used to read
    {type_class: number, default: 'off'} — impossible, and the expression lost.
    It now records the expression, marked, and never a made-up number."""
    import shutil
    src = FIXTURES / "quotefont.tox.dir"
    dst = tmp_path / "quotefont.tox.dir"
    shutil.copytree(src, dst)
    shutil.copy2(FIXTURES / "quotefont.tox.toc", tmp_path / "quotefont.tox.toc")
    parm = dst / "quotefont.parm"
    parm.write_bytes(parm.read_bytes().replace(
        b"Mix 64 0.75", b"Mix 67109443 off me.par.iop2.eval().par.Play"))
    sk = uc.parse_component(dst)
    mix = {p["name"]: p for p in sk["custom_parameters"]}["Mix"]
    assert mix["type_class"] == "number"
    assert mix["default"] == "me.par.iop2.eval().par.Play"
    assert mix["default_is_expression"] is True
    assert "off" not in json.dumps(mix)
    entry, _ = uc.build_entry(sk, source="project", tox_path="C:/p/q.tox",
                              summary="s")
    io = " ".join(r["text"] for r in uc.component_block_rows("quotefont", entry)
                  if r["chunk_type"] == "block_io")
    assert "default expression: me.par.iop2.eval().par.Play" in io


# Ticket 90: after the constant, a saved line holds up to three texts, each with its own
# bit in the mode number: expression 0x10, binding 0x200, default binding 0x200000.
# The last two bits are the mode in use: 0 constant, 1 expression, 2 export, 3 binding.
SAVED_TEXTS = [
    pytest.param(0x1C200243, "0 parent.C.par.Mix parent.C.par.Mix",
                 "parent.C.par.Mix", id="binding-and-default-binding"),
    pytest.param(0x253, "0 parent.C.par.Mix parent.C.par.Mix",
                 "parent.C.par.Mix", id="expression-and-binding"),
    pytest.param(0x1C200253, "0 parent.C.par.Mix parent.C.par.Mix parent.C.par.Mix",
                 "parent.C.par.Mix", id="all-three"),
    pytest.param(0x243 | 0x200000, "0 \"(me, 'Mix')\" \"(me, 'Mix')\"",
                 "(me, 'Mix')", id="texts-with-spaces"),
    pytest.param(0x213, "0 parent().par.Old parent.C.par.Mix",
                 "parent.C.par.Mix", id="bound-with-an-older-expression"),
    pytest.param(0x211, "0 parent().par.Mix parent.C.par.Old",
                 "parent().par.Mix", id="expression-with-an-older-binding"),
    pytest.param(0x200243, "0 parent.C.par.Mix parent.C.par.First",
                 "parent.C.par.Mix", id="bound-elsewhere-than-by-default"),
]


def _with_saved_mix(tmp_path, mode, rest):
    """The fixture component with its Mix line saved as given."""
    import shutil
    dst = tmp_path / "quotefont.tox.dir"
    shutil.copytree(FIXTURES / "quotefont.tox.dir", dst)
    shutil.copy2(FIXTURES / "quotefont.tox.toc", tmp_path / "quotefont.tox.toc")
    parm = dst / "quotefont.parm"
    old = parm.read_bytes()
    assert old.count(b"Mix 64 0.75") == 1
    parm.write_bytes(old.replace(b"Mix 64 0.75", f"Mix {mode} {rest}".encode()))
    sk = uc.parse_component(dst)
    return {p["name"]: p for p in sk["custom_parameters"]}["Mix"], sk


@pytest.mark.parametrize("mode, rest, expected", SAVED_TEXTS)
def test_a_bound_parameter_reports_one_expression(tmp_path, mode, rest, expected):
    mix, sk = _with_saved_mix(tmp_path, mode, rest)
    assert sk["interface_files"]["parm_expressions"]["Mix"] == expected
    assert mix["default"] == expected
    assert mix["default_is_expression"] is True
    assert sk["parse_warnings"] == []


@pytest.mark.parametrize("mode, rest, expected", [
    pytest.param(0x11, "0 me.par.A", "me.par.A", id="expression"),
    pytest.param(0x203, "0 parent().par.A", "parent().par.A", id="binding"),
    # two pieces, one bit: the line was not split the way it was written, so no
    # piece is dropped
    pytest.param(0x31, "0 me.par.A + 1", "me.par.A + 1", id="more-pieces-than-bits"),
])
def test_a_saved_line_with_one_text_reads_as_before(tmp_path, mode, rest, expected):
    mix, _sk = _with_saved_mix(tmp_path, mode, rest)
    assert mix["default"] == expected
    assert mix["default_is_expression"] is True


# Ticket 124: with 0 in the last two bits TouchDesigner uses the constant and only keeps
# the text beside it. Read live in 2025.33550 on parameters saved with the mode numbers of
# the first four of these: `eval()` gave the constant on every one.
SAVED_BUT_NOT_IN_USE = [
    pytest.param(0x040000D0, "0.75 None", id="expression-none"),
    pytest.param(0x04000050, "0.75 min(0.02+.97*me.time.seconds*.05,1)", id="expression"),
    pytest.param(0x040002C0, "0.75 parent.C.par.Mix", id="binding-saved-but-not-in-use"),
    pytest.param(0x04200240, "0.75 parent.C.par.Mix parent.C.par.Mix",
                 id="binding-and-default-binding"),
    pytest.param(0x00000150, "0.75 0.1", id="a-number-as-the-expression"),
    pytest.param(0x00200250, "0.75 me.par.A parent.C.par.Mix parent.C.par.Mix",
                 id="all-three"),
    pytest.param(0x00000050, "0.75 \"me.par.A if me.par.B else 0\"", id="text-with-spaces"),
    # an exported parameter runs on neither; the constant is its own value
    pytest.param(0x00000052, "0.75 me.par.A", id="exported"),
]


@pytest.mark.parametrize("mode, rest", SAVED_BUT_NOT_IN_USE)
def test_a_text_that_is_saved_but_not_in_use_is_not_the_default(tmp_path, mode, rest):
    mix, sk = _with_saved_mix(tmp_path, mode, rest)
    assert mix["default"] == 0.75
    assert "default_is_expression" not in mix
    assert "Mix" not in sk["interface_files"]["parm_expressions"]
    assert sk["parse_warnings"] == []
    entry, _ = uc.build_entry(sk, source="project", tox_path="C:/p/q.tox", summary="s")
    io = " ".join(r["text"] for r in uc.component_block_rows("quotefont", entry)
                  if r["chunk_type"] == "block_io")
    assert "Mix (default 0.75" in io


def _with_saved_text(tmp_path, line):
    """The fixture component with its Source line (a text parameter) saved as given."""
    import shutil
    dst = tmp_path / "quotefont.tox.dir"
    shutil.copytree(FIXTURES / "quotefont.tox.dir", dst)
    shutil.copy2(FIXTURES / "quotefont.tox.toc", tmp_path / "quotefont.tox.toc")
    parm = dst / "quotefont.parm"
    kept = [ln for ln in parm.read_text(encoding="utf-8").splitlines()
            if not ln.startswith("Source ")]
    parm.write_text("\n".join([kept[0], line, *kept[1:]]) + "\n", encoding="utf-8")
    sk = uc.parse_component(dst)
    return {p["name"]: p for p in sk["custom_parameters"]}["Source"], sk


@pytest.mark.parametrize("rest, expected", [
    pytest.param('"C:/media/my clip file.mov" "app.samplesFolder + \'/x.mov\'"',
                 "C:/media/my clip file.mov", id="a-value-with-spaces"),
    pytest.param('"" None', "", id="an-empty-value"),
])
def test_a_text_parameter_at_its_constant_reports_the_constant(tmp_path, rest, expected):
    # the definition file holds an expression for this one: the saved constant wins
    src, sk = _with_saved_text(tmp_path, f"Source {0x04000050} {rest}")
    assert src["default"] == expected
    assert "default_is_expression" not in src
    assert sk["parse_warnings"] == []


@pytest.mark.parametrize("green, want, warns", [
    pytest.param(f"Tintg {0x04000050} 0.2 None", [0.1, 0.2, 0.3], 0, id="all-at-their-constant"),
    pytest.param(f"Tintg {0x04000051} 0.2 me.par.Tintr", None, 1, id="one-runs-on-its-expression"),
])
def test_a_colour_whose_pieces_have_an_unused_text_keeps_its_value(tmp_path, green, want, warns):
    """The palette's widgets save `Disablecolorr <constant mode> 0.2 None` and so on: the
    colour lost its default because its pieces were taken for expressions."""
    import shutil
    dst = tmp_path / "quotefont.tox.dir"
    shutil.copytree(FIXTURES / "quotefont.tox.dir", dst)
    shutil.copy2(FIXTURES / "quotefont.tox.toc", tmp_path / "quotefont.tox.toc")
    cparm, parm = dst / "quotefont.cparm", dst / "quotefont.parm"
    tint = ('772809473 Tint "Tint Color" 1 1 0 0 1 1 1 1 0 0 1 1 1 1 0 0 1 1 1 '
            '0 0.25 "" 0 0.5 "" 0 1 "" About 4')
    text = cparm.read_text(encoding="utf-8")
    assert text.count("772935937 Mix") == 1
    cparm.write_text(text.replace("772935937 Mix", tint + "\n772935937 Mix"), encoding="utf-8")
    text = parm.read_text(encoding="utf-8")
    parm.write_text(text.replace("Mix 64 0.75", "\n".join([
        "Mix 64 0.75", f"Tintr {0x04000050} 0.1 None", green,
        f"Tintb {0x04000050} 0.3 None"])), encoding="utf-8")
    sk = uc.parse_component(dst)
    by = {p["name"]: p for p in sk["custom_parameters"]}
    assert by["Tint"].get("default") == want
    assert len(sk["parse_warnings"]) == warns


def test_register_component_returns_the_saved_value_of_a_switch(tmp_path):
    """Ticket 75: what register_component hands back (prepare) and stores (the entry)
    for a component whose switch is defined off and saved on."""
    import shutil
    dst = tmp_path / "pulseglow.tox.dir"
    shutil.copytree(FIXTURES / "pulseglow.tox.dir", dst)
    shutil.copy2(FIXTURES / "pulseglow.tox.toc", tmp_path / "pulseglow.tox.toc")
    cparm, parm = dst / "pulseglow.cparm", dst / "pulseglow.parm"
    cparm.write_text(cparm.read_text(encoding="utf-8").replace(
        "772804869 Help", '772804867 Loop "Loop Clip" 1 1 0 0 1 1 1 2 0 "" "" Pulse 3\n'
        "772804869 Help"), encoding="utf-8")
    parm.write_text(parm.read_text(encoding="utf-8").replace(
        "Rate 64 12", "Rate 64 12\nLoop 64 on"), encoding="utf-8")
    saved = {"name": "Loop", "label": "Loop Clip", "page": "Pulse",
             "type_class": "toggle", "default": "on"}

    item = uc.prepare_specs([{"tox_path": str(dst)}])[0]
    assert item["ok"] and item["parse_warnings"] == []
    assert [p for p in item["custom_parameters"] if p["name"] == "Loop"] == [saved]

    entry, _ = uc.build_entry(uc.parse_component(dst), source="project",
                              tox_path="C:/p/pulseglow.tox", summary="s")
    assert [p for p in entry["custom_parameters"] if p["name"] == "Loop"] == [saved]


# ---------------------------------------------------------------------------
# entry + chunk text — registry field, io-chunk content, description round-trip
# ---------------------------------------------------------------------------
def test_entry_and_io_chunk_from_fixture():
    sk = uc.parse_component(FIXTURES / "pulseglow.tox.dir")
    entry, warns = uc.build_entry(
        sk, source="project", tox_path="C:/proj/pulseglow.tox",
        summary="LFO-driven pulse generator with wave shaping.",
        use_cases=["pulsing control signals"],
        parameter_descriptions={"Rate": "pulses per second"})
    assert warns == []
    assert entry["harvest"]["method"] == "offline_manifest"
    assert [p["name"] for p in entry["custom_parameters"]] == \
        ["Rate", "Wavetype", "Source", "Help"]

    rows = uc.component_block_rows("pulseglow", entry)
    io = rows[2]["text"]
    assert "Rate" in io and "default 12" in io and "range 0.1..30" in io
    assert "menu tokens: sine|square|saw" in io
    assert "pulses per second" in io          # authored description round-trip
    # registry round-trip keeps the field intact
    blob = json.loads(json.dumps(entry))
    assert blob["custom_parameters"][0]["default"] == 12


# ---------------------------------------------------------------------------
# bridge seam — engine-written entry merges with index_authority=False
# ---------------------------------------------------------------------------
def test_bridge_merges_engine_entry_as_name_authority(tmp_path, monkeypatch):
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path))
    sk = uc.parse_component(FIXTURES / "pulseglow.tox.dir")
    entry, _ = uc.build_entry(sk, source="project",
                              tox_path="C:/proj/pulseglow.tox", summary="s")
    uc.upsert_registry_entry("pulseglow", entry)

    from meta_agentic.execution import toe_builder_bridge as bridge
    saved = (bridge._PALETTE_COMPONENTS_CACHE, bridge._PALETTE_COMPONENTS_CACHE_KEY)
    bridge._PALETTE_COMPONENTS_CACHE = None
    bridge._PALETTE_COMPONENTS_CACHE_KEY = None
    try:
        merged = bridge._load_palette_components()["components"]
        assert "pulseglow" in merged, "engine entry must merge over the shipped registry"
        # _palette_io_entry reads only module state — callable without a
        # constructed bridge instance.
        io = bridge.ToeBuilderBridge._palette_io_entry(None, "pulseglow")
        assert io["index_authority"] is False, \
            "offline_manifest stamp must select the strict NAME-authority policy"
        assert io["origin"] == "user_registry"
        assert [o["name"] for o in io["outputs"]] == ["out1"]
    finally:
        bridge._PALETTE_COMPONENTS_CACHE, bridge._PALETTE_COMPONENTS_CACHE_KEY = saved
