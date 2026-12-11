#!/usr/bin/env python3

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title GitBills Queue
# @raycast.mode fullOutput
#
# Optional parameters:
# @raycast.packageName GitBills
# @raycast.argument1 { "type": "text", "placeholder": "owner/repo" }
#
# Documentation:
# @raycast.description Triage open PR queue buckets for a repository on gitbills.com.

import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE_HOST = "gitbills.com"
TRIAGE_URL = "https://gitbills.com/pilot/v1/gate/triage-repo"
TIMEOUT_SECONDS = 15
DEFAULT_LIMIT = 20

_REPO_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,99})/([A-Za-z0-9][A-Za-z0-9._-]{0,99})$")


class SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
            raise urllib.error.HTTPError(
                req.full_url, code, f"Refused redirect to disallowed host: {parsed.hostname}", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, target)


def parse_repo_input(raw):
    text = (raw or "").strip()
    m = _REPO_RE.match(text)
    if not m or ".." in text:
        raise ValueError("Input must be owner/repo")
    return f"{m.group(1)}/{m.group(2)}"


def format_rate_limit(payload):
    retry_ms = payload.get("retry_after_ms") if isinstance(payload, dict) else None
    if retry_ms is not None:
        return f"Rate limited (429): retry_after_ms={retry_ms}"
    return "Rate limited (429): try again later"


def format_queue(data, repo):
    if not isinstance(data, dict):
        raise ValueError("Queue payload must be a JSON object")
    counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
    buckets = data.get("buckets") if isinstance(data.get("buckets"), dict) else {}

    lines = [f"Queue: {repo}"]
    if counts:
        summary = ", ".join(f"{k}={counts[k]}" for k in sorted(counts.keys()))
        lines.append(f"Buckets: {summary}")
    else:
        summary = ", ".join(
            f"{k}={len(v) if isinstance(v, list) else 0}" for k, v in sorted(buckets.items())
        )
        lines.append(f"Buckets: {summary or 'none'}")

    for bucket_name in sorted(buckets.keys()):
        items = buckets.get(bucket_name)
        if not isinstance(items, list) or not items:
            continue
        lines.append("")
        lines.append(f"[{bucket_name}] ({len(items)})")
        for pr in items[:5]:
            if not isinstance(pr, dict):
                continue
            num = pr.get("number", "?")
            title = str(pr.get("title") or "").strip()
            author = str(pr.get("author") or "-")
            verdict = str(pr.get("verdict") or "-")
            lines.append(f"  #{num} ({author}, {verdict}) {title}")

    text = "\n".join(lines)
    return text, text


def copy_to_clipboard(text):
    if not text or not shutil.which("pbcopy"):
        return False
    proc = subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=False)
    return proc.returncode == 0


def post_triage(repo, limit=DEFAULT_LIMIT):
    parsed = urllib.parse.urlparse(TRIAGE_URL)
    if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
        raise ValueError("Refused non-https or off-host URL")
    opener = urllib.request.build_opener(SameHostRedirectHandler())
    body = json.dumps({"repo": repo, "limit": int(limit)}).encode("utf-8")
    req = urllib.request.Request(
        TRIAGE_URL,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "gitbills-raycast/0.20.1",
        },
        method="POST",
    )
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "replace")
        try:
            err_body = json.loads(raw)
        except Exception:
            err_body = {"error": raw}
        return err.code, err_body


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args or not args[0].strip():
        sys.stderr.write("Usage: gitbills-queue.py <owner/repo>\n")
        return 2
    try:
        repo = parse_repo_input(args[0])
    except ValueError as exc:
        sys.stderr.write(f"Invalid input: {exc}\n")
        return 2

    status, payload = post_triage(repo)
    if status == 429:
        sys.stderr.write(format_rate_limit(payload) + "\n")
        return 1
    if status != 200:
        sys.stderr.write(f"HTTP {status}: {payload}\n")
        return 1

    output, clip = format_queue(payload, repo)
    print(output)
    if clip and copy_to_clipboard(clip):
        print("\nCopied to clipboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
