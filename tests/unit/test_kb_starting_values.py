"""The value a new operator starts with, where it is not the declared default (ticket 101):
the generator, the tracked file, and what a KB build writes on the parameter records.

HERMETIC: a made-up measurement and registry, and the tracked file. No KB, no TouchDesigner.

WHY. A builder writes these values into every file it makes for a parameter the design
leaves out. A wrong one changes every such file, and one that names an operator the file
does not hold is a broken reference.
"""
from __future__ import annotations

import copy
import json
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_kb  # noqa: E402
import common as C  # noqa: E402
import corrections as K  # noqa: E402
import gen_starting_values as G  # noqa: E402
import machine_menus as M  # noqa: E402
import wiki_pages  # noqa: E402

TRACKED = json.loads((REPO / "eval" / "ground_truth" / "td_census.json")
                     .read_text(encoding="utf-8"))["td_build"]


# --- the generator ------------------------------------------------------------------
def _differs(script, declared=None, *, hidden=False, differs=True):
    return {"declared": declared or {"val": 0}, "script": script, "offline": {"val": 0},
            "script_vs_declared": differs, "hidden": hidden, "page": "Lamp"}


def _measured(declared_expression=None, **pars) -> dict:
    return {"td_build": TRACKED, "operators": {"lampTOP": {
        "label": "Lamp TOP", "differs": pars, "declared_expression": declared_expression or {}}}}


def _starts(doc) -> dict:
    return doc["operators"].get("Lamp TOP", {})


def test_the_generator_keeps_constants_and_expressions():
    doc, skipped = G.generate(_measured(
        tz=_differs({"val": 5.0}), on=_differs({"val": True}), mode=_differs({"val": "soft"}),
        r=_differs({"expr": "ui.colors['x'][0]"}), same=_differs({"val": 1}, differs=False)), [])
    assert _starts(doc) == {"tz": {"val": 5.0}, "on": {"val": True}, "mode": {"val": "soft"},
                            "r": {"expr": "ui.colors['x'][0]"}}
    assert doc["td_build"] == TRACKED and not skipped


@pytest.mark.parametrize("value, where", [
    ("./back", "own_operators"), ("me.op('in1').numRows/2", "own_operators"),
    ("op.TDTox.op('defaultCOMPs/button')", "touchdesigner"), ("/sys/local/time", "touchdesigner"),
    ("./*", None), ("*", None), ("custom", None), (5.0, None), (True, None),
    ("0 if hasattr(me, 'EncloseOPs') else 1", None),
])
def test_a_value_that_names_an_operator_says_where_it_is(value, where):
    rec = _starts(G.generate(_measured(x=_differs({"val": value})), [])[0])["x"]
    assert rec == {"val": value, **({"points_at": where} if where else {})}


@pytest.mark.parametrize("code, rec, why", [
    ("tz", _differs({"val": 5}, hidden=True), "hidden"),
    ("pageindex", _differs({"val": 3}), "the page the dialog has open"),
    ("localaddress", _differs({"val": "ordinary"}), "from the machine"),
    ("callbacks", _differs({"val": "m_lampTOP_callbacks"}), "helper DAT"),
    ("many", _differs({"expr": None}), "without text"),
    ("many", _differs({"expr": ""}), "without text"),
    ("tempo", _differs({"val": 120}, {"expr": "me.time.bpm"}), "the KB's default already"),
    ("file", _differs({"val": "D:/somewhere/a.png"}), "the measuring machine"),
    ("host", _differs({"val": "192.0.2.7"}), "the measuring machine"),
    ("who", _differs({"val": "made by SOMEBODY"}), "the measuring machine"),
])
def test_what_the_generator_leaves_out_is_counted_by_reason(code, rec, why):
    tempo = {"tempo": {"mode": "EXPRESSION", "expr": "me.time.bpm", "default": 120}}
    doc, skipped = G.generate(_measured(tempo, **{code: rec}), ["somebody"])
    assert _starts(doc) == {}
    assert sum(skipped.values()) == 1 and why in next(iter(skipped))


def test_the_generator_prints_counts_and_no_value(tmp_path, monkeypatch, capsys):
    source = tmp_path / "measured.json"
    source.write_text(json.dumps(_measured(file=_differs({"val": "D:/somewhere/a.png"}),
                                           tz=_differs({"val": 5.0}))), encoding="utf-8")
    args = ["gen", "--measured", str(source), "--out-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args)
    assert G.main() == 0
    monkeypatch.setattr(sys, "argv", args + ["--check"])
    assert G.main() == 0
    (tmp_path / K.starting_values_path(TRACKED).name).write_text("{}", encoding="utf-8")
    assert G.main() == 1, "a file changed by hand"
    out = capsys.readouterr().out
    assert "1 starting values on 1 operators" in out and "the measuring machine: 1" in out
    assert "somewhere" not in out and "5.0" not in out


# --- the tracked file ---------------------------------------------------------------
def _tracked():
    data, measured = K.load(TRACKED)
    return data, measured, [(name, code, start) for name, starts in data[K.STARTS_AT].items()
                            for code, start in starts.items()]


def test_every_tracked_starting_value_is_a_known_parameter_and_has_the_fixed_shape():
    data, measured, starts = _tracked()
    assert len(starts) == 199
    def known(name):        # measured, or a member of a group the corrections add
        added = data["operators"].get(name, {}).get("group_records", ())
        return measured.get(name, set()) | {r["code"] for r in added}
    assert not [(n, c) for n, c, _ in starts if c not in known(n)]
    for name, code, start in starts:
        assert set(start) in ({"val"}, {"expr"}, {"val", "points_at"}, {"expr", "points_at"}), name
        assert start.get("points_at") in (None, "own_operators", "touchdesigner")
        assert "val" in start or (isinstance(start["expr"], str) and start["expr"])
    assert data[K.STARTS_AT]["Camera COMP"] == {"tz": {"val": 5.0}}
    assert sum("points_at" in s for *_, s in starts) == 13


def test_a_tracked_starting_menu_word_is_on_the_menus_list():
    data, _, starts = _tracked()
    for name, code, start in starts:
        words = (data["operators"].get(name, {}).get("menus") or {}).get(code)
        if words and "val" in start:
            assert start["val"] in words[0], f"{name}.{code}"


def test_no_tracked_starting_value_comes_from_the_machine():
    """No value is quoted here on a failure."""
    *_, starts = _tracked()
    assert not [(n, c) for n, c, s in starts
                if c in M.NAMES or c in M.UNLISTED.get(n, ()) or any(map(M.machine_shape, s.values()))]


def test_the_lock_names_the_tracked_file():
    assert K.starting_values_path(TRACKED) in K.input_paths(TRACKED)


@pytest.mark.parametrize("text, match", [
    (None, r"starting-values-.* is missing.*gen_starting_values\.py"),
    (json.dumps({"td_build": "099.2025.1", "operators": {}}), "is for TouchDesigner 099.2025.1"),
])
def test_a_missing_file_or_one_of_another_build_is_refused(tmp_path, monkeypatch, text, match):
    path = tmp_path / K.starting_values_path(TRACKED).name
    if text:
        path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(K, "starting_values_path", lambda td_build: path)
    with pytest.raises(K.CorrectionError, match=match):
        K.load(TRACKED)


# --- what the build writes ----------------------------------------------------------
def _registry() -> list[dict]:
    return [{"name": "Lamp TOP", "family": "TOP", "parameters": [
                {"code": "tz", "type": "float", "default": 0.0},
                {"code": "r", "type": "float", "default": 0.0},
                {"code": "font", "type": "menu", "menuNames": ["a face"], "default": "a face"}]},
            {"name": "Plain DAT", "family": "DAT", "parameters": [{"code": "text"}]}]


def _apply(ops, starts):
    data = {"td_build": TRACKED, "operators": {}, "starts_at": {"Lamp TOP": starts}}
    return K.apply(ops, data, {}, param_description=lambda t, c: None, summary=lambda p: None,
                   page_of=lambda f, n: None, in_census=lambda f, n: True)[0]


def test_the_build_writes_the_field_beside_the_default():
    ops, before = _registry(), _registry()
    starts = {"tz": {"val": 5.0}, "r": {"expr": "ui.colors['x'][0]"}}
    counts = _apply(ops, starts)
    tz, r, font = ops[0]["parameters"]
    assert tz == {**before[0]["parameters"][0], "starts_at": {"val": 5.0}}
    assert r == {**before[0]["parameters"][1], "starts_at": {"expr": "ui.colors['x'][0]"}}
    assert "starts_at" not in font and ops[1] == before[1]
    assert counts["starts_at"] == 2
    once = copy.deepcopy(ops)
    assert _apply(ops, starts)["starts_at"] == 0 and ops == once


@pytest.mark.parametrize("starts", [{"tz": {"val": 5.0}}, {}])
def test_the_metadata_names_the_build_only_where_the_field_is(tmp_path, starts):
    ops = _registry()
    _apply(ops, starts)
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"operators": _registry()}), encoding="utf-8")
    idn = types.SimpleNamespace(raw={"operators": ops}, operators=ops, source_path=source,
                                menu_record={"menus_digest": K.menus_digest(ops)})
    build_kb.stage_registry(idn, tmp_path, TRACKED, wiki_pages.refresh([], C.WIKI_DOCS))
    kb = json.loads((tmp_path / "operators.json").read_text(encoding="utf-8"))
    assert kb["metadata"].get("starts_measured_on") == (TRACKED if starts else None)


@pytest.mark.parametrize("code, match", [
    ("gone", r"Lamp TOP\.gone is not in the registry"),
    ("font", r"Lamp TOP\.font is a menu filled from the machine"),
])
def test_a_starting_value_that_does_not_fit_the_registry_stops_the_build(code, match):
    with pytest.raises(K.CorrectionError, match=match):
        _apply(_registry(), {code: {"val": 1}})
