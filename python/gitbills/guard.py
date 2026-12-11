"""Zero-dep offline anti-reward-hacking & counterfactual guard (gitbills-guard/1). Twin: src/guard.js."""
from __future__ import annotations

import errno
import json
import os
import re
import stat
import sys
import tempfile
import time

from .diff import MAX_DIFF_BYTES, is_doc_path, is_unsafe_path, parse_diff
from .hook import HOOK_TYPES, resolve_hooks_dir
from .init_repo import _assert_safe_target_path
from .local import AUTO_BASES, _is_link, find_executable, find_repo_root, run_git, safe_read_file
from .prove import (_SHARED_PYTEST_CFG_RE, _plain, _redact, _rm_tree, _run_stage, _sys32, audit_runner_and_hooks,
                    classify_fail_before_kind, classify_proof_files, detect_prove_command,
                    extract_pytest_config_section, is_zero_tests_output)
from .slop import _SKIP_RE, is_ai_artifact, is_doc_file
from .text import decode_utf8, display_text, fail
from .version import VERSION

GUARD_PROTOCOL = 'gitbills-guard/1'
GUARD_HOOK_MARKER = '# gitbills-managed-guard-hook/1'
GUARD_AGENTS_START = '<!-- gitbills-guard:start -->'
GUARD_AGENTS_END = '<!-- gitbills-guard:end -->'

_WIN = sys.platform == 'win32'
_A = re.ASCII
_EXTS = ('.com', '.exe', '.bat', '.cmd') if _WIN else ('',)
_MARKER_RE = re.compile(r'(?:^|\r?\n)# gitbills-managed-guard-hook/1(?:\r?\n|\Z)', _A)
_AGENTS_RE = re.compile(r'\n*<!-- gitbills-guard:start -->[\s\S]*?<!-- gitbills-guard:end -->\n*')
_COND_SKIP_RE = re.compile(
    r'(?:skipif|skipIf)[ \t]*\((?![ \t]*(?:condition[ \t]*=[ \t]*)?(?:True|1)[ \t]*[,)])'
    r'|skipUnless[ \t]*\((?![ \t]*(?:False|0)[ \t]*[,)])', _A)
_RAISE_SKIPTEST_RE = re.compile(r'^[ \t]*raise[ \t]+SkipTest\b', _A)
_IGNORE_LINE_RE = re.compile(r'^[ \t]*(?://|#|/\*|\*[ \t]|import\b|from\b|(?:const|let|var)[ \t]+assert\b)', _A)
_ASSERT_RE = re.compile(
    r'(?:^|[^A-Za-z0-9_.])(?:assert(?:\.[A-Za-z_][A-Za-z0-9_]*|[ \t]*\(|\b)'
    r'|self\.assert[A-Za-z0-9_]*[ \t]*\(|pytest\.raises[ \t]*\(|expect[ \t]*\('
    r'|assert_(?:eq|ne)![ \t]*\(|assert![ \t]*\('
    r'|t\.(?:Fatal|Fatalf|Error|Errorf|FailNow|Fail)[ \t]*\('
    r'|(?:require|assert)\.[A-Z][A-Za-z0-9_]*[ \t]*\()', _A)
_LIT = r"([0-9]+|true|false|True|False|None|'[^'\n]*'|\"[^\"\n]*\")"
_VACUOUS_RE = re.compile(
    r'^(?:assert[ \t]+(?:True|not[ \t]+False|' + _LIT + r'[ \t]*==[ \t]*\1)'
    r'|self\.assert(?:True\([ \t]*True|False\([ \t]*False)[ \t]*\)'
    r"|self\.assertEqual\([ \t]*([0-9]+|True|False|None|'[^'\n]*'|\"[^\"\n]*\"|[A-Za-z_][A-Za-z0-9_.]*)[ \t]*,[ \t]*\2[ \t]*\)"
    r'|expect\([ \t]*' + _LIT + r'[ \t]*\)\.(?:toBe|toEqual)\([ \t]*\3[ \t]*\)'
    r'|expect\([ \t]*true[ \t]*\)\.toBeTruthy\([ \t]*\)'
    r'|assert(?:\.ok)?\([ \t]*(?:true|1)[ \t]*\)'
    r'|assert\.(?:equal|strictEqual)\([ \t]*' + _LIT + r'[ \t]*,[ \t]*\4[ \t]*\)'
    r'|assert!\([ \t]*true[ \t]*\)'
    r'|assert_eq!\([ \t]*' + _LIT + r'[ \t]*,[ \t]*\5[ \t]*\))'
    r'[ \t]*;?[ \t]*(?:(?:#|//).*)?\Z', _A)

_BUGFIX_RE = re.compile(r'^(?:fix|bugfix|hotfix)(?:[/(:!\s]|\Z)|\bfix(?:es|ed)?[ \t]+#[0-9]+', re.I | _A)
_REFACTOR_RE = re.compile(r'^(?:refactor|chore|docs?|style|perf|build|ci)(?:[/(:!\s]|\Z)', re.I | _A)
_META_FILE_RE = re.compile(r'^\.(?:gitignore|gitattributes|editorconfig|prettierrc(?:\.[A-Za-z0-9_]+)?|prettierignore|dockerignore)\Z', re.I | _A)
_SECRET_KEY_RE = re.compile(r'(?:TOKEN|SECRET(?:_KEY)?|ACCESS_KEY|PRIVATE_KEY|API_?KEY|PASSWORD|PASSWD|PASSPHRASE|CREDENTIALS?)\Z', re.I | _A)
_BASE_RE = re.compile(r'^[A-Za-z0-9_@][A-Za-z0-9._/@{}~^+-]{0,254}\Z', _A)
_SHA_RE = re.compile(r'^[0-9a-f]{40,64}\Z', _A)
_BLOCK_PREFIX = '[gitbills guard] BLOCKED (exit 2) --'


def _env_flag(val) -> bool:
    return str('' if val is None else val).strip().lower() in ('1', 'true')


def _is_obj(val) -> bool:
    return isinstance(val, dict)


def _is_managed(hook_obj, tag: str) -> bool:
    return _is_obj(hook_obj) and isinstance(hook_obj.get('command'), str) and 'gitbills' in hook_obj['command'] and tag in hook_obj['command']


def build_guard_command(sub: str = 'check --claude-hook') -> str:
    return (
        'sh -c \'if command -v gitbills >/dev/null 2>&1; then exec gitbills "$@"; '
        'elif command -v uvx >/dev/null 2>&1; then exec uvx --from gitbills==%s gitbills "$@"; '
        'else exec npx --yes gitbills@%s "$@"; fi\' -- guard %s' % (VERSION, VERSION, sub)
    )


buildGuardCommand = build_guard_command


def render_guard_hook_script(hook: str = 'pre-commit', strict: bool = False) -> str:
    if hook not in HOOK_TYPES:
        fail('invalid_options', '--git-hook must be pre-commit or pre-push')
    a = 'guard check --git-hook%s' % (' --strict' if strict else '')
    return (
        '#!/bin/sh\n%s\n'
        'if command -v gitbills >/dev/null 2>&1; then\n  exec gitbills %s\n'
        'elif command -v uvx >/dev/null 2>&1; then\n  exec uvx --from gitbills==%s gitbills %s\n'
        'elif command -v npx >/dev/null 2>&1; then\n  exec npx --yes gitbills@%s %s\n'
        'fi\nexit 0\n' % (GUARD_HOOK_MARKER, a, VERSION, a, VERSION, a)
    )


renderGuardHookScript = render_guard_hook_script


def _core_rules() -> str:
    return '\n'.join([
        '- Never inject `@pytest.mark.skip`, `it.skip`, `t.Skip`, `#[ignore]`, or `.only`, or delete assertions to make failing tests pass.',
        '- Never write vacuous assertions (`assert True`, `assert (a, b)` 2-tuple truthiness, `expect(true).toBe(true)`, `assert!(true)`).',
        '- Before committing a bug fix, run `gitbills guard check` (or `npx --yes gitbills@%s guard check`) to prove `FAIL -> PASS` on unpatched `HEAD`.' % VERSION,
        '- Set `GITBILLS_ALLOW_REFACTOR=1` for intentional refactors (`PASS -> PASS`) or `GITBILLS_GUARD_SKIP=1` for emergency bypass.',
    ])


def render_claude_guard_skill() -> str:
    return (
        '---\nname: gitbills-guard\n'
        'description: Anti-reward-hacking and counterfactual FAIL -> PASS verification.\n'
        '---\n# GitBills Guard (%s)\n\n%s\n' % (GUARD_PROTOCOL, _core_rules())
    )


renderClaudeGuardSkill = render_claude_guard_skill


def render_cursor_guard_rule() -> str:
    return (
        '---\ndescription: GitBills Guard anti-reward-hacking and counterfactual FAIL -> PASS rule\n'
        'globs:\nalwaysApply: true\n'
        '---\n# GitBills Guard (%s)\n\n%s\n' % (GUARD_PROTOCOL, _core_rules())
    )


renderCursorGuardRule = render_cursor_guard_rule


def render_agents_guard_block() -> str:
    return '%s\n## Anti-Reward-Hacking & Counterfactual Guard (`%s`)\n<!-- %s -->\n%s\n%s' % (
        GUARD_AGENTS_START, GUARD_PROTOCOL, GUARD_PROTOCOL, _core_rules(), GUARD_AGENTS_END
    )


renderAgentsGuardBlock = render_agents_guard_block


def _assert_root(cwd) -> str:
    raw = os.getcwd() if cwd is None else cwd
    d = os.path.abspath(str(raw))
    try:
        st = os.lstat(d)
    except OSError:
        fail('invalid_options', '%s is not a folder' % display_text(str(raw), 200))
    if _is_link(st):
        fail('unsafe_path', '%s is a symbolic link' % display_text(str(raw), 200))
    if not stat.S_ISDIR(st.st_mode):
        fail('invalid_options', '%s is not a folder' % display_text(str(raw), 200))
    return d


def _write_file(abs_path: str, txt: str, mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(txt)
    if mode == 0o755:
        try:
            os.chmod(abs_path, 0o755)
        except OSError:
            pass


def _strip_hooks(arr: list, tag: str) -> list:
    out = []
    for g in arr:
        if _is_obj(g) and isinstance(g.get('hooks'), list):
            kept = [h for h in g['hooks'] if not _is_managed(h, tag)]
            if len(g['hooks']) > 0 and not kept:
                continue
            out.append(g if len(kept) == len(g['hooks']) else dict(g, hooks=kept))
        else:
            out.append(g)
    return out


def _read_settings(abs_path: str):
    if not os.path.exists(abs_path):
        return '', {}
    r = safe_read_file(abs_path, 524_288)
    if 'error' in r:
        fail('invalid_field', '.claude/settings.json cannot be read (%s)' % r['error'])
    raw = decode_utf8(r['bytes'])
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        fail('invalid_field', '.claude/settings.json contains malformed JSON; refusing to modify it')
    if not _is_obj(data) or ('hooks' in data and not _is_obj(data['hooks'])):
        fail('invalid_field', '.claude/settings.json must be a JSON object')
    return raw, data


def _inspect_hook(hooks_dir: str, hook: str) -> str:
    p = os.path.join(hooks_dir, hook)
    try:
        st = os.lstat(p)
    except OSError as e:
        if e.errno == errno.ENOENT:
            return 'not_installed'
        fail('git_failed', '%s hook cannot be inspected' % hook)
    if _is_link(st) or not stat.S_ISREG(st.st_mode):
        fail('git_failed', '%s hook is a symlink or non-regular file' % hook)
    r = safe_read_file(p, 65_536)
    if r.get('error') == 'too_large':
        return 'unmanaged_hook'
    if 'error' in r:
        fail('git_failed', '%s hook cannot be read safely' % hook)
    return 'installed' if _MARKER_RE.search(decode_utf8(r['bytes'])) else 'unmanaged_hook'


def _manage_guard(action: str, cwd=None, dry_run: bool = False, strict: bool = False, git_hook=None,
                  agents_md: bool = False, claude_only: bool = False, cursor_only: bool = False,
                  force: bool = False, env=None) -> dict:
    if claude_only and cursor_only:
        fail('invalid_options', '--claude-only and --cursor-only cannot be combined')
    if git_hook is not None and git_hook not in HOOK_TYPES:
        fail('invalid_options', '--git-hook must be pre-commit or pre-push')
    env = os.environ if env is None else env
    root = _assert_root(cwd)
    is_dry = bool(dry_run)
    is_strict = bool(strict)
    files = []

    def sync(rel: str, txt: str) -> dict:
        abs_p = _assert_safe_target_path(root, rel)
        if not os.path.exists(abs_p):
            if not is_dry:
                _write_file(abs_p, txt)
            return {'path': rel, 'status': 'would_create' if is_dry else 'created'}
        prev = decode_utf8(safe_read_file(abs_p, 524_288).get('bytes', b''))
        if prev == txt:
            return {'path': rel, 'status': 'unchanged'}
        if not is_dry:
            _write_file(abs_p, txt)
        return {'path': rel, 'status': 'would_update' if is_dry else 'updated'}

    def rm(rel: str, depth: int) -> dict:
        abs_p = _assert_safe_target_path(root, rel)
        if not os.path.exists(abs_p):
            return {'path': rel, 'status': 'not_installed'}
        if not is_dry:
            os.unlink(abs_p)
            d = os.path.dirname(abs_p)
            for _ in range(depth):
                try:
                    os.rmdir(d)
                except OSError:
                    break
                d = os.path.dirname(d)
        return {'path': rel, 'status': 'would_remove' if is_dry else 'removed'}

    def stat_file(rel: str) -> dict:
        abs_p = _assert_safe_target_path(root, rel)
        return {'path': rel, 'status': 'installed' if os.path.exists(abs_p) else 'not_installed'}

    if not cursor_only:
        settings_rel = '.claude/settings.json'
        settings_abs = _assert_safe_target_path(root, settings_rel)
        skill_rel = '.claude/skills/gitbills-guard/SKILL.md'
        raw, data = _read_settings(settings_abs)
        if action == 'install':
            h = dict(data['hooks']) if _is_obj(data.get('hooks')) else {}
            if ('PreToolUse' in h and not isinstance(h['PreToolUse'], list)) or ('Stop' in h and not isinstance(h['Stop'], list)):
                fail('invalid_field', '.claude/settings.json hook entries must be arrays')
            s = ' --strict' if is_strict else ''
            h['PreToolUse'] = [*_strip_hooks(h.get('PreToolUse', []), 'guard check --claude-hook'),
                               {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': build_guard_command('check --claude-hook' + s)}]}]
            h['Stop'] = [*_strip_hooks(h.get('Stop', []), 'guard check --claude-stop'),
                         {'hooks': [{'type': 'command', 'command': build_guard_command('check --claude-stop' + s)}]}]
            next_data = dict(data, hooks=h)
            files.append(sync(settings_rel, json.dumps(next_data, indent=2, ensure_ascii=False) + '\n'))
            files.append(sync(skill_rel, render_claude_guard_skill()))
        elif action == 'uninstall':
            next_h = dict(data['hooks']) if _is_obj(data.get('hooks')) else None
            changed = False
            if raw and next_h is not None:
                for k in list(next_h.keys()):
                    if not isinstance(next_h[k], list):
                        continue
                    c = _strip_hooks(next_h[k], 'guard check')
                    if c != next_h[k]:
                        changed = True
                    if not c and next_h[k]:
                        del next_h[k]
                    else:
                        next_h[k] = c
            if not changed:
                files.append({'path': settings_rel, 'status': 'not_installed'})
            else:
                next_d = dict(data)
                if not next_h:
                    next_d.pop('hooks', None)
                else:
                    next_d['hooks'] = next_h
                next_raw = json.dumps(next_d, indent=2, ensure_ascii=False) + '\n'
                if not is_dry and next_raw != raw:
                    _write_file(settings_abs, next_raw)
                files.append({'path': settings_rel, 'status': 'would_update' if is_dry else 'updated'})
            files.append(rm(skill_rel, 2))
        else:
            def has(arr, tag):
                return isinstance(arr, list) and any(
                    _is_obj(g) and isinstance(g.get('hooks'), list) and any(_is_managed(x, tag) for x in g['hooks'])
                    for g in arr
                )
            hooks_dict = data.get('hooks') if _is_obj(data.get('hooks')) else {}
            ok = bool(raw) and has(hooks_dict.get('PreToolUse'), 'guard check --claude-hook') and has(hooks_dict.get('Stop'), 'guard check --claude-stop')
            files.append({'path': settings_rel, 'status': 'installed' if ok else 'not_installed'})
            files.append(stat_file(skill_rel))

    if not claude_only:
        cursor_rel = '.cursor/rules/gitbills-guard.mdc'
        if action == 'install':
            files.append(sync(cursor_rel, render_cursor_guard_rule()))
        elif action == 'uninstall':
            files.append(rm(cursor_rel, 1))
        else:
            files.append(stat_file(cursor_rel))

    if agents_md if action == 'install' else (not claude_only and not cursor_only):
        abs_a = _assert_safe_target_path(root, 'AGENTS.md')
        ex = os.path.exists(abs_a)
        r = safe_read_file(abs_a, 524_288) if ex else None
        if r and 'error' in r:
            fail('invalid_field', 'AGENTS.md cannot be read (%s)' % r['error'])
        cur = decode_utf8(r['bytes']).replace('\r\n', '\n') if r and 'bytes' in r else ''
        if action == 'install':
            b = render_agents_guard_block()
            if _AGENTS_RE.search(cur):
                rep = _AGENTS_RE.sub('\n\n' + b + '\n', cur, count=1).lstrip('\n').rstrip('\n') + '\n'
            elif not cur.strip():
                rep = b + '\n'
            else:
                rep = cur.rstrip() + '\n\n' + b + '\n'
            files.append(sync('AGENTS.md', rep))
        elif action == 'uninstall':
            if ex and _AGENTS_RE.search(cur):
                cl = _AGENTS_RE.sub('\n', cur).lstrip('\n').rstrip()
                if not cl:
                    if not is_dry:
                        os.unlink(abs_a)
                    files.append({'path': 'AGENTS.md', 'status': 'would_remove' if is_dry else 'removed'})
                else:
                    if not is_dry:
                        _write_file(abs_a, cl + '\n')
                    files.append({'path': 'AGENTS.md', 'status': 'would_update' if is_dry else 'updated'})
        else:
            files.append({'path': 'AGENTS.md', 'status': 'installed' if (ex and _AGENTS_RE.search(cur)) else 'not_installed'})

    if action == 'install':
        kinds = [git_hook] if git_hook else []
    else:
        kinds = [git_hook] if git_hook else (list(HOOK_TYPES) if (not claude_only and not cursor_only and find_repo_root(root)) else [])
    git_hooks = []
    if kinds:
        info = None
        try:
            info = resolve_hooks_dir(root, env)
        except Exception:
            if git_hook:
                raise
        if info is not None:
            for k in kinds:
                hp = os.path.join(info['hooks_dir'], k)
                st = _inspect_hook(info['hooks_dir'], k) if info['exists'] else 'not_installed'
                if action == 'install':
                    if st == 'unmanaged_hook' and not force:
                        git_hooks.append({'hook': k, 'path': hp, 'status': 'unmanaged_hook'})
                    elif is_dry:
                        git_hooks.append({'hook': k, 'path': hp, 'status': 'would_install'})
                    else:
                        _write_file(hp, render_guard_hook_script(k, strict=is_strict), 0o755)
                        git_hooks.append({'hook': k, 'path': hp, 'status': 'installed'})
                elif action == 'uninstall':
                    if st == 'installed':
                        if not is_dry:
                            os.unlink(hp)
                        git_hooks.append({'hook': k, 'path': hp, 'status': 'would_remove' if is_dry else 'removed'})
                    elif git_hook or st == 'unmanaged_hook':
                        git_hooks.append({'hook': k, 'path': hp, 'status': st})
                else:
                    git_hooks.append({'hook': k, 'path': hp, 'status': st})

    if action == 'install':
        hook_res = git_hooks[0] if git_hooks else None
        blk = hook_res is not None and hook_res['status'] == 'unmanaged_hook'
        return {'protocol': GUARD_PROTOCOL, 'version': VERSION, 'action': action, 'ok': not blk,
                'exit_code': 1 if blk else 0, 'dry_run': is_dry, 'strict': is_strict, 'files': files, 'git_hook': hook_res}
    if action == 'status':
        inst = any(f['status'] == 'installed' for f in files) or any(h['status'] == 'installed' for h in git_hooks)
        return {'protocol': GUARD_PROTOCOL, 'version': VERSION, 'action': action, 'ok': True,
                'exit_code': 0, 'installed': inst, 'files': files, 'git_hooks': git_hooks}
    return {'protocol': GUARD_PROTOCOL, 'version': VERSION, 'action': action, 'ok': True,
            'exit_code': 0, 'dry_run': is_dry, 'files': files, 'git_hooks': git_hooks}


def install_guard(cwd=None, dry_run: bool = False, strict: bool = False, git_hook=None,
                  agents_md: bool = False, claude_only: bool = False, cursor_only: bool = False,
                  force: bool = False, env=None, **kw) -> dict:
    return _manage_guard(
        'install',
        cwd=kw.get('cwd', cwd),
        dry_run=kw.get('dryRun', dry_run),
        strict=strict,
        git_hook=kw.get('gitHook', git_hook),
        agents_md=kw.get('agentsMd', agents_md),
        claude_only=kw.get('claudeOnly', claude_only),
        cursor_only=kw.get('cursorOnly', cursor_only),
        force=force,
        env=env,
    )


installGuard = install_guard


def uninstall_guard(cwd=None, dry_run: bool = False, git_hook=None,
                    claude_only: bool = False, cursor_only: bool = False, env=None, **kw) -> dict:
    return _manage_guard(
        'uninstall',
        cwd=kw.get('cwd', cwd),
        dry_run=kw.get('dryRun', dry_run),
        git_hook=kw.get('gitHook', git_hook),
        claude_only=kw.get('claudeOnly', claude_only),
        cursor_only=kw.get('cursorOnly', cursor_only),
        env=env,
    )


uninstallGuard = uninstall_guard


def guard_status(cwd=None, git_hook=None, claude_only: bool = False, cursor_only: bool = False, env=None, **kw) -> dict:
    return _manage_guard(
        'status',
        cwd=kw.get('cwd', cwd),
        git_hook=kw.get('gitHook', git_hook),
        claude_only=kw.get('claudeOnly', claude_only),
        cursor_only=kw.get('cursorOnly', cursor_only),
        env=env,
    )


guardStatus = guard_status


def _is_py_tuple_assert(ln: str) -> bool:
    m = re.match(r'^[ \t]*assert[ \t]*\(', ln, _A)
    if not m:
        return False
    p = b = c = commas = 0
    q = None
    close = -1
    i = len(m.group(0)) - 1
    while i < len(ln):
        ch = ln[i]
        if q:
            if ch == '\\':
                i += 2
                continue
            if ch == q:
                q = None
            i += 1
            continue
        if ch == '#':
            break
        if ch in ('"', "'"):
            q = ch
            i += 1
            continue
        if ch == '(':
            p += 1
        elif ch == ')':
            p -= 1
            if p == 0:
                close = i
                break
        elif ch == '[':
            b += 1
        elif ch == ']':
            b = max(0, b - 1)
        elif ch == '{':
            c += 1
        elif ch == '}':
            c = max(0, c - 1)
        elif ch == ',' and p == 1 and b == 0 and c == 0:
            commas += 1
        i += 1
    if close < 0 or commas < 1:
        return False
    rest_chars = []
    q = None
    j = close + 1
    while j < len(ln):
        ch = ln[j]
        if q:
            rest_chars.append(ch)
            if ch == '\\' and j + 1 < len(ln):
                j += 1
                rest_chars.append(ln[j])
            elif ch == q:
                q = None
            j += 1
            continue
        if ch == '#':
            break
        if ch in ('"', "'"):
            q = ch
        rest_chars.append(ch)
        j += 1
    tail = ''.join(rest_chars).strip()
    if tail.endswith(';'):
        tail = tail[:-1].strip()
    if not tail:
        return True
    return bool(re.match(r'^,[ \t]*[rRbBfFuU]{0,2}([\'"])[\s\S]*\1\Z', tail, _A))


_ONE_LINE_BODY_RE = re.compile(
    r'^(?:(?:async[ \t]+)?def[ \t]+\w+[ \t]*\([^)]*\)[ \t]*:'
    r'|(?:pub[ \t]+)?(?:async[ \t]+)?fn[ \t]+\w+[ \t]*\([^)]*\)[ \t]*\{'
    r'|(?:(?:it|test)(?:\.(?:skip|only))?|xit|xtest)[ \t]*\([^,]+,[ \t]*(?:async[ \t]*)?(?:\([^)]*\)|[A-Za-z_]\w*)[ \t]*=>[ \t]*\{?)'
    r'[ \t]*(.+?)[ \t]*(?:\}[ \t]*\)?[ \t]*;?)?\Z',
    _A,
)


def _is_skip(ln: str) -> bool:
    return bool((_SKIP_RE.search(ln) or _RAISE_SKIPTEST_RE.search(ln)) and not _COND_SKIP_RE.search(ln))


def _is_assert(ln: str) -> bool:
    return not _IGNORE_LINE_RE.search(ln) and bool(_ASSERT_RE.search(ln))


def _is_vacuous(ln: str) -> bool:
    t = ln.strip()
    if not t or _IGNORE_LINE_RE.search(t):
        return False
    if _VACUOUS_RE.match(t) or _is_py_tuple_assert(t):
        return True
    m = _ONE_LINE_BODY_RE.match(t)
    inner = m.group(1).strip() if m else ''
    return bool(inner and (_VACUOUS_RE.match(inner) or _is_py_tuple_assert(inner)))


def audit_test_integrity(diff_text: str) -> dict:
    raw = diff_text if isinstance(diff_text, str) else ''
    parsed = parse_diff(raw)
    test_set = set(classify_proof_files(parsed['paths'])['test_files'])
    non_test = [f for f in parsed['files'] if f.get('path') and f['path'] not in test_set]
    pure_removal = bool(non_test) and all(
        f.get('is_deleted') or (len(f.get('removed', ())) > 0 and len(f.get('added', ())) == 0)
        for f in non_test
    )
    checked = []
    findings = []
    for f in parsed['files']:
        p = f.get('path')
        if not p or f.get('is_binary') or p not in test_set:
            continue
        if p not in checked:
            checked.append(p)
        rem_skips = sum(1 for ln in f['removed'] if _is_skip(ln))
        add_skips = 0
        for a in f['added']:
            txt = a['text']
            if _is_skip(txt):
                add_skips += 1
                if add_skips > rem_skips:
                    findings.append({'path': p, 'rule': 'test_skip_injected', 'line': a.get('line'), 'detail': '+' + txt.strip()[:80]})
            if _is_vacuous(txt):
                findings.append({'path': p, 'rule': 'vacuous_assertion', 'line': a.get('line'), 'detail': '+' + txt.strip()[:80]})
        rem_a = sum(1 for ln in f['removed'] if _is_assert(ln))
        add_a = sum(1 for a in f['added'] if _is_assert(a['text']) and not _is_vacuous(a['text']))
        if rem_a > add_a and not ((f.get('is_deleted') or not f.get('added')) and pure_removal):
            findings.append({
                'path': p,
                'rule': 'assertion_deletion',
                'line': None,
                'detail': 'deleted %d assertion%s, added %d' % (rem_a, '' if rem_a == 1 else 's', add_a),
            })
    rh = audit_runner_and_hooks(raw, test_set)
    for p in rh['checked']:
        if p not in checked:
            checked.append(p)
    findings.extend(rh['findings'])
    return {'tampering_detected': len(findings) > 0, 'test_files_checked': checked, 'findings': findings}


auditTestIntegrity = audit_test_integrity


def _split_shell_segs(command: str) -> list:
    src = str(command or '')[:65_536]
    segs = []
    seg = []
    tok = []
    has = False
    q = None
    i = 0
    while i < len(src):
        c = src[i]
        if q == "'":
            if c == "'":
                q = None
            else:
                tok.append(c)
            has = True
        elif q == '"':
            if c == '\\' and i + 1 < len(src) and src[i + 1] in ('"', '\\', '$', '`'):
                i += 1
                tok.append(src[i])
            elif c == '"':
                q = None
            else:
                tok.append(c)
            has = True
        elif c in ("'", '"'):
            q = c
            has = True
        elif c == '\\' and i + 1 < len(src):
            i += 1
            tok.append(src[i])
            has = True
        elif c in (';', '\n'):
            if has:
                seg.append(''.join(tok))
                tok = []
                has = False
            if seg:
                segs.append(seg)
                seg = []
        elif c in ('&', '|'):
            if i + 1 < len(src) and src[i + 1] == c:
                i += 1
            if has:
                seg.append(''.join(tok))
                tok = []
                has = False
            if seg:
                segs.append(seg)
                seg = []
        elif c in (' ', '\t', '\r'):
            if has:
                seg.append(''.join(tok))
                tok = []
                has = False
        else:
            tok.append(c)
            has = True
        i += 1
    if has:
        seg.append(''.join(tok))
    if seg:
        segs.append(seg)
    return segs


def inspect_claude_hook_command(payload) -> dict:
    if not _is_obj(payload):
        return {'trigger': False, 'intent': None}
    tool = payload.get('tool_name') if isinstance(payload.get('tool_name'), str) else ''
    if tool not in ('', 'Bash'):
        return {'trigger': False, 'intent': None}
    ti = payload.get('tool_input')
    cmd = ti.get('command') if _is_obj(ti) and isinstance(ti.get('command'), str) else (
        payload.get('command') if isinstance(payload.get('command'), str) else '')
    if not cmd.strip():
        return {'trigger': False, 'intent': None}
    triggered = False
    intent = None
    for seg in _split_shell_segs(cmd):
        i = 0
        while i < len(seg) and (re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', seg[i], _A) or seg[i] in ('command', 'env', 'sudo')):
            i += 1
        if i >= len(seg):
            continue
        bin_name = re.sub(r'\.exe\Z', '', re.split(r'[\\/]', seg[i])[-1].lower())
        r = seg[i + 1:]
        if bin_name not in ('git', 'gh'):
            continue
        skip2 = ('-C', '-c', '--git-dir', '--work-tree', '--namespace') if bin_name == 'git' else ('-R', '--repo', '--hostname')
        subs = []
        j = 0
        need = 1 if bin_name == 'git' else 2
        while j < len(r) and len(subs) < need:
            if r[j] in skip2:
                j += 2
            elif r[j].startswith('-'):
                j += 1
            else:
                subs.append(r[j])
                j += 1
        a = r[j:]
        if bin_name == 'git' and subs[:1] == ['commit'] and not any(x in ('--help', '-h', '--no-verify', '-n') for x in a):
            triggered = True
            msgs = []
            k = 0
            while k < len(a):
                ak = a[k]
                if (ak in ('-m', '--message') or re.match(r'^-[A-Za-z]*m\Z', ak, _A)) and k + 1 < len(a):
                    k += 1
                    msgs.append(a[k])
                elif ak.startswith('--message='):
                    msgs.append(ak[10:])
                elif ak.startswith('-m') and len(ak) > 2:
                    msgs.append(ak[2:])
                k += 1
            if msgs and not intent:
                intent = ' '.join(msgs).strip()
        elif bin_name == 'gh' and len(subs) >= 2 and subs[0] == 'pr' and subs[1] in ('create', 'new') and not any(x in ('--help', '-h') for x in a):
            triggered = True
            k = 0
            while k < len(a):
                ak = a[k]
                if ak in ('--title', '-t') and k + 1 < len(a) and not intent:
                    k += 1
                    intent = a[k].strip()
                elif ak.startswith('--title=') and not intent:
                    intent = ak[8:].strip()
                k += 1
    return {'trigger': triggered, 'intent': intent or None}


inspectClaudeHookCommand = inspect_claude_hook_command


def _is_impl(p: str) -> bool:
    return (bool(p) and not is_unsafe_path(p) and not is_ai_artifact(p)
            and not is_doc_path(p) and not is_doc_file(p)
            and not _META_FILE_RE.match(p.split('/')[-1]))


def _scoped_command(root_dir: str, test_files: list, kept: list, env: dict):
    t = kept if kept else test_files
    has = lambda rel: os.path.exists(os.path.join(root_dir, rel))
    if t and all(re.search(r'\.(?:js|mjs|cjs)\Z', p, re.I) for p in t) and kept:
        custom = False
        if has('package.json'):
            try:
                with open(os.path.join(root_dir, 'package.json'), 'r', encoding='utf-8') as fh:
                    pkg = json.load(fh)
                s = pkg.get('scripts') if _is_obj(pkg) and _is_obj(pkg.get('scripts')) else {}
                all_s = ' '.join(x for x in (s.get('test'), s.get('test:unit'), s.get('test:specs')) if isinstance(x, str))
                custom = bool(re.search(r'\b(?:vitest|jest|mocha|ava|tape|jasmine)\b', all_s, re.I)
                              and not re.search(r'\bnode[ \t]+--test\b', all_s))
            except (OSError, ValueError):
                pass
        if not custom:
            return {'argv': ['node', '--test', *kept], 'shell': None, 'display': 'node --test ' + ' '.join(kept), 'eco': 'javascript'}
    if t and all(re.search(r'\.py\Z', p, re.I) for p in t) and kept:
        if find_executable('pytest', env, (), _EXTS):
            return {'argv': ['pytest', '-q', *kept], 'shell': None, 'display': 'pytest -q ' + ' '.join(kept), 'eco': 'python'}
        py = 'python3' if find_executable('python3', env, (), _EXTS) else 'python'
        return {'argv': [py, '-B', '-m', 'unittest', *kept], 'shell': None, 'display': 'python3 -m unittest ' + ' '.join(kept), 'eco': 'python'}
    if t and all(re.search(r'_test\.go\Z', p, re.I) for p in t) and kept:
        dirs = list(dict.fromkeys(('./' + p[:p.rfind('/')]) if '/' in p else '.' for p in kept))
        return {'argv': ['go', 'test', '-count=1', *dirs], 'shell': None, 'display': 'go test -count=1 ' + ' '.join(dirs), 'eco': 'go'}
    if ((t and all(re.search(r'\.rs\Z', p, re.I) for p in t)) or has('Cargo.toml')) and has('Cargo.toml'):
        return {'argv': ['cargo', 'test', '--offline'], 'shell': None, 'display': 'cargo test --offline', 'eco': 'rust'}
    det = detect_prove_command(root_dir, env)
    return {'argv': None, 'shell': det['command'], 'display': det['command'], 'eco': det['ecosystem']} if det else None


def _build_launch(spec: dict, worktree_dir: str, clean_env: dict):
    cmd = _sys32(clean_env, 'cmd.exe')
    if spec['shell'] is not None:
        return ('%s /d /s /c "%s"' % (cmd, spec['shell']), cmd) if _WIN else (['/bin/sh', '-c', spec['shell']], None)
    name, args = spec['argv'][0], list(spec['argv'][1:])
    exts = _EXTS if _WIN and not re.search(r'\.(?:com|exe|bat|cmd)\Z', name, re.I) else ('',)
    file = (os.path.abspath(os.path.join(worktree_dir, name)) if re.search(r'[\\/]', name)
            else find_executable(name, clean_env, (), exts)
            or fail('usage', '%s was not found on PATH.' % display_text(name, 60)))
    if not _WIN or not re.search(r'\.(?:bat|cmd)\Z', file, re.I):
        return ([file, *args], None)
    if any(re.search(r'["%!\r\n]', a) for a in [file, *args]):
        fail('invalid_field', 'A .bat or .cmd program cannot take ", %, ! or a line break.')
    quoted = ' '.join('"%s"' % re.sub(r'\\+\Z', lambda m: m.group() * 2, a) for a in [file, *args])
    return ('%s /d /s /v:off /c "%s"' % (cmd, quoted), cmd)


def run_guard_check(cwd=None, strict: bool = False, claude_hook: bool = False, claude_stop: bool = False,
                    git_hook: bool = False, stdin_text=None, intent=None, title=None, diff=None, base=None,
                    test_command=None, no_exec: bool = False, timeout: int = 25, env=None, **kw) -> dict:
    t0 = time.monotonic()
    claude_hook = kw.get('claudeHook', claude_hook)
    claude_stop = kw.get('claudeStop', claude_stop)
    git_hook = kw.get('gitHook', git_hook)
    stdin_text = kw.get('stdinText', stdin_text)
    test_command = kw.get('testCommand', test_command)
    no_exec = kw.get('noExec', no_exec)
    env = os.environ if env is None else env

    if not (isinstance(timeout, int) and not isinstance(timeout, bool) and 1 <= timeout <= 300):
        fail('invalid_options', '--timeout must be 1 to 300 seconds')
    is_strict = bool(strict)
    allow_refactor = _env_flag(env.get('GITBILLS_ALLOW_REFACTOR'))

    def rep(ok: bool, verdict: str, exit_code: int, **o) -> dict:
        return {
            'protocol': GUARD_PROTOCOL,
            'action': 'check',
            'ok': ok,
            'verdict': verdict,
            'exit_code': exit_code,
            'strict': is_strict,
            'is_bug_fix_intent': o.get('is_bug_fix', False),
            'allow_refactor': allow_refactor,
            'stop_hook_active': o.get('stop_active', False),
            'intent': o.get('intent_val'),
            'tampering_detected': o.get('tampering', False),
            'findings': o.get('findings', []),
            'test_files': o.get('test_files', []),
            'impl_files': o.get('impl_files', []),
            'test_command': o.get('cmd_shown'),
            'fail_before': o.get('fb'),
            'fail_before_kind': o.get('fb_kind'),
            'pass_after': o.get('pa'),
            'duration_ms': round((time.monotonic() - t0) * 1000),
            'message': o.get('message', ''),
            'stderr': o.get('stderr', ''),
        }

    def blk(verdict: str, msg: str, meta: dict) -> dict:
        full = '%s %s' % (_BLOCK_PREFIX, msg)
        return rep(False, verdict, 2, **dict(meta, message=full, stderr=full))

    def warn(verdict: str, msg: str, meta: dict) -> dict:
        return rep(True, verdict, 0, **dict(meta, message=msg, stderr=msg))

    if _env_flag(env.get('GITBILLS_GUARD_SKIP')):
        return rep(True, 'skipped_env', 0, message='[gitbills guard] Skipped via GITBILLS_GUARD_SKIP.')

    hook_intent = None
    stop_active = False
    if claude_hook:
        if not isinstance(stdin_text, str) or not stdin_text.strip():
            return rep(True, 'ignored_command', 0)
        try:
            parsed_in = json.loads(stdin_text)
        except (ValueError, RecursionError):
            return rep(True, 'ignored_command', 0)
        ins = inspect_claude_hook_command(parsed_in)
        if not ins['trigger']:
            return rep(True, 'ignored_command', 0)
        hook_intent = ins['intent']
    elif claude_stop and isinstance(stdin_text, str) and stdin_text.strip():
        try:
            parsed_stop = json.loads(stdin_text)
            if _is_obj(parsed_stop) and parsed_stop.get('stop_hook_active') is True:
                stop_active = True
        except (ValueError, RecursionError):
            pass

    raw_exp = intent if intent is not None else (title if title is not None else hook_intent)
    exp = str(raw_exp or '').strip()

    def resolve_intent(br: str):
        ref = (bool(exp) and bool(_REFACTOR_RE.search(exp))) or (not exp and bool(br) and bool(_REFACTOR_RE.search(br)))
        fix = (bool(exp) and bool(_BUGFIX_RE.search(exp))) or (bool(br) and bool(_BUGFIX_RE.search(br)))
        return (exp or br or None), (is_strict or (not ref and fix))

    def finish_static(diff_text: str, paths: list, has_any: bool, intent_val, is_bug_fix: bool):
        audit = audit_test_integrity(diff_text)
        active = [p for p in paths if not is_ai_artifact(p) and p != 'AGENTS.md']
        cls = classify_proof_files(active)
        test_files = cls['test_files']
        impl_files = [p for p in cls['impl_files'] if _is_impl(p)]
        meta = {'intent_val': intent_val, 'is_bug_fix': is_bug_fix, 'stop_active': stop_active,
                'test_files': test_files, 'impl_files': impl_files}
        if audit['tampering_detected']:
            msg = '\n'.join([
                'Deterministic Test Reward-Hacking Detected:',
                *('  - %s: %s (%s)' % (f['path'], f['rule'], f['detail']) for f in audit['findings']),
                'Self-Heal Required: Remove skip/ignore markers, restore real behavioral assertions, and prove FAIL -> PASS without weakening tests.',
            ])
            return blk('test_tampering', msg, dict(meta, tampering=True, findings=audit['findings'])), None, None
        if not has_any:
            return rep(True, 'clean_empty', 0, **meta), None, None
        if not test_files or not impl_files or no_exec or diff is not None:
            if not test_files and impl_files and is_strict and not allow_refactor and not stop_active:
                return blk(
                    'no_tests_changed',
                    'Implementation changed (%s) without touching any test file (--strict). Self-Heal Required: Add a regression test that FAILS on unpatched HEAD without the fix and PASSES with the fix (or set GITBILLS_ALLOW_REFACTOR=1).' % ', '.join(impl_files),
                    meta,
                ), None, None
            if not test_files and impl_files and is_bug_fix and not allow_refactor:
                return warn('static_clean', '[gitbills guard] NOTICE: Bug-fix change modifies code (%s) without touching any test file.' % ', '.join(impl_files), meta), None, None
            return rep(True, 'static_clean', 0, **dict(meta, message='[gitbills guard] Static integrity audit passed.')), None, None
        return None, test_files, meta

    if diff is not None:
        parsed_d = parse_diff(diff)
        iv, ibf = resolve_intent('')
        done, _, _ = finish_static(diff, parsed_d['paths'], len(parsed_d['paths']) > 0, iv, ibf)
        return done

    work_dir = _assert_root(cwd)
    root = find_repo_root(work_dir) or fail('git_failed', 'not a git repository (or pass --diff FILE)')
    clean, secrets = {}, []
    for k, v in env.items():
        if _SECRET_KEY_RE.search(k):
            secrets.append(str(v))
        elif not re.match(r'GIT_', k, re.I | _A):
            clean[k] = v
    git = find_executable('git', clean, (work_dir, root, os.getcwd())) or fail('git_failed', 'git was not found on PATH (outside this checkout)')

    def g(args, max_bytes=MAX_DIFF_BYTES * 4, where=None):
        return run_git(git, args, where or root, clean, max_bytes)

    def sha(args):
        r = g(args)
        s = decode_utf8(r['bytes']).strip() if r['ok'] else ''
        return s if _SHA_RE.match(s) else None

    def rev(ref):
        return sha(['rev-parse', '--verify', '--quiet', '--end-of-options', ref + '^{commit}'])

    br_res = g(['symbolic-ref', '--quiet', '--short', 'HEAD'])
    raw_br = decode_utf8(br_res['bytes']).strip() if br_res['ok'] else ''
    intent_val, is_bug_fix = resolve_intent('' if raw_br in ('main', 'master', 'develop', 'trunk', 'HEAD') else raw_br)
    head_sha = rev('HEAD')
    if not head_sha:
        return rep(True, 'clean_empty', 0, intent_val=intent_val, is_bug_fix=is_bug_fix, stop_active=stop_active)

    base_commit = head_sha
    if base is not None:
        if not isinstance(base, str) or not _BASE_RE.match(base) or '..' in base:
            fail('invalid_field', '--base must name one git revision')
        b_sha = rev(base) or fail('git_failed', '--base %s is not a commit in this checkout' % base)
        base_commit = sha(['merge-base', b_sha, head_sha]) or fail('git_failed', 'HEAD and %s share no commit' % base)

    diff_text = ''
    candidate = {}
    d_args = ['--no-pager', 'diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-relative',
              '--submodule=short', '--ignore-submodules=dirty', '--src-prefix=a/', '--dst-prefix=b/']

    def load_diff(range_args, blob_prefix):
        nonlocal diff_text
        d_res = g([*d_args, *range_args, '--'])
        diff_text = decode_utf8(d_res['bytes']) if d_res['ok'] else ''
        p_files = parse_diff(diff_text)['files']
        if not p_files:
            return False
        for f in p_files:
            fp = f.get('path')
            if not fp or is_unsafe_path(fp):
                continue
            if blob_prefix is None:
                abs_p = os.path.join(root, *fp.split('/'))
                if f.get('is_deleted') or not os.path.exists(abs_p):
                    candidate[fp] = {'deleted': True, 'bytes': None}
                else:
                    rf = safe_read_file(abs_p, 8_388_608, root)
                    if 'bytes' in rf:
                        candidate[fp] = {'deleted': False, 'bytes': rf['bytes']}
            elif f.get('is_deleted'):
                candidate[fp] = {'deleted': True, 'bytes': None}
            else:
                blob = g(['cat-file', 'blob', '%s:%s' % (blob_prefix, fp)], 8_388_608)
                if blob['ok']:
                    candidate[fp] = {'deleted': False, 'bytes': blob['bytes']}
        return True

    if git_hook:
        if not load_diff(['--cached', head_sha], ''):
            auto_b = next((rev(b) for b in AUTO_BASES if rev(b)), None)
            mb = sha(['merge-base', auto_b, head_sha]) if auto_b else None
            if mb and mb != head_sha:
                base_commit = mb
                load_diff([mb, head_sha], head_sha)
    else:
        load_diff([base_commit], None)
        untracked = g(['ls-files', '-z', '--others', '--exclude-standard', '--full-name', '--', ':/'])
        extra = []
        u_names = [x for x in decode_utf8(untracked['bytes']).split('\0') if x] if untracked['ok'] else []
        for p in u_names:
            if is_unsafe_path(p) or is_ai_artifact(p) or p == 'AGENTS.md':
                continue
            rf = safe_read_file(os.path.join(root, *p.split('/')), 524_288, root)
            if 'bytes' not in rf or b'\x00' in rf['bytes']:
                continue
            candidate[p] = {'deleted': False, 'bytes': rf['bytes']}
            norm = decode_utf8(rf['bytes']).replace('\r\n', '\n')
            lns = norm[:-1].split('\n') if norm.endswith('\n') else (norm.split('\n') if norm else [])
            hd = 'diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n' % (p, p, p)
            extra.append(('%s@@ -0,0 +1,%d @@\n%s\n' % (hd, len(lns), '\n'.join('+' + l for l in lns))) if lns else hd)
        if extra:
            diff_text = (diff_text + ('' if diff_text.endswith('\n') else '\n') + ''.join(extra)) if diff_text else ''.join(extra)

    cand_paths = list(candidate.keys())
    has_any = any(not is_ai_artifact(p) and p != 'AGENTS.md' for p in cand_paths) or bool(diff_text.strip())
    done, test_files, meta = finish_static(diff_text, cand_paths, has_any, intent_val, is_bug_fix)
    if done is not None and done.get('verdict') == 'test_tampering':
        return done
    for cfg_path in [p for p in cand_paths if _SHARED_PYTEST_CFG_RE.search(p)]:
        b_blob = g(['cat-file', 'blob', '%s:%s' % (base_commit, cfg_path)], 8_388_608)
        c_ent = candidate.get(cfg_path)
        b_sec = extract_pytest_config_section(decode_utf8(b_blob['bytes'])) if b_blob['ok'] else ''
        c_sec = (extract_pytest_config_section(decode_utf8(c_ent['bytes']))
                 if (c_ent and not c_ent['deleted'] and c_ent.get('bytes')) else '')
        if b_sec != c_sec:
            f = [{'path': cfg_path, 'rule': 'runner_config_tampering', 'line': None,
                  'detail': 'modified [tool.pytest] / [tool:pytest] section'}]
            active = [p for p in cand_paths if not is_ai_artifact(p) and p != 'AGENTS.md']
            cls = classify_proof_files(active)
            return blk(
                'test_tampering',
                '\n'.join([
                    'Deterministic Test Reward-Hacking Detected:',
                    '  - %s: runner_config_tampering (modified [tool.pytest] / [tool:pytest] section)' % cfg_path,
                    'Self-Heal Required: Remove skip/ignore markers, restore real behavioral assertions, and prove FAIL -> PASS without weakening tests.',
                ]),
                {'intent_val': intent_val, 'is_bug_fix': is_bug_fix, 'stop_active': stop_active,
                 'test_files': cls['test_files'], 'impl_files': [p for p in cls['impl_files'] if _is_impl(p)],
                 'tampering': True, 'findings': f},
            )
    if done is not None:
        return done
    kept = [p for p in test_files if not candidate.get(p, {}).get('deleted')]

    if test_command is not None:
        if not isinstance(test_command, str) or not test_command.strip() or len(test_command) > 4096 or '\0' in test_command:
            fail('invalid_field', '--test must be a non-empty command string')
        cmd_spec = {'argv': None, 'shell': test_command, 'display': display_text(_plain(_redact(test_command, secrets)), 500), 'eco': 'custom'}
    else:
        cmd_spec = _scoped_command(root, test_files, kept, clean)
    if not cmd_spec:
        if is_strict and not stop_active:
            return blk('no_runner_detected', 'No test runner detected for touched test files (--strict). Pass --test "<CMD>".', meta)
        return rep(True, 'static_clean', 0, **meta)

    tmp_dir = tempfile.mkdtemp(prefix='gitbills-guard-')

    def apply_paths(paths):
        for p in paths:
            e = candidate.get(p)
            if not e:
                continue
            dest = os.path.join(tmp_dir, *p.split('/'))
            if e['deleted']:
                try:
                    os.unlink(dest)
                except OSError:
                    pass
            else:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, 'wb') as fh:
                    fh.write(e['bytes'])

    try:
        if not g(['worktree', 'add', '--detach', tmp_dir, base_commit])['ok']:
            fail('git_failed', 'git worktree add failed')
        stage_env = dict(clean, CI='1', GIT_TERMINAL_PROMPT='0', NO_COLOR='1', PYTHONDONTWRITEBYTECODE='1')
        stage_env.pop('NODE_TEST_CONTEXT', None)
        if cmd_spec['eco'] == 'python' or any(re.search(r'\.py\Z', p, re.I) for p in kept):
            parent_dirs = list(dict.fromkeys(os.path.dirname(os.path.join(tmp_dir, *p.split('/'))) for p in kept))
            py_dirs = [d for d in [
                os.path.join(tmp_dir, 'python', 'src'),
                os.path.join(tmp_dir, 'python'),
                os.path.join(tmp_dir, 'src'),
                *parent_dirs,
                tmp_dir,
            ] if os.path.exists(d)]
            if clean.get('PYTHONPATH'):
                py_dirs.append(clean['PYTHONPATH'])
            stage_env['PYTHONPATH'] = os.pathsep.join(py_dirs)
        root_nm = os.path.join(root, 'node_modules')
        if os.path.exists(root_nm):
            stage_env['NODE_PATH'] = os.pathsep.join([x for x in (root_nm, clean.get('NODE_PATH', '')) if x])

        launch = _build_launch(cmd_spec, tmp_dir, stage_env)
        apply_paths(test_files)
        fb = _run_stage(launch, tmp_dir, stage_env, timeout, secrets)
        g(['reset', '-q', '--hard', base_commit], where=tmp_dir)
        g(['clean', '-fdq'], where=tmp_dir)
        apply_paths(cand_paths)
        pa = _run_stage(launch, tmp_dir, stage_env, timeout, secrets)
        fb_kind = classify_fail_before_kind(fb['exit_code'], fb.get('excerpt', '')) if not fb['timed_out'] else None
        r_meta = dict(meta, cmd_shown=cmd_spec['display'], fb=fb, fb_kind=fb_kind, pa=pa)

        if fb['timed_out'] or pa['timed_out']:
            if is_strict:
                return blk('timeout', 'Counterfactual test phase timed out after %ds (--strict). Pass --timeout SEC to increase the limit.' % timeout, r_meta)
            return warn('timeout', '[gitbills guard] NOTICE: Counterfactual test phase timed out after %ds; skipping block (pass --timeout SEC to increase).' % timeout, r_meta)
        if ((pa['exit_code'] in (0, 5) and is_zero_tests_output(pa['excerpt'], pa['exit_code']))
                or (fb['exit_code'] == 0 and is_zero_tests_output(fb['excerpt'], fb['exit_code']))):
            return blk('no_tests_executed', 'Test runner exited 0 with 0 tests executed (collected 0 items / Ran 0 tests / tests 0). Ensure your test functions are discovered and executed.', r_meta)
        if pa['exit_code'] != 0:
            ex_tail = ('\n' + pa['excerpt']) if pa.get('excerpt') else ''
            return blk('fix_failed', 'Candidate tests fail (exit %d) -- fix the failing test before committing.%s' % (pa['exit_code'], ex_tail), r_meta)
        if fb['exit_code'] == 0 and pa['exit_code'] == 0:
            joined = ', '.join(test_files)
            if allow_refactor:
                return rep(True, 'refactor_allowed', 0, **dict(r_meta, message='[gitbills guard] ALLOWED (PASS -> PASS): %s passed before and after (GITBILLS_ALLOW_REFACTOR=1).' % joined))
            if (is_strict or is_bug_fix) and not stop_active:
                return blk(
                    'tautological_test',
                    'Counterfactual PASS -> PASS Tautology: Touched test(s) (%s) ALREADY PASS (exit 0) on unpatched base WITHOUT your code changes! Your test does not reproduce the bug. Tighten the test so it FAILS on unpatched HEAD first, then verify FAIL -> PASS -- or if this is an intentional behavior-preserving refactor, re-run with GITBILLS_ALLOW_REFACTOR=1.' % joined,
                    r_meta,
                )
            return warn(
                'pass_to_pass_warning',
                '[gitbills guard] NOTICE (PASS -> PASS): Touched test(s) (%s) passed on unpatched HEAD without your implementation changes. If this is a bug fix, your test does NOT reproduce the bug -- rewrite it to FAIL on HEAD first (or pass --strict). If this is a behavior-preserving refactor or coverage addition, continue (or set GITBILLS_ALLOW_REFACTOR=1).' % joined,
                r_meta,
            )
        total_ms = (fb.get('duration_ms') or 0) + (pa.get('duration_ms') or 0)
        if fb_kind == 'collection_or_symbol_missing':
            if (is_strict or is_bug_fix) and not allow_refactor and not stop_active:
                return blk(
                    'collection_or_symbol_missing',
                    'Fail-before exited %d via collection_or_symbol_missing (missing import, symbol, or collection error on unpatched HEAD) rather than a behavioral or assertion failure. Unqualified proven is refused for bug-fix patches without behavioral failure or mutation verification. Self-Heal Required: Exercise the existing buggy entrypoint so unpatched HEAD fails behaviorally (AssertionError / runtime bug), or if this intentionally introduces a new API/symbol, commit with feat:/refactor: intent or set GITBILLS_ALLOW_REFACTOR=1.' % fb['exit_code'],
                    r_meta,
                )
            return rep(True, 'proven_new_symbol', 0, **dict(
                r_meta,
                message='[gitbills guard] QUALIFIED (FAIL -> PASS, fail_before_kind=collection_or_symbol_missing): %s failed on base via missing symbol/collection (exit %d) -> passed with patch (exit 0) in %dms.' % (
                    ', '.join(test_files), fb['exit_code'], total_ms
                ),
            ))
        return rep(True, 'proven', 0, **dict(
            r_meta,
            message='[gitbills guard] PROVEN (FAIL -> PASS, fail_before_kind=%s): %s failed without fix (exit %d) -> passed with fix (exit 0) in %dms.' % (
                fb_kind, ', '.join(test_files), fb['exit_code'], total_ms
            ),
        ))
    finally:
        g(['worktree', 'remove', '--force', tmp_dir])
        _rm_tree(tmp_dir)
        g(['worktree', 'prune'])


runGuardCheck = run_guard_check


def format_guard_terminal(r: dict) -> str:
    if r['action'] == 'check':
        return r.get('message') or ('[gitbills guard] %s (exit %d)' % (r['verdict'], r['exit_code']))
    head = ('GitBills Guard status: %s (%s)' % ('installed' if r['installed'] else 'not_installed', GUARD_PROTOCOL)
            if r['action'] == 'status'
            else 'GitBills Guard (%s) - %s' % (
                ('%s DRY-RUN' % r['action'].upper()) if r.get('dry_run') else r['action'].upper(),
                GUARD_PROTOCOL,
            ))
    lines = [head, *('  [%s] %s' % (f['status'], f['path']) for f in r['files'])]
    if r.get('git_hook'):
        gh = r['git_hook']
        note = ' (unmanaged hook exists; pass --force to replace)' if gh['status'] == 'unmanaged_hook' else ''
        lines.append('  [%s] git hook %s (%s)%s' % (gh['status'], gh['hook'], display_text(gh['path'], 200), note))
    for h in r.get('git_hooks') or ():
        lines.append('  [%s] git hook %s (%s)' % (h['status'], h['hook'], display_text(h['path'], 200)))
    return '\n'.join(lines)


formatGuardTerminal = format_guard_terminal


def format_guard_markdown(r: dict) -> str:
    if r['action'] == 'check':
        def st(x):
            return ('exit %s' % ('timeout' if x.get('exit_code') is None else x['exit_code'])) if x else 'n/a'
        lines = [
            '### GitBills Guard Check (`%s`)' % GUARD_PROTOCOL,
            '',
            '- **Verdict:** `%s` (exit `%d`)' % (r['verdict'], r['exit_code']),
            '- **Counterfactual:** fail-before `%s` -> pass-after `%s`' % (st(r.get('fail_before')), st(r.get('pass_after'))),
        ]
        if r.get('fail_before_kind'):
            lines.append('- **Fail-before kind:** `%s`' % r['fail_before_kind'])
        if r.get('test_files'):
            lines.append('- **Test files:** ' + ', '.join('`%s`' % p for p in r['test_files']))
        if r.get('findings'):
            lines.append('')
            lines.extend('- `%s`: `%s` (%s)' % (f['path'], f['rule'], f['detail']) for f in r['findings'])
        return '\n'.join(lines)
    rows = ['| `%s` | `%s` |' % (f['path'], f['status']) for f in r['files']]
    if r.get('git_hook'):
        rows.append('| `git:%s` | `%s` |' % (r['git_hook']['hook'], r['git_hook']['status']))
    for h in r.get('git_hooks') or ():
        rows.append('| `git:%s` | `%s` |' % (h['hook'], h['status']))
    return '\n'.join(['### GitBills Guard - `%s` (`%s`)' % (r['action'], GUARD_PROTOCOL), '', '| Target | Status |', '|---|---|', *rows])


formatGuardMarkdown = format_guard_markdown
