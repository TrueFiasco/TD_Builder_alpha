"""Compare two corpus snapshots: which designs differ, in which part, and how.

    py -3.11 scripts/design_corpus/compare.py <before.json> <after.json> [<corpus.jsonl>]
                                              [--show N] [--only <text in the source>]

Prints how many designs are identical in every part, then each design that differs with
the part (validate / toe / tox / types) and every value that changed. With the corpus file
each design is named by where it came from and shown. Exit code 1 when anything differs.

The verdict lines at the end count the designs td_validate answers differently:
``valid`` (every stage passed), ``invalid`` (a stage found an error) or ``refused`` (the
design could not be read); the designs a build now refuses or now builds; and the designs
whose operator types td_build_project now refuses or now accepts before it builds.
"""
import argparse
import json
import sys
from pathlib import Path


def diff(a, b, path=""):
    """One line per value that differs between two JSON values."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}/{k}: added {json.dumps(b[k])[:300]}")
            elif k not in b:
                out.append(f"{path}/{k}: removed {json.dumps(a[k])[:300]}")
            else:
                out.extend(diff(a[k], b[k], f"{path}/{k}"))
    elif a != b:
        out.append(f"{path}: {json.dumps(a)[:400]}  ->  {json.dumps(b)[:400]}")
    return out


def validate_verdict(part) -> str:
    if not isinstance(part, dict):
        return "missing"
    if "exception" in part or "crash" in part:
        return "raised"
    if "design_error" in part:
        return "refused"
    return "valid" if part.get("valid") else "invalid"


def build_verdict(part) -> str:
    if not isinstance(part, dict):
        return "missing"
    return "refused" if ("exception" in part or "crash" in part) else "built"


def types_verdict(part) -> str:
    if not isinstance(part, dict) or "missing" in part:
        return "missing"
    if "exception" in part or "crash" in part:
        return "raised"
    return "refused" if part.get("refused") else "accepted"


PARTS = {"validate": validate_verdict, "toe": build_verdict, "tox": build_verdict,
         "types": types_verdict}


def compare(before: dict, after: dict) -> dict:
    """{design id: {part: [difference lines]}} for the designs that differ."""
    out = {}
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key), after.get(key)
        if a == b:
            continue
        if a is None or b is None:
            out[key] = {"": ["only in the " + ("after" if a is None else "before") + " snapshot"]}
            continue
        out[key] = {part: diff(a.get(part), b.get(part))
                    for part in sorted(set(a) | set(b)) if a.get(part) != b.get(part)}
    return out


def verdict_changes(before: dict, after: dict) -> dict:
    """{(part, verdict before, verdict after): [design ids]} where the verdict moved."""
    moves = {}
    for key in sorted(set(before) & set(after)):
        for part, fn in PARTS.items():
            if part not in before[key] and part not in after[key]:
                continue
            was, now = fn(before[key].get(part)), fn(after[key].get(part))
            if was != now:
                moves.setdefault((part, was, now), []).append(key)
    return moves


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("before", type=Path)
    ap.add_argument("after", type=Path)
    ap.add_argument("corpus", type=Path, nargs="?")
    ap.add_argument("--show", type=int, default=40, help="designs to print in full")
    ap.add_argument("--only", help="print only designs whose source holds this text")
    a = ap.parse_args(argv)
    before = json.loads(a.before.read_text(encoding="utf-8"))
    after = json.loads(a.after.read_text(encoding="utf-8"))
    rows = {}
    if a.corpus:
        for line in a.corpus.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[r["id"]] = r
    differing = compare(before, after)
    keys = sorted(set(before) | set(after))
    parts = {p: sum(1 for d in differing.values() if p in d) for p in PARTS}
    print(f"designs: {len(keys)}  identical: {len(keys) - len(differing)}  "
          f"differ: {len(differing)}  ("
          + ", ".join(f"{p} {n}" for p, n in parts.items()) + ")")
    shown = 0
    for key, by_part in differing.items():
        source = rows.get(key, {}).get("source", "")
        if a.only and a.only not in source:
            continue
        if shown >= a.show:
            print(f"... {len(differing) - shown} more (raise --show)")
            break
        shown += 1
        print(f"\n== {key}  {source}")
        if key in rows:
            print(f"   design: {json.dumps(rows[key]['design'], sort_keys=True)[:600]}")
        for part, lines in by_part.items():
            for line in lines[:12]:
                print(f"    {part}{line}")
            if len(lines) > 12:
                print(f"    {part}: ... {len(lines) - 12} more differences")
    moves = verdict_changes(before, after)
    if moves:
        print("\nverdicts that moved:")
        for (part, was, now), ids in sorted(moves.items()):
            print(f"  {part}: {was} -> {now}: {len(ids)} design(s)")
    else:
        print("\nno verdict moved: td_validate, the type check and both builds accept and "
              "refuse the same designs")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
