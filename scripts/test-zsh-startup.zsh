# Invoked by task check with the generated zsh and tmux on PATH.
set -e
fixture=$(mktemp -d)
export HOME="$fixture/home" ZDOTDIR="$fixture/home" XDG_RUNTIME_DIR="$fixture/run"
export TMUX="$fixture/tmux.sock,0,0"
unset TMUX_PANE
trap 'tmux kill-server 2>/dev/null || true; rm -rf -- "$fixture"' EXIT
mkdir -p "$HOME" "$XDG_RUNTIME_DIR" "$fixture/functions" "$fixture/bin"

cp .zshenv "$ZDOTDIR/"
probe='print -r -- *.fixture-no-match ====='
[[ "$(CLAUDECODE=1 zsh -c "$probe")" == '*.fixture-no-match =====' ]]
[[ "$(CODEX_THREAD_ID=fixture CLAUDECODE= zsh -c "$probe")" == '*.fixture-no-match =====' ]]
if CLAUDECODE= CODEX_THREAD_ID= zsh -c "$probe" 2>/dev/null; then
    exit 1
fi
print -r -- "$probe" > "$fixture/probe.zsh"
if CLAUDECODE=1 zsh "$fixture/probe.zsh" 2>/dev/null; then
    exit 1
fi
if CLAUDECODE=1 zsh -ic "$probe" 2>/dev/null; then
    exit 1
fi

source <(sed '/^init$/,$d' .zsh/bootstrap.zsh)
setup_plugins() { :; }
setup_utils() { :; }
setup_keybindings() { :; }
fpath=("$fixture/functions" "$fpath[@]")
cat > "$fixture/functions/compinit" <<'EOF'
print -r -- "$1" >> "$HOME/compinit.log"
[[ "${FAIL_AUDIT:-0}" != 1 ]]
EOF

dump="$ZDOTDIR/.zcompdump"
print -r -- '# existing completion dump' > "$dump"
touch -t 200001010000 "$dump"
touch -r "$dump" "$fixture/old"
FAIL_AUDIT=1 init
[[ ! "$dump" -nt "$fixture/old" && ! -e "$dump.zwc" ]]
init
[[ "$dump" -nt "$fixture/old" && -f "$dump.zwc" ]]
init
[[ "$(<"$HOME/compinit.log")" == $'-d\n-d\n-C' ]]

sed -n '/^    _clear_agent_pane_label() {/,/^    }/p' .zsh/bootstrap.zsh > "$fixture/pane.zsh"
source "$fixture/pane.zsh"
cat > "$fixture/bin/agent-pane-title" <<'EOF'
#!/bin/sh
exec python3 "$DOTFILES_TITLE_SCRIPT" "$@"
EOF
chmod +x "$fixture/bin/agent-pane-title"
export DOTFILES_TITLE_SCRIPT="$PWD/scripts/agent-pane-title.py"
export PATH="$fixture/bin:$PATH"
tmux -f /dev/null new-session -d -s test 'sleep 60'
TMUX_PANE=$(tmux display-message -p -t test: '#{pane_id}')
export TMUX_PANE
tmux select-pane -t "$TMUX_PANE" -T native

_clear_agent_pane_label
[[ ! -e "$XDG_RUNTIME_DIR/agent-pane-title" ]]
tmux set-option -p -t "$TMUX_PANE" @codex_sid fixture
tmux set-option -p -t "$TMUX_PANE" @unrelated keep
_clear_agent_pane_label
[[ -z "$(tmux show-options -pqv -t "$TMUX_PANE" @codex_sid)" ]]
[[ ! -e "$XDG_RUNTIME_DIR/agent-pane-title" ]]

agent-pane-title set 'Agent fixture'
[[ "$(tmux display-message -p -t "$TMUX_PANE" '#{pane_title}')" == 'Agent fixture' ]]
tmux set-option -p -t "$TMUX_PANE" @claude_sid fixture
_clear_agent_pane_label
[[ -z "$(tmux show-options -pqv -t "$TMUX_PANE" @agent_label)" ]]
[[ -z "$(tmux show-options -pqv -t "$TMUX_PANE" @claude_sid)" ]]
[[ "$(tmux show-options -pqv -t "$TMUX_PANE" @unrelated)" == keep ]]
[[ "$(tmux display-message -p -t "$TMUX_PANE" '#{pane_title}')" == native ]]
print 'zsh completion audit and tmux pane cleanup fixtures passed'
