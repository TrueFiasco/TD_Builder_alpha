"""A6 / A7 / AM6 — register_component commits are collision-safe, all-or-nothing
per component, and one failing component never sinks or hides the others.

Hermetic (KB-free CI lane): the user Chroma collection is an in-memory fake with
the same get/delete/upsert surface, the passage embedder is a fake, and
parse_component is stubbed — no chromadb, no sentence-transformers, no TD
binary. The real-Chroma counterparts live in tests/retrieval_user.

  * A6  — two names that slug to the same chunk ids ('Pulse Glow' / 'pulse_glow',
          or two '.tox' files that derive the same name) are refused, never
          allowed to overwrite each other's search chunks.
  * A7  — the registry is written LAST, after the store and the manifest; any
          failure on the way rolls the store, the manifest and a palette copy
          back, so a failed commit leaves no registry entry behind.
  * AM6 — any error on one spec (an OS error included) is reported on that
          spec; the other specs still commit.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from kb_build import user_components as uc  # noqa: E402

REGIME = {"model_id": "all-MiniLM-L6-v2", "normalize": False, "query_prefix": ""}


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------
class FakeCollection:
    """In-memory stand-in for the chromadb collection surface the engine uses."""

    def __init__(self):
        self.rows = {}               # id -> (embedding list, document, metadata)
        self.fail_upserts = 0         # fail this many upserts, then recover

    def _match(self, where):
        if not where:
            return list(self.rows)
        (k, v), = where.items()
        return [i for i, (_e, _d, m) in self.rows.items() if m.get(k) == v]

    def get(self, ids=None, where=None, include=None):
        sel = [i for i in ids if i in self.rows] if ids is not None else self._match(where)
        return {"ids": sel,
                "embeddings": [list(self.rows[i][0]) for i in sel],
                "documents": [self.rows[i][1] for i in sel],
                "metadatas": [dict(self.rows[i][2]) for i in sel]}

    def delete(self, ids=None, where=None):
        for i in (list(ids) if ids is not None else self._match(where)):
            self.rows.pop(i, None)

    def upsert(self, ids, embeddings, documents, metadatas):
        if self.fail_upserts:
            self.fail_upserts -= 1
            raise RuntimeError("simulated store write failure")
        for i, e, d, m in zip(ids, embeddings, documents, metadatas):
            self.rows[i] = (list(e), d, dict(m))

    def count(self):
        return len(self.rows)


class FakeModel:
    def __init__(self, fail=False):
        self.fail = fail

    def encode(self, texts, **_kw):
        if self.fail:
            raise OSError("simulated: embedding model not cached and offline")
        return np.array([[float(len(t)), 1.0] for t in texts])


def _skeleton(name):
    sk = {
        "manifest": {
            "inputs": [{"name": "in1", "op_type": "CHOP:in"}],
            "outputs": [{"name": "out1", "op_type": "CHOP:out"}],
            "families": {"CHOP": 3}, "operator_count": 4, "connection_count": 2,
            "interface_path": f"/{name}", "wrapper": False, "summary": "",
        },
        "inner_type": "COMP:base", "subcompname": None,
        "contained_operators": ["CHOP:lfo", "CHOP:math"],
        "interface_files": {"cparm": None, "parm_values": {}},
    }
    sk["custom_parameters"], sk["parse_warnings"] = [], []
    return sk


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Pinned user dir + palette dir, fake store, fake parse."""
    user = tmp_path / "user"
    pal = tmp_path / "palette"
    pal.mkdir()
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(user))
    monkeypatch.setenv("TD_USER_PALETTE_DIR", str(pal))
    coll = FakeCollection()
    monkeypatch.setattr(uc, "_open_user_collection",
                        lambda create=False: (None, coll))
    monkeypatch.setattr(uc, "_resolve_user_regime", lambda: dict(REGIME))
    monkeypatch.setattr(uc, "_kb_sha", lambda: None)
    monkeypatch.setattr(uc, "parse_component",
                        lambda p: _skeleton(Path(p).name.split(".")[0]))

    class E:
        pass
    e = E()
    e.user, e.pal, e.coll, e.tmp = user, pal, coll, tmp_path
    e.reg = user / "user_components.json"
    e.manifest = user / "user_index" / "manifest.json"
    return e


def _tox(env, fname):
    f = env.tmp / fname
    f.write_text("stub", encoding="utf-8")
    return str(f)


def _spec(env, fname, name=None, summary="A test component."):
    s = {"tox_path": _tox(env, fname), "summary": summary}
    if name is not None:
        s["name"] = name
    return s


def _registry(env):
    if not env.reg.is_file():
        return {}
    return json.loads(env.reg.read_text(encoding="utf-8"))["components"]


def _names_in_store(env):
    return sorted({m["name"] for _e, _d, m in env.coll.rows.values()})


def _snapshot(env):
    return (env.reg.read_bytes() if env.reg.is_file() else None,
            env.manifest.read_bytes() if env.manifest.is_file() else None,
            json.dumps(env.coll.rows, sort_keys=True, default=str))


# ---------------------------------------------------------------------------
# happy path — the order change keeps the observable contract
# ---------------------------------------------------------------------------
def test_commit_writes_store_manifest_and_registry(env):
    res = uc.commit_specs([_spec(env, "glow.tox")], model=FakeModel())
    assert res[0]["ok"] is True and res[0]["chunk_count"] == 3
    assert res[0]["replaced_registry_entry"] is False
    assert set(_registry(env)) == {"glow"}
    assert _names_in_store(env) == ["glow"] and env.coll.count() == 3
    man = json.loads(env.manifest.read_text(encoding="utf-8"))
    assert set(man["semantic_hash"]) == {"glow"}


def test_existing_store_recommit_same_name_replaces_in_place(env):
    """Existing user stores keep working: the chunk ids are unchanged, so a
    component stored by an earlier version is replaced in place on re-commit."""
    uc.commit_specs([_spec(env, "glow.tox", summary="old")], model=FakeModel())
    old_ids = set(env.coll.rows)
    res = uc.commit_specs([_spec(env, "glow.tox", summary="new summary")],
                          model=FakeModel())
    assert res[0]["ok"] is True and res[0]["replaced_registry_entry"] is True
    assert set(env.coll.rows) == old_ids
    assert all("new summary" in d for _e, d, m in env.coll.rows.values()
               if m["type"] == "block_overview")


# ---------------------------------------------------------------------------
# A6 — the chunk-id namespace is never shared by two names
# ---------------------------------------------------------------------------
def test_a6_slug_twin_of_a_registered_name_is_refused(env):
    uc.commit_specs([_spec(env, "a.tox", name="Pulse Glow")], model=FakeModel())
    before = _snapshot(env)
    res = uc.commit_specs([_spec(env, "b.tox", name="pulse_glow")], model=FakeModel())
    assert res[0]["ok"] is False
    assert res[0]["error"]["kind"] == "name_collision"
    assert "Pulse Glow" in res[0]["error"]["message"]
    assert _snapshot(env) == before, "the first component's chunks must survive"
    assert _names_in_store(env) == ["Pulse Glow"] and env.coll.count() == 3


def test_a6_names_that_collide_inside_one_batch_are_all_refused(env):
    """Two specs that name the same component in one call: which one was meant
    is not knowable, so neither is committed; a distinct third spec still
    commits."""
    res = uc.commit_specs([_spec(env, "a.tox", name="particle"),
                           _spec(env, "b.tox", name="particle"),
                           _spec(env, "glow.tox")], model=FakeModel())
    assert [r["ok"] for r in res] == [False, False, True]
    for r in res[:2]:
        assert r["error"]["kind"] == "name_collision"
        assert "name" in r["error"]["message"]
    assert set(_registry(env)) == {"glow"}
    assert _names_in_store(env) == ["glow"]


def test_a6_dotted_file_names_are_distinct_components(env):
    """particle.v2.tox and particle.v3.tox used to both derive 'particle', so
    the later call replaced the earlier one with ok:true. The name is now the
    file name minus '.tox', and the answer says which name was used."""
    r2 = uc.commit_specs([_spec(env, "particle.v2.tox")], model=FakeModel())
    r3 = uc.commit_specs([_spec(env, "particle.v3.tox")], model=FakeModel())
    assert (r2[0]["ok"], r3[0]["ok"]) == (True, True)
    assert (r2[0]["name"], r3[0]["name"]) == ("particle.v2", "particle.v3")
    assert r3[0]["replaced_registry_entry"] is False
    assert '{"palette": "particle.v3"}' in r3[0]["name_note"]
    assert set(_registry(env)) == {"particle.v2", "particle.v3"}
    assert _names_in_store(env) == ["particle.v2", "particle.v3"]


def test_a6_file_name_minus_tox_suffix_only():
    assert uc._file_component_name("x/particle.v2.tox") == "particle.v2"
    assert uc._file_component_name("x/pulseglow.tox.dir") == "pulseglow"
    assert uc._file_component_name("glow.TOX") == "glow"


def test_a6_same_name_from_another_file_is_refused_unless_overwrite(env):
    a = env.tmp / "a"
    b = env.tmp / "b"
    a.mkdir()
    b.mkdir()
    for d in (a, b):
        (d / "glow.tox").write_text("stub", encoding="utf-8")
    uc.commit_specs([{"tox_path": str(a / "glow.tox"), "summary": "first"}],
                    model=FakeModel())
    before = _snapshot(env)
    res = uc.commit_specs([{"tox_path": str(b / "glow.tox"), "summary": "second"}],
                          model=FakeModel())
    assert res[0]["ok"] is False and res[0]["error"]["kind"] == "name_taken"
    assert "nothing was changed" in res[0]["error"]["message"]
    assert "overwrite=true" in res[0]["error"]["message"]
    assert _snapshot(env) == before
    res = uc.commit_specs([{"tox_path": str(b / "glow.tox"), "summary": "second"}],
                          overwrite=True, model=FakeModel())
    assert res[0]["ok"] is True and res[0]["replaced_registry_entry"] is True
    assert "/a/glow.tox" in res[0]["replaced_component_file"].replace("\\", "/")
    assert _registry(env)["glow"]["tox_path"].endswith("/b/glow.tox")


def test_a6_prepare_warns_that_the_name_belongs_to_another_file(env):
    a = env.tmp / "a"
    a.mkdir()
    (a / "glow.tox").write_text("stub", encoding="utf-8")
    uc.commit_specs([{"tox_path": str(a / "glow.tox"), "summary": "s"}],
                    model=FakeModel())
    out = uc.prepare_specs([{"tox_path": _tox(env, "glow.tox")}])
    assert "already registered from another file" in out[0]["name_note"]


def test_a6_a_file_registered_under_its_old_first_dot_name_keeps_it(env):
    """Existing registrations keep working: a file the old rule registered as
    'particle' is updated in place under that name, not duplicated."""
    spec = _spec(env, "particle.v2.tox", summary="old")
    uc.commit_specs([dict(spec, name="particle")], model=FakeModel())
    res = uc.commit_specs([dict(spec, summary="new")], model=FakeModel())
    assert res[0]["ok"] is True and res[0]["name"] == "particle"
    assert res[0]["replaced_registry_entry"] is True
    assert "kept the name 'particle'" in res[0]["name_note"]
    assert set(_registry(env)) == {"particle"}
    # another dotted file next to it is a different component, not an update
    res = uc.commit_specs([_spec(env, "particle.v3.tox")], model=FakeModel())
    assert res[0]["name"] == "particle.v3"
    assert "is another file and is unchanged" in res[0]["name_note"]
    assert set(_registry(env)) == {"particle", "particle.v3"}


def test_a6_case_variants_inside_one_batch_are_refused(env):
    res = uc.commit_specs([_spec(env, "a.tox", name="Glow"),
                           _spec(env, "b.tox", name="glow")], model=FakeModel())
    assert [r["error"]["kind"] for r in res] == ["name_collision"] * 2
    assert _registry(env) == {} and env.coll.count() == 0


def test_a6_chunk_ids_owned_by_another_name_in_the_store_are_never_overwritten(env):
    """A store written before this fix may hold chunks under a name the registry
    no longer lists (an orphan). Their ids are someone else's: refuse, and leave
    them untouched."""
    env.coll.upsert(ids=["user:block:glow:overview"], embeddings=[[1.0, 1.0]],
                    documents=["orphan"], metadatas=[{"name": "Glow"}])
    res = uc.commit_specs([_spec(env, "glow.tox")], model=FakeModel())
    assert res[0]["ok"] is False and res[0]["error"]["kind"] == "name_collision"
    assert "remove" in res[0]["error"]["message"]
    assert env.coll.rows["user:block:glow:overview"][1] == "orphan"
    assert _registry(env) == {}


# ---------------------------------------------------------------------------
# A7 — no registry entry survives a failed commit; nothing half-written
# ---------------------------------------------------------------------------
def test_a7_embedding_failure_writes_nothing(env):
    res = uc.commit_specs([_spec(env, "bloom.tox")], model=FakeModel(fail=True))
    assert res[0]["ok"] is False
    assert res[0]["error"]["kind"] == "ingest_failed"
    assert "embedding model not cached" in res[0]["error"]["message"]
    assert res[0]["error"]["rolled_back"] is True
    assert not env.reg.exists(), "no registry entry may shadow a shipped comp"
    assert not env.manifest.exists() and env.coll.count() == 0


def test_a7_store_write_failure_restores_the_previous_chunks(env):
    uc.commit_specs([_spec(env, "glow.tox", summary="first")], model=FakeModel())
    before = _snapshot(env)
    env.coll.fail_upserts = 1
    res = uc.commit_specs([_spec(env, "glow.tox", summary="second")],
                          model=FakeModel())
    assert res[0]["ok"] is False and res[0]["error"]["kind"] == "ingest_failed"
    assert res[0]["error"]["rolled_back"] is True
    assert _snapshot(env) == before, "registry, manifest and chunks all as before"


def test_a7_registry_write_failure_rolls_back_store_and_manifest(env, monkeypatch):
    uc.commit_specs([_spec(env, "glow.tox", summary="first")], model=FakeModel())
    before = _snapshot(env)

    def boom(*_a, **_k):
        raise PermissionError("simulated: registry file locked")
    monkeypatch.setattr(uc, "upsert_registry_entry", boom)
    res = uc.commit_specs([_spec(env, "glow.tox", summary="second"),
                           _spec(env, "other.tox")], model=FakeModel())
    assert [r["ok"] for r in res] == [False, False]
    assert res[0]["error"]["kind"] == "ingest_failed"
    assert "registry file locked" in res[0]["error"]["message"]
    assert _snapshot(env) == before


def test_a7_palette_copy_is_undone_so_the_retry_is_not_blocked(env):
    spec = _spec(env, "glow.tox")
    res = uc.commit_specs([spec], save_to_palette=True, model=FakeModel(fail=True))
    assert res[0]["ok"] is False and res[0]["error"]["kind"] == "ingest_failed"
    assert not any(env.pal.rglob("*.tox")), "the palette copy must be rolled back"
    # identical-args retry (idempotentHint) now succeeds — no palette_collision
    res = uc.commit_specs([spec], save_to_palette=True, model=FakeModel())
    assert res[0]["ok"] is True, res[0]
    assert (env.pal / "TD_Builder" / "glow.tox").is_file()


def test_a7_overwritten_palette_file_is_restored_on_failure(env):
    target = env.pal / "TD_Builder" / "glow.tox"
    target.parent.mkdir(parents=True)
    target.write_text("the user's previous file", encoding="utf-8")
    res = uc.commit_specs([_spec(env, "glow.tox")], save_to_palette=True,
                          overwrite=True, model=FakeModel(fail=True))
    assert res[0]["ok"] is False
    assert target.read_text(encoding="utf-8") == "the user's previous file"


def test_a7_failed_answer_does_not_claim_builds_now_resolve_to_the_user(env):
    """The shadow note said builds 'now resolve to your component' even after
    the commit failed and was rolled back."""
    res = uc.commit_specs([_spec(env, "bloom.tox")], model=FakeModel(fail=True))
    assert res[0]["ok"] is False and res[0]["shadows_shipped"] is True
    assert "now resolve" not in json.dumps(res)
    assert "nothing was registered" in res[0]["shadow_note"]
    assert "palette_target" not in res[0] and "tox_path_note" not in res[0]


def test_a7_success_still_carries_the_shadow_note(env):
    res = uc.commit_specs([_spec(env, "bloom.tox")], model=FakeModel())
    assert res[0]["ok"] is True
    assert "now resolve to your component" in res[0]["shadow_note"]


# ---------------------------------------------------------------------------
# AN2 — the palette copy is atomic: a kill mid-copy never truncates the file
# ---------------------------------------------------------------------------
def test_an2_kill_mid_copy_leaves_the_previous_palette_file_whole(env, monkeypatch):
    target = env.pal / "TD_Builder" / "glow.tox"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previous good component " * 100)
    spec = _spec(env, "glow.tox")
    Path(spec["tox_path"]).write_bytes(b"new component bytes " * 100)
    real = uc.shutil.copy2

    def killed(src, dst, *a, **k):
        if Path(src) == Path(spec["tox_path"]):
            Path(dst).write_bytes(Path(src).read_bytes()[:37])
            raise KeyboardInterrupt("simulated: process killed mid-copy")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(uc.shutil, "copy2", killed)
    with pytest.raises(KeyboardInterrupt):
        uc.commit_specs([spec], save_to_palette=True, overwrite=True,
                        model=FakeModel())
    assert target.read_bytes() == b"previous good component " * 100
    assert [p.name for p in target.parent.iterdir()] == ["glow.tox"]


# ---------------------------------------------------------------------------
# AM8 — the answer says where the file went and what its path means
# ---------------------------------------------------------------------------
def test_am8_palette_save_reports_its_target(env):
    res = uc.commit_specs([_spec(env, "glow.tox")], save_to_palette=True,
                          model=FakeModel())
    assert res[0]["ok"] is True
    assert Path(res[0]["palette_target"]) == (env.pal / "TD_Builder" / "glow.tox").resolve()
    assert Path(res[0]["palette_target"]).is_file()


def test_am8_absolute_registration_says_it_is_machine_bound(env):
    res = uc.commit_specs([_spec(env, "glow.tox")], model=FakeModel())
    assert res[0]["ok"] is True
    assert "absolute path" in res[0]["tox_path_note"]
    assert "save_to_palette=true" in res[0]["tox_path_note"]
    assert Path(_registry(env)["glow"]["tox_path"]).is_absolute()


def test_am8_a_file_inside_the_palette_folder_is_registered_portably(env):
    f = env.pal / "Mine" / "glow.tox"
    f.parent.mkdir(parents=True)
    f.write_text("stub", encoding="utf-8")
    # registered earlier by its absolute path (as before this change) ...
    res = uc.commit_specs([{"tox_path": str(f), "summary": "s", "source": "project"}],
                          model=FakeModel())
    assert Path(_registry(env)["glow"]["tox_path"]).is_absolute()
    # ... re-registering it is an update that stores the portable form
    res = uc.commit_specs([{"tox_path": str(f), "summary": "again"}],
                          model=FakeModel())
    assert res[0]["ok"] is True and res[0]["replaced_registry_entry"] is True
    assert "palette-relative" in res[0]["tox_path_note"]
    entry = _registry(env)["glow"]
    assert (entry["source"], entry["tox_path"]) == ("user", "Mine/glow.tox")


# ---------------------------------------------------------------------------
# AM13 — a long parameter list is split into parts that fit the 256-token
# embedding window; update and remove keep working across the split
# ---------------------------------------------------------------------------
def _many_pars(n):
    out = []
    for i in range(n):
        p = {"name": f"Param{i}name", "label": f"Parameter number {i}", "page": "Main"}
        if i % 3 == 0:
            p["type_class"] = "menu"
            p["menu"] = [{"token": t, "label": t} for t in ("over", "add", "screen")]
            p["default"] = "over"
        else:
            p.update(type_class="number", default=0.5, min=0, max=1)
        out.append(p)
    return out


def _entry(n_pars):
    return {"summary": "s", "contained_operators": ["TOP:blur", "TOP:level"],
            "custom_parameters": _many_pars(n_pars), "operator_count": 12,
            "inputs": [{"in_op": "in1"}], "outputs": [{"out_op": "out1"}]}


def test_am13_long_parameter_text_is_split_into_window_sized_parts():
    rows = uc.component_block_rows("bloomish", _entry(21))
    io = [r for r in rows if r["chunk_type"] == "block_io"]
    assert len(io) > 1
    assert [r["id"] for r in io] == ["user:block:bloomish:io"] + [
        f"user:block:bloomish:io{k}" for k in range(2, len(io) + 1)]
    for r in rows:
        assert uc.approx_tokens(r["text"]) <= uc.IO_PART_TOKENS, r["id"]
        assert "bloomish" in r["text"]
        assert r["meta"]["name"] == "bloomish"
    joined = " ".join(r["text"] for r in io)
    for i in range(21):                       # every parameter is somewhere
        assert f"Param{i}name" in joined
    # late parts carry the verbatim menu tokens and the token rule
    assert any("menu tokens: over|add|screen" in r["text"] for r in io[1:])
    assert all("string TOKEN" in r["text"] for r in io)


def test_am13_a_short_parameter_list_keeps_its_one_chunk():
    rows = uc.component_block_rows("small", _entry(3))
    io = [r for r in rows if r["chunk_type"] == "block_io"]
    assert [r["id"] for r in io] == ["user:block:small:io"]
    assert "part 1 of" not in io[0]["text"] and "continues" not in io[0]["text"]


@pytest.mark.parametrize("sid", ["s19_register_search_roundtrip",
                                 "s20_register_exact_name", "s21_register_hit_parity"])
def test_am13_the_replayed_scenarios_still_find_their_wording(sid):
    """The nightly replay searches the component text for fixed wording. Its own
    tests run only at night, so a change of the chunk layout is checked here
    against the very spec each recorded run registered."""
    ev = REPO / "eval" / "agent_eval"
    calls = [json.loads(ln) for ln in (ev / "traces" / f"{sid}.jsonl")
             .read_text(encoding="utf-8").splitlines()]
    spec = [c["args"]["specs"][0] for c in calls if c.get("tool") == "register_component"
            and not c["args"].get("prepare")][-1]
    entry, _ = uc.build_entry(
        uc.parse_component(ev / "fixtures" / "knotgen.tox.dir"), source="project",
        tox_path="knotgen.tox", summary=spec["summary"], use_cases=spec["use_cases"],
        parameter_descriptions=spec["parameter_descriptions"])
    text = "\n".join(r["text"] for r in uc.component_block_rows(spec["name"], entry))
    scenario = json.loads((ev / "scenarios" / f"{sid}.json").read_text(encoding="utf-8"))
    wanted = [a["tool_result_re"]["re"] for a in scenario["expect"]["trace"]
              if "tool_result_re" in a and re.search(
                  "ustom parameters|menu tokens|Numpoints|Scale", a["tool_result_re"]["re"])]
    assert wanted
    for rx in wanted:
        assert re.search(rx, text), f"{sid} no longer finds {rx!r}"


def test_am13_update_and_remove_cover_every_part(env, monkeypatch):
    n_pars = {"n": 21}
    monkeypatch.setattr(uc, "parse_component", lambda p: dict(
        _skeleton("bloomish"), custom_parameters=_many_pars(n_pars["n"])))
    spec = _spec(env, "bloomish.tox")
    assert uc.commit_specs([spec], model=FakeModel())[0]["ok"] is True
    assert "user:block:bloomish:io3" in env.coll.rows
    # re-registered with a short list: the extra parts must not linger
    n_pars["n"] = 2
    assert uc.commit_specs([spec], model=FakeModel())[0]["ok"] is True
    assert sorted(env.coll.rows) == ["user:block:bloomish:io",
                                     "user:block:bloomish:overview",
                                     "user:block:bloomish:usecase"]
    # and remove takes every part
    n_pars["n"] = 21
    uc.commit_specs([spec], model=FakeModel())
    uc.remove_component("bloomish")
    assert env.coll.count() == 0


def test_am13_a_store_written_before_the_split_is_named_as_outdated():
    import importlib.util
    p = REPO / "MCP" / "server_core" / "search" / "retrieval_stack.py"
    spec = importlib.util.spec_from_file_location("rs_am13", str(p))
    rs = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(REPO / "MCP" / "server_core"))
    try:
        spec.loader.exec_module(rs)
    finally:
        sys.path.remove(str(REPO / "MCP" / "server_core"))
    new = uc.component_block_rows("fresh", _entry(21))
    old_text = "USER COMPONENT I/O: legacy (User) — Custom parameters: " + "x; " * 400
    metas = [r["meta"] for r in new] + [{"name": "legacy", "type": "block_io"},
                                        {"name": "short", "type": "block_io"}]
    docs = [r["text"] for r in new] + [old_text, "USER COMPONENT I/O: short"]
    assert rs._outdated_io_names(metas, docs) == ["legacy"]


# ---------------------------------------------------------------------------
# AM6 — one failing spec never sinks or hides the others
# ---------------------------------------------------------------------------
def test_am6_os_error_on_one_spec_is_reported_and_the_rest_commit(env, monkeypatch):
    real = uc.parse_component

    def parse(p):
        if Path(p).name.startswith("locked"):
            raise PermissionError(13, "Permission denied", str(p))
        return real(p)
    monkeypatch.setattr(uc, "parse_component", parse)
    res = uc.commit_specs([_spec(env, "locked.tox"), _spec(env, "glow.tox")],
                          model=FakeModel())
    assert res[0]["ok"] is False
    assert res[0]["error"]["kind"] == "os_error"
    assert "Permission denied" in res[0]["error"]["message"]
    assert res[1]["ok"] is True
    assert set(_registry(env)) == {"glow"}


def test_am6_unexpected_error_is_named_per_spec(env, monkeypatch):
    def parse(_p):
        raise KeyError("manifest")
    monkeypatch.setattr(uc, "parse_component", parse)
    res = uc.commit_specs([_spec(env, "x.tox")], model=FakeModel())
    assert res[0]["ok"] is False
    assert res[0]["error"]["kind"] == "unexpected_error"
    assert "KeyError" in res[0]["error"]["message"]


def test_am6_prepare_reports_an_os_error_per_spec(env, monkeypatch):
    real = uc.parse_component

    def parse(p):
        if Path(p).name.startswith("locked"):
            raise FileNotFoundError(2, "No such file or directory", str(p))
        return real(p)
    monkeypatch.setattr(uc, "parse_component", parse)
    out = uc.prepare_specs([{"tox_path": _tox(env, "locked.tox")},
                            {"tox_path": _tox(env, "glow.tox")}])
    assert out[0]["ok"] is False and out[0]["error"]["kind"] == "os_error"
    assert out[1]["ok"] is True


def test_am6_one_failed_ingest_does_not_hide_a_good_one(env):
    """Each component is its own transaction: a store failure on one leaves the
    one committed before it in place, reported ok."""
    calls = {"n": 0}
    real_upsert = env.coll.upsert

    def flaky(**kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated store write failure")
        return real_upsert(**kw)
    env.coll.upsert = flaky
    res = uc.commit_specs([_spec(env, "glow.tox"), _spec(env, "fade.tox")],
                          model=FakeModel())
    assert [r["ok"] for r in res] == [True, False]
    assert res[1]["error"]["kind"] == "ingest_failed"
    assert set(_registry(env)) == {"glow"}
    assert _names_in_store(env) == ["glow"]
    man = json.loads(env.manifest.read_text(encoding="utf-8"))
    assert set(man["semantic_hash"]) == {"glow"}
