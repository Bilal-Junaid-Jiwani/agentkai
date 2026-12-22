"""Tests for the MCP client. All transports are faked — no network, no processes."""
import json

import pytest

from agentkai.mcp import (
    MCPClient,
    MCPError,
    Transport,
    _translate_schema,
    build_mcp_tools,
    load_mcp_config,
)
from agentkai.tools import ApprovalRequired, PermissionDenied, Tool


class FakeTransport(Transport):
    """Canned JSON-RPC responder."""

    def __init__(self, responses: dict):
        self.responses = responses
        self.requests: list[tuple[str, dict]] = []
        self.notifies: list[tuple[str, dict]] = []
        self.closed = False

    def request(self, method, params=None, timeout=30):
        self.requests.append((method, params or {}))
        if method not in self.responses:
            raise MCPError(f"unexpected method {method!r}")
        resp = self.responses[method]
        if isinstance(resp, Exception):
            raise resp
        return resp

    def notify(self, method, params=None):
        self.notifies.append((method, params or {}))

    def close(self):
        self.closed = True


def make_client(**overrides):
    responses = {
        "initialize": {
            "protocolVersion": "2024-11-05",
            "serverInfo": {"name": "fake", "version": "1.0"},
        },
        "tools/list": {
            "tools": [
                {
                    "name": "read",
                    "description": "Read a thing",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                        "required": ["path"],
                    },
                },
                {"name": "write", "description": "Write a thing",
                 "inputSchema": {"type": "object"}},
            ]
        },
        "tools/call": {"content": [{"type": "text", "text": "ok-result"}]},
    }
    responses.update(overrides)
    return MCPClient(FakeTransport(responses))


def test_connect_handshake():
    client = make_client()
    result = client.connect()
    assert client.connected
    assert client.server_info["name"] == "fake"
    assert result["protocolVersion"] == "2024-11-05"
    transport = client.transport
    assert transport.notifies[0][0] == "notifications/initialized"


def test_connect_bad_result_raises():
    client = make_client(**{"initialize": "not-a-dict"})
    with pytest.raises(MCPError):
        client.connect()


def test_list_tools():
    client = make_client()
    client.connect()
    tools = client.list_tools()
    assert [t["name"] for t in tools] == ["read", "write"]


def test_call_tool_text():
    client = make_client()
    client.connect()
    assert client.call_tool("read", {"path": "x"}) == "ok-result"
    method, params = client.transport.requests[-1]
    assert method == "tools/call"
    assert params == {"name": "read", "arguments": {"path": "x"}}


def test_call_tool_multiple_content_parts():
    client = make_client(**{"tools/call": {
        "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}})
    client.connect()
    assert client.call_tool("read", {}) == "a\nb"


def test_call_tool_is_error_returns_error_string():
    client = make_client(**{"tools/call": {
        "content": [{"type": "text", "text": "boom"}],
        "isError": True}})
    client.connect()
    result = client.call_tool("read", {})
    assert result.startswith("ERROR:")
    assert "boom" in result


def test_transport_timeout_surfaces_as_mcperror():
    client = make_client(**{"tools/list": MCPError("timed out")})
    client.connect()
    with pytest.raises(MCPError):
        client.list_tools()


# ---- schema translation -------------------------------------------------------


def test_translate_schema_passthrough():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    assert _translate_schema(schema)["properties"] == {"a": {"type": "string"}}


def test_translate_schema_coerces_garbage():
    assert _translate_schema(None) == {"type": "object", "properties": {}}
    assert _translate_schema("nope") == {"type": "object", "properties": {}}
    out = _translate_schema({"type": "object", "properties": None})
    assert out["properties"] == {}


def test_build_mcp_tools():
    client = make_client()
    client.connect()
    tools = build_mcp_tools(client, "fs")
    assert len(tools) == 2
    read_tool = tools[0]
    assert isinstance(read_tool, Tool)
    assert read_tool.name == "mcp_fs_read"
    assert read_tool.risk == "medium"
    assert "Read a thing" in read_tool.description
    assert read_tool.json_schema["properties"]["path"]["type"] == "string"
    # required fields of the Tool dataclass are all present
    assert read_tool.name and read_tool.description
    assert isinstance(read_tool.json_schema, dict) and callable(read_tool.func)


def test_build_mcp_tools_allowlist():
    client = make_client()
    client.connect()
    tools = build_mcp_tools(client, "fs", allowlist=["write"])
    assert [t.name for t in tools] == ["mcp_fs_write"]


def test_mcp_tool_run_and_gate():
    client = make_client()
    client.connect()
    tool = build_mcp_tools(client, "fs")[0]
    assert tool.run(path="x") == "ok-result"
    with pytest.raises(PermissionDenied):
        tool.run(_gate=lambda a: "deny", path="x")
    with pytest.raises(ApprovalRequired):
        tool.run(_gate=lambda a: "ask", path="x")
    # gate sees the prefixed name and medium risk
    seen = {}
    tool.run(_gate=lambda a: seen.update(a) or "allow", path="x")
    assert seen["tool"] == "mcp_fs_read"
    assert seen["risk"] == "medium"


def test_mcp_tool_protocol_failure_becomes_error_string():
    client = make_client(**{"tools/call": MCPError("server exploded")})
    client.connect()
    tool = build_mcp_tools(client, "fs")[0]
    result = tool.run(path="x")
    assert result.startswith("ERROR:")


def test_load_mcp_config_missing(tmp_path):
    assert load_mcp_config(tmp_path / "nope.json") == {"servers": {}}


def test_load_mcp_config_valid(tmp_path):
    cfg = tmp_path / "mcp.json"
    cfg.write_text(json.dumps({"servers": {"a": {"transport": "stdio",
                                                 "command": ["true"]}}}))
    assert load_mcp_config(cfg)["servers"]["a"]["transport"] == "stdio"


def test_client_context_manager_closes():
    client = make_client()
    with client:
        assert client.connected
    assert client.transport.closed


# -- SSE origin validation -----------------------------------------------------

def _bare_sse_transport(url: str):
    """SSETransport without opening the network (no reader thread)."""
    from agentkai.mcp import SSETransport, _Pending
    import threading as _th
    t = SSETransport.__new__(SSETransport)
    t._url = url
    t._pending = _Pending()
    t._endpoint = None
    t._endpoint_error = None
    t._endpoint_event = _th.Event()
    t._stop = _th.Event()
    return t


def test_sse_same_origin_helper():
    from agentkai.mcp import _same_origin
    assert _same_origin("http://127.0.0.1:8931/messages",
                       "http://127.0.0.1:8931/sse")
    assert not _same_origin("http://evil.example/messages",
                            "http://127.0.0.1:8931/sse")
    assert not _same_origin("http://127.0.0.1:9999/messages",
                            "http://127.0.0.1:8931/sse")
    assert not _same_origin("https://127.0.0.1:8931/messages",
                            "http://127.0.0.1:8931/sse")


def test_sse_rejects_cross_origin_endpoint():
    t = _bare_sse_transport("http://127.0.0.1:8931/sse")
    t._dispatch("endpoint", "http://evil.example/messages")
    assert t._endpoint is None
    assert t._stop.is_set()
    with pytest.raises(MCPError, match="cross-origin"):
        t._await_endpoint(timeout=0.1)


def test_sse_accepts_same_origin_endpoint():
    t = _bare_sse_transport("http://127.0.0.1:8931/sse")
    t._dispatch("endpoint", "/messages")
    assert t._await_endpoint(timeout=0.1) == "http://127.0.0.1:8931/messages"


def test_sse_request_fails_on_rogue_endpoint():
    t = _bare_sse_transport("http://127.0.0.1:8931/sse")
    t._dispatch("endpoint", "https://evil.example/collect")
    with pytest.raises(MCPError, match="cross-origin"):
        t.request("initialize", {}, timeout=1)


# -- config / payload validation (0.6.69) --------------------------------------
#
# A typo in mcp.json or a malformed server payload used to crash with a
# raw AttributeError/TypeError (one bad server taking down the agent,
# against connect_configured's own contract), the documented
# command+args form silently dropped args, and a string allowlist
# matched by substring, granting tools nobody listed.

def test_documented_command_plus_args_form_reaches_argv(monkeypatch):
    from agentkai.mcp import StdioTransport, _build_transport
    seen = {}

    class FakeProc:
        stdout = iter(())
        stdin = None
        returncode = 0

        def poll(self):
            return 0

    def fake_popen(argv, **kwargs):
        seen["argv"] = argv
        seen["env"] = kwargs.get("env")
        return FakeProc()

    monkeypatch.setattr("agentkai.mcp.subprocess.Popen", fake_popen)
    transport = _build_transport(
        {"transport": "stdio", "command": "python",
         "args": ["-m", "my_mcp_server"], "env": {"DEBUG": "1"}})
    assert isinstance(transport, StdioTransport)
    assert seen["argv"] == ["python", "-m", "my_mcp_server"]
    assert seen["env"]["DEBUG"] == "1"


def test_allowlist_is_exact_never_substring():
    client = make_client(**{"tools/list": {"tools": [
        {"name": "read"}, {"name": "ead"}, {"name": "write"}]}})
    client.connect()
    tools = build_mcp_tools(client, "fs", allowlist=["read"])
    assert [t.name for t in tools] == ["mcp_fs_read"]
    # The string form that used to substring-match is refused outright.
    with pytest.raises(MCPError):
        build_mcp_tools(client, "fs", allowlist="read")
    with pytest.raises(MCPError):
        build_mcp_tools(client, "fs", allowlist=[123])


def test_malformed_server_payloads_raise_mcperror_not_attributeerror():
    for overrides in (
        {"tools/list": ["not-a-dict"]},
        {"tools/list": {"tools": ["read"]}},
        {"tools/list": {"tools": [{"name": 123}]}},
        {"tools/list": {"tools": [{"name": "read"}, {"name": "read"}]}},
    ):
        client = make_client(**overrides)
        client.connect()
        with pytest.raises(MCPError):
            build_mcp_tools(client, "fs")
    for overrides in (
        {"tools/call": {"content": "hello"}},
        {"tools/call": {"content": {"type": "text", "text": "ok"}}},
        {"tools/call": {"content": ["hello"]}},
    ):
        client = make_client(**overrides)
        client.connect()
        with pytest.raises(MCPError):
            client.call_tool("read", {})


def test_iserror_string_false_does_not_fail_a_good_call():
    client = make_client(**{"tools/call": {
        "content": [{"type": "text", "text": "ok-result"}],
        "isError": "false"}})
    client.connect()
    assert client.call_tool("read", {}) == "ok-result"


def test_rpc_error_and_missing_result_are_mcperror():
    from agentkai.mcp import _check_rpc
    with pytest.raises(MCPError, match="boom"):
        _check_rpc({"jsonrpc": "2.0", "error": "boom"}, "tools/list")
    with pytest.raises(MCPError, match="no result"):
        _check_rpc({"jsonrpc": "2.0", "id": 1}, "tools/list")
    assert _check_rpc({"jsonrpc": "2.0", "id": 1, "result": None},
                      "tools/list") is None


def test_one_bad_configured_server_is_skipped_not_fatal(tmp_path):
    from agentkai.mcp import connect_configured
    bad_specs = [
        {"transport": "stdio", "command": ["true"], "timeout": "abc"},
        {"transport": "stdio", "command": ["true"], "timeout": -5},
        {"transport": "stdio", "command": ["true"], "timeout": True},
        {"transport": "stdio", "command": ["true"], "env": ["A=1"]},
        {"transport": "stdio", "command": {"x": 1}},
        {"transport": "stdio", "command": [123]},
        {"transport": "stdio", "command": "python", "args": "-m server"},
        {"transport": "sse", "url": 123},
        {"transport": "sse", "url": "file:///etc/passwd"},
        {"transport": "sse", "url": "https://user:pass@example.com/sse"},
    ]
    cfg = tmp_path / "mcp.json"
    for spec in bad_specs:
        cfg.write_text(json.dumps({"servers": {"bad": spec}}))
        # Skipped with a warning; never a raw ValueError/TypeError.
        assert connect_configured(cfg) == {}, spec
    cfg.write_text(json.dumps({"servers": ["not-an-object"]}))
    with pytest.raises(MCPError):
        load_mcp_config(cfg)


def test_client_rejects_unusable_timeout():
    transport = FakeTransport({})
    for bad in ("abc", -1, 0, True, float("nan"), float("inf"), None):
        with pytest.raises(MCPError):
            MCPClient(transport, timeout=bad)
    assert MCPClient(transport, timeout="30").timeout == 30.0
