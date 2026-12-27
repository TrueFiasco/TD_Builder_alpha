# Changelog

## Unreleased

### Changed
- **An operator without a family inside a component takes the family of its wires, and both
  tools say it and list it** (ticket 257, from ticket 175's hunt of the offline path for
  silent losses: R109, R05, R162; the owner's ruling of 24 December 2026). At the top level
  such an operator is refused, as before. Inside a component the builder guessed a family
  (its table of words, then the component's name: `audio` in it made a CHOP, else a TOP) and
  nobody was told: `noise`, `null`, `out` in a row became a Noise TOP, a Null CHOP and an Out
  TOP, refused since pull request 305 for wires between a TOP and a CHOP the design never
  asked for; `text` became an empty Text DAT; `comp` fed by two TOPs was a Composite CHOP in
  a component called `audio_visuals`. Below the top level a guess is never refused now:
  - A type word the KB has in one family only is that operator wherever the builder's guess
    was none: `timer` in a Base COMP was the Timer TOP, which does not exist, and is the
    Timer CHOP; `speed`, `abletonlink`, `interpolate` the same; `button`, `slider`, `window`
    the COMPs. Never a type TouchDesigner retired (ticket 278). `core/op_types.py`
    (`stated_family`, `families_of`, `families_to_choose`, `is_operator`).
  - A word several families have (`null`, `noise`, `text`, `in`) is built as a DAT when its
    word has one and the design gives it a DAT's own text or rows (`content`, `text`,
    `script`: no other family holds them), else as (a) the family of the operator at the
    other end of one of its wires, else (b) of the operator listed just before it in the
    same list, else (c) the builder's guess as before, where the component's name still
    decides (`audio` in it makes a CHOP). One operator is decided at
    a time, the strongest reason first, and each one decided counts for the next: in
    `noise`, `null`, `out` the first is the builder's TOP and the two after it take it
    through their wires, all three wired. The rule is `core/family_guess.py`, a step of the
    one reading of a design (`design.read`, pull request 258), so `td_validate` and both
    builds read the same family.
  - A wire that family cannot keep (it joins two families, or reaches an input the operator
    does not have) is left out of what both tools read and write, where both refused the
    design, and said.
  - Both tools warn in one sentence at every depth (`td_validate`: `FAMILY_GUESSED`; the
    build: `warnings`): the family built and what it came from, the operators it is and is
    not connected to and why, and the exact form to write, e.g. `'null' names no family, and
    there is a CHOP, TOP or COMP of that name: it is built as TOP:null, the family of
    'fx/noise1', which feeds it. ... Write the type with its family: "type": "TOP:null".`
  - Both answers list every guessed operator with the family taken, in `families_guessed`:
    `count`, the first twenty by their path below the root (`"fx/null1": "TOP:null"`), and
    `not_listed` when there are more, each with its warning; the build's `warnings` hold
    the whole list. The command-line `td_validate.py --json` gives the same list.
  - A `containers` entry that lists operators inside it is the component of its word when
    the KB has one (`"type": "null"` there is the Null COMP holding them, where it was a
    Null CHOP with them below it); one whose word no component has (`"noise"`) is refused
    then, as pull request 258 refuses it. One with nothing inside it is built as before, and
    said.
  - The `td_validate` and `td_build_project` descriptions, the how-to skill, its offline
    page and the build pages of `td_designer`, `network_builder` and `ui_expert` say: give
    `family` (or the type as `FAMILY:type`) for every operator.
  - Tests: `tests/engine/test_inner_operator_family.py` (KB-free) and
    `test_inner_operator_family_both_tools.py` (both tools, the KB). One line of
    `test_type_name_gets_the_kb_token.py` and the `timer` rows of
    `test_build_tool_type_check.py` move where the old token was no operator.

## 0.3.0

The first release that covers TouchDesigner 2025.33550, and a beta: what has been run and what has
not is in [docs/WHAT_IS_TESTED.md](docs/WHAT_IS_TESTED.md). This section is the short form. First
what you will notice and what to do, then every change in one line. The full text of each, with the
measurements behind it, is in
[the changelog as it stood before it was shortened](https://github.com/TrueFiasco/TD_Builder_alpha/blob/ebfe198f61eb3f821c0c97bc11886724069f605d/CHANGELOG.md).
Ticket numbers refer to the maintainers' own list.

### After updating

1. Close the AI app and run `python scripts/fetch_vector_db.py`. A 0.3.0 server beside the 0.2.2
   knowledge base says "incompatible". The download is 287 MiB (109 before).
2. Swap the webserver component in your projects for the new
   `MCP/td-webserver/mcp_webserver_base.tox` (MCP API 1.28.0;
   [how](MCP/td-webserver/README.md), "Updating"). The live client works with an older one and says
   what that one lacks, where it can tell. **If you had set an address on the Web Server DAT inside
   a component older than 1.27.0, type it into the new component's Local Address parameter.** Left
   empty, as it comes, the bridge listens on every network interface, guarded by the token, unless
   the local-only lock is on.
3. Install the skills again: `py -3.11 scripts/install_skills.py install`, then start a new session.

### What you will notice

- **The knowledge base covers TouchDesigner 2025.33550** (ticket 06; release `kb-v0.3.0`): all 655
  operators, with parameter names, menus and starting values measured in that build (674 entries, 19
  of them retired names), and 7,950 text chunks (6,549 before).
  - Menus the computer fills (fonts, cameras, sensors, screen sources) carry no list: what they
    offer depends on the computer.
  - On the search questions of the last release the right answer is among the first five as often as
    before (93 %), and MRR, which rates how high the first right answer stands, went from 0.83 to
    0.85. How-to nDCG@10 fell from 0.72 to 0.67. Its rule counts a page as right by the words in
    it, and this knowledge base holds more such pages: of 12 that newly count, 11 only share a
    word with the question.
  - So the results were also judged: two AI models graded them without knowing which knowledge
    base they came from, for 60 how-to questions and 144 others. By a rule fixed before the first
    search this one is not worse on any kind of question. It is better where it holds new recipes
    and for parameters late on a long page, and about equal elsewhere. Small costs: a long guide
    cut into finer pieces is graded a little lower, and a later part of a parameter page can stand
    above its first part.
  - The download brings both search models in a second form (ONNX) and a vector for each parameter.
    Nothing in 0.3.0 reads those: the files ship now, the code follows in 0.3.1.
- **A design is built whole, or you are told.** `td_validate` and `td_build_project` read a design by
  the same rules. What a build cannot write is refused by both, in the same sentence and before a
  file is written; what they can only suspect is a warning. Before, a build could drop a shader, a
  wire or the children of a component and answer SUCCESS (tickets 59, 78, 97, 153). Two gaps are
  known: a wrong menu word, and a made-up parameter name inside a component, still pass
  ([docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md)).
- **A shader, script or table is in the built file and beside it.** The DAT holds its text and is
  linked to a file next to the project, so the project opens without the files, and an edit of a
  file shows in TouchDesigner (ticket 336). Details below.
- **The live edit tools check menu values** (ticket 108). A label, another letter case or an old word
  becomes the menu's own word; one that fits nothing is not written, and the answer lists the words
  that do.
- **Live edits check themselves.** After each edit the answer names the errors and warnings that are
  new since then, or says that there are none. Each edit is one step in Edit > Undo, so Ctrl+Z takes
  back any single thing the agent did (ticket 222).
- **Your work is harder to lose.** `save_td_project(mode="increment")` saves to the next numbered
  file without a dialog. A script that would close or replace a project over unsaved work is held
  back, and so is a save that would open a window (tickets 195, 326).
- **New live tools:** `wire_td_node` connects or disconnects one input, `get_cook_performance` ranks
  operators by their cook time, and the component's Follow Agent switch lets the network editor show
  what the agent works on. `create_td_node` takes a position and starting parameters.
- **The bridge can be closed to other machines:** set `TD_BUILDER_LIVE_LOCAL_ONLY=1` in
  TouchDesigner's environment. It is open to the network by default, guarded by the token.
- **Answers fit.** Tools stay under 24 KB and say how to get the rest. Exact lookups answer as soon
  as the graph has loaded, a few seconds after the start.
- **The skills are shorter and complete:** `td-builder-howto` is a core with a file for each task, a
  script installs and checks it, and a client that cannot load skills gets the same files through
  `get_expert_prompt(skill_file=...)`.

### If you have designs or scripts from 0.2.1

- **DATs are embedded and linked** (ticket 336). In every `.toe` and `.tox`, a shader, script or
  table DAT that the builder makes, and a Text, Table or Execute DAT with a `"file"`, holds its text
  and is linked to its file by relative path with sync on. A helper DAT with only its default text
  gets no file.
  - **Where the file is there it wins over the text inside, also when it is older or empty.**
    Without it the DAT shows the warning "File not found for sync", no error.
  - `files_needed` in the answer lists the files. `"standalone": true` in the design gives one file
    and no links; `"standalone": false` links as before, and now has the text inside too.
  - The files of a `.tox` go beside the project that loads it, under `shaders/<component>/`. Copy
    them there before you load it.
  - `"sync": false` on a DAT stops the link. A file the design does not name is never read; one
    edited by hand is left in place and named in `warnings`.
- **The DAT of a shader stage nobody uses is left out** (ticket 337): a GLSL TOP with a pixel shader
  has no `<op>_compute`. The answer names it in `left_out`. If the mode is switched later in
  TouchDesigner, or a script outside the design needs the DAT, write `"keep_helpers": true` on the
  operator, on a component around it or on the design.
- **A Geometry COMP is built with its render flag on**, and an operator starts with the flags and
  the values a new one has in TouchDesigner: a Camera COMP at `tz` 5, a Render TOP at 1280 x 720
  (tickets 101, 212). A value the design gives always wins.
- **`"resolution"` on a TOP sets its size.** It was ignored behind an input (ticket 214).
- **A text is an expression only when Python can read all of it.** `"Trust me. It works"` stays a
  text (ticket 259). `{"expr": "..."}` always is one, and `{"raw": X}` writes X unchecked.
- **Designs that lost something are now refused.** The usual reasons: a wire between two families, to
  an operator that is not there or into an input that does not exist; a nested operator without a
  type; a value object no build reads; a design under a key nothing reads; one name for two
  different operators.
- **A project name is a file name.** `shows/clock` is refused: give the folder as `output_dir`
  (ticket 271). A rebuild keeps a copy of every file it did not write itself, under `Backup/`.
- **`hybrid_search` answers in a short form.** `compact=false` gives the parameter records it used
  to hold (ticket 324).
- **The command line builds what the tool builds** (`Tools/offline Builder tools/td_build.py`): the
  same design, the same refusals, the same files (ticket 111).
- **`get_td_class_details` gives a class's own members**; other modes give the inherited ones.
- **The skill folder `td_network_analysis` is now `td-network-analysis`** (ticket 22).

### Every change: designs and checks

What a design may say, and what is refused:

- A build no longer leaves a part of the design out and answers SUCCESS (ticket 78).
- A design `td_validate` calls valid is built whole, or both tools refuse it in the same sentence
  before a file is written (ticket 97).
- One reader for a design: children under `operators`, `network.operators`, `children` or
  `"parent"`, and parameters under `params`, `parameters` or `expressions`, mean the same everywhere
  (ticket 59).
- Both tools give one answer for a component's wires, a conversion operator's first wire, the
  operator count and `table_data` (ticket 88).
- Five last differences between `td_validate` and the build are gone, a wire to an operator that
  does not exist among them (ticket 153).
- Both tools give one answer to four more kinds of wire at a component, such as a component wired
  into itself (ticket 170).
- A value may be given as `{"raw": X}`: X is written as it is, and the answer names it as unchecked
  (ticket 105).
- A plain text is an expression only when Python reads all of it; numbers take `math.pi` and `1/20`
  too (ticket 259).
- `td_validate` reads a parameter value the way the build does (ticket 166).
- A value object says no more than a build reads (ticket 253).
- `null` and short lists get one answer from both tools; they used to end the build or write the
  word `None` (ticket 207).
- Four more kinds of value that were written as something else are read right or refused (ticket
  213).
- A value the build has no place for is not lost without a word (ticket 242).
- A design inside a wrapper object is read whole by both tools, or refused by both (ticket 151).
- A key at the top of a design that nothing reads is named, with the key that was probably meant
  (ticket 164).
- `td_build_project` refuses an empty design with the operators beside it (ticket 215).
- A component keeps its children however its type is spelled (ticket 74).
- A type written as TouchDesigner's own type name is built as that operator (ticket 87).
- `td_build_project` judges an operator type as `td_validate` does (ticket 84).
- Every operator a build writes has its type judged, nested ones too; `"flags"` that is no object is
  refused (tickets 143 and 145).
- The TCP/IP DAT is taken by the word the tools advise, `"tcp/ip"`.
- `noiseTOP` and the like are valid types.
- A type TouchDesigner retired is named, with what replaced it (ticket 278).
- A node without a name gets its own sentence, and a word such as `level` is known with its family
  beside it (ticket 215).
- A name that starts with a digit is taken by both tools (ticket 240).
- A custom parameter a design declares arrives with its menu, its limits and its value, or the
  design is refused (ticket 258).
- Every way of writing a parameter reaches the file.
- A parameter given in two spellings gets one answer (ticket 211).
- A parameter named in another letter case keeps the design's value (ticket 156).
- A parameter label nobody knows is left out and named.
- A word or a label for a parameter leads to one the operator has; if none fits, the value is left
  out and the answer says so (tickets 261 and 273).
- An old parameter name leads to the current one.
- A list goes to the fields the operator has: `"lag": [0.05, 0.6]`, `"fontcolor"`, `"pivot"`,
  `"diff"` and many more used to be lost (tickets 254 and 245).
- A value given under a name that stands for several parameters is no longer lost (ticket 248).
- An operator that turns in one plane gets its one angle from `"rotate": [0, 0, 45]` (ticket 291).
- A TOP that is given a size gets that size (ticket 214).
- Rows in `table_data` that are text or `null` are named for what they are (ticket 215).
- A position never breaks a build.
- A script reaches the callbacks DAT whichever text field it is written in, or the answer names the
  field that works (ticket 270).
- A text given to an OSC Out or UDP Out DAT is refused, with what works (ticket 296).
- A shader gets the text and the numbers its design gives: uniforms, their expressions and the
  shader's DAT follow one rule (tickets 268, 272 and 276).
- A component's extension is written as the text it is (ticket 246).
- Parameters that would start at an older build's value, because a built file names build
  2025.31760, are written with today's default (seven, and two new in 2025.33550) (ticket 100).
- An operator starts with the flags a new one has; a Geometry COMP renders, and one that would draw
  nothing is named (ticket 212).
- A parameter a design leaves out starts where a new operator starts (ticket 101).
- A Button, Slider, Field, Table, Animation or Time COMP that will be built empty is named, with
  what works instead (ticket 249).
- An FBX, glTF In or USD COMP is said to be empty until its Import is pulsed (ticket 317).
- An Annotate COMP gets the size the design gives it, and the answer says what a build of it loses
  (ticket 282).
- Both tools say when a value belongs to one computer, such as a network address, a font or a device
  (ticket 325).
- An operator named in a parameter that finds nothing there is named (ticket 219).
- A value for a parameter that TouchDesigner has switched off is named with its switch (ticket 220).
- What only TouchDesigner can make is not said to be missing (ticket 290).
- The build looks once more at the parameter lines it has written, and names those TouchDesigner
  cannot use (ticket 247).
- A refusal's advice works when it is followed word by word (ticket 251).
- `multiply` and `difference` stay what they are; they were written as words the menu does not have
  (ticket 320).
- A Button or Slider COMP keeps its own `clone` and `externaltox` (ticket 319).

### Every change: wires and components

- Every operator made for two families (SOP to CHOP, CHOP to TOP ...) takes its source from a wire
  (ticket 286).
- A wire to an input an operator does not have is refused.
- A wire's input number decides the input.
- A wire between two families is refused at every level (ticket 216).
- The parent wire between two components of a 3D scene is built (ticket 231).
- A wire with an end above its own level is refused (ticket 204).
- A wire into a conversion operator that has no input is refused (ticket 232).
- The build refuses a wire from a node that is not in the file (ticket 204).
- A wire of the `"parent"` form stays in its parent (ticket 235).
- One name in two parents is two operators, in the `"parent"` form too (ticket 217).
- A `"parent"` the `.tox` build cannot follow is refused (ticket 241).
- A `"parent"` written from the root of the file finds its component, and one that goes up is
  refused with advice a build can follow (ticket 97).
- The wires of the `"parent"` form of a `.tox` get one answer (ticket 204).
- A wire is written for the operators of its own level only (ticket 173).
- The root in front of a name makes no second wire (ticket 205).
- `td_validate` no longer rejects wires that touch a container.
- The offline builder now writes wires into components the design defines.
- `td_validate` understands components: one with `palette` or `external_tox` needs no type, and its
  wires are checked.
- `c/out1` stays `c/out1` when a parameter fills the component `c` (ticket 236).
- A conversion operator reads a component above it (ticket 216).
- A conversion operator wired from a component reads that component (ticket 168).
- An empty source parameter of a conversion operator does not count as set, and a wire that is no
  source is refused (ticket 174).
- A conversion operator's check knows what a palette component gives out (ticket 238).
- Both tools say which In op of a component a wire's number reached (ticket 277).
- `td_validate` names a palette name nobody registered at every depth, as the build does (ticket
  217).
- `td_validate` judges the wires of a palette component inside another component (ticket 203).
- Values given to a component that is loaded from a file, and that TouchDesigner then drops, are
  named by both tools (tickets 264 and 267).
- The same rule holds for a component that names its file in its own parameter (ticket 264).
- A registered component whose file has changed since, or is gone, is said by both tools (ticket
  267).
- A `palette` or `external_tox` that is no text is refused in one sentence at every level (ticket
  290).
- Custom parameters of a component are written the way TouchDesigner writes them.
- A Line POP's points take the colour set on its attribute (ticket 163).
- The points of a Line, Point or Primitive POP and the layers of a Layer Mix TOP arrive.

### Every change: files a build writes and reads

- A built DAT holds its text and is linked to its file, both (ticket 336).
- A build leaves out the DAT of a shader stage nobody uses (ticket 337).
- Docked DATs are placed by one rule, live and in a build: the shader that runs first, hidden ones
  last, none on its own operator (ticket 337; MCP API 1.28.0).
- Every operator gets the helper DATs TouchDesigner gives it, of the right kind (ticket 280).
- A built Script POP and glTF In COMP come with their callbacks DAT (ticket 103).
- A design's own helper DAT is linked wherever it stands in the list (ticket 160).
- An operator that is no DAT is never linked as a helper (ticket 167).
- A link to a design's own helper DAT holds when it is set by its label (ticket 172).
- The answer names the files a design's parameters name (`files_needed`) (ticket 128).
- The answer names every file that has to travel, and says where it did not look (ticket 269).
- A File In, Media File Info, MPCDI, Clip or File Out DAT keeps its `file` (ticket 154).
- A DAT that comes out empty is said, and a DAT's own `file` is never lost (ticket 237).
- A Table DAT takes its cells out of a `.csv` or `.tsv` as TouchDesigner does (ticket 265).
- Text files linked to a DAT are read as UTF-8.
- A text comes out of a built file as the design gave it, with its quotes, backslashes and white
  space (ticket 260).
- A built file that lacks a part is an error, not a SUCCESS (ticket 209).
- A project may have any name a file can have; the component inside gets a name TouchDesigner takes
  (ticket 209).
- A build keeps every file it did not make, and a project's name is the name of a file (ticket 271).
- A rebuild no longer replaces a person's work without a copy, and bad GLSL `uniforms` are refused.
- A DAT never takes the place of the file that is built (tickets 295 and 300).
- A linked build no longer takes another project's shader file, and a failed build changes none
  (ticket 208).
- A rebuild into a OneDrive folder works (ticket 71).
- The build says what it wrote differently (`adjusted`).
- The offline command line builds with the build `td_build_project` runs (ticket 111).
- The offline command line says what it really did (ticket 185).
- `td_convert` converts a design whole or refuses it (ticket 186).
- A design `td_convert` gives back builds the same files (ticket 239).
- A canonical file that says more than a builder design can is refused, not flattened (ticket 293).
- `expand_toe_file` says when only a part of a file was read (ticket 228).
- `expand_toe_file` says what its answer leaves out (ticket 252).
- The summary of `expand_toe_file` says whether a parameter runs on its value, an expression, an
  export or a binding (ticket 134).
- A design without positions comes out readable, with room for the helper DATs (ticket 19).
- `td_validate` and the build name operators that would overlap (ticket 17).
- The layout reads a node's type and level the way the build does (ticket 65).
- `td_validate` says where each error and warning is, inside components too (ticket 144).
- A finding about a wire names the place where the design holds that wire (ticket 157).
- `td_validate` stops a very long list of findings at the answer budget, and its command line says
  where too (ticket 150).
- `td_validate` always gives a reason for an invalid design (ticket 206).
- `td_validate.py --json` answers with JSON for a design that is refused before its checks too
  (ticket 181).
- A long answer for a design that cannot be read stops at the answer budget and says so (ticket
  169).
- `td_validate` lists its messages in one order (ticket 162).
- A failed call to the offline server is marked as failed (`isError: true`).
- A stray `print` can no longer break the connection.
- TouchDesigner's pack and unpack tools open no terminal window (ticket 178).
- A build opens its new files side by side, which is faster on Windows (ticket 178).
- A build asks the disk half as often (ticket 178).

### Every change: the live tools and the bridge

- `wire_td_node` connects or disconnects one input of a node, a component at either end included
  (ticket 39; MCP API 1.12.0).
- `get_cook_performance` ranks operators by their own cook time (ticket 40; MCP API 1.13.0).
- The Follow Agent switch, off by default, lets the open network editor show what the agent changes
  (ticket 50; MCP API 1.13.0).
- The live edit tools check for new errors themselves.
- The check after a live edit always says what it found (ticket 222).
- An edit's answer says what TouchDesigner does not: whether the shaders that a script changed
  compile, a wire that was not made, an expression that lost its operator (ticket 227;
  MCP API 1.25.0).
- `execute_python_script` says where TouchDesigner's Python differs from what one remembers (ticket
  223).
- `save_td_project(mode="increment")` saves unsaved work without a dialog.
- `create_td_node` takes a position and places the node with its docked DATs.
- `create_td_node` refuses a name that is taken (ticket 10; MCP API 1.10.0).
- `capture_top_output` returns the size asked for.
- `capture_op_viewer` honours the size asked for when the operator is a TOP.
- `capture_top_output` takes a whole number or `"original"`, like `capture_op_viewer`;
  `"256"`/`"512"`/`"1024"` still work and anything else is refused with a sentence saying what is
  accepted.
- `get_td_class_details` answers with a class's own members by default.
- SOP captures report their bounds.
- Each live edit is one undo step in TouchDesigner.
- A lock that makes the live bridge answer this machine only.
- The component has a Local Address parameter of its own (tickets 218 and 321; MCP API 1.27.0).
- With the local-only lock on, the bridge answers only while it listens on this computer's own
  address (ticket 321; MCP API 1.27.0).
- Before a call goes out with the token, the live client looks who is on the port (ticket 321). On
  Windows a TouchDesigner that runs under another account or as administrator may need
  `TD_BUILDER_LIVE_ANY_ACCOUNT=1` in the client's environment ([MCP/COMM_LAYER.md](MCP/COMM_LAYER.md)).
- The live tools never send the bridge token through a proxy (ticket 182).
- A caller without the token reads no name of a folder, a user or a project (ticket 200;
  MCP API 1.26.0).
- The bridge's own nodes are closed to every method that changes them (ticket 201; MCP API 1.22.0).
- The node tools cannot delete or change the webserver component they talk through.
- Read-only mode works in the component on its own (ticket 196; MCP API 1.26.0).
- The live client reads a token file in the encodings people save it in, and names one it cannot use
  (ticket 198).
- TouchDesigner reads the same token files, and never writes over one that is there (ticket 198;
  MCP API 1.22.0).
- Two TouchDesigners that start together on an empty token file use one token (ticket 198;
  MCP API 1.23.0).
- A stored value that cannot be saved is found before the save (ticket 230; MCP API 1.24.0).
- A script does not close or replace a project over unsaved work unknowingly (ticket 195;
  MCP API 1.26.0).
- A script that loads another project over unsaved work waits for a save (ticket 326;
  MCP API 1.27.0).
- `get_td_info` says that a change the project makes by itself does not show in "unsaved changes"
  (tickets 321 and 326).
- "Unsaved changes" of a live project is no longer always "yes" (ticket 195).
- With two TouchDesigners open, `get_td_info` says which project answers (ticket 318).
- Checkpoints and restore copies say and do what one expects (ticket 201; MCP API 1.22.0).
- A script's `project.save` is checked against the file TouchDesigner really writes, and refused
  where a window would open (ticket 64; MCP API 1.15.0).
- The save guard reads functions, branches and loops in order (ticket 184; MCP API 1.21.0).
- The save guard does not hold TouchDesigner up (ticket 221; MCP API 1.22.0).
- The save guard keeps every folder the project can be in, and `get_glsl_status` reads the shader
  stage in use (ticket 135; MCP API 1.18.0).
- A failed Python callback is listed once by the error tools, with its DAT and its whole traceback
  (MCP API 1.7.0).
- The error tools answer for the project, count what TouchDesigner's own interface adds, and keep
  the lines of one error together (MCP API 1.6.0).
- A failed live call is marked as an error, and an argument name a tool does not know is refused
  with the nearest one.
- A live tool that gets no answer says why: busy, a dialog, minimized, cooking off or closed (ticket
  09).
- Live tools name the reason when TouchDesigner did not answer.
- A script's result that holds operators or nested values comes back as what it is.
- A script that outlives the wait is collected, not run again (MCP API 1.14.0).
- Script answers fit the 24 KB budget.
- MCP API 1.11.0: `create_td_node` takes `parameters`; `get_td_node_parameters` shows what drives a
  bound or exported one; a request over 8 MiB is refused (tickets 36, 09, 12, 13).
- MCP API 1.16.0: a GLSL operator is OK only when its shader compiled, cooking stays on above the
  component, and a result that cannot be read is an answer (ticket 79).
- MCP API 1.17.0: the live edit tools refuse and repair menu values (ticket 108).
- MCP API 1.19.0: a GLSL COMP that does not compile is an error in the error tools, with the
  compiler's lines (ticket 165).
- MCP API 1.20.0: reading a script's result always ends, a path names exactly one node, and
  passwords are not shown (tickets 189 to 193, 197 and 218).
- An edit of a shader that a GLSL TOP does not run is not reported as a pass (ticket 183).
- A GLSL POP output attribute that does not exist is named (ticket 16; MCP API 1.10.0).
- The numbers of a CHOP are those of all its samples, and a capture has upper limits (ticket 199;
  MCP API 1.22.0).
- A numbered save writes exactly the number asked (ticket 15; MCP API 1.10.0).
- Smaller faults of the live tools: a name TouchDesigner cannot take is refused with one that works,
  and others (ticket 68; MCP API 1.15.0).
- An edit that fails half-way is named and recorded (ticket 194; MCP API 1.22.0).
- An edit's answer names the node, and says when another project is open (ticket 201;
  MCP API 1.22.0).
- The undo step and `get_mutation_status` name an edit alike, and a refused wire says what
  TouchDesigner kept (tickets 58 and 62; MCP API 1.13.1).
- Requests and files the component cannot use are named (ticket 201; MCP API 1.22.0).
- A script of more than 1,000 lines is not read for what it changes (ticket 195; MCP API 1.27.0).
- A live edit that would delete an expression is not sent (tickets 190 and 194).
- Four more live reads keep the answer limit (tickets 199 and 201).
- One reader for errors, warnings, shader failures and failed callbacks, asked by all the error
  tools (ticket 61; MCP API 1.15.0).
- The webserver component works as one `.tox`, with no folder beside it.
- The shipped component carries the code of its commit, and a test holds the two together
  (MCP API 1.5.0).
- Every live tool call answers about 0.4 s sooner.
- The Web Server DAT keeps TouchDesigner's default TLS version, 1.2.

### Every change: search and the knowledge base

- `hybrid_search` answers in a short form by default (ticket 324).
- A parameter page that repeats on several operators is shown once (ticket 324).
- The search starts about 3 s sooner (ticket 324).
- Entries for concepts and palette components rank below the operators and pages they speak of
  (ticket 86).
- Semantic search is about twice as fast.
- Exact KB lookups no longer wait for the search warm-up.
- The knowledge base keeps loading while the client is quiet.
- `hybrid_search` explains the operators of its best hits.
- A search answer no longer swells with a large example.
- A search finds the same at every start (ticket 06).
- A search no longer leaves out chunks that lie nearest to the question (ticket 06).
- The server says which knowledge base is really there, and what to do when it does not match
  (ticket 313).
- `fetch_vector_db.py` updates a KB from an older release.
- Default answers fit a 24 KB budget, and say how to get the rest.
- Lookups fit the answer budget and say each thing once.
- Lookups take any spelling of an operator, answer short, and say why they are empty.
- An operator's correct name leads to that operator, however it is written.
- `get_parameter_detail` offers the nearest real names when a parameter is not found.
- `get_parameter_detail` answers for the parameter that was asked (ticket 141).
- A guide page no longer hides the operator a name stands for (ticket 85).
- Lookups answer for Python classes and other data the file already held (ticket 224).
- `get_operator_info` and `get_parameter_detail` show an operator's successor, hard limits, and the
  members of a group.
- The lookup answers say what a new operator starts with (ticket 127).
- The KB says which parameters take a file or a folder (ticket 139).
- The knowledge base's guide pages reach the agent (ticket 56).
- The knowledge base says what a new operator starts with, where that is not the declared default
  (ticket 101).
- 25 declared defaults are the ones TouchDesigner has today (ticket 158).
- Between the releases knowledge base 0.2.2 was published, for TouchDesigner 2025.33070
  (`kb-v0.2.2`); 0.3.0 replaces it.
- The menu lists were compared with TouchDesigner's own: 73 were corrected, and a test guards them
  (tickets 12, 95).
- Facts checked in a running TouchDesigner are now operator notes, parameter notes and recipes that
  a search finds (tickets 05, 42 to 47, 57, 94).
- The build of the knowledge base stops on inputs that are missing, out of date or changed, instead
  of building a poorer one (tickets 53, 66, 125).
- A built knowledge base holds no menu value of the computer it was built on, and
  `kb_build/scan_this_computer.py` checks a finished one.
- The guides and wiki pages are split instead of cut, so all of their text is found (tickets 56, 73,
  89).

### Every change: skills and guidance

- The how-to skill is a short core with files beside it, so that it survives a context compaction
  (ticket 112).
- Every file of the how-to skill is one read away from its core (ticket 113).
- A client that cannot load skills gets the how-to skill's files from the offline server (ticket
  307).
- `td-network-analysis` is a short skill with one job: explaining a `.toe` or `.tox` that the agent
  did not build (ticket 22).
- `scripts/install_skills.py` installs, checks and removes the skills (ticket 23).
- The skill installer handles a skill that grew from one file into a folder (ticket 115).
- The skill installer stays inside the skill folders it manages (ticket 69).
- The how-to skill has a file for panels and palette components (ticket 121).
- The how-to skill says why a POP or a material renders nothing (ticket 119).
- The how-to skill has a small GLSL TOP shader to start from (ticket 155).
- Both skills warn of four things that can lose a user's work (ticket 188).
- How to build is chosen by the job: offline, with a live script, or with the node tools (ticket
  16).
- The skill names the expert prompts and when to fetch each (ticket 20).
- The how-to skill says when the GLSL and the Python expert are worth fetching (ticket 148).
- Expert prompts send a design to another expert only where the skill does (ticket 152).
- Every expert receives each expertise file it lists, whole (ticket 130).
- The experts receive the list of known problems, corrected and shortened.
- Every design the guidance prints builds as printed (ticket 262).
- The experts' texts give a menu's value as the menu's word, not as a number (ticket 223).
- The guidance says where a name in a parameter leads (ticket 234).
- The guidance's control panels set `align`, so their widgets no longer lie on one another (ticket
  316).
- Guidance that the knowledge base or the builder contradicts is corrected.
- Guidance was corrected from checks on a running TouchDesigner 2025.33070.
- A uniform that no page assigns is no longer said to read 0 (ticket 302).
- Teaching files no longer name operators that do not exist.
- The always-on rule on shader errors holds for every GLSL operator (ticket 29).
- Work on files alone is sent to a shell script, not to TouchDesigner (ticket 70).
- More was corrected or added where a check in TouchDesigner 2025.33550 or 2025.33070 showed the
  guidance to be wrong or silent: extensions, custom parameters, GLSL POPs, feedback, uniforms,
  instancing, panels (tickets 05, 26, 27, 29, 46, 54, 57, 94, 120, 122, 126, 132, 138, 146, 155,
  288).

### Every change: registered components

- Registering a component can no longer destroy another one or leave a half-written registration.
- `register_component` takes the whole file name, refuses a name that is taken, and records
  expressions as such.
- A registered component's defaults are reported as what they are.
- A registered component's on/off switches keep their saved values (ticket 75).
- A registered component's buttons, headers and text fields are no longer numbers (ticket 81).
- A bound parameter of a registered component reports its expression once (ticket 90).
- A parameter of a registered component that sits at its constant reports the constant (ticket 124).

### Every change: documents, tests and the project itself

- The quick start works as typed, and says where to report a problem (tickets 314 and 315).
- A setup page for Claude Code (`docs/SETUP/claude-code.md`).
- What is tested, and what is not: operating systems, Python, TouchDesigner builds, clients and
  kinds of project, each line from CI, the tests or a dated record.
- `docs/RELEASING.md`: a written list for cutting a release (ticket 322).
- `scripts/ticket_board.py` writes one page with every ticket of the maintainers.
- A lint checks the skills on every pull request (ticket 21).
- `mcp` is pinned below 2.
- `pytest` is pinned below 9.2.
- The setup and status pages were brought up to the code (tickets 63, 117, 129, 140).
- The agent eval gives each trial a clean environment and no settings of the user, says when it
  compared nothing, and records which files of a skill were read (tickets 67, 80, 116, 123, 136).
- The search tests, the agent eval's own tests and the skill lint run on pull requests (tickets 21,
  27, 67, 114, 147).
- Each live tool, each rule on wires, names and types, and what an older component lacks is written
  in one place that both sides ask (tickets 59, 60, 96, 104).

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
