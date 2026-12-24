"""Regression test for the Stage-5 validator NameError (audit #3).

Before the fix, validating any operator with a relative/default path raised NameError
('warnings' was undefined inside _validate_operator_rules). After the fix it returns a
StageReport with that finding as a *warning* (not an error), so it doesn't crash and
doesn't fail the stage. A digit-leading name had a warning too, until ticket 209:
TouchDesigner takes it (core/op_names.py).
"""
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from validation.td_rules_validator import TDRulesValidator  # noqa: E402

pytestmark = pytest.mark.requires_kb


def test_a_relative_path_is_a_warning_not_a_crash():
    net = {
        "metadata": {"project_name": "p", "mode": "toe"},
        "operators": [
            {"name": "1noise", "family": "CHOP", "type": "noise", "path": "noise1"},
        ],
    }
    # These TD rules never consult the operator registry, so inject a no-op
    # to keep this a fast, KB-independent unit test.
    report = TDRulesValidator(registry=object()).validate(net)  # pre-fix: NameError
    codes = {(w.code, w.severity) for w in report.warnings}
    assert codes == {("RELATIVE_OPERATOR_PATH", "warning")}   # path missing leading /
    assert report.errors == []      # warnings must not be miscounted as errors
    assert report.status == "PASS"  # warnings must not fail the stage
