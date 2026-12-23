"""Ticket 74: a component keeps its children however its type is spelled.

The builder writes an operator that is a component with children through its container
writer. Any other operator is written alone, and what it lists as children is not written
at all. Which operator counted as a component went by the spelling of ``"type"`` (a list
of names, the ``COMP:`` prefix, or family COMP) and not by the token the builder writes for
it, so ``{"name": "c", "type": "baseCOMP", "operators": [...]}`` was built as an empty
Base COMP, with no warning, and td_validate called the design valid without looking at
the children. The rule (``core/design.py`` ``is_comp_with_children``) now asks the token
resolver: an operator whose token is ``COMP:...`` is a component.

KB-free unless marked: none of these builds writes a parameter.

Review finding 33 (ticket 87): the token of the component's own node is compared with the
KB's ``build_token`` of the operator the spelling names, not with the resolver's answer,
and the byte-for-byte comparison with the ``"family": "COMP"`` spelling is made for every
spelling here. ``geometryCOMP`` and ``cameraCOMP`` kept their children in a node written
``COMP:geometry`` and ``COMP:camera``, where the KB says ``COMP:geo`` and ``COMP:cam``.
"""
import copy
import functools
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402
from core import node_layout, op_types, wires  # noqa: E402
from core.format_converter import declared_paths  # noqa: E402

# (type, family): every way a design can say "this is a component" that the token resolver
# reads as one. The first block always kept its children; the second lost them.
KEPT_BEFORE = [
    ("base", "COMP"), ("Base", "COMP"), ("COMP:base", None), ("comp:base", None),
    ("baseCOMP", "COMP"), ("replicator", "COMP"), ("COMP:replicator", None),
    ("base", None), ("container", None), ("geo", None), ("geometry", None),
    ("camera", None), ("light", None), ("null_comp", None),
]
LOST_BEFORE = [
    ("baseCOMP", None), ("basecomp", None), ("baseComp", None),
    ("containerCOMP", None), ("containercomp", None), ("containerComp", None),
    ("geometryCOMP", None), ("geometrycomp", None), ("geometryComp", None),
    ("geoCOMP", None), ("geocomp", None), ("geoComp", None),
    ("cameraCOMP", None), ("lightCOMP", None), ("nullCOMP", None), ("windowCOMP", None),
    ("replicatorCOMP", None), ("replicatorcomp", None),
    ("particlesgpu", None),             # the alias table's only COMP that no list named
]
SPELLINGS = KEPT_BEFORE + LOST_BEFORE
_IDS = [f"{t}+{f}" if f else t for t, f in SPELLINGS]
# The operator each spelling names, by the name the KB lists it under. ``particlesgpu`` is
# a word of the alias table alone (the KB has no such operator): its token is the table's.
OPERATOR = {"base": "Base COMP", "container": "Container COMP", "geo": "Geometry COMP",
            "geometry": "Geometry COMP", "camera": "Camera COMP", "light": "Light COMP",
            "null": "Null COMP", "window": "Window COMP", "replicator": "Replicator COMP"}
NOT_IN_THE_KB = {"particlesgpu": op_types.OP_TYPE_MAP["particlesgpu"]}


def _word(kind):
    """The word of a spelling: ``COMP:base``, ``baseCOMP``, ``null_comp`` -> base, null."""
    word = kind.split(":")[-1].lower().replace("_", "")
    return word[:-4] if word.endswith("comp") and len(word) > 4 else word


@functools.lru_cache(maxsize=None)
def _kb_tokens(path):
    """{operator name: build token}, read from the KB's data. Once: it is 36 MB, and the
    tests below ask for a token more than a hundred times."""
    with open(path, "r", encoding="utf-8") as f:
        return {o.get("name"): o.get("build_token") for o in json.load(f)["operators"]}


def _kb_token(kind):
    """The KB's build token of the operator a spelling names, read from the KB's data."""
    word = _word(kind)
    if word in NOT_IN_THE_KB:
        return NOT_IN_THE_KB[word]
    from paths import KB_OPERATORS
    return _kb_tokens(KB_OPERATORS)[OPERATOR[word]]


@pytest.fixture
def no_kb(monkeypatch):
    monkeypatch.setattr(op_types, "load_build_token_index", lambda: {})
# The three keys a node's children can be listed under.
CHILD_KEYS = ("operators", "network", "children")


def _top(name, **kw):
    return {"name": name, "type": "null", "family": "TOP", **kw}


def _comp(kind, family=None, key="operators", name="c", kids=None, **kw):
    kids = [_top("inside")] if kids is None else kids
    node = {"name": name, "type": kind, **kw}
    if family:
        node["family"] = family
    node[key] = {"operators": kids} if key == "network" else kids
    return node


def _build(tmp_path, design, tox=False):
    """(builder, {path below the build folder: text}) of a build that collapses nothing."""
    out = Path(tmp_path) / ("tox" if tox else "toe")
    out.mkdir(parents=True, exist_ok=True)
    if tox:
        from meta_agentic.execution.tox_builder import ToxBuilder
        b = ToxBuilder(str(out), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
        b = ToeBuilderBridge(out, verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
    files = {p.relative_to(out).as_posix(): p.read_bytes()
             for p in sorted(out.rglob("*")) if p.is_file()}
    return b, files


def _node_files(files):
    """The node files of a build, by the node's path below the root component."""
    out = {}
    for path in files:
        if path.endswith(".n"):
            parts = path[:-2].split("/")
            # <name>.toe.dir/project1/...  or  <name>.tox.dir/<name>/...
            out["/".join(parts[2:])] = files[path].decode("utf-8")
    return out


# ---------------------------------------------------------------------------
# The spellings are the resolver's
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind,family", SPELLINGS, ids=_IDS)
def test_every_spelling_here_is_a_component_to_the_token_resolver(kind, family):
    assert op_types.resolve(kind, "project1", family).startswith("COMP:")


# ---------------------------------------------------------------------------
# The children are written, in a .toe and in a .tox
# ---------------------------------------------------------------------------
def _children_kept(tmp_path, kind, family, tox):
    """Build the component under each of the three child keys; the child is written
    inside it. Returns the token of the component's own node (one for the three keys)."""
    tokens = set()
    for key in CHILD_KEYS:
        design = {"operators": [_top("a"), _comp(kind, family, key)]}
        b, files = _build(tmp_path / key, design, tox)
        nodes = _node_files(files)
        assert "c/inside" in nodes, (key, sorted(nodes))
        assert nodes["c/inside"].splitlines()[0] == "TOP:null"
        assert list(b._placed["c"]) == ["inside"]
        tokens.add(nodes["c"].splitlines()[0])
    assert len(tokens) == 1, tokens
    return tokens.pop()


@pytest.mark.requires_kb
@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", SPELLINGS, ids=_IDS)
def test_a_component_keeps_its_children_whatever_the_spelling(tmp_path, kind, family, tox):
    """... in a node of the operator the spelling names: the token is the KB's own build
    token for it, read from the KB's data, not what the resolver answers."""
    assert _children_kept(tmp_path, kind, family, tox) == _kb_token(kind), (kind, family)


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", SPELLINGS, ids=_IDS)
def test_a_component_keeps_its_children_without_the_kb(no_kb, tmp_path, kind, family, tox):
    """With no KB to ask, the word may be another (``geometryCOMP`` is written
    ``COMP:geometry``); the children are kept all the same."""
    assert _children_kept(tmp_path, kind, family, tox).startswith("COMP:")


def test_the_case_of_the_ticket(tmp_path):
    design = {"operators": [{"name": "c", "type": "baseCOMP", "operators": [
        {"name": "inside", "type": "null", "family": "TOP"}]}]}
    for tox in (False, True):
        _b, files = _build(tmp_path, design, tox)
        nodes = _node_files(files)
        assert nodes["c"].splitlines()[0] == "COMP:base"
        assert "c/inside" in nodes


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", LOST_BEFORE, ids=_IDS[len(KEPT_BEFORE):])
def test_at_any_depth(tmp_path, kind, family, tox):
    """Inside a container, inside a component of the same spelling, and two deep."""
    design = {
        "operators": [_comp(kind, family, name="outer", kids=[
            _top("a"), _comp(kind, family, "children", name="mid", kids=[
                _comp(kind, family, "network", name="deep")])])],
        "containers": [{"name": "box", "operators": [_comp(kind, family)]}]}
    b, files = _build(tmp_path, design, tox)
    nodes = _node_files(files)
    assert {"outer", "outer/a", "outer/mid", "outer/mid/deep", "outer/mid/deep/inside",
            "box", "box/c", "box/c/inside"} <= set(nodes)


@pytest.mark.requires_kb
@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", [s for s in SPELLINGS if _word(s[0]) in OPERATOR],
                         ids=lambda v: str(v))
def test_the_files_are_the_ones_the_family_spelling_builds(tmp_path, kind, family, tox):
    """``baseCOMP`` and ``base`` with family COMP are one component: every file of the
    build is the same, wires into it, wires inside it and positions included. So are
    ``geometryCOMP`` and ``geometry`` with family COMP, and every other spelling here:
    the plain spelling is the KB's own word for the operator, with the family."""
    base = _kb_token(kind).split(":", 1)[1]

    def design(as_type, as_family):
        inner = [{"name": "in1", "type": "in", "family": "TOP"}, _top("n"),
                 {"name": "out1", "type": "out", "family": "TOP"}]
        return {"operators": [
            _top("a"),
            _comp(as_type, as_family, kids=inner, connections=[
                {"from": "in1", "to": "n"}, {"from": "n", "to": "out1"}]),
            _top("z")],
            "connections": [{"from": "a", "to": "c"}, {"from": "c", "to": "z"}]}

    b1, spelled = _build(tmp_path / "spelled", design(kind, family), tox)
    b2, plain = _build(tmp_path / "plain", design(base, "COMP"), tox)
    assert sorted(spelled) == sorted(plain)
    assert spelled == plain
    assert b1.wires_written == b2.wires_written == 4
    assert b1._placed == b2._placed


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", [s for s in LOST_BEFORE if s[0].lower().startswith(
    ("base", "container"))], ids=lambda v: str(v))
def test_the_files_are_the_family_spellings_without_the_kb(no_kb, tmp_path, kind, family, tox):
    """The two spellings no table renames, with no KB to ask: the same files."""
    def design(as_type, as_family):
        return {"operators": [_top("a"), _comp(as_type, as_family), _top("z")],
                "connections": [{"from": "a", "to": "z"}]}

    _b1, spelled = _build(tmp_path / "spelled", design(kind, family), tox)
    _b2, plain = _build(tmp_path / "plain", design(kind[:-4].lower(), "COMP"), tox)
    assert spelled == plain


# ---------------------------------------------------------------------------
# Every reader of a design sees the same component
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind,family", SPELLINGS, ids=_IDS)
def test_the_reader_lists_the_children(kind, family):
    for key in CHILD_KEYS:
        node = _comp(kind, family, key)
        assert reader.is_comp_with_children(node), key
        tree = reader.read({"operators": [node]})
        assert [n.rel_path for n in tree.walk()] == ["c", "c/inside"]
        assert tree.top[0].is_container and tree.top[0].family == "COMP"


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("kind,family", SPELLINGS, ids=_IDS)
def test_td_validate_knows_the_paths_the_build_writes(tmp_path, kind, family, tox):
    design = {"operators": [_top("a"), _comp(kind, family)],
              "containers": [{"name": "box", "operators": [_comp(kind, family, "children")]}]}
    b, _files = _build(tmp_path, design, tox)
    written = {"/project1/" + "/".join(p for p in (scope, name) if p)
               for scope, tiles in b._placed.items() for name, tile in tiles.items()
               if not tile[4]}
    assert declared_paths(design, as_tox=tox) == written
    assert "/project1/c/inside" in written and "/project1/box/c/inside" in written


@pytest.mark.parametrize("kind,family", LOST_BEFORE, ids=_IDS[len(KEPT_BEFORE):])
def test_the_planner_places_what_the_build_places(tmp_path, kind, family):
    design = {"operators": [_top("a"), _comp(kind, family, kids=[_top("x"), _top("y")]),
                            _top("z")]}
    b, _files = _build(tmp_path, design)
    assert node_layout.design_layout(design) == b._placed
    assert list(b._placed["c"]) == ["x", "y"]


@pytest.mark.parametrize("kind,family", LOST_BEFORE, ids=_IDS[len(KEPT_BEFORE):])
def test_a_wire_inside_the_component_is_judged(kind, family):
    """Two wires on one input, inside the component: the shared wire check walks into a
    component by the same rule, so it now says so (it never looked inside before)."""
    design = {"operators": [_comp(kind, family, kids=[_top("x"), _top("y"), _top("n")],
                                  connections=[{"from": "x", "to": "n", "to_input": 0},
                                               {"from": "y", "to": "n", "to_input": 0}])]}
    problems = wires.design_wire_problems(design)
    assert len(problems) == 1 and "'c/n'" in problems[0], problems


# ---------------------------------------------------------------------------
# What is not a component stays one operator
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("node", [
    {"name": "n", "type": "null", "family": "TOP", "children": [{"name": "loose"}]},
    {"name": "n", "type": "compositeTOP", "operators": [{"name": "loose"}]},     # "comp" inside
    {"name": "n", "type": "comp", "family": "TOP", "operators": [{"name": "loose"}]},
    {"name": "n", "type": "TOP:comp", "operators": [{"name": "loose"}]},
    {"name": "n", "type": 5, "operators": [{"name": "loose"}]},                  # not text
    {"name": "n", "type": "baseCOMP", "external_tox": "tox/x.tox", "operators": [{"name": "k"}]},
    {"name": "n", "type": "baseCOMP"},                                          # no children
    {"name": "n", "type": "baseCOMP", "operators": []},
], ids=["null TOP", "compositeTOP", "comp of family TOP", "TOP:comp", "a type that is not text",
        "an external .tox", "no children", "an empty list"])
def test_an_operator_that_is_no_component_with_children(node):
    assert not reader.is_comp_with_children(node)


def test_the_rule_does_not_depend_on_the_container_it_is_asked_in():
    """``is_comp_with_children`` is asked without the path of the container. The resolver
    guesses a family from that path only for a type nothing else places, and the guess is
    never COMP."""
    for kind, family in SPELLINGS:
        for path in ("", "project1", "project1/audio", "project1/particle_core/visual"):
            assert op_types.resolve(kind, path, family).startswith("COMP:"), (kind, path)
    for path in ("", "project1/audio", "project1/particle", "project1/visual", "project1/comp"):
        assert not op_types.resolve("nosuchthing", path, None).startswith("COMP:")


# ---------------------------------------------------------------------------
# With the KB: every component TouchDesigner has, and td_validate's answer
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
def test_every_component_type_of_the_kb_keeps_its_children_in_every_form(tmp_path):
    index = op_types.load_build_token_index()
    names = sorted(alias for (fam, alias) in index if fam == "COMP")
    assert len(names) >= 40, names
    lost = []
    for name in names:
        for kind, family in ((name, "COMP"), (f"COMP:{name}", None), (f"{name}COMP", None),
                             (f"{name}comp", None), (f"{name}Comp", None)):
            node = _comp(kind, family)
            tree = reader.read({"operators": [node]})
            if [n.rel_path for n in tree.walk()] != ["c", "c/inside"]:
                lost.append((kind, family))
    assert not lost
    # and one build of them all, each form of each name its own component
    comps = [_comp(f"{name}COMP", name=f"c{i}") for i, name in enumerate(names)]
    for tox in (False, True):
        _b, files = _build(tmp_path, {"operators": comps}, tox)
        nodes = _node_files(files)
        assert all(f"c{i}/inside" in nodes for i in range(len(names)))


@pytest.mark.requires_kb
def test_td_validate_checks_the_children_it_did_not_see():
    """A made-up type inside a ``baseCOMP`` was not looked at: the design was valid and the
    build dropped the node. It is now an error at the child's own path."""
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    good = {"operators": [_comp("baseCOMP", kids=[{"name": "n1", "type": "noise", "family": "TOP"}])]}
    report = pipeline.validate(converter.from_builder(copy.deepcopy(good)), "t")
    assert report.valid, [str(e) for stage in report.stages for e in stage.errors]
    bad = {"operators": [_comp("baseCOMP", kids=[
        {"name": "x", "type": "nosuchoperator", "family": "TOP"}])]}
    report = pipeline.validate(converter.from_builder(copy.deepcopy(bad)), "t")
    found = [e for stage in report.stages for e in stage.errors
             if e.code == "UNKNOWN_OPERATOR_TYPE"]
    assert [e.location for e in found] == ["/project1/c/x.type"], [str(e) for e in found]
