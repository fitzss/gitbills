import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import vectors  # noqa: F401
from gitbills.prove import PROOF_PROTOCOL, classify_proof_files, prove_checkout


def _init_ts_repo(tmp, base_code, head_code, head_test, test_rel_path='src/calc.test.ts'):
    def git(*args):
        subprocess.run(['git', *args], cwd=tmp, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    git('init', '-b', 'main')
    git('config', 'user.name', 'tester')
    git('config', 'user.email', 'tester@example.com')
    os.makedirs(os.path.join(tmp, 'src', '__tests__'), exist_ok=True)
    os.makedirs(os.path.join(tmp, 'test'), exist_ok=True)
    with open(os.path.join(tmp, 'package.json'), 'w', encoding='utf-8') as f:
        f.write('{"name": "ts-vitest-sample", "version": "0.1.0", "private": true, "type": "module"}\n')
    with open(os.path.join(tmp, 'tsconfig.json'), 'w', encoding='utf-8') as f:
        f.write('{"compilerOptions": {"target": "ES2022", "module": "ESNext", "strict": true}}\n')
    with open(os.path.join(tmp, 'src', 'types.d.ts'), 'w', encoding='utf-8') as f:
        f.write('export interface CalcResult { value: number; }\n')
    with open(os.path.join(tmp, 'src', 'helper.ts'), 'w', encoding='utf-8') as f:
        f.write('export function identity(n: number): number { return n; }\n')
    with open(os.path.join(tmp, 'src', 'calc.ts'), 'w', encoding='utf-8') as f:
        f.write(base_code)
    with open(os.path.join(tmp, test_rel_path), 'w', encoding='utf-8') as f:
        f.write('// baseline test placeholder\n')
    git('add', '.')
    git('commit', '-m', 'base')
    git('checkout', '-b', 'fix')
    with open(os.path.join(tmp, 'src', 'calc.ts'), 'w', encoding='utf-8') as f:
        f.write(head_code)
    with open(os.path.join(tmp, test_rel_path), 'w', encoding='utf-8') as f:
        f.write(head_test)
    with open(os.path.join(tmp, 'src', '__tests__', 'ui.spec.tsx'), 'w', encoding='utf-8') as f:
        f.write('// tsx spec fixture\n')
    with open(os.path.join(tmp, 'test', 'integration.ts'), 'w', encoding='utf-8') as f:
        f.write('// test dir ts fixture\n')
    git('add', '.')
    git('commit', '-m', 'fix')


class TsProveTest(unittest.TestCase):
    def test_ts_vitest_jest_classification(self):
        parts = classify_proof_files([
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
        ])
        self.assertEqual(parts['test_files'], [
            'src/calc.test.ts',
            'src/calc.spec.ts',
            'src/Button.test.tsx',
            'src/Button.spec.tsx',
            'src/__tests__/modal.ts',
            '__tests__/root.tsx',
            'test/integration.ts',
            'packages/web/src/hooks.test.ts',
        ])
        self.assertEqual(parts['impl_files'], [
            'package.json',
            'tsconfig.json',
            'src/calc.ts',
            'src/Button.tsx',
            'src/types.d.ts',
            'src/calc.test.d.ts',
            'src/helper.ts',
            'packages/web/src/hooks.ts',
        ])

    def test_ts_proven_fail_before_pass_after(self):
        tmp = tempfile.mkdtemp(prefix='gitbills-py-ts-proven-')
        try:
            _init_ts_repo(
                tmp,
                base_code='export function add(a: number, b: number): number { return a - b; }\n',
                head_code='export function add(a: number, b: number): number { return a + b; }\n',
                head_test='EXPECT_PLUS\n',
            )
            cmd = [
                sys.executable,
                '-c',
                'import sys; code=open("src/calc.ts").read(); t=open("src/calc.test.ts").read(); '
                'sys.exit(1 if ("EXPECT_PLUS" in t and "a + b" not in code) else 0)',
            ]
            res = prove_checkout(cwd=tmp, base='main', command=cmd)
            self.assertEqual(res['protocol'], PROOF_PROTOCOL)
            self.assertEqual(res['verdict'], 'proven')
            self.assertEqual(res['fail_before']['exit_code'], 1)
            self.assertEqual(res['pass_after']['exit_code'], 0)
            self.assertEqual(res['test_files'], ['src/__tests__/ui.spec.tsx', 'src/calc.test.ts', 'test/integration.ts'])
            self.assertEqual(res['impl_files'], ['src/calc.ts'])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ts_tautological(self):
        tmp = tempfile.mkdtemp(prefix='gitbills-py-ts-taut-')
        try:
            _init_ts_repo(
                tmp,
                base_code='export function add(a: number, b: number): number { return a - b; }\n',
                head_code='export function add(a: number, b: number): number { return a + b; }\n',
                head_test='ALWAYS_PASS\n',
                test_rel_path='src/calc.spec.ts',
            )
            cmd = [sys.executable, '-c', 'import sys; print("PASS"); sys.exit(0)']
            res = prove_checkout(cwd=tmp, base='main', command=cmd)
            self.assertEqual(res['verdict'], 'tautological_test')
            self.assertEqual(res['fail_before']['exit_code'], 0)
            self.assertIsNone(res['pass_after'])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ts_fix_failed(self):
        tmp = tempfile.mkdtemp(prefix='gitbills-py-ts-fail-')
        try:
            _init_ts_repo(
                tmp,
                base_code='export function add(a: number, b: number): number { return a - b; }\n',
                head_code='export function add(a: number, b: number): number { return a * b; }\n',
                head_test='EXPECT_PLUS\n',
                test_rel_path='src/calc.test.tsx',
            )
            cmd = [
                sys.executable,
                '-c',
                'import sys; code=open("src/calc.ts").read(); sys.exit(0 if "a + b" in code else 1)',
            ]
            res = prove_checkout(cwd=tmp, base='main', command=cmd)
            self.assertEqual(res['verdict'], 'fix_failed')
            self.assertEqual(res['fail_before']['exit_code'], 1)
            self.assertEqual(res['pass_after']['exit_code'], 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
