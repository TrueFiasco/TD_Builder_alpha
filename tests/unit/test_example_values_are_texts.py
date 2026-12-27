"""The parameter values an answer of the knowledge base shows are texts, not fields of a
.parm file (ticket 260).

The knowledge base took most example values from the files as they stand there, with the
file's own quotation marks and backslashes: ``"Play Sound"`` for a label, ``""`` for a link
that is empty. A design copies what an answer shows, and there such a value is a text with
quotation marks in it.

HERMETIC: hand-made graphs, no KB artifact.
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
for _p in (str(_REPO), str(_REPO / "kb_build")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402

bootstrap.setup()

import enhanced_graph_query as egq  # noqa: E402
import kb_integrity  # noqa: E402

# how the file has it -> the text TouchDesigner shows
FORMS = {
    "label": ('"Play Sound"', "Play Sound"),
    "helpdat": ('""', ""),
    "expr": ('"eval(\\"op(\'par1\').par.\\" + me.inputCell)"', 'eval("op(\'par1\').par." + me.inputCell)'),
    "expression": ('dir(sys.modules[\\"io\\"])', 'dir(sys.modules["io"])'),
    "file": ("C:\\\\media\\\\a.mov", "C:\\media\\a.mov"),
    "text": ('\ufeff"10 °C, Größe"', "10 °C, Größe"),
    "quoted": ('"\\"tx ty\\""', '"tx ty"'),        # its own quotation marks stay
    "command": ("'left'", "'left'"),
    "w": (3, 3),
}
IN_THE_FILE = {name: form for name, (form, _text) in FORMS.items()}
TEXTS = {name: text for name, (_form, text) in FORMS.items()}


def _graph(values, metadata=None) -> dict:
    """One example with one operator, as the knowledge base has it: the example and the
    operator's own node hold the same table of parameters."""
    params, inst = dict(values), "inst:COMP/buttonCOMP/example1/button5"
    nodes = {
        "op:COMP/buttonCOMP": {"type": "Operator", "id": "op:COMP/buttonCOMP",
                               "name": "buttonCOMP", "family": "COMP"},
        "ex:COMP/buttonCOMP/example1": {
            "type": "ExampleNetwork", "id": "ex:COMP/buttonCOMP/example1",
            "example_id": "COMP/buttonCOMP/example1", "operator_type": "COMP/buttonCOMP",
            "is_useful": True, "connections": [],
            "operators": [{"name": "button5", "type": "COMP:button", "parameters": params}]},
        inst: {"type": "OperatorInstance", "id": inst, "name": "button5",
               "operator_type": "COMP:button", "in_example": "COMP/buttonCOMP/example1",
               "parameters": params}}
    for name, value in params.items():
        nodes[f"param:{inst}/{name}"] = {
            "type": "ParameterConfig", "id": f"param:{inst}/{name}", "parameter_name": name,
            "value": value, "operator_instance": inst}
    edges = [{"from": "op:COMP/buttonCOMP", "to": "ex:COMP/buttonCOMP/example1",
              "type": "DEMONSTRATES"}]
    return {"nodes": nodes, "edges": edges,
            "metadata": {"version": "2.0", "type": "enhanced_graphrag", **(metadata or {})}}


def _loaded(tmp_path, graph) -> "egq.EnhancedGraphQuery":
    file = tmp_path / "graph.gpickle"
    file.write_bytes(pickle.dumps(graph))
    kb_integrity.write_receipt(tmp_path, source="test-fixture", artifacts=[file.name])
    return egq.EnhancedGraphQuery(str(file))


def _shown(query) -> list:
    """The values of the one operator in each answer that shows them."""
    example, = query.find_examples_by_operator("buttonCOMP")
    found = query.find_parameter_examples("COMP:button", "", limit=50)
    census = query.parameter_census(["COMP:button"])["configs"]
    instance = query.nodes["inst:COMP/buttonCOMP/example1/button5"]
    return [example["operators"][0]["parameters"], instance["parameters"],
            {hit["parameter_name"]: hit["parameter_value"] for hit in found},
            {config["parameter_name"]: config["value"] for config in census}]


def test_every_answer_shows_the_text_and_not_the_form_of_the_file(tmp_path):
    query = _loaded(tmp_path, _graph(IN_THE_FILE))
    assert not query.integrity_failed, query.integrity_reason
    assert _shown(query) == [TEXTS] * 4
    common = query.get_operator_info("buttonCOMP")["common_parameters"]
    assert common["label"] == ["Play Sound"] and common["helpdat"] == [""]


def test_a_knowledge_base_that_holds_texts_is_shown_as_it_is(tmp_path):
    """Read a second time, '"tx ty"' would lose the quotation marks that belong to it."""
    query = _loaded(tmp_path, _graph(TEXTS, {"parameter_values": "texts"}))
    assert _shown(query) == [TEXTS] * 4


def test_the_knowledge_base_build_writes_texts_and_says_so(tmp_path, monkeypatch):
    import common as C
    import rebuild_graph

    class Identity:
        operators, census, retired, raw = [], {"COMP": ["buttonCOMP"]}, {}, {}

        def __getattr__(self, name):
            return lambda *a, **k: None

    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / "knowledge_graph_enhanced.gpickle").write_bytes(pickle.dumps(_graph(IN_THE_FILE)))
    monkeypatch.setattr(C, "SHIPPED_KB", shipped)
    monkeypatch.setattr(rebuild_graph, "apply_lifecycle",
                        lambda *a: {"removed": [], "tagged": []})
    monkeypatch.setattr(rebuild_graph, "add_census_operator_nodes", lambda *a: {})
    again = {"name": "example2", "connections": [], "operators": [
        {"name": "text1", "type": "DAT:text", "parameters": dict(TEXTS)}]}
    out = tmp_path / "out"
    rebuild_graph.build(Identity(), out, fresh={"textDAT": [again]})
    built = pickle.loads((out / "knowledge_graph_enhanced.gpickle").read_bytes())

    nodes = built["nodes"]
    assert nodes["inst:COMP/buttonCOMP/example1/button5"]["parameters"] == TEXTS
    assert nodes["inst:DAT/textDAT/example2/text1"]["parameters"] == TEXTS, "read again: texts"
    assert _shown(_loaded(tmp_path, built)) == [TEXTS] * 4
