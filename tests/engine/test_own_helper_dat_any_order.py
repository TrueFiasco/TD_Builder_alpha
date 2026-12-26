"""A design's own helper DAT is linked wherever it stands in the list (ticket 160).

A design may bring its own DAT for an operator's helper and name it by the convention
(`cb_callbacks` for `cb`). Listed after the operator it was linked: the operator's `callbacks`
named it. Listed before, the build kept the DAT, said SUCCESS and wrote no link, so the
operator never ran the code. The cases go over every helper role of the docking table that
has a link parameter, so a role that joins the table is covered as well.

An operator of a helper's name that is no DAT is never linked, in either order, and the
build says that the helper is missing (ticket 167). No file of a helper the design's own
node replaces stays in the built folder.
"""
import copy
import json
import struct
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from paths import KB_DOCKED_DATS  # noqa: E402

pytestmark = pytest.mark.requires_kb

CODE = "# the design's own\nx = 1\n"


@pytest.fixture(autouse=True)
def _only_a_linked_build_is_packed(request):
    """The tests read the unpacked folder. The two with a linked build ask for
    ``can_pack``: the files it links are written with the packed one."""
    if "can_pack" not in request.fixturenames:
        request.getfixturevalue("no_packing")


def _one_operator_per_role():
    """[(operator token, the helper's table entry)]: the first operator with each link
    parameter, text and table helpers apart."""
    first = {}
    for token, specs in json.loads(Path(KB_DOCKED_DATS).read_text(encoding="utf-8")).items():
        for spec in specs:
            if spec.get("host_param"):
                first.setdefault((spec["host_param"], spec["dat"]), (token, spec))
    return list(first.values())


ROLES = [pytest.param(token, spec, id=f"{token.replace(':', '-')}-{spec['host_param']}")
         for token, spec in _one_operator_per_role()]
CHOP = "CHOP:script"


def _build(tmp_path, kind, where, operators):
    return _build_and_warnings(tmp_path, kind, where, operators)[0]


def _build_and_warnings(tmp_path, kind, where, operators):
    folder, builder = _built(tmp_path, kind, where, operators)
    return folder, builder.build_warnings


def _built(tmp_path, kind, where, operators, **more):
    """(the folder the operators are written in, the builder), of a .tox or a .toe, at the
    top level or inside a component. ``more`` are keys of the design. The design is
    copied: the builder must not get the test's own."""
    operators = copy.deepcopy(operators)
    design = {"operators": operators, "connections": []} if where == "top" else \
        {"operators": [], "connections": [],
         "containers": [{"name": "box", "operators": operators, "connections": []}]}
    design.update(more)
    if kind == "tox":
        builder = ToxBuilder(str(tmp_path), verbose=False)
        builder.build_tox(design, "t")
        root = tmp_path / "t.tox.dir" / "t"
    else:
        builder = ToeBuilderBridge(tmp_path, verbose=False)
        builder.build_from_design(design, "t")
        root = tmp_path / "t.toe.dir" / "project1"
    return root if where == "top" else root / "box", builder


def _host(token, **extra):
    family, kind = token.split(":")
    # (keep_helpers: with the DATs of the stages that do not run, ticket 337)
    return {"name": "cb", "type": kind, "family": family, "keep_helpers": True, **extra}


def _own(name, dat="text"):
    return {"name": name, "type": dat, "family": "DAT",
            **({"text": CODE} if dat == "text" else {"rows": [["own", "1"]]})}


def _parm(folder, name="cb"):
    return (folder / f"{name}.parm").read_text(encoding="utf-8").splitlines()


def _links(folder, param):
    return [ln for ln in _parm(folder) if ln.split(" ")[0] == param]


def _text(path):
    raw = path.read_bytes()
    length, = struct.unpack(">I", raw[23:27])
    assert len(raw) == 27 + length
    return raw[27:].decode("utf-8")


@pytest.mark.parametrize("given", ["absent", "empty"])
@pytest.mark.parametrize("where", ["top", "inside"])
@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("token, spec", ROLES)
def test_the_own_dat_is_linked_in_both_orders(tmp_path, token, spec, kind, where, given):
    """The design leaves the link parameter out, or gives it an empty value: not set."""
    name, param = f"cb{spec['suffix']}", spec["host_param"]
    host = _host(token) if given == "absent" else _host(token, parameters={param: ""})
    own = _own(name, spec["dat"])
    after = _build(tmp_path / "after", kind, where, [host, own])
    before = _build(tmp_path / "before", kind, where, [own, host])
    assert _links(after, param) == [f"{param} 0 {name}"]
    assert _parm(before) == _parm(after)
    # it stays the design's own: its content, and not docked by the builder
    content = ".text" if spec["dat"] == "text" else ".table"
    assert (before / (name + content)).read_bytes() == (after / (name + content)).read_bytes()
    assert "dock cb" not in (before / f"{name}.n").read_text(encoding="utf-8")


@pytest.mark.parametrize("given", ["absent", "empty"])
@pytest.mark.parametrize("param, suffix", [("pixeldat", "_pixel"), ("computedat", "_compute")])
def test_a_glsl_top_with_uniforms_is_linked_in_both_orders(tmp_path, param, suffix, given):
    """Its parameter file is written by a writer of its own."""
    host = _host("TOP:glsl", uniforms={"uScale": 1.5},
                 **({"parameters": {param: ""}} if given == "empty" else {}))
    own = _own(f"cb{suffix}")
    after = _build(tmp_path / "after", "tox", "top", [host, own])
    before = _build(tmp_path / "before", "tox", "top", [own, host])
    assert _links(after, param) == [f"{param} 0 cb{suffix}"]
    assert _parm(before) == _parm(after)
    assert _text(before / f"cb{suffix}.text") == CODE


@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("dat_first", [True, False], ids=["dat first", "operator first"])
def test_a_link_the_design_sets_is_kept(tmp_path, kind, dat_first):
    """Also when a DAT of the convention's name is there too, and none is added."""
    host = _host(CHOP, parameters={"callbacks": "mine"})
    dats = [_own("mine"), _own("cb_callbacks")]
    folder = _build(tmp_path / "both", kind, "top", dats + [host] if dat_first else [host] + dats)
    assert _links(folder, "callbacks") == ["callbacks 0 mine"]
    folder = _build(tmp_path / "one", kind, "top",
                    [_own("mine"), host] if dat_first else [host, _own("mine")])
    assert _links(folder, "callbacks") == ["callbacks 0 mine"]
    assert not list(folder.glob("cb_callbacks*"))
    assert _text(folder / "mine.text") == CODE


def test_an_operator_of_that_name_that_is_no_dat_is_not_linked(tmp_path):
    folder = _build(tmp_path, "tox", "top",
                    [{"name": "cb_callbacks", "type": "constant", "family": "CHOP"}, _host(CHOP)])
    assert _links(folder, "callbacks") == []
    assert (folder / "cb_callbacks.n").read_text(encoding="utf-8").startswith("CHOP:constant")


# ---------------------------------------------------------------------------------------
# The name is taken by a node that cannot be the helper (ticket 167)
# ---------------------------------------------------------------------------------------

NO_DAT = {"chop": {"type": "constant", "family": "CHOP"},
          "component": {"type": "base", "family": "COMP"},
          "component with children": {"type": "base", "family": "COMP", "operators": [
              {"name": "in_it", "type": "null", "family": "TOP"}]},
          "palette component": {"palette": "audioAnalysis"}}


def _files(folder, name):
    return sorted(f.name for f in folder.glob(f"{name}.*"))


@pytest.mark.parametrize("where", ["top", "inside"])
@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("token, spec", ROLES)
def test_a_node_that_is_no_dat_is_never_linked(tmp_path, token, spec, kind, where):
    name, param = f"cb{spec['suffix']}", spec["host_param"]
    host, other = _host(token), {"name": name, **NO_DAT["chop"]}
    built = {}
    for order, operators in (("before", [other, host]), ("after", [host, other])):
        folder, warnings = _build_and_warnings(tmp_path / order, kind, where, operators)
        assert _links(folder, param) == [], order
        assert _files(folder, name) == [f"{name}.n", f"{name}.parm"], order
        assert (folder / f"{name}.n").read_text(encoding="utf-8").startswith("CHOP:constant")
        about = [w for w in warnings if f"'{name}'" in w]
        assert len(about) == 1, warnings
        assert "'cb'" in about[0] and param in about[0] and "CHOP:constant" in about[0]
        built[order] = (_parm(folder), about)
    assert built["before"] == built["after"]


@pytest.mark.parametrize("what", list(NO_DAT))
@pytest.mark.parametrize("order", ["before", "after"])
def test_a_component_of_the_helpers_name_is_not_linked_either(tmp_path, what, order):
    host, other = _host(CHOP), {"name": "cb_callbacks", **copy.deepcopy(NO_DAT[what])}
    folder, warnings = _build_and_warnings(
        tmp_path, "tox", "top", [other, host] if order == "before" else [host, other])
    assert _links(folder, "callbacks") == []
    assert not (folder / "cb_callbacks.text").exists()
    assert sum("'cb_callbacks'" in w for w in warnings) == 1, warnings


@pytest.mark.parametrize("order", ["before", "after"])
def test_a_missing_info_dat_is_named_too(tmp_path, order):
    """The Info DAT has no link parameter: it is where a GLSL error is read."""
    host, other = _host("TOP:glsl"), {"name": "cb_info", "type": "null", "family": "TOP"}
    folder, warnings = _build_and_warnings(
        tmp_path, "tox", "top", [other, host] if order == "before" else [host, other])
    assert (folder / "cb_info.n").read_text(encoding="utf-8").startswith("TOP:null")
    about = [w for w in warnings if "'cb_info'" in w]
    assert len(about) == 1 and "Info DAT" in about[0], warnings
    assert _links(folder, "pixeldat") == ["pixeldat 0 cb_pixel"]


@pytest.mark.parametrize("order", ["before", "after"])
def test_the_designs_own_helper_of_a_special_kind_is_no_reason_to_warn(tmp_path, order):
    """The helper of a DMX Out POP is a DMX Map DAT, neither text nor table nor info
    (ticket 280: it was written and read as ``POP:dmxmap``, a type that does not exist)."""
    host = _host("POP:dmxout")
    own = {"name": "cb_dmxmap", "type": "dmxmap", "family": "DAT"}
    folder, warnings = _build_and_warnings(
        tmp_path, "tox", "top", [own, host] if order == "before" else [host, own])
    node = (folder / "cb_dmxmap.n").read_text(encoding="utf-8")
    assert node.startswith("DAT:dmxmap") and "dock cb" not in node
    assert not [w for w in warnings if "has no" in w]


@pytest.mark.parametrize("family", ["TOP", "SOP", "COMP"])
@pytest.mark.parametrize("order", ["before", "after"])
def test_a_text_operator_of_another_family_is_no_text_dat(tmp_path, order, family):
    """Text TOP, Text SOP and Text COMP share the type word with the Text DAT."""
    token, name, param = {"TOP": ("TOP:glsl", "cb_pixel", "pixeldat"),
                          "SOP": ("SOP:script", "cb_callbacks", "callbacks"),
                          "COMP": ("COMP:list", "cb_callbacks", "callbacks")}[family]
    host, other = _host(token), {"name": name, "type": "text", "family": family}
    folder, warnings = _build_and_warnings(
        tmp_path, "tox", "top", [other, host] if order == "before" else [host, other])
    assert (folder / f"{name}.n").read_text(encoding="utf-8").startswith(f"{family}:text")
    assert _links(folder, param) == []
    assert not (folder / f"{name}.text").exists()
    assert len([w for w in warnings if f"'{name}'" in w and f"{family}:text" in w]) == 1


@pytest.mark.parametrize("dat, token, param, suffix", [
    ("table", CHOP, "callbacks", "_callbacks"), ("text", "TOP:convolve", "dat", None)])
def test_a_dat_of_the_other_kind_is_linked_and_no_file_is_left(tmp_path, dat, token, param,
                                                               suffix):
    """A Table DAT where the helper is a Text DAT, and the other way round."""
    if suffix is None:
        suffix, = [p.values[1]["suffix"] for p in ROLES if p.values[0] == token]
    name = f"cb{suffix}"
    host, own = _host(token), _own(name, dat)
    for order, operators in (("before", [own, host]), ("after", [host, own])):
        folder, warnings = _build_and_warnings(tmp_path / order, "tox", "top", operators)
        assert _links(folder, param) == [f"{param} 0 {name}"], order
        assert _files(folder, name) == [f"{name}.n", f"{name}.parm", f"{name}.{dat}"], order
        assert not [w for w in warnings if name in w]


@pytest.mark.parametrize("own_dat", [None, "before", "after"])
@pytest.mark.parametrize("token, spec", ROLES)
def test_an_empty_link_is_written_as_one_line(tmp_path, token, spec, own_dat):
    """An empty value counts as not set: the link alone is written, not the empty value
    on a line before it."""
    name, param = f"cb{spec['suffix']}", spec["host_param"]
    host, own = _host(token, parameters={param: ""}), _own(name, spec["dat"])
    operators = {None: [host], "before": [own, host], "after": [host, own]}[own_dat]
    folder = _build(tmp_path, "tox", "top", operators)
    assert _links(folder, param) == [f"{param} 0 {name}"]


def test_an_empty_link_with_no_dat_to_name_stays_empty(tmp_path):
    host = _host(CHOP, parameters={"callbacks": ""})
    other = {"name": "cb_callbacks", **NO_DAT["chop"]}
    for order, operators in (("before", [other, host]), ("after", [host, other])):
        folder = _build(tmp_path / order, "tox", "top", operators)
        assert _links(folder, "callbacks") == ['callbacks 0 ""'], order


# ---------------------------------------------------------------------------------------
# The design's own DAT has no text, or the build links its text files (ticket 167)
# ---------------------------------------------------------------------------------------

def _written(folder, name):
    """{file: content} of one node, without the place of its tile: that follows the order
    of the list by design."""
    got = {f.name: f.read_bytes() for f in folder.glob(f"{name}.*")}
    node = got[f"{name}.n"].splitlines()
    got[f"{name}.n"] = [line for line in node if not line.startswith(b"tile ")]
    assert len(got[f"{name}.n"]) == len(node) - 1
    return got


@pytest.mark.parametrize("where", ["top", "inside"])
@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("token, spec", ROLES)
def test_an_own_dat_without_text_holds_the_helpers_default_text(tmp_path, token, spec, kind,
                                                                where):
    """The text TouchDesigner puts in a new one, whichever of the two is listed first, and
    the build says so. It was that text when listed last and nothing when listed first."""
    name, content = f"cb{spec['suffix']}", ".text" if spec["dat"] == "text" else ".table"
    host, own = _host(token), {"name": name, "type": spec["dat"], "family": "DAT"}
    alone = _build(tmp_path / "alone", kind, where, [host])
    built = {}
    for order, operators in (("before", [own, host]), ("after", [host, own])):
        folder, builder = _built(tmp_path / order, kind, where, operators)
        built[order] = _written(folder, name)
        said = [line for line in builder.adjusted() if line.startswith(f"{name}: ")]
        assert len(said) == 1 and "default text" in said[0] and "'cb'" in said[0], order
        assert not [w for w in builder.build_warnings if name in w]
        assert _links(folder, spec["host_param"]) == [f"{spec['host_param']} 0 {name}"]
    assert built["before"] == built["after"]
    assert built["before"][name + content] == (alone / (name + content)).read_bytes()


@pytest.mark.parametrize("text", [None, CODE], ids=["no text", "its own text"])
@pytest.mark.parametrize("token, spec", ROLES)
def test_a_linked_build_leaves_no_stub_file_of_a_replaced_helper(
        tmp_path, can_pack, token, spec, text):
    """With "standalone": false the builder writes a helper's text in a file beside the
    project. The design's own DAT is no helper of the builder's: no file is made for it."""
    name = f"cb{spec['suffix']}"
    host, own = _host(token), {"name": name, "type": spec["dat"], "family": "DAT"}
    if text is not None:
        own = _own(name, spec["dat"])
    built = {}
    for order, operators in (("before", [own, host]), ("after", [host, own])):
        out = tmp_path / order
        folder, _ = _built(out, "tox", "top", operators, standalone=False)
        built[order] = _written(folder, name)
        assert (out / "t.tox").is_file()      # its linked files are written with it
        assert not [f for f in out.rglob("*") if f.is_file() and f.stem == name
                    and ".tox.dir" not in f.as_posix()], order
    assert built["before"] == built["after"]


@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("order", ["before", "after"])
@pytest.mark.parametrize("form", ["field", "parameter"])
def test_an_own_dat_that_names_a_file_keeps_that_file(tmp_path, can_pack, form, order,
                                                      standalone):
    """A DAT whose text is in a file is not a DAT without text."""
    (tmp_path / "mine.py").write_text(CODE, encoding="utf-8")
    own = {"name": "cb_callbacks", "type": "text", "family": "DAT",
           **({"file": "mine.py"} if form == "field" else {"parameters": {"file": "mine.py"}})}
    host = _host(CHOP)
    folder, builder = _built(tmp_path, "tox", "top", [own, host] if order == "before"
                             else [host, own], standalone=standalone)
    assert (tmp_path / "t.tox").is_file()     # a linked build writes over a file with it
    assert (tmp_path / "mine.py").read_text(encoding="utf-8") == CODE
    if standalone:
        assert _text(folder / "cb_callbacks.text").replace("\r\n", "\n") == CODE
    else:
        assert any(ln.startswith("file 0 ") and "mine.py" in ln
                   for ln in _parm(folder, "cb_callbacks"))
    assert not [line for line in builder.adjusted() if "default text" in line]


@pytest.mark.parametrize("kind", ["tox", "toe"])
def test_a_linked_build_without_packing_is_refused(tmp_path, kind):
    """By the fixture ``no_packing``: such a build writes none of the files it links, and
    the test above would pass whatever the builder does to `mine.py`."""
    with pytest.raises(AssertionError, match="ask for can_pack"):
        _built(tmp_path, kind, "top", [_own("mine")], standalone=False)


@pytest.mark.parametrize("turn", [0, 1, 2])
def test_a_dat_that_gets_its_text_from_another_operator_is_not_said_to_hold_the_default(
        tmp_path, turn):
    """`other` carries a text and links it to `cb_callbacks`, which is also `cb`'s helper."""
    operators = [_host(CHOP), {"name": "cb_callbacks", "type": "text", "family": "DAT"},
                 {**_host(CHOP, parameters={"callbacks": "cb_callbacks"}), "name": "other",
                  "callbacks": CODE}]
    folder, builder = _built(tmp_path, "tox", "top", operators[turn:] + operators[:turn])
    assert _text(folder / "cb_callbacks.text") == CODE
    assert _links(folder, "callbacks") == ["callbacks 0 cb_callbacks"]
    assert not [line for line in builder.adjusted() if "default text" in line]
