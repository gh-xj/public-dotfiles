#!/usr/bin/env bash
# Read-only: the running Rex server must use the Rex.app state dir, or a restart restores nothing.
set -euo pipefail
command -v rex >/dev/null || { printf 'rex-state: skip (rex not installed)\n'; exit 0; }
want="$HOME/Library/Application Support/rex"
pid="$(REX_AUTOSTART=false rex server status 2>/dev/null | sed -n 's/^pid: //p')" || true
[ -n "$pid" ] || { printf 'rex-state: skip (no running server)\n'; exit 0; }
# `rex server status` prints a client-side log path; the open snapshot file is the server's truth.
db="$(lsof -p "$pid" -Fn 2>/dev/null | sed -n 's/^n//p' | grep '/snapshot/snapshot\.db$' | head -1)"
[ -n "$db" ] || { printf 'rex-state: FAIL server %s has no snapshot.db open (restore disabled?)\n' "$pid" >&2; exit 1; }
have="${db%/servers/*}"
status=0
if [ "$have" != "$want" ]; then
  printf 'rex-state: FAIL server state dir is %s, expected %s (a restart would not restore sessions)\n' "$have" "$want" >&2
  status=1
fi
stale="$(find "$HOME/.local/state/rex/servers" -path '*/snapshot/snapshot.db' -mtime -7 2>/dev/null | head -1)"
if [ -n "$stale" ] && [ "$have" = "$want" ]; then
  printf 'rex-state: WARN recent snapshot also under ~/.local/state/rex (a shell-started server?); see REX_AUTOSTART in .zshenv\n' >&2
fi
[ "$status" -ne 0 ] || printf 'rex-state: ok (%s)\n' "$have"
exit "$status"
