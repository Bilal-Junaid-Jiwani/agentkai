"""WhatsApp channel — EXPERIMENTAL bridge adapter.

There is no native WhatsApp support here, and this module does not pretend
otherwise: WhatsApp has no Bot API for personal accounts, and the web-client
libraries (whatsapp-web.js / Baileys) are Node-only. So agentkai talks to a
small Node **sidecar** over plain HTTP, and the sidecar owns the WhatsApp
Web session (QR pairing happens there):

    sidecar contract (see examples/whatsapp-sidecar/server.js):
      GET  {sidecar_url}/events?since=<unix ts>  -> {"events": [
             {"id": "...", "from": "+15551234567", "text": "...", "ts": 123}]}
      POST {sidecar_url}/send  {"to": "+15551234567", "text": "..."}
             -> {"ok": true}

Setup: run the sidecar (``node server.js``), scan the QR it prints, set
``channels.whatsapp.sidecar_url``, and allowlist your number. Full steps in
channels/README.md. Marked experimental: WhatsApp may rate-limit or ban
numbers that automate the web client — use a spare number.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import httpx

from .core import Channel, InboundMessage

MAX_TEXT = 4000

# Dedup-cache bound: the bridge polls every few seconds, forever, so the
# seen-message-id set must not grow without limit in a long-running gateway.
# Eviction is safe because the sidecar only returns events at/after the
# ``since`` watermark — an evicted id can only be re-sent if the sidecar
# replays history, in which case re-dispatching is the correct fallback.
SEEN_CAP = 5000


class WhatsAppBridge(Channel):
    """Channel adapter over the whatsapp-web.js sidecar (experimental)."""

    name = "whatsapp"

    def __init__(self, sidecar_url: str = "http://localhost:18791",
                 poll_interval: float = 3.0,
                 http_timeout: float = 30.0) -> None:
        super().__init__()
        self.sidecar_url = sidecar_url.rstrip("/")
        self.poll_interval = poll_interval
        self.http_timeout = http_timeout
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._since = time.time()
        # Bounded dedup cache: `_seen_order` holds ids oldest-first so the
        # oldest can be evicted from `_seen` once the cache hits SEEN_CAP.
        self._seen: set[str] = set()
        self._seen_order: deque[str] = deque()

    # -- Channel interface --------------------------------------------------

    def start(self, on_message) -> None:
        self.on_message = on_message
        self._stop.clear()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True,
                                        name="whatsapp-bridge")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def send_text(self, peer_id: str, text: str) -> None:
        self._deliver(peer_id, text)

    # -- sidecar transport (override in tests) --------------------------------

    def _fetch_events(self) -> list[dict]:
        resp = httpx.get(f"{self.sidecar_url}/events",
                         params={"since": self._since},
                         timeout=self.http_timeout)
        resp.raise_for_status()
        data = resp.json()
        events = data.get("events", []) if isinstance(data, dict) else []
        return events if isinstance(events, list) else []

    def _deliver(self, to: str, text: str) -> None:
        resp = httpx.post(f"{self.sidecar_url}/send",
                          json={"to": to, "text": text},
                          timeout=self.http_timeout)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok"):
            raise RuntimeError("sidecar send failed: malformed response")

    # -- polling ---------------------------------------------------------------

    def poll_once(self) -> None:
        """Fetch and dispatch one batch of sidecar events (tests use this).

        One malformed event must not poison the batch: before this, a
        non-dict event or a string ``ts`` raised before the watermark
        advanced, so the same batch crashed every poll forever.
        """
        events = self._fetch_events()
        if not isinstance(events, list):
            return
        for ev in events:
            if not isinstance(ev, dict):
                continue
            raw_id = ev.get("id", "")
            ev_id = str(raw_id) if isinstance(raw_id, (int, str)) \
                and not isinstance(raw_id, bool) else ""
            if ev_id and ev_id in self._seen:
                continue
            if ev_id:
                self._seen.add(ev_id)
                self._seen_order.append(ev_id)
                while len(self._seen_order) > SEEN_CAP:
                    self._seen.discard(self._seen_order.popleft())
            ts = ev.get("ts")
            if isinstance(ts, (int, float)) and not isinstance(ts, bool):
                self._since = max(self._since, float(ts))
            msg = self._parse(ev)
            if msg is not None and self.on_message is not None:
                self.on_message(msg)

    def _poll_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:
                time.sleep(min(30.0, self.poll_interval * 5))
                continue
            time.sleep(self.poll_interval)

    @staticmethod
    def _parse(ev: dict) -> InboundMessage | None:
        if not isinstance(ev, dict):
            return None
        text = ev.get("text")
        sender = ev.get("from", "")
        if not isinstance(text, str) or not text:
            return None
        if isinstance(sender, bool) or not isinstance(sender, (int, str)) \
                or not str(sender).strip():
            return None  # no peer to allowlist-check or reply to
        name = ev.get("name")
        ts = ev.get("ts", 0)
        raw_id = ev.get("id", "")
        return InboundMessage(
            channel="whatsapp",
            peer_id=str(sender).strip(),
            peer_name=name if isinstance(name, str) and name else None,
            text=text,
            message_id=str(raw_id) if isinstance(raw_id, (int, str))
            and not isinstance(raw_id, bool) else "",
            timestamp=float(ts) if isinstance(ts, (int, float))
            and not isinstance(ts, bool) else 0.0,
        )

    def health(self) -> dict:
        """Probe the sidecar (used by setup docs / diagnostics)."""
        try:
            resp = httpx.get(f"{self.sidecar_url}/health",
                             timeout=self.http_timeout)
            return {"ok": resp.status_code == 200, "detail": resp.text[:200]}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
