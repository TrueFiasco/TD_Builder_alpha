"""Track C's search oracle: which top-k hit counts as "the search found the op".

The corpus answers a brief at recipe / parameter-block / example granularity
as well as with the operator's own overview chunk. The oracle must credit any
hit that is really ABOUT the intended operator, and nothing that merely
mentions it: a recipe lists several operators, and only the one it is built
around may be credited. Chunk metadata below has the shape kb_build writes
(kb_build/common.py identity_meta, ingest_operators.py, ingest_recipes.py).
No KB is needed.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "eval" / "build_gate"))

import track_c_smoke as tc  # noqa: E402


def _op_chunk(ctype, name, family, **extra):
    return {"metadata": dict({"type": ctype, "name": name, "operator_name": name,
                              "family": family}, **extra)}


FEEDBACK_TRAILS_RECIPE = {"metadata": {
    "type": "recipe", "name": "feedback_trails",
    "title": "Feedback trails that fade over time",
    "operators": ["Feedback TOP", "Composite TOP", "Level TOP"]}}
AUDIO_RECIPE = {"metadata": {
    "type": "recipe", "name": "audio_reactive",
    "title": "Audio-reactive visuals driven by music",
    "operators": ["Audio Device In CHOP", "Analyze CHOP", "Audio Spectrum CHOP",
                  "Math CHOP"]}}
PATTERN = {"metadata": {"type": "pattern", "name": "feedback_loop",
                        "pattern_name": "feedback_loop"},
           "text": "PATTERN - feedback loop. Pipeline: Feedback TOP -> Level TOP"}


# --- credited: hits that are really about the intended operator -----------

def test_overview_chunk_is_credited():
    assert tc.hit_names_op(_op_chunk("operator_overview", "Level TOP", "TOP"),
                           "Level TOP")


def test_parameter_block_is_credited():
    blk = _op_chunk("parameter_group", "Level TOP", "TOP",
                    parameter_group="Post", parameters=["opacity", "brightness1"])
    assert tc.hit_names_op(blk, "Level TOP")


def test_example_about_the_op_is_credited():
    assert tc.hit_names_op(_op_chunk("real_example", "Analyze CHOP", "CHOP"),
                           "Analyze CHOP")


def test_recipe_built_around_the_op_is_credited():
    """The release-audit case: 'feedback trails...' is answered by the
    feedback_trails recipe, whose lead operator is Feedback TOP."""
    assert tc.hit_names_op(FEEDBACK_TRAILS_RECIPE, "Feedback TOP")


def test_recipe_as_the_vector_store_returns_it_is_credited():
    """Chroma keeps list metadata as one "|"-joined string (the real top-1 hit
    for the 'feedback trails...' brief has exactly this shape)."""
    hit = {"metadata": dict(FEEDBACK_TRAILS_RECIPE["metadata"],
                            operators="Feedback TOP|Composite TOP|Level TOP")}
    assert tc.hit_names_op(hit, "Feedback TOP")
    assert not tc.hit_names_op(hit, "Level TOP")


def test_name_spellings_compare_equal():
    assert tc.hit_names_op(_op_chunk("operator_overview", "Feedback_TOP", "TOP"),
                           "Feedback TOP")


# --- not credited: a wrong or merely-mentioning answer must not pass ------

def test_supporting_op_of_a_recipe_is_not_credited():
    """A recipe naming four operators must not credit all four."""
    assert not tc.hit_names_op(FEEDBACK_TRAILS_RECIPE, "Composite TOP")
    assert not tc.hit_names_op(FEEDBACK_TRAILS_RECIPE, "Level TOP")
    assert not tc.hit_names_op(AUDIO_RECIPE, "Analyze CHOP")


def test_palette_block_named_like_the_op_is_not_credited():
    """The 'feedback' palette component is a 26-operator network, not the
    Feedback TOP."""
    blk = {"metadata": {"type": "block_overview", "name": "feedback",
                        "palette_name": "feedback", "category": "ImageFilters"}}
    assert not tc.hit_names_op(blk, "Feedback TOP")


def test_same_name_other_family_is_not_credited():
    assert not tc.hit_names_op(_op_chunk("operator_overview", "Feedback CHOP", "CHOP"),
                               "Feedback TOP")


def test_body_text_mention_is_not_credited():
    assert not tc.hit_names_op(PATTERN, "Feedback TOP")
    prose = {"metadata": {"type": "guide", "name": "compositing_basics"},
             "text": "Use a Level TOP to fade the image."}
    assert not tc.hit_names_op(prose, "Level TOP")


def test_hit_without_metadata_is_not_credited():
    assert not tc.hit_names_op({}, "Level TOP")
    assert not tc.hit_names_op("Level TOP", "Level TOP")
    assert not tc.hit_names_op({"metadata": {"type": "recipe", "operators": []}},
                               "Level TOP")
