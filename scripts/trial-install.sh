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
# to rehearse. --dry-run prints every command without running it.
set -euo pipefail

PROFILE=whiteboard-trial
REPO=Swagatar-LLC/hermes-whiteboard
PLUGIN_SHA=2df984611c7dba722484e788744a12694c7e794d
PLUGIN_JS_SHA256=c36c50d75dcf2982ec004e7e70a7cd01f52f65d0aa363e32dbe6241be3a6f1bc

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

# Fresh profile: no --clone, so no MCP servers, skills, SOUL or channels are copied.
# Model logins stay shared read-only with the default profile.
run hermes profile create "$PROFILE" --no-alias --no-skills \
  --description "Whiteboard trial: web-only agent runs, no MCP servers"
if [ "$DRY" = 0 ] && [ ! -d "$PDIR" ]; then
  echo "Hermes did not create the profile at $PDIR; stopping." >&2
  exit 1
fi

H=(hermes -p "$PROFILE")
# ADR 0001 tier 1: exactly the web toolset. Off: Desktop's project/catalog fold-ins and
# this plugin's own whiteboard_* tools, which the plugin would otherwise add to its agents.
run "${H[@]}" config set platform_toolsets.cli '[web]'
run "${H[@]}" config set agent.disabled_toolsets '[project, catalog, whiteboard]'
# No deferred-tool bridge (tool_search/tool_describe/tool_call).
run "${H[@]}" config set tools.tool_search.enabled off
run "${H[@]}" config set mcp_servers '{}'
# The tripwire needs tool.start events; the plugin refuses runs without them.
run "${H[@]}" config set display.tool_progress all --force
# Board runs use this same restricted profile.
run "${H[@]}" config set plugins.entries.whiteboard.settings.agentProfile "$PROFILE"

run "${H[@]}" plugins install "$REPO" --ref "$PLUGIN_SHA" --enable

if [ "$DRY" = 0 ]; then
  js="$PDIR/plugins/whiteboard/desktop/plugin.js"
  got=$(shasum -a 256 "$js" | cut -d' ' -f1)
  if [ "$got" != "$PLUGIN_JS_SHA256" ]; then
    echo "plugin.js hash mismatch: $got (expected $PLUGIN_JS_SHA256). Run trial-uninstall.sh." >&2
    exit 1
  fi
  echo "plugin.js sha256 verified: $got"
fi
run "${H[@]}" plugins list --plain --no-bundled
echo "Installed. In Desktop, switch to profile $PROFILE and open Whiteboard."
