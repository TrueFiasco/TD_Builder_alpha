"""The shader templates in td_glsl.yaml and the advice in td_parameters.yaml
stay as they were proven live (tickets 26 and 27, 2026-12-18).

Every template in td_glsl.yaml was compiled on TouchDesigner 2025.33550 in a
scratch component. Before the fix, five GLSL TOP templates did not compile:
TouchDesigner declares vUV as a vec3, so texture(sTD2DInputs[0], vUV) has no
matching overload; vUV.st is needed. The wiki guides ask that every colour
written out goes through TDOutputSwizzle(). The hermetic tests below hold
those rules, and the rule that a template never writes the #version line or
declares what TouchDesigner already declares.

Ticket 94 (2026-12-23) adds the GLSL POP code of the GLSL expert's build.md:
P is a vec3, a GLSL POP has no TDTime or TDNumPts(), TouchDesigner sets the
workgroup size, and selecting an attribute in Output Attributes does not make
it. It adds to the templates the line out vec4 fragColor;, which TouchDesigner
does not declare. Each was proven once on 2025.33550.

Every parameter name, menu word and default in td_parameters.yaml was looked
up in the KB and checked live. The hermetic tests keep the names that were
proven wrong from coming back; the KB test (requires_kb) checks each name and
menu word against KB/operators.json when the KB is present.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

REPO = Path(__file__).resolve().parents[2]
EXPERTISE = REPO / "Agents" / "expertise"
GLSL = EXPERTISE / "td_glsl.yaml"
PARAMS = EXPERTISE / "td_parameters.yaml"
CENSUS = json.loads(
    (REPO / "eval" / "ground_truth" / "td_census.json").read_text(encoding="utf-8"))
CENSUS_TYPES = {t for names in CENSUS["operators"].values() for t in names}

# Keys whose value is shader code an agent may copy.
CODE_KEYS = {
    "correct_minimal_shader", "shader_usage", "shader_code", "good_code",
    "template", "code", "vertex_template", "pixel_template", "vertex", "pixel",
    "snippet",
}
# Keys whose value is shader code kept on purpose as a wrong example.
WRONG_KEYS = {"bad_code", "wrong_shader_example"}

# What TouchDesigner declares itself (wiki guides; redeclaring fails live).
TD_DECLARED = re.compile(
    r"\buniform\s+\w+\s+(sTD2DInputs|uTD2DInfos|uTDOutputInfo|uTDGeneral|uTDMats)\b"
    r"|\bin\s+vec[234]\s+vUV\b")


def _code_part(line: str) -> str:
    return line.split("//", 1)[0]


def _templates():
    """(yaml path, code) for every shader template meant to be copied."""
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and k in CODE_KEYS and k not in WRONG_KEYS:
                    found.append((f"{path}.{k}", v))
                else:
                    walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(yaml.safe_load(GLSL.read_text(encoding="utf-8")), "$")
    return found


def test_the_templates_are_found():
    # A guard against the sweep going quiet: the file holds this many today.
    assert len(_templates()) >= 15


def test_no_template_writes_a_version_line_or_redeclares_td_names():
    bad = []
    for path, code in _templates():
        for i, line in enumerate(code.splitlines(), 1):
            part = _code_part(line)
            if part.strip().startswith("#version") or TD_DECLARED.search(part):
                bad.append(f"{path} line {i}: {line.strip()}")
    assert bad == [], (
        "TouchDesigner adds the #version line and declares these itself; "
        "writing them fails to compile:\n  " + "\n  ".join(bad))


def test_vuv_is_always_swizzled():
    """vUV is a vec3. texture(sTD2DInputs[0], vUV) fails live with
    "'texture' : no matching overloaded function found"."""
    bad = [f"{path}: {line.strip()}"
           for path, code in _templates()
           for line in code.splitlines()
           if re.search(r"\bvUV\b(?!\s*\.)", _code_part(line))]
    assert bad == [], "use vUV.st (vUV is a vec3):\n  " + "\n  ".join(bad)


def test_every_template_that_writes_fragcolor_declares_it():
    """TouchDesigner does not declare fragColor; without the line a GLSL TOP fails live
    with "'fragColor' : undeclared identifier" (ticket 94)."""
    declared = re.compile(r"^\s*(?:layout\s*\([^)]*\)\s*)?out\s+vec4\s+fragColor\b", re.M)
    bad = [path for path, code in _templates()
           if any(re.search(r"\bfragColor\s*=(?!=)", _code_part(line))
                  for line in code.splitlines())
           and not declared.search(code)]
    assert bad == [], "write the line out vec4 fragColor; in:\n  " + "\n  ".join(bad)


def test_every_colour_written_goes_through_tdoutputswizzle():
    bad = [f"{path}: {line.strip()}"
           for path, code in _templates()
           for line in code.splitlines()
           if re.search(r"\bfragColor\s*=(?!=)", _code_part(line))
           and "TDOutputSwizzle(" not in line]
    assert bad == [], (
        "the wiki guides ask for every colour written out to pass through "
        "TDOutputSwizzle():\n  " + "\n  ".join(bad))


# ---------------------------------------------------------------------------
# The GLSL POP section of the GLSL expert's build.md (ticket 94, 2026-12-23)
# ---------------------------------------------------------------------------
# Five of the eight GLSL POP builds of the second skills A/B round that were booked
# PASS hold a shader that does not compile on 2025.33550 (reports/ticket80-eval-
# follow-ups.md, section 5). Each cause below was proven once in TouchDesigner.
EXPERT_BUILD = REPO / "Agents" / "experts" / "td_glsl_expert" / "build.md"


def _pop_blocks() -> list[str]:
    """The GLSL code blocks of build.md's GLSL POP section."""
    text = EXPERT_BUILD.read_text(encoding="utf-8")
    section = text[text.index("\n## GLSL POPs"):]
    end = re.search(r"\n## ", section[1:])
    if end:
        section = section[:end.start() + 1]
    return re.findall(r"```glsl\n(.*?)```", section, re.S)


def test_the_pop_blocks_are_found():
    assert len(_pop_blocks()) >= 3


POP_FAILS = [
    (re.compile(r"\bvec4\s+\w+\s*=\s*TDIn_P\b"), "P is a vec3: vec4 p = TDIn_P() fails"),
    (re.compile(r"\bP\s*\[[^\]]*\]\s*=\s*vec4\b"), "P is a vec3: P[id] = vec4(...) fails"),
    (re.compile(r"\bTDTime\b|\bTDNumPts\b"), "a GLSL POP has no TDTime and no TDNumPts()"),
    (re.compile(r"\blocal_size_[xyz]\b"), "TouchDesigner sets the workgroup size itself"),
]


def test_no_pop_block_holds_what_fails_to_compile():
    bad = [f"{why}: {line.strip()}"
           for code in _pop_blocks() for line in code.splitlines()
           for rx, why in POP_FAILS if rx.search(_code_part(line))]
    assert bad == [], "\n  ".join(["build.md GLSL POP code that does not compile:", *bad])


def test_no_write_says_selecting_the_attribute_is_enough():
    """Naming v in Output Attributes does not make v: when the input points lack it,
    v[id] = ... fails with "'v' : undeclared identifier"."""
    bad = [line.strip() for code in _pop_blocks() for line in code.splitlines()
           if re.search(r"\b\w+\s*\[\s*id\s*\]\s*=", _code_part(line)) and "//" in line
           and "Output Attributes" in line.split("//", 1)[1]
           and "input points" not in line]
    assert bad == [], (
        "the attribute must be on the input points as well as selected:\n  "
        + "\n  ".join(bad))


# ---------------------------------------------------------------------------
# td_parameters.yaml
# ---------------------------------------------------------------------------

def _params():
    return yaml.safe_load(PARAMS.read_text(encoding="utf-8"))


def test_parameters_file_arrives_whole():
    """Four experts receive it; the loader cuts each file at 16,000 characters."""
    assert len(PARAMS.read_text(encoding="utf-8")) < 16000


def test_every_operator_in_parameters_exists():
    missing = [f"{op}{family}"
               for family, ops in _params()["parameters"].items()
               for op in ops
               if f"{op}{family}" not in CENSUS_TYPES]
    assert missing == [], f"not in the operator census: {missing}"


# Proven wrong live on 2025.33550: these parameters do not exist on these operators.
WRONG_PARAMETER_NAMES = {
    ("CHOP", "analyze", "threshold"), ("CHOP", "noise", "roughness"),
    ("CHOP", "noise", "amplitude"), ("CHOP", "math", "offset"),
    ("CHOP", "filter", "filter"), ("CHOP", "filter", "cutofflog"),
    ("TOP", "noise", "resolution"), ("TOP", "composite", "operation"),
}


def test_names_proven_wrong_do_not_come_back():
    present = {(fam, op, par)
               for fam, ops in _params()["parameters"].items()
               for op, pars in ops.items() for par in pars}
    assert present & WRONG_PARAMETER_NAMES == set(), (
        f"these parameters do not exist: {sorted(present & WRONG_PARAMETER_NAMES)}")
    patterns = [p["pattern"] for p in _params()["expression_patterns"]]
    assert not any("inputCHOP" in p for p in patterns), (
        "me.inputCHOP does not exist; it fails on every operator tried")


@functools.lru_cache(maxsize=1)
def _kb_operators() -> dict:
    """KB/operators.json is gitignored: read it lazily, never at module scope."""
    path = REPO / "KB" / "operators.json"
    if not path.exists():
        pytest.skip("KB/operators.json is not in this checkout")
    ops = json.loads(path.read_text(encoding="utf-8"))["operators"]
    return {o["name"].replace(" ", "").lower(): o for o in ops if o.get("name")}


@pytest.mark.requires_kb
def test_every_parameter_and_menu_word_is_in_the_kb():
    kb = _kb_operators()
    bad = []
    for family, ops in _params()["parameters"].items():
        for op, pars in ops.items():
            entry = kb.get(f"{op}{family}".lower())
            if entry is None:
                bad.append(f"{op} {family}: not in the KB")
                continue
            kb_pars = {p["code"]: p for p in entry["parameters"]}
            for name, spec in pars.items():
                kp = kb_pars.get(name)
                if kp is None:
                    bad.append(f"{entry['name']} {name}: no such parameter")
                    continue
                if "default" in spec and spec["default"] != kp.get("default"):
                    bad.append(f"{entry['name']} {name}: default {spec['default']!r}, "
                               f"KB {kp.get('default')!r}")
                words = [spec.get("default")] if spec.get("type") == "menu" else []
                words += list(spec.get("use") or {}) + list(spec.get("common") or [])
                for w in words:
                    if w not in (kp.get("menuNames") or []):
                        bad.append(f"{entry['name']} {name}: {w!r} is not a menu word")
    assert bad == [], "\n  ".join(["td_parameters.yaml disagrees with the KB:", *bad])
