"""A path in an edit names exactly one node, and the answer gives its real path
(ticket 191).

TouchDesigner's ``op()`` takes patterns and gives the first match, and several patterns
with a space between them. So ``delete_td_node("/project1/noise*")`` deleted one node, said
that it had failed because the pattern still found another, and deleted the next one when it
was sent again; an update changed the first match and answered for the pattern.

Since MCP API 1.20.0 the five tools that change a node refuse such a path before anything is
changed and name what it matches. The answer and the edit record hold the node's path as
TouchDesigner gives it, after a rename the new one. The reading tools take patterns as before.

HERMETIC: ``Network.op`` follows TouchDesigner's rule; no other stand-in here does.
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
import types

import pytest
from live_fakes import MODULES_DIR, load_webserver_module

api = load_webserver_module(
    os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
    "td_webserver_api_service_one_node")


class Connector:
    def __init__(self, owner, index, is_input):
        self.owner, self.index, self.isInput = owner, index, is_input
        self.isOutput, self.connections = not is_input, []
        self.inOP = self.outOP = None

    def connect(self, other):
        self.owner.network.changes.append(("connect", other.owner.path, self.owner.path))
        self.connections, other.connections = [other], [self]


class Node:
    OPType, family, id = "nullTOP", "TOP", 1
    nodeX, nodeY, nodeWidth, nodeHeight = 0, 0, 130, 90

    def __init__(self, network, path):
        self.network, self.path, self.valid, self.docked = network, path, True, []
        self.inputConnectors = [Connector(self, 0, True)]
        self.outputConnectors = [Connector(self, 0, False)]
        self.par = types.SimpleNamespace(period=types.SimpleNamespace(val=1.0, mode=None))

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]

    @name.setter
    def name(self, name):
        old, self.path = self.path, f"{posixpath.dirname(self.path)}/{name}"
        nodes = self.network.nodes
        self.network.nodes = {(self.path if p == old else p): n for p, n in nodes.items()}
        self.network.changes.append(("rename", old, self.path))

    def parent(self):
        return self.network.nodes.get(posixpath.dirname(self.path))

    def ops(self, text):
        return self.network.ops(text if text.startswith("/") else f"{self.path}/{text}")

    def op(self, text):
        return next(iter(self.ops(text)), None)

    def create(self, op_type, name=None):
        self.network.changes.append(("create", self.path, name))
        return self.network.add(f"{self.path}/{name or op_type}")

    def destroy(self):
        self.network.changes.append(("destroy", self.path))
        self.valid = False
        del self.network.nodes[self.path]

    def cook(self, force=False):
        self.network.changes.append(("cook", self.path))
        return "cooked"


class Network:
    """``op()`` as TouchDesigner answers it: the first match of a pattern, in the order the
    nodes were made; several patterns stand with a space between them."""

    def __init__(self, *paths):
        self.nodes, self.changes = {}, []
        for path in paths:
            self.add(path)

    def add(self, path):
        node = self.nodes[path] = Node(self, path)
        return node

    def ops(self, *patterns):
        found = []
        for text in " ".join(str(p) for p in patterns).split():
            # Read on 2025.33550: `//`, `/./` and `/../` lead to the node; a slash at the
            # end, or none at the start, leads to nothing.
            if not text.startswith("/") or (text.endswith("/") and text != "/"):
                continue
            wanted = posixpath.normpath("/" + text.lstrip("/"))
            for path, node in self.nodes.items():
                if (path.count("/") == wanted.count("/")
                        and fnmatch.fnmatchcase(path, wanted) and node not in found):
                    found.append(node)
        return found

    def op(self, text):
        return next(iter(self.ops(text)), None)


@pytest.fixture
def network(monkeypatch):
    net = Network("/project1", "/project1/noise1", "/project1/noise2", "/project1/level1")
    monkeypatch.setattr(api.td, "op", net.op)
    monkeypatch.setattr(api.td, "ops", net.ops)
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(), raising=False)
    monkeypatch.setattr(api.td, "parent", lambda *a: None, raising=False)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    monkeypatch.setattr(api, "_glsl_sidecar_summary", lambda *a: None)
    return net


@pytest.fixture
def service(network, monkeypatch):
    made = api.TouchDesignerApiService()
    monkeypatch.setattr(made, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(made, "_get_node_summary", lambda n, *paging: {"path": n.path})
    return made


EDITS = {
    "delete": lambda s, path: s.delete_node(path),
    "update": lambda s, path: s.update_node(path, {"period": 2.0}),
    "method": lambda s, path: s.exec_node_method(path, "cook", [], {}),
    "create": lambda s, path: s.create_node(path, "noiseTOP", "new1"),
    "wire": lambda s, path: s.wire_node(path, 0, "/project1/level1", 0),
    "wire from": lambda s, path: s.wire_node("/project1/level1", 0, path, 0),
}


def last_edit(service):
    return service.get_mutation_status()["data"]["last_mutation"]


@pytest.mark.parametrize("path", [
    "/project1/noise*", "/project1/noise?", "/project1/noise[12]",
    "/project1/noise1 /project1/noise2",
])
@pytest.mark.parametrize("edit", sorted(EDITS))
def test_a_path_that_can_match_more_than_one_node_changes_nothing(
        service, network, edit, path):
    answer = EDITS[edit](service, path)
    assert answer["success"] is False
    assert "It matches 2 nodes: /project1/noise1, /project1/noise2." in answer["error"]
    assert "Nothing was changed" in answer["error"] and path in answer["error"]
    assert network.changes == [] and len(network.nodes) == 4
    assert all(n.par.period.val == 1.0 for n in network.nodes.values())
    assert last_edit(service) is None


def test_a_name_beside_the_node_is_no_pattern_either(service, network):
    answer = service.wire_node("/project1/level1", 0, "noise*", 0)
    assert answer["success"] is False and network.changes == []
    assert "It matches 2 nodes: /project1/noise1, /project1/noise2." in answer["error"]


def test_a_pattern_with_one_match_is_refused_too(service, network):
    answer = service.delete_node("/project1/level*")
    assert answer["success"] is False and network.changes == []
    assert "It matches /project1/level1." in answer["error"]


def test_a_pattern_without_a_match_says_so(service, network):
    answer = service.delete_node("/project1/wave*")
    assert answer["success"] is False and "It matches no node." in answer["error"]


def test_at_most_ten_matches_are_named(service, network):
    for number in range(3, 26):
        network.add(f"/project1/noise{number}")
    error = service.delete_node("/project1/noise*")["error"]
    assert "It matches 25 nodes: /project1/noise1, " in error
    assert error.count("/project1/noise") == 11                  # the pattern and ten of them
    assert "/project1/noise10 and 15 more." in error


@pytest.mark.parametrize("path", [
    "/project1/noise1", " /project1/noise1 ", "/project1//noise1", "//project1/noise1",
    "/project1/./noise1", "/project1/level1/../noise1",
])
def test_every_way_to_write_one_node_s_path_works_and_the_real_one_is_answered(
        service, network, path):
    updated = service.update_node(path, {"period": 2.0})
    assert updated["success"] is True and updated["data"]["path"] == "/project1/noise1"
    assert last_edit(service)["target"] == "/project1/noise1"
    called = service.exec_node_method(path, "cook", [], {})
    assert called["success"] is True and called["data"]["path"] == "/project1/noise1"
    assert last_edit(service)["target"] == "/project1/noise1"
    wired = service.wire_node(path, 0, "/project1/level1", 0)
    assert wired["success"] is True and wired["data"]["node"] == "/project1/noise1"
    deleted = service.delete_node(path)
    assert deleted["success"] is True
    assert deleted["data"]["node"] == {"path": "/project1/noise1"}
    assert last_edit(service)["target"] == "/project1/noise1"
    assert set(network.nodes) == {"/project1", "/project1/noise2", "/project1/level1"}


@pytest.mark.parametrize("path", ["/project1/noise1/", "project1/noise1"])
def test_a_path_touchdesigner_does_not_find_changes_nothing(service, network, path):
    for answer in (service.delete_node(path), service.update_node(path, {"period": 2.0}),
                   service.exec_node_method(path, "cook", [], {})):
        assert answer["success"] is False and "not found" in answer["error"]
    assert network.changes == []


def test_after_a_delete_the_node_itself_is_looked_at(service, network):
    """A callback can make a node with the same name at once."""
    node = network.nodes["/project1/noise1"]
    node.destroy = lambda: (Node.destroy(node), network.add("/project1/noise1"))
    answer = service.delete_node("/project1/noise1")
    assert answer["success"] is True and answer["data"]["deleted"] is True


def test_a_node_that_is_still_there_was_not_deleted(service, network):
    network.nodes["/project1/noise1"].destroy = lambda: None
    answer = service.delete_node("/project1//noise1")
    assert answer["success"] is False
    assert answer["error"] == "Failed to delete node: /project1/noise1"


def test_a_rename_is_answered_with_the_new_path_and_the_editor_follows_the_node(
        service, network, monkeypatch):
    shown = []
    monkeypatch.setattr(api.follow_editor, "follow",
                        lambda parent, ui, target, run: shown.append(target))
    node = network.nodes["/project1/noise1"]
    data = service.update_node("/project1/noise1", {"name": "wave1"})["data"]
    assert data["path"] == "/project1/wave1" and data["updated"] == ["name"]
    assert last_edit(service)["target"] == "/project1/wave1"
    assert shown == [node]


def test_a_method_that_removes_its_node_is_recorded_under_the_path_it_had(service, network):
    data = service.exec_node_method("/project1/./noise1", "destroy", [], {})["data"]
    assert data["path"] == "/project1/noise1"
    assert last_edit(service)["target"] == "/project1/noise1"


def test_a_method_that_fails_is_recorded_under_the_real_path(service, network):
    def broken():
        raise ValueError("no")

    network.nodes["/project1/noise1"].broken = broken
    assert service.exec_node_method("/project1//noise1", "broken", [], {})["success"] is False
    assert last_edit(service)["target"] == "/project1/noise1"
    assert last_edit(service)["outcome"] == "error"


def test_the_reading_tools_still_take_a_pattern(service, network):
    assert service.get_node_detail("/project1/noise*")["data"] == {"path": "/project1/noise1"}
