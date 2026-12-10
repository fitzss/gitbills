import io
import json
import unittest

import vectors  # noqa: F401
from gitbills.cli import main
from gitbills.mcp import MCP_TOOLS, serve_mcp
from gitbills.remote import SELF_VOUCH_PROTOCOL, format_self_vouch_terminal, post_self_vouch

SAMPLE_TX = 'abcdef0123456789abcdef0123456789'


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


class TestSelfVouch(unittest.TestCase):
    def test_mcp_tool_registered(self):
        tools = [t for t in MCP_TOOLS if t['name'] == 'gitbills_self_vouch']
        self.assertEqual(len(tools), 1)
        self.assertFalse(tools[0]['annotations']['readOnlyHint'])
        self.assertTrue(tools[0]['annotations']['openWorldHint'])
        self.assertEqual(tools[0]['inputSchema']['required'], ['pr_ref', 'clearing_tx_id', 'github_login'])

    def test_cli_terminal_and_json(self):
        seen = []

        def handle(req, timeout=8):
            seen.append((req.get_method(), req.full_url, json.loads(req.data.decode('utf-8'))))
            return FakeResponse(200, {
                'self_vouch_id': 'sv_0123456789abcdef',
                'short_tx': SAMPLE_TX[:16],
                'tx_url': f'https://gitbills.com/tx/{SAMPLE_TX}',
                'comment_line': f'GitBills-Clearing-Tx: {SAMPLE_TX[:16]}',
                'status': 'verified',
            })

        opener = FakeOpener(handle)
        out_t, err_t = [], []
        code = main(['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', 'octocat', '--handle', 'octo-agent'],
                    out=out_t.append, err=err_t.append, env={}, opener=opener)
        self.assertEqual(code, 0, err_t)
        joined = '\n'.join(out_t)
        self.assertIn('Self-vouch ID: sv_0123456789abcdef', joined)
        self.assertIn(f'GitBills-Clearing-Tx: {SAMPLE_TX[:16]}', joined)

        out_j, err_j = [], []
        code_j = main(['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', 'octocat', '--json'],
                      out=out_j.append, err=err_j.append, env={}, opener=opener)
        self.assertEqual(code_j, 0, err_j)
        data = json.loads('\n'.join(out_j))
        self.assertEqual(data['protocol'], SELF_VOUCH_PROTOCOL)
        self.assertEqual(data['self_vouch_id'], 'sv_0123456789abcdef')
        self.assertEqual(seen[0][0], 'POST')
        self.assertEqual(seen[0][1], 'https://gitbills.com/pilot/v1/gitbills/self-vouch')
        self.assertEqual(seen[0][2]['handle'], 'octo-agent')

    def test_invalid_inputs_rejected_cli_and_mcp(self):
        def no_net(req, timeout=8):
            raise AssertionError('network should not be called')

        opener = FakeOpener(no_net)
        for argv in [
            ['self-vouch', 'bad-pr', '--tx', SAMPLE_TX, '--login', 'octocat'],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', 'short12', '--login', 'octocat'],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', 'ABCDEF0123456789', '--login', 'octocat'],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', '../etc/passwd'],
            ['self-vouch', 'fitzss/gitbills#19', '--login', 'octocat'],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX],
        ]:
            out, err = [], []
            code = main(argv, out=out.append, err=err.append, env={}, opener=opener)
            self.assertEqual(code, 2, f'Expected exit 2 for {argv!r}')
            self.assertEqual(out, [])
            self.assertTrue(len(err) > 0)

        inp = io.BytesIO((
            json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'gitbills_self_vouch', 'arguments': {'pr_ref': 'fitzss/gitbills#19', 'clearing_tx_id': '1234', 'github_login': 'octocat'}}}) + '\n'
            + json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'gitbills_self_vouch', 'arguments': {'pr_ref': 'fitzss/gitbills#19', 'clearing_tx_id': SAMPLE_TX, 'github_login': 'bad/login'}}}) + '\n'
        ).encode('utf-8'))
        out = io.BytesIO()
        serve_mcp(inp=inp, out=out, env={}, opener=opener)
        lines = [json.loads(l) for l in out.getvalue().decode('utf-8').splitlines() if l.strip()]
        self.assertTrue(lines[0]['result']['isError'])
        self.assertTrue(lines[1]['result']['isError'])

    def test_fallback_fields_and_formatter(self):
        def handle(req, timeout=8):
            self.assertEqual(req.get_method(), 'POST')
            self.assertEqual(req.full_url, 'https://gitbills.com/pilot/v1/gitbills/self-vouch')
            return FakeResponse(201, {'id': 'sv_fallback'})

        v = post_self_vouch('fitzss/gitbills#19', 'deadbeef01234567', '@octocat', origin='https://gitbills.com', opener=FakeOpener(handle))
        self.assertEqual(v['self_vouch_id'], 'sv_fallback')
        self.assertEqual(v['tx_url'], 'https://gitbills.com/tx/deadbeef01234567')
        self.assertEqual(v['comment_line'], 'GitBills-Clearing-Tx: deadbeef01234567')
        self.assertIn('GitBills-Clearing-Tx: deadbeef01234567', format_self_vouch_terminal(v))


if __name__ == '__main__':
    unittest.main()
