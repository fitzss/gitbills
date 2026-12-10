## Summary
- Closes #<issue-number>
- Short description of what changed and why.

## Verification (FAIL -> PASS Proof)
- [ ] `node --test test/` and `python -B -m unittest discover -s python/tests` pass with Node <-> Python parity
- [ ] Zero runtime dependencies, plain ASCII, LF line endings
- [ ] Ran `uvx --from gitbills==0.16.0 gitbills prove` or MCP `gitbills_pr_xray` (`https://gitbills.com/mcp`)

<!-- Paste gitbills preflight / prove receipt below (optional: add `GitBills-Clearing-Tx: <tx_id>` for instant $0 self-vouch) -->
