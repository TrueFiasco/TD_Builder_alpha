"""The four search files of a KB build: the parameter lane and the two ONNX models.

HERMETIC: made-up operators and numbers. The last test exports a tiny model with random
weights, where torch, transformers and ONNX Runtime are installed (not in the light CI lanes);
the real models are checked by the build step itself, before it writes anything.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "kb_build") not in sys.path:
    sys.path.insert(0, str(REPO / "kb_build"))

import build_search_files as S  # noqa: E402


def _op(name, *pars):
    family = name.rsplit(" ", 1)[1]
    return {"name": name, "python_class": name.replace(" ", "").lower(), "family": family,
            "parameters": [dict(zip(("code", "display_name", "description"), p), page="Page") for p in pars]}


OPERATORS = [
    _op("Rectangle TOP", ("cornerradius", "Corner Radius", "- Rounds  the\ncorners.")),
    _op("Text TOP", ("cornerradius", "Corner Radius", "Rounds the corners."), ("font", "Font", None)),
    _op("Text COMP", ("cornerradius", "Corner Radius", "Another sentence.")),
]


def test_operators_that_say_the_same_share_one_entry():
    entries = S.entries_of(OPERATORS)
    assert [(e["code"], e["desc"], [op[0] for op in e["ops"]]) for e in entries] == [
        ("cornerradius", "Rounds the corners.", ["Rectangle TOP", "Text TOP"]),
        ("font", "", ["Text TOP"]),
        ("cornerradius", "Another sentence.", ["Text COMP"])]
    assert S.check_entries(entries, OPERATORS) == 4


def test_a_menus_words_are_in_no_entry():
    operators = [_op("Text TOP", ("alignx", "Align", "Where."))]
    operators[0]["parameters"][0].update(menuNames=["left"], menuLabels=["Left Edge"], default="left")
    assert "eft" not in str(S.entries_of(operators))


def test_the_embedded_text_names_the_operators_or_their_families():
    entries = S.entries_of(OPERATORS)
    assert S.text_of(entries[0]) == "Corner Radius (Rectangle TOP, Text TOP): Rounds the corners."
    assert S.text_of(entries[1]) == "Font (Text TOP)"
    many = S.entries_of([_op(f"N{i} {f}", ("x", "X", "D")) for i, f in enumerate(["TOP", "TOP", "SOP", "TOP"])])
    assert S.text_of(many[0]) == "X (many TOPs/SOPs): D"


def test_a_lost_or_a_doubled_parameter_stops_the_step():
    for spoil in (lambda e: e.pop(), lambda e: e.append(e[0]), lambda e: e[0]["ops"].pop()):
        entries = S.entries_of(OPERATORS)
        spoil(entries)
        with pytest.raises(S.SearchFilesError):
            S.check_entries(entries, OPERATORS)


def test_vectors_that_do_not_fit_stop_the_step():
    good = np.eye(3, 4, dtype=np.float32)
    S.check_vectors(good, 3, 4)
    for bad, n in ((good, 4), (good * 2, 3), (good.astype(np.float64), 3), (good * np.nan, 3)):
        with pytest.raises(S.SearchFilesError):
            S.check_vectors(bad, n, 4)


def test_a_model_that_answers_otherwise_stops_the_step():
    assert S.check_same("m", [1.0, 2.0], [1.0, 2.0], 1e-6) == 0
    for other in ([1.0, 2.1], [1.0, float("nan")]):
        with pytest.raises(S.SearchFilesError):
            S.check_same("m", [1.0, 2.0], other, 1e-6)


def test_the_files_of_an_earlier_build_are_removed_and_no_others(tmp_path):
    weights = tmp_path / "models" / S.CE_DIRNAME / "model.safetensors"
    for path in [weights, *(tmp_path / n for n in (*S.FILES, *S.BESIDE))]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    S.clear(tmp_path)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [weights]
    S.clear(tmp_path)                   # none there: nothing to do


def test_the_downloaded_files_are_not_offered_to_git():
    import subprocess
    names = [f"KB/{n}" for n in (*S.FILES, *S.BESIDE)]
    done = subprocess.run(["git", "check-ignore", "--no-index", *names], cwd=REPO, capture_output=True, text=True)
    assert sorted(done.stdout.split()) == sorted(names), done.stderr


def test_a_kb_to_be_published_names_its_version_and_release():
    import build_kb
    shipped = json.loads((REPO / "KB" / "manifest.json").read_text(encoding="utf-8"))
    header = build_kb.release_header(shipped["version"])
    assert header == {k: shipped[k] for k in ("name", "version", "release")}
    assert build_kb.release_header(None) == {}
    for bad in ("0.3", "v0.3.0", "0.3.0-beta", "0.3.0 ", "", "1" * 5000 + ".0.0"):
        with pytest.raises(ValueError):
            build_kb.release_header(bad)


def test_a_build_that_could_not_make_them_does_not_end_well():
    """The last lines of build_kb.main(): the KB is staged, and the exit code says it lacks something."""
    source = (REPO / "kb_build" / "build_kb.py").read_text(encoding="utf-8")
    end = source[source.index("search_files = build_search_files.build"):]
    assert "incomplete = " in end and "NOT COMPLETE" in end
    assert end.index("write_kb_receipt") < end.index("if incomplete:") < end.index("sys.exit(1)")


@pytest.mark.parametrize("scores", [False, True])
def test_an_exported_model_answers_as_the_model_does(scores):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    pytest.importorskip("onnxruntime")
    tokenizers = pytest.importorskip("tokenizers")
    torch.manual_seed(1)
    config = transformers.BertConfig(vocab_size=12, hidden_size=16, num_hidden_layers=2, num_attention_heads=2,
                                     intermediate_size=32, max_position_embeddings=40, num_labels=1)
    model = (transformers.BertForSequenceClassification if scores else transformers.BertModel)(config).eval()
    vocab = {w: i for i, w in enumerate(["[PAD]", "[UNK]", *"abcdefghij"])}
    tokenizer = tokenizers.Tokenizer(tokenizers.models.WordLevel(vocab, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = tokenizers.pre_tokenizers.Whitespace()
    texts = ["a", "b c d e f g h", "a b " * 30, "j i"]              # the third is cut at 32
    got = S.Onnx(S.export(model, scores), tokenizer.to_str(), 32, 1).run(texts, batch=3)

    tokenizer.enable_truncation(32)
    for text, row in zip(texts, got):
        with torch.no_grad():
            out = model(input_ids=torch.tensor([tokenizer.encode(text).ids]))
        want = out.logits[0] if scores else out.last_hidden_state[0].mean(0)
        assert np.abs(row - want.numpy()).max() < 1e-5
