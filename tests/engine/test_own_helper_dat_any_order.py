"""A design's own helper DAT is linked wherever it stands in the list (ticket 160).

A design may bring its own DAT for an operator's helper and name it by the convention
(`cb_callbacks` for `cb`). Listed after the operator it was linked: the operator's `callbacks`
named it. Listed before, the build kept the DAT, said SUCCESS and wrote no link, so the
operator never ran the code. The cases go over every helper role of the docking table that
has a link parameter, so a role that joins the table is covered as well.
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
    """The folder the operators are written in, of a .tox or a .toe, at the top level or
    inside a component. The design is copied: the builder must not get the test's own."""
    operators = copy.deepcopy(operators)
    design = {"operators": operators, "connections": []} if where == "top" else \
        {"operators": [], "connections": [],
         "containers": [{"name": "box", "operators": operators, "connections": []}]}
    if kind == "tox":
        ToxBuilder(str(tmp_path), verbose=False).build_tox(design, "t")
        root = tmp_path / "t.tox.dir" / "t"
    else:
        ToeBuilderBridge(tmp_path, verbose=False).build_from_design(design, "t")
        root = tmp_path / "t.toe.dir" / "project1"
    return root if where == "top" else root / "box"


def _host(token, **extra):
    family, kind = token.split(":")
    return {"name": "cb", "type": kind, "family": family, **extra}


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
    # (an empty value is still written, on a line before the link's)
    assert _links(after, param)[-1] == f"{param} 0 {name}"
    assert given == "empty" or len(_links(after, param)) == 1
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
