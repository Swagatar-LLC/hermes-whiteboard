# Security policy

## Reporting a vulnerability

GitHub private vulnerability reporting is currently disabled for this fork.
Do not publish sensitive reproduction details, credentials, board content, or
exploit payloads in public issues or pull requests. Consult the fork maintainer's
[GitHub organization profile](https://github.com/Swagatar-LLC) and its linked
maintainer profiles for contact instructions; use a private contact method only
if a maintainer explicitly publishes one. No dedicated security email or private
reporting channel is promised here. If none is listed, a public issue may request
a private contact method without disclosing vulnerability details.

Include the affected commit and Hermes host version, a minimal reproduction in a
disposable environment, expected versus actual behavior, impact, and redacted
logs once a private channel has been agreed. Do not test against other users,
live profiles, or third-party services without authorization. Response times and
supported-version guarantees have not been established.

## Guardrails and residual risks

The guardrails branch implements tool-free planning, visible research sessions,
profile-scoped backend boards, bounded inputs and export-root restrictions.
See [ADR 0001](docs/adr/0001-swagatar-guardrails.md) for the implemented design
and verification limits. These changes do not authorize installation or a live trial.

Tier-1 runs request web-only tools on a dedicated hardened profile. The plugin
checks the effective tools before submitting board text and watches for drift;
these checks are not an immutable host grant. Host bypass launches with
`ignore_user_config` or `safe_mode` can skip profile hardening. The plugin never
sends either flag, and regression tests pin their absence.

**The tripwire is a best-effort alarm. A prompt-injected tier-1 run can leak board
text it was given through URLs.** The controls that bound this are what the run
is given (person-origin notes by default, explicit confirmation for other origins,
and prior-stop caps) and web-only tools. They do not make supplied text secret
from those tools. Tool-start events are observational; an interruption may arrive
after a request. Reordered text, short secrets and many encodings pass. The pinned
base64/hex fuzz set does not establish protection against arbitrary encodings.
Search queries are not tripped and reach the search provider. Board text and
results also reach the selected model provider.

Chat sharing is off by default. Enabling it exposes board text to linked chats
with their own tools; origin labels and quoting are prompt guidance, not containment.
Backend routes rely on the host plugin-grant boundary; isolation from other
authenticated callers or enabled plugins is not established. Authenticated settings
callers can widen export roots. Filesystem restrictions do not isolate local malware.

Passing local tests does not establish live Desktop behavior, host delivery of
every progress event, or provider behavior. Live trial acceptance remains separate.

## Dependencies and verification scope

The plugin has no third-party runtime dependencies or dependency manifests.
Test tooling and pinned host/CI inputs require deliberate review when updated.
Local unit/static checks do not verify GitHub CI execution.
