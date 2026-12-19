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
])
def test_blocker_parsing(raw, refs, text):
    blockers, left = TB.parse_blockers(raw)
    assert sorted(str(b["ref"]) for b in blockers) == sorted(str(r) for r in refs)
    assert left == text


def test_pr_detection_ignores_board_row_ids():
    assert TB.find_prs("PR7 DECIDED (widen the glob)") == []
    assert TB.find_prs("PR #48 MERGED, [PR 55](https://x/pull/55)") == [48, 55]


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
    assert any("criteria unticked" in f for f in t.flags)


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


def test_open_with_every_box_ticked_is_flagged():
    text = "# 02 — x\n\nStatus: open\n\n## Acceptance criteria\n\n- [x] a\n- [x] b\n"
    t = TB.parse_ticket_text(text, "02-x.md", "m", "x")
    TB.verify([t], None)
    assert any("all 2 criteria ticked" in f for f in t.flags)


def test_offline_leaves_pull_requests_unchecked():
    t = TB.parse_ticket_text(BOLD_TICKET, "07-undo.md", "m", "x")
    TB.verify([t], None)
    assert t.verified == "in review" and not t.stale and t.pr_states == []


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
