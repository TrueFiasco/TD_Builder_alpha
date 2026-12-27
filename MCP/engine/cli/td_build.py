#!/usr/bin/env python3
"""
td_build: Build TouchDesigner .toe/.tox files from a network design (JSON)

The command-line road to the build the td_build_project MCP tool runs, for when that tool
is not there. It reads the same design, refuses and repairs the same things, writes the same
files and prints the same answer; the build itself is server_core/design_build.py.

Usage (run directly -- no console command is installed):
    python "Tools/offline Builder tools/td_build.py" network.json --output project.toe
    python "Tools/offline Builder tools/td_build.py" network.json -o component.tox
    python "Tools/offline Builder tools/td_build.py" network.json -o project.toe --verbose
"""

import argparse
import asyncio
import contextlib
import io
import json
import sys
from pathlib import Path

# engine/ (api, builders, core), server_core/ (design_build, the two builders) and the
# repository root (paths): the launcher's bootstrap gives them; a direct start gets them here.
_ENGINE_ROOT = Path(__file__).resolve().parents[1]
for _root in (_ENGINE_ROOT, _ENGINE_ROOT.parent / "server_core", _ENGINE_ROOT.parents[1]):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import design_build
from api.validate import build_validation_stack
from builders.toe_builder import TOEBuilder
from cli import files
from core import project_name
from core.design import is_parsed_file
from core.lossless_json import from_lossless_json_dict

EXAMPLE = ('{"operators": [{"name": "noise1", "type": "noise", "family": "TOP", '
           '"parameters": {"period": 2}}, {"name": "null1", "type": "null", "family": "TOP"}], '
           '"connections": [{"from": "noise1", "to": "null1"}]}')


def _old_shape(design):
    """The refusal of a design that lists its operators under "nodes", or None.

    This program alone read that shape. The tool leaves the key unread, and so would build an
    empty project from it; beside "operators" one of the two lists would be lost."""
    if not isinstance(design, dict) or "nodes" not in design:
        return None
    return {
        "status": "ERROR",
        "message": ("\"nodes\" is not read any more. This command takes the design the "
                    "td_build_project tool and td_validate.py take: rename \"nodes\" to "
                    "\"operators\" and give each operator its \"name\" in place of \"path\" "
                    "(one inside a component goes into that component's own \"operators\"). "
                    f"For example: {EXAMPLE}"),
    }


def _build_design(design, output: Path, mode: str, verbose: bool) -> int:
    """Build a design as td_build_project does and print the tool's answer."""
    answer = _old_shape(design)
    log = sys.stderr if verbose else io.StringIO()
    folder = output.parent.resolve()
    if answer is None:
        try:
            _registry, converter, validator = build_validation_stack()
        except Exception as e:
            print(f"Error: Failed to initialize builder: {e}", file=sys.stderr)
            return 2
        # The builders print their progress. stdout holds the answer alone.
        # The file's whole name goes to the build, which takes the ending off as for the tool.
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            answer = design_build.type_refusal(design, converter, validator) or asyncio.run(
                design_build.run_build(None, design, None, output.name, str(folder), mode,
                                       is_file_name=True))
    print(json.dumps(answer, indent=2))
    if answer["status"] == "SUCCESS":
        return 0
    if not verbose:
        # The answer names a design's fault; the reason a written project was not packed is
        # in the log only.
        for line in log.getvalue().splitlines():
            if line.startswith("[ERROR]"):
                print(line, file=sys.stderr)
    base = project_name.without_ending(output.name)[0]
    older = files.from_before(folder / f"{base}.{mode}")
    # Not whether a .toc lies there (ticket 185): after a refused design it is an earlier
    # run's, or that of a project the build gave up because a wire was missing.
    if design_build.not_packed(answer):
        toc = folder / f"{base}.{mode}.toc"
        linked = answer.get("files_not_written")      # ticket 208: not without the packed file
        print(f"The project is written but not packed: {toc.with_suffix('.dir')}\n"
              + f"To pack it by hand: toecollapse \"{toc}\""
              + (f"\nThe files it links were not written ({', '.join(linked)}): their text is "
                 f"inside, and TouchDesigner writes such a file when its DAT is edited. Build it "
                 f"again when toecollapse works to have them all." if linked else ""),
              file=sys.stderr)
        if older and not linked:
            older += " Packing by hand replaces it."
    if older:
        print(older, file=sys.stderr)
    return 1


def _build_lossless(network_json, source: Path, output: Path, mode: str, verbose: bool) -> int:
    """Write a parsed file (td_fixture_pipeline.py's .lossless.json) back, byte for byte."""
    if not is_parsed_file(network_json):
        print("Error: --format lossless writes a parsed .toe or .tox back (\"format_layer\": "
              "\"lossless\"), and this file is none. To build a design, leave the option out.",
              file=sys.stderr)
        return 2
    refused = project_name.problem(output.name)
    if refused:
        print(f"Error: {refused}", file=sys.stderr)
        return 2
    try:
        network = from_lossless_json_dict(network_json)
        toc_file = TOEBuilder(network, verbose=verbose).build(output, mode=mode)
    except Exception as e:
        print(f"Error: Lossless build failed: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        return 2
    print(f"Read: {source}, saved {files.saved(source)}{files.stamped(network.metadata)}")
    print("Success! Created:")
    print(f"  {toc_file}")
    print(f"  {toc_file.with_suffix('.dir')}")
    print("They hold the files under \"lossless_data\". \"operators\" and \"connections\" are for "
          "reading: a change made there is not in them.")
    print()
    print("To pack it, run:")
    print(f"  toecollapse \"{toc_file}\"")
    older = files.from_before(toc_file.with_suffix(""))
    if older:
        print(f"{older} Packing replaces it.", file=sys.stderr)
    return 0


def main(argv=None):
    """Main CLI entry point. Returns the exit code."""
    files.any_letter()
    parser = argparse.ArgumentParser(
        description="Build a TouchDesigner .toe/.tox file from a network design (JSON), "
                    "with the build the td_build_project tool runs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
Examples:
  td_build.py network.json --output project.toe
  td_build.py network.json -o component.tox
  td_build.py network.json -o project.toe --verbose

Design (the one td_build_project and td_validate.py take):
  {EXAMPLE}

Output:
  The packed .toe or .tox, with its unpacked folder (.toe.dir) and table of contents
  (.toe.toc) beside it. Packing needs TouchDesigner's toecollapse program.
  stdout holds the answer of td_build_project as JSON: status, output_file, operators,
  connections, files_needed, live_bridge for a .toe, and warnings and adjusted when there
  are any.
  With --format lossless (the .lossless.json td_fixture_pipeline.py writes) the folder and
  the .toc are written, not packed.
  A file or folder there that no build of this name wrote is kept under Backup/ beside it.

Exit codes:
  0 - Built
  1 - Not built: the design is refused, or the project could not be packed (the answer says)
  2 - Command error (arguments, file not found, invalid JSON, knowledge base missing)
        """
    )

    parser.add_argument("input", type=Path, help="Design (JSON file) to build from")
    parser.add_argument("--output", "-o", type=Path, required=True,
                        help="Output .toe or .tox file path")
    parser.add_argument("--format", "-f", choices=["builder", "lossless"], default="builder",
                        help="builder: a network design (default). lossless: a parsed .toe/.tox "
                             "(td_fixture_pipeline.py writes one), written back byte for "
                             "byte")
    parser.add_argument("--mode", "-m", choices=["toe", "tox"],
                        help="Build mode: toe (project) or tox (component). If not specified, "
                             "inferred from output extension")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Show the builder's log (on stderr)")
    args = parser.parse_args(argv)

    # Infer mode from output extension if not specified
    mode = args.mode or ("tox" if args.output.suffix.lower() == ".tox" else "toe")

    try:
        network_json = files.read_json(args.input)
    except files.Unreadable as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    if args.format == "lossless":
        return _build_lossless(network_json, args.input, args.output, mode, args.verbose)
    return _build_design(network_json, args.output, mode, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
