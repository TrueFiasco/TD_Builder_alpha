"""The expertise subjects that are more than one file (tickets 118 and 130).

The expert loader cuts each expertise file at 16,000 characters, so a subject longer
than that is split by top-level section into files that each arrive whole. A test
that checks a subject must read all its files, or a check of a section that moved
passes on nothing. Parsed and merged, a subject's files give exactly the old data:
a top-level key in two files (``design_patterns``) holds different entries in each.
"""
from __future__ import annotations

from pathlib import Path

import yaml

EXPERTISE = Path(__file__).resolve().parents[2] / "Agents" / "expertise"

SUBJECTS = {
    "td_glsl": ("td_glsl.yaml", "td_glsl_templates.yaml"),
    "td_network_patterns": ("td_network_patterns.yaml", "td_design_patterns_operators.yaml",
                            "td_design_patterns_systems.yaml",
                            "td_design_patterns_scripting.yaml"),
    "critique_patterns": ("critique_patterns.yaml", "critique_prebuilt_and_feedback.yaml"),
    "creative_vision": ("creative_vision.yaml", "creative_prebuilt_review.yaml"),
}


def paths(subject: str) -> list[Path]:
    return [EXPERTISE / name for name in SUBJECTS[subject]]


def merged(subject: str) -> dict:
    """The subject's files parsed and merged into one document."""
    out: dict = {}
    for p in paths(subject):
        for key, value in (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).items():
            if key not in out:
                out[key] = value
                continue
            if not (isinstance(out[key], dict) and isinstance(value, dict)):
                raise ValueError(f"{subject}: {key} is in two files and is not a mapping")
            twice = set(out[key]) & set(value)
            if twice:
                raise ValueError(f"{subject}: {key} entries in two files: {sorted(twice)}")
            out[key] = {**out[key], **value}
    return out
