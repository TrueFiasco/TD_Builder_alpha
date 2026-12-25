"""Ticket 10: the webserver component works as ONE standalone .tox.

Covers the embedded bootstrap (``MCP/td-webserver/import_modules.py``), the
callbacks DAT (``webserver_callbacks.py``), the schema hand-off in
``modules/bootstrap_mcp.py`` and the generator (``build_standalone_tox.py``):

- where the modules are looked for, in order (beside the .tox, env var, embedded);
- the embedded copy really boots the real controller (auth answers 401);
- a missing or broken module answers 503 with a sentence instead of
  TouchDesigner's silent 404;
- isolation in a shared process: an OLDER webserver already loaded, a user's own
  ``utils``, a pip-style ``mcp`` package; a failed boot restores everything; the
  README's undo snippet puts the old component's modules back;
- the generated .tox.dir carries every module file verbatim.

Booting imports the td-webserver ``mcp`` package, which would shadow the MCP SDK
in this pytest process, so every boot runs in a child Python process with
MagicMock ``td``/``tdu`` stubs. No TouchDesigner or knowledge base needed. The
child processes start before their tests, side by side (``boots``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WEBSERVER = REPO / "MCP" / "td-webserver"
MODULES = WEBSERVER / "modules"
README = WEBSERVER / "README.md"
# The webserver's MCP API version (modules/utils/version.py); bump both together.
MCP_API_VERSION = "1.27.0"


def _load(name: str, path: Path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


boot_mod = _load("td_webserver_import_modules_undertest", WEBSERVER / "import_modules.py")
gen = _load("td_webserver_build_standalone_tox_undertest", WEBSERVER / "build_standalone_tox.py")


# --------------------------------------------------------------------------------
# Child-process harness
# --------------------------------------------------------------------------------

_PRELUDE = textwrap.dedent(
	"""
	import json, os, sys
	from unittest import mock
	sys.modules["td"] = mock.MagicMock(name="td")
	sys.modules["tdu"] = mock.MagicMock(name="tdu")
	import importlib.util
	spec = importlib.util.spec_from_file_location("import_modules", sys.argv[1])
	im = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(im)
	sys.path.insert(0, sys.argv[2])
	import build_standalone_tox as gen
	ROOTS = ("bootstrap_mcp", "mcp", "utils")
	EMBEDDED_ROOT = os.path.join(os.getcwd(), "modules [embedded in .tox]")
	import types

	class Par:
		def __init__(self, value=""):
			self.val = value
		def eval(self):
			return self.val

	class Dat:
		# Stand-in for the Web Server DAT: its parameters and its storage.
		def __init__(self, address=""):
			self.par = types.SimpleNamespace(localaddress=Par(address), port=Par(9981))
			self.storage = {}
		def store(self, key, value):
			self.storage[key] = value
		def fetch(self, key, default=None, search=True, storeDefault=False):
			return self.storage.get(key, default)
		def unstore(self, *keys):
			for key in keys:
				self.storage.pop(key, None)

	OWN = Dat("127.0.0.1")      # a server that listens on this computer's own address

	def request(controller, path="/api/td/nodes", method="GET"):
		req = {"method": method, "uri": path, "pars": {}, "data": "",
			   "clientAddress": "127.0.0.1:53548"}
		resp = controller.onHTTPRequest(OWN, req, {})
		return resp.get("statusCode"), json.loads(resp.get("data") or "null")

	def ours(result):
		return {k: v for k, v in result.items() if k != "controller"}

	def boot_embedded(files=None):
		files = files if files is not None else gen.collect_module_files()
		return im.boot([], files, {"built_from": "test build"}, EMBEDDED_ROOT)

	def load_old(old_modules):
		# What the OLD thin bootstrap did: append the folder, import by name.
		sys.path += [old_modules, os.path.join(old_modules, "td_server")]
		import bootstrap_mcp
		bootstrap_mcp.setup(old_modules)
		from mcp.controllers.api_controller import api_controller_openapi
		return api_controller_openapi

	def webserver_modules():
		return {k: id(m) for k, m in sys.modules.items() if k.split(".", 1)[0] in ROOTS}
	"""
)


# Settings of this machine a child boot must not see (ticket 35: the read-only one
# was cleared under a wrong name, so with read-only mode set the boots failed).
_CLEARED_FOR_CHILD = (
	"TD_BUILDER_LIVE_READONLY",
	"TD_BUILDER_LIVE_LOCAL_ONLY",  # the lock tests switch it on themselves
	"TD_BUILDER_LIVE_UNDO",
	"TD_BUILDER_LIVE_MAX_REQUEST_BYTES",
	"TD_LIVE_TOOL_RISK_FILE",
)


def _child_env(environment=os.environ) -> dict:
	env = dict(environment)
	env["TD_API_TOKEN"] = "test-token"  # never write ~/.td_builder/api_token
	env.pop(boot_mod.MODULES_ENV, None)
	for name in _CLEARED_FOR_CHILD:
		env.pop(name, None)
	return env


def test_child_boots_never_see_this_machines_live_settings(monkeypatch):
	"""Ticket 35: the names cleared are the ones the component reads."""
	tier_policy = _load("td_webserver_tier_policy_undertest",
	                    MODULES / "mcp" / "controllers" / "tier_policy.py")
	assert tier_policy.READONLY_ENV in _CLEARED_FOR_CHILD
	for name in _CLEARED_FOR_CHILD:
		monkeypatch.setenv(name, "1")
	env = _child_env()
	assert not set(_CLEARED_FOR_CHILD) & set(env)


def boots(body, before=""):
	"""Mark a test with the script it reads the answer of: ``body``, or what ``body`` makes
	of the test's folder. It runs in a child process, before the test and beside the ones
	of the file's other tests (``ahead``, ticket 178)."""
	def start(folder, environment):
		text = body(folder) if callable(body) else body
		script = folder / "child.py"
		script.write_text(_PRELUDE + before + textwrap.dedent(text), encoding="utf-8")
		# -S: no site-packages, like TouchDesigner's Python (which has no MCP SDK). The
		# SDK case is covered by a pip-style `mcp` package in the user-modules test.
		return subprocess.run(
			[sys.executable, "-S", str(script), str(WEBSERVER / "import_modules.py"), str(WEBSERVER)],
			capture_output=True, text=True, timeout=120, env=_child_env(environment), cwd=str(folder),
		)
	return pytest.mark.ahead(job=start)


@pytest.fixture
def out(ahead) -> dict:
	"""What the test's script printed last: one JSON line."""
	assert ahead.returncode == 0, ahead.stdout + ahead.stderr
	return json.loads(ahead.stdout.strip().splitlines()[-1])


def _old_modules(folder: Path) -> Path:
	"""An OLDER webserver tree: today's files, but the pre-standalone
	``bootstrap_mcp.setup(modules_path)`` signature and a marked version."""
	old = folder / "old_install" / "modules"
	shutil.copytree(MODULES, old, ignore=shutil.ignore_patterns("__pycache__"))
	boot_py = old / "bootstrap_mcp.py"
	src = boot_py.read_text(encoding="utf-8")
	src = re.sub(r"def setup\(modules_path[^)]*\):", "def setup(modules_path):", src)
	src = src.replace("if schema_text is not None:", "if False:")
	src = src.replace("mcp.live_tool_risk_text = risk_text", "")
	src = src.replace("mcp.modules_source = dict(source) if source else", "mcp.modules_source =")
	boot_py.write_text(src, encoding="utf-8")
	ver = old / "utils" / "version.py"
	ver_text = ver.read_text(encoding="utf-8")
	ver.write_text(ver_text.replace(f'"{MCP_API_VERSION}"', '"0.0-old"'), encoding="utf-8")
	return old


@pytest.fixture
def old_modules(tmp_path):
	"""Where the test's script made its ``_old_modules``."""
	ver_text = (MODULES / "utils" / "version.py").read_text(encoding="utf-8")
	assert f'"{MCP_API_VERSION}"' in ver_text, "bump MCP_API_VERSION in this test too"
	return tmp_path / "old_install" / "modules"


# --------------------------------------------------------------------------------
# Where the modules are looked for
# --------------------------------------------------------------------------------


def test_candidates_absolute_tox_then_env(tmp_path):
	tox = tmp_path / "dev" / "mcp_webserver_base.tox"
	env = {boot_mod.MODULES_ENV: str(tmp_path / "repo")}
	got = [p for _, p in boot_mod.candidate_dirs(str(tox), "C:/elsewhere", env)]
	assert got == [
		str(tmp_path / "dev" / "modules"),
		str(tmp_path / "repo"),
		os.path.join(str(tmp_path / "repo"), "modules"),
	]


def test_candidates_relative_tox_resolves_against_project_folder(tmp_path):
	got = boot_mod.candidate_dirs("dev/mcp_webserver_base.tox", str(tmp_path), {})
	assert [p for _, p in got] == [str(tmp_path / "dev" / "modules")]


def test_candidates_empty_when_nothing_named():
	assert boot_mod.candidate_dirs("", "", {}) == []


def test_find_disk_modules_first_with_marker_wins(tmp_path):
	empty, real = tmp_path / "a", tmp_path / "b"
	empty.mkdir()
	real.mkdir()
	(real / boot_mod.MARKER_FILE).write_text("", encoding="utf-8")
	path, tried = boot_mod.find_disk_modules([("first", str(empty)), ("second", str(real))])
	assert path == str(real)
	assert tried == [f"{empty} (first)"]


def test_module_names_cover_packages_and_skip_the_legacy_callbacks():
	names = boot_mod.module_names(boot_mod.read_folder(str(MODULES)))
	assert names[:3] == ["bootstrap_mcp", "mcp", "utils"]
	assert "mcp.controllers.api_controller" in names and "utils.glsl" in names
	assert "mcp_webserver_script" not in names


class _Dat:
	def __init__(self, text):
		self.text = text


class _Comp:
	def __init__(self, children):
		self._children = children

	def op(self, name):
		return self._children.get(name)


def test_read_embedded_round_trip():
	holder = _Comp({"manifest": _Dat(json.dumps({"files": {"a/b.py": "a_b_py"}, "built_from": "x"})),
	                "a_b_py": _Dat("X = 1\n")})
	files, manifest = boot_mod.read_embedded(_Comp({"embedded": holder}))
	assert files == {"a/b.py": "X = 1\n"}
	assert manifest["built_from"] == "x"


def test_read_embedded_reports_an_old_thin_tox():
	files, reason = boot_mod.read_embedded(_Comp({}))
	assert files is None
	assert "no embedded copy" in reason


# --------------------------------------------------------------------------------
# Booting (child processes)
# --------------------------------------------------------------------------------


@boots(
		"""
		r = boot_embedded()
		import mcp
		print(json.dumps({
			"result": ours(r),
			"source": mcp.modules_source,
			"paths": len(mcp.openapi_schema.get("paths", {})),
			"schema_error": mcp.schema_load_error,
			"mcp_file": sys.modules["mcp.controllers.api_controller"].__file__,
			"unauth": request(r["controller"])[0],
		}))
		""")
def test_embedded_copy_boots_the_real_controller(out):
	assert out["result"]["ok"] is True, out
	assert out["result"]["source"] == "embedded"
	assert out["source"]["built_from"] == "test build"
	assert out["paths"] >= 5 and out["schema_error"] is None
	assert "modules [embedded in .tox]" in out["mcp_file"]
	assert out["unauth"] == 401  # the real controller: auth is enforced


@boots(
		"""
		import types
		td = sys.modules["td"]
		td.app = types.SimpleNamespace(version="099", build="2025.1", osName="W", osVersion="10")
		td.project = types.SimpleNamespace(name="show.3.toe", folder="D:/work", cookRate=60)
		td.root = types.SimpleNamespace(time=types.SimpleNamespace(frame=7, rate=60, play=True))
		r = boot_embedded()
		c = r["controller"]
		def info(headers):
			req = {"method": "GET", "uri": "/api/td/server/td", "pars": {}, "data": "", **headers}
			resp = c.onHTTPRequest(None, req, {})
			data = json.loads(resp.get("data"))["data"]
			return resp.get("statusCode"), data["project"], data.get("timeline")
		print(json.dumps({
			"tokenless": info({}),
			"with_token": info({"Authorization": "Bearer test-token"}),
		}))
		""")
def test_public_info_route_gives_the_open_project_only_with_the_token(out):
	"""get_td_info's route answers without a token ("is TouchDesigner up"); which
	project file is open, and the timeline, are only for a caller with the token."""
	code, project, timeline = out["tokenless"]
	assert code == 200 and set(project) == {"withheld"} and timeline is None
	code, project, timeline = out["with_token"]
	assert code == 200 and project["name"] == "show.3.toe" and project["saveNumber"] == 3
	assert timeline == {"frame": 7, "rate": 60, "playing": True, "cookRate": 60}


# --------------------------------------------------------------------------------
# Read-only mode (TD_BUILDER_LIVE_READONLY), through the real controller (ticket 196).
# The decision by itself is unit-tested in test_live_tool_risk.py.
# --------------------------------------------------------------------------------

_READ_ONLY = textwrap.dedent(
	"""
	os.environ["TD_BUILDER_LIVE_READONLY"] = "1"

	def asked(controller, method, path, query=None, body=""):
		req = {"method": method, "uri": path, "pars": query or {}, "data": body,
			   "Authorization": "Bearer test-token"}
		resp = controller.onHTTPRequest(None, req, {})
		return resp["statusCode"], json.loads(resp.get("data") or "null")

	def matrix(controller):
		# {operation: (status, error)} of one request to every route there is. What is let
		# through goes no further: a handler could loop over a stand-in for ever.
		controller.router.route_request = lambda *request: {"success": True, "data": {}}
		out = {}
		for route in controller.router.routes:
			path = route.path_pattern.replace("{className}", "OP")
			code, data = asked(controller, route.method, path)
			out[route.operation_id] = (code, (data or {}).get("error"))
		return out
	"""
)


def _the_matrix_is_right(answers):
	classes = {op: row["class"] for op, row in
			   json.loads(gen.RISK_FILE.read_text(encoding="utf-8"))["operations"].items()}
	assert set(answers) == set(classes)
	blocked = {op for op, (code, _) in answers.items() if code == 403}
	assert blocked == {op for op, cls in classes.items() if cls != "READ_ONLY"}


@boots(_READ_ONLY + textwrap.dedent("""
		print(json.dumps(matrix(boot_embedded()["controller"])))
		"""))
def test_read_only_mode_works_in_the_embedded_copy(out):
	"""The list of what only reads was a file beside the repository's ``MCP`` folder, so the
	component on its own refused every request, reads too."""
	_the_matrix_is_right(out)


@boots(_READ_ONLY + textwrap.dedent("""
		r = im.boot([("disk", os.path.join(os.path.dirname(sys.argv[1]), "modules"))])
		assert r["source"] == "disk", r
		print(json.dumps(matrix(r["controller"])))
		"""))
def test_read_only_mode_works_with_the_modules_on_disk(out):
	_the_matrix_is_right(out)


@boots(_READ_ONLY + textwrap.dedent("""
		with open("mine.json", "w", encoding="utf-8") as f:
			json.dump({"operations": {"get_nodes": {"class": "DESTRUCTIVE"},
									  "exec_python_script": {"class": "READ_ONLY"}}}, f)
		os.environ["TD_LIVE_TOOL_RISK_FILE"] = os.path.abspath("mine.json")
		print(json.dumps(matrix(boot_embedded()["controller"])))
		"""))
def test_a_list_of_ones_own_wins_over_the_embedded_one(out):
	assert [op for op, (code, _) in out.items() if code != 403] == ["exec_python_script"]


@boots(_READ_ONLY + textwrap.dedent("""
		import contextlib, io
		files = gen.collect_module_files()
		del files[im.RISK_RELPATH]
		said = io.StringIO()
		with contextlib.redirect_stdout(said):
			controller = boot_embedded(files)["controller"]
		print(json.dumps({"said": said.getvalue(), "answers": matrix(controller)}))
		"""))
def test_a_missing_list_is_said_at_the_start_and_in_every_refusal(out):
	assert {code for code, _ in out["answers"].values()} == {403}
	for words in [out["said"]] + [error for _, error in out["answers"].values()]:
		assert "TD_LIVE_TOOL_RISK_FILE" in words and "not found" in words


@boots(_READ_ONLY + textwrap.dedent("""
		for name, text in (("runs_when_loaded", "open('ran.txt', 'w').close()"),
						   ("leaves_when_loaded", "raise SystemExit(3)")):
			with open(name + ".py", "w", encoding="utf-8") as f:
				f.write(text)
		sys.path.insert(0, os.getcwd())
		sys.dont_write_bytecode = True
		import types
		class Clipboard:
			@property
			def clipboard(self):
				raise AssertionError("the clipboard was read")
		class Mod:
			def __getattr__(self, name):
				raise AssertionError("a DAT was loaded")
		class OP:
			"An operator."
		td = types.ModuleType("td"); td.OP, td.ui, td.mod = OP, Clipboard(), Mod()
		controller = boot_embedded()["controller"]
		sys.modules["mcp.services.api_service"].td = td
		def help_of(name):
			code, data = asked(controller, "GET", "/api/td/modules/help", {"moduleName": name})
			return code, bool(data.get("success")), data.get("error")
		names = ("json", "td", "td.OP", "OP", "runs_when_loaded", "td.mod.text1", "td.ui.clipboard")
		out = {"on": {n: help_of(n) for n in names}, "ran": os.path.exists("ran.txt")}
		out["leaves, on"] = help_of("leaves_when_loaded")
		os.environ["TD_BUILDER_LIVE_READONLY"] = ""
		out["leaves, off"] = help_of("leaves_when_loaded")
		out["off"] = help_of("runs_when_loaded")
		out["ran, off"] = os.path.exists("ran.txt")
		print(json.dumps(out))
		"""))
def test_with_the_mode_on_help_loads_no_module_and_reads_no_live_object(out):
	on = out["on"]
	assert all(code == 200 for code, _, _ in on.values())
	assert [name for name, (_, good, _) in on.items() if good] == ["json", "td", "td.OP", "OP"]
	assert out["ran"] is False
	assert "read-only mode" in on["runs_when_loaded"][2] and "not loaded" in on["runs_when_loaded"][2]
	assert "read-only mode" in on["td.mod.text1"][2]
	assert out["leaves, on"][:2] == [200, False]
	# With the mode off a module is loaded for its help, as before.
	assert out["off"][1] is True and out["ran, off"] is True
	assert out["leaves, off"][:2] == [200, False] and "SystemExit" in out["leaves, off"][2]


# --------------------------------------------------------------------------------
# The local-only lock (TD_BUILDER_LIVE_LOCAL_ONLY), through the real controller.
# The policy itself is unit-tested in test_live_local_only.py.
# --------------------------------------------------------------------------------

_LOCK_HELPERS = textwrap.dedent(
	"""
	import types
	td = sys.modules["td"]
	td.app = types.SimpleNamespace(version="099", build="2025.1", osName="W", osVersion="10")
	td.project = types.SimpleNamespace(name="show.3.toe", folder="D:/work", cookRate=60)
	td.root = types.SimpleNamespace(time=types.SimpleNamespace(frame=7, rate=60, play=True))
	LOCK = "TD_BUILDER_LIVE_LOCAL_ONLY"
	TOKEN = {"Authorization": "Bearer test-token"}
	# What TouchDesigner 2025.33070 hands the callback: "ip:port".
	LOCAL, NETWORK = "127.0.0.1:53548", "192.168.1.20:53549"

	def call(c, client, headers=None, path="/api/td/server/td", dat=None):
		req = {"method": "GET", "uri": path, "pars": {}, "data": ""}
		if client is not None:
			req["clientAddress"] = client
		req.update(headers or {})
		resp = c.onHTTPRequest(dat, req, {})
		body = json.loads(resp.get("data") or "null") or {}
		return [resp.get("statusCode"), body.get("error") or "", body.get("hint") or ""]
	"""
)


@boots(
		"""
		c = boot_embedded()["controller"]
		def post(path, data, method="POST"):
			req = {"method": method, "uri": path, "pars": {}, "data": data,
				   "clientAddress": LOCAL, **TOKEN}
			return json.loads(c.onHTTPRequest(None, req, {})["data"])["error"]
		routes = [("/api/nodes", "POST"), ("/api/nodes/detail", "PATCH"),
				  ("/api/td/server/exec", "POST"), ("/api/feedback/capture/top", "POST"),
				  ("/api/td/server/save", "POST")]
		print(json.dumps({
			"cut": [post(p, '{"nodePath": "/project1/a", "secret', m) for p, m in routes],
			"list": post("/api/nodes", b'[1, 2]'),
			"text": post("/api/nodes", '"{}"'),
			"none": post("/api/nodes", ""),
			"object": post("/api/nodes", b'{"parentPath": "/project1"}'),
		}))
		""", before=_LOCK_HELPERS)
def test_a_body_that_is_not_json_is_called_that(out):
	"""It was taken for an empty one: "Missing required parameter: nodePath" (ticket 201, F25)."""
	for error in out["cut"]:
		assert "The request body is not JSON" in error and "Nothing was done" in error
		assert "Missing" not in error and "secret" not in error
	assert "The request body must be a JSON object, not a list" in out["list"]
	assert "The request body must be a JSON object, not a str" in out["text"]
	assert "Missing required parameter: parentPath" in out["none"]
	assert "Missing required parameter: nodeType" in out["object"]


@boots(
		"""
		c = boot_embedded()["controller"]
		print(json.dumps({
			"no_token": call(c, NETWORK, path="/api/td/nodes"),
			"token": call(c, NETWORK, TOKEN),
			"origin": call(c, NETWORK, {**TOKEN, "Origin": "http://evil.example"}),
			"no_address": call(c, None, TOKEN),
		}))
		""", before=_LOCK_HELPERS)
def test_without_the_lock_a_network_caller_is_treated_as_before(out):
	"""Variable unset (the default): where the caller is makes no difference."""
	assert out["no_token"][0] == 401
	assert [out[k][0] for k in ("token", "origin", "no_address")] == [200, 200, 200]


@boots(
		"""
		c = boot_embedded()["controller"]
		os.environ[LOCK] = "1"
		print(json.dumps({
			"network_token": call(c, NETWORK, TOKEN, dat=OWN),
			"network_health": call(c, NETWORK, dat=OWN),
			"network_exec": call(c, NETWORK, TOKEN, path="/api/td/server/exec", dat=OWN),
			"no_address": call(c, None, TOKEN, dat=OWN),
			"local_origin": call(c, LOCAL, {**TOKEN, "Origin": "http://evil.example"}, dat=OWN),
			"local_other_host": call(c, LOCAL, {**TOKEN, "Host": "evil.example:9981"}, dat=OWN),
			"local_token": call(c, LOCAL, {**TOKEN, "Host": "127.0.0.1:9981"}, dat=OWN),
			"local_no_token": call(c, LOCAL, path="/api/td/nodes", dat=OWN),
		}))
		""", before=_LOCK_HELPERS)
def test_the_lock_refuses_a_network_caller_whatever_token_it_sends(out):
	refused = ("network_token", "network_health", "network_exec", "no_address",
	           "local_origin", "local_other_host")
	for leg in refused:
		status, error, hint = out[leg]
		assert status == 403, (leg, out[leg])
		assert "TD_BUILDER_LIVE_LOCAL_ONLY" in error, leg
		assert "127.0.0.1" in hint and "SSH tunnel" in hint, leg
	assert "192.168.1.20:53549" in out["network_token"][1]
	assert out["local_token"][0] == 200
	assert out["local_no_token"][0] == 401  # on this machine the token is still needed


@boots(
		"""
		c = boot_embedded()["controller"]
		class Driven(Par):
			# An expression gives the value: what is written into the parameter changes nothing.
			def __init__(self, value):
				self.given, self.val = value, ""
				self.mode = types.SimpleNamespace(name="EXPRESSION")
			def eval(self):
				return self.given
		def driven(address):
			dat = Dat()
			dat.par.localaddress = Driven(address)
			return dat
		without = Dat()
		del without.par.localaddress
		os.environ[LOCK] = "1"
		servers = {"another address": driven("192.168.1.20"), "every interface": driven(""),
				   "no such parameter": without, "no DAT": None}
		print(json.dumps({
			"refused": {name: [call(c, LOCAL, TOKEN, dat=dat), call(c, LOCAL, dat=dat),
							   call(c, LOCAL, TOKEN, path="/api/td/nodes", dat=dat)]
						for name, dat in servers.items()},
			"answered": call(c, LOCAL, TOKEN, dat=driven("127.0.0.1"))}))
		""", before=_LOCK_HELPERS)
def test_with_the_lock_on_the_bridge_answers_only_while_it_listens_on_this_computers_own_address(out):
	for name, calls in out["refused"].items():
		for status, error, hint in calls:
			assert status == 403, name
			assert "TD_BUILDER_LIVE_LOCAL_ONLY" in error and "Local Address" in error, name
			assert "remove the variable" in hint and "SSH tunnel" not in hint, name
	assert out["answered"][0] == 200


@boots(
		"""
		c = boot_embedded()["controller"]
		svc = sys.modules["mcp.services.api_service"]
		ran = []
		svc.api_service.exec_python_script = lambda script, script_id=None, **more: ran.append(script) or {
			"success": True, "data": {"result": "ran"}}
		os.environ["TD_BUILDER_LIVE_MAX_REQUEST_BYTES"] = "300"

		def post(body, headers=TOKEN):
			req = {"method": "POST", "uri": "/api/td/server/exec", "pars": {},
			       "data": json.dumps({"script": body}).encode(), "clientAddress": LOCAL}
			req.update(headers)
			resp = c.onHTTPRequest(None, req, {})
			return [resp.get("statusCode"), json.loads(resp.get("data") or "null")]

		big = post("x = 1\\n" * 100)
		big_no_token = post("x = 1\\n" * 100, headers={})
		small = post("result = 1")
		print(json.dumps({"big": big, "big_no_token": big_no_token, "small": small,
		                  "ran": ran}))
		""", before=_LOCK_HELPERS)
def test_a_request_over_the_size_limit_is_refused_before_any_script_runs(out):
	"""Ticket 36: 413 naming the limit, from the real controller; the exec route
	is never reached. A body within the limit goes through as before."""
	status, body = out["big"]
	assert status == 413, out
	assert body["success"] is False
	assert "300-byte limit" in body["error"] and "Nothing was run" in body["error"]
	assert body["limitBytes"] == 300
	assert out["big_no_token"][0] == 401  # the token comes before the size (ticket 200)
	assert out["small"][0] == 200 and out["small"][1]["success"] is True
	assert out["ran"] == ["result = 1"]  # only the small one reached the service


@boots(
		"""
		c = boot_embedded()["controller"]
		os.environ[LOCK] = "1"
		old, new = Dat(), Dat()
		clock = [100.0]
		sys.modules["mcp.controllers.api_controller"].time = types.SimpleNamespace(
			monotonic=lambda: clock[0])
		first = call(c, LOCAL, TOKEN, dat=old)
		after_first = old.par.localaddress.val
		clock[0] += 0.5
		beside = call(c, LOCAL, TOKEN, dat=old)        # it may have come in with the first
		clock[0] += 0.6
		later = call(c, LOCAL, TOKEN, dat=old)
		old.par.localaddress.val = ""
		call(c, LOCAL, TOKEN, dat=old)                 # only the first request sets it
		said_locked = c.onServerStart(new)
		at_start = call(c, LOCAL, TOKEN, dat=new)
		c.onServerStart(new)                           # the server started again
		started = call(c, LOCAL, TOKEN, dat=new)
		locked = [new.par.localaddress.val, dict(new.storage)]
		del os.environ[LOCK]
		said_open = c.onServerStart(new)
		print(json.dumps({
			"first": first, "after_first": after_first, "after_second": old.par.localaddress.val,
			"beside": beside, "later": later, "at_start": at_start, "started": started,
			"said_locked": said_locked, "locked": locked,
			"said_open": said_open, "opened": [new.par.localaddress.val, dict(new.storage)],
		}))
		""", before=_LOCK_HELPERS)
def test_the_lock_moves_the_listen_address_at_server_start_and_on_the_first_request(out):
	"""A new callbacks DAT calls the controller's onServerStart. A component that
	still has the old callbacks DAT, running new code from disk, is covered by the
	first request it serves. While the server moves nobody is answered: until it has
	started again, or for a second."""
	for leg in ("first", "beside", "at_start"):
		status, error, hint = out[leg]
		assert status == 403 and "moving to 127.0.0.1" in error and "again" in hint, leg
	assert out["later"][0] == out["started"][0] == 200
	assert out["after_first"] == "127.0.0.1" and out["after_second"] == ""
	assert out["locked"][0] == "127.0.0.1" and len(out["locked"][1]) == 1
	assert out["said_locked"].startswith("local only") and "127.0.0.1" in out["said_locked"]
	assert out["opened"] == ["", {}]
	assert "open to the network" in out["said_open"]


@boots(
		"""
		c = boot_embedded()["controller"]
		typed, blank = Dat("127.0.0.1"), Dat("")
		call(c, NETWORK, TOKEN, dat=blank)
		said_blank = c.onServerStart(blank)
		said_typed = c.onServerStart(typed)
		print(json.dumps({
			"blank": [blank.par.localaddress.val, dict(blank.storage)],
			"typed": [typed.par.localaddress.val, dict(typed.storage)],
			"said_blank": said_blank, "said_typed": said_typed,
		}))
		""", before=_LOCK_HELPERS)
def test_without_the_lock_the_listen_address_is_never_written(out):
	assert out["blank"] == ["", {}] and out["typed"] == ["127.0.0.1", {}]
	assert "open to the network" in out["said_blank"]
	assert "127.0.0.1 only" in out["said_typed"]


@boots(
		f"""
		import contextlib, io
		class _Op:
			module = im
		def start(result, dat):
			im._boot_result = result
			ns = {{"op": lambda name: _Op if name == "import_modules" else None}}
			exec(open({str(WEBSERVER / "webserver_callbacks.py")!r}, encoding="utf-8").read(), ns)
			seen = io.StringIO()
			with contextlib.redirect_stdout(seen):
				ns["onServerStart"](dat)
			return seen.getvalue().strip()
		os.environ[LOCK] = "1"
		dat = Dat()
		good = start(boot_embedded(), dat)
		failed = start(im.boot([], None, None, None, "no embedded copy inside this .tox"), Dat())
		print(json.dumps({{"good": good, "address": dat.par.localaddress.val, "failed": failed}}))
		""", before=_LOCK_HELPERS)
def test_callbacks_dat_asks_its_controller_who_can_reach_the_server(out):
	"""onServerStart prints what its controller says about the lock. The 503
	stand-in of a failed boot has no such method, and the server still starts."""
	assert out["good"].startswith("[MCP] HTTP server started on port 9981: local only")
	assert out["address"] == "127.0.0.1"
	assert out["failed"] == "[MCP] HTTP server started on port 9981"


@boots(
		f"""
		r = im.boot([("beside", {str(MODULES)!r})], {{"x.py": ""}}, {{}}, "unused")
		import mcp
		print(json.dumps({{"result": ours(r), "source": mcp.modules_source,
		                  "file": sys.modules["mcp.controllers.api_controller"].__file__}}))
		""")
def test_disk_modules_win_over_the_embedded_copy(out):
	assert out["result"] == {"ok": True, "source": "disk", "path": str(MODULES), "message": None}
	assert out["source"]["kind"] == "disk"
	assert out["file"] == str(MODULES / "mcp" / "controllers" / "api_controller.py")


@boots(lambda folder:
		f"""
		r = im.boot([("beside the component's External .tox file", {str(folder / "dev" / "modules")!r})],
		            None, None, None, "no embedded copy inside this .tox")
		c = r["controller"]
		print(json.dumps({{"result": ours(r), "routes": [request(c, p) for p in ("/api/td/server/td", "/api/td/nodes")]}}))
		""")
def test_nothing_found_answers_503_naming_every_place(tmp_path, out):
	missing = tmp_path / "dev" / "modules"
	assert out["result"]["ok"] is False
	for status, body in out["routes"]:
		assert status == 503
		assert str(missing) in body["error"]
		assert "no embedded copy inside this .tox" in body["error"]
		assert boot_mod.MODULES_ENV in body["error"]


def _boot_a_copy(folder, change):
	"""The script that boots from a copy of the modules folder, once ``change(copy)`` broke it."""
	broken = folder / "modules"
	shutil.copytree(MODULES, broken, ignore=shutil.ignore_patterns("__pycache__"))
	change(broken)
	return f"""
		r = im.boot([("beside", {str(broken)!r})], {{"x.py": ""}}, {{}}, "unused")
		print(json.dumps({{"result": ours(r), "route": request(r["controller"])}}))
		"""


def _a_syntax_error(broken):
	target = broken / "mcp" / "controllers" / "openapi_router.py"
	target.write_text(target.read_text(encoding="utf-8") + "\ndef oops(:\n", encoding="utf-8")


@boots(lambda folder: _boot_a_copy(folder, _a_syntax_error))
def test_broken_disk_module_answers_503_with_the_error(tmp_path, out):
	broken = tmp_path / "modules"
	status, body = out["route"]
	assert out["result"]["ok"] is False
	assert status == 503
	assert f"from {broken}" in body["error"] and "SyntaxError" in body["error"]


def test_only_the_modules_own_files_are_read(tmp_path):
	"""One stray file stopped the component: "'utf-8' codec can't decode" (ticket 201, F13)."""
	(tmp_path / "sub").mkdir()
	(tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
	(tmp_path / "sub" / "openapi.yaml").write_text("openapi: 3\n", encoding="utf-8")
	for stray in (".DS_Store", "Thumbs.db", "sub/desktop.ini", "a.py.orig", "._a.py", "a.pyc"):
		(tmp_path / stray).write_bytes(b"\x00\xff\xfe")
	assert boot_mod.read_folder(str(tmp_path)) == {"a.py": "x = 1\n", "sub/openapi.yaml": "openapi: 3\n"}


def test_every_file_of_the_modules_folder_is_one_that_is_read():
	"""A new kind of file there would not reach the packed component, nor a disk boot."""
	there = {p.relative_to(MODULES).as_posix() for p in MODULES.rglob("*")
			 if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith(".")}
	assert there == set(boot_mod.read_folder(str(MODULES)))


def test_no_module_of_the_component_uses_tempfile():
	"""In a folder that refuses new files Python's tempfile takes the refusal for a taken name
	on Windows and tries up to 2,147,483,647 more: on TouchDesigner's main thread that is a
	hang (review of ticket 177, for ticket 201, F18)."""
	files = {**boot_mod.read_folder(str(MODULES)),
			 **{n: (WEBSERVER / n).read_text(encoding="utf-8")
				for n in ("import_modules.py", "webserver_callbacks.py")}}
	users = []
	for name, text in files.items():
		if name.endswith(".py"):
			for node in ast.walk(ast.parse(text)):
				names = ([a.name for a in node.names] if isinstance(node, ast.Import)
						 else [node.module] if isinstance(node, ast.ImportFrom) else [])
				users += [name for n in names if n == "tempfile"]
	assert len(files) > 20 and users == []


@boots(lambda folder: _boot_a_copy(
	folder, lambda broken: (broken / "utils" / "result.py").write_bytes(b"name = '\xe9'\n")))
def test_a_module_file_that_cannot_be_read_is_named(tmp_path, out):
	target = tmp_path / "modules" / "utils" / "result.py"
	status, body = out["route"]
	assert out["result"]["ok"] is False and status == 503
	assert str(target) in body["error"] and "UTF-8" in body["error"]


def test_the_old_entry_script_answers_where_touchdesigner_reads(monkeypatch):
	"""It wrote its error under "body"; TouchDesigner sends what is under "data"
	(ticket 201, F23). Components from before the standalone build load this file."""
	class Fails:
		def onHTTPRequest(self, *args):
			raise RuntimeError("no controller")
	for name, attributes in (("import_modules", {"setup": lambda: None}),
							 ("mcp", {"__path__": []}), ("mcp.controllers", {"__path__": []}),
							 ("mcp.controllers.api_controller", {"api_controller_openapi": Fails()})):
		module = types.ModuleType(name)
		vars(module).update(attributes)
		monkeypatch.setitem(sys.modules, name, module)
	spec = importlib.util.spec_from_file_location("old_entry_script", MODULES / "mcp_webserver_script.py")
	script = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(script)
	response = script.onHTTPRequest(None, {}, {})
	body = json.loads(response["data"])
	assert response["statusCode"] == 500 and "body" not in response
	assert body["success"] is False and "failed to handle the request" in body["error"]


@boots(
		f"""
		r = im.boot([], None, None, None, "no embedded copy inside this .tox")
		im._boot_result = r
		class _Op:
			module = im
		ns = {{"op": lambda name: _Op if name == "import_modules" else None}}
		exec(open({str(WEBSERVER / "webserver_callbacks.py")!r}, encoding="utf-8").read(), ns)
		resp = ns["onHTTPRequest"](OWN, {{"method": "GET", "uri": "/api/td/nodes", "pars": {{}}, "data": "", "clientAddress": "127.0.0.1:53548"}}, {{}})
		print(json.dumps({{"status": resp["statusCode"], "body": json.loads(resp["data"]),
		                  "mcp_loaded": "mcp" in sys.modules}}))
		""")
def test_callbacks_dat_serves_its_own_components_controller(out):
	"""webserver_callbacks.py takes the controller from op('import_modules').module,
	never from sys.modules by name."""
	assert out["status"] == 503
	assert "modules folder not found" in out["body"]["error"]
	assert out["mcp_loaded"] is False  # a failed boot leaves no stand-in behind


# --------------------------------------------------------------------------------
# What a caller without the token learns (ticket 200): that TouchDesigner is up and
# which versions run, and no name of a folder, a project or a person.
# --------------------------------------------------------------------------------

_WITHOUT_THE_TOKEN = _LOCK_HELPERS + textwrap.dedent(
	"""
	HOME = "C:/Users/madeupname"
	os.environ.update(HOME=HOME, USERPROFILE=HOME)
	os.environ.pop("TD_API_TOKEN_FILE", None)
	td.project = types.SimpleNamespace(name="madeupshow.3.toe", folder=HOME + "/shows", cookRate=60)
	OPEN_ROUTE = "/api/td/server/td"

	def answer(c, path=OPEN_ROUTE, headers=None, client=NETWORK, data="", method="GET", dat=None):
		# [status, the whole answer as sent]
		req = {"method": method, "uri": path, "pars": {}, "data": data,
			   "clientAddress": client, **(headers or {})}
		resp = c.onHTTPRequest(dat, req, {})
		return [resp["statusCode"], resp["data"]]
	"""
)


@boots(
		"""
		c = boot_embedded()["controller"]
		service = sys.modules["mcp.services.api_service"].api_service
		COPY = HOME + "/.td_builder/restore_points/madeupshow.3.toe"
		open_route, with_token = {}, {}
		for said in ("not_run", "ok: " + COPY, "skipped: no file " + COPY,
					 "unavailable: OSError on " + COPY):
			service._restore_point_status = said
			open_route[said] = answer(c)
			with_token[said] = answer(c, headers=TOKEN)

		others = {"no token": answer(c, "/api/nodes"),
				  "a wrong token": answer(c, "/api/nodes", {"Authorization": "Bearer no"})}
		os.environ["TD_API_TOKEN_FILE"] = HOME + "/secrets/token"
		others["a token file of one's own"] = answer(c, "/api/nodes")
		os.environ["TD_BUILDER_LIVE_MAX_REQUEST_BYTES"] = "30"
		others["too large"] = answer(c, "/api/td/server/exec", data="x" * 500, method="POST")
		others["too large, open route"] = answer(c, data="x" * 500)
		del os.environ["TD_BUILDER_LIVE_MAX_REQUEST_BYTES"]
		def breaks():
			raise RuntimeError("no such file: " + COPY)
		service.get_td_info = breaks
		others["the open route raises"] = answer(c)
		service.get_td_info = lambda: {"success": False, "error": "cannot read " + COPY}
		others["the open route fails"] = answer(c)
		failed_with_token = answer(c, headers=TOKEN)
		os.environ["TD_BUILDER_LIVE_READONLY"] = "1"
		c._tier_map, c._tier_map_error = {}, "risk file not found: " + COPY
		others["read-only mode without its list"] = answer(c)
		print(json.dumps({"open": open_route, "with_token": with_token, "others": others,
						  "failed_with_token": failed_with_token, "copy": COPY}))
		""", before=_WITHOUT_THE_TOKEN)
def test_no_answer_without_the_token_names_a_folder_or_the_project(out):
	for said, (status, text) in {**out["open"], **out["others"]}.items():
		assert "madeup" not in text, (said, text)
	for said, (status, text) in out["open"].items():
		assert status == 200
		assert json.loads(text)["data"]["restorePoint"] == {"status": said.split(":")[0]}
	assert {said: status for said, (status, _) in out["others"].items()} == {
		"no token": 401, "a wrong token": 401, "a token file of one's own": 401, "too large": 401,
		"too large, open route": 413, "the open route raises": 200, "the open route fails": 200,
		"read-only mode without its list": 403}
	for said in ("the open route raises", "the open route fails"):
		assert "textport" in json.loads(out["others"][said][1])["error"]
	hint = json.loads(out["others"]["no token"][1])["hint"]
	assert "~/.td_builder/api_token" in hint and "TD_API_TOKEN" in hint
	assert "the file TD_API_TOKEN_FILE names" in json.loads(
		out["others"]["a token file of one's own"][1])["hint"]


@boots(
		"""
		c = boot_embedded()["controller"]
		service = sys.modules["mcp.services.api_service"].api_service
		COPY = HOME + "/.td_builder/restore_points/madeupshow.3.toe"
		service._restore_point_status = "ok: " + COPY
		answers = {"info": answer(c, headers=TOKEN)}
		os.environ["TD_BUILDER_LIVE_MAX_REQUEST_BYTES"] = "30"
		answers["too large"] = answer(c, "/api/td/server/exec", TOKEN, data="x" * 500, method="POST")
		service.get_td_info = lambda: {"success": False, "error": "cannot read " + COPY}
		answers["failed"] = answer(c, headers=TOKEN)
		print(json.dumps({"copy": COPY, "answers": answers}))
		""", before=_WITHOUT_THE_TOKEN)
def test_with_the_token_the_answers_say_what_they_said(out):
	status, text = out["answers"]["info"]
	data = json.loads(text)["data"]
	assert status == 200 and data["project"]["name"] == "madeupshow.3.toe" and data["timeline"]
	assert data["restorePoint"] == {"status": "ok", "path": out["copy"], "detail": out["copy"]}
	assert out["answers"]["too large"][0] == 413
	assert "30-byte limit" in out["answers"]["too large"][1]
	assert out["copy"] in out["answers"]["failed"][1]


@boots(
		"""
		c = boot_embedded()["controller"]
		read = []
		class Request(dict):
			# TouchDesigner's request, that notes when its body is read.
			def __getitem__(self, key):
				read.append(key)
				return super().__getitem__(key)
			def get(self, key, default=None):
				read.append(key)
				return super().get(key, default)
		def asked(headers, path="/api/td/server/exec", method="POST"):
			del read[:]
			resp = c.onHTTPRequest(None, Request(
				method=method, uri=path, pars={}, data=b"x" * 500, body=b"x" * 500,
				clientAddress=NETWORK, **headers), {})
			return [resp["statusCode"], bool({"data", "body", "pars"} & set(read))]
		answers = {}
		for limit in ("30", "3000"):
			os.environ["TD_BUILDER_LIVE_MAX_REQUEST_BYTES"] = limit
			answers[limit] = [asked({}), asked({"Authorization": "Bearer no"}),
							  asked({}, path="/no/such/route"), asked({}, method="OPTIONS")]
		print(json.dumps({"answers": answers, "with_token": asked(TOKEN)}))
		""", before=_WITHOUT_THE_TOKEN)
def test_without_the_token_the_body_is_not_touched_whatever_its_size(out):
	for limit, answers in out["answers"].items():
		assert answers == [[401, False]] * 3 + [[200, False]], limit
	assert out["with_token"][1] is True      # the stand-in does notice a body that is read


@boots(
		"""
		import io
		c = boot_embedded()["controller"]
		def lines(**request):
			real, sys.stdout = sys.stdout, io.StringIO()
			try:
				c.onHTTPRequest(OWN, {"method": "GET", "uri": "/api/nodes", "pars": {}, "data": "",
									  "clientAddress": NETWORK, **request}, {})
				return sys.stdout.getvalue().splitlines()
			finally:
				sys.stdout = real
		MORE = "\\n20260101_00:00:00.000 [INFO]\\tall is well\\r\\u2028\\x85\\x1b[2J"
		said = {"plain": lines(), "path": lines(uri="/api/nodes" + MORE),
				"path in a dict": lines(uri={"path": "/api/nodes" + MORE}),
				"method": lines(method="GET" + MORE), "address": lines(clientAddress="1.2.3.4" + MORE),
				"a long path": lines(uri="/" + "x" * 100000)}
		os.environ[LOCK] = "1"
		said["the lock"] = lines(clientAddress="1.2.3.4" + MORE)
		print(json.dumps(said))
		""", before=_WITHOUT_THE_TOKEN)
def test_a_refused_request_is_one_line_on_the_textport(out):
	for name, lines in out.items():
		assert len(lines) == 1, (name, lines)
		assert ("403" if name == "the lock" else "401") in lines[0] and len(lines[0]) < 500, name
		assert lines[0].isprintable() or "\t" in lines[0] and lines[0].replace("\t", "").isprintable()
	assert "401 unauthorized GET /api/nodes from 192.168.1.20:53549" in out["plain"][0]
	assert "all is well" in out["path"][0]


@boots(
		"""
		r = im.boot([("beside the component's External .tox file", HOME + "/show/modules")],
					None, None, None, "no embedded copy inside this .tox")
		c = r["controller"]
		callers = {
			"this computer": dict(client=LOCAL), "by its name": dict(
				client=LOCAL, headers={"Host": "localhost:9981"}),
			"IPv6": dict(client="[::1]:50000"),
			"the network": dict(client=NETWORK), "no address": dict(client=None),
			"no address at all": dict(client="somewhere"),
			"a web page": dict(client=LOCAL, headers={"Origin": "http://page.example"}),
			"another host name": dict(client=LOCAL, headers={"host": "page.example:9981"}),
			"with some token": dict(client=NETWORK, headers=TOKEN)}
		def all_of_them(dat):
			return {name: answer(c, dat=dat, **asked) for name, asked in callers.items()}
		said = {"open": all_of_them(OWN), "elsewhere": all_of_them(Dat()),
				"no bare address": all_of_them(Dat("127.0.0.1:9981"))}
		os.environ[LOCK] = "1"
		said.update(locked=all_of_them(OWN), locked_elsewhere=all_of_them(Dat("192.168.1.20")))
		print(json.dumps({**said, "result": ours(r)}))
		""", before=_WITHOUT_THE_TOKEN)
def test_after_a_failed_start_only_this_computer_gets_the_folders(out):
	"""The folders go out only while the server listens on this computer's own address. On
	another one a program here still gets the reason and what to do."""
	here = {"this computer", "by its name", "IPv6"}
	for name, (status, text) in out["open"].items():
		assert status == 503 and json.loads(text)["success"] is False
		assert ("madeupname" in text) is (name in here), (name, text)
		if name not in here:
			assert "see the textport" in json.loads(text)["error"]
	for name, (status, text) in [*out["elsewhere"].items(), *out["no bare address"].items()]:
		error = json.loads(text)["error"]
		assert status == 503 and "madeupname" not in text and "textport" in error, (name, text)
		assert ("modules folder not found. Fix: put the 'modules' folder" in error) is (name in here)
	for name, (status, text) in out["locked"].items():
		assert ("madeupname" in text) is (name in here), (name, text)
		assert status == (503 if name in here else 403)
		if name not in here:
			assert "TD_BUILDER_LIVE_LOCAL_ONLY" in text and "start" not in text
	for name, (status, text) in out["locked_elsewhere"].items():
		assert status == 403 and "madeupname" not in text and "failed" not in text, (name, text)
		assert "TD_BUILDER_LIVE_LOCAL_ONLY" in text and "Local Address" in text


# --------------------------------------------------------------------------------
# Isolation in a shared process (an older component, user modules)
# --------------------------------------------------------------------------------


@boots(lambda folder:
		f"""
		old_ctrl = load_old({str(_old_modules(folder))!r})
		old_ctrl_module = sys.modules["mcp.controllers.api_controller"]
		r = boot_embedded()
		import utils.version
		print(json.dumps({{
			"result": ours(r),
			"new_is_new": r["controller"] is not old_ctrl,
			"new_file": sys.modules["mcp.controllers.api_controller"].__file__,
			"version_now": utils.version.MCP_API_VERSION,
			"old_module_file": old_ctrl_module.__file__,
			"old_still_answers": request(old_ctrl)[0],
			"new_answers": request(r["controller"])[0],
		}}))
		""")
def test_new_boot_works_after_an_old_webserver_and_the_old_one_keeps_serving(old_modules, out):
	assert out["result"]["ok"] is True, out
	assert out["new_is_new"]
	assert "modules [embedded in .tox]" in out["new_file"]
	# After a successful new boot the NAMES belong to the new code...
	assert out["version_now"] == MCP_API_VERSION
	# ...while the old component's controller object keeps its own old modules.
	assert str(old_modules) in out["old_module_file"]
	assert out["old_still_answers"] == 401 and out["new_answers"] == 401


@boots(lambda folder:
		f"""
		old_ctrl = load_old({str(_old_modules(folder))!r})
		before = webserver_modules()
		path_before, meta_before = list(sys.path), [id(f) for f in sys.meta_path]
		files = gen.collect_module_files()
		files["mcp/controllers/openapi_router.py"] += "\\ndef oops(:\\n"
		r = boot_embedded(files)
		print(json.dumps({{
			"ok": r["ok"],
			"new": request(r["controller"])[0],
			"modules_same": webserver_modules() == before,
			"path_same": sys.path == path_before,
			"meta_same": [id(f) for f in sys.meta_path] == meta_before,
			"old_still_answers": request(old_ctrl)[0],
		}}))
		""")
def test_failed_new_boot_leaves_an_old_webserver_exactly_as_it_was(old_modules, out):
	assert out == {
		"ok": False, "new": 503, "modules_same": True, "path_same": True,
		"meta_same": True, "old_still_answers": 401,
	}


def _beside_a_users_utils_and_mcp(folder):
	site = folder / "site"
	(site / "utils").mkdir(parents=True)
	(site / "utils" / "__init__.py").write_text("WHOSE = 'user'\n", encoding="utf-8")
	(site / "utils" / "helpers.py").write_text("X = 7\n", encoding="utf-8")
	(site / "mcp").mkdir()
	(site / "mcp" / "__init__.py").write_text("WHOSE = 'sdk'\n", encoding="utf-8")
	return f"""
		sys.path.insert(0, {str(site)!r})
		import utils, utils.helpers, mcp
		user_utils, sdk = utils, mcp
		path_before, meta_before = list(sys.path), list(sys.meta_path)
		r = boot_embedded()
		from utils.glsl import is_glsl_family   # a lazy import our code makes later
		import utils.helpers as uh               # the user's own submodule
		print(json.dumps({{
			"ok": r["ok"],
			"utils_is_users": sys.modules["utils"] is user_utils,
			"mcp_is_sdk": sys.modules["mcp"] is sdk,
			"glsl_is_ours": "modules [embedded in .tox]" in sys.modules["utils.glsl"].__file__,
			"user_helper": uh.X,
			"controller": request(r["controller"])[0],
			"path_same": sys.path == path_before,
			"meta_same": sys.meta_path == meta_before,
		}}))
		"""


@boots(_beside_a_users_utils_and_mcp)
def test_user_utils_and_a_pip_style_mcp_keep_their_names(out):
	assert out == {
		"ok": True, "utils_is_users": True, "mcp_is_sdk": True, "glsl_is_ours": True,
		"user_helper": 7, "controller": 401, "path_same": True, "meta_same": True,
	}


def _with_an_older_openapi_server(folder):
	old_modules = _old_modules(folder)
	pkg = old_modules / "td_server" / "openapi_server"
	(pkg / "__init__.py").write_text("raise RuntimeError('old openapi_server imported')\n", encoding="utf-8")
	return f"""
		load_old({str(old_modules)!r})
		path_before = list(sys.path)
		r = boot_embedded()
		print(json.dumps({{"ok": r["ok"], "imported": "openapi_server" in sys.modules,
		                  "path_same": sys.path == path_before}}))
		"""


@boots(_with_an_older_openapi_server)
def test_an_older_openapi_server_on_the_path_is_never_imported(old_modules, out):
	"""The old bootstrap appended modules/td_server to sys.path. Nothing imports
	from it (the schema is read as a file), and the new boot adds no path at all."""
	for py in MODULES.rglob("*.py"):
		for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
			names = []
			if isinstance(node, ast.Import):
				names = [a.name for a in node.names]
			elif isinstance(node, ast.ImportFrom) and node.module:
				names = [node.module]
			assert not any(n.split(".")[0] in ("openapi_server", "td_server") for n in names), py
	assert out == {"ok": True, "imported": False, "path_same": True}


README_SNIPPETS = "# 1. BEFORE", "# 2. UNDO"


def _readme_blocks(marker: str) -> list:
	text = README.read_text(encoding="utf-8")
	blocks = re.findall(r"```python\n(.*?)```", text, flags=re.S)
	return [b for b in blocks if b.startswith(marker)]


def _with_the_readme_snippets(folder):
	snapshot, undo = ("".join(_readme_blocks(marker)) for marker in README_SNIPPETS)
	return f"""
		old_ctrl = load_old({str(_old_modules(folder))!r})
		old_mods = webserver_modules()
		path_before, meta_before = list(sys.path), list(sys.meta_path)
		exec({snapshot!r}, {{}})
		r = boot_embedded()
		changed = webserver_modules() != old_mods
		exec({undo!r}, {{}})
		import utils.version
		print(json.dumps({{
			"ok": r["ok"], "changed": changed,
			"restored": webserver_modules() == old_mods,
			"version": utils.version.MCP_API_VERSION,
			"path_same": sys.path == path_before,
			"meta_same": sys.meta_path == meta_before,
			"old_answers": request(old_ctrl)[0],
		}}))
		"""


@boots(_with_the_readme_snippets)
def test_readme_undo_snippet_puts_the_old_modules_back(old_modules, out):
	for marker in README_SNIPPETS:
		matching = _readme_blocks(marker)
		assert len(matching) == 1, f"README needs exactly one python block starting with {marker!r}"
	assert out == {
		"ok": True, "changed": True, "restored": True, "version": "0.0-old",
		"path_same": True, "meta_same": True, "old_answers": 401,
	}


# --------------------------------------------------------------------------------
# The generator
# --------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def composed():
	files = gen.collect_module_files()
	tox_files, toc = gen.compose_tox_dir(
		files,
		(WEBSERVER / "import_modules.py").read_text(encoding="utf-8"),
		(WEBSERVER / "webserver_callbacks.py").read_text(encoding="utf-8"),
		"test build",
	)
	return files, tox_files, toc


def test_binary_text_round_trip():
	text = "héllo\nworld\n"
	assert gen.read_binary_text(gen.binary_text(text)) == text


def test_every_module_file_is_embedded_verbatim(composed):
	files, tox_files, _ = composed
	inner = f"{gen.COMP}/{gen.EMBEDDED_COMP}"
	manifest = json.loads(gen.read_binary_text(tox_files[f"{inner}/{gen.MANIFEST_DAT}.text"]))
	assert manifest["built_from"] == "test build"
	on_disk = {
		p.relative_to(MODULES).as_posix()
		for p in MODULES.rglob("*")
		if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
	} - set(boot_mod.NOT_IMPORTED)
	assert set(manifest["files"]) == on_disk | {boot_mod.RISK_RELPATH}
	assert "td_server/openapi_server/openapi/openapi.yaml" in on_disk
	for rel, dat in manifest["files"].items():
		embedded = gen.read_binary_text(tox_files[f"{inner}/{dat}.text"])
		source = gen.RISK_FILE if rel == boot_mod.RISK_RELPATH else MODULES / rel
		assert embedded == source.read_text(encoding="utf-8").replace("\r\n", "\n"), rel
	assert len(set(manifest["files"].values())) == len(manifest["files"])


def test_bootstrap_and_callbacks_are_embedded_without_file_sync(composed):
	_, tox_files, _ = composed

	def disk(name):
		return (WEBSERVER / name).read_text(encoding="utf-8").replace("\r\n", "\n")

	assert gen.read_binary_text(tox_files[f"{gen.COMP}/import_modules.text"]) == disk("import_modules.py")
	assert gen.read_binary_text(tox_files[f"{gen.COMP}/mcp_webserver_script.text"]) == disk("webserver_callbacks.py")
	cb_parm = tox_files[f"{gen.COMP}/mcp_webserver_script.parm"].decode()
	assert "syncfile" not in cb_parm and "file " not in cb_parm
	assert "callbacks 32 mcp_webserver_script" in tox_files[f"{gen.COMP}/mpc_webserver.parm"].decode()


def test_a_reload_leaves_the_components_own_parameters_as_they_were_set(composed):
	"""TouchDesigner's option Reload Custom Parameters is on unless the file says otherwise,
	and Re-Init Network then puts Port, Active and Follow Agent back to the file's values.
	The line is as TouchDesigner 2025.33550 writes it. Run there on 2026-12-24: with the
	option off the values stay, and a parameter only the new file has still arrives."""
	_, tox_files, _ = composed
	assert "reloadcustom 0 off" in tox_files[f"{gen.COMP}.parm"].decode().splitlines()


# What the Web Server DAT inside listens on: the component's own Local Address, and this
# computer's own address while the local-only lock is on.

def _listens_on(tox_files, typed):
	"""The value of the DAT's Local Address, with ``typed`` in the component's parameter."""
	lines = tox_files[f"{gen.COMP}/mpc_webserver.parm"].decode().splitlines()
	(expression,) = [m.group(1) for m in (
		re.fullmatch(r'localaddress 49 "" "([^"]*)"', line) for line in lines) if m]
	own = types.SimpleNamespace(par=types.SimpleNamespace(
		Localaddress=types.SimpleNamespace(eval=lambda: typed)))
	return eval(expression, {"parent": lambda: own})


@pytest.mark.parametrize("typed", ["", "192.168.1.20"])
def test_the_server_listens_where_the_components_own_parameter_says(composed, monkeypatch, typed):
	policy = _load("td_net_policy_for_the_tox", MODULES / "utils" / "net_policy.py")
	for off in (None, "", "0", "no", "off"):
		if off is None:
			monkeypatch.delenv(policy.LOCAL_ONLY_ENV, raising=False)
		else:
			monkeypatch.setenv(policy.LOCAL_ONLY_ENV, off)
		assert not policy.local_only_enabled()
		assert _listens_on(composed[1], typed) == typed
	for on in ("1", "true", " YES ", "On"):
		monkeypatch.setenv(policy.LOCAL_ONLY_ENV, on)
		assert policy.local_only_enabled()
		assert _listens_on(composed[1], typed) == "127.0.0.1"


def test_the_component_has_a_local_address_that_is_empty(composed):
	sys.path.insert(0, str(REPO))
	try:
		from kb_build import user_components
	finally:
		sys.path.remove(str(REPO))
	_, pars, warnings = user_components.parse_cparm(composed[1][f"{gen.COMP}.cparm"].decode())
	assert not warnings
	(own,) = [p for p in pars if p["name"] == "Localaddress"]
	assert own["label"] == "Local Address" and own["default"] == ""
	assert "Localaddress" not in composed[1][f"{gen.COMP}.parm"].decode()


def test_toc_lists_each_file_once_parents_first(composed):
	_, tox_files, toc = composed
	assert sorted(toc) == sorted(tox_files) and len(toc) == len(set(toc))
	assert toc[0] == ".build"
	for i, rel in enumerate(toc):
		if "/" in rel:
			parent_n = rel.rsplit("/", 1)[0] + ".n"
			assert parent_n in toc[:i], f"{rel} listed before {parent_n}"


def test_webserver_dat_keeps_touchdesigners_default_tls_minimum(composed):
	"""Ticket 35: the component was built with a TLS 1.0 minimum; 2025.33070 and
	2025.33550 default to TLS 1.2. A parameter left at its default is not written,
	so the component follows TouchDesigner's own default."""
	_, tox_files, _ = composed
	parm = tox_files[f"{gen.COMP}/mpc_webserver.parm"].decode()
	assert "minprotocol" not in parm
	assert "tls10" not in parm


def test_dat_names_are_legal():
	assert gen.dat_name_for("mcp/services/api_service.py") == "mcp_services_api_service_py"
	assert gen.dat_name_for("1x.py") == "f_1x_py"


def test_generated_tox_collapses(tmp_path):
	"""End to end through toecollapse/toeexpand (skipped without TouchDesigner).
	Writes only into tmp_path, never over the shipped .tox."""
	sys.path.insert(0, str(REPO))
	try:
		from paths import resolve_td_tool
	finally:
		sys.path.remove(str(REPO))
	if resolve_td_tool("toecollapse") is None or resolve_td_tool("toeexpand") is None:
		pytest.skip("TouchDesigner's toecollapse/toeexpand not installed")
	out = gen.write_tox(tmp_path / "mcp_webserver_base.tox", built_from="test build")
	assert out.stat().st_size > 10_000
	# toeexpand exits 1 even on a TouchDesigner-saved .tox, so judge by its output.
	subprocess.run([str(resolve_td_tool("toeexpand")), str(out)],
	               capture_output=True, timeout=120, cwd=str(tmp_path))
	manifest = tmp_path / "mcp_webserver_base.tox.dir" / gen.COMP / gen.EMBEDDED_COMP / "manifest.text"
	assert json.loads(gen.read_binary_text(manifest.read_bytes()))["built_from"] == "test build"


# --------------------------------------------------------------------------------
# The committed .tox carries the files on disk
# --------------------------------------------------------------------------------

REBUILD = "py -3.11 MCP/td-webserver/build_standalone_tox.py"


@boots(
		"""
		import builtins
		builtins._runs = 0
		c = boot_embedded()["controller"]
		auth = {"Authorization": "Bearer test-token"}
		def call(method, path, pars=None, body=None):
			req = {"method": method, "uri": path, "pars": pars or {},
			       "data": json.dumps(body) if body is not None else "", **auth}
			resp = c.onHTTPRequest(None, req, {})
			return json.loads(resp.get("data"))
		script = "import builtins\\nbuiltins._runs += 1\\nprint('printed')\\nresult = {'rows': 3}"
		ran = call("POST", "/api/td/server/exec", body={"script": script, "script_id": "abc12345"})
		by_id = call("GET", "/api/td/server/mutation_status", pars={"script_id": "abc12345"})
		last = call("GET", "/api/td/server/mutation_status", pars={"script_id": "last"})
		plain = call("GET", "/api/td/server/mutation_status")
		other = call("GET", "/api/td/server/mutation_status", pars={"script_id": "nope0000"})
		print(json.dumps({"ran": ran, "by_id": by_id, "last": last, "plain": plain,
		                  "other": other, "runs": builtins._runs}))
		""")
def test_booted_component_keeps_a_script_result_and_hands_it_over_by_id(out):
	"""The whole server side on the files the .tox embeds: the id arrives in the
	request body, the result is kept, and the status route returns it for the id
	in the query string, without the script running a second time."""
	assert out["ran"]["success"] is True and out["ran"]["data"]["result"] == {"rows": 3}
	kept = out["by_id"]["data"]["script"]
	assert kept["id"] == "abc12345" and kept["outcome"] == "ok"
	assert kept["result"] == {"rows": 3} and kept["stdout"] == "printed\n"
	assert out["last"]["data"]["script"] == kept
	assert "script" not in out["plain"]["data"]
	assert out["plain"]["data"]["last_script"]["id"] == "abc12345"
	assert out["plain"]["data"]["kept_script_ids"] == ["abc12345"]
	assert out["other"]["data"]["script"] is None
	assert "abc12345" in out["other"]["data"]["script_note"]
	assert out["runs"] == 1


def test_content_hashes_count_crlf_and_lf_as_equal():
	lf = gen.content_hashes({"a.py": "x = 1\ny = 2\n"}, "boot\n", "cb\n")
	crlf = gen.content_hashes({"a.py": "x = 1\r\ny = 2\r\n"}, "boot\r\n", "cb\r\n")
	assert lf == crlf
	assert set(lf) - set(gen.OWN_FILES) == {
		"modules/a.py", "import_modules.py", "webserver_callbacks.py"}
	assert "live_tool_risk.json" in gen.content_hashes({"live_tool_risk.json": "{}"}, "", "")
	assert lf != gen.content_hashes({"a.py": "x = 2\n"}, "boot\n", "cb\n")


@pytest.mark.parametrize("name", [
	"mcp_webserver_base.parm", "mcp_webserver_base.cparm", "mcp_webserver_base/mpc_webserver.parm"])
def test_the_hashes_cover_the_parameters_the_build_writes(monkeypatch, name):
	"""So the test below sees a committed .tox whose Web Server DAT or custom parameters are
	older than the build script."""
	before = gen.content_hashes({}, "", "")
	assert gen.OWN_FILES[name] == gen.compose_tox_dir({}, "", "", "x")[0][name].decode("utf-8")
	monkeypatch.setitem(gen.OWN_FILES, name, gen.OWN_FILES[name].replace("9981", "9980") + "\n")
	changed = gen.content_hashes({}, "", "")
	assert [k for k in before if before[k] != changed[k]] == [name]
	assert gen.OWN_FILES[name] == gen.compose_tox_dir({}, "", "", "x")[0][name].decode("utf-8")


def test_committed_tox_embeds_the_files_on_disk():
	"""The shipped .tox carries a copy of modules/, the bootstrap and the callbacks, and the
	parameters the build script writes.
	Reading a .tox needs TouchDesigner's toeexpand, so the build writes a manifest of
	content hashes beside it. Check that the manifest belongs to the committed .tox
	and that every embedded file still matches the file on disk."""
	how = f"Run `{REBUILD}` and commit the .tox together with {gen.HASHES_OUT.name}."
	assert gen.HASHES_OUT.is_file(), f"{gen.HASHES_OUT.name} is missing. {how}"
	recorded = json.loads(gen.HASHES_OUT.read_text(encoding="utf-8"))
	assert recorded["tox_sha256"] == gen.sha256_bytes(gen.DEFAULT_OUT.read_bytes()), (
		f"{gen.HASHES_OUT.name} was not written with the committed {gen.DEFAULT_OUT.name}. {how}"
	)
	now = gen.content_hashes(
		gen.collect_module_files(),
		gen.BOOTSTRAP.read_text(encoding="utf-8"),
		gen.CALLBACKS.read_text(encoding="utf-8"),
	)
	differ = sorted(k for k in set(now) | set(recorded["files"]) if now.get(k) != recorded["files"].get(k))
	assert not differ, (
		f"{gen.DEFAULT_OUT.name} is out of date: its embedded copy differs from the files on "
		f"disk ({', '.join(differ)}). {how}"
	)
