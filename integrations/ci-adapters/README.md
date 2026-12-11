# GitBills CI Adapters (GitLab CI & Forgejo / Codeberg Actions)

Offline `gitbills preflight` integration for GitLab CI and Forgejo / Codeberg
Actions. One POSIX `sh` adapter (`gitbills-ci.sh`) maps forge merge/pull
request variables onto `gitbills preflight`, fetches the merge base when a
clone is shallow, writes `gitbills-preflight.json` as a job artifact, prints
the Markdown receipt to the job log, and exits with preflight's own status code
(`0` pass, `1` blocked, `2` could not check).

## Release pin

Every template pins the release in one place:

```yaml
GITBILLS_PIP_SPEC: "gitbills==0.20.0"
```

Install commands always pin to `gitbills==0.20.0` (or
`npx --yes github:fitzss/gitbills#v0.20.0`). No script downloads and pipes to a
shell, and no workflow interpolates untrusted PR fields into `run:`.

## GitLab CI

Include the template in your `.gitlab-ci.yml`:

```yaml
include:
  - local: "integrations/ci-adapters/gitlab/gitbills.gitlab-ci.yml"
```

Or include it from the pinned release tag:

```yaml
include:
  - remote: "https://raw.githubusercontent.com/fitzss/gitbills/v0.20.0/integrations/ci-adapters/gitlab/gitbills.gitlab-ci.yml"
```

Mapped GitLab variables:

| Field | Variable |
|---|---|
| Base commit | `CI_MERGE_REQUEST_DIFF_BASE_SHA` |
| Title | `CI_MERGE_REQUEST_TITLE` |
| Body | `CI_MERGE_REQUEST_DESCRIPTION` |
| Number | `CI_MERGE_REQUEST_IID` |

## Forgejo / Codeberg Actions

Copy `integrations/ci-adapters/forgejo/gitbills.yml` to
`.forgejo/workflows/gitbills.yml` (and keep `integrations/ci-adapters/gitbills-ci.sh`
in your repository, or invoke the pinned release).

Forgejo's runner exposes GitHub-compatible event variables (`GITHUB_EVENT_PATH`
and `GITHUB_BASE_REF`). The adapter reads `pull_request.base.sha`,
`pull_request.title`, `pull_request.body`, and `pull_request.number` directly
from `$GITHUB_EVENT_PATH` JSON using `python3` or `node`, writing the body to a
temporary file passed via `--body-file`.

## Running tests locally

```sh
sh integrations/ci-adapters/test/run.sh
```
