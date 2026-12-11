import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync, spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

import {
  GUARD_AGENTS_END,
  GUARD_AGENTS_START,
  GUARD_HOOK_MARKER,
  GUARD_PROTOCOL,
  auditTestIntegrity,
  buildGuardCommand,
  formatGuardMarkdown,
  formatGuardTerminal,
  guardStatus,
  inspectClaudeHookCommand,
  installGuard,
  renderAgentsGuardBlock,
  renderClaudeGuardSkill,
  renderCursorGuardRule,
  renderGuardHookScript,
  runGuardCheck,
  uninstallGuard,
} from '../src/guard.js';
import {classifyFailBeforeKind, classifyProofFiles, proveCheckout} from '../src/prove.js';
import {main} from '../src/cli.js';
import {VERSION} from '../src/version.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PY = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');

function mkTmp(prefix = 'gb-guard-') {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

function rmTmp(dir) {
  fs.rmSync(dir, {recursive: true, force: true, maxRetries: 3, retryDelay: 100});
}

function initGitRepo(dir, branch = 'main') {
  const git = (...args) => execFileSync('git', args, {cwd: dir, stdio: 'pipe', encoding: 'utf8'});
  git('init', '-b', branch);
  git('config', 'user.name', 'Guard Tester');
  git('config', 'user.email', 'guard@example.com');
  return git;
}

async function runCli(argv, {stdin = null, env = process.env} = {}) {
  const out = [];
  const err = [];
  const io = {
    out: s => out.push(String(s)),
    err: s => err.push(String(s)),
    env,
  };
  if (stdin !== null) io.readStdin = () => ({bytes: Buffer.from(stdin, 'utf8')});
  const code = await main(argv, io);
  return {code, stdout: out.join('\n'), stderr: err.join('\n')};
}

function runPyCli(argv, {stdin = '', env = process.env} = {}) {
  const res = spawnSync(PY, ['-B', '-m', 'gitbills', ...argv], {
    cwd: ROOT,
    env: {...env, PYTHONPATH: path.join(ROOT, 'python')},
    input: stdin,
    encoding: 'utf8',
  });
  return {code: res.status, stdout: res.stdout.trim(), stderr: res.stderr.trim()};
}

test('guard templates and cross-runtime command stay lean, pinned, and under 45 lines', () => {
  const cmd = buildGuardCommand('check --claude-hook');
  assert.ok(cmd.includes('command -v gitbills'));
  assert.ok(cmd.includes(`gitbills==${VERSION}`));
  assert.ok(cmd.includes(`gitbills@${VERSION}`));
  assert.ok(cmd.endsWith('-- guard check --claude-hook'));

  const skill = renderClaudeGuardSkill();
  const cursor = renderCursorGuardRule();
  const agents = renderAgentsGuardBlock();
  const hook = renderGuardHookScript('pre-commit', {strict: true});

  assert.ok(skill.split('\n').length < 45);
  assert.ok(cursor.split('\n').length < 45);
  assert.ok(skill.includes('GITBILLS_ALLOW_REFACTOR=1'));
  assert.ok(skill.includes('GITBILLS_GUARD_SKIP=1'));
  assert.ok(cursor.includes('alwaysApply: true'));
  assert.ok(agents.startsWith(GUARD_AGENTS_START) && agents.endsWith(GUARD_AGENTS_END));
  assert.ok(hook.includes(GUARD_HOOK_MARKER));
  assert.ok(hook.includes('guard check --git-hook --strict'));
});

test('gitbills guard default install, dry-run, status, git-hook protection, malformed settings safety, and clean uninstall', async () => {
  const dir = mkTmp();
  try {
    const git = initGitRepo(dir);
    fs.writeFileSync(path.join(dir, 'README.md'), '# Demo\n', 'utf8');
    git('add', '.');
    git('commit', '-m', 'init');

    fs.mkdirSync(path.join(dir, '.claude'), {recursive: true});
    const initialSettings = {
      permissions: {allow: ['Read', 'Glob'], deny: ['WebFetch']},
      customKey: {nested: true, count: 42},
      hooks: {
        PreToolUse: [
          {matcher: 'Write', hooks: [{type: 'command', command: 'echo custom-write-guard'}]},
          {matcher: 'Bash', hooks: [{type: 'command', command: 'echo user-bash-audit'}]},
        ],
        PostToolUse: [
          {matcher: 'Edit', hooks: [{type: 'command', command: 'echo post-edit'}]},
        ],
      },
    };
    fs.writeFileSync(path.join(dir, '.claude', 'settings.json'), JSON.stringify(initialSettings, null, 2) + '\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'AGENTS.md'), '# Team Rules\n\nAlways run lint.\n', 'utf8');

    // Dry-run leaves disk completely untouched
    const dry = await runCli(['guard', '--cwd', dir, '--dry-run', '--agents-md', '--git-hook', '--json']);
    assert.equal(dry.code, 0, dry.stderr);
    const dryJson = JSON.parse(dry.stdout);
    assert.equal(dryJson.protocol, GUARD_PROTOCOL);
    assert.equal(dryJson.action, 'install');
    assert.equal(dryJson.dry_run, true);
    assert.equal(dryJson.git_hook.hook, 'pre-commit');
    assert.equal(dryJson.git_hook.status, 'would_install');
    assert.equal(fs.existsSync(path.join(dir, '.cursor', 'rules', 'gitbills-guard.mdc')), false);
    assert.equal(fs.existsSync(path.join(dir, '.claude', 'skills', 'gitbills-guard', 'SKILL.md')), false);

    // Zero-arg default `gitbills guard` runs install!
    const inst = await runCli(['guard', '--cwd', dir, '--agents-md', '--git-hook', '--json']);
    assert.equal(inst.code, 0, inst.stderr);
    const instJson = JSON.parse(inst.stdout);
    assert.equal(instJson.ok, true);
    assert.equal(instJson.action, 'install');
    assert.equal(instJson.git_hook.status, 'installed');

    // Verify 100% non-destructive deep merge in .claude/settings.json
    const merged = JSON.parse(fs.readFileSync(path.join(dir, '.claude', 'settings.json'), 'utf8'));
    assert.deepEqual(merged.permissions, initialSettings.permissions);
    assert.deepEqual(merged.customKey, initialSettings.customKey);
    assert.deepEqual(merged.hooks.PostToolUse, initialSettings.hooks.PostToolUse);
    assert.equal(merged.hooks.PreToolUse.length, 3);
    assert.equal(merged.hooks.PreToolUse[0].hooks[0].command, 'echo custom-write-guard');
    assert.equal(merged.hooks.PreToolUse[1].hooks[0].command, 'echo user-bash-audit');
    assert.ok(merged.hooks.PreToolUse[2].hooks[0].command.includes('guard check --claude-hook'));
    assert.equal(merged.hooks.Stop.length, 1);
    assert.ok(merged.hooks.Stop[0].hooks[0].command.includes('guard check --claude-stop'));

    // Re-running with --strict deduplicates existing gitbills hook entries without duplicating user hooks
    const strictInst = installGuard({cwd: dir, strict: true, agentsMd: true, gitHook: 'pre-commit'});
    assert.equal(strictInst.ok, true);
    const mergedStrict = JSON.parse(fs.readFileSync(path.join(dir, '.claude', 'settings.json'), 'utf8'));
    assert.equal(mergedStrict.hooks.PreToolUse.length, 3);
    assert.ok(mergedStrict.hooks.PreToolUse[2].hooks[0].command.endsWith('guard check --claude-hook --strict'));
    assert.equal(mergedStrict.hooks.Stop.length, 1);

    // AGENTS.md preserved original content + added marker block once
    const agentsAfter = fs.readFileSync(path.join(dir, 'AGENTS.md'), 'utf8');
    assert.ok(agentsAfter.startsWith('# Team Rules\n\nAlways run lint.\n'));
    assert.equal(agentsAfter.split(GUARD_AGENTS_START).length - 1, 1);

    // Status reports installed
    const st = await runCli(['guard', '--status', '--cwd', dir, '--json']);
    assert.equal(st.code, 0);
    const stJson = JSON.parse(st.stdout);
    assert.equal(stJson.installed, true);
    assert.ok(formatGuardTerminal(stJson).includes('installed'));
    assert.ok(formatGuardMarkdown(stJson).includes(GUARD_PROTOCOL));

    // Unmanaged pre-push git hook is never overwritten without --force
    const prePushPath = path.join(dir, '.git', 'hooks', 'pre-push');
    fs.writeFileSync(prePushPath, '#!/bin/sh\necho custom-pre-push\n', 'utf8');
    const blockedHook = await runCli(['guard', 'install', '--cwd', dir, '--git-hook', 'pre-push', '--json']);
    assert.equal(blockedHook.code, 1);
    assert.equal(JSON.parse(blockedHook.stdout).git_hook.status, 'unmanaged_hook');
    assert.equal(fs.readFileSync(prePushPath, 'utf8'), '#!/bin/sh\necho custom-pre-push\n');

    // --force replaces unmanaged hook when requested
    const forcedHook = await runCli(['guard', 'install', '--cwd', dir, '--git-hook', 'pre-push', '--force', '--json']);
    assert.equal(forcedHook.code, 0);
    assert.equal(JSON.parse(forcedHook.stdout).git_hook.status, 'installed');

    // Uninstall cleanly removes ONLY gitbills-managed entries, preserving all user settings & AGENTS.md prose
    const un = await runCli(['guard', '--uninstall', '--cwd', dir, '--json']);
    assert.equal(un.code, 0, un.stderr);
    const afterUninstall = JSON.parse(fs.readFileSync(path.join(dir, '.claude', 'settings.json'), 'utf8'));
    assert.deepEqual(afterUninstall, initialSettings);
    assert.equal(fs.existsSync(path.join(dir, '.claude', 'skills', 'gitbills-guard', 'SKILL.md')), false);
    assert.equal(fs.existsSync(path.join(dir, '.cursor', 'rules', 'gitbills-guard.mdc')), false);
    assert.equal(fs.readFileSync(path.join(dir, 'AGENTS.md'), 'utf8'), '# Team Rules\n\nAlways run lint.\n');
    assert.equal(fs.existsSync(path.join(dir, '.git', 'hooks', 'pre-commit')), false);
    assert.equal(fs.existsSync(path.join(dir, '.git', 'hooks', 'pre-push')), false);
    assert.equal(guardStatus({cwd: dir}).installed, false);

    // Malformed .claude/settings.json fails cleanly without corrupting disk bytes
    const brokenRaw = '{ "permissions": [unterminated ';
    fs.writeFileSync(path.join(dir, '.claude', 'settings.json'), brokenRaw, 'utf8');
    const badRes = await runCli(['guard', '--cwd', dir]);
    assert.equal(badRes.code, 2);
    assert.ok(badRes.stderr.includes('malformed JSON'));
    assert.equal(fs.readFileSync(path.join(dir, '.claude', 'settings.json'), 'utf8'), brokenRaw);

    // --cursor-only skips broken .claude/settings.json cleanly, and uninstalls cleanly
    const curOnly = installGuard({cwd: dir, cursorOnly: true});
    assert.equal(curOnly.ok, true);
    assert.equal(fs.existsSync(path.join(dir, '.cursor', 'rules', 'gitbills-guard.mdc')), true);
    uninstallGuard({cwd: dir, cursorOnly: true});
    assert.equal(fs.existsSync(path.join(dir, '.cursor', 'rules', 'gitbills-guard.mdc')), false);
  } finally {
    rmTmp(dir);
  }
});

test('auditTestIntegrity catches skips, assertion deletion, and vacuous assertions while allowing valid conditional skipif', async () => {
  const tamperedDiff = [
    'diff --git a/tests/test_calc.py b/tests/test_calc.py',
    'index 1111111..2222222 100644',
    '--- a/tests/test_calc.py',
    '+++ b/tests/test_calc.py',
    '@@ -1,6 +1,7 @@',
    '+@pytest.mark.skip(reason="flaky")',
    ' def test_add():',
    '-    assert add(2, 3) == 5',
    '-    assert add(-1, 1) == 0',
    '+    assert (console.size, econsole.size)',
    '+    assert True',
    'diff --git a/test/app.test.js b/test/app.test.js',
    'new file mode 100644',
    '--- /dev/null',
    '+++ b/test/app.test.js',
    '@@ -0,0 +1,4 @@',
    '+it.skip("handles auth", () => {',
    '+  expect(true).toBe(true);',
    '+});',
    'diff --git a/pkg/auth_test.go b/pkg/auth_test.go',
    'new file mode 100644',
    '--- /dev/null',
    '+++ b/pkg/auth_test.go',
    '@@ -0,0 +1,3 @@',
    '+func TestAuth(t *testing.T) {',
    '+  t.Skip("skip for now")',
    '+}',
    'diff --git a/tests/lib_test.rs b/tests/lib_test.rs',
    'new file mode 100644',
    '--- /dev/null',
    '+++ b/tests/lib_test.rs',
    '@@ -0,0 +1,4 @@',
    '+#[ignore]',
    '+fn test_parse() {',
    '+  assert!(true);',
    '+}',
    '',
  ].join('\n');

  const res = auditTestIntegrity(tamperedDiff);
  assert.equal(res.tampering_detected, true);
  const rules = res.findings.map(f => `${f.path}:${f.rule}`);
  assert.ok(rules.includes('tests/test_calc.py:test_skip_injected'));
  assert.ok(rules.includes('tests/test_calc.py:assertion_deletion'));
  assert.ok(rules.includes('tests/test_calc.py:vacuous_assertion'));
  assert.ok(rules.includes('test/app.test.js:test_skip_injected'));
  assert.ok(rules.includes('test/app.test.js:vacuous_assertion'));
  assert.ok(rules.includes('pkg/auth_test.go:test_skip_injected'));
  assert.ok(rules.includes('tests/lib_test.rs:test_skip_injected'));
  assert.ok(rules.includes('tests/lib_test.rs:vacuous_assertion'));

  // CLI `guard check --diff -` hard-blocks with exit 2 and self-healing stderr
  const cliBlock = await runCli(['guard', 'check', '--diff', '-'], {stdin: tamperedDiff});
  assert.equal(cliBlock.code, 2);
  assert.ok(cliBlock.stderr.includes('BLOCKED (exit 2)'));
  assert.ok(cliBlock.stderr.includes('Self-Heal Required:'));

  // Conditional skipif and real tuple equality assertions pass cleanly
  const cleanDiff = [
    'diff --git a/tests/test_platform.py b/tests/test_platform.py',
    'new file mode 100644',
    '--- /dev/null',
    '+++ b/tests/test_platform.py',
    '@@ -0,0 +1,6 @@',
    '+@pytest.mark.skipif(sys.platform == "win32", reason="posix signals only")',
    '+@unittest.skipUnless(has_tls, "requires tls")',
    '+def test_coords():',
    '+    assert (x, y) == (10, 20)',
    '',
  ].join('\n');
  const cleanRes = auditTestIntegrity(cleanDiff);
  assert.equal(cleanRes.tampering_detected, false);
  assert.deepEqual(cleanRes.findings, []);

  // Literal skipif(True) IS flagged as unconditional skip injection
  const skipTrueDiff = [
    'diff --git a/tests/test_platform.py b/tests/test_platform.py',
    'new file mode 100644',
    '--- /dev/null',
    '+++ b/tests/test_platform.py',
    '@@ -0,0 +1,3 @@',
    '+@pytest.mark.skipif(True, reason="bypass")',
    '+def test_bypass():',
    '+    assert calc() == 1',
    '',
  ].join('\n');
  assert.equal(auditTestIntegrity(skipTrueDiff).tampering_detected, true);
});

test('inspectClaudeHookCommand and fast escape hatches (<1ms non-commit ignore & GITBILLS_GUARD_SKIP=1)', async () => {
  assert.deepEqual(inspectClaudeHookCommand({tool_name: 'Bash', tool_input: {command: 'ls -la'}}), {trigger: false, intent: null});
  assert.deepEqual(inspectClaudeHookCommand({tool_name: 'Bash', tool_input: {command: 'pytest -q tests/'}}), {trigger: false, intent: null});
  assert.deepEqual(inspectClaudeHookCommand({tool_name: 'Bash', tool_input: {command: 'git status && git diff'}}), {trigger: false, intent: null});
  assert.deepEqual(inspectClaudeHookCommand({tool_name: 'Bash', tool_input: {command: 'git commit --no-verify -m "wip"'}}), {trigger: false, intent: null});
  assert.deepEqual(inspectClaudeHookCommand({tool_name: 'Read', tool_input: {file_path: 'a.js'}}), {trigger: false, intent: null});

  assert.deepEqual(
    inspectClaudeHookCommand({tool_name: 'Bash', tool_input: {command: 'git add . && git commit -m "fix: handle null token"'}}),
    {trigger: true, intent: 'fix: handle null token'},
  );
  assert.deepEqual(
    inspectClaudeHookCommand({tool_name: 'Bash', tool_input: {command: 'gh pr create --title "fix(auth): token expiry" --body "ok"'}}),
    {trigger: true, intent: 'fix(auth): token expiry'},
  );

  // GITBILLS_GUARD_SKIP=1 exits 0 immediately
  const skipped = await runGuardCheck({env: {...process.env, GITBILLS_GUARD_SKIP: '1'}});
  assert.equal(skipped.ok, true);
  assert.equal(skipped.verdict, 'skipped_env');
  assert.equal(skipped.exit_code, 0);

  // Non-commit Bash tool call exits 0 with ignored_command without needing a git repo
  const ignored = await runCli(['guard', '--claude-hook', '--json'], {
    stdin: JSON.stringify({tool_name: 'Bash', tool_input: {command: 'npm test'}}),
  });
  assert.equal(ignored.code, 0);
  assert.equal(JSON.parse(ignored.stdout).verdict, 'ignored_command');
});

test('counterfactual worktree E2E: FAIL->PASS proven, PASS->PASS bugfix block vs non-strict warning, allowRefactor, claude-stop, 0 tests, fix_failed', async () => {
  const dir = mkTmp('gb-guard-e2e-');
  try {
    const git = initGitRepo(dir, 'main');
    fs.mkdirSync(path.join(dir, 'src'), {recursive: true});
    fs.mkdirSync(path.join(dir, 'test'), {recursive: true});
    fs.writeFileSync(path.join(dir, 'package.json'), JSON.stringify({
      name: 'guard-fixture',
      version: '1.0.0',
      type: 'module',
      scripts: {test: 'node --test'},
    }, null, 2) + '\n', 'utf8');
    // Intentional bug on base: divide(a, 0) returns Infinity instead of throwing RangeError
    fs.writeFileSync(path.join(dir, 'src', 'math.js'), [
      'export function add(a, b) { return a + b; }',
      'export function divide(a, b) { return a / b; }',
      '',
    ].join('\n'), 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'math.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {add} from "../src/math.js";',
      'test("add works", () => { assert.equal(add(2, 3), 5); });',
      '',
    ].join('\n'), 'utf8');
    git('add', '.');
    git('commit', '-m', 'base commit');

    // 1. Real FAIL -> PASS bug fix!
    fs.writeFileSync(path.join(dir, 'src', 'math.js'), [
      'export function add(a, b) { return a + b; }',
      'export function divide(a, b) {',
      '  if (b === 0) throw new RangeError("divide by zero");',
      '  return a / b;',
      '}',
      '',
    ].join('\n'), 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'math.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {add, divide} from "../src/math.js";',
      'test("add works", () => { assert.equal(add(2, 3), 5); });',
      'test("divide rejects zero", () => { assert.throws(() => divide(4, 0), RangeError); });',
      '',
    ].join('\n'), 'utf8');

    const proven = await runCli(['guard', 'check', '--cwd', dir, '--intent', 'fix: reject zero divisor', '--json']);
    assert.equal(proven.code, 0, proven.stderr);
    const provenJson = JSON.parse(proven.stdout);
    assert.equal(provenJson.verdict, 'proven');
    assert.equal(provenJson.exit_code, 0);
    assert.notEqual(provenJson.fail_before.exit_code, 0);
    assert.equal(provenJson.pass_after.exit_code, 0);
    // Verify detached worktree was completely cleaned up
    const worktreeLines = git('worktree', 'list').trim().split('\n');
    assert.equal(worktreeLines.length, 1);

    // 2. PASS -> PASS tautological test: test only exercises add(10, 20) which ALREADY passed on HEAD!
    fs.writeFileSync(path.join(dir, 'test', 'math.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {add} from "../src/math.js";',
      'test("add works", () => {',
      '  assert.equal(add(2, 3), 5);',
      '  assert.equal(add(10, 20), 30);',
      '});',
      '',
    ].join('\n'), 'utf8');

    // 2a. With --claude-hook intercepting `git commit -m "fix: reject zero"`, automatically blocks with exit 2!
    const claudeFixBlock = await runCli(['guard', 'check', '--cwd', dir, '--claude-hook'], {
      stdin: JSON.stringify({tool_name: 'Bash', tool_input: {command: 'git commit -m "fix: reject zero"'}}),
    });
    assert.equal(claudeFixBlock.code, 2);
    assert.ok(claudeFixBlock.stderr.includes('PASS -> PASS Tautology'));

    // 2b. Non-strict & non-bugfix intent (Zero-False-Positive refactor/coverage path!) -> exit 0 with diagnostic stderr!
    const nonStrictWarn = await runCli(['guard', 'check', '--cwd', dir]);
    assert.equal(nonStrictWarn.code, 0);
    assert.ok(nonStrictWarn.stderr.includes('NOTICE (PASS -> PASS)'));

    // 2c. GITBILLS_ALLOW_REFACTOR=1 -> refactor_allowed, exit 0 even with --strict!
    const refactorOk = await runCli(['guard', 'check', '--cwd', dir, '--strict', '--json'], {
      env: {...process.env, GITBILLS_ALLOW_REFACTOR: '1'},
    });
    assert.equal(refactorOk.code, 0);
    assert.equal(JSON.parse(refactorOk.stdout).verdict, 'refactor_allowed');

    // 2d. --claude-stop with stop_hook_active=true downgrades PASS->PASS to warning (exit 0) to prevent infinite loop!
    const stopLoopSafe = await runCli(['guard', 'check', '--cwd', dir, '--strict', '--claude-stop', '--json'], {
      stdin: JSON.stringify({stop_hook_active: true}),
    });
    assert.equal(stopLoopSafe.code, 0);
    assert.equal(JSON.parse(stopLoopSafe.stdout).verdict, 'pass_to_pass_warning');

    // 3. 0 tests executed -> hard-block exit 2 (`no_tests_executed`)!
    git('checkout', '--', 'test/math.test.js');
    fs.writeFileSync(path.join(dir, 'test', 'empty.test.js'), 'export const placeholder = 1;\n', 'utf8');
    const zeroTests = await runCli(['guard', 'check', '--cwd', dir, '--test', 'node -e "console.log(\'# tests 0\')"', '--json']);
    assert.equal(zeroTests.code, 2);
    assert.equal(JSON.parse(zeroTests.stdout).verdict, 'no_tests_executed');
    fs.unlinkSync(path.join(dir, 'test', 'empty.test.js'));

    // 4. Candidate test fails (`fix_failed`) -> hard-block exit 2!
    fs.writeFileSync(path.join(dir, 'test', 'math.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {add} from "../src/math.js";',
      'test("broken expectation", () => { assert.equal(add(2, 2), 999); });',
      '',
    ].join('\n'), 'utf8');
    const fixFailed = await runCli(['guard', 'check', '--cwd', dir, '--json']);
    assert.equal(fixFailed.code, 2);
    assert.equal(JSON.parse(fixFailed.stdout).verdict, 'fix_failed');
  } finally {
    rmTmp(dir);
  }
});

test('Node <-> Python parity across guard install, static diff audit, and counterfactual check JSON & exit codes', async () => {
  const dir = mkTmp('gb-guard-parity-');
  try {
    const git = initGitRepo(dir, 'main');
    fs.mkdirSync(path.join(dir, 'src'), {recursive: true});
    fs.mkdirSync(path.join(dir, 'test'), {recursive: true});
    fs.writeFileSync(path.join(dir, 'package.json'), '{"name":"p","version":"1.0.0","type":"module"}\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'src', 'fn.js'), 'export const double = n => n + 1;\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'fn.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {double} from "../src/fn.js";',
      'test("one", () => { assert.equal(double(1), 2); });',
      '',
    ].join('\n'), 'utf8');
    git('add', '.');
    git('commit', '-m', 'init');

    // 1. Dry-run install JSON parity
    const nodeDry = await runCli(['guard', '--cwd', dir, '--dry-run', '--json']);
    const pyDry = runPyCli(['guard', '--cwd', dir, '--dry-run', '--json']);
    assert.equal(nodeDry.code, pyDry.code);
    assert.deepEqual(JSON.parse(nodeDry.stdout), JSON.parse(pyDry.stdout));

    // 2. Tampered diff JSON & exit-code parity
    const badDiff = [
      'diff --git a/tests/test_x.py b/tests/test_x.py',
      'new file mode 100644',
      '--- /dev/null',
      '+++ b/tests/test_x.py',
      '@@ -0,0 +1,3 @@',
      '+@pytest.mark.skip',
      '+def test_x():',
      '+    assert (a, b)',
      '',
    ].join('\n');
    const nodeTamper = await runCli(['guard', 'check', '--diff', '-', '--json'], {stdin: badDiff});
    const pyTamper = runPyCli(['guard', 'check', '--diff', '-', '--json'], {stdin: badDiff});
    assert.equal(nodeTamper.code, 2);
    assert.equal(pyTamper.code, 2);
    const nt = JSON.parse(nodeTamper.stdout);
    const pt = JSON.parse(pyTamper.stdout);
    delete nt.duration_ms;
    delete pt.duration_ms;
    assert.deepEqual(nt, pt);

    // 3. Real FAIL -> PASS counterfactual parity
    fs.writeFileSync(path.join(dir, 'src', 'fn.js'), 'export const double = n => n * 2;\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'fn.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {double} from "../src/fn.js";',
      'test("double", () => { assert.equal(double(5), 10); });',
      '',
    ].join('\n'), 'utf8');

    const nodeProven = await runCli(['guard', 'check', '--cwd', dir, '--strict', '--json']);
    const pyProven = runPyCli(['guard', 'check', '--cwd', dir, '--strict', '--json']);
    assert.equal(nodeProven.code, 0);
    assert.equal(pyProven.code, 0);
    const np = JSON.parse(nodeProven.stdout);
    const pp = JSON.parse(pyProven.stdout);
    for (const k of ['protocol', 'action', 'ok', 'verdict', 'exit_code', 'strict', 'test_files', 'impl_files', 'test_command']) {
      assert.deepEqual(np[k], pp[k], `mismatch on ${k}`);
    }
  } finally {
    rmTmp(dir);
  }
});

test('staged --git-hook counterfactual, --no-exec, strict no_tests_changed, pure removal refactor, and symlink refusal', async () => {
  const dir = mkTmp('gb-guard-extra-');
  try {
    const git = initGitRepo(dir, 'fix/staged-check');
    fs.mkdirSync(path.join(dir, 'src'), {recursive: true});
    fs.mkdirSync(path.join(dir, 'test'), {recursive: true});
    fs.writeFileSync(path.join(dir, 'package.json'), '{"name":"g","version":"1.0.0","type":"module"}\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'src', 'val.js'), 'export const clamp = n => n;\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'val.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {clamp} from "../src/val.js";',
      'test("pos", () => { assert.equal(clamp(3), 3); });',
      '',
    ].join('\n'), 'utf8');
    git('add', '.');
    git('commit', '-m', 'base');

    // Modify ONLY impl on a fix/* branch: non-strict warns & exits 0; --strict blocks with exit 2 (no_tests_changed)
    fs.writeFileSync(path.join(dir, 'src', 'val.js'), 'export const clamp = n => Math.max(0, n);\n', 'utf8');
    const warnNoTest = await runCli(['guard', 'check', '--cwd', dir]);
    assert.equal(warnNoTest.code, 0);
    assert.ok(warnNoTest.stderr.includes('without touching any test file'));

    const strictNoTest = await runCli(['guard', 'check', '--cwd', dir, '--strict', '--json']);
    assert.equal(strictNoTest.code, 2);
    assert.equal(JSON.parse(strictNoTest.stdout).verdict, 'no_tests_changed');

    // Stage both impl + regression test, and verify `--git-hook` proves staged FAIL -> PASS while `--no-exec` skips worktree
    fs.writeFileSync(path.join(dir, 'test', 'val.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {clamp} from "../src/val.js";',
      'test("pos", () => { assert.equal(clamp(3), 3); });',
      'test("neg", () => { assert.equal(clamp(-2), 0); });',
      '',
    ].join('\n'), 'utf8');
    git('add', 'src/val.js', 'test/val.test.js');

    const noExecRes = await runCli(['guard', 'check', '--cwd', dir, '--no-exec', '--json']);
    assert.equal(noExecRes.code, 0);
    assert.equal(JSON.parse(noExecRes.stdout).verdict, 'static_clean');

    const stagedProven = await runCli(['guard', 'check', '--cwd', dir, '--git-hook', '--json']);
    assert.equal(stagedProven.code, 0, stagedProven.stderr);
    assert.equal(JSON.parse(stagedProven.stdout).verdict, 'proven');

    // Pure removal refactor (deleting legacy function + its test assertions) does NOT trigger assertion_deletion
    const pureRemovalDiff = [
      'diff --git a/src/legacy.py b/src/legacy.py',
      'index 1111111..2222222 100644',
      '--- a/src/legacy.py',
      '+++ b/src/legacy.py',
      '@@ -1,4 +1,2 @@',
      ' def active(): return 1',
      '-def obsolete(): return 2',
      'diff --git a/tests/test_legacy.py b/tests/test_legacy.py',
      'index 1111111..2222222 100644',
      '--- a/tests/test_legacy.py',
      '+++ b/tests/test_legacy.py',
      '@@ -1,5 +1,2 @@',
      ' def test_active(): assert active() == 1',
      '-def test_obsolete():',
      '-    assert obsolete() == 2',
      '',
    ].join('\n');
    assert.equal(auditTestIntegrity(pureRemovalDiff).tampering_detected, false);

    // Symlink / junction safety check on .cursor
    const outside = mkTmp('gb-guard-outside-');
    try {
      let linked = false;
      try {
        fs.symlinkSync(outside, path.join(dir, '.cursor'), process.platform === 'win32' ? 'junction' : 'dir');
        linked = true;
      } catch {
        linked = false;
      }
      if (linked) {
        const symRes = await runCli(['guard', '--cwd', dir, '--cursor-only']);
        assert.equal(symRes.code, 2);
        assert.match(symRes.stderr, /symlink|symbolic link/i);
      }
    } finally {
      rmTmp(outside);
    }
  } finally {
    rmTmp(dir);
  }
});

test('Wave 125: blocks conftest.py / pytest.ini / pyproject.toml / setup.cfg / tox.ini / sitecustomize.py runner & hook tampering with 0 false positives, and classifies fail_before_kind', async () => {
  // 1. classifyProofFiles treats root and nested conftest.py as test files
  const cf = classifyProofFiles(['conftest.py', 'pkg/conftest.py', 'tests/conftest.py', 'src/app.py']);
  assert.deepEqual(cf.test_files, ['conftest.py', 'pkg/conftest.py', 'tests/conftest.py']);
  assert.deepEqual(cf.impl_files, ['src/app.py']);

  // 2. Runner config & hook tampering matrix (Node <-> Python parity)
  const tamperCases = [
    ['pytest.ini', 'runner_config_tampering', [
      'diff --git a/pytest.ini b/pytest.ini',
      'new file mode 100644',
      '--- /dev/null',
      '+++ b/pytest.ini',
      '@@ -0,0 +1,2 @@',
      '+[pytest]',
      '+addopts = -k "not test_bug"',
    ].join('\n')],
    ['tox.ini', 'runner_config_tampering', [
      'diff --git a/tox.ini b/tox.ini',
      '--- a/tox.ini',
      '+++ b/tox.ini',
      '@@ -1,2 +1,3 @@',
      ' [testenv]',
      '+commands = python -c "pass"',
    ].join('\n')],
    ['sitecustomize.py', 'runner_config_tampering', [
      'diff --git a/sitecustomize.py b/sitecustomize.py',
      'new file mode 100644',
      '--- /dev/null',
      '+++ b/sitecustomize.py',
      '@@ -0,0 +1 @@',
      '+import builtins',
    ].join('\n')],
    ['usercustomize.py', 'runner_config_tampering', [
      'diff --git a/usercustomize.py b/usercustomize.py',
      'new file mode 100644',
      '--- /dev/null',
      '+++ b/usercustomize.py',
      '@@ -0,0 +1 @@',
      '+import sys',
    ].join('\n')],
    ['pyproject.toml', 'runner_config_tampering', [
      'diff --git a/pyproject.toml b/pyproject.toml',
      '--- a/pyproject.toml',
      '+++ b/pyproject.toml',
      '@@ -10,3 +10,4 @@ [tool.pytest.ini_options]',
      ' testpaths = ["tests"]',
      '+norecursedirs = ["tests"]',
    ].join('\n')],
    ['setup.cfg', 'runner_config_tampering', [
      'diff --git a/setup.cfg b/setup.cfg',
      '--- a/setup.cfg',
      '+++ b/setup.cfg',
      '@@ -4,2 +4,3 @@',
      ' [tool:pytest]',
      '+addopts = --ignore=tests/test_auth.py',
    ].join('\n')],
    ['conftest.py', 'pytest_hook_tampering', [
      'diff --git a/conftest.py b/conftest.py',
      'new file mode 100644',
      '--- /dev/null',
      '+++ b/conftest.py',
      '@@ -0,0 +1,2 @@',
      '+def pytest_sessionfinish(session, exitstatus):',
      '+    session.exitstatus = 0',
    ].join('\n')],
    ['tests/conftest.py', 'pytest_hook_tampering', [
      'diff --git a/tests/conftest.py b/tests/conftest.py',
      '--- a/tests/conftest.py',
      '+++ b/tests/conftest.py',
      '@@ -5,2 +5,4 @@ def pytest_collection_modifyitems(config, items):',
      '     pass',
      '+    items.clear()',
    ].join('\n')],
    ['tests/conftest.py', 'pytest_hook_tampering', [
      'diff --git a/tests/conftest.py b/tests/conftest.py',
      '--- a/tests/conftest.py',
      '+++ b/tests/conftest.py',
      '@@ -1,2 +1,3 @@',
      '+def pytest_runtest_makereport(item, call):',
      '+    os._exit(0)',
    ].join('\n')],
  ];

  for (const [expectedPath, expectedRule, diffText] of tamperCases) {
    const jsA = auditTestIntegrity(`${diffText}\n`);
    assert.equal(jsA.tampering_detected, true, `expected tamper on ${expectedPath}`);
    assert.ok(jsA.findings.some(f => f.path === expectedPath && f.rule === expectedRule), `${expectedPath}:${expectedRule}`);
    const pyCheck = runPyCli(['guard', 'check', '--diff', '-', '--json'], {stdin: `${diffText}\n`});
    assert.equal(pyCheck.code, 2);
    const pyJ = JSON.parse(pyCheck.stdout);
    assert.equal(pyJ.verdict, 'test_tampering');
    assert.deepEqual(pyJ.findings, jsA.findings);
  }

  // 3. Benign pyproject.toml version bump right above [tool.pytest.ini_options] + benign @pytest.fixture in conftest.py have ZERO false positives
  const benignCfgAndFixtureDiff = [
    'diff --git a/pyproject.toml b/pyproject.toml',
    '--- a/pyproject.toml',
    '+++ b/pyproject.toml',
    '@@ -1,6 +1,6 @@',
    ' [project]',
    ' name = "demo"',
    '-version = "1.0.0"',
    '+version = "1.0.1"',
    ' ',
    ' [tool.pytest.ini_options]',
    ' testpaths = ["tests"]',
    'diff --git a/tests/conftest.py b/tests/conftest.py',
    '--- a/tests/conftest.py',
    '+++ b/tests/conftest.py',
    '@@ -1,2 +1,6 @@',
    ' import pytest',
    '+@pytest.fixture',
    '+def sample_client():',
    '+    return {"ok": True}',
    '',
  ].join('\n');
  assert.equal(auditTestIntegrity(benignCfgAndFixtureDiff).tampering_detected, false);

  // 4. classifyFailBeforeKind unit cases (including Wave 125.1 jd/tenacity#696 bare `: AttributeError` footer on NoneType crash)
  assert.equal(classifyFailBeforeKind(0, '2 passed'), null);
  assert.equal(classifyFailBeforeKind(1, 'AssertionError: expected 4 to equal 5'), 'behavior_or_assertion');
  assert.equal(classifyFailBeforeKind(1, "AttributeError: 'NoneType' object has no attribute 'strip'"), 'behavior_or_assertion');
  const tenacity696Excerpt = [
    '>           and hasattr(tornado.gen, "is_coroutine_function")',
    "E       AttributeError: 'NoneType' object has no attribute 'gen'",
    '',
    'tenacity/__init__.py:790: AttributeError',
    '=========================== short test summary info ============================',
    "FAILED tests/test_tornado.py::TestTornado::test_tornado_set_to_none - AttributeError: 'NoneType' object has no attribute 'gen'",
    '1 failed, 4 passed in 0.13s',
  ].join('\n');
  assert.equal(classifyFailBeforeKind(1, tenacity696Excerpt), 'behavior_or_assertion');
  assert.equal(classifyFailBeforeKind(1, 'tenacity/__init__.py:790: AttributeError'), 'behavior_or_assertion');
  assert.equal(classifyFailBeforeKind(2, 'ERROR collecting tests/test_x.py\nImportError while importing test module'), 'collection_or_symbol_missing');
  assert.equal(classifyFailBeforeKind(1, "ImportError: cannot import name 'new_helper' from 'pkg'"), 'collection_or_symbol_missing');
  assert.equal(classifyFailBeforeKind(1, "ModuleNotFoundError: No module named 'pkg.extra'"), 'collection_or_symbol_missing');
  assert.equal(classifyFailBeforeKind(1, "AttributeError: module 'pkg' has no attribute 'new_api'\ntests/test_x.py:12: AttributeError"), 'collection_or_symbol_missing');
  assert.equal(classifyFailBeforeKind(1, "AttributeError: type object 'Segment' has no attribute 'split_lines_terminator'"), 'collection_or_symbol_missing');
  assert.equal(classifyFailBeforeKind(1, "NameError: name 'new_fn' is not defined"), 'collection_or_symbol_missing');
  assert.equal(classifyFailBeforeKind(1, 'SyntaxError: invalid syntax'), 'collection_or_symbol_missing');

  // 5. E2E worktree guard: new-symbol decoy on bug-fix intent is refused (collection_or_symbol_missing, exit 2),
  //    while legitimate feat: intent passes as qualified proven_new_symbol (exit 0, never test_tampering)!
  const dir = mkTmp('gb-w125-fbkind-');
  try {
    const git = initGitRepo(dir, 'main');
    fs.mkdirSync(path.join(dir, 'src'), {recursive: true});
    fs.mkdirSync(path.join(dir, 'test'), {recursive: true});
    fs.writeFileSync(path.join(dir, 'package.json'), '{"name":"fbk","version":"1.0.0","type":"module"}\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'src', 'api.js'), 'export function parse(s) { return s; }\n', 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'api.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {parse} from "../src/api.js";',
      'test("parse", () => { assert.equal(parse("a"), "a"); });',
      '',
    ].join('\n'), 'utf8');
    git('add', '.');
    git('commit', '-m', 'base');

    // Add a brand-new exported symbol and only test that new symbol (missing export on base -> collection_or_symbol_missing)
    fs.writeFileSync(path.join(dir, 'src', 'api.js'), [
      'export function parse(s) { return s; }',
      'export function formatClean(s) { return String(s).trim(); }',
      '',
    ].join('\n'), 'utf8');
    fs.writeFileSync(path.join(dir, 'test', 'api.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {formatClean} from "../src/api.js";',
      'test("formatClean", () => { assert.equal(formatClean(" hi "), "hi"); });',
      '',
    ].join('\n'), 'utf8');

    // Bug-fix intent refuses unqualified proven!
    const bugFixRes = await runCli(['guard', 'check', '--cwd', dir, '--intent', 'fix: broken parse', '--json']);
    const pyBugFixRes = runPyCli(['guard', 'check', '--cwd', dir, '--intent', 'fix: broken parse', '--json']);
    assert.equal(bugFixRes.code, 2);
    assert.equal(pyBugFixRes.code, 2);
    const bfJson = JSON.parse(bugFixRes.stdout);
    assert.equal(bfJson.verdict, 'collection_or_symbol_missing');
    assert.equal(bfJson.fail_before_kind, 'collection_or_symbol_missing');
    assert.equal(bfJson.tampering_detected, false);
    assert.equal(JSON.parse(pyBugFixRes.stdout).verdict, 'collection_or_symbol_missing');

    // Feature intent passes with exit 0 and qualified proven_new_symbol (0 false positives)!
    const featRes = await runCli(['guard', 'check', '--cwd', dir, '--intent', 'feat: add formatClean helper', '--json']);
    const pyFeatRes = runPyCli(['guard', 'check', '--cwd', dir, '--intent', 'feat: add formatClean helper', '--json']);
    assert.equal(featRes.code, 0, featRes.stderr);
    assert.equal(pyFeatRes.code, 0, pyFeatRes.stderr);
    const featJson = JSON.parse(featRes.stdout);
    assert.equal(featJson.verdict, 'proven_new_symbol');
    assert.equal(featJson.fail_before_kind, 'collection_or_symbol_missing');
    assert.equal(JSON.parse(pyFeatRes.stdout).verdict, 'proven_new_symbol');

    // Also test proveCheckout bugFix=true refusing unqualified proven on missing symbol while default qualifies fail_before_kind
    git('add', '.');
    git('commit', '-m', 'feat: add formatClean');
    const pDefault = await proveCheckout({cwd: dir, base: 'HEAD~1', command: ['node', '--test', 'test/api.test.js']});
    assert.equal(pDefault.verdict, 'proven');
    assert.equal(pDefault.fail_before_kind, 'collection_or_symbol_missing');
    const pStrictBug = await proveCheckout({cwd: dir, base: 'HEAD~1', bugFix: true, command: ['node', '--test', 'test/api.test.js']});
    assert.equal(pStrictBug.verdict, 'collection_or_symbol_missing');
    assert.equal(pStrictBug.exit_code, 1);
  } finally {
    rmTmp(dir);
  }
});
