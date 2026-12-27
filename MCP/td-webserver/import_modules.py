"""BOOTSTRAP — embedded inside mcp_webserver_base.tox as the ``import_modules`` DAT.

The component is STANDALONE: ``build_standalone_tox.py`` copies every file under
``modules/`` into the .tox as a Text DAT (inside its ``embedded`` COMP), so the
single .tox works when dragged in from anywhere, with nothing beside it.

Where the modules come from, first match wins:

1. a ``modules`` folder beside the component's External .tox file (a repo or an
   install tree: edit the files on disk, restart TouchDesigner, done);
2. the folder named by the ``TD_BUILDER_WEBSERVER_MODULES`` environment variable
   (either the ``modules`` folder itself or the folder that holds it);
3. the copy embedded in the .tox (whatever was on disk when it was generated).

Isolation. Other code in the same TouchDesigner process may already have loaded
modules under the same names: an OLDER webserver component, a user's own
``utils``, a pip-installed MCP SDK (also called ``mcp``). ``boot()`` therefore
reads the chosen source into memory, sets aside every cached module under its
top-level names, imports ALL of its modules eagerly through its own loader, and
then puts ``sys.path`` and ``sys.meta_path`` back exactly as they were:

- on success, modules that belong to a webserver (judged by where their files
  are) stay replaced by the new ones; any other module set aside gets its name
  back, except where a new module now holds the very same dotted name;
- on failure, every module under those names is restored, so an older component
  keeps working, and this component answers 503 with a sentence naming each
  place it looked and the error, instead of TouchDesigner's silent 404.

``setup()`` hands the controller object straight to this component's callbacks
DAT, so each component serves its own code, whatever ``sys.modules`` holds.

This on-disk file is the CANONICAL SOURCE for the embedded DAT text; the
generator copies it verbatim. ``setup()`` is the only function that touches
TouchDesigner (``parent()``, ``project``); everything else is plain Python and
unit-tested offline (tests/unit/test_webserver_standalone_boot.py).
"""

import importlib
import importlib.abc
import importlib.util
import ipaddress
import json
import os
import re
import sys
import traceback

MODULES_ENV = "TD_BUILDER_WEBSERVER_MODULES"
# The local-only lock (``utils/net_policy.py``), for the answer after a failed start.
LOCAL_ONLY_ENV = "TD_BUILDER_LIVE_LOCAL_ONLY"
# A folder counts as a webserver modules folder when this file is in it.
MARKER_FILE = "bootstrap_mcp.py"
# Inside the .tox: the COMP holding the module DATs, and its manifest DAT.
EMBEDDED_COMP = "embedded"
MANIFEST_DAT = "manifest"
# Path of the OpenAPI schema, relative to the modules folder.
SCHEMA_RELPATH = "td_server/openapi_server/openapi/openapi.yaml"
# The list of what only reads, in the embedded copy. On disk it is no file of the modules
# folder: it stands two folders above it (``MCP/live_tool_risk.json``).
RISK_RELPATH = "live_tool_risk.json"
# Files in the modules folder that boot() never imports: the legacy callbacks
# script (it is a WebServer DAT callbacks file, not a library module).
NOT_IMPORTED = ("mcp_webserver_script.py",)
# The controller the callbacks DAT serves.
CONTROLLER_MODULE = "mcp.controllers.api_controller"

_SKIP_DIRS = ("__pycache__",)
# The kinds of files the modules folder is made of. Anything else in it (Thumbs.db, an
# editor's backup) is somebody else's, and so is a hidden file (.DS_Store, ._name.py).
_MODULE_SUFFIXES = (".py", ".yaml")

_boot_result = None


# --------------------------------------------------------------------------------
# Where to look on disk
# --------------------------------------------------------------------------------


def candidate_dirs(externaltox, project_folder, environ):
	"""Ordered ``[(label, modules_dir)]`` of disk places to look for the modules.

	``externaltox`` may be relative: TouchDesigner resolves it against the project
	(.toe) folder, so do the same.
	"""
	candidates = []
	tox = (externaltox or "").strip()
	if tox:
		if not os.path.isabs(tox):
			tox = os.path.join(project_folder or os.getcwd(), tox)
		candidates.append(
			(
				"beside the component's External .tox file",
				os.path.join(os.path.dirname(os.path.abspath(tox)), "modules"),
			)
		)
	env = (environ.get(MODULES_ENV) or "").strip()
	if env:
		label = f"the {MODULES_ENV} environment variable"
		candidates.append((label, env))
		candidates.append((label, os.path.join(env, "modules")))
	return candidates


def find_disk_modules(candidates):
	"""Return ``(modules_dir or None, tried)``; ``tried`` lists every place checked."""
	tried = []
	for label, path in candidates:
		if os.path.isfile(os.path.join(path, MARKER_FILE)):
			return path, tried
		tried.append(f"{path} ({label})")
	return None, tried


def read_folder(folder):
	"""``{relpath: text}`` for every module file under ``folder`` (``/`` separators,
	sorted, CRLF folded to LF), skipping caches and files of any other kind. One that
	cannot be read is named in the error. Shared with the generator."""
	files = {}
	for dirpath, dirnames, filenames in os.walk(folder):
		dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
		for name in sorted(filenames):
			if name.startswith(".") or not name.endswith(_MODULE_SUFFIXES):
				continue
			full = os.path.join(dirpath, name)
			rel = os.path.relpath(full, folder).replace(os.sep, "/")
			try:
				with open(full, "r", encoding="utf-8") as f:
					files[rel] = f.read().replace("\r\n", "\n")
			except UnicodeDecodeError as e:
				raise ValueError(f"{full} is not UTF-8 text ({e.reason} at byte {e.start})") from e
	return dict(sorted(files.items()))


# --------------------------------------------------------------------------------
# Importing from memory
# --------------------------------------------------------------------------------


def module_names(files):
	"""Every importable dotted module name in ``{relpath: text}``, packages first."""
	names = set()
	for rel in files:
		if not rel.endswith(".py") or rel in NOT_IMPORTED:
			continue
		parts = rel[: -len(".py")].split("/")
		if parts[-1] == "__init__":
			parts = parts[:-1]
		for i in range(1, len(parts) + 1):
			names.add(".".join(parts[:i]))
	return sorted(names, key=lambda n: (n.count("."), n))


class ModuleSourceFinder(importlib.abc.MetaPathFinder, importlib.abc.InspectLoader):
	"""Imports modules from ``{relpath: source}`` (relpaths use ``/``).

	Used for both sources: the embedded copy, and a modules folder read into
	memory. Folders without an ``__init__.py`` become ordinary empty packages
	with a fixed ``__path__``, never namespace packages (those re-scan
	``sys.path`` and lose to any same-named regular package, such as a
	pip-installed MCP SDK). Modules get ``__file__`` under ``root``.
	"""

	def __init__(self, files, root):
		self._files = dict(files)
		self._root = root
		self._dirs = set()
		for rel in self._files:
			parts = rel.split("/")[:-1]
			for i in range(1, len(parts) + 1):
				self._dirs.add("/".join(parts[:i]))

	def _lookup(self, fullname):
		base = fullname.replace(".", "/")
		if base + "/__init__.py" in self._files:
			return base + "/__init__.py", True
		if base + ".py" in self._files and base + ".py" not in NOT_IMPORTED:
			return base + ".py", False
		if base in self._dirs:
			return base + "/__init__.py", True  # package with no __init__.py
		return None, False

	def _origin(self, rel):
		return os.path.join(self._root, *rel.split("/"))

	def find_spec(self, fullname, path=None, target=None):
		rel, is_pkg = self._lookup(fullname)
		if rel is None:
			return None
		origin = self._origin(rel)
		spec = importlib.util.spec_from_loader(
			fullname, self, origin=origin, is_package=is_pkg
		)
		spec.has_location = True  # sets __file__ = origin
		if is_pkg:
			spec.submodule_search_locations = [os.path.dirname(origin)]
		return spec

	def is_package(self, fullname):
		return self._lookup(fullname)[1]

	def get_source(self, fullname):
		rel, _ = self._lookup(fullname)
		if rel is None:
			raise ImportError(f"no module {fullname!r} in this source", name=fullname)
		return self._files.get(rel, "")

	def get_code(self, fullname):
		rel, _ = self._lookup(fullname)
		return self.source_to_code(self.get_source(fullname), self._origin(rel))

	def get_filename(self, fullname):
		rel, _ = self._lookup(fullname)
		return self._origin(rel)

	def read_text(self, relpath):
		"""Return a non-Python file of this source (e.g. the schema), or None."""
		return self._files.get(relpath)


def read_embedded(comp):
	"""Return ``(files, manifest)`` from the component's embedded COMP, or
	``(None, reason)`` when this .tox carries no embedded copy."""
	holder = comp.op(EMBEDDED_COMP) if comp is not None else None
	manifest_dat = holder.op(MANIFEST_DAT) if holder is not None else None
	if manifest_dat is None:
		return None, (
			f"no embedded copy inside this .tox (no '{EMBEDDED_COMP}/{MANIFEST_DAT}' DAT; "
			f"it predates the standalone build)"
		)
	manifest = json.loads(manifest_dat.text)
	files = {}
	for rel, dat_name in manifest.get("files", {}).items():
		dat = holder.op(dat_name)
		if dat is None:
			return None, f"the embedded copy is damaged: DAT '{dat_name}' for {rel} is missing"
		files[rel] = dat.text
	return files, manifest


# --------------------------------------------------------------------------------
# Keeping the process's import state intact
# --------------------------------------------------------------------------------


def _under(name, roots):
	return name.split(".", 1)[0] in roots


def belongs_to_a_webserver(module):
	"""True when ``module`` was loaded by a TD Builder webserver: by this loader,
	or from a folder (or a parent folder) holding ``bootstrap_mcp.py``.

	Used to decide which cached modules a new boot may replace for good; anything
	else (a user's own ``utils``, a pip MCP SDK) gets its name back."""
	if isinstance(getattr(module, "__loader__", None), ModuleSourceFinder):
		return True
	dirs = []
	file = getattr(module, "__file__", None)
	if file:
		dirs.append(os.path.dirname(file))
	dirs.extend(str(p) for p in (getattr(module, "__path__", None) or []))
	for d in dirs:
		for _ in range(4):  # mcp/controllers/x.py is three levels below the marker
			if os.path.isfile(os.path.join(d, MARKER_FILE)):
				return True
			parent = os.path.dirname(d)
			if parent == d:
				break
			d = parent
	return False


class ImportState:
	"""A snapshot of ``sys.path``, ``sys.meta_path`` and the ``sys.modules``
	entries under some top-level names, so a boot can undo itself."""

	def __init__(self, roots):
		self.roots = set(roots)
		self.path = list(sys.path)
		self.meta_path = list(sys.meta_path)
		self.modules = {k: m for k, m in sys.modules.items() if _under(k, self.roots)}

	def set_aside(self):
		"""Remove every cached module under the roots (they stay in ``self.modules``)."""
		for key in list(self.modules):
			sys.modules.pop(key, None)

	def restore_machinery(self):
		sys.path[:] = self.path
		sys.meta_path[:] = self.meta_path

	def restore_all(self):
		"""Undo a failed boot: machinery and every module under the roots."""
		self.restore_machinery()
		for key in [k for k in sys.modules if _under(k, self.roots)]:
			del sys.modules[key]
		sys.modules.update(self.modules)

	def give_back_foreign(self):
		"""After a successful boot: return names to modules that are not a
		webserver's, unless a new module now holds that exact dotted name and the
		name is not top-level (the new code needs its submodules by name; a bare
		``utils`` or ``mcp`` goes back to its owner)."""
		for key, module in self.modules.items():
			if belongs_to_a_webserver(module):
				continue
			if key in sys.modules and "." in key:
				continue
			sys.modules[key] = module


# --------------------------------------------------------------------------------
# Boot
# --------------------------------------------------------------------------------


def boot(
	candidates,
	embedded_files=None,
	embedded_manifest=None,
	embedded_root=None,
	embedded_missing=None,
):
	"""Load the modules from the first working source and return the controller.

	``embedded_missing`` is the reason there is no embedded copy (for the message).
	Returns ``{ok, source, path, message, controller}``. Never raises: on failure
	``controller`` answers every route with 503 and, to a caller on this computer, the
	reason, and the process's
	import state is exactly as it was before the call.
	"""
	modules_path, tried = find_disk_modules(candidates)
	state = None
	try:
		if modules_path is not None:
			files = read_folder(modules_path)
			root = modules_path
			source = {"kind": "disk", "path": modules_path}
		elif embedded_files:
			files = embedded_files
			root = embedded_root
			built_from = (embedded_manifest or {}).get("built_from", "unknown")
			source = {"kind": "embedded", "path": embedded_root, "built_from": built_from}
		else:
			looked = "; ".join(tried) if tried else "no folder on disk was named"
			raise ModuleNotFoundError(
				f"modules folder not found. Fix: put the 'modules' folder beside the .tox, "
				f"set {MODULES_ENV} to it, or use a standalone .tox made by "
				f"build_standalone_tox.py; then restart TouchDesigner. Looked in: {looked}; "
				f"and {embedded_missing or 'this .tox has no embedded copy'}."
			)
		names = module_names(files)
		state = ImportState({n.split(".", 1)[0] for n in names})
		state.set_aside()
		finder = ModuleSourceFinder(files, root)
		sys.meta_path.insert(0, finder)
		bootstrap = importlib.import_module("bootstrap_mcp")
		# Only from the embedded copy, whose bootstrap_mcp is of this version: one on disk
		# can be older and take no such argument.
		risk_text = finder.read_text(RISK_RELPATH)
		more = {} if risk_text is None else {"risk_text": risk_text}
		bootstrap.setup(
			root, schema_text=finder.read_text(SCHEMA_RELPATH), source=source, **more)
		# Import EVERYTHING now: some modules import others lazily at request
		# time, and by then this loader is off sys.meta_path again.
		for name in names:
			importlib.import_module(name)
		controller = sys.modules[CONTROLLER_MODULE].api_controller_openapi
	except Exception as e:  # noqa: BLE001 — boot must always leave a responder
		if state is not None:
			state.restore_all()
		if modules_path is not None:
			where = f" from {modules_path}"
		elif embedded_files:
			where = " from the copy embedded in the .tox"
		else:
			where = ""
		message = (
			f"TD Builder webserver failed to load{where}: {e.__class__.__name__}: {e}"
		)
		_print_banner(message, traceback.format_exc())
		return {
			"ok": False,
			"source": None,
			"path": modules_path,
			"message": message,
			"controller": FailureController(message, _without_folders(e)),
		}

	state.restore_machinery()
	state.give_back_foreign()
	print(f"[MCP] webserver modules loaded {_describe(source)}")
	return {
		"ok": True,
		"source": source["kind"],
		"path": source["path"],
		"message": None,
		"controller": controller,
	}


def _describe(source):
	if source["kind"] == "disk":
		return f"from disk: {source['path']}"
	return f"from the copy embedded in the .tox (built from {source['built_from']})"


def _print_banner(message, tb):
	print("=" * 64)
	print("[MCP][ERROR] " + message)
	print("[MCP][ERROR] every route will answer 503 until this is repaired.")
	print(tb.rstrip())
	print("=" * 64)


def _without_folders(error):
	"""What went wrong, up to the first path in it."""
	said, *path = re.split(r"[A-Za-z]:[\\/]|[\\/]", str(error), maxsplit=1)
	return f"{error.__class__.__name__}: {said}" + ("..." if path else "")


def _listens_on_this_computer(webServerDAT):
	"""Whether the server's Local Address is this computer's own address and nothing else
	(``utils/net_policy.py``, ``is_own_address``). No where that cannot be read."""
	try:
		value = webServerDAT.par.localaddress.eval()
		address = ipaddress.ip_address(value)
		return (isinstance(value, str) and "%" not in value and address.is_loopback
				and getattr(address, "ipv4_mapped", None) is None)
	except Exception:  # noqa: BLE001
		return False


def _host_is_this_computer(text, a_name_will_do=False):
	"""Whether "address", "address:port" or "[address]:port" is a loopback address."""
	host = str(text or "").strip()
	if host.startswith("["):
		host = host[1:].split("]", 1)[0]
	elif host.count(":") == 1:
		host = host.split(":", 1)[0]
	if a_name_will_do and host.lower() == "localhost":
		return True
	try:
		address = ipaddress.ip_address(host.split("%", 1)[0])
	except ValueError:
		return False
	return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def _asked_from_this_computer(request):
	"""Whether a program on this computer asks, and no web page (it sends an Origin, or the
	name of its own server as Host). The same rule as ``utils/net_policy.py``, which cannot
	be loaded here: this answers when the modules did not start."""
	headers = {str(k).lower(): v for k, v in request.items()}
	headers.update(
		{str(k).lower(): v for k, v in (request.get("headers") or {}).items()}
		if isinstance(request.get("headers"), dict) else {})
	return (
		_host_is_this_computer(request.get("clientAddress"))
		and not str(headers.get("origin") or "").strip()
		and (not str(headers.get("host") or "").strip()
			 or _host_is_this_computer(headers["host"], a_name_will_do=True)))


class FailureController:
	"""Stand-in for ``api_controller_openapi``: answers every route with 503.

	No token is checked here, and the reason names folders: they go out only to a caller on
	this computer (ticket 200) and while the server listens on this computer's own address;
	else such a caller gets the reason without them. With the local-only lock on all others
	get a refusal and not even that the start failed."""

	def __init__(self, message, without_folders=""):
		self.message = message
		self.without_folders = without_folders

	def onHTTPRequest(self, webServerDAT, request, response):
		error = self.message
		response["statusCode"] = 503
		response["statusReason"] = "Service Unavailable"
		try:
			here = _asked_from_this_computer(request)
		except Exception:  # noqa: BLE001 - always answer
			here = False
		own = _listens_on_this_computer(webServerDAT)
		if not (here and own):
			error = "TD Builder webserver failed to load; see the textport."
			if here and self.without_folders:
				error = (f"TD Builder webserver failed to load: {self.without_folders} "
						 "(the textport has the whole message)")
			if os.environ.get(LOCAL_ONLY_ENV, "").strip().lower() in ("1", "true", "yes", "on"):
				response["statusCode"] = 403
				response["statusReason"] = "Forbidden"
				error = (
					"Forbidden: this TouchDesigner answers callers on its own machine only "
					f"({LOCAL_ONLY_ENV} is set)" + ("." if own else ", and the Local Address of "
					"its Web Server DAT is not 127.0.0.1, so it answers nobody."))
		response["headers"] = {"Content-Type": "application/json"}
		response["data"] = json.dumps(
			{
				"success": False,
				"data": None,
				"error": error,
				"errorCategory": "EXTERNAL",
			}
		)
		return response


def setup():
	"""TouchDesigner entry point, called by the callbacks DAT. Idempotent.

	Returns the boot result; its ``controller`` serves this component's routes."""
	global _boot_result
	if _boot_result is not None:
		return _boot_result
	comp = parent()  # noqa: F821 — TouchDesigner builtin in DAT modules
	try:
		externaltox = comp.par.externaltox.eval()
	except Exception:  # noqa: BLE001
		externaltox = ""
	try:
		project_folder = project.folder  # noqa: F821 — TouchDesigner builtin
	except Exception:  # noqa: BLE001
		project_folder = ""
	candidates = candidate_dirs(externaltox, project_folder, os.environ)

	files = manifest = missing = None
	if find_disk_modules(candidates)[0] is None:
		try:
			files, manifest = read_embedded(comp)
		except Exception as e:  # noqa: BLE001
			files, manifest = None, f"the embedded copy could not be read: {e}"
		if files is None:
			files, manifest, missing = None, None, manifest  # read_embedded's reason
	base = os.path.dirname(externaltox) if externaltox else (project_folder or os.getcwd())
	embedded_root = os.path.join(base, "modules [embedded in .tox]")
	_boot_result = boot(candidates, files, manifest, embedded_root, missing)
	return _boot_result
