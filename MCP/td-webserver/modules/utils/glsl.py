"""Shared GLSL compile-failure detection helpers (W-A).

Pure, dependency-light logic used by every surface that must flag a GLSL compile
failure: the error tools (``get_node_errors`` / ``get_error_summary`` /
``get_cook_errors`` — W-A1), the ``get_glsl_status`` tool (W-A2), and the
mutation-receipt auto-flag (W-A3).

Why it lives in ``utils`` and imports NOTHING from ``td`` or the ``mcp`` package:
``api_service`` is unit-tested by loading it via file path (see
``tests/unit/test_exec_python_script_scope.py``), where the *installed MCP SDK*
owns the ``mcp`` name — so a ``from mcp.services... import`` inside ``api_service``
would fail under test. ``utils`` IS on the test's ``sys.path`` (it is the
td-webserver ``modules`` dir), so ``from utils.glsl import ...`` resolves in both
the test harness and the live TD runtime. These helpers therefore stay free of
``td`` and take the operator only to read its ``.OPType`` attribute.

Live-proven root cause (2026-07-13, TD 099.2025.32820): a broken ``glslTOP``
returns ``errors()`` == '' while ``warnings()`` ==
"The GLSL Shader has compile errors (Use Info DAT to see details)." — so a tool
that only wraps ``.errors()`` reports 0 on a hard compile failure. These helpers
recognise that banner and the compiler-log ``ERROR:`` lines so the failure is
never silent.
"""

import re

# GLSL-family operators, by the substring present in every one of their OPTypes
# (glslTOP, glslmultiTOP, glslPOP, glslMAT — verified against KB/operators.json
# build tokens TOP:glsl / TOP:glslmulti / POP:glsl / MAT:glsl). Matching the
# marker (rather than an exact allow-list) future-proofs against new GLSL ops.
GLSL_OPTYPE_MARKER = "glsl"

# DAT-reference parameters a GLSL op uses to point at its shader source. The names
# differ by family (verified against KB/operators.json):
#   * glslTOP / glslmultiTOP / glslPOP -> pixeldat / vertexdat / computedat
#   * glslMAT                          -> pdat / vdat  (pixel/vertex shader DATs;
#                                         the MAT has no compute stage)
# All are listed so a shader-source edit on ANY GLSL family is traced back to its op
# (the MAT's pdat/vdat were the W-A3 blind spot before the live-feedback wave). When
# a mutation writes one of these (or ``.text`` on a DAT one of them references) the
# receipt must re-check compile status (W-A3). ``.text`` is handled separately as a
# node-level write, not a par.
#   * glslMAT geometry shader          -> gdat
#   * glslcopyPOP                      -> ptcomputedat / vertcomputedat / primcomputedat
# The last four joined the list with ticket 79, so that a DAT one of them names and
# that is not there is named like any other (names from KB/operators.json).
SHADER_SOURCE_PARS = ("pixeldat", "vertexdat", "computedat", "pdat", "vdat",
                      "gdat", "ptcomputedat", "vertcomputedat", "primcomputedat")

# Ticket 135: a GLSL TOP and a GLSL Multi TOP have the DATs of two kinds of stage, a
# pixel DAT with a vertex DAT and a compute DAT, and run one kind by their Mode
# parameter. The menu's words on 2025.33550 (KB build of 23 December 2026), each with
# the parameters of the kind it does NOT run. ``pdat`` and ``vdat`` are the older
# names of the same two DATs on a GLSL TOP (measured 2026-07-14).
PIXEL_STAGE_PARS = ("pixeldat", "vertexdat", "pdat", "vdat")
COMPUTE_STAGE_PARS = ("computedat",)
_NOT_RUN_IN_MODE = {"vertexpixel": COMPUTE_STAGE_PARS, "compute": PIXEL_STAGE_PARS}


def unused_shader_pars(op) -> list:
    """The shader DAT parameters of ``op`` that belong to a stage its Mode does not
    run, in the order of ``SHADER_SOURCE_PARS``. Empty for an operator that has not
    both kinds of stage, has no Mode parameter, or whose Mode is a word this check
    does not know: nothing is left out then."""
    pars = getattr(op, "par", None)
    has = [name for name in SHADER_SOURCE_PARS if getattr(pars, name, None) is not None]
    if not (set(has) & set(PIXEL_STAGE_PARS) and set(has) & set(COMPUTE_STAGE_PARS)):
        return []
    mode = getattr(pars, "mode", None)
    if mode is None:
        return []
    try:
        word = mode.eval()
    except Exception:  # noqa: BLE001 - stub/odd pars: fall back to .val
        try:
            word = getattr(mode, "val", None)
        except Exception:  # noqa: BLE001
            word = None
    not_run = _NOT_RUN_IN_MODE.get(word if isinstance(word, str) else "", ())
    return [name for name in has if name in not_run]

# op.warnings() compile-failure banner. TD phrases it "The GLSL Shader has compile
# errors (...)"; match the stable "compile error(s)"/"compile failed" core so
# minor wording drift still trips it.
_COMPILE_FAILURE_RE = re.compile(r"compile\s*(?:error|fail)", re.IGNORECASE)

# A GLSL/shader mention — used to promote a compile-failure warning that we cannot
# attribute to a specific op (recurse strings sometimes drop the op path): the
# banner itself names GLSL, so the message is self-identifying.
_GLSL_MENTION_RE = re.compile(r"\b(?:glsl|shader)\b", re.IGNORECASE)

# Fatal lines in a shader compiler log (Info DAT text). Per the howto skill:
# GLSL emits "ERROR: 0:12: ..." and a trailing "Compile Failed".
_LOG_ERROR_RE = re.compile(r"(?:ERROR:|Compile Failed)")

# What the Info DAT says, once per stage, for a shader that compiled.
_LOG_COMPILED_RE = re.compile(r"compiled\s+successfully", re.IGNORECASE)


def op_type_of(op) -> str:
    """Best-effort ``op.OPType`` as a string ('' if unavailable). No ``td`` needed."""
    try:
        return str(getattr(op, "OPType", "") or "")
    except Exception:  # noqa: BLE001 — a hostile/partial stub must not crash detection
        return ""


def is_glsl_family(op) -> bool:
    """True for glslTOP / glslmultiTOP / glslPOP / glslMAT (and any GLSL variant)."""
    return GLSL_OPTYPE_MARKER in op_type_of(op).lower()


def is_compile_failure_message(msg) -> bool:
    """True if a warning/error message looks like a GLSL compile-failure banner."""
    return bool(msg) and bool(_COMPILE_FAILURE_RE.search(str(msg)))


def is_glsl_specific_compile_message(msg) -> bool:
    """True only when the message BOTH names GLSL/shader AND reads as a compile
    failure — safe to promote even without a resolvable op (the banner is
    self-identifying). Avoids promoting a generic 'compile error' from some
    unrelated subsystem."""
    if not msg:
        return False
    text = str(msg)
    return bool(_GLSL_MENTION_RE.search(text)) and bool(_COMPILE_FAILURE_RE.search(text))


def scan_compiler_log(text) -> list:
    """Return the fatal lines ('ERROR:' / 'Compile Failed') from an Info DAT's text,
    each with the indented lines right after it as one entry.

    Non-empty result == the shader failed to compile. Mirrors the manual recipe in
    the td-builder-howto skill so the tool and the documented workaround agree.

    Ticket 165, measured on 2025.33550: a GLSL MAT whose stages declare one varying
    with two types has "ERROR: ... Types must match:" and, indented below it, one line
    per stage with the varying and its type. A blank line or a line that is not
    indented ends the entry.
    """
    entries = []
    in_entry = False
    for line in str(text or "").splitlines():
        if _LOG_ERROR_RE.search(line):
            entries.append(line.strip())
            in_entry = True
        elif in_entry and line.strip() and line[0].isspace():
            entries[-1] += "\n" + line.strip()
        else:
            in_entry = False
    return entries


def says_compiled(text) -> bool:
    """True when an Info DAT's text says a shader compiled and names no failure.

    Ticket 79: "no error" is not "compiled". Measured on 2025.33550 (ticket 80): a
    GLSL POP whose Compute Shader DAT is not there has no error and no compile error,
    and its Info DAT holds no compile result at all. Only the Info DAT's own
    "Compiled Successfully" shows that a shader was compiled.
    """
    if not text:
        return False
    text = str(text)
    return bool(_LOG_COMPILED_RE.search(text)) and not scan_compiler_log(text)


def mutation_touches_glsl(op, properties) -> bool:
    """W-A3 gate: should this ``update_node`` receipt re-check GLSL compile status?

    True when EITHER the mutated op is itself a GLSL-family op (any par write can
    break a shader — e.g. swapping the source DAT), OR the write is a shader-source
    write on a DAT: ``.text`` (``properties`` carries a 'text' key) or any
    ``SHADER_SOURCE_PARS`` par (pixeldat/vertexdat/computedat for TOP/POP,
    pdat/vdat for MAT). The caller decides which op to
    actually status-check (the GLSL op, not the DAT): it resolves cross-container
    consumers via a GLSL-scoped *forward-pointer* check (dock shortcut + capped
    scan reading GLSL ops' own ``SHADER_SOURCE_PARS``). A *general*
    reverse-reference walk over arbitrary pars remains OUT of scope (roadmap N6).
    """
    if is_glsl_family(op):
        return True
    if not isinstance(properties, dict):
        return False
    keys = {str(k).lower() for k in properties.keys()}
    if "text" in keys:
        return True
    return any(p in keys for p in SHADER_SOURCE_PARS)
