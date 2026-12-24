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
    """A node that notes its type when somebody asks what it holds."""
    asked: set = set()

    def get(self, key, default=None):
        _Node.asked.add(super().get("type"))
        return super().get(key, default)

    def __getitem__(self, key):
        _Node.asked.add(super().get("type"))
        return super().__getitem__(key)


class _ThroughAllNodes(egq.EnhancedGraphQuery):
    """Every lookup as it was before ticket 178: each question goes through all nodes."""

    def _of_type(self, kind):
        return {nid: node for nid, node in self.nodes.items() if node.get("type") == kind}


def _operator(name, family="TOP"):
    return _Node(type="Operator", id=f"op:{family}/{name}", name=name, family=family)


def _graph(size, word="word", query=egq.EnhancedGraphQuery):
    """``size`` operators, each with an example network of its own. Every third has a CHOP of
    the same name, every fifth example is not useful, every fourth pattern the same."""
    nodes, edges = {}, []
    for n in range(size):
        one, name, example = f"{word}{n}", f"{word}{n}TOP", f"ex:TOP/{word}{n}/example1"
        for node in (
                _operator(name),
                *([_operator(f"{one}CHOP", "CHOP")] if n % 3 == 1 else []),
                _Node(type="ExampleNetwork", id=example, example_id=example[3:],
                      is_useful=n % 5 != 4, operator_type=f"TOP/{name}",
                      searchable_text=f"{one} " * (1 + n % 3) + "beside a null",
                      operators=[{"type": f"TOP:{one}", "name": one, "parameters": {"size": n}},
                                 {"type": "TOP:null", "name": "null1"}],
                      connections=[{"from": one, "to": "null1"}]),
                _Node(type="OperatorInstance", id=f"inst:{n}", operator_type=f"TOP:{one}",
                      name=one, in_example=example[3:]),
                _Node(type="ParameterConfig", id=f"par:{n}", operator_instance=f"inst:{n}",
                      parameter_name="size", value=n),
                _Node(type="NetworkPattern", id=f"pat:{n}", pattern_signature=f"sig{n % 4}",
                      operator_types=[f"TOP:{one}", "TOP:null"], frequency=n)):
            nodes[node["id"]] = node
        edges += [{"type": "DEMONSTRATES", "from": f"op:TOP/{name}", "to": example},
                  {"type": "IMPLEMENTS_PATTERN", "from": example, "to": f"pat:{n // 2}"}]
    q = query.__new__(query)
    q.nodes, q.edges = nodes, edges
    q._build_edge_indices()
    return q


# Every lookup of the class: questions with an answer first, and the types of nodes it reads
LOOKUPS = {
    "find_examples_by_operator": (
        [("word1TOP",), ("word1",), ("word", 3), ("gone",)], {"Operator", "ExampleNetwork"}),
    "examples_with_operator_sets": (
        [([{"TOP:word1"}, {"TOP:null"}],), ([{"TOP:null"}], True, 3), ([{"TOP:gone"}],)],
        {"ExampleNetwork"}),
    "find_examples_by_operator_combination": (
        [(["TOP:word1", "TOP:null"],), (["ALL:null"], False, 3), (["TOP:gone"],)],
        {"ExampleNetwork"}),
    "find_parameter_examples": (
        [("word1", "size"), ("", "siz", 3), ("", "size", 3, ["TOP:word2"]), ("gone", "size")],
        {"ParameterConfig", "OperatorInstance", "ExampleNetwork"}),
    "parameter_census": (
        [(["TOP:word1", "TOP:word4"],), (["TOP:word2"], "size"), (["TOP:gone"],)],
        {"ParameterConfig", "OperatorInstance", "ExampleNetwork"}),
    "get_example": ([("TOP/word1/example1",), ("ex:TOP/word4/example1",)], {"ExampleNetwork"}),
    "find_similar_patterns": (
        [("TOP/word1/example1",), ("ex:TOP/word2/example1", 1), ("gone",)], {"ExampleNetwork"}),
    "get_network_patterns": ([(0,), (5, False), (99,)], {"NetworkPattern"}),
    "search_by_text": ([("word1",), ("null", 3), ("gone",)], {"ExampleNetwork"}),
    "get_operator_info": (
        [("word1TOP",), ("Word2 TOP",), ("ord3",), ("gone",)], {"Operator", "ExampleNetwork"}),
    "get_operators_by_family": ([("TOP",), ("chop",), ("MAT",)], {"Operator"}),
}


@pytest.mark.parametrize("lookup", LOOKUPS)
def test_the_answers_are_those_of_a_scan_of_all_nodes(lookup):
    questions, _types = LOOKUPS[lookup]
    q, before = _graph(12), _graph(12, query=_ThroughAllNodes)
    answers = [getattr(q, lookup)(*question) for question in questions]
    assert answers[0]
    assert answers == [getattr(before, lookup)(*question) for question in questions]


@pytest.mark.parametrize("lookup", LOOKUPS)
def test_a_lookup_asks_no_node_of_another_type(lookup):
    questions, types = LOOKUPS[lookup]
    q = _graph(12)
    q._of_type("Operator")                          # the nodes are sorted once
    _Node.asked = set()
    for question in questions:
        getattr(q, lookup)(*question)
    assert _Node.asked == types


def test_every_lookup_is_asked_here():
    lookups = {name for name, what in vars(egq.EnhancedGraphQuery).items()
               if callable(what) and not name.startswith("_")}
    assert lookups == {*LOOKUPS, "get_stats"}       # that one counts all nodes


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
