import http.server
import json
import os
import socketserver
import threading
import unittest

from gitbills.cli import main
from gitbills.mcp import MCP_TOOLS, handle_mcp_message
from gitbills.remote import (
    SUBMIT_WORK_PROTOCOL,
    clean_work_bill_id,
    clean_work_observation_id,
    clean_work_pr_ref,
    clean_work_summary,
    format_submitted_work_markdown,
    format_submitted_work_terminal,
    submit_work,
)
from gitbills.text import GitBillsError

SHA40 = '4def1bb218df68790e2ca4bec5605498bb6d51c0'


class _MockHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_POST(self):
        length = int(self.headers.get('Content-Length', '0'))
        raw = self.rfile.read(length).decode('utf-8') if length else '{}'
        body = json.loads(raw)
        if body.get('summary') == 'redirect':
            self.send_response(302)
            self.send_header('Location', 'https://evil.example/steal')
            self.end_headers()
            return
        if body.get('summary') == 'not_found':
            self.send_response(404)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"ok":false,"error":"not_found"}')
            return
        if body.get('summary') == 'conflict':
            self.send_response(409)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"ok":false,"error":"conflict"}')
            return
        is_proven = bool(body.get('observation_id'))
        status_code = 200 if is_proven else 201
        obs = body.get('observation_id')
        status = 'proven' if is_proven else 'proof_pending'
        md = (
            '[![GitBills Verified Proof](https://gitbills.com/badge/pr/pallets/flask/42.svg)](https://gitbills.com/tx/%s)\n'
            'Author Credibility Passport: [@foredstudio on GitBills](https://gitbills.com/foredstudio)' % obs
            if is_proven else
            '[![GitBills Verified Proof](https://gitbills.com/badge/pr/pallets/flask/42.svg)](https://gitbills.com/work)\n'
            'Author Credibility Passport: [@foredstudio on GitBills](https://gitbills.com/foredstudio)'
        )
        payload = {
            'ok': True,
            'upgraded': is_proven,
            'claim': {
                'protocol': SUBMIT_WORK_PROTOCOL,
                'claim_id': 'gbwc_7ef7226332fd70a7',
                'bill_id': body.get('bill_id') or 'gbw_e41c60bf4bc93e4a',
                'issue_url': body.get('issue_url') or 'https://github.com/pallets/flask/issues/10',
                'pr_repo': 'pallets/flask',
                'pr_number': 42,
                'pr_ref': 'pallets/flask#42',
                'pr_url': body['pr_url'],
                'commit_sha': body.get('commit_sha'),
                'contributor_login': body['contributor_login'],
                'status': status,
                'verified_by_bwrap': is_proven,
                'observation_id': obs,
                'proof_url': ('https://gitbills.com/tx/%s' % obs) if obs else 'https://gitbills.com/work',
                'passport_url': 'https://gitbills.com/foredstudio',
                'badge_svg_url': 'https://gitbills.com/badge/contributor/foredstudio.svg',
                'upstream_pr_markdown': md,
                'summary': body.get('summary'),
            },
        }
        data = json.dumps(payload).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class SubmitWorkTests(unittest.TestCase):
    def test_offline_validators_and_cli_exit_2_zero_network(self):
        self.assertEqual(
            clean_work_pr_ref('pallets/flask#42'),
            ('https://github.com/pallets/flask/pull/42', 'pallets/flask#42', 'pallets/flask', 42),
        )
        self.assertEqual(clean_work_bill_id('gbw_e41c60bf4bc93e4a'), 'gbw_e41c60bf4bc93e4a')
        self.assertEqual(clean_work_observation_id('gbo_aecb1bebf7ef041b'), 'gbo_aecb1bebf7ef041b')
        self.assertEqual(clean_work_summary('Done.'), 'Done.')

        def no_opener(*args, **kwargs):
            raise AssertionError('network must not be called')

        for kw in [
            {'pr_url': 'https://gitlab.com/a/b/pull/1', 'login': 'alice'},
            {'pr_url': 'owner/repo#1', 'login': 'bad login'},
            {'pr_url': 'owner/repo#1', 'login': 'alice', 'bill_id': 'gbw_NOTHEX'},
            {'pr_url': 'owner/repo#1', 'login': 'alice', 'observation_id': 'bad_12345678'},
            {'pr_url': 'owner/repo#1', 'login': 'alice', 'commit_sha': '1234'},
        ]:
            with self.assertRaises(GitBillsError):
                submit_work(opener=no_opener, **kw)

        for bad_args in [
            ['submit-work', '--pr', 'bad', '--login', 'alice'],
            ['submit-work', '--pr', 'owner/repo#1', '--login', 'alice', '--bill-id', 'bad'],
            ['submit-work', '--pr', 'owner/repo#1', '--login', 'alice', '--json', '--markdown'],
        ]:
            out = []
            err = []
            code = main(bad_args, out=out.append, err=err.append, opener=no_opener)
            self.assertEqual(code, 2)

    def test_mocked_http_201_200_404_409_redirect_and_mcp(self):
        server = socketserver.TCPServer(('127.0.0.1', 0), _MockHandler)
        port = server.server_address[1]
        origin = 'http://127.0.0.1:%d' % port
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            pending = submit_work('pallets/flask#42', 'foredstudio', bill_id='gbw_e41c60bf4bc93e4a', commit_sha=SHA40, origin=origin)
            self.assertEqual(pending['protocol'], SUBMIT_WORK_PROTOCOL)
            self.assertEqual(pending['status'], 'proof_pending')
            self.assertFalse(pending['upgraded'])
            self.assertIn('pallets/flask#42 (proof_pending)', format_submitted_work_terminal(pending))

            proven = submit_work('https://github.com/pallets/flask/pull/42', 'foredstudio', observation_id='gbo_aecb1bebf7ef041b', origin=origin)
            self.assertEqual(proven['status'], 'proven')
            self.assertTrue(proven['upgraded'])
            self.assertIn('gbo_aecb1bebf7ef041b', format_submitted_work_markdown(proven))

            for err_sum in ('not_found', 'conflict', 'redirect'):
                with self.assertRaises(GitBillsError):
                    submit_work('pallets/flask#42', 'foredstudio', summary=err_sum, origin=origin)

            out = []
            code = main(['submit-work', '--pr', 'pallets/flask#42', '--login', 'foredstudio', '--obs', 'gbo_aecb1bebf7ef041b', '--origin', origin, '--markdown'], out=out.append)
            self.assertEqual(code, 0)
            self.assertIn('Author Credibility Passport', '\n'.join(out))

            self.assertEqual(len(MCP_TOOLS), 27)
            mcp_res = handle_mcp_message({
                'jsonrpc': '2.0',
                'id': 25,
                'method': 'tools/call',
                'params': {
                    'name': 'gitbills_submit_work_proof',
                    'arguments': {
                        'pr_url': 'pallets/flask#42',
                        'contributor_login': 'foredstudio',
                        'observation_id': 'gbo_aecb1bebf7ef041b',
                        'origin': origin,
                    },
                },
            }, env=dict(os.environ, GITBILLS_ORIGIN=origin))
            self.assertEqual(mcp_res['result']['structuredContent']['status'], 'proven')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
