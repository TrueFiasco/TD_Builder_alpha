"""Agents/expertise/*.yaml must not name operators that do not exist (W3 Census Lock).

HERMETIC: parses tracked YAML against the tracked census. pyyaml is in
.github/requirements-light.txt, so both ci.yml lanes have it. Unmarked -- no KB.

WHY THIS IS IN SCOPE despite the wave's "no KB content change" bar: that bar
protects the VECTOR STORE, because changing chunk text forces a re-embed. These
files are prompt-side expertise -- unchunked, unembedded, loaded by the agent
layer. Editing them costs one diff and zero embedding compute, so the bar's
rationale does not reach them.

WHAT THE CENSUS EXPOSED HERE. `td_operators.yaml` carried 7 fabricated POP
entries with the giveaway `python_class: ''`, and `td_network_patterns.yaml`
carried a `particle_system` design pattern whose FOUR operator types
(addPOP / sourcePOP / forcePOP / renderPOP) and container (geoCOMP) are all
non-existent -- a wholly fabricated network shipped with `confidence: 0.8`. A
model retrieving it was guaranteed to fail, having already spent a turn planning
around it.

The runtime does pre-validate operator types at build time
(mcp_server.py:2511), so these were caught eventually -- but only after the
model had committed to them. Removing the source is the actual fix.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

EXPERTISE = REPO / "Agents" / "expertise"
CENSUS = json.loads(
    (REPO / "eval" / "ground_truth" / "td_census.json").read_text(encoding="utf-8"))
CENSUS_TYPES = {t for names in CENSUS["operators"].values() for t in names}

PHANTOM_TOKENS = [
    "sourcePOP", "attractorPOP", "dragPOP", "collisionPOP", "killPOP",
    "addPOP", "velocityPOP", "analyzeDAT", "fuseSOP", "mirrorSOP",
    "normalsSOP", "scatterSOP", "gradientTOP",
]
PHANTOM_NAMES = [
    "Source_POP", "Attractor_POP", "Drag_POP", "Collision_POP", "Kill_POP",
    "Add_POP", "Velocity_POP",
]

# td_file_formats.yaml deliberately RECORDS a failure
# ("dragPOP: Bad node type POP:drag - no ground truth available"). Documenting
# that something does not work is correct and useful; it is not an assertion
# that the operator exists.
DOCUMENTS_FAILURES = {"td_file_formats.yaml"}


def _yaml_files():
    return sorted(p for p in EXPERTISE.glob("*.yaml")
                  if p.name not in DOCUMENTS_FAILURES)


def _walk(node, path="$"):
    """Yield (path, dict) for every mapping in the tree."""
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


@pytest.mark.parametrize("path", _yaml_files(), ids=lambda p: p.name)
def test_no_phantom_operator_named(path):
    text = path.read_text(encoding="utf-8")
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        for tok in PHANTOM_TOKENS + PHANTOM_NAMES:
            if tok in line:
                hits.append(f"{path.name}:{i}: {line.strip()[:100]}")
    assert hits == [], (
        "these operators do not exist in TouchDesigner 099.2025.32820 "
        "(absent from the live families[] registry AND from the shipped offline "
        "help):\n  " + "\n  ".join(hits))


def test_every_operator_reference_in_network_patterns_is_creatable():
    """Every place a pattern NAMES an operator must name a real one.

    Two shapes carry operator names, and the first version of this test only
    covered one of them:

      * NODE SPECS -- a mapping with both `name` and `type` (a hierarchy entry)
      * PARAMETER SPECS -- a mapping with an `operator:` key (a parameters entry)

    Covering only node specs let `sliderCHOP` and `choptosopSOP` survive in
    `parameters:` blocks of the very patterns whose hierarchies had just been
    respelled -- internally contradictory, and structurally invisible to the
    guard. Widened so that cannot recur.

    The bare key `type` is deliberately NOT swept on its own: it also carries
    connection kinds ('wire', 'expression'), path kinds ('relative sibling') and
    GLSL template kinds ('fragment_shader'), none of which are operators.

    SCOPED TO `design_patterns`, which holds concrete buildable specs. The
    sibling `workflows` section is prose guidance and names operators
    conversationally -- `operator: "analyze"`, `"beat"`, `"geometry"`, and
    chains like "particle SOP" / "popnet" -- so holding it to OPType spelling
    would be a category error. It is the same split that governed deleting
    `design_patterns.particle_system` (fabricated, concrete, unbuildable) while
    leaving `workflows.particle_system` (prose, self-labelled
    `validated: false`) alone.
    """
    doc = yaml.safe_load(
        (EXPERTISE / "td_network_patterns.yaml").read_text(encoding="utf-8"))
    bad = []
    for path, node in _walk(doc.get("design_patterns") or {}, "$.design_patterns"):
        # node spec: {name, type, ...}
        if "name" in node and "type" in node:
            t = node.get("type")
            if isinstance(t, str) and t and t not in CENSUS_TYPES:
                bad.append(f"{path}: name={node['name']!r} type={t!r}")
        # parameter spec: {operator, param, value, ...}
        op = node.get("operator")
        if isinstance(op, str) and op and op not in CENSUS_TYPES:
            bad.append(f"{path}: operator={op!r} param={node.get('param')!r}")
    assert bad == [], (
        "these references name operators that are not creatable in the census -- "
        "a pattern containing them cannot build:\n  " + "\n  ".join(bad))


def test_no_phantom_spelling_survives_anywhere_in_network_patterns():
    """Belt-and-braces over the structured check above: a raw text sweep for the
    specific wrong spellings this wave corrected, so they cannot reappear in a
    shape the parser-based test does not model (prose `cause:`/`fix:` guidance
    named `geoCOMP` too, and that teaches the wrong token just as effectively)."""
    text = (EXPERTISE / "td_network_patterns.yaml").read_text(encoding="utf-8")
    wrong = ["sliderCHOP", "buttonCHOP", "choptosopSOP", "geoCOMP",
             "addPOP", "sourcePOP", "forcePOP", "renderPOP"]
    hits = [f"{w} (line {i})"
            for i, line in enumerate(text.splitlines(), 1)
            for w in wrong if w in line]
    assert hits == [], "corrected spellings reappeared:\n  " + "\n  ".join(hits)


def test_phantom_free_files_still_reference_real_operators():
    """Guard against the removal being over-broad: the POP family must still be
    described. A test that passes because the content is gone is not a pass."""
    text = (EXPERTISE / "td_operators.yaml").read_text(encoding="utf-8")
    for real in ["Noise_POP", "Transform_POP", "Null_POP"]:
        assert real in text, f"{real} should still be documented"


# ---------------------------------------------------------------------------
# Every operator a teaching file LISTS must be creatable in the census.
#
# The checks above sweep for a fixed list of known-bad spellings, so a NEW
# phantom sails through. The ones below derive "real" from the census itself:
# td_operators_v2.yaml's operator_index (which says of itself "All operators in
# operator_index are valid build targets") still listed force / glslcreate /
# linethick POP, and the td_network_analysis skill taught a "Force" POP. None is
# creatable in the census build. The census, not the knowledge base, is truth.
# ---------------------------------------------------------------------------
import re  # noqa: E402

AGENTS = REPO / "Agents"
FAMILIES = tuple(CENSUS["operators"])
CENSUS_LOWER = {t.lower() for t in CENSUS_TYPES}
CENSUS_KEYS = {fam: {t[: -len(fam)].lower() for t in names}
               for fam, names in CENSUS["operators"].items()}

# The right operator spelled another way (display name / builder token against
# OPType) is not a phantom. Each maps to the census OPType it means, and that
# target is itself checked, so an entry cannot outlive its operator.
SPELLING_VARIANTS = {
    "geoCOMP": "geometryCOMP",      # builder token COMP:geo
    "choptodatDAT": "choptoDAT",
}
# Non-creatable OPType-shaped tokens that do not claim an operator exists.
NOT_A_CLAIM = {
    "compTOP": "named as the WRONG alias for compositeTOP",
    "inputCHOP": "a Python member (me.inputCHOP), not an operator",
    "dragPOP": "td_file_formats.yaml records the build FAILURE for it",
}
# Palette component names (cornerPinPOP, referenceCHOP, ...) are .tox files,
# not operators.
SWEEP_EXCLUDE = {"palette_semantic_catalog.yaml"}

_OPTYPE_RX = re.compile(r"\b([a-z][A-Za-z0-9]*(?:%s))\b" % "|".join(FAMILIES))


def _is_creatable(name: str, fam: str) -> bool:
    """`name` is a display name ('Force Radial', 'GLSL_Create_POP') or an
    index token ('forceradial') of family `fam`."""
    n = name.strip()
    for suffix in (f"_{fam}", f" {fam}"):
        if n.endswith(suffix):
            n = n[: -len(suffix)]
    n = re.sub(r"[\s_\-]", "", n).lower()
    if n in CENSUS_KEYS.get(fam, set()):
        return True
    target = SPELLING_VARIANTS.get(f"{n}{fam}")
    return bool(target) and target in CENSUS_TYPES


def test_spelling_variant_targets_are_creatable():
    assert {t for t in SPELLING_VARIANTS.values() if t not in CENSUS_TYPES} == set()
    assert {t for t in NOT_A_CLAIM if t in CENSUS_TYPES} == set(), (
        "now creatable -- drop it from NOT_A_CLAIM")


def test_operator_index_lists_only_creatable_operators():
    doc = yaml.safe_load(
        (EXPERTISE / "td_operators_v2.yaml").read_text(encoding="utf-8"))
    bad = []
    for section in ("operator_index", "sweet_16"):
        for fam, names in (doc.get(section) or {}).items():
            for name in names:
                if not _is_creatable(str(name), fam):
                    bad.append(f"{section}.{fam}: {name!r}")
    assert bad == [], (
        "td_operators_v2.yaml lists operators that are not creatable in the "
        "census:\n  " + "\n  ".join(bad))


def test_operator_index_lists_every_creatable_operator():
    """The designer prompts say: a name that is not in the index does not create.
    An operator the KB has no entry for yet (census_guard.KNOWN_HOLES: the five
    TouchDesigner 2025.33550 added, until the next rebuild) cannot be built either,
    so it joins the index in the change that rebuilds the KB with it."""
    sys.path.insert(0, str(REPO / "scripts"))
    import census_guard
    doc = yaml.safe_load(
        (EXPERTISE / "td_operators_v2.yaml").read_text(encoding="utf-8"))
    census = json.loads((REPO / "eval" / "ground_truth" / "td_census.json")
                        .read_text(encoding="utf-8"))["operators"]
    missing = {fam: sorted({t[:-len(fam)] for t in types if t not in census_guard.KNOWN_HOLES}
                           - {str(n) for n in doc["operator_index"][fam]})
               for fam, types in census.items()}
    assert {f: m for f, m in missing.items() if m} == {}
    listed = {f"{n}{fam}" for fam, names in doc["operator_index"].items() for n in names}
    assert not listed & census_guard.KNOWN_HOLES, "in the index before the KB has it"


def test_operator_catalogue_names_only_creatable_operators():
    doc = yaml.safe_load(
        (EXPERTISE / "td_operators.yaml").read_text(encoding="utf-8"))
    bad = []
    blocks = dict(doc["operators"]["operators"])
    blocks.update({f: v for f, v in doc["operators"].items() if f in FAMILIES})
    for fam, entries in blocks.items():
        for name in entries:
            if name.startswith("_"):
                continue  # _last_updated / _confidence bookkeeping keys
            if not _is_creatable(name, fam):
                bad.append(f"{fam}: {name}")
    assert bad == [], (
        "td_operators.yaml documents operators that are not creatable in the "
        "census:\n  " + "\n  ".join(bad))


def _teaching_files():
    files = [p for p in EXPERTISE.glob("*.yaml") if p.name not in SWEEP_EXCLUDE]
    files += list(AGENTS.rglob("*.md"))
    return sorted(files)


def test_no_optype_shaped_phantom_in_teaching_files():
    hits = []
    for path in _teaching_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            for tok in _OPTYPE_RX.findall(line):
                if tok in CENSUS_TYPES or tok.lower() in CENSUS_LOWER:
                    continue  # exact, or case-only (sopToCHOP)
                if tok in SPELLING_VARIANTS or tok in NOT_A_CLAIM:
                    continue
                rel = path.relative_to(REPO).as_posix()
                hits.append(f"{rel}:{i}: {tok}")
    assert hits == [], (
        "operator types not creatable in the census:\n  " + "\n  ".join(hits))


def test_network_analysis_skill_family_lists_are_creatable():
    """The skill's 'TouchDesigner Operator Families' section lists display
    names per family ('- Forces: Force Radial, Field'). Each must exist."""
    text = (AGENTS / "td_network_analysis" / "SKILL.md").read_text(encoding="utf-8")
    section = text.split("### TouchDesigner Operator Families", 1)[1]
    section = section.split("\n### ", 1)[0]
    # Category words, not operator names.
    not_ops = {("CHOP", "Audio")}
    aliases = {("CHOP", "MIDI"): "midiin"}
    fam = None
    bad, seen = [], 0
    for line in section.splitlines():
        m = re.match(r"\*\*(%s) \(" % "|".join(FAMILIES), line.strip())
        if m:
            fam = m.group(1)
            continue
        m = re.match(r"-\s*(Common|Containers|Special|Physics|Generators|Forces|Modifiers):\s*(.+)", line.strip())
        if not (fam and m):
            continue
        for name in (n.strip() for n in m.group(2).split(",")):
            seen += 1
            if (fam, name) in not_ops:
                continue
            if (fam, name) in aliases:
                ok = aliases[(fam, name)] in CENSUS_KEYS[fam]
            else:
                ok = _is_creatable(name, fam)
            if not ok:
                bad.append(f"{fam}: {name}")
    assert seen > 30, f"parser found only {seen} names -- section layout changed?"
    assert bad == [], "the skill names operators that do not exist:\n  " + "\n  ".join(bad)


# ---------------------------------------------------------------------------
# Spaced display names. The sweep above matches OPType-shaped tokens
# ('glslcreatePOP'), so a phantom written the way people write operator names
# ('GLSL Create POP', in an expert's table of GLSL POPs) passed it. This sweep
# reads '<Capitalised Words> FAMILY' runs. To stay quiet on prose ('This TOP',
# 'The CHOP'), a run is only judged from a word that starts a real operator's
# name in that family ('GLSL' for GLSL POP), and only when that part has two or
# more words: then no trailing part of the run naming a creatable operator
# means the name is invented. Display names come from the tracked
# operator_types.json (TouchDesigner's own page names), not from the KB.
# ---------------------------------------------------------------------------
OPERATOR_TYPES = json.loads(
    (REPO / "eval" / "ground_truth" / "operator_types.json").read_text(encoding="utf-8"))
FIRST_WORDS = {fam: {e["name"].split("_")[0].lower() for e in entries}
               for fam, entries in OPERATOR_TYPES["operators"].items()}
_SPACED_RX = re.compile(
    r"((?:\b[A-Z0-9][A-Za-z0-9]*(?:[ \-][A-Z0-9][A-Za-z0-9]*)*) )(%s)\b" % "|".join(FAMILIES))
# Quoted from TouchDesigner's own text, not a claim that an operator exists.
SPACED_NOT_A_CLAIM = {
    ("td_operators.yaml", "Depth Only MAT"): "the Depth MAT's documented summary",
}


def _spaced_phantoms(text: str):
    for m in _SPACED_RX.finditer(text):
        words, fam = m.group(1).split(), m.group(2)
        starts = [k for k, w in enumerate(words) if w.lower() in FIRST_WORDS.get(fam, ())]
        if not starts or len(words) - starts[0] < 2:
            continue
        if any(_is_creatable(" ".join(words[k:]), fam) for k in range(len(words))):
            continue
        yield " ".join(words[starts[0]:]) + " " + fam


def test_spaced_sweep_catches_an_invented_display_name():
    assert list(_spaced_phantoms("| GLSL POP / GLSL Create POP |")) == ["GLSL Create POP"]
    assert list(_spaced_phantoms("This TOP feeds the GLSL Advanced POP and a Noise TOP")) == []


def test_no_spaced_display_name_phantom_in_teaching_files():
    hits = []
    for path in _teaching_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            for name in _spaced_phantoms(line):
                if (path.name, name) in SPACED_NOT_A_CLAIM:
                    continue
                hits.append(f"{path.relative_to(REPO).as_posix()}:{i}: {name}")
    assert hits == [], (
        "operator display names not creatable in the census:\n  " + "\n  ".join(hits))
