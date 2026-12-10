import io
import json
import unittest

import vectors  # noqa: F401
from gitbills.cli import main
from gitbills.mcp import MCP_TOOLS, serve_mcp
from gitbills.remote import WORK_PROTOCOL, fetch_work, format_work_markdown, format_work_terminal


class FakeResponse:
    def __init__(self, status, data):
        self.status = status
        self._body = json.dumps(data).encode('utf-8')

    def read(self, n=-1):
        if n is None or n < 0:
            b, self._body = self._body, b''
            return b
        b, self._body = self._body[:n], self._body[n:]
        return b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, fn):
        self._fn = fn

    def open(self, req, timeout=8):
        return self._fn(req, timeout)


class TestWork(unittest.TestCase):
    def test_mcp_tool_registered_readonly(self):
        tools = [t for t in MCP_TOOLS if t['name'] == 'gitbills_list_bounties']
        self.assertEqual(len(tools), 1)
        self.assertTrue(tools[0]['annotations']['readOnlyHint'])
        self.assertEqual(tools[0]['inputSchema']['properties']['limit']['minimum'], 1)
        self.assertEqual(tools[0]['inputSchema']['properties']['limit']['maximum'], 100)

    def test_cli_json_markdown_terminal(self):
        payload = {
            'items': [
                {
                    'repo': 'fitzss/gitbills',
                    'number': 20,
                    'title': 'Add gitbills work CLI & gitbills_list_bounties stdio MCP tool',
                    'reward': '5 Credits',
                    'ecosystem': 'Node/Python',
                    'url': 'https://github.com/fitzss/gitbills/issues/20',
                },
            ],
        }
        seen = []

        def handle(req, timeout=8):
            seen.append(req.full_url)
            return FakeResponse(200, payload)

        opener = FakeOpener(handle)
        for flags, check in [
            (['--repo', 'fitzss/gitbills', '--limit', '10', '--json'],
             lambda s: json.loads(s)['protocol'] == WORK_PROTOCOL and json.loads(s)['count'] == 1),
            (['--repo', 'fitzss/gitbills', '--limit', '10', '--markdown'],
             lambda s: '| Bill | Reward | Ecosystem | Title |' in s and '[fitzss/gitbills#20]' in s),
            (['--repo', 'fitzss/gitbills', '--limit', '10'],
             lambda s: 'GitBills work (1 open bill for fitzss/gitbills)' in s and '5 Credits' in s),
        ]:
            out, err = [], []
            code = main(['work'] + flags, out=out.append, err=err.append, env={}, opener=opener)
            self.assertEqual(code, 0, err)
            self.assertTrue(check('\n'.join(out)), out)
        self.assertEqual(seen[0], 'https://gitbills.com/work.json?repo=fitzss%2Fgitbills&limit=10')

    def test_invalid_inputs_rejected_cli_and_mcp(self):
        def no_net(req, timeout=8):
            raise AssertionError('network should not be called')

        opener = FakeOpener(no_net)
        for argv in [
            ['work', '--repo', '../etc/passwd'],
            ['work', '--repo', 'invalid'],
            ['work', '--limit', '0'],
            ['work', '--limit', '101'],
            ['work', '--limit', 'abc'],
            ['work', 'extra'],
        ]:
            out, err = [], []
            code = main(argv, out=out.append, err=err.append, env={}, opener=opener)
            self.assertEqual(code, 2, f'Expected exit 2 for {argv!r}')
            self.assertEqual(out, [])
            self.assertTrue(len(err) > 0)

        inp = io.BytesIO((
            json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'gitbills_list_bounties', 'arguments': {'repo': '../evil'}}}) + '\n'
            + json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'gitbills_list_bounties', 'arguments': {'limit': 0}}}) + '\n'
        ).encode('utf-8'))
        out = io.BytesIO()
        serve_mcp(inp=inp, out=out, env={}, opener=opener)
        lines = [json.loads(l) for l in out.getvalue().decode('utf-8').splitlines() if l.strip()]
        self.assertTrue(lines[0]['result']['isError'])
        self.assertTrue(lines[1]['result']['isError'])

    def test_empty_work_board_formatters(self):
        def handle(req, timeout=8):
            self.assertEqual(req.full_url, 'https://gitbills.com/work.json?limit=5')
            return FakeResponse(200, {'bounties': []})

        w = fetch_work(limit=5, origin='https://gitbills.com', opener=FakeOpener(handle))
        self.assertEqual(w['protocol'], WORK_PROTOCOL)
        self.assertEqual(w['count'], 0)
        self.assertIn('No open bills found.', format_work_terminal(w))
        self.assertEqual(format_work_markdown(w), 'No open GitBills work bills found.')


if __name__ == '__main__':
    unittest.main()
