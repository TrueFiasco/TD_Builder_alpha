"""Single construction seam for the offline validation stack.

THE one place the OperatorRegistry -> FormatConverter -> ValidationPipeline
trio is wired. Consumers: MCP/server_core/mcp_server.py (td_validate /
td_convert handler singletons), eval/agent_eval/score.py (out-of-band scorer),
eval/build_gate/track_a_offline.py (in-process gate), cli/td_validate.py,
cli/td_build.py. Before this seam the trio construction was copy-pasted at
all five sites, each promising in a comment to stay in sync with the others.
build_converter() is the registry + converter pair alone (cli/td_convert.py); the
trio is built on it.

LIGHT-DEPS CONTRACT: importing THIS MODULE is dependency-free (sys/pathlib
only -- the trio imports live inside the factory), so light-deps consumers
(score.py: no mcp_server, no ML stack) can import it unconditionally.

KB CONTRACT: OperatorRegistry() reads KB/operators.json at construction and
raises FileNotFoundError when the KB is absent. That is deliberately
PROPAGATED -- each consumer owns its own degradation story (mcp_server flips
UNIFIED_SYSTEM_ENABLED; score.validate_design never raises; the CLI exits 2).

Both contracts are pinned by tests/engine/test_validation_stack_seam.py.

validate_finding() is the one shape of an error or a warning in an answer: the
td_validate tool and the command line's --json both use it, so the two say the
same about one finding (tests/engine/test_validate_answer_says_where.py).
"""
import sys
from pathlib import Path

# Self-anchor: make `core.*` /
# `validation.*` resolvable even when this file is loaded by path.
_ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_ENGINE_ROOT))


def build_converter():
    """Construct (OperatorRegistry, FormatConverter) sharing one registry.

    The pair the convert CLI needs (no validation pipeline). Same KB contract as build_validation_stack: raises
    FileNotFoundError when the KB (operators.json) is absent.
    """
    from core.format_converter import FormatConverter
    from core.operator_registry import OperatorRegistry

    registry = OperatorRegistry()
    return registry, FormatConverter(registry)


def build_validation_stack():
    """Construct the validation trio.

    Returns:
        (OperatorRegistry, FormatConverter, ValidationPipeline) sharing one
        registry (the KB read is paid once).

    Raises:
        FileNotFoundError: when the KB (operators.json) is absent -- callers
        keep their existing handling.
    """
    from validation.pipeline import ValidationPipeline

    registry, converter = build_converter()
    return registry, converter, ValidationPipeline(registry)


# The stages whose findings give their code, the operator's path and a suggestion in an
# answer (ticket 106). Every other stage keeps the fields ticket 144 pinned: its
# suggestions were written when no answer showed them, and no test has followed one.
_SAYS_MORE = ("menu_values",)


def validate_finding(found) -> dict:
    """One error or warning of a validation answer: the validator's stage, message and
    severity, and where it is (``location``) when the validator says where.

    Ticket 144: the td_validate tool gave the three fields alone, so an operator of a
    type that does not exist was named by no name and no path. ``location`` is the
    validator's own (``ValidationError.location``) and the place td_build_project writes
    in brackets after the same sentence: ``/project1/c/n1.type`` for a node inside a
    component, ``operators[1].type`` at the top level, ``connections[0].to`` for a wire.
    A finding the validator gives no location has no such field.

    Ticket 106: a finding of stage 2.6 (a menu value) also carries its ``code``
    (``INVALID_MENU_VALUE``), the operator's ``path`` and a ``suggestion`` (the piece of a
    design that says the word the build writes), each only when it has one. The findings of
    the other stages are as they were, field for field (``_SAYS_MORE``).

    Ticket 150: it is here, and not in the server, so that the command line
    (cli/td_validate.py) shapes a finding with the function the tool uses."""
    said = {"stage": found.stage, "message": found.message, "severity": found.severity}
    if found.location:
        said["location"] = found.location
    if found.stage in _SAYS_MORE:
        for field in ("code", "path", "suggestion"):
            if getattr(found, field, None):
                said[field] = getattr(found, field)
    return said


def refused_answer(problems) -> dict:
    """The answer for a design that is refused before its checks: one error per sentence of
    ``problems`` (``core.format_converter.DesignError``). The sentences name the node and
    the form to use; the validator never saw the design, so no error has a ``location``.

    The td_validate tool and ``td_validate.py --json`` both answer with it (ticket 181: the
    command line printed no JSON for such a design)."""
    return {
        "valid": False,
        "total_errors": len(problems),
        "total_warnings": 0,
        "errors": [{"stage": "schema", "message": m, "severity": "error"} for m in problems],
        "warnings": [],
    }
