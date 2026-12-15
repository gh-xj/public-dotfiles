# Exercise both source packages without loading the user's shell config.
set -e
source "$1"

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
print 'zsh widget wrappers, search bindings, and autopair defaults passed'
