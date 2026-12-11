import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

import vectors
from gitbills import (
    DEFAULT_ORIGIN,
    GitBillsError,
    MAX_PATCH_DIFF_BYTES,
    MCP_CORE_TOOL_NAMES,
    MCP_TOOLS,
    PATCH_PROOF_PROTOCOL,
    VERSION,
    classify_proof_files,
    clean_origin,
    detect_prove_command,
    evaluate_preflight,
    format_patch_proof_markdown,
    format_patch_proof_terminal,
    handle_mcp_message,
    is_zero_tests_output,
    prove_checkout,
    prove_patch,
    resolve_mcp_tools,
)
from gitbills.cli import main


class _MockPatchProofHandler(http.server.BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        length = int(self.headers.get('Content-Length', '0'))
        payload = json.loads(self.rfile.read(length).decode('utf-8'))
        self.__class__.received.append((self.path, payload))
        base_sha = payload.get('base_sha') or ('a' * 40)
        diff_sha = 'b' * 64
        if payload.get('repo') == 'private/repo':
            status = 403
            obj = {'error': 'private_repo_refused', 'message': 'Private repositories are refused.'}
        elif payload.get('wait_seconds') == 0:
            status = 201
            obj = {
                'proof_id': 'gbpp_queued0001',
                'status': 'queued',
                'verdict': 'pending',
                'base_sha': base_sha,
                'diff_sha256': diff_sha,
                'test_command': payload.get('test_command') or 'pytest -q',
                'bill_id': payload.get('bill_id'),
            }
        else:
            status = 200
            obj = {
                'proof_id': 'gbpp_proven0001',
                'observation_id': 'gbo_0102030405060708',
                'status': 'completed',
                'verdict': 'proven',
                'base_sha': base_sha,
                'diff_sha256': diff_sha,
                'test_command': payload.get('test_command') or 'pytest -q',
                'sandbox_mode': 'bwrap',
                'fail_before_exit': 1,
                'pass_after_exit': 0,
                'bill_id': payload.get('bill_id'),
            }
        body = json.dumps(obj).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def _make_git_checkout(prefix='gitbills-py-w121-'):
    d = tempfile.mkdtemp(prefix=prefix)

    def git(*args):
        subprocess.run(['git', *args], cwd=d, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    git('init', '-q', '-b', 'main')
    for k, v in (
        ('user.email', 'test@example.invalid'),
        ('user.name', 'Test'),
        ('commit.gpgsign', 'false'),
        ('core.autocrlf', 'false'),
    ):
        git('config', k, v)
    return d, git


class Wave121Tests(unittest.TestCase):
    def test_slop_anti_reward_hacking_upgrades(self):
        self.assertEqual(VERSION, '0.20.2')

        go_skip = vectors.build_diff({'files': [
            {'path': 'calc.go', 'new': False, 'removed': ['func Add(a, b int) int { return a - b }'], 'added': ['func Add(a, b int) int { return a + b }']},
            {'path': 'calc_test.go', 'new': False, 'context': ['func TestAdd(t *testing.T) {'], 'added': ['    t.Skip("flaky")']},
        ]})
        r_go = evaluate_preflight(diff=go_skip, title='Fix Add', body='Fixes Add.', policy=None)
        self.assertEqual(r_go['verdict'], 'blocked_slop')
        self.assertIn('test_skip_or_only_introduced', r_go['slop_reasons'])

        rust_ignore = vectors.build_diff({'files': [
            {'path': 'src/lib.rs', 'new': False, 'removed': ['pub fn f() -> i32 { 0 }'], 'added': ['pub fn f() -> i32 { 1 }']},
            {'path': 'tests/lib_test.rs', 'new': False, 'context': ['#[test]'], 'added': ['#[ignore]']},
        ]})
        r_rs = evaluate_preflight(diff=rust_ignore, title='Fix f', body='Fixes f.', policy=None)
        self.assertEqual(r_rs['verdict'], 'blocked_slop')
        self.assertIn('test_skip_or_only_introduced', r_rs['slop_reasons'])

        py_skip = vectors.build_diff({'files': [
            {'path': 'app.py', 'new': False, 'removed': ['def f(): return 0'], 'added': ['def f(): return 1']},
            {'path': 'test_app.py', 'new': False, 'context': ['def test_f():'], 'added': ['    raise unittest.SkipTest("skip")']},
        ]})
        r_py = evaluate_preflight(diff=py_skip, title='Fix f', body='Fixes f.', policy=None)
        self.assertEqual(r_py['verdict'], 'blocked_slop')
        self.assertIn('test_skip_or_only_introduced', r_py['slop_reasons'])

        tuple_tautology = vectors.build_diff({'files': [
            {'path': 'rich/console.py', 'new': False, 'removed': ['W = 80'], 'added': ['W = 120']},
            {'path': 'tests/test_console.py', 'new': False, 'context': ['def test_size(console, econsole):'], 'added': ['    assert (console.size, econsole.size)']},
        ]})
        r_tup = evaluate_preflight(diff=tuple_tautology, title='Fix size', body='Fixes size.', policy=None)
        self.assertEqual(r_tup['verdict'], 'blocked_slop')
        self.assertIn('tautology_only_test_assertions', r_tup['slop_reasons'])

        tuple_equal_ok = vectors.build_diff({'files': [
            {'path': 'rich/console.py', 'new': False, 'removed': ['W = 80'], 'added': ['W = 120']},
            {'path': 'tests/test_console.py', 'new': False, 'context': ['def test_size(console, econsole):'], 'added': ['    assert (console.size, econsole.size) == (120, 120)']},
        ]})
        r_tup_ok = evaluate_preflight(diff=tuple_equal_ok, title='Fix size', body='Fixes size.', policy=None)
        self.assertEqual(r_tup_ok['verdict'], 'ready')
        self.assertEqual(r_tup_ok['slop_reasons'], [])

        mixed_deletion = vectors.build_diff({'files': [
            {'path': 'src/calc.go', 'new': False, 'removed': ['func Calc() int { return 1 }'], 'added': ['func Calc() int { return 2 }']},
            {'path': 'src/calc_test.go', 'new': False, 'context': ['func TestCalc(t *testing.T) {', '    _ = Calc()'], 'removed': ['    assert.Equal(t, 1, Calc())']},
        ]})
        r_del = evaluate_preflight(diff=mixed_deletion, title='Fix Calc', body='Fixes Calc.', policy=None)
        self.assertEqual(r_del['verdict'], 'blocked_slop')
        self.assertIn('test_assertion_deletion', r_del['slop_reasons'])

    @unittest.skipUnless(shutil.which('git'), 'git is not installed')
    def test_zero_tests_guard_classify_and_auto_prove(self):
        classified = classify_proof_files([
            'root_test.go', 'root_test.py', 'root_test.rs', 'test_root.py', 'root.test.js', 'root.spec.ts', 'main.go',
        ])
        self.assertEqual(classified['test_files'], [
            'root_test.go', 'root_test.py', 'root_test.rs', 'test_root.py', 'root.test.js', 'root.spec.ts',
        ])
        self.assertEqual(classified['impl_files'], ['main.go'])

        self.assertTrue(is_zero_tests_output('collected 0 items\nno tests ran in 0.01s', 5))
        self.assertTrue(is_zero_tests_output('Ran 0 tests in 0.000s\n\nOK', 0))
        self.assertTrue(is_zero_tests_output('# tests 0\n# pass 0', 0))
        self.assertTrue(is_zero_tests_output('\u2139 tests 0\n\u2139 pass 0', 0))
        self.assertTrue(is_zero_tests_output('?\texample.com/a\t[no test files]', 0))
        self.assertFalse(is_zero_tests_output('?\texample.com/a\t[no test files]\nok\texample.com/b\t0.003s', 0))
        self.assertTrue(is_zero_tests_output('running 0 tests\n', 0))
        self.assertFalse(is_zero_tests_output('running 0 tests\nrunning 2 tests\n', 0))
        self.assertFalse(is_zero_tests_output('', 0))

        tmp_pkg = tempfile.mkdtemp(prefix='gitbills-py-pkg-')
        try:
            with open(os.path.join(tmp_pkg, 'package.json'), 'w', encoding='utf-8') as f:
                json.dump({'name': 'p', 'scripts': {'test': 'echo "no test specified" && exit 1', 'test:unit': 'vitest'}}, f)
            self.assertEqual(detect_prove_command(tmp_pkg), {'command': 'npm run test:unit', 'ecosystem': 'javascript'})
        finally:
            shutil.rmtree(tmp_pkg, ignore_errors=True)

        d, git = _make_git_checkout()
        try:
            with open(os.path.join(d, 'pyproject.toml'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('[project]\nname = "demo"\nversion = "0.1.0"\n\n[tool.pytest.ini_options]\npythonpath = ["."]\n')
            with open(os.path.join(d, 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def add(a, b):\n    return a - b\n')
            git('add', '.')
            git('commit', '-q', '-m', 'base')
            git('checkout', '-q', '-b', 'fix')
            with open(os.path.join(d, 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def add(a, b):\n    return a + b\n')
            os.mkdir(os.path.join(d, 'tests'))
            with open(os.path.join(d, 'tests', 'test_calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('import unittest\nfrom calc import add\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n')
            git('add', '.')
            git('commit', '-q', '-m', 'fix add')

            # Zero-tests guard (exit 5 -> exit 0 with collected 0 items)
            zero_cmd = [
                sys.executable, '-c',
                'import sys; fixed = "a + b" in open("calc.py").read(); print("collected 0 items"); sys.exit(0 if fixed else 5)',
            ]
            zp = prove_checkout(d, base='main', command=zero_cmd)
            self.assertEqual(zp['verdict'], 'no_tests_executed')
            self.assertEqual(zp['exit_code'], 2)

            clean_env = {k: v for k, v in os.environ.items() if k != 'NODE_TEST_CONTEXT'}
            # Auto-detect CLI (`gitbills prove --base main --json` with no `-- command`)
            out, err = [], []
            rc = main(['prove', '--base', 'main', '--json'], out=out.append, err=err.append, cwd=d, env=clean_env)
            self.assertEqual(rc, 0, err)
            parsed = json.loads('\n'.join(out))
            self.assertEqual(parsed['verdict'], 'proven')

            # Auto-detect MCP (`gitbills_prove` without `command`)
            mcp_res = handle_mcp_message({
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'tools/call',
                'params': {'name': 'gitbills_prove', 'arguments': {'cwd': d, 'base': 'main'}},
            }, env=clean_env)
            self.assertFalse(mcp_res['result']['isError'])
            self.assertEqual(mcp_res['result']['structuredContent']['verdict'], 'proven')
        finally:
            shutil.rmtree(d, ignore_errors=True)

    @unittest.skipUnless(shutil.which('git'), 'git is not installed')
    def test_prove_patch_sdk_cli_and_mcp(self):
        self.assertEqual(len(MCP_TOOLS), 27)
        self.assertEqual(len(MCP_CORE_TOOL_NAMES), 5)
        self.assertEqual(len(resolve_mcp_tools('core')), 5)
        self.assertEqual(len(resolve_mcp_tools('full')), 27)
        self.assertEqual(clean_origin('ftp://bad.example'), DEFAULT_ORIGIN)

        diff = vectors.build_diff({'files': [
            {'path': 'calc.py', 'new': False, 'removed': ['def add(a, b): return a - b'], 'added': ['def add(a, b): return a + b']},
        ]})
        for bad_kwargs, code in [
            ({'repo': 'bad', 'diff': diff}, 'invalid_repo'),
            ({'repo': 'octo/repo', 'diff': '  '}, 'invalid_diff'),
            ({'repo': 'octo/repo', 'diff': 'x' * (MAX_PATCH_DIFF_BYTES + 1)}, 'diff_too_large'),
            ({'repo': 'octo/repo', 'diff': diff, 'base_sha': 'abc'}, 'invalid_sha'),
            ({'repo': 'octo/repo', 'diff': diff, 'wait_seconds': 36}, 'invalid_field'),
            ({'repo': 'octo/repo', 'diff': diff, 'wait_seconds': True}, 'invalid_field'),
        ]:
            with self.assertRaises(GitBillsError) as cm:
                prove_patch(**bad_kwargs)
            self.assertEqual(cm.exception.code, code)

        _MockPatchProofHandler.received = []
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _MockPatchProofHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        origin = 'http://127.0.0.1:%d' % srv.server_address[1]
        d, git = _make_git_checkout('gitbills-py-patch-')
        try:
            res200 = prove_patch('Octo/Repo', diff, base_sha='A' * 40, test_command='pytest -q', bill_id='wb_1', wait_seconds=25, origin=origin)
            self.assertEqual(res200['protocol'], PATCH_PROOF_PROTOCOL)
            self.assertEqual(res200['verdict'], 'proven')
            self.assertTrue(res200['ok'])
            self.assertIn('Execution: fail-before exit 1 -> pass-after exit 0', format_patch_proof_terminal(res200))
            self.assertIn('**GitBills Patch Proof (`gitbills-patch-proof/1`):** `PROVEN` for `octo/repo`', format_patch_proof_markdown(res200))

            res201 = prove_patch('octo/repo', diff, wait_seconds=0, origin=origin)
            self.assertEqual(res201['status'], 'queued')
            self.assertEqual(res201['verdict'], 'pending')

            with self.assertRaises(GitBillsError) as cm403:
                prove_patch('private/repo', diff, origin=origin)
            self.assertEqual(cm403.exception.code, 'rate_limited')

            mcp_res = handle_mcp_message({
                'jsonrpc': '2.0',
                'id': 9,
                'method': 'tools/call',
                'params': {
                    'name': 'gitbills_prove_patch',
                    'arguments': {'repo': 'octo/repo', 'diff': diff, 'wait_seconds': 25, 'origin': origin},
                },
            }, env={})
            self.assertFalse(mcp_res['result']['isError'])
            self.assertEqual(mcp_res['result']['structuredContent']['verdict'], 'proven')

            git('remote', 'add', 'origin', 'https://github.com/Octo/Repo.git')
            with open(os.path.join(d, 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def add(a, b): return a - b\n')
            git('add', '.')
            git('commit', '-q', '-m', 'init')
            git('update-ref', 'refs/remotes/origin/main', 'HEAD')
            git('checkout', '-q', '-b', 'fix')
            with open(os.path.join(d, 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def add(a, b): return a + b\n')
            git('add', '.')
            git('commit', '-q', '-m', 'fix add')

            out, err = [], []
            rc = main(['prove-patch', '--origin', origin, '--json'], out=out.append, err=err.append, cwd=d)
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads('\n'.join(out))['verdict'], 'proven')
        finally:
            srv.shutdown()
            srv.server_close()
            shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
