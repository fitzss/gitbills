# GitBills for Neovim

Zero-dependency Neovim 0.10+ plugin (`vim.system`, no plenary, no nui) that runs
`gitbills preflight` asynchronously, loads file-level findings into the quickfix
list, and copies PR receipts into your clipboard register.

## Installation

### lazy.nvim

```lua
{
  'fitzss/gitbills',
  rtp = 'integrations/nvim',
  config = function()
    require('gitbills').setup({
      -- Default command (pinned to the release):
      -- cmd = { 'uvx', '--from', 'gitbills==0.20.0', 'gitbills' },
      -- Optional extra arguments passed to every invocation:
      -- args = { '--base', 'origin/main' },
    })
  end,
}
```

### Native `:packadd`

Clone or symlink `integrations/nvim` under
`~/.local/share/nvim/site/pack/plugins/opt/gitbills`, then run:

```vim
:packadd gitbills
```

## Commands

- `:GitBillsPreflight` -- runs `gitbills preflight --json` asynchronously at the
  git repository root, fills the quickfix list with every finding that has a
  file path (`path:line: severity source rule: remediation`), and opens a small
  floating window with the verdict, counts, and any non-file findings.
- `:GitBillsPreflight!` -- same as above and opens the quickfix window (`:copen`).
- `:GitBillsReceipt` -- runs `gitbills preflight --markdown`, opens the receipt
  in a floating window, and yanks it to the `+` register (or the unnamed `"`
  register when clipboard support is unavailable).
- `:GitBillsReceipt 123` -- resolves `OWNER/REPO` from the `origin` remote and
  fetches PR #123's receipt via `gitbills receipt OWNER/REPO#123 --markdown`.

## Configuration

```lua
require('gitbills').setup({
  cmd = { 'npx', '--yes', 'github:fitzss/gitbills#v0.20.0' },
  args = { '--base', 'origin/main' },
})
```

Arguments are passed directly to `vim.system` as a list, never through a shell.

## Running Tests

```sh
nvim --headless -l integrations/nvim/tests/run.lua
# Or with LuaJIT when testing pure/mocked logic offline:
luajit integrations/nvim/tests/run.lua
```
