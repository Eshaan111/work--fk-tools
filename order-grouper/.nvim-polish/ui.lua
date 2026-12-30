return {
  { "folke/which-key.nvim", opts = { preset = "helix", spec = {
    { "<leader>a", group = "AI assistants" },
    { "<leader>p", group = "Python" },
    { "<leader>m", group = "Jupyter / Molten" },
  } } },
  { "folke/snacks.nvim", opts = {
    dashboard = {
      sections = {
        { section = "header" },
        { section = "keys", gap = 1, padding = 1 },
        { icon = " ", key = "a", desc = "Codex assistant", action = function() require("sidekick.cli").toggle({ name = "codex", focus = true }) end },
        { icon = " ", key = "v", desc = "Select Python environment", action = ":VenvSelect" },
        { section = "recent_files", limit = 5, padding = 1 },
        { section = "startup" },
      },
    },
    picker = { sources = {
      files = { exclude = { "**/.venv/**", "**/venv/**", "**/__pycache__/**", "**/node_modules/**", "**/.mypy_cache/**", "**/.ruff_cache/**" } },
      grep = { exclude = { "**/.venv/**", "**/venv/**", "**/__pycache__/**", "**/node_modules/**" } },
    } },
  } },
}
