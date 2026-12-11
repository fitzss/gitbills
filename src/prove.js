import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn, spawnSync} from 'node:child_process';
import {AUTO_BASES, detectGithubRepo, findExecutable, findRepoRoot, preflightCheckout, runGit} from './local.js';
import {resolveSandboxMode, validateRoBinds, wrapBwrapCommand} from './sandbox.js';
import {RULES} from './scan.js';
import {cleanRepo} from './vouch.js';
import {decodeUtf8, displayText, fail, hasLoneSurrogate, mdCode} from './text.js';
import {UVX_COMMAND} from './version.js';

export const PROOF_PROTOCOL = 'gitbills-proof/1';
const WIN = process.platform === 'win32';

export function classifyProofFiles(paths, testFiles = null) {
  const isTest = p => (testFiles?.length ? testFiles.includes(p) : /(?:^|\/)(?:tests?|__tests__|specs?|mdtest|testdata|benches)\//i.test(p)
    || /[._-](?:tests?|specs?)\.[A-Za-z0-9]+$|^test_[^/]+\.[A-Za-z0-9]+$|^conftest\.py$/i.test(p.split('/').pop()));
  return {test_files: paths.filter(isTest), impl_files: paths.filter(p => !isTest(p))};
}

const NONE_ATTR_RE = /AttributeError:[ \t]*['"]NoneType['"][ \t]+object[ \t]+has[ \t]+no[ \t]+attribute\b/g;
const ASSERT_FAIL_RE = /\bAssertionError\b|\bDID NOT RAISE\b|\bERR_ASSERTION\b/;
const MISSING_SYM_RE = /\b(?:ImportError|ModuleNotFoundError|SyntaxError|IndentationError|TabError|NameError)\b|\bERROR collecting\b|does not provide an export named|node:internal\/modules\/(?:esm|cjs)\/|\bERR_MODULE_NOT_FOUND\b|\bCannot find module\b|\bReferenceError:[ \t]+\S+[ \t]+is not defined\b|\bundefined:[ \t]+[A-Za-z_]|\bcannot find (?:function|value|type|struct|module)\b/;
const COLLECT_EXIT2_RE = /\bERROR collecting\b|\bInterrupted:[ \t]+\d+[ \t]+errors?[ \t]+during[ \t]+collection\b|\[build failed\]|\[setup failed\]|\bpytest: error:/i;

export function classifyFailBeforeKind(exitCode, excerpt = '') {
  if (!Number.isInteger(exitCode) || exitCode === 0) return null;
  const txt = typeof excerpt === 'string' ? excerpt : '';
  const hasAssert = ASSERT_FAIL_RE.test(txt);
  if (exitCode === 2 && (COLLECT_EXIT2_RE.test(txt) || (!hasAssert && !/\bFAIL:/i.test(txt)))) {
    return 'collection_or_symbol_missing';
  }
  const hasAttrMissing = /\bAttributeError\b/.test(txt.replace(NONE_ATTR_RE, ''));
  if ((MISSING_SYM_RE.test(txt) || hasAttrMissing) && !hasAssert) {
    return 'collection_or_symbol_missing';
  }
  return 'behavior_or_assertion';
}

const RUNNER_ONLY_RE = /(?:^|\/)(?:sitecustomize\.py|usercustomize\.py|[^/]+\.pth|\.?pytest\.ini|tox\.ini)$/i;
const SHARED_PYTEST_CFG_RE = /(?:^|\/)(?:pyproject\.toml|setup\.cfg)$/i;
const PYTEST_SEC_RE = /^\[[ \t]*(?:tool\.pytest(?:\.[^\]]+)?|tool:pytest|pytest|testenv(?::[^\]]+)?)[ \t]*\]/i;
const ANY_SEC_RE = /^\[[ \t]*[A-Za-z0-9_.:-]+[ \t]*\]/;
const PYTEST_OPT_RE = /^[ \t]*(?:tool\.pytest\b|(?:addopts|testpaths|python_files|python_classes|python_functions|norecursedirs|collect_ignore|collect_ignore_glob|xfail_strict|usefixtures|required_plugins|junit_family|console_output_style|asyncio_mode)[ \t]*=|["'](?:--ignore(?:=|-glob)|--deselect|-p[ \t]+no:|--override-ini|-o[ \t]+|(?:-[A-Za-z]*[km]|--markers)[ \t]+))/i;
const PYTEST_HOOK_DEF_RE = /^([ \t]*)(?:async[ \t]+)?def[ \t]+pytest_(?:collection_modifyitems|runtest_makereport|sessionfinish|runtest_protocol|runtest_call|pyfunc_call|ignore_collect|cmdline_main|unconfigure|exception_interact)\b/;
const PYTEST_HOOK_STMT_RE = /(?:^[ \t]*(?:async[ \t]+)?def[ \t]+pytest_(?:collection_modifyitems|runtest_makereport|sessionfinish|runtest_protocol|runtest_call|pyfunc_call|ignore_collect|cmdline_main|unconfigure|exception_interact)\b|(?:^|[^A-Za-z0-9_])os\._exit[ \t]*\(|(?:^|[^A-Za-z0-9_])pytest\.exit[ \t]*\([ \t]*(?:['"][^'"]*['"][ \t]*,[ \t]*)?(?:returncode[ \t]*=[ \t]*)?0[ \t]*\)|\.(?:exitstatus)[ \t]*=[ \t]*0\b|\.(?:outcome)[ \t]*=[ \t]*['"]passed['"])/;
const HUNK_HDR_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/;
const indentLen = s => /^[ \t]*/.exec(s)[0].replace(/\t/g, '    ').length;
const cleanHdrPath = raw => {
  const s = String(raw ?? '').split('\t', 1)[0].trim().replace(/^"(.*)"$/, '$1');
  return !s || s === '/dev/null' ? null : s.replace(/^[ab]\//, '') || null;
};

export function extractPytestConfigSection(rawText) {
  if (typeof rawText !== 'string' || !rawText) return '';
  const out = [];
  let inSec = false;
  for (const raw of rawText.replace(/\r\n/g, '\n').split('\n')) {
    const t = raw.trim();
    if (!t || t.startsWith('#') || t.startsWith(';')) continue;
    if (ANY_SEC_RE.test(t)) {
      inSec = PYTEST_SEC_RE.test(t);
      if (inSec) out.push(t);
      continue;
    }
    if (inSec || /^[ \t]*tool\.pytest\b/i.test(raw)) out.push(t);
  }
  return out.join('\n');
}

export function auditRunnerAndHooks(diffText, testPathSet = null) {
  const lines = String(diffText ?? '').replace(/\r\n/g, '\n').split('\n');
  const checked = [], findings = [];
  const markChecked = p => { if (p && !checked.includes(p)) checked.push(p); };
  const isTestOrConftest = p => Boolean(p) && (testPathSet ? testPathSet.has(p) : classifyProofFiles([p]).test_files.length > 0);
  let curPath = null, oldP = null, newP = null, oldRem = 0, newRem = 0, nextLine = 0, inHunk = false;
  let inPytestSec = false, inHook = false, hookIndent = -1, flaggedCfg = false, flaggedHook = false, pendingRunnerOnly = false;
  const flushRunnerOnly = () => {
    if (pendingRunnerOnly && curPath) {
      markChecked(curPath);
      findings.push({path: curPath, rule: 'runner_config_tampering', line: null, detail: `modified runner config/startup file ${curPath}`});
      pendingRunnerOnly = false;
    }
  };
  const startFile = (op, np) => {
    flushRunnerOnly();
    oldP = op; newP = np; curPath = np || op || null;
    inHunk = false; oldRem = 0; newRem = 0; inPytestSec = false; inHook = false; hookIndent = -1;
    flaggedCfg = false; flaggedHook = false;
    pendingRunnerOnly = Boolean(curPath && RUNNER_ONLY_RE.test(curPath));
  };

  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    if (inHunk && (oldRem > 0 || newRem > 0)) {
      const c = ln[0], txt = ln.slice(1), t = txt.trim();
      if (c === '+' || c === '-' || c === ' ' || (ln === '' && i < lines.length - 1)) {
        if (pendingRunnerOnly && curPath && (c === '+' || c === '-')) {
          markChecked(curPath);
          findings.push({path: curPath, rule: 'runner_config_tampering', line: c === '+' ? nextLine : null, detail: `modified runner config/startup file ${curPath}`});
          pendingRunnerOnly = false;
          flaggedCfg = true;
        }
        if (curPath && SHARED_PYTEST_CFG_RE.test(curPath) && !flaggedCfg) {
          if (c === ' ' || ln === '') {
            if (ANY_SEC_RE.test(t)) inPytestSec = PYTEST_SEC_RE.test(t);
          } else if (ANY_SEC_RE.test(t)) {
            inPytestSec = PYTEST_SEC_RE.test(t);
            if (inPytestSec) {
              markChecked(curPath);
              findings.push({path: curPath, rule: 'runner_config_tampering', line: c === '+' ? nextLine : null, detail: `${c}${t.slice(0, 80)}`});
              flaggedCfg = true;
            }
          } else if (t && !t.startsWith('#') && !t.startsWith(';') && (inPytestSec || PYTEST_OPT_RE.test(txt))) {
            markChecked(curPath);
            findings.push({path: curPath, rule: 'runner_config_tampering', line: c === '+' ? nextLine : null, detail: `${c}${t.slice(0, 80)}`});
            flaggedCfg = true;
          }
        }
        if (curPath && isTestOrConftest(curPath) && !flaggedHook) {
          if (c === ' ' || ln === '') {
            const hm = PYTEST_HOOK_DEF_RE.exec(txt);
            if (hm) { inHook = true; hookIndent = indentLen(hm[1]); }
            else if (inHook && t && !t.startsWith('#') && !t.startsWith('@') && indentLen(txt) <= hookIndent) inHook = false;
          } else if (c === '+' && t && !t.startsWith('#')) {
            const hm = PYTEST_HOOK_DEF_RE.exec(txt);
            if (hm) {
              inHook = true; hookIndent = indentLen(hm[1]);
              markChecked(curPath);
              findings.push({path: curPath, rule: 'pytest_hook_tampering', line: nextLine, detail: `+${t.slice(0, 80)}`});
              flaggedHook = true;
            } else if (PYTEST_HOOK_STMT_RE.test(txt)) {
              markChecked(curPath);
              findings.push({path: curPath, rule: 'pytest_hook_tampering', line: nextLine, detail: `+${t.slice(0, 80)}`});
              flaggedHook = true;
            } else if (inHook) {
              if (indentLen(txt) > hookIndent) {
                markChecked(curPath);
                findings.push({path: curPath, rule: 'pytest_hook_tampering', line: nextLine, detail: `+${t.slice(0, 80)}`});
                flaggedHook = true;
              } else if (!t.startsWith('@')) inHook = false;
            }
          }
        }
        if (c === '+') { nextLine++; newRem--; }
        else if (c === '-') { oldRem--; }
        else { nextLine++; oldRem--; newRem--; }
        continue;
      }
      if (ln.startsWith('\\')) continue;
      inHunk = false;
    }
    if (ln.startsWith('diff --git ')) {
      const m = /^diff --git a\/(.+?) b\/(.+)$/.exec(ln);
      startFile(m ? m[1] : null, m ? m[2] : null);
      continue;
    }
    if (ln.startsWith('--- ') && i + 1 < lines.length && lines[i + 1].startsWith('+++ ')) {
      const op = cleanHdrPath(ln.slice(4));
      if (!curPath || inHunk) startFile(op, null);
      else { oldP = op || oldP; curPath = newP || oldP || curPath; pendingRunnerOnly = Boolean(curPath && RUNNER_ONLY_RE.test(curPath)); }
      continue;
    }
    if (ln.startsWith('+++ ')) {
      newP = cleanHdrPath(ln.slice(4)) || newP;
      curPath = newP || oldP || curPath;
      pendingRunnerOnly = Boolean(curPath && RUNNER_ONLY_RE.test(curPath)) && !flaggedCfg;
      continue;
    }
    const hm = HUNK_HDR_RE.exec(ln);
    if (hm) {
      oldRem = hm[2] === undefined ? 1 : Number(hm[2]);
      nextLine = Number(hm[3]);
      newRem = hm[4] === undefined ? 1 : Number(hm[4]);
      const tail = (hm[5] || '').trim();
      inPytestSec = PYTEST_SEC_RE.test(tail);
      inHook = PYTEST_HOOK_DEF_RE.test(tail);
      hookIndent = inHook ? 0 : -1;
      inHunk = true;
    }
  }
  flushRunnerOnly();
  return {checked, findings};
}

export function isZeroTestsOutput(excerpt, _exitCode = null) {
  if (typeof excerpt !== 'string' || !excerpt) return false;
  if (/\bcollected 0 items\b|\bno tests ran in\b/i.test(excerpt)) return true;
  if (/\bRan 0 tests in\b/i.test(excerpt)) return true;
  if (/(?:^|\n)(?:\u2139|\[U\+2139\]|#|[ \t])*tests 0(?:\b|[ \t\r\n]|$)/i.test(excerpt)) return true;
  if (/testing:[ \t]+warning:[ \t]+no tests to run/i.test(excerpt)) return true;
  if (/\[no test files\]|\[no tests to run\]/i.test(excerpt)) {
    const lines = excerpt.split(/\r?\n/);
    const hasRealOk = lines.some(l => /^ok[ \t]+\S+[ \t]+(?:[0-9]|\(cached\))/i.test(l)
      && !/\[no test files\]|\[no tests to run\]/i.test(l));
    if (!hasRealOk) return true;
  }
  if (/\brunning 0 tests\b/i.test(excerpt) && !/\brunning [1-9][0-9]* tests?\b/i.test(excerpt)) return true;
  return false;
}

export function detectProveCommand(cwd, env = process.env) {
  const dir = typeof cwd === 'string' && cwd.trim() ? cwd : process.cwd();
  const has = name => { try { return fs.existsSync(path.join(dir, name)); } catch { return false; } };
  const hasPyTests = rel => {
    try {
      const full = path.join(dir, rel);
      for (const e of fs.readdirSync(full, {withFileTypes: true})) {
        if (e.isFile() && (/^test_.*\.py$/i.test(e.name) || /_test\.py$/i.test(e.name))) return true;
        if (e.isDirectory()) {
          for (const sub of fs.readdirSync(path.join(full, e.name), {withFileTypes: true})) {
            if (sub.isFile() && (/^test_.*\.py$/i.test(sub.name) || /_test\.py$/i.test(sub.name))) return true;
          }
        }
      }
    } catch { /* missing or unreadable */ }
    return false;
  };
  if (has('package.json')) {
    try {
      const pkg = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8'));
      const scripts = pkg !== null && typeof pkg === 'object' && !Array.isArray(pkg)
        && pkg.scripts !== null && typeof pkg.scripts === 'object' && !Array.isArray(pkg.scripts)
        ? pkg.scripts : null;
      if (scripts) {
        for (const [key, cmd] of [['test', 'npm test'], ['test:unit', 'npm run test:unit'], ['test:specs', 'npm run test:specs']]) {
          const val = typeof scripts[key] === 'string' ? scripts[key].trim() : '';
          if (val && !/no test specified/i.test(val)) {
            return {command: cmd, ecosystem: 'javascript'};
          }
        }
      }
    } catch { /* fall through */ }
    if (has('test') || has('tests')) return {command: 'node --test', ecosystem: 'javascript'};
  }
  if (has('Cargo.toml')) return {command: 'cargo test', ecosystem: 'rust'};
  if (has('go.mod')) return {command: 'go test ./...', ecosystem: 'go'};
  if (has('pyproject.toml') || has('pytest.ini') || has('setup.cfg') || has('setup.py') || has('requirements.txt')
    || hasPyTests('tests') || hasPyTests('python/tests')) {
    const pyTest = findExecutable('pytest', env);
    if (pyTest) return {command: 'pytest -q', ecosystem: 'python'};
    const testDir = has('python/tests') ? 'python/tests' : 'tests';
    const pyPrefix = has('python/src') ? 'PYTHONPATH=python/src ' : (has('python') ? 'PYTHONPATH=python ' : '');
    return {command: `${pyPrefix}python3 -m unittest discover -s ${testDir}`, ecosystem: 'python'};
  }
  return null;
}

const SECRET_RES = [/-----BEGIN [A-Z0-9 ]*PRIVATE KEY[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)/g,
  ...RULES.filter(r => r.rule === 'secret_leak').map(r => new RegExp(r.pattern.replace('(?:^|[^', '(?<!['), `${r.flags}g`))];
const redact = (text, values) => SECRET_RES.reduce((t, re) => t.replace(re, '[REDACTED]'),
  values.filter(v => v.length > 7).sort((a, b) => b.length - a.length).reduce((t, v) => t.split(v).join('[REDACTED]'), text));
const plain = s => s.replace(/[\t-\r]/g, ' ').replace(/[\0-\x1f\x7f-\x9f]/g, '')
  .replace(/[^ -~]/gu, c => `[U+${c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}]`).trim();
const sys32 = (env, exe) => path.join(env.SystemRoot ?? env.SYSTEMROOT ?? 'C:\\Windows', 'System32', exe);

function runStage([file, args, verbatim], cwd, env, ms, secrets) {
  return new Promise(resolve => {
    const t0 = performance.now();
    let out = Buffer.alloc(0), timedOut = false, stopped = false, child, timer;
    const kill = () => {
      if (WIN) spawnSync(sys32(env, 'taskkill.exe'), ['/T', '/F', '/PID', `${child.pid}`], {stdio: 'ignore', windowsHide: true});
      else try { process.kill(-child.pid, 'SIGKILL'); } catch { /* gone */ }
    };
    const stop = () => { stopped = true; kill(); };
    const end = code => {
      clearTimeout(timer);
      process.off('SIGINT', stop);
      const text = redact(decodeUtf8(out).replace(/\x1b(?:\[[0-?]*[ -\/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])/g, ''), secrets)
        .split(/\r\n|\r|\n/).map(plain).filter(Boolean).join('\n');
      resolve(stopped ? null : {exit_code: timedOut ? null : code, timed_out: timedOut, duration_ms: Math.round(performance.now() - t0),
        excerpt: text.length > 600 ? `...${text.slice(-597)}` : text});
    };
    const failed = () => end(127);
    try {
      child = spawn(file, args, {cwd, env, shell: false, detached: !WIN, windowsHide: true, windowsVerbatimArguments: verbatim, stdio: ['ignore', 'pipe', 'pipe']});
    } catch { return failed(); }
    timer = setTimeout(() => { timedOut = true; kill(); child.stdout.destroy(); child.stderr.destroy(); }, ms);
    process.on('SIGINT', stop);
    const keep = b => { out = Buffer.concat([out, b]).subarray(-65_536); };
    child.stdout.on('data', keep);
    child.stderr.on('data', keep);
    child.on('error', failed).on('exit', () => WIN || kill()).on('close', (code, sig) => end(code ?? 128 + (os.constants.signals[sig] ?? 0)));
  });
}
export function scrubProveEnv(env = process.env) {
  const clean = {}, secrets = [];
  for (const [k, v] of Object.entries(env)) {
    if (/(?:TOKEN|SECRET(?:_KEY)?|ACCESS_KEY|PRIVATE_KEY|API_?KEY|PASSWORD|PASSWD|PASSPHRASE|CREDENTIALS?)$/i.test(k)) secrets.push(String(v));
    else if (!/^GIT_/i.test(k)) clean[k] = v;
  }
  return {clean, secrets};
}

export function buildProveLaunch(command, shellCommand, dir, searchEnv) {
  const cmd = sys32(searchEnv, 'cmd.exe');
  if (shellCommand !== null) return WIN ? [cmd, ['/d', '/s', '/c', `"${shellCommand}"`], true] : ['/bin/sh', ['-c', shellCommand]];
  const [name, ...args] = command;
  const file = /[\\/]/.test(name) ? path.resolve(dir, name) : findExecutable(name, searchEnv, [],
    WIN && !/\.(?:com|exe|bat|cmd)$/i.test(name) ? ['.com', '.exe', '.bat', '.cmd'] : ['']) ?? fail('usage', `${displayText(name, 60)} was not found on PATH.`);
  return !WIN || !/\.(?:bat|cmd)$/i.test(file) ? [file, args] : [file, ...args].some(a => /["%!\r\n]/.test(a))
    ? fail('invalid_field', 'A .bat or .cmd program cannot take ", %, ! or a line break.')
    : [cmd, ['/d', '/s', '/v:off', '/c', `"${[file, ...args].map(a => `"${a.replace(/\\+$/, '$&$&')}"`).join(' ')}"`], true];
}
export {redact as redactProveOutput, plain as plainProveText, runStage as runProveStage};

export async function proveCheckout({cwd = process.cwd(), base = null, head: headOption = null, command = null, shellCommand = null,
  testFiles = null, timeout = 120, repo = null, env = process.env, alwaysRunPassAfter = false, bugFix = false,
  sandbox = 'none', roBinds = []} = {}) {
  const bad = m => fail('invalid_field', m);
  const ok = (s, n) => typeof s === 'string' && s.trim() !== '' && s.length <= n && !s.includes('\0') && !hasLoneSurrogate(s);
  if (shellCommand === null ? !(Array.isArray(command) && command.length && command.length <= 32 && command.every(a => ok(a, 512)))
    : command !== null || !ok(shellCommand, 8192)) bad('command must be 1 to 32 strings of 1 to 512 characters: the program, then its arguments.');
  if (!(Number.isSafeInteger(timeout) && timeout >= 1 && timeout <= 600)) bad('timeout must be 1 to 600 seconds.');
  if (testFiles !== null && !(Array.isArray(testFiles) && testFiles.length <= 64 && testFiles.every(p => ok(p, 4096)))) bad('test_files must be at most 64 paths.');
  const revSyntax = r => typeof r === 'string' && /^[A-Za-z0-9_@][A-Za-z0-9._\/@{}~^+-]{0,254}$/.test(r) && !r.includes('..');
  const bases = base === null ? [...AUTO_BASES, 'main'] : [base];
  if (!bases.every(revSyntax)) {
    bad('base must name one git revision.');
  }
  if (headOption !== null && !revSyntax(headOption)) {
    bad('head must name one git revision.');
  }
  const named = testFiles?.map(p => p.replace(/\\/g, '/').replace(/^(?:\.\/)+/, '')) ?? null;
  const root = findRepoRoot(cwd) ?? cwd;
  let slug = repo === null ? null : cleanRepo(repo);
  if (slug === null) { try { slug = cleanRepo(detectGithubRepo(root)); } catch { slug = null; } }
  const {clean, secrets} = scrubProveEnv(env);
  const shown = displayText(plain(redact(shellCommand ?? command.join(' '), secrets)), 500);
  const cleanRoBinds = validateRoBinds(roBinds);
  const resolvedSandbox = resolveSandboxMode(sandbox, clean);
  const sandboxMode = resolvedSandbox === 'bwrap' ? 'bwrap-no-net' : 'worktree';

  const git = findExecutable('git', clean, [cwd, root, process.cwd()]) ?? fail('git_failed', 'git was not found on PATH (outside this checkout).');
  const g = (args, o) => runGit(git, args, {cwd: root, env: clean, ...o});
  const sha = args => { const r = g(args); const s = r.ok ? decodeUtf8(r.bytes).trim() : ''; return /^[0-9a-f]{40,64}$/.test(s) ? s : null; };
  const rev = ref => sha(['rev-parse', '--verify', '--quiet', '--end-of-options', `${ref}^{commit}`]);
  const head = headOption === null
    ? (rev('HEAD') ?? fail('git_failed', 'No commit here: run this in a git checkout.'))
    : (rev(headOption) ?? fail('git_failed', `${headOption} is not a commit here: fetch it.`));
  let baseRef;
  if (base === null && headOption !== null) {
    baseRef = bases.find(b => { const c = rev(b); return c && sha(['merge-base', c, head]) !== head; })
      ?? (rev(`${head}~1`) ? `${head}~1` : bases.find(rev));
    if (!baseRef) fail('git_failed', 'No upstream, origin, main or parent commit: pass a base.');
  } else {
    baseRef = bases.find(rev) ?? fail('git_failed', base === null ? 'No upstream, origin or main branch: pass a base.' : `${base} is not a commit here: fetch it.`);
  }
  const baseSha = rev(baseRef);
  const mb = sha(['merge-base', baseSha, head]) ?? fail('git_failed', `HEAD and ${baseRef} share no commit.`);
  const d = g(['diff', '--raw', '-z', '--no-renames', mb, head, '--']);
  if (!d.ok) fail('git_failed', 'git diff failed.');
  const deleted = new Map(), f = decodeUtf8(d.bytes).split('\0');
  for (let i = 0; i + 1 < f.length; i += 2) deleted.set(f[i + 1], f[i].endsWith(' D'));
  for (const p of named ?? []) if (!deleted.has(p)) bad(`${displayText(p, 200)} is not a file this change touches.`);
  const {test_files, impl_files} = classifyProofFiles([...deleted.keys()], named);

  const mdFiles = a => a.slice(0, 8).map(p => mdCode(plain(p), 120)).join(', ') + (a.length > 8 ? `, \`+${a.length - 8} more\`` : '');
  const maxTicks = s => (s.match(/`+/g) ?? []).reduce((m, x) => Math.max(m, x.length), 0);
  const codeSpan = s => {
    const t = '`'.repeat(maxTicks(s) + 1);
    const pad = s.startsWith('`') || s.endsWith('`') ? ' ' : '';
    return `${t}${pad}${s}${pad}${t}`;
  };
  const sec = ms => { const t = Math.floor(((ms ?? 0) + 50) / 100); return `${Math.floor(t / 10)}.${t % 10}s`; };
  const tail = s => (s?.excerpt ? s.excerpt.split('\n').filter(Boolean).slice(-3) : []);
  const proof = (verdict, pr = null, fb = null, pa = null) => {
    const fbKind = fb && !fb.timed_out ? classifyFailBeforeKind(fb.exit_code, fb.excerpt) : null;
    const st = s => (!s ? 'not run' : s.timed_out ? 'timeout' : `exit ${s.exit_code}`);
    const pf = pr && {verdict: pr.verdict, risk_grade: pr.risk_grade, signal_count: pr.signal_count, slop_score: pr.slop_score};
    const headLine = `**GitBills Execution Proof (\`${PROOF_PROTOCOL}\`):** \`${verdict.toUpperCase()}\` at commit \`${head.slice(0, 12)}\` `
      + `on base \`${baseSha.slice(0, 12)}\` | Fail-before \`${st(fb)}\` -> Pass-after \`${st(pa)}\` | Security `
      + (pf ? `\`${pf.risk_grade}\` (${pf.signal_count} signal${pf.signal_count === 1 ? '' : 's'})` : '`not run`');
    const repro = `${UVX_COMMAND} prove --base ${baseRef} ${shellCommand !== null ? `--test ${JSON.stringify(shown)}` : `-- ${shown}`}`;
    const fbTail = tail(fb), paTail = tail(pa);
    const excerptLines = [
      ...(fbTail.length ? [`# fail-before (${st(fb)}, ${sec(fb.duration_ms)})`, ...fbTail] : []),
      ...(paTail.length ? [`# pass-after (${st(pa)}, ${sec(pa.duration_ms)})`, ...paTail] : []),
    ];
    const fence = '`'.repeat(Math.max(3, maxTicks(excerptLines.join('\n')) + 1));
    const details = verdict !== 'proven' ? '' : [
      `<details><summary>Execution details &amp; reproduction (${PROOF_PROTOCOL})</summary>`,
      '',
      `- Test files (\`${test_files.length}\`): ${mdFiles(test_files)}`,
      `- Implementation files (\`${impl_files.length}\`): ${mdFiles(impl_files)}`,
      ...(fbKind === 'collection_or_symbol_missing' ? [`- Fail-before kind: \`${fbKind}\``] : []),
      `- Reproduce: ${codeSpan(repro)}`,
      ...(slug ? [`- Queue & receipt: https://gitbills.com/${slug}`] : []),
      ...(excerptLines.length ? ['', `${fence}text`, ...excerptLines, fence] : []),
      '',
      '</details>',
    ].join('\n');
    return {protocol: PROOF_PROTOCOL, verdict, exit_code: verdict === 'proven' ? 0 : /^(?:empty|no_)/.test(verdict) ? 2 : 1, base_ref: baseRef,
      base_sha: baseSha, merge_base_sha: mb, head_sha: head, diff_sha256: pr?.diff_sha256 ?? null, repo: slug, test_command: shown, test_files,
      impl_files, fail_before: fb, fail_before_kind: fbKind, pass_after: pa, preflight: pf, sandbox_mode: sandboxMode,
      markdown_receipt: details ? `${headLine}\n${details}` : headLine};
  };
  if (!deleted.size) return proof('empty_diff');
  if (!test_files.length) return proof('no_test_changes');
  if (!impl_files.length) return proof('no_impl_changes');
  const pr = preflightCheckout({cwd, base: baseSha, head: headOption === null ? null : head, repo: slug, env: clean});
  if (!pr.ok) return proof('blocked_preflight', pr);
  const rawPatch = g(['diff', '--no-ext-diff', '--no-textconv', '--no-color', mb, head, '--']);
  if (rawPatch.ok && auditRunnerAndHooks(decodeUtf8(rawPatch.bytes), new Set(test_files)).findings.length > 0) {
    return proof('test_tampering', pr);
  }
  for (const cfgPath of [...deleted.keys()].filter(p => SHARED_PYTEST_CFG_RE.test(p))) {
    const bBlob = g(['cat-file', 'blob', `${mb}:${cfgPath}`]), hBlob = deleted.get(cfgPath) ? null : g(['cat-file', 'blob', `${head}:${cfgPath}`]);
    const bSec = bBlob.ok ? extractPytestConfigSection(decodeUtf8(bBlob.bytes)) : '';
    const hSec = hBlob?.ok ? extractPytestConfigSection(decodeUtf8(hBlob.bytes)) : '';
    if (bSec !== hSec) return proof('test_tampering', pr);
  }

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-prove-'));
  const dir = path.join(tmp, path.relative(root, path.resolve(cwd)));
  const wt = (args, pre) => runGit(git, args, {cwd: tmp, env: clean, pre, extraEnv: {GIT_LITERAL_PATHSPECS: '1'}}).ok;
  const must = (...args) => wt(args) || fail('git_failed', `git ${args[0]} failed in the temporary worktree.`);
  const cmd = sys32(clean, 'cmd.exe');
  let launch;
  const run = async () => {
    fs.mkdirSync(dir, {recursive: true});
    const runEnv = {...clean, CI: '1', GIT_TERMINAL_PROMPT: '0', NO_COLOR: '1'};
    delete runEnv.NODE_TEST_CONTEXT;
    return (await runStage(launch, dir, runEnv, timeout * 1000, secrets))
      ?? fail('interrupted', 'Interrupted: the test command was stopped.');
  };
  try {
    const extraPathDirs = [];
    for (const rb of cleanRoBinds) {
      const binSub = path.join(rb, 'bin');
      try { if (fs.statSync(binSub).isDirectory()) extraPathDirs.push(binSub); } catch { /* no bin */ }
      extraPathDirs.push(rb);
    }
    const searchEnv = extraPathDirs.length
      ? {...clean, PATH: [...extraPathDirs, clean.PATH ?? clean.Path ?? ''].filter(Boolean).join(path.delimiter)}
      : clean;
    if (resolvedSandbox === 'bwrap') {
      let innerArgv;
      if (shellCommand !== null) innerArgv = ['/bin/sh', '-c', shellCommand];
      else {
        const [name, ...args] = command;
        const file = /[\\/]/.test(name)
          ? path.resolve(dir, name)
          : findExecutable(name, searchEnv, [], ['']) ?? fail('usage', `${displayText(name, 60)} was not found on PATH.`);
        innerArgv = [file, ...args];
      }
      const wrapped = wrapBwrapCommand(innerArgv, {
        worktreeDir: tmp,
        chdir: dir,
        roBinds: cleanRoBinds,
        extraPathDirs,
        envVars: {CI: '1'},
        env: clean,
      });
      launch = [wrapped[0], wrapped.slice(1)];
    } else {
      launch = buildProveLaunch(command, shellCommand, dir, searchEnv);
    }
    if (!g(['worktree', 'add', '--detach', tmp, mb]).ok) fail('git_failed', 'git worktree add failed.');
    const gone = test_files.filter(p => deleted.get(p)), kept = test_files.filter(p => !deleted.get(p));
    if (gone.length) must('rm', '-q', '-f', '--', ...gone);
    if (kept.length) must('checkout', head, '--', ...kept);
    const fb = await run();
    const fbZero = (fb.exit_code === 0 || fb.exit_code === 5) && isZeroTestsOutput(fb.excerpt, fb.exit_code);
    if (!alwaysRunPassAfter) {
      if (fb.timed_out) return proof('timeout_before', pr, fb);
      if (fb.exit_code === 0) return proof(fbZero ? 'no_tests_executed' : 'tautological_test', pr, fb);
    }
    must('reset', '-q', '--hard', mb === baseSha ? head : baseSha);
    must('clean', '-fdq');
    if (mb !== baseSha && !wt(['merge', '-q', '--no-commit', '--no-ff', head], ['-c', 'user.name=gitbills', '-c', 'user.email=gitbills@localhost',
      '-c', 'rerere.enabled=false'])) {
      wt(['merge', '--abort']);
      return proof(fb.timed_out ? 'timeout_before' : fb.exit_code === 0 ? (fbZero ? 'no_tests_executed' : 'tautological_test') : 'merge_conflict', pr, fb);
    }
    const pa = await run();
    const paZero = (pa.exit_code === 0 || pa.exit_code === 5) && isZeroTestsOutput(pa.excerpt, pa.exit_code);
    if (fb.timed_out) return proof('timeout_before', pr, fb, pa);
    if (paZero || (fb.exit_code === 0 && fbZero)) return proof('no_tests_executed', pr, fb, pa);
    if (fb.exit_code === 0) return proof('tautological_test', pr, fb, pa);
    if (pa.timed_out) return proof('timeout_after', pr, fb, pa);
    if (pa.exit_code !== 0) return proof('fix_failed', pr, fb, pa);
    if (bugFix && classifyFailBeforeKind(fb.exit_code, fb.excerpt) === 'collection_or_symbol_missing') {
      return proof('collection_or_symbol_missing', pr, fb, pa);
    }
    return proof('proven', pr, fb, pa);
  } finally {
    g(['worktree', 'remove', '--force', tmp]);
    try { fs.rmSync(tmp, {recursive: true, force: true, maxRetries: 3, retryDelay: 100}); } catch { /* pruned below */ }
    g(['worktree', 'prune']);
  }
}

export async function provePullRequest(opts = {}) {
  return proveCheckout({
    cwd: opts.cwd ?? opts.repoDir ?? opts.repo_dir ?? process.cwd(),
    base: opts.base ?? null,
    head: opts.head ?? null,
    command: opts.command ?? null,
    shellCommand: opts.shellCommand ?? opts.shell_command ?? opts.testCmd ?? opts.test_cmd ?? null,
    testFiles: opts.testFiles ?? opts.test_files ?? null,
    timeout: opts.timeout ?? 120,
    repo: opts.repo ?? null,
    env: opts.env ?? process.env,
    alwaysRunPassAfter: Boolean(opts.alwaysRunPassAfter ?? opts.always_run_pass_after),
    bugFix: Boolean(opts.bugFix ?? opts.bug_fix),
    sandbox: opts.sandbox ?? 'none',
    roBinds: opts.roBinds ?? opts.ro_binds ?? [],
  });
}

export function formatProofTerminal(r) {
  const list = a => a.slice(0, 8).map(p => displayText(p, 120)).join(', ') + (a.length > 8 ? ` +${a.length - 8}` : '') || 'none';
  return [r.markdown_receipt.split('\n')[0].replace(/\*\*|`/g, ''), `  Test files: ${list(r.test_files)}`, `  Implementation files: ${list(r.impl_files)}`,
    ...(r.fail_before_kind === 'collection_or_symbol_missing' ? [`  Fail-before kind: ${r.fail_before_kind}`] : []),
    ...[['Fail-before', r.fail_before], ['Pass-after', r.pass_after]].flatMap(([n, s]) => (s ? [`  ${n}:`, ...s.excerpt.split('\n')
      .map(l => `    | ${l}`)] : []))].join('\n');
}
