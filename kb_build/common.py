"""
TD Builder v0.2 KB rebuild — shared scaffold (Phase 1, anatomy rebuild).

Reads from the LOCAL build corpus at ``New KB build/Resources`` -- except the
expertise text, which comes from the tracked ``Agents/expertise`` files (see
EXPERTISE below) -- and stages all outputs under ``New KB build/Output/KB``
(never committed as a KB).

The chunk contract is driven by the Phase-0 eval harness (eval/predicates.py):
every chunk's ``meta`` must carry the identity/type fields the relevance and
name-integrity predicates read --
  type, __source_store, python_class, name, operator, operator_name, family,
  parameter, class, method, term, parent_chunk
-- and identity is JOINED from operator_ground_truth + operators.json via
python_class so a *retokenized* (underscored) wiki-title name never surfaces as
the ground-truth display name (the harness drives 294 -> 0).

The vector_db round-trip matches the shipped search path
(MCP/server_core/search_docs.py): a ChromaDB PersistentClient collection
``td_unified``, documents embedded with raw ``all-MiniLM-L6-v2`` (no
normalization, default L2 space), score = 1 - distance. Chroma metadata must be
flat scalars, so lists are pipe-joined and dicts JSON-encoded (matching the
shipped create_chroma_from_embeddings._coerce_chroma_metadata). ``parent_chunk``
is persisted INSIDE meta (the old pipeline computed it then dropped it at upsert).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Paths — the pipeline reads from Resources (expertise: the tracked files),
# writes only to Output/KB.
# ---------------------------------------------------------------------------
# MAIN deliberately anchors to the MAIN tree: KB-build Resources/Output live
# there even when this code runs from a worktree. Do NOT adopt paths.REPO_ROOT
# here — it is worktree-relative and would silently repoint KB-build I/O.
MAIN = Path(r"C:\TD_Builder_Alpha_Build_V0.1.2")
RES = MAIN / "New KB build" / "Resources"
OUT = MAIN / "New KB build" / "Output" / "KB"
SHIPPED_KB = MAIN / "KB"

# Build-gate regrounded registry (eval/build_gate/reground_operators.py): the
# shipped operators.json corrected to live TD — build_token added, common-prefix
# param codes fixed (commonrenamefrom->renamefrom), Write_a_*/Anatomy_of_* wiki
# PAGES dropped from the operator set, dup display-names removed. Staged (never
# committed). When present it is the authoritative registry base; else fall back
# to the shipped operators.json so the build still runs standalone.
REGROUNDED = MAIN / "New KB build" / "Output" / "build_gate" / "operators.regrounded.json"

HAIKU = RES / "haiku_output"
# Expertise text is NOT read from the corpus: ``RES / "expertise"`` is an
# untracked June-2026 copy that misses every later fix to the tracked files
# (ticket 53). The build reads the TRACKED files of the checkout this code sits
# in, and build_kb.preflight_expertise() refuses a file that is missing,
# untracked or has uncommitted changes. It also refuses unless that checkout IS
# the main tree (MAIN) on branch `main` (ticket 66): from a worktree or another
# branch the expertise would not match the census and corpus read from MAIN.
REPO = Path(__file__).resolve().parents[1]
EXPERTISE = REPO / "Agents" / "expertise"
# Every expertise file the build reads, by the module that reads it. The 8
# files quarantined in December 2026 (quarantine/guidance_2026_12/expertise)
# are not build inputs and are deliberately not read.
EXPERTISE_INPUTS = {
    "td_network_patterns.yaml": "ingest_recipes",     # PATTERN rows (workflows with a typical_chain)
    "palette_semantic_catalog.yaml": "ingest_palette",  # palette component list + categories
}


def expertise_path(name: str) -> Path:
    """The tracked expertise file the build reads. Only names listed in
    EXPERTISE_INPUTS: a new input must be added there so the preflight checks it."""
    if name not in EXPERTISE_INPUTS:
        raise KeyError(f"{name} is not a listed KB-build expertise input (common.EXPERTISE_INPUTS)")
    return EXPERTISE / name


PAL_LOSSLESS = RES / "palette_lossless"
SNIPPETS = RES / "snippets"
GT = RES / "operator_ground_truth"
PARAMS_GT = GT / "params"               # live-TD param captures ({FAM}_{Name}_defaults.json)

# operator_types.json is TRACKED (eval/ground_truth/), regenerated from the live
# census by kb_build/gen_operator_types.py. It used to be read from GT above --
# the untracked corpus twin -- so this build resolved create tokens against a
# file CI never saw. The corpus path stays a legacy fallback; PARAMS_GT above is
# genuinely corpus-only and must NOT be repointed.
#
# MAIN-anchored on purpose, per the rule above: KB-build inputs come from the
# main tree even when this runs from a worktree. A worktree that regenerates the
# ground truth therefore does NOT change what a KB build consumes until it is
# merged -- which is the intended contract, not an oversight.
GT_OPERATOR_TYPES = MAIN / "eval" / "ground_truth" / "operator_types.json"
GT_OPERATOR_TYPES_LEGACY = GT / "operator_types.json"
# The live census operator_types.json is generated from. build_kb.preflight()
# refuses to build unless both exist and agree (same MAIN anchor as above).
GT_CENSUS = MAIN / "eval" / "ground_truth" / "td_census.json"


def operator_types_path() -> Path:
    """The operator_types.json a build actually reads: the tracked file, else
    the legacy corpus copy. Identity and build_kb.preflight() both use this, so
    the preflight checks the very file the build consumes."""
    return GT_OPERATOR_TYPES if GT_OPERATOR_TYPES.exists() else GT_OPERATOR_TYPES_LEGACY
CONFIG = RES / "Config"
WIKI = RES / "Learn" / "OfflineHelp"
WIKI_DOCS = WIKI / "https.docs.derivative.ca"      # Write_a_*.htm guide pages
WIKI_SUPPL = SHIPPED_KB / "wiki_supplemental"      # clean markdown GLSL guides

def census_operators(census_path: Optional[Path] = None) -> dict[str, list[str]]:
    """{family: [OPType, ...]} from the live census, or {} if it is absent or
    unreadable (build_kb.preflight refuses a build without it)."""
    p = Path(census_path) if census_path is not None else GT_CENSUS
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {f: list(v) for f, v in (doc.get("operators") or {}).items()}


def source_td_build(census_path: Optional[Path] = None) -> Optional[str]:
    """The TouchDesigner build the KB's ground truth was captured from, in the
    census format (``099.2025.32820``). None when the census is absent or names
    no build; build_kb refuses to build then."""
    p = Path(census_path) if census_path is not None else GT_CENSUS
    try:
        tb = json.loads(p.read_text(encoding="utf-8")).get("td_build")
    except (OSError, ValueError):
        return None
    return str(tb) if tb else None


def load_corrections(census_path: Optional[Path] = None):
    """The approved corrections for the census build, with the installed
    TouchDesigner's help to fill in Derivative's text: (data, measured names,
    InstalledHelp). Raises corrections.CorrectionError with a clear sentence
    when the census, the corrections or the installed help are missing, or another
    TouchDesigner version is installed."""
    import corrections
    p = Path(census_path) if census_path is not None else GT_CENSUS
    try:
        census = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise corrections.CorrectionError(f"the census is missing or unreadable: {p} ({e})")
    td_build = census.get("td_build")
    if not td_build:
        raise corrections.CorrectionError(f"the census names no TouchDesigner build: {p}")
    data, measured = corrections.load(td_build)
    roots = [census.get("td_install_root"), census.get("offline_help_root")]
    if not all(roots):
        raise corrections.CorrectionError(
            f"the census does not record where TouchDesigner is installed "
            f"(td_install_root, offline_help_root): {p}")
    helpdoc = corrections.InstalledHelp(Path(roots[0]), Path(roots[1]))
    corrections.check_installed(Path(roots[0]), td_build)
    return data, measured, helpdoc


COLLECTION = "td_unified"
MODEL_ID = "all-MiniLM-L6-v2"

# Per-section provenance tag (plan §7) written to meta.__source_store.
STORE_OPERATOR = "td_operator"
STORE_PARAM = "td_param"
STORE_PYTHON = "td_python"
STORE_BLOCK = "td_block"
STORE_CONCEPT = "td_concept"
STORE_RECIPE = "td_recipe"
STORE_EXAMPLE = "td_example"
STORE_BUILD = "td_build"
STORE_GUIDE = "td_guide"


def write_kb_receipt(out_dir: Path, source: str):
    """Bless a staged KB's pickled artifacts (W2d load-time trust boundary).

    The runtime refuses to unpickle lexical_index/bm25.pkl and the gpickle
    unless their sha256 matches <KB>/kb_receipt.json or the pinned release
    manifest (scripts/vector_db_release.json artifact_sha256). A maintainer-
    built KB matches no release pin, so every kb_build staging path ends by
    writing this receipt; without it the server would boot dense-only with
    graph features off.
    """
    import importlib.util
    import sys
    ki = sys.modules.get("td_kb_integrity")
    if ki is None:
        p = Path(__file__).resolve().parents[1] / "MCP" / "server_core" / "kb_integrity.py"
        spec = importlib.util.spec_from_file_location("td_kb_integrity", str(p))
        ki = importlib.util.module_from_spec(spec)
        sys.modules["td_kb_integrity"] = ki
        spec.loader.exec_module(ki)
    rp = ki.write_receipt(Path(out_dir), source=source)
    print(f"[receipt] {('wrote ' + str(rp)) if rp else 'no pickled artifacts found - nothing to receipt'}")
    return rp


def _norm(s: Optional[str]) -> str:
    """Comparison key identical to predicates._norm: lowercase, alnum only."""
    return re.sub(r"[^a-z0-9]", "", str(s).lower()) if s else ""


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


# ---------------------------------------------------------------------------
# Chroma metadata coercion — byte-compatible with the shipped pipeline.
# ---------------------------------------------------------------------------
def coerce_meta(meta: dict) -> dict:
    out: dict[str, Any] = {}
    for k, v in (meta or {}).items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            out[k] = v
        elif isinstance(v, (list, tuple, set)):
            out[k] = "|".join(str(x) for x in v)
        elif isinstance(v, dict):
            out[k] = json.dumps(v, ensure_ascii=False, sort_keys=True)
        else:
            out[k] = str(v)
    return out


# ---------------------------------------------------------------------------
# Tuplet param grounding — inject value-bearing COMPONENTS for null-default
# headers from the live-TD capture (operator_ground_truth/params). The wiki
# documents a multi-value param as ONE value-less grouping header (Lag CHOP `lag`,
# default null); the real defaults live on the captured components `lag1`/`lag2`
# (=0.2). Adding those component entries lets the parameter_group chunk show real
# defaults AND lets get_parameter_detail('Lag CHOP','lag1') resolve at runtime
# (wiki_parameters is keyed by code). Mirrors the suffix convention in
# eval/tool_coverage.ParamDefaults.resolve / build_gate (header -> header+'1','2',…).
# Additive + orthogonal to the build-gate's code regrounding (it renames existing
# codes; this only ADDS components), so the two compose without conflict.
# ---------------------------------------------------------------------------
def _gt_params(family: str, name: str) -> dict:
    """Live-TD param specs for an operator, or {} if no capture file."""
    f = PARAMS_GT / f"{family}_{str(name).replace(' ', '_')}_defaults.json"
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("parameters") or {}
    except Exception:
        return {}


# Letter-suffixed tuplets: TD names the components of a grouped parameter with
# letters as often as with numbers (t -> tx/ty/tz, color -> colorr/g/b,
# resolution -> resolutionw/h). Tried in this order; the longest run the capture
# confirms wins, and a tie between two different runs is left alone.
TUPLET_LETTER_SUFFIXES: tuple[tuple[str, ...], ...] = (
    ("x", "y", "z", "w"), ("r", "g", "b", "a"), ("u", "v", "w"), ("w", "h"))


def _letter_components(code: str, gtp: dict) -> list[str]:
    """Component codes of a letter-suffixed group, confirmed by the capture.

    A run counts only while each component is captured with a real default AND
    carries the first component's label and page: TD gives every member of a
    parameter group the group's label, so two unrelated parameters that merely
    end in x/y never pass (the names alone are never the evidence). The label
    check also stops at a sibling that only looks like a member, e.g.
    `blendconstanta` ("Blend Constant Alpha") after blendconstantr/g/b."""
    runs: list[list[str]] = []
    for suffixes in TUPLET_LETTER_SUFFIXES:
        run: list[str] = []
        for s in suffixes:
            spec = gtp.get(f"{code}{s}")
            if not isinstance(spec, dict) or spec.get("default") is None:
                break
            if run:
                first = gtp[run[0]]
                if (spec.get("label"), spec.get("page")) != (first.get("label"), first.get("page")):
                    break
            run.append(f"{code}{s}")
        if len(run) >= 2:
            runs.append(run)
    if not runs:
        return []
    best = max(len(r) for r in runs)
    longest = {tuple(r) for r in runs if len(r) == best}
    return list(longest.pop()) if len(longest) == 1 else []


def enrich_tuplets(operators: list[dict]) -> int:
    """Inject tuplet COMPONENTS for null-default header params. Mutates in place;
    returns the number of component entries added. A header qualifies only when its
    own default is None — the value-less wiki grouping (every default-None param is
    also type-None; an empty STRING default like Tablet CHOP `button2`=''/'string'
    is a real param, NOT a header, so it must be excluded) — AND the GT capture has
    `code1` (so op-reference params like Feedback TOP `top` — null but no `top1` —
    get nothing), or else a letter-suffixed run (`tx`/`ty`/`tz`) the capture
    confirms (see _letter_components). A grounded header is marked
    ``tuple_group: true`` with its ``tuple_components``."""
    injected = 0
    for o in operators:
        fam, name = o.get("family"), o.get("name")
        if not fam or not name:
            continue
        params = o.get("parameters")
        if not params:
            continue
        existing = {p.get("code") for p in params}
        gtp = None
        add: list[dict] = []
        for p in params:
            code = p.get("code")
            if not code or p.get("default") is not None or f"{code}1" in existing:
                continue
            if gtp is None:
                gtp = _gt_params(fam, name)
            comps: list[str] = []
            i = 1
            while True:
                spec = gtp.get(f"{code}{i}")
                if not isinstance(spec, dict) or spec.get("default") is None:
                    break
                comps.append(f"{code}{i}")
                i += 1
            if not comps:
                comps = _letter_components(code, gtp)
                if not comps or comps[0] in existing:
                    continue
            for c in comps:
                if c in existing:
                    continue
                spec = gtp[c]
                val = spec.get("value") if isinstance(spec.get("value"), dict) else {}
                add.append({
                    "code": c,
                    "display_name": spec.get("label") or c,
                    "type": val.get("type") or p.get("type"),
                    "default": spec.get("default"),
                    "page": spec.get("page") or p.get("page"),
                    "section": p.get("section"),
                    "source": "ground_truth",
                })
                injected += 1
            p["tuple_group"] = True
            p["tuple_components"] = comps
        if add:
            params.extend(add)
    return injected


# Texts used by more than one entry below (ticket 05).
# C4 8: only a person can use the dialog; the pulse itself was never tried live.
_OUTPUTSHADER_DIALOG = (
    "Never pulse outputshader from a script: it opens a dialog (which then builds a "
    "GLSL MAT and its DATs), and an open dialog blocks every later request.")
# C4 27: measured on a Constant MAT; blending is off by default on every material.
_ALPHA_NEEDS_BLENDING = (
    "An opacity below 1 shows only with blending on (it is off by default); with it "
    "off the surface simply overwrites what is behind it.")


def _fromop_rule(watched: str) -> str:
    """The rule for an Execute DAT's fromop (C4 29); ``watched`` says which
    parameter does pick the watched operator."""
    return (f"{watched} fromop and executeloc affect Tscript only, not where a Python "
            f"callback's op() looks.")


# C4 9, 10: the wiki guide holds these; get_operator_info did not.
_GLSL_TOP_INPUTS = (
    "NOTE: inputs are grouped into one sampler array per texture type (sTD2DInputs, "
    "sTD3DInputs, sTD2DArrayInputs, sTDCubeInputs), not by wire number: with a 2D, a 3D "
    "and a 2D input wired, sTD2DInputs[1] is the third wire. sTDNoiseMap, uTDPass and "
    "uTDOutputInfo are provided, do not declare them. With mode='compute' write the "
    "output with TDImageStoreOutput() and read it with TDImageLoadOutput().")

# Grounded param write-rules the wiki param text omits but a builder MUST know.
# Applied to the registry param descriptions (-> staged operators.json ->
# get_operator_info / get_parameter_detail) and surfaced verbatim in the
# parameter_group chunks by ingest_operators (-> hybrid_search). Source:
# KB/wiki_supplemental/Write_GLSL_POPs.md ("selected for writing in Output
# Attributes"), confirmed live: P[id] = ... without outputattrs='P' fails to
# compile with "'P' : undeclared identifier".
PARAM_RULES: dict[tuple[str, str, str], str] = {
    ("POP", "GLSL POP", "outputattrs"):
        "WRITE RULE: to write an attribute in the shader (e.g. P[id] = ...), that "
        "attribute must be selected here — set outputattrs='P' to write P[id]; "
        "otherwise the shader fails to compile with \"'P' : undeclared identifier\".",
    ("POP", "GLSL Advanced POP", "ptoutputattrs"):
        "WRITE RULE: to write a point attribute in the shader (e.g. P[id] = ...), "
        "it must be selected here; otherwise the shader fails to compile with "
        "\"'P' : undeclared identifier\".",
    # --- migrated from Agents/expertise (2026-07-02 review; sources noted) ---
    ("COMP", "Geometry COMP", "instanceactive"):
        "Per-instance active SELECTOR (StrMenu naming an attribute), NOT an on/off "
        "switch — a boolean here makes TD hunt for an attribute literally named "
        "'True'. Enable instancing with the 'instancing' toggle; leave this unset "
        "unless gating per-instance visibility by attribute.",  # PROB-015
    ("CHOP", "POP to CHOP", "pop"):
        "Reads its source POP via this op-reference param (a param-plug, not a "
        "wired input).",  # td-builder-howto gotcha, live-verified in run1
    ("CHOP", "POP to CHOP", "attribscope"):
        "Set attribscope='*' together with scope='*' or channels can come through "
        "empty.",
    ("CHOP", "POP to CHOP", "scope"):
        "Set scope='*' together with attribscope='*' to receive all channels.",
    ("CHOP", "Speed CHOP", "timeslice"):
        "Continuous accumulation requires Time Slice ON (the live default, verified "
        "2026-07-02) — turning it off breaks accumulation across frames.",
    # --- ticket 05: facts checked against the KB or live on 2025.33550. "C4 n" is the
    # row of the check; "33550 only" was seen on that build alone. ---
    ("CHOP", "Shuffle CHOP", "method"):
        "method='spliteveryn' with nval=2 puts even and odd samples into two channels.",  # C4 22
    ("CHOP", "POP to CHOP", "downloadtype"):  # ticket 43 F8, 33550 only
        "With the default 'nextframe' the channels show the previous values until this CHOP "
        "cooks again: one cook(force=True) of it, or downloadtype='immediate', gives the new "
        "ones. The POP itself (points(), bounds(), numPoints()) is never behind.",
    ("CHOP", "Null CHOP", "cooktype"):
        "With cooktype='selective' the operators after the Null recook only when its "
        "values change. The chain above it still cooks as often as before.",  # C4 19
    ("TOP", "Feedback TOP", "format"):
        "Set narrower than the chain (8-bit in a 32-bit float loop), the loop clamps "
        "without a warning. The default 'useinput' takes the format of the Target TOP, "
        "which is safe.",  # C4 14
    ("TOP", "GLSL Multi TOP", "npasses"):
        "Each pass after the first gets the previous output as input 0; uTDPass counts "
        "the passes from 0.",  # C4 2
    ("POP", "GLSL POP", "npasses"):
        "Each pass works on the result of the one before: a shader adding 1 to P with "
        "npasses=3 added 3, with prevpassoutput on and also off.",  # C4 2, 33550 only
    ("MAT", "PBR MAT", "outputshader"): _OUTPUTSHADER_DIALOG,
    ("MAT", "Phong MAT", "outputshader"): _OUTPUTSHADER_DIALOG,
    ("MAT", "Constant MAT", "alpha"): _ALPHA_NEEDS_BLENDING,
    ("MAT", "Point Sprite MAT", "alpha"): _ALPHA_NEEDS_BLENDING,
    ("MAT", "Wireframe MAT", "alpha"): _ALPHA_NEEDS_BLENDING,
    ("MAT", "PBR MAT", "alphafront"): _ALPHA_NEEDS_BLENDING,
    ("MAT", "Phong MAT", "alphafront"): _ALPHA_NEEDS_BLENDING,
    ("DAT", "Text DAT", "language"):
        "A Text DAT made by script starts at language='text' (plain text), so set "
        "'python' or 'glsl' when making a code DAT.",  # C4 28, 33550 only
    ("DAT", "CHOP Execute DAT", "fromop"):
        _fromop_rule("Not the CHOP this DAT watches: that is chop."),
    ("DAT", "DAT Execute DAT", "fromop"):
        _fromop_rule("Not the DAT this DAT watches: that is dat."),
    ("DAT", "OP Execute DAT", "fromop"):
        _fromop_rule("Not the operator this DAT watches: that is op."),
    ("DAT", "Parameter Execute DAT", "fromop"):
        _fromop_rule("Not the operator this DAT watches: that is op."),
    ("DAT", "Panel Execute DAT", "fromop"):
        _fromop_rule("Not the panel this DAT watches: that is panels."),
    ("DAT", "Execute DAT", "fromop"): _fromop_rule("This DAT watches no operator."),
}

# Op-level summary notes (appended to the operator summary): live-behavior facts
# a builder must know that no single param carries.
OP_SUMMARY_NOTES: dict[tuple[str, str], str] = {
    ("COMP", "Geometry COMP"):
        "NOTE: a live-created Geometry COMP ships with a default torus1 child "
        "(render flag ON) that renders/instances alongside your geometry — destroy "
        "it after live-create. Offline-built .tox geos have no torus1. "  # PROB-017
        "POPs made by script inside it start with render and display off: turn render on "
        "for the output POP, or the render stays empty with no error.",  # C4 4, 33550 only
    # --- ticket 05: see the note on ticket 05 in PARAM_RULES ---
    ("CHOP", "Lookup CHOP"):
        "NOTE: input 0 is the index, input 1 the table; index1 and index2 set the index "
        "range that spans the table. The default cyclic='auto' can treat a plain table as "
        "cyclic: 0.5 into an 11-sample ramp from 0 to 10 gave 5.5, not 5. Set cyclic='no' "
        "for an ordinary table.",  # C4 21
    ("CHOP", "Math CHOP"):
        "NOTE: the Mult-Add page gives (input + preoff) * gain + postoff. chanop='len' gives "
        "the length of the channels as a vector (3, 4, 0 gives 5).",  # C4 20
    ("CHOP", "Function CHOP"):
        "NOTE: func='atan2' and func='pow' take two inputs. Input 0 is the y value (atan2) "
        "or the base (pow); input 1 is the x value or the exponent.",  # C4 20
    ("CHOP", "Expression CHOP"):
        "NOTE: it evaluates every sample in Python: on 20,000 samples about 90 times the "
        "cost of a Math CHOP doing the same sum, up to about 175 times with a conditional. "
        "Use a Math or Function CHOP where one does the job.",  # C4 24
    ("CHOP", "Timer CHOP"):
        "NOTE: segments can come from a table (segdat); with deferpars on, parameter "
        "changes wait for the next Initialize. ondone picks what happens at the end: "
        "donothing, reinit, restart or restartnoinit. Its callbacks DAT has onInitialize "
        "(return a number above 0 to be called again that many frames later), onStart, "
        "whileTimerActive, onDone and others. Chain timers by pulsing the next one's "
        "start.",  # C4 25
    ("CHOP", "Feedback CHOP"):
        "NOTE: on its first cook it has no channels, so seed the loop.",  # C4 19
    ("TOP", "GLSL TOP"): _GLSL_TOP_INPUTS,
    ("TOP", "GLSL Multi TOP"): _GLSL_TOP_INPUTS,
    ("MAT", "GLSL MAT"):
        "NOTE: these built-ins need no declaration: uTDMats[], uTDCamInfos[], uTDLights[], "
        "uTDEnvLights[], TDCameraIndex(), TDCheckDiscard(), TDFog(), TDDither(), "
        "TDLightingPBR(), TDEnvLightingPBR().",  # C4 7; lights and PBR: the wiki guide only
    ("MAT", "PBR MAT"): "NOTE: " + _OUTPUTSHADER_DIALOG,
    ("MAT", "Phong MAT"): "NOTE: " + _OUTPUTSHADER_DIALOG,
    ("TOP", "Script TOP"):
        "NOTE: copyNumpyArray() from outside onCook fails unless the TOP is locked, or "
        "modoutsidecook is on and the TOP has cooked once since.",  # C4 30, 33550 only
    ("COMP", "Annotate COMP"):  # C4 38, 33550 only
        "NOTE: its text is in Titletext and Bodytext; its size is the node's nodeWidth and "
        "nodeHeight, not a parameter. With Mode='networkbox' it becomes a utility operator, "
        "invisible to op(), .children and a plain findChildren(): "
        "findChildren(includeUtility=True) finds it, and destroy() works. create() did not "
        "keep the name asked for ('ann' became 'annotate1'), so read the name back.",
}

# Registry python_class corrections. First two live-verified 2026-07-02
# (type(n).__name__ in TD 2025.32820): the shipped registry carried
# serialDAT_Class for all three serial-ish ops, which collided their derived
# build-token aliases. The remaining six are the same wiki-parse defect (the
# parser grabbed a related page's class or a prose fragment); corrected values
# verified against the offline wiki class pages (Learn/OfflineHelp, e.g.
# ExecuteDAT_Class.htm title "executeDAT Class").
PYTHON_CLASS_FIXES: dict[tuple[str, str], str] = {
    ("CHOP", "Hokuyo CHOP"): "hokuyoCHOP_Class",
    ("CHOP", "Serial CHOP"): "serialCHOP_Class",
    ("DAT", "CHOP Execute DAT"): "chopexecuteDAT_Class",   # was "default python method placeholders"
    ("DAT", "Execute DAT"): "executeDAT_Class",            # was "default python method placeholders"
    ("DAT", "OSC In DAT"): "oscinDAT_Class",               # was "Peer Class"
    ("DAT", "UDP In DAT"): "udpinDAT_Class",               # was "Peer Class"
    ("SOP", "Script SOP"): "scriptSOP_Class",              # was "Point Class"
    ("DAT", "SOP to DAT"): "soptoDAT_Class",               # was "Point Class"
}

# Wrong-token prose fixes: the Script CHOP/DAT/SOP wiki summaries say the docked
# callback is `cook`, but the correct (and stub-emitted) callback is `onCook`.
# TARGETED phrases only — a blind replace('cook','onCook') would corrupt every
# existing 'onCook' to 'ononCook' and mangle unrelated words ("re-cook").
SUMMARY_FIXES: list[tuple[str, str]] = [
    ("methods: cook ,", "methods: onCook ,"),
    ("methods: cook,", "methods: onCook,"),
    ("The cook method", "The onCook method"),
    # Script SOP phrases the same drift with parentheses
    ("methods: cook() ,", "methods: onCook() ,"),
    ("The cook() method", "The onCook() method"),
]


def enrich_param_rules(operators: list[dict]) -> int:
    """Apply PARAM_RULES (param descriptions), SUMMARY_FIXES + OP_SUMMARY_NOTES
    (summaries) and PYTHON_CLASS_FIXES (registry identity) in place; returns the
    number of edits. Idempotent (skips text already present/corrected)."""
    applied = 0
    for o in operators:
        fam, name = o.get("family"), o.get("name")
        for p in o.get("parameters", []) or []:
            rule = PARAM_RULES.get((fam, name, p.get("code")))
            if rule and rule not in (p.get("description") or ""):
                p["description"] = ((p.get("description") or "").rstrip() + " " + rule).strip()
                applied += 1
        summ = o.get("summary") or ""
        fixed = summ
        for old, new in SUMMARY_FIXES:
            if old in fixed:
                fixed = fixed.replace(old, new)
        note = OP_SUMMARY_NOTES.get((fam, name))
        if note and note not in fixed:
            fixed = (fixed.rstrip() + " " + note).strip()
        if fixed != summ:
            o["summary"] = fixed
            applied += 1
        pyc = PYTHON_CLASS_FIXES.get((fam, name))
        if pyc and o.get("python_class") != pyc:
            o["python_class"] = pyc
            applied += 1
    return applied


# Populated python_class values that are live-verified WRONG (board GT5).
#
# Every entry below was arbitrated by INSTANTIATING the operator in TouchDesigner
# 099.2025.32820 and reading `type(n).__name__` -- not by reading a doc page. That
# matters: the shipped offline help is not a usable authority for classes (1,442
# `*_Class` page names are referenced, only 656 ship), and for `Alembic In POP`
# the doc page title "alembicPOP Class" actively CONTRADICTS the live class
# `alembicinPOP`. Documentation lost; the running application won.
#
# All 24 probes returned type(n).__name__ == OPType == n.OPType with n.family
# matching the KB, so the derived `<OPType>_Class` is correct for each. The KB
# values they replace are wiki-parse debris -- the parser grabbed a neighbouring
# page's class or a fragment of prose ('send MIDI messages', 'points', 'Par',
# '<code>.sendOSC()</code>').
#
# This is an ALLOWLIST, not a rule. A populated value that disagrees with the
# derivation and is NOT listed here is REPORTED, never overwritten -- so a future
# operator whose class genuinely diverges from its OPType surfaces as a finding
# instead of being silently clobbered.
#
# WHY 24 AND NOT THE 26 MEASURED BEFORE GT1: regenerating the ground truth
# dissolved two of them, and neither was fixed by hand.
#   * "Build a List COMP" is a fossil -- it left the ground truth with the
#     census regeneration, so there is nothing left to disagree with.
#   * "Art-Net DAT" was a FALSE mismatch: the wiki scrape's malformed
#     `art-netDAT` token derived `art-netDAT_Class`, while the KB already held
#     the correct `artnetDAT_Class`. The census supplies the real OPType
#     (`artnetDAT`), so the two now agree.
# Re-measured both ways against the same KB: 26 vs the old 685-entry file, 24 vs
# the census-derived one, with ZERO new mismatches introduced by the regeneration.
PYTHON_CLASS_OVERWRITE_VERIFIED: dict[tuple[str, str], str] = {
    ("POP", "Alembic In POP"): "alembicinPOP_Class",        # was alembicPOP_Class (doc-page title, wrong)
    ("CHOP", "Audio VST CHOP"): "audiovstCHOP_Class",       # was "send MIDI messages"
    ("DAT", "FIFO DAT"): "fifoDAT_Class",                   # was "DAT Class"
    ("DAT", "Keyboard In DAT"): "keyboardinDAT_Class",      # was "python callback in the attached script"
    ("TOP", "Lens Distort TOP"): "lensdistortTOP_Class",    # was "kinectazureTOP class"
    ("CHOP", "MIDI Out CHOP"): "midioutCHOP_Class",         # was "midioutCHOP Class" (space, not underscore)
    ("DAT", "Multi Touch In DAT"): "multitouchinDAT_Class", # was PanelCOMP_Class
    ("TOP", "Nvidia Flex TOP"): "nvidiaflexTOP_Class",      # was flexTOP_Class
    ("COMP", "Nvidia Flow Emitter COMP"): "nvidiaflowemitterCOMP_Class",  # was flowEmitterCOMP_Class
    ("TOP", "Nvidia Flow TOP"): "nvidiaflowTOP_Class",      # was flowTOP_Class
    ("DAT", "OP Execute DAT"): "opexecuteDAT_Class",        # was "matching python method"
    ("DAT", "OSC Out DAT"): "oscoutDAT_Class",              # was "<code>.sendOSC()</code>"
    ("CHOP", "Panel CHOP"): "panelCHOP_Class",              # was "PanelCOMP Class"
    ("DAT", "Panel Execute DAT"): "panelexecuteDAT_Class",  # was "default python method"
    ("CHOP", "Parameter CHOP"): "parameterCHOP_Class",      # was "Par Class"
    ("DAT", "ParGroup Execute DAT"): "pargroupexecuteDAT_Class",  # was "Par"
    ("SOP", "Point SOP"): "pointSOP_Class",                 # was "PointSOP Class"
    ("COMP", "Replicator COMP"): "replicatorCOMP_Class",    # was "parameter"
    ("CHOP", "Script CHOP"): "scriptCHOP_Class",            # was "CHOP Class"
    ("TOP", "Script TOP"): "scriptTOP_Class",               # was "TOP Class"
    ("SOP", "Sprinkle SOP"): "sprinkleSOP_Class",           # was "points"
    ("CHOP", "Stype Out CHOP"): "stypeoutCHOP_Class",       # was "Timecode Class"
    ("CHOP", "Timecode CHOP"): "timecodeCHOP_Class",        # was "Timecode object"
    ("DAT", "WebRTC DAT"): "webrtcDAT_Class",               # was "WebrtcDAT Class"
}


def enrich_python_class(operators: list[dict],
                        gt_by_fam_name: dict[tuple[str, str], str]) -> tuple[int, int, list]:
    """Backfill/repair `python_class` from the live-census ground truth (board GT5).

    164 of 663 KB operators carry no python_class, 73 of them POPs. That is not a
    fact about TouchDesigner -- every one of those operators HAS a class. It is a
    scrape artifact: the KB harvested class names from offline-help class pages,
    and that mirror ships under half the pages it references (104 of the missing
    are POP classes), so operators whose page was absent were left null.

    Returns (filled, corrected, unverified_mismatches):
      * filled     -- null -> derived `<OPType>_Class`. Purely additive.
      * corrected  -- a populated-but-wrong value replaced, ONLY for entries on
                      the live-verified PYTHON_CLASS_OVERWRITE_VERIFIED allowlist.
      * unverified -- populated values that disagree with the derivation and are
                      NOT allowlisted. Reported to the caller, never written.

    Fossils stay null on purpose: they are absent from the census (not creatable),
    so there is nothing to derive, and inventing `cudaTOP_Class` for an operator
    that cannot be created is exactly the fabrication this wave removes.

    Idempotent. Must run BEFORE the pyclass_to_n / by_pyclass indexes are built,
    or those indexes see the pre-backfill values.
    """
    filled = corrected = 0
    unverified: list[tuple[str, str, str, str]] = []
    for o in operators:
        fam, name = o.get("family"), o.get("name")
        tdc = gt_by_fam_name.get((fam, _norm(name)))
        if not tdc:
            continue                      # fossil / not in the census -- leave as is
        derived = tdc + "_Class"
        current = o.get("python_class")
        if not current:
            o["python_class"] = derived
            filled += 1
        elif current != derived:
            override = PYTHON_CLASS_OVERWRITE_VERIFIED.get((fam, name))
            if override:
                # The allowlist is the reviewed artifact; assert it agrees with the
                # derivation so the two cannot silently drift apart.
                if override != derived:
                    raise ValueError(
                        f"PYTHON_CLASS_OVERWRITE_VERIFIED[{fam!r},{name!r}] is "
                        f"{override!r} but the census derives {derived!r} -- "
                        f"re-arbitrate against live TD before changing either.")
                o["python_class"] = override
                corrected += 1
            else:
                unverified.append((fam, name, current, derived))
    return filled, corrected, unverified


def enrich_docked_dats(operators: list[dict]) -> int:
    """Attach a LIGHTWEIGHT per-op docked-DAT summary from the live-TD harvest
    (operator_ground_truth/docked_dats/docked_dats_ground_truth.json) so the
    registry + retrieval answer "what ships docked to this op, and where is its
    default template". Full stubs stay in the deduped defaults store (staged as
    docked_contents.json); creation-time specs stay in KB/docked_dats.json."""
    gt_path = GT / "docked_dats" / "docked_dats_ground_truth.json"
    if not gt_path.exists():
        return 0
    gt = json.loads(gt_path.read_text(encoding="utf-8")).get("operators", {})
    applied = 0
    for o in operators:
        rec = gt.get(o.get("name") or "")
        if not rec or o.get("family") != rec.get("family"):
            continue
        o["docked_dats"] = [
            {k: v for k, v in d.items() if k in
             ("suffix", "optype", "kind", "host_params", "language", "default_md5", "chars")}
            for d in rec.get("docked", [])
        ]
        applied += 1
    return applied


# ---------------------------------------------------------------------------
# Identity registry — the ground-truth join (operator_ground_truth + operators.json).
# ---------------------------------------------------------------------------
class Identity:
    """Authoritative operator identity, loaded once and shared by every ingester.

    operators.json is already GT-merged (params carry typed defaults with
    source='ground_truth'); operator_types.json supplies the real ``.n`` create
    token (td_create) joined by python_class. The canonical display name is the
    SPACED operators.json name — never the underscored wiki-title form.
    """

    def __init__(self):
        # Prefer the build-gate's regrounded registry (live-TD corrected); fall back
        # to the shipped operators.json so the build still runs without the gate.
        self.source_path = REGROUNDED if REGROUNDED.exists() else (SHIPPED_KB / "operators.json")
        oj = json.loads(self.source_path.read_text(encoding="utf-8"))
        self.raw: dict = oj                       # full dict (classes/concepts/metadata) for emit
        self.operators: list[dict] = oj["operators"]
        self.classes: list = oj.get("classes", [])
        self.concepts: list = oj.get("concepts", [])

        # Ground null-default tuplet headers to their value-bearing components
        # (mutates self.operators AND self.raw, since raw["operators"] is the same
        # list) so BOTH the parameter_group chunks and the emitted operators.json
        # carry e.g. lag1/lag2=0.2.
        self.tuplets_injected: int = enrich_tuplets(self.operators)
        # The owner-approved corrections for the census build (kb_build/
        # corrections.py): after the tuplets, so a corrected group keeps its
        # measured members; before the rules, docked DATs and class backfill,
        # which then see the corrected names and the new operators.
        import corrections
        data, measured, helpdoc = load_corrections()
        gt = json.loads(operator_types_path().read_text(encoding="utf-8"))
        pages = {(fam, _norm(e.get("name"))): e.get("name")
                 for fam, es in (gt.get("operators") or {}).items() for e in es}
        # The census lists an operator when operator_types.json (generated from
        # it; build_kb.preflight checks they agree) names it, or names the
        # create token of the registry record's python_class.
        creatable = {e.get("td_create") for es in (gt.get("operators") or {}).values()
                     for e in es if e.get("td_create")}
        pyclass = {(o.get("family"), o.get("name")): o.get("python_class")
                   for o in self.operators}

        def in_census(fam: str, name: str) -> bool:
            pc = pyclass.get((fam, name)) or ""
            return ((fam, _norm(name)) in pages
                    or (pc.endswith("_Class") and pc[:-6] in creatable))
        self.corrections: dict[str, int]
        self.retired: set[tuple[str, str]]
        self.corrections, self.retired = corrections.apply(
            self.operators, data, measured,
            param_description=helpdoc.param_description, summary=helpdoc.summary,
            page_of=lambda fam, name: pages.get((fam, _norm(name))),
            in_census=in_census)
        # Grounded write-rules + wrong-token prose fixes (same mutate-raw contract)
        self.param_rules_applied: int = enrich_param_rules(self.operators)
        # Live-harvested docked-DAT summaries (same mutate-raw contract)
        self.docked_attached: int = enrich_docked_dats(self.operators)

        # Ground truth is loaded BEFORE the indexes below because the
        # python_class backfill feeds them -- build them first and they capture
        # the pre-backfill nulls.
        self.pyclass_to_n: dict[str, str] = {}
        self.name_norm_to_n: dict[str, str] = {}
        gt_by_fam_name: dict[tuple[str, str], str] = {}
        for fam, entries in (gt.get("operators") or {}).items():
            for e in entries:
                tdc = e.get("td_create")
                nm = e.get("name")
                if tdc:
                    self.pyclass_to_n[tdc + "_Class"] = tdc
                    if nm:
                        self.name_norm_to_n[_norm(nm)] = tdc
                        gt_by_fam_name[(fam, _norm(nm))] = tdc

        # GT5: backfill the 150 census-resolvable python_class nulls and repair the
        # 24 live-verified wrong values (same mutate-raw contract as the enrichers
        # above, so the emitted operators.json carries them).
        (self.python_class_filled,
         self.python_class_corrected,
         self.python_class_unverified) = enrich_python_class(self.operators, gt_by_fam_name)

        self.by_pyclass: dict[str, dict] = {}
        self.by_name_norm: dict[str, dict] = {}
        for o in self.operators:
            pc = o.get("python_class")
            if pc:
                self.by_pyclass[pc] = o
            self.by_name_norm[_norm(o.get("name"))] = o

        # The creatable set a create token must belong to: the live census
        # (operator_types.json is generated from it and preflight holds the two
        # equal); the generated file's tokens stand in when no census is present.
        self.census: dict[str, list[str]] = census_operators()
        self.census_tokens: set[str] = (
            {t for ts in self.census.values() for t in ts} or set(self.pyclass_to_n.values()))
        # Operators the build gives NO create token (fossils / not creatable).
        # build_kb prints them, so a missing token is reported, never silent.
        self.n_token_missing: list[tuple[str, str, str]] = [
            (o.get("family") or "", o.get("name") or "", o.get("python_class") or "")
            for o in self.operators if o.get("name") and self.n_token(o) is None]

    def n_token(self, o: dict) -> Optional[str]:
        """The builder ``.n`` create token (OPType) for an operators.json record,
        or None when the live census does not know one.

        From operator_types.json via python_class, else via the name, and only
        if the census lists it. Never derived by stripping ``_Class``: a retired
        operator keeps its class (`freedCHOP_Class`) after its create token is
        gone, so that fallback invented tokens TouchDesigner cannot create.
        """
        nt = (self.pyclass_to_n.get(o.get("python_class") or "")
              or self.name_norm_to_n.get(_norm(o.get("name"))))
        return nt if nt and nt in self.census_tokens else None

    def identity_meta(self, o: dict) -> dict:
        """Canonical identity fields for any operator-bearing chunk."""
        return {
            "name": o.get("name"),                 # SPACED canonical (never underscored)
            "operator_name": o.get("name"),
            "family": o.get("family"),
            "python_class": o.get("python_class"),
            "n_token": self.n_token(o),
        }


# ---------------------------------------------------------------------------
# Row helper — one place that guarantees the meta contract.
# ---------------------------------------------------------------------------
def make_row(rid: str, text: str, ctype: str, store: str,
             meta: Optional[dict] = None, parent: Optional[str] = None) -> dict:
    m = dict(meta or {})
    m["type"] = ctype                  # predicates read meta.type (NOT chunk_type)
    m["__source_store"] = store
    m["parent_chunk"] = parent         # persisted in meta (fixes the dropped-hierarchy bug)
    return {"id": rid, "text": text, "chunk_type": ctype, "parent_chunk": parent, "meta": m}


# ---------------------------------------------------------------------------
# Embedding — the ONE encode path shared by the build (build_vector_db) and the
# Phase-3 re-embed (reembed.py), so determinism + the normalize regime live in a
# single place. ``normalize=True`` writes unit-norm passage vectors (the cosine
# regime: ranking by Chroma's squared-L2 then equals ranking by cosine); the
# default ``False`` reproduces the shipped MiniLM build byte-for-byte (passing
# ``normalize_embeddings=False`` is identical to omitting it).
# ---------------------------------------------------------------------------
def _encode(model, texts, normalize: bool = False, batch_size: int = 256, threads: int = 1):
    """``threads`` = torch intra-op thread count for the forward pass. Default 1 keeps
    ``build_vector_db``'s canonical single-thread reproducibility; the Phase-3 re-embed
    passes a higher count because passage embedding is a one-shot build artifact and the
    QUERY-side determinism that matters for the eval is pinned by the harness, not here —
    so multi-thread passage embedding is safe and ~10x faster on the larger models."""
    try:
        import torch
        if threads and threads > 0:
            torch.set_num_threads(threads)
    except Exception:
        pass
    return model.encode(texts, convert_to_numpy=True, show_progress_bar=False,
                        batch_size=batch_size, normalize_embeddings=normalize)


# ---------------------------------------------------------------------------
# Vector DB build — replicates the shipped search_docs round-trip exactly.
# ---------------------------------------------------------------------------
def build_vector_db(rows: list[dict], out_dir: Path,
                    collection: str = COLLECTION, model_id: str = MODEL_ID,
                    batch: int = 512, normalize: bool = False) -> int:
    import shutil
    import chromadb
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_id)
    import chunking                      # here, not at the top: chunking imports this module
    chunking.check_window(model, model_id)   # before the old vector_db is deleted
    texts = [r["text"] for r in rows]
    embs = _encode(model, texts, normalize=normalize)

    vdb = out_dir / "vector_db"
    if vdb.exists():
        shutil.rmtree(vdb)
    vdb.mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(path=str(vdb))
    coll = client.create_collection(collection)   # default L2 space, matching shipped

    # disambiguate duplicate ids; keep the original id in meta.orig_id (shipped behavior)
    seen: dict[str, int] = {}
    ids: list[str] = []
    for r in rows:
        rid = r["id"]
        c = seen.get(rid, 0)
        ids.append(rid if c == 0 else f"{rid}__dup{c}")
        seen[rid] = c + 1

    for i in range(0, len(rows), batch):
        j = min(i + batch, len(rows))
        coll.upsert(
            ids=ids[i:j],
            embeddings=[e.tolist() for e in embs[i:j]],
            documents=texts[i:j],
            metadatas=[{**coerce_meta(r["meta"]), "orig_id": r["id"]} for r in rows[i:j]],
        )
    return coll.count()
