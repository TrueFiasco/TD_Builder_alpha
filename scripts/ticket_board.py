"""One HTML board with every TD Builder ticket, checked against GitHub.

Ticket files are the source of truth. This script reads them, checks each
status against the pull requests it names, and writes one self-contained HTML
file. Never edit that HTML by hand: change the ticket file, then run this.

Regenerate (after changing any ticket's status):

    py -3.11 scripts/ticket_board.py

Check that the page on disk is current (exit 1 if not):

    py -3.11 scripts/ticket_board.py --check

The list of ticket sources lives in a small JSON file on this machine (it
names local folders and is not part of the repository). Default:
    C:\\TD_Builder_v0.1_tests\\reports\\td-builder-tickets.sources.json
Override with --config or the TD_BUILDER_TICKETS_CONFIG environment variable.

Source types in the config:
  "dir"          a folder of ticket files on disk
  "git"          a folder of ticket files on a git branch (read with git show)
  "defect-board" the defect triage board HTML (its `const D = [...]` data)
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import html
import json
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field, asdict
from pathlib import Path

DEFAULT_CONFIG = Path(r"C:\TD_Builder_v0.1_tests\reports\td-builder-tickets.sources.json")
REGEN_HINT = "py -3.11 {script}"

# Display order of the verified status categories.
CATEGORIES = ["needs owner", "ready", "open", "in progress", "in review", "parked", "done"]
OPENISH = {"ready", "open"}

# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------


def _run(args: list[str], cwd: str | Path | None = None, timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout,
                           encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, (p.stdout or "")
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def git(repo: str | Path, *args: str) -> tuple[int, str]:
    """Ask git about a folder. Outside a repository git only says that there is none, so it
    is not started there."""
    here = Path(repo).absolute()
    if not any((up / ".git").exists() for up in (here, *here.parents)):
        return 128, ""
    return _run(["git", "-C", str(repo), *args])


def file_url(path: str | Path) -> str:
    p = str(path).replace("\\", "/")
    return "file:///" + "/".join(_url_quote(part) for part in p.split("/"))


def _url_quote(part: str) -> str:
    from urllib.parse import quote
    return quote(part, safe=":")


class Redactor:
    """Removes the owner's name, e-mail addresses, network addresses, device
    names and key-like tokens from text that goes onto the page."""

    EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")
    KEYISH = re.compile(r"\b(?:sk|pk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{12,}\b")

    def __init__(self, words: list[str] | None = None):
        words = [w for w in (words or []) if w and len(w) >= 3]
        self.word_re = (re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b",
                                   re.IGNORECASE) if words else None)

    def __call__(self, text: str) -> str:
        if not text:
            return text
        text = self.EMAIL.sub("[e-mail]", text)
        text = self.IPV4.sub("[address]", text)
        text = self.KEYISH.sub("[token]", text)
        if self.word_re:
            text = self.word_re.sub("the owner", text)
        return text


def default_redact_words(extra: list[str] | None = None) -> list[str]:
    words = list(extra or [])
    for env in ("USERNAME", "USER", "COMPUTERNAME", "HOSTNAME"):
        v = os.environ.get(env)
        if v:
            words.append(v)
    return words


# ----------------------------------------------------------------------------
# the ticket model
# ----------------------------------------------------------------------------


@dataclass
class Ticket:
    map_key: str
    num: str
    title: str
    file: str               # path on disk (or exported copy) for the link
    rel: str                # file name, for display
    status_raw: str
    status_prefix: str      # e.g. "**Status:** " or "Status: "
    kind: str = ""
    blocked_raw: str = ""
    crit_done: int = 0
    crit_total: int = 0
    criteria: list[dict] = field(default_factory=list)   # {n, kind, text, reason, to, odd} per checkbox line
    moved_to: dict[str, str] = field(default_factory=dict)   # ticket a criterion moved to -> its state
    prs: list[int] = field(default_factory=list)
    question: str = ""
    category: str = "open"          # from the file
    verified: str = "open"          # after evidence
    blockers: list[dict] = field(default_factory=list)
    blocker_text: str = ""          # blocker in words that cannot be checked
    flags: list[str] = field(default_factory=list)
    stale: bool = False
    suggest: str = ""               # the status line the file should have
    pr_states: list[dict] = field(default_factory=list)
    mtime: float = 0.0
    defect: bool = False
    waiting: bool = False           # open, and something it waits for is not done


FIELD_RE = re.compile(
    r"^(?P<pre>\s*\**\s*(?P<name>Status|Blocked[ -]by|Waits for|Kind|Type)\s*:?\s*\**\s*:?\s*\**\s*)(?P<val>.*)$",
    re.IGNORECASE)
TITLE_RE = re.compile(r"^#\s+(.*)$")
NUM_PREFIX_RE = re.compile(r"^\s*(\d{1,3})\s*[—–:-]\s*")
CHECK_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]")

PR_PATTERNS = [
    re.compile(r"\bPRs?(?:\s+#?\s*|#)(\d{1,4})\b", re.IGNORECASE),
    re.compile(r"\bpull requests?\s+#?(\d{1,4})\b", re.IGNORECASE),
    re.compile(r"/pull/(\d{1,4})\b"),
    re.compile(r"(?<![\w/])#(\d{2,4})\b"),
]
# "pull requests 157, 999a1c74, and 159": a commit may stand in the list and is stepped over
PR_LIST_RE = re.compile(r"\b(?:PRs?|pull requests?)\s+#?(\d{1,4})"
                        r"((?:(?:\s*(?:,|and\b|&))+\s*(?:#?\d{1,4}(?!\w)|[0-9a-f]{7,40}\b))+)", re.IGNORECASE)


def find_prs(text: str) -> list[int]:
    found: list[int] = []
    for pat in PR_PATTERNS:
        found += [int(m) for m in pat.findall(text)]
    for m in PR_LIST_RE.finditer(text):
        found += [int(x) for x in re.findall(r"(?<!\w)\d{1,4}(?!\w)", m.group(2))]
    out: list[int] = []
    for n in found:
        if n not in out and n > 0:
            out.append(n)
    return out


def _norm_status(s: str) -> str:
    return re.sub(r"[*_`]", "", s).strip().lower()


PARTIAL_RE = re.compile(r"\b(half|part|partly|rest|remaining|remainder|first round)\b", re.IGNORECASE)
# What makes a ticket the owner's. "The owner decided" is an answer, not a question.
OWNER_RE = re.compile(r"^needs[- ]owner\b|needs-triage|ready-for-human|owner action|question for the owner"
                      r"|choice is the owner|\bowner[- ]decide\b|awaiting owner")
ASKED_RE = re.compile(r"(?<!not )(?<!yet )\basked of the owner\b")
DONE_WORDS = ("done", "resolved", "merged", "decided", "answered", "complete", "closed",
              "build complete", "shipped", "fixed-on-main")
BLOCKED_RE = re.compile(r"^(?:open\b[\s:,;\u2014\u2013-]*)?blocked\b")


def classify(status: str, has_pr: bool) -> str:
    """Map a free-text status line onto one of CATEGORIES (the file's claim)."""
    s = _norm_status(status)
    if not s:
        return "open"
    if OWNER_RE.search(s) or (ASKED_RE.search(s) and not s.startswith(DONE_WORDS)):
        return "needs owner"
    if s.startswith(("set aside", "parked", "deferred", "won't", "wont", "dropped")) or "deferred by owner" in s:
        return "parked"
    if BLOCKED_RE.match(s):
        return "open"
    if s.startswith(("ready-for-agent", "ready for agent", "ready")):
        return "ready"
    if s.startswith(DONE_WORDS):
        if PARTIAL_RE.search(s.split("(was:")[0]) and not s.startswith(("done", "resolved")):
            return "in progress"
        return "done"
    if s.startswith(("fixed", "built")):
        return "in review" if has_pr else "done"
    if "in review" in s or re.search(r"\bpr\s*#?\d+\b[^;]*\bopen\b", s) or "fix-open" in s:
        return "in review" if not PARTIAL_RE.search(s) else "in progress"
    if s.startswith("open"):
        return "open"
    return "in progress"


NONE_RE = re.compile(r"^\s*[\(\[]?\s*(?:(?:none|nothing|n/a)\b|[—–-](?:\s|$))", re.IGNORECASE)
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?Z?)?\b|\b\d{1,2}:\d{2}Z?\b"
                     r"|\b\d{1,2} (?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
                     r"|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b(?: \d{4}\b)?")
PAREN_RE = re.compile(r"\([^()]*\)")
# A ticket number has up to three digits and is never a piece of a longer number.
_NUM = r"\d{1,3}(?!\d)"
_TICKETS = rf"\btickets?\s+({_NUM}(?:(?:\s*(?:,|and\b|&))+\s*(?:tickets?\s+)?{_NUM})*)"
TICKETS_RE = re.compile(r"(?<!see )" + _TICKETS, re.IGNORECASE)
STATUS_WAITS_RE = re.compile(r"\b(?:after|waits? for)\s+(?:its\s+|the\s+)?" + _TICKETS, re.IGNORECASE)


def ticket_numbers(pattern: re.Pattern, text: str) -> list[str]:
    """Every number of every "tickets 87, 84 and 104" the pattern finds, dates left out."""
    return [n for m in pattern.finditer(DATE_RE.sub(" ", text)) for n in re.findall(r"\d+", m.group(1))]


def add_ticket_blockers(blockers: list[dict], nums: list[str]) -> None:
    for n in nums:
        ref = n.zfill(2)
        if not any(b["kind"] == "ticket" and b["ref"] == ref for b in blockers):
            blockers.append({"kind": "ticket", "ref": ref})


def parse_blockers(raw: str) -> tuple[list[dict], str]:
    """Return (structured blockers, leftover words that cannot be checked).

    A structured blocker is {"kind": "ticket", "ref": "07"} or
    {"kind": "pr", "ref": 106}. "None", "—" and "(none ...)" mean no blocker."""
    raw = (raw or "").strip()
    if not raw or NONE_RE.match(raw):
        return [], ""
    # ticket references that may sit inside brackets: markdown links, "ticket 31", "t23"
    nums = re.findall(rf"\[({_NUM})[^\]]*\]\(", raw)
    nums += ticket_numbers(TICKETS_RE, raw)
    nums += re.findall(rf"\bt({_NUM})\b", raw)
    text = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", raw)
    for _ in range(3):
        text = PAREN_RE.sub(" ", text)
    text = re.sub(r"\{[^}]*\}", " ", text)
    blockers: list[dict] = []
    for n in find_prs(text):
        blockers.append({"kind": "pr", "ref": n})
    t2 = re.sub(r"\b(?:PRs?|pull requests?)\s*#?\s*\d{1,4}", " ", text, flags=re.IGNORECASE)
    t2 = DATE_RE.sub(" ", t2)
    # ticket numbers: markdown links [07-x](07-x.md), "ticket 31", or a bare leading list "01, 02, 04"
    lead = re.match(r"^\s*((?:\d{1,3}\s*(?:,|and|&|\s)\s*)*\d{1,3})\b", t2)
    if lead:
        nums += re.findall(r"\d+", lead.group(1))
    add_ticket_blockers(blockers, nums)
    leftover = ""
    if not blockers:
        leftover = raw
    elif re.search(r"\bowner action\b", raw, re.IGNORECASE):
        leftover = raw
    return blockers, leftover


def _section(text: str, heading_re: str) -> list[str]:
    """All sections whose heading matches, each as its body text."""
    out = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if re.match(r"^#{2,4}\s+" + heading_re, ln, re.IGNORECASE):
            body = []
            for ln2 in lines[i + 1:]:
                if re.match(r"^#{1,4}\s", ln2):
                    break
                body.append(ln2)
            out.append("\n".join(body))
    return out


def _first_question(body: str) -> str:
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    for p in paras:
        p1 = " ".join(p.split())
        m = re.search(r"((?:[^.?!]|[.!](?!\s))*\?)", p1)
        if m:
            return m.group(1).strip()
    return " ".join(paras[0].split()) if paras else ""


def extract_question(text: str) -> str:
    secs = _section(text, r"(the\s+)?question(s)?(\s+for\s+the\s+owner)?\b")
    cand = ""
    # the LAST question in the file is the one still open
    positions = []
    for m in re.finditer(r"\*\*Question for the owner:?\*\*:?\s*(.+)", text, re.IGNORECASE):
        positions.append((m.start(), _first_question(m.group(1)) or m.group(1)))
    for m in re.finditer(r"^#{2,4}\s+(the\s+)?question(s)?(\s+for\s+the\s+owner)?\b.*$", text,
                         re.IGNORECASE | re.MULTILINE):
        body = text[m.end():]
        nxt = re.search(r"^#{1,4}\s", body, re.MULTILINE)
        body = body[:nxt.start()] if nxt else body
        positions.append((m.start(), _first_question(body)))
    answers = [m.start() for m in re.finditer(
        r"^(?:#{2,4}\s+|\*\*)(?:the\s+)?owner'?s\s+(?:\w+\s+)?(?:answer|word|ruling)", text, re.IGNORECASE | re.MULTILINE)]
    if positions:
        last_q = sorted(positions)[-1]
        if answers and max(answers) > last_q[0]:
            return ""          # the last question was answered: the status line says what is left
        cand = last_q[1]
    elif secs:
        cand = _first_question(secs[-1])
    cand = " ".join(cand.split())
    return cand[:260] + ("…" if len(cand) > 260 else "")


# How a criterion ended. "- [x]" is met; every other line of a checked ticket stays "- [ ]" and ends
# in one result: " \u2014 **partly:** reason". No result means nobody has checked the line yet.
UNCHECKED = "no check yet"
CRIT_KINDS = ["met", "not met", "partly", "not checked", UNCHECKED, "moved", "dropped"]
LISTED_KINDS = ["not met", "partly", "not checked", "moved"]     # shown with text and reason
RESULT_RE = re.compile(r"\s+[\u2014\u2013-]{1,2}\s+\*\*(partly|not met|moved|dropped|not checked)(?::\*\*|\*\*:?)\s*",
                       re.IGNORECASE)
CODE_RE = re.compile(r"`[^`]*`")


def parse_criterion(line: str, n: int) -> dict:
    """One checkbox line. ``odd`` says what is wrong with the way it is written."""
    m = CHECK_RE.match(line)
    ticked, body = m.group(1) != " ", line[m.end():].strip()
    found = list(RESULT_RE.finditer(CODE_RE.sub(lambda c: "x" * len(c.group()), body)))
    if not found:
        return {"n": n, "kind": "met" if ticked else UNCHECKED, "text": body, "reason": "", "to": [], "odd": ""}
    kind, text, reason = found[-1].group(1).lower(), body[:found[0].start()], body[found[-1].end():]
    to, odd = [], ""
    if ticked:
        odd, kind = f"is ticked but says {kind}", "met"
    elif len(found) > 1:
        odd = f"has {len(found)} results, the last one counts: {kind}"
    if kind == "moved":
        first = re.match(_TICKETS, reason, re.IGNORECASE)
        to = [x.zfill(2) for x in re.findall(r"\d+", first.group(1))] if first else []
        if not to:
            odd = "says moved but names no ticket"
    return {"n": n, "kind": kind, "text": text, "reason": reason, "to": to, "odd": odd}


def crit_counts(criteria: list[dict]) -> Counter:
    return Counter(c["kind"] for c in criteria)


def crit_words(counts: Counter, kinds: list[str]) -> str:
    """"2 not met, 1 with no check yet", kinds that do not occur left out."""
    return ", ".join(f"{counts[k]} {'with ' if k == UNCHECKED else ''}{k}" for k in kinds if counts[k])


def open_criteria(t: Ticket) -> str:
    """What a done ticket's flag says about its criteria; "" when none is open. Dropped is not open."""
    words = crit_words(crit_counts(t.criteria), [k for k in CRIT_KINDS if k not in ("met", "dropped")])
    to = list(dict.fromkeys(x for c in t.criteria for x in c["to"]))
    if to:
        words += " to " + ", ".join(to[:-1]) + (" and " if len(to) > 1 else "") + to[-1]
    return words


def parse_ticket_text(text: str, fname: str, map_key: str, path: str, mtime: float = 0.0) -> Ticket | None:
    """Parse one ticket file. Returns None for a file with no Status line."""
    lines = text.splitlines()
    title = ""
    for ln in lines:
        m = TITLE_RE.match(ln)
        if m:
            title = m.group(1).strip()
            break
    fields: dict[str, tuple[str, str]] = {}
    for ln in lines:
        if ln.startswith("#"):
            continue
        m = FIELD_RE.match(ln)
        if not m:
            continue
        name = m.group("name").lower().replace("-", " ")
        if name == "waits for":
            name = "blocked by"
        if name == "type":
            name = "kind"
        if name in fields:
            continue
        fields[name] = (m.group("pre"), m.group("val").strip())
    if "status" not in fields:
        return None
    mnum = re.match(r"^(\d{1,3})", fname)
    num = mnum.group(1).zfill(2) if mnum else fname.rsplit(".", 1)[0]
    title = NUM_PREFIX_RE.sub("", title) if title else fname
    pre, status = fields["status"]
    kind = fields.get("kind", ("", ""))[1]
    kind = re.split(r"[(—–;]", re.sub(r"[*`]", "", kind))[0].strip().rstrip(",").lower()
    blocked = fields.get("blocked by", ("", ""))[1]
    if not blocked:
        m = re.search(r"\bblocked by\s+(.*)$", status, re.IGNORECASE)
        if m:
            blocked = m.group(1)
    # criteria: inside "Acceptance criteria" if present, else the whole file
    crit_lines = lines
    secs = _section(text, r"acceptance criteria")
    if secs:
        crit_lines = "\n".join(secs).splitlines()
    boxes = [ln for ln in crit_lines if CHECK_RE.match(ln)]
    criteria = [parse_criterion(ln, n) for n, ln in enumerate(boxes, 1)]
    prs = find_prs(status)
    t = Ticket(map_key=map_key, num=num, title=title, file=path, rel=fname,
               status_raw=status, status_prefix=pre.lstrip(), kind=kind, blocked_raw=blocked,
               crit_done=crit_counts(criteria)["met"], crit_total=len(criteria), criteria=criteria,
               prs=prs, mtime=mtime)
    t.category = classify(status, bool(prs))
    if t.category == "needs owner" or re.search(r"question for the owner", text, re.IGNORECASE):
        t.question = extract_question(text)
    t.blockers, t.blocker_text = parse_blockers(blocked)
    if t.category in OPENISH:       # "ready-for-agent after tickets 84 and 88"
        add_ticket_blockers(t.blockers, ticket_numbers(STATUS_WAITS_RE, status.split("(was:")[0]))
    return t


# ----------------------------------------------------------------------------
# the defect triage board
# ----------------------------------------------------------------------------


def js_array_to_json(src: str, start_marker: str = "const D = [") -> list[dict]:
    start = src.index(start_marker) + len(start_marker) - 1
    out, i, depth = [], start, 0
    in_str = esc = False
    while i < len(src):
        c, nxt = src[i], src[i + 1:i + 2]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == "/" and nxt == "/":
            j = src.find("\n", i)
            i = len(src) if j < 0 else j
            continue
        if c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            i = len(src) if j < 0 else j + 2
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        if c not in "[{]}" and re.match(r"[A-Za-z_$]", c) and out and re.match(r"[{,\s]", out[-1] or " "):
            m = re.match(r"([A-Za-z_$][\w$]*)\s*:", src[i:])
            prev = "".join(out).rstrip()[-1:]
            if m and prev in ("{", ","):
                out.append('"%s":' % m.group(1))
                i += m.end()
                continue
        out.append(c)
        i += 1
        if depth == 0:
            break
    body = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    return json.loads(body)


DEFECT_CATEGORY = {
    "FIXED-ON-MAIN": "done", "CLOSED": "done", "DECIDED": "done",
    "OWNER-DECIDE": "needs owner", "FIX-UNVERIFIED": "in progress",
    "PRE-EXISTING": "open", "OPEN": "open",
}


def read_defect_board(path: Path, map_key: str, redact: Redactor) -> list[Ticket]:
    src = path.read_text(encoding="utf-8")
    items = js_array_to_json(src)
    mtime = path.stat().st_mtime
    out = []
    for d in items:
        st = d.get("status", "")
        cat = DEFECT_CATEGORY.get(st, "in review" if st.startswith("FIX-OPEN") else "open")
        plan = d.get("plan", "") or ""
        t = Ticket(map_key=map_key, num=str(d.get("id", "?")), title=redact(d.get("title", "")),
                   file=str(path), rel=path.name,
                   status_raw=redact((st + (" · " + plan if plan else "")).strip()),
                   status_prefix="status:", kind=("defect · " + d.get("sev", "")).strip(" ·"),
                   prs=find_prs(plan),
                   mtime=mtime, defect=True)
        t.category = cat
        if cat == "needs owner":
            t.question = redact(re.sub(r"^\[[^\]]*\]\s*", "", plan) or d.get("title", ""))
        out.append(t)
    return out


# ----------------------------------------------------------------------------
# sources
# ----------------------------------------------------------------------------


@dataclass
class Source:
    key: str
    name: str
    type: str
    location: str           # human-readable
    link: str = ""          # file:/// link to the folder or map
    map_link: str = ""
    tickets: int = 0
    fmt: str = ""
    safety: str = "safe"    # safe | local only | can be lost
    safety_why: str = ""
    make_safe: str = ""
    skipped: list[str] = field(default_factory=list)
    error: str = ""
    newest: float = 0.0
    newest_file: str = ""


def _git_toplevel(path: Path) -> Path | None:
    rc, out = git(path, "rev-parse", "--show-toplevel")
    return Path(out.strip()) if rc == 0 and out.strip() else None


def _branch_pushed(repo: Path, branch: str) -> tuple[bool, str]:
    rc, _ = git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}")
    if rc != 0:
        return False, f"branch `{branch}` has never been pushed"
    rc, out = git(repo, "rev-list", "--count", f"refs/remotes/origin/{branch}..{branch}")
    ahead = int(out.strip() or 0) if rc == 0 else 0
    if ahead:
        return False, f"branch `{branch}` has {ahead} commit(s) not pushed"
    return True, ""


def dir_safety(folder: Path) -> tuple[str, str, str]:
    top = _git_toplevel(folder)
    if top is None:
        return ("can be lost", "not in any git repository: one copy on this disk",
                "copy the folder into the repository (or another backed-up place) and commit it")
    rc, both = git(folder, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    dirs = both.split()
    in_worktree = rc == 0 and len(dirs) == 2 and Path(dirs[0]).resolve() != Path(dirs[1]).resolve()
    rc, tracked = git(folder, "ls-files", "--", ".")
    tracked_n = len([x for x in tracked.splitlines() if x.strip()]) if rc == 0 else 0
    rc, status = git(folder, "status", "--porcelain", "--untracked-files=all", "--", ".")
    untracked = [x for x in status.splitlines() if x.startswith("??")]
    modified = [x for x in status.splitlines() if x and not x.startswith("??")]
    rc, br = git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    branch = br.strip()
    where = f"worktree on `{branch}`" if in_worktree else f"`{top.name}` on `{branch}`"
    if untracked or tracked_n == 0:
        why = f"untracked files in the {where}"
        if in_worktree:
            why += "; removing that worktree deletes them"
        return ("can be lost", why, "commit the folder on a branch and push it (or move it to a tracked place)")
    pushed, pwhy = _branch_pushed(top, branch)
    if modified:
        return ("can be lost", f"{len(modified)} ticket file(s) changed and not committed in the {where}",
                "commit the changed files" + ("" if pushed else " and push the branch"))
    if not pushed:
        return ("local only", f"committed, but {pwhy}", f"push `{branch}`")
    return ("safe", f"committed and pushed ({where})", "")


def read_dir_source(cfg: dict, redact: Redactor) -> tuple[Source, list[Ticket]]:
    folder = Path(cfg["path"])
    src = Source(key=cfg["key"], name=cfg["name"], type="dir", location=str(folder),
                 link=file_url(folder))
    if cfg.get("map"):
        src.map_link = file_url(cfg["map"])
    if not folder.is_dir():
        src.error = "folder not found"
        src.safety, src.safety_why = "can be lost", "folder not found: moved or deleted?"
        return src, []
    tickets = []
    for f in sorted(folder.glob("*.md")):
        if f.name.lower() == "readme.md":
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        t = parse_ticket_text(text, f.name, cfg["key"], str(f), f.stat().st_mtime)
        if t is None:
            src.skipped.append(f.name)
            continue
        tickets.append(t)
        if f.stat().st_mtime > src.newest:
            src.newest, src.newest_file = f.stat().st_mtime, str(f)
    src.safety, src.safety_why, src.make_safe = dir_safety(folder)
    return src, tickets


def read_git_source(cfg: dict, export_root: Path | None, redact: Redactor) -> tuple[Source, list[Ticket]]:
    repo, ref, sub = Path(cfg["repo"]), cfg["ref"], cfg["path"].strip("/")
    src = Source(key=cfg["key"], name=cfg["name"], type="git", location=f"{ref}:{sub}")
    rc, sha = git(repo, "rev-parse", "--verify", "--quiet", ref)
    if rc != 0:
        src.error = f"branch `{ref}` not found"
        src.safety, src.safety_why = "can be lost", src.error
        return src, []
    sha = sha.strip()
    rc, when = git(repo, "log", "-1", "--format=%ct", ref)
    commit_time = float(when.strip() or 0)
    rc, names = git(repo, "ls-tree", "--name-only", ref, "--", sub + "/")
    files = [n for n in names.splitlines() if n.endswith(".md")]
    dest = (export_root / cfg["key"]) if export_root else None
    tickets = []
    for name in sorted(files):
        fname = name.rsplit("/", 1)[-1]
        if fname.lower() == "readme.md":
            continue
        rc, text = git(repo, "show", f"{ref}:{name}")
        if rc != 0:
            src.skipped.append(fname + " (unreadable)")
            continue
        path = str(dest / fname) if dest else f"{ref}:{name}"
        t = parse_ticket_text(text, fname, cfg["key"], path, commit_time)
        if t is None:
            src.skipped.append(fname)
            continue
        t._text = text  # type: ignore[attr-defined]
        tickets.append(t)
    if cfg.get("map") and dest:
        src.map_link = file_url(dest / Path(cfg["map"]).name)
    src.link = file_url(dest) if dest else ""
    src.newest, src.newest_file = commit_time, f"{ref} ({sha[:8]})"
    pushed, why = _branch_pushed(repo, ref)
    if pushed:
        src.safety, src.safety_why = "safe", f"committed on `{ref}` ({sha[:8]}), pushed"
    else:
        src.safety, src.safety_why = "local only", f"only on a local branch: {why} ({sha[:8]})"
        src.make_safe = f"push `{ref}`, or merge its map into a pushed branch"
    src.location = f"branch `{ref}` ({sha[:8]}): {sub}  — links open a read-only copy"
    return src, tickets


def export_git_tickets(cfg: dict, tickets: list[Ticket], export_root: Path) -> None:
    dest = export_root / cfg["key"]
    dest.mkdir(parents=True, exist_ok=True)
    for t in tickets:
        text = getattr(t, "_text", None)
        if text is not None:
            Path(t.file).write_text(text, encoding="utf-8")
    if cfg.get("map"):
        rc, text = git(Path(cfg["repo"]), "show", f"{cfg['ref']}:{cfg['map']}")
        if rc == 0:
            (dest / Path(cfg["map"]).name).write_text(text, encoding="utf-8")


def read_defect_source(cfg: dict, redact: Redactor) -> tuple[Source, list[Ticket]]:
    path = Path(cfg["path"])
    src = Source(key=cfg["key"], name=cfg["name"], type="defect-board", location=str(path),
                 link=file_url(path), map_link=file_url(path),
                 fmt="defect board HTML (`const D = [...]`), one writer: read only")
    if not path.is_file():
        src.error = "file not found"
        return src, []
    tickets = read_defect_board(path, cfg["key"], redact)
    src.newest, src.newest_file = path.stat().st_mtime, str(path)
    src.safety, src.safety_why, src.make_safe = dir_safety(path.parent)
    if src.safety == "can be lost" and _git_toplevel(path.parent) is None:
        src.safety_why = "a single HTML file outside git (its writer keeps .bak copies beside it)"
        src.make_safe = "keep a dated copy in a backed-up place"
    return src, tickets


def describe_format(tickets: list[Ticket], src: Source) -> str:
    if src.type == "defect-board":
        return src.fmt
    bold = sum(1 for t in tickets if t.status_prefix.startswith("**"))
    crit = sum(1 for t in tickets if t.crit_total)
    style = "`**Status:**` fields" if bold > len(tickets) / 2 else "plain `Status:` lines"
    return f"one Markdown file per ticket, {style}; {crit} with checkbox criteria"


# ----------------------------------------------------------------------------
# GitHub
# ----------------------------------------------------------------------------


def fetch_prs(repo: Path, slug: str | None) -> tuple[dict[int, dict] | None, str]:
    args = ["gh", "pr", "list", "--state", "all", "--limit", "2000",
            "--json", "number,state,mergedAt,closedAt,headRefOid,title"]
    if slug:
        args += ["--repo", slug]
    rc, out = _run(args, cwd=repo, timeout=90)
    if rc != 0 or not out.strip():
        return None, "the `gh` call failed (no network, or not signed in)"
    prs = {}
    for p in json.loads(out):
        st = p["state"].lower()
        landed = False
        if st == "closed" and p.get("headRefOid"):
            for ref in ("refs/remotes/origin/main", "refs/heads/main"):
                rc2, _ = git(repo, "merge-base", "--is-ancestor", p["headRefOid"], ref)
                if rc2 == 0:
                    landed = True
                    break
        prs[p["number"]] = {"n": p["number"], "state": st, "merged_at": (p.get("mergedAt") or "")[:10],
                            "closed_at": (p.get("closedAt") or "")[:10], "landed": landed,
                            "title": p.get("title", "")}
    return prs, ""


def pr_done(info: dict | None) -> bool:
    return bool(info) and (info["state"] == "merged" or info.get("landed"))


# ----------------------------------------------------------------------------
# verification
# ----------------------------------------------------------------------------


MDLINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
SAYS_OPEN_RE = re.compile(r"\b(?:PR|pull request)\b[^;.]{0,120}?\b(open|in review|not merged|unmerged)\b"
                          r"|\bin review\b", re.IGNORECASE)
_OPEN_AFTER_PR_RE = re.compile(
    r"((?:\[PR\s*#?(\d{1,4})\]\([^)]*\)|\bPR\s*#?(\d{1,4})|\bpull request\s+#?(\d{1,4}))[^;.]{0,20}?)"
    r"(?:,\s*)?\b(?:is\s+)?(open,?\s+not merged|open|not merged)\b", re.IGNORECASE)


def rewrite_open(status: str, merged: dict[int, str]) -> str:
    """'fixed, [PR 55](url) open, checked' -> 'fixed, [PR 55](url) merged 2026-12-16, checked'."""
    head, sep, tail = status.partition("(was:")

    def sub(m: re.Match) -> str:
        n = int(m.group(2) or m.group(3) or m.group(4))
        if n not in merged:
            return m.group(0)
        return f"{m.group(1).rstrip(', ')} merged {merged[n]}".rstrip()
    new = _OPEN_AFTER_PR_RE.sub(sub, head)
    if new != head:
        new = re.sub(r"\bin review\b", "done", new, flags=re.IGNORECASE)
    return new + sep + tail


def verify(tickets: list[Ticket], prs: dict[int, dict] | None) -> None:
    by_map: dict[str, dict[str, Ticket]] = {}
    for t in tickets:
        by_map.setdefault(t.map_key, {})[t.num] = t
    # pass 1: status against pull requests
    for t in tickets:
        t.verified = t.category
        t.flags = []
        t.stale = False
        t.suggest = ""
        t.pr_states = []
        if prs is not None:
            for n in t.prs:
                info = prs.get(n)
                t.pr_states.append(info or {"n": n, "state": "not found"})
            infos = [prs.get(n) for n in t.prs]
            if t.prs and any(i is None for i in infos):
                t.flags.append("names a pull request GitHub does not have: " +
                               ", ".join(str(n) for n, i in zip(t.prs, infos) if i is None))
            known = [i for i in infos if i]
            if known:
                all_done = all(pr_done(i) for i in known)
                any_open = any(i["state"] == "open" for i in known)
                lost = [i["n"] for i in known if i["state"] == "closed" and not i.get("landed")]
                last = max((i["merged_at"] or i["closed_at"] for i in known), default="")
                current = MDLINK_RE.sub(r"\1", t.status_raw.split("(was:")[0])
                says_open = t.category == "in review" or bool(SAYS_OPEN_RE.search(current))
                if all_done and says_open:
                    partial = bool(PARTIAL_RE.search(current))
                    nums = ", ".join(str(i["n"]) for i in known)
                    word = "pull request" if len(known) == 1 else "pull requests"
                    t.stale = True
                    if t.defect:
                        t.verified = "done"
                        t.suggest = f"status:\"FIXED-ON-MAIN\" ({word} {nums} merged {last})"
                    elif t.category == "in review" and not partial:
                        t.verified = "done"
                        t.suggest = f"{t.status_prefix}done: {word} {nums} merged {last} (was: {t.status_raw})"
                    else:
                        if t.category == "in review":
                            t.verified = "in progress"
                        new = rewrite_open(t.status_raw, {i["n"]: (i["merged_at"] or i["closed_at"]) for i in known})
                        if new == t.status_raw:
                            new = f"{t.status_raw}; {word} {nums} merged {last}"
                        t.suggest = f"{t.status_prefix}{new}"
                elif t.category == "done" and any_open:
                    t.verified = "in review"
                    t.stale = True
                    t.flags.append("says done, but a pull request it names is still open")
                    t.suggest = f"{t.status_prefix}in review: pull request {', '.join(str(i['n']) for i in known if i['state'] == 'open')} open (was: {t.status_raw})"
                if lost and t.category != "parked":
                    t.flags.append("names pull request(s) closed without merging: " + ", ".join(map(str, lost)))
    # pass 2: blockers
    for t in tickets:
        siblings = by_map.get(t.map_key, {})
        for b in t.blockers:
            if b["kind"] == "ticket":
                other = siblings.get(b["ref"])
                b["exists"] = other is not None
                b["cleared"] = bool(other) and other.verified == "done"
                b["label"] = b["ref"]
            else:
                info = prs.get(b["ref"]) if prs is not None else None
                b["exists"] = prs is None or info is not None
                b["cleared"] = pr_done(info) if prs is not None else None
                b["label"] = f"PR {b['ref']}"
        if t.crit_total and t.verified in OPENISH and t.crit_done == t.crit_total:
            t.flags.append(f"not done, but all {t.crit_total} criteria ticked")
    # pass 3: an open ticket that still waits is not ready, whatever its file says
    for t in tickets:
        if t.verified not in OPENISH:
            continue
        says_blocked = bool(BLOCKED_RE.match(_norm_status(t.status_raw)))
        t.waiting = bool(_open(t.blockers)) or (says_blocked and not t.blockers)
        if t.waiting:
            t.verified = "open"
        elif says_blocked and not t.blocker_text:
            t.flags.append("says blocked, but everything it waits for is done")
    # pass 4: how the criteria ended, once every ticket's state is known
    for t in tickets:
        siblings = by_map.get(t.map_key, {})
        t.moved_to = {}
        if t.verified == "done" and open_criteria(t):
            t.flags.append("done, but " + open_criteria(t))
        for c in t.criteria:
            if c["odd"]:
                t.flags.append(f"criterion {c['n']} {c['odd']}")
            for num in c["to"]:
                t.moved_to[num] = siblings[num].verified if num in siblings else "not found"
                if num not in siblings:
                    t.flags.append(f"criterion {c['n']} moved to ticket {num}, which this map does not have")


def _open(blockers: list) -> list[dict]:
    """The blockers not yet cleared (``cleared`` False, or None when unknown)."""
    return [b for b in blockers if b.get("cleared") is not True]


def can_start(t: Ticket) -> bool:
    return t.verified in OPENISH and not t.waiting and not t.blocker_text


def num_key(num: str) -> list:
    """Sort key that puts 11 before 104 (and A2 before A10)."""
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", num)]


# ----------------------------------------------------------------------------
# build the model
# ----------------------------------------------------------------------------


def load_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build(cfg: dict, offline: bool, export: bool) -> dict:
    redact = Redactor(default_redact_words(cfg.get("redact")))
    out_path = Path(cfg["output"])
    export_root = out_path.parent / (out_path.stem + "-files")
    sources: list[Source] = []
    tickets: list[Ticket] = []
    for sc in cfg["sources"]:
        try:
            if sc["type"] == "dir":
                s, ts = read_dir_source(sc, redact)
            elif sc["type"] == "git":
                s, ts = read_git_source(sc, export_root, redact)
                if export and not s.error:
                    export_git_tickets(sc, ts, export_root)
            elif sc["type"] == "defect-board":
                s, ts = read_defect_source(sc, redact)
            else:
                s, ts = Source(key=sc.get("key", "?"), name=sc.get("name", "?"), type=sc["type"],
                               location="", error=f"unknown source type {sc['type']!r}"), []
        except Exception as e:  # a broken source must not hide the others
            s, ts = Source(key=sc.get("key", "?"), name=sc.get("name", "?"), type=sc.get("type", "?"),
                           location=str(sc.get("path", "")), error=f"could not read: {e}"), []
        s.tickets = len(ts)
        if not s.fmt:
            s.fmt = describe_format(ts, s)
        if sc.get("note"):
            s.safety_why = (s.safety_why + ". " if s.safety_why else "") + sc["note"]
        sources.append(s)
        tickets += ts
    for t in tickets:
        for attr in ("title", "status_raw", "blocked_raw", "question", "kind", "blocker_text"):
            setattr(t, attr, redact(getattr(t, attr)))
        for c in t.criteria:
            c.update(text=redact(c["text"]), reason=redact(c["reason"]))
        if hasattr(t, "_text"):
            delattr(t, "_text")
    repo = Path(cfg["repo"])
    prs, gh_note = (None, "offline: GitHub was not checked") if offline else fetch_prs(repo, cfg.get("github"))
    verify(tickets, prs)
    for t in tickets:
        t.suggest = redact(t.suggest)
        t.flags = [redact(f) for f in t.flags]
    rc, sha = git(repo, "rev-parse", "refs/heads/main")
    rc2, osha = git(repo, "rev-parse", "refs/remotes/origin/main")
    rc3, top = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main_tree = Path(top.strip()).parent if rc3 == 0 and top.strip() else repo
    script = main_tree / "scripts" / "ticket_board.py"
    model = {
        "sources": [asdict(s) for s in sources],
        "tickets": [asdict(t) for t in tickets],
        "github_checked": prs is not None,
        "github_note": gh_note,
        "main": sha.strip()[:10] if rc == 0 else "unknown",
        "origin_main": osha.strip()[:10] if rc2 == 0 else "unknown",
        "regen": REGEN_HINT.format(script=script),
        "check": REGEN_HINT.format(script=script) + " --check",
        "board_name": cfg.get("title", "TD Builder — every ticket"),
    }
    model["files_hash"] = _hash({"s": [_src_key(s) for s in model["sources"]],
                                 "t": [_file_fields(t) for t in model["tickets"]]})
    model["full_hash"] = _hash({"files": model["files_hash"], "t": [_verify_fields(t) for t in model["tickets"]],
                                "main": model["main"]})
    return model


def _src_key(s: dict) -> dict:
    return {k: s[k] for k in ("key", "name", "type", "tickets", "safety", "skipped", "error")}


def _file_fields(t: dict) -> dict:
    return {k: t[k] for k in ("map_key", "num", "title", "status_raw", "kind", "blocked_raw",
                              "crit_done", "crit_total", "criteria", "prs", "category")}


def _verify_fields(t: dict) -> dict:
    return {k: t[k] for k in ("verified", "waiting", "stale", "flags", "suggest", "moved_to")}


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def summarize(model: dict) -> dict:
    ts = model["tickets"]
    by_status = {c: sum(1 for t in ts if t["verified"] == c) for c in CATEGORIES}
    by_map = {}
    for s in model["sources"]:
        by_map[s["key"]] = {c: sum(1 for t in ts if t["map_key"] == s["key"] and t["verified"] == c)
                            for c in CATEGORIES}
    judged = [t for t in ts if t["verified"] == "done" and t["criteria"]]
    counts = sum((crit_counts(t["criteria"]) for t in judged), Counter())
    criteria = (f"{sum(counts.values())} criteria on {len(judged)} done tickets: "
                + (crit_words(counts, CRIT_KINDS) or "none"))
    return {"maps": len(model["sources"]), "tickets": len(ts), "by_status": by_status, "by_map": by_map,
            "criteria": criteria,
            "stale": [t for t in ts if t["stale"]], "flagged": [t for t in ts if t["flags"]],
            "at_risk": [s for s in model["sources"] if s["safety"] != "safe"]}


# ----------------------------------------------------------------------------
# HTML
# ----------------------------------------------------------------------------

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1a1d21;--muted:#5b6470;--line:#e2e6ea;--hd:#eef1f4;--chip:#eaeef3;
--c-owner:#8e44ad;--c-ready:#1f7a8c;--c-open:#c0392b;--c-prog:#b8860b;--c-review:#2f6feb;--c-parked:#7a828c;--c-done:#1e8449;--warn:#c0392b}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:13px/1.45 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:1500px;margin:0 auto;padding:18px 20px 60px}
h1{font-size:20px;margin:0 0 2px} h2{font-size:15px;margin:22px 0 8px}
.sub{color:var(--muted);font-size:12px;margin:0 0 12px}
.box{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin-bottom:12px}
.box h3{margin:0 0 8px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.warnbox{border-left:4px solid var(--warn)}
.okbox{border-left:4px solid var(--c-done)}
.cmd{font:12px ui-monospace,Consolas,monospace;background:#1a1d21;color:#fff;padding:6px 10px;border-radius:6px;display:inline-block;user-select:all}
.strip{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:12px}
.pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:12px;background:var(--chip);font-size:11.5px;margin:2px 4px 2px 0;white-space:nowrap}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block}
.controls{display:flex;flex-wrap:wrap;gap:14px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:12px 0;position:sticky;top:0;z-index:5}
.controls label{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
select,input[type=search]{font:12px inherit;padding:4px 6px;border:1px solid var(--line);border-radius:6px;background:#fff}
input[type=search]{width:220px}
.chip{cursor:pointer;user-select:none;padding:3px 9px;border-radius:12px;border:1px solid var(--line);background:#fff;font-size:11.5px;color:var(--muted)}
.chip.on{background:var(--ink);color:#fff;border-color:var(--ink)}
.count{font-size:12px;color:var(--muted);margin-left:auto}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden;margin-bottom:14px}
thead th{background:var(--hd);text-align:left;font-size:10.5px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);padding:7px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
tbody td{padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
.grouphdr td{background:#f0f3f6;font-weight:600;font-size:12px}
.id{font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
.raw{color:var(--muted);font-size:11px;display:block;max-width:520px}
.st{font-size:10.5px;font-weight:600;padding:1px 7px;border-radius:10px;white-space:nowrap;color:#fff}
.flag{display:inline-block;font-size:10.5px;font-weight:600;color:var(--warn);background:#fdecea;border-radius:10px;padding:1px 7px;margin:1px 3px 1px 0}
.risk{display:inline-block;font-size:10.5px;font-weight:600;border-radius:10px;padding:1px 7px}
.risk.safe{background:#e8f5ec;color:var(--c-done)} .risk.local{background:#fcf7e3;color:#9a7d0a} .risk.lost{background:#fdecea;color:var(--warn)}
.bk{display:inline-block;font-size:11px;padding:0 6px;border-radius:9px;margin:1px 2px;background:var(--chip)}
.bk.ok{background:#e8f5ec;color:var(--c-done);text-decoration:line-through}
.bk.no{background:#fdecea;color:var(--warn)}
.pr{font-size:11px;white-space:nowrap;margin-right:4px}
.pr.merged{color:#8250df}.pr.open{color:var(--c-done)}.pr.closed{color:var(--warn)}
.muted{color:var(--muted)} code{background:#eef1f4;padding:1px 4px;border-radius:4px;font:11.5px ui-monospace,Consolas,monospace}
.matrix td,.matrix th{text-align:right} .matrix td:first-child,.matrix th:first-child{text-align:left}
.crit{margin:4px 0 0;padding:0;list-style:none;max-width:760px} .crit li{margin:2px 0;font-size:11.5px}
.ck{display:inline-block;font-size:10.5px;font-weight:600;border-radius:9px;padding:0 6px;margin-right:4px;background:var(--chip);color:var(--muted)}
.ck.not-met{background:#fdecea;color:var(--warn)} .ck.partly{background:#fcf7e3;color:#9a7d0a}
summary{cursor:pointer}
.hide{display:none} a{color:#2f6feb}
"""

COLORS = {"needs owner": "var(--c-owner)", "ready": "var(--c-ready)", "open": "var(--c-open)",
          "in progress": "var(--c-prog)", "in review": "var(--c-review)", "parked": "var(--c-parked)",
          "done": "var(--c-done)"}

JS = r"""
const M = JSON.parse(document.getElementById('data').textContent);
const CATS = M.cats, COL = M.colors;
const srcBy = Object.fromEntries(M.sources.map(s=>[s.key,s]));
const esc = t => (t==null?'':String(t)).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const md = t => esc(t).replace(/`([^`]+)`/g,'<code>$1</code>');
let state = {map:'', kind:'', q:'', off:new Set(), view:'map'};
function badge(c){return `<span class="st" style="background:${COL[c]}">${esc(c)}</span>`;}
function prLink(p){
  if(p.state==='not found') return `<span class="pr closed">#${p.n}?</span>`;
  const st = p.state==='closed' && p.landed ? 'closed, on main' : p.state;
  return `<a class="pr ${p.state}" href="${M.pr_url}${p.n}" title="${esc(p.title||'')}">#${p.n} ${esc(st)}</a>`;
}
function blockers(t){
  let h = t.blockers.map(b=>{
    const cls = b.cleared===true?'ok':(b.cleared===false?'no':'');
    const tip = b.cleared===true?'cleared':(b.exists===false?'not found':'still open');
    return `<span class="bk ${cls}" title="${tip}">${esc(b.label)}</span>`;}).join('');
  if(t.blocker_text) h += `<span class="bk no" title="in words: check by hand">${esc(t.blocker_text.slice(0,90))}</span>`;
  return h || '<span class="muted">—</span>';
}
function row(t, withMap){
  const s = srcBy[t.map_key];
  const link = s.type==='defect-board' ? s.link : M.file_prefix_ok[t.map_key] ? t.file_url : '';
  const ttl = link ? `<a href="${link}">${md(t.title)}</a>` : md(t.title);
  const crit = t.crit_total ? `${t.crit_done}/${t.crit_total}` : '<span class="muted">—</span>';
  const prs = t.pr_states.length ? t.pr_states.map(prLink).join('') :
              (t.prs.length ? t.prs.map(n=>`<a class="pr" href="${M.pr_url}${n}">#${n}</a>`).join('') : '');
  let fl = t.flags.map(f=>`<span class="flag">${esc(f)}</span>`).join('');
  if(t.stale) fl = `<span class="flag" title="should read: ${esc(t.suggest)}">file is stale</span>` + fl;
  if(s.safety==='can be lost') fl += `<span class="flag" title="${esc(s.safety_why)}">can be lost</span>`;
  const wait = t.waiting ? ' <span class="bk no" title="something it waits for is not done">blocked</span>' : '';
  const changed = t.verified!==t.category ? ` <span class="muted" title="the file says ${esc(t.category)}">(file: ${esc(t.category)})</span>` : '';
  return `<tr>${withMap?`<td class="muted">${esc(s.name)}</td>`:''}<td class="id">${esc(t.num)}</td>`+
    `<td>${ttl}<span class="raw" title="${esc(t.status_raw)}">${md(t.status_raw.slice(0,220))}${t.status_raw.length>220?'…':''}</span>${t.crit_html}</td>`+
    `<td>${esc(t.kind)}</td><td>${badge(t.verified)}${wait}${changed}</td><td>${blockers(t)}</td><td>${crit}</td><td>${prs}</td><td>${fl}</td></tr>`;
}
const HEAD = m => `<thead><tr>${m?'<th>Map</th>':''}<th>#</th><th>Title · status line in the file</th><th>Kind</th><th>Verified</th><th>Blocked by</th><th>Criteria</th><th>Pull requests</th><th>Warnings</th></tr></thead>`;
function visible(t){
  if(state.map && t.map_key!==state.map) return false;
  if(state.kind && t.kind!==state.kind) return false;
  if(state.off.has(t.verified)) return false;
  if(state.q){const q=state.q.toLowerCase(); if(!(t.title+' '+t.status_raw+' '+t.num+' '+t.kind+' '+srcBy[t.map_key].name).toLowerCase().includes(q)) return false;}
  return true;
}
const byNum = (a,b) => a.num.localeCompare(b.num, 'en', {numeric:true});
function order(a,b){return CATS.indexOf(a.verified)-CATS.indexOf(b.verified) || byNum(a,b);}
function render(){
  const rows = M.tickets.filter(visible);
  document.getElementById('count').textContent = rows.length + ' of ' + M.tickets.length + ' tickets';
  let h='';
  if(state.view==='all'){
    h = `<table>${HEAD(true)}<tbody>${rows.slice().sort((a,b)=>order(a,b)||a.map_key.localeCompare(b.map_key)).map(t=>row(t,true)).join('')}</tbody></table>`;
  } else {
    for(const s of M.sources){
      const r = rows.filter(t=>t.map_key===s.key).sort(byNum);
      if(!r.length) continue;
      const risk = s.safety!=='safe'?` <span class="risk ${s.safety==='can be lost'?'lost':'local'}">${esc(s.safety)}</span>`:'';
      h += `<h2 id="map-${esc(s.key)}">${esc(s.name)} <span class="muted">(${r.length})</span>${risk}</h2>`+
           `<p class="sub">${s.map_link?`<a href="${s.map_link}">map</a> · `:''}${md(s.location)}</p>`+
           `<table>${HEAD(false)}<tbody>${r.map(t=>row(t,false)).join('')}</tbody></table>`;
    }
  }
  document.getElementById('tables').innerHTML = h || '<p class="muted">No ticket matches the filters.</p>';
}
function setup(){
  const ms=document.getElementById('fmap'); M.sources.forEach(s=>ms.insertAdjacentHTML('beforeend',`<option value="${esc(s.key)}">${esc(s.name)}</option>`));
  const kinds=[...new Set(M.tickets.map(t=>t.kind).filter(Boolean))].sort();
  const ks=document.getElementById('fkind'); kinds.forEach(k=>ks.insertAdjacentHTML('beforeend',`<option>${esc(k)}</option>`));
  const cs=document.getElementById('chips');
  CATS.forEach(c=>{const n=M.tickets.filter(t=>t.verified===c).length;
    cs.insertAdjacentHTML('beforeend',`<span class="chip on" data-c="${c}">${c} <span class="n">${n}</span></span>`);});
  cs.querySelectorAll('.chip').forEach(el=>el.onclick=()=>{const c=el.dataset.c; if(state.off.has(c)){state.off.delete(c);el.classList.add('on');}else{state.off.add(c);el.classList.remove('on');} render();});
  ms.onchange=()=>{state.map=ms.value;render();}; ks.onchange=()=>{state.kind=ks.value;render();};
  document.getElementById('fq').oninput=e=>{state.q=e.target.value.trim();render();};
  document.getElementById('fview').onchange=e=>{state.view=e.target.value;render();};
  document.getElementById('hidedone').onclick=()=>{const el=cs.querySelector('[data-c="done"]'); el.click();};
  const age=(Date.now()-Date.parse(M.generated_iso))/3600000;
  const a=document.getElementById('age');
  a.textContent = age<1 ? 'less than an hour ago' : Math.round(age)+' hours ago';
  if(age>24){a.parentElement.classList.add('flag'); a.textContent += ' — more than a day old: regenerate';}
  render();
}
setup();
"""


def _e(t) -> str:
    return html.escape(str(t if t is not None else ""), quote=True)


def _md(t: str) -> str:
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", _e(t))


def crit_html(t: dict) -> str:
    """A done ticket's criteria that did not end as written: which, how, and why."""
    if t["verified"] != "done":
        return ""
    li = []
    for c in sorted((c for c in t["criteria"] if c["kind"] in LISTED_KINDS),
                    key=lambda c: (LISTED_KINDS.index(c["kind"]), c["n"])):
        to = "".join(f" <span class='bk'>{_e(n)}: {_e(t['moved_to'][n])}</span>" for n in c["to"])
        li.append(f"<li><span class='ck {c['kind'].replace(' ', '-')}'>{c['kind']}</span>{c['n']}. {_md(c['text'])}"
                  + (f" <span class='muted'>\u2014 {_md(c['reason'])}</span>" if c["reason"] else "") + to + "</li>")
    return f"<ul class='crit'>{''.join(li)}</ul>" if li else ""


def done_with_open_criteria(ts: list[dict], srcs: dict, count_line: str) -> str:
    """The block that answers: which criteria did the finished tickets not meet?"""
    groups: dict[str, list] = {"Not met or partly": [], "Not checked": [], "Only moved to another ticket": []}
    nobody = []
    for t in ts:
        n = crit_counts(t["criteria"])
        if t["verified"] != "done":
            continue
        unmet = n["not met"] + n["partly"]
        if unmet or n["not checked"] or (n["moved"] and not n[UNCHECKED]):
            name = ("Not met or partly" if unmet else "Not checked" if n["not checked"]
                    else "Only moved to another ticket")
            groups[name].append(((-unmet, -n["not checked"], -n["moved"], t["map_key"], num_key(t["num"])), t, n))
        elif n[UNCHECKED]:
            nobody.append((t["map_key"], num_key(t["num"]), t))
    rows = []
    for name, group in groups.items():
        if group:
            rows.append(f"<tr class='grouphdr'><td colspan='4'>{name} ({len(group)})</td></tr>")
        for _, t, n in sorted(group, key=lambda g: g[0]):
            rows.append(f"<tr><td class='muted'>{_e(srcs[t['map_key']]['name'])}</td><td class='id'>{_e(t['num'])}</td>"
                        f"<td><a href='{_e(t['file_url'])}'>{_md(t['title'])}</a></td>"
                        f"<td><details><summary>{_e(crit_words(n, LISTED_KINDS + [UNCHECKED]))}</summary>"
                        f"{t['crit_html']}</details></td></tr>")
    total = sum(map(len, groups.values()))
    out = (f"<h2>Done, with criteria still open ({total})</h2><p class='sub'>{_e(count_line)}. "
           "A dropped criterion is not open. Open a row to read the criteria and why.</p>"
           "<table><thead><tr><th>Map</th><th>#</th><th>Ticket</th><th>Criteria</th></tr></thead><tbody>"
           + ("".join(rows) or "<tr><td colspan=4 class='muted'>None.</td></tr>") + "</tbody></table>")
    if nobody:
        links = " ".join(f"<a href='{_e(t['file_url'])}' title='{_e(srcs[k]['name'])}: {_e(t['title'])}'>{_e(t['num'])}</a>"
                         for k, _, t in sorted(nobody, key=lambda x: x[:2]))
        out += (f"<details class='sub'><summary>Nobody has checked the criteria of {len(nobody)} more done "
                f"ticket{'s' if len(nobody) > 1 else ''}</summary>{links}</details>")
    return out


def render_html(model: dict, now: _dt.datetime) -> str:
    summ = summarize(model)
    ts = model["tickets"]
    srcs = {s["key"]: s for s in model["sources"]}
    for t in ts:
        t["file_url"] = file_url(t["file"]) if not t["defect"] else srcs[t["map_key"]]["link"]
        t["crit_html"] = crit_html(t)
    data = dict(model)
    data["cats"] = CATEGORIES
    data["colors"] = COLORS
    data["pr_url"] = model.get("pr_url", "")
    data["generated_iso"] = now.isoformat()
    data["file_prefix_ok"] = {s["key"]: bool(s["link"]) for s in model["sources"]}
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

    gh = ("GitHub checked: yes (every pull request a ticket names was looked up)" if model["github_checked"]
          else f"GitHub checked: <b class='flag'>no</b> — {_e(model['github_note'])}")
    main = f"<code>{_e(model['main'])}</code>"
    if model["origin_main"] not in (model["main"], "unknown"):
        main += f" (origin/main is <code>{_e(model['origin_main'])}</code>)"
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
             f"<meta name='tb-files-hash' content='{model['files_hash']}'>",
             f"<meta name='tb-full-hash' content='{model['full_hash']}'>",
             f"<meta name='tb-github' content='{'yes' if model['github_checked'] else 'no'}'>",
             f"<title>{_e(model['board_name'])}</title><style>{CSS}</style></head><body><div class='wrap'>",
             f"<h1>{_e(model['board_name'])}</h1>",
             f"<p class='sub'>Generated {_e(now.strftime('%Y-%m-%d %H:%M %z'))} (<span><span id='age'></span></span>) · "
             f"<code>main</code> at {main} · {gh}</p>",
             "<div class='box'><h3>Regenerate after changing any ticket's status</h3>"
             f"<span class='cmd'>{_e(model['regen'])}</span> &nbsp; check it is current: "
             f"<span class='cmd'>{_e(model['check'])}</span>"
             "<p class='sub' style='margin:6px 0 0'>This page is written by that script from the ticket files. "
             "Never edit it by hand: the ticket files are the source of truth. "
             "Statuses are checked against GitHub; a row whose file disagrees says <b>file is stale</b>.</p></div>"]

    # warnings
    risky = summ["at_risk"]
    warn = []
    for s in risky:
        cls = "lost" if s["safety"] == "can be lost" else "local"
        warn.append(f"<li><span class='risk {cls}'>{_e(s['safety'])}</span> <b>{_e(s['name'])}</b> "
                    f"({s['tickets']} tickets): {_md(s['safety_why'])}"
                    + (f". <i>To make it safe:</i> {_md(s['make_safe'])}" if s['make_safe'] else "") + "</li>")
    for s in model["sources"]:
        if s["error"]:
            warn.append(f"<li><span class='flag'>error</span> <b>{_e(s['name'])}</b>: {_e(s['error'])}</li>")
    stale = summ["stale"]
    parts.append("<div class='box warnbox'><h3>Warnings</h3><ul>" + "".join(warn) +
                 f"<li><b>{len(stale)}</b> ticket file(s) are stale (their status line disagrees with GitHub); "
                 f"<b>{len(summ['flagged'])}</b> ticket(s) carry other warnings. Both are listed below.</li></ul></div>")

    # totals
    head = "".join(f"<th><span class='dot' style='background:{COLORS[c]}'></span> {c}</th>" for c in CATEGORIES)
    rows = []
    for s in model["sources"]:
        bm = summ["by_map"][s["key"]]
        rows.append(f"<tr><td><a href='#map-{_e(s['key'])}'>{_e(s['name'])}</a></td>" +
                    "".join(f"<td>{bm[c] or ''}</td>" for c in CATEGORIES) + f"<td><b>{s['tickets']}</b></td></tr>")
    rows.append("<tr><td><b>All maps</b></td>" + "".join(f"<td><b>{summ['by_status'][c]}</b></td>" for c in CATEGORIES)
                + f"<td><b>{summ['tickets']}</b></td></tr>")
    parts.append(f"<h2>Totals — {summ['maps']} maps, {summ['tickets']} tickets (verified status)</h2>"
                 f"<table class='matrix'><thead><tr><th>Map</th>{head}<th>Total</th></tr></thead><tbody>{''.join(rows)}</tbody></table>")

    # decisions waiting for the owner
    owner = [t for t in ts if t["verified"] == "needs owner"
             or (t["verified"] in OPENISH and re.search(r"owner action", t["blocked_raw"], re.I))]
    li = []
    for t in sorted(owner, key=lambda t: (t["map_key"], num_key(t["num"]))):
        waiting = t["blocker_text"] or _open(t["blockers"])
        q = t["question"] or (("Waits for: " + t["blocked_raw"]) if waiting else t["status_raw"])
        li.append(f"<tr><td class='muted'>{_e(srcs[t['map_key']]['name'])}</td><td class='id'>{_e(t['num'])}</td>"
                  f"<td><a href='{_e(t['file_url'])}'>{_md(t['title'])}</a></td><td>{_md(q)}</td></tr>")
    parts.append(f"<h2>Decisions waiting for the owner ({len(owner)})</h2>"
                 "<table><thead><tr><th>Map</th><th>#</th><th>Ticket</th><th>The question</th></tr></thead><tbody>"
                 + ("".join(li) or "<tr><td colspan=4 class='muted'>None.</td></tr>") + "</tbody></table>")

    parts.append(done_with_open_criteria(ts, srcs, summ["criteria"]))

    # can start now
    starts = [t for t in ts if t["verified"] in OPENISH and not t["waiting"] and not t["blocker_text"]]
    li = []
    for t in sorted(starts, key=lambda t: (t["map_key"], num_key(t["num"]))):
        cleared = ", ".join(b["label"] for b in t["blockers"])
        li.append(f"<tr><td class='muted'>{_e(srcs[t['map_key']]['name'])}</td><td class='id'>{_e(t['num'])}</td>"
                  f"<td><a href='{_e(t['file_url'])}'>{_md(t['title'])}</a></td><td>{_e(t['kind'])}</td>"
                  f"<td class='muted'>{('cleared: ' + _e(cleared)) if cleared else 'no blocker'}</td></tr>")
    parts.append(f"<h2>Can start now ({len(starts)})</h2><p class='sub'>Ready or open, with every blocker done. "
                 "\u201cAfter ticket 12\u201d in a status line counts as a blocker. "
                 "A blocker written only in words is not counted as clear: those tickets are left out.</p>"
                 "<table><thead><tr><th>Map</th><th>#</th><th>Ticket</th><th>Kind</th><th>Blockers</th></tr></thead><tbody>"
                 + ("".join(li) or "<tr><td colspan=5 class='muted'>None.</td></tr>") + "</tbody></table>")

    # stale files
    li = []
    for t in stale:
        li.append(f"<tr><td class='muted'>{_e(srcs[t['map_key']]['name'])}</td><td class='id'>{_e(t['num'])}</td>"
                  f"<td><a href='{_e(t['file_url'])}'>{_e(t['rel'])}</a></td><td><code>{_e(t['suggest'])}</code></td></tr>")
    parts.append(f"<h2>Stale ticket files ({len(stale)})</h2><p class='sub'>The file's status line disagrees with GitHub. "
                 "The board shows the verified status; the map's own writer should change the line to the one shown.</p>"
                 "<table><thead><tr><th>Map</th><th>#</th><th>File</th><th>The line it should have</th></tr></thead><tbody>"
                 + ("".join(li) or "<tr><td colspan=4 class='muted'>None.</td></tr>") + "</tbody></table>")

    # sources
    li = []
    for s in model["sources"]:
        cls = {"safe": "safe", "local only": "local"}.get(s["safety"], "lost")
        skipped = (f"<br><span class='muted'>not tickets (no status line): {_e(', '.join(s['skipped']))}</span>"
                   if s["skipped"] else "")
        loc = f"<a href='{_e(s['link'])}'>{_md(s['location'])}</a>" if s["link"] else _md(s["location"])
        li.append(f"<tr><td><b>{_e(s['name'])}</b>{(' · <a href=' + chr(39) + _e(s['map_link']) + chr(39) + '>map</a>') if s['map_link'] else ''}</td>"
                  f"<td>{loc}{skipped}</td><td>{s['tickets']}</td><td>{_md(s['fmt'])}</td>"
                  f"<td><span class='risk {cls}'>{_e(s['safety'])}</span> {_md(s['safety_why'])}</td></tr>")
    parts.append("<h2>Where the tickets live</h2><table><thead><tr><th>Map</th><th>Location</th><th>Tickets</th>"
                 "<th>Format</th><th>Safety</th></tr></thead><tbody>" + "".join(li) + "</tbody></table>")

    # the filterable tables
    parts.append("<h2>All tickets</h2><div class='controls'>"
                 "<span><label>View</label> <select id='fview'><option value='map'>one table per map</option>"
                 "<option value='all'>everything in one table</option></select></span>"
                 "<span><label>Map</label> <select id='fmap'><option value=''>all</option></select></span>"
                 "<span><label>Kind</label> <select id='fkind'><option value=''>all</option></select></span>"
                 "<span><label>Search</label> <input type='search' id='fq' placeholder='title, status, number'></span>"
                 "<span id='chips'><label>Status</label> </span><span class='chip' id='hidedone'>hide/show done</span>"
                 "<span class='count' id='count'></span></div><div id='tables'></div>")
    parts.append(f"<script type='application/json' id='data'>{payload}</script><script>{JS}</script>")
    parts.append("</div></body></html>")
    return "\n".join(parts)


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_meta(html_text: str, name: str) -> str:
    m = re.search(r"<meta name='%s' content='([^']*)'>" % re.escape(name), html_text)
    return m.group(1) if m else ""


def print_summary(model: dict, out=None) -> None:
    out = out or sys.stdout
    s = summarize(model)
    print(f"{s['maps']} maps, {s['tickets']} tickets. GitHub checked: {'yes' if model['github_checked'] else 'no'}.", file=out)
    print("By verified status: " + ", ".join(f"{c} {n}" for c, n in s["by_status"].items()), file=out)
    print(f"{s['criteria']}.", file=out)
    print(f"Stale ticket files: {len(s['stale'])}. Tickets with other warnings: {len(s['flagged'])}.", file=out)
    for src in s["at_risk"]:
        print(f"  {src['safety']}: {src['name']} — {src['safety_why']}", file=out)


def check(cfg: dict, offline: bool) -> int:
    out_path = Path(cfg["output"])
    if not out_path.is_file():
        print(f"FAIL: {out_path} does not exist. Run: {REGEN_HINT.format(script=Path(__file__).resolve())}")
        return 1
    page = out_path.read_text(encoding="utf-8")
    model = build(cfg, offline=offline, export=False)
    problems = []
    page_mtime = out_path.stat().st_mtime
    newest = max(model["sources"], key=lambda s: s["newest"], default=None)
    if newest and newest["newest"] > page_mtime:
        problems.append(f"the page is older than a ticket file: {newest['newest_file']}")
    if read_meta(page, "tb-files-hash") != model["files_hash"]:
        problems.append("the ticket files changed since the page was generated")
    if model["github_checked"] and read_meta(page, "tb-github") == "yes" \
            and read_meta(page, "tb-full-hash") != model["full_hash"]:
        problems.append("GitHub or main changed what the page would show (a pull request merged?)")
    if read_meta(page, "tb-github") != "yes":
        problems.append("the page on disk was generated without checking GitHub")
    print_summary(model)
    if problems:
        print("FAIL: the page is not current:")
        for p in problems:
            print("  - " + p)
        print("Regenerate: " + model["regen"])
        return 1
    print("OK: the page is current.")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        description="Write one HTML board with every TD Builder ticket, checked against GitHub.",
        epilog="Regenerate after changing any ticket's status:  py -3.11 scripts/ticket_board.py\n"
               "Check the page is current (exit 1 if not):      py -3.11 scripts/ticket_board.py --check\n"
               "The page is generated: never edit it by hand.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path,
                    default=Path(os.environ.get("TD_BUILDER_TICKETS_CONFIG", DEFAULT_CONFIG)),
                    help="the JSON list of ticket sources (default: %(default)s)")
    ap.add_argument("--offline", action="store_true", help="do not ask GitHub; the page says so")
    ap.add_argument("--check", action="store_true",
                    help="do not write; exit 1 when the page is older than a ticket file or differs from what would be generated")
    ap.add_argument("--hook", action="store_true",
                    help="for a Claude Code PostToolUse hook: read the hook JSON on stdin and regenerate "
                         "only when the written file is a ticket file of a configured source; never fails")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if not args.config.is_file():
        print(f"config not found: {args.config}", file=sys.stderr)
        return 0 if args.hook else 2
    cfg = load_config(args.config)
    cfg.setdefault("pr_url", f"https://github.com/{cfg.get('github', '')}/pull/")
    if args.hook:
        try:
            payload = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            return 0
        fp = str((payload.get("tool_input") or {}).get("file_path") or "")
        if not is_ticket_path(cfg, fp):
            return 0
        # GitHub is still asked; without a network the page says so.
        try:
            model = build(cfg, offline=args.offline, export=True)
            model["pr_url"] = cfg["pr_url"]
            now = _dt.datetime.now().astimezone().replace(microsecond=0)
            write_atomic(Path(cfg["output"]), render_html(model, now))
        except Exception as e:  # a hook must never fail the edit that triggered it
            print(f"ticket board not regenerated: {e}", file=sys.stderr)
        return 0
    if args.check:
        return check(cfg, args.offline)
    model = build(cfg, offline=args.offline, export=True)
    model["pr_url"] = cfg["pr_url"]
    now = _dt.datetime.now().astimezone().replace(microsecond=0)
    write_atomic(Path(cfg["output"]), render_html(model, now))
    if not args.quiet:
        print_summary(model)
        print(f"Wrote {cfg['output']}")
    return 0


def is_ticket_path(cfg: dict, file_path: str) -> bool:
    if not file_path.lower().endswith(".md"):
        return False
    fp = os.path.normcase(os.path.abspath(file_path))
    for sc in cfg.get("sources", []):
        if sc.get("type") == "dir":
            root = os.path.normcase(os.path.abspath(sc["path"]))
            if os.path.dirname(fp) == root:
                return True
    return False


if __name__ == "__main__":
    sys.exit(main())
