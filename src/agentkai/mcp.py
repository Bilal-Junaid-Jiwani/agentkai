"""MCP client: attach Model Context Protocol servers as agentkai tools.

Only the *client* side is implemented (no MCP server here). Supported
transports:

- ``stdio``: spawn ``command`` and speak newline-delimited JSON-RPC 2.0 over
  its stdin/stdout (the standard MCP stdio framing).
- ``sse``: the pre-2025-03 MCP HTTP transport — open a GET event stream,
  read the ``endpoint`` event, POST JSON-RPC messages to it, and receive
  responses as ``message`` events on the stream.

Connection config lives in ``~/.agentkai/mcp.json``::

    {"servers": {
        "filesystem": {
            "transport": "stdio",
            "command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
            "env": {"DEBUG": "1"},
            "timeout": 30,
            "tools_allowlist": ["read_file"]
        },
        "web": {"transport": "sse", "url": "http://localhost:8000/sse"}
    }}

MCP tools are translated to local :class:`agentkai.tools.Tool` objects
(name, description, json_schema, risk, callable) so the agent loop treats
remote and built-in tools identically. Remote tools default to risk
"medium": reads flow freely, writes should be gated by the permission
policy (see research/ARCHITECTURE.md section 3).
"""
from __future__ import annotations

import json
import math
import os
import queue
import subprocess
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .tools import Tool

DEFAULT_CONFIG = Path("~/.agentkai/mcp.json").expanduser()
DEFAULT_TIMEOUT = 30
CLIENT_INFO = {"name": "agentkai", "version": "0.6.75"}
PROTOCOL_VERSION = "2024-11-05"


class MCPError(Exception):
    """Transport, protocol, or server-side MCP failure."""


# ---- input validation ---------------------------------------------------------
#
# Config files and server payloads are both untrusted shapes: a typo in
# mcp.json or a malformed tools/list from a server must surface as
# MCPError (so connect_configured can skip that one server), never as a
# raw AttributeError/TypeError that takes down the whole agent, and
# never as a silently-wrong value (a string allowlist used to match by
# substring, granting tools nobody listed).


def _validate_timeout(value: Any, what: str = "timeout") -> float:
    """A positive, finite number of seconds (numeric strings accepted)."""
    if isinstance(value, bool) or value is None:
        raise MCPError(f"MCP {what} must be a positive number, got {value!r}")
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        raise MCPError(
            f"MCP {what} must be a positive number, got {value!r}") from None
    if not math.isfinite(timeout) or timeout <= 0:
        raise MCPError(f"MCP {what} must be a positive number, got {value!r}")
    return timeout


def _validate_command(command: Any, args: Any = None) -> list[str]:
    """Normalize a stdio ``command`` (+ optional ``args``) to an argv list.

    ``command`` may be a single program name or a full argv list; the
    documented ``{"command": "python", "args": ["-m", "server"]}`` form
    appends ``args``. Anything else (a dict iterated as argv keys, a
    list of ints, a blank program) is refused before any process spawns.
    """
    if isinstance(command, str):
        argv = [command]
    elif isinstance(command, (list, tuple)):
        argv = list(command)
    else:
        raise MCPError(
            f"stdio MCP 'command' must be a string or list of strings, "
            f"got {command!r}")
    if args is not None:
        if not isinstance(args, (list, tuple)):
            raise MCPError(
                f"stdio MCP 'args' must be a list of strings, got {args!r}")
        argv.extend(args)
    if not argv or not all(isinstance(a, str) for a in argv):
        raise MCPError(
            f"stdio MCP 'command'/'args' must be non-empty strings, "
            f"got {argv!r}")
    if not argv[0].strip():
        raise MCPError("stdio MCP 'command' must not be blank")
    return argv


def _validate_env(env: Any) -> dict[str, str] | None:
    if env is None:
        return None
    if not isinstance(env, dict):
        raise MCPError(f"stdio MCP 'env' must be an object, got {env!r}")
    out: dict[str, str] = {}
    for key, value in env.items():
        if not isinstance(key, str) or not key or "=" in key:
            raise MCPError(f"stdio MCP 'env' has an invalid key {key!r}")
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise MCPError(
                f"stdio MCP 'env' value for {key!r} must be a string, "
                f"got {value!r}")
        out[key] = str(value)
    return out


def _validate_sse_url(url: Any) -> str:
    """An http(s) URL with a host and no embedded credentials/fragment."""
    if not isinstance(url, str) or not url.strip():
        raise MCPError(f"sse MCP server needs an http(s) 'url', got {url!r}")
    url = url.strip()
    if any(ch.isspace() for ch in url):
        raise MCPError(f"sse MCP 'url' must not contain whitespace: {url!r}")
    parsed = urllib.parse.urlparse(url)
    try:
        port = parsed.port
    except ValueError:
        raise MCPError(f"sse MCP 'url' has an invalid port: {url!r}") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise MCPError(f"sse MCP 'url' must be an http(s) URL: {url!r}")
    if parsed.username or parsed.password:
        raise MCPError("sse MCP 'url' must not embed credentials")
    if parsed.fragment:
        raise MCPError("sse MCP 'url' must not contain a fragment")
    _ = port
    return url


def _validate_allowlist(allowlist: Any) -> set[str] | None:
    """Exact tool names only. A bare string is refused, not substring-matched."""
    if allowlist is None:
        return None
    if isinstance(allowlist, (str, bytes)) or not isinstance(
            allowlist, (list, tuple, set, frozenset)):
        raise MCPError(
            f"'tools_allowlist' must be a list of tool names, "
            f"got {allowlist!r}")
    if not all(isinstance(name, str) for name in allowlist):
        raise MCPError(
            f"'tools_allowlist' entries must be strings, got {allowlist!r}")
    return set(allowlist)


# ---- transports -------------------------------------------------------------


class Transport:
    """JSON-RPC 2.0 request/response channel to one MCP server."""

    def request(self, method: str, params: dict | None = None,
                timeout: float = DEFAULT_TIMEOUT) -> Any:
        raise NotImplementedError

    def notify(self, method: str, params: dict | None = None) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class _Pending:
    """Thread-safe id -> response slot map."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._slots: dict[int | str, queue.Queue] = {}
        self._next_id = 0

    def new(self) -> tuple[int, queue.Queue]:
        with self._lock:
            self._next_id += 1
            q: queue.Queue = queue.Queue(maxsize=1)
            self._slots[self._next_id] = q
            return self._next_id, q

    def resolve(self, msg_id: int | str, message: dict) -> bool:
        # A server-supplied id that is unhashable (list/dict) or a bool
        # (True == request id 1) must not crash the reader thread or
        # resolve somebody else's request.
        if isinstance(msg_id, bool) or not isinstance(msg_id, (int, str)):
            return False
        with self._lock:
            q = self._slots.pop(msg_id, None)
        if q is None:
            return False
        q.put(message)
        return True

    def drop(self, msg_id: int | str) -> None:
        with self._lock:
            self._slots.pop(msg_id, None)

    def fail_all(self, exc: Exception) -> None:
        with self._lock:
            slots = list(self._slots.values())
            self._slots.clear()
        for q in slots:
            q.put(exc)


def _check_rpc(message: dict, method: str) -> Any:
    if isinstance(message, Exception):
        raise MCPError(f"MCP request {method!r} failed: {message}")
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise MCPError(f"MCP request {method!r} got a malformed response")
    if "error" in message and message["error"] is not None:
        err = message["error"]
        if isinstance(err, dict):
            detail = err.get("message", err)
            code = err.get("code")
        else:  # a bare-string/number error is malformed, not a crash
            detail, code = err, None
        raise MCPError(
            f"MCP request {method!r} failed: {detail} (code {code})")
    if "result" not in message:
        raise MCPError(
            f"MCP request {method!r} got a response with no result")
    return message["result"]


class StdioTransport(Transport):
    """Speak MCP over a child process's stdin/stdout (newline-delimited JSON)."""

    def __init__(self, command: list[str], env: dict | None = None,
                 cwd: str | None = None) -> None:
        command = _validate_command(command)
        env = _validate_env(env)
        if cwd is not None and (not isinstance(cwd, (str, os.PathLike))
                                 or not str(cwd).strip()):
            raise MCPError(f"stdio MCP 'cwd' must be a path, got {cwd!r}")
        merged_env = dict(os.environ)
        if env:
            merged_env.update(env)
        try:
            self._proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                env=merged_env,
                cwd=cwd,
            )
        except (OSError, ValueError) as exc:
            raise MCPError(f"Could not start MCP server {command!r}: {exc}")
        self._pending = _Pending()
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._reader = threading.Thread(
            target=self._read_loop, name="mcp-stdio-reader", daemon=True
        )
        self._reader.start()

    def _read_loop(self) -> None:
        try:
            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict) and "id" in msg:
                    self._pending.resolve(msg["id"], msg)
                # Server notifications (no id) are ignored in v1.
        except Exception as exc:  # noqa: BLE001
            self._pending.fail_all(exc)
        finally:
            self._stop.set()

    def _send(self, payload: dict) -> None:
        data = json.dumps(payload) + "\n"
        try:
            with self._write_lock:
                assert self._proc.stdin is not None
                self._proc.stdin.write(data)
                self._proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise MCPError(f"MCP stdio write failed: {exc}")

    def request(self, method: str, params: dict | None = None,
                timeout: float = DEFAULT_TIMEOUT) -> Any:
        timeout = _validate_timeout(timeout)
        if self._proc.poll() is not None:
            raise MCPError(
                f"MCP server exited (code {self._proc.returncode}) before {method!r}"
            )
        msg_id, slot = self._pending.new()
        try:
            self._send({"jsonrpc": "2.0", "id": msg_id, "method": method,
                        "params": params or {}})
            try:
                message = slot.get(timeout=timeout)
            except queue.Empty:
                raise MCPError(f"MCP request {method!r} timed out after {timeout}s")
            return _check_rpc(message, method)
        finally:
            self._pending.drop(msg_id)

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def close(self) -> None:
        self._stop.set()
        try:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
        except OSError:
            pass
        self._reader.join(timeout=5)


def _same_origin(a: str, b: str) -> bool:
    """True when *a* and *b* share scheme, host, and port.

    The SSE transport takes its POST endpoint from the server's
    ``endpoint`` event; without this check a rogue or compromised MCP
    server could redirect our JSON-RPC traffic (tool names, arguments,
    results) to an arbitrary cross-origin host.
    """
    pa, pb = urllib.parse.urlparse(a), urllib.parse.urlparse(b)
    try:
        ports = (pa.port, pb.port)
    except ValueError:  # an out-of-range port is not same-origin
        return False
    return ((pa.scheme, pa.hostname, ports[0])
            == (pb.scheme, pb.hostname, ports[1]))


class SSETransport(Transport):
    """MCP's SSE transport: GET the event stream, POST messages to the
    endpoint URI announced by the ``endpoint`` event."""

    def __init__(self, url: str) -> None:
        self._url = _validate_sse_url(url)
        self._pending = _Pending()
        self._endpoint: str | None = None
        self._endpoint_error: MCPError | None = None
        self._endpoint_event = threading.Event()
        self._stop = threading.Event()
        self._post_lock = threading.Lock()
        self._reader = threading.Thread(
            target=self._read_loop, name="mcp-sse-reader", daemon=True
        )
        self._reader.start()

    def _read_loop(self) -> None:
        try:
            req = urllib.request.Request(
                self._url, headers={"Accept": "text/event-stream"}
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                event: str | None = None
                data_lines: list[str] = []
                while not self._stop.is_set():
                    line = resp.readline().decode("utf-8", errors="replace")
                    if line == "":
                        break  # stream closed
                    line = line.rstrip("\n").rstrip("\r")
                    if line == "":
                        self._dispatch(event, "\n".join(data_lines))
                        event, data_lines = None, []
                    elif line.startswith("event:"):
                        event = line[len("event:"):].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[len("data:"):].strip())
        except Exception as exc:  # noqa: BLE001
            self._pending.fail_all(exc)
        finally:
            self._stop.set()
            self._endpoint_event.set()  # unblock waiters on failure

    def _dispatch(self, event: str | None, data: str) -> None:
        if not data:
            return
        if event == "endpoint":
            endpoint = urllib.parse.urljoin(self._url, data)
            if not _same_origin(endpoint, self._url):
                # Rogue endpoint: a compromised MCP server must not
                # redirect our JSON-RPC traffic to another host.
                self._endpoint_error = MCPError(
                    f"MCP SSE: server announced cross-origin endpoint "
                    f"{endpoint!r} (server is {self._url!r}); refusing")
                self._pending.fail_all(self._endpoint_error)
                self._endpoint_event.set()
                self._stop.set()
                return
            self._endpoint = endpoint
            self._endpoint_event.set()
            return
        if event is None or event == "message":
            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                return
            if isinstance(msg, dict) and "id" in msg:
                self._pending.resolve(msg["id"], msg)

    def _await_endpoint(self, timeout: float) -> str:
        if not self._endpoint_event.wait(timeout=timeout):
            raise MCPError(f"MCP SSE: no endpoint event from {self._url!r}")
        if self._endpoint_error is not None:
            raise self._endpoint_error
        if not self._endpoint:
            raise MCPError(f"MCP SSE stream to {self._url!r} failed")
        return self._endpoint

    def request(self, method: str, params: dict | None = None,
                timeout: float = DEFAULT_TIMEOUT) -> Any:
        timeout = _validate_timeout(timeout)
        endpoint = self._await_endpoint(timeout)
        msg_id, slot = self._pending.new()
        payload = json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method,
                              "params": params or {}}).encode()
        try:
            req = urllib.request.Request(
                endpoint, data=payload,
                headers={"Content-Type": "application/json",
                         "Accept": "application/json, text/event-stream"},
            )
            with self._post_lock:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    code = resp.status
            if code not in (200, 201, 202):
                raise MCPError(f"MCP SSE POST got HTTP {code} for {method!r}")
            try:
                message = slot.get(timeout=timeout)
            except queue.Empty:
                raise MCPError(f"MCP request {method!r} timed out after {timeout}s")
            return _check_rpc(message, method)
        finally:
            self._pending.drop(msg_id)

    def notify(self, method: str, params: dict | None = None) -> None:
        endpoint = self._await_endpoint(DEFAULT_TIMEOUT)
        payload = json.dumps({"jsonrpc": "2.0", "method": method,
                              "params": params or {}}).encode()
        req = urllib.request.Request(endpoint, data=payload,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT):
            pass

    def close(self) -> None:
        self._stop.set()
        self._reader.join(timeout=5)


# ---- client -----------------------------------------------------------------


class MCPClient:
    """One connected MCP server."""

    def __init__(self, transport: Transport, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.transport = transport
        self.timeout = _validate_timeout(timeout)
        self.server_info: dict = {}
        self._connected = False

    def connect(self) -> dict:
        """Run the MCP handshake. Returns the server's initialize result."""
        result = self.transport.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            },
            timeout=self.timeout,
        )
        if not isinstance(result, dict):
            raise MCPError("MCP initialize returned a malformed result")
        server_info = result.get("serverInfo", {})
        if not isinstance(server_info, dict):
            raise MCPError("MCP initialize returned a malformed serverInfo")
        self.server_info = server_info
        try:
            self.transport.notify("notifications/initialized", {})
        except MCPError:
            pass  # some servers don't care; not fatal
        self._connected = True
        return result

    @property
    def connected(self) -> bool:
        return self._connected

    def list_tools(self) -> list[dict]:
        result = self.transport.request("tools/list", {}, timeout=self.timeout)
        if not isinstance(result, dict):
            raise MCPError("MCP tools/list returned a malformed result")
        tools = result.get("tools", [])
        if not isinstance(tools, list) or not all(
                isinstance(t, dict) for t in tools):
            raise MCPError("MCP tools/list returned a malformed result")
        return tools

    def call_tool(self, name: str, arguments: dict | None = None) -> str:
        """Call a remote tool. Returns text, or an "ERROR: ..." string."""
        if not isinstance(name, str) or not name.strip():
            raise MCPError(f"MCP tool name must be a non-blank string, "
                           f"got {name!r}")
        if arguments is not None and not isinstance(arguments, dict):
            raise MCPError(
                f"MCP tool arguments must be an object, got {arguments!r}")
        result = self.transport.request(
            "tools/call", {"name": name, "arguments": arguments or {}},
            timeout=self.timeout,
        )
        if not isinstance(result, dict):
            raise MCPError(f"MCP tools/call {name!r} returned a malformed result")
        content = result.get("content", [])
        if content is None:
            content = []
        if not isinstance(content, list) or not all(
                isinstance(item, dict) for item in content):
            raise MCPError(f"MCP tools/call {name!r} returned malformed content")
        parts: list[str] = []
        for item in content:
            if item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(f"[{item.get('type', 'unknown')}] "
                             f"{json.dumps(item, ensure_ascii=False, default=str)}")
        text = "\n".join(parts).strip()
        # Only a real JSON true is an error: a truthy string like
        # "false" from a sloppy server must not fail a good call.
        if result.get("isError") is True:
            return f"ERROR: MCP tool {name!r} failed: {text or 'unknown error'}"
        return text

    def close(self) -> None:
        self._connected = False
        self.transport.close()

    def __enter__(self) -> "MCPClient":
        self.connect()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


# ---- config + translation ----------------------------------------------------


def load_mcp_config(path: str | Path | None = None) -> dict:
    """Load ``mcp.json``. Returns ``{"servers": {...}}`` (empty if missing)."""
    p = Path(path).expanduser() if path else DEFAULT_CONFIG
    if not p.exists():
        return {"servers": {}}
    try:
        data = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise MCPError(f"Could not read MCP config {p}: {exc}")
    if not isinstance(data, dict):
        raise MCPError(f"MCP config {p} must be a JSON object")
    if "servers" in data and not isinstance(data["servers"], dict):
        raise MCPError("mcp.json 'servers' must be an object")
    return data


def _build_transport(spec: dict) -> Transport:
    kind = spec.get("transport", "stdio")
    if kind == "stdio":
        if not spec.get("command"):
            raise MCPError("stdio MCP server needs a 'command'")
        # The documented {"command": "python", "args": [...]} form:
        # args are part of the argv, not decoration.
        command = _validate_command(spec.get("command"), spec.get("args"))
        return StdioTransport(command, env=spec.get("env"), cwd=spec.get("cwd"))
    if kind == "sse":
        return SSETransport(_validate_sse_url(spec.get("url")))
    raise MCPError(f"Unknown MCP transport {kind!r} (want 'stdio' or 'sse')")


def _translate_schema(mcp_schema: Any) -> dict:
    """Coerce an MCP inputSchema into a safe, flat JSON Schema object."""
    if not isinstance(mcp_schema, dict):
        return {"type": "object", "properties": {}}
    schema = dict(mcp_schema)
    schema.setdefault("type", "object")
    if not isinstance(schema.get("properties"), dict):
        schema["properties"] = {}
    return schema


def build_mcp_tools(client: MCPClient, server_name: str,
                    allowlist: list[str] | None = None) -> list[Tool]:
    """Translate one connected server's tools into local :class:`Tool`s.

    Tool names are prefixed ``mcp_<server>_<tool>`` to avoid collisions.
    """
    if not isinstance(server_name, str) or not server_name.strip():
        raise MCPError(f"MCP server name must be a non-blank string, "
                       f"got {server_name!r}")
    allowed = _validate_allowlist(allowlist)
    tools: list[Tool] = []
    seen: set[str] = set()
    for spec in client.list_tools():
        name = spec.get("name", "")
        if name is None or name == "":
            continue
        if not isinstance(name, str) or not name.strip():
            raise MCPError(f"MCP server {server_name!r} listed a tool "
                           f"with an invalid name {name!r}")
        if allowed is not None and name not in allowed:
            continue
        if name in seen:
            raise MCPError(f"MCP server {server_name!r} listed tool "
                           f"{name!r} twice")
        seen.add(name)
        description = spec.get("description", name)
        if description is None:
            description = name
        elif not isinstance(description, str):
            description = str(description)

        def _call(_tool_name: str = name, **kwargs: Any) -> str:
            return client.call_tool(_tool_name, kwargs)

        tools.append(Tool(
            name=f"mcp_{server_name}_{name}",
            description=f"[MCP:{server_name}] {description}",
            json_schema=_translate_schema(spec.get("inputSchema")),
            risk="medium",
            func=_call,
        ))
    return tools


def connect_configured(config_path: str | Path | None = None) -> dict[str, MCPClient]:
    """Connect every server in the config. Failed servers are skipped with a
    stderr warning so one bad server can't take down the agent."""
    import sys

    config = load_mcp_config(config_path)
    clients: dict[str, MCPClient] = {}
    servers = config.get("servers", {})
    if not isinstance(servers, dict):
        raise MCPError("mcp.json 'servers' must be an object")
    for name, spec in servers.items():
        if not isinstance(spec, dict):
            print(f"[mcp] skipping {name!r}: not an object", file=sys.stderr)
            continue
        if not isinstance(name, str) or not name.strip():
            print(f"[mcp] skipping server with invalid name {name!r}",
                  file=sys.stderr)
            continue
        transport: Transport | None = None
        try:
            raw_timeout = spec.get("timeout", DEFAULT_TIMEOUT)
            timeout = _validate_timeout(
                DEFAULT_TIMEOUT if raw_timeout is None else raw_timeout)
            transport = _build_transport(spec)
            client = MCPClient(transport, timeout=timeout)
            client.connect()
            clients[name] = client
        except MCPError as exc:
            # A failed handshake must not leak the spawned process /
            # reader thread behind the skipped server.
            if transport is not None:
                try:
                    transport.close()
                except Exception:  # noqa: BLE001 - cleanup is best effort
                    pass
            print(f"[mcp] could not connect to {name!r}: {exc}", file=sys.stderr)
    return clients


def mcp_tools_all(config_path: str | Path | None = None) -> list[Tool]:
    """Connect all configured servers and return their tools as local Tools.

    One server whose tools/list (or allowlist) is malformed is skipped
    with a warning; the other servers' tools still load.
    """
    import sys

    config = load_mcp_config(config_path)
    servers = config.get("servers", {})
    tools: list[Tool] = []
    for name, client in connect_configured(config_path).items():
        spec = servers.get(name, {})
        allowlist = spec.get("tools_allowlist") if isinstance(spec, dict) else None
        try:
            tools.extend(build_mcp_tools(client, name, allowlist))
        except MCPError as exc:
            print(f"[mcp] skipping tools from {name!r}: {exc}",
                  file=sys.stderr)
    return tools


__all__ = [
    "MCPError",
    "Transport",
    "StdioTransport",
    "SSETransport",
    "MCPClient",
    "Tool",
    "load_mcp_config",
    "build_mcp_tools",
    "connect_configured",
    "mcp_tools_all",
    "DEFAULT_CONFIG",
]
