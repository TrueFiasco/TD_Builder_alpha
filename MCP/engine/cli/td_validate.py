#!/usr/bin/env python3
"""
td_validate: Validate TouchDesigner network JSON

Command-line tool for validating TD network JSON files using the
7-stage validation pipeline.

Usage (run directly — no console command is installed):
    python "Tools/offline Builder tools/td_validate.py" network.json
    python "Tools/offline Builder tools/td_validate.py" network.json --verbose
    python "Tools/offline Builder tools/td_validate.py" network.json --format builder
"""

import sys
import argparse
import json
from pathlib import Path

# Add unified_system to path
UNIFIED_SYSTEM_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(UNIFIED_SYSTEM_ROOT))

from api.validate import (  # noqa: F401  (validate_finding: the tests look for it here)
    build_validation_stack, refused_answer, report_answer, validate_finding)
from cli import files
from core import design as design_reader


def _place(found) -> str:
    """Where a finding is, behind its message, as td_build_project writes it."""
    return f" ({found.location})" if found.location else ""


def main():
    """Main CLI entry point."""
    files.any_letter()
    parser = argparse.ArgumentParser(
        description="Validate TouchDesigner network JSON",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  td_validate.py network.json
  td_validate.py network.json --verbose
  td_validate.py network.json --format builder
  td_validate.py network.json -v --no-color

Exit codes:
  0 - Network is valid
  1 - Network has errors
  2 - Command error (file not found, invalid JSON, no knowledge base, etc.)

A design that is refused before its checks (an operator without a type, a value no
build reads) has errors like any other with --json: the answer on the output, code 1.
Without --json it is one sentence on the error channel, code 2.
        """
    )

    parser.add_argument(
        "input",
        type=Path,
        help="Input JSON file to validate"
    )

    parser.add_argument(
        "--format", "-f",
        choices=["builder", "canonical"],
        default="builder",
        help="Input format layer (default: builder; 'extended' is internal-only, not implemented as a JSON layer)"
    )

    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show detailed validation stages"
    )

    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable colored output"
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Output validation report as JSON"
    )

    args = parser.parse_args()

    try:
        network_json = files.read_json(args.input)
    except files.Unreadable as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    # Initialize components
    try:
        registry, converter, validator = build_validation_stack()
    except Exception as e:
        print(f"Error: Failed to initialize validator: {e}", file=sys.stderr)
        return 2

    # Convert to TDNetwork
    try:
        if args.format == "builder":
            network = converter.from_builder(network_json)
        else:  # canonical
            network = converter.from_canonical(network_json)
    except Exception as e:
        # A design that is refused before its checks is a verdict, and --json gives the
        # td_validate tool's answer for it (ticket 181). Anything else is no verdict.
        problems = getattr(e, "problems", None)
        if args.json and problems:
            print(json.dumps(refused_answer(problems), indent=2))
            return 1
        print(f"Error: Failed to convert network: {e}", file=sys.stderr)
        return 2

    # Validate
    try:
        meta = network_json.get("meta") if isinstance(network_json, dict) else None
        project_name = (meta.get("project_name") if isinstance(meta, dict) else None) or "network"
        report = validator.validate(network, project_name)
    except Exception as e:
        print(f"Error: Validation failed: {e}", file=sys.stderr)
        return 2

    # Output results
    if args.json:
        # The td_validate tool's answer (tickets 150 and 274), with every finding listed: no
        # answer budget cuts a terminal or a file.
        print(json.dumps(report_answer(report, args.verbose), indent=2))
    else:
        # Human-readable output
        use_color = not args.no_color and sys.stdout.isatty()

        # Color codes
        if use_color:
            GREEN = '\033[92m'
            RED = '\033[91m'
            YELLOW = '\033[93m'
            BLUE = '\033[94m'
            BOLD = '\033[1m'
            RESET = '\033[0m'
        else:
            GREEN = RED = YELLOW = BLUE = BOLD = RESET = ''

        # Header
        print(f"\n{BOLD}TouchDesigner Network Validation{RESET}")
        print("=" * 70)
        print(f"File: {args.input}")
        print(f"Format: {args.format}")
        print()

        # Overall result
        if report.valid:
            print(f"{GREEN}{BOLD}[VALID]{RESET}")
        else:
            print(f"{RED}{BOLD}[INVALID]{RESET}")

        print()
        print(f"Errors: {report.total_errors}")
        print(f"Warnings: {report.total_warnings}")
        # At any depth, as a build counts them. The converted network holds the top level.
        operators, connections = (
            design_reader.counted(network_json) if args.format == "builder" else
            (len(network.operators), len(network.connections)))
        print(f"Operators: {operators}")
        print(f"Connections: {connections}")

        # Verbose: Stage details
        if args.verbose:
            print()
            print(f"{BOLD}Validation Stages:{RESET}")
            print("-" * 70)

            for stage in report.stages:
                stage_name = stage.stage.capitalize()
                if stage.status == "PASS":
                    print(f"  {GREEN}[OK]{RESET} {stage_name}")
                else:
                    print(f"  {RED}[FAIL]{RESET} {stage_name}")

        # Errors
        if report.total_errors > 0:
            print()
            print(f"{RED}{BOLD}Errors:{RESET}")
            print("-" * 70)
            for error in report.get_errors():
                print(f"  {RED}-{RESET} [{error.stage}] {error.message}{_place(error)}")

        # Warnings
        if report.total_warnings > 0:
            print()
            print(f"{YELLOW}{BOLD}Warnings:{RESET}")
            print("-" * 70)
            for warning in report.get_warnings():
                print(f"  {YELLOW}-{RESET} [{warning.stage}] {warning.message}{_place(warning)}")

        print()

    # Exit code
    return 0 if report.valid else 1


if __name__ == "__main__":
    sys.exit(main())
