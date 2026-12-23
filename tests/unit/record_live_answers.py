"""Write the recorded live answers: ``tests/fixtures/live_answers/tools.json`` and
``answers.json``.

    py -3.11 tests/unit/record_live_answers.py            # write both files
    py -3.11 tests/unit/record_live_answers.py --check    # only say what differs

Run it on purpose, never from a test. ``test_live_answers_recorded.py`` compares
every later run with these files, so a diff of ``answers.json`` in a pull request
is the list of live answers that pull request changed. Record again only for a
change that is meant, and say so in the pull request.

``--client PATH`` records another copy of the client (an older commit's file),
``--out DIR`` writes somewhere else: together they compare two clients.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import live_answers_harness as harness  # noqa: E402
import live_answer_cases  # noqa: E402


def record(live) -> tuple:
    answers = {}
    for case in live_answer_cases.cases():
        answers[case["id"]] = harness.run_case(live, case)
    return harness.describe_tools(live), answers


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing; list differences")
    parser.add_argument("--client", type=Path, default=harness.CLIENT_PY)
    parser.add_argument("--out", type=Path, default=harness.FIXTURES)
    args = parser.parse_args(argv)

    live = harness.load_client(args.client, name="td_live_client_being_recorded")
    tools, answers = record(live)
    texts = {"tools.json": harness.dump(tools), "answers.json": harness.dump(answers)}

    if args.check:
        differs = 0
        for name, text in texts.items():
            path = args.out / name
            old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            new = json.loads(text)
            if old == new:
                continue
            differs += 1
            if name == "answers.json" and isinstance(old, dict):
                changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
                print(f"{name}: {len(changed)} case(s) differ: {', '.join(changed[:40])}"
                      + (" ..." if len(changed) > 40 else ""))
            else:
                print(f"{name}: differs")
        print("same" if not differs else f"{differs} file(s) differ")
        return 1 if differs else 0

    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (args.out / name).write_text(text, encoding="utf-8", newline="\n")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        print(f"{name}: {len(text.encode('utf-8')):,} bytes, sha256 {digest}")
    print(f"{len(answers)} cases, {len(tools['tools'])} tools")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
