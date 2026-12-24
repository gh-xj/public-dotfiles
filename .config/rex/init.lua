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
rex.bind("ctrl+s>x", "pane.close")
rex.bind("ctrl+s>shift+1", "pane.move_to_new_tab")
rex.bind("ctrl+s>tab", "client.navigate.back")

rex.bind("ctrl+s>h", "pane.focus", { direction = "left" })
rex.bind("ctrl+s>j", "pane.focus", { direction = "down" })
rex.bind("ctrl+s>k", "pane.focus", { direction = "up" })
rex.bind("ctrl+s>l", "pane.focus", { direction = "right" })

rex.bind("ctrl+s>r", "client.config.reload")
rex.bind("ctrl+s>shift+r", "session.rename")
rex.bind("ctrl+s>,", "client.tab.rename")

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

rex.bind("ctrl+s>shift+w", "session.switch")

-- Rex-native views: who needs attention, jump anywhere, search, float, reopen.
rex.bind("ctrl+s>a", "client.sidebar.activity.toggle")
rex.bind("ctrl+s>g", "pane.go_to")
rex.bind("ctrl+s>/", "client.find.open")
rex.bind("ctrl+s>f", "pane.float")
rex.bind("ctrl+s>shift+t", "session.undo_close")

-- One floating list of everything waiting for me (scripts/agent-pending.py).
rex.action{ name = "pending", title = "Pending: what is waiting for me", run = function(ctx)
  local cli = (os.getenv("HOME") or "") .. "/.local/bin/agent-pending"
  local result, err = rex.exec({ cli, "float", "--block", ctx.block_id, "--client", ctx.client_id or "" })
  if not result then error("pending: " .. tostring(err), 0) end
  if not result.ok then error("pending: " .. result.stderr, 0) end
end }
rex.bind("ctrl+s>i", "pending")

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
local rex_cli_path
local function rex_cli()
  if rex_cli_path then return rex_cli_path end
  local candidates = {}
  local override = os.getenv("REX_CLI")
  if override and override ~= "" then table.insert(candidates, override) end
  local home = os.getenv("HOME")
  if home and home ~= "" then table.insert(candidates, home .. "/.local/bin/rex") end
  table.insert(candidates, "/opt/homebrew/bin/rex")
  table.insert(candidates, "/usr/local/bin/rex")
  for _, candidate in ipairs(candidates) do
    local probe = rex.exec({ "/bin/sh", "-c", 'test -x "$1"', "rex-cli", candidate })
    if probe and probe.ok then
      rex_cli_path = candidate
      return rex_cli_path
    end
  end
  rex_cli_path = "rex"
  return rex_cli_path
end
local function run_rex(command, ...)
  local result, err = rex.exec({ rex_cli(), command, ... })
  if not result then error("rex " .. command .. ": " .. tostring(err), 0) end
  if not result.ok then
    local detail = result.stderr ~= "" and result.stderr or ("exit " .. result.code)
    error("rex " .. command .. ": " .. detail, 0)
  end
  return result.stdout
end
local function in_alt_screen(block_id)
  local modes = run_rex("do", "com.superlogical.terminal.modes", "-b", block_id)
  return modes:find('"screen":"alternate"', 1, true) ~= nil
end
rex.action{ name = "page_up", title = "Page Up (copy mode or forward to app)", run = function(ctx)
  if in_alt_screen(ctx.block_id) then
    run_rex("send-key", "-b", ctx.block_id, "pageup")
  else
    rex.client.queue("pane.copy_mode.enter")
    rex.client.queue("client.mode.enter", { name = "vimcopy" })
    rex.client.queue("pane.copy_mode.move", { to = "page_up" })
  end
end }
rex.action{ name = "page_down", title = "Page Down (forward to app)", run = function(ctx)
  if in_alt_screen(ctx.block_id) then
    run_rex("send-key", "-b", ctx.block_id, "pagedown")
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

-- fzf URL picker (tmux-fzf-url: prefix + u). Opens a floating layer over the window,
-- fzf-selects URLs from the source pane's screen + scrollback, `open`s them, and closes on exit.
rex.action{ name = "fzf_url", title = "Pick URL from Pane (fzf)", run = function(ctx)
  local source_block = ctx.block_id or rex.block_id
  if not source_block then error("fzf_url: no source block", 0) end
  local script = os.getenv("HOME") .. "/.config/rex/fzf-url.sh"
  local source, err = rex.session.describe_block{ block_id = source_block }
  if not source then error("fzf_url: " .. tostring(err), 0) end
  local layer
  layer, err = rex.session.new_layer{
    window_id = source.block.window_id,
    bounds = { 0.15, 0.2, 0.7, 0.6 },
    focus = true,
    layout = rex.layout.block{
      flavor = "com.superlogical.terminal.shell",
      label = "fzf-url",
      options = { shell = "none", command = { script, source_block } },
    },
  }
  if not layer then error("fzf_url: " .. tostring(err), 0) end
  return layer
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

-- After a restart Rex 1.0.1 records a resumed Codex by its absolute path, which the built-in
-- "codex" rule rejects, so the next restart would lose it. Trust the installed releases by path;
-- Codex updates itself and lists what it kept in selection-history.
local standalone = (os.getenv("HOME") or "") .. "/.codex/packages/standalone"
local history = io.open(standalone .. "/selection-history")
if history then
  local paths = {}
  for release in history:lines() do
    if release:match("^[%w._-]+$") then
      table.insert(paths, standalone .. "/releases/" .. release .. "/bin/codex")
    end
  end
  history:close()
  if #paths > 0 then
    rex.set("resume.trust.codex-path", { command = { paths, "resume", rex.match.uuid } })
  end
end

-- A restored Claude keeps its transcript's model (claude-shape remaps a retired one) instead of
-- replaying an old --model, and keeps the pane's agent environment.
rex.set("resume.trust.claude.flags.--model", "drop")
rex.set("resume.trust.claude.env.WORK_ACTOR", "keep")
rex.set("resume.trust.claude.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW", "keep")
