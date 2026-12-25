# System interactive startup can prepend Nix paths after .zshenv/.zprofile.
if [[ -n "${PUBLIC_DOTFILES_STARTUP_PATH:-}" ]]; then
    export PATH="$PUBLIC_DOTFILES_STARTUP_PATH"
fi
unset PUBLIC_DOTFILES_STARTUP_PATH

typeset -g _XJ_ZSHRC_FILE="${${(%):-%x}:A}"
typeset -g _XJ_ZSH_MODULE_DIR="${_XJ_ZSHRC_FILE:h}/.zsh"

# Ghostty shell integration also loads in nested shells so
# command-finish notifications still work.
if [[ -n "${GHOSTTY_RESOURCES_DIR:-}" && -r "${GHOSTTY_RESOURCES_DIR}/shell-integration/zsh/ghostty-integration" ]]; then
    source "${GHOSTTY_RESOURCES_DIR}/shell-integration/zsh/ghostty-integration"
fi

# Aliases and the codex wrapper are always available, including in ZSH_MINIMAL.
alias ..='cd ..'
alias -- -='cd -'
alias lg='lazygit'
alias k='kubectl'
alias b='nvim .'

source "${_XJ_ZSH_MODULE_DIR}/codex.zsh"

# Agent CLIs snapshot this file from a non-interactive shell: stop here for them.
if [[ "${ZSH_MINIMAL:-0}" == 1 || ! -o interactive ]]; then
    unset _XJ_ZSHRC_FILE _XJ_ZSH_MODULE_DIR
    return 0
fi

# Interactive only: eza reads paths from a non-tty stdin, so in an agent shell
# these would block or print nothing.
alias ls='eza --group-directories-first --git --icons'
alias tree='eza --tree --level=3 --icons'

source "${_XJ_ZSH_MODULE_DIR}/bootstrap.zsh"

unset _XJ_ZSHRC_FILE _XJ_ZSH_MODULE_DIR
