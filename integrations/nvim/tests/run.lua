-- Headless test suite for integrations/nvim (Neovim 0.10/0.11 + LuaJIT fallback).
local script_path = debug.getinfo(1, 'S').source:sub(2)
local tests_dir = script_path:match('^(.*)[/\\][^/\\]+$') or 'integrations/nvim/tests'
local plugin_root = tests_dir:gsub('[/\\]tests$', '')
package.path = plugin_root .. '/lua/?.lua;' .. plugin_root .. '/lua/?/init.lua;' .. package.path

local function read_file(p)
  local f, err = io.open(p, 'r')
  assert(f, 'could not open ' .. p .. ': ' .. tostring(err))
  local data = f:read('*a')
  f:close()
  return data
end

-- Minimal JSON decoder for standalone LuaJIT runs when vim.json is absent.
local function minimal_json_decode(str)
  local pos = 1
  local function skip_ws()
    pos = str:match('^%s*()', pos)
  end
  local parse_val
  local function parse_str()
    pos = pos + 1
    local out = {}
    while pos <= #str do
      local c = str:sub(pos, pos)
      if c == '"' then
        pos = pos + 1
        return table.concat(out)
      elseif c == '\\' then
        pos = pos + 1
        local e = str:sub(pos, pos)
        if e == 'n' then out[#out + 1] = '\n'
        elseif e == 't' then out[#out + 1] = '\t'
        elseif e == 'r' then out[#out + 1] = '\r'
        else out[#out + 1] = e end
        pos = pos + 1
      else
        out[#out + 1] = c
        pos = pos + 1
      end
    end
    error('unterminated string')
  end
  local function parse_num()
    local s, e = str:find('^%-?[0-9]+%.?[0-9]*', pos)
    pos = e + 1
    return tonumber(str:sub(s, e))
  end
  local function parse_arr()
    pos = pos + 1
    local arr = {}
    skip_ws()
    if str:sub(pos, pos) == ']' then pos = pos + 1; return arr end
    while true do
      arr[#arr + 1] = parse_val()
      skip_ws()
      local c = str:sub(pos, pos)
      if c == ']' then pos = pos + 1; return arr end
      assert(c == ',')
      pos = pos + 1
    end
  end
  local function parse_obj()
    pos = pos + 1
    local obj = {}
    skip_ws()
    if str:sub(pos, pos) == '}' then pos = pos + 1; return obj end
    while true do
      skip_ws()
      local k = parse_str()
      skip_ws()
      assert(str:sub(pos, pos) == ':')
      pos = pos + 1
      obj[k] = parse_val()
      skip_ws()
      local c = str:sub(pos, pos)
      if c == '}' then pos = pos + 1; return obj end
      assert(c == ',')
      pos = pos + 1
    end
  end
  parse_val = function()
    skip_ws()
    local c = str:sub(pos, pos)
    if c == '"' then return parse_str()
    elseif c == '{' then return parse_obj()
    elseif c == '[' then return parse_arr()
    elseif str:sub(pos, pos + 3) == 'true' then pos = pos + 4; return true
    elseif str:sub(pos, pos + 4) == 'false' then pos = pos + 5; return false
    elseif str:sub(pos, pos + 3) == 'null' then pos = pos + 4; return nil
    else return parse_num() end
  end
  return parse_val()
end

local orig_vim = _G.vim
local recorded = {}

local function install_mock_vim(opts)
  opts = opts or {}
  recorded = {
    system_calls = {},
    notifications = {},
    qf = nil,
    cmds = {},
    regs = {},
    floats = {},
    pending_callbacks = {},
  }
  local bufs = {}
  local next_buf = 1
  local bo_proxy = setmetatable({}, {
    __index = function(_, b)
      bufs[b] = bufs[b] or {}
      return bufs[b]
    end,
  })
  _G.vim = {
    log = { levels = { INFO = 2, WARN = 3, ERROR = 4 } },
    o = { columns = 120, lines = 40 },
    bo = bo_proxy,
    json = { decode = (orig_vim and orig_vim.json and orig_vim.json.decode) or minimal_json_decode },
    schedule = function(fn) fn() end,
    notify = function(msg, level)
      recorded.notifications[#recorded.notifications + 1] = { msg = msg, level = level }
    end,
    cmd = function(c)
      recorded.cmds[#recorded.cmds + 1] = c
    end,
    keymap = { set = function() end },
    fn = {
      getcwd = function() return '/tmp/fake-repo' end,
      has = function(feat)
        if feat == 'clipboard' then return opts.has_clipboard and 1 or 0 end
        return 0
      end,
      setqflist = function(_, mode, what)
        recorded.qf = { mode = mode, what = what }
      end,
      setreg = function(reg, val)
        recorded.regs[reg] = val
      end,
    },
    api = {
      nvim_create_buf = function()
        local id = next_buf
        next_buf = next_buf + 1
        bufs[id] = { lines = {} }
        return id
      end,
      nvim_buf_set_lines = function(buf, _, _, _, lines)
        bufs[buf].lines = lines
      end,
      nvim_open_win = function(buf, enter, win_opts)
        recorded.floats[#recorded.floats + 1] = { buf = buf, enter = enter, opts = win_opts, lines = bufs[buf].lines }
        return #recorded.floats
      end,
    },
    system = function(argv, sys_opts, cb)
      recorded.system_calls[#recorded.system_calls + 1] = { argv = argv, opts = sys_opts }
      local resp = opts.handler(argv, sys_opts)
      if opts.defer then
        recorded.pending_callbacks[#recorded.pending_callbacks + 1] = function() cb(resp) end
      else
        cb(resp)
      end
    end,
  }
end

local gb = require('gitbills')
local passed = 0
local function test(name, fn)
  gb._reset_state_for_test()
  fn()
  passed = passed + 1
  print('ok ' .. tostring(passed) .. ' - ' .. name)
end

local clean_json = read_file(tests_dir .. '/fixtures/preflight_clean.json')
local findings_json = read_file(tests_dir .. '/fixtures/preflight_findings.json')

test('setup defaults to pinned uvx 0.19.0 and supports custom cmd/args', function()
  local cfg = gb.get_config()
  assert(cfg.cmd[1] == 'uvx' and cfg.cmd[3] == 'gitbills==0.19.0', 'default cmd must pin 0.19.0')
  assert(#cfg.args == 0)
  local custom = gb.setup({ cmd = { 'npx', '--yes', 'github:fitzss/gitbills#v0.19.0' }, args = { '--base', 'origin/main' } })
  assert(custom.cmd[1] == 'npx')
  assert(custom.args[1] == '--base' and custom.args[2] == 'origin/main')
  local argv = gb.build_command({ 'preflight', '--json' })
  assert(#argv == 7)
  assert(argv[4] == 'preflight' and argv[5] == '--json' and argv[6] == '--base' and argv[7] == 'origin/main')
end)

test('parse_origin_repo parses HTTPS, SSH, and ssh:// GitHub URLs and rejects non-GitHub', function()
  assert(gb.parse_origin_repo('https://github.com/fitzss/gitbills.git') == 'fitzss/gitbills')
  assert(gb.parse_origin_repo('https://github.com/fitzss/gitbills') == 'fitzss/gitbills')
  assert(gb.parse_origin_repo('git@github.com:fitzss/gitbills.git') == 'fitzss/gitbills')
  assert(gb.parse_origin_repo('ssh://git@github.com/fitzss/gitbills.git') == 'fitzss/gitbills')
  local repo, err = gb.parse_origin_repo('https://gitlab.com/fitzss/gitbills.git')
  assert(repo == nil and type(err) == 'string')
end)

test('findings_to_qf splits file findings into quickfix and non-file findings into float-only', function()
  install_mock_vim({})
  local decoded = vim.json.decode(findings_json)
  local qf, float_only = gb.findings_to_qf(decoded)
  assert(#qf == 2, 'expected 2 quickfix items, got ' .. tostring(#qf))
  assert(qf[1].filename == 'src/auth.js' and qf[1].lnum == 42 and qf[1].type == 'E')
  assert(qf[1].display == 'src/auth.js:42: high security hardcoded_secret: Move credential into an environment variable.')
  assert(qf[2].filename == 'integrations/nvim/init.lua' and qf[2].lnum == 1 and qf[2].type == 'W')
  assert(#float_only == 1, 'expected 1 float-only finding')
  assert(float_only[1]:find('missing_linked_issue', 1, true))
  local lines = gb.format_preflight_float(decoded, qf, float_only)
  assert(lines[2]:find('blocked_policy', 1, true))
  assert(lines[4]:find('3 total', 1, true))
end)

test('GitBillsPreflight! populates quickfix, opens float and copen, and appends setup args', function()
  install_mock_vim({
    handler = function(argv)
      if argv[1] == 'git' then
        return { code = 0, stdout = '/tmp/my-repo\n', stderr = '' }
      end
      return { code = 1, stdout = findings_json, stderr = '' }
    end,
  })
  gb.setup({ args = { '--base', 'origin/main' } })
  assert(gb.preflight({ open_qf = true }) == true)
  assert(#recorded.system_calls == 2)
  local gb_call = recorded.system_calls[2]
  assert(gb_call.opts.cwd == '/tmp/my-repo')
  assert(gb_call.argv[#gb_call.argv - 1] == '--base' and gb_call.argv[#gb_call.argv] == 'origin/main')
  assert(recorded.qf and #recorded.qf.what.items == 2)
  assert(#recorded.floats == 1)
  assert(recorded.cmds[1] == 'copen')
end)

test('concurrent run is refused while a command is in flight', function()
  install_mock_vim({
    defer = true,
    handler = function(argv)
      if argv[1] == 'git' then return { code = 0, stdout = '/tmp/r\n', stderr = '' } end
      return { code = 0, stdout = clean_json, stderr = '' }
    end,
  })
  assert(gb.preflight({}) == true)
  assert(gb.is_running() == true)
  assert(gb.preflight({}) == false)
  assert(#recorded.notifications == 1 and recorded.notifications[1].msg:find('already running', 1, true))
  -- Drain deferred callbacks cleanly
  while #recorded.pending_callbacks > 0 do
    local fn = table.remove(recorded.pending_callbacks, 1)
    fn()
  end
  assert(gb.is_running() == false)
end)

test('exit code 2 shows gitbills own error message', function()
  install_mock_vim({
    handler = function(argv)
      if argv[1] == 'git' then return { code = 0, stdout = '/tmp/r\n', stderr = '' } end
      return { code = 2, stdout = '', stderr = 'gitbills preflight: cannot find base branch; pass --base' }
    end,
  })
  assert(gb.preflight({}) == true)
  assert(#recorded.notifications == 1)
  assert(recorded.notifications[1].level == vim.log.levels.ERROR)
  assert(recorded.notifications[1].msg:find('--base', 1, true))
end)

test('GitBillsReceipt copies markdown to + register when clipboard exists and unnamed otherwise', function()
  install_mock_vim({
    has_clipboard = true,
    handler = function(argv)
      if argv[1] == 'git' then return { code = 0, stdout = '/tmp/r\n', stderr = '' } end
      return { code = 0, stdout = '**GitBills preflight:** `ready`, grade `A`\n', stderr = '' }
    end,
  })
  assert(gb.receipt({}) == true)
  assert(recorded.regs['+'] == '**GitBills preflight:** `ready`, grade `A`')
  assert(#recorded.floats == 1)

  install_mock_vim({
    has_clipboard = false,
    handler = function(argv)
      if argv[1] == 'git' then return { code = 0, stdout = '/tmp/r\n', stderr = '' } end
      return { code = 0, stdout = '**GitBills preflight:** `ready`\n', stderr = '' }
    end,
  })
  assert(gb.receipt({}) == true)
  assert(recorded.regs['"'] == '**GitBills preflight:** `ready`')
end)

test('GitBillsReceipt 123 resolves origin remote and fetches PR receipt', function()
  install_mock_vim({
    has_clipboard = true,
    handler = function(argv)
      if argv[1] == 'git' and argv[2] == 'rev-parse' then
        return { code = 0, stdout = '/tmp/r\n', stderr = '' }
      end
      if argv[1] == 'git' and argv[2] == 'remote' then
        return { code = 0, stdout = 'git@github.com:fitzss/gitbills.git\n', stderr = '' }
      end
      return { code = 0, stdout = 'Receipt for fitzss/gitbills#123\n', stderr = '' }
    end,
  })
  assert(gb.receipt({ pr = '123' }) == true)
  local call = recorded.system_calls[3]
  assert(call.argv[5] == 'receipt' and call.argv[6] == 'fitzss/gitbills#123' and call.argv[7] == '--markdown')
  assert(recorded.regs['+'] == 'Receipt for fitzss/gitbills#123')
end)

_G.vim = orig_vim
print(string.format('PASS: %d/%d Neovim plugin tests passed.', passed, passed))
