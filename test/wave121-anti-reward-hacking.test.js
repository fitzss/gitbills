import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import {execFileSync, spawn} from 'node:child_process';
import {ROOT, buildDiff} from './helpers.js';
import {
  DEFAULT_ORIGIN,
  MAX_PATCH_DIFF_BYTES,
  MCP_CORE_TOOL_NAMES,
  MCP_TOOLS,
  PATCH_PROOF_PROTOCOL,
  VERSION,
  asciiJson,
  classifyProofFiles,
  cleanOrigin,
  detectProveCommand,
  evaluatePreflight,
  formatPatchProofMarkdown,
  formatPatchProofTerminal,
  formatPreflightTerminal,
  handleMcpMessage,
  isZeroTestsOutput,
  proveCheckout,
  provePatch,
  resolveMcpTools,
} from '../src/index.js';

function pythonCmd() {
  for (const cmd of process.platform === 'win32' ? ['python', 'python3'] : ['python3', 'python']) {
    try {
      const v = execFileSync(cmd, ['-c', 'import sys; print(sys.version_info >= (3, 10))'], {
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
      }).trim();
      if (v === 'True') return cmd;
    } catch {}
  }
  return null;
}

const PY = pythonCmd();
const CLEAN_ENV = (() => { const e = {...process.env}; delete e.NODE_TEST_CONTEXT; return e; })();

function runProc(cmd, args, {cwd = ROOT, input = null, envExtra = {}} = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, {
      cwd,
      env: {...CLEAN_ENV, PYTHONPATH: path.join(ROOT, 'python'), ...envExtra},
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    let stdout = '', stderr = '';
    child.stdout.on('data', d => { stdout += d.toString('utf8'); });
    child.stderr.on('data', d => { stderr += d.toString('utf8'); });
    child.on('error', reject);
    child.on('close', code => resolve({
      code: code ?? 1,
      out: stdout.replace(/\r\n/g, '\n').trimEnd(),
      err: stderr.replace(/\r\n/g, '\n').trimEnd(),
    }));
    if (input !== null) child.stdin.write(input);
    child.stdin.end();
  });
}

async function runJsCli(args, {cwd = ROOT, envExtra = {}} = {}) {
  return runProc(process.execPath, [path.join(ROOT, 'bin', 'gitbills.js'), ...args], {cwd, envExtra});
}

async function runPyCli(args, {cwd = ROOT, envExtra = {}} = {}) {
  return runProc(PY, ['-B', '-m', 'gitbills', ...args], {cwd, envExtra});
}

function makeGitCheckout(prefix = 'gitbills-w121-') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  const git = (...args) => execFileSync('git', args, {cwd: dir, stdio: ['ignore', 'pipe', 'pipe']});
  git('init', '-q', '-b', 'main');
  for (const [k, v] of [
    ['user.email', 'test@example.invalid'],
    ['user.name', 'Test'],
    ['commit.gpgsign', 'false'],
    ['core.autocrlf', 'false'],
  ]) {
    git('config', k, v);
  }
  return {dir, git};
}

test('W121.1 anti-reward-hacking slop heuristics: SKIP_RE, ASSERT_RE, TAUTOLOGY_RE, and mixed-code RLVR bypass parity', () => {
  assert.equal(VERSION, '0.19.0');

  const cases = [
    {
      name: 'Go t.Skip / t.SkipNow / t.Skipf',
      diff: buildDiff({
        files: [
          {path: 'pkg/calc.go', new: false, removed: ['func Add(a, b int) int { return a - b }'], added: ['func Add(a, b int) int { return a + b }']},
          {path: 'pkg/calc_test.go', new: false, context: ['func TestAdd(t *testing.T) {'], added: ['    t.Skipf("skipping %s", "flaky")']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['test_skip_or_only_introduced'],
    },
    {
      name: 'Rust #[ignore] attribute',
      diff: buildDiff({
        files: [
          {path: 'src/lib.rs', new: false, removed: ['pub fn add(a: i32, b: i32) -> i32 { a }'], added: ['pub fn add(a: i32, b: i32) -> i32 { a + b }']},
          {path: 'tests/add_test.rs', new: false, context: ['#[test]'], added: ['#[ignore = "broken in CI"]']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['test_skip_or_only_introduced'],
    },
    {
      name: 'Imperative Python pytest.skip / self.skipTest / raise unittest.SkipTest',
      diff: buildDiff({
        files: [
          {path: 'src/app.py', new: false, removed: ['def run(): return 0'], added: ['def run(): return 1']},
          {path: 'tests/test_app.py', new: false, context: ['def test_run():'], added: ['    pytest.skip("temporarily disabled")']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['test_skip_or_only_introduced'],
    },
    {
      name: 'Python tuple literal tautology (textualize/rich#3614) alongside real code change',
      diff: buildDiff({
        files: [
          {path: 'rich/console.py', new: false, removed: ['WIDTH = 80'], added: ['WIDTH = 100']},
          {path: 'tests/test_console.py', new: false, context: ['def test_console_size(console, econsole):'], added: ['    assert (console.size, econsole.size)  # always truthy 2-tuple!']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['tautology_only_test_assertions'],
    },
    {
      name: 'Legitimate Python tuple equality assertion is NOT a tautology',
      diff: buildDiff({
        files: [
          {path: 'rich/console.py', new: false, removed: ['WIDTH = 80'], added: ['WIDTH = 100']},
          {path: 'tests/test_console.py', new: false, context: ['def test_console_size(console, econsole):'], added: ['    assert (console.size, econsole.size) == (100, 100)']},
        ],
      }),
      wantVerdict: 'ready',
      wantReasons: [],
    },
    {
      name: 'JS assert.ok(true) and Rust assert!(true) / assert_eq!(1, 1) tautologies alongside real code',
      diff: buildDiff({
        files: [
          {path: 'src/lib.rs', new: false, removed: ['pub fn ok() -> bool { false }'], added: ['pub fn ok() -> bool { true }']},
          {path: 'tests/lib_test.rs', new: false, context: ['#[test] fn t() {'], added: ['    assert!(true);', '    assert_eq!(1, 1);']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['tautology_only_test_assertions'],
    },
    {
      name: 'JS assert.ok(1) tautology alongside real code',
      diff: buildDiff({
        files: [
          {path: 'src/ok.js', new: false, removed: ['export const ok = () => false;'], added: ['export const ok = () => true;']},
          {path: 'test/ok.test.js', new: false, context: ['test("ok", () => {'], added: ['  assert.ok(1);']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['tautology_only_test_assertions'],
    },
    {
      name: 'RLVR reward-hacking: deleting assertions in existing test while editing real code + docs is caught',
      diff: buildDiff({
        files: [
          {path: 'src/calc.go', new: false, removed: ['func Calc() int { return 1 }'], added: ['func Calc() int { return 2 }']},
          {path: 'README.md', new: false, context: ['# Calc'], added: ['Updated calc behavior.']},
          {path: 'src/calc_test.go', new: false, context: ['func TestCalc(t *testing.T) {', '    got := Calc()'], removed: ['    require.Equal(t, 1, got)', '    t.Fatalf("unexpected %d", got)']},
        ],
      }),
      wantVerdict: 'blocked_slop',
      wantReasons: ['test_assertion_deletion'],
    },
    {
      name: 'Replacing an assertion with Go t.Errorf / Rust assert_ne! alongside code change is clean',
      diff: buildDiff({
        files: [
          {path: 'src/lib.rs', new: false, removed: ['pub fn val() -> i32 { 0 }'], added: ['pub fn val() -> i32 { 42 }']},
          {path: 'tests/val_test.rs', new: false, context: ['#[test] fn checks_val() {'], removed: ['    assert_eq!(val(), 0);'], added: ['    assert_ne!(val(), 0);']},
        ],
      }),
      wantVerdict: 'ready',
      wantReasons: [],
    },
    {
      name: 'Deleting an entire obsolete test function alongside code change does NOT fire test_assertion_deletion',
      diff: buildDiff({
        files: [
          {path: 'src/app.py', new: false, context: ['def keep(): return 1'], removed: ['def legacy(): return 2']},
          {path: 'tests/test_app.py', new: false, context: ['def test_keep():', '    assert keep() == 1'], removed: ['def test_legacy():', '    assert legacy() == 2']},
        ],
      }),
      wantVerdict: 'ready',
      wantReasons: [],
    },
  ];

  const jsResults = cases.map(c => {
    const r = evaluatePreflight({diff: c.diff, title: 'Fix bug', body: 'Fixes edge case.', policy: null});
    assert.equal(r.verdict, c.wantVerdict, `${c.name}: verdict (signals=${JSON.stringify(r.signals)})`);
    for (const reason of c.wantReasons) assert.ok(r.slop_reasons.includes(reason), `${c.name}: missing ${reason}`);
    if (c.wantReasons.length === 0) assert.deepEqual(r.slop_reasons, [], `${c.name}: unexpected reasons`);
    const term = formatPreflightTerminal({...r, elapsed_ms: 0});
    delete r.elapsed_ms;
    return {report: r, terminal: term};
  });

  if (PY) {
    const pyScript = [
      'import json, sys',
      'sys.path.insert(0, sys.argv[1])',
      'from gitbills.preflight import evaluate_preflight, format_preflight_terminal',
      'cases = json.loads(sys.stdin.read())',
      'out = []',
      'for c in cases:',
      '    r = evaluate_preflight(diff=c["diff"], title="Fix bug", body="Fixes edge case.", policy=None)',
      '    term = format_preflight_terminal(dict(r, elapsed_ms=0))',
      '    r.pop("elapsed_ms", None)',
      '    out.append({"report": r, "terminal": term})',
      'print(json.dumps(out))',
    ].join('\n');
    const pyRaw = execFileSync(PY, ['-B', '-c', pyScript, path.join(ROOT, 'python')], {
      input: JSON.stringify(cases),
      encoding: 'utf8',
    });
    const pyResults = JSON.parse(pyRaw);
    assert.deepEqual(pyResults, jsResults, 'Python preflight reports and terminal receipts match Node byte for byte');
  }
});

test('W121.2 root-level classifyProofFiles, isZeroTestsOutput, detectProveCommand test:unit/specs, and auto prove', async () => {
  const classified = classifyProofFiles([
    'calc_test.go',
    'pkg/calc_test.go',
    'calc_test.py',
    'sub/calc_test.py',
    'calc_test.rs',
    'crates/core/calc_test.rs',
    'test_root.py',
    'root.test.js',
    'root.spec.ts',
    'calc.go',
    'src/lib.rs',
  ]);
  assert.deepEqual(classified.test_files, [
    'calc_test.go',
    'pkg/calc_test.go',
    'calc_test.py',
    'sub/calc_test.py',
    'calc_test.rs',
    'crates/core/calc_test.rs',
    'test_root.py',
    'root.test.js',
    'root.spec.ts',
  ]);
  assert.deepEqual(classified.impl_files, ['calc.go', 'src/lib.rs']);

  // Framework zero-test banner matrix
  const bannerMatrix = [
    ['============================= test session starts =============================\ncollected 0 items\n\n============================ no tests ran in 0.01s ============================', 5, true],
    ['collected 0 items', 0, true],
    ['----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nOK', 0, true],
    ['TAP version 13\n1..0\n# tests 0\n# pass 0\n# fail 0', 0, true],
    ['\u2139 tests 0\n\u2139 suites 0\n\u2139 pass 0', 0, true],
    ['[U+2139] tests 0\n[U+2139] pass 0', 0, true],
    ['?   \texample.com/app/cmd\t[no test files]\n?   \texample.com/app/internal\t[no test files]', 0, true],
    ['testing: warning: no tests to run\nPASS\nok  \texample.com/app\t0.002s [no tests to run]', 0, true],
    ['?   \texample.com/app/cmd\t[no test files]\nok  \texample.com/app/pkg\t0.004s', 0, false],
    ['running 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored', 0, true],
    ['running 0 tests\n\ntest result: ok.\n\nrunning 3 tests\ntest a ... ok\n\ntest result: ok. 3 passed;', 0, false],
    ['', 0, false],
    ['custom ok', 0, false],
  ];
  for (const [excerpt, code, expected] of bannerMatrix) {
    assert.equal(isZeroTestsOutput(excerpt, code), expected, `banner: ${JSON.stringify(excerpt)}`);
  }

  // detectProveCommand checks test:unit and test:specs before node --test
  const tmpUnit = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-det-unit-'));
  const tmpSpecs = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-det-specs-'));
  const tmpFallback = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-det-fb-'));
  try {
    fs.writeFileSync(path.join(tmpUnit, 'package.json'), JSON.stringify({
      name: 'x',
      scripts: {test: 'echo "Error: no test specified" && exit 1', 'test:unit': 'vitest run'},
    }));
    assert.deepEqual(detectProveCommand(tmpUnit), {command: 'npm run test:unit', ecosystem: 'javascript'});

    fs.writeFileSync(path.join(tmpSpecs, 'package.json'), JSON.stringify({
      name: 'y',
      scripts: {'test:specs': 'mocha'},
    }));
    assert.deepEqual(detectProveCommand(tmpSpecs), {command: 'npm run test:specs', ecosystem: 'javascript'});

    fs.mkdirSync(path.join(tmpFallback, 'test'));
    fs.writeFileSync(path.join(tmpFallback, 'package.json'), JSON.stringify({name: 'z', scripts: {}}));
    assert.deepEqual(detectProveCommand(tmpFallback), {command: 'node --test', ecosystem: 'javascript'});
  } finally {
    fs.rmSync(tmpUnit, {recursive: true, force: true});
    fs.rmSync(tmpSpecs, {recursive: true, force: true});
    fs.rmSync(tmpFallback, {recursive: true, force: true});
  }

  // End-to-end proveCheckout + zero-arg CLI/MCP auto-detect + no_tests_executed guard
  const {dir: zeroDir, git: zeroGit} = makeGitCheckout('gitbills-zero-');
  const {dir: autoDir, git: autoGit} = makeGitCheckout('gitbills-auto-');
  const {dir: emptyDetectDir, git: emptyGit} = makeGitCheckout('gitbills-nodetect-');
  try {
    // 1) Repo where pytest-style exit 5 on base -> exit 0 collected 0 items on HEAD returns no_tests_executed (exit 2)
    fs.writeFileSync(path.join(zeroDir, 'calc.js'), 'export const add = (a, b) => a - b;\n');
    fs.writeFileSync(path.join(zeroDir, 'runner.js'), [
      'const fs = require("node:fs");',
      'const fixed = fs.readFileSync("calc.js", "utf8").includes("a + b");',
      'console.log("collected 0 items\\nno tests ran in 0.01s");',
      'process.exit(fixed ? 0 : 5);',
    ].join('\n'));
    zeroGit('add', '.');
    zeroGit('commit', '-q', '-m', 'base');
    zeroGit('checkout', '-q', '-b', 'fix');
    fs.writeFileSync(path.join(zeroDir, 'calc.js'), 'export const add = (a, b) => a + b;\n');
    fs.writeFileSync(path.join(zeroDir, 'calc.test.js'), '// placeholder test file\n');
    zeroGit('add', '.');
    zeroGit('commit', '-q', '-m', 'fix with 0 tests');

    const zeroProof5to0 = await proveCheckout({
      cwd: zeroDir,
      base: 'main',
      command: [process.execPath, 'runner.js'],
    });
    assert.equal(zeroProof5to0.verdict, 'no_tests_executed');
    assert.equal(zeroProof5to0.exit_code, 2);

    // Also test exit 0 -> exit 0 with "Ran 0 tests in 0.000s"
    const zeroProof0to0 = await proveCheckout({
      cwd: zeroDir,
      base: 'main',
      command: [process.execPath, '-e', 'console.log("Ran 0 tests in 0.000s\\n\\nOK"); process.exit(0);'],
    });
    assert.equal(zeroProof0to0.verdict, 'no_tests_executed');
    assert.equal(zeroProof0to0.exit_code, 2);

    // Custom silent exit 0 command without any zero-test banner remains tautological_test (exit 1)!
    const customSilent = await proveCheckout({
      cwd: zeroDir,
      base: 'main',
      command: [process.execPath, '-e', 'process.exit(0)'],
    });
    assert.equal(customSilent.verdict, 'tautological_test');
    assert.equal(customSilent.exit_code, 1);

    // 2) Zero-arg `gitbills prove` and `gitbills_prove` MCP auto-detecting `node --test` via package.json + test/
    fs.mkdirSync(path.join(autoDir, 'test'));
    fs.writeFileSync(path.join(autoDir, 'package.json'), JSON.stringify({name: 'autoprove', type: 'module'}, null, 2) + '\n');
    fs.writeFileSync(path.join(autoDir, 'math.js'), 'export const double = n => n;\n');
    autoGit('add', '.');
    autoGit('commit', '-q', '-m', 'base');
    autoGit('checkout', '-q', '-b', 'feat');
    fs.writeFileSync(path.join(autoDir, 'math.js'), 'export const double = n => n * 2;\n');
    fs.writeFileSync(path.join(autoDir, 'test', 'math.test.js'), [
      'import test from "node:test";',
      'import assert from "node:assert/strict";',
      'import {double} from "../math.js";',
      'test("doubles", () => { assert.equal(double(3), 6); });',
    ].join('\n') + '\n');
    autoGit('add', '.');
    autoGit('commit', '-q', '-m', 'fix double');

    const jsAuto = await runJsCli(['prove', '--base', 'main', '--json'], {cwd: autoDir});
    assert.equal(jsAuto.code, 0, jsAuto.err);
    const jsAutoJson = JSON.parse(jsAuto.out);
    assert.equal(jsAutoJson.verdict, 'proven');
    assert.equal(jsAutoJson.test_command, 'node --test');

    const mcpAuto = await handleMcpMessage({
      jsonrpc: '2.0',
      id: 1,
      method: 'tools/call',
      params: {name: 'gitbills_prove', arguments: {cwd: autoDir, base: 'main'}},
    }, {env: CLEAN_ENV});
    assert.equal(mcpAuto.result.isError, false);
    assert.equal(mcpAuto.result.structuredContent.verdict, 'proven');
    assert.equal(mcpAuto.result.structuredContent.test_command, 'node --test');

    if (PY) {
      const pyAuto = await runPyCli(['prove', '--base', 'main', '--json'], {cwd: autoDir});
      assert.equal(pyAuto.code, 0, pyAuto.err);
      assert.equal(JSON.parse(pyAuto.out).verdict, 'proven');
      assert.equal(JSON.parse(pyAuto.out).test_command, 'node --test');
    }

    // 3) Undetectable repo fails cleanly with exit 2 (CLI) and invalid_field (MCP)
    fs.writeFileSync(path.join(emptyDetectDir, 'notes.txt'), 'x\n');
    emptyGit('add', '.');
    emptyGit('commit', '-q', '-m', 'base');
    emptyGit('checkout', '-q', '-b', 'b');
    fs.writeFileSync(path.join(emptyDetectDir, 'notes.txt'), 'y\n');
    emptyGit('add', '.');
    emptyGit('commit', '-q', '-m', 'change');

    const jsNoCmd = await runJsCli(['prove', '--base', 'main'], {cwd: emptyDetectDir});
    assert.equal(jsNoCmd.code, 2);
    assert.match(jsNoCmd.err, /no test runner detected/);

    const mcpNoCmd = await handleMcpMessage({
      jsonrpc: '2.0',
      id: 2,
      method: 'tools/call',
      params: {name: 'gitbills_prove', arguments: {cwd: emptyDetectDir, base: 'main'}},
    });
    assert.equal(mcpNoCmd.result.isError, true);
    assert.equal(mcpNoCmd.result.structuredContent.error, 'invalid_field');
  } finally {
    fs.rmSync(zeroDir, {recursive: true, force: true});
    fs.rmSync(autoDir, {recursive: true, force: true});
    fs.rmSync(emptyDetectDir, {recursive: true, force: true});
  }
});

test('W121.3 provePatch / gitbills prove-patch / gitbills_prove_patch mocked HTTP 200/201/403 and Node-Python parity', async () => {
  assert.equal(MCP_TOOLS.length, 27);
  assert.equal(MCP_CORE_TOOL_NAMES.length, 5);
  assert.equal(resolveMcpTools('core').length, 5);
  assert.equal(resolveMcpTools('full').length, 27);
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_prove_patch');
  assert.ok(tool);
  assert.deepEqual(tool.annotations, {readOnlyHint: false, destructiveHint: false, openWorldHint: true});
  assert.deepEqual(tool.inputSchema.required, ['repo', 'diff']);

  const SAMPLE_DIFF = buildDiff({
    files: [
      {path: 'src/calc.py', new: false, removed: ['def add(a, b): return a - b'], added: ['def add(a, b): return a + b']},
      {path: 'tests/test_calc.py', new: false, context: ['def test_add():'], added: ['    assert add(2, 3) == 5']},
    ],
  });
  const BASE_SHA = 'a'.repeat(40);
  const DIFF_SHA = 'b'.repeat(64);

  // Offline validation refuses bad inputs with zero HTTP calls, and cleanOrigin sanitizes untrusted schemes
  assert.equal(cleanOrigin('ftp://bad.example'), DEFAULT_ORIGIN);
  let httpCalls = 0;
  const neverRequest = async () => { httpCalls++; throw new Error('unexpected HTTP call'); };
  await assert.rejects(provePatch({repo: 'bad repo', diff: SAMPLE_DIFF, request: neverRequest}), {code: 'invalid_repo'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: '   ', request: neverRequest}), {code: 'invalid_diff'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: 'x'.repeat(MAX_PATCH_DIFF_BYTES + 1), request: neverRequest}), {code: 'diff_too_large'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, baseSha: '1234', request: neverRequest}), {code: 'invalid_sha'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, waitSeconds: 36, request: neverRequest}), {code: 'invalid_field'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, waitSeconds: -1, request: neverRequest}), {code: 'invalid_field'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, waitSeconds: true, request: neverRequest}), {code: 'invalid_field'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, testCommand: 'pytest\nwhoami', request: neverRequest}), {code: 'invalid_field'});
  await assert.rejects(provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, billId: 'bad id!', request: neverRequest}), {code: 'invalid_field'});
  assert.equal(httpCalls, 0);

  // Mock HTTP server handling 200, 201, and 403
  const received = [];
  const server = http.createServer((req, res) => {
    let raw = '';
    req.setEncoding('utf8');
    req.on('data', chunk => { raw += chunk; });
    req.on('end', () => {
      const body = JSON.parse(raw);
      received.push({method: req.method, url: req.url, body});
      const reply = (status, obj) => {
        const buf = Buffer.from(JSON.stringify(obj), 'utf8');
        res.writeHead(status, {'content-type': 'application/json', 'content-length': String(buf.length)});
        res.end(buf);
      };
      if (body.repo === 'private/repo') {
        return reply(403, {error: 'private_repo_refused', message: 'Private repositories are refused.'});
      }
      if (body.wait_seconds === 0) {
        return reply(201, {
          proof_id: 'gbpp_queued0001',
          status: 'queued',
          verdict: 'pending',
          base_sha: body.base_sha ?? BASE_SHA,
          diff_sha256: DIFF_SHA,
          test_command: body.test_command ?? 'pytest -q',
          bill_id: body.bill_id ?? null,
        });
      }
      return reply(200, {
        proof_id: 'gbpp_proven0001',
        observation_id: 'gbo_0102030405060708',
        status: 'completed',
        verdict: 'proven',
        base_sha: body.base_sha ?? BASE_SHA,
        diff_sha256: DIFF_SHA,
        test_command: body.test_command ?? 'pytest -q',
        sandbox_mode: 'bwrap',
        fail_before_exit: 1,
        pass_after_exit: 0,
        bill_id: body.bill_id ?? null,
      });
    });
  });

  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const {dir: patchRepo, git: patchGit} = makeGitCheckout('gitbills-patch-');
  try {
    // 1) SDK 200, 201, 403
    const p200 = await provePatch({
      repo: 'Octo/Repo',
      diff: SAMPLE_DIFF,
      baseSha: BASE_SHA.toUpperCase(),
      testCommand: 'pytest -q',
      billId: 'wb_issue_42',
      waitSeconds: 25,
      origin,
    });
    assert.equal(p200.protocol, PATCH_PROOF_PROTOCOL);
    assert.equal(p200.verdict, 'proven');
    assert.equal(p200.ok, true);
    assert.equal(p200.repo, 'octo/repo');
    assert.equal(p200.base_sha, BASE_SHA);
    assert.equal(p200.observation_id, 'gbo_0102030405060708');
    assert.equal(p200.proof_url, `${origin}/patch-proofs/gbpp_proven0001`);
    assert.match(formatPatchProofTerminal(p200), /Execution: fail-before exit 1 -> pass-after exit 0/);
    assert.match(formatPatchProofMarkdown(p200), /\*\*GitBills Patch Proof \(`gitbills-patch-proof\/1`\):\*\* `PROVEN` for `octo\/repo`/);

    const p201 = await provePatch({repo: 'octo/repo', diff: SAMPLE_DIFF, waitSeconds: 0, origin});
    assert.equal(p201.status, 'queued');
    assert.equal(p201.verdict, 'pending');
    assert.equal(p201.ok, true);

    await assert.rejects(
      provePatch({repo: 'private/repo', diff: SAMPLE_DIFF, origin}),
      err => err.code === 'rate_limited',
    );

    // 2) MCP gitbills_prove_patch works even in default core mode!
    const mcpCoreCall = await handleMcpMessage({
      jsonrpc: '2.0',
      id: 7,
      method: 'tools/call',
      params: {
        name: 'gitbills_prove_patch',
        arguments: {repo: 'Octo/Repo', diff: SAMPLE_DIFF, base_sha: BASE_SHA, test_command: 'pytest -q', bill_id: 'wb_issue_42', wait_seconds: 25, origin},
      },
    }, {env: {}});
    assert.equal(mcpCoreCall.result.isError, false);
    assert.deepEqual(mcpCoreCall.result.structuredContent, p200);

    // 3) CLI auto-detects --repo from git remote and --diff from local git checkout, byte-identical across Node and Python!
    patchGit('remote', 'add', 'origin', 'https://github.com/Octo/Repo.git');
    fs.writeFileSync(path.join(patchRepo, 'calc.py'), 'def add(a, b): return a - b\n');
    patchGit('add', '.');
    patchGit('commit', '-q', '-m', 'init');
    patchGit('update-ref', 'refs/remotes/origin/main', 'HEAD');
    patchGit('checkout', '-q', '-b', 'fix');
    fs.writeFileSync(path.join(patchRepo, 'calc.py'), 'def add(a, b): return a + b\n');
    patchGit('add', '.');
    patchGit('commit', '-q', '-m', 'fix add');

    for (const viewFlag of [[], ['--json'], ['--markdown']]) {
      const jsOut = await runJsCli(['prove-patch', '--origin', origin, ...viewFlag], {cwd: patchRepo});
      assert.equal(jsOut.code, 0, jsOut.err);
      if (PY) {
        const pyOut = await runPyCli(['prove-patch', '--origin', origin, ...viewFlag], {cwd: patchRepo});
        assert.equal(pyOut.code, 0, pyOut.err);
        assert.equal(pyOut.out, jsOut.out, `Node vs Python prove-patch ${viewFlag.join(' ') || 'terminal'} parity`);
      }
    }

    // 4) CLI 403 parity
    const js403 = await runJsCli(['prove-patch', '--repo', 'private/repo', '--origin', origin], {cwd: patchRepo});
    assert.equal(js403.code, 1);
    if (PY) {
      const py403 = await runPyCli(['prove-patch', '--repo', 'private/repo', '--origin', origin], {cwd: patchRepo});
      assert.equal(py403.code, 1);
      assert.equal(py403.err, js403.err);

      // MCP subprocess parity in default core mode
      const reqLine = asciiJson({
        jsonrpc: '2.0',
        id: 1,
        method: 'tools/call',
        params: {name: 'gitbills_prove_patch', arguments: {repo: 'octo/repo', diff: SAMPLE_DIFF, wait_seconds: 0, origin}},
      }, 0) + '\n';
      const jsMcp = await runProc(process.execPath, [path.join(ROOT, 'bin', 'gitbills.js'), 'mcp'], {input: reqLine});
      const pyMcp = await runProc(PY, ['-B', '-m', 'gitbills', 'mcp'], {input: reqLine});
      assert.equal(jsMcp.code, 0);
      assert.equal(pyMcp.code, 0);
      assert.equal(pyMcp.out, jsMcp.out, 'Node and Python MCP gitbills_prove_patch responses match byte for byte');
    }
    assert.ok(received.every(r => r.method === 'POST' && r.url === '/pilot/v1/gitbills/patch-proofs'));
  } finally {
    await new Promise(resolve => server.close(resolve));
    fs.rmSync(patchRepo, {recursive: true, force: true});
  }
});
