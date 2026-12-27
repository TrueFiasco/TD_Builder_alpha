"""Output budget for ``hybrid_search`` (W4b, audit cluster C3).

``hybrid_search`` returns ranked hits, and the handler enriches each hit with the
operator's full ``wiki_parameters`` — for a heavy op across several results that
balloons the envelope past the model's context window. (``expand_toe_file`` and the KB
lookups are paged instead, in mcp_server.)

These are *pure* helpers (no MCP / KB / TD imports) so they unit-test in isolation in
the PR CI lane. When output is over budget they replace the flood with an explicit,
non-silent signal — the same "never a silent truncation, always report the omitted
count" rule as ``_collapse_seq_params`` in mcp_server.py.

The cap is env-tunable. Since ticket 324 it is the 24 KB at which a client cuts an
answer: the default answer of ``hybrid_search`` is the short form (``search_answer``),
which stays under it, and the long form (``compact=false``) loses the records of its
last hits first. The truncation signal always lives in a **non-error** field so the
agent-eval scorer's ``_envelope_ok`` keeps treating a truncated-but-valid result as
success.
"""
import copy
import json
import os

import search_answer  # pure too: the short form of an answer


def _cap(env_name: str, default: int) -> int:
    """Read an int byte-cap from the environment, ignoring blank/garbage values."""
    raw = os.environ.get(env_name, "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return default


# 24 KB, the size at which a client cuts an answer in the middle (the other KB lookups
# page at the same size). It was 64 KB, which never protected an answer: measured over
# 171 questions the default answer was 29.8 KB in the middle and 106 were over 24 KB.
# The short form is 7 KB in the middle and none of those is over 24 KB, so the budget
# now meets the long form only. An answer that the server sheds says what it left out;
# one that the client cuts does not.
HYBRID_SEARCH_MAX_BYTES = _cap("TD_HYBRID_SEARCH_MAX_BYTES", 24 * 1024)

# Room kept for the `_truncation` note, which is added after the shedding. The fullest
# note (every stage, and a user component's hit) is about 770 bytes as sent.
NOTE_ROOM = 900

# Stage-4 shed: chars of a hit's `content` snippet kept (enough for the
# operator-identifying lead sentence; the omitted length is always reported).
SHED_CONTENT_KEEP = 280


def sized(obj) -> int:
    """Serialized UTF-8 byte length under the same encoder the handlers use."""
    return len(json.dumps(obj, default=str, ensure_ascii=False).encode("utf-8"))


def emitted(obj) -> int:
    """Bytes of ``obj`` as the ``hybrid_search`` handler sends it (``json.dumps``
    defaults: a letter outside ASCII is six bytes there, so ``sized`` counts too few)."""
    return len(json.dumps(obj, default=str).encode("utf-8"))


def budget_hybrid_results(results, max_bytes: int = HYBRID_SEARCH_MAX_BYTES,
                          extras_only: bool = False):
    """Cap ``hybrid_search`` output by shedding per-result enrichment in stages.

    Returns ``(results, truncated)``. With ``extras_only`` only stages 1 and 2 run, which
    take what the short form of an answer does not hold at all; when they are not enough
    the answer is ``(None, True)`` (see ``fit_search_answer``).

    * Under budget → returned unchanged.
    * Over budget → degrade toward the COMPACT hit shape, never the legacy
      (pre-W-C) one: the W-C fidelity fields — ``parameter_names`` (the full
      post-collapse name list), ``score_kind`` and ``parameters_capped`` — survive
      EVERY stage, as do the TRUE ``parameter_count`` and
      ``ground_truth_param_count``. Stages, with the envelope re-measured between
      each so later stages fire only when still needed:

        1. strip the heavy hydrated ``parameters`` dicts (exactly the compact
           shape), leaving a ``{parameters_omitted, parameter_count}`` marker: the
           last ranked hit first, and only as many as it takes, so the first hits of
           a long answer keep their records;
        2. ``sample_examples`` payloads of the ``relationships`` become an
           ``examples_omitted`` count;
        3. only when still over: hydrated ``common_parameters`` become
           ``common_parameter_names``;
        4. trim each hit's ``content`` to a ``SHED_CONTENT_KEEP``-char stub with
           an explicit ``content_chars_omitted`` count.

      ``semantic_results`` is never dropped or emptied — the ranked hits (names,
      metadata, scores, W-C fidelity fields) survive — and every stage applied is
      reported in the top-level non-error ``_truncation`` signal. (Preserves the
      ``test_p03`` contract.)
    """
    if not isinstance(results, dict):
        return results, False
    if emitted(results) <= max_bytes:
        return results, False
    room = max(max_bytes - NOTE_ROOM, 0)           # the note below must fit too

    raw_hits = results.get("semantic_results")
    hits = [h for h in raw_hits if isinstance(h, dict)] if isinstance(raw_hits, list) else []
    stages = []

    # Stage 1 — drop the hydrated parameter dicts (the compact shape). The W-C
    # fidelity fields are deliberately NOT touched: a shed envelope must still
    # answer "which params exist" / "how were these scored" without a follow-up.
    stripped = 0
    for h in reversed(hits):
        if "parameters" not in h:
            continue
        if emitted(results) <= room:
            break
        pc = h.get("parameter_count")
        if pc is None and isinstance(h.get("parameters"), (list, dict)):
            pc = len(h["parameters"])
        h.pop("parameters", None)           # both counts stay: the short form holds them
        h["parameters_omitted"] = True
        if pc is not None:
            h["parameter_count"] = pc
        stripped += 1
    if stripped:
        stages.append(f"parameters omitted from {stripped} hit(s), the last ranked first")

    raw_rels = results.get("relationships")
    rels = [r for r in raw_rels.values() if isinstance(r, dict)] if isinstance(raw_rels, dict) else []

    # Stage 2 — the sample examples become their count. Fires when stage 1 was not
    # enough, or could not fire at all (the short form has no per-hit `parameters`).
    # The values of the common parameters stay: the short form of an answer holds
    # them, and the long form may not hold less (ticket 324).
    without_examples = 0
    if emitted(results) > room:
        for rel in rels:
            examples = rel.get("sample_examples")
            if isinstance(examples, list):
                rel.pop("sample_examples")
                rel["examples_omitted"] = len(examples)
                without_examples += bool(examples)
        if without_examples:
            stages.append(f"sample examples omitted on {without_examples} operator(s)")

    if extras_only and emitted(results) > room:
        return None, True

    # Stage 3 — the common parameters down to their names, only when still over.
    if emitted(results) > room:
        to_names = 0
        for rel in rels:
            common = rel.get("common_parameters")
            if isinstance(common, dict):
                rel.pop("common_parameters")
                rel["common_parameter_names"] = list(common)
                to_names += 1
        if to_names:
            stages.append(f"common parameters reduced to names on {to_names} operator(s)")

    # Stage 4 — trim hit content to a stub. Last resort: content is the grounding
    # snippet the caller reads, so it goes only when the envelope is still over.
    user_trimmed = False
    trimmed = 0
    if emitted(results) > room:
        for h in hits:
            c = h.get("content")
            if isinstance(c, str) and len(c) > SHED_CONTENT_KEEP:
                h["content_chars_omitted"] = len(c) - SHED_CONTENT_KEEP
                h["content"] = c[:SHED_CONTENT_KEEP] + " …"
                trimmed += 1
                hint = _user_hit_hint(h)
                if hint:
                    h["content_hint"] = hint
                    user_trimmed = True
        if trimmed:
            stages.append(f"content trimmed to {SHED_CONTENT_KEEP} chars on {trimmed} hit(s)")

    results["_truncation"] = {
        "truncated": True,
        "reason": (
            f"result envelope exceeded the {max_bytes}-byte output budget; "
            + ("; ".join(stages) if stages else "no sheddable enrichment found")
        ),
        "hint": (
            "Call get_operator_info(operator_name, compact=false) or "
            "get_parameter_detail(operator_name, parameter_name) for full parameters. "
            "Per-hit parameter_names / score_kind / parameters_capped are never shed."
            + (" Examples: find_operator_examples(operator=...)." if without_examples else "")
            + (" Whole texts: ask again with a smaller n_results." if trimmed else "")
            + (" Those tools do not know the user's own registered components: a "
               "trimmed user-component hit carries a content_hint with the search "
               "that returns its full text." if user_trimmed else "")
        ),
    }
    return results, True


def fit_search_answer(answer, compact: bool, max_bytes=None):
    """A ``hybrid_search`` answer in the size the client takes: ``(answer, cut)``.

    The short form (the default) goes through all the stages of ``budget_hybrid_results``.
    The long form (``compact=false``) loses only what the short form does not hold at all:
    parameter records, the last hits first, then the sample examples. When that is not
    enough, the caller gets the short form of the same answer, which says so
    (``search_answer.LONG_DID_NOT_FIT``). So for one question the long form never holds
    less of anything than the default answer does.
    """
    limit = HYBRID_SEARCH_MAX_BYTES if max_bytes is None else max_bytes
    if compact or not isinstance(answer, dict) or emitted(answer) <= limit:
        return budget_hybrid_results(answer, limit)
    spare = copy.deepcopy(answer)                   # the stages change `answer` in place
    out, cut = budget_hybrid_results(answer, limit, extras_only=True)
    if out is not None:
        return out, cut
    short = search_answer.short_form(spare, note=search_answer.LONG_DID_NOT_FIT)
    return budget_hybrid_results(short, limit)[0], True


def _user_hit_hint(hit) -> str:
    """AM12: the recovery call for a trimmed hit of the user's OWN component.
    get_operator_info / get_parameter_detail cannot look those up; a search
    naming the component returns all of its chunks (exact-name injection), and
    a small n_results keeps that answer far under the budget. "" otherwise."""
    meta = hit.get("metadata") if isinstance(hit.get("metadata"), dict) else {}
    if meta.get("license_tier") != "user" or not meta.get("name"):
        return ""
    try:
        n = 2 + max(int(meta.get("io_parts") or 1), 1)
    except (TypeError, ValueError):
        n = 3
    name = str(meta["name"])
    return (f"user component '{name}': its full text (custom parameters with "
            f"their menu tokens) comes back with hybrid_search(query={name!r}, "
            f"n_results={min(n, 10)})")
