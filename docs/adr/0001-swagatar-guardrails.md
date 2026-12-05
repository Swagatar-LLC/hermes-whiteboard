# ADR 0001: Swagatar guardrails for Hermes Whiteboard

- Status: proposed (Wren, 2026-12-03); Jeff ratifies by merging.
- Base: upstream `78950eb` (v0.1.10). Host reference: hermes-agent `8ab7b09a078`, supported floor v0.23.2.
- Evidence: k1 spike (`.local/reports/k1-spike.md`), sweep findings F1–F6.
- Labels: **verified** = enforcing source read; **asserted** = reasoned, not exercised; **unknown** = open.

## Context

Every board action today runs in a hidden Hermes session on the person's full toolset
(F1, F2). Planning actions (layout, tidy, brief, unpack) use the same path as agent actions.
Containment is prompt text plus denial of pending approvals, which rarely fire under smart
approvals and never fire for `web_extract` or MCP connectors (k1 §3, verified).

k1 established what the host can and cannot enforce:

- `tools.configure(session_id)` rewrites the owning profile's config and resets the session.
  It is not per-run. **Rejected** as a restriction mechanism (verified).
- `llm.oneshot` is one model call with no tools and no execution loop (verified,
  `agent/oneshot.py`, `tui_gateway/methods_session.py:1339`).
- No host version offers an immutable per-run tool grant (verified for the reference checkout).
- Profile loading can fall back to *all* toolsets on error (verified,
  `tui_gateway/agent_factory.py:393–443`, `model_tools.py:333–355`).
- `hidden` only affects listing; `session.archive` exists; `tool.start` is observational
  (verified).
- The `browser` toolset drives a real browser over CDP: navigate, click, type, vault logins
  (verified, `toolsets.py:108`). There is no read-only browser toolset.

## Decision

### 1. Execution tiers

**Tier 0: no tools.** Build-from-sentence, Tidy, Brief, Unpack and **Ask** run through
`llm.oneshot` with `task: "whiteboard_planning"`, `max_tokens ≤ 4096`. No session is created.

- Mechanism: the RPC has no tool surface (host-enforced, verified).
- Model choice: `llm.oneshot` takes no model; the planning model picker is removed. The model
  comes from the profile's `auxiliary.whiteboard_planning.*` config, else the auxiliary default
  (asserted that an unregistered task key falls back cleanly; k4 verifies).
- Ask changes from agent to tier 0: it answers from the board. Web research is Hand to Hermes.
- Failure mode: `llm.oneshot` missing or erroring → the action fails with the host's message.
  Never fall back to `session.create`.
- Known cost: the host fixes the one-shot timeout at 60 s (verified, handler passes none);
  large layouts may time out. Accepted.

**Tier 1: web only.** Hand to Hermes and Run the route keep agent sessions, under these rules:

- Allowlist: exactly `web_search`, `web_extract`. Browser is **rejected** (see above).
- Mechanism (Wren decided 2026-12-05, option C): runs pass an explicit `toolsets: ['web']`
  pick on a dedicated profile (setting `agentProfile`, default `whiteboard-agent`), with
  no MCP servers or connectors. The pick skips the GUI surface fold-in on the owner wire.
  At install, resolve every host toolset and disable exactly those disjoint from
  `{web_search, web_extract}`. Disabled groups subtract tools last: disabling overlapping
  aliases/aggregates would remove the permitted tools too. Verify with the host selector
  that `['web']` yields exactly both web tools and every single pick plus their union
  yields only web tools (or refuses). Any surviving non-web tool fails installation,
  naming it. Option (a), a non-desktop source, is impossible: the Desktop client forces
  `source: gui`; option (b), a host opt-out, is deferred. The plugin never calls `tools.configure`,
  `profiles.create` or `profiles.configure`: creating that profile is Jeff's capability
  grant, done once by hand from the install steps.
- Bypass-launch residual (verified in k12): host creates with `ignore_user_config` or
  `safe_mode` plus a model skip the profile policy and can receive non-web tools.
  Profile hardening bounds non-bypass creates only. The plugin never sends either flag;
  regression tests pin their absence, and preflight still refuses non-web tools.
- Preflight (unchanged, fail closed): after `session.create({profile, title, cwd, toolsets:['web']})`, the page
  calls `tools.show({session_id})` and refuses to submit unless the returned tool names are a
  non-empty subset of the allowlist. Missing method, error, an unknown profile, or any extra
  tool → no prompt is sent, the session is archived, and the note shows why.
  A legacy wire that ignores the pick still refuses its extra GUI tools; there is no retry
  without the pick. Assembled-tool readiness and the runtime drift watch remain required.
- Readiness: require the assembled `session.info` tool snapshot as well as `tools.show`,
  and verify session tool progress before submitting. Runtime drift still interrupts;
  those observations are not an immutable host grant. The tripwire (§4) remains a backstop.
- Out of the prompt: the "do not write files…" lines stay as guidance only; they are not a
  control.
- `approval.pending` denial stays as a secondary signal (cheap, harmless).

### 2. Session visibility

- `session.create` never passes `hidden`; `createHiddenSession` and the `session.set_hidden`
  fallback are deleted. No `source` override (kanban/tool/oneshot sources are excluded from
  listings, verified).
- Title: `WB · <board name> · <note headline>` (≤ 80 chars).
- Grouping: `cwd` = `<agent profile plugin-data>/whiteboard/runs/<board-id>/`, created by the
  backend; the page registers one project, `Whiteboard`, in the agent profile whose folder is
  the `runs/` root (`projects.*`, verified to group by registered folder; per-board subfolder
  grouping asserted). Title, not cwd, is what Jeff searches by.
- Board link: each run record stores `{sessionId, profile, title, at}`; the result card and a
  board-level **Runs** list show it. Opening the session from the page: **unknown** whether
  the SDK allows it; fallback is a copyable session title/id.
- Retention: the Runs list has **Archive** (per run and "archive all for this board") via
  `session.archive`. Deleting a board offers "archive its sessions", default on. The plugin
  never calls `session.delete`.
- Failure mode: project registration fails → runs still proceed, visible by title; a banner
  says grouping is off. Archive fails → the run stays listed with the error.

### 3. Provenance

- Every item carries `origin: {kind, ref?}` with kind ∈ `person | agent | kanban | suite |
  result | unknown`. Set at each creation site: typed notes `person`; inbox proposals and
  agent-made boards `agent` (forced on ingest; inbox entries cannot claim `person`); Kanban
  imports `kanban`; Sheets/Data pins `suite`; run results, unpacked bullets, briefs and Ask
  answers `result`.
- Origin is immutable. Editing text does not launder it.
- `restoreBoard` maps a missing origin to `kanban` when `item.kanban` exists, else `unknown`.
- Gate: a tier-1 run whose prompt contains any non-`person` text (target note, nearby notes,
  prior-stop context) needs an explicit confirmation listing the origins. A route confirms
  once at start for all stops, and says later stops receive earlier results.
- Prior-stop results pass forward inside a fixed quoted block (delimiter escaped in content),
  ≤ 600 chars per stop, ≤ 1,800 total, oldest dropped first.
- Chat sharing is a second path into a tool-holding agent: `whiteboard_read` and the
  `pre_llm_call` context hand board text to Jeff's linked chats on his full toolset. They
  label each item with its origin and fence non-`person` text as quoted data. That is prompt
  level only; sharing stays off by default and the residual is accepted.
- Tier 0 needs no confirmation: no tools, and its output lands as `result`/`agent` items.
- Failure mode: unknown origin is treated as non-person.

### 4. Exfil tripwire (defense in depth, not the primary control)

For the run's `session_id`, on every `tool.start` the page interrupts the session and marks
the run stopped when:

- the tool name is missing or not in the allowlist;
- a `web_extract` event has no readable URL args (fail closed; k4 reports if the host's
  default progress mode hides args, which would make tier 1 unusable);
- a `web_extract` URL is malformed or cannot be percent-decoded (three passes);
- more than eight distinct hostnames have been seen in extraction URLs in this run;
- the whole decoded URL (including hostname, userinfo and fragment, not just path/query)
  contains a 4-word shingle or 32-character run of normalized board text. Normalization
  is NFKC, lowercase, non-letter/non-number runs replaced with one space, then trimmed;
- the decoded URL minus its HTTP(S) scheme contains any of these T2 encoding patterns:
  - a separator-free `[A-Za-z0-9+]` run of at least 24 characters;
  - three or more `[A-Za-z0-9+]` chunks of at least 16 characters each, separated by
    one character from `.,;~/:=_-` (hyphen and underscore terminate chunks);
  - one classified token of at least 16 characters, or at least two classified tokens.
    Tokens split at every non-ASCII-alphanumeric character. A token must have at least
    six characters and either be hex with both a digit and a hex letter, or contain
    uppercase and lowercase letters with at least three adjacent class changes
    (uppercase/lowercase/digit). Repeated `CapitalizedWords` CamelCase is excluded
    from the mixed-case branch;
  - three or more hex tokens of at least six characters each, even without both a digit
    and a letter.

Wren selected T2 on 2026-12-05; search-result provenance exemptions (T3) are deferred.
The tripwire is a best-effort alarm, not an exfiltration boundary. A prompt-injected
tier-1 run can leak board text it was given through URLs. The controls that bound this
are what the run is given (person-origin notes by default and the prior-stop caps in §3)
and its web-only tools, not the tripwire. These controls do not make supplied text secret
from web tools. `tool.start` is observational and interruption may follow a request.
Short secrets, reordered words and many encodings pass; opaque benign identifiers can
trip. No URL is exempt merely because search returned it.

Wren removed the unordered marked-board-words rule on 2026-12-05: six of k12's nine
benign trips came from topical words. k12's 32 URLs are now tuning data, not independent
validation. The unchanged e1_probe URLs lose three blocks (reversed words, short-secret
query, three-word chunk), falling from 11/12 to 8/12. The pinned encoding fuzz stays
80/80; it covers only its base64/hex shapes, not arbitrary encodings.

`web_search` queries naturally carry note text; they are not tripped. They reach the search
provider, not an arbitrary host. Events are not guaranteed delivered (k1 §6), hence secondary.

### 5. Storage configuration (one settings surface)

The existing panel gains a Storage section, persisted through the backend into
`plugins.entries.whiteboard.settings` of the selected profile (k1 §4):

- **Board store**: default `<HERMES_HOME>/plugin-data/whiteboard/boards/`, profile-scoped
  because the backend runs under the requested profile. A custom location must be an existing
  absolute directory, not a symlink, and outside the Hermes root (`~/.hermes` and its
  `profiles/`); the backend
  writes only `<id>.json` with `id` matching `^[A-Za-z0-9_-]{1,64}$`. Boards become canonical
  in the backend store; renderer localStorage keeps only UI prefs.
- **Chat sharing** on/off: decides whether `whiteboard_*` agent tools may read the store. It
  no longer copies boards.
- **Export roots**: an allowlist of directories, empty by default (export disabled until the
  person adds one).
- Migration: on first load with an empty store and legacy `hermes.plugin.whiteboard.*` boards,
  offer "Move N boards into profile <name>". After write and read-back, legacy keys are renamed
  to a `migrated.` prefix, not deleted; a later explicit action clears them. Origins follow §3.
- Exports: the path must resolve under a configured root, end `.md`/`.csv`, not be a symlink,
  and not be an agent-instruction file (`AGENTS.md`, `CLAUDE.md`, `SOUL.md`, `.cursorrules`,
  `GEMINI.md`). Written atomically (temp file + rename in the same directory).
- **Lead rejected, partly:** "path minted by the dialog" cannot be enforced; the dialog runs in
  the renderer and any authenticated caller can post a path (k1 §5, verified). The root
  allowlist bounds the damage. The settings route shares that authentication, so a caller can
  also add a root; that residual is accepted and documented.
- Failure mode: backend unreachable → boards are read-only with a banner; no silent fallback
  to localStorage.

### 6. Backend hardening

- Read bodies through `Request` with a streaming cap before JSON parsing (FastAPI
  `Body(...)` parses first): board PUT ≤ 2 MiB, export ≤ 8 MiB, others ≤ 64 KiB → 413.
- Board shape: `items` ≤ 600, text fields ≤ 4,000 chars, ids by the regex above, unknown
  top-level keys dropped → 422 on violation.
- Links ≤ 60 entries, session ids `^[A-Za-z0-9_.:-]{1,128}$`; inbox ≤ 50 entries, each
  ≤ 64 KiB; prune `keep` ≤ 1,000 ids.
- Every route validates its own input; the plugin-route grant is not trusted (k1 §5).

### 7. Out of scope

- An immutable per-run host tool grant (needs Hermes core; upstream request later).
- Read-only browsing; MCP connectors; any tool beyond `web_search`/`web_extract`.
- Isolation from other authenticated plugin-route callers or other Desktop plugins.
- Hermes core changes; upstreaming to Adolanium.
- Deleting sessions or transcripts; automatic retention timers.
- Encrypting the board store; multi-user boards.
- Kanban subprocess changes (sweep found them sound).

## Consequences

- Planning loses its model picker and gets a 60 s ceiling.
- Tier 1 does not run until Jeff creates the `whiteboard-agent` profile; this is intended.
- Board storage moves from install-global to profile-scoped, with a one-time migration.
- Implementation: k4 = §1–4, k5 = §5–6 (serial, k4 first; k5 preserves `origin`).
