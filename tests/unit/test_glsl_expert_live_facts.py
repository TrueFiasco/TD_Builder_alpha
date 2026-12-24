"""What the GLSL expert must say, and where (ticket 132).

1. Review finding 50: pull request 166 wrote the GLSL facts ticket 94 proved live
   into Agents/experts/td_glsl_expert/build.md; its tests check the code blocks, and
   three of the four pass on the text from before. Each fact here is held by the
   words that state it: a check of the code alone passes on a file that never says it.
2. Ticket 123's run: on a GLSL TOP task the model fetched part 1 of the expert's
   three-part build prompt in 2 of 3 trials (and no part in the third). What a GLSL
   TOP shader must not miss is held in part 1.

Hermetic: reads build.md and calls get_expert_prompt's own part function. No KB.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUILD = REPO / "Agents" / "experts" / "td_glsl_expert" / "build.md"

# fact: the words that state it (any whitespace between words). Each was compiled on
# 2025.33550 in ticket 94 (pull request 166's table).
FACTS = {
    "a GLSL TOP declares fragColor itself":
        [r"`out vec4 fragColor;` yourself", r"'fragColor' : undeclared identifier"],
    "P is a vec3": [r"`P` is a `vec3`", r"'=' : cannot convert from 'vec3' to 'vec4'",
                    r"'assign' : cannot convert from 'vec4' to 'vec3'"],
    "no TDTime and no TDNumPts in a GLSL POP":
        [r"no `TDTime` and no `TDNumPts\(\)`", r"'TDTime' : undeclared identifier",
         r"'TDNumPts' : no matching overloaded function found", r"`TDNumElements\(\)`"],
    "no workgroup size line": [r"'local_size' : cannot change previously set size"],
    "selecting an attribute does not make it":
        [r"Selecting a name does not make the attribute", r"'v' : undeclared identifier"],
    "TDIn_ keeps the attribute's case": [r"the name after `TDIn_` is the attribute's name, case kept"],
    "TDIn_Nebr returns a uint": [r"returns a `uint`", r"4294967295"],
}
# Compiled on 2025.33550 in ticket 132 (its pull request's table). The old text said every
# page uniform declared again in the source fails; only the sampler did.
FACTS_132 = {
    "a Samplers-page sampler declared again fails": [r"`'sTex' : redefinition`"],
    "a Vectors-page float or vec3 declared again compiled":
        [r"Vectors-page `float` or `vec3` declared again in the source compiled"],
    "a POP reads a TOP through TDIn_Tex": [r"`texture\(<name>, TDIn_Tex\(\)\.st\)`"],
}


def _flat(text: str) -> str:
    """One line, block-quote markers dropped: a sentence may wrap inside a quote."""
    return re.sub(r"\s+", " ", re.sub(r"(?m)^\s*>\s?", "", text))


def missing_facts(text: str, facts: dict = FACTS) -> list[str]:
    flat = _flat(text)
    return [f"{fact}: {words}" for fact, wordings in facts.items()
            for words in wordings if not re.search(words.replace(" ", r"\s+"), flat)]


def test_every_live_fact_is_stated():
    gaps = missing_facts(BUILD.read_text(encoding="utf-8"), {**FACTS, **FACTS_132})
    assert gaps == [], "build.md no longer states:\n  " + "\n  ".join(gaps)


def test_the_check_fails_on_the_text_from_before():
    old = ("   - If glsl_top: sample inputs, apply effect, write fragColor.\n"
           "  config — names match the attribute display, lower-cased after the prefix\n"
           "  attribute. Returns a float; cast to int explicitly.\n"
           "- `P` and `v` MUST be selected in the POP's Output Attributes for the\n")
    assert len(missing_facts(old)) == sum(len(w) for w in FACTS.values())



# --- 2. part 1 of the build prompt holds what a GLSL TOP shader must not miss -------

TOP_MUST_NOT_MISS = {
    "declare the output yourself": r"out vec4 fragColor;",
    "vUV is a vec3: sample with vUV.st": r"vUV\.st",
    "no #version line": r"#version",
    "no declaration of TouchDesigner's own names": r"declaration of TD built-ins",
    "write the output through TDOutputSwizzle": r"TDOutputSwizzle",
    "no input: uTDOutputInfo, not uTD2DInfos": r"uTDOutputInfo",
    "a TOP declares its uniforms and sets them on a page": r"does \*\*not\*\* auto-declare uniforms",
    "an unassigned uniform reads 0 or a stray value and only warnings() says so": r"reads silently as `0` or a stray value",
    "the compile result is in the Info DAT": r"(?i)info DAT",
    "the resolution is res.zw": r"res\.zw",
    "the shader is in a Text DAT named by pixeldat": r"pixeldat",
}


def _part_one(expert="td_glsl_expert", phase="build"):
    text = srv.load_expert_prompt(expert, phase)
    return srv._expert_prompt_part(text, expert, phase, 1)


def test_part_one_holds_what_a_glsl_top_must_not_miss():
    first = _part_one()
    lost = [fact for fact, rx in TOP_MUST_NOT_MISS.items() if not re.search(rx, first)]
    assert lost == [], "part 1 of the GLSL build prompt no longer says:\n  " + "\n  ".join(lost)
