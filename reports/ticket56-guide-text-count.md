# Ticket 56: guide text in the KB — the count, and the decision it needs

23 December 2026. Code at `main` `0ee8f497`. KB `kb-v0.2.2` (TouchDesigner 2025.33070), read from the main tree's `KB/`. The ignored KB files were copied one by one into this worktree; there are no links. Nothing in the KB was changed or rebuilt. TouchDesigner was not running, and no model was called.

**How the answers were found.** The tool answers in §2 come from running the offline server in-process (`tests/measure/_server.py` → `call_tool`) against that copy. The counts come from reading `KB/operators.json`, `KB/docked_contents.json`, `KB/docked_dats.json` and the vector store (read only). The wiki comparison used the local wiki HTML the KB was built from (`New KB build/Resources/Learn/OfflineHelp/https.docs.derivative.ca/`). The scripts are kept outside git in the shared notes folder, under `ticket56-scripts/`. This report quotes no wiki text.

## The counts in one table

| Question | Answer |
|---|---|
| Guide or concept records in `KB/operators.json` | **711** (`concepts` list; every one has type `concept`). 553 distinct names. The `operators` list holds operators only (669). |
| Pages with text | 691: 708 have text, and 17 of those are redirects of 12 characters. 3 are empty. |
| Stored text | 2,188,549 characters in all. Median 1,436, mean 3,078, 90th percentile 7,066, largest 52,252. |
| Pages longer than one answer (24 KB) | 8 |
| Read by the server | **No.** Nothing under `MCP/` loads the `concepts` list (nor `classes`). The server reads only `operators` from `operators.json`. |
| What search returns for a page | A one-line stub of 140–309 characters (median 224), written by a model from the page's first 1,500 characters. The stubs exist for 395 of the 553 names; **158 names have no search entry at all.** |
| Stub: build choice or accident | **Both.** The one-liner was chosen on purpose, as a short search entry meant to point back to the full page. The step that returns the full page was never built. (§3) |
| What the stored text lost | Against the wiki HTML it keeps **56 %** of the article text (median page 70 %). List items: 164 of 7,002 kept. Code blocks: 31 of 844 kept. Table cells: at most 692 of 3,119 kept. Section headings survive; what sits under them in lists, tables or code does not. (§4) |
| The ten authoring guides (`Write a GLSL TOP` …) | These are a different path: they are indexed section by section, but each section is cut at 1,200 characters. 35 of 123 sections are cut, so 60,492 of 151,844 characters never reach the index. No tool returns the rest. (§3) |
| `KB/docked_contents.json` | 72 default texts for docked DATs (callback stubs and the like), 71,965 characters. Nothing under `MCP/` reads it. **But 71 of the 72 texts are identical to the `stub` texts in the tracked `KB/docked_dats.json`, which `get_operator_info(..., compact=false)` already returns.** (§5) |
| Tickets 42–47: topics with no answer today | 63. Stored page text would answer **8 in full and 18 in part**, almost all of them in tickets 46 (extensions) and 47 (Lister). For 42, 44 and 45 it adds close to nothing. (§6) |

## 1. Which records are guide pages

All 711 records of `operators.json` → `concepts` are wiki pages that are not operators. Each record has `name`, `sections` (a list of `{title, content}`), `full_content` (exactly the section texts joined; **the section titles are not in it**), `related_operators`, `related_concepts` (empty in every record), `file` and `file_path`. I sorted them by kind using the page name and the source file name:

| Kind | Records | Characters | Median | Largest |
|---|---:|---:|---:|---:|
| Guide or concept page | 441 | 1,560,709 | 1,633 | 52,252 |
| Palette component page | 187 | 434,026 | 1,150 | 32,508 |
| Category index | 28 | 9,496 | 61 | 7,847 |
| Redirect, no text | 17 | 204 | 12 | 12 |
| Family index page (`CHOP.htm`, `TOP.htm` …) | 14 | 41,755 | 2,647 | 10,353 |
| Python module or extension page (`TDAbleton`, `td Module` …) | 12 | 74,365 | 4,530 | 15,666 |
| Examples page (`Lister Custom COMP Examples` …) | 5 | 41,076 | 5,714 | 14,237 |
| Empty | 3 | 0 | 0 | 0 |
| Wiki talk or system page | 2 | 6,726 | 3,363 | 5,658 |
| Release notes | 2 | 20,192 | 10,096 | 18,638 |

**Size distribution** (stored characters per record):

| 0 | 1–500 | 501–2,000 | 2,001–5,000 | 5,001–10,000 | 10,001–20,000 | 20,001–24,000 | over 24,000 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 140 | 287 | 166 | 72 | 32 | 3 | 8 |

**The ten longest pages** (duplicate names counted once):

| # | Page | Characters | Sections | Has a search stub |
|---:|---|---:|---:|---|
| 1 | Tscript Expressions | 52,252 | 304 | no |
| 2 | First Things to Know about TouchDesigner | 43,874 | 1 | yes |
| 3 | TouchDesigner Glossary | 41,186 | 1 | no |
| 4 | Tscript Commands | 40,798 | 188 | no |
| 5 | TouchMixer (Mixxa2015) | 36,364 | 28 | no |
| 6 | Getting started | 35,494 | 1 | yes |
| 7 | pallette:depthProjection Ext | 32,508 | 6 | no |
| 8 | Write a GLSL Material | 28,544 | 21 | yes |
| 9 | TDBitwig User Guide | 20,995 | 12 | yes |
| 10 | Introduction to Python Tutorial | 20,402 | 11 | yes |

The pages the tickets name: Extensions 16,435 characters; Palette:lister 13,821; Lister Custom COMP Examples 9,918; Palette:treeLister 6,984; TDFunctions 6,358; Points, Vertices and Primitives in POPs 5,304; MAT Common Page 5,525; TDStoreTools 3,303; Instance 1,842; Storage 1,509; Dependency 1,120.

**Faults in the records** (any lookup by name has to work around them):

- **131 records are all named `COMP`.** They are palette component pages (`Palette-bitwigNote.htm`, `Palette-moviePlayer.htm` and so on) whose name was taken from the wrong heading. Only the file name tells them apart.
- `TouchDesigner Documentation` names 14 different pages: the family index pages and the main page.
- 14 names occur more than once (158 extra records). Only 3 of those name groups repeat the same text (Color Space, Python Classes and Modules, TouchEngine For Unreal Engine Plugin); the others are different pages under one name, such as the three `Perfect Playback` records.
- 1,664 section titles end in ` [ edit ]`.
- Hover tooltips of the wiki were copied into the text. One glossary sentence alone appears 189 times in 136 pages.

## 2. What each offline tool returns for a guide page today

Calls were made in-process for 15 pages (Extensions, Storage, Dependency, TDStoreTools, TDFunctions, Palette:lister, Palette:treeLister, Lister Custom COMP Examples, Instance, Particle, Points, Vertices and Primitives in POPs, MAT Common Page, Write a GLSL Material, Tscript Expressions, Custom Parameters). I also read the code. The two agree.

| Tool | What it returns for a guide page name | Why (code) |
|---|---|---|
| `get_operator_info` (`compact` true or false) | `{"found": false, … "suggestions": […]}`, 311–375 bytes. The suggestions are empty or name look-alike operators: `TDFunctions` → Function TOP and Function CHOP; `Custom Parameters` → Parameter DAT; `MAT Common Page` → Math Combine POP. | `UnifiedGraphQuery` indexes only `operators` (`MCP/server_core/unified_graph_query.py:180`). |
| `get_parameter_detail` | "Operator '…' not found", sometimes with operator look-alikes (Extensions → Texture SOP, Extrude SOP, Extend CHOP). 80–150 bytes. | The same operator index. |
| `query_graph` (`params`, `related`) | An unknown-operator answer with suggestions, 266–397 bytes. | The same. |
| `find_operator_examples` | An unknown-operator answer, `examples: []`, 249–380 bytes. | The examples graph has no pages. |
| `hybrid_search` (the page name as the query) | At best the page's stub: `CONCEPT: <name> — <one sentence> [hydrate: operators.json#concepts]`. That pointer names no tool, and nothing follows it. The page's own stub came first for Storage, TDStoreTools, TDFunctions, Instance, Particle and Custom Parameters, and second for Palette:treeLister. **`Extensions` returned no concept at all** in the top 5 or the top 8; extension class members won. Six of the 15 pages have no stub, so search cannot reach them by any query. | `kb_build/ingest_concepts.py` (§3). |

**Names shared with operators.** 82 page names are answered by `get_operator_info` as an operator (212 records, counting the 131 `COMP` records). Examples: `Particle` → Particle SOP, `Spline` (a 15,363-character page) → Spline SOP, `MIDI`, `Primitive`, `Attribute`, `Timeline`, `WebRTC`. A lookup that only falls through to pages when no operator matches can never reach these 82 pages.

## 3. Build choice or accident

**The concept stub was chosen on purpose.** `kb_build/ingest_concepts.py:28-40` writes one chunk per term of `New KB build/Resources/haiku_output/concept_semantic_descriptions.yaml` (543 terms, written once by `META_AGENTIC_TOOL/batch_concept_semantics.py` in the first commit, `77de8214`). That script asked Claude 3.5 Haiku for "embedding-friendly summaries from long concept pages" and gave it only the first 1,500 characters of each page. The page text in `operators.json` never enters the index. 148 of the 543 terms are not page names at all (vocabulary such as `.tog` or `10-Bit Color Displays`). 158 page names have no term. (Corrected on 2026-12-23: first counted as 149 and 159 with another name comparison; these are the KB build's own, `kb_build/common.py` `_norm`. On the names ticket 73's re-read gives, 124 terms are not a page and 270 page names have no term.)

**Returning the page was planned and never built.** Every concept chunk ends in `[hydrate: operators.json#concepts]`. `KB/README.md` and `docs/KB_CONTENTS.md:37` say the condensed chunks "hydrate from `operators.json` at query time", and `kb_build/build_kb.py:431` writes the same into the manifest. The server fills in a hit's text only for operator hits (`_hydrate_hit_params`, `MCP/server_core/mcp_server.py:3213-3224`), and that fills in parameters. No code reads `#concepts`. So the shortening itself was deliberate; the missing way back to the full text is the accident.

**The ten authoring guides are cut by the build.** `kb_build/ingest_guides.py` indexes the three GLSL guides from `KB/wiki_supplemental/*.md` and seven C++, CUDA and Shared Memory guides from the wiki HTML, one chunk per section. It cuts the text at `_SEC_CAP = 1200` characters per section and `_OV_INTRO_CAP = 700` for the overview, so 35 of 123 sections are cut:

| Guide | Characters | Sections | Cut | Never indexed |
|---|---:|---:|---:|---:|
| Write a GLSL Material (md) | 63,060 | 38 | 15 | 32,455 |
| Write GLSL POPs (md) | 29,414 | 16 | 6 | 16,290 |
| Write a GLSL TOP (md) | 26,131 | 28 | 6 | 6,950 |
| The seven other guides (HTML) | 33,239 | 41 | 8 | 4,797 |
| **All ten** | **151,844** | **123** | **35** | **60,492** |

This is why ticket 42's search missed `TDInstanceCustomAttrib`: it sits 2,643 characters into the 5,224-character "Instancing" section of the GLSL Material guide, past the cut. The GLSL expert's instructions (`Agents/experts/td_glsl_expert/build.md:31-44`) send it to read these `.md` files from disk. A client with no file access (Claude Desktop, ChatGPT) gets only the cut chunks.

## 4. What the stored text has lost against the wiki

Ticket 47 was right, and the loss is wider than tables. The page text was parsed before this repository existed (`parser_version` `1.0.0-unlimited`, 2025-12-05; that parser is not in the repo). That parser kept paragraphs and headings and dropped lists, tables and code blocks. I compared each stored page with the HTML it came from (`file_path`), matching on letters and digits only. A list item counts as kept if any six-word run of it appears in the stored text.

**Sample pages:**

| Page | Wiki article (chars) | Stored (chars) | List items kept | Code blocks kept | Tables kept (cells) | What that removes |
|---|---:|---:|---:|---:|---:|---|
| Extensions | 23,017 | 16,435 | 0 of 19 | 0 of 13 (10 of 92 code lines) | none on the page | The working object-expression forms, the class template, the `onInitTD` / `extensionsReady` fixes (these survive only as section titles, which `full_content` does not carry) |
| TDStoreTools | 6,252 | 3,303 | 0 of 24 | none on the page | 2 of 8 cells | The member list of the dependable collections |
| Palette:lister | 29,245 | 13,821 | 0 of 118 | 0 of 1 | 1 of 46 cells | The colDefine rows, the callback list and its arguments, the menu choices. The parameter descriptions (written as paragraphs) survive. |
| Lister Custom COMP Examples | 10,997 | 9,918 | none on the page | 0 of 4 | none on the page | Every example's code |
| Points, Vertices and Primitives in POPs | 5,920 | 5,304 | 0 of 7 | none on the page | none on the page | A short list. The prose survives. |
| *also:* Palette:treeLister | 13,113 | 6,984 | 0 of 39 | none | 4 of 14 cells | The input-mode details, the method list |
| *also:* Custom Parameters | 16,094 | 10,546 | 0 of 5 | 0 of 19 (5 of 117 lines) | none | Every code sample |
| *also:* Instance, Storage, Dependency | 1,834 / 1,535 / 1,157 | 1,842 / 1,509 / 1,120 | none on the pages | none | none | Almost nothing: these short pages are all prose |

**All 690 pages that have their HTML in the corpus** (21 do not): the stored text holds 2,161,117 of 3,863,469 article characters (**56 %**; median page 70 %). 383 pages have list items, and 164 of their 7,002 items survive. 77 pages have code blocks, and 31 of their 844 blocks survive. 177 pages have tables; at most 692 of their 3,119 cells survive, and short cells match by chance, so the true number is lower.

What follows: pages written as prose (Instance, Storage, Dependency, the Points/Vertices page, Transparency) come through almost whole. Pages whose facts sit in lists, tables or code (Lister, treeLister, Extensions' solutions, every code sample) come through as their introductions, with gaps where the details were. The stored text can also mislead. The Lister page calls `Sortcols` "a space delimited list of columns", and ticket 47 found live that it takes column numbers. The Extensions page says a component has four extensions, and ticket 46 found five work. A clean copy of these pages means parsing the corpus HTML again at the next KB build; the server cannot do that, because the HTML does not ship.

## 5. `KB/docked_contents.json`

- **What it holds:** a dict of 72 entries keyed by the MD5 of the text. Each entry has `kind`, `optype`, `first_op` (the first operator that uses the template) and `content`, which is the full default text of a docked DAT. 71,965 characters in all; median 564, largest 4,829. Most are callback stubs, among them the List COMP's (4,062 characters, every `onInit…` signature) and the Timer CHOP's.
- **Who reads it:** only the KB build. `kb_build/build_kb.py:378-382` copies `docked_dats/docked_dat_defaults.json` from the corpus to it; `kb_build/common.py:575` describes it; `scripts/vector_db_release.json:18` lists it as a release file. **Nothing under `MCP/` reads it (grep: confirmed).** In `operators.json`, 75 operator records carry `docked_dats` entries that point at these texts by `default_md5` (91 references, 73 distinct hashes, 72 found in the file).
- **Correction to ticket 47 (§0.2):** the same texts do reach the agent another way. The tracked `KB/docked_dats.json` holds `stub` texts, and **71 of the 72 `docked_contents.json` texts are byte-identical to one of them**. The only text that exists nowhere else is the DMX Out POP's dmxmap DAT (112 characters). `get_operator_info(operator_name='List COMP', compact=false)` returns `docked_dats[0].stub` with all 4,062 characters (code path `MCP/server_core/unified_graph_query.py:728-732`). The catch is size: that answer is **72,996 bytes**, three times the 24 KB answer budget, and `get_operator_info` has no paging. The short form (`compact=true`, 4,391 bytes) leaves `docked_dats` out. Ticket 45's T14 was answered this way.

## 6. Tickets 42–47: how much the stored text already answers

"Unanswered today" is the ticket's own count of topics no lookup answers. I then checked the stored pages that bear on each topic (keyword search, then reading the passages). My counts for 46 and 47 go topic by topic; for 42, 43 and 44 I checked every unanswered topic and named the partly answered topics the stored text improves.

| Ticket | Topics | Answered today (full / part / none) | Stored pages that bear on it | Of the unanswered: stored text answers in full / in part / not | Notes |
|---|---:|---|---|---|---|
| 42 Geometry instancing | 20 | 5 / 9 / 6 | Instance (1,842); Write a GLSL Material (28,544) | 0 / 0 / 6 | Adds a little to T3 (it names four source families, not POPs). T12 would be answered by the `.md` guide served whole; the cut stops search from finding it (§3). |
| 43 POPs and particles | 30 | 7 / 17 / 6 | Points, Vertices and Primitives in POPs (5,304); Dimension; Primitive; Particle (SOP-era); Mapping POP Attributes to Parameters | 1 / 0 / 5 | **T5** (points render only with point primitives) is answered. T1 and T4 gain a little. `Write GLSL POPs.md` served whole would add to T16 and T17. |
| 44 Materials | 31 | 9 (+2) / 17 / 3 | MAT Common Page (5,525); Transparency (19,065); Shader; Color Space; Color Space Workflows; Rendering | 0 / 0 / 3 | T31 (black renders) survives only as a heading; its list was dropped. Improves partly answered T16 (depth test, depth function, draw order for transparency: close to full), T14 (working colour space) and T27 (what GLSL declares for you). |
| 45 Timer CHOP | 30 | 11 / 10 / 9 | No Timer page. Initialize Start (1,770) and Palette:initializeStart (5,334) are general. | 0 / 0 / 9 | The Timer CHOP's own wiki text is its operator summary, which `get_operator_info` already returns. |
| 46 Python extensions | 30 | 6 / 7 / 16 (+1 wrong) | Extensions (16,435); TDStoreTools (3,303); TDFunctions (6,358); Storage; Dependency | **5 / 2 / 9** | Ticket 46 counted 9 of the 16 as "in the stored text". Re-checked: in full T2 (its "four" is out of date), T9, T16, T17, T30; in part T6 (the class template was code) and T22 (only `onDestroyTD` is in prose); not T3 (code) or T23 (section title only). |
| 47 Lister, TreeLister | 28 | 0 / 5 / 23 | Palette:lister (13,821); Palette:treeLister (6,984); Lister Custom COMP Examples (9,918) | **2 / 16 / 5** | In full: T6 (input table), T24 (who `ownerComp` is). In part: T4, T5, T7, T9–T14, T16, T18–T20, T22, T23, T25. Not: T3, T8 (colDefine table), T15 (callback list), T27, T28. T12 and T13 mislead (columns, not column numbers). |
| **All six** | **169** | | | **8 / 18 / 37 of 63** | |

**What this means for the writing halves:**

- In 42–45 the operator text (summary, parameters) is already served, and the facts the tickets still need are behaviour that was checked live. The stored pages do not hold those facts, so these tickets should be written as planned.
- In 46 and 47, a lookup that returns pages would remove about 7 and 18 topics from the writing list, in full or in part. The facts that sat in lists, tables and code (colDefine rows, the callback list, object expressions, the class template) still have to be written by hand, or recovered by a KB rebuild that keeps lists, tables and code.

## 7. Design A (recommended): `get_operator_info` returns the page

The tool count stays 18, and so does the agent-eval `tool_inventory_hash`, because it hashes tool names only (`eval/agent_eval/identity.py:183`).

### What the call looks like

```text
get_operator_info(operator_name="Extensions")              → the Extensions page, one answer (17.6 KB)
get_operator_info(operator_name="guide:Particle")          → the Particle page (bare "Particle" stays Particle SOP)
get_operator_info(operator_name="Write a GLSL Material")   → the clean .md guide, part 1 of 3
get_operator_info(operator_name="Write a GLSL Material", part=2)
```

The rules: an operator name still answers as an operator, exactly as today. A name that is not an operator answers as the page of that name, before the "not found" answer. `guide:<name>` always means the page; it is needed only for the 82 names an operator also answers. An operator answer whose name is also a page gets one pointer field, `"guide_page": "get_operator_info('guide:Particle')"`. The not-found answer gets `guide_suggestions`, close page names, so the 158 pages without a search entry can still be reached by name.

### The answer

```json
{
  "page": "Extensions",
  "kind": "guide",
  "source": "operators.json concepts: wiki text; lists, tables and code samples were not kept",
  "chars": 16435,
  "sections": [{"title": "Extension Parameters", "text": "…"}, "…"],
  "_note": "A guide page, not an operator. …"
}
```

Section titles lose ` [ edit ]`. For `Write a GLSL TOP`, `Write a GLSL Material` and `Write GLSL POPs` the source is `KB/wiki_supplemental/*.md` (tracked, clean, code kept), not the lossy record. When a page is over the budget, the answer comes in parts through the existing `_paged_answer(..., list_key="sections")` (`mcp_server.py:391`). Each part holds whole sections. Part 1's `_part.index` lists the section titles in every part, so an agent can go straight to the part it needs, and `_part.next` gives the exact next call. A section bigger than one part is first split with the existing `_split_text` (`mcp_server.py:286`) into `"<title> (2 of 3)"` entries.

### What it costs in answer size

- Each page answer is the page's text plus about 300 bytes: median 1.6 KB, 90th percentile 7.4 KB.
- **700 of the 708 pages with text fit one answer under the 23 KB part limit.** 8 pages need 2 to 4 parts (Tscript Expressions 4; Tscript Commands and First Things to Know 3; five more 2 each). 3 pages have one section longer than a part and need the split.
- The three `.md` guides are 28, 31 and 66 KB: 2, 2 and 3 parts.
- The pages the tickets name are single answers: Extensions 17.6 KB, Palette:lister 14.6 KB, Lister Custom COMP Examples 10.3 KB, Palette:treeLister 7.6 KB, TDFunctions 6.8 KB, TDStoreTools 3.8 KB, Storage 1.8 KB.
- The tool list (22,067 bytes today, part of every prompt) grows by about 350 bytes: one sentence and a `part` property on `get_operator_info`.

### What has to change

In `MCP/server_core/mcp_server.py`:

1. **`list_tools`, `get_operator_info` entry (lines 1989–2017).** Add one sentence to the description, along the lines of "A guide or concept page name ('Extensions', 'Palette:lister'; 'guide:<name>' when an operator has the same name) returns that page's text, in parts over the ~24 KB answer budget." Add `part` (integer, minimum 1, default 1), copied from `query_graph`'s.
2. **New helpers next to `_paged_answer`.** `_guide_pages()` builds the page index once, lazily. It keys each record by name, folded to lower case, and by file stem (`Palette-lister` → `Palette:lister`); the 131 `COMP` records are keyed by file stem only. It drops redirects and empty records, keeps the first of identical duplicates, and puts the three `.md` guides (`paths.KB_WIKI_SUPPL`) ahead of their records. `_guide_answer(name, arguments)` builds the shape above and pages it.
3. **`get_operator_info` handler (lines 3346–3459).** Read a `guide:` prefix first. Before the not-found answer (line 3361), try the page index. Add `guide_suggestions` to the not-found answer, and `guide_page` to both operator branches when the name is also a page.
4. **`hybrid_search` handler (lines 3194–3237), inside the existing hit loop.** Replace `[hydrate: operators.json#concepts]` with `[page: get_operator_info('<term>')]` when the term is a page, and drop it when it is not (148 terms). Add the same call to `guide` hits, which carry `meta.guide_name`. This adds about 20 bytes per concept hit.

Outside `mcp_server.py`:

5. **`MCP/server_core/unified_graph_query.py:176-207`.** It already parses `operators.json`; keep its `concepts` list there (`self.guide_records`), so the server does not parse the 37 MB file a second time.
6. **Tests.**
   - Unit tests on a small fixture (no KB): falls through only when no operator matches; the `guide:` prefix; the `guide_page` pointer; part 1's index, the last part, a part out of range; the split of an oversized section; every part under `ANSWER_MAX_BYTES`.
   - One `requires_kb` test: every page of the real KB comes back in every part under the budget; `Extensions` returns text; `Particle` stays Particle SOP and points to its page.
7. **Guidance and documentation.** One skill line in `Agents/td-builder-howto/SKILL.md`: "a guide page: `get_operator_info('<page>')`". The skill is near its 42,000-character lint budget, so a matching cut is needed. Update the README and `MCP/README.md` wording on `get_operator_info`. The always-on text is unchanged.

Risks to check while building:

- The agent-eval replay scorers match answer text with regular expressions (the s19–s21 lesson). Check that none matches the concept pointer or a not-found answer for a page name.
- Open pull request 134 edits the `td_build_project` entry in the same `list_tools`. The edits do not overlap, but rebase after it merges.

## 8. Design B (for comparison): a new `get_guide` tool

```text
get_guide(name="Extensions")            → the same answer as above
get_guide(name="Particle")              → the page; no prefix, no clash with operators
get_guide(name="Write a GLSL Material", part=2)
```

- **Same answer, helpers, paging, `.md` source and search pointer** (it points to `get_guide('<term>')`). No `guide:` prefix and no `guide_page` field are needed, because pages and operators no longer share one name space. That makes it the clearer of the two for the model.
- **Costs that A avoids:**
  - A 19th tool: about 650 bytes more in the tool list of every prompt (+3 %).
  - `tool_inventory_hash` changes, so every agent-eval baseline's identity changes and has to be re-blessed.
  - The fixed count of 18 is pinned in 4 tests (`tests/acceptance/test_acceptance.py:77`, `tests/measure/test_smoke.py:32`, `tests/unit/test_output_budgets.py:453`, `tests/unit/test_td_stall_probe.py:68`) and stated in `README.md:55`, `MCP/README.md:58`, `tests/README.md:12`, `docs/CI.md:279` and two comments in `mcp_server.py` (lines 91 and 2644).
- **Changes in `mcp_server.py`:** one new `Tool(...)` in `list_tools`, one new `elif name == "get_guide"` branch in `_dispatch_tool`, the same helpers, the same `hybrid_search` pointer change. `get_operator_info` is untouched.

| | A: `get_operator_info` | B: `get_guide` |
|---|---|---|
| Tool count | 18 | 19 |
| Tool list growth | ~350 bytes | ~650 bytes |
| Agent-eval identity | unchanged | changes (re-bless) |
| Name clashes | `guide:` prefix for 82 names | none |
| How a model finds it | from search hits, the not-found answer and the operator answer | from search hits and the tool list |
| Tests and docs to touch | new tests and 1 skill line | new tests, the 1 skill line, 4 count pins, 4 docs, 2 comments |

## 9. The owner's question and my recommendation

**Question:** should the offline server return the KB's stored wiki pages (711 records: guide, concept and palette pages) when an agent asks for one by name?

- **Yes, through `get_operator_info` (A).** Any page name that is not an operator returns that page's text, in parts when it is long, and search hits name the call. The three GLSL guides come whole from their `.md` files. This answers 8 of the 63 open topics of tickets 42–47 in full and 18 in part, mainly in 46 and 47, and makes 708 pages reachable that no tool returns today. The text is the lossy copy (§4) until the KB is rebuilt.
- **Yes, as a new `get_guide` tool (B).** The same content, a clearer name for the model, and a 19th tool with the costs in §8.
- **No.** Tickets 46 and 47 write about 25 more topics by hand. The 708 pages stay unreachable, and the "hydrate" pointer in every concept hit keeps pointing at nothing.

**My recommendation: A.** It costs the least for what it buys, it keeps 18 tools and the eval identity, and the `guide:` prefix is needed for only 82 names. Two follow-ups would raise its value and belong to the KB build (ticket 06), not to this change: parse the corpus HTML again with lists, tables and code kept (the stored pages now keep 56 % of their wiki text), and raise or remove the 1,200-character section cut for the authoring guides. If the owner says yes, the writing halves of 46 and 47 should drop the topics a page lookup then answers in full (46: T2, T9, T16, T17, T30; 47: T6, T24) and keep the rest.

## 10. Found on the way (not fixed)

1. `get_operator_info(..., compact=false)` returns up to 73 KB in one answer (List COMP: 72,996 bytes), three times the answer budget, with no paging. It is the only route to the docked-DAT callback stubs. A short `docked_dats` entry in the compact form (the stub on request) would bring the callback signatures (ticket 47 F33, ticket 45 T14) under the budget.
2. `hybrid_search` answers already reach 56–62 KB on topic queries ("Timer CHOP segments callbacks" 61,814 bytes, "material MAT common page" 56,023), close to the 64 KB cap, because parameters are filled in. This is one more reason not to put page text into search hits.
3. Four `hydrate` fields of KB recipes (`kb_build/ingest_recipes.py:38, 96, 107, 118`) name pages (`Write_a_GLSL_TOP`, `Palette:kantanMapper`, `Write_a_GLSL_Material`, `Optimize`) that no tool can open today. Design A or B makes them callable if the build writes them as calls.
4. The 592 `classes` records of `operators.json` are not loaded by the server either. The search index has 869 one-line method chunks and 25 class overviews; the `Dependency` class (5 members, 2 methods) has none, which is ticket 46's F18.
5. KB-build data faults for ticket 06: the 131 `COMP`-named palette records; 14 distinct pages named `TouchDesigner Documentation`; hover-tooltip text copied into 136 pages; ` [ edit ]` on 1,664 section titles; 17 redirect records; `related_concepts` empty in all 711 records.
