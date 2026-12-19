"""The authored KB recipes name only Feedback POP controls that exist.

HERMETIC: reads the RECIPES list in kb_build/ingest_recipes.py and nothing
else. No KB, no ML deps, nothing read from the main tree.

WHY. The GPU-particles recipe told the reader to "Pulse init/start/play". On
TouchDesigner 2025.33070 the Feedback POP (and the Particle POP built on it)
has two pulses, `initializepulse` and `startpulse`, and `play` is a toggle:
`init` and `start` do not resolve at all, and pulsing `play` holds it on for
one frame and then drops it back (live check, 2026-12-18). The recipe text is
put into the KB at every rebuild, so a wrong name here comes back in search
results.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import ingest_recipes  # noqa: E402

# The old control names, in the forms an instruction uses them. Case-sensitive
# on purpose: the labels "Initialize", "Start" and "Play" are real and may be
# named; only the lowercase codes are wrong.
OLD_NAMES = re.compile(
    r"\binit\s*/\s*start"                         # "init/start/play"
    r"|\bpar\.(?:init|start)\b"                   # op('fb').par.init
    r"|\bplay\s*\.\s*pulse\b"                     # par.play.pulse()
    r"|\b[Pp]ulse\s+(?:init|start|play)\b(?![\w/])"  # "pulse start"
)

FEEDBACK_OPS = {"Feedback POP", "Particle POP"}
FEEDBACK_RECIPES = [r for r in ingest_recipes.RECIPES if FEEDBACK_OPS & set(r["ops"])]


def test_the_old_wording_is_caught():
    assert OLD_NAMES.search("Pulse init/start/play to drive the sim.")
    assert OLD_NAMES.search("op('fb').par.start.pulse()")
    assert OLD_NAMES.search("op('fb').par.play.pulse()")


def test_a_recipe_covers_the_feedback_pop():
    assert FEEDBACK_RECIPES, "no authored recipe lists a Feedback or Particle POP"


def test_no_recipe_tells_the_reader_to_pulse_the_old_names():
    bad = {r["id"]: OLD_NAMES.search(r["text"]).group(0)
           for r in ingest_recipes.RECIPES if OLD_NAMES.search(r["text"])}
    assert not bad, f"recipes naming Feedback POP controls that do not exist: {bad}"


def test_feedback_pop_recipes_name_the_real_controls():
    for r in FEEDBACK_RECIPES:
        text = r["text"]
        if not re.search(r"\b(?:pulse|play)\b", text, re.I):
            continue  # the recipe does not talk about driving the loop
        for code in ("initializepulse", "startpulse"):
            assert re.search(rf"\b{code}\b", text), f"{r['id']}: does not name {code}"
        assert re.search(r"\bplay\b[^.]*\btoggle\b", text), f"{r['id']}: does not say play is a toggle"
