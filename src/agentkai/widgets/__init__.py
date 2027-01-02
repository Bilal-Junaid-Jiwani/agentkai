"""Interactive chat widgets: rich in-chat UI the agent can emit.

Channels (WhatsApp/Telegram/Discord/WebChat) and the dashboard render
native UI from a small versioned JSON protocol. The agent never renders
anything itself — it produces a widget payload with the builders below
(or the ``render_widget`` tool), and the client decides how to display it.

Protocol version: 1. Full spec: ``src/agentkai/widgets/PROTOCOL.md``.
"""
from __future__ import annotations

import json
import math
from typing import Any, Literal

from ..tools import Tool

PROTOCOL_VERSION = 1

WIDGET_TYPES = ("options", "form", "card", "map")

FORM_FIELD_TYPES = ("text", "number", "date", "select", "boolean")


class WidgetError(Exception):
    """Invalid widget payload."""


# ---- builders ---------------------------------------------------------------

# ---- builder input checks ---------------------------------------------------
# validate_widget enforces these invariants on raw payloads (0.6.62), but
# the builders themselves trusted their arguments: str() invented ids like
# "['x']" from a list, bool("false") inverted allow_multiple/required to
# True, a non-string question crashed with AttributeError, and create_card
# emitted a body validate_widget itself rejects. Builders now refuse the
# same malformed input with WidgetError, so builder output always
# validates.

def _builder_text(value, what: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise WidgetError(f"{what} must be a string" if allow_empty
                          else f"{what} must be a non-empty string")
    return value.strip() if not allow_empty else value


def _builder_bool(value, what: str) -> bool:
    if not isinstance(value, bool):
        raise WidgetError(f"{what} must be a boolean")
    return value


def _builder_list(value, what: str) -> list:
    if not isinstance(value, (list, tuple)) or not value:
        raise WidgetError(f"{what} needs a non-empty list")
    return list(value)


def create_options(question: str, options: list[dict],
                   allow_multiple: bool = False,
                   title: str | None = None) -> dict:
    """Tappable option buttons. Each option: {"id", "label", "description"?}."""
    question = _builder_text(question, "options widget question")
    options = _builder_list(options, "options widget")
    norm = []
    seen = set()
    for i, opt in enumerate(options):
        if not isinstance(opt, dict):
            raise WidgetError(f"option {i} must be a dict")
        oid = _builder_text(opt.get("id", f"opt-{i}"), f"option {i} 'id'")
        label = _builder_text(opt.get("label"), f"option {i} 'label'")
        if oid in seen:
            raise WidgetError(f"duplicate option id {oid!r}")
        seen.add(oid)
        item: dict[str, Any] = {"id": oid, "label": label}
        if opt.get("description"):
            item["description"] = _builder_text(
                opt["description"], f"option {i} 'description'")
        norm.append(item)
    payload: dict[str, Any] = {
        "version": PROTOCOL_VERSION,
        "type": "options",
        "question": question,
        "options": norm,
        "allow_multiple": _builder_bool(allow_multiple, "'allow_multiple'"),
    }
    if title is not None:
        payload["title"] = _builder_text(title, "options widget title")
    return payload


def create_form(title: str, fields: list[dict],
                submit_label: str = "Submit") -> dict:
    """A small input form. Each field: {"id", "type", "label", ...}.

    Types: text | number | date | select | boolean.
    Optional keys: required (bool), placeholder, options (for select —
    same shape as create_options options), default.
    """
    title = _builder_text(title, "form widget title")
    fields = _builder_list(fields, "form widget")
    submit_label = _builder_text(submit_label, "form 'submit_label'")
    norm = []
    seen = set()
    for i, f in enumerate(fields):
        if not isinstance(f, dict):
            raise WidgetError(f"field {i} must be a dict")
        fid = _builder_text(f.get("id"), f"field {i} 'id'")
        ftype = _builder_text(f.get("type"), f"field {fid!r} 'type'")
        label = _builder_text(f.get("label"), f"field {fid!r} 'label'")
        if ftype not in FORM_FIELD_TYPES:
            raise WidgetError(
                f"field {fid!r}: unknown type {ftype!r} "
                f"(allowed: {', '.join(FORM_FIELD_TYPES)})")
        if fid in seen:
            raise WidgetError(f"duplicate field id {fid!r}")
        seen.add(fid)
        item: dict[str, Any] = {
            "id": fid, "type": ftype, "label": label,
            "required": _builder_bool(
                f.get("required", False), f"field {fid!r} 'required'"),
        }
        if f.get("placeholder") is not None:
            item["placeholder"] = _builder_text(
                f["placeholder"], f"field {fid!r} 'placeholder'",
                allow_empty=True)
        if f.get("default") is not None:
            item["default"] = f["default"]
        if ftype == "select":
            item["options"] = create_options(
                "select", f.get("options", []))["options"]
        norm.append(item)
    return {
        "version": PROTOCOL_VERSION,
        "type": "form",
        "title": title,
        "fields": norm,
        "submit_label": submit_label,
    }


def create_card(title: str, body: str,
                actions: list[dict] | None = None,
                image_url: str | None = None) -> dict:
    """An info card with optional action buttons and an image.

    Actions: [{"id", "label", "style"?}] where style is
    "primary" | "secondary" | "danger" (default "secondary").
    """
    title = _builder_text(title, "card widget title")
    body = _builder_text(body, "card widget body", allow_empty=True)
    if actions is not None and not isinstance(actions, (list, tuple)):
        raise WidgetError("card widget 'actions' must be a list")
    norm_actions = []
    seen = set()
    for i, a in enumerate(actions or []):
        if not isinstance(a, dict):
            raise WidgetError(f"action {i} must be a dict")
        aid = _builder_text(a.get("id"), f"action {i} 'id'")
        label = _builder_text(a.get("label"), f"action {aid!r} 'label'")
        if aid in seen:
            raise WidgetError(f"duplicate action id {aid!r}")
        seen.add(aid)
        style = _builder_text(a.get("style", "secondary"),
                              f"action {aid!r} 'style'")
        if style not in ("primary", "secondary", "danger"):
            raise WidgetError(f"action {aid!r}: unknown style {style!r}")
        norm_actions.append({"id": aid, "label": label, "style": style})
    payload: dict[str, Any] = {
        "version": PROTOCOL_VERSION,
        "type": "card",
        "title": title,
        "body": body,
    }
    if norm_actions:
        payload["actions"] = norm_actions
    if image_url is not None:
        payload["image_url"] = _builder_text(image_url, "card 'image_url'")
    return payload


def create_map(latitude: float, longitude: float, label: str = "",
               zoom: int = 14) -> dict:
    """A map pin. Clients render with their own map tiles."""
    if isinstance(latitude, bool) or isinstance(longitude, bool) \
            or not isinstance(latitude, (int, float)) \
            or not isinstance(longitude, (int, float)):
        raise WidgetError("map widget needs numeric latitude/longitude")
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        raise WidgetError("map widget needs numeric latitude/longitude")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise WidgetError("latitude must be -90..90, longitude -180..180")
    label = _builder_text(label, "map widget label", allow_empty=True)
    if isinstance(zoom, bool) or not isinstance(zoom, int):
        # int(14.9) silently truncated, int("14") guessed; validate_widget
        # only accepts a real integer zoom, so the builder does too.
        raise WidgetError("map widget zoom must be an integer")
    zoom = max(1, min(zoom, 20))
    return {
        "version": PROTOCOL_VERSION,
        "type": "map",
        "latitude": lat,
        "longitude": lon,
        "label": label,
        "zoom": zoom,
    }


# ---- validation --------------------------------------------------------------

def _require_text(payload: dict, key: str, wtype: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise WidgetError(
            f"widget type {wtype!r} needs a non-empty string {key!r}")
    return value


def _validate_option_list(options: Any, what: str) -> None:
    """The option-list invariant shared by options widgets and selects."""
    if not isinstance(options, list) or not options:
        raise WidgetError(f"{what} needs a non-empty 'options' list")
    seen = set()
    for i, opt in enumerate(options):
        if not isinstance(opt, dict):
            raise WidgetError(f"{what} option {i} must be a dict")
        oid, label = opt.get("id"), opt.get("label")
        if (not isinstance(oid, str) or not oid.strip()
                or not isinstance(label, str) or not label.strip()):
            raise WidgetError(
                f"{what} option {i} needs non-empty string 'id' and 'label'")
        if oid in seen:
            raise WidgetError(f"{what}: duplicate option id {oid!r}")
        seen.add(oid)
        if "description" in opt and not isinstance(opt["description"], str):
            raise WidgetError(f"{what} option {i}: 'description' must be a string")


def validate_widget(payload: Any) -> dict:
    """Validate a widget payload; return it unchanged or raise WidgetError.

    This enforces the same invariants the builders above enforce, because
    the ``render_widget`` tool receives raw JSON from the model — it never
    passes through a builder. Checking only version/type/key-presence let
    payloads no builder would produce (empty options, duplicate ids,
    unknown form field types, a map pin at latitude 999) reach channels
    and the dashboard, which render the payload as-is.
    """
    if not isinstance(payload, dict):
        raise WidgetError("widget payload must be a JSON object")
    version = payload.get("version")
    # bool is an int subclass: True == 1 must not pass as protocol v1.
    if type(version) is not int or version != PROTOCOL_VERSION:
        raise WidgetError(
            f"unsupported widget protocol version "
            f"{version!r} (this client speaks "
            f"{PROTOCOL_VERSION})")
    wtype = payload.get("type")
    if wtype not in WIDGET_TYPES:
        raise WidgetError(f"unknown widget type {wtype!r}")
    required = {
        "options": ("question", "options"),
        "form": ("title", "fields"),
        "card": ("title", "body"),
        "map": ("latitude", "longitude"),
    }[wtype]
    missing = [k for k in required if k not in payload]
    if missing:
        raise WidgetError(
            f"widget type {wtype!r} missing keys: {', '.join(missing)}")

    if wtype == "options":
        _require_text(payload, "question", wtype)
        _validate_option_list(payload["options"], "options widget")
        if "allow_multiple" in payload and not isinstance(
                payload["allow_multiple"], bool):
            raise WidgetError("'allow_multiple' must be a boolean")
        if "title" in payload:
            _require_text(payload, "title", wtype)
    elif wtype == "form":
        _require_text(payload, "title", wtype)
        fields = payload["fields"]
        if not isinstance(fields, list) or not fields:
            raise WidgetError("form widget needs a non-empty 'fields' list")
        seen = set()
        for i, f in enumerate(fields):
            if not isinstance(f, dict):
                raise WidgetError(f"field {i} must be a dict")
            fid, label = f.get("id"), f.get("label")
            if (not isinstance(fid, str) or not fid.strip()
                    or not isinstance(label, str) or not label.strip()):
                raise WidgetError(
                    f"field {i} needs non-empty string 'id' and 'label'")
            if f.get("type") not in FORM_FIELD_TYPES:
                raise WidgetError(
                    f"field {fid!r}: unknown type {f.get('type')!r} "
                    f"(allowed: {', '.join(FORM_FIELD_TYPES)})")
            if fid in seen:
                raise WidgetError(f"duplicate field id {fid!r}")
            seen.add(fid)
            if "required" in f and not isinstance(f["required"], bool):
                raise WidgetError(f"field {fid!r}: 'required' must be a boolean")
            if f["type"] == "select":
                _validate_option_list(f.get("options"), f"field {fid!r}")
        if "submit_label" in payload:
            _require_text(payload, "submit_label", wtype)
    elif wtype == "card":
        _require_text(payload, "title", wtype)
        if not isinstance(payload["body"], str):
            raise WidgetError("card widget needs a string 'body'")
        actions = payload.get("actions", [])
        if not isinstance(actions, list):
            raise WidgetError("card widget 'actions' must be a list")
        seen = set()
        for i, a in enumerate(actions):
            if not isinstance(a, dict):
                raise WidgetError(f"action {i} must be a dict")
            aid, label = a.get("id"), a.get("label")
            if (not isinstance(aid, str) or not aid.strip()
                    or not isinstance(label, str) or not label.strip()):
                raise WidgetError(
                    f"action {i} needs non-empty string 'id' and 'label'")
            if aid in seen:
                raise WidgetError(f"duplicate action id {aid!r}")
            seen.add(aid)
            if a.get("style", "secondary") not in (
                    "primary", "secondary", "danger"):
                raise WidgetError(
                    f"action {aid!r}: unknown style {a.get('style')!r}")
        if "image_url" in payload:
            _require_text(payload, "image_url", wtype)
    elif wtype == "map":
        for key, bound in (("latitude", 90), ("longitude", 180)):
            value = payload[key]
            if (isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or not -bound <= value <= bound):
                raise WidgetError(
                    f"map widget {key!r} must be a number in "
                    f"-{bound}..{bound}")
        if "label" in payload and not isinstance(payload["label"], str):
            raise WidgetError("map widget 'label' must be a string")
        if "zoom" in payload and (
                type(payload["zoom"]) is not int
                or not 1 <= payload["zoom"] <= 20):
            raise WidgetError("map widget 'zoom' must be an integer 1..20")
    return payload


# ---- agent tool ---------------------------------------------------------------

def widget_tools() -> list[Tool]:
    """The ``render_widget`` tool: validates and returns a widget payload.

    The return value is the widget JSON itself — channels and the dashboard
    detect it in tool results and render it natively. Low risk: it only
    formats data, it never acts.
    """

    def _render_widget(widget: dict) -> dict:
        try:
            payload = validate_widget(widget)
        except WidgetError as exc:
            return f"ERROR: {exc}"
        # Re-serialize through JSON to guarantee it is JSON-safe.
        return json.loads(json.dumps(payload))

    return [
        Tool(
            name="render_widget",
            description=(
                "Emit an interactive widget (option buttons, form, info "
                "card, or map) for the user. Build the payload with the "
                "widget helpers: type 'options' needs question+options, "
                "'form' needs title+fields, 'card' needs title+body, "
                "'map' needs latitude+longitude. The chat client renders it."
            ),
            json_schema={
                "type": "object",
                "properties": {
                    "widget": {
                        "type": "object",
                        "description": "widget JSON payload, protocol v1",
                    },
                },
                "required": ["widget"],
            },
            risk="low",
            func=_render_widget,
        ),
    ]


__all__ = ["create_options", "create_form", "create_card", "create_map",
           "validate_widget", "widget_tools", "WidgetError",
           "PROTOCOL_VERSION", "WIDGET_TYPES"]
