return {
  {
    "catppuccin/nvim",
    name = "catppuccin",
    lazy = false,
    priority = 1000,
    opts = {
      flavour = "mocha",
      transparent_background = false,
      term_colors = true,
      float = { transparent = false, solid = false },
      dim_inactive = { enabled = true, shade = "dark", percentage = 0.08 },
      styles = { comments = { "italic" }, keywords = { "italic" }, functions = { "bold" } },
      integrations = { dap = true, dap_ui = true, treesitter = true, treesitter_context = true },
      custom_highlights = function(c)
        return {
          FloatBorder = { fg = c.lavender, bg = c.mantle },
          WinSeparator = { fg = c.surface1, bg = c.base },
          SnacksDashboardHeader = { fg = c.lavender, bold = true },
          SnacksDashboardKey = { fg = c.peach, bold = true },
          SnacksDashboardDesc = { fg = c.text },
          TreesitterContext = { bg = c.mantle },
          TreesitterContextLineNumber = { fg = c.mauve, bg = c.mantle },
          DapStoppedLine = { bg = "#293b35" },
          DapBreakpoint = { fg = c.red },
          DapStopped = { fg = c.green },
        }
      end,
    },
  },
  { "LazyVim/LazyVim", opts = { colorscheme = "catppuccin-mocha" } },
  {
    "nvim-lualine/lualine.nvim",
    opts = { options = {
      theme = "catppuccin",
      section_separators = { left = "", right = "" },
      component_separators = { left = "│", right = "│" },
    } },
  },
  {
    "akinsho/bufferline.nvim",
    opts = { options = {
      always_show_bufferline = true,
      separator_style = "slant",
      show_buffer_close_icons = false,
      show_close_icon = false,
      diagnostics = "nvim_lsp",
    } },
  },
  {
    "folke/snacks.nvim",
    opts = {
      dashboard = { preset = { header = [[
     ███╗   ██╗███████╗ ██████╗ ██╗   ██╗██╗███╗   ███╗
     ████╗  ██║██╔════╝██╔═══██╗██║   ██║██║████╗ ████║
     ██╔██╗ ██║█████╗  ██║   ██║██║   ██║██║██╔████╔██║
     ██║╚██╗██║██╔══╝  ██║   ██║╚██╗ ██╔╝██║██║╚██╔╝██║
     ██║ ╚████║███████╗╚██████╔╝ ╚████╔╝ ██║██║ ╚═╝ ██║
     ╚═╝  ╚═══╝╚══════╝ ╚═════╝   ╚═══╝  ╚═╝╚═╝     ╚═╝

                 A I   E N G I N E E R I N G
                  Python · Agents · Experiments
]] } },
      indent = { enabled = true, animate = { enabled = false } },
      picker = { layout = { preset = "default" } },
      styles = { notification = { border = "rounded" }, input = { border = "rounded" } },
    },
  },
  {
    "nvim-treesitter/nvim-treesitter",
    opts = { highlight = { enable = true }, indent = { enable = true }, folds = { enable = true } },
  },
  {
    "nvim-treesitter/nvim-treesitter-context",
    event = "LazyFile",
    opts = { max_lines = 3, min_window_height = 20, multiline_threshold = 1, mode = "cursor" },
    keys = {
      { "[x", function() require("treesitter-context").go_to_context(vim.v.count1) end, desc = "Jump to enclosing function" },
    },
  },
  {
    "rcarriga/nvim-dap-ui",
    opts = {
      layouts = {
        {
          position = "left", size = 38,
          elements = {
            { id = "scopes", size = 0.4 },
            { id = "watches", size = 0.2 },
            { id = "stacks", size = 0.25 },
            { id = "breakpoints", size = 0.15 },
          },
        },
        {
          position = "bottom", size = 12,
          elements = { { id = "repl", size = 0.6 }, { id = "console", size = 0.4 } },
        },
      },
      floating = { border = "rounded", max_width = 0.85, max_height = 0.8 },
      render = { indent = 2, max_value_lines = 30 },
    },
  },
  {
    "mfussenegger/nvim-dap",
    keys = {
      { "<F9>", function() require("dap").toggle_breakpoint() end, desc = "Debug: toggle breakpoint" },
      { "<S-F5>", function() require("dap").terminate() end, desc = "Debug: stop" },
    },
  },
  { "theHamsta/nvim-dap-virtual-text", opts = { commented = true, highlight_changed_variables = true } },
}
