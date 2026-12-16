# Rex feature requests (draft, not yet posted)

Rex 1.0.1 (client preview.3), macOS. Coming from tmux, with a Lua config at `.config/rex/init.lua`.
Post to the Rex Discord once xj approves.

## 1. Compact tab/session bar

The bottom session/tab bar uses a lot of vertical space and a fairly large font. I could not find a way to shrink it:

- `init.lua` exposes only `rex.bind`/`rex.unbind`/`rex.action`, with no appearance options.
- `rex actions` has no density, height or font setting for the bar.
- `client.font.decrease` does not change it (tested).
- `client.setting.interface.window.sidebar_text_size` (decrease) has no effect on the horizontal tab bar (tested; it seems sidebar-only).
- `toolbar.auto_hide_toolbar` (`on_hover`/`hidden`) works but is not acceptable: I want the bar always visible, just smaller.

Request: a compact mode, or separate settings for the tab bar's height, font size and padding. Ideally configurable from `init.lua`, e.g. `rex.set("tabbar.density", "compact")`, and the option to hide the session label ("config / This Mac") when there is a single session/host.

## 2. Copy mode should freeze the view while output scrolls

Entering copy mode while a pane is streaming output keeps scrolling the viewport, so selecting text is hard. tmux freezes the view on entering copy mode.

Request: copy mode snapshots the viewport (or pins it) until exited.

## 3. Keyboard scrolling inside alt-screen TUIs

Alt-screen apps (e.g. the fullscreen Claude Code TUI) have no scrollback, so copy mode only sees the visible rows. A native "scroll the app's output" key path, or an alt-screen-aware copy mode, would help.

Related gap: a built-in URL picker (tmux-fzf-url equivalent) cannot see beyond the visible rows in those panes. We currently use a script (`.config/rex/fzf-url.sh`); an official picker would be preferable.
