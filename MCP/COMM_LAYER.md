# MCP Communication Layer (alpha standard)

TD Builder ships **two** MCP servers (Python, stdio): the offline `td-builder`
(18 key-free tools) and the live `td-builder-live` (24 tools for a running
TouchDesigner). This document is the contract every tool conforms to so the
servers are portable across MCP clients (Claude Desktop, ChatGPT Desktop,
Cursor, Cline, Continue, …) and LLM-agnostic (plain MCP + JSON-Schema; no
Anthropic/OpenAI-specific shapes).

## Transport & protocol
- stdio, Model Context Protocol. No client-specific extensions.
- Tool inputs are plain JSON Schema (`inputSchema` on each `Tool`).
- `stdout` is the JSON-RPC channel only. All diagnostics go to `stderr`
  (the server redirects stray prints to stderr during import; see
  `mcp_server.py` stdout guard).

## Response envelope
Tools SHOULD return their payload as `TextContent` with this JSON shape:

```json
{
  "ok": true,
  "data": { "...": "tool-specific result" },
  "error": null,
  "meta": { "tool": "<name>", "server": "touchdesigner-mcp-server" }
}
```

On failure:

```json
{
  "ok": false,
  "data": null,
  "error": { "message": "human-readable", "hint": "actionable next step" },
  "meta": { "tool": "<name>", "server": "touchdesigner-mcp-server" }
}
```

Reference implementation: the `get_server_info` tool returns exactly this
envelope (`{ok,data,meta}`) and is the canonical example.

Image-returning tools (`capture_op_viewer`, `capture_top_output`) return an
`ImageContent` block plus a short `TextContent` status line — clients that
cannot render images still get the status text. (Legacy tools that predate
this spec return bare text/markdown; they remain functional and are migrated
opportunistically — see "Conformance status".)

## Error / no-dependency conventions
- Missing running TouchDesigner → live tools return a clear text message
  ("TouchDesigner not running … import mcp_webserver_base.tox … port 9981"),
  never an unhandled exception.
- Unknown tool name → `{"ok": false, "error": {"message": "Unknown tool …"}}`.

## Key-free by design
This release has **no cloud API key and one mode**. KB search uses a local
embedding model (all-MiniLM-L6-v2); there are no cloud providers and no
agent-spawning tools. Every **offline** tool works with no credentials.

The **live** `td-builder-live` server is the one exception: because its TD-side
WebServer DAT is, by default, reachable over the network, it uses a **local
shared-secret token** (not a cloud key) to authenticate requests. See below.

## Live-server security / auth
The live tools talk to a **WebServer DAT** inside TouchDesigner (default
`http://127.0.0.1:9981`). **By default that DAT listens on every network
interface** (measured on TouchDesigner 2025.33070: `0.0.0.0:9981`), so without
auth anyone on the same LAN (a venue or studio Wi-Fi) could reach
`execute_python_script` — unauthenticated remote Python execution. The
shared-secret token is the control that is always on. To close the port to other
machines as well, switch on the local-only lock.

**Local-only lock (opt-in, off by default).** Set `TD_BUILDER_LIVE_LOCAL_ONLY=1`
(`1`, `true`, `yes` or `on`) in the environment **TouchDesigner** starts with,
then restart TouchDesigner. On Windows: `setx TD_BUILDER_LIVE_LOCAL_ONLY 1`. It is
read by TouchDesigner, so the MCP client's `env` block is the wrong place for it.
It needs a webserver component with MCP API 1.8.0 or later (`get_td_info` shows
the version); an older one ignores the variable and says nothing. With the lock on:
- **The port is bound to this machine.** The WebServer DAT's Local Address
  parameter is `127.0.0.1`, since MCP API 1.27.0 by an expression in the component,
  so it is there when the server starts; `netstat -an | findstr 9981` then shows
  `127.0.0.1:9981` where it showed `0.0.0.0:9981`, and another machine's
  connection is refused.
- **The bridge answers only while it listens on this machine's own address** (since
  1.27.0). On any other one, and while the server moves to it, every request gets 403
  with what to do. Only the bare address counts (`127.0.0.1`, without a port). A TouchDesigner
  build whose WebServer DAT has no Local Address parameter answers nobody with the
  lock on (2025.33070 has it; the 2025.32820 parameter capture does not).
- **Any other caller is refused with 403**, before the token check and on the
  health route too: a caller whose address is not this machine, a request with an
  `Origin` header (a web page in a browser), and a request addressed to a name
  other than `127.0.0.1` / `localhost`.
- **The textport says which it is** each time the server starts:
  `[MCP] HTTP server started on port 9981: local only. …` or
  `…: open to the network (token required). …`.

Removing the variable and restarting TouchDesigner puts the Local Address back as
it was. **An address of your own** goes into the component's Local Address (empty:
every interface); the lock does not change it, and a reload of the component leaves
it (`td-webserver/README.md`, "What a reload does to the switches"). Use
`127.0.0.1` in `TD_API_URL`, not `localhost`: the DAT has no IPv6 listener, so
`localhost` costs about two seconds a call on Windows. A component that runs the
new code from disk but still has its older callbacks DAT sets the address when its
first request arrives, not at server start, and answers nobody for a second after that;
drag the new `.tox` in to get both.

**Scheme.** Every request must carry `Authorization: Bearer <token>`; the
controller verifies it (constant-time) **before routing** and returns **401**
otherwise. Exactly one route is open without a token — `GET /api/td/server/td`
(server identity/health) — so "is TD up?" stays graceful. Since MCP API 1.26.0 no answer
without the token names a folder, the project or the user (`td-webserver/README.md`, "What a
caller without the token is told"). CORS is locked down:
the former `Access-Control-Allow-Origin: *` is removed, so a browser cannot read
cross-origin responses or complete a preflight for the `Authorization` header.

**Token lifecycle.**
- **Storage:** `~/.td_builder/api_token` (per-user home dir). On first boot TD
  generates a random token there if none exists and prints only the *path* (never
  the value) to the textport. A file that holds something is never replaced: when TD
  cannot read it or it holds no token, the textport says why, every call that needs the
  token gets 401, and TD reads the file again when the next call with a token comes.
  Two TouchDesigners that start together use one token, also when the file is there and empty
  (since MCP API 1.23.0).
- **Resolve order (both TD and client):** `TD_API_TOKEN` env → `TD_API_TOKEN_FILE`
  env (path override) → the default file above.
- **Same machine:** zero config — the client reads the same file automatically.
- **A file you write yourself:** one line of plain ASCII text, 16 characters or more (TD warns
  about a shorter one). TD and the client read UTF-8 with and without a byte order mark and
  UTF-16 (`>` in Windows PowerShell 5.1). When the client cannot use the file, its answer
  names the file and says what to do.
- **Remote client (client and TD on different machines):** copy the token *value*
  from the TD machine's `~/.td_builder/api_token` and set `TD_API_TOKEN` in the
  MCP client config's `env` block. (You could also point both at a shared
  `TD_API_TOKEN_FILE`.) This works while the local-only lock is off. With the lock
  on, reach TouchDesigner through an SSH tunnel to `127.0.0.1:9981` on its
  machine: the caller is then local, and the traffic is encrypted on the way.
- **Rotation:** delete the token file (and clear any `TD_API_TOKEN` env), then
  **restart TouchDesigner** — the TD-side token is cached in-process for the
  session. Update the client to match.

**Residual risks / limits (this release).**
- **Open by default.** Until the local-only lock is switched on, the port answers
  any machine that can reach it and presents the token.
- **Plaintext HTTP.** The token and all payloads travel unencrypted. On an
  untrusted LAN, switch on the local-only lock (the traffic then stays on the
  machine) or tunnel it (SSH/VPN). **TLS is out of scope this release** — token
  auth is the control, not confidentiality.
- **No proxy.** The client, and the scripts that measure a running TouchDesigner, connect
  to `TD_API_URL` directly, also when a proxy is set in the environment or in the Windows
  settings. Up to and including 0.2.1 they followed such a proxy, which then received the
  token and every script in plain text. If the machine had a proxy set while you used the
  live tools, rotate the token (above). A TouchDesigner that can only be reached through a
  proxy needs an SSH tunnel.
- **Who is on the port.** Before a call goes out with the token, the client looks who is
  there. On Windows, with TouchDesigner on the same computer, every program that listens
  on the port has to run under the account of the client; if one does not, the call is not
  sent and the answer names the program. For a TouchDesigner under another account, one
  started as administrator (Windows may not tell its account to a program that is not), or
  a port that Windows forwards, set `TD_BUILDER_LIVE_ANY_ACCOUNT=1` in the client's `env`
  block. On every system the first call of a client, and the first one after a connection
  failed, asks the open route without the token, and the answer has to be the webserver
  component's. When Windows does not say who listens, or says it in part, and when the
  address in `TD_API_URL` is not known as this computer (`localhost`, a loopback address,
  the computer's own name), the call goes out, and `get_td_info` says that this was not
  checked.
- **The token does not expire.** Rotate it by hand (above).
- **Request size.** Since MCP API 1.11.0 a body over 8 MiB
  (`TD_BUILDER_LIVE_MAX_REQUEST_BYTES`) is refused with HTTP 413 before it is
  parsed or routed, and the client does not send one. The token is checked before the size
  (since 1.26.0). TouchDesigner has still
  received the whole body by then (see `td-webserver/README.md`, "Request size
  limit").
- **Screenshare leak.** Only the token *path* is printed on generation, never the
  value; still, treat `~/.td_builder/api_token` as a secret.
- **File permissions.** On Mac and Linux the file is created for its owner only
  (mode 600); on Windows it is protected by the per-user `%USERPROFILE%` ACLs, not a mode bit.
- TouchDesigner's WebServer DAT has a native `password` parameter, but the
  header/Bearer scheme was chosen instead: it works uniformly across MCP clients
  and needs no per-DAT UI configuration.

**Debug logging** is OFF by default (`TD_API_DEBUG=1` to enable); response bodies
(which include multi-MB base64 captures) are never logged.

## Conformance status (alpha)
- `get_server_info` — full envelope (reference).
- KB/build/validate/convert tools — structured JSON payloads; envelope
  wrapping is being rolled out, payload content is stable.
- Live-TD tools — markdown/image + graceful no-TD text fallback (verified).
- Known-limitation tools documented in `../docs/KNOWN_ISSUES.md`.
