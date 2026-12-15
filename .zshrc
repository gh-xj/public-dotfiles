# System interactive startup can prepend Nix paths after .zshenv/.zprofile.
if [[ -n "${PUBLIC_DOTFILES_STARTUP_PATH:-}" ]]; then
    export PATH="$PUBLIC_DOTFILES_STARTUP_PATH"
fi
unset PUBLIC_DOTFILES_STARTUP_PATH

typeset -g _XJ_ZSHRC_FILE="${${(%):-%x}:A}"
typeset -g _XJ_ZSH_MODULE_DIR="${_XJ_ZSHRC_FILE:h}/.zsh"

# Ghostty shell integration also loads in nested shells (tmux, etc.) so
# command-finish notifications still work.
if [[ -n "${GHOSTTY_RESOURCES_DIR:-}" && -r "${GHOSTTY_RESOURCES_DIR}/shell-integration/zsh/ghostty-integration" ]]; then
    source "${GHOSTTY_RESOURCES_DIR}/shell-integration/zsh/ghostty-integration"
fi

# Aliases and the tmux wrapper are always available, including in ZSH_MINIMAL.
alias ..='cd ..'
alias -- -='cd -'
# eza 0.23 can block on a non-tty stdin even without --stdin. Agent background
# shells may inherit an open socket, while these aliases never consume stdin.
# Agent CLIs snapshot aliases at session start; restart them after a change.
alias ls='eza --group-directories-first --git --icons </dev/null'
alias tree='eza --tree --level=3 --icons </dev/null'
alias lg='lazygit'
alias k='kubectl'
alias b='nvim .'

source "${_XJ_ZSH_MODULE_DIR}/codex-tmux.zsh"

t() {
    if (( $# == 0 )); then
        tmux attach || tmux
    else
        tmux "$@"
    fi
}

if [[ "${ZSH_MINIMAL:-0}" == 1 ]]; then
    unset _XJ_ZSHRC_FILE _XJ_ZSH_MODULE_DIR
    return 0
fi

source "${_XJ_ZSH_MODULE_DIR}/bootstrap.zsh"

unset _XJ_ZSHRC_FILE _XJ_ZSH_MODULE_DIR
