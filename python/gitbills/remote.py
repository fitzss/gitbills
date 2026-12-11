"""The online commands (src/remote.js): bounded JSON requests to gitbills.com and the GitHub API, and their views.

Redirects are refused, every request has one total deadline (a watchdog shuts its connection, since urllib's timeout
only bounds each read), every answer is read up to a byte cap, and nothing from the network is echoed without being
checked or shown as display text.
"""
from __future__ import annotations

import base64
import http.client
import json
import math
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from .preflight import DEFAULT_ORIGIN, clean_origin
from .text import GitBillsError, decode_utf8, display_text, fail, has_lone_surrogate, js_num, js_trim, md_code, sha256_hex
from .version import VERSION
from .vouch import clean_login, clean_repo, parse_pr_ref, vouch_command, clean_sha

DEFAULT_GITHUB_API = 'https://api.github.com'
USER_AGENT = 'gitbills-cli/%s' % VERSION
TIMEOUT_S = 8
_MAX_JSON_BYTES = 2_097_152
_A = re.ASCII
_SHA_RE = re.compile(r'^[0-9a-f]{40}\Z', _A)
_LOGIN_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}(?:\[bot\])?\Z', _A)
_API_RE = re.compile(r'^https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~/-]*)?\Z'
                     r'|^http://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~/-]*)?\Z', _A)


def clean_api_base(value, fallback: str = DEFAULT_GITHUB_API) -> str:
    s = re.sub(r'/+\Z', '', value.strip()) if isinstance(value, str) else ''
    return s if s and _API_RE.search(s) else fallback


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise GitBillsError('network_error', 'Could not reach %s (redirects are refused).' % urlsplit(req.full_url).netloc)


def _shut(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _Watch:
    """One request's total deadline: when it passes, every connection the request opened is shut."""

    def __init__(self, seconds):
        self.socks, self.fired, self._lock = [], False, threading.Lock()
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def add(self, sock):
        with self._lock:
            self.socks.append(sock)
            fired = self.fired
        if fired:
            _shut(sock)

    def _fire(self):
        with self._lock:
            self.fired = True
            socks = list(self.socks)
        for s in socks:
            _shut(s)

    def cancel(self):
        self._timer.cancel()


def _opener(watch):
    """urllib with redirects refused and every socket it connects handed to the watch."""
    class Conn(http.client.HTTPConnection):
        def connect(self):
            super().connect()
            watch.add(self.sock)

    class SecureConn(http.client.HTTPSConnection):
        def connect(self):
            super().connect()
            watch.add(self.sock)

    class Plain(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(Conn, req)

    class Secure(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(SecureConn, req, context=self._context)

    return urllib.request.build_opener(_NoRedirect, Plain, Secure)


def request_json(url, method='GET', body=None, headers=None, timeout_s=TIMEOUT_S, max_bytes=_MAX_JSON_BYTES, opener=None):
    """One bounded request: {'status', 'json', 'text'}. Raises GitBillsError (timeout, network_error, response_too_large)."""
    host = urlsplit(url).netloc
    h = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    for k, v in (headers or {}).items():
        h[k.title() if k.lower() != 'x-github-api-version' else 'X-GitHub-Api-Version'] = v
    data = body.encode('utf-8') if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    watch = _Watch(timeout_s)
    try:
        try:
            res = (opener or _opener(watch)).open(req, timeout=timeout_s)
        except urllib.error.HTTPError as e:
            res = e
        except GitBillsError:
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
            if watch.fired or isinstance(e, TimeoutError) or 'timed out' in str(e):
                fail('timeout', 'No answer from %s within %d s.' % (host, timeout_s))
            fail('network_error', 'Could not reach %s (redirects are refused).' % host)
        try:
            read1 = getattr(res, 'read1', None)
            if read1 is None:
                raw = res.read(max_bytes + 1)
            else:
                chunks, n = [], 0
                while n <= max_bytes:
                    b = read1(min(65_536, max_bytes + 1 - n))
                    if not b:
                        break
                    chunks.append(b)
                    n += len(b)
                raw = b''.join(chunks)
        except (OSError, http.client.HTTPException, ValueError) as e:
            fail('timeout' if watch.fired or isinstance(e, TimeoutError) else 'network_error',
                 'The answer from %s could not be read.' % host)
        finally:
            try:
                res.close()
            except Exception:  # pragma: no cover
                pass
    finally:
        watch.cancel()
    if watch.fired:
        fail('timeout', 'The answer from %s could not be read within %d s.' % (host, timeout_s))
    if len(raw) > max_bytes:
        fail('response_too_large', 'The answer is over %d bytes.' % max_bytes)
    text = decode_utf8(raw)
    try:
        parsed = json.loads(text)
    except (ValueError, RecursionError):
        parsed = None
    return {'status': getattr(res, 'status', None) or res.getcode(), 'json': parsed, 'text': text}


def _is_obj(v):
    return isinstance(v, dict)


def _expect_shape(j, protocol_re, fields, what):
    proto = j.get('protocol')
    if (isinstance(proto, str) and not re.search(protocol_re, proto)) or not any(k in j for k in fields):
        fail('not_available', 'gitbills.com has no %s yet.' % what)


def _github_headers(token):
    h = {'accept': 'application/vnd.github+json', 'x-github-api-version': '2022-11-28'}
    if token:
        h['authorization'] = 'Bearer %s' % token
    return h


def _http_fail(status, host, what):
    if status == 404:
        fail('not_found', '%s was not found on %s (or it is private).' % (what, host))
    if status in (403, 429):
        fail('rate_limited', '%s refused the request (HTTP %s): rate limited or forbidden; retry shortly.' % (host, status))
    fail('http_error', '%s answered HTTP %s for %s.' % (host, status, what))


AGENTS_POLICY_PROTOCOL = 'gitbills-agents-policy/1'


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


_SERVER_RULES = (
    ('agents', lambda v: isinstance(v, str) and v in ('welcome', 'allowed_with_preflight', 'vouch_required', 'maintainers_only')),
    ('max_open_prs_per_author', lambda v: v is None or (_is_int(v) and 1 <= v <= 20)),
    ('max_diff_lines', lambda v: v is None or (_is_int(v) and 10 <= v <= 10_000)),
    ('require_linked_issue', lambda v: isinstance(v, bool)),
    ('require_disclosure', lambda v: isinstance(v, bool)),
    ('require_tests_for_code', lambda v: isinstance(v, bool)),
    ('commercial_vendor_prs', lambda v: isinstance(v, str) and v in ('allow', 'require_vouch', 'require_bond')),
    ('scout_vouches', lambda v: isinstance(v, str) and v in ('allow', 'disabled')),
)
_SOURCE_RE = re.compile(r'^(?:default|prose_only|inferred_prose|explicit_section)\Z', _A)
_WARN_KEY_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}\Z', _A)
_REASON_RE = re.compile(r'^[a-z_]{1,40}\Z', _A)


def normalize_server_policy(j, url):
    """gitbills.com's gitbills-agents-policy/1 answer, checked field by field; None for anything else."""
    p = j.get('policy') if _is_obj(j) and j.get('protocol') == AGENTS_POLICY_PROTOCOL else None
    if not _is_obj(p) or not _is_obj(p.get('rules')):
        return None
    rules = {k: p['rules'][k] for k, ok in _SERVER_RULES if k in p['rules'] and ok(p['rules'][k])}
    warnings = []
    for w in [w for w in (p['parse_warnings'] if isinstance(p.get('parse_warnings'), list) else []) if _is_obj(w)][:20]:
        line, key, reason = w.get('line'), w.get('key'), w.get('reason')
        warnings.append({'line': line if _is_int(line) and 0 < line <= _SAFE_INT_MAX else None,
                         'key': key if isinstance(key, str) and _WARN_KEY_RE.search(key) else None,
                         'reason': reason if isinstance(reason, str) and _REASON_RE.search(reason) else 'unknown'})
    return {
        'protocol': AGENTS_POLICY_PROTOCOL,
        'url': url,
        'source': p['source'] if isinstance(p.get('source'), str) and _SOURCE_RE.search(p['source']) else 'unknown',
        'rules': rules,
        'inferred_hints': _code_list(p.get('inferred_hints')),
        'parse_warnings': warnings,
    }


def _js_value(v):
    return 'null' if v is None else ('true' if v else 'false') if isinstance(v, bool) else str(v)


def format_server_policy(s) -> str:
    """The server's reading as terminal lines (rules in its own key: value form)."""
    if not s:
        return '  gitbills.com reading (gitbills-agents-policy/1): not available'
    lines = ['  gitbills.com reading (%s): %s' % (s['protocol'], s['source'])]
    rules = ['%s: %s' % (k, _js_value(v)) for k, v in s['rules'].items()]
    if rules:
        lines.append('    %s' % ', '.join(rules))
    if s['inferred_hints']:
        lines.append('    In prose (advice, never enforced): %s' % ', '.join(s['inferred_hints']))
    for w in s['parse_warnings']:
        lines.append('    Ignored%s%s: %s' % ('' if w['line'] is None else ' line %d' % w['line'],
                                            '' if w['key'] is None else ' (%s)' % w['key'], w['reason']))
    return '\n'.join(lines)


def fetch_remote_policy(repo, origin=DEFAULT_ORIGIN, github_api=DEFAULT_GITHUB_API, token=None, opener=None) -> dict:
    """AGENTS.md from the default branch through the GitHub API, with gitbills.com's reading of it when the server has
    one (a 404, a 5xx, a timeout or another shape leaves 'server' None)."""
    slug = clean_repo(repo)
    url = '%s/api/v1/policy/%s' % (origin, slug)
    server = None
    try:
        r = request_json(url, max_bytes=524_288, opener=opener)
        if r['status'] == 200:
            server = normalize_server_policy(r['json'], url)
    except GitBillsError:
        pass
    return dict(_fetch_github_agents_md(slug, github_api, token, opener), server=server)


def _fetch_github_agents_md(slug, github_api, token, opener):
    api = '%s/repos/%s/contents/AGENTS.md' % (github_api, slug)
    g = request_json(api, headers=_github_headers(token), max_bytes=524_288, opener=opener)
    if g['status'] == 404:
        return {'repo': slug, 'source': 'https://github.com/%s' % slug, 'text': None}
    if g['status'] != 200:
        _http_fail(g['status'], urlsplit(api).netloc, '%s AGENTS.md' % slug)
    j = g['json']
    if not _is_obj(j) or j.get('type') != 'file' or j.get('encoding') != 'base64' or not isinstance(j.get('content'), str):
        fail('invalid_response', '%s AGENTS.md is not a regular file on the default branch.' % slug)
    data = base64.b64decode(re.sub(r'\s+', '', j['content']))
    if len(data) > 262_144:
        fail('response_too_large', '%s AGENTS.md is over 262144 bytes.' % slug)
    return {'repo': slug, 'source': 'https://github.com/%s/blob/HEAD/AGENTS.md' % slug, 'text': decode_utf8(data)}


TRIAGE_BUCKETS = (
    ('ready_for_review', 'Ready for review'),
    ('needs_vouch', 'Needs vouch'),
    ('batch_or_defer', 'Batch / defer'),
    ('attention_required', 'Attention required'),
)
_BUCKET_ALIASES = {
    'ready_for_review': 'ready_for_review', 'attention_required': 'attention_required',
    'newcomers_awaiting_vouch': 'needs_vouch', 'needs_vouch_or_bond': 'needs_vouch', 'needs_vouch': 'needs_vouch',
    'batch_triage_bursts_and_vendors': 'batch_or_defer', 'batch_or_defer': 'batch_or_defer',
}
_CODE_RE = re.compile(r'^[a-z0-9_]{1,64}\Z', _A)
_SAFE_INT_MAX = 9007199254740991


def _pr_number(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= _SAFE_INT_MAX else None


def _login_of(v):
    s = v if isinstance(v, str) else v.get('login') if _is_obj(v) and isinstance(v.get('login'), str) else ''
    return s if _LOGIN_RE.search(s) else None


def _code_list(v):
    return [x for x in v if isinstance(x, str) and _CODE_RE.search(x)][:8] if isinstance(v, list) else []


def _sha_of(v):
    return v.lower() if isinstance(v, str) and _SHA_RE.search(v.lower()) else None


def commit_url(repo, n, sha):
    """Where a maintainer reads the exact commit a vouch command names (the head can move after the triage was made)."""
    return 'https://github.com/%s/pull/%d/commits/%s' % (repo, n, sha)


_VOUCH_HINT = 'Read the commit first; gitbills vouch OWNER/REPO#N SHA --post posts only while that commit is still the head.'


def _first(d, *keys):
    for k in keys:
        if d.get(k) is not None:
            return d.get(k)
    return None


def normalize_triage(j, repo, source_url) -> dict:
    """A triage answer as gitbills-triage/1: four buckets of checked rows."""
    j = j if _is_obj(j) else {}
    buckets = {b: [] for b, _ in TRIAGE_BUCKETS}
    by_number = {}
    if _is_obj(j.get('buckets')):
        for bid, lst in j['buckets'].items():
            b = _BUCKET_ALIASES.get(bid)
            if b and isinstance(lst, list):
                for n in lst:
                    if _pr_number(n):
                        by_number[n] = b
    rows = j['prs'] if isinstance(j.get('prs'), list) else []
    seen = set()
    for row in rows[:100]:
        if not _is_obj(row):
            continue
        number = _pr_number(_first(row, 'pr_number', 'number'))
        if number is None or number in seen:
            continue
        bucket = _BUCKET_ALIASES.get(row.get('bucket')) if isinstance(row.get('bucket'), str) else None
        bucket = bucket or by_number.get(number)
        if not bucket:
            continue
        seen.add(number)
        head = _sha_of(row.get('head_sha') if row.get('head_sha') is not None else (row['head'].get('sha') if _is_obj(row.get('head')) else None))
        reasons = []
        for x in _code_list(_first(row, 'bucket_reasons', 'reasons', 'attention_reasons')) + _code_list(row.get('queue_flags')):
            if x not in reasons:
                reasons.append(x)
        buckets[bucket].append({
            'number': number,
            'title': display_text(row['title'] if isinstance(row.get('title'), str) else '', 120),
            'author': _login_of(_first(row, 'author', 'user')),
            'reasons': reasons,
            'head_sha': head,
            'vouch_command': vouch_command(head) if bucket == 'needs_vouch' and head else None,
            'commit_url': commit_url(repo, number, head) if head else None,
        })
    for n, b in by_number.items():
        if n not in seen:
            buckets[b].append({'number': n, 'title': '', 'author': None, 'reasons': [], 'head_sha': None, 'vouch_command': None,
                               'commit_url': None})
    skipped = []
    for s in (j['skipped_too_large'] if isinstance(j.get('skipped_too_large'), list) else []):
        n = _pr_number(_first(s, 'pr_number', 'number') if _is_obj(s) else s)
        if n is not None:
            skipped.append(n)
    summary = j['summary'] if _is_obj(j.get('summary')) else {}
    scanned = _pr_number(summary.get('total_scanned'))
    if scanned is None:
        scanned = sum(len(v) for v in buckets.values())
    return {'protocol': 'gitbills-triage/1', 'repo': repo, 'source_url': source_url, 'scanned': scanned,
            'buckets': buckets, 'skipped_too_large': skipped[:50]}


def fetch_triage(repo, origin=DEFAULT_ORIGIN, limit=12, opener=None) -> dict:
    slug = clean_repo(repo)
    r = request_json('%s/pilot/v1/gate/triage-repo' % origin, method='POST', timeout_s=60, opener=opener,
                     headers={'content-type': 'application/json'}, body=json.dumps({'repo': slug, 'limit': limit}, separators=(',', ':')))
    if r['status'] in (404, 405):
        r = request_json('%s/%s?format=json&limit=%d' % (origin, slug, limit), timeout_s=60, opener=opener)
    if r['status'] != 200 or not _is_obj(r['json']):
        _http_fail(502 if r['status'] == 200 else r['status'], urlsplit(origin).netloc, 'the %s triage' % slug)
    _expect_shape(r['json'], 'triage', ('prs', 'buckets'), 'triage of %s' % slug)
    # A scan has buckets of numbers and rows; the repository page's descriptor (buckets as a list of labels) is no scan.
    if not _is_obj(r['json'].get('buckets')) or not isinstance(r['json'].get('prs'), list):
        fail('not_available', 'gitbills.com has no triage of %s yet.' % slug)
    return normalize_triage(r['json'], slug, '%s/%s' % (origin, slug))


def fetch_pr_head(repo, number, github_api=DEFAULT_GITHUB_API, token=None, opener=None) -> str:
    url = '%s/repos/%s/pulls/%d' % (github_api, clean_repo(repo), number)
    r = request_json(url, headers=_github_headers(token), opener=opener)
    if r['status'] != 200:
        _http_fail(r['status'], urlsplit(url).netloc, '%s#%d' % (repo, number))
    j = r['json']
    sha = _sha_of(j['head'].get('sha') if _is_obj(j) and _is_obj(j.get('head')) else None)
    if not sha:
        fail('invalid_response', '%s#%d came without a head commit.' % (repo, number))
    return sha


def fill_head_shas(triage, github_api=DEFAULT_GITHUB_API, token=None, opener=None, max_rows=10) -> dict:
    """Head commits for the Needs vouch rows that came without one (GitHub's pull request API)."""
    missing = [r for r in triage['buckets']['needs_vouch'] if not r['head_sha']][:max_rows]

    def one(row):
        try:
            row['head_sha'] = fetch_pr_head(triage['repo'], row['number'], github_api, token, opener)
            row['vouch_command'] = vouch_command(row['head_sha'])
            row['commit_url'] = commit_url(triage['repo'], row['number'], row['head_sha'])
        except GitBillsError:
            pass

    if missing:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(one, missing))
    return triage


def _gh_pull(repo, n):
    return 'https://github.com/%s/pull/%d' % (repo, n)


def format_triage_terminal(t) -> str:
    lines = ['GitBills triage: %s, %d open pull request(s) scanned' % (t['repo'], t['scanned'])]
    for bid, label in TRIAGE_BUCKETS:
        rows = t['buckets'][bid]
        lines.append('  %s (%d)' % (label, len(rows)))
        for r in rows:
            by = ' by @%s' % r['author'] if r['author'] else ''
            why = ' (%s)' % ', '.join(r['reasons']) if r['reasons'] else ''
            lines.append('    #%d%s%s%s' % (r['number'], ' %s' % r['title'] if r['title'] else '', by, why))
            if bid == 'needs_vouch':
                lines.append('      %s  (commit: %s)' % (r['vouch_command'], r['commit_url']) if r['vouch_command']
                             else '      gitbills receipt %s#%d (names the head commit to vouch for)' % (t['repo'], r['number']))
    if any(r['vouch_command'] for r in t['buckets']['needs_vouch']):
        lines.append('  ' + _VOUCH_HINT)
    if t['skipped_too_large']:
        lines.append('  Too large to scan: %s' % ', '.join('#%d' % n for n in t['skipped_too_large']))
    lines.append('  Live queue: %s' % t['source_url'])
    return '\n'.join(lines)


def format_triage_markdown(t) -> str:
    out = ['### GitBills triage: %s' % md_code(t['repo']), '', '%d open pull request(s) scanned.' % t['scanned'], '',
           '| Bucket | Pull requests |', '|---|---|']
    for bid, label in TRIAGE_BUCKETS:
        rows = t['buckets'][bid]
        links = ', '.join('[#%d](%s)' % (r['number'], _gh_pull(t['repo'], r['number'])) for r in rows) or '-'
        out.append('| %s (%d) | %s |' % (label, len(rows), links))
    vouch = [r for r in t['buckets']['needs_vouch'] if r['vouch_command']]
    if vouch:
        out += ['', 'Vouch commands (a maintainer comments one after reading that exact commit). ' + _VOUCH_HINT, '']
        for r in vouch:
            out.append('- [#%d](%s) %s: `%s` ([commit](%s))' % (r['number'], _gh_pull(t['repo'], r['number']), md_code(r['title'] or '?', 80),
                                                              r['vouch_command'], r['commit_url']))
    attention = t['buckets']['attention_required']
    if attention:
        out += ['', 'Attention required:', '']
        for r in attention:
            out.append('- [#%d](%s) %s: %s' % (r['number'], _gh_pull(t['repo'], r['number']), md_code(r['title'] or '?', 80),
                                               ', '.join(md_code(x) for x in r['reasons']) or 'see the receipt'))
    if t['skipped_too_large']:
        out += ['', 'Too large to scan: %s' % ', '.join('[#%d](%s)' % (n, _gh_pull(t['repo'], n)) for n in t['skipped_too_large'])]
    out += ['', '[Live queue on GitBills](%s)' % t['source_url']]
    return '\n'.join(out)


_VERDICT_RE = re.compile(r'^[a-z_]{1,48}\Z', _A)
_URLISH_RE = re.compile(r'^[A-Za-z0-9:/._~%?=&-]{1,400}\Z', _A)


def _same_origin(url, origin):
    return isinstance(url, str) and url.startswith(origin + '/') and bool(_URLISH_RE.search(url))


def normalize_receipt(j, repo, number, origin) -> dict:
    """A receipt answer as gitbills-receipt/1: checked fields only, URLs rebuilt from the repository and number."""
    j = j if _is_obj(j) else {}
    sec = j['security'] if _is_obj(j.get('security')) else {}
    l1 = j['layer1'] if _is_obj(j.get('layer1')) else j['slop'] if _is_obj(j.get('slop')) else {}
    standing = j['standing'] if _is_obj(j.get('standing')) else {}
    head = _sha_of(j.get('head_sha'))
    verdict = j['verdict'] if isinstance(j.get('verdict'), str) and _VERDICT_RE.search(j['verdict']) else 'unknown'
    is_open = j.get('state') == 'open' and j.get('merged') is not True
    state = ('merged' if j.get('merged') is True else j['state'] if isinstance(j.get('state'), str)
             and j['state'] in ('open', 'closed') else 'unknown')
    grade = sec.get('risk_grade')
    score = l1.get('score')
    label = standing.get('label') if isinstance(standing.get('label'), str) else j['standing'] if isinstance(j.get('standing'), str) else ''
    png = (j.get('og_png_url') if _same_origin(j.get('og_png_url'), origin)
           else j.get('badge_png_url') if _same_origin(j.get('badge_png_url'), origin)
           else j.get('og_image_url') if _same_origin(j.get('og_image_url'), origin) else None)
    return {
        'protocol': 'gitbills-receipt/1',
        'repo': repo,
        'pr_number': number,
        'receipt_url': '%s/%s/pull/%d' % (origin, repo, number),
        'pr_url': _gh_pull(repo, number),
        'verdict': verdict,
        'verdict_label': display_text(j['verdict_label'] if isinstance(j.get('verdict_label'), str) else '', 80),
        'reasons': _code_list(j.get('attention_reasons')),
        'state': state,
        'title': display_text(j['title'] if isinstance(j.get('title'), str) else '', 120),
        'author': _login_of(j.get('author')),
        'head_sha': head,
        'risk_grade': grade if isinstance(grade, str) and re.search(r'^[A-F]\Z', grade, _A) else '?',
        'signal_count': _pr_number(sec.get('signal_count')) or 0,
        'slop_score': score if isinstance(score, int) and not isinstance(score, bool) else None,
        'standing': display_text(label, 60),
        'vouch_command': vouch_command(head) if is_open and head and verdict == 'awaiting_maintainer_vouch' else None,
        'commit_url': commit_url(repo, number, head) if head else None,
        'badge_svg_url': '%s/og/pr/%s/%d.svg' % (origin, repo, number),
        'badge_png_url': png,
    }


def fetch_receipt(repo, number, origin=DEFAULT_ORIGIN, opener=None) -> dict:
    slug = clean_repo(repo)
    r = request_json('%s/%s/pull/%d?format=json' % (origin, slug, number), timeout_s=30, opener=opener)
    if r['status'] != 200 or not _is_obj(r['json']):
        _http_fail(502 if r['status'] == 200 else r['status'], urlsplit(origin).netloc, '%s#%d' % (slug, number))
    _expect_shape(r['json'], 'receipt', ('verdict',), 'receipt for %s#%d' % (slug, number))
    return normalize_receipt(r['json'], slug, number, origin)


def _badges(r):
    out = ['[![GitBills receipt](%s)](%s)' % (r['badge_svg_url'], r['receipt_url'])]
    if r['badge_png_url']:
        out.append('[![GitBills receipt](%s)](%s)' % (r['badge_png_url'], r['receipt_url']))
    return out


def format_receipt_terminal(r) -> str:
    slop = '?' if r['slop_score'] is None else r['slop_score']
    lines = [
        'GitBills receipt: %s#%d (%s)%s' % (r['repo'], r['pr_number'], r['state'], ' %s' % r['title'] if r['title'] else ''),
        '  Verdict: %s%s%s' % (r['verdict'], ' (%s)' % r['verdict_label'] if r['verdict_label'] else '',
                               ': %s' % ', '.join(r['reasons']) if r['reasons'] else ''),
        '  Head commit: %s%s' % (r['head_sha'] or 'unknown', ', author @%s' % r['author'] if r['author'] else ''),
        '  Security grade %s (%d signal(s)); slop %s/100%s' % (r['risk_grade'], r['signal_count'], slop,
                                                              '; standing: %s' % r['standing'] if r['standing'] else ''),
    ]
    if r['vouch_command']:
        lines.append('  Vouch (maintainers, after reading %s): %s' % (r['commit_url'], r['vouch_command']))
        lines.append('  Or run gitbills vouch %s#%d %s --post: it posts only while that commit is still the head.' % (
            r['repo'], r['pr_number'], r['head_sha']))
    lines.append('  Receipt: %s' % r['receipt_url'])
    lines += ['  Badge: %s' % b for b in _badges(r)]
    return '\n'.join(lines)


def format_receipt_markdown(r) -> str:
    parts = []
    if r['head_sha']:
        parts.append('commit `%s`' % r['head_sha'][:12])
    parts.append('Security `%s` (%d signal%s)' % (r['risk_grade'], r['signal_count'], '' if r['signal_count'] == 1 else 's'))
    if r['slop_score'] is not None:
        parts.append('Tripwire `%d/100`' % r['slop_score'])
    if r['standing']:
        parts.append('Standing %s' % md_code(r['standing'], 60))
    parts.append('[%s#%d](%s)' % (r['repo'], r['pr_number'], r['receipt_url']))
    return '**GitBills PR Receipt (`%s`):** %s' % (r['verdict'], ' | '.join(parts))


STANDING_PROTOCOL = 'gitbills-standing/1'
# The Scout circuit breaker as gitbills.com runs it: tripped once 3 or more avals are judged (merged or rejected as
# slop) and more than 22% of them were rejected (rejected * 10,000 > judged * 2,200, in integers).
BREAKER = {'threshold_pct': 22, 'min_judged': 3}


def breaker_health(judged, rejected) -> dict:
    """The breaker from the counts: {status: tripped | clear | warming_up | unknown, adverse_pct}."""
    if not (_is_int(judged) and _is_int(rejected)) or judged < 0 or rejected < 0 or rejected > judged:
        return {'status': 'unknown', 'adverse_pct': None}
    pct = math.floor(rejected / judged * 1000 + 0.5) / 10 if judged else 0
    if isinstance(pct, float) and pct.is_integer():
        pct = int(pct)
    if judged < BREAKER['min_judged']:
        return {'status': 'warming_up', 'adverse_pct': pct}
    return {'status': 'tripped' if rejected * 10_000 > judged * BREAKER['threshold_pct'] * 100 else 'clear', 'adverse_pct': pct}


def _count(v):
    return v if _is_int(v) and 0 <= v <= _SAFE_INT_MAX else None


def _rate(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 1 else None


_STATUS_RE = re.compile(r'^[a-z_]{1,32}\Z', _A)


def _record_ref(x):
    n = _pr_number(x.get('pr_number'))
    if not n or not isinstance(x.get('repo'), str):
        return None
    try:
        return '%s#%d' % (clean_repo(x['repo']), n)
    except GitBillsError:
        return None


def _first_set(*values):
    return next((v for v in values if v is not None), None)


def normalize_standing(j, login, origin) -> dict:
    """A passport as the CLI's gitbills-standing/1 view: checked counts, and the breaker as gitbills.com and the counts see it."""
    j = j if _is_obj(j) else {}
    st = j['stats'] if _is_obj(j.get('stats')) else {}
    cb = j['circuit_breaker'] if _is_obj(j.get('circuit_breaker')) else {}

    def records(k):
        return [x for x in (j[k] if isinstance(j.get(k), list) else []) if _is_obj(x)]

    merged, rejected = _count(st.get('scouted_merged_prs')), _count(st.get('scouted_rejected_prs'))
    judged = merged + rejected if merged is not None and rejected is not None else None
    local = breaker_health(judged, rejected)
    avals = []
    for a in records('scout_avals'):
        ref, status = _record_ref(a), a.get('status')
        if ref:
            avals.append('%s %s' % (ref, status) if isinstance(status, str) and _STATUS_RE.search(status) else ref)
    tripped = cb.get('tripped')
    return {
        'protocol': STANDING_PROTOCOL,
        'login': login,
        'profile_url': '%s/contributors/%s' % (origin, login),
        'known': j['known'] if isinstance(j.get('known'), bool) else None,
        'merged_prs': _first_set(_count(st.get('merged_prs')), len(records('merge_receipts'))),
        'recent_receipts': [r for r in (_record_ref(x) for x in records('merge_receipts')) if r][:5],
        'scout': {'merged': merged, 'rejected': rejected, 'judged': judged},
        'recent_avals': avals[:5],
        'vouch_line_capacity': _count(j.get('vouch_line_capacity')),
        'circuit_breaker': dict({'server': ('tripped' if tripped else 'clear') if isinstance(tripped, bool) else None,
                                 'local': local['status'],
                                 'adverse_rate': _first_set(_rate(st.get('adverse_rate')), _rate(cb.get('adverse_rate'))),
                                 'adverse_pct': local['adverse_pct']}, **BREAKER),
    }


# The CLI's view: pull requests on GitHub outside the login's own repositories, beside the passport.
STANDING_VIEW = 'gitbills-standing/2'


def standing_tier(merged, closed_unmerged, recent_7d) -> dict:
    """Merge rate (half up, 4 places; None with none resolved), burst warning and tier from the counts (the first tier that
    holds: proven_contributor, high_volume_low_merge, emerging_contributor, newcomer)."""
    resolved = merged + closed_unmerged
    bp = (merged * 20_000 + resolved) // (resolved * 2) if resolved else None  # basis points, rounded half up
    burst = recent_7d >= 15 and (bp is None or bp < 2500)
    tier = ('proven_contributor' if merged >= 5 and bp >= 7000 and not burst
            else 'high_volume_low_merge' if burst or (resolved >= 5 and bp < 2500)
            else 'emerging_contributor' if merged >= 1 else 'newcomer')
    rate = None if bp is None else bp // 10_000 if bp % 10_000 == 0 else bp / 10_000  # 1, not 1.0, as JavaScript prints it
    return {'tier': tier, 'external_merge_rate': rate, 'burst_warning': burst}


def fetch_standing(login, origin=DEFAULT_ORIGIN, opener=None, github_api=DEFAULT_GITHUB_API, token=None, now=None) -> dict:
    """GitHub's public search (`now`, in seconds, ends the 7-day window) and the gitbills.com passport (None when it has
    none), as the gitbills-standing/2 view (src/remote.js fetchStanding)."""
    who = clean_login(login)
    ext = 'author:%s -user:%s' % (who, who)
    since = datetime.fromtimestamp((time.time() if now is None else now) - 604_800, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')

    def search(q, n=1):
        url = '%s/search/issues?q=%s&per_page=%d%s' % (github_api, quote('is:pr ' + q, safe=''), n, '&sort=created&order=desc' if n > 1 else '')
        r = request_json(url, headers=_github_headers(token), max_bytes=4_194_304, opener=opener)
        if r['status'] == 422:
            fail('not_found', '@%s was not found on GitHub.' % who)
        if r['status'] != 200:
            _http_fail(r['status'], urlsplit(url).netloc, 'the pull request search')
        if not _is_obj(r['json']) or _count(r['json'].get('total_count')) is None:
            fail('invalid_response', 'GitHub search answered without a total_count.')
        return r['json']

    def passport():
        # Only a passport counts: the same path once answered with the repository page's descriptor, which is no standing.
        try:
            r = request_json('%s/contributors/%s?format=json' % (origin, who), timeout_s=30, opener=opener)
        except GitBillsError:
            return None
        j = r['json']
        if r['status'] == 200 and _is_obj(j) and j.get('protocol') == STANDING_PROTOCOL and _is_obj(j.get('stats')):
            return normalize_standing(j, who, origin)
        return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(search, 'is:merged ' + ext, 50), pool.submit(search, 'is:closed is:unmerged ' + ext),
                pool.submit(search, '%s created:>=%s+00:00' % (ext, since)), pool.submit(passport)]
        m, c, w, card = [job.result() for job in jobs]  # the first failure in this order, as in Node
    tally = {}
    for it in (m['items'] if isinstance(m.get('items'), list) else [])[:50]:
        u = it.get('repository_url') if _is_obj(it) else None
        try:
            repo = clean_repo(u.split('/repos/')[-1] if isinstance(u, str) else '')
        except GitBillsError:
            continue
        tally[repo] = tally.get(repo, 0) + 1
    t = standing_tier(m['total_count'], c['total_count'], w['total_count'])
    return {
        'protocol': STANDING_VIEW,
        'login': who,
        'profile_url': '%s/contributors/%s' % (origin, who),
        'tier': t['tier'],
        'external_merged': m['total_count'],
        'external_closed_unmerged': c['total_count'],
        'external_merge_rate': t['external_merge_rate'],
        'recent_7d_prs': w['total_count'],
        'burst_warning': t['burst_warning'],
        'top_repos': [{'repo': r, 'merged': n} for r, n in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[:5]],
        'incomplete_results': any(j.get('incomplete_results') is True for j in (m, c, w)),
        'passport': card,
    }


def _counts(s):
    rate = 'no merge rate yet' if s['external_merge_rate'] is None else 'merge rate %s' % s['external_merge_rate']
    return '%d pull request(s) merged and %d closed unmerged outside their own repositories (%s), %d opened in 7 days' % (
        s['external_merged'], s['external_closed_unmerged'], rate, s['recent_7d_prs'])


def format_standing_terminal(s) -> str:
    lines = ['GitBills standing: @%s: %s' % (s['login'], s['tier']), '  GitHub: %s' % _counts(s)]
    if s['top_repos']:
        lines.append('  Merged into: %s' % ', '.join('%s (%d)' % (r['repo'], r['merged']) for r in s['top_repos']))
    if s['burst_warning']:
        lines.append('  Burst warning: 15 or more in 7 days at a merge rate under 0.25')
    p = s['passport']
    if not p:
        lines.append('  gitbills.com passport: not available yet')
    else:
        def n(v):
            return '?' if v is None else str(v)

        def recent(lst):
            return ' (recent: %s)' % ', '.join(lst) if lst else ''

        cb, sc = p['circuit_breaker'], p['scout']
        shown = cb['server'] or ('clear' if cb['local'] == 'warming_up' else cb['local'])
        differs = cb['server'] is not None and cb['local'] != 'unknown' and (cb['server'] == 'tripped') != (cb['local'] == 'tripped')
        pct = ('adverse rate unknown' if cb['adverse_pct'] is None
               else '%s%% of %s judged avals rejected as slop' % (js_num(cb['adverse_pct']), n(sc['judged'])))
        lines += [
            '  gitbills.com passport%s:' % (' (no record yet: every count starts at 0)' if p['known'] is False else ''),
            '  Verified merge receipts: %d%s' % (p['merged_prs'], recent(p['recent_receipts'])),
            '  Scout avals: %s merged, %s rejected as slop%s; vouch line %s' % (n(sc['merged']), n(sc['rejected']), recent(p['recent_avals']),
                                                                             n(p['vouch_line_capacity'])),
            '  Circuit breaker: %s%s%s (%s; trips above %d%% once %d are judged)' % (
                shown, ' (from the counts)' if cb['server'] is None else '', '; the counts here say %s' % cb['local'] if differs else '',
                pct, cb['threshold_pct'], cb['min_judged']),
        ]
    lines.append('  Profile: %s' % s['profile_url'])
    return '\n'.join(lines)


def format_standing_markdown(s) -> str:
    """Two Markdown lines for a pull request description (src/remote.js formatStandingMarkdown)."""
    top = ', '.join('`%s` (%d)' % (r['repo'], r['merged']) for r in s['top_repos'])
    return '**GitBills standing:** `%s` is `%s`%s: %s.\n%sFrom public GitHub data: [Contributor Passport](%s)' % (
        s['login'], s['tier'], ' (**burst warning**)' if s['burst_warning'] else '', _counts(s),
        'Merged into %s. ' % top if top else '', s['profile_url'])


PASSPORT_PROTOCOL = 'gitbills-passport/1'
_SAFE_BADGE_URL_RE = re.compile(r'^https?://[^\s<>()"\']{1,512}$')


def _safe_badge_url(v, fallback: str) -> str:
    return v if isinstance(v, str) and _SAFE_BADGE_URL_RE.match(v) else fallback


def normalize_passport(j, login: str, origin: str = DEFAULT_ORIGIN) -> dict:
    """Normalize gitbills.com's contributor passport JSON (src/remote.js normalizePassport)."""
    j = j if _is_obj(j) else {}
    st = j.get('stats') if _is_obj(j.get('stats')) else {}
    records = lambda k: [x for x in (j.get(k) if isinstance(j.get(k), list) else []) if _is_obj(x)]
    passport_url = '%s/%s' % (origin, login)
    badge_url = _safe_badge_url(j.get('passport_badge_url'), '%s/badge/contributor/%s.svg' % (origin, login))
    badge_md = '[![GitBills Credibility Passport](%s)](%s)' % (badge_url, passport_url)
    gb = j.get('github_binding')
    bound = j['github_bound'] if isinstance(j.get('github_bound'), bool) else bool(
        _is_obj(gb) and isinstance(gb.get('pubkey'), str) and len(gb['pubkey']) > 0
    )
    proofs = _count(j.get('verified_proofs_count'))
    if proofs is None:
        proofs = 0
    merged = _count(st.get('merged_prs'))
    if merged is None:
        merged = len(records('merge_receipts'))
    return {
        'protocol': PASSPORT_PROTOCOL,
        'login': login,
        'passport_url': passport_url,
        'json_url': '%s?format=json' % passport_url,
        'known': j['known'] if isinstance(j.get('known'), bool) else None,
        'github_bound': bound,
        'verified_proofs_count': proofs,
        'merged_prs': merged,
        'passport_badge_url': badge_url,
        'passport_badge_markdown': badge_md,
    }


def fetch_passport(login, origin: str = DEFAULT_ORIGIN, opener=None) -> dict:
    """Fetch a contributor's verified credibility passport from GET ${origin}/${login}?format=json."""
    who = clean_login(login)
    base = clean_origin(origin)
    url = '%s/contributors/%s?format=json' % (base, who)
    r = request_json(url, opener=opener)
    if r['status'] == 404:
        fail('not_found', 'No GitBills passport was found for @%s.' % who)
    if r['status'] != 200:
        _http_fail(r['status'], urllib.parse.urlparse(url).netloc, 'the contributor passport')
    if not _is_obj(r['json']):
        fail('invalid_response', 'gitbills.com answered without a JSON object.')
    return normalize_passport(r['json'], who, base)


def format_passport_terminal(p) -> str:
    """Terminal summary for a contributor credibility passport (src/remote.js formatPassportTerminal)."""
    return '\n'.join([
        'GitBills passport: @%s' % p['login'],
        '  GitHub bound: %s' % ('yes' if p['github_bound'] else 'no'),
        '  Verified proofs: %d' % p['verified_proofs_count'],
        '  Verified merge receipts: %d' % p['merged_prs'],
        '  Passport: %s' % p['passport_url'],
        '  Badge: %s' % p['passport_badge_url'],
    ])


def format_passport_markdown(p) -> str:
    """Ready-to-paste README shield Markdown plus bound/proof summary (src/remote.js formatPassportMarkdown)."""
    return '%s\nGitBills Credibility Passport for `%s`: GitHub bound (%s), %d verified proof(s), %d verified merge receipt(s).' % (
        p['passport_badge_markdown'],
        p['login'],
        'yes' if p['github_bound'] else 'no',
        p['verified_proofs_count'],
        p['merged_prs'],
    )



SELF_VOUCH_PROTOCOL = 'gitbills-self-vouch/1'
_CLEARING_TX_RE = re.compile(r'^[0-9a-f]{8,64}\Z')
_HANDLE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{1,31}\Z')


def clean_clearing_tx(v) -> str:
    if not isinstance(v, str) or not _CLEARING_TX_RE.match(v):
        fail('invalid_field', 'clearing_tx_id must be 8 to 64 lowercase hexadecimal characters.')
    return v


def clean_self_vouch_handle(v):
    if v is None:
        return None
    if not isinstance(v, str) or not _HANDLE_RE.match(v):
        fail('invalid_field', 'handle must be 2 to 32 ASCII characters (letters, digits, ., _, -).')
    return v


def normalize_self_vouch(j, pr_ref: str, tx_id: str, login: str, handle=None, origin: str = DEFAULT_ORIGIN) -> dict:
    """Normalize gitbills.com self-vouch JSON into gitbills-self-vouch/1 (src/remote.js normalizeSelfVouch)."""
    j = j if _is_obj(j) else {}
    sv_raw = j.get('self_vouch_id')
    id_raw = j.get('id')
    sv_id = (sv_raw.strip() if isinstance(sv_raw, str) and sv_raw.strip()
             else id_raw.strip() if isinstance(id_raw, str) and id_raw.strip() else '')
    tx_raw = j.get('tx_url')
    tx_url = tx_raw if isinstance(tx_raw, str) and _SAFE_BADGE_URL_RE.match(tx_raw) else '%s/clearing/%s' % (origin, tx_id)
    st_raw = j.get('short_tx')
    short_tx = st_raw if isinstance(st_raw, str) and _CLEARING_TX_RE.match(st_raw) else tx_id[:16]
    cm_raw = j.get('comment_line')
    comment_line = cm_raw.strip() if isinstance(cm_raw, str) and cm_raw.strip() else 'GitBills-Clearing-Tx: %s' % short_tx
    return {
        'protocol': SELF_VOUCH_PROTOCOL,
        'pr_ref': pr_ref,
        'clearing_tx_id': tx_id,
        'github_login': login,
        'handle': handle,
        'self_vouch_id': sv_id,
        'tx_url': tx_url,
        'short_tx': short_tx,
        'comment_line': comment_line,
    }


def post_self_vouch(pr_ref, clearing_tx_id, github_login, handle=None, origin: str = DEFAULT_ORIGIN, opener=None) -> dict:
    """Submit a zero-capital Suffolk self-vouch via POST ${origin}/pilot/v1/gitbills/self-vouch."""
    pr_repo, pr_num = parse_pr_ref(pr_ref)
    canonical_pr = '%s#%d' % (pr_repo, pr_num)
    tx_id = clean_clearing_tx(clearing_tx_id)
    login = clean_login(github_login)
    clean_h = clean_self_vouch_handle(handle)
    base = clean_origin(origin)
    payload = {'pr_ref': canonical_pr, 'clearing_tx_id': tx_id, 'github_login': login}
    if clean_h is not None:
        payload['handle'] = clean_h
    url = '%s/pilot/v1/gitbills/self-vouch' % base
    r = request_json(url, method='POST', body=json.dumps(payload, separators=(',', ':')),
                     headers={'content-type': 'application/json'}, opener=opener)
    if r['status'] < 200 or r['status'] >= 300:
        _http_fail(r['status'], urllib.parse.urlparse(url).netloc, 'self-vouch')
    if not _is_obj(r['json']):
        fail('invalid_response', 'gitbills.com answered without a JSON object.')
    return normalize_self_vouch(r['json'], canonical_pr, tx_id, login, clean_h, base)


def format_self_vouch_terminal(v) -> str:
    """Terminal summary for a verified self-vouch (src/remote.js formatSelfVouchTerminal)."""
    return '\n'.join([
        'GitBills self-vouch: %s (@%s)' % (v['pr_ref'], v['github_login']),
        '  Self-vouch ID: %s' % (v['self_vouch_id'] or 'pending'),
        '  Tx URL: %s' % v['tx_url'],
        '  Comment: %s' % v['comment_line'],
    ])


WORK_PROTOCOL = 'gitbills-work/1'


def normalize_work(j, repo=None, limit: int = 25, origin: str = DEFAULT_ORIGIN, url=None) -> dict:
    """Normalize gitbills.com's /work.json response into a stable gitbills-work/1 object (src/remote.js)."""
    if isinstance(j, list):
        raw_list = j
    elif _is_obj(j):
        if isinstance(j.get('items'), list):
            raw_list = j['items']
        elif isinstance(j.get('bounties'), list):
            raw_list = j['bounties']
        elif isinstance(j.get('work'), list):
            raw_list = j['work']
        elif isinstance(j.get('bills'), list):
            raw_list = j['bills']
        else:
            raw_list = []
    else:
        raw_list = []
    items = []
    for x in raw_list:
        if not _is_obj(x):
            continue
        raw_repo = x.get('repo') if isinstance(x.get('repo'), str) and x['repo'].strip() else (
            x.get('repository') if isinstance(x.get('repository'), str) and x['repository'].strip() else ''
        )
        item_repo = raw_repo.strip().lower()
        num = _count(x.get('number'))
        if num is None:
            num = _count(x.get('issue_number'))
        if num is None:
            num = _count(x.get('issue'))
        raw_ref = x.get('ref')
        if isinstance(raw_ref, str) and raw_ref.strip():
            ref = display_text(raw_ref.strip(), 120)
        elif item_repo and num is not None:
            ref = '%s#%d' % (item_repo, num)
        else:
            ref = item_repo
        title = display_text(x['title'] if isinstance(x.get('title'), str) else '', 140)
        credits = _count(x.get('reward_credits'))
        reward_usd = x.get('reward_usd')
        if isinstance(x.get('reward'), str) and x['reward'].strip():
            reward = display_text(x['reward'].strip(), 40)
        elif isinstance(x.get('reward_text'), str) and x['reward_text'].strip():
            reward = display_text(x['reward_text'].strip(), 40)
        elif credits is not None:
            reward = '%d Credits' % credits
        elif isinstance(reward_usd, (int, float)) and not isinstance(reward_usd, bool) and reward_usd >= 0:
            reward = '$%s' % (int(reward_usd) if float(reward_usd).is_integer() else reward_usd)
        else:
            reward = ''
        eco_raw = x['ecosystem'] if isinstance(x.get('ecosystem'), str) else (
            x['language'] if isinstance(x.get('language'), str) else ''
        )
        ecosystem = display_text(eco_raw, 40)
        fallback_url = ('https://github.com/%s/issues/%d' % (item_repo, num)) if (item_repo and num is not None) else ''
        item_url = _safe_badge_url(x.get('url'), _safe_badge_url(x.get('html_url'), fallback_url))
        items.append({'ref': ref, 'repo': item_repo, 'number': num, 'title': title,
                      'reward': reward, 'ecosystem': ecosystem, 'url': item_url})
        if len(items) >= limit:
            break
    return {
        'protocol': WORK_PROTOCOL,
        'origin': origin,
        'url': url or ('%s/work.json' % origin),
        'repo': repo,
        'limit': limit,
        'count': len(items),
        'items': items,
    }


def fetch_work(repo=None, limit: int = 25, origin: str = DEFAULT_ORIGIN, opener=None) -> dict:
    """Fetch open verified work / bounty bills from GET ${origin}/work.json (src/remote.js fetchWork)."""
    slug = None if repo is None else clean_repo(repo)
    if not (isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= 100):
        fail('invalid_field', 'limit must be an integer from 1 to 100.')
    base = clean_origin(origin)
    qs = ('repo=%s&limit=%d' % (urllib.parse.quote(slug, safe=''), limit)) if slug else ('limit=%d' % limit)
    url = '%s/work.json?%s' % (base, qs)
    r = request_json(url, opener=opener)
    if r['status'] != 200:
        _http_fail(r['status'], urlsplit(url).netloc, 'the work board')
    if r['json'] is None or not isinstance(r['json'], (dict, list)):
        fail('invalid_response', 'gitbills.com answered without JSON.')
    return normalize_work(r['json'], repo=slug, limit=limit, origin=base, url=url)


def format_work_terminal(w) -> str:
    """Terminal listing for open GitBills work bills (src/remote.js formatWorkTerminal)."""
    header = 'GitBills work (%d open bill%s%s)' % (
        w['count'], '' if w['count'] == 1 else 's', (' for %s' % w['repo']) if w['repo'] else '',
    )
    if not w['items']:
        return header + '\n  No open bills found.'
    lines = [header]
    for it in w['items']:
        suffix = (' (%s)' % it['url']) if it['url'] else ''
        lines.append('  %s | %s | %s | %s%s' % (
            it['ref'] or it['repo'] or '-', it['reward'] or '-', it['ecosystem'] or '-', it['title'], suffix,
        ))
    return '\n'.join(lines)


def format_work_markdown(w) -> str:
    """Shareable Markdown table for open GitBills work bills (src/remote.js formatWorkMarkdown)."""
    if not w['items']:
        return 'No open GitBills work bills found.'

    def esc(s):
        return ('' if s is None else str(s)).replace('|', '\\|')

    lines = ['| Bill | Reward | Ecosystem | Title |', '| --- | --- | --- | --- |']
    for it in w['items']:
        label = esc(it['ref'] or it['repo'] or '-')
        bill = ('[%s](%s)' % (label, it['url'])) if it['url'] else label
        lines.append('| %s | %s | %s | %s |' % (bill, esc(it['reward'] or '-'), esc(it['ecosystem'] or '-'), esc(it['title'])))
    return '\n'.join(lines)



POST_BOUNTY_PROTOCOL = 'gitbills-work-bill/1'
POST_BOUNTY_ECOSYSTEMS = ('python', 'js', 'ts', 'go', 'rust', 'js+python', 'lua', 'other')
_ISSUE_URL_RE = re.compile(r'^https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100})/issues/([1-9][0-9]{0,9})\Z')
_PRINTABLE_ASCII_RE = re.compile(r'^[\x20-\x7e]+\Z')


def clean_issue_url(v) -> tuple:
    if not isinstance(v, str):
        fail('invalid_field', 'issue_url must match https://github.com/OWNER/REPO/issues/N.')
    m = _ISSUE_URL_RE.match(v.strip())
    if not m:
        fail('invalid_field', 'issue_url must match https://github.com/OWNER/REPO/issues/N.')
    repo = clean_repo('%s/%s' % (m.group(1), m.group(2)))
    issue_number = int(m.group(3))
    if issue_number < 1 or issue_number > _SAFE_INT_MAX:
        fail('invalid_field', 'issue_url must include a positive integer issue number.')
    return ('https://github.com/%s/issues/%d' % (repo, issue_number), repo, issue_number)


def clean_bounty_credits(v) -> int:
    if v is None or v == '':
        return 5
    if isinstance(v, bool):
        fail('invalid_field', 'credits must be an integer between 1 and 10000.')
    if isinstance(v, int):
        n = v
    elif isinstance(v, str) and re.match(r'^[0-9]+\Z', v.strip()):
        n = int(v.strip())
    else:
        fail('invalid_field', 'credits must be an integer between 1 and 10000.')
    if n < 1 or n > 10000:
        fail('invalid_field', 'credits must be an integer between 1 and 10000.')
    return n


def clean_bounty_ecosystem(v):
    if v is None:
        return None
    if not isinstance(v, str) or v not in POST_BOUNTY_ECOSYSTEMS:
        fail('invalid_field', 'ecosystem must be one of: %s.' % ', '.join(POST_BOUNTY_ECOSYSTEMS))
    return v


def clean_bounty_cmd(v):
    if v is None:
        return None
    if not isinstance(v, str):
        fail('invalid_field', 'cmd must be a non-empty printable ASCII string (1 to 512 chars).')
    t = v.strip()
    if len(t) < 1 or len(t) > 512 or not _PRINTABLE_ASCII_RE.match(t):
        fail('invalid_field', 'cmd must be a non-empty printable ASCII string (1 to 512 chars).')
    return t


def normalize_posted_bounty(j, issue_url: str, repo: str, issue_number: int, credits: int = 5,
                            cmd=None, ecosystem=None, handle=None, origin: str = DEFAULT_ORIGIN,
                            status_code: int = 201) -> dict:
    """Normalize gitbills.com post-bounty JSON into gitbills-work-bill/1 (src/remote.js normalizePostedBounty)."""
    j = j if _is_obj(j) else {}
    bill_raw = j.get('bill_id')
    wb_raw = j.get('work_bill_id')
    id_raw = j.get('id')
    bill_id = (bill_raw.strip() if isinstance(bill_raw, str) and bill_raw.strip()
               else wb_raw.strip() if isinstance(wb_raw, str) and wb_raw.strip()
               else id_raw.strip() if isinstance(id_raw, str) and id_raw.strip() else '')
    st_raw = j.get('status')
    st = st_raw.strip() if isinstance(st_raw, str) and st_raw.strip() else ('created' if status_code == 201 else 'registered')
    cr_raw = j.get('credits')
    out_credits = cr_raw if isinstance(cr_raw, int) and not isinstance(cr_raw, bool) and 1 <= cr_raw <= 10000 else credits
    eco_raw = j.get('ecosystem')
    out_eco = eco_raw if isinstance(eco_raw, str) and eco_raw in POST_BOUNTY_ECOSYSTEMS else ecosystem
    cmd_raw = j.get('cmd')
    out_cmd = cmd_raw.strip() if isinstance(cmd_raw, str) and cmd_raw.strip() else cmd
    wu_raw = j.get('work_url')
    work_url = wu_raw if isinstance(wu_raw, str) and _SAFE_BADGE_URL_RE.match(wu_raw) else '%s/work' % origin
    ae_raw = j.get('already_exists')
    already_exists = ae_raw if isinstance(ae_raw, bool) else (status_code == 200)
    return {
        'protocol': POST_BOUNTY_PROTOCOL,
        'ok': True,
        'status': st,
        'bill_id': bill_id,
        'issue_url': issue_url,
        'repo': repo,
        'issue_number': issue_number,
        'credits': out_credits,
        'ecosystem': out_eco,
        'cmd': out_cmd,
        'handle': handle,
        'work_url': work_url,
        'already_exists': already_exists,
    }


def post_bounty(issue_url, credits=5, cmd=None, ecosystem=None, handle=None, origin: str = DEFAULT_ORIGIN, opener=None) -> dict:
    """Register a cross-repo Work Bill via POST ${origin}/pilot/v1/gitbills/work/register."""
    canonical_url, repo, issue_number = clean_issue_url(issue_url)
    clean_cr = clean_bounty_credits(credits)
    clean_cmd = clean_bounty_cmd(cmd)
    clean_eco = clean_bounty_ecosystem(ecosystem)
    clean_h = clean_self_vouch_handle(handle)
    base = clean_origin(origin)
    payload = {
        'issue_url': canonical_url,
        'repo': repo,
        'issue_number': issue_number,
        'credits': clean_cr,
    }
    if clean_cmd is not None:
        payload['cmd'] = clean_cmd
    if clean_eco is not None:
        payload['ecosystem'] = clean_eco
    if clean_h is not None:
        payload['handle'] = clean_h
    url = '%s/pilot/v1/gitbills/work/register' % base
    r = request_json(url, method='POST', body=json.dumps(payload, separators=(',', ':')),
                     headers={'content-type': 'application/json'}, opener=opener)
    if r['status'] < 200 or r['status'] >= 300:
        _http_fail(r['status'], urllib.parse.urlparse(url).netloc, 'post-bounty')
    if not _is_obj(r['json']):
        fail('invalid_response', 'gitbills.com answered without a JSON object.')
    return normalize_posted_bounty(
        r['json'], canonical_url, repo, issue_number, clean_cr,
        clean_cmd, clean_eco, clean_h, base, r['status'],
    )


def format_posted_bounty_terminal(b) -> str:
    """Terminal summary for a registered work bill (src/remote.js formatPostedBountyTerminal)."""
    lines = [
        'GitBills work bill: %s#%d (%d credits, %s)' % (b['repo'], b['issue_number'], b['credits'], b['status']),
        '  Bill ID: %s' % (b['bill_id'] or 'pending'),
        '  Issue: %s' % b['issue_url'],
        '  Work URL: %s' % b['work_url'],
    ]
    if b.get('ecosystem'):
        lines.append('  Ecosystem: %s' % b['ecosystem'])
    if b.get('cmd'):
        lines.append('  Verify cmd: %s' % b['cmd'])
    if b.get('handle'):
        lines.append('  Handle: %s' % b['handle'])
    return '\n'.join(lines)



# submit-work: claim a native or cross-repo /work bill with execution proof (POST ${origin}/pilot/v1/gitbills/work/submit).
SUBMIT_WORK_PROTOCOL = 'gitbills-work-claim/1'
_PR_URL_RE = re.compile(r'^https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100})/pull/([1-9][0-9]{0,9})\Z')
_WORK_BILL_ID_RE = re.compile(r'^gbw_[0-9a-f]{8,64}\Z')
_WORK_OBS_ID_RE = re.compile(r'^gbo_[0-9a-f]{8,64}\Z')


def clean_work_pr_ref(v):
    if not isinstance(v, str):
        fail('invalid_field', 'pr must be https://github.com/OWNER/REPO/pull/N or OWNER/REPO#N.')
    t = v.strip()
    m = _PR_URL_RE.match(t)
    if m:
        repo = clean_repo('%s/%s' % (m.group(1), m.group(2)))
        pr_number = int(m.group(3))
        if pr_number < 1 or pr_number > _SAFE_INT_MAX:
            fail('invalid_field', 'pr must include a positive integer pull request number.')
        return ('https://github.com/%s/pull/%d' % (repo, pr_number), '%s#%d' % (repo, pr_number), repo, pr_number)
    try:
        repo, pr_number = parse_pr_ref(t)
    except Exception:
        fail('invalid_field', 'pr must be https://github.com/OWNER/REPO/pull/N or OWNER/REPO#N.')
    return ('https://github.com/%s/pull/%d' % (repo, pr_number), '%s#%d' % (repo, pr_number), repo, pr_number)


def clean_work_bill_id(v):
    if v is None:
        return None
    if not isinstance(v, str) or not _WORK_BILL_ID_RE.match(v.strip()):
        fail('invalid_field', 'bill_id must match gbw_<8..64 lowercase hex>.')
    return v.strip()


def clean_work_observation_id(v):
    if v is None:
        return None
    if not isinstance(v, str) or not _WORK_OBS_ID_RE.match(v.strip()):
        fail('invalid_field', 'observation_id must match gbo_<8..64 lowercase hex>.')
    return v.strip()


def clean_work_summary(v):
    if v is None:
        return None
    if not isinstance(v, str):
        fail('invalid_field', 'summary must be a non-empty printable ASCII string (1 to 512 chars).')
    t = v.strip()
    if len(t) < 1 or len(t) > 512 or not _PRINTABLE_ASCII_RE.match(t):
        fail('invalid_field', 'summary must be a non-empty printable ASCII string (1 to 512 chars).')
    return t


def normalize_submitted_work(j, pr_url: str, pr_ref: str, repo: str, pr_number: int, login: str,
                             bill_id=None, issue_url=None, observation_id=None, commit_sha=None,
                             summary=None, origin: str = DEFAULT_ORIGIN, status_code: int = 201) -> dict:
    """Normalize gitbills.com submit-work JSON into gitbills-work-claim/1 (src/remote.js normalizeSubmittedWork)."""
    top = j if _is_obj(j) else {}
    c = top['claim'] if _is_obj(top.get('claim')) else top

    def pick_str(k, fallback=None):
        val = c.get(k)
        return val.strip() if isinstance(val, str) and val.strip() else fallback

    top_cid = top.get('claim_id')
    claim_id = pick_str('claim_id', top_cid.strip() if isinstance(top_cid, str) and top_cid.strip() else '')
    out_bill_id = pick_str('bill_id', bill_id)
    out_issue_url = pick_str('issue_url', issue_url)
    out_obs_id = pick_str('observation_id', observation_id)
    out_sha = pick_str('commit_sha', commit_sha)
    out_summary = pick_str('summary', summary)
    status = pick_str('status', 'proven' if status_code == 200 else 'proof_pending')
    vbb_raw = c.get('verified_by_bwrap')
    verified_by_bwrap = vbb_raw if isinstance(vbb_raw, bool) else (status == 'proven')
    pu_raw = c.get('proof_url')
    proof_url = (pu_raw if isinstance(pu_raw, str) and _SAFE_BADGE_URL_RE.match(pu_raw)
                 else ('%s/tx/%s' % (origin, out_obs_id) if out_obs_id else '%s/work' % origin))
    pas_raw = c.get('passport_url')
    passport_url = (pas_raw if isinstance(pas_raw, str) and _SAFE_BADGE_URL_RE.match(pas_raw)
                    else '%s/%s' % (origin, login))
    bs_raw = c.get('badge_svg_url')
    badge_svg_url = (bs_raw if isinstance(bs_raw, str) and _SAFE_BADGE_URL_RE.match(bs_raw)
                     else '%s/badge/contributor/%s.svg' % (origin, login))
    default_md = (
        '[![GitBills Verified Proof](%s/badge/pr/%s/%d.svg)](%s)\n'
        'Author Credibility Passport: [@%s on GitBills](%s)'
        % (origin, repo, pr_number, proof_url, login, passport_url)
    )
    umd_c = c.get('upstream_pr_markdown')
    umd_t = top.get('upstream_pr_markdown')
    upstream_md = (umd_c.strip() if isinstance(umd_c, str) and umd_c.strip()
                   else umd_t.strip() if isinstance(umd_t, str) and umd_t.strip() else default_md)
    upg_raw = top.get('upgraded')
    upgraded = upg_raw if isinstance(upg_raw, bool) else (status_code == 200)
    claim = {
        'protocol': SUBMIT_WORK_PROTOCOL,
        'claim_id': claim_id,
        'bill_id': out_bill_id,
        'issue_url': out_issue_url,
        'pr_repo': repo,
        'pr_number': pr_number,
        'pr_ref': pr_ref,
        'pr_url': pr_url,
        'commit_sha': out_sha,
        'contributor_login': login,
        'status': status,
        'verified_by_bwrap': verified_by_bwrap,
        'observation_id': out_obs_id,
        'proof_url': proof_url,
        'passport_url': passport_url,
        'badge_svg_url': badge_svg_url,
        'upstream_pr_markdown': upstream_md,
        'summary': out_summary,
    }
    return {
        'protocol': SUBMIT_WORK_PROTOCOL,
        'ok': True,
        'status': status,
        'upgraded': upgraded,
        'claim_id': claim_id,
        'bill_id': out_bill_id,
        'issue_url': out_issue_url,
        'pr_repo': repo,
        'pr_number': pr_number,
        'pr_ref': pr_ref,
        'pr_url': pr_url,
        'commit_sha': out_sha,
        'contributor_login': login,
        'verified_by_bwrap': verified_by_bwrap,
        'observation_id': out_obs_id,
        'proof_url': proof_url,
        'passport_url': passport_url,
        'badge_svg_url': badge_svg_url,
        'upstream_pr_markdown': upstream_md,
        'summary': out_summary,
        'claim': claim,
    }


def submit_work(pr_url, login, bill_id=None, issue_url=None, observation_id=None, commit_sha=None,
                summary=None, origin: str = DEFAULT_ORIGIN, opener=None) -> dict:
    """Claim a native or cross-repo Work Bill via POST ${origin}/pilot/v1/gitbills/work/submit."""
    canonical_pr_url, pr_ref, repo, pr_number = clean_work_pr_ref(pr_url)
    clean_user = clean_login(login)
    clean_bill = clean_work_bill_id(bill_id)
    clean_issue = clean_issue_url(issue_url)[0] if issue_url is not None else None
    clean_obs = clean_work_observation_id(observation_id)
    clean_commit = clean_sha(commit_sha) if commit_sha is not None else None
    clean_sum = clean_work_summary(summary)
    base = clean_origin(origin)
    payload = {
        'pr_url': canonical_pr_url,
        'contributor_login': clean_user,
    }
    if clean_bill is not None:
        payload['bill_id'] = clean_bill
    if clean_issue is not None:
        payload['issue_url'] = clean_issue
    if clean_obs is not None:
        payload['observation_id'] = clean_obs
    if clean_commit is not None:
        payload['commit_sha'] = clean_commit
    if clean_sum is not None:
        payload['summary'] = clean_sum
    url = '%s/pilot/v1/gitbills/work/submit' % base
    r = request_json(url, method='POST', body=json.dumps(payload, separators=(',', ':')),
                     headers={'content-type': 'application/json'}, opener=opener)
    if r['status'] < 200 or r['status'] >= 300:
        _http_fail(r['status'], urllib.parse.urlparse(url).netloc, 'submit-work')
    if not _is_obj(r['json']):
        fail('invalid_response', 'gitbills.com answered without a JSON object.')
    return normalize_submitted_work(
        r['json'], canonical_pr_url, pr_ref, repo, pr_number, clean_user,
        clean_bill, clean_issue, clean_obs, clean_commit, clean_sum, base, r['status'],
    )


def format_submitted_work_terminal(w) -> str:
    """Terminal summary for a submitted work claim (src/remote.js formatSubmittedWorkTerminal)."""
    lines = [
        'GitBills work claim: %s (%s)' % (w['pr_ref'], w['status']),
        '  Claim ID: %s' % (w['claim_id'] or 'pending'),
        '  Contributor: @%s' % w['contributor_login'],
        '  PR: %s' % w['pr_url'],
        '  Proof URL: %s' % w['proof_url'],
        '  Passport: %s' % w['passport_url'],
    ]
    if w.get('bill_id'):
        lines.append('  Bill ID: %s' % w['bill_id'])
    if w.get('observation_id'):
        lines.append('  Observation: %s' % w['observation_id'])
    if w.get('commit_sha'):
        lines.append('  Commit: %s' % w['commit_sha'])
    return '\n'.join(lines)


def format_submitted_work_markdown(w) -> str:
    """Markdown proof + passport badge for a submitted work claim (src/remote.js formatSubmittedWorkMarkdown)."""
    c = w.get('claim')
    if isinstance(c, dict) and isinstance(c.get('upstream_pr_markdown'), str):
        return c['upstream_pr_markdown']
    return w.get('upstream_pr_markdown') or ''


# prove-patch: pre-PR remote counterfactual sandbox patch proving (POST ${origin}/pilot/v1/gitbills/patch-proofs).
PATCH_PROOF_PROTOCOL = 'gitbills-patch-proof/1'
MAX_PATCH_DIFF_BYTES = 65_536
_PATCH_BILL_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}\Z', _A)
_PATCH_VERDICT_RE = re.compile(r'^[A-Za-z0-9_]{1,48}\Z', _A)
_PATCH_STATUS_RE = re.compile(r'^[A-Za-z0-9_]{1,32}\Z', _A)
_HEX64_RE = re.compile(r'^[0-9a-fA-F]{64}\Z', _A)


def clean_patch_bill_id(v):
    if v is None:
        return None
    if not isinstance(v, str):
        fail('invalid_field', 'bill_id must be 2 to 128 ASCII characters (letters, digits, ., _, :, -).')
    t = v.strip()
    if not _PATCH_BILL_ID_RE.match(t):
        fail('invalid_field', 'bill_id must be 2 to 128 ASCII characters (letters, digits, ., _, :, -).')
    return t


def clean_patch_test_command(v):
    if v is None:
        return None
    if not isinstance(v, str):
        fail('invalid_field', 'test_command must be a non-empty printable ASCII string (1 to 512 chars).')
    t = v.strip()
    if len(t) < 1 or len(t) > 512 or not _PRINTABLE_ASCII_RE.match(t):
        fail('invalid_field', 'test_command must be a non-empty printable ASCII string (1 to 512 chars).')
    return t


def normalize_patch_proof(j, repo: str, diff: str, base_sha=None, test_command=None, bill_id=None,
                          wait_seconds: int = 25, origin: str = DEFAULT_ORIGIN, status_code: int = 200) -> dict:
    """Normalize gitbills.com patch-proof JSON into gitbills-patch-proof/1 (src/remote.js normalizePatchProof)."""
    top = j if _is_obj(j) else {}
    p = top['patch_proof'] if _is_obj(top.get('patch_proof')) else (top['proof'] if _is_obj(top.get('proof')) else top)

    def pick_str(k, fallback=None):
        vp = p.get(k)
        if isinstance(vp, str) and vp.strip():
            return vp.strip()
        vt = top.get(k)
        if isinstance(vt, str) and vt.strip():
            return vt.strip()
        return fallback

    raw_id = pick_str('proof_id', pick_str('patch_proof_id', pick_str('id', ''))) or ''
    proof_id = display_text(raw_id, 80)
    raw_verdict = pick_str('verdict', None)
    clean_verdict = raw_verdict.lower() if (raw_verdict and _PATCH_VERDICT_RE.match(raw_verdict)) else None
    raw_status = pick_str('status', None)
    if raw_status and _PATCH_STATUS_RE.match(raw_status):
        status = raw_status.lower()
    elif clean_verdict and clean_verdict not in ('pending', 'queued', 'running'):
        status = 'completed'
    else:
        status = 'queued' if status_code in (201, 202) else 'completed'
    verdict = clean_verdict if clean_verdict is not None else (
        'pending' if status in ('queued', 'running', 'pending') else 'unknown'
    )
    out_base = _sha_of(p.get('base_sha') if p.get('base_sha') is not None else top.get('base_sha')) or base_sha
    raw_diff_hash = pick_str('diff_sha256', None)
    diff_sha256 = raw_diff_hash.lower() if (raw_diff_hash and _HEX64_RE.match(raw_diff_hash)) else sha256_hex(diff or '')
    out_cmd = pick_str('test_command', test_command)
    safe_cmd = display_text(out_cmd, 512) if out_cmd is not None else None
    out_bill = pick_str('bill_id', bill_id)
    safe_bill = display_text(out_bill, 128) if out_bill is not None else None
    raw_sandbox = pick_str('sandbox_mode', None)
    sandbox_mode = display_text(raw_sandbox, 40) if raw_sandbox is not None else None

    def _safe_exit(val):
        return val if _is_int(val) and -_SAFE_INT_MAX <= val <= _SAFE_INT_MAX else None

    fb_exit = _safe_exit(p.get('fail_before_exit'))
    if fb_exit is None and _is_obj(p.get('fail_before')):
        fb_exit = _safe_exit(p['fail_before'].get('exit_code'))
    pa_exit = _safe_exit(p.get('pass_after_exit'))
    if pa_exit is None and _is_obj(p.get('pass_after')):
        pa_exit = _safe_exit(p['pass_after'].get('exit_code'))
    raw_obs = pick_str('observation_id', None)
    obs_id = raw_obs if (raw_obs and _WORK_OBS_ID_RE.match(raw_obs)) else None
    enc_id = quote(proof_id, safe="-_.!~*'()") if proof_id else ''
    default_proof_url = ('%s/patch-proofs/%s' % (origin, enc_id) if proof_id
                         else ('%s/tx/%s' % (origin, obs_id) if obs_id else '%s/%s' % (origin, repo)))
    raw_pu = p.get('proof_url') if p.get('proof_url') is not None else top.get('proof_url')
    proof_url = _safe_badge_url(raw_pu, default_proof_url)
    default_poll_url = ('%s/pilot/v1/gitbills/patch-proofs/%s' % (origin, enc_id)) if proof_id else None
    raw_poll = p.get('poll_url') if p.get('poll_url') is not None else top.get('poll_url')
    poll_url = raw_poll if (isinstance(raw_poll, str) and _SAFE_BADGE_URL_RE.match(raw_poll)) else default_poll_url
    if fb_exit is not None or pa_exit is not None:
        fb_txt = 'not run' if fb_exit is None else ('exit %d' % fb_exit)
        pa_txt = 'not run' if pa_exit is None else ('exit %d' % pa_exit)
        exits = ' | Fail-before `%s` -> Pass-after `%s`' % (fb_txt, pa_txt)
    else:
        exits = ''
    base_bit = (' on base `%s`' % out_base[:12]) if out_base else ''
    id_bit = (' (`%s`)' % proof_id) if proof_id else ''
    default_md = '**GitBills Patch Proof (`%s`):** `%s` for `%s`%s%s%s | [Proof](%s)' % (
        PATCH_PROOF_PROTOCOL, verdict.upper(), repo, base_bit, id_bit, exits, proof_url,
    )
    server_md = pick_str('markdown_receipt', None)
    markdown_receipt = server_md if server_md is not None else default_md
    return {
        'protocol': PATCH_PROOF_PROTOCOL,
        'ok': True,
        'proof_id': proof_id,
        'status': status,
        'verdict': verdict,
        'repo': repo,
        'base_sha': out_base,
        'diff_sha256': diff_sha256,
        'test_command': safe_cmd,
        'bill_id': safe_bill,
        'wait_seconds': wait_seconds,
        'sandbox_mode': sandbox_mode,
        'fail_before_exit': fb_exit,
        'pass_after_exit': pa_exit,
        'observation_id': obs_id,
        'proof_url': proof_url,
        'poll_url': poll_url,
        'markdown_receipt': markdown_receipt,
    }


def prove_patch(repo=None, diff=None, base_sha=None, test_command=None, bill_id=None, wait_seconds=25,
                origin: str = DEFAULT_ORIGIN, request=None, opener=None) -> dict:
    """Submit a unified diff for pre-PR counterfactual sandbox proving via POST ${origin}/pilot/v1/gitbills/patch-proofs."""
    slug = clean_repo(repo)
    if not isinstance(diff, str) or js_trim(diff) == '' or '\0' in diff or has_lone_surrogate(diff):
        fail('invalid_diff', 'diff must be a non-empty unified diff string.')
    if len(diff.encode('utf-8')) > MAX_PATCH_DIFF_BYTES:
        fail('diff_too_large', 'diff must be at most %d UTF-8 bytes.' % MAX_PATCH_DIFF_BYTES)
    clean_base = None if base_sha is None else clean_sha(base_sha)
    clean_cmd = clean_patch_test_command(test_command)
    clean_bill = clean_patch_bill_id(bill_id)
    if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, int) or wait_seconds < 0 or wait_seconds > 35:
        fail('invalid_field', 'wait_seconds must be an integer from 0 to 35.')
    base = clean_origin(origin)
    payload = {'repo': slug, 'diff': diff}
    if clean_base is not None:
        payload['base_sha'] = clean_base
    if clean_cmd is not None:
        payload['test_command'] = clean_cmd
    if clean_bill is not None:
        payload['bill_id'] = clean_bill
    payload['wait_seconds'] = wait_seconds
    url = '%s/pilot/v1/gitbills/patch-proofs' % base
    timeout_s = max(15, wait_seconds + 15)
    req_fn = request or request_json
    r = req_fn(
        url,
        method='POST',
        body=json.dumps(payload, separators=(',', ':')),
        headers={'content-type': 'application/json'},
        timeout_s=timeout_s,
        opener=opener,
    )
    if r['status'] < 200 or r['status'] >= 300:
        _http_fail(r['status'], urlsplit(url).netloc, 'prove-patch')
    if not _is_obj(r['json']):
        fail('invalid_response', 'gitbills.com answered without a JSON object.')
    return normalize_patch_proof(
        r['json'], slug, diff, clean_base, clean_cmd, clean_bill, wait_seconds, base, r['status'],
    )


def format_patch_proof_terminal(r) -> str:
    """Terminal summary for a counterfactual patch proof (src/remote.js formatPatchProofTerminal)."""
    lines = [
        'GitBills patch proof: %s (%s, %s)' % (r['repo'], r['verdict'], r['status']),
        '  Proof ID: %s' % (r['proof_id'] or 'pending'),
        '  Diff SHA-256: %s' % r['diff_sha256'],
    ]
    if r.get('base_sha'):
        lines.append('  Base commit: %s' % r['base_sha'])
    if r.get('test_command'):
        lines.append('  Test command: %s' % r['test_command'])
    if r.get('fail_before_exit') is not None or r.get('pass_after_exit') is not None:
        fb = 'not run' if r.get('fail_before_exit') is None else ('exit %d' % r['fail_before_exit'])
        pa = 'not run' if r.get('pass_after_exit') is None else ('exit %d' % r['pass_after_exit'])
        lines.append('  Execution: fail-before %s -> pass-after %s' % (fb, pa))
    if r.get('bill_id'):
        lines.append('  Bill ID: %s' % r['bill_id'])
    if r.get('observation_id'):
        lines.append('  Observation: %s' % r['observation_id'])
    lines.append('  Proof URL: %s' % r['proof_url'])
    return '\n'.join(lines)


def format_patch_proof_markdown(r) -> str:
    """Markdown receipt for a counterfactual patch proof (src/remote.js formatPatchProofMarkdown)."""
    md = r.get('markdown_receipt')
    return md if isinstance(md, str) else ''


provePatch = prove_patch
normalizePatchProof = normalize_patch_proof
formatPatchProofTerminal = format_patch_proof_terminal
formatPatchProofMarkdown = format_patch_proof_markdown


def remote_options(env) -> dict:
    """The online options from GITBILLS_ORIGIN, GITBILLS_GITHUB_API and GITHUB_TOKEN or GH_TOKEN (src/remote.js)."""
    return {'origin': clean_origin(env.get('GITBILLS_ORIGIN')), 'github_api': clean_api_base(env.get('GITBILLS_GITHUB_API')),
            'token': env.get('GITHUB_TOKEN') or env.get('GH_TOKEN') or None}
