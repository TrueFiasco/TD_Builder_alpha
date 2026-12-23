"""
Split long text into chunks the embedding model reads whole (ticket 73).

The embedding model (common.MODEL_ID, all-MiniLM-L6-v2) reads the first 256
word pieces of a text, two of them its own start and end marks, and ignores
the rest without a word. A chunk longer than that is only half in the vector
index. The authoring guides used to be cut at 1,200 characters per section
instead: 40 % of their text was in no index at all, and 55 of the 133 chunks
that were written were still longer than the model reads.

split_blocks() packs a section's blocks (paragraphs, list items, table rows,
code blocks) into chunks under a token budget. It breaks between blocks; a
block too long on its own breaks between its lines, a line between its
sentences, a sentence between its words. Nothing is dropped and nothing is
repeated.

The count is the model's own tokenizer (token_counter). It is loaded from the
local model cache or fetched like the model itself; without it the build stops,
because a guess in characters is what this replaces.
"""
from __future__ import annotations

import functools
import re
from typing import Callable

import common as C

# all-MiniLM-L6-v2: max_seq_length 256, including [CLS] and [SEP].
EMBED_MAX_TOKENS = 256
EMBED_TEXT_TOKENS = EMBED_MAX_TOKENS - 2      # what is left for the text itself

_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")
_MD_HEADING = re.compile(r"^#{1,6}\s")


def squash(s: str) -> str:
    return " ".join((s or "").split())


@functools.lru_cache(maxsize=None)
def _tokenizer(model_id: str):
    name = model_id if "/" in model_id else f"sentence-transformers/{model_id}"
    try:
        from transformers import AutoTokenizer
        return AutoTokenizer.from_pretrained(name)
    except Exception as e:      # not installed, not cached and no network, or no such model
        raise RuntimeError(
            f"cannot load the tokenizer of the embedding model {name} ({e!r}); the build "
            f"needs it to size the guide chunks") from e


def token_counter(model_id: str = C.MODEL_ID) -> Callable[[str], int]:
    """count(text) -> the number of word pieces the embedding model makes of
    ``text``, without its start and end marks (compare with EMBED_TEXT_TOKENS).
    The tokenizer is loaded at the first count, so a build that has no text to
    size needs neither the model nor the `transformers` package."""
    def count(text: str) -> int:
        return len(_tokenizer(model_id).encode(
            text, add_special_tokens=False, truncation=False, verbose=False))
    return count


def check_window(model, model_id: str = C.MODEL_ID) -> None:
    """Stop when the loaded embedding model does not read EMBED_MAX_TOKENS
    tokens: the guide chunks were sized for that number."""
    if model_id != C.MODEL_ID:
        return                                  # a re-embed with another model sizes nothing here
    seen = getattr(model, "max_seq_length", None)
    if seen != EMBED_MAX_TOKENS:
        raise RuntimeError(
            f"the embedding model {model_id} reads {seen} tokens, but the guide chunks were "
            f"sized for {EMBED_MAX_TOKENS} (kb_build/chunking.py EMBED_MAX_TOKENS)")


def _hard_split(word: str, count: Callable[[str], int], budget: int) -> list[str]:
    """A single 'word' longer than the budget (a long hash or URL): cut by characters."""
    out: list[str] = []
    while word:
        k = len(word)
        while k > 1 and count(word[:k]) > budget:
            k = max(1, k // 2)
        # grow back towards the largest prefix that fits
        while k < len(word) and count(word[: k + 1]) <= budget:
            k += 1
        out.append(word[:k])
        word = word[k:]
    return out


def _pack(pieces: list[str], count: Callable[[str], int], budget: int) -> list[str]:
    """Join consecutive pieces with a space while the result fits."""
    out: list[str] = []
    cur = ""
    for p in pieces:
        cand = f"{cur} {p}" if cur else p
        if cur and count(cand) > budget:
            out.append(cur)
            cur = p
        else:
            cur = cand
    if cur:
        out.append(cur)
    return out


def _units(block: str, count: Callable[[str], int], budget: int) -> list[str]:
    """One block as pieces that each fit the budget: the block itself, else its
    lines, else a line's sentences, else a sentence's words."""
    whole = squash(block)
    if not whole:
        return []
    if count(whole) <= budget:
        return [whole]
    out: list[str] = []
    for line in (squash(ln) for ln in block.split("\n")):
        if not line:
            continue
        if count(line) <= budget:
            out.append(line)
            continue
        for sent in _SENTENCE_END.split(line):
            if count(sent) <= budget:
                out.append(sent)
                continue
            words: list[str] = []
            for w in sent.split():
                words.extend([w] if count(w) <= budget else _hard_split(w, count, budget))
            out.extend(_pack(words, count, budget))
    return out


def split_blocks(blocks: list[str], count: Callable[[str], int], budget: int) -> list[str]:
    """Chunk bodies, each one line of text with ``count(body) <= budget``,
    holding every word of ``blocks`` once and in order.

    A block may hold several lines (a code block, a list, a table). A chunk
    does not end on a heading line (``#### Title``) when the text under it
    would start the next chunk: the heading moves along with its text."""
    if budget < 1:
        raise ValueError("no room for text in a chunk: the heading alone fills the model's window")
    units = [u for b in blocks for u in _units(b, count, budget)]
    chunks: list[list[str]] = []
    cur: list[str] = []
    for text in units:
        if cur and count(" ".join(cur + [text])) > budget:
            carry: list[str] = []
            if len(cur) > 1 and _MD_HEADING.match(cur[-1]) \
                    and count(" ".join([cur[-1], text])) <= budget:
                carry = [cur.pop()]
            chunks.append(cur)
            cur = carry
        cur.append(text)
    if cur:
        chunks.append(cur)
    return [" ".join(c) for c in chunks]
