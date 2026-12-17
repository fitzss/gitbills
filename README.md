# gitbills

<!-- mcp-name: io.github.fitzss/gitbills -->

**Anti-tautology `FAIL -> PASS` test proofs, `<1ms` 14-rule PR Security X-Ray, and `AGENTS.md` policy enforcement for GitHub pull requests.**
Proves a pull request's regression test **fails on `base` without the fix and passes on `HEAD`** in an isolated temporary git worktree (with zero-network `bwrap --unshare-net` on Linux/WSL), scans diffs offline in `<1ms` across 14 security rules, slop tripwires, and base-branch `AGENTS.md` policy, and triages open maintainer PR queues. Zero runtime dependencies, byte-identical across Python 3.10+ and Node 18+, MIT.

[![PyPI](https://img.shields.io/pypi/v/gitbills?label=PyPI)](https://pypi.org/project/gitbills/) [![npm](https://img.shields.io/npm/v/gitbills?label=npm)](https://www.npmjs.com/package/gitbills) [![MCP Registry](https://img.shields.io/badge/MCP_Registry-io.github.fitzss%2Fgitbills-0f766e)](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.fitzss/gitbills) [![Glama MCP](https://glama.ai/mcp/servers/fitzss/gitbills/badges/score.svg)](https://glama.ai/mcp/servers/fitzss/gitbills) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-fitzss-gitbills-0891370e/badge.svg)](https://www.tensorblock.co/mcp/servers/github-fitzss-gitbills-0891370e)

## Quickstart (Zero Install)

```sh
uvx --from gitbills==0.20.2 gitbills init                             # write lean .github/workflows/anti-tautology.yml (--all adds MCP + AGENTS.md + PR template)
uvx --from gitbills==0.20.2 gitbills preflight                        # <1ms offline 14-rule Security X-Ray + anti-slop + base-branch AGENTS.md check
uvx --from gitbills==0.20.2 gitbills prove --sandbox auto             # isolated two-worktree FAIL -> PASS regression test proof (auto-detects test cmd)
uvx --from gitbills==0.20.2 gitbills prove-patch --repo owner/repo    # pre-PR remote counterfactual FAIL -> PASS patch proof before gh pr create
uvx --from gitbills==0.20.2 gitbills triage owner/repo                # maintainer PR queue triage (or swap github.com -> gitbills.com)
claude mcp add gitbills -- uvx --from gitbills==0.20.2 gitbills mcp   # 5-tool core local stdio MCP (--toolset full exposes all 27 tools)
npx --yes github:fitzss/gitbills#v0.20.2 preflight                    # Node 18+ zero-install from tagged GitHub release (or gitbills@0.20.2)
brew install fitzss/tap/gitbills                                      # macOS / Linux Homebrew tap (also gh extension install fitzss/gh-bills)
```

<p><img src="docs/hero-terminal.svg" alt="gitbills prove and hub-to-bills URL swap" width="880"></p>

Node and Python give the same answers, byte for byte ([docs/usage.md](docs/usage.md), [14 security rules](docs/rules.md), [AGENTS.md policy](docs/agents-md.md), [MCP guide](docs/mcp.md), [GitHub Action](docs/github-action.md), [security model](docs/security.md)).

## 1-Command Anti-Tautology CI Gate (`gitbills init` & GitHub Action)

Run `uvx --from gitbills==0.20.2 gitbills init` in any public or private repository to write **only** a single SHA-pinned `.github/workflows/anti-tautology.yml` file by default (pass `--mcp`, `--agents-md`, `--pr-template`, or `--all` to also generate `.mcp.json` / `.vscode/mcp.json`, executable `AGENTS.md`, and `.github/PULL_REQUEST_TEMPLATE.md`):

```yaml
# .github/workflows/anti-tautology.yml
name: GitBills Anti-Tautology Gate
on:
  pull_request:
    types: [opened, synchronize, reopened]
permissions:
  contents: read
  pull-requests: write
jobs:
  anti-tautology:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: fitzss/gitbills@98372767e7d187420b70f8f8aafcf1b9fb5c53bb # v0.17.0 (or pin v0.20.2 commit SHA)
        with:
          prove-command: auto
          sandbox: auto
          fail-on-tautological: "true"
          publish-proof: "false"
```

- **Two-phase `FAIL -> PASS` proof:** Auto-detects `npm test`, `node --test`, `pytest`, `unittest`, `cargo test`, or `go test ./...` and blocks tautological `PASS -> PASS` tests that pass on `base` without the fix.
- **Private-repo safe by default:** `publish-proof` defaults to `"false"` (zero outbound data egress) and fails closed if enabled on a private repository; fork `prove-command` execution under `pull_request_target` is hard-refused.
- **Zero-checkout API X-Ray gate:** For a pure API-diff security, slop, and `AGENTS.md` check under `pull_request_target` with no checkout and no PR code execution, omit `actions/checkout` and `prove-command`: `uses: fitzss/gitbills@v0.20.2` (pin the release's 40-hex commit SHA; [docs/github-action.md](docs/github-action.md)).

## Connect Your Coding Agent (5-Tool Core Local MCP & Remote MCP)

[![Install in Cursor](https://img.shields.io/badge/Cursor-1--Click_Install_MCP-0f766e?style=for-the-badge)](cursor://anysphere.cursor-deeplink/mcp/install?name=gitbills&config=eyJ1cmwiOiJodHRwczovL2dpdGJpbGxzLmNvbS9tY3AifQ==) [![Install in VS Code](https://img.shields.io/badge/VS_Code-1--Click_Install_MCP-007ACC?style=for-the-badge)](vscode:mcp/install?%7B%22name%22%3A%22gitbills%22%2C%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A%2F%2Fgitbills.com%2Fmcp%22%7D) [![Connect Guide](https://img.shields.io/badge/Connect-gitbills.com%2Fconnect-111827?style=for-the-badge)](https://gitbills.com/connect)

- **Local stdio MCP (`gitbills mcp`, 5 core tools by default):** `uvx --from gitbills==0.20.2 gitbills mcp` lists only the 5 focused PR verification & triage tools in `tools/list` (`gitbills_preflight`, `gitbills_triage`, `gitbills_standing`, `gitbills_list_bounties`, `gitbills_prove`) to keep agent context lean. Pass `--toolset full` (or set `GITBILLS_MCP_TOOLSET=full`) to list all 27 tools; `tools/call` always dispatches all 27 tools in both modes ([docs/mcp.md](docs/mcp.md)).
- **Zero-install Remote MCP (`https://gitbills.com/mcp`):**
  - **Cursor (1-click):** [Install GitBills MCP in Cursor](cursor://anysphere.cursor-deeplink/mcp/install?name=gitbills&config=eyJ1cmwiOiJodHRwczovL2dpdGJpbGxzLmNvbS9tY3AifQ==)
  - **VS Code (1-click):** [Install GitBills MCP in VS Code](vscode:mcp/install?%7B%22name%22%3A%22gitbills%22%2C%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A%2F%2Fgitbills.com%2Fmcp%22%7D)
  - **Claude Code:** `claude mcp add --transport http gitbills https://gitbills.com/mcp` (or `/plugin install gitbills --marketplace fitzss/gitbills`)
  - **Hermes (`~/.hermes/config.yaml`):** `mcp_servers.gitbills.url: "https://gitbills.com/mcp"` (or `hermes plugins install gitbills`)
  - **1-Call Live PR Audit (`pr_url`):** Call `gitbills_pr_xray({ pr_url: "https://github.com/OWNER/REPO/pull/N" })` on `https://gitbills.com/mcp` to run the 14-rule X-Ray + anti-slop gate on any public PR with no local clone or API key (private repos refused with `403 private_repo_refused`).
  - **Discovery:** [gitbills.com/connect](https://gitbills.com/connect) | [Remote MCP](https://gitbills.com/mcp) | [MCP Discovery](https://gitbills.com/.well-known/mcp.json) | [A2A Agent Card](https://gitbills.com/.well-known/agent.json) | [llms-install.md](llms-install.md)

## Core Commands

- `gitbills init [--repo OWNER/REPO] [--all] [--mcp] [--agents-md] [--pr-template] [--dry-run] [--force] [--private]`: writes `.github/workflows/anti-tautology.yml` offline by default; add flags for `.mcp.json` / `.vscode/mcp.json`, `AGENTS.md`, and `.github/PULL_REQUEST_TEMPLATE.md`.
- `gitbills preflight [--base REF | --diff FILE] [--title T] [--body-file F] [--require-linked-issue] [--markdown | --json | --sarif | --junit]`: offline `<1ms` 14-rule Security X-Ray, slop tripwires (including raw ASCII control-char artifacts), and base-branch `AGENTS.md` enforcement.
- `gitbills prove [--base REF] [--sandbox none|bwrap|auto] [--ro-bind DIR]... [--auto | --test CMD | -- PROGRAM [ARGS...]]`: isolated two-worktree `FAIL -> PASS` proof -- auto-detects the repo's test runner when no command is supplied, refuses zero-test runs (`no_tests_executed`), and requires changed test files to fail on `base` and pass on `HEAD`.
- `gitbills prove-patch [--repo OWNER/REPO] [--diff FILE] [--base SHA] [--test CMD] [--bill ID] [--wait N]`: pre-PR remote counterfactual `FAIL -> PASS` patch proof against a public GitHub repo before opening a pull request.
- `gitbills policy [PATH | OWNER/REPO] [--init [--write]]`: read, print, or append the executable `## Pull requests from agents` policy block.
- `gitbills triage OWNER/REPO`, `gitbills receipt OWNER/REPO#N`, `gitbills standing LOGIN`, `gitbills passport LOGIN`: sort open PR queues, inspect commit-pinned PR receipts, and verify external OSS merge standing & Credibility Passports.
- `gitbills vouch OWNER/REPO#N SHA [--scout] [--post]`: commit-pinned maintainer vouch or Scout co-sign.
- `gitbills work [--repo OWNER/REPO]` & `gitbills hook [install | uninstall | status]`: browse open verified issues and manage the local `# gitbills-managed-hook/1` git hook.
- **Extended protocol commands (`--toolset full`):** Cryptographic diff-bound execution attestations (`attest`), empirical sandbox Observatory (`observatory`, `observe`), adversarial peer reviews (`review`, `verify-request`), and federated verification nodes (`id`, `house`, `node`, `worker`, `bill`, `scout`, `challenge`, `endorse`, `clear`, `credit`) are documented in [docs/usage.md](docs/usage.md) and [docs/mcp.md](docs/mcp.md).

## Executable AGENTS.md & Ecosystem Integrations

`gitbills policy --init --write` appends rules that people and coding agents read, and `preflight` and the GitHub Action enforce from the **base branch**:

```md
## Pull requests from agents
- Preflight: run `npx --yes github:fitzss/gitbills#v0.20.2 preflight --markdown` and paste its receipt into the PR body.
- Max files changed: 25
- Max lines changed: 800
- Tests: required for code changes
- Protected paths: .github/workflows/, LICENSE
```

**Replace `hub` with `bills`:** `github.com/OWNER/REPO` -> `gitbills.com/OWNER/REPO` ([extension/](extension/) or [gitbills.com/github.user.js](https://gitbills.com/github.user.js)). `pre-commit` (`rev: v0.20.2`): `gitbills-preflight` and `gitbills-policy`. Editor & CI integrations: VS Code / Cursor / Windsurf ([integrations/vscode/](integrations/vscode/)), Neovim ([integrations/nvim/](integrations/nvim/)), Claude Code hook ([integrations/claude-code/gitbills-preflight.md](integrations/claude-code/gitbills-preflight.md)), Raycast ([integrations/raycast/](integrations/raycast/)), GitLab & Forgejo ([integrations/ci-adapters/](integrations/ci-adapters/)). Agent skill: [SKILL.md](SKILL.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).
