## Summary
- Closes #<issue-number>
- Short description of what changed and why.

## Verification (FAIL -> PASS Proof)
- [ ] `node --test test/` and `python -B -m unittest discover -s python/tests` pass with Node <-> Python parity
- [ ] Zero runtime dependencies, plain ASCII, LF line endings
- [ ] Ran `uvx --from gitbills==0.20.2 gitbills prove` or MCP `gitbills_pr_xray` (`https://gitbills.com/mcp`)

<!-- Paste gitbills preflight / prove receipt below -->
