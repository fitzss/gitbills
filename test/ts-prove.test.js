import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {classifyProofFiles, proveCheckout} from '../src/prove.js';

const ROOT = path.resolve(import.meta.dirname, '..');

function initTsRepo(tmpDir, {baseCode, headCode, headTest, testRelPath = 'src/calc.test.ts'}) {
  const git = (...args) => execFileSync('git', args, {cwd: tmpDir, stdio: 'pipe'});
  git('init', '-b', 'main');
  git('config', 'user.name', 'tester');
  git('config', 'user.email', 'tester@example.com');
  fs.mkdirSync(path.join(tmpDir, 'src'), {recursive: true});
  fs.mkdirSync(path.join(tmpDir, 'src', '__tests__'), {recursive: true});
  fs.mkdirSync(path.join(tmpDir, 'test'), {recursive: true});
  fs.writeFileSync(path.join(tmpDir, 'package.json'), JSON.stringify({
    name: 'ts-vitest-sample',
    version: '0.1.0',
    private: true,
    type: 'module',
  }, null, 2) + '\n');
  fs.writeFileSync(path.join(tmpDir, 'tsconfig.json'), JSON.stringify({
    compilerOptions: {target: 'ES2022', module: 'ESNext', strict: true},
  }, null, 2) + '\n');
  fs.writeFileSync(path.join(tmpDir, 'src', 'types.d.ts'), 'export interface CalcResult { value: number; }\n');
  fs.writeFileSync(path.join(tmpDir, 'src', 'helper.ts'), 'export function identity(n: number): number { return n; }\n');
  fs.writeFileSync(path.join(tmpDir, 'src', 'calc.ts'), baseCode);
  fs.writeFileSync(path.join(tmpDir, testRelPath), '// baseline test placeholder\n');
  git('add', '.');
  git('commit', '-m', 'base');
  git('checkout', '-b', 'fix');
  fs.writeFileSync(path.join(tmpDir, 'src', 'calc.ts'), headCode);
  fs.writeFileSync(path.join(tmpDir, testRelPath), headTest);
  fs.writeFileSync(path.join(tmpDir, 'src', '__tests__', 'ui.spec.tsx'), '// tsx spec fixture\n');
  fs.writeFileSync(path.join(tmpDir, 'test', 'integration.ts'), '// test dir ts fixture\n');
  git('add', '.');
  git('commit', '-m', 'fix');
}

function runPythonProve(repoDir, cmd) {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  const code = [
    'import json, sys',
    'sys.path.insert(0, "python")',
    'from gitbills.prove import prove_checkout',
    'inp = json.loads(sys.stdin.read())',
    'res = prove_checkout(cwd=inp["cwd"], base="main", command=inp["cmd"])',
    'sys.stdout.write(json.dumps(res))',
  ].join('\n');
  return JSON.parse(execFileSync(py, ['-c', code], {
    cwd: ROOT,
    input: JSON.stringify({cwd: repoDir, cmd}),
    encoding: 'utf8',
  }));
}

function normalizeProof(p) {
  const out = {...p};
  if (out.fail_before) out.fail_before = {...out.fail_before, duration_ms: 0};
  if (out.pass_after) out.pass_after = {...out.pass_after, duration_ms: 0};
  out.markdown_receipt = out.markdown_receipt.replace(/\d+\.\ds\)/g, '0.0s)');
  return out;
}

test('classifyProofFiles partitions TypeScript/Vitest/Jest tests cleanly while keeping .ts, .tsx, .d.ts, and helpers in impl_files', () => {
  const paths = [
    'package.json',
    'tsconfig.json',
    'src/calc.ts',
    'src/Button.tsx',
    'src/types.d.ts',
    'src/calc.test.d.ts',
    'src/helper.ts',
    'src/calc.test.ts',
    'src/calc.spec.ts',
    'src/Button.test.tsx',
    'src/Button.spec.tsx',
    'src/__tests__/modal.ts',
    '__tests__/root.tsx',
    'test/integration.ts',
    'packages/web/src/hooks.ts',
    'packages/web/src/hooks.test.ts',
  ];
  const nodeRes = classifyProofFiles(paths);
  assert.deepEqual(nodeRes.test_files, [
    'src/calc.test.ts',
    'src/calc.spec.ts',
    'src/Button.test.tsx',
    'src/Button.spec.tsx',
    'src/__tests__/modal.ts',
    '__tests__/root.tsx',
    'test/integration.ts',
    'packages/web/src/hooks.test.ts',
  ]);
  assert.deepEqual(nodeRes.impl_files, [
    'package.json',
    'tsconfig.json',
    'src/calc.ts',
    'src/Button.tsx',
    'src/types.d.ts',
    'src/calc.test.d.ts',
    'src/helper.ts',
    'packages/web/src/hooks.ts',
  ]);

  const py = process.platform === 'win32' ? 'python' : 'python3';
  const pyRes = JSON.parse(execFileSync(py, [
    '-c',
    'import json, sys; sys.path.insert(0, "python"); from gitbills.prove import classify_proof_files; print(json.dumps(classify_proof_files(json.loads(sys.stdin.read()))))',
  ], {cwd: ROOT, input: JSON.stringify(paths), encoding: 'utf8'}));
  assert.deepEqual(pyRes, nodeRes);
});

test('proveCheckout yields proven (FAIL -> PASS) for TypeScript/Vitest vector with Node <-> Python parity', async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-ts-proven-'));
  try {
    initTsRepo(tmpDir, {
      baseCode: 'export function add(a: number, b: number): number { return a - b; }\n',
      headCode: 'export function add(a: number, b: number): number { return a + b; }\n',
      headTest: 'EXPECT_PLUS\n',
    });
    const mockRunner = [
      process.execPath,
      '-e',
      'const fs=require("node:fs"); const code=fs.readFileSync("src/calc.ts","utf8"); const t=fs.readFileSync("src/calc.test.ts","utf8"); if (t.includes("EXPECT_PLUS") && !code.includes("a + b")) { console.error("FAIL src/calc.test.ts > add(2, 2) expected 4"); process.exit(1); } console.log("PASS src/calc.test.ts (1 passed)");',
    ];
    const nodeRes = await proveCheckout({cwd: tmpDir, base: 'main', command: mockRunner});
    const pyRes = runPythonProve(tmpDir, mockRunner);
    assert.equal(nodeRes.verdict, 'proven');
    assert.equal(nodeRes.fail_before.exit_code, 1);
    assert.equal(nodeRes.pass_after.exit_code, 0);
    assert.deepEqual(nodeRes.test_files, ['src/__tests__/ui.spec.tsx', 'src/calc.test.ts', 'test/integration.ts']);
    assert.deepEqual(nodeRes.impl_files, ['src/calc.ts']);
    assert.deepEqual(normalizeProof(pyRes), normalizeProof(nodeRes));
  } finally {
    fs.rmSync(tmpDir, {recursive: true, force: true});
  }
});

test('proveCheckout yields tautological when TypeScript/Jest test passes on unpatched base', async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-ts-taut-'));
  try {
    initTsRepo(tmpDir, {
      baseCode: 'export function add(a: number, b: number): number { return a - b; }\n',
      headCode: 'export function add(a: number, b: number): number { return a + b; }\n',
      headTest: 'ALWAYS_PASS\n',
      testRelPath: 'src/calc.spec.ts',
    });
    const mockRunner = [process.execPath, '-e', 'console.log("PASS src/calc.spec.ts (tautological)"); process.exit(0);'];
    const nodeRes = await proveCheckout({cwd: tmpDir, base: 'main', command: mockRunner});
    const pyRes = runPythonProve(tmpDir, mockRunner);
    assert.equal(nodeRes.verdict, 'tautological_test');
    assert.equal(nodeRes.fail_before.exit_code, 0);
    assert.equal(nodeRes.pass_after, null);
    assert.deepEqual(normalizeProof(pyRes), normalizeProof(nodeRes));
  } finally {
    fs.rmSync(tmpDir, {recursive: true, force: true});
  }
});

test('proveCheckout yields fix_failed when TypeScript/Vitest test still fails after patch', async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gitbills-ts-fail-'));
  try {
    initTsRepo(tmpDir, {
      baseCode: 'export function add(a: number, b: number): number { return a - b; }\n',
      headCode: 'export function add(a: number, b: number): number { return a * b; }\n',
      headTest: 'EXPECT_PLUS\n',
      testRelPath: 'src/calc.test.tsx',
    });
    const mockRunner = [
      process.execPath,
      '-e',
      'const fs=require("node:fs"); const code=fs.readFileSync("src/calc.ts","utf8"); if (!code.includes("a + b")) { console.error("FAIL src/calc.test.tsx"); process.exit(1); }',
    ];
    const nodeRes = await proveCheckout({cwd: tmpDir, base: 'main', command: mockRunner});
    const pyRes = runPythonProve(tmpDir, mockRunner);
    assert.equal(nodeRes.verdict, 'fix_failed');
    assert.equal(nodeRes.fail_before.exit_code, 1);
    assert.equal(nodeRes.pass_after.exit_code, 1);
    assert.deepEqual(normalizeProof(pyRes), normalizeProof(nodeRes));
  } finally {
    fs.rmSync(tmpDir, {recursive: true, force: true});
  }
});
