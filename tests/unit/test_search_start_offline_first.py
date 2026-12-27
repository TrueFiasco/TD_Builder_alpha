"""The search starts without asking the network and without parsing twice (ticket 324).

The embedding model is in the local cache on every start but the first, so it is
loaded from there first; only a failed local load goes the old way. And the
server has already parsed operators.json, so the retrieval stack can be handed
its operators list. No model, no torch and no knowledge base is loaded here.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "MCP" / "server_core"
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "search"))

import retrieval_stack as rs  # noqa: E402
import unified_search as us  # noqa: E402


@pytest.fixture
def search_docs(monkeypatch):
    """search_docs with stand-ins for its two heavy imports."""
    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(SentenceTransformer=None))
    monkeypatch.setitem(sys.modules, "chromadb", SimpleNamespace())
    spec = importlib.util.spec_from_file_location("_t324_search_docs", SERVER / "search_docs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_model(local_error=None, fallback_error=None):
    """A model class that records how it was called."""
    calls = []

    class Fake:
        def __init__(self, *args, **kwargs):
            calls.append((args, kwargs))
            error = local_error if kwargs.get("local_files_only") else fallback_error
            if error is not None:
                raise error

    return Fake, calls


def test_a_cached_model_is_loaded_with_local_files_only(search_docs):
    fake, calls = _fake_model()
    model = search_docs._load_embedding_model("some/model", fake)
    assert isinstance(model, fake)
    assert calls == [(("some/model",), {"local_files_only": True})]


@pytest.mark.parametrize("local_error", [
    OSError("not in the cache"),
    ValueError("any other failure"),
    TypeError("unexpected keyword argument 'local_files_only'"),
])
def test_a_failed_local_load_goes_the_old_way(search_docs, local_error):
    fake, calls = _fake_model(local_error=local_error)
    model = search_docs._load_embedding_model("some/model", fake)
    assert isinstance(model, fake)
    assert calls == [(("some/model",), {"local_files_only": True}),
                     (("some/model",), {})]


def test_the_fallbacks_error_is_not_swallowed(search_docs):
    wanted = ConnectionError("no network")
    fake, calls = _fake_model(local_error=OSError("not in the cache"), fallback_error=wanted)
    with pytest.raises(ConnectionError) as got:
        search_docs._load_embedding_model("some/model", fake)
    assert got.value is wanted
    assert got.value.__context__ is None
    assert len(calls) == 2


def test_the_search_uses_the_two_step_load(search_docs, monkeypatch, tmp_path):
    fake, calls = _fake_model()
    monkeypatch.setattr(search_docs, "SentenceTransformer", fake)
    monkeypatch.setattr(search_docs, "open_chroma_or_refuse",
                        lambda *a: (None, SimpleNamespace(count=lambda: 1)))
    docs = search_docs.TDDocSearch(str(tmp_path / "vector_db"))
    assert isinstance(docs.model._model, fake)
    assert calls == [((docs.embedding_model,), {"local_files_only": True})]


OPERATORS = [
    {"name": "Noise TOP", "python_class": "noiseTOP_Class", "family": "TOP"},
    {"name": "Transform SOP", "python_class": "transformSOP_Class", "family": "SOP"},
    {"name": "In", "python_class": "in_Class", "family": "TOP"},  # too short for the router
]


def _build(kb_root, **kw):
    cfg = rs.RetrievalConfig()
    cfg.use_bm25 = cfg.use_rerank = False
    return rs.RetrievalStack(kb_root=kb_root, vector_search=SimpleNamespace(), config=cfg, **kw)


def _assert_names_known(stack):
    assert stack._op_by_norm == {"noisetop": OPERATORS[0], "transformsop": OPERATORS[1]}
    assert stack._op_norms_by_len == ["transformsop", "noisetop"]


def test_a_handed_in_list_is_used_and_no_file_is_read(tmp_path):
    assert not (tmp_path / "operators.json").exists()
    _assert_names_known(_build(tmp_path, operators=OPERATORS))


def test_a_handed_in_list_wins_over_the_file(tmp_path):
    (tmp_path / "operators.json").write_text("not json", encoding="utf-8")
    _assert_names_known(_build(tmp_path, operators=OPERATORS))


def test_without_a_list_the_file_is_read_as_before(tmp_path):
    (tmp_path / "operators.json").write_text(json.dumps({"operators": OPERATORS}),
                                             encoding="utf-8")
    _assert_names_known(_build(tmp_path))


class _Graph:
    """What the server's knowledge graph offers the search (unified_graph_query)."""

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def operator_identities_in(self, kb_root):
        self.asked.append(kb_root)
        return self.answer


def _broken(kb_root):
    raise OSError("no such folder")


@pytest.mark.parametrize("kwargs, expected", [
    ({"operators": OPERATORS}, OPERATORS),
    ({}, None),
    ({"operators_from": _Graph(OPERATORS)}, OPERATORS),
    # the graph read another file, or none: the stack reads its own
    ({"operators_from": _Graph(None)}, None),
    ({"operators_from": _Graph([])}, None),
    # a graph without the method (the tests' fakes), or one that fails
    ({"operators_from": SimpleNamespace(nodes=[])}, None),
    ({"operators_from": SimpleNamespace(operator_identities_in=_broken)}, None),
    # a list given outright wins
    ({"operators": OPERATORS, "operators_from": _Graph([{"name": "Other TOP"}])}, OPERATORS),
])
def test_the_adapter_passes_the_list_to_the_stack(monkeypatch, tmp_path, kwargs, expected):
    built = []
    module = SimpleNamespace(RetrievalStack=lambda **kw: built.append(kw))
    monkeypatch.setattr(us.importlib.util, "spec_from_file_location",
                        lambda *a: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda m: None)))
    monkeypatch.setattr(us.importlib.util, "module_from_spec", lambda spec: module)

    def backend(self):
        self.vector_search = self.knowledge_graph = None
        self._init_retrieval_stack()

    monkeypatch.setattr(us.UnifiedSearchAdapter, "_init_enhanced_backend", backend)
    monkeypatch.delenv("RS_DISABLE", raising=False)

    us.UnifiedSearchAdapter(vectordb_path=str(tmp_path / "vector_db"),
                            graph_path=str(tmp_path / "graph"), **kwargs)

    assert len(built) == 1
    assert built[0]["operators"] is expected



def test_the_graph_is_asked_for_the_folder_of_the_vector_store(monkeypatch, tmp_path):
    graph = _Graph(OPERATORS)
    module = SimpleNamespace(RetrievalStack=lambda **kw: None)
    monkeypatch.setattr(us.importlib.util, "spec_from_file_location",
                        lambda *a: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda m: None)))
    monkeypatch.setattr(us.importlib.util, "module_from_spec", lambda spec: module)

    def backend(self):
        self.vector_search = self.knowledge_graph = None
        self._init_retrieval_stack()

    monkeypatch.setattr(us.UnifiedSearchAdapter, "_init_enhanced_backend", backend)
    monkeypatch.delenv("RS_DISABLE", raising=False)
    us.UnifiedSearchAdapter(vectordb_path=str(tmp_path / "vector_db"),
                            graph_path=str(tmp_path / "graph"), operators_from=graph)
    assert graph.asked == [tmp_path]


# -- the server's graph hands over what it has parsed ---------------------------------

def _graph_over(folder):
    import unified_graph_query as ugq

    records = [{**o, "summary": "s", "parameters": [{"code": "one", "description": "x" * 50}]}
               for o in OPERATORS]
    (folder / "operators.json").write_text(json.dumps({"operators": records}), encoding="utf-8")
    # a graph file without a receipt loads as an empty graph: only the parsed list is asked
    (folder / "graph.gpickle").write_bytes(b"no receipt")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return ugq.UnifiedGraphQuery(graphrag_json_path=str(folder / "none.json"),
                                     enhanced_graph_path=str(folder / "graph.gpickle"),
                                     enriched_wiki_path=str(folder / "operators.json"))


def test_the_graph_gives_name_class_and_family_of_the_file_it_parsed(tmp_path):
    graph = _graph_over(tmp_path)
    assert graph.operator_identities_in(tmp_path) == OPERATORS
    # the router made from them knows the same names as the router made from the file
    _assert_names_known(_build(tmp_path / "elsewhere", operators=graph.operator_identities_in(tmp_path)))


def test_the_graph_gives_nothing_for_another_folder(tmp_path):
    graph = _graph_over(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "operators.json").write_text('{"operators": []}', encoding="utf-8")
    assert graph.operator_identities_in(other) is None
    assert graph.operator_identities_in(tmp_path / "missing") is None


def test_a_graph_that_parsed_no_file_gives_nothing(tmp_path):
    import unified_graph_query as ugq

    graph = ugq.UnifiedGraphQuery.__new__(ugq.UnifiedGraphQuery)
    assert graph.operator_identities_in(tmp_path) is None
