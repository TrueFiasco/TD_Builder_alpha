"""The short form of a ``hybrid_search`` answer, which is the default (ticket 324).

Measured over 171 questions with five results: the answer was 29.8 KB in the middle and
106 of them were over the 24 KB at which a client cuts. Half of the bytes were the first
twelve parameter records of each hit's operator, a quarter the sample examples of the
relationships. The short form keeps what a search is for (the ranked hits, their text,
every parameter name) and names the calls that give the rest: 7 KB in the middle, none
over 24 KB.

Pure (no MCP, KB or TD imports), so it is tested alone. The handler in ``mcp_server``
calls ``short_form`` after it has put the names on the hits; the tool's texts are here
too, so that the handler changes in few lines.
"""
from __future__ import annotations

TOOL_DESCRIPTION = (
    "Search TouchDesigner documentation using semantic search + knowledge graph. Returns "
    "relevant operators, parameters, concepts with relationships. Short by default: each "
    "hit's text, its operator's parameter names and counts. For one parameter's full record "
    "(description, menu tokens, default) call get_parameter_detail; for examples "
    "find_operator_examples."
)

COMPACT_ARGUMENT = (
    "Default true: the short form. false adds up to twelve parameter records of each hit's "
    "operator and two sample examples per operator, as many as fit in 24 KB: the last hits "
    "lose their records first, and the answer says what it left out."
)

NOTE = (
    "Short form. One parameter in full: get_parameter_detail(operator_name=, parameter_name=). "
    "All of an operator: get_operator_info(operator_name=). Examples: "
    "find_operator_examples(operator=). With compact=false: parameter records and examples "
    "in this answer, as many as fit in 24 KB."
)

# In place of NOTE on a ``compact=false`` answer that is over the limit even without its
# records and examples (output_budget.fit_search_answer). No longer than NOTE, so that
# such an answer fits wherever the default answer to the same question fits.
LONG_DID_NOT_FIT = (
    "compact=false does not fit in 24 KB here, so this is the short form. A smaller "
    "n_results may fit. One parameter in full: get_parameter_detail(operator_name=, "
    "parameter_name=). All of an operator: get_operator_info(operator_name=). Examples: "
    "find_operator_examples(operator=)."
)


def _operator_of(hit: dict):
    meta = hit.get("metadata") if isinstance(hit.get("metadata"), dict) else {}
    return (meta.get("python_class") or meta.get("operator_name")
            or hit.get("operator_name") or None)


def short_form(answer, note=NOTE):
    """``answer`` in the short form, changed in place and returned.

    * A hit holds no parameter records (``parameters``, ``parameters_capped``): the
      handler attaches none for the short form, and a long answer made short loses them.
    * The parameter names of an operator stand on its first hit. A later hit of the same
      operator says where they are (``parameter_names_in_result``, counted from 1) and
      keeps its true ``parameter_count``.
    * A relationship's ``sample_examples`` become their count (``examples_omitted``, the
      name the output budget uses).
    * ``_short_form`` names the calls that give what was left out.

    An answer of another shape, or one that reports an error, is returned as it is.
    """
    if not isinstance(answer, dict) or "error" in answer:
        return answer

    hits = answer.get("semantic_results")
    if isinstance(hits, list):
        first_of = {}                              # operator -> place of the hit with its names
        for place, hit in enumerate(hits, start=1):
            if not isinstance(hit, dict):
                continue
            hit.pop("parameters", None)
            hit.pop("parameters_capped", None)
            if "parameter_names" not in hit:
                continue
            operator = _operator_of(hit)
            if operator is None:
                continue
            if operator in first_of:
                del hit["parameter_names"]
                hit["parameter_names_in_result"] = first_of[operator]
            else:
                first_of[operator] = place

    relationships = answer.get("relationships")
    if isinstance(relationships, dict):
        for rel in relationships.values():
            if isinstance(rel, dict) and isinstance(rel.get("sample_examples"), list):
                rel["examples_omitted"] = len(rel.pop("sample_examples"))

    answer["_short_form"] = note
    return answer
