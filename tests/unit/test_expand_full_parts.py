"""expand_toe_file(mode='full') answers within the budget, and never with nothing.

Before: the full lossless JSON came back inline up to 256 KB (ten times the
24 KB a session can read), and above that as a stub with no data at all. Now,
over the budget it comes in parts of whole entries (top-level fields, toc
lines, raw files, operator records, connections; a file bigger than a part in
`_chunk`s), each part says which it is and the exact next call, part 1 lists
the biggest components, and `component=` narrows the JSON to one COMP.
Joined in order, the parts are the full JSON.

Hermetic: synthetic lossless dicts through the pure view functions, plus the
real handler on the tracked knotgen.tox.dir fixture (no toeexpand needed).
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024
FIXTURE = REPO / "eval" / "agent_eval" / "fixtures" / "knotgen.tox.dir"


def _size(obj) -> int:
    return len(json.dumps(obj, default=str).encode("utf-8"))


def _lossless(n_comps=6, ops_per=30, big_file_kb=0, letter="é"):
    raw, toc, ops, conns = {}, [], [], []
    raw["proj.n"] = {"content": "COMP:base\n", "is_binary": False}
    toc.append("proj.n")
    ops.append({"path": "/proj", "family": "COMP", "type": "base", "parameters": {}})
    for c in range(n_comps):
        comp = f"proj/c{c}"
        raw[f"{comp}.n"] = {"content": "COMP:base\n", "is_binary": False}
        toc.append(f"{comp}.n")
        ops.append({"path": f"/{comp}", "family": "COMP", "type": "base", "parameters": {}})
        for k in range(ops_per):
            for ext in ("n", "parm"):
                key = f"{comp}/noise{k}.{ext}"
                raw[key] = {"content": f"{ext} " + "x" * 120 + "\n", "is_binary": False}
                toc.append(key)
            ops.append({"path": f"/{comp}/noise{k}", "family": "CHOP", "type": "noise",
                        "parameters": {"amp": k}})
            if k:
                conns.append({"source": f"/{comp}/noise{k-1}", "target": f"/{comp}/noise{k}",
                              "source_output": 0, "target_input": 0})
    if big_file_kb:
        raw["proj/c0/script1.text"] = {"content": letter * (big_file_kb * 1024), "is_binary": False}
        toc.append("proj/c0/script1.text")
    return {
        "format_version": "2.0.0", "format_layer": "lossless",
        "metadata": {"project_name": "proj", "mode": "toe"},
        "lossless_data": {"raw_files": raw, "toc_order": toc,
                          "toc_raw_lines": ["# 4 0 0 0 1"] + toc,
                          "toc_disk_paths": {k: k for k in toc}},
        "operators": ops, "connections": conns,
        "statistics": {"total_operators": len(ops)},
    }


def _join(parts):
    """Merge part payloads in order; concatenate chunked files."""
    out = {}

    def merge(dst, src):
        for k, v in src.items():
            if isinstance(v, list):
                dst.setdefault(k, []).extend(v)
            elif isinstance(v, dict) and k in ("lossless_data", "raw_files", "toc_disk_paths"):
                merge(dst.setdefault(k, {}), v)
            elif k in dst and isinstance(v, dict) and "_chunk" in v:
                dst[k]["content"] += v["content"]
                dst[k]["_chunk"] = v["_chunk"]
            else:
                dst[k] = v
    for p in parts:
        merge(out, p)
    for f in out.get("lossless_data", {}).get("raw_files", {}).values():
        f.pop("_chunk", None)
    return out


def _all_parts(data, **kw):
    first = srv._full_view(data, 1, {"toe_path": "x.toe", "mode": "full"}, **kw)
    meta = first["_part"]
    parts = [first]
    for k in range(2, meta["of"] + 1):
        parts.append(srv._full_view(data, k, {"toe_path": "x.toe", "mode": "full"}, **kw))
    return parts


def test_under_budget_is_unchanged():
    d = _lossless(n_comps=1, ops_per=3)
    assert _size(d) < BUDGET
    assert srv._full_view(d, 1, {}) is d


def test_over_budget_comes_in_parts_that_rebuild_the_whole_json():
    d = _lossless()
    assert _size(d) > 4 * BUDGET  # before: returned inline whole (under 256 KB)
    parts = _all_parts(d)
    assert len(parts) >= 4
    for i, p in enumerate(parts, 1):
        assert _size(p) < BUDGET - 1024, (i, _size(p))
        assert p["_part"]["part"] == i
    assert "part=2" in parts[0]["_part"]["next"] and "mode='full'" in parts[0]["_part"]["next"]
    assert parts[-1]["_part"]["next"] is None
    # part 1 names the biggest components, to open one with component=
    comps = [c["path"] for c in parts[0]["_part"]["components"]]
    assert "/proj/c0" in comps
    assert _join([p["data"] for p in parts]) == d


def test_a_file_bigger_than_a_part_comes_in_chunks():
    d = _lossless(n_comps=1, ops_per=2, big_file_kb=40)  # non-ASCII: escapes x6
    parts = _all_parts(d)
    for p in parts:
        assert _size(p) < BUDGET - 1024
    chunks = [p["data"]["lossless_data"]["raw_files"]["proj/c0/script1.text"]["_chunk"]
              for p in parts
              if "proj/c0/script1.text" in p["data"].get("lossless_data", {}).get("raw_files", {})]
    assert len(chunks) > 1 and chunks[-1][0] == chunks[-1][1]
    assert _join([p["data"] for p in parts]) == d


def test_every_piece_of_a_long_script_is_in_an_answer():
    """Ticket 252: five pieces of plain letters fit into one part, and the last one took the
    place of the others: 11 % of a script of 900 lines arrived. Letters that take six bytes
    each, as in the test above, hid it: only one such piece fits."""
    name = "proj/c0/script1.text"
    d = _lossless(n_comps=1, ops_per=2, big_file_kb=60, letter="x")
    script = "".join(f"line {i}\n" for i in range(9000))
    d["lossless_data"]["raw_files"][name]["content"] = script
    parts = _all_parts(d)
    for p in parts:
        assert _size(p) < BUDGET - 1024
    held = [p["data"]["lossless_data"]["raw_files"][name] for p in parts
            if name in p["data"].get("lossless_data", {}).get("raw_files", {})]
    assert "".join(h["content"] for h in held) == script
    assert [h["_chunk"] for h in held] == [[i, len(held)] for i in range(1, len(held) + 1)], (
        "one piece in each part, counted without a gap")
    assert _join([p["data"] for p in parts]) == d
    # A part is filled: the pieces that share one count as one.
    assert len(parts) <= _size(d) // (BUDGET * 3 // 4) + 2
    note = parts[0]["_part"]["note"]
    assert "`_chunk`: [2, 5]" in note and "second of five" in note


def test_a_long_script_comes_whole_through_the_tool(tmp_path):
    folder = tmp_path / "s.tox.dir"
    (folder / "s").mkdir(parents=True)
    script = "".join(f"value_{i:04d} = {i}  # plain letters\n" for i in range(900))
    (folder / "s.n").write_bytes(b"COMP:base\nend\n")
    (folder / "s" / "code.n").write_bytes(b"DAT:text\nend\n")
    (folder / "s" / "code.text").write_bytes(script.encode())
    (tmp_path / "s.tox.toc").write_bytes(b"# 4 0 0 0 1\ns.n\ns/code.n\ns/code.text\n")
    got, part, of = "", 1, 1
    while part <= of:
        answer = json.loads(asyncio.run(srv.call_tool("expand_toe_file", {
            "toe_path": str(folder), "mode": "full", "part": part}))[0].text)
        of, part = answer["_part"]["of"], part + 1
        files = answer["data"].get("lossless_data", {}).get("raw_files", {})
        got += files.get("s/code.text", {}).get("content", "")
    assert got == script


def test_part_out_of_range_is_an_error_naming_the_count():
    out = srv._full_view(_lossless(), 99, {"toe_path": "x.toe"})
    assert out.startswith("ERROR") and "part 99" in out and " of " in out


def test_component_narrows_to_one_comp():
    d = srv._scope_lossless(_lossless(), "/proj/c2")
    assert d["component"] == "/proj/c2"
    files = d["lossless_data"]["raw_files"]
    assert "proj/c2.n" in files and all(k == "proj/c2.n" or k.startswith("proj/c2/")
                                        for k in files)
    assert {o["path"] for o in d["operators"]} == {"/proj/c2"} | {
        f"/proj/c2/noise{k}" for k in range(30)}
    assert len(d["connections"]) == 29
    assert srv._scope_lossless(_lossless(), "/proj/nope") is None


def test_handler_pages_the_fixture_and_scopes_a_component(monkeypatch):
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 6 * 1024)

    def call(args):
        return json.loads(asyncio.run(srv.call_tool("expand_toe_file", args))[0].text)

    first = call({"toe_path": str(FIXTURE), "mode": "full"})
    assert first["ok"] is True and first["_part"]["of"] >= 2
    nxt = first["_part"]["next"]
    assert "part=2" in nxt
    second = call({"toe_path": str(FIXTURE), "mode": "full", "part": 2})
    assert second["_part"]["part"] == 2 and second["data"]
    scoped = call({"toe_path": str(FIXTURE), "mode": "full", "component": "/knotgen"})
    assert scoped["ok"] is True
    bad = call({"toe_path": str(FIXTURE), "mode": "full", "component": "/nope"})
    assert bad["ok"] is False and "component_tree" in bad["error"]["hint"]


def test_part_and_component_are_in_the_schema():
    tools = {t.name: t for t in asyncio.run(srv.list_tools())}
    props = tools["expand_toe_file"].inputSchema["properties"]
    assert "part" in props and "component" in props
