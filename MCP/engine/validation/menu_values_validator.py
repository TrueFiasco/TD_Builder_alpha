"""Menu Values Validator - Stage 2.6: a menu parameter takes one of its words.

The judgement is not made here. ``core/menu_values.design_findings`` makes it once for a
design, by the rule in ``core/menu_rule.py``, and ``FormatConverter.from_builder`` attaches
it to the network as ``menu_findings``; both builders ask the same function before they
write a file. This stage turns what it found into td_validate's errors and warnings
(tickets 106 and 107):

  a value the build refuses        an error, with the refusal's code and its whole sentence
  a value the build writes as      a warning with the same kind of code; ``suggestion`` is
  another word of the menu         the piece of a design that says the word written
  what was not checked             one warning each: menus the KB has no list for, lists
                                   that were not compared with TouchDesigner, and values
                                   the design gives as {"raw": ...}

It never stops the pipeline: a wrong menu word must not hide what is wrong with the wires.
A network that was not read from a builder design carries no findings, and the stage says
nothing about it.
"""

from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).parent.parent))

from core.models import StageReport, ValidationError  # noqa: E402

STAGE = "menu_values"
NOT_CHECKED = "MENU_VALUES_NOT_CHECKED"     # the code of the three notes


class MenuValuesValidator:
    """Stage 2.6: the menu findings of a design, as errors and warnings."""

    def validate(self, network_json) -> StageReport:
        judged = getattr(network_json, "menu_findings", None)
        errors, warnings = [], []
        for found in judged.findings if judged is not None else ():
            where = f"{found.path}.parameters.{found.param_given}"
            (errors if found.severity == "error" else warnings).append(ValidationError(
                code=found.code, stage=STAGE, severity=found.severity, message=found.message,
                location=where, path=found.path, suggestion=found.repair or None))
        notes = list(judged.notes) if judged is not None else []
        unchecked = getattr(network_json, "unchecked_finding", None)
        if unchecked:
            notes.append(unchecked)
        for note in notes:
            warnings.append(ValidationError(
                code=NOT_CHECKED, stage=STAGE, severity="warning", message=note,
                location="parameters", suggestion=None))
        return StageReport(stage=STAGE, status="FAIL" if errors else "PASS",
                           errors=errors, warnings=warnings)
