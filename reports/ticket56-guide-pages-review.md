# Ticket 56: guide pages for the agent (review, stubs, delivery)

23 December 2026, branch `claude/t56-guide-text-32f7d8`. Follows the count in
[ticket56-guide-text-count.md](ticket56-guide-text-count.md).

The owner's ruling, relayed on 23 December: "they should be an option to return the whole thing
but stub by default."

**What is now true.** `get_operator_info` reads the KB's 713 guide pages, so no 19th tool was
needed. These are the 711 records of the `concepts` list of `KB/operators.json`, with one record
replaced by its markdown guide, plus the 3 GLSL guides in `KB/wiki_supplemental/`.

- **Default answer.** A page name gives a short answer:
  - the page's stub;
  - whether the page is useful for building networks, and when to read it;
  - its outline, with the size of each section;
  - the exact calls for one section, or for the whole page in parts.
- **Search hits.** A `hybrid_search` hit on a page shows the same stub. In place of the dead
  `[hydrate: …]` pointer, it carries a `read` field with the real call.
- **Where the stubs live.** The stubs are a tracked build input, `KB/guide_stubs.json`, keyed by
  page file. Each entry holds:
  - the stub, `use` and `when`;
  - `source`, the raw file the stub was written about, with its sha256. 683 of the 714 entries
    have one; the other 31 keep only the hash of the parsed text (section 2);
  - the sha256 of the parsed page text the stub was written from.
- **Hashes never reach the agent.** A stub is served whatever the hashes say, and the answer
  never mentions them. `scripts/check_guide_stubs.py` is where a person sees a stub written
  from older text.
- **Today's KB.** Every page with text has a stub that fits it, and no stub is from older text.

## 1. What the model sees

| Default answer | Bytes |
|---|---:|
| `Extensions` | 1,622 |
| The largest page by text, `Write a GLSL Material` (63,624 characters, 42 sections) | 2,900 |
| The largest default answer, `Tscript Commands` | 3,052 |
| A clash name, `Particle`: the operator answer with `guide_page` | 3,162 |
| `guide:Particle`, the page | 795 |
| A miss, `Extensoins`: the not-found answer, with `guide_suggestions` | 447 |

`guide_suggestions` lists at most 3 names (`Extensions` for that miss).

### `get_operator_info(operator_name="Extensions")`: 1,622 bytes

```json
{"found": true, "page": "Extensions", "use": "useful", "when": "writing or debugging a Python extension class on a COMP", "stub": "Python extensions for COMPs: Component Editor, Extension Object, Name and Re-Init Extensions parameters, promotion of capitalized members, the ext and extensions members, ownerComp, createProperty from TDFunctions, StorageManager, dependable values, onInitTD, extensionsReady, onDestroyTD, and a ColorExt walkthrough. Read when adding methods or persistent state to a custom component.", "size": "16,419 characters in 17 section(s)", "outline": ["1. Contents (180 chars)", "2. Using The Component Editor To Create An Extension (730 chars)", "3. Extension Parameters (1,903 chars)", "4. Importing Modules (166 chars)", "5. Python Attributes (584 chars)", "6. Python Properties (1,153 chars)", "7. Storage Manager (808 chars)", "8. Extension Functions (976 chars)", "9. Promoting Extensions (392 chars)", "10. The ext Member (914 chars)", "11. The extensions Member (501 chars)", "12. Gotcha: \"Cannot use an extension during its initialization\" and other init timing issues - Solution: extensionsReady and onInitTD (356 chars)", "13. Gotcha: extensions staying in memory - Solution: onDestroyTD (1,319 chars)", "14. Step 1: Create The ColorExt Extension (508 chars)", "15. Step 2: Write The ColorExt Extension (2,407 chars)", "16. Step 3: Using ColorExt (1,582 chars)", "17. Wrapping Up (1,940 chars)"], "read": {"one_section": "get_operator_info(operator_name='guide:Extensions', section=N)", "whole_page": "get_operator_info(operator_name='guide:Extensions', compact=False) (one answer)"}}
```

### A clash name: `Particle`

`Particle` is both an operator name and a page name. The operator wins, as before.

- **`get_operator_info(operator_name="Particle")`: 3,162 bytes.** This is the Particle SOP
  answer as before, plus one field: `"guide_page": "A guide page is also named 'Particle':
  get_operator_info(operator_name='guide:Particle')"`.
- **`get_operator_info(operator_name="guide:Particle")`: 795 bytes.** The answer:

```json
{"found": true, "page": "Particle", "use": "useful", "when": "choosing between SOP particles and GPU particles via TOPs and instancing", "stub": "Particle systems as a SOP primitive with per-particle attributes, made with the Particle SOP or Convert SOP, and the GPU route: one pixel per particle in TOPs (Math TOP, Slope TOP, Point File In TOP, Feedback TOP, Limit TOP, Reorder TOP) instanced through a Geometry COMP. Also names Point Sprite MAT and Palette particlesGPU examples. Read when planning a particle effect.", "size": "2,099 characters in 1 section(s)", "outline": ["1. Main Content (2,099 chars)"], "read": {"one_section": "get_operator_info(operator_name='guide:Particle', section=N)", "whole_page": "get_operator_info(operator_name='guide:Particle', compact=False) (one answer)"}}
```

### Rules for names

- **Operator first.** A name an operator answers gives the operator answer.
  - If that name is also a page with text, the answer carries `guide_page`. 45 names do: `Particle`, `JSON`, `Kinect`, `Window` and the rest.
- **The page, where no operator is documented.** A page with text answers when the lookup has no documentation:
  - when no operator answers the name;
  - when the lookup returns an empty record for a name the knowledge graph knows only from example networks. 36 names did, for example `CHOP`, `OSC`, `MIDI` and `Ableton`. Before this change they returned "No documentation in the knowledge base"; the page answers them now.
- **`guide:<page>`** always reads the page, in any letter case.
- **Palette pages answer to their own names.** 131 pages are stored under the name `COMP`. Each now answers to `Palette:<name>` and to the bare component name, so `lister` gives `Palette:lister`.
- **Markdown guides replace stored records.** A markdown guide takes the place of a stored record with the same name. This affects `Write a GLSL Material`.
- **Misses.** A miss lists close page names in `guide_suggestions`.
- **Pages with no text.** Redirect and empty pages are never pointed to.

### Sizes on today's KB

| What | Bytes |
|---|---|
| Default answer, 713 pages | min 436, median 812, max 3,052 (`Tscript Commands`) |
| Outline | capped at 40 entries. `Tscript Expressions` has 304 sections; the first part of the whole page names them all |
| Whole page | one answer for 703 pages; 2 to 6 parts for the 10 longest. Every part is under 24 KB (max 22,913), and the parts join to the page |
| One section | one answer, or parts cut at line ends when it is over 12 KB. The largest section (43,874 characters) comes in 4 parts |

## 2. The stubs

### Criterion

A good stub:

- says what the page covers;
- has a sentence starting "Read when …";
- names the key items the page holds, spelled as on the page (classes, members, parameters, callbacks, operators, files);
- is 200 to 450 characters long;
- is in own words, with no run of 8 or more words shared with the page;
- names nothing the page lacks.

A page that is not useful gets a minimal stub of 80 to 200 characters.

### The existing stubs

The existing stubs are the one-line search definitions from the 2025 Haiku pass, which saw the
first 1,500 characters of each page. I sampled 20 of them, and none met the criterion:

- none says when to read the page;
- 2 or 3 name key items;
- 6 are the same generic "COMP" sentence on palette pages.

158 pages had no stub at all (first counted as 159). So every page got a new one.

### Who wrote them

| Written by | Pages |
|---|---:|
| Sonnet subagents (14 batches of 19 to 77 pages, about 160 KB of page text each) | 664 |
| Copied from a page with the same text (noted in the entry) | 22 |
| Redirect pages, by rule ("kept neither text nor target", with the operator or page to read instead) | 17 |
| Legacy and wiki-system pages, written by hand (Tscript ×4, Release Notes, Talk:Extensions, MediaWiki:common.js) | 7 |
| Empty pages, by rule | 3 |
| The stored `Write a GLSL Material` record: the markdown guide's stub, with a note | 1 |
| **all** | **714** |

The subagents ran under the owner's Claude subscription through the Agent tool with the Sonnet
model. No API key was used, and no script called a model.

**Cost.** 14 subagents in total, run in parallel. Each took 36 to 85 seconds; together they used
about 1.82 million subagent tokens. No other subagent ran: I reviewed the classes, the docked
texts and the guides by rule and by hand (sections 4 to 6).

### Checks

- **`scripts/check_guide_stubs.py`, run over all 714 stubs before each commit.** It fails when:
  - a stub, `when` line or note shares a run of 8 words with its page (case and punctuation
    ignored);
  - any string in the file looks like a network address, an e-mail or web address, a user
    folder, or a value TouchDesigner fills from the machine (`kb_build/machine_menus.py`,
    pull request 103's rule).

  It also lists pages with no stub, and stubs whose source has changed. The KB tests run the same
  copy check (`test_no_stub_shares_a_run_of_eight_words_with_its_page`). The hermetic tests run the
  data check on the tracked file.

  On 23 December it found 0 copied runs, 0 data shapes, 0 pages without a stub and 0 stubs from
  older text. PR 103's own guard (`test_no_tracked_data_file_lists_machine_values`) covers every
  tracked JSON file, this one included, and passes.
- **Ten stubs reworded by hand on 23 December.**
  - Two named a multicast range and an any-address listener.
  - Three named an `rtmp://` or `srt://` address form or a default install path under `C:\`.
  - Five named people (book authors, component contributors).

  None was this machine's data, but an agent needs none of it. The capitalised word pairs of
  every stub were also read by hand for other person names; there are none.
- **Automated checks on all 664.**
  - Every page is covered, with no extra or duplicate entry.
  - Page names match.
  - `use` takes one of the three values.
  - Lengths: 207 to 450 characters (median 378) for useful and situational pages.
  - Every useful and situational stub has its "Read when" sentence.
  - No stub shares a run of 8 words with its page.
  - Every identifier a stub names was checked against its page. Seventeen are not on the page, and all 17 were checked by hand: they are component names taken from the page title, or real sibling pages the stub points to. None is invented.
- **By hand.** I read 25 stubs, picked at random, against their pages. All 25 were accurate.
- **Rewritten after the checks:** 1 (`Palette:treeLister` had no "Read when" sentence).

## 3. Review table

`KB/guide_stubs.json` holds every page's `use` and `when`; the tables below sum them up.

- **useful:** helps design, build, script, wire or debug networks.
- **situational:** only with a particular device, protocol, operating system, integration or deployment.
- **not useful:** UI for a human, licensing, installation, release history, Tscript, talk pages, empty category lists, video lists.

| Kind | Pages | Useful | Situational | Not useful |
|---|---:|---:|---:|---:|
| guide or concept page | 474 | 222 | 123 | 129 |
| palette component page | 187 | 97 | 79 | 11 |
| category index | 28 | 1 | 0 | 27 |
| redirect | 17 | 0 | 0 | 17 |
| empty | 3 | 0 | 0 | 3 |
| authoring guide (markdown) | 3 | 3 | 0 | 0 |
| wiki talk or system page | 2 | 0 | 0 | 2 |
| **all** | **714** | **323** | **202** | **189** |

Pages marked not useful keep their minimal stub, and nothing is deleted. `Release Notes` is
situational rather than not useful because of its known-issues list. The page names in each
group are listed in [section 9](#9-page-names-by-use).

## 4. Python classes (`classes` in `KB/operators.json`, 592 records)

No offline tool returns these records whole. Their members do reach search, one line per member,
as `td_python` hits such as `OP_Class.cook`. The live tool `get_td_class_details` reads them from
a running TouchDesigner.

**502 operator classes.** All are useful when scripting that operator in Python. 193 of them add
no member beyond their family class and the `OP` class.

| Family | Classes | Nothing beyond the family and OP classes | Own members in all |
|---|---:|---:|---:|
| CHOP | 154 | 143 | 89 |
| TOP | 127 | 10 | 139 |
| SOP | 87 | 0 | 189 |
| DAT | 60 | 2 | 116 |
| COMP | 38 | 6 | 281 |
| MAT | 10 | 8 | 2 |
| POP | 26 | 24 | 2 |
| **all** | **502** | **193** | **818** |

**90 other classes.** 39 of them hold a description only, with no member or method stored.

| Use | Classes |
|---|---|
| useful (61) | absTime, App, Attribute, AttributeData, Attributes, Bezier, Bounds, Cell, Channel, CHOP, Color, COMP, Connector, DAT, Dependency, FileInfo, Group, IOPShortcut, ListAttribute, ListAttributes, MAT, Matrix, Mesh, MOD, OP, OPEXShortcut, OPShortcut, OPsShortcut, Page, Par, ParCollection, ParentShortcut, ParGroup, ParGroupCollection, ParGroupPulse, ParGroupUnit, Point, Points, Poly, POP, Position, Prim, Prims, Project, Quaternion, Run, Runs, Segment, Sequence, SequenceBlock, SequenceCollection, SOP, StorageManager, TDU, Timecode, TOP, Undo, Vector, Vertex, VFS, VFSFile |
| situational (22): physics, viewer, device, pane and system | Actors, ArcBall, Bodies, Body, Camera, CUDAMemory, CUDAMemoryShape, InputPoint, Monitor, Monitors, NetworkEditor, Pane, Panel, PanelValue, Panes, Peer, Preferences, ProgressiveUnload, ProgressiveUnloader, SysInfo, TextLine, UI |
| not useful (7): licensing and UI options | Colors, Dongle, DongleList, License, Licenses, Options, ProductEntry |

## 5. Docked-DAT texts (`KB/docked_dats.json`)

There are 89 texts on 73 operators. All are useful when the agent writes or edits that
operator's docked DAT: the callback signatures, the GLSL templates and the table layouts.

| Role | Texts |
|---|---:|
| callbacks | 51 |
| info | 11 |
| GLSL templates (compute, pixel, vertex, prim/vert/pt compute) | 12 |
| tables (mapping, routing, group, keys, rules, coefficients, dmxmap, list, blobs, filterdat) | 15 |

They reach the agent only inside `get_operator_info(compact=false)`, which for the List COMP is
a 73 KB answer.

## 6. The ten authoring guides

| Guide | Served whole by `get_operator_info` | In search |
|---|---|---|
| Write a GLSL TOP, Write GLSL POPs, Write a GLSL Material | yes, from the markdown file | sections cut at 1,200 characters |
| Write a CPlusPlus Plugin, Write a CUDA DLL | yes, from the stored record (`guide:Write a C++ Plugin` also works) | cut |
| Write a C++ CHOP, Write a C++ POP, Write a C++ TOP, Write a Shared Memory CHOP, Write a Shared Memory TOP | **no**: not in the `concepts` list | cut |

All ten are useful.

## 7. Found on the way (for ticket 73's parse)

- **Tooltip text in palette pages.** 111 palette pages have an "Operator Outputs" section, 89,456 characters in all. It holds the wiki's tooltip glossary text, not page content. In 3 of them it holds a fetch-error message from the wiki's server. The stubs ignore it; the whole page still carries it.
- **Pages whose stored text lost lists, code or values**, as the subagents reported:
  - Attribute, Automatic Key Installation, Blending;
  - CHOP Channel Page, CHOP Common Page, TOP Filter Common Page;
  - Convex and Concave Polygons, CPlusPlus TOP Upgrades;
  - NumPy, OpenCV, openFrameworks, OAK-D;
  - Optimized Python Expressions, Optimize Geometry for Rendering;
  - Panel Value, Phong Lighting Equation;
  - Pattern Expansion, Pattern Replacement, Pattern Matching Support;
  - Pixel Formats, Pipe;
  - Python Classes and Modules, Python Tips, Python vs Tscript Equivalents;
  - System Requirements, SOP and TOP (the "Sweet 16" lists), Units;
  - Why is My Render Black, the three "Working with … in Python" pages.
- **Near-duplicates:**
  - EXR and OpenEXR;
  - MIDI Device Mapper Dialog and MIDI Mapper Dialog;
  - Component Editor and Component Editor Dialog;
  - OP Create Dialog and OP Create Menu;
  - Performance Monitor and its dialog page;
  - Perfect Playback and Stuttered Playback.

## 8. What waits

**Done after ticket 73's merge: the build hook.** `kb_build/ingest_concepts.py` reads
`KB/guide_stubs.json` (and the lock names it). A page's entry takes its stub first, picked by
the server's own rule (`guide_pages.GuidePages.match`), and ends in the call that reads the page
in place of `[hydrate: operators.json#concepts]`; a term that is no page points nowhere. Ticket
05's notes stay. The server still rewrites hits of today's KB at answer time; a hit of a rebuilt
KB keeps the text the build wrote and its call becomes the `read` field.

**For the second KB build.**

- **Changed pages.** Ticket 73 changes the parse, so nearly every page's parsed text changes. The
  stubs' `source_sha256` is the hash of the raw file in the offline help folder the KB build reads
  (`kb_build/common.py` `WIKI_DOCS`), and a new parse leaves that file as it is. Only a changed raw
  file marks a stub as from older text. `scripts/check_guide_stubs.py` lists those stubs. They are
  still served, and the answer says nothing of it. The 31 entries with no source on this machine
  are judged by their parsed text instead, so the check will list them after ticket 73.
- **New pages.** A page new to the KB opens with its first words until it has a stub.
- **Renamed and renumbered records.** Today's records were parsed from an earlier copy of the
  offline help than the one the build now reads. That copy numbered its `index_NN.htm` files
  differently: today's `index_26.htm` is `index_27.htm` there. A file can also come to hold
  another page: in that copy `Palette-webSvg.htm` holds the Palette:SVG page. So a stub is used
  only for the page whose title it names, for every file. The lookup tries the stub under the
  page's own file, then a stub whose `source` is the record's file, then the one stub that names
  the page. A stub never lands on another page. A page whose title changed opens with its first
  words until a stub is written for the new title (`scripts/check_guide_stubs.py --strict`
  lists it).
- **The five missing authoring guides.** The C++ and Shared Memory guides are not in the
  `concepts` list today. They reach the agent only once the build stores them.

**Follow-ups, not built here:**

- **Class records.** Serve the class records the same way (`guide:Par`). That is 592 records,
  of which 193 operator classes add nothing to their family class.
- **Docked texts.** Give the docked texts an answer of their own size, instead of the 73 KB
  `compact=false` answer.

## 9. Page names by use

### Useful (323)

`3D Parenting`, `Absolute Time`, `Alpha-Test`, `Anisotropic Filtering`, `Apple ProRes`, `Attribute`, `Back-Face Culling`, `Binding`, `Blending`, `Bullet Dynamics`, `Bypass Flag`, `Callback`, `callbacksExt Extension`, `Category:Python`, `CHOP`, `CHOP Channel Page`, `CHOP Common Page`, `CHOP Export`, `CHOP Techniques`, `Color Space`, `Color Space (SRGB)`, `Color Space Workflows`, `Component`, `Component Editor Dialog`, `Component Editor Dialog (Component_Editor_Dialog)`, `Component Time`, `Compute Shader`, `Connector`, `Convex and Concave Polygons`, `Cook`, `Cooking Flag`, `Creating Audio with CHOPs`, `Cube Map`, `Custom Parameters`, `DAT`, `DAT Export`, `debug module`, `Debugging crashes triggered by GLSL errors`, `Deforming Geometry (Skinning)`, `Dependency`, `Depth-Test`, `depthProjection COMP`, `Dimension`, `Display Flag`, `Drag-and-Drop`, `Early Depth-Test`, `Edit Keyframes`, `Event`, `Experimental:Run Command Examples`, `Export`, `Export Flag`, `Expression`, `Extend Conditions`, `Extensions`, `FBX`, `File Metadata`, `File Types`, `Filter`, `Filter per Sample`, `First Things to Know about TouchDesigner`, `Flag`, `Folder`, `Force Field`, `Frame`, `Frame Rate`, `Generator`, `Geometry Detail`, `Getting started`, `Global OP Shortcut`, `GLSL`, `GPU`, `Group`, `Hap`, `Hierarchy`, `Immune`, `Immune Flag`, `Import`, `Initialize Start`, `Instance`, `Internal Operators`, `Internal Parameters`, `Interoperability`, `Introduction to Python Tutorial`, `JSON`, `Keyboard UI`, `Keyframe`, `Link`, `Lister Custom COMP Examples`, `Lock Flag`, `Logger`, `Mapping POP Attributes to Parameters`, `MAT`, `MAT Common Page`, `Material Design Icons`, `Matrix Parameters`, `Mesh`, `Metaball`, `MIDI`, `Mipmapping`, `More Things to Know about TouchDesigner`, `Movie Playback`, `moviePlaylist COMP`, `Multi-Camera Rendering`, `Network`, `Network Path`, `Network Utilities: Comments, Network Boxes, Annotates`, `Normal Mapping`, `Normals`, `NumPy`, `Object`, `Object COMP Xform Page`, `Object Component`, `OpenCV`, `OpenEXR`, `OpenEXR (OpenEXR)`, `Operator`, `Operator Family`, `Operator Language`, `Operator Shortcuts`, `Optimize`, `Optimize Geometry for Rendering`, `Optimized Python Expressions`, `Palette:arcBallCamera`, `Palette:arcBallCamera Ext`, `Palette:arcBallGeometry`, `Palette:arcBallGeometry Ext`, `Palette:audioAnalysis`, `Palette:autoMediaPlayer`, `Palette:blendModes`, `Palette:bloom`, `Palette:callbacksHelper`, `Palette:camera`, `Palette:cameraViewport`, `Palette:changeColor`, `Palette:changeToColor`, `Palette:checker`, `Palette:chromaKey`, `Palette:colorThreshold`, `Palette:compareComp`, `Palette:convolve`, `Palette:cornerPinPOP`, `Palette:cornerPinSOP`, `Palette:cornerPinSOP Ext`, `Palette:customAttributes`, `Palette:debugControl`, `Palette:dilate`, `Palette:feedback`, `Palette:feedbackEdge`, `Palette:gal`, `Palette:geoPanel`, `Palette:gestureCapture`, `Palette:graphPlot`, `Palette:hsvBlur`, `Palette:initializeStart`, `Palette:julia`, `Palette:lightTunnel`, `Palette:lister`, `Palette:logger`, `Palette:logger Ext`, `Palette:mandelbrot`, `Palette:materialDesignIcons`, `Palette:mesh`, `Palette:monochrome`, `Palette:motionSense`, `Palette:movieEngine`, `Palette:movieEngine Ext`, `Palette:moviePlayer`, `Palette:moviePlayer Ext`, `Palette:noise`, `Palette:opBrowser`, `Palette:operatorPath`, `Palette:opticalFlow`, `Palette:particlesGpu`, `Palette:pixelate`, `Palette:pixelRelocator`, `Palette:pointField`, `Palette:pointGenerator`, `Palette:pointillize`, `Palette:pointMerge`, `Palette:pointRender`, `Palette:pointRepack`, `Palette:pointWeight`, `Palette:popDialog`, `Palette:popDialog Ext`, `Palette:popMenu`, `Palette:probe`, `Palette:pushPins`, `Palette:radialBlur`, `Palette:recorder`, `Palette:rgbaBlur`, `Palette:rgbaDelay`, `Palette:rgbContrast`, `Palette:sceneChanger`, `Palette:sceneChanger Ext`, `Palette:searchReplace`, `Palette:sharpen`, `Palette:softenAlpha`, `Palette:solarize`, `Palette:sopRender`, `Palette:superFormula`, `Palette:SVG`, `Palette:SVG Ext`, `Palette:tdPyEnvManager`, `Palette:tdPyEnvManager Ext`, `Palette:testGrid`, `Palette:threadManagerClient`, `Palette:threadManagerClient Ext`, `Palette:threadsMonitor`, `Palette:treeLister`, `Palette:twirl`, `Palette:virtualFile`, `Palette:virtualFile Ext`, `Palette:webBrowser`, `Palette:webSvg`, `Palette:xyScope`, `pallette:depthProjection Ext`, `Panel`, `Panel COMP Panel Page`, `Panel Component`, `Panel Shortcuts`, `Panel Toolset`, `Parameter`, `Parameter Expression`, `Parameter Mode`, `Parameter Reference`, `Parent`, `Parent Shortcut`, `ParGroup`, `Particle`, `Pattern Expansion`, `Pattern Matching`, `Pattern Replacement`, `Performance Monitor`, `Phong Lighting Equation`, `Phong MAT Shader Resource Usage`, `Pixel Formats`, `Point`, `Point Clouds`, `Point Group`, `Point List`, `Points, Vertices and Primitives in POPs`, `Polygon`, `Polygon Depth Offset`, `POP`, `PopDialog Custom COMP Examples`, `PopMenu Custom COMP Examples`, `Pre-Filling`, `Primitive`, `Primitive Group`, `Procedural`, `Pulse`, `Python`, `Python Classes and Modules`, `Python Classes and Modules (TouchDesigner_Python_Classes)`, `Python f-strings`, `Python threading in TouchDesigner`, `Python Tips`, `Quadrics`, `Recording Movies with Audio`, `Reference`, `Render Flag`, `Rendering`, `Rendering Shadows`, `Rim Light`, `Root`, `Root Time`, `Run Command Examples`, `Safe Mode`, `Sample`, `Scope`, `Script`, `Selected Flag`, `Sequential Parameters`, `Shader`, `Shadows`, `Slug Library`, `SOP`, `Spline`, `Storage`, `Tag`, `td Module`, `TDFunctions`, `TDJSON`, `TDResources`, `TDStoreTools`, `TDU Class`, `Text Formatting Codes`, `Texture Coordinates and Texture Sampling`, `Texture Extend Modes`, `Texture Filtering`, `Texture Sampling Parameters`, `Thread Manager`, `ThreadManager Ext`, `Time Slicing`, `Timecode`, `Toecollapse`, `Toeexpand`, `TOP`, `TouchDesigner Glossary`, `Transparency`, `Troubleshooting in TouchDesigner`, `TUIK`, `Tuplet`, `Undo`, `Unicode`, `USD`, `USD In TouchDesigner`, `Uses of CHOPs`, `Using Rim Lights`, `Variables`, `Vertex`, `Virtual File System`, `Widgets`, `Window`, `Working with CHOPs in Python`, `Working with DATs in Python`, `Working with OPs in Python`, `Write a CPlusPlus Plugin`, `Write a GLSL Material`, `Write a GLSL Material`, `Write a GLSL TOP`, `Write GLSL POPs`, `Z-Fighting`

### Situational (202)

`.tog`, `10-Bit Color Displays`, `2D Texture Array`, `Ableton`, `AJA`, `Arduino`, `Art-Net`, `Automatic Key Installation`, `Beat Dialog`, `Bitwig`, `Blackmagic Design`, `BlackTrax`, `Bluefish444`, `camSchnappr COMP`, `Component Variables`, `CPlusPlus TOP Upgrades For 2022.20000 Builds`, `Creating Custom TDAbleton Components`, `Cubemos`, `CUDA`, `Custom Operators`, `Dante`, `Deltacast`, `Diagnosing Memory Corruption Using Global Flags`, `DMX`, `Flex`, `Floating Cloud Licenses`, `GoPro Cineform`, `H.264 Streaming`, `Hardware Frame Lock`, `How-to calibrate your projector with Scalable Displays`, `Intel Processors and TouchDesigner`, `IOS and OSC`, `Keyframe Animation`, `Kinect`, `Kinect1`, `Leap Motion`, `MacOS`, `MacOS Environment Variables`, `MIDI Mapper Dialog`, `MIDI Mapper Dialog (MIDI_Mapper_Dialog)`, `MoSys`, `MPCDI`, `MQTT`, `Multiple Monitors`, `MultiTouch`, `NDI`, `NDI and Dante Networks`, `NDI Performance Testing`, `Network Protocols`, `Notch`, `NotchLC`, `Nvidia Flow`, `Nvidia Geforce vs Quadro`, `OAK-D`, `Oculus Rift`, `openFrameworks`, `OpenVR`, `OpenVR Actions`, `Orbbec`, `OSC`, `Ouster`, `Palette:audioSet`, `Palette:battery`, `Palette:bitwigClip`, `Palette:bitwigClipSlot`, `Palette:bitwigDeviceRemotes`, `Palette:bitwigMain`, `Palette:bitwigNote`, `Palette:bitwigNote (Palette-bitwigNote)`, `Palette:bitwigProjectRemotes`, `Palette:bitwigRemotesDevice`, `Palette:bitwigRemotesDevice (Palette-bitwigRemotesDevice)`, `Palette:bitwigRemotesProject`, `Palette:bitwigRemotesProject (Palette-bitwigRemotesProject)`, `Palette:bitwigRemotesTrack`, `Palette:bitwigRemotesTrack (Palette-bitwigRemotesTrack)`, `Palette:bitwigSelect`, `Palette:bitwigSelect (Palette-bitwigSelect)`, `Palette:bitwigSong`, `Palette:bitwigTrack`, `Palette:bitwigTrackRemotes`, `Palette:cameraBrowser`, `Palette:cppParsTemplateGen`, `Palette:cppParsTemplateGen Ext`, `Palette:depthExtract`, `Palette:domeViewer`, `Palette:firmata`, `Palette:firmata Ext`, `Palette:imageSearch`, `Palette:kantanMapper`, `Palette:kantanUVHelper`, `Palette:kinectCalibration`, `Palette:kinectCalibration Ext`, `Palette:kinectPointcloud`, `Palette:leapPaint`, `Palette:movieBlender`, `Palette:multiLevel`, `Palette:multiMix`, `Palette:multiTouch`, `Palette:onScreenKeyboard`, `Palette:pointTransform`, `Palette:presets`, `Palette:probe Ext`, `Palette:projectorBlend`, `Palette:puzzle`, `Palette:quadReproject`, `Palette:quadReproject Ext`, `Palette:remotePanel`, `Palette:search`, `Palette:sickEngine`, `Palette:signalingClient`, `Palette:signalingClient Ext`, `Palette:signalingServer`, `Palette:signalingServer Ext`, `Palette:splitter`, `Palette:splitter Ext`, `Palette:stitcher`, `Palette:stoner`, `Palette:sweetSpot`, `Palette:sweetSpotPreviz`, `Palette:synchroCache`, `Palette:synchroClient`, `Palette:synchroFrameIn`, `Palette:synchroFrameOut`, `Palette:synchroNDIIn`, `Palette:synchroSDIIn`, `Palette:synchroVideoOut`, `Palette:tdBitwigPackage`, `Palette:TDVR`, `Palette:transitMap`, `Palette:vectorScope`, `Palette:vstHost`, `Palette:waveformMonitor`, `Palette:webRTC`, `Palette:webRTC Ext`, `Palette:webRTCPanel`, `Palette:webRTCPanel Ext`, `Palette:webRTCPanelRcv`, `Palette:webRTCPanelRcv Ext`, `Panel Value`, `Pattern Matching Support`, `Perfect Playback`, `Perfect Playback (Stuttered_Playback)`, `Perfect Playback (Vertical_Sync_and_Horizontal_Tearing)`, `Perform Mode`, `Performance Monitor Dialog`, `Pipe`, `Playstation DualShock Controller`, `Privacy`, `Projection Mapping`, `Quad Reprojection`, `RealSense`, `Release Notes`, `RenderStream`, `RTMP`, `RTSP`, `SACN`, `Shared Memory`, `ShowNET`, `SICK`, `Socket.IO`, `SRT`, `Storage Technology and TouchDesigner`, `Stype`, `Sync`, `Syncing Multiple Computers`, `TDAbleton`, `TDAbleton System Components`, `TDAbletonCompBaseExt Extension`, `TDBitwig`, `TDBitwig User Guide`, `TDI Library`, `TDPyEnvManagerHelper`, `TDSynchro`, `Template Flag`, `Textport`, `Texturing Geometry`, `Timeline`, `Timepath`, `TOP Filter Common Page`, `TOP Generator Common Page`, `TouchDesigner CUDA API Reference`, `TouchDesigner Video Server Specification Guide`, `TouchEngine`, `TouchEngine For Unreal Engine Plugin`, `TouchEngine For Unreal Engine Plugin (TouchEngine_For_Unreal_Engine_Plugin)`, `TouchMixer (Mixxa2015)`, `TouchOSC`, `TouchPlayer`, `Troubleshooting`, `TUIO`, `Using Multiple Graphic Cards`, `Using Shared Memory in TouchDesigner`, `Using WinDbg to Debug Crashes`, `Video Streaming User Guide`, `Vioso`, `VST`, `Vulkan`, `Wacom Intuos Tablet`, `WebRTC`, `Write a CUDA DLL`, `ZED`

### Not useful (189)

`3D`, `3D Texture`, `Animation Editor`, `Application Shortcuts`, `Backdrop`, `Bookmark`, `Bookmark Menu`, `Bookmarks Dialog`, `Books`, `Category:Attributes`, `Category:C++`, `Category:CHOP Topics`, `Category:CHOPs`, `Category:Geometry`, `Category:GLSL`, `Category:GPU`, `Category:Licensing and Keying`, `Category:MATs`, `Category:Optimize`, `Category:Palette`, `Category:POPs`, `Category:Python Reference`, `Category:Python Reference (index_24)`, `Category:Python Reference (index_44)`, `Category:Python Reference (index_46)`, `Category:Release Notes`, `Category:Rendering`, `Category:TDPages`, `Category:Time`, `Category:TOPs`, `Category:Touch Glossary`, `Category:Touch Glossary (index_29)`, `Category:TouchDesigner Tips`, `Category:Troubleshooting`, `Category:Tutorials`, `Category:Videos`, `Change OP Type Dialog`, `Channel`, `CHOP Viewer`, `Clone`, `COMP`, `Compare Flag`, `Component Timeline`, `Converting a License`, `CPU`, `Current Flag`, `DAT Viewer`, `Designer Mode`, `Dialog`, `Dialogs:Preferences Dialog`, `Dialogs:Preferences Dialog (Preferences)`, `Display Options`, `Docking`, `Educational Setup`, `Errors Dialog`, `Experimental:Clone`, `Export Movie Dialog`, `Expose Flag`, `FFmpeg`, `Find Operator Dialog`, `First Things to Know Part 1 Vid`, `First Things to Know Part 2 Vid`, `FlexsolverCOMP Class`, `FreeD CHOP`, `Frequently Asked Questions`, `Function Keys`, `Generative Design`, `Geometry Spreadsheet`, `Geometry Viewer`, `Getting Started With TouchDesigner`, `Import File Dialog`, `In 5 Minutes`, `Install TouchDesigner`, `Intro to TouchDesigner`, `Introduction To CHOPs Vid`, `Introduction to CHOPs Vid Notes`, `Introduction To DATs Vid`, `Introduction To SOPs Vid`, `Introduction to SOPs Vid Notes`, `Introduction To TOPs Vid`, `Introduction to TOPs Vid Notes`, `IPhone OSC Vid`, `Key Manager Dialog`, `Keyboard Shortcuts`, `Keyboard Shortcuts (Shortcut)`, `Layout`, `Learn TouchDesigner`, `License Dongle`, `Licensing`, `Macro`, `Macros Dialog`, `Main Page`, `MediaWiki:common.js`, `Menu Bar`, `Mouse Click`, `NatNet In CHOP`, `Network Editor`, `New Project Dialog`, `Node`, `Node Viewer`, `Nvidia Background TOP`, `Nvidia Denoise TOP`, `Nvidia Flex Solver COMP`, `Nvidia Flex TOP`, `Nvidia Flow Emitter COMP`, `Nvidia Flow TOP`, `Nvidia Upscaler TOP`, `Offline Help`, `OP`, `OP Create Dialog`, `OP Create Menu`, `OP Snippets`, `OpenGL Stereo`, `Operators Overview Vid`, `Palette`, `Palette:checker Ext`, `Palette:cornerPinPOP Ext`, `Palette:dent`, `Palette:encoder`, `Palette:equalizer`, `Palette:histogram`, `Palette:materialDesignIcons Ext`, `Palette:multiMix Ext`, `Palette:noise Ext`, `Palette:particlesGpu Ext`, `Palette:stitcher Ext`, `Palette:synchroServer`, `Palette:testGrid Ext`, `Pane`, `Pane Bar`, `Parameter Dialog`, `Parameter Dialog Gadgets`, `Pickable Flag`, `Popup Help`, `Preferences`, `Pro Support`, `Python vs Tscript Equivalents`, `Resources`, `Retina and High DPI Display Resolutions`, `RMB Menu`, `SearchReplace Dialog`, `SearchReplace Dialog (SearchReplace_Dialog)`, `Shortcut`, `SOP Editor`, `Startup Errors Dialog`, `Status Bar`, `Stuttered Playback`, `Sweet 16 CHOPs Vid`, `Synth`, `System Requirements`, `Talk:Extensions`, `Tdu Module`, `The Animation Editor Vid`, `The Animation Editor Vid Notes`, `Time Slicing Vid`, `TOP Viewer`, `TouchDesigner`, `TouchDesigner Commercial`, `TouchDesigner Documentation`, `TouchDesigner Educational`, `TouchDesigner Non-Commercial`, `TouchDesigner Pro`, `TouchDesigner Products`, `TouchDesigner Python Classes`, `TouchEngine-UE Unreal Engine Plugin`, `Tscript`, `Tscript Commands`, `Tscript Expressions`, `Tscript Help`, `Tutorials`, `UDT`, `Units`, `Updates`, `Value Ladder`, `Variables Dialog`, `Vertical Sync and Horizontal Tearing`, `Viewer`, `Viewer Active`, `Viewer Active Flag`, `Viewer Flag`, `Volume Discount`, `Ways to Generate Triggers and Cause Actions Vid`, `Why is My Render Black`, `Widget:Vimeo`, `Widget:YouTube`, `Widgets Release Notes`, `Window Placement Dialog`, `Wire`, `Zoomable User Interface`
