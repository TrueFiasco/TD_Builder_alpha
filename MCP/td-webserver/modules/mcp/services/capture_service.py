"""
Capture Service for Network Editor MCP
Provides visual feedback by capturing TOP operator outputs as images.

Part of Phase 1 POC for TD Builder visual feedback integration.
Author: FELIX (Feature Engineer)
Date: 2024-12-25n"""

import base64
import time
from typing import Any, Optional

import td
from utils import temp_viewers
from utils.logging import log_message
from utils.td_errors import component_path, is_interface_path
from utils.td_wires import parent_path as _parent_path
from utils.td_wires import wire as _wire
from utils.td_wires import wires_into as _wires_into
from utils.types import LogLevel, Result

# W-B — temp op-viewer node name, keyed PER TARGET OP (prefix + the target's own
# name). Rationale: the two-phase capture spans two HTTP requests with a client-side
# wait between them, so a primed viewer stays alive across that gap. A single
# per-parent name let a second capture of a SIBLING op (same parent, overlapping the
# gap) destroy+recreate the node under the same path; the first capture's phase-2
# pull then resolved the sibling's viewer and returned the WRONG operator's image,
# still labeled with the first op's path (silent cross-wire — TD's single request
# thread does NOT close this window, it only makes each request atomic). Keying the
# name to the target op makes each capture's node path unique per target within its
# parent (op names are unique among siblings), so a handle can only ever resolve to
# a viewer of the SAME op — or to nothing (a clean "handle not found" error), never
# to a different op's viewer. ``utils/temp_viewers.py`` holds the list of the viewers made
# here: phase 2 takes only those, and one nobody came back for does not stay in the
# project (ticket 192). A viewer from before a reload of the component is not on that
# list; the next prime of the same op removes it by this name.
_TEMP_VIEWER_PREFIX = "temp_opviewer_capture_"


def _temp_viewer_name(target_op) -> str:
    """Per-target temp op-viewer node name (see ``_TEMP_VIEWER_PREFIX``)."""
    name = getattr(target_op, "name", "") or "op"
    return f"{_TEMP_VIEWER_PREFIX}{name}"

# Phase-2 pull retry ceiling. All pulls in one HTTP request share a frame; this only
# rides out within-frame progressive growth (we are already >=1 frame past prime),
# and we stop as soon as the byte size stabilizes (size-stability, not a threshold).
_PULL_MAX_ATTEMPTS = 6


# Ticket 12 part D — capture_top_output scales to the size asked for. The scaling is
# done by a temporary Select TOP that points at the target by path and has a custom
# output resolution; Select TOP reaches across COMPs, so it is built in the
# webserver's own component (td.parent() from the webserver context) and the user's
# network is never touched. Proven live (TD 099.2025.33070): a Select TOP created,
# cooked and read in the same call returns the scaled pixels (byte-identical to a
# settled one), from a different COMP than the source.
_TEMP_SCALER_PREFIX = "temp_capture_scale_"

# Upper limits of what one capture asks TouchDesigner for (ticket 199). The live client
# names them in its tool texts and has the first two as well (live_client/td_live_client.py).
MAX_CAPTURE_SIZE = 4096     # longest side asked for; "original" is a TOP's own size
MAX_LAYOUT_DEPTH = 10       # levels of a network layout
MAX_TABLE_ROWS = 100
MAX_TABLE_COLUMNS = 50
MAX_DAT_TEXT = 5000         # characters
# Samples of a channel read one by one where all of them cannot be had at once.
SINGLE_SAMPLES = 1000

_SIZE_ERROR = (
    "Invalid resolution {value!r}: use a whole number up to %d (the longest side in "
    "pixels, e.g. 512) or \"original\"." % MAX_CAPTURE_SIZE
)


def _whole_from_one(value, most: int) -> Optional[int]:
    """A whole number from 1 to ``most``, given as one, as a numeric string ("512",
    " 512 ") or as a whole float (512.0, as JSON may send); else None."""
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= most:
        return value
    return None


def _parse_capture_size(value) -> Optional[int]:
    """The longest side asked for, or None for "original".

    None, "" and "original" mean the TOP's own size. Anything else than a whole number
    up to MAX_CAPTURE_SIZE raises ValueError with a sentence naming what is accepted.
    """
    if value is None or (isinstance(value, str) and value.strip() in ("", "original")):
        return None
    size = _whole_from_one(value, MAX_CAPTURE_SIZE)
    if size is None:
        raise ValueError(_SIZE_ERROR.format(value=value))
    return size


def _channel_values(chan, num_samples: int) -> tuple:
    """``(array or None, list or None)``: every sample of a channel at once, or its first
    SINGLE_SAMPLES one by one where TouchDesigner does not give them at once."""
    try:
        values = chan.numpyArray()
        if len(values) == num_samples:
            return values, None
    except Exception:  # noqa: BLE001 - the numbers then say which samples they are of
        pass
    return None, [chan[s] for s in range(min(num_samples, SINGLE_SAMPLES))]


def _scaled_size(width: int, height: int, longest: int) -> tuple:
    """Width and height with the longest side at ``longest``, aspect kept (min 1 px)."""
    if width >= height:
        return longest, max(1, round(height * longest / width))
    return max(1, round(width * longest / height)), longest


def _dock_name(node):
    """The name of the operator ``node`` is docked to, or None."""
    try:
        host = getattr(node, 'dock', None)
        return str(host.name) if host is not None else None
    except Exception:  # noqa: BLE001 -- a layout read never fails on one node
        return None


def _boundary_wires(comp) -> list:
    """Wires that cross ``comp``'s own boundary: from outside into one of its
    inputs (inside, the In operator ``via``), and from one of its outputs (inside,
    the Out operator) to outside."""
    out = []
    for conn in getattr(comp, 'inputConnectors', None) or []:
        via = getattr(conn, 'inOP', None)
        for src_conn in getattr(conn, 'connections', None) or []:
            entry = _wire(src_conn, comp, conn.index)
            entry['cross_comp'] = "into"
            entry['via'] = via.path if via is not None else None
            out.append(entry)
    for conn in getattr(comp, 'outputConnectors', None) or []:
        via = getattr(conn, 'outOP', None)
        for dst_conn in getattr(conn, 'connections', None) or []:
            dst = dst_conn.owner
            out.append({
                'from_path': comp.path,
                'from_output': conn.index,
                'to_path': dst.path,
                'to_input': dst_conn.index,
                'cross_comp': "out_of",
                'via': via.path if via is not None else None,
            })
    return out

def cook_age(node) -> dict:
    """How old an operator's cook time is (ticket 13, MCP API 1.11.0).

    Measured on TouchDesigner 2025.33550: an operator nothing views or uses stops
    cooking and keeps its last ``cookTime``; one that never cooked has
    ``cookAbsFrame`` -1 and ``cookTime`` 0.0. Reading ``cookTime`` or
    ``gpuMemory`` does not cook it; reading a TOP's ``width``, ``height``,
    ``aspect`` or ``pixelFormat`` does when it needs a cook, so call this first.
    ``frames_since_cook`` counts from ``absTime.frame`` (None when it never
    cooked or the build cannot say); ``cooked_recently`` is true when it cooked
    this frame or the one before. Never raises."""
    out = {'cook_abs_frame': None, 'frames_since_cook': None,
           'cooked_recently': False, 'cook_rate': None}
    try:
        out['cook_rate'] = getattr(getattr(td, 'project', None), 'cookRate', None)
    except Exception:  # noqa: BLE001
        pass
    try:
        last = getattr(node, 'cookAbsFrame', None)
        if last is None:
            return out
        last = int(last)
        out['cook_abs_frame'] = last
        if last >= 0:
            ago = max(int(td.absTime.frame) - last, 0)
            out['frames_since_cook'] = ago
            out['cooked_recently'] = ago <= 1
    except Exception:  # noqa: BLE001 - an age must never break the answer
        pass
    return out


def _cooked_since(node, before) -> bool:
    """Whether the operator cooked after ``cook_age`` read ``before``."""
    try:
        now = int(getattr(node, 'cookAbsFrame'))
        return before is not None and now != before
    except Exception:  # noqa: BLE001
        return False


# Ticket 40 (MCP API 1.13.0): get_cook_performance.
COOK_PERF_DEFAULT_LIMIT = 20
COOK_PERF_MAX_LIMIT = 100
COOK_PERF_SCAN_SECONDS = 1.0
COOK_PERF_SORTS = ("total", "cpu", "gpu")
_COOK_PERF_FAMILIES = ("TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP")


# Ticket 41 (MCP API 1.13.0): POP values through get_top_info.
POP_SAMPLE_DEFAULT = 5
POP_SAMPLE_MAX = 20
POP_SAMPLE_MAX_ATTRIBUTES = 24
POP_VALUE_MAX_COMPONENTS = 16


def _plain_value(v):
    """One attribute value as JSON: a number, or a list of numbers (vectors, arrays)."""
    if isinstance(v, (int, float, str, bool)) or v is None:
        return round(v, 6) if isinstance(v, float) else v
    try:
        return [round(x, 6) if isinstance(x, float) else x for x in list(v)]
    except TypeError:
        try:
            return round(float(v), 6)
        except Exception:  # noqa: BLE001
            return str(v)


def _ms(node, attr) -> float:
    try:
        value = float(getattr(node, attr, 0.0) or 0.0)
    except Exception:  # noqa: BLE001
        return 0.0
    return value if value > 0 else 0.0


def _flag(node, attr) -> bool:
    try:
        return getattr(node, attr, False) is True
    except Exception:  # noqa: BLE001
        return False


def _share(ms: float, budget: Optional[float]) -> Optional[float]:
    return round(ms / budget * 100.0, 3) if budget else None


def _serving_component_path() -> Optional[str]:
    """The webserver component serving this request (``td.parent()``), or None."""
    try:
        host = td.parent()
    except Exception:  # noqa: BLE001
        return None
    return component_path(host)


class CaptureService:
    """
    Service for capturing visual output from TouchDesigner operators.

    Provides:
    - TOP operator screenshot capture as base64 JPEG/PNG
    - Resolution metadata for captured images
    """

    def __init__(self):
        log_message("CaptureService initialized", LogLevel.INFO)

    def capture_top_output(
        self,
        operator_path: str,
        resolution: str = "original",
        format: str = "jpeg",
        quality: float = 0.85
    ) -> Result:
        """
        Capture a TOP operator's rendered output as a base64-encoded image.

        Args:
            operator_path: Full path to the TOP operator (e.g., "/project1/null1")
            resolution: Longest side in pixels (whole number or numeric string), or
                "original" / None for the TOP's own size. Aspect is kept and the
                image is never enlarged beyond the TOP's size.
            format: Image format - "jpeg" (smaller, lossy) or "png" (larger, lossless)
            quality: JPEG quality 0.0-1.0 (ignored for PNG)

        Returns:
            Result containing:
            - success: bool
            - data: {image_base64, width, height (delivered), original_width,
              original_height, scaled, requested_resolution, format} on success
            - error: error message on failure
        """
        try:
            longest = _parse_capture_size(resolution)
        except ValueError as e:
            return {'success': False, 'error': str(e)}

        scaler = None
        try:
            log_message(f"Capturing TOP output: {operator_path} (resolution={resolution}, format={format}, quality={quality})", LogLevel.INFO)

            # Get reference to the TOP operator
            top_op = td.op(operator_path)

            if top_op is None:
                return {
                    'success': False,
                    'error': f"Operator not found: {operator_path}"
                }

            # Verify it's a TOP
            if not hasattr(top_op, 'saveByteArray'):
                return {
                    'success': False,
                    'error': f"Operator is not a TOP (no saveByteArray method): {operator_path}"
                }

            # Get original dimensions
            width = top_op.width
            height = top_op.height

            if width == 0 or height == 0:
                return {
                    'success': False,
                    'error': f"TOP has zero dimensions ({width}x{height}): {operator_path}"
                }

            # Force cook to ensure latest output
            top_op.cook(force=True)

            # Determine format and quality settings
            if format.lower() == 'png':
                file_ext = '.png'
                img_quality = 1.0  # PNG ignores quality
                mime_format = 'png'
            else:
                file_ext = '.jpg'
                # Clamp quality to valid range
                img_quality = max(0.1, min(1.0, quality))
                mime_format = 'jpeg'

            # Scale only when a smaller size is asked for; never enlarge.
            source = top_op
            if longest is not None and longest < max(width, height):
                scaler = self._create_scaler(top_op, *_scaled_size(width, height, longest))
                source = scaler

            # Capture to bytearray
            # saveByteArray(filetype, quality=1.0, metadata=[])
            img_bytes = source.saveByteArray(file_ext, quality=img_quality)

            if img_bytes is None or len(img_bytes) == 0:
                return {
                    'success': False,
                    'error': f"Failed to capture image from TOP: {operator_path}"
                }

            out_width, out_height = source.width, source.height

            # Base64 encode for JSON transport
            image_base64 = base64.b64encode(img_bytes).decode('utf-8')

            log_message(
                f"Captured {out_width}x{out_height} (original {width}x{height}) {mime_format.upper()} ({len(img_bytes)} bytes raw, {len(image_base64)} bytes b64) from {operator_path}",
                LogLevel.INFO
            )

            return {
                'success': True,
                'data': {
                    'image_base64': image_base64,
                    'width': out_width,
                    'height': out_height,
                    'original_width': width,
                    'original_height': height,
                    'scaled': scaler is not None,
                    'requested_resolution': longest if longest is not None else 'original',
                    'format': mime_format,
                    'operator_path': operator_path,
                    'bytes_raw': len(img_bytes),
                    'bytes_base64': len(image_base64)
                }
            }

        except Exception as e:
            log_message(f"Error capturing TOP: {str(e)}", LogLevel.ERROR)
            return {
                'success': False,
                'error': f"Exception during capture: {str(e)}"
            }
        finally:
            # The temporary scaler is removed on every path, errors included.
            if scaler is not None:
                try:
                    scaler.destroy()
                except Exception:
                    pass

    def _create_scaler(self, top_op, width: int, height: int):
        """Build, size and cook the temporary Select TOP that scales ``top_op``.

        Hosted in the webserver's own component; falls back to the target's
        parent only if that component cannot be found. A scaler left by a crashed
        call (same name) is removed first so create() does not auto-suffix.
        """
        host = None
        try:
            host = td.parent()
        except Exception:
            host = None
        if host is None or not getattr(host, 'valid', False) or not hasattr(host, 'create'):
            host = top_op.parent()

        name = f"{_TEMP_SCALER_PREFIX}{getattr(top_op, 'name', '') or 'op'}"
        stale = host.op(name)
        if stale is not None and getattr(stale, 'valid', False):
            try:
                stale.destroy()
            except Exception:
                pass

        scaler = host.create('selectTOP', name)
        try:
            scaler.par.top = top_op.path
            scaler.par.outputresolution = 'custom'
            scaler.par.resolutionw = width
            scaler.par.resolutionh = height
            scaler.par.outputaspect = 'resolution'
            scaler.par.inputfiltertype = 'mipmap'  # clean large reductions
            scaler.cook(force=True)
        except Exception:
            try:
                scaler.destroy()
            except Exception:
                pass
            raise
        return scaler

    def get_top_info(self, operator_path: str, sample_count=None, sample_start=0) -> Result:
        """
        Get information about a TOP operator without capturing its output.

        Useful for checking if a TOP exists and its current state before capture.

        Args:
            operator_path: Full path to the TOP operator

        Returns:
            Result containing TOP metadata (width, height, format, cook state)
        """
        try:
            top_op = td.op(operator_path)

            if top_op is None:
                return {
                    'success': False,
                    'error': f"Operator not found: {operator_path}"
                }

            # Ticket 13: the age BEFORE anything below can cook the TOP (reading its
            # size does, measured on 2025.33550; hasattr reads it too).
            age = cook_age(top_op)

            # Ticket 41 (MCP API 1.13.0): a POP answers with what it holds.
            if str(getattr(top_op, 'family', '')) == 'POP':
                return self._pop_values(top_op, operator_path, age, sample_count, sample_start)

            if not hasattr(top_op, 'width'):
                return {
                    'success': False,
                    'error': (f"Operator is neither a TOP nor a POP: {operator_path} "
                              f"(family {getattr(top_op, 'family', '?')})")
                }

            data = {
                'operator_path': operator_path,
                'width': top_op.width,
                'height': top_op.height,
                'aspect': top_op.aspect if hasattr(top_op, 'aspect') else None,
                'pixel_format': str(top_op.pixelFormat) if hasattr(top_op, 'pixelFormat') else None,
                'gpu_memory': top_op.gpuMemory if hasattr(top_op, 'gpuMemory') else None,
                'cook_time': top_op.cookTime if hasattr(top_op, 'cookTime') else None,
            }
            age['cooked_by_this_call'] = _cooked_since(top_op, age['cook_abs_frame'])
            data.update(age)
            return {'success': True, 'data': data}

        except Exception as e:
            log_message(f"Error getting TOP info: {str(e)}", LogLevel.ERROR)
            return {
                'success': False,
                'error': f"Exception getting TOP info: {str(e)}"
            }

    def _pop_values(self, pop, operator_path, age, sample_count, sample_start) -> Result:
        """Ticket 41 (MCP API 1.13.0): what a POP holds, read from the POP itself.

        Counts (points, primitives, vertices), ``bounds()`` (never
        ``computeBounds()``: zeros on a POP), each attribute class with name, type,
        components and whether it is an array, and a sample of values: at most
        ``POP_SAMPLE_MAX`` elements from ``sample_start``, each value at most
        ``POP_VALUE_MAX_COMPONENTS`` numbers. Start and count are passed as keywords
        only: given by position TouchDesigner ignores them and downloads every point
        (measured on 2025.33550). Reading the POP makes it cook when it needs to, so
        the values follow a change made just before (a POP to CHOP is one cook
        behind); ``age`` was taken before any read, and ``cooked_by_this_call`` says
        whether this read made it cook.
        """
        try:
            count = POP_SAMPLE_DEFAULT if sample_count is None else int(sample_count)
            start = int(sample_start or 0)
        except (TypeError, ValueError):
            return {'success': False, 'error': "sample_count and sample_start must be whole numbers."}
        if count < 0 or start < 0:
            return {'success': False, 'error': "sample_count and sample_start must be 0 or more."}
        capped = count > POP_SAMPLE_MAX
        count = min(count, POP_SAMPLE_MAX)

        data = {'operator_path': operator_path, 'family': 'POP',
                'type': str(getattr(pop, 'OPType', '') or '')}
        totals = {}
        for key, method in (('num_points', 'numPoints'), ('num_prims', 'numPrims'),
                            ('num_verts', 'numVerts')):
            try:
                totals[key] = int(getattr(pop, method)())
            except Exception:  # noqa: BLE001
                totals[key] = None
        data.update(totals)
        data['bounds'] = self._read_bounds(pop)
        sample = {'start': start, 'count': count, 'capped': capped,
                  'points': {}, 'verts': {}, 'prims': {}, 'cut_values': []}
        for cls, attrs_name, reader, total in (
                ('point', 'pointAttributes', 'points', totals['num_points']),
                ('vert', 'vertAttributes', 'verts', totals['num_verts']),
                ('prim', 'primAttributes', 'prims', totals['num_prims'])):
            listed = []
            try:
                attrs = list(getattr(pop, attrs_name, None) or [])
            except Exception:  # noqa: BLE001
                attrs = []
            for a in attrs:
                if a is None:
                    continue
                listed.append({'name': str(getattr(a, 'name', '?')),
                               'type': str(getattr(a, 'type', '?')).rsplit('.', 1)[-1],
                               'size': getattr(a, 'size', None),
                               'is_array': bool(getattr(a, 'isArray', False))})
            data[f'{cls}_attributes'] = listed
            n = count if total is None else max(min(count, total - start), 0)
            if n <= 0:
                continue
            for a in listed[:POP_SAMPLE_MAX_ATTRIBUTES]:
                try:
                    raw = getattr(pop, reader)(a['name'], startIndex=start, count=n)
                    values = [_plain_value(v) for v in list(raw)[:n]]
                except Exception as e:  # noqa: BLE001 - one attribute must not fail the answer
                    sample[reader][a['name']] = f"not read: {e}"
                    continue
                cut = False
                for i, v in enumerate(values):
                    if isinstance(v, list) and len(v) > POP_VALUE_MAX_COMPONENTS:
                        values[i] = v[:POP_VALUE_MAX_COMPONENTS]
                        cut = True
                if cut:
                    sample['cut_values'].append(a['name'])
                sample[reader][a['name']] = values
            if len(listed) > POP_SAMPLE_MAX_ATTRIBUTES:
                sample.setdefault('attributes_not_sampled', []).extend(
                    a['name'] for a in listed[POP_SAMPLE_MAX_ATTRIBUTES:])
        data['sample'] = sample
        data['cook_time'] = getattr(pop, 'cookTime', None)
        age['cooked_by_this_call'] = _cooked_since(pop, age['cook_abs_frame'])
        data.update(age)
        return {'success': True, 'data': data}

    def get_cook_performance(
        self,
        path: str = "/",
        limit=COOK_PERF_DEFAULT_LIMIT,
        offset=0,
        sort: str = "total",
        family: Optional[str] = None,
    ) -> Result:
        """Ticket 40 (MCP API 1.13.0): what the operators under ``path`` cost to run.

        Every operator below ``path`` (the whole tree; from the root, TouchDesigner's
        own ``/ui`` and ``/sys`` are left out) with a cook time is ranked by its OWN
        cook time (``sort``: ``total`` = CPU + GPU, ``cpu`` or ``gpu``); a component's
        children are rows of their own, so nothing is counted twice. Each row gives
        CPU and GPU ms, each as a share of the frame (1000 / cook rate ms), and how
        long ago it last cooked (``cook_age``, ticket 13). The list is capped
        (``limit``, at most ``COOK_PERF_MAX_LIMIT``) and paged (``offset``); the
        answer counts what was left out. The totals for the frame count only the
        operators that cooked this frame or the one before: an operator that stopped
        cooking keeps its last numbers, which are not a cost now. ``branches`` gives
        each component directly under ``path`` the sum of what cooked recently inside
        it (itself included), to read a large project one branch at a time.

        Read-only: nothing is cooked (reading the cook times does not cook, measured
        on 2025.33550), no undo step, the edit counter does not move. The scan stops
        after ``COOK_PERF_SCAN_SECONDS``; ``complete`` then says it was cut.
        """
        sort = str(sort or "total").strip().lower()
        if sort not in COOK_PERF_SORTS:
            return {'success': False, 'error': (
                f"sort must be one of {', '.join(COOK_PERF_SORTS)} (total = cpu + gpu), "
                f"got {sort!r}.")}
        fam = None
        if family:
            fam = str(family).strip().upper()
            if fam not in _COOK_PERF_FAMILIES:
                return {'success': False, 'error': (
                    f"Unknown family {family!r}: use one of {', '.join(_COOK_PERF_FAMILIES)}.")}
        try:
            limit = int(COOK_PERF_DEFAULT_LIMIT if limit is None else limit)
            offset = int(offset or 0)
        except (TypeError, ValueError):
            return {'success': False, 'error': "limit and offset must be whole numbers."}
        if limit < 1 or offset < 0:
            return {'success': False, 'error': "limit must be 1 or more and offset 0 or more."}
        limit = min(limit, COOK_PERF_MAX_LIMIT)

        scope = td.op(path or "/")
        if scope is None or not getattr(scope, 'valid', True):
            return {'success': False, 'error': f"Operator not found: {path}"}
        scope_path = str(getattr(scope, 'path', path))

        rate = None
        try:
            rate = float(getattr(getattr(td, 'project', None), 'cookRate', None) or 0) or None
        except Exception:  # noqa: BLE001
            rate = None
        budget = 1000.0 / rate if rate else None

        deadline = time.monotonic() + COOK_PERF_SCAN_SECONDS
        complete = True
        interface_left_out = False
        rows = []
        scanned = never = stale = 0
        recent_cpu = recent_gpu = 0.0
        try:
            if scope_path == "/":
                # Never walk /ui and /sys (about 32,000 operators): skip them whole.
                candidates = []
                for top in scope.findChildren(maxDepth=1):
                    if is_interface_path(getattr(top, 'path', '')):
                        interface_left_out = True
                        continue
                    candidates.append(top)
                    candidates.extend(top.findChildren())
            else:
                candidates = [scope] + list(scope.findChildren())
        except Exception as e:  # noqa: BLE001
            return {'success': False, 'error': f"Could not list the operators under {scope_path}: {e}"}
        # The webserver component serving this request is left out: its callbacks
        # DAT cooks while it serves a request (this one included), measured on
        # 2025.33550 at 115 ms "this frame", which is not the project's cost.
        bridge = _serving_component_path()
        bridge_left_out = 0
        for node in candidates:
            if time.monotonic() >= deadline:
                complete = False
                break
            node_path = str(getattr(node, 'path', ''))
            if bridge and (node_path == bridge or node_path.startswith(bridge + "/")):
                bridge_left_out += 1
                continue
            node_family = str(getattr(node, 'family', '') or '')
            if fam and node_family != fam:
                continue
            scanned += 1
            cpu, gpu = _ms(node, 'cpuCookTime'), _ms(node, 'gpuCookTime')
            if not cpu and not gpu:
                cpu = _ms(node, 'cookTime')
            age = cook_age(node)
            if age['cook_abs_frame'] is not None and age['cook_abs_frame'] < 0:
                never += 1
                continue
            if not cpu and not gpu:
                continue
            # TouchDesigner's own flags too: after a slow frame absTime.frame jumps
            # (measured: an operator cooking every frame read "2 frames ago" right
            # after the component was loaded), while cookedPreviousFrame stays true.
            recent = bool(age['cooked_recently'] or _flag(node, 'cookedThisFrame')
                          or _flag(node, 'cookedPreviousFrame'))
            age['cooked_recently'] = recent
            if recent:
                recent_cpu += cpu
                recent_gpu += gpu
            else:
                stale += 1
            rows.append({
                'path': node_path,
                'type': str(getattr(node, 'OPType', '') or ''),
                'family': node_family,
                'cpu_ms': round(cpu, 4),
                'gpu_ms': round(gpu, 4),
                'cpu_share': _share(cpu, budget),
                'gpu_share': _share(gpu, budget),
                'cook_abs_frame': age['cook_abs_frame'],
                'frames_since_cook': age['frames_since_cook'],
                'cooked_recently': age['cooked_recently'],
            })

        key = {'total': lambda r: r['cpu_ms'] + r['gpu_ms'],
               'cpu': lambda r: r['cpu_ms'], 'gpu': lambda r: r['gpu_ms']}[sort]
        rows.sort(key=lambda r: (-key(r), r['path']))
        for i, r in enumerate(rows):
            r['rank'] = i + 1
        page = rows[offset:offset + limit]

        # The components directly under the scope, each with the sum of the own
        # times of what was read inside it (itself included) that cooked recently.
        # Not childrenCPUCookTime: measured on 2025.33550 it keeps an old total
        # (its childrenCPUCookAbsFrame was 542 frames old while the children cooked
        # every frame).
        branches = []
        prefix = scope_path.rstrip("/") + "/"
        by_branch = {}
        for r in rows:
            if r['path'].startswith(prefix):
                head = prefix + r['path'][len(prefix):].split("/", 1)[0]
                by_branch.setdefault(head, []).append(r)
        try:
            for child in scope.findChildren(maxDepth=1):
                if not getattr(child, 'isCOMP', False):
                    continue
                child_path = str(getattr(child, 'path', ''))
                if scope_path == "/" and is_interface_path(child_path):
                    continue
                if bridge and child_path == bridge:
                    continue
                inside = by_branch.get(child_path, [])
                b_cpu = sum(r['cpu_ms'] for r in inside if r['cooked_recently'])
                b_gpu = sum(r['gpu_ms'] for r in inside if r['cooked_recently'])
                branches.append({'path': child_path, 'cpu_ms': round(b_cpu, 4),
                                 'gpu_ms': round(b_gpu, 4), 'cpu_share': _share(b_cpu, budget),
                                 'gpu_share': _share(b_gpu, budget),
                                 'operators': len(inside),
                                 'stale': sum(1 for r in inside if not r['cooked_recently'])})
        except Exception:  # noqa: BLE001 - the branch table is extra; never fail for it
            pass
        branches.sort(key=lambda b: (-(b['cpu_ms'] + b['gpu_ms']), b['path']))

        data = {
            'path': scope_path,
            'sort': sort,
            'cook_rate': rate if rate is None or rate != int(rate) else int(rate),
            'budget_ms': budget,
            'frame': getattr(getattr(td, 'absTime', None), 'frame', None),
            'scanned': scanned,
            'measured': len(rows),
            'never_cooked': never,
            'stale': stale,
            'recent_cpu_ms': round(recent_cpu, 4),
            'recent_gpu_ms': round(recent_gpu, 4),
            'recent_cpu_share': _share(recent_cpu, budget),
            'recent_gpu_share': _share(recent_gpu, budget),
            'rows': page,
            'offset': offset,
            'limit': limit,
            'returned': len(page),
            'left_out': max(len(rows) - offset - len(page), 0),
            'branches': branches[:10],
            'branches_left_out': max(len(branches) - 10, 0),
            'complete': complete,
            'interface_left_out': interface_left_out,
            'bridge_left_out': bridge_left_out,
            'bridge': bridge if bridge_left_out else None,
        }
        if offset + len(page) < len(rows):
            data['next_offset'] = offset + len(page)
        if fam:
            data['filter'] = {'family': fam}
        return {'success': True, 'data': data}

    def capture_network_layout(self, comp_path: str, depth: int = 1) -> Result:
        """
        Get network graph data (nodes + connections) for a COMP.

        Returns structured data about operator positions and connections,
        which can be used for visualization or analysis.

        Args:
            comp_path: Path to the COMP (e.g., "/project1")
            depth: How deep to search for children (default 1 = direct children, up to
                MAX_LAYOUT_DEPTH; anything else is refused)

        Returns:
            Result containing:
            - nodes: list of {name, path, type, family, x, y}
            - connections: list of {from_path, from_output, to_path, to_input},
              plus ``cross_comp`` (and ``via``, the In/Out operator) on a wire
              that crosses a COMP boundary, and ``kind: "comp"`` on a wire
              between COMP connectors (top/bottom)
            - node_count, connection_count
        """
        try:
            log_message(f"Capturing network layout: {comp_path}", LogLevel.INFO)

            levels = _whole_from_one(depth, MAX_LAYOUT_DEPTH)
            if levels is None:
                return {
                    'success': False,
                    'error': f"Invalid depth {depth!r}: use a whole number from 1 to "
                             f"{MAX_LAYOUT_DEPTH} (levels below {comp_path}). For what lies "
                             "deeper, ask for the layout of a component inside it."
                }

            comp = td.op(comp_path)
            if comp is None:
                return {
                    'success': False,
                    'error': f"COMP not found: {comp_path}"
                }

            # Verify it's a COMP (has children)
            if not hasattr(comp, 'findChildren'):
                return {
                    'success': False,
                    'error': f"Operator is not a COMP: {comp_path}"
                }

            nodes = []
            connections = []

            # Collect all child nodes.
            # B14 — `depth=N` is exact-depth in TD (only nodes at level N);
            # `maxDepth=N` is inclusive (levels 1..N). The tool's contract is inclusive.
            children = comp.findChildren(maxDepth=levels)
            for child in children:
                node_info = {
                    'name': child.name,
                    'path': child.path,
                    'type': child.OPType if hasattr(child, 'OPType') else str(type(child).__name__),
                    'family': child.family if hasattr(child, 'family') else '',
                    'x': child.nodeX if hasattr(child, 'nodeX') else 0,
                    'y': child.nodeY if hasattr(child, 'nodeY') else 0,
                    # Ticket 17 (MCP API 1.12.0): the tile and what it is docked to,
                    # so the client can name nodes that sit on top of each other
                    # (it uses the engine's node_layout.overlap_groups).
                    'w': getattr(child, 'nodeWidth', None),
                    'h': getattr(child, 'nodeHeight', None),
                    'docked_to': _dock_name(child),
                    'parent': _parent_path(child),
                }
                nodes.append(node_info)

            # Collect every wire into each node, with the output it leaves from.
            # A wire whose two ends have different parents is kept and flagged
            # (cross_comp), never dropped; so are the wires into and out of this
            # COMP itself (cross_comp "into"/"out_of", via its In/Out operator).
            seen = set()

            def add(entry):
                key = (entry['from_path'], entry['from_output'],
                       entry['to_path'], entry['to_input'])
                if key not in seen:
                    seen.add(key)
                    connections.append(entry)

            boundary = _boundary_wires(comp)
            # The same wire seen from inside (outside op -> In op, or Out op ->
            # outside op) is already one boundary entry.
            via_keys = {(b['from_path'], b['from_output'], b['via']) for b in boundary
                        if b['cross_comp'] == "into"}
            via_keys |= {(b['via'], b['to_path'], b['to_input']) for b in boundary
                         if b['cross_comp'] == "out_of"}
            for child in children:
                for entry in _wires_into(child):
                    if entry.get('cross_comp') is True and (
                            (entry['from_path'], entry['from_output'], entry['to_path']) in via_keys
                            or (entry['from_path'], entry['to_path'], entry['to_input']) in via_keys):
                        continue
                    add(entry)
            for entry in boundary:
                add(entry)

            log_message(
                f"Captured network layout: {len(nodes)} nodes, {len(connections)} connections",
                LogLevel.INFO
            )

            return {
                'success': True,
                'data': {
                    'comp_path': comp_path,
                    'nodes': nodes,
                    'connections': connections,
                    'node_count': len(nodes),
                    'connection_count': len(connections),
                }
            }

        except Exception as e:
            log_message(f"Error capturing network layout: {str(e)}", LogLevel.ERROR)
            return {
                'success': False,
                'error': f"Exception capturing network layout: {str(e)}"
            }


    # =========================================================================
    # Phase 3: Universal Op Viewer
    # =========================================================================

    def capture_op_viewer(
        self,
        operator_path: str,
        resolution=None,
        format: str = "jpeg",
        quality: float = 0.85,
        prime_only: bool = False,
    ) -> Result:
        """
        Capture ANY operator's viewer as an image (Universal Op Viewer).

        Uses OP Viewer TOP internally to capture the node viewer for any operator type.
        For DATs, returns text content instead of an image.

        W-B — the opviewerTOP render is PROGRESSIVE and needs a real frame boundary:
        pulled in the same frame it is wired, it only ever returns the blank/partial
        plateau (proven: 2 KB background, 7.5 KB axes; a POP point cloud never
        appears). So the op-viewer branch is a TWO-PHASE capture split across two MCP
        HTTP requests with a client-side (never TD-side) wait between them:
          * ``prime_only=True``  -> create+wire the temp viewer, prime it with one
            pull, return a handle (NO image). See ``_prime_op_viewer``.
          * ``pull_op_viewer(handle, ...)`` (a SECOND request, ~1 frame later) ->
            force-cook + saveByteArray, retry to size-stability, destroy the viewer.
        The direct families (TOP/DAT/CHOP) return their full result on the prime
        request (``two_phase`` absent), so the client renders them without a wait.
        SOPs go through the op-viewer path too (real image + geometry-info sidecar).

        Args:
            operator_path: Full path to any operator
            resolution: Longest side in pixels, or None / "original". A TOP is
                captured at its own size unless a smaller size is asked for
                (aspect kept, never enlarged, same scaler as capture_top_output);
                the op-viewer families render a square of this size (512 when
                none is given).
            format: Image format - "jpeg" or "png"
            quality: JPEG quality 0.1-1.0
            prime_only: op-viewer branch only — prime + return a handle (phase 1)
                instead of the legacy same-frame single-shot capture.

        Returns:
            Result containing:
            - For image: {type: 'image', image_base64, width, height, format, family}
            - For a primed viewer: {type: 'op_viewer_primed', two_phase: True, handle}
            - For text: {type: 'text', content, rows, cols, family}
        """
        try:
            log_message(f"Capturing op viewer: {operator_path} (prime_only={prime_only})", LogLevel.INFO)
            temp_viewers.remove_idle()

            target_op = td.op(operator_path)

            if target_op is None:
                return {'success': False, 'error': f"Operator not found: {operator_path}"}

            family = target_op.family if hasattr(target_op, 'family') else 'unknown'
            op_type = target_op.OPType if hasattr(target_op, 'OPType') else 'unknown'

            log_message(f"Operator family: {family}, type: {op_type}", LogLevel.DEBUG)

            if family == 'TOP':
                return self._capture_top_direct(target_op, resolution, format, quality)
            elif family == 'DAT':
                return self._capture_dat_data(target_op)
            elif family == 'CHOP':
                return self._capture_chop_data(target_op)
            else:
                # POP / SOP / MAT / COMP / unknown -> op-viewer render (two-phase
                # capable). SOPs render a real shaded, auto-framed image this way
                # (proven live 2026-07-14: box/torus render fully) — the old
                # text-only geometry info now rides along as a sidecar, like POPs.
                try:
                    resolution = _parse_capture_size(resolution) or 512
                except ValueError as e:
                    return {'success': False, 'error': str(e)}
                if prime_only:
                    return self._prime_op_viewer(target_op, resolution, format)
                # Legacy single-shot (kept for direct / no-phase HTTP callers). A POP
                # will under-render here (no frame boundary); the MCP client always
                # uses the two-phase path. Geometry info is merged either way.
                result = self._capture_via_opviewer(target_op, resolution, format, quality)
                if result.get('success') and isinstance(result.get('data'), dict):
                    self._merge_geo_info(result['data'], target_op, family)
                return result

        except Exception as e:
            log_message(f"Error in capture_op_viewer: {str(e)}", LogLevel.ERROR)
            return {'success': False, 'error': f"Exception in capture_op_viewer: {str(e)}"}

    def _capture_top_direct(self, top_op, resolution, format: str, quality: float) -> Result:
        """Capture a TOP directly, at the size asked for.

        The same capture as ``capture_top_output`` (temporary Select TOP scaler,
        longest side, aspect kept, never enlarged, removed on every path), with the
        op-viewer answer's ``type`` and ``family`` added. No size means the TOP's
        own size, as this branch always returned.
        """
        result = self.capture_top_output(
            top_op.path,
            resolution if resolution is not None else "original",
            format,
            quality,
        )
        if result.get('success') and isinstance(result.get('data'), dict):
            result['data'].update({'type': 'image', 'family': 'TOP'})
        return result

    def _capture_dat_data(self, dat_op) -> Result:
        """Capture a DAT's data - text content and table structure."""
        try:
            rows = dat_op.numRows if hasattr(dat_op, 'numRows') else 0
            cols = dat_op.numCols if hasattr(dat_op, 'numCols') else 0
            
            # Get text content
            text_content = dat_op.text if hasattr(dat_op, 'text') else ''
            
            # Build table data if it's a table DAT
            table_data = None
            if rows > 0 and cols > 0:
                table_data = []
                for r in range(min(rows, MAX_TABLE_ROWS)):
                    row_data = []
                    for c in range(min(cols, MAX_TABLE_COLUMNS)):
                        try:
                            cell = dat_op[r, c].val if dat_op[r, c] else ''
                            row_data.append(str(cell))
                        except:
                            row_data.append('')
                    table_data.append(row_data)

            cut = [f"the first {most:,} of {there:,} {what}" for there, most, what in (
                (rows, MAX_TABLE_ROWS, "rows"),
                (cols, MAX_TABLE_COLUMNS, "columns"),
                (len(text_content), MAX_DAT_TEXT, "characters of the text"),
            ) if there > most]
            return {
                'success': True,
                'data': {
                    'type': 'dat_data',
                    'family': 'DAT',
                    'operator_path': dat_op.path,
                    'dat_type': dat_op.OPType if hasattr(dat_op, 'OPType') else 'unknown',
                    'rows': rows,
                    'cols': cols,
                    'text': text_content[:MAX_DAT_TEXT],
                    'table': table_data,
                    'truncated': bool(cut),
                    **({'cut': "; ".join(cut)} if cut else {}),
                }
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _capture_chop_data(self, chop_op) -> Result:
        """Capture a CHOP's channel data."""
        try:
            num_chans = chop_op.numChans if hasattr(chop_op, 'numChans') else 0
            num_samples = chop_op.numSamples if hasattr(chop_op, 'numSamples') else 0
            sample_rate = chop_op.rate if hasattr(chop_op, 'rate') else 0
            
            # Build channel info
            channels = []
            whole = False   # the numbers of some channel are those of all its samples
            for i in range(num_chans):
                try:
                    chan = chop_op[i]
                    chan_info = {
                        'name': chan.name,
                        'index': i,
                        'current_value': chan.eval(),
                    }
                    # Get min/max if we have samples
                    if num_samples > 0:
                        array, vals = _channel_values(chan, num_samples)
                        if array is not None:
                            chan_info['min'] = float(array.min())
                            chan_info['max'] = float(array.max())
                            chan_info['avg'] = float(array.mean(dtype='float64'))
                        else:
                            chan_info['min'] = min(vals)
                            chan_info['max'] = max(vals)
                            chan_info['avg'] = sum(vals) / len(vals)
                        if array is not None or len(vals) == num_samples:
                            whole = True
                        else:
                            chan_info['min_max_avg_of'] = (
                                f"the first {len(vals):,} of {num_samples:,} samples")
                        # Include sample data for small CHOPs
                        if num_samples <= 100:
                            chan_info['samples'] = array.tolist() if array is not None else vals
                    channels.append(chan_info)
                except Exception as e:
                    channels.append({'name': f'chan{i}', 'error': str(e)})
            
            return {
                'success': True,
                'data': {
                    'type': 'chop_data',
                    'family': 'CHOP',
                    'operator_path': chop_op.path,
                    'chop_type': chop_op.OPType if hasattr(chop_op, 'OPType') else 'unknown',
                    'num_channels': num_chans,
                    'num_samples': num_samples,
                    'sample_rate': sample_rate,
                    # A channel these are not true of has a line of its own.
                    **({'min_max_avg_of': f"all {num_samples:,} samples"} if whole else {}),
                    'channels': channels
                }
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def _capture_via_opviewer(self, target_op, resolution: int, format: str, quality: float) -> Result:
        """Capture any operator using a temporary OP Viewer TOP."""
        temp_viewer = None
        try:
            parent = target_op.parent()
            family = target_op.family if hasattr(target_op, 'family') else 'unknown'

            temp_viewer = parent.create('opviewerTOP', _temp_viewer_name(target_op))
            temp_viewer.par.opviewer = target_op.path
            temp_viewer.par.resolutionw = resolution
            temp_viewer.par.resolutionh = resolution
            temp_viewer.cook(force=True)

            width, height = temp_viewer.width, temp_viewer.height
            if width == 0 or height == 0:
                return {'success': False, 'error': f"OP Viewer zero dimensions: {target_op.path}"}

            if format.lower() == 'png':
                file_ext, img_quality, mime_format = '.png', 1.0, 'png'
            else:
                file_ext, img_quality, mime_format = '.jpg', max(0.1, min(1.0, quality)), 'jpeg'

            img_bytes = temp_viewer.saveByteArray(file_ext, quality=img_quality)
            if img_bytes is None or len(img_bytes) == 0:
                return {'success': False, 'error': f"Failed via OP Viewer: {target_op.path}"}

            image_base64 = base64.b64encode(img_bytes).decode('utf-8')
            log_message(f"Captured {width}x{height} {mime_format} via OP Viewer for {family}: {target_op.path}", LogLevel.INFO)

            return {
                'success': True,
                'data': {
                    'type': 'image', 'image_base64': image_base64,
                    'width': width, 'height': height, 'format': mime_format,
                    'family': family, 'operator_path': target_op.path, 'bytes_raw': len(img_bytes)
                }
            }
        except Exception as e:
            log_message(f"Error in _capture_via_opviewer: {str(e)}", LogLevel.ERROR)
            return {'success': False, 'error': str(e)}
        finally:
            if temp_viewer is not None:
                temp_viewers.remove(temp_viewer)

    def _prime_op_viewer(self, target_op, resolution: int, format: str) -> Result:
        """Phase 1 of the two-phase capture: create+wire the temp OP Viewer TOP and
        prime it with one pull, returning a handle. Does NOT destroy — phase 2
        (``pull_op_viewer``) owns cleanup. On any error BEFORE a handle is returned
        the temp viewer is destroyed here so nothing leaks."""
        temp_viewer = None
        try:
            parent = target_op.parent()
            family = target_op.family if hasattr(target_op, 'family') else 'unknown'
            viewer_name = _temp_viewer_name(target_op)

            # Clean up a viewer for THIS target leaked by a prior aborted call so
            # create() does not auto-suffix (which would strand THIS one under a
            # different name). Scoped to the per-target name so we never destroy a
            # sibling capture's in-flight primed viewer (the cross-wire we fixed). A
            # node of another type with that name is somebody else's and stays.
            stale = parent.op(viewer_name)
            if stale is not None and getattr(stale, 'OPType', None) == 'opviewerTOP':
                temp_viewers.remove(stale)

            temp_viewer = parent.create('opviewerTOP', viewer_name)
            temp_viewer.par.opviewer = target_op.path
            temp_viewer.par.resolutionw = resolution
            temp_viewer.par.resolutionh = resolution
            try:
                temp_viewer.nodeX, temp_viewer.nodeY = target_op.nodeX, target_op.nodeY - 150
            except Exception:
                pass

            # Prime pull — kicks off the progressive render; the real frame boundary
            # happens during the client's wait before the phase-2 pull.
            temp_viewer.cook(force=True)
            primed_bytes = None
            try:
                file_ext = '.png' if format.lower() == 'png' else '.jpg'
                primed = temp_viewer.saveByteArray(file_ext)
                primed_bytes = len(primed) if primed else 0
            except Exception:
                primed_bytes = None

            return {
                'success': True,
                'data': {
                    'type': 'op_viewer_primed',
                    'two_phase': True,
                    'handle': temp_viewers.remember(temp_viewer),
                    'operator_path': target_op.path,
                    'family': family,
                    'primed_bytes': primed_bytes,
                }
            }
        except Exception as e:
            log_message(f"Error in _prime_op_viewer: {str(e)}", LogLevel.ERROR)
            # No handle was returned to the client -> destroy so nothing leaks.
            if temp_viewer is not None:
                temp_viewers.remove(temp_viewer)
            return {'success': False, 'error': str(e)}

    def pull_op_viewer(
        self,
        handle: str,
        operator_path: str = "",
        format: str = "jpeg",
        quality: float = 0.85,
        primed_bytes: Optional[int] = None,
    ) -> Result:
        """Phase 2 of the two-phase capture: pull the primed viewer to a stable byte
        size and encode it, then DESTROY the temp viewer in a finally-equivalent
        (leak-proof, including on error). ``operator_path`` is the ORIGINAL op — used
        to attach the geometry sidecar (POP/SOP) and report family. A ``handle`` that
        names no viewer phase 1 made is refused before anything is cooked or removed.

        W-B addendum: stability alone can be the SAME-FRAME plateau (blank 2.2 KB ->
        partial 7.5 KB axes pass; the content never appears without a UI frame after
        the prime — proven live). When ``primed_bytes`` is supplied and the converged
        size has not GROWN past it, the render has not crossed a frame boundary yet:
        return a retryable ``op_viewer_warming`` receipt and KEEP the viewer alive —
        the client owns the bounded retry (its final attempt omits primed_bytes to
        accept best-effort stability, which also preserves legacy-caller behavior)."""
        temp_viewer = temp_viewers.find(handle)
        if temp_viewer is None:
            return {'success': False, 'error': (
                f"Temp viewer handle not found: {handle}. A handle works while the viewer "
                "its first request made is there: one not used for a minute is removed at "
                "the next capture, and every one before a numbered save. Nothing was "
                "cooked or removed; capture the operator again.")}
        keep_alive = False
        try:
            if format.lower() == 'png':
                file_ext, img_quality, mime_format = '.png', 1.0, 'png'
            else:
                file_ext, img_quality, mime_format = '.jpg', max(0.1, min(1.0, quality)), 'jpeg'

            # Pull until the byte size stabilizes (progressive render converged).
            best = b''
            sizes = []
            for _ in range(_PULL_MAX_ATTEMPTS):
                temp_viewer.cook(force=True)
                chunk = temp_viewer.saveByteArray(file_ext, quality=img_quality) or b''
                sizes.append(len(chunk))
                if len(chunk) > len(best):
                    best = chunk
                # Two equal, non-zero pulls in a row => converged; stop.
                if len(sizes) >= 2 and sizes[-1] == sizes[-2] and sizes[-1] > 0:
                    break

            if not best:
                return {'success': False, 'error': f"OP Viewer produced no bytes: {operator_path or handle}"}

            try:
                prime_size = int(primed_bytes) if primed_bytes is not None else None
            except (TypeError, ValueError):
                prime_size = None
            if prime_size is not None and len(best) <= prime_size:
                keep_alive = True
                temp_viewers.remember(temp_viewer)  # in use: its minute starts again
                return {
                    'success': True,
                    'data': {
                        'type': 'op_viewer_warming',
                        'two_phase': True,
                        'handle': handle,
                        'operator_path': operator_path,
                        'primed_bytes': prime_size,
                        'pull_sizes': sizes,
                    },
                }

            width, height = temp_viewer.width, temp_viewer.height
            image_base64 = base64.b64encode(best).decode('utf-8')

            family = 'unknown'
            data = {
                'type': 'image',
                'image_base64': image_base64,
                'width': width,
                'height': height,
                'format': mime_format,
                'operator_path': operator_path or handle,
                'bytes_raw': len(best),
                'two_phase': True,
                'pulls': len(sizes),
                'pull_sizes': sizes,
            }

            orig = td.op(operator_path) if operator_path else None
            if orig is not None and getattr(orig, 'valid', False):
                family = orig.family if hasattr(orig, 'family') else 'unknown'
                self._merge_geo_info(data, orig, family)
            data['family'] = family

            log_message(
                f"Two-phase capture of {family} {operator_path or handle}: "
                f"{width}x{height}, {len(best)} bytes over {len(sizes)} pull(s) {sizes}",
                LogLevel.INFO,
            )
            return {'success': True, 'data': data}
        except Exception as e:
            log_message(f"Error in pull_op_viewer: {str(e)}", LogLevel.ERROR)
            return {'success': False, 'error': str(e)}
        finally:
            # Warming keeps the viewer alive for the client's retry; one the client
            # never comes back for is removed later (utils/temp_viewers.py).
            if not keep_alive:
                temp_viewers.remove(temp_viewer)

    @staticmethod
    def _read_count(geo_op, attr: str) -> int:
        """Read a geometry count that is a property on SOPs but a METHOD on POPs.

        Live 2026-07-14 (TD 099.2025.32820): POP ``numPoints`` is
        ``numPoints(delayed=False, max=False) -> int`` (GPU readback), so a bare
        attribute read passes ``hasattr`` and hands back the bound method, which
        the sidecar then serializes as its repr. The exact-count readback stall is
        acceptable here — the capture is already a blocking byte readback.
        """
        val = getattr(geo_op, attr, 0)
        try:
            return int(val() if callable(val) else val)
        except Exception:
            return 0

    @staticmethod
    def _read_bounds(geo_op) -> Optional[dict]:
        """The geometry's ``bounds()``, the method SOPs and POPs share; None when it
        cannot be read. Never ``computeBounds()``: on a POP it answers all zeros
        (measured in 2025.33070), and on a SOP it is deprecated."""
        try:
            b = geo_op.bounds()
            return {k: [getattr(b, k).x, getattr(b, k).y, getattr(b, k).z]
                    for k in ('min', 'max', 'center', 'size')}
        except Exception:
            return None

    def _capture_pop_info(self, pop_op) -> Result:
        """POP geometry info sidecar (clone of ``_capture_sop_info``).

        Report L9 — a POP capture should carry numPoints + bounds so the caller can
        verify a point cloud without a second ``poptoCHOP`` round-trip. Live-confirmed
        2026-07-14: ``numPoints`` is a method on POPs. Every read stays guarded: what
        cannot be read omits the field, never fails the sidecar.
        """
        try:
            num_points = self._read_count(pop_op, 'numPoints')

            bounds = self._read_bounds(pop_op)

            return {
                'success': True,
                'data': {
                    'type': 'geometry_info', 'family': 'POP', 'operator_path': pop_op.path,
                    'num_points': num_points, 'bounds': bounds,
                }
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def _merge_pop_info(self, data: dict, pop_op) -> None:
        """Merge the POP numPoints/bounds sidecar into an image-capture data dict."""
        info = self._capture_pop_info(pop_op)
        if info.get('success') and isinstance(info.get('data'), dict):
            d = info['data']
            data['num_points'] = d.get('num_points')
            if d.get('bounds') is not None:
                data['bounds'] = d['bounds']

    def _merge_sop_info(self, data: dict, sop_op) -> None:
        """Merge the SOP points/prims/bounds sidecar into an image-capture data dict."""
        info = self._capture_sop_info(sop_op)
        if info.get('success') and isinstance(info.get('data'), dict):
            d = info['data']
            data['num_points'] = d.get('num_points')
            data['num_prims'] = d.get('num_prims')
            data['num_vertices'] = d.get('num_vertices')
            if d.get('bounds') is not None:
                data['bounds'] = d['bounds']

    def _merge_geo_info(self, data: dict, orig, family: str) -> None:
        """Attach the family's geometry sidecar (POP/SOP) to an image data dict."""
        if family == 'POP':
            self._merge_pop_info(data, orig)
        elif family == 'SOP':
            self._merge_sop_info(data, orig)

    def _capture_sop_info(self, sop_op) -> Result:
        """Return info about a SOP (full render chain is Phase 3.3)."""
        try:
            num_points = self._read_count(sop_op, 'numPoints')
            num_prims = self._read_count(sop_op, 'numPrims')
            num_vertices = self._read_count(sop_op, 'numVertices')

            bounds = self._read_bounds(sop_op)

            return {
                'success': True,
                'data': {
                    'type': 'geometry_info', 'family': 'SOP', 'operator_path': sop_op.path,
                    'num_points': num_points, 'num_prims': num_prims, 'num_vertices': num_vertices,
                    'bounds': bounds, 'note': 'Full SOP rendering coming in Phase 3.3'
                }
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}


# Singleton instance for use by controllers
capture_service = CaptureService()

