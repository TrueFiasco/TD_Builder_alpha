"""A KB build is repeatable over the output of an earlier one (ticket 77).

HERMETIC: temporary folders, a registry of three made-up records, the real Identity,
corrections, regrounding and operator rows. No KB, no corpus, no ML deps, no embedding.

WHY. The build adds its notes to the summaries and descriptions it reads, and rewrites
other fields of the registry in place. Started from the registry an earlier build wrote,
a note removed since stayed and a reworded one was there twice.
"""
from __future__ import annotations

import hashlib
import json
import lzma
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import base_registry  # noqa: E402
import build_kb  # noqa: E402
import common as C  # noqa: E402
import corrections  # noqa: E402
import ingest_operators  # noqa: E402
import wiki_pages  # noqa: E402

BUILD_1, BUILD_2 = "099.2025.33070", "099.2025.33550"

# What the first build writes into its texts, and what the second one has instead: one note
# removed, one reworded, one phrase no longer replaced; the same for a parameter's rule.
NOTES_1 = {("CHOP", "Noise CHOP"): "NOTE: a note taken back later.",
           ("SOP", "Font SOP"): "NOTE: the first wording."}
NOTES_2 = {("SOP", "Font SOP"): "NOTE: the second wording."}
RULES_1 = {("CHOP", "Noise CHOP", "amp"): "A rule taken back later.",
           ("CHOP", "Noise CHOP", "seed"): "The first wording."}
RULES_2 = {("CHOP", "Noise CHOP", "seed"): "The second wording."}
FIXES_1, FIXES_2 = [("makes noise", "makes a noise of its own")], []


def _never_built() -> dict:
    return {"metadata": {"parser_version": "1", "regrounded": {"operators_out": 2}},
            "operators": [
                {"name": "Noise CHOP", "family": "CHOP", "python_class": "noiseCHOP_Class",
                 "summary": "The Noise CHOP makes noise.", "parameters": [
                     {"code": "amp", "type": "float", "default": 1.0, "description": "How much."},
                     {"code": "seed", "type": "float", "default": 1.0, "description": "Which."}]},
                {"name": "Font SOP", "family": "SOP", "python_class": "fontSOP_Class",
                 "summary": "The Font SOP makes letters.", "parameters": []}],
            "classes": [], "concepts": []}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Paths of a build machine: a never-built registry, a census and an empty KB folder."""
    types_ = {"operators": {"CHOP": [{"name": "Noise_CHOP", "td_create": "noiseCHOP"}]}}
    census = {"td_build": BUILD_1, "operators": {"CHOP": ["noiseCHOP"]}}
    (tmp_path / "operator_types.json").write_text(json.dumps(types_), encoding="utf-8")
    (tmp_path / "td_census.json").write_text(json.dumps(census), encoding="utf-8")
    regrounded = tmp_path / "build_gate" / "operators.regrounded.json"
    regrounded.parent.mkdir()
    regrounded.write_text(json.dumps(_never_built(), indent=2), encoding="utf-8")
    (tmp_path / "KB").mkdir()
    for name, value in (("REGROUNDED", regrounded), ("SHIPPED_KB", tmp_path / "KB"),
                        ("GT_CENSUS", tmp_path / "td_census.json"), ("GT", tmp_path / "gt"),
                        ("GT_OPERATOR_TYPES", tmp_path / "operator_types.json"),
                        ("PARAMS_GT", tmp_path / "params"), ("WIKI_DOCS", tmp_path / "docs"),
                        ("PYTHON_CLASS_FIXES", {})):
        monkeypatch.setattr(C, name, value)
    return tmp_path


def _use(monkeypatch, notes, rules, fixes, td_build):
    """The texts and the corrections the next build runs with."""
    data = {"td_build": td_build, "lifecycle": {
        "Font SOP": {"family": "SOP", "lifecycle": "deprecated", "successor": "Noise CHOP"}}}
    no_help = types.SimpleNamespace(param_description=lambda *a: None, summary=lambda *a: None)
    monkeypatch.setattr(C, "load_corrections", lambda *a, **k: (data, {}, no_help))
    monkeypatch.setattr(C, "OP_SUMMARY_NOTES", notes)
    monkeypatch.setattr(C, "PARAM_RULES", rules)
    monkeypatch.setattr(C, "SUMMARY_FIXES", fixes)


def _outcome(idn):
    """All a build makes of the registry: its records, and the rows search is built from."""
    return json.loads(json.dumps(idn.raw)), ingest_operators.build(idn)


def _stage(kb, td_build):
    idn = C.Identity()
    build_kb.stage_registry(idn, kb, td_build, wiki_pages.refresh(idn.concepts, C.WIKI_DOCS))


def _first_build(world, monkeypatch):
    _use(monkeypatch, NOTES_1, RULES_1, FIXES_1, BUILD_1)
    _stage(world / "KB", BUILD_1)


def test_a_build_over_an_earlier_builds_output_equals_one_from_the_never_built_registry(
        world, monkeypatch):
    _first_build(world, monkeypatch)
    _use(monkeypatch, NOTES_2, RULES_2, FIXES_2, BUILD_2)
    never_built = _outcome(C.Identity())
    C.REGROUNDED.unlink()                       # nobody kept it safe: the KB folder is all there is
    over = _outcome(C.Identity())
    texts = [[o["summary"], *(p["description"] for p in o["parameters"])]
             for o in over[0]["operators"]]
    assert texts == [["The Noise CHOP makes noise.", "How much.", "Which. The second wording."],
                     ["Deprecated: Font SOP cannot be created in TouchDesigner 2025.33550; use "
                      "Noise CHOP instead. The Font SOP makes letters. NOTE: the second wording."]]
    assert over == never_built                  # every field and row: text, id, order


def test_the_base_goes_on_unchanged_through_every_build(world, monkeypatch):
    raw = C.REGROUNDED.read_bytes()
    _first_build(world, monkeypatch)
    base = world / "KB" / base_registry.NAME
    assert lzma.decompress(base.read_bytes()) == raw
    first = base.read_bytes()
    C.REGROUNDED.unlink()
    _use(monkeypatch, NOTES_2, RULES_2, FIXES_2, BUILD_2)
    _stage(world / "KB", BUILD_2)               # over the KB it starts from
    assert base.read_bytes() == first


@pytest.mark.parametrize("where", ["regrounded", "KB"])
def test_a_registry_a_build_wrote_is_refused(world, monkeypatch, where):
    """Without the base file nothing can repair it: a removed note's text is not known."""
    _first_build(world, monkeypatch)
    built = world / "KB" / "operators.json"
    (world / "KB" / base_registry.NAME).unlink()
    if where == "KB":
        C.REGROUNDED.unlink()
    else:
        C.REGROUNDED.write_bytes(built.read_bytes())
    _use(monkeypatch, {}, {}, [], BUILD_2)      # not one of its notes is known any more
    with pytest.raises(corrections.CorrectionError, match="output of an earlier KB build"):
        C.Identity()


def test_no_value_of_a_machine_filled_menu_gets_into_the_base(world):
    reg = _never_built()
    reg["operators"][0]["parameters"].append(
        {"code": "device", "type": "menu", "default": "made up", "menuNames": ["made up"],
         "menuLabels": ["Made Up"]})
    C.REGROUNDED.write_text(json.dumps(reg), encoding="utf-8")
    kept = base_registry.load(base_registry.keep(C.REGROUNDED, world / "KB"))
    assert kept["operators"][0]["parameters"].pop() == {
        "code": "device", "type": "menu", "machine_menu": True}
    assert kept == _never_built()


# --- eval/build_gate/reground_operators.py -----------------------------------------
@pytest.fixture
def reground(world, monkeypatch):
    """The real script over the KB folder of ``world``, with no live capture."""
    monkeypatch.syspath_prepend(str(REPO / "eval" / "build_gate"))
    import reground_operators as r
    monkeypatch.setattr(r.gc, "kb_operators_json", lambda: world / "KB" / "operators.json")
    monkeypatch.setattr(r.gc, "stage_dir", lambda: C.REGROUNDED.parent)
    monkeypatch.setattr(r.gc.CanonicalMap, "load", lambda: types.SimpleNamespace(operators={}))
    monkeypatch.setattr(r.gc, "get_param_defaults",
                        lambda: types.SimpleNamespace(_params=lambda fam, name: None))
    return r.main


def test_regrounding_a_built_kb_gives_a_registry_the_build_accepts(world, monkeypatch, reground):
    _first_build(world, monkeypatch)
    _use(monkeypatch, NOTES_2, RULES_2, FIXES_2, BUILD_2)
    never_built = _outcome(C.Identity())
    C.REGROUNDED.unlink()                       # the one copy on the disk is lost
    reground()
    assert C.REGROUNDED.exists()
    again = _outcome(C.Identity())
    assert again[0]["operators"] == never_built[0]["operators"] and again[1] == never_built[1]


def test_regrounding_a_built_kb_without_its_base_leaves_the_registry_alone(
        world, monkeypatch, reground):
    _first_build(world, monkeypatch)
    (world / "KB" / base_registry.NAME).unlink()
    before = C.REGROUNDED.read_bytes()
    with pytest.raises(SystemExit, match="REGROUND REFUSED"):
        reground()
    assert C.REGROUNDED.read_bytes() == before


# --- a KB built before builds kept their base ---------------------------------------
def _lock(kb, path, content: bytes):
    (kb / "sources.lock.json").write_text(json.dumps({"inputs": [
        {"path": path, "sha256": hashlib.sha256(content).hexdigest()}]}), encoding="utf-8")


def test_the_base_can_be_put_beside_a_kb_its_lock_proves_it_for(world, monkeypatch):
    _first_build(world, monkeypatch)
    base = world / "KB" / base_registry.NAME
    kept = base.read_bytes()
    base.unlink()
    _lock(world / "KB", "New KB build/Output/build_gate/operators.regrounded.json",
          C.REGROUNDED.read_bytes())
    base_registry.main([str(world / "KB")])
    assert base.read_bytes() == kept


@pytest.mark.parametrize("path, content", [
    ("New KB build/Output/build_gate/operators.regrounded.json", b"another registry"),
    ("KB/operators.json", None),                # listed, but not what the build read
])
def test_a_registry_the_lock_does_not_prove_is_not_put_beside_a_kb(world, path, content):
    _lock(world / "KB", path, content or C.REGROUNDED.read_bytes())
    with pytest.raises(SystemExit, match="names another registry"):
        base_registry.main([str(world / "KB")])
    assert not (world / "KB" / base_registry.NAME).exists()


def test_a_release_lists_the_base():
    """fetch_vector_db.py refuses a zip that lacks a listed file, so a release cannot lose it.
    kb-v0.2.2 was published before there was one."""
    release = json.loads((REPO / "scripts" / "vector_db_release.json").read_text(encoding="utf-8"))
    assert base_registry.NAME in release["contents"] or release["tag"] == "kb-v0.2.2"
