"""
§6.x Authoring guides -> GUIDE chunks (guide_overview / guide_section).

The `Write_a_*` wiki pages are how-to authoring docs (write a GLSL TOP, a C++ CHOP,
a CUDA DLL, a Shared-Memory CHOP, ...). They answer goal-shaped "how do I write a
…" queries that no operator/parameter chunk covers. The Phase-0 `howto` predicates
already accept `type:"guide"` (e.g. ho-07), so indexing these lifts howto directly.

Each guide -> one `guide_overview` (title + intro + section index, the richest
discriminator) + its sections as `guide_section` chunks. A section is one chunk
when the embedding model reads it whole (chunking.EMBED_MAX_TOKENS); a longer one
is split at paragraph, list-item, table-row or code-line borders into parts
`s<i>`, `s<i>:p2`, ... Every part carries the guide and section heading, and no
text is cut (ticket 73: the sections used to be cut at 1,200 characters, which
kept 40 % of the guides out of the index). Chunk_type stays granular for the
histogram, but **meta.type is forced to "guide"** so the howto `type_any` predicate
matches (it lists "guide", not "guide_overview"). Guides assert NO operator identity
(no python_class) so they stay clean through the name-integrity gate.

Sources (10 unique guides): the 3 GLSL guides from the clean markdown in
KB/wiki_supplemental; the other 7 from the MediaWiki HTML in
Resources/Learn/OfflineHelp/https.docs.derivative.ca (parsed with stdlib only —
bs4 is not available). wiki_url is carried for hydration.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

import chunking
import common as C
import wiki_html

# (page stem, display title, family|None, topic, source 'md'|'htm').
# C++ pages: title uses "C++" but we also fold "CPlusPlus" into the text so both
# phrasings retrieve. The 3 GLSL guides have clean markdown; the rest are HTML-only.
GUIDES = [
    ("Write_a_GLSL_TOP",          "Write a GLSL TOP",            "TOP",  "GLSL",          "md"),
    ("Write_a_GLSL_Material",     "Write a GLSL Material",       "MAT",  "GLSL",          "md"),
    ("Write_GLSL_POPs",           "Write GLSL POPs",             "POP",  "GLSL",          "md"),
    ("Write_a_CPlusPlus_CHOP",    "Write a C++ CHOP",            "CHOP", "C++ CPlusPlus", "htm"),
    ("Write_a_CPlusPlus_POP",     "Write a C++ POP",             "POP",  "C++ CPlusPlus", "htm"),
    ("Write_a_CPlusPlus_TOP",     "Write a C++ TOP",             "TOP",  "C++ CPlusPlus", "htm"),
    ("Write_a_CPlusPlus_Plugin",  "Write a C++ Plugin",          None,   "C++ CPlusPlus", "htm"),
    ("Write_a_CUDA_DLL",          "Write a CUDA DLL",            None,   "CUDA",          "htm"),
    ("Write_a_Shared_Memory_CHOP", "Write a Shared Memory CHOP", "CHOP", "Shared Memory", "htm"),
    ("Write_a_Shared_Memory_TOP",  "Write a Shared Memory TOP",  "TOP",  "Shared Memory", "htm"),
]

_OV_TITLES = 14          # section titles listed in the overview


def _squash(s: str) -> str:
    return " ".join((s or "").split())


# --------------------------------------------------------------------------- md
def _md_blocks(lines: list[str]) -> list[str]:
    """Paragraph blocks of a markdown section: split at blank lines, a fenced
    code block kept as one block (its own blank lines included)."""
    blocks: list[str] = []
    cur: list[str] = []
    fenced = False
    for ln in lines:
        if ln.lstrip().startswith("```"):
            fenced = not fenced
            cur.append(ln)
            continue
        if not ln.strip() and not fenced:
            if cur:
                blocks.append("\n".join(cur))
                cur = []
        else:
            cur.append(ln)
    if cur:
        blocks.append("\n".join(cur))
    return [b for b in blocks if b.strip()]


def _parse_md(text: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """(intro blocks, [(heading, blocks)]) from markdown. Intro = text before the
    first `##`/`###` after the title; sections split on `##`/`###` headings. A
    line inside a fenced code block is never a heading or the title (a Python
    comment `# ...` there is code)."""
    intro_lines: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    cur_h, cur_body = None, []
    fenced = False
    for ln in text.splitlines():
        if ln.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            if re.match(r"^#\s+\S", ln):           # top title line — skip (we set our own)
                continue
            m = re.match(r"^(#{2,3})\s+(.*)$", ln)
            if m:
                if cur_h is not None:
                    sections.append((cur_h, cur_body))
                cur_h, cur_body = m.group(2).strip(), []
                continue
        (intro_lines if cur_h is None else cur_body).append(ln)
    if cur_h is not None:
        sections.append((cur_h, cur_body))
    secs = [(h, _md_blocks(b)) for h, b in sections]
    return _md_blocks(intro_lines), [(h, b) for h, b in secs if b]


# ------------------------------------------------------------------------- html
def _html_blocks(blocks: list) -> list[str]:
    """wiki_html blocks as the text blocks the splitter takes; a heading below
    the section level reads `#### Title`, as it does in the markdown guides."""
    return [("#" * max(b.level, 4) + " " + b.text) if b.kind == "h" else wiki_html.block_text(b)
            for b in blocks]


def _parse_html(raw: str) -> tuple[list[str], list[tuple[str, list[str]]], bool]:
    """(intro blocks, [(heading, blocks)], the page has a table of contents)."""
    art = wiki_html.parse(raw)
    intro, secs = wiki_html.sections(art.blocks, levels=(2, 3))
    out = [(h, _html_blocks(b)) for h, b in secs]
    return _html_blocks(intro), [(h, b) for h, b in out if b], art.has_toc


# ------------------------------------------------------------------------ build
def _section_rows(sid: str, title: str, heading: str, blocks: list[str], wiki_url: str,
                  base_meta: dict, parent: str, count: Callable[[str], int]) -> list[dict]:
    """The chunks of one section. One chunk, exactly as before the split, when
    the model reads it whole; else parts `sid`, `sid:p2`, ... each carrying the
    guide and section heading and saying which part it is."""
    tail = f" (wiki: {wiki_url})"

    def row(rid: str, text: str, part: Optional[int] = None, parts: Optional[int] = None) -> dict:
        meta = dict(base_meta)
        meta["section"] = heading
        if part is not None:
            meta["part"], meta["parts"] = part, parts
        r = C.make_row(rid, text, "guide_section", C.STORE_GUIDE, meta, parent=parent)
        r["meta"]["type"] = "guide"               # howto type_any matches "guide"
        return r

    whole = f"GUIDE: {title} — {heading}. {_squash(' '.join(blocks))}{tail}"
    if count(whole) <= chunking.EMBED_TEXT_TOKENS:
        return [row(sid, whole)]
    # Room for the text once the longest heading line this section can get is taken out.
    budget = chunking.EMBED_TEXT_TOKENS - count(
        f"GUIDE: {title} — {heading} (part 99 of 99). {tail}")
    bodies = chunking.split_blocks(blocks, count, budget)
    n = len(bodies)
    rows = []
    for k, body in enumerate(bodies, start=1):
        text = f"GUIDE: {title} — {heading} (part {k} of {n}). {body}{tail}"
        if count(text) > chunking.EMBED_TEXT_TOKENS:
            raise RuntimeError(f"guide chunk {sid} part {k} is longer than the embedding "
                               f"model reads ({count(text)} > {chunking.EMBED_TEXT_TOKENS})")
        rows.append(row(sid if k == 1 else f"{sid}:p{k}", text, k, n))
    return rows


def build(idn: C.Identity, count: Optional[Callable[[str], int]] = None,
          missing: Optional[list] = None) -> list[dict]:
    """``count`` counts a text in the embedding model's tokens (default: the
    model's own tokenizer); tests pass their own. ``missing``: a list that gets
    the page stem of every guide whose source is not there. A trial build hands
    one over and carries those guides' chunks over from the KB it starts from
    (trial.py); a real build does not, and the line below is all it says."""
    count = count or chunking.token_counter()
    rows: list[dict] = []
    for stem, title, family, topic, src in GUIDES:
        if src == "md":
            path = C.WIKI_SUPPL / f"{stem}.md"
            if not path.exists():
                path = C.WIKI_DOCS / f"{stem}.htm"   # fall back to HTML if md missing
                src = "htm"
        else:
            path = C.WIKI_DOCS / f"{stem}.htm"
        if not path.exists():
            if missing is not None:
                missing.append(stem)
            print(f"[guides] MISSING source for {title} ({path.name}) — skipped")
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        if src == "md":
            intro, sections = _parse_md(raw)
            first = 0
        else:
            intro, sections, has_toc = _parse_html(raw)
            # The table of contents used to be indexed as section 0. It is no
            # longer a section; its number stays unused so the sections after it
            # keep the ids they had.
            first = 1 if has_toc else 0

        wiki_url = f"https://docs.derivative.ca/{stem}"
        base_meta = {
            "name": title,
            "guide_name": title,
            "topic": topic,
            "family": family,
            "wiki_url": wiki_url,
            "license_tier": "public",
        }
        gid = f"guide:{C.slug(stem)}:overview"
        sec_titles = [h for h, _ in sections]
        fam_word = f" {family}" if family else ""
        ov_head = f"GUIDE: {title} — TouchDesigner authoring guide ({topic}{fam_word}). "
        ov_tail = ((f" Covers: {'; '.join(sec_titles[:_OV_TITLES])}." if sec_titles else "")
                   + f" wiki: {wiki_url}")
        intro_text = _squash(" ".join(intro))
        ov = f"{ov_head}{intro_text}{ov_tail}"
        intro_rows: list[dict] = []
        if count(ov) > chunking.EMBED_TEXT_TOKENS:
            # The overview keeps the start of the introduction; all of it is
            # indexed as the guide's "Introduction" chunks.
            lead = chunking.split_blocks(
                intro, count, chunking.EMBED_TEXT_TOKENS - count(f"{ov_head}{ov_tail}"))
            ov = f"{ov_head}{lead[0] if lead else ''}{ov_tail}"
            intro_rows = _section_rows(f"guide:{C.slug(stem)}:intro", title, "Introduction",
                                       intro, wiki_url, base_meta, gid, count)
        ov_row = C.make_row(gid, ov, "guide_overview", C.STORE_GUIDE, dict(base_meta))
        ov_row["meta"]["type"] = "guide"          # howto type_any matches "guide"
        rows.append(ov_row)
        rows.extend(intro_rows)

        for i, (heading, blocks) in enumerate(sections, start=first):
            rows.extend(_section_rows(f"guide:{C.slug(stem)}:s{i}", title, heading, blocks,
                                      wiki_url, base_meta, gid, count))
    return rows


# inputs pinned in sources.lock.json
INPUTS = (
    [C.WIKI_SUPPL / f"{s}.md" for s, _, _, _, src in GUIDES if src == "md"]
    + [C.WIKI_DOCS / f"{s}.htm" for s, _, _, _, _ in GUIDES]
)
