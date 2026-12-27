"""TD Rules Validator - Stage 5: TouchDesigner-specific rules.

Validates TouchDesigner-specific constraints and conventions.
"""

import sys
from pathlib import Path as PathLib
sys.path.insert(0, str(PathLib(__file__).parent.parent))

from typing import List, Dict, Any, Tuple
from core.models import ValidationError, StageReport, TDNetwork, OperatorFamily
from core.operator_registry import OperatorRegistry
from core.glsl_uniforms import design_uniform_findings
from core.custom_pars import design_custom_par_findings
from core import built_empty, op_names


class TDRulesValidator:
    """
    Stage 5: TouchDesigner Rules Validation.

    Checks TD-specific rules:
    - Only COMP operators can have children
    - Operator naming conventions
    - Required metadata fields
    - Version compatibility (basic)
    """

    def __init__(self, registry: OperatorRegistry = None):
        """
        Initialize TD rules validator.

        Args:
            registry: OperatorRegistry (creates new if None)
        """
        self.registry = registry or OperatorRegistry()

    def validate(self, network_json: Dict[str, Any]) -> StageReport:
        """
        Validate TouchDesigner-specific rules.

        Args:
            network_json: Network JSON or TDNetwork

        Returns:
            StageReport with errors/warnings
        """
        errors = []
        warnings = []

        # Handle TDNetwork objects
        if isinstance(network_json, TDNetwork):
            operators_data = [self._operator_to_dict(op) for op in network_json.operators]
            metadata = self._metadata_to_dict(network_json.metadata)
        else:
            operators_data = network_json.get("operators", [])
            metadata = network_json.get("metadata", {})

        # Check metadata
        if not metadata.get("project_name"):
            warnings.append(ValidationError(
                code="MISSING_PROJECT_NAME",
                stage="td_rules",
                severity="warning",
                message="Project name not specified in metadata",
                location="metadata.project_name",
                suggestion="Add project_name to metadata"
            ))

        if not metadata.get("mode"):
            warnings.append(ValidationError(
                code="MISSING_MODE",
                stage="td_rules",
                severity="warning",
                message="Mode (toe/tox) not specified in metadata",
                location="metadata.mode",
                suggestion="Add mode: 'toe' or 'tox' to metadata"
            ))

        # Validate operators
        for idx, operator in enumerate(operators_data):
            op_errors, op_warnings = self._validate_operator_rules(operator, idx)
            errors.extend(op_errors)
            warnings.extend(op_warnings)

        # GLSL `uniforms`: the builder refuses a malformed value with these same messages
        # (core/glsl_uniforms.py decides for both), and ignores `uniforms` on other ops.
        # Custom parameters (customPars/customPages) the same way (core/custom_pars.py).
        if isinstance(network_json, TDNetwork):
            findings = [("GLSL_UNIFORMS", f) for f in
                        getattr(network_json, "uniform_findings", None) or []]
            findings += [("CUSTOM_PARS", f) for f in
                         getattr(network_json, "custom_par_findings", None) or []]
            # The points of a Line/Point/Primitive POP, the layers of a Layer Mix TOP
            # (core/item_lists.py), in the builder's words too.
            findings += [("ITEM_LIST", f) for f in
                         getattr(network_json, "item_list_findings", None) or []]
        else:
            findings = [("GLSL_UNIFORMS", f) for f in design_uniform_findings(network_json)]
            findings += [("CUSTOM_PARS", f) for f in design_custom_par_findings(network_json)]
        for kind, (severity, message) in findings:
            (errors if severity == "error" else warnings).append(ValidationError(
                code=f"{kind}_INVALID" if severity == "error" else f"{kind}_NO_EFFECT",
                stage="td_rules",
                severity=severity,
                message=message,
                location={"GLSL_UNIFORMS": "uniforms", "CUSTOM_PARS": "customPars"}.get(
                    kind, "parameters"),
                suggestion=None,
            ))

        if isinstance(network_json, TDNetwork):
            # Keys at the top of the design that neither td_validate nor a build reads
            # (core/design.py, ticket 164), in the words of the build's own warning.
            for note in getattr(network_json, "unread_key_findings", None) or []:
                warnings.append(ValidationError(
                    code="KEY_NOT_READ", stage="td_rules", severity="warning",
                    message=note, location=None, suggestion=None))
            # A parameter whose text finds no operator of the built file (core/op_paths.py,
            # ticket 219), in the words of the build's own warning: never an error.
            for note in getattr(network_json, "operator_name_findings", None) or []:
                warnings.append(ValidationError(
                    code="OPERATOR_NOT_FOUND", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # An operator of a type TouchDesigner deprecated (core/op_types.py, ticket 278),
            # in the words of the build's own warning. A renamed or replaced one is the
            # semantic stage's error.
            for note in getattr(network_json, "retired_findings", None) or []:
                warnings.append(ValidationError(
                    code="RETIRED_OPERATOR_TYPE", stage="td_rules", severity="warning",
                    message=note, location="type", suggestion=None))
            # Operators wired below the inputs they need (core/wires.py, from the numbers
            # TouchDesigner reports): work in progress, so a warning, never an error.
            for note in getattr(network_json, "input_findings", None) or []:
                warnings.append(ValidationError(
                    code="INPUTS_NOT_ALL_WIRED", stage="td_rules", severity="warning",
                    message=note, location="connections", suggestion=None))
            # A component TouchDesigner fills when it makes one, and a build leaves empty
            # (core/built_empty.py, ticket 249), in the words of the build's own warning.
            for note in getattr(network_json, "empty_findings", None) or []:
                warnings.append(ValidationError(
                    code=built_empty.CODE, stage="td_rules", severity="warning",
                    message=note, location="operators", suggestion=None))
            # Numbered wires that reach another In op of a component than its list has in that
            # place (core/wires.py, ticket 277): the build writes them so, and says so too.
            for found in getattr(network_json, "counted_findings", None) or []:
                warnings.append(ValidationError(
                    code="INPUT_COUNTED_BY_NAME", stage="td_rules", severity="warning",
                    message=found["sentence"], location=found["place"], suggestion=None))
            # A Geometry COMP that a Render TOP would draw nothing of (it may be filled
            # later), and flags with no effect: warnings, never errors
            # (core/operator_flags.py, ticket 212).
            for code, note in getattr(network_json, "flag_findings", None) or []:
                warnings.append(ValidationError(
                    code=code, stage="td_rules", severity="warning",
                    message=note, location="flags", suggestion=None))
            # A DAT whose text the design leaves to a file the build may not find, and a
            # "file" that nothing reads (core/dat_files.py, ticket 237).
            for code, note in getattr(network_json, "dat_file_findings", None) or []:
                warnings.append(ValidationError(
                    code=code, stage="td_rules", severity="warning",
                    message=note, location="file", suggestion=None))
            # Keys of an operator that nothing reads, and what is given where it does
            # nothing (core/node_keys.py, tickets 250 and 281).
            for code, note in getattr(network_json, "node_key_findings", None) or []:
                warnings.append(ValidationError(
                    code=code, stage="td_rules", severity="warning",
                    message=note, location="operators", suggestion=None))
            # A pulse with a value, a parameter without a name (core/menu_values.py, ticket
            # 281): the build leaves it out.
            for note in getattr(network_json, "left_out_findings", None) or []:
                warnings.append(ValidationError(
                    code="VALUE_LEFT_OUT", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # An expression listed for an operator that is not there (core/design.py).
            for note in getattr(network_json, "expression_findings", None) or []:
                warnings.append(ValidationError(
                    code="EXPRESSION_NO_EFFECT", stage="td_rules", severity="warning",
                    message=note, location="expressions", suggestion=None))
            # A parameter given in two spellings (core/menu_values.py, ticket 211): the
            # build writes the last one.
            for note in getattr(network_json, "twice_findings", None) or []:
                warnings.append(ValidationError(
                    code="PARAMETER_GIVEN_TWICE", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # A parameter that names a helper DAT holds what looks like the text itself
            # (core/design_parts.py, ticket 270): written as given, and said.
            for note in getattr(network_json, "link_text_findings", None) or []:
                warnings.append(ValidationError(
                    code="TEXT_WHERE_A_DAT_IS_NAMED", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # A text on an Art-Net DAT (core/design_parts.py, ticket 296): written, and said.
            for note in getattr(network_json, "unread_text_findings", None) or []:
                warnings.append(ValidationError(
                    code="TEXT_MAY_BE_LOST", stage="td_rules", severity="warning",
                    message=note, location="content", suggestion=None))
            # A value under a name that stands for several parameters, with no place there
            # (core/param_groups.py, ticket 248): the build leaves it out.
            for note in getattr(network_json, "several_findings", None) or []:
                warnings.append(ValidationError(
                    code="VALUE_HAS_NO_PLACE", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # A component's extension asked for as an expression that gives the object, which
            # TouchDesigner does not build (core/menu_values.py, ticket 246): written as asked.
            for note in getattr(network_json, "extension_findings", None) or []:
                warnings.append(ValidationError(
                    code="EXTENSION_AS_EXPRESSION", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # Values that stand as a .parm file has them (core/menu_values.py, ticket 260):
            # the build writes their quotation marks and backslashes as part of the text.
            for note in getattr(network_json, "file_form_findings", None) or []:
                warnings.append(ValidationError(
                    code="VALUE_IN_FILE_FORM", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # A table "table_data" gives null or an empty text (core/design_parts.py,
            # ticket 215): the build writes an empty one.
            for note in getattr(network_json, "table_findings", None) or []:
                warnings.append(ValidationError(
                    code="TABLE_WITHOUT_ROWS", stage="td_rules", severity="warning",
                    message=note, location="table_data", suggestion=None))
            # A list with more values than its operator has fields, or written under names it
            # does not have (core/menu_values.py, ticket 242): a warning where only the KB
            # says so; the build goes ahead.
            for note in getattr(network_json, "left_over_findings", None) or []:
                warnings.append(ValidationError(
                    code="VALUES_LEFT_OVER", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # A plain text the build writes as a text though it holds a word of an
            # expression or stands on a number, and an expression written without its "="
            # (core/menu_values.py, ticket 259): written as said, never refused.
            for note in getattr(network_json, "text_findings", None) or []:
                warnings.append(ValidationError(
                    code="TEXT_OR_EXPRESSION", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # Nodes that would sit on top of each other once built, docked helper DATs
            # counted (core/node_layout.py, ticket 17): advice, never an error; none at
            # all when nothing overlaps.
            for note in getattr(network_json, "layout_findings", None) or []:
                warnings.append(ValidationError(
                    code="NODES_OVERLAP", stage="td_rules", severity="warning",
                    message=note, location="position", suggestion=None))
            # A position that is not [x, y] (core/node_layout.py, ticket 251): the build
            # places the node itself and warns in these words.
            for note in getattr(network_json, "position_findings", None) or []:
                warnings.append(ValidationError(
                    code="POSITION_NOT_READ", stage="td_rules", severity="warning",
                    message=note, location="position", suggestion=None))
            # A "parent" that is not where the node is built, or that the design does not
            # describe (core/parent_form.py).
            for note in getattr(network_json, "parent_findings", None) or []:
                warnings.append(ValidationError(
                    code="PARENT_FORM", stage="td_rules", severity="warning",
                    message=note, location="parent", suggestion=None))
            # A TOP's size that TouchDesigner does not use (core/menu_values.py, ticket 214).
            for note in getattr(network_json, "size_findings", None) or []:
                warnings.append(ValidationError(
                    code="SIZE_NO_EFFECT", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # A parameter TouchDesigner has switched off (core/switched_off.py, ticket 220).
            for note in getattr(network_json, "switched_off_findings", None) or []:
                warnings.append(ValidationError(
                    code="PARAMETER_SWITCHED_OFF", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))
            # Values for menus TouchDesigner fills from the computer it runs on, one
            # sentence for the design (core/machine_filled.py, ticket 325).
            note = getattr(network_json, "machine_filled_finding", None)
            if note:
                warnings.append(ValidationError(
                    code="MACHINE_FILLED_MENU", stage="td_rules", severity="warning",
                    message=note, location="parameters", suggestion=None))

        status = "PASS" if len(errors) == 0 else "FAIL"

        return StageReport(
            stage="td_rules",
            status=status,
            errors=errors,
            warnings=warnings
        )

    def _validate_operator_rules(self, operator: Dict[str, Any], index: int) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate TouchDesigner rules for single operator. Returns (errors, warnings)."""
        errors = []
        warnings = []
        path = operator.get("path", f"operator[{index}]")
        family_str = operator.get("family", "")
        type_name = operator.get("type", "")
        children = operator.get("children", [])

        # Rule: Only COMP operators can have children
        if children and len(children) > 0:
            if family_str != "COMP":
                errors.append(ValidationError(
                    code="NON_COMP_HAS_CHILDREN",
                    stage="td_rules",
                    severity="error",
                    message=f"{family_str} operators cannot have children (only COMP can)",
                    location=f"operators[{index}].children",
                    path=path,
                    suggestion=f"Remove children or change operator to COMP family"
                ))

        # Rule: a name TouchDesigner takes (core/op_names.py)
        name = operator.get("name", "")
        if name:
            wrong = op_names.problem(name, f"operators[{index}]")
            if wrong:
                errors.append(ValidationError(
                    code="OPERATOR_NAME_NOT_LEGAL",
                    stage="td_rules",
                    severity="error",
                    message=wrong,
                    location=f"operators[{index}].name",
                    path=path,
                    suggestion=f"Rename it to '{op_names.legal_name(name)}'"
                ))

        # Rule: Path should be absolute and valid
        if path and not path.startswith('/'):
            warnings.append(ValidationError(
                code="RELATIVE_OPERATOR_PATH",
                stage="td_rules",
                severity="warning",
                message=f"Operator path '{path}' should be absolute (start with /)",
                location=f"operators[{index}].path",
                path=path,
                suggestion="Use absolute paths starting with /"
            ))

        return errors, warnings

    def _operator_to_dict(self, operator) -> Dict[str, Any]:
        """Convert Operator object to dict."""
        return {
            "path": operator.path,
            "name": operator.name,
            "family": operator.family.value if hasattr(operator.family, 'value') else operator.family,
            "type": operator.type,
            "children": operator.children
        }

    def _metadata_to_dict(self, metadata) -> Dict[str, Any]:
        """Convert Metadata object to dict."""
        return {
            "project_name": metadata.project_name,
            "mode": metadata.mode
        }


def validate_td_rules(network_json: Dict[str, Any], registry: OperatorRegistry = None) -> StageReport:
    """
    Convenience function to validate TouchDesigner rules.

    Args:
        network_json: Network JSON
        registry: Optional OperatorRegistry

    Returns:
        StageReport
    """
    validator = TDRulesValidator(registry)
    return validator.validate(network_json)
