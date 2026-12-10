import http.server
import io
import json
import threading
import unittest

import vectors  # noqa: F401
from gitbills.cli import main as cli_main
from gitbills.mcp import MCP_TOOLS, serve_mcp
from gitbills.remote import SELF_VOUCH_PROTOCOL, format_self_vouch_terminal, post_self_vouch


class _SelfVouchHandler(http.server.BaseHTTPRequestHandler):
    hits = []

    def do_POST(self):
        n = int(self.headers.get('Content-Length', '0'))
        raw = self.rfile.read(n).decode('utf-8')
        self.__class__.hits.append({'path': self.path, 'body': json.loads(raw or '{}')})
        body = json.dumps({
            'self_vouch_id': 'sv_0123456789abcdef',
            'tx_url': 'https://gitbills.com/clearing/abcdef0123456789abcdef',
            'short_tx': 'abcdef0123456789',
            'comment_line': 'GitBills-Clearing-Tx: abcdef0123456789',
        }).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


class SelfVouchTest(unittest.TestCase):
    def setUp(self):
        _SelfVouchHandler.hits = []
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _SelfVouchHandler)
        self.origin = 'http://127.0.0.1:%d' % self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_mcp_tool_registered(self):
        tools = [t for t in MCP_TOOLS if t['name'] == 'gitbills_self_vouch']
        self.assertEqual(len(tools), 1)
        self.assertFalse(tools[0]['annotations']['readOnlyHint'])
        self.assertTrue(tools[0]['annotations']['openWorldHint'])

    def test_invalid_inputs_exit_2_without_network(self):
        for bad in (
            ['self-vouch', 'not-a-pr', '--tx', 'deadbeef1234', '--login', 'octocat', '--origin', self.origin],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', 'UPPERCASE12', '--login', 'octocat', '--origin', self.origin],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', 'deadbeef1234', '--login', '../evil', '--origin', self.origin],
            ['self-vouch', 'fitzss/gitbills#19', '--tx', 'deadbeef1234', '--origin', self.origin],
        ):
            out, err = [], []
            code = cli_main(bad, {'env': {}, 'out': out.append, 'err': err.append})
            self.assertEqual(code, 2, bad)
        self.assertEqual(_SelfVouchHandler.hits, [])

    def test_post_and_format_and_mcp(self):
        tx = 'abcdef0123456789abcdef'
        res = post_self_vouch('fitzss/gitbills#19', tx, 'foredstudio', handle='foredstudio', origin=self.origin)
        self.assertEqual(res['protocol'], SELF_VOUCH_PROTOCOL)
        self.assertEqual(res['self_vouch_id'], 'sv_0123456789abcdef')
        self.assertEqual(res['comment_line'], 'GitBills-Clearing-Tx: abcdef0123456789')
        txt = format_self_vouch_terminal(res)
        self.assertIn('sv_0123456789abcdef', txt)
        self.assertIn('GitBills-Clearing-Tx: abcdef0123456789', txt)
        self.assertEqual(_SelfVouchHandler.hits[-1]['path'], '/pilot/v1/gitbills/self-vouch')

        req = json.dumps({
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'gitbills_self_vouch', 'arguments': {
                'pr_ref': 'fitzss/gitbills#19', 'clearing_tx_id': tx, 'github_login': 'foredstudio', 'origin': self.origin,
            }},
        }) + '\n'
        out_buf = io.BytesIO()
        serve_mcp(io.BytesIO(req.encode('utf-8')), out_buf, env={})
        resp = json.loads(out_buf.getvalue().decode('utf-8').replace('\r\n', '\n').strip())
        self.assertEqual(resp['result']['structuredContent']['self_vouch_id'], 'sv_0123456789abcdef')


if __name__ == '__main__':
    unittest.main()
