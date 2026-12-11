# Installing the GitBills MCP server (zero-install remote & local stdio)

GitBills needs no API key, no credit card, and no local installation to start. Connect directly to the hosted Remote
Streamable-HTTP MCP server at `https://gitbills.com/mcp` (quick-connect page: `https://gitbills.com/connect`,
discovery: `https://gitbills.com/.well-known/mcp.json`, A2A Agent Card: `https://gitbills.com/.well-known/agent.json`),
or run the local stdio MCP server (`v0.20.1`: 5 core tools by default, or `--toolset full` for all 27 tools).

## 1. Zero-install Remote MCP (Streamable-HTTP -- Recommended)

Hosted endpoint: `https://gitbills.com/mcp` (`transport: streamable-http`, `auth: none` for reads).

- **Cursor (1-click deeplink):**
  `cursor://anysphere.cursor-deeplink/mcp/install?name=gitbills&config=eyJ1cmwiOiJodHRwczovL2dpdGJpbGxzLmNvbS9tY3AifQ==`
- **VS Code (1-click deeplink):**
  `vscode:mcp/install?%7B%22name%22%3A%22gitbills%22%2C%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A%2F%2Fgitbills.com%2Fmcp%22%7D`
- **Claude Code (1 line):**
  ```sh
  claude mcp add --transport http gitbills https://gitbills.com/mcp
  ```
  Or install the native Claude Code plugin (bundled `.mcp.json` + `skills/gitbills/SKILL.md`):
  ```text
  /plugin install gitbills --marketplace fitzss/gitbills
  ```
- **Hermes (`~/.hermes/config.yaml`):**
  ```yaml
  mcp_servers:
    gitbills:
      url: "https://gitbills.com/mcp"
  ```
  Run `pip install mcp` in the Hermes venv if needed, and verify with `hermes mcp test gitbills`.
- **Generic Streamable-HTTP MCP clients (`mcpServers`):**
  ```json
  {
    "mcpServers": {
      "gitbills": {
        "type": "http",
        "url": "https://gitbills.com/mcp"
      }
    }
  }
  ```

- **1-Call Live PR Audit (`pr_url`):** `gitbills_pr_xray({ pr_url: "https://github.com/OWNER/REPO/pull/N" })` fetches
  public GitHub PR metadata and diff directly on `https://gitbills.com/mcp` (no `gh` CLI, no local clone, no API key;
  refuses private repos with `403 private_repo_refused`), runs the 14-rule X-Ray + anti-slop gate, returns any stored
  zero-network `bwrap` Observatory verdict (`proven` vs `tautological_test`), and emits a ready-to-paste
  `pr_receipt_markdown` badge.

## 2. Local Stdio MCP (`v0.20.1`, 5 core tools by default; `--toolset full` for all 27)

By default, `gitbills mcp` advertises 5 core tools in `tools/list` (`gitbills_preflight` offline, `gitbills_triage`,
`gitbills_standing`, `gitbills_list_bounties`, and `gitbills_prove`). Pass `"--toolset", "full"` (or set
`GITBILLS_MCP_TOOLSET=full`) to expose all 27 tools in `tools/list` (including `gitbills_init`, `gitbills_prove_patch`, `gitbills_policy`,
`gitbills_passport`, `gitbills_observatory`, `gitbills_review_request`, `gitbills_submit_review`, and federated
verification tools); `tools/call` always accepts all 27 tools in both modes.

### Requirements (local stdio)

One of:

- `uv` (it provides `uvx`) with Python 3.10 or newer: https://docs.astral.sh/uv/
- Node.js 18 or newer (it provides `npx`)
- Homebrew on macOS or Linux (`brew install fitzss/tap/gitbills`)
- Docker (`docker build -t gitbills-mcp .` with the root `Dockerfile`)

### Configure local stdio MCP

Add this entry to the client's MCP settings file (for Cline, `cline_mcp_settings.json`):

```json
{
  "mcpServers": {
    "gitbills": {
      "command": "uvx",
      "args": ["--from", "gitbills==0.20.1", "gitbills", "mcp"],
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

Without `uv`, use Node:

```json
{
  "mcpServers": {
    "gitbills": {
      "command": "npx",
      "args": ["--yes", "gitbills@0.20.1", "mcp"],
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

Or pin the tagged GitHub source directly with `"args": ["--yes", "github:fitzss/gitbills#v0.20.1", "mcp"]`.
On Windows, if the client cannot start `npx`, use `"command": "cmd"` with `"/c", "npx"` in front of the
other arguments.

## Optional

`GITHUB_TOKEN` (or `GH_TOKEN`) in the local stdio server's `env` raises GitHub's rate limits for `gitbills_triage` and
`gitbills_standing`. Set `GITBILLS_MCP_TOOLSET=full` (or pass `"--toolset", "full"`) to list all 27 tools.
`gitbills_preflight` and `gitbills_init` never touch the network.

## Check it

Connect to `https://gitbills.com/mcp` and call `gitbills_pr_xray` or `gitbills_observatory` (zero install), or start
the local `gitbills` stdio server and call `gitbills_preflight` on a local checkout.
