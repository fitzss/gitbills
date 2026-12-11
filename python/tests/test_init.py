"""Tests for lean default gitbills init CLI and gitbills_init 26th stdio MCP tool."""
import json
import os
import tempfile
import unittest

from gitbills.cli import main
from gitbills.init_repo import (
    INIT_DEFAULT_ACTION_LABEL,
    INIT_DEFAULT_ACTION_SHA,
    INIT_PROTOCOL,
    build_init_files,
    format_init_markdown,
    format_init_terminal,
    init_repository,
)
from gitbills.mcp import MCP_TOOLS, handle_mcp_message
from gitbills.text import GitBillsError
from gitbills.version import VERSION


class TestInitRepo(unittest.TestCase):
    def test_lean_default_and_optional_flags(self):
        self.assertEqual(INIT_DEFAULT_ACTION_SHA, '98372767e7d187420b70f8f8aafcf1b9fb5c53bb')
        self.assertEqual(INIT_DEFAULT_ACTION_LABEL, 'v0.17.0')

        self.assertEqual(
            [f['path'] for f in build_init_files(repo='acme/demo')],
            ['.github/workflows/anti-tautology.yml'],
        )
        self.assertEqual(
            [f['path'] for f in build_init_files(repo='acme/demo', mcp=True)],
            ['.github/workflows/anti-tautology.yml', '.mcp.json', '.vscode/mcp.json'],
        )
        self.assertEqual(
            [f['path'] for f in build_init_files(repo='acme/demo', agents_md=True)],
            ['.github/workflows/anti-tautology.yml', 'AGENTS.md'],
        )
        self.assertEqual(
            [f['path'] for f in build_init_files(repo='acme/demo', pr_template=True)],
            ['.github/PULL_REQUEST_TEMPLATE.md', '.github/workflows/anti-tautology.yml'],
        )
        all_specs = build_init_files(repo='acme/demo', all=True)
        self.assertEqual(
            [f['path'] for f in all_specs],
            [
                '.github/PULL_REQUEST_TEMPLATE.md',
                '.github/workflows/anti-tautology.yml',
                '.mcp.json',
                '.vscode/mcp.json',
                'AGENTS.md',
            ],
        )
        for spec in all_specs:
            self.assertNotIn('GitBills-Clearing-Tx', spec['content'])
            self.assertNotIn('self-vouch', spec['content'])

    def test_dry_run_write_skip_force_and_private_guard(self):
        with tempfile.TemporaryDirectory(prefix='gb-py-init-') as tmp:
            os.makedirs(os.path.join(tmp, '.git'), exist_ok=True)
            with open(os.path.join(tmp, '.git', 'config'), 'w', encoding='utf-8') as f:
                f.write('[remote "origin"]\n\turl = git@github.com:acme/demo.git\n')

            dry = init_repository(cwd=tmp, write=False)
            self.assertEqual(dry['protocol'], INIT_PROTOCOL)
            self.assertEqual(dry['version'], VERSION)
            self.assertEqual(dry['repo'], 'acme/demo')
            self.assertEqual([item['path'] for item in dry['files']], ['.github/workflows/anti-tautology.yml'])
            self.assertTrue(all(item['status'] == 'would_create' for item in dry['files']))
            self.assertFalse(os.path.exists(os.path.join(tmp, '.github', 'workflows', 'anti-tautology.yml')))

            written = init_repository(cwd=tmp, write=True)
            self.assertEqual([item['path'] for item in written['files']], ['.github/workflows/anti-tautology.yml'])
            self.assertTrue(all(item['status'] == 'created' for item in written['files']))
            self.assertFalse(os.path.exists(os.path.join(tmp, '.mcp.json')))
            self.assertIn('README Shield:', format_init_terminal(written))
            self.assertIn('### GitBills Repository Bootstrap', format_init_markdown(written))

            skipped = init_repository(cwd=tmp, write=True, force=False)
            self.assertTrue(all(item['status'] == 'exists_skipped' for item in skipped['files']))

            written_all = init_repository(cwd=tmp, write=True, all=True)
            self.assertEqual(len(written_all['files']), 5)
            self.assertTrue(os.path.exists(os.path.join(tmp, '.mcp.json')))
            self.assertTrue(os.path.exists(os.path.join(tmp, 'AGENTS.md')))

            forced = init_repository(cwd=tmp, write=True, force=True, all=True, publish_proof=True)
            self.assertTrue(all(item['status'] == 'overwritten' for item in forced['files']))

            with self.assertRaises(GitBillsError) as ctx:
                init_repository(cwd=tmp, private_repo=True, publish_proof=True)
            self.assertEqual(ctx.exception.code, 'private_publish_forbidden')

    def test_cli_and_mcp_tool_registration(self):
        names = [t['name'] for t in MCP_TOOLS]
        self.assertIn('gitbills_init', names)
        self.assertEqual(len(MCP_TOOLS), 27)
        with tempfile.TemporaryDirectory(prefix='gb-py-init-cli-') as tmp:
            out = []
            rc = main(['init', '--repo', 'octo/app', '--cwd', tmp, '--dry-run', '--json'], out=out.append, err=lambda s: None)
            self.assertEqual(rc, 0)
            parsed = json.loads('\n'.join(out))
            self.assertEqual(parsed['repo'], 'octo/app')
            self.assertFalse(parsed['write'])
            self.assertEqual([f['path'] for f in parsed['files']], ['.github/workflows/anti-tautology.yml'])

            out_mcp_flag = []
            rc2 = main(['init', '--repo', 'octo/app', '--cwd', tmp, '--mcp', '--dry-run', '--json'], out=out_mcp_flag.append, err=lambda s: None)
            self.assertEqual(rc2, 0)
            self.assertEqual(
                [f['path'] for f in json.loads('\n'.join(out_mcp_flag))['files']],
                ['.github/workflows/anti-tautology.yml', '.mcp.json', '.vscode/mcp.json'],
            )

            res = handle_mcp_message(
                {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'gitbills_init', 'arguments': {'cwd': tmp, 'repo': 'octo/app', 'write': True}}},
                {},
            )
            sc = res['result']['structuredContent']
            self.assertTrue(sc['write'])
            self.assertEqual([f['path'] for f in sc['files']], ['.github/workflows/anti-tautology.yml'])
            self.assertTrue(os.path.exists(os.path.join(tmp, '.github', 'workflows', 'anti-tautology.yml')))
            self.assertFalse(os.path.exists(os.path.join(tmp, '.mcp.json')))

            res_all = handle_mcp_message(
                {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'gitbills_init', 'arguments': {'cwd': tmp, 'repo': 'octo/app', 'all': True, 'write': True}}},
                {},
            )
            self.assertEqual(len(res_all['result']['structuredContent']['files']), 5)
            self.assertTrue(os.path.exists(os.path.join(tmp, '.mcp.json')))


if __name__ == '__main__':
    unittest.main()
