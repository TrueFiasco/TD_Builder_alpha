"""AM5 / AM3 / AM10 — a registered component reports its parameters honestly,
and the command line writes the registry under the same lock as the server.

Hermetic (KB-free CI lane): fabricated .cparm / .parm text, no toeexpand, no
chromadb, no sentence-transformers.

  * AM5  — a .cparm default that is a Python expression ('app.samplesFolder +
           ...') is marked as an expression, and the search chunk says so,
           instead of reading as a literal string value.
  * AM3  — a multi-component parameter's saved values live on suffixed .parm
           lines (Tintr/Tintg/Tintb); they are reassembled, and a partial set
           omits the default with a warning instead of keeping the stale
           definition default.
  * AM10 — register_user_component.py holds the commit lock while it writes the
           registry.
  * ticket 75 — an on/off switch is read as a switch, and the value it was saved
           with is its default; it used to be read as a number from 0 to 1, which
           dropped every saved 'on' and 'off'.
  * ticket 81 — buttons, headers, text and reference fields are known by the same
           byte; most of them were read as numbers from 0 to 1, and the text saved
           in them was dropped.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from kb_build import user_components as uc  # noqa: E402

TINT = ('772809473 Tint "Tint Color" 1 1 0 0 1 1 1 1 0 0 1 1 1 1 0 0 1 1 1 '
        '0 0.25 "" 0 0.5 "" 0 1 "" Main 3')
SOURCE = ('772804880 Source "Source Path" 1 1 0 0 1 1 1 2 0 '
          '"app.samplesFolder + \'/Audio/track.wav\'" "" Main 2')
FACE = '772804868 Face Face 1 1 0 0 1 1 1 2 0 Sans "" Main 1'


def _pars(lines, parm_values=None):
    sk = {"interface_files": {"cparm": "?\npages 1 Main\n" + "\n".join(lines) + "\n?",
                              "parm_values": dict(parm_values or {})}}
    pars, warns = uc.custom_parameters_from_skeleton(sk)
    return {p["name"]: p for p in pars}, warns


# ---------------------------------------------------------------------------
# AM4 — a saved expression is the default; a number par never holds a word
# ---------------------------------------------------------------------------
MIX = '772935937 Mix Mix 1 1 0 0 1 1 1 2 0.25 "" "" Main 3'


def _pars_x(lines, parm_values=None, parm_expressions=None):
    sk = {"interface_files": {"cparm": "?\npages 1 Main\n" + "\n".join(lines) + "\n?",
                              "parm_values": dict(parm_values or {}),
                              "parm_expressions": dict(parm_expressions or {})}}
    pars, warns = uc.custom_parameters_from_skeleton(sk)
    return {p["name"]: p for p in pars}, warns


def test_am4_expression_wins_over_the_cached_constant():
    by, warns = _pars_x([MIX], {"Mix": "off"}, {"Mix": "me.par.iop2.eval().par.Play"})
    assert warns == []
    assert by["Mix"]["default"] == "me.par.iop2.eval().par.Play"
    assert by["Mix"]["default_is_expression"] is True


def test_am4_number_par_with_a_word_constant_omits_the_default():
    by, warns = _pars_x([MIX], {"Mix": "off"})
    assert "default" not in by["Mix"] and by["Mix"]["type_class"] == "number"
    assert any("'Mix'" in w and "not a number" in w for w in warns)


def test_am4_multi_component_par_set_by_expression_omits_the_default():
    by, warns = _pars_x([TINT], {"Tintr": "1", "Tintg": "0", "Tintb": "0"},
                        {"Tintg": "me.par.Tintr"})
    assert "default" not in by["Tint"]
    assert any("Tintg" in w and "expression" in w for w in warns)


# ---------------------------------------------------------------------------
# Ticket 75 — an on/off switch is a switch, not a number from 0 to 1
#
# The line shapes TouchDesigner writes for one (the names are made up): the low
# byte of the code is the type, 3; the other bits say whether an enable expression
# or a help text follows, and one save format has the top bit set.
# ---------------------------------------------------------------------------
SWITCHES = {
    "plain": '772804867 Loop "Loop Clip" 1 1 0 0 1 1 1 2 {n} "" "" Main 1',
    "one text slot": '772804867 Loop "Loop Clip" 1 1 0 0 1 1 1 0 {n} "" Main 1',
    "top bit set": '-1374678781 Loop "Loop Clip" 1 1 0 0 1 1 1 2 {n} "" "" Main 1',
    "enable expression": '772935939 Loop "Loop Clip" 1 1 0 0 1 1 1 2 {n} "" "" Main 1 '
                         'me.par.Play',
    "top bit and enable expression": '-1374547709 Loop "Loop Clip" 1 1 0 0 1 1 1 0 {n} '
                                     '"" Main 1 me.par.Play',
}


@pytest.mark.parametrize("line", SWITCHES.values(), ids=SWITCHES.keys())
@pytest.mark.parametrize("n, word, other", [(0, "off", "on"), (1, "on", "off")])
def test_a_switch_is_read_as_a_switch(line, n, word, other):
    line = line.format(n=n)
    switch = {"name": "Loop", "label": "Loop Clip", "page": "Main", "type_class": "toggle"}
    by, warns = _pars([line])
    assert warns == []
    assert by["Loop"] == {**switch, "default": word}       # as defined
    by, warns = _pars([line], {"Loop": other})
    assert warns == []
    assert by["Loop"] == {**switch, "default": other}      # as saved


def test_a_switch_set_by_an_expression_keeps_the_expression():
    by, warns = _pars_x([SWITCHES["plain"].format(n=0)], {"Loop": "on"},
                        {"Loop": "me.par.Play"})
    assert warns == []
    assert by["Loop"]["type_class"] == "toggle"
    assert by["Loop"]["default"] == "me.par.Play"
    assert by["Loop"]["default_is_expression"] is True


def test_a_switch_defined_by_an_expression_keeps_it_until_a_value_is_saved():
    line = '772804867 Loop "Loop Clip" 1 1 0 0 1 1 1 2 0 "" me.par.Play Main 1'
    by, warns = _pars([line])
    assert warns == []
    assert by["Loop"]["type_class"] == "toggle"
    assert by["Loop"]["default"] == "me.par.Play"
    assert by["Loop"]["default_is_expression"] is True
    by, warns = _pars([line], {"Loop": "off"})
    assert warns == []
    assert by["Loop"]["default"] == "off" and "default_is_expression" not in by["Loop"]


def test_a_switch_defined_as_neither_0_nor_1_has_no_default():
    by, warns = _pars([SWITCHES["plain"].format(n=7)])
    assert by["Loop"]["type_class"] == "toggle" and "default" not in by["Loop"]
    assert len(warns) == 1 and "'Loop'" in warns[0] and "on/off" in warns[0]


def test_a_switch_never_holds_another_word():
    by, warns = _pars([SWITCHES["plain"].format(n=1)], {"Loop": "sometimes"})
    assert by["Loop"]["type_class"] == "toggle" and "default" not in by["Loop"]
    assert len(warns) == 1 and "'Loop'" in warns[0] and "'sometimes'" in warns[0]


def test_a_number_from_0_to_1_is_still_a_number():
    by, warns = _pars([MIX], {"Mix": "1"})
    assert warns == []
    assert by["Mix"]["type_class"] == "number"
    assert (by["Mix"]["default"], by["Mix"]["min"], by["Mix"]["max"]) == (1, 0, 1)


def test_the_search_text_of_a_switch_says_on_or_off():
    by, _ = _pars([SWITCHES["plain"].format(n=0)], {"Loop": "on"})
    assert uc._format_custom_par(by["Loop"]) == "Loop (Loop Clip; default on)"


# ---------------------------------------------------------------------------
# Ticket 81 — buttons, headers, text and reference fields are not numbers
#
# Same rule as for a switch: the low byte is the type, whatever the other bits say.
# The bytes stand here as TouchDesigner writes them, not taken from the parser's table.
# ---------------------------------------------------------------------------
NO_VALUE = {"pulse": 0x05, "momentary": 0x13, "header": 0x15}
TEXT = {"str": 0x04, "object": 0x06, "sop": 0x07, "mat": 0x08, "chop": 0x09, "top": 0x0a,
        "dat": 0x0b, "panelcomp": 0x0c, "comp": 0x0d, "op": 0x0e, "file": 0x10,
        "folder": 0x11, "python": 0x14, "pop": 0x17}
# (top byte, flags, text slots, what follows the order number)
FORMS = {
    "plain": (0x2e, 0x10, 2, ""),
    "one text slot": (0x2e, 0x10, 1, ""),
    "top bit": (0xae, 0x10, 2, ""),
    "enable": (0x2e, 0x12, 2, " me.par.Play"),
    "help": (0x2e, 0x14, 2, ' 1 "What it does."'),
    "top bit, enable and help": (0xae, 0x16, 1, ' "me.par.Play == 1" 1 "What it does."'),
}
THING = {"name": "Thing", "label": "The Thing", "page": "Main"}


def _line(byte, form="plain", text='""', expr='""'):
    top, flags, slots, tail = FORMS[form]
    code = int.from_bytes(bytes((top, flags, 0x11, byte)), "big", signed=True)
    value = f"2 0 {text} {expr}" if slots == 2 else f"0 0 {text}"
    return f'{code} Thing "The Thing" 1 1 0 0 1 1 1 {value} Main 1{tail}'


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", NO_VALUE)
def test_a_button_or_a_header_has_its_own_kind_and_no_default(kind, form):
    line = _line(NO_VALUE[kind], form)
    want = {**THING, "type_class": kind}
    assert _pars([line]) == ({"Thing": want}, [])
    # what TouchDesigner writes for one at rest is not a value
    assert _pars([line], {"Thing": "0"}) == ({"Thing": want}, [])
    assert _pars([line], {"Thing": ""}) == ({"Thing": want}, [])


def test_a_button_set_by_an_expression_keeps_the_expression():
    by, warns = _pars_x([_line(NO_VALUE["pulse"], "enable")], {"Thing": "0"},
                        {"Thing": "op('in1')['go']"})
    assert warns == []
    assert by["Thing"] == {**THING, "type_class": "pulse", "default": "op('in1')['go']",
                           "default_is_expression": True}


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", TEXT)
def test_a_text_or_reference_field_is_text(kind, form):
    want = {**THING, "type_class": "string"}
    assert _pars([_line(TEXT[kind], form)]) == ({"Thing": {**want, "default": ""}}, [])
    line = _line(TEXT[kind], form, text="./target")
    assert _pars([line]) == ({"Thing": {**want, "default": "./target"}}, [])
    assert _pars([line], {"Thing": "../other"}) == (
        {"Thing": {**want, "default": "../other"}}, [])


@pytest.mark.parametrize("form", ["plain", "one text slot"])
def test_text_that_looks_like_a_number_stays_text(form):
    by, warns = _pars([_line(TEXT["str"], form, text="1.0")])
    assert warns == []
    assert by["Thing"]["default"] == "1.0"
    by, _ = _pars([_line(TEXT["str"], form, text="1.0")], {"Thing": "2"})
    assert by["Thing"]["default"] == "2"


def test_a_field_defined_by_an_expression_is_marked_whatever_it_starts_with():
    # the slot after the text holds the default expression; the usual first words
    # (app, op, me, ...) are not needed to know it
    expr = "\"str(op('./in1').width) + 'x'\""
    by, warns = _pars([_line(TEXT["str"], "help", expr=expr)])
    assert warns == []
    assert by["Thing"]["default"] == "str(op('./in1').width) + 'x'"
    assert by["Thing"]["default_is_expression"] is True


def test_an_empty_slot_written_as_none_is_empty():
    by, warns = _pars([_line(TEXT["sop"], text="None", expr="None")])
    assert warns == []
    assert by["Thing"] == {**THING, "type_class": "string", "default": ""}
    by, _ = _pars([_line(TEXT["str"], text='"None"')])            # quoted: the word
    assert by["Thing"]["default"] == "None"


def test_a_text_field_in_an_unknown_layout_has_no_default():
    line = _line(TEXT["str"], text="hello").replace(" 2 0 hello", " 7 2 0 hello")
    by, warns = _pars([line])
    assert by["Thing"] == {**THING, "type_class": "string"}
    assert len(warns) == 1 and "'Thing'" in warns[0] and "omitted" in warns[0]


# ---------------------------------------------------------------------------
# AM5 — expression defaults are marked, never presented as literal values
# ---------------------------------------------------------------------------
def test_am5_expression_default_is_marked():
    by, warns = _pars([SOURCE, FACE])
    assert warns == []
    assert by["Source"]["default"] == "app.samplesFolder + '/Audio/track.wav'"
    assert by["Source"]["default_is_expression"] is True
    assert "default_is_expression" not in by["Face"]      # a plain literal


@pytest.mark.parametrize("expr", [
    "me.par.Size * 2", "op('null1').par.w", "parent().par.Res",
    "iop.store.par.File", "project.folder + '/x.mov'", "tdu.Dependency(0)",
])
def test_am5_common_expression_shapes_are_recognised(expr):
    line = (f'772804880 Src Src 1 1 0 0 1 1 1 2 0 "{expr}" "" Main 2')
    by, _ = _pars([line])
    assert by["Src"].get("default_is_expression") is True, expr


@pytest.mark.parametrize("literal", [
    "Sans", "approach", "C:/Media/clip.mov", "operator", "menu item",
    "app", "me",
])
def test_am5_literals_are_not_mistaken_for_expressions(literal):
    line = f'772804880 Src Src 1 1 0 0 1 1 1 2 0 "{literal}" "" Main 2'
    by, _ = _pars([line])
    assert "default_is_expression" not in by["Src"], literal


def test_am5_saved_constant_override_clears_the_marker():
    by, _ = _pars([SOURCE], {"Source": "C:/clips/a.wav"})
    assert by["Source"]["default"] == "C:/clips/a.wav"
    assert "default_is_expression" not in by["Source"]


def test_am5_chunk_text_names_the_expression():
    text = uc._format_custom_par({"name": "Source",
                                  "default": "app.samplesFolder + '/x.wav'",
                                  "default_is_expression": True,
                                  "type_class": "string"})
    assert "default expression: app.samplesFolder + '/x.wav'" in text
    assert "default app." not in text
    plain = uc._format_custom_par({"name": "Face", "default": "Sans",
                                   "type_class": "string"})
    assert "default Sans" in plain


# ---------------------------------------------------------------------------
# AM3 — multi-component overrides live on suffixed .parm lines
# ---------------------------------------------------------------------------
def test_am3_suffixed_overrides_are_reassembled():
    by, warns = _pars([TINT], {"Tintr": "1", "Tintg": "0.5", "Tintb": "0"})
    assert warns == []
    assert by["Tint"]["default"] == [1, 0.5, 0]


def test_am3_numbered_suffixes_are_reassembled():
    by, _ = _pars([TINT], {"Tint1": "0.1", "Tint2": "0.2", "Tint3": "0.3"})
    assert by["Tint"]["default"] == [0.1, 0.2, 0.3]


def test_am3_partial_override_omits_the_default_loudly():
    by, warns = _pars([TINT], {"Tintr": "1"})
    assert "default" not in by["Tint"], "never keep a definition default we know is stale"
    assert warns and "Tint" in warns[0] and "omitted" in warns[0]


def test_am3_no_override_keeps_the_definition_default():
    by, warns = _pars([TINT], {"Tinted": "1"})     # not a component suffix
    assert warns == []
    assert by["Tint"]["default"] == [0.25, 0.5, 1]


def test_am3_a_declared_parameter_is_never_read_as_a_component():
    # a separate par literally named 'Tintr' belongs to itself
    tintr = '772804865 Tintr Tintr 1 1 0 0 1 1 1 0 0 0.5 "" Main 4'
    by, warns = _pars([TINT, tintr], {"Tintr": "0.9"})
    assert by["Tint"]["default"] == [0.25, 0.5, 1]
    assert by["Tintr"]["default"] == 0.9


# ---------------------------------------------------------------------------
# AM10 — the CLI writes the registry under the commit lock
# ---------------------------------------------------------------------------
def test_am10_cli_registry_write_holds_the_commit_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path / "user"))
    monkeypatch.setenv("TD_USER_PALETTE_DIR", str(tmp_path / "palette"))
    import kb_build.register_user_component as cli

    seen = {}
    real_upsert = uc.upsert_registry_entry

    def upsert(name, entry, registry_path=None):
        seen["locked"] = uc._lock_path(registry_path).exists()
        return real_upsert(name, entry, registry_path=registry_path)

    sk = {"manifest": {"inputs": [], "outputs": [], "families": {"CHOP": 1},
                       "operator_count": 1, "connection_count": 0,
                       "interface_path": "/comp", "wrapper": False, "summary": ""},
          "inner_type": "COMP:base", "subcompname": None,
          "contained_operators": [], "custom_parameters": [], "parse_warnings": []}
    monkeypatch.setattr(cli, "parse_component", lambda _p: sk)
    monkeypatch.setattr(cli, "upsert_registry_entry", upsert)
    tox = tmp_path / "comp.tox"
    tox.write_text("stub", encoding="utf-8")
    reg = tmp_path / "user" / "user_components.json"
    assert cli.main([str(tox), "--registry", str(reg)]) == 0
    assert seen == {"locked": True}
    assert not uc._lock_path(reg).exists(), "lock released after the write"


def test_am10_lock_follows_the_registry_it_guards(tmp_path, monkeypatch):
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path / "user"))
    assert uc._lock_path() == tmp_path / "user" / ".locks" / "user_index.lock"
    other = tmp_path / "elsewhere" / "reg.json"
    assert uc._lock_path(other) == tmp_path / "elsewhere" / ".locks" / "user_index.lock"


def test_am10_cli_waits_for_a_held_lock(tmp_path, monkeypatch, clock):
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path / "user"))
    import kb_build.register_user_component as cli
    monkeypatch.setattr(cli, "_LOCK_TIMEOUT_S", 0.3)
    sk = {"manifest": {"inputs": [], "outputs": [], "families": {},
                       "operator_count": 1, "connection_count": 0,
                       "interface_path": "/comp", "wrapper": False, "summary": ""},
          "inner_type": "COMP:base", "subcompname": None,
          "contained_operators": [], "custom_parameters": [], "parse_warnings": []}
    monkeypatch.setattr(cli, "parse_component", lambda _p: sk)
    tox = tmp_path / "comp.tox"
    tox.write_text("stub", encoding="utf-8")
    reg = tmp_path / "user" / "user_components.json"
    with uc.commit_lock():
        waited = clock(uc)
        assert cli.main([str(tox), "--registry", str(reg)]) == 1
    assert waited.now >= 0.3
    assert not reg.exists(), "no write while another commit holds the lock"


# ---------------------------------------------------------------------------
# AM9 — the store's staleness check fails CLOSED: orphans and an unreadable
# registry are reported, never passed in silence
# ---------------------------------------------------------------------------
def _rs():
    import importlib.util
    p = REPO / "MCP" / "server_core" / "search" / "retrieval_stack.py"
    spec = importlib.util.spec_from_file_location("rs_for_am9_test", str(p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_registry(path, comps):
    import json
    path.write_text(json.dumps({"version": 1, "components": comps}),
                    encoding="utf-8")


def test_am9_orphaned_manifest_name_is_reported(tmp_path):
    rs = _rs()
    e = {"summary": "s"}
    reg = tmp_path / "user_components.json"
    _write_registry(reg, {"kept": e})
    hashes = {"kept": uc.semantic_hash_of_entry(e), "gone": "h"}
    stale, orphaned, err, _reg = rs._registry_staleness(hashes, reg)
    assert (stale, orphaned, err) == ([], ["gone"], None)


def test_am9_edited_entry_is_stale(tmp_path):
    rs = _rs()
    reg = tmp_path / "user_components.json"
    _write_registry(reg, {"a": {"summary": "edited"}})
    stale, orphaned, err, _reg = rs._registry_staleness({"a": "old-hash"}, reg)
    assert (stale, orphaned, err) == (["a"], [], None)


@pytest.mark.parametrize("content", ["{not json", '{"components": []}', "[]"])
def test_am9_unreadable_registry_is_an_error_not_a_pass(tmp_path, content):
    rs = _rs()
    reg = tmp_path / "user_components.json"
    reg.write_text(content, encoding="utf-8")
    stale, orphaned, err, _reg = rs._registry_staleness({"a": "h"}, reg)
    assert err and stale == [] and orphaned == []


def test_am9_missing_registry_orphans_every_name(tmp_path):
    rs = _rs()
    stale, orphaned, err, _reg = rs._registry_staleness(
        {"a": "h", "b": "h"}, tmp_path / "user_components.json")
    assert orphaned == ["a", "b"] and err is None


def test_am9_registry_is_the_judge_of_visibility():
    rs = _rs()
    hidden, incomplete = rs._user_visibility(
        manifest_names={"a", "gone"}, store_names={"a", "b", "gone", "ghost"},
        registered={"a", "b"})
    assert hidden == ["ghost", "gone"]
    assert incomplete == ["b"]          # registered, chunks, no manifest entry


def test_am9_unreadable_registry_hides_nothing():
    rs = _rs()
    hidden, incomplete = rs._user_visibility(
        manifest_names={"a"}, store_names={"a", "ghost"}, registered=None)
    assert hidden == [] and incomplete == []
