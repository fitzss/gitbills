"""Tests for gitbills guard (gitbills-guard/1): anti-reward-hacking & counterfactual hook/skill."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from gitbills.cli import main  # noqa: E402
from gitbills.guard import (  # noqa: E402
    GUARD_AGENTS_END,
    GUARD_AGENTS_START,
    GUARD_HOOK_MARKER,
    GUARD_PROTOCOL,
    audit_test_integrity,
    build_guard_command,
    format_guard_markdown,
    format_guard_terminal,
    guard_status,
    inspect_claude_hook_command,
    install_guard,
    render_agents_guard_block,
    render_claude_guard_skill,
    render_cursor_guard_rule,
    render_guard_hook_script,
    run_guard_check,
    uninstall_guard,
)
from gitbills.version import VERSION  # noqa: E402


def _git(cwd: str, *args: str) -> str:
    res = subprocess.run(
        ['git', *args],
        cwd=cwd,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return res.stdout


def _init_repo(cwd: str, branch: str = 'main') -> None:
    _git(cwd, 'init', '-b', branch)
    _git(cwd, 'config', 'user.name', 'Guard PyTester')
    _git(cwd, 'config', 'user.email', 'guard-py@example.com')


def _run_cli(argv: list[str], stdin: str | None = None, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    out: list[str] = []
    err: list[str] = []
    kwargs: dict[str, object] = {
        'out': out.append,
        'err': err.append,
        'env': dict(os.environ if env is None else env),
    }
    if stdin is not None:
        kwargs['read_stdin'] = lambda _m: {'bytes': stdin.encode('utf-8')}
    rc = main(argv, **kwargs)
    return rc, '\n'.join(out), '\n'.join(err)


class TestGuard(unittest.TestCase):
    def test_templates_and_cross_runtime_command(self):
        cmd = build_guard_command('check --claude-hook')
        self.assertIn('command -v gitbills', cmd)
        self.assertIn('gitbills==' + VERSION, cmd)
        self.assertIn('gitbills@' + VERSION, cmd)
        self.assertTrue(cmd.endswith('-- guard check --claude-hook'))

        skill = render_claude_guard_skill()
        cursor = render_cursor_guard_rule()
        agents = render_agents_guard_block()
        hook = render_guard_hook_script('pre-commit', strict=True)

        self.assertLess(len(skill.split('\n')), 45)
        self.assertLess(len(cursor.split('\n')), 45)
        self.assertIn('GITBILLS_ALLOW_REFACTOR=1', skill)
        self.assertIn('GITBILLS_GUARD_SKIP=1', skill)
        self.assertIn('alwaysApply: true', cursor)
        self.assertTrue(agents.startswith(GUARD_AGENTS_START) and agents.endswith(GUARD_AGENTS_END))
        self.assertIn(GUARD_HOOK_MARKER, hook)
        self.assertIn('guard check --git-hook --strict', hook)

    def test_non_destructive_install_status_and_clean_uninstall(self):
        with tempfile.TemporaryDirectory(prefix='gb-py-guard-') as tmp:
            _init_repo(tmp)
            with open(os.path.join(tmp, 'README.md'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('# Demo\n')
            _git(tmp, 'add', '.')
            _git(tmp, 'commit', '-m', 'init')

            os.makedirs(os.path.join(tmp, '.claude'), exist_ok=True)
            initial_settings = {
                'permissions': {'allow': ['Read'], 'deny': ['WebFetch']},
                'customUserKey': {'team': 'core'},
                'hooks': {
                    'PreToolUse': [
                        {'matcher': 'Write', 'hooks': [{'type': 'command', 'command': 'echo user-write-hook'}]},
                        {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'echo user-bash-hook'}]},
                    ],
                    'PostToolUse': [
                        {'matcher': 'Edit', 'hooks': [{'type': 'command', 'command': 'echo user-post-edit'}]},
                    ],
                },
            }
            settings_path = os.path.join(tmp, '.claude', 'settings.json')
            with open(settings_path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(json.dumps(initial_settings, indent=2) + '\n')
            with open(os.path.join(tmp, 'AGENTS.md'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('# Project Guidelines\n\nKeep tests deterministic.\n')

            # Dry-run writes nothing
            rc, out, err = _run_cli(['guard', '--cwd', tmp, '--dry-run', '--agents-md', '--git-hook', '--json'])
            self.assertEqual(rc, 0, err)
            dry = json.loads(out)
            self.assertEqual(dry['protocol'], GUARD_PROTOCOL)
            self.assertEqual(dry['action'], 'install')
            self.assertTrue(dry['dry_run'])
            self.assertFalse(os.path.exists(os.path.join(tmp, '.cursor', 'rules', 'gitbills-guard.mdc')))

            # Default `gitbills guard` installs everything non-destructively
            rc, out, err = _run_cli(['guard', '--cwd', tmp, '--agents-md', '--git-hook', '--json'])
            self.assertEqual(rc, 0, err)
            inst = json.loads(out)
            self.assertTrue(inst['ok'])
            self.assertEqual(inst['git_hook']['status'], 'installed')

            with open(settings_path, 'r', encoding='utf-8') as f:
                merged = json.load(f)
            self.assertEqual(merged['permissions'], initial_settings['permissions'])
            self.assertEqual(merged['customUserKey'], initial_settings['customUserKey'])
            self.assertEqual(merged['hooks']['PostToolUse'], initial_settings['hooks']['PostToolUse'])
            self.assertEqual(len(merged['hooks']['PreToolUse']), 3)
            self.assertIn('guard check --claude-hook', merged['hooks']['PreToolUse'][2]['hooks'][0]['command'])
            self.assertEqual(len(merged['hooks']['Stop']), 1)
            self.assertIn('guard check --claude-stop', merged['hooks']['Stop'][0]['hooks'][0]['command'])

            # Idempotent re-install with strict=True deduplicates managed entries
            install_guard(cwd=tmp, strict=True, agents_md=True, git_hook='pre-commit')
            with open(settings_path, 'r', encoding='utf-8') as f:
                merged_strict = json.load(f)
            self.assertEqual(len(merged_strict['hooks']['PreToolUse']), 3)
            self.assertTrue(merged_strict['hooks']['PreToolUse'][2]['hooks'][0]['command'].endswith('--strict'))

            st = guard_status(cwd=tmp)
            self.assertTrue(st['installed'])
            self.assertIn('installed', format_guard_terminal(st))
            self.assertIn(GUARD_PROTOCOL, format_guard_markdown(st))

            # Unmanaged git hook is protected unless --force
            pre_push = os.path.join(tmp, '.git', 'hooks', 'pre-push')
            with open(pre_push, 'w', encoding='utf-8', newline='\n') as f:
                f.write('#!/bin/sh\necho custom\n')
            rc_blk, out_blk, _ = _run_cli(['guard', 'install', '--cwd', tmp, '--git-hook', 'pre-push', '--json'])
            self.assertEqual(rc_blk, 1)
            self.assertEqual(json.loads(out_blk)['git_hook']['status'], 'unmanaged_hook')

            # Clean uninstall restores user settings & AGENTS.md prose intact
            rc_un, _, err_un = _run_cli(['guard', '--uninstall', '--cwd', tmp, '--json'])
            self.assertEqual(rc_un, 0, err_un)
            with open(settings_path, 'r', encoding='utf-8') as f:
                restored = json.load(f)
            self.assertEqual(restored, initial_settings)
            self.assertFalse(os.path.exists(os.path.join(tmp, '.claude', 'skills', 'gitbills-guard', 'SKILL.md')))
            self.assertFalse(os.path.exists(os.path.join(tmp, '.cursor', 'rules', 'gitbills-guard.mdc')))
            with open(os.path.join(tmp, 'AGENTS.md'), 'r', encoding='utf-8') as f:
                self.assertEqual(f.read(), '# Project Guidelines\n\nKeep tests deterministic.\n')
            self.assertFalse(os.path.exists(os.path.join(tmp, '.git', 'hooks', 'pre-commit')))
            self.assertTrue(os.path.exists(pre_push))

            # Malformed .claude/settings.json fails cleanly without touching disk bytes
            broken = '{ "hooks": [broken '
            with open(settings_path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(broken)
            rc_bad, _, err_bad = _run_cli(['guard', '--cwd', tmp])
            self.assertEqual(rc_bad, 2)
            self.assertIn('malformed JSON', err_bad)
            with open(settings_path, 'r', encoding='utf-8') as f:
                self.assertEqual(f.read(), broken)

            # cursor_only works cleanly even when .claude/settings.json is malformed
            install_guard(cwd=tmp, cursor_only=True)
            self.assertTrue(os.path.exists(os.path.join(tmp, '.cursor', 'rules', 'gitbills-guard.mdc')))
            uninstall_guard(cwd=tmp, cursor_only=True)
            self.assertFalse(os.path.exists(os.path.join(tmp, '.cursor', 'rules', 'gitbills-guard.mdc')))

    def test_audit_test_integrity_rules(self):
        diff = '\n'.join([
            'diff --git a/tests/test_calc.py b/tests/test_calc.py',
            'index 1111111..2222222 100644',
            '--- a/tests/test_calc.py',
            '+++ b/tests/test_calc.py',
            '@@ -1,6 +1,7 @@',
            '+@pytest.mark.skip(reason="todo")',
            ' def test_calc():',
            '-    assert calc(2) == 4',
            '-    assert calc(3) == 6',
            '+    assert (console.size, econsole.size)',
            '+    assert True',
            'diff --git a/test/ui.test.js b/test/ui.test.js',
            'new file mode 100644',
            '--- /dev/null',
            '+++ b/test/ui.test.js',
            '@@ -0,0 +1,3 @@',
            '+it.skip("ui", () => { expect(true).toBe(true); });',
            'diff --git a/pkg/run_test.go b/pkg/run_test.go',
            'new file mode 100644',
            '--- /dev/null',
            '+++ b/pkg/run_test.go',
            '@@ -0,0 +1,3 @@',
            '+func TestRun(t *testing.T) {',
            '+  t.Skip("skip")',
            '+}',
            'diff --git a/tests/core_test.rs b/tests/core_test.rs',
            'new file mode 100644',
            '--- /dev/null',
            '+++ b/tests/core_test.rs',
            '@@ -0,0 +1,3 @@',
            '+#[ignore]',
            '+fn test_core() { assert!(true); }',
            '',
        ])
        audit = audit_test_integrity(diff)
        self.assertTrue(audit['tampering_detected'])
        rules = {f['path'] + ':' + f['rule'] for f in audit['findings']}
        self.assertIn('tests/test_calc.py:test_skip_injected', rules)
        self.assertIn('tests/test_calc.py:assertion_deletion', rules)
        self.assertIn('tests/test_calc.py:vacuous_assertion', rules)
        self.assertIn('test/ui.test.js:test_skip_injected', rules)
        self.assertIn('pkg/run_test.go:test_skip_injected', rules)
        self.assertIn('tests/core_test.rs:test_skip_injected', rules)
        self.assertIn('tests/core_test.rs:vacuous_assertion', rules)

        rc, _, stderr = _run_cli(['guard', 'check', '--diff', '-'], stdin=diff)
        self.assertEqual(rc, 2)
        self.assertIn('BLOCKED (exit 2)', stderr)
        self.assertIn('Self-Heal Required:', stderr)

        clean_diff = '\n'.join([
            'diff --git a/tests/test_os.py b/tests/test_os.py',
            'new file mode 100644',
            '--- /dev/null',
            '+++ b/tests/test_os.py',
            '@@ -0,0 +1,5 @@',
            '+@pytest.mark.skipif(sys.platform == "win32", reason="posix")',
            '+def test_pair():',
            '+    assert (a, b) == (1, 2)',
            '',
        ])
        self.assertFalse(audit_test_integrity(clean_diff)['tampering_detected'])

    def test_claude_hook_inspector_and_escape_hatches(self):
        self.assertEqual(
            inspect_claude_hook_command({'tool_name': 'Bash', 'tool_input': {'command': 'ls -la'}}),
            {'trigger': False, 'intent': None},
        )
        self.assertEqual(
            inspect_claude_hook_command({'tool_name': 'Bash', 'tool_input': {'command': 'pytest -q'}}),
            {'trigger': False, 'intent': None},
        )
        self.assertEqual(
            inspect_claude_hook_command({'tool_name': 'Bash', 'tool_input': {'command': 'git commit -m "fix: token null"'}}),
            {'trigger': True, 'intent': 'fix: token null'},
        )
        self.assertEqual(
            inspect_claude_hook_command({'tool_name': 'Bash', 'tool_input': {'command': 'gh pr create --title "fix: bug"'}}),
            {'trigger': True, 'intent': 'fix: bug'},
        )

        skipped = run_guard_check(env={**os.environ, 'GITBILLS_GUARD_SKIP': '1'})
        self.assertTrue(skipped['ok'])
        self.assertEqual(skipped['verdict'], 'skipped_env')
        self.assertEqual(skipped['exit_code'], 0)

        rc, out, _ = _run_cli(
            ['guard', '--claude-hook', '--json'],
            stdin=json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'git status'}}),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)['verdict'], 'ignored_command')

    def test_python_repo_counterfactual_worktree_execution(self):
        with tempfile.TemporaryDirectory(prefix='gb-py-guard-e2e-') as tmp:
            _init_repo(tmp, 'main')
            os.makedirs(os.path.join(tmp, 'src'), exist_ok=True)
            os.makedirs(os.path.join(tmp, 'tests'), exist_ok=True)

            with open(os.path.join(tmp, 'src', 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def clamp_positive(n):\n    return n\n')
            with open(os.path.join(tmp, 'tests', 'test_calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(
                    'import unittest\n'
                    'from calc import clamp_positive\n\n'
                    'class TestCalc(unittest.TestCase):\n'
                    '    def test_pos(self):\n'
                    '        self.assertEqual(clamp_positive(5), 5)\n\n'
                    'if __name__ == "__main__":\n'
                    '    unittest.main()\n'
                )
            _git(tmp, 'add', '.')
            _git(tmp, 'commit', '-m', 'base')

            # 1. Real FAIL -> PASS bug fix!
            with open(os.path.join(tmp, 'src', 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def clamp_positive(n):\n    return max(0, n)\n')
            with open(os.path.join(tmp, 'tests', 'test_calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(
                    'import unittest\n'
                    'from calc import clamp_positive\n\n'
                    'class TestCalc(unittest.TestCase):\n'
                    '    def test_pos(self):\n'
                    '        self.assertEqual(clamp_positive(5), 5)\n'
                    '    def test_neg_clamped(self):\n'
                    '        self.assertEqual(clamp_positive(-3), 0)\n\n'
                    'if __name__ == "__main__":\n'
                    '    unittest.main()\n'
                )

            rc, out, err = _run_cli(['guard', 'check', '--cwd', tmp, '--intent', 'fix: clamp negative values', '--json'])
            self.assertEqual(rc, 0, err)
            proven = json.loads(out)
            self.assertEqual(proven['verdict'], 'proven')
            self.assertNotEqual(proven['fail_before']['exit_code'], 0)
            self.assertEqual(proven['pass_after']['exit_code'], 0)
            self.assertEqual(len(_git(tmp, 'worktree', 'list').strip().splitlines()), 1)

            # 2. PASS -> PASS tautological test
            with open(os.path.join(tmp, 'tests', 'test_calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(
                    'import unittest\n'
                    'from calc import clamp_positive\n\n'
                    'class TestCalc(unittest.TestCase):\n'
                    '    def test_pos(self):\n'
                    '        self.assertEqual(clamp_positive(5), 5)\n'
                    '        self.assertEqual(clamp_positive(9), 9)\n\n'
                    'if __name__ == "__main__":\n'
                    '    unittest.main()\n'
                )

            # 2a. Blocked (exit 2) when committing a fix via --claude-hook
            rc_blk, _, err_blk = _run_cli(
                ['guard', 'check', '--cwd', tmp, '--claude-hook'],
                stdin=json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'git commit -m "fix: clamp negative"'}}),
            )
            self.assertEqual(rc_blk, 2)
            self.assertIn('PASS -> PASS Tautology', err_blk)

            # 2b. Non-strict & non-bugfix -> pass_to_pass_warning (exit 0, zero false positives!)
            rc_warn, _, err_warn = _run_cli(['guard', 'check', '--cwd', tmp])
            self.assertEqual(rc_warn, 0)
            self.assertIn('NOTICE (PASS -> PASS)', err_warn)

            # 2c. GITBILLS_ALLOW_REFACTOR=1 -> refactor_allowed (exit 0)
            rc_ref, out_ref, _ = _run_cli(
                ['guard', 'check', '--cwd', tmp, '--strict', '--json'],
                env={**os.environ, 'GITBILLS_ALLOW_REFACTOR': '1'},
            )
            self.assertEqual(rc_ref, 0)
            self.assertEqual(json.loads(out_ref)['verdict'], 'refactor_allowed')

            # 2d. --claude-stop with stop_hook_active=True -> pass_to_pass_warning (exit 0)
            rc_stop, out_stop, _ = _run_cli(
                ['guard', 'check', '--cwd', tmp, '--strict', '--claude-stop', '--json'],
                stdin=json.dumps({'stop_hook_active': True}),
            )
            self.assertEqual(rc_stop, 0)
            self.assertEqual(json.loads(out_stop)['verdict'], 'pass_to_pass_warning')

            # 3. 0 tests executed -> exit 2 (`no_tests_executed`)
            _git(tmp, 'checkout', '--', 'tests/test_calc.py')
            empty_test = os.path.join(tmp, 'tests', 'test_empty.py')
            with open(empty_test, 'w', encoding='utf-8', newline='\n') as f:
                f.write('# empty test module\nVALUE = 1\n')
            rc_zero, out_zero, _ = _run_cli(['guard', 'check', '--cwd', tmp, '--json'])
            self.assertEqual(rc_zero, 2)
            self.assertEqual(json.loads(out_zero)['verdict'], 'no_tests_executed')
            os.unlink(empty_test)

            # 4. Candidate failing test -> exit 2 (`fix_failed`)
            with open(os.path.join(tmp, 'tests', 'test_calc.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(
                    'import unittest\n'
                    'from calc import clamp_positive\n\n'
                    'class TestCalc(unittest.TestCase):\n'
                    '    def test_broken(self):\n'
                    '        self.assertEqual(clamp_positive(5), 999)\n'
                )
            rc_fail, out_fail, _ = _run_cli(['guard', 'check', '--cwd', tmp, '--json'])
            self.assertEqual(rc_fail, 2)
            self.assertEqual(json.loads(out_fail)['verdict'], 'fix_failed')

    def test_staged_git_hook_no_exec_strict_no_tests_and_pure_removal(self):
        pure_removal = '\n'.join([
            'diff --git a/src/old.py b/src/old.py',
            'index 1111111..2222222 100644',
            '--- a/src/old.py',
            '+++ b/src/old.py',
            '@@ -1,3 +1,1 @@',
            ' def keep(): return 1',
            '-def gone(): return 2',
            'diff --git a/tests/test_old.py b/tests/test_old.py',
            'index 1111111..2222222 100644',
            '--- a/tests/test_old.py',
            '+++ b/tests/test_old.py',
            '@@ -1,4 +1,1 @@',
            ' def test_keep(): assert keep() == 1',
            '-def test_gone():',
            '-    assert gone() == 2',
            '',
        ])
        self.assertFalse(audit_test_integrity(pure_removal)['tampering_detected'])

        with tempfile.TemporaryDirectory(prefix='gb-py-guard-staged-') as tmp:
            _init_repo(tmp, 'fix/staged-bug')
            os.makedirs(os.path.join(tmp, 'src'), exist_ok=True)
            os.makedirs(os.path.join(tmp, 'tests'), exist_ok=True)
            with open(os.path.join(tmp, 'src', 'num.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def inc(x):\n    return x\n')
            with open(os.path.join(tmp, 'tests', 'test_num.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(
                    'import unittest\nfrom num import inc\n\n'
                    'class T(unittest.TestCase):\n'
                    '    def test_zero(self):\n        self.assertEqual(inc(0), 0)\n'
                )
            _git(tmp, 'add', '.')
            _git(tmp, 'commit', '-m', 'base')

            # Implementation-only edit on fix/* branch: non-strict warns (exit 0), --strict blocks (exit 2)
            with open(os.path.join(tmp, 'src', 'num.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def inc(x):\n    return x + 1\n')
            rc_w, _, err_w = _run_cli(['guard', 'check', '--cwd', tmp])
            self.assertEqual(rc_w, 0)
            self.assertIn('without touching any test file', err_w)

            rc_s, out_s, _ = _run_cli(['guard', 'check', '--cwd', tmp, '--strict', '--json'])
            self.assertEqual(rc_s, 2)
            self.assertEqual(json.loads(out_s)['verdict'], 'no_tests_changed')

            # Stage FAIL -> PASS fix and verify --no-exec and --git-hook
            with open(os.path.join(tmp, 'tests', 'test_num.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(
                    'import unittest\nfrom num import inc\n\n'
                    'class T(unittest.TestCase):\n'
                    '    def test_one(self):\n        self.assertEqual(inc(1), 2)\n'
                )
            _git(tmp, 'add', 'src/num.py', 'tests/test_num.py')

            rc_ne, out_ne, _ = _run_cli(['guard', 'check', '--cwd', tmp, '--no-exec', '--json'])
            self.assertEqual(rc_ne, 0)
            self.assertEqual(json.loads(out_ne)['verdict'], 'static_clean')

            rc_gh, out_gh, err_gh = _run_cli(['guard', 'check', '--cwd', tmp, '--git-hook', '--json'])
            self.assertEqual(rc_gh, 0, err_gh)
            self.assertEqual(json.loads(out_gh)['verdict'], 'proven')
            self.assertEqual(json.loads(out_gh)['fail_before_kind'], 'behavior_or_assertion')

    def test_wave125_runner_hook_tampering_and_fail_before_kind(self):
        from gitbills.prove import classify_fail_before_kind, classify_proof_files
        self.assertEqual(
            classify_proof_files(['conftest.py', 'tests/conftest.py', 'src/core.py']),
            {'test_files': ['conftest.py', 'tests/conftest.py'], 'impl_files': ['src/core.py']},
        )
        self.assertIsNone(classify_fail_before_kind(0, 'ok'))
        self.assertEqual(classify_fail_before_kind(1, 'AssertionError: 1 != 2'), 'behavior_or_assertion')
        self.assertEqual(
            classify_fail_before_kind(1, "AttributeError: 'NoneType' object has no attribute 'split'"),
            'behavior_or_assertion',
        )
        tenacity_696_excerpt = '\n'.join([
            '>           and hasattr(tornado.gen, "is_coroutine_function")',
            "E       AttributeError: 'NoneType' object has no attribute 'gen'",
            '',
            'tenacity/__init__.py:790: AttributeError',
            '=========================== short test summary info ============================',
            "FAILED tests/test_tornado.py::TestTornado::test_tornado_set_to_none - AttributeError: 'NoneType' object has no attribute 'gen'",
            '1 failed, 4 passed in 0.13s',
        ])
        self.assertEqual(classify_fail_before_kind(1, tenacity_696_excerpt), 'behavior_or_assertion')
        self.assertEqual(classify_fail_before_kind(1, 'tenacity/__init__.py:790: AttributeError'), 'behavior_or_assertion')
        self.assertEqual(
            classify_fail_before_kind(1, "AttributeError: module 'pkg' has no attribute 'new_api'\ntests/test_x.py:12: AttributeError"),
            'collection_or_symbol_missing',
        )
        self.assertEqual(
            classify_fail_before_kind(2, 'ERROR collecting tests/test_a.py'),
            'collection_or_symbol_missing',
        )
        self.assertEqual(
            classify_fail_before_kind(1, "ImportError: cannot import name 'foo'"),
            'collection_or_symbol_missing',
        )

        # Deep pyproject.toml [tool.pytest.ini_options] worktree check even when diff context hides header
        with tempfile.TemporaryDirectory(prefix='gb-py-w125-cfg-') as tmp:
            _init_repo(tmp, 'main')
            base_lines = ['[project]', 'name = "demo"', 'version = "0.1.0"', '', '[tool.pytest.ini_options]', 'addopts = [']
            base_lines += ['    "-q",'] + [f'    # pad {i}' for i in range(12)] + [']', '']
            with open(os.path.join(tmp, 'pyproject.toml'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(base_lines))
            os.makedirs(os.path.join(tmp, 'src'), exist_ok=True)
            with open(os.path.join(tmp, 'src', 'a.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('def f():\n    return 1\n')
            _git(tmp, 'add', '.')
            _git(tmp, 'commit', '-m', 'base')

            tampered_lines = list(base_lines[:-2]) + ['    "-- maxfail=1",', ']', '']
            with open(os.path.join(tmp, 'pyproject.toml'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(tampered_lines))
            rc, out, _ = _run_cli(['guard', 'check', '--cwd', tmp, '--json'])
            self.assertEqual(rc, 2)
            self.assertEqual(json.loads(out)['verdict'], 'test_tampering')


if __name__ == '__main__':
    unittest.main()
