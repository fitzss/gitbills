#!/bin/sh
# Self-contained offline tests for integrations/ci-adapters/gitbills-ci.sh.
# Uses temporary git repositories, fake forge variables, and a stubbed
# GITBILLS_CMD with zero network access.

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ADAPTER="$SCRIPT_DIR/../gitbills-ci.sh"

TMP_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/gitbills-ci-test.XXXXXX")
trap 'rm -rf "$TMP_ROOT"' EXIT INT TERM

PASS=0
FAIL=0

assert_eq() {
  label="$1"
  got="$2"
  want="$3"
  if [ "$got" = "$want" ]; then
    PASS=$((PASS + 1))
  else
    printf 'FAIL [%s]: got=%s want=%s\n' "$label" "$got" "$want" >&2
    FAIL=$((FAIL + 1))
  fi
}

# Build a stub gitbills binary that records invocations and exits with STUB_EXIT.
STUB="$TMP_ROOT/stub-gitbills.sh"
cat << 'STUBEOF' > "$STUB"
#!/bin/sh
set -eu
MODE=""
BASE=""
TITLE=""
BODY_FILE=""
shift # drop "preflight"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --json) MODE="json"; shift ;;
    --markdown) MODE="markdown"; shift ;;
    --base) BASE="$2"; shift 2 ;;
    --title) TITLE="$2"; shift 2 ;;
    --body-file) BODY_FILE="$2"; shift 2 ;;
    *) shift ;;
  esac
done
printf '%s' "$BASE" > "${STUB_LOG_DIR}/${MODE}.base"
printf '%s' "$TITLE" > "${STUB_LOG_DIR}/${MODE}.title"
cp "$BODY_FILE" "${STUB_LOG_DIR}/${MODE}.body"
if [ "$MODE" = "json" ]; then
  printf '{"schema":"gitbills-preflight/1","verdict":"stub","exit":%s}\n' "${STUB_EXIT:-0}"
else
  printf '## GitBills Preflight Receipt (stub exit=%s)\n' "${STUB_EXIT:-0}"
fi
exit "${STUB_EXIT:-0}"
STUBEOF
chmod +x "$STUB"

# Create a local bare origin repo and a working clone with two commits.
BARE="$TMP_ROOT/origin.git"
WORK="$TMP_ROOT/work"
git init --bare -q "$BARE"
git init -q "$WORK"
(
  cd "$WORK"
  git config user.email "test@example.com"
  git config user.name "Test User"
  printf 'base\n' > file.txt
  git add file.txt
  git commit -q -m "base commit"
  git remote add origin "$BARE"
  git push -q origin HEAD:main
  printf 'change\n' >> file.txt
  git add file.txt
  git commit -q -m "feature commit"
  git push -q origin HEAD:feature
)
BASE_SHA=$(git -C "$WORK" rev-parse HEAD~1)

# --- Test 1: GitLab CI pass (exit 0), artifact + markdown ---
LOG1="$TMP_ROOT/log1"
mkdir -p "$LOG1"
OUT1=$(cd "$WORK" && env -i PATH="$PATH" HOME="$HOME" \
  GITBILLS_CMD="$STUB" \
  STUB_LOG_DIR="$LOG1" \
  STUB_EXIT=0 \
  CI_MERGE_REQUEST_DIFF_BASE_SHA="$BASE_SHA" \
  CI_MERGE_REQUEST_TITLE="feat: normal gitlab mr" \
  CI_MERGE_REQUEST_DESCRIPTION="Line one" \
  CI_MERGE_REQUEST_IID="42" \
  sh "$ADAPTER")
RC1=$?
assert_eq "gitlab_exit_0" "$RC1" "0"
assert_eq "gitlab_base_json" "$(cat "$LOG1/json.base")" "$BASE_SHA"
assert_eq "gitlab_base_md" "$(cat "$LOG1/markdown.base")" "$BASE_SHA"
assert_eq "gitlab_artifact_exists" "$(test -f "$WORK/gitbills-preflight.json" && echo yes || echo no)" "yes"
case "$OUT1" in
  *"GitBills Preflight Receipt"*) PASS=$((PASS + 1)) ;;
  *) printf 'FAIL [gitlab_md_stdout]: missing receipt\n' >&2; FAIL=$((FAIL + 1)) ;;
esac
rm -f "$WORK/gitbills-preflight.json"

# --- Test 2: GitLab CI exit 1 (blocked) and exit 2 (error) propagate ---
for code in 1 2; do
  LOGC="$TMP_ROOT/log_rc_$code"
  mkdir -p "$LOGC"
  RC=0
  (cd "$WORK" && env -i PATH="$PATH" HOME="$HOME" \
    GITBILLS_CMD="$STUB" \
    STUB_LOG_DIR="$LOGC" \
    STUB_EXIT="$code" \
    CI_MERGE_REQUEST_DIFF_BASE_SHA="$BASE_SHA" \
    CI_MERGE_REQUEST_TITLE="rc test" \
    CI_MERGE_REQUEST_DESCRIPTION="desc" \
    CI_MERGE_REQUEST_IID="7" \
    sh "$ADAPTER" >/dev/null) || RC=$?
  assert_eq "gitlab_exit_${code}" "$RC" "$code"
  rm -f "$WORK/gitbills-preflight.json"
done

# --- Test 3: Injection safety (quotes, backticks, $(...), newlines) on GitLab ---
PWN_FILE="$TMP_ROOT/pwned_gitlab"
ADV_TITLE="fix: 'single' \"double\" \`touch $PWN_FILE\` \$(touch $PWN_FILE)"
ADV_BODY="First line with 'quotes' and \"doubles\"
Second line with \`touch $PWN_FILE\` and \$(touch $PWN_FILE)
Third line \$HOME"
LOG3="$TMP_ROOT/log3"
mkdir -p "$LOG3"
(cd "$WORK" && env -i PATH="$PATH" HOME="$HOME" \
  GITBILLS_CMD="$STUB" \
  STUB_LOG_DIR="$LOG3" \
  STUB_EXIT=0 \
  CI_MERGE_REQUEST_DIFF_BASE_SHA="$BASE_SHA" \
  CI_MERGE_REQUEST_TITLE="$ADV_TITLE" \
  CI_MERGE_REQUEST_DESCRIPTION="$ADV_BODY" \
  CI_MERGE_REQUEST_IID="99" \
  sh "$ADAPTER" >/dev/null)
assert_eq "gitlab_pwn_not_exec" "$(test -e "$PWN_FILE" && echo pwned || echo safe)" "safe"
assert_eq "gitlab_adv_title_exact" "$(cat "$LOG3/json.title")" "$ADV_TITLE"
assert_eq "gitlab_adv_body_exact" "$(cat "$LOG3/json.body")" "$ADV_BODY"
rm -f "$WORK/gitbills-preflight.json"

# --- Test 4: Forgejo / Codeberg Actions event JSON + injection safety ---
PWN_FJ="$TMP_ROOT/pwned_forgejo"
EV_JSON="$TMP_ROOT/event.json"
python3 - "$EV_JSON" "$BASE_SHA" "$PWN_FJ" << 'PYEOF'
import json, sys
ev_path, base_sha, pwn = sys.argv[1], sys.argv[2], sys.argv[3]
payload = {
    "pull_request": {
        "number": 123,
        "title": f"feat: 'a' \"b\" `touch {pwn}` $(touch {pwn})",
        "body": f"Line 1: 'single' \"double\"\nLine 2: `touch {pwn}` $(touch {pwn})\nLine 3: end",
        "base": {"sha": base_sha, "ref": "main"},
    }
}
with open(ev_path, "w", encoding="utf-8") as fh:
    json.dump(payload, fh)
PYEOF
LOG4="$TMP_ROOT/log4"
mkdir -p "$LOG4"
(cd "$WORK" && env -i PATH="$PATH" HOME="$HOME" \
  GITBILLS_CMD="$STUB" \
  STUB_LOG_DIR="$LOG4" \
  STUB_EXIT=0 \
  GITHUB_EVENT_PATH="$EV_JSON" \
  GITHUB_BASE_REF="main" \
  sh "$ADAPTER" >/dev/null)
assert_eq "forgejo_pwn_not_exec" "$(test -e "$PWN_FJ" && echo pwned || echo safe)" "safe"
assert_eq "forgejo_base_exact" "$(cat "$LOG4/json.base")" "$BASE_SHA"
WANT_FJ_TITLE="feat: 'a' \"b\" \`touch $PWN_FJ\` \$(touch $PWN_FJ)"
WANT_FJ_BODY="Line 1: 'single' \"double\"
Line 2: \`touch $PWN_FJ\` \$(touch $PWN_FJ)
Line 3: end"
assert_eq "forgejo_title_exact" "$(cat "$LOG4/json.title")" "$WANT_FJ_TITLE"
assert_eq "forgejo_body_exact" "$(cat "$LOG4/json.body")" "$WANT_FJ_BODY"
rm -f "$WORK/gitbills-preflight.json"

# --- Test 5: Shallow clone fetches missing base commit from local bare origin ---
SHALLOW="$TMP_ROOT/shallow"
git clone -q --depth=1 --branch feature "file://$BARE" "$SHALLOW"
assert_eq "shallow_missing_base_before" "$(git -C "$SHALLOW" cat-file -e "${BASE_SHA}^{commit}" 2>/dev/null && echo present || echo missing)" "missing"
LOG5="$TMP_ROOT/log5"
mkdir -p "$LOG5"
(cd "$SHALLOW" && env -i PATH="$PATH" HOME="$HOME" \
  GITBILLS_CMD="$STUB" \
  STUB_LOG_DIR="$LOG5" \
  STUB_EXIT=0 \
  CI_MERGE_REQUEST_DIFF_BASE_SHA="$BASE_SHA" \
  CI_MERGE_REQUEST_TARGET_BRANCH_NAME="main" \
  CI_MERGE_REQUEST_TITLE="shallow test" \
  CI_MERGE_REQUEST_DESCRIPTION="shallow desc" \
  CI_MERGE_REQUEST_IID="5" \
  sh "$ADAPTER" >/dev/null)
assert_eq "shallow_fetched_base_after" "$(git -C "$SHALLOW" cat-file -e "${BASE_SHA}^{commit}" 2>/dev/null && echo present || echo missing)" "present"
assert_eq "shallow_base_passed" "$(cat "$LOG5/json.base")" "$BASE_SHA"

printf 'ci-adapters tests: %d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
