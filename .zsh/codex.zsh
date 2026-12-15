# The shared Codex app server may not inherit the launching block environment.
# Pass per-invocation values through the supported command environment policy.
# The official standalone binary remains the executable owner.
codex() {
    if [[ -n "${REX_BLOCK:-}" && -n "${REX_SERVER:-}" ]]; then
        local block_value server_value
        block_value=$(printf '%s' "$REX_BLOCK" | jq -Rs .) || return
        server_value=$(printf '%s' "$REX_SERVER" | jq -Rs .) || return
        command codex \
            -c "shell_environment_policy.set.REX_BLOCK=$block_value" \
            -c "shell_environment_policy.set.REX_SERVER=$server_value" \
            -c 'tui.terminal_title=[]' \
            "$@"
    else
        command codex "$@"
    fi
}
