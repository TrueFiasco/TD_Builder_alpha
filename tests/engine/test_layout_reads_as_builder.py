"""Ticket 65: td_validate's layout reads a node's type and parent the way the builder does.

The layout planner (``core/node_layout.py``) decides where a node with no position goes and
which helper DATs the builder will dock under it; td_validate reads the same plan to name
overlaps before a build. Both go wrong when the planner reads a node differently from the
builder:

  * a GLSL type written without a family (``"glsl_top"``, ``"glsl"``, ...): the builder's
    alias map makes it ``TOP:glsl`` and docks three helper DATs, the planner read ``:glsl``
    and left room for one, so two such operators in a row overlapped their helpers and
    td_validate said nothing;
  * with KB/docked_dats.json missing the builder fell back to a built-in table and the
    planner to nothing;
  * the ``.tox`` builder puts an operator that names a ``"parent"`` inside that parent;
    td_validate read it at the top level and reported overlaps between nodes that do not
    share a level.

The rules these tests hold:
  * for every spelling of a GLSL type the builder accepts, two operators in a row build
    with no overlap, and the predicted tiles are the built tiles, in order;
  * where a design's own positions do overlap, td_validate and the build say the same;
  * the same holds inside a container, with the docked-DAT KB missing, and for a type whose
    family the builder takes from the container's name;
  * a ``.tox`` design using ``"parent"`` gets no overlap between levels, and the predicted
    tiles are the built ones;
  * a design that gives every position builds the same files whatever the plan says;
  * no tile number is written in the builder sources;
  * a parameter value that starts and ends with a double quote but is not one quoted token
    (``"a" + "b"``) is written as one token.

KB-free except the tests marked requires_kb (the whole td_validate stack needs
KB/operators.json).
"""
import copy
import re
import shlex
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import node_layout  # noqa: E402

_EXEC = _REPO_ROOT / "MCP/server_core/meta_agentic/execution"


def _build(tmp_path, design, tox=False):
    """Build offline with the collapse stubbed; return the builder."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = ToeBuilderBridge(Path(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
    return b


def _advisories(builder):
    return [w for w in builder.build_warnings if w.startswith("Advisory")]


def _ordered(placed):
    return {scope: list(tiles.items()) for scope, tiles in placed.items()}


def _predicted(design, tox=False):
    """What td_validate predicts: the .tox reading puts "parent" children in their parent."""
    return node_layout.design_layout(design, as_tox=tox)


def _advice(design, tox=False):
    return node_layout.design_layout_findings(design, as_tox=tox)


def _same_as_build(tmp_path, design, tox=False):
    """The predicted tiles are the built ones, in order, and so are the advisories."""
    b = _build(tmp_path, design, tox)
    assert _ordered(_predicted(design, tox)) == _ordered(b._placed)
    assert _advice(design, tox) == _advisories(b)
    return b


def _op(name, kind, family=None, **kw):
    node = {"name": name, "type": kind, **kw}
    if family:
        node["family"] = family
    return node


def _null(name, family="TOP", **kw):
    return {"name": name, "type": "null", "family": family, **kw}


# Every way the builder accepts a GLSL operator: its alias map (toe_builder_bridge
# OP_TYPE_MAP), the "glslTOP" and "TOP:glsl" forms, and type + family.
GLSL_SPELLINGS = [
    ("glsl_top", None), ("glslTOP", None), ("glsltop", None), ("glslTop", None),
    ("glsl", None), ("TOP:glsl", None), ("glsl", "TOP"), ("GLSL", "top"),
    ("glslmulti", None), ("glslmultiTOP", None), ("glslmulti_top", None), ("glslmulti", "TOP"),
    ("glsl_mat", None), ("glslMAT", None), ("glslmat", None), ("glsl", "MAT"),
    ("glslPOP", None), ("glsl", "POP"), ("glsladvanced", "POP"), ("glslcopy", "POP"),
    ("glsl", "COMP"),
]
_IDS = [f"{t}+{f}" if f else t for t, f in GLSL_SPELLINGS]
# A build that writes a parameter asks the KB for the parameter's name (operators.json).
# The builder sets one on these GLSL POPs for their docked DAT, so their builds run in the
# KB lane; the other spellings build without the KB.
_BUILD_NEEDS_KB = {("glslPOP", None), ("glsl", "POP"), ("glsladvanced", "POP")}
_BUILT = [pytest.param(t, f, id=i, marks=[pytest.mark.requires_kb] if (t, f) in _BUILD_NEEDS_KB
                       else []) for (t, f), i in zip(GLSL_SPELLINGS, _IDS)]


def _pair(kind, family, **kw):
    """Two of the operator side by side: wired in a row, or (a material takes no wire)
    stacked in one column."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    token = ToeBuilderBridge(Path("."), verbose=False)._map_op_type(kind, "project1", family)
    design = {"operators": [_op("g1", kind, family, **kw), _op("g2", kind, family)]}
    if not token.startswith("MAT:"):
        design["connections"] = [{"from": "g1", "to": "g2"}]
    return design


# ---------------------------------------------------------------------------
# A GLSL type without a family
# ---------------------------------------------------------------------------
def test_the_reported_design_builds_without_overlap_and_validate_agrees(tmp_path):
    design = {"operators": [{"name": "g1", "type": "glsl_top"}, {"name": "g2", "type": "glsltop"}],
              "connections": [{"from": "g1", "to": "g2"}]}
    b = _same_as_build(tmp_path, design)
    assert _advisories(b) == []
    top = b._placed[""]
    assert set(top) == {"g1", "g1_compute", "g1_pixel", "g1_info",
                        "g2", "g2_compute", "g2_pixel", "g2_info"}
    assert top["g1_info"][:2] != top["g2_compute"][:2]
    assert top["g2"][0] == 3 * node_layout.DOCK_STEP       # room for three helpers


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", _BUILT)
def test_two_glsl_operators_in_a_row_never_overlap_whatever_the_spelling(
        tmp_path, kind, family, tox):
    b = _same_as_build(tmp_path, _pair(kind, family), tox)
    assert _advisories(b) == []
    assert all(not node_layout.overlap_groups(t) for t in b._placed.values()), b._placed


@pytest.mark.parametrize("kind,family", _BUILT)
def test_given_positions_that_overlap_are_named_the_same_by_validate_and_build(
        tmp_path, kind, family):
    design = {"operators": [_op("g1", kind, family, position=[0, 0]),
                            _op("g2", kind, family, position=[150, 0])]}
    _same_as_build(tmp_path, design)


@pytest.mark.parametrize("kind,family", _BUILT)
def test_inside_a_container_too(tmp_path, kind, family):
    inner = _pair(kind, family)
    design = {"operators": [{"name": "c1", "type": "base", "family": "COMP", **inner}],
              "containers": [{"name": "c2", **copy.deepcopy(inner)}]}
    b = _same_as_build(tmp_path, design)
    assert _advisories(b) == []


@pytest.mark.requires_kb          # the builds write a parameter
def test_a_design_that_sets_the_shader_dat_docks_no_helper_for_it_any_spelling(tmp_path):
    for i, key in enumerate(("parameters", "params", "expressions")):
        design = _pair("glsl_top", None, **{key: {"pixeldat": "mine"}})
        b = _same_as_build(tmp_path / str(i), design)
        assert "g1_pixel" not in b._placed[""] and "g2_pixel" in b._placed[""]


def test_a_family_only_one_has_is_read_the_same(tmp_path, monkeypatch):
    # No family and not in the alias map: the KB has the word in one family, CHOP (ticket
    # 257; it was taken from the name "audio..."), and a Timer CHOP gets a docked callbacks
    # DAT. A KB of that one operator.
    from core import op_types
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {("CHOP", "timer"): "CHOP:timer"})
    design = {"containers": [{"name": "audio_in", "operators": [
        {"name": "t1", "type": "timer"}, {"name": "t2", "type": "timer"}],
        "connections": [{"from": "t1", "to": "t2"}]}]}
    b = _same_as_build(tmp_path, design)
    assert (tmp_path / "p.toe.dir/project1/audio_in/t1.n").read_text(
        encoding="utf-8").startswith("CHOP:timer\n")
    assert "t1_callbacks" in b._placed["audio_in"]
    assert _advisories(b) == []


def test_the_planner_and_the_builder_resolve_a_type_with_one_function():
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    b = ToeBuilderBridge(Path("."), verbose=False)
    for kind, family in GLSL_SPELLINGS + [("noise", "CHOP"), ("pointgenerator", "POP"),
                                          ("geometry", "COMP"), ("nosuchthing", None)]:
        node = _op("x", kind, family)
        assert node_layout.builder_type(node, "project1") == \
            b._map_op_type(kind, "project1", family), (kind, family)


def test_the_planner_loaded_by_file_reads_a_node_the_same():
    """The builder's fallback (another ``core`` package in the way) and the live client load
    node_layout by file, where there is no package to import its sibling modules from."""
    import importlib.util
    saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k.startswith("td_builder_")}
    try:
        spec = importlib.util.spec_from_file_location(
            "td_builder_node_layout", str(_REPO_ROOT / "MCP/engine/core/node_layout.py"))
        by_file = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(by_file)
        assert not by_file.__package__
        assert by_file.builder_type({"type": "glsl_top"}) == "TOP:glsl"
        for design in (_pair("glsl_top", None), PARENT_FORM):
            for tox in (False, True):
                assert by_file.design_layout(design, as_tox=tox) == \
                    node_layout.design_layout(design, as_tox=tox)
        # One copy of each sibling, the one the builder's own by-file import would hold.
        assert {"td_builder_core.op_types", "td_builder_core.design"} <= set(sys.modules)
    finally:
        for k in [k for k in sys.modules if k.startswith("td_builder_")]:
            del sys.modules[k]
        sys.modules.update(saved)


def test_the_builder_s_by_file_import_gives_one_module_per_name(monkeypatch):
    """Another package called ``core`` on the path: the builder loads the engine's core
    folder as the package ``td_builder_core``."""
    from meta_agentic.execution import toe_builder_bridge as tbb
    saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k.startswith("td_builder_")}
    try:
        # Another package called "core" is in the way: importing core.<name> fails.
        real = tbb.importlib.import_module

        def no_core(name, package=None):
            if name.startswith("core."):
                raise ImportError(name)
            return real(name, package)
        monkeypatch.setattr(tbb.importlib, "import_module", no_core)
        layout = tbb._import_engine_core("node_layout", "auto_positions")
        types = tbb._import_engine_core("op_types", "resolve")
        assert layout.__name__ == "td_builder_core.node_layout" and layout is not node_layout
        assert tbb._import_engine_core("node_layout", "auto_positions") is layout
        assert layout._sibling("op_types") is types
        from td_builder_core import wires as by_alias       # relative imports work there
        assert layout._sibling("wires") is by_alias
        assert layout.builder_type({"type": "glsl_top"}) == "TOP:glsl"
        assert layout.design_layout(PARENT_FORM, as_tox=True) == \
            node_layout.design_layout(PARENT_FORM, as_tox=True)
    finally:
        for k in [k for k in sys.modules if k.startswith("td_builder_")]:
            del sys.modules[k]
        sys.modules.update(saved)


# ---------------------------------------------------------------------------
# The docked-DAT KB missing: one fallback, not two
# ---------------------------------------------------------------------------
def test_with_the_docked_dat_kb_missing_validate_and_build_still_agree(tmp_path, monkeypatch):
    import paths
    from meta_agentic.execution import toe_builder_bridge as tbb
    missing = tmp_path / "no_such_docked_dats.json"
    monkeypatch.setattr(paths, "KB_DOCKED_DATS", missing)
    monkeypatch.setattr(tbb, "DOCKED_DATS_PATH", missing, raising=False)
    monkeypatch.setattr(tbb, "_DOCKED_DATS_CACHE", None, raising=False)
    monkeypatch.setattr(node_layout, "_DOCKED_CACHE", None)
    assert node_layout.load_docked_specs() == tbb._load_docked_dats()
    assert list(node_layout.load_docked_specs()) == ["TOP:glsl"]     # the built-in table
    b = _same_as_build(tmp_path / "build", _pair("glsl", "TOP"))
    assert {"g1_compute", "g1_pixel", "g1_info"} <= set(b._placed[""])
    assert _advisories(b) == []
    monkeypatch.undo()                       # the next test loads the real KB file again
    node_layout._DOCKED_CACHE = None


# ---------------------------------------------------------------------------
# The .tox builder's "parent" form
# ---------------------------------------------------------------------------
# Code review of December 2026, finding 12.
PARENT_FORM = {"operators": [
    _null("a", position=[0, 0]),
    {"name": "geo1", "type": "geo", "family": "COMP", "position": [300, 0]},
    {"name": "in1", "type": "in", "family": "SOP", "parent": "geo1", "position": [0, 0]}]}


def test_a_tox_design_with_the_parent_form_gets_no_false_overlap(tmp_path):
    b = _same_as_build(tmp_path, PARENT_FORM, tox=True)
    assert _advice(PARENT_FORM, tox=True) == [] == _advisories(b)
    assert set(b._placed) == {"", "geo1"} and list(b._placed["geo1"]) == ["in1"]


def test_the_toe_builder_ignores_parent_and_the_flat_reading_says_so(tmp_path):
    # A .toe build writes 'in1' at the top level, on top of 'a': the flat reading is the
    # true one there.
    b = _same_as_build(tmp_path, PARENT_FORM, tox=False)
    assert len(_advisories(b)) == 1 and "'a' and 'in1'" in _advisories(b)[0]


PARENT_FORMS = {
    "children share a spot": {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        _null("x", parent="geo1", position=[0, 0]), _null("y", parent="geo1", position=[40, 20]),
        _null("top", position=[0, 0])]},
    "implicit parent": {"operators": [
        _null("a"), _null("b"), _null("k", parent="made_up"), _null("m", parent="/p/made_up")],
        "connections": [{"from": "a", "to": "b"}, {"from": "k", "to": "m"}]},
    "glsl without a family in a parent": {"operators": [
        {"name": "fx", "type": "base", "family": "COMP"},
        {"name": "g1", "type": "glsl_top", "parent": "fx"},
        {"name": "g2", "type": "glsl", "parent": "fx"}, _null("o")],
        "connections": [{"from": "g1", "to": "g2"}]},
    "with a container beside it": {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"}, _null("s", parent="geo1"), _null("a")],
        "containers": [{"name": "c1", "operators": [_null("n")]}]},
}


@pytest.mark.parametrize("name", list(PARENT_FORMS))
def test_parent_form_tiles_are_predicted_as_the_tox_builder_writes_them(tmp_path, name):
    _same_as_build(tmp_path, PARENT_FORMS[name], tox=True)


def test_children_that_share_a_spot_inside_a_parent_are_named_in_that_parent(tmp_path):
    design = PARENT_FORMS["children share a spot"]
    got = _advice(design, tox=True)
    assert len(got) == 1 and "in 'geo1'" in got[0] and "'x' and 'y'" in got[0], got


# ---------------------------------------------------------------------------
# A design that gives every position: the plan changes nothing
# ---------------------------------------------------------------------------
def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file()}


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_a_fully_placed_design_builds_the_same_files_with_and_without_the_plan(
        tmp_path, monkeypatch, tox):
    design = {"operators": [_op("g1", "glsl_top", position=[0, 0]),
                            _op("g2", "glsl", position=[150, 0]),
                            {"name": "geo1", "type": "geo", "family": "COMP",
                             "position": [600, 0]},
                            _null("in1", parent="geo1", position=[10, 10])],
              "containers": [{"name": "c1", "position": [0, 300],
                              "operators": [_op("t1", "timer", "CHOP", position=[5, 5])]}],
              "connections": [{"from": "g1", "to": "g2"}]}
    _build(tmp_path / "with", design, tox)
    from meta_agentic.execution import toe_builder_bridge as tbb
    monkeypatch.setattr(tbb._LAYOUT, "auto_positions", lambda *a, **k: {})
    _build(tmp_path / "without", design, tox)
    assert _tree(tmp_path / "with") == _tree(tmp_path / "without")


# ---------------------------------------------------------------------------
# No tile number in the builder sources
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("source", ["toe_builder_bridge.py", "tox_builder.py"])
def test_no_builder_source_writes_a_tile_number(source):
    text = (_EXEC / source).read_text(encoding="utf-8")
    found = [line.strip() for line in text.splitlines()
             if re.search(r"\btile\s+-?\d", line) and not line.lstrip().startswith("#")]
    assert found == [], found


def test_the_root_tiles_are_written_as_before(tmp_path):
    _build(tmp_path / "toe", {"operators": [_null("a", position=[0, 0])]})
    root = tmp_path / "toe/p.toe.dir"
    assert (root / "project1.n").read_text(encoding="utf-8").splitlines()[1] == "tile 0 0 500 400"
    assert (root / "perform.n").read_text(encoding="utf-8").splitlines()[1] == "tile -200 40 160 130"
    _build(tmp_path / "tox", {"operators": [_null("a", position=[0, 0])]}, tox=True)
    assert (tmp_path / "tox/p.tox.dir/p.n").read_text(
        encoding="utf-8").splitlines()[1] == "tile 0 0 200 150"


# ---------------------------------------------------------------------------
# A value that starts and ends with a double quote
# ---------------------------------------------------------------------------
def test_a_value_of_two_quoted_parts_is_written_as_one_token():
    from meta_agentic.execution.toe_builder_bridge import _parm_line, _td_quote_token
    # TouchDesigner's own form, from a saved file:
    #   clone 49 "" "\"\" if parent().par.Extend==None else parent().par.Extend"
    assert _td_quote_token('"a" + "b"') == r'"\"a\" + \"b\""'
    line = _parm_line("text", 0, '"a" + "b"')
    assert shlex.split(line) == ["text", "0", '"a" + "b"']
    line = _parm_line("text", 49, 0, '"a"+"b"')
    assert shlex.split(line) == ["text", "49", "0", '"a"+"b"']


def test_one_quoted_token_is_still_left_as_it_is():
    from meta_agentic.execution.toe_builder_bridge import _td_quote_token
    for token in ('"tx ty tz"', '""', '"a"', r'"say \"hi\" twice"'):
        assert _td_quote_token(token) == token
    assert _td_quote_token("tx ty tz") == '"tx ty tz"'
    assert _td_quote_token("plain") == "plain"


@pytest.mark.requires_kb          # the build writes a parameter
def test_a_built_parm_line_with_two_quoted_parts_stays_one_line_of_three_tokens(tmp_path):
    design = {"operators": [{"name": "d1", "type": "text", "family": "DAT",
                             "position": [0, 0], "parameters": {"extension": '"a" + "b"'}},
                            ]}
    _build(tmp_path, design)
    parm = (tmp_path / "p.toe.dir/project1/d1.parm").read_text(encoding="utf-8").splitlines()
    line = [ln for ln in parm if ln.startswith("extension ")]
    assert len(line) == 1 and len(shlex.split(line[0])) == 3, parm


# ---------------------------------------------------------------------------
# The whole td_validate stack (KB)
# ---------------------------------------------------------------------------
def _validate(design):
    from api.validate import build_validation_stack
    _reg, conv, pipeline = build_validation_stack()
    return pipeline.validate(conv.from_builder(copy.deepcopy(design)), "t")


def _overlap_warnings(report):
    return [w.message for w in report.get_warnings() if w.code == "NODES_OVERLAP"]


@pytest.mark.requires_kb
def test_td_validate_says_what_the_build_says_for_glsl_without_a_family(tmp_path):
    inner = _pair("glsl", None)
    design = {"operators": [{"name": "c1", "type": "base", "family": "COMP", **inner}]}
    report = _validate(design)
    b = _build(tmp_path, design)
    assert _overlap_warnings(report) == _advisories(b) == []
    placed = {"operators": [{"name": "c1", "type": "base", "family": "COMP", "operators": [
        _op("g1", "glsl", position=[0, 0]), _op("g2", "glsl", position=[150, 0])]}]}
    report = _validate(placed)
    b = _build(tmp_path / "placed", placed)
    assert _overlap_warnings(report) == _advisories(b) != []
    assert "'g1_pixel' (docked to g1) and 'g2_compute' (docked to g2)" in _advisories(b)[0]


@pytest.mark.requires_kb
def test_td_validate_reads_the_parent_form_as_the_tox_builder_does(tmp_path):
    assert _overlap_warnings(_validate(PARENT_FORM)) == []
    as_tox = dict(PARENT_FORM, meta={"mode": "tox"})
    assert _overlap_warnings(_validate(as_tox)) == []
    # A design that says it is a .toe is read flat, as the .toe builder writes it.
    as_toe = dict(PARENT_FORM, meta={"mode": "toe"})
    b = _build(tmp_path, PARENT_FORM, tox=False)
    assert _overlap_warnings(_validate(as_toe)) == _advisories(b) != []
