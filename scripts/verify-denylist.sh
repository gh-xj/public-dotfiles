#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

usage() {
  cat <<'USAGE'
Usage: verify-denylist.sh

Scans Git-visible files and the staged index for identifiers from the file
specified in PUBLIC_DENYLIST_FILE. If the variable is unset, the script
prints a skip notice. If it is set, the file must contain active patterns.

The denylist itself is never read into this script's source or committed
here; only its runtime content is scanned against. On a match, only the
offending file is reported -- never the matched line content or which
pattern in the denylist fired -- so this check cannot leak what it forbids.
USAGE
}

if [ "${1:-}" = "--help" ]; then
  usage
  exit 0
fi

if [ -z "${PUBLIC_DENYLIST_FILE+x}" ]; then
  printf 'warning: denylist skipped because PUBLIC_DENYLIST_FILE is unset\n' >&2
  exit 0
fi
denylist_file="$PUBLIC_DENYLIST_FILE"
if [ ! -f "$denylist_file" ] || [ ! -r "$denylist_file" ]; then
  printf 'configured public denylist is missing or unreadable\n' >&2
  exit 1
fi

patterns_file="$(mktemp)"
hits_file="$(mktemp)"
cleanup() {
  rm -f "$patterns_file" "$hits_file"
}
trap cleanup EXIT

grep -vE '^[[:space:]]*(#|$)' "$denylist_file" >"$patterns_file" || true

if [ ! -s "$patterns_file" ]; then
  printf 'configured public denylist has no active patterns\n' >&2
  exit 1
fi

# Keep index and working-tree checks separate because their bytes can differ.
for where in --untracked --cached; do
  rc=0
  git grep "$where" -EIil -f "$patterns_file" -- . >>"$hits_file" 2>/dev/null || rc=$?
  if [ "$rc" -gt 1 ]; then
    printf 'public denylist scan failed\n' >&2
    exit 1
  fi
done

sort -u -o "$hits_file" "$hits_file"

if [ -s "$hits_file" ]; then
  printf 'denylist violation(s) found. Only file names follow.\n' >&2
  cat "$hits_file" >&2
  exit 1
fi

printf 'public denylist scan clean\n'
