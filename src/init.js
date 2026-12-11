// One-command anti-tautology & agent-ready repository bootstrapper (gitbills-init/1).
// Writes .github/workflows/anti-tautology.yml by default, plus optional .mcp.json, .vscode/mcp.json,
// AGENTS.md, and .github/PULL_REQUEST_TEMPLATE.md offline with zero dependencies and strict symlink guards.
import fs from 'node:fs';
import path from 'node:path';
import {GitBillsError, fail} from './text.js';
import {VERSION} from './version.js';

export const INIT_PROTOCOL = 'gitbills-init/1';
export const INIT_MCP_URL = 'https://gitbills.com/mcp';
export const INIT_CHECKOUT_ACTION_REF = 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1';
export const INIT_DEFAULT_ACTION_SHA = '98372767e7d187420b70f8f8aafcf1b9fb5c53bb';
export const INIT_DEFAULT_ACTION_LABEL = 'v0.17.0';

const REPO_RE = /^([A-Za-z0-9_.-]{1,39})\/([A-Za-z0-9_.-]{1,100})$/;
const SHA40_RE = /^[0-9a-f]{40}$/;

export function cleanInitRepoSlug(raw) {
  if (raw === null || raw === undefined || raw === '') return null;
  if (typeof raw !== 'string') fail('invalid_field', 'repo must be OWNER/REPO.');
  const s = raw.trim().replace(/^https?:\/\/github\.com\//i, '').replace(/\.git$/i, '').replace(/\/+$/, '');
  const m = REPO_RE.exec(s);
  if (!m || m[1] === '.' || m[1] === '..' || m[2] === '.' || m[2] === '..' || m[1].startsWith('-') || m[2].startsWith('-')) {
    fail('invalid_field', 'repo must be OWNER/REPO (letters, digits, ".", "_", "-").');
  }
  return `${m[1]}/${m[2]}`;
}

export function cleanInitActionSha(raw) {
  if (raw === null || raw === undefined || raw === '') return INIT_DEFAULT_ACTION_SHA;
  if (typeof raw !== 'string' || !SHA40_RE.test(raw.trim())) {
    fail('invalid_field', 'action_sha must be a 40-character lowercase hexadecimal commit SHA.');
  }
  return raw.trim();
}

export function detectRepoSlugFromGitConfig(cwd) {
  try {
    const cfgPath = path.join(cwd, '.git', 'config');
    const st = fs.lstatSync(cfgPath);
    if (!st.isFile() || st.isSymbolicLink() || st.size > 131072) return null;
    const raw = fs.readFileSync(cfgPath, 'utf8');
    const m = /url\s*=\s*(?:https?:\/\/github\.com\/|git@github\.com:)([A-Za-z0-9_.-]{1,39}\/[A-Za-z0-9_.-]{1,100}?)(?:\.git)?\s*$/m.exec(raw);
    if (!m) return null;
    return cleanInitRepoSlug(m[1]);
  } catch {
    return null;
  }
}

export function buildInitFiles({
  repo = 'OWNER/REPO',
  privateRepo = false,
  publishProof = false,
  actionSha = INIT_DEFAULT_ACTION_SHA,
  all = false,
  mcp = false,
  agentsMd = false,
  prTemplate = false,
} = {}) {
  const isPrivate = Boolean(privateRepo);
  const doPublish = Boolean(publishProof);
  if (isPrivate && doPublish) {
    throw new GitBillsError('private_publish_forbidden', 'publish-proof cannot be enabled on a private repository (zero data egress policy).', 2);
  }
  const slug = repo === 'OWNER/REPO' ? 'OWNER/REPO' : cleanInitRepoSlug(repo);
  const sha = cleanInitActionSha(actionSha);
  const shaLabel = sha === INIT_DEFAULT_ACTION_SHA ? INIT_DEFAULT_ACTION_LABEL : `v${VERSION}`;
  const pinCmd = `uvx --from gitbills==${VERSION} gitbills`;

  const mcpJson = `${JSON.stringify({mcpServers: {gitbills: {type: 'http', url: INIT_MCP_URL}}}, null, 2)}\n`;
  const vscodeMcpJson = `${JSON.stringify({servers: {gitbills: {type: 'http', url: INIT_MCP_URL}}}, null, 2)}\n`;

  const agentsMdContent = [
    '# AGENTS.md',
    '',
    `Notes for autonomous coding agents and developers working on \`${slug}\`.`,
    '',
    '## Execution Proofs & 14-Rule Security X-Ray',
    `- Pre-PR security check: run \`${pinCmd} preflight --markdown\` (offline 14-rule Security X-Ray, anti-slop, and policy gate) before opening a pull request.`,
    `- Two-phase FAIL -> PASS proof: run \`${pinCmd} prove --sandbox auto -- <test-command>\` so new or updated tests fail on \`base\` without the fix and pass on \`HEAD\` (or audit a public PR via MCP \`gitbills_pr_xray\` at \`${INIT_MCP_URL}\`).`,
    '',
    '## Pull requests from agents',
    '- Agents: allowed_with_preflight',
    `- Preflight: run \`${pinCmd} preflight --markdown\` and paste its receipt into the PR body.`,
    '- Max files changed: 30',
    '- Max lines changed: 1500',
    '- Require tests for code: true',
    '- Require linked issue: true',
    '- Protected paths: LICENSE, .github/',
    '',
  ].join('\n');

  const workflowYml = [
    `# GitBills Anti-Tautology FAIL -> PASS Gate for ${slug}`,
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
    `      - uses: ${INIT_CHECKOUT_ACTION_REF} # v7.0.1`,
    '        with:',
    '          fetch-depth: 0',
    '          persist-credentials: false',
    `      - uses: fitzss/gitbills@${sha} # ${shaLabel}`,
    '        with:',
    '          prove-command: auto',
    '          sandbox: auto',
    '          fail-on-tautological: "true"',
    `          publish-proof: "${doPublish ? 'true' : 'false'}"`,
    '',
  ].join('\n');

  const prTemplateMd = [
    '## Summary',
    '- Closes #<issue-number>',
    '- Short description of what changed and why.',
    '',
    '## Verification (FAIL -> PASS Execution Proof)',
    '- [ ] New or updated test fails on `base` without the fix and passes on `HEAD`',
    `- [ ] Ran \`${pinCmd} prove --sandbox auto -- <test-command>\` or MCP \`gitbills_pr_xray\` (\`${INIT_MCP_URL}\`)`,
    '',
    '<!-- Paste gitbills preflight / prove receipt below -->',
    '',
  ].join('\n');

  const includeAll = Boolean(all);
  const includeMcp = includeAll || Boolean(mcp);
  const includeAgentsMd = includeAll || Boolean(agentsMd);
  const includePrTemplate = includeAll || Boolean(prTemplate);

  const out = [];
  if (includePrTemplate) out.push({path: '.github/PULL_REQUEST_TEMPLATE.md', content: prTemplateMd});
  out.push({path: '.github/workflows/anti-tautology.yml', content: workflowYml});
  if (includeMcp) {
    out.push({path: '.mcp.json', content: mcpJson});
    out.push({path: '.vscode/mcp.json', content: vscodeMcpJson});
  }
  if (includeAgentsMd) out.push({path: 'AGENTS.md', content: agentsMdContent});
  return out;
}

export function assertSafeTargetPath(rootDir, relPath) {
  const parts = relPath.split('/');
  let cur = rootDir;
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i];
    if (!part || part === '.' || part === '..') fail('unsafe_path', `Unsafe init path: ${relPath}`);
    cur = path.join(cur, part);
    try {
      const st = fs.lstatSync(cur);
      if (st.isSymbolicLink()) fail('unsafe_path', `Refusing symlink at ${relPath}`);
      if (i < parts.length - 1 && !st.isDirectory()) fail('unsafe_path', `Expected directory at ${parts.slice(0, i + 1).join('/')}`);
      if (i === parts.length - 1 && !st.isFile()) fail('unsafe_path', `Refusing non-regular file at ${relPath}`);
    } catch (err) {
      if (err && err.code === 'ENOENT') continue;
      throw err;
    }
  }
  return cur;
}

export function initRepository({
  cwd = process.cwd(),
  repo = null,
  privateRepo = false,
  publishProof = false,
  write = false,
  force = false,
  actionSha = null,
  all = false,
  mcp = false,
  agentsMd = false,
  prTemplate = false,
} = {}) {
  const rootDir = path.resolve(cwd);
  try {
    const st = fs.lstatSync(rootDir);
    if (!st.isDirectory() || st.isSymbolicLink()) fail('invalid_field', 'cwd must be an existing directory (not a symlink).');
  } catch (err) {
    if (err instanceof GitBillsError) throw err;
    fail('invalid_field', 'cwd must be an existing directory.');
  }

  const resolvedRepo = cleanInitRepoSlug(repo) || detectRepoSlugFromGitConfig(rootDir) || 'OWNER/REPO';
  const sha = cleanInitActionSha(actionSha);
  const specs = buildInitFiles({
    repo: resolvedRepo,
    privateRepo,
    publishProof,
    actionSha: sha,
    all,
    mcp,
    agentsMd,
    prTemplate,
  });
  const results = [];

  for (const spec of specs) {
    const abs = assertSafeTargetPath(rootDir, spec.path);
    const exists = fs.existsSync(abs);
    const bytes = Buffer.byteLength(spec.content, 'utf8');
    let status;
    if (!write) {
      status = exists ? (force ? 'would_overwrite' : 'exists_skipped') : 'would_create';
    } else if (exists && !force) {
      status = 'exists_skipped';
    } else {
      fs.mkdirSync(path.dirname(abs), {recursive: true});
      fs.writeFileSync(abs, spec.content, {encoding: 'utf8', mode: 0o644});
      status = exists ? 'overwritten' : 'created';
    }
    results.push({path: spec.path, status, bytes});
  }

  const badgeSlug = resolvedRepo === 'OWNER/REPO' ? 'OWNER/REPO' : resolvedRepo;
  const readmeBadgeMarkdown = `[![GitBills](https://gitbills.com/badge/repo/${badgeSlug}.svg)](https://gitbills.com/${badgeSlug})`;
  return {
    protocol: INIT_PROTOCOL,
    version: VERSION,
    repo: resolvedRepo,
    private_repo: Boolean(privateRepo),
    publish_proof: Boolean(publishProof),
    write: Boolean(write),
    action_sha: sha,
    mcp_url: INIT_MCP_URL,
    readme_badge_markdown: readmeBadgeMarkdown,
    files: results,
  };
}

export function formatInitTerminal(result) {
  const mode = result.write ? 'WRITE' : 'DRY-RUN';
  const privacy = result.private_repo ? 'private (zero data egress)' : (result.publish_proof ? 'public (publish-proof enabled)' : 'public/private safe (publish-proof: false)');
  const lines = [
    `GitBills Init (${mode}) - ${result.repo} [${privacy}]`,
    `Remote MCP: ${result.mcp_url}`,
    '',
  ];
  for (const f of result.files) {
    lines.push(`  [${f.status}] ${f.path} (${f.bytes} bytes)`);
  }
  lines.push('');
  lines.push(`README Shield: ${result.readme_badge_markdown}`);
  if (!result.write) {
    lines.push('Dry-run only. Re-run with --write (or omit --dry-run on CLI) to write files.');
  }
  return lines.join('\n');
}

export function formatInitMarkdown(result) {
  const rows = result.files.map(f => `| \`${f.path}\` | \`${f.status}\` | ${f.bytes} |`);
  return [
    `### GitBills Repository Bootstrap (\`${result.repo}\`)`,
    '',
    `- **Mode:** \`${result.write ? 'write' : 'dry-run'}\` | **Private:** \`${result.private_repo}\` | **Publish Proof:** \`${result.publish_proof}\``,
    `- **Remote MCP:** \`${result.mcp_url}\``,
    '',
    '| File | Status | Bytes |',
    '|---|---|---:|',
    ...rows,
    '',
    `**README Shield:** \`${result.readme_badge_markdown}\``,
  ].join('\n');
}
