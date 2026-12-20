# Exercise both source packages without loading the user's shell config.
set -e
source "$1"

(
    source <(sed '/^init$/,$d' .zsh/bootstrap.zsh)
    XJ_ZSH_VI_IMPL=native
    XJ_ZSH_PLUGIN_PATHS_FILE="$1"
    _xj_cache_tool_init() {
        if [[ "$1" == atuin ]]; then
            fixture_atuin() { :; }
            zle -N atuin-search fixture_atuin
        fi
    }
    # The original fixtures below exercise the packaged plugins.
    _source_zsh_file() { :; }
    setup_plugins || exit 1

    [[ "$(bindkey -lL main)" == 'bindkey -A viins main' ]]
    [[ "$KEYTIMEOUT" == 1 && "$ZSH_AUTOSUGGEST_USE_ASYNC" == true ]]
    [[ "${_XJ_KEYBINDINGS_READY:-0}" == 1 ]]
    [[ "$(bindkey -M viins '^F')" == *' forward-char' ]]
    [[ "$(bindkey -M vicmd '^F')" == *' vi-forward-char' ]]
    [[ "$(bindkey -M viins '^r')" == *' atuin-search' ]]
    [[ "$(bindkey -M vicmd '^r')" == *' atuin-search' ]]
    for hook in keymap-select line-init; do
        [[ "$(add-zle-hook-widget -L "$hook")" == *:_xj_native_vi_cursor* ]]
    done
    [[ "$(KEYMAP=vicmd _xj_native_vi_cursor)" == $'\e[2 q' ]]
    [[ "$(KEYMAP=viins _xj_native_vi_cursor)" == $'\e[5 q' ]]
    [[ "$(KEYMAP=main _xj_native_vi_cursor)" == $'\e[5 q' ]]
)

typeset -ga calls
fixture_prior() { calls+=(prior); return 0; }
fixture_next() { calls+=(next); return 0; }
fixture_calls_prior() { "$rawfunc"; calls+=(custom); }
fixture_atuin() { :; }
fixture_fzf() { :; }
zle -N fixture-atuin fixture_atuin
zle -N fixture-fzf fixture_fzf
fixture_after_init() {
    bindkey -M viins '^r' fixture-atuin
    bindkey -M viins '^t' fixture-fzf
}
typeset -ga zvm_after_init_commands=(fixture_after_init)
ZVM_INIT_MODE=sourcing
source "$XJ_ZSH_VI_MODE_PLUGIN"
zmodload -i zsh/parameter

zle -N fixture-widget fixture_prior
zvm_define_widget fixture-widget fixture_next
"${widgets[fixture-widget]#user:}"
[[ "${(j:,:)calls}" == prior,next ]]

calls=()
zle -N fixture-widget fixture_prior
zvm_define_widget fixture-widget fixture_calls_prior
"${widgets[fixture-widget]#user:}"
[[ "${(j:,:)calls}" == prior,custom ]]

calls=()
zle -N fixture-widget fixture_prior
zvm_define_widget fixture-widget fixture_prior
"${widgets[fixture-widget]#user:}"
[[ "${(j:,:)calls}" == prior ]]
[[ "$(bindkey -M viins '^r')" == *' fixture-atuin' ]]
[[ "$(bindkey -M viins '^t')" == *' fixture-fzf' ]]

zle -N fixture-space fixture_prior
zle -N fixture-backspace fixture_next
bindkey ' ' fixture-space
bindkey '^?' fixture-backspace
unset AUTOPAIR_SPC_WIDGET AUTOPAIR_BKSPC_WIDGET
AUTOPAIR_DELWORD_WIDGET=deliberate-override
AUTOPAIR_INHIBIT_INIT=1
source "$XJ_ZSH_AUTOPAIR_PLUGIN"
[[ "$AUTOPAIR_SPC_WIDGET" == fixture-space ]]
[[ "$AUTOPAIR_BKSPC_WIDGET" == fixture-backspace ]]
[[ "$AUTOPAIR_DELWORD_WIDGET" == deliberate-override ]]
print 'zsh native vi, widget wrappers, search bindings, and autopair defaults passed'
