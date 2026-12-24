"""
Edit 8 -- OPSnippet examples read again from the installed TouchDesigner.

The corpus copies of the GLSL POP, Neighbor POP, Feedback POP and Text DAT
OPSnippets were captured without looking inside Base COMPs, so the graph kept
them empty (``operators: []``, ``is_useful: False``) and find_operator_examples
had nothing to show. This module reads those four again, at build time, from
``<td_install_root>/Samples/Learn/OPSnippets/Snippets/<FAMILY>/<optype>.tox``
(the census names the install): a copy in a temporary folder, ``toeexpand``,
the repo's lossless parser, then the corpus' own example shape with the
operators inside components included under component-relative names
(``RayQuery/glsl``), so wires and references stay readable.

Kept: parameter values, wires, docked DATs and their shader / script text,
long text shortened with a clear mark so one example stays inside the 24 KB
answer budget of find_operator_examples. Left out: the inside of Annotate
COMPs and of cloned or external-tox components (UI tools such as a POP
viewer), and ``pageindex`` (which parameter page was open).

Derivative's text (shaders, scripts, readMe) is never committed: it is read
from the installed TouchDesigner during the build. A missing install, tool or
snippet stops the build with a sentence that names it.

Both users take the same result: ingest_examples (``real_example`` chunks) and
rebuild_graph (``ExampleNetwork`` nodes).
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import common as C

# optype -> family folder under Snippets/
RECAPTURE = {"glslPOP": "POP", "neighborPOP": "POP", "feedbackPOP": "POP", "textDAT": "DAT"}

SNIPPETS_REL = Path("Samples") / "Learn" / "OPSnippets" / "Snippets"
TOEEXPAND_REL = Path("bin") / "toeexpand.exe"
EXPAND_TIMEOUT_S = 300

# Text kept per DAT before the budget pass; the budget pass shortens further.
TEXT_KEEP = 2000
# One example's JSON, so a full example by example_id fits one ~24 KB answer.
EXAMPLE_BUDGET = 22 * 1024
# Budget steps, in order, until the example fits: (text kept per DAT, parameters
# kept on operators that are not the example's own type; None = all). An
# example that does not fit even at the last step is kept whole: the server
# serves it in parts, and cutting further would lose more than it saves.
_STEPS = ((1000, None), (500, None), (500, 6), (300, 3), (300, 0))

_SKIP_TYPES = {"COMP:annotate"}        # documentation boxes: drop with their insides
_DROP_PARAMS = {"pageindex"}           # which parameter page was open: UI state only


def td_install_root(census_path: Optional[Path] = None) -> Path:
    """The installed TouchDesigner the census was captured from."""
    p = Path(census_path) if census_path is not None else C.GT_CENSUS
    try:
        root = json.loads(p.read_text(encoding="utf-8")).get("td_install_root")
    except (OSError, ValueError) as e:
        raise RuntimeError(f"cannot read the census {p} ({e}); the OPSnippet examples "
                           f"are read from the TouchDesigner it names") from e
    if not root:
        raise RuntimeError(f"the census {p} names no td_install_root; recapture it with "
                           f"scripts/capture_td_census.py so the build can read the "
                           f"OPSnippet examples from that TouchDesigner")
    return Path(root)


def snippet_tox(optype: str, root: Path) -> Path:
    return Path(root) / SNIPPETS_REL / RECAPTURE[optype] / f"{optype}.tox"


def input_paths(census_path: Optional[Path] = None) -> list[Path]:
    """The four .tox files (for sources.lock); [] when the census names no install."""
    try:
        root = td_install_root(census_path)
    except RuntimeError:
        return []
    return [snippet_tox(t, root) for t in sorted(RECAPTURE)]


# ---------------------------------------------------------------------------
# Pure parts (hand-made fixtures in tests)
# ---------------------------------------------------------------------------
def decode_td_text(data: bytes) -> Optional[str]:
    """A Text DAT's ``.text`` file: ``2\\n*`` + five big-endian ints + a
    big-endian length + UTF-8 text (the format toe_builder_bridge writes).
    None when the bytes are not that format."""
    if not data.startswith(b"2\n*") or len(data) < 27:
        return None
    n = int.from_bytes(data[23:27], "big")
    if 27 + n > len(data):
        return None
    return data[27:27 + n].decode("utf-8", "replace")


def _clean_value(v):
    """A .parm value string as the corpus records it: one pair of quotes
    stripped, numbers as numbers."""
    s = str(v)
    if len(s) >= 2 and s[0] == s[-1] == '"':
        s = s[1:-1]
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?(\d+\.\d*|\.\d+|\d+)(e-?\d+)?", s, re.I):
        return float(s)
    return s


def shorten(text: str, keep: int) -> str:
    if len(text) <= keep:
        return text
    return (text[:keep] + f"\n... [shortened: {len(text) - keep} more characters; "
            f"the whole text is in the installed OPSnippet]")


def _size(ex: dict) -> int:
    return len(json.dumps(ex, ensure_ascii=False))


def _fit_budget(ex: dict, texts: dict[str, str], primary: str) -> dict:
    """Shorten DAT text, then thin other operators' parameters, until the
    example's JSON fits EXAMPLE_BUDGET. The example's own operators keep every
    parameter; wires and the operator list are never cut."""
    if _size(ex) <= EXAMPLE_BUDGET:
        return ex
    for keep, n_params in _STEPS:
        trial = dict(ex, operators=[])
        for op in ex["operators"]:
            op = dict(op)
            if op["name"] in texts:
                op["text"] = shorten(texts[op["name"]], keep)
            if n_params is not None and op["type"] != primary:
                op["parameters"] = dict(list(op["parameters"].items())[:n_params])
            trial["operators"].append(op)
        if _size(trial) <= EXAMPLE_BUDGET:
            return trial
    return ex


def is_own_type(ty: str, optype: str) -> bool:
    """True if op type token 'DAT:text' is the example's own operator 'textDAT'.
    The helper filters must never strip it: a Text DAT (or Null CHOP, In DAT...)
    example is mostly that operator."""
    fam, _, base = ty.partition(":")
    return bool(base) and (base + fam).lower() == optype.lower()


def primary_type(optype: str) -> str:
    """'glslPOP' -> 'POP:glsl' (the corpus' type token for the example's own operator)."""
    for fam in ("COMP", "CHOP", "TOP", "SOP", "MAT", "DAT", "POP"):
        if optype.endswith(fam) and len(optype) > len(fam):
            return f"{fam}:{optype[:-len(fam)]}"
    return optype


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def examples_from_ops(ops: list[dict], connections: list[tuple],
                      primary: str = "") -> list[dict]:
    """The corpus example shape from a parsed snippet.

    ``ops``: [{"path": "/glslPOP/example1/RayQuery/glsl", "type": "POP:glsl",
    "parameters": {code: str}, "text": str | None}] in any order;
    ``connections``: [(from_path, to_path, to_input)]. Every op two levels
    below the root is in an example (its second path part). Returns
    [{"name", "description", "operators", "connections", "network_pattern"}]."""
    by_path = {o["path"].rstrip("/"): o for o in ops}
    skip: set[str] = set()                 # subtrees not looked into
    dropped: set[str] = set()              # ops left out entirely
    for path in sorted(by_path, key=lambda p: p.count("/")):
        if any(path.startswith(s + "/") for s in skip):
            dropped.add(path)
            continue
        o = by_path[path]
        ty = o.get("type") or ""
        prm = o.get("parameters") or {}
        if ty in _SKIP_TYPES:
            skip.add(path)
            dropped.add(path)
        elif ty.startswith("COMP:") and any(
                _clean_value(prm.get(k, "")) not in ("", None) for k in ("clone", "externaltox")):
            skip.add(path)                 # a reused tool: keep the op, not its insides

    examples: dict[str, dict] = {}
    texts: dict[str, dict[str, str]] = {}
    where: dict[str, tuple[str, str]] = {}  # path -> (example, relative name)
    for path, o in by_path.items():
        parts = path.strip("/").split("/")
        if len(parts) < 3 or path in dropped:
            continue
        exn, rel = parts[1], "/".join(parts[2:])
        ex = examples.setdefault(exn, {"name": exn, "description": "", "operators": [],
                                       "connections": []})
        params = {}
        for k, v in (o.get("parameters") or {}).items():
            if k in _DROP_PARAMS:
                continue
            cv = _clean_value(v)
            if cv != "":
                params[k] = cv
        rec = {"name": rel, "type": o.get("type") or "", "parameters": params}
        ex["operators"].append(rec)
        if o.get("text"):
            texts.setdefault(exn, {})[rel] = o["text"]
            rec["text"] = shorten(o["text"], TEXT_KEEP)
        where[path] = (exn, rel)

    for src, dst, idx in connections:
        a, b = where.get(str(src).rstrip("/")), where.get(str(dst).rstrip("/"))
        if a and b and a[0] == b[0]:
            examples[a[0]]["connections"].append(
                {"from": a[1], "to": b[1], "to_input": str(idx)})

    out = []
    for exn in sorted(examples, key=_natural):
        ex = examples[exn]
        ex["operators"].sort(key=lambda r: _natural(r["name"]))
        ex["network_pattern"] = {
            "operator_count": len(ex["operators"]),
            "connection_count": len(ex["connections"]),
            "operator_types": dict(Counter(r["type"] for r in ex["operators"])),
        }
        out.append(_fit_budget(ex, texts.get(exn, {}), primary))
    return out


def readme_text(example: dict) -> str:
    """The example's own readMe text, if it has one (used as its explanation
    where the curator index has none)."""
    for op in example.get("operators") or []:
        if op.get("name", "").lower() == "readme" and op.get("text"):
            return op["text"]
    return ""


# ---------------------------------------------------------------------------
# Reading the installed snippets
# ---------------------------------------------------------------------------
def _parser():
    repo = Path(__file__).resolve().parents[1]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import bootstrap
    bootstrap.setup()
    from parsers.lossless_parser import parse_toe_lossless
    return parse_toe_lossless


def _network_ops(network) -> tuple[list[dict], list[tuple]]:
    ops = []
    for op in network.operators:
        params = {k: getattr(v, "value", v) for k, v in (op.parameters or {}).items()}
        text = None
        ef = (op.extra_files or {}).get("text")
        if ef is not None:
            if ef.is_binary:
                text = decode_td_text(base64.b64decode(ef.content))
            elif ef.content.startswith("2\n*"):   # the same format, read as text
                text = decode_td_text(ef.content.encode("utf-8"))
            else:
                text = ef.content
        ops.append({"path": op.path, "type": op.op_type, "parameters": params,
                    "text": text})
    conns = [(c.source, c.target, c.target_input) for c in network.connections]
    return ops, conns


def capture(optype: str, root: Path, work: Path) -> list[dict]:
    """Expand one installed snippet into the corpus example shape."""
    tox = snippet_tox(optype, root)
    exe = Path(root) / TOEEXPAND_REL
    if not tox.is_file():
        raise RuntimeError(f"OPSnippet missing: {tox}; the {optype} examples are read "
                           f"from the installed TouchDesigner (edit 8)")
    if not exe.is_file():
        raise RuntimeError(f"toeexpand missing: {exe}; it is needed to read the "
                           f"{optype} OPSnippet")
    local = Path(work) / tox.name
    shutil.copy2(tox, local)
    # toeexpand returns 1 even when it succeeds on some builds: judge by the
    # .dir and by what it says. It stops at the first file it cannot write
    # (a path over Windows' 260 characters) yet returns 0 with a short .toc,
    # so "Unable to" in its output is a failure, never a smaller example.
    proc = subprocess.run([str(exe), str(local)], cwd=str(work), capture_output=True,
                          text=True, timeout=EXPAND_TIMEOUT_S)
    said = f"{proc.stdout or ''}{proc.stderr or ''}".strip()
    if "unable to" in said.lower():
        raise RuntimeError(f"toeexpand could not expand {tox} completely in {work} "
                           f"({said.splitlines()[0][:200]}); use a shorter temporary "
                           f"folder (TMP)")
    toe_dir = Path(work) / f"{tox.name}.dir"
    if not toe_dir.is_dir():
        raise RuntimeError(f"toeexpand made no network from {tox}")
    network = _parser()(toe_dir, registry=None, verbose=False)
    examples = examples_from_ops(*_network_ops(network), primary=primary_type(optype))
    if not any(e["connections"] or len(e["operators"]) > 1 for e in examples):
        raise RuntimeError(f"{tox} expanded, but into no example network")
    return examples


_CACHE: dict[str, list[dict]] = {}


def recaptured(census_path: Optional[Path] = None) -> dict[str, list[dict]]:
    """{optype: [example, ...]} for the four RECAPTURE operators, read once per
    process (ingest_examples and rebuild_graph share it). Raises RuntimeError
    with the reason when any of them cannot be read."""
    if not _CACHE:
        root = td_install_root(census_path)

        def read(optype):
            # A short folder: the deepest snippet path is ~120 characters below
            # it, and toeexpand cannot write past Windows' 260 (capture() then
            # stops the build).
            with tempfile.TemporaryDirectory(prefix="kbsn") as tmp:
                return capture(optype, root, Path(tmp))

        # Side by side: each mostly waits for the disk (ticket 178).
        names = sorted(RECAPTURE)
        with ThreadPoolExecutor(len(names)) as pool:
            got = dict(zip(names, pool.map(read, names)))
        _CACHE.update(got)
    return dict(_CACHE)
