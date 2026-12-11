import fs from 'node:fs';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {decodeUtf8, fail} from './text.js';
import {MAX_DIFF_BYTES} from './diff.js';
import {evaluatePreflight, cleanOrigin} from './preflight.js';
import {POLICY_MAX_BYTES} from './policy.js';
import {cleanRepo} from './vouch.js';

export const GIT_ENV = Object.freeze({GIT_TERMINAL_PROMPT: '0', GIT_OPTIONAL_LOCKS: '0', GIT_NO_LAZY_FETCH: '1',
  GIT_ALLOW_PROTOCOL: 'none', GIT_PAGER: 'cat', PAGER: 'cat'});
export const GIT_PRE = Object.freeze(['-c', 'core.fsmonitor=false', '-c', `core.hooksPath=${process.platform === 'win32' ? '//./NUL' : '/dev/null'}`,
  '-c', 'diff.autoRefreshIndex=false', '-c', 'diff.submodule=short']);
const BASE_RE = /^[A-Za-z0-9_@][A-Za-z0-9._\/@{}~^+-]{0,254}$/;
const SHA_RE = /^[0-9a-f]{40,64}$/;
export const AUTO_BASES = Object.freeze(['upstream/HEAD', 'upstream/main', 'upstream/master', 'origin/HEAD', 'origin/main', 'origin/master']);
const GIT_TIMEOUT_MS = 60_000;

const realOrNull = p => { try { return fs.realpathSync.native(p); } catch { return null; } };
function inside(dir, root) {
  const win = process.platform === 'win32';
  const rel = path.relative(win ? root.toLowerCase() : root, win ? dir.toLowerCase() : dir);
  return rel === '' || !(rel === '..' || rel.startsWith(`..${path.sep}`) || path.isAbsolute(rel));
}

export function findExecutable(name, env = process.env, untrustedDirs = [], exts = [process.platform === 'win32' ? '.exe' : '']) {
  const win = process.platform === 'win32';
  const roots = untrustedDirs.map(realOrNull).filter(Boolean);
  const pathVar = env.PATH ?? env.Path ?? env.path ?? '';
  for (const raw of String(pathVar).split(path.delimiter)) {
    const dir = raw.replace(/^"|"$/g, '');
    if (!dir || !path.isAbsolute(dir)) continue;
    const real = realOrNull(dir);
    if (!real || real.split(/[\\/]/).some(seg => seg.toLowerCase() === 'node_modules') || roots.some(r => inside(real, r))) continue;
    for (const ext of exts) {
      const candidate = path.join(real, name + ext);
      try {
        if (fs.statSync(candidate).isFile() && (win || !fs.accessSync(candidate, fs.constants.X_OK))) return candidate;
      } catch { /* not here */ }
    }
  }
  return null;
}

export function runGit(git, args, {cwd, env = process.env, maxBytes = 4_194_304, pre = [], extraEnv = {}} = {}) {
  try {
    const bytes = execFileSync(git, [...GIT_PRE, ...pre, ...args], {
      cwd, env: {...env, ...GIT_ENV, ...extraEnv}, stdio: ['ignore', 'pipe', 'ignore'], maxBuffer: maxBytes,
      timeout: GIT_TIMEOUT_MS, windowsHide: true, shell: false,
    });
    return {ok: true, bytes};
  } catch (e) {
    return e?.code === 'ENOBUFS' ? {ok: false, over: true} : {ok: false};
  }
}

function filterNeutralizers(git, opts) {
  const r = runGit(git, ['config', '--show-scope', '--null', '--name-only', '--get-regexp', '^filter\\.'], {...opts, maxBytes: 65_536});
  if (!r.ok) return {pre: []};
  const fields = decodeUtf8(r.bytes).split('\0');
  const names = new Set();
  for (let i = 0; i + 1 < fields.length; i += 2) {
    if (fields[i] !== 'local' && fields[i] !== 'worktree') continue;
    const m = /^filter\.([\s\S]+)\.[^.]+$/.exec(fields[i + 1]);
    if (m) names.add(m[1]);
  }
  if ([...names].some(n => !/^[A-Za-z0-9._-]{1,100}$/.test(n))) return {refuse: true};
  return {pre: [...names].sort().flatMap(n => ['-c', `filter.${n}.clean=`, '-c', `filter.${n}.smudge=`,
    '-c', `filter.${n}.process=`, '-c', `filter.${n}.required=false`])};
}

function linkBelow(within, file) {
  const rel = path.relative(within, path.dirname(file));
  if (!rel || rel === '..' || rel.startsWith(`..${path.sep}`) || path.isAbsolute(rel)) return false;
  let dir = within;
  for (const seg of rel.split(path.sep)) {
    dir = path.join(dir, seg);
    try { if (fs.lstatSync(dir).isSymbolicLink()) return true; } catch { return true; }
  }
  return false;
}

export function safeReadFile(file, maxBytes, {within = null} = {}) {
  let st;
  try { st = fs.lstatSync(file, {bigint: true}); } catch { return {error: 'missing'}; }
  if (st.isSymbolicLink()) return {error: 'symlink'};
  if (!st.isFile()) return {error: 'not_regular'};
  if (st.size > BigInt(maxBytes)) return {error: 'too_large'};
  if (within !== null && linkBelow(within, file)) return {error: 'symlink'};
  let fd;
  const flags = fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW ?? 0) | (fs.constants.O_NONBLOCK ?? 0);
  try { fd = fs.openSync(file, flags); } catch { return {error: 'unreadable'}; }
  try {
    const now = fs.fstatSync(fd, {bigint: true});
    if (!now.isFile() || now.dev !== st.dev || now.ino !== st.ino) return {error: 'symlink'};
    const chunks = [];
    let n = 0;
    while (n <= maxBytes) {
      const buf = Buffer.alloc(Math.min(65_536, maxBytes + 1 - n));
      const got = fs.readSync(fd, buf, 0, buf.length, null);
      if (!got) break;
      chunks.push(buf.subarray(0, got));
      n += got;
    }
    return n > maxBytes ? {error: 'too_large'} : {bytes: Buffer.concat(chunks, n)};
  } catch {
    return {error: 'unreadable'};
  } finally {
    fs.closeSync(fd);
  }
}
export const READ_ERRORS = Object.freeze({
  missing: 'no such file',
  symlink: 'a symbolic link or junction is not followed: pass the file itself',
  not_regular: 'not a regular file',
  too_large: 'the file is too large',
  unreadable: 'the file cannot be read',
});

export function findRepoRoot(start) {
  let dir = path.resolve(start);
  for (let i = 0; i < 64; i++) {
    try { fs.lstatSync(path.join(dir, '.git')); return dir; } catch { /* keep climbing */ }
    const up = path.dirname(dir);
    if (up === dir) return null;
    dir = up;
  }
  return null;
}

const localTarget = p => !/^[\\/]{2}|[?*\0]/.test(p) && !(process.platform === 'win32' && p.replace(/^[A-Za-z]:/, '').includes(':'));
const REMOTE_RE = /^(?:https:\/\/(?:[^@/]+@)?github\.com\/|ssh:\/\/git@github\.com(?::22)?\/|git@github\.com:|git:\/\/github\.com\/)([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))\/([A-Za-z0-9_.-]{1,100}?)(?:\.git)?\/?$/;
export function detectGithubRepo(root) {
  if (!root) return null;
  let gitDir = path.join(root, '.git');
  const dotGit = safeReadFile(gitDir, 4096);
  if (dotGit.bytes) {
    const m = /^gitdir:[ \t]*([^\r\n]+)/.exec(decodeUtf8(dotGit.bytes));
    if (!m || !localTarget(m[1].trim())) return null;
    gitDir = path.resolve(root, m[1].trim());
    const common = safeReadFile(path.join(gitDir, 'commondir'), 4096);
    if (common.bytes) {
      const c = decodeUtf8(common.bytes).trim();
      if (!localTarget(c)) return null;
      gitDir = path.resolve(gitDir, c);
    }
    if (!localTarget(gitDir)) return null;
  }
  const cfg = safeReadFile(path.join(gitDir, 'config'), 262_144);
  if (!cfg.bytes) return null;
  let section = null;
  for (const raw of decodeUtf8(cfg.bytes).split(/\r?\n/)) {
    const line = raw.trim();
    const head = /^\[([^\]]+)\]$/.exec(line);
    if (head) { section = head[1].trim(); continue; }
    if (section !== 'remote "origin"') continue;
    const kv = /^url[ \t]*=[ \t]*(\S+)$/.exec(line);
    if (!kv) continue;
    const m = REMOTE_RE.exec(kv[1]);
    return m ? `${m[1]}/${m[2]}`.toLowerCase() : null;
  }
  return null;
}

export function readPolicyFile(root, file = null) {
  const target = file ?? path.join(root, 'AGENTS.md');
  const label = file ?? 'AGENTS.md';
  const r = safeReadFile(target, POLICY_MAX_BYTES, {within: inside(target, root) ? root : null});
  if (r.error === 'missing' && file === null) return {text: null, source: null};
  if (r.error) return {text: null, source: label, error: r.error};
  return {text: decodeUtf8(r.bytes), source: label};
}

export const repoPath = (root, file) => (root && inside(file, root) ? path.relative(root, file).split(path.sep).join('/') || null : null);

function readTreeFile(git, opts, rev, file, maxBytes, label) {
  const ls = runGit(git, ['ls-tree', '-z', '--full-tree', rev, '--', file], {...opts, maxBytes: 65_536});
  if (!ls.ok) return {error: 'unreadable', source: label};
  const entry = decodeUtf8(ls.bytes).split('\0')[0];
  if (!entry) return {text: null, source: null};
  const [mode, type, sha] = entry.split('\t')[0].split(' ');
  if (mode === '120000') return {error: 'symlink', source: label};
  if (type !== 'blob' || !SHA_RE.test(sha ?? '')) return {error: 'not_regular', source: label};
  const size = runGit(git, ['cat-file', '-s', sha], {...opts, maxBytes: 64});
  const n = size.ok ? Number(decodeUtf8(size.bytes).trim()) : NaN;
  if (!Number.isSafeInteger(n)) return {error: 'unreadable', source: label};
  if (n > maxBytes) return {error: 'too_large', source: label};
  const blob = runGit(git, ['cat-file', 'blob', sha], {...opts, maxBytes});
  if (!blob.ok) return {error: blob.over ? 'too_large' : 'unreadable', source: label};
  return {text: decodeUtf8(blob.bytes), source: label};
}

export function collectGitDiff({cwd, base = null, head: headOption = null, env = process.env, maxBytes, policy = false}) {
  const root = findRepoRoot(cwd) ?? cwd;
  const git = findExecutable('git', env, [cwd, root, process.cwd()]);
  if (!git) return {error: 'git was not found on PATH (outside this checkout): pass --diff FILE, or - for standard input'};
  const opts = {cwd: root, env};
  const neut = filterNeutralizers(git, opts);
  if (neut.refuse) return {error: "this checkout's git config names a filter driver that cannot be switched off: pass --diff FILE"};
  const g = {...opts, pre: neut.pre};
  const rev = ref => {
    const r = runGit(git, ['rev-parse', '--verify', '--quiet', '--end-of-options', `${ref}^{commit}`], {...g, maxBytes: 4096});
    const sha = r.ok ? decodeUtf8(r.bytes).trim() : '';
    return SHA_RE.test(sha) ? sha : null;
  };
  const bases = base === null ? AUTO_BASES : Array.isArray(base) ? base : [base];
  if (!bases.length || bases.some(b => typeof b !== 'string' || !BASE_RE.test(b) || b.includes('..'))) {
    return {error: '--base must name one git revision, such as origin/main (not an option or a range)', code: 2};
  }
  if (headOption !== null && (typeof headOption !== 'string' || !BASE_RE.test(headOption) || headOption.includes('..'))) {
    return {error: '--head must name one git revision (not an option or a range)', code: 2};
  }
  const head = headOption === null ? rev('HEAD') : rev(headOption);
  if (!head) {
    return headOption === null
      ? {error: 'this checkout has no commit yet: commit first, or pass --diff FILE', code: 2}
      : {error: `--head ${headOption} is not a commit in this checkout (fetch it first)`, code: 2};
  }
  let baseSha = null, name = null;
  for (const cand of bases) {
    baseSha = rev(cand);
    if (baseSha) { name = cand; break; }
  }
  if (!baseSha) {
    return {error: base === null ? 'could not tell the pull request base (no upstream or origin default branch): pass --base REF'
      : `--base ${bases.join(' or ')} is not a commit in this checkout (fetch it first)`, code: 2};
  }
  const m = runGit(git, ['merge-base', baseSha, head], {...g, maxBytes: 4096});
  const mb = m.ok ? decodeUtf8(m.bytes).trim() : '';
  if (!SHA_RE.test(mb)) return {error: `HEAD and ${name} share no commit: pass --base REF (a shallow clone needs git fetch --unshallow)`, code: 2};
  if (mb === head) {
    return {error: `${name} already holds HEAD, so it cannot be the pull request base: commit on a branch, or pass --base REF`, code: 2};
  }
  const label = base === null && headOption === null ? `${name} merge base...working tree` : `${name}...${headOption ?? 'HEAD'}`;
  const r = runGit(git, ['--no-pager', 'diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-relative', '--submodule=short',
    '--ignore-submodules=dirty', '--src-prefix=a/', '--dst-prefix=b/', ...(base === null && headOption === null ? [mb] : [mb, head]), '--'],
  {...g, maxBytes, extraEnv: {GIT_ATTR_SOURCE: mb}});
  if (r.over) return {error: `the diff (${label}) is over ${maxBytes} bytes: check it in smaller parts with --diff`, code: 2};
  if (!r.ok) return {error: `git diff ${label} failed: run this inside the checkout, or pass --diff FILE`};
  const roots = aiConfigRoots(git, mb, g);
  let note = null;
  if (base === null && headOption === null) {
    const u = runGit(git, ['ls-files', '-z', '--others', '--exclude-standard', '--full-name', '--', ':/'], {...g, maxBytes: 1_048_576});
    const names = u.ok ? decodeUtf8(u.bytes).split('\0').filter(Boolean) : [];
    if (names.length) note = `${names.length} untracked file(s) are not in the diff: git add the ones the pull request needs`;
  }
  const out = {diff: decodeUtf8(r.bytes), label, roots, note, base: {name, sha: baseSha, merge_base: mb}};
  if (policy) out.policy = readTreeFile(git, g, baseSha, 'AGENTS.md', POLICY_MAX_BYTES, `${name}:AGENTS.md`);
  return out;
}

function aiConfigRoots(git, ref, opts) {
  const r = runGit(git, ['ls-tree', '-z', '--full-tree', ref], {...opts, maxBytes: 4_194_304});
  if (!r.ok) return [];
  const roots = [];
  for (const entry of decodeUtf8(r.bytes).split('\0')) {
    const tab = entry.indexOf('\t');
    if (tab < 0) continue;
    const type = entry.slice(0, tab).split(' ')[1];
    const name = entry.slice(tab + 1);
    if (!/^[A-Za-z0-9._-]{1,100}$/.test(name)) continue;
    const low = name.toLowerCase();
    const ai = low === '.claude' || low.startsWith('.cursor') || low.startsWith('.windsurf') || low.startsWith('.aider');
    if (type === 'tree' && ai) roots.push(`${name}/`);
    else if (type === 'blob' && (ai || low === 'claude.md')) roots.push(name);
  }
  return roots.sort().slice(0, 32);
}

const PAUSE = new Int32Array(new SharedArrayBuffer(4));
export function readStdinBounded(max) {
  const chunks = [];
  let total = 0;
  const buf = Buffer.alloc(65_536);
  for (;;) {
    let n;
    try { n = fs.readSync(0, buf, 0, buf.length, null); } catch (e) {
      if (e?.code === 'EAGAIN') { Atomics.wait(PAUSE, 0, 0, 20); continue; }
      if (e?.code === 'EOF') break;
      throw e;
    }
    if (!n) break;
    chunks.push(Buffer.from(buf.subarray(0, n)));
    total += n;
    if (total > max) return {over: true};
  }
  return {bytes: Buffer.concat(chunks, total)};
}

export function preflightCheckout({cwd = process.cwd(), base = null, head = null, title = '', body = '', repo = null, prNumber = null,
  policyFile = null, noPolicy = false, requireLinkedIssue = false, env = process.env} = {}) {
  const root = findRepoRoot(cwd) ?? cwd;
  const r = collectGitDiff({cwd, base, head, env, maxBytes: MAX_DIFF_BYTES, policy: !noPolicy && policyFile === null});
  if (r.error) fail('git_failed', r.error);
  let policy = null, policySource = null, policyPath = null;
  if (!noPolicy) {
    const p = policyFile === null ? r.policy : readPolicyFile(root, policyFile);
    if (p.error) fail('policy_unreadable', `${p.source}: ${READ_ERRORS[p.error]}`);
    policy = p.text;
    policySource = p.source;
    policyPath = policyFile === null ? 'AGENTS.md' : repoPath(root, path.resolve(policyFile));
  }
  let slug = repo === null ? null : cleanRepo(repo);
  if (slug === null) { try { const d = detectGithubRepo(root); slug = d ? cleanRepo(d) : null; } catch { slug = null; } }
  return evaluatePreflight({diff: r.diff, title, body, repo: slug, prNumber, policy, policySource, policyPath,
    knownAiConfigRoots: r.roots, origin: cleanOrigin(env.GITBILLS_ORIGIN), allowEmpty: true, requireLinkedIssue});
}
