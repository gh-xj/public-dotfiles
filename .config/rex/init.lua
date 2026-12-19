-- Migrated from tmux (prefix ctrl+s)

rex.bind("ctrl+s>ctrl+s", "pane.send_key", { key = "ctrl+s" })

-- Repeat mode (tmux bind -r)
rex.mode("repeat", { exclusive = true })
rex.bind("ctrl+s>ctrl+r", "client.mode.enter", { name = "repeat" })
rex.bind("repeat/enter", "client.mode.exit")
rex.bind("repeat/escape", "client.mode.exit")

rex.bind("ctrl+s>shift+'", "pane.split", { direction = "down" })
rex.bind("ctrl+s>shift+5", "pane.split", { direction = "right" })
rex.bind("ctrl+s>shift+\\", "pane.split", { direction = "right" })
rex.bind("ctrl+s>shift+-", "pane.split", { direction = "down" })
rex.bind("ctrl+s>c", "client.tab.new")
rex.bind("ctrl+s>n", "client.tab.next")
rex.bind("ctrl+s>p", "client.tab.previous")
rex.bind("ctrl+s>z", "pane.zoom")

rex.bind("ctrl+s>h", "pane.focus", { direction = "left" })
rex.bind("ctrl+s>j", "pane.focus", { direction = "down" })
rex.bind("ctrl+s>k", "pane.focus", { direction = "up" })
rex.bind("ctrl+s>l", "pane.focus", { direction = "right" })

rex.bind("ctrl+s>r", "client.config.reload")
rex.bind("ctrl+s>shift+r", "session.rename")

rex.bind("ctrl+h", "pane.focus", { direction = "left" })
rex.bind("ctrl+j", "pane.focus", { direction = "down" })
rex.bind("ctrl+k", "pane.focus", { direction = "up" })
rex.bind("ctrl+l", "pane.focus", { direction = "right" })

rex.bind("ctrl+left", "client.tab.previous")
rex.bind("ctrl+right", "client.tab.next")

rex.bind("ctrl+s>left", "pane.resize", { amount = 20, direction = "left" })
rex.bind("repeat/left", "pane.resize", { amount = 20, direction = "left" })
rex.bind("ctrl+s>down", "pane.resize", { amount = 20, direction = "down" })
rex.bind("repeat/down", "pane.resize", { amount = 20, direction = "down" })
rex.bind("ctrl+s>up", "pane.resize", { amount = 20, direction = "up" })
rex.bind("repeat/up", "pane.resize", { amount = 20, direction = "up" })
rex.bind("ctrl+s>right", "pane.resize", { amount = 20, direction = "right" })
rex.bind("repeat/right", "pane.resize", { amount = 20, direction = "right" })

rex.bind("ctrl+space", "pane.zoom")

rex.bind("ctrl+s>1", "pane.balance")
rex.bind("ctrl+s>2", "pane.balance")
rex.bind("ctrl+s>5", "pane.balance")

rex.bind("ctrl+s>shift+w", "session.switch")

-- Copy mode (tmux copy-mode-vi habits). Rex's copy mode keys live in the client,
-- so wrap enter/exit with a non-exclusive "vimcopy" mode that adds the extras.
rex.action{ name = "copy_enter", title = "Copy Mode: Enter", run = function()
  rex.client.queue("pane.copy_mode.enter")
  rex.client.queue("client.mode.enter", { name = "vimcopy" })
end }
rex.action{ name = "copy_enter_page_up", title = "Copy Mode: Enter and Page Up", run = function()
  rex.client.queue("pane.copy_mode.enter")
  rex.client.queue("client.mode.enter", { name = "vimcopy" })
  rex.client.queue("pane.copy_mode.move", { to = "page_up" })
end }
rex.action{ name = "copy_leave", title = "Copy Mode: Leave", run = function()
  rex.client.queue("pane.copy_mode.exit")
  rex.client.queue("client.mode.exit")
end }
rex.action{ name = "copy_yank", title = "Copy Mode: Yank and Leave", run = function()
  rex.client.queue("pane.copy_mode.yank")
  rex.client.queue("client.mode.exit")
end }

rex.bind("ctrl+s>[", "copy_enter")
rex.bind("shift+cmd+c", "copy_enter")
-- ctrl+s ctrl+u / ctrl+s ctrl+d: page up/down. In a full-screen (alt-screen) program
-- such as the Claude Code TUI there is no scrollback, so forward PageUp/PageDown to
-- the program instead of entering copy mode.
-- A GUI-launched Rex server may lack ~/.local/bin on PATH, so resolve the CLI once.
-- Build the candidate list with table.insert: a nil REX_CLI would leave a hole at index 1
-- and make ipairs stop immediately.
local rex_cli_path
local function rex_cli()
  if rex_cli_path then return rex_cli_path end
  local candidates = {}
  local home = os.getenv("HOME") or ""
  if os.getenv("REX_CLI") then table.insert(candidates, os.getenv("REX_CLI")) end
  table.insert(candidates, home .. "/.local/bin/rex")
  table.insert(candidates, "/opt/homebrew/bin/rex")
  table.insert(candidates, "/usr/local/bin/rex")
  for _, c in ipairs(candidates) do
    if rex.exec({ "/bin/sh", "-c", 'test -x "$1"', "sh", c }).ok then
      rex_cli_path = c
      return c
    end
  end
  return "rex"
end
local function in_alt_screen(block_id)
  local r = rex.exec({ rex_cli(), "do", "com.superlogical.terminal.modes", "-b", block_id })
  return r.ok and r.stdout:find('"screen":"alternate"', 1, true) ~= nil
end
rex.action{ name = "page_up", title = "Page Up (copy mode or forward to app)", run = function(ctx)
  if in_alt_screen(ctx.block_id) then
    rex.exec({ rex_cli(), "send-key", "-b", ctx.block_id, "pageup" })
  else
    rex.client.queue("pane.copy_mode.enter")
    rex.client.queue("client.mode.enter", { name = "vimcopy" })
    rex.client.queue("pane.copy_mode.move", { to = "page_up" })
  end
end }
rex.action{ name = "page_down", title = "Page Down (forward to app)", run = function(ctx)
  if in_alt_screen(ctx.block_id) then
    rex.exec({ rex_cli(), "send-key", "-b", ctx.block_id, "pagedown" })
  end
end }
rex.bind("ctrl+s>ctrl+u", "page_up")
rex.bind("ctrl+s>ctrl+d", "page_down")

rex.bind("vimcopy/ctrl+c", "copy_leave")
rex.bind("vimcopy/escape", "copy_leave")
rex.bind("vimcopy/q", "copy_leave")
rex.bind("vimcopy/y", "copy_yank")
rex.bind("vimcopy/enter", "copy_yank")
rex.bind("vimcopy/shift+j", "pane.copy_mode.move", { to = "down", count = 5 })
rex.bind("vimcopy/shift+k", "pane.copy_mode.move", { to = "up", count = 5 })

-- fzf URL picker (tmux-fzf-url: prefix + u). Opens a split below, fzf-selects URLs
-- from the source pane's screen + scrollback, `open`s them, split closes on exit.
rex.action{ name = "fzf_url", title = "Pick URL from Pane (fzf)", run = function(ctx)
  local r = rex.exec({ rex_cli(), "split", "-b", ctx.block_id, "--split=below", "--ratio=40", "--",
                       os.getenv("HOME") .. "/.config/rex/fzf-url.sh", ctx.block_id })
  if not r.ok then error("fzf_url: rex split failed: " .. tostring(r.stderr)) end
end }
rex.bind("ctrl+s>u", "fzf_url")

-- Jump to tab N (tmux M-1..9 / Ghostty cmd+1..9). alt+9 = last tab.
for i = 1, 8 do
  rex.bind("alt+" .. i, "client.tab.goto", { index = i })
end
rex.bind("alt+9", "client.tab.goto", { index = -1 })

-- Reorder tabs (tmux swap-window left/right).
rex.bind("ctrl+shift+left", "client.tab.move.backward")
rex.bind("ctrl+shift+right", "client.tab.move.forward")
