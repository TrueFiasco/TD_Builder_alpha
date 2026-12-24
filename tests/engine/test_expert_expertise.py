"""Each expert's config.yaml declares `expertise_inputs:` (curated YAML knowledge);
load_expert_prompt appends those YAMLs (size-capped) to the phase .md, so the curated
knowledge reaches the expert. Tested via the loaded server module.

The roster-wide test below is the schema guard: an expert whose config lists its YAMLs
under another key gets none, and fails there.
"""
from pathlib import Path

import pytest


def test_expert_prompt_injects_declared_expertise(server):
    p = server.load_expert_prompt("critic", "build")
    assert isinstance(p, str) and not p.startswith("ERROR"), p[:200]
    assert "## Curated expertise" in p, "declared expertise was not injected"
    # critic's config declares critique_patterns.yaml — its name AND content must appear
    assert "critique_patterns.yaml" in p
    assert "quality_criteria" in p  # an actual key from critique_patterns.yaml


def test_load_expert_expertise_helper(server):
    helper = getattr(server, "_load_expert_expertise", None)
    assert callable(helper), "_load_expert_expertise not defined"
    assert helper("does_not_exist_expert") == ""
    crit = helper("critic")
    assert "critique_patterns.yaml" in crit and "creative_vision.yaml" in crit


def test_every_roster_expert_gets_expertise_injected(server):
    """Schema-drift guard: every expert in AVAILABLE_EXPERTS must yield a non-empty
    expertise block. An expert whose config declares its YAMLs under any key other
    than `expertise_inputs` starves silently (the loader returns "") — exactly what
    happened to network_builder / td_glsl_expert / td_python_expert."""
    for name in server.AVAILABLE_EXPERTS:
        block = server._load_expert_expertise(name)
        assert block, (
            f"{name}: _load_expert_expertise returned empty — config.yaml must "
            "declare curated YAMLs under `expertise_inputs` (path + purpose)")
        assert "## Curated expertise" in server.load_expert_prompt(name, "build"), name


# One row per expert whose config once listed its YAMLs under a key the loader never
# read, so it got none: a body key of the first file must reach the prompt. (The
# whole-file test below looks for the whole file; this one looks at its content,
# and would still hold for a file that is cut.)
@pytest.mark.parametrize("expert,first_yaml,content_key", [
    ("network_builder", "td_network_building.yaml", "build_rules"),
    ("td_glsl_expert", "td_glsl.yaml", "builtin_uniforms"),
    ("td_python_expert", "td_python.yaml", "referencing"),
])
def test_a_cut_expertise_file_still_sends_its_first_keys(server, expert, first_yaml, content_key):
    """The YAML's name AND an actual body key reach the prompt (content, not just the
    section header)."""
    p = server.load_expert_prompt(expert, "build")
    assert isinstance(p, str) and not p.startswith("ERROR"), p[:200]
    assert first_yaml in p, f"{expert}: {first_yaml} not injected"
    assert content_key in p, f"{expert}: expected key {content_key!r} from {first_yaml}"


# ---------------------------------------------------------------------------
# Does the listed knowledge ARRIVE, whole? (The size limits in _load_expert_expertise
# can drop or cut a file.)
# ---------------------------------------------------------------------------

# (expert, file) pairs whose file is longer than the per-file limit, so its end
# is cut. Empty since ticket 130 (the last four were split like td_glsl.yaml in
# ticket 118), and it must stay empty: a file that would have to be added here
# should be split or shortened instead.
KNOWN_CUT: set = set()


def _declared(server, expert):
    """The expertise files an expert's config.yaml lists, as paths."""
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load(
        (server.EXPERTS_DIR / expert / "config.yaml").read_text(encoding="utf-8"))
    root = server.EXPERTS_DIR.parent.parent
    return [root / item["path"] for item in cfg["expertise_inputs"]]


def test_every_listed_expertise_file_reaches_the_expert_whole(server):
    missing, cut = [], set()
    for expert in server.AVAILABLE_EXPERTS:
        prompt = server.load_expert_prompt(expert, "build")
        for path in _declared(server, expert):
            if not path.exists():
                missing.append(f"{expert}: {path.name} does not exist")
            elif f"### {path.name} - " not in prompt:
                missing.append(f"{expert}: {path.name} is listed but never sent")
            elif path.read_text(encoding="utf-8") not in prompt:
                cut.add((expert, path.name))
    assert missing == [], "\n  ".join(["expertise an expert never receives:", *missing])
    assert cut - KNOWN_CUT == set(), (
        "these files are cut off part-way; shorten or split them, or take them "
        f"out of the expert's config.yaml: {sorted(cut - KNOWN_CUT)}")
    assert KNOWN_CUT - cut == set(), (
        f"these arrive whole now; take them out of KNOWN_CUT: {sorted(KNOWN_CUT - cut)}")


@pytest.mark.parametrize("expert", [
    "network_builder", "td_designer", "td_glsl_expert", "td_python_expert"])
def test_the_known_problems_reach_the_experts_that_build(server, expert):
    yaml = pytest.importorskip("yaml")
    path = server.EXPERTS_DIR.parent / "expertise" / "td_problems.yaml"
    problems = yaml.safe_load(path.read_text(encoding="utf-8"))["problems"]
    assert len(problems) >= 10
    prompt = server.load_expert_prompt(expert, "build")
    lost = [pid for pid, p in problems.items() if pid not in prompt or not p.get("fix")]
    assert lost == [], f"{expert} never sees {lost}"


_AGENTS = Path(__file__).resolve().parents[2] / "Agents"


@pytest.mark.parametrize("path", sorted(_AGENTS.rglob("*.y*ml")),
                         ids=lambda p: p.relative_to(_AGENTS).as_posix())
def test_every_yaml_file_of_the_agents_can_be_read(path):
    """An expert gets its files as text, so a file that is no YAML any more looks right
    there: td_network_building.yaml was broken by a colon in a sentence, and nobody saw."""
    yaml = pytest.importorskip("yaml")
    assert isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), (dict, list))


def test_the_conversion_operators_come_from_the_expertise_file(server, monkeypatch):
    """... whole, and not from the built-in lines that stand in for a file that cannot be
    read: with those gone, the table of the file is still the answer (ticket 233)."""
    yaml = pytest.importorskip("yaml")
    from core import input_limits
    rules = yaml.safe_load((_AGENTS / "expertise" / "td_network_building.yaml").read_text(
        encoding="utf-8"))["build_rules"]
    table, = [r["conversion_operator_params"] for r in rules if "conversion_operator_params" in r]
    for name, value in (("CONVERSION_DEFAULTS", {}), ("_conversions", None), ("_refs", None)):
        monkeypatch.setattr(input_limits, name, value)
    read = {token: info["required"] for token, info in input_limits.conversion_params().items()}
    assert read == {info["td_type"]: info["required_param"] for info in table.values()} != {}
