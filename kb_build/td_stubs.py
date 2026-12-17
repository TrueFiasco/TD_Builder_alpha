"""
Edit 5 -- Python facts from TouchDesigner's own type files.

TouchDesigner installs a Python type file per class: ``Par``, ``Page`` under
``<td_install_root>/bin/Lib/tdi/tdClasses/`` and ``COMP`` under
``.../tdi/ops/comps/``. Each member carries Derivative's own description and,
often, a short example. They are parsed with ``ast`` -- never imported, never
run -- and only for the three approved topics:

  * mode    -- switching a parameter's mode (``ParMode`` and its values,
               ``Par.mode``, ``defaultMode``, ``expr``, ``val``, ``eval`` ...)
  * bind    -- binding (``Par.bindExpr``, ``bindMaster``, ``bindReferences`` ...)
  * custom  -- adding custom parameters (``COMP.appendCustomPage`` and the
               ``Page.append*`` functions, the menu/range members of ``Par``)

The description text is Derivative's and is read here at build time, never
committed. Which members belong to a topic (names only) is what this file
fixes. A missing file or member stops the build with a sentence naming it.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

STUB_REL = Path("bin") / "Lib" / "tdi"
STUB_FILES = {
    "Par": Path("tdClasses") / "Par.py",
    "Page": Path("tdClasses") / "Page.py",
    "COMP": Path("ops") / "comps" / "COMP.py",
}

# topic -> class -> member names. "append*" = every Page member starting with append.
TOPICS: dict[str, dict[str, list[str]]] = {
    "mode": {"Par": ["mode", "defaultMode", "prevMode", "expr", "defaultExpr",
                     "val", "eval", "evalExpression"]},
    "bind": {"Par": ["bindExpr", "bindMaster", "bindRange", "bindReferences",
                     "defaultBindExpr"]},
    "custom": {"COMP": ["appendCustomPage", "destroyCustomPars", "sortCustomPages"],
               "Page": ["append*", "destroy", "sort"],
               "Par": ["menuNames", "menuLabels", "menuSource", "isCustom", "default",
                       "min", "max", "clampMin", "clampMax", "normMin", "normMax",
                       "startSection", "help", "destroy"]},
}

# A compact chunk stays inside what the embedding model reads (~256 tokens).
MAX_CHARS = 900


def stub_root(td_root: Path) -> Path:
    return Path(td_root) / STUB_REL


def input_paths(td_root: Path) -> list[Path]:
    return [stub_root(td_root) / rel for rel in STUB_FILES.values()]


def read_members(path: Path, cls: str) -> dict[str, dict]:
    """{member: {"kind": "attr"|"method", "sig": str, "doc": str}} of class
    ``cls`` in a type file. A member without a real description is left out."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
    if node is None:
        raise RuntimeError(f"class {cls} not found in {path}")
    out: dict[str, dict] = {}
    body = node.body
    for i, n in enumerate(body):
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            nxt = body[i + 1] if i + 1 < len(body) else None
            doc = (nxt.value.value if isinstance(nxt, ast.Expr)
                   and isinstance(nxt.value, ast.Constant)
                   and isinstance(nxt.value.value, str) else "")
            out[n.target.id] = {"kind": "attr", "sig": f" : {ast.unparse(n.annotation)}",
                                "doc": doc}
        elif isinstance(n, ast.FunctionDef) and not n.name.startswith("_"):
            args = [a for a in ast.unparse(n.args).split(", ") if a and a != "self"]
            ret = f" -> {ast.unparse(n.returns)}" if n.returns is not None else ""
            out[n.name] = {"kind": "method", "sig": f"({', '.join(args)}){ret}",
                           "doc": ast.get_docstring(n) or ""}
    return {k: v for k, v in out.items()
            if v["doc"].strip() and v["doc"].strip().lower() != "no wiki entry"}


def _split_doc(doc: str) -> tuple[str, list[str], list[str]]:
    """(prose, argument lines, example code blocks) of a docstring."""
    examples = [b.strip() for b in re.findall(r"```(.*?)```", doc, re.S) if b.strip()]
    rest = re.sub(r"```.*?```", " ", doc, flags=re.S)
    args: list[str] = []
    m = re.search(r"###\s*Arguments:?(.*)", rest, re.S)
    if m:
        for ln in m.group(1).splitlines():
            ln = ln.strip()
            if ln.startswith("*"):
                args.append(ln.lstrip("* ").strip())
        rest = rest[:m.start()]
    rest = re.sub(r"###\s*Example:?", " ", rest)
    return " ".join(rest.split()), args, examples


def _first_sentence(s: str) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", s)
    return (m.group(1) if m else s).strip()


def compact_text(key: str, member: str, info: dict, boilerplate: set[str]) -> str:
    """One compact chunk: signature, Derivative's description, the arguments
    that are not repeated boilerplate (first sentence each), one example."""
    prose, args, examples = _split_doc(info["doc"])
    text = f"{key}.{member}{info['sig']} — {prose}"
    kept = [_first_sentence(a).rstrip(".") for a in args
            if _first_sentence(a) not in boilerplate]
    if kept:
        text += " Arguments: " + "; ".join(kept) + "."
    if examples:
        ex = "\n".join(ln.strip() for ln in examples[0].splitlines() if ln.strip())
        text += f"  Example: {ex}"
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS - 3].rstrip() + "..."
    return text


def parmode_values(par_members: dict[str, dict]) -> list[str]:
    """ParMode's values as Par.mode's own description lists them (its prose,
    in that order; the example is not a list)."""
    prose = _split_doc(par_members.get("mode", {}).get("doc", ""))[0]
    return list(dict.fromkeys(re.findall(r"ParMode\.([A-Z]+)", prose)))


def load(td_root: Path) -> dict[str, dict[str, dict]]:
    """{class: members} for the three type files; stops on a missing file."""
    out = {}
    for cls, rel in STUB_FILES.items():
        p = stub_root(td_root) / rel
        if not p.is_file():
            raise RuntimeError(f"TouchDesigner type file missing: {p}; the Python facts "
                               f"of edit 5 are read from it")
        out[cls] = read_members(p, cls)
    return out


def select(members: dict[str, dict[str, dict]]) -> list[tuple[str, str, str]]:
    """[(topic, class, member)] in TOPICS order; stops when a named member is
    not in the type files (a renamed API must not pass silently)."""
    picked: list[tuple[str, str, str]] = []
    seen = set()
    for topic, by_cls in TOPICS.items():
        for cls, names in by_cls.items():
            have = members.get(cls, {})
            for nm in names:
                if nm.endswith("*"):
                    hits = sorted(m for m in have if m.startswith(nm[:-1]))
                    if not hits:
                        raise RuntimeError(f"no {cls}.{nm} member in TouchDesigner's type files")
                else:
                    if nm not in have:
                        raise RuntimeError(f"{cls}.{nm} is not in TouchDesigner's type files "
                                           f"(renamed or removed?)")
                    hits = [nm]
                for h in hits:
                    if (cls, h) not in seen:
                        seen.add((cls, h))
                        picked.append((topic, cls, h))
    return picked


def boilerplate_args(members: dict[str, dict[str, dict]],
                     picked: list[tuple[str, str, str]], min_repeats: int = 3) -> set[str]:
    """Argument sentences repeated word for word across the picked members
    (``label``, ``order``, ``replace`` on every append*): left out of chunks."""
    from collections import Counter
    c = Counter()
    for _, cls, m in picked:
        for a in _split_doc(members[cls][m]["doc"])[1]:
            c[_first_sentence(a)] += 1
    return {s for s, n in c.items() if n >= min_repeats}
