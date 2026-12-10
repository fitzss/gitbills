# GitBills Raycast Script Commands

Zero-dependency Python 3 Raycast Script Commands for inspecting PR receipts,
repository triage queues, and contributor standing on `gitbills.com`.

## Setup in Raycast

1. Open **Raycast Settings -> Extensions -> Script Commands**.
2. Click **Add Directories** and select `integrations/raycast/` from your local
   clone of `fitzss/gitbills` (release `v0.16.0`).
3. Ensure `python3` is available on your `PATH`.

## Commands

| Command | Script | Input | Copies to clipboard |
|---|---|---|---|
| `GitBills Receipt` | `gitbills-receipt.py` | `owner/repo#N` or PR URL | `/gitbills vouch <40-hex-sha>` (or `contributor_markdown`) |
| `GitBills Queue` | `gitbills-queue.py` | `owner/repo` | Formatted queue bucket summary |
| `GitBills Standing` | `gitbills-standing.py` | GitHub login | Standing badge Markdown |

Every script validates its argument before making any network request, uses
HTTPS with a 15-second timeout, refuses redirects to any host other than
`gitbills.com`, and prints `retry_after_ms` on `429 rate_limited` responses.

## Local verification

```sh
python3 -B -m unittest discover -s python/tests -p test_raycast.py
```
