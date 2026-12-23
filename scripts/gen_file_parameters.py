#!/usr/bin/env python3
"""Write the list of parameters that name a file or a folder (ticket 128).

TouchDesigner gives every parameter a style; a parameter of style File or Folder names a
file or a folder on disk (Movie File In TOP ``file``, Folder DAT ``rootfolder``). The KB
keeps no style (``kb_build/gen_corrections.py`` turns File, FileSave and Folder into the
type "string" like any text), so the builder reads this list instead:
MCP/engine/core/file_parameters.json, one line per build token, each code with
``file`` or ``folder``. Nothing else is in it: no value, no menu entry.

Style FileSave is left out: it is a file the operator writes (Movie File Out TOP
``file``), which nothing has to carry beside the built file. TouchDesigner itself gives
some writers style File (File Out POP ``file``, Alembic Out POP ``file``); they are in
the list as measured.

The source is the measurement scripts/measure_td_parameters.py made on TouchDesigner
2025.33550 (18 December 2026): the parameters of the operators the KB knows (a file
that names its build), and of the operators that build added (a file of its own,
keyed by OPType). The build token of an operator the KB knows is its
``build_token`` in KB/operators.json (or, for a record without one, the family and the
name without its spaces, as the builder writes it); a new operator's token comes from
the list of tokens measured with it.

Usage:
    py -3.11 scripts/gen_file_parameters.py \\
        --measured measured-parameters-2025.33550.json \\
        --measured-new measured-new-operators-2025.33550.json \\
        --new-tokens new-operator-tokens-2025.33550.txt \\
        --kb KB/operators.json [--check]

--check writes nothing and exits 1 when the file in the engine differs from what the
measurement gives. Exit 0 = written or the same, 1 = differs, 2 = an input is unusable.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO / "MCP" / "engine" / "core" / "file_parameters.json"
STYLES = {"File": "file", "Folder": "folder"}
LEFT_OUT = "FileSave"
FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP")
NOTE = ("per build token: the parameters of style File or Folder, as file or folder; "
        "style FileSave (a file the operator writes) is left out")


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def kb_tokens(kb: dict) -> dict:
    """{operator name: the token the builder writes for it} from KB/operators.json."""
    out = {}
    for o in kb.get("operators", []) or []:
        if not isinstance(o, dict) or o.get("type") != "operator":
            continue
        name, fam, token = o.get("name"), str(o.get("family") or "").upper(), o.get("build_token")
        if not isinstance(name, str) or fam not in FAMILIES:
            continue
        if not (isinstance(token, str) and ":" in token):
            base = name[: -len(fam)] if name.endswith(fam) else name
            token = f"{fam}:{_alnum(base)}"
        out[name] = token
    return out


def new_tokens(text: str) -> dict:
    """{OPType: token} from lines ``x_alembicoutPOP -> POP:alembicout``; a helper line
    (``x_scriptPOP_callbacks -> DAT:text``) is not an operator and is skipped."""
    out = {}
    for line in text.splitlines():
        if "->" not in line:
            continue
        left, right = (s.strip() for s in line.split("->", 1))
        left = left[2:] if left.startswith("x_") else left
        if "_" in left or ":" not in right:
            continue
        out[left] = right
    return out


def _codes(pars: dict) -> dict:
    return {code: STYLES[p["style"]] for code, p in sorted(pars.items())
            if isinstance(p, dict) and p.get("style") in STYLES}


def generate(measured: dict, measured_new: dict, tokens_new: dict, kb: dict) -> dict:
    """{token: {code: "file" | "folder"}}. Raises ValueError for an operator with such a
    parameter whose token cannot be found, or two operators on one token."""
    tokens = kb_tokens(kb)
    out, missing = {}, []

    def put(token, codes, who):
        if token in out and out[token] != codes:
            raise ValueError(f"two operators on {token}: {who}")
        out[token] = codes

    for name, o in sorted((measured.get("operators") or {}).items()):
        codes = _codes(o.get("pars") or {})
        if codes:
            if name in tokens:
                put(tokens[name], codes, name)
            else:
                missing.append(name)
    # The new operators' file is {OPType: record}, with no build line of its own.
    for optype, o in sorted(measured_new.items()):
        if not isinstance(o, dict):
            continue
        codes = _codes(o.get("pars") or {})
        if codes:
            if optype in tokens_new:
                put(tokens_new[optype], codes, optype)
            else:
                missing.append(optype)
    if missing:
        raise ValueError(f"no build token for {', '.join(missing)}")
    return dict(sorted(out.items()))


def text_of(operators: dict, td_build: str) -> str:
    head = json.dumps({"td_build": td_build, "note": NOTE})[:-1]
    rows = ",\n".join(f"{json.dumps(t)}: {json.dumps(c)}" for t, c in operators.items())
    return f'{head}, "operators": {{\n{rows}\n}}}}\n'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--measured", required=True, type=Path)
    ap.add_argument("--measured-new", required=True, type=Path)
    ap.add_argument("--new-tokens", required=True, type=Path)
    ap.add_argument("--kb", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    try:
        measured = json.loads(a.measured.read_text(encoding="utf-8"))
        measured_new = json.loads(a.measured_new.read_text(encoding="utf-8"))
        tokens_new = new_tokens(a.new_tokens.read_text(encoding="utf-8"))
        kb = json.loads(a.kb.read_text(encoding="utf-8"))
        td_build = measured.get("td_build")
        if not isinstance(td_build, str) or not td_build:
            raise ValueError(f"{a.measured.name} names no build")
        operators = generate(measured, measured_new, tokens_new, kb)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"gen_file_parameters: {e}", file=sys.stderr)
        return 2
    text = text_of(operators, td_build)
    n = sum(map(len, operators.values()))
    if a.check:
        same = a.out.is_file() and a.out.read_text(encoding="utf-8") == text
        print(f"gen_file_parameters: {a.out.name} {'matches' if same else 'DIFFERS FROM'} "
              f"the measurement ({len(operators)} operators, {n} parameters)")
        return 0 if same else 1
    a.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"gen_file_parameters: wrote {a.out} ({len(operators)} operators, {n} parameters)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
