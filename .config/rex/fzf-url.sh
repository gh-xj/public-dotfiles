#!/usr/bin/env bash
# Rex port of tmux-fzf-url: pick URLs from a pane's screen + scrollback and open them.
# Opens via `rex open` so the URL lands on the Rex client machine (works over remote hosts too).
# rex open needs Rex.app Settings > General > Remote Control; otherwise fall back to local `open`.
# Usage: fzf-url.sh SOURCE_BLOCK_ID   (run inside a throwaway split by the fzf_url action)
set -uo pipefail
# The split inherits a GUI server's minimal PATH: add the usual tool dirs, then resolve rex once.
export PATH="$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/${USER:-}/bin:/opt/homebrew/bin:/usr/local/bin:$PATH:/usr/bin:/bin:/usr/sbin:/sbin"
REX_BIN="${REX_BIN:-$(command -v rex || echo rex)}"
src="${1:?source block id}"
content="$("$REX_BIN" capture --unwrap -b "$src" 2>/dev/null)"
urls=$(grep -oE '(https?|ftp|file):/?//[-A-Za-z0-9+&@#/%?=~_|!:,.;]*[-A-Za-z0-9+&@#/%=~_|]' <<<"$content")
wwws=$(grep -oE 'www\.[a-zA-Z](-?[a-zA-Z0-9])+\.[a-zA-Z]{2,}(/\S+)*' <<<"$content" | sed 's#^#http://#')
gits=$(grep -oE '(ssh://)?git@\S*' <<<"$content" | sed 's/:/\//g; s#^\(ssh///\)\{0,1\}git@\(.*\)$#https://\2#')
items=$(printf '%s\n' "$urls" "$wwws" "$gits" | grep -v '^$' | awk '!seen[$0]++' | tac)
if [ -z "$items" ]; then echo "no URLs found"; sleep 1; exit 0; fi
printf '%s\n' "$items" | fzf --multi --no-preview --prompt='open url> ' | while read -r u; do "$REX_BIN" open "$u" 2>/dev/null || open "$u"; done
