"""One-command anti-tautology & agent-ready repository bootstrapper (gitbills-init/1).
Writes .github/workflows/anti-tautology.yml by default, plus optional .mcp.json, .vscode/mcp.json,
AGENTS.md, and .github/PULL_REQUEST_TEMPLATE.md offline with zero dependencies and strict symlink guards."""
import json
import os
import re
import stat

from .text import GitBillsError, fail
from .version import VERSION

_builtin_all = all

INIT_PROTOCOL = 'gitbills-init/1'
INIT_MCP_URL = 'https://gitbills.com/mcp'
INIT_CHECKOUT_ACTION_REF = 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1'
INIT_DEFAULT_ACTION_SHA = '98372767e7d187420b70f8f8aafcf1b9fb5c53bb'
INIT_DEFAULT_ACTION_LABEL = 'v0.17.0'

_REPO_RE = re.compile(r'^([A-Za-z0-9_.-]{1,39})/([A-Za-z0-9_.-]{1,100})$')
_SHA40_RE = re.compile(r'^[0-9a-f]{40}$')
_ORIGIN_RE = re.compile(
    r'url\s*=\s*(?:https?://github\.com/|git@github\.com:)([A-Za-z0-9_.-]{1,39}/[A-Za-z0-9_.-]{1,100}?)(?:\.git)?\s*$',
    re.MULTILINE,
)


def clean_init_repo_slug(raw):
    if raw is None or raw == '':
        return None
    if not isinstance(raw, str):
        fail('invalid_field', 'repo must be OWNER/REPO.')
    s = re.sub(r'^https?://github\.com/', '', raw.strip(), flags=re.IGNORECASE)
    s = re.sub(r'\.git$', '', s, flags=re.IGNORECASE).rstrip('/')
    m = _REPO_RE.match(s)
    if (not m or m.group(1) in ('.', '..') or m.group(2) in ('.', '..')
            or m.group(1).startswith('-') or m.group(2).startswith('-')):
        fail('invalid_field', 'repo must be OWNER/REPO (letters, digits, ".", "_", "-").')
    return '%s/%s' % (m.group(1), m.group(2))


def clean_init_action_sha(raw):
    if raw is None or raw == '':
        return INIT_DEFAULT_ACTION_SHA
    if not isinstance(raw, str) or not _SHA40_RE.match(raw.strip()):
        fail('invalid_field', 'action_sha must be a 40-character lowercase hexadecimal commit SHA.')
    return raw.strip()


def detect_repo_slug_from_git_config(cwd):
    try:
        cfg_path = os.path.join(cwd, '.git', 'config')
        st = os.lstat(cfg_path)
        if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode) or st.st_size > 131072:
            return None
        with open(cfg_path, 'r', encoding='utf-8') as f:
            raw = f.read()
        m = _ORIGIN_RE.search(raw)
        if not m:
            return None
        return clean_init_repo_slug(m.group(1))
    except Exception:
        return None


def build_init_files(
    repo='OWNER/REPO',
    private_repo=False,
    publish_proof=False,
    action_sha=INIT_DEFAULT_ACTION_SHA,
    all=False,
    mcp=False,
    agents_md=False,
    pr_template=False,
):
    is_private = bool(private_repo)
    do_publish = bool(publish_proof)
    if is_private and do_publish:
        fail(
            'private_publish_forbidden',
            'publish-proof cannot be enabled on a private repository (zero data egress policy).',
        )
    slug = 'OWNER/REPO' if repo == 'OWNER/REPO' else clean_init_repo_slug(repo)
    sha = clean_init_action_sha(action_sha)
    sha_label = INIT_DEFAULT_ACTION_LABEL if sha == INIT_DEFAULT_ACTION_SHA else ('v%s' % VERSION)
    pin_cmd = 'uvx --from gitbills==%s gitbills' % VERSION

    mcp_json = json.dumps({'mcpServers': {'gitbills': {'type': 'http', 'url': INIT_MCP_URL}}}, indent=2) + '\n'
    vscode_mcp_json = json.dumps({'servers': {'gitbills': {'type': 'http', 'url': INIT_MCP_URL}}}, indent=2) + '\n'

    agents_md_content = '\n'.join([
        '# AGENTS.md',
        '',
        'Notes for autonomous coding agents and developers working on `%s`.' % slug,
        '',
        '## Execution Proofs & 14-Rule Security X-Ray',
        '- Pre-PR security check: run `%s preflight --markdown` (offline 14-rule Security X-Ray, anti-slop, and policy gate) before opening a pull request.' % pin_cmd,
        '- Two-phase FAIL -> PASS proof: run `%s prove --sandbox auto -- <test-command>` so new or updated tests fail on `base` without the fix and pass on `HEAD` (or audit a public PR via MCP `gitbills_pr_xray` at `%s`).' % (pin_cmd, INIT_MCP_URL),
        '',
        '## Pull requests from agents',
        '- Agents: allowed_with_preflight',
        '- Preflight: run `%s preflight --markdown` and paste its receipt into the PR body.' % pin_cmd,
        '- Max files changed: 30',
        '- Max lines changed: 1500',
        '- Require tests for code: true',
        '- Require linked issue: true',
        '- Protected paths: LICENSE, .github/',
        '',
    ])

    workflow_yml = '\n'.join([
        '# GitBills Anti-Tautology FAIL -> PASS Gate for %s' % slug,
        'name: GitBills Anti-Tautology Gate',
        'on:',
        '  pull_request:',
        '    types: [opened, synchronize, reopened]',
        '',
        'permissions:',
        '  contents: read',
        '  pull-requests: write',
        '',
        'jobs:',
        '  anti-tautology:',
        '    runs-on: ubuntu-latest',
        '    steps:',
        '      - uses: %s # v7.0.1' % INIT_CHECKOUT_ACTION_REF,
        '        with:',
        '          fetch-depth: 0',
        '          persist-credentials: false',
        '      - uses: fitzss/gitbills@%s # %s' % (sha, sha_label),
        '        with:',
        '          prove-command: auto',
        '          sandbox: auto',
        '          fail-on-tautological: "true"',
        '          publish-proof: "%s"' % ('true' if do_publish else 'false'),
        '',
    ])

    pr_template_md = '\n'.join([
        '## Summary',
        '- Closes #<issue-number>',
        '- Short description of what changed and why.',
        '',
        '## Verification (FAIL -> PASS Execution Proof)',
        '- [ ] New or updated test fails on `base` without the fix and passes on `HEAD`',
        '- [ ] Ran `%s prove --sandbox auto -- <test-command>` or MCP `gitbills_pr_xray` (`%s`)' % (pin_cmd, INIT_MCP_URL),
        '',
        '<!-- Paste gitbills preflight / prove receipt below -->',
        '',
    ])

    include_all = bool(all)
    include_mcp = include_all or bool(mcp)
    include_agents_md = include_all or bool(agents_md)
    include_pr_template = include_all or bool(pr_template)

    out = []
    if include_pr_template:
        out.append({'path': '.github/PULL_REQUEST_TEMPLATE.md', 'content': pr_template_md})
    out.append({'path': '.github/workflows/anti-tautology.yml', 'content': workflow_yml})
    if include_mcp:
        out.append({'path': '.mcp.json', 'content': mcp_json})
        out.append({'path': '.vscode/mcp.json', 'content': vscode_mcp_json})
    if include_agents_md:
        out.append({'path': 'AGENTS.md', 'content': agents_md_content})
    return out


def _assert_safe_target_path(root_dir, rel_path):
    parts = rel_path.split('/')
    cur = root_dir
    for i, part in enumerate(parts):
        if not part or part in ('.', '..'):
            fail('unsafe_path', 'Unsafe init path: %s' % rel_path)
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode):
            fail('unsafe_path', 'Refusing symlink at %s' % rel_path)
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            fail('unsafe_path', 'Expected directory at %s' % '/'.join(parts[:i + 1]))
        if i == len(parts) - 1 and not stat.S_ISREG(st.st_mode):
            fail('unsafe_path', 'Refusing non-regular file at %s' % rel_path)
    return cur


def init_repository(
    cwd=None,
    repo=None,
    private_repo=False,
    publish_proof=False,
    write=False,
    force=False,
    action_sha=None,
    all=False,
    mcp=False,
    agents_md=False,
    pr_template=False,
):
    root_dir = os.path.abspath(cwd if cwd is not None else os.getcwd())
    try:
        st = os.lstat(root_dir)
        if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
            fail('invalid_field', 'cwd must be an existing directory (not a symlink).')
    except GitBillsError:
        raise
    except OSError:
        fail('invalid_field', 'cwd must be an existing directory.')

    resolved_repo = clean_init_repo_slug(repo) or detect_repo_slug_from_git_config(root_dir) or 'OWNER/REPO'
    sha = clean_init_action_sha(action_sha)
    specs = build_init_files(
        repo=resolved_repo,
        private_repo=private_repo,
        publish_proof=publish_proof,
        action_sha=sha,
        all=all,
        mcp=mcp,
        agents_md=agents_md,
        pr_template=pr_template,
    )
    results = []

    for spec in specs:
        abs_path = _assert_safe_target_path(root_dir, spec['path'])
        exists = os.path.exists(abs_path)
        data = spec['content'].encode('utf-8')
        nbytes = len(data)
        if not write:
            status = ('would_overwrite' if force else 'exists_skipped') if exists else 'would_create'
        elif exists and not force:
            status = 'exists_skipped'
        else:
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, 'wb') as f:
                f.write(data)
            status = 'overwritten' if exists else 'created'
        results.append({'path': spec['path'], 'status': status, 'bytes': nbytes})

    badge_slug = 'OWNER/REPO' if resolved_repo == 'OWNER/REPO' else resolved_repo
    readme_badge_markdown = '[![GitBills](https://gitbills.com/badge/repo/%s.svg)](https://gitbills.com/%s)' % (badge_slug, badge_slug)
    return {
        'protocol': INIT_PROTOCOL,
        'version': VERSION,
        'repo': resolved_repo,
        'private_repo': bool(private_repo),
        'publish_proof': bool(publish_proof),
        'write': bool(write),
        'action_sha': sha,
        'mcp_url': INIT_MCP_URL,
        'readme_badge_markdown': readme_badge_markdown,
        'files': results,
    }


def format_init_terminal(result):
    mode = 'WRITE' if result['write'] else 'DRY-RUN'
    if result['private_repo']:
        privacy = 'private (zero data egress)'
    elif result['publish_proof']:
        privacy = 'public (publish-proof enabled)'
    else:
        privacy = 'public/private safe (publish-proof: false)'
    lines = [
        'GitBills Init (%s) - %s [%s]' % (mode, result['repo'], privacy),
        'Remote MCP: %s' % result['mcp_url'],
        '',
    ]
    for f in result['files']:
        lines.append('  [%s] %s (%d bytes)' % (f['status'], f['path'], f['bytes']))
    lines.append('')
    lines.append('README Shield: %s' % result['readme_badge_markdown'])
    if not result['write']:
        lines.append('Dry-run only. Re-run with --write (or omit --dry-run on CLI) to write files.')
    return '\n'.join(lines)


def format_init_markdown(result):
    rows = ['| `%s` | `%s` | %d |' % (f['path'], f['status'], f['bytes']) for f in result['files']]
    return '\n'.join([
        '### GitBills Repository Bootstrap (`%s`)' % result['repo'],
        '',
        '- **Mode:** `%s` | **Private:** `%s` | **Publish Proof:** `%s`' % (
            'write' if result['write'] else 'dry-run',
            'true' if result['private_repo'] else 'false',
            'true' if result['publish_proof'] else 'false',
        ),
        '- **Remote MCP:** `%s`' % result['mcp_url'],
        '',
        '| File | Status | Bytes |',
        '|---|---|---:|',
        *rows,
        '',
        '**README Shield:** `%s`' % result['readme_badge_markdown'],
    ])
