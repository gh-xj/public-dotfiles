# CJK input with modal editors

Terminal programs with a Vim mode (Claude Code `editorMode: "vim"`, Neovim,
zsh vi-mode) only receive text after the input method commits it. They cannot
see whether a Chinese IME is active or composing. Two failures follow:

- Leaving INSERT with a CJK source active sends NORMAL-mode keys such as
  `hjkl`, `dd`, and `w` into the composition box.
- Esc during composition is consumed by the IME, so the editor never sees the
  mode change.

Application-level remaps cannot fix hardware events that the IME consumes.
These rules therefore live in Karabiner, before the input method.

## Rules

The rules are declared in `.config/karabiner/karabiner.json` and mirrored in
`.config/karabiner/assets/complex_modifications/xjm-rules.json`:

| Key | Action |
| --- | --- |
| `j`+`k` together (30 ms window) | Esc, then select U.S. |
| `Ctrl+[` in Ghostty | `Ctrl+[`, then select U.S. |
| Tap left Shift | Select U.S. |
| Tap right Shift | Select Shuangpin |

Each Shift key selects a fixed source rather than toggling, so repeated taps
cannot drift. The source IDs are `com.apple.keylayout.US` and the personal
default `com.apple.inputmethod.SCIM.Shuangpin`; change the latter in both files
if another CJK source is preferred.

Use the separate U.S. and CJK sources in System Settings. The IME's internal
Shift-English mode keeps the same system source ID, so the Karabiner rules
cannot distinguish its two modes. A Shift tap must finish within 300 ms.
Overlapping the two Shift keys cancels the tap. Turn off the IME's own Shift
toggle. Commit composition before using `jk` to return to NORMAL mode: the IME
eats the Esc but the source still switches. Tests that select sources change
the live source, so restore it afterwards.

## Invariants

- End every `to_if_alone` that selects an input source with a key event.
  Karabiner did not fire a `to_if_alone` made only of non-key events
  (`select_input_source`, `shell_command`, `set_variable`: 0 of 12 taps), and
  non-key events after the last key event did not run either. Append
  `{ "key_code": "vk_none" }`.
- Select sources absolutely; never invoke the system previous-source toggle.
  Direct TIS selection measured about 8 ms median, while the shortcut took
  a 423 ms median and reached 2.6 seconds under load. During that
  delay guards may still observe the old source.
- macOS can intermittently show the CJK menu icon while typing remains English,
  especially under memory pressure. A focus change (`Cmd-Tab` away and back)
  restores it. Do not add a per-keystroke process workaround.
- Simple modifications run before complex ones. Physical Esc is remapped to
  grave here, so a complex `from: escape` rule would take over the backtick.
- Never run a process per keystroke. Endpoint security can make process startup
  visibly laggy; `im-select` startup measured from 0.06 to 9.8 seconds.
- Do not switch sources from a Claude Code status line. Its mode updates are
  debounced and can be cancelled by later updates.

Claude Code's insert-mode remaps receive keys after the IME. Commit text
first or use the Karabiner bindings to change source before the app handles
the key. Use right Shift to select Shuangpin directly.

Claude Code's own `vimInsertModeRemaps` (for example `"jj": "<Esc>"`) does not
help, because the IME takes `j` before Claude Code sees it. Upstream requests
to switch input methods on mode change (anthropics/claude-code#25027, #43176)
were closed without a fix. Related: #29129 (Esc under tmux adds about 50 ms),
#48257 (IME Enter submits the prompt), #57759 (digit candidate keys are
intercepted).

## Debugging

- Synthetic keystrokes can bypass Karabiner. Validate with the physical keys.
- Inspect the current source in Karabiner-EventViewer.
- If the menu shows the CJK source but typing stays English after refocusing,
  compare the IME process uptime (`ps -o etime= -p PID`) with recent macOS
  text-input logs
  (`log show --last 20m --style compact --predicate 'subsystem BEGINSWITH "com.apple.TextInput"'`).
  A `sample <pid> 2 -mayDie` can show a blocked input extension; under heavy
  load or swap, a reboot is the cheapest fix.
- To see whether a rule fired, add a temporary `shell_command` before the key
  event that appends a millisecond timestamp:
  `perl -MTime::HiRes=time -e 'printf qq(%.3f tag\n), time' >> LOG`. To compare
  switching paths, time each until
  `kTISNotifySelectedKeyboardInputSourceChanged` fires: `TISSelectInputSource`
  for a direct selection, a posted `CGEvent` for the shortcut.
- Before saving, run
  `karabiner_cli --lint-complex-modifications .config/karabiner/assets/complex_modifications/xjm-rules.json`.
- A successful reload appears as `core_configuration is updated` in
  `~/.local/share/karabiner/log/console_user_server.log`.
- Temporary timing logs must be removed after diagnosis; never retain a
  per-keypress `shell_command`.

## Neovim

`formatoptions` includes `m` and `B`. This lets `gq` break CJK prose between
multibyte characters and makes `J` join CJK lines without an inserted space.
No IME-switching plugin is installed: Karabiner owns mode-exit switching.

To write a long Chinese prompt in Claude Code, press `Ctrl+G` and edit it in
`$EDITOR`.
Read Claude Code's built-in `-- INSERT --` text to confirm its current Vim
mode. Ghostty cursor settings apply to the terminal's cursor.

### Vim-mode cursor shape

Claude Code hides the terminal cursor, draws its own, and (checked on 2.1.352)
emits no DECSCUSR on mode change, so terminal cursor settings cannot help. In a
Rex pane, `~/.local/share/claude-shape/claude` (`scripts/claude-shape.py`)
shadows `claude` on PATH, runs the real binary on a PTY with
`CLAUDE_CODE_NATIVE_CURSOR=1`, and injects a bar for INSERT and a block for
NORMAL. It follows Esc input and the `-- INSERT --`/`-- NORMAL --` status row
(confirmed with `rex capture`; a failed capture keeps the guess). Non-interactive
calls, `-p`, `--version`, `--help`, `--bg` and subcommands go straight to the
real binary. `CLAUDE_CURSOR_SHAPE=0` disables cursor shaping.

When `TERM_PROGRAM=rex`, both launch paths default
`CLAUDE_CODE_FORCE_TERMINAL_IMAGES` and `CLAUDE_CODE_NO_FLICKER` to `1`.
The first enables Claude Code's terminal images and the second selects its
full-screen renderer. Set either variable to `0` before invoking `claude`
to opt out of that setting.

Rejected: a status-line `vim.mode` badge (300 ms debounce plus 186-275 ms script
time under load, about 0.5 s lag; built and reverted), the undocumented native
cursor plus DECSCUSR from the status line (same lag), Karabiner guessing the
mode, and patching the binary (auto-update overwrites it). Keep
`statusLine.hideVimModeIndicator` false: the built-in text is the only instant
cue. To re-check a new version, run `strings -n 6 BINARY > f` and grep `f`
(`grep -a` on the binary is very slow). Versions after 2.1.300 were not
checked for a native emitter.

## Optional cursor indicator override

Since macOS 14 an input-source indicator appears beside the text cursor on
every switch; its process, `CursorUIViewService`, used 40-94% CPU while sources
were switching. Changing the system-wide UIKit feature flag requires sudo and a
reboot, so it is intentionally outside `task apply`. Treat it as a separate,
human-approved machine operation:

```sh
sudo defaults write /Library/Preferences/FeatureFlags/Domain/UIKit.plist redesigned_text_cursor -dict-add Enabled -bool NO
# revert, then reboot
sudo defaults delete /Library/Preferences/FeatureFlags/Domain/UIKit.plist redesigned_text_cursor
```

The flag is still declared in `/System/Library/FeatureFlags/Domain/UIKit.plist`
on macOS 26.5. After the reboot, Ghostty should no longer log
`TUINSCursorUIController activate: Create CursorUIViewService`, and
`ps -o lstart= -p "$(pgrep -x CursorUIViewService)"` should be newer than boot.
Whether it takes effect on 26.5.x is not yet verified.

## Validation

After changing the rules, run `task check` to compare the mirrored CJK rules
and validate their actions. Then test with physical keys:

1. With Shuangpin active, tap left Shift repeatedly; U.S. stays selected.
2. Tap right Shift and type pinyin immediately; candidates appear.
3. In a Vim-mode terminal editor, commit Chinese text and press `jk`; NORMAL
   mode starts with U.S. selected.
4. Type words containing `jk` and `kj`; an unintended Esc must not fire.
