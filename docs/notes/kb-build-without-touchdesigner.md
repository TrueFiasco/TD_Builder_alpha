# Can a new chunking be built and scored without TouchDesigner? (ticket 340)

Read on `main` at `fdc8f8ad`, with the published knowledge base (KB) `kb-v0.2.2`, on 26 December 2026.
Investigation only: no code changed, nothing rebuilt for use, nothing published.

## Answer

**Yes, with changes.** Cutting, embedding and indexing need no TouchDesigner. Nor does scoring.

- **It was done, end to end, on a Linux cloud machine.** From the published KB and tracked files, the
  chunkers of `main` made 5,434 chunks. 2,351 more were taken over unchanged from the published KB.
  The resulting KB of 7,785 chunks was indexed and scored with `eval/run_eval.py` and
  `scripts/ci_compare_eval.py`, and passed the gate.
- **`build_kb.py` itself cannot do it today.** It refuses before the first chunk: it wants the main tree
  at a fixed path, an installed TouchDesigner of the census build, and untracked files. The trial above
  called the section modules, `common.build_vector_db`'s parts and `build_bm25` from a throwaway script.
- **How far an idea can go depends on the section it touches** ("What can be cut anew"). Operators,
  parameters, build instructions, recipes, palette, concepts, wiki pages and the three GLSL guides: now.
  OPSnippets examples, Python members and the other seven guides: only their finished chunks are
  published, so they are carried over, not cut anew.

For ticket 339: its job can score a new chunking once tickets A and B below exist. Ticket D joins them.

## The steps, in order

"Untracked" means under the main checkout but not in git, so on the owner's computer.
"Not known" means the repository gives no time.

### Before a build, only for a new TouchDesigner build

| Step | Reads | TouchDesigner? | Time |
|---|---|---|---|
| `scripts/capture_td_census.py` | the running program | **running** | not known |
| `gen_operator_types.py` | the census (tracked), the installed offline help | installed files | not known |
| `scripts/measure_td_parameters.py` | the running program | **running** | not known |
| `gen_corrections.py`, `gen_starting_values.py`, `gen_file_parameters.py` | the measurement (outside the repository, holds machine values) | no, but its output | not known |
| `eval/build_gate/reground_operators.py` (optional) | the base registry, `operator_ground_truth/` (untracked) | no | not known |

Their results are tracked, except the regrounded registry.

### `build_kb.py`

| # | Step | Reads: tracked | Reads: untracked, or from the installed program | Earlier step | TouchDesigner? | Time |
|---|---|---|---|---|---|---|
| 1 | Preflight | census, `operator_types.json`, `corrections_data/`, `file_parameters.json`, two expertise files | version of the installed `.exe` (a Windows call), parameter help, offline help folder, 3 type files, 4 snippet files, `toeexpand.exe` | - | **installed**, exact build | not known |
| 2 | Registry (`common.Identity`) | census, operator types, corrections | base registry (`operators.regrounded.json`, else `operators.base.json.xz`); `operator_ground_truth/params` and `docked_dats`; installed help | - | **installed** (files) | not known |
| 3 | Page texts (`wiki_pages.refresh`) | - | the wiki HTML mirror. Without the folder, records stay as they are | 2 | no | not known |
| 4a | **Chunk:** palette | `palette_semantic_catalog.yaml` | `palette_lossless/enriched_index.json`, `haiku_output/palette_descriptions.yaml` | - | no | 0.2 s here |
| 4b | **Chunk:** recipes | recipes in the module, `td_network_patterns.yaml` | - | - | no | under 0.1 s here |
| 4c | **Chunk:** guides | 3 GLSL guides, `KB/wiki_supplemental/` | 7 wiki pages | - | no | 2.7 s here (3 guides) |
| 4d | **Chunk:** examples | - | `snippets/index.tsv`, `snippets/semantic/*.json`; 4 installed snippet files | 2 | **`toeexpand`** for 4 of 471 operators | the 4 files: 64 and 67 s (`CHANGELOG.md`, ticket 178) |
| 4e | **Chunk:** operators, parameters | - | - | 2 | no | 1.7 s here |
| 4f | **Chunk:** Python | patterns in the module | 4 `haiku_output` files; 3 installed type files, parsed as text | - | **installed** (files) | not known |
| 4g | **Chunk:** concepts | `KB/guide_stubs.json` | `haiku_output/concept_semantic_descriptions.yaml` | 2, 3 | no | 0.3 s here |
| 4h | **Chunk:** build instructions | `KB/docked_dats.json` | - | 2 | no | under 0.1 s here |
| 5 | Write `operators.json`, `operators.base.json.xz` | - | - | 2, 3 | no | not known |
| 6 | Copy `docked_contents.json` | - | `operator_ground_truth/docked_dats` | - | no | not known |
| 7 | Graph | census | the graph in `KB/` (published) | 2, 4d's snippets | **`toeexpand`** (shared with 4d) | not known |
| 8 | **Embed and index** (`common.build_vector_db`) | - | the embedding model | 4 | no | 235 s here: 6,549 chunks, one thread as the build does |
| 9 | **Word index** (`build_bm25`) | - | - | 8 | no | about 1 s here |
| 10 | Re-score model | - | Hugging Face (also in the published KB) | - | no | not known |
| 11 | Search files (`build_search_files`) | - | embedding model | 5, 10 | no | not known |
| 12 | Manifest, lock, receipt | - | hashes of the inputs | all | no | not known |

- The whole build: a comment in `build_kb.py` says everything but step 11 "takes twenty minutes".
  No log or workflow run of a build is in the repository.
- "here" is a 4-core Linux cloud machine that was running other work too.
- The curriculum section is named in the build order but has no module, so it is skipped.

### After the build

| Step | Needs | Time |
|---|---|---|
| `scan_this_computer.py` | the Windows computer of the build, the installed help, the measurement file | 4 to 5 minutes (`RELEASING.md`) |
| `run_eval.py`, `ci_compare_eval.py` | the built KB, tracked question files, the embedding model | 27 and 32 minutes for 3 repeats in the last two scheduled `KB-full` runs; about 6 minutes for 1 repeat here, with three running side by side |
| Build gate | `toeexpand` and `toecollapse`; a running program for the live track | not known |

## The smallest set of inputs

### To embed and index

| Input | Where | Size |
|---|---|---|
| The chunks (id, text, metadata) | in the published KB: `vector_db/` (44.9 MB), and again in `lexical_index/bm25.pkl` (8.7 MB) | 5.9 MB as JSON lines, 0.67 MB with xz |
| Embedding model `all-MiniLM-L6-v2` | Hugging Face. **Not in `kb-v0.2.2`** | 83 MB as Chroma's own ONNX archive |

The published KB holds only the re-score model (90.9 MB). The ONNX files of both models come with the
first build made with `build_search_files.py`, so with 0.3.0.

### To cut the chunks

| Input | Where | Size |
|---|---|---|
| **The finished registry, `operators.json`** | published | 37.6 MB, 1.1 MB with xz |
| Census, operator types, guide stubs, docked DATs, 3 GLSL guides, 2 expertise files, recipes and patterns in code | tracked | 1.0 MB, code aside |
| Palette index and descriptions | untracked, **recoverable from published chunks** | 256 KB, 24 KB |
| Concept descriptions | untracked, **recoverable from published chunks** | 101 KB |
| 4 Python text files | untracked, only as finished chunks | 90 KB |
| `snippets/index.tsv` | untracked, only its first sentences, as finished chunks | 515 KB |
| `snippets/semantic/*.json` | untracked, partly in the published graph | **not known**: the lock does not list them |
| 7 wiki guide pages | untracked, only as finished chunks | 224 KB |
| Python type files, 4 snippet files | installed program | 62 KB, 642 KB |

Sizes of untracked files come from the published `sources.lock.json`, so they are those of the 0.2.2 build.
The known untracked text is **about 1.2 MB** together, before compression. With the snippet files it could be
a small release file. Size is not the obstacle: it holds Derivative's text, and `docs/CI.md`
("Build-gate disposition") counts publishing the ground-truth corpus as a permission exposure. That is the owner's call.

**The finished registry replaces the hardest part.** Steps 1 to 3 need the installed program only to make
it, and it is published after they have run. Today `base_registry.load` refuses it on purpose, because
building a *release* from it would apply notes twice. A trial applies nothing, so it can read it as it is.

## What can be cut anew without TouchDesigner

| Section | Chunks in 0.2.2 | From published and tracked files | Checked |
|---|---|---|---|
| Operators and parameters | 2,538 | **yes, fully** | 2,538 of 2,538 the same as published, text and metadata |
| Build instructions, docked DATs | 224 | **yes, fully** | 224 of 224 the same |
| Guides: 3 GLSL | 85 | **yes, fully** | 85 of 85 the same |
| Recipes and patterns | 17 | **yes**, all inputs tracked | runs on `main` (44 chunks) |
| Palette | 791 | **yes**, once two files are recovered | 791 of 791 the same (a round trip) |
| Concepts | 543 | **yes**, once one file is recovered | 543 of 543 the same (a round trip) |
| Whole wiki pages | not chunks today | **yes**: 711 page records, 2.2 million characters, in `operators.json`. In 0.2.2 this is the older text, without lists, tables and code | read only |
| Guides: 7 others | 48 | no | carried over |
| Examples | 1,396 | no. The graph has 1,350 of them with operators and wires, but only 513 give the same network list, so not the same chunk | carried over |
| Python | 907 | no | carried over |

"The same" compares with the published chunks, using the chunkers of the last merge on `main` before the 0.2.2 build
(`8b50eaa8`); palette used those of `main`. "A round trip" means the input was taken out of the
published chunks, so equality shows that nothing was lost, not that the original file is known.

Of the 6,549 published chunks, only **77** were cut from files of the installed program: 9 examples
through `toeexpand`, and 68 Python members read from its type files. (The registry also takes some
descriptions from the installed help, in step 2.)

## What was tried

1. **`build_kb.py` as it is, on Linux.** Exit 2, "REFUSED", nothing written: no census and no operator
   types at the fixed path, and not run from the main tree.
2. **Embedding again.** All 6,549 published texts, on Linux, with weights taken from Chroma's ONNX file:
   the largest difference in any number of any vector is 2.8e-7. So published vectors and new ones can
   stand in one index. A trial embeds only changed texts: 1,878 took 40 s on two threads.
3. **The published chunks through each section's chunker:** the table above.
4. **The chunkers of `main` as the "new chunking".** 5,434 chunks made, 2,351 carried over.
   Indexing 7,785 took 6 s, the word index 1 s.
5. **Scored, one repeat each.** All three pass the gate, the last with a warning that the chunk count differs:

| KB | Chunks | recall@5 | MRR | nDCG@10 | recall@5, late parameters |
|---|---|---|---|---|---|
| Published, as fetched | 6,549 | 0.9861 | 0.8953 | 0.6686 | 0.0 |
| Published chunks, indexed again | 6,549 | 0.9861 | 0.8953 | 0.6667 | 0.0 |
| `main`'s chunking | 7,785 | 0.9722 | 0.9029 | 0.6531 | **1.0** |

The last column is the 12 `parameter_late` questions, which the gate reports but does not hold. Ticket 210
cut the parameters after a page's twelfth into chunks of their own, and that effect is plainly visible
here. This is evidence that the method can tell chunkings apart, **not** a measurement of 0.3.0, whose
registry and page texts are different.

### Three things a trial must get right

- **Compare with a control built the same way.** The published index was made with another search setting.
  Indexing the same chunks again already moves nDCG@10 by 0.002, and `python` nDCG@10 by 0.011.
- **Check the model first.** A model cache with a wrongly named folder made the library leave out the step
  that sets vectors to length 1. Nothing failed: the build finished with vectors up to 6.5 long. Embedding
  some published chunks and comparing the vectors catches it.
- **Do not hand out a trial KB made from 0.2.2.** `CHANGELOG.md` says that `kb-v0.2.2` holds values
  TouchDesigner filled from a computer. The rule in `machine_menus.py` still finds 7 parameter records in its
  `operators.json`. A trial should apply the rule on load, and upload scores, not the KB.

## What stands in the way

| Obstacle | Where | Ticket |
|---|---|---|
| Fixed main path, "must run from the main tree on `main`" | `common.py` lines 40-99, `checkout_problem` | A |
| The registry can only be made, not loaded finished | `Identity.__init__`, `base_registry.load` | A |
| The installed version is read through a Windows call | `corrections.installed_build` | A (not reached) |
| A section without its files stops the build | palette, examples, Python, concepts | B |
| A missing guide page is only printed, and its chunks are silently gone | `ingest_guides.build` | B |
| Full source text of three sections is not published | untracked corpus | C, optional |
| Hugging Face is not reachable from this cloud session's network | the session's network settings | none: allow the host, or use Chroma's archive. The `KB-full` runs on GitHub download the model already |

## Ticket drafts

### A. A trial build that starts from a finished KB

**What to build:** `build_kb.py --trial-from <KB folder> --out <folder>`. It takes the finished
`operators.json` of that folder as the registry, applies no corrections or notes, and reads tracked files
from its own checkout. A real build is unchanged and still reads only the main tree.

- [ ] Runs on Linux and Windows with no TouchDesigner, no main tree and no corpus, from any branch.
- [ ] `--sections operators,build` on `kb-v0.2.2` works; the graph, models and registry are copied from the
      starting KB, not rebuilt.
- [ ] The rule of `machine_menus.py` is applied to the registry on load.
- [ ] Refuses `--version`, an `--out` that is the starting folder, `KB/` or the default output folder, and
      a starting folder without a finished registry.
- [ ] The manifest says `trial: true` and names the starting KB. The zip step and `scan_this_computer.py`
      refuse such a folder.
- [ ] Tests: without the option, the preflight refuses all it refuses today, and `MAIN` cannot be moved by
      an option or an environment variable.

### B. A trial carries over the sections it cannot cut

**Blocked by:** A.

**What to build:** in a trial, a section (or one guide) whose source is missing takes its chunks unchanged
from the starting KB. Unchanged texts keep their vectors.

- [ ] The manifest and the output list, for each section, how many chunks were made and how many carried over.
- [ ] A missing source never makes chunks disappear: a guide without its page is carried over.
- [ ] Palette and concepts are cut anew from inputs recovered from the starting KB's chunks. A test shows the
      round trip gives the same chunks.
- [ ] Before reusing vectors, 100 texts of the starting KB are embedded and compared. A difference over 1e-5
      stops the trial with a clear sentence.
- [ ] A changed embedding model or setting embeds everything anew.
- [ ] A section named in `--sections` that can only be carried over is an error, not a silent copy.

### C. Publish the chunkers' source texts (optional; the owner decides first)

**Blocked by:** the owner's yes on publishing this text.

**What to build:** a real build also writes `chunk_inputs/`: the small text files, the seven guide pages, the
examples and the Python members as the chunkers receive them. It goes out as its own release file, not in
the KB that users download. A trial reads it when it is there.

- [ ] Holds what the examples, Python and guide sections need, the four `toeexpand` examples included, so that
      a trial cuts all sections anew.
- [ ] `scan_this_computer.py` reads it, and a release needs exit 0.
- [ ] Pinned by sha256; its size is in the pull request.
- [ ] A trial with it, on unchanged code, gives the same chunks as the real build.

Not needed for ideas about operators, parameters, build instructions, recipes, palette, concepts, wiki pages or
the GLSL guides.

### D. The scoring job can compare two chunkings

**Blocked by:** A, B and ticket 339.

**What to build:** when a branch changes a chunker, ticket 339's job makes two trial KBs from the same
published KB, one with `main`'s code and one with the branch's, and scores both.

- [ ] Started by hand, with a branch and a list of sections. Read-only rights, no secrets.
- [ ] Both KBs are trials, so index settings and library versions are the same. The published KB is never the control.
- [ ] The summary shows both score tables, the difference, and chunks made, carried over, added, removed and changed.
- [ ] The trial KBs are not uploaded. Only scores and counts are.
- [ ] With no chunker change, both sides give the same chunks and the same scores.

### E. The lock lists every file a build reads

**What to build:** `sources.lock.json` also names `snippets/semantic/*.json`, `operator_ground_truth/params` and
`operator_ground_truth/docked_dats`. The build reads all three, and no lock entry says which version.

- [ ] Each folder is one entry: number of files, total size, one hash over names and contents.
- [ ] A test fails when a section opens an untracked file that the lock does not cover.
- [ ] Entries hold no path of the computer.

Found on the way; the trial does not need it. Ticket C gets its missing size from it.

**Order:** A, B, D. E at any time before the next real build. C only if an idea needs examples, Python or
the other guides.

## Tried, and only read

- **Tried here:** the five items above, on copies of the fetched KB (Python 3.11, chromadb 1.5.9,
  sentence-transformers 6.3.0). The scripts were throwaway and are not in this pull request.
- **Only read:** steps 1, 2, 3, 5 to 7, 10 to 12, the steps before and after the build other than the
  scoring, and the GitHub workflows. None of the trial ran on a GitHub runner.

## What cannot be known from here

- The size of `snippets/semantic/`, of the parameter captures and of the wiki mirror, and whether the corpus
  has changed since the 0.2.2 build.
- The time of a real build and of each of its steps, and of a trial on a GitHub runner.
- Chunks and scores of 0.3.0: it is not published. `main` mentions 7,950 chunks for one of its builds.
- Whether Derivative's permission covers ticket C.
- What ticket 339 looks like: its text is not in the repository.
