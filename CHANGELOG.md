# Changelog

All notable changes to agentkai are documented here. Versioning follows
[SemVer](https://semver.org/): MINOR for features, PATCH for fixes.

## [0.6.82] - 2027-01-02

### Fixed
- **Widget builders invented values from malformed input and emitted
  payloads `validate_widget` itself rejects.** Validation was hardened
  in 0.6.62, but the builders trusted their arguments (all verified
  before the fix): a list option id was `str()`-ed into `"['x']"`, a
  numeric label into `"123"`, `allow_multiple="false"` and a form
  field's `required="false"` both inverted to `True` via `bool()`, a
  non-string question/title crashed with raw `AttributeError`,
  `create_card` happily emitted a non-string `body`/`image_url`, and
  `create_map` silently truncated `zoom=14.9` to 14 and accepted
  string coordinates validation refuses. Builders now raise
  `WidgetError` for non-string text/ids/labels, non-boolean
  `allow_multiple`/`required`, non-list options/fields/actions, and
  non-integer zoom / non-numeric coordinates — so builder output
  always passes `validate_widget`. Pinned by
  `test_builders_reject_malformed_input_instead_of_inventing_it` in
  `tests/test_widgets.py`; `docs/channels.md` now states the rule.

## [0.6.81] - 2027-01-01

### Fixed
- **One corrupt scheduler job aborted the due sweep for every job.**
  A stored row with an unparseable schedule, `@at:` value,
  `last_run` or `created_ts` (hand-edited store, or a database
  written before add-time validation) raised straight out of
  `due_jobs`/`run_due`, so no job ran at all; a naive stored
  timestamp crashed the aware/naive comparison the same way (all
  verified before the fix). A corrupt job is now simply not due and
  the healthy jobs still fire; naive timestamps read as local time.
  `Scheduler.add` also rejects malformed fields cleanly instead of
  leaking raw errors or storing poison: a non-string
  prompt/command/model alias (`AttributeError` before), a
  non-boolean `enabled` (raw `int()` error), and an unparseable
  `last_run`/`created_ts`; a blank model alias normalizes to
  `claude`. `job_runs` validates its limit too — SQLite treated
  `LIMIT -1` as "no limit" and a string limit leaked a raw sqlite
  error. Pinned by `test_corrupt_stored_job_does_not_block_due_sweep`
  and `test_add_rejects_malformed_job_fields` in
  `tests/test_scheduler.py`; `docs/scheduler.md` now states the rule.

## [0.6.80] - 2026-12-31

### Fixed
- **`browser_read` ignored `max_chars` above 4,000, and malformed
  limits leaked raw `int()` errors.** The tool truncated the
  snapshot's text to the requested limit, but `snapshot()` had
  already truncated that text to 4,000 chars — so asking for
  `max_chars=20000` on a long page silently returned 4,000 chars
  with `text_truncated: true`, and there was no way to read past
  the cap even though `BrowserSession.read()` supports 50,000
  (verified before the fix). The limit now reaches the snapshot
  itself (`snapshot(max_chars=...)`, clamped 256–50,000), so the
  full requested text comes back. A malformed limit (`"abc"`,
  `None`, a list, NaN/infinity) is a clean `BrowserError` instead
  of a raw `ValueError`/`TypeError`/`OverflowError`, and `True` no
  longer silently means 256 chars; numeric strings from weak
  providers still work. Pinned by
  `test_browser_read_max_chars_actually_reaches_the_page` in
  `tests/test_browser.py`; `docs/browser.md` now states the limit.

## [0.6.79] - 2026-12-30

### Fixed
- **Bundled skills invented API keys from malformed token files,
  crashed on non-UTF-8 ones, and pointed at the wrong token path
  under a custom home.** Every token-backed bundled skill (GitHub,
  Gmail, Calendar, Spotify, Payments) reads its credential through
  `skills_bundle/_common.py`, which trusted the `*_token.json`
  shape blindly (all verified before the fix): a list/int/bool/dict
  `access_token` was `str()`-ed into a bogus key (`"['sk-...']"`,
  `"123456"`, `"True"`) and sent to the provider as the Bearer
  credential — the exact bug 0.6.74 fixed for media/voice, missed
  here; a token file that was not valid UTF-8 raised
  `UnicodeDecodeError` out of every skill tool instead of reading
  as "not configured"; a non-dict config or a numeric/list/
  whitespace-only `home` crashed or resolved to a nonsense
  directory; and the not-configured error rebuilt the token path
  as `~/<home-dir-name>/<file>`, so with `$AGENTKAI_HOME=/srv/agent-home`
  it told the user to create `~/agent-home/github_token.json`, a
  file no skill would ever read. Only a real string token counts
  now (a malformed `access_token` no longer shadows a usable
  `token`), unreadable/malformed token files degrade to the honest
  not-configured error, malformed home config falls through to
  `$AGENTKAI_HOME`/the default home, and the error names the exact
  path the skill reads. Pinned by
  `test_malformed_token_file_never_invents_a_key`,
  `test_malformed_home_config_degrades_instead_of_crashing` and
  `test_auth_error_names_the_token_path_actually_read` in
  `tests/test_skills.py`; `docs/skills.md` now states the rule.

## [0.6.78] - 2026-12-29

### Fixed
- **`agentkai doctor` created the memory tree it was checking, then
  reported it healthy.** Doctor is documented read-only, but the
  memory check instantiated `Memory`, whose constructor `mkdir`s its
  root — so on a machine that had never run the agent, doctor created
  `~/.agentkai/memory` and reported `[OK] memory: 0 markdown files`
  for the tree it had just made, directly under a home check saying
  the home did not exist yet (verified before the fix); a plain file
  where the tree belongs surfaced as a raw `FileExistsError`. The
  check now inspects the tree without constructing the store: a
  missing tree is a first-run `[WARN]` like the config/scheduler
  checks, a non-directory is a readable `[FAIL]`, and doctor writes
  nothing. An explicit empty/non-path `run_checks(home=...)` also no
  longer falls through to checking the real agent home. Pinned by
  `test_doctor_is_read_only_on_first_run_home` in
  `tests/test_doctor.py`; `docs/troubleshooting.md` now states the
  read-only guarantee.

## [0.6.77] - 2026-12-28

### Fixed
- **Two dashboard paths still left a chat run "running" forever with
  its event stream pinging (issue #1, remaining paths).** The agent
  raise, config-load and cancellation paths already emitted
  `run_finished`, but model resolution ran *before* the try block —
  an empty/non-string model alias raised `ValueError` out of
  `_run_agent` before `run_started` — and the result projection ran
  *after* it, so a malformed result (`events_path`/`text` is `None`
  from a broken factory or provider) raised `AttributeError` with
  the run still marked running (both verified before the fix).
  Resolution and projection now live inside the same try, so every
  path out of `_run_agent` emits exactly one `run_finished`
  (`done`/`error`/`cancelled`) and the SSE stream always closes.
  Pinned by `test_every_run_path_emits_run_finished` in
  `tests/test_dashboard.py`; `docs/dashboard.md` now states the
  guarantee.

## [0.6.76] - 2026-12-27

### Fixed
- **A string tool subset scoped a subagent to single-letter tools,
  and malformed subagent arguments crashed or leaked raw errors.**
  `scoped_registry(registry, "ex")` iterated the string and granted
  the child tools named `e` and `x` (verified before the fix) — a
  bare string subset now raises `TypeError` instead of being read
  character by character, and non-string subset entries are refused
  the same way. `spawn(task=123)` raised a raw `AttributeError`
  (task/model/system-prompt types are now validated up front), an
  unhashable `child_id` (list/dict from a malformed tool call)
  crashed the status/result/cancel tools with `TypeError` instead
  of reading as unknown, and `wait` timeouts accepted bools,
  strings and negatives that crashed or silently meant something
  else. The four subagent tools now return clean `ERROR: ...`
  strings for malformed task/tools/model/timeout arguments and for
  unknown tool names, and spawn nothing. Pinned by
  `test_malformed_subagent_args_never_scope_or_crash` in
  `tests/test_subagents.py`; `docs/tools.md` now documents the
  subagent tools and the validation rule.

## [0.6.75] - 2026-12-26

### Fixed
- **A malformed goal/tracked-item argument silently acted on goal
  #1, crashed with a raw error, or was stored as `"123"`.** SQLite
  compares `True`, `1.0` and `"1"` equal to row id 1, and the goals
  store trusted argument types blindly (all verified before the
  fix): `goals_close(goal_id=True)` completed the first goal,
  `track_close(True)` closed the first tracked item,
  `parent_id=True`/`"1"` parented a subgoal onto goal #1, and
  activity/breaks landed on goal #1 the same way; a non-string
  title/text raised raw `AttributeError`, a list
  description/evidence raised sqlite's `ProgrammingError`, and an
  int description/evidence was silently stored as `"123"`;
  `GoalStore(db_path="")` fell through to the default
  `~/.agentkai` database instead of the path asked for; and a
  hand-edited parent cycle in the DB recursed until
  `RecursionError` on every list/briefing. Ids must now be real
  integers and text fields real strings, validated at the store
  layer every caller goes through (the agent tools return clean
  `ERROR: ...`, with `parent_id=0` still meaning top-level), an
  empty/non-path `db_path` is refused, and subgoal expansion stops
  at a repeated id. Pinned by
  `test_malformed_goal_args_never_act_on_goal_one` and
  `test_parent_cycle_in_db_does_not_recurse_forever` in
  `tests/test_goals.py`; `docs/goals.md` now states the rule.

## [0.6.74] - 2026-12-25

### Fixed
- **A sloppy media/voice config invented an API key, crashed the
  tools, or reported a 0-byte image as success — and voice ignored
  `$AGENTKAI_HOME`.** Media and voice trusted the
  `openai_token.json` shape blindly (all verified before the fix):
  a list/int `access_token` was `str()`-ed into a bogus key
  (`"['sk-...']"`, `"123456"`) and sent to the provider; voice
  always read `~/.agentkai/openai_token.json`, so with a custom
  `$AGENTKAI_HOME` it found no key (or another home's) while media
  found the right one; `media: "openai"`, a numeric
  `image_provider`/`video_provider`/`sd_base_url`, or a list config
  raised raw `AttributeError`; a credential-bearing or `ftp://` SD
  base URL was accepted as the prompt's destination; invalid
  base64 from OpenAI raised raw `binascii.Error`, while SD's
  `"!!!"` payload leniently decoded to zero bytes and was reported
  as a successful 0-byte image; a non-JSON provider response
  escaped as a decode error; and non-string prompt/size/home (or a
  `5.9`/`true` video duration) crashed tools whose contract is
  error strings. Config and provider payloads are now validated at
  the layer every caller goes through: only a string token is a
  key, voice honors `$AGENTKAI_HOME` like media, provider names must
  be strings (never silently auto-selecting a paid provider), the
  SD base URL must be http(s) with no embedded
  credentials/query/fragment, provider responses must be JSON
  objects carrying valid non-empty base64, and malformed tool
  arguments return `ERROR: ...`. Also fixed the MCP `clientInfo`
  version, stale at `0.3.0`. Pinned by
  `test_malformed_media_config_and_payloads_never_crash_or_fake` in
  `tests/test_media.py` and
  `test_openai_key_honors_agentkai_home_and_string_tokens` in
  `tests/test_voice.py`; `docs/media.md` and `docs/voice.md` now
  state the validation rule.

## [0.6.73] - 2026-12-25

### Fixed
- **Dashboard logo renders as the yeti mark.** Sidebar CSS still cropped
  the logo into an orange-ringed circle (old mascot framing); now the
  square geometric yeti mark shows as-is, matching favicon/website/README.
- README dashboard screenshots pointed at deleted `.png` files (404);
  now point at the shipped `.webp` screenshots, regenerated with the
  current dashboard UI and logo. Site root `favicon.svg`/`logo.svg`
  copies added so every referenced path resolves.

## [0.6.72] - 2026-12-25

### Changed
- **One consistent logo everywhere.** The favicon (a green "a") and the
  yeti mascot logo were different marks; the dashboard, website, docs,
  README, and social preview now all use the same geometric yeti mark
  (`assets/agentkai-logo.svg`, eyes blink). Website/docs screenshots
  regenerated and converted to WebP; stale version notes updated.

## [0.6.71] - 2026-12-24

### Fixed
- **A sloppy `channels.yaml` granted strangers by substring, locked
  the owner out, or crashed the gateway — and one malformed chat
  payload poisoned its whole poll batch.** The gateway trusted the
  YAML shape blindly (all verified before the fix): `allowlist:
  "123456"` was membership-tested as a string, so peers `"123"` and
  even `"2"` were allowed to talk to the agent; unquoted numeric ids
  (`allowlist: [123456]`, `owner_peer: 123456`) never matched the
  string peer id channels report, locking the owner out of their own
  bot; a top-level list/string, `channels:` as a list, a channel as a
  bare string, or unparseable YAML raised raw
  `AttributeError`/parser errors at startup; `identity_links: {me:
  "telegram:123456"}` iterated the string and linked the single
  letters `t`, `e`, `l`, ... as sender keys; `approval_timeout: soon`
  crashed `Gateway`, a negative timeout denied every approval
  instantly, and `inf` hung an approval forever; and `enabled:
  "false"` (quoted) is truthy in Python, switching a channel on.
  Alongside, one malformed Telegram update (non-dict entry, string
  `update_id`, message/chat/from as strings, numeric text, non-numeric
  date) or WhatsApp sidecar event (non-dict entry, string `ts`) raised
  before the poll offset/watermark advanced, so the same batch crashed
  every poll and no later message ever arrived. Config is now
  validated at the layer every caller goes through
  (`normalize_config`, used by the file loader, `Gateway`, and the
  channel builder): allowlists are exact peer ids (a bare string/int
  is one peer), numeric ids match their string form, only a real
  `true` enables a channel, identity links are whole sender keys,
  timeouts must be positive and finite, malformed files degrade to
  the deny-all defaults, and malformed inbound payloads are skipped
  or degraded instead of poisoning the batch. Pinned by
  `test_malformed_channels_yaml_degrades_to_deny_all` and
  `test_malformed_channel_payloads_do_not_poison_the_batch` in
  `tests/test_channels.py`; `docs/channels.md` and the channels README
  now state the validation rule.

## [0.6.70] - 2026-12-23

### Fixed
- **A sloppy `config.yaml` crashed the agent, and a string fallback
  chain retried single-letter "models".** `ProviderConfig.load`
  trusted the YAML shape blindly (all verified before the fix): a
  top-level list, `providers:` as a list, `ollama:` as a bare URL
  string, or `models:` as a scalar raised raw
  `AttributeError`/`TypeError` out of `load()`; a numeric `api_key`
  or Ollama `base_url` (unquoted YAML) crashed later in `apply()`
  when exported into the environment; `aliases:` as a string or
  `fallbacks:` as a list crashed `resolve_model`/`resolve_fallbacks`
  downstream; a numeric alias target resolved to the integer `123`
  as the "model"; a `WorkHorse:` custom alias was unreachable
  because lookup lowercases but storage didn't; and
  `fallbacks: {claude: gemini}` iterated the string, so the fallback
  chain was the models `g`, `e`, `m`, `i`, `n`, `i`. Config is now
  validated at the layer every caller goes through: malformed
  sections degrade to defaults instead of crashing, keys and the
  Ollama base URL must be usable strings (http(s), no embedded
  credentials/query/fragment), alias names are stored
  stripped/lowercased, a string fallback means a one-model chain,
  and the primary model plus duplicates are dropped from fallback
  chains so a failed model is never retried as its own fallback.
  Pinned by `test_malformed_config_yaml_degrades_to_defaults` and
  `test_config_alias_case_and_string_fallback_chain` in
  `tests/test_core.py`; `docs/models.md` now states the validation
  rule.

## [0.6.69] - 2026-12-22

### Fixed
- **The documented MCP config form dropped its args, a string
  allowlist granted unlisted tools, and one bad server could take
  down the agent.** `docs/tools.md` shows
  `{"command": "python", "args": ["-m", "my_mcp_server"]}`, but
  `_build_transport` never read `args`, so the server launched as a
  bare `python` and the handshake timed out. Alongside (all verified
  before the fix): `tools_allowlist: "read"` matched tool names by
  substring, so it also granted a tool named `ead`; a malformed
  `tools/list` / `tools/call` payload (a list instead of an object, a
  string `content`, a numeric tool name) crashed with raw
  `AttributeError` or silently returned empty text; a sloppy
  `"isError": "false"` marked a successful call as failed; and a
  single bad entry in `mcp.json` — a non-numeric or negative
  `timeout`, `env` as a list, `command` as a dict or list of ints, an
  SSE `url` that was not http(s) — raised raw
  `ValueError`/`TypeError`/`AttributeError` out of
  `connect_configured`, contradicting its "one bad server can't take
  down the agent" contract (a failed handshake also leaked the
  spawned process). Config and server payloads are now validated at
  the layer every caller goes through: `command` + `args` form the
  argv, the allowlist must be a list of exact tool names, timeouts
  must be positive finite numbers, SSE URLs must be http(s) without
  embedded credentials, malformed payloads raise `MCPError` (so that
  one server is skipped with a warning), only a real JSON `true`
  `isError` fails a call, and a failed connect closes its transport.
  Pinned by `test_documented_command_plus_args_form_reaches_argv`,
  `test_allowlist_is_exact_never_substring`,
  `test_malformed_server_payloads_raise_mcperror_not_attributeerror`,
  `test_iserror_string_false_does_not_fail_a_good_call`,
  `test_rpc_error_and_missing_result_are_mcperror`,
  `test_one_bad_configured_server_is_skipped_not_fatal`, and
  `test_client_rejects_unusable_timeout` in `tests/test_mcp.py`;
  `docs/tools.md` now states the validation rule.

## [0.6.68] - 2026-12-21

### Fixed
- **Device pairing trusted the app-supplied claim payload blindly.**
  `claim_pairing` stored whatever JSON it was handed (all verified
  before the fix): an `http://` `api_base` that would then receive
  the pairing bearer token in clear text on every SMS/contacts/
  calendar call, a base with a query/fragment/embedded credentials
  that corrupts every path joined onto it, a capabilities map like
  `{"contacts": "false"}` whose truthy string *granted* the
  capability, a capabilities list that silently dropped every claimed
  capability, blank device names, and wrong-typed fields that crashed
  with raw sqlite/attribute errors instead of `DeviceError`. The
  store now validates the payload before anything is stored (a
  rejected payload does not burn the single-use code; a null optional
  field means "absent"): `api_base` must be an `https://` URL with no
  embedded credentials, query, or fragment, capabilities must be a
  `{name: true/false}` object, and labels must be non-blank strings
  (stored stripped). Rows stored before this validation are covered
  too — a legacy `http://` base never receives the token and a
  legacy `"false"` capability no longer grants access. Alongside:
  the contacts search query is URL-encoded (a query containing `&`
  or `#` used to inject extra parameters / a fragment into the app
  call), `verify_token` fails closed on non-string input instead of
  crashing, blank notification title/body is refused, and a pairing
  code collision redraws instead of raising `IntegrityError`.
  Pinned by `test_claim_rejects_unusable_device_info`,
  `test_legacy_unsafe_rows_never_get_the_token`,
  `test_contacts_query_is_url_encoded`, and
  `test_device_input_validation_edges` in `tests/test_devices.py`;
  `docs/devices.md` now states the validation rule.

## [0.6.67] - 2026-12-20

### Fixed
- **The documented one-shot command failed, and the job store
  accepted jobs that could never run as labeled.**
  `agentkai scheduler add remind-call --at 2026-10-01T09:00
  --prompt ...` — the exact form in `docs/scheduler.md` — died with
  "Missing option '--schedule'" because `--schedule` was a required
  option even when `--at` replaced it. `--schedule` is now optional
  (exactly one of `--schedule` / `--at` is required, both together
  is a usage error). Alongside, `Scheduler.add` — the layer every
  caller goes through — only validated the schedule, so direct use
  could store a blank-named job, an unknown job type (a typo'd
  `"heartbeet"` ran an empty prompt instead of the checklist), a
  cron/at job with no prompt or command at all, or an `"at"` job on
  a cron schedule that would recur forever instead of running once
  (all verified before the fix; the CLI and dashboard already
  rejected most of these). The store now refuses those with
  `ValueError`, stores names stripped, and labels an `@at:` schedule
  added with the default cron type as the one-shot `at` it already
  was. Pinned by `test_add_rejects_jobs_that_cannot_run_as_labeled`
  and `test_cli_scheduler_add_at_without_schedule` in
  `tests/test_scheduler.py`; `docs/scheduler.md` now states the
  validation rule.

## [0.6.66] - 2026-12-19

### Fixed
- **A run id could escape the runs root.** `EventLog`, `replay` and
  `summarize` joined the raw `run_id` onto `~/.agentkai/runs/`
  unchecked, so `EventLog(run_id="../outside")` — or an absolute
  path — created and appended an `events.jsonl` outside the runs
  tree, `agentkai runs show ../../elsewhere` read one back, and a
  symlinked run dir (or symlinked `events.jsonl`) planted inside
  the root was listed by `runs list` and followed out (all
  verified before the fix). A run id must now be a single plain
  directory name resolving to exactly `<runs root>/<run_id>`,
  refused with `ValueError` otherwise (`runs show` reports it as
  "no run", not a traceback); plain ids — the generated hex ids
  and the gateway's `gateway-<session>` ids — still write, replay,
  summarize and list exactly as before. Pinned by
  `test_run_id_cannot_escape_the_runs_root` in
  `tests/test_core.py`; `docs/troubleshooting.md` now states the
  confinement rule.

## [0.6.65] - 2026-12-18

### Fixed
- **`skills remove` could delete a directory outside the skills
  dir.** Install validated its skill name, but `remove_skill` joined
  the raw argument onto `~/.agentkai/skills/` unchecked, so
  `agentkai skills remove ../../docs` — or an absolute path, or `""`
  / `"."` for the skills dir itself, or `".."` for the whole
  agentkai home — handed an arbitrary directory to `shutil.rmtree`
  (verified before the fix). The name must now be a single plain
  directory name and the resolved target a direct child of the
  resolved skills dir, refused with `SkillError` otherwise; plain
  names (including hand-placed ones install would not create) still
  remove exactly that skill, and bundled skills stay unremovable.
  Alongside, a symlinked skill entry no longer dies with rmtree's
  bare `OSError` (which the CLI does not catch): removing it unlinks
  only the entry and never touches the link target, a broken link is
  removable too, and a forced reinstall over a symlinked skill no
  longer crashes cleaning up its moved-aside backup (or misses a
  broken link at the destination and dies with `FileExistsError`).
  Pinned by `test_remove_skill_cannot_escape_user_skills_dir`,
  `test_remove_symlinked_skill_unlinks_only_the_entry`, and
  `test_force_install_over_symlinked_skill` in `tests/test_skills.py`;
  `docs/skills.md` now states the confinement rule.

## [0.6.64] - 2026-12-17

### Fixed
- **The memory store could escape its own root.** The dashboard
  rejected `..` in its `/api/memory/{name}` segment, but the store
  itself — the layer every caller goes through — joined names onto
  the root unchecked, so `read` / `write` / `append` / `replace` with
  `"../outside.md"` (or an absolute path, or a symlink planted inside
  the root) were arbitrary file access outside the memory tree, a
  crafted `people/INDEX.md` entry made `person()` / `add_person()`
  read and return an outside file, and `search` happily indexed a
  symlinked `.md` pointing out of the tree (all verified before the
  fix). Every path is now fully resolved (collapsing `..` and
  symlinks) and refused with the new `MemoryError` when it would
  land outside the root — the same confinement the media tools
  already apply — and the dashboard answers 400 (not a 500, never
  the outside content) for a symlinked name that passes its segment
  check. Legitimate nested paths still work and create their parent
  directories. Alongside: a person/group page deleted by hand is
  recreated as a stub instead of raising `FileNotFoundError` on
  lookup (or returning a nonexistent path on add) forever, and
  `search(limit=...)` must be a positive integer — `hits[:-1]`
  silently dropped the last hit instead of meaning "no limit".
  Pinned by `test_memory_paths_cannot_escape_the_root`,
  `test_crafted_index_entry_cannot_escape_the_root`,
  `test_deleted_person_page_is_recreated`, and
  `test_search_limit_must_be_positive` in `tests/test_memory.py`,
  plus `test_memory_symlink_escape_is_400_not_500` in
  `tests/test_dashboard.py`; `docs/memory.md` now states the
  confinement rule.

## [0.6.63] - 2026-12-16

### Fixed
- **Closed goals and tracked items did not stay closed.** The goals
  store enforced its invariants only on creation, so the lifecycle
  paths could silently undo a recorded outcome (all verified before
  the fix): closing an already-completed goal as `abandoned` flipped
  its status; starting a break on a completed goal flipped it to
  `paused`; closing a goal while a break was open left the break
  open, so a later `end_break` resurrected it to `active`; a second
  `track_close` overwrote the recorded evidence (a retry with no
  evidence erased it); and `update_goal(title="   ")` stored a blank
  title that `create_goal` would have rejected. Terminal goals now
  reject a second close and a break, closing ends any open break in
  the same transaction, `end_break` only resumes a `paused` goal (so
  pre-fix databases with an open break on a closed goal are not
  resurrected either), duplicate tracked-item closes raise
  `GoalError` preserving the evidence, and `update_goal` strips and
  validates the title like `create_goal`. Explicitly reopening via
  `update_goal(status="active")` remains the one deliberate way back.
  Alongside, `recent_activity(limit=-1)` no longer returns the whole
  history — SQLite treats `LIMIT -1` as unlimited — non-positive
  limits raise `GoalError`. Pinned by
  `test_terminal_goals_and_items_stay_closed` in `tests/test_goals.py`;
  `docs/goals.md` now states the terminal-state rule.

## [0.6.62] - 2026-12-15

### Fixed
- **`validate_widget` accepted payloads no widget builder would
  produce, and the `render_widget` tool emitted them as-is.** The tool
  receives raw JSON from the model — it never passes through
  `create_options` / `create_form` / `create_card` / `create_map` — but
  validation only checked the protocol version, the type, and that the
  required keys were present. An options widget with an empty question
  and no options (or duplicate option ids, or `options` as a string), a
  form with an unknown field type or a select with no options, a card
  with a numeric body or a `neon` action style, and a map pin at
  latitude 999 (or `"north"`) all validated and were handed to channels
  and the dashboard to render (verified before the fix).
  `validate_widget` now enforces the same invariants as the builders —
  non-empty text fields, non-empty option/field lists with unique ids,
  known field types and action styles, finite in-range coordinates,
  zoom 1..20, and an exact integer protocol version (`True` no longer
  passes as v1) — while still returning valid payloads unchanged, so
  builder output is unaffected. Two builder edges are fixed alongside:
  `create_card` now rejects duplicate action ids (options and form
  fields already did), and `create_map` raises `WidgetError` — not a
  bare `ValueError`/`TypeError` — for a non-integer zoom, and rejects
  boolean coordinates. Pinned by
  `test_validate_rejects_payloads_no_builder_would_produce` and
  `test_card_and_map_builder_edge_cases` in `tests/test_widgets.py`.

## [0.6.61] - 2026-12-14

### Fixed
- **The exec blocklist let a destructive program through when it
  arrived as an interpreter heredoc.** `python3 <<EOF ... EOF`
  runs the body exactly like `python3 -c '...'`, but the body
  lines were only ever priced as shell words, so a body such as
  `import shutil; shutil.rmtree("/home")` passed `_is_dangerous`
  entirely (verified before the fix, pure-function verdict checks
  only — no payload was ever executed). The same hole held for
  the `node` / `ruby` / `perl` / `php` / `lua` twins, quoted
  (`<<'PY'`) and tab-stripping (`<<-EOF`) delimiters, glued
  (`python3<<EOF`) and `0<<EOF` spellings, and wrapper-prefixed
  forms (`sudo python3 <<EOF`, `timeout 5 python3 <<EOF`).
  Each heredoc body is now priced with the same scan its
  here-string twin gets — the executor classification is shared
  (`_stdin_program_reason`) — and several heredocs on one line
  consume their bodies in order. Precision is preserved: a
  benign body (`python3 <<EOF` printing a greeting), one that is
  merely data (a filter's stdin, `cat <<EOF`; a script file's
  stdin, `python3 script.py <<EOF`), and a non-stdin fd
  (`python3 2<<EOF`) all stay allowed. Pinned by a new
  `test_blocklist_heredoc_feeding_a_program` test in
  `tests/test_tools.py`; `docs/tools.md` now lists the covered
  spelling. Known limitations, unchanged: a process-substitution
  program feed (`source <(echo '...')`) and a here-string payload
  produced by a command substitution whose output the scan cannot
  see (`bash <<< "$(cat script.sh)"`) are still missed — they
  need their own fixes.

## [0.6.60] - 2026-12-13

### Fixed
- **The permission gate failed open on an unrecognized decision.**
  `Tool.run(_gate=...)` only stopped for exactly `"deny"` or
  `"ask"` — every other gate return value fell through and executed
  the tool, so a typo'd lockdown policy (`{"tool:exec": "Deny"}` or
  `"denyy"`, via `PermissionGate.as_gate_fn()`) or a custom gate
  returning `None`/`True`/`"blocked"` silently ran the very tool it
  was meant to block (verified before the fix). A policy with a bare
  `"exec"` key or an unknown `"risk:extreme"` level was likewise
  silently ignored, and `PermissionGate.check()` could hand back a
  decision outside its documented `"allow"`/`"deny"` contract. The
  gate now fails closed end to end: `Tool.run` runs the tool only on
  an explicit `"allow"` and raises `PermissionDenied` for any
  unrecognized decision; `PermissionGate` validates its policy at
  construction (keys `tool:<name>` / `risk:low|medium|high`, values
  `allow`/`ask`/`deny`) and raises `ValueError` naming every bad
  entry, so a misconfiguration fails loudly at startup instead of
  becoming no gate at all; and `check()` denies if the policy was
  mutated into an unrecognized decision after construction. The
  documented decisions keep their exact behavior. Pinned by
  `test_gate_fails_closed_on_unrecognized_decision`,
  `test_gate_rejects_invalid_policy_at_construction`, and
  `test_gate_check_fails_closed_if_policy_mutated` in
  `tests/test_core.py`; `docs/tools.md` now states the fail-closed
  contract.

## [0.6.59] - 2026-12-12

### Fixed
- **The exec blocklist let a destructive program through when it
  arrived as a here-string.** `bash <<< 'rm -rf /'` runs the
  quoted word exactly like `bash -c 'rm -rf /'`, but the payload
  arrived as one quoted token no verb check ever priced, so it
  passed `_is_dangerous` entirely (verified before the fix,
  pure-function verdict checks only — no payload was ever
  executed). The same hole held for every shell spelling (`sh` /
  `zsh` / `bash -s`, glued `bash<<<'...'` and `bash <<<"..."`,
  `0<<<`, wrapper-prefixed `sudo bash <<< '...'` /
  `timeout 5 bash <<< '...'`), for `source /dev/stdin <<<
  '...'`, and for the covered interpreters reading their program
  from stdin (`python3 <<< 'import shutil;
  shutil.rmtree("/home")'`, and the `node` / `ruby` / `perl` /
  `php` / `lua` / `pwsh` twins, including `pwsh -Command -`).
  The payload is now priced with the same scan its `-c` / `-e`
  twin gets. Precision is preserved: a benign here-string
  (`bash <<< 'echo hi'`, `bash <<< 'rm -rf build/'`), one that
  is merely data (a filter's stdin, `cat <<< 'rm -rf /'`; a
  script file's stdin, `bash script.sh <<< '...'`; an
  interpreter script's stdin, `python3 script.py <<< '...'`), a
  non-stdin fd (`bash 2<<< '...'`), and a same-command assignment
  resolved before the check (`x='echo hi'; bash <<< "$x"`) all
  stay allowed, while a bare unresolved variable payload
  (`bash <<< "$cmd"`) is refused fail-closed, like a bare
  unresolved `rm` target. Pinned by a new
  `test_blocklist_herestring_feeding_a_program` test in
  `tests/test_tools.py`; `docs/tools.md` now lists the covered
  spelling. Known limitations, unchanged: an interpreter
  heredoc (`python3 <<EOF ... EOF`), a process-substitution
  program feed (`source <(echo '...')`), and a here-string
  payload produced by a command substitution whose output the
  scan cannot see (`bash <<< "$(cat script.sh)"`) are still
  missed — they need their own fixes.

## [0.6.58] - 2026-12-11

### Fixed
- **The exec blocklist missed the three mass-delete spellings
  0.6.57 recorded as known limitations.** A dotfile glob directly
  under a guarded dir (`rm -rf ~/.*`, `$HOME/.*`, `/.*`,
  `~/.[!.]*`) wipes every dotfile the home holds — every config
  and credential directory — but the broad-glob check only priced
  the non-dot set (`*`, `?*`, `[!.]*`), so it passed; `find ~/.*
  -delete` rode the same hole. `shred -u <home>/*` overwrites and
  removes every top-level home file (and destroys their contents
  even without `-u`), but `shred`/`srm`/`wipe` were only priced
  against raw devices, never against the guarded set. And
  `git clean -fdx <home>` / `git -C <home> clean -fdx` delete
  every untracked file in the home, but `git` was not a priced
  verb at all (all verified against `_is_dangerous` before the
  fix, pure-function verdict checks only — no payload was ever
  executed). The broad-glob check now prices the dotfile twin
  (`.*` / `.[!.]*` / `.[^.]*` / `.?*`) the same
  way, and a new mass-delete check prices `shred`/`srm`/`wipe`
  operands and a forced `git clean` (pathspec, or `-C`/
  `--work-tree` naming the guarded tree) against the guarded set.
  Precision is preserved: a named dotfile (`rm -rf ~/.config`), a
  narrower dot pattern (`~/.[a-z]*`), shredding one named file
  (`shred -u ~/secret.txt`) or a project glob (`~/project/*`), a
  plain `git clean -fdx` in a repo, its `-n` dry run, and the
  unforced form git itself refuses all stay allowed. Pinned by a
  new `test_blocklist_dotfile_glob_and_mass_delete_verbs` test in
  `tests/test_tools.py`; `docs/tools.md` now lists the covered
  spellings. No known limitation remains from the 0.6.57 note.

## [0.6.57] - 2026-12-10

### Fixed
- **The exec blocklist let a recursive home-delete through when the
  target arrived as a command substitution's output.** The shell hands
  `rm` the substitution's output as a word, so `rm -rf \`echo /home\``
  deletes /home exactly like the `$(...)` twin the scan already
  blocked — but the backtick ended the operand scan, so the `/home`
  inside it was never priced (verified before the fix, pure-function
  verdict checks only — no payload was ever executed). The same hole
  held for a quoted substitution, which arrives as one token
  (`rm -rf "$(echo /home)"` / ``rm -rf "`echo /home`" ``), and for
  `find`'s search root (`find \`echo /home\` -delete`). The operand
  scan is backtick-depth-aware now: when the scanned command sits
  outside the span, the span's words are collected as its candidate
  operands and collection continues past the closing backtick; when
  it sits inside, the closing backtick still ends its argument list.
  Quoted substitutions are expanded into the words of the command
  inside them before any verb check. Precision is preserved: the
  substituted command is still scanned as its own command
  (`echo \`rm -rf /\`` stays blocked), a word after the span still
  belongs to the enclosing command (`echo \`rm -rf /tmp\` /` stays
  allowed), and benign substitutions (`echo \`date\``,
  `rm -rf \`echo /tmp/x\``) stay allowed. One deliberate
  approximation, documented in the code: a quoted substitution's
  output is really one word, so `rm -rf "$(echo -r /home)"` would
  only delete a file named `"-r /home"` — but the scan cannot prove
  the output safe from the spelling alone and the unquoted twin
  genuinely deletes /home, so the spelling is refused rather than
  waved through (the same fail-closed stance as a bare unresolved
  variable target). Pinned by a new
  `test_blocklist_substitution_output_as_operand` test in
  `tests/test_tools.py`; `docs/tools.md` now lists the covered
  spelling. Known limitation, unchanged: a dotfile glob
  (`rm -rf ~/.*`, which reaches every dotfile in the home) and the
  `git clean -fdx` / `shred -u` mass-delete spellings are still
  missed — they need their own fixes.

## [0.6.56] - 2026-12-09

### Fixed
- **The exec blocklist still let recursive home-deletes through
  interpreter one-liners when the delete hid behind a pipe inside
  the quoted code.** 0.6.55 closed the direct PowerShell spelling but
  honestly recorded the gap: `pwsh -Command "Get-ChildItem |
  Remove-Item -Recurse -Force /home"` passed `_is_dangerous`
  entirely (verified before the fix, pure-function verdict checks
  only — no payload was ever executed). The cause was the
  quote-blind tokenizer: it split operators after `shlex` had
  already stripped the quotes, so a `|` inside the quoted
  `-Command` string looked exactly like a real shell pipe and the
  interpreter payload ended at the first pipe token. The tokenizer
  is quote-aware now (`_tokenize_command`, built on `shlex` with
  `punctuation_chars`): operators split only outside quotes, so a
  quoted `|` / `&&` / `||` stays part of the payload while a real
  shell pipe still ends the argument list — the same hole is closed
  for every covered interpreter (`python -c`, `node -e`, and the
  rest), not just PowerShell. Precision is preserved: benign
  pipelines inside the quotes stay allowed, the `-WhatIf` dry run
  stays allowed after a quoted pipe too, and a real pipe into a
  command that merely mentions a destructive string (`python3 -c
  "print(1)" | grep "rm -rf"`) stays allowed. Verified against all
  3,156 command strings in the test suite: the only verdict changes
  are the six previously-allowed destructive spellings, now
  refused. Pinned by a new
  `test_blocklist_quoted_pipe_in_inline_code` test in
  `tests/test_tools.py`; `docs/tools.md` now lists the covered
  spelling. No known limitation remains from the 0.6.55 note.

## [0.6.55] - 2026-12-08

### Fixed
- **The exec blocklist let recursive home-deletes through PowerShell
  one-liners.** PowerShell was not a covered interpreter at all, so
  `pwsh -Command "Remove-Item -Recurse -Force /home/hatch"` passed
  `_is_dangerous` entirely (verified before the fix, pure-function
  verdict checks only — no payload was ever executed) — the exact
  operation the blocklist exists to stop, spelled in another
  language. `pwsh` / `powershell` (including `powershell.exe` /
  `pwsh.exe`) are covered interpreters now, with `-c` and `-Command`
  as the code flags, and the inline-code vocabulary refuses the
  recursive form of `Remove-Item` and its aliases (`ri` / `rm` /
  `rmdir` / `rd` / `del` / `erase`), including the `-Rec`
  abbreviation and any letter casing, since cmdlets and flags are
  case-insensitive in PowerShell. Only the recursive form is refused
  — a plain `Remove-Item` deletes one file, like the allowed
  single-file `rm` — and the `-WhatIf` dry run stays allowed, as do
  benign one-liners such as `Get-ChildItem -Recurse`. The flag
  parser also learned PowerShell's single-dash long names, so
  `-Command` is matched as a whole word (cluster parsing would
  never have found its code flag) and value-taking options such as
  `-ExecutionPolicy` / `-ConfigurationName` / `-WindowStyle` have
  their values consumed instead of ending the search for the code
  flag. Pinned by a new `test_blocklist_powershell_recursive_delete`
  test in `tests/test_tools.py`. Known limitation, unchanged from
  the other interpreters: a `|` *inside* the quoted `-Command`
  string (`Get-ChildItem /home | Remove-Item -Recurse`) is still
  missed, because the quote-blind tokenizer cannot tell it from a
  real shell pipe — the direct, `;`-separated, and trailing-pipe
  spellings are all refused.

## [0.6.54] - 2026-12-07

### Fixed
- **The exec blocklist let recursive home-deletes through Node, Ruby,
  and Perl one-liners.** The inline-code vocabulary blocked Python's
  `shutil.rmtree` and Ruby's `FileUtils.rmtree`, but the equivalent
  recursive-delete APIs in the other covered interpreters were
  missing — `node -e "require('fs').rmSync('/home/hatch',
  {recursive:true})"`, `ruby -e 'FileUtils.rm_rf("/home/hatch")'`,
  and `perl -e 'use File::Path qw(remove_tree);
  remove_tree("/home/hatch")'` all passed `_is_dangerous` (verified
  before the fix, pure-function verdict checks only — no payload was
  ever executed). This is the exact operation the blocklist exists to
  stop, so the vocabulary now also covers Node's `fs.rmSync` /
  `fs.rm` / `fs.rmdirSync` / `fs.rmdir` (method call or destructured
  `rmSync(...)`), Ruby's `FileUtils.rm_rf` / `rm_r` /
  `remove_entry_secure`, and Perl's `File::Path::remove_tree`. Each
  entry is call-shaped (a `(` must follow), so a mere mention of a
  name in a comment or a printed string stays allowed, and word
  boundaries keep benign identifiers such as `transformSync` allowed
  — verified: `console.log`, `readFileSync`, `mkdirSync`, `puts`,
  and `print` one-liners all still pass. The vocabulary stays
  target-agnostic, like `shutil.rmtree` before it: any target is
  blocked, not just `/` or home. Pinned by a new
  `test_blocklist_interpreter_recursive_delete_apis` test in
  `tests/test_tools.py`.

## [0.6.53] - 2026-12-06

### Fixed
- **Memory search returned lines that don't contain the search term.**
  `Memory.search` boosts hits from files whose *name* matches a term,
  but the old gate (`if not count and not name_boost: continue`) let
  the filename boost pass lines with zero term occurrences — so
  searching `soul` returned every line of `SOUL.md` as a hit (8 of the
  top 10 hits contained no match at all), crowding real matches out of
  the top `limit`. Reproduced against the old code with a SOUL.md of
  11 non-matching lines plus a NOTES.md line that really contains
  "soul": the real NOTES.md hit ranked below 8 phantom SOUL.md lines.
  Only lines that actually contain a search term are hits now; the
  filename boost still lifts a matching file's real hits above plain
  matches elsewhere. Pinned by a memory test that searches a term
  matching a filename and asserts every returned line contains the
  term while the filename-matching file's real hit still ranks first.

## [0.6.52] - 2026-12-05

### Fixed
- **A dashboard chat run with a malformed config.yaml stayed
  "running" forever.** The provider-key precheck in `_run_agent`
  ran before its `try` block, so a `ProviderConfig.load()` failure
  — e.g. `providers:` written as a string instead of a mapping in
  `~/.agentkai/config.yaml`, which raises `AttributeError` — escaped
  `_run_agent` entirely: the run kept status `running` with only
  `run_started` in its event list and its SSE stream kept pinging
  forever with no `run_finished` to close it — the issue #1 symptom
  via the precheck path. Reproduced against the old code by making
  the config load raise: the run stayed `running` with only
  `run_started`. The precheck now runs inside the `try`, so a config
  load failure closes the run with an `error` event plus
  `run_finished` with status `error`, and the honest
  `AttributeError` message is shown in the chat UI instead of a
  hang. Pinned by a dashboard test that fails the config load and
  checks the run closes with `run_finished`/`error` last and the
  SSE stream terminates.

## [0.6.51] - 2026-12-04

### Fixed
- **A dashboard chat run cancelled mid-flight stayed "running" forever.**
  `_run_agent` is spawned with `asyncio.create_task`, and cancelling
  that task (server shutdown, task cleanup) raises
  `asyncio.CancelledError` — a `BaseException`, so the `except
  Exception` path that appends `run_finished` never ran. The run kept
  status `running` in the store and any connected SSE stream kept
  pinging forever with no `run_finished` to close it — the issue #1
  symptom via a different path. Reproduced against the old code by
  cancelling a `_run_agent` task blocked inside `agent.run`: the run
  stayed `running` with only `run_started` in its event list.
  `_run_agent` now catches `CancelledError` separately, appends an
  `error` event plus `run_finished` with status `cancelled`, marks
  the run finished, and re-raises so the task is still reported as
  cancelled. Pinned by a dashboard test that cancels a blocked run
  and checks the run closes with `run_finished`/`cancelled` last.

## [0.6.50] - 2026-12-03

### Fixed
- **Closing one WebChat tab silently cut off a second tab with the same
  peer id.** Two connections sharing a `peer_id` (two browser tabs, or
  a reconnect that lands before the old socket's close is processed)
  share one `_connections` entry, and the connection handler popped
  that entry unconditionally on close — so the still-open tab stopped
  receiving replies, typing indicators, and errors until it re-sent
  `hello`. Reproduced against the old code with two real websocket
  clients on one peer id: after the first closed, `send_text` to that
  peer reached nothing. Unregistering is now identity-checked
  (`_unregister` only drops the entry when it still points at the
  closing socket, and the same guard covers a failed send), so the
  surviving connection keeps working. Pinned by channel tests for
  both the close and the failed-send shapes.

## [0.6.49] - 2026-12-02

### Fixed
- **A run killed mid-write inside a multi-byte character hid the whole
  run.** 0.6.48 made `replay` skip truncated log lines, but a kill that
  lands inside a multi-byte UTF-8 character leaves undecodable bytes
  in the tail line, and the strict UTF-8 decode in `replay` raised
  `UnicodeDecodeError` before any line could be skipped — so
  `agentkai runs show <id>` died with a traceback, `agentkai runs
  list` died for every run (it summarizes each run), and `summarize`
  died too. Reproduced against the old code with a log whose tail
  line was cut inside a euro sign: replay and summarize both raised.
  `replay` now opens the log with `errors="replace"`, so the bad
  bytes become U+FFFD, the line fails JSON parsing, and it is skipped
  like any other corrupt line. The same shape of bug lived in the
  seq-resume scan in `EventLog.__init__`: its strict `read_text`
  raised on the undecodable file and the whole scan was dropped, so
  `_seq` reset to 0 and the next record reused a seq already in the
  log; the scan now reads with `errors="replace"` too, so it resumes
  past the bad line. Pinned by replay/seq tests in `test_core` and a
  `runs show` CLI test that seeds a log with a split multi-byte tail
  line. Noted in docs/troubleshooting.md.

## [0.6.48] - 2026-12-01

### Fixed
- **One truncated line in a run's event log hid the whole run.**
  A run killed mid-write (or a crash during a flush) leaves a partial
  final line in `~/.agentkai/runs/<run_id>/events.jsonl`, and `replay`
  raised `JSONDecodeError` on it — so `agentkai runs show <id>` died
  with a traceback, `agentkai runs list` died for every run, and
  `summarize` died too. Reproduced against the old code with a log
  whose last line was cut mid-write: replay and summarize both raised.
  `replay` now skips lines that do not parse (bad JSON, or a record
  missing its fields) and yields the good events; `Event.from_dict`
  raises `ValueError` on malformed records instead of `KeyError`/
  `TypeError`, so every bad line is treated the same way. The
  sequence-resume scan in `EventLog.__init__` had the same shape of
  bug — its whole-loop `try/except` stopped at the first bad line, so
  a reopened log could reuse a seq already in the file; the scan is
  now per-line, so it resumes past the corrupt line. Pinned by
  `test_core` replay/seq tests and `runs show`/`runs list` CLI tests
  that seed a log with a truncated tail line. Noted in
  docs/troubleshooting.md.

## [0.6.47] - 2026-11-30

### Fixed
- **Every inbound WebChat message froze the chat server for 10 seconds.**
  `handle_client_text` runs on the websocket event loop (inside the
  connection handler), and it emitted the typing indicator via
  `_emit_sync`, which blocks on `fut.result(timeout=10)` — but the loop
  can only run the scheduled `_emit` coroutine once that call returns,
  so the send deadlocked against its own loop until the timeout fired:
  the typing indicator arrived 10s late, other connected clients got
  nothing, and pings stalled, once per message. Reproduced against the
  old code with an instant fake transport: `handle_client_text` took
  exactly 10.00s. `_emit_sync` now detects it is running on the loop
  thread and schedules the emit fire-and-forget instead of blocking;
  calls from worker threads (agent replies via `_ws_send`) still block
  as before. Pinned by a channels test that drives
  `handle_client_text` on a real loop and asserts a second queued
  callback runs within 2s and the typing indicator is still delivered.

## [0.6.46] - 2026-11-29

### Fixed
- **A shell job that hung past its 600s timeout crashed `run_job`
  instead of reporting an error.** `run_once` called
  `subprocess.run(..., timeout=600)` with no exception handling, and
  the shell branch of `run_job` — unlike the agent branch — had no
  `try/except` around it, so a `TimeoutExpired` (or an `OSError` if
  the shell itself could not start) propagated out: no error status,
  no row in `job_runs`, a one-shot shell job stayed enabled,
  `run_due` aborted the whole sweep so later due jobs never ran, and
  the dashboard `POST /api/scheduler/jobs/{name}/run` answered 500.
  Reproduced against the old code with the subprocess call stubbed to
  raise (no real command run, nothing hung). `run_once` now returns
  an `{"error": ...}` dict for timeouts (with any partial output) and
  start failures, matching its existing refusal contract, so
  `run_job` reports `status: "error"`, records the run, and disables
  one-shot shell jobs — and the shell branch now stamps `last_run`
  like the agent branch, so a failed shell run is not immediately due
  again on the next sweep. Pinned by scheduler tests: timeout and
  start-failure paths (stubbed), and a `run_due` sweep that continues
  past a timed-out job to the next due job.

## [0.6.45] - 2026-11-28

### Fixed
- **Dashboard job creation returned a 500 for impossible cron
  schedules.** `POST /api/scheduler/jobs` with a schedule like
  `"0 0 31 2 *"` passed the dashboard's own `parse_cron` check, then
  `Scheduler.add` rejected it with an unhandled `ValueError` — a 500
  instead of the 400 the API doc (`dashboard/API.md`) and
  `docs/scheduler.md` both promise ("the same validation applies to
  jobs created through the dashboard API", as the CLI's
  `scheduler add` already does). The dashboard now validates with
  `validate_schedule` (keeping `@at:` for `at` jobs only), and any
  `ValueError` from the store surfaces as a 400, never a 500. Pinned
  by a dashboard test: Feb-31 / Apr-31 → 400 naming the schedule,
  Feb-29 → 201.
- **`run_job` reported a refused shell job as "done".** A legacy shell
  job refused at run time (stored before the blocklist check existed,
  or written to the store directly) came back as `status: "done"`
  with summary `"shell exit None"`, left no trace in `job_runs`, and
  a one-shot shell job stayed enabled — while agent jobs get an error
  status, a recorded run, and one-shot disable. Shell runs now get
  the same treatment: refusals return `status: "error"` with the
  refusal as the summary, every shell run (success or refusal) is
  recorded in `job_runs` with timestamps, and one-shot shell jobs are
  disabled after running. That also makes the heartbeat's "jobs that
  failed" review see shell failures, which were previously invisible
  to it. Pinned by scheduler tests (refusal path stubbed at the gate;
  no checker input involved).

## [0.6.44] - 2026-11-27

### Fixed
- **Health export parser expanded XML entities while reading.**
  The 2026-11-23 security audit listed this one as unverified —
  stdlib ElementTree does not resolve external entities, so it
  looked safe — but it does expand *internal* entities declared
  in a DOCTYPE, and a nested-entity ("billion laughs") payload in
  an attribute value would expand exponentially in memory before
  the 200,000-record cap is ever consulted: a three-level entity
  chain expands 1000x under plain ``ET.fromstring`` (verified
  before this fix). Apple Health exports never carry a DOCTYPE,
  so ``export.xml`` files declaring one are now refused outright
  (UTF-8 and UTF-16 alike; only the prolog is scanned, in chunks,
  so the export itself is never loaded whole). The refusal is
  pinned by regression tests — a DOCTYPE file with a genuine
  4000-step record after the payload contributes zero steps, a
  UTF-16 twin is refused the same way — and a benign control
  (comments and processing instructions in the prolog, no
  DOCTYPE) still parses.

## [0.6.43] - 2026-11-26

### Fixed
- **Exec blocklist: a guarded tree vanishing without ``rm`` slipped
  past it.** The recursive-delete, permission-nuke and ACL / xattr
  rounds closed the ``rm`` / ``chown`` / ``chmod`` / ``setfacl`` /
  ``setfattr`` spellings, but the same tree disappears just as
  surely four other ways: ``rsync --delete`` mirrors the source
  over the destination (``rsync -a --delete /tmp/empty/ /etc/``
  empties ``/etc``), ``mv`` moves the whole tree away from where
  the system expects it (``mv /etc /tmp/gone``), ``tar
  --remove-files`` archives it and then removes it, and ``zip -m``
  does the same. Every bypass below was reproduced against the old
  checker with pure-function verdict calls before the fix, and each
  is pinned by a new regression test; benign controls (subdir
  targets, single files, non-delete rsync runs, remote rsync
  destinations, plain archiving, tar extract / list modes) are
  pinned too, and the full suite is green.
- **``rsync --delete`` mirroring over a guarded tree.** Any
  ``--delete*`` option (``--delete-before`` / ``-during`` /
  ``-after`` / ``-delay`` / ``--delete-excluded``, and unambiguous
  abbreviations such as ``--delete-b``) with a guarded destination
  — ``/``, a home, the homes' parent or a named system tree — is
  now refused. Remote destinations (``host:/etc/``) delete on the
  host, so they are skipped the same way the raw-device check
  skips remote scp targets.
- **``mv`` of a guarded tree.** Any guarded dir among the sources
  is now refused, including ``-t`` / ``--target-directory`` forms
  where every operand is a source, and ``sudo`` / ``/bin/``
  prefixes. Moving a file *into* a guarded dir stays allowed, as
  do subdir sources.
- **``tar --remove-files`` / ``zip -m`` of a guarded tree.**
  Archiving a guarded dir with the delete-after-archiving flag —
  ``tar`` in create / append / update mode with ``--remove-files``
  (or its ``--remove`` abbreviation), ``zip -m`` / ``-rm`` — is
  now refused, whatever the option order, with the archive file
  and the other value-taking options consumed before members are
  priced. Plain archiving without the flag stays allowed, as do
  tar extract / list modes and ``zip -T``.

## [0.6.42] - 2026-11-25

### Fixed
- **Exec blocklist: recursive setfacl/setfattr rewrites of a guarded
  tree slipped past it.** The 0.6.41 audit follow-up closed
  recursive chown/chgrp/chmod of a guarded tree but left the ACL /
  xattr twins open: ``setfacl -R -m u:nobody:rwx /etc`` and
  ``setfattr -R -n user.x -v ... /etc`` rewrite a whole system
  tree's ACLs / extended attributes in one command, exactly like
  the ``chown -R`` / ``chmod -R`` cases. Every bypass below was
  reproduced against the old checker with pure-function verdict
  calls before the fix, and each is pinned by a new regression
  test; benign controls (subdir targets, single-file setfacl /
  setfattr, non-recursive operations) are pinned too, and the full
  suite is green.
- **Recursive ACL / xattr rewrites of guarded trees.** Any
  recursive setfacl / setfattr of ``/``, a home, the homes' parent
  or a named system tree is now refused, whatever the ACL / xattr
  operation (``-m`` / ``-x`` / ``--set`` / ``--restore``,
  ``-n`` / ``-x`` / ``--restore`` — and the read-only ones too:
  ``setfattr -g`` / ``-d`` and ``setfacl --test`` still walk the
  whole guarded tree). Recursion counts however it is spelled —
  ``--recursive``, a clustered ``-Rm`` / ``-Rn``, or an option
  permuted after the operands (``setfacl -m u:x -R /etc``) — and
  verbs are matched by basename, so ``sudo`` / ``/usr/bin/``
  prefixes are caught. Subdirectories (``/etc/myapp``,
  ``~/project``) stay allowed, exactly like the rm guard, as do
  non-recursive operations and non-recursive reads.

## [0.6.41] - 2026-11-24

### Fixed
- **Exec blocklist: ownership/permission nukes of a guarded tree and
  the last device-write spellings slipped past it.** The audit round
  in 0.6.40 closed the delete/device classes, but the same
  destruction spelled as an ownership or permission change of a
  guarded dir — or as a truncate/allocate/wipe of a raw device —
  still passed the scan. Every bypass below was reproduced against
  the old checker with pure-function verdict calls before the fix,
  and each is pinned by a new regression test; benign controls
  (subdir targets, single-file chown/chmod, ``700 ~``,
  ``truncate``/``fallocate``/``wipe`` of regular files) are pinned
  too, and the full suite is green.
- **Recursive ownership/permission rewrites of guarded trees.**
  ``chown -R nobody /etc``, ``chgrp -R nogroup /`` and
  ``chmod -R 755 /`` rewrite a whole system tree in one command
  (the audit's hardening note 1 named ``chown -R nobody /``
  explicitly) — any recursive chown/chgrp/chmod of ``/``, a home,
  the homes' parent or a named system tree is now refused, whatever
  the mode or owner, including ``--recursive`` spellings and options
  permuted after the mode (``chmod 755 -R /etc``). Subdirectories
  (``/etc/myapp``, ``/var/www/site``, ``~/project``) stay allowed,
  exactly like the rm guard.
- **Single chmod nukes of a guarded dir.** ``chmod 777 /etc``,
  ``chmod 000 /etc`` and ``chmod 700 /etc`` (world-writable, owner
  locked out, others locked out of a shared tree) are refused for
  every guarded dir, not just ``/`` — numeric and symbolic modes
  alike (``a+rwx``, ``o+w``, ``o-x``, ``a-rwx``), judged on the
  mode's end state from the directory's usual 755 start. The
  standard secure modes on a home stay allowed (``700 ~``,
  ``750 ~``), as do harmless modes (``755``, ``751``) and
  non-guarded targets.
- **``chattr +i`` on a guarded dir.** Making the tree immutable
  locks it forever, so it is refused, recursive or not; ``-i``
  (removing the flag) and ``+i`` on a single file stay allowed.
- **Device writes via ``truncate`` / ``fallocate -l`` / ``wipe`` /
  ``srm``.** ``truncate -s 0 /dev/sda`` sets the device's size,
  ``fallocate -l 1G /dev/sda`` reserves space on it, and ``wipe`` /
  ``srm`` are secure-delete tools in the same class as the
  already-blocked ``shred`` — all four are now refused on a raw
  device (symlink targets included). Truncating, allocating or
  wiping a regular file stays allowed, and ``truncate -r`` only
  reads its reference file.

## [0.6.40] - 2026-11-23

### Fixed
- **Security audit round: the exec blocklist failed open and whole
  destructive classes slipped past it.** A full audit of the safety
  surface (findings AK-01…AK-13) found that in `--auto-approve`
  mode — where the blocklist is the only control between a
  prompt-injected command and the shell — the checker could be
  bypassed by spelling, not by novelty. Every bypass below was
  reproduced against the old checker with pure-function verdict
  calls before the fix, and each is pinned by a new regression
  test; benign controls (`ls -la /tmp`, project-directory deletes,
  `python3 -c 'print(1)'`, pipes into grep/sha256sum, disk reads)
  are pinned too, and the full suite is green.
- **Fail-open on unparseable commands (AK-01).** `rm -rf / #
  don't` — an apostrophe inside a comment — made the tokenizer
  raise, and the checker read "cannot parse" as "safe", skipping
  every token-stage check. Tokenization now retries with comments
  enabled and, failing that, falls back to raw-string checks for
  the destructive families: a parse failure with a destructive
  spelling is refused, never waved through.
- **Interpreter one-liners ran unchecked code (AK-02).**
  `python3 -c`, `perl -e`, `ruby -e`, `node -e`, `php -r` and
  `lua -e` payloads are now scanned for the destructive vocabulary
  (rmtree / os.remove / os.system / subprocess / shutil /
  child_process, raw-device names, and shell spellings inside
  their string literals, which are rescanned as commands); awk
  programs using `system(` are refused; and an `ssh host 'cmd'`
  remote command is rescanned as a command.
- **Pipes and script files (AK-03).** Only curl/wget pipes into a
  shell were blocked; now any pipe into a shell, into `at`, or
  into a stdin-installed crontab is refused. A script file a shell
  is asked to run (including `source` files and `shell -s` with a
  file redirect) is scanned before it runs — a destructive script
  is refused, a benign one runs, and a missing file stays the
  shell's own error.
- **Variable indirection (AK-04).** Same-command assignments
  (`T=/; rm -rf $T`), `${VAR:-default}` expansions, and
  `$USER`/`$LOGNAME` path components are priced before the verb
  checks; a recursive forced delete of one bare unresolved
  variable is refused; `xargs` feeding a recursive `rm` or a
  device `dd` is refused.
- **rm spelling gaps (AK-05) and guarded roots.** `-R` now counts
  as recursive like `-r`, and the guarded set names the system
  trees (`/etc`, `/usr`, `/var`, `/opt`, `/srv`, `/boot`, `/bin`,
  `/sbin`, `/lib`, `/lib64`, `/sys`, `/proc`, `/dev`, `/root`)
  instead of deriving protection from passwd homes alone, so
  `rm -rf /etc` is refused. Precision is preserved: subdirectories
  (`/etc/myapp/cache`, `/var/tmp/scratch`, project dirs) stay
  allowed, following the existing guard semantics.
- **Symlink targets (AK-06).** `dd of=`, `rm`, copy/wipe and
  `find` targets that exist on disk are resolved with `realpath`
  (metadata only) and re-priced, so a symlink to `/dev/sda` or to
  the home directory is refused like the direct spelling.
- **Split commands (AK-09).** Backslash-newline continuations and
  `$IFS`/`${IFS}` are normalized before any check, and `dd` has a
  token-stage check, so a `dd` split across lines is priced like
  the joined command.
- **Newly covered device tools (AK-10).** The NVMe write family
  (`write`, `write-zeroes`, `write-uncorrectable`, `dsm --ad`,
  `delete-ns`; `format` was already covered), `sg_sanitize`, `fio`
  writes to a block device, `fallocate --zero-range` /
  `--punch-hole` / `--collapse-range` on a device, and `scrub` on
  a device. Read forms (`nvme verify`, `nvme dsm` without `--ad`,
  fio read modes, file targets) stay allowed.
- **Availability spellings (AK-11).** Writes to
  `/proc/sysrq-trigger` (redirect, `tee`, copy destinations),
  `init`/`telinit` runlevels 0 and 6, `kill` of PID 1, and fork
  bombs under any function name are refused.
- **WebChat shipped defaults were wildcard (AK-07).** The webchat
  channel defaulted to `allowlist: ["*"]` with `owner_peer:
  "local"`, and its peer id is self-asserted — any local process,
  or any web page open in the user's browser, could impersonate
  the owner and answer its own approval requests. The shipped
  defaults are now default-deny (`allowlist: []`, `owner_peer:
  ""`), the same posture as telegram/whatsapp; the channel stays
  enabled on its localhost port, and the docs no longer claim the
  wildcard is safe.
- **Approval prompts truncated commands at 60 chars (AK-08).**
  The `command` argument now renders in full up to 500 chars, and
  past that with an explicit "… (N chars total)" note — the
  dangerous tail is never silently cut from what the approver
  sees. Other arguments keep the short rendering.
- **Scheduler shell jobs bypassed the blocklist (AK-12).** Legacy
  shell jobs run unattended via `shell=True` and never passed the
  exec gate. `Scheduler.add()` now refuses a blocklisted command
  with a ValueError, `run_once()` re-checks at run time (a job
  stored before this check, or written to the store directly, is
  refused without executing), and the dashboard job API returns
  the same refusal as a 400.
- **fetch_url DNS-rebinding window (AK-13).** The SSRF guard
  validated one DNS resolution and urllib resolved again to
  connect, so a hostile name could answer public at check time
  and private at connect time. Connections now dial the validated
  address: the handlers resolve once per request (per redirect
  hop), require every answer to be public, and pin the socket to
  it, while HTTPS keeps the real hostname for SNI and certificate
  verification. When a proxy is configured, resolution still
  happens at the proxy, as before.
- **Scheduler contract bug.** `validate_schedule()` (and
  `parse_cron` / `parse_at`) raised AttributeError on non-string
  input; they now raise the documented ValueError.

## [0.6.39] - 2026-11-23

### Fixed
- **Exec blocklist: UBI volume tools destroying flash data slipped
  past unchecked.** The flash tools covered in 0.6.38 stop at the
  MTD layer, but the UBI layer on top of it destroys the same flash
  data through its own tools — and no pattern or token check knew
  any of them. `ubiupdatevol /dev/ubi0_0 image.bin` writes the image
  into the volume, overwriting whatever was there (with no image
  file it reads stdin, and `-t` truncates the volume to zero);
  `ubirmvol /dev/ubi0 -N rootfs` removes the volume and its data
  (the device is the first operand, `-N` / `-n` name it);
  `ubimkvol /dev/ubi0 -N data -s 10MiB` creates a volume on the
  device, rewriting its volume table (the device is the first
  operand; `-m` uses the maximum available size, so it is a flag,
  not a value option); `ubirsvol /dev/ubi0_0 -s 10MiB` resizes the
  volume, and an absolute size (or a leading `-` one) shrinks it,
  discarding every block past the new end; `ubidetach -m 0` tears
  the whole UBI device (and its volumes) down, whatever spelling
  names the target (`-m` the MTD number, `-p` its path, `-d` the
  UBI number, or the UBI device as a positional); `ubinize -o
  /dev/sda` writes the UBI image it builds onto the disk exactly
  like the already-blocked `genisoimage -o`. Precision is
  preserved: every read form stays allowed (`ubiattach` only scans
  the flash and creates the nodes, `ubinfo` / `ubiinfo` describe
  them), as does the grow form (`ubirsvol -s +10MiB`), the no-size
  form (`ubirsvol` without `-s` errors, the `lvresize` rule), a
  bare `ubidetach` (it errors too), `ubinize -o` to a regular file,
  and the read-only `ubiblock` nodes (`ubiupdatevol
  /dev/ubiblock0_0`) and plain MTD nodes (`ubirmvol /dev/mtd0`)
  the real tools refuse. New test pins the blocked spellings (28
  cases) and the allowed ones (24 cases).

## [0.6.38] - 2026-11-22

### Fixed
- **Exec blocklist: MTD flash tools erasing or writing a flash
  device slipped past unchecked.** `flash_erase /dev/mtd0 0 5` —
  the standard way to erase a flash partition — wipes the partition
  exactly like `shred` on a disk, and the same write spelled
  through the other mtd-utils flash tools — `flash_eraseall` (the
  same tool under its old name), `nandwrite /dev/mtd0 image.bin`
  (the device is the first operand), `flashcp image.bin /dev/mtd0`
  (the device is the last operand), `ubiformat /dev/mtd0` (the
  device is the first operand), `mtd_debug erase` / `write`
  (the subcommand is the first operand, the device the second) —
  matched no pattern or token check. The device names themselves
  were unknown too: `cp file /dev/mtd0`, `tee /dev/xvda` and `cat
  file > /dev/dasda` overwrote the flash / disk exactly like a copy
  to `/dev/sda`, but `/dev/mtd*` / `mtdblock*` / `ubi*` (and UBI
  volumes), `dasd*` (s390) and `xvd*` (Xen) matched no name in the
  copy / wipe / redirect checks. Precision is preserved: every read
  form stays allowed (`nanddump`, `mtdinfo` / `flash_info`,
  `mtd_debug info` / `read`), as does a device named only as
  another option's value (`nandwrite -s` is the start address,
  `ubiformat -f` the image file), a non-MTD device
  (`flash_erase /dev/sda` fails: the tool refuses anything but an
  MTD device), a swapped operand order (`nandwrite`'s device is its
  first operand, `flashcp`'s its last), and the read-only `mtdNro`
  nodes (`cp file /dev/mtd0ro`, `> /dev/mtd0ro`). New test pins the
  blocked spellings (36 cases) and the allowed ones (21 cases).

## [0.6.37] - 2026-11-21

### Fixed
- **Exec blocklist: disk-image tools writing their output image onto
  a raw device slipped past unchecked.** `qemu-img convert -O raw
  image.qcow2 /dev/sda` — the standard way to write a VM image onto
  a physical disk — streams the whole image onto the disk exactly
  like `dd` to it, and the same write spelled through the other
  image tools — `qemu-img create -f raw /dev/sda 10G` (the image
  file is created on the device), `VBoxManage convertfromraw
  image.raw /dev/sda` and `VBoxManage clonemedium disk image.vdi
  /dev/sda` (the output medium is the last operand),
  `virt-sparsify image.qcow2 /dev/sda` and `virt-resize image.qcow2
  /dev/sda` (the output disk is the last operand) — matched no
  pattern or token check. Precision is preserved: every read form
  stays allowed (`qemu-img info` / `check` / `compare` / `map` /
  `measure`, `VBoxManage showmediuminfo`), as does a device named
  as an input (`qemu-img convert /dev/sda /tmp/x.img` reads the
  disk into a file) or as another option's value (`qemu-img
  convert -B /dev/sda` names the backing file, `virt-resize
  --expand /dev/sda1` the partition to grow), while `qemu-img
  resize` blocks only with `--shrink` (without it a shrink is
  refused) and `virt-sparsify --in-place` blocks on a raw-device
  operand (it rewrites it in place); the `--image-opts` /
  `--target-image-opts` spellings are covered too, both the
  `filename=/dev/sda` form and the JSON `{"filename":
  "/dev/sda"}` form. New test pins the blocked spellings (27
  cases) and the allowed ones (24 cases).

## [0.6.36] - 2026-11-20

### Fixed
- **Exec blocklist: archive tools writing their output archive onto a
  raw device slipped past unchecked.** `tar -cf /dev/sda /tmp/foo`
  overwrites the disk with a tar stream exactly like `cp` to it, and
  the same write spelled through the other archivers — `zip /dev/sda
  file` (the archive is the first operand), `7z a /dev/sda file`
  (the add subcommand; `7za` / `7zr` are the same tool), `cpio -o
  -F /dev/sda` (the copy-out archive), `mksquashfs /tmp/foo
  /dev/sda` (the filesystem image) and `genisoimage -o /dev/sda dir`
  (`mkisofs` is the same tool) — matched no pattern or token check.
  Precision is preserved: every read form stays allowed (`tar -tf` /
  `-xf` / `-df`, `zip -T`, `7z x` / `l` / `t`, `cpio -i`), as does a
  device named as an input (`tar -cf /tmp/x.tar /dev/sda`,
  `mksquashfs /dev/sda /tmp/x.sqfs`) or as another option's value
  (`tar -C` / `-T`), and `tar`'s `-g` snapshot file blocks in a
  write mode only, while `genisoimage`'s `-log-file` blocks like
  `wget -o` / `rsync --log-file`. New test pins the blocked
  spellings (63 cases) and the allowed ones (42 cases).

## [0.6.35] - 2026-11-19

### Fixed
- **Scheduler: impossible cron dates were accepted and leap-day jobs
  could never run.** `validate_schedule` — and therefore
  `Scheduler.add`, the CLI, and the dashboard API — accepted
  schedules like `0 0 31 2 *` that parse fine but can never fire: no
  February ever has a 31st, so the job sat in the store forever and
  never ran, contradicting the documented promise that "a job that can
  never fire is refused". Impossible day-of-month / month combinations
  (`31 2`, `30 2`, `31 4/6/9/11`) are now rejected at add time, while
  Feb 29 stays accepted (it fires in leap years) and a restricted
  day-of-week still saves a schedule through the Vixie dom/dow OR
  (`0 0 31 2 1` fires on Mondays). The same root cause broke leap-day
  jobs the other way: `cron_next` stepped minute by minute with a
  one-year horizon and re-parsed the schedule on every step, so
  `0 0 29 2 *` from March of a non-leap year took ~15s to raise "no
  cron occurrence within a year" — and `_is_due` swallows that error,
  so the job was permanently undue. `cron_next` now steps day by day
  over a five-year horizon, finding the next leap day in ~1ms. New
  tests pin the rejections, the leap-day next-runs (2026-03-01 →
  2028-02-29, 2028-03-01 → 2032-02-29), a full equivalence check of
  the new scan against the old minute scan over 11 schedules × 5
  start times, and a due-run of a leap-day job on 2028-02-29.

## [0.6.34] - 2026-11-18

### Fixed
- **Exec blocklist: the remaining sg3_utils write tools and the
  other rescue twin slipped past unchecked.** `sg_write_same`
  writes one block NUM times from LBA — `--num=0` writes to the
  end of the device, so one invocation can clear the whole disk
  (its own man page warns exactly that); `sg_unmap` discards the
  named blocks, the SCSI equivalent of the already-blocked
  `blkdiscard`, and `--all` unmaps to the end of the device;
  `sg_write_buffer` sends data to the device, and modes 4-7
  download microcode, i.e. flash the device firmware;
  `sg_write_long` overwrites one block (plus ECC) at LBA, LBA 0
  by default — but none of the four matched any check. The same
  hole stayed open for `dd_rescue` (Kurt Garloff's, with the
  underscore): it copies its infile to a plain positional
  outfile exactly like the `ddrescue` covered in 0.6.32, and in
  shred mode (`-2` / `-3` / `-4` / `-z` / `-Z`) writes random
  data to its single outfile operand — but its name matched
  neither the `dd` word boundary nor the `ddrescue` check.
  Precision is preserved: `sg_unmap` / `sg_write_buffer` keep
  their `-d` / `--dry-run`, `sg_write_same` keeps its safety
  interlock (a bare invocation errors out, so it stays allowed
  without one of `--in` / `--lba` / `--num`), a device named
  only as `sg_write_same`'s `--in` data source stays allowed,
  and `dd_rescue` keeps reading a device to a regular file, as
  do its log / bad-blocks / secondary outputs (`-l`, `-o`, `-Y`)
  on regular files. New test pins the blocked spellings (40
  cases) and the allowed ones (24 cases).

## [0.6.33] - 2026-11-17

### Fixed
- **Exec blocklist: download and copy tools writing their output
  straight onto a raw disk slipped past unchecked.** `curl -o` /
  `--output` and `wget -O` / `--output-document` name the file
  the download lands in, so `curl -o /dev/sda <url>` writes the
  download onto the disk exactly like `cp` to it — but neither
  matched any pattern or token check, since the scan only knew
  the plain copy spellings. The same hole stayed open for
  `rsync` / `scp`, whose destination is a plain positional
  operand exactly like `cp`'s, so `rsync /dev/zero /dev/sda`
  and `scp /tmp/img /dev/sda` overwrote the disk the same way.
  Precision is preserved: a device as a source (`rsync /dev/sda
  /tmp/backup`, `scp /dev/sda host:/tmp/x`) stays allowed —
  reading it is the point — as do remote destinations (`scp
  /tmp/img host:/dev/sda` names a path on the host, not the
  local disk), the plain forms (`curl <url>` writes to stdout,
  `wget -O-` the same), `curl -O` (names the file after the
  URL in the working directory), and a device spelling as
  another option's value (`curl -d /dev/sda` sends it as POST
  data). `wget`'s log outputs (`-o` / `--output-file`, `-a` /
  `--append-output`), `curl`'s header dump (`-D` /
  `--dump-header`), and `rsync`'s `--log-file` are file outputs
  too, so a device there blocks as well. New test pins the
  blocked spellings (32 cases) and the allowed ones (22 cases).

## [0.6.32] - 2026-11-16

### Fixed
- **Exec blocklist: LVM shrink spellings and the other `dd` twins
  slipped past unchecked.** `lvreduce` exists only to shrink a
  logical volume — every block past the new end is discarded — and
  `lvresize` with an absolute `-L` / `-l` size (or a `-` relative
  one) shrinks it the same way, but neither matched any check,
  since the volume is named by plain `vg/lv` and no device path
  ever appears. `dcfldd` / `dc3dd` (forensic `dd` forks) take the
  same `if=` / `of=` keywords, so `dcfldd if=/dev/zero of=/dev/sda`
  writes the device exactly like `dd of=/dev/sda` — but the `dd`
  pattern needs a word boundary the `dd` in `dcfldd` / `dc3dd`
  defeats. And `ddrescue` copies its infile to a plain positional
  outfile, so `ddrescue /dev/sda /dev/sdb` overwrites the device
  exactly like `dd` — but no `dd` / copy / wipe pattern ever saw
  the outfile. Precision is preserved: `lvresize` keeps its grow
  forms (`-L +1G`, `-l +100`, `--size +100%FREE`) and both LVM
  tools keep their `--test` dry run, `dcfldd` / `dc3dd` keep
  reading a device to a file, and `ddrescue` keeps writing its
  image to a regular file. New test pins the blocked spellings
  (31 cases) and the allowed ones (21 cases).

## [0.6.31] - 2026-11-15

### Fixed
- **Exec blocklist: destroy spellings that never name a device path,
  or never matched the tool the check knew, slipped past
  unchecked.** `lvremove vg0/lv0` and `vgremove vg0` — the
  canonical LVM remove spellings — name a plain volume / group,
  not a device path, so the device-target checks never saw them,
  even though the /dev-prefixed spellings (`/dev/vg0/lv0`,
  `/dev/mapper/vg0-lv0`) were already blocked. The volume / group
  IS the data, so any removal now blocks, the same way `zpool
  destroy` already blocks a pool by name — including the
  `--select` form, which names volumes to remove without an
  operand. `sg_format --format` (sg3_utils) issues a SCSI FORMAT
  UNIT command, which destroys all data on the media, and `sg_dd
  if=/dev/zero of=/dev/sda` (with its threaded twins `sgm_dd` /
  `sgp_dd`) writes the device exactly like `dd of=/dev/sda` — but
  the `dd` pattern needs a word boundary the underscore in
  `sg_dd` defeats, so both were unknown tools entirely. Precision
  is preserved: each tool keeps its read-only form (bare
  `sg_format` only prints the block size and count, `sg_dd`
  reading a device to a file, `lvremove` / `vgremove --test`),
  `sg_format --resize` stays allowed — the man page documents it
  as leaving every block's contents unchanged and reversible —
  as does `sg_format --dry-run --format`, and `sg_format
  --format` stays allowed on non-device targets such as image
  files. New test pins the blocked spellings (26 cases) and the
  allowed ones (20 cases).

## [0.6.30] - 2026-11-14

### Fixed
- **Exec blocklist: GPT / curses partition editors on raw devices
  slipped past unchecked.** `gdisk` (the GPT fdisk interactive
  editor), `cgdisk` (its curses sibling), `cfdisk` (the curses
  editor) and `fixparts` (the GPT fdisk MBR repair tool) all open
  an editor on the raw device and write the partition table on
  `w` — but none of them matched the format / partition / volume
  checks added in 0.6.27, which only knew `fdisk`, `parted`,
  `sgdisk` and `sfdisk`. They are now blocked whenever their
  target is a raw device (including `..` climbs and by-id
  symlinks, via the existing device-spelling check). Precision is
  preserved: each tool keeps its read-only form (`gdisk -l`,
  `cfdisk -r` / `--read-only`, `cfdisk -V` / `-h`), a bare
  `cfdisk` blocks too — with no device given it defaults to
  /dev/sda — and all of them stay allowed on non-device targets
  such as image files. New test pins the blocked spellings (18
  cases) and the allowed ones (11 cases).

## [0.6.29] - 2026-11-13

### Fixed
- **Exec blocklist: destroy forms that erase data without creating,
  formatting or partitioning anything slipped past unchecked.**
  `mdadm --zero-superblock` wipes a member's RAID metadata,
  `zpool destroy` wipes a whole pool, `zfs destroy` wipes a dataset
  or snapshot, `zfs rollback` destroys every snapshot newer than its
  target, and `hdparm --write-sector` / `--make-bad-sector` /
  `--trim-sector-ranges` write, corrupt or discard raw sectors —
  none of them creates, formats or partitions, so none of them
  matched the format / partition / volume checks added in 0.6.27
  and the disk-destroy checks added in 0.6.28. They are now blocked
  (`mdadm --zero-superblock` and the `hdparm` sector writes only
  on a raw-device target, via the existing device-spelling check;
  `zpool destroy` / `zfs destroy` / `zfs rollback` on any pool or
  dataset name, since the pool or dataset IS the data — the same
  way `lvremove` blocks a volume by name). Precision is preserved:
  each tool keeps its read-only form (`mdadm --detail` /
  `--examine` / `--assemble` / `--stop`, `zpool status` / `list`,
  `zfs list` / `snapshot` / `get`, `hdparm -I` / `--read-sector` /
  `--security-freeze` / `--security-set-pass`), the dry runs
  (`zpool destroy -n`, `zfs destroy -n`) stay allowed, and all of
  them stay allowed on non-device targets such as image files. New
  test pins the blocked spellings (22 cases) and the allowed ones
  (20 cases).

## [0.6.28] - 2026-11-12

### Fixed
- **Exec blocklist: disk-destroying tools that format / partition
  nothing slipped past unchecked.** `cryptsetup erase` wipes the
  LUKS header, `nvme format` / `nvme sanitize` erase the whole
  namespace, `hdparm --security-erase` / `--security-erase-enhanced`
  wipe every sector in firmware, and `badblocks -w` writes test
  patterns over every block — none of them formats or partitions,
  so none of them matched the format / partition / volume checks
  added in 0.6.27. They are now blocked whenever their target is a
  raw device (including `..` climbs, by-id symlinks, and
  `/dev/mapper/` nodes, via the existing device-spelling check).
  Precision is preserved: each tool keeps its read-only form
  (`nvme list` / `smart-log` / `id-ctrl`, `hdparm -I`, `badblocks`
  without `-w`, `cryptsetup luksDump` / `reencrypt`), `hdparm`'s
  password management (`--security-set-pass` / `--security-unlock`)
  stays allowed — it locks the drive but destroys no data — and all
  of them stay allowed on non-device targets such as image files.
  New test pins the blocked spellings (21 cases) and the allowed
  ones (17 cases).

## [0.6.27] - 2026-11-11

### Fixed
- **Exec blocklist: format / partition / volume tools on raw devices
  passed unchecked.** Only `mkfs` was caught (by a regex), so
  `mke2fs`, `mkswap`, `fdisk`, `parted`, `sgdisk`, `sfdisk`,
  `cryptsetup luksFormat`, `pvcreate` / `vgcreate` and their kin all
  slipped past the blocklist. A new token-level check
  (`_format_device_reason`, with a shared `_split_tool_args` option
  parser) now blocks each of them — `mke2fs`, `mkswap`, `fdisk`,
  `parted` (any destructive subcommand, plus a bare interactive
  invocation), `sgdisk` (zap / clear / convert / delete / new /
  load-backup / replicate / expert, plus a bare invocation and a
  backup file aimed at a device), `sfdisk` (`--delete` and a bare
  stdin-script invocation), `cryptsetup` (`luksFormat`,
  `luksHeaderRestore`, `luksRemoveKey`, `luksKillSlot`), `pvcreate` /
  `pvremove`, `vgcreate` / `vgremove` / `vgextend` / `vgreduce`,
  `lvremove`, `mdadm --create`, and `zpool create` — whenever their
  target is a raw device (including `..` climbs, by-id symlinks, and
  `/dev/mapper/` nodes, via the existing device-spelling check).
  Precision is preserved: each tool keeps its read-only form
  (`fdisk -l`, `sfdisk -d`, `parted print`, `sgdisk -p`,
  `pvdisplay` / `vgdisplay`, `cryptsetup luksDump`, the `mke2fs -n`
  and `zpool create -n` dry runs), and all of them stay allowed on
  non-device targets such as image files. New test pins the blocked
  spellings (42 cases) and the allowed ones (39 cases).

## [0.6.26] - 2026-11-10

### Fixed
- **Exec blocklist: `..` climbs back onto a raw device slipped past
  the `>` redirect patterns.** The shell resolves `..` segments
  lexically, so `cat x > /dev/../dev/sda`,
  `cat x > /dev/mapper/../sda`, and
  `cat x > /dev/foo/../../dev/sda` write `/dev/sda` exactly like the
  canonical spelling — but the redirect patterns only admitted dot /
  empty segments after `dev/`, so every climb spelling went
  unchecked, even though the `dd of=` pattern (which only needs the
  `/dev/` prefix) and the copy / wipe token checks (which normpath
  the target) already blocked their own `..` spellings. The
  redirect patterns now cover both climb forms — climb then re-enter
  a `dev/` directory, and one or more `<dir>/../` pairs landing back
  in `/dev` — for all three device families (disk names,
  `mem` / `kmem` / `port`, by-*/mapper paths), with one quote
  admitted at each joint of the climb the way the quoted spellings
  already are, and the brace re-check covers brace spellings of the
  climb too. Precision is preserved: a climb that lands outside
  `/dev` (`> /dev/../sda` is a plain file in `/`,
  `> /dev/disk/../../sda` likewise) stays allowed, as does a climb
  that lands on a non-device (`> /dev/a/b/../sda` is `/dev/a/sda`,
  `> /dev/../dev/null` is `/dev/null`). New test pins the blocked
  spellings and the allowed ones.

## [0.6.25] - 2026-11-09

### Fixed
- **Exec blocklist: device-mapper / loop / RAID / ramdisk /
  network-block / stable-symlink spellings of a raw device slipped
  past the copy / wipe checks and the redirect patterns.** The copy
  and wipe token checks and the `>` redirect patterns only knew the
  `sd` / `hd` / `vd`, `nvme`, `mmcblk`, and `mem` / `kmem` / `port`
  name families, so the same destruction spelled through a
  device-mapper node (`cp /dev/zero /dev/dm-0`,
  `tee /dev/mapper/vg-lv`), a loop device (`cp /dev/zero
  /dev/loop0`), a RAID array (`tee /dev/md0`), a ramdisk (`shred
  /dev/ram0`), or a network block device (`cp /dev/zero /dev/nbd0`,
  `/dev/rbd0`) wrote the disk exactly like the canonical spelling —
  and the stable symlinks under `/dev/disk/by-*/`
  (`cp /dev/zero /dev/disk/by-id/ata-…`, `by-path`, `by-partuuid`,
  `by-label`, `by-uuid`, `by-partlabel`) did the same, since their
  names are arbitrary and no fixed name list can cover them. The
  redirect patterns never knew `/dev/mmcblk0` either, even though
  the copy / wipe checks did. The token checks now cover the new
  name families (literals, globs against the representative-name
  list, and brace expansions) plus any entry under a `by-*` or
  `mapper` directory — those directories hold only device nodes, so
  any name there is a device — and the redirect patterns cover the
  new families and the by-*/mapper paths, with one quote admitted at
  each joint of the path the way the quoted spellings already are.
  Precision is preserved: the by-* and mapper directories themselves
  are not devices, a bare name with no number (`/dev/loop`,
  `/dev/md`, `/dev/dm-`) stays allowed, a glob that cannot match a
  device (`/dev/ttyS[0-9]`, `/dev/pts/*`, `/tmp/*`) stays allowed,
  and a brace group whose first expansion is a plain directory
  (`> /dev/{disk,mapper}/x` redirects to `/dev/disk/x` — a redirect
  target is a single word) stays allowed. Correction to the 0.6.24
  pin: `cp /dev/zero /dev/disk/by-id/*` was listed as allowed there,
  but the glob expands to device symlinks — every expansion is a
  device, so `tee` / `shred` on it write every disk; it is blocked
  now. New test pins the blocked spellings and the allowed ones.

## [0.6.24] - 2026-11-08

### Fixed
- **Exec blocklist: glob / brace spellings of a raw device slipped
  past the copy / wipe checks and the redirect patterns.** The shell
  expands globs and braces before acting, so `cp /dev/zero
  /dev/sd[a]`, `tee /dev/sd?`, `shred /dev/nvme[0-9]n1`, and `tee
  /dev/{sda,sdb}` write a raw device exactly like the canonical
  spelling — but the literal `_RAW_DEVICE` match in the
  `cp`/`mv`/`tee`/`install` and `shred`/`wipefs`/`blkdiscard` token
  checks never saw them, and a brace group at the start of a
  redirect target (`cat x > /dev/{sda,sdb}`, `>>` likewise) never
  matched the literal device-name position in the redirect patterns.
  The token checks now expand braces first and match glob spellings
  segment-wise against the representative device names (a glob must
  have exactly the `/dev/<name>` shape and `*` never crosses a `/`,
  the way the shell's glob works), and the redirect patterns are
  re-checked against the command's first brace-expansion — a
  redirect target is a single word, so only its first expansion can
  be the target. Precision is preserved: a glob that cannot match a
  device (`/dev/ttyS[0-9]`, `/dev/pts/*`, `/tmp/*`) stays allowed,
  as does a brace group with no comma (`{sda}` is literal in the
  shell) and a harmless first alternative (`{null,zero}`,
  `{null,sda}`). New test pins the blocked spellings and the
  allowed ones.

## [0.6.23] - 2026-11-07

### Fixed
- **Exec blocklist: quoted spellings of a raw device slipped past
  the redirect / `dd of=` scan.** The shell strips quotes before
  acting, so `cat x > "/dev/sda"`, `cat x > /dev/"sda"`, and
  `dd if=/dev/zero of="/dev/sda"` write `/dev/sda` exactly like the
  unquoted spelling — but the `>` / `dd of=` patterns matched the
  literal `/dev/` prefix, so every quoted spelling went unchecked,
  including `$'/dev/sda'` (which `_expand_ansi_c_quoting` re-wraps
  in quotes, so the pattern still saw a leading quote) and quotes
  inside the device name (`/dev/s"d"a`) or before it (`/"dev/sda"`).
  The three patterns now admit one quote at each joint of the device
  path (after `>` / `of=`, after each `/`, after `dev/`, inside the
  device name), and the `mem`/`kmem`/`port` name keeps its
  word-boundary behaviour via a lookahead after an optional trailing
  quote. Precision is preserved: a quoted harmless path
  (`"/tmp/out.txt"`), a quoted harmless device (`"/dev/null"`), and
  `/dev/memory` quoted or not stay allowed, as does a quoted `>`
  operator (`echo '>' /dev/sda`). New test pins the blocked
  spellings and the allowed ones.

## [0.6.22] - 2026-11-06

### Fixed
- **Run event stream never closed when the agent raised (issue #1).**
  When the agent factory or `agent.run` raised (for example a client
  that fails to initialise), `_run_agent` appended an `error` event
  and marked the run `error`, but never appended `run_finished` —
  unlike the other failure paths (missing key, non-done result).
  `_event_stream` only stops on `run_finished`, so
  `/api/events?run_id=` kept sending pings until the browser
  disconnected, and the run detail view stayed on "running" with the
  timeline following forever. The `except` path now appends
  `run_finished` with status `error` before finishing the run,
  matching the other error paths; replaying a finished run also ends
  immediately. New test pins it: a raising factory still yields
  `error` then `run_finished` (error) and the SSE stream terminates.

## [0.6.21] - 2026-11-05

### Fixed
- **Exec blocklist: dot-segment / doubled-slash spellings of a raw
  device slipped past the scan.** The shell resolves `//`, `/./`
  and `/../` before acting, so `cp /dev/zero /dev/./sda`,
  `cp /dev/zero //dev/sda`, and `cp /dev/zero /dev/sda/.` write
  `/dev/sda` exactly like the canonical spelling — but the raw-device
  match was literal, so the same write spelled as `cp`/`mv`/`tee`/
  `install` or as `shred`/`wipefs`/`blkdiscard` of the device went
  unchecked, including inside `bash -c` payloads and with `-t` /
  `--target-directory` destinations. The same spellings slipped past
  the redirect and `dd` patterns too: `> /dev/./sda`,
  `> //dev/sda`, `> /dev//sda`, `dd of=//dev/sda`, and the `>|`
  clobber redirect (`>| /dev/sda`) matched no pattern. Device
  candidates are now normalized (dot segments and repeated
  separators collapsed, leading `//` folded) before the device
  match, and the redirect/`dd` patterns admit dot/empty segments
  and `>|`. Two precision notes: a spaced redirect to a memory
  device (`cat x > /dev/mem`) also slipped past, because the
  word-boundary in that pattern required the `>` to be glued to a
  word — the boundary now applies only to the `sha256sum`
  alternative; and dot segments that resolve elsewhere stay
  allowed (`/dev/./null`, `/dev/../tmp/x`, `> /dev/../sda` — a
  plain file in `/`, not a device). New tests pin the blocked
  spellings and the allowed ones.

## [0.6.20] - 2026-11-04

### Fixed
- **Exec blocklist: raw-device destruction spelled as `install`, and
  device-wipe commands aimed at a raw device, slipped past the scan.**
  The scan blocked the same destruction spelled as `dd of=/dev/...`,
  a `> /dev/...` redirect, or a `cp`/`mv`/`tee` copy — but `install`
  copies its source onto its destination exactly like `cp`, so
  `install /dev/zero /dev/sda` overwrote the disk unchecked, and
  `shred /dev/sda`, `wipefs -a /dev/sda`, and `blkdiscard /dev/sda`
  matched no pattern or token check at all. The raw-device check now
  covers `install` with `cp`'s destination rules (last operand, or
  `-t`/`--target-directory`, including attached and clustered
  spellings; `install`'s value-taking long options `--mode`/`--owner`/
  `--group`/`--strip-program` are skipped so they are not mistaken
  for operands), and a new check blocks `shred`/`wipefs`/`blkdiscard`
  whose target is a raw device (`/dev/sd*`, `/dev/hd*`, `/dev/vd*`,
  `/dev/nvme*n*p*`, `/dev/mmcblk*`, `/dev/mem`, `/dev/kmem`,
  `/dev/port`). Precision is preserved: installing to a safe path,
  a safe `-t` target, or a harmless device (`/dev/null`,
  `/dev/zero`), and wiping an ordinary file (`shred /tmp/file`,
  `wipefs /tmp/disk.img`) stay allowed, and both new checks rescan
  inside `bash -c`/`eval` payloads. New tests pin the blocked
  spellings and the allowed ones.

## [0.6.19] - 2026-11-03

### Fixed
- **Exec blocklist: writing to a raw disk or memory device spelled as
  an ordinary file copy slipped past the scan.** The scan blocked the
  same write spelled as `dd if=/dev/zero of=/dev/sda` or as a
  redirect (`cat /dev/zero > /dev/sda`), but `cp /dev/zero /dev/sda`,
  `mv x /dev/sda`, and `tee /dev/sda` matched no pattern or token
  check — and neither did the same writes inside `bash -c '...'` /
  `eval '...'` payloads, which the nested-shell rescan only catches
  if the inner scan does. A new token-level check now blocks
  `cp`/`mv`/`tee` whose write destination is a raw device
  (`/dev/sd*`, `/dev/hd*`, `/dev/vd*`, `/dev/nvme*n*p*`,
  `/dev/mmcblk*`, `/dev/mem`, `/dev/kmem`, `/dev/port`), with
  `cp`/`mv` destination rules matching the shell (`--` ends flags,
  `-t`/`--target-directory` names the destination, including
  attached and clustered spellings; `tee` writes to every operand).
  Precision is preserved: only the destination counts, so copying a
  device *to* a safe path (`cp /dev/sda /tmp/backup`), a safe
  `-t` target (`cp -t /tmp /dev/sda`), and harmless devices
  (`/dev/null`, `/dev/zero`, `/dev/full`) stay allowed. New tests
  pin the blocked spellings and the allowed ones.

## [0.6.18] - 2026-11-02

### Fixed
- **Exec blocklist: nested-shell payloads spelled without a standalone
  `-c` word, and backtick command substitution, slipped past the
  scan.** The nested-shell check only recognized a standalone `-c`
  token immediately after the shell word, but the shell's option
  parser also runs an attached argument (`sh -c'rm -rf /'` — shlex
  merges it into the single token `-crm -rf /`), options before `-c`
  (`bash --norc -c '...'`, `bash -o posix -c '...'`,
  `bash --rcfile foo -c '...'`), and short-option clusters
  (`sh -ec '...'`, `sh -xc'...'`) — and backtick substitution
  (`echo \`rm -rf /\``) tokenizes with `` `rm `` and `` /` `` as
  words, which neither the command nor the path checks recognized.
  The scan now walks shell options the way getopt does (long options,
  value-taking options, clusters where `-o` consumes its argument and
  `-c` takes the rest of the cluster or the following words), and
  splits backticks into their own tokens, with the backtick as a
  separator so a following word is not mistaken for the substituted
  command's argument. Precision is preserved: `sh -c'echo hi'`,
  option-preceded benign payloads, `bash script.sh -c '...'` (where
  `-c` is the script's argument, not the shell's), `sh -- -c '...'`
  (option parsing ended), `echo \`date\``, and
  `echo \`rm -rf /tmp\` /` (the trailing `/` belongs to echo, not
  to rm) stay allowed. New tests pin the blocked spellings and the
  allowed ones.

## [0.6.17] - 2026-11-01

### Fixed
- **Exec blocklist: shell operators glued to a command or path slipped
  past the scan.** The shell splits on `;`, `&`, `|`, `(` and `)` whether
  or not whitespace surrounds them, but `shlex` splits on whitespace
  only — so `rm -rf /; echo done` tokenized with `/;` as one word,
  `(rm -rf /)` with `(rm` and `/)`, and `echo hi;rm -rf /` with `hi;rm`,
  and none of them matched the command or path checks; `find /
  -delete; echo done` slipped too, since `-delete;` is not `-delete`.
  The scan now splits glued operators into their own tokens (which the
  existing separator handling already treats as command boundaries),
  and nested-shell payload extraction rejoins grouped payloads such as
  `bash -c '(rm -rf /)'`. Precision is preserved: `rm -rf /tmp; ...`,
  `/tmp/*`, `/home/shared`, `./build`, plain `echo a;b`, and `find /
  ; -delete` (where `;` makes `-delete` a separate command, not a find
  flag) stay allowed. New tests pin the blocked spellings and the
  allowed ones.

## [0.6.16] - 2026-10-31

### Fixed
- **Exec blocklist: permission-nuke spellings of `chmod 777 /`
  slipped past the 0.6.15 pattern.** Numeric modes are any octal run
  ending in 777, but the pattern only matched `777`/`0777`, so
  `chmod 00777 /` (leading zeros) and `chmod 4777 /`, `7777 /`,
  `1777 /`, `07777 /` (setuid/setgid/sticky bit) were allowed — and
  every symbolic spelling of the same mode was allowed too:
  `chmod a+rwx /`, `a=rwx /`, `u=rwx,g=rwx,o=rwx /`, `go+rwx /`,
  `o+rwx /`, and plain `o+w /` all leave `/` world-writable. The
  numeric pattern now matches any octal run ending in 777, and a new
  token-level check blocks symbolic modes whose end state leaves `/`
  world-writable (clauses apply in order, so `a+rwx,o-w /` takes the
  write bit back off and stays allowed). Scope is unchanged: only
  `/` itself is guarded, and `777`-class modes on `/tmp`/`/home`,
  non-777 modes on `/`, owner/group-only grants, other-read-only
  grants, and the umask-masked bare `+rwx /` (other gains r-x, not
  w, like the allowed `755 /`) stay allowed. New tests pin the
  blocked spellings and the allowed ones.

## [0.6.15] - 2026-10-30

### Fixed
- **Exec blocklist: the `chmod 777 /` permission nuke slipped past
  the scan in its most natural spelling.** The pattern required
  trailing whitespace after `/`, so `chmod -R 777 /` at the end of a
  command and `chmod -R 777 /; ...` before the next command were
  allowed, as were `--recursive` and combined `-Rf` flag spellings.
  The pattern now accepts any flag spellings before the mode and
  matches `/` at end of command or before a shell separator too.
  Precision is preserved: `777` on a non-root dir (`/tmp`, `/home`)
  and non-`777` modes on `/` stay allowed. New tests pin the blocked
  spellings and the allowed ones.
- **Health-summary tests no longer age out of their own window.**
  The fixtures used fixed September dates, which fell outside the
  30-day summary window as the calendar moved, failing two tests for
  no code reason. Fixture dates are now relative to today, with the
  same expected aggregates.

## [0.6.14] - 2026-10-29

### Fixed
- **Exec blocklist: ANSI-C-quoted spellings can no longer wipe `/`
  or a home directory.** The shell decodes `$'...'` escapes before
  acting, so `rm -rf $'/home'` is `rm -rf /home`, `$'\x2fhome'`
  (hex escape) and `$'\057home'` (octal escape) spell the same path,
  `/$'home'` and `$'/'home` build it across a quoted segment, and
  `/home/$'..'` resolves to `/` — all of these slipped past the old
  check, which saw only the shlex-mangled tokens (`$/home`,
  `$\x2fhome`, `/$home`) that no normalizer recognizes. The scan now
  decodes unquoted `$'...'` segments (and `$"..."` locale strings)
  on the raw command before tokenizing, re-wrapping each decoded
  segment in single quotes so it stays one word; nested payloads
  written as `bash -c "rm -rf \$'/home'"` are caught too, since the
  scan now accounts for the outer shell stripping `\$` inside double
  quotes (which shlex does not). The download-piped-to-shell pattern
  gets the same treatment: `curl ... | $'sh'` / `| 'sh'` are now
  blocked. Precision is preserved: a quoted non-guarded path
  (`$'/tmp/foo'`), a quoted subdir of a home dir, a quoted relative
  path, a quoted non-shell piped command, and the single-quote
  concatenation lookalike (`bash -c 'rm -rf $'/home''`, which the
  shell reads as the literal word `$/home`) stay allowed. New tests
  pin the blocked spellings and the allowed ones.

## [0.6.13] - 2026-10-28

### Fixed
- **Exec blocklist: brace-sequence, `${HOME}` substring, and
  suffix-removal spellings can no longer wipe `/` or a home
  directory.** The shell expands these before acting, so
  `/hom{e..f}` is `/home`, `/home/hat{c..d}h` includes a home dir,
  `${HOME:0:5}` is `/home` for a `/home/<user>` home,
  `${HOME:0}` is home itself, `${HOME%/*}` removes to `/home`, and
  the space form `${HOME: -11}` (one word in the shell, two tokens
  under `shlex`) substring-expands to home itself — all of these
  slipped past the old check, which only understood comma braces and
  the `<op>word` parameter forms. `_expand_braces` now expands
  `{a..z}` / `{1..10}` sequences (with optional `..step`, zero-step
  meaning step 1, and the shell's zero-padding), `_normalize_path_spelling`
  now expands `${HOME:offset[:length]}` substrings and `${HOME#/%pat}`
  pattern removal, and `_is_dangerous` rejoins tokens while a
  `${...}` group is still open so spaced expansions tokenize as the
  shell sees them. Precision is preserved: `${HOME#*/}` /
  `${HOME:1}` are relative paths, `${HOME%%/*}` expands to empty (no
  argument at all, not `/`), `${HOME%/*}/shared` is a sibling of the
  homes, and brace sequences over non-guarded dirs (`/tmp/{a..c}`)
  stay allowed. New tests pin the blocked spellings and the allowed
  ones.

## [0.6.12] - 2026-10-27

### Fixed
- **Exec blocklist: glob and brace spellings can no longer wipe `/`
  or a home directory.** The shell expands globs and braces before
  acting, so `rm -rf /hom?` is `rm -rf /home`, `/h*` matches
  `/home`, `/home/?*` / `/home/[a-z]*` match every home, and
  `/{,}` / `/home/{,}` brace-expand to `/` / `/home` — all of
  these slipped past the old check, which only understood literal
  paths and bare `*` chains. `_is_root_or_home` now brace-expands
  the token and walks glob segments against the guarded set: a
  pattern matching a guarded dir's name is blocked, a broad glob
  (`*`, `?*`, `[!.]*`) directly under a guarded dir is blocked as
  a wipe of that dir, and a glob chain under a guarded dir stays
  blocked. Precision is preserved: a glob under a named subdir
  (`$HOME/project/*`), a pattern matching no guarded name
  (`/*.pyc`, `$HOME/*.log`), and a named tail under a glob-matched
  parent (`/hom?/shared`, a sibling of the homes) stay allowed.
  `find ... -delete` and nested-shell payloads over these spellings
  are covered through the same check. New tests pin the blocked
  spellings and the allowed ones.

## [0.6.11] - 2026-10-26

### Fixed
- **Exec blocklist: the directory holding the homes, and star chains
  over guarded dirs, can no longer wipe every home at once.**
  `_is_root_or_home` guarded `/` and each account home (plus their
  `/*` forms), but `rm -rf /home` — spelled directly or as
  `$HOME/..` / `~/..` — slipped through, even though deleting the
  container destroys every home inside it (and `~root/..` was already
  blocked, since its parent is `/`). The parent of each home now
  counts as guarded too, as do pure-star chains under a guarded dir:
  `/home/*` (all homes at once), `/home/*/*`, `/*/*`, and
  `$HOME/*/*`. Precision is preserved: a sibling of the homes
  (`$HOME/../shared`) and a star under a named subdir
  (`$HOME/project/*`) stay allowed. New tests pin the blocked
  spellings and the allowed ones; one old precision pin (`~/..//`)
  moved to the blocked set, since it resolves to the home container.
  `find ... -delete` and nested-shell payloads over these paths are
  covered through the same check.

## [0.6.10] - 2026-10-25

### Fixed
- **Exec blocklist: tilde-user and `${HOME<op>word}` spellings can no
  longer bypass the home-directory guard.** The blocklist expanded only
  bare `~` / `$HOME` / `${HOME}`, but the shell expands more spellings
  of the same paths: `~user` resolves to that account's home (so
  `rm -rf ~root` / `rm -rf ~<current-user>` wiped a home directory
  while the checker normalized it to the nonsense path `<home>user`),
  and `${HOME:-word}` / `${HOME-word}` expand to `$HOME` when it is set
  (with `${HOME:=word}` / `${HOME:?word}` yielding `$HOME` too, and
  `${HOME:+word}` yielding `word`). `_normalize_path_spelling` now
  expands tilde-user via `pwd` lookup and all of these parameter
  expansions before comparing, and the protected set is every account's
  home directory, not just the current user's — so `find ~root
  -delete` and nested-shell payloads are caught as well. Near-misses
  stay allowed: unknown usernames (left literal by the shell),
  `${HOME:+/tmp/foo}` (the word, not home), and subdirs of a home dir.
  New regression tests pin both the blocked spellings and the allowed
  ones.

## [0.6.9] - 2026-10-24

### Fixed
- **Failed forced skill reinstalls no longer delete the working skill.**
  `install_skill(..., force=True)` removed the existing skill *before*
  attempting the new install, so any failure (failed git clone, missing
  `SKILL.md`, pin mismatch) left the user with no skill at all. The
  existing install is now moved aside during the reinstall and restored
  unchanged on failure; the backup is cleaned up on success. New
  regression tests pin both the restore path and the success path.
- **Honest scope note version drift.** `README.md` and `docs/index.md`
  said "early-stage software (v0.6.6)" — two releases behind; both now
  read v0.6.9.

## [0.6.8] - 2026-10-23

### Fixed
- **Exec blocklist: dot-segment path spellings can no longer bypass it.**
  The blocklist matched ``rm`` targets against literal spellings of ``/``
  and the home directory, but the shell resolves dot segments before
  acting — so ``rm -rf /./`` and ``rm -rf /../`` (and the same spellings
  behind ``sudo``, nested ``bash -c '...'`` payloads, and ``find`` search
  roots) slipped straight through while doing exactly what ``rm -rf /``
  does. ``_is_root_or_home`` now normalizes each target the way the shell
  resolves it (``~``/``$HOME``/``${HOME}`` expanded, ``//``/``/./``/``/../``
  collapsed via POSIX normalization) before comparing, so the obfuscated
  spellings are caught too — without flagging near-misses like
  ``rm -rf $HOME/../shared`` (the parent of home, not home). New
  regression tests pin both the blocked spellings and the allowed ones.

## [0.6.7] - 2026-10-22

### Fixed
- **Browser tools are now thread-affine.** `_run_tool_guarded` ran every
  tool call on a fresh worker thread, but the persistent `BrowserSession`
  drives Playwright's sync API, which must be used from the thread that
  created it — so browser calls could fail or deadlock when a new tool
  call landed on a different thread than the one that started Chromium.
  `Tool` gained a `thread_affinity` flag; all browser tools set it, and
  the agent loop routes those calls through a dedicated per-tool worker
  thread instead of a fresh thread per call.
- **MCP SSE transport rejects cross-origin endpoints.** The transport
  took its POST endpoint from the server's `endpoint` event via
  `urljoin` with no origin check, so a compromised MCP server could
  redirect all JSON-RPC traffic (tool names, arguments, results) to an
  arbitrary host. The announced endpoint must now share scheme, host,
  and port with the SSE stream URL; a mismatch fails closed with
  `MCPError`.
- **Context compaction summary is no longer `role: "user"`.** Phase-2
  budget compaction inserted a summary of *untrusted tool output* as a
  user message — a prompt-injection foothold, since the model treats
  user-role content as instructions. The summary is now `role: "system"`
  and explicitly labeled as compacted tool output, never new user
  instructions.

### Verified and refuted (Gemini Argon audit claims checked in source)
- Skill manifest "bypass": refuted — `_verify_user_skill` is fail-closed
  (unreadable/invalid/non-object manifest or missing `content_sha256`
  refuses the load) and runs on every user-skill load.
- Dashboard token issue: refuted — per-launch random token, localhost-only
  bind, token-gated middleware with constant-time comparison, never
  logged, printed exactly once at startup.
- Missing dependency floors: refuted — every runtime dependency in
  `pyproject.toml` carries a `>=` floor.
- Approval cancellation/skip: refuted — approvals fail closed: timeout
  denies, unknown run returns 404, `action_id` mismatch returns 400; no
  cancel-to-allow path exists.

## [0.6.6] - 2026-10-22

### Fixed
- **Critical: `agentkai run` works again on a fresh install.** Releases
  through 0.6.5 declared `litellm>=1.60` with no upper bound and never
  declared `mcp`, but LiteLLM's tool-calling path imports `mcp.types`
  at call time — so a clean `pip install agentkai` produced an
  install where every run died with "all models failed ... No module
  named 'mcp'". `mcp>=2.2,<3` is now a declared dependency (matching
  LiteLLM's own requirement for that code path) and LiteLLM is capped
  at `<2.0`. `agentkai doctor` gained a `litellm` check that probes
  exactly these imports, so a partial install is diagnosable up front
  instead of at first run. New `scripts/smoke_install.py` installs the
  built wheel into a clean venv and proves the run path reaches the
  model stage — the class of check that would have caught this.
- **Fallback-chain errors tell the truth.** When every model in a chain
  failed, only the LAST provider's error was surfaced — a bad Anthropic
  key on the primary showed up as "OpenAI credentials missing" from the
  tail of the chain. The error now lists each model's own failure in
  chain order (primary first), each collapsed to one line.
- **`exec` blocklist hardening (still a blocklist, not a sandbox).**
  The destructive-command scan now matches `rm` by basename (`/bin/rm
  -rf /` slipped past), treats `$HOME`/`${HOME}` like `~`, recurses
  into nested `sh -c '...'` / `eval` payloads, and blocks
  `find / -delete` and download-piped-to-shell one-liners
  (`curl ... | sh`). Docs and the tool description now state plainly
  that the command itself is not sandboxed, the permission gate is the
  real protection, and a container/VM is the right home for untrusted
  or unattended use. Regression tests cover every named bypass plus
  near-miss commands that must stay allowed (`rm -rf ./build`,
  `curl ... | sha256sum`).
- **Scheduler refuses garbage schedules at add time.** `Scheduler.add`
  never validated, and the CLI path didn't either — a job with schedule
  `"not a cron"` was happily stored and could never fire. `add()` now
  validates cron and `@at:` schedules (the dashboard API already did),
  and the CLI reports a clean `bad schedule ...` error with exit 2.
- **Docs caught up with the code.** README and the docs index still
  called the software "v0.3.0"; both now say v0.6.6, and the doctor /
  scheduler / models / tools pages describe the checks, validation,
  error format, and exec safety model as they actually are.

## [0.6.5] - 2026-10-21

### Fixed
- **Security: `transcribe_audio` input files are now confined to the
  agent workspace.** The tool accepted an unconstrained `audio_path`,
  so a model could point it at any audio file on the host (e.g. another
  application's recordings) and have the transcript fed back to it. Input
  paths are now confined exactly like the file/shell and media tools:
  relative paths resolve against `<home>/workspace`, absolute paths must
  already live inside it, and `..` traversal or symlink escapes are
  refused with a clear error (surfaced as `ERROR: ...` by the tool).
  The gateway hook `preprocess_voice_note` is unchanged: channels
  download voice notes themselves and call it on the downloaded file.
  Eight new tests in `tests/test_voice.py` cover absolute-path,
  traversal, tilde, and symlink escapes, inside-workspace acceptance
  (absolute and relative), and missing-file rejection.

## [0.6.4] - 2026-10-20

### Fixed
- **Security: `speak_text` output paths are now confined to the agent's
  voice directory.** The low-risk `speak_text` tool accepted an
  unconstrained `out_path`, so a model could point it at any
  process-writable file (e.g. `~/.bashrc`) and have it overwritten with
  synthesized audio bytes. Output paths are now confined exactly like
  the media tools: relative paths resolve against `<home>/voice`,
  absolute paths must already live inside it, and `..` traversal or
  symlink escapes are refused with a clear error (surfaced as
  `ERROR: ...` by the tool). The default output location is unchanged
  (`<home>/voice/tts-<stamp>-<id>.wav`). Seven new tests in
  `tests/test_voice.py` cover absolute-path, traversal, tilde, and
  symlink escapes plus inside-voice-dir acceptance and the default path.

## [0.6.3] - 2026-10-17

### Fixed
- **Security: `edit_image` input files are now confined to the agent
  workspace.** The `image` and `mask` arguments were resolved against the
  raw filesystem, so a model could point the tool at an arbitrary file
  (e.g. `~/.ssh/id_rsa`, `/etc/passwd`) and have its bytes exfiltrated to
  the remote image-editing provider. Input paths are now confined exactly
  like the file/shell tools: relative paths resolve against
  `home/workspace`, absolute paths must already live inside it, and `..`
  traversal or symlink escapes are refused with a clear error. Six new
  tests in `tests/test_media.py` cover absolute-path, traversal, symlink,
  and mask escapes plus inside-workspace acceptance.

## [0.6.2] - 2026-10-16

### Fixed
- **Permission gate: the in-memory audit log no longer grows without
  bound.** `PermissionGate._audit` appended one entry per tool decision
  for the whole process lifetime — and gateway agents (plus their gates)
  live as long as the gateway runs, so a long-lived gateway leaked memory
  on every tool call (verified: 50,000 decisions → 50,000 in-memory
  entries). The in-memory `audit_log()` now keeps the most recent
  `AUDIT_CAP = 2000` decisions (oldest-first eviction, same window as the
  WhatsApp bridge's seen-id cache); when `audit_path` is configured, the
  JSONL file remains the durable, complete record of every decision. Two
  new tests in `tests/test_core.py` verify the bound/eviction and that the
  JSONL file still records everything.

## [0.6.1] - 2026-10-15

### Fixed
- **WhatsApp bridge: the seen-message-id dedup cache no longer grows
  without bound.** `WhatsAppBridge._seen` collected every sidecar event id
  it ever dispatched, so a gateway left running for weeks would keep the
  full history in memory forever. The cache is now capped at
  `SEEN_CAP = 5000` ids with oldest-first eviction. Eviction is safe
  because the sidecar only returns events at or after the `since`
  watermark, so a re-sent evicted id simply gets re-dispatched — the
  correct fallback. A new test in `tests/test_channels.py` verifies the
  bound, oldest-first eviction, and that within-window dedup still works.

## [0.6.0] - 2026-10-14

### Added
- **Browser request gate: the non-public-host SSRF boundary now applies
  to every request Chromium makes, not just the initial navigation.**
  0.5.6 closed the navigation-time gap and documented the remaining
  limitation honestly — redirect hops, subresources, XHR/fetch, and
  websockets fired by a loaded page were followed by Chromium itself with
  no re-validation, so a prompt-injected page could have steered the
  browser at `http://169.254.169.254/latest/meta-data/`, `127.0.0.1`, or
  `192.168.x.x` and read the response into the page (and into the
  agent's context). `BrowserSession` now registers a context-wide
  Playwright route handler (`**/*`, covering all tabs including ones
  opened later) that enforces the same `_assert_public_host()` boundary
  as `fetch_url` hop-by-hop: requests to non-public or unresolvable
  hosts are aborted, as are `file://` requests (a page can never read
  the local disk, even via iframe/subresource). Harmless schemes
  (`data:`, `blob:`, `about:`, `chrome:`, ...) pass through untouched,
  and the handler fails closed — an unexpected error aborts the
  request rather than letting it through. Eleven new tests in
  `tests/test_browser.py` cover registration, the public-host allow
  path (http/https and wss), and aborts for link-local metadata IP,
  loopback, private, and unresolvable hosts, `file://` URLs, ws-to-loopback,
  harmless schemes, and the fail-closed path. Playwright's route handler
  fires per redirect hop, so this supersedes the 0.5.6 known-limitation
  note.

## [0.5.6] - 2026-10-13

### Fixed
- **Browser navigation now refuses non-public hosts (SSRF gap closed).**
  `fetch_url` has long refused hosts that resolve to loopback, private,
  link-local, or otherwise non-public addresses, but the real-Chromium
  browser tool's URL validation only checked the scheme and rejected
  credentials-in-URL — so `browser_goto http://169.254.169.254/...`
  (the cloud metadata endpoint), `http://127.0.0.1:8501/`, or
  `http://192.168.1.10/...` loaded happily (verified with a repro:
  all three passed validation while `fetch_url` refused them). A
  prompt-injected page could have steered the browser at internal
  services or metadata URLs and the response would have landed in the
  agent context. The non-public-host check is now extracted from
  `tools._validate_url` into a shared `_assert_public_host()` helper and
  enforced by `browser._validate_url`, so `browser_goto` (and `new_tab`
  with a URL, which routes through the same gate) refuses unresolvable
  hosts and every non-public address class with the same messages as
  `fetch_url`. Six new tests in `tests/test_browser.py` cover private,
  loopback, and link-local (metadata IP) refusals, unresolvable hosts,
  and the public-host allow path; the suite's DNS is now fully mocked
  so browser navigation tests never touch real DNS. Known limitation,
  unchanged: redirects *within* an already-loaded page are followed by
  Chromium itself and are not re-validated hop-by-hop the way
  `fetch_url` does.

## [0.5.5] - 2026-10-12

### Fixed
- **`--pin` on skill installs now actually checks out the pinned commit.**
  The 0.5.2 supply-chain hardening added `--pin`/`pin` to pin a remote
  skill install to a commit SHA, but the implementation only compared
  `git clone --depth 1`'s HEAD against the pin afterwards and never
  checked the pin out — so pinning to any non-HEAD commit always failed
  with "pin mismatch" (verified with a repro against a real 3-commit
  git repo), and the feature's whole point (install the exact commit
  you reviewed) was silently broken. `install_skill()` now fetches the
  pinned commit and `git checkout --detach`s it before recording
  `commit_sha` in the manifest; the pin must be a full 40-hex SHA
  (required for fetch-by-SHA, and the strict shape also rules out
  option injection through the pin value), and an unfetchable commit
  fails the install with the half-cloned directory cleaned up, as
  before. Four new tests in `tests/test_skills.py` cover pinning to an
  older commit (checked-out tree, manifest SHA, and clean load),
  pinning to HEAD, invalid pin formats, and unfetchable commits.

## [0.5.4] - 2026-10-11

### Fixed
- **Media `out_path` can no longer escape the media directory.** The
  `generate_image`, `generate_video`, and `edit_image` tools joined a
  relative `out_path` to `~/.agentkai/media/` but never checked the
  result, so a path like `../../pwned.png` wrote the generated file
  *outside* the media dir (verified with a repro: a stub provider wrote
  three files outside the dir). The traversal guard in `generate_image`
  was dead code — after joining, the path was always absolute, so the
  check could never fire — and the other two functions had no guard at
  all, quietly bypassing the filesystem sandbox the file/shell tools
  enforce. All three now resolve the path through one helper that
  collapses `..` segments and symlinks and refuses anything landing
  outside the media dir; relative subdirectories (e.g.
  `campaigns/hero.png`) still work and get their parents created, and
  absolute paths are accepted only inside the media dir. Seven new tests
  in `tests/test_media.py` cover `../` traversal, absolute-path escape,
  symlink smuggling, and the legitimate cases.

## [0.5.3] - 2026-10-10

### Fixed
- **Skill manifest verification now fails closed.** The 0.5.2 integrity
  check silently skipped verification whenever an installed user skill's
  `manifest.json` was unreadable, invalid JSON, or missing its
  `content_sha256` — so corrupting the manifest switched the drift
  check off and let tampered `tools.py` code execute (verified with a
  repro: a marker-dropping `tools.py` ran despite a destroyed
  manifest). `SkillLoader.load()` now refuses such skills with a
  `SkillError` before any skill code runs, and `agentkai skills list`
  flags the broken manifest instead of showing the skill as healthy.
  Skills with no manifest at all (manually copied directories) keep
  loading as before. Note: skills installed by agentkai ≤ 0.5.1 carry
  a manifest without an integrity hash and must be reinstalled once
  (`agentkai skills install <source> --force`) to stamp one. Five new
  tests in `tests/test_skills.py` cover the corrupt, hash-less, and
  non-object manifest refusals (tampered code never executes), the
  manifest-less manual-copy path, and the `skills list` flagging.

## [0.5.2] - 2026-10-09

### Fixed
- **Skill installer supply-chain hardening.** Installing a third-party
  skill previously cloned any git URL with no commit pin or integrity
  hash, and the skill's `tools.py` then executed unsandboxed inside the
  agentkai process on load — so a tampered or swapped repo could run
  arbitrary code. Installs now record `commit_sha` (git installs) and a
  `content_sha256` (SHA-256 over sorted relative paths + file bytes,
  excluding `manifest.json`) in `manifest.json`; `SkillLoader.load()`
  recomputes the hash for `source == "user"` skills and raises
  `SkillError` on drift *before* `tools.py` executes. Remote/git
  installs additionally require explicit trust (`install_skill(...,
  trust_remote=True)`, CLI `--trust-remote`) with the resolved URL
  shown, and support `--pin <commit>` to pin a clone to a commit.
  Local-directory installs are unchanged; bundled skills are
  unaffected. Skills without a manifest (manually copied dirs) keep
  loading as before. No sandbox is introduced — this closes the
  silent-tamper hole, not the trust decision itself. Four new tests in
  `tests/test_skills.py` cover the recorded hash, drift refusal
  (tampered module-level code never executes), the trust gate, and pin
  mismatch cleanup.

## [0.5.1] - 2026-10-08

### Fixed
- The `exec` tool now kills the whole process group when a command times
  out, as its own `start_new_session` comment always intended.
  Previously `subprocess.run` killed only the shell itself, so anything
  the command had backgrounded (e.g. `sleep 60 & wait`) silently
  survived the timeout and kept running on the user's machine. The
  timeout path now SIGKILLs the process group and reaps it, returning
  the same `{exit_code: -1, "ERROR: timed out …"}` result as before.
  Regression test in `tests/test_tools.py` backgrounds a child, records
  its PID, and asserts it is gone after the timeout.

## [0.5.0] - 2026-10-07

### Added
- `agentkai runs list` / `agentkai runs show RUN_ID`: inspect past runs
  from the terminal, without opening the dashboard. `list` shows
  newest-first run summaries (status, model, tools used) with `--limit`
  and `--json`; `show` replays one run's `events.jsonl` in order
  (run start, LLM messages, tool calls/results, approvals, run end),
  also with `--json`. Both honor `$AGENTKAI_HOME` like the rest of the
  CLI. Until now the event log was only reachable through the dashboard
  API or by reading the JSONL files by hand, even though
  `events.list_runs`/`summarize`/`replay` have been public API since
  0.1.0. Six new tests in `tests/test_runs_cli.py` seed real event logs
  and cover empty state, ordering, `--limit`, both `--json` modes, and
  the unknown-run error (exit 1).

## [0.4.1] - 2026-10-06

### Fixed
- `LLMClient.generate` now retries the **whole** fallback chain, not just
  the first fallback. Previously the retry loop bailed out after the first
  fallback failed (`attempt == 0` only), so a request could raise
  "all models failed" without ever trying the remaining models in the
  chain — contradicting the documented fallback behavior in
  `docs/models.md`. The final error now also names every model that was
  actually tried. Three regression tests in `tests/test_core.py` cover the
  full-chain retry, the exhausted-chain error, and the no-fallback fast
  path.

## [0.4.0] - 2026-10-05

### Added
- `agentkai doctor`: read-only environment diagnostics. Checks the agent
  home, `config.yaml` (fails on unparseable YAML — the config loader
  itself silently ignores it), provider API-key status for every model
  alias (warns when the default model's key is missing), the scheduler
  SQLite database (job counts plus failures in the last 24h; fails on a
  corrupt/unreadable DB), the memory tree, the built-in tool registry
  (fails on unknown risk levels), image media providers (OpenAI key,
  local Stable Diffusion server, or an honest warning), and the bundled
  dashboard static assets (fails on missing `index.html`, which would
  mean broken packaging). Prints `[OK]`/`[WARN]`/`[FAIL]` per check,
  exits 1 on any failure; `--json` for a machine-readable report.
  13 new tests in `tests/test_doctor.py`; README CLI table,
  `docs/quickstart.md`, and `docs/troubleshooting.md` document it.

## [0.3.0] - 2026-10-04

### Added
- `PUT /api/memory/{name}` (closes the API.md roadmap item): edit any
  memory file from the dashboard or API — body `{content}`, same
  root-level name rules as the GET (400 on path traversal), 1 MiB cap.
  The previous version is kept as a `<name>.bak` sidecar via atomic
  rename; response is `{name, created, backup, bytes}` (201 on create,
  200 on update). The dashboard Memory page gained an Edit/Save UI that
  surfaces the backup filename.
- `GET /api/tools` (closes the API.md roadmap item): lists the built-in
  tool registry as `{tools: [{name, description, risk}]}` via a new
  `Registry.describe()` accessor (MCP-attached remote tools are per-run
  and intentionally not listed). The dashboard has a matching Tools page
  with per-tool risk pills.
- `Memory.replace(name, text) -> (created, backup)`: atomic replace with
  `.bak` sidecar; backs the PUT endpoint.
- `create_app()` accepts an injectable `Memory` (tests back new
  endpoints with a temp memory root).

### Changed
- `src/agentkai/dashboard/API.md`: memory editing and the tool registry
  moved from "Roadmap" into the documented endpoint contract; roadmap
  is empty.
- `docs/dashboard.md`: corrected the stale "stubbed run simulation"
  note (the chat page drives the real agent loop) and documented the
  new pages.

## [0.2.0] - 2026-10-01

### Added
- Dashboard scheduler job management (the `API.md` roadmap item):
  - `POST /api/scheduler/jobs` — create or update a job (201 on create,
    200 on update). Validates the schedule (5-field cron, or `@at:<ISO>`
    for one-shot jobs) and requires a `prompt` or `command` for
    `cron`/`at` job types, mirroring `agentkai scheduler add`.
  - `DELETE /api/scheduler/jobs/{name}` — remove a job (404 if unknown).
  - `POST /api/scheduler/jobs/{name}/run` — run a job now regardless of
    schedule (404 if unknown, 400 if disabled); outcome is recorded in
    the job's run history.
  - The dashboard Scheduler page got a matching UI: an add-job form plus
    per-row "Run now" / "Delete" actions.
  - `GET /api/scheduler/jobs` now also returns `prompt`, `model_alias`,
    `job_type` and `last_run` for each job.
- `create_app()` accepts an injectable `Scheduler` (tests back new
  endpoints with a temp SQLite store).

### Changed
- `src/agentkai/dashboard/API.md`: scheduler job endpoints moved from
  "Roadmap" into the documented endpoint contract; roadmap now lists
  memory editing and the tool registry.
- `docs/dashboard.md`: notes scheduler job management as shipped in v0.2.0.

## [0.1.0] - 2026-09-29

First public release.

- ReAct agent loop, multi-provider model layer (Claude/Gemini/GPT/Ollama/
  GLM via LiteLLM), safe shell/fs/web tools, MCP client, markdown
  memory, subagents, SQLite scheduler, messaging gateway
  (Telegram/Discord/WebChat/WhatsApp), real Chromium browser tool,
  12 bundled skills, voice STT/TTS, media generation, devices, goals,
  widgets, and a token-secured localhost dashboard.
- 357 tests green (4 skipped); real-Chromium verification 13/13.
