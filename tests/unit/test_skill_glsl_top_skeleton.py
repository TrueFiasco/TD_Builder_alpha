"""The skill's small GLSL TOP shader says what the GLSL expert says (TDMCP comparison
ticket 155).

The skill's experts table sends a small pixel shader away from the GLSL expert, so what
such a shader must not miss stands in the skill's glsl.md: most of it as the code and the
remarks of one skeleton. The home of the facts is still the expert's prompt, and the list
of them is ticket 132's `TOP_MUST_NOT_MISS`: a fact added there fails here until the skill
shows it too. Each fact is read out of the expert's own sentence, in part 1 of its build
prompt, and looked for in the skill: the check fails when either side changes alone.

No test here can compile the skeleton: after a change to its code, compile it in
TouchDesigner (`get_glsl_status`) before it goes into the skill.

Hermetic: reads files. No KB, no TouchDesigner.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "unit"))

from test_glsl_expert_live_facts import TOP_MUST_NOT_MISS, _part_one  # noqa: E402

SKILL = REPO / "Agents" / "td-builder-howto"
HEADING = "## A small GLSL TOP pixel shader"

CHECKLIST = "## Anti-Hallucination Checklist"
STANDALONE = "## Standalone vs Connected Shaders"
UNIFORMS = "## GLSL TOP uniforms"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    """From the heading that starts with `heading` to the next `## ` outside a fence."""
    out, inside, fenced = [], False, False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif line.startswith("## ") and not fenced:
            if inside:
                break
            inside = line.startswith(heading)
        if inside:
            out.append(line)
    assert out, f"no section {heading!r}"
    return "\n".join(out)


def skeleton(text: str) -> str:
    blocks = re.findall(r"```glsl\n(.*?)\n```", section(text, HEADING), re.S)
    assert len(blocks) == 1, f"{len(blocks)} shaders under {HEADING!r}"
    return blocks[0]


def code_of(shader: str) -> str:
    """The shader without its remarks."""
    return re.sub(r"//[^\n]*", "", shader)


def remark_beside(shader: str, code: str) -> str:
    """The remark on the line that holds `code`."""
    for line in shader.splitlines():
        before, _, remark = line.partition("//")
        if code in before:
            return remark
    return ""


def _declares_none_of_touchdesigners_names(skill: str, name: str) -> bool:
    shader = skeleton(skill)
    first = shader.splitlines()[0]
    declared = re.search(rf"\b(?:in|uniform)\b[^;\n]*\b(?:{name}|sTD2DInputs|uTDOutputInfo)\b", code_of(shader))
    return not declared and "do not declare" in first and all(
        n in first for n in (name, "sTD2DInputs", "uTDOutputInfo"))


def _uniform_is_whole(skill: str, keyword: str) -> bool:
    shader = skeleton(skill)
    found = re.search(rf"^{keyword} \w+ (u[A-Z]\w*);", code_of(shader), re.M)
    if not found:
        return False
    name, remark = found.group(1), remark_beside(shader, found.group(0))
    used = len(re.findall(rf"\b{name}\b", code_of(shader))) > 1
    return used and all(w in remark for w in (
        "you declare it", "Vectors page", f"vec0name = '{name}'", "vec0valuex"))


def _beside(words: str):
    """The code the expert names is in the skeleton, with a remark that says `words`."""
    return lambda skill, code: (code in code_of(skeleton(skill))
                                and words in remark_beside(skeleton(skill), code))


# fact of TOP_MUST_NOT_MISS: (section of the expert's prompt, its sentence with the code it
#                             names as group 1, what glsl.md must show for that code)
FACTS = {
    "declare the output yourself":
        (CHECKLIST, r"has its own `(out vec4 fragColor;)` line", _beside("you declare it")),
    "vUV is a vec3: sample with vUV.st":
        (CHECKLIST, r"`texture\(sTD2DInputs\[i\], (vUV\.st)\)`", _beside("vec3")),
    "no #version line":
        (CHECKLIST, r"\bNo (#version) line\b",
         lambda skill, code: code not in code_of(skeleton(skill)) and f"No {code} line" in skeleton(skill)),
    "no declaration of TouchDesigner's own names":
        (CHECKLIST, r"no declaration of TD built-ins \(`(vUV)`, `sTD2DInputs`\)",
         _declares_none_of_touchdesigners_names),
    "write the output through TDOutputSwizzle":
        (CHECKLIST, r"`(fragColor = TDOutputSwizzle\(color\);)`", _beside("channel")),
    "no input: uTDOutputInfo, not uTD2DInfos":
        (CHECKLIST, r"No inputs\? Use uTDOutputInfo, NOT (uTD2DInfos)",
         lambda skill, code: code not in code_of(skeleton(skill))
         and "uTDOutputInfo" in code_of(skeleton(skill))
         and f"`{code}` exists only then; with no input it is an undeclared identifier" in section(skill, HEADING)),
    "a TOP declares its uniforms and sets them on a page":
        (UNIFORMS, r"does \*\*not\*\* auto-declare uniforms: declare `(uniform) <type> uName;`"
                   r"[\s\S]*?\*\*Vectors page\*\*[^`]*`vec0name`[^`]*`vec0valuex", _uniform_is_whole),
    "an unassigned uniform reads 0 or a stray value and only warnings() says so":
        (UNIFORMS, r"reads silently as `0` or a stray value — only\s+(?:> )?`op\('glsl1'\)(\.warnings\(\))` reports it",
         lambda skill, code: f"not set on a page reads 0 or a stray value, and only `op{code}` says so" in section(skill, HEADING)),
    "the compile result is in the Info DAT":
        (None, r"(?i)\b(info DAT)\b",
         lambda skill, code: re.search(rf"The {code} is the source of truth for compile status", skill, re.I)),
    "the resolution is res.zw":
        (STANDALONE, r"\| Resolution \| `(uTDOutputInfo\.res\.zw)` \|", _beside("in pixels")),
    "the shader is in a Text DAT named by pixeldat":
        (None, r"GLSL TOP `(pixeldat)` param references Text DAT name|GLSL TOP uses `(pixeldat)` parameter",
         lambda skill, code: f"the DAT that the operator's `{code}` names" in section(skill, HEADING)),
}


def gaps(expert: str, skill: str) -> list[str]:
    out = []
    for fact, (heading, sentence, shown) in FACTS.items():
        said = re.search(sentence, section(expert, heading) if heading else expert)
        if not said:
            out.append(f"{fact}: the expert no longer says it")
        elif not shown(skill, next(g for g in said.groups() if g)):
            out.append(f"{fact}: the skill does not show it")
    return out


def _skill() -> str:
    return _read(SKILL / "glsl.md")


def test_every_fact_of_the_experts_list_is_held_here():
    assert set(FACTS) == set(TOP_MUST_NOT_MISS), (
        "a fact a GLSL TOP must not miss came or went in test_glsl_expert_live_facts.py: "
        "glsl.md's small shader has to follow")


def test_the_skill_shows_every_fact_the_expert_states():
    assert gaps(_part_one(), _skill()) == []


# One side changed alone: (what stands in the text, what it becomes).
CHANGES = {
    "declare the output yourself":
        (("`out vec4 fragColor;` line", "`out vec4 color0;` line"), ("out vec4 fragColor;", "")),
    "vUV is a vec3: sample with vUV.st":
        (("`texture(sTD2DInputs[i], vUV.st)`", "`texture(sTD2DInputs[i], uv0)`"), ("vUV.st;", "vUV;")),
    "no #version line":
        (("No #version line", "A #version line"), ("uniform float", "#version 460\nuniform float")),
    "no declaration of TouchDesigner's own names":
        (("no declaration of TD built-ins", "declare the TD built-ins"),
         ("out vec4 fragColor;", "in vec3 vUV;\nout vec4 fragColor;")),
    "write the output through TDOutputSwizzle":
        (("`fragColor = TDOutputSwizzle(color);`", "`fragColor = TDSwizzle(color);`"),
         ("TDOutputSwizzle(color)", "color")),
    "no input: uTDOutputInfo, not uTD2DInfos":
        (("Use uTDOutputInfo, NOT uTD2DInfos", "Use either"), ("uTDOutputInfo.res", "uTD2DInfos[0].res")),
    "a TOP declares its uniforms and sets them on a page":
        (("does **not** auto-declare uniforms", "auto-declares uniforms"), ("uniform float uGain;", "")),
    "an unassigned uniform reads 0 or a stray value and only warnings() says so":
        (("reads silently as `0` or a stray value", "reads silently as `0`"),
         ("reads 0 or a stray value, and only", "reads 0, and only")),
    "the compile result is in the Info DAT":
        (("nfo DAT", "nfo CHOP"), ("The Info DAT is the source of truth", "`errors()` is the source of truth")),
    "the resolution is res.zw":
        (("| `uTDOutputInfo.res.zw` |", "| `uTDOutputInfo.res.xy` |"),
         ("uTDOutputInfo.res.zw", "uTDOutputInfo.res.xy")),
    "the shader is in a Text DAT named by pixeldat":
        (("`pixeldat`", "`dat`"), ("`pixeldat` names", "`dat` names")),
}


def test_every_fact_is_tried_from_both_sides():
    assert set(CHANGES) == set(FACTS)


@pytest.mark.parametrize("fact", CHANGES)
def test_a_change_of_the_expert_alone_is_seen(fact):
    old, new = CHANGES[fact][0]
    expert = _part_one()
    assert old in expert
    assert [g for g in gaps(expert.replace(old, new), _skill()) if g.startswith(fact + ": ")]


@pytest.mark.parametrize("fact", CHANGES)
def test_a_change_of_the_skill_alone_is_seen(fact):
    old, new = CHANGES[fact][1]
    skill = _skill()
    assert old in skill
    assert [g for g in gaps(_part_one(), skill.replace(old, new)) if g.startswith(fact + ": ")]


def test_the_skeleton_runs_with_no_input():
    """It is meant to be pasted as it stands: what exists only with an input wired is
    named in a remark, never used."""
    code = code_of(skeleton(_read(SKILL / "glsl.md")))
    assert "sTD2DInputs" not in code and "uTD2DInfos" not in code


def test_the_section_ends_with_when_to_load_the_expert():
    last = section(_read(SKILL / "glsl.md"), HEADING).strip().splitlines()[-1]
    for words in ("larger shader", "compute shader", "GLSL POP",
                  'get_expert_prompt(expert_name="td_glsl_expert", phase="build")'):
        assert words in last, f"the last sentence does not name {words!r}: {last}"


def test_the_section_is_what_the_experts_table_leaves_to_the_skill():
    row = next(l for l in _read(SKILL / "SKILL.md").splitlines() if l.startswith("| `td_glsl_expert` |"))
    assert "`glsl.md`" in row and "not for a small pixel shader" in row


def test_advice_to_read_a_pixel_says_that_sample_has_no_alpha():
    """TouchDesigner 2025.33550: the fourth value of `TOP.sample()` is red again, on a
    Constant TOP as on a GLSL TOP; `numpyArray()` holds the real alpha."""
    lines = [(path.name, line) for path in sorted(SKILL.glob("*.md"))
             for line in _read(path).splitlines() if re.search(r"\bsample\(", line)]
    assert {name for name, _ in lines} >= {"glsl.md", "errors-and-symptoms.md"}
    bad = [f"{name}: {line[:90]}" for name, line in lines
           if "numpyArray()" not in line or "red again" not in line]
    assert bad == [], "say that the fourth value is red again, and name numpyArray():\n  " + "\n  ".join(bad)


def test_the_kb_example_still_has_no_shader_text():
    """The section says so. The KB build reads DAT text only for the snippets it lists."""
    listed = re.search(r"^RECAPTURE = \{(.*?)\}", _read(REPO / "kb_build" / "opsnippets.py"), re.S | re.M)
    assert listed, "kb_build/opsnippets.py no longer lists the snippets it reads again"
    assert '"glslTOP"' not in listed.group(1), (
        "the KB build now keeps the text of the glslTOP snippet: correct the sentence in glsl.md")
