#!/usr/bin/env python3
"""Capture how many inputs each TouchDesigner operator type takes.

Reads every class in TouchDesigner's own ``families[...]`` registry (the creatable
operators, as scripts/capture_td_census.py does) and records the class attributes
``minInputs`` and ``maxInputs``. Nothing is created, changed or saved in the project.

Writes MCP/engine/core/op_inputs.json, which the engine reads to refuse a wire into an
input an operator does not have (MCP/engine/core/input_limits.py). One line per OPType,
sorted, ``[minimum, maximum]``; 9999 = no limit. For the COMP family the numbers are the
object / panel parent inputs only (In ops inside a component add more); the engine
leaves COMPs to the component check.

Talks to TouchDesigner's WebServer DAT the way capture_td_census.py does (TD_API_URL,
TD_API_TOKEN / TD_API_TOKEN_FILE). TouchDesigner must be running and not minimized.

Usage:
    python scripts/capture_op_inputs.py --dry-run
    python scripts/capture_op_inputs.py
    python scripts/capture_op_inputs.py --from-file capture.json   # re-shape a saved capture

Exit 0 = written (or --dry-run clean), 1 = a guard tripped, 2 = TD unreachable / bad reply.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO / "MCP" / "engine" / "core" / "op_inputs.json"
NO_LIMIT = 9999
NOTE = ("per OPType: [minInputs, maxInputs] from the class registry; 9999 = no limit; "
        "COMP counts are object/panel parents, In operators inside add more")

# Runs inside TouchDesigner. `families` holds CLASSES, not strings: every name comes
# from c.__name__ (see capture_td_census.py). Reads class attributes only.
REMOTE_SNIPPET = r'''
import json
ops = {}
bad = []
for fam in families.keys():
    for c in families[fam]:
        name = getattr(c, "__name__", None) or str(c)
        lo = getattr(c, "minInputs", None)
        hi = getattr(c, "maxInputs", None)
        if ("<" in name) or ("'" in name) or (" " in name) or lo is None or hi is None:
            bad.append([fam, name, repr(lo), repr(hi)])
            continue
        ops[name] = [int(lo), int(hi)]
print(json.dumps({"td_build": "{}.{}".format(app.version, app.build),
                  "operators": ops, "malformed": bad}))
'''


def _guard(raw: dict) -> list:
    problems = []
    if raw.get("malformed"):
        problems.append(f"names or counts not read: {raw['malformed'][:5]}")
    ops = raw.get("operators") or {}
    if not ops:
        problems.append("no operators captured")
    for name, pair in ops.items():
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(isinstance(n, int) and n >= 0 for n in pair)):
            problems.append(f"{name}: {pair!r} is not [minimum, maximum]")
        elif pair[0] > pair[1]:
            problems.append(f"{name}: minimum {pair[0]} is above maximum {pair[1]}")
    return problems


def render(raw: dict) -> str:
    """The shipped file: compact JSON, one operator per line, sorted by OPType."""
    ops = raw["operators"]
    rows = ",\n".join(f"{json.dumps(k)}: [{ops[k][0]}, {min(ops[k][1], NO_LIMIT)}]"
                      for k in sorted(ops))
    head = json.dumps({"td_build": raw["td_build"], "note": NOTE})[:-1]
    return f'{head}, "operators": {{\n{rows}\n}}}}\n'


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--from-file", type=Path,
                    help="re-shape a saved capture ({td_build, operators}) instead of asking TD")
    ap.add_argument("--dry-run", action="store_true", help="capture and check, write nothing")
    args = ap.parse_args()

    if args.from_file:
        raw = json.loads(args.from_file.read_text(encoding="utf-8"))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from capture_td_census import TD_API_URL, _exec_in_td
        try:
            raw = _exec_in_td(REMOTE_SNIPPET)
        except urllib.error.URLError as exc:
            print(f"capture_op_inputs: TD unreachable at {TD_API_URL} ({exc}). "
                  f"TouchDesigner must be running and not minimized.", file=sys.stderr)
            return 2
        except Exception as exc:  # noqa: BLE001 - any transport/parse failure
            print(f"capture_op_inputs: capture failed: {exc}", file=sys.stderr)
            return 2

    problems = _guard(raw)
    if problems:
        print("capture_op_inputs: REFUSING to write --", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    text = render(raw)
    print(f"  td_build {raw['td_build']}: {len(raw['operators'])} operator types")
    if args.dry_run:
        print(f"  dry-run: clean; would write {len(text)} bytes")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"  wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
