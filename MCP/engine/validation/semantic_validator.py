"""Semantic Validator - Stage 2: Operator and parameter existence.

Validates that operators and parameters exist in the registry.
"""

import sys
from pathlib import Path as PathLib
sys.path.insert(0, str(PathLib(__file__).parent.parent))

import difflib
from typing import List, Dict, Any
from core.component_registry import palette_name
from core import op_types
from core.item_lists import is_item
from core.menu_values import names_written
from core.one_plane import reads as is_a_turn
from core.param_groups import block_zero
from core.param_names import TAKEN_BUT_NOT_LISTED
from core.models import ValidationError, StageReport, OperatorFamily, TDNetwork
from core.op_types import resolve as token_of
from core.operator_registry import OperatorRegistry


def _below_root(path: str, name) -> str:
    """The operator's path below the root, as the design reader's warnings give it
    (``rig/f1``): a nested operator's path starts with the root (``/project1/rig/f1``), a
    top-level one's is its name (``/f1``)."""
    parts = str(path or "").strip("/").split("/") if str(path or "").startswith("/") else []
    if not parts or not parts[-1]:
        return str(name or path)
    return "/".join(parts[1:] if len(parts) > 1 else parts)


class SemanticValidator:
    """
    Stage 2: Semantic Validation.

    Checks:
    - Operator types exist in registry
    - Families are valid
    - Parameters exist for operator type
    - Parameter values match expected types (basic)
    """

    def __init__(self, registry: OperatorRegistry = None):
        """
        Initialize semantic validator.

        Args:
            registry: OperatorRegistry (creates new if None)
        """
        self.registry = registry or OperatorRegistry()

    def validate(self, network_json: Dict[str, Any]) -> StageReport:
        """
        Validate network semantics.

        Args:
            network_json: Network JSON or TDNetwork

        Returns:
            StageReport with errors/warnings
        """
        errors = []
        warnings = []

        # Handle TDNetwork objects
        if isinstance(network_json, TDNetwork):
            # The custom parameters a top-level operator of a builder design declares
            # (FormatConverter.from_builder, by its place in ``operators``): its own,
            # never unknown.
            declared = getattr(network_json, "custom_par_names", None) or {}
            uniforms = getattr(network_json, "uniform_names", None) or {}
            operators_data = [
                {**self._operator_to_dict(op, declared.get(place)),
                 "uniform_names": uniforms.get(place)}
                for place, op in enumerate(network_json.operators)]
            # The nodes of a builder design below its top-level operators (containers and
            # what is inside them, at any depth): FormatConverter.from_builder keeps them
            # here, read by core/design.py as the builder writes them. They come with
            # their type and without parameters: parameter names are checked at the top
            # level only (ticket 83).
            operators_data += list(getattr(network_json, "nested_operators", None) or [])
        else:
            operators_data = network_json.get("operators", [])

        # Validate each operator
        for idx, operator in enumerate(operators_data):
            for found in self._validate_operator(operator, idx):
                (warnings if found.severity == "warning" else errors).append(found)

        status = "PASS" if len(errors) == 0 else "FAIL"

        return StageReport(
            stage="semantic",
            status=status,
            errors=errors,
            warnings=warnings
        )

    def _operator_to_dict(self, operator, custom_parameters=None) -> Dict[str, Any]:
        """Convert Operator object to dict for validation."""
        return {
            "path": operator.path,
            "name": operator.name,
            "family": operator.family.value if hasattr(operator.family, 'value') else operator.family,
            "type": operator.type,
            "parameters": operator.parameters,
            "custom_parameters": list(custom_parameters or [])
        }

    def type_errors(self, operators: List[Dict[str, Any]]) -> List[ValidationError]:
        """What is wrong with the family and the type of each operator: the first part of
        what ``validate`` reports for it, and all of it that td_build_project asks before
        it builds (ticket 84: one judgement of an operator type for both tools)."""
        return [error for index, operator in enumerate(operators)
                for error in self._type_errors(operator, index)[0]]

    def _validate_operator(self, operator: Dict[str, Any], index: int) -> List[ValidationError]:
        """Validate single operator."""
        errors, family = self._type_errors(operator, index)
        if errors:
            return errors  # Can't validate parameters without operator spec
        path = operator.get("path", f"operator[{index}]")
        where = operator.get("location") or f"operators[{index}]"
        type_name = operator.get("type", "")

        # Validate parameters
        parameters = operator.get("parameters", {})
        if parameters:
            # A COMP's own custom parameters (customPars) are set like built-in ones and
            # are in no KB list. On another family they have no effect and declare nothing.
            custom = (set(operator.get("custom_parameters") or ())
                      if family == OperatorFamily.COMP else set())
            # A value under the name of a uniform the operator lists is that uniform's
            # (core/glsl_uniforms.py, ticket 272).
            custom |= set(operator.get("uniform_names") or ())
            param_errors = self._validate_parameters(family, type_name, parameters, index, path,
                                                     where, custom)
            errors.extend(param_errors)

        return errors

    def _type_errors(self, operator: Dict[str, Any], index: int):
        """(the errors of an operator's family and type, its family when it has one)."""
        errors = []
        path = operator.get("path", f"operator[{index}]")
        where = operator.get("location") or f"operators[{index}]"

        # Validate family
        family_str = operator.get("family", "")
        if not family_str:
            errors.append(ValidationError(
                code="MISSING_FAMILY",
                stage="semantic",
                severity="error",
                message="Operator missing 'family' field",
                location=f"{where}.family",
                path=path,
                suggestion="Add family: CHOP, TOP, SOP, DAT, COMP, MAT, or POP"
            ))
            return errors, None  # Can't continue without family

        try:
            family = OperatorFamily(family_str)
        except ValueError:
            errors.append(ValidationError(
                code="INVALID_FAMILY",
                stage="semantic",
                severity="error",
                message=f"Invalid operator family: '{family_str}'",
                location=f"{where}.family",
                path=path,
                suggestion="Use one of: CHOP, TOP, SOP, DAT, COMP, MAT, POP"
            ))
            return errors, None

        # Validate operator type
        type_name = operator.get("type", "")
        if not type_name:
            errors.append(ValidationError(
                code="MISSING_TYPE",
                stage="semantic",
                severity="error",
                message="Operator missing 'type' field",
                location=f"{where}.type",
                path=path,
                suggestion="Add operator type (e.g., 'noise', 'render', etc.)"
            ))
            return errors, family

        # Check if operator exists in registry
        if not self.registry.validate_operator_type(family, type_name):
            # The near names and a palette component of that name stand in the sentence,
            # which td_build_project gives too (ticket 251).
            similar = self._find_similar_operators(family, type_name)
            suggestion = f"Did you mean one of: {', '.join(similar[:3])}?" if similar else \
                        f"Check available {family_str} operators in registry"
            message = f"Operator type '{family_str}:{type_name}' does not exist"
            # 'Noise' with "family": "TOP" is the Noise TOP in another letter case, not the
            # palette's noise component: that advice only where the family has no such type.
            component = palette_name(type_name)
            if component and not self.registry.validate_operator_type(
                    family, str(type_name).lower()):
                message += (f". '{component}' is a component of the palette: write "
                            f"\"palette\": \"{component}\" in place of \"type\" and "
                            f"\"family\"")
            if similar:
                message += f". {suggestion}"

            errors.append(ValidationError(
                code="UNKNOWN_OPERATOR_TYPE",
                stage="semantic",
                severity="error",
                message=message,
                location=f"{where}.type",
                path=path,
                suggestion=suggestion
            ))
            return errors, family

        # Ticket 278: a type TouchDesigner renamed or replaced is refused, in the words the
        # lookup tools use (core/op_types.py). A deprecated one is a warning of the design
        # reader's (core/design_parts.py), which the build gives too.
        gone = op_types.retired(f"{family_str}:{type_name}")
        if gone is not None and gone.refused:
            errors.append(ValidationError(
                code="RETIRED_OPERATOR_TYPE",
                stage="semantic",
                severity="error",
                message=op_types.retired_sentence(_below_root(path, operator.get("name")),
                                                  f"{family_str}:{type_name}"),
                location=f"{where}.type",
                path=path,
                suggestion=(f'Use "type": "{gone.successor_type}" with "family": '
                            f'"{gone.successor_family}"') if gone.successor_type else None
            ))

        return errors, family

    def _validate_parameters(self, family: OperatorFamily, type_name: str,
                            parameters: Dict[str, Any], op_index: int, op_path: str,
                            where: str = None, custom=()) -> List[ValidationError]:
        """Validate operator parameters. ``custom``: the names the operator declares as
        its own custom parameters; they are not looked up."""
        errors = []
        where = where or f"operators[{op_index}]"

        # Get parameter specs from registry
        param_specs = self.registry.get_parameters(family, type_name)
        param_codes = {spec.code for spec in param_specs}
        written = None      # {name as given: the names a build writes it under}, once needed

        # Check each parameter
        for param_name, param_value in parameters.items():
            if is_item(f"{family.value}:{type_name}", param_name):
                continue  # a point or layer: the td_rules stage judges it (core/item_lists.py)
            if param_name in custom:
                continue  # the operator's own: the td_rules stage judges its value
            # Check if parameter exists
            if not self.registry.has_parameter(family, type_name, param_name):
                # A name of block N of a sequence is a parameter where block 0 has that
                # field (``vec1name`` beside ``vec0name``): the KB lists block 0 (ticket 248).
                zero = block_zero(f"{family.value}:{type_name}", param_name)
                if zero and self.registry.has_parameter(family, type_name, zero):
                    continue
                # ``rz`` on an operator with one angle: the build writes it as that angle, or
                # says what it leaves out, and so does the td_rules stage (ticket 291).
                if is_a_turn(f"{family.value}:{type_name}", param_name):
                    continue
                # A word or a label the build writes under another name is judged by that one
                # (``freq`` of an LFO CHOP, ``translate`` of a Geometry COMP, "Filter Size" of a
                # Blur TOP), and one it leaves out is the td_rules stage's (ticket 273).
                if written is None:
                    written = self._names_written(family, type_name, parameters)
                token, names = written
                if param_name in names and all(
                        name != param_name and self._is_parameter(family, type_name, token, name)
                        for name in names[param_name]):
                    continue
                spec = self.registry.get_operator(family, type_name)
                current = spec.current_name(param_name) if spec else None
                if current:
                    # TouchDesigner renamed it and still accepts the old name.
                    errors.append(ValidationError(
                        code="RENAMED_PARAMETER",
                        stage="semantic",
                        severity="warning",
                        message=(f"Parameter '{param_name}' of {family.value}:{type_name} is now "
                                 f"called '{current}'. TouchDesigner still accepts the old "
                                 f"name, but what it means and its menu words can differ"),
                        location=f"{where}.parameters.{param_name}",
                        path=op_path,
                        suggestion=f"Use '{current}'"
                    ))
                    continue
                # Parameter doesn't exist
                errors.append(ValidationError(
                    code="UNKNOWN_PARAMETER",
                    stage="semantic",
                    severity="error",
                    message=f"Parameter '{param_name}' does not exist for {family.value}:{type_name}",
                    location=f"{where}.parameters.{param_name}",
                    path=op_path,
                    suggestion=f"Check operator documentation for valid parameters"
                ))

        return errors

    @staticmethod
    def _names_written(family: OperatorFamily, type_name: str, parameters: Dict[str, Any]):
        """(the operator's build token, ``menu_values.names_written`` of its parameters);
        nothing written where no KB can be asked."""
        token = token_of(type_name, explicit_family=family.value)
        try:
            return token, names_written(parameters, token, type_name)
        except (OSError, ValueError):
            return token, {}

    def _is_parameter(self, family: OperatorFamily, type_name: str, token: str,
                      name: str) -> bool:
        """Whether ``name`` is a parameter the operator has: one the KB lists, one of a later
        block of a sequence, one the KB is known to lack or an old name (``param_names``)."""
        zero = block_zero(token, name)
        return (self.registry.has_parameter(family, type_name, name)
                or bool(zero) and self.registry.has_parameter(family, type_name, zero)
                or name in TAKEN_BUT_NOT_LISTED.get(token, ()))

    def _find_similar_operators(self, family: OperatorFamily, type_name: str) -> List[str]:
        """Up to five types of ``family`` near ``type_name``: the one it is in another letter
        case (``Noise``: ``noise``), the ones that hold it (``moviefile``: ``moviefilein``,
        ``moviefileout``), then the ones it holds that are longer than three letters
        (``noisetop``: ``noise``), then the closest by spelling. A short type such as ``in``
        is in many words and says nothing (ticket 251). A type TouchDesigner retired
        (``core/op_types.py``) is never one: in its place comes the type the KB names as its
        successor in the family (``forcee``: ``forceradial``, not ``force``), or nothing."""
        known = {}
        for op in self.registry.get_operators_by_family(family):
            op_type = op.op_type.split(':', 1)[-1]
            known.setdefault(op_type.lower(), op_type)
        low = str(type_name).lower()
        same = [low] if low in known and known[low] != type_name else []
        holds = sorted(k for k in known if low and low in k and k != low)
        held = sorted((k for k in known if len(k) > 3 and k in low and k != low),
                      key=len, reverse=True)
        close = difflib.get_close_matches(low, list(known), n=5, cutoff=0.8)
        fam = getattr(family, "value", family)
        near = []
        for k in dict.fromkeys(same + holds + held + close):
            gone = op_types.retired(f"{fam}:{k}")
            if gone is None:
                near.append(known[k])
                continue
            # the word the retired type's own sentence gives (glsladv for GLSL Advanced POP)
            after = str(gone.successor_type or "").lower()
            if after and gone.successor_family == fam and not op_types.retired(f"{fam}:{after}") \
                    and self.registry.validate_operator_type(family, after):
                near.append(known.get(after, after))
        return list(dict.fromkeys(near))[:5]


def validate_semantics(network_json: Dict[str, Any], registry: OperatorRegistry = None) -> StageReport:
    """
    Convenience function to validate network semantics.

    Args:
        network_json: Network JSON
        registry: Optional OperatorRegistry

    Returns:
        StageReport
    """
    validator = SemanticValidator(registry)
    return validator.validate(network_json)
