"""
§6.1 operator_overview (one per KB entry) + §6.2 parameter_group (one per page,
plus further chunks for a page's parameters after the 12th: ticket 210).

Both are re-grounded from operators.json, which is ALREADY ground-truth-merged:
each parameter carries a typed `default` (5 / "average" / True), real `type`
(menu/float/toggle/string/op), `menuNames`, `page` with source='ground_truth'.
Identity (name/family/python_class/.n token) comes from the Identity join, and
the SPACED canonical name is emitted — never the underscored wiki-title form —
so the name-integrity gate reads 0 retokenized for these chunks (294 -> 0).

This replaces the old per-param fan-out (10,899 parameter chunks) with one
condensed group per operator page (~1,700) and drops the orphan/python dump,
delivering the ~4x index-size cut while keeping operator_lookup + parameter
answerable. parent_chunk links each group back to its operator_overview.
"""
from __future__ import annotations

import re

import chunking
import common as C

_BOX = "⊞"  # ⊞ artifact that prefixes many wiki param descriptions


def _clean(desc: str) -> str:
    if not desc:
        return ""
    d = desc.replace(_BOX, " ").strip()
    d = re.sub(r"^\s*-\s*", "", d)
    return " ".join(d.split())


def _gist(desc: str, words: int = 9) -> str:
    d = _clean(desc)
    if not d:
        return ""
    toks = d.split()
    return " ".join(toks[:words]) + ("…" if len(toks) > words else "")


def _default_repr(p: dict) -> str:
    dv = p.get("default")
    t = p.get("type")
    if dv is None or dv == "":
        return ""
    if t in ("string", "menu", "OP", "op") and isinstance(dv, str):
        return f"'{dv}'"
    if isinstance(dv, bool):
        return "True" if dv else "False"
    return str(dv)


def _page_of(p: dict) -> str:
    pg = p.get("page")
    if pg in (None, ""):
        sec = (p.get("section") or "").replace("Parameters - ", "").replace(" Page", "").strip()
        return sec or "General"
    return pg


def _key_params(o: dict, limit: int = 6) -> list[str]:
    """The operator-specific param codes (skip the shared Common page)."""
    specific = [p["code"] for p in o.get("parameters", []) if _page_of(p).lower() != "common"]
    if len(specific) < 3:
        specific = [p["code"] for p in o.get("parameters", [])]
    seen, out = set(), []
    for c in specific:
        if c not in seen:
            seen.add(c)
            out.append(c)
        if len(out) >= limit:
            break
    return out


def _limits(p: dict) -> str:
    """A hard limit, compactly: ' [0..1]', ' [>=1]', ' [<=100]'; '' when soft."""
    lo, hi = p.get("min"), p.get("max")
    if lo is not None and hi is not None:
        return f" [{lo}..{hi}]"
    if lo is not None:
        return f" [>={lo}]"
    if hi is not None:
        return f" [<={hi}]"
    return ""


def _former(p: dict) -> str:
    """', formerly inset' for a parameter TouchDesigner renamed."""
    return f", formerly {'/'.join(p['former_names'])}" if p.get("former_names") else ""


def _status(o: dict) -> str:
    """', deprecated, use X' for an operator TouchDesigner no longer creates."""
    lc = o.get("lifecycle")
    if not lc:
        return ""
    succ = o.get("successor")
    return f", {lc}" + (f", use {succ}" if succ else "")


def _menu_labels(p: dict, cap: int = 6) -> str:
    """Compact menu-label list for a single menu param, e.g. [Add/Subtract/Multiply]."""
    labels = [str(x) for x in (p.get("menuLabels") or []) if x][:cap]
    return f" [{'/'.join(labels)}]" if labels else ""


# The page chunk names the first NAMED parameters of a page and details the first
# DETAILED. The rest, from the (DETAILED + 1)th on, go into further chunks of the same
# page (ticket 210): before them, 22 % of all parameters (the 15th of a page and
# later) were in no chunk text, and a search for one found its page first in only
# half the cases (ticket 91). The further chunks start at the first parameter the
# page chunk does not detail, so the 13th and 14th get their detail too.
NAMED = 14
DETAILED = 12


def _entry(o: dict, p: dict) -> str:
    """One parameter of a further chunk: "Name (code, default) [limits] [labels]: gist"."""
    family, name = o.get("family") or "", o.get("name")
    dr = _default_repr(p)
    s = f"{p.get('display_name') or p['code']} ({p['code']}" + (f", {dr}" if dr else "") + _former(p) + ")"
    s += _limits(p) + _menu_labels(p)
    rule = C.PARAM_RULES.get((family, name, p["code"]))
    g = _gist(p.get("description"), words=5)
    return s + (f" — {rule}" if rule else (f": {g}" if g else ""))


def _further(o: dict, page: str, params: list[dict], count) -> list[tuple[str, list[str]]]:
    """The further chunks of a page: (text, codes), the parameters after the first
    DETAILED in order, packed so each chunk fits what the embedding model reads.
    An entry too long for the window on its own gets a chunk of its own: nothing is
    dropped."""
    rest = params[DETAILED:]
    if not rest:
        return []
    name, family, pyc = o.get("name"), o.get("family") or "", o.get("python_class") or ""
    lead = f"{name} ({family} operator{_status(o)}) '{page}' parameters"

    def text(entries: list[str], part: int, parts: int) -> str:
        which = f" (more {part} of {parts})" if parts > 1 else " (more)"
        return f"{lead}{which}: " + "; ".join(entries) + f". class {pyc}."

    cuts: list[list[dict]] = []
    cur: list[dict] = []
    for p in rest:
        # sized with the longest label a part can get ("more 99 of 99")
        if cur and count(text([_entry(o, q) for q in cur + [p]], 99, 99)) > chunking.EMBED_TEXT_TOKENS:
            cuts.append(cur)
            cur = [p]
        else:
            cur = cur + [p]
    cuts.append(cur)
    return [(text([_entry(o, q) for q in c], j, len(cuts)), [q["code"] for q in c])
            for j, c in enumerate(cuts, 1)]


def build(idn: C.Identity, count=None) -> list[dict]:
    """``count(text)`` -> word pieces of the embedding model (default: its own
    tokenizer, loaded at the first page with more than DETAILED parameters)."""
    count = count or chunking.token_counter()
    rows: list[dict] = []
    for o in idn.operators:
        name = o.get("name")
        if not name:
            continue
        ident = idn.identity_meta(o)
        if o.get("lifecycle"):
            ident["lifecycle"] = o["lifecycle"]
            ident["successor"] = o.get("successor")
        family = o.get("family") or ""
        pyc = o.get("python_class") or ""
        summary = " ".join((o.get("summary") or "").split())
        # keep up to 4 sentences of the capability summary
        m = re.split(r"(?<=[.!?])\s+", summary)
        short = " ".join(m[:4]).strip() if m else summary
        if len(short) > 520:
            short = short[:517].rstrip() + "…"
        oid = f"op:{C.slug(pyc or name)}:overview"

        # --- §6.1 operator_overview — a PURE capability chunk: name + explicit
        # family word + full summary. No param codes / menu labels here (those
        # live in parameter_group), so it does not outrank its own param groups
        # on parameter queries, and carries no format-noise. ---
        ov = f"{name} ({family} operator). {short or name + '.'} [class:{pyc}]"
        rows.append(C.make_row(oid, ov, "operator_overview", C.STORE_OPERATOR, dict(ident)))

        # --- §6.2 parameter_group (one per page) ---
        pages: dict[str, list[dict]] = {}
        for p in o.get("parameters", []):
            pages.setdefault(_page_of(p), []).append(p)

        for page, params in pages.items():
            # Front-load the param DISPLAY NAMES + codes so the specific term a
            # parameter query asks for ("Black Level", "Filter Size") sits at the
            # dense head of the text instead of being diluted by 14 gists.
            head = ", ".join(f"{p.get('display_name') or p['code']} ({p['code']})" for p in params[:NAMED])
            parts = []
            for p in params[:DETAILED]:
                dr = _default_repr(p)
                g = _gist(p.get("description"), words=5)
                seg = f"{p['code']} ({p.get('display_name') or p['code']}"
                seg += (f", {dr}" if dr else "") + _former(p) + ")"
                seg += _limits(p)
                # menu LABELS (Add/Subtract/Multiply, RMS Power, …) — the operation vocab
                seg += _menu_labels(p)
                rule = C.PARAM_RULES.get((family, name, p["code"]))
                if rule:
                    # grounded write-rule verbatim (the 5-word gist would truncate it)
                    seg += f" — {rule}"
                elif g:
                    seg += f": {g}"
                parts.append(seg)
            more = f" (+{len(params) - DETAILED} more)" if len(params) > DETAILED else ""
            # Lead with name + page + display-name index (repeat name + explicit family
            # to fight MiniLM cross-family confusion; Phase-2 rerank resolves the rest).
            text = (f"{name} ({family} operator{_status(o)}) '{page}' parameters: {head}. "
                    f"Codes & defaults — " + "; ".join(parts) + more
                    + f". class {pyc}. Hydrate: get_parameter_detail('{name}', <code>).")
            pmeta = dict(ident)
            pmeta["parameter_group"] = page
            pmeta["parameters"] = [p["code"] for p in params]
            gid = f"param:{C.slug(pyc or name)}:{C.slug(page)}"
            rows.append(C.make_row(gid, text, "parameter_group", C.STORE_PARAM, pmeta, parent=oid))
            # the rest of the page (ticket 210): the same type, so the search injects and
            # boosts them for a named operator like the page chunk; each lists its own codes
            for j, (more_text, codes) in enumerate(_further(o, page, params, count), 1):
                mmeta = dict(ident)
                mmeta["parameter_group"] = page
                mmeta["parameters"] = codes
                rows.append(C.make_row(f"{gid}:more{j}", more_text, "parameter_group",
                                       C.STORE_PARAM, mmeta, parent=gid))
    return rows


# This section opens no file of its own: it reads the Identity, and build_kb
# pins the files the Identity read (the registry it loaded, operator_types.json,
# the census). It used to pin KB/operators.json here, which the Identity does
# not read when a regrounded registry exists (ticket 73).
INPUTS: list = []
