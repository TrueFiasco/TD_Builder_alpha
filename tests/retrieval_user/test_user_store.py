"""W7 — user-store retrieval integration (T3/T5/T6/T8): kb-full lane.

Needs chromadb + sentence-transformers + the fetched KB (vector_db, bm25,
reranker bundle), so it runs in the nightly kb-full job (hard gate, pass
floor 12 — wired 2026-07-17; it ran in NO lane before that) and in the
local merge gate:

    py -3.11 -m pytest tests/retrieval_user -q

Covers: ingest → reload → healthy-mode retrieval; T3 zero-displacement + the
cap-binding exact-name guarantee (weird tokenization + short names, R2.2-3);
T5 incremental lifecycle incl. the degrade-in-place empty store (W2); T6
degrades (regime mismatch, corrupt manifest, no-CE dense_fallback at a >cap
store, RS_DISABLE dense-only adapter); T8 stale-summary loud warning.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("chromadb")
pytest.importorskip("sentence_transformers")

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

pytestmark = pytest.mark.requires_kb

from kb_build import user_components as uc  # noqa: E402

KB_ROOT = REPO / "KB"


def _load_by_path(name: str, rel: str):
    mod = sys.modules.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(name, str(REPO / rel))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return mod


# Collection-health probe, not a dir-exists check: a present-but-empty store
# (the chromadb create-on-open stub trap) used to sail past `vector_db.exists()`
# and ERROR confusingly inside the fixtures. Same read-only sqlite probe that
# scripts/check_deps.py delegates to (fetch_vector_db._vector_db_doc_count):
# None = not fetched, 0 = stub/unreadable, N = healthy.
_KB_DOCS = _load_by_path("td_fetch_vector_db",
                         "scripts/fetch_vector_db.py")._vector_db_doc_count(KB_ROOT / "vector_db")
if _KB_DOCS is None:
    pytest.skip("KB vector_db not fetched (no chroma.sqlite3) - "
                "run `python scripts/fetch_vector_db.py`", allow_module_level=True)
if not _KB_DOCS:
    pytest.skip("KB vector_db present but the td_unified collection is empty/unreadable "
                "(create-on-open stub trap) - refetch with `python scripts/fetch_vector_db.py`",
                allow_module_level=True)


# ---------------------------------------------------------------------------
# module-scoped heavy pieces (one model, one KB vector search, one stack)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sd():
    return _load_by_path("w7_search_docs", "MCP/server_core/search_docs.py")


@pytest.fixture(scope="module")
def rs():
    return _load_by_path("w7_retrieval_stack", "MCP/server_core/search/retrieval_stack.py")


@pytest.fixture(scope="module")
def vector_search(sd):
    return sd.TDDocSearch(str(KB_ROOT / "vector_db"))


@pytest.fixture(scope="module")
def emb_model(vector_search):
    # the RAW sentence-transformer under the _QueryEncoder (passage embedding)
    return getattr(vector_search.model, "_model", vector_search.model)


@pytest.fixture(scope="module")
def stack(rs, vector_search):
    s = rs.RetrievalStack(kb_root=KB_ROOT, vector_search=vector_search)
    yield s
    s._user = None


def _register(monkeypatch, user_dir: Path, comps: dict, model) -> None:
    """comps = {name: (summary, contained, cparm_text)} — fabricated skeletons,
    no toeexpand; upsert + one batched incremental ingest under the lock."""
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(user_dir))
    rows, hashes = [], {}
    shipped = uc.shipped_component_names()
    with uc.commit_lock():
        for name, (summary, contained, cparm) in comps.items():
            sk = {
                "manifest": {
                    "inputs": [{"name": "in1", "op_type": "CHOP:in"}],
                    "outputs": [{"name": "out1", "op_type": "CHOP:out"}],
                    "families": {"CHOP": 3}, "operator_count": 4,
                    "connection_count": 2, "interface_path": f"/{name}",
                    "wrapper": False, "summary": "",
                },
                "inner_type": "COMP:base", "subcompname": None,
                "contained_operators": sorted(contained),
                "interface_files": {"cparm": cparm, "parm_values": {}},
            }
            pars, warns = uc.custom_parameters_from_skeleton(sk)
            sk["custom_parameters"], sk["parse_warnings"] = pars, warns
            entry, _ = uc.build_entry(sk, source="project",
                                      tox_path=f"C:/proj/{name}.tox", summary=summary)
            uc.upsert_registry_entry(name, entry)
            rows.extend(uc.component_block_rows(name, entry,
                                                shadows_shipped=name in shipped))
            hashes[name] = uc.semantic_hash_of_entry(entry)
        uc.ingest_incremental(rows, hashes, model=model)


def _user_hits(results, name=None):
    out = [r for r in results if r["metadata"].get("license_tier") == "user"]
    if name is not None:
        out = [r for r in out if r["metadata"].get("name") == name]
    return out


# ---------------------------------------------------------------------------
# ingest → reload → healthy retrieval
# ---------------------------------------------------------------------------
def test_ingest_reload_and_healthy_search(stack, emb_model, tmp_path, monkeypatch):
    _register(monkeypatch, tmp_path,
              {"glowPulse": ("Audio-reactive glow pulse generator for LED strips.",
                             ["CHOP:lfo", "CHOP:math"], None)}, emb_model)
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    assert stack._user is not None and stack._user.count == 3
    # regime recorded == shipped KB regime
    man = json.loads((tmp_path / "user_index" / "manifest.json").read_text("utf-8"))
    assert man["embedding_model"].casefold() == "all-minilm-l6-v2"
    assert man["collection"] == "td_unified"
    assert set(man["semantic_hash"]) == {"glowPulse"}

    res = stack.search("audio reactive glow pulse for LED strips component", 8)
    mine = _user_hits(res, "glowPulse")
    assert mine, f"user chunk missing from results: {[r['metadata'].get('name') for r in res]}"
    if stack._reranker is not None:
        assert mine[0]["score_kind"] == "reranked"   # healthy-mode honesty (Δ1)


# ---------------------------------------------------------------------------
# T3 — zero displacement + cap-binding exact-name direct-injection
# ---------------------------------------------------------------------------
KB_QUERIES = [
    "how do I blur an image",
    "audio reactive visuals from microphone input",
    "instance geometry from a point cloud",
]

JUNK = {f"fixtureComp{i:02d}": (f"Placeholder fixture component number {i} for "
                                f"displacement testing, does nothing real.",
                                ["CHOP:math"], None)
        for i in range(11)}
JUNK["myWeirdComp_v3"] = ("Weirdly tokenized fixture comp.", ["CHOP:math"], None)
JUNK["glow"] = ("Short-named fixture comp.", ["CHOP:math"], None)


def test_t3_displacement_and_cap_binding(stack, emb_model, tmp_path, monkeypatch):
    if stack._reranker is None:
        pytest.skip("reranker bundle missing — healthy-mode displacement needs it")
    # pristine top-5 first (no user store)
    stack.reload_user_store(tmp_path / "nonexistent")
    assert stack._user is None
    pristine = {}
    for q in KB_QUERIES:
        pristine[q] = [r["metadata"].get("orig_id") or r["content"][:60]
                       for r in stack.search(q, 5)]

    _register(monkeypatch, tmp_path, JUNK, emb_model)     # 13 unrelated comps
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason

    for q in KB_QUERIES:
        got = [r["metadata"].get("orig_id") or r["content"][:60]
               for r in stack.search(q, 5)]
        assert got == pristine[q], \
            f"KB top-5 displaced for {q!r}: {got} != {pristine[q]}"

    # cap-binding half (W1b/W4, R2.2-3): with the dense cut squeezed to 3, the
    # exact-name direct-injection must still guarantee recall — including a
    # weird-tokenization name AND a short name the KB resolver's >=5 guard
    # would have dropped.
    old_top = stack.cfg.user_top
    stack.cfg.user_top = 3
    try:
        for name, q in (("myWeirdComp_v3", "configure myWeirdComp_v3 output"),
                        ("glow", "add my glow comp to the network")):
            res = stack.search(q, 10)
            assert _user_hits(res, name), \
                f"exact-name recall lost for {name!r} at RS_USER_TOP=3"
    finally:
        stack.cfg.user_top = old_top


# ---------------------------------------------------------------------------
# T5 — incremental lifecycle + degrade-in-place empty store
# ---------------------------------------------------------------------------
def test_t5_lifecycle(stack, emb_model, tmp_path, monkeypatch):
    _register(monkeypatch, tmp_path,
              {"compA": ("Fixture comp A for lifecycle.", ["CHOP:math"], None)},
              emb_model)
    _register(monkeypatch, tmp_path,
              {"compB": ("Fixture comp B for lifecycle.", ["CHOP:lfo"], None)},
              emb_model)
    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok and stack._user.count == 6 and set(stack._user.semantic_hash) == \
        {"compA", "compB"}

    # re-register B with FEWER chunks: name-scoped delete must drop the io chunk
    _register(monkeypatch, tmp_path,
              {"compB": ("Fixture comp B v2.", [], None)}, emb_model)
    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok and stack._user.count == 5
    ids = stack._user.collection.get().get("ids", [])
    assert "user:block:compb:io" not in ids and "user:block:compa:io" in ids

    # remove one comp
    uc.remove_component("compA")
    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok and stack._user.count == 2

    # remove the LAST comp -> degrade-in-place (W2): rows gone, hash map empty,
    # the DIRECTORY still exists (never deleted under open handles), and the
    # store is treated as absent — KB-only search keeps working.
    uc.remove_component("compB")
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert not ok and "empty" in reason
    assert stack._user is None
    assert (tmp_path / "user_index").is_dir(), "degrade-in-place must not delete the dir"
    man = json.loads((tmp_path / "user_index" / "manifest.json").read_text("utf-8"))
    assert man["semantic_hash"] == {}
    reg = json.loads((tmp_path / "user_components.json").read_text("utf-8"))
    assert reg["components"] == {}
    assert stack.search("blur an image", 3), "KB-only search must still work"

    # store comes back to life through the same reload path
    _register(monkeypatch, tmp_path,
              {"compC": ("Fixture comp C revival.", ["CHOP:math"], None)}, emb_model)
    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok and stack._user.count == 3


# ---------------------------------------------------------------------------
# T8 — edited-summary staleness is loud (still serves)
# ---------------------------------------------------------------------------
def test_t8_stale_summary_warns_loud(stack, emb_model, tmp_path, monkeypatch, capfd):
    _register(monkeypatch, tmp_path,
              {"staleComp": ("Original summary.", ["CHOP:math"], None)}, emb_model)
    reg_p = tmp_path / "user_components.json"
    spec = json.loads(reg_p.read_text("utf-8"))
    spec["components"]["staleComp"]["summary"] = "Edited after ingest."
    reg_p.write_text(json.dumps(spec), encoding="utf-8")

    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok, "stale text beats absent — the store must still serve"
    # F2: loud diagnostics live on STDERR — stdout is the MCP protocol channel.
    err = capfd.readouterr().err
    assert "STALE" in err and "staleComp" in err


# ---------------------------------------------------------------------------
# T6 — degrades: regime mismatch, corrupt manifest, no-CE fallback, RS_DISABLE
# ---------------------------------------------------------------------------
def test_t6_regime_mismatch_refused(stack, emb_model, tmp_path, monkeypatch):
    monkeypatch.delenv("TD_BUILDER_TRUST_KB", raising=False)   # never false-green
    _register(monkeypatch, tmp_path,
              {"mismatch": ("Regime mismatch fixture.", [], None)}, emb_model)
    mp = tmp_path / "user_index" / "manifest.json"
    man = json.loads(mp.read_text("utf-8"))
    man["embedding_model"] = "bge-large-en-v1.5"
    mp.write_text(json.dumps(man), encoding="utf-8")
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert not ok and "regime mismatch" in reason
    assert stack._user is None
    assert stack.search("blur an image", 3), "KB results unaffected"


def test_t6_corrupt_manifest_refused(stack, emb_model, tmp_path, monkeypatch):
    monkeypatch.delenv("TD_BUILDER_TRUST_KB", raising=False)
    _register(monkeypatch, tmp_path,
              {"corrupt": ("Corrupt manifest fixture.", [], None)}, emb_model)
    (tmp_path / "user_index" / "manifest.json").write_text("{not json",
                                                           encoding="utf-8")
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert not ok and "unreadable" in reason
    assert stack._user is None
    assert stack.search("blur an image", 3)


def test_t6_noce_fallback_exact_name_over_cap(rs, vector_search, emb_model,
                                              tmp_path, monkeypatch, capfd):
    """W1×W3 intersection (R2.2-1/R2.2-2): no reranker + >RS_USER_TOP store +
    exact-name query -> the direct-injected chunk (assigned dense_score=1.0,
    scaled ×RS_USER_NOCE_SCALE=4.0) must outrank every KB fallback hit
    (ceiling ≈ 3.3) and carry the honest score_kind 'dense_fallback' (Δ1).
    This doubles as the mis-scaling tripwire."""
    monkeypatch.setenv("RS_USE_RERANK", "0")
    monkeypatch.setenv("RS_USER_TOP", "3")
    comps = {f"noceFill{i}": (f"No-CE filler comp {i}.", [], None) for i in range(4)}
    comps["zetaFlowMix_v2"] = ("Fixture comp with an unrelated summary about "
                               "spreadsheet accounting.", [], None)
    _register(monkeypatch, tmp_path, comps, emb_model)

    s2 = rs.RetrievalStack(kb_root=KB_ROOT, vector_search=vector_search,
                           user_store=tmp_path / "user_index")
    assert s2._reranker is None
    # 5 comps × 2 chunks (no inventory/pars -> no io chunk) = 10 > the cap of 3
    assert s2._user is not None and s2._user.count == 10 > s2.cfg.user_top
    # F2: loud diagnostics live on STDERR — stdout is the MCP protocol channel.
    err = capfd.readouterr().err
    assert "degraded" in err and "reranker unavailable" in err   # W3 loud log

    res = s2.search("zetaFlowMix_v2 component", 8)
    mine = _user_hits(res, "zetaFlowMix_v2")
    assert mine, "exact-name recall lost in no-CE mode"
    assert mine[0]["score_kind"] == "dense_fallback"
    # the mis-scaling tripwire (R2.2-2): assigned 1.0 × RS_USER_NOCE_SCALE must
    # clear the UNBOOSTED KB fallback ceiling (dual-ladder rrf*100 ≈ 3.3) — it
    # fails if the 4.0 default ever stops doing so. (Router type-affinity can
    # legitimately lift KB chunks further on strongly build-phrased queries;
    # that headroom is what the env-tunable scale is for.) Like with like: the
    # user score carries this query's router boost, so the ceiling gets the
    # same boost — against a bare _sigmoid(3.3) the boost hid every scale down
    # to about 1.8 (CM3).
    route = s2._route("zetaFlowMix_v2 component")
    ceiling = rs._sigmoid(s2._boost_logit(3.3, mine[0]["metadata"], route))
    assert mine[0]["score"] > ceiling
    top_kb_rank = next((i for i, r in enumerate(res)
                        if r["metadata"].get("license_tier") != "user"), len(res))
    my_rank = next(i for i, r in enumerate(res)
                   if r["metadata"].get("name") == "zetaFlowMix_v2")
    assert my_rank < top_kb_rank, \
        "palette-intent exact-name query must rank the user comp first in no-CE mode"


def test_t6_rs_disable_dense_only_adapter(tmp_path, monkeypatch):
    """W6: RS_DISABLE -> retrieval_stack=None -> reload returns (False, reason);
    a register_component commit on such an install stays valid (buildable ≠
    searchable) — the handler surfaces retrievable:false with this reason."""
    monkeypatch.setenv("RS_DISABLE", "1")
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path))
    us = _load_by_path("w7_unified_search", "MCP/server_core/search/unified_search.py")
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        adapter = us.UnifiedSearchAdapter(
            vectordb_path=str(KB_ROOT / "vector_db"),
            graph_path=str(KB_ROOT / "knowledge_graph_enhanced.gpickle"),
            user_search=True)
    assert adapter.retrieval_stack is None
    ok, reason = adapter.reload_user_store()
    assert not ok and "dense-only" in reason


# ---------------------------------------------------------------------------
# A8 — the ingest regime-rewrite landmine (map ticket 04): an incremental
# re-commit must NOT silently "heal" a store the boot guard correctly refuses.
# Same-model, flags-only regime change (normalize + query_prefix) keeps the
# vector dimension fixed — the realistic same-dimension silent-poison case.
# ---------------------------------------------------------------------------
Y_NORM = {"model_id": "all-MiniLM-L6-v2", "normalize": True,
          "query_prefix": "query: "}


def _force_kb_regime(monkeypatch, rs, regime):
    """Make BOTH the ingest side (uc) and the boot-guard side (retrieval_stack)
    resolve `regime` — simulating a KB re-embed WITHOUT touching the real KB. An
    EMBEDDING_MODEL env override that disagrees with the KB manifest hard-raises
    in _resolve_embedding (search_docs.py), so monkeypatch is the only clean
    lever that flips both surfaces uniformly."""
    monkeypatch.setattr(uc, "_resolve_user_regime", lambda: dict(regime))
    monkeypatch.setattr(rs._search_docs_mod(), "_resolve_embedding",
                        lambda root: dict(regime))


def test_a8_recommit_does_not_silently_heal(stack, rs, emb_model, tmp_path,
                                            monkeypatch):
    monkeypatch.delenv("TD_BUILDER_TRUST_KB", raising=False)   # never false-green
    _register(monkeypatch, tmp_path,
              {"heal": ("A8 silent-heal fixture.", ["CHOP:math"], None)}, emb_model)
    mp = tmp_path / "user_index" / "manifest.json"
    man_before = mp.read_bytes()

    # KB re-embeds to a new regime. The store, built under the old one, is now
    # correctly REFUSED by the boot guard (manifest regime != KB regime).
    _force_kb_regime(monkeypatch, rs, Y_NORM)
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert not ok and "regime mismatch" in reason and stack._user is None

    # A re-commit under the changed regime must REFUSE — not rewrite the manifest
    # to the new regime (which is exactly the silent heal A8 describes).
    with pytest.raises(uc.UserComponentError) as ei:
        _register(monkeypatch, tmp_path,
                  {"heal2": ("Second comp, post-regime-change.", [], None)},
                  emb_model)
    assert ei.value.kind == "regime_mismatch"
    assert mp.read_bytes() == man_before, "manifest must be byte-unchanged on refusal"

    # the heal is dead: the boot guard STILL refuses (it would have ACCEPTED with
    # stale-regime vectors still in the store, pre-fix).
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert not ok and "regime mismatch" in reason and stack._user is None
    assert stack.search("blur an image", 3), "KB-only search unaffected"


def test_a8_reindex_all_is_the_authorised_regime_change(stack, rs, emb_model,
                                                        tmp_path, monkeypatch):
    """The refusal's named remedy actually works: reindex_all (wipe-then-embed)
    is the ONE path allowed to adopt a new regime — on a now-empty store."""
    _register(monkeypatch, tmp_path,
              {"comp": ("Reindex fixture.", ["CHOP:math"], None)}, emb_model)
    _force_kb_regime(monkeypatch, rs, Y_NORM)

    # a bare incremental ingest is refused on the populated store...
    with pytest.raises(uc.UserComponentError):
        uc.ingest_incremental(
            [{"id": "x", "text": "t", "meta": {"name": "comp"}}],
            {"comp": "h"}, model=emb_model)

    # ...but reindex_all is authorised and adopts the new regime cleanly.
    res = uc.reindex_all(model=emb_model,
                         registry_path=tmp_path / "user_components.json")
    assert res["components"] == 1
    man = json.loads((tmp_path / "user_index" / "manifest.json").read_text("utf-8"))
    assert bool(man["normalize"]) is True and man["query_prefix"] == "query: "
    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok, "store is consistent again after the authorised reindex"


def test_a8_remove_component_preserves_regime(stack, emb_model, tmp_path,
                                              monkeypatch):
    """AN1 integration: removing a comp rewrites the manifest with the STORED
    regime preserved as a unit — never the current model_id paired with
    defaulted normalize/query_prefix."""
    _register(monkeypatch, tmp_path,
              {"a": ("Comp A.", ["CHOP:math"], None),
               "b": ("Comp B.", ["CHOP:lfo"], None)}, emb_model)
    uc.remove_component("a", registry_path=tmp_path / "user_components.json")
    man = json.loads((tmp_path / "user_index" / "manifest.json").read_text("utf-8"))
    assert man["embedding_model"].casefold() == "all-minilm-l6-v2"
    assert bool(man["normalize"]) is False and man["query_prefix"] == ""
    assert set(man["semantic_hash"]) == {"b"}


def test_a8_commit_specs_refuses_without_touching_registry(stack, rs, emb_model,
                                                           tmp_path, monkeypatch):
    """commit_specs pre-checks the regime under the lock, BEFORE any registry
    write — so a refused (regime-changed) commit never leaves the registry ahead
    of the store."""
    _register(monkeypatch, tmp_path,
              {"seed": ("Seed comp.", ["CHOP:math"], None)}, emb_model)
    reg_p = tmp_path / "user_components.json"
    reg_before = reg_p.read_bytes()

    _force_kb_regime(monkeypatch, rs, Y_NORM)
    fixture = str(REPO / "tests" / "fixtures" / "user_components" / "pulseglow.tox.dir")
    with pytest.raises(uc.UserComponentError) as ei:
        uc.commit_specs([{"tox_path": fixture, "name": "pulseglow",
                          "summary": "Should never reach the registry."}],
                        model=emb_model)
    assert ei.value.kind == "regime_mismatch"
    assert reg_p.read_bytes() == reg_before, \
        "registry must be byte-unchanged on a refused commit (no torn state)"


# ---------------------------------------------------------------------------
# A6 / A7 against real Chroma (the hermetic twins: tests/unit/test_registration_atomic.py)
# ---------------------------------------------------------------------------
PULSEGLOW = str(REPO / "tests" / "fixtures" / "user_components" / "pulseglow.tox.dir")


def _pin(monkeypatch, tmp_path):
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path))
    pal = tmp_path / "palette"
    pal.mkdir(exist_ok=True)
    monkeypatch.setenv("TD_USER_PALETTE_DIR", str(pal))


def test_a6_slug_twin_never_destroys_the_first_comps_chunks(stack, emb_model,
                                                             tmp_path, monkeypatch):
    _pin(monkeypatch, tmp_path)
    first = uc.commit_specs([{"tox_path": PULSEGLOW, "name": "Pulse Glow",
                              "summary": "LFO pulse generator."}], model=emb_model)
    assert first[0]["ok"] is True, first
    second = uc.commit_specs([{"tox_path": PULSEGLOW, "name": "pulse_glow",
                               "summary": "Same slug, different name."}],
                             model=emb_model)
    assert second[0]["ok"] is False
    assert second[0]["error"]["kind"] == "name_collision"
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    got = stack._user.collection.get(where={"name": "Pulse Glow"})
    assert len(got["ids"]) == 3, "the first component must stay searchable"
    reg = json.loads((tmp_path / "user_components.json").read_text("utf-8"))
    assert set(reg["components"]) == {"Pulse Glow"}


def test_existing_store_entries_are_replaced_in_place(stack, emb_model, tmp_path,
                                                      monkeypatch):
    """A store written by the earlier ingest path (same chunk ids) keeps working
    and a re-commit through commit_specs replaces its chunks in place."""
    _pin(monkeypatch, tmp_path)
    _register(monkeypatch, tmp_path,
              {"pulseglow": ("Old summary written by the earlier path.",
                             ["CHOP:math"], None)}, emb_model)
    # _register records a made-up file path; the fixture .tox is another file,
    # so replacing that registration must be asked for (A6: overwrite=true).
    res = uc.commit_specs([{"tox_path": PULSEGLOW, "name": "pulseglow",
                            "summary": "LFO pulse generator, re-committed."}],
                          overwrite=True, model=emb_model)
    assert res[0]["ok"] is True and res[0]["replaced_registry_entry"] is True
    assert res[0]["replaced_component_file"] == "C:/proj/pulseglow.tox"
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    assert stack._user.count == 3
    docs = stack._user.collection.get(where={"name": "pulseglow"})["documents"]
    assert any("re-committed" in d for d in docs)
    assert not any("earlier path" in d for d in docs)


class _OfflineModel:
    def encode(self, *_a, **_k):
        raise OSError("simulated: embedding model not cached and offline")


def test_a7_failed_ingest_leaves_no_registry_entry_and_the_store_intact(
        stack, emb_model, tmp_path, monkeypatch):
    _pin(monkeypatch, tmp_path)
    _register(monkeypatch, tmp_path,
              {"seed": ("Seed comp.", ["CHOP:math"], None)}, emb_model)
    reg_p = tmp_path / "user_components.json"
    man_p = tmp_path / "user_index" / "manifest.json"
    reg_before, man_before = reg_p.read_bytes(), man_p.read_bytes()
    res = uc.commit_specs([{"tox_path": PULSEGLOW, "name": "bloom",
                            "summary": "Would shadow the shipped bloom."}],
                          model=_OfflineModel())
    assert res[0]["ok"] is False and res[0]["error"]["kind"] == "ingest_failed"
    assert res[0]["error"]["rolled_back"] is True
    assert reg_p.read_bytes() == reg_before, "no shadowing registry entry"
    assert man_p.read_bytes() == man_before
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    assert stack._user.count == 3


# ---------------------------------------------------------------------------
# AM9 — orphans and an unreadable registry are loud; orphans are hidden
# ---------------------------------------------------------------------------
def test_am9_orphaned_component_is_reported_and_hidden(stack, emb_model, tmp_path,
                                                       monkeypatch, capfd):
    _register(monkeypatch, tmp_path,
              {"keptComp": ("Kept comp for orphan test.", ["CHOP:math"], None),
               "orphanGlowComp": ("Orphaned glow comp for orphan test.",
                                  ["CHOP:lfo"], None)}, emb_model)
    reg_p = tmp_path / "user_components.json"
    spec = json.loads(reg_p.read_text("utf-8"))
    del spec["components"]["orphanGlowComp"]          # a torn remove / hand edit
    reg_p.write_text(json.dumps(spec), encoding="utf-8")
    capfd.readouterr()
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    err = capfd.readouterr().err
    assert "ORPHANED" in err and "orphanGlowComp" in err
    assert set(stack._user.semantic_hash) == {"keptComp"}
    res = stack.search("orphanGlowComp orphaned glow comp", 8)
    assert not _user_hits(res, "orphanGlowComp"), "an unbuildable comp must not be offered"


def test_am9_unreadable_registry_is_loud(stack, emb_model, tmp_path, monkeypatch,
                                         capfd):
    _register(monkeypatch, tmp_path,
              {"regComp": ("Comp for unreadable-registry test.", [], None)}, emb_model)
    (tmp_path / "user_components.json").write_text("{not json", encoding="utf-8")
    capfd.readouterr()
    ok, _ = stack.reload_user_store(tmp_path / "user_index")
    assert ok
    assert "registry UNREADABLE" in capfd.readouterr().err


def _drop_manifest_hash(tmp_path, name):
    mp = tmp_path / "user_index" / "manifest.json"
    man = json.loads(mp.read_text("utf-8"))
    del man["semantic_hash"][name]
    mp.write_text(json.dumps(man), encoding="utf-8")


def test_am9_registered_comp_without_manifest_entry_stays_searchable(
        stack, emb_model, tmp_path, monkeypatch, capfd):
    """The REGISTRY decides buildability: a registered component whose manifest
    entry is missing (a store left by an old half-finished commit) stays
    searchable, exact name included, and is reported as incomplete."""
    _register(monkeypatch, tmp_path,
              {"keptComp": ("Kept comp.", ["CHOP:math"], None),
               "halfwrittenComp": ("Half written comp for manifest test.",
                                   ["CHOP:lfo"], None)}, emb_model)
    _drop_manifest_hash(tmp_path, "halfwrittenComp")
    capfd.readouterr()
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    err = capfd.readouterr().err
    assert "INCOMPLETE" in err and "halfwrittenComp" in err
    assert "ORPHANED" not in err
    res = stack.search("halfwrittenComp", 8)
    assert _user_hits(res, "halfwrittenComp"), "registered comp must stay searchable"


def test_am9_chunk_only_orphan_is_named_and_hidden(stack, emb_model, tmp_path,
                                                    monkeypatch, capfd):
    """Chunks whose name is in neither the manifest nor the registry are hidden
    AND named in the ORPHANED warning (one metadata read at load)."""
    _register(monkeypatch, tmp_path,
              {"keptComp": ("Kept comp.", ["CHOP:math"], None),
               "ghostGlowComp": ("Ghost glow comp for orphan test.",
                                 ["CHOP:lfo"], None)}, emb_model)
    _drop_manifest_hash(tmp_path, "ghostGlowComp")
    reg_p = tmp_path / "user_components.json"
    spec = json.loads(reg_p.read_text("utf-8"))
    del spec["components"]["ghostGlowComp"]
    reg_p.write_text(json.dumps(spec), encoding="utf-8")
    capfd.readouterr()
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    err = capfd.readouterr().err
    assert "ORPHANED" in err and "ghostGlowComp" in err
    res = stack.search("ghostGlowComp ghost glow comp", 8)
    assert not _user_hits(res, "ghostGlowComp")


def test_am13_every_chunk_of_a_many_parameter_comp_fits_the_window(
        stack, emb_model, tmp_path, monkeypatch):
    """AM13 with the real tokenizer: no user chunk is longer than the embedding
    window, and a parameter late in a 24-parameter list is found by search."""
    lines = [f'772935937 Par{i:02d}knob "Knob {i}" 1 1 0 0 1 1 1 2 0.25 "" "" Main {i}'
             for i in range(23)]
    lines.append('772935937 Glintscatter "Glint scatter amount" 1 1 0 0 1 1 1 2 '
                 '0.25 "" "" Main 99')
    cparm = "?\npages 1 Main\n" + "\n".join(lines) + "\n?"
    _register(monkeypatch, tmp_path,
              {"knobwall": ("A wall of knobs.", ["CHOP:constant"], cparm)}, emb_model)
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    got = stack._user.collection.get(where={"name": "knobwall"})
    assert len(got["ids"]) > 3, "the parameter text should be split"
    window = emb_model.max_seq_length
    for doc in got["documents"]:
        assert len(emb_model.tokenizer(doc)["input_ids"]) <= window
    assert any("Glintscatter" in d for d in got["documents"])
    res = stack.search("Glintscatter parameter", 8)
    assert _user_hits(res, "knobwall"), "a late parameter must find its component"


def test_am12_the_trimmed_hit_hint_returns_the_whole_component(
        stack, emb_model, tmp_path, monkeypatch):
    """AM12: the search the shed hint names for a trimmed user hit returns all
    of that component's chunks, so its late menu tokens are back."""
    import output_budget as ob
    lines = [f'772935937 Par{i:02d}knob "Knob {i}" 1 1 0 0 1 1 1 2 0.25 "" "" Main {i}'
             for i in range(20)]
    lines.append('1846677775 Blendmode "Blend Mode" 1 1 0 0 1 1 1 2 0 over "" Main '
                 '4097 3 over Over screen Screen softlight "Soft Light" 99')
    cparm = "?\npages 1 Main\n" + "\n".join(lines) + "\n?"
    _register(monkeypatch, tmp_path,
              {"knobmixer": ("A mixer of knobs.", ["CHOP:constant"], cparm)}, emb_model)
    ok, reason = stack.reload_user_store(tmp_path / "user_index")
    assert ok, reason
    meta = stack._user.collection.get(where={"name": "knobmixer"})["metadatas"]
    io_meta = next(m for m in meta if m.get("type") == "block_io")
    hint = ob._user_hit_hint({"metadata": io_meta})
    n = int(hint.rsplit("n_results=", 1)[1].rstrip(")"))
    res = stack.search("knobmixer", n)
    mine = _user_hits(res, "knobmixer")
    assert len(mine) == len(meta), "every chunk of the component comes back"
    assert any("softlight" in r["content"] for r in mine)
