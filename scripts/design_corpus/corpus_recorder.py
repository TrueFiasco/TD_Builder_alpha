"""Record every design a test run builds or validates (a pytest plugin).

``collect.py --tests`` runs the tests with it. By hand:

    set TD_CORPUS_OUT=<folder>\\corpus.jsonl
    set PYTHONPATH=scripts\\design_corpus
    py -3.11 -m pytest -p corpus_recorder tests/engine tests/unit -m "not live_td" -q

Each distinct design that reaches ``ToeBuilderBridge.build_from_design``,
``ToxBuilder.build_tox`` or ``FormatConverter.from_builder`` is written once, as the JSON
a tool call would carry. A design that is not plain JSON is skipped: no tool call can
send it. The tests themselves run unchanged.
"""
import copy
import hashlib
import json
import os

_SEEN = set()
_INSTALLED = False


def row(design, source: str, name=None, first_seen_as: str = "collected") -> dict:
    """One corpus line. Its id is a hash of the design's JSON with sorted keys; ``name``
    is the project or component name the build was given."""
    blob = json.dumps(design, sort_keys=True, allow_nan=False)
    return {"id": hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16],
            "first_seen_as": first_seen_as, "name": name if isinstance(name, str) else None,
            "source": source, "design": json.loads(blob)}


def read_ids(path) -> set:
    """The ids already in a corpus file (empty when there is no file)."""
    if not path or not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return {json.loads(line)["id"] for line in f if line.strip()}


def _record(kind, design, name, source):
    out = os.environ.get("TD_CORPUS_OUT")
    if not out:
        return
    try:
        line = row(design, source, name, kind)
    except (TypeError, ValueError):
        return
    if line["id"] in _SEEN:
        return
    _SEEN.add(line["id"])
    with open(out, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, sort_keys=True) + "\n")


def _source():
    return os.environ.get("PYTEST_CURRENT_TEST", "").split(" ")[0] or os.environ.get(
        "TD_CORPUS_SOURCE", "")


def install():
    """Wrap the three entry points. The repo is the working directory."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    import sys
    repo = os.environ.get("TD_CORPUS_REPO") or os.getcwd()
    if repo not in sys.path:
        sys.path.insert(0, repo)
    import bootstrap
    bootstrap.setup()
    from meta_agentic.execution import toe_builder_bridge as tbb
    from meta_agentic.execution import tox_builder as txb
    from core import format_converter as fc

    _SEEN.update(read_ids(os.environ.get("TD_CORPUS_OUT")))

    orig_toe = tbb.ToeBuilderBridge.build_from_design
    orig_tox = txb.ToxBuilder.build_tox
    orig_val = fc.FormatConverter.from_builder

    def build_from_design(self, design, project_name=None):
        _record("toe", copy.deepcopy(design), project_name, _source())
        return orig_toe(self, design, project_name)

    def build_tox(self, design, component_name=None):
        _record("tox", copy.deepcopy(design), component_name, _source())
        return orig_tox(self, design, component_name)

    def from_builder(self, builder_json):
        _record("validate", copy.deepcopy(builder_json), None, _source())
        return orig_val(self, builder_json)

    tbb.ToeBuilderBridge.build_from_design = build_from_design
    txb.ToxBuilder.build_tox = build_tox
    fc.FormatConverter.from_builder = from_builder


def pytest_configure(config):
    install()
