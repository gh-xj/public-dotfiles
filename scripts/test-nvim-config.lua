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

local function plugin(file, name)
  for _, spec in ipairs(dofile(".config/nvim/lua/plugins/" .. file .. ".lua")) do
    if spec[1] == name then return spec end
  end
  error("missing plugin " .. name)
end

local function vtsls()
  return plugin("lsp", "neovim/nvim-lspconfig").opts.servers.vtsls
end
assert(vtsls() == nil)
vim.g.xj_vtsls_heap_mib = 768
assert(vtsls().settings.typescript.tsserver.maxTsServerMemory == 768)
assert(vtsls().settings.typescript.tsserver.useSyntaxServer == nil)
vim.g.xj_vtsls_syntax_server = "never"
vim.g.xj_vtsls_disable_type_acquisition = true
local configured = vtsls().settings.typescript
assert(configured.tsserver.useSyntaxServer == "never" and configured.disableAutomaticTypeAcquisition)
vim.g.xj_vtsls_heap_mib = false
vim.g.xj_vtsls_syntax_server = nil
vim.g.xj_vtsls_disable_type_acquisition = false
assert(vtsls().settings.typescript.tsserver == nil and vtsls().settings.typescript.disableAutomaticTypeAcquisition == false)
vim.g.xj_vtsls_disable_type_acquisition = nil
assert(vtsls() == nil)

local lint = plugin("lsp", "mfussenegger/nvim-lint")
local lint_calls = 0
package.preload.lint = function()
  return { try_lint = function(name) assert(name == "golangcilint"); lint_calls = lint_calls + 1 end }
end
lint.init({ dependencies = { "mason.nvim", "plenary.nvim" } })
local function lint_options()
  local opts = { linters_by_ft = { go = { "golangcilint" }, python = { "ruff" } } }
  lint.opts(nil, opts)
  return opts.linters_by_ft
end
assert(lint_options().go[1] == "golangcilint")
vim.g.xj_go_auto_lint = false
assert(#lint_options().go == 0 and lint_options().python[1] == "ruff")
vim.g.xj_go_auto_lint = true
assert(lint_options().go[1] == "golangcilint")
vim.bo.filetype = "go"
vim.cmd("LintGo")
assert(lint_calls == 1)

local function markdown()
  return plugin("markdown", "MeanderingProgrammer/render-markdown.nvim").opts
end
assert(markdown().on == nil)
local image = plugin("markdown", "HakonHarnes/img-clip.nvim")
assert(image.ft == nil and image.cmd == "PasteImage" and image.keys[1].ft == "markdown")
vim.g.xj_markdown_highlight_max_bytes = 256
local stopped = {}
local stop = vim.treesitter.stop
vim.treesitter.stop = function(buffer) stopped[buffer] = true end
for _, size in ipairs({ 128, 512 }) do
  local buffer = vim.api.nvim_create_buf(false, true)
  vim.bo[buffer].filetype = "markdown"
  vim.api.nvim_buf_set_lines(buffer, 0, -1, false, { string.rep("a", size) })
  markdown().on.attach({ buf = buffer })
  vim.wait(50, function() return stopped[buffer] end)
  assert(not not stopped[buffer] == (size >= 256))
end
vim.g.xj_markdown_highlight_max_bytes = 0
assert(markdown().on == nil and markdown().render_modes == true)
vim.treesitter.stop = stop

local ui = plugin("ui", "nvim-lualine/lualine.nvim")
_G.LazyVim = { lualine = { pretty_path = function() return "path" end } }
local clients, loaded = {}, 0
local get_clients = vim.lsp.get_clients
vim.lsp.get_clients = function(filter)
  assert(filter.method == "textDocument/documentSymbol")
  return clients
end
package.preload.trouble = function()
  loaded = loaded + 1
  return { statusline = function() return { has = function() return true end, get = function() return "symbol" end } end }
end
local options = { options = { disabled_filetypes = {} } }
ui.opts(nil, options)
local symbols = options.winbar.lualine_c[2]
assert(not symbols.cond() and loaded == 0)
clients = { {} }
assert(symbols.cond() and loaded == 1 and symbols[1]() == "symbol")
clients = {}
assert(not symbols.cond() and loaded == 1)
vim.lsp.get_clients = get_clients
print("Neovim performance override fixtures passed")

local function blink()
  return plugin("lsp", "saghen/blink.cmp")
end
assert(blink().event == nil)
vim.g.xj_blink_load_event = "VeryLazy"
assert(vim.deep_equal(blink().event(), { "VeryLazy" }))
vim.g.xj_blink_load_event = "InsertEnter"
assert(vim.deep_equal(blink().event(), { "InsertEnter" }))
vim.g.xj_blink_load_event = false
assert(blink().event == nil)
assert(blink().opts.keymap["<C-n>"][2] == "fallback")
print("Neovim Blink prewarm and restore fixtures passed")

vim.cmd("filetype plugin on")
dofile(".config/nvim/lua/config/options.lua")
for _, filetype in ipairs({ "markdown", "gitcommit", "text", "lua", "go", "python", "" }) do
  vim.cmd("enew!")
  vim.bo.filetype = filetype
  local options = vim.bo.formatoptions
  assert(options:find("m", 1, true) and options:find("B", 1, true), filetype .. ": " .. options)
  vim.api.nvim_buf_set_lines(0, 0, -1, false, { "中文", "續行" })
  vim.cmd("normal! ggJ")
  assert(vim.api.nvim_get_current_line() == "中文續行", filetype .. ": CJK join inserted a space")
end
assert(vim.v.errmsg == "", vim.v.errmsg)
print("Neovim CJK join and wrapping options survive filetype setup")
