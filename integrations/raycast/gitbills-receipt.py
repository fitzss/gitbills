#!/usr/bin/env python3

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title GitBills Receipt
# @raycast.mode fullOutput
#
# Optional parameters:
# @raycast.packageName GitBills
# @raycast.argument1 { "type": "text", "placeholder": "owner/repo#N or PR URL" }
#
# Documentation:
# @raycast.description Inspect a PR receipt on gitbills.com and copy the 40-hex vouch line.

import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE_HOST = "gitbills.com"
BASE_URL = "https://gitbills.com"
TIMEOUT_SECONDS = 15

_REPO_PART_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
_PR_REF_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,99})/([A-Za-z0-9][A-Za-z0-9._-]{0,99})#([1-9][0-9]{0,8})$")
_PR_URL_RE = re.compile(
    r"^https://(?:github\.com|gitbills\.com)/([A-Za-z0-9][A-Za-z0-9._-]{0,99})/([A-Za-z0-9][A-Za-z0-9._-]{0,99})/pull/([1-9][0-9]{0,8})(?:[/?#].*)?$"
)


class SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
            raise urllib.error.HTTPError(
                req.full_url, code, f"Refused redirect to disallowed host: {parsed.hostname}", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, target)


def parse_pr_input(raw):
    text = (raw or "").strip()
    m = _PR_REF_RE.match(text)
    if not m:
        m = _PR_URL_RE.match(text)
    if not m:
        raise ValueError("Input must be owner/repo#N or https://github.com/owner/repo/pull/N")
    owner, repo, num_str = m.group(1), m.group(2), m.group(3)
    if ".." in owner or ".." in repo or not _REPO_PART_RE.match(owner) or not _REPO_PART_RE.match(repo):
        raise ValueError("Invalid owner or repository name")
    return owner, repo, int(num_str)


def build_receipt_url(owner, repo, pr_number):
    return f"{BASE_URL}/{owner}/{repo}/pull/{pr_number}?format=json"


def format_rate_limit(payload):
    retry_ms = payload.get("retry_after_ms") if isinstance(payload, dict) else None
    if retry_ms is not None:
        return f"Rate limited (429): retry_after_ms={retry_ms}"
    return "Rate limited (429): try again later"


def format_receipt(data, fallback_ref=""):
    if not isinstance(data, dict):
        raise ValueError("Receipt payload must be a JSON object")
    verdict = str(data.get("verdict") or "unknown")
    grade = str(data.get("risk_grade") or data.get("grade") or "-")
    author = str(data.get("author") or data.get("pr_author") or "-")
    head_sha = str(data.get("head_sha") or data.get("head_commit") or "").strip().lower()
    contributor_md = str(data.get("contributor_markdown") or "").strip()

    lines = []
    if fallback_ref:
        lines.append(f"PR: {fallback_ref}")
    lines.append(f"Verdict: {verdict} (grade {grade})")
    lines.append(f"Author: {author}")

    clipboard_text = ""
    if _SHA40_RE.match(head_sha):
        vouch_line = f"/gitbills vouch {head_sha}"
        scout_line = f"/gitbills vouch {head_sha} --scout"
        lines.append(f"Head SHA: {head_sha}")
        lines.append(f"Vouch (maintainer): {vouch_line}")
        lines.append(f"Co-sign (scout): {scout_line}")
        clipboard_text = vouch_line
    else:
        lines.append("Head SHA: unavailable (no valid 40-hex SHA in receipt)")
        if contributor_md:
            clipboard_text = contributor_md

    if contributor_md:
        lines.append("")
        lines.append("Contributor Markdown:")
        lines.append(contributor_md)

    return "\n".join(lines), clipboard_text


def copy_to_clipboard(text):
    if not text or not shutil.which("pbcopy"):
        return False
    proc = subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=False)
    return proc.returncode == 0


def fetch_json(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
        raise ValueError("Refused non-https or off-host URL")
    opener = urllib.request.build_opener(SameHostRedirectHandler())
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "gitbills-raycast/0.16.0"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"error": raw}
        return err.code, body


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args or not args[0].strip():
        sys.stderr.write("Usage: gitbills-receipt.py <owner/repo#N | PR URL>\n")
        return 2
    try:
        owner, repo, pr_num = parse_pr_input(args[0])
    except ValueError as exc:
        sys.stderr.write(f"Invalid input: {exc}\n")
        return 2

    url = build_receipt_url(owner, repo, pr_num)
    status, payload = fetch_json(url)
    if status == 429:
        sys.stderr.write(format_rate_limit(payload) + "\n")
        return 1
    if status != 200:
        sys.stderr.write(f"HTTP {status}: {payload}\n")
        return 1

    output, clip = format_receipt(payload, fallback_ref=f"{owner}/{repo}#{pr_num}")
    print(output)
    if clip and copy_to_clipboard(clip):
        print("\nCopied to clipboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
