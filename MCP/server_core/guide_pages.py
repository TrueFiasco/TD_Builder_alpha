"""Guide pages: the wiki pages the KB keeps, as get_operator_info returns them (ticket 56).

The `concepts` list of KB/operators.json holds about 700 wiki pages (Python
guides, palette components, concepts, dialogs) and KB/wiki_supplemental/ holds
the three GLSL authoring guides as clean markdown. This module indexes them by
name and pairs each with its stub from KB/guide_stubs.json (own words, written
for ticket 56: what the page covers, when to read it, the names it holds).

Pure data and lookups: the answers themselves (outline, one section, the whole
page in parts) are built by mcp_server.py, which owns the answer budget.

Names: a page answers to its own name, its file name and, for a palette page, the
bare component name. Palette pages stored under the generic name "COMP" take the
name of their file (Palette-lister.htm -> Palette:lister). A markdown guide
replaces a stored record of the same name. Works on today's KB and on a rebuilt
one whose records carry better names.

Stubs: keyed by the record's file, and each names the raw file it was written
about (``source``). A stub is used only for the page whose title it names: a copy
of the offline help numbers its ``index_NN.htm`` files afresh, and a file can come
to hold another page (``Palette-webSvg.htm`` holds the Palette:SVG page in the
build's copy). A rebuilt record found under its source file's name finds its stub
that way. A stub whose page text has changed since is still served as it is: the
answer never says so. scripts/check_guide_stubs.py lists those for a person to
rewrite. The KB build (kb_build/ingest_concepts.py) picks a page's stub with this
module's rules, so a search entry and the page's answer carry the same stub.

A stub file that is missing, not JSON or of another shape counts as missing (ticket
85): every page answers with its first words and one line on stderr names the file;
an entry of the wrong shape counts as no stub for its page alone. The KB build stops
on such a file instead.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from paths import KB_ROOT, KB_WIKI_SUPPL  # noqa: E402

GUIDE_PREFIX = "guide:"
STUBS_PATH: Path = KB_ROOT / "guide_stubs.json"
SUPPL_DIR: Optional[Path] = KB_WIKI_SUPPL
MD_GUIDES = (("Write_a_GLSL_TOP", "Write a GLSL TOP"),
             ("Write_GLSL_POPs", "Write GLSL POPs"),
             ("Write_a_GLSL_Material", "Write a GLSL Material"))
NO_TEXT = ("empty", "redirect")          # kinds that hold no text: never pointed to
MIN_TEXT = 20                            # fewer characters than this is no text to read ("Coming soon")
_EDIT = re.compile(r"\s*\[ edit \]\s*$")
_FALLBACK_STUB_CHARS = 300


@dataclass
class Page:
    key: str                                  # the record's file (the stub file's key)
    page: str                                 # the name the page answers to
    kind: str
    source: str                               # "operators.json" or "wiki_supplemental"
    sections: List[Tuple[str, str]]           # (title, text), in page order
    text_sha256: str
    names: List[str] = field(default_factory=list)   # other names it answers to
    title: str = ""                           # the page's own name, without a "(file)" suffix

    @property
    def chars(self) -> int:
        return sum(len(t) for _, t in self.sections)


def has_text(page: Page) -> bool:
    """Whether ``page`` has text to read: not empty, not a redirect, and MIN_TEXT
    characters or more. The one rule for it (review finding 36): the KB build ends a
    search entry in the call that reads a page only when it holds, and the server
    points a search hit at a page only when it holds."""
    if page.kind in NO_TEXT:
        return False
    return len(" ".join(" ".join(t for _, t in page.sections).split())) >= MIN_TEXT


def _norm(name: str) -> str:
    """Lookup key: case, spacing and punctuation ignored; C++ = CPlusPlus."""
    s = (name or "").casefold().replace("c++", "cplusplus")
    return re.sub(r"[^0-9a-z]", "", s)


def _bare(name: str) -> str:
    """A page name for matching a stub to its page: _norm, without 'Palette:'."""
    s = (name or "").strip()
    for prefix in ("palette:", "pallette:"):
        if s.casefold().startswith(prefix):
            s = s[len(prefix):]
    return _norm(s)


def _stem_title(file: str) -> str:
    s = Path(file).stem
    if s.lower().startswith("palette-"):
        return "Palette:" + s[len("palette-"):]
    if s.startswith("Category_"):
        return "Category:" + s[len("Category_"):].replace("_", " ")
    return s.replace("_", " ")


def _kind(name: str, file: str, text: str) -> str:
    t = text.strip()
    if not t:
        return "empty"
    if t.startswith("Redirect to:") and len(t) < 40:
        return "redirect"
    if name.startswith(("Palette:", "pallette:")) or file.lower().startswith(("palette-", "pallette")):
        return "palette component page"
    if name.startswith("Category:"):
        return "category index"
    if name.startswith(("Talk:", "MediaWiki:")):
        return "wiki talk or system page"
    return "guide or concept page"


def _record_sections(rec: dict) -> List[Tuple[str, str]]:
    secs = [(_EDIT.sub("", str(s.get("title") or "")).strip() or "Main Content",
             str(s.get("content") or ""))
            for s in (rec.get("sections") or []) if isinstance(s, dict)]
    if not secs and rec.get("full_content"):
        secs = [("Main Content", str(rec["full_content"]))]
    return secs


def _record_text(rec: dict) -> str:
    """The text a stub's hash is taken of: full_content, as the stub file was written."""
    if rec.get("full_content") is not None:
        return str(rec.get("full_content") or "")
    return "\n\n".join(t for _, t in _record_sections(rec))


def _md_sections(text: str) -> List[Tuple[str, str]]:
    """## and ### headings start sections; a ### title carries its ## parent."""
    secs: List[Tuple[str, List[str]]] = []
    parent = None
    intro: List[str] = []
    for line in text.splitlines(keepends=True):
        m = re.match(r"^(#{1,3})\s+(.*?)\s*$", line)
        if m and len(m.group(1)) == 1:
            continue                              # the document title
        if m:
            title = m.group(2)
            if len(m.group(1)) == 2:
                parent = title
            elif parent:
                title = f"{parent} > {title}"
            secs.append((title, []))
        elif secs:
            secs[-1][1].append(line)
        else:
            intro.append(line)
    out = [("Introduction", "".join(intro).strip())] if "".join(intro).strip() else []
    return out + [(t, "".join(b).strip()) for t, b in secs]


def stub_title(name: str, key: str) -> str:
    """The title a stub was written for: its ``page`` without the "(file)" suffix that
    tells a second copy of a page from the first (``OpenEXR (OpenEXR)``)."""
    suffix = f" ({Path(key).stem})"
    return name[: -len(suffix)] if name.endswith(suffix) else name


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stub_entries(doc) -> Tuple[Dict[str, dict], Optional[str]]:
    """(entries by key, what is wrong) for the stub file's content ``doc``.

    The shape is ``{"pages": {file: {"page": ..., "stub": text, ...}}}``. A file of
    another shape (a list, a text, a number, ``{"pages": 7}``) has no entries; an entry
    that is not an object, or whose stub is not a text, is left out, so its page answers
    with its first words. ``null``, ``{}``, ``[]`` and ``{"pages": []}`` hold no stubs
    and nothing in them is wrong."""
    if not doc:
        return {}, None
    if not isinstance(doc, dict):
        return {}, 'is not of the stub file\'s shape ({"pages": {file: entry}})'
    pages = doc.get("pages")
    if not pages:
        return {}, None
    if not isinstance(pages, dict):
        return {}, 'is not of the stub file\'s shape: its "pages" is not an object'
    good = {str(k): e for k, e in pages.items()
            if isinstance(e, dict) and isinstance(e.get("stub", ""), str)}
    bad = len(pages) - len(good)
    return good, (f"holds {bad} of {len(pages)} entries that are not stub entries"
                  if bad else None)


class GuidePages:
    """Every page, by name. ``records``: the concepts list; ``stubs``: the stub file's
    content (any shape: see stub_entries); ``suppl_dir``: where the markdown guides are
    (None: no markdown guides)."""

    def __init__(self, records, stubs=None, suppl_dir: Optional[Path] = None):
        self.stubs, self.stub_problem = stub_entries(stubs)
        self._by_source: Dict[str, List[str]] = {}       # raw file name -> stub keys
        self._by_page: Dict[str, List[str]] = {}         # page name -> stub keys
        for key, e in self.stubs.items():
            if e.get("source"):
                self._by_source.setdefault(Path(str(e["source"])).name.casefold(), []).append(key)
            self._by_page.setdefault(_bare(stub_title(str(e.get("page") or ""), key)), []).append(key)
        self.pages: List[Page] = []
        self._by: Dict[str, Page] = {}
        md_names = set()
        for stem, title in (MD_GUIDES if suppl_dir else ()):
            path = Path(suppl_dir) / f"{stem}.md"
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            self._add(Page(f"{stem}.md", title, "authoring guide (markdown)", "wiki_supplemental",
                           _md_sections(text), _sha(text), [stem.replace("_", " ")], title))
            md_names.add(_norm(title))

        recs = [r for r in (records or []) if isinstance(r, dict)]
        counts: Dict[str, int] = {}
        for r in recs:
            counts[r.get("name") or ""] = counts.get(r.get("name") or "", 0) + 1
        used = {_norm(p.page) for p in self.pages}
        palette_bare: Dict[str, List[Page]] = {}
        for r in recs:
            file = str(r.get("file") or r.get("name") or "")
            name = str(r.get("name") or "") or _stem_title(file)
            stem = _stem_title(file)
            page = name
            if name in ("COMP", "TouchDesigner Documentation"):
                # a palette page stored under the generic name (today's KB)
                page = stem
                m = re.match(r"The (\w+) COMP", str(r.get("full_content") or ""))
                if file.startswith("index_") and m:
                    page = f"Palette:{m.group(1)}"
                if file == "index.htm":
                    page = "TouchDesigner Documentation"
            if _norm(page) in md_names:
                continue                          # the markdown guide holds the whole guide
            title = page
            if _norm(page) in used:
                page = f"{page} ({Path(file).stem})"
            used.add(_norm(page))
            text = _record_text(r)
            secs = _record_sections(r)
            kind = _kind(page, file, text)
            names = [n for n in {stem, name} if n and _norm(n) != _norm(page)
                     and n not in ("COMP", "TouchDesigner Documentation") and counts.get(n, 0) <= 1]
            p = Page(file, page, kind, "operators.json", secs, _sha(text), names, title)
            self._add(p)
            if kind == "palette component page" and page.startswith("Palette:"):
                palette_bare.setdefault(_norm(page[len("Palette:"):]), []).append(p)
        for key, ps in palette_bare.items():            # 'lister' -> Palette:lister, if unique
            if len(ps) == 1 and key not in self._by:
                self._by[key] = ps[0]

    def _add(self, p: Page) -> None:
        self.pages.append(p)
        for n in [p.page, *p.names, Path(p.key).stem]:
            k = _norm(n)
            held = self._by.get(k)
            # first come keeps a name, but a page with text wins it from a redirect
            if held is None or (held.kind in NO_TEXT and p.kind not in NO_TEXT
                                and _norm(held.page) != k):
                self._by[k] = p

    @classmethod
    def load(cls, records) -> "GuidePages":
        """The pages of ``records`` with the stubs of the stub file. A stub file that is
        missing, not JSON (nested too deep included) or of another shape counts as
        missing: operators answer as ever, every page answers with its first words, and
        one line on stderr names the file. An entry of the wrong shape counts as no stub
        for its page alone."""
        path = Path(STUBS_PATH)
        why = None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            doc, why = None, "is missing"
        except (OSError, ValueError):
            doc, why = None, "cannot be read as JSON"
        except RecursionError:           # nested too deep for Python's JSON reader
            doc, why = None, "cannot be read as JSON (nested too deep)"
        pages = cls(records, doc, SUPPL_DIR)
        if pages.stubs and pages.stub_problem:
            print(f"[WARN] guide stubs: {path} {pages.stub_problem}; their pages answer "
                  "with their first words", file=sys.stderr)
        elif not pages.stubs:
            why = why or pages.stub_problem or "holds no stubs"
            print(f"[WARN] guide stubs: {path} {why}; going on without stubs: every page "
                  "answers with its first words", file=sys.stderr)
        return pages

    def lookup_names(self) -> List[str]:
        """Every name a page answers to, as the index keys it (lower case, letters and
        digits only)."""
        return sorted(self._by)

    # --- lookups ---------------------------------------------------------------
    @staticmethod
    def strip_prefix(name: str) -> Tuple[str, bool]:
        """('Extensions', True) for 'guide:Extensions'; (name, False) without the prefix."""
        s = (name or "").strip()
        if s[:len(GUIDE_PREFIX)].casefold() == GUIDE_PREFIX:
            return s[len(GUIDE_PREFIX):].strip(), True
        return s, False

    def resolve(self, name: str) -> Optional[Page]:
        return self._by.get(_norm(name)) if _norm(name) else None

    def entry_page(self, term: str) -> Optional[Page]:
        """The page a search entry of ``term`` reads, or None: the page the term names,
        if it has text to read (has_text). The server reads a hit that carries no call
        by it, and the KB build gives an entry its call by it (kb_build/ingest_concepts.py,
        GuideIndex.page), so an entry the build leaves without a call is one the server
        leaves as it is (review finding 36)."""
        p = self.resolve(term)
        return p if p is not None and has_text(p) else None

    def clash(self, name: str) -> Optional[Page]:
        """The page an operator lookup of ``name`` hides, if it holds text."""
        p = self.resolve(name)
        return p if p is not None and p.kind not in NO_TEXT else None

    def suggest(self, name: str, n: int = 3) -> List[str]:
        names = {p.page.casefold(): p.page for p in self.pages if p.kind not in NO_TEXT}
        return [names[m] for m in difflib.get_close_matches(
            (name or "").casefold(), list(names), n=n, cutoff=0.75)]

    def match(self, page: Page) -> Tuple[Optional[str], dict]:
        """(stub key, entry) for ``page``, or (None, {}).

        Only a stub written for this page's title: the one under the page's own file,
        else one whose source file the page's record is named after, else the one stub
        that names this page. A file that holds another page than its stub was written
        about (a renumbered ``index_NN.htm``, a file that now holds another page) never
        gets that stub. The KB build follows the same rule."""
        want = _bare(page.title or page.page)
        same = lambda k: _bare(stub_title(str(self.stubs[k].get("page") or ""), k)) == want
        if page.key in self.stubs and same(page.key):
            return page.key, self.stubs[page.key]
        for k in self._by_source.get(Path(page.key).name.casefold(), []):
            if same(k):
                return k, self.stubs[k]
        named = self._by_page.get(want, [])
        if len(named) == 1:
            return named[0], self.stubs[named[0]]
        return None, {}

    def entry(self, page: Page) -> dict:
        return self.match(page)[1]

    def stub(self, page: Page) -> Tuple[str, Optional[str]]:
        """The page's stub, or its first words with a note when it has none. A stub
        written from older text is served as it is (the check script lists those)."""
        e = self.entry(page)
        if e.get("stub"):
            return e["stub"], None
        first = " ".join(" ".join(t for _, t in page.sections).split())
        cut = first[:_FALLBACK_STUB_CHARS]
        if len(first) > _FALLBACK_STUB_CHARS:
            cut = cut.rsplit(" ", 1)[0] + " ..."
        return cut, "no stub written for this page yet: these are its first words"

    def section_number(self, page: Page, title: str) -> Optional[int]:
        want = _norm(title)
        for i, (t, _) in enumerate(page.sections, 1):
            if _norm(t) == want or _norm(t.split(" > ")[-1]) == want:
                return i
        return None


def call(page: Page, **args) -> str:
    """The exact get_operator_info call for this page (Python-literal arguments)."""
    extra = "".join(f", {k}={v}" for k, v in args.items())
    return f"get_operator_info(operator_name={GUIDE_PREFIX + page.page!r}{extra})"


def read_suffix(page: Page) -> str:
    """How a search entry built for this page ends (kb_build/ingest_concepts.py): the call."""
    return f" [read: {call(page)}]"


# --- hybrid_search hits ------------------------------------------------------------
_HYDRATE = " [hydrate: operators.json#concepts]"           # today's KB: a pointer no tool follows
_READ = re.compile(r"\s*\[read: (get_operator_info\(.*\))\]\s*$")  # a rebuilt KB: the call


def rewrite_hit(hit: dict, pages: GuidePages) -> None:
    """A search hit on a page: the page's stub and the call that reads it, in place of
    the old one-line definition and the pointer no tool followed. In place.

    A hit of a rebuilt KB already holds its stub and ends in the call: its text is
    left as the build wrote it and the call becomes the ``read`` field, so a hit has
    one shape on both KBs. A hit that has its ``read`` field is left alone. A concept
    hit without a call is read by its term with entry_page, the rule the build gives
    an entry its call by: on today's KB that is every concept hit, on a rebuilt one
    only those the build left without a call, which it then leaves as they are."""
    if "read" in hit:
        return
    meta = hit.get("metadata") if isinstance(hit.get("metadata"), dict) else {}
    content = hit.get("content") if isinstance(hit.get("content"), str) else None
    kind = meta.get("type")
    m = _READ.search(content) if content is not None else None
    if kind == "concept" and m:
        hit["content"] = content[:m.start()]
        hit["read"] = m.group(1)
    elif kind == "concept":
        term = str(meta.get("term") or "")
        page = pages.entry_page(term)
        if content is not None:
            body = content.replace(_HYDRATE, "").rstrip()
            prefix = f"CONCEPT: {term} — "
            if page is not None and body.startswith(prefix):
                rest = body[len(prefix):]
                cuts = [i for i in (rest.find(" Related operators: "), rest.find(" NOTE: ")) if i >= 0]
                tail = rest[min(cuts):] if cuts else ""
                stub, _ = pages.stub(page)
                body = prefix + stub + tail
            hit["content"] = body
        if page is not None:
            hit["read"] = call(page)
    elif kind == "guide":
        page = pages.resolve(str(meta.get("guide_name") or meta.get("name") or ""))
        if page is not None:
            n = pages.section_number(page, str(meta.get("section") or ""))
            hit["read"] = call(page, section=n) if n else call(page)
    elif meta.get("hydrate"):
        page = pages.entry_page(str(meta.get("hydrate")))
        if page is not None:
            hit["read"] = call(page)
