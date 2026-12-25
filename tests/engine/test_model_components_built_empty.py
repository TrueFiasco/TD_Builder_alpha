"""An FBX, glTF In or USD COMP is built empty, and its model comes only with a pulse (ticket 317).

A design gives the component the name of its model file. The build writes that name and nothing
inside the component, and both tools said nothing. Read in TouchDesigner 2025.33550: a built
file with one of each, the models beside it, stays empty (0 operators at once, 5 s and 20 s
later; no error, no warning), the glTF In COMP also with Auto Import on. A pulse on Import fills
each one (51, 15 and 42, 14 operators), and saved and opened again they stay filled.

So both tools say it, in one sentence from one place (``core/built_empty.py``, beside the
components of ticket 249), with the way that was read to work.
"""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import bootstrap  # noqa: E402
bootstrap.setup()

from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from core import built_empty  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

FILES = {"fbx": "models/car.fbx", "gltfin": "models/car.glb", "usd": "models/car.usd"}
SHOWN = {"fbx": "FBX COMP", "gltfin": "glTF In COMP", "usd": "USD COMP"}
SAYS = ("{0} ({1}) will be empty when the file opens: the build writes the name of its model "
        "file, and TouchDesigner makes the operators of the model inside only when its Import "
        "parameter (\"imp\") is pulsed{2}. Open the project with the file in its place, pulse "
        "Import once and save: saved, it stays filled. Import also writes a folder "
        "TDImportCache beside the project.")
AUTO = ", also with Auto Import (\"autoimport\") on, as a new one has it"
TYPES = list(FILES)


def _says(kind, where="'m'"):
    return SAYS.format(where, SHOWN[kind], AUTO if kind == "gltfin" else "")


def _model(kind, name="m", file=None, **more):
    return {"name": name, "type": f"COMP:{kind}",
            "parameters": {"file": FILES[kind] if file is None else file}, **more}


def _in(name, *ops, **more):
    return {"name": name, "type": "COMP:container", "operators": list(ops), **more}


def _build(tmp_path, design, kind="toe"):
    """(the builder, the folder its top level is written in)"""
    if kind == "tox":
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None      # only the written folder is read
        b.build_tox(design, "p")
        return b, tmp_path / "p.tox.dir" / "p"
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(design, "p")
    return b, tmp_path / "p.toe.dir" / "project1"


def _by_build(builder):
    return [w for w in builder.build_warnings if "will be empty" in w]


def _by_the_rule(design):
    """What td_validate is given to say, read without a knowledge base."""
    return built_empty.design_findings(design)


PLACES = {
    "at the top": (lambda c: {"operators": [c]}, "m"),
    "inside a component": (lambda c: {"operators": [_in("scene", c)]}, "scene/m"),
    "two components deep": (lambda c: {"operators": [_in("scene", _in("set", c))]},
                            "scene/set/m"),
    "in containers": (lambda c: {"containers": [c]}, "m"),
}


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("kind", TYPES)
def test_the_rule_says_that_it_will_be_empty(kind, place):
    put, path = PLACES[place]
    assert _by_the_rule(put(_model(kind))) == [_says(kind, f"'{path}'")]


@pytest.mark.requires_kb        # a build asks the KB for the name of each parameter it writes
@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("kind", TYPES)
def test_both_builds_say_it_in_the_same_words(tmp_path, kind, place):
    put, path = PLACES[place]
    design = put(_model(kind))
    said = [_says(kind, f"'{path}'")]
    assert _by_the_rule(design) == said
    for mode in ("toe", "tox"):
        builder, root = _build(tmp_path / mode, design, mode)
        assert _by_build(builder) == said
        assert (root / f"{path}.n").is_file() and not list((root / path).glob("*.n"))
        assert f"file 0 {FILES[kind]}" in (root / f"{path}.parm").read_text(encoding="utf-8")


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind", TYPES)
def test_td_validate_says_it_as_a_warning(kind):
    report = TDRulesValidator().validate(FormatConverter().from_builder({"operators": [
        _model(kind)]}))
    said = [w for w in report.warnings if w.code == "COMPONENT_BUILT_EMPTY"]
    assert [w.message for w in said] == [_says(kind)] and not report.errors


@pytest.mark.parametrize("word", [
    {"type": "fbx", "family": "COMP"}, {"type": "fbxCOMP"}, {"type": "fbx_comp"},
    {"type": "FBX COMP"}, {"type": "FBX", "family": "COMP"}])
def test_however_the_type_is_spelled(word):
    design = {"operators": [{"name": "m", **word, "parameters": {"file": "a.fbx"}}]}
    assert _by_the_rule(design) == [_says("fbx")]


@pytest.mark.parametrize("file", [{"value": "models/car.fbx"},
                                  {"value": "models/car.fbx", "mode": "constant"},
                                  {"expr": "project.folder + '/models/car.fbx'"}])
def test_however_the_file_is_given(file):
    assert _by_the_rule({"operators": [_model("fbx", file=file)]}) == [_says("fbx")]


LABELS = {"fbx": "fbxfile", "gltfin": "gltffile", "usd": "usdfile"}


@pytest.mark.requires_kb        # the KB says which parameter a label is
@pytest.mark.parametrize("kind", TYPES)
def test_under_the_label_the_kb_gives_the_file(tmp_path, kind):
    """The build writes "fbxfile" as ``file`` (the KB's label of it): so the rule reads it so."""
    design = {"operators": [{"type": kind, "family": "COMP", "name": "m",
                             "parameters": {LABELS[kind]: FILES[kind]}}]}
    assert _by_the_rule(design) == [_says(kind)]
    builder, top = _build(tmp_path, design)
    assert _by_build(builder) == [_says(kind)]
    assert f"file 0 {FILES[kind]}" in (top / "m.parm").read_text(encoding="utf-8")
    design["operators"][0]["parameters"] = {LABELS[kind]: ""}
    assert _by_the_rule(design) == []


UNDER_PARAMS = {"operators": [{"name": "m", "type": "COMP:usd", "params": {"file": "a.usd"}}]}
SEVERAL = {"operators": [_in("scene", *[_model("gltfin", f"g{i}") for i in range(3)],
                             _model("fbx", "car"))]}
BESIDE_A_SLIDER = {"operators": [_model("fbx"), {"name": "s", "type": "COMP:slider"}]}


def test_under_params_as_well():
    assert _by_the_rule(UNDER_PARAMS) == [_says("usd")]


def test_one_sentence_per_type_however_many_there_are():
    assert _by_the_rule(SEVERAL) == [
        _says("gltfin", "'scene/g0', 'scene/g1', 'scene/g2'"),     # operator_flags._listed
        _says("fbx", "'scene/car'")]


def test_beside_an_empty_slider_each_is_said_once():
    said = _by_the_rule(BESIDE_A_SLIDER)
    assert len(said) == 2 and said[0] == _says("fbx")
    assert said[1].startswith("'s' (Slider COMP) will be empty: ")


@pytest.mark.requires_kb
@pytest.mark.parametrize("design", [UNDER_PARAMS, SEVERAL, BESIDE_A_SLIDER],
                         ids=["under params", "several", "beside a slider"])
def test_the_build_says_what_the_rule_says(tmp_path, design):
    assert _by_build(_build(tmp_path, design)[0]) == _by_the_rule(design)


SILENT = {
    "no file": {"operators": [{"name": k, "type": f"COMP:{k}"} for k in TYPES]},
    "an empty file": {"operators": [_model(k, k, file="") for k in TYPES]},
    "an empty value": {"operators": [_model(k, k, file={"value": ""}) for k in TYPES]},
    "it lists what is inside": {"operators": [
        _model(k, k, operators=[{"name": "n", "type": "SOP:null"}]) for k in TYPES]},
    "a .tox of its own": {"operators": [_model("fbx", external_tox="car.tox")]},
    "a parameter loads its .tox": {"operators": [{"name": "m", "type": "COMP:fbx",
                                                  "parameters": {"file": "a.fbx",
                                                                 "externaltox": "car.tox"}}]},
    "a glTF Out COMP": {"operators": [{"name": "m", "type": "COMP:gltfout",
                                       "parameters": {"file": "out.glb"}}]},
    "a Geometry COMP": {"operators": [{"name": "m", "type": "COMP:geo",
                                       "parameters": {"file": "a.fbx"}}]},
    "a File In SOP": {"operators": [{"name": "m", "type": "SOP:file",
                                     "parameters": {"file": "a.fbx"}}]},
}


@pytest.mark.parametrize("case", SILENT)
def test_nothing_is_said_when_it_is_filled_or_has_no_model(case):
    assert _by_the_rule(SILENT[case]) == []


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind", TYPES)
def test_the_file_is_still_one_the_project_needs(tmp_path, kind):
    builder, _root = _build(tmp_path, {"operators": [_model(kind)]})
    assert FILES[kind] in builder.files_needed()


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind", TYPES)
def test_the_pulse_it_names_is_import_in_the_kb(kind):
    kb = json.loads((REPO / "KB" / "operators.json").read_text(encoding="utf-8"))
    ops = kb["operators"] if isinstance(kb, dict) else kb
    op, = [o for o in ops if o.get("build_token") == f"COMP:{kind}"]
    imp, = [p for p in op["parameters"] if p.get("code") == "imp"]
    assert imp.get("type") == "pulse" and imp.get("display_name") == "Import"
    if kind == "gltfin":
        assert any(p.get("code") == "autoimport" for p in op["parameters"])
