#!/usr/bin/env bash
# Install the Swagatar Whiteboard trial into a dedicated, web-only Hermes profile.
#
#   scripts/trial-install.sh [--dry-run]
#
# Creates profile `whiteboard-trial` (fresh config: no MCP servers, no cloned skills or
# channels), restricts its agent toolsets to `web` (web_search, web_extract) per ADR 0001,
# installs this plugin at the frozen commit into that profile and enables it. Board runs
# use the same profile (settings.agentProfile). Nothing outside that profile is changed,
# except that a running host gateway starts serving the new profile.
#
# HERMES_HOME selects the Hermes root (default ~/.hermes); set it to a scratch directory
# to rehearse. --dry-run probes host policy, then prints commands without writes.
# HERMES_PYTHON must select the host's Python (default: python on PATH).
set -euo pipefail

PROFILE=whiteboard-trial
REPO=Swagatar-LLC/hermes-whiteboard
PLUGIN_SHA=be19534cd9967ba438035da6fbf2a4293a5e8676
PLUGIN_JS_SHA256=3d1dfd4f7d83786efa996b0979154befb31d19edf6c4ec71f2365d1ac5f3d60d

DRY=0
case "${1:-}" in
  --dry-run) DRY=1 ;;
  "") ;;
  *) echo "usage: $0 [--dry-run]" >&2; exit 2 ;;
esac

ROOT="${HERMES_HOME:-$HOME/.hermes}"
PDIR="$ROOT/profiles/$PROFILE"
# Hermes anchors profiles to ~/.hermes for any home nested inside it, so a rehearsal
# root there would create the profile in the live home.
case "$ROOT/" in
  "$HOME/.hermes/") ;;
  "$HOME/.hermes/"*) echo "HERMES_HOME inside ~/.hermes resolves to the live root; use a root outside it." >&2; exit 1 ;;
esac

run() {
  printf '+ %s\n' "$*"
  if [ "$DRY" = 0 ]; then "$@"; fi
}

command -v hermes >/dev/null || { echo "hermes is not on PATH" >&2; exit 1; }
if [ -e "$PDIR" ]; then
  echo "Profile $PROFILE already exists at $PDIR; run scripts/trial-uninstall.sh first." >&2
  exit 1
fi
echo "Hermes root: $ROOT"
echo "Profile:     $PROFILE"
echo "Plugin:      $REPO@$PLUGIN_SHA"

# Resolve aliases/aggregates, then prove every pick stays web-only before any write.
POLICY_SCRIPT="$(cd "$(dirname "$0")" && pwd)/trial-tool-policy.py"
PYTHON="${HERMES_PYTHON:-python}"
POLICY_HOME=$(mktemp -d "${TMPDIR:?TMPDIR must select managed scratch}/whiteboard-policy.XXXXXX")
trap 'rm -rf "$POLICY_HOME"' EXIT
DISABLED=$(HOME="$POLICY_HOME" HERMES_HOME="$POLICY_HOME/.hermes" "$PYTHON" "$POLICY_SCRIPT")

# Fresh profile: no --clone, so no MCP servers, skills, SOUL or channels are copied.
# Model logins stay shared read-only with the default profile.
run hermes profile create "$PROFILE" --no-alias --no-skills \
  --description "Whiteboard trial: web-only agent runs, no MCP servers"
if [ "$DRY" = 0 ] && [ ! -d "$PDIR" ]; then
  echo "Hermes did not create the profile at $PDIR; stopping." >&2
  exit 1
fi

H=(hermes -p "$PROFILE")
# ADR 0001 tier 1: exactly web, with disjoint toolsets subtracted even from aggregates.
run "${H[@]}" config set platform_toolsets.cli '[web]'
run "${H[@]}" config set agent.disabled_toolsets "$DISABLED"
# No deferred-tool bridge (tool_search/tool_describe/tool_call).
run "${H[@]}" config set tools.tool_search.enabled off
run "${H[@]}" config set mcp_servers '{}'
# The tripwire needs tool.start events; the plugin refuses runs without them.
run "${H[@]}" config set display.tool_progress all --force
# Board runs use this same restricted profile.
run "${H[@]}" config set plugins.entries.whiteboard.settings.agentProfile "$PROFILE"

if [ "$DRY" = 0 ]; then
  HERMES_HOME="$PDIR" "$PYTHON" "$POLICY_SCRIPT" "$PDIR/config.yaml" >/dev/null
fi

run "${H[@]}" plugins install "$REPO" --ref "$PLUGIN_SHA" --no-enable

# Register the installed plugin only in the probe process before enabling Desktop use.
if [ "$DRY" = 0 ]; then
  DISABLED=$(HERMES_HOME="$PDIR" WHITEBOARD_TRIAL_DISCOVER=1 "$PYTHON" "$POLICY_SCRIPT")
fi
run "${H[@]}" config set agent.disabled_toolsets "$DISABLED"
if [ "$DRY" = 0 ]; then
  HERMES_HOME="$PDIR" WHITEBOARD_TRIAL_DISCOVER=1 "$PYTHON" "$POLICY_SCRIPT" "$PDIR/config.yaml" >/dev/null
fi

if [ "$DRY" = 0 ]; then
  js="$PDIR/plugins/whiteboard/desktop/plugin.js"
  got=$(shasum -a 256 "$js" | cut -d' ' -f1)
  if [ "$got" != "$PLUGIN_JS_SHA256" ]; then
    echo "plugin.js hash mismatch: $got (expected $PLUGIN_JS_SHA256). Run trial-uninstall.sh." >&2
    exit 1
  fi
  echo "plugin.js sha256 verified: $got"
fi
run "${H[@]}" plugins enable whiteboard
run "${H[@]}" plugins list --plain --no-bundled
echo "Installed. In Desktop, switch to profile $PROFILE and open Whiteboard."
