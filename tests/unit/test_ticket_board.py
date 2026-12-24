"""scripts/ticket_board.py: parse ticket files, check them against pull requests, write one page.

Every test works in pytest's temporary folders with made-up tickets and a
made-up pull-request table: nothing here calls GitHub or reads a real map.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import ticket_board as TB  # noqa: E402

BOLD_TICKET = """# 07 — Undo step for every live edit

**What to build:** something.

**Blocked by:** Pull request 106 merged (it changes the same files). Ticket 03 first.

**Status:** in review (pull request 120, open, not merged)

**Kind:** Verify, then fix

## Acceptance criteria

- [x] one
- [ ] two
- [X] three
"""

PLAIN_TICKET = """# Data-ceiling audit

Type: research
Status: **resolved** (at charting, 2026-07-18)
Blocked by: 01, 03 (resolved 2026-07-17 — fresh chip)
"""

WAITS_TICKET = """# Nested script results

Kind: fix (cause known)
Status: fixed, [PR 55](https://github.com/o/r/pull/55) open, checked live 16 Dec
Waits for: nothing
"""


def _prs(**states):
    out = {}
    for key, st in states.items():
        n = int(key[1:])
        out[n] = {"n": n, "state": st, "merged_at": "2026-12-19" if st == "merged" else "",
                  "closed_at": "", "landed": False, "title": ""}
    return out


# --------------------------------------------------------------------- parsing

def test_bold_format_fields():
    t = TB.parse_ticket_text(BOLD_TICKET, "07-undo.md", "m", "x")
    assert t.num == "07"
    assert t.title == "Undo step for every live edit"
    assert t.kind == "verify, then fix"
    assert (t.crit_done, t.crit_total) == (2, 3)
    assert t.prs == [120]
    assert t.category == "in review"
    assert {"kind": "pr", "ref": 106} in t.blockers
    assert {"kind": "ticket", "ref": "03"} in t.blockers
    assert t.status_prefix.startswith("**Status:**")


def test_plain_format_and_parenthetical_blocker_text():
    t = TB.parse_ticket_text(PLAIN_TICKET, "05-audit.md", "m", "x")
    assert t.category == "done"
    assert t.kind == "research"
    assert [b["ref"] for b in t.blockers] == ["01", "03"]   # not the 07/17 of the date
    assert t.blocker_text == ""


def test_waits_for_is_a_blocker_line_and_nothing_means_none():
    t = TB.parse_ticket_text(WAITS_TICKET, "01-nested.md", "m", "x")
    assert t.blockers == [] and t.blocker_text == ""
    assert t.category == "in review" and t.prs == [55]


def test_file_without_status_is_not_a_ticket():
    assert TB.parse_ticket_text("# A proposal\n\nJust prose.\n", "22-proposal.md", "m", "x") is None


@pytest.mark.parametrize("raw,refs,text", [
    ("None — can start immediately", [], ""),
    ("—", [], ""),
    ("— (Part B needs nothing)", [], ""),
    ("(none — was: 12 merged)", [], ""),
    ("[15](15-plane.md) only", ["15"], ""),
    ("The guidance-shape choice (ticket 31); pull request 114 merged", [114, "31"], ""),
    ("04, 05, 23 (TD upgrade gate)", ["04", "05", "23"], ""),
    ("runs AFTER the TD upgrade gate t23", ["23"], ""),
    ("A model-run budget you approve.", [], "A model-run budget you approve."),
    # three-digit numbers, and every number of a list
    ("ticket 104 (`param_values.py` is made there)", ["104"], ""),
    ("tickets 107 and 108; ticket 113 for where the text goes", ["107", "108", "113"], ""),
    ("tickets 87, 84, 88 and 97 in the same files; nothing in behaviour", ["84", "87", "88", "97"], ""),
    ("tickets 9, 10, and 104", ["09", "10", "104"], ""),
    ("104, 105", ["104", "105"], ""),
    ("104, 105 (the same files)", ["104", "105"], ""),
    ("[104](104-steps.md) only", ["104"], ""),
    ("runs after t104", ["104"], ""),
    ("part A: None. Part B: tickets 104 and 105", ["104", "105"], ""),
    ("ticket 104, 23 December 2026", ["104"], ""),        # not ticket 23
    ("ticket 104, 5 March", ["104"], ""),
    ("ticket 12 may change the same file", ["12"], ""),
    ("ticket 1040", [], "ticket 1040"),                   # longer than a ticket number
])
def test_blocker_parsing(raw, refs, text):
    blockers, left = TB.parse_blockers(raw)
    assert sorted(str(b["ref"]) for b in blockers) == sorted(str(r) for r in refs)
    assert left == text


def test_pr_detection_ignores_board_row_ids():
    assert TB.find_prs("PR7 DECIDED (widen the glob)") == []
    assert TB.find_prs("PR #48 MERGED, [PR 55](https://x/pull/55)") == [48, 55]


def test_pr_detection_does_not_read_a_commit_as_a_number():
    assert TB.find_prs("merged (pull request 153, 839c8349; one registry)") == [153]
    assert TB.find_prs("merged (pull request 160, 99393360; both notes)") == [160]
    assert TB.find_prs("merged (pull requests 157, 999a1c74, and 159, 19308de0: compiled)") == [157, 159]
    assert TB.find_prs("pull requests 137, 141 and 146") == [137, 141, 146]


@pytest.mark.parametrize("status,cat", [
    ("ready-for-agent", "ready"),
    ("needs-triage", "needs owner"),
    ("ready-for-human", "needs owner"),
    ("open — deferred by owner 2026-07-18", "parked"),
    ("set aside, 16 Dec 2026.", "parked"),
    ("claimed (2026-09-27)", "in progress"),
    ("checking half done 2026-12-19", "in progress"),
    ("done: merged 2026-12-19 (was: in review)", "done"),
    ("open", "open"),
    # the owner's
    ("needs-owner: asked 2026-12-23 (one builder; or leave it)", "needs owner"),
    ("**needs owner**: a model run", "needs owner"),
    ("open: asked of the owner 2026-12-23", "needs owner"),
    ("open: not yet asked of the owner", "open"),
    # a decision the owner has made is not a question any more
    ("done 2026-12-23: half merged; the owner decided no line for it", "done"),
    ("done: asked of the owner, who said no", "done"),
    ("ready-for-agent after tickets 84 and 88: the owner decided the way", "ready"),
    ("open \u2014 owner decide", "needs owner"),
    # blocked is not work in progress
    ("blocked: after 104", "open"),
    ("blocked: after ticket 84, which is in review", "open"),
    ("open: blocked, after ticket 104", "open"),
    ("blocked, deferred by owner 2026-07-18", "parked"),
])
def test_classify(status, cat):
    assert TB.classify(status, has_pr=False) == cat


def test_owner_question_takes_the_last_one():
    text = ("# 15 — x\n\n**Status:** needs-triage\n\n## The question for the owner\n\nOld question?\n\n"
            "## Answer\n\nyes\n\n**Question for the owner:** should it put the file back? Yes: it does.\n")
    t = TB.parse_ticket_text(text, "15-x.md", "m", "x")
    assert t.question == "should it put the file back?"


# ---------------------------------------------------------------- verification

def test_in_review_with_merged_pr_is_stale_and_done():
    t = TB.parse_ticket_text(BOLD_TICKET, "07-undo.md", "m", "x")
    TB.verify([t], _prs(p120="merged", p106="merged"))
    assert t.verified == "done" and t.stale
    assert t.suggest.startswith("**Status:** done: pull request 120 merged 2026-12-19 (was:")
    assert "done, but 1 with no check yet" in t.flags


def test_done_with_open_pr_is_flagged():
    text = "# 01 — x\n\nStatus: done, PR 69 merged\n"
    t = TB.parse_ticket_text(text, "01-x.md", "m", "x")
    TB.verify([t], _prs(p69="open"))
    assert t.verified == "in review" and t.stale
    assert any("still open" in f for f in t.flags)


def test_done_that_still_says_pr_open_gets_a_rewritten_line():
    text = "# 14 — x\n\nStatus: done, [PR 69](https://x/pull/69) open; re-sync later\n"
    t = TB.parse_ticket_text(text, "14-x.md", "m", "x")
    TB.verify([t], _prs(p69="merged"))
    assert t.verified == "done" and t.stale
    assert t.suggest == "Status: done, [PR 69](https://x/pull/69) merged 2026-12-19; re-sync later"


def test_partial_status_stays_in_progress():
    text = "# 17 — x\n\n**Status:** offline half in review (pull request 116, open, not merged); live half later\n"
    t = TB.parse_ticket_text(text, "17-x.md", "m", "x")
    TB.verify([t], _prs(p116="merged"))
    assert t.verified == "in progress" and t.stale
    assert "offline half done (pull request 116 merged 2026-12-19)" in t.suggest


def test_blockers_cleared_and_can_start():
    a = TB.parse_ticket_text("# 03 — a\n\nStatus: done\n", "03-a.md", "m", "x")
    b = TB.parse_ticket_text("# 06 — b\n\nStatus: ready-for-agent\nBlocked by: 03\n", "06-b.md", "m", "x")
    c = TB.parse_ticket_text("# 08 — c\n\nStatus: open\nBlocked by: 06\n", "08-c.md", "m", "x")
    d = TB.parse_ticket_text("# 09 — d\n\nStatus: open\nBlocked by: OWNER ACTION — upgrade\n", "09-d.md", "m", "x")
    TB.verify([a, b, c, d], None)
    assert b.blockers[0]["cleared"] is True and TB.can_start(b)
    assert c.blockers[0]["cleared"] is False and not TB.can_start(c)
    assert not TB.can_start(d)


def _ticket(num, status, blocked=""):
    text = f"# {num} \u2014 t\n\n**Status:** {status}\n" + (f"\n**Blocked by:** {blocked}\n" if blocked else "")
    return TB.parse_ticket_text(text, f"{num}-t.md", "m", "x")


def test_a_three_digit_blocker_is_that_ticket_and_no_other():
    # 10 and 04 are done: reading "104" as either would clear the blocker
    done = [_ticket("10", "done"), _ticket("04", "done")]
    waits, steps = _ticket("105", "open", "ticket 104"), _ticket("104", "open")
    TB.verify([*done, waits, steps], None)
    assert [(b["label"], b["exists"], b["cleared"]) for b in waits.blockers] == [("104", True, False)]
    assert waits.waiting and not TB.can_start(waits)
    assert not steps.waiting and TB.can_start(steps)


def test_ready_after_other_tickets_is_ready_only_when_they_are_done():
    def run(state_88):
        ts = [_ticket("84", "done"), _ticket("88", state_88),
              _ticket("97", "ready-for-agent: one session, after its tickets 84 and 88", "None. Same files."),
              _ticket("98", "ready-for-agent", "84, 88")]
        TB.verify(ts, None)
        return ts[2:]
    for t in run("in progress"):
        assert t.category == "ready" and t.verified == "open" and t.waiting and not TB.can_start(t)
    for t in run("done"):
        assert t.verified == "ready" and not t.waiting and TB.can_start(t)


def test_a_status_line_names_blockers_only_while_the_ticket_is_open():
    assert [b["ref"] for b in _ticket("01", "open: waits for tickets 112 and 116").blockers] == ["112", "116"]
    assert [b["ref"] for b in _ticket("01", "blocked, after ticket 107 (part B)", "ticket 107").blockers] == ["107"]
    assert _ticket("01", "done: merged after ticket 84").blockers == []
    assert _ticket("01", "in progress: carried on after ticket 84").blockers == []
    assert _ticket("01", "open (was: open, after ticket 84)").blockers == []


def test_blocked_without_a_number_cannot_start():
    t = _ticket("07", "blocked: until the next release is out")
    TB.verify([t], None)
    assert t.verified == "open" and t.waiting and not TB.can_start(t)


def test_blocked_by_finished_tickets_only_is_flagged():
    a, b = _ticket("104", "done"), _ticket("105", "open: blocked, after ticket 104", "ticket 104")
    TB.verify([a, b], None)
    assert not b.waiting and TB.can_start(b)
    assert b.flags == ["says blocked, but everything it waits for is done"]


def test_open_with_every_box_ticked_is_flagged():
    text = "# 02 — x\n\nStatus: open\n\n## Acceptance criteria\n\n- [x] a\n- [x] b\n"
    t = TB.parse_ticket_text(text, "02-x.md", "m", "x")
    TB.verify([t], None)
    assert any("all 2 criteria ticked" in f for f in t.flags)


def test_offline_leaves_pull_requests_unchecked():
    t = TB.parse_ticket_text(BOLD_TICKET, "07-undo.md", "m", "x")
    TB.verify([t], None)
    assert t.verified == "in review" and not t.stale and t.pr_states == []


# ---------------------------------------------------------------- criteria

def _done(num, *lines, status="done: merged"):
    text = f"# {num} \u2014 t\n\n**Status:** {status}\n\n## Acceptance criteria\n\n" + "\n".join(lines) + "\n"
    return TB.parse_ticket_text(text, f"{num}-t.md", "m", "x")


@pytest.mark.parametrize("line,kind,text,reason", [
    ("- [x] Works", "met", "Works", ""),
    ("- [ ] Works", "no check yet", "Works", ""),
    ("- [ ] Works \u2014 **partly:** no replay run", "partly", "Works", "no replay run"),
    ("- [ ] Works \u2014 **not met:** `foo` is missing", "not met", "Works", "`foo` is missing"),
    ("- [ ] Works \u2014 **moved:** ticket 119 (the `td_convert` half)", "moved", "Works", "ticket 119 (the `td_convert` half)"),
    ("- [ ] Works \u2014 **dropped:** the owner ruled it out", "dropped", "Works", "the owner ruled it out"),
    ("- [ ] Works \u2014 **not checked:** needs a live run", "not checked", "Works", "needs a live run"),
    # near misses: a dash or bold text of the criterion itself is not a result
    ("- [ ] Fast \u2014 **under 1 s** \u2014 **partly:** 1.2 s", "partly", "Fast \u2014 **under 1 s**", "1.2 s"),
    ("- [ ] Fast \u2014 **always:** under 1 s", "no check yet", "Fast \u2014 **always:** under 1 s", ""),
    ("- [ ] The board reads ` \u2014 **moved:** ticket 9`", "no check yet",
     "The board reads ` \u2014 **moved:** ticket 9`", ""),
])
def test_a_criterion_line_says_how_it_ended(line, kind, text, reason):
    c, = _done("01", line).criteria
    assert (c["kind"], c["text"], c["reason"]) == (kind, text, reason)


def test_criteria_are_counted_by_result_and_dropped_is_not_open():
    t = _done("12", "- [x] a", "- [ ] b \u2014 **partly:** x", "- [ ] c \u2014 **not met:** x",
              "- [ ] d \u2014 **not met:** x", "- [ ] e \u2014 **moved:** ticket 119 (x)", "- [ ] f \u2014 **dropped:** x",
              "- [ ] g \u2014 **not checked:** x", "- [ ] h")
    TB.verify([t, _ticket("119", "open"), _ticket("11", "done")], None)
    assert (t.crit_done, t.crit_total) == (1, 8)
    assert t.flags == ["done, but 2 not met, 1 partly, 1 not checked, 1 with no check yet, 1 moved to 119"]
    assert t.moved_to == {"119": "open"}

    only_dropped = _done("13", "- [x] a", "- [ ] b \u2014 **dropped:** x")
    TB.verify([only_dropped], None)
    assert only_dropped.flags == []


def test_moved_criteria_name_their_ticket_and_its_state():
    t = _done("12", "- [ ] a \u2014 **moved:** ticket 104 (menu values)", "- [ ] b \u2014 **moved:** tickets 9 and 104")
    TB.verify([t, _ticket("104", "ready-for-agent after ticket 9"), _ticket("09", "in progress")], None)
    assert t.moved_to == {"104": "open", "09": "in progress"}
    assert t.flags == ["done, but 2 moved to 104 and 09"]

    lost = _done("14", "- [ ] a \u2014 **moved:** ticket 999 (x)", "- [ ] b \u2014 **moved:** later")
    TB.verify([lost], None)
    assert lost.moved_to == {"999": "not found"}
    assert "criterion 1 moved to ticket 999, which this map does not have" in lost.flags
    assert "criterion 2 says moved but names no ticket" in lost.flags


def test_two_results_on_one_line_take_the_last_and_are_flagged():
    t = _done("12", "- [ ] a \u2014 **partly:** half \u2014 **moved:** ticket 03 (the rest)")
    TB.verify([t, _ticket("03", "open")], None)
    c, = t.criteria
    assert (c["kind"], c["text"], c["reason"]) == ("moved", "a", "ticket 03 (the rest)")
    assert "criterion 1 has 2 results, the last one counts: moved" in t.flags


def test_a_ticked_line_with_a_result_is_flagged_and_stays_met():
    t = _done("12", "- [x] a", "- [x] b \u2014 **partly:** half")
    TB.verify([t], None)
    assert [c["kind"] for c in t.criteria] == ["met", "met"]
    assert t.flags == ["criterion 2 is ticked but says partly"]


def test_an_open_ticket_keeps_its_plain_fraction():
    t = _done("12", "- [x] a", "- [ ] b", "- [ ] c \u2014 **not met:** x", status="in progress")
    TB.verify([t], None)
    assert (t.crit_done, t.crit_total) == (1, 3) and t.flags == []


# ------------------------------------------------------------- defect board

def test_defect_board_array_is_read(tmp_path):
    page = tmp_path / "board.html"
    page.write_text('<script>\nconst D = [\n/* c */\n{id:"A1",src:"x",title:"T `a`",sev:"major",'
                    'status:"FIXED-ON-MAIN",plan:"PR #49 MERGED",refs:["a:1"]},\n'
                    '{id:"B2",title:"Ask",sev:"minor",status:"OWNER-DECIDE",plan:"",},\n];\n</script>',
                    encoding="utf-8")
    items = TB.read_defect_board(page, "defects", TB.Redactor())
    assert [i.num for i in items] == ["A1", "B2"]
    assert items[0].category == "done" and items[0].prs == [49]
    assert items[1].category == "needs owner" and items[1].question == "Ask"


# ------------------------------------------------------------------ privacy

def test_redactor_removes_name_email_address():
    r = TB.Redactor(["Kestrel"])
    out = r("Kestrel said yes; mail a.b@example.com; bridge at 10.0.0.5:9981; key sk-abcdefghijklmnop")
    assert "Kestrel" not in out and "@" not in out and "10.0.0.5" not in out and "sk-abc" not in out
    assert out.startswith("the owner said yes")


# ---------------------------------------------------------------- asking git

def test_git_is_started_only_for_a_folder_in_a_repository(tmp_path, monkeypatch):
    """Outside one it can only say that there is none, and starting it costs more than the
    rest of a test board's page (ticket 178)."""
    asked = []
    monkeypatch.setattr(TB, "_run", lambda args, **_kw: asked.append(args) or (0, "main\n"))
    outside, inside = tmp_path / "outside", tmp_path / "repo" / "a" / "b"
    outside.mkdir()
    inside.mkdir(parents=True)
    assert TB.git(outside, "rev-parse", "HEAD") == (128, "") and asked == []
    (tmp_path / "repo" / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")  # a worktree's
    assert TB.git(inside, "rev-parse", "HEAD") == (0, "main\n")
    assert TB.git(str(tmp_path / "repo"), "status") == (0, "main\n")
    assert asked == [["git", "-C", str(inside), "rev-parse", "HEAD"],
                     ["git", "-C", str(tmp_path / "repo"), "status"]]


# ------------------------------------------------------------ end to end

def _config(tmp_path: Path) -> Path:
    issues = tmp_path / "map" / "issues"
    issues.mkdir(parents=True)
    (issues / "01-a.md").write_text("# 01 — First\n\n**Status:** done\n\n## Acceptance criteria\n\n- [x] a\n",
                                    encoding="utf-8")
    (issues / "02-b.md").write_text("# 02 — Second\n\n**Status:** needs-triage\n\n## The question for the owner\n\n"
                                    "Ship it?\n\n**Blocked by:** 01\n", encoding="utf-8")
    (issues / "README.md").write_text("# index\n", encoding="utf-8")
    cfg = {"output": str(tmp_path / "out" / "board.html"), "repo": str(tmp_path), "github": "o/r",
           "sources": [{"key": "m", "name": "Test map", "type": "dir", "path": str(issues)}]}
    p = tmp_path / "sources.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return p


def test_generate_then_check(tmp_path, capsys):
    cfg = _config(tmp_path)
    assert TB.main(["--config", str(cfg), "--offline"]) == 0
    page = (tmp_path / "out" / "board.html").read_text(encoding="utf-8")
    # one self-contained file: no external script, style, font or image
    assert "<script src" not in page and "<link" not in page and "@import" not in page
    assert "http://" not in page.replace("http://www.w3.org", "")
    assert "Ship it?" in page and "Decisions waiting for the owner (1)" in page
    assert "GitHub checked: <b class='flag'>no</b>" in page
    assert "ticket_board.py" in page                      # the regenerate command is printed
    out = capsys.readouterr().out
    assert "1 maps, 2 tickets" in out

    # --check: the page was generated offline, so it is not counted as current
    assert TB.main(["--config", str(cfg), "--check", "--offline"]) == 1
    assert "without checking GitHub" in capsys.readouterr().out


def test_page_shows_blocked_and_orders_by_number(tmp_path):
    cfg = _config(tmp_path)
    issues = tmp_path / "map" / "issues"
    for name, status in (("11-c", "open"), ("104-d", "ready-for-agent"), ("105-e", "blocked: after ticket 104"),
                         ("12-f", "needs-owner: which of the two?"), ("106-g", "needs-owner: and here?")):
        (issues / f"{name}.md").write_text(f"# {name[:-2]} \u2014 T{name}\n\n**Status:** {status}\n", encoding="utf-8")
    assert TB.main(["--config", str(cfg), "--offline", "--quiet"]) == 0
    page = (tmp_path / "out" / "board.html").read_text(encoding="utf-8")
    data = json.loads(page.split("<script type='application/json' id='data'>")[1].split("</script>")[0])
    assert {t["num"]: t["waiting"] for t in data["tickets"]}["105"] is True
    assert sum(t["waiting"] for t in data["tickets"]) == 1
    owner, rest = page.split("Decisions waiting for the owner (3)")[1].split("Can start now (2)")
    start = rest.split("Stale ticket files")[0]
    assert owner.index("T12-f") < owner.index("T106-g")
    assert start.index("T11-c") < start.index("T104-d") and "T105-e" not in start


def test_page_lists_the_open_criteria_of_done_tickets(tmp_path):
    cfg = _config(tmp_path)
    issues = tmp_path / "map" / "issues"

    def write(num, status, *lines):
        (issues / f"{num}-t.md").write_text(f"# {num} \u2014 T{num}\n\n**Status:** {status}\n\n## Acceptance criteria\n\n"
                                            + "\n".join(lines) + "\n", encoding="utf-8")
    write("20", "done", "- [ ] Moved one \u2014 **moved:** ticket 104 (later)", "- [ ] x \u2014 **dropped:** y")
    write("21", "done", "- [ ] Unclear one \u2014 **not checked:** needs a live run")
    write("22", "done", "- [ ] Half one \u2014 **partly:** <b>half</b> of `it`")
    write("23", "done", "- [ ] Bad one \u2014 **not met:** gone", "- [ ] Bad two \u2014 **partly:** half", "- [x] fine")
    write("24", "done", "- [ ] Nobody looked")
    write("25", "done", "- [ ] z \u2014 **dropped:** y")
    write("104", "open", "- [ ] Not begun", "- [ ] Known gap \u2014 **not met:** gone")
    assert TB.main(["--config", str(cfg), "--offline", "--quiet"]) == 0
    page = (tmp_path / "out" / "board.html").read_text(encoding="utf-8")
    block = page.split("<h2>Done, with criteria still open")[1].split("<h2>Can start now")[0]
    # most not met or partly first, then not checked, then those that only moved
    order = [block.index(x) for x in ("Not met or partly (2)", "T23", "T22", "Not checked (1)", "T21",
                                      "Only moved to another ticket (1)", "T20", "Nobody has checked", ">24<")]
    assert order == sorted(order)
    assert "T25" not in block and "T104" not in block
    assert ("10 criteria on 7 done tickets: 2 met, 1 not met, 2 partly, 1 not checked, 1 with no check yet, "
            "1 moved, 2 dropped") in block
    assert "Bad one" in block and "gone" in block and "&lt;b&gt;half&lt;/b&gt; of <code>it</code>" in block
    assert "104: open" in block

    cards = {t["num"]: t for t in json.loads(
        page.split("<script type='application/json' id='data'>")[1].split("</script>")[0])["tickets"]}
    assert "Bad one" in cards["23"]["crit_html"] and "Bad two" in cards["23"]["crit_html"]
    assert "fine" not in cards["23"]["crit_html"]
    assert cards["24"]["crit_html"] == cards["104"]["crit_html"] == cards["25"]["crit_html"] == ""


def test_check_notices_a_changed_result(tmp_path, monkeypatch):
    t = _done("12", "- [ ] a \u2014 **partly:** half")
    u = _done("12", "- [ ] a \u2014 **not met:** half")
    from dataclasses import asdict
    assert TB._hash(TB._file_fields(asdict(t))) != TB._hash(TB._file_fields(asdict(u)))


def test_names_in_criteria_are_redacted(tmp_path, monkeypatch):
    monkeypatch.setenv("USERNAME", "Zebediah")
    cfg = _config(tmp_path)
    (tmp_path / "map" / "issues" / "30-t.md").write_text(
        "# 30 \u2014 T\n\n**Status:** done\n\n## Acceptance criteria\n\n"
        "- [ ] Zebediah agrees \u2014 **not met:** Zebediah was away\n", encoding="utf-8")
    assert TB.main(["--config", str(cfg), "--offline", "--quiet"]) == 0
    page = (tmp_path / "out" / "board.html").read_text(encoding="utf-8")
    assert "Zebediah" not in page and "agrees" in page and "was away" in page


def test_check_fails_when_a_ticket_changes(tmp_path, capsys, monkeypatch):
    cfg = _config(tmp_path)
    assert TB.main(["--config", str(cfg), "--offline"]) == 0
    page = tmp_path / "out" / "board.html"
    # pretend the page was made with GitHub checked, so only the file checks can fail
    page.write_text(page.read_text(encoding="utf-8").replace("name='tb-github' content='no'",
                                                             "name='tb-github' content='yes'"), encoding="utf-8")
    assert TB.main(["--config", str(cfg), "--check", "--offline"]) == 0
    ticket = tmp_path / "map" / "issues" / "02-b.md"
    ticket.write_text(ticket.read_text(encoding="utf-8").replace("needs-triage", "done"), encoding="utf-8")
    future = time.time() + 60
    os.utime(ticket, (future, future))
    capsys.readouterr()
    assert TB.main(["--config", str(cfg), "--check", "--offline"]) == 1
    out = capsys.readouterr().out
    assert "older than a ticket file" in out and "ticket files changed" in out


def test_hook_only_runs_for_ticket_files(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    import io
    out = tmp_path / "out" / "board.html"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": str(tmp_path / "x.py")}})))
    assert TB.main(["--config", str(cfg), "--hook"]) == 0
    assert not out.exists()
    ticket = tmp_path / "map" / "issues" / "01-a.md"
    calls = []
    monkeypatch.setattr(TB, "fetch_prs", lambda repo, slug: (calls.append(slug), (None, "no network in tests"))[1])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": str(ticket)}})))
    assert TB.main(["--config", str(cfg), "--hook"]) == 0
    assert out.exists() and calls == ["o/r"]
    assert "no network in tests" in out.read_text(encoding="utf-8")

    # a broken ticket folder must not make the hook fail the edit
    monkeypatch.setattr(TB, "build", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": str(ticket)}})))
    assert TB.main(["--config", str(cfg), "--hook"]) == 0
