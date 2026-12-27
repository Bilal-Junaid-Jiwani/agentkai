# Tools

Tools are what the agent can *do*. Every tool is a plain Python callable
described by a JSON Schema, so every model provider that supports function
calling (via LiteLLM) gets the same toolset. Tool calls are normalized
across providers — the tools never know which model is behind them.

## Built-in tools

| Tool | What it does | Risk |
|---|---|---|
| `exec` | Run a shell command (timeout, cwd-scoped, destructive-command blocklist) | high |
| `read_file` | Read a text file (offset/limit paging) | low |
| `write_file` | Write/append a file (overwrite or append) | medium |
| `list_dir` | List directory entries | low |
| `fetch_url` | GET a web page as text (size-capped) | medium |

Plus capability modules that add their own tools:

- **browser** — navigation, clicking, forms, screenshots, downloads ([browser.md](browser.md))
- **MCP** — any configured MCP server's tools, prefixed `mcp_<server>_<tool>`
- **skills** — each loaded skill contributes its tools ([skills.md](skills.md))
- **devices** — `device_notify`, SMS/contacts/calendar via the companion app ([devices.md](devices.md))
- **voice** — `transcribe_audio`, `speak_text` ([voice.md](voice.md))
- **media** — `generate_image`, `edit_image`, experimental `generate_video` ([media.md](media.md))
- **goals** — goal/tracked-item management for the agent ([goals.md](goals.md))
- **widgets** — `render_widget`: option buttons, forms, cards, map pins in chat

## Safety model

File and shell tools are **root-scoped**: paths are resolved (symlinks
included) and must stay inside the allowed roots — `..` escapes and symlink
tricks are rejected. `exec` additionally refuses obviously destructive
commands (`rm -rf /`, disk wipes, fork bombs) — including spelling
variants such as `/bin/rm -rf $HOME`, glob and brace spellings of
guarded paths (`/hom?`, `/{,}`), payloads nested in `sh -c '...'`,
`find / -delete`, downloads piped into a shell (`curl ... | sh`),
`chmod` permission nukes on `/` in numeric (`00777`, `4777`) or
symbolic (`a+rwx`) mode spellings, shell operators glued to a
command or path (`rm -rf /; ...`, `(rm -rf /)`, `echo hi;rm -rf /`),
nested-shell payloads spelled without a standalone `-c` word
(`sh -c'...'`, `sh -ec '...'`, `bash --norc -c '...'`), interpreter
one-liners whose quoted code hides the delete behind a pipe
(`pwsh -Command "Get-ChildItem | Remove-Item -Recurse ..."`),
a guarded
tree vanishing without `rm` (`rsync --delete` mirroring over it,
`mv` of it, `tar --remove-files`, `zip -m`), backtick
command substitution (`` `rm -rf /` ``), and a command substitution's
output used as a destructive command's operand
(``rm -rf `echo /home` ``, ``rm -rf "$(echo /home)"``), a dotfile
glob under a guarded dir (`rm -rf ~/.*`), mass-delete verbs over
a home glob (`shred -u ~/*`), a forced `git clean` naming
the home (`git clean -fdx ~`, `git -C ~ clean -fdx`), and a
here-string or heredoc feeding a shell or interpreter its
program (`bash <<< 'rm -rf /'`, `python3 <<< '...'`,
`python3 <<EOF ... EOF`).
This
is a blocklist, not a sandbox: it stops accidents and casual abuse, not a
determined attacker. The command runs with your shell's full permissions
(only its working directory is confined), so the **permission gate** —
which asks before `exec` runs — is the real protection. For untrusted
prompts or unattended use, run agentkai inside a container or VM.
`fetch_url` refuses non-HTTP(S) URLs, embedded credentials, and non-public
hosts, and re-validates every redirect hop. The browser's `browser_goto`
enforces the same non-public-host boundary at navigation time, and a
network-layer request gate re-enforces it on every subsequent request
Chromium makes (redirect hops, subresources, XHR/fetch, websockets).

## The permission gate

Every tool call passes through a risk-based gate with three decisions:

- **low risk** (reading files, listings) → allowed automatically
- **medium / high risk** → the gate **asks** you first
- anything you configure → allowed or denied by policy

In the terminal, "ask" means an interactive prompt. In the messaging
gateway, the owner gets an `APPROVE <id>` / `DENY <id>` message
([channels.md](channels.md)). Every decision is auditable.

Policy overrides live in code or config:

```python
PermissionGate(policy={
    "risk:high": "deny",      # non-interactive lockdown
    "tool:exec": "ask",       # always ask for shell, even if policy says allow
})
```

Tool-specific entries beat risk-level entries, which beat the built-in
defaults. The gate fails closed: an invalid policy entry (a typo'd
decision like `"Deny"`, a bare `"exec"` key, an unknown risk level) is
rejected with `ValueError` when the gate is constructed, and a gate
callable returning anything other than `"allow"`/`"ask"`/`"deny"` is
treated as a denial — a misconfigured lockdown can never silently
become no gate at all. Scheduled (unattended) jobs run with low/medium auto-allowed and
high **denied** — a cron job can never prompt you, and can never run a
high-risk tool. Pass `agentkai run -y` only when you consciously accept
auto-approval.

## MCP servers

AgentKai is an MCP **client** (no MCP server is bundled). Configure servers
in `~/.agentkai/mcp.json`:

```json
{
  "servers": {
    "my-db": {
      "transport": "stdio",
      "command": "python",
      "args": ["-m", "my_mcp_server"]
    }
  }
}
```

On startup the agent connects every configured server (stdio or SSE),
lists its tools, and exposes them as `mcp_<server>_<tool>`. A server that
fails to start is skipped with a warning — one bad server can't take down
the agent. Config is validated before anything spawns: `command` (a
program name or argv list) plus optional `args` form the stdio argv,
`env` must be an object of strings, `timeout` a positive number of
seconds, an SSE `url` must be http(s) without embedded credentials, and
`tools_allowlist` must be a list of exact tool names (a bare string is
refused, never substring-matched). A server that returns a malformed
`tools/list` or `tools/call` payload is skipped the same way.

## Subagents

A parent agent can delegate to child agents that run in background
threads, each with its own run log and a *scoped* tool subset:
read-only (low-risk) tools by default, or exactly the tools named
explicitly — a child can never do more than its parent allowed, and
the permission gate is inherited, never widened. The parent gets
four tools: `spawn_subagent` (task, optional comma-separated tool
names, optional model), `subagent_status`, `subagent_result`
(wait, then final text) and `cancel_subagent`.

Arguments are validated before anything spawns: the task and model
must be non-empty strings, the tool subset must be a list of exact
tool names (a bare string is refused, never read character by
character), timeouts must be real numbers, and an unknown child id
or tool name returns a clean `ERROR: ...` instead of crashing.

## Writing your own tool

```python
from agentkai.tools import Tool

def reverse(text: str) -> str:
    return text[::-1]

tool = Tool(
    name="reverse",
    description="Reverse a string.",
    json_schema={"type": "object",
                 "properties": {"text": {"type": "string"}},
                 "required": ["text"]},
    risk="low",
    func=reverse,
)
```

Register it on a `Registry` and hand the registry to the `Agent`. For
reusable, documented, installable capabilities, package it as a
[skill](skills.md) instead.
