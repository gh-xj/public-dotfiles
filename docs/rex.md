# Rex

Rex is the terminal multiplexer for all work. Ghostty is a plain terminal: it
does not attach to or start a multiplexer, so start or attach Rex yourself with
`rex new` and `rex ls`.

## Model

A Rex session is a hub (it groups the lanes of one effort), a window is a tab for one
topic, and a block is a pane. `rex block ls` lists blocks, `rex split`
divides the focused block, and `rex send`/`rex capture` write to and read from
another block's terminal. Use these rather than typing into a pane another
agent owns.

## Configuration

`.config/rex/init.lua` is delivered to `~/.config/rex/init.lua` by
`modules/home/terminal.nix` as a live repo link, so edits need no apply. Reload
a running client with `Ctrl-s r`. The file binds, with prefix `Ctrl-s`:

- splits (`"` and `%`, plus `\` and `_`), new tab `c`, next/previous tab
  `n`/`p`, zoom `z`, balance `1`, resize with the arrow keys, and
  `Ctrl-s Ctrl-s` to send a literal `Ctrl-s` to the program
- `Ctrl-s h/j/k/l` pane focus, tab rename `,`, session rename `R`, session switcher `W`
- close pane `x`, move pane to its own tab `!`, jump back `Tab`
- Activity sidebar `a`, go to pane `g`, find `/`, float pane `f`, undo close `T`
- a repeat mode (`Ctrl-s Ctrl-r`) for repeated resizing
- copy mode on `Ctrl-s [`, `Ctrl-s Ctrl-u` and `Shift-Cmd-c`, with vi-style
  `q`, `y`, `Enter` and `Shift-j/k` additions

Without the prefix, `Ctrl-h/j/k/l` move focus between blocks, `Ctrl-Space`
zooms the focused block, and `Ctrl-Left`/`Ctrl-Right` switch tabs. Neovim
therefore leaves those keys unbound and uses `Ctrl-w` for its own splits.

## Agent identity

`agent-pane-title` and `agent-session` find the current block through the
`REX_BLOCK` environment variable and use `rex block rename` to label it. Agents
never rename a Rex window or tab for identity; see `config/agents/policy.md`.

## Hub and lanes

The hub session runs several Claude Code sessions as lanes, one per block.
`scripts/lane.py` (the `lane` CLI) opens, lists, adopts, moves and closes
lanes, and `.claude/skills/hub/SKILL.md` is the hub's operating guide. The
helper is optional tooling; lane state is read from the block's processes and
Claude Code's own session records.

## Known gaps

- **URL picker in full-screen panes.** `Ctrl-s u` (`.config/rex/fzf-url.sh`)
  reads the source pane with `rex capture`. The alternate screen has no
  scrollback, so in a full-screen program such as the Claude Code TUI it sees
  only the visible rows, and a URL hard-wrapped by the program is truncated
  (`--unwrap` joins soft wraps only). The picker is a stopgap for tmux's
  `fzf-url`; the intended fix is an official Rex mechanism (a URL picker or
  link-detection action that understands the alternate screen), not more
  scripting here. Until then use terminal click / cmd+click. The action opens
  a focused split below the source pane through Rex's session API. The picker
  script extends PATH before calling the CLI to capture the source pane.
- **Copy mode does not freeze.** Rex copy mode keeps following live output
  that scrolls the screen, and no setting for freezing it was found in
  `rex actions` or `rex api list`.
- **Scrolling a full-screen program by keyboard.** Rex copy mode cannot scroll
  inside the alternate screen (no scrollback). `Ctrl-s Ctrl-u` / `Ctrl-s Ctrl-d`
  therefore check `com.superlogical.terminal.modes` and forward PageUp/PageDown
  to the program in an alt-screen pane (verified with the Claude Code TUI), and
  use copy mode otherwise. The Lua action resolves the Rex CLI for GUI
  launches with a minimal PATH and reports terminal-mode and key-send errors.
  An official Rex "scroll the app" action would
  replace this wrapper.
- **Copying earlier Claude Code history.** Rex copy mode sees only the visible
  rows in the alternate screen. Workaround (verified): press `Ctrl-o` in Claude
  Code to open the transcript, then `[` to write the full conversation into the
  terminal's native scrollback, then use `Ctrl-s [` to scroll and copy.
