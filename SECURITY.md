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

## Inherited trust boundaries — not fixed by fork hygiene

1. **Sessions/tools:** upstream creates hidden sessions inheriting the selected profile's full tools; prompt restraint and automatic approval denial are not a security boundary or an enforced tool allowlist.
2. **Renderer/storage:** canonical boards live in Desktop renderer storage across profiles, not in a profile/project isolation boundary; per-profile backend mirrors and link/follow state are separate data copies.
3. **Host/backend:** backend routes rely on the host plugin-grant boundary; this policy does not establish that other enabled plugins cannot obtain or misuse that grant.
4. **Model providers:** board text, surrounding context, and results can cross to the selected Hermes model provider; tool-enabled research can also cross to web services, under the host/profile configuration.
5. **Writes/untrusted inputs:** exports and backend writes cross into the filesystem or Kanban; a save dialog is not backend authorization, and notes, imported/pinned data, chat content, and web/model results are untrusted inputs that may carry prompt injection.

Hidden-session accumulation, unrestricted inherited tools, non-profile-scoped
boards, broad Markdown/CSV export paths, and unbounded board PUT inputs remain
outstanding review/fix work. Passing tests is not proof of containment. This fork
hygiene change does not authorize installation or a live trial.

## Dependencies and verification scope

There are no dependency manifests or third-party runtime dependencies in the
plugin. No Dependabot configuration is added for now; reconsider it when managed
dependencies are introduced. CI's exact `pytest==9.0.2` requirement is test tooling,
not a runtime dependency. Pinned GitHub Actions and the pinned host icon-registry
source are CI inputs requiring deliberate review when updated. Local unit/static
checks do not verify live host grants, provider behavior, or GitHub CI execution.
