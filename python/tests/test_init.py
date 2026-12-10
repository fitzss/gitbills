"""Wave 118 tests for gitbills init CLI and gitbills_init 26th stdio MCP tool."""
import json
import os
import tempfile
import unittest

from gitbills.cli import main
from gitbills.init_repo import (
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
    def test_dry_run_write_skip_force_and_private_guard(self):
        with tempfile.TemporaryDirectory(prefix='gb-py-init-') as tmp:
            os.makedirs(os.path.join(tmp, '.git'), exist_ok=True)
            with open(os.path.join(tmp, '.git', 'config'), 'w', encoding='utf-8') as f:
                f.write('[remote "origin"]\n\turl = git@github.com:acme/demo.git\n')

            dry = init_repository(cwd=tmp, write=False)
            self.assertEqual(dry['protocol'], INIT_PROTOCOL)
            self.assertEqual(dry['version'], VERSION)
            self.assertEqual(dry['repo'], 'acme/demo')
            self.assertEqual(len(dry['files']), 5)
            self.assertTrue(all(item['status'] == 'would_create' for item in dry['files']))
            self.assertFalse(os.path.exists(os.path.join(tmp, '.mcp.json')))

            written = init_repository(cwd=tmp, write=True)
            self.assertTrue(all(item['status'] == 'created' for item in written['files']))
            self.assertIn('README Shield:', format_init_terminal(written))
            self.assertIn('### GitBills Repository Bootstrap', format_init_markdown(written))

            skipped = init_repository(cwd=tmp, write=True, force=False)
            self.assertTrue(all(item['status'] == 'exists_skipped' for item in skipped['files']))

            forced = init_repository(cwd=tmp, write=True, force=True, publish_proof=True)
            self.assertTrue(all(item['status'] == 'overwritten' for item in forced['files']))

            with self.assertRaises(GitBillsError) as ctx:
                init_repository(cwd=tmp, private_repo=True, publish_proof=True)
            self.assertEqual(ctx.exception.code, 'private_publish_forbidden')

    def test_cli_and_mcp_tool_registration(self):
        names = [t['name'] for t in MCP_TOOLS]
        self.assertIn('gitbills_init', names)
        self.assertEqual(len(MCP_TOOLS), 26)
        with tempfile.TemporaryDirectory(prefix='gb-py-init-cli-') as tmp:
            out = []
            rc = main(['init', '--repo', 'octo/app', '--cwd', tmp, '--dry-run', '--json'], out=out.append, err=lambda s: None)
            self.assertEqual(rc, 0)
            parsed = json.loads('\n'.join(out))
            self.assertEqual(parsed['repo'], 'octo/app')
            self.assertFalse(parsed['write'])

            res = handle_mcp_message(
                {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'gitbills_init', 'arguments': {'cwd': tmp, 'repo': 'octo/app', 'write': True}}},
                {},
            )
            sc = res['result']['structuredContent']
            self.assertTrue(sc['write'])
            self.assertTrue(os.path.exists(os.path.join(tmp, '.github', 'workflows', 'anti-tautology.yml')))
            self.assertEqual(len(build_init_files(repo='octo/app')), 5)


if __name__ == '__main__':
    unittest.main()
