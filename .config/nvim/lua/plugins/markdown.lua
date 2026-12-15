-- Additions to LazyVim's markdown extra (render-markdown, preview, marksman).
local highlight_max_bytes = vim.g.xj_markdown_highlight_max_bytes
local large_buffer = type(highlight_max_bytes) == "number" and highlight_max_bytes > 0

local function limit_highlight(event)
  local buf = event.buf
  vim.schedule(function()
    if vim.api.nvim_buf_is_valid(buf) and vim.bo[buf].filetype == "markdown"
      and vim.api.nvim_buf_get_offset(buf, vim.api.nvim_buf_line_count(buf)) >= highlight_max_bytes then
      vim.treesitter.stop(buf)
    end
  end)
end

return {
  -- No markdownlint: style rules (MD012 etc.) fire mid-edit and read as noise.
  {
    "mfussenegger/nvim-lint",
    opts = function(_, opts)
      opts.linters_by_ft.markdown = {}
    end,
  },

  -- Same rendered view in every mode, so entering insert never flips the buffer
  -- to raw markdown. Without anti-conceal the cursor line stays rendered too;
  -- concealcursor "nc" still reveals ** / ` markers on the line while inserting.
  {
    "MeanderingProgrammer/render-markdown.nvim",
    opts = {
      render_modes = true,
      anti_conceal = { enabled = false },
      win_options = { concealcursor = { rendered = "nc" } },
      on = large_buffer and { attach = limit_highlight } or nil,
    },
  },

  -- List continuation: <CR> on `- item` or `1. item` continues the list.
  {
    "dkarter/bullets.vim",
    ft = { "markdown", "text", "gitcommit" },
    init = function()
      vim.g.bullets_enabled_file_types = { "markdown", "text", "gitcommit" }
      vim.g.bullets_checkbox_markers = " x"
      -- Defaults minus <leader>x, which belongs to Trouble; checkbox is ,x.
      vim.g.bullets_set_mappings = 0
      vim.g.bullets_custom_mappings = {
        { "imap", "<cr>", "<Plug>(bullets-newline)" },
        { "inoremap", "<C-cr>", "<cr>" },
        { "nmap", "o", "<Plug>(bullets-newline)" },
        { "nmap", "gN", "<Plug>(bullets-renumber)" },
        { "vmap", "gN", "<Plug>(bullets-renumber)" },
        { "nmap", "<localleader>x", "<Plug>(bullets-toggle-checkbox)" },
        { "imap", "<C-t>", "<Plug>(bullets-demote)" },
        { "nmap", ">>", "<Plug>(bullets-demote)" },
        { "vmap", ">", "<Plug>(bullets-demote)" },
        { "imap", "<C-d>", "<Plug>(bullets-promote)" },
        { "nmap", "<<", "<Plug>(bullets-promote)" },
        { "vmap", "<", "<Plug>(bullets-promote)" },
      }
    end,
  },

  -- ,p saves the clipboard image under ./assets/ and links it (needs pngpaste).
  {
    "HakonHarnes/img-clip.nvim",
    cmd = "PasteImage",
    opts = {
      default = {
        dir_path = "assets",
        relative_to_current_file = true,
        prompt_for_file_name = false,
        file_name = "%Y%m%d-%H%M%S",
      },
    },
    keys = {
      { "<localleader>p", function() require("img-clip").paste_image() end, ft = "markdown", desc = "Paste clipboard image" },
    },
  },
}
