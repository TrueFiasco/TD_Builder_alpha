"""A trial build carries over the sections it cannot cut (ticket 350).

A section, or one guide, whose source is missing takes its chunks unchanged from the starting
KB. Unchanged texts keep their vectors, once 100 texts have shown that the model gives the
vectors the starting KB holds. Palette and concepts are cut anew from inputs recovered from the
starting KB's chunks.

HERMETIC: a made-up KB in a temporary folder, a stand-in for the embedding model and for the
vector index (tests/kb_trial_kit.py). No published KB, no model, no chromadb.
"""
from __future__ import annotations

import json
import sys
import types

import pytest
import yaml

import kb_trial_kit as kit

REPO = kit.REPO

import build_kb  # noqa: E402
import common as C  # noqa: E402
import ingest_concepts as IC  # noqa: E402
import ingest_build  # noqa: E402,F401  (every section module is loaded here, before a trial
import ingest_examples  # noqa: E402,F401   points the corpus paths elsewhere: their INPUTS are
import ingest_guides  # noqa: E402          then the real build's)
import ingest_operators  # noqa: E402,F401
import ingest_palette  # noqa: E402
import ingest_python  # noqa: E402,F401
import ingest_recipes  # noqa: E402,F401
import trial  # noqa: E402


def _cut_now(tmp_path, labels=("operators", "build")) -> list[dict]:
    """What the chunkers of this checkout make of the made-up registry: a starting KB built
    from them holds chunks a trial makes again, word for word."""
    seed = kit.make_kb(tmp_path / "seed", [])
    idn = trial.TrialIdentity(seed)
    rows = []
    with trial.sources(REPO):
        for mod_name, label in build_kb.SECTION_ORDER:
            if label in labels:
                rows += trial.cut(label, mod_name, idn, kit.Model())[0]
    return kit.stored(rows)


OTHERS = [
    kit.chunk("example:feedback_1", "an example network with a feedback loop", "td_example", "real_example"),
    kit.chunk("example:feedback_2", "a second example network", "td_example", "real_example"),
    kit.chunk("class:td_op:cook", "OP.cook() cooks the operator", "td_python", "class_method"),
    kit.chunk("recipe:made_up", "a recipe that only the starting KB holds", "td_recipe", "recipe"),
    kit.chunk("guide:write_a_cplusplus_chop:overview", "GUIDE: Write a C++ CHOP, as the starting KB holds it",
              "td_guide", "guide"),
    kit.chunk("guide:write_a_cplusplus_chop:s1", "GUIDE: Write a C++ CHOP, its first section", "td_guide", "guide"),
    kit.chunk("guide:write_a_glsl_top:overview", "GUIDE: Write a GLSL TOP, an old text", "td_guide", "guide"),
]


@pytest.fixture
def start(tmp_path):
    return kit.make_kb(tmp_path / "start", _cut_now(tmp_path) + OTHERS)


def _run(start, out, sections="operators,build", **more):
    more.setdefault("store", kit.Store())
    more.setdefault("model", kit.Model())
    return trial.run(start, out, sections, **more)


def _by_id(folder) -> dict[str, dict]:
    return {c["id"]: c for c in kit.Store().read(folder)}


def _same(a: dict, b: dict) -> bool:
    return (a["id"], a["text"], a["meta"]) == (b["id"], b["text"], b["meta"]) and list(a["vector"]) == list(b["vector"])


# --- made and carried over, section by section ----------------------------------------------
def test_the_sections_that_are_not_named_are_carried_over_unchanged(start, tmp_path):
    out = tmp_path / "trial"
    manifest = _run(start, out)
    before, after = _by_id(start), _by_id(out)
    assert set(after) == set(before), "no chunk disappears and none is added: the chunkers did not change"
    for c in OTHERS:
        assert _same(after[c["id"]], before[c["id"]]), c["id"]
    assert manifest["chunk_count"] == len(before)


def test_the_manifest_lists_made_and_carried_over_for_each_section(start, tmp_path):
    manifest = _run(start, tmp_path / "trial")
    told = manifest["trial_sections"]
    made = {label: len([c for c in _cut_now(tmp_path / "again", (label,))]) for label in ("operators", "build")}
    assert told["operators"] == {"made": made["operators"], "carried_over": 0}
    assert told["build"] == {"made": made["build"], "carried_over": 0}
    assert {k: told[k]["made"] for k in ("examples", "python", "recipes", "guides")} == dict.fromkeys(
        ("examples", "python", "recipes", "guides"), 0)
    assert {k: told[k]["carried_over"] for k in ("examples", "python", "recipes", "guides")} == {
        "examples": 2, "python": 1, "recipes": 1, "guides": 3}
    assert all(told[k]["why"] for k in ("examples", "python", "recipes", "guides"))
    assert manifest["sections"] == {k: v["made"] + v["carried_over"] for k, v in told.items()}
    assert sum(manifest["sections"].values()) == manifest["chunk_count"]


def test_the_output_lists_made_and_carried_over_for_each_section(start, tmp_path, capsys):
    _run(start, tmp_path / "trial")
    said = capsys.readouterr().out
    for label, carried in (("examples", 2), ("python", 1), ("recipes", 1), ("guides", 3)):
        line = [ln for ln in said.splitlines() if ln.startswith(f"[trial] {label} ")]
        assert len(line) == 1 and "0 made" in line[0] and f"{carried} carried over" in line[0], said
    assert any(ln.startswith("[trial] operators ") and "0 carried over" in ln for ln in said.splitlines())


def test_with_all_sections_a_section_without_its_source_is_carried_over(start, tmp_path):
    """Examples and Python are cut from the corpus and the installed program: a trial has neither."""
    out = tmp_path / "trial"
    manifest = _run(start, out, sections="all")
    told = manifest["trial_sections"]
    assert told["examples"] == {"made": 0, "carried_over": 2, "why": told["examples"]["why"]}
    assert "missing" in told["examples"]["why"] and "missing" in told["python"]["why"]
    assert told["python"]["carried_over"] == 1
    assert told["recipes"]["made"] > 1 and told["recipes"]["carried_over"] == 0
    after = _by_id(out)
    assert "recipe:made_up" not in after, "recipes were cut anew, from the tracked files"
    assert _same(after["example:feedback_1"], _by_id(start)["example:feedback_1"])


def test_the_reason_names_a_file_but_no_folder(start, tmp_path):
    manifest = _run(start, tmp_path / "trial", sections="all")
    text = json.dumps(manifest)
    assert "index.tsv" in manifest["trial_sections"]["examples"]["why"]
    for folder in (tmp_path, REPO):
        assert str(folder) not in text and folder.as_posix() not in text


# --- one guide without its page ------------------------------------------------------------
def test_a_guide_without_its_page_is_carried_over(start, tmp_path):
    """Three guides are tracked. The pages of the other seven are in the corpus: the build only
    printed that one is missing, and its chunks were gone."""
    out = tmp_path / "trial"
    manifest = _run(start, out, sections="guides")
    before, after = _by_id(start), _by_id(out)
    for rid in ("guide:write_a_cplusplus_chop:overview", "guide:write_a_cplusplus_chop:s1"):
        assert _same(after[rid], before[rid]), rid
    assert after["guide:write_a_glsl_top:overview"]["text"] != before["guide:write_a_glsl_top:overview"]["text"]
    told = manifest["trial_sections"]["guides"]
    assert told["carried_over"] == 2 and told["made"] > 3
    assert "Write a C++ CHOP" in told["why"] or "7 guides" in told["why"]


def test_a_real_build_still_only_prints_a_missing_guide(tmp_path, monkeypatch, capsys):
    """Without the list a trial hands over, ingest_guides does what it did."""
    monkeypatch.setattr(C, "WIKI_SUPPL", tmp_path / "none")
    monkeypatch.setattr(C, "WIKI_DOCS", tmp_path / "none")
    assert ingest_guides.build(None, count=lambda t: len(t.split())) == []
    assert capsys.readouterr().out.count("MISSING source") == len(ingest_guides.GUIDES)
    missing = []
    assert ingest_guides.build(None, count=lambda t: len(t.split()), missing=missing) == []
    assert missing == [stem for stem, *_ in ingest_guides.GUIDES]


# --- a section that is named must be cut ----------------------------------------------------
@pytest.mark.parametrize("label", ["examples", "python"])
def test_a_named_section_that_can_only_be_carried_over_is_an_error(label, start, tmp_path):
    out = tmp_path / "trial"
    with pytest.raises(trial.TrialError) as stop:
        _run(start, out, sections=f"operators,{label}")
    assert label in str(stop.value) and "--sections" in str(stop.value)
    assert not out.exists()


def test_named_guides_with_no_page_at_all_are_an_error(start, tmp_path, monkeypatch):
    real = trial.sources

    import contextlib

    @contextlib.contextmanager
    def without_guides(repo):
        with real(repo) as corpus:
            C.WIKI_SUPPL = corpus / "no guides"
            yield corpus
    monkeypatch.setattr(trial, "sources", without_guides)
    with pytest.raises(trial.TrialError, match="guides"):
        _run(start, tmp_path / "trial", sections="guides")
    manifest = _run(start, tmp_path / "trial", sections="all")
    assert manifest["trial_sections"]["guides"] == {
        "made": 0, "carried_over": 3, "why": manifest["trial_sections"]["guides"]["why"]}


# --- the starting KB's chunks must be understood --------------------------------------------
def test_a_chunk_of_no_known_section_stops_the_trial(tmp_path):
    start = kit.make_kb(tmp_path / "start", OTHERS + [kit.chunk("x:1", "of an unknown kind", "td_new_store")])
    with pytest.raises(trial.TrialError, match="td_new_store"):
        _run(start, tmp_path / "trial")
    assert not (tmp_path / "trial").exists()


def test_a_starting_kb_whose_manifest_counts_other_sections_stops_the_trial(tmp_path):
    start = kit.make_kb(tmp_path / "start", OTHERS, manifest={"sections": {"examples": 5}})
    with pytest.raises(trial.TrialError, match="examples"):
        _run(start, tmp_path / "trial")


# --- vectors --------------------------------------------------------------------------------
def test_unchanged_texts_keep_their_vectors(start, tmp_path):
    model = kit.Model()
    manifest = _run(start, tmp_path / "trial", model=model)
    assert manifest["vectors"]["kept"] == manifest["chunk_count"]
    assert manifest["vectors"]["embedded"] == 0
    assert len(model.embedded) == 1, "only the comparison asked the model"


def test_only_changed_texts_are_embedded(tmp_path):
    chunks = _cut_now(tmp_path)
    changed = next(c for c in chunks if c["id"].startswith("op:") and c["id"].endswith(":overview"))
    changed["text"] = "what an older chunker wrote for this operator"
    changed["vector"] = kit.vector(changed["text"])
    start = kit.make_kb(tmp_path / "start", chunks + OTHERS)
    model = kit.Model()
    manifest = _run(start, tmp_path / "trial", model=model)
    assert manifest["vectors"]["embedded"] == 1
    assert manifest["vectors"]["kept"] == manifest["chunk_count"] - 1
    assert len(model.embedded) == 2 and len(model.embedded[1]) == 1
    assert "what an older chunker wrote" not in model.embedded[1][0]
    after = _by_id(tmp_path / "trial")[changed["id"]]
    assert [round(float(n), 6) for n in after["vector"]] == [round(n, 6) for n in kit.vector(after["text"])]


def test_100_texts_of_the_starting_kb_are_compared_first(tmp_path):
    many = [kit.chunk(f"example:n{i}", f"example number {i}", "td_example") for i in range(450)]
    start = kit.make_kb(tmp_path / "start", _cut_now(tmp_path) + many)
    model = kit.Model()
    manifest = _run(start, tmp_path / "trial", model=model)
    assert len(model.embedded[0]) == 100 and len(set(model.embedded[0])) == 100
    assert manifest["vectors"]["compared"] == 100
    assert manifest["vectors"]["largest_difference"] <= 1e-6
    assert manifest["vectors"]["allowed"] == 1e-5


def test_a_small_kb_is_compared_whole(tmp_path):
    start = kit.make_kb(tmp_path / "start", OTHERS)
    manifest = _run(start, tmp_path / "trial")
    assert manifest["vectors"]["compared"] == len(OTHERS) < trial.COMPARED


def test_a_rounding_difference_is_no_reason_to_stop(start, tmp_path):
    manifest = _run(start, tmp_path / "trial", model=kit.Model(off=2e-7))
    assert 1e-7 < manifest["vectors"]["largest_difference"] < 1e-6


def test_a_model_that_gives_other_vectors_stops_the_trial(start, tmp_path, capsys):
    """As a model cache did that left out the step which sets vectors to length 1: nothing failed
    then, and the KB was built with wrong vectors."""
    out = tmp_path / "trial"
    with pytest.raises(trial.TrialError) as stop:
        _run(start, out, model=kit.Model(off=3e-5))
    said = str(stop.value)
    assert "vectors" in said and "1e-05" in said and "3e-05" in said
    assert not out.exists()


def test_the_command_line_ends_with_code_2_and_the_sentence(start, tmp_path, monkeypatch, capsys):
    out = tmp_path / "trial"
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--trial-from", str(start), "--out", str(out)])
    monkeypatch.setattr(trial, "ChromaStore", kit.Store)
    monkeypatch.setattr(trial, "load_model", lambda *a, **k: kit.Model(off=0.5))
    with pytest.raises(SystemExit) as stop:
        build_kb.main()
    assert stop.value.code == 2
    said = capsys.readouterr().out
    assert "REFUSED" in said and "the embedding model gives other vectors than the starting KB holds" in said
    assert not out.exists()


def test_vectors_of_another_width_stop_the_trial(start, tmp_path):
    class Wider(kit.Model):
        def encode(self, texts):
            import numpy as np
            return np.zeros((len(texts), kit.WIDTH * 2), dtype="float32")
    with pytest.raises(trial.TrialError, match="vectors"):
        _run(start, tmp_path / "trial", model=Wider())


@pytest.mark.parametrize("change", ["model", "window", "a setting the starting manifest records"])
def test_a_changed_model_or_setting_embeds_everything_anew(change, start, tmp_path, monkeypatch):
    import chunking
    if change == "model":
        monkeypatch.setattr(C, "MODEL_ID", "another-model")
    elif change == "window":
        monkeypatch.setattr(chunking, "EMBED_MAX_TOKENS", 512)
    else:
        doc = json.loads((start / "manifest.json").read_text(encoding="utf-8"))
        doc["embedding"] = {**trial.embedding_setting(), "normalize": True}
        (start / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
    model = kit.Model(off=0.25)             # another model: other vectors, and that is no fault
    out = tmp_path / "trial"
    manifest = _run(start, out, model=model)
    assert manifest["vectors"]["kept"] == 0 and manifest["vectors"]["compared"] == 0
    assert manifest["vectors"]["embedded"] == manifest["chunk_count"] == len(_by_id(start))
    assert manifest["vectors"]["why"]
    assert [len(batch) for batch in model.embedded] == [manifest["chunk_count"]]
    after, before = _by_id(out), _by_id(start)
    carried = after["example:feedback_1"]
    assert (carried["text"], carried["meta"]) == (before["example:feedback_1"]["text"], before["example:feedback_1"]["meta"])
    assert abs(float(carried["vector"][0]) - float(before["example:feedback_1"]["vector"][0]) - 0.25) < 1e-6
    assert manifest["embedding"] == trial.embedding_setting()


def test_a_trial_records_its_embedding_setting(start, tmp_path):
    manifest = _run(start, tmp_path / "trial")
    assert manifest["embedding"] == {"model": C.MODEL_ID, "normalize": False, "max_tokens": 256}
    again = _run(tmp_path / "trial", tmp_path / "second")
    assert again["vectors"]["kept"] == again["chunk_count"]


def test_with_a_changed_model_the_kb_s_own_model_file_is_not_used(start, monkeypatch):
    def torch_way():
        raise ImportError("no sentence_transformers here")
    held = start / trial.EMBEDDER
    held.parent.mkdir(parents=True)
    held.write_bytes(b"a model")
    with pytest.raises(trial.TrialError, match="another model"):
        trial.load_model(start, torch_way=torch_way, onnx_way=lambda kb: pytest.fail("it is the old model"),
                         kb_model_fits=False)


# --- palette and concepts: cut anew from recovered inputs ------------------------------------
def _palette_corpus(folder):
    """A made-up corpus for the palette section: descriptions for some components of the tracked
    catalog, an inner network for some, in the shapes the real files have."""
    catalog = yaml.safe_load(C.expertise_path("palette_semantic_catalog.yaml").read_text(encoding="utf-8"))
    names = sorted(k for k, v in catalog.items() if k != "_metadata" and isinstance(v, dict))
    described = {"Made up": {name: f"What {name} does: it shows  a made-up thing. When you need more, read on."
                             for name in names[::2]},
                 "Other": {names[1].upper(): "Found by a name in other letters."}}
    enriched = {name: {"contained_operators": ["noiseTOP", "nullTOP", "noiseTOP", "a|b"][: 2 + i % 2],
                       "operator_count": 3 + i, "complexity": ("simple", "complex")[i % 2]}
                for i, name in enumerate(names) if i % 3}
    enriched[names[0]] = {"contained_operators": [], "operator_count": 0, "complexity": None}
    (folder / "haiku_output").mkdir(parents=True)
    (folder / "palette_lossless").mkdir(parents=True)
    (folder / "haiku_output" / "palette_descriptions.yaml").write_text(
        yaml.safe_dump(described, allow_unicode=True), encoding="utf-8")
    (folder / "palette_lossless" / "enriched_index.json").write_text(
        json.dumps({"palettes": enriched}), encoding="utf-8")
    return names


def _real_palette_rows(tmp_path, monkeypatch) -> list[dict]:
    corpus = tmp_path / "corpus"
    _palette_corpus(corpus)
    with monkeypatch.context() as m:
        m.setattr(C, "HAIKU", corpus / "haiku_output")
        m.setattr(C, "PAL_LOSSLESS", corpus / "palette_lossless")
        return ingest_palette.build(None)


def test_the_palette_round_trip_gives_the_same_chunks(tmp_path, monkeypatch):
    """Cut from the corpus, stored, recovered from the stored chunks and cut again: every chunk
    the same, in the same order."""
    rows = _real_palette_rows(tmp_path, monkeypatch)
    assert len(rows) > 500 and {r["chunk_type"] for r in rows} == {"block_overview", "block_usecase", "block_io"}
    held = kit.stored(rows)
    recovered = tmp_path / "recovered"
    trial.recover_palette(held, recovered)
    with monkeypatch.context() as m:
        m.setattr(C, "HAIKU", recovered / "haiku_output")
        m.setattr(C, "PAL_LOSSLESS", recovered / "palette_lossless")
        again = kit.stored(ingest_palette.build(None))
    assert [(c["id"], c["text"], c["meta"]) for c in again] == [(c["id"], c["text"], c["meta"]) for c in held]


def test_palette_chunks_in_another_form_are_not_recovered(tmp_path, monkeypatch):
    held = kit.stored(_real_palette_rows(tmp_path, monkeypatch))
    usecase = next(c for c in held if c["meta"]["type"] == "block_usecase")
    usecase["text"] = "a use-case chunk as a later build may write it"
    with pytest.raises(trial.CannotRecover, match="palette"):
        trial.recover_palette(held, tmp_path / "recovered")


NOTED = sorted(IC.CONCEPT_NOTES)


def _concepts_setup(tmp_path, monkeypatch):
    """Made-up terms, pages and stubs for the concepts section, the terms with a note among them."""
    def rec(name, file, text="Some text of the page, long enough to count as a page with real text in it."):
        return {"name": name, "type": "concept", "file": file, "full_content": text,
                "sections": [{"title": "Main Content", "content": text}]}
    concepts = [rec("Instance", "Instance.htm"), rec("Cook", "Cook.htm"), rec("Panel Value", "Panel_Value.htm"),
                rec("A Page Without A Term", "A_Page.htm"), rec("Palette:rgbContrast", "Palette-rgbContrast.htm")]
    terms = {term: f"A model's line about {term}." for term in NOTED}
    terms.update({
        "Instance": "A model's line that the written stub replaces.",
        "Panel Value": "A panel value: a number  a panel gives. NOTE: this is part of the line itself.",
        ".tog": "A geometry file. Related operators: none that the registry names.",
        "rgbContrast": "A palette component named without its prefix.",
        "Null": "", "123": "A term that reads as a number.", "Yes": "A term that reads as a truth value.",
        "Über: größe": "A term with a colon and letters outside ASCII — and a dash.",
    })
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(json.dumps({"pages": {
        "Instance.htm": {"page": "Instance", "use": "useful", "when": "w",
                         "stub": "Instancing: one geometry drawn many times."},
        "A_Page.htm": {"page": "A Page Without A Term", "use": "useful", "when": "w", "stub": "A written stub."}}}),
        encoding="utf-8")
    monkeypatch.setattr(IC, "GUIDE_STUBS", stubs)
    ops = [{"name": "Geometry COMP", "concepts": ["Instance", "Cook"]}, {"name": "Null TOP", "concepts": ["Cook", ".tog"]}]
    return types.SimpleNamespace(operators=ops, concepts=concepts), terms


def _concept_rows(idn, haiku, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(C, "HAIKU", haiku)
        return IC.build(idn, count=lambda t: len(t.split()))


def test_the_concepts_round_trip_gives_the_same_chunks(tmp_path, monkeypatch):
    idn, terms = _concepts_setup(tmp_path, monkeypatch)
    haiku = tmp_path / "corpus" / "haiku_output"
    haiku.mkdir(parents=True)
    (haiku / "concept_semantic_descriptions.yaml").write_text(yaml.safe_dump(terms, allow_unicode=True, sort_keys=False),
                                                              encoding="utf-8")
    rows = _concept_rows(idn, haiku, monkeypatch)
    texts = {r["meta"]["term"]: r["text"] for r in rows}
    assert "Instancing: one geometry drawn many times." in texts["Instance"]
    assert "Related operators: Geometry COMP, Null TOP." in texts["Cook"] and "NOTE:" in texts["Cook"]
    assert "[read: get_operator_info(" in texts["Panel Value"]
    assert any(r["meta"].get("entry_source") for r in rows), "a page without a term has an entry too"
    held = kit.stored(rows)
    recovered = tmp_path / "recovered"
    trial.recover_concepts(held, recovered, idn)
    again = kit.stored(_concept_rows(idn, recovered / "haiku_output", monkeypatch))
    assert [(c["id"], c["text"], c["meta"]) for c in again] == [(c["id"], c["text"], c["meta"]) for c in held]


def test_a_note_that_was_reworded_since_is_still_taken_off(tmp_path, monkeypatch):
    """The chunk holds the note of the build that made it. The code of the trial has another one."""
    idn, terms = _concepts_setup(tmp_path, monkeypatch)
    haiku = tmp_path / "corpus" / "haiku_output"
    haiku.mkdir(parents=True)
    (haiku / "concept_semantic_descriptions.yaml").write_text(yaml.safe_dump(terms, allow_unicode=True, sort_keys=False),
                                                              encoding="utf-8")
    held = kit.stored(_concept_rows(idn, haiku, monkeypatch))
    monkeypatch.setitem(IC.CONCEPT_NOTES, "Cook", "NOTE: the note in other words.")
    recovered = tmp_path / "recovered"
    trial.recover_concepts(held, recovered, idn)
    got = yaml.safe_load((recovered / "haiku_output" / "concept_semantic_descriptions.yaml").read_text(encoding="utf-8"))
    assert got["Cook"] == "A model's line about Cook."
    assert list(got) == [c["meta"]["term"] for c in held if not c["meta"].get("entry_source")]


def test_concept_chunks_in_another_form_are_not_recovered(tmp_path):
    held = [kit.chunk("concept:cook", "COOKING, as a later build may write it", "td_concept", "concept", term="Cook")]
    with pytest.raises(trial.CannotRecover, match="concept"):
        trial.recover_concepts(held, tmp_path / "recovered", types.SimpleNamespace(operators=[], concepts=[]))


def test_a_trial_cuts_palette_anew_and_keeps_every_vector(tmp_path, monkeypatch):
    """From the starting KB alone: the made-up corpus is gone when the trial runs."""
    held = kit.stored(_real_palette_rows(tmp_path, monkeypatch))
    start = kit.make_kb(tmp_path / "start", held + OTHERS)
    out = tmp_path / "trial"
    model = kit.Model()
    manifest = _run(start, out, sections="palette", model=model)
    assert manifest["trial_sections"]["palette"] == {"made": len(held), "carried_over": 0,
                                                     "from": manifest["trial_sections"]["palette"]["from"]}
    assert "recovered" in manifest["trial_sections"]["palette"]["from"]
    assert manifest["vectors"]["embedded"] == 0
    after = kit.Store().read(out)
    assert [(c["id"], c["text"], c["meta"]) for c in after[:len(held)]] == [(c["id"], c["text"], c["meta"]) for c in held]


def test_palette_that_cannot_be_recovered_is_carried_over_unless_it_is_named(tmp_path, monkeypatch):
    held = kit.stored(_real_palette_rows(tmp_path, monkeypatch))
    next(c for c in held if c["meta"]["type"] == "block_usecase")["text"] = "in another form"
    start = kit.make_kb(tmp_path / "start", held + OTHERS)
    with pytest.raises(trial.TrialError, match="palette"):
        _run(start, tmp_path / "trial", sections="palette")
    manifest = _run(start, tmp_path / "trial", sections="all")
    told = manifest["trial_sections"]["palette"]
    assert told["made"] == 0 and told["carried_over"] == len(held) and "recovered" in told["why"]


def test_a_starting_kb_without_palette_chunks_has_nothing_to_recover(start, tmp_path):
    with pytest.raises(trial.TrialError, match="palette"):
        _run(start, tmp_path / "trial", sections="palette")
    told = _run(start, tmp_path / "trial", sections="all")["trial_sections"]
    assert "palette" not in told or told["palette"] == {"made": 0, "carried_over": 0, "why": told["palette"]["why"]}


# --- what the trial knows of the sections ----------------------------------------------------
def test_every_corpus_file_a_section_lists_is_known_to_the_trial():
    """A section that comes to open a new corpus file must be told to the trial: it decides from
    this list whether the section can be cut, without running it."""
    import importlib
    for mod_name, label in build_kb.SECTION_ORDER:
        try:
            mod = importlib.import_module(mod_name)
        except ModuleNotFoundError:
            continue
        listed = {p.name for p in getattr(mod, "INPUTS", []) if C.RES in p.parents}
        if label == "guides":
            assert listed == {f"{stem}.htm" for stem, *_ in ingest_guides.GUIDES}
            continue
        with trial.sources(REPO) as corpus:
            needs = trial.corpus_needs(label)
            assert all(corpus in p.parents for p in needs), label
        assert {p.name for p in needs} == listed, label


def test_every_store_of_the_build_has_its_section():
    stores = {v for k, v in vars(C).items() if k.startswith("STORE_")}
    assert set(trial.SECTION_OF_STORE) == stores
    assert set(trial.SECTION_OF_STORE.values()) <= {label for _, label in build_kb.SECTION_ORDER}


def test_the_made_up_kb_sorts_its_chunks_as_the_trial_does():
    assert kit.SECTION_OF == trial.SECTION_OF_STORE


def test_values_of_a_computer_in_the_registry_mean_operators_must_be_cut_anew(tmp_path):
    """The rule of machine_menus.py cleans the registry. Operators chunks carried over from that
    KB would still hold what the rule took out."""
    ops = kit.operators()
    ops[0]["parameters"].append({"code": "localaddress", "display_name": "Local Address", "page": "Noise",
                                 "type": "menu", "menuNames": ["192.0.2.77"], "menuLabels": ["192.0.2.77"]})
    start = kit.make_kb(tmp_path / "start", OTHERS + [
        kit.chunk("param:noisetop_class:noise", "Noise TOP parameters: localaddress 192.0.2.77", "td_param")], ops)
    with pytest.raises(trial.TrialError, match="operators"):
        _run(start, tmp_path / "trial", sections="build")
    assert not (tmp_path / "trial").exists()
    _run(start, tmp_path / "trial", sections="operators,build")
    assert not any("192.0.2.77" in c["text"] for c in kit.Store().read(tmp_path / "trial"))
