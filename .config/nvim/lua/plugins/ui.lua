return {
  {
    "akinsho/bufferline.nvim",
    keys = {
      { "<S-h>", false },
      { "<S-l>", false },
    },
  },

  -- Zed-style breadcrumbs: file path and the enclosing symbols in each window's winbar.
  {
    "nvim-lualine/lualine.nvim",
    opts = function(_, opts)
      local symbols
      local function has_symbols()
        local win = vim.g.statusline_winid
        local buf = win and vim.api.nvim_win_is_valid(win) and vim.api.nvim_win_get_buf(win) or 0
        if #vim.lsp.get_clients({ bufnr = buf, method = "textDocument/documentSymbol" }) == 0 then
          return false
        end
        symbols = symbols or require("trouble").statusline({
          mode = "symbols",
          groups = {},
          title = false,
          filter = { range = true },
          format = "{kind_icon}{symbol.name:Normal}",
          hl_group = "lualine_c_normal",
        })
        return symbols.has()
      end
      local path = LazyVim.lualine.pretty_path()
      opts.winbar = {
        lualine_c = {
          path,
          { function() return symbols and symbols.get() or "" end, cond = has_symbols },
        },
      }
      opts.inactive_winbar = { lualine_c = { path } }
      opts.options.disabled_filetypes.winbar = {
        "snacks_dashboard", "snacks_layout_box", "snacks_picker_list", "trouble", "lazy", "mason",
      }
    end,
  },
}
