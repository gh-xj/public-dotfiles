# Invoked by task check with the generated zsh on PATH.
set -e
fixture=$(mktemp -d)
export HOME="$fixture/home" ZDOTDIR="$fixture/home" XDG_RUNTIME_DIR="$fixture/run"
trap 'rm -rf -- "$fixture"' EXIT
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
print 'zsh completion audit fixtures passed'
