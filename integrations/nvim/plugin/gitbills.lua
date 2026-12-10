if vim.g.loaded_gitbills then
  return
end
vim.g.loaded_gitbills = true

vim.api.nvim_create_user_command('GitBillsPreflight', function(cmd_opts)
  require('gitbills').preflight({ open_qf = cmd_opts.bang })
end, {
  bang = true,
  desc = 'Run offline gitbills preflight, fill quickfix, and show summary float',
})

vim.api.nvim_create_user_command('GitBillsReceipt', function(cmd_opts)
  local arg = cmd_opts.args and cmd_opts.args:match('^%s*(.-)%s*$') or ''
  require('gitbills').receipt({ pr = arg ~= '' and arg or nil })
end, {
  nargs = '?',
  desc = 'Show GitBills Markdown receipt in float and yank to clipboard register',
})
