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
rex.bind("ctrl+s>ctrl+u", "copy_enter_page_up")

rex.bind("vimcopy/ctrl+c", "copy_leave")
rex.bind("vimcopy/escape", "copy_leave")
rex.bind("vimcopy/q", "copy_leave")
rex.bind("vimcopy/y", "copy_yank")
rex.bind("vimcopy/enter", "copy_yank")
rex.bind("vimcopy/shift+j", "pane.copy_mode.move", { to = "down", count = 5 })
rex.bind("vimcopy/shift+k", "pane.copy_mode.move", { to = "up", count = 5 })
