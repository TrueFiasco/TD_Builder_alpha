"""Ticket 162: td_validate lists its messages in one order, whatever Python's hash seed.

The JSON schema library puts the names it checks under ``additionalProperties`` (an
operator's parameters) into a set. A design with two faulty parameters on one operator
got the same messages in another order from one server start to the next, so a
comparison of two answers showed a difference that was none, and which findings survive
the answer budget (ticket 150) was chance.

The schema stage now sorts: by the place, in the order the design gives its parts; then
by the rule that is broken; then by the text.

The hash seed is fixed when Python starts, so the first test asks in child processes:
this file, run as a program, answers for one design. No KB is needed.
"""
import asyncio
import contextlib
import io
import json
import os
import subprocess
import sys
import types
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from validation.schema_validator import SchemaValidator  # noqa: E402

# A list in a list is no parameter value, and the schema stage is the one that says so: an
# object like {"x": 1} is refused before it, by the sentence the build gives (ticket 166).
# The names are out of alphabetical order on purpose: the answer follows the design. Twelve
# operators: the tenth comes after the second.
FAULTY = ["period", "amp", "seed", "harmon", "exponent", "rough"]
DESIGN = {"operators": [
    {"name": f"n{i}", "type": "noise", "family": "TOP",
     "params": {name: [[i]] for name in (FAULTY if i in (2, 10) else FAULTY[:1])}}
    for i in range(12)]}
PLACES = [f"operators.{i}.parameters.{name}"
          for i in range(12) for name in (FAULTY if i in (2, 10) else FAULTY[:1])]


class _Registry:
    """Knows every operator and every parameter: only the schema stage speaks."""

    def validate_operator_type(self, family, type_name):
        return True

    def get_parameters(self, family, type_name):
        return []

    def has_parameter(self, family, type_name, name):
        return True

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def _answers(design_file):
    """The tool's answer and the command line's for one design, as they are sent."""
    import importlib

    import mcp_server as srv
    from core.format_converter import FormatConverter
    from validation.pipeline import ValidationPipeline
    registry = _Registry()
    converter = FormatConverter(
        registry=registry, component_registry=lambda: {"components": {}, "skipped": []})
    pipeline = ValidationPipeline(registry=registry)
    srv.UNIFIED_SYSTEM_ENABLED, srv._converter, srv._validator = True, converter, pipeline
    design = json.loads(Path(design_file).read_text(encoding="utf-8"))
    tool = asyncio.run(srv._dispatch_tool("td_validate", {"network": design}))[0].text

    cli = importlib.import_module("cli.td_validate")
    cli.build_validation_stack = lambda: (registry, converter, pipeline)
    sys.argv = ["td_validate.py", str(design_file), "--json"]
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        cli.main()
    return {"tool": tool, "command line": said.getvalue()}


def test_one_design_has_one_answer_under_every_hash_seed(tmp_path):
    design = tmp_path / "design.json"
    design.write_text(json.dumps(DESIGN), encoding="utf-8")
    children = {}
    for seed in ("0", "1", "2"):    # at the same time: each child loads the server
        out = tmp_path / f"answers_{seed}.json"
        children[out] = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), str(design), str(out)],
            env={**os.environ, "PYTHONHASHSEED": seed}, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    answers = []
    for out, child in children.items():
        _, err = child.communicate(timeout=300)
        assert child.returncode == 0, err.decode("utf-8", "replace")[-2000:]
        answers.append(json.loads(out.read_text(encoding="utf-8")))

    for who in ("tool", "command line"):
        said = [answer[who] for answer in answers]
        assert said[0] == said[1] == said[2], who
        errors = json.loads(said[0])["errors"]
        # only the schema stage has the order under test: a design refused before it proves nothing
        assert {(e["stage"], "location" in e) for e in errors} == {("schema", True)}, errors[0]
        assert [e["location"] for e in errors] == PLACES, who


def _said(document):
    return [(e.location, e.message) for e in SchemaValidator().validate(document).errors]


def test_the_place_then_the_rule_then_the_text():
    document = {
        "format_version": "2.0.0", "format_layer": 5,    # breaks "enum" and "type"
        "operators": [{"path": "/a b", "family": "TOP"}],
        "metadata": {"mode": "toe"},
    }
    assert _said(document) == [
        ("format_layer", "5 is not one of ['builder', 'extended', 'canonical', 'lossless']"),
        ("format_layer", "5 is not of type 'string'"),
        # the operator itself before what is in it, two of one rule by their text
        ("operators.0", "'name' is a required property"),
        ("operators.0", "'type' is a required property"),
        ("operators.0.path", "'/a b' does not match '^[a-zA-Z0-9_/]+$'"),
        # "metadata" stands after "operators" in this document
        ("metadata", "'project_name' is a required property"),
    ]


def test_a_document_that_is_no_object_still_answers():
    assert _said([]) == [("root", "[] is not of type 'object'")]


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(json.dumps(_answers(sys.argv[1])), encoding="utf-8")
