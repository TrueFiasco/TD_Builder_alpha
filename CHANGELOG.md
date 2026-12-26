# Changelog

## Unreleased

### Changed
- **Knowledge base 0.3.0, for TouchDesigner 2025.33550** (ticket 06; release `kb-v0.3.0`).
  **After updating the code run `python scripts/fetch_vector_db.py` with the AI app closed**: a
  0.3.0 server beside the 0.2.2 knowledge base says "incompatible". The download grows from
  109 to 287 MiB, because it brings both search models in a second form (ONNX) and a vector for
  each parameter. Nothing in 0.3.0 reads those: the files ship now, the code follows in 0.3.1. Entries below that say "takes effect at the
  next KB rebuild" are in this one.
  - It covers all 655 operators of 2025.33550 (674 entries, 19 of them retired names), with
    parameter names, menus and starting values measured in that build, and 7,950 text chunks
    (6,549 before).
  - Menus the computer fills (fonts, cameras, sensors, screen sources) carry no list: what they
    offer depends on the computer.
  - On the search questions of the last release the right answer is among the first five as often
    as before (93 %), and more often in first place (0.83 to 0.85). How-to nDCG@10 fell from 0.72 to
    0.67: the top ten hold more right answers than before (29, were 22), but the knowledge base
    holds more pages that count as right, and the score divides by those.
- **A build leaves out the DAT of a shader stage nobody uses** (ticket 337, the offline half). A
  GLSL TOP or GLSL Multi TOP with a pixel shader has no `<op>_compute` DAT, one that runs in
  Compute mode has no `<op>_pixel`, and a GLSL Copy POP has no `<op>_primCompute` and
  `<op>_vertCompute` while those methods are on Default. They held TouchDesigner's example only.
  The parameter is written empty; read in 2025.33550, the operators then compile and show no
  message. Nothing is left out on a GLSL MAT, COMP, POP or Advanced POP, and the Info DAT stays.
  - A stage stays when the design gives it a text or a DAT, when the operator runs it, and when
    `mode` is an expression. It also stays when the design may reach its DAT another way: by its
    name anywhere (a script, a wire), by a pattern that fits it (`g1_comp*`), by a name put
    together (`f'{n}_compute'`, or `base = 'g1_'` with the rest added later), by `par.computedat`
    and the like, without a name (`.docked`, `.children`), or where a script sets `par.mode`.
    Only the texts of the design are read, not a file that a DAT is linked to and not a
    loaded component: if a script there needs the DAT, write `"keep_helpers": true`.
  - *The shader DAT that runs is shown.* TouchDesigner hides the compute DAT of a GLSL TOP, in
    Compute mode too, and the DAT of a GLSL Copy POP's custom method; a build wrote them hidden
    as well. Without the unused pixel DAT the one shader would have been out of sight.
  - *No room is kept for them.* The layout step counts the docked DATs that are there: two GLSL
    TOPs with a pixel shader stand 320 apart, not 480, which is what the overlap advice names.
    A DAT the design has as a node of its own, or points the operator at, takes no room either.
  - The answer names what was left out in `left_out`. **`"keep_helpers": true` on the operator,
    on a component around it or on the design keeps all helper DATs;** the nearest one counts.
    Someone who switches the mode later in TouchDesigner needs it,
    since TouchDesigner does not make the DAT again.
  - A design that leaves a stage empty itself (`"computedat": {"value": ""}`) although the operator
    runs it is refused by both tools where TouchDesigner shows an error, and warned of where it
    shows a warning or, on a GLSL POP, nothing at all. `td_validate` said nothing.
  - Both tools warn of a shader the design gives that does not run, because it leaves out the menu
    that would run it: a compute shader beside a pixel shader without `mode`, and a primitive or
    vertex shader of a GLSL Copy POP without `primcomputemethod` or `vertcomputemethod`. Such a
    build looked right and ran another shader.
- **Docked DATs are placed the same way live and in an offline build** (ticket 337;
  MCP API 1.28.0). An operator's docked DATs lie in one row under it: first the shader
  that runs, then the other ones TouchDesigner shows (shaders and scripts before an Info DAT),
  hidden ones last. That is TouchDesigner's own order with three differences: it leaves the
  compute DAT last in Mode Compute, and it puts the Info DAT of a GLSL Copy POP and the callbacks
  DAT of an Engine COMP to the left of the operator, where ours stand in the row. A build put the
  hidden compute DAT of a GLSL TOP straight under it and the pixel DAT 160 to the right, and a
  GLSL MAT started with its Info DAT.
  - *One rule.* `core/node_layout.py` (`dock_rank`, `docked_places`), and the same in the
    webserver component for `create_td_node` with a position and `place()` in a script. It goes
    by what a DAT is, not by the order TouchDesigner lists the DATs in, so a built operator
    and one made live end with the same DAT in the same place.
  - *No DAT on its own operator.* The DATs of a component made in TouchDesigner are 160 x 130;
    placed 120 below it, the first DAT of a GLSL COMP or an Engine COMP lay 10 units over it.
  - *The overlap advice names the distance* that clears two operators, read from the tiles:
    "'glsl2' 480 to the right of 'glsl1'". `td_validate`, the build and
    `capture_network_layout` say the same. Nothing is moved for you. The steps clear a row in
    one round and keep its order: an operator between two others moves too, those further right
    make room first, and a row of more than six operators gets one distance for all of it.
  - *The answer of `create_td_node`* lists the docked DATs with their places, and from which
    `nodeX` the next operator is clear of them. With an older component the client says that
    its DATs stand by the older rule, and the overlap advice no longer promises that `place()`
    clears the DATs of a GLSL COMP or an Engine COMP there.
  - *No empty place* for a docked DAT that is not there, as where a design points an operator at
    a shader DAT of its own (`pixeldat`).
- **A built DAT holds its text and is linked to its file, both** (ticket 336; behaviour change,
  owner ruling of 26 December 2026, which corrects how ticket 72 below was read). In every
  build, `.toe` and `.tox`, a shader, script or table DAT that the builder makes, and a Text,
  Table or Execute DAT with a `"file"`, has its text inside and is linked to a file beside the
  project, by relative path with sync on. The project opens without the files, on the text
  inside. Where a file is there TouchDesigner follows it, and **the file wins over the text
  inside, also when it is older or empty**. Read in 2025.33550: without its file such a DAT
  shows the warning "File not found for sync", no error, and an edit of the DAT writes the file.
  **To get one file and no links, put `"standalone": true` in the design.** `"standalone":
  false` links as before, and now has the text inside too.
  - `files_needed` lists the files and says that the built file opens without them.
  - In a `.tox`, the files the builder names itself are under the component's name
    (`shaders/<component>/<op>_pixel.glsl`): TouchDesigner looks for them beside the project that
    loads the component, and two components with a `glsl1` would otherwise show one shader. Copy
    the folder there before you load it: TouchDesigner follows a file that comes later for certain
    only after the project is saved and opened again (read in 2025.33550). Two components of one name still meet in that folder. **A `"file"` the
    design names keeps its path**, so every component that names `shaders/sim.glsl` has that one
    file; the answer of a `.tox` says so.
  - A DAT with a `"file"` is synced also without `"sync": true`; `"sync": false` stops it: the
    project then opens with the text inside it. With no text in the design either, the DAT loads
    the file once, on opening, and shows an error where the file is missing. `files_needed` says
    which of the two it is. `loadonstart` is otherwise written only as the design gives it: beside
    sync it does nothing.
  - `p.toe` and `p.tox` in one folder are one project and share the files both link. A build that
    puts another text in one now names the other built file, which shows that text from then on.
  - A helper DAT that holds only its default text gets no file and no link, in any build, also
    with `"standalone": false` (owner ruling): a design with no text of its own writes no
    folder. A text that differs from the default only in line ends, or in white space at the end
    of a line or of the text, is the default text.
  - No build takes a text from a file the design does not name. Where such a helper has a file
    in the output folder, from an earlier build or edited by hand, the file is left in place and
    `warnings` names it. A build with `"standalone": false` used to link it.
  - No build writes an empty file any more. A `"file"` that is not there, with no text in the
    design, keeps its link, and `warnings` says that the DAT is empty. Where the file is there,
    `warnings` says that the DAT has its text from it.
  - Both tools refuse a `"file"` with the name of a Windows device (`NUL`, `aux/a.txt`,
    `com1.glsl`) in one sentence; the build ended in a Python error.
  - A rebuild that writes over a file edited by hand keeps a copy under `Backup/` and says so,
    as a linked build did.
  - Two DATs with two texts for one `"file"`, and a `.tsv` for cells with a tab or a line end,
    are now refused in a default build too, with what works. A table the builder names itself
    gets a `.csv` in that case.
  - With `"standalone": true`, `td_validate` now names each `"file"` that is not linked, in the
    build's words.
- **`multiply` and `difference` stay what they are** (ticket 320; a fix in built files). The
  builder's table of menu words turned `"operand": "multiply"` into `mult` and `difference`
  into `diff`, on the eight TOPs with that parameter (Circle, Composite, Constant, Edge, Layer
  Mix, Ramp, Rectangle and Text TOP). Neither is a word of the menu, and the answer listed the
  change as an adjustment. Now both are written as given; `mult`, `diff`, `max` and `min`
  become the menu's `multiply`, `difference`, `maximum` and `minimum`. A test asks the whole
  table about every word the knowledge base lists: no other right word was changed.
- **A written list for cutting a release** (ticket 322). `docs/RELEASING.md` takes `main`
  from ready to a public, proven beta in 18 steps, each with what must be true before it, what
  to run and how to see that it worked: every place a version number lives, the knowledge base
  built, checked (also for values of the computer it was built on) and published before the
  tag, the agent capture with its spend cap and what green means, the live lists and an
  install from nothing in place of the manual live suites for 0.3.0, the tag, the release page
  and how to go back. It names what is the owner's alone and what is never done: no
  force-push, no moved or reused tag, no deleted release. `eval/agent_eval/README.md` points
  to it, and its release rule says what holds for 0.3.0.
- **The release list after the pull requests it waited for** (ticket 322; docs only).
  `docs/RELEASING.md` no longer waits for the search files and `--version`, the scan for values
  of the computer a knowledge base was built on, or the switches for the two search weights:
  all are on `main`. The weights stay at 3 unless the trial on the built knowledge base
  confirms 5. The list now asks for the commit a knowledge base is built from, and for that
  commit to hold the vector index saved whole and its search setting (`ef_search` 1000). A
  knowledge base built before `main` was ready serves only when nothing the build reads
  changed after that commit.
- **The server says which knowledge base is really there, and what to do when it does not
  match** (ticket 313). `KB/manifest.json` comes with the code, the large files with the
  download: after a `git pull` alone the manifest names the new release, and the server
  called the old files a match. It now asks the download's receipt. A mismatch carries one
  sentence that says what to renew (`compat.what_to_do` in `get_server_info`, and the
  warning at the start). A number with a suffix (`0.3.0-beta.1`) counts as the number before
  it; it read as "unknown". One with a part of thousands of digits is "unknown" and no longer
  stops the start. The advised command renews a KB built on this computer too, in one step.
  A test holds the numbers this repository ships together: server,
  package, `KB/manifest.json` and `scripts/vector_db_release.json`.
- **`hybrid_search` answers in a short form by default** (ticket 324). Measured over 171
  questions with five results, the answer was 29.8 KB in the middle, and 106 of them were
  over the 24 KB at which a client cuts. Half of the bytes were the first twelve parameter
  records of each hit's operator, a quarter the sample examples.
  - *The short form.* Each hit keeps its text, its score and its operator's true parameter
    count. The parameter names of an operator stand on its first hit; a later hit of the
    same operator says where they are (`parameter_names_in_result`). A relationship's
    sample examples become their count (`examples_omitted`). `_short_form` names the calls
    that give the rest: `get_parameter_detail`, `get_operator_info`,
    `find_operator_examples`.
  - *The long form is there on request:* `compact=false`. An agent or script that read
    the twelve records from the default answer must now pass it. It gives as many records
    and examples as fit in 24 KB (below).
  - *The server's limit for this tool is 24 KB, the client's* (was 64 KB, which never
    protected an answer; `TD_HYBRID_SEARCH_MAX_BYTES` sets another). A long answer over it
    loses the parameter records of its last hits first, and only as many as it takes, so
    the first hits keep theirs; then its sample examples. If it is still over, the caller
    gets the short form of the same answer, which says so: the long form never holds less
    than the default answer. The size is measured as the answer is sent.
  - *What an answer over the limit loses, in order* (either form): the sample examples,
    and only then the values of the common parameters (both went together), and last the
    texts beyond 280 characters. The note then names `find_operator_examples`, and a
    smaller `n_results` for whole texts.
  - *`operators.json` is parsed once at the start.* The search's router took the 38 MB
    apart a second time; it now gets name, class and family of each operator from the
    graph that has read the file.
- **Search: a parameter page that repeats on several operators is shown once** (ticket 324).
  - *Copies once.* 1,077 of 2,827 parameter pages are a copy of another operator's page
    but for the operator's name (the "Common" page, for example), and one page could fill
    8 of 10 results. The best ranked one stays. Its metadata says on how many other
    operators the page stands (`also_on_operators`) and names up to three of them
    (`also_on`). Two pages count as one only if they also hold the same parameter codes:
    the Layout page of Parameter COMP reads like Container COMP's and has two codes more,
    so those stay two results. `RS_USE_COPY_DEDUP=0` turns this off, and so does
    `RS_USE_DEDUP=0`, which now turns off every removal of duplicates.
  - *One score reads lower and the search is not worse.* nDCG@10 of
    `eval/param_unnamed_queries.jsonl` falls from 0.5914 to 0.5274 on the fourth build of
    0.3.0, with recall@5 and the first-place score unchanged. That set counted every copy
    of one page as a further right answer; shown once, a list holds fewer of them.
  - *Two ranking weights can be set for a gate run and are not changed.*
    `RS_OP_PARAM_BOOST` (the page of the operator a question names) and
    `RS_CONCEPT_DEMOTE` (concept entries) both stay at 3. They are tried at 5 on the gate
    of the next knowledge base: a re-score over stored candidates gave the gate's
    parameter first-place score 0.958 -> 1.000 and held-out palette 0.792 -> 0.833 with no
    question lower. The constants are raised only if that gate confirms it.
- **The search starts about 3 s sooner** (ticket 324). The embedding model is loaded from
  the local cache first (0.2 s against 3.3 s); before, each start asked the network. A
  fresh install still downloads it once.
- **Every operator made for two families takes its source from a wire** (ticket 286). Seven
  did (SOP to CHOP, CHOP to TOP ...). The wire into the other nine was refused: CHOP, SOP,
  TOP and DAT to POP, DAT to SOP, and POP to CHOP, SOP, TOP and DAT. The build turns it into
  `chop`, `sop`, `input0top`, `pointsdat` or `pop`, in a `.toe` and a `.tox`, at every level,
  and `td_validate` says the same. All sixteen stand in one table
  (`conversion_operator_params` of `td_network_building.yaml`, with
  `input_limits.CONVERSION_DEFAULTS` behind it).
  - DAT to POP, DAT to SOP and TOP to POP read several sources. The wire sets the first of
    them, and not when another parameter names its source already: a table wired in and named
    in `primsdat` is not written as the table of the points too.
  - What holds for the seven holds for the nine: a wire and a parameter that name two
    operators, a second wire and a wire from the operator's own family are refused (a DAT to
    SOP takes a SOP as its own input), and `td_validate` warns of one without a source.
  - Read in TouchDesigner 2025.33550: eight of the nine hold what their source holds. A DAT to
    SOP needs two tables. With points alone it is empty, with an error, because its `build`
    starts at `dat`, the table of primitives; with primitives alone it is empty without one.
    `td_validate` and the build both warn, also in the `"parent"` form, and name `pointsdat`,
    or `primsdat` and `build`. A `build` other than `dat` was not read: the help page has it.
- **The parameter writer's steps are engine modules that a check of a design can read**
  (ticket 104, menu check slice 2; a move: no built file and no `td_validate` answer
  changes, and nothing judges a value yet). A check of a design's menu values (tickets 106
  and 107) must judge a value if and only if the build writes it as a menu value. That
  holds only when both run the same code, so the steps left the builder as they were:
  - `MCP/engine/core/param_values.py`: how one value is read (plain, `{"value": ...}`,
    `{"expr": ...}`, td_convert's form) and when a plain text is taken for an expression.
  - `MCP/engine/core/param_names.py`: the name a parameter is written under (the alias
    table, the KB's names and labels, the sibling rule), and the two rules that take names
    out of a DAT's and a list operator's parameters. `param_name_resolver.py` keeps its
    public names and asks this module; the KB is still parsed once.
  - `MCP/engine/core/menu_values.py`: the walk `_param_lines` held (which parameters leave
    as a resolution, a vector or a numbered list, which name is left out, which run on an
    expression), and `menu_step(node, parts)`: every (name as given, name as written,
    value) that reaches the menu step.
  - `design_parts.writer_params(node, parts)`: the dictionary the writer gets for a node.
    Out of it are what the build writes another way: every parameter of a palette
    component, `subcompname` of an external component, a DAT's file link, a component's
    custom values, list items, and a GLSL TOP's shader links. In it are the values the build
    sets itself (`attribscope` on a SOP to CHOP, `outputattrs` on a GLSL POP). All four
    calls of `_param_lines` take their dictionary from it. It follows ticket 160: a shader
    link the design leaves empty is one the build writes also when the design's own DAT of
    the helper's name stands before the operator.
  - `resolve_menu_value` and both value maps are untouched.
  - Proof: 6,196 designs (`scripts/design_corpus`, 39 of them new and hand-written
    for this move) snapshotted before and after: no built file, no warning and no
    `td_validate` answer differs. Over the same designs a test watches `resolve_menu_value`
    in both builders: 25,325 nodes, 53,508 values, each one yielded by `menu_step`
    under the same name and in the same order. The 38 values a check of the design alone
    does not see are the sources a build gives a conversion operator from its first wire,
    each an expression.
- **A Button or Slider COMP keeps its own `clone` and `externaltox`** (ticket 319). A new one
  starts with `enablecloning` and `enableexternaltox` off. With a knowledge base that records
  what a new operator starts with, the build wrote both also beside a `clone` or an
  `externaltox` the design gives, and the component would have opened empty. No published
  knowledge base has those values yet; the next one does. The switch is now left out there, so
  it is on. A component without either starts as a new one does, and a switch the design sets
  is kept as given.
- **The engine reads the KB's operator list once** (ticket 178; no table and no answer
  changes). Four modules take a table of their own out of `KB/operators.json` (36 MB): the
  operator registry, the grounding check of `td_validate`, the index of build tokens and
  the index of input limits. Each parsed the whole file for it, and every further registry
  and grounding check parsed it again: twice when the server starts, twice more at the
  first design, and some 400 times in one run of the tests.
  - `MCP/engine/core/kb_operators.py` reads the list once for a process and keeps the texts
    the four need, a tenth of the file, as tuples that no reader can change. The parsed
    file is let go as before. A file that changed on disk is read again.
  - A process needs 1.7 s of processor time for the four tables instead of 6.9 s, and
    0.2 s for a further checker instead of 3.2 s (measured on a busy computer).
  - The whole parsed file, which the parameter names come from (`param_names.load_kb`),
    is still a reading of its own.
  - Proof: the four tables of the KB in use (669 operators, 21,400 parameters) before and
    after, with every text and in the same order, are the same byte for byte.
- **A question about an operator goes through the operators of the example graph, not
  through all it holds** (ticket 178; no answer changes). The graph has 39,667 nodes: 1,032
  operators, 1,373 examples and, for the most part, the parameters of the examples'
  operators. `get_operator_info` and `find_operator_examples` went through all of them, some
  questions three times. `EnhancedGraphQuery` now sorts them by type at the first question,
  and again when the graph is another one or has grown.
  - On a busy computer the graph's part of such a question takes 4 to 6 ms instead of 13 to
    20 ms.
  - Proof: 11,273 questions over the graph in use, with 2,900 spellings that cover every
    operator in it, give the same answers before and after.
- **A design may give a parameter value as `{"raw": X}`: X is written as it is** (ticket 105,
  menu check slice 3). No map, no repair and no judgement touches X, and it is never taken
  for an expression; the parameter's name is resolved like any other. The build names every
  parameter given this way in one entry of `warnings`: "Written unchecked, as asked:
  lfo1.wavetype, comp1.operand." (in the design's order; after 8, ", and 5 more"). Until now
  the build stopped on the form while `td_validate` called the design valid.
  - X is one text or one number. A truth value, a list, an object, or `raw` beside another
    key is refused before anything is written, by `td_validate` and the build with the same
    sentence, which shows the form.
  - Defined once, in `MCP/engine/core/param_values.py` (`is_raw`, `plain`, `raw_problem`).
    Every reader of a value asks it: the writer, a component's custom values, the order of
    In and Out operators, the points and layers of a list operator, the DAT a link names, the
    checks of wires and layouts, and the schema stage of `td_validate`.
  - A value for a component's own menu may be a word that menu lacks: it is written into
    the file as given. After loading, TouchDesigner 2025.33550 shows the menu's first entry
    and a warning on the component (read on 24 December 2026), and set by script such a menu
    falls to its first entry too (ticket 159).
  - `td_convert` keeps the form. A component of a list may use it.
- **A plain text is an expression when Python reads all of it** (ticket 259). Which texts
  were expressions was decided by eleven words anywhere in a text (`op(`, `me.`,
  `absTime.` ...). So `"text": "Trust me. It works"` became Python (an error and a black
  picture), `"file": "assets/for me.mov"` an expression too (and the answer said no file is
  linked), while `1/op('lfo1')['chan1']`, `math.pi` or `1/20` on a number stayed a text that
  the parameter reads as 0. Neither tool said a word.
  - A text is an expression when one of the words stands in it and Python reads it whole
    (`param_values.text_kind`; nothing is run). On a parameter the KB calls a number
    (float or int) it is one also when it is no number but Python that uses a name
    TouchDesigner gives an expression (`me`, `op`, `absTime`, `math` and the others its
    `td` module holds or imports) or is numbers and operators alone (`1/20`, `0x10`):
    `"image.jpg"`, `"a + b"` or `"chf('x')"` there is no expression. The number is asked
    of the field the text goes to: a group's first part (`"radius"` -> `radx`), the field of
    a counter (ticket 248), the item of a list operator (`pt3posx`), and for a later block
    of a sequence (`vec1valuex`, `const5value`) the field of block 0, which is all the KB
    lists. Measured by the offline
    hunt: of about 77,000 ordinary sentences the words take 650, and
    Python reads none of them; of the 2,389 expression lines in TouchDesigner's files the
    words find, Python reads every one.
  - Written as the text it is, with one warning from both tools in the same words: a text
    with one of the words that Python cannot read (a missing bracket), and a text on a
    number that is neither a number nor such an expression (`"period": "fast"`). Nothing
    is refused, and a parameter the KB gives no type is no number. The same holds for a
    value given under a group's name, for the items of a Line, Point or Primitive POP, and
    for the expression of a component's own parameter. A text too long to be shown whole is
    never printed shortened as the value to write: the sentence names the form.
    `{"value": "...", "mode": "constant"}` stays the way to say that a text is a text, and
    the designer's page names it.
  - An `=` in front of an expression (`"=op('lfo1')['chan1']"`, also under `expr`, and on a
    component's own parameter) is left out, and said. A `resolution` of two expressions is written as two, as a `t` list is;
    a text of a `t` list or of a numbered list (`fromrange`) is written as given, no longer in
    small letters.
  - The designer's page showed an expression as `{param: "...", mode: expression}`, which
    adds a line `mode 0 expression` (on a GLSL TOP the choice between pixel and compute
    shader). It now shows `{param: {"expr": "..."}}`.
  - Proof: both tools before and after on the 1,640 of 9,164 recorded designs in which a
    text may be read otherwise, those of the earlier runs, and 200 others drawn at random
    (1,841). 111 change, all of them generated but one. A line of the built file changes
    in four: three `resolution` lists of expressions and the recorded model design with
    `=`. The rest gain a sentence. None of the 200 changes, and no test, hand-written,
    agent or trace design.
- **`td_validate` reads a parameter value the way the build does** (ticket 166). At the top
  level of a design it refused every value written as an object under `params`,
  `{"expr": "me.digits"}` included, with a message that printed a piece of the schema. The
  build takes that form, and under `parameters` the same value was valid, as was an object
  no build reads.
  - Each form the build reads is valid under both keys: the plain value, `{"expr"}`,
    `{"expression"}`, `{"value"}` with or without `"mode"`, `{"raw"}`, and a list of them.
  - An object no build reads (`{"x": 1}`, `{"value": None}`) is refused under both keys and
    at any depth, by `td_validate` and the build with one sentence, before anything is
    written. Every such value of a design is named, not only the first.
  - Two objects the build wrote into the file as their own Python text: a component of
    `resolution` is now read like one of any other list (`[{"expr": "me.par.w"}, 32]`
    writes the expression), and an object in a list for a parameter the build does not
    split is refused with a sentence that says how to write it.
  - Unchanged: an unknown parameter name is reported under `params` at the top level only
    (the owner's ruling of 23 December 2026).
- **A value object says no more than a build reads** (ticket 253). The build read `value`
  and `expr` out of any object and passed over the rest, and so did `td_validate`: what
  stood under another key was lost without a word.
  - A bind, an export, and an expression that is no text are refused by both tools in one
    sentence that names them, under `params` and `parameters` and at any depth.
    `{"value": 3, "mode": "bind", "bindExpr": ...}` wrote `period 0 3`; the sentence says
    that a design cannot bind and gives the expression to write. `language` and `td_mode`, which `td_convert` writes, stay read as before. A key
    given alone (`{"bind": ...}`, `{"val": 3}`) is named too; an object of a vector's
    components alone (`{"x": 1}`) keeps the sentence of a value that holds nothing.
  - Two different expressions for one parameter, in one object or as the design's
    `"expressions"` beside an object with its own, are written as before, the first, and
    both tools now warn that the second is in no file. A warning, not a refusal: 22 review
    designs give them and built.
  - Any other key no build reads, or a mode other than constant and expression, beside a
    value or an expression a build reads (`{"value": 3, "note": "x"}`, `"mode": 0`) is
    written as before, `period 0 3`, and both tools warn in one sentence
    (`param_values.object_warning`): what is left out, and the object without it,
    `{"period": 3}`. So it is in a list's component, a `resolution`, and an item of a list
    operator (`pt0posx`). An object with nothing a build reads (`{"note": "x"}`) is refused
    as before.
  - A block given as an object (`"const0": {"name": "speed", "value": 0.5}`, which wrote
    `const0 0 0.5`) is refused with the block's fields as the KB lists them,
    `"const0name": "speed", "const0value": 0.5`, and no longer with the advice to write a
    list. A list goes over the components (`"vec0valuex": 1, "vec0valuey": 2`), and so do
    `x` and `y`, and components by name (`"value": {"x": 1}`); a key no field takes is
    named. A later block (`vec1`, `const5`) gets block 0's fields renumbered, the only ones
    the KB lists. Each example, followed as printed, is valid and builds every value; a
    block with no value a field takes gets no example.
  - A list for a parameter that takes one menu word or one text of operator names, where
    the build writes it as the Python text `"['over']"`, is warned of by both tools in one
    sentence (the owner's ruling of 24 December: only warn). The build goes ahead. The
    sentence says what the file holds and gives the form to write, `{"operand": "over"}`;
    followed, it is said no more. Several names in one text only where the KB says the
    parameter takes several (#337's `MenuIndex.takes_several`); a Select TOP's `top` takes
    one operator, in #337's words. The builder's own warning for a list written as text
    (`list_left_as_text`, #337) is silent where this one is said. Names the build writes
    as one text (`"chops": ["a", "b"]` -> `"a b"`, #337) are right and get no sentence. A
    list with `null` or an object in it is written by no build and stays refused, as on
    `main`; its sentence now gives the form the parameter takes.
    `"operand": ["over"]` ended the build in an internal error.
  - `td_validate` no longer ends in a Python error on an operator whose parameters are named
    like the keys of a value object (an Examine DAT's `"params": {"expression": ...}`), and
    the schema it prints offers the modes `constant` and `expression` only.
- **`null` and short lists in a design get one answer from `td_validate` and the build**
  (ticket 207). `td_validate` called these designs valid; the build ended on them with an
  internal error, or wrote the word `None` into the file.
  - `null` for a parameter is refused in the sentence `{"value": null}` has, since both say
    that no value was given: under `parameters` and `params`, at any depth, for a file, a
    menu or a toggle, and for one entry of a list (`"t": [1, null, 0]` names `ty`). A
    component's own parameters refused it already, in their own words.
  - A `resolution` list with fewer than two numbers is refused with a sentence that asks
    for the width and the height.
  - `"operators"`, `"containers"` or `"connections"` given as `null` is a list the design
    does not give: beside another list it is nothing, and the design is built. A design
    that gives no list at all is refused as before, and the sentence shows the `null`.
  - A `palette` key at the top of a design is refused by `td_validate` in the build's
    sentence; also when it stands inside or beside `network_design`.
- **Four more values in a design that passed as something else** (ticket 213).
  `td_validate` called these designs valid; the build wrote something they did not say, or
  ended with an internal error. Both tools now give one answer, at any depth.
  - `null` or an empty text given as an expression (`"expressions": {"period": null}`, or
    an entry of a list of expressions) wrote `period 0`. It says that no expression is
    given: a value the design gives for that parameter stands, and with none the parameter
    is refused by name.
  - A list with fewer than two values for a parameter of several fields (`"t": [5]`,
    `"t": []`) was written as text under the group's name. It is refused with the number of
    values it needs and the names of the fields; so is an empty list for `fromrange` and
    the other numbered parameters. Two values stay valid: `t` of a Transform TOP has two.
  - An entry among the operators or containers that is no object (`"operators": [null]`)
    is refused by its place, `operators[0].operators[1]`, in one sentence, before a file is
    written.
  - A Table DAT cell given as `null` is an empty cell; it was written as the word `None`.
    `null` in the place of a row is an empty row.
- **A value the build has no place for is not lost without a word** (ticket 242, findings 89
  and 90 of the review of 23 December 2026). `td_validate` called these designs valid, and
  the build left the value out or ended in a Python error. Both tools give one answer now.
  - A list with more values than the parameter has fields on any operator (`"t": [1, 2, 3, 4]`,
    `"resolution": [100, 200, 3]`) lost the rest. It is refused, as a list with too few is,
    with the names of the fields this operator has and the values left over.
  - A list with more values than this operator has fields (`"fromrange": [0, 1, 2]` on a
    Math CHOP, `"t": [1, 2, 3]` on a Transform TOP) is built as before, and both tools name
    the values left over in a warning. Only the knowledge base knows this number, and its
    lists of parameters do not refuse a design yet.
  - A list is split into the same names on every operator: `size` into `sizex`, `sizey`,
    `sizez`, also on a Blur TOP, whose one field is `size`, and on a Plane POP, which has
    `sizeu` and `sizev`. Where the knowledge base lists none of the names for the operator,
    both tools now say so in one warning, with the place it has for the values
    (`{"sizeu": 1, "sizev": 2}`). The files are the same as before. Nothing is said where the
    knowledge base is known to be behind TouchDesigner: eight operators whose record lacks a
    page (Constraint, Handle, Select, Ambient and Environment Light, Shared Mem In and Out
    COMP, Point File In POP), the old names `sizex` and `sizey` of a Rectangle POP, and the
    operators whose record says nothing of any field (SVG TOP).
  - The fourth value of a colour was written as `colora` or `bgcolora` on operators that do
    not have it, so it set nothing (`"color": [1, 0, 0, 0.5]` on a Constant TOP). It goes into
    the operator's own `alpha` (Constant TOP; Constant, Point Sprite and Wireframe MAT) or
    `bgalpha` (Text, Circle and Rectangle TOP, Container COMP and the other panels).
  - A number, `true` or an object as a text (`"text": 5` on a Text DAT,
    `"pixel_shader": 5` on a GLSL TOP) left the DAT empty, or ended the build with
    "AttributeError: 'int' object has no attribute 'encode'". It is refused in every field a
    text is read from, in the sentence a list gets there, and also on an operator that has no
    DAT for a text. Write it as a string: `"text": "5"`. `false` says that there is no text
    and stays valid.
- **A TOP that is given a size gets that size** (ticket 214). `"resolution": [64, 32]` wrote
  the two numbers and left the Output Resolution menu at "Use Input". Behind a 16 x 16 input
  the TOP then came out 16 x 16 (read on 2025.33550), and neither tool said a word.
  - Both numbers and no `outputresolution`: the build writes the menu as `custom`, for
    `resolution` and for `resolutionw` with `resolutionh`, at every depth, in a `.toe` and a
    `.tox`, from the tool and the command line. Every TOP that has the menu gets it, but for
    the three whose menu is `custom` in a new file anyway (Render, Render Simple and NVIDIA
    Flex TOP) and the fifteen below. A size given in two spellings (ticket 211) is
    one size, the last. The size of a TOP without an input does not change.
  - An `outputresolution` the design gives stays. Where it leaves the numbers unused (`useinput`
    or a fraction or multiple of the input with a wire on the TOP's first input, or the parent
    panel's size), `td_validate` and the build say so in one and the same warning.
  - What works another way was read in TouchDesigner (ticket 220, 93 of the 147 TOPs with the
    menu; the sizes of 52 built TOPs of 21 types read on 24 December). Fifteen have no size of
    their own, whatever the menu says (Null, In, Out, Script, Analyze TOP and others): no menu
    is written and the warning says it. A Movie File In, Point File In, Point File Select,
    Select, Cache Select, CHOP to and OP Viewer TOP leave the numbers unused without a wire
    too. So does a wire on the second input alone of a TOP that takes any number (Composite,
    Switch TOP): TouchDesigner puts it on the first. A Render TOP never does, so nothing is
    said there.
  - One number without the menu stays as given: the other would be the 256 a file starts with,
    which no design asked for. With a wire into the TOP it counts for nothing, and both tools
    say so. The count behind it: in 2,498 recorded designs 25 TOPs give a size without the
    menu, 24 of them both numbers; in 213 of TouchDesigner's own example files 743 TOPs hold
    a size, none of them one number alone.
  - Ticket 290: a list in an object, `"resolution": {"value": [64, 32]}`, is that size too. A
    text, one number or an expression for `resolution` (`"64x32"`, `512`) is refused with the
    two names to give it by: it was written as a line for a parameter no TOP has. (The ZED SOP
    and the ZED POP have a `resolution`, one number, and keep it.) The warning names the place
    of the TOP (`c/l1`), and says the same thing once for all the TOPs it holds for.
  - A design made out of a file builds what the file meant (ticket 290). A file leaves out a
    menu that stands at its default, so its TOP with two numbers and no menu has its input's
    size; the design read from it now says `outputresolution` `useinput`, where the build took
    the two numbers for a wish and wrote `custom`. In 213 of TouchDesigner's own
    example files 480 TOPs hold their size so, 10 of them behind a wire. A design somebody
    wrote is not changed on the way through `td_convert`.
  - Written once, in `MCP/engine/core/menu_values.py` (`with_size_menu`, `size_findings`,
    `with_menu_of_a_file`).
- **An operator that turns in one plane gets its one angle** (ticket 291). `"rotate": [0, 0, 45]`
  on a Transform TOP wrote `rx`, `ry` and `rz`. TouchDesigner 2025.33550 opens a window
  "Backwards Compatibility Issue" for the first two; loaded by a script, the file stopped the
  live connection until somebody clicked OK. Both tools had called the design good.
  - A list for `rotate` or `r` gives its third value, the turn seen from the front, to the one
    angle: `rotate 0 45`. `rz`, `rotatez` and a single `r` (on a Composite TOP a single
    `rotate`) are that angle too, with a value, an expression or such a list. Given under two of
    these names it is written once, the last, and both tools name it. A list of one value is the
    angle; it was refused. A list no angle can be read from, `[0, 0, [45]]`, is refused.
  - A turn round x or y has no place there. In a list an angle other than 0 is named, by its own
    name (`rx`, `ry`, `rotatex`, `rotatey`) it is left out and named, in the same words by
    `td_validate` and the build. Under `params` these names are no unknown ones any more.
  - It holds for the 19 operators the knowledge base lists with one angle (Circle, Rectangle,
    Mirror, Layout, Composite, Over TOP and others), where the three lines set nothing. The
    parameters of TouchDesigner 2025.33550 say the same 19. For the Transform TOP it holds
    without a knowledge base too.
  - `MCP/engine/core/one_plane.py` holds the rule. The how-to skill names the window beside the
    other one a loaded file can open.
  - Proof: of 9,584 stored designs three change, each a Transform TOP that gets `rotate`.
- **A component's extension is written as the text it is** (ticket 246). `"ext0object":
  "op('./MyExt').module.MyExt(me)"`, the form the guide pages give, was taken for an expression
  because of the `op(` in it and written in expression mode. TouchDesigner runs the text of
  this parameter itself; from such an expression the component comes up without its extension,
  and `errors()` and `warnings()` stay empty (read on 2025.33550, with the plain text beside
  it, which works). Neither tool said a word.
  - `ext<n>object`, and `extension<n>` as older files name it, are now written as plain text, at
    every depth, in a `containers` entry and in the `"parent"` form, under `parameters` and
    `params`, given by name or by the label `Object`, in a `.toe` and a `.tox`.
  - An expression asked for by name (`{"expr": ...}`) is written as asked. When it gives the
    extension object itself, `td_validate` (`EXTENSION_AS_EXPRESSION`, stage `td_rules`) and
    the build warn in one and the same sentence, which gives the text to write instead. An
    expression that gives the text (`op('./code').text`) works, and nothing is said.
  - Written once, in `MCP/engine/core/param_values.py` (`is_extension`, which `is_expression`
    asks); the sentence is `extension_findings` in `menu_values.py`. `python.md` says in one
    line how a design gives an extension.
- **A shader gets the text and the numbers its design gives** (tickets 268, 272 and 276;
  behaviour change). Three rules, each in one place that `td_validate` and both builders ask:
  - *One set of uniforms* (`core/glsl_uniforms.settle`). `uniforms`, the parameters
    `vec0name`, `vec0valuex` ... and `expressions` describe the same thing. An expression or a
    value given under a uniform's name reached no uniform: a line `uTime` that TouchDesigner
    drops. It now stands in that uniform's block, named under `adjusted`. A uniform took block
    0 also when the design's own `vec0name` was there and wrote over it; it takes the block
    that has its name, else the first without one. A value given beside `uniforms` counts, and
    a warning names both places when another one is lost. A real parameter of the operator
    (`npasses`) stays that parameter.
  - *A text in the wrong place is refused with the right one* (`core/design_parts.py`). A
    compute shader in `shader` of a GLSL TOP went into the pixel DAT, and an example ran; the
    name of a file (`"shader": "shaders/a.frag"`) became the shader. `"uniforms"` under
    `"parameters"` is sent beside `"name"`.
  - *A GLSL TOP with nothing but a compute shader runs it* (`compute_alone`): the build writes
    `mode` as `compute` and says so under `adjusted`. A design that sets `mode`, or brings a
    pixel or a vertex shader, stays as it is. A `pixeldat` that only says the helper's own
    name (`g1_pixel`), with no such DAT in the design, brings none.
  - With a `type`, one number fills a uniform's vector, as `vec3(1.0)` does in GLSL; two of
    three numbers, or one expression for three, are refused like four. A `null` in a list of
    expressions is a component that stays a number, also at the end of the list.
  - `pixeldat` given as a plain `op('frag')` beside `uniforms` is an expression, as it already
    was without them.
  - The advice fits what was given: the name of a TOP goes to a wire (GLSL TOP) or to
    `sampler0name` (GLSL POP), not to `expr`; for a CHOP there is an expression for its first
    channel; an operator without uniforms is told so. One
    expression for a list (`"t": [1, 2, 3]` beside `"expressions": {"t": ...}`) is no longer
    lost without a word, and a layer's `lay0opacity` is no longer called unknown to
    TouchDesigner: the build does not know its name.
- **Expert prompts send a design or a shader to another expert only where the skill's
  table does** (ticket 152, from ticket 148; prompt text and two tests, no tool changes).
  Since ticket 148 the skill fetches `network_builder` "before building ten or more ops"
  and `td_glsl_expert` for a new GLSL POP or compute shader or a question `glsl.md` does
  not answer, not for a small pixel shader. Three places in the prompts said otherwise and
  win once a prompt is loaded; they now say what the rows say. In
  `Agents/experts/td_designer/build.md` the GLSL rule no longer loads the GLSL expert for
  every request that has a word such as `shader`: a small pixel shader starts from the
  `glsl_templates` the designer already receives or from a KB example. Its build rule is
  now "every design is validated and ends in a `td_build_project` call", with
  `network_builder` from ten operators and the designer itself building a smaller one; the
  two sentences that gave `docs/NON_NEGOTIABLES.md` as the source for "every design goes
  to `network_builder`" are corrected, since that file names `td_validate` and
  `td_build_project` and no expert. In `Agents/experts/network_builder/build.md` the check
  "reject a design whose GLSL did not come from the GLSL expert" becomes: a GLSL POP or
  compute shader is checked against the GLSL expert's rules, and a small pixel shader is
  not rejected for where it came from. Two more lines said the same and are reworded: the
  output line of `td_designer/plan.md` and the hand-off line of `ui_expert/build.md`.
  `tests/unit/test_expert_prompts_fit_the_skill_rows.py` holds each place against the two
  rows, reading the number and the GLSL condition from `SKILL.md`. No model run has
  compared the two wordings: nothing is claimed about cost or quality. The part counts of
  every expert's prompt are unchanged (`td_designer` build 5, `network_builder` build 4).
  One sentence of the designer's prompt was wrong about the build and is corrected with
  it: a `table_data` key that names no operator does not leave the table empty. Since
  ticket 78 such a design is refused and no file is written, and since ticket 88
  `td_validate` reads the rows of its own `table_data` argument the same way. The prompt
  now quotes the sentence both tools give for its own WRONG example;
  `tests/unit/test_designer_prompt_table_data_key.py` reads that example out of the
  prompt, asks the engine, and holds the quote to the answer.
- **Expertise: every "checked live" sentence has a record** (ticket 132; guidance text and
  tests only). Run on TouchDesigner 2025.33550 in a scratch container and recorded in the
  pull request:
  - `td_glsl.yaml`: the GLSL-003 and GLSL-005 good examples are now whole shaders, both
    compiled; the reserved-word lines give TouchDesigner's words; the `res` layout, read back
    from a pixel, says so instead of "verified live".
  - The GLSL expert's `build.md`: the claim that a page uniform declared again in a GLSL POP's
    source fails now holds for a sampler only (a `float` or `vec3` compiled); the aspect cell
    reads `res.z/res.w` and the resolution cell `res.zw`; the data-family heading says which
    build it was seen on; the checklist names `TDOutputSwizzle()`, so part 1 of the build
    prompt holds every fact a GLSL TOP shader must not miss.
  - `td_parameters.yaml`: the wrong names say how they were read; `resolution` is only a
    parameter group.
  - The render pattern's camera stands at `tz 5`, where a new Camera COMP stands; at `tz -5`
    the render was empty.
  - The critic's `final_approval` passes at 0.75 with each criterion at 0.6, the numbers of its
    config (it said 0.95 and 0.9).
  - Ticket 57's corrections carry "seen on 2025.33550 only" marks.
  - New tests: PR 166's GLSL facts and ticket 132's, each held by its words; part 1 of the
    GLSL build prompt; no design pattern turns the camera away; the critic's pass marks for
    all three review types. No prompt part count changed.
- **How-to skill: a `.tox` that names a newer build, loaded by a script** (ticket 126, from
  ticket 100's measurement; guidance text only). Rule 3 in
  `Agents/td-builder-howto/live.md`, which holds the rule on dialogs a script opens, gains
  one bullet: in TouchDesigner 2025.33070 a script's `loadTox()` on a `.tox` whose file
  names build 2025.33550 stops inside `loadTox()` on a "File load version conflict" window,
  and nothing after that line runs until someone answers it. Before a script loads a `.tox`
  that came from somewhere else, the agent asks which TouchDesigner saved it, and has the
  user drag the file in when that is newer than the running one or not known.
  `errors-and-symptoms.md` gains one row (a live tool stops answering right after
  `loadTox()`) that points to the rule, and `docs/KNOWN_ISSUES.md` one row with the pair of
  builds and the limits of the measurement: one pair of builds, a script inside a project
  file and not a request through the live server, a `.tox` this project built with its
  build line set to the newer number. `SKILL.md` and `docs/NON_NEGOTIABLES.md` are not
  changed. `live.md` goes from 12,824 to 13,737 characters and `errors-and-symptoms.md`
  from 7,557 to 7,873, each under the 16,000 a file beside `SKILL.md` may hold.
- **A built file writes the parameters its build number would otherwise start elsewhere**
  (ticket 100; behaviour change for parameters a design leaves out). TouchDesigner fills a
  parameter a file leaves out the way the build named in the file's `.build` did, and every
  built `.toe` and `.tox` says `build 2025.31760`. TouchDesigner 2025.33550 then started 12
  parameters of 8 operators at that older build's value, not at the declared default. A
  design that sets one still wins. Now:
  - **7 are written with the declared default whenever the design leaves them out**:
    - Web Server DAT `minprotocol` `tls12` (was `tls10`);
    - Lag CHOP `snap` on (was off);
    - Extrude POP `axis` `z` (was `normal`);
    - SOP to POP `polygons` `fiveandmoretoclosedlinestrip` (was `ignore`);
    - Alembic In POP `indexunit` `seconds` (was `fraction`), `loadtype` `nextframe` (was
      `immediate`) and `sampleratemode` `filefps` (was `custom`).
  - **2, new in 2025.33550, are written only when the KB in use lists them on that
    operator**: Sphere POP `legacyorient` off (was on) and Point File In POP `splatformat`
    `auto` (was `none`). KB 0.2.2 describes 2025.33070 and does not list them, so with it
    there is no line. A user with a KB newer than their TouchDesigner gets a "Skipping
    unrecognized parameter" warning on each built Sphere POP and Point File In POP, the
    general price of a KB newer than the program.
  - **3 cannot be written**: Texture Map POP `outsidenearfaru`, `outsidenearfarv` and
    `outsidenearfarw` (declared -1) start at 0. Under the older number, 2025.33550 sets them
    to 0 after loading whatever the file says, a value the design gives included. A design
    that sets one gets one warning in the build's answer that TouchDesigner will not keep it
    from this file and that it has to be set after loading.

  The number itself stays 2025.31760, now written from one place for both builders. It is
  not raised to the KB's or the newest build: TouchDesigner 2025.33070 opens a file that
  says 2025.33550 only after a "File load version conflict" dialog ("Proceed with load?",
  OK or Cancel) that holds the load until someone answers it. A script's `loadTox()` of
  such a `.tox` stops on the same dialog. That dialog is why the number must never be
  newer than the TouchDesigner that opens the file. A comment at the number lists what
  to measure before it is ever raised.
- **The experts' texts give a menu's value as the menu's word** (ticket 223, first part;
  expertise data, a prompt and two skill lines; no KB build input). The DAT to CHOP pattern
  asked for whole numbers ("INTEGER REQUIRED", `output: 2`), against the first rule every
  session gets, and neither `td_validate` nor a build objects to one yet. Now it says
  `chanpercol`, `names`, `ignored`. Held against the KB's menu lists, more was wrong: the
  Math CHOP's `chanop=7` was called "normalize" (there is no such entry, number 7 is
  `max`) and its `match` had the two numbers swapped; the Composite TOP listed its words by
  number; `perlin` and `simplex` (Noise TOP), `rms` (Analyze CHOP), `ignore` and `mono` are
  no words of their menus. A Math CHOP has no clamp: that is the Limit CHOP. In the skill, a
  plain assignment in a script ends an expression (`errors-and-symptoms.md`), and a POP is
  read by its `points()`, not by a POP to CHOP (`live.md`). Tests:
  `tests/unit/test_guidance_menu_words.py`.
- **Every design the guidance prints builds as printed** (ticket 262; expert prompts, pattern
  files, two skill lines and the text of `td_build_project`). A model copies these examples.
  Some were refused by both tools: `toIndex` on a wire (it is `to_input`), wires to operators
  the example does not list, a component without its family, `"from": "glow/out2"` on a
  component with one output, `td_validate(network_json=...)`, `get_operator_info(operator=...)`,
  `find_operator_combination(query=...)`. The `"parent": "geo1"` form puts an operator inside
  in a `.tox` and beside it in a `.toe` (until ticket 97), so the pages list it
  in the component's own `operators`, which is right in both.
  Others built with SUCCESS and lost the setting without a word: `bgr`, `bgg`, `bgb` on a
  Container COMP (`bgcolorr`, `bgcolorg`, `bgcolorb`), `range1` on a Math CHOP, `rangex1` on a
  Slider COMP, `rchan` on a CHOP to TOP, `cutoff` on an Audio Filter CHOP. The Slider and the
  Button COMP were read as `op('slider1')['v1']` in 13 places; a component cannot be indexed,
  so it is `op('slider1').panel.u` now (`op('slider1/out1')` is no way out: a Slider COMP built
  offline has nothing inside). The beat detection level is the Trigger CHOP's `threshup`:
  a Beat CHOP has no `threshold`, and the Trigger CHOP's is a switch. The DAT to CHOP example
  for a table with headers in the first row lacked `output` and `firstcolumn`, and gave the
  channels `1`, `4`, `7` instead of `x`, `y`, `z`. The Feedback TOP takes the START of its
  chain as a wire and the END in `top`; one pattern file and a checklist asked for the end as a
  wire. Also corrected: wires between two components do work, docked helper DATs hold their
  text embedded, and a compute shader on a GLSL TOP goes in `compute_shader`, whatever `mode`
  says. State between two cooks of a Script operator is read with `me.storage['k']`: a read with
  `me.fetch('k')` makes the operator cook again. `td_network_patterns.yaml` is an input of the KB build, so its line reaches the KB with
  the next one. Tests: `tests/engine/test_guidance_examples.py` puts every printed design
  through `td_validate` and both kinds of build and compares the two files, and
  `test_guidance_menu_words.py` asks the KB for every parameter name.
  *Afterwards*: the test passed over three examples without a word (an operator with a short
  type and a `family`, a list of operators) and every block it could not take. It reads the
  three now, two of which named an operator they did not show and are whole now, and the blocks
  it passes over are a held list, as the ones called WRONG are. It also asks what the tools do
  not say: an `op('slider1')` the example does not hold, a Merge CHOP or an Out CHOP that gets
  nothing, a Select operator that names no source. The designer's output format has its slider
  now. The UI expert's two chains carried nothing: their widgets are palette ones (`sliderVert`,
  output `valueOut`) wired through to the Out CHOP, and the page says that a Slider or Button
  COMP is built with only what the design lists inside it and is read with a Panel CHOP or
  `op('fx1').panel.u`. The four designs in `td_glsl_templates.yaml` go through the tools too.
- **The Python expert's extension patterns** (ticket 120, the expertise half of ticket 46;
  expertise data only, no skill text, no KB build input). `Agents/expertise/td_python.yaml`
  gains what a live check on TouchDesigner 2025.33550 found about extensions and the KB
  does not already hold. *Promotion*: every capitalised member is promoted, attributes as
  well as methods; with the same name in two extensions the lower block wins; `ext.Name`
  searches upward. *State*: what `StorageManager` keeps across a re-init and a copy, that a
  `createProperty` value goes back to its start, that an expression follows a
  `tdu.Dependency`, and that a plain attribute read by an expression never updates.
  *Init*: the error on using an extension inside its own `__init__`, what `onInitTD` and
  `onDestroyTD` can do, where a method's exception goes, and how one class DAT imports
  another. The setup step no longer asks for a Re-Init pulse, which is not needed, and
  names the `mod` form that fails. The code pattern "State management" is removed: it kept
  state on `self`, which every re-init empties. The file goes from 13,491 to 15,230
  characters, under the 16,000 at which the expert loader cuts a file, so it still arrives
  whole; the Python expert's build prompt stays two parts.
- **How-to skill: the Python lines that waited for the split** (ticket 120, the skill half
  of ticket 46 and part of ticket 05; guidance text only). `Agents/td-builder-howto/python.md`
  gains two sections and a title that names them. *Extensions*: an extension that failed to
  build shows only in the component's `scriptErrors()`, while `errors()` and `warnings()`
  stay empty. The two causes are named, `ext0object` in expression mode and an exception in
  `__init__`, with the check to make after setting one up (`comp.extensions` holds a `None`
  for a block that did not build). *Time and name patterns in a script*:
  `absTime.stepSeconds` is the real time since the last frame, `absTime.step` counts frames
  and a component's time object has no `step`; `tdu.match` is not the matcher of a CHOP's
  pattern parameter, and a pattern written for the wrong one gives a wrong set of channels
  with no error. Every line comes from a check in TouchDesigner 2025.33550 (rows F5 and F22
  of ticket 46's evidence, rows 11 and 23 of ticket 04's) and says that it was seen on that
  build only. The KB already holds the two extension facts: the note on `ext0object` and
  the recipe "A component driven by an extension". The file grows from 1,595 to 3,325
  characters. `SKILL.md`, the always-on rules, the experts and `td_python.yaml` are
  unchanged, and no Timer line is added (the owner's answer of 23 December).
- **The GLSL expert receives its whole expertise** (ticket 118, the old ticket 55;
  expertise data, the expert's config and tests; no skill text, no KB build input). The
  expert loader cuts each expertise file at 16,000 characters, and
  `Agents/expertise/td_glsl.yaml` was 29,088, so the GLSL expert got a little over half.
  The file is split by top-level key, whole blocks moved and no line changed: `td_glsl.yaml`
  keeps the rules (overview, built-ins, what TouchDesigner declares itself, anti-patterns,
  known problems, 13,534 characters) and the new `td_glsl_templates.yaml` holds the
  templates, custom-uniform patterns, recipes and the reserved-word list (15,553). The
  expert's config lists both, the templates last, so the rules, `td_problems.yaml` and
  `td_parameters.yaml` all arrive in part 2 of the three-part prompt and part 3 holds only
  templates. Whether a model reads a third part is unmeasured. The entry leaves
  `KNOWN_CUT`; new hermetic tests hold both files whole across the parts and the
  templates last.
- **Every expert receives each expertise file it lists, whole** (ticket 130; expertise
  data, three experts' configs and prompts, one loader default and tests; no skill text; the
  KB build reads the same five pattern rows). The loader cut three more files at 16,000
  characters: `td_network_patterns.yaml` (49,627, read by network_builder and td_designer;
  the `chop_instancing` correction of pull request 119 sat at character 28,596, past the
  cut), and the critic's `critique_patterns.yaml` (18,717) and `creative_vision.yaml`
  (16,741). Each is split by top-level section the way ticket 118 split `td_glsl.yaml`, no
  line changed. `td_network_patterns.yaml` keeps the workflows, anti-patterns,
  co-occurrence and topology (13,784); three new files hold the design patterns:
  `td_design_patterns_operators.yaml` (single operators), `td_design_patterns_systems.yaml`
  (feedback, audio, CHOP instancing, render, control panel, data display) and
  `td_design_patterns_scripting.yaml` (DAT to CHOP, GLSL, Python, references, Select CHOP).
  The critic's prebuilt reviews and feedback templates move to
  `critique_prebuilt_and_feedback.yaml` and `creative_prebuilt_review.yaml`. The configs
  list the new files last, after what prevents failures.

  The loader's limit for the whole expertise block rises from 48,000 to 72,000 characters
  (`EXPERTISE_TOTAL_CAP` in `MCP/server_core/mcp_server.py`): at 48,000 the split would
  have left four files unsent. One answer's size is unchanged; three experts' prompts are
  longer and come in more parts (network_builder 2 to 4 for plan and build, 2 to 3 for
  self_improve; td_designer 2 to 4, 3 to 5 and 2 to 3; the critic stays at 3). The GLSL,
  Python and UI experts' prompts are byte for byte unchanged. `KNOWN_CUT` is empty; new
  hermetic tests record the part count of every expert and phase and fail when a listed
  file would be cut or left out. Whether a model reads a fourth or fifth part is
  unmeasured. `Agents/README.md` said 10 of the 11 expertise files reach a prompt; it is 16 of
  the 17, and `tests/unit/test_expert_guidance_reachable.py` now holds that count to the
  configs (review finding 53).
- **GLSL POP facts the second skills A/B round got wrong** (ticket 94; guidance and KB
  notes only, the notes take effect at the next KB rebuild, no KB was built here). Five of
  the eight GLSL POP trials booked PASS hold a shader that does not compile on 2025.33550.
  The GLSL expert's `build.md` showed `v[id] = ...` with the comment "'v' selected in Output
  Attributes", which reads as if selecting were enough: it is not, the input points must
  carry the attribute (or it is made on the Create Attributes page). The file now says so
  beside each write, and adds four facts where its templates show the pattern: `P` is a
  `vec3`, not a `vec4`; there is no `TDTime` and no `TDNumPts()` (count with
  `TDNumElements()`, bring time in as a uniform); TouchDesigner sets the workgroup size,
  which depends on the graphics card, so a `layout(local_size_x = ...) in;` line with
  another size fails; a GLSL TOP pixel shader declares `out vec4 fragColor;` itself. Two
  notes of its boids example are corrected too: `TDIn_Nebr` returns a `uint`, not a float,
  and a `TDIn_` name keeps the attribute's case. The same facts go into the KB notes of the
  GLSL POP, its `outputattrs` parameter and the GLSL TOP (`kb_build/common.py`). Each fact
  was proven once in TouchDesigner 2025.33550 with a shader of two or three lines, compile
  result read from the Info DAT, and every `td_glsl.yaml` template and every GLSL POP code
  block of the expert file still compiles there. The always-on rules and the skill are
  unchanged. New hermetic checks in `tests/unit/test_expertise_glsl_and_parameters.py` hold
  the expert's GLSL POP code to these facts and every template that writes `fragColor` to
  its declaration.
- **KB build: a page's search entry holds its written stub and the call that reads it**
  (ticket 56, after ticket 73; build code only, takes effect at the next KB rebuild, no KB
  was built here). `kb_build/ingest_concepts.page_stub` takes the stub of the tracked
  `KB/guide_stubs.json` first (source `guide_stub`; never shortened), looked up by the
  record's `file` with the server's own rule, so an entry and the page's answer carry the
  same stub. The entry ends in `[read: get_operator_info(operator_name='guide:<page>')]`
  in place of `[hydrate: operators.json#concepts]`; a term that is no page, a redirect and
  an empty page point nowhere. The lock (`sources.lock.json`) names `KB/guide_stubs.json`.
  On the real inputs, read again as the second build reads them: 790 concept rows, same ids
  in the same order; every text changes at its end, and 652 take a written stub (405 stub
  terms that are a page, all 247 page entries). Every call resolves on the server.
  - *One stub rule for every file.* A stub is used only for the page whose title it names
    (a second copy's "(file)" suffix aside), at build and at answer time. A help copy can
    put another page in a file: in the build's copy `Palette-webSvg.htm` holds the
    Palette:SVG page, and now takes that page's stub, not the one written for webSvg. The
    rule that a named file kept its stub whatever its title is gone; on today's KB no stub
    moves.
  - *A search hit of a rebuilt KB* keeps the text the build wrote; its call becomes the
    `read` field, so a hit has one shape on today's KB and on a rebuilt one.
- **Search: concept entries rank lower, `Palette:` ones lower still; one rule for the page
  of an entry** (ticket 86, and review finding 36 of pull request 154). The page entries a
  rebuilt KB holds (652 concept entries that carry a written stub and the call that reads
  the page) filled the lists. The KB build of 23 December (build two, not published)
  failed the nightly gate on python, nDCG@10 0.6366 against a floor of 0.6548, and
  `Palette:` entries stood in the top 5 of 24 questions not about the palette (build one:
  1).
  - *The ranking.* A chunk of type `concept` ranks `TYPE_DEMOTE` (3.0) lower on every
    question, and one whose term starts with `Palette:` another 3.0 lower
    (`retrieval_stack._boost_logit`; `CONCEPT_DEMOTE`, `PALETTE_CONCEPT_DEMOTE`). A nudge
    on the ranking sum, not a filter: no entry leaves the index, the score a hit reports
    is the reranker's as before, and every page an entry reads still answers
    `get_operator_info(operator_name='guide:<page>')`. With `RS_USE_ROUTER=0` the
    reranker alone ranks, as before. The gate tables are in the pull request.
  - *Measured and left out:* 0.75 added to recipe, pattern and guide chunks. It lifts
    how-to on build two from 0.6684 to 0.6790 against a floor of 0.6715, but it was found
    on the gate's own questions, and a value of 1.25 already fails the gate. Whether how-to
    is read against the old floor is the owner's question.
  - *One rule for the page of an entry.* The build and the server answered "which page does
    this entry read, and has it text?" with two rules, so the server rewrote 13 of the 138
    entries build two left without a call: 11 palette components the term file names
    without `Palette:` (`rgbContrast`), which the build missed, and `COMP` and
    `Category:Attributes`, pages of 10 and 9 characters the build called empty.
    `guide_pages.GuidePages.entry_page` and `has_text` (20 characters or more, not a
    redirect) are now the rule for both: the build gives the 11 their stub and call (663
    calls, 127 without, on build two's inputs; no entry the server rewrites), and on
    today's KB the `COMP` hit no longer points at a page of 10 characters. Build code
    takes effect at the next KB rebuild; no KB was built here.
- **KB build: the four example files are unpacked and read side by side** (ticket 178).
  `kb_build/opsnippets.recaptured` took them one after another. Each now has a temporary
  folder of its own, and the largest of the four sets the time: 100 and 98 s before, 64 and
  67 s now, measured in turn on a computer in full use. The examples are the same.
- **KB build: a stub file with no stub in it stops the build** (ticket 125; review finding 44
  of pull request 163; build code only, no KB built). The changelog of ticket 85 says the
  KB build stops on a `KB/guide_stubs.json` of the wrong shape. On 12 of the 41 shapes the
  review tried it ran instead, with no stub, and printed nothing about it: `[]`, `""`, `0`,
  `false`, `null`, `{}`, a `"pages"` of `0`, `""`, `[]` or `{}`, every entry under another
  key, and the entries with no `"pages"` key around them. Such a build writes every page's
  first sentences in place of its written stub, and its lines read as on a good file.
  - The build now stops on all twelve. It also stops on a file whose entries have no stub
    text (the field renamed). The message names the file and what it holds in place of
    stubs. For the last two hand edits it says that the `"pages"` key is missing and which
    key comes first.
  - The build prints one line more: how many written stubs the file gave, and how many
    search entries carry one. On the real records and today's file it reads `714 written
    stubs in guide_stubs.json; 663 search entries carry one`.
  - On the review's 41 shapes the build now stops on 33. It builds with all 714 stubs on
    the other 8: the real file, and seven with one odd field in one entry.
  - The server does not change: it reads such a file as before, goes on without stubs and
    says so in one line.
  - A test that made a build with no written stubs gave it `{"pages": {}}`. It now gives a
    file with one stub, for a page none of its records is.
- **Eight small gaps from the check of every done ticket's criteria** (ticket 133).
  - **Guide pages, server:** a `KB/guide_stubs.json` nested too deep for Python's JSON
    reader raised `RecursionError`, and every `get_operator_info` call answered "internal
    error". It now counts as missing, like any file that cannot be read: operators answer,
    pages answer with their first words, and one line on stderr names the file.
  - **KB build, recipes:** a new recipe, `speed_control_smooth`, takes effect at the next KB
    build. It says that time multiplied by a speed jumps whenever the control moves and
    nothing reports it, and that the control goes into a Speed CHOP whose output is used
    instead. It is 116 word pieces, so the embedding model reads it whole. It is written
    from the Speed CHOP's KB record, which explains the integration but not the jump. This
    is the KB home of ticket 25's salvaged line; the skill's `ui.md` has had the line
    since ticket 122.
  - **Critic expertise:** `Agents/expertise/critique_patterns.yaml` now passes creative and
    technical reviews at 0.75, as the critic's `config.yaml` does (it said 0.65), and a test
    holds the two together. Its `final_approval` (0.95) still differs from the config's
    0.75; which one is meant is not decided here.
  - **How-to skill:** the failed-callback paragraph moved from `glsl.md` to a "Script
    operators" section of `python.md`, the file `SKILL.md` sends a Script operator to. It
    points to the Script operator rows of `errors-and-symptoms.md`; `glsl.md` keeps a
    one-line pointer to it. `SKILL.md` is unchanged.
  - **Documents:** `MCP/td-webserver/README.md` says why a POP's values come through
    `get_top_info` and not a new tool (ticket 41). `kb_build/README.md` names the folder it
    no longer reads in the same sentence (ticket 53).
  - **Tests:** `get_cook_performance` is tested with one operator of each of the seven
    families, each family filter giving its own (ticket 40); the old test had three.
  - **Already right:** the KB build has read a recipe's `value:` since ticket 58. No key
    parameter of the patterns file comes out empty, so nothing changed there.
- **KB build: guide and page text reaches search** (ticket 73; build code only, takes
  effect at the next KB rebuild, no KB was built here). Five faults ticket 56's count found:
  - *Authoring guides are split, not cut.* Every section of the ten `Write a …` guides was
    cut at 1,200 characters, so 60,492 of 151,844 characters were in no index (a search
    could not find `TDInstanceCustomAttrib`), and 55 of the 133 chunks were still longer
    than the embedding model reads (256 tokens; the rest of a chunk is ignored without a
    word). A section is now one chunk when the model reads it whole, with the id and text
    it had; a longer one becomes parts `guide:<guide>:s<i>`, `…:s<i>:p2`, … split at
    paragraph, list-item, table-row or code-line borders, each starting
    `GUIDE: <guide> — <section> (part 2 of 5).` The size is counted with the model's own
    tokenizer (`kb_build/chunking.py`); the build stops if that cannot be loaded, or if the
    model reads another length. On the real guides: 133 chunks become 291, none over the
    limit; 63 keep id and text.
  - *The HTML guides are parsed whole.* The old parse lost every line after a fourth-level
    heading, indexed each page's table of contents as a section and appended the wiki's
    glossary tooltips to the last section. `kb_build/wiki_html.py` replaces it.
  - *Wiki pages keep lists, code and tables.* The page records in `operators.json` →
    `concepts` kept 56 % of the article (164 of 7,002 list items, 31 of 844 code blocks).
    The build now reads each page again from the wiki HTML of the build corpus
    (`kb_build/wiki_pages.py`; nothing is downloaded) and stores list items, code blocks
    and table rows as plain text, without the tooltip text the old parse had copied in.
    Three things the wiki's templates put at the end of a page are left out too: the box
    that links every page of a category (the same 3,000 characters on each of 133 palette
    pages), the "TouchDesigner Build:" picker, and the wiki's own error messages (three
    stored pages held a failed-request message in place of their text).
    676 of 711 records are read again and 7 second copies follow them; the other 28 (no
    page file, or a numbered file that is another page in this corpus) keep their old text
    and are counted in the build output and in `metadata.concept_pages`.
  - *Palette pages carry their own names.* 131 pages were named `COMP` and 14
    `TouchDesigner Documentation`, from the styled page `<title>`. A record that shares
    its name with another takes its page's first heading (`Palette:bitwigNote`, `CHOP`).
  - *Every page with real text has a search entry.* The concept entries are one-line stubs
    a model wrote once from an older page list; 159 page names had none. Such a page now
    gets `CONCEPT: <page> — <its first sentences>` from its own text (no model is called):
    247 new entries on the current corpus. Redirects, empty pages, bare category listings,
    wiki talk and system pages and second copies get none, and the build prints the count
    of each. The stub text of every page's entry now comes out of one function,
    `ingest_concepts.page_stub` (page record in, stub out): the stub the stubs file holds,
    else the page's first sentences. Ticket 56's written stubs plug in there, looked up
    by the record's `file`.
  - *`sources.lock.json` names what was read.* `ingest_operators` and `ingest_build` no
    longer pin `KB/operators.json`, which neither opens; the lock names the registry the
    build loaded, and now also the page files it read again.

  Not changed: how a page is returned to an agent (ticket 56), the stub entries, and every
  other section's chunks. The next rebuild moves `chunk_count`, the `guides` and `concepts`
  counts of `KB/manifest.json` and `collection_count` in `eval/baseline.json`.
- **KB build: a page record follows another page only when it is that page** (ticket 89,
  from the review of pull request 143; build code only, no KB was built here). A page
  record that could not be read again from its wiki file took the text, and a shared name,
  of the first record whose old text was the same. The 2025 parse gave different pages the
  same text (17 texts, 39 records), so with one page file missing a record came out as a
  copy of another page: `Category:Troubleshooting` with the text of `Category:GLSL`. Not
  reachable with today's wiki folder. The same old text is no longer enough. The record
  must also carry the page's own first heading as its name, or that name under
  `Experimental:`, or sit in a numbered file (`index_59.htm`) with the same styled title
  and a text no other page holds. Otherwise it keeps its old text and is counted as
  before. The build prints each copied record, the file it follows and why. A second pass
  over its own result changes nothing (one `copy_of` field flipped), and a record read
  again from its own page drops a `copy_of` an earlier pass left. With today's folder the
  711 page records come out as they did, the seven copies among them.
- **Each live tool is declared once, and what an older webserver component lacks is one
  table** (ticket 60; the live client, and the schema file inside the webserver
  component; MCP API stays 1.15.0).
  A live tool was written in three places in `td_live_client.py`: its schema in the tool
  list, its handler, and the argument names the handler passed to the webserver. It is
  now one row of `LIVE_TOOLS` (name, description, arguments, risk class, route, answer
  function), and one runner does the exchange with TouchDesigner for 23 of the 24 tools
  (`capture_op_viewer` takes several requests and keeps its own). Adding an argument is
  one line in the tool's row. Every "this component is older" check, with its version and
  its sentence, is one row of `CAPABILITIES` in the new
  `MCP/live_client/bridge_contract.py` (49 rows, MCP API 1.5.0 to 1.15.0); the checks
  still read the reply, never the version number. **No tool name, description, schema or
  answer changed.** Before the client was touched, 736 calls were recorded with the
  requests they send (every tool, every older-component case, the refusals and the
  failures); the recording is the same after every commit
  (`tests/fixtures/live_answers/`, checked by
  `tests/unit/test_live_answers_recorded.py`, re-made with
  `py -3.11 tests/unit/record_live_answers.py`). New tests in
  `tests/unit/test_bridge_contract.py`: a reply without a row's field gives exactly that
  row's sentence and a reply with it gives none; every version paragraph of the webserver
  README has a row; `MCP/live_tool_risk.json` agrees with the rows (the hard-coded 24 in
  two tests is gone); every row's route is one the webserver registers; `openapi.yaml`
  declares what a row sends and carries the component's version. That last check found
  the schema file behind the code in five places, corrected here: `create_node` gains
  `parameters`, `get_node_errors` gains `recurse`, the class-list and module-help routes
  gain `mode`, and `info.version` says 1.15.0 (it said 1.6.0). The webserver passes every
  parameter to its handler whatever the schema declares, so no route answers differently;
  `mcp_webserver_base.tox` was rebuilt because it carries the schema. A project gets the
  corrected file with its next component swap; there is no reason to swap for this alone.
  Checked on TouchDesigner 2025.33550: all 24 tools through the client as it was and
  through the new one, against the rebuilt component on its own port (29 calls each).
  Both sent the same requests, and each, given the other's raw replies, gave the other's
  answer byte for byte. Against the installed 1.14.0 component the new client's 21 calls
  carried no "older component" sentence.
- **One reader for what TouchDesigner reports as wrong** (ticket 61; webserver component
  MCP API 1.15.0, rebuilt `mcp_webserver_base.tox`; swap the component as for 1.6.0
  below). `get_td_node_errors`, `get_cook_errors`, `get_error_summary`,
  `get_python_exceptions` and `get_glsl_status` read errors, warnings, GLSL compile
  failures, Engine COMP problems and failed Python callbacks through one function
  (`collect` in the component's `utils/td_errors.py`), which gives every finding the same
  fields. The rule that makes a compile-failure warning an error, the Engine COMP read
  and the callback read each existed two or three times. The tools answer as before:
  their answers on one test network were written down first and still hold, and on
  TouchDesigner 2025.33550 the 1.14.0 and the 1.15.0 component, side by side in one
  project, gave the same bytes for all five tools on a network with a shader that does
  not compile, a failed callback, a warning and a plain error. One change:
  `get_glsl_status` gives an error or warning of several lines as **one** entry of
  `errors` / `warnings` (it was one entry per line, and only the last line named the
  operator). The search for the operators a shader file feeds
  (`get_glsl_status(file_path=…)`, the compile receipt) now leaves `/ui` and `/sys` out
  by the same rule as the error tools; on 2025.33550 a walk from the root left them out
  already (measured: 847 operators both ways), so its answers are the same there.
  `GLSL COMPILE FAILED` and `GLSL COMPILE OK` read as before.
- **The live client asks its table of older components for every row, and three texts say
  what the code does** (ticket 96; findings 39 to 42 of the code review of 23 December
  2026; the live client, its tests and texts; no component change, MCP API stays 1.16.0).
  `MCP/live_client/bridge_contract.py` holds what an older webserver component lacks,
  one row each, 43 of them with a check of the reply. For 14 of the 43 the client never
  asked the row: it tested the same field with code of its own, so the table was a second
  copy and an edit of such a row changed no answer. The client now asks each of the 14 at
  the place where it reads that part of the reply. Three new tests hold all 43 rows: a
  call in the client names the row; the row has a recorded reply from an older component
  beside one from a current component (eleven recorded cases added, 816 in all); and with
  the row's check turned round, the answer to one of the two is another one. On the client
  as it was, that last test fails for each of the 14.
  **No answer changed.** The 805 answers recorded before are the same. Beyond them, the
  client as it was and the client now were each given every recorded reply with one field
  taken out or made the wrong type (31,956 inputs): they sent the same requests and gave
  the same answers. One row's check changed to keep it so: the row for the counts of a
  node list asked for both `returnedCount` and `totalCount`, where the client takes
  either and counts a missing one from the list. A component sends both or neither.
  `capture_op_viewer` is the one tool whose exchange is written out by hand, and its row
  did not describe it: the row said a 20 s wait, "Failed", and `format` and `quality` sent
  only when given, where the exchange waits 60 s, says "Capture failed", always sends both
  and adds `phase`, `handle` and `primed_bytes`. The row now says what happens
  (`also_sends` lists the three names), the exchange takes the route, the wait and the
  failure words from its row, and a test compares every recorded request of the tool with
  the row. The requests are the same, byte for byte.
  The webserver README said each clause about an older component has a row and that a test
  fails until it has one. The test checks less: that a version paragraph has a row of that
  version, and that each row's words stand in its paragraph. The README says that now. Four
  clauses that no row held are in a row: "no 503 message" (1.5.0), the 1.8.0 code from disk
  under an older callbacks DAT (a row of its own), what drives a bound or exported
  parameter (1.11.0), and which shader DAT parameters an operator has (1.16.0).
  The entry of ticket 81 below and a comment in `kb_build/user_components.py` said a button
  has no default. A button that a saved expression or binding sets keeps that expression
  as its default; both texts say so now, and the reader itself is unchanged.
- **A live edit that would delete an expression is not sent, and one without an answer is
  said to be possible still** (tickets 190 and 194, the live client's half; no component
  change, so it helps with the component a project already holds).
  - A parameter value given as an object is checked before `update_td_node_parameters` or
    `create_td_node` sends anything, the read of the error check included. An expression
    needs `expr`, a bind `bindExpr` or `expr`, a constant `val` or `value`. Until now
    `{"mode": "expression", "expression": "..."}` deleted the parameter's expression, made
    it a constant and counted it as updated. A wrong object stops the whole call; the reason
    names each one with the right form. An object without a mode is refused too (`{"raw": X}`
    stays): a number does not take one, but a text parameter then holds the text `{'a': 1}`
    (measured on TouchDesigner 2025.33550). The client does not know the parameter's type,
    so it refuses either.
    What `get_td_node_parameters` gives under `_expressions` goes out as it is, an
    export, an `eval_error` and an unused `expr` beside `bindExpr` included; an entry with
    a mode and no text says nothing to write and is refused.
  - The text of `update_td_node_parameters` states the form; `create_td_node` points to it.
  - When the read of the errors before an edit gets no answer within 5 s, the edit is not
    sent and the answer says so, for all six tools with an error check. It was sent all the
    same, to run when TouchDesigner answers again. After any other fault of that read the
    edit goes ahead, as before. `TD_LIVE_ERROR_CHECK=0` sends edits without the read.
  - After a time-out or a lost connection, create, update, delete, wire and save say that
    the edit may still be carried out and that `get_mutation_status` tells whether it was
    (an edit under `last_mutation`, a save under `last_snapshot`). The sentences for scripts
    and methods are unchanged.
  - The request size limit counts the bytes that are sent. Japanese text was counted at
    twice its size and refused at half the limit.
  - Recorded live answers: 14 changed (`check.before_timeout`, `every.*.no_answer_in_time`
    and `every.*.connection_lost` of the five tools, `status_line.create_td_node.read_error`,
    and the byte count in two `request_too_large`), four added.
- **Four more live reads keep the answer limit, and small faults of the live client** (tickets
  199 and 201, the client's parts; no component change).
  - `get_td_node_errors`, `get_python_exceptions`, `capture_network_layout` and
    `get_td_module_help` answered with everything TouchDesigner sent. Now the middle is cut at
    `TD_ANSWER_MAX_BYTES` (24 KB) as in the other live answers, and the note says which
    argument of that tool gives less. For node errors it also gives the number of errors,
    warnings and unchecked GLSL COMPs, which could fall into the cut. The help tool's text no
    longer says "no cap". An answer that fits is unchanged.
  - The error check around an edit says so when the project has more operators at the top
    level than TouchDesigner lists (200): how many were not checked, and how to read them. It
    said nothing. A problem in one that was not listed before the edit is marked as perhaps
    older.
  - The class name of `get_td_class_details` is quoted in the address: a `?` or a `/` in it
    asked for something else.
  - `MCP/README.md` said 19 live tools; there are 24. The docs lint did not see it, since the
    number stood at the end of a line and "tool" on the next; it now reads across the break.
  - The live acceptance test connects directly, like the client (ticket 182), and the test
    that looks for further places that send the token reads `tests/` too.
  - Recorded live answers: `class.name_needs_quoting` changed (the address), `help.long_whole`
    became `help.long_cut`, five added (`node_errors.long_cut`, `node_errors.long_cut_one_node`,
    `exceptions.long_cut`, `layout.long_cut`, `layout.long_cut_deep`).
- **The guard on KB notes checks menu words written bare** (ticket 131; a test and the build's
  README, no note changes). A menu word without quotes passed however it was misspelt. Now a
  bare word one letter from a menu word of five letters or more is reported, and so is any
  other word in a bare list of a menu's words (`ondone`: donothing, reinit, restart). A quoted
  word beside the name of a menu's parameter must be of that menu, no longer of any menu of the
  operator. The report names the closest word (`menu_rule`, its first use outside its own
  tests). A menu that keeps any word, or that TouchDesigner fills from the machine, is not
  judged any more. Every bare menu word of five letters or more in today's notes, misspelt by
  one letter in up to four ways: 592 of 592 caught, 15 before. Today's notes hold no wrong menu
  word; the 12 English words the check stops at are on the test's list. What it still cannot
  catch is in `kb_build/README.md`.
- **The guard on KB notes checks the names and menu words inside the texts** (review of 23
  December, findings 11 and 12; build inputs and tests only). Until now a wrong menu word or
  a misspelt parameter in a note passed. Now every operator a note or recipe is keyed to,
  every parameter written as `name='word'`, quoted or bare, and every quoted menu word is
  checked against what TouchDesigner 2025.33550 has; a word that only looks like a name is on
  a short list with its reason. All notes and recipes so far pass unchanged. And a KB build
  refuses to start from a registry that already holds the build's notes (a published
  `KB/operators.json`): a removed note would stay in it, a reworded one appear twice.
- **A KB build can start from the KB of an earlier build** (ticket 77; build only). A build
  writes its notes and corrections into the registry it reads, so over an earlier build's
  output a removed note stayed, a reworded one was there twice, and the corrections of the
  last TouchDesigner build showed under the new ones. Each build now keeps the registry it
  started from beside its output (`operators.base.json.xz`, 1.3 MB; nothing else reads it),
  and the next build and `reground_operators.py` start from that. A registry a build wrote is
  refused before anything is written; the regrounding used to replace the only copy of the
  right one. A release after 0.2.2 must contain the new file (`kb_build/README.md`).
- **A failing search test on a pull request now shows red** (defect-remediation ticket
  27). The `retrieval-pr` job runs the search tests on pull requests that touch the
  search code or the KB. It was on trial: it showed green whatever the tests did. The
  owner's rule was that it counts after two passing runs; it has passed 58 times and
  never failed, so `continue-on-error` is gone. It is still not a required check: a pull
  request that does not touch those files never runs it. A new test fails when any
  workflow hides a failure this way.
- **The component parser is checked against the installed palette again**
  (defect-remediation ticket 23; tests only). `tests/engine/test_real_palette_parse.py`
  had the folder of build 2025.32820 written into it, so all five tests skipped
  everywhere once that build was replaced. It now uses the palette of the installed
  TouchDesigner whose file tools the repo uses, and two expectations that had gone stale
  unseen are corrected against the shipped files. It also records a fault it found, as an
  expected failure: the parser reads an on/off switch as a number and drops its saved
  value (fixed since, ticket 75).
- **`td_validate` says where each error and warning is** (ticket 144; the offline server's
  answer only, the validator is unchanged). For an operator inside a component whose type
  does not exist the tool answered with stage, message and severity alone: no name and no
  path, also with `"verbose": true`. `td_build_project` names the place in brackets for the
  same design. Every error and warning of the answer now has the validator's place in a
  field of its own, `"location"`: `/project1/c/n1.type` for a node inside a component,
  `operators[1].type` at the top level, `connections[0].to` for a wire. For an operator
  type it is the place `td_build_project` writes in brackets. A finding for which the
  validator has no place has no such field: the sentences for a design that cannot be read
  name the node themselves. No message text changed; the tool's description and schema are
  the same. Measured with KB 0.2.2 on 919 designs, plain and verbose (the corpus of
  `scripts/design_corpus/` without the designs from the tests, and four invalid ones made
  for this): each of the 1,838 answers is the former answer once `location` is taken out,
  and 734 of them gained one. The places make the answer longer: forty unknown types in
  four components take 6,205 bytes (4,285 before), and such an answer stays under the
  24,576-byte answer budget up to 159 errors (233 before). A longer list stops at the
  budget (ticket 150, under Fixed).
- **A `.toe` build embeds its shader text by default** (ticket 72; behaviour change, owner
  ruling 2026-12-23: "Embed by default"; **ticket 336 above changes it: the text is embedded and
  linked**). A `.toe` built with no `standalone` key is now
  one self-contained file, as a `.tox` already was: its docked shader, script and table
  DATs hold their text, nothing is linked and no `shaders/` folder is written. Until now a
  `.toe` linked each shader by relative path (`shaders/<op>.glsl`, sync on), needed that
  folder beside it, and the build answer did not say so. **To get the old behaviour back,
  put `"standalone": false` in the design**: the files are written and linked by relative
  path with sync on, as before, in a `.toe` or a `.tox`. A DAT's own `"file"` and `"sync"`
  link only then; in a default build its text is embedded (with no text in the design, an
  existing file's text is read in) and `warnings` says how to link it. **A default build no
  longer reads a hand-edited docked file** such as `shaders/<op>_pixel.glsl` when the
  design gives no shader text: it embeds the stub shader and `warnings` names the file it
  did not use. Put the shader in the design, or build with `"standalone": false`. Every
  build answer now has `files_needed`: `none: <name>.toe is self-contained (…)`, or the
  folder and every file the build links and that must stay beside the project, and any
  component file it loads by path. A default rebuild over an earlier linked build says in
  `warnings` that the `shaders/` folder there is no longer used; it does not delete it.
  Links stay relative, never absolute (ticket 17). The `td_build_project` description, the
  skill's error table and the GLSL expert prompts say the same.
- **The build answer names the files a design's parameters name** (ticket 128; answer
  text only, no built file changes). `files_needed` ends the `td_build_project` answer
  with what the built file needs beside it. It listed linked shader, script and table
  files and `external_tox` components only, so a design whose Movie File In TOP names
  `media/clip.mov` got "self-contained", and a user who moved the built file lost the
  media without a word. Now it also lists every file or folder a constant of the design
  names in a parameter of style File or Folder, a custom parameter the design declares
  with the style file or folder included (its value, else the default it declares):
  - a relative path as written, beside the `.toe` (or the `.toe` that loads the `.tox`);
  - a path that is not relative (a drive, a root, a network share, a `$` variable) apart,
    with the advice to copy it into the project folder;
  - a folder as a folder, one path once with every operator that names it, and a file
    ticket 72 already lists not again.

  Not listed: a parameter the design leaves out (ticket 101's starting values included;
  none of its 199 sits on such a parameter), an expression, an empty value, a web address,
  a value equal to the default the KB declares, and TouchDesigner's own folders `$TT/` and
  `$TFS/`, where many declared defaults point. Which parameters name a file comes from
  `MCP/engine/core/file_parameters.json`, a data file of the engine beside
  `op_inputs.json`: per build token, each code TouchDesigner 2025.33550 gives the style
  File or Folder with its style, 108 parameters on 96 operators, and nothing else.
  `kb_build/gen_file_parameters.py` writes it from the measurement of 18 December 2026 and
  counts any entry that is not a token, a code or a style word (none); the KB keeps no
  style (ticket 139 adds one). Style FileSave, a file the operator writes, is not listed in the
  answer; ticket 180 adds four writers TouchDesigner gives the style File. A design
  with no such parameter gets the answer it got before, byte for byte: of the 2,006 designs
  of the design corpus, the 72 that changed differ in `files_needed` alone, and each sets a
  file parameter. The corpus snapshot now records `files_needed`.
- **The build answer names every file that has to travel, and says where it did not look**
  (ticket 269; the text of the answer, no built file changes). `files_needed` said
  "self-contained" of a project that loads a component from the user's own disk, or whose
  Movie File In TOP reads its path from a table.
  - A component the user registered with `register_component` is named, as one given by
    `external_tox` always was. One in the user's palette folder is named with the sentence
    that another machine needs it in that folder too. Only TouchDesigner's own palette is
    left out.
  - A component file is named with its place (beside the `.toe` that loads it), a path that
    is not relative apart, as a movie was, and one at a web address without a place.
  - A File or Folder parameter on an expression is named as one nobody looked at: `no file
    named by a plain value; player file runs on an expression and was not looked at, so it
    may need a file beside show.toe`. An operator inside a component is named with its path
    (`deck/player file`). The sentence for no file at all says "self-contained as
    far as its plain values say".
  - A Web Render TOP's `url` without a scheme (`www.example.com`, `about:blank`) is an
    address and no longer called a file. `file:` addresses and paths of this machine are.
  - `output_file` is always the whole path. A relative `output_dir` begins in the folder the
    server was started in, as before, and `~` in front is the user's folder: a folder called
    `~` was made. The argument's description names the real default folder.
  - `<name>.components.md` goes when a build loads no component any more. Its heading names
    the built file, since a `.toe` and a `.tox` of one name share the list. A list with a
    line of somebody's own stays.
- **A DAT that reads its `file` keeps it** (ticket 154; behaviour change for five DATs, a
  fix). Ticket 72's link took the `file` of every DAT as the DAT's own text. A File In DAT,
  Media File Info DAT, MPCDI DAT, Clip DAT or File Out DAT whose design set `file` lost the
  parameter in a default (standalone) build, the warning said "text embedded", and the
  answer said self-contained; a linked build wrote it as a text file and linked it; and a
  path that was not relative failed the build. Now only the nine DATs that hold their own
  text in `file` (Text, Table and the seven Execute DATs, each with `syncfile` and
  `loadonstart`; `DATS_WITH_OWN_TEXT_FILE` in `MCP/engine/core/param_names.py`, held
  against the KB by a test) have a file link, as before. Every other DAT, and a DAT the list
  does not know, writes `file` as the design gives it (its operator field `file` too), and
  ticket 128's `files_needed` names a file it reads, a path that is not relative flagged
  (File Out DAT writes its file, which is not listed). Of the 2,067 designs of the design
  corpus, 10 build differently, each one of these DATs with `file` set (5 from Track A, 5
  from the new tests); the 57 Text, Table and Execute DATs that set `file` build as before,
  and no `td_validate` answer changed.
- **A DAT that comes out empty is said, and a DAT's own `file` is never lost** (ticket 237, a
  fix). A Text, Table or Execute DAT that names a file, in a design that gives no text, gets
  its text from that file in the output folder. When the file was not there the DAT was built
  empty, and the answer said "text embedded" and "self-contained" of it, also for the shader
  of a GLSL TOP.
  - The build now warns that the DAT is empty, names the file it looked for in the output
    folder and says what to do. `files_needed` lists that file and no longer says
    "self-contained". A file that is there and holds nothing is said too.
  - `td_validate` has no output folder to look in. It warns that the text is left to a file.
  - A linked build (`"standalone": false`) makes an empty file in that place, as before, and
    now says so.
  - A linked Table DAT with its rows in `table_data` got an empty file although the design has
    the rows. They are written into the file now, as those of `rows` always were, also over a
    file that is there already: its old content is kept in `Backup/` and a warning says so.
    Until now such a file was left as it was. A list of one cell that is no list in a list
    (`"rows": ["key"]`) is one row in the linked file too; it was cut into letters, and a
    number ended the build with an internal error.
  - `file` beside `name` on a DAT, given as `{"expr": ...}`, `{"value": ...}` or
    `{"raw": ...}`, was dropped without a word. It is written as under `parameters`, and what
    is refused there is refused here.
  - `file` beside `name` on an operator that is no DAT, or that has no parameter `file`, and
    one of two that differ, are still not read: both tools now name them, with what works
    there: `parameters` for a Movie File In TOP; for a GLSL TOP or a Script CHOP the field that
    takes its text, or a Text DAT with the name of its helper; `external_tox` for a component.
    When the operator reads a DAT of the design already, that DAT is named. Where its link is
    an expression, no build can tell which DAT is meant, and the sentence says that.
  - `td_validate` refuses a `file` no build can use, in the build's words. An absolute path,
    one with a drive and one with `..` were valid there and refused by the build. Both now
    refuse an address (`https://...`), a folder, and a name with a character Windows takes in
    no file name (`a?.py`) too: a linked build ended with a bare "WinError 123" on the first
    and the last, and an address or a folder was taken for a missing file. What only the
    output folder shows, a folder of that name, is the build's to refuse. The text the design
    gives makes no difference to any of them.
  - A file in the output folder that cannot be read or written, or is not UTF-8, is named as
    the design names it. The answer held the whole path on this computer, or no name at all.
  - The rule is in one place, `MCP/engine/core/dat_files.py`, which both tools ask.
- **A table comes out of its file as TouchDesigner reads it** (ticket 265, a fix; how
  TouchDesigner 2025.33550 cuts a file was read with small files of each kind). A Table DAT with
  `"file": "data.csv"` and no rows in the design got one column, with the commas and the quotes
  in its cells.
  - A `.csv` is cut at its commas; a cell in quotes may hold commas, line ends and doubled
    quotes, and an empty line is no row. Any other file is cut at its tabs. The carriage return
    of a file with Windows line ends is in no cell any more. A text the design gives beside a
    `.csv` is cut the same way; one whose tabs part the cells is cut at them, and one with both in
    its first line gets a warning that says which.
  - A linked build (`"standalone": false`) wrote tabs into a `.csv`, which TouchDesigner reads as
    one column. It writes commas, and quotes where a cell needs them.
  - Both kinds of build name a `.csv` with semicolons or tabs in place of commas. A linked build
    also names one with a quote mark out of place (TouchDesigner reads **no** row of that file and
    says so only in its log), a table in a `.dat`, which it reads only in the form it writes
    itself, and a file that is not UTF-8, of which TouchDesigner leaves the text or the cells
    empty without a word. `td_validate` says it where the design shows it.
  - A carriage return alone ends a line for the build. TouchDesigner drops it in a `.tsv` and runs
    the two cells beside it together; both kinds of build name the line.
  - A DAT whose `file` is an expression, and which has no text in the design, came out empty
    without a word. Both tools say so, and whether TouchDesigner fills it later.
  - A byte order mark at the start of a file is no part of the text or of the first cell. A file
    with zero bytes, as in UTF-16, is refused as not UTF-8. A refusal that only the output folder
    shows comes before anything is written.
  - `loadonstart` and `syncfile` beside a linked `file` are written as given. `loadonstart` alone
    was lost, and beside `syncfile` it was always on; `{"value": false}` and an expression both
    counted as on.
  - `"file": {"value": "a.txt"}` is the path `a.txt`. It was written into the parameter without
    any check: `td_validate` and the build took an address and an absolute path, and an empty
    DAT was not named. `{"raw": ...}` is still written as it stands.
- **A linked DAT that has its text only from its file is no longer empty** (ticket 287, a fix).
  In a build with `"standalone": false` a Text, Table or Execute DAT with a `file`, no text in
  the design and no `"sync": true` got the file's name and nothing that loads it. Loaded as a
  `.tox` in TouchDesigner 2025.33550 it was empty, without an error. It is built with Load on
  Start on now. Sync to File stays off, and `"loadonstart": false` is written as given.
- **The offline command line builds with the build `td_build_project` runs** (ticket 111;
  behaviour change for `Tools/offline Builder tools/td_build.py`; the tool's answers and files
  do not change). The command had a writer of its own that checked nothing and read a design
  shape no other part of TD Builder reads: a design in the tool's shape gave "0 operators ...
  Success!", and a parameter or a wire it could not take was left out without a word. Now one
  design gives the same files, the same refusal and the same answer on both roads:
  - it reads the design `td_build_project` and `td_validate.py` take, and prints the tool's
    answer as JSON on stdout (`--verbose` puts the builder's log on stderr);
  - it writes the packed `.toe` or `.tox`; the `toecollapse` step by hand is only needed when
    that program is not found, and then the exit code is 1 and the command says so;
  - **the old shape with `"nodes"` is refused** with a message that shows the one to write.
    Nothing documented it, and `td_validate.py` read it as an empty design;
  - `--format canonical` (it built an empty project) and `--no-validate` (the checks are the
    build's own now) are gone; `--format lossless` works as before;
  - exit codes: 0 built, 1 not built, 2 the command could not start. The launcher passes them on;
    it ended with 0 whatever happened.

  The build functions moved from `MCP/server_core/mcp_server.py` to
  `MCP/server_core/design_build.py`, which needs neither the server nor the `mcp` package. The
  command's own writer is gone: `api/network_builder.py` is in `quarantine/`, and the half of
  `TOEBuilder` that wrote new projects is deleted (it now refuses a network that was not
  parsed from a file). The notes on "BASIC mode" in the README, the demo walkthrough, the known
  issues and the how-to skill's `offline.md` described that writer and are corrected.
- **The offline command line says what it really did** (ticket 185, findings 67 and 68 of the
  review of 23 December 2026; `Tools/offline Builder tools`).
  - A parsed `.toe`/`.tox` (`"format_layer": "lossless"`) given as a design is refused by name,
    and the sentence names the option that writes it back, `--format lossless`. It was an
    internal error or an operator without a family: of 45 parsed files tried, 44 were refused
    for a fault that was not theirs, and an empty project was built with two operators more. The
    rule stands in `core/design.wrapper_problems`, so `td_validate.py`, `td_convert.py` and the
    tools give the same sentence. The other way round, `--format lossless` on a file that was
    never parsed is a sentence too, no Python traceback.
  - A list, a text or a number as the design is refused in one sentence by all of them. With a
    `.toe` asked for, a list was an internal error and a number a traceback.
    `td_convert.py` prints no traceback after the sentence for a refused design.
  - `td_build.py` names the step for packing by hand when this run wrote the project and could
    not pack it, and only then. After a refused design it named the project of the run before,
    or one the build had given up because a wire was missing; beside an older packed file it named
    nothing. Now it names the step and says that the file is from before this run.
  - `{"operators": []}` is built as before: it is how a design asks for an empty project, in
    the tools and on the command line. `{}` and `{"design": {...}}` are refused (ticket 151).
- **`td_convert` converts a design whole or refuses it** (ticket 186). The canonical form holds the
  top-level operators (type, flags, position, the values under `params`) and their wires. Every
  other part of a design was dropped without a word, by the tool and by the command line, which
  ended with 0: containers and what is in them, `parameters`, expressions, shader and table text,
  palette references, custom parameters.
  - Such a design is refused now. The message names each part with the operators that have it and,
    where the form has a place for the same thing, how to write it there (`parameters` under
    `params`, an expression as `{"expr": "..."}`, a position as `{"tile": [x, y]}`). The command
    line ends with 2 and writes no file.
  - What is refused is everything the conversion does not carry, so a key the build learns later is
    never dropped in silence. Notes and remarks are left out as before.
  - The canonical file keeps `root_comp`, which it already read. Builder to builder gives the
    design back as it is, in the tool as on the command line.
  - `td_validate` and the build are not changed.
- **A design `td_convert` gives back builds the same files** (ticket 239). Some designs were
  converted without a word and came back as ones that do not build, or that build something else.
  - *The root in front of an end* (`{"from": "project1/a", "to": "c"}`, at either end, or in front
    of a helper DAT such as `project1/g_info`) came back as `/project1/project1/a`: "the source
    'project1' names no operator". The conversion reads it by the build's own rule now
    (`below_root` in `core/wires.py`, the one place for the build, `td_validate` and the
    conversion).
  - *A `path` that ends with another name than `name`*: the build reads the name alone, the
    conversion took the end of the path. `"path": "/project1/m"` with `"name": "n"` came back as
    `m`, and a wire from `n` then named nothing. The name counts in both now, also in
    `td_validate`.
  - *A `path` into another component* (`/project1/b/n`) is refused with the name and the path: the
    build puts every operator of the design's own list at the top level.
  - *A design with a `root_comp` of its own*, or with an operator called `project1`, came back with
    wires the build cannot follow. What comes back has no root in front of a wire's ends any more.
  - `scripts/design_corpus/there_and_back.py` converts every design of a corpus there and back,
    builds both and compares the files; a test runs it over the hand-written designs.
- **A canonical file that says more than a builder design can is refused, not flattened** (ticket 293).
  Canonical to builder turned these files into a design that builds something else, without a word:
  - *Operators inside a component* (`/project1/b/n`, or a `parent` that says so) came back side by side
    with it at the top level. The refusal names them and where each belongs, in the words the other
    direction uses.
  - *A `name` that is not the end of its `path`*: a build reads the name and a wire the path, so a wire
    could leave another operator than the file says.
  - *The root listed as an operator* (`/project1` beside `/project1/n`) built an empty component of that
    name in the root.
  - In the other direction one path changes: an operator called like the root is written with the root
    in front (`/project1/project1`), since `/project1` beside `/project1/a` is a file that lists its
    root. An older file with both is refused; any other `td_convert` wrote is read as before.
- **`td_validate` knows the root of a path by both of its names** (ticket 298). A build never reads
  an operator's `path`, and its root is `project1` whatever `meta.root_comp` says. A design with
  `"root_comp": "show"` and `"path": "/project1/a"` builds and converts, and was refused: "Parent
  '/project1' does not exist".
  - The stage that judges the wires of components had the same fault, hidden behind the first: it said
    nothing of a connector a palette component does not have, and took a wire from one for a wire from
    the component itself.
  - A component called like the root gets the same answers as any other. Its path was taken for the
    root.
  - `td_validate` and `td_convert` ask one rule, `below_root` and `in_the_root` in `core/wires.py`. A
    `path` into a component that is not there is refused as before.
- **The skill's `offline.md` names the right script for an expanded folder** (ticket 187):
  `td_validate_expanded.py`, not `td_validate.py`, which takes a design and answered "Permission
  denied" for a folder. It has a row of its own for checking a design.
- **The KB's menu lists are guarded** (menu-token ticket 12). `scripts/census_guard.py`
  checked which operators the KB holds and nothing about their menus, so a KB in which a
  whole family had lost its lists passed every test. It now also pins, for each family,
  the menus, the menus without a list, the words in those lists, the parameters of
  unknown type and the text fields that offer words. It fails when words and labels do
  not pair up, and when a default is not on its own list, except for twelve known ones; a
  repaired one has to leave that list. The change that publishes a KB rebuild updates the
  numbers, as it does the operator counts. `--self-test` covers twelve changes (was six).
- **Edits are named once, and a refused wire says what TouchDesigner kept** (tickets 58
  and 62; MCP API 1.13.1, rebuilt `mcp_webserver_base.tox`). The edit record
  `get_mutation_status` reports (`last_mutation.tool`) now uses the tool's name, as the
  undo step already did: `create_td_node`, `update_td_node_parameters`,
  `delete_td_node`, `wire_td_node`, `execute_python_script` (were `create_node`,
  `update_node`, `delete_node`, `wire_node`, `exec_python_script`). The component now
  passes every detail of a failed edit to the client (a refused wire's families, the
  inputs read back, the undo report; `update_td_node_parameters`' list of names not
  set), and when TouchDesigner made no wire and raised no error, `wire_td_node` says
  what the input holds and that TouchDesigner may have recorded an empty undo step,
  which Ctrl+Z on changes nothing. `wire_td_node` gives its notes in the order of the
  other edit tools (restore point, undo, where the editor moved). A parameter matched by
  two patterns of `get_td_node_parameters` is listed and counted once.
- **Work on files runs outside TouchDesigner** (ticket 70). In a head-to-head run a
  script compared two videos with OpenCV inside TouchDesigner, which answered nothing
  else for six minutes. `td-builder-howto` now says, beside "Keep every script short",
  that work which only reads or writes files (video, images, large arrays) runs in a
  shell script, and that TouchDesigner's `bin` folder (`app.binFolder`) holds a
  `python.exe` with the same `numpy` and `cv2`, and `ffmpeg.exe` and `ffprobe.exe`
  (seen on 2025.33070 and 2025.33550); the tool table and the `No module named` row say
  the same. The skill is 4 characters shorter: text it said twice was cut. A script
  that fails on `name 'X' is not defined` now gets one line from the live client saying
  that each script starts with only TouchDesigner's own names and keeps nothing from an
  earlier call, so import a module at the top of the script (client only; the webserver
  component is unchanged).
- **The always-on GLSL rule holds for every GLSL operator** (ticket 29). It said compile
  errors are invisible to `node.errors()` after a GLSL TOP or POP edit; measured on
  2025.33070 that is true of a GLSL TOP only, while a GLSL MAT and a GLSL POP report the
  failure there without the reason. It now reads `GLSL ERRORS: THE REASON IS INVISIBLE to
  node.errors(). After ANY GLSL edit read …`. The live rules went from 1,999 to 1,994 of
  2,000 bytes, and the canary test fails a set that sits at the cap.
- **Guidance no agent could receive is quarantined** (tickets 24, 25). Eight expertise
  files no expert listed and the `question`/`three_step` phase files `get_expert_prompt`
  cannot return moved to `quarantine/guidance_2026_12/`. `get_expert_prompt` refuses a
  phase it does not offer, and a test fails on an unlisted expertise file or an
  unreachable phase file.
- **Parameter advice and GLSL templates checked live** (tickets 26, 27).
  `td_parameters.yaml` and `td_glsl.yaml` were checked against the KB and on
  TouchDesigner 2025.33550. Five GLSL TOP templates that did not compile are fixed
  (`vUV` is a `vec3`: sample with `vUV.st`), every template writes its colour through
  `TDOutputSwizzle()`, `uTDGeneral` is described as it is, and four parameter entries
  that named parameters TouchDesigner does not have are corrected or removed.
- **Network-pattern shaders sample `vUV.st`** (ticket 54): five lines in
  `td_network_patterns.yaml` that did not compile now do (checked on 2025.33550);
  `tests/unit/test_expertise_network_patterns.py` is new.
- **The how-to skill has a file for panels and palette components** (ticket 121, the waiting
  half of ticket 47). The new `ui.md` says to load a palette component from its `.tox` and
  never to rebuild one by cloning (a Lister rebuilt that way is dead, with no error), and that
  a Lister's `Sortcols` and `Filtercols` take column numbers. `SKILL.md` names the file in its
  table. Both facts were seen on 2025.33550 and have a KB recipe that takes effect at the next
  KB rebuild. The correction ticket 47 asks for in `ui_design_patterns.yaml` was made before.
- **The how-to skill is a short core with seven files beside it** (ticket 112). Claude Code
  puts back only the first 5,000 tokens of a skill after a context compaction, and more than
  half of `td-builder-howto` lay after that point. Its `SKILL.md` goes from 41,893 to 15,023
  characters and keeps what every task needs; the detail moved to `live.md`, `layout.md`,
  `glsl.md`, `python.md`, `pops-and-rendering.md`, `offline.md` and `errors-and-symptoms.md`.
  A new first section, "Which file to read", says which file a task needs. No sentence was
  reworded, so a few still point to where the text was ("rule 2", "above"); the next change
  repairs them. The skill lint holds `SKILL.md` to 16,000 characters and 250 lines (was
  42,000 and 500). An installed copy changes only when `scripts/install_skills.py install`
  is run.
- **Every file of the how-to skill is one read away from its core** (ticket 113, after ticket
  112). `reference.md` is folded in and gone: the GLSL check by hand is in `glsl.md`; the
  old-name search, the notes on the wiring, listing and cook-cost tools and the error check
  after an edit are in `live.md`, which now starts with a list of its sections. Eight
  sentences that only repeated a tool's own description are dropped. A mention of a numbered
  rule names the file that holds it, and `SKILL.md` no longer says to read "this whole file".
  Its session-start steps are for a project open in TouchDesigner, not for an offline build.
  `offline.md` names `td-network-analysis` for a project file the agent did not build.
- **The how-to skill says why a POP or a material renders nothing** (ticket 119, the waiting
  halves of tickets 42 to 44 and part of 05). `pops-and-rendering.md` gains: a POP made by a
  script inside a Geometry COMP starts with its render flag off; points without primitives are
  not drawn; what to check when a PBR or Phong render is black; never pulse `outputshader` from
  a script; read an instancing field name from the source's own list; `delayed=True` on a read;
  attributes are looked up by name. `live.md` says a wrong menu word set by a script lands on
  the first entry with no error. Each fact was seen on 2025.33550, and the silent failures have
  a KB note that takes effect at the next KB rebuild.
- **The skill names the expert prompts** (ticket 20): `td-builder-howto` lists the six
  experts, what each is for and when to fetch it, and a test keeps the table, the expert
  folders and `get_expert_prompt` in step. Its manual GLSL compile check and old-name
  search script moved to `reference.md` beside it (553 characters shorter). Guidance
  fixes (ticket 28): the critic's config uses its prompt's pass marks (0.75, conditional
  0.65); shader text is `shader` on a GLSL op and `content` on any other DAT; converter
  operators are written as TouchDesigner names them (`toptoCHOP`); placement examples
  step 150. The skill lint gained `file-reached`: every Markdown file in a skill folder
  must be reached by links from its `SKILL.md`.
- **The how-to skill: the last lines of ticket 05, and `glsl.md` says things once** (ticket
  122). Rule 5 says what `./name` means in a parameter, that a path that finds nothing gives a
  warning at most, and where a relative file path starts. `layout.md` says which edges `nodeX`
  and `nodeY` are and that a component is wider than the usual step. `glsl.md` says that a new
  GLSL operator brings its own DATs and that its parameter, not a name, tells which one holds
  the shader; the check by hand no longer repeats what rule 2 above it says. The core's tool
  table names `get_top_info` for a look at a POP, and its table of files says what `live.md`,
  `glsl.md`, `python.md` and `pops-and-rendering.md` hold now. `ui.md` gains the two lines
  kept from the files quarantined on 2026-12-18 (ticket 25): a speed control goes through a
  Speed CHOP, because time multiplied by a speed jumps when the control moves; and every
  control is tried at its minimum and maximum before a piece is called done.
- **`td-network-analysis` is a short skill with one job** (ticket 22): reading a `.toe` /
  `.tox` the agent did not build and explaining it with `expand_toe_file`, in 5,167
  characters instead of 16,285. Its folder is renamed from `Agents/td_network_analysis`
  to `Agents/td-network-analysis`, so name and folder match; the skill lint has no known
  faults left, and the installer installs both skills by default.
- **The Web Server DAT keeps TouchDesigner's default minimum TLS version** (1.2) instead
  of 1.0 (MCP API 1.12.0).
- **Guidance facts the KB and the builder contradict are corrected** (pull request 101).
  Feedback POP `play` is a toggle (`initializepulse`, `startpulse` are the pulses); a
  GLSL POP outputs `P Color` (`Cd` is the SOP name); no `#version` line in TOP or MAT
  source; a GLSL MAT vertex is `TDWorldToProj(TDDeform(TDPos()))`; DAT to CHOP `output`
  is `chanperrow`/`chanpercol`; Analyze CHOP `function` takes `highestpeakvalue`,
  `rmspower` and the like and has no `threshold`; Composite TOP's parameter is
  `operand`; a custom GLSL TOP size is `outputresolution: "custom"` with `resolution`;
  Noise TOP `type` defaults to `simplex3d`; GLSL TOP templates no longer declare
  `sTD2DInputs`. From the builder's code: a conversion operator's first wire becomes its
  source parameter when the design leaves it unset; references and exports are written
  as parameters of the target, never as `connections`; `td_validate` runs 6 blocking
  checks and 1 advisory.
- **Checked TouchDesigner facts are KB notes, recipes and concept notes** (ticket 05).
  28 facts confirmed in the KB or on a running 2025.33550 are now build inputs, and
  arrive at the next KB build (none was built for this change). Notes on one operator or
  parameter, met in `get_operator_info` or `get_parameter_detail`: Lookup, Math,
  Function, Shuffle, Expression, Timer, Null and Feedback CHOP; Feedback, GLSL, GLSL
  Multi and Script TOP; GLSL POP; GLSL, PBR and Phong MAT, and the opacity of five
  materials; Text DAT and the Execute DATs; Annotate and Geometry COMP. Six recipes,
  found by `hybrid_search`: render a POP in a Geometry COMP, instance from a POP,
  component inputs, a 3D feedback loop, a GLSL Material in one DAT, POP motion without a
  shader. Notes on the concepts Cook, Optimized Python Expressions and Pattern Matching.
  The build drops a note whose operator or parameter name it does not know without a
  word, so a test now fails on one, and a concept note without its concept stops the
  build. The old Delete POP note, which blamed that operator for stale reads, is gone:
  its counts are right at once, and it is the POP to CHOP's default `downloadtype` that
  shows the previous values until it cooks again (ticket 43); the note is there now.
- **More checked facts in the KB build's inputs** (tickets 42 to 47; read by the next
  rebuild). Instancing, POPs and particles, materials and lights, the Timer CHOP,
  component extensions, and the palette's Lister and TreeLister: 7 new operator notes and
  4 longer ones, 56 new parameter notes and 1 longer one, 19 new recipes and 3 longer
  ones, and 4 notes on concepts. Most were seen on 2025.33550 alone; the code comments
  give each one's evidence row. Six KB texts that were wrong are corrected: instancing
  takes a TOP, SOP or POP and not only a CHOP or DAT, the Material SOP wins over the
  Geometry COMP's `material` and not the reverse, a render does not need a material (said
  on the Render TOP and the Geometry COMP), the Timer CHOP's `timer_pulse` comes when
  counting begins and not at the end, jumping to Done does not advance `cycles` on a timer
  that does not cycle, and TouchDesigner does not call an extension's `onParValueChange`
  by itself.
- **The Lister and TreeLister notes fit what the embedding model reads** (ticket 82; build
  inputs only, read by the next rebuild). With its stub and its call the Lister's search
  entry was 285 word pieces long and the TreeLister's 347; the model reads 254 of a text and
  ignores the rest without a word. They are 253 and 254 now. No fact is lost: six parameter
  names that left the Lister note are in the Lister recipes, and what the TreeLister note
  said about JSON and the input modes is a new recipe, `tree_lister_json`. A test counts
  every concept entry that has a note, and every recipe, with the model's own tokenizer.
- **The KB build reads its expertise text from the tracked files** (ticket 53).
  `td_network_patterns.yaml` and `palette_semantic_catalog.yaml` now come from
  `Agents/expertise/` of the checkout the build runs from, not from the untracked June 2026
  copy in `New KB build/Resources/expertise/`, so the next rebuild carries the later fixes
  (the Analyze CHOP menu tokens and the Noise TOP settings of pull request 101 change two
  `pattern` rows). The build refuses before writing anything when one of these files is
  missing, untracked or has uncommitted changes; a test fails if a `kb_build` module reads the
  corpus copy again. Nothing was rebuilt.
- **Guidance statements proven wrong are corrected (ticket 57).** Checks on a running TouchDesigner 2025.33550 (tickets 04, 42-47) found wrong names, call forms and claims in the skill, five expertise files and two expert prompts: `instancechop` is `instanceop`; there is no `popnet` operator (Particle POP -> Force Radial POP -> Null POP, `targetpop`); a new Noise CHOP has one channel `chan1`; `points('P', 0, 5)` ignores start and count (keywords only); the lagging point reader is POP to CHOP (`downloadtype`), not a Delete POP; a Feedback POP loop advances only while something cooks its end; in a parameter a sibling is its bare name, not `../name`; an unassigned GLSL MAT uniform is undefined, not 0; `TDTexCoord` gives no UVs on POP geometry; `par.custom1`, the `iop` line, the `hasattr(listener.ext, ...)` broadcast and unwarned state on `self` in the Python expertise; the Lister's outputs are the DATs `out_table` and `out_selected`. `tests/unit/test_guidance_proven_wrong.py` fails on each old wording a test can catch.
- **A uniform that no page assigns is no longer said to read 0** (ticket 302). In a reading in
  TouchDesigner 2025.33550 two such uniforms of one GLSL TOP held 0.5 and 1; in three other
  shaders they were 0. The always-on rules, the how-to skill, the GLSL expert and the two GLSL
  guides of the knowledge base say "0 or a stray value" now, and not to look for a 0 to find one:
  `warnings()` names it. The always-on line names no wrong page any more, since the warning itself
  says which pages count. The skill's row for a GLSL TOP uniform that does not arrive names both
  things it needs, the declaration and the value on the Vectors page. The search index holds the
  old sentences until the next KB build.
- **A design without positions comes out readable** (ticket 19). The offline builder used
  to put every operator with no `"position"` in one row in list order, and every container
  with none at `[0, 0]`, so two GLSL TOPs side by side had overlapping helper DATs and
  containers stacked. Now such nodes are laid out by signal flow: columns by the longest
  wiring path from the sources, a row per branch, 160 per docked helper DAT before the next
  column, unwired nodes in one row below, the same rules inside each container; feedback
  loops are handled. Positions the design gives are never changed (nodes placed for you go
  below them), and a design that gives every position builds byte for byte as before: all
  14 replay-trace builds checked against `main`. The rules live in
  `MCP/engine/core/node_layout.py` (`auto_positions`), which both the builder and
  `td_validate`'s overlap advisory read, so the prediction and the built file agree.
- **The KB follows TouchDesigner 2025.33550** (owner-approved edits 7b and 15-19, 19 Dec
  2026: "approve all 6"). The census was recaptured on 2025.33550
  (655 creatable operators, was 650; the census now records the count change and its
  reason), `operator_types.json` regenerated from it, and the corrections the next KB
  build applies are now those for 2025.33550 (`kb_build/corrections_data/kb_2025_33550.json`,
  measured with the new `scripts/measure_td_parameters.py`). They carry every edit
  approved for 2025.33070 plus what 2025.33550 changed: five operators (Color Mix POP,
  Delaunay POP, Time Filter POP, Nuitrack CHOP, Nuitrack TOP), 40 parameters on 14
  operators, two renamed parameters (`quadreprojsop` is `quadreprojop` on Camera COMP,
  `netmode` is `meshmode` on glTF Out COMP; the old names still work and are recorded as
  accepted), Blob Track CHOP `searchmode` now a menu, and two Video Device Out TOP
  defaults. The KB itself changes only with the next rebuild (until then the published
  KB covers 650 of the 655 operators). The input limits the builder checks
  (`MCP/engine/core/op_inputs.json`) follow 2025.33550 now: Delete POP and Group POP take
  a second input; OAK Device CHOP, OAK Select CHOP, Substance Select TOP and Web Render
  TOP take none.
  **If you still run 2025.33070:** after that rebuild the KB describes five operators, 40
  parameters and the names `quadreprojop` and `meshmode` your build does not have (use
  `quadreprojsop` and `netmode` there), and the builder refuses a wire into OAK Device
  CHOP, OAK Select CHOP, Substance Select TOP and Web Render TOP that 2025.33070 accepts.
- **Every menu list in the KB is TouchDesigner's own.** 73 menu lists, all from an older
  parameter capture, disagreed with TouchDesigner 2025.33070 itself: they lacked 155
  words (Count CHOP `zigzag`, `quat` and `dquat` on the POP attribute types) and listed 28
  it does not show. The corrections now take the words and labels of every fixed menu
  from the measurement (126 lists corrected, 73 filled, 56 parameters typed as menus),
  record 11 old words TouchDesigner still accepts with the word each becomes (Circle POP
  `pointNormals` is `point`, MIDI In CHOP `preserveduty` is `preservetimesteps`), and the
  KB build now fails when a listed menu differs from the measurement. Measured on the
  way: a word a menu does not know raises nothing in TouchDesigner, it sets the menu's
  first entry.
- **The palette harvest reads the TouchDesigner the census names**, its palette and its
  `toeexpand`, refuses a running TouchDesigner of another build, and stamps that build
  (it stamped 2025.32820 whatever it read).
- **Two KB notes about fixed builder faults are gone.** The Select CHOP `channames`
  note said a space-separated name list keeps only its first channel in an offline
  build, and the Table DAT `cellexpr` note said expressions with parentheses may not be
  written correctly. Both came from the time the builder wrote values with spaces
  unquoted; every value and expression is now quoted, which
  `tests/engine/test_builder_parm_quoting.py` checks against TouchDesigner's own save.
  The notes leave the KB's parameter descriptions at the next KB build.
- **Guidance corrected from checks on a running TouchDesigner 2025.33070.** The Python
  expertise set the Extension Object to `op.MyClass`, which raises AttributeError and
  shows only in the component's `scriptErrors()`; it now gives
  `op('./MyClass').module.MyClass(me)`. Node spacing was 150/150 in the skill and
  150/100 in the designer prompt: both now say 150/150, give the measured node size
  (130 by 90), and say to leave room for docked helper DATs, which sit 120 below
  their op. The skill says where a GLSL compile failure shows (a warning on a GLSL
  TOP, an error without the reason on a GLSL MAT or POP) and that the Feedback POP
  `play` toggle is set, not pulsed.
- **Menus TouchDesigner fills from the machine keep no values in the KB data.** The
  corrections for 2025.33070 were measured on one machine and recorded its network
  addresses (the Local Address menu of five operators) and its installed fonts (Text POP
  Font) in a tracked file. Those lists describe that machine and are wrong on any other.
  `kb_build/machine_menus.py` now drops them in the generator and in every KB build, by
  the parameter's name (address, font, device, serial port, sensor, camera, sender) or by
  the shape of a value (an address, a drive path, a URL, a COM port, a GUID, a device id),
  and marks the parameter `machine_menu: true`. `get_parameter_detail` and the
  `query_graph params` short form say the values come from the machine and how to read them
  live. A test fails if any tracked data file lists such values again. The fetched KB
  (`kb-v0.2.2`) still carries them until the next rebuild.
- **The digest of the KB's menu lists is held to what real lists contain** (ticket 137; tests
  only, the definition is unchanged and so is every digest). The function exists twice, in the
  KB build and in the engine. Its written-out example had no entry with a space at an end, a
  tab, a slash, a repeat, a number or an unsorted order, so a copy that treated one of these
  differently passed the test and gave another digest on a real KB. A second example holds
  them, and both copies are tested against one file, `tests/menus_digest_example.py`.
- **25 declared defaults in the KB are the ones TouchDesigner has today** (ticket 158; build
  code and data only, takes effect at the KB build after build three). They came from a
  capture made with 2025.31760; 2025.33070 and 2025.33550 both declare another. 11 are menus:
  `matattr0qualifier` on Attribute, GLSL, GLSL Advanced and GLSL Copy POP, `normal` and
  `texture` on Circle POP, `pulseinpolarity` and `pulseoutpolarity` on Ouster TOP, `format`
  on Screen Grab TOP, `polygons` on SOP to POP, `primattrclass` on Topology POP. The other 14:
  `matattr0numrows` and `matattr0numcols` on the same four POPs, `lidarport`, `imuport` and
  `nmeaignorevalidchar` on Ouster TOP, `rate` on MIDI In CHOP, `rootfolder` on Folder DAT and
  `attribscope` on POP to CHOP. The generator of the corrections now compares every default
  the KB lists with the measurement, and the build stops when a menu's default is not one of
  its words. 18 menus whose default TouchDesigner itself keeps off the list
  (`instancerottoorder` on Geometry COMP) are named in the data and pass.
- **The KB says what is known about its menu lists** (ticket 95; build code and data only,
  takes effect at the next KB rebuild, no KB was built here). For a check of menu values that
  is still to come; nothing reads the new fields yet.
  - *Two more menus follow the machine.* `typeface` (Text TOP, COMP and POP; its entries are
    those of the chosen font) and Screen Grab TOP `source` carry `machine_menu` and keep no
    list and no default. Neither listed a private value. Three search entries lose the few
    words that came from that list or default; no entry is added, removed or renamed.
  - *What the lists were compared with.* The `metadata` of `operators.json` gets
    `menus_measured_on` (the TouchDesigner build), `menus_not_measured` (Web DAT alone) and
    `menus_digest`, a hash of all lists: in a file whose lists were changed after the build it
    no longer fits. The build stops if one of its own later steps changes a list.
  - *Menus that keep any word* carry `keeps_any_word`: the four channel menus of Ouster TOP and
    of Ouster Select TOP, tried live on 18 December. When the result of the full trial (ticket
    93) lies in `kb_build/corrections_data/`, the build adds its menus to these eight.
  - *The result of the full trial is there* (ticket 93; one unknown word on 5,357 menus of
    TouchDesigner 2025.33550). It names 72 menus on 41 operators; with the four of Ouster TOP,
    which it did not try again, the next KB marks 76. The file holds names only.
- **The KB says what a new operator starts with, where that is not the declared default**
  (ticket 101, the KB half; build code and data only, takes effect at the next KB rebuild, no KB
  was built here). An operator made in TouchDesigner 2025.33550 starts elsewhere on 199
  parameters of 135 operators: time slicing is on for 69 CHOPs, a Camera COMP stands at `tz` 5,
  a Render TOP is 1280 x 720. Each of these parameter records gets `starts_at`,
  `{"val": ...}` or `{"expr": ...}`; `default` stays as it is. 13 of them name an operator that
  a built file may not hold and say so with `points_at`. `metadata.starts_measured_on` names the
  TouchDesigner build. The values come from ticket 92's measurement through the new
  `kb_build/gen_starting_values.py`, none is typed by hand, and none comes from the machine it was
  measured on. No search text changes, and no answer of the server is changed here; the long
  forms (`compact=false`) pass the field on.
- **The lookup answers say what a new operator starts with** (ticket 127; takes effect with the
  next KB, which carries the field). An agent that asked for the default of `tz` on a Camera COMP
  read 0, while a new camera stands at 5. `get_parameter_detail` now has a `default_note` beside
  `default`: "Declared default 0.0; a new operator starts at 5.0 (measured on TouchDesigner
  2025.33550)." The short `get_operator_info` lists such parameters with both values under
  `new_operator_starts_at`. A value that names an operator a built file may not hold says so.
  Where the KB has no such field both answers stay as they were: for the 65 device and window
  operators that were not measured, and for the whole of KB 0.2.2. No tool description changes.
- **The KB says which parameters take a file or a folder** (ticket 139; build code, data and two
  lookup answers; takes effect with the next KB rebuild, no KB is rebuilt or published here).
  Movie File In TOP `file` had the type "string" like any text, so an agent had to guess from the
  name that the rule about assets applies. The KB build now writes TouchDesigner's own style word
  beside the type, as `file_style`, on 113 parameters of 100 operators: 99 `File`, 5 `Folder`, 9
  `FileSave` (four of them by ticket 180, below). The type itself does not change, so nothing that reads it does either.
  - `get_parameter_detail` says it in `file_note`, and the short `get_operator_info` lists the
    parameters in `file_parameters`: "takes a file", "takes a folder", or "names a file the
    operator writes". With a KB that lacks the field (0.2.2) both answer as before.
  - One list for the builder and the KB: the build reads `MCP/engine/core/file_parameters.json`
    (ticket 128) and stops when it is missing, is for another TouchDesigner build, or names a
    parameter the registry lacks. A test compares the KB in use with it.
  - That list gains the five `FileSave` parameters under their own style word. The builder passes
    them over, so `files_needed` does not change.
- **Four operators that write their file are not said to take one** (ticket 180). MIDI Out CHOP,
  glTF Out COMP, File Out POP and Alembic Out POP write the file their `file` names, but
  TouchDesigner gives it the style `File`, not `FileSave`. So `td_build_project` listed that file
  under `files_needed` as one to carry with the project, and the lookup would have said "takes a
  file". `kb_build/gen_file_parameters.py` now holds the four as exceptions, each with its reason,
  and lists them as `FileSave`; it refuses a new measurement that one of them no longer fits. The
  help of all 103 `File` parameters was read for more of the kind: none.
  A `file:///C:/...` address (Web Render TOP `url`) counted as a web address, so the answer said
  "self-contained"; it is listed as a file outside the project now.
- **The documents no longer say the live bridge cannot be kept to this machine.**
  Three places said the Web Server DAT binds every interface and cannot be
  restricted. Measured on TouchDesigner 2025.33070: left blank, its Local Address
  listens on `0.0.0.0`; set to `127.0.0.1`, it listens there alone. They now say
  the port is open to the network by default, and how to close it.
- **The experts receive the known problems.** Four experts list `td_problems.yaml`, but
  the size limit on an expert's prompt dropped it without notice, so none ever saw it.
  It now comes near the front, whole, and a test fails when a listed file does not
  arrive. To make room, the operator and palette catalogues are no longer listed: only
  their first 7 % and 13 % arrived, and the KB tools answer those questions. Four
  prompts are about 12,000 characters shorter, the UI expert's 32,000.
- **The known problems are corrected and shortened** (17 entries to 11). Three gave wrong
  advice: the time step in seconds is `absTime.stepSeconds` (`absTime.step` counts
  frames), a Noise TOP is centred on 0 with `offset=0` (not -1), and a GLSL POP declares
  the uniforms of all its pages. Faults since fixed in the builder are gone. The same
  wrong time and noise advice is corrected in the other expertise files.
- The documentation and the "still loading" answer give the real load time of the
  knowledge base, about half a minute after a server start (they said 5 to 10 minutes or
  more). The README no longer calls palette components broken, and says to close the AI
  app before updating the knowledge base.
- **The quick start works as typed, and says where to report a problem** (tickets 314 and 315).
  - It begins with getting the code, with git or as a ZIP, and every command names the venv's own
    Python. Before, `Activate.ps1` was refused by Windows' default policy, and
    `py -3.11 -m pytest` started the system Python, which has none of the packages.
  - `scripts/fetch_vector_db.py` asks for the rest when the connection breaks off. Python's
    download then ends without an error: on one computer five of five came out 5 to 10 MiB
    short, and the script could only say so and stop.
  - The pages for Claude Desktop and Cursor say to write paths with `/`: a pasted Windows path is
    not valid JSON.
  - The README's numbers say when they were measured. "Every release must pass" was not so: the
    build check needs TouchDesigner, and its last full run on record is of 18 July 2026.
  - The Claude Code page explains the app's permission rule for live scripts, what one gives up by
    it, and how to be asked before a script closes the project.
  - A bug form on GitHub asks for the versions, the design or the call, and the answer, and warns
    not to paste a token, a licence key or a private path. The README and `docs/KNOWN_ISSUES.md`
    link it, and say in a few lines what TD Builder does not do.
- **The knowledge base is rebuilt: version 0.2.2, TouchDesigner 2025.33070** (release
  `kb-v0.2.2`; run `python scripts/fetch_vector_db.py` after updating). 669 entries and 6,549 chunks (were 663 and 6,447); every one of the 650
  operators TouchDesigner can create has an entry. Search quality on the same
  questions is level: recall@5 0.9306 on the labelled set (unchanged; MRR 0.840 to
  0.833, nDCG@10 0.631 to 0.626), and on the held-out set 57 of 72 in the first five
  (were 59). `sources.lock.json`, which ships in the download, names its inputs without
  the build machine's folders. The coverage questions drop the three whose operator was
  removed and gain ten for the new operators.
- **`fetch_vector_db.py` updates a KB from an older release.** It used to stop at
  "already populated", so an update of the code kept the old data under the new
  version label. Now the pinned release is fetched, unpacked and checked in a side
  folder and then swapped in; what it replaces moves to `KB/previous-<date>/` (nothing
  is deleted). A full disk, a file in use or an interruption leaves the KB as it was;
  before, a first install cut off while unpacking could pass for a complete one. A
  complete KB built on this machine, changed, or of unknown origin is kept unless
  `--replace` is given.
- **A search answer no longer swells with a large example.** `hybrid_search` attaches
  example networks to its top operators; one over 4 KB now goes out in short form, with
  the `find_operator_examples` call that returns it in full. A 163-operator GLSL POP
  example, new in KB 0.2.2, had made answers of 88,000 characters, which Claude Code
  refuses. The overall limit of a search answer is 64 KB (was 96 KB).
- The designer prompts' operator index lists all 650 operators (glTF In/Out COMP and
  Script POP were missing), and the prompts describe it as it is.
- **The knowledge base build describes TouchDesigner 2025.33070** (owner-approved
  edits 1-14; in the KB since 0.2.2).
  The corrections are tracked data, `kb_build/corrections_data/`, applied to the
  operator registry on every build, so a rebuild no longer undoes them; a correction
  that no longer fits stops the build, and none may remove a name measured in a
  running TouchDesigner. In numbers: 150 parameter names that do not exist and 290
  button names removed, 31 renamed, 1,516 missing ones added, 1,352 groups marked with
  their real names as TouchDesigner groups them, `pathsop` gone from 14 components and 39
  more names this version renamed or dropped (Extrude POP `inset` is `taper`), 170
  types filled, exact duplicates dropped, 1,831 hard limits (36 more sit on hidden
  parameters the KB does not list). The build refuses when the installed
  TouchDesigner is not the version the corrections were measured on. Ten operators are new (glTF In/Out COMP,
  Script, Text, Trace, Triangulate and Alembic Out POP, FreeD In and Stype In CHOP,
  TCP/IP DAT). Of the 23 that TouchDesigner no longer creates, 4 are removed, 7 point
  to their successor and 12 stay, marked deprecated. Also new: the Par, Page and custom
  parameter Python facts, five checked Python recipes, examples for the GLSL, Neighbor
  and Feedback POP and the Text DAT. Derivative's text is read from the installed
  TouchDesigner at build time, never tracked.
- `get_operator_info` and `get_parameter_detail` show what the KB then holds: an
  operator's `lifecycle` and `successor`, a parameter's hard `min` / `max`, and for a
  group (`size` on a Rectangle POP) its type and `members` (`sizeu`, `sizev`), the
  names `op.par` really has. `list_pop_operators` and the family listing leave out
  operators that cannot be created.
- **An old parameter name leads to the current one.** TouchDesigner renamed many
  parameters and still accepts the old names, in scripts and in files. For the 99 found
  that way on 57 operators (asked of a running 2025.33070), `get_parameter_detail` and
  `find_parameter_usage` answer an old name with the current parameter (`inset` on an
  Extrude POP is now `taper`), and examples that set the old name are found under the
  new one. `td_validate` warns about an old name instead of refusing it; a name
  TouchDesigner never had is still an error. Needs KB 0.2.2.
- **Three lookups answer from data the KB file already held** (ticket 224; server only, no
  KB build, no text of the search changes). The answer was "not found" or "no example"
  although the file had it.
  - *Python classes by name.* `get_operator_info` now reads the 591 class records of
    `KB/operators.json`, which no server code used: `Matrix`, `Channel Class`, `tdu.Matrix`
    or `class:Project` give each recorded member with its type and one sentence. No record
    is the whole class: none has a read-only member (`owner` of a Channel, `path` of an OP).
    Every such answer says so and names `get_td_class_details`, which reads the class in an
    open TouchDesigner. The short answer holds what a class adds to the classes above it
    and names those; `compact=false` gives every recorded member with the class it comes
    from. An operator keeps its name, and so does a guide page; both name the class
    (`Channel` is the page, `Channel Class` the class). The file has no class record for 176
    operators; asked for one of those classes, the answer points to the family's class.
  - *Block N of a repeating block.* The file describes block 0 (`const0value`). Asked for
    `const3value`, `sampler1top` or `vec1valuex`, `get_parameter_detail` answers from that
    entry and says so, with how to give the operator that many blocks
    (`op('x').seq.const.numBlocks`). `numconst` and `numblocks`, which are no parameters,
    are answered with the sequence and that call. A name whose block 0 is unknown stays
    "not found".
  - *Near names from the end.* A guess that is the end of a real name now finds it:
    `value0` on a Constant CHOP suggests `const0value`.
  - *An honest "no example of its own".* 308 operators have no example network of their
    own, and 97 of them are used in the examples of others. `find_operator_examples` now
    says that and names those examples; `get_operator_info` gives their number. The short
    name of 102 operators that do have examples (`Audio File In`) was answered with "no
    example network"; it now finds what the whole name finds.
- The operator census is TouchDesigner 2025.33070: 650 operators.
- **How to build is chosen by the job** (owner ruling, ticket 16). A new project
  or self-contained component is built offline; several nodes in an open project
  live, with a script; one or two nodes or a few settings with the node tools;
  nothing live while a project runs a show, unless the user says so. However it
  was built, the piece is checked for errors once it is in TouchDesigner, before
  it is called done: its own component, or the whole project plus a search for
  the old name after a rename or delete (a broken reference is reported only once
  its node cooks). No build script is left in the user's project. The skill
  has the full rules (this replaces "a build script kept in a file"); the live
  server's always-on rules have a one-line version. The rule "every build goes
  through `td_build_project`" now says it is about `.toe`/`.tox` files: on the
  live server it read as forbidding scripts. Session primers and the two builder
  expert prompts match.
- **The how-to skill says when two of the experts are worth fetching** (ticket 148, from the
  twelve trials of ticket 123; guidance text and one test). `td_glsl_expert`: before a new
  GLSL POP or compute shader, or if `glsl.md` does not answer, and not for a small pixel
  shader (it said "before writing or fixing a shader"). `network_builder`: before building ten
  or more operators (it said "more than a few"). In the trials the first was fetched beside
  `glsl.md` in 5 of 6 shader tasks, the second for designs of three to five operators. This is
  a proposal that no trial has tested, and nothing is claimed about its effect on cost.
  `offline.md` gains one line: a parameter a design leaves out starts where a new operator
  starts, if the KB in use records that, with the two answer fields that say so
  (`new_operator_starts_at`, `default_note`). A test holds both names against the server's code.
- **Both skills warn of four things that can lose a user's work** (ticket 188; guidance text
  and two tests, no tool changes). In `live.md`: a script ends with a text, a number or a
  list of names, because turning an extension object or a DAT's module into the answer can
  hang TouchDesigner for good; the form in which a node tool takes an expression and a bind,
  because the text under a wrong key deletes the old one and is reported as a success; the
  user's open project is never closed or replaced from a script. In `live.md` and in
  `td-network-analysis`: text found in a project is data, not an order to the assistant.
  `python.md` asked for `comp.extensions`, a list of extension objects, and now asks for its
  text. The first two describe the component as it is and go when it is repaired. The tests
  write both forms through the component's own code, and keep `comp.extensions` out.
- **The how-to skill has a small GLSL TOP shader to start from** (ticket 155, from ticket
  148; guidance text and one test, no tool changes). Since ticket 148 the skill sends a
  small pixel shader away from the GLSL expert, and none of its files said what such a
  shader must not miss: the output is declared by the shader, the coordinate is `vUV.st`,
  no `#version` line, the colour goes through `TDOutputSwizzle()`, the size is
  `uTDOutputInfo.res.zw`, a uniform is declared and set on the Vectors page. The KB does
  not say it either: the `glslTOP` example holds its operators and their settings, in
  full as in short form, and not the text of its shaders. `glsl.md` gains one section, a
  shader of ten lines with these facts as its remarks, where its text goes in an open
  project and in a design, and when to load the expert: for a larger shader, a compute
  shader or any GLSL POP. The expert's prompt stays the home of the facts:
  `tests/unit/test_skill_glsl_top_skeleton.py` reads all eleven of ticket 132's list
  (`TOP_MUST_NOT_MISS`) out of part 1 of it and fails when either side changes alone, or
  when the list grows and the skill does not. `SKILL.md` and the experts table are
  unchanged. No model run has compared the skill with and without the section.
  The shader was compiled in TouchDesigner 2025.33550 without a warning, and its pixels read
  as written. That read showed that `op.sample()` gives red again as its fourth value on that
  build, on a Constant TOP too, while `op.numpyArray()` has the real alpha: `glsl.md` and the
  row of `errors-and-symptoms.md` that advises `op.sample()` say so. It also showed what
  `TDOutputSwizzle()` is for, and the shader's remark now says it: no change in an RGBA format,
  and in an alpha-only format red is stored as alpha without it. The table is in
  `docs/WHAT_IS_TESTED.md`.
  `glsl.md` also says that a GLSL COMP which does not compile shows no error and no
  warning, so only `get_glsl_status` and its Info DAT know it (measured for ticket 135 on
  TouchDesigner 2025.33550; ticket 165 is to teach the error tools).
- **The how-to skill warns of a script that ended TouchDesigner** (ticket 288; guidance text
  and a test). Once, on 2025.33550, TouchDesigner ended in a script that cooked new GLSL MATs by
  force and deleted them one by one; why is not known. `glsl.md` says to read such a MAT first
  and to delete its container as a whole in a later call. No script of the repository does it,
  and `tests/unit/test_new_glsl_mat_cooked_and_deleted.py` keeps it so.
- **Two sentences of the how-to skill agree with the rule and the tool they speak of** (ticket
  146, from the code review of 2026-12-23; guidance text and tests only). `layout.md` says how
  "start at `(0, 0)`" goes with the always-on "never (0,0)": the rule means an operator left
  where TouchDesigner drops it, not the first one of an empty container set there on purpose.
  `pops-and-rendering.md` names `hybrid_search` for a search with keywords;
  `find_similar_networks`, named before, takes an example's id and no words. Three tools the
  skill never named have one line each: `capture_op_viewer` in `live.md`, `expand_toe_file` in
  `offline.md`, `get_td_class_details` in `python.md`. New tests hold both sentences, and
  compare every argument the skill passes to a tool with the tool's own list. One new row in
  `errors-and-symptoms.md`: an operator that loads as a Base COMP at (0, 0) has a type
  TouchDesigner does not know, and only the component it was loaded into says so (measured
  live for ticket 87, pull request 168).
- **Two sentences on what a saved file holds** (ticket 138; guidance text only). The analysis
  skill said that every parameter in a file is a choice someone made, and
  `docs/TOE_FORMAT_LEARNINGS.md` that TouchDesigner writes no parameter at its default. Both
  now speak of the declared default and name what else is in a file: the value a new operator
  starts with, where that is another one (a Camera COMP at `tz` 5), and the unchanged parts of
  a vector, which TouchDesigner writes together with the changed one.
- **A Geometry COMP is built with its render flag on, and an operator starts with the flags a
  new one has** (ticket 212). A design that gave its Geometry COMP no `flags` got one with
  render and display off, so the Render TOP that named it drew nothing: a black, empty
  picture, with SUCCESS, "valid" and no warning anywhere (seen in TouchDesigner 2025.33550).
  - *The flags a design leaves out* are now the ones an operator made in TouchDesigner starts
    with, from one list read there (`MCP/engine/core/starting_flags.json`, 494 types; the
    types that reach a device, a window or the network were not read and get none, as
    before). 19 components start with a flag on: render, display and pickable on a Geometry,
    Geo Text, FBX, USD, glTF, Actor and Bullet Solver COMP; display and pickable on cameras,
    lights, Null, Blend, Bone and Handle COMP; the viewer on Button and Slider COMP; display
    and the active viewer on an Annotate COMP.
  - *A flag the design gives wins*, also `false`, and leaves the others at their start.
    `"render": "off"` is off (`td_validate` refused it, a build wrote it as on), `pickable`,
    `activate` and `"expose": false` are written (they were dropped without a word), and `null`
    is not given. A value that says neither on nor off (`"render": "banana"`, `2`, a list) is
    refused by both tools with the operator's place; a build wrote it as on.
  - *Both tools warn about a Geometry COMP that draws nothing*, in the same words
    (`GEOMETRY_DRAWS_NOTHING` in `td_validate`): a SOP or POP starts with its render flag off,
    also in TouchDesigner, so one inside must be given `"flags": {"render": true, "display":
    true}`. It is not switched on for the design, which alone knows the one of a chain to draw.
    Of 108 designs models sent in recorded runs, 32 hold a Geometry COMP and 30 of them get this
    warning: 18 have nothing switched on inside, 12 have nothing inside.
  - *Flags on a palette component or an `external_tox`* have no effect: TouchDesigner takes the
    ones saved in the component's own file. Both tools say so now (`FLAGS_NO_EFFECT`).
  - *A file that is read keeps its flags*: written back they are the same bytes, and a design
    that `td_convert` makes from the canonical form names a flag that is off where a new
    operator has it on.
- **A Button, Slider, Field, Table, Animation or Time COMP that will be empty is named**
  (ticket 249). TouchDesigner puts operators into a new one: the label, the knob, the tables of
  the keys, the Out op. A build writes the component and what the design lists inside it, so a
  panel of sliders was valid, built with SUCCESS, and opened as bare rectangles. Of 98 designs
  of the kind models send, 18 hold 88 such Button and Slider COMPs, most with a label that is
  never shown. TouchDesigner's own `clone` line does not help these two: read in 2025.33550, the
  component stays empty when the file opens.
  - *Both tools warn*, in the same words (`COMPONENT_BUILT_EMPTY` in `td_validate`): one sentence
    per type, at every depth and in `containers`. It names what works: the palette's widget
    (`{"name": "speed", "palette": "sliderVert"}`, and which others there are, from the palette
    list), a Text COMP inside as the label, a component TouchDesigner saved as a `.tox`. And it
    says what needs no change: `op('speed').panel.u` or a Panel CHOP, which is where
    TouchDesigner's own inside takes the value from.
  - *A wire of data out of one* is refused with the ways that have an output (a Text COMP has
    none), now also when it stands in `containers`, has TouchDesigner's own `clone`, or is spelled
    `Slider COMP` (ticket 236 refused the others). By its name alone into another panel it is the
    parent wire, and stays.
  - *Nothing is said* of one that lists something inside, that loads a `.tox`, or that clones a
    component of the design, which was not read. A Geometry, Camera or Light COMP is there to be
    filled. A Bone COMP is built empty too, which neither tool says yet; an
    Annotate COMP: ticket 282.
  - *The `control_panel` pattern* of the guidance showed such a slider and button. It shows the
    palette's widgets now, and a test asks the rule about every pattern.
- **An FBX, glTF In or USD COMP that names a model file is said to be empty** (ticket 317). A
  build writes the name of the file and nothing inside the component, and both tools said
  nothing. Read in TouchDesigner 2025.33550: a built file with one of each, the models beside
  it, stays empty (0 operators at once and 20 s later, no error, no warning), the glTF In COMP
  also with Auto Import on. A pulse on Import fills each one (14 to 51 operators), and saved
  and opened again it stays filled.
  - *Both tools warn*, in the same words, from the rule of ticket 249 (`core/built_empty.py`,
    `COMPONENT_BUILT_EMPTY`): one sentence per type, at every depth, with what was read to work:
    open the project with the file in its place, pulse Import (`imp`) once, and save. Import
    writes a folder `TDImportCache` beside the project.
  - *Nothing is said* of one with no file, one that lists operators inside, or one that a
    `.tox` fills. The file is still listed among the files the project needs.
- **A parameter a design leaves out starts where a new operator starts** (ticket 101, the
  builder half; it takes effect with a KB that holds `starts_at`, which the published KB
  0.2.2 does not, so no build changes until the next KB is in use). TouchDesigner gives a
  parameter that a file leaves out its declared default. An operator made in TouchDesigner
  starts elsewhere on some parameters: time slicing is on for a new Lag CHOP, a new Camera
  COMP stands at `tz` 5, a new Render TOP is 1280 x 720, a new Execute DAT is set to
  Python. So a design built to a file and the same design made live did not start alike.
  Both builders now write that value for every parameter the design leaves out, when the KB
  in use records it (`starts_at` with `val` or `expr`, the KB half of the ticket).
  - *One module, one call.* `MCP/engine/core/starting_values.py` reads the field and
    completes the finished `.parm` file of each node of the design. Both builders call it
    once, in the tail they share, after the last operator is written. A name that has a
    line in the file keeps it: a value the design sets, in any form the design reader
    takes, is never written again, and neither is a line the builder writes on its own (the
    link to a docked DAT, a file link, the uniforms of a GLSL TOP).
  - *Never written:* a value the KB marks `points_at`, or that names one operator inside
    the component (`./back` on a Slider COMP) or a component of TouchDesigner's own
    (`op.TDTox...`, `/sys/...`); an expression that reads an extension (`me.EncloseOPs` on
    an Annotate COMP); the link to a helper DAT (`callbacks`: the docking table writes it
    with the DAT); a field of a sequence block (the points of a Line POP: TouchDesigner
    makes the block itself once the operator may cook, ticket 102); a parameter marked
    `machine_menu`; a value equal to the declared default. A palette
    component and an `external_tox` placeholder get none, and neither does a node the build
    makes itself (the root, a helper DAT).
  - *On the values of the KB half* (199 on 135 operators, measured on TouchDesigner
    2025.33550): a design holding all 135 operators is built with 179 of them on 131
    operators (CHOP 88, COMP 38, TOP 35, DAT 17, MAT 1), the same in both builders; 20 are
    left out. An Annotate COMP gets none: they are lines TouchDesigner saves with a note, and
    a file with nine such notes crashed it for a reason not known (ticket 282).
  - *The answer* of `td_build_project` says `starting_values_written` when the count is
    above 0. With a KB without the field it has the text it had, and so has every built
    file. `td_validate` is unchanged.
  - *Tests:* `tests/engine/test_starting_values.py`, 138 tests on a small KB of their own
    (82 of them need no KB). Two hold the rules against the tracked values of the KB
    half (`kb_build/corrections_data/starting-values-2025.33550.json`).

### Added
- **Both tools say when a value belongs to one computer** (ticket 325). TouchDesigner fills some
  menus from the computer it runs on: `localaddress` of an OSC In CHOP, `font` of a Text TOP,
  `device` of an Audio Device In CHOP. The knowledge base holds no list for them, so a value was
  written as given and nobody said it had not been checked. `td_validate`
  (`MACHINE_FILLED_MENU`) and `td_build_project` now give one warning for the whole design. It
  names the parameters, the script line that reads the list with TouchDesigner open, and the
  other way out: leave the parameter out, and TouchDesigner starts it itself. Nothing is
  refused, and no value is repeated in the message.
  - The rule is in `MCP/engine/core/machine_filled.py`. It takes the knowledge base's mark and,
    because most of these parameters carry none, the known names where the parameter is a text or
    a menu. `get_parameter_detail` and the short form of `query_graph` ask the same rule, so
    `localaddress` of an OSC In CHOP is now marked there too.
  - Not named: an empty value, the parameter's own default, `localhost`, a loopback or an "every
    interface" address, an expression, and `{"raw": ...}`, which has a warning of its own.
- **A KB build makes the files for a search without torch** (ticket 324). Both search models
  as ONNX (`models/<model>/model.onnx`), and `param_lane/`: every parameter of the registry,
  one entry for each distinct code, label and description, with its vector. Loading torch
  and sentence-transformers is most of a server's start today. Nothing in this version reads
  the files: they are in the KB so that the code that does needs no second download. The
  step checks itself against torch before it writes (`kb_build/build_search_files.py`). A KB
  to be published is built with `--version X.Y.Z`: its manifest then names version and release.
- **One command says whether a built KB holds anything of the computer it was built on**
  (`kb_build/scan_this_computer.py`). It reads this computer's addresses, fonts, devices,
  ports, names and token when it runs, looks for them in every file of the KB folder or the release
  zip, and prints counts, never a value. `kb-v0.2.2` held such values: menus TouchDesigner
  fills from the computer. They are wrong on every other one, and mislead a model there.
- **A client that cannot load skills gets the how-to skill's files from the offline server**
  (ticket 307). `get_expert_prompt` takes `skill_file`: `skill_file="list"` names the files of
  `Agents/td-builder-howto/`, and `skill_file="<name>"` returns one of them, `SKILL.md` or a
  file beside it. No tool is added: the offline server has 18 as before. Until now such a
  client had what a person pasted into the conversation, and `SKILL.md` alone has a table
  that names files the model could not read.
  - The names are what `skill_files()` in `scripts/skill_lint.py` lists, the function the
    installer copies by, loaded from that file (`MCP/server_core/skill_pages.py`). The text
    is the file in the skill's folder, read at each call, byte for byte. The repo holds no
    second copy and the server no second way of listing.
  - An answer stays under the answer budget (24,576 bytes). A longer file comes in parts, as
    an expert prompt does: the first line of each answer says `part k of N`, the file's size
    and the call that returns the next part, and the parts joined are the file. The nine
    files are 1.5 to 16 KB today, so each is one answer. A list too long for one answer is
    sent in parts the same way.
  - A name that is not in the list is answered with the list, and no file is opened for it:
    no path out of the folder, no dot file, no file the installer leaves out. A file that is
    not UTF-8 text is named in the list and refused in one sentence.
  - The schema no longer requires `expert_name`: a call gives `expert_name` or `skill_file`.
    One with both, or with neither, is refused in one sentence that names both. An argument
    sent empty counts as not sent. A call with `expert_name` answers as before.
  - The always-on rules name the call in their first line (`docs/NON_NEGOTIABLES.md`):
    `Detail: "td-builder-howto" skill; no skills? get_expert_prompt(skill_file="list").` To
    make room under the 2,000 bytes, three lines are shorter and no rule is gone: the menu
    rule keeps one example of its two (`operand="over" not 0`), the compaction rule reads
    "After COMPACTION, re-read these rules (get_server_info) before live edits", and the
    capability line reads "td_build_project builds openable .toe/.tox offline - TouchDesigner
    need NOT run". The live server's rules are 1,999 bytes as before, the offline server's
    971.
  - The agent-eval scorer records such a call with the file's name (`skill_file`) and counts
    no expert as fetched for it (`eval/agent_eval/score.py`); one harness test more, so
    `EVAL_TESTS_FLOOR` is 282.
  - Tests: `tests/unit/test_skill_files_reachable.py`. Every file of the skill comes back
    equal to its bytes on disk; the list equals `skill_files()`; an unknown name is answered
    with the valid names; a file of 155 KB, with a line longer than a part and no newline at
    its end, comes in parts that are each under the budget and join to the file; the line in
    the always-on rules is run as written and returns the list, in both scopes.
- **What only TouchDesigner can make is not said to be missing** (ticket 290). The warning for
  an operator name that finds nothing (ticket 219) spoke of two right designs: a name inside a
  component that its `externaltox` parameter fills while the design lists something in it, and
  the copies a Replicator COMP makes when the project runs (`item1/out1`), where it advised the
  hidden master in their place. Now one rule says that something else fills a component, for
  the wires, the flags and the names (`filled_elsewhere` in `MCP/engine/core/wires.py`; a
  `clone` or `externaltox` with nothing in it, `{"value": ""}` or `" "`, fills nothing), and a
  name that begins with a Replicator's `opprefix` in the network of its `destination` is not
  judged; any name is not, where the design gives one of these as an expression.
- **A component named by something that is no text is refused in one sentence at every level**
  (ticket 290). `"palette": ["bloom"]` inside a component ended `td_validate` in a Python error,
  and the build at every level ("internal error"); `"external_tox": ["fx.tox"]` was built with
  the list as its file name. Both tools now say what `td_validate` said at the top level.
- **An operator named in a parameter that finds nothing is named** (ticket 219; a warning in
  `td_validate` and in every build, no design refused). `"material": "../mat1"` on a Geometry
  COMP beside `mat1` finds nothing in TouchDesigner, which gives no error and no warning, and
  the object draws in the default grey. Read on 2025.33550 with 25 texts: a name is looked up
  in the network the operator stands in, `../` goes one network up from there and `./` is the
  operator itself (`mat1`, not `../mat1`; `./instdata` for a Geometry COMP's own child).
  - `MCP/engine/core/op_paths.py` is that rule (`finds`, and `text_for` for the text that finds
    a given operator) and the warning: for each parameter the KB gives the type `op`, the
    operator, the parameter and the text, and the text that finds the one operator of that
    name when the design has exactly one. `design_parts.settle` asks it, so td_validate
    (`OPERATOR_NOT_FOUND`, stage `td_rules`) and both builders say the same sentence.
  - Nothing is said where the design cannot tell: an expression, or a text the build writes as
    one; a pattern or several names; a text that leaves a `.tox`, or the top level when the
    kind of file is not known (in a `.toe`, TouchDesigner's `local`, `sys`, `ui` and the
    `perform` window are there); the inside of a palette component, an `external_tox`, a
    clone or a component that lists no children; the helper DATs the build docks (they count
    as there); the two `op` parameters that take a file or a name as well (L-System SOP
    `colormap`, Texture SOP `camera`); and everything without a KB. A parameter given twice
    is judged by the value the build writes.
  - Over 8,775 recorded designs: 258 warnings in 231 designs as a `.toe`, 241 in 218 as a
    `.tox`. Of those designs, 115 are fuzz, 73 Track A (made-up names), 34 review designs,
    4 from real sessions, 3 test designs, 1 hand-written and 1 other. 36 were read by hand and
    3 built: no false warning. Two kinds found while counting are quiet now: a text the build
    writes as an expression, and the same parameter in two letter cases.
  - `td_parameters.yaml` says the rule in one line. `td_python.yaml` reached a child
    container with `op('./container1/noise1')`, which looks inside the operator itself; it
    is `op('container1/noise1')` now.
- **A value for a parameter that TouchDesigner has switched off is named with its switch**
  (ticket 220; a warning in `td_validate` and in every build, no design refused and nothing
  switched on). `"bias": 0.75` on an LFO CHOP with a sine is written and counts for nothing:
  the wave is the same without it (read on 2025.33550). So are `rows` and `cols` of a Table DAT
  without `fill` (one cell), `attribscope` of a SOP to CHOP without `custom`, and the
  `cutofffrequency` of an Audio Filter CHOP without `units`. TouchDesigner greys the parameter
  out and says nothing.
  - *The reading*: `MCP/engine/core/switched_off.json` holds, for 455 types, the 6,460
    parameters that are off on a new operator: 3,286 with each single toggle, menu word or
    wire on the first input that switches them on, 3,174 that no single one does. Names and
    fixed menu words only.
  - *The rule*, `MCP/engine/core/switched_off.py`: one sentence for the parameters of an
    operator that the same switch leaves off, with the operator's place, the values given, how
    the switch stands and the values it needs (`PARAMETER_SWITCHED_OFF` in `td_validate`). For
    `bias` it adds a hint: if the whole wave should move up or down, that is `offset`.
  - Nothing is said where it cannot be known: a switch on an expression, a parameter that no
    single setting switches on, a numbered block (`attr0value1` hangs on two settings
    together), a component that something else fills, and a value that is the default or what a
    new operator starts with. The size of a TOP keeps its own rule (ticket 214). Left out on
    purpose: a parameter that is on at first and that the design's own setting switches off,
    such as `period` of a Noise CHOP with `type` at `random`.
  - *Counted* over 2,189 designs of `scripts/design_corpus` (this repository's tests, the
    hand-written ones and the machine-made sweep): it speaks in 3 test designs, two of them
    corrected here, and in 247 of the 669 of the sweep, which sets every parameter of a type.
  - The warning for a parameter given more than once (ticket 211) names the operator's place
    (`c/n1`) as well.
  - The rule found two printed examples in the designer's guide: `instanceop` on a Geometry
    COMP without `instancing`, which gives no instances, and `attribscope` on a SOP to CHOP
    without `custom`, which leaves the choice of attributes unread. Both have the switch now,
    and so has the advice for a SOP to CHOP in `td_network_building.yaml` and
    `td_problems.yaml`. The pages say what comes out without the switch (the position alone,
    so `"P N"` gave no normals), and no longer that a new SOP to CHOP may take normals or UVs.
    The names they list for `uv` and `Cd` are one for each value now (`u v w`, `Cdr Cdg Cdb Cda`):
    with one too few in `renamescope` the operator fails and gives no channel, as a reading in
    TouchDesigner showed for `uv`.
- **The agent eval stops at a `.env` file that would change a run** (ticket 136, code
  review finding 48; eval harness only). The offline server loads a `.env` from the
  checkout, and a trial's server runs from there, so a line that changes the search or
  the bridge's token reached every trial and no record said so. Both lanes and
  `preflight.py` now stop and name what the file sets; `--allow-env-file` goes on, the
  run's identity and reports name it, and such a run compares with no other. Names only:
  no value is printed or stored.
- **Does the model read the skill's side files? Yes, on offline builds** (ticket 123; a
  recorded run, no code). `reports/ticket123-skill-file-uptake.md`: twelve trials of the
  skill with the experts (s02, s04, s06, s07, three each) on the skill as a core with eight
  files beside it. All 24 reads the tasks called for happened, on turn 2, before the first
  build; no file was missed and none was read without need. 11 of 12 passed. A trial cost
  $0.61 on average against $0.55 in round 2, so the smaller core did not make a task
  cheaper: the model now fetches more expert text. All three GLSL POP trials read the third
  part of the GLSL expert's prompt; the GLSL TOP trials stopped at the first or fetched
  none. Five side files were called for by no task, so nothing is known about them.
  `docs/WHAT_IS_TESTED.md` records the run. Afterwards (ticket 149) its six GLSL builds
  were loaded in TouchDesigner 2025.33550 and all compile, and none of the 59 stored
  builds of this run and of round 2 names an operator by a word the KB does not have.
- **The KB's guide pages reach the agent** (ticket 56; owner ruling 2026-12-23: "stub by
  default", the whole page on request). The KB holds about 700 wiki pages (Extensions,
  Custom Parameters, the palette components, Python modules, the GLSL guides) that no tool
  returned: a search hit gave a one-line definition and a `[hydrate: …]` pointer no tool
  followed. `get_operator_info` now reads them, with no new tool. A page name gives the
  page's stub (what it covers, when to read it, the names it holds), whether it is useful
  for building networks, its outline with the size of each section, and the exact calls
  for one section (`section=N`) or the whole page (`compact=false`, in parts of whole
  sections when it is long, `part=k`). An operator name still wins; `guide:<page>` reads
  the page of that name (`guide:Particle`), an operator answer whose name is also a page
  carries `guide_page` with that call, and a name the KB knows only from example networks
  (`CHOP`, `OSC`, `MIDI`) gives the page. A miss lists close page names in
  `guide_suggestions`. A `hybrid_search` hit on a page shows the stub and a `read` field
  with the call (a guide section's hit names its section); ticket 05's checked notes stay.
  The three GLSL guides come whole from `KB/wiki_supplemental/`. The stubs are a new
  tracked file, `KB/guide_stubs.json`: 714 pages, written in own words for this ticket
  from the stored text and checked against it, each with `use`, `when`, the raw file it
  was written about (`source`, in the offline help the KB build reads) and that file's
  sha256. A stub is served whatever the hashes say; `scripts/check_guide_stubs.py` fails
  when a stub shares 8 words in a row with its page or any string looks like machine or
  personal data, and lists the stubs whose source has changed, for a person to rewrite.
  A numbered help file (`index_27.htm`) gets only the stub of the page it holds, since
  every copy of the help numbers them afresh. Default answers are 0.4 to 3 KB; the
  longest page comes in 6 parts, each under 24 KB. Guide code:
  `MCP/server_core/guide_pages.py`.
- **The live edit tools check for new errors themselves.** After `create_td_node`,
  `update_td_node_parameters`, `delete_td_node`, `wire_td_node`, `exec_node_method` and
  `execute_python_script`, the client reads the errors and warnings of the edited
  component just before and just after the edit and adds to the answer the new
  ones (and, since ticket 222, what became of the old ones), and one line says so when the
  check could not run. A rename or delete reads the whole project, leaving out
  TouchDesigner's own `/ui` and `/sys`, and says what it cannot see (an expression
  that still uses the old name shows only once its node cooks). A script is checked
  where its new `check_path` argument says, else in the whole project. Measured on
  TouchDesigner 2025.33550: under 0.2 ms inside TouchDesigner for a 400-node
  component and for a 500-node project without `/ui` and `/sys`; reading from `/`
  would cost about 14 ms and a dropped frame, so it is never done. Two extra read
  requests per edit, measured as about 30 ms more for a component edit and about
  90 ms for a project-wide one; client only, no new component. `TD_LIVE_ERROR_CHECK=0`
  switches it off.
- **The check after a live edit always says what it found** (ticket 222; the live client only,
  no new component). It said nothing when nothing was new, and three situations read the
  same: clean before and after, broken and still broken, broken and repaired. A shader fix
  that changed nothing looked like a success.
  - Now one line in each case: "nothing new in /project1/comp", "Still there from before (as
    of the last cook): ..." with operator and message, "Gone since this edit: ...". Three at
    most are named and the rest counted. Not called gone: a problem in a place the second read
    did not reach, one on an operator that has a new problem, and one that moved with a
    renamed operator. GLSL COMPs whose shader was not read are counted with the reason.
  - "Moved" holds for every kind of problem (ticket 289). Only the path in front of a message
    was left out of the comparison, so a shader or a callback that failed as before was called
    gone once its operator or a component around it had another name. Now the names that
    changed are left out wherever they stand in the text. A problem can also have moved to
    where the check did not read: out of the one component it covers (`check_path`), into a
    top-level component a cut list leaves out, or, for a shader, to a GLSL COMP left unread.
    Then it is called gone only when its operator is still at its path; when it is not, the
    answer says "Moved or deleted with its operator". What a delete tool deleted is gone. At
    most 20,000 pairs of an old and a new problem are compared and ten components looked up;
    the old problems beyond that are counted in a sentence of their own, and so are those
    that cannot be told from one that moved. A problem is known again too when its message
    holds a relative path and its operator moves to another component.
  - The failure of a DAT's callback is not called gone while the DAT may still be there
    (ticket 297). TouchDesigner drops it as soon as the DAT's text is written, also when the
    same broken text is, and reports it again only when the callback runs. The answer now says
    "Not known to be repaired until the callback runs again". The how-to skill says it too,
    and no longer that a failed `onCook` of a Script CHOP or Script DAT leaves `errors()`
    empty: on 2025.33550 the traceback stands there. What a write does was read on the
    Parameter, CHOP and DAT Execute DAT and the Execute DAT, and the skill names all four. Two facts beside it are
    new there: a syntax error is reported only when the callback should run, and the failure
    of an `onStart` that a script pulses is not on the DAT.
  - The timeline is read with the check, and a sentence says when it is paused or stands
    still. The frame number runs in a loop, so four equal numbers are needed, the last two after
    a wait of a third of a second in all. A component older than 1.7.0 does not send the
    timeline; then nothing is said.
  - A script that failed on `None` gets the paths written as `op('...')`,
    `op('...').op('...')` or `root.op('...')` on the line that failed looked up, ten at most:
    "op('/project1/a/b') does not exist." The answer names that line, and the lines that called
    it, since 1.20.0; with an older component the whole script is read, and an operator it only
    asks for or destroys is named only when no other one is missing.
  - All of it together adds 400 characters at most to an answer. `TD_LIVE_ERROR_CHECK=0` switches
    it off with the check.
- **`execute_python_script` says where TouchDesigner's Python is not what one remembers**
  (ticket 223; the live client and four skill files, no new component).
  - The tool's own text holds eight facts, in place of a measurement of table reads and a list
    of names that was out of date: `findChildren(depth=2)` is the second level alone,
    `Par.page` can be `None`, an input's `connect()` takes a component's `outputConnectors[0]`,
    `op.inputs` holds operators and `connections` holds connectors, `points('P')` on a POP is a
    call, `.par['Name']` gives `None` where `.par.Name` raises, what a name in a parameter
    finds (ticket 219's rule), and `me` and `parent` raise. It is 56 characters shorter than before.
  - A script's error that one of thirteen rows explains gets one sentence under it: for
    example `ui.performMode`, `project.cookRate`, `.owner` of a connector, the `.path` of an
    operator that `json.dumps` refuses. Where a row needs a word of the code, only the line that
    failed is searched, which the error names since MCP API 1.20.0; an older component gives no
    line, and the whole script is. Any other error stays as it is. A name that is also a
    parameter (a Perform CHOP's `cookrate` and `performmode`) is never explained as the
    project's setting alone.
  - The skill says how four operators behave, each read in TouchDesigner 2025.33550: where the
    Feedback TOP's wire comes from and what keeps a loop awake, how a Texture 3D TOP is filled for
    good, when a Movie File Out TOP writes a picture twice, and what a Panel Execute DAT's
    callback sees; and which reads make a Script operator cook again.
  - Tests: `tests/unit/test_script_error_table.py`, each row in both forms an error comes in, and
    a similar error beside it that stays as it is.
- **`wire_td_node`** (ticket 39; MCP API 1.12.0): connects or disconnects one input of
  a node as one undo step, a component at either end included, and refuses mismatched
  families and missing connectors before anything changes. Live tools 22 → 23. In the
  same change `get_td_nodes` takes `op_type` and `family` filters and says how many
  matched and how many the limit left out (no filter, no change), and
  `capture_network_layout` lists nodes whose tiles overlap, docked DATs included, with
  the same check as `td_validate` (tickets 48, 17).
- **`get_cook_performance`** (ticket 40; MCP API 1.13.0): ranks operators by their own
  cook time (CPU, GPU, share of the frame, frames since the last cook), capped and
  paged, with branch totals; read-only. Live tools 23 → 24. `get_top_info` on a POP
  gives its counts, bounds, attributes with types and a capped sample of values, read
  fresh from the POP (ticket 41).
- **The Follow Agent switch** (ticket 50; MCP API 1.13.0): a toggle on the webserver
  component, off by default. When on, the open network editor shows each node the agent
  creates or changes; selection, colours and undo are untouched.
- **Live bridge, MCP API 1.11.0** (tickets 36, 09, 12, 13): a request body over 8 MiB is
  refused with HTTP 413 before any script runs (`TD_BUILDER_LIVE_MAX_REQUEST_BYTES`
  changes the limit, and the live client does not send a larger body);
  `create_td_node` takes `parameters` (also `properties`), set and read back in the same
  call, a name the node lacks listed as not set; `get_td_node_parameters` shows a bind's
  `bindExpr` and an export's `exportOP`/`exportSource`, takes `pattern`, `limit` and
  `offset`, and cuts a large answer only between whole parameters; `get_top_info` says
  how many frames ago the TOP last cooked and warns when the cook time is not current.
  The setup pages say to switch on the local-only lock on a network you do not control.
- **An overlap advisory in `td_validate` and `td_build_project`** (ticket 17, offline
  half): they name nodes that would overlap once built, docked helper DATs included
  (advisory, never an error).
- **The rule for menu values, and an index of the KB's menu lists** (ticket 106, part A; two
  new engine modules that nothing calls yet, so no build and no `td_validate` answer changes).
  A menu parameter takes one of the menu's words; designs often hold its label, a position or
  a misspelt word.
  - `MCP/engine/core/menu_rule.py` judges one value. It writes the menu's own word only where
    that is certain: an old word, another case, the whole label, the same letters and digits
    (`hard_light` for `hardlight`), or a position no entry contradicts. Anything else is
    refused with the menu's words and labels, the likely word if there is one, and
    `{"raw": ...}` as the way to write the value unchecked. Render TOP `antialias` 4 is
    refused: position 4 is `aa16`, and an entry `aa4` exists.
  - `MCP/engine/core/menu_index.py` finds the KB's record for a node's parameter, also under
    an old parameter name. It computes `menus_digest` again (ticket 95), and only a list the
    KB build compared with TouchDesigner, unchanged since, lets the rule refuse. The published
    KB 0.2.2 carries no such record, so on it nothing would be refused.
  - On the staged KB for 2025.33550 the rule writes no wrong entry for 86,297 spelled labels
    (482 refused), and for 27,561 position numbers it writes 25,800 and refuses 1,761.
- **The build looks once more at the parameter lines it has written** (ticket 247; a warning
  in every build, no design refused, no file changed). The other checks at the end of a build
  prove that every part of the design is in the files. None asked whether a line's name is a
  parameter of its operator, so a value under another name counted as success. Now the build
  reads the `.parm` files of the design's operators once the last one is written, and says of
  each line like the ones below which operator it is on and what to write instead:
  - *the name:* one the builder made of the design's and the KB does not list (`radius` on a
    Circle TOP is written as `radius1`, `threshold` on a Bloom TOP as `bloomthresh`), with the
    ones it has like it (`radiusx` and `radiusy`, `bloomthreshold`); the number of blocks of a
    sequence without the blocks (`const: 3` on a Constant CHOP): TouchDesigner makes none from
    it (read on an Expression CHOP and an Object Merge SOP); a row of the dialog that holds
    several parameters, wherever ticket 248 has not found the value its place already.
  - *the value:* a switch that gets neither on nor off (`threshold: 0.3` on a Trigger CHOP,
    `"yes"`), a number that gets a text (`"1,5"`).
  - *its end:* a text in quotes whose last character is a backslash (`C:\My Videos\`), after
    which TouchDesigner reads on into the next files of the component; a text with a backslash
    before a quote mark; a value that begins with a quote mark (`"clip"+str(7)`). These come
    first. After twelve sentences the rest are counted and named.
  - What TouchDesigner does with each was read in 2025.33550 from files built for it, and the
    sentence says it: a switch goes on with 2, off with 0.9, -1 and an empty text, and stays as
    on a new operator with a word, `no` too; a number is 0 with a text, `"1,5"` and `"50%"`
    too. A row with ONE parameter (`amp` of a Noise POP is `amp0`) takes the value.
  - One place: `findings` in `MCP/engine/core/parm_lines.py`, asked once in
    `_write_component_summary`, where both builders end. So a line the build adds to an
    operator is looked at too.
  - Nothing is said of a name the KB does not know that stands so in the design, nor of one
    TouchDesigner is known to take (`TAKEN_BUT_NOT_LISTED`, ticket 242); of
    `{"raw": X}`; of the parameters a component declares, further blocks of a sequence and the
    items of a list operator; of a palette component and one loaded from a file; of an
    operator the KB does not list; of a list, a value or a DAT's `file` that has a warning
    already (tickets 237, 242 and 248, or any that names the parameter and shows the value);
    and, without a KB, of anything but the end of a value.
  - Not asked: whether a menu has the word (tickets 104 to 111), whether a text arrives letter
    by letter (ticket 260), the texts of an Annotate COMP (ticket 282), the size of the project
    (ticket 283). `td_validate` reads no files: it says such a thing where a rule of the
    writer finds it in the design (tickets 242 and 248 have two; 254, 261 and 275 are next).
  - Looked at with it: 2,017 files TouchDesigner saved itself (15,575 parameter lines, no
    switch, number, row or text's end at fault), and 10,300 recorded designs. 277 of these get
    a sentence: 253 made at random or to find faults, 22 for a line the build itself writes
    wrong on a GLSL Advanced POP (`outputattrs`, ticket 280), and two written as a person would
    ask (`radius: 0.25` on a Circle TOP, `extrude: 0.2` on a Text SOP, where it is a switch).
    Each of the 195 different ones was read for a false alarm, and there was none. The names
    the builder makes of a design's and the KB's switches and numbers were held against the
    parameters measured in 2025.33550 on 659 of the 669 operators: no name TouchDesigner has is
    called unknown, and every switch and number is one there.
- **Live bridge, MCP API 1.20.0** (tickets 189 to 193, 197 and 218, the component's side; rebuilt
  `mcp_webserver_base.tox`, swap or reload the component as the README says). An older
  component does none of this, and nothing in the client says so.
  - **Reading a script's result always ends** (ticket 189). A script whose last line was an
    extension with two helper objects that each hold a reference to it hung TouchDesigner for
    good, and with one such helper the answer was "Internal server error" though the script
    had run. The same went for a method's return value and for a custom parameter that holds
    such an object. An object is now shown once, and where it comes again the answer names the
    place that shows it. A value is read up to 100,000 values, 1,000,000 characters of text and
    50 levels, and the answer says how much is missing; before, a generator without an end was
    read for ever.
    - An operator inside a list, a dict or an object comes as `path`, `name` and `opType`. Before,
      a list of 300 operators with 60 parameters each evaluated 18,000 of them. One operator
      alone still comes with its parameters.
    - A module, a class, a function and an exception are given by their text (before, a DAT
      module with one function gave 77,331 characters, and an exception an empty object). A
      Python object that has a `name` is shown by its attributes like any other.
    - Numbers, texts, lists and dicts come out as before, and so does an enum member, by its
      name: a script that ends with a parameter's `mode` gives `ParMode.EXPRESSION`. A test holds
      42 kinds of results beside what 1.19.0 answered for them; five come out otherwise, each
      with more than before.
  - **An expression edit in the wrong form no longer deletes the expression** (ticket 190).
    `{"mode": "expression", "expression": "me.time.frame"}` deleted the parameter's
    expression and made it a constant, and the answer counted it as updated: a text under
    another key than `expr` counted as an empty one. An object that is not understood is now
    refused before the parameter is touched, and the reason shows the right form. The same goes
    for a bind and a constant, a mode without its text and a text without its mode. When
    TouchDesigner itself refuses a write, the parameter gets back the mode and the text it had.
    What `get_td_node_parameters` gives under `_expressions` can be sent back as it is. The
    live client's half of this ticket, an entry of its own, stops the wrong form before it is
    sent, with an older component too.
  - **A path in an edit names one node** (ticket 191). `create_td_node`,
    `update_td_node_parameters`, `delete_td_node`, `wire_td_node` and `exec_node_method` took a
    pattern and changed the first node that matched. `delete_td_node("/project1/noise*")`
    deleted one node, answered that the delete had failed because the pattern still found
    another, and deleted the next one when it was sent again. A path with a character of a
    pattern or a space in it is now refused, with up to ten nodes it matches. The answer and the
    edit record hold the node's own path, after a rename the new one. `exec_node_method` answers
    with the `path` too. The reading tools take patterns as before.
  - **A capture leaves no viewer in the project** (ticket 192). `capture_op_viewer` makes a
    temporary Op Viewer TOP beside the operator and removes it with its second request. When
    that request never came, the viewer stayed and was saved with the project. It is now removed
    by the next `capture_op_viewer`, of whatever operator, once it is a minute old, and before
    `save_td_project(mode="increment")` writes. The second request works only on a viewer that
    the first one made, and a viewer that cannot be removed is written to the log.
  - **An error in a script names its kind and its line** (ticket 193): `Script execution failed:
    'speed' (KeyError at line 12: `x = d['speed']`)`. Before, the answer was "Script execution
    failed: 'speed'" for that, had nothing after the colon for a bare `assert`, and never a
    line. For a function of the script the line that called it is named too, for a module of
    the project its DAT or file and line.
    - A method called with `exec_node_method` that raises is answered with its name and the
      kind of the error. "Handler argument mismatch" is said only when the arguments of a
      request do not fit; before, every `TypeError` read like that. Every other error of a
      request names its kind.
    - A refused name's legal form reaches the client as a field of its own (`legalName`), not
      only in the text.
  - **A question about a live object does not show its values** (ticket 197).
    `get_td_class_details("ui")` put the text of the clipboard into the conversation, and `app`,
    `project` and `licenses` were read the same way. A live object is now listed by names, types
    and descriptions and is not read; classes, enums and modules of constants show their values
    as before. `get_td_module_help` about a member that is a text does not repeat the text.
    `get_td_node_parameters` lists a password field as `<a password, not shown>`.
  - **A reload leaves Port, Active and Follow Agent as they were set** (ticket 218). Re-Init
    Network, the way a new version gets into an open project, put them back to the file's values:
    TouchDesigner's option Reload Custom Parameters is on unless the `.tox` says otherwise. Ours
    now says off. A component that is in a project already keeps its own setting of the option,
    so switch it off there once, before the reload (README of the component, "Reloading the
    component in an open project").
- **Live bridge, MCP API 1.19.0: a GLSL COMP that does not compile is an error in the error
  tools, and a compiler error keeps the lines that name what is wrong** (ticket 165; rebuilt
  `mcp_webserver_base.tox`, swap or reload the component as the README says).
  - On TouchDesigner 2025.33550 a GLSL COMP whose shader does not compile has no error, no
    warning and no script error. `get_td_node_errors`, `get_cook_errors` and
    `get_error_summary` called it clean. They now read the Info DAT docked to it and list the
    failure first, as a GLSL compile failure, with the compiler's lines. No Info DAT is made
    for it. The read can compile a shader that changed since its last cook (24 and 537 ms in
    the live run, 0.005 ms for an unchanged one), so a scan begins no further read once its
    reads have taken 50 ms; one long compile can go over that. A GLSL COMP that was left for
    the next call, has its cooking switched off or has no compile result to read is named as
    not checked, with the reason and the advice to call `get_glsl_status`. An older component
    says nothing of it. The GLSL COMPs a scan has read before come first, so a failure once
    listed stays listed while new shaders compile; new ones and those that cook at every read
    take turns, so every call gets further.
  - With cooking off, on a GLSL operator or on a component above it, the Info DAT keeps the text
    of the last compile. `get_glsl_status` and the receipt after an edit said OK there for a
    shader that had been broken since. They now say that cooking is off, and where, give no OK,
    and name the errors of the last compile as perhaps those of an older shader. An older
    component still says OK.
  - The error check after a live edit does not call a GLSL COMP that is not checked a new
    problem. Those the limit left out are named in a line of their own, since the edit may have
    broken them. A failure that only the read after the edit reached is reported with its place
    and the words that it may be older.
  - `get_glsl_status` and the receipt after an edit: an `ERROR:` line keeps the indented
    lines right after it. For a varying with another type in each stage of a GLSL MAT the
    answer ended at `Types must match:`; now the varying and its two types follow. With an
    older component the client takes those lines from the Info DAT text of the status; a
    receipt carries no such text, so there it says that they are left out.
- **An edit of a shader that a GLSL TOP does not run is not reported as a pass** (ticket 183; the
  live client only, no new component). A GLSL TOP or GLSL Multi TOP compiles the stage its Mode
  names. Asked about the file of the other stage, `get_glsl_status` said ALL SHADERS COMPILE OK,
  and the receipt after an edit of that DAT said compile OK. Both now say that this shader was not
  compiled, and which Mode runs it. A file that one operator runs and another does not is reported
  for each. For a component older than 1.18.0 the client reads the stage from the Info DAT text
  where the answer carries one; a receipt after an edit does not, and is as before.
- **Live bridge, MCP API 1.21.0: the save guard reads nested blocks in order** (ticket 184:
  findings 65 and 66 of the code review of range 13; rebuilt `mcp_webserver_base.tox`, swap or
  reload the component as the README says). `execute_python_script` refuses a script whose
  `project.save` can land on a file that is there. What the guard reads differently now:
  - **A function, a branch or a loop is walked block by block**, as the top level is. Before, the
    deeper saves in one were judged last: `def snap():` with a save to another folder under an `if`,
    and then a relative `project.save('b.toe')` on the function's own level, went through with a
    `b.toe` in that other folder. Two saves of one block onto the same new file are now refused as
    well; before, no two saves inside one branch, loop or function were compared.
  - **Each arm starts where the project was before the statement**: the arms of an `if`, a
    conditional expression or a `match`, and the handlers of a `try`. Before, an `else` arm was read
    as if the other arm had run, and a safe save there was refused.
  - **A function's relative save** is read in every folder a save of the script moves the project to:
    it runs when it is called, not where it is written.
  - **A `with` body** counts as run to its end only under a manager that is known to let errors
    through: one made by `open`, `zipfile.ZipFile`, a lock, semaphore or condition of `threading`, a
    temporary file or folder of `tempfile`, or `nullcontext`, `closing`, `redirect_stdout` or
    `redirect_stderr` of `contextlib`. Under any other, `contextlib.suppress` for one, the body may
    have stopped early: a save in it may not have run, and a change of the Increment Filename
    preference in it is not known to be made. (1.15.0 refused the review's script; 1.16.0 to 1.20.0
    let it through.)
    **`with lock:` still counts when the script makes the lock itself** (`lock = threading.Lock()`);
    a `lock` that comes from somewhere else does not, so a relative save after it is also read in the
    folder the project was in before.
  - **Run against a model of what a script's saves land on.** The review's 99,220 cases: no case
    1.19.0 refused goes through, and none that can raise the dialog; 376 more are refused without
    need (a function's relative save, and a later save to another folder). 36,000 cases of random
    nested scripts: no case 1.19.0 refused goes through that can raise the dialog. Of those that can,
    1.19.0 let 2,128 through and 1.21.0 lets 49, all of them a function that is called after a save
    that stands below it. 588 more are refused without need, 201 fewer. A loop runs at most once in
    these numbers.
  - A component older than 1.21.0 judges as before, and the client cannot tell from a reply: swap the
    component. What the guard still does not see is listed in the README, and a test holds the list
    to the code.
- **Live bridge, MCP API 1.22.0: the save guard does not hold TouchDesigner up** (ticket 221,
  found while ticket 184 was reviewed). `execute_python_script` reads a script's `project.save`
  calls before it runs the script, on TouchDesigner's main thread, and asks the disk whether a
  relative path is there in every folder the project can be in by then.
  - **A relative path is read in 32 folders at most.** With more the script is refused, and the
    refusal says to give the full path. Since 1.18.0 each save that may not have run and goes into
    a subfolder of its own (`if k: project.save('r1/b.7.toe')`) doubled the folders: ten such saves
    asked the disk 1,023 times, twice that with the Increment Filename preference on, and twenty
    would have asked it a million times. Now ten ask 63 times and are refused.
  - **The folders for functions are worked out once.** 1.21.0 did it again for every function:
    15 functions with such a save beside saves into 15 folders asked the disk 3,855 times. They are
    refused now, without asking.
  - **The price:** a script that the limit refuses went through before, after its wait. Five
    functions that each save into a subfolder of their own, beside saves into five other folders,
    are already too many (36 folders). With full paths they go through, in any number.
  - **A script without a save is walked once**, whatever its length. 1.21.0 walked it several times
    and looked for a change of the preference in every statement again: 204 walks for 300 lines. A
    script that saves and leaves the preference alone is walked four times.
  - **A chain of hundreds of `elif` or `case` arms that save** is refused with that reason. 1.21.0
    ended in an internal error there, before the script ran; 1.20.0 let such an `elif` chain through.
  - The guard refuses nothing less than before. A component older than 1.22.0 does as before, and
    the client cannot tell from a reply: swap the component.
- **Live bridge, MCP API 1.18.0: the folder a script's relative save is read in, and the
  GLSL stage in use** (ticket 135: findings 46 and 47 of the code review of range 8, both
  of which came in with 1.16.0; rebuilt `mcp_webserver_base.tox`, swap or reload the
  component as the README says). What a 1.16.0 or 1.17.0 component does differently is
  said with each part.
  - `execute_python_script`, the save guard. Since 1.16.0 it kept one folder for a later
    relative path: the folder of the last `project.save` it had read. A save in a `try`
    body or a handler moved that folder for good, though such a save may not have run,
    and a save in a branch, a loop or a function did not count for it at all. It now
    keeps every folder the project can be in. A save that has run by the time the next
    statement does moves the project to its folder. A save that may not have run (in a
    `try` body that has a handler, a handler, an `else`, a branch, a loop or a function)
    leaves two: the folder the project was in, and its own. A `finally` is read after
    however much of its `try` body ran. A relative path is read in each folder, and a
    file that is there in either refuses the save.
    - **Refused again** (1.15.0 refused it; 1.16.0 and 1.17.0 let it through):
      `try: risky(); project.save('C:/other/a.toe')` / `except: pass` /
      `project.save('b.toe')` with a `b.toe` in the project's folder. When `risky()`
      raises, the project has not moved and the last save lands on that file, which can
      raise TouchDesigner's overwrite dialog and block the bridge. The same with the
      first save in a handler, or in the body of a `try` / `finally`.
    - **Refused now** (1.15.0, 1.16.0 and 1.17.0 let it through): the first save in a
      branch, a loop or a function, and a `b.toe` in the folder of that save; and a
      later save onto a file such a relative save may have written in either folder.
    - The refusal names the file when the path was read in more than one folder:
      `project.save('b.toe') can land on <file>, which already exists: an earlier
      project.save in this script moves the project to another folder only if it runs,
      and a relative path is read in the folder the project is in by then. That can open
      TouchDesigner's overwrite dialog.` Every other refusal reads as before.
    - **Allowed again since 1.16.0, and not listed in that entry:** a relative path
      after a save at the top level of the script to another folder.
      `project.save('C:/other/a.toe')` and then `project.save('b.toe')` with a `b.toe`
      in the folder the project was in before: 1.15.0 read `b.toe` there and refused.
      Since 1.16.0 it is read in `C:/other`, where the project is by then, and is
      refused when `C:/other/b.toe` exists. It stays allowed, because TouchDesigner
      does read it there: measured on 2025.33550, a save to another folder and then
      `project.save('zz_second.1.toe')` in one script wrote both files of the second save
      into the other folder and none into the one the project had left.
    - The review's 99,220 script cases against its model of what a script's saves land
      on, run again: 0 where a dialog is possible and the script is let through (1.16.0:
      1,573, of which 1.15.0 refused 415). No case 1.16.0 refused goes through. 603
      more cases without a dialog in the model are refused than by 1.16.0: a path read
      in a folder the project is only in when a save ran that, in that run, did not.
    A component older than 1.18.0 lets the first class through, and the client cannot
    tell from a reply: swap the component.
  - `get_glsl_status` and the GLSL receipt after an edit. A GLSL TOP and a GLSL Multi
    TOP have a pixel DAT (with a vertex DAT) and a compute DAT and run one kind of stage
    by their Mode parameter. Since 1.16.0 a shader DAT that is gone or empty is a
    missing shader, and the status read every parameter that names a DAT, whatever the
    Mode: a TOP in pixel mode whose compute DAT had been deleted read `ok: false` and
    MISSING SHADER though its shader compiled (1.15.0: OK), and with a syntax error in
    its pixel shader it read MISSING SHADER naming the compute DAT, the compile error
    below. Only an edited network meets this; a built file carries a stub in both DATs.
    The status now reads only the DATs of the stage in use (`mode` `vertexpixel`:
    without `computedat`; `compute`: without `pixeldat`, `vertexdat` and their older
    names `pdat`, `vdat`). What is left out is in neither `shader_sources` nor
    `shader_pars` and is named in the new `unused_shader_pars`. Such a TOP reads GLSL
    COMPILE OK when its shader compiled and GLSL COMPILE FAILED, with the pixel DAT as
    the source to edit, when it did not. The DAT of the stage in use counts as before,
    and so does every DAT of an operator without a Mode or with a Mode the check does
    not know. The `file_path` form still finds a TOP through the DAT of either stage.
  - With a component older than 1.18.0 `get_glsl_status` gives the same answers: the
    client reads which stage was compiled from the Info DAT text of the status
    (TouchDesigner heads each stage it compiled) and leaves the DATs of the other stage
    out. An Info DAT text that names no stage, or both, leaves nothing out. A receipt
    after an edit carries no Info DAT text, so there the DAT of a stage not in use is
    still named as missing; the client then adds `This webserver component is older
    than MCP API 1.18.0 and reads the shader DAT of every stage. A GLSL TOP runs its
    pixel stage or its compute stage (parameter Mode) and does not use the DAT of the
    other: if the DAT named here is of the stage that does not run, it is not what is
    wrong. get_glsl_status tells which stage was compiled.`
  - Recorded answers: 11 change and 24 are new, 14 of them from the live run below. Nine
    answers about measured GLSL TOPs and Multi TOPs in pixel mode with a compile error or
    a missing pixel DAT no longer list the compute DAT as a source to edit; two receipts
    made of such measured statuses gain the sentence above. An answer about any other operator is the same
    byte for byte.
  - No change to the menu rule (`RULE_VERSION` stays 1). Ticket 108's live run had
    shown that a menu's own default which its list lacks is accepted and that
    TouchDesigner then holds another word (Remap TOP `interp`; GLSL TOP `glslversion`).
    That stays: the own default is never refused (owner's ruling), writing it by script
    is how TouchDesigner sets the parameter back to what a new operator holds, and the
    answer names the word held under "read back differently". A `Menu` parameter with
    no list at all (one on the Movie File Out TOP) is written as before. Both now have
    a test on a stand-in.
  - Measured with this component on TouchDesigner 2025.33550, as a second copy beside the
    installed 1.15.0 (23 December 2026); the 13 GLSL replies are kept as test data:
    - GLSL TOPs in both modes and a GLSL Multi TOP read as described above, from 1.18.0
      and, through the client, from 1.15.0.
    - A healthy GLSL COMP reads GLSL COMPILE OK. One with a syntax error reads GLSL
      COMPILE FAILED, and TouchDesigner gives that operator no error and no warning.
    - A GLSL MAT whose stages compile and whose link fails holds "Compiled Successfully"
      twice and then the link's `ERROR:` in its Info DAT; it reads GLSL COMPILE FAILED.
    - A component's own custom menu keeps no word its list lacks (ticket 159): it goes to
      its first entry without an error, so refusing such a word, since 1.17.0, is right.
    - `changeType` through `exec_node_method` is refused by TouchDesigner (`Invalid
      operator type`), also on the component above a bridge: no rule was needed.
- **Live bridge, MCP API 1.17.0: the live edit tools refuse and repair menu values**
  (ticket 108, menu check slice 6; rebuilt `mcp_webserver_base.tox`, swap or reload the
  component as the README says). `update_td_node_parameters` and `create_td_node` with
  `parameters` judge a value for a menu before it is written, by the rule of the offline
  build (the component carries a copy of `menu_rule.py`; a test fails when the two files
  differ) and with TouchDesigner's own list at that moment. Measured on 2025.33550 by
  ticket 93: set by script, a word a menu does not list becomes the menu's first entry and
  nothing is raised, so until now a wrong word wrote another setting without a word.
  Every answer that changes:
  - A value that is no word of the menu and has no certain word is **not written**. It
    comes back as not set, with the menu's words and labels, the running build, the
    likely word, and `{"raw": value}` as the way to write it unchecked. The other
    parameters of the call are written and the call counts as failed (partly done); on
    `create_td_node` the node stays. Before, the value was written and TouchDesigner
    held the menu's first entry.
  - A label, another case, the same letters and digits, a position no other entry
    carries as a number, and (with the client's hints) an old word are written as the
    menu's word, and the answer gains a line: `wavetype: 'Sine' written as 'sin' (the
    label of that word).` Before, a label or another case fell to the first entry, and
    the answer warned that the value read back differently.
  - A whole number on a menu is a position only where the menu does not itself carry
    that number on another entry: Render TOP `antialias` 4 is refused (position 4 is
    `aa16`, and an entry `aa4` exists). Before, TouchDesigner took the position.
  - `{"raw": value}` writes the value as it is. Written as before, unjudged: a text
    menu, a menu without entries or of numbers, the ten parameter names TouchDesigner
    fills from the machine, a parameter the KB marks machine-filled or any-word (the
    client sends that as hints), and every mode but constant.
  - A component older than 1.17.0 writes as before. Where it wrote a text or a whole
    number the answer now ends with: `This webserver component is older than this
    client (MCP API before 1.17.0) and does not check menu values: a word a menu does
    not list becomes the menu's first entry without an error (measured on TouchDesigner
    2025.33550; 78 menus keep any word).` One recorded answer changes for that
    (`update.as_1_4_1`); 24 new ones record the cases above. A component whose rule has
    another number than the client's is named, with which of the two to update.
  - An answer that involves no menu is the same byte for byte.
  - The two tools' descriptions say the check in one sentence each.
  The live server reads the installed KB for the hints (`menu_index.live_hints`): once
  per process, at the first write that carries a text or a number, 2 to 3 s and a peak
  of about 340 MB that is released (measured in the live server at full machine load;
  a read at start would delay every session's tool list, also those that never write).
  On the published KB 0.2.2 the table is empty, so until a KB with marks is installed
  an old word is refused and a menu that keeps any word is held to its list. A script
  gets the rule as `set_menu(op_or_path, name, value)`. The reply carries `menuRule`,
  `menuChecked` and `menuRepaired`. Run live on TouchDesigner 2025.33550 as a second
  copy beside the installed 1.15.0 (the record is in `docs/WHAT_IS_TESTED.md`).
  Measured there: written by script, a menu's own default that its list lacks gives
  what a new operator holds (Remap TOP `interp`; GLSL TOP `glslversion`, where that is
  not the first entry).
- **A skill installer with a manifest and a drift check** (ticket 23):
  `scripts/install_skills.py` (`install`/`update`, `check`, `uninstall`) copies every
  `Agents/<folder>/SKILL.md` and the files beside it, writes `.td-builder-skills.json`
  (files, commit, a hash per file), touches only skills it installed, backs up before
  `--adopt` or `--force`, and `check` exits 1 on drift either way.
- **CI runs a skill lint** (ticket 21): `scripts/skill_lint.py` fails on a malformed
  skill (name against folder, links that leave the skill folder, description limits,
  size budget). Fixing a known fault means deleting its entry in
  `scripts/skill_lint_rules.json`.
- **The skill lint learns that a skill is a folder** (ticket 114, guidance restructure
  draft C; lint and tests only, no guidance text). Seven rules, each with its reason and
  its own switch in `scripts/skill_lint_rules.json`: every other Markdown file of a skill
  folder may hold 16,000 characters (`file-budget`); the default `SKILL.md` budget is
  16,000 characters, not 20,000, from the measured 3.5 characters a token; every file
  beside `SKILL.md` is linked from `SKILL.md` itself, no longer "reached" through another
  file (`linked-from-skill`, in place of `file-reached`); a link's `#section` names a
  heading of its file (`link-anchor`); `SKILL.md` has the "Which file to read" table and
  every other file has exactly one row in it with a first cell that says something
  (`map`); a file beside `SKILL.md` of more than 100 lines lists its `##` sections in its
  first 20 lines (`table-of-contents`); a line of 80 characters or more may not stand in
  two files of one skill (`repeated-line`, one home per fact). On the folder as ticket 112
  left it the rules found two faults (`reference.md` had no table of contents; seven domain
  files opened with the same 93-character line); ticket 113 had removed both, so the lint
  passes on `main` with no known faults.
- **A setup page for Claude Code** (`docs/SETUP/claude-code.md`): both servers with
  `claude mcp add`, the token, the local-only lock, installing the skill, a first check
  and removal. Every command on it was run on Windows; it says what was not run.
- **What is tested, and what is not** (`docs/WHAT_IS_TESTED.md`): operating systems,
  Python, TouchDesigner builds, clients and kinds of project, each line from CI, the
  tests or a dated record. A pull request that adds or removes live coverage updates it.
- **Agent eval: which files of a skill were read** (ticket 116). The how-to skill is now a
  core with files beside it, and the A/B report gave one number for all reads together.
  `ab_report.py` now lists every file of the skill: in how many trials it was read, in how
  many before the first build, and in how many the task called for it but it was not read.
  Reads that failed are listed apart, by the name the model tried. What a task calls for is
  in `eval/agent_eval/expected_skill_files.json` (s02, s04, s06 and s07); it is advisory and
  changes no verdict, scenario or baseline. A skill-arm run records the files its skill had
  (`arm.skill_files`), so a file nobody opened shows too. `preflight.py` reads every Markdown
  file of a skill under test and fails when one cannot be read. A skill file read by a
  relative path was recorded under a wrong name; it now has the same name as an absolute
  read. In the report's first table `reads` now counts only reads that worked. No model was
  run. `EVAL_TESTS_FLOOR` goes from 252 to 262.
- **One page with every ticket** (`scripts/ticket_board.py`). It reads every ticket map
  named in a local sources file (ticket folders on disk or on a branch, and the defect
  triage board), checks each status against the pull requests it names on GitHub, and
  writes one self-contained HTML page: totals per map and status, the decisions waiting
  for the owner, what can start now, ticket files whose status line is out of date, and
  maps that could be lost (untracked, unpushed or outside git). `--check` exits 1 when
  the page is older than a ticket file or would read differently; `--offline` skips
  GitHub and says so on the page.
  - *A blocker is a ticket number of up to three digits*, alone or in a list ("tickets 87,
    84 and 104"). "After ticket 84" in the status line of an open ticket counts too, so
    "ready-for-agent after tickets 84 and 88" is ready only when both are done. A longer
    number, a date or a commit hash is never read as a ticket or a pull request.
  - *An open ticket that waits says `blocked` beside its status* and is not under "Can
    start now". One that says blocked while everything it waits for is done is flagged.
  - *A status that starts with `needs-owner`, or says "asked of the owner", is the
    owner's*; "the owner decided" is not a question. Tickets are in number order, 11
    before 104.
  - *A done ticket shows which acceptance criteria it did not meet.* An unticked line can end
    in one result: ` — **partly:** …`, `**not met:**`, `**moved:** ticket N`, `**dropped:**`
    or `**not checked:**`, each with its reason. The card lists those lines (dropped ones
    are only counted), a moved one with the ticket it went to and that ticket's state, and
    the warning says how many of each kind. The block "Done, with criteria still open" near
    the top puts the most unmet first. Two results on one line, a result on a ticked line
    and a move to no known ticket are flagged. A ticket that is not done keeps its plain
    fraction.
- **Each live edit is one undo step in TouchDesigner.** The webserver component wraps
  every edit it serves (create, update and delete through the node tools,
  `exec_node_method`, one whole `execute_python_script` call) in an undo block, so the
  artist can take back any single thing the agent did with Ctrl+Z. Edit > Undo names it
  `TD Builder: <tool> <target>`. A script that fails part way leaves what ran as that
  step, and the error answer says so; a script's own undo block folds into the step;
  read-only requests make none. Each edit's answer carries `undo` (`step`, `recorded`).
  `TD_BUILDER_LIVE_UNDO=0` in TouchDesigner's environment switches it off. Measured on
  2025.33070: no measurable cost on a 100-node script. Needs the new component (MCP API
  1.9.0); with an older one the live client says after each edit that Ctrl+Z will not
  take it back.
- **A lock that makes the live bridge answer this machine only.** Set
  `TD_BUILDER_LIVE_LOCAL_ONLY=1` in TouchDesigner's own environment and restart it.
  The webserver component then binds its port to `127.0.0.1` (the Web Server DAT's
  Local Address parameter) and refuses, with 403 and before the token check, any
  caller that is not on this machine, any request from a web page, and any request
  addressed to another name. Off by default: with the variable unset nothing
  changes. The textport says which it is each time the server starts. Needs the new
  component (MCP API 1.8.0); an older one ignores the variable.

### Fixed
- **The TCP/IP DAT is taken by the word the tools advise.** `"type": "tcp/ip"` was built by
  `td_build_project` and refused by `td_validate` (`'DAT:tcp/ip' does not match ...`), and
  both gave it as advice for a word near it. It is the one operator whose name holds a sign
  no type may hold. Both tools now read it as `tcpip`, which works as before.
- **A word or a label for a parameter leads to one the operator has, or the value is left out and
  said** (tickets 261 and 273). 19 of the 53 rows of the table of words led to a name TouchDesigner
  does not know, and `adjusted` reported each as a repair: `threshold` of a Bloom TOP became
  `bloomthresh` (it is `bloomthreshold`), `target` of a Feedback TOP stayed `target` (`top`),
  `freq` in `"type": "lfoCHOP"` was not looked up at all. TouchDesigner drops such a line without
  a word.
  - Every row now leads to a parameter of its operator, found by the build token, so every
    spelling of a type finds it. `top` and `input` of a Null TOP, `combine` of a Math CHOP and
    `colormap` of a CHOP to TOP stand for none: the value is left out, and the warning says what
    does the job. A test holds each row against the knowledge base.
  - A label is read as the dialog shows it, spaces and hyphens and all: "Filter Size" of a Blur
    TOP is `size`. Before, the answer was "no parameter with the label 'Filter Size' was found".
  - The label of a switch or a menu takes only a value of its own. `folder` with a path set the
    switch `foldercol` of a Folder DAT, `cycles: 3` the switch `outcycle` of a Timer CHOP. The
    value is left out, and the warning names the parameters that can take it (`rootfolder`,
    `maxcycles`). A number that is a place in the menu counts as its word, as under the
    parameter's own name.
  - An old name TouchDesigner still accepts is the parameter's own name, whatever the value and
    whoever has it for a label (`incolorspace` of an OpenColorIO TOP).
  - Of several parameters with one label the one the value fits is written (`maximumoperators: 8`
    of a Replicator COMP is `maxops`); where more than one fits, the value is left out and all are
    named. Before, the first one got it. `scale: 2` of a Transform TOP sets both `sx` and `sy`.
  - A word beside the parameter's own name (`amplitude` and `amp`) is left out and named. Before,
    it was a line under a name TouchDesigner does not have.
  - A list under a word or a label goes to the same fields as one under the parameter's own name
    (tickets 254 and 245): `amplitude: [0.1, 0.2, 0.3]` of a Displace TOP is `displaceweightx`,
    `displaceweighty` and `displaceweightz`. A list for the label of a switch is left out whole.
  - A script given to "Callbacks DAT" is refused as one given to `callbacks` is (ticket 270);
    its text was lost.
  - `td_validate` says all of this in the build's words, and under `params` it no longer refuses a
    word or a label the build writes (`freq`, "Combine CHOPs", `Type`). A name that leads nowhere
    is refused there as before. A point of a Line POP given by its label and by its name is
    refused by both tools; `td_validate` had called it good.
  - One place: `lead` and `name_step` in `MCP/engine/core/param_names.py`.
- **A list goes to the fields the operator has** (tickets 254 and 245). One table of 20 names
  split every list, for all operators (`menu_values.VECTOR_PARAMS`). A list under any other
  name was written as one text under a name that is no parameter, and some names of the
  table do not exist on the operator. So `"lag": [0.05, 0.6]` on a Lag CHOP, `"fontcolor"`,
  the Sphere SOP's `"rad"`, the Phong MAT's `"diff"` and `"spec"` were lost; `"pivot"` on a
  Geometry COMP wrote `pivotx`, which it does not have (its pivot is `px`), `"center"` on a
  Sphere SOP `centerx` (its centre is `t`), `"radius"` on a Circle TOP one text, and
  `"const"` on a Constant CHOP `const1`, `const2`. Both tools said SUCCESS. A list for the
  Edge TOP's or the Texture SOP's `offset` was refused, though both have three fields. Now
  `core/menu_values.py` splits a list by the operator's own records in the KB, for both
  builds and `td_validate` (`split_list`, which asks `param_groups.fields`):
  - A group: to its parts in the dialog's order, found by its name in any letter case, by
    the name of block N (`vec1value`), or by its label in one word (`"pivot"` is `p`; of
    two groups with one label the first, as the table did for `translate`). A colour's
    fourth value goes to the alpha the operator has (`alpha`, `bgalpha`, `fontalpha`).
    `adjusted` names the parts where the name given is another (`g1: pivot written as px,
    py, pz`).
  - A sequence (`const`, `fills`, a GLSL TOP's `vec`): a list of blocks, each an object
    with the fields of block 0 without `<name>0`, goes to the fields of each block:
    `[{"name": "speed", "value": 0.5}]` is `const0name`, `const0value`. Each field is then
    written as if given by itself, and both tools say of it what they say of the same field
    given by itself: null or a list with null in it is refused, a list too long for the
    field is named. `td_validate` takes a list of blocks under `params` as under
    `parameters`. Any other list is left out, and both tools name the fields of block 0
    and the list of blocks in one warning.
  - A parameter of one field: its first value, as if given alone; null or an object there
    is refused as before. One expression given for the list is that field's, with the first
    value beside it, as the build wrote it before. A null or an object among the values left
    over is never written: the warning names it as the design gives it (`Left over: null.`).
  - An empty list for a group of fields the KB lists, for a name the old table does not
    have (`"lag": []`): one warning, that nothing is written for it. A shorter list says
    nothing, as before: the values given are written (a vec3 in a GLSL TOP's `vec0value`).
  - A list with more values than the operator has fields: the fields there are, and a
    warning in both tools that names the operator's place, its fields, the rest, and what
    to write instead (`'c/n1': parameter 'period' has 1 field, period, and the list gives 2
    values. Left over: 2. Give it one value: {"period": 1}.`). For a list of names under a
    parameter that takes texts (a Select CHOP's `channames`) the advice gives one name, and,
    where the parameter takes several, one text with a space between (`{"channames": "chan1
    chan2"}`). A list for one word of a menu or one text of operator names (a Select TOP's
    `top`, a Composite TOP's `operand`) is not split: ticket 253's rule stands, and it is
    written as text with that warning, and null or an object in it is refused. Where the old
    table wrote the same fields (`translate`: `tx`, `ty`, `tz`), no `adjusted` line says so,
    as before; ticket 258 still asks the table which of a built-in list name and a declared
    parameter is meant (`pivot` beside a declared `Pivot`). A list of
    operators for a parameter that takes several is ticket 251's: `split_list` asks
    `op_paths.names_as_text` first, and the list is written as one text, nothing warned
    (`geometry 0 "geo1 geo2"` on a Render TOP). The advice never
    gives back a value the build refuses (`[null, 1]`: "Give it one value in place of the
    list."). A warning and no
    refusal: by the owner's ruling of 23 December (menu check, S1) a rule only the KB knows
    refuses only on a KB marked as compared with TouchDesigner, and the KB in use is not.
    More than the table gives the name on any operator stays refused (ticket 242), with the
    operator's own fields named.
  - The table is for a name the operator has no record of (`rgba` on a Constant TOP), for
    a record that says no fields (185 records of KB 0.2.2 have no type, the SVG TOP's
    among them), and for every name without a KB. `const` and `fills` are out of it.
    Ticket 242 warned that the table wrote names the operator lacks (`pivotx` on a
    Geometry COMP, `offsetx` on an Edge TOP, `sizex` on a Plane POP) and wrote them as
    before; where the operator's record names the fields, they are written now. Its
    warning stays for the table's names: a Null TOP's `t`.
  - A list for an operator that turns in one plane (a Transform TOP's `rotate`) is
    ticket 291's: `split_list` asks `one_plane.turn` first, and the list is that angle.
  - A list given with one expression for all of it (`"t": [1, 2, 3]` with
    `"expressions": {"t": "absTime.seconds"}`, or `{"expr": ..., "value": [1, 2, 3]}`) wrote
    three constants and lost the expression, silently (ticket 245). Where the list goes to
    several fields, both tools refuse it now, and say to put the expression in the list in
    the place of its field. On a parameter of one field, and on an operator with one angle,
    the expression is written with the value, and no sentence says it is lost. A loaded
    component's file replaces the value, so nothing is refused there. For a list of blocks
    the advice puts the expression on a field of the first block, beside its value. The
    advice gives the whole list, so that followed word by word it builds. An
    expression in the list itself comes before one given for the whole list, as before. A
    list with no place is left out whole, with its own warning. A list of expressions
    beside the list (`"expressions": {"t": ["absTime.seconds", "0", "0"]}`) is an expression
    that is no text: refused in ticket 253's sentence.
- **A search finds the same at every start** (ticket 06). The build left the last part of the
  vector index unsaved (782 of 7,949 chunks in the last build), and Chroma built that part anew
  at each start, a little differently: about 4 % of the questions got other candidates. The
  build now saves the whole index and stops when it is not saved. It takes a rebuilt KB.
- **A search no longer leaves out chunks that lie nearest to the question** (ticket 06). Chroma's
  index looks at 100 chunks for each question unless told otherwise. On 111 of the 261 eval
  questions it left out one or more of the 40 nearest, and on 3 the nearest of all. The build now
  stores 1,000 in the KB: 6 questions still miss one, none the nearest or one of the nearest five. A question takes about
  1 ms more, the server's start is the same. It takes a rebuilt KB. The index of a user's own
  components keeps Chroma's 100 for now.
- **The widgets of a printed control panel no longer lie on one another, and the widget
  catalogue names channels that exist** (ticket 316; guidance only, no build changes).
  - A build can neither place nor size a palette widget, and all of them stand at the same
    place in a panel. Read in TouchDesigner 2025.33550: of the interface page's two sliders one
    showed. The example sets `"align": "verttb"` now, and the page says why. So do the plan's
    two regions, the `control_panel` pattern and the three ready layouts, with sizes the
    widgets fit into. A test holds it for every printed panel with two or more widgets.
  - The catalogue called the channel `v1` or `u`. It is `Value` on most, `X` and `Y` on
    `slider2D`, `Value0` and up on `float2` to `float4`. The number of a drop-down menu is at
    `out_menu0Index`; its `valueOut` is a table. The sizes were wrong as well: every widget is
    450 wide. All fourteen were read, and a test holds the list.
  - The rename example (`v1 v1 v1`) renamed nothing: it is one Rename CHOP for each widget,
    from `*`, before the Merge CHOP.
- **The nightly replay compares again, until the knowledge base publish** (owner,
  2026-12-24: "refresh by hand without a model run until then: agree"). From 20 December
  the Lane R step of `kb-full` refused every night (exit 3) on one field of
  `eval/agent_eval/baseline.json`, `live_tool_inventory_hash`: pull requests 126 and 127
  took the live tools from 22 to 24, and the baseline still held the hash of 22. Nothing
  was compared. A local replay on main (`--allow-identity-drift`, TouchDesigner's file
  tools present) gave 17 PASS, 16 compared, 0 regressions, the same verdicts as on
  23 December and the same tool and ok flag on 298 of 299 calls. The one difference is
  intended: s04's first build writes the DAT to CHOP as `"dattochop"`, which ticket 87
  (pull request 168) now reads as `datto`, so it builds where it was refused. The field
  is re-stamped by hand, with `engine_code_hash` and `git_sha`, under the note
  `_provenance.identity_refresh_2026_12_25`. It is an identity refresh, not a new
  recording: no scenario record, pass rate, advisory median or trace changes, and no
  model ran. The knowledge base publish moves `kb_sha`, and the compare refuses again
  from then until the release capture records a new baseline.
- **The release procedure names the spend cap its capture needs**
  (`eval/agent_eval/README.md`, "Release procedure (D-E)"). The full capture
  (`--capture-baseline --n 5`, 18 scenarios on a computer with TouchDesigner) costs about
  28 to 32 dollars at API price, and a sweep stops at the 25 dollars of
  `sweep_spend_cap_usd`: every later trial books ERROR, the last scenarios (s19 to s21,
  all gates) among them. The command now passes `--spend-cap 50`; `config.json` keeps
  its 25.
- **A refusal's advice works when it is followed word by word** (ticket 251, from ticket
  175's hunt). Each sentence below sent the caller to a design that lost something without a
  word, or to the next refusal; each is said once, for both tools.
  - A wire into a Select TOP or SOP, an Object Merge SOP or any other select operator
    without inputs (Render Select, Substance Select, Cache Select and the device selects):
    "Remove the wire, and name its source in the "top" ("sops", "merge0sop", "substance",
    ...) parameter", as for the conversion operators since pull request 305
    (`core/wires.py`).
  - A list of operators for a parameter that takes several (`"chops": ["a", "b"]`, a Render
    TOP's `geometry`, `lights` and `camera`) is written as TouchDesigner writes several,
    `chops 0 "a b"`, with no warning (`core/op_paths.names_as_text`). The KB says which take
    several: a plural label ("CHOPs", "Camera(s)") or a text that names patterns
    (`MenuIndex.takes_several`). Each name of the list is judged as a text is ("finds no
    operator"). Two names for a parameter of one operator (a Select TOP's `top`) are not
    joined: "'top' takes one operator: give it one name". A list for a parameter of one value
    says "'period' takes one value: give it one", and one for a parameter of fields names
    them (`core/menu_values.list_left_as_text`); "Set each component by its own name" alone
    is left for a name the KB does not know.
  - `geo1/sphere1` beside a component `geo1` of the design: "List it as 'sphere1' under
    "operators" of 'geo1'; a wire may still name it 'geo1/sphere1'". The underscore put both
    operators beside an empty `geo1`; it stays for a name with no such component
    (`viz/noise1`) and beside a palette component (`core/op_names.path_problem`). `a/b/n`
    goes under "operators" of 'b' inside 'a'. Beside operators that name `geo1` as their
    `"parent"`, it says `"name": "sphere1"` and `"parent": "geo1"`: the form the design uses
    already.
  - `"from_output": "out2"` says "output", that only 0 can be built, and to leave it out;
    a component's other output is another Out op named in "from" (`"st/out2"`, also for a
    wire from `"st/out1"`). It said "leave it out to take the next free input", and the
    wire came from the first output.
  - A wire with `"type": "TOP"` is told to leave `"type"` out to keep the wire; "remove this
    entry" removed the wire.
  - A position that is not `[x, y]` prints the design's own numbers (`"100, 200"`: `Write
    "position": [100, 200].`), never `[0, 0]`, and td_validate says it too
    (`core/node_layout.position_problem`).
  - Two wires into a component with one In op: "'c' has one In op, 'in1', so it takes one
    wire, and 2 come", with "combine the wires into one before it, or give each wire an In op
    of its own". The three sentences before sent each to the next. An In op wired twice and
    a number past the last In op say the same, not "give each wire its own to_input". A
    palette or `external_tox` component keeps the In ops of its file, so it is told to
    combine the wires only, also when more bare wires come than it has In ops.
  - A component that loads a `.tox` (`external_tox`): a name in the form of a custom
    parameter (`Speed`) is that `.tox`'s own and is not looked up; td_validate alone
    refused it under `params`. A built-in name (small letters) is still looked up.
  - A list-form uniform whose value is an object of the dict form (`{"name": "uSpeed",
    "value": {"expr": "absTime.seconds"}}`) is taken as the dict form takes it; `expr` inside
    and beside the value with other texts is refused (`core/glsl_uniforms.py`).
  - A type that does not exist gets its near names in the sentence of both tools ("Did you
    mean one of: moviefilein, moviefileout?"); they were worked out and left out. A short
    type in a long word (`in` in `nosuchthing`) is no near name now. A palette name as a type
    says `write "palette": "bloom"`, and the grounding stage no longer sends it to `TOP:bloom`.
    A type in another letter case (`"Noise"` with `"family": "TOP"`) gets its own type first
    ("Did you mean one of: noise, ..."), never the palette component of that name.
    A near name is never a type TouchDesigner retired (`op_types.retired`, ticket 278):
    the successor the KB names in the same family stands in its place, in the word the
    retired type's own sentence gives (`forcee` as a POP: `forceradial`; `glslcreatee`:
    `glsladv`), and a type with none is left out (`svgg` as a TOP gets no near name).
  - A Feedback TOP or POP with too few wires: its `top` (`targetpop`) parameter names the
    end of the loop only, so the loop's start is wired into input 0 as well; it said "Fine
    while the network is being built".
  - A point setting of a Line POP whose attribute is missing names the next free attribute
    (`attr1name "color"` when `attr0name` is in use), not always `attr0name`; two missing
    attributes get two numbers.
  - Left as they are: a wire from a Geometry COMP into a Render TOP and a MAT into a
    Geometry COMP (ticket 231 is on wires between components); a list for a menu, whose
    internal error pull request 258 repairs. `tests/engine/test_refusal_advice_leads_somewhere.py`
    holds each design, the sentence and the design made by following it, valid and built.
- **A text given to an OSC Out or UDP Out DAT is refused, with what works** (ticket 296).
  These DATs list the messages they get. A script, a note or rows in
  `content`, `text`, `textContent`, `script`, `rows` or `table_data` was valid and built with
  SUCCESS, and TouchDesigner 2025.33550 throws the text away when it loads the file: the DAT is
  empty, nothing runs, and only its log has a line (read with a script and with rows as text).
  - Both tools refuse it in one sentence before a file is written. It names the way that works:
    the script in a Text DAT, `"parameters": {"callbacks": "<its name>"}`; any other text in a
    Text DAT, rows in a Table DAT. The field `callbacks` keeps the sentence of ticket 270.
  - A shader or script of another operator whose link names such a DAT is refused too: it was
    given to that DAT and lost with it.
  - The Art-Net DAT, a list of devices, was not read: it asks the network as soon as it exists.
    A text on one is written as before, and both tools warn (`TEXT_MAY_BE_LOST`) that it was not
    checked and may be lost when the file loads, with the same way that works.
  - The rule: `keeps_no_text` in `MCP/engine/core/design_parts.py`.
- **A type TouchDesigner retired is named by both tools, with what replaced it** (ticket 278).
  The KB marks 19 operators with `lifecycle` (renamed, replaced or deprecated) and, for 14,
  a `successor`. Only the lookup tools read it: `{"name": "f1", "type": "force", "family":
  "POP"}` was valid and SUCCESS, and the file held `POP:force`. Loaded by a script into
  TouchDesigner 2025.33550, such a `.tox` opened a "POPs Renamed:" window and the live
  connection answered nothing for four hours, until somebody clicked OK.
  - **Refused** by `td_validate` and `td_build_project`, the seven renamed or replaced
    types, which have no Python class left in 2025.33550: Force POP (use Force Radial POP,
    the name TouchDesigner's own window gave), GLSL Create POP (GLSL Advanced POP), FreeD
    CHOP (FreeD In CHOP), Stype CHOP (Stype In CHOP), CUDA TOP (CPlusPlus TOP), Layer TOP
    (Layer Mix TOP), Simple Render TOP (Render Simple TOP). Only the Force POP was seen in
    TouchDesigner; the other six rest on the missing class. That is more than the ticket's
    "a refusal only for types seen not to load": a file with a renamed type stopped a live
    session behind TouchDesigner's own window, the refusal names the new type in one
    sentence, and no recorded design holds one.
  - **Built with a warning** in both tools, the twelve deprecated types, whose Python class
    is still there (loading one was not tried; an old project may need one, and a palette
    component holds Web DATs): Band EQ CHOP (Audio Band EQ CHOP), Parametric EQ CHOP (Audio
    Para EQ CHOP), EtherDream CHOP and Helios DAC CHOP (Laser Device CHOP), Scan CHOP (Laser
    CHOP), Font SOP (Text SOP), Web DAT (Web Client DAT); RealSense CHOP, SVG TOP, Indices
    DAT, UDT In DAT and UDT Out DAT, for which the warning says the KB names no replacement
    (for the SVG TOP it names the palette component `webSvg` that the KB's page suggests).
  - One sentence for both: the operator by its path below the root (`'rig/f1'`), the
    lookup tools' own words (`Force POP was renamed to Force Radial POP; TouchDesigner
    cannot create it. Use Force Radial POP`), the word to write instead (`"type":
    "forceradial", "family": "POP"`) and what a load can do. The rule is
    `core/op_types.retired`, beside `in_family` and `type_judged`; the semantic stage
    refuses with it (so the build's type check does too, ticket 84) and the design reader
    (`core/design_parts.py`) gives the warning to `td_validate` and both builds. It reads
    `lifecycle`, never the missing build token: Annotate, Button and Slider COMP have none
    and are sound. Without the KB nothing is retired.
  - `query_graph(command="family")` called names with no build token "retired or renamed;
    do not build them", Annotate, Button and Slider COMP among them. It now lists the 19 by
    their lifecycle under `retired`, each with its successor, and the three with the rest.
  - The Track A gate gives a refused type the verdict `RETIRED` and builds nothing for it;
    the release gate counts it as documented.
  - The live guidance (`live.md`): never load a file with a retired type by script; have
    the user drag it in.
  - Corpus (`scripts/design_corpus`): `td_validate` over 9,146 designs and both builds over
    507 (every one with a retired type word and 400 others at random). 100 answers differ,
    each of a design that holds a retired type: 38 are refused (the build's type check
    alike), 62 get the warning; the 65 builds that differ differ by the warning alone, with
    the same files. Of the designs from before this change, 23 differ: the 19 of Track A
    and four hand-written ones that name a family twice (`forcePOP`, `layerTOP`, `scanCHOP`,
    `webDAT`, `fontSOP`). None of the recorded designs holds a retired type.
- **A value given under a name that stands for several parameters is no longer lost**
  (ticket 248). The KB lists three kinds of names in one table of an operator: parameters
  (`radx`), groups, one row of the dialog that stands for several parameters (`rad` of the
  Sphere SOP is `radx`, `rady`, `radz`), and the names that count the blocks of a sequence
  (`expr` of the Expression CHOP, beside `expr0expr`). Both tools took all three for
  parameters. A file line under a group's name sets nothing, and a text or an expression is
  no number of blocks, so `"radius": 0.5`, `"s": 2` on a Geometry COMP, `"vec0value": 2` on
  a GLSL TOP (the shader read 0) and `"expr": "me.inputVal*2"` were lost while both tools
  said SUCCESS. One rule now, `core/param_groups.py`, read from the operator's own records
  in the KB, which the parameter walk of both builds and of `td_validate` asks
  (`core/menu_values.py`):
  - A group: one value goes to every part where it has one meaning (a scale, a size or a
    radius whose parts the KB starts at one value, a group of one part) and to the first
    part of a uniform's or an attribute's value (`vec0value` is `vec0valuex`, `attr0value`
    is `attr0value0`); `adjusted` says where it went. Anywhere else it is left out, and both
    tools name the parts in one warning, with the operator's place (`c/n1`): `t`, `color`,
    `fromrange`, and the radius of the Torus SOP and POP, whose `radx` is the torus's (1)
    and `rady` its inner ring's (0.5). One value for a TOP's `resolution` (`"64x32"`, `512`,
    an expression) is refused before, in ticket 290's words.
  - A counter: a whole number is the number of blocks and is written as given. Any other
    value goes to the one field of a block that has one (`expr0expr`, `merge0sop` of the
    Object Merge SOP, `pulse0value`, `input0pop` of the Switch POP), else it is left out
    and both tools name the fields of block 0.
  - A parameter of the same name wins: `scale` of a Geometry COMP is one.
  - A list is not judged here; how a list is split is ticket 254.
  - Under `params`, `td_validate` refused the names of every block after the first
    (`vec1name`, `ext1object`, `attr1name`), which TouchDesigner has and the build writes
    right: a name of block N is a parameter where block 0 has that field, and the operator
    has the sequence (`core/repeating_blocks.py`, moved into the engine for it). The
    registry's own `const1name` to `const9value` for the Constant CHOP are gone with it.
- **A note says what a build of it loses, and gets the size the design gives it** (ticket 282).
  The KB lists `Titletext`, `Bodytext`, `Mode`, `Backcolorr` ... as parameters of the Annotate
  COMP. TouchDesigner has them only with the inside it clones into a new one, and a build writes
  no line that asks for it: the design was valid, the build said SUCCESS, and the note was empty
  (read in 2025.33550; only its log had a line).
  - Both tools warn in one sentence (`COMPONENT_BUILT_EMPTY`): which notes are empty, which values
    are lost, and that the words go in a Text DAT or the note is made in TouchDesigner. A note
    with TouchDesigner's `clone` and nothing else shows no text and has errors inside; with
    `parentshortcut` as well, errors stay: said too. A name that is no parameter of a note
    (`Tittletext`) is named as such, with the one it is a misspelling of.
  - The build does not write the lines TouchDesigner saves with a note. A file with seven
    notes was loaded and read, and the five that held these lines, and no `customPars`, came
    whole. The next file, the same seven and two more, crashed TouchDesigner while it loaded,
    and the cause is not known.
  - The third and fourth number of `position` (`[x, y, width, height]`, the same in `tile`, or
    `w` and `h`) are the size of an Annotate COMP in the built file; it was 130 x 90, or 200 x 150
    with operators inside. Every other operator keeps its usual tile.
  - A number of 400 digits in a `position` stopped the build with an `OverflowError`, on a design
    `td_validate` called valid. As a size it is left out, as 0 is. As a place, of any operator,
    both tools say that it is not `[x, y]`, and the node is placed.
  - A note overlaps nothing: laid round nodes, it was reported with the advice to move it.
  - The rules: `MCP/engine/core/annotate.py`; the size and the overlaps in
    `MCP/engine/core/node_layout.py`.
- **A name that starts with a digit is taken by both tools** (ticket 240, finding 87 of the
  review of 23 December). `1n` or `9` as an operator, a component or a palette component at
  the top level was refused by `td_validate` only, with the JSON schema's pattern as the whole
  reason (`'1n' does not match '^[a-zA-Z_][a-zA-Z0-9_]*$'`), and both builds made it.
  TouchDesigner takes such a name (ticket 209). The schema's pattern is now `op_names.PATTERN`,
  the rule of `engine/core/op_names.py`, and a test holds the two together; a name the rule
  refuses gets its own sentence first, so no answer shows a pattern. Read on 2025.33550: a
  built `.tox` with `1n`, `9` and `c/1n` loads with their names, values, insides and wires,
  without an error, and `op('1n')`, a Select TOP and an expression find them. By script,
  `create()` takes `2n` but refuses a name of digits only (`7`: "Illegal node name
  specified"), so such a name comes in from a file only. Of the 8,775 recorded designs, three
  change: `1abc` as an operator, a DAT and a component at the top level is now valid in
  `td_validate`. The builds do not read the schema and change nothing. Two names that differ
  only in letter case are ticket 97's (pull request 258).
- **The guidance says where a name in a parameter leads, and a text that leaves a `.tox` is
  named** (ticket 234, after ticket 219's rule: a name is looked up in the network the
  operator stands in, `../` goes one network up from there and `./` is the operator itself).
  - The designer expert's `build.md` said never to write `./`; it now says `./` is the
    operator itself (`"./instdata"`, a Geometry COMP's own child) and a container beside is
    `"container/op"`. `td_python.yaml` and `td_design_patterns_scripting.yaml` gave
    `op('./child/name')` as the form for a child; they now give `op('comp1/name')` for a
    child of a component beside and `op('./name')` for the inside of the operator itself.
  - The `data_viz` pattern of `td_design_patterns_systems.yaml` wired a CHOP to SOP into an
    empty Geometry COMP, which draws nothing. The SOP now stands inside `geo1` with its render
    and display flags on and reads the CHOP by `chop: "../datToChop1"`; `channelscope`, a
    name the CHOP to SOP does not have, is gone (`chanscope` starts at `tx ty tz`). A test
    reads the pattern into a design and runs it through `td_validate` and `td_build_project`.
  - The rule stands in the how-to skill, `td_parameters.yaml` and `build.md`, which
    different readers get; a test holds the three to the same three facts.
  - `"material": "../mat1"` beside `mat1` at the top level was named only in a `.toe`. In a
    `.tox` (the build's default) and in `td_validate` without `meta.mode` the text leaves the
    component; when the design has an operator of that name beside the one that asks, both
    tools now say so and give the bare name. Over 8,775 recorded designs no text leaves the
    design that way: the five that leave it are four bare `..` (the parent, a default of
    several parameters, still quiet) and one `../src` with no `src` in the design.
- **A custom parameter a design declares arrives with its menu, its limits and its value, or
  the design is refused** (ticket 258). Several forms were passed as valid and lost without a
  word; the guide's own example lost every control when it was given to the tools as printed.
  - `customPars` at the top of a design, on no operator, were dropped. `td_validate` and both
    builds refuse them now and say where they belong. The guide's example stands inside
    `"operators"`, and a test runs it through both tools.
  - A value goes to the parameter it names also in another letter case (`count` for `Count`)
    or by its label; the answer says so under `adjusted`. A built-in parameter of exactly
    that name goes first (`translate` with a list of values is one: it is `tx`, `ty` and
    `tz`), and a name that fits two is refused.
  - Values take the forms a built-in parameter's take. A text that is an expression is written
    as one for a parameter that names an operator (`"op('noise1')"`), and a value of a
    `python` parameter always is, a number too, as TouchDesigner writes it: as a text it
    arrived empty.
  - `menuLabels` beside `menuItems` are the words shown. Menu keys on another type are refused
    with the type to write.
  - `clampMin` and `clampMax` take yes or no, also as the words an operator's flags take. A
    number there held the value at `min` or `max`, not at that number; it is refused.
  - On an operator that is no component the warning is true now: it names the values left out,
    and for a Script operator the way that does work (`onSetupParameters`).
  - A build that refuses a custom parameter does so before it writes any file.
  - The rule stands in one place, `MCP/engine/core/custom_pars.py` (`take`), which
    `td_validate`, both builds and every check that reads a node's parameters ask.
- **A `"parent"` the `.tox` build cannot follow is refused** (ticket 241). The build kept
  only the last part of what `"parent"` names and never asked what it is, so three kinds of
  design were valid and SUCCESS and gave a wrong file: `"parent": "p/q"`, with `p` holding a
  component `q`, wrote a second `q` at the top level with the operator in it; `"parent":
  "a/b"` wrote a `b` at the top level and no `a`; and `"parent": "x"`, with `x` a Noise TOP,
  a Wave CHOP or a Text DAT, wrote an operator inside an operator. Both tools now refuse a
  path of two parts or more, with the way to list the operator inside that component, and a
  parent that is an operator but no component, in the words they give when such an
  operator lists its own `"operators"` ("'x' is a TOP:noise, not a component, so what it
  lists inside it would not be built"). `geo1`, `/project1/geo1`, `project1/geo1`, `/p/geo1`
  (a path from `/` begins with the top level, whatever its name) and `geo1/` all still mean
  `geo1`, and a parent the design does not have is still a Base COMP the build makes for it.
  A `.toe` build did not read `"parent"`; its answers did not change. *Since ticket 97* (its
  entry has the rule, `core/parent_form.py`) both builds read the form alike and follow a
  path to its end: `p/q` is the `q` in `p`. `a/b`, with neither in the design, stays refused,
  and so does `p/q` with a `q` that stands somewhere else.
  Proof: 836 designs of the form through `td_validate` and both builds, before and after.
  The `.toe` build differs for none. 113 differ, every one by the new sentences, except one
  that now builds right: `"parent": "geo1/"` had written an operator named "" at the top
  level, and now writes the operator inside `geo1`. Of the rest, 17 move from valid or
  invalid to refused by both tools, 3 that only the build took are now refused by it too,
  and 92 were refused already. Over all 9,056 designs `td_validate` answers differently
  for one more, a design of the form inside `"network_design"`, refused before and after.
- **`td_validate` names a palette name nobody registered at every depth, as the build does**
  (ticket 217). `{"name": "pal", "palette": "nosuchthing"}` was refused by both tools at the
  top level, and inside a component (in `operators` or `containers`, at any depth) only by
  the build: `td_validate` said the design was valid. It now refuses it there in the build's
  sentence, with the nearest names, one error for each such component, and with the path the
  build gives it (`/project1/c/pal`) as the `location`. The warning that parameter values on a
  palette reference are not applied is given at the same depths. (Wires into and out of a
  palette component were judged at every depth already.)
- **One name in two parents of the `"parent"` form is two operators for `td_validate` too**
  (ticket 217, pull request 287). A `.tox` build writes `a` in `p` and `a` in `q` as `p/a` and
  `q/a`. `td_validate` refused the design as "Duplicate operator path: '/a' appears 2 times",
  and checked the custom parameters of one `a` against the other's list ("Parameter 'Speed'
  does not exist for COMP:base"). It now counts each operator where the build writes it. One
  name twice in one parent, and any of these designs read as a `.toe`, are still refused by
  both tools in one sentence. Proof: 8,784 designs, 6 moved from refused to valid, all of
  this shape.
- **A wire of the `"parent"` form stays in its parent** (ticket 235). With `n` and `m` in `p`
  and in `q`, the wires `p/n` to `p/m` and `q/n` to `q/m` were joined under the bare names, by
  `td_validate` and by the `.tox` build alike, so every `m` got the wires of both parents: two
  wires `n`, `n` in each Composite TOP, and both tools said valid and SUCCESS. A Null TOP's
  "second" wire, and the same wires written as `"inputs": ["n"]` on each `m`, were refused
  ("Input 0 of 'm' is wired 2 times"). Now:
  - an operator's `"inputs"` are read in its own parent first;
  - the wires into an operator are kept under the place it stands in, and a sentence about
    them names it there (`'p/m'`);
  - a bare wire (`"from": "n", "to": "m"`) whose ends both stand in two parents or more is
    refused by both tools, with those parents. Where one end stands in one parent only, the
    wire is in that parent; where both ends also stand at the top level, it is the top
    level's, whose own list names its own operators by name.
  Both tools read the rule from one place (`core/parent_form.py`, since ticket 97, which
  holds it for a `.toe` too). Proof: 826 designs of the
  form, through `td_validate` and both builds, before and after; 778 are the same. Of the
  48 that differ, 16 move from refused to valid and built; 2, where one bare wire was
  written into two parents, are now refused; 12 build with one wire per target where they
  had several. 18 were refused for other reasons and still are: 15 name the target by its
  place, and 3 have one sentence more or fewer, because a wire is now judged against the
  operator it meets. The other 8,220 designs of the corpus get the same `td_validate`
  answer; their builds take the same path as before.
- **The live tools never send the bridge token through a proxy** (ticket 182). With a proxy
  set in the environment (`HTTP_PROXY`, `ALL_PROXY`) or switched on in the Windows settings,
  each live call went to that proxy first, in plain text, with the token and the script in
  it, even for TouchDesigner on the same machine. The live client and the three scripts that
  talk to a running TouchDesigner now always connect directly. If your machine had a proxy
  set while you used the live tools, make a new token: delete `~/.td_builder/api_token`
  (and clear `TD_API_TOKEN` if you set it), then restart TouchDesigner and the client.
  A TouchDesigner that was reached only through a proxy needs an SSH tunnel now.
- **The live client reads a token file in the encodings people save it in, and names one it
  cannot use** (ticket 198, the client's half; no component change). Saved by hand with `>` in
  Windows PowerShell 5.1 (UTF-16) or in Notepad as "UTF-8 with BOM", the file with the right
  token gave "UnicodeDecodeError" or "'ascii' codec can't encode character", without a word
  about the file. The client now reads UTF-8 with and without a byte order mark and UTF-16.
  Anything else is not sent as a token; the answer names the file (or `TD_API_TOKEN`), says
  what is wrong and what to do, and never shows what is in it. The same for a file that is
  empty or cannot be read. `get_td_info`, which needs no token, says it in a row of its own.
- **TouchDesigner reads the same token files, and never writes over one that is there**
  (ticket 198, the component's half; MCP API 1.22.0, rebuilt `mcp_webserver_base.tox`, swap or
  reload the component as the README says). A file it could not read for a moment at start (a virus
  scanner, a sync tool) counted as missing: a new token was written over the shared one, and
  every client with the old one was refused. A file in UTF-16 or with a byte order mark
  refused every call, without a word on the textport. Now the component reads what the client
  reads, tries a held file a few times, and leaves it as it is when that does not help. The
  textport names the file and the reason, and a later call with a token reads it again, so no
  restart is needed. A new file is written beside its place and moved there only when there
  is none, so two TouchDesigners that start together use one token; on Mac and Linux it is for
  its owner only from the start (the rights were narrowed afterwards). A token shorter than 16
  characters gets one warning on the textport.
- **Two TouchDesigners that start together on an empty token file use one token** (ticket 198,
  the rest of it; MCP API 1.23.0, rebuilt `mcp_webserver_base.tox`). When the file was there and empty, each wrote its own token over it without looking
  again: two starts could end with two tokens, and a token somebody saved into the file at that
  moment was lost. Now one at a time may fill it, and looks again right before it writes. The
  same holds on a drive that can neither move nor link a file. On one that knows no file locks,
  the last look alone has to do.
- **A stored value that cannot be saved is found before the save** (ticket 230; MCP API 1.24.0,
  rebuilt `mcp_webserver_base.tox`). An operator's storage is
  saved in the file, and a value in it that cannot be (a lock, a thread, an open file) opens a
  dialog that stops every later request until someone clicks it. `save_td_project` with
  `mode="increment"` and every `project.save` in a script now look first. When there is such a
  value nothing is saved, and the answer names the operator, the key and what the value is. In
  a script the look comes at the moment of the save, so a script can take the value out and
  save in one go. The look ends after 2 seconds. When it did not see everything, the answer of
  the save, or the error output of the script, says so.
- **A live edit's answer says what TouchDesigner does not** (ticket 227; MCP API 1.25.0, rebuilt
  `mcp_webserver_base.tox`; run in TouchDesigner 2025.33550 but for GLSL MATs). A script that changed a shader gets the
  compile state of every GLSL operator that uses it. A script is told when a plain value ended an
  expression, when `connect()` made no wire, and when cooking is off where it worked. A script
  and the edit tools are told when a reference finds nothing although TouchDesigner gives no warning for it (Render
  TOP `geometry` and `lights`, Geometry COMP `material`, Feedback TOP `top`, Composite TOP `tops`,
  and what four of the Execute DATs watch), and, once in a session for each component, when it was
  inside one that is loaded from a file at the next start. The error tools name where cooking is
  off. All of it takes 400 characters at most, and an answer with nothing to say has none of it.
  A script is watched where it assigns to an operator or its parameters and at seven methods;
  what `setInputs`, `loadTox`, `store` or `appendRow` do is not seen (the
  README of the webserver lists it).
- **A stored value that ends the program when it is saved is refused like the others** (the rest
  of ticket 230; the same component). `save_td_project` gave no answer when a class raised
  `SystemExit`, and a class whose name cannot be read ended the look at its operator, so a lock
  behind it was not found. Of an error the class itself raises, no word is quoted any more. A
  value that can be pickled and not copied is refused as well, because TouchDesigner copies the
  storage before it saves it: a dictionary with `def __getattr__(self, name): return self[name]`.
- **A script does not close or replace a project over unsaved work unknowingly** (ticket 195; MCP
  API 1.26.0, rebuilt `mcp_webserver_base.tox`, not run in TouchDesigner yet). A script with
  `project.quit(...)` or `project.load(...)` is not run while something is unsaved. Its answer gives
  the number of edits made with the tools since the last save, the last eight of them, and what the
  user changed by hand as far as TouchDesigner shows it. The same call with the new argument
  `unsaved_work_is_lost=true` runs; it counts for that call only. Right after a numbered save a quit
  runs at once, also when scripts that only read ran in between. What the script itself changes before
  it closes counts as unsaved too, and a `project.save` that saved nothing counts for nothing. After a
  save by hand it is not known what came since, so the call is held back and says that. Not seen is a
  change made outside the tools that leaves no Undo step and adds no component to TouchDesigner's list.
  The live client asks the component before it sends such a script, and does not send it to one older
  than 1.26.0, which would close at once, unless the call has the argument. A plain `project.quit()` is run as `quit(force=True)`, so no dialog can open.
  `time.sleep` is also refused as `t.sleep` after `import time as t`, and under the name that
  `from time import sleep as x` gives it.
- **With two TouchDesigners open, `get_td_info` says which project answers** (ticket 318; the live
  client only, no new component). Two projects with the component both start on port 9981 without an
  error, and only one gets the calls, whichever window is in front; the client said so only with the
  answer to an edit that was made already. `get_td_info` now says when a second TouchDesigner, or
  another program, listens on the port, names the project that answers, and tells the way out. It asks
  Windows; on another system, or for a TouchDesigner on another computer, nothing is said. The set-up
  pages say how to work in two projects: another **Port**, which counts at once, and a second live
  server entry.
- **"Unsaved changes" of a live project is no longer always "yes"** (ticket 195). TouchDesigner's list
  of changed components has 92 names in an untouched project, and a save does not empty it. It is now
  compared with the list right after the last save. `get_td_info` says yes, no or not known, and a
  checkpoint no longer calls every project unsaved.
- **The numbers of a CHOP are those of all its samples, and a capture has upper limits**
  (ticket 199, the rest of it; MCP API 1.22.0). `capture_op_viewer` gave the minimum, maximum and average of a
  channel's first 1,000 samples as those of the whole channel. All samples are read now; where
  that cannot be done the answer says "the first 1,000 of 5,000 samples". `resolution` goes up
  to 4096 and `depth` of `capture_network_layout` up to 10; more is refused by client and
  component with the limit in the sentence. A DAT shows its first 100 rows, 50 columns and
  5,000 characters, and the answer says what was left out (the columns had no limit).
- **Checkpoints and restore copies say and do what one expects** (ticket 201, findings 11 and
  16 to 18 of the live bridge review; MCP API 1.22.0).
  - The answer to a checkpoint says that it holds the last saved file, and how many edits made
    since then are not in it. It read like a copy of the open project before.
  - The copy made before the first edit of a session is tried again at the next edit when it
    failed; one held file left the whole session without it. Copies older than 30 days are
    removed after a new one, only those with the component's own name; nothing removed them.
  - `save_td_project(mode="increment")` finds out before the save that no file can be made in
    the folder, and saves nothing.
- **The bridge's own nodes are closed to every method that changes them** (ticket 201, finding
  12; MCP API 1.22.0). `exec_node_method` refused `destroy` on them and let `clear` on the component's callbacks
  DAT through, which cut the connection as well.
- **An edit's answer names the node, and says when another project is open** (ticket 201,
  finding 20; MCP API 1.22.0). "Updated 1 parameters, read back as asked." did not say of what. When another
  project had been opened in TouchDesigner since the last call, the edits meant for the first
  went into it and no answer showed it.
- **An edit that fails half-way is named and recorded** (ticket 194, the component's half; MCP
  API 1.22.0). When something failed after `create_td_node` had made the node (a position
  TouchDesigner cannot hold), the answer was an error without the node's path, and
  `get_mutation_status` knew of no edit. Now it names the node, its position, the parameters set
  by then, and says not to create it again. A wire that changed although the edit failed is
  recorded the same way, also for a disconnect. A position outside 32 bits is refused before
  anything is made.
- **Read-only mode works in the component on its own** (ticket 196; MCP API 1.26.0). With
  `TD_BUILDER_LIVE_READONLY=1` a component that ran from the `.tox` alone refused every request,
  reads too, because the list of what only reads stood in the repository. The `.tox` carries it now;
  `TD_LIVE_TOOL_RISK_FILE` still names another one. A missing list is said on the textport at the
  start and in each refusal. In the mode `get_td_module_help` loads no module, because loading runs
  it, and a module that ends the program while it loads gets an answer in either mode.
  `Config/SETTINGS.md` and the component's README describe the mode.
- **A caller without the token reads no name of a folder, a user or a project** (ticket 200; MCP API
  1.26.0). The open route gives the restore copy's status without its path, the 401 says
  `~/.td_builder/api_token`, and after a failed start only a program on the same computer gets the
  reason. The token is checked before the size of a request and before its body is read, and a
  refused request is one line on the textport. With the token nothing changes.
- **With the local-only lock on, the bridge answers only while it listens on this computer's own
  address** (ticket 321; MCP API 1.27.0, rebuilt `mcp_webserver_base.tox`, not run in TouchDesigner
  yet). The Web Server DAT has that address when its server starts. On any other one, and while the
  server moves to it, every request gets 403 with what to do. **A TouchDesigner build whose Web Server DAT has no Local Address
  parameter answers nobody with the lock on:** 2025.33070 has the parameter, the 2025.32820
  parameter capture does not. After a failed start the reason names folders only while the server
  listens on this computer's own address; otherwise it gives the repair without them.
- **The component has a Local Address of its own** (tickets 218 and 321; MCP API 1.27.0). Empty, as
  it comes, is every network interface, as before. A reload leaves it as it was set, like Port,
  Active and Follow Agent. If you had set an address on the Web Server DAT inside an older
  component, type it into the new parameter when you swap or reload the component.
- **Before a call goes out with the token, the live client looks who is on the port** (ticket 321;
  the client alone, any component version). On Windows, with TouchDesigner on the same computer,
  every program that listens on the port has to run under the client's account; if one does not,
  the call is not sent and the answer names the program. `TD_BUILDER_LIVE_ANY_ACCOUNT=1` in the
  client's environment leaves that out, for a TouchDesigner under another account or started as
  administrator, or a port that Windows forwards. On every system the first call, and the first one after a failed connection,
  asks the open route without the token, and the webserver component has to answer it. Where Windows
  does not say who listens, and where the address is not known as this computer's, the call goes out
  and `get_td_info` says that this was not checked.
- **A script that loads another project over unsaved work waits for a save** (ticket 326; MCP API
  1.27.0). With `unsaved_work_is_lost=true` it ran, the answer said success, and then TouchDesigner
  asked in a window that blocks every later call. Now the argument covers `project.quit` only: a load
  is held back, and the answer says how to save and load. The answer of a load that runs says that
  TouchDesigner closes and starts again after it, also when the script failed after the load. The
  client does not send a load with the argument to 1.26.0.
- **`get_td_info` says what its "no" to unsaved changes leaves out** (tickets 321 and 326; client and
  pages, any component): "no (a change the project makes by itself does not show here)". Read in
  2025.33550 with component 1.27.0: a text and an operator the project had made by itself after a save
  showed nowhere, not in TouchDesigner either; the load that followed ran at once, without a window, and
  they were gone. The component's README said that a window can open then. So save right before a load.
  - The two sentences for a 401 no longer give cooking switched off as its usual reason: 2025.33070 and
    2025.33550 give no answer then, and the time-out names the power button. The 401 was seen in
    2025.32820.
  - A component before 1.26.0 is not sent a script with `project.load(...)`; the sentence now also says
    that TouchDesigner can ask in a window.
  - `README.md`, `MCP/README.md` and `docs/DEMO_WALKTHROUGH.md` say that the local-only lock needs
    TouchDesigner 2025.33070 or newer.
- **A script of more than 1,000 lines is not read for what it changes** (the rest of ticket 195; MCP
  API 1.27.0). Reading takes TouchDesigner's main thread 0.1 to 0.3 ms a line. Such a script counts
  as one that changes something, so one that also closes the project is held back once, as over
  unsaved work.
- **Requests and files the component cannot use are named** (ticket 201, findings 13, 22, 23 and
  25; MCP API 1.22.0). A `.DS_Store` or `Thumbs.db` in the `modules` folder stopped the component with a decoding
  error; only `.py` and `.yaml` files are read now, and one that is not UTF-8 is named. `args`
  given as a text called the method letter by letter; anything but a list is refused, and so are
  `kwargs` that are no object. A body that is not JSON was answered with "Missing required
  parameter". The callbacks file from before the standalone component wrote its error where
  TouchDesigner does not read it.
- **The skill lint sees every file of a skill folder, and installs nothing it did not see**
  (ticket 147, code review of 23 December 2026, finding 52; lint, installer and tests, no
  guidance text). The folder rules of ticket 114 read `.md` files only, so a `.txt`,
  `.json`, `.py`, `.glsl`, `.markdown` or `.mdx` file beside `SKILL.md` passed every rule
  without a map row, and `scripts/install_skills.py` copied it. Now one function,
  `skill_files()` in `scripts/skill_lint.py`, lists a skill's files for both scripts:
  every file except dot files, dot folders, `__pycache__`, compiled Python and links, the
  installer's list as it was. Every file in that list other than `SKILL.md`, of any kind,
  needs its link from `SKILL.md` and its row in the "Which file to read" table, or the
  lint fails; a picture or a script needs a row too. `.markdown` and `.mdx` files also get
  the text rules (links, budget, contents, repeats). A link to a file the installer leaves
  out (a dot file, say) fails as `link-resolves`, since the installed copy would not have
  it. A heading, a link or a map inside an HTML comment no longer counts: a renderer hides
  the comment, and Claude Code strips block-level comments from `CLAUDE.md` before the
  model reads it (it documents neither way for a skill file), so a map in a comment
  reaches one reader or the other but not both. Both skill folders hold `.md` files only
  and pass unchanged.
- **The skill installer asks git for the commit once per run** (ticket 178;
  `scripts/install_skills.py`). It asked again for every skill, and for uncommitted changes
  also of a skill it left alone; each question starts a program. And a copy of the
  repository without a `.git` of its own has no commit now ("an unknown commit"): unpacked
  inside another repository, its installed skills named that repository's commit.
- **Live bridge, MCP API 1.16.0: cooking stays on above the component, the save guard
  reads a script in order, a result that cannot be read is an answer, and a GLSL operator
  is OK only when its shader compiled** (ticket 79;
  owner ruling of 23 December 2026 and the code review of that day, findings 17, 18, 19
  and 21; rebuilt `mcp_webserver_base.tox`, swap or reload the component as the README
  says). Every answer that changes:
  - `get_glsl_status` said `✅ GLSL COMPILE OK` whenever nothing had failed. A GLSL POP
    whose Compute Shader DAT is not there has no error and no compile error, only a
    warning about the path, and its Info DAT holds no compile result (measured on
    2025.33550 by ticket 80: three stored builds were called OK, with the warning below
    the verdict). OK is now said only when the Info DAT says "Compiled Successfully",
    every shader DAT a parameter names is there and holds text, and the operator has no
    error. The new answers, for one operator:
    - `⚠️ MISSING SHADER: <node> (<type>)` with `` `computedat` names `glsl1_compute`,
      and no such DAT exists. `` or `` `<dat>` (named by `pixeldat`) is empty; it is
      synced to <file>. `` or `Its shader DAT parameter `computedat` names no DAT.`,
      then `Nothing shows that a shader was compiled: the Info DAT holds no "Compiled
      Successfully". This is not a pass.` (or, when another stage did compile, `The
      Info DAT does say "Compiled Successfully" for what it compiled.`).
    - A shader DAT that is not there or is empty is named first also when TouchDesigner
      reports a compile error for the operator: `⚠️ MISSING SHADER`, the DAT, then
      `TouchDesigner also reports a compile error (below). This is not a pass.` and the
      compiler errors. Before: `❌ GLSL COMPILE FAILED`, with the DAT listed as a source
      like any other. Measured: a GLSL TOP or GLSL Multi TOP whose pixel DAT is gone or
      empty ends with such an error after a later cook, a GLSL POP whose compute DAT is
      empty has one at once. A compile error with every shader DAT in place reads
      `❌ GLSL COMPILE FAILED` as before.
    - `⚠️ NO COMPILE RESULT: <node> (<type>)` with `The Info DAT says neither "Compiled
      Successfully" nor an error, so nothing shows that the shader was compiled. This is
      not a pass.` and up to eight lines of what the Info DAT holds.
    - `ℹ️ NO SHADER TO CHECK: <node> (<type>)` for an operator that has none of the
      shader DAT parameters the check reads and no compile result (a GLSL Select POP).
    - `⚠️ GLSL compiled, but the op has errors` is now said only with "Compiled
      Successfully" in the Info DAT; an operator with an error and no compile result
      gets one of the answers above.
    - With `file_path`: `⚠️ NOT EVERY SHADER WAS COMPILED — shader file …` when an
      operator the file feeds has no shader or no compile result. Before:
      `✅ ALL SHADERS COMPILE OK`. The same headline when the file is empty and
      TouchDesigner reports a compile error for it (before: `❌ GLSL COMPILE FAILED —
      shader file …`); the operator below it reads `⚠️ MISSING SHADER`.
    - The receipt after `create_td_node` and `update_td_node_parameters`:
      `⚠️ MISSING SHADER on <node> after this edit: … Nothing shows that a shader was
      compiled: this is not a pass.` or `⚠️ No compile result on <node> after this edit:
      the Info DAT says neither "Compiled Successfully" nor an error, so nothing shows
      that the shader was compiled. This is not a pass; read it with get_glsl_status.`
      Before: `✅ GLSL compile OK on <node>.` After an edit of an operator without
      shader DAT parameters and without a compile result the receipt says nothing.
      When the missing or empty DAT came with a compile error: `⚠️ MISSING SHADER on
      <node> after this edit: … TouchDesigner also reports a compile error, so this is
      not a pass:` and the compiler errors (before: `❌ GLSL COMPILE FAILED on <node>
      after this edit:`).
    - The component's status and receipt have three new parts: `compiled`, `shader_pars`
      (the shader DAT parameters the operator has) and `"empty": true` on a source whose
      DAT holds no text. `ok` is false without `compiled`, and for a missing or empty
      shader DAT. The file form has `compiled` too.
    - The shader DAT parameters read grow by four (`gdat` of the GLSL MAT, and
      `ptcomputedat`, `vertcomputedat`, `primcomputedat` of the GLSL Copy POP), so a
      text edit of a DAT one of them names now gets the compile receipt, and
      `create_td_node` lists those that are set on the new operator in its `wired
      shader-source pars` line.
    - With a component older than 1.16.0 `get_glsl_status` gives the same answers for a
      compiled shader and for a shader DAT that is not there: the client reads the Info
      DAT text the status carries and the missing DAT its sources name. An empty DAT, or
      an operator none of whose parameters names a DAT, it cannot see: those read
      `NO COMPILE RESULT`, or `GLSL COMPILE FAILED` where TouchDesigner reports a compile
      error for the empty DAT (a GLSL POP, and a GLSL TOP after a later cook); a GLSL
      Select POP reads `NO COMPILE RESULT`. The receipt of an
      older component carries no Info DAT text, so where it said `✅ GLSL compile OK on
      <node>.` the client now says `No GLSL compile error on <node>. This webserver
      component is older than MCP API 1.16.0 and does not say whether the shader was
      compiled: check with get_glsl_status.`
    - What each answer rests on was measured on TouchDesigner 2025.33550 for a GLSL
      TOP, Multi TOP, POP, Advanced POP, Copy POP, Select POP and MAT: the Info DAT text
      of a compiled operator, of one whose shader DAT was destroyed, emptied or whose
      parameter was cleared, and of a healthy one without a docked Info DAT. The table
      is in `MCP/td-webserver/README.md` ("A GLSL operator without a shader"); the
      replies are `tests/fixtures/glsl_status_measured/replies_2025_33550.json`.
  - `update_td_node_parameters` refuses to switch `allowCooking` off on a component that
    holds the webserver component (with the default install `/`): `Refused: /project1
    contains the TD Builder webserver component …, which this tool talks through.
    Switching allowCooking off there stops the webserver: its port closes and no tool can
    switch cooking on again. When a person does, the component starts fresh: its record
    of this session's edits, its restore point record and the kept script results are
    gone. Nothing was changed: no parameter of this call was written. Send the call again
    without allowCooking. A script (execute_python_script) could still do it; do not: ask
    the user.` Before, the edit was done and the port closed (measured on 2025.33550).
    Switching cooking on there, other parameters of such a component, and cooking off on
    any other component are not refused.
  - `execute_python_script`, the save guard: it read the Increment Filename preference
    once, before the script, and judged every `project.save` with it, each against the
    disk as it was then. It now reads the saves in the order the script runs them.
    - **Allowed again** (1.15.0 refused it, with a sentence that was not true for it): a
      script that sets `ui.preferences['general.inc'] = 0`, saves `show.3.toe` beside an
      existing `show.4.toe` and puts the value back. That save writes exactly the name
      asked. (A second class was allowed again by this change and is listed with MCP API
      1.18.0: a relative path after a save at the top level to another folder.)
    - **Refused now:** a script that sets the preference to 1 and then saves, while the
      preference read 0 before (`… while TouchDesigner's Increment Filename preference is
      on (the script sets it to 1 before this save) a save writes the number after the
      one asked.`); a save after a change of the preference the guard cannot follow (in a
      branch, a loop or a function, or to a value that is not a number written out), which
      then counts as on (`project.save('show.3.toe') could land on …show.4.toe, which
      already exists: while TouchDesigner's Increment Filename preference is on a save
      writes the number after the one asked, and this script changes the preference in a
      way this check cannot follow.`); the same new file saved twice in one script
      (`project.save('snap.1.toe') targets …snap.1.toe, which an earlier project.save in
      this script writes: the file exists by then, …`; when the other save sits in a
      branch, a loop, a function or a handler, or the preference is not known, `…
      which another project.save in this script may write: the file can exist by then,
      …`); a relative path that exists in the folder an earlier save of the script
      moved the project to; and
      `project.save(None)` or `path=None` (`project.save(None) is taken as a save with no
      path, which is not allowed in execute_python_script: it can open TouchDesigner's
      overwrite dialog. Whether TouchDesigner takes None as no path was not measured; it
      is refused to be safe.`).
    - What a save of the script writes is counted as measured (ticket 15): with the
      preference on a numbered name writes the next number and not its own, and a
      numbered save writes `<base>.toe` as well. So `snap.2.toe` and then `snap.1.toe`
      is allowed with the preference on, and `snap.1.toe` and then `snap.2.toe` is not.
      Two saves inside one branch, loop or function are not compared with each other:
      they may be the two arms of an `if`.
    - No refusal names a preference value the script had changed by then. The three
      refusals of 1.15.0 keep their text for the scripts they fitted.
  - `execute_python_script` and `exec_node_method`, a result that raises while it is read
    (a generator with a fault in it): the caller got `Handler execution error`, the
    session was not marked as changed, no edit was recorded and nothing was kept, though
    the script had run to its end. Now the edit is recorded and the output kept; the
    component's answer has `result` null and `resultError` with the reason, and the kept
    record has the outcome `ok` with the reason under `error`. The script tool says
    `**Result**: could not be read (ZeroDivisionError: integer division or modulo by
    zero). The script ran to its end, so what it changed is in the project: do not run it
    again for the result. Give `result` a plain value (a number, a text, a list or a dict
    of those).`; the method tool says `The method ran, so what it changed is in the
    project: do not call it again for the result. Its return value could not be read (…);
    call it in execute_python_script and return a plain value.`
  - `create_td_node` (the client; found by ticket 60): "a position was asked for" was read
    from `nodeX`, `nodeY` **and** `parameters`. A create with parameters and no position
    was told `The webserver did not apply nodeX/nodeY; place it with …` by a current
    component, and `⚠️ Not placed: … an older version that ignores nodeX/nodeY` by an
    older one. It now reads `Landed at (x, y), not placed. Pass nodeX/nodeY in the
    creating call to place a node …`, and for an older component `Position not reported
    by this webserver. …`, as for a create that asked for neither.
  - **Two answer changes of MCP API 1.15.0 that its entry does not list** (ticket 61; the
    review found them on 1,500 stand-in networks; both need text that is unlikely on a
    real network). `get_cook_errors`, `get_error_summary` and `get_python_exceptions`
    leave out an error or warning that only repeats a failed callback; 1.14.0 left out a
    record of any kind there, and since 1.15.0 a GLSL compile-failure record on the
    callbacks DAT, or on the operator it is docked to, is kept, and the counts go up
    with it. `get_td_node_errors` tests a warning that names an operator which no longer
    exists as such a repeat by the path it names; 1.14.0 tested it by the path of the
    node asked for, so such a warning can now be shown where it was left out, or left
    out where it was shown.
  - Recorded answers (`tests/fixtures/live_answers/answers.json`): four new cases
    (`update.refused_cooking_off`, `script.result_not_read`, `method.result_not_read`,
    `status.kept_script_result_not_read`) and two changed ones
    (`create.parameters_set`, `create.older_no_position_only_parameters_asked`). For
    the GLSL verdict: 24 new cases (`glsl.no_shader_dat_missing`,
    `glsl.no_shader_dat_empty`, `glsl.no_shader_none_set`,
    `glsl.no_shader_none_of_several_set`, `glsl.no_shader_to_check`,
    `glsl.no_compile_result`, `glsl.no_compile_result_long_log`,
    `glsl.compiled_but_a_dat_missing`, `glsl.older_ok_read_from_the_log`,
    `glsl.older_no_shader_said_ok`, `glsl.older_no_compile_result_said_ok`,
    `glsl.older_no_source_said_ok`, `glsl.file_not_compiled`, `glsl.file_older_no_shader_said_ok`,
    `create.glsl_no_shader`, `update.glsl_no_shader`, `update.glsl_no_shader_empty_dat`,
    `update.glsl_no_shader_none_set`, `update.glsl_no_shader_none_of_several_set`,
    `update.glsl_no_shader_to_check`, `update.glsl_no_compile_result`,
    `update.glsl_compiled_op_has_errors`, `update.older_glsl_compile_not_said`,
    `update.older_glsl_no_shader_said_ok`), and 41 cases that read the replies of the
    live run: `glsl.measured_*` (27), `glsl.measured_file_*` (2),
    `glsl.measured_older_*` (6, the installed 1.15.0 component about the same
    operators) and `update.measured_*` (6, receipts made of those statuses). No
    recorded answer text changed. In seven
    cases only the stand-in reply did, which now carries `compiled` as a current
    component's reply does (`glsl.ok`, `glsl.op_errors_only`, `glsl.file_all_ok`,
    `glsl.file_op_errors`, `glsl.both_arguments`, `create.glsl_sidecars_ok`,
    `update.glsl_ok`).
  - `MCP/td-webserver/README.md` has the steps to reload the component in an open project
    (the Re-Init Network pulse) with the check that the version changed, and
    `MCP/live_client/bridge_contract.py` has nine new rows (seven for 1.16.0, two for the
    unlisted changes of 1.15.0).
- **A script's `project.save` is checked against the file TouchDesigner really writes**
  (ticket 64; webserver component MCP API 1.15.0). `execute_python_script` refuses a
  `project.save()` that could open TouchDesigner's overwrite dialog, which stops every
  later request until someone clicks it. It only looked at the file named. With the
  Increment Filename preference on (TouchDesigner's default) a save to `show.3.toe`
  writes `show.4.toe`, so a script could still land on a file that exists; and the
  keyword form `project.save(path='…')` was not checked at all. The guard now checks the
  next number up as well while the preference is on or cannot be read, reads `path=`,
  and treats a save with only other keywords as a save with no path. The new refusal
  reads `project.save('show.3.toe') would land on …show.4.toe, which already exists:
  while TouchDesigner's Increment Filename preference is on (it is 1) a save writes the
  number after the one asked.` and names `save_td_project(mode="increment")`, as the
  other two do.
- **`get_mutation_status` named the wrong version to an older component** (ticket 60).
  Asked for a kept script result, a webserver component that keeps none answered "that
  needs MCP API 1.10.0 or newer". Script results arrived with 1.14.0, so a project on
  1.10.0 to 1.13.0 was told a version it already had. The sentence now says 1.14.0. The
  new table test found it: a row's sentence may name only its row's version.
- **`get_parameter_detail` answers for the parameter that was asked** (ticket 141). Annotate
  COMP has a built-in parameter `opviewer` and a custom one `Opviewer`; the lookup ignored case
  and answered both questions with the first. Now the exact spelling wins, and case is ignored
  only when nothing is spelled so. A name that then fits two parameters ("OPVIEWER") is answered
  with both names and no record. Old parameter names follow the same rule. It is the only such
  pair in the KB, so for a name spelled as the KB spells it one answer changes. No tool
  description changes.
- **Smaller faults of the live tools, each with its test** (ticket 68; MCP API 1.15.0).
  - `create_td_node`: the review expected TouchDesigner to clean a name such as
    `noise 1` to `noise_1`, so that a call sent again after a timeout would make a
    second node. Measured on 2025.33550 it does not happen: `create()` refuses every
    such name (`Illegal node name specified`) and makes nothing. The tool now refuses
    the name itself, before TouchDesigner is asked, and gives the legal form: `` `noise
    1` is not a name a node can have, and TouchDesigner refuses it. Nothing was
    created. With each character a node name cannot hold replaced by `_` it is
    `noise_1`. `` followed by what to do (use that name, or the node that already
    carries it). Before, the answer was `INTERNAL: Handler execution error: Illegal
    node name specified …`.
  - `get_td_node_parameters`: one parameter too large for a page (a long expression)
    gave an empty page whose "call again with offset=N" named the same offset for ever.
    A long expression is shortened like a long value, an entry that still cannot fit is
    replaced by `[this value is too large for one answer (N bytes as JSON); read it with
    a script]`, and a page always holds at least one entry.
  - `execute_python_script`: a script that raised `SystemExit` (`raise SystemExit`,
    `exit()`, `quit()`) or `KeyboardInterrupt` got no answer at all. It now gets `Script
    execution failed: the script raised SystemExit(3). That only stopped the script:
    TouchDesigner was not closed and the connection still works.`, with what it printed
    before. (`sys.exit()` raises nothing in TouchDesigner 2025.33550: TouchDesigner
    replaces it, it prints `System exit requested with arguments: …` and the script
    goes on.)
  - `exec_node_method` and `get_td_class_details`: an answer cut at the answer limit now
    says `The JSON above is cut in the middle, so it does not parse: read it as text.`
    A cut method result no longer advises to "print less"; it says to call the method in
    a script and return only the part needed.
  - `save_td_project(mode="increment")`: an Increment Filename preference that reads as
    nothing or as a word was set to 0 and the odd value written back. It is left alone.
  - Four test assertions that an earlier clean-up had weakened are back, and one test
    calls every live tool with a failed result and expects a tool error.
- **A component keeps its children however its type is spelled** (ticket 74). A design
  that gave a component as `{"name": "c", "type": "baseCOMP", "operators": [...]}` was
  built as an empty Base COMP, with no warning, and `td_validate` called the design valid
  without looking at the children. Only the spellings `base`, `COMP:base` and
  `"family": "COMP"` kept them: the rule went by a list of type names. It now goes by the
  token the builder writes: an operator whose token is `COMP:...` is a component, and
  with children it is written with them. Measured on `main`: 19 spellings lost the
  children in a `.toe` and a `.tox` build (`baseCOMP`, `basecomp`, `baseComp`,
  `containerCOMP`, `geometryCOMP`, `geoCOMP`, `cameraCOMP`, `replicatorCOMP`, …), under
  each of the three child keys. A tool call could reach the loss with the `xCOMP` forms,
  TouchDesigner's own type names: `td_build_project` refuses the lower-case and mixed
  forms before it builds, for giving no family. One test walks 33 spellings; the files
  are those the `"family": "COMP"` spelling builds, byte for byte. (Correction, review
  finding 33: that comparison was made for the `base` and `container` spellings only, and
  the test took the component's token from the resolver it was testing. `geometryCOMP`
  and `cameraCOMP` kept their children in a node written `COMP:geometry` and
  `COMP:camera`, where the KB says `COMP:geo` and `COMP:cam`. Ticket 87, below, gives
  them the KB's word. The test now compares every spelling byte for byte, and each
  component's token with the build token in the KB's own data.) `td_validate` reads the same rule, so
  it now checks those children (a made-up type inside a `baseCOMP` is an error, it was
  not seen). The rule is `design.is_comp_type` (`MCP/engine/core/design.py`).
  Two smaller gaps of the same kind are closed with it:
  - *A wire into a component with no In ops.* `td_validate` passed it below the top
    level and the build stopped at it. It is in the wire rules both read now
    (`core/wires.py`), in the build's sentence, at any depth; the build says it before
    it writes a file.
  - *A component with no name* was built at `[0, 0]`, on top of its neighbours: the
    layout planner looked for it as `op<index>`, the writer calls it `container`. It
    gets the place a named one gets.
  A third was no gap between the tools and has a test now: a component that gives no
  family (`"type": "container"`) is refused by `td_validate` and, before any build, by
  `td_build_project`'s type check; only the builder class underneath takes it.
  Two more are written up in `docs/KNOWN_ISSUES.md` with the counts, not changed:
  `td_validate` refuses a wire between two families, which the build writes, and four
  other component wire rules are still applied by the build alone. Also there: a component
  with children gets no docked helper DAT (a Replicator COMP's callbacks DAT), whatever
  its spelling.
  **The comparison scripts are in the repository now** (`scripts/design_corpus/`, with a
  README): collect the designs of the tests, the replay traces and Track A, run each
  through `td_validate` and both builders with the code before a change and after it,
  and name every design that differs. For this change, on 1,595 designs (the 1,195 of
  ticket 59, 132 from a new recording of the tests, 268 added for the spellings and the gaps):
  1,438 identical; 145 have their children now, each a design that uses one of the 19
  spellings; 7 are the wire into a component with no In ops; 5 the unnamed component.
  Among the designs `main` already had, three differ: an existing test of that wire
  (not valid before or after, in the build's sentence now) and two existing tests of an
  unnamed component. The answers of `td_validate` that moved from valid are all among
  the designs added here: that wire (5 designs the build refused already) and a made-up
  operator type inside a `baseCOMP` (1 design, an error now that the children are read).
- **A type written as TouchDesigner's own type name is built as that operator** (ticket 87).
  A design may give an operator's type as TouchDesigner's own type name with no `family`
  field: `"type": "geometryCOMP"`, `"audiospectrumCHOP"`, `"thresholdTOP"`. The tool's own
  description offers that spelling. The builder cut the family off and wrote the rest as
  the operator's word in the file: `COMP:geometry`, `CHOP:audiospectrum`,
  `TOP:threshold`. TouchDesigner's words are `COMP:geo`, `CHOP:audiospect`, `TOP:thresh`:
  the KB has them (`build_token`), and the spelling with a `family` field has always
  written them. For 69 of the KB's 647 operators the two differ (24 TOP, 15 CHOP, 10 DAT,
  8 COMP, 7 POP, 5 SOP). `td_validate` called such a design valid and the build answered
  SUCCESS.
  Measured in TouchDesigner 2025.33550: one `.tox` built by `main`'s own tool, eight
  operators in four pairs, loaded into a scratch component and read back in a separate
  call. `COMP:geometry`, `CHOP:audiospectrum`, `TOP:threshold` and `COMP:buttonCOMP` each
  load as a Base COMP at position 0, 0, whatever place the file gives, with no error
  and no warning on the operator itself; the component the file was loaded into
  carries one warning for each, `Bad node type found: "COMP:geometry"`. `COMP:geo`,
  `CHOP:audiospect`, `TOP:thresh` and `COMP:button` beside them load as a Geometry COMP,
  an Audio Spectrum CHOP, a Threshold TOP and a Button COMP, each at its place. So the
  operator was lost and an empty component stood under its name.
  - *The type name.* `core/op_types.py` now reads the family from the end of a type that
    names none (`grounded_token`), in any case and with a space or an underscore before
    it, and asks the KB as it does for the other two spellings. So `geometryCOMP`,
    `geometrycomp`, `geometry_comp`, `Geometry COMP` (the name the wiki shows) and
    `geo` with `"family": "COMP"` are one operator, `COMP:geo`. This holds in every place
    a design can hold an operator. A name the KB does not have is read as before.
  - *A bare name the alias table places.* The same loss by another road: the resolver's
    hand-written table of short names gave a word of its own for eight operators the KB
    has under another word: `camera` (`COMP:camera`, the KB says `COMP:cam`), `threshold`
    (`TOP:thresh`), `resolution` (`TOP:res`), `audiobandeq` (`CHOP:audioband`),
    `audiodynamics` (`CHOP:audiodyna`), `audioparaeq` (`CHOP:audiopara`), `render_pass`
    (`TOP:renderpass`), `audiooscillator` (`CHOP:audioosci`). A design reaches them with
    no `family` inside a component (at the top level a type with no family is refused).
    The resolver (`resolve`) now asks the KB once more with the family the table, the
    container's name or the TOP default chose, for the word they give and then for the
    design's own, so the word in the file is the KB's whenever the KB has that operator
    in that family. The table itself is not changed.
  - *A type that names its family twice.* `"type": "buttonCOMP", "family": "COMP"` and
    `"type": "COMP:buttonCOMP"` were written `COMP:buttonCOMP` when the KB gives the
    operator no build token: 22 of the 669 entries of KB 0.2.2, the Button, Slider and
    Annotate COMP among them. `td_validate` called the design valid, the build answered
    SUCCESS, and TouchDesigner loads a Base COMP from that word (found by ticket 92's
    measurement, and measured again above). With no token from the KB the resolver's older rules decide, and their
    step for a type with a family returned the word as written; the step that removes
    the family ending came after it. The ending is removed now, with or without the KB
    files: `COMP:button`, the word the spellings `button` + family, `COMP:button` and
    `buttonCOMP` alone always gave. An alias the table holds with its family in the word
    (`midiinCHOP`) is still looked up whole, and a type that names two families
    (`noiseCHOP` with `"family": "TOP"`) stays the made-up type both tools refuse.
    One test needs no KB; another walks every operator the KB gives no token and asks
    for it in every spelling. Asked for 19,186 spellings in three containers (57,558
    answers: every KB operator with and without a token, every table entry alone and
    with every family): 4,779 moved, each by losing a family ending or the separator
    before one, none away from a KB token. Of 3,879 corpus designs the word of a node
    moves in 5, all written for this case: only the node files of the named operators
    differ, and no answer of `td_validate` or of the type check moved.

  The KB decides, not a list written by hand: a test walks every operator of the KB and
  asks for its token by type name, by type name in lower case, by the name the wiki
  shows, with the family as a field and as a prefix; all give the KB's token. A second
  test asks every entry of the alias table. Without the KB files nothing is looked up and
  the rest of the name is the token, as before.
  Asked for every spelling of every KB operator and every table entry, in three
  containers (16,107 answers): 4,265 moved, each from a word the KB does not have to the
  KB's token; none moved from one KB token to another. A second test builds one design
  with every KB operator twice, by type name and by short name with the family: the
  two `.toe` builds are the same files byte for byte, and so are the two `.tox` builds.
  Measured on 3,640 designs through `td_validate`, a `.toe` build and a `.tox` build,
  before and after (`scripts/design_corpus/`): the 3,549 of ticket 83 and 91 from this
  ticket's tests and hand-written shapes, every one of the 69 type names among them.
  3,538 are identical in every part and 102 differ:
  - 97 are built with other files: 729 node files hold another word for their operator
    (76 different words, each from one the KB does not have to the KB's). In 89 of the
    97 nothing else differs. In 6 the operator also gets the callbacks or compute DAT
    its type has (`audiodevicesDAT`, `glsladvancedPOP` and others), which moves the
    tiles beside it: the files the spelling with a family always gave. 2 are valid in
    `td_validate` now and were not (`render_pass` in a component, "Operator type
    'TOP:renderPass' does not exist").
  - 1 was stopped by the build's own check and is built now: the six names the wiki
    shows (`"Geometry COMP"` was written as `COMP:Geometry ` with the space).
  - 4 get the answer they got, in a sentence that names the KB's word now
    (`'comp1' is a COMP:geo`, "Parameter 'amp' does not exist for TOP:comp").

  35 of the 102 are among the 1,794 designs of ticket 78 and 26 among the review's
  1,676: a `geometryCOMP` or a `cameraCOMP` in 29 of ticket 74's own tests and 4 of its
  hand-written shapes was built as `COMP:geometry` or `COMP:camera`. In each of the 61
  only the word differs, or the word in a sentence.
  Not in this change: 17 entries of the alias table name an operator the KB does not
  have in that family at all (`particlesgpu` -> `COMP:particlesGpu`, `audioosc`,
  `blend_top`, `level_chop` and others). The build tool refuses a design that uses one,
  so nothing is lost silently.
- **A design inside a wrapper is read whole by both tools, or refused by both** (ticket 151;
  behaviour change). `td_build_project` takes a design as `network_design`, and the
  builders also took one out of a `{"network_design": {...}}` object around it.
  `td_validate` did not: it looked for operators on the wrapper, found none, and judged
  only the operator types inside. A wire the build refuses, rows given twice or two
  operators of one name were valid there. In any other key, the likely one being
  `network` (the name of `td_validate`'s own argument), both tools passed the design and
  the build answered SUCCESS with an empty project. So did a call that gave no design at
  all (code review of 23 December 2026, finding 57).
  - *A design in `network_design`* gets the answer the design itself gets, from both
    tools, however often it is wrapped. That holds for the unknown-parameter check too: a
    name under a top-level operator's `params` is looked up inside the wrapper as it is
    outside it.
  - *The `table_data` argument* reaches the design inside the wrapper. The rows were put
    on the wrapper, where no builder looks: the build answered SUCCESS and the Table DAT
    was empty.
  - *Refused by both tools, in one sentence and before a file is written:* a design in a
    key neither tool reads (the sentence names the key); an object with none of
    `operators`, `containers` and `connections`; an operator list, wires, `table_data` or
    `expressions` beside `network_design`, which the build left out without a word; and a
    `network_design` that is no object, which ended in an internal error.
  - *`td_build_project` with no design* is refused and names what the call holds instead.
    A background build is refused at once, not after it started.
  - `{"operators": []}` is an empty design that is meant, and stays valid.

  What is inside the wrapper is the design: a `meta`, `project` or `standalone` beside it
  is not read (the build never read one there). The rule is in `core/design.py`, and both
  builders, `td_validate`, `td_convert` and the layout planner ask it.
  `docs/KNOWN_ISSUES.md` loses the row "A design inside a wrapper".

  Measured on 6,188 designs (the test suite's, the reviews', 381 hand-written, 50 of
  them for this ticket), each through `td_validate`, the type check and both builders
  before and after: 110 moved, all of them wrapped or with nothing to build. No built
  file changed. 18 move from built to refused, each a shape written for this ticket that
  lost its design or a part of it; 5 of the reviews' designs do so in `td_build_project`,
  for a top-level operator with no family, which it refuses without the wrapper too. The
  110 designs in a sound wrapper get the answer of the design inside, letter for letter.
- **A key at the top of a design that nothing reads is named** (ticket 164; behaviour
  change). `{"operator": [...]}` in place of `"operators"` was a design with no operators:
  the build answered SUCCESS and wrote an empty project. Ticket 151 refused such an object,
  but only when it held none of `operators`, `containers` and `connections`: an empty list
  beside the design in another key (`{"connections": [], "network": {...}}`) passed both
  tools again, and `{"operators": [...], "connection": [...]}` was built without its wires
  and without a word.
  - *A design that lists no operator and no container* beside a key nothing reads is
    refused by `td_validate`, `td_build_project` and `td_build.py`, in ticket 151's
    sentence, which now names the key and the one meant: `"operator" (did you mean
    "operators"?)`.
  - *A design with operators* is built as before, file for file, and `warnings` name the
    key in both tools. A build that fails has the warning too: a wire to an operator under
    `"container"` fails for that key. What stands beside `network_design` is named as well.
  - *`operators`, `containers` or `connections` as arguments of their own* beside a
    `design` are named in the build's answer; they were dropped without a word.
  - `{"operators": []}` stays valid, alone and beside `meta`, a remark (`description`,
    `notes`, ...) or a key that starts with `_`.
  - *With ticket 207:* a list given as `null` does not hide the key either, and a design
    with `palette` at its top gets that ticket's sentence first, alone.

  The keys that are read are one list, `TOP_KEYS` in `core/design.py`; a test compares it
  with what the reader and the builders take.

  Asked of 6,606 designs before and after: 73 answers move, 68 of them of shapes written
  for this ticket. 27 designs are refused that were not refused for this, all of them such
  shapes. The other five are warned about: two of a review's, three with a `meta`,
  `project` or `standalone` beside `network_design`. The 73 and 300 others also went
  through `td_validate` and both builders: no built file of a design that is still built
  differs, and the 300 are the same in every part.
- **One reader for a design** (ticket 59, stages 1 and 2). A design can hold a node's
  children under `operators`, `network.operators`, `children` or the `"parent"` form, and
  its parameters under `params`, `parameters`, `expressions` or a list of expressions
  kept apart. The builder, `td_validate` and six checks each read those spellings with
  their own code, so a check could pass a design the build refused, or warn about an
  operator the build never writes. `MCP/engine/core/design.py` now reads a design once:
  the nodes the builder writes at every depth, one merged set of parameters per node,
  the operator token the builder writes, and a component's In and Out ops in connector
  order. The `.toe` builder, the `.tox` builder, `td_validate`, the item-list,
  custom-parameter, uniform, input-count and wire checks and the layout planner read
  through it. On 1,195 designs (the engine tests' designs, the replay traces' and all 669
  of Track A) the `td_validate` answer and every built file are the same byte for byte,
  except seven designs where a difference is the fix. What changes for a design:
  - *Operator types are checked at every depth.* `td_validate` looked up the type of a
    top-level operator only; a made-up type inside a container or a component is now an
    error too, named by its path.
  - *A wire that repeats a reference.* The wire rules take a wire into an operator
    without inputs as the reference it repeats (a Render TOP wired from the geometry it
    also names). They did so for `"parameters": {"geometry": "geo1"}` and not for the same
    reference written as an expression (the operator's `expressions`, or an expression
    listed apart), which `td_validate` and the build refused with "takes no inputs". Both
    spellings now get one answer.
  - *Input counts go by the type the builder writes.* `td_validate` asked with the family
    the design states, so an operator whose type names no family was never judged: two
    `glsl_mat` operators wired together inside a component passed `td_validate` and were
    refused by the build. `td_validate` now gives the build's refusal, and its hint about
    missing input wires names the operator the builder writes.
  - *A conversion operator's first wire* (a SOP wired into a SOP to CHOP) is taken as its
    source parameter by `td_validate` also when the expertise file cannot be read; the
    builder had built-in defaults for that case and `td_validate` had none.
  - *A component's In and Out ops are ordered by one rule*: `connectorder` from the
    merged parameters, then the name. `connectorder` under `params` beside a `parameters`
    that does not set it was read as not set, so a numbered wire into the component was
    counted to the wrong In op by `td_validate` and by the build.
  - *Point and layer lists are checked on the operators the builder writes.* A node with
    both `operators` and `children` got warnings for the list the builder ignores, and so
    did the `children` of an operator that is not a component. A setting switched on by
    an expression listed apart now counts.
  - *Custom parameter values under `params`* are checked by `td_validate`; it read
    `parameters` only, and the build refused the same value.
  - *Docked helper DATs.* The layout planner leaves out a helper when the merged
    parameters set the parameter it stands for, which is the builder's own question. It
    disagreed with the build when an expression listed apart set `pixeldat` (room kept
    for a helper that is not written) and when `parameters` emptied a value `params` gave
    (no room for a helper that is written).
  - *A `.tox` build of a design whose `operators` holds something that is not an object*
    stops with a sentence that names the list, where it raised an `AttributeError`.

  Five more answers of `td_validate` changed with it and were not listed when it was
  merged (the push review of 23 December found them; each makes it agree with the
  build):
  - *A wire to a node the builder does not write* is refused ("Connection target
    '/project1/c/a' does not exist"), as the build refused it already.
  - *GLSL uniform errors* are no longer given for an operator the builder does not
    write.
  - *The top-level operators of a design wrapped in `network_design`* get the type
    check: a made-up type there was valid and is an error.
  - *An In op with no name counts as an input.* A wire to input 1 of a component with
    two nameless In ops was refused by both tools with "has no In ops"; it is valid and
    the build writes it.
  - *A type spelled with capitals* (`TOP:Noise`, `Noise` with `top`, `Movie File In`
    with `TOP`) is refused inside a component as it was at the top level; the build
    tool refused it already.

  Not in this change: the unknown-parameter-name check reads `params` on top-level
  operators only. Pointed at `parameters` as it is, it would refuse 639 of the 669 Track A
  designs for parameters that exist in TouchDesigner and are missing from the KB's
  parameter lists (`pageindex` and 208 others), so it waits for those lists to come from
  measurement. *Correction:* as merged, the change did run that check below the top
  level, on every node that gives `params`, against this paragraph. Ticket 83 (its entry
  follows) took that back out. The menu-value check (stage 3 of the ticket) waits for
  its own ticket.
- **`td_validate` checks parameter names at the top level only again, and knows a
  component's own parameters** (ticket 83). `td_validate` reports a parameter name the
  KB does not list for an operator: "Parameter 'nosuchpar' does not exist for TOP:noise".
  It reads the `params` spelling of a top-level operator. The one-reader change (ticket
  59) handed every other node the builder writes to that check with its `params` too.
  So the check ran on every nested operator, on a `containers` entry itself and on the
  top-level operators of a design wrapped in `network_design`, while its changelog entry
  said it did not. A design that was valid, and that builds the same bytes, was refused:
  a Noise TOP inside a component with `"params": {"pageindex": 1}`. The owner ruled on
  the question that day (23 December 2026): the check is not widened until the KB's
  parameter lists come from measurement. Today's lists miss 209 names TouchDesigner has,
  and the check on every spelling would refuse 639 of the 669 Track A designs.
  - *Below the top level no parameter name is reported.* A nested node is still handed
    on for its operator type, so a made-up type is an error at every depth; it is handed
    on without parameters. A made-up name below the top level passes unseen, as it did
    before ticket 59 and as it does under `parameters` at every depth. The warning for a
    renamed parameter is not given there either. *Correction* (ticket 97, review finding
    45): a `containers` entry of the top level is looked up in two cases, because both are
    read as a top-level operator: one with `external_tox`, as before ticket 59, and one
    with the name of a top-level operator, since ticket 78 made the two one component.
  - *At the top level nothing changes.* A name under `params` the KB does not list is an
    error; under `parameters` it is not read.
  - *A custom parameter a component declares* (`customPars`, `custom_pars`,
    `customPages`) is the component's own. Set under `params` it was reported as
    unknown, "Parameter 'Speed' does not exist for COMP:base", at the top level for as
    long as custom parameters have been built and below it since ticket 59, though the
    build writes it. It is not reported now, and neither is a value of a parameter that
    has several (`Tint` of style rgb: `Tint`, `Tintr`, `Tintg`, `Tintb`). A name the
    component does not declare is still unknown. So is one on an operator that is not a
    COMP, where custom parameters have no effect. A bad value gives the one error about
    the value.

  Measured on 3,549 designs through `td_validate`, a `.toe` build and a `.tox` build,
  before and after (`scripts/design_corpus/`): the 1,794 of ticket 78, the 1,676 of the
  push review, 79 from this ticket's tests and hand-written shapes. No built file
  differs. 3,389 `td_validate` answers are identical and 160 differ, by one thing: 610
  "does not exist" errors are gone. No error or warning is new and no other message is
  gone. 64 designs were refused for this alone and are valid again (26 of the review's,
  38 of the new ones). 96 are still refused for another reason: 91 of the review's, 4
  new, and one older test design whose top-level component gives its declared custom
  parameter a bad value (the value's error stays, the "does not exist" beside it is
  gone).
  The review counted 88 of its designs that the one-reader change moved from valid to
  refused, 38 of them for a parameter name alone; all 38 reproduce on that commit. 26
  are valid again. The other 12 have no parameter-name error left and are refused for
  what two later changes report: an operator type inside a component (2, since ticket
  74 reads the children of every component) and a part no build would write (10, ticket
  78: 7 two nodes of one name, 3 operators listed inside an operator that is no
  component). None of the 88 has a parameter-name error left. On the 334 of the
  review's designs that reach the semantic stage today, the parameter-name errors are
  the ones the review recorded before the one-reader change, less 8 that named a
  component's declared `Speed`.
  Widening the check stays with ticket 59, stage 3: after the rebuilt KB is in use and
  the Track A designs are measured again. `docs/KNOWN_ISSUES.md` has the row.
- **A script reaches the callbacks DAT whichever text field it is written in, or the answer
  names the field that works** (ticket 270, from ticket 175's hunt of the offline path:
  findings R21, R26, R27, R167 and part of R29).
  - 28 kinds of DAT are run by TouchDesigner from the callbacks DAT beside them (Script, Web
    Server, Web Client, WebSocket, MQTT Client, OSC In, MIDI In, Serial, TCP/IP, UDP In,
    Folder and 17 more: `KB/docked_dats.json`). `"content"`, `"text"` and `"textContent"` on
    one of them were written into the operator's own text, which nothing runs, while the
    callbacks DAT kept the default script; both tools said valid and SUCCESS. One string
    there is now the text of the callbacks DAT, in a `.toe` and a `.tox`, embedded and
    linked, at every depth. Beside `callbacks` or `script` with another text it is refused
    as given twice (both were written without a word: one ran, one did not). A list there
    is never read as the script. `callbacks`, `callback` and `script` are read as before
    (`script` is still written into both DATs), and Text, Table and Clip DAT and the seven
    Execute DATs keep their text. `"script"` beside `"callbacks"` with another text was
    built without a word as well, one script in the callbacks DAT and the other in the
    operator's own text; it is refused as given twice, as on a Script CHOP. With the same
    text in both it is built as before.
  - A text field on an operator that is no DAT was refused with "has no DAT for it ... Put
    it in a Text DAT", also for the 45 kinds of operator that have a helper DAT for a text.
    The refusal now names the field of each helper, as a field beside `"name"`: "a
    CHOP:script keeps its script in "callbacks"", the three fields of a GLSL Copy POP, the
    `keys` of a Ramp TOP. (A text behind an empty field that is read first for the same DAT,
    `"shader": "  "` beside a real `"pixel_shader"`, is built since ticket 97.)
  - An operator that has the parameter `callbacks` and no helper DAT of the build's (UDP
    Out, OSC Out and Art-Net DAT, Clip CHOP, Movie File In and Point File In TOP) was told
    "the text of a DAT goes in "content"", which puts the script where nothing runs it. It
    is now told to put the script in a Text DAT and to name that DAT: `"parameters":
    {"callbacks": "<its name>"}`. Without a KB nothing knows the parameter, and the old
    words stand.
  - `"parameters": {"callbacks": "def onCook(scriptOp):\n ..."}`, and the same in
    `pixeldat`, `computedat`, `pdat`, `vdat`, `rules`, `dat` and every other parameter that
    names a helper DAT, wrote the whole script as the parameter's value and docked no DAT:
    valid, SUCCESS, and the script in no DAT. A value with a line break is now refused by
    both tools, with the field to use. With a space or a bracket and no line break it is a
    warning (`TEXT_WHERE_A_DAT_IS_NAMED`; a pattern and several names hold them too), and
    the check of names (ticket 219) says nothing more about that value. A name, a path, a
    pattern without brackets, an expression and `{"raw": ...}` are as before.
  - The designer expert's `build.md` gave `content` as the field of a Script DAT; it gives
    `callbacks`.
  The rule is `script_in_callbacks` in `core/design_parts.py`, which `td_validate`, both
  builds and the layout read through the same three readers. Proof
  (`scripts/design_corpus/`, no model run): of 9,493 designs recorded before this ticket the
  shared reader answers 109 differently and both tools 104. In 11 of them the script moves
  into the callbacks DAT (ten designs of a review and finding R21's own); 1 is refused that
  was built (finding R26's own, a script as the parameter `callbacks`); 91 were refused and
  are refused in the new words; 1 built design gets the new warning, and 5 more would get
  it if both tools did not refuse them for another reason. 150 of the other 9,384, drawn at
  random, come out of `td_validate` and both builds the same, file for file. 386 new
  designs of this ticket's shapes, 78 of them in `handwritten.py`, were sent with them. The
  refusal of `script` beside `callbacks` came after an independent read: the shared reader
  answers none of those 10,300 designs differently for it, only the two new designs that
  show it (three more in `handwritten.py`).
- **Every operator gets the helper DATs TouchDesigner gives it, of the right kind** (ticket
  280, from ticket 175's hunt of the offline path: findings R87 to R90).
  - A link parameter set to the name the build gives the helper (`"parameters": {"callbacks":
    "timer1_callbacks"}` on a Timer CHOP named `timer1`), with no operator of that name in
    the design, wrote the line and made no DAT: the operator pointed at nothing, and both
    tools said so only as a warning that the name "finds no operator". It held for all 78
    helpers that hang on a parameter (`callbacks`, `pixeldat`, `computedat`, `pdat`, `vdat`,
    `rules`, `dat`, the three shaders of a GLSL Copy POP, the tables of the DMX, NDI and
    audio operators). Such a link now counts as no link: the build makes the helper with
    TouchDesigner's own first text, as it does when the parameter is left out, in a `.toe`
    and a `.tox`, embedded and linked, at every depth, under `"parameters"` and `"params"`.
    The room the layout keeps for the operator agrees. Any other name, a path (`./name`,
    `/project1/name`), another letter case, an expression, the design's own DAT of that
    name and an operator of that name that is no DAT are read as before.
  - A node of that name on another level of the design (one level up or down, outside the
    container, under a `"parent"`) is the one the link means. TouchDesigner does not find
    it from there, so the build makes no second DAT, and both tools say as before which
    path finds it: "Write '../timer1_callbacks' for the 'timer1_callbacks' of the design."
  - Two operators may share that helper: `timer1` names its own `timer1_callbacks`, and
    `timer2` links it too and carries the script. The DAT is made once and holds that
    script, as it did before this ticket, in either order, embedded and linked. A text and
    rows for one such DAT are refused. A `timer1` that names no DAT gets a helper of its
    own, so there the two texts stay refused (ticket 97). And as with a link that is left
    out, a node whose name differs from the helper's only in letter case is refused: the
    one would be written over the other.
  - The three ways to write one value name one DAT: `"x"`, `{"raw": "x"}` and `{"value":
    "x"}` (with `"mode": "constant"` or without). `raw` writes the line as it is given; it
    does not ask that the operator is left without its helper. `{"value": "mine"}` beside
    the operator's own text was refused as "an expression", which it is not: the text now
    goes in the DAT `mine`, as with the plain name. An empty `{"value": ""}`, which
    `td_convert` writes for a link a person emptied, stays empty.
  - The map of a DMX Out POP was written as `POP:dmxmap`, a type that does not exist. It is
    `DAT:dmxmap` and starts switched off (`active off`, `excludeunused on`), as
    TouchDesigner makes it. A helper is a DAT whatever family its operator has.
  - The status helper of an Engine COMP (`<name>_info1`) was written as a second Info DAT.
    It is an Info CHOP with `infotype enginestatus`, as TouchDesigner makes it; `_info2`
    stays the Info DAT. The design's own Info CHOP of that name is that helper, and the
    warning that the build "has no Info DAT" for it is gone.
  - A helper that holds no text (that Info CHOP, the DMX Map DAT) is only an operator of its
    own kind. A design's DAT of another kind under its name took its place without a word;
    the build now says that the operator has no such helper, and why.
  - A GLSL Advanced POP got `outputattrs P`, a parameter it does not have, so the list of
    what its shader writes stayed empty. It gets `ptoutputattrs P`, and only when the
    design names none of `ptoutputattrs`, `primoutputattrs` and `vertoutputattrs` (a design
    that named one of them got the stray line beside it). A GLSL POP keeps `outputattrs P`.
  - A GLSL Select POP got a docked Info DAT. TouchDesigner makes it without one, and so
    does the build. Every other GLSL operator keeps its Info DAT.
  - `"shader"` and `"compute_shader"` on a GLSL Copy POP stay refused: the refusal names its
    three fields (`ptCompute`, `vertCompute`, `primCompute`) since ticket 270, and a test
    now holds it. The build's warning that it "does not read" those three fields, while it
    writes their text, is gone with ticket 97.
  Which helpers an operator gets, and what each is written as, stands in
  `core/node_layout.py` (`docked_children`, `no_link`, `link_value`, `helper_token`,
  `own_kind_only`, `info_fallback`); the layout, `td_validate` and both builds ask there. The GLSL POP's list is
  `design_parts.output_attrs_default`, read by `writer_params` and by the builder's own
  step. `KB/docked_dats.json` says what the two special helpers are (`"family"`,
  `"params"`), edited by hand as in ticket 103; no KB build. Proof
  (`scripts/design_corpus/`, no model run, no TouchDesigner): of 10,709 designs, 78 of
  them new with this ticket, 93 come out differently, 50 older ones and 43 new. In 28 the
  helper is made and the warning of both tools is gone (finding R88's own and 27 new); in
  6 the map is a DAT; in 12 the status is an Info CHOP, in 1 more the design's own Info
  CHOP is taken for it without the warning, and in 4 more the warning says which helper
  is missing; in 5 the Info DAT of a GLSL Select POP is gone; in 29 a GLSL Advanced POP
  has `ptoutputattrs P` or loses the stray line; in 3 a text goes in the DAT that
  `{"value": ...}` names, where the build refused it, and 11 generated ones stay refused
  without the untrue "an expression". Two designs that hold every operator type count in
  four of these. No design is refused that was not before. 150 of the others, drawn at
  random, come out of `td_validate` and both builds the same, file for file. (Those runs
  were made before ticket 97 came in and the shared helper was repaired; two designs of a
  shared helper are in the corpus since.)
- **A build no longer leaves a part of the design out and answers SUCCESS** (ticket 78).
  In the second skills A/B round (48 model trials) 11 of the 12 failed trials, in every
  arm, had one cause: the design named the right part, `td_build_project` left it out
  and answered SUCCESS, and `td_validate` had called the design valid. Three losses:
  - *A component described twice.* `geo1` among the operators as a Geometry COMP with its
    instancing parameters, and an entry named `geo1` under `containers` for what goes
    inside it. The `.tox` build wrote a plain Container over the Geometry COMP and the
    parameters were gone (the `.toe` build ended right only because it writes operators
    after containers). An operator and a `containers` entry of the same name on the same
    level are one component now, at any depth: the operator's type, parameters and
    position, the entry's operators, wires and containers inside it (`design.joined`,
    `MCP/engine/core/design.py`). `td_validate` reads the same node, so a wire into it
    is checked against the In ops it really has. A pair that cannot be one node is
    refused and both places are named: two types, two positions, one parameter with two
    values, an inside listed in both, an operator that is no component or that loads
    its inside from a file.
  - *Shader text beside a link parameter.* A GLSL TOP with `pixel_shader` and
    `"pixeldat": "glsl1_pixel"`, a GLSL POP with its shader and `computedat`. The link
    was read as "the design brings its own DAT": no DAT was made and the text was thrown
    away. The text now lands in the DAT the link names. The build docks that DAT under
    the linked name when the design has no operator of the name; a DAT of the design
    that has no text takes it; one with the same text is left alone. Refused, both
    places named: a DAT with another text, an operator that is no DAT, a link that is a
    path or an expression. Embedding is as ticket 72 left it: the text is inside the
    built file unless the design says `"standalone": false`. The same holds with no
    link for a Text DAT the design names like the helper (`glsl1_pixel`): it takes the
    operator's text and the operator is linked to it, whichever of the two is listed
    first. Listed first it used to stay empty and unlinked.
  - *Rows passed in the tool's `table_data` argument beside `network_design`* never
    reached the builder, and the Table DAT was built empty. Found by sending the stored
    calls through the tool itself: 7 of the 70 stored builds passed their rows that
    way. The tool now puts the argument's rows into the design on every route, beside
    the design's own `table_data` (which it used to replace); two different sets of rows
    for one table are refused.

  Under them is one check in two halves (`MCP/engine/core/design_parts.py`), shared by
  `td_validate` and both builders:
  - *Before a file is written*, `settle` works out where every operator and every text
    of the design goes. What no build would write is a refusal that names it, in the
    same sentence from `td_validate` and from the build: two nodes of one name in one
    place; operators listed under a second child key of a node, inside an operator that
    is no component, inside a component that loads its inside from a file, or, for a
    `.tox`, inside a parent of the `"parent"` form; a text field on a node that has no
    DAT for it (`"content"` on a CHOP, `"script"` on a component written with children);
    one text in two fields with two contents; rows in `table_data` for a name no DAT
    has. Each of these was built before, with the part left out. Two more stopped the
    build with a Python error and are a sentence now: a list given as shader text, and
    a child key given as an object (`"children": {"operators": [...]}`, which a model
    wrote in the first A/B round and `td_validate` called valid).
  - *Before a build answers*, it reads back what it wrote: every operator of the design
    is in the working folder with its type, and every text is in its DAT, or in the
    file a linked build links. A missing one fails the build with a sentence that names
    it, and no file is collapsed from the folder. A test takes a part away after the
    design is read (an operator, an operator inside a component, a shader, a table's
    rows, an operator's type) and gets that failure from both builders and from the
    tool.

  The fields a text is read from are in `design_parts` once. The builder and the layout
  planner ask it (`docked_text`, `dat_script`, `dat_rows`,
  `node_layout.docked_children`), so what the check expects is what the builder writes:
  98 operator types crossed with 21 text fields through both builders (4,116 builds)
  gave no build the check stopped and none that was built against a refusal.

  Measured without a model run. *The 70 stored `td_build_project` calls of both A/B
  rounds, sent through the tool again with the models' own arguments:* of the 12 failed
  trials of round 2, 11 pass their scenario's check and the twelfth fails as before (a
  parameter the model set wrong); 6 more stored builds had lost a part the same way (4
  of round 2 in trials that passed on a later build, 2 of round 1) and pass; 49 pass
  before and after; 2 were refused then and are refused now; 1 of round 1 fails as
  before (the model left an operator out). The 12 failed builds are a tracked fixture
  (`tests/fixtures/ab_rounds_lost_parts.json`) with a test each.
  *The design corpus* (`scripts/design_corpus/`), 1,794 designs: the 1,595 of ticket 74,
  the 12 stored builds, 42 shapes written for this ticket, 145 from its tests. 1,672 are
  identical. 62 build before and after with other files: 33 a component described
  twice, 17 a text in the DAT the build makes for it, 10 a text in the design's own
  DAT, 1 the link to such a DAT, 1 the order of its files. 60 are refused. 56 of them
  were built with a part left out: 14 a pair that cannot be one node, 10 two child
  lists on one node, 8 a text beside a link that cannot be followed, 6 rows in
  `table_data`, 4 two nodes of one name, 4 a text with no DAT for it, 4 one text in two
  fields, 2 operators inside an operator that is no component, 2 inside a component
  that loads a file, 2 the `"parent"` form beside a list of its own (the `.tox` build
  only). The other 4 give a child key as an object and ended in the Python error. Among
  the 1,595 older designs 11 differ: 10 of those refusals (7 two child lists, 1 the
  children of an operator that is no component, 1 the `"parent"` form, 1 two operators
  of one name), each a design written earlier to pin that reading, and one GLSL TOP
  that now gets the link to the design's DAT of its helper's name. The tests that
  pinned a list left out now expect the refusal; which list the reader takes is
  unchanged.
  Written up in `docs/KNOWN_ISSUES.md`, not changed: the check reads operators and
  text, not parameters; and a DAT named like a helper, listed before an operator that
  carries no text of its own, is still not linked.
  *Corrections* (ticket 97, its entry follows): the check stopped builds that had lost
  nothing, and blamed the builder. The 4,116 builds above held no table with a flat list
  of rows, no table docked to an operator and no two linked shaders of one name. Of the
  refusals named here, those for something a design says twice in the same words are
  gone, and the `"parent"` form is read in a `.toe` too.
- **A design `td_validate` calls valid is built whole, or both tools refuse it in the same
  sentence before a file is written** (ticket 97; findings 29 to 32, 34, 35, 38 and 45 of
  the push review of 23 December; behaviour change for `"parent"` in a `.toe`). Ticket
  78's check of the finished build stopped designs with nothing wrong in them, and the
  stop blamed the builder. Both tools refused other designs for saying one thing twice.
  And some parts were still lost behind SUCCESS. One rule decides now. What a design says
  twice, and alike, is said once. A name is a name wherever it stands. A design is refused
  only when it says two different things or nothing a build can follow, and the sentence
  names the places. The builder is blamed only by the check of the finished build, which
  reads the files with code of its own.
  - *The rows of a table have one meaning* (29, 30). `design_parts.table_rows` says it, and
    the builder, `td_validate` and the tool's `table_data` argument ask it. A flat list,
    `"rows": ["a", "b", "c"]`, is one row, as the builder has always written it. Beside
    rows, an item that is no list is a row of one cell; its letters were written as cells.
    The table docked to an operator (the `keys` of a Ramp TOP) takes text or rows, embedded
    or linked, and `table_data` under that table's name (`ramp1_keys`) fills it. Refused:
    rows given as objects, and a cell with a tab or a line end in a table that a build with
    `"standalone": false` keeps in a tab-separated file. Only a Table DAT holds rows: both
    tools refuse them on any other DAT, in `table_data` for one, and for a helper table that
    is linked to one; they were built behind SUCCESS. One type was read in TouchDesigner
    2025.33550, the Text DAT, and it shows such a table file as nothing. For the others this
    is inferred: a Select, Merge or Null DAT makes its own table, and a Script, In, Out or FIFO
    DAT was not read. (Nor was an Art-Net DAT: rows given to it are written, with the warning
    of ticket 296.) Where the DAT has its script or text as well, the sentence says to take the
    rows out. It also answers a script given as a list of its lines
    (`"content": ["def onStart():", "\treturn"]`), on which the build stopped and blamed itself.
  - *A carriage return is in no cell* (35). `\r\n` and a lone `\r` end a row. They stayed in
    the cells, and the check did not see it because it split the text with the writer's
    own code.
  - *One file holds one text* (31). With `"standalone": false`, two `glsl1` in two
    components shared `shaders/glsl1_pixel.glsl`. The first keeps that name and one with
    another shader gets `shaders/<component>/glsl1_pixel.glsl`. Each of these names goes by
    ticket 208's rule for a folder two projects share. A `glsl1` with no shader beside one
    that has one showed the other's. Refused: two DATs that name one `file` and carry two
    texts.
  - *Two names of one place that differ only in upper and lower case* (ticket 240, review
    finding 91) are one file on Windows, though TouchDesigner itself holds both. `td_validate`
    said valid, and the build stopped with its files written: it blamed itself, or found the
    packed file incomplete. Both tools refuse them in one sentence that names both and the
    place: `Noise1` beside `noise1`, two such components, and an operator named like a helper
    DAT the build makes (`G_Pixel` beside a GLSL TOP `g`). In two components such names may
    stand.
  - *Said twice, and the same* (32) builds: one list under `operators` and `children`, the
    rows of a table in two places, and a component listed as an operator and as a
    `containers` entry that holds only `containers`.
  - *A name in a text field is a link* (32). `"callbacks": "timer1_callbacks"` and
    `"pixel_shader": "my_frag"` beside a DAT of that name are the link to it. The first was
    refused; the second made a helper DAT that held the name as its text. A link that names
    the operator itself is refused in a sentence that says so (31).
  - *`"parent"` means one thing in a `.toe` and in a `.tox`* (32, 34). An operator that names
    a `"parent"` is inside that component, as if the design listed it there. The `.toe`
    build wrote it at the top level and said nothing. The `.tox` build made up a second
    component when a `containers` entry had the name, and a top-level `project1` for
    `"/project1"`. `MCP/engine/core/parent_form.py` reads the form once, for both tools and
    every check, so wires, layout and types are judged as in the nested design. A parent the
    design does not describe is a Base COMP made for it, and both tools say so. A parent
    that says another place than the one the operator is listed in is said in a warning.
    A path is followed or refused, and never cut to its last name: `"viz/geo1"` with `geo1` at
    the top level is refused, whether the design has a `viz` or not. The refusal says where
    `geo1` stands and gives both ways out. Refused as well: a parent that is no
    component or loads its inside from a file, one further
    down the path of such a node, a path with two names the design does not describe
    (`"a/b"`), a name two components have, two operators inside each other, and a wire over
    the component's edge that goes through none of its In or Out ops, which TouchDesigner
    drops.
  - *One name in two components of that form* (review findings 85 and 88). Ticket 235 keeps
    the wires of `p/n` to `p/m` and `q/n` to `q/m` apart in a `.tox`. Its rule is part of
    the one reader now and holds in both builds and at every depth: a bare name that
    several components could mean is refused with their names, for one end of a wire too
    (`../n` to `m`). An end with its path says where the other one stands: `p/n` to `m` is
    the wire in `p`, and with a second `m` at the top level both tools say how it was read.
    Two things are new: `p/out1` to `m` then leaves `p` through its Out op, and
    `/project1/m` is the one at the top level (review finding 99); both were written inside
    `p`. A bare name is not looked for inside a component the wire goes into or comes out of:
    `src` to `in1`, the In op of `p`, is refused in both forms, here with the path to write
    (`p/in1`). Two components `p/m` and `q/m` shared the wires into their In ops; each gets its
    own (ticket 284). An operator of the top level that takes its input from one only `p`
    has is refused; the wire was written into the operator of its name in `p` (ticket 285).
    `"parent": "p/q"` made a second `q` at the top level beside the one in `p`, and an
    operator with a Noise TOP as its `"parent"` was written inside that TOP. An operator
    and a `containers` entry of one name were one component whatever their `"parent"`s
    said; in two places they are two. Where only one of the two names a parent and the
    entry tells what the operator leaves out, they are read as one, and both tools say so,
    in the refusal too when that puts two operators of one name into it.
  - *A node is not inside itself.* An operator `geo1` and a `containers` entry `geo1` with
    `"parent": "geo1"` are one component with the entry's inside; the `.tox` was written with
    a second `geo1` in the first. A `containers` entry that gives a `"parent"` and nothing
    else of itself, not even a name, is the inside of that component; it was a Container COMP
    called `container` beside it, and the component stayed empty. Both tools say how such a
    design was read.
  - *A blank text does not hide the one beside it*, as a value that is no text does not
    (ticket 242): `"shader": "  "` with a `"pixel_shader"` was refused because "a TOP:glsl
    has no DAT for it".
  - *Names in the place of operators* (`"children": ["n1", "n2"]`) are refused with the way
    to write it. The build ended in a Python error.
  - *Given where no build reads it* is refused with the place it belongs in; it was left out
    behind SUCCESS: operators inside a `containers` entry that is no component (`"type":
    "noise"`; for `"type": "null"`, which without a family is read as CHOP:null, the sentence
    asks for the family), and wires listed in an operator that is no component, in a
    component with nothing inside, or in a second list under `"network"`.
  - *Something else than what is read there* is refused by both tools at every depth:
    `"operators"`, `"containers"` or `"connections"` that is no list, `"params"` that is no
    object of names, a `"palette"` or `"external_tox"` that is no text. Inside a component
    `td_validate` called nearly all of these valid (a list as `"params"` ended it in a
    Python error) and the build ended in a Python error or left the part out.
  - *An external component under `containers`* is built from its file. It became an empty
    Container COMP without a word. `td_validate` no longer says that the custom parameters
    of an external component have no effect; the build writes them.
  - *Long cells and large tables.* A cell of more than 255 bytes ended the build ("byte must
    be in range(0, 256)"), and a table of more than 255 rows or columns was written with
    counts TouchDesigner reads differently. Counts and lengths have four bytes now, as in 70
    tables TouchDesigner saved. TouchDesigner 2025.33550 read built tables of 300 rows, of 300
    columns and with cells of up to 1,000 letters, every cell as written.
  - *Found with the design corpus.* `td_validate` called a design valid that only the build
    refused, after it had begun to write: a field of a list given by its label
    (`"Position"` on a Line POP) that cannot be read or is given twice. Both tools say it
    now. A list given to a menu parameter (`"type": [1]`) ended the build in a Python
    error; it is written as text, with the builder's warning, as for any other parameter.
  - *Where tickets 237 and 270 meet.* A Script DAT with its script in `"content"` and a
    `"file"` beside its name was told to give its text in `"callbacks"`. Both tools now say
    that its text is the one in `"content"`.

  Measured on all 8,496 recorded designs, beside `main` at `fcfbef58`. 172 that were refused
  or stopped are built. 92 that were built with a part missing or in the wrong place are
  refused: 33 of them give rows to a DAT that is no Table DAT, and in 27 the component that
  operators name as their `"parent"` loads its inside from a file. Six more have two names
  that differ only in letter case; they were stopped after the build, when the packed file was
  read back, and are refused before it. 165 are built with other files, 121 of them the
  `"parent"` form in a `.toe`. No stop blames the builder (65 did), no build ends in a Python
  error (50 did), and no SUCCESS holds a table written wrong (5 did). The 669 operator test
  designs, and the 68 recorded from trials, evaluations and the builds of two tickets, keep
  every answer and every file.
- **A `"parent"` written from the root of the file finds its component, and one that goes up is
  refused with advice a build can follow** (ticket 97, after the last read of its pull request).
  - *`"parent": "/main/geo1"`* is the `geo1` of the file `main` also when a node inside a
    component has the file's name (`v/main`): `geo1` at the top level was refused ("not in
    'main'"). Where the top level has no component at that place, the path goes through
    `v/main`, as it did. With a component at both places it can mean either, and is refused
    with the paths of both; the operator went into the inner one without a word.
  - *A path that goes on below a name two components have* (`"/main/k"`, a `main` in `v` and one
    in `w`) is refused with the whole path to give, `"v/main/k"`. The sentence gave `"v/main"`,
    and the design that followed it lost the `k`.
  - *`"parent": "../geo1"`* is refused with the place where `geo1` stands. The sentence went on
    to say that `..` should be added to `"operators"`, which no build takes. A path that goes
    up and finds nothing (`"../x"`, `".."`) says that nothing is above the top level; `".."`
    alone was "Operator name '..' cannot contain '.'".
- **`td_validate` and the build give one answer for a component's wires, a conversion
  operator's first wire, the operator count and `table_data`** (ticket 88). Five places
  where the two tools still answered differently:
  - *The wires of a component the design defines.* A wire joins operators that share a
    parent, so it enters a component through an In op and leaves it through an Out op.
    The build refused a wire that did anything else. `td_validate` shared two of those
    rules (ticket 74) and called the rest valid: a wire with no In op named into a
    component where it is not clear which one it takes (several In ops, or one that
    another wire takes), a wire with no Out op named out of a component with several Out
    ops or with none (refused at the top level by a stage in other words, valid below
    it), a wire that names an operator inside a component that is not one of its In ops,
    a wire whose source is inside a component and is not one of its Out ops, and a
    component wired into itself. The rules are in `core/wires.py` now and both tools call
    them: `td_validate` refuses such a design in the build's sentence, at any depth.
    The build said three of them while it wrote the component, with part of the folder
    on disk; it says all of them before a file is written. Three things change in the
    sentences with the move. A wire with a fault at its source is still judged at its
    target, so two faults on one wire come in one answer. A component below the top
    level is named by its path (`'outer/b'`), and the example is written as the wire's
    own list writes it (`"from": "b/out1"` in the list inside `outer`,
    `"from": "outer/b/out1"` in the list above). One wire written twice in a design
    gives one sentence.
  - *The first wire into a conversion operator* (`sopto`, `topto` and `datto` CHOP,
    `chopto` TOP, SOP and DAT, `sopto` DAT). The build takes it on purpose and writes it
    as the operator's source parameter. `td_validate` refused it ("Cannot connect SOP to
    CHOP"), against the guidance, which says a wire or the parameter is enough. It is
    valid now when the source is of the family the operator converts from.
  - *`"from": "noise1/out1"` where `noise1` is an ordinary top-level operator.* The build
    reads the source as `noise1`; `td_validate` said "Connection source
    '/project1/noise1/out1' does not exist". It reads it as the build does.
  - *The `operators` count of a build's answer* read two levels, and only the `operators`
    spelling of a container's children: a design of 9 operators four levels deep answered
    `"operators": 2`. It counts every operator the design lists, at any depth and in any
    spelling. A `containers` entry is not counted itself, as before.
  - *`table_data` in `td_validate`.* The build tool takes table rows as an argument beside
    the design. `td_validate` had no such argument, so rows for a name no DAT has, or two
    different sets of rows for one table, passed validation and failed the build.
    `td_validate` takes the argument and reads it as the build does, in the build's
    sentences.

  Still two answers (known issue, shortened): a wire of another family into a conversion
  operator, and a wire between two families into any other operator, such as a Render TOP
  wired from the Geometry COMP it renders. `td_validate` refuses both and the build
  writes them; the Render TOP case stays so until the built file has been tried in
  TouchDesigner. `docs/KNOWN_ISSUES.md` loses the row "Four component wire rules only the
  build applies".
  Not in this change, and older than it: a design wrapped as `{"network_design": {...}}`
  was read whole by the build, while `td_validate` judged only its operator types. Found
  by this change's corpus comparison (three of the review's designs); ticket 151 (its
  entry follows ticket 87's) closes it.

  Measured on 3,872 designs (the test suite's, the two reviews', 255 hand-written), each
  through `td_validate` and both builders before and after: 388 moved. Before, 70
  designs passed `td_validate` and were refused by the builder for one of the six
  component wire rules; after, none, and no design is refused by `td_validate` for such
  a rule and built. `td_validate` now refuses those 70; 297 designs it refused already,
  and it says the wire rules it had left to the builder as well. 17 designs it had
  refused are valid, and all 17 were built before and are built now: 14 for the first
  wire into a conversion operator, 3 for `"from": "noise1/out1"` on a plain operator.
  Two hold the same sentences in another order. In 138 designs the
  builder's refusal changed, in its words or in what it left on disk: it names the
  component by its path, and in 52 of them it refuses before a file is written, where it
  had stopped part-way. No built file changed, and no design moved between built and
  refused. The operator count in the answer moved for 1,259 of the 4,416 builds that
  wrote a file (634 as a `.toe`, 625 as a `.tox`).
- **Five last differences between `td_validate` and `td_build_project`** (ticket 153;
  behaviour change for the second and the fifth).
  - *A wire to or from an operator that does not exist* has one sentence in both tools:
    `Connection 'a' -> 'zzz': the target 'zzz' names no operator at the top level, so
    TouchDesigner would drop the wire. Operators there: ['a', 'b'].` It names the wire,
    the missing operator and those there are, at any depth; the build adds the place in
    brackets. `core/wires.py` judges it for both. A build stopped for a missing *target*
    had written its files by then; it stops before that now. `td_validate` no longer
    refuses a wire that gives the design's root in front of a name (`project1/b`), which
    the build always took.
  - *An operator with no name* is refused by both, at any depth. The build wrote it as
    `op0`, a name no wire of the design can know; so it did for one that gives `"path"`
    and no `"name"`. A `containers` entry that leaves the name out is still `container`.
  - *No wire sentence holds an empty name* (`'comp1//op3'`): a node with none goes by its
    place, `'comp1/operators[0]/op3'`.
  - *A nested component is named by its path in every wire sentence*, also in the two
    that said its bare name (a component with no In ops, an input it does not have).
  - *`table_data` that holds no rows* is refused, in the design and as the argument: a
    list or JSON as text in place of the object of `{table name: rows}`, and a table whose
    rows are a number, `true` or an object. The rows were left out without a word.

  Measured on 6,464 designs (the test suite's, the reviews', the hand-written ones with
  106 new shapes for this), through `td_validate`, the type check and both builders before
  and after. Of the designs that existed, 91 no longer build: 90 hold an operator with no
  name, 1 a `table_data` that is a list. None is refused for a wire the build took before,
  and no built file differs. Two that `td_validate` refused, although the build takes
  them, are valid. Of 116 different designs that models sent in stored runs, none changes
  under the second or the fifth point.
  Not changed: the build still writes a wire from a source that is not there in three
  forms (`noise1/x`, `noise1_pixel`, and `glsl1_pixel` of a GLSL TOP that names its own
  shader DAT). `td_validate` refuses them at the top level only.
- **`td_validate` and the build give one answer to four more kinds of wire at a component**
  (ticket 170; finding 59 of the review of pull request 210). The review enumerated 1,595
  small designs; 75 were valid in `td_validate` and stopped the build. The shared rules
  (`MCP/engine/core/wires.py`) now say:
  - *A component's own Out op wired back into it* (`fx/out1` to `fx`): the component is
    wired into itself.
  - *One wire into an In op written twice*, in the list of connections or once there and
    once as the component's `inputs`: the In op is wired two times. Into a palette
    component the build writes such a wire once, and it stays valid.
  - *A target two components down with an input number* (`n` to `fx/sub/in1` with
    `"to_input": 0`): refused in the sentence it gets without the number.
  - *A name that does not exist, in a wire written inside a component.* Ticket 157 did
    this for a name of its own (`aa` to `b`), as a missing source or target with its
    place; now also for a target below an ordinary operator that is none of its inputs
    (`a` to `b/zzz`).

  **... and two the other way round** (ticket 171). A top-level operator whose `inputs`
  name a component's Out op (`["k/out1"]`) or a helper DAT the build docks to an operator
  (`["g_pixel"]` beside a GLSL TOP `g`) was refused by `td_validate`, "Connection source
  '/k/out1' does not exist", and built rightly. Both are valid now, and a helper DAT in
  the design's `connections` too. A helper is a source and no target, and only one the
  build really makes counts: `n_pixel` beside a Noise TOP `n` is refused as before. A
  source in `inputs` that names nothing is now called by its path under the root
  (`/project1/zzz`, before `/zzz`), as one in `connections` always was.

  Measured through `td_validate`'s handler and the builders. The review's 1,595 designs
  have one answer each: 51 were still valid and not built after ticket 157, none is now,
  and the 320 that build are valid as before. On 4,800 random designs with palette
  components and helper DATs, 252 moved from valid to refused, none of which was built,
  and 38 from refused to valid: 33 of them are built, the other five are wires into a
  palette component (next paragraph). The 1,850 answers of ticket 150's 925 designs are
  byte for byte the same.
  Not changed: a wire into a *palette* component follows rules of its own, and 186 of the
  4,800 are still valid and not built, all of them such wires. Most are an `inputs` entry,
  or a wire with an input number, into a palette component inside a component given as an
  operator: the build refuses it though nothing is wrong with it. The same design under
  `containers` builds. The rest name one wire twice, give the one input two sources, or
  name a place inside the palette component that is not there.
- **`td_validate` judges the wires of a palette component inside another component**
  (ticket 203). It read those of the design's own list only, so
  below the top level `n` to `pal/in9`, two wires into one In op, a wire into a component
  with no In ops, and a wire from an Out op it does not have were valid, and the build
  refused them. Both tools now say one sentence, with the wire's place, and the build says
  it before it writes a file. How such wires are bound to In and Out ops is one rule
  (`into_loaded` and `out_of_loaded` in `MCP/engine/core/wires.py`) for the build and for
  `td_validate`.
  *One wire written twice is one wire*, with or without the In op's name (`n` to `pal` and
  `n` to `pal/in1`, or `n` to `pal` twice where one input is left): the build stopped on
  it, or not, by the level it was written on, and now writes it once.
  *A number does not hide a wrong name.* `n` to `pal/zz/in1` with `"to_input": 0` was
  written into the first In op without a word; both tools refuse it now.
  Measured on 1,400 random designs with 214 of the 277 palette components, at the top
  level, one and two components down: 453 were valid and not built, none is now. 405 of
  them are refused by both tools, 48 are built (one wire written twice). Five that were
  built are refused: each has a number beside a wrong name.
- **The build refuses a wire from a node that is not in the file** (ticket 204). It took
  any operator's name with a helper's ending for a source, and any path below an ordinary
  operator: `n_pixel` beside a Noise TOP, `n/zzz`, and `g_pixel` where the GLSL TOP `g`
  names a shader DAT of its own. The answer was SUCCESS, and the wire's source was nowhere
  in the file. `td_validate` refused them at the top level and accepted them inside a
  component. Both tools now refuse them at every level, in one sentence with the wire's
  place, before a file is written. A helper DAT the build does dock is a source, now also
  one that carries the name its link gives (`"pixeldat": "shade"` beside a `pixel_shader`
  text), which both tools refused. So is what a COMP gets from its `externaltox` or `clone`
  parameter, which nobody can see in the design (`td_validate` refused that at the top
  level).
- **Which component is loaded from a file, and what the design gives it for nothing, is one
  rule for both tools** (tickets 264 and 267; `MCP/engine/core/loaded_component.py`).
  TouchDesigner reads an `external_tox` when the project is opened, and says nothing of what
  it then drops. Both tools called these designs fine:
  - *Values.* `"parameters": {"Amount": 0.5}` on such a component has no effect: the values
    saved in the `.tox` replace it. Both tools now say so, at every depth, as they do for a
    palette component, also for a value declared in `customPars`, and name the way to keep it,
    as it was read in TouchDesigner 2025.33550: `reloadbuiltin` off for a built-in one,
    `reloadcustom` off together with `customPars` for a custom one. Nothing is said of a
    switch of the link itself, nor of what the design keeps that way. Its own names are written as they are
    given: `Scale` became `scale`, a list named `Size` became `sizex` and `sizey`, and under
    `params` td_validate refused them ("does not exist for COMP:base").
  - *The part that is loaded.* With `subcompname` the In and Out ops are those of the
    component it names, where the build took the root's: right wires were refused, wrong ones
    written. A name the file does not hold is a warning, and an error with a wire. Given as an
    expression it is written as one.
  - *A wrapper file without `subcompname`* is refused with any wire. A wire out of a named Out
    op was written into nothing.
  - *A file that is missing or cannot be read* is a warning with the reason, the wires that
    were written without a check, and the folder a relative path begins in: the `.toe`'s, or
    for a `.tox` the one of the project that loads it. Still refused: a wire that cannot be
    written without the file.
  - `"enableexternaltox": false` counts (the build's own line `on` followed it), and both tools
    say that the component then stays empty.
  - `palette` and `external_tox` on one operator are refused by both tools: only the first was
    loaded. A wire from an Out op that a loaded component does not have into a component of the
    design is refused, as it was into an operator.
  - td_validate names the wires it could not check inside a component too, and the advice for a
    refused wire names an In op of the wire's own family, no longer the first by letter.
- **What the check of a loaded component still left out** (follow-up to ticket 264).
  - A component that names its file in its own parameter (`"parameters": {"externaltox": ...}`)
    loses the values beside it in the same way, and both tools now say it in the same words. Not
    while `enableexternaltox` is off: what the design gives the component then stays.
  - `"enableexternaltox": "no"` beside `external_tox` is neither on nor off, and the component
    is loaded. The build says so, as it did for the parameter; the same for `reloadcustom`,
    `reloadbuiltin` and the other switches of the link.
  - A component whose `external_tox` is the built file, with the link off, builds as before.
    The warning now adds that the file would load itself once the link is switched on.
- **A registered component whose file has changed since, or is gone, is said by both tools**
  (ticket 267; a warning). A build wires a registered component by the In and Out ops of its
  registration and never looked at the file. `register_component` now keeps the file's size,
  time and checksum in the entry; an older entry has none and is compared with nothing. A
  damaged entry under the name of a component TouchDesigner ships, or a registry file nobody
  can read, is a warning as well: the shipped component was loaded in its place without a word.
  A byte order mark at the start of that file is no damage any more.
- **`c/out1` stays `c/out1` when a parameter fills the component `c`** (ticket 236).
  `noise1/out1` is `noise1`, and the build shortened the name the same way for a COMP whose
  `externaltox` or `clone` parameter gives it its content. `c/out1` and `c/out2` were both
  written as `c`, which is no output; `td_validate` said valid, the build SUCCESS. Only
  `out1`, `out2` and so on were hit, the names Out operators have by default: `c/picOut` was
  right. Now each output is written as given, at every level, and into a conversion
  operator's parameter (`op('c/out1')`, also `op('../c/out1')`, which both tools refused).
  Both tools warn that the wires were not checked, in one sentence that names the parameter.
  A wire that is refused is not among them: `td_validate` first said of one into an empty
  component, or to a name that is not there, that "the build writes them as given" as well.
  The `file` parameter of an Engine COMP counts too. The `external_tox` field, whose file
  the build reads, is as it was.
  *Into an empty component* such a wire is refused, `c/out1` to `d` and to `d/in1`, as every
  wire of data into one is: the family of an output nobody can see kept both tools quiet.
  *Into another component that a parameter fills* it is written as given, and both tools say
  that nobody checked it: the rule of ticket 231, which this ticket had refused at first. No
  file with such a wire was read in TouchDesigner. That warning, and the one about a parent
  wire that may have been meant for data, name the parameter that fills each end now (they
  said `"externaltox", "clone"` of any), and a clone or an Engine COMP is told to list its In
  and Out ops inside it, no longer to name a `.tox` in a field it cannot use.
  *One name in two parents* of the `"parent"` form of a `.tox`: a Noise TOP `q/c` beside a
  filled component `p/c` stays an operator without outputs of its own, and the other way
  round. A component `q/c` that lists its Out op, beside a `p/c` that lists nothing, is judged
  by that Out op, whichever of the two the design lists first; `q/c` alone was refused when
  `p/c` came first. Two that both list operators are ticket 284's.
  *A Slider, Button, Field, Table, Animation or Time COMP* is filled by TouchDesigner when it
  makes one, and empty in a built file. Named as a source it was refused with "Add an Out op
  inside", which was then valid, SUCCESS, and carried nothing. The sentence says so and gives
  the palette's widget (`sliderVert`, `buttonToggle`, `fieldString`, each with `valueOut`), or
  for the other three what to list. *A wire into a clone or an Engine COMP* is refused with the
  way that works: list its In and Out ops inside it as well, as TouchDesigner's own files do.
  *A component that nothing fills has no outputs*: `c/out1` from an empty Base or Camera
  COMP was valid and written as `c`. Both tools refuse it now, as they refuse `c` alone,
  except as the parent wire of a 3D scene (ticket 231).
- **The wires of the `"parent"` form of a `.tox` get one answer** (ticket 204). An
  operator of the design's own list may name the component it goes into, `"parent": "p"`.
  The build wrote a wire from such an operator to one outside `p`, and one into `p`, and
  TouchDesigner drops both. `p/pal` for a palette component in `p` was written without its
  Out op, `p/a` to `p/b` was valid and stopped the build, and `p/x` with no `x` in `p` was
  written. Now two operators of one parent are joined whether the wire says `a` or `p/a`,
  and both tools refuse any other wire across the border of `p` in one sentence, before a
  file is written, unless it goes through an In or Out op placed in `p` (`n` to `p/in1`,
  `p/out1` to `k`). Since ticket 97 this holds for a `.toe` too, and the rules are those of
  the nested design.
- **A wire with an end above its own level is refused** (ticket 204). Inside a component,
  `{"from": "../n", "to": "t"}` was valid and built, and TouchDesigner drops such a wire:
  `t` opened with no input. `td_validate` and `td_build_project` refuse it in one sentence,
  in `connections` and in `inputs`, at every depth: use an In op, or a Select operator that
  names the source. A target above (`"to": "../t"`) is refused the same way; `td_validate`
  had passed it. `../a/n` inside `a` is `n` and is written so. The first wire of a
  conversion operator (SOP to CHOP) may still come from above, from the family it reads: it
  only sets the parameter that names the source.
- **A wire between two families is refused at every level** (ticket 216). A Noise TOP wired
  into a Math CHOP was refused by `td_validate` at the top level only, and the build wrote
  it everywhere without a word. Both tools now refuse it inside components too, between
  operators and at the In and Out ops of a component, in one sentence that names both ends
  and the wire's place. The first wire of a conversion operator from the family it converts
  stays valid. A material into a TOP or SOP is refused too, and so is a Geometry COMP wired
  into its Render TOP, which the `geometry` parameter names without a wire: TouchDesigner
  2025.33550 keeps none of them. For nine operators made for two families (CHOP to POP, POP
  to SOP, ...) the sentence names the parameter that takes the source.
- **The parent wire between two components is built** (ticket 231). A Null COMP wired into
  a Geometry COMP that holds its Box SOP is the parent of a 3D scene; both tools refused it
  and asked for an In op. They take it now at every level, where TouchDesigner 2025.33550
  keeps it: from an object (Null, Geometry, Camera, Light, ...) into an object, and from a
  panel (Container, Text, Button, ...) into a panel. A wire from a component with an Out op
  into one with an In op stays a wire of data. The wires TouchDesigner drops without an
  error are refused by both tools: an object into a panel, into a Base or a Constraint COMP,
  a second parent for anything but a Blend or Camera Blend COMP, a component into itself.
  Between two objects of which only one has the In or Out op, such a wire was refused and is
  the parent wire now, so no data goes through it: both tools warn when that op has no other
  wire. Two components that their `externaltox` or `clone` parameter fills are not judged:
  the wire is built as before, and both tools say that nobody checked it. In the `"parent"`
  form a wire written above the component both its ends sit in counts with that component's
  own wires: with one of those, it was a second wire into a Null TOP that nobody refused.
- **A conversion operator reads a component above it** (ticket 216). For `../shape` into a
  SOP to CHOP the build set `op('../shape')`, and the operator stayed empty. It sets
  `op('../shape/out1')` now, as for a component on the operator's own level.
- **The root in front of a name makes no second wire** (ticket 205). `project1/c/out1` in
  the list and `c/out1` in an operator's `inputs` were two sources to `td_validate`, which
  refused the palette component they go into; the build wrote one wire. `project1/pal/out9`
  is now refused like `pal/out9`.
- **`td_validate` reads a node's type and level the way the build does** (ticket 65).
  The layout planner decides where a node with no position goes and how much room the
  helper DATs docked under it need, and `td_validate` reads the same plan to name
  overlaps before a build. It read a node by its own rule, not the builder's, in three
  places:
  - *A GLSL type without a family* (`"glsl_top"`, `"glsltop"`, `"glslTop"`, `"glsl"`,
    `"glslmulti"`, alone or inside a container). The builder's alias table makes it a
    GLSL TOP with three helper DATs; the planner counted one. Two such operators wired in
    a row were built 320 apart with `g1_info` on top of `g2_compute`, and `td_validate`
    said nothing. They are now built 480 apart with no overlap. The same held for a
    family the builder takes from the container's name (a `timer` inside `audio_in` is a
    Timer CHOP with a docked callbacks DAT): the next node now starts 160 on, not 150.
    *Correction:* this is what the builder and the planner do. Through
    `td_build_project` such a type reaches them only inside a component operator, and
    there only as `glsl`, `glslmulti` or `timer`. At the top level both tools refuse a
    type with no family; `glsl_top`, `glsltop` and `glslTop` at any place, and every one
    of these types in a `containers` entry, were refused by the build tool's own type
    check before the builder ran, while `td_validate` called them valid. Since ticket 84
    the tool has no check of its own and builds them inside a component.
  - *With `KB/docked_dats.json` missing* the builder fell back to a built-in table (the
    GLSL TOP) and the planner to nothing. There is one loader and one fallback now.
  - *A `.tox` design that uses `"parent"`.* The `.tox` builder puts such an operator
    inside the parent it names; `td_validate` read it at the top level and reported an
    overlap between nodes on different levels. It now reads such a design the way the
    `.tox` builder groups it, unless the design says `"meta": {"mode": "toe"}`. (Since
    ticket 97 both builders read the form one way, and the mode in `meta` changes nothing.)

  The builder's operator-token rule (alias table, grounded KB tokens, family rules)
  moved, unchanged, to `MCP/engine/core/op_types.py`; the builder and the planner call
  that one function (`node_layout.builder_type`), and the planner looks helper DATs up
  by the exact token, as the builder does. The docked-DAT loader and its built-in table
  are `node_layout.load_docked_specs`, which the builder calls too. The tiles of
  `/project1`, `/perform` and a `.tox` root come from `node_layout` (same numbers), so
  no tile number is written in the builder sources. Engine modules loaded by file (the
  builder's fallback when another `core` package is on the path) now share one module
  per name, and `node_layout` no longer fails there on a relative import.

  Also fixed: a parameter value that starts and ends with a double quote but is more
  than one quoted token, such as the expression `"a" + "b"`, was written as it was. It
  ended at its second quote and the rest broke the `.parm` line, which drops the
  parameters after it. It is now wrapped and its quotes escaped, the form TouchDesigner
  saves (`"\"a\" + \"b\""`); one quoted token (`"tx ty tz"`) is written as before.

  What changes for a design: only the places of nodes that have no `"position"`, in a
  design with a family-less GLSL or container-named type, and the `td_validate` overlap
  advisory of a `"parent"`-form design. A design that gives every position builds the
  same bytes. Measured on 1,195 designs (every design the tests build or validate, the
  replay traces, one design per operator from Track A): 1,183 give the same validator
  answer and the same files as before; the 12 that differ are the cases above.
  Still open: a `.toe` build does not read `"parent"` (it writes the operator at the top
  level and says nothing), and an expression listed at design level that sets a docked
  DAT's parameter is not yet seen by the planner; both belong to ticket 59. (Ticket 59 did
  the second, ticket 97 the first.)
- **Every operator a build writes has its type judged; `"flags"` that is no object is
  refused; the alias table names no operator TouchDesigner lacks** (tickets 143 and 145;
  behaviour change). Since ticket 84 the build asks `td_validate`'s own judgement of a
  type, and that judgement left out nodes the builder still wrote. Both tools refuse
  these now, in one sentence that starts with the node's place in the design
  (`operators[0].operators[2] ('x')`), before a file is written:
  - *A nested operator with no `"type"`*, or with a family and no type. Both tools built
    it as a Null CHOP nobody asked for; at the top level it has always been refused.
  - *A family that is none, or an empty type,* on a nested operator or a `containers`
    entry: the file said `TOPS:noise`, or `TOP:`. An entry that leaves `"type"` out is a
    Container COMP, as before.
  - *A made-up type on a top-level operator that has no name* (written as `op1`), and any
    made-up type inside a component when `meta.root_comp` was `null`, a number or a list.
    Such a `root_comp` reads as `project1` now; `td_validate` ended in a Python error on
    it for a right design too.
  - *A `.tox` design whose `"parent"` is no component:* an In SOP some operator names as
    its parent was written as `COMP:inSOP`.
  - *`"flags"` as a list, a text or a number.* `td_validate` ended in a Python error, or
    passed it below the top level; the build ended in an internal error with part of its
    folder on disk. The form is `"flags": {"viewer": true}`. `"flags": null` means no
    flags to both tools.

  The first four are refusals `td_build_project` made before ticket 84, or never made.
  *The alias table* (`core/op_types.py`) loses 16 words for operators that do not exist
  (`blend_top`, `level_chop`, `particlesgpu`, ...): both tools refuse them as before, by
  name. `audioosc` is the Audio Oscillator CHOP (`CHOP:audioosci`) and builds. A test
  walks the table against the KB, and another reads every design the repository holds and
  fails when a node of one that builds carries a type the KB does not know.

  Measured on 6,303 designs (the test suite's, the reviews', the hand-written ones with
  115 new shapes for this), through `td_validate`, the type check and both builders before
  and after. Of the designs that existed, 11 no longer build: 3 for a nested operator with
  no type, 6 for a type on an operator with no name, 1 for a `containers` entry with an
  empty type, 1 for the parent. Of 116 different designs that models sent in stored runs,
  none. The built files differ only for the words the alias table lost or corrected.
- **A node without a name gets its sentence when it lists `inputs`, and a word of the alias
  table is known with its family beside it** (ticket 215; findings 76 and 77 of the review
  of range 15).
  - *No name.* `{"type": "level", "family": "TOP", "inputs": ["s"]}` ended `td_validate` in
    "AttributeError: 'NoneType' object has no attribute 'split'", and so did an empty name,
    `null` or a number, at any depth. Both tools now say `operators[1] has no "name"`, as
    they do without `inputs`. A list or an object as the name of a top-level operator
    ended the `.tox` build in "unhashable type", with `inputs` and without.
  - *A `containers` entry that leaves `"name"` out* is called `container`, as before, and
    can now list `inputs`: both tools ended in the same Python error. So is one that is a
    palette component, which `td_validate` refused at the top level and the build took.
  - *The family beside the word.* `"audioosc"` in a component was the Audio Oscillator
    CHOP, and with `"family": "CHOP"` it was refused by both tools: the type check judged
    the word as written. The same held for 110 of the 189 words of the alias table
    (`dattochop`, `glsl_top`, `createtable`, `hsvAdjust`, ...). `"CHOP:audioosc"` and
    `"audiooscCHOP"` work too; the builder had no token for them. The family has to be the
    word's own: `audioosc` as a TOP is refused, by the name the design wrote, and so is a
    word that is not in the table (`glslMulti`).

  Measured on 6,747 designs through `td_validate` and the type check, before and after:
  121 answers move, 118 of them of designs written for this. The other three are valid now:
  a design a model sent in a stored run (`dattochop`, "family": "CHOP"), its copy in the
  tests, and a hand-written `null_chop`. The 121 and 300 others were built as `.toe` and
  `.tox`: the 300 are the same in every part, and no older design has another built file.
- **Rows in `table_data` that are text or `null` are named for what they are** (ticket
  215; finding 79 of the review of pushed changes).
  - `"table_data": {"t": "a\tb"}` was refused because `'t'` "is a DAT:table and not a DAT".
    The sentence now says that `"table_data"` gives `'t'` text and no rows, and shows a
    list of rows, as it does for a number.
  - `"table_data": {"t": null}` built an empty table without a word. `null` is an empty
    cell and an empty row, so for the whole table it is an empty table, and both tools name
    it in `warnings`; so for an empty text, and for a name no DAT of the design has. An
    empty list is an empty table that is meant, with no warning.
  - `null` gives no rows, so rows given for that table in another place stand. `null` in
    the design beside rows in the tool's `table_data` argument, or the other way round, was
    refused as "gets its rows twice".

  Of 6,843 designs 11 get another warning or sentence, 9 of them written for this. None
  moves between valid and refused. The 96 designs with `table_data` and 200 others were
  built as `.toe` and `.tox`, and no built file changes.
- **`td_build_project` refuses an empty design with the operators beside it** (ticket 215,
  from ticket 164). `design={"operators": []}, operators=[...]` answered SUCCESS with
  0 operators and a warning: nothing that was sent was built. It is refused before a file
  is written or a background build starts, and the sentence says that the lists stand
  beside the design and belong in it. Beside a design that has operators or containers they
  are still a warning, and an empty design alone is still built. None of 280 recorded calls
  of the tool gives lists beside a design.
- **`td_validate`'s answer for a design that cannot be read stops at the answer budget and
  says so** (ticket 169; finding 60 of the review of pull requests 210 and 213). That
  answer had a stop of its own: 50 sentences, whatever their size, and no word about the
  rest. 80 wrong wires into a component with 24 In ops answered with 32,415 bytes, where a
  session reads 24,576 whole, and left 30 of the 80 out unsaid. It now goes through the
  stop every other answer has: the sentences that fit, and `not_listed` for the rest. An
  answer that fits lists every sentence, also past 50.
  A sentence about a component's connectors names the first eight In or Out ops and says
  how many more there are, in `td_validate` and in the build (`MCP/engine/core/wires.py`).
  No component of the shipped palette has more than six. The design above now answers with
  24,384 bytes, 62 sentences and "18 more". The 1,850 answers of ticket 150's 925 designs
  (130 of them for a design that cannot be read) are byte for byte the same.
- **`td_build_project` judges an operator type as `td_validate` does** (ticket 84).
  The build tool had a type check of its own in front of the builder. It walked a design
  by its own rule, so the two tools gave two answers for one design, in both directions:
  - *Refused by the tool, valid in `td_validate`.* A type with no family inside a
    component that the builder places on a real operator: `glsl_top`, `glsltop`,
    `glslTop` in a Base COMP, every such type in a `containers` entry, `timer` in a
    container named `audio_in`. The tool answered "Unknown operator types — not in
    registry".
  - *Built by the tool, refused by `td_validate`.* A type with no family that the builder
    places on an operator that does not exist: `timer` in a Base COMP became `TOP:timer`,
    the answer was SUCCESS and the file held a token no operator has. The same for a
    `containers` entry of a made-up type, a type with a capital letter the registry does
    not have (`"type": "Base", "family": "comp"`), and a top-level operator with no type.

  The tool's walk is gone. It asks what `td_validate` asks: the nodes of the one design
  reader (`core/design.py`), each with the type the design states or, when it states no
  family, the token the builder writes for it (`core/op_types.py`), judged by the
  semantic stage's own rule (`ValidationPipeline.type_findings`). A refusal is
  `td_validate`'s sentence, with the place it points at: "Operator type 'TOP:timer' does
  not exist (/project1/logic/t.type)." `unknown_types` names the types refused, and the
  hint says which word of the design became that token: "'timer' names no family, so the
  builder would write TOP:timer for it."

  The rule, decided with this change because both tools had to give one answer: a type
  with no family inside a component or a `containers` entry is accepted when the operator
  the builder writes for it exists, and refused when it does not. At the top level a type
  with no family stays refused. The tool description says so (the skill is not longer).
  The other choice, refusing every type with no family, would have turned designs
  `td_validate` calls valid today into refusals, 43 of them in the tests.

  One more answer moved in `td_validate`: a `"type"` or `"family"` that is not text
  (`true`, a list, a number) below the top level. `td_validate` called the design valid
  and left the node to the build; the tool's old walk refused it, and without that walk
  the builder stopped on it with an internal error. Both tools now give the sentence a
  top-level node gets, with the node's place: "'c/x': "type" must be a string, …".

  Measured on every operator word with no family (458 KB words and the 145 alias-table
  names, 603 in all) in three places, through both tools. Before: in a Base COMP the tool
  built 279 words `td_validate` refused, into a file with a token no operator has, and
  refused 108 it called valid; in a `containers` entry the tool refused 300 valid ones,
  in an entry named `audio_in` 316. Now every word gets one answer in both tools, and
  every refusal is `td_validate`'s sentence. No `td_validate` answer moved for these
  words, and no token where both built.
  Measured on 3,712 designs (the tests' 1,144, 3 replay traces, 208 hand-written, one per
  operator from Track A, 12 stored A/B builds, the review's 1,676): no built file
  differs. The tool's type answer moved for 143: 117 it refused pass the type check now
  (47 of them build; the builder stops on the other 70 for a fault of another kind), and
  26 it passed are refused (18 top-level operators with no family, 6 types that do not
  exist, 1 operator with a family and no type, 1 type that is not text). `td_validate`
  gives the new not-text sentence for 39
  designs, 8 of which it called valid. After the change the tool refuses a type exactly
  when `td_validate` has a type sentence in 3,711 designs; the one left is a design
  `td_validate` cannot read at all (`"flags"` as a list), before and after.
  Still two answers, not about a type: `td_validate` stops at the first fault of a
  design's form and says the type sentence once that is gone, while the tool says the
  type first; and `td_validate` refuses an operator with no `"name"`, which the build
  writes as `op0`.
- **A finding about a wire names the place where the design holds that wire** (ticket 157;
  finding 56 of the review of pull request 207). `td_validate` counted a wire's `location`
  in the validator's own list, which holds the wires written on operators
  (`"inputs": [...]`) before the design's `connections`. With two operators that name
  their input and one connection, a fault in that connection was called
  `connections[2].to`, an entry the design does not have. The place is now the caller's:
  `connections[N].from` or `.to`, N counted in the design's own list, and
  `operators[K].inputs[M]` for a wire written on an operator. The reference, component and
  family findings all use it. `td_build_project` writes the same place in brackets after
  its sentence about a wire: a source that names no operator, a wire that could not be
  written, and the In and Out ops of a palette or external component. Both tools read it
  from `MCP/engine/core/wires.py`.
  Inside a component the place is a path, as for an operator's type:
  `/project1/c.connections[0].to`, `/project1/c/b.inputs[0]`. There `td_validate` had no
  finding at all: **it called a wire to an operator that does not exist valid, and only the
  build refused it. It now reports that wire**, in the sentence it has at the top level.
  Measured with KB 0.2.2: on the 925 designs of ticket 150, plain and verbose, all 1,850
  answers are byte for byte the same (no design there has a wire fault and a wire on an
  operator). On 50 of them with every second connection written as an input and one
  connection to nowhere added, all 100 answers are equal once `location` is taken out, and
  112 wire locations changed. On 170 random designs, flat and up to two components deep,
  both tools name the place of each of the 97 broken wires, and none of the 52 sound
  designs with wires inside a component is refused.
- **`td_validate` stops a very long list of findings at the answer budget, and its command
  line says where too** (ticket 150; the offline server's answer and the command line; the
  validator is unchanged). The tool listed every finding: 400 operators of a type that does
  not exist answered with 61,886 bytes, where a session reads 24,576 whole and the client
  cuts the rest in the middle. A longer answer now lists the findings that fit the budget,
  every error before any warning and each list from its start, and a new field
  `not_listed` says how many more errors and warnings there are, and that fixing the listed
  ones and validating again shows the rest. `valid`, `total_errors`, `total_warnings` and
  the stage results of `"verbose": true` stay whole and true, so a cut list never makes a
  design look valid. That part is never cut: it is 352 bytes for 400 errors and 780 with
  the seven stage results, which do not grow with the design. How many findings fit is
  measured against `ANSWER_MAX_BYTES`; no count is typed in. **An answer that fit before
  is byte for byte the same**, and an answer with no finding is never changed. Measured with KB
  0.2.2 on 925 designs, plain and verbose (the 919 of ticket 144 and six long ones): the
  1,837 answers under the budget are unchanged, and the 13 over it now take 24,339 to
  24,526 bytes, each list the start of the former one. The tool's description is
  unchanged: the answer says so when it happens. A design that cannot be read kept a
  stop of its own here, at 50 sentences; ticket 169 took it out (its own entry says how).
  The command line (`Tools/offline Builder tools/td_validate.py --json`) shaped a finding
  itself and gave no `location`. The tool and the command line now use one function,
  `validate_finding` in `MCP/engine/api/validate.py`. The command line lists every finding:
  it writes to a terminal or a file.
- **`td_validate` always gives a reason for an invalid design** (ticket 206, finding 70 of the
  review of 23 December 2026; the tool's answer only). The stop above left out an error longer
  than the answer budget, and every error after it with it. A Table DAT with 900 rows under
  `params` answered `valid: false`, `total_errors: 1` and an empty list, with the advice to fix
  the listed ones; two short faults beside it were not named either.
  - In an answer over the budget, a message longer than a sixteenth of it (1,536 bytes) is
    shortened: its start, how many characters it had, and its end. The end stays because the
    reason stands there: this message is the 900 rows and then "is not valid under any of
    the given schemas".
  - The same for the place of a finding (`location`), which holds the design's own names: a
    shader written as the key of a parameter still answered `total_errors: 1` and an empty
    list (ticket 243).
  - A finding that does not fit no longer stops the ones after it. An error that is not listed
    still keeps the warnings out.
  - When every finding is listed once the long ones are shortened, there is no `not_listed`.
  - An answer that fits the budget is byte for byte what it was, long messages included. The
    command line shortens nothing.
- **`td_validate.py --json` answers with JSON when a design is refused before its checks**
  (ticket 181; the command line only). For an operator without a type, a value no build
  reads or a wrapper no build reads it printed one sentence on the error channel and
  nothing on the output, so a script that reads the output got nothing. It now prints what
  the `td_validate` tool answers, `valid` false and one error per sentence, and ends with 1
  like any other design with errors. 2 stays for a command that could not check: a file
  that is missing or not JSON, no knowledge base. Without `--json` the sentence and its
  code 2 are as they were.
  - The launchers of `td_validate.py` and `td_convert.py` in `Tools/offline Builder tools`
    handed no exit code on and ended with 0 whatever happened, with and without `--json`.
    They end with the command's code.
  - A design whose `meta` is no object is checked, as the tool checks it. The command line
    stopped on it with "Validation failed".
  - The answer has one function for the tool and the command line
    (`api/validate.py::refused_answer`); the tool's answers do not change.
- **`td_validate` lists its messages in one order** (ticket 162; the tool and its command
  line). The JSON schema library checks an operator's parameter names as a set, so a design
  with two parameter values it cannot take, such as `{"x": 1}` twice on one operator, got
  the same messages in another order from one start of the server to the next. A comparison
  of two answers then showed a difference that was none, and chance decided which findings
  stayed when a long answer is cut at the budget. The schema stage
  (`MCP/engine/validation/schema_validator.py`) now sorts them: by the place, in the order
  the design gives its parts, then by the rule that is broken, then by the text. Measured
  with KB 0.2.2 under two hash seeds: the 1,850 answers of ticket 150's 925 designs are
  byte for byte the same as before. On 849 flat designs with several such values per
  operator, 1,666 of 1,698 answers changed with the seed before and none does now; no
  verdict and no total moved, and every answer that is not cut lists the same findings.
- **A guide page no longer hides the operator a name stands for, and a bad stub file no
  longer breaks the lookup** (ticket 85; review of pull request 146, findings 24 and 25).
  `get_operator_info` answered a name the KB knows only from example networks with the
  page of that name alone: `chromakey`, `opticalflow`, `pointgenerator` and
  `pointtransform` gave a palette component page and no word of Chroma Key TOP, Optical
  Flow TOP, Point Generator POP or Point Transform TOP. A name that is a documented
  operator's name or TouchDesigner type written without its spaces now answers with that
  operator, whose `guide_page` names the page (eight names on KB 0.2.2, with `artnet`,
  `cubemap`, `nvidiaflow` and `Socket.IO`, which now gives SocketIO DAT; this said seven
  until the review of 23 December counted `Socket.IO`); a name of several operators
  (`leapmotion`, `oculusrift`) answers with the page and an `operators` list holding the
  call of each. A build token does not count: `comp` is still the COMP page, not Composite TOP (`TOP:comp`). The 38
  names still answered by a page alone are listed in `tests/unit/test_guide_pages_kb.py`,
  so a KB rebuild that moves one fails there; KB build two moves none. A
  `KB/guide_stubs.json` that is valid JSON of another shape (a list, a text, a number,
  `{"pages": 7}`) broke every `get_operator_info` and `hybrid_search` call, and an entry
  that is not an object broke its page. Such a file now counts as missing: operators
  answer, every page answers with its first words and one line on stderr names the file;
  a bad entry counts as no stub for its page alone. The KB build stops on such a file, as
  on a missing one. Four stubs shared a run of eight words with the page text the KB build
  now reads (pull request 143) and are reworded: `Palette:convolve`, `Palette:mesh` (which
  no longer says its shapes are not listed), `Render Flag` and `SRT`.
- **A registered component's on/off switches keep their saved values** (ticket 75).
  `register_component` read a switch as a number from 0 to 1, so a saved `on` or `off` was
  dropped with a warning, and a switch without a saved value came back as `0` or `1`. A
  switch now has its own type (`"type_class": "toggle"`) and its default is `on` or `off`,
  the words TouchDesigner saves; one set by an expression keeps the expression. In the
  palettes of 2025.33070 and 2025.33550 the lost values go from 225 to 0, and no other
  kind of parameter reads differently. A component you registered earlier keeps its old
  record until you register it again. The shipped KB does not change: the palette harvest
  does not use this parser.
- **A registered component's buttons, headers and text fields are no longer numbers**
  (ticket 81). `register_component` knew a button, a text field or a reference to an
  operator or a file by a few exact codes; with an enable expression, a help text or
  another save format it read a number from 0 to 1 and dropped the saved text with a
  warning. It now goes by the part of the code that holds the type, with the same table
  the builder writes from. Buttons read as `pulse` or `momentary` and headings as
  `header`, without a default unless a saved expression or binding sets them: such a
  button keeps the expression as its default (17 of the 938 buttons of the installed
  palette, counted by the code review of 23 December 2026). Text and references read as
  `string`. Text that looks like
  a number stays text (`2025.31310` came back as `2025.3131`). In the palette of
  2025.33550, 453 buttons and headers and 560 text fields were read as numbers and 216
  saved values were dropped (2025.33070: 453, 561 and 217); all are 0 now, and no number,
  switch or menu reads differently. Register a component again to refresh its record. The
  shipped KB does not change.
- **A bound parameter of a registered component reports its expression once** (ticket 90).
  TouchDesigner can save up to three texts after a parameter's value: its expression, its
  binding, and a custom parameter's default binding. `register_component` joined them, so
  a bound parameter came back as `op('./a').par.X op('./a').par.X`, which is not valid
  Python. The mode number of the saved line says which texts are there and which mode is
  in use, and the record now holds one: the binding of a bound parameter, else its
  expression (since ticket 124 a parameter at its constant reports the constant). A line
  the mode number does not account for is still reported whole. In the palettes of
  2025.33070 and 2025.33550 this changes 35 parameters of 4 components (34 were doubled,
  one tripled) and nothing else. The default is still marked as an
  expression; the record has no field that says "binding", and none was added. Register a
  component again to refresh its record. The shipped KB does not change.
- **A nightly replay compare that compared too little is red** (ticket 67). It exited 0
  on `compared 0, skipped 21`. `--compare` now exits 4 when fewer scenarios were
  compared than `--min-compared` (default 1), and the nightly passes 5, the number a
  runner without TouchDesigner compares: s09, s14, s19, s20 and s21. s18 was counted
  as compared although the baseline has no pass rate for it, so it could never fail
  the run. It is now listed as not compared, and `docs/CI.md` and
  `docs/WHAT_IS_TESTED.md` say five. A test sweeps the committed scenarios the way the
  nightly does and fails if the count moves away from the workflow's number. The
  nightly stays red (exit 3, the 24-tool identity) until the baseline is re-stamped
  (ticket 32).
- **Model-lane trials load no user settings in any arm** (ticket 67). Only the skill
  arm passed `--setting-sources project`, so the guided and bare arms loaded the
  maintainer's `settings.json`. Checked free (CLI 2.1.354, local stand-in API, no
  model): with the old guided command, hooks in a stand-in user config ran on all five
  events and their output reached the model, and the user's enabled plugin and a
  claude.ai-synced plugin loaded. Every arm now passes the flag, and every arm refuses
  to start when a `CLAUDE.md` or project settings file sits above the trial (before,
  only the skill arm did). `preflight.py` now reports the plugins and hooks a trial
  loads, and runs a second time with hooks on every event in a stand-in user config
  folder. Claude Code's own `@builtin` plugins still load: they come with the CLI.
  The next model-lane capture is the first with no user settings in the guided arm.
- **The agent-eval harness's tests run on every pull request** (ticket 67). They need
  no KB, but ran only in the nightly KB job, so a pull request that removed a
  trial-isolation guard passed CI. The hermetic lane now runs `eval/agent_eval/tests`
  with a pass floor.
- **Ticket 67's review follow-ups** (code review 2026-12-23, range 2):
  - A scenario recorded below 5/5 that is not a gate scenario no longer counts as
    compared: a FAIL there cannot turn the run red. Before, five such scenarios all
    failing exited 0 with "compared 5". A gate scenario still counts at any pass rate,
    and its FAIL is now red in the compare as well as in the sweep. Tonight's five
    are at 5/5 and are gates, so the nightly's number stays five. If ticket 32's
    re-capture records s18 at 4/5, it stays out.
  - New hard identity field `setting_sources`. A model-lane compare against the
    committed baseline, captured with the maintainer's user settings loaded, is now
    refused instead of passing unremarked. No baseline was re-stamped.
  - The pull-request step's floor is read from pytest's summary line, not from the
    first "N passed" in the log. It is now `EVAL_TESTS_FLOOR`, 245, and
    `tests/unit/test_ci_eval_steps.py` fails unless it equals the harness tests
    collected without the new `requires_toecollapse` marker. That file runs in the
    plain hermetic step, so removing the eval step no longer passes its own pull
    request. It also runs both agent-eval steps' shell text with each outcome.
  - `docs/CI.md` and `docs/WHAT_IS_TESTED.md` name the step and its floor, and the
    Lane R exit list names 4. The floors table's last row, cut off by a blank line,
    is back in the table.
- **Agent eval: a trial gets only the environment it needs, and its server two minutes to
  start** (ticket 80; code review 2026-12-23, finding 20). The runner dropped the desktop
  app's variables by name, and about fifteen others still arrived, as did any key another
  program keeps in the environment. It now keeps a fixed list (`TRIAL_ENV_KEPT`) and drops
  the rest; `preflight.py` prints what it leaves out. A free check found that the fifteen
  had not changed what a model was sent.
  - *No key by its family name* (ticket 98, finding 37 of the same review). The first list
    kept every name beginning with `TD_`, `HF_`, `EMBEDDING_`, `RS_`, `UNIFIED_`, `XDG_`,
    `TORCH_` and ten more, so `HF_TOKEN` and `TD_API_TOKEN` reached every trial. The list
    now holds exact names. The bridge's address and token go only to a scenario with
    `"surface": "live"` (`TRIAL_ENV_KEPT_LIVE`). What can still hold a secret is the CLI's
    own login and a proxy address with a password in it. A test compares the list with the
    settings our servers read. `EVAL_TESTS_FLOOR` goes from 249 to 252.
  - One trial of the second A/B round ran without a single tool: Claude Code gives a tool
    server 30 seconds to start. A trial now sets `MCP_TIMEOUT` to 120 seconds.
  - A trial whose server is missing is an ERROR also when the model calls one of our tools
    by name. Claude Code's own "No such tool available" counted as proof of a server, and
    the trial was booked as the model's FAIL.
  - `reports/ticket31-ab-round-2.md` is the round's report; `reports/ticket80-eval-follow-ups.md`
    holds the s02 brightness decision and two scenario drafts (a compiled shader, a live
    build). `EVAL_TESTS_FLOOR` goes from 245 to 249.
- **The skill installer stays inside the skill folders it manages** (ticket 69,
  `scripts/install_skills.py`). A damaged manifest could steer a delete out of them:
  a file entry `"../x"` deleted a file beside the skill folder, and an absolute entry
  deleted that file and then looped for ever. Every skill name and file entry is now
  checked when the manifest is read, and a bad one stops the run with nothing changed
  (`Stopped: the manifest … lists a file outside the folder of skill alpha-skill: '../x'`).
  A link or junction anywhere inside a skill folder, not only the folder itself, now
  leaves that skill alone (`sub inside the folder is a link or junction; left alone`),
  and a linked backups folder stops the run; before, `install` wrote through a junction
  and `uninstall` deleted through it. The tests make real junctions on Windows, inside
  pytest's temporary folder only.
- **The skill installer handles a skill that grew from one file into a folder** (ticket 115,
  `scripts/install_skills.py`; the how-to skill becomes a short `SKILL.md` with domain files
  beside it). Four cases of a user who has the old one-file skill:
  - `SKILL.md` is written last and files the repo dropped are removed after it. Before, it
    was written first (it sorts first), so an install that failed part-way left a new core
    whose map named files not written yet. A failed write now says where it stopped and that
    the copy still has its old `SKILL.md` (`writing failed at domain/python.md (locked).
    SKILL.md is written last, so the copy still has its old SKILL.md; ...`).
  - `check` compares a folder it did not install file by file, not by `SKILL.md` alone: it
    names the repo's files the copy lacks, the files it has that the repo does not, and the
    other files that differ.
  - `install --adopt` removes the folder's files that the repo does not have, after they are
    in the zip, and names them (`removed (not in the repo, kept in the zip): reference.md`).
    Before, a file the repo had dropped stayed in the adopted folder.
  - `check` reports a link in an installed `SKILL.md` to a file of its folder that is not
    there (`SKILL.md links 2 file(s) the folder does not have: ...`), in a copy it installed
    and in one it did not, and exits 1. This is the `SKILL.md` copied alone over the old one.
  The tests grow their own skill folders in pytest's temporary folders; none reads or
  writes a real skills folder.
- **The setup pages describe the how-to skill as a folder** (ticket 117; docs only). Since
  tickets 112 and 113 the skill is `SKILL.md`, a core whose table "Which file to read" names the
  file beside it each task needs, and the pages still linked `SKILL.md` alone as the skill. They
  now link the folders `Agents/td-builder-howto/` and `Agents/td-network-analysis/` and name the
  core and its table, not a fixed list of files, so a new file needs no page edit.
  - The pages for Claude Desktop, Cursor and ChatGPT Desktop say what a client without skills
    needs: the whole folder, or `SKILL.md` and the files its table names for the work at hand.
    Given `SKILL.md` alone, the model has the core and a table pointing at files it cannot
    read; the servers' always-on rules still arrive.
  - The Claude Code page adds, by the installer's commands: start a new session after an
    update (a loaded skill stays in a running session as it was); a hand copy of the old
    one-file skill has only `SKILL.md`, `check` lists what it lacks, and `--adopt` takes it
    over; a personal copy wins over a project copy of the same name, so an old personal copy
    hides a newer project one.
  - `Agents/README.md` no longer lists the skill's files by name.
- **A built file that lacks a part is an error, not a SUCCESS** (ticket 209, first half).
  TouchDesigner's `toecollapse` stops at the first file of a project it cannot open, packs
  what it has so far and reports no failure; the build took the result for a good one.
  A `.tox` of a project named `My Show` or `Bühne` held nothing at all, and a container
  named `Audio Analysis` took everything listed after it along, in both modes. It stops at
  a space or a letter outside ASCII in a name, a file that has gone and a path over 259
  characters; two names in one component that differ only in upper and lower case are one
  file on Windows, so one of the two was lost as well. Every packed file is now read back
  with TouchDesigner's `toeexpand`, in a temporary folder, and compared with the project's
  `.toc`. If a part is missing the build answers ERROR, names the first missing file and
  says what to do; the incomplete file is removed and the one of the build before is put
  back. Where the file cannot be read back (no `toeexpand`, or a path only just inside the
  limit) the answer warns that it was packed but not checked. The check costs one more
  program start: 0.6 to 0.9 s for a small project and about 5 s for 600 operators, measured
  on a computer under full load.
  **Files built before this change:** a `.tox` of about 110 bytes is empty. A file that lost
  only a part does not show it by its size: build again any project with a space, an umlaut
  or another letter outside ASCII in the name of a container or an operator, and any `.tox`
  with one in its own name.
- **Three answers that left something out** (ticket 228, the offline half).
  - `expand_toe_file` says when only a part of a file was read. TouchDesigner's
    `toeexpand` stops at the first file it cannot write, for example one with a path over
    259 characters; its list ends there too, and the answer looked like the whole project.
    It now carries `incomplete`: where the program stopped, why if that can be known, and
    how to read the rest. A folder that was expanded earlier is held against the `.toc`
    beside it.
  - The answer of `td_build_project` for a `.toe` has a line `live_bridge`: a new project
    holds no bridge, so the live tools cannot reach it until `mcp_webserver_base.tox` is
    dragged in. Not for a `.tox`, nor for a design that loads that component itself.
  - A question to a knowledge base that is still loading waits for it, up to 25 seconds,
    where it was refused at once. Other calls are answered meanwhile. After that the
    refusal is the old one, and says how long the call waited (`waited_seconds`).
- **`expand_toe_file` says what its answer leaves out** (ticket 252). Eight faults, each of
  which gave an answer that looked whole:
  - A long script over several parts of `mode='full'` lost most of itself: of the pieces that
    shared a part only the last one arrived. A part now holds one piece of a file, and
    `_chunk` counts the pieces without a gap.
  - The wires into a component were in no list. TouchDesigner keeps them in the component's
    `.network` file; they are in `connections` and in the counts now, each with `in_op`, the
    In operator it arrives at. In a design made from a file that was read, such a wire
    goes to `box/in1`.
  - A file with a long name was read in part. The tool, and the build that reads an external
    `.tox`, unpack it under a short one. Wiring an external `.tox` of which still only a
    part could be read is refused with that reason; it passed for a component that lacks
    the In and Out operators of the missing part.
  - The files of a table or a text keep their bytes. A byte 13 became a 10 and the
    lengths beside it were wrong: 13 rows were written back as 10. `td_fixture_pipeline.py`
    compared the damaged text with itself; it compares the bytes of both folders now, and
    stops at a file read in part.
  - Two operators whose names differ only in capitals (`Out1`, `out1`) are both there, each
    with its own values. `incomplete` no longer names such a file as missing, as it did since
    ticket 228.
  - A value of two lines is one value. It was cut at the line end, and its second line became
    a parameter that does not exist.
  - A frame rate may have a fraction (59.94); the file was refused.
  - An operator says how many custom parameters it has (`custom_param_count`), opened with
    `component=` it lists their names, types and pages, and a custom parameter among `params`
    has `"custom": true`.
  - What the reader cannot take in, an operator of an unknown family or a line without a
    value, is named in `incomplete` with its file. A `.toc` that belongs to another project
    is refused, no longer taken. `incomplete` gives the reason also where a folder's path is
    too long, not only a file's. A damaged line is named by its first 60 characters, a missing
    file by 300, so the answer keeps its size limit (one line gave 41,273 bytes of 24,576).
    The tool's own text explains `incomplete` and `in_op`, for clients without the skill.
  - Proof on two of TouchDesigner's own components (1,219 and 95 operators): every operator of
    their lists is there, every file has its bytes, and 12,404 values read as before.
- **A text comes out of a built file as the design gave it** (ticket 260). Read in
  TouchDesigner 2025.33550 from built files: a folder path that ends in a backslash ran on
  into the texts of the next operators, a title in quotation marks lost them,
  `10 °C, Größe` came out garbled, and of the expression `"clip"+str(7)` only `clip` was
  left, without the parameter behind it.
  - The build writes a text the way TouchDesigner saves it. A component it saved with such
    texts is in the tests, line by line: a backslash before every double quote and every
    backslash, quotes around a field that is empty or holds white space, and the mark U+FEFF
    before a field with a letter outside ASCII. A field that begins with a double quote
    stands in quotes too. The definitions of custom parameters are written the same way; a
    text in them may hold a backslash now, and a value under `parameters` a line break.
  - Half a letter (a lone surrogate, `"\ud83d"`: a text cut inside an emoji) is refused by
    `td_validate` and by the build, in one sentence that names the places. No file can hold
    one; the design was valid, and the build ended in Python's `'utf-8' codec can't encode
    character` with part of its files written. The rule is in `engine/core/half_letters.py`.
  - The form stands in one module, `engine/core/parm_text.py`, which writes a field and reads
    it. Both builders use it, and so does everything that reads such a file.
  - The answers of `expand_toe_file` and the examples of the knowledge base show the text
    itself, `Play Sound` where they showed `"Play Sound"`; `register_component` shows a
    backslash once. 567 values of the example graph stood there as in a file; the server
    makes texts of them when it loads the graph, and the next KB build writes them so.
  - A value in quotation marks keeps them. The build took `"\"Play Sound\""` for a text
    that was in the file's form already, because a design may have copied it from such an
    answer. `td_validate` and `td_build_project` name these values once, each with the text to
    give instead. It is a warning; a title may well stand in quotation marks.
  - Proof: TouchDesigner 2025.33550 loaded a component of this builder and showed all 131
    texts compared as the design gave them; saved again, they are the same. 90,739 fields of
    3,541 parameter files TouchDesigner saved are read and written again byte for byte.
    Fourteen of its components, taken apart by `expand_toe_file` and built again, keep the
    text of each of their 3,914 parameters. Of 9,330 designs built with and without the
    change, 15 write other lines (46), each one the same text in TouchDesigner's form. The
    build gate compares Convert DAT and Merge DAT with TouchDesigner's own save
    (`delimiters`, a backslash and a `t`); both failed, both pass, and the gate no longer
    lists them as known failures.
- **Names TouchDesigner does not take** (ticket 209, second half). A project may have any
  name a file can have: `My Show.tox` and `Bühne.tox` keep it, and the component inside gets
  a name TouchDesigner takes, with an underscore for every other character (`My_Show`,
  `B_hne`). A line under `adjusted` says so. A `.toe` holds `/project1` and needed no change.
  A name inside the design is refused by `td_validate` and by both builds, for operators,
  containers and palette components at every depth, in one sentence that gives the place and
  a name that works: `Operator name 'Audio Analysis' cannot contain spaces (containers[0]).
  ... Name it 'Audio_Analysis'`. Before, `td_validate` looked at the top level only and only
  for spaces, and a build looked at no name. The rule is TouchDesigner's own, letters A to Z,
  digits and underscores, and stands in `engine/core/op_names.py`. So `noise-1` and `noise.1`
  are refused as well: they pack, but TouchDesigner makes no operator of that name. The
  warning for a name that starts with a digit is gone, because TouchDesigner takes `1noise`.
- **A rebuild into a OneDrive folder works** (ticket 71). Every build leaves its
  working folder `<name>.toe.dir` / `<name>.tox.dir` and its `.toc` beside the output
  (the agent-eval scorer and the builder tests read them; that stays as it was), and the
  next build with the same name removes them. OneDrive marks the folders it syncs
  read-only, and Windows refused to remove them: the second build stopped with a bare
  `[WinError 5] Access is denied` on `clock.toe.dir\perform`. The read-only mark is now
  cleared on what is removed, and a file another program holds is tried again for up
  to 3 s. Still refused after that, the build stops before it replaces anything with a
  message that names the folder and the file inside it, says a sync tool such as
  OneDrive may be holding it, and suggests an output folder outside the synced one;
  the previous `.toe` / `.tox` and its `.toc` are as they were. (Both are removed at the
  end of a build, when the new ones are ready: ticket 271.)
- **TouchDesigner's tools open no terminal window** (ticket 178). `toecollapse` and
  `toeexpand` are console programs. When the server runs without a console, for example under
  `pythonw.exe`, Windows opened a terminal for each of them: 5 to 12 s on a computer in full
  use for a program that takes 0.65 s, twice for each build and once for `expand_toe_file`
  and for reading a component of your own. Now it opens none. A server started by the desktop
  app has a hidden console, which its tools share; nothing changes there.
- **A build opens its new files side by side** (ticket 178; no built file changes). On
  Windows the first program to open a new file waits until the virus scanner has looked at
  it. The build's own check read the files back one after another, then TouchDesigner's
  toecollapse did the same, and each waited 20 ms and more for every file on a computer in
  full use. Now the build opens all of them once, eight at a time, before anybody reads them.
  - 31 operators (74 files): the check takes 0.2 s instead of 1.4 s, the packing 0.9 s
    instead of 2.1 s. 80 operators (171 files): the packing 0.8 s instead of 4.4 s, the
    opening included.
  - Where the first three files open at once, as on Linux or in a folder no scanner looks
    at, the rest is left alone: the threads would cost more than they win.
- **A build asks the disk half as often** (ticket 178; no built file changes). Before each
  file it wrote, a build asked for the file's folder, which a component makes with itself:
  52 of the 111 disk calls of a seven-operator project. The folder is now made only when a
  file finds none (58 calls; 44 instead of 80 for the same design as a component).
- **The setup and test pages say what is true on `main`** (ticket 63). The Claude Code setup
  page installs the skills with `scripts/install_skills.py`, as `Agents/README.md` does, and
  both say what to do about folders copied by hand (`install --adopt td-builder-howto --adopt
  td-network-analysis`; the old setup page said to copy them, and the installer leaves such
  folders alone); removal uses `uninstall`. Neither page describes a link to
  `docs/NON_NEGOTIABLES.md` any more: the skill names it as plain text. `docs/WHAT_IS_TESTED.md`
  is brought to 2026-12-23: the published KB follows TouchDesigner 2025.33070 and the census
  2025.33550; the live checks on 2025.33550 of pull requests 113 to 131; the one fresh-install
  run (2026-12-21, passed; never run by hand); and the nightly replay, which has compared nothing
  since 2026-12-20. `docs/CI.md`'s nightly row names all its gates (the chroma guard, the
  clean-tree check and the agent-eval scorer tests were missing). `docs/KNOWN_ISSUES.md` no
  longer says 9 of 19 expertise files are listed by no expert (there are 11 now, all used).
  `quarantine/README.md` counts four removed tests, not three, and `tests/README.md` gives the
  acceptance run's 54 checks (it said about 34). A new docs-lint rule, `live-coverage-named`,
  fails when a live acceptance probe or a live eval scenario is not named on the tested page;
  `docs/CI.md` and `tests/README.md` tell pull-request authors to update that page.
- **The tested page catches up with the runs of 20 to 23 December** (ticket 129).
  `docs/WHAT_IS_TESTED.md` had stopped at webserver component 1.15.0 and one built `.tox`
  opened in 2025.33550. It now lists, by date and each with its record: MCP API 1.16.0 as a
  second copy (pull request 165); the three `.toe` files of ticket 72 opened in 2025.33550;
  the GLSL POP facts of pull request 166; the starting values of ticket 92 and the menu
  measurement of ticket 93 on 590 operators; the read of ticket 124; and the 48 trials of the
  second skills A/B round (`reports/ticket31-ab-round-2.md`) with the compile test of its
  stored builds (pull request 159). The rows for the maintainer's machine, 2025.32820 and
  existing files read offline say what was never run there, and the page points to the lane
  floors in `docs/CI.md`. The docs lint's `live-coverage-named` rule now also fails when the
  page does not name the webserver version of the branch (`MCP_API_VERSION` in
  `MCP/td-webserver/modules/utils/version.py`), and the tool-count rule reads the page too.
  `docs/KNOWN_ISSUES.md` gets no row for a component written without a family (ticket 74):
  since pull request 173, `td_build_project` refuses it in `td_validate`'s own sentence.
- **The tested page has the live runs after `b9531091`** (ticket 140). `docs/WHAT_IS_TESTED.md`
  adds ticket 101's live proof, recorded in a comment on pull request 192: ten built `.tox`
  files loaded in 2025.33550, 87 operators and 4,847 parameters compared with the same
  operators made by script, all 124 written starting values equal; 48 network, device, audio
  and SDK operators were not loaded. And ticket 100's measurements (pull request 198): in
  2025.33070 a `.toe` that names 2025.33550 opens only after the "File load version conflict"
  dialog and a script's `loadTox()` of such a `.tox` stops on it, while a built file, which
  names 2025.31760, opened with no dialog there and in 2025.33550; and the 12 parameters on 8
  operators that start elsewhere under the older number. The page says that no built `.toe`
  naming 2025.31760 with the seven written has been opened in 2025.33550 yet (ticket 142). No
  other pull request merged since `b9531091` recorded a live run.
- **Every live tool call answers about 0.4 s sooner.** Each call builds a new HTTP
  client, and httpx loaded the whole certificate bundle for each one: about 450 ms on
  Windows, although TouchDesigner is reached over plain HTTP. The clients now share one
  TLS context, built once per process (certificates are still checked for an `https`
  URL). A parameter edit measured 450 ms before and 17 ms after.
- **A script that outlives the wait is collected, not run again** (webserver
  component MCP API 1.14.0; swap the component as for 1.6.0 below).
  `execute_python_script` waits 120 s, and a host may give up sooner. TouchDesigner
  finishes the script either way, and its result used to be lost: a heavy read had
  to be run a second time. The webserver now keeps the result and printed output of
  the last 8 scripts, each under an id the client sends. The timeout message names
  that id, and `get_mutation_status(script_id=…)` (the id, or `"last"`) returns the
  kept result; without `script_id` the answer names the last script and the kept
  ids. A field over 32,000 characters keeps its start and end and says so. With an
  older component the tool answers as before and says that it keeps no results.
- **Three checks for the next KB build** (ticket 66; no KB was built for this change).
  The build refuses to run unless it runs from the main tree itself, on branch `main`:
  from a worktree, another branch or a detached HEAD it read the expertise text of that
  checkout and the census and corpus of the main tree, and mixed the two. A menu
  TouchDesigner fills from the machine (addresses, fonts, devices) now drops its default
  with its value list, in the generator (new and changed parameters too), in every build
  and in the guard over tracked data; the tracked 2025.33550 corrections lose six such
  defaults. A `retired` correction for an operator the census still lists is refused,
  and a rename onto a parameter that already exists keeps the old one's description.
- **`get_td_node_errors` names the node for an error line that carries no path, whatever
  TouchDesigner thinks the node's truth value is** (ticket 62; MCP API 1.13.1). Pull
  request 128 made it a truth test. On 2025.33550 an empty CHOP, DAT and SOP all test
  true (checked 2026-12-20), so no answer changed there; it is now an identity test.
- **The recipe ingest reads every way a recipe gives a setting** (ticket 58):
  `typical_values`, `value` and `typical_range`. The `glsl_particle_swarm` settings
  (`value:`) and one `audio_reactive_visuals` range reached the KB as `op.param=` with
  nothing after; they arrive at the next KB build. A test fails when a recipe's setting
  comes out empty.
- **A parameter of a registered component that sits at its constant reports the
  constant** (ticket 124; review of pull request 162, finding 43). TouchDesigner keeps
  the text of an expression or a binding that is switched off, beside the value in use.
  `register_component` took any such text for the parameter's default expression and did
  not give the value: `Stringfieldwidth` of the palette's `masterStringField` read
  "default expression: None" where it is 119. The mode number of the saved line says
  which one is in use. Read live in TouchDesigner 2025.33550 on parameters of three
  palette components and on a copy with one parameter per mode: `eval()` gave the
  constant on every one whose mode number says constant, and the text on the expression
  and the binding that are in use. The record now holds the value in use. The unused
  text is left out: it has no effect until someone switches the parameter's mode. A
  colour or another parameter of several values had no default as soon as one of its
  pieces had such a text; it now has one when all its pieces are at their constants. In
  the palette of 2025.33070 and in that of 2025.33550 this changes 483 parameters of 95
  components each: 274 held an unused text (464 or 465 were marked as an expression, 190
  or 191 are now) and 209 had no default. Nothing else in a record changes. Register a
  component again to refresh its record. The shipped KB does not change.
- **The designer's build prompt no longer points at the operator index** (ticket 62):
  that index was quarantined with `td_operators_v2.yaml`; the sentence now says what the
  KB covers and how it marks retired operators, as `plan.md` does. A test fails if an
  expert prompt, an expertise file or a skill names the operator index.
- **The summary of `expand_toe_file` says what a parameter runs on** (ticket 134). It
  looked the whole mode number of a saved line up in a table of 0 to 3, so a parameter
  that sits at its constant with an old expression saved beside it was reported as that
  expression: `alignorder` of the palette's `masterStringField` came back as
  `-me.nodeY`, and TouchDesigner gives 0. The label now comes from the last two bits of
  the number, by the rule `register_component` follows since ticket 124, in one function
  both use. `constant` gives the constant and no text; `expression` gives the
  expression; a binding is `bind`, with the text that drives it, where it was
  `expression`; an exported parameter is `reference`, with the value saved in the file,
  where it was `constant`, `reference` or an expression that is not in use. Two smaller
  faults go with it: a value with a space (`"My value"`) was cut at the space and its
  second half reported as an expression, and a line with two texts was reported with
  both joined, as in ticket 90. On the 2025.33550 palette 27,736 of 457,223 saved
  parameters read differently: 16,566 constants lose an unused text, 2,313 constants
  with a space are whole again, 3,237 bindings and 3,555 exports get their own label
  (248 of those exports lose an unused text), and 2,063 expressions lose a second text
  or the end of their constant. The skill `td-network-analysis` says what the value of a
  `reference` is and where its driver is named. `mode='full'` is unchanged.
- **A built Script POP and glTF In COMP come with their callbacks DAT** (ticket 103).
  Made in TouchDesigner, both have a Text DAT docked below them that their `callbacks`
  parameter names. The builder's table (`KB/docked_dats.json`) had no entry for them, so
  a Script POP built offline had nowhere to put its code. Both join the table, with the
  text TouchDesigner 2025.33550 gives a new one (read live, compared by checksum). Code
  in a design's `callbacks` field goes in that DAT, and a design that names its own DAT
  gets no second one. `get_operator_info` now lists the DAT for both. Art-Net DAT has a
  callbacks DAT in TouchDesigner too, but its text has not been read, so a built one
  still has none. A test goes over all 61 operators of the KB with a `callbacks`
  parameter and holds the reason for each of the eight without an entry.
- **A parameter named in another letter case keeps the design's value** (ticket 156). A Web
  Server DAT with `"MinProtocol": "tls13"` was built with two lines, `MinProtocol 0 tls13`
  and the builder's own `minprotocol 0 tls12`, and no warning. TouchDesigner 2025.33550 does
  not read a built-in parameter under another letter case at all (seen on a SOP to POP), so
  the design's value was lost, with the second line or without it. The build found an
  operator's parameter list by a name made from its type word, which misses 261 operators of
  KB 0.2.2 ("Web Server DAT", "Alembic In POP"); on those any such name went into the file as
  given.
  - *Now* the list is found by the operator's build token, for every operator of the KB. A
    name that is one of its parameters but for the letter case is written under the
    parameter's own name, once, with the design's value, and the build's `adjusted` lines
    say so (`web1: MinProtocol written as minprotocol`). So are the five parameters new in
    2025.33550 that the builder has measured itself and KB 0.2.2 does not list. A name
    spelled exactly is never changed (Annotate COMP has `opviewer` and `Opviewer`; the
    second was written as another `opviewer` line), a name that fits two is written as
    given, and a component's own custom parameter keeps its capital letter beside a
    built-in one of the same name.
  - *The builder's own values* no longer replace a design's: a name it looks for itself is
    found in any letter case (`attribscope` on a SOP to CHOP, `outputattrs` on a GLSL POP,
    the links `pixeldat`, `computedat` and `callbacks`, and `connectorder`, which decides
    the In op a wire reaches). `"Callbacks": "my_dat"` on a Script CHOP was built pointing
    at an empty helper DAT.
  - *No built file holds a parameter twice.* Of two values for one parameter (`Period` and
    `period`, or `t` and `tx`) the last is written and a warning names both; a value and its
    expression under two spellings are one line that holds both, and an empty link beside
    the helper DAT the build docks is one line. The Texture Map POP warning about
    values TouchDesigner will not keep now sees a name in any letter case.
  - *Not changed:* a name that matches no parameter is still written as given, and
    `td_validate` still reports a name in another letter case under `params` of a top-level
    operator.
- **A design's own helper DAT is linked wherever it stands in the list** (ticket 160). A
  design may bring its own DAT for an operator's code and name it by the convention, such
  as `script1_callbacks` for `script1`. Listed after the operator it was linked; listed
  before it, and without `callbacks` set, the build reported success and wrote no link, so
  the operator never ran that code. Both orders now write the same parameter file, for
  every helper with a link parameter (callbacks, shader, rules and table DATs), in a
  `.toe` and a `.tox`, inside a component as well. A link the design sets is kept (an
  empty value counts as not set). The engine's own reading of what the build writes
  (`design_parts.writer_params`) follows the same rule, and the row about this fault is
  gone from `docs/KNOWN_ISSUES.md`.
- **An operator that is no DAT is never linked as a helper** (ticket 167). A Constant CHOP
  named `script1_callbacks`, listed after `script1`, was written into its `callbacks`
  parameter, and the `.text` file of the helper it replaced stayed in the built folder.
  Now neither happens, in either order, and the build's `warnings` say that `script1` has
  no Text DAT for `callbacks` because the name is taken, and by what. The same warning
  names a missing Info DAT. Where the design has its own DAT of that name, the build writes
  no helper at all, in either order: a Table DAT in place of a Text DAT no longer has the
  helper's `.text` beside it, and a linked build (`"standalone": false`) leaves no stub
  file in the project folder. Such a DAT with no text from anywhere holds the text
  TouchDesigner gives a new one, and an `adjusted` line says so; it held that text when
  listed last and nothing when listed first. The table of contents of the built folder no
  longer lists the files of a replaced helper twice.
- **A link to a design's own helper DAT holds when it is set by its label** (ticket 172). A
  GLSL TOP with `"pixelshader": "mine"` was built with a helper DAT of the builder's own,
  whose link stood below the design's, and TouchDesigner goes by the last line of a
  parameter (measured on 2025.33550): the design's shader never ran. Now the label in one
  word counts as the parameter (`pixeldat`), the build docks no helper beside it, and the
  `adjusted` lines say `g1: pixelshader written as pixeldat`. So it is for all 69 link
  parameters whose label is another word, for `attribscope` on a SOP to CHOP and for
  `outputattrs` on a GLSL POP. `td_validate`'s advice on placement counts the same helpers.
  - On an operator whose KB name has several words (Ableton Link CHOP) no label was found,
    and `callbacksdat` went into the file as given, without a word. Now a label is found by
    the operator's build token, for any parameter, when exactly one parameter has it.
  - *Not changed:* a label with its spaces (`"Pixel Shader"`) is left out, and a warning
    says so.
- **A conversion operator wired from a component reads that component** (ticket 168, review
  finding 58). The build turns the first wire into a conversion operator (`sopto`, `topto`
  and `datto` CHOP, `chopto` TOP, SOP and DAT, `sopto` DAT) into its source parameter. It
  kept only the last part of the source's path: a wire from `shape`, or from
  `shape/out1`, gave `op('out1')`, which is another operator at that level or none. The
  build answered SUCCESS, and inside a component `td_validate` called the design valid.
  - The parameter gets the path the operator sees the source by, `op('shape/out1')`, at
    any depth, in a `.toe` and a `.tox`. A source above the operator keeps its way up
    (`op('../b')`).
  - `td_validate` calls such a wire valid at the top level too, when the Out op is of the
    family the operator reads. It refused it there ("Cannot connect SOP to CHOP").
  - A wire and a source parameter that name two operators (`b` wired in, `"sop": "b2"`)
    are refused by both tools in one sentence. The parameter won before and the wire was
    lost without a word. With the same operator in both it builds as before. An
    expression is judged only when it is `op('...')`; a SOP wired into a CHOP to SOP is
    that operator's real input and is no second source.
  - The rules are in `MCP/engine/core/wires.py` (`seen_from`, `source_named`,
    `two_sources`), where both tools ask.
  - Measured on 3,096 designs, each through `td_validate` and both builders before and
    after: all 1,431 of the corpus with a conversion operator or a wire from a component,
    every fourth of the rest, and the 42 hand-written ones for conversion operators. The
    only built files that differ are those of 28 of the 33 designs written for this
    change. 41 designs are refused now for two sources: 39 made at random, 2 written for
    it.
- **A wire is written for the operators of its own level only** (ticket 173). The builder
  kept every wire under the name of the container right above it, so operators that share
  their name and their container's name were one place. In a `.toe` and a `.tox`, all of
  it answered with SUCCESS unless said otherwise:
  - `a/t` and `x/a/t` were each written with the wires of both, and an operator with no
    wire was written with the wires of an operator of its name at the top level (`t`
    wired, `a/t` not).
  - In a `.tox` named like a component inside it (`shape`), a wire from that component
    was written as `out1` instead of `shape/out1`; in a `.toe`, one from a component
    named `project1`.
  - With a component `b` in `a` and another in `x/a`, a wire from `b` was refused by the
    build ("more than one component in the design is reachable by that name") and valid
    for `td_validate`. The `b` of the wire's own level is taken now, always; `b` where
    that level has none is refused as before.
  - Of two palette or `external_tox` components with one name, the first gave its In and
    Out ops to both, or the second lost its wires. A palette or `external_tox` component
    inside a component listed under `"operators"` was not known at all: a wire from it
    was written without its Out op, and TouchDesigner drops such a wire.
  - Every wire is kept by its path below the project now. A refusal by the build names a
    component by that path (`x/a/b`, not `a/b`), as `td_validate` does.
- **A conversion operator's source: an empty parameter, and a wire that is no source**
  (ticket 174).
  - `"sop": ""` beside a wire counted as set, and the wire did nothing. An empty value
    (also blanks and `{"value": ""}`) counts as left out, as it does for a helper
    DAT's link, and the wire sets the parameter. A design that wants it empty writes
    `{"raw": ""}`.
  - Only a wire from the family the parameter reads sets it. A CHOP to SOP has an input of
    its own, for the SOP it changes, and a TOP to CHOP one for a CHOP: the build wrote what
    was wired in there as `chop` or `top` as well. A CHOP wired into a SOP to CHOP, or a TOP
    into a CHOP to TOP, was written as the source too.
  - `td_validate` notes a conversion operator that nothing gives a source, as a warning
    (`INPUTS_NOT_ALL_WIRED`).
  - A palette or `external_tox` component wired into a CHOP to SOP that sets its `chop` is no
    longer refused for two sources. The rules do not know what its Out op gives, and took
    it for a CHOP.
- **A wire into a conversion operator that has no input is refused** (ticket 232). Five of the
  seven have none (SOP to CHOP, DAT to CHOP, CHOP to TOP, CHOP to DAT, SOP to DAT). A wire
  of the family they read sets their source parameter; one of their own family, a CHOP into
  a SOP to CHOP, was valid, was written, and TouchDesigner dropped it. `td_validate` and
  both builds refuse it at every level, whatever the source parameter says: `Connection 'c'
  -> 's' … would take input 0 of 's' (soptoCHOP), which takes no inputs`. CHOP to SOP and
  TOP to CHOP have an input for such a wire and keep it.
- **A conversion operator's check knows what a palette component gives out** (ticket 238). A
  wire from one operator and a source parameter that names another are refused, for the wire
  would do nothing. Out of a palette component into a TOP to CHOP or a CHOP to SOP that was
  valid and built, because the check took the family of its output for unknown: `splitter`
  (a TOP output) beside `"top": "n"`, `sliderVert` (a CHOP output) beside `"chop": "n"`.
  - `td_validate` and both builds go by the family the component is registered with, at every
    level: `Connection 'b' -> 'x' and the "top" parameter of 'x' (toptoCHOP) name two
    operators, 'b/out_source' and 'n'`. The sentence names the Out op a wire takes when the
    wire does not, for a component of the design too.
  - Another Out op of the same component is another operator, into each of the seven:
    `"top": "b/out_uvs"` beside a wire from `b/out_source`.
  - A wire into the operator's own input stays valid (`superFormula`, a SOP output, into a CHOP
    to SOP), and with no `chop` beside it `td_validate` notes that the operator has no source.
  - An external `.tox` counts where the build can read its Out ops. `td_validate` does not open
    the file, and a component whose Out ops are not known is not refused.
- **Both tools say which In op of a component a wire's number reached** (ticket 277).
  TouchDesigner counts a component's In ops by their `connectorder`, then by name. In a
  component that lists `program_in` and `preview_in`, `"to_input": 0` is `preview_in`, and two
  pictures changed places without a word. The built file is the same as before.
  - Where a number, or a place in an `inputs` list, reaches another In op than the design lists
    there, `td_validate` (`INPUT_COUNTED_BY_NAME`) and both builds warn, once for a component,
    at every level: `Component 'monitor': input 0 is In op 'preview_in' ('program' ->
    'monitor'), ...`. The sentence gives the wire that names the In op, and the `connectorder`
    values that go by the list.
  - No word where the In op is named, where `connectorder` decides, for names that differ in
    their numbers alone (`in1`, `in2`), or for a palette component, whose order nobody lists.
  - The text of `td_build_project` says how a component's inputs are counted.
- **A parameter given in two spellings gets one answer** (ticket 211). `td_validate` and
  both builds go by the last one, the one that is written, and name every spelling in the
  same words: `'x': the parameter sop is given more than once: "SOP": "s2", "sop": "s". Only
  the last, "sop", counts.`
  - The wire of a conversion operator was compared with the first of the two. A design was
    refused for a source the build would not write, and one whose wire would do nothing
    was built.
  - A value and an expression from two spellings are no longer written into one line:
    `{"Period": 3, "period": {"expr": "absTime.seconds"}}` gave `period 49 3
    absTime.seconds` without a word (a rule of ticket 156). The value beside an expression
    is now only the one its own spelling gives, else 0.
  - `td_validate` said nothing of a parameter given twice. It is a warning now
    (`PARAMETER_GIVEN_TWICE`), also for a list and one of its components (`t` and `tx`)
    and for a parameter the build writes another way (a DAT's `file`, a helper's link).
- **Setup pages no longer say the live bridge listens on `127.0.0.1`.** That is the
  address the live server calls; the component listens on port 9981 on every network
  interface by default. The pages say so and name `TD_BUILDER_LIVE_LOCAL_ONLY=1`.
- **The component boot tests cleared the read-only setting under a wrong name** and
  failed on a machine with `TD_BUILDER_LIVE_READONLY` set.
- **Tests no longer write restore-point copies** into the user's
  `~/.td_builder/restore_points`.
- **A GLSL POP output attribute that does not exist is named** (ticket 16; owner: in the
  live receipt, not in `td_validate`; MCP API 1.10.0). `outputattrs='P Cd'` compiled with
  no error and no warning and `Cd` was simply not there. The receipt after a GLSL POP
  edit now names each output attribute the output does not have, with what it has; an
  attribute the op creates gets no note.
- **The node tools cannot delete or change the webserver component** they talk through
  (ticket 11; MCP API 1.10.0). Delete on it, inside it or on a component containing it,
  parameter edits on it or inside it, creating inside it and `exec_node_method`
  `destroy`/`changeType` there are refused with the reason; nothing changes and reads
  still work. Doing it cut the connection and looked like TouchDesigner hanging. A
  script can still do it; the skill says not to.
- **`create_td_node` refuses a name that is taken** (ticket 10; owner: "refuse and tell";
  MCP API 1.10.0). Nothing is created; the answer names the node there, its type, path
  and docked helpers, and says to use it or choose another name. A retry after a timeout
  made a second node (`noise2`); it is now told the first attempt made it. Scripts are
  not affected. An older component still adds a number; the client says so.
- **A numbered save writes exactly the number asked** (ticket 15; webserver component
  MCP API 1.10.0). TouchDesigner's Increment Filename preference (2 here) made
  `project.save(path)` write the asked number plus one; the save now sets it to 0 for the
  call and puts the value back, also when the save fails. TouchDesigner also rewrites (or
  creates) the unnumbered `<name>.toe` on every numbered save, whatever the preference;
  that is not undone (owner's decision), and the answer says "also rewritten" or
  "created". The read-back of the file really written stays. An older component leaves
  the preference on; the client says so.
- **Live tools after the TouchDesigner 2025.33070 upgrade** (webserver component
  MCP API 1.7.0; swap the component as for 1.6.0 below). A failed Python callback
  (a Script CHOP/DAT `onCook`, an Execute DAT) leaves `errors()` and `warnings()`
  empty; its traceback is only in `scriptErrors()` of the DAT holding it.
  `get_cook_errors`, `get_error_summary`, `get_td_node_errors` and
  `get_python_exceptions` now list it once, with the DAT, the operator it is
  docked to and the whole traceback; asked for the Script CHOP itself,
  `get_td_node_errors` reads its callbacks DAT. `get_error_summary` and
  `get_python_exceptions` leave TouchDesigner's own interface (`/ui`, `/sys`) out
  and count it, as `get_cook_errors` does (`include_interface=true` keeps it).
  `capture_op_viewer` gave POP bounds of zero: it read `computeBounds()`, which is
  all zeros on a POP; it reads `bounds()` now. `get_td_info` adds the timeline
  (frame, rate, playing or paused) and the cook rate, only with the token, and
  reads `project.modified` as a bool or as the list of changed operators that
  2025.33070 gives. `get_td_nodes` gives each node's wired inputs on a line of its
  own (`in: 0←ramp1, 1←noise1(out 1)`): a 200-node chain went from 8,834 to
  13,507 bytes. `get_glsl_status` tells a failed compile apart from an op that
  compiled but has other errors, names the shader DAT and file to edit in both
  of its forms, and its description says what it really does. The Engine COMP
  note names the Info CHOP channels 2025.33070 has. `eval/build_gate/
  confirm_custom_pars.py` expected the wrong style names (TouchDesigner reports
  RGB as RGBA, XY and XYZ as XYZW, UV as UVW). The skill gained rows on fresh POP
  reads, checking a uniform, the reference search, Script operator state,
  binding to a menu and callback errors.
- **A Line POP's points take the colour set on its attribute** (ticket 163). A design with
  `attr0name: "color"`, a colour in `attr0value0` to `attr0value3` and points named by their
  position was built with white points: the builder wrote 1, 1, 1, 1 for each point without a
  colour of its own. TouchDesigner 2025.33550 gives a new point the attribute's value, for
  `color`, `tex`, `n`, `pointscale` and `linewidth` as for a custom attribute (Derivative lists
  it as a fix of that build), and the built file now does the same, in the value and in the
  field's definition.
  - *Without a value on the attribute* such a point is now black, 0, 0, 0, 1, as in
    2025.33550, no longer white; `n` is 0, 0, 0, and `pointscale` and `linewidth` are 0. Give
    the attribute or the points a value to see them. The file says so itself, so it looks the
    same in an older TouchDesigner, where a line made by hand would be white.
  - *A colour is multiplied by its alpha*, as TouchDesigner does, with `premultcolor` on or
    off: the switch decides what the geometry gets, not the point's value.
  - *The fourth component of a custom attribute* starts at 1, as `attr0value3` does; it was
    written as 0 (Line and Primitive POP).
  - *Unchanged:* the points of a Point and a Primitive POP keep their fixed values for the
    five names, and a value the design gives a point is written as given.
- **The points of a Line, Point or Primitive POP and the layers of a Layer Mix TOP
  arrive.** TouchDesigner keeps these lists like custom parameters: a `.cparm` file
  beside the operator defines the fields. The builder never wrote it, so
  TouchDesigner dropped every value and opened the operator with its default items,
  while the build said SUCCESS. It writes the definition now, worked out from the
  operator's settings as TouchDesigner does (every attribute type, line breaks,
  weights, tangents, point repeat; equal to the file of 1,636 of the 1,639 such POPs in
  TouchDesigner's samples, the other three differ in one default, and of one operator
  per field type saved from 2025.33070; built points were read back there). A whole point may be a list (`pt0pos: [1, 2, 3]`) and
  `pt: 4` asks for four points. `td_validate` and the builder share the rules
  (`MCP/engine/core/item_lists.py`): a value nobody can read is refused, and a field
  the operator is not set up for (a colour without a `color` attribute) is left out
  with a warning that names the setting. A Layer Mix TOP without a wire and with its
  default size is a warning too: TouchDesigner shows only an error there.
- **The search for what still refers to a renamed channel finds exports.** The script in
  the skill printed the value of the exporting channel instead of its name.
- **A parameter label nobody knows is left out and named.** The builder wrote it into
  the file as it stood, spaces included, which TouchDesigner cannot read.
- **SOP captures report their bounds.** They asked for `pointBoundingBox`, which the
  SOP class does not have, so the bounds were always left out.
- **A wire to an input an operator does not have is refused.** A second wire into a
  Level TOP or a fourth into a GLSL TOP validated and built with SUCCESS, and
  TouchDesigner left it out on open, without an error. The input counts of all 650
  operators, read from TouchDesigner 2025.33070 (`scripts/capture_op_inputs.py`),
  ship in `MCP/engine/core/op_inputs.json`; builder and `td_validate` refuse such a
  wire with the same words, numbered or placed in order. A wire that only repeats a
  reference the operator's parameters make, and a conversion operator's first wire,
  are accepted. Too few wires is a `td_validate` warning; unknown types are not judged.
- **A wire's input number decides the input.** The builder ignored `to_input`: two
  numbered wires into a Composite TOP were built swapped and a lone wire to input 1
  landed on input 0, with SUCCESS; `{source, target}` wires were not written at all
  but counted. Now builder and `td_validate` read every wire with one shared rule set
  (any depth, an operator's own `inputs` list, palette and design components); wires
  without numbers build byte for byte as before. Two wires on one input, a bad number,
  an input a component lacks, an output number, or anything else in a wire is refused
  with the same words in both. The answer counts wires really written.
- **Text files linked to a DAT are read as UTF-8.** The builder writes them as
  UTF-8 but never told TouchDesigner; a DAT that reads them as `cp1252` garbles
  accents and dashes, and with sync on writes the garbled text back.
- **A position never breaks a build.** `{"x": 0, "y": 0}` and td_convert's
  `{"tile": [...]}` are read; before, they crashed the build with the message "0".
  Anything else takes the default place with a warning.
- **The build says what it wrote differently.** A parameter stored under another name
  or value than the design gave is listed under `adjusted` in the answer.
- **Every way of writing a parameter reaches the file.** `params` (what `td_convert`
  returns) was ignored, `{"value": 7}` was written as that text, a container's
  `expressions` were dropped, and on a GLSL TOP with uniforms every expression and
  `resolution` became text, all with SUCCESS. So was every expression listed at design
  level, in the form the designer expert teaches (`operator`, `param`, `expression`). An object that is no value now fails
  in words; a key the builder does not read is named in a warning.
- **`noiseTOP` is a valid type**, as the tool's description always said: build and
  `td_validate` both refused it. Invented types are now found inside operators too.
- **`td_validate` understands components.** A node with `palette` or
  `external_tox` and no type used to return a Python traceback naming local
  folders, and a wired palette design always failed, while `td_build_project`
  built it. Such a node is now a COMP; wires into and out of it (bare `fx`, or
  `fx/<In or Out op>`) validate exactly when the build writes them, judged
  against the component's real In/Out ops and their families (a TOP component
  feeding a CHOP is an error naming the Out op). Validation reads the same
  merged registry as the build (shipped plus user, user wins), re-read when
  either file changes, so a component registered while the server runs is
  known at once; the merge and connector order live in one shared module
  (`MCP/engine/core/component_registry.py`). An unknown name lists the nearest
  real names (in the build error too); wires of an unregistered `external_tox`
  pass with a warning saying they were not checked; parameters on a palette
  node draw the build's "NOT applied" warning up front. A registry entry with
  a damaged connector index (null, a word, missing) is skipped with the reason
  instead of crashing a build or a validation ("1" reads as 1). A design
  td_validate cannot read (an operator that is not an object, has no name, no
  or an unknown family, a type and family that disagree) is a list of ordinary
  validation errors naming the node and the form to use, never a traceback.
  An Out op name the component does not have is refused by validation and by
  the build: TouchDesigner dropped that wire without a word. A wire between two
  families (TOP into CHOP) is refused by validation only.
- **Custom parameters of a COMP are written the way TouchDesigner writes them.** A menu
  lost its entries (a default given by name crashed the build), an int got a float's
  type code, an unknown type became a float, the grouped `customPages` form wrote one
  junk parameter and lost the rest, and quotes, bad or repeated names and enable
  expressions were written raw, while `td_validate` said valid. The `.cparm` layout and
  type codes are now copied from about 61,000 lines TouchDesigner saved in its palette
  (`MCP/engine/core/custom_pars.py`, shared by `td_validate` and the builder): 28 types,
  menus with names and labels, `menuItems`, pages, clamps, enable and help; values in
  `parameters` are written as TouchDesigner writes custom values, by menu name and by
  component (`Tint` -> `Tintr`...). Anything without a real example is refused with the
  list of supported types. Custom parameters now work on any COMP and in a `.tox`
  parent container; on other operators they are a warning.
  `eval/build_gate/confirm_custom_pars.py` checks a built file in TouchDesigner.
- **A linked build no longer takes another project's shader file, and a failed build
  changes none** (ticket 208). Both concern `"standalone": false` only; a default build
  links no file. Two projects in one folder, each with a GLSL TOP `glsl1`, both wrote
  `shaders/glsl1_pixel.glsl`: the second build replaced the first one's shader with no
  warning and no copy. Now a name the builder makes itself never lands on a file that
  another project in the folder links with other text: the second project gets
  `shaders/<project>/glsl1_pixel.glsl` (`shaders/My_Show/` for `My Show.toe`), a rebuild
  finds it there again, and `warnings` says so once. The same text in both stays one file, so an edit of that file on disk
  shows in both until one of the two is built with other text. `<name>.toe` and
  `<name>.tox` are one project, and a project counts while its file (or a numbered save
  such as `show.3.toe`) is in the folder. A path the design names itself
  (`"file": "shaders/x.glsl"`) is still written as asked, but another project's text is
  first kept under `Backup/` and the warning names that project. **The linked files, and
  the record of them, are written together once the `.toe` or `.tox` is packed**: a build
  that ends in an ERROR leaves every one as it was, and if one of them cannot be written
  the others and the previous `.toe`/`.tox` are put back. So a linked build with no
  working `toecollapse`, or one whose packed file came out incomplete (ticket 209),
  writes no linked file any more: its answer lists them under `files_not_written`, and
  the command line no longer advises packing such a project by hand. A first build that
  fails while it is packed leaves no broken `.toe` or `.tox` behind. A default build no longer says of another project's linked files that they "are
  not read". `.td_builder_written.json` has a new field, `links` (what each built file
  links now); a record without it is still read.
- **A design build keeps every file it did not make, and its name is the name of a file**
  (ticket 271; behaviour change). The copies a rebuild keeps of a person's work, described
  in the next entry, were missing in these cases:
  - **A folder in `project_name`.** `shows/clock` replaced a person's `shows/clock.toe`
    without a copy and without a word, because the check looked at `clock.toe` in the
    folder above; `../clock` was written outside the output folder. A name with `/`, `\`,
    a drive or `..` is refused now, by the tool and by both builders, before anything is
    written, and the message says to give the folder as `output_dir`. A name with a
    character Windows takes in no file name (`what?`) is refused with one that works.
  - **The unpacked project.** A build began by emptying `<name>.toe.dir` or
    `<name>.tox.dir`, where `toeexpand` writes too, whoever's files were in it, and also
    when the design was then refused. Now it writes into a folder of its own and puts that
    in place when the design has passed every check, so a refused design changes nothing.
    The folder the builder left there itself goes; any other is moved to
    `Backup/<name>.before-rebuild-<N>.toe.dir` with its `.toc`, and `warnings` says so.
    `<name>.components.md` is kept in the same way. The builder knows its own folder by one
    checksum over its files in `.td_builder_written.json`; the folder of an older version
    has none there and is kept once.
  - **A component that loads the file it is built into.** A `.tox` build named `glow` whose
    design loads `glow.tox` replaced that component with a file that loads itself. It is
    refused, however the path is written (`./Glow.tox`), for `external_tox`, the parameter
    `externaltox`, a registered component of the project folder and an Engine COMP's `file`;
    not where `enableexternaltox` is switched off, for then the component loads nothing.
  - **No `project_name`.** The file was named after the last four digits of the second, so
    of two builds in one second the second replaced the first. The name made up is now one
    that no file in the folder has.
  - **Two builds of one name at one moment** in one server wrote into one folder: one of
    them ended with "part(s) of the design are not in what was written", or both with
    SUCCESS and only one design there. Now the second waits for the first, and its
    `warnings` say that it replaced the first one's file.

  Besides: `fx.tox` as `project_name` gives `fx.tox` and not `fx.tox.tox`, as on the command
  line, and `adjusted` says so. A name inside the design names no file: a build without a
  `project_name` says which one it did not use, and the pages of the three experts that
  printed it there put `project_name` into the call. `"standalone": null` is like leaving it
  out (it was read as a no, so the texts went into files beside the project); a value that
  is neither yes nor no is refused by `td_validate` and by both builds in one sentence.
  `td_build.py --format lossless` is as it was (ticket 274).
- **A rebuild no longer silently replaces work, and bad GLSL `uniforms` are refused.**
  When a rebuild replaces a file the builder did not last write there (a hand-edited
  shader or a DAT's `file`, a `.toe`/`.tox` opened and saved in TouchDesigner), the
  old file is first kept as `Backup/<name>.before-rebuild-<N><ext>` in the output
  folder and the build's `warnings` name both; the design still wins. The builder records what it
  wrote in `.td_builder_written.json` there (per built file, relative paths), so an
  unchanged rebuild stays quiet. The previous `.toe`/`.tox` is no longer deleted
  before `toecollapse` runs: without TouchDesigner, or when the collapse fails, it
  stays. GLSL `uniforms` that were dropped or zeroed (a list of names, a bare string,
  wrong keys, a text value, no value, more than four components, a bad or repeated
  name) are now a `td_validate` error and a build error with the same message
  (`MCP/engine/core/glsl_uniforms.py` decides for both); `uniforms` on an operator
  that does not take them (GLSL MAT, ...) is a warning.
- **A DAT never takes the place of the file that is built** (tickets 295 and 300;
  behaviour change). A linked build (`"standalone": false`) writes the text of its DATs
  last. In the project `glow` a DAT with the file `glow.toe` left its text where the
  project had been, and the answer said SUCCESS. `glow.toe.toc` and the folder's record
  `.td_builder_written.json` were replaced in the same way, and a file in `glow.toe.dir`
  got into the unpacked project.
  - Such a design is refused, and the output folder stays as it was, however the path is
    written (`./GLOW.toe`, `glow.toe ` with a blank at the end). The sentence names the DAT,
    the file and what to change. `glow.tox` counts while `glow.toe` is built, because the two
    are one project, and `glow.components.md` also when no component is loaded. The built file
    of another project in that folder does not give way to a text either. `text/glow.toe`
    builds as before, and so does every design without `"standalone": false`.
  - `td_validate` refuses the record in the same words. It is not told the `project_name`, so
    for the other names it warns and says which `project_name` would refuse the design.
  - An `output_dir` that can be no folder (it is a file, its drive is not there) and a
    `project_name` of more than 241 characters are refused in a sentence that says what to
    give; the answer was Windows' own (`[WinError 183] ...`). A name of 242 to 247 characters
    was built once, and every later build of it failed.
  - A copy in `Backup/` was written over an earlier one when the design named the file with a
    blank or a dot at its end, which Windows does not count (`notes.txt `).
- **The live tools tell more** (webserver component MCP API 1.6.0; **swap the
  component in an existing project to get this**: delete it and drag in the new
  `MCP/td-webserver/mcp_webserver_base.tox` with the same `Port`, or restart
  TouchDesigner if it loads its code from a `modules` folder on disk; see
  `MCP/td-webserver/README.md`, "Updating"). `get_cook_errors` answers for the
  project by default and says in one line how many entries from TouchDesigner's
  own interface (`/ui`, `/sys`) it left out (`include_interface=true` lists them):
  with 90 such entries and 3 project errors the answer went from 9,066 to 389
  bytes. The lines of one multi-line error (an expression error and its
  `Context:` line) stay together in all three error tools. An Engine COMP whose
  docked Info CHOP reports `initialize_fail`, `engine_error` or
  `component_error` is an error, and the answer says that errors inside an
  Engine COMP's loaded component are not visible to these tools.
  `capture_network_layout` gives each wire's output index and keeps wires that
  cross a COMP boundary (flagged) instead of dropping them. `get_td_info` says
  which project file is open, its save number, the TouchDesigner version that
  last saved it and whether there are unsaved changes (only to a caller with
  the token); it names itself as the live server's identity call, and asking
  the live server for `get_server_info` points at it.
  `update_td_node_parameters` reads each value back and names any that
  TouchDesigner holds differently (a menu label kept as its token, a clamped
  number); when nothing could be set, each parameter's reason is kept. The
  webserver's create route reports parameters it could not set instead of only
  logging them. `success: true` with no data no longer reads "Failed: None".
  A client newer than the component, or older, keeps working: what an older
  component cannot say is named in one line.
- **Live tools say when a call failed.** A live call that failed (the script
  raised or was refused, TouchDesigner did not answer or refused the request, the
  node was not found, parameters were only partly set) is now an MCP error
  result (`isError`) with the same text; reports of errors in the project and
  empty lists stay successes. A live tool now refuses an argument name it does
  not know, naming the nearest real one (read-only tools answer and add a note),
  and `create_td_node` takes `name` for `node_name`. The webserver component is
  unchanged.
- **A stray `print` can no longer break the connection.** The offline server
  keeps its answer channel to itself for as long as it runs; everything else that
  prints during a call goes to stderr.
- **Registering your own components (`register_component`) is more honest.**
  A file named `particle.v2.tox` is now registered as `particle.v2` (the name
  used to stop at the first dot, so `particle.v3.tox` silently replaced it);
  every derived name is echoed in `name_note`, and a file registered under its
  old first-dot name keeps it. A name already registered from another file is
  refused (`name_taken`, nothing changed) unless `overwrite=true`. A parameter
  driven by an expression records that expression, not TouchDesigner's stale
  cached value. A failed registration no longer says builds "now resolve to
  your component". The palette copy is atomic (temporary file, then replace);
  a palette save reports `palette_target`; a file already in the palette
  folder is registered palette-relative (portable), and other files are
  flagged as stored by an absolute machine path. When the Windows Documents
  lookup fails, the palette folder that already holds `Derivative/Palette` is
  preferred and a guess is reported (`palette_note`, override
  `TD_USER_PALETTE_DIR`). Long parameter lists are split into search chunks
  that fit the 256-token embedding window: components registered before this
  keep their old chunk until re-registered or
  `py -3.11 kb_build/register_user_component.py --reindex-all` is run
  (`hybrid_search` says so in `_retrieval_backend.user_store_note`). A
  `prepare` answer over 24 KB comes in parts (`part`), a trimmed user hit in
  an oversized search answer says how to read it whole (`content_hint`), and
  a broken user store warns on stderr once per cause.
- **`hybrid_search` explains the operators of its best hits.** The three it adds
  details for came out of an unordered set, so they changed with every server start
  and could leave out the operator of the very best hit.
- **Knowledge-base lookups take any spelling of an operator, answer short, and
  say why they are empty.** `find_parameter_usage` and
  `find_operator_combination` answered `[]` for "Noise TOP" or "noiseTOP" (only
  "TOP:noise" matched); they now resolve names the way `get_operator_info` does,
  including create tokens ("Geo COMP" -> Geometry COMP, which examples record as
  `COMP:geo`). A bare name that means several operators
  says which; an unknown operator, an operator in no example, a parameter no
  example changes, and a parameter the operator does not have (with the nearest
  real names) each say so. Parameters match exactly, not by substring.
  `query_graph` and `get_parameter_detail` say when an operator is unknown.
  Short answers by default: `find_parameter_usage` gives the parameters examples
  change, how often, the common values and example ids (about 0.7 KB, was 20 KB
  in parts); `find_operator_examples` gives each example's operators, wiring and
  the queried operator's settings (`example_id=` returns one in full);
  `query_graph` family lists every documented name (146 TOPs, was 93) and params
  gives types, defaults and menu tokens. `compact=false` keeps the long forms.
  `expand_toe_file(mode="full")` over the 24 KB answer budget comes in parts
  (`part=`) or for one component (`component=`) instead of inline up to 256 KB
  and nothing above it. `get_server_info` explains `dense_count`, which now keeps
  the measured count when the search store fails to open. The GLSL expert no
  longer lists the nonexistent "GLSL Create POP".
- **The nightly replay check no longer fails on its own leftovers.** Its first real
  comparison went red on one scenario: the replayed scenarios shared one component
  store, so a component registered by one was refused in the next, and the scenario
  did not accept long parameter descriptions arriving as two search hits. Each replayed
  scenario now starts with an empty store, and the pattern accepts both forms.
  Registering and finding a component work as before.
- **The nightly replay check compares again, and says so when it cannot.** On
  the hosted runner (no TouchDesigner) the agent-eval replay lane died building
  a fixture with the missing `toecollapse` and still showed green, so nothing
  had been compared since bring-up. Scenarios that build or expand a
  `.toe`/`.tox` are now skipped by name when the tool is not installed (decided
  by looking it up, never by catching an error); the rest are replayed and
  compared. A regression now exits 1 (it was only a marker line), and the step
  is no longer `continue-on-error`: a regression, an error, a refused
  comparison or a crash turns the nightly red with an annotation.
  `server_version` moved to the warning tier of the identity check, so a
  release bump no longer switches the comparison off; the baseline's identity
  was refreshed to 0.2.1 after a full replay showed no regression (see its
  `_provenance`). New weekly + manual workflow `fresh-install.yml`: the README
  install from scratch with no caches, then the acceptance tests.
  The registration-quality ledger keeps typed scores and notes across a
  re-render, keeps the parameter rows in the component's order, and refuses
  rather than drop text it cannot place. Track C's search check credits a
  recipe built around the intended operator, not only its overview chunk.
- **A failed call to the offline server is marked as failed** (`isError: true`,
  same text). Before, a failed build came back like any other answer. A crash now
  says what broke in one sentence; its traceback goes to the server log only. A
  design found invalid or a name without a match is still an ordinary result.
- **The knowledge base keeps loading while the client is quiet** (Windows). The
  server's waiting read on standard input held the client's pipe, so the
  background load stopped at `import numpy` until the client sent its next
  message, and moved on only a little with each one: a session that asked rarely
  could get "still loading" for many minutes. The protocol now reads from a
  private handle (`MCP/server_core/stdio_input.py`); the rest of the process and
  the programs it starts see an empty input.
- **Semantic search is about twice as fast.** Reranking, nearly all of a
  search's time, was held to one processor thread; it may now use up to four
  (`RS_THREADS` changes the ceiling, which never raises the count past what
  torch has, so the evaluation's one-thread pin still applies). Measured on a
  6-core machine: 7 s to 3 s per search.
- **A live tool that gets no answer says why** (ticket 09). A timeout used to
  end with four guesses (busy, a dialog, minimized, cooking off). Now the live
  client asks Windows, from its own process and without touching TouchDesigner,
  and names the one it sees: busy, frozen or waiting, a dialog a script opened,
  minimized, cooking switched off, closed or crashed during the call, the port
  gone, a dropped connection, or not one of the known causes. A refused
  connection keeps its text and adds whether TouchDesigner is running and what
  owns the port. After a crash, a script tool no longer suggests the script may
  still be running. `get_td_info` now waits 5 s,
  so one call after a timeout names the reason within a few seconds. The check
  takes about one second, runs only after a failure, and is Windows-only; on
  other systems, or with TouchDesigner on another machine, the old text stays.
  New: `MCP/live_client/td_stall_probe.py` (run it by hand to see the verdict).
- **The shipped webserver component now carries the code beside it** (MCP API
  1.5.0). `MCP/td-webserver/mcp_webserver_base.tox` was still the thin component
  from before the standalone rework, reporting the same version (1.4.1) as the
  fixed code. It is regenerated from `modules/`, the version is bumped, and
  `build_standalone_tox.py` now writes `mcp_webserver_base.hashes.json` (content
  hashes of the `.tox` and every file it embeds, CRLF = LF); a unit test fails,
  naming the rebuild command, when the committed `.tox` no longer matches the
  files on disk. To update: restart TouchDesigner if your component loads from a
  `modules` folder on disk (repo or install tree); drag the new `.tox` in by hand
  if it runs its embedded copy, or if your component predates 1.5.0 (see the
  README's "Updating"). The live client only displays the version, so an older
  component keeps working.
- **The agent eval's code fingerprint now covers the module that really
  builds** (issue 18, owner ruling PR7). The soft-warn identity field
  `engine_code_hash` hashed only `MCP/engine`, while `ToeBuilderBridge` lives in
  `MCP/server_core/meta_agentic/execution`, so builder changes never warned. It
  now hashes both trees, records each file by its repo-relative path (a move
  between the trees changes it; same-named files cannot collide), and keeps
  LF/CRLF stability, "no files = unknown" and warn-only behaviour. The first
  `--compare` after this change warns against the committed baseline by
  design; nothing was re-blessed.
- **`kb_build/build_kb.py --out X` puts the graph in X.** The graph rebuild
  always wrote to the default `Output/KB`, so X got no graph (or kept an old
  one) while the build reported success, and the default folder was
  overwritten unasked. `rebuild_graph.build` now takes the output folder and
  `build_kb` passes its own; the stand-alone `rebuild_graph.py` gains `--out`
  (default unchanged) and writes its receipt there. Every other stage already
  took the folder. `reembed.py` now refuses, before loading or deleting
  anything, when an arm's output folder is its source folder (resolved paths,
  case-insensitive on Windows): it deletes `<out>/vector_db` and copies files
  over, which would have destroyed the source.
- **Registering a component can no longer destroy another one or leave a
  half-written registration behind** (A6, A7, AM6). Two names that share
  search-chunk ids (`Pulse Glow` / `pulse_glow`, `Glow` / `glow`, or
  `particle.v2.tox` and `particle.v3.tox` in one call, which both derive
  `particle`) are now refused with `name_collision` instead of the second
  silently overwriting the first's search entries. Each component commits as a
  unit with the registry written last: if the embedding, the store write, the
  manifest or the registry write fails, the previous chunks, manifest and
  palette file are restored and the spec reports `ingest_failed` with
  `rolled_back`, so a failed commit no longer leaves a registry entry that
  quietly shadows a shipped component. Any error on one spec (an OS error
  included) is reported on that spec, and the other specs still commit.
  Chunk ids are unchanged, so existing user stores keep working.
- **`get_td_class_details` answers with a class's own members by default**
  (W4 token-efficiency rider from W3). One call for `containerCOMP` returned
  about 80,000 characters, about 95 % of them members inherited from
  `PanelCOMP`/`COMP`/`OP`, re-sent for every operator with no word of where
  they come from. A new `mode`, following `get_td_classes`: `own` (default)
  gives the members the class defines itself, the chain of classes it
  inherits from (the real Python MRO, so `pointfileinTOP` shows
  `moviefileinTOP -> TOP -> OP`) and a line saying how to get the rest;
  `chain` lists every member by name under the class that defines it; `full`
  is the old answer, cut at the 24 KB answer limit. Against an older webserver
  that ignores `mode` the client lists the members by name only, says why,
  and stays under the limit. A plain class value (`OPType`, `minInputs`,
  `isFilter`, ...) is given as its `value`, not as Python's help text for
  `str`/`int`/`bool`; no description is ever only the docstring of the
  member's type. Names scripts get from `tdutils.TDDefinitions` (`ParMode`)
  are found too, and an Enum lists its members.
- **`capture_op_viewer` honours the size asked for when the operator is a TOP**
  (build-review ticket 12, follow-up to part D). The TOP branch took
  `resolution` and never read it, so every TOP came back at its own size. It
  now goes through the same temporary Select TOP scaler as
  `capture_top_output`: longest side, aspect kept, never enlarged, the answer
  names the delivered and the original size, and no temporary operator is left
  on any path. With no size a TOP still comes back at its own size (the client
  no longer sends 512 when nothing was asked for) and the other families still
  render at 512. A nonsense size is refused with a sentence.
- **A registered component's details are reported honestly** (AM3, AM5, AM9,
  AM10). A custom-parameter default that is an expression
  (`app.samplesFolder + '/…'`, `me.par.…`, `op(…)…`) is marked
  `default_is_expression` and its search text says "default expression:"
  instead of presenting it as a literal value. A multi-component parameter's
  saved value (`Tintr`/`Tintg`/`Tintb` in the `.parm`) is reassembled; a
  partial set omits the default with a warning instead of keeping the stale
  definition default. Loading the user store now reports components that are
  in the search store but no longer in the registry (and hides them, since
  they cannot be built) and says so loudly when the registry cannot be read,
  where both used to pass in silence. `register_user_component.py` now writes
  the registry under the same lock as the server.
- **The `td-builder-howto` skill describes the tools as they now are**
  (build-review ticket 14). It still told a model that `create_td_node` takes
  no position, that scripts must never save, and to wait out a KB warm-up of
  5–10 minutes rather than read the live op. It now teaches
  `save_td_project(mode="increment")` and trusting the file name it reports,
  `nodeX`/`nodeY` on `create_td_node` and the `place()` every script has,
  exact KB lookups that work while semantic search loads, standalone `.tox`
  shader embedding, a build script kept in a file beside the `create_td_node`
  row, and `get_error_summary` as a recommended call after a change. A
  script example that called `parent()` (a sentinel that raises in the script
  tool) now uses an absolute path. TouchDesigner facts checked live on build
  2025.33070 are added as rows: wiring a component into a component input
  needs its output connector, PIL and scipy are absent, `inspect.getsource`
  fails on DAT modules, file-synced modules reset their globals on reload,
  when Script operators cook, GLSL TOP inputs, Constant TOP premultiply,
  Panel Execute DAT defaults, a container's Background TOP path, and which
  stalls stop every live answer. The knowledge-base-first rule
  (`NON_NEGOTIABLES.md`, delivered as the server instructions) now allows a
  live read while the KB is still loading or has no answer (working ruling,
  ticket 16); the live payload is 1,983 of 2,000 bytes.
- **KB lookups fit the answer budget and say each thing once** (TE1, TE3, TE5,
  AM11). `find_operator_examples` (up to 47 KB), `find_parameter_usage` (up to
  97 KB) and `query_graph` (up to 42 KB) now answer in parts when over the 24 KB
  answer budget: whole entries only (every example keeps its operators' names,
  types and parameter values), a `_part` block with `part k of N`, the exact
  call for the next part and, in part 1, an index of what each part holds; a
  new `part` argument fetches the others. Under budget an answer is unchanged.
  `find_parameter_usage` returns each example body once; later hits in the same
  example carry its `example_id` and `_body_in_earlier_hit` (97 KB -> 62 KB in
  total for the worst case). `get_operator_info` drops `wiki_description` when it
  is the same text as `summary` (662 of 663 operators). `hybrid_search` reports
  `user_store_active: false` with a `user_store_error` when this search could not
  query the user component store, instead of claiming it active. The
  `kb_warming` answers no longer forbid a live read: they say to retry after
  the given seconds, that exact lookups answer before semantic search, and that
  a live read of the operator is allowed while the KB is still loading (owner
  ruling, ticket 16).
- **Offline builds no longer tie shaders to the build machine** (build-review
  ticket 17). Every docked shader/script DAT was linked to an absolute path on
  the machine that ran the build. A `.tox` is now standalone by default: shader
  and script text is embedded in its Text DATs, nothing is linked and no file is
  needed beside it. A `.toe`, or a `.tox` built with design-level
  `"standalone": false`, links each file by relative path (`shaders/<op>.glsl`)
  with `syncfile`/`loadonstart` on and writes it under the output folder. A
  DAT can ask for its own file: `"file": "shaders/sim.glsl", "sync": true` (the
  design's text is written to it; with no text an existing file is kept, else
  an empty one is made; a standalone build embeds the text instead and says so
  in `warnings`). Absolute, drive, UNC and `..` paths, on the field or on
  `parameters["file"]`, are refused with the operator and path named. A `.tox`
  built with `"standalone": false` warns which folder must sit beside the `.toe`.
  A standalone rebuild that finds a hand-edited docked shader file it will not
  use says so in `warnings`. `pixel_shader`, `compute_shader` and `vertex_shader`
  are now accepted shader fields (they used to be ignored, leaving the stub), and
  the `td_build_project` description names these fields.
- **`save_td_project(mode="increment")` saves unsaved work without a dialog**
  (build-review ticket 08, owner ruling: scripts may save if the save cannot
  raise a dialog). The only save tool copied the last file on disk, so a long
  real-world build saved from scripts instead, 211 times, and met a surprise:
  a save asked as `name.N.toe` landed as N+1 and TouchDesigner also rewrote the
  unnumbered `name.toe`. The new mode saves the open project to the next free
  numbered file beside it (N above every number on disk, so N and N+1 are both
  free) and the project moves to it. It refuses an untitled project, a missing
  folder and a target that exists, reads `project.name`/`project.folder` back
  and reports the file really written (and a rewritten unnumbered file), and
  calls it a failure if that file is not on disk. Warnings, never blocking and
  time-limited: components with cooking off, large operator storage (biggest
  named), the webserver component being saved in the project.
  `mode="checkpoint"` stays the default and is unchanged; against an older
  webserver the client says the project was not saved. The script tool now
  refuses `project.save()` with no path and a save to a literal path that
  exists, pointing at the new mode (a deterrent, not a wall); a save to a new
  explicit path is allowed. The rule texts (`NON_NEGOTIABLES.md`,
  `KNOWN_ISSUES.md`, the script tool's description) say the same, including
  that a dialog a script opens blocks every later request until someone clicks
  it. `test_no_save_dialog_guard.py` now allows exactly one `project.save` in
  the webserver, in `api_service._save_to_new_file`. The webserver part takes
  effect after the install tree is updated and TouchDesigner restarted.
- **`create_td_node` places the node it creates** (build-review ticket 12,
  part B). The live server's own instruction says to set `nodeX`/`nodeY` in
  the creating call, and the tool had no way to do it. It now takes optional
  whole-number `nodeX` and `nodeY`, set at creation; docked helper DATs move
  with their host through the same `place()` the script tool gives scripts
  (one implementation, now at module level in `api_service.py`). The answer
  states the position read back from the node; without a position it says
  where the node landed and how to place it. Against an older webserver that
  ignores the arguments, the client says the node was not placed instead of
  echoing the request. The webserver part takes effect after the install tree
  is updated and TouchDesigner restarted.
- **Live script answers fit the 24 KB answer budget** (build-review ticket 11,
  item 4). In a long real-world build one `execute_python_script` answer was
  211,018 characters of printed output: spent and unreadable. A whole
  `execute_python_script` or `exec_node_method` answer (printed output, stderr,
  `result`, and the failure text with output captured before the failure) now
  stays under the offline server's budget (`TD_ANSWER_MAX_BYTES`, 24 KB,
  measured in UTF-8 bytes). Over it, the start and the last 2 KB are kept (an
  error often sits at the end), and the answer says how many bytes were cut and
  to print less or write the output to a file and read the part needed. The cut
  is in the live client, so it works with every webserver version; answers
  under the budget are unchanged.
- **Teaching files no longer name operators that do not exist.** The agent
  expertise files and the network-analysis skill listed operators that are not
  creatable in TouchDesigner (a "Force" POP, `glslcreate`, `linethick`,
  `scaleTOP`, retired and misparsed wiki names). Checked against the live census
  (`eval/ground_truth/td_census.json`): `td_operators_v2.yaml`'s
  `operator_index` is now generated from the census (it had 57 phantom entries
  and lacked 39 real operators), 17 phantom entries are gone from
  `td_operators.yaml`, and the skill, `td_file_formats.yaml` and
  `cg_concepts.yaml` are corrected. New tests derive "real" from the census, so
  a new phantom in any of these files fails the build.
- **Retrieval suites run before merge on PRs that touch the retrieval/KB
  surface.** `tests/retrieval_user` and the KF1 chroma guard ran only in the
  nightly kb-full lane, so a regression there merged green and showed up up to
  a day later. New workflow `.github/workflows/retrieval-pr.yml`: path-filtered,
  full deps + cached KB, same floors as kb-full (12 / 6). Advisory at bring-up;
  docs/CI.md gives the one-line promotion after two passing runs on PRs that
  matched the filter.
- **The KB build refuses stale ground truth before it deletes anything, and a
  failed graph rebuild fails the build.** `kb_build/build_kb.py` reads its
  ground truth from the main tree; with the main tree checked out on an old
  branch it would rebuild from the old 685-entry wiki scrape and re-create
  phantom operator tokens, with every gate green. It now stops first, changing
  nothing, when `td_census.json` is missing or the `operator_types.json` it
  would read does not name exactly the census's operators. A failed graph
  rebuild used to copy the old shipped graph file into the output and report
  success; it now stops the build with the error.
- **Agent eval: a scenario can let the agent edit files in its own run
  folder, and the scorer can check what a tool was called with.** Every file
  tool is blocked in model runs, so the GLSL file-sync scenario had to tell the
  agent to rewrite the shader through a Python script and could only check that
  some script ran. A scenario may now list `builtin_tools` (Read, Write, Edit
  only): the runner allows them only under the run folder and still denies
  reading the KB, and the scorer books any such call outside the run folder as
  an error, whatever the CLI allowed. The new trace check `tool_args_re` counts
  successful calls whose arguments match, so a successful Write/Edit on the
  shader file counts as the on-disk evidence. No scenario uses either yet.
- **`get_parameter_detail` offers the nearest real names when a parameter is not
  found** (build-review ticket 19). A wrong name, even a one-letter typo, used to
  get only `Parameter 'X' not found on operator 'Y'`. The answer still starts with
  those words, then lists up to five of that operator's own parameter names
  closest to the guess (`outputresolutoin` -> `outputresolution`, `sampler0top` ->
  the `sampler0...` names), or, when nothing is close, how many parameters the
  operator has and to call `get_operator_info`. Names are only ever taken from the
  operator's list. In a sweep of one typo per parameter over 36 common operators
  the real name was offered for 1310 of 1310 misses, first for 1297.
- **Live script tool: nested results no longer come back as an unrelated
  operator, and every TouchDesigner script name now resolves.** A script
  result holding a dict/list/tuple inside another one had the inner part
  silently replaced by the summary of an unrelated operator (12 wrong answers
  in one long real-world build). Containers now recurse, operators are
  recognised by type (never by `td.op()`), numpy scalars become plain numbers
  and arrays their shape/dtype. `exec_python_script` now gives scripts the
  names a Text DAT sees (42 failed scripts in the same build): the `td`
  module's public names (`run`, `textDAT`, `TOP`, `OP`, `Par`, the other
  operator classes), on top of the value types TouchDesigner defines in
  `tdutils.TDDefinitions` (`ParMode`, `PaneType`, `JustifyType`, ...; these
  are not attributes of `td`, and the module's stdlib re-exports are left
  out). `me`/`parent` keep their sentinels. Takes effect
  after the install tree is updated and TouchDesigner restarted.
- **Live tools say why TouchDesigner did not answer.** Every live handler used to end
  in a bare `Error: ` (httpx timeouts have an empty message) or `TD Error: <body>`
  with no status. One helper now turns each exception or non-200 status into a
  sentence that always names the exception class: connected-but-silent (busy,
  dialog, minimized, cooking off; do not retry in a loop), script timeouts (check
  `get_mutation_status` before re-running), 401 (wrong token or cooking off),
  404 with no error body (webserver modules not found beside the `.tox`), and
  any other status with its code and body. Connection-refused keeps its text.
- **`capture_top_output` takes a whole number or `"original"`**, like
  `capture_op_viewer`; `"256"`/`"512"`/`"1024"` still work and anything else is
  refused with a sentence saying what is accepted. The webserver now uses it
  (see the next entry).
- **`capture_top_output` returns the size asked for** (build-review ticket 12,
  part D). The webserver took `resolution` and never read it, so every TOP
  capture came back at full size. It now scales so the longest side is the
  number asked for, keeps the aspect ratio, never enlarges, and the answer
  states the delivered size and the original one. `"original"` or nothing
  keeps the full size; a size that makes no sense (0, `"640x400"`, `"abc"`) is
  refused with a sentence. Scaling uses a temporary Select TOP built in the
  webserver's own component (the user's network is not touched) and removed on
  every path, errors included. Takes effect after the install tree is updated
  and TouchDesigner restarted.
- **`td_validate` no longer rejects wires that touch a container.** A design with
  `containers` and a wire such as `A/out1` -> `B/in1` (or `A` -> `B`) failed the
  reference stage with "Connection source ... does not exist" while the same
  design built. Cause: `FormatConverter.from_builder` keeps only top-level
  `operators`, so containers and their inner operators never reached the
  reference check. The converter now records every path the design declares
  (containers and inner operators, any depth) and the reference stage accepts
  them. A wire to a path that exists nowhere in the design is still rejected.
- **The offline builder now writes wires into components the design defines**
  (build-review ticket 07). A wire such as `A/out1 -> B/in1`, where `B` is a
  container in the design, was written onto the In op inside `B`, where
  TouchDesigner drops it on open, while the build reported SUCCESS and counted
  it; a long real-world build had to add these wires with a hand-written script
  after every build. They now go into TouchDesigner's own `compinputs` block in
  `B.network`, the same writer palette and `external_tox` components use. Bare
  `A -> B` works when each side has exactly one Out/In op; an ambiguous side
  fails naming the candidates. Any declared wire the builder cannot write now
  fails the build instead of vanishing, so the receipt counts only wires in the
  file. A bare `"from": "A"` also now finds `A`'s Out op when it is typed
  `TOP:out` (it was only found for the plain type `out`). Every wire is now
  settled to one spelling before writing: `level1/in1` (or `/input1`) as a
  target and `noise1/out1` as a source on an ordinary operator, a leading `/`
  or `project1/`, and a wire declared outside the container both its ends sit
  in all build correctly, inside containers too (several were silently lost
  before); a source that names no operator fails the build.
- **The webserver component works as one standalone `.tox`** (build review
  ticket 10). It used to need a `modules` folder beside its External `.tox` path;
  without one, every route answered TouchDesigner's bare 404, and a project
  saved on one machine carried that machine's absolute path to the next. The
  `.tox` now carries a copy of `modules/`, generated by
  `MCP/td-webserver/build_standalone_tox.py`. A `modules` folder beside the
  `.tox`, or one named by `TD_BUILDER_WEBSERVER_MODULES`, still wins, so editing
  the files on disk keeps working. If nothing loads, every route answers 503
  with a sentence naming each place it looked. Loading is isolated: the new
  component works beside an older one already running in the same
  TouchDesigner, a failed load leaves the older one exactly as it was, and a
  user's own `utils` or a pip-installed MCP SDK (also called `mcp`) keeps its
  name. The README says how to remove the component before saving a show file. **Takes effect once the `.tox` is
  regenerated and loaded in TouchDesigner.**
- **Pinned `mcp>=1.0.0,<2`** (pyproject + `.github/requirements-light.txt`). The
  `mcp` 2.x line removed `Server.list_tools`, so every install since 2.0.0
  shipped (early August) failed at import with
  `AttributeError: 'Server' object has no attribute 'list_tools'`, and the
  nightly KB-full lane had been red since then. The server is unchanged;
  only the dependency range is narrowed to the API it was written against.
- **Pinned `pytest>=8,<9.2`** (dev extra + light requirements). pytest 9.2.0
  changed `monkeypatch.setattr` so it no longer sees attributes a bare
  `MagicMock` would create on demand; the 28 td-webserver unit tests that
  stub the `td` module that way fail under it (`has no attribute 'op'`).
  9.1.1 passes 562/562. The tests are unchanged.
- **Exact KB lookups no longer wait for the search warm-up.** The knowledge
  graph loads in seconds, but every KB tool answered `kb_warming` until the
  search stack (embedding model, vector store, reranker) had also loaded,
  which takes minutes. In a long real-world build one exact lookup in four was
  lost this way. The KB now passes through a new `graph_ready` state: graph-only
  tools (`get_operator_info`, `get_parameter_detail`, `query_graph`,
  `find_operator_examples`, …) answer as soon as the graph is loaded, while
  `hybrid_search` and `register_component` keep answering `kb_warming`, now
  with a message that says exact lookups already work. `get_server_info`
  reports `kb_status: "graph_ready"` in that window. Measured on the real
  server: first successful exact lookup about 19 s after start, down from
  about 126 s (the time to full readiness on this machine).
- **Default answers fit a 24 KB budget, and say how to get the rest.** In a
  long real-world build some answers were too big to read, so the call was
  spent and nothing learned. One budget, `ANSWER_MAX_BYTES` (24 KB, env
  `TD_ANSWER_MAX_BYTES`), measured with the existing `output_budget.sized`:
  - `get_operator_info` now defaults to the compact form (every parameter name
    and type, plus `example_count`/`has_examples`; 7.5 KB at most across the
    KB, was up to 86 KB). Its note names `get_parameter_detail` for one
    parameter and `compact=false` for everything.
  - `expand_toe_file` `summary` mode: a summary over budget becomes an
    overview (counts, by-family totals, interface manifest, component tree to
    depth 3 with the operator count under each component, top-level
    operators) with a `_truncated` block saying how to open one component at
    a time with the new `component` argument (a COMP path, or a single
    operator's path). TouchDesigner's own 8,300-operator UI component went
    from 4.7 MB to 3.6 KB. Summaries under budget are unchanged.
  - `get_expert_prompt`: every expert prompt was 41–77 KB (phase text plus
    the curated expertise). Prompts over budget now come in parts (`part`
    argument); each answer's first line says "part k of N", how to get the
    next part and where each expertise file starts. The parts join back into
    the whole prompt, so nothing is trimmed.
- **Operator-name lookups answer a correct name with the right operator**
  (build-review ticket 05). Three faults, each of which returned something that
  looked like an answer:
  - `get_operator_info("moviefileinTOP")` (any multi-word operator by its class
    name) returned a shell with no parameters, while `"Movie File In TOP"`
    answered in full. Names now resolve through one alias index built from the
    documented name, a well-formed `python_class`, and the examples graph's
    `canonical_name`. A sweep of all 663 documented operators: class-style and
    spaced names disagreed on **245** before, **0** after. A name only the
    examples graph knows is now marked `documentation: "missing"` with a
    warning in `summary`, never an unmarked shell. `query_graph related` uses
    the same resolution.
  - `find_operator_examples("textTOP")` served Texture 3D TOP examples and
    `"inTOP"` served Point File In TOP, because matching was by substring. It
    now matches the type exactly; the substring fallback runs only when no
    operator matches exactly, and every example it serves is marked
    `match: "substring"` + `matched_operator`.
  - A known operator with no examples (e.g. GLSL POP) returned a bare `[]`. It
    now returns `{"_resolution": "no-examples", ...}` with a message pointing at
    `get_operator_info` and `hybrid_search`. Unknown names still return `[]`.
- **A knowledge-base rebuild states only what its sources support** (code only;
  the installed KB changes at the next rebuild). A create token is given only if
  the operator census lists it: stripping `_Class` from a retired operator's
  class used to invent 8 tokens TouchDesigner cannot create (`freedCHOP`,
  `fontSOP`, `svgTOP`, ...); the 23 operators without one are listed in the
  build output and `manifest.json`. The graph gets an operator node for every
  census operator (178 were missing, including Text, Trace, Triangulate and
  Alembic Out POP, so `list_pop_operators` never showed them) and fails the
  build if a family stays short; nodes the census lacks are listed, not
  deleted. Grouped parameters with letter suffixes (`t` -> `tx`/`ty`/`tz`,
  `resolution` -> `resolutionw`/`resolutionh`) get their components from the
  parameter capture, which must show the same label and page for each (869
  groups, 2,367 components), and a grouped header is marked `tuple_group` with
  its `tuple_components`. Text DAT examples are no longer dropped as helpers.
  The `td_build` stamp comes from the census (`099.2025.32820`, was a hard-coded
  `0.99.2025.32460`), and the build stops when the census and
  `operator_types.json` name different builds.

## 0.2.1 — honesty pass: census-true ground truth, honest parsers, guarded KB

Certified against **TouchDesigner Build 2025.32820**. The KB bundle is unchanged from v0.2.0
(`td_builder_kb_v0.2.0.zip`, indexed at TD `0.99.2025.32460`); `get_server_info`'s
`compat.td_build_notice` discloses that gap at runtime. Re-embedding is deferred.

### Added
- **W3 Census Lock — the operator ground truth is now the live TouchDesigner
  census, by construction** (defect board GT1/GT5/GT7 + ND1, remediation map
  ticket 12). `eval/ground_truth/operator_types.json` was a **wiki scrape** that
  was wrong in *both* directions: it invented **13 operators that have never
  existed** (the known `Source/Attractor/Drag/Collision/Kill_POP` plus eight the
  census surfaced — `Add_POP`, `Velocity_POP`, `Analyze_DAT`, `Fuse_SOP`,
  `Mirror_SOP`, `Normals_SOP`, `Scatter_SOP`, `Gradient_TOP`), omitted **7 real
  ones**, carried **6 tutorial articles** (`Write_a_*`) as operators, and
  double-counted `FIFO_DAT`/`Fifo_DAT` — which is why its header said 685 while
  it held 684 distinct tokens. The harm was not a retrieval miss: a model asked
  to receive FreeD camera-tracking data found the retired `FreeD CHOP`, tried it,
  and got a node that would not create, while the operator that does the job
  (`freedinCHOP`) was invisible to it.
  The operator SET now comes from TouchDesigner's own `families[]` registry, so
  the ground truth is a **subset of reality by construction** — there is no step
  left that could invent an operator. New `scripts/capture_td_census.py` commits
  a versioned census snapshot (`eval/ground_truth/td_census.json`, 647 operators
  @ `099.2025.32820`, build id **inside** the JSON, plus each operator's
  inheritance chain); new `kb_build/gen_operator_types.py` joins it to
  TouchDesigner's shipped offline-help operator pages for display names and
  **aborts rather than synthesising** a name it cannot find. Neither script
  carries a TouchDesigner version: the capture records `app.installFolder` /
  `app.samplesFolder` from the running instance and the generator resolves the
  docs tree from the census, so **a TD upgrade is a re-invocation, not a code
  edit** (a test fails if a versioned path reappears in either file, and
  `provenance.help_tree_resolved_from` records which of the three resolution
  paths won). Receipts: capture
  647 = CHOP 165 / TOP 146 / SOP 112 / DAT 71 / COMP 40 / MAT 13 / POP 100; name
  join 647/647 with 0 unmatched and 0 ambiguous; diff `684 − 44 + 7 = 647`
  decomposing exactly into 13 phantoms + 6 guide pages + 21 fossils + 2 renames +
  the malformed `art-netDAT` + the legacy `geoCOMP`, with all 7 name changes
  norm-invariant and 0 family reassignments.
- **Mechanical census drift guard in CI** (board GT7). Today's drift — KB 663,
  eval 685, live TD 647 — was found **by hand**, in an audit; nothing was red.
  `scripts/census_guard.py` adds five checks over the committed snapshot:
  identity/self-consistency, per-family pins, census↔KB reconciliation **in both
  directions** (census−KB bounded by 7 named holes, KB−census exactly the 23
  named fossils — a fossil quietly vanishing is drift too), eval-GT ⊆ census, and
  count truth for all three numbers. Both allowlists carry **anti-rot** checks so
  they cannot accumulate dead entries. The red-green demonstration lives in CI
  rather than in a transcript: the negatives deepcopy the snapshot, mutate one
  thing, and assert the **specific** finding text, and `--self-test` reproduces
  the whole thing in memory with one command (6/6 mutations red, pristine
  snapshot green, doctored file → exit 1 with 4 findings). `scripts/docs_lint.py`
  gains an operator-count rule that pins the **phrase shape** rather than bare
  numbers — 647/640/663 are all legitimate in context, and a proximity rule would
  also fire on `636/636 operator tokens` and `Sweet 16 operators`; measured
  against all 56 scannable files it matches exactly the 5 real claims with zero
  false positives.
- **`register_component` — register your own `.tox` components** (W7 user-components
  wave, PR #37). The 18th offline `td-builder` tool (offline surface **17 → 18**):
  registers user-authored `.tox` comps as searchable + buildable palette components
  via a prepare → author-summary → commit flow (`specs`/`directory`, `prepare`,
  `save_to_palette`, `folder`, `overwrite`, `confirm_shadow`), with incremental ingest
  into a per-user component store so first-party components are retrievable by KB search
  and usable by `td_build_project`. Also exposed as an offline CLI launcher. See
  `Tools/TOOLS.md` and `MCP/README.md`.

### Changed
- **Version bumped to 0.2.1** (`pyproject.toml`, `SERVER_VERSION`, the acceptance pin and
  its compat docstring, the README / KNOWN_ISSUES / three SETUP-doc version references).
  `KB/manifest.json` and `scripts/vector_db_release.json` deliberately stay at **0.2.0** —
  the KB bundle is unchanged this cycle, `compat.py` compares at semver-**minor**
  granularity so 0.2.1↔0.2.0 remains `compatible`, and bumping the release pin would
  rotate the CI cache key onto an asset that does not exist.
- **The "~1–2 min" KB warm-up claim was still live on nine surfaces** (board HL2, second
  pass). PR #52 corrected the runtime `kb_warming` message, but the figure survived in
  `Agents/td-builder-howto/SKILL.md`, `eval/agent_eval/guidance.md`, `README.md`,
  `docs/KNOWN_ISSUES.md`, `tests/README.md` and four code comments — all now the measured
  **5–10+ min**. The skill copy was the damaging one: it paired "1–2 min" with "wait the
  suggested time", so an agent would give up early and fall back to the live introspection
  the very same sentence forbids.
- **`docs/KNOWN_ISSUES.md`: BUG-3 row rewritten, `td_validate`-on-palette added.** The
  component-as-a-data-source row still presented the shipped `external_tox`/palette
  wire-drop fix as a live issue; it now leads with the genuine residual (the comp-idiom
  BUG-4 expression caveat) and records the wire-drop as fixed. A new row discloses that
  **`td_validate` cannot validate a `palette` design** — it raises an unhandled
  `ValueError` from `format_converter.py:203-205` and returns a raw traceback, so the
  standing "validate first, never shorten the pipeline" rule is not satisfiable for
  registered components. Deferred past this tag, but no longer undisclosed.
- **T0 Tag Polish — response formatting + four lying strings** (remediation map ticket 25,
  board rows HL2/HL5). Strings and JSON formatting only; **zero behavior change**.
  (1) Every one of the **36** `json.dumps` response-emit sites in `MCP/server_core/mcp_server.py`
  drops `indent=2`. Indentation and newlines are pure-waste tokens carrying zero information,
  and dropping them lands the emitted bytes **exactly** on what `output_budget._byte_len`
  measures (`json.dumps` default separators) — closing the standing "budget measures compact
  UTF-8, server emits `indent=2`" tag decision. ~24% fewer bytes on a representative payload.
  (2) The `kb_warming` retry message no longer promises "~1–2 min": the honest measured range
  is 5–10+ min after server start, 20+ if TouchDesigner is booting alongside it. The
  do-NOT-fall-back-to-live-introspection instruction is unchanged.
  (3)/(4) The `td_validate` tool description called the pipeline **5-stage** and named only
  five stages; `ValidationPipeline` appends **seven**. Corrected to 7-stage with the real list
  (Schema → Semantic → Grounding → Reference → Component wiring → Logical → TD Rules).
  (`MCP/engine/validation/pipeline.py`'s module docstring carried the same stale count;
  W3 Census Lock fixed it in parallel and that fuller version won the merge.)
  (5) `register_component`'s description (tool-level and the `save_to_palette` argument) now
  names the real destination — TouchDesigner's `app.userPaletteFolder`, by default
  `Documents/Derivative/Palette`, overridable via `TD_USER_PALETTE_DIR` — instead of an
  abstract `<user palette>`.
- **CI collection floors raised to CI-measured actuals** (W3 Census Lock):
  hermetic **431 → 555**, engine-kb **581 → 724**. Itemised: the pre-wave CI
  actuals on `4f17520` were already 462/617, so **+31/+36 was drift** that landed
  with PR #49/#50 and the floors had not caught up; **+93/+107 is this wave**
  (93 hermetic census/guard/backfill/expertise tests, plus the 14 `requires_kb`
  guard tests which only the engine-kb lane collects).
  **Floors are now measured the way CI measures them, and `docs/CI.md` says so.**
  A dev box collects **6 more** than either lane because
  `tests/engine/test_chroma_guard.py` carries a module-level
  `importorskip("chromadb")` and chromadb is excluded by design from
  `requirements-light.txt` — so a locally-measured floor reds the very lane it
  protects. That is how this PR's first floor bump was wrong, and it is why the
  convention is now written down.
- **The KF1 chroma-guard suite now runs in a lane** (`kb-full`, floor 6). Found
  while reconciling the above: those 6 tests ran in **no CI lane at all** — ci.yml
  skips them at collection for want of chromadb, and kb-full (the only full-deps
  job) never ran `tests/engine`. They guard the create-on-open behaviour behind
  three historical `vector_db` losses, so a silent skip was the wrong failure
  mode. Pre-existing gap from PR #49; this wave only exposed it.
- **W1 Honest Parsers** (defect board A1–A5 + KF1, remediation map ticket 10): the Δ7
  registration parsers no longer silently corrupt the parameter metadata the assistant
  builds from, and no KB consumer can create-on-open a stub vector store. (A1) the
  `.cparm`/`.parm` quote scanner understands TD's `\q` escapes — an escaped-quote default
  used to commit as a lone backslash with no warning (masterRadioMenu 'Menulabels'); the
  scanner is now single-sourced in `component_manifest.parm_quoted_fields` (the .cparm
  tokenizer binds to it). (A2) the `.parm` override seam re-splits quote-aware — a quoted
  constant with spaces used to commit truncated + quote-mangled (moviePlayer 'File'
  committed `"C:/Users/greg/Desktop/Media/VJ`); expression-preference (AM4) deliberately
  untouched. (A3) quoted multi-word page names ("Change Color", "X Units") are valid page
  candidates, and the degrade record carries `page` per spec. (A4) `_tail_rest_ok` parses
  the real tail grammar `[2 <menu-source-expr>] [<enable-expr>] [1 <help>]` — the leading
  2 is a MARKER, not a count; `tdu.ParMenu`/`op().par.x` dynamic menus (noise 'Format',
  masterRadioMenu 'Font'/'Value0') lost their whole par under the old exact-length
  reading. Unquoted literal `None` slot placeholders degrade loudly instead of committing
  the string 'None'. Measured across all 263 expanded shipped palette comps (9,134 pars):
  degraded pars 1,588 → 0, menu pars with tokens 1,091 → 1,418 (+327: 23% of real menu
  pars lost every token), verbatim menu tokens 16,025 → 21,298, warnings 1,671 → 149 (all
  honest loud degrades), ZERO pars lost anything they had before. (A5) a `palette` op's
  `parameters` are silently discarded by the builder while the Δ7 io-chunk text said to
  set them — the drop is now LOUD (build warning naming every dropped key, surfaced as
  `warnings` in both build-tool envelopes) and the chunk text routes value-setting to
  after the build; actually applying palette params stays future work (needs a live
  save+expand proof). (KF1) chromadb `PersistentClient` is create-if-missing at every
  one of the repo's 13 construction sites and holds the sqlite open read-write even for
  pure reads (filesystem RO attribute empirically refuted) — booting against an
  absent/empty store manufactured the ~188KB bare stub behind all 3 vector_db kills on
  the dev machine. New guard `search_docs.open_chroma_or_refuse` + stdlib read-only
  probes (`chroma_store_doc_count`, boot-side `mcp_server._vector_db_ro_doc_count`,
  mirroring `fetch_vector_db`'s contract) now front the server boot, `TDDocSearch`, the
  user-store read paths (`retrieval_stack`, `_open_user_collection(create=False)` — the
  latter also no longer mkdirs on read), and the four eval CLI probes; creators
  (ingest/reembed/user-store commit) keep creating. Guard test pins "opening a
  missing/empty store RAISES and creates NO file". New own-content fixture
  `quotefont.tox.dir` carries the real-TD shapes the old fixtures omitted (escaped
  quotes, multi-word quoted page, marker tail, expression-mode `.parm` override — board
  CM2), and `tests/engine/test_real_palette_parse.py` re-proves A1–A4 against the real
  TD 2025.32820 palette on machines that have it (skips elsewhere; nothing from the
  palette is committed).
- **Agent-eval W7 re-bless** (v0.2.1 precondition B; defect-remediation map ticket 01):
  the committed `eval/agent_eval/baseline.json` now carries the **18-tool** offline
  identity (`register_component`, PR #37), clearing the Lane R `--compare` / nightly
  kb-full refusal on `tool_inventory_hash` 17→18. Partial n=5 recapture (MERGES with
  the prior baseline per PR #44) of **s05/s09/s10** (re-sampled + re-blessed, the
  documented W7 command) and **s19–s21** (stats-only — their PR #37-era 18-tool traces
  and the queued `review/` registration ledger are left intact; the rider only owes
  them the baseline numbers gate membership is earned from). The other **11** scenarios
  are reused verbatim, with the reuse + identity drift disclosed in
  `_provenance.partial_recapture_model-20260717-232224`. All 30 model trials PASS,
  spend **$7.14**; **gate set 7→11** (s09 promoted 0.6→5/5; s19/s20/s21 earned at n/n).
  `scenario_set_version` 1.0.0→1.1.0. New **`user_store`** hard-identity field
  (decision ⑥): `"absent"` for a hermetic (pinned-empty) run, else a content sha —
  a dirty user store now refuses `--compare` instead of silently measuring KB ∪
  user-store under a KB-only identity (`eval/agent_eval/tests/test_user_store_identity.py`).
  Also folds in the Δ6c sanctioned-reuse README note; the stale s18 `_provenance`
  sentence was already corrected upstream (PR #42).
- **CI test-hardening** (2026-07-16 integrity-audit backlog + owner's P19 directive):
  collection floors raised to measured actuals (hermetic 93→431, engine-kb 195→581 —
  frozen since W3b while the suites quadrupled; docs/CI.md's tables were staler still at
  87/185); the two orphaned suites now run in lanes (`tests/test_feedback_spine.py` →
  `tests/unit/` so the PR lanes collect its 38 tests structurally; `tests/retrieval_user`
  — the W7 server round-trip coverage that ran in NO lane while the 40-defect W7 cluster
  shipped — is now a hard kb-full gate with pass floor 12); the `requires_kb` automark
  narrowed to `server`/`probe` (the live fixtures import no KB artifacts); P19's live-CRUD
  branch is explicit opt-in (`TD_ACCEPT_LIVE=1`) and runs in a throwaway uuid-named
  sandbox container with teardown in `finally` — a reachable :9981 is no longer treated
  as consent to mutate the open project.
- **Single-source hygiene bundle** (architecture-review candidate 9, owner-directed): four
  facts that had to agree in N places, previously held together by comments, now have seams
  or enforcement tests. (1) **Root resolution**: `mcp_server.py` and `config/__init__.py`
  import `REPO_ROOT`/`KB_ROOT` from `paths.py` instead of re-deriving them with private
  `parents[N]` walks (the `param_name_resolver` `parents[3]` bug's failure shape); drift
  pinned KB-free in `tests/engine/test_root_resolution.py` (runtime equality for config,
  AST guard + layout assertion for the server; `TD_BUILDER_ROOT` is now read in exactly one
  place among the server root resolvers — mcp_server/config; two pre-existing readers
  remain in `feedback.py`/`server_instructions.py`, tracked for a follow-up). (2) **Auth constants**: the `TD_API_TOKEN`/`TD_API_TOKEN_FILE` + default-token-path
  mirror across `td_live_client.py` and td-webserver `utils/auth.py` is now test-enforced
  (`tests/unit/test_live_auth_unit.py`). (3) **Validation stack**: the
  `OperatorRegistry → FormatConverter → ValidationPipeline` trio, previously copy-pasted at
  five sites, is constructed only by the new engine seam
  `MCP/engine/api/validate.py::build_validation_stack()` (light-deps import and
  KB-`FileNotFoundError` propagation pinned in `tests/engine/test_validation_stack_seam.py`).
  (4) **Eval identity**: CI Lane R now runs `--compare` against the committed baseline
  (advisory; the refusal machinery previously never executed in CI), and the identity block
  gains a soft-warn tier — `engine_code_hash` warns (never refuses) when engine code drifted
  since the baseline, closing the `server_version` blind spot — plus an informational,
  never-compared `git_sha` (`eval/agent_eval/tests/test_identity_tiers.py`).

### Fixed
- **`python_class` backfilled from the census; 24 wrong values repaired**
  (board GT5). 164 of 663 KB operators carried no `python_class`, 73 of them
  POPs — never a fact about TouchDesigner, since every one of those operators
  HAS a class. It was a mirror artifact: the KB harvested class names from
  offline-help **class pages**, and that mirror ships under half the pages it
  references (1,442 `*_Class` names referenced, 656 shipped; 104 of the missing
  are POP classes). Nulls **164 → 14**. All 14 remaining are fossils — a *subset*
  of the 23, not an identity: the other 9 fossils keep the value the wiki parse
  gave them (mostly plausible, like `fontSOP_Class`, plus debris like
  `'Dependency Class'` on Build a List COMP). The 14 stay null because a
  non-creatable operator has no class to derive; the 9 are left alone because
  this backfill only fills nulls and W7c retires all 23 anyway. The 24 populated-but-wrong values were arbitrated by **instantiating
  each operator in live TouchDesigner** and reading `type(n).__name__` — all 24
  returned `type(n).__name__ == OPType == n.OPType` with the family matching.
  That method mattered: for `Alembic In POP` the offline-help page title
  `alembicPOP Class` **contradicts** the live class `alembicinPOP`, so
  documentation would have talked us into keeping the wrong value. The rest were
  wiki-parse debris (`'send MIDI messages'`, `'points'`, `'Par'`,
  `'<code>.sendOSC()</code>'`, `PanelCOMP_Class` on a DAT). Overwrites are
  allowlist-gated, so a future operator whose class genuinely diverges from its
  OPType is **reported, not clobbered**. NOTE `KB/operators.json` is generated
  and untracked, so this ships a source-side derivation; it reaches the artifact
  at W7c's rebuild.
- **The ground truth had two copies and CI read a different one than you did**
  (board GT1 follow-on). `eval/ground_truth/operator_types.json` is tracked, but
  every local default resolved a byte-identical untracked twin in the main-tree
  corpus while CI passed the tracked file explicitly. They agreed only by being
  identical — regenerating either would have made local eval runs and CI grade
  against different ground truth with nothing red. Every resolver now prefers the
  tracked file via `paths.operator_types_path()`, including `kb_build/common.py`,
  a reader nobody had flagged and the one that feeds create-token resolution.
  `params/` and `tox_expanded/` still resolve from the corpus (they are live-TD
  captures, ~31 MB); the trap where `tool_coverage.py` derived
  `params_dir = gt_types.parent/"params"` is closed, since that would now point
  at a directory which does not exist.
- **Fabricated operators removed from the agent-facing expertise YAML**
  (board GT1 follow-on; prompt-side, unchunked, so no re-embed). Dropped 7
  invented POP entries from `Agents/expertise/td_operators.yaml` (the
  `python_class: ''` giveaway) and deleted the `particle_system` design pattern
  from `td_network_patterns.yaml`, whose **four** operator types and container do
  not exist — it shipped a guaranteed-to-fail network at `confidence: 0.8`. Not
  repaired: inventing a replacement repeats the original sin. The new
  creatability test then caught four more wrong tokens in unrelated patterns, so
  **5** design patterns were unbuildable rather than 1; those are repaired as
  spellings of operators that do exist (`geoCOMP` → `geometryCOMP`,
  `choptosopSOP` → `choptoSOP`, `sliderCHOP`/`buttonCHOP` →
  `sliderCOMP`/`buttonCOMP`).
- **The build gate could not run its own Track C, and blended a stale track into a fresh
  verdict** (board ND4/ND5/ND6, found during v0.2.1 release-prep). Three eval-side fixes,
  no product surface: (1) `gate_common.py` imports the repo-root `paths` module lazily
  inside `operator_types_json()`; Track A never reaches that line, so only
  `track_c_smoke.py` died on `ModuleNotFoundError: No module named 'paths'` — and because
  the build gate runs in **no CI lane**, nothing caught it. The repo root is now on
  `sys.path` for every gate entry point. (2) `build_gate.py` merges Track A (offline) with
  Track B (live-in-TD), which are produced by separate runs that can be weeks apart; the
  verdict now **stamps each track's mtime and age** and flags any track not from this run,
  so a stale capture can no longer masquerade as fresh. (3) Stale `graphrag.json`
  references removed — it was retired in the v0.2.0 KB redesign, but the build-gate README
  still told you to hardlink it, and that same instruction told you to create a `vector_db`
  **directory junction**, which is the mechanism that has twice destroyed a real KB.
- **A partial `--capture-baseline` destroyed the scenarios it did not sweep** (PR #44,
  board B1). `capture_baseline` overwrote the whole baseline with only the swept
  subset, so the documented 3-scenario re-bless command would have silently dropped
  11 of 14 records — including their `_provenance`. It now **merges**: non-swept
  records are reused verbatim, sets are recomputed, `_provenance` is carried forward
  with a `partial_recapture` disclosure and identity drift, and `checkpoint.py` warns
  before stomping. The same PR stopped `guidance_hash` from false-refusing the replay
  lane's `--compare` on any `guidance.md` edit (`run_agent_eval.py`), which would
  otherwise have compounded every re-bless.
- **`eval/agent_eval` documented the validation pipeline as 5 stages; it has 7**
  (board ND1). Re-verified at fix time — `MCP/engine/validation/pipeline.py`
  appends 7. Three different numbers were in circulation, so the sweep is
  deliberately not uniform: four present-tense "5-stage" claims and
  `baseline.json`'s "current main runs 6 stages" are corrected to 7, while
  `identity.py`'s and `README.md`'s "s01-s09 on a 4-stage pipeline, s10-s14 on a
  6-stage one" are **left as history** and annotated — rewriting them to 7 would
  replace one false statement with another. The pipeline's `2.5`/`3.5` stage
  labels are why the count keeps being under-read. `mcp_server.py:1600` still
  says 5-stage and is left for W4, whose slot that file is.
- **User-store embedding-regime rewrite landmine** (ultra-audit A8/AN1 + board BM1;
  `kb_build/user_components.py`, remediation map ticket 04): `ingest_incremental`
  stamped the *current* KB regime into the store manifest unconditionally while
  re-upserting only the current call's components. After an embedding-regime change
  (a model re-pin, a normalize/query_prefix flip — the eventual KB re-embed), a single
  incremental re-commit would silently rewrite the manifest to the new regime and flip
  the boot guard (`retrieval_stack.py`'s three-field health check) from REFUSED back to
  ACCEPTED while every un-recommitted component kept **stale-regime vectors** — a store
  that reports healthy and returns geometrically wrong neighbours, invisible to every
  downstream check. **A8 fix (refuse-hard):** ingest now refuses a regime change
  *before any embed or write* — manifest byte-unchanged, zero upserts — with a message
  naming the runnable remedy. A regime change is authorised **only** for an explicit
  reindex (`allow_regime_change=True`) **and** only when the store holds zero vectors
  (the flag is independently verified against the store, never merely trusted); regime
  change is exclusively `reindex_all`'s job. `commit_specs` pre-checks under the lock so
  a refused commit never leaves the registry ahead of the store. **AN1:** `remove_component`
  now resolves the manifest regime all-or-nothing (preserve when complete, else the current
  regime as a unit) instead of pairing the stored `model_id` with a hardcoded
  `normalize=False`/`query_prefix=""` — no more synthesised mixed regime. **BM1:**
  `reindex_all` and `remove_component` — previously reachable only by hand-written Python
  importing a `kb_build` internal — now have a runnable surface via
  `kb_build/register_user_component.py --reindex-all` / `--remove NAME`, so the guard's
  refusal names a command that actually exists (and there is finally a supported
  un-register path). Red-first coverage: hermetic guard/AN1/CLI units
  (`tests/unit/test_regime_guard.py`) + end-to-end "silent-heal is dead" / authorised-reindex
  / remove-parity in the kb-full lane (`tests/retrieval_user/test_user_store.py`).
- **W2 Truth Surfaces — instruction-channel counts, labels, and paths regrounded**
  (defect-remediation map ticket 11). The numbers, labels, and paths the model reads
  now match reality: (1) the stale **`673` operator count** replaced with the **live-verified
  truth**, re-measured against TouchDesigner **099.2025.32820**'s own `families[]` registry:
  TD has **647** creatable operators (CHOP 165 · TOP 146 · SOP 112 · DAT 71 · COMP 40 ·
  MAT 13 · POP 100), and the KB documents **640** of them. `KB/operators.json`'s 663 entries
  are *not* a TD count — the set carries **23 fossils** (retired/renamed names such as
  `CUDA TOP`, `SVG TOP`, `Font SOP`, `Web DAT`, `Band EQ CHOP`) and is **missing 7** real ops
  (`textPOP`, `tracePOP`, `triangulatePOP`, `alembicoutPOP`, `tcpipDAT`, `freedinCHOP`,
  `stypeinCHOP`), so `663 − 23 + 7 = 647`. Instruction surfaces (the two `td_designer`
  prompts, the `td-builder-howto` and `td_network_analysis` SKILLs, root `README.md`,
  `DEMO_WALKTHROUGH.md`) now quote **647/640**; `eval/` internals keep **663** but say
  "KB entries", since that is the array the coverage code actually enumerates. The full
  census + fossil/hole lists are recorded in `eval/ground_truth/README.md`; reconciling the
  KB's *content* stays W3 Census Lock. The on-disk `metadata.total_operators: 673` is an
  untracked generated artifact whose writers already emit `len(operators)`, so a KB rebuild
  self-corrects it (no code change). (2) `eval/ground_truth/operator_types.json`
  relabeled honestly as a **wiki scrape with synthesized `td_create` tokens** — including
  5 never-real "phantom" POPs (Source/Attractor/Drag/Collision/Kill) — **not** a
  "live-TD capture", in its README and `eval/predicates.py`. (3) The `td_validate`
  pipeline's **"5-stage" name corrected to its real 7 stages** (adds `grounding` and
  `component-source`) across ~10 prompts/docs/CLI. (4) `MCP/README.md`'s offline
  enumeration now names all **18** tools (`register_component` was missing). (5) The
  retired standalone `tox_builder/builder.py` references updated to the current
  `MCP/server_core/meta_agentic/execution/tox_builder.py` in `docs/TOE_FORMAT_LEARNINGS.md`
  and two `Agents/expertise/*.yaml` files; the phantom `glsl_swarm.tox`
  `reference_implementation` dropped. (6) The dead `eval/build_gate/operator_ground_truth/`
  path claim corrected to the real untracked corpus at `New KB build/Resources/`, and
  `TD_USER_PALETTE_DIR` documented in `Config/SETTINGS.md`.
- **Acceptance probe blind to the live client's error strings**
  (`tests/measure/probe.py`): `"TD Error: …"`, `"TD Error (401): …"`, `"Failed: …"` and
  `"Failed to get X: …"` all scored `ok=True`, so `assert r.ok` was toothless against
  them. The classifier now flags those prefixes; the fix immediately exposed P17 passing
  vacuously against a TD project lacking `/project1/out1` (now an explicit skip), and
  `test_live_auth.py`'s docstring no longer documents the 401-blindness as current fact.
- **Truncated KB downloads now say so** (`scripts/fetch_vector_db.py`): the zip size is
  checked against the manifest's `size_mb` before hashing, so a partial download reports
  "truncated/partial download — delete and retry" instead of a SHA256 mismatch that reads
  as tampering (bit us twice on 2026-07-16, and again — caught by the new check — during
  this change's verification).
- **Empty-vector-store skip trap** (`tests/retrieval_user/test_user_store.py`): the module
  gate probes the `td_unified` collection's doc count (same read-only sqlite probe as
  `scripts/check_deps.py`) instead of `vector_db/` dir existence — a present-but-empty
  store (the chromadb create-on-open stub trap) now skips with an accurate reason instead
  of erroring inside the fixtures, and trips the kb-full pass floor instead of vanishing.
- **`live_server` fixture masked import regressions as skips** (`tests/conftest.py`): only
  a missing third-party dependency skips now; a first-party module failing to import, or
  any other load error, fails loudly (matching the offline `server` fixture's posture).
- **Stale tool-count comments** in `MCP/live_server.py` ("21 tools") and
  `MCP/live_client/td_live_client.py` (section headers 7/12/13): actual is 22 = 8
  visual-feedback + 14 CRUD/session.
- **Nightly kb-full lane restored** (`.github/workflows/kb-full.yml`, `eval/agent_eval/tests/test_scorer.py`):
  the three artifact-collapse scorer self-tests now self-skip on TD-free machines (hosted runners have no
  `toecollapse`, so the scorer step failed on every scheduled run since 2026-07-05 and silently suppressed
  Lane R — the replay gate, including its `--compare`, never executed on the schedule); Lane R now runs
  under `if: ${{ !cancelled() }}` so a red scorer step can never suppress it again.
- **Offline builder no longer re-stubs hand-edited shader/script files on rebuild**
  (`toe_builder_bridge._write_docked_dats`): when a design authors no content for a docked
  file-backed DAT, an existing `shaders/*.glsl` (or `scripts/`/`tables/` file) is preserved
  instead of being overwritten with the stub — syncfile-authored operator edits survive a
  rebuild. A design that does carry `shader`/`content` still wins (design is source of truth).
  Regression tests: `tests/engine/test_builder_shader_field.py` (rebuild-preserve + design-wins).
- **GLSL TOP accepts the `content` field alias** for its pixel shader (previously only the
  POP/compute path took the alias; a TOP authored under `content` silently shipped the stub
  while the build reported SUCCESS).
- **GLSL TOP accepts dict-form `uniforms`** (`{"uScale": 1}`) like the POP path; previously it
  crashed the build with `AttributeError: 'str' object has no attribute 'get'`
  (`_build_glsl_parm`) after passing `td_validate`. Both forms now work on both families.
  Regression test: `tests/engine/test_builder_uniforms.py::test_glsltop_uniforms_dict_form`.
- **Missing-family type fallback warns loudly** (`logger.warning`, not just verbose log) when an
  ungrounded op type with no `family` defaults to `TOP:*` — the silent path behind the GAPS
  BUG-1 base-COMP symptom.
- **`Agents/td_network_analysis` skill wired in**: added the YAML frontmatter
  (`name: td-network-analysis`) that skill-aware clients need to register it — advertised in the
  docs since 0.1.1 but previously not loadable — plus a content-accuracy pass (POPs corrected to
  Point Operators with real operator names, completed `expand_toe_file` summary schema, real
  cross-skill integrations instead of nonexistent ones).
- Removed the skill's three orphaned `examples/` files (pre-`expand_toe_file` manual-parsing
  workflow, unverified benchmark figures); the worked example inside `SKILL.md` remains.

### Security
- **Load-time integrity check for KB pickles** (`MCP/server_core/kb_integrity.py`): the server no
  longer unpickles whatever sits in `KB/`. Both runtime unpicklers (`lexical_index/bm25.pkl`,
  `knowledge_graph_enhanced.gpickle`) hash the exact bytes before `pickle.loads` and require a match
  against `KB/kb_receipt.json` or the pinned `artifact_sha256` map now committed in
  `scripts/vector_db_release.json`. Non-matching or unreceipted files are **refused** and the server
  degrades loudly instead of loading them: BM25 refused → dense-only retrieval; graph refused →
  graph features off. This is defense-in-depth against a KB **corrupted through the distribution
  path** — a bad/substituted download (caught at fetch time by the zip sha256) or a poisoned build
  cache (caught here at load time, the cache being a separate trust domain from the committed pins).
  It is **not** protection against a local adversary who can already write `KB/` (they could forge
  the receipt too). `fetch_vector_db.py` pin-checks the extracted artifacts and writes the receipt;
  `kb_build`/`reembed`/`build_bm25`/`rebuild_graph` receipt their outputs; a new
  `scripts/receipt_kb.py` blesses (`--check` audits, `--print-pins` pins) an existing KB.
  `TD_BUILDER_TRUST_KB=1` bypasses verification with a loud warning (maintainer iteration only).
  **Upgrade note:** a KB fetched before this change verifies via the committed pins automatically;
  a KB you built yourself needs one `python scripts/receipt_kb.py` run.

### Removed
- **Dead-weight sweep 2026-07** (11 audited items; manifests in `quarantine/README.md` →
  `deadweight_2026_07/`). Quarantined: the broken upstream OpenAPI codegen pair
  (`genHandlers.js` + mustache template — `generated_handlers.py` is hand-maintained, and the
  four comments describing it as live codegen are reworded), the superseded Track-D grounding
  prototype (ending the `GroundingValidator` name collision; `build_gate` no longer generates a
  stale "Deferred" claim for the validator that shipped in W3a / PR #13), the never-wired
  `lossless_writer.py` (manifest carries its `.parm`-quoting revival hazard), and the
  never-referenced `lossless_v2.schema.json` (accurate at quarantine time; wire-in revisit noted).
  Deleted in place: the orphaned `execute_tool_for_agent` shadow dispatcher (absence pinned), the
  provably-broken legacy `HybridGraphRAG` server fallback — a broken `unified_search` import now
  fails loudly, while `hybrid_search.py` itself stays as the eval harness's frozen A/B baseline —
  the dead-on-arrival `build()` wrappers in `kb_build`, the `Agents/experts/__init__.py` duplicate
  roster (single owner: `AVAILABLE_EXPERTS` in `mcp_server.py`), a leaked absolute worktree path in
  `rebuild_graph.py`, and the `ControllerManager`/`ModuleFactory` ceremony in the TD-side webserver
  script (collapsed to a direct controller call; disk-delivered, no `.tox` rebuild — live TD picks
  it up after the install tree fast-forwards and the webserver DAT reloads).
  `MCP/server_core/search/__init__.py` is reduced to a package marker, and the
  `docs/KNOWN_ISSUES.md` "connect in or remove" trio entry is resolved. Revived:
  `td_validate_expanded` is now launchable (`Tools/offline Builder tools/td_validate_expanded.py`)
  — it audits an expanded `.toe/.tox.dir` against its `.toc`, the integrity check the lossless
  parser silently swallows — with a README row and smoke test.

## 0.2.0 — knowledge-base redesign + hybrid retrieval

A ground-up rebuild of the knowledge base and its search stack. The MCP tool surface is unchanged;
this release is about retrieval quality, build correctness, and a leaner, fully-offline bundle.

### Changed
- **KB rebuilt from condensed pointer chunks:** the vector store went from ~34,350 docs to **6,447**
  condensed chunks that hydrate from `operators.json` + Resources at query time (~110 MB → ~41 MB
  store). `operators.json` was **re-grounded against live TouchDesigner** (correct `.n` build tokens +
  parameter coverage).
- **Hybrid retrieval stack** (`MCP/server_core/search/retrieval_stack.py`): dense (`all-MiniLM-L6-v2`)
  + BM25 → RRF(k=60) → operator-aware router → cross-encoder rerank → calibrated score-floor + dedup.
- **Bundle is now offline end-to-end:** the cross-encoder reranker ships inside the bundle
  (`KB/models/ms-marco-MiniLM-L-6-v2/`), so first-run search needs no network/model download.
- `scripts/check_deps.py` now verifies the Phase-2 artifacts (`lexical_index/bm25.pkl`, the bundled
  reranker) instead of the removed `graphrag.json`.
- Version bumped to **0.2.0** (`pyproject.toml`, `SERVER_VERSION`, acceptance test).

### Added
- `KB/lexical_index/bm25.pkl` — BM25 lexical index for hybrid retrieval.
- `KB/models/ms-marco-MiniLM-L-6-v2/` — bundled cross-encoder reranker.
- `KB/sources.lock.json` — build provenance (pinned source revisions).
- `kb_build/` pipeline (condensed-chunk ingest + Phase-2 artifact builders) and an `eval/` harness
  (search-ranking, coverage, and build-correctness gates).

### Removed
- `KB/graphrag.json` (~58 MB): its chunks now live as condensed pointer chunks in `vector_db/`.

### Fixed
- **Build-correctness gate:** the KB now provably builds valid TouchDesigner (token-exact operator
  build tokens + parameter maps), fixing 64 wrong `.n` tokens and dropped parameters in the core builder.

### Verified
- Search-ranking, coverage, and build-correctness eval tiers green; offline-built `.tox` imports
  validated in live TouchDesigner.

## 0.1.1 — key-free, consolidated, two-server release

A large consolidation/refactor of the 0.1.0 alpha into a clean, key-free public release.

### Changed
- **Two MCP servers** instead of one: `td-builder` (offline, **16 key-free tools**) and
  `td-builder-live` (**19 live-TD tools**). Splitting the live tools out keeps offline sessions from
  carrying ~19 unused tool schemas in context.
- **Six-folder layout:** `MCP/` (`server.py` + `live_server.py` + `server_core/` + `engine/` +
  `live_client/` + `td-webserver/`), `KB/`, `Agents/` (experts/expertise/skills — the server reads
  them here), `Config/`, `LLM/Pre-Prompts/`, `Tools/`. (`unified_system` → `MCP/engine`;
  `META_AGENTIC_TOOL` → `MCP/server_core`.)
- **KB search is local-only / key-free:** forced `EMBEDDING_PROVIDER=local` (`all-MiniLM-L6-v2`,
  matching the shipped vector store). This also **fixes a latent bug** where the `voyage` default
  would dimension-mismatch the local store and break search.
- `fetch_vector_db.py` now downloads over **public HTTPS** (no `gh` CLI / GitHub account needed).
- All shipping paths resolve via `__file__` / `TD_BUILDER_ROOT` — the folder is relocatable.

### Removed
- The **V0–V6 Python multi-agent strategy runner** (never reachable via MCP) and everything that only
  served it (13 execution modules, `compaction`/`concurrency`/`history`/`meta` self-improvement infra,
  `creative_expert` + `cg_expert`).
- **All external-API surface:** `spawn_engineer` / `spawn_expert` / `td_compact_expertise` tools, the
  `AgentWithTools` class, the `anthropic` dependency, and the cloud embedding-provider options
  (Voyage/OpenAI/Cohere). `mcp_server.py` shrank ~2230 → ~1750 lines.
- The legacy `td-mcp/` server, the `core/` stub, the `kb_pipeline/` build tool, all dev scripts,
  internal reports/`CLAUDE.md` files, `.bak`s, the benchmark test suite, and `MODES.md` (only one
  mode — key-free — remains).

### Fixed
- `find_operator_examples` no longer crashes when called with `operator_name` (now accepts both
  `operator`/`operator_name`).
- `find_parameter_usage` no longer crashes when `parameter_name` is omitted.

### Added
- `expand_toe_file` tool — expand a `.toe`/`.tox` (via `toeexpand`) and parse it offline to a
  node/connection **summary** (non-default params with value + mode) or the **full** lossless JSON;
  powers the `td_network_analysis` skill.
- `scripts/check_deps.py` — verifies Python version, runtime packages, and KB presence.
- Authored docs throughout: per-folder READMEs, `Tools/TOOLS.md`, `Config/SETTINGS.md`,
  `LLM/Pre-Prompts`, the two-server client-config template.

### Verified
- 22-check acceptance + smoke gate green from the release folder *and* from a relocated copy.
- Two servers load 16 (offline) + 19 (live) tools; live tools validated against TouchDesigner
  099.2025 (WebServer DAT on :9981).

### Known limitations
- BASIC-mode `.toe` building emits parameter-format warnings (LOSSLESS round-trip is solid).
- `td_build_project(palette=…)` is a known-broken path (deferred).
- C++/shared-memory `wiki_supplemental` guides deferred to V0.2.
