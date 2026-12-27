#!/usr/bin/env python3
"""
td-fixture-pipeline: End-to-end fixture pipeline for real TouchDesigner files.

  toe -> toeexpand (toc/dir) -> lossless JSON -> builder JSON -> build toc/dir -> toecollapse -> toe

Notes:
- The project is unpacked into a new folder on every run, so what is read is the project given.
  Run again into one --out, the pipeline replaces what it wrote there itself; any other file or
  folder of such a name is kept under Backup/ and named (ticket 274).
- This pipeline does not guarantee parameter correctness when opening the rebuilt `.toe` in TouchDesigner.
  It guarantees we can mechanically translate between the file/container formats and our JSON layers.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

# Add unified_system to path
UNIFIED_SYSTEM_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(UNIFIED_SYSTEM_ROOT))

from cli import files
from core.format_converter import FormatConverter
from core.lossless_json import to_lossless_json_dict
from core.unpacking import half_expanded, unpack
from parsers.lossless_parser import parse_toe_lossless
from builders.toe_builder import TOEBuilder
from meta_agentic.execution import working_folder
from meta_agentic.execution.output_guard import OutputGuard, OutputKeepError


class Stopped(RuntimeError):
    """The pipeline cannot go on. The text says why."""


def _find_td_tool(exe_name: str) -> Optional[Path]:
    from paths import resolve_td_tool       # the one resolver, in the repository root
    return resolve_td_tool(exe_name)


def _unpack(toeexpand, project: Path, copy: Path) -> Path:
    """Unpack `project` into a new folder and put that in place as `<copy>.dir`, with its
    `.toc`. toeexpand writes into no folder that is there: it says so and ends as after a good
    run, so the pipeline read what an earlier run had unpacked."""
    work = working_folder.fresh(copy.parent, copy.name)
    try:
        folder, done = unpack(project, toeexpand, work, timeout_s=None)
        # Asked first: where it stops at the first file there is no folder either.
        missing = half_expanded(folder or work / f"p{project.suffix.lower()}.dir", done.stderr,
                                toeexpand, project.name)
        if missing:
            raise Stopped(f"{missing} Or give --out a folder with a shorter path.")
        if done.returncode not in (0, 1) or folder is None:
            said = (done.stderr or b"").decode("utf-8", errors="replace").strip()
            raise Stopped(f"toeexpand could not unpack '{project.name}' (return code "
                          f"{done.returncode}): {said or 'it gave no reason'}")
        return OutputGuard(copy.parent, copy.name, files.warn).put_project(
            folder, folder.with_suffix(".toc").read_bytes())
    finally:
        working_folder.discard(work)


def _verify_lossless_roundtrip(network, toe_dir: Path, out_dir: Path):
    """Write the parsed project back and compare the bytes of every file with those of
    `toe_dir`, the folder it was read from."""
    toc_order = network.lossless_data.toc_order
    toc_raw_lines = network.lossless_data.toc_raw_lines
    toc_disk_paths = network.lossless_data.toc_disk_paths

    mode = network.metadata.mode or "toe"
    built_toc = TOEBuilder(network, verbose=False).build(
        out_dir / f"lossless_roundtrip.{mode}", mode=mode)
    built_dir = built_toc.with_suffix(".dir")

    out_toc_lines = [ln.strip() for ln in built_toc.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if out_toc_lines != toc_raw_lines:
        raise AssertionError("LOSSLESS .toc mismatch (raw lines differ)")

    for fp in toc_order:
        on_disk = toc_disk_paths.get(fp, fp)
        out_file = built_dir / on_disk
        if not out_file.exists():
            raise FileNotFoundError(f"Missing rebuilt file: {fp}")
        if out_file.read_bytes() != (Path(toe_dir) / on_disk).read_bytes():
            raise AssertionError(f"The file written back differs from the one read: {fp}")


def main() -> int:
    files.any_letter()
    parser = argparse.ArgumentParser(description="Run a full fixture pipeline for a TouchDesigner .toe/.tox file.")
    parser.add_argument("project", type=Path, help="Input .toe or .tox file")
    parser.add_argument("--out", type=Path, required=True,
                        help="Output directory for artifacts. A file there that the pipeline "
                             "did not write is kept under Backup/ in it")
    parser.add_argument("--no-verify-lossless", action="store_true", help="Skip lossless round-trip verification")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON outputs")
    args = parser.parse_args()

    if not args.project.is_file():
        print(f"Error: input file not found: {args.project}", file=sys.stderr)
        return 2
    if args.project.suffix.lower() not in (".toe", ".tox"):
        print(f"Error: input must be .toe or .tox (got: {args.project.suffix})", file=sys.stderr)
        return 2

    toeexpand = _find_td_tool("toeexpand.exe")
    toecollapse = _find_td_tool("toecollapse.exe")
    if not toeexpand or not toecollapse:
        print("Error: TouchDesigner CLI tools not found (toeexpand.exe / toecollapse.exe)", file=sys.stderr)
        return 2

    # Whole paths: toeexpand and toecollapse run in a folder of their own.
    project, out_dir = args.project.absolute(), args.out.resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _run_all(project, out_dir, toeexpand, toecollapse, args)
    except (Stopped, OutputKeepError, working_folder.WorkingFolderLocked,
            files.packing.PackedFileIncomplete, subprocess.SubprocessError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 0


def _run_all(project: Path, out_dir: Path, toeexpand, toecollapse, args):
    base, mode = project.stem, project.suffix.lower().lstrip(".")

    # toe -> toc/dir
    print(f"[1/5] toeexpand: {project}, saved {files.saved(project)}")
    copy = out_dir / f"{base}.{mode}"
    toe_dir = _unpack(toeexpand, project, copy)
    if not (copy.exists() and os.path.samefile(copy, project)):     # --out beside the project
        files.put(copy, project.read_bytes())

    # toc/dir -> lossless JSON
    print(f"[2/5] parse (lossless): {toe_dir}")
    network = parse_toe_lossless(toe_dir, registry=None, verbose=False)
    print(f"      read: {len(network.operators)} operators{files.stamped(network.metadata)}")

    indent = 2 if args.pretty else None

    lossless_json_path = out_dir / f"{base}.lossless.json"
    files.put(lossless_json_path,
              json.dumps(to_lossless_json_dict(network), indent=indent).encode("utf-8"))
    print(f"      wrote: {lossless_json_path}")

    # Optional: verify lossless round-trip
    if not args.no_verify_lossless:
        print("[3/5] verify lossless round-trip")
        _verify_lossless_roundtrip(network, toe_dir, out_dir)
        print("      ok")
    else:
        print("[3/5] verify lossless round-trip (skipped)")

    # lossless -> builder JSON
    print("[4/5] convert -> builder JSON")
    builder_json_path = out_dir / f"{base}.builder.json"
    files.put(builder_json_path,
              json.dumps(FormatConverter().to_builder(network), indent=indent).encode("utf-8"))
    print(f"      wrote: {builder_json_path}")

    # The parsed project -> toc/dir -> toe. Not the builder JSON: it has no lossless_data, so
    # TOEBuilder refuses it (and it lacks the .network/.gnode/.panel files).
    print("[5/5] build + toecollapse")
    rebuilt_toc = TOEBuilder(network, verbose=False).build(out_dir / f"{base}.rebuilt.{mode}", mode=mode)
    log = []
    rebuilt = files.pack(toecollapse, rebuilt_toc, log.append)
    if rebuilt is None:
        raise Stopped(" ".join([*log, files.from_before(rebuilt_toc.with_suffix(""))]).strip())
    print(f"      wrote: {rebuilt}")


if __name__ == "__main__":
    raise SystemExit(main())
