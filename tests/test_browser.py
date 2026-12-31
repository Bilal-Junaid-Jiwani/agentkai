"""Tests for agentkai.browser — real Chromium engine + agent tools.

The Playwright layer is faked: no browser, no network. Real-Chromium tests
are marked and skipped unless AGENTKAI_REAL_BROWSER=1.
"""
from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

from agentkai import browser as B
from agentkai.browser import BrowserSession, browser_tools
from agentkai.tools import PermissionDenied, ApprovalRequired

# Real resolver, captured before fixtures monkeypatch socket.getaddrinfo.
# Literal IPs (e.g. 169.254.169.254) resolve without touching DNS.
_REAL_GETADDRINFO = socket.getaddrinfo

REAL_BROWSER = os.environ.get("AGENTKAI_REAL_BROWSER") == "1"
needs_real_browser = pytest.mark.skipif(
    not REAL_BROWSER, reason="needs real Chromium: AGENTKAI_REAL_BROWSER=1"
)


# ---- fake playwright layer -------------------------------------------------

class FakeHandle:
    def __init__(self, info):
        self._info = info
        self.clicked = False
        self.filled = None
        self.pressed_keys = []
        self.typed = None
        self.waited = False

    def evaluate(self, js):
        return self._info

    def click(self, timeout=None):
        self.clicked = True

    def fill(self, text, timeout=None):
        self.filled = text

    def press(self, key, timeout=None):
        self.pressed_keys.append(key)

    def type(self, text, timeout=None):
        self.typed = text

    def wait_for(self, timeout=None):
        self.waited = True


class FakeLocator:
    def __init__(self, handles):
        self._handles = handles

    def count(self):
        return len(self._handles)

    @property
    def first(self):
        return self._handles[0]

    def click(self, timeout=None):
        self.first.click(timeout=timeout)

    def fill(self, text, timeout=None):
        self.first.fill(text, timeout=timeout)

    def press(self, key, timeout=None):
        self.first.press(key, timeout=timeout)

    def wait_for(self, timeout=None):
        self.first.wait_for(timeout=timeout)


class FakeKeyboard:
    def __init__(self):
        self.pressed = []

    def press(self, key):
        self.pressed.append(key)


class FakeDownload:
    def __init__(self, filename):
        self.suggested_filename = filename
        self.saved_to = None
        self.cancelled = False

    def save_as(self, path):
        self.saved_to = path
        Path(path).write_bytes(b"fake-download-bytes")

    def cancel(self):
        self.cancelled = True


class FakeExpectDownload:
    def __init__(self, download):
        self._download = download

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def value(self):
        return self._download


class FakePage:
    def __init__(self, url="https://example.com/"):
        self.url = url
        self.keyboard = FakeKeyboard()
        self.handles = [
            FakeHandle({"tag": "button", "type": "", "text": "Sign in",
                        "name": "", "href": "", "id": "login"}),
            FakeHandle({"tag": "input", "type": "text", "text": "",
                        "name": "q", "href": "", "id": ""}),
        ]
        self.selector_map = {"#login": self.handles[0]}
        self.text_map = {"Sign in": [self.handles[0]]}
        self.body_text = "Example page body text. " * 10
        self.next_download_filename = "report.pdf"
        self.last_download = None
        self.went_back = False
        self.went_forward = False
        self.reloaded = False
        self.closed = False
        self.waited_selector = None

    def title(self):
        return "Fake Title"

    def goto(self, url, wait_until=None):
        self.url = url

    def go_back(self):
        self.went_back = True
        self.url = "https://example.com/prev"

    def go_forward(self):
        self.went_forward = True

    def reload(self, wait_until=None):
        self.reloaded = True

    def close(self):
        self.closed = True

    def query_selector_all(self, selector):
        return list(self.handles)

    def query_selector(self, selector):
        return self.selector_map.get(selector)

    def get_by_text(self, text):
        return FakeLocator(self.text_map.get(text, []))

    def inner_text(self, selector):
        return self.body_text

    def screenshot(self, path=None):
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nfake")

    def wait_for_selector(self, selector, timeout=None):
        self.waited_selector = selector

    def wait_for_load_state(self, state, timeout=None):
        pass

    def expect_download(self):
        dl = FakeDownload(self.next_download_filename)
        self.last_download = dl
        return FakeExpectDownload(dl)


class FakeRoute:
    def __init__(self):
        self.aborted = False
        self.continued = False

    def abort(self, *args):
        self.aborted = True

    def continue_(self, *args):
        self.continued = True


class FakeRequest:
    def __init__(self, url):
        self.url = url


class FakeContext:
    def __init__(self):
        self.pages = [FakePage()]
        self.launch_kwargs = {}
        self.closed = False
        self.routes = []  # [(pattern, handler)]

    def route(self, pattern, handler):
        self.routes.append((pattern, handler))

    def new_page(self):
        page = FakePage(url="about:blank")
        self.pages.append(page)
        return page

    def set_default_navigation_timeout(self, ms):
        pass

    def set_default_timeout(self, ms):
        pass

    def close(self):
        self.closed = True


class FakeChromium:
    def __init__(self):
        self.contexts = []

    def launch_persistent_context(self, *args, **kwargs):
        ctx = FakeContext()
        ctx.launch_kwargs = kwargs
        self.contexts.append(ctx)
        return ctx


class FakePlaywright:
    def __init__(self):
        self.chromium = FakeChromium()
        self.stopped = False

    def stop(self):
        self.stopped = True


@pytest.fixture()
def session():
    s = BrowserSession(playwright_factory=lambda: FakePlaywright())
    yield s
    s.close()


@pytest.fixture()
def tools(session):
    return {t.name: t for t in browser_tools(session)}


@pytest.fixture(autouse=True)
def _hermetic_dns(monkeypatch):
    """Browser URL validation resolves the host; keep the suite hermetic.

    Every hostname resolves to a public IP here, so navigation tests never
    touch real DNS. Individual tests override getaddrinfo for their case.
    """
    import agentkai.tools as tools_mod

    def fake_getaddrinfo(host, port, *a, **k):
        return [(2, 1, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", fake_getaddrinfo)


# ---- lifecycle -------------------------------------------------------------

def test_lazy_start(session):
    assert session.started is False
    session.ensure_started()
    assert session.started is True


def test_persistent_profile_used():
    captured = {}

    class CapChromium(FakeChromium):
        def launch_persistent_context(self, *args, **kwargs):
            captured.update(kwargs)
            return super().launch_persistent_context(*args, **kwargs)

    class CapPW(FakePlaywright):
        def __init__(self):
            self.chromium = CapChromium()

    s = BrowserSession(playwright_factory=lambda: CapPW())
    s.ensure_started()
    try:
        assert captured["accept_downloads"] is True
        assert "downloads_path" in captured
        assert s.headless is True
    finally:
        s.close()


def test_missing_playwright_gives_helpful_error(monkeypatch):
    def _boom():
        raise B.BrowserUnavailable("playwright is not installed. Run: X")
    monkeypatch.setattr(B, "_require_playwright_factory", _boom)
    s = BrowserSession()
    tool = browser_tools(s)[0]
    result = tool.run(url="https://example.com/")
    assert result.startswith("ERROR:")
    assert "playwright" in result


# ---- navigation ------------------------------------------------------------

def test_goto_ok(session, tools):
    out = tools["browser_goto"].run(url="https://example.com/")
    assert out["url"] == "https://example.com/"
    assert out["title"] == "Fake Title"


def test_goto_blocks_file_url(tools):
    out = tools["browser_goto"].run(url="file:///etc/passwd")
    assert out.startswith("ERROR:")
    assert "file" in out


def test_goto_blocks_javascript_url(tools):
    out = tools["browser_goto"].run(url="javascript:alert(1)")
    assert out.startswith("ERROR:")


def test_goto_blocks_embedded_credentials(tools):
    out = tools["browser_goto"].run(url="https://user:pass@example.com/")
    assert out.startswith("ERROR:")
    assert "credentials" in out


def test_goto_rejects_empty(tools):
    out = tools["browser_goto"].run(url="   ")
    assert out.startswith("ERROR:")


def test_goto_allows_public_host():
    # hermetic DNS fixture resolves everything to a public IP
    assert B._validate_url("https://example.com/page") == "https://example.com/page"


def test_goto_blocks_private_host(tools, monkeypatch):
    import agentkai.tools as tools_mod

    def fake_getaddrinfo(host, port, *a, **k):
        return [(2, 1, 6, "", ("192.168.1.5", 0))]

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", fake_getaddrinfo)
    out = tools["browser_goto"].run(url="http://example.com/")
    assert out.startswith("ERROR:")
    assert "non-public" in out


def test_goto_blocks_loopback(tools, monkeypatch):
    import agentkai.tools as tools_mod

    def fake_getaddrinfo(host, port, *a, **k):
        return [(2, 1, 6, "", ("127.0.0.1", 0))]

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", fake_getaddrinfo)
    out = tools["browser_goto"].run(url="http://localhost:8501/")
    assert out.startswith("ERROR:")
    assert "non-public" in out


def test_goto_blocks_link_local_metadata_ip(tools, monkeypatch):
    # 169.254.169.254 is a literal IP: the real resolver needs no DNS for
    # it, so this exercises the actual link-local refusal end to end.
    import agentkai.tools as tools_mod

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", _REAL_GETADDRINFO)
    with pytest.raises(B.BrowserError, match="non-public"):
        B._validate_url("http://169.254.169.254/latest/meta-data/")


def test_goto_rejects_unresolvable_host(tools, monkeypatch):
    import agentkai.tools as tools_mod
    import socket as socket_mod

    def boom(host, port, *a, **k):
        raise socket_mod.gaierror("nope")

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", boom)
    out = tools["browser_goto"].run(url="http://nonexistent.invalid/")
    assert out.startswith("ERROR:")
    assert "resolve" in out


def test_back(session, tools):
    out = tools["browser_back"].run()
    assert out["url"] == "https://example.com/prev"
    assert session._page.went_back is True


def test_forward(session):
    out = session.forward()
    assert session._page.went_forward is True
    assert out["url"]


# ---- snapshot / read -------------------------------------------------------

def test_snapshot_lists_refs(session, tools):
    out = tools["browser_read"].run()
    assert "[e1] <button> Sign in" in out["elements"]
    assert "[e2] <input>" in out["elements"]
    assert "Example page body text" in out["text"]
    assert "hint" in out


def test_browser_read_max_chars_actually_reaches_the_page(session, tools):
    # Regression (0.6.80): _read truncated the snapshot's already
    # 4,000-char text, so max_chars=20000 silently returned 4,000.
    session.ensure_started()
    session._page.body_text = "x" * 20_000
    out = tools["browser_read"].run(max_chars=20_000)
    assert len(out["text"]) == 20_000
    assert out["text_truncated"] is False
    out = tools["browser_read"].run(max_chars=1_000)
    assert len(out["text"]) == 1_000
    assert out["text_truncated"] is True
    # Numeric strings from weak providers still work; the 50k cap holds.
    out = tools["browser_read"].run(max_chars="999999")
    assert len(out["text"]) == 20_000
    # Malformed limits are a clean error, never a raw int() traceback
    # type or True silently meaning 256 chars.
    for bad in ("abc", None, True, [1], float("nan"), float("inf")):
        out = tools["browser_read"].run(max_chars=bad)
        assert out.startswith("ERROR: BrowserError: max_chars"), bad
    with pytest.raises(B.BrowserError, match="max_chars"):
        session.read("abc")  # type: ignore[arg-type]


def test_snapshot_invalidates_refs_on_navigation(session):
    session.snapshot()
    assert "e1" in session._refs
    session.goto("https://example.com/other")
    assert session._refs == {}


# ---- acting ----------------------------------------------------------------

def test_click_by_ref(session, tools):
    session.snapshot()
    out = tools["browser_click"].run(target="e1")
    assert out["ok"] is True
    assert session._page.handles[0].clicked is True


def test_click_by_css_selector(session, tools):
    out = tools["browser_click"].run(target="#login")
    assert out["ok"] is True
    assert session._page.handles[0].clicked is True


def test_click_by_visible_text(session, tools):
    out = tools["browser_click"].run(target="Sign in")
    assert out["ok"] is True
    assert session._page.handles[0].clicked is True


def test_click_unknown_target_is_error(session, tools):
    session.snapshot()
    out = tools["browser_click"].run(target="no-such-thing-xyz")
    assert out.startswith("ERROR:")
    assert "snapshot" in out


def test_click_empty_target_is_error(tools):
    out = tools["browser_click"].run(target="  ")
    assert out.startswith("ERROR:")


def test_fill_and_submit(session, tools):
    session.snapshot()
    out = tools["browser_fill"].run(target="e2", text="hello", submit=True)
    assert out["ok"] is True
    assert out["submitted"] is True
    handle = session._page.handles[1]
    assert handle.filled == "hello"
    assert handle.pressed_keys == ["Enter"]


def test_fill_by_snapshot_label(session, tools):
    # "q" is the input's name/placeholder label, not visible text or a ref
    session.snapshot()
    out = tools["browser_fill"].run(target="q", text="hello")
    assert out["ok"] is True
    assert session._page.handles[1].filled == "hello"


def test_http_form_submit_warns(session, tools, capsys):
    session.ensure_started()
    session._page.url = "http://example.com/login"
    session.snapshot()
    tools["browser_fill"].run(target="e2", text="x", submit=True)
    err = capsys.readouterr().err
    assert "WARNING" in err and "http://" in err


def test_https_form_submit_no_warning(session, tools, capsys):
    session.snapshot()
    tools["browser_fill"].run(target="e2", text="x", submit=True)
    assert capsys.readouterr().err == ""


def test_press_key_on_page(session):
    out = session.press("Escape")
    assert out["ok"] is True
    assert session._page.keyboard.pressed == ["Escape"]


def test_wait_for_text(session):
    out = session.wait_for(text="Sign in")
    assert out["ok"] is True
    assert session._page.handles[0].waited is True


def test_wait_for_selector(session):
    out = session.wait_for(selector="#login")
    assert out["ok"] is True
    assert session._page.waited_selector == "#login"


# ---- screenshots / downloads -----------------------------------------------

def test_screenshot(session, tools, tmp_path, monkeypatch):
    monkeypatch.setattr(B, "SCREENSHOT_DIR", tmp_path / "shots")
    out = tools["browser_screenshot"].run()
    p = Path(out["path"])
    assert p.parent == tmp_path / "shots"
    assert p.suffix == ".png" and p.stat().st_size > 0


def test_download_allowlisted(session, tools, tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DOWNLOAD_DIR", tmp_path / "dl")
    session.snapshot()
    out = tools["browser_download"].run(target="e1")
    p = Path(out["path"])
    assert p.parent == tmp_path / "dl"
    assert p.suffix == ".pdf" and p.stat().st_size > 0


def test_download_blocked_executable(session, tools, tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DOWNLOAD_DIR", tmp_path / "dl")
    session.ensure_started()
    session._page.next_download_filename = "setup.exe"
    session.snapshot()
    out = tools["browser_download"].run(target="e1")
    assert out.startswith("ERROR:")
    assert "allowlist" in out
    assert session._page.last_download.cancelled is True


def test_download_unique_naming(session, tools, tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DOWNLOAD_DIR", tmp_path / "dl")
    session.snapshot()
    first = tools["browser_download"].run(target="e1")["path"]
    second = tools["browser_download"].run(target="e1")["path"]
    assert first != second
    assert Path(second).name.startswith("report-1")


# ---- tabs ------------------------------------------------------------------

def test_new_tab_switch_close(session):
    r = session.new_tab("https://example.com/a")
    assert r["tab"] == 1
    assert len(session._pages) == 2
    session.switch_tab(0)
    assert session._page is session._pages[0]
    out = session.close_tab(1)
    assert out["tabs"] == 1


def test_cannot_close_last_tab(session):
    out = session.close()
    assert out is None
    s2 = BrowserSession(playwright_factory=lambda: FakePlaywright())
    s2.ensure_started()
    with pytest.raises(B.BrowserError):
        s2.close_tab(0)
    s2.close()


# ---- tool registry / risks / gates ------------------------------------------

EXPECTED_RISKS = {
    "browser_goto": "medium",
    "browser_read": "medium",
    "browser_click": "high",
    "browser_fill": "high",
    "browser_screenshot": "medium",
    "browser_download": "high",
    "browser_back": "medium",
}


def test_tool_names_and_risks(tools):
    assert set(tools) == set(EXPECTED_RISKS)
    for name, risk in EXPECTED_RISKS.items():
        assert tools[name].risk == risk, name


def test_tool_schemas_are_flat(tools):
    for tool in tools.values():
        schema = tool.to_openai_schema()
        assert schema["type"] == "function"
        assert schema["function"]["name"] == tool.name


def test_gate_deny_raises(tools):
    with pytest.raises(PermissionDenied):
        tools["browser_click"].run(
            _gate=lambda action: "deny", target="e1")


def test_gate_ask_raises_approval(tools):
    with pytest.raises(ApprovalRequired):
        tools["browser_goto"].run(
            _gate=lambda action: "ask", url="https://example.com/")


def test_gate_sees_tool_risk_and_args(tools):
    seen = {}

    def gate(action):
        seen.update(action)
        return "allow"

    tools["browser_fill"].run(_gate=gate, target="e1", text="x")
    assert seen["tool"] == "browser_fill"
    assert seen["risk"] == "high"
    assert seen["args"]["text"] == "x"


# ---- network request gate --------------------------------------------------

def _gated(session, url):
    """Drive the session's route handler for one request URL."""
    assert session._context.routes, "no route handler registered"
    pattern, handler = session._context.routes[0]
    assert pattern == "**/*"
    route = FakeRoute()
    handler(route, FakeRequest(url))
    return route


def test_gate_registered_on_start(session):
    session.ensure_started()
    assert len(session._context.routes) == 1
    assert session._context.routes[0][0] == "**/*"


def test_gate_lets_public_requests_through(session):
    # hermetic DNS fixture: everything resolves to a public IP
    session.ensure_started()
    route = _gated(session, "https://example.com/app.js")
    assert route.continued and not route.aborted
    route = _gated(session, "wss://example.com/socket")
    assert route.continued and not route.aborted


def test_gate_aborts_metadata_redirect_hop(session, monkeypatch):
    # Literal link-local IP: the real resolver needs no DNS for it, so
    # this exercises the true refusal path — a redirect to the cloud
    # metadata endpoint is aborted hop-by-hop.
    import agentkai.tools as tools_mod
    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", _REAL_GETADDRINFO)
    session.ensure_started()
    route = _gated(session, "http://169.254.169.254/latest/meta-data/")
    assert route.aborted and not route.continued


def test_gate_aborts_loopback(session, monkeypatch):
    import agentkai.tools as tools_mod
    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", _REAL_GETADDRINFO)
    session.ensure_started()
    route = _gated(session, "http://127.0.0.1:8501/rpc")
    assert route.aborted and not route.continued


def test_gate_aborts_private_host(session, monkeypatch):
    import agentkai.tools as tools_mod

    def fake_getaddrinfo(host, port, *a, **k):
        return [(2, 1, 6, "", ("192.168.1.5", 0))]

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", fake_getaddrinfo)
    session.ensure_started()
    route = _gated(session, "http://example.com/internal")
    assert route.aborted and not route.continued


def test_gate_aborts_unresolvable_host(session, monkeypatch):
    import agentkai.tools as tools_mod
    import socket as socket_mod

    def boom(host, port, *a, **k):
        raise socket_mod.gaierror("nope")

    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", boom)
    session.ensure_started()
    route = _gated(session, "http://ghost.invalid/x")
    assert route.aborted and not route.continued


def test_gate_aborts_file_urls(session):
    session.ensure_started()
    route = _gated(session, "file:///etc/passwd")
    assert route.aborted and not route.continued


def test_gate_lets_harmless_schemes_through(session):
    session.ensure_started()
    for url in ("data:image/png;base64,iVBOR",
                "blob:https://example.com/abc",
                "about:blank",
                "chrome://newtab/"):
        route = _gated(session, url)
        assert route.continued and not route.aborted, url


def test_gate_aborts_ws_to_loopback(session, monkeypatch):
    import agentkai.tools as tools_mod
    monkeypatch.setattr(tools_mod.socket, "getaddrinfo", _REAL_GETADDRINFO)
    session.ensure_started()
    route = _gated(session, "ws://127.0.0.1:9000/sock")
    assert route.aborted and not route.continued


def test_gate_fail_closed_on_broken_route(session):
    # A route object that explodes must not let the request through.
    session.ensure_started()
    _, handler = session._context.routes[0]

    class BoomRoute:
        def abort(self, *a):
            raise RuntimeError("nope")

        def continue_(self, *a):
            raise AssertionError("must not continue")

    handler(BoomRoute(), FakeRequest("https://example.com/"))  # no raise


# ---- real browser (opt-in) ---------------------------------------------------

@pytest.mark.real_browser
@needs_real_browser
def test_real_goto_and_snapshot(tmp_path):
    pytest.importorskip("playwright")
    s = BrowserSession(headless=True)
    try:
        s.ensure_started()
        out = s.goto("https://example.com/")
        assert "example.com" in out["url"]
        snap = s.snapshot()
        assert snap["title"]
        shot = s.screenshot()
        assert Path(shot["path"]).stat().st_size > 0
    finally:
        s.close()


@pytest.mark.real_browser
@needs_real_browser
def test_real_selector_resolution():
    pytest.importorskip("playwright")
    s = BrowserSession(headless=True)
    try:
        s.ensure_started()
        s.goto("https://example.com/")
        s.snapshot()
        # example.com has a single link; resolve it by visible text
        s.click("More information")
        assert "iana.org" in s._page.url
    finally:
        s.close()
