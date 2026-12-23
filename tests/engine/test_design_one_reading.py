"""Ticket 59, stage 2: td_validate and its checks read a design through ``core/design.py``.

Each test here is one place where a check read a design its own way and so could disagree
with the build (the walker disagreements found in the review of pull request 128, and
the nodes td_validate did not look at), now read through the one reader.

KB-free unless marked.
"""
import copy
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402
from core import input_limits, wires  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402


def _builder(tmp_path=None):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    b = ToeBuilderBridge(Path(tmp_path or "."), verbose=False)
    b._collapse = lambda name: None
    return b


def _validate_limits(node, scope=None):
    """td_validate's answer for the shared wire rules (it needs no registry)."""
    return FormatConverter._wire_input_limits(None, node, scope)


# ---------------------------------------------------------------------------
# Input limits: one token, one table of conversion operators
# ---------------------------------------------------------------------------
LIMIT_NODES = [
    ({"name": "m", "type": "math", "family": "CHOP"}, None),
    ({"name": "m", "type": "mathCHOP"}, None),
    ({"name": "m", "type": "CHOP:math"}, None),
    ({"name": "m", "type": "math"}, "audio_in"),        # the family the builder guesses
    ({"name": "l", "type": "level"}, "visual_fx"),
    ({"name": "l", "type": "Level", "family": "top"}, None),
    ({"name": "c", "type": "sopto", "family": "CHOP"}, None),
    ({"name": "g", "type": "glsl_top"}, None),
    ({"name": "x", "type": "nosuchtype", "family": "TOP"}, None),
]


@pytest.mark.parametrize("node,scope", LIMIT_NODES, ids=[f"{n['type']}@{s}" for n, s in LIMIT_NODES])
def test_td_validate_and_the_builder_ask_the_input_limits_with_one_token(node, scope):
    assert _validate_limits(node, scope) == _builder()._input_limits(node, scope)


def test_a_type_with_no_family_is_judged_by_the_family_the_builder_writes():
    # td_validate read the family the node states, found none, and did not judge the node;
    # the builder wrote a Math CHOP and judged that.
    got = _validate_limits({"name": "m", "type": "math"}, "audio_in")
    assert got is not None and got[0] == "mathCHOP"


def test_a_conversion_operator_s_first_wire_without_the_expertise_file(monkeypatch, tmp_path):
    """The builder fell back to a built-in table when the expertise file could not be read;
    td_validate had no fallback and refused the wire the build accepts."""
    import paths
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)          # no Agents/expertise there
    monkeypatch.setattr(input_limits, "_conversions", None)
    monkeypatch.setattr(input_limits, "_refs", None)
    assert input_limits.conversion_params() == input_limits.CONVERSION_DEFAULTS
    assert input_limits.reference_param("soptoCHOP") == "sop"
    node = {"name": "c", "type": "sopto", "family": "CHOP"}
    assert _validate_limits(node)[3] == "sop"
    design = {"operators": [{"name": "s", "type": "sphere", "family": "SOP"}, node],
              "connections": [{"from": "s", "to": "c"}]}
    assert wires.design_wire_problems(design, None, _validate_limits) == []


def test_the_builder_s_conversion_table_is_the_one_td_validate_reads():
    from meta_agentic.execution import toe_builder_bridge as tbb
    assert tbb.CONVERSION_OP_REQUIRED_PARAMS == input_limits.conversion_params()
    assert tbb.CONVERSION_OP_REQUIRED_PARAMS["CHOP:sopto"]["required"] == "sop"
