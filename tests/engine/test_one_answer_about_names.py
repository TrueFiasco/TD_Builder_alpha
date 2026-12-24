"""One answer about names: a first digit (ticket 240, its first half).

``core/op_names.py`` holds the names TouchDesigner takes: letters A to Z, digits and
underscores, in any order (``1noise`` is taken, measured on 2025.33550). The JSON schema of
td_validate held a second rule that refuses a first digit, so ``1n`` at the top level was
refused by td_validate only, with the schema's pattern as its reason, and built by both
builds (finding 87). The schema now takes its pattern from ``op_names``, and a test holds
the two together. (The second half, two names that differ only in letter case, is ticket
97's: pull request 258 refuses them in both tools.)
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import bootstrap  # noqa: E402

bootstrap.setup()
from core import design_parts, op_names  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

SCHEMA = _REPO_ROOT / "MCP" / "engine" / "schemas" / "unified_v2.schema.json"


def op(name, kind="noise", family="TOP", **more):
    return dict({"name": name, "type": kind, "family": family}, **more)


def comp(name, *inside):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(inside)}


def problems(design, **kw):
    return design_parts.settle(copy.deepcopy(design), **kw).problems


# ---------------------------------------------------------------------------
# One rule for the characters of a name
# ---------------------------------------------------------------------------

def _schema_name_patterns():
    """Every ``pattern`` the schema gives a property called ``name``."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "name" and isinstance(value, dict) and "pattern" in value:
                    found.append(value["pattern"])
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads(SCHEMA.read_text(encoding="utf-8")))
    return found


SAMPLES = ["noise1", "Noise1", "1n", "9", "_x", "a_b", "a b", "a-b", "a.b", "ä", "a/b", "#", ""]


def test_the_schema_takes_its_name_rule_from_op_names():
    assert _schema_name_patterns() == [op_names.PATTERN]
    for name in SAMPLES:
        assert bool(re.fullmatch(op_names.PATTERN, name)) == op_names.is_legal(name), name


# The places a name can stand: the review's designs (finding 87), and "parent"
FIRST_DIGIT = {
    "an operator at the top level": {"operators": [op("1n"), op("m", "null", inputs=["1n"])]},
    "an operator in a component": {"operators": [comp("c", op("1n"),
                                                      op("m", "null", inputs=["1n"]))]},
    "a component": {"operators": [comp("1n", op("a"))]},
    "a containers entry": {"operators": [op("a")],
                           "containers": [{"name": "1n", "operators": [op("z")]}]},
    "a palette component": {"operators": [{"name": "1n", "palette": "sliderVert"}]},
    "an operator with a parent": {"operators": [comp("p"), op("1n", parent="p")]},
    "only a digit": {"operators": [op("9"), op("m", "null", inputs=["9"])]},
}


@pytest.mark.parametrize("label", list(FIRST_DIGIT))
def test_a_first_digit_passes_the_schema_in_every_place(label):
    from validation.schema_validator import SchemaValidator
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(FIRST_DIGIT[label]))
    report = SchemaValidator().validate(network)
    assert [e.message for e in report.errors] == []
    assert problems(FIRST_DIGIT[label]) == []


# ---------------------------------------------------------------------------
# Through both tools, with the KB
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def _no_collapse():
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


def _build(server, design, folder, mode):
    with _no_collapse():
        return json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "p", "output_dir": str(folder), "mode": mode,
            "network_design": copy.deepcopy(design)}))[0].text)


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", list(FIRST_DIGIT))
def test_a_first_digit_is_taken_by_both_tools(server, tmp_path, label):
    verdict = _validate(server, FIRST_DIGIT[label])
    assert verdict["valid"] is True, verdict
    for mode in ("toe", "tox"):
        answer = _build(server, FIRST_DIGIT[label], tmp_path / mode, mode)
        assert answer["status"] == "SUCCESS", answer


ILLEGAL = ["a b", "a-b", "ä", "1n x"]


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", ILLEGAL)
def test_no_answer_shows_a_pattern(server, name):
    for design in ({"operators": [op(name)]}, {"operators": [comp("c", op(name))]},
                   {"operators": [comp(name, op("a"))]}):
        text = json.dumps(_validate(server, design))
        assert "does not match" not in text and "^[" not in text, text
