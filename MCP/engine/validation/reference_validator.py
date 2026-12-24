"""Reference Validator - Stage 3: Reference validity.

Validates that all references (connections, parents, children) resolve correctly.
"""

import sys
from pathlib import Path as PathLib
sys.path.insert(0, str(PathLib(__file__).parent.parent))

from typing import List, Dict, Any, Set
from core.format_converter import declared_paths
from core.models import ValidationError, StageReport, TDNetwork
from core.wires import connection_place, in_the_root


class ReferenceValidator:
    """
    Stage 3: Reference Validation.

    Checks:
    - All operator paths are unique
    - Parent operators exist
    - Connection sources exist
    - Connection targets exist
    - Children are listed in parent's children array
    - No dangling references
    """

    def validate(self, network_json: Dict[str, Any]) -> StageReport:
        """
        Validate network references.

        Args:
            network_json: Network JSON or TDNetwork

        Returns:
            StageReport with errors/warnings
        """
        errors = []
        warnings = []

        component_roots = set()

        # Handle TDNetwork objects
        if isinstance(network_json, TDNetwork):
            operators_data = [self._operator_to_dict(op) for op in network_json.operators]
            connections_data = [self._connection_to_dict(c) for c in network_json.connections]
            root_comp = f"/{network_json.metadata.root_comp}"
            # from_builder flattens containers away; it records what it dropped here.
            nested_paths = set(getattr(network_json, "declared_paths", None) or ())
            # A palette / external .tox component's inside is not in the design: a wire to
            # '<comp>/<In or Out op>' is judged against its real connectors by the
            # component_wiring stage, not here.
            for op in network_json.operators:
                kind = ((op.custom_data or {}).get("component_io") or {}).get("kind")
                if kind in ("palette", "external_tox"):
                    component_roots.add(op.path.rstrip("/") + "/")
                    component_roots.add(f"{root_comp}/{op.name}/")
        else:
            operators_data = network_json.get("operators", [])
            connections_data = network_json.get("connections", [])
            metadata = network_json.get("metadata", {})
            root_comp = f"/{metadata.get('root_comp', 'project1')}"
            nested_paths = declared_paths(network_json, metadata.get("root_comp", "project1"))

        # Build operator path set for fast lookup (including root comp)
        operator_paths = {op.get("path") for op in operators_data if op.get("path")}
        operator_paths.add(root_comp)  # Root component always exists
        # Containers and the operators inside them (any depth) are created by the builder too.
        operator_paths |= nested_paths

        # Check for duplicate paths: where the build writes each operator, when the network
        # was read from a builder design (FormatConverter.from_builder: an operator of the
        # "parent" form sits inside its parent in a .tox, so ``a`` in ``p`` and ``a`` in
        # ``q`` are two paths; ticket 217), else the operators' own paths.
        built = getattr(network_json, "built_paths", None)
        path_counts = {}
        for path in built if built is not None else (op.get("path") for op in operators_data):
            if path:
                path_counts[path] = path_counts.get(path, 0) + 1

        for path, count in path_counts.items():
            if count > 1:
                errors.append(ValidationError(
                    code="DUPLICATE_OPERATOR_PATH",
                    stage="reference",
                    severity="error",
                    message=f"Duplicate operator path: '{path}' appears {count} times",
                    path=path,
                    suggestion="Ensure all operator paths are unique"
                ))

        # Validate parent references
        for idx, operator in enumerate(operators_data):
            path = operator.get("path")
            parent = operator.get("parent")

            if parent:
                # The root is there under either of its names, as td_convert reads a path
                # (core/wires.py; ticket 298).
                above = [part for part in str(parent).split("/") if part]
                if parent not in operator_paths and not in_the_root(above, root_comp[1:]):
                    errors.append(ValidationError(
                        code="MISSING_PARENT",
                        stage="reference",
                        severity="error",
                        message=f"Parent '{parent}' does not exist",
                        location=f"operators[{idx}].parent",
                        path=path,
                        suggestion=f"Create parent operator or fix parent path"
                    ))

        def inside_component(p) -> bool:
            return bool(p) and any(p.startswith(r) for r in component_roots)

        def missing_end(end, sentence, place):
            errors.append(ValidationError(
                code=f"MISSING_CONNECTION_{'SOURCE' if end == 'from' else 'TARGET'}",
                stage="reference",
                severity="error",
                message=sentence,
                location=place,
                suggestion="Check operator path spelling or create the operator"
            ))

        # Validate connections. A network read from a builder design carries the ends that
        # name no operator, at any depth, judged by the rules the build stops on and said
        # in its words (core/wires.py; ticket 153). Any other network is judged by its paths.
        judged = getattr(network_json, "missing_ends", None)
        for lost in judged or ():
            missing_end(lost["end"], lost["sentence"], lost["place"])
        for idx, connection in enumerate(connections_data if judged is None else ()):
            source = connection.get("from") or connection.get("source")
            target = connection.get("to") or connection.get("target")
            if inside_component(source):
                source = None
            if inside_component(target):
                target = None

            for end, path in (("from", source), ("to", target)):
                if path and path not in operator_paths:
                    what = "source" if end == "from" else "target"
                    missing_end(end, f"Connection {what} '{path}' does not exist",
                                connection_place(network_json, idx, end))

        # Validate children references (optional - warning only)
        for idx, operator in enumerate(operators_data):
            path = operator.get("path")
            children = operator.get("children", [])

            for child_path in children:
                if child_path not in operator_paths:
                    warnings.append(ValidationError(
                        code="MISSING_CHILD",
                        stage="reference",
                        severity="warning",
                        message=f"Child '{child_path}' not found in operators list",
                        location=f"operators[{idx}].children",
                        path=path,
                        suggestion="Remove from children list or add the operator"
                    ))

        status = "PASS" if len(errors) == 0 else "FAIL"

        return StageReport(
            stage="reference",
            status=status,
            errors=errors,
            warnings=warnings
        )

    def _operator_to_dict(self, operator) -> Dict[str, Any]:
        """Convert Operator object to dict."""
        return {
            "path": operator.path,
            "parent": operator.parent,
            "children": operator.children
        }

    def _connection_to_dict(self, connection) -> Dict[str, Any]:
        """Convert Connection object to dict."""
        return {
            "from": connection.source,
            "to": connection.target
        }


def validate_references(network_json: Dict[str, Any]) -> StageReport:
    """
    Convenience function to validate network references.

    Args:
        network_json: Network JSON

    Returns:
        StageReport
    """
    validator = ReferenceValidator()
    return validator.validate(network_json)
