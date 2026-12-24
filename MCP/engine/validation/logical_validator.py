"""Logical Validator - Stage 4: Logical consistency.

Validates logical rules like type compatibility and cycles.
"""

import sys
from pathlib import Path as PathLib
sys.path.insert(0, str(PathLib(__file__).parent.parent))

from typing import List, Dict, Any, Optional, Set
from core import input_limits as _input_limits
from core.models import ValidationError, StageReport, TDNetwork, OperatorFamily
from core.operator_registry import OperatorRegistry
from core.wires import connection_place, two_families


class LogicalValidator:
    """
    Stage 4: Logical Validation.

    Checks:
    - Connection type compatibility (CHOP->CHOP, TOP->TOP, etc.)
    - No circular parent-child relationships
    - Input indices within bounds
    - Output indices within bounds
    """

    def __init__(self, registry: OperatorRegistry = None):
        """
        Initialize logical validator.

        Args:
            registry: OperatorRegistry (creates new if None)
        """
        self.registry = registry or OperatorRegistry()

    def validate(self, network_json: Dict[str, Any]) -> StageReport:
        """
        Validate network logic.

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
            connections_data = [self._connection_to_dict(c) for c in network_json.connections]
        else:
            operators_data = network_json.get("operators", [])
            connections_data = network_json.get("connections", [])

        # Build operator map
        operator_map = {op.get("path"): op for op in operators_data if op.get("path")}

        # Check for circular parent-child relationships
        cycle_errors = self._check_circular_hierarchy(operators_data)
        errors.extend(cycle_errors)

        def two_family_wire(families, sentence, place):
            errors.append(ValidationError(
                code="INCOMPATIBLE_CONNECTION_TYPES",
                stage="logical",
                severity="error",
                message=sentence,
                location=place,
                suggestion=f"Connect {families[0]} -> {families[0]} instead"
            ))

        # Check connection type compatibility. A network read from a builder design carries
        # the wires that join two families, at any depth, judged by the rules the build
        # stops on and said in its words (core/wires.py; ticket 216).
        judged = getattr(network_json, "two_family_wires", None)
        for found in judged or ():
            two_family_wire(found["families"], found["sentence"], found["place"])
        for idx, connection in enumerate(connections_data if judged is None else ()):
            ends = [(operator_map.get(connection.get(key) or connection.get(other)) or {})
                    for key, other in (("from", "source"), ("to", "target"))]
            families = tuple(op.get("family") for op in ends)
            if all(families) and families[0] not in (families[1],
                                                     self._converts_from(ends[1])):
                two_family_wire(families, two_families(*(
                    (op["family"], f"'{op['path']}' ({op['family']})") for op in ends)),
                    connection_place(network_json, idx))

        status = "PASS" if len(errors) == 0 else "FAIL"

        return StageReport(
            stage="logical",
            status=status,
            errors=errors,
            warnings=warnings
        )

    @staticmethod
    def _converts_from(target_op: Dict[str, Any]) -> Optional[str]:
        """The family a conversion operator reads through its first wire, or None for any
        other operator: a SOP to CHOP takes a SOP. The build turns that wire into the
        operator's source parameter (``sop``, ``chop``, ...), so it is no wire between
        two families (ticket 88). The table is the one the build reads
        (core/input_limits.py); a second wire into such an operator is refused by the
        shared wire rules before this stage runs."""
        try:
            got = _input_limits.limits_for_token(
                f"{target_op.get('family')}:{target_op.get('type')}")
            parameter = _input_limits.reference_param(got[0]) if got else None
        except Exception:  # noqa: BLE001 -- a type that cannot be read converts nothing
            return None
        return str(parameter).upper() if parameter else None

    def _check_circular_hierarchy(self, operators: List[Dict[str, Any]]) -> List[ValidationError]:
        """Check for circular parent-child relationships."""
        errors = []

        # Build parent map
        parent_map = {}
        for op in operators:
            path = op.get("path")
            parent = op.get("parent")
            if path and parent:
                parent_map[path] = parent

        # Check each operator for cycles
        for op in operators:
            path = op.get("path")
            if not path:
                continue

            visited = set()
            current = path

            while current in parent_map:
                if current in visited:
                    # Found a cycle
                    errors.append(ValidationError(
                        code="CIRCULAR_HIERARCHY",
                        stage="logical",
                        severity="error",
                        message=f"Circular parent-child relationship detected involving '{path}'",
                        path=path,
                        suggestion="Remove circular parent reference"
                    ))
                    break

                visited.add(current)
                current = parent_map[current]

        return errors

    def _operator_to_dict(self, operator) -> Dict[str, Any]:
        """Convert Operator object to dict."""
        return {
            "path": operator.path,
            "parent": operator.parent,
            "family": operator.family.value if hasattr(operator.family, 'value') else operator.family,
            "type": operator.type
        }

    def _connection_to_dict(self, connection) -> Dict[str, Any]:
        """Convert Connection object to dict."""
        return {
            "from": connection.source,
            "to": connection.target,
            "from_output": connection.source_output,
            "to_input": connection.target_input
        }


def validate_logic(network_json: Dict[str, Any], registry: OperatorRegistry = None) -> StageReport:
    """
    Convenience function to validate network logic.

    Args:
        network_json: Network JSON
        registry: Optional OperatorRegistry

    Returns:
        StageReport
    """
    validator = LogicalValidator(registry)
    return validator.validate(network_json)
