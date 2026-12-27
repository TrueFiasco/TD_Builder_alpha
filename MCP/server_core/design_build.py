"""The build ``td_build_project`` runs: a design in, the file and the tool's answer out.

Two callers, one build. The MCP server's tool calls it (``mcp_server.py``, the synchronous
and the async road), and so does the offline command line (``MCP/engine/cli/td_build.py``),
which had a writer of its own until ticket 111 and reported designs it had not read as
built. It lives beside the server and not in it because the command line has to run where
the server cannot: without the ``mcp`` package and without the search modules the server
loads. Nothing here needs a running server; what the two callers hold (the validation
stack) is passed in.

The order every caller keeps: ``type_refusal`` first, on the design as given, then
``run_build``. ``run_build`` settles the name and the folder (``_under_its_name``) and picks
the builder by mode:

    toe    ToeBuilderBridge.build_from_design
    tox    ToxBuilder.build_tox (directly for a ``network_design``, through
           ``_simple_tox`` for a simple ``design``)
"""
import itertools
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

_MCP_ROOT = str(Path(__file__).resolve().parents[1])  # MCP/, for feedback_classify
if _MCP_ROOT not in sys.path:
    sys.path.insert(0, _MCP_ROOT)
import feedback_classify  # noqa: E402

# META_AGENTIC_TOOL builders -- the live .tox/.toe build path. td_build_project
# and run_build (both modes) depend on exactly these two imports, so the flag
# gating them must not be coupled to any other module's importability.
try:
    from meta_agentic.execution import working_folder
    from meta_agentic.execution.tox_builder import ToxBuilder
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    EXPERT_WORKFLOW_ENABLED = True
except ImportError as e:
    EXPERT_WORKFLOW_ENABLED = False
    print(f"WARNING: META_AGENTIC_TOOL not available: {e}", file=sys.stderr)


# Slips in our own code, never a way to refuse an input: their text alone ("0" for a
# KeyError) says nothing to a caller.
_OUR_FAULTS = (LookupError, TypeError, AttributeError, AssertionError, NameError,
               ArithmeticError, RecursionError)


def what_failed(tool: str, exc: BaseException) -> str:
    """What to tell the caller about an exception. The traceback goes to the server
    log only: it is long and names local folders.

    The builder and the converter refuse a design with an exception that explains
    itself, so its own words are the answer. A slip in our code says so and where."""
    import traceback
    print(f"{tool} failed:\n{''.join(traceback.format_exception(exc))}", file=sys.stderr)
    said = str(exc).strip()
    if said and not isinstance(exc, _OUR_FAULTS):
        return said
    where = traceback.extract_tb(exc.__traceback__)
    at = f" at {Path(where[-1].filename).name}:{where[-1].lineno}" if where else ""
    return (f"{feedback_classify.INTERNAL_ERROR}{tool}: {type(exc).__name__}: {said or '(no message)'}"
            f"{at}. This is a fault in TD Builder that this input triggered: check the "
            f"shape of the arguments, or report it. The server log has the details.")


def output_folder(output_dir=None) -> str:
    """The folder a build writes into, by its whole path, so that ``output_file`` is one
    too (ticket 269): the caller's, a relative one below the folder this program was
    started in; ``output`` beside this file when none is given. A ``~`` in front is the
    user's folder. A folder was made that is called so, and a relative path came back
    without a word on where it begins."""
    if not output_dir:
        output_dir = Path(__file__).parent / "output"
    folder = str(output_dir)
    if re.match(r"~(?:[\\/]|$)", folder):
        folder = os.path.expanduser(folder)
    return folder if os.path.isabs(folder) else os.path.abspath(folder)


async def td_build_project(design: Dict, project_name: str = None, output_dir: str = None) -> Dict:
    """
    Build a TouchDesigner .tox file from a network design specification.

    Uses META_AGENTIC_TOOL's ToxBuilder with validated operator mappings.

    Args:
        design: Network design dict with:
            - operators: list of {name, type, position, parameters}
            - connections: list of {from, to}
            An operator may instead carry a 'palette' field naming a registered
            pre-built component (KB/palette_components.json) — it becomes an
            external-tox placeholder that loads from the user's own TD install.
            Unregistered .tox files: `external_tox: <path>`. The file is
            manifest-parsed at build time; a bare `{"from"/"to": "comp"}` wire
            auto-resolves only when the component has exactly ONE inner out/in
            op — otherwise name the inner op explicitly (`"comp/<outOp>"`);
            a component is never itself a data source. A wired comp whose .tox
            is missing/unreadable at build time fails the build with the reason.
        project_name: Optional project name, the name of the file alone (a folder goes into
            output_dir; made up if not provided)
        output_dir: Optional output directory (``output_folder``)

    Returns:
        Dict with status, file path, and build details

    Example design:
        {
            "operators": [
                {"name": "noise1", "type": "noiseTOP", "position": [0, 0], "parameters": {"type": "random"}},
                {"name": "level1", "type": "levelTOP", "position": [200, 0], "parameters": {"opacity": 0.8}}
            ],
            "connections": [{"from": "noise1", "to": "level1"}]
        }
    """
    from core import design as design_reader
    return await _under_its_name(lambda name, folder: _simple_tox(design, name, folder),
                                 design_reader.file_names_held(design),
                                 project_name, output_dir, "tox")


async def _simple_tox(design: Dict, project_name: str, output_dir: str) -> Dict:
    """``td_build_project``, with the name and the folder settled (``_under_its_name``)."""
    builder = None
    try:
        print(f"Building project: {project_name}", file=sys.stderr)

        # Ensure design has required structure
        if not isinstance(design, dict):
            return {
                "status": "ERROR",
                "message": "design must be a dictionary with 'operators' and 'connections'"
            }

        # Palette components are per-OPERATOR fields ({"name": ..., "palette": "bloom"}),
        # not a design-level key. Single-sourced via reject_design_level_palette so
        # this simple route and the advanced run_build route stay identical.
        perr = reject_design_level_palette(design)
        if perr:
            return perr

        if 'operators' not in design:
            design['operators'] = []
        if 'connections' not in design:
            design['connections'] = []
        if 'project' not in design:
            design['project'] = project_name

        # Build using ToxBuilder (for non-palette builds)
        builder = ToxBuilder(output_dir, verbose=True)
        tox_path = builder.build_tox(design, project_name)

        if tox_path and tox_path.exists():
            result = {
                "status": "SUCCESS",
                "project_name": project_name,
                "output_file": str(tox_path),
                "file_size": tox_path.stat().st_size,
                "operators": operator_count(design, True),
                # wires really written (.n inputs rows + compinputs rows); a declared wire
                # the builder could not write has already failed the build
                "connections": builder.wires_written,
                # Ticket 72: self-contained, or every file that must travel with it
                "files_needed": builder.files_needed(),
            }
            # A5: loud non-fatal drops (palette parameter values) reach the caller
            if builder.build_warnings:
                result["warnings"] = list(builder.build_warnings)
            # Ticket 257: every operator whose family was guessed, with the family taken
            guessed = builder.families_guessed()
            if guessed:
                result["families_guessed"] = guessed
            adjusted = builder.adjusted()
            if adjusted:
                result["adjusted"] = adjusted
            # Ticket 337: the shader DATs of stages their operators do not run
            if builder.left_out():
                result["left_out"] = builder.left_out()
            # Ticket 101: how many parameters the design left out were written with the
            # value a new operator starts with (said only when the KB in use holds such
            # values, so every other answer keeps its text)
            if builder.starting_values:
                result["starting_values_written"] = builder.starting_values
            return result
        else:
            return {
                "status": "ERROR",
                "message": _NO_TOX,
                **_not_written(builder.files_not_written()),
                **_said_of_the_project(builder),
            }

    except Exception as e:
        return {"status": "ERROR", "message": what_failed("td_build_project", e),
                **_not_written(getattr(e, "files_not_written", None)),
                **_said_of_the_project(builder)}


def _not_written(held) -> Dict:
    """For the answer of a build that wrote its project and made no file of it: the files a
    linked one (``"standalone": false``) would have put beside it. They are written with the
    built file or not at all (ticket 208). An error while the file was packed carries them
    (``ToeBuilderBridge._pack``); a design that is refused before that has none to name."""
    return {"files_not_written": held} if held else {}


def _said_of_the_project(builder) -> Dict:
    """For the answer of a build that put its unpacked project in place and made no file of
    it: the builder's warnings, as beside a finished file. One of them names what was kept of
    the folder that was there (ticket 271)."""
    said = list(builder.build_warnings) if getattr(builder, "project_written", False) else []
    return {"warnings": said} if said else {}


# ---------------------------------------------------------------------------
# The name and the folder of a build (ticket 271)
# ---------------------------------------------------------------------------
def refused_name(project_name) -> Optional[Dict]:
    """The ERROR envelope for a ``project_name`` that is more than the name of a file, or
    None (``core/project_name.py``). It is given before anything is made or looked at in the
    output folder."""
    from core import project_name as names
    refused = names.problem(project_name)
    return {"status": "ERROR", "message": refused} if refused else None


async def _under_its_name(build, names_held, project_name, output_dir, kind,
                          is_file_name=False) -> Dict:
    """The answer of ``build(name, folder)``, under the name and in the folder that the call
    gives. The one place for both, on every road:

    - a name that is more than a name is refused (``refused_name``);
    - the ending of a built file is taken off, once, and ``adjusted`` says so. With
      ``is_file_name`` the name is that of the file (the command line's ``--output``), and
      there is nothing to say of the ending it is built with;
    - a call without a name gets one that no file in the folder has, and a warning names
      what the design holds for a name (``names_held``, ``core/design.file_names_held``)."""
    if not EXPERT_WORKFLOW_ENABLED:
        return {
            "status": "ERROR",
            "message": "META_AGENTIC_TOOL not available - ToxBuilder cannot be used"
        }
    refused = refused_name(project_name)
    if refused:
        return refused
    from core import project_name as names
    name, ending, claim = names.given(project_name), None, None
    if name:
        name, ending = names.without_ending(name)
    try:
        folder = working_folder.make_output_folder(output_folder(output_dir))
        if not name:
            name, claim = _name_no_file_has(folder)
    except (OSError, ValueError) as e:
        return {"status": "ERROR", "message": what_failed("td_build_project", e)}
    try:
        answer = await build(name, str(folder))
    finally:
        if claim:
            working_folder.discard(claim)
    if ending and answer.get("status") == "SUCCESS" \
            and not (is_file_name and ending.lower() == f".{kind}"):
        answer["adjusted"] = [f"project '{project_name}': the ending '{ending}' was taken off, "
                              f"since the build adds its own: the file is {name}.{kind}",
                              *answer.get("adjusted", [])]
    if claim and names_held and (answer.get("status") == "SUCCESS" or not_packed(answer)):
        one = len(names_held) == 1
        said = " and ".join(f"{key} ('{held[:60]}')" for key, held in names_held)
        answer["warnings"] = [f"No project_name was given, so the file is named {name}.{kind}. "
                              f"The design's {said} {'does' if one else 'do'} not name it: pass "
                              f"{'it' if one else 'one of them'} as project_name.",
                              *answer.get("warnings", [])]
    return answer


def _name_no_file_has(folder: Path):
    """(a made-up name that nothing in ``folder`` has, an empty folder there that keeps it for
    this build). The time alone gave it, as the last four digits of the second: another build
    in that second, or 10,000 seconds later, replaced the first one's file without a word."""
    for number in itertools.count(int(time.time()) % 10000):
        name = f"td_project_{number}"
        claim = folder / f"{name}.new"
        if not working_folder.made_alone(claim):
            continue
        if not any(entry.lower().startswith(f"{name}.") and entry != claim.name
                   for entry in os.listdir(folder)):
            return name, claim
        working_folder.discard(claim)


def reject_design_level_palette(design_like) -> Optional[Dict]:
    """Design-level `palette` key is the old, invalid form — `palette` is a
    per-OPERATOR field. Return the identical ERROR envelope for either build route
    (single source, so the simple and advanced paths can't drift), else None.
    Top-level only, matching the simple path; per-operator `palette` inside
    operators/containers stays valid."""
    if isinstance(design_like, dict) and 'palette' in design_like:
        from core import design as design_reader
        return {"status": "ERROR", "message": design_reader.PALETTE_AT_THE_TOP}
    return None


_GIVE_THE_FAMILY = ("Give the family: \"TOP:noise\", \"noiseTOP\", or \"type\": \"noise\" "
                    "with \"family\": \"TOP\". ")


def type_refusal(design: Dict, converter, validator) -> Optional[dict]:
    """The ERROR envelope for the operator types of a design that td_validate refuses, or
    None when it refuses none.

    Ticket 84: one judgement of an operator type for both tools. The tool asks what
    td_validate asks: the nodes the build writes (core/design.py), each with the type the
    design states or, when it states no family, the token the builder writes for it
    (core/op_types.py), judged by the semantic stage's own rule. So td_build_project
    refuses a type exactly when td_validate does, and ``message`` is td_validate's
    sentences, each of the semantic stage's with the place it points at. A type with no
    family is refused at the top level; inside a component the builder places it (ticket
    257: the KB's one family where its guess is no operator; among several, the family of
    what it is wired to or listed after, core/family_guess.py, and both tools say it), and
    it is refused when the operator it becomes does not exist.

    A wrapper no build would read whole comes first (``the_design_itself``, ticket 151):
    the types in it are not the fault to name.
    """
    refused = the_design_itself(design)[1]
    if refused:
        return refused
    try:
        found = validator.type_findings(converter, design)
    except Exception:  # noqa: BLE001 -- a fault of the check itself: the builder names what it cannot write
        import traceback
        print(f"td_build_project type check failed:\n{traceback.format_exc()}", file=sys.stderr)
        return None
    if not found:
        return None
    sentences = [f["message"] if f["location"] is None else f"{f['message']} ({f['location']})."
                 for f in found]
    shown = sentences[:20] + ([f"({len(sentences) - 20} more.)"] if len(sentences) > 20 else [])
    unknown = sorted({f["type"] for f in found if f["type"]})
    placed = list(dict.fromkeys(
        f"'{f['stated']}' names no family, so the builder would write {f['type']} for it. "
        for f in found if f["placed"]))
    no_family = bool(placed) or any(f["location"] is None for f in found)
    return {
        "status": "ERROR",
        "message": " ".join(shown),
        **({"unknown_types": unknown} if unknown else {}),
        "hint": ("".join(placed[:5]) + (_GIVE_THE_FAMILY if no_family else "")
                 + "Use query_graph(command='family') or hybrid_search to look up valid "
                   "types. td_validate gives the same answer before a build."),
    }


# The answers of a build that wrote its project and could not pack it.
_NO_TOX = "ToxBuilder did not produce output file"
_NO_FILE = "Build completed but file was not created"


def not_packed(answer: dict) -> bool:
    """The build wrote the project's folder and its .toc, and packing failed. The builders
    return no path then and only then: a design they refuse is an exception, also after the
    .toc is written (a wire that is not in the files)."""
    return answer.get("status") == "ERROR" and answer.get("message") in (_NO_TOX, _NO_FILE)


def operator_count(design, as_tox: bool) -> int:
    """How many operators the design lists, at any depth: the ``operators`` of a build's
    answer. Ticket 88: the count read two levels, and only the ``operators`` spelling of a
    container's children, so a deeper design was counted short. A ``containers`` entry is
    not counted itself (as before), nor is a helper DAT the builder docks."""
    try:
        from core import design as design_reader
        return sum(1 for node in design_reader.read(design, as_tox=as_tox).walk()
                   if node.kind == "operator")
    except Exception:  # noqa: BLE001 -- a count never fails a build that wrote its file
        ops = design.get("operators") if isinstance(design, dict) else None
        return len(ops) if isinstance(ops, list) else 0


def the_design_itself(design_like):
    """(the design out of its ``{"network_design": {...}}`` wrapper, None), or (None, an
    ERROR envelope) for a wrapper no build would read whole.

    Ticket 151: the builders took a design out of that wrapper, and everything in front
    of them here did not: the rows of the ``table_data`` argument were put on the wrapper
    and the Table DAT was built empty. A design inside any other key (``"network"``,
    ``"design"``) was built as an empty project with SUCCESS. The sentences are
    ``core/design.wrapper_problems``, the ones td_validate gives. A design-level
    ``palette`` key keeps its own sentence (``reject_design_level_palette``), and so does
    what is empty (``no_design_given``). A list, a text or a number is refused as well
    (ticket 185: the command line hands on whatever its file holds)."""
    if not design_like:
        return design_like, None
    refused = reject_design_level_palette(design_like)
    if refused:    # before the types are judged, as td_validate does
        return None, refused
    from core import design as design_reader
    problems = (design_reader.wrapper_problems(design_like) if isinstance(design_like, dict)
                else [design_reader.not_an_object(design_like)])
    if problems:
        return None, {
            "status": "ERROR",
            "message": " ".join(problems),
            "hint": "td_validate gives the same answer before a build.",
        }
    return design_reader.network_of(design_like), None


def no_design_given(arguments) -> Optional[dict]:
    """The ERROR envelope for a call of td_build_project that gives it no design, or None.

    Ticket 151: such a call built an empty project and answered SUCCESS with
    ``"operators": 0``. The likely ones hold a design where this tool does not look: under
    ``network`` (td_validate's name for it), or its lists as arguments of their own. The
    sentence names what the call holds. A design that is meant to be empty is
    ``{"operators": []}`` and is built."""
    if arguments.get("network_design") or arguments.get("design"):
        return None
    from core import design as design_reader
    lists = design_reader.DESIGN_LISTS
    under = [key for key, value in arguments.items() if isinstance(value, dict)
             and any(name in value for name in (*lists, "network_design"))]
    loose = [key for key in lists if key in arguments]
    held = ""
    if under:
        held = f' The call holds a design under "{under[0]}", which this tool does not read.'
    elif loose:
        held = (" The call holds " + ", ".join(f'"{key}"' for key in loose)
                + " as arguments of their own, which this tool does not read.")
    return {
        "status": "ERROR",
        "message": ('td_build_project was given no design, so nothing would be built. Give it '
                    f'as "network_design": {design_reader.DESIGN_FORM}.{held}'),
        "hint": "td_validate takes the same design as its `network` argument.",
    }


def with_table_data(design_like, table_data):
    """(the design with the rows of the tool's ``table_data`` argument in it, None), or
    (None, an ERROR envelope) when one table gets two different sets of rows.

    ``table_data`` is an argument of td_build_project beside ``design`` and
    ``network_design``, and a design may carry a ``table_data`` of its own. Ticket 78:
    beside ``network_design`` the argument never reached the builder and the Table DAT
    was built empty; beside ``design`` it replaced the design's own entries. Now both are
    kept, on either route. The design passed in is not written to. Ticket 153: rows that
    are no ``{table name: rows}``, in either place, are refused and not left out. Which
    rows a value stands for is ``core/design_parts.table_rows``, the one the builder asks
    (ticket 97). Ticket 215: ``null`` for a table in one place gives no rows, so the rows
    of the other stand."""
    from core.design_parts import no_rows, same_rows, table_data_problem
    if not table_data or not isinstance(design_like, dict):
        return design_like, None
    wrong = table_data_problem(table_data) or table_data_problem(design_like.get("table_data"))
    if wrong:
        return None, {"status": "ERROR", "message": wrong}
    own = design_like.get("table_data")
    if isinstance(own, dict) and own and isinstance(table_data, dict):
        table_data = {n: own[n] if n in own and no_rows(value) else value
                      for n, value in table_data.items()}
        clash = sorted(n for n in table_data if n in own and not no_rows(own[n])
                       and not same_rows(own[n], table_data[n]))
        if clash:
            return None, {
                "status": "ERROR",
                "message": (f"'{clash[0]}' gets its rows twice, from the \"table_data\" "
                            f"argument and from \"table_data\" in the design, and they "
                            f"differ. Give the rows once."),
            }
        table_data = {**own, **table_data}
    out = dict(design_like)
    out["table_data"] = table_data
    return out, None


def lists_beside_the_design(arguments) -> List[str]:
    """The warning for ``operators``, ``containers`` or ``connections`` that a call of
    td_build_project gives as arguments of their own beside a design (ticket 164): only the
    design is built, and they were dropped without a word. A call with no design at all is
    refused (``no_design_given``)."""
    from core import design as design_reader
    loose = [key for key in design_reader.DESIGN_LISTS if arguments.get(key)]
    if not loose:
        return []
    built = "network_design" if arguments.get("network_design") else "design"
    names = ", ".join(f'"{key}"' for key in loose)
    return [f'td_build_project does not read {names} as '
            f'{"an argument of its own" if len(loose) == 1 else "arguments of their own"}: only '
            f'what is inside "{built}" is built. Put {"it" if len(loose) == 1 else "them"} '
            f'into "{built}".']


# The component that lets the td-builder-live tools reach an open project.
_BRIDGE = Path(__file__).resolve().parents[1] / "td-webserver" / "mcp_webserver_base.tox"


def no_live_bridge(network_design, file_name: str) -> Optional[str]:
    """What the answer for a new .toe says about the live tools, or None when the design
    loads the bridge component itself. A project the builder writes holds what the design
    lists, so the live tools cannot reach it, and nothing said so (ticket 228)."""
    from core import design as design_reader
    for node in design_reader.read(network_design).walk():
        loads = node.raw.get("external_tox") or node.raw.get("externaltox") or ""
        if str(loads).replace("\\", "/").rpartition("/")[2].lower() == _BRIDGE.name:
            return None
    return (f"none: {file_name} holds no bridge, so the td-builder-live tools cannot reach it. "
            f"To work on it live, open it in TouchDesigner and drag in {_BRIDGE}.")


def lists_beside_an_empty_design(arguments) -> Optional[dict]:
    """The ERROR envelope for a call of td_build_project whose design lists no operators
    and no containers while the call gives some of the lists as arguments of their own, or
    None (ticket 215). It answered SUCCESS with 0 operators and the warning of
    ``lists_beside_the_design``: nothing the caller sent was built. An empty design with
    nothing beside it is built."""
    from core import design as design_reader
    loose = [key for key in design_reader.DESIGN_LISTS if arguments.get(key)]
    key = "network_design" if arguments.get("network_design") else "design"
    network, refused = the_design_itself(arguments.get(key))
    if not loose or refused or not isinstance(network, dict) \
            or network.get("operators") or network.get("containers"):
        return None
    names = " and ".join(f'"{name}"' for name in loose)
    return {
        "status": "ERROR",
        "message": (f'"{key}" lists no operators, and the call gives {names} beside it, where '
                    f'td_build_project does not read {"it" if len(loose) == 1 else "them"}, so '
                    f'nothing would be built. Put {"it" if len(loose) == 1 else "them"} into '
                    f'"{key}": {design_reader.DESIGN_FORM}.'),
        "hint": "td_validate takes the same design as its `network` argument.",
    }


async def run_build(network_design, design, table_data, project_name, output_dir, mode,
                    not_read=(), is_file_name=False) -> dict:
    """Build a .tox/.toe and return the result envelope dict (callers run B08 pre-validation
    first). network_design -> ToeBuilderBridge advanced path; otherwise the simple
    td_build_project() path. Same envelopes the tool returned before the refactor.
    ``not_read``: warnings about the call itself (``lists_beside_the_design``).
    ``is_file_name``: ``project_name`` is the whole name of the file (``_under_its_name``)."""
    from core import design as design_reader
    not_read = [*not_read, *design_reader.unread_notes(network_design or design)]
    names_held = design_reader.file_names_held(network_design or design)
    # BUG-1: a flat simple `design` requesting mode="toe" must reach ToeBuilderBridge, which
    # honors mode. The simple td_build_project() fallback below is tox-only and silently drops
    # `mode` -> a .toe request produced a .tox. Promote it to the advanced path (build_from_design
    # accepts a flat design).
    if not network_design and mode == "toe" and design and isinstance(design, dict):
        network_design = dict(design)
    # Ticket 151: the design itself from here on, so the table rows, the palette guard,
    # the builder and the counts of the answer all read one object.
    if network_design:
        network_design, werr = the_design_itself(network_design)
    else:
        design, werr = the_design_itself(design)
    werr = werr or (None if network_design or design else no_design_given({}))
    if werr:
        return werr
    # Ticket 78: the rows of the `table_data` argument go into whichever design is built,
    # so network.get("table_data") sees them on every route.
    if network_design:
        network_design, terr = with_table_data(network_design, table_data)
    else:
        design, terr = with_table_data(design, table_data)
    if terr:
        return terr
    # Single guard path (W4a): reject a design-level `palette` key on EITHER route
    # (advanced network_design, simple design, or a promoted design) with the one
    # shared envelope, before any builder runs. The simple td_build_project() path
    # calls the same helper, so the two routes can't drift.
    perr = reject_design_level_palette(network_design or design)
    if perr:
        return perr
    answer = await _under_its_name(
        lambda name, folder: _built(network_design, design, name, folder, mode),
        names_held, project_name, output_dir, mode, is_file_name)
    # Ticket 164: what of the call and of the design nothing read, also where the build
    # failed: a wire to an operator under a misspelt key fails for that key. The builder
    # names the keys of the design it is given; the rest it never sees.
    if not_read:
        answer["warnings"] = not_read + [w for w in answer.get("warnings", [])
                                         if w not in not_read]
    return answer


async def _built(network_design, design, project_name, output_dir, mode) -> dict:
    """The answer of the builder for a design that ``run_build`` has made ready."""
    if network_design:
        bridge = None
        try:
            if mode == "tox":
                bridge = ToxBuilder(output_dir, verbose=True)
                result_path = bridge.build_tox(network_design, project_name)
            else:
                bridge = ToeBuilderBridge(Path(output_dir))
                result_path = bridge.build_from_design(network_design, project_name)
            op_count = operator_count(network_design, mode == "tox")
            # The wires really written (.n inputs rows + compinputs rows), at any depth
            # and in any spelling; a declared wire that is not written fails the build.
            conn_count = bridge.wires_written
            if result_path and Path(result_path).exists():
                # BUG-1 (fail loud): never report SUCCESS with a different extension than the
                # requested mode. The branch above already picks the builder by mode, so this is
                # a belt-and-suspenders guard against a silent .tox-for-.toe (or vice versa).
                expected_ext = ".toe" if mode == "toe" else ".tox"
                if Path(result_path).suffix != expected_ext:
                    return {
                        "status": "ERROR",
                        "builder": "ToeBuilderBridge",
                        "message": (f"Builder produced {Path(result_path).suffix} but "
                                    f"mode={mode!r} requires {expected_ext}"),
                        "output_file": str(result_path),
                    }
                bridge_note = (no_live_bridge(network_design, Path(result_path).name)
                               if mode == "toe" else None)
                return {
                    "status": "SUCCESS",
                    "builder": "ToeBuilderBridge",
                    "output_file": str(result_path),
                    "file_size": Path(result_path).stat().st_size,
                    "operators": op_count,
                    "connections": conn_count,
                    # Ticket 72: self-contained, or every file that must travel with it
                    "files_needed": bridge.files_needed(),
                    # Ticket 228: the live tools need a component the new project lacks
                    **({"live_bridge": bridge_note} if bridge_note else {}),
                    # A5: loud non-fatal drops (palette parameter values)
                    **({"warnings": list(bridge.build_warnings)}
                       if bridge.build_warnings else {}),
                    # Ticket 257: every operator whose family was guessed, with the family
                    **({"families_guessed": bridge.families_guessed()}
                       if bridge.families_guessed() else {}),
                    **({"adjusted": bridge.adjusted()} if bridge.adjusted() else {}),
                    **({"left_out": bridge.left_out()} if bridge.left_out() else {}),
                    "features_used": {
                        "containers": len(network_design.get("containers", [])) > 0,
                        "palette": any(
                            item.get("palette")
                            for item in (network_design.get("operators", [])
                                         + network_design.get("containers", []))
                        ) or any(
                            op.get("palette")
                            for container in network_design.get("containers", [])
                            for op in container.get("operators", [])
                        ),
                        "external_tox": any(
                            op.get("external_tox") or op.get("externaltox")
                            for op in (network_design.get("operators", [])
                                       + [op for container in network_design.get("containers", [])
                                          for op in container.get("operators", [])])
                        ),
                    },
                    # Ticket 101: how many parameters the design left out were written
                    # with the value a new operator starts with (said only when the KB
                    # in use holds such values, so every other answer keeps its text)
                    **({"starting_values_written": bridge.starting_values}
                       if bridge.starting_values else {}),
                }
            return {
                "status": "ERROR",
                "builder": "ToeBuilderBridge",
                "message": _NO_FILE,
                "attempted_path": str(result_path) if result_path else None,
                **_not_written(bridge.files_not_written()),
                **_said_of_the_project(bridge),
            }
        except Exception as e:
            return {
                "status": "ERROR",
                "builder": "ToeBuilderBridge",
                "message": what_failed("td_build_project", e),
                **_not_written(getattr(e, "files_not_written", None)),
                **_said_of_the_project(bridge),
            }

    # Simple design path (the rows of `table_data` are in `design` already)
    result = await _simple_tox(design, project_name, output_dir)
    # BUG-1 (fail loud): mode="toe" only reaches here in the degenerate case where promotion
    # above was skipped (falsy `design`). _simple_tox is tox-only, so a SUCCESS here for a
    # .toe request would be a silent .tox — convert it to an explicit error instead.
    if mode == "toe" and result.get("status") == "SUCCESS" \
            and not str(result.get("output_file", "")).endswith(".toe"):
        return {
            "status": "ERROR",
            "message": ("mode='toe' requested but the simple builder produced a .tox — "
                        "provide a design with operators."),
            "output_file": result.get("output_file", ""),
        }
    return result
