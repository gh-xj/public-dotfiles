local queries = {}
local list_uis, send = vim.api.nvim_list_uis, vim.api.nvim_ui_send
vim.api.nvim_ui_send = function(query) queries[#queries + 1] = query end
local autocmds = ".config/nvim/lua/config/autocmds.lua"
local group = "xj_terminal_background"

dofile(autocmds)
vim.api.nvim_exec_autocmds("FocusGained", { group = group })
assert(#queries == 0, "background queries should be skipped with no UI")

local buf = vim.api.nvim_get_current_buf()
vim.api.nvim_buf_set_lines(buf, 0, -1, false, { "fixture" })
vim.api.nvim_win_set_cursor(0, { 1, 3 })
vim.api.nvim_list_uis = function() return { { stdout_tty = true } } end
dofile(autocmds)
assert(#queries == 1, "send one startup query with an attached UI")
vim.api.nvim_exec_autocmds("FocusGained", { group = group })
vim.api.nvim_exec_autocmds("UIEnter", { group = group })
assert(#queries == 3, "reload should leave one handler per event")
for _, query in ipairs(queries) do
  assert(query == "\027]11;?\027\\")
end
assert(vim.api.nvim_get_current_buf() == buf and vim.deep_equal(vim.api.nvim_win_get_cursor(0), { 1, 3 }))
vim.api.nvim_list_uis, vim.api.nvim_ui_send = list_uis, send
print("Neovim terminal background query fixtures passed")
