#!/bin/sh
# POSIX sh adapter that maps GitLab CI and Forgejo/Codeberg Actions
# merge/pull request metadata onto `gitbills preflight`.
#
# Exit codes mirror `gitbills preflight`:
#   0  pass
#   1  blocked (findings or policy)
#   2  could not check (missing metadata, missing base commit, or tool error)

set -eu

GITBILLS_CMD="${GITBILLS_CMD:-gitbills}"
ARTIFACT_PATH="${GITBILLS_ARTIFACT_PATH:-gitbills-preflight.json}"
FORGE="${GITBILLS_FORGE:-}"

fail_check() {
  printf 'gitbills-ci: %s\n' "$1" >&2
  exit 2
}

is_hex_sha() {
  case "$1" in
    ''|*[!0-9a-fA-F]*) return 1 ;;
  esac
  len=$(printf '%s' "$1" | wc -c | tr -d ' ')
  [ "$len" -ge 7 ] && [ "$len" -le 64 ]
}

# Detect forge automatically when GITBILLS_FORGE is not explicitly set.
if [ -z "$FORGE" ]; then
  if [ -n "${CI_MERGE_REQUEST_DIFF_BASE_SHA:-}" ] || [ -n "${CI_MERGE_REQUEST_IID:-}" ] || [ "${GITLAB_CI:-}" = "true" ]; then
    FORGE="gitlab"
  elif [ -n "${GITHUB_EVENT_PATH:-}" ] || [ "${FORGEJO_ACTIONS:-}" = "true" ] || [ "${GITHUB_ACTIONS:-}" = "true" ]; then
    FORGE="forgejo"
  else
    fail_check "could not detect forge (set GITBILLS_FORGE=gitlab|forgejo or provide CI variables)"
  fi
fi

BODY_FILE=$(mktemp "${TMPDIR:-/tmp}/gitbills-ci-body.XXXXXX")
META_DIR=$(mktemp -d "${TMPDIR:-/tmp}/gitbills-ci-meta.XXXXXX")
trap 'rm -rf "$BODY_FILE" "$META_DIR"' EXIT INT TERM

BASE_SHA=""
MR_TITLE=""
MR_NUMBER=""
TARGET_BRANCH=""

case "$FORGE" in
  gitlab)
    BASE_SHA="${CI_MERGE_REQUEST_DIFF_BASE_SHA:-}"
    MR_TITLE="${CI_MERGE_REQUEST_TITLE:-}"
    MR_NUMBER="${CI_MERGE_REQUEST_IID:-}"
    TARGET_BRANCH="${CI_MERGE_REQUEST_TARGET_BRANCH_NAME:-}"
    printf '%s' "${CI_MERGE_REQUEST_DESCRIPTION:-}" > "$BODY_FILE"
    ;;
  forgejo)
    if [ -z "${GITHUB_EVENT_PATH:-}" ] || [ ! -r "${GITHUB_EVENT_PATH}" ]; then
      fail_check "GITHUB_EVENT_PATH is missing or unreadable"
    fi
    TARGET_BRANCH="${GITHUB_BASE_REF:-}"
    if command -v python3 >/dev/null 2>&1; then
      python3 - "$GITHUB_EVENT_PATH" "$META_DIR" "$BODY_FILE" << 'PYEOF'
import json, os, sys

ev_path, meta_dir, body_file = sys.argv[1], sys.argv[2], sys.argv[3]
with open(ev_path, "r", encoding="utf-8") as fh:
    data = json.load(fh)
pr = data.get("pull_request")
if not isinstance(pr, dict):
    sys.stderr.write("gitbills-ci: event JSON has no pull_request object\n")
    sys.exit(2)
base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
base_sha = base.get("sha") or ""
base_ref = base.get("ref") or ""
title = pr.get("title") or ""
body = pr.get("body") or ""
number = pr.get("number")
number_str = "" if number is None else str(number)

with open(os.path.join(meta_dir, "base_sha"), "w", encoding="utf-8") as f:
    f.write(str(base_sha))
with open(os.path.join(meta_dir, "base_ref"), "w", encoding="utf-8") as f:
    f.write(str(base_ref))
with open(os.path.join(meta_dir, "title"), "w", encoding="utf-8") as f:
    f.write(str(title))
with open(os.path.join(meta_dir, "number"), "w", encoding="utf-8") as f:
    f.write(number_str)
with open(body_file, "w", encoding="utf-8") as f:
    f.write(str(body))
PYEOF
    elif command -v node >/dev/null 2>&1; then
      node - "$GITHUB_EVENT_PATH" "$META_DIR" "$BODY_FILE" << 'JSEOF'
const fs = require('fs');
const path = require('path');
const [evPath, metaDir, bodyFile] = process.argv.slice(2);
const data = JSON.parse(fs.readFileSync(evPath, 'utf8'));
const pr = data && typeof data.pull_request === 'object' ? data.pull_request : null;
if (!pr) {
  process.stderr.write('gitbills-ci: event JSON has no pull_request object\n');
  process.exit(2);
}
const base = pr.base && typeof pr.base === 'object' ? pr.base : {};
fs.writeFileSync(path.join(metaDir, 'base_sha'), String(base.sha || ''), 'utf8');
fs.writeFileSync(path.join(metaDir, 'base_ref'), String(base.ref || ''), 'utf8');
fs.writeFileSync(path.join(metaDir, 'title'), String(pr.title || ''), 'utf8');
fs.writeFileSync(path.join(metaDir, 'number'), pr.number == null ? '' : String(pr.number), 'utf8');
fs.writeFileSync(bodyFile, String(pr.body || ''), 'utf8');
JSEOF
    else
      fail_check "forgejo mode requires python3 or node to parse GITHUB_EVENT_PATH JSON"
    fi
    BASE_SHA=$(cat "$META_DIR/base_sha")
    MR_TITLE=$(cat "$META_DIR/title")
    MR_NUMBER=$(cat "$META_DIR/number")
    if [ -z "$TARGET_BRANCH" ] && [ -f "$META_DIR/base_ref" ]; then
      TARGET_BRANCH=$(cat "$META_DIR/base_ref")
    fi
    ;;
  *)
    fail_check "unsupported GITBILLS_FORGE: $FORGE"
    ;;
esac

if [ -z "$BASE_SHA" ]; then
  fail_check "base commit SHA is empty"
fi
if ! is_hex_sha "$BASE_SHA"; then
  fail_check "invalid base commit SHA: $BASE_SHA"
fi

# Fetch base commit when running in a shallow clone.
if ! git cat-file -e "${BASE_SHA}^{commit}" 2>/dev/null; then
  git fetch --no-tags --depth=1 origin "$BASE_SHA" >/dev/null 2>&1 || true
fi
if ! git cat-file -e "${BASE_SHA}^{commit}" 2>/dev/null && [ -n "$TARGET_BRANCH" ]; then
  git fetch --no-tags --depth=1 origin "$TARGET_BRANCH" >/dev/null 2>&1 || true
fi
if ! git cat-file -e "${BASE_SHA}^{commit}" 2>/dev/null; then
  fail_check "base commit $BASE_SHA is not available in git history"
fi

# Run preflight twice: --json for the job artifact, --markdown for the job log.
# Note: GITBILLS_CMD is intentionally split on whitespace only when needed
# (e.g. "python3 -m gitbills"), while all untrusted PR metadata is passed
# strictly as quoted arguments or via --body-file.
JSON_RC=0
# shellcheck disable=SC2086
$GITBILLS_CMD preflight --json --base "$BASE_SHA" --title "$MR_TITLE" --body-file "$BODY_FILE" > "$ARTIFACT_PATH" || JSON_RC=$?

MD_RC=0
# shellcheck disable=SC2086
$GITBILLS_CMD preflight --markdown --base "$BASE_SHA" --title "$MR_TITLE" --body-file "$BODY_FILE" || MD_RC=$?

if [ "$JSON_RC" -ne 0 ]; then
  exit "$JSON_RC"
fi
exit "$MD_RC"
