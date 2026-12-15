"""Tests for widget builders, validation, and the render_widget tool."""
import json

import pytest

from agentkai.widgets import (WidgetError, create_card, create_form,
                              create_map, create_options, validate_widget,
                              widget_tools)


def test_options_builder_schema():
    w = create_options("Pick one", [
        {"id": "a", "label": "Alpha", "description": "first"},
        {"id": "b", "label": "Beta"},
    ])
    assert validate_widget(w) is w
    assert w["version"] == 1 and w["type"] == "options"
    assert w["options"][0] == {"id": "a", "label": "Alpha",
                               "description": "first"}
    assert w["allow_multiple"] is False
    json.dumps(w)  # JSON-safe


def test_options_rejects_bad_input():
    with pytest.raises(WidgetError):
        create_options("  ", [{"id": "a", "label": "A"}])
    with pytest.raises(WidgetError):
        create_options("q", [])
    with pytest.raises(WidgetError):
        create_options("q", [{"id": "a", "label": "A"},
                             {"id": "a", "label": "dup"}])
    with pytest.raises(WidgetError):
        create_options("q", [{"id": "a"}])  # no label


def test_form_builder_all_field_types():
    w = create_form("Book", [
        {"id": "name", "type": "text", "label": "Name", "required": True},
        {"id": "n", "type": "number", "label": "N", "default": 2},
        {"id": "d", "type": "date", "label": "Date"},
        {"id": "s", "type": "select", "label": "Slot",
         "options": [{"id": "am", "label": "AM"}]},
        {"id": "w", "type": "boolean", "label": "Window"},
    ], submit_label="Go")
    assert validate_widget(w) is w
    assert w["submit_label"] == "Go"
    assert w["fields"][3]["options"] == [{"id": "am", "label": "AM"}]
    with pytest.raises(WidgetError):
        create_form("t", [{"id": "x", "type": "color", "label": "X"}])


def test_card_and_map():
    w = create_card("Title", "Body here",
                    actions=[{"id": "ok", "label": "OK", "style": "primary"}],
                    image_url="https://example.com/i.png")
    assert validate_widget(w) is w
    assert w["actions"][0]["style"] == "primary"
    with pytest.raises(WidgetError):
        create_card("t", "b", actions=[{"id": "x", "label": "Y",
                                        "style": "neon"}])
    m = create_map(24.8607, 67.0011, label="Karachi", zoom=14)
    assert validate_widget(m) is m
    assert m["latitude"] == 24.8607
    with pytest.raises(WidgetError):
        create_map(999, 0)


def test_validate_rejects_unknown_version_and_type():
    with pytest.raises(WidgetError):
        validate_widget({"version": 99, "type": "options"})
    with pytest.raises(WidgetError):
        validate_widget({"version": 1, "type": "hologram"})
    with pytest.raises(WidgetError):
        validate_widget({"version": 1, "type": "card", "title": "t"})
    with pytest.raises(WidgetError):
        validate_widget("not a dict")


def test_validate_rejects_payloads_no_builder_would_produce():
    """render_widget gets raw model JSON, so validate must enforce the
    builders' invariants itself — presence of keys is not enough."""
    bad_payloads = [
        {"version": True, "type": "card", "title": "t", "body": "b"},
        {"version": 1, "type": "options", "question": "", "options": []},
        {"version": 1, "type": "options", "question": "q",
         "options": [{"id": "a", "label": "A"}, {"id": "a", "label": "B"}]},
        {"version": 1, "type": "options", "question": "q",
         "options": "notalist"},
        {"version": 1, "type": "options", "question": "q",
         "options": [{"id": "a"}]},
        {"version": 1, "type": "form", "title": "", "fields": []},
        {"version": 1, "type": "form", "title": "t",
         "fields": [{"id": "x", "type": "color", "label": "X"}]},
        {"version": 1, "type": "form", "title": "t",
         "fields": [{"id": "s", "type": "select", "label": "S"}]},
        {"version": 1, "type": "card", "title": "", "body": 123},
        {"version": 1, "type": "card", "title": "t", "body": "b",
         "actions": [{"id": "x", "label": "Y", "style": "neon"}]},
        {"version": 1, "type": "card", "title": "t", "body": "b",
         "actions": [{"id": "x", "label": "Y"}, {"id": "x", "label": "Z"}]},
        {"version": 1, "type": "map", "latitude": 999, "longitude": -999},
        {"version": 1, "type": "map", "latitude": "north", "longitude": None},
        {"version": 1, "type": "map", "latitude": float("nan"),
         "longitude": 0},
        {"version": 1, "type": "map", "latitude": 0, "longitude": 0,
         "zoom": 99},
    ]
    for payload in bad_payloads:
        with pytest.raises(WidgetError):
            validate_widget(payload)
    # Builder output still validates, unchanged.
    for payload in (
            create_options("q", [{"id": "a", "label": "A"}], title="T"),
            create_form("t", [{"id": "s", "type": "select", "label": "S",
                               "options": [{"id": "a", "label": "A"}]}]),
            create_card("t", "", actions=[{"id": "x", "label": "Y"}]),
            create_map(24.8607, 67.0011, label="Karachi", zoom=14)):
        assert validate_widget(payload) is payload
    # The tool surfaces the rejection instead of emitting the payload.
    tool = {t.name: t for t in widget_tools()}["render_widget"]
    out = tool.run(widget={"version": 1, "type": "map",
                           "latitude": 999, "longitude": 0})
    assert out.startswith("ERROR:")


def test_card_and_map_builder_edge_cases():
    with pytest.raises(WidgetError):
        create_card("t", "b", actions=[{"id": "x", "label": "Y"},
                                       {"id": "x", "label": "Z"}])
    for zoom in ("x", float("nan"), None, True):
        with pytest.raises(WidgetError):
            create_map(0, 0, zoom=zoom)
    with pytest.raises(WidgetError):
        create_map(True, 0)


def test_render_widget_tool():
    tools = {t.name: t for t in widget_tools()}
    tool = tools["render_widget"]
    assert tool.risk == "low"
    payload = create_options("Tea?", [{"id": "y", "label": "Yes"}])
    out = tool.run(widget=payload)
    assert out["type"] == "options" and out["question"] == "Tea?"
    bad = tool.run(widget={"version": 1, "type": "nope"})
    assert bad.startswith("ERROR:")
