"""Run every design of a corpus through td_validate and both builders; write what came out.

    py -3.11 scripts/design_corpus/snapshot.py <corpus.jsonl> <out.json> [--repo <checkout>]
                                               [--only validate|toe|tox|types] [--work <folder>]

For each design the snapshot holds
  validate   the answer td_validate gives: valid or not, every error and warning with its
             stage, or the sentence it refuses the design with;
  types      what td_build_project answers for the design's operator types before it
             builds: the sentences it refuses with and the types it names, or neither;
  toe, tox   for a ``.toe`` build and a ``.tox`` build, the sha256 of every file written
             (the node files, the ``.toc``, linked shader files, the record of what was
             written), the warnings, the adjusted lines, the wire count, where each node
             was placed, what the answer says the built file needs beside it
             (``files_needed``, tickets 72 and 128; absent for a checkout before ticket
             72), the sentence a refused build stops with, and whether the build changed
             the design it was given.
No TouchDesigner program runs: the collapse step is left out, so the files compared are
the expanded folder the builder writes.

``--repo`` runs the code of another checkout (the commit a change starts from, as a
``git worktree`` or a ``git archive`` export with the KB files copied in), so a "before"
snapshot needs no branch switching here. The KB has to be in that checkout's ``KB/``: a
build that writes a parameter reads ``KB/operators.json``.

Paths below the work folder are written as ``<OUT>``, and the builder's own temporary
folders as ``<TMP>``, so two snapshots do not differ by where or when they were made.
"""
import argparse
import copy
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PARTS = ("validate", "toe", "tox", "types")
# A folder the builder makes to read an external .tox: its name is random.
_RANDOM_FOLDER = re.compile(r"(?:td_extmanifest|tdb)_[A-Za-z0-9_]+")   # before ticket 252, since


def _without_out(value, forms):
    """``value`` with every spelling of the output folder replaced by ``<OUT>`` and the
    random part of a temporary folder's name by ``<TMP>``."""
    if isinstance(value, str):
        for form in forms:
            value = value.replace(form, "<OUT>")
        return _RANDOM_FOLDER.sub("td_extmanifest_<TMP>", value)
    if isinstance(value, list):
        return [_without_out(v, forms) for v in value]
    if isinstance(value, dict):
        return {k: _without_out(v, forms) for k, v in value.items()}
    return value


def take(repo: Path, rows, work: Path, parts=PARTS, progress=None) -> dict:
    """{design id: {"validate": ..., "toe": ..., "tox": ...}} for the corpus ``rows``, run
    with the code of ``repo``. Changes the working directory and the import path of this
    process: call it from a process of its own."""
    repo, work = repo.resolve(), work.resolve()
    os.chdir(repo)
    sys.path.insert(0, str(repo))
    # No user registry and no user palette: the answer must not depend on this machine.
    pins = Path(tempfile.mkdtemp(prefix="td_corpus_pins_"))
    os.environ["TD_BUILDER_USER_DIR"] = str(pins / "user")
    os.environ["TD_USER_PALETTE_DIR"] = str(pins / "palette")
    logging.disable(logging.CRITICAL)
    import bootstrap
    bootstrap.setup()
    from api.validate import build_validation_stack
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    _registry, converter, pipeline = build_validation_stack()
    out = work / "out"
    native = str(out)
    forms = [native.replace("\\", "\\\\\\\\"), native.replace("\\", "\\\\"), native,
             out.as_posix()]

    def validate(design):
        try:
            network = converter.from_builder(design)
            meta = design.get("meta") if isinstance(design, dict) else None
            name = (meta.get("project_name") if isinstance(meta, dict) else None) or "network"
            report = pipeline.validate(network, name)
            return {
                "valid": report.valid,
                "total_errors": report.total_errors,
                "total_warnings": report.total_warnings,
                "errors": [{"stage": e.stage, "message": e.message, "severity": e.severity}
                           for e in report.get_errors()],
                "warnings": [{"stage": w.stage, "message": w.message, "severity": w.severity}
                             for w in report.get_warnings()],
                "stages": {s.stage: {"passed": s.status == "PASS", "errors": len(s.errors),
                                     "warnings": len(s.warnings)} for s in report.stages},
            }
        except Exception as e:  # noqa: BLE001 -- the refusal is the answer
            problems = getattr(e, "problems", None)
            if problems:
                return {"valid": False, "design_error": list(problems)}
            return {"exception": f"{type(e).__name__}: {e}"}

    def types(design):
        # The check td_build_project makes in front of the builder (ticket 84): the
        # validation pipeline's own judgement of the types. A checkout from before that
        # ticket has no such method to ask.
        if not hasattr(pipeline, "type_findings"):
            return {"missing": "this checkout has no pipeline.type_findings (before ticket 84)"}
        found = pipeline.type_findings(converter, design)
        return {"refused": [f["message"] for f in found],
                "unknown_types": sorted({f["type"] for f in found if f["type"]})}

    def tree(root: Path):
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(root.rglob("*")) if p.is_file()}

    def beside(b):
        """In place of toecollapse: no built file, but the files a linked build puts beside
        it once it is packed. A checkout from before ticket 208 wrote them on the way."""
        def step(_name):
            guard = b._guard() if hasattr(b, "_guard") else None
            if hasattr(guard, "commit"):
                guard.commit(b._linked_files)
        return step

    def build(design, name, tox):
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        res = {}
        try:
            if tox:
                b = ToxBuilder(str(out), verbose=False)
                b._collapse_tox = beside(b)
                b.build_tox(design, name)
            else:
                b = ToeBuilderBridge(out, verbose=False)
                b._collapse = beside(b)
                b.build_from_design(design, name)
            res["warnings"] = list(b.build_warnings)
            res["adjusted"] = b.adjusted()
            res["wires_written"] = b.wires_written
            res["placed"] = {s: [[n, list(t)] for n, t in tiles.items()]
                             for s, tiles in b._placed.items()}
            if hasattr(b, "files_needed"):
                res["files_needed"] = b.files_needed()
        except Exception as e:  # noqa: BLE001 -- the refusal is the answer
            res["exception"] = f"{type(e).__name__}: {e}"
        res["files"] = tree(out)
        return res

    runs = {"validate": validate,
            "types": lambda d, n: types(d),
            "toe": lambda d, n: build(d, n, False),
            "tox": lambda d, n: build(d, n, True)}
    snap = {}
    for i, row in enumerate(rows):
        design = row["design"]
        name = row.get("name") or "p"
        entry = {}
        for part in parts:
            given = copy.deepcopy(design)
            try:
                got = runs[part](given) if part == "validate" else runs[part](given, name)
            except BaseException as e:  # noqa: BLE001 -- a crash is recorded, not raised
                got = {"crash": f"{type(e).__name__}: {e}",
                       "trace": traceback.format_exc()[-800:]}
            got["design_changed"] = given != design
            entry[part] = _without_out(got, forms)
        snap[row["id"]] = entry
        if progress and (i + 1) % 200 == 0:
            progress(f"  {i + 1}/{len(rows)}")
    return snap


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("corpus", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--repo", type=Path, default=REPO)
    ap.add_argument("--only", choices=PARTS, action="append")
    ap.add_argument("--work", type=Path)
    a = ap.parse_args(argv)
    corpus, out_path = a.corpus.resolve(), a.out.resolve()
    rows = [json.loads(l) for l in corpus.read_text(encoding="utf-8").splitlines() if l.strip()]
    work = a.work or Path(tempfile.mkdtemp(prefix="td_corpus_work_"))
    snap = take(a.repo, rows, work, tuple(a.only or PARTS),
                progress=lambda line: print(line, flush=True))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(snap, sort_keys=True, indent=0), encoding="utf-8")
    print(f"{len(snap)} designs -> {out_path}")


if __name__ == "__main__":
    main()
