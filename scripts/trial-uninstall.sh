#!/usr/bin/env bash
# Remove the Whiteboard trial profile created by scripts/trial-install.sh.
#
#   scripts/trial-uninstall.sh [--dry-run]
#
# Backs up the profile's whiteboard data (boards, links, inbox) to
# <root>/backups/whiteboard-trial-<timestamp>.tar.gz, removes the plugin, then deletes
# the profile. It does not touch a custom board store or export roots outside the
# profile; it prints them so you can remove them by hand.
#
# HERMES_HOME selects the Hermes root (default ~/.hermes). --dry-run prints commands only.
set -euo pipefail

PROFILE=whiteboard-trial
DRY=0
case "${1:-}" in
  --dry-run) DRY=1 ;;
  "") ;;
  *) echo "usage: $0 [--dry-run]" >&2; exit 2 ;;
esac

ROOT="${HERMES_HOME:-$HOME/.hermes}"
PDIR="$ROOT/profiles/$PROFILE"
# See trial-install.sh: a home nested inside ~/.hermes resolves to the live root.
case "$ROOT/" in
  "$HOME/.hermes/") ;;
  "$HOME/.hermes/"*) echo "HERMES_HOME inside ~/.hermes resolves to the live root; use a root outside it." >&2; exit 1 ;;
esac

run() {
  printf '+ %s\n' "$*"
  if [ "$DRY" = 0 ]; then "$@"; fi
}

command -v hermes >/dev/null || { echo "hermes is not on PATH" >&2; exit 1; }
if [ ! -d "$PDIR" ]; then
  echo "No profile $PROFILE at $PDIR; nothing to remove."
  exit 0
fi

echo "Custom locations outside the profile (not removed):"
awk '/boardStore:|exportRoots:/ {p=1; print; next} p && /^ *- / {print; next} {p=0}' "$PDIR/config.yaml" | grep . || echo "  none"

DATA="$PDIR/plugin-data/whiteboard"
if [ -d "$DATA" ]; then
  umask 077  # boards are private; keep the backup 0600 like the store
  mkdir -p "$ROOT/backups"
  run tar -czf "$ROOT/backups/$PROFILE-$(date +%Y%m%d-%H%M%S).tar.gz" -C "$PDIR/plugin-data" whiteboard
fi

run hermes -p "$PROFILE" plugins remove whiteboard
run hermes profile delete "$PROFILE" --yes
echo "Removed $PROFILE with its config, sessions and memories. Board backups stay in $ROOT/backups."
