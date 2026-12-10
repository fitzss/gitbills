#!/usr/bin/env python3

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title GitBills Standing
# @raycast.mode fullOutput
#
# Optional parameters:
# @raycast.packageName GitBills
# @raycast.argument1 { "type": "text", "placeholder": "github-login" }
#
# Documentation:
# @raycast.description Check contributor standing on gitbills.com and copy badge Markdown.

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

_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")


class SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
            raise urllib.error.HTTPError(
                req.full_url, code, f"Refused redirect to disallowed host: {parsed.hostname}", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, target)


def parse_login_input(raw):
    text = (raw or "").strip().lstrip("@")
    if not _LOGIN_RE.match(text):
        raise ValueError("Input must be a valid GitHub login")
    return text


def build_standing_url(login):
    return f"{BASE_URL}/api/v1/standing/{login}"


def format_rate_limit(payload):
    retry_ms = payload.get("retry_after_ms") if isinstance(payload, dict) else None
    if retry_ms is not None:
        return f"Rate limited (429): retry_after_ms={retry_ms}"
    return "Rate limited (429): try again later"


def format_standing(data, login):
    if not isinstance(data, dict):
        raise ValueError("Standing payload must be a JSON object")
    tier = str(data.get("tier") or "unranked")
    ext_merges = data.get("external_merges", 0)
    merge_rate = data.get("merge_rate")
    if isinstance(merge_rate, (int, float)):
        rate_str = f"{merge_rate * 100:.1f}%" if merge_rate <= 1 else f"{merge_rate:.1f}%"
    else:
        rate_str = str(merge_rate) if merge_rate is not None else "-"
    cosign_cap = data.get("cosign_capacity", data.get("co_sign_capacity", 0))
    breaker = data.get("circuit_breaker", "closed")
    badge_md = str(data.get("badge_markdown") or "").strip()
    if not badge_md:
        badge_md = (
            f"[![GitBills Standing](https://gitbills.com/api/v1/standing/{login}/badge.svg)]"
            f"(https://gitbills.com/contributors/{login})"
        )

    lines = [
        f"Contributor: {login}",
        f"Tier: {tier}",
        f"External merges: {ext_merges} (merge rate: {rate_str})",
        f"Co-sign capacity: {cosign_cap}",
        f"Circuit breaker: {breaker}",
        "",
        "Badge Markdown:",
        badge_md,
    ]
    return "\n".join(lines), badge_md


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
        headers={"Accept": "application/json", "User-Agent": "gitbills-raycast/0.13.0"},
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
        sys.stderr.write("Usage: gitbills-standing.py <github-login>\n")
        return 2
    try:
        login = parse_login_input(args[0])
    except ValueError as exc:
        sys.stderr.write(f"Invalid input: {exc}\n")
        return 2

    url = build_standing_url(login)
    status, payload = fetch_json(url)
    if status == 429:
        sys.stderr.write(format_rate_limit(payload) + "\n")
        return 1
    if status != 200:
        sys.stderr.write(f"HTTP {status}: {payload}\n")
        return 1

    output, clip = format_standing(payload, login)
    print(output)
    if clip and copy_to_clipboard(clip):
        print("\nCopied to clipboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
