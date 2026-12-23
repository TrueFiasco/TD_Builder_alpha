"""The entries that carry checked facts fit what the embedding model reads (ticket 82).

The model reads 256 word pieces of a text, two of them its own marks, and ignores the rest
without a word: the end of a longer note is in the word index only. The count needs the
model's tokenizer, so this sits with the search tests (`retrieval-pr`, full dependencies)
and not in the lanes without the ML stack. No KB is read and nothing is embedded.
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import chunking  # noqa: E402
import common as C  # noqa: E402
import ingest_concepts  # noqa: E402
import ingest_recipes  # noqa: E402

# A noted term that is no wiki page keeps the definition of the corpus, which is not tracked.
DEFINITIONS = {
    "lister COMP": "A flexible data display and management component for presenting tabular "
                   "information with configurable columns, sorting, and interactive features.",
}


def _too_long(rows) -> dict:
    count = chunking.token_counter()
    return {r["id"]: n for r in rows if (n := count(r["text"])) > chunking.EMBED_TEXT_TOKENS}


def test_the_model_reads_every_noted_concept_entry_whole(monkeypatch, tmp_path):
    notes = ingest_concepts.CONCEPT_NOTES
    stubs = json.loads(ingest_concepts.GUIDE_STUBS.read_text(encoding="utf-8"))["pages"]
    pages = [{"name": e["page"], "file": f, "full_content": "The text of the page."}
             for f, e in stubs.items() if e.get("stub") and e["page"] in notes]
    unknown = set(notes) - {p["name"] for p in pages} - set(DEFINITIONS)
    assert not unknown, f"no page with a stub: add the definition the build uses for {unknown}"
    (tmp_path / "concept_semantic_descriptions.yaml").write_text(
        yaml.safe_dump({t: DEFINITIONS.get(t, "") for t in notes}), encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", tmp_path)
    rows = ingest_concepts.build(types.SimpleNamespace(operators=[], concepts=pages))
    assert len(rows) == len(notes)
    assert _too_long(rows) == {}


def test_the_model_reads_every_recipe_whole():
    assert _too_long(ingest_recipes.build(None)) == {}
