# kb_build — TD Builder v0.2 KB rebuild pipeline (Phase 1: anatomy)

Rebuilds the shipped KB as **condensed pointer chunks** that hydrate from a big
KB (operators.json + Resources) via the existing MCP tools. Implements the
approved plan (`plan-mode-task-redesign-serialized-kite.md`) §5/§6/§8/§9 Phase 1.

The pipeline reads from the local build corpus `New KB build/Resources/`,
except its expertise text (below), and stages all output under
`New KB build/Output/KB/` — **never commit a built KB** (it ships as a
sha256-pinned release asset).

## Run

```sh
# build every implemented §6 section (additive, cumulative index)
py -3.11 kb_build/build_kb.py --sections all
# or a subset
py -3.11 kb_build/build_kb.py --sections palette,operators

# measure against the Phase-0 harness, pointing at the new build output
py -3.11 eval/run_eval.py --backend enhanced --repeats 5 \
  --kb "…/New KB build/Output/KB" \
  --gt-types "…/Resources/operator_ground_truth/operator_types.json" \
  --gt-operators "…/New KB build/Output/KB/operators.json"
```

A KB that is to be published is built with its number, `--version 0.3.0`. The manifest then has
`version` and `release` (tag and file name), as `KB/manifest.json` in the repository needs them.
The release pull request moves the server, the package, that manifest and the pin together.

## Layout

| file | §6 | produces (meta.type) |
|---|---|---|
| `common.py` | — | Identity join, chunk contract, MiniLM embed + Chroma `td_unified` round-trip |
| `build_kb.py` | — | orchestrator → `vector_db/`, `operators.json`, `operators.base.json.xz`, gpickle, `manifest.json`, `sources.lock.json` |
| `base_registry.py` | — | keeps and finds the registry a build starts from (below) |
| `trial.py` | — | a trial build: starts from a finished KB, with no TouchDesigner (below) |
| `corrections.py` | — | applies `corrections_data/kb_<build>.json` to the registry in `Identity.__init__` |
| `gen_corrections.py` | — | regenerates that file from the approved edit list and the measurement (`--check`); for a later build also from what it changed (`--previous-measured`) |
| `gen_starting_values.py` | — | makes `corrections_data/starting-values-<build>.json` from the measurement of new operators (`--check`) |
| `gen_file_parameters.py` | — | makes the engine's list of parameters that take a file or a folder, `MCP/engine/core/file_parameters.json`, from the measurement (`--check`) |
| `machine_menus.py` | — | drops the values of menus TouchDesigner fills from the machine (addresses, fonts, devices, screens) and marks them `machine_menu`; used by both of the above |
| `build_search_files.py` | — | the last step: `param_lane/` (every parameter, one entry for each distinct text, with its vector) and both search models as ONNX, for a search without torch. Nothing in 0.3.0 reads them. By hand for a KB that is built: `--kb <folder>` |
| `scan_this_computer.py` | — | the gate check before a publish: does the built KB, or the release zip, hold anything of this computer? Counts only, never a value |
| `td_stubs.py` / `opsnippets.py` | — | read Python facts and OPSnippets examples from the installed TouchDesigner |
| `wiki_html.py` | — | one parse for every wiki page the build reads: paragraphs, list items, table rows and code blocks as plain text; the table of contents, edit links, glossary tooltips, the box that links a category's pages, the build picker and the wiki's own error messages are not text |
| `wiki_pages.py` | — | page records (`concepts`): their own names and their whole text, read again from the corpus HTML each build |
| `chunking.py` | — | splits long text into chunks the embedding model reads whole (256 tokens), counted with the model's tokenizer |
| `ingest_palette.py` | 6.4 | `block_overview` / `block_usecase` / `block_io` |
| `ingest_operators.py` | 6.1 / 6.2 | `operator_overview` / `parameter_group` |
| `ingest_python.py` | 6.3 | `class_method` / `python_pattern` / `callback` |
| `ingest_recipes.py` | 6.6 | `recipe` (authored, canonical) / `pattern` (td_network_patterns) |
| `ingest_examples.py` | 6.7 | `real_example` (OPSnippets) |
| `ingest_guides.py` | 6.x | `guide_overview` / `guide_section` (meta.type `guide`): the ten authoring guides, a long section split into parts |
| `ingest_concepts.py` | 6.5 | `concept` (the stub terms, then one entry for every page with real text and no stub) |
| `ingest_build.py` | 6.9 | `build_instruction` |

**A trial build** (tickets 349 and 350, `trial.py`). It is for trying a changed chunker and scoring the
result. It starts from a finished KB and needs no TouchDesigner, no main tree and no corpus, on
Linux or Windows, from any branch:

```sh
python scripts/fetch_vector_db.py                       # the published KB, into KB/
cp -r KB <a copy outside the checkout>                  # a trial never starts from KB/ itself
python kb_build/build_kb.py --trial-from <the copy> --out <new folder> --sections operators,build
```

- The registry is the finished `operators.json` of the starting KB, as it is. No correction, note
  or tuplet is applied. Only the rule of `machine_menus.py` runs over it on load, and the manifest
  counts the records it changed (`machine_menu_records_changed`).
- The sections read the tracked files of the checkout the code sits in. While a trial runs, the
  corpus folders point to an empty place, also on a computer that has the corpus.
- The registry, the graph, `models/`, `docked_contents.json` and `param_lane/` are copied from the
  starting KB, not rebuilt. The graph must be the one that KB's receipt, or the release, names.
- **Made or carried over.** A section named in `--sections` is cut anew by the chunkers of the
  checkout. Every other section takes its chunks unchanged from the starting KB, with their
  vectors. With `--sections all`, each section is cut anew when a trial has its source, and
  carried over when not. Today a trial has no source for `examples` and `python`, and for the seven
  guides whose pages are in the corpus: such a guide is carried over by itself, the three GLSL
  guides are cut. No chunk disappears because a source is missing.
- A section that is named must be cut anew. When it can only be carried over, the trial stops and
  says so: it does not copy in silence.
- `palette` and `concepts` are cut anew from inputs recovered from the starting KB's chunks
  (`recover_palette`, `recover_concepts`). The chunkers get what the chunks show. That is not always
  what the corpus file held: a palette description that came from the tracked catalog is recovered
  as a description, so a later edit of the catalog's own summary does not show; a concept whose
  page has a written stub shows that stub; a concept note taken out of the code since stays in.
- The output and the manifest (`trial_sections`) list, for each section, how many chunks were made
  and how many carried over, and why. `sections` holds the sum, as in a real build.
- **Vectors.** A text the starting KB holds keeps its vector; only new texts are embedded. First
  100 texts of the starting KB, spread over all of it, are embedded and compared with the vectors
  it holds. A difference over 1e-5 in any number stops the trial with one sentence, before anything
  is written (`vectors` in the manifest has the largest difference). When the embedding model or a
  setting is not the starting KB's (`embedding` in the manifest: model, tokens read, length 1 asked
  for), nothing is compared and every text is embedded anew.
- When the rule of `machine_menus.py` changed a record, the `operators` section must be named: its
  chunks in the starting KB were cut from the values the rule took out.
- The embedding model is loaded as a real build loads it. Where that fails, the trial uses the
  ONNX file of the same model that the starting KB holds (`kb-v0.3.0` has it), and says so.
- It refuses `--version`, `--no-vectordb` and `--no-models`; an `--out` that is the starting folder,
  `KB/`, the default output folder or a folder with other files in it; and a starting folder whose
  `operators.json` no build finished.
- The manifest says `trial: true`. `trial_from` names the starting KB by its version, tag and
  hashes, never by its folder. `trial_checkout` is the commit the chunkers came from. There is no
  `version` and no `release`. It is written first, so a trial that stops half way leaves a folder
  that says what it is.
- **A trial KB is never published.** `scan_this_computer.py` answers it with exit code 2, and the
  zip step of `docs/RELEASING.md` writes nothing for it.

A real build is as strict as before: without `--trial-from` the preflight runs, and no option or
environment variable moves the main tree (`tests/unit/test_kb_build_trial.py`). The tests of the
trial need no KB and no model: a made-up KB folder and a stand-in for the model and the index
(`tests/kb_trial_kit.py`, `tests/unit/test_kb_build_trial_carry_over.py`). What they cannot show is
on record in `docs/WHAT_IS_TESTED.md` ("Operating systems"): a trial from the published KB.

**The registry a build starts from.** A build changes its registry in place: notes are added,
phrases replaced, corrections applied. Its output is no starting point for the next build: a
note removed since would stay, a reworded one would be there twice. So each build puts the
registry it started from, unchanged, beside its output as `operators.base.json.xz` (1.3 MB;
`base_registry.py`). A build starts from
`New KB build/Output/build_gate/operators.regrounded.json` when that file is there, else from
`KB/operators.base.json.xz`. `eval/build_gate/reground_operators.py` makes the first from the
second, so nobody has to keep it safe by hand. All ways give the same KB. A registry that a
build wrote (its `metadata` has a `td_build`) is refused by the build and by the regrounding,
before either writes anything.

**The four search files** (ticket 324, `build_search_files.py`): `models/all-MiniLM-L6-v2/model.onnx`,
`models/ms-marco-MiniLM-L-6-v2/model.onnx`, `param_lane/entries.json` and `param_lane/vectors.npy`. The step
writes nothing before its checks pass: ONNX gives what torch gives, every parameter stands in exactly one
entry, and every vector has length 1. "What torch gives" allows ten times the rounding of the first trials
(2.5e-7 for the embedding, 5e-6 for the score), since rounding moves with the processor and the library
versions; a model exported in the wrong mode was off by 9e-4 and more. `manifest.json` gets their hashes
under `search_files`, with the entry count, the embedding model, the largest differences and the versions of
torch, ONNX Runtime and the tokenizer libraries: no version is pinned, so compare them when a later build
differs. Each build first removes the files of an earlier one, which belong to that one's registry. When the
step fails, the rest of the KB is staged and the build ends with exit code 1 and the command that makes
them. A publish adds `param_lane/` to `contents` of
`scripts/vector_db_release.json`; `models/` is there already.

**Nothing of this computer in a publish.** `machine_menus.py` keeps the menus TouchDesigner fills
from the computer out of the registry; `scan_this_computer.py` reads what came out:

```sh
py -3.11 kb_build/scan_this_computer.py <built KB or release zip> --measured <measurement file>
```

It runs on the Windows computer the KB was built on and reads that computer's values then; none is
in the repository. `--measured` (may be given again) adds the values the computer had when
TouchDesigner was measured; a release needs it. Exit code 0: clean. 1: found, by kind and file. 2: it
could not look (any error counts as that), which is no pass. `--list <new file outside the checkout>`
writes the values found, for your own eyes. A font or a device whose name stands in TouchDesigner's own
installed help is no finding and is counted apart: most of the KB's text comes from there. An address, a
token, a folder or a name of the user always is one.

**What a publish must keep:** `operators.base.json.xz` goes into the release zip and into
`contents` of `scripts/vector_db_release.json`; `fetch_vector_db.py` then refuses a zip without
it. A KB built before ticket 77 has none: 0.2.2, and the first two builds for 2025.33550 (23
December 2026). While the registry it was built from still exists, add it, before zipping, with
`py -3.11 kb_build/base_registry.py <KB folder>`; the command checks it against the KB's
`sources.lock.json`.

Only the registry needs this. Recipes, concept notes, callback texts, guides and page texts are
made from their sources in every build. The graph does start from the graph in `KB/`, but it
holds no notes.

**Corrections.** The registry the build reads is not tracked, so a fix made only to
`KB/operators.json` is undone by the next build. Approved fixes are tracked data for
the census build instead. The build refuses, before touching `--out`, when that data,
the census or a file it reads from the installed TouchDesigner is missing, or when
the installed version is not the one in the census; and it stops, before writing,
when a menu list of a measured operator is not the one TouchDesigner offered
(`corrections.check_menus`). A new TouchDesigner build needs a new census
(`scripts/capture_td_census.py`), a new measurement (`scripts/measure_td_parameters.py`,
written outside the repository: it holds machine values) and a new corrections file. Parameter
descriptions and operator summaries are Derivative's: they are read from the installed
TouchDesigner and never go into the tracked file.

**Declared defaults** (ticket 158). Most come from a capture made with TouchDesigner 2025.31760 in
December 2025. `gen_corrections.py` compares every default the KB lists with the measurement and
writes the measured one into the corrections where they differ (`defaults`, edit 20). The build
also stops when a menu's default is not one of its words (`corrections.check_defaults`), unless
TouchDesigner itself declares it off the list, as Geometry COMP does with `instancerottoorder`:
the corrections name those too. That check cannot see a default that is a word of the menu and
still the wrong one; only the comparison can. Neither covers an operator the measurement lacks,
or a parameter without a default in the KB.

**What the KB says about its menu lists** (ticket 95), for a check of menu values that is not
built yet. Today only `machine_menu` is read, by the server's answers. In the `metadata` of
`operators.json`:

- `menus_measured_on`: the TouchDesigner build the lists were compared with. The build stops when
  one differs, so every list was compared but those of
- `menus_not_measured`: the operators with a menu list that the measurement does not cover (Web
  DAT, which 2025.33550 cannot create).
- `menus_digest`: the sha256 of all lists as they were compared (`corrections.menus_digest`):
  `[[operator, parameter, menuNames, menuLabels], ...]` in file order, for each parameter that has
  one of the two, as ASCII JSON without spaces. In a file whose lists give another digest, somebody
  changed a list since, and the first two fields say nothing about it. **This definition is
  frozen.** The check cannot import the KB build and computes the digest with a second copy of
  the function: changed here alone, it makes the check treat every list as not compared.
  `tests/menus_digest_example.py` writes the hashed text out; the tests of both copies are held
  to it.

On a parameter: `machine_menu` (TouchDesigner fills the menu from the machine; no list, no
default) and `keeps_any_word` (TouchDesigner keeps a word that is not on the list, so none is
wrong there). Which menus keep any word comes from trying an unknown word on them. The corrections
name the eight found on 18 December 2026. The result of the full trial (ticket 93, 23 December) is
`corrections_data/menus-that-keep-any-word-<build>.json`, copied there as measured: the build adds
its menus to the eight (76 for 2025.33550) and names the file in the lock. Without the file the
eight stand alone. Measurement files are not tracked as a rule, because they hold machine values;
this one may be: it holds operator and parameter names only, and a test keeps it so.

**The value a new operator starts with** (ticket 101). TouchDesigner sets some parameters of an
operator it has just made to another value than the declared default: Camera COMP `tz` is declared
0 and starts at 5. A parameter record then has `starts_at` beside `default`, which stays the
declared one:

- `{"val": <constant>}` or `{"expr": "<text>"}`, always one of the two;
- with `"points_at"` when the value names an operator a built file may not hold: `own_operators`
  (inside the component itself) or `touchdesigner` (a component built into TouchDesigner). A
  builder must not write those.

`metadata.starts_measured_on` is the TouchDesigner build. The values are tracked in
`corrections_data/starting-values-<build>.json`, made by `gen_starting_values.py` from the
measurement (ticket 92: each operator made by a script). The generator leaves out, and counts, what
is no value for another machine or another operator; it prints no value. A parameter of the 65
device and window operators was not measured: there, no `starts_at` says nothing. The build stops
when the file is missing, is for another TouchDesigner build, or names a parameter the registry
lacks or one TouchDesigner fills from the machine.

**Parameters that take a file or a folder** (ticket 139). Such a parameter has the type `string`,
like any text, and beside it `file_style`, in TouchDesigner's style words: `File`, `Folder` or
`FileSave` (a file the operator writes). `get_parameter_detail` and the short `get_operator_info`
say it in words. The styles come from the one list the builder reads as well,
`MCP/engine/core/file_parameters.json`, made by `gen_file_parameters.py` from the measurement. The
build stops when the list is missing, is for another TouchDesigner build, or names a parameter the
registry lacks; a test compares the KB in use with the list. An operator that was not measured (a
deprecated one, such as Font SOP) has no mark, which says nothing about it. Four operators write
their `file` although TouchDesigner gives it the style `File`: MIDI Out CHOP, glTF Out COMP, File
Out POP and Alembic Out POP. The generator lists them as `FileSave`, each with its reason
(`WRITES`, ticket 180), and refuses a measurement that one of them does not fit any more. A new
Out operator is not found by itself: read the help of the `File` parameters a build adds.

**Checked facts.** A fact about one operator goes in `common.OP_SUMMARY_NOTES` (read with
`get_operator_info`) or, for one parameter, `common.PARAM_RULES` (`get_parameter_detail`);
how operators fit together goes in `ingest_recipes.RECIPES`; a note on a concept goes in
`ingest_concepts.CONCEPT_NOTES`. Names must match the KB's exactly: an unknown operator or
parameter is dropped without a word, and `tests/unit/test_kb_checked_facts.py` fails on one.
The same test checks the parameters and menu words inside the texts against the census
build's: `name='word'`; a quoted word, which beside a menu's parameter must be of that menu (its
label or an old word will do); a bare word that has a digit or an underscore, or is one letter
from a parameter or a menu word of five letters or more; and a bare list of a menu's words
(`ondone`: donothing, reinit, restart). A report names the closest word. A word that only looks
like a name goes in its `NOT_NAMES` list. It cannot catch:

- a misspelt bare name or menu word of up to four letters without a digit, or one two letters or
  more off, unless it is a menu word in such a list (quote it, and it is checked), and a menu
  word with a final `s` too many or too few;
- a word of a menu that keeps any word, or that TouchDesigner fills from the machine: neither is
  judged, and in a sentence that names one the other quoted and bare words are not either;
- a real name in the wrong place: a parameter of another operator the text names, a menu word of
  another menu when the sentence does not name the parameter, or two words of one menu swapped;
- a misspelling that is itself a word of the operators' menus or on the `NOT_NAMES` list;
- names with capitals (callbacks, Python and GLSL names, palette parameters) unless written
  `name=`, an operator misspelt inside a text, and whether the fact itself is true.

The build adds notes and never removes one, so it refuses to start from a registry that
already holds some (a published `KB/operators.json`): a removed note would stay in it.

**Expertise text comes from the tracked files.** The two expertise files the build
reads, `td_network_patterns.yaml` (`ingest_recipes`: the `pattern` rows) and
`palette_semantic_catalog.yaml` (`ingest_palette`), are read from `Agents/expertise/`
of the checkout `kb_build/` sits in (`common.EXPERTISE_INPUTS`). The untracked June 2026
copy in the main tree, `New KB build/Resources/expertise/`, misses every later fix: that
folder is left in place and no longer read (ticket 53). The files quarantined in
December 2026 (`quarantine/guidance_2026_12/expertise/`) are not build inputs. The
build refuses, before touching `--out`, when one of the two files is
missing, is not tracked by git, or has uncommitted changes, so the KB holds committed
text. Run the build from the main tree on `main`, as for every other input. A new
expertise input must be added to `common.EXPERTISE_INPUTS` (the preflight checks
that list); `tests/unit/test_kb_build_expertise_source.py` fails if a module reads
the corpus copy again. Only `workflows` entries with a `typical_chain` become KB
text: the shaders under `glsl_templates` reach agents through the expert prompts,
not the KB.

**Guide and page text (ticket 73).** No guide text is cut. A section of an authoring
guide is one chunk when the embedding model reads it whole (`chunking.EMBED_MAX_TOKENS`,
256 for all-MiniLM-L6-v2: text past that is ignored by the vector index without a word);
a longer one is split at paragraph, list-item, table-row or code-line borders into parts
`guide:<guide>:s<i>`, `:p2`, `:p3` … each carrying the guide and section heading. The
count is the model's own tokenizer; without it, or if the model reads another length, the
build stops. The page records of the registry (`operators.json` → `concepts`) are read
again from the wiki HTML of the corpus (`Resources/Learn/OfflineHelp/https.docs.derivative.ca`)
so that lists, code and tables are in the stored text and a page that shared its name
(`COMP`, `TouchDesigner Documentation`) carries its own. A record is only rewritten from a
file that is its page; a record with no file, or whose numbered file (`index_46.htm`) is
another page in this corpus, keeps its old text and is counted (`metadata.concept_pages`).
Such a record follows a page that was read again only when it is that page (ticket 89):
the same old text, and the page's own name, or that name under `Experimental:`, or a
numbered file with the same styled title whose text no other page holds. The same old text
alone is not enough, since the 2025 parse gave different pages the same text. The build
prints each copied record, the file it follows and why.
Every page with real text and no stub term gets a search entry made from its first
sentences; the build prints how many pages it gave none (redirects, empty pages, bare
category listings, wiki talk and system pages, second copies). The stub text of every
page's entry, written or made from the page, comes out of one function,
`ingest_concepts.page_stub` (page record in, stub out): a new source of stubs goes there.
Its first source is the stub ticket 56 wrote for the page (the tracked `KB/guide_stubs.json`,
in the lock), used only for the page whose title it names (the server's rule,
`MCP/server_core/guide_pages.py`); a written stub is never shortened. A page's entry ends in
the call that reads it, `[read: get_operator_info(operator_name='guide:<page>')]`.
The record's `file` is the key to file such data under: every record has one, no two share
one, and no rename touches it. Each section's `INPUTS` lists only the files that section
opens itself: what the Identity read is pinned by `build_kb`.

Not yet implemented: §6.8 curriculum `lesson_pattern` (needs `expand_toe_file`
on the curriculum `.tox`; the howto metric is already met by §6.6 recipes).

## The chunk contract (why the meta keys are what they are)

The Phase-0 harness (`eval/predicates.py`) is the contract. Relevance + name
integrity read these `meta` keys, so every ingester must emit them:

- `type` — NOT `chunk_type` (predicates read `meta.type`).
- `__source_store` — `td_operator/td_param/td_python/td_block/td_concept/td_recipe/td_example/td_build`.
- `python_class`, `name`/`operator_name`, `family` — operator identity, JOINED
  from `operator_ground_truth` + `operators.json`. The **SPACED canonical name**
  is always emitted (never the underscored wiki-title form) so the name-integrity
  gate stays at 0 retokenized.
- `class` + `method` (class_method), `name` (python_pattern / callback / palette /
  concept-`term`), `parameter_group` + `parameters` (parameter_group).
- `parent_chunk` — persisted **inside meta** (the old pipeline computed it then
  dropped it at upsert).

**Name-integrity rule:** never set `python_class` to a base-class token
(`CHOP_Class` is not an operator python_class) or to a value absent from the
registry — that registers as an unresolved identity. class_method/python_pattern/
callback/concept chunks carry `class`/`method`/`name`/`term` only.

**Chroma round-trip:** the shipped `search_docs.TDDocSearch` opens
`PersistentClient(vector_db)`, `get_collection("td_unified")`, embeds queries with
raw `all-MiniLM-L6-v2` (no normalization, default L2 space), `score = 1 - distance`.
Metadata must be flat scalars (lists → pipe-joined, dicts → JSON, None dropped).
`build_kb` rebuilds the shipped `knowledge_graph_enhanced.gpickle` (`rebuild_graph`)
into its own output folder so the adapter constructs (the harness scores only
`semantic_results`, which is pure vector search — the graph content does not affect
the metrics). Every stage writes to `--out`: the graph, vector DB, BM25 index,
models, manifest, lock and receipt; the default `Output/KB` is only touched when it
is the folder asked for. Stand-alone, `rebuild_graph.py --out <KB>` does the same
(default `Output/KB`). `reembed.py` refuses, before loading or deleting anything,
when an arm's output folder is its source folder.

**Trust receipt (W2d):** every staging path (`build_kb`, standalone `build_bm25`
/ `rebuild_graph`, `reembed` arms) finishes with `common.write_kb_receipt`, which
writes `<out KB>/kb_receipt.json` — the sha256s the runtime demands before it
will unpickle `bm25.pkl` / the gpickle. A staged KB produced before this change
(or assembled by hand) needs one `py -3.11 scripts/receipt_kb.py --kb <path>` or
the server/eval will refuse those artifacts and run dense-only / graph-off.
