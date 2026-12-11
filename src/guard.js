import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {MAX_DIFF_BYTES, isDocPath, isUnsafePath, parseDiff} from './diff.js';
import {HOOK_TYPES, resolveHooksDir} from './hook.js';
import {assertSafeTargetPath} from './init.js';
import {AUTO_BASES, findExecutable, findRepoRoot, runGit, safeReadFile} from './local.js';
import {auditRunnerAndHooks, buildProveLaunch, classifyFailBeforeKind, classifyProofFiles, detectProveCommand, extractPytestConfigSection, isZeroTestsOutput, plainProveText, redactProveOutput, runProveStage, scrubProveEnv} from './prove.js';
import {SKIP_RE, isAiArtifact, isDocFile} from './slop.js';
import {decodeUtf8, displayText, fail} from './text.js';
import {VERSION} from './version.js';

export const GUARD_PROTOCOL = 'gitbills-guard/1';
export const GUARD_HOOK_MARKER = '# gitbills-managed-guard-hook/1';
export const GUARD_AGENTS_START = '<!-- gitbills-guard:start -->';
export const GUARD_AGENTS_END = '<!-- gitbills-guard:end -->';

const EXTS = process.platform === 'win32' ? ['.com', '.exe', '.bat', '.cmd'] : [''];
const MARKER_RE = /(?:^|\r?\n)# gitbills-managed-guard-hook\/1(?:\r?\n|$)/;
const AGENTS_RE = /\n*<!-- gitbills-guard:start -->[\s\S]*?<!-- gitbills-guard:end -->\n*/;
const COND_SKIP_RE = /(?:skipif|skipIf)[ \t]*\((?![ \t]*(?:condition[ \t]*=[ \t]*)?(?:True|1)[ \t]*[,)])|skipUnless[ \t]*\((?![ \t]*(?:False|0)[ \t]*[,)])/;
const IGNORE_LINE_RE = /^[ \t]*(?:\/\/|#|\/\*|\*[ \t]|import\b|from\b|(?:const|let|var)[ \t]+assert\b)/;
const ASSERT_RE = /(?:^|[^A-Za-z0-9_.])(?:assert(?:\.[A-Za-z_]\w*|[ \t]*\(|\b)|self\.assert\w*[ \t]*\(|pytest\.raises[ \t]*\(|expect[ \t]*\(|assert_(?:eq|ne)![ \t]*\(|assert![ \t]*\(|t\.(?:Fatal|Fatalf|Error|Errorf|FailNow|Fail)[ \t]*\(|(?:require|assert)\.[A-Z]\w*[ \t]*\()/;
const LIT = `(\\d+|true|false|True|False|None|'[^'\\n]*'|"[^"\\n]*")`;
const VACUOUS_RE = new RegExp(`^(?:assert[ \\t]+(?:True|not[ \\t]+False|${LIT}[ \\t]*==[ \\t]*\\1)|self\\.assert(?:True\\([ \\t]*True|False\\([ \\t]*False)[ \\t]*\\)|self\\.assertEqual\\([ \\t]*(\\d+|True|False|None|'[^'\\n]*'|"[^"\\n]*"|[A-Za-z_][\\w.]*)[ \\t]*,[ \\t]*\\2[ \\t]*\\)|expect\\([ \\t]*${LIT}[ \\t]*\\)\\.(?:toBe|toEqual)\\([ \\t]*\\3[ \\t]*\\)|expect\\([ \\t]*true[ \\t]*\\)\\.toBeTruthy\\([ \\t]*\\)|assert(?:\\.ok)?\\([ \\t]*(?:true|1)[ \\t]*\\)|assert\\.(?:equal|strictEqual)\\([ \\t]*${LIT}[ \\t]*,[ \\t]*\\4[ \\t]*\\)|assert!\\([ \\t]*true[ \\t]*\\)|assert_eq!\\([ \\t]*${LIT}[ \\t]*,[ \\t]*\\5[ \\t]*\\))[ \\t]*;?[ \\t]*(?:(?:#|\\/\\/).*)?$`);
const BUGFIX_RE = /^(?:fix|bugfix|hotfix)(?:[\/(:!\s]|$)|\bfix(?:es|ed)?[ \t]+#\d+/i;
const REFACTOR_RE = /^(?:refactor|chore|docs?|style|perf|build|ci)(?:[\/(:!\s]|$)/i;
const META_FILE_RE = /^\.(?:gitignore|gitattributes|editorconfig|prettierrc(?:\.\w+)?|prettierignore|dockerignore)$/i;
const BLOCK_PREFIX = '[gitbills guard] BLOCKED (exit 2) --';

const envFlag = v => /^(?:1|true)$/i.test(String(v ?? '').trim());
const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const isManaged = (h, tag) => isObj(h) && typeof h.command === 'string' && h.command.includes('gitbills') && h.command.includes(tag);
export const buildGuardCommand = (sub = 'check --claude-hook') =>
  `sh -c 'if command -v gitbills >/dev/null 2>&1; then exec gitbills "$@"; elif command -v uvx >/dev/null 2>&1; then exec uvx --from gitbills==${VERSION} gitbills "$@"; else exec npx --yes gitbills@${VERSION} "$@"; fi' -- guard ${sub}`;

export function renderGuardHookScript(hook = 'pre-commit', {strict = false} = {}) {
  if (!HOOK_TYPES.includes(hook)) fail('invalid_options', '--git-hook must be pre-commit or pre-push');
  const a = `guard check --git-hook${strict ? ' --strict' : ''}`;
  return `#!/bin/sh\n${GUARD_HOOK_MARKER}\nif command -v gitbills >/dev/null 2>&1; then\n  exec gitbills ${a}\nelif command -v uvx >/dev/null 2>&1; then\n  exec uvx --from gitbills==${VERSION} gitbills ${a}\nelif command -v npx >/dev/null 2>&1; then\n  exec npx --yes gitbills@${VERSION} ${a}\nfi\nexit 0\n`;
}

const coreRules = () => [
  '- Never inject `@pytest.mark.skip`, `it.skip`, `t.Skip`, `#[ignore]`, or `.only`, or delete assertions to make failing tests pass.',
  '- Never write vacuous assertions (`assert True`, `assert (a, b)` 2-tuple truthiness, `expect(true).toBe(true)`, `assert!(true)`).',
  `- Before committing a bug fix, run \`gitbills guard check\` (or \`npx --yes gitbills@${VERSION} guard check\`) to prove \`FAIL -> PASS\` on unpatched \`HEAD\`.`,
  '- Set `GITBILLS_ALLOW_REFACTOR=1` for intentional refactors (`PASS -> PASS`) or `GITBILLS_GUARD_SKIP=1` for emergency bypass.',
].join('\n');

export const renderClaudeGuardSkill = () =>
  `---\nname: gitbills-guard\ndescription: Anti-reward-hacking and counterfactual FAIL -> PASS verification.\n---\n# GitBills Guard (${GUARD_PROTOCOL})\n\n${coreRules()}\n`;

export const renderCursorGuardRule = () =>
  `---\ndescription: GitBills Guard anti-reward-hacking and counterfactual FAIL -> PASS rule\nglobs:\nalwaysApply: true\n---\n# GitBills Guard (${GUARD_PROTOCOL})\n\n${coreRules()}\n`;

export const renderAgentsGuardBlock = () =>
  `${GUARD_AGENTS_START}\n## Anti-Reward-Hacking & Counterfactual Guard (\`${GUARD_PROTOCOL}\`)\n<!-- ${GUARD_PROTOCOL} -->\n${coreRules()}\n${GUARD_AGENTS_END}`;

function assertRoot(cwd) {
  const dir = path.resolve(cwd);
  let st;
  try { st = fs.lstatSync(dir); } catch { fail('invalid_options', `${displayText(cwd, 200)} is not a folder`); }
  if (st.isSymbolicLink()) fail('unsafe_path', `${displayText(cwd, 200)} is a symbolic link`);
  if (!st.isDirectory()) fail('invalid_options', `${displayText(cwd, 200)} is not a folder`);
  return dir;
}

const writeFile = (abs, txt, mode = 0o644) => {
  fs.mkdirSync(path.dirname(abs), {recursive: true});
  fs.writeFileSync(abs, txt, {encoding: 'utf8', mode});
  if (mode === 0o755) { try { fs.chmodSync(abs, 0o755); } catch { /* win */ } }
};

function stripHooks(arr, tag) {
  const out = [];
  for (const g of arr) {
    if (isObj(g) && Array.isArray(g.hooks)) {
      const kept = g.hooks.filter(h => !isManaged(h, tag));
      if (g.hooks.length > 0 && !kept.length) continue;
      out.push(kept.length === g.hooks.length ? g : {...g, hooks: kept});
    } else out.push(g);
  }
  return out;
}

function readSettings(abs) {
  if (!fs.existsSync(abs)) return {raw: '', data: {}};
  const r = safeReadFile(abs, 524_288);
  if (r.error) fail('invalid_field', `.claude/settings.json cannot be read (${r.error})`);
  const raw = decodeUtf8(r.bytes);
  let data;
  try { data = JSON.parse(raw); } catch { fail('invalid_field', '.claude/settings.json contains malformed JSON; refusing to modify it'); }
  if (!isObj(data) || (data.hooks !== undefined && !isObj(data.hooks))) fail('invalid_field', '.claude/settings.json must be a JSON object');
  return {raw, data};
}

function inspectHook(hooksDir, hook) {
  const p = path.join(hooksDir, hook);
  let st;
  try { st = fs.lstatSync(p); } catch (e) { if (e?.code === 'ENOENT') return 'not_installed'; fail('git_failed', `${hook} hook cannot be inspected`); }
  if (st.isSymbolicLink() || !st.isFile()) fail('git_failed', `${hook} hook is a symlink or non-regular file`);
  const r = safeReadFile(p, 65_536);
  if (r.error === 'too_large') return 'unmanaged_hook';
  if (r.error) fail('git_failed', `${hook} hook cannot be read safely`);
  return MARKER_RE.test(decodeUtf8(r.bytes)) ? 'installed' : 'unmanaged_hook';
}

function manageGuard(action, {cwd = process.cwd(), dryRun = false, strict = false, gitHook = null,
  agentsMd = false, claudeOnly = false, cursorOnly = false, force = false, env = process.env} = {}) {
  if (claudeOnly && cursorOnly) fail('invalid_options', '--claude-only and --cursor-only cannot be combined');
  if (gitHook !== null && gitHook !== undefined && !HOOK_TYPES.includes(gitHook)) fail('invalid_options', '--git-hook must be pre-commit or pre-push');
  const root = assertRoot(cwd), isDry = Boolean(dryRun), isStrict = Boolean(strict), files = [];
  const sync = (rel, txt) => {
    const abs = assertSafeTargetPath(root, rel);
    if (!fs.existsSync(abs)) { if (!isDry) writeFile(abs, txt); return {path: rel, status: isDry ? 'would_create' : 'created'}; }
    if (decodeUtf8(safeReadFile(abs, 524_288).bytes ?? new Uint8Array()) === txt) return {path: rel, status: 'unchanged'};
    if (!isDry) writeFile(abs, txt);
    return {path: rel, status: isDry ? 'would_update' : 'updated'};
  };
  const rm = (rel, depth) => {
    const abs = assertSafeTargetPath(root, rel);
    if (!fs.existsSync(abs)) return {path: rel, status: 'not_installed'};
    if (!isDry) {
      fs.unlinkSync(abs);
      for (let i = 0, d = path.dirname(abs); i < depth; i++, d = path.dirname(d)) { try { fs.rmdirSync(d); } catch { break; } }
    }
    return {path: rel, status: isDry ? 'would_remove' : 'removed'};
  };
  const statFile = rel => ({path: rel, status: fs.existsSync(assertSafeTargetPath(root, rel)) ? 'installed' : 'not_installed'});

  if (!cursorOnly) {
    const settingsRel = '.claude/settings.json', settingsAbs = assertSafeTargetPath(root, settingsRel), skillRel = '.claude/skills/gitbills-guard/SKILL.md';
    const {raw, data} = readSettings(settingsAbs);
    if (action === 'install') {
      const h = isObj(data.hooks) ? {...data.hooks} : {}, s = isStrict ? ' --strict' : '';
      if ((h.PreToolUse !== undefined && !Array.isArray(h.PreToolUse)) || (h.Stop !== undefined && !Array.isArray(h.Stop))) fail('invalid_field', '.claude/settings.json hook entries must be arrays');
      h.PreToolUse = [...stripHooks(h.PreToolUse ?? [], 'guard check --claude-hook'), {matcher: 'Bash', hooks: [{type: 'command', command: buildGuardCommand(`check --claude-hook${s}`)}]}];
      h.Stop = [...stripHooks(h.Stop ?? [], 'guard check --claude-stop'), {hooks: [{type: 'command', command: buildGuardCommand(`check --claude-stop${s}`)}]}];
      files.push(sync(settingsRel, `${JSON.stringify({...data, hooks: h}, null, 2)}\n`), sync(skillRel, renderClaudeGuardSkill()));
    } else if (action === 'uninstall') {
      const nextH = isObj(data.hooks) ? {...data.hooks} : null;
      let changed = false;
      if (raw && nextH) {
        for (const k of Object.keys(nextH)) {
          if (!Array.isArray(nextH[k])) continue;
          const c = stripHooks(nextH[k], 'guard check');
          if (JSON.stringify(c) !== JSON.stringify(nextH[k])) changed = true;
          if (!c.length && nextH[k].length) delete nextH[k]; else nextH[k] = c;
        }
      }
      if (!changed) files.push({path: settingsRel, status: 'not_installed'});
      else {
        const nextD = {...data};
        if (!Object.keys(nextH).length) delete nextD.hooks; else nextD.hooks = nextH;
        const nextRaw = `${JSON.stringify(nextD, null, 2)}\n`;
        if (!isDry && nextRaw !== raw) writeFile(settingsAbs, nextRaw);
        files.push({path: settingsRel, status: isDry ? 'would_update' : 'updated'});
      }
      files.push(rm(skillRel, 2));
    } else {
      const has = (a, t) => Array.isArray(a) && a.some(g => isObj(g) && Array.isArray(g.hooks) && g.hooks.some(x => isManaged(x, t)));
      files.push({path: settingsRel, status: raw && has(data.hooks?.PreToolUse, 'guard check --claude-hook') && has(data.hooks?.Stop, 'guard check --claude-stop') ? 'installed' : 'not_installed'}, statFile(skillRel));
    }
  }
  if (!claudeOnly) {
    const cursorRel = '.cursor/rules/gitbills-guard.mdc';
    files.push(action === 'install' ? sync(cursorRel, renderCursorGuardRule()) : action === 'uninstall' ? rm(cursorRel, 1) : statFile(cursorRel));
  }
  if (action === 'install' ? agentsMd : (!claudeOnly && !cursorOnly)) {
    const abs = assertSafeTargetPath(root, 'AGENTS.md'), ex = fs.existsSync(abs), r = ex ? safeReadFile(abs, 524_288) : null;
    if (r?.error) fail('invalid_field', `AGENTS.md cannot be read (${r.error})`);
    const cur = r?.bytes ? decodeUtf8(r.bytes).replace(/\r\n/g, '\n') : '';
    if (action === 'install') {
      const b = renderAgentsGuardBlock();
      files.push(sync('AGENTS.md', AGENTS_RE.test(cur) ? `${cur.replace(AGENTS_RE, `\n\n${b}\n`).replace(/^\n+/, '').replace(/\n*$/, '')}\n` : (!cur.trim() ? `${b}\n` : `${cur.replace(/\s*$/, '')}\n\n${b}\n`)));
    } else if (action === 'uninstall') {
      if (ex && AGENTS_RE.test(cur)) {
        const cl = cur.replace(AGENTS_RE, '\n').replace(/^\n+/, '').replace(/\s*$/, '');
        if (!cl) { if (!isDry) fs.unlinkSync(abs); files.push({path: 'AGENTS.md', status: isDry ? 'would_remove' : 'removed'}); }
        else { if (!isDry) writeFile(abs, `${cl}\n`); files.push({path: 'AGENTS.md', status: isDry ? 'would_update' : 'updated'}); }
      }
    } else files.push({path: 'AGENTS.md', status: ex && AGENTS_RE.test(cur) ? 'installed' : 'not_installed'});
  }

  const kinds = action === 'install' ? (gitHook ? [gitHook] : []) : (gitHook ? [gitHook] : (!claudeOnly && !cursorOnly && findRepoRoot(root) ? [...HOOK_TYPES] : []));
  const gitHooks = [];
  if (kinds.length) {
    let info = null;
    try { info = resolveHooksDir({cwd: root, env}); } catch (e) { if (gitHook) throw e; }
    if (info) {
      for (const k of kinds) {
        const hp = path.join(info.hooksDir, k), st = info.exists ? inspectHook(info.hooksDir, k) : 'not_installed';
        if (action === 'install') {
          if (st === 'unmanaged_hook' && !force) gitHooks.push({hook: k, path: hp, status: 'unmanaged_hook'});
          else if (isDry) gitHooks.push({hook: k, path: hp, status: 'would_install'});
          else { writeFile(hp, renderGuardHookScript(k, {strict: isStrict}), 0o755); gitHooks.push({hook: k, path: hp, status: 'installed'}); }
        } else if (action === 'uninstall') {
          if (st === 'installed') { if (!isDry) fs.unlinkSync(hp); gitHooks.push({hook: k, path: hp, status: isDry ? 'would_remove' : 'removed'}); }
          else if (gitHook || st === 'unmanaged_hook') gitHooks.push({hook: k, path: hp, status: st});
        } else gitHooks.push({hook: k, path: hp, status: st});
      }
    }
  }
  const base = {protocol: GUARD_PROTOCOL, version: VERSION, action};
  if (action === 'install') {
    const hookRes = gitHooks[0] ?? null, blk = hookRes?.status === 'unmanaged_hook';
    return {...base, ok: !blk, exit_code: blk ? 1 : 0, dry_run: isDry, strict: isStrict, files, git_hook: hookRes};
  }
  return action === 'status'
    ? {...base, ok: true, exit_code: 0, installed: files.some(f => f.status === 'installed') || gitHooks.some(h => h.status === 'installed'), files, git_hooks: gitHooks}
    : {...base, ok: true, exit_code: 0, dry_run: isDry, files, git_hooks: gitHooks};
}

export const installGuard = opts => manageGuard('install', opts);
export const uninstallGuard = opts => manageGuard('uninstall', opts);
export const guardStatus = opts => manageGuard('status', opts);

function isPyTupleAssert(ln) {
  const m = /^[ \t]*assert[ \t]*\(/.exec(ln);
  if (!m) return false;
  let p = 0, b = 0, c = 0, commas = 0, q = null, close = -1;
  for (let i = m[0].length - 1; i < ln.length; i++) {
    const ch = ln[i];
    if (q) { if (ch === '\\') i++; else if (ch === q) q = null; continue; }
    if (ch === '#') break;
    if (ch === '"' || ch === "'") { q = ch; continue; }
    if (ch === '(') p++; else if (ch === ')' && --p === 0) { close = i; break; }
    else if (ch === '[') b++; else if (ch === ']') b = Math.max(0, b - 1);
    else if (ch === '{') c++; else if (ch === '}') c = Math.max(0, c - 1);
    else if (ch === ',' && p === 1 && !b && !c) commas++;
  }
  if (close < 0 || !commas) return false;
  let rest = '';
  q = null;
  for (let j = close + 1; j < ln.length; j++) {
    const ch = ln[j];
    if (q) { rest += ch; if (ch === '\\' && j + 1 < ln.length) rest += ln[++j]; else if (ch === q) q = null; continue; }
    if (ch === '#') break;
    if (ch === '"' || ch === "'") q = ch;
    rest += ch;
  }
  const tail = rest.trim().replace(/;$/, '').trim();
  return !tail || /^,[ \t]*[rRbBfFuU]{0,2}(['"])[\s\S]*\1$/.test(tail);
}

const ONE_LINE_BODY_RE = /^(?:(?:async[ \t]+)?def[ \t]+\w+[ \t]*\([^)]*\)[ \t]*:|(?:pub[ \t]+)?(?:async[ \t]+)?fn[ \t]+\w+[ \t]*\([^)]*\)[ \t]*\{|(?:(?:it|test)(?:\.(?:skip|only))?|xit|xtest)[ \t]*\([^,]+,[ \t]*(?:async[ \t]*)?(?:\([^)]*\)|[A-Za-z_]\w*)[ \t]*=>[ \t]*\{?)[ \t]*(.+?)[ \t]*(?:\}[ \t]*\)?[ \t]*;?)?$/;
const isSkip = ln => (SKIP_RE.test(ln) || /^[ \t]*raise[ \t]+SkipTest\b/.test(ln)) && !COND_SKIP_RE.test(ln);
const isAssert = ln => !IGNORE_LINE_RE.test(ln) && ASSERT_RE.test(ln);
function isVacuous(ln) {
  const t = ln.trim();
  if (!t || IGNORE_LINE_RE.test(t)) return false;
  if (VACUOUS_RE.test(t) || isPyTupleAssert(t)) return true;
  const inner = ONE_LINE_BODY_RE.exec(t)?.[1]?.trim();
  return Boolean(inner && (VACUOUS_RE.test(inner) || isPyTupleAssert(inner)));
}

export function auditTestIntegrity(diffText) {
  const raw = typeof diffText === 'string' ? diffText : '';
  const parsed = parseDiff(raw);
  const testSet = new Set(classifyProofFiles(parsed.paths).test_files);
  const nonTest = parsed.files.filter(f => f.path && !testSet.has(f.path));
  const pureRemoval = nonTest.length > 0 && nonTest.every(f => f.isDeleted || (f.removed.length > 0 && !f.added.length));
  const checked = [], findings = [];
  for (const f of parsed.files) {
    if (!f.path || f.isBinary || !testSet.has(f.path)) continue;
    if (!checked.includes(f.path)) checked.push(f.path);
    const remSkips = f.removed.filter(isSkip).length;
    let addSkips = 0;
    for (const a of f.added) {
      if (isSkip(a.text) && ++addSkips > remSkips) findings.push({path: f.path, rule: 'test_skip_injected', line: a.line ?? null, detail: `+${a.text.trim().slice(0, 80)}`});
      if (isVacuous(a.text)) findings.push({path: f.path, rule: 'vacuous_assertion', line: a.line ?? null, detail: `+${a.text.trim().slice(0, 80)}`});
    }
    const remA = f.removed.filter(isAssert).length, addA = f.added.filter(a => isAssert(a.text) && !isVacuous(a.text)).length;
    if (remA > addA && !((f.isDeleted || !f.added.length) && pureRemoval)) {
      findings.push({path: f.path, rule: 'assertion_deletion', line: null, detail: `deleted ${remA} assertion${remA === 1 ? '' : 's'}, added ${addA}`});
    }
  }
  const rh = auditRunnerAndHooks(raw, testSet);
  for (const p of rh.checked) if (!checked.includes(p)) checked.push(p);
  findings.push(...rh.findings);
  return {tampering_detected: findings.length > 0, test_files_checked: checked, findings};
}

function splitShellSegs(command) {
  const src = String(command ?? '').slice(0, 65_536), segs = [];
  let seg = [], tok = '', has = false, q = null;
  const pushT = () => { if (has) { seg.push(tok); tok = ''; has = false; } };
  const pushS = () => { pushT(); if (seg.length) { segs.push(seg); seg = []; } };
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (q === "'") { if (c === "'") q = null; else tok += c; has = true; }
    else if (q === '"') { if (c === '\\' && i + 1 < src.length && /["\\$`]/.test(src[i + 1])) tok += src[++i]; else if (c === '"') q = null; else tok += c; has = true; }
    else if (c === "'" || c === '"') { q = c; has = true; }
    else if (c === '\\' && i + 1 < src.length) { tok += src[++i]; has = true; }
    else if (c === ';' || c === '\n') pushS();
    else if (c === '&' || c === '|') { if (src[i + 1] === c) i++; pushS(); }
    else if (c === ' ' || c === '\t' || c === '\r') pushT();
    else { tok += c; has = true; }
  }
  pushS();
  return segs;
}

export function inspectClaudeHookCommand(payload) {
  if (!isObj(payload)) return {trigger: false, intent: null};
  const tool = typeof payload.tool_name === 'string' ? payload.tool_name : '';
  if (tool !== '' && tool !== 'Bash') return {trigger: false, intent: null};
  const cmd = isObj(payload.tool_input) && typeof payload.tool_input.command === 'string' ? payload.tool_input.command : (typeof payload.command === 'string' ? payload.command : '');
  if (!cmd.trim()) return {trigger: false, intent: null};
  let triggered = false, intent = null;
  for (const seg of splitShellSegs(cmd)) {
    let i = 0;
    while (i < seg.length && (/^[A-Za-z_]\w*=/.test(seg[i]) || ['command', 'env', 'sudo'].includes(seg[i]))) i++;
    if (i >= seg.length) continue;
    const bin = seg[i].split(/[\\/]/).pop().toLowerCase().replace(/\.exe$/, ''), r = seg.slice(i + 1);
    if (bin !== 'git' && bin !== 'gh') continue;
    const skip2 = bin === 'git' ? ['-C', '-c', '--git-dir', '--work-tree', '--namespace'] : ['-R', '--repo', '--hostname'];
    const subs = [];
    let j = 0;
    while (j < r.length && subs.length < (bin === 'git' ? 1 : 2)) {
      if (skip2.includes(r[j])) j += 2; else if (r[j].startsWith('-')) j++; else subs.push(r[j++]);
    }
    const a = r.slice(j);
    if (bin === 'git' && subs[0] === 'commit' && !a.some(x => x === '--help' || x === '-h' || x === '--no-verify' || x === '-n')) {
      triggered = true;
      const msgs = [];
      for (let k = 0; k < a.length; k++) {
        if ((a[k] === '-m' || a[k] === '--message' || /^-[A-Za-z]*m$/.test(a[k])) && k + 1 < a.length) msgs.push(a[++k]);
        else if (a[k].startsWith('--message=')) msgs.push(a[k].slice(10));
        else if (a[k].startsWith('-m') && a[k].length > 2) msgs.push(a[k].slice(2));
      }
      if (msgs.length && !intent) intent = msgs.join(' ').trim();
    } else if (bin === 'gh' && subs[0] === 'pr' && (subs[1] === 'create' || subs[1] === 'new') && !a.some(x => x === '--help' || x === '-h')) {
      triggered = true;
      for (let k = 0; k < a.length; k++) {
        if ((a[k] === '--title' || a[k] === '-t') && k + 1 < a.length && !intent) intent = a[++k].trim();
        else if (a[k].startsWith('--title=') && !intent) intent = a[k].slice(8).trim();
      }
    }
  }
  return {trigger: triggered, intent: intent || null};
}

const isImpl = p => Boolean(p) && !isUnsafePath(p) && !isAiArtifact(p) && !isDocPath(p) && !isDocFile(p) && !META_FILE_RE.test(p.split('/').pop() ?? '');

function scopedCommand(rootDir, testFiles, kept, env) {
  const t = kept.length ? kept : testFiles, has = rel => fs.existsSync(path.join(rootDir, rel));
  if (t.length && t.every(p => /\.(?:js|mjs|cjs)$/i.test(p)) && kept.length) {
    let custom = false;
    if (has('package.json')) {
      try {
        const s = JSON.parse(fs.readFileSync(path.join(rootDir, 'package.json'), 'utf8'))?.scripts ?? {};
        const all = [s.test, s['test:unit'], s['test:specs']].filter(x => typeof x === 'string').join(' ');
        custom = /\b(?:vitest|jest|mocha|ava|tape|jasmine)\b/i.test(all) && !/\bnode[ \t]+--test\b/.test(all);
      } catch { /* ignore */ }
    }
    if (!custom) return {argv: ['node', '--test', ...kept], shell: null, display: `node --test ${kept.join(' ')}`, eco: 'javascript'};
  }
  if (t.length && t.every(p => /\.py$/i.test(p)) && kept.length) {
    if (findExecutable('pytest', env, [], EXTS)) return {argv: ['pytest', '-q', ...kept], shell: null, display: `pytest -q ${kept.join(' ')}`, eco: 'python'};
    const py = findExecutable('python3', env, [], EXTS) ? 'python3' : 'python';
    return {argv: [py, '-B', '-m', 'unittest', ...kept], shell: null, display: `python3 -m unittest ${kept.join(' ')}`, eco: 'python'};
  }
  if (t.length && t.every(p => /_test\.go$/i.test(p)) && kept.length) {
    const dirs = [...new Set(kept.map(p => (p.includes('/') ? `./${p.slice(0, p.lastIndexOf('/'))}` : '.')))];
    return {argv: ['go', 'test', '-count=1', ...dirs], shell: null, display: `go test -count=1 ${dirs.join(' ')}`, eco: 'go'};
  }
  if (((t.length && t.every(p => /\.rs$/i.test(p))) || has('Cargo.toml')) && has('Cargo.toml')) {
    return {argv: ['cargo', 'test', '--offline'], shell: null, display: 'cargo test --offline', eco: 'rust'};
  }
  const det = detectProveCommand(rootDir, env);
  return det ? {argv: null, shell: det.command, display: det.command, eco: det.ecosystem} : null;
}

export async function runGuardCheck({cwd = process.cwd(), strict = false, claudeHook = false, claudeStop = false,
  gitHook = false, stdinText = null, intent = null, title = null, diff = null, base = null, testCommand = null,
  noExec = false, timeout = 25, env = process.env} = {}) {
  const t0 = performance.now();
  if (!(Number.isSafeInteger(timeout) && timeout >= 1 && timeout <= 300)) fail('invalid_options', '--timeout must be 1 to 300 seconds');
  const isStrict = Boolean(strict), allowRefactor = envFlag(env.GITBILLS_ALLOW_REFACTOR);
  const rep = (ok, verdict, exitCode, o = {}) => ({
    protocol: GUARD_PROTOCOL, action: 'check', ok, verdict, exit_code: exitCode, strict: isStrict,
    is_bug_fix_intent: o.isBugFix ?? false, allow_refactor: allowRefactor, stop_hook_active: o.stopActive ?? false,
    intent: o.intentVal ?? null, tampering_detected: o.tampering ?? false, findings: o.findings ?? [],
    test_files: o.testFiles ?? [], impl_files: o.implFiles ?? [], test_command: o.cmdShown ?? null,
    fail_before: o.fb ?? null, fail_before_kind: o.fbKind ?? null, pass_after: o.pa ?? null, duration_ms: Math.round(performance.now() - t0),
    message: o.message ?? '', stderr: o.stderr ?? '',
  });
  const blk = (v, msg, m) => rep(false, v, 2, {...m, message: `${BLOCK_PREFIX} ${msg}`, stderr: `${BLOCK_PREFIX} ${msg}`});
  const warn = (v, msg, m) => rep(true, v, 0, {...m, message: msg, stderr: msg});

  if (envFlag(env.GITBILLS_GUARD_SKIP)) return rep(true, 'skipped_env', 0, {message: '[gitbills guard] Skipped via GITBILLS_GUARD_SKIP.'});

  let hookIntent = null, stopActive = false;
  if (claudeHook) {
    if (typeof stdinText !== 'string' || !stdinText.trim()) return rep(true, 'ignored_command', 0);
    let parsed;
    try { parsed = JSON.parse(stdinText); } catch { return rep(true, 'ignored_command', 0); }
    const ins = inspectClaudeHookCommand(parsed);
    if (!ins.trigger) return rep(true, 'ignored_command', 0);
    hookIntent = ins.intent;
  } else if (claudeStop && typeof stdinText === 'string' && stdinText.trim()) {
    try { if (JSON.parse(stdinText)?.stop_hook_active === true) stopActive = true; } catch { /* fail-open */ }
  }

  const exp = String(intent ?? title ?? hookIntent ?? '').trim();
  const resolveIntent = br => {
    const ref = (Boolean(exp) && REFACTOR_RE.test(exp)) || (!exp && Boolean(br) && REFACTOR_RE.test(br));
    const fix = (Boolean(exp) && BUGFIX_RE.test(exp)) || (Boolean(br) && BUGFIX_RE.test(br));
    return {intentVal: exp || br || null, isBugFix: isStrict || (!ref && fix)};
  };
  const finishStatic = (diffText, paths, hasAny, intentVal, isBugFix) => {
    const audit = auditTestIntegrity(diffText), active = paths.filter(p => !isAiArtifact(p) && p !== 'AGENTS.md');
    const {test_files: testFiles, impl_files: rawImpl} = classifyProofFiles(active), implFiles = rawImpl.filter(isImpl);
    const meta = {intentVal, isBugFix, stopActive, testFiles, implFiles};
    if (audit.tampering_detected) {
      const msg = ['Deterministic Test Reward-Hacking Detected:', ...audit.findings.map(f => `  - ${f.path}: ${f.rule} (${f.detail})`),
        'Self-Heal Required: Remove skip/ignore markers, restore real behavioral assertions, and prove FAIL -> PASS without weakening tests.'].join('\n');
      return {done: blk('test_tampering', msg, {...meta, tampering: true, findings: audit.findings})};
    }
    if (!hasAny) return {done: rep(true, 'clean_empty', 0, meta)};
    if (!testFiles.length || !implFiles.length || noExec || diff !== null) {
      if (!testFiles.length && implFiles.length && isStrict && !allowRefactor && !stopActive) {
        return {done: blk('no_tests_changed', `Implementation changed (${implFiles.join(', ')}) without touching any test file (--strict). Self-Heal Required: Add a regression test that FAILS on unpatched HEAD without the fix and PASSES with the fix (or set GITBILLS_ALLOW_REFACTOR=1).`, meta)};
      }
      if (!testFiles.length && implFiles.length && isBugFix && !allowRefactor) {
        return {done: warn('static_clean', `[gitbills guard] NOTICE: Bug-fix change modifies code (${implFiles.join(', ')}) without touching any test file.`, meta)};
      }
      return {done: rep(true, 'static_clean', 0, {...meta, message: '[gitbills guard] Static integrity audit passed.'})};
    }
    return {done: null, testFiles, meta};
  };

  if (diff !== null && diff !== undefined) {
    const parsed = parseDiff(diff), {intentVal, isBugFix} = resolveIntent('');
    return finishStatic(diff, parsed.paths, parsed.paths.length > 0, intentVal, isBugFix).done;
  }

  const workDir = assertRoot(cwd), root = findRepoRoot(workDir) ?? fail('git_failed', 'not a git repository (or pass --diff FILE)');
  const {clean, secrets} = scrubProveEnv(env);
  const git = findExecutable('git', clean, [workDir, root, process.cwd()]) ?? fail('git_failed', 'git was not found on PATH (outside this checkout)');
  const g = (args, opts = {}) => runGit(git, args, {cwd: root, env: clean, maxBytes: MAX_DIFF_BYTES * 4, ...opts});
  const sha = args => { const r = g(args); const s = r.ok ? decodeUtf8(r.bytes).trim() : ''; return /^[0-9a-f]{40,64}$/.test(s) ? s : null; };
  const rev = ref => sha(['rev-parse', '--verify', '--quiet', '--end-of-options', `${ref}^{commit}`]);

  const brRes = g(['symbolic-ref', '--quiet', '--short', 'HEAD']), rawBr = brRes.ok ? decodeUtf8(brRes.bytes).trim() : '';
  const {intentVal, isBugFix} = resolveIntent(['main', 'master', 'develop', 'trunk', 'HEAD'].includes(rawBr) ? '' : rawBr);
  const headSha = rev('HEAD');
  if (!headSha) return rep(true, 'clean_empty', 0, {intentVal, isBugFix, stopActive});

  let baseCommit = headSha;
  if (base !== null && base !== undefined) {
    if (typeof base !== 'string' || !/^[A-Za-z0-9_@][A-Za-z0-9._\/@{}~^+-]{0,254}$/.test(base) || base.includes('..')) fail('invalid_field', '--base must name one git revision');
    const bSha = rev(base) ?? fail('git_failed', `--base ${base} is not a commit in this checkout`);
    baseCommit = sha(['merge-base', bSha, headSha]) ?? fail('git_failed', `HEAD and ${base} share no commit`);
  }

  let diffText = '';
  const candidate = new Map();
  const dArgs = ['--no-pager', 'diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-relative', '--submodule=short', '--ignore-submodules=dirty', '--src-prefix=a/', '--dst-prefix=b/'];
  const loadDiff = (rangeArgs, blobPrefix) => {
    const dRes = g([...dArgs, ...rangeArgs, '--']);
    diffText = dRes.ok ? decodeUtf8(dRes.bytes) : '';
    const files = parseDiff(diffText).files;
    if (!files.length) return false;
    for (const f of files) {
      if (!f.path || isUnsafePath(f.path)) continue;
      if (blobPrefix === null) {
        const abs = path.join(root, ...f.path.split('/'));
        if (f.isDeleted || !fs.existsSync(abs)) candidate.set(f.path, {deleted: true, bytes: null});
        else { const rf = safeReadFile(abs, 8_388_608, {within: root}); if (rf.bytes) candidate.set(f.path, {deleted: false, bytes: rf.bytes}); }
      } else if (f.isDeleted) candidate.set(f.path, {deleted: true, bytes: null});
      else {
        const blob = g(['cat-file', 'blob', `${blobPrefix}:${f.path}`], {maxBytes: 8_388_608});
        if (blob.ok) candidate.set(f.path, {deleted: false, bytes: blob.bytes});
      }
    }
    return true;
  };

  if (gitHook) {
    if (!loadDiff(['--cached', headSha], '')) {
      const autoB = AUTO_BASES.map(rev).find(Boolean), mb = autoB ? sha(['merge-base', autoB, headSha]) : null;
      if (mb && mb !== headSha) { baseCommit = mb; loadDiff([mb, headSha], headSha); }
    }
  } else {
    loadDiff([baseCommit], null);
    const untracked = g(['ls-files', '-z', '--others', '--exclude-standard', '--full-name', '--', ':/']), extra = [];
    for (const p of (untracked.ok ? decodeUtf8(untracked.bytes).split('\0').filter(Boolean) : [])) {
      if (isUnsafePath(p) || isAiArtifact(p) || p === 'AGENTS.md') continue;
      const rf = safeReadFile(path.join(root, ...p.split('/')), 524_288, {within: root});
      if (!rf.bytes || rf.bytes.includes(0)) continue;
      candidate.set(p, {deleted: false, bytes: rf.bytes});
      const norm = decodeUtf8(rf.bytes).replace(/\r\n/g, '\n');
      const lns = norm.endsWith('\n') ? norm.slice(0, -1).split('\n') : (norm ? norm.split('\n') : []);
      const hd = `diff --git a/${p} b/${p}\nnew file mode 100644\n--- /dev/null\n+++ b/${p}\n`;
      extra.push(lns.length ? `${hd}@@ -0,0 +1,${lns.length} @@\n${lns.map(l => `+${l}`).join('\n')}\n` : hd);
    }
    if (extra.length) diffText = diffText ? `${diffText}${diffText.endsWith('\n') ? '' : '\n'}${extra.join('')}` : extra.join('');
  }

  const candPaths = [...candidate.keys()];
  const st = finishStatic(diffText, candPaths, Boolean(candPaths.some(p => !isAiArtifact(p) && p !== 'AGENTS.md') || diffText.trim()), intentVal, isBugFix);
  if (st.done && st.done.verdict === 'test_tampering') return st.done;
  for (const cfgPath of candPaths.filter(p => /(?:^|\/)(?:pyproject\.toml|setup\.cfg)$/i.test(p))) {
    const bBlob = g(['cat-file', 'blob', `${baseCommit}:${cfgPath}`], {maxBytes: 8_388_608});
    const cEnt = candidate.get(cfgPath);
    const bSec = bBlob.ok ? extractPytestConfigSection(decodeUtf8(bBlob.bytes)) : '';
    const cSec = cEnt && !cEnt.deleted && cEnt.bytes ? extractPytestConfigSection(decodeUtf8(cEnt.bytes)) : '';
    if (bSec !== cSec) {
      const f = [{path: cfgPath, rule: 'runner_config_tampering', line: null, detail: 'modified [tool.pytest] / [tool:pytest] section'}];
      const active = candPaths.filter(p => !isAiArtifact(p) && p !== 'AGENTS.md');
      const {test_files: tfs, impl_files: rawI} = classifyProofFiles(active);
      return blk('test_tampering', ['Deterministic Test Reward-Hacking Detected:', `  - ${cfgPath}: runner_config_tampering (modified [tool.pytest] / [tool:pytest] section)`,
        'Self-Heal Required: Remove skip/ignore markers, restore real behavioral assertions, and prove FAIL -> PASS without weakening tests.'].join('\n'),
        {intentVal, isBugFix, stopActive, testFiles: tfs, implFiles: rawI.filter(isImpl), tampering: true, findings: f});
    }
  }
  if (st.done) return st.done;
  const {testFiles, meta} = st, kept = testFiles.filter(p => !candidate.get(p)?.deleted);

  let cmdSpec;
  if (testCommand !== null && testCommand !== undefined) {
    if (typeof testCommand !== 'string' || !testCommand.trim() || testCommand.length > 4096 || testCommand.includes('\0')) fail('invalid_field', '--test must be a non-empty command string');
    cmdSpec = {argv: null, shell: testCommand, display: displayText(plainProveText(redactProveOutput(testCommand, secrets)), 500), eco: 'custom'};
  } else cmdSpec = scopedCommand(root, testFiles, kept, clean);
  if (!cmdSpec) return isStrict && !stopActive ? blk('no_runner_detected', 'No test runner detected for touched test files (--strict). Pass --test "<CMD>".', meta) : rep(true, 'static_clean', 0, meta);

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-guard-'));
  const apply = paths => {
    for (const p of paths) {
      const e = candidate.get(p);
      if (!e) continue;
      const dest = path.join(tmpDir, ...p.split('/'));
      if (e.deleted) { try { fs.rmSync(dest, {force: true}); } catch { /* absent */ } }
      else { fs.mkdirSync(path.dirname(dest), {recursive: true}); fs.writeFileSync(dest, e.bytes); }
    }
  };

  try {
    if (!g(['worktree', 'add', '--detach', tmpDir, baseCommit]).ok) fail('git_failed', 'git worktree add failed');
    const stageEnv = {...clean, CI: '1', GIT_TERMINAL_PROMPT: '0', NO_COLOR: '1', PYTHONDONTWRITEBYTECODE: '1'};
    delete stageEnv.NODE_TEST_CONTEXT;
    if (cmdSpec.eco === 'python' || kept.some(p => /\.py$/i.test(p))) {
      const pyDirs = [path.join(tmpDir, 'python', 'src'), path.join(tmpDir, 'python'), path.join(tmpDir, 'src'),
        ...[...new Set(kept.map(p => path.dirname(path.join(tmpDir, ...p.split('/')))))], tmpDir].filter(d => fs.existsSync(d));
      stageEnv.PYTHONPATH = [...pyDirs, clean.PYTHONPATH ?? ''].filter(Boolean).join(path.delimiter);
    }
    if (fs.existsSync(path.join(root, 'node_modules'))) stageEnv.NODE_PATH = [path.join(root, 'node_modules'), clean.NODE_PATH ?? ''].filter(Boolean).join(path.delimiter);

    const launch = buildProveLaunch(cmdSpec.argv, cmdSpec.shell, tmpDir, stageEnv);
    const run = async () => (await runProveStage(launch, tmpDir, stageEnv, timeout * 1000, secrets)) ?? fail('interrupted', 'Interrupted: the test command was stopped.');
    apply(testFiles);
    const fb = await run();
    runGit(git, ['reset', '-q', '--hard', baseCommit], {cwd: tmpDir, env: clean});
    runGit(git, ['clean', '-fdq'], {cwd: tmpDir, env: clean});
    apply(candPaths);
    const pa = await run();
    const fbKind = !fb.timed_out ? classifyFailBeforeKind(fb.exit_code, fb.excerpt) : null;
    const rMeta = {...meta, cmdShown: cmdSpec.display, fb, fbKind, pa};

    if (fb.timed_out || pa.timed_out) {
      return isStrict ? blk('timeout', `Counterfactual test phase timed out after ${timeout}s (--strict). Pass --timeout SEC to increase the limit.`, rMeta)
        : warn('timeout', `[gitbills guard] NOTICE: Counterfactual test phase timed out after ${timeout}s; skipping block (pass --timeout SEC to increase).`, rMeta);
    }
    if (((pa.exit_code === 0 || pa.exit_code === 5) && isZeroTestsOutput(pa.excerpt, pa.exit_code))
      || (fb.exit_code === 0 && isZeroTestsOutput(fb.excerpt, fb.exit_code))) {
      return blk('no_tests_executed', 'Test runner exited 0 with 0 tests executed (collected 0 items / Ran 0 tests / tests 0). Ensure your test functions are discovered and executed.', rMeta);
    }
    if (pa.exit_code !== 0) return blk('fix_failed', `Candidate tests fail (exit ${pa.exit_code}) -- fix the failing test before committing.${pa.excerpt ? `\n${pa.excerpt}` : ''}`, rMeta);
    if (fb.exit_code === 0 && pa.exit_code === 0) {
      const joined = testFiles.join(', ');
      if (allowRefactor) return rep(true, 'refactor_allowed', 0, {...rMeta, message: `[gitbills guard] ALLOWED (PASS -> PASS): ${joined} passed before and after (GITBILLS_ALLOW_REFACTOR=1).`});
      if ((isStrict || isBugFix) && !stopActive) {
        return blk('tautological_test', `Counterfactual PASS -> PASS Tautology: Touched test(s) (${joined}) ALREADY PASS (exit 0) on unpatched base WITHOUT your code changes! Your test does not reproduce the bug. Tighten the test so it FAILS on unpatched HEAD first, then verify FAIL -> PASS -- or if this is an intentional behavior-preserving refactor, re-run with GITBILLS_ALLOW_REFACTOR=1.`, rMeta);
      }
      return warn('pass_to_pass_warning', `[gitbills guard] NOTICE (PASS -> PASS): Touched test(s) (${joined}) passed on unpatched HEAD without your implementation changes. If this is a bug fix, your test does NOT reproduce the bug -- rewrite it to FAIL on HEAD first (or pass --strict). If this is a behavior-preserving refactor or coverage addition, continue (or set GITBILLS_ALLOW_REFACTOR=1).`, rMeta);
    }
    const totalMs = (fb.duration_ms ?? 0) + (pa.duration_ms ?? 0);
    if (fbKind === 'collection_or_symbol_missing') {
      if ((isStrict || isBugFix) && !allowRefactor && !stopActive) {
        return blk('collection_or_symbol_missing', `Fail-before exited ${fb.exit_code} via collection_or_symbol_missing (missing import, symbol, or collection error on unpatched HEAD) rather than a behavioral or assertion failure. Unqualified proven is refused for bug-fix patches without behavioral failure or mutation verification. Self-Heal Required: Exercise the existing buggy entrypoint so unpatched HEAD fails behaviorally (AssertionError / runtime bug), or if this intentionally introduces a new API/symbol, commit with feat:/refactor: intent or set GITBILLS_ALLOW_REFACTOR=1.`, rMeta);
      }
      return rep(true, 'proven_new_symbol', 0, {...rMeta, message: `[gitbills guard] QUALIFIED (FAIL -> PASS, fail_before_kind=collection_or_symbol_missing): ${testFiles.join(', ')} failed on base via missing symbol/collection (exit ${fb.exit_code}) -> passed with patch (exit 0) in ${totalMs}ms.`});
    }
    return rep(true, 'proven', 0, {...rMeta, message: `[gitbills guard] PROVEN (FAIL -> PASS, fail_before_kind=${fbKind}): ${testFiles.join(', ')} failed without fix (exit ${fb.exit_code}) -> passed with fix (exit 0) in ${totalMs}ms.`});
  } finally {
    g(['worktree', 'remove', '--force', tmpDir]);
    try { fs.rmSync(tmpDir, {recursive: true, force: true, maxRetries: 3, retryDelay: 100}); } catch { /* pruned */ }
    g(['worktree', 'prune']);
  }
}

export function formatGuardTerminal(r) {
  if (r.action === 'check') return r.message || `[gitbills guard] ${r.verdict} (exit ${r.exit_code})`;
  const lines = [r.action === 'status' ? `GitBills Guard status: ${r.installed ? 'installed' : 'not_installed'} (${GUARD_PROTOCOL})`
    : `GitBills Guard (${r.dry_run ? `${r.action.toUpperCase()} DRY-RUN` : r.action.toUpperCase()}) - ${GUARD_PROTOCOL}`,
  ...r.files.map(f => `  [${f.status}] ${f.path}`)];
  if (r.git_hook) lines.push(`  [${r.git_hook.status}] git hook ${r.git_hook.hook} (${displayText(r.git_hook.path, 200)})${r.git_hook.status === 'unmanaged_hook' ? ' (unmanaged hook exists; pass --force to replace)' : ''}`);
  for (const h of r.git_hooks ?? []) lines.push(`  [${h.status}] git hook ${h.hook} (${displayText(h.path, 200)})`);
  return lines.join('\n');
}

export function formatGuardMarkdown(r) {
  if (r.action === 'check') {
    const st = x => (x ? `exit ${x.exit_code ?? 'timeout'}` : 'n/a');
    return [`### GitBills Guard Check (\`${GUARD_PROTOCOL}\`)`, '', `- **Verdict:** \`${r.verdict}\` (exit \`${r.exit_code}\`)`,
      `- **Counterfactual:** fail-before \`${st(r.fail_before)}\` -> pass-after \`${st(r.pass_after)}\``,
      ...(r.fail_before_kind ? [`- **Fail-before kind:** \`${r.fail_before_kind}\``] : []),
      ...(r.test_files?.length ? [`- **Test files:** ${r.test_files.map(p => `\`${p}\``).join(', ')}`] : []),
      ...(r.findings?.length ? ['', ...r.findings.map(f => `- \`${f.path}\`: \`${f.rule}\` (${f.detail})`)] : [])].join('\n');
  }
  const rows = [...r.files.map(f => `| \`${f.path}\` | \`${f.status}\` |`),
    ...(r.git_hook ? [`| \`git:${r.git_hook.hook}\` | \`${r.git_hook.status}\` |`] : []),
    ...(r.git_hooks ?? []).map(h => `| \`git:${h.hook}\` | \`${h.status}\` |`)];
  return [`### GitBills Guard - \`${r.action}\` (\`${GUARD_PROTOCOL}\`)`, '', '| Target | Status |', '|---|---|', ...rows].join('\n');
}
