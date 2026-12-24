"""Convert every design of a corpus to the canonical form and back, build both, compare the files.

    py -3.11 scripts/design_corpus/there_and_back.py <corpus.jsonl> [--repo <checkout>]
                                                     [--work <folder>] [--out <found.json>]

td_convert converts a design whole or refuses it (ticket 186), so a design that converts has
to build the same files when it comes back (ticket 239). The files are compared, not the
parsed form: a reading that is wrong in the same way on both sides shows only there. Both
builds are the snapshot's (``snapshot.py``), a ``.toe`` and a ``.tox``; no TouchDesigner
program runs.

Prints the counts and one line for each design that does not come back the same: a file that
differs, a design that builds and comes back as one that does not, or the other way round.
Two refusals count as the same, since the sentence names a wire as it is written. ``--out``
writes the designs found, each with what came back. The exit code is 1 when there is one.
"""
import argparse
import copy
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import snapshot  # noqa: E402

BUILDS = ("toe", "tox")


def there_and_back(repo: Path, rows, work: Path):
    """(how many designs convert, {design id: {"source", "design", "back", "differs"}}) for
    the corpus ``rows``. Call it from a process of its own, like ``snapshot.take``."""
    snapshot.take(repo, [], work)       # the import path and the pinned folders
    from core.format_converter import DesignError, FormatConverter
    converter, given, back = FormatConverter(), [], []
    for row in rows:
        try:
            canonical = converter.convert(copy.deepcopy(row["design"]), "builder", "canonical")
        except DesignError:
            continue
        # through JSON text both times, as the tool and the command line hand it over
        design = converter.convert(json.loads(json.dumps(canonical)), "canonical", "builder")
        given.append(row)
        back.append(dict(row, design=json.loads(json.dumps(design))))
    was, now = (snapshot.take(repo, some, work, BUILDS) for some in (given, back))
    found = {}
    for row, again in zip(given, back):
        differs = {}
        for part in BUILDS:
            a, b = was[row["id"]][part], now[row["id"]][part]
            stops = [got.get("exception") or got.get("crash") for got in (a, b)]
            if bool(stops[0]) != bool(stops[1]):
                differs[part] = f"was: {stops[0] or 'built'}; now: {stops[1] or 'built'}"
            elif not stops[0] and a["files"] != b["files"]:
                differs[part] = "files: " + ", ".join(
                    name for name in sorted(set(a["files"]) | set(b["files"]))
                    if a["files"].get(name) != b["files"].get(name))
        if differs:
            found[row["id"]] = {"source": row["source"], "design": row["design"],
                                "back": again["design"], "differs": differs}
    return len(given), found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("corpus", type=Path)
    ap.add_argument("--repo", type=Path, default=snapshot.REPO)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    rows = [json.loads(line) for line in a.corpus.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    # Settled here, since a snapshot changes the working directory; and a folder of its own
    # inside ``--work``, since a snapshot empties the "out" folder it finds there.
    repo, out = a.repo.resolve(), a.out.resolve() if a.out else None
    if a.work:
        a.work.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="there_and_back_", dir=a.work and a.work.resolve()))
    converts, found = there_and_back(repo, rows, work)
    for entry in found.values():
        print(f"{entry['source']}: {next(iter(entry['differs'].values()))[:300]}")
    print(f"{len(rows)} designs, {converts} convert, {len(found)} do not come back the same")
    if out:
        out.write_text(json.dumps(found, indent=1, sort_keys=True), encoding="utf-8")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
