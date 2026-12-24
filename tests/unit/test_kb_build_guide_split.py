"""All of an authoring guide reaches the index (ticket 73, fault 1).

HERMETIC: made-up guides in a temporary folder and a made-up token count (one
token per word). No KB, no corpus, no ML deps, no model.

WHY. `ingest_guides` cut every section at 1,200 characters, so 60,492 of the
151,844 characters of the ten guides were in no index (ticket 42's search could
not find `TDInstanceCustomAttrib`, 2,643 characters into its section). The cut
did not fit the embedding model either: it reads 256 tokens, and 55 of the 133
chunks were longer. A section is now split into parts the model reads whole.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import chunking  # noqa: E402
import common as C  # noqa: E402
import ingest_guides as G  # noqa: E402


def words(text: str) -> int:
    """The made-up model: one token per word."""
    return len(text.split())


def _all_words(chunks):
    return " ".join(chunks).split()


# ---------------------------------------------------------------------------
# the splitter
# ---------------------------------------------------------------------------
def test_split_keeps_every_word_once_in_order_and_fits_the_budget():
    blocks = [" ".join(f"a{i}" for i in range(30)),
              " ".join(f"b{i}" for i in range(30)),
              " ".join(f"c{i}" for i in range(30))]
    chunks = chunking.split_blocks(blocks, words, 40)
    assert _all_words(chunks) == " ".join(blocks).split()
    assert all(words(c) <= 40 for c in chunks)


def test_split_breaks_between_paragraphs_not_inside_one():
    a, b, c = "one two three four", "five six seven eight", "nine ten"
    assert chunking.split_blocks([a, b, c], words, 8) == [f"{a} {b}", c]


def test_a_block_too_long_breaks_between_its_lines():
    code = "\n".join(f"line{i} x y z" for i in range(6))          # 24 words, 4 per line
    chunks = chunking.split_blocks(["intro text", code], words, 10)
    assert _all_words(chunks) == f"intro text {code}".split()
    assert all(words(c) <= 10 for c in chunks)
    assert all(c.split()[0] in ("intro", "line0", "line2", "line4") for c in chunks)


def test_a_line_too_long_breaks_between_sentences_then_words():
    line = "First sentence has five words. Second one is here too. " + " ".join(["w"] * 12)
    chunks = chunking.split_blocks([line], words, 6)
    assert _all_words(chunks) == line.split()
    assert chunks[0] == "First sentence has five words."
    assert all(words(c) <= 6 for c in chunks)


def test_a_heading_line_moves_on_with_the_text_under_it():
    chunks = chunking.split_blocks(["a b c d e f", "#### Uniforms", "g h i j k"], words, 8)
    assert chunks == ["a b c d e f", "#### Uniforms g h i j k"]


def test_no_room_for_text_is_an_error():
    with pytest.raises(ValueError):
        chunking.split_blocks(["a b"], words, 0)


class _Model:
    def __init__(self, n):
        self.max_seq_length = n


def test_build_stops_when_the_model_reads_another_length():
    chunking.check_window(_Model(chunking.EMBED_MAX_TOKENS))
    with pytest.raises(RuntimeError, match="512"):
        chunking.check_window(_Model(512))
    chunking.check_window(_Model(512), model_id="some/other-model")   # a re-embed arm


# ---------------------------------------------------------------------------
# the guide ingest
# ---------------------------------------------------------------------------
SHORT = "A short section that fits in one chunk."
LONG_P1 = " ".join(f"first{i}" for i in range(40)) + "."
LONG_P2 = " ".join(f"second{i}" for i in range(40)) + "."
CODE = "\n".join(["```glsl", "# not a heading, a comment",
                  "uniform vec4 uColor;", "", "## also not a heading",
                  "out vec4 fragColor;", "```"])
MD = f"""# Write a GLSL TOP

## Short

{SHORT}

## Long

{LONG_P1}

{LONG_P2}

TDInstanceCustomAttrib is named at the very end.

### Code

{CODE}
"""

HTML = """<title>Write a C++ CHOP - Derivative</title>
<h1 id="firstHeading">Write a CPlusPlus CHOP</h1>
<div class="mw-parser-output">
<p>Intro paragraph of the page.</p>
<div id="toc" class="toc"><h2>Contents</h2><ul><li>1 Overview</li><li>2 Deep</li></ul></div>
<h2><span class="mw-headline">Overview</span><span class="mw-editsection">[edit]</span></h2>
<p>Read the plugin page first.</p>
<h2><span class="mw-headline">Deep</span></h2>
<p>Before the deep heading.</p>
<h4><span class="mw-headline">Line Strips</span><span class="mw-editsection">[<a>edit</a>]</span></h4>
<p>Text under the fourth-level heading.</p>
<ul><li>first item</li><li>second item</li></ul>
<h3><span class="mw-headline">After</span><span class="mw-editsection">[edit]</span></h3>
<p>The section after it keeps its title.</p>
<div class="mw-lingo-tooltip"><div class="mw-lingo-definition">A glossary definition.</div></div>
</div>"""


@pytest.fixture
def guides(tmp_path, monkeypatch):
    md_dir, htm_dir = tmp_path / "wiki_supplemental", tmp_path / "docs"
    md_dir.mkdir()
    htm_dir.mkdir()
    (md_dir / "Write_a_GLSL_TOP.md").write_text(MD, encoding="utf-8")
    (htm_dir / "Write_a_CPlusPlus_CHOP.htm").write_text(HTML, encoding="utf-8")
    monkeypatch.setattr(C, "WIKI_SUPPL", md_dir)
    monkeypatch.setattr(C, "WIKI_DOCS", htm_dir)
    monkeypatch.setattr(G, "GUIDES", [
        ("Write_a_GLSL_TOP", "Write a GLSL TOP", "TOP", "GLSL", "md"),
        ("Write_a_CPlusPlus_CHOP", "Write a C++ CHOP", "CHOP", "C++ CPlusPlus", "htm")])
    monkeypatch.setattr(chunking, "EMBED_TEXT_TOKENS", 60)
    return {r["id"]: r for r in G.build(None, count=words)}


def test_a_section_that_fits_is_one_chunk_with_its_old_id_and_text(guides):
    row = guides["guide:write_a_glsl_top:s0"]
    assert row["text"] == (f"GUIDE: Write a GLSL TOP — Short. {SHORT} "
                           f"(wiki: https://docs.derivative.ca/Write_a_GLSL_TOP)")
    assert "part" not in row["meta"]
    assert row["meta"]["section"] == "Short" and row["meta"]["type"] == "guide"
    assert row["parent_chunk"] == "guide:write_a_glsl_top:overview"


def test_a_long_section_is_split_not_cut(guides):
    parts = [guides[i] for i in ("guide:write_a_glsl_top:s1", "guide:write_a_glsl_top:s1:p2")]
    assert "guide:write_a_glsl_top:s1:p3" not in guides
    text = " ".join(p["text"] for p in parts)
    for w in (LONG_P1.split() + LONG_P2.split() + ["TDInstanceCustomAttrib"]):
        assert w in text.split(), w
    # paragraph borders: the second paragraph starts the second part
    assert "(part 2 of 2). second0 " in parts[1]["text"]
    assert parts[0]["text"].split()[-3] == "first39."
    for k, p in enumerate(parts, start=1):
        assert p["text"].startswith(f"GUIDE: Write a GLSL TOP — Long (part {k} of 2). ")
        assert p["text"].endswith("(wiki: https://docs.derivative.ca/Write_a_GLSL_TOP)")
        assert (p["meta"]["section"], p["meta"]["part"], p["meta"]["parts"]) == ("Long", k, 2)
        assert p["meta"]["guide_name"] == "Write a GLSL TOP"
        assert p["chunk_type"] == "guide_section" and p["meta"]["type"] == "guide"


def test_no_chunk_is_longer_than_the_model_reads(guides):
    assert guides
    assert all(words(r["text"]) <= 60 for r in guides.values())


def test_lines_inside_a_code_fence_are_code_not_headings(guides):
    code = guides["guide:write_a_glsl_top:s2"]["text"]
    assert "# not a heading, a comment" in code and "## also not a heading" in code
    assert "guide:write_a_glsl_top:s3" not in guides


def test_html_guide_keeps_text_under_a_deep_heading_and_its_lists(guides):
    deep = guides["guide:write_a_cplusplus_chop:s2"]["text"]
    assert deep == ("GUIDE: Write a C++ CHOP — Deep. Before the deep heading. #### Line Strips "
                    "Text under the fourth-level heading. - first item - second item "
                    "(wiki: https://docs.derivative.ca/Write_a_CPlusPlus_CHOP)")
    after = guides["guide:write_a_cplusplus_chop:s3"]["text"]
    assert after.startswith("GUIDE: Write a C++ CHOP — After. The section after it keeps its title.")


def test_html_contents_box_is_not_a_section_and_ids_keep_their_numbers(guides):
    ids = sorted(i for i in guides if i.startswith("guide:write_a_cplusplus_chop:"))
    assert ids == ["guide:write_a_cplusplus_chop:overview", "guide:write_a_cplusplus_chop:s1",
                   "guide:write_a_cplusplus_chop:s2", "guide:write_a_cplusplus_chop:s3"]
    assert guides["guide:write_a_cplusplus_chop:s1"]["meta"]["section"] == "Overview"
    everything = " ".join(r["text"] for r in guides.values())
    assert "Contents" not in everything and "glossary definition" not in everything
    assert "[edit]" not in everything


def test_overview_names_the_sections_and_keeps_the_intro(guides):
    ov = guides["guide:write_a_cplusplus_chop:overview"]
    assert ov["text"] == ("GUIDE: Write a C++ CHOP — TouchDesigner authoring guide "
                          "(C++ CPlusPlus CHOP). Intro paragraph of the page. "
                          "Covers: Overview; Deep; After. "
                          "wiki: https://docs.derivative.ca/Write_a_CPlusPlus_CHOP")
    assert ov["chunk_type"] == "guide_overview" and ov["meta"]["type"] == "guide"


def test_an_intro_longer_than_the_overview_gets_its_own_chunks(tmp_path, monkeypatch):
    intro = " ".join(f"intro{i}." for i in range(90))
    htm = tmp_path / "docs"
    htm.mkdir()
    (htm / "Write_a_CUDA_DLL.htm").write_text(
        f'<div class="mw-parser-output"><p>{intro}</p><h2>Overview</h2><p>Body.</p></div>',
        encoding="utf-8")
    monkeypatch.setattr(C, "WIKI_DOCS", htm)
    monkeypatch.setattr(G, "GUIDES", [("Write_a_CUDA_DLL", "Write a CUDA DLL", None, "CUDA", "htm")])
    monkeypatch.setattr(chunking, "EMBED_TEXT_TOKENS", 60)
    rows = {r["id"]: r for r in G.build(None, count=words)}
    assert all(words(r["text"]) <= 60 for r in rows.values())
    assert "intro0." in rows["guide:write_a_cuda_dll:overview"]["text"]
    intro_rows = [r for i, r in rows.items() if i.startswith("guide:write_a_cuda_dll:intro")]
    assert len(intro_rows) >= 2
    seen = " ".join(r["text"] for r in intro_rows).split()
    assert all(w in seen for w in intro.split())
    assert all(r["meta"]["section"] == "Introduction" for r in intro_rows)


def test_asking_for_the_counter_loads_nothing(monkeypatch):
    """A section with nothing to size (no page records, in a test or in CI) must
    not need the model or the `transformers` package."""
    def _boom(model_id):
        raise AssertionError("tokenizer loaded before any text was counted")
    monkeypatch.setattr(chunking, "_tokenizer", _boom)
    count = chunking.token_counter()
    with pytest.raises(AssertionError):
        count("now it is needed")


def test_a_tokenizer_that_cannot_be_loaded_stops_the_build(monkeypatch):
    class _Auto:
        @staticmethod
        def from_pretrained(name):
            raise OSError(f"{name} is not in the local cache")
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(AutoTokenizer=_Auto))
    chunking._tokenizer.cache_clear()
    with pytest.raises(RuntimeError, match="tokenizer of the embedding model"):
        chunking.token_counter()("text")
    chunking._tokenizer.cache_clear()


REAL_COUNTS = """
import sys
sys.modules["torch"] = None
import chunking, common as C, transformers
try:
    transformers.AutoTokenizer.from_pretrained(
        f"sentence-transformers/{C.MODEL_ID}", local_files_only=True)
except Exception:
    sys.exit(3)
count = chunking.token_counter()
print(count("hello world"), count(""))
"""


def test_real_tokenizer_counts_without_the_models_own_marks():
    """Only where the model is already on this machine; never downloads.

    In a process of its own that hides torch: where it is installed `transformers` loads it
    along, for a tokenizer that has no use for it (ticket 178)."""
    if importlib.util.find_spec("transformers") is None:
        pytest.skip("transformers is not installed")
    done = subprocess.run(
        [sys.executable, "-c", REAL_COUNTS], capture_output=True, text=True, timeout=600,
        env={**os.environ, "PYTHONPATH": str(REPO / "kb_build"), "HF_HUB_OFFLINE": "1"})
    if done.returncode == 3:
        pytest.skip("embedding model not in the local cache")
    assert done.stdout.split() == ["2", "0"], done.stderr
