local result = {}
local function check(name, fn)
  local ok, detail = pcall(fn)
  result[name] = { ok = ok, detail = tostring(detail) }
end
vim.cmd("doautocmd User VeryLazy")
check("theme", function()
  assert(vim.g.colors_name == "catppuccin-mocha", tostring(vim.g.colors_name))
  assert(require("catppuccin").options.integrations.dap_ui)
  local border = vim.api.nvim_get_hl(0, { name = "FloatBorder", link = false })
  assert(border.fg, "No border color")
  return vim.g.colors_name
end)
check("dashboard", function()
  Snacks.dashboard()
  assert(table.concat(vim.api.nvim_buf_get_lines(0, 0, -1, false), "\n"):find("A I   E N G I N E E R I N G", 1, true))
  return "Neovim banner rendered"
end)
local sample = vim.fn.stdpath("config") .. "/debug_check.py"
vim.fn.writefile({ "value = 20", "answer = value + 22", "print(answer)" }, sample)
vim.cmd.edit(sample)
check("treesitter", function()
  require("lazy").load({ plugins = { "nvim-treesitter", "nvim-treesitter-context" } })
  vim.treesitter.start(0, "python")
  assert(vim.treesitter.get_parser(0, "python"):parse()[1])
  assert(require("treesitter-context").enabled())
  return "Python highlighting and sticky context enabled"
end)
check("debugger", function()
  require("lazy").load({ plugins = { "nvim-dap", "nvim-dap-python", "nvim-dap-ui" } })
  local dap = require("dap")
  local stopped = false
  dap.listeners.after.event_stopped["setup_check"] = function() stopped = true end
  local config = vim.deepcopy(dap.configurations.python[1])
  config.program = sample
  config.pythonPath = require("ai_engineering.python").executable()
  config.stopOnEntry = true
  config.console = "internalConsole"
  dap.run(config)
  assert(vim.wait(25000, function() return stopped end, 100), "Debugpy did not stop at entry")
  local session = dap.session()
  assert(session and session.stopped_thread_id, "No stopped Python thread")
  assert(#vim.api.nvim_list_wins() > 2, "Debugger panels did not open")
  dap.listeners.after.event_stopped["setup_check"] = nil
  dap.terminate()
  vim.wait(5000, function() return dap.session() == nil end, 100)
  require("dapui").close()
  return "Real Python debugpy session launched and paused; panels opened"
end)
vim.cmd("silent! bwipeout!")
vim.fn.delete(sample)
result.messages = vim.fn.execute("messages")
vim.fn.writefile({ vim.json.encode(result) }, vim.fn.stdpath("config") .. "/appearance-check.json")
for name, info in pairs(result) do
  if type(info) == "table" then print(name .. ": " .. tostring(info.ok) .. " " .. info.detail) end
end
