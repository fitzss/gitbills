-- Zero-dependency Neovim 0.10+ plugin for GitBills preflight & PR receipts.
local M = {}

M.DEFAULT_CMD = { 'uvx', '--from', 'gitbills==0.20.1', 'gitbills' }

local state = {
  cmd = { 'uvx', '--from', 'gitbills==0.20.1', 'gitbills' },
  args = {},
  in_flight = false,
}

local function copy_list(list)
  local out = {}
  if type(list) ~= 'table' then
    return out
  end
  for i = 1, #list do
    out[i] = tostring(list[i])
  end
  return out
end

function M.setup(opts)
  opts = opts or {}
  if opts.cmd ~= nil then
    assert(type(opts.cmd) == 'table' and #opts.cmd >= 1, 'gitbills.setup: cmd must be a non-empty list of strings')
    state.cmd = copy_list(opts.cmd)
  else
    state.cmd = copy_list(M.DEFAULT_CMD)
  end
  if opts.args ~= nil then
    assert(type(opts.args) == 'table', 'gitbills.setup: args must be a list of strings')
    state.args = copy_list(opts.args)
  else
    state.args = {}
  end
  return M.get_config()
end

function M.get_config()
  return {
    cmd = copy_list(state.cmd),
    args = copy_list(state.args),
  }
end

function M.is_running()
  return state.in_flight
end

function M._reset_state_for_test()
  state.in_flight = false
  state.cmd = copy_list(M.DEFAULT_CMD)
  state.args = {}
end

function M.build_command(subcmd_args, cfg)
  local conf = cfg or M.get_config()
  local argv = copy_list(conf.cmd)
  for i = 1, #(subcmd_args or {}) do
    argv[#argv + 1] = tostring(subcmd_args[i])
  end
  for i = 1, #(conf.args or {}) do
    argv[#argv + 1] = tostring(conf.args[i])
  end
  return argv
end

function M.parse_origin_repo(remote_url)
  if type(remote_url) ~= 'string' then
    return nil, 'origin remote URL is empty'
  end
  local s = remote_url:match('^%s*(.-)%s*$')
  s = s:gsub('%.git$', '')
  local owner, repo = s:match('^https://github%.com/([A-Za-z0-9][A-Za-z0-9%-]*)/([A-Za-z0-9%._%-]+)$')
  if not owner then
    owner, repo = s:match('^git@github%.com:([A-Za-z0-9][A-Za-z0-9%-]*)/([A-Za-z0-9%._%-]+)$')
  end
  if not owner then
    owner, repo = s:match('^ssh://git@github%.com/([A-Za-z0-9][A-Za-z0-9%-]*)/([A-Za-z0-9%._%-]+)$')
  end
  if not owner or not repo then
    return nil, 'origin remote is not a GitHub repository URL: ' .. s
  end
  return owner .. '/' .. repo, nil
end

local function severity_to_qf_type(sev)
  local s = tostring(sev or ''):lower()
  if s == 'critical' or s == 'high' or s == 'error' or s == 'block' then
    return 'E'
  end
  if s == 'medium' or s == 'warning' or s == 'warn' then
    return 'W'
  end
  return 'I'
end

local function collect_raw_findings(report)
  local out = {}
  if type(report) ~= 'table' then
    return out
  end
  if type(report.findings) == 'table' then
    for i = 1, #report.findings do
      out[#out + 1] = report.findings[i]
    end
  end
  if type(report.signals) == 'table' and #out == 0 then
    for i = 1, #report.signals do
      out[#out + 1] = report.signals[i]
    end
  end
  return out
end

function M.findings_to_qf(report)
  local qf_items = {}
  local float_only = {}
  local findings = collect_raw_findings(report)
  for i = 1, #findings do
    local f = findings[i]
    if type(f) == 'table' then
      local path = f.path or f.file
      local severity = tostring(f.severity or 'info')
      local source = tostring(f.source or f.category or 'preflight')
      local rule = tostring(f.rule or f.id or 'finding')
      local remediation = tostring(f.remediation or f.message or f.fix or '')
      local text = string.format('%s %s %s: %s', severity, source, rule, remediation)
      if type(path) == 'string' and path ~= '' then
        local lnum = tonumber(f.line or f.lnum) or 1
        if lnum < 1 then
          lnum = 1
        end
        local col = tonumber(f.col or f.column) or 1
        if col < 1 then
          col = 1
        end
        qf_items[#qf_items + 1] = {
          filename = path,
          lnum = lnum,
          col = col,
          type = severity_to_qf_type(severity),
          text = text,
          display = string.format('%s:%d: %s', path, lnum, text),
        }
      else
        float_only[#float_only + 1] = text
      end
    end
  end
  return qf_items, float_only
end

function M.format_preflight_float(report, qf_items, float_only)
  report = type(report) == 'table' and report or {}
  qf_items = qf_items or {}
  float_only = float_only or {}
  local verdict = tostring(report.verdict or 'unknown')
  local grade = tostring(report.grade or '-')
  local risk = report.security_risk_score or (report.security and report.security.risk_score) or 0
  local slop = report.slop_score or (report.slop and report.slop.score) or 0
  local total = #qf_items + #float_only

  local lines = {
    'GitBills Preflight',
    string.format('Verdict: %s  |  Grade: %s', verdict, grade),
    string.format('Security risk: %s/100  |  Slop: %s/100', tostring(risk), tostring(slop)),
    string.format('Findings: %d total (%d quickfix, %d float-only)', total, #qf_items, #float_only),
  }
  if #float_only > 0 then
    lines[#lines + 1] = ''
    lines[#lines + 1] = 'Non-file findings:'
    for i = 1, #float_only do
      lines[#lines + 1] = '  - ' .. float_only[i]
    end
  end
  return lines
end

function M.select_register(has_clipboard)
  if has_clipboard then
    return '+'
  end
  return '"'
end

local function has_system_clipboard()
  if vim and vim.fn and vim.fn.has then
    return vim.fn.has('clipboard') == 1
  end
  return false
end

local function open_float(title, lines)
  local buf = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, lines)
  vim.bo[buf].modifiable = false
  vim.bo[buf].bufhidden = 'wipe'
  vim.keymap.set('n', 'q', '<cmd>close<cr>', { buffer = buf, silent = true })
  vim.keymap.set('n', '<Esc>', '<cmd>close<cr>', { buffer = buf, silent = true })

  local max_w = #title + 4
  for i = 1, #lines do
    if #lines[i] > max_w then
      max_w = #lines[i]
    end
  end
  local ui_w = (vim.o and vim.o.columns) or 100
  local ui_h = (vim.o and vim.o.lines) or 30
  local width = math.min(math.max(max_w + 2, 40), math.max(ui_w - 6, 40))
  local height = math.min(math.max(#lines, 3), math.max(ui_h - 6, 4))
  local row = math.max(math.floor((ui_h - height) / 2) - 1, 0)
  local col = math.max(math.floor((ui_w - width) / 2), 0)

  return vim.api.nvim_open_win(buf, true, {
    relative = 'editor',
    width = width,
    height = height,
    row = row,
    col = col,
    style = 'minimal',
    border = 'rounded',
    title = ' ' .. title .. ' ',
    title_pos = 'center',
  })
end

local function notify(msg, level)
  vim.notify(msg, level or vim.log.levels.INFO, { title = 'GitBills' })
end

local function resolve_repo_root(cb)
  local cwd = (vim.fn and vim.fn.getcwd and vim.fn.getcwd()) or '.'
  vim.system({ 'git', 'rev-parse', '--show-toplevel' }, { cwd = cwd, text = true }, function(res)
    vim.schedule(function()
      if res.code == 0 and type(res.stdout) == 'string' then
        local root = res.stdout:match('^%s*(.-)%s*$')
        if root ~= '' then
          cb(root)
          return
        end
      end
      cb(cwd)
    end)
  end)
end

local function split_lines(text)
  local lines = {}
  local s = tostring(text or ''):gsub('\r\n', '\n'):gsub('\n$', '')
  if s == '' then
    return { '' }
  end
  for line in (s .. '\n'):gmatch('(.-)\n') do
    lines[#lines + 1] = line
  end
  return lines
end

function M.preflight(opts)
  opts = opts or {}
  if state.in_flight then
    notify('GitBills: a command is already running; wait for it to finish.', vim.log.levels.WARN)
    return false
  end
  state.in_flight = true
  resolve_repo_root(function(root)
    local argv = M.build_command({ 'preflight', '--json' })
    vim.system(argv, { cwd = root, text = true }, function(res)
      vim.schedule(function()
        state.in_flight = false
        if res.code == 2 then
          local msg = (res.stderr and res.stderr ~= '' and res.stderr) or (res.stdout and res.stdout ~= '' and res.stdout) or 'gitbills preflight exited with code 2'
          notify(msg:match('^%s*(.-)%s*$'), vim.log.levels.ERROR)
          return
        end
        if res.code ~= 0 and res.code ~= 1 then
          local msg = (res.stderr and res.stderr ~= '' and res.stderr) or ('gitbills preflight failed with exit code ' .. tostring(res.code))
          notify(msg:match('^%s*(.-)%s*$'), vim.log.levels.ERROR)
          return
        end
        local ok, report = pcall(vim.json.decode, res.stdout or '')
        if not ok or type(report) ~= 'table' then
          notify('GitBills: failed to parse preflight JSON output.', vim.log.levels.ERROR)
          return
        end
        local qf_items, float_only = M.findings_to_qf(report)
        vim.fn.setqflist({}, 'r', { title = 'GitBills Preflight', items = qf_items })
        local lines = M.format_preflight_float(report, qf_items, float_only)
        open_float('GitBills Preflight', lines)
        if opts.open_qf and #qf_items > 0 then
          vim.cmd('copen')
        end
      end)
    end)
  end)
  return true
end

function M.receipt(opts)
  opts = opts or {}
  if state.in_flight then
    notify('GitBills: a command is already running; wait for it to finish.', vim.log.levels.WARN)
    return false
  end
  local pr_num = nil
  if opts.pr ~= nil then
    local s = tostring(opts.pr):match('^%s*(.-)%s*$')
    if not s:match('^[1-9][0-9]*$') then
      notify('GitBillsReceipt: PR number must be a positive integer.', vim.log.levels.ERROR)
      return false
    end
    pr_num = s
  end
  state.in_flight = true

  local function run_receipt(root, subcmd_args)
    local argv = M.build_command(subcmd_args)
    vim.system(argv, { cwd = root, text = true }, function(res)
      vim.schedule(function()
        state.in_flight = false
        if res.code == 2 then
          local msg = (res.stderr and res.stderr ~= '' and res.stderr) or (res.stdout and res.stdout ~= '' and res.stdout) or 'gitbills exited with code 2'
          notify(msg:match('^%s*(.-)%s*$'), vim.log.levels.ERROR)
          return
        end
        if res.code ~= 0 and res.code ~= 1 then
          local msg = (res.stderr and res.stderr ~= '' and res.stderr) or ('gitbills failed with exit code ' .. tostring(res.code))
          notify(msg:match('^%s*(.-)%s*$'), vim.log.levels.ERROR)
          return
        end
        local receipt_text = tostring(res.stdout or ''):match('^%s*(.-)%s*$')
        local reg = M.select_register(has_system_clipboard())
        vim.fn.setreg(reg, receipt_text)
        open_float('GitBills Receipt', split_lines(receipt_text))
        notify('GitBills receipt copied to register ' .. reg, vim.log.levels.INFO)
      end)
    end)
  end

  resolve_repo_root(function(root)
    if not pr_num then
      run_receipt(root, { 'preflight', '--markdown' })
      return
    end
    vim.system({ 'git', 'remote', 'get-url', 'origin' }, { cwd = root, text = true }, function(r)
      vim.schedule(function()
        if r.code ~= 0 then
          state.in_flight = false
          notify('GitBillsReceipt: could not read git origin remote.', vim.log.levels.ERROR)
          return
        end
        local repo, err = M.parse_origin_repo(r.stdout)
        if not repo then
          state.in_flight = false
          notify('GitBillsReceipt: ' .. tostring(err), vim.log.levels.ERROR)
          return
        end
        run_receipt(root, { 'receipt', repo .. '#' .. pr_num, '--markdown' })
      end)
    end)
  end)
  return true
end

return M
