"""A red CI job must look red.

`continue-on-error` on a job or a step makes GitHub show the run as green while the
tests inside it fail. That hid the nightly agent-eval replay until 2026-12 and kept
`retrieval-pr` from counting after its trial period (defect-remediation ticket 27), so
no workflow may use it. A lane that is not ready to count belongs on a branch.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def hidden_failures(workflow: dict) -> list[str]:
    """Every job and step whose failure GitHub would show as green."""
    found = []
    for job_id, job in (workflow.get("jobs") or {}).items():
        # Anything but an absent key or a literal false can hide a failure: an
        # expression such as ${{ github.event_name == 'pull_request' }} is a string here.
        if job.get("continue-on-error", False) is not False:
            found.append(job_id)
        for n, step in enumerate(job.get("steps") or [], 1):
            if step.get("continue-on-error", False) is not False:
                found.append(f"{job_id}, step {n} ({step.get('name') or step.get('uses')})")
    return found


def test_the_check_sees_a_hidden_job_and_a_hidden_step():
    workflow = yaml.safe_load("""
jobs:
  loud: {steps: [{name: a}, {name: b, continue-on-error: false}]}
  quiet: {continue-on-error: true, steps: [{name: c}]}
  mixed: {steps: [{name: d}, {name: e, continue-on-error: "${{ true }}"}]}
""")
    assert hidden_failures(workflow) == ["quiet", "mixed, step 2 (e)"]


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.y*ml")), ids=lambda p: p.name)
def test_no_workflow_hides_a_failure(path):
    hidden = hidden_failures(yaml.safe_load(path.read_text(encoding="utf-8")))
    assert not hidden, (
        f"{path.name} shows green when this fails: {hidden}. Remove continue-on-error "
        f"(docs/CI.md, 'retrieval-pr').")
