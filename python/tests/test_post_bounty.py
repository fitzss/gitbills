import http.server
import json
import threading
import unittest

from gitbills.cli import main
from gitbills import (
    GitBillsError,
    MCP_TOOLS,
    POST_BOUNTY_ECOSYSTEMS,
    POST_BOUNTY_PROTOCOL,
    clean_bounty_cmd,
    clean_bounty_credits,
    clean_bounty_ecosystem,
    clean_issue_url,
    format_posted_bounty_terminal,
    handle_mcp_message,
    post_bounty,
)


class _MockWorkHandler(http.server.BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        length = int(self.headers.get('Content-Length', '0'))
        raw = self.rfile.read(length).decode('utf-8')
        payload = json.loads(raw)
        self.__class__.received.append((self.path, payload))
        num = payload.get('issue_number')
        if num == 403:
            body = json.dumps({'error': 'forbidden'}).encode('utf-8')
            self.send_response(403)
        elif num == 409:
            body = json.dumps({'error': 'conflict'}).encode('utf-8')
            self.send_response(409)
        else:
            status = 200 if num == 200 else 201
            body = json.dumps({
                'bill_id': 'wb_issue_%d' % num,
                'status': 'created' if status == 201 else 'registered',
                'credits': payload.get('credits', 5),
                'ecosystem': payload.get('ecosystem'),
                'cmd': payload.get('cmd'),
                'work_url': 'https://gitbills.com/work/wb_issue_%d' % num,
                'already_exists': status == 200,
            }).encode('utf-8')
            self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


class PostBountyTests(unittest.TestCase):
    def test_mcp_tool_registered(self):
        self.assertEqual(len(MCP_TOOLS), 26)
        tools = [t for t in MCP_TOOLS if t['name'] == 'gitbills_post_bounty']
        self.assertEqual(len(tools), 1)
        t = tools[0]
        self.assertFalse(t['annotations']['readOnlyHint'])
        self.assertTrue(t['annotations']['openWorldHint'])
        self.assertFalse(t['annotations']['destructiveHint'])
        self.assertEqual(t['inputSchema']['required'], ['issue_url'])

    def test_offline_validation(self):
        for bad_url in [
            'https://github.com/fitzss/gitbills/pull/33',
            'http://github.com/fitzss/gitbills/issues/33',
            'https://gitlab.com/fitzss/gitbills/issues/33',
            'https://github.com/fitzss/gitbills/issues/0',
            'https://github.com/fitzss/gitbills/issues/33?x=1',
            'fitzss/gitbills#33',
        ]:
            with self.assertRaises(GitBillsError) as cm:
                clean_issue_url(bad_url)
            self.assertEqual(cm.exception.code, 'invalid_field')

        for bad_cr in [0, -1, 10001, 1.5, 'abc', True, False]:
            with self.assertRaises(GitBillsError) as cm:
                clean_bounty_credits(bad_cr)
            self.assertEqual(cm.exception.code, 'invalid_field')
        self.assertEqual(clean_bounty_credits(None), 5)
        self.assertEqual(clean_bounty_credits('10'), 10)

        for eco in POST_BOUNTY_ECOSYSTEMS:
            self.assertEqual(clean_bounty_ecosystem(eco), eco)
        with self.assertRaises(GitBillsError):
            clean_bounty_ecosystem('fortran')
        with self.assertRaises(GitBillsError):
            clean_bounty_cmd('   ')
        with self.assertRaises(GitBillsError):
            clean_bounty_cmd('echo hi\nrm -rf /')

        out, err = [], []
        code = main(['post-bounty', 'https://github.com/fitzss/gitbills/pull/33'],
                    out=out.append, err=err.append)
        self.assertEqual(code, 2)

    def test_http_201_200_403_409_cli_and_mcp(self):
        _MockWorkHandler.received = []
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _MockWorkHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        origin = 'http://127.0.0.1:%d' % srv.server_address[1]
        try:
            url33 = 'https://github.com/fitzss/gitbills/issues/33'
            res = post_bounty(url33, credits=5, cmd='npm test', ecosystem='js+python', handle='foredstudio', origin=origin)
            self.assertEqual(res['protocol'], POST_BOUNTY_PROTOCOL)
            self.assertEqual(res['status'], 'created')
            self.assertEqual(res['bill_id'], 'wb_issue_33')
            self.assertFalse(res['already_exists'])
            self.assertIn('GitBills work bill: fitzss/gitbills#33 (5 credits, created)', format_posted_bounty_terminal(res))

            res200 = post_bounty('https://github.com/fitzss/gitbills/issues/200', origin=origin)
            self.assertTrue(res200['already_exists'])

            with self.assertRaises(GitBillsError) as cm403:
                post_bounty('https://github.com/fitzss/gitbills/issues/403', origin=origin)
            self.assertEqual(cm403.exception.code, 'rate_limited')

            with self.assertRaises(GitBillsError) as cm409:
                post_bounty('https://github.com/fitzss/gitbills/issues/409', origin=origin)
            self.assertEqual(cm409.exception.code, 'http_error')

            out, err = [], []
            rc = main(['post-bounty', url33, '--credits', '5', '--ecosystem', 'python', '--origin', origin, '--json'],
                      out=out.append, err=err.append)
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads('\n'.join(out))['bill_id'], 'wb_issue_33')

            mcp_res = handle_mcp_message({
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'tools/call',
                'params': {'name': 'gitbills_post_bounty', 'arguments': {'issue_url': url33, 'credits': 5, 'origin': origin}},
            })
            self.assertFalse(mcp_res['result'].get('isError', False))
            self.assertEqual(mcp_res['result']['structuredContent']['bill_id'], 'wb_issue_33')
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
