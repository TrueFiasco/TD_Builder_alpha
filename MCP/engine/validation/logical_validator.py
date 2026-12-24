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
from core.wires import connection_place, node_at
from validation.component_source_validator import _norm_identity, component_wire_ends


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

        # A palette / external .tox component is a COMP placeholder: what flows in and out
        # of it is its In/Out ops' family, resolved from the registry (component_wire_ends).
        components, ends = {}, []

        # Handle TDNetwork objects
        if isinstance(network_json, TDNetwork):
            operators_data = [self._operator_to_dict(op) for op in network_json.operators]
            connections_data = [self._connection_to_dict(c) for c in network_json.connections]
            root = (network_json.metadata.root_comp or "").strip("/")
            for op in network_json.operators:
                iface = (op.custom_data or {}).get("component_interface") or {}
                # ... and a COMP the design defines with In or Out ops inside it
                if iface.get("kind") in ("palette", "external_tox") or (
                        iface.get("kind") == "comp"
                        and (iface.get("inputs") or iface.get("outputs"))):
                    components[_norm_identity(op.path, root)] = iface
            if components:
                ends = component_wire_ends(components, [
                    (_norm_identity(c.source, root), _norm_identity(c.target, root))
                    for c in network_json.connections])
        else:
            operators_data = network_json.get("operators", [])
            connections_data = network_json.get("connections", [])

        # Build operator map
        operator_map = {op.get("path"): op for op in operators_data if op.get("path")}

        # Check for circular parent-child relationships
        cycle_errors = self._check_circular_hierarchy(operators_data)
        errors.extend(cycle_errors)

        # Check connection type compatibility
        for idx, connection in enumerate(connections_data):
            source = connection.get("from") or connection.get("source")
            target = connection.get("to") or connection.get("target")

            if ends:
                error = self._component_family_error(connection_place(network_json, idx),
                                                     source, target, ends[idx],
                                                     components, operator_map, root)
                if error is not None:
                    if error:
                        errors.append(error)
                    continue

            if source in operator_map and target in operator_map:
                source_op = operator_map[source]
                target_op = operator_map[target]

                # Get families
                source_family = source_op.get("family")
                target_family = target_op.get("family")

                # Check type compatibility
                if source_family and target_family:
                    if (not self._are_families_compatible(source_family, target_family)
                            and source_family != self._converts_from(target_op)):
                        errors.append(ValidationError(
                            code="INCOMPATIBLE_CONNECTION_TYPES",
                            stage="logical",
                            severity="error",
                            message=f"Cannot connect {source_family} to {target_family}",
                            location=connection_place(network_json, idx),
                            suggestion=f"Connect {source_family} -> {source_family} instead"
                        ))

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

    def _component_family_error(self, place, source, target, end_pair, components,
                                operator_map, root):
        """A wire with a palette / external_tox end, judged by the family of the In/Out op
        it binds to. None when neither end is such a component (the ordinary check runs);
        False when there is nothing to report (families fit, or an end's connector is
        unknown — the component_wiring stage says why); otherwise the error."""
        # The component each end is at. An operator the design lists is itself, though it
        # stands inside a component (one that names a "parent").
        at = [(None, []) if path in operator_map and named not in components
              else node_at(components, named)
              for path, named in ((p, _norm_identity(p, root)) for p in (source, target))]
        heads = [head for head, _ in at]
        if not any(heads):
            return None
        sides = []
        for path, (head, inner), end, kind in ((source, at[0], end_pair[0], "Out"),
                                               (target, at[1], end_pair[1], "In")):
            if head:
                if components[head].get("kind") == "comp":
                    conns = components[head].get("outputs" if kind == "Out" else "inputs") or []
                    if not conns:
                        return None
                    fits = [c for c in conns if not inner or c["name"] == "/".join(inner)]
                    # Bare: which connector it takes is the wiring stage's business; the
                    # family is certain only when every candidate has the same one.
                    end = fits[0] if len({c["family"] for c in fits}) == 1 else None
                if end is None or not end.get("family"):
                    return False
                sides.append((end["family"],
                              f"'{head}' ({kind} op '{end['name']}' is {end['family']})"))
            else:
                op = operator_map.get(path)
                if op is None or not op.get("family"):
                    return False
                sides.append((op["family"], f"'{_norm_identity(path, root)}' ({op['family']})"))
        (sf, s_desc), (tf, t_desc) = sides
        # A design component wired to a COMP with nothing inside it: an empty COMP, or one
        # joined COMP to COMP. Which one is not known here, so nothing is claimed.
        if "COMP" in (sf, tf) and any(components.get(h, {}).get("kind") == "comp" for h in heads):
            return False
        if self._are_families_compatible(sf, tf):
            return False
        # From a component's Out op into a conversion operator that reads its family: the
        # build turns the wire into the operator's source parameter (ticket 168).
        if heads[1] not in components and sf == self._converts_from(operator_map[target]):
            return False
        return ValidationError(
            code="INCOMPATIBLE_CONNECTION_TYPES",
            stage="logical",
            severity="error",
            message=(f"Cannot connect {sf} to {tf}: {s_desc} feeds {t_desc}. Connect "
                     f"{sf} -> {sf} (or {tf} -> {tf}), converting between the families "
                     f"with an operator made for it if needed."),
            location=place,
            suggestion=f"Connect {sf} -> {sf} instead"
        )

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

    def _are_families_compatible(self, source_family: str, target_family: str) -> bool:
        """
        Check if two operator families can be connected.

        Rules:
        - CHOP -> CHOP: Yes
        - TOP -> TOP: Yes
        - SOP -> SOP: Yes
        - DAT -> DAT: Yes
        - MAT -> TOP/SOP: Yes (materials can go to geometry/texture)
        - COMP -> Any: No (COMPs don't have direct connections)
        - Different families: Generally no
        """
        # Same family is always compatible
        if source_family == target_family:
            return True

        # MAT can connect to TOP or SOP
        if source_family == "MAT" and target_family in ["TOP", "SOP"]:
            return True

        # CHOP can sometimes connect to others (exporters)
        # For now, be strict
        return False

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
