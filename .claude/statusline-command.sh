#!/usr/bin/env bash
# Claude Code statusLine — mirrors .config/starship.toml (directory, hostname, git_branch, time)
# Receives JSON on stdin from Claude Code

# Refreshes often, and every process start costs (more under endpoint security), so prefer builtins.

# One jq for everything: the label up to a NUL, then one line per field. agent.name/session_name come
# from this JSON; the SessionStart fallback uses the repo name instead. Claude is the default
# provider, so its labels carry no prefix.
{
    IFS= read -r -d '' label
    IFS= read -r cwd; IFS= read -r model; IFS= read -r remaining
} < <(jq -j '
  (try ((.session_name // "") as $s | (.agent.name // "") as $a |
        if $s != "" and $a != "" then $a + " · " + $s else $a + $s end
        | tostring | split("\u0000") | join("")) catch ""), "\u0000",
  (.cwd // .workspace.current_dir // ""), "\n",
  (.model.display_name // ""), "\n",
  (.context_window.remaining_percentage // ""), "\n"')
while [[ "$label" == *$'\n' ]]; do label=${label%$'\n'}; done

# No name yet: preserve SessionStart's pane-only fallback. Native pane_title
# may change via OSC and is never read back as Claude's identity.
# The helper is Python: start it only for a new name, or when its cache for this block is not older
# than our mark (someone else set the title). The mark holds the cache file's name and our label.
if [[ -n "$label" && -n "${REX_BLOCK:-}" ]] && command -v agent-pane-title >/dev/null 2>&1; then
    root=${XDG_RUNTIME_DIR-$HOME/.cache}
    root=${root:-.}/agent-pane-title
    key=${REX_SERVER:-}_$REX_BLOCK
    mark=$root/${key//[^A-Za-z0-9]/_}.mark
    saved=""
    [[ -r "$mark" ]] && IFS= read -r -d '' saved < "$mark"
    hash=${saved%%$'\n'*}
    if [[ -z "$hash" || "$saved" != "$hash"$'\n'"$label" ]] || [[ -e "$root/$hash" && ! "$mark" -nt "$root/$hash" ]]; then
        if agent-pane-title set "$label" 2>/dev/null; then
            if [[ -z "$hash" ]]; then
                hash=$(printf '%s%s' "${REX_SERVER:-}" "$REX_BLOCK" | { sha256sum || shasum -a 256; } 2>/dev/null)
                hash=${hash%% *}
            fi
            [[ ${#hash} == 64 ]] && printf '%s\n%s' "$hash" "$label" 2>/dev/null > "$mark"
        fi
    fi
fi

git_() { git --no-optional-locks -C "$dir" "$@" 2>/dev/null; }

# Set top and branch from the files under .git. Fails on anything unusual, so that git answers instead.
read_repo() {
    top="" branch=""
    [[ -z "${GIT_DIR+x}${GIT_WORK_TREE+x}${GIT_COMMON_DIR+x}${GIT_CEILING_DIRECTORIES+x}" ]] || return 1
    local d=$dir gitdir common line name ref config="" packed=""
    local worktree_re='[Ww][Oo][Rr][Kk][Tt][Rr][Ee][Ee][[:space:]]*=' bare_re='[Bb][Aa][Rr][Ee][[:space:]]*=[[:space:]]*true'
    while [[ ! -e "$d/.git" ]]; do
        [[ -f "$d/HEAD" && -d "$d/objects" ]] && return 1  # inside a git dir, or a bare repository
        [[ "$d" == / ]] && return 0
        d=${d%/*}
        d=${d:-/}
    done
    if [[ -d "$d/.git" ]]; then
        gitdir=$d/.git
    else  # worktree, submodule or separate git dir
        IFS= read -r line 2>/dev/null < "$d/.git"
        [[ "$line" == "gitdir: "* ]] || return 1
        gitdir=${line#gitdir: }
        gitdir=${gitdir%$'\r'}
        [[ "$gitdir" == /* ]] || gitdir=$d/$gitdir
    fi
    common=$gitdir
    if [[ -f "$gitdir/commondir" ]]; then
        IFS= read -r common < "$gitdir/commondir"
        [[ "$common" == /* ]] || common=$gitdir/$common
    fi
    # -O: leave safe.directory decisions about other users' repositories to git.
    [[ -O "$d" && -O "$d/.git" && -O "$gitdir" && -f "$gitdir/HEAD" && ! -L "$gitdir/HEAD" &&
        -d "$common/objects" && -d "$common/refs" ]] || return 1
    [[ -r "$common/config" ]] && IFS= read -r -d '' config < "$common/config"
    [[ -d "$d/.git" && "$config" =~ $worktree_re ]] && return 1
    [[ "$common" == "$gitdir" && "$config" =~ $bare_re ]] && return 1
    IFS= read -r line 2>/dev/null < "$gitdir/HEAD"
    top=$d
    if [[ "$line" =~ ^[0-9a-f]{40} ]]; then
        branch=$(git_ rev-parse --short HEAD)
        return 0
    fi
    [[ "$line" == "ref: refs/heads/"* ]] || return 1
    name=${line#ref: refs/heads/}
    [[ -n "$name" && "$name" != .invalid ]] || return 1  # .invalid: reftable
    # git prints heads/<name> when another ref has the same short name, and follows symbolic branches.
    for ref in "$common/$name" "$gitdir/$name" "$common/refs/$name" "$common/refs/tags/$name" \
        "$common/refs/remotes/$name" "$common/refs/remotes/$name/HEAD"; do
        [[ -f "$ref" ]] && return 1
    done
    if [[ -f "$common/refs/heads/$name" ]]; then
        IFS= read -r line < "$common/refs/heads/$name"
        [[ "$line" == ref:* ]] && return 1
    fi
    if [[ -f "$common/packed-refs" ]]; then
        packed=$(< "$common/packed-refs")$'\n'
        local LC_ALL=C  # matching a large file as bytes is several times faster
        case "$packed" in
            *" refs/$name"$'\n'* | *" refs/tags/$name"$'\n'* | *" refs/remotes/$name"$'\n'*) return 1 ;;
        esac
    fi
    branch=$name
}

# git -C "" stays where it is, and git reports physical paths: cd -P gives the same without a process.
top="" branch=""
if CDPATH='' cd -P -- "${cwd:-.}" 2>/dev/null; then
    dir=$PWD
    if ! read_repo; then
        top=$(git_ rev-parse --show-toplevel)
        # [git_branch]: symbol + branch (short SHA when detached).
        branch=$(git_ symbolic-ref --quiet --short HEAD || git_ rev-parse --short HEAD)
    fi
fi

# [directory]: ~ for home, rooted at the git repo, at most 3 components with a leading …/
if [[ -n "$top" ]]; then
    path="${top##*/}${cwd#"$top"}"
else
    path="$cwd"
    [[ "$path" == "$HOME" || "$path" == "$HOME"/* ]] && path="~${path#"$HOME"}"
fi
IFS=/ read -ra parts <<< "${path#/}"
if (( ${#parts[@]} > 3 )); then
    path="…/${parts[*]: -3:1}/${parts[*]: -2:1}/${parts[*]: -1}"
fi

# [git_status] is disabled in Starship.
branch_symbol=$'\xef\x90\x98 '  # [git_branch] symbol in .config/starship.toml
bold_cyan=$'\e[1;36m' bold_purple=$'\e[1;35m' bold_yellow=$'\e[1;33m' bold_red=$'\e[1;31m' bold_green=$'\e[1;32m' reset=$'\e[0m'

out=""
# [hostname]: ssh_only
[[ -n "${SSH_CONNECTION:-}" ]] && out+="on ${bold_red}$(hostname -s)${reset} "
[[ -n "$label" ]] && out+="${bold_green}${label}${reset} "
out+="${bold_cyan}${path}${reset}"
[[ -n "$branch" ]] && out+=" on ${bold_purple}${branch_symbol}${branch}${reset}"
[[ -n "$model" ]] && out+="  ${model}"
[[ -n "$remaining" ]] && out+=" ctx left ${remaining}%"
# [time] is Starship's right_format; a status line cannot right-align.
printf -v now '%(%H:%M:%S)T' -1 2>/dev/null || now=$(date +%H:%M:%S)  # bash 3.2 has no %()T
out+="  ${bold_yellow}${now}${reset}"

# The silent mark for the pending list (ctrl+s i); only spawn python when something may be listed.
pending_dir="$HOME/.local/state/public-dotfiles/pending"
pending_files=("$pending_dir"/*.json)
if [[ ( -e "$pending_dir/tally" || -e "${pending_files[0]}" ) && -x "$HOME/.local/bin/agent-pending" ]]; then
  count=$("$HOME/.local/bin/agent-pending" count 2>/dev/null)
  [[ "$count" =~ ^[1-9] ]] && out+=" 待办 ${count}"
fi
printf '%s' "$out"
