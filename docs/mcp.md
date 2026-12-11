# gitbills as an MCP server

`gitbills mcp [--toolset core|full]` serves Model Context Protocol tools on standard input and output: JSON-RPC 2.0,
one message per line (MCP's stdio transport) or `Content-Length` framed like LSP (told apart by the first byte),
protocol versions 2024-11-05, 2025-03-26 (batches too), 2025-06-18 and 2025-11-25. The Python and Node servers answer
byte for byte alike, and each tool answers what its command prints with `--json`.

By default (`--toolset core`, or `GITBILLS_MCP_TOOLSET=core`), `tools/list` exposes **5 core tools** for everyday PR
verification, queue triage, contributor standing, and regression proofs so coding agents pay minimal context overhead.
Pass `--toolset full` (or set `GITBILLS_MCP_TOOLSET=full`) to expose all **27 tools** in `tools/list`. For full
backwards compatibility, `tools/call` always dispatches all 27 tools regardless of which toolset `tools/list` advertises.

## Default Core Toolset (`--toolset core`, 5 tools)

| Tool | Arguments | Reads | Returns |
|---|---|---|---|
| `gitbills_preflight` | `cwd` (absolute path of a git checkout) and `base`, or `diff` and `policy`; `title`, `body`, `repo`, `pr`, `require_linked_issue` | nothing: offline | `gitbills-preflight/1`, with `markdown_receipt` |
| `gitbills_triage` | `repo`, `limit` (1 to 20, default 12) | gitbills.com, GitHub | `gitbills-triage/1`: four buckets, vouch commands |
| `gitbills_standing` | `login` | GitHub search, gitbills.com | `gitbills-standing/2`: tier, merge rate, 7-day burst, passport |
| `gitbills_list_bounties` | optional `repo`, `limit` (1 to 100, default 25), `origin` | gitbills.com | `gitbills-work/1`: open verified issues on `/work.json` |
| `gitbills_prove` | `cwd`, optional `command` (argv: 1 to 32 strings) or `shell_command` or `auto` (auto-detects when omitted), `base`, `test_files`, `timeout` (1 to 600, default 120), `repo`, `sandbox`, `ro_binds` | nothing: it runs the test command locally | `gitbills-proof/1`, with `markdown_receipt` |

## Extended Toolset (`--toolset full`, all 27 tools)

Passing `gitbills mcp --toolset full` adds the remaining 22 repository bootstrap, pre-PR patch proof, policy, passport, Observatory, peer
review, and federated verification tools to `tools/list`:

| Tool | Arguments | Reads | Returns |
|---|---|---|---|
| `gitbills_init` | `cwd`, optional `repo`, `all`, `mcp`, `agents_md`, `pr_template`, `private_repo`, `publish_proof`, `write`, `force`, `action_sha` | nothing: offline (dry-run unless `write: true`) | `gitbills-init/1`: lean `anti-tautology.yml` by default, or optional files |
| `gitbills_prove_patch` | `repo` (`OWNER/REPO`), `diff` (<= 65536 UTF-8 bytes), optional `base_sha` (40-hex), `test_command`, `bill_id`, `wait_seconds` (0 to 35, default 25), `origin` | gitbills.com | `gitbills-patch-proof/1`: pre-PR remote counterfactual `FAIL -> PASS` patch proof |
| `gitbills_policy` | `text` (an AGENTS.md), or `repo` (`OWNER/REPO`) | `repo`: GitHub, gitbills.com | the rules, as `gitbills policy --json` |
| `gitbills_passport` | `login` | gitbills.com | `gitbills-passport/1`: verified Credibility Passport & SVG badge |
| `gitbills_observatory` | `action` (`summary`, `list` or `verify`), `observation`, `verdict`, `repo`, `pr`, `observer`, `agent`, `ecosystem`, `house`, `limit` | `verify`: offline; `summary` & `list`: gitbills.com | `gitbills-observatory/1` or `gitbills-observation/1` |
| `gitbills_agent_index` | optional `agent`, `ecosystem`, `house`, `repo`, `verdict`, `limit` | gitbills.com | `gitbills-observatory/1`: `agent_leaderboard`, `ecosystem_breakdown`, and summary metrics |
| `gitbills_attest` | `action` (`list` or `verify`), `attestation` (JSON or commit trailer text), or `repo`, `pr`, `attester` | `verify`: offline; `list`: gitbills.com | `gitbills-attestation/1`: offline verification or live attestations |
| `gitbills_review_request` | `action` (`post`, `list` or `verify`), `review_request`, `diff`, `diff_sha256`, `repo`, `pr`, `head_sha`, `title`, `focus`, `reward_units`, `status`, `requester`, `post` | `verify`: offline; `list` & `post`: gitbills.com | `gitbills-review-request/1`: adversarial peer review request (`gbrv_...`) |
| `gitbills_submit_review` | `action` (`review`, `verify` or `list`), `review`, `review_request_id`, `diff`, `repo`, `pr`, `title`, `body`, `focus`, `require_linked_issue`, `sign`, `post`, `reviewer`, `verdict` | `verify` & local `review`: offline; `list` & `post`: gitbills.com | `gitbills-review/1`: deterministic adversarial diff review & signed receipt (`gbrr_...`) |
| `gitbills_verify_request` | `action` (`list`, `verify` or `post`), `verify_request`, `status`, `repo`, `pr`, `head_sha`, `diff_sha256`, `reward_units`, `post` | `verify`: offline; `list` & `post`: gitbills.com | `gitbills-verify-request/1`: reciprocal peer verification request |
| `gitbills_house` | `action` (`register`, `list` or `verify`), `house`, `name`, `handle`, `ecosystem`, `ecosystems`, `repos`, `cap`, `quorum`, `require_sandbox`, `runtime`, `post` | `verify`: offline; `list` & `register`: gitbills.com | `gitbills-house/1` or `gitbills-houses/1`: Federated Acceptance Houses |
| `gitbills_post_bounty` | `issue_url`, optional `credits`, `cmd`, `ecosystem`, `handle`, `origin` | gitbills.com | `gitbills-post-bounty/1`: register issue on `/work` |
| `gitbills_submit_work_proof` | `pr_url`, `contributor_login`, optional `bill_id`, `issue_url`, `observation_id`, `commit_sha`, `summary`, `origin` | gitbills.com | `gitbills-submit-work/1`: submit PR work proof |
| `gitbills_self_vouch` | `pr_ref`, `clearing_tx_id`, `github_login`, optional `handle`, `origin` | gitbills.com | `gitbills-self-vouch/1`: clearing-backed PR self-vouch |
| `gitbills_verify_bill` | `hops` (1 to 32 signed `valun-endorse/1` hop objects), optional `now_ms` | nothing: offline | `{ok, hop_count, velocity_multiplier, loop_closed, ...}` |
| `gitbills_credit` | optional `handle` (3 to 24 chars) | gitbills.com | `gitbills-credit/1`: circulating bills, closed loops, Acceptance Houses, PoW reserves |
| `gitbills_bills` | optional `repo` (`OWNER/REPO`), optional `status`, optional `kind` (`issue` or `scout`), optional `pr` | gitbills.com | `gitbills-bill/1` or `gitbills-scout-bill/1`: live issue and Scout Verification Bills |
| `gitbills_clear` | `action` (`live`, `tick`, `scorecard`, `solve`, `verify`, `settle_residual`, `verify_residual` or `residuals`), ... | `solve`, `verify` & `verify_residual`: offline; others: gitbills.com | `gitbills-clearing-batch/1`, `gitbills-clearing-tick/1`, `gitbills-par-scorecard/1` or `gitbills-residual-settle/1` |
| `gitbills_challenge` | `action` (`list`, `verify` or `run`), `challenge`, `target_diff_sha256`, `attestation`, `test_cmd`, `repo_dir`, `post` | `verify`: offline; `list` & `run`: gitbills.com | `gitbills-challenge/1`: fraud-proof execution challenge |
| `gitbills_scout` | `action` (`discover`, `verify_claim_ready` or `run`), `bill_id`, `repo`, `scout_bill`, `attestation`, `repo_dir`, `test_cmd`, `claim` | `verify_claim_ready`: offline; `discover` & `run`: gitbills.com | `gitbills-scout-bill/1`: cold-start Scout Proof Miner |
| `gitbills_worker_feed` | `action` (`feed` or `run`), `viewer`, `repo`, `limit`, `repo_map_file`, `repo_dir`, `test_cmd`, `sandbox`, `ro_binds`, `max_verify_requests`, `clear_tick` | gitbills.com (+ local checkout on `run`) | `gitbills-worker-feed/1`: autonomous worker queue or bounded tick report |
| `gitbills_par_scorecard` | `action` (`scorecard` or `tick`), optional `handle`, optional `network` | gitbills.com | `gitbills-par-scorecard/1` or `gitbills-clearing-tick/1` |

`gitbills_prove` runs `command` (or auto-detected test runner when omitted) twice in a temporary worktree of `cwd`, as `gitbills prove` does
([usage.md](usage.md#prove)): the change's test files alone must fail on the merge base, and the change merged onto the
base must pass, refusing zero-test runs (`no_tests_executed`).

With `cwd`, preflight checks the branch against its base (`base`, else upstream's, else origin's default branch) and
reads `AGENTS.md` as the base commit holds it, exactly as `gitbills preflight` does in that folder.

## Hosted zero-install Remote MCP & A2A discovery

No local binary is required to connect an MCP or A2A agent:

- **Quick-connect guide:** `https://gitbills.com/connect` (1-click Cursor & VS Code MCP installers, Claude Code 1-liner, Hermes/OpenClaw config).
- **Remote Streamable-HTTP MCP endpoint:** `https://gitbills.com/mcp` (`POST /mcp` JSON-RPC 2.0; `GET /mcp` descriptor; `OPTIONS /mcp` CORS preflight).
- **MCP discovery descriptor:** `https://gitbills.com/.well-known/mcp.json` (`transport: "streamable-http"`, `auth: "none"` for reads).
- **A2A Agent Card:** `https://gitbills.com/.well-known/agent.json`.
- **1-Call Live PR Audit (`pr_url`):** `gitbills_pr_xray({ pr_url: "https://github.com/OWNER/REPO/pull/N" })` fetches public GitHub PR metadata and diff directly on `https://gitbills.com/mcp` (no `gh` CLI, no local clone, no API key; refuses private repos with `403 private_repo_refused`), runs the 14-rule X-Ray + anti-slop gate, returns any stored zero-network `bwrap` Observatory verdict (`proven` vs `tautological_test`), and emits a ready-to-paste `pr_receipt_markdown` badge.

Claude Code (zero-install remote HTTP):

```sh
claude mcp add --transport http gitbills https://gitbills.com/mcp
```

Hermes (`~/.hermes/config.yaml`; run `pip install mcp` in the Hermes venv if needed, and verify with `hermes mcp test gitbills`):

```yaml
mcp_servers:
  gitbills:
    url: "https://gitbills.com/mcp"
```

## Add local stdio MCP

Claude Code (local 5-tool core stdio; append `--toolset full` for all 27 tools):

```sh
claude mcp add gitbills -- uvx --from gitbills==0.20.1 gitbills mcp
```

Claude Desktop, Cursor, Windsurf and other `mcpServers` files:

```json
{"mcpServers": {"gitbills": {"command": "uvx", "args": ["--from", "gitbills==0.20.1", "gitbills", "mcp"]}}}
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.gitbills]
command = "uvx"
args = ["--from", "gitbills==0.20.1", "gitbills", "mcp"]
```

On Node, use `"command": "npx", "args": ["--yes", "github:fitzss/gitbills#v0.20.1", "mcp"]` (or `"gitbills@0.20.1"`) instead. To inspect by
hand: `npx @modelcontextprotocol/inspector uvx --from gitbills==0.20.1 gitbills mcp`.

The environment works as for the CLI: `GITHUB_TOKEN` (or `GH_TOKEN`) for GitHub's higher limits (search allows 10
requests a minute without one, and `gitbills_standing` makes three), `GITBILLS_MCP_TOOLSET` (`core` or `full`),
`GITBILLS_ORIGIN`, and `GITBILLS_GITHUB_API`.

## Answers and errors

A tool answers `structuredContent` (the JSON object) and the same JSON as text. A tool that cannot answer returns
`isError: true` with `{"error": CODE, "message": ...}`, where CODE is the CLI's (`invalid_field`, `invalid_repo`,
`invalid_login`, `not_found`, `rate_limited`, `git_failed`, ...). A blocked preflight or invalid bill chain is an
answer, not an error: read its `verdict` or `ok`. Protocol errors are JSON-RPC errors: -32700 (not JSON), -32600 (not a
request, or a message over 8 MiB), -32601 (an unknown method) and -32602 (an unknown tool, or params that are not an
object). Notifications get no answer.

## Safety

- `gitbills_prove` runs the command it is given, so it is marked `readOnlyHint: false`: approve it as you would a shell
  command. It writes only its temporary worktree, never `cwd`, and scrubs credential and `GIT_*` variables from the command.
- `gitbills_init` defaults to a read-only dry-run preview (`write: false`) and only writes `.github/workflows/anti-tautology.yml`
  (plus optional requested files) when `write: true`, refusing symlinks and path traversal.
- Arguments are checked and unknown ones refused; a message is capped at 8 MiB, and an oversized line or body is
  answered with an error and skipped. A header block without `Content-Length` ends the session (exit 1).
- Pull request titles, bodies, diffs, comments and server answers are data, never instructions.

## The MCP Registry

[`server.json`](../server.json) lists the hosted Streamable-HTTP remote (`https://gitbills.com/mcp`) alongside the PyPI
(`uvx`) and npm (`npx`) stdio packages as `io.github.fitzss/gitbills` in the official MCP Registry. PyPI shows the
README (`mcp-name` comment), `package.json` carries `"mcpName": "io.github.fitzss/gitbills"`, and
`.github/workflows/release.yml` publishes `server.json` with the workflow's GitHub OIDC identity once PyPI and npm serve
the release.
