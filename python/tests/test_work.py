import http.server
import json
import threading
import unittest

import vectors  # noqa: F401
from gitbills.cli import main as cli_main
from gitbills.mcp import MCP_TOOLS, serve_mcp
from gitbills.remote import WORK_PROTOCOL, fetch_work, format_work_markdown, format_work_terminal


class _WorkHandler(http.server.BaseHTTPRequestHandler):
    hits = []
    payload = {
        'items': [
            {'repo': 'fitzss/gitbills', 'number': 20, 'reward': '5 Credits', 'ecosystem': 'GitBills',
             'title': 'Add work CLI', 'url': 'https://github.com/fitzss/gitbills/issues/20'},
            {'repo': 'fitzss/gitbills', 'number': 21, 'credits': 5, 'platform': 'GitBills',
             'title': 'Add Rust prove', 'html_url': 'https://github.com/fitzss/gitbills/issues/21'},
        ]
    }

    def do_GET(self):
        self.__class__.hits.append(self.path)
        body = json.dumps(self.__class__.payload).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


class WorkTest(unittest.TestCase):
    def setUp(self):
        _WorkHandler.hits = []
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _WorkHandler)
        self.port = self.srv.server_address[1]
        self.origin = 'http://127.0.0.1:%d' % self.port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_mcp_tool_registered(self):
        tools = [t for t in MCP_TOOLS if t['name'] == 'gitbills_list_bounties']
        self.assertEqual(len(tools), 1)
        self.assertTrue(tools[0]['annotations']['readOnlyHint'])

    def test_invalid_inputs_exit_2_without_network(self):
        for bad in (
            ['work', '--repo', '../bad', '--origin', self.origin],
            ['work', '--limit', '0', '--origin', self.origin],
            ['work', '--limit', '101', '--origin', self.origin],
            ['work', '--limit', 'nope', '--origin', self.origin],
            ['work', '--json', '--markdown', '--origin', self.origin],
        ):
            out, err = [], []
            code = cli_main(bad, {'env': {}, 'out': out.append, 'err': err.append})
            self.assertEqual(code, 2, bad)
        self.assertEqual(_WorkHandler.hits, [])

    def test_fetch_and_format_and_mcp(self):
        res = fetch_work(repo='fitzss/gitbills', limit=1, origin=self.origin)
        self.assertEqual(res['protocol'], WORK_PROTOCOL)
        self.assertEqual(res['count'], 1)
        self.assertIn('fitzss/gitbills#20', format_work_terminal(res))
        self.assertIn('| fitzss/gitbills#20 |', format_work_markdown(res))
        self.assertEqual(_WorkHandler.hits[-1], '/work.json?repo=fitzss%2Fgitbills&limit=1')

        req = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                          'params': {'name': 'gitbills_list_bounties', 'arguments': {'origin': self.origin, 'limit': 2}}}) + '\n'
        import io
        out_buf = io.BytesIO()
        serve_mcp(io.BytesIO(req.encode('utf-8')), out_buf, env={})
        resp = json.loads(out_buf.getvalue().decode('utf-8').replace('\r\n', '\n').strip())
        self.assertEqual(resp['result']['structuredContent']['count'], 2)


if __name__ == '__main__':
    unittest.main()
