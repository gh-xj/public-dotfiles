# Login and non-login shells share one explicit provider order.
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
export XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
export XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
# A shell-started Rex server inherits XDG_STATE_HOME and keeps its snapshot outside the Rex.app
# state dir, so a restart restores nothing. Fail instead of autostarting one; Rex.app owns the server.
export REX_AUTOSTART="${REX_AUTOSTART:-false}"
# `opencli browser` opens a focused window by default and steals the foreground from whoever is typing.
export OPENCLI_WINDOW="${OPENCLI_WINDOW:-background}"
export MISE_TRUSTED_CONFIG_PATHS="${MISE_TRUSTED_CONFIG_PATHS:-$XDG_CONFIG_HOME/mise/config.toml}"
export PATH="$XDG_DATA_HOME/claude-shape:$HOME/.local/bin:$XDG_DATA_HOME/mise/shims:$XDG_STATE_HOME/nix/profiles/home-manager/home-path/bin:/nix/var/nix/profiles/default/bin:/opt/homebrew/bin:$HOME/.orbstack/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
typeset -gU path

# Agent tool commands and SSH remote commands run through zsh -c. Keep interactive
# shells and script files on zsh defaults, even when they inherit that environment.
if [[ ! -o interactive && -n "${ZSH_EXECUTION_STRING:-}" &&
      ( "${CLAUDECODE:-}" == 1 || -n "${CODEX_THREAD_ID:-}" || -n "${SSH_CONNECTION:-}" ) ]]; then
    unsetopt nomatch equals
fi

# Optional account/provider environment; never required by the public baseline.
if [[ -r "$HOME/.config/zsh/private.zshenv" ]]; then
    source "$HOME/.config/zsh/private.zshenv"
fi

# Home Manager keeps only evaluated overlay state in this generated stub.
if [[ -r "$XDG_CONFIG_HOME/xj/zsh/home-manager.generated.zsh" ]]; then
    source "$XDG_CONFIG_HOME/xj/zsh/home-manager.generated.zsh"
else
    typeset -g +x PUBLIC_DOTFILES_STARTUP_PATH="$PATH"
fi
