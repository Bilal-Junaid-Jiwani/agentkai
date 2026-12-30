"""Shared helpers for bundled skill tools.py modules."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _as_home(value: Any) -> Path | None:
    """A usable home path from a config/env value, or None.

    Only a non-blank string or a path-like counts. Anything else —
    a number/list from a hand-edited config, a whitespace-only
    string (which ``Path`` would happily turn into a relative
    directory literally named spaces) — is not a home, and the
    caller falls through to the next source instead of crashing
    or reading tokens from a nonsense directory.
    """
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if isinstance(value, str) and value.strip():
        return Path(value.strip()).expanduser()
    return None


def home_dir(config: dict | None) -> Path:
    """Agent home dir: ``config["home"]``, else $AGENTKAI_HOME, else ~/.agentkai.

    A malformed config (not a dict, or a ``home`` that is not a
    usable path) degrades to the env/default home rather than
    raising into every skill tool that asks where home is.
    """
    if isinstance(config, dict):
        home = _as_home(config.get("home"))
        if home is not None:
            return home
    override = _as_home(os.environ.get("AGENTKAI_HOME"))
    if override is not None:
        return override
    return Path("~/.agentkai").expanduser()


def get_token(config: dict | None, env_var: str,
              filename: str) -> str | None:
    """Read a bearer token: env var first, then ``~/<filename>``.

    The file may be ``{"access_token": "..."}`` or ``{"token": "..."}``.
    Returns None when nothing usable is found. Never logs the value.

    Only a real string is a token: a list/number/bool/dict value in
    the token file (a hand-edit gone wrong, a nested OAuth response
    saved whole) must not be ``str()``-ed into an invented key like
    ``"['sk-...']"`` or ``"True"`` and sent to the provider as a
    Bearer credential — the media/voice tools learned this in
    0.6.74, and every bundled skill goes through here. A token file
    that is not valid UTF-8/JSON likewise reads as "not configured"
    instead of crashing the tool.
    """
    raw = os.environ.get(env_var)
    if raw and raw.strip():
        return raw.strip()
    path = home_dir(config) / filename
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if isinstance(data, dict):
        for key in ("access_token", "token"):
            token = data.get(key)
            if isinstance(token, str) and token.strip():
                return token.strip()
    return None


def auth_error(skill: str, env_var: str, filename: str) -> str:
    """Honest 'not configured' message pointing at SKILL.md setup steps.

    Names the actual token-file path the skill will read. The old
    message rebuilt it as ``~/<home-dir-name>/<filename>``, which
    with a custom ``$AGENTKAI_HOME`` (say ``/srv/agent-home``) told
    the user to create ``~/agent-home/<filename>`` — a file no
    skill would ever look at, so following the instructions
    exactly still left the skill unconfigured.
    """
    return (
        f"ERROR: {skill} is not configured. Set the {env_var} environment "
        f"variable, or create {home_dir(None) / filename} containing "
        f'{{\n  "access_token": "<your-token>"\n}}. '
        f"See the skill's SKILL.md for how to obtain a token — "
        f"this skill does not work without one."
    )


def test_transport(config: dict | None) -> Any | None:
    """Test hook: ``config["transport"]`` is forwarded to HttpClient."""
    return config.get("transport") if isinstance(config, dict) else None
