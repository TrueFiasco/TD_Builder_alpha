"""Ticket 178: a lookup in the example graph goes through the nodes of the type it asks for,
not through all of them, and its answer is the one it gave before.

HERMETIC: a hand-built graph, no KB artifact.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_SERVER_CORE = Path(__file__).resolve().parents[2] / "MCP" / "server_core"
if str(_SERVER_CORE) not in sys.path:
    sys.path.insert(0, str(_SERVER_CORE))

import enhanced_graph_query as egq  # noqa: E402


class _Node(dict):
    """A node that notes when somebody asks what it holds."""
    asked: set = set()

    def get(self, key, default=None):
        _Node.asked.add(self["id"])
        return super().get(key, default)


def _operator(name):
    return _Node(type="Operator", id=f"op:TOP/{name}", name=name, family="TOP")


def _graph(size, word="word"):
    nodes, edges = {}, []
    for n in range(size):
        name, example = f"{word}{n}TOP", f"ex:TOP/{word}{n}/example1"
        for node in (
                _operator(name),
                _Node(type="ExampleNetwork", id=example, example_id=example[3:], is_useful=True,
                      operator_type=f"TOP/{name}",
                      operators=[{"type": f"TOP:{word}{n}", "name": f"{word}{n}", "parameters": {"size": n}}]),
                _Node(type="OperatorInstance", id=f"inst:{n}", operator_type=f"TOP:{word}{n}"),
                _Node(type="ParameterConfig", id=f"par:{n}", operator_instance=f"inst:{n}")):
            nodes[node["id"]] = node
        edges.append({"type": "DEMONSTRATES", "from": f"op:TOP/{name}", "to": example})
    q = egq.EnhancedGraphQuery.__new__(egq.EnhancedGraphQuery)
    q.nodes, q.edges = nodes, edges
    q._build_edge_indices()
    return q


@pytest.mark.parametrize("ask", [
    lambda q: q.get_operator_info("word1TOP"),
    lambda q: q.find_examples_by_operator("word1TOP"),
    lambda q: q.get_operators_by_family("TOP"),
], ids=["info", "examples", "family"])
def test_a_question_about_an_operator_asks_no_parameter_of_an_example(ask):
    q = _graph(3)
    first = ask(q)
    _Node.asked = set()
    assert ask(q) == first and first
    assert not [nid for nid in _Node.asked if nid.startswith(("inst:", "par:"))]


def test_a_node_added_later_is_found():
    q = _graph(2)
    assert q.get_operator_info("word2TOP") is None
    q.nodes["op:TOP/word2TOP"] = _operator("word2TOP")
    assert q.get_operator_info("word2TOP")["operator_name"] == "word2TOP"


def test_another_table_of_the_same_size_is_read():
    q, other = _graph(2), _graph(2, word="term")
    assert q.get_operator_info("word1TOP")["example_count"] == 1
    q.nodes = other.nodes
    assert q.get_operator_info("word1TOP") is None
    assert q.get_operator_info("term1TOP")["operator_name"] == "term1TOP"


def test_each_type_keeps_the_order_of_the_graph():
    q = _graph(12)
    assert [node["name"] for node in q.get_operators_by_family("TOP")] == [f"word{n}TOP" for n in range(12)]
    for kind in ("Operator", "ExampleNetwork", "OperatorInstance", "ParameterConfig"):
        assert list(q._of_type(kind)) == [nid for nid, node in q.nodes.items() if node["type"] == kind]
    assert not q._of_type("a type no node has")
