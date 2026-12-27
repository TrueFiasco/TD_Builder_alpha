"""Malformed GLSL `uniforms`: td_validate reports them, the builder refuses them.

Before: td_validate passed every shape, and the builder dropped a list of strings or a
bare string, wrote wrong-key dicts as "uniform0" = 0, zeroed a text value, and answered
SUCCESS. One function (engine/core/glsl_uniforms.check_uniforms) now decides for both, so
they cannot disagree; the accepted forms build exactly as before. `uniforms` on an
operator the builder does not write them for (GLSL MAT, ...) is a warning in both.
"""
import copy
import functools
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core.glsl_uniforms import check_uniforms, uniform_host  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

BAD = {
    "list of strings": ["uScale"],
    "bare string": "uScale",
    "number": 3,
    "wrong keys": [{"uniform": "uScale", "val": 2}],
    "no name": [{"value": 2}],
    "missing value": [{"name": "uScale"}],
    "text value": {"uTime": "absTime.seconds"},
    "text value in list": [{"name": "uTime", "value": "fast"}],
    "five components": {"uV": [1, 2, 3, 4, 5]},
    "empty components": {"uV": []},
    "not a finite number": {"uV": "nan"},
    "non-identifier name": {"u Scale": 1},
    "digit-first name": [{"name": "2u", "value": 1}],
    "duplicate names": [{"name": "uA", "value": 1}, {"name": "uA", "value": 2}],
    "expr not text": [{"name": "uA", "value": 0, "expr": 5}],
    "expr bad component": [{"name": "uA", "value": 0, "expr": {"q": "absTime.seconds"}}],
    "unknown type": [{"name": "uA", "value": 1, "type": "vec9"}],
    "type too narrow": [{"name": "uA", "value": [1, 2, 3], "type": "float"}],
}

GOOD = {
    "dict scalar": ({"uScale": 1.5}, [("uScale", [1.5], [None])]),
    "dict vector": ({"uColor": [1, 0, 0, 1]}, [("uColor", [1, 0, 0, 1], [None] * 4)]),
    "list": ([{"name": "uGain", "value": 1.0}], [("uGain", [1.0], [None])]),
    "list expr": ([{"name": "uTime", "value": 0, "expr": "absTime.seconds"}],
                  [("uTime", [0], ["absTime.seconds"])]),
    "list expression, no value": ([{"name": "uT", "expression": "absTime.seconds"}],
                                  [("uT", [0], ["absTime.seconds"])]),
    "per-component exprs": ([{"name": "uS", "value": [0, 0], "expr": ["a", None]}],
                            [("uS", [0, 0], ["a", None])]),
    "expr dict": ([{"name": "uC", "value": [0.1, 0.2, 0.3, 1.0], "expr": {"y": "b"}}],
                  [("uC", [0.1, 0.2, 0.3, 1.0], [None, "b", None, None])]),
    # questionable but one obvious meaning -> accepted
    "single entry without its list": ({"name": "uA", "value": 3}, [("uA", [3], [None])]),
    "dict value carrying expr": ({"uT": {"value": 0, "expr": "absTime.seconds"}},
                                 [("uT", [0], ["absTime.seconds"])]),
    "numeric string": ({"uA": "1.5"}, [("uA", [1.5], [None])]),
    "exprs wider than value": ([{"name": "uM", "value": 0, "expr": ["a", "b"]}],
                               [("uM", [0, 0], ["a", "b"])]),
    "empty": ([], []),
}


@pytest.mark.parametrize("label", sorted(BAD))
def test_bad_shapes_are_named_with_the_right_form(label):
    out, problems = check_uniforms(copy.deepcopy(BAD[label]), "px")
    assert out == [] and problems, label
    assert all("operator 'px'" in p for p in problems), problems


@pytest.mark.parametrize("label", sorted(GOOD))
def test_accepted_shapes(label):
    value, want = GOOD[label]
    before = copy.deepcopy(value)
    out, problems = check_uniforms(value, "px")
    assert problems == []
    assert [(u["name"], u["values"], u["exprs"]) for u in out] == want
    assert value == before, "the caller's design must not be changed"


def test_which_operators_take_uniforms():
    takes = [("TOP:glsl", None), ("TOP:glslTOP", None), ("glslTOP", None), ("glsl", "TOP"),
             ("glsl_top", None), ("glslmulti", "TOP"), ("glsl", None), ("POP:glsl", None),
             ("glsl", "POP"), ("glsladvanced", "POP"), ("POP:glsladv", None)]
    ignores = [("MAT:glsl", None), ("glsl", "MAT"), ("glslMAT", None), ("glsl", "COMP"),
               ("glslcopy", "POP"), ("glslselect", "POP"), ("noise", "TOP")]
    assert all(uniform_host(*t) for t in takes), [t for t in takes if not uniform_host(*t)]
    assert not any(uniform_host(*t) for t in ignores), [t for t in ignores if uniform_host(*t)]


# ---------------------------------------------------------------------------
# td_validate and the builder agree (KB)
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def _stack():
    from api.validate import build_validation_stack
    return build_validation_stack()


def _validate(design):
    _reg, conv, pipeline = _stack()
    report = pipeline.validate(conv.from_builder(copy.deepcopy(design)), "t")
    return [e.message for e in report.get_errors()], [w.message for w in report.get_warnings()]


def _build(tmp_path, design):
    from meta_agentic.execution.tox_builder import ToxBuilder
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox(copy.deepcopy(design), "u")
    return b


def _design(family, uniforms, type_="glsl"):
    return {"operators": [{"name": "px", "type": type_, "family": family,
                           "shader": "void main(){}\n", "uniforms": uniforms}]}


@pytest.mark.requires_kb
@pytest.mark.parametrize("family", ["TOP", "POP"])
@pytest.mark.parametrize("label", ["list of strings", "bare string", "wrong keys",
                                   "missing value", "text value", "five components",
                                   "non-identifier name", "duplicate names"])
def test_validator_errors_and_builder_refuses_with_the_same_message(tmp_path, family, label):
    design = _design(family, BAD[label])
    errors, _ = _validate(design)
    uniform_errors = [e for e in errors if "operator 'px'" in e]
    assert uniform_errors, f"td_validate passed {label}: {errors}"
    with pytest.raises(ValueError) as exc:
        _build(tmp_path, design)
    assert str(exc.value) == " ".join(uniform_errors)


@pytest.mark.requires_kb
def test_uniforms_inside_a_container_are_checked_too(tmp_path):
    design = {"operators": [], "containers": [
        {"name": "fx", "type": "base", "family": "COMP",
         "operators": [{"name": "px", "type": "glsl", "family": "TOP", "uniforms": ["uScale"]}]}]}
    errors, _ = _validate(design)
    assert [e for e in errors if "operator 'px'" in e], errors


@pytest.mark.requires_kb
@pytest.mark.parametrize("family", ["TOP", "POP"])
def test_accepted_forms_still_validate_and_build(tmp_path, family):
    uniforms = [{"name": "uTime", "value": 0, "expr": "absTime.seconds"},
                {"name": "uColor", "value": [1, 0, 0, 1]}]
    errors, warnings = _validate(_design(family, uniforms))
    assert not [e for e in errors if "uniform" in e], errors
    assert not [w for w in warnings if "uniform" in w], warnings
    b = _build(tmp_path, _design(family, uniforms))
    assert b.build_warnings == []
    parm = (tmp_path / "u.tox.dir" / "u" / "px.parm").read_text(encoding="utf-8")
    assert "vec0name 0 uTime" in parm and "vec1name 0 uColor" in parm
    assert "vec1valuew 0 1" in parm


@pytest.mark.requires_kb
def test_uniforms_on_a_glsl_mat_are_a_warning_in_both(tmp_path):
    design = _design("MAT", {"uScale": 1.5})
    errors, warnings = _validate(design)
    assert not [e for e in errors if "uniform" in e], errors
    assert [w for w in warnings if "operator 'px'" in w and "no effect" in w], warnings
    b = _build(tmp_path, design)
    assert [w for w in b.build_warnings if "operator 'px'" in w and "no effect" in w]


@pytest.fixture
def without_kb(monkeypatch):
    from core import param_names

    def gone(*_args, **_more):
        raise FileNotFoundError("KB/operators.json")
    for name in ("load_kb", "_by_token"):
        monkeypatch.setattr(param_names, name, gone)
    monkeypatch.setattr(param_names, "_param_cache", {})


def test_uniforms_are_one_set_without_a_kb_too(without_kb):
    """No name can be looked up, so each is what the design calls it (ticket 272)."""
    from core.glsl_uniforms import design_uniform_findings, settle
    given = {"vec0name": "uGain", "vec0valuex": 2, "uTime": {"expr": "absTime.seconds"}}
    listed, _problems = check_uniforms({"uTime": 0}, "g1")
    got = settle(listed, given, "TOP:glsl", "glsl", "g1")
    assert got.params == {"vec0name": "uGain", "vec0valuex": 2,
                          "vec1valuex": {"expr": "absTime.seconds", "value": 0}}
    assert ("vec1name", "uTime", None) in got.lines and not got.lost + got.problems
    node = {"name": "g1", "type": "glsl", "family": "TOP", "uniforms": {"uTime": 0}}
    assert design_uniform_findings({"operators": [dict(node, parameters=given)]}) == []
    assert design_uniform_findings({"operators": [dict(node, type="noise")]})[0][0] == "warning"
