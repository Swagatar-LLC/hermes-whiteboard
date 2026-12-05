# AGENTS.md

## Layout
- `desktop/plugin.js`: single uncompiled renderer ES module and agent orchestration.
- Root Python modules: plugin registration, chat tools, storage, hooks, exports, Kanban.
- `dashboard/`: dashboard API adapter; `plugin.yaml`: metadata.
- `tests/`: JavaScript behavior/i18n and Python tool/hook checks; `check.mjs`: static plugin checks.

## Renderer authoring rules
Keep `desktop/plugin.js` a single file: relative modules cannot load from its blob URL.
The loader scans comments and strings too: never put the word `import` or `from` immediately before a quoted specifier there.
No JSX syntax; use `jsx()`/`jsxs()`. Only `@hermes/plugin-sdk`, `react`, and `react/jsx-runtime` resolve.
Tailwind is build-time only. Use the existing stylesheet and `var(--ui-*)` or `hsl()` colors, never hex literals.

## Verification
```sh
node check.mjs
node --test tests/*.mjs
python -m pytest tests
```
The static check needs an actual Desktop icon registry: set `HERMES_DESKTOP_SRC` to Desktop's `src` directory. CI checks out a pinned registry without installing the host. CI uses Node 22, Python 3.12 and pytest 9.0.2. Tests use disposable state; mocked tests do not prove live containment.

## Work boundaries
- PRs target `Swagatar-LLC/hermes-whiteboard` main; never push to main or merge without explicit authorization.
- Do not install or enable this plugin in live Hermes or any existing profile. Do not restart gateway/Desktop or message anyone.
- Probes use the managed scratch directory via `TMPDIR`; disposable `HERMES_HOME` there is allowed. Never use an existing profile for tests.
- Keep product changes separate from hygiene, work in the assigned branch/worktree, and preserve other worktrees' changes.
- Use narrow conventional commits. Security tests must fail when their control is removed; prove it.
- Label evidence verified, asserted, or unknown. Hygiene does not establish that inherited security findings are fixed or authorize installation.
