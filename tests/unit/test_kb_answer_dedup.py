"""KB answers say each thing once (TE3, TE5).

TE3: find_parameter_usage repeated a whole example body for every hit inside
the same example (three lights in one example = three copies of a 15 KB body).
Each body now comes once; later hits in the same example carry its
example_id and a pointer to the earlier hit.

TE5: get_operator_info carried the operator description twice, as `summary`
and as a byte-identical `wiki_description` (662 of 663 operators). `summary`
is the field compact mode, the tests and the skill read; the duplicate goes,
a `wiki_description` that differs stays.

Hermetic: UnifiedGraphQuery is built without its KB load and given a fake
examples graph.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import unified_graph_query as ugq  # noqa: E402


def _body(eid):
    return {"example_id": eid, "operators": [{"name": "light1", "type": "COMP:light",
                                              "parameters": {"tz": 5}}],
            "text_explanation": "long " * 200}


class _FakeEnhanced:
    def find_parameter_examples(self, operator_type, parameter_name, limit=10):
        hits = []
        for inst, eid in (("light1", "A"), ("light2", "A"), ("light3", "A"),
                          ("light1", "B"), ("light2", "B")):
            hits.append({"parameter_name": "tz", "parameter_value": 5,
                         "operator_instance": inst, "operator_type": "COMP:light",
                         "example": _body(eid)})
        return hits[:limit]


def _kg():
    kg = ugq.UnifiedGraphQuery.__new__(ugq.UnifiedGraphQuery)
    kg.enhanced_graph_query = _FakeEnhanced()
    return kg


def test_parameter_usage_returns_each_example_body_once():
    hits = _kg().find_parameter_usage("COMP:light", "tz", 10)
    assert [h["operator_instance"] for h in hits] == ["light1", "light2", "light3",
                                                      "light1", "light2"]
    full = [h for h in hits if "operators" in h["example"]]
    assert [h["example"]["example_id"] for h in full] == ["A", "B"]
    for h in hits:
        if "operators" not in h["example"]:
            # a reference: which example, and that its body is in an earlier hit
            assert set(h["example"]) == {"example_id", "_body_in_earlier_hit"}
            assert h["example"]["_body_in_earlier_hit"] is True
            # every hit still carries its own instance, type and value
            assert h["parameter_value"] == 5 and h["operator_type"] == "COMP:light"


def _merge(wiki_desc, summary):
    kg = ugq.UnifiedGraphQuery.__new__(ugq.UnifiedGraphQuery)
    result = {"example_data": None, "wiki_data": {"description": wiki_desc, "family": "TOP"},
              "enriched_data": {"summary": summary, "family": "TOP"},
              "operator_name": "Noise TOP", "has_wiki_docs": True}
    return kg._merge_operator_info(result)


def test_operator_info_drops_a_wiki_description_identical_to_summary():
    info = _merge("", "Noise generates noise.")
    assert info["summary"] == "Noise generates noise."
    assert "wiki_description" not in info


def test_operator_info_keeps_a_wiki_description_that_differs():
    info = _merge("Wiki text.", "Enriched summary.")
    assert info["summary"] == "Enriched summary."
    assert info["wiki_description"] == "Wiki text."
