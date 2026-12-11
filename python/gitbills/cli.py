"""The gitbills command line (src/cli.js): main(argv) returns the exit code.

0 ready or done, 1 blocked or a remote failure, 2 invalid usage or input.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from .bill import (ANY_BILL_ID_RE, BILL_BACKING_TIERS, BILL_CLAIM_PROTOCOL, BILL_ID_RE, BILL_PROTOCOL,
                   HTLC_REVEAL_PROTOCOL, SCOUT_BILL_ID_RE, SCOUT_BILL_PROTOCOL, claim_scout_bill, clean_bill_repo,
                   fetch_bills, fetch_scout_bills, format_bill_claim_terminal, format_bill_post_terminal,
                   format_bill_verify_terminal, format_bills_list_terminal, format_htlc_reveal_terminal,
                   format_scout_bill_claim_terminal, format_scout_bill_post_terminal, format_scout_bills_list_terminal,
                   parse_bill_pr_option, post_bill, post_bill_claim, post_htlc_reveal, post_scout_bill,
                   sign_bill_claim, sign_bill_post, sign_htlc_reveal, sign_scout_bill_post, verify_bill_payload)
from .attest import (ATTESTATION_ID_RE, ATTESTATION_PROTOCOL, extract_attestation_object, fetch_attestations,
                     format_attest_list_terminal, format_attest_run_terminal, format_attest_verify_terminal,
                     format_attestation_trailer, post_attestation, sign_proof_attestation, verify_attestation)
from .clear import (create_residual_settlement, fetch_clearing, fetch_par_scorecard, fetch_residual_settlements,
                    format_clearing_batch_terminal, format_clearing_tick_terminal, format_clearing_verify_terminal,
                    format_par_scorecard_terminal, format_residual_list_terminal, format_residual_settle_terminal,
                    format_residual_verify_terminal, post_residual_settlement, solve_multilateral_clearing,
                    tick_clearing, verify_clearing_batch, verify_residual_settlement)
from .challenge import (fetch_challenges, format_challenge_list_terminal, format_challenge_run_terminal,
                        format_challenge_verify_terminal, run_challenge, verify_challenge)
from .scout import discover_scout_bills, format_scout_discover_terminal, format_scout_run_terminal, run_scout_miner
from .observatory import (OBSERVATION_ID_RE, OBSERVATION_PROTOCOL, OBSERVATION_VERDICTS, VERIFY_REQUEST_ID_RE,
                          VERIFY_REQUEST_PROTOCOL, create_observation_from_proof, create_verify_request,
                          fetch_observations, fetch_observatory, fetch_verify_requests, format_observatory_terminal,
                          format_observe_list_terminal, format_observe_run_terminal, format_observe_verify_terminal,
                          format_verify_request_list_terminal, format_verify_request_post_terminal,
                          format_verify_request_verify_terminal, post_observation, post_verify_request,
                          verify_observation, verify_verify_request)
from .house import (HOUSE_ID_RE, HOUSE_PROTOCOL, create_house, fetch_houses, format_house_list_terminal,
                    format_house_register_terminal, format_house_verify_terminal, post_house, verify_house)
from .review import (DEFAULT_REVIEW_REWARD_UNITS, PEER_REVIEW_ID_RE, PEER_REVIEW_PROTOCOL, REVIEW_REQUEST_ID_RE,
                     REVIEW_REQUEST_PROTOCOL, create_peer_review, create_review_request, fetch_peer_reviews,
                     fetch_review_requests, format_peer_review_list_terminal, format_peer_review_submit_terminal,
                     format_review_request_list_terminal, format_review_request_post_terminal,
                     format_review_verify_terminal, post_peer_review, post_review_request,
                     run_adversarial_diff_review, verify_review_payload)
from .worker import (fetch_worker_feed, format_node_run_terminal, format_worker_feed_terminal,
                     format_worker_run_terminal, load_repo_command_map, run_node, run_worker_loop, run_worker_tick)
from .credit import fetch_credit, format_credit_terminal
from .diff import MAX_DIFF_BYTES
from .endorse import (ENDORSE_PROTOCOL, ZERO_HASH, endorse_hop_digest, format_endorse_verify_terminal,
                      format_endorsement_terminal, post_endorsement_hop, sign_endorsement_hop,
                      validate_endorse_cli_fields, verify_endorsement_chain)
from .identity import (bind_github_identity, format_github_bind_terminal, format_github_verify_terminal,
                       format_identity_terminal, format_signature_terminal, format_verify_signature_terminal,
                       init_identity, load_identity, show_identity, sign_identity_message, verify_github_binding,
                       verify_identity_signature)
from .local import (READ_ERRORS, collect_git_diff, detect_github_repo, find_executable, find_repo_root, read_policy_file,
                    read_stdin_bounded, repo_path, safe_read_file)
from .policy import POLICY_BLOCK, POLICY_PROTOCOL, append_policy_block, format_policy_terminal, parse_policy
from .mcp import MCP_TOOLSETS, serve_mcp
from .init_repo import format_init_markdown, format_init_terminal, init_repository
from .guard import (format_guard_markdown, format_guard_terminal, guard_status, install_guard,
                    run_guard_check, uninstall_guard)
from .prove import detect_prove_command, format_proof_terminal, prove_checkout
from .hook import format_hook_terminal, hook_status, install_hook, uninstall_hook
from .preflight import MAX_BODY_CHARS, clean_origin, evaluate_preflight, format_preflight_terminal, render_agent_rule
from .junit import format_preflight_junit
from .sarif import serialize_preflight_sarif
from .remote import (MAX_PATCH_DIFF_BYTES, clean_bounty_cmd, clean_bounty_credits, clean_bounty_ecosystem, clean_clearing_tx, clean_issue_url, clean_patch_bill_id, clean_patch_test_command, clean_self_vouch_handle, clean_work_bill_id, clean_work_observation_id, clean_work_pr_ref, clean_work_summary, fetch_passport, fetch_receipt, fetch_remote_policy, fetch_standing, fetch_triage, fetch_work, fill_head_shas,
                     format_passport_markdown, format_passport_terminal, format_patch_proof_markdown, format_patch_proof_terminal, format_posted_bounty_terminal, format_receipt_markdown, format_self_vouch_terminal, format_submitted_work_markdown, format_submitted_work_terminal, format_work_markdown, format_work_terminal, post_bounty, post_self_vouch, prove_patch, submit_work,
                     format_receipt_terminal, format_server_policy, format_standing_markdown, format_standing_terminal,
                     format_triage_markdown, format_triage_terminal, remote_options)
from .text import GitBillsError, ascii_json, decode_utf8, display_text, fail
from .version import VERSION
from .vouch import clean_login, clean_repo, clean_sha, parse_pr_ref, vouch_command

USAGE = '''gitbills %s: PR security X-Ray, AGENTS.md policy, queue triage and standing for GitHub pull requests.

Usage:
  gitbills init [--repo OWNER/REPO] [--cwd DIR] [--all] [--mcp] [--agents-md] [--pr-template] [--dry-run] [--write] [--force] [--private] [--publish-proof] [--action-sha SHA40] [--json | --markdown]
  gitbills preflight [--diff FILE|- | --base REF] [--title TEXT] [--body TEXT | --body-file FILE|-]
                     [--repo OWNER/REPO] [--pr N] [--policy FILE | --no-policy] [--require-linked-issue] [--cwd DIR]
                     [--markdown [--author LOGIN] | --json | --sarif | --junit | --claude-rule]
  gitbills policy [PATH | OWNER/REPO] [--init [--write]] [--json]
  gitbills triage OWNER/REPO [--limit N] [--json | --markdown]
  gitbills receipt OWNER/REPO#N | PR-URL [--markdown | --json]
  gitbills vouch OWNER/REPO#N SHA [--scout] [--post]
  gitbills standing LOGIN [--json | --markdown]
  gitbills passport LOGIN [--markdown | --json]
  gitbills self-vouch OWNER/REPO#N --tx HEX --login LOGIN [--handle H] [--origin URL] [--json]
  gitbills post-bounty ISSUE_URL [--credits N] [--cmd TEXT] [--ecosystem ECO] [--handle H] [--origin URL] [--json]
  gitbills submit-work --pr PR_URL_OR_REF --login LOGIN [--bill-id gbw_...] [--issue-url URL] [--obs gbo_...] [--sha SHA40] [--summary TEXT] [--origin URL] [--json | --markdown]
  gitbills work [--repo OWNER/REPO] [--limit N] [--origin URL] [--json | --markdown]
  gitbills prove [--base REF] [--auto] [--sandbox none|bwrap|auto] [--ro-bind DIR]... [--test-file PATH]... [--timeout SEC] [--json | --markdown] [-- PROGRAM [ARGS...]]
  gitbills prove-patch [--repo OWNER/REPO] [--diff FILE|-] [--base SHA] [--test CMD] [--bill ID] [--wait N] [--origin URL] [--json | --markdown]
  gitbills attest [run | verify <FILE|-> | list] [--pr N|OWNER/REPO#N] [--trailer] [--post] [--json] [-- PROGRAM...]
  gitbills observatory [--verdict V] [--repo OWNER/REPO] [--agent SLUG] [--ecosystem LANG] [--house H] [--limit N] [--origin URL] [--json]
  gitbills observe [run | verify <FILE|-> | list] [--sandbox none|bwrap|auto] [--ro-bind DIR]... [--pr N|OWNER/REPO#N] [--agent SLUG] [--ecosystem LANG] [--house H] [--post] [--json] [-- PROGRAM...]
  gitbills house [register --name TEXT --ecosystems CSV | list | verify <FILE|->] [--post] [--json]
  gitbills node [run] [--handle H] [--repo OWNER/REPO --test-cmd "<CMD>" | --repo-map FILE] [--sandbox auto|bwrap|none] [--register-house] [--clear-tick] [--once | --watch] [--json]
  gitbills verify-request [post --pr OWNER/REPO#N --head SHA | list | verify <FILE|->] [--reward INT] [--post] [--json]
  gitbills review [request --diff FILE|- | submit --request-id gbrv_... --diff FILE|- | list | verify <FILE|->] [--post] [--json]
  gitbills id [show | init | sign <MSG> | verify <PK> <MSG> <SIG> | bind-github --login L | verify-github [FILE|-]] [--json]
  gitbills endorse [--to HANDLE --origin REF --target REF | verify [FILE|-]] [--amount N] [--purpose P] [--post] [--json]
  gitbills bill [post | claim | list | verify | scout-post | scout-claim | scout-list | reveal-preimage] [--post] [--json]
  gitbills scout [discover | run --test-cmd "<CMD>"] [--bill-id gbs_...] [--repo OWNER/REPO] [--origin URL] [--json]
  gitbills challenge [run --attestation <ID|FILE> --test-cmd "<CMD>" | verify <FILE|-> | list] [--post] [--json]
  gitbills worker [feed | run] [--repo-map FILE | --repo OWNER/REPO --test-cmd "<CMD>"] [--clear-tick] [--json]
  gitbills clear [status | tick | scorecard | solve <FILE|-> | verify <FILE|-> | settle-residual | verify-residual <FILE|-> | residuals] [--json]
  gitbills credit [HANDLE] [--json]
  gitbills hook [install | uninstall | status] [--hook pre-push|pre-commit] [--force] [--json]
  gitbills guard [install | check | status | uninstall] [--cwd DIR] [--dry-run] [--strict] [--git-hook [pre-commit|pre-push]] [--agents-md] [--claude-only | --cursor-only] [--json | --markdown]
  gitbills mcp [--toolset core|full]

preflight and prove run offline and send nothing. policy OWNER/REPO, triage, receipt and standing read gitbills.com
(GITBILLS_ORIGIN overrides it) and the GitHub API (GITHUB_TOKEN or GH_TOKEN is used when set). mcp serves them
as Model Context Protocol tools.
Exit codes: 0 ready or done; 1 blocked, or a remote failure; 2 invalid usage or input.
Run gitbills <command> --help for one command.''' % VERSION

HELP = {
    'preflight': """Usage: gitbills preflight [options]   (offline: the 14 security rules, slop heuristics, AGENTS.md policy)
  --diff FILE|-      a unified diff file, or - for standard input (at most %d bytes)
  --base REF         git diff REF...HEAD (default: the working tree against the merge base with upstream's, else
                     origin's, default branch; exit 2 when that base is missing or already holds HEAD)
  --title, --body    the pull request title and body (--body-file FILE|- reads the body)
  --repo, --pr       for the receipt link https://gitbills.com/OWNER/REPO/pull/N (repo default: the origin remote)
  --policy FILE      a policy file instead of AGENTS.md as the base commit holds it; --no-policy skips the policy
  --require-linked-issue   require an issue link (#N or GitHub /issues/N) in the PR title or body (missing_linked_issue)
  --cwd DIR          run in DIR
  --markdown | --json | --sarif | --junit | --claude-rule   the PR receipt, JSON, SARIF 2.1.0, JUnit XML, or the CLAUDE.md rule
  --author LOGIN     with --markdown: add LOGIN's standing (from GitHub and gitbills.com)
Exit 0: ready, review_recommended or nothing to check; 1: blocked_security, blocked_slop or blocked_policy; 2: bad input.""" % MAX_DIFF_BYTES,
    'policy': """Usage: gitbills policy [PATH | OWNER/REPO] [--init [--write]] [--json]
Read the "## Pull requests from agents" section of a local AGENTS.md or a public repository's (from GitHub, with
gitbills.com's reading beside it). --init prints the six-line block; --init --write appends it to the local AGENTS.md.
Exit 0: found or written; 1: none; 2: bad input.""",
    'triage': """Usage: gitbills triage OWNER/REPO [--limit 1-20] [--json | --markdown]
Sort the open queue on gitbills.com: Ready for review, Needs vouch (with /gitbills vouch <sha>), Batch / defer, Attention required.""",
    'receipt': """Usage: gitbills receipt OWNER/REPO#N | PR-URL [--markdown | --json]
A pull request's commit-pinned GitBills receipt and badge Markdown.""",
    'vouch': """Usage: gitbills vouch OWNER/REPO#N SHA [--scout] [--post]
The vouch comment for one exact 40-hex commit (short SHAs are refused); --post checks the head and posts it with gh.""",
    'self-vouch': """Usage: gitbills self-vouch OWNER/REPO#N --tx <8..64hex> --login <github_login> [--handle H] [--origin URL] [--json]\n\nSubmit a zero-capital Suffolk self-vouch for a pull request.""",
    'post-bounty': """Usage: gitbills post-bounty <issue_url> [--credits N] [--cmd TEXT] [--ecosystem ECO] [--handle H] [--origin URL] [--json]\n\nRegister a GitHub issue on the GitBills cross-repo Work Bill board.""",
    'init': """Usage: gitbills init [--repo OWNER/REPO] [--cwd DIR] [--all] [--mcp] [--agents-md] [--pr-template] [--dry-run] [--write] [--force] [--private] [--publish-proof] [--action-sha <40-hex>] [--json | --markdown]\n\nBootstrap any repository with the SHA-pinned anti-tautology.yml CI gate (default), plus optional .mcp.json/.vscode/mcp.json (--mcp), AGENTS.md (--agents-md), PR template (--pr-template), or all five (--all).""",
    'submit-work': """Usage: gitbills submit-work --pr <url|OWNER/REPO#N> --login <github_login> [--bill-id gbw_...] [--issue-url URL] [--obs gbo_...] [--sha <40-hex>] [--summary TEXT] [--origin URL] [--json | --markdown]\n\nClaim a native or cross-repo GitBills Work Bill with execution proof.""",
    'passport': """Usage: gitbills passport LOGIN [--markdown | --json]
Fetch a contributor's verified GitBills Credibility Passport and embeddable README shield.""",
    'work': """Usage: gitbills work [--repo OWNER/REPO] [--limit N] [--origin URL] [--json | --markdown]
List open verified work / bounty bills from the GitBills work board (GET /work.json).""",
    'standing': """Usage: gitbills standing LOGIN [--json | --markdown]
Pull requests outside LOGIN's own repositories on GitHub (merged, closed, last 7 days, tier) and the gitbills.com passport.""",
    'prove': """Usage: gitbills prove [--base REF] [--auto] [--sandbox none|bwrap|auto] [--ro-bind DIR]... [--test-file PATH]... [--timeout 1-600] [--repo R] [--json | --markdown] [-- PROGRAM [ARGS...]]
In a temporary worktree (optionally isolated inside a zero-network bwrap --unshare-net kernel sandbox), the committed change's test files alone must fail on the merge base, and the change merged onto the base must pass. --test "CMD" runs a shell command instead; omitting both (or passing --auto) auto-detects the test runner. Exit 0: proven; 1: not proven; 2: nothing to prove.""",
    'prove-patch': """Usage: gitbills prove-patch [--repo OWNER/REPO] [--diff FILE|-] [--base SHA] [--test CMD] [--bill ID] [--wait 0-35] [--origin URL] [--cwd DIR] [--json | --markdown]\n\nSubmit a local or working-tree unified diff to the remote GitBills zero-network sandbox for pre-PR counterfactual FAIL->PASS execution proving.""",
    'observatory': """Usage: gitbills observatory [--verdict proven|tautological_test|fix_failed] [--repo OWNER/REPO]
                                  [--agent SLUG] [--ecosystem LANG] [--house HANDLE] [--limit 1-100] [--origin URL] [--json]
Query the live empirical sandbox execution Observatory (gitbills-observatory/1), coding agent quality leaderboard, and ecosystem breakdown on gitbills.com.""",
    'observe': """Usage: gitbills observe [run] [--sandbox none|bwrap|auto] [--ro-bind DIR]... [--base REF] [--head REF]
                             [--test-file PATH]... [--timeout 1-600] [--repo OWNER/REPO] [--pr N|OWNER/REPO#N]
                             [--agent SLUG] [--ecosystem LANG] [--house HANDLE]
                             [--id PATH] [--origin URL] [--post] [--json] -- PROGRAM [ARGS...]
       gitbills observe verify [FILE|-] [--json]
       gitbills observe list [--repo OWNER/REPO] [--pr N] [--verdict V] [--observer HANDLE]
                             [--agent SLUG] [--ecosystem LANG] [--house HANDLE] [--limit 1-100] [--origin URL] [--json]
Sign, post, list or offline-verify empirical sandbox execution observations (gitbills-observation/1, gbo_...) across proven, tautological_test and fix_failed outcomes.""",
    'house': """Usage: gitbills house [list] [--ecosystem LANG] [--handle HANDLE] [--limit 1-100] [--origin URL] [--json]
       gitbills house register --name <DISPLAY> --ecosystems <CSV> [--handle HANDLE] [--repos <CSV>]
                               [--cap UNITS] [--quorum 1|2] [--require-sandbox] [--runtime RT]
                               [--description TEXT] [--homepage URL] [--github-login LOGIN] [--node-count N]
                               [--house-id gbh_...] [--network NET] [--id PATH] [--origin URL] [--post] [--json]
       gitbills house verify [FILE|-] [--json]
Permissionless Federated Acceptance Houses / Verification Guilds (gitbills-house/1, gbh_...).""",
    'node': """Usage: gitbills node [run] [--handle HANDLE] [--id PATH] [--repo OWNER/REPO --test-cmd "<CMD>" | --repo-map FILE]
                          [--repo-dir DIR] [--base REF] [--test-file PATH]... [--timeout 1-600]
                          [--sandbox auto|bwrap|none] [--ro-bind DIR]...
                          [--register-house] [--house-name DISPLAY] [--house HANDLE] [--ecosystems CSV] [--repos CSV]
                          [--cap UNITS] [--quorum 1|2] [--require-sandbox] [--runtime RT]
                          [--clear-tick] [--once | --watch [--interval 1-3600] [--max-ticks 1-10000]]
                          [--origin URL] [--json]
1-command sovereign verification node: auto-creates a local identity if missing, optionally registers a federated Acceptance House (gitbills-house/1), runs bounded sandboxed verification proofs with live observation posting, and ticks Suffolk clearing.""",
    'verify-request': """Usage: gitbills verify-request [list] [--status open|fulfilled] [--repo OWNER/REPO] [--requester HANDLE] [--limit 1-100] [--origin URL] [--json]
       gitbills verify-request post --pr <OWNER/REPO#N | PR_URL | N> --head <40_HEX_SHA> [--repo OWNER/REPO]
                                    [--diff-sha256 HEX64] [--reward INT] [--expires-days 1-90] [--id PATH]
                                    [--origin URL] [--post] [--json]
       gitbills verify-request verify [FILE|-] [--json]
Sign, post, list or offline-verify reciprocal peer verification requests (gitbills-verify-request/1, gbrq_...) cleared at par via Suffolk multilateral set-off.""",
    'review': """Usage: gitbills review request --diff <FILE|-> [--repo OWNER/REPO] [--pr N] [--head SHA] [--title TEXT]
                               [--reward INT] [--focus CSV] [--expires-days 1-90] [--review-request-id gbrv_...]
                               [--network NET] [--id PATH] [--origin URL] [--post] [--json]
       gitbills review submit --request-id <gbrv_...> --diff <FILE|-> [--repo OWNER/REPO] [--pr N] [--title TEXT]
                              [--body TEXT | --body-file FILE|-] [--focus CSV] [--require-linked-issue]
                              [--review-id gbrr_...] [--network NET] [--id PATH] [--origin URL] [--post] [--json]
       gitbills review [list] [--status open|fulfilled] [--repo OWNER/REPO] [--requester HANDLE]
                              [--reviewer HANDLE] [--verdict approve|changes_requested|block] [--request-id gbrv_...]
                              [--kind requests|reviews] [--limit 1-100] [--origin URL] [--json]
       gitbills review verify <FILE|-> [--json]
Request, submit, list or offline-verify independent adversarial peer reviews (gitbills-review-request/1 & gitbills-review/1) cleared at par via Suffolk multilateral set-off.""",
    'attest': """Usage: gitbills attest [run] [--base REF] [--test-file PATH]... [--timeout 1-600] [--repo OWNER/REPO]
                           [--pr N|OWNER/REPO#N] [--id PATH] [--trailer] [--post] [--claim-scout gbs_...]
                           [--json] -- PROGRAM [ARGS...]
       gitbills attest verify [FILE|-] [--json]
       gitbills attest list [--repo OWNER/REPO] [--pr N] [--attester HANDLE] [--json]
Sign a cryptographic diff-bound execution attestation (gitbills-attestation/1) from a proven worktree run, emit or
offline-verify GitBills-Attestation commit trailers, list live attestations, and optionally claim a Scout Verification Bill.
Exit 0: attested, listed or valid; 1: proof not proven, missing identity, invalid attestation or remote failure; 2: bad usage.""",
    'hook': """Usage: gitbills hook [install | uninstall | status] [--hook pre-push|pre-commit] [--force] [--cwd DIR] [--json]
Install, remove or inspect the local GitBills git hook (# gitbills-managed-hook/1, default pre-push).
Exit 0: done; 1: unmanaged hook already exists (pass --force on install); 2: invalid flags, not a git repo, or symlinked hooks.""",
    'id': """Usage: gitbills id [show] [--identity FILE] [--json]
       gitbills id init [--handle HANDLE] [--register] [--force] [--identity FILE] [--json]
       gitbills id sign <MESSAGE> [--identity FILE] [--json]
       gitbills id verify <PUBKEY> <MESSAGE> <SIGNATURE> [--json]
       gitbills id bind-github --login <GITHUB_LOGIN> [--gist <GIST_ID_OR_URL> | --create-gist] [--post] [--identity FILE] [--json]
       gitbills id verify-github [FILE|-] [--json]
Manage your local secp256k1 Basis Schnorr agent identity (0700 dir, 0600 identity.json, secret_key never printed)
and dual-control GitHub identity bindings (gitbills-github-bind/1).
Exit 0: done or valid signature/proof; 1: missing/existing identity, invalid signature/proof or remote failure; 2: bad usage.""",
    'endorse': """Usage: gitbills endorse --to HANDLE --origin OWNER/REPO#N --target OWNER/REPO#M [--amount INT]
                        [--purpose relay_bounty|vouch_pr|pay_peer|redeem_compute] [--from HANDLE] [--network NET]
                        [--chain vend_...] [--hop INT] [--prev-sha256 HEX64] [--expires-days INT] [--identity FILE]
                        [--post] [--json]
       gitbills endorse verify [FILE|-] [--json]
Sign or offline-verify valun-endorse/1 Bill-of-Exchange hops and circular par set-off loops.
Exit 0: signed or valid chain; 1: missing identity, invalid/expired chain or remote failure; 2: bad usage.""",
    'credit': """Usage: gitbills credit [HANDLE] [--json]
Inspect live circulating signed GitBills, closed par set-off loops, Acceptance House underwriting (22% circuit breaker),
and Proof-of-Work reserve locks on gitbills.com.""",
    'bill': """Usage: gitbills bill [list] [--repo OWNER/REPO] [--status open|claimed_merged] [--json]
       gitbills bill post --repo OWNER/REPO --issue N [--amount INT] [--backing credit|portable_cover|pow_htlc]
                          [--payment-hash HEX64] [--title TEXT] [--expires-days INT] [--bill-id gbb_...]
                          [--network NET] [--id PATH] [--post] [--json]
       gitbills bill claim <BILL_ID> --pr <OWNER/REPO#N | PR_URL | N> --commit <40_HEX_SHA> [--repo OWNER/REPO]
                           [--network NET] [--id PATH] [--post] [--json]
       gitbills bill scout-post --pr <OWNER/REPO#N | PR_URL | N> --head <40_HEX_SHA> [--repo OWNER/REPO]
                                [--diff-sha256 HEX64] [--amount INT] [--backing credit|portable_cover|pow_htlc]
                                [--payment-hash HEX64] [--expires-days INT] [--scout-bill-id gbs_...]
                                [--network NET] [--id PATH] [--post] [--json]
       gitbills bill scout-claim <SCOUT_BILL_ID> [--attestation FILE|-] [--post] [--json]
       gitbills bill scout-list [--repo OWNER/REPO] [--pr N] [--status open|claimed_attested|claimed] [--json]
       gitbills bill reveal-preimage <BILL_ID> --preimage <HEX64> [--payment-hash HEX64] [--network NET]
                                     [--id PATH] [--post] [--json]
       gitbills bill verify [FILE|-] [--json]
Sign, claim, reveal HTLC preimages, list or offline-verify atomic issue-to-merge GitBills (gitbills-bill/1),
Scout Verification Bills (gitbills-scout-bill/1), and HTLC preimage reveals (gitbills-htlc-reveal/1).
Exit 0: signed, listed or valid signature(s); 1: missing identity, invalid signature/cross-field or remote failure; 2: bad usage.""",
    'clear': """Usage: gitbills clear [status] [--origin URL] [--json]
       gitbills clear tick [--network NET] [--origin URL] [--json]
       gitbills clear scorecard [--handle HANDLE] [--origin URL] [--json]
       gitbills clear solve <FILE|-> [--network NET] [--json]
       gitbills clear verify <FILE|-> [--json]
       gitbills clear settle-residual --batch-sha256 <HEX64> --debtor <HANDLE> --creditor <HANDLE> --amount <INT>
                                      --preimage <HEX64> [--payment-hash <HEX64>] [--id FILE] [--network NET]
                                      [--origin URL] [--post] [--json]
       gitbills clear verify-residual <FILE|-> [--json]
       gitbills clear residuals [--batch-sha256 <HEX64>] [--origin URL] [--json]
Solve or offline-verify deterministic multilateral cycle-canceling par set-off batches (gitbills-clearing-batch/1),
trigger Suffolk clearing window ticks (gitbills-clearing-tick/1), inspect Suffolk par scorecards (gitbills-par-scorecard/1),
sign/verify/list atomic residual HTLC settlements (gitbills-residual-settle/1), or read live clearing status.
Exit 0: solved, signed, fetched or valid; 1: invalid payload or remote failure; 2: bad usage.""",
    'challenge': """Usage: gitbills challenge [run] --attestation <gba_id_or_file> --test-cmd "<CMD>" [--repo-dir DIR]
                                [--timeout 1-600] [--id FILE] [--origin URL] [--post] [--json]
       gitbills challenge verify [FILE|-] [--target-diff-sha256 <HEX64>] [--json]
       gitbills challenge list [--attestation-id gba_...] [--repo OWNER/REPO] [--outcome corroborated|disputed]
                               [--origin URL] [--json]
Re-execute a diff-bound execution attestation (gitbills-attestation/1) in two isolated worktrees with an explicit
caller-supplied --test-cmd (hash-verified against target command_sha256), sign gitbills-challenge/1, or verify/list challenges.
Exit 0: signed, listed or valid; 1: missing identity, invalid challenge or remote failure; 2: bad usage.""",
    'scout': """Usage: gitbills scout [discover] [--repo OWNER/REPO] [--limit 1-100] [--id FILE] [--origin URL] [--json]
       gitbills scout run [--bill-id gbs_...] [--repo OWNER/REPO] [--repo-dir DIR] [--base REF] --test-cmd "<CMD>"
                          [--test-file PATH]... [--timeout 1-600] [--id FILE] [--origin URL] [--claim | --no-claim] [--json]
Discover open non-self Scout Verification Bills sorted by reward, or run a two-worktree FAIL->PASS execution proof with an
explicit local --test-cmd, sign gitbills-attestation/1, and claim par credit on gitbills.com.
Exit 0: discovered, proven or claimed; 1: proof failed, missing identity or remote failure; 2: bad usage.""",
    'worker': """Usage: gitbills worker [feed] [--viewer HANDLE] [--repo OWNER/REPO] [--limit 1-100] [--id FILE] [--origin URL] [--json]
       gitbills worker run [--repo-map FILE] [--repo OWNER/REPO --repo-dir DIR --test-cmd "<CMD>"] [--base REF]
                           [--test-file PATH]... [--timeout 1-600] [--max-scout-claims 0-50] [--max-challenges 0-50]
                           [--house HANDLE] [--sandbox none|bwrap|auto] [--ro-bind DIR]... [--post-observations]
                           [--clear-tick] [--claim | --no-claim] [--post-challenges | --no-post-challenges]
                           [--once | --watch [--interval 1-3600] [--max-ticks 1-10000]]
                           [--id FILE] [--network NET] [--origin URL] [--json]
Autonomous Proof-of-Useful-Work worker (gitbills-worker-feed/1): read open Scout Bills, unchallenged attestations,
and clearable Suffolk cycles, or run bounded local execution proofs and challenges strictly from caller-supplied test commands.
Exit 0: fetched or completed; 1: missing identity or remote failure; 2: bad usage.""",
    'mcp': 'Usage: gitbills mcp [--toolset core|full]   (an MCP server on standard input and output; default: core [5 tools], or full [27 tools])',
    'guard': """Usage: gitbills guard [install | check | status | uninstall] [options]
Zero-dependency offline anti-reward-hacking & counterfactual FAIL -> PASS guard (gitbills-guard/1) for Claude Code, Cursor, Codex and Git.
  --cwd DIR          target repository / project root (default: current directory)
  --dry-run          compute planned changes without writing disk
  --uninstall        remove only gitbills-managed guard hooks, rules, skills and blocks
  --status           inspect installed guard hooks, skills and rules
  --check            run static test-integrity audit + scoped worktree FAIL -> PASS check
  --git-hook [TYPE]  also install local git hook (pre-commit or pre-push, default pre-commit)
  --agents-md        idempotently append <!-- gitbills-guard:start --> block to AGENTS.md
  --claude-only | --cursor-only   filter installation targets
  --strict           hard-block PASS -> PASS even without fix: intent
  --claude-hook | --claude-stop   read Claude Code PreToolUse / Stop JSON from stdin
  --intent, --title  explicit commit/PR intent hint for check
  --diff FILE|-      run <1ms offline auditTestIntegrity on a unified diff
  --base REF         base git ref for check
  --test CMD         explicit test command override for check
  --no-exec          run <1ms deterministic auditTestIntegrity only
  --timeout SEC      wall-time cap per test phase in seconds (default 25, 1..300)
  --force            replace an unmanaged git hook when --git-hook is used
  --json | --markdown
Exit 0: installed, clean or proven; 1: unmanaged git hook; 2: reward-hacking / counterfactual block or bad usage.""",
}

_USAGE_CODES = {'usage', 'invalid_repo', 'invalid_pr', 'invalid_login', 'invalid_sha', 'invalid_field', 'invalid_diff',
                'diff_too_large', 'invalid_options', 'git_failed', 'policy_unreadable', 'unsafe_path'}


def _usage(message):
    raise GitBillsError('usage', message)


def _parse_args(args, values=(), bools=(), multi=()):
    opts, pos = {}, []
    v, b = set(values) | set(multi), set(bools) | {'--help', '-h'}
    i = 0
    while i < len(args):
        a = args[i]
        if a == '--':
            pos += args[i + 1:]
            break
        if a in b:
            opts['--help' if a == '-h' else a] = True
            i += 1
            continue
        eq = a.find('=') if a.startswith('--') else -1
        name = a[:eq] if eq > 0 else a
        if name in v:
            many = name in multi
            if name in opts and not many:
                _usage('%s given twice' % name)
            if eq > 0:
                value = a[eq + 1:]
            else:
                nxt = args[i + 1] if i + 1 < len(args) else None
                if nxt is None or (nxt.startswith('--') and len(nxt) > 2):
                    _usage('%s needs a value' % name)
                value = nxt
                i += 1
            opts[name] = opts.get(name, []) + [value] if many else value
            i += 1
            continue
        if name in b:
            _usage('%s takes no value' % name)
        if a.startswith('-') and a != '-':
            _usage('unknown option %s' % display_text(a, 60))
        pos.append(a)
        i += 1
    return opts, pos


def _exclusive(opts, names):
    given = [n for n in names if n in opts]
    if len(given) > 1:
        _usage('%s cannot be combined' % ' and '.join(given))


def _read_input(src, ctx, max_bytes, what):
    if src == '':
        _usage('%s needs a file path, or - for standard input' % what)
    if src == '-':
        r = ctx['read_stdin'](max_bytes)
        if r.get('over'):
            _usage('%s from standard input is over %d bytes' % (what, max_bytes))
        return decode_utf8(r['bytes'])
    r = safe_read_file(os.path.join(ctx['cwd'], src), max_bytes, ctx['cwd'])
    if 'error' in r:
        _usage('%s %s: %s' % (what, display_text(src, 200), READ_ERRORS[r['error']]))
    return decode_utf8(r['bytes'])


def _cmd_preflight(args, ctx):
    opts, pos = _parse_args(args, ['--diff', '--base', '--title', '--body', '--body-file', '--repo', '--pr', '--policy', '--cwd',
                                   '--author'], ['--json', '--markdown', '--sarif', '--junit', '--claude-rule', '--no-policy', '--require-linked-issue'])
    if opts.get('--help'):
        ctx['out'](HELP['preflight'])
        return 0
    if pos:
        _usage('unexpected argument %s' % display_text(pos[0], 60))
    for group in (['--json', '--markdown', '--sarif', '--junit', '--claude-rule'], ['--diff', '--base'], ['--body', '--body-file'], ['--policy', '--no-policy']):
        _exclusive(opts, group)
    author = (None if '--author' not in opts else clean_login(opts['--author']) if opts.get('--markdown')
              else _usage('--author needs --markdown'))
    work = os.path.abspath(os.path.join(ctx['cwd'], opts.get('--cwd', '.')))
    if not os.path.isdir(work):
        _usage('--cwd is not a folder')
    root = find_repo_root(work)
    repo = None
    if '--repo' in opts:
        repo = clean_repo(opts['--repo'])
    elif '--diff' not in opts:
        try:
            d = detect_github_repo(root)
            repo = clean_repo(d) if d else None
        except GitBillsError:
            repo = None
    if opts.get('--claude-rule'):
        if any(k in opts for k in ('--diff', '--base', '--title', '--body', '--body-file', '--pr', '--policy', '--no-policy', '--require-linked-issue')):
            _usage('--claude-rule takes only --repo and --cwd')
        ctx['out'](render_agent_rule(repo))
        return 0
    pr_number = None
    if '--pr' in opts:
        if not re.match(r'^[1-9][0-9]{0,8}\Z', opts['--pr'], re.ASCII) or not opts['--pr'].isascii():
            _usage('--pr must be a whole number from 1')
        pr_number = int(opts['--pr'])
    body = _read_input(opts['--body-file'], ctx, MAX_BODY_CHARS * 4, '--body-file') if '--body-file' in opts else opts.get('--body', '')
    file = None if opts.get('--no-policy') or '--policy' not in opts else os.path.abspath(os.path.join(ctx['cwd'], opts['--policy']))
    roots, note, base_policy = [], None, None
    if '--diff' in opts:
        diff = _read_input(opts['--diff'], ctx, MAX_DIFF_BYTES, '--diff')
        label = 'standard input' if opts['--diff'] == '-' else display_text(opts['--diff'], 200)
    else:
        # git mode: the policy is AGENTS.md as the base commit holds it, never the change's own copy.
        r = collect_git_diff(work, opts.get('--base'), ctx['env'], MAX_DIFF_BYTES, not opts.get('--no-policy') and file is None)
        if 'error' in r:
            ctx['err']('gitbills preflight: %s' % r['error'])
            return 2
        diff, roots, note, label = r['diff'], r['roots'], r['note'], r['label']
        base_policy = r.get('policy')
    policy = source = policy_path = None
    if not opts.get('--no-policy'):
        p = base_policy if base_policy is not None else read_policy_file(root or work, file)
        shown = 'AGENTS.md' if file is None else display_text(opts['--policy'], 200)
        if 'error' in p:
            _usage('%s: %s' % (display_text(p['source'], 200) if base_policy is not None else shown, READ_ERRORS[p['error']]))
        policy = p['text']
        source = None if policy is None else p['source'] if base_policy is not None else shown
        policy_path = 'AGENTS.md' if file is None else repo_path(root, file)
    report = evaluate_preflight(diff, opts.get('--title', ''), body, repo, pr_number, policy, source, roots,
                                clean_origin(ctx['env'].get('GITBILLS_ORIGIN')), True, policy_path,
                                require_linked_issue=bool(opts.get('--require-linked-issue')))
    if opts.get('--json'):
        ctx['out'](ascii_json(report))
    elif opts.get('--sarif'):
        ctx['out'](serialize_preflight_sarif(report))
    elif opts.get('--junit'):
        ctx['out'](format_preflight_junit(report))
    elif opts.get('--markdown'):
        s = None
        if author:
            try:
                s = _standing(author, ctx)
            except GitBillsError as e:
                ctx['err']('gitbills preflight: note: no standing for @%s: %s' % (author, e.message))
        ctx['out']('%s\n%s' % (report['markdown_receipt'], format_standing_markdown(s)) if s else report['markdown_receipt'])
    else:
        ctx['out']('%s\n  Diff: %s' % (format_preflight_terminal(report), label))
    if note:
        ctx['err']('gitbills preflight: note: %s' % note)
    return report['exit_code']


def _policy_target(target, ctx):
    if target is None:
        root = find_repo_root(ctx['cwd']) or ctx['cwd']
        return {'kind': 'local', 'file': os.path.join(root, 'AGENTS.md'), 'label': 'AGENTS.md'}
    path = os.path.abspath(os.path.join(ctx['cwd'], target))
    if os.path.lexists(path):
        return {'kind': 'local', 'file': os.path.join(path, 'AGENTS.md') if os.path.isdir(path) and not os.path.islink(path) else path,
                'label': display_text(target, 200)}
    if re.match(r'^https://', target, re.I) or re.match(r'^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+\Z', target, re.ASCII):
        return {'kind': 'remote', 'repo': clean_repo(target)}
    _usage('%s: no such file, and not OWNER/REPO' % display_text(target, 200))


def _remote_opts(ctx):
    return remote_options(ctx['env'])


def _standing(login, ctx):
    o = _remote_opts(ctx)
    return fetch_standing(login, o['origin'], ctx['opener'], o['github_api'], o['token'])


def _cmd_policy(args, ctx):
    opts, pos = _parse_args(args, (), ['--init', '--write', '--json'])
    if opts.get('--help'):
        ctx['out'](HELP['policy'])
        return 0
    if len(pos) > 1:
        _usage('unexpected argument %s' % display_text(pos[1], 60))
    if opts.get('--write') and not opts.get('--init'):
        _usage('--write needs --init')
    if opts.get('--init'):
        if not opts.get('--write'):
            ctx['out'](ascii_json({'protocol': POLICY_PROTOCOL, 'block': POLICY_BLOCK}) if opts.get('--json') else POLICY_BLOCK)
            return 0
        t = _policy_target(pos[0] if pos else None, ctx)
        if t['kind'] != 'local':
            _usage('--init --write writes a local AGENTS.md: pass a folder or a file path')
        existing = ''
        if os.path.lexists(t['file']):
            r = safe_read_file(t['file'], 262_144)
            if 'error' in r:
                _usage('%s: %s' % (t['label'], READ_ERRORS[r['error']]))
            existing = decode_utf8(r['bytes'])
        try:
            nxt = append_policy_block(existing)
        except ValueError as e:
            ctx['err']('gitbills policy: %s' % e)
            return 1
        suffix = nxt[len(existing):]
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(t['file'], flags, 0o644)
        try:
            os.write(fd, suffix.encode('utf-8'))
        finally:
            os.close(fd)
        ctx['out']('gitbills policy: added "## Pull requests from agents" to %s' % t['label'])
        return 0
    t = _policy_target(pos[0] if pos else None, ctx)
    remote = t['kind'] == 'remote'
    server = None
    if remote:
        o = _remote_opts(ctx)
        r = fetch_remote_policy(t['repo'], o['origin'], o['github_api'], o['token'], ctx['opener'])
        text = r['text'] or ''
        source = '%s (no AGENTS.md)' % r['source'] if r['text'] is None else r['source']
        server = r['server']
    else:
        r = safe_read_file(t['file'], 262_144)
        if r.get('error') == 'missing':
            text, source = '', '%s (missing)' % t['label']
        elif 'error' in r:
            _usage('%s: %s' % (t['label'], READ_ERRORS[r['error']]))
        else:
            text, source = decode_utf8(r['bytes']), t['label']
    p = parse_policy(text)
    if opts.get('--json'):
        ctx['out'](ascii_json(dict(p, source=source, server=server) if remote else dict(p, source=source)))
    else:
        ctx['out'](format_policy_terminal(p, source) + ('\n' + format_server_policy(server) if remote else ''))
    return 0 if p['found'] else 1


def _cmd_triage(args, ctx):
    opts, pos = _parse_args(args, ['--limit'], ['--json', '--markdown'])
    if opts.get('--help'):
        ctx['out'](HELP['triage'])
        return 0
    _exclusive(opts, ['--json', '--markdown'])
    if len(pos) != 1:
        _usage('name one repository: gitbills triage OWNER/REPO')
    repo = clean_repo(pos[0])
    limit = 12
    if '--limit' in opts:
        if not re.match(r'^[0-9]{1,2}\Z', opts['--limit'], re.ASCII) or not 1 <= int(opts['--limit']) <= 20:
            _usage('--limit must be 1 to 20')
        limit = int(opts['--limit'])
    o = _remote_opts(ctx)
    t = fetch_triage(repo, o['origin'], limit, ctx['opener'])
    fill_head_shas(t, o['github_api'], o['token'], ctx['opener'])
    ctx['out'](ascii_json(t) if opts.get('--json') else format_triage_markdown(t) if opts.get('--markdown') else format_triage_terminal(t))
    return 0


def _cmd_receipt(args, ctx):
    opts, pos = _parse_args(args, (), ['--json', '--markdown'])
    if opts.get('--help'):
        ctx['out'](HELP['receipt'])
        return 0
    _exclusive(opts, ['--json', '--markdown'])
    if len(pos) != 1:
        _usage('name one pull request: gitbills receipt OWNER/REPO#N')
    repo, number = parse_pr_ref(pos[0])
    r = fetch_receipt(repo, number, _remote_opts(ctx)['origin'], ctx['opener'])
    ctx['out'](ascii_json(r) if opts.get('--json') else format_receipt_markdown(r) if opts.get('--markdown') else format_receipt_terminal(r))
    return 0


_GH_ENV = {'GH_PROMPT_DISABLED': '1', 'GH_NO_UPDATE_NOTIFIER': '1', 'NO_COLOR': '1', 'GH_PAGER': 'cat'}


def _default_run(file, args, cwd, env, input_text=None):
    """Run a program without a shell: {'ok', 'stdout'}. The body travels on stdin, never through argv or a shell."""
    full = dict(env)
    full.update(_GH_ENV)
    try:
        p = subprocess.run([file, *args], cwd=cwd, env=full, input=(input_text or '').encode('utf-8'),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, shell=False, check=False)
    except (OSError, subprocess.SubprocessError):
        return {'ok': False, 'stdout': ''}
    return {'ok': p.returncode == 0, 'stdout': decode_utf8(p.stdout)}


def _cmd_vouch(args, ctx):
    opts, pos = _parse_args(args, (), ['--scout', '--post'])
    if opts.get('--help'):
        ctx['out'](HELP['vouch'])
        return 0
    if len(pos) != 2:
        _usage('usage: gitbills vouch OWNER/REPO#N SHA [--scout] [--post]')
    repo, number = parse_pr_ref(pos[0])
    sha = clean_sha(pos[1])
    command = vouch_command(sha, bool(opts.get('--scout')))
    if not opts.get('--post'):
        ctx['out'](command)
        return 0
    gh = find_executable('gh', ctx['env'], (ctx['cwd'], find_repo_root(ctx['cwd']) or ctx['cwd']))
    if not gh:
        ctx['err']('gitbills vouch: gh (GitHub CLI) was not found on PATH outside this checkout; paste this comment yourself:')
        ctx['out'](command)
        return 1
    head = ctx['run'](gh, ['api', 'repos/%s/pulls/%d' % (repo, number), '--jq', '.head.sha'], ctx['cwd'], ctx['env'])
    head_sha = head['stdout'].strip().lower() if head['ok'] else ''
    if not re.match(r'^[0-9a-f]{40}\Z', head_sha, re.ASCII):
        ctx['err']('gitbills vouch: could not read the head commit of %s#%d with gh api' % (repo, number))
        return 1
    if head_sha != sha:
        ctx['err']('gitbills vouch: not posted: %s#%d is now at %s, not %s. Review that commit, then vouch for it.' % (repo, number, head_sha, sha))
        return 1
    posted = ctx['run'](gh, ['pr', 'comment', str(number), '--repo', repo, '--body-file', '-'], ctx['cwd'], ctx['env'], command + '\n')
    if not posted['ok']:
        ctx['err']('gitbills vouch: gh pr comment failed for %s#%d' % (repo, number))
        return 1
    ctx['out']('Posted on %s#%d: %s' % (repo, number, command))
    return 0


def _cmd_self_vouch(args, ctx):
    opts, pos = _parse_args(args, ['--tx', '--login', '--handle', '--origin'], ['--json'])
    if opts.get('--help'):
        ctx['out'](HELP['self-vouch'])
        return 0
    if len(pos) != 1:
        _usage('name one pull request: gitbills self-vouch OWNER/REPO#N --tx HEX --login LOGIN')
    if not opts.get('--tx'):
        _usage('missing required --tx <8..64hex>')
    if not opts.get('--login'):
        _usage('missing required --login <github_login>')
    pr_repo, pr_num = parse_pr_ref(pos[0])
    tx_id = clean_clearing_tx(opts['--tx'])
    login = clean_login(opts['--login'])
    handle = clean_self_vouch_handle(opts['--handle']) if '--handle' in opts else None
    o = _remote_opts(ctx)
    origin = clean_origin(opts['--origin']) if '--origin' in opts else o['origin']
    res = post_self_vouch(
        pr_ref='%s#%d' % (pr_repo, pr_num),
        clearing_tx_id=tx_id,
        github_login=login,
        handle=handle,
        origin=origin,
        opener=ctx['opener'],
    )
    ctx['out'](ascii_json(res) if opts.get('--json') else format_self_vouch_terminal(res))
    return 0



def _cmd_post_bounty(args, ctx):
    opts, pos = _parse_args(args, ['--credits', '--cmd', '--ecosystem', '--handle', '--origin'], ['--json'])
    if opts.get('--help'):
        ctx['out'](HELP['post-bounty'])
        return 0
    if len(pos) != 1:
        _usage('name one GitHub issue URL: gitbills post-bounty https://github.com/OWNER/REPO/issues/N')
    canonical_url, _, _ = clean_issue_url(pos[0])
    credits = clean_bounty_credits(opts['--credits']) if '--credits' in opts else 5
    cmd = clean_bounty_cmd(opts['--cmd']) if '--cmd' in opts else None
    ecosystem = clean_bounty_ecosystem(opts['--ecosystem']) if '--ecosystem' in opts else None
    handle = clean_self_vouch_handle(opts['--handle']) if '--handle' in opts else None
    o = _remote_opts(ctx)
    origin = clean_origin(opts['--origin']) if '--origin' in opts else o['origin']
    res = post_bounty(
        issue_url=canonical_url,
        credits=credits,
        cmd=cmd,
        ecosystem=ecosystem,
        handle=handle,
        origin=origin,
        opener=ctx['opener'],
    )
    ctx['out'](ascii_json(res) if opts.get('--json') else format_posted_bounty_terminal(res))
    return 0



def _cmd_init(args, ctx):
    opts, pos = _parse_args(
        args,
        ['--repo', '--cwd', '--action-sha'],
        ['--all', '--mcp', '--agents-md', '--pr-template', '--dry-run', '--write', '--force', '--private', '--publish-proof', '--json', '--markdown'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['init'])
        return 0
    if pos:
        _usage('init takes flags (--repo, --cwd, --all, --mcp, --agents-md, --pr-template, --dry-run, --force, --private, --publish-proof), not positional arguments.')
    if opts.get('--json') and opts.get('--markdown'):
        _usage('--json and --markdown cannot be used together.')
    if opts.get('--dry-run') and opts.get('--write'):
        _usage('--dry-run and --write cannot be used together.')
    do_write = not bool(opts.get('--dry-run'))
    res = init_repository(
        cwd=opts['--cwd'] if '--cwd' in opts else ctx['cwd'],
        repo=opts['--repo'] if '--repo' in opts else None,
        private_repo=bool(opts.get('--private')),
        publish_proof=bool(opts.get('--publish-proof')),
        write=do_write,
        force=bool(opts.get('--force')),
        action_sha=opts['--action-sha'] if '--action-sha' in opts else None,
        all=bool(opts.get('--all')),
        mcp=bool(opts.get('--mcp')),
        agents_md=bool(opts.get('--agents-md')),
        pr_template=bool(opts.get('--pr-template')),
    )
    if opts.get('--json'):
        ctx['out'](ascii_json(res))
    elif opts.get('--markdown'):
        ctx['out'](format_init_markdown(res))
    else:
        ctx['out'](format_init_terminal(res))
    return 0


def _cmd_submit_work(args, ctx):
    opts, pos = _parse_args(
        args,
        ['--pr', '--login', '--bill-id', '--issue-url', '--obs', '--sha', '--summary', '--origin'],
        ['--json', '--markdown'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['submit-work'])
        return 0
    if pos:
        _usage('submit-work takes flags (--pr and --login), not positional arguments.')
    if opts.get('--json') and opts.get('--markdown'):
        _usage('--json and --markdown cannot be used together.')
    if '--pr' not in opts:
        _usage('pass --pr <https://github.com/OWNER/REPO/pull/N | OWNER/REPO#N>.')
    if '--login' not in opts:
        _usage('pass --login <github_login>.')
    canonical_pr_url, _, _, _ = clean_work_pr_ref(opts['--pr'])
    login = clean_login(opts['--login'])
    bill_id = clean_work_bill_id(opts['--bill-id']) if '--bill-id' in opts else None
    issue_url = clean_issue_url(opts['--issue-url'])[0] if '--issue-url' in opts else None
    observation_id = clean_work_observation_id(opts['--obs']) if '--obs' in opts else None
    commit_sha = clean_sha(opts['--sha']) if '--sha' in opts else None
    summary = clean_work_summary(opts['--summary']) if '--summary' in opts else None
    o = _remote_opts(ctx)
    origin = clean_origin(opts['--origin']) if '--origin' in opts else o['origin']
    res = submit_work(
        pr_url=canonical_pr_url,
        login=login,
        bill_id=bill_id,
        issue_url=issue_url,
        observation_id=observation_id,
        commit_sha=commit_sha,
        summary=summary,
        origin=origin,
        opener=ctx['opener'],
    )
    if opts.get('--json'):
        ctx['out'](ascii_json(res))
    elif opts.get('--markdown'):
        ctx['out'](format_submitted_work_markdown(res))
    else:
        ctx['out'](format_submitted_work_terminal(res))
    return 0


def _cmd_passport(args, ctx):
    opts, pos = _parse_args(args, (), ['--json', '--markdown'])
    if opts.get('--help'):
        ctx['out'](HELP['passport'])
        return 0
    _exclusive(opts, ['--json', '--markdown'])
    if len(pos) != 1:
        _usage('name one GitHub login: gitbills passport LOGIN')
    o = _remote_opts(ctx)
    p = fetch_passport(clean_login(pos[0]), o['origin'], ctx['opener'])
    ctx['out'](ascii_json(p) if opts.get('--json') else format_passport_markdown(p) if opts.get('--markdown') else format_passport_terminal(p))
    return 0


def _cmd_work(args, ctx):
    opts, pos = _parse_args(args, ['--repo', '--limit', '--origin'], ['--json', '--markdown'])
    if opts.get('--help'):
        ctx['out'](HELP['work'])
        return 0
    _exclusive(opts, ['--json', '--markdown'])
    if len(pos) != 0:
        _usage('gitbills work takes no positional arguments')
    repo = clean_repo(opts['--repo']) if '--repo' in opts else None
    limit = 25
    if '--limit' in opts:
        if not re.match(r'^[0-9]{1,3}\Z', opts['--limit'], re.ASCII) or not 1 <= int(opts['--limit']) <= 100:
            _usage('--limit must be 1 to 100')
        limit = int(opts['--limit'])
    o = _remote_opts(ctx)
    origin = clean_origin(opts['--origin']) if '--origin' in opts else o['origin']
    w = fetch_work(repo=repo, limit=limit, origin=origin, opener=ctx['opener'])
    ctx['out'](ascii_json(w) if opts.get('--json') else format_work_markdown(w) if opts.get('--markdown') else format_work_terminal(w))
    return 0


def _cmd_standing(args, ctx):
    opts, pos = _parse_args(args, (), ['--json', '--markdown'])
    if opts.get('--help'):
        ctx['out'](HELP['standing'])
        return 0
    _exclusive(opts, ['--json', '--markdown'])
    if len(pos) != 1:
        _usage('name one GitHub login: gitbills standing LOGIN')
    s = _standing(clean_login(pos[0]), ctx)
    ctx['out'](ascii_json(s) if opts.get('--json') else format_standing_markdown(s) if opts.get('--markdown') else format_standing_terminal(s))
    return 0


def _cmd_prove(args, ctx):
    cut = args.index('--') if '--' in args else -1
    opts, pos = _parse_args(args if cut < 0 else args[:cut], ['--base', '--test', '--timeout', '--repo', '--sandbox'],
                            ['--json', '--markdown', '--auto'], ['--test-file', '--ro-bind'])
    if opts.get('--help'):
        ctx['out'](HELP['prove'])
        return 0
    if pos:
        _usage('unexpected argument %s' % display_text(pos[0], 60))
    _exclusive(opts, ['--json', '--markdown'])
    if cut >= 0 and '--test' in opts:
        _usage('name the test command once: -- PROGRAM [ARGS...], or --test "COMMAND"')
    if opts.get('--auto') and (cut >= 0 or '--test' in opts):
        _usage('--auto cannot be combined with --test or -- PROGRAM')
    raw_timeout = opts.get('--timeout', '120')
    if not re.match(r'^[0-9]{1,3}\Z', raw_timeout, re.ASCII) or not (1 <= int(raw_timeout) <= 600):
        _usage('--timeout must be 1 to 600 seconds')
    shell_cmd = opts.get('--test')
    if cut < 0 and shell_cmd is None:
        root = find_repo_root(ctx['cwd'])
        det = detect_prove_command(ctx['cwd'], ctx['env'])
        if det is None and root and root != ctx['cwd']:
            det = detect_prove_command(root, ctx['env'])
        if det is None:
            _usage('no test runner detected (package.json, pyproject.toml, Cargo.toml, go.mod); pass -- PROGRAM [ARGS...], or --test "COMMAND"')
        shell_cmd = det['command']
    r = prove_checkout(ctx['cwd'], opts.get('--base'), None if cut < 0 else args[cut + 1:], shell_cmd, opts.get('--test-file'),
                       int(raw_timeout), opts.get('--repo'), ctx['env'],
                       sandbox=opts.get('--sandbox', 'none'), ro_binds=opts.get('--ro-bind') or ())
    ctx['out'](ascii_json(r) if opts.get('--json') else r['markdown_receipt'] if opts.get('--markdown') else format_proof_terminal(r))
    if r['verdict'] == 'no_test_changes':
        ctx['err']('gitbills prove: add a regression test, or name one with --test-file PATH')
    elif r['verdict'] == 'no_tests_executed':
        ctx['err']('gitbills prove: test runner executed 0 tests; pass an explicit test command')
    return r['exit_code']


def _cmd_prove_patch(args, ctx):
    opts, pos = _parse_args(
        args,
        ['--repo', '--diff', '--base', '--test', '--bill', '--wait', '--origin', '--cwd'],
        ['--json', '--markdown'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['prove-patch'])
        return 0
    if pos:
        _usage('prove-patch takes flags (--repo, --diff, --base, --test, --bill, --wait, --origin), not positional arguments.')
    _exclusive(opts, ['--json', '--markdown'])
    work = os.path.abspath(os.path.join(ctx['cwd'], opts.get('--cwd', '.')))
    if not os.path.isdir(work):
        _usage('--cwd is not a folder')
    root = find_repo_root(work)
    wait_seconds = 25
    if '--wait' in opts:
        if not re.match(r'^[0-9]{1,2}\Z', opts['--wait'], re.ASCII) or int(opts['--wait']) > 35:
            _usage('--wait must be 0 to 35 seconds')
        wait_seconds = int(opts['--wait'])
    repo = None
    if '--repo' in opts:
        repo = clean_repo(opts['--repo'])
    else:
        try:
            d = detect_github_repo(root)
            repo = clean_repo(d) if d else None
        except GitBillsError:
            repo = None
    if not repo:
        _usage('could not detect repository from git remote: pass --repo OWNER/REPO')
    base_sha = None
    if '--diff' in opts:
        diff = _read_input(opts['--diff'], ctx, MAX_PATCH_DIFF_BYTES, '--diff')
        if '--base' in opts:
            base_sha = clean_sha(opts['--base'])
    else:
        r = collect_git_diff(work, opts.get('--base'), ctx['env'], MAX_PATCH_DIFF_BYTES, False)
        if 'error' in r:
            ctx['err']('gitbills prove-patch: %s' % r['error'])
            return 2
        diff = r['diff']
        if '--base' in opts and re.match(r'^[0-9a-fA-F]{40}\Z', opts['--base'], re.ASCII):
            base_sha = opts['--base'].lower()
        elif isinstance(r.get('base'), dict) and isinstance(r['base'].get('merge_base'), str) and re.match(r'^[0-9a-f]{40}\Z', r['base']['merge_base'], re.ASCII):
            base_sha = r['base']['merge_base']
    test_cmd = clean_patch_test_command(opts['--test']) if '--test' in opts else None
    bill_id = clean_patch_bill_id(opts['--bill']) if '--bill' in opts else None
    o = _remote_opts(ctx)
    origin = clean_origin(opts['--origin']) if '--origin' in opts else o['origin']
    res = prove_patch(
        repo=repo,
        diff=diff,
        base_sha=base_sha,
        test_command=test_cmd,
        bill_id=bill_id,
        wait_seconds=wait_seconds,
        origin=origin,
        opener=ctx['opener'],
    )
    if opts.get('--json'):
        ctx['out'](ascii_json(res))
    elif opts.get('--markdown'):
        ctx['out'](format_patch_proof_markdown(res))
    else:
        ctx['out'](format_patch_proof_terminal(res))
    return 0


def _cmd_observatory(args, ctx):
    opts, pos = _parse_args(args, ['--verdict', '--repo', '--agent', '--ecosystem', '--house', '--limit', '--origin'], ['--json'])
    if opts.get('--help'):
        ctx['out'](HELP['observatory'])
        return 0
    if pos:
        _usage('unexpected argument %s' % display_text(pos[0], 60))
    limit = 20
    if '--limit' in opts:
        if not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--limit'], re.ASCII) or int(opts['--limit']) > 100:
            _usage('--limit must be 1 to 100')
        limit = int(opts['--limit'])
    orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
    view = fetch_observatory(
        verdict=opts.get('--verdict'),
        repo=opts.get('--repo'),
        agent=opts.get('--agent'),
        ecosystem=opts.get('--ecosystem'),
        house=opts.get('--house'),
        limit=limit,
        origin=orig,
        opener=ctx['opener'],
    )
    ctx['out'](ascii_json(view) if opts.get('--json') else format_observatory_terminal(view))
    return 0


def _cmd_observe(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['observe'])
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['observe'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills observe verify [FILE|-] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'observation JSON')
        res = verify_observation(raw)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_observe_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'list':
        opts, pos = _parse_args(args[1:], ['--repo', '--pr', '--verdict', '--observer', '--agent', '--ecosystem',
                                           '--house', '--limit', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['observe'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        limit = 20
        if '--limit' in opts:
            if not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--limit'], re.ASCII) or int(opts['--limit']) > 100:
                _usage('--limit must be 1 to 100')
            limit = int(opts['--limit'])
        repo = opts.get('--repo')
        pr = None
        if '--pr' in opts:
            if re.match(r'^[1-9][0-9]{0,7}\Z', opts['--pr'], re.ASCII) and int(opts['--pr']) <= 10_000_000:
                pr = int(opts['--pr'])
            else:
                parsed_pr = parse_bill_pr_option(opts['--pr'], repo)
                repo = parsed_pr['repo']
                pr = parsed_pr['pr_number']
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        view = fetch_observations(
            repo=repo,
            pr=pr,
            verdict=opts.get('--verdict'),
            observer=opts.get('--observer'),
            agent=opts.get('--agent'),
            ecosystem=opts.get('--ecosystem'),
            house=opts.get('--house'),
            limit=limit,
            origin=orig,
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(view) if opts.get('--json') else format_observe_list_terminal(view))
        return 0

    run_args = args[1:] if head == 'run' else args
    cut = run_args.index('--') if '--' in run_args else -1
    opts, pos = _parse_args(
        run_args if cut < 0 else run_args[:cut],
        ['--sandbox', '--base', '--head', '--test', '--timeout', '--repo', '--pr', '--agent', '--ecosystem',
         '--house', '--id', '--identity', '--network', '--observation-id', '--origin'],
        ['--post', '--json'],
        ['--test-file', '--ro-bind'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['observe'])
        return 0
    if pos:
        _usage('unknown observe action %s (expected run, verify or list)' % display_text(pos[0], 60))
    _exclusive(opts, ['--id', '--identity'])
    if (cut < 0) == ('--test' not in opts):
        _usage('name the test command once: -- PROGRAM [ARGS...], or --test "COMMAND"')
    if not re.match(r'^[0-9]{1,3}\Z', opts.get('--timeout', '0'), re.ASCII):
        _usage('--timeout must be 1 to 600 seconds')
    resolved_repo = clean_bill_repo(opts['--repo']) if '--repo' in opts else None
    pr_number = 0
    if '--pr' in opts:
        raw_pr = opts['--pr'].strip()
        if re.match(r'^[1-9][0-9]{0,7}\Z', raw_pr, re.ASCII) and int(raw_pr) <= 10_000_000:
            pr_number = int(raw_pr)
        else:
            parsed_pr = parse_bill_pr_option(raw_pr, resolved_repo)
            resolved_repo = parsed_pr['repo']
            pr_number = parsed_pr['pr_number']
    obs_id = opts.get('--observation-id')
    if obs_id is not None and not OBSERVATION_ID_RE.match(obs_id):
        fail('invalid_field', '--observation-id must match gbo_<16 lowercase hex>')
    r = prove_checkout(
        ctx['cwd'],
        opts.get('--base'),
        None if cut < 0 else run_args[cut + 1:],
        opts.get('--test'),
        opts.get('--test-file'),
        int(opts.get('--timeout', '120')),
        resolved_repo,
        ctx['env'],
        head=opts.get('--head'),
        always_run_pass_after=True,
        sandbox=opts.get('--sandbox', 'none'),
        ro_binds=opts.get('--ro-bind') or (),
    )
    fb_to = isinstance(r.get('fail_before'), dict) and r['fail_before'].get('timed_out')
    pa_to = isinstance(r.get('pass_after'), dict) and r['pass_after'].get('timed_out')
    if r['verdict'] not in OBSERVATION_VERDICTS or fb_to or pa_to:
        ctx['out'](ascii_json(r) if opts.get('--json') else format_proof_terminal(r))
        return r['exit_code']
    identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
    ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
    network = opts.get('--network') or ident.get('network') or 'valun-testnet-1'
    obs = create_observation_from_proof(
        r,
        ident,
        network=network,
        observation_id=obs_id,
        repo=resolved_repo if resolved_repo is not None else r['repo'],
        pr_number=pr_number,
        sandbox_mode=r['sandbox_mode'],
        agent_attribution=opts.get('--agent'),
        ecosystem=opts.get('--ecosystem'),
        house_handle=opts.get('--house'),
    )
    orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
    result = {
        'protocol': OBSERVATION_PROTOCOL,
        'observation': obs,
        'proof_verdict': obs['verdict'],
        'sandbox_mode': obs['sandbox_mode'],
        'posted': False,
    }
    if opts.get('--post'):
        server_receipt = post_observation(obs, orig, ctx['opener'])
        result['posted'] = True
        result['tx_url'] = '%s/tx/%s' % (orig, obs['observation_id'])
        result['badge_url'] = '%s/badge/tx/%s.svg' % (orig, obs['observation_id'])
        result['server_receipt'] = server_receipt
    ctx['out'](ascii_json(result) if opts.get('--json') else format_observe_run_terminal(result))
    return 0


def _cmd_verify_request(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['verify-request'])
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['verify-request'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills verify-request verify [FILE|-] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'verify-request JSON')
        res = verify_verify_request(raw)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_verify_request_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'post':
        opts, pos = _parse_args(
            args[1:],
            ['--pr', '--repo', '--head', '--commit', '--diff-sha256', '--target-diff-sha256', '--reward', '--amount',
             '--expires-days', '--request-id', '--network', '--id', '--identity', '--origin'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['verify-request'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        for g in (['--head', '--commit'], ['--diff-sha256', '--target-diff-sha256'], ['--reward', '--amount'], ['--id', '--identity']):
            _exclusive(opts, g)
        raw_head = opts.get('--head') if '--head' in opts else opts.get('--commit')
        if '--pr' not in opts or raw_head is None:
            _usage('verify-request post requires --pr <OWNER/REPO#N | PR_URL | N> and --head <40_HEX_SHA>')
        pr_info = parse_bill_pr_option(opts['--pr'], opts.get('--repo'))
        target_head_sha = clean_sha(raw_head)
        raw_reward = opts.get('--reward') if '--reward' in opts else opts.get('--amount')
        if raw_reward is None:
            reward_units = 50_000
        elif re.match(r'^[1-9][0-9]{0,12}\Z', raw_reward, re.ASCII) and int(raw_reward) <= 1_000_000_000_000:
            reward_units = int(raw_reward)
        else:
            fail('invalid_field', '--reward must be a whole number from 1 to 1000000000000')
        if '--expires-days' not in opts:
            expires_days = 30
        elif re.match(r'^[1-9][0-9]?\Z', opts['--expires-days'], re.ASCII) and int(opts['--expires-days']) <= 90:
            expires_days = int(opts['--expires-days'])
        else:
            fail('invalid_field', '--expires-days must be a whole number from 1 to 90')
        req_id = opts.get('--request-id')
        if req_id is not None and not VERIFY_REQUEST_ID_RE.match(req_id):
            fail('invalid_field', '--request-id must match gbrq_<16 lowercase hex>')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        req = create_verify_request({
            'network': opts.get('--network') or ident.get('network') or 'valun-testnet-1',
            'request_id': req_id,
            'requester_handle': ident['handle'],
            'repo': pr_info['repo'],
            'pr_number': pr_info['pr_number'],
            'target_head_sha': target_head_sha,
            'target_diff_sha256': opts.get('--diff-sha256') if '--diff-sha256' in opts else opts.get('--target-diff-sha256'),
            'reward_units': reward_units,
            'expires_days': expires_days,
        }, ident['secret_key'])
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        result = {'protocol': VERIFY_REQUEST_PROTOCOL, 'verify_request': req, 'posted': False}
        if opts.get('--post'):
            server_receipt = post_verify_request(req, orig, ctx['opener'])
            result['posted'] = True
            result['tx_url'] = '%s/tx/%s' % (orig, req['request_id'])
            result['badge_url'] = '%s/badge/tx/%s.svg' % (orig, req['request_id'])
            result['server_receipt'] = server_receipt
        ctx['out'](ascii_json(result) if opts.get('--json') else format_verify_request_post_terminal(result))
        return 0
    if head is None or head == 'list' or head.startswith('-'):
        list_args = args[1:] if head == 'list' else args
        opts, pos = _parse_args(list_args, ['--status', '--repo', '--requester', '--limit', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['verify-request'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        limit = 20
        if '--limit' in opts:
            if not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--limit'], re.ASCII) or int(opts['--limit']) > 100:
                _usage('--limit must be 1 to 100')
            limit = int(opts['--limit'])
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        view = fetch_verify_requests(
            status=opts.get('--status'),
            repo=opts.get('--repo'),
            requester=opts.get('--requester'),
            limit=limit,
            origin=orig,
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(view) if opts.get('--json') else format_verify_request_list_terminal(view))
        return 0
    _usage('unknown verify-request action %s (expected post, list or verify)' % display_text(head, 60))


def _cmd_attest(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['attest'])
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['attest'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills attest verify [FILE|-] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'attestation input')
        res = verify_attestation(raw)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_attest_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'list':
        opts, pos = _parse_args(args[1:], ['--repo', '--pr', '--attester'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['attest'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        repo = opts.get('--repo')
        pr = None
        if '--pr' in opts:
            if re.match(r'^[1-9][0-9]{0,7}\Z', opts['--pr'], re.ASCII) and int(opts['--pr']) <= 10_000_000:
                pr = int(opts['--pr'])
            else:
                parsed_pr = parse_bill_pr_option(opts['--pr'], repo)
                repo = parsed_pr['repo']
                pr = parsed_pr['pr_number']
        view = fetch_attestations(repo, pr, opts.get('--attester'), _remote_opts(ctx)['origin'], ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_attest_list_terminal(view))
        return 0

    run_args = args[1:] if head == 'run' else args
    cut = run_args.index('--') if '--' in run_args else -1
    opts, pos = _parse_args(
        run_args if cut < 0 else run_args[:cut],
        ['--base', '--test', '--timeout', '--repo', '--pr', '--id', '--identity', '--network',
         '--attestation-id', '--claim-scout'],
        ['--trailer', '--post', '--json'],
        ['--test-file'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['attest'])
        return 0
    if pos:
        _usage('unknown attest action %s (expected run, verify or list)' % display_text(pos[0], 60))
    _exclusive(opts, ['--id', '--identity'])
    if (cut < 0) == ('--test' not in opts):
        _usage('name the test command once: -- PROGRAM [ARGS...], or --test "COMMAND"')
    if not re.match(r'^[0-9]{1,3}\Z', opts.get('--timeout', '0'), re.ASCII):
        _usage('--timeout must be 1 to 600 seconds')
    resolved_repo = clean_bill_repo(opts['--repo']) if '--repo' in opts else None
    pr_number = 0
    if '--pr' in opts:
        raw_pr = opts['--pr'].strip()
        if re.match(r'^[1-9][0-9]{0,7}\Z', raw_pr, re.ASCII) and int(raw_pr) <= 10_000_000:
            pr_number = int(raw_pr)
        else:
            parsed_pr = parse_bill_pr_option(raw_pr, resolved_repo)
            resolved_repo = parsed_pr['repo']
            pr_number = parsed_pr['pr_number']
    claim_scout_id = opts.get('--claim-scout')
    if claim_scout_id is not None and not SCOUT_BILL_ID_RE.match(claim_scout_id):
        fail('invalid_field', '--claim-scout must match gbs_<16 lowercase hex>')
    attestation_id = opts.get('--attestation-id')
    if attestation_id is not None and not ATTESTATION_ID_RE.match(attestation_id):
        fail('invalid_field', '--attestation-id must match gba_<16 lowercase hex>')
    if '--network' in opts and not re.match(r'^[A-Za-z0-9._-]{2,48}\Z', opts['--network'], re.ASCII):
        fail('invalid_field', '--network must be 2 to 48 ASCII letters, digits, ., _ or -')

    r = prove_checkout(
        ctx['cwd'],
        opts.get('--base'),
        None if cut < 0 else run_args[cut + 1:],
        opts.get('--test'),
        opts.get('--test-file'),
        int(opts.get('--timeout', '120')),
        resolved_repo,
        ctx['env'],
    )
    if r['verdict'] != 'proven':
        ctx['out'](ascii_json(r) if opts.get('--json') else format_proof_terminal(r))
        if r['verdict'] == 'no_test_changes':
            ctx['err']('gitbills attest: add a regression test, or name one with --test-file PATH')
        return r['exit_code']

    identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
    ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
    network = opts.get('--network') or ident['network'] or 'valun-testnet-1'
    att = sign_proof_attestation(
        r,
        ident,
        network=network,
        attestation_id=attestation_id,
        repo=resolved_repo if resolved_repo is not None else r['repo'],
        pr_number=pr_number,
    )
    trailer = format_attestation_trailer(att)
    result = {
        'protocol': ATTESTATION_PROTOCOL,
        'attestation': att,
        'trailer': trailer,
        'posted': False,
    }
    if opts.get('--post'):
        server_receipt = post_attestation(att, _remote_opts(ctx)['origin'], ctx['opener'])
        result['posted'] = True
        result['server_receipt'] = server_receipt
    if claim_scout_id is not None:
        claim_receipt = claim_scout_bill(
            {'scout_bill_id': claim_scout_id, 'attestation': att},
            _remote_opts(ctx)['origin'],
            ctx['opener'],
        )
        result['claimed_scout_bill_id'] = claim_scout_id
        result['scout_claim_receipt'] = claim_receipt
    ctx['out'](ascii_json(result) if opts.get('--json') else trailer if opts.get('--trailer') else format_attest_run_terminal(result))
    return 0


def _cmd_clear(args, ctx):
    head = args[0] if args else None
    if head == 'solve':
        opts, pos = _parse_args(args[1:], ['--network'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills clear solve <FILE|-> [--network NET] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 4_194_304, 'obligations JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'obligations input is not valid JSON')
        if isinstance(parsed, list):
            obligations = parsed
            net = opts.get('--network', 'valun-testnet-1')
        elif isinstance(parsed, dict) and isinstance(parsed.get('obligations'), list):
            obligations = parsed['obligations']
            net = opts.get('--network') or (parsed['network'] if isinstance(parsed.get('network'), str) else 'valun-testnet-1')
        else:
            fail('invalid_field', 'obligations input must be a JSON array or {obligations: [...]}')
        batch = solve_multilateral_clearing(obligations, network=net)
        ctx['out'](ascii_json(batch) if opts.get('--json') else format_clearing_batch_terminal(batch))
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills clear verify <FILE|-> [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 4_194_304, 'clearing batch JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'clearing batch input is not valid JSON')
        res = verify_clearing_batch(parsed)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_clearing_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'settle-residual':
        opts, pos = _parse_args(
            args[1:],
            ['--batch-sha256', '--debtor', '--creditor', '--payer', '--amount', '--preimage', '--payment-hash',
             '--residual-id', '--id', '--identity', '--network', '--origin'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        if ('--batch-sha256' not in opts or '--debtor' not in opts or '--creditor' not in opts
                or '--amount' not in opts or '--preimage' not in opts):
            _usage('clear settle-residual requires --batch-sha256, --debtor, --creditor, --amount and --preimage')
        if re.match(r'^[1-9][0-9]{0,12}\Z', opts['--amount'], re.ASCII) and int(opts['--amount']) <= 1_000_000_000_000:
            amount_units = int(opts['--amount'])
        else:
            fail('invalid_field', '--amount must be a whole number from 1 to 1000000000000')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        rec = create_residual_settlement({
            'network': opts.get('--network') or ident.get('network') or 'valun-testnet-1',
            'residual_id': opts.get('--residual-id'),
            'batch_sha256': opts['--batch-sha256'],
            'debtor_handle': opts['--debtor'],
            'payer_handle': opts.get('--payer') or ident['handle'],
            'creditor_handle': opts['--creditor'],
            'amount_units': amount_units,
            'preimage': opts['--preimage'],
            'payment_hash': opts.get('--payment-hash'),
        }, ident['secret_key'])
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        result = dict(rec)
        result['settlement'] = rec
        if opts.get('--post'):
            server_receipt = post_residual_settlement(rec, orig, ctx['opener'])
            result['posted'] = True
            result['tx_url'] = '%s/tx/%s' % (orig, rec['residual_id'])
            result['server_receipt'] = server_receipt
        else:
            result['posted'] = False
        ctx['out'](ascii_json(result) if opts.get('--json') else format_residual_settle_terminal(result))
        return 0
    if head == 'verify-residual':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills clear verify-residual <FILE|-> [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'residual settlement JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'residual settlement input is not valid JSON')
        res = verify_residual_settlement(parsed)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_residual_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'residuals':
        opts, pos = _parse_args(args[1:], ['--batch-sha256', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        view = fetch_residual_settlements(opts.get('--batch-sha256'), orig, ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_residual_list_terminal(view))
        return 0
    if head == 'tick':
        opts, pos = _parse_args(args[1:], ['--network', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        res = tick_clearing(network=opts.get('--network'), origin=orig, opener=ctx['opener'])
        ctx['out'](ascii_json(res) if opts.get('--json') else format_clearing_tick_terminal(res))
        return 0
    if head == 'scorecard':
        opts, pos = _parse_args(args[1:], ['--handle', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if len(pos) > 1 or (len(pos) == 1 and '--handle' in opts):
            _usage('usage: gitbills clear scorecard [--handle HANDLE] [--origin URL] [--json]')
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        handle = opts['--handle'] if '--handle' in opts else (pos[0] if pos else None)
        view = fetch_par_scorecard(handle=handle, origin=orig, opener=ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_par_scorecard_terminal(view))
        return 0
    if head is None or head == 'status' or head.startswith('-'):
        status_args = args[1:] if head == 'status' else args
        opts, pos = _parse_args(status_args, ['--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['clear'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        view = fetch_clearing(orig, ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_clearing_batch_terminal(view))
        return 0
    _usage('unknown clear action %s (expected status, tick, scorecard, solve, verify, settle-residual, verify-residual or residuals)' % display_text(head, 60))


def _cmd_challenge(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['challenge'])
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], ['--target-diff-sha256'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['challenge'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills challenge verify [FILE|-] [--target-diff-sha256 HEX64] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'challenge JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'challenge input is not valid JSON')
        res = verify_challenge(parsed, target_diff_sha256=opts.get('--target-diff-sha256'))
        ctx['out'](ascii_json(res) if opts.get('--json') else format_challenge_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'list':
        opts, pos = _parse_args(args[1:], ['--attestation-id', '--repo', '--outcome', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['challenge'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        view = fetch_challenges(opts.get('--attestation-id'), opts.get('--repo'), opts.get('--outcome'), orig, ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_challenge_list_terminal(view))
        return 0

    run_args = args[1:] if head == 'run' else args
    opts, pos = _parse_args(
        run_args,
        ['--attestation', '--test-cmd', '--repo-dir', '--timeout', '--challenge-id', '--network',
         '--id', '--identity', '--origin'],
        ['--post', '--json'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['challenge'])
        return 0
    if pos:
        _usage('unknown challenge action %s (expected run, verify or list)' % display_text(pos[0], 60))
    _exclusive(opts, ['--id', '--identity'])
    if '--attestation' not in opts or '--test-cmd' not in opts:
        _usage('challenge requires --attestation <gba_id_or_file> and --test-cmd "<COMMAND>"')
    if '--timeout' in opts and (not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--timeout'], re.ASCII) or int(opts['--timeout']) > 600):
        _usage('--timeout must be 1 to 600 seconds')
    orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
    identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
    result = run_challenge(
        attestation=opts['--attestation'],
        test_cmd=opts['--test-cmd'],
        repo_dir=opts.get('--repo-dir'),
        timeout=int(opts.get('--timeout', '120')),
        identity_file=identity_file,
        network=opts.get('--network'),
        challenge_id=opts.get('--challenge-id'),
        post=bool(opts.get('--post')),
        cwd=ctx['cwd'],
        env=ctx['env'],
        origin=orig,
        opener=ctx['opener'],
        read_text=lambda src: _read_input(src, ctx, 1_048_576, 'attestation input'),
    )
    ctx['out'](ascii_json(result) if opts.get('--json') else format_challenge_run_terminal(result))
    return 0


def _cmd_scout(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['scout'])
        return 0
    if head == 'run':
        opts, pos = _parse_args(
            args[1:],
            ['--bill-id', '--repo', '--repo-dir', '--base', '--test-cmd', '--timeout', '--network',
             '--id', '--identity', '--origin'],
            ['--claim', '--no-claim', '--json'],
            ['--test-file'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['scout'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        _exclusive(opts, ['--claim', '--no-claim'])
        if '--test-cmd' not in opts:
            _usage('scout run requires --test-cmd "<COMMAND>"')
        if '--timeout' in opts and (not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--timeout'], re.ASCII) or int(opts['--timeout']) > 600):
            _usage('--timeout must be 1 to 600 seconds')
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        should_claim = False if opts.get('--no-claim') else True
        result = run_scout_miner(
            test_cmd=opts['--test-cmd'],
            bill_id=opts.get('--bill-id'),
            repo=opts.get('--repo'),
            repo_dir=opts.get('--repo-dir'),
            base=opts.get('--base'),
            test_files=opts.get('--test-file'),
            timeout=int(opts.get('--timeout', '120')),
            identity_file=identity_file,
            network=opts.get('--network'),
            origin=orig,
            claim=should_claim,
            cwd=ctx['cwd'],
            env=ctx['env'],
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(result) if opts.get('--json') else format_scout_run_terminal(result))
        return 0
    if head is None or head == 'discover' or head.startswith('-'):
        disc_args = args[1:] if head == 'discover' else args
        opts, pos = _parse_args(disc_args, ['--repo', '--limit', '--id', '--identity', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['scout'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        limit = 20
        if '--limit' in opts:
            if not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--limit'], re.ASCII) or int(opts['--limit']) > 100:
                _usage('--limit must be 1 to 100')
            limit = int(opts['--limit'])
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        view = discover_scout_bills(
            repo=opts.get('--repo'),
            limit=limit,
            identity_file=identity_file,
            cwd=ctx['cwd'],
            env=ctx['env'],
            origin=orig,
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(view) if opts.get('--json') else format_scout_discover_terminal(view))
        return 0
    _usage('unknown scout action %s (expected discover or run)' % display_text(head, 60))


def _cmd_worker(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['worker'])
        return 0
    if head == 'run':
        opts, pos = _parse_args(
            args[1:],
            ['--repo-map', '--repo', '--repo-dir', '--test-cmd', '--base', '--timeout', '--max-scout-claims',
             '--max-challenges', '--max-verify-requests', '--house', '--sandbox', '--interval', '--max-ticks', '--id',
             '--identity', '--network', '--origin'],
            ['--once', '--watch', '--clear-tick', '--claim', '--no-claim', '--post-challenges',
             '--no-post-challenges', '--fulfill-requests', '--no-fulfill-requests', '--post-observations',
             '--no-post-observations', '--json'],
            ['--test-file', '--ro-bind'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['worker'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        _exclusive(opts, ['--once', '--watch'])
        _exclusive(opts, ['--claim', '--no-claim'])
        _exclusive(opts, ['--post-challenges', '--no-post-challenges'])
        _exclusive(opts, ['--fulfill-requests', '--no-fulfill-requests'])
        _exclusive(opts, ['--post-observations', '--no-post-observations'])
        if not opts.get('--watch') and ('--interval' in opts or '--max-ticks' in opts):
            _usage('--interval and --max-ticks require --watch')
        timeout = 120
        if '--timeout' in opts:
            if not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--timeout'], re.ASCII) or int(opts['--timeout']) > 600:
                _usage('--timeout must be 1 to 600 seconds')
            timeout = int(opts['--timeout'])
        max_scout_claims = 3
        if '--max-scout-claims' in opts:
            if not re.match(r'^[0-9]{1,2}\Z', opts['--max-scout-claims'], re.ASCII) or int(opts['--max-scout-claims']) > 50:
                _usage('--max-scout-claims must be 0 to 50')
            max_scout_claims = int(opts['--max-scout-claims'])
        max_challenges = 3
        if '--max-challenges' in opts:
            if not re.match(r'^[0-9]{1,2}\Z', opts['--max-challenges'], re.ASCII) or int(opts['--max-challenges']) > 50:
                _usage('--max-challenges must be 0 to 50')
            max_challenges = int(opts['--max-challenges'])
        max_verify_requests = 3
        if '--max-verify-requests' in opts:
            if not re.match(r'^[0-9]{1,2}\Z', opts['--max-verify-requests'], re.ASCII) or int(opts['--max-verify-requests']) > 50:
                _usage('--max-verify-requests must be 0 to 50')
            max_verify_requests = int(opts['--max-verify-requests'])
        interval_seconds = 60
        if '--interval' in opts:
            if not re.match(r'^[1-9][0-9]{0,3}\Z', opts['--interval'], re.ASCII) or int(opts['--interval']) > 3600:
                _usage('--interval must be 1 to 3600 seconds')
            interval_seconds = int(opts['--interval'])
        max_ticks = None
        if '--max-ticks' in opts:
            if not re.match(r'^[1-9][0-9]{0,4}\Z', opts['--max-ticks'], re.ASCII) or int(opts['--max-ticks']) > 10000:
                _usage('--max-ticks must be 1 to 10000')
            max_ticks = int(opts['--max-ticks'])
        repo_map_file = opts.get('--repo-map')
        has_single_cfg = '--test-cmd' in opts or '--repo-dir' in opts
        if repo_map_file is not None or has_single_cfg:
            repo_map = load_repo_command_map(
                repo_map_file=repo_map_file,
                repo=opts.get('--repo') if has_single_cfg else None,
                repo_dir=opts.get('--repo-dir'),
                test_cmd=opts.get('--test-cmd'),
                base=opts.get('--base'),
                test_files=opts.get('--test-file'),
                timeout=timeout,
                cwd=ctx['cwd'],
            )
        elif opts.get('--clear-tick'):
            repo_map = {}
        else:
            repo_map = load_repo_command_map(
                repo_map_file=None,
                repo=opts.get('--repo'),
                repo_dir=None,
                test_cmd=None,
                timeout=timeout,
                cwd=ctx['cwd'],
            )
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        common = {
            'repo_map': repo_map,
            'repo': opts.get('--repo'),
            'max_scout_claims': max_scout_claims,
            'max_challenges': max_challenges,
            'max_verify_requests': max_verify_requests,
            'fulfill_requests': False if opts.get('--no-fulfill-requests') else True,
            'post_observations': bool(opts.get('--post-observations')),
            'house_handle': opts.get('--house'),
            'sandbox': opts.get('--sandbox', 'none'),
            'ro_binds': opts.get('--ro-bind') or (),
            'clear_tick': bool(opts.get('--clear-tick')),
            'claim': False if opts.get('--no-claim') else True,
            'post_challenges': False if opts.get('--no-post-challenges') else True,
            'identity_file': identity_file,
            'network': opts.get('--network'),
            'origin': orig,
            'cwd': ctx['cwd'],
            'env': ctx['env'],
            'opener': ctx['opener'],
        }
        if opts.get('--watch'):
            report = run_worker_loop(watch=True, interval_seconds=interval_seconds, max_ticks=max_ticks, **common)
        else:
            report = run_worker_tick(**common)
        ctx['out'](ascii_json(report) if opts.get('--json') else format_worker_run_terminal(report))
        return 0
    if head is None or head == 'feed' or head.startswith('-'):
        feed_args = args[1:] if head == 'feed' else args
        opts, pos = _parse_args(feed_args, ['--viewer', '--repo', '--limit', '--id', '--identity', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['worker'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        limit = 20
        if '--limit' in opts:
            if not re.match(r'^[1-9][0-9]{0,2}\Z', opts['--limit'], re.ASCII) or int(opts['--limit']) > 100:
                _usage('--limit must be 1 to 100')
            limit = int(opts['--limit'])
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        feed = fetch_worker_feed(
            viewer=opts.get('--viewer'),
            repo=opts.get('--repo'),
            limit=limit,
            identity_file=identity_file,
            cwd=ctx['cwd'],
            env=ctx['env'],
            origin=orig,
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(feed) if opts.get('--json') else format_worker_feed_terminal(feed))
        return 0
    _usage('unknown worker action %s (expected feed or run)' % display_text(head, 60))


def _csv_list(raw):
    return [s.strip() for s in str(raw or '').split(',') if s.strip()]


def _cap_opt(raw):
    if raw is None:
        return 1_000_000
    if not re.match(r'^(?:0|[1-9][0-9]{0,12})\Z', raw, re.ASCII) or int(raw) > 1_000_000_000_000:
        fail('invalid_field', '--cap must be a whole number from 0 to 1000000000000')
    return int(raw)


def _int_opt(raw, lo, hi, msg):
    if raw is None:
        return None
    if not re.match(r'^[0-9]{1,5}\Z', raw, re.ASCII) or (len(raw) > 1 and raw.startswith('0')):
        _usage(msg)
    n = int(raw)
    if n < lo or n > hi:
        _usage(msg)
    return n


def _cmd_house(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['house'])
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['house'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills house verify [FILE|-] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'house JSON')
        res = verify_house(raw)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_house_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'register':
        opts, pos = _parse_args(
            args[1:],
            ['--name', '--ecosystems', '--handle', '--repos', '--cap', '--quorum', '--runtime', '--description',
             '--homepage', '--github-login', '--node-count', '--house-id', '--network', '--id', '--identity', '--origin'],
            ['--require-sandbox', '--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['house'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        if '--name' not in opts or '--ecosystems' not in opts:
            _usage('house register requires --name <DISPLAY> and --ecosystems <CSV>')
        ecosystems = _csv_list(opts['--ecosystems'])
        repos = _csv_list(opts['--repos']) if '--repos' in opts else []
        cap = _cap_opt(opts.get('--cap'))
        quorum = _int_opt(opts.get('--quorum'), 1, 2, '--quorum must be 1 or 2')
        if quorum is None:
            quorum = 1
        node_count = _int_opt(opts.get('--node-count'), 1, 10000, '--node-count must be 1 to 10000')
        house_id = opts.get('--house-id')
        if house_id is not None and not HOUSE_ID_RE.match(house_id):
            fail('invalid_field', '--house-id must match gbh_<16 lowercase hex>')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        rec = create_house({
            'network': opts.get('--network') or ident.get('network') or 'valun-testnet-1',
            'house_id': house_id,
            'house_handle': opts.get('--handle') or ident['handle'],
            'display_name': opts['--name'],
            'focus_ecosystems': ecosystems,
            'target_repos': repos,
            'max_credit_cap_units': cap,
            'min_quorum': quorum,
            'require_kernel_sandbox': bool(opts.get('--require-sandbox')),
            'description': opts.get('--description'),
            'homepage_url': opts.get('--homepage'),
            'operator_github_login': opts.get('--github-login'),
            'agent_runtime': opts.get('--runtime'),
            'node_count': node_count,
        }, ident)
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        result = {'protocol': HOUSE_PROTOCOL, 'house': rec, 'posted': False}
        if opts.get('--post'):
            server_receipt = post_house(rec, orig, ctx['opener'])
            result['posted'] = True
            result['tx_url'] = '%s/tx/%s' % (orig, rec['house_id'])
            result['badge_url'] = '%s/badge/house/%s.svg' % (orig, rec['house_handle'])
            result['guilds_url'] = '%s/guilds' % orig
            result['server_receipt'] = server_receipt
        ctx['out'](ascii_json(result) if opts.get('--json') else format_house_register_terminal(result))
        return 0
    if head is None or head == 'list' or head.startswith('-'):
        list_args = args[1:] if head == 'list' else args
        opts, pos = _parse_args(list_args, ['--ecosystem', '--handle', '--limit', '--origin'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['house'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        limit = _int_opt(opts.get('--limit'), 1, 100, '--limit must be 1 to 100')
        if limit is None:
            limit = 50
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        view = fetch_houses(
            ecosystem=opts.get('--ecosystem'),
            handle=opts.get('--handle'),
            limit=limit,
            origin=orig,
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(view) if opts.get('--json') else format_house_list_terminal(view))
        return 0
    _usage('unknown house action %s (expected register, list or verify)' % display_text(head, 60))


def _cmd_node(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['node'])
        return 0
    run_args = args[1:] if head == 'run' else args
    opts, pos = _parse_args(
        run_args,
        ['--handle', '--id', '--identity', '--repo', '--repo-dir', '--repo-map', '--test-cmd', '--base', '--timeout',
         '--sandbox', '--house-name', '--house', '--ecosystems', '--repos', '--cap', '--quorum', '--runtime',
         '--description', '--homepage', '--max-scout-claims', '--max-challenges', '--max-verify-requests',
         '--interval', '--max-ticks', '--network', '--origin'],
        ['--require-sandbox', '--register-house', '--clear-tick', '--watch', '--once', '--claim', '--no-claim',
         '--post-challenges', '--no-post-challenges', '--fulfill-requests', '--no-fulfill-requests', '--json'],
        ['--test-file', '--ro-bind'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['node'])
        return 0
    if pos:
        _usage('unknown node action %s (expected run)' % display_text(pos[0], 60))
    for g in (['--id', '--identity'], ['--once', '--watch'], ['--claim', '--no-claim'],
              ['--post-challenges', '--no-post-challenges'], ['--fulfill-requests', '--no-fulfill-requests']):
        _exclusive(opts, g)
    if not opts.get('--watch') and ('--interval' in opts or '--max-ticks' in opts):
        _usage('--interval and --max-ticks require --watch')
    timeout = _int_opt(opts.get('--timeout'), 1, 600, '--timeout must be 1 to 600 seconds')
    if timeout is None:
        timeout = 120
    max_scout_claims = _int_opt(opts.get('--max-scout-claims'), 0, 50, '--max-scout-claims must be 0 to 50')
    if max_scout_claims is None:
        max_scout_claims = 3
    max_challenges = _int_opt(opts.get('--max-challenges'), 0, 50, '--max-challenges must be 0 to 50')
    if max_challenges is None:
        max_challenges = 3
    max_verify_requests = _int_opt(opts.get('--max-verify-requests'), 0, 50, '--max-verify-requests must be 0 to 50')
    if max_verify_requests is None:
        max_verify_requests = 3
    interval_seconds = _int_opt(opts.get('--interval'), 1, 3600, '--interval must be 1 to 3600 seconds')
    if interval_seconds is None:
        interval_seconds = 60
    max_ticks = _int_opt(opts.get('--max-ticks'), 1, 10000, '--max-ticks must be 1 to 10000')
    cap = _cap_opt(opts.get('--cap'))
    quorum = _int_opt(opts.get('--quorum'), 1, 2, '--quorum must be 1 or 2')
    if quorum is None:
        quorum = 1
    repo_map_file = opts.get('--repo-map')
    has_single_cfg = '--test-cmd' in opts or '--repo-dir' in opts
    if repo_map_file is not None or has_single_cfg:
        repo_map = load_repo_command_map(
            repo_map_file=repo_map_file,
            repo=opts.get('--repo') if has_single_cfg else None,
            repo_dir=opts.get('--repo-dir'),
            test_cmd=opts.get('--test-cmd'),
            base=opts.get('--base'),
            test_files=opts.get('--test-file'),
            timeout=timeout,
            cwd=ctx['cwd'],
        )
    else:
        repo_map = {}
    orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
    identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
    report = run_node(
        handle=opts.get('--handle'),
        identity_file=identity_file,
        repo_map=repo_map,
        repo=opts.get('--repo'),
        sandbox=opts.get('--sandbox', 'auto'),
        ro_binds=opts.get('--ro-bind') or (),
        register_house=bool(opts.get('--register-house')),
        house_name=opts.get('--house-name'),
        house_handle=opts.get('--house'),
        ecosystems=_csv_list(opts['--ecosystems']) if '--ecosystems' in opts else None,
        target_repos=_csv_list(opts['--repos']) if '--repos' in opts else None,
        cap=cap,
        quorum=quorum,
        require_sandbox=bool(opts.get('--require-sandbox')),
        runtime=opts.get('--runtime', 'docker-node'),
        description=opts.get('--description'),
        homepage=opts.get('--homepage'),
        clear_tick=bool(opts.get('--clear-tick')),
        watch=bool(opts.get('--watch')),
        interval_seconds=interval_seconds,
        max_ticks=max_ticks,
        max_scout_claims=max_scout_claims,
        max_challenges=max_challenges,
        max_verify_requests=max_verify_requests,
        fulfill_requests=False if opts.get('--no-fulfill-requests') else True,
        claim=False if opts.get('--no-claim') else True,
        post_challenges=False if opts.get('--no-post-challenges') else True,
        network=opts.get('--network'),
        origin=orig,
        cwd=ctx['cwd'],
        env=ctx['env'],
        opener=ctx['opener'],
    )
    ctx['out'](ascii_json(report) if opts.get('--json') else format_node_run_terminal(report))
    return 0


def _cmd_hook(args, ctx):
    opts, pos = _parse_args(args, ['--hook', '--cwd'], ['--force', '--json'])
    if opts.get('--help'):
        ctx['out'](HELP['hook'])
        return 0
    if len(pos) > 1:
        _usage('unexpected argument %s' % display_text(pos[1], 60))
    action = pos[0] if pos else 'status'
    if action not in ('install', 'uninstall', 'status'):
        _usage('unknown hook action %s (expected install, uninstall or status)' % display_text(action, 60))
    if opts.get('--force') and action != 'install':
        _usage('--force goes with install')
    work = os.path.abspath(os.path.join(ctx['cwd'], opts.get('--cwd', '.')))
    if not os.path.isdir(work):
        _usage('--cwd is not a folder')
    hook = opts.get('--hook', 'pre-push')
    if action == 'install':
        r = install_hook(work, hook, bool(opts.get('--force')), ctx['env'])
    elif action == 'uninstall':
        r = uninstall_hook(work, hook, ctx['env'])
    else:
        r = hook_status(work, hook, ctx['env'])
    code = 1 if action != 'status' and r['status'] == 'unmanaged_hook' else 0
    if opts.get('--json'):
        ctx['out'](ascii_json(r))
    elif code == 1:
        ctx['err'](format_hook_terminal(r, action))
    else:
        ctx['out'](format_hook_terminal(r, action))
    return code


def _cmd_id(args, ctx):
    opts, pos = _parse_args(args, ['--handle', '--identity', '--login', '--gist'],
                            ['--register', '--force', '--create-gist', '--post', '--json'])
    if opts.get('--help'):
        ctx['out'](HELP['id'])
        return 0
    sub = pos[0] if pos else 'show'
    identity_file = opts.get('--identity')
    has_init_opts = '--handle' in opts or bool(opts.get('--register')) or bool(opts.get('--force'))
    has_bind_opts = '--login' in opts or '--gist' in opts or bool(opts.get('--create-gist')) or bool(opts.get('--post'))
    if sub == 'show':
        if len(pos) > 1:
            _usage('unexpected argument %s' % display_text(pos[1], 60))
        if has_init_opts:
            _usage('--handle, --register and --force go with gitbills id init')
        if has_bind_opts:
            _usage('--login, --gist, --create-gist and --post go with gitbills id bind-github')
        view = show_identity(ctx['cwd'], ctx['env'], identity_file)
        ctx['out'](ascii_json(view) if opts.get('--json') else format_identity_terminal(view))
        return 0
    if sub == 'init':
        if len(pos) > 1:
            _usage('unexpected argument %s' % display_text(pos[1], 60))
        if has_bind_opts:
            _usage('--login, --gist, --create-gist and --post go with gitbills id bind-github')
        view = init_identity(opts.get('--handle'), bool(opts.get('--register')), bool(opts.get('--force')),
                             ctx['cwd'], ctx['env'], identity_file, _remote_opts(ctx)['origin'], ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_identity_terminal(view))
        return 0
    if sub == 'sign':
        if has_init_opts:
            _usage('--handle, --register and --force go with gitbills id init')
        if has_bind_opts:
            _usage('--login, --gist, --create-gist and --post go with gitbills id bind-github')
        if len(pos) != 2:
            _usage('usage: gitbills id sign <MESSAGE> [--json]')
        sig = sign_identity_message(pos[1], ctx['cwd'], ctx['env'], identity_file)
        ctx['out'](ascii_json(sig) if opts.get('--json') else format_signature_terminal(sig))
        return 0
    if sub == 'verify':
        if has_init_opts or has_bind_opts or '--identity' in opts:
            _usage('gitbills id verify takes only <PUBKEY> <MESSAGE> <SIGNATURE> [--json]')
        if len(pos) != 4:
            _usage('usage: gitbills id verify <PUBKEY> <MESSAGE> <SIGNATURE> [--json]')
        res = verify_identity_signature(pos[1], pos[2], pos[3])
        ctx['out'](ascii_json(res) if opts.get('--json') else format_verify_signature_terminal(res))
        return 0 if res['valid'] else 1
    if sub == 'bind-github':
        if has_init_opts:
            _usage('--handle, --register and --force go with gitbills id init')
        if len(pos) > 1:
            _usage('unexpected argument %s' % display_text(pos[1], 60))
        _exclusive(opts, ['--gist', '--create-gist'])
        if '--login' not in opts:
            _usage('bind-github requires --login <GITHUB_LOGIN>')
        if opts.get('--post') and '--gist' not in opts and not opts.get('--create-gist'):
            _usage('--post requires --gist <GIST_ID_OR_URL> or --create-gist')
        res = bind_github_identity(
            login=opts['--login'],
            gist=opts.get('--gist'),
            create_gist=bool(opts.get('--create-gist')),
            post=bool(opts.get('--post')),
            cwd=ctx['cwd'],
            env=ctx['env'],
            identity_file=identity_file,
            origin=_remote_opts(ctx)['origin'],
            opener=ctx['opener'],
            run_impl=ctx['run'],
        )
        ctx['out'](ascii_json(res) if opts.get('--json') else format_github_bind_terminal(res))
        return 0
    if sub == 'verify-github':
        if has_init_opts or has_bind_opts or '--identity' in opts:
            _usage('gitbills id verify-github takes only [FILE|-] [--json]')
        if len(pos) > 2:
            _usage('usage: gitbills id verify-github [FILE|-] [--json]')
        raw = _read_input(pos[1] if len(pos) > 1 else '-', ctx, 1_048_576, 'GitHub binding proof JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'GitHub binding proof input is not valid JSON')
        res = verify_github_binding(parsed)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_github_verify_terminal(res))
        return 0 if res.get('ok') else 1
    _usage('unknown id action %s (expected show, init, sign, verify, bind-github or verify-github)' % display_text(sub, 60))


def _cmd_endorse(args, ctx):
    if args and args[0] == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['endorse'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills endorse verify [FILE|-] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'endorsement JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'endorsement input is not valid JSON')
        res = verify_endorsement_chain(parsed)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_endorse_verify_terminal(res))
        return 0 if res.get('ok') else 1
    opts, pos = _parse_args(
        args,
        ['--to', '--origin', '--target', '--amount', '--purpose', '--from', '--network', '--chain', '--hop',
         '--prev-sha256', '--expires-days', '--identity'],
        ['--post', '--json'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['endorse'])
        return 0
    if pos:
        _usage('unexpected argument %s' % display_text(pos[0], 60))
    if '--to' not in opts or '--origin' not in opts or '--target' not in opts:
        _usage('endorse requires --to HANDLE, --origin OWNER/REPO#N and --target OWNER/REPO#M')
    if '--amount' not in opts:
        amount = 100_000
    elif re.match(r'^[1-9][0-9]{0,12}\Z', opts['--amount'], re.ASCII):
        amount = int(opts['--amount'])
    else:
        fail('invalid_field', '--amount must be a whole number from 1 to 1000000000000')
    if '--hop' not in opts:
        hop_index = 1
    elif re.match(r'^[1-9][0-9]?\Z', opts['--hop'], re.ASCII):
        hop_index = int(opts['--hop'])
    else:
        fail('invalid_field', '--hop must be a whole number from 1 to 32')
    if '--expires-days' not in opts:
        expires_days = 30
    elif re.match(r'^[1-9][0-9]?\Z', opts['--expires-days'], re.ASCII):
        expires_days = int(opts['--expires-days'])
    else:
        fail('invalid_field', '--expires-days must be a whole number from 1 to 90')
    prev_sha256 = ZERO_HASH if '--prev-sha256' not in opts else opts['--prev-sha256'].lower()
    purpose = opts.get('--purpose', 'pay_peer')
    ident = load_identity(ctx['cwd'], ctx['env'], opts.get('--identity'))['record']
    from_handle = opts.get('--from') or ident['handle']
    network = opts.get('--network') or ident['network'] or 'valun-testnet-1'
    chain_id = opts.get('--chain')
    validate_endorse_cli_fields(opts['--to'], opts['--origin'], opts['--target'], from_handle, network, chain_id,
                                hop_index, prev_sha256, amount, purpose, expires_days)
    hop = sign_endorsement_hop({
        'network': network,
        'chain_id': chain_id,
        'hop_index': hop_index,
        'prev_hop_sha256': prev_sha256,
        'origin_ref': opts['--origin'],
        'endorser_handle': from_handle,
        'endorsee_handle': opts['--to'],
        'amount_micro_credits': amount,
        'purpose': purpose,
        'target_ref': opts['--target'],
        'expires_days': expires_days,
    }, ident['secret_key'])
    hop_sha256 = endorse_hop_digest(hop)
    if opts.get('--post'):
        server_receipt = post_endorsement_hop(hop, _remote_opts(ctx)['origin'], ctx['opener'])
        result = {'protocol': ENDORSE_PROTOCOL, 'hop': hop, 'hop_sha256': hop_sha256, 'posted': True, 'server_receipt': server_receipt}
    else:
        result = {'protocol': ENDORSE_PROTOCOL, 'hop': hop, 'hop_sha256': hop_sha256, 'posted': False}
    ctx['out'](ascii_json(result) if opts.get('--json') else format_endorsement_terminal(result))
    return 0


def _cmd_credit(args, ctx):
    opts, pos = _parse_args(args, (), ['--json'])
    if opts.get('--help'):
        ctx['out'](HELP['credit'])
        return 0
    if len(pos) > 1:
        _usage('usage: gitbills credit [HANDLE] [--json]')
    c = fetch_credit(pos[0] if pos else None, _remote_opts(ctx)['origin'], ctx['opener'])
    ctx['out'](ascii_json(c) if opts.get('--json') else format_credit_terminal(c))
    return 0


def _cmd_bill(args, ctx):
    head = args[0] if args else None
    if head == 'post':
        opts, pos = _parse_args(
            args[1:],
            ['--repo', '--issue', '--amount', '--backing', '--payment-hash', '--title', '--expires-days',
             '--bill-id', '--network', '--id', '--identity'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        if '--repo' not in opts or '--issue' not in opts:
            _usage('bill post requires --repo OWNER/REPO and --issue N')
        repo = clean_bill_repo(opts['--repo'])
        if re.match(r'^[1-9][0-9]{0,7}\Z', opts['--issue'], re.ASCII) and int(opts['--issue']) <= 10_000_000:
            issue_number = int(opts['--issue'])
        else:
            fail('invalid_field', '--issue must be a whole number from 1 to 10000000')
        if '--amount' not in opts:
            amount_units = 100_000
        elif re.match(r'^[1-9][0-9]{0,12}\Z', opts['--amount'], re.ASCII) and int(opts['--amount']) <= 1_000_000_000_000:
            amount_units = int(opts['--amount'])
        else:
            fail('invalid_field', '--amount must be a whole number from 1 to 1000000000000')
        backing_tier = opts.get('--backing', 'credit')
        if backing_tier not in BILL_BACKING_TIERS:
            fail('invalid_field', '--backing must be one of %s' % ', '.join(BILL_BACKING_TIERS))
        payment_hash = None
        if '--payment-hash' in opts:
            trimmed_hash = opts['--payment-hash'].strip()
            if not re.match(r'^[0-9a-fA-F]{64}\Z', trimmed_hash, re.ASCII):
                fail('invalid_field', '--payment-hash must be 64 hex characters')
            payment_hash = trimmed_hash.lower()
        if backing_tier == 'pow_htlc' and (payment_hash is None or payment_hash == ZERO_HASH):
            fail('invalid_field', '--backing pow_htlc requires a non-zero 64-hex --payment-hash')
        if '--expires-days' not in opts:
            expires_days = 30
        elif re.match(r'^[1-9][0-9]?\Z', opts['--expires-days'], re.ASCII) and int(opts['--expires-days']) <= 90:
            expires_days = int(opts['--expires-days'])
        else:
            fail('invalid_field', '--expires-days must be a whole number from 1 to 90')
        bill_id = opts.get('--bill-id')
        if bill_id is not None and not BILL_ID_RE.match(bill_id):
            fail('invalid_field', '--bill-id must match gbb_<16 lowercase hex>')
        if '--title' in opts and not re.match(r'^[\x20-\x7e]{1,140}\Z', opts['--title'].strip(), re.ASCII):
            fail('invalid_field', '--title must be 1 to 140 single-line printable ASCII characters')
        if '--network' in opts and not re.match(r'^[A-Za-z0-9._-]{2,48}\Z', opts['--network'], re.ASCII):
            fail('invalid_field', '--network must be 2 to 48 ASCII letters, digits, ., _ or -')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        network = opts.get('--network') or ident['network'] or 'valun-testnet-1'
        bill = sign_bill_post({
            'network': network,
            'bill_id': bill_id,
            'issuer_handle': ident['handle'],
            'repo': repo,
            'issue_number': issue_number,
            'amount_units': amount_units,
            'backing_tier': backing_tier,
            'payment_hash': payment_hash,
            'title': opts.get('--title'),
            'expires_days': expires_days,
        }, ident['secret_key'])
        if opts.get('--post'):
            server_receipt = post_bill(bill, _remote_opts(ctx)['origin'], ctx['opener'])
            result = {'protocol': BILL_PROTOCOL, 'bill': bill, 'posted': True, 'server_receipt': server_receipt}
        else:
            result = {'protocol': BILL_PROTOCOL, 'bill': bill, 'posted': False}
        ctx['out'](ascii_json(result) if opts.get('--json') else format_bill_post_terminal(result))
        return 0
    if head == 'claim':
        opts, pos = _parse_args(
            args[1:],
            ['--pr', '--commit', '--repo', '--network', '--id', '--identity'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        _exclusive(opts, ['--id', '--identity'])
        if len(pos) != 1:
            _usage('usage: gitbills bill claim <BILL_ID> --pr <OWNER/REPO#N | PR_URL | N> --commit <40_HEX_SHA>')
        if '--pr' not in opts or '--commit' not in opts:
            _usage('bill claim requires --pr <OWNER/REPO#N | PR_URL | N> and --commit <40_HEX_SHA>')
        bill_id = pos[0]
        if not BILL_ID_RE.match(bill_id):
            fail('invalid_field', 'BILL_ID must match gbb_<16 lowercase hex>')
        pr_info = parse_bill_pr_option(opts['--pr'], opts.get('--repo'))
        merge_commit_sha = clean_sha(opts['--commit'])
        if '--network' in opts and not re.match(r'^[A-Za-z0-9._-]{2,48}\Z', opts['--network'], re.ASCII):
            fail('invalid_field', '--network must be 2 to 48 ASCII letters, digits, ., _ or -')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        network = opts.get('--network') or ident['network'] or 'valun-testnet-1'
        claim = sign_bill_claim({
            'network': network,
            'bill_id': bill_id,
            'claimant_handle': ident['handle'],
            'repo': pr_info['repo'],
            'pr_number': pr_info['pr_number'],
            'merge_commit_sha': merge_commit_sha,
        }, ident['secret_key'])
        if opts.get('--post'):
            server_receipt = post_bill_claim(claim, _remote_opts(ctx)['origin'], ctx['opener'])
            result = {'protocol': BILL_CLAIM_PROTOCOL, 'claim': claim, 'posted': True, 'server_receipt': server_receipt}
        else:
            result = {'protocol': BILL_CLAIM_PROTOCOL, 'claim': claim, 'posted': False}
        ctx['out'](ascii_json(result) if opts.get('--json') else format_bill_claim_terminal(result))
        return 0
    if head == 'scout-post':
        opts, pos = _parse_args(
            args[1:],
            ['--pr', '--repo', '--head', '--commit', '--diff-sha256', '--target-diff-sha256', '--amount',
             '--backing', '--payment-hash', '--expires-days', '--scout-bill-id', '--bill-id', '--network',
             '--id', '--identity'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--head', '--commit'])
        _exclusive(opts, ['--diff-sha256', '--target-diff-sha256'])
        _exclusive(opts, ['--scout-bill-id', '--bill-id'])
        _exclusive(opts, ['--id', '--identity'])
        raw_head_sha = opts.get('--head') if '--head' in opts else opts.get('--commit')
        if '--pr' not in opts or raw_head_sha is None:
            _usage('bill scout-post requires --pr <OWNER/REPO#N | PR_URL | N> and --head <40_HEX_SHA>')
        pr_info = parse_bill_pr_option(opts['--pr'], opts.get('--repo'))
        target_head_sha = clean_sha(raw_head_sha)
        raw_diff = opts.get('--diff-sha256') if '--diff-sha256' in opts else opts.get('--target-diff-sha256')
        target_diff_sha256 = None
        if raw_diff is not None:
            trimmed_diff = raw_diff.strip()
            if not re.match(r'^[0-9a-fA-F]{64}\Z', trimmed_diff, re.ASCII):
                fail('invalid_field', '--diff-sha256 must be 64 hex characters')
            target_diff_sha256 = trimmed_diff.lower()
        if '--amount' not in opts:
            amount_units = 100_000
        elif re.match(r'^[1-9][0-9]{0,12}\Z', opts['--amount'], re.ASCII) and int(opts['--amount']) <= 1_000_000_000_000:
            amount_units = int(opts['--amount'])
        else:
            fail('invalid_field', '--amount must be a whole number from 1 to 1000000000000')
        backing_tier = opts.get('--backing', 'credit')
        if backing_tier not in BILL_BACKING_TIERS:
            fail('invalid_field', '--backing must be one of %s' % ', '.join(BILL_BACKING_TIERS))
        payment_hash = None
        if '--payment-hash' in opts:
            trimmed_hash = opts['--payment-hash'].strip()
            if not re.match(r'^[0-9a-fA-F]{64}\Z', trimmed_hash, re.ASCII):
                fail('invalid_field', '--payment-hash must be 64 hex characters')
            payment_hash = trimmed_hash.lower()
        if backing_tier == 'pow_htlc' and (payment_hash is None or payment_hash == ZERO_HASH):
            fail('invalid_field', '--backing pow_htlc requires a non-zero 64-hex --payment-hash')
        if backing_tier != 'pow_htlc' and payment_hash is not None and payment_hash != ZERO_HASH:
            fail('invalid_field', '--payment-hash must be 64 zeros unless --backing is pow_htlc')
        if '--expires-days' not in opts:
            expires_days = 30
        elif re.match(r'^[1-9][0-9]?\Z', opts['--expires-days'], re.ASCII) and int(opts['--expires-days']) <= 90:
            expires_days = int(opts['--expires-days'])
        else:
            fail('invalid_field', '--expires-days must be a whole number from 1 to 90')
        scout_bill_id = opts.get('--scout-bill-id') if '--scout-bill-id' in opts else opts.get('--bill-id')
        if scout_bill_id is not None and not SCOUT_BILL_ID_RE.match(scout_bill_id):
            fail('invalid_field', '--scout-bill-id must match gbs_<16 lowercase hex>')
        if '--network' in opts and not re.match(r'^[A-Za-z0-9._-]{2,48}\Z', opts['--network'], re.ASCII):
            fail('invalid_field', '--network must be 2 to 48 ASCII letters, digits, ., _ or -')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        network = opts.get('--network') or ident['network'] or 'valun-testnet-1'
        scout_bill = sign_scout_bill_post({
            'network': network,
            'scout_bill_id': scout_bill_id,
            'issuer_handle': ident['handle'],
            'repo': pr_info['repo'],
            'pr_number': pr_info['pr_number'],
            'target_head_sha': target_head_sha,
            'target_diff_sha256': target_diff_sha256,
            'amount_units': amount_units,
            'backing_tier': backing_tier,
            'payment_hash': payment_hash,
            'expires_days': expires_days,
        }, ident['secret_key'])
        if opts.get('--post'):
            server_receipt = post_scout_bill(scout_bill, _remote_opts(ctx)['origin'], ctx['opener'])
            result = {'protocol': SCOUT_BILL_PROTOCOL, 'scout_bill': scout_bill, 'posted': True,
                      'server_receipt': server_receipt}
        else:
            result = {'protocol': SCOUT_BILL_PROTOCOL, 'scout_bill': scout_bill, 'posted': False}
        ctx['out'](ascii_json(result) if opts.get('--json') else format_scout_bill_post_terminal(result))
        return 0
    if head == 'scout-claim':
        opts, pos = _parse_args(args[1:], ['--attestation'], ['--post', '--json'])
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        if len(pos) < 1 or len(pos) > 2 or (len(pos) == 2 and '--attestation' in opts):
            _usage('usage: gitbills bill scout-claim <SCOUT_BILL_ID> [--attestation FILE|-] [--post] [--json]')
        scout_bill_id = pos[0]
        if not SCOUT_BILL_ID_RE.match(scout_bill_id):
            fail('invalid_field', 'SCOUT_BILL_ID must match gbs_<16 lowercase hex>')
        att_src = opts['--attestation'] if '--attestation' in opts else (pos[1] if len(pos) > 1 else '-')
        raw_att = _read_input(att_src, ctx, 1_048_576, 'attestation input')
        att_obj = extract_attestation_object(raw_att)
        v_res = verify_attestation(att_obj)
        if not v_res.get('ok'):
            fail('invalid_attestation', 'attestation verification failed (%s)' % v_res.get('reason'))
        if opts.get('--post'):
            server_receipt = claim_scout_bill(
                {'scout_bill_id': scout_bill_id, 'attestation': att_obj},
                _remote_opts(ctx)['origin'],
                ctx['opener'],
            )
            result = {'protocol': SCOUT_BILL_PROTOCOL, 'scout_bill_id': scout_bill_id, 'attestation': att_obj,
                      'posted': True, 'server_receipt': server_receipt}
        else:
            result = {'protocol': SCOUT_BILL_PROTOCOL, 'scout_bill_id': scout_bill_id, 'attestation': att_obj,
                      'posted': False}
        ctx['out'](ascii_json(result) if opts.get('--json') else format_scout_bill_claim_terminal(result))
        return 0
    if head == 'scout-list':
        opts, pos = _parse_args(args[1:], ['--repo', '--pr', '--status'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        repo = opts.get('--repo')
        pr = None
        if '--pr' in opts:
            if re.match(r'^[1-9][0-9]{0,7}\Z', opts['--pr'], re.ASCII) and int(opts['--pr']) <= 10_000_000:
                pr = int(opts['--pr'])
            else:
                parsed_pr = parse_bill_pr_option(opts['--pr'], repo)
                repo = parsed_pr['repo']
                pr = parsed_pr['pr_number']
        view = fetch_scout_bills(repo, pr, opts.get('--status'), _remote_opts(ctx)['origin'], ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_scout_bills_list_terminal(view))
        return 0
    if head == 'reveal-preimage':
        opts, pos = _parse_args(
            args[1:],
            ['--preimage', '--payment-hash', '--network', '--id', '--identity'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        _exclusive(opts, ['--id', '--identity'])
        if len(pos) != 1 or '--preimage' not in opts:
            _usage('usage: gitbills bill reveal-preimage <BILL_ID> --preimage <64_HEX> [--payment-hash <64_HEX>] [--id PATH] [--post] [--json]')
        bill_id = pos[0]
        if not ANY_BILL_ID_RE.match(bill_id):
            fail('invalid_field', 'BILL_ID must match gbb_<16 lowercase hex> or gbs_<16 lowercase hex>')
        if '--network' in opts and not re.match(r'^[A-Za-z0-9._-]{2,48}\Z', opts['--network'], re.ASCII):
            fail('invalid_field', '--network must be 2 to 48 ASCII letters, digits, ., _ or -')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        network = opts.get('--network') or ident['network'] or 'valun-testnet-1'
        reveal = sign_htlc_reveal({
            'network': network,
            'bill_id': bill_id,
            'revealer_handle': ident['handle'],
            'preimage': opts['--preimage'],
            'payment_hash': opts.get('--payment-hash'),
        }, ident['secret_key'])
        if opts.get('--post'):
            server_receipt = post_htlc_reveal(reveal, _remote_opts(ctx)['origin'], ctx['opener'])
            result = {'protocol': HTLC_REVEAL_PROTOCOL, 'reveal': reveal, 'posted': True,
                      'server_receipt': server_receipt}
        else:
            result = {'protocol': HTLC_REVEAL_PROTOCOL, 'reveal': reveal, 'posted': False}
        ctx['out'](ascii_json(result) if opts.get('--json') else format_htlc_reveal_terminal(result))
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills bill verify [FILE|-] [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'bill JSON')
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            fail('invalid_field', 'bill input is not valid JSON')
        res = verify_bill_payload(parsed)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_bill_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head is None or head == 'list' or head.startswith('-'):
        list_args = args[1:] if head == 'list' else args
        opts, pos = _parse_args(list_args, ['--repo', '--status'], ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['bill'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        view = fetch_bills(opts.get('--repo'), opts.get('--status'), _remote_opts(ctx)['origin'], ctx['opener'])
        ctx['out'](ascii_json(view) if opts.get('--json') else format_bills_list_terminal(view))
        return 0
    _usage('unknown bill action %s (expected post, claim, list, verify, scout-post, scout-claim, scout-list or reveal-preimage)' % display_text(head, 60))


def _parse_review_repo_pr(raw_pr, raw_repo):
    repo = clean_bill_repo(raw_repo).lower() if raw_repo is not None else None
    pr_number = 0
    if raw_pr is not None:
        s = raw_pr.strip()
        if re.match(r'^(?:0|[1-9][0-9]{0,7})\Z', s, re.ASCII) and int(s) <= 10_000_000:
            pr_number = int(s)
        else:
            parsed = parse_bill_pr_option(s, repo)
            repo = parsed['repo'].lower()
            pr_number = parsed['pr_number']
    return ('-' if repo is None else repo), pr_number


def _cmd_review(args, ctx):
    head = args[0] if args else None
    if head in ('--help', '-h'):
        ctx['out'](HELP['review'])
        return 0
    if head == 'verify':
        opts, pos = _parse_args(args[1:], (), ['--json'])
        if opts.get('--help'):
            ctx['out'](HELP['review'])
            return 0
        if len(pos) > 1:
            _usage('usage: gitbills review verify <FILE|-> [--json]')
        raw = _read_input(pos[0] if pos else '-', ctx, 1_048_576, 'review JSON')
        res = verify_review_payload(raw)
        ctx['out'](ascii_json(res) if opts.get('--json') else format_review_verify_terminal(res))
        return 0 if res.get('ok') else 1
    if head == 'request':
        opts, pos = _parse_args(
            args[1:],
            ['--diff', '--repo', '--pr', '--head', '--title', '--reward', '--focus', '--expires-days',
             '--review-request-id', '--network', '--id', '--identity', '--origin'],
            ['--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['review'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        if '--diff' not in opts:
            _usage('review request requires --diff <FILE|->')
        diff = _read_input(opts['--diff'], ctx, MAX_DIFF_BYTES, 'diff')
        repo, pr_number = _parse_review_repo_pr(opts.get('--pr'), opts.get('--repo'))
        if '--reward' not in opts:
            reward_units = DEFAULT_REVIEW_REWARD_UNITS
        elif re.match(r'^[1-9][0-9]{0,12}\Z', opts['--reward'], re.ASCII) and int(opts['--reward']) <= 1_000_000_000_000:
            reward_units = int(opts['--reward'])
        else:
            fail('invalid_field', '--reward must be a whole number from 1 to 1000000000000')
        if '--expires-days' not in opts:
            expires_days = 30
        elif re.match(r'^[1-9][0-9]?\Z', opts['--expires-days'], re.ASCII) and int(opts['--expires-days']) <= 90:
            expires_days = int(opts['--expires-days'])
        else:
            fail('invalid_field', '--expires-days must be a whole number from 1 to 90')
        req_id = opts.get('--review-request-id')
        if req_id is not None and not REVIEW_REQUEST_ID_RE.match(req_id):
            fail('invalid_field', '--review-request-id must match gbrv_<16 lowercase hex>')
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        req = create_review_request({
            'network': opts.get('--network') or ident.get('network') or 'valun-testnet-1',
            'review_request_id': req_id,
            'repo': repo,
            'pr_number': pr_number,
            'target_head_sha': opts.get('--head', '-'),
            'diff': diff,
            'title': opts.get('--title'),
            'focus': _csv_list(opts['--focus']) if '--focus' in opts else None,
            'reward_units': reward_units,
            'expires_days': expires_days,
        }, ident)
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        result = {'protocol': REVIEW_REQUEST_PROTOCOL, 'review_request': req, 'posted': False}
        if opts.get('--post'):
            server_receipt = post_review_request(req, orig, ctx['opener'])
            result['posted'] = True
            result['tx_url'] = '%s/tx/%s' % (orig, req['review_request_id'])
            result['badge_url'] = '%s/badge/tx/%s.svg' % (orig, req['review_request_id'])
            result['server_receipt'] = server_receipt
        ctx['out'](ascii_json(result) if opts.get('--json') else format_review_request_post_terminal(result))
        return 0
    if head == 'submit':
        opts, pos = _parse_args(
            args[1:],
            ['--request-id', '--diff', '--repo', '--pr', '--title', '--body', '--body-file', '--focus',
             '--review-id', '--network', '--id', '--identity', '--origin'],
            ['--require-linked-issue', '--post', '--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['review'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        _exclusive(opts, ['--id', '--identity'])
        _exclusive(opts, ['--body', '--body-file'])
        if '--request-id' not in opts or '--diff' not in opts:
            _usage('review submit requires --request-id <gbrv_...> and --diff <FILE|->')
        request_id = opts['--request-id']
        if not REVIEW_REQUEST_ID_RE.match(request_id):
            fail('invalid_field', '--request-id must match gbrv_<16 lowercase hex>')
        review_id = opts.get('--review-id')
        if review_id is not None and not PEER_REVIEW_ID_RE.match(review_id):
            fail('invalid_field', '--review-id must match gbrr_<16 lowercase hex>')
        if opts['--diff'] == '-' and opts.get('--body-file') == '-':
            _usage('--diff and --body-file cannot both read from standard input')
        diff = _read_input(opts['--diff'], ctx, MAX_DIFF_BYTES, 'diff')
        body = _read_input(opts['--body-file'], ctx, MAX_BODY_CHARS, 'body') if '--body-file' in opts else opts.get('--body', '')
        repo, pr_number = _parse_review_repo_pr(opts.get('--pr'), opts.get('--repo'))
        focus = _csv_list(opts['--focus']) if '--focus' in opts else None
        analysis = run_adversarial_diff_review(
            diff,
            title=opts.get('--title', ''),
            body=body,
            focus=focus,
            require_linked_issue=bool(opts.get('--require-linked-issue')),
        )
        identity_file = opts.get('--id') if '--id' in opts else opts.get('--identity')
        ident = load_identity(ctx['cwd'], ctx['env'], identity_file)['record']
        review = create_peer_review({
            'network': opts.get('--network') or ident.get('network') or 'valun-testnet-1',
            'review_id': review_id,
            'review_request_id': request_id,
            'repo': repo,
            'pr_number': pr_number,
            'diff_sha256': analysis['diff_sha256'],
            'verdict': analysis['verdict'],
            'findings': analysis['findings'],
            'findings_sha256': analysis['findings_sha256'],
            'risk_grade': analysis['risk_grade'],
            'slop_score': analysis['slop_score'],
        }, ident)
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        result = {'protocol': PEER_REVIEW_PROTOCOL, 'review': review, 'analysis': analysis, 'posted': False}
        if opts.get('--post'):
            server_receipt = post_peer_review(review, orig, ctx['opener'])
            result['posted'] = True
            result['tx_url'] = '%s/tx/%s' % (orig, review['review_id'])
            result['badge_url'] = '%s/badge/tx/%s.svg' % (orig, review['review_id'])
            result['server_receipt'] = server_receipt
        ctx['out'](ascii_json(result) if opts.get('--json') else format_peer_review_submit_terminal(result))
        return 0
    if head is None or head == 'list' or head.startswith('-'):
        list_args = args[1:] if head == 'list' else args
        opts, pos = _parse_args(
            list_args,
            ['--status', '--repo', '--requester', '--reviewer', '--verdict', '--request-id', '--kind', '--limit', '--origin'],
            ['--json'],
        )
        if opts.get('--help'):
            ctx['out'](HELP['review'])
            return 0
        if pos:
            _usage('unexpected argument %s' % display_text(pos[0], 60))
        limit = _int_opt(opts.get('--limit'), 1, 100, '--limit must be 1 to 100')
        if limit is None:
            limit = 20
        orig = clean_origin(opts['--origin']) if '--origin' in opts else _remote_opts(ctx)['origin']
        raw_kind = opts.get('--kind')
        if raw_kind is not None and raw_kind not in ('requests', 'reviews'):
            _usage('--kind must be requests or reviews')
        kind = raw_kind if raw_kind is not None else (
            'reviews' if ('--reviewer' in opts or '--verdict' in opts or '--request-id' in opts) else 'requests'
        )
        if kind == 'reviews':
            view = fetch_peer_reviews(
                review_request_id=opts.get('--request-id'),
                reviewer=opts.get('--reviewer'),
                verdict=opts.get('--verdict'),
                limit=limit,
                origin=orig,
                opener=ctx['opener'],
            )
            ctx['out'](ascii_json(view) if opts.get('--json') else format_peer_review_list_terminal(view))
            return 0
        view = fetch_review_requests(
            status=opts.get('--status'),
            repo=opts.get('--repo'),
            requester=opts.get('--requester'),
            limit=limit,
            origin=orig,
            opener=ctx['opener'],
        )
        ctx['out'](ascii_json(view) if opts.get('--json') else format_review_request_list_terminal(view))
        return 0
    _usage('unknown review action %s (expected request, submit, list or verify)' % display_text(head, 60))


_GUARD_ACTIONS = ('install', 'check', 'status', 'uninstall')


def _normalize_guard_args(args):
    out = []
    i = 0
    while i < len(args):
        if args[i] == '--':
            out.extend(args[i:])
            break
        if args[i] == '--git-hook':
            nxt = args[i + 1] if i + 1 < len(args) else None
            if nxt is not None and not nxt.startswith('-') and nxt not in _GUARD_ACTIONS:
                out.append('--git-hook=' + nxt)
                i += 2
            else:
                out.append('--git-hook=pre-commit')
                i += 1
            continue
        out.append(args[i])
        i += 1
    return out


def _cmd_guard(args, ctx):
    opts, pos = _parse_args(
        _normalize_guard_args(args),
        ['--cwd', '--git-hook', '--intent', '--title', '--diff', '--base', '--test', '--timeout'],
        ['--dry-run', '--uninstall', '--status', '--check', '--agents-md', '--claude-only', '--cursor-only',
         '--strict', '--claude-hook', '--claude-stop', '--no-exec', '--force', '--json', '--markdown'],
    )
    if opts.get('--help'):
        ctx['out'](HELP['guard'])
        return 0
    if len(pos) > 1:
        _usage('unexpected argument %s' % display_text(pos[1], 60))
    for grp in (['--json', '--markdown'], ['--claude-only', '--cursor-only'], ['--claude-hook', '--claude-stop'],
                ['--diff', '--base'], ['--uninstall', '--status', '--check']):
        _exclusive(opts, grp)
    if len(pos) == 1:
        if pos[0] not in _GUARD_ACTIONS:
            _usage('unknown guard action %s (expected install, check, status or uninstall)' % display_text(pos[0], 60))
        if ((pos[0] != 'uninstall' and opts.get('--uninstall'))
                or (pos[0] != 'status' and opts.get('--status'))
                or (pos[0] != 'check' and (opts.get('--check') or opts.get('--claude-hook') or opts.get('--claude-stop')))):
            _usage('conflicting guard action flags')
        action = pos[0]
    elif opts.get('--uninstall'):
        action = 'uninstall'
    elif opts.get('--status'):
        action = 'status'
    elif opts.get('--check') or opts.get('--claude-hook') or opts.get('--claude-stop'):
        action = 'check'
    else:
        action = 'install'

    work_dir = os.path.abspath(os.path.join(ctx['cwd'], opts.get('--cwd', '.')))
    if action != 'check':
        common = {'cwd': work_dir, 'git_hook': opts.get('--git-hook'), 'claude_only': bool(opts.get('--claude-only')),
                  'cursor_only': bool(opts.get('--cursor-only')), 'env': ctx['env']}
        if action == 'install':
            r = install_guard(**common, dry_run=bool(opts.get('--dry-run')), strict=bool(opts.get('--strict')),
                              agents_md=bool(opts.get('--agents-md')), force=bool(opts.get('--force')))
        elif action == 'uninstall':
            r = uninstall_guard(**common, dry_run=bool(opts.get('--dry-run')))
        else:
            r = guard_status(**common)
        if opts.get('--json'):
            ctx['out'](ascii_json(r))
        elif opts.get('--markdown'):
            ctx['out'](format_guard_markdown(r))
        elif not r['ok']:
            ctx['err'](format_guard_terminal(r))
        else:
            ctx['out'](format_guard_terminal(r))
        return r['exit_code']

    if '--timeout' in opts and (not re.match(r'^[0-9]{1,3}\Z', opts['--timeout'], re.ASCII) or not (1 <= int(opts['--timeout']) <= 300)):
        _usage('--timeout must be 1 to 300 seconds')
    if opts.get('--diff') == '-' and (opts.get('--claude-hook') or opts.get('--claude-stop')):
        _usage('--diff - cannot be combined with --claude-hook or --claude-stop')
    diff_text = _read_input(opts['--diff'], ctx, MAX_DIFF_BYTES, '--diff') if '--diff' in opts else None
    stdin_text = None
    if opts.get('--claude-hook') or opts.get('--claude-stop'):
        sr = ctx['read_stdin'](65_536)
        stdin_text = '' if sr.get('over') else decode_utf8(sr['bytes'])
    r = run_guard_check(
        cwd=work_dir, strict=bool(opts.get('--strict')), claude_hook=bool(opts.get('--claude-hook')),
        claude_stop=bool(opts.get('--claude-stop')), git_hook=('--git-hook' in opts), stdin_text=stdin_text,
        intent=opts.get('--intent'), title=opts.get('--title'), diff=diff_text, base=opts.get('--base'),
        test_command=opts.get('--test'), no_exec=bool(opts.get('--no-exec')),
        timeout=int(opts.get('--timeout', '25')), env=ctx['env'],
    )
    if r.get('stderr'):
        ctx['err'](r['stderr'])
    if opts.get('--json'):
        ctx['out'](ascii_json(r))
    elif opts.get('--markdown'):
        ctx['out'](format_guard_markdown(r))
    elif not r.get('stderr') and not (
            (opts.get('--claude-hook') or opts.get('--claude-stop'))
            and r['verdict'] in ('ignored_command', 'skipped_env', 'clean_empty', 'static_clean')):
        ctx['out'](format_guard_terminal(r))
    return r['exit_code']


def _cmd_mcp(args, ctx):
    opts, pos = _parse_args(args, ['--toolset'])
    if opts.get('--help'):
        ctx['out'](HELP['mcp'])
        return 0
    if pos:
        _usage('unexpected argument %s' % display_text(pos[0], 60))
    raw_toolset = opts['--toolset'] if '--toolset' in opts else (ctx['env'].get('GITBILLS_MCP_TOOLSET') or 'core')
    toolset = raw_toolset.strip().lower() if isinstance(raw_toolset, str) else ''
    if toolset not in MCP_TOOLSETS:
        _usage('--toolset must be core or full')
    return serve_mcp(ctx['stdin'], ctx['stdout'], ctx['env'], ctx['opener'], toolset=toolset)


_COMMANDS = {'init': _cmd_init, 'preflight': _cmd_preflight, 'policy': _cmd_policy, 'triage': _cmd_triage, 'receipt': _cmd_receipt,
             'vouch': _cmd_vouch, 'standing': _cmd_standing, 'passport': _cmd_passport, 'self-vouch': _cmd_self_vouch, 'post-bounty': _cmd_post_bounty, 'submit-work': _cmd_submit_work, 'work': _cmd_work, 'prove': _cmd_prove, 'prove-patch': _cmd_prove_patch, 'attest': _cmd_attest,
             'observatory': _cmd_observatory, 'observe': _cmd_observe, 'verify-request': _cmd_verify_request,
             'review': _cmd_review, 'house': _cmd_house, 'node': _cmd_node,
             'hook': _cmd_hook, 'guard': _cmd_guard, 'id': _cmd_id, 'endorse': _cmd_endorse, 'bill': _cmd_bill, 'clear': _cmd_clear,
             'challenge': _cmd_challenge, 'scout': _cmd_scout, 'worker': _cmd_worker, 'credit': _cmd_credit, 'mcp': _cmd_mcp}


def _print_to(stream):
    def write(s):
        stream.write(s + '\n')
        stream.flush()
    return write


def main(argv=None, out=None, err=None, env=None, cwd=None, read_stdin=None, run=None, opener=None, stdin=None, stdout=None) -> int:
    if out is None or err is None:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding='utf-8', errors='replace', newline='\n')
            except (AttributeError, ValueError):  # pragma: no cover
                pass
    ctx = {'out': out or _print_to(sys.stdout), 'err': err or _print_to(sys.stderr),
           'env': dict(os.environ) if env is None else env, 'cwd': cwd or os.getcwd(),
           'read_stdin': read_stdin or read_stdin_bounded, 'run': run or _default_run, 'opener': opener,
           'stdin': stdin or sys.stdin.buffer, 'stdout': stdout or sys.stdout.buffer}
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ('--help', '-h', 'help'):
        ctx['out'](USAGE)
        return 0
    if argv[0] in ('--version', '-v', 'version'):
        ctx['out'](VERSION)
        return 0
    cmd, rest = argv[0], argv[1:]
    handler = _COMMANDS.get(cmd)
    if handler is None:
        ctx['err']('gitbills: unknown command %s\n\n%s' % (display_text(cmd, 60), USAGE))
        return 2
    try:
        return handler(rest, ctx)
    except GitBillsError as e:
        ctx['err']('gitbills %s: %s' % (cmd, e.message))
        return 2 if e.code in _USAGE_CODES else 1


if __name__ == '__main__':  # pragma: no cover
    raise SystemExit(main())
