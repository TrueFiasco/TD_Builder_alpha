"""Statements in our guidance that checks on a running TouchDesigner proved wrong
(ticket 57, 2026-12-19; the checks are tickets 04 and 42 to 47, all on
TouchDesigner 2025.33550).

Each check below is a function of the text, so it is tested twice: once on the
wording that was wrong (it must find it) and once on the files as they are now
(they must be clean). Only what a test can catch is here: a parameter or
operator name that does not exist, a call form that is ignored, a pattern that
never does what it says. Prose corrections (when a Feedback POP loop advances,
what an unassigned GLSL MAT uniform reads) are not tested.

What each name is, and the proof:
- `instancechop`: no such Geometry COMP parameter; it is `instanceop`.
- `popnet`: no such operator; a POP particle system is Particle POP -> forces
  -> Null POP, the Particle POP's `targetpop` naming that Null.
- `forcex`: no Force Radial POP parameter; global force is `globforcex/y/z`
  with `globforcemult` (default 0).
- A new Noise CHOP has one channel `chan1`; `channelname='tx ty tz'` gives
  the three a `tx/ty/tz` instancing pattern needs (run live for this ticket).
- `points('P', 0, 5)`: start and count only work as keywords
  (`startIndex=`, `count=`); by position they are ignored and every point
  comes back.
- `par.custom1`: a custom parameter's name starts with a capital letter.
- `hasattr(listener.ext, 'OnEvent')`: `ext.<name>` looks up extensions by
  name and searches upward, so it never finds a method; it was False for a
  listener whose extension had `OnEvent` (run live for this ticket).
- `iop` is not "in extensions": it needs `iop0shortcut`/`iop0op` (`./child`)
  on the component and works only inside it.
- The Lister has no CHOP output: its outputs are the DATs `out_table` and
  `out_selected`; the selection is its `Selectedrows` parameter.
- A palette widget's channel is not called `v1` or `u`. It is `Value` on most, and what its
  parameter `Valname0` says; a drop-down menu gives no channel at `valueOut`, a table (all
  fourteen widgets of the catalogue read on 25 December 2026, ticket 316).
- `TDTexCoord()` gives no texture coordinates on POP geometry, with no error.
- In a parameter, `../name` climbs out of the operator's network; a sibling is
  its bare name.
- A SOP to CHOP takes in `renamescope` one name for each value of the attributes
  in `attribscope`. With `tx ty tz u v` for `P uv` it fails and gives no channel
  at all: `uv` has three values (read on 24 December 2026, ticket 220). `Cd` has
  four by TouchDesigner's own list of attributes; that row was not run.
- A uniform that no page assigns does not always read 0 on a GLSL TOP: two of them
  read 0.5 and 1 in one shader, the same in two readings, and 0 in three others
  (read on 24 December 2026, ticket 302). Only `warnings()` tells. What a uniform
  assigned on the wrong page holds was not read there.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")
from expertise_files import SUBJECTS, merged  # noqa: E402  (after the yaml skip)

REPO = Path(__file__).resolve().parents[2]
AGENTS = REPO / "Agents"
EXPERTISE = AGENTS / "expertise"
SKILL = AGENTS / "td-builder-howto" / "SKILL.md"


def _guidance_files():
    """Every file an agent can be given: expertise YAML, expert prompts, skills."""
    return sorted(list(EXPERTISE.glob("*.yaml")) + list(AGENTS.rglob("*.md")))


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# --- names that do not exist, and call forms that are ignored -----------------

WRONG = {
    "instancechop": (re.compile(r"\binstancechop\b"),
                     "no such Geometry COMP parameter; it is instanceop"),
    "popnet": (re.compile(r"\bpopnet\b", re.I),
               "no such operator; Particle POP -> forces -> Null POP (targetpop)"),
    "forcex": (re.compile(r"\bforce\s*:\s*forcex\b|\bforcex,y,z\b"),
               "no such parameter; Force Radial POP globforcex/y/z + globforcemult"),
    "positional points()": (re.compile(r"\.points\(\s*['\"][^'\"]*['\"]\s*,\s*\d"),
                            "start/count by position are ignored; use startIndex=, count="),
    "custom1": (re.compile(r"\bpar\.custom\d+\b"),
                "a custom parameter's name starts with a capital: par.Speed"),
    "hasattr ext": (re.compile(r"hasattr\(\s*\w+\.ext\s*,"),
                    "ext.<name> looks up extensions by name, never a method"),
    "iop in extensions": (re.compile(r"Internal operator \(in extensions\)"),
                          "iop needs iop0shortcut/iop0op and works only inside the component"),
    "../sibling parameter string": (re.compile(r"parameter strings? \(`\.\./"),
                                    "in a parameter ../name climbs out; a sibling is its bare name"),
    # ticket 262
    "channel of a component": (re.compile(
        r"\bop\(['\"][^'\"]*\b(slider|button)\d*['\"]\)(\[|\.par\.(v1|state)\b)"),
        "a component cannot be indexed; op('slider1').panel.u, op('button1').panel.state"),
    "choptodatDAT": (re.compile(r"\bchoptodatDAT\b"), "no such operator; it is choptoDAT"),
    "file-backed": (re.compile(r"\bfile-backs\b"),
                    "a build embeds the text; only \"standalone\": false links files"),
    "glsl dat": (re.compile(r"\bglsl: dat\b"), "no such parameter; the design's field shader"),
    "end wired into the Feedback TOP": (re.compile(
        r"wire input from end of chain|wire from chain output"
        r"|(composite|comp|level)1\s*(→|->)\s*feedback1 wire", re.I),
        "the source at the start is wired in; the end is named in top"),
    "fetch() for state between cooks": (re.compile(r"me\.store\(\)` / `me\.fetch\(\)"),
                                        "a read with fetch() cooks the operator again; storage['k']"),
    "stale through Delete POP": (re.compile(r"through (a )?Delete POP", re.I),
                                 "the lagging reader is POP to CHOP (downloadtype)"),
}


def wrong_hits(text: str) -> list[str]:
    return [f"line {i}: {label} ({why})"
            for i, line in enumerate(text.splitlines(), 1)
            for label, (rx, why) in WRONG.items() if rx.search(line)]


OLD_WORDINGS = [
    "      param: instancechop\n",
    '      operators: ["particle SOP", "popnet", "geoCOMP with instancing"]\n',
    "| particle_system | popnet → source → force → limit → render | source: birthrate; force: forcex,y,z |\n",
    "For a fresh value read the POP itself: `op('pop1').points('P', 0, 5)`\n",
    "              return self.ownerComp.par.custom1.eval()\n",
    "                if hasattr(listener.ext, 'OnEvent'):\n",
    '      description: "Internal operator (in extensions)"\n',
    "- Prefer relative parameter strings (`../cloudSurf`) over absolute (`/test/p02/cloudSurf`).\n",
    "Reading point data **through a Delete POP** returns stale data by one cook.\n",
    "      expression: \"op('container1/slider1')['v1']\"\n",
    "1 if op('button1')['state'] else 0\n",
    "    expression: \"op('slider1').par.v1\"\n",
    "If design contains `dattoCHOP` or `choptodatDAT`:\n",
    "auto-creates, docks, file-backs, and wires these\n",
    "| glsl_integration | input → glsl → output | glsl: dat (shader source) |\n",
    "| 2. Feedback WIRED? | Wire from chain output | Only setting `top` param |\n",
    "      - \"Feedback TOP needs WIRE input from end of chain, not just 'top' parameter\"\n",
    "        fix: \"Ensure composite1→feedback1 wire exists, source provides content\"\n",
    "| Script operator needs state between cooks | `me.store()` / `me.fetch()` in the callbacks |\n",
]


@pytest.mark.parametrize("old", OLD_WORDINGS)
def test_the_check_catches_each_old_wording(old):
    assert wrong_hits(old) != []


def test_the_check_passes_the_corrected_forms():
    good = ("op('pop1').points('P', startIndex=0, count=5)\n"
            "return self.ownerComp.par.Speed.eval()\n"
            "for e in listener.extensions:\n    if hasattr(e, 'OnEvent'):\n"
            "Prefer relative parameter strings (bare `cloudSurf` for a sibling)\n"
            "param: instanceop\nParticle POP -> Force Radial POP -> Null POP\n"
            "op('slider1').panel.u\nop('slider1').par.value0\nop('noise1')['chan1']\n"
            "op('slider1/out1')['v1']\n| Wire from the START of the chain, `top` = its END |\n")
    assert wrong_hits(good) == []


@pytest.mark.parametrize("path", _guidance_files(), ids=lambda p: p.relative_to(REPO).as_posix())
def test_no_wording_proven_wrong_in_guidance(path):
    hits = wrong_hits(_read(path))
    assert hits == [], "proven wrong on 2025.33550:\n  " + "\n  ".join(hits)


# --- Noise CHOP channels in an instancing pattern ------------------------------

def noise_instancing_faults(doc: dict) -> list[str]:
    """A pattern that instances tx/ty/tz from a Noise CHOP must name the
    channels: a new Noise CHOP has one channel, chan1."""
    bad = []
    for name, pat in ((doc or {}).get("design_patterns") or {}).items():
        if not isinstance(pat, dict):
            continue
        noise = [n.get("name") for n in pat.get("hierarchy") or []
                 if isinstance(n, dict) and n.get("type") == "noiseCHOP"]
        if not noise:
            continue
        pars = [p for p in pat.get("parameters") or [] if isinstance(p, dict)]
        wants_t = any(p.get("param") == "instancetx" and p.get("value") == "tx" for p in pars)
        names = " ".join(str(p.get("value")) for p in pars
                         if p.get("operator") == "noiseCHOP" and p.get("param") == "channelname")
        if wants_t and not {"tx", "ty", "tz"} <= set(names.split()):
            bad.append(f"{name}: Noise CHOP gives chan1; set channelname 'tx ty tz'")
        for n in pat.get("hierarchy") or []:
            if isinstance(n, dict) and n.get("type") == "noiseCHOP" and \
                    re.search(r"\bproduces tx", str(n.get("notes", "")), re.I):
                bad.append(f"{name}: note says a Noise CHOP produces tx, ty, tz")
    return bad


def test_noise_check_catches_the_old_pattern():
    old = yaml.safe_load("""
design_patterns:
  chop_instancing:
    hierarchy:
      - {name: chop_source, type: noiseCHOP, notes: "Produces tx, ty, tz channels"}
    parameters:
      - {operator: geometryCOMP, param: instancetx, value: tx}
""")
    assert len(noise_instancing_faults(old)) == 2


def test_noise_instancing_names_its_channels():
    doc = merged("td_network_patterns")  # four files since ticket 130
    assert "chop_instancing" in doc["design_patterns"], "the pattern moved"
    assert noise_instancing_faults(doc) == []


# --- the render pattern's camera (ticket 132) ------------------------------------

def camera_faults(doc: dict) -> list[str]:
    """A new Camera COMP stands at tz 5 and looks toward the origin; moved to a
    negative tz without being turned it looks away, and the render is empty
    (seen on 2025.33550: 0 of 4096 pixels lit at tz -5)."""
    bad = []
    for name, pat in ((doc or {}).get("design_patterns") or {}).items():
        if not isinstance(pat, dict):
            continue
        cam = [p for p in pat.get("parameters") or []
               if isinstance(p, dict) and p.get("operator") == "cameraCOMP"]
        turned = any(p.get("param") in ("rx", "ry", "lookat") for p in cam)
        bad += [f"{name}: camera tz {p['value']} looks away from the origin" for p in cam
                if p.get("param") == "tz" and not turned and float(p.get("value")) < 0]
    return bad


def test_the_camera_check_catches_the_old_entry():
    old = yaml.safe_load("""
design_patterns:
  render_pipeline:
    parameters:
      - {operator: cameraCOMP, param: tz, value: "-5", notes: "Move camera back"}
""")
    assert len(camera_faults(old)) == 1


def test_no_pattern_turns_the_camera_away():
    doc = merged("td_network_patterns")
    assert "render_pipeline" in doc["design_patterns"], "the pattern moved"
    assert camera_faults(doc) == []


# --- Lister outputs -------------------------------------------------------------

def lister_faults(entry: dict) -> list[str]:
    outs = entry.get("outputs") or []
    bad = [f"channel {o['channel']!r}: the Lister has no CHOP output"
           for o in outs if isinstance(o, dict) and "channel" in o]
    dats = {o.get("dat") for o in outs if isinstance(o, dict)}
    if not {"out_table", "out_selected"} <= dats:
        bad.append("its outputs are the DATs out_table and out_selected")
    if entry.get("default_size") != [400, 300]:
        bad.append("the shipped Lister is 400 x 300")
    return bad


def test_lister_check_catches_the_old_entry():
    old = {"outputs": [{"channel": "selectedRow"}], "default_size": [300, 400]}
    assert len(lister_faults(old)) == 3


def test_lister_outputs_are_its_dats():
    doc = yaml.safe_load(_read(EXPERTISE / "ui_design_patterns.yaml"))
    lister = next(v["lister"] for v in doc.values() if isinstance(v, dict) and "lister" in v)
    assert lister_faults(lister) == []


# --- The channels and sizes of the palette's widgets ----------------------------

# (channels, width and height) as read at the outputs of the widgets, 2025.33550
WIDGETS_READ = {
    "sliderVert": (["Value"], [450, 150]), "sliderHorz": (["Value"], [450, 20]),
    "slider2D": (["X", "Y"], [450, 180]), "buttonToggle": (["Value"], [450, 26]),
    "buttonMomentary": (["Value"], [450, 26]), "buttonRadio": (["Value"], [450, 26]),
    "buttonCheckbox": (["Value"], [450, 26]), "knobFixed": (["Value"], [450, 110]),
    "knobEndless": (["Value"], [450, 110]), "float1": (["Value"], [450, 26]),
    "float2": (["Value0", "Value1"], [450, 26]),
    "float3": (["Value0", "Value1", "Value2"], [450, 26]),
    "float4": (["Value0", "Value1", "Value2", "Value3"], [450, 26]),
    "dropDownMenu": (["menuIndex"], [450, 26]),
}


def widget_faults(catalog: dict) -> list[str]:
    """Each widget of the catalogue whose channels or size are not the ones read. The Lister
    has no channels and a check of its own."""
    bad = []
    for name in sorted((set(catalog) | set(WIDGETS_READ)) - {"lister"}):
        entry, read = catalog.get(name), WIDGETS_READ.get(name)
        if entry is None or read is None:
            bad.append(f"{name}: " + ("not in the catalogue" if read else "nobody has read it"))
            continue
        given = [o["channel"] for o in entry["outputs"] if "channel" in o]
        if (given, entry["default_size"]) != read:
            bad.append(f"{name}: {given} {entry['default_size']}, read: {read[0]} {read[1]}")
    menu = catalog.get("dropDownMenu") or {}
    if "out_menu0Index" not in [o.get("op") for o in menu.get("outputs", []) if "channel" in o]:
        bad.append("dropDownMenu: its channel is at out_menu0Index; its valueOut is a table")
    return bad


def _catalog() -> dict:
    return yaml.safe_load(_read(EXPERTISE / "ui_design_patterns.yaml"))["widget_catalog"]


def test_widget_check_catches_the_old_entries():
    old = dict(_catalog(), sliderVert={"outputs": [{"channel": "v1"}], "default_size": [60, 200]},
               dropDownMenu={"outputs": [{"channel": "menuIndex"}], "default_size": [450, 26]},
               newWidget={"outputs": [{"channel": "Value"}], "default_size": [450, 26]})
    old.pop("float4")
    said = "\n".join(widget_faults(old))
    assert all(x in said for x in ("sliderVert: ['v1']", "dropDownMenu: its channel is at",
                                   "newWidget: nobody has read it", "float4: not in"))


def test_the_catalogue_names_the_channels_the_widgets_have():
    assert widget_faults(_catalog()) == []


def test_no_example_renames_a_channel_by_a_name_no_widget_has():
    """`renamefrom: "v1 v1 v1"` renamed nothing. Every widget's channel is called the same, so
    the example takes them all (`*`), with one Rename CHOP for each widget."""
    doc = yaml.safe_load(_read(EXPERTISE / "ui_design_patterns.yaml"))
    assert doc["wiring_patterns"]["named_outputs"]["example"]["rename_params"] == {
        "renamefrom": "*", "renameto": "brightness"}


# --- TDTexCoord on POP geometry -------------------------------------------------

def texcoord_faults(text: str) -> list[str]:
    """Every shader or hint that offers TDTexCoord must say it gives nothing on
    a POP (in the hint, or in a comment of the same shader). Bare name lists
    (`builtins_used: [TDTexCoord]`) are not advice and are skipped."""
    bad = []
    for path, code in _strings(yaml.safe_load(text)):
        if "TDTexCoord" in code and re.search(r"\s", code.strip()) and "POP" not in code:
            bad.append(path)
    return bad


def _strings(node, path="$"):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _strings(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def test_texcoord_check_catches_the_old_template():
    old = ("t:\n  vertex: |\n    out vec2 vTexCoord;\n    void main() {\n"
           "        vTexCoord = TDTexCoord(0u).st;\n    }\n"
           "h:\n  - TDPos: \"GLSL MAT VS attributes: TDPos(), TDTexCoord(layer)\"\n")
    assert len(texcoord_faults(old)) == 2


@pytest.mark.parametrize("name", [*SUBJECTS["td_glsl"], *SUBJECTS["td_network_patterns"]])
def test_texcoord_carries_the_pop_caveat(name):
    bad = texcoord_faults(_read(EXPERTISE / name))
    assert bad == [], ("TDTexCoord gives no UVs on POP geometry; say so:\n  "
                       + "\n  ".join(bad))


# --- the names of a SOP to CHOP's channels -------------------------------------

VALUES = {"P": 3, "N": 3, "uv": 3, "Cd": 4}     # how many numbers one point has


def _names_too_few(attribscope: str, names: list) -> bool:
    return len(names) != sum(VALUES[a] for a in attribscope.split())


def test_one_name_too_few_is_found():
    assert _names_too_few("P uv", ["tx", "ty", "tz", "u", "v"])         # as it was printed
    assert not _names_too_few("P uv", ["tx", "ty", "tz", "u", "v", "w"])


def test_a_sop_to_chop_gets_one_name_for_each_value():
    options = _options(yaml.safe_load(_read(EXPERTISE / "td_network_building.yaml")))
    rows = {scope: row["output_channels"] for scope, row in options.items()
            if set(scope.split()) <= set(VALUES)}
    table = re.findall(r"^\| [^|]+ \| `\"([^\"]+)\"` \| (tx, [^|]+) \|$",
                       _read(AGENTS / "experts" / "td_designer" / "build.md"), re.M)
    printed = {scope: names.split(", ") for scope, names in table
               if set(scope.split()) <= set(VALUES)}
    assert set(rows) == {"P", "P N", "P uv", "P Cd"} and set(printed) == {"P", "P N", "P uv"}
    for where in (rows, printed):
        assert not [scope for scope, names in where.items() if _names_too_few(scope, names)]


def _options(tree):
    """``attribscope_options``, wherever it stands in the file."""
    if isinstance(tree, dict):
        if "attribscope_options" in tree:
            return tree["attribscope_options"]
        tree = list(tree.values())
    for part in tree if isinstance(tree, list) else []:
        found = _options(part)
        if found:
            return found
    return None


# --- what a uniform holds that no page assigns ----------------------------------

READS_0 = re.compile(r"\breads?(?: silently)?(?: as)? 0\b(?!\.\d)(?! or a stray value)")


def zero_claims(text: str) -> list[str]:
    """Every "reads 0" said of a uniform or a shader without "or a stray value"."""
    flat = re.sub(r"\s+", " ", re.sub(r"[`*>]", "", text))
    return [flat[max(0, m.start() - 90): m.end() + 20] for m in READS_0.finditer(flat)
            if re.search(r"uniform|shader|compile", flat[max(0, m.start() - 160): m.start()], re.I)]


@pytest.mark.parametrize("was", [
    '"Compiled Successfully"+warnings = silent no-op (uniform on wrong page reads 0).',
    "> A uniform declared in source but **not** assigned on a page reads silently as `0` \u2014 only\n> `op`",
    "Mixing up the two is a common cause of \"compiles but reads 0\".",
    "The shader runs; the uniform you assigned silently reads as 0 (GLSL TOP).",
    "in the info DAT) and the uniform will silently read as 0. This",
    'source of "shader compiles but uniform\nreads as 0" bugs',
])
def test_the_zero_check_finds_what_was_written(was):
    assert len(zero_claims(was)) == 1


def test_the_zero_check_leaves_the_right_words_alone():
    assert zero_claims("A uniform no page assigns reads `0` or a stray value.") == []
    assert zero_claims("The shader's uniform reads 0.5 there.") == []
    assert zero_claims("A Constant CHOP with no value set reads 0.") == []


def test_no_text_says_an_unassigned_uniform_reads_0():
    files = [*_guidance_files(), REPO / "docs" / "NON_NEGOTIABLES.md",
             *sorted((REPO / "KB" / "wiki_supplemental").glob("*.md")),
             REPO / "MCP" / "live_client" / "td_live_client.py", REPO / "MCP" / "server_core" / "mcp_server.py"]
    bad = [f"{p.relative_to(REPO).as_posix()}: {claim}" for p in files for claim in zero_claims(_read(p))]
    assert bad == [], "it reads 0 or a stray value:\n  " + "\n  ".join(bad)
