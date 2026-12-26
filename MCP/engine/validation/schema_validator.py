"""Schema Validator - Stage 1: JSON Schema validation.

Validates network JSON against the unified v2 schema.
"""

import json
import sys
from pathlib import Path as PathLib
sys.path.insert(0, str(PathLib(__file__).parent.parent))

from pathlib import Path
from typing import List, Dict, Any

try:
    import jsonschema
    from jsonschema import Draft7Validator, ValidationError as JSONSchemaError
    HAS_JSONSCHEMA = True
except ImportError:
    HAS_JSONSCHEMA = False

from core.models import ValidationError, StageReport


def _in_order(schema_errors, document) -> List['JSONSchemaError']:
    """The library's errors in one order for one document: by the place, in the order the
    document gives its parts (what holds a fault before what is inside it), then by the rule
    that is broken, then by the text. The library checks the names under
    ``additionalProperties`` (an operator's parameters) as a set, so its own order follows
    Python's hash seed: two answers for one design differed, and the answer budget cut
    another finding from run to run (ticket 162)."""
    positions: Dict[int, Dict[str, int]] = {}    # id(an object of the document) -> its keys

    def place(err):
        steps, here = [], document
        for step in err.absolute_path:
            if isinstance(here, dict):
                keys = positions.get(id(here))
                if keys is None:
                    keys = positions[id(here)] = {key: i for i, key in enumerate(here)}
                steps.append(keys[step])
            else:
                steps.append(step)
            here = here[step]
        return steps

    return sorted(schema_errors, key=lambda err: (place(err), str(err.validator), err.message))


class SchemaValidator:
    """
    Stage 1: JSON Schema Validation.

    Validates network JSON structure against unified_v2.schema.json.
    Catches structural errors before semantic validation.
    """

    def __init__(self, schema_path: Path = None):
        """
        Initialize schema validator.

        Args:
            schema_path: Path to unified_v2.schema.json (auto-detect if None)
        """
        if schema_path is None:
            schema_path = Path(__file__).parent.parent / "schemas" / "unified_v2.schema.json"

        self.schema_path = Path(schema_path)
        self.schema = self._load_schema()
        self.validator = None

        if HAS_JSONSCHEMA and self.schema:
            self.validator = Draft7Validator(self.schema)

    def _load_schema(self) -> Dict[str, Any]:
        """Load JSON schema from file."""
        if not self.schema_path.exists():
            return {}

        with open(self.schema_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def validate(self, network_json: Dict[str, Any]) -> StageReport:
        """
        Validate network JSON against schema.

        Args:
            network_json: Network JSON to validate

        Returns:
            StageReport with errors/warnings
        """
        errors = []
        warnings = []

        if not HAS_JSONSCHEMA:
            warnings.append(ValidationError(
                code="JSONSCHEMA_NOT_AVAILABLE",
                stage="schema",
                severity="warning",
                message="jsonschema library not available - schema validation skipped",
                suggestion="Install jsonschema: pip install jsonschema"
            ))
            return StageReport(
                stage="schema",
                status="PASS",
                errors=errors,
                warnings=warnings
            )

        if not self.schema:
            warnings.append(ValidationError(
                code="SCHEMA_NOT_FOUND",
                stage="schema",
                severity="warning",
                message=f"Schema not found at {self.schema_path}",
                suggestion="Ensure unified_v2.schema.json exists"
            ))
            return StageReport(
                stage="schema",
                status="PASS",
                errors=errors,
                warnings=warnings
            )

        # Convert TDNetwork to dict if needed
        from core.models import TDNetwork, Connection, ParameterValue
        from core.param_values import value_and_expr
        if isinstance(network_json, TDNetwork):
            # Convert to dict
            from enum import Enum
            def _serialize(obj):
                """Recursively serialize dataclasses and enums."""
                if isinstance(obj, Enum):
                    return obj.value
                elif isinstance(obj, Connection):
                    # Special handling for Connection to map source->from, target->to
                    return {
                        "from": obj.source,
                        "to": obj.target,
                        "from_output": obj.source_output,
                        "to_input": obj.target_input
                    }
                elif isinstance(obj, ParameterValue):
                    # Special handling for ParameterValue - simplify to just the value or expression
                    if obj.expression:
                        # Return expression string directly (schema accepts string for
                        # parameters). With or without a mode: the build writes it as one.
                        return obj.expression
                    else:
                        # Return constant value
                        return obj.value
                elif hasattr(obj, '__dict__'):
                    result = {}
                    for key, value in obj.__dict__.items():
                        # Skip None values to reduce schema errors
                        if value is not None:
                            result[key] = _serialize(value)
                    return result
                elif isinstance(obj, dict):
                    return {k: _serialize(v) for k, v in obj.items() if v is not None}
                elif isinstance(obj, (list, tuple)):
                    return [_serialize(item) for item in obj]
                else:
                    return obj

            def _as_read(value, said_elsewhere):
                """What the build reads out of one value: the constant or the expression's
                text. An object no build reads comes back as it is. from_builder has refused
                it before this stage, but for a component's own parameter, whose sentence
                the td_rules stage says: that one passes here."""
                if not isinstance(value, dict):
                    return value
                try:
                    constant, expression, _promote = value_and_expr("", "", value)
                except ValueError:
                    return "" if said_elsewhere else value
                return expression or constant

            # by its place in ``operators`` (FormatConverter.from_builder)
            declared = getattr(network_json, "custom_par_names", None) or {}

            def _blocks(name, value, said):
                """The fields of a list of blocks (``"fills": [{"names": "a"}]``), as both
                builds write them (``fills0names``), or None (tickets 254 and 245)."""
                if not isinstance(value, list) or not any(isinstance(x, dict) for x in value):
                    return None
                try:
                    from core.menu_values import block_pairs
                    return block_pairs(name, value, f"{said.get('family')}:{said.get('type')}")
                except Exception:  # noqa: BLE001 -- no KB: the schema says what it says
                    return None

            def _operator(place, op):
                """An operator, each parameter value as the build reads it (ticket 166): the
                schema's list of ways to write one fits an object twice and refuses it. A
                list of blocks is read as its fields, as the build writes them."""
                said = _serialize(op)
                params = said.get("parameters") if isinstance(said, dict) else None
                if isinstance(params, dict):
                    own = declared.get(place) or ()
                    for name in [k for k in params if k not in own]:
                        pairs = _blocks(name, params[name], said)
                        if pairs:
                            del params[name]
                            for field, one in pairs:
                                params.setdefault(field, one)
                    for name, value in params.items():
                        value = _as_read(value, name in own)
                        if isinstance(value, list):
                            value = [int(x) if isinstance(x, bool) else x
                                     for x in (_as_read(x, name in own) for x in value)]
                        params[name] = value
                return said

            network_dict = {
                "format_version": network_json.format_version,
                "format_layer": network_json.format_layer.value,
                "metadata": _serialize(network_json.metadata),
                "operators": [_operator(place, op)
                              for place, op in enumerate(network_json.operators)],
                "connections": [_serialize(conn) for conn in network_json.connections]
            }
        else:
            network_dict = network_json

        # Validate using jsonschema
        try:
            # Check if validator exists
            if self.validator is None:
                raise Exception("Validator not initialized")

            # Validate
            schema_errors = _in_order(self.validator.iter_errors(network_dict), network_dict)

            for err in schema_errors:
                # Convert jsonschema error to ValidationError
                location = ".".join(str(p) for p in err.path) if err.path else "root"

                error = ValidationError(
                    code="SCHEMA_VIOLATION",
                    stage="schema",
                    severity="error",
                    message=err.message,
                    location=location,
                    suggestion=self._get_suggestion(err)
                )
                errors.append(error)

        except Exception as e:
            errors.append(ValidationError(
                code="SCHEMA_VALIDATION_ERROR",
                stage="schema",
                severity="error",
                message=f"Schema validation failed: {str(e)}",
                suggestion="Check network JSON structure"
            ))

        status = "PASS" if len(errors) == 0 else "FAIL"

        return StageReport(
            stage="schema",
            status=status,
            errors=errors,
            warnings=warnings
        )

    def _get_suggestion(self, err: 'JSONSchemaError') -> str:
        """Get helpful suggestion for schema error."""
        if "required" in err.message.lower():
            return "Add the required field to the JSON"
        elif "type" in err.message.lower():
            return "Check that the value has the correct data type"
        elif "enum" in err.message.lower():
            return "Use one of the allowed values"
        elif "pattern" in err.message.lower():
            return "Ensure the string matches the expected pattern"
        else:
            return "Review the schema specification"


def validate_schema(network_json: Dict[str, Any], schema_path: Path = None) -> StageReport:
    """
    Convenience function to validate network JSON against schema.

    Args:
        network_json: Network JSON
        schema_path: Optional path to schema

    Returns:
        StageReport
    """
    validator = SchemaValidator(schema_path)
    return validator.validate(network_json)
