"""The callbacks DAT of Script POP and glTF In COMP (ticket 103).

Made in TouchDesigner, both come with a Text DAT docked below them that their `callbacks`
parameter names. The builder's docking table (KB/docked_dats.json) had no entry for them, so
a Script POP built offline had nowhere to put its code. The last test goes over every
operator of the KB that has a `callbacks` parameter and holds the reason for each one the
table leaves out.
"""
import copy
import hashlib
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

from core import node_layout  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from paths import KB_DOCKED_DATS, KB_ROOT  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

BOTH = [pytest.param("POP", "script", id="Script POP"),
        pytest.param("COMP", "gltfin", id="glTF In COMP")]
# (characters, md5) of the text a new operator gets, read live in TouchDesigner 2025.33550
# on 2026-12-23.
MEASURED = {"POP:script": (2079, "f2ca3d0ec70a7fb0c28bdb14a8c72e20"),
            "COMP:gltfin": (441, "b2d76fa07d6213c63190e300a14519d3")}

# Every KB operator with a `callbacks` parameter that the table leaves out, and why.
NO_HELPER_IN_TD = "TouchDesigner makes none: a new one has an empty `callbacks`"
WITHOUT_HELPER = {
    "Clip CHOP": NO_HELPER_IN_TD,
    "Movie File In TOP": NO_HELPER_IN_TD,
    "OSC Out DAT": NO_HELPER_IN_TD,
    "Point File In TOP": NO_HELPER_IN_TD,
    "UDP Out DAT": NO_HELPER_IN_TD,
    "UDT In DAT": "not in this TouchDesigner: the KB has no create token",
    "UDT Out DAT": "not in this TouchDesigner: the KB has no create token",
    "Art-Net DAT": "TouchDesigner makes one, but its text has not been read yet",
}


def _table():
    return json.loads(Path(KB_DOCKED_DATS).read_text(encoding="utf-8"))


def _build(tmp_path, *operators):
    """The folder the operators are written in; the design is copied, since the builder
    must not be handed one a later assertion reads."""
    design = copy.deepcopy({"operators": list(operators), "connections": []})
    ToxBuilder(str(tmp_path), verbose=False).build_tox(design, "t")
    return tmp_path / "t.tox.dir" / "t"


def _lines(path):
    return path.read_text(encoding="utf-8").splitlines()


def _text(path):
    """The text in the builder's binary `.text`: b"2\\n*", five numbers, length, utf-8."""
    raw = path.read_bytes()
    length, = struct.unpack(">I", raw[23:27])
    assert len(raw) == 27 + length
    return raw[27:].decode("utf-8")


def _tile(path):
    return [int(v) for v in next(ln for ln in _lines(path) if ln.startswith("tile ")).split()[1:3]]


@pytest.mark.requires_kb
@pytest.mark.parametrize("family, token", BOTH)
def test_a_new_operator_gets_its_callbacks_dat(tmp_path, family, token):
    out = _build(tmp_path, {"name": "cb", "type": token, "family": family})
    # named by `callbacks`, by its bare name: a sibling, so the reference is relative
    assert "callbacks 0 cb_callbacks" in _lines(out / "cb.parm")
    n = _lines(out / "cb_callbacks.n")
    assert n[0] == "DAT:text" and "dock cb" in n
    (x, y), (hx, hy) = _tile(out / "cb_callbacks.n"), _tile(out / "cb.n")
    assert (x, y) == (hx, hy - node_layout.DOCK_DROP)                       # straight below
    assert "language 0 python" in _lines(out / "cb_callbacks.parm")
    text = _text(out / "cb_callbacks.text")
    assert (len(text), hashlib.md5(text.encode("utf-8")).hexdigest()) == \
        MEASURED[f"{family}:{token}"]


@pytest.mark.requires_kb
@pytest.mark.parametrize("family, token", BOTH)
def test_the_code_of_the_design_goes_in_the_callbacks_dat(tmp_path, family, token):
    code = "def onCook(scriptOp):\n\tscriptOp.clear()\n\treturn\n"
    out = _build(tmp_path, {"name": "cb", "type": token, "family": family, "callbacks": code})
    assert _text(out / "cb_callbacks.text") == code
    assert "callbacks 0 cb_callbacks" in _lines(out / "cb.parm")


@pytest.mark.requires_kb
@pytest.mark.parametrize("family, token", BOTH)
def test_a_dat_the_design_names_is_the_only_one(tmp_path, family, token):
    out = _build(tmp_path,
                 {"name": "cb", "type": token, "family": family,
                  "parameters": {"callbacks": "mine"}},
                 {"name": "mine", "type": "text", "family": "DAT", "text": "x = 1\n"})
    assert not list(out.glob("cb_callbacks*"))
    assert [ln for ln in _lines(out / "cb.parm") if ln.startswith("callbacks")] == \
        ["callbacks 0 mine"]
    assert _text(out / "mine.text") == "x = 1\n"


@pytest.mark.parametrize("token, like", [("POP:script", "CHOP:script"),
                                         ("COMP:gltfin", "COMP:fbx")])
def test_the_entry_has_the_form_of_its_nearest_relative(token, like):
    """An importing COMP's callbacks DAT is hidden (showDocked off), a Script operator's is
    not. And the layout planner, which reads the same table, leaves room for one helper."""
    table = _table()
    assert [{k: v for k, v in s.items() if k != "stub"} for s in table[token]] == \
        [{k: v for k, v in s.items() if k != "stub"} for s in table[like]]
    assert node_layout.docked_slots({"name": "cb"}, token, table) == [0]


@pytest.mark.requires_kb
def test_every_operator_with_callbacks_has_an_entry_or_a_reason():
    table = _table()
    operators = json.loads((Path(KB_ROOT) / "operators.json").read_text(encoding="utf-8"))
    lacking, listed = set(), set()
    for o in operators["operators"]:
        if not any(p.get("code") == "callbacks" for p in o.get("parameters") or []):
            continue
        listed.add(o["name"])
        specs = table.get(o.get("build_token") or "") or []
        if not any(s.get("host_param") == "callbacks" for s in specs):
            lacking.add(o["name"])
    assert len(listed) > 50, "the KB's operators were not read"
    assert lacking - set(WITHOUT_HELPER) == set(), "no docking entry, and no reason for it"
    assert set(WITHOUT_HELPER) & listed - lacking == set(), "has an entry now: drop the reason"
