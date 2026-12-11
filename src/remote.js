// Online commands: bounded requests (no redirects, timeouts, byte caps) and views of checked fields only.
import {cleanLogin, cleanRepo, cleanSha, parsePrRef, vouchCommand} from './vouch.js';
import {DEFAULT_ORIGIN, cleanOrigin} from './preflight.js';
import {VERSION} from './version.js';
import {decodeUtf8, displayText, mdCode, fail, hasLoneSurrogate, sha256Hex, GitBillsError} from './text.js';

export const DEFAULT_GITHUB_API = 'https://api.github.com';
export const USER_AGENT = `gitbills-cli/${VERSION}`;
export const TIMEOUT_MS = 8000;
const MAX_JSON_BYTES = 2_097_152;
const SHA_RE = /^[0-9a-f]{40}$/;
const LOGIN_RE = /^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}(?:\[bot\])?$/;
const API_RE = /^https:\/\/[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:\/[A-Za-z0-9._~\/-]*)?$|^http:\/\/(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?(?:\/[A-Za-z0-9._~\/-]*)?$/;

/** The GitHub API base: https (any host, for GitHub Enterprise) or http on loopback, no trailing slash. */
export function cleanApiBase(value, fallback = DEFAULT_GITHUB_API) {
  const s = typeof value === 'string' ? value.trim().replace(/\/+$/, '') : '';
  return s && API_RE.test(s) ? s : fallback;
}

async function readCapped(res, maxBytes) {
  if (!res.body || typeof res.body.getReader !== 'function') {
    const buf = new Uint8Array(await res.arrayBuffer());
    if (buf.length > maxBytes) fail('response_too_large', `The answer is over ${maxBytes} bytes.`);
    return buf;
  }
  const reader = res.body.getReader();
  const chunks = [];
  let n = 0;
  for (;;) {
    const {done, value} = await reader.read();
    if (done) break;
    n += value.length;
    if (n > maxBytes) {
      await reader.cancel().catch(() => {});
      fail('response_too_large', `The answer is over ${maxBytes} bytes.`);
    }
    chunks.push(value);
  }
  const out = new Uint8Array(n);
  let at = 0;
  for (const c of chunks) { out.set(c, at); at += c.length; }
  return out;
}

/** One bounded request: {status, json, text}; throws timeout, network_error (redirects too) or response_too_large. */
export async function requestJson(url, {method = 'GET', body = null, headers = {}, timeoutMs = TIMEOUT_MS,
  maxBytes = MAX_JSON_BYTES, fetchImpl = globalThis.fetch} = {}) {
  const host = new URL(url).host;
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    let res;
    try {
      res = await fetchImpl(url, {method, body, redirect: 'error', signal: ctl.signal,
        headers: {'user-agent': USER_AGENT, accept: 'application/json', ...headers}});
    } catch (e) {
      if (ctl.signal.aborted) fail('timeout', `No answer from ${host} within ${timeoutMs / 1000} s.`);
      fail('network_error', `Could not reach ${host} (redirects are refused).`);
    }
    let bytes;
    try {
      bytes = await readCapped(res, maxBytes);
    } catch (e) {
      if (e instanceof GitBillsError) throw e;
      fail(ctl.signal.aborted ? 'timeout' : 'network_error', `The answer from ${host} could not be read.`);
    }
    const text = decodeUtf8(bytes);
    let json = null;
    try { json = JSON.parse(text); } catch { json = null; }
    return {status: res.status, json, text};
  } finally {
    clearTimeout(timer);
  }
}

const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
// An answer of the expected kind: its protocol (when it names one) matches, and it holds at least one expected field.
function expectShape(j, protocolRe, fields, what) {
  if ((typeof j.protocol === 'string' && !protocolRe.test(j.protocol)) || !fields.some(k => Object.hasOwn(j, k))) {
    fail('not_available', `gitbills.com has no ${what} yet.`);
  }
}
const githubHeaders = token => ({accept: 'application/vnd.github+json', 'x-github-api-version': '2022-11-28',
  ...(token ? {authorization: `Bearer ${token}`} : {})});
function httpFail(status, host, what) {
  if (status === 404) fail('not_found', `${what} was not found on ${host} (or it is private).`);
  if (status === 403 || status === 429) fail('rate_limited', `${host} refused the request (HTTP ${status}): rate limited or forbidden; retry shortly.`);
  fail('http_error', `${host} answered HTTP ${status} for ${what}.`);
}

// policy OWNER/REPO: the rules' text from GitHub (never a third party's copy), with gitbills.com's reading when it has one.
export const AGENTS_POLICY_PROTOCOL = 'gitbills-agents-policy/1';
const SERVER_RULES = [
  ['agents', v => ['welcome', 'allowed_with_preflight', 'vouch_required', 'maintainers_only'].includes(v)],
  ['max_open_prs_per_author', v => v === null || (Number.isSafeInteger(v) && v >= 1 && v <= 20)],
  ['max_diff_lines', v => v === null || (Number.isSafeInteger(v) && v >= 10 && v <= 10_000)],
  ['require_linked_issue', v => typeof v === 'boolean'],
  ['require_disclosure', v => typeof v === 'boolean'],
  ['require_tests_for_code', v => typeof v === 'boolean'],
  ['commercial_vendor_prs', v => ['allow', 'require_vouch', 'require_bond'].includes(v)],
  ['scout_vouches', v => ['allow', 'disabled'].includes(v)],
];
/** gitbills.com's gitbills-agents-policy/1 answer, checked field by field; null for anything else. */
export function normalizeServerPolicy(json, url) {
  const p = isObj(json) && json.protocol === AGENTS_POLICY_PROTOCOL && isObj(json.policy) ? json.policy : null;
  if (!p || !isObj(p.rules)) return null;
  const rules = {};
  for (const [k, ok] of SERVER_RULES) if (Object.hasOwn(p.rules, k) && ok(p.rules[k])) rules[k] = p.rules[k];
  return {
    protocol: AGENTS_POLICY_PROTOCOL,
    url,
    source: typeof p.source === 'string' && /^(?:default|prose_only|inferred_prose|explicit_section)$/.test(p.source) ? p.source : 'unknown',
    rules,
    inferred_hints: codeList(p.inferred_hints),
    parse_warnings: (Array.isArray(p.parse_warnings) ? p.parse_warnings : []).filter(isObj).slice(0, 20).map(w => ({
      line: Number.isSafeInteger(w.line) && w.line > 0 ? w.line : null,
      key: typeof w.key === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(w.key) ? w.key : null,
      reason: typeof w.reason === 'string' && /^[a-z_]{1,40}$/.test(w.reason) ? w.reason : 'unknown',
    })),
  };
}
/** The server's reading as terminal lines (rules in its own key: value form). */
export function formatServerPolicy(s) {
  if (!s) return '  gitbills.com reading (gitbills-agents-policy/1): not available';
  const v = x => (x === null ? 'null' : String(x));
  const lines = [`  gitbills.com reading (${s.protocol}): ${s.source}`];
  const rules = Object.entries(s.rules).map(([k, x]) => `${k}: ${v(x)}`);
  if (rules.length) lines.push(`    ${rules.join(', ')}`);
  if (s.inferred_hints.length) lines.push(`    In prose (advice, never enforced): ${s.inferred_hints.join(', ')}`);
  for (const w of s.parse_warnings) lines.push(`    Ignored${w.line === null ? '' : ` line ${w.line}`}${w.key === null ? '' : ` (${w.key})`}: ${w.reason}`);
  return lines.join('\n');
}

export async function fetchRemotePolicy(repo, {origin = DEFAULT_ORIGIN, githubApi = DEFAULT_GITHUB_API, token = null, fetchImpl} = {}) {
  const slug = cleanRepo(repo);
  const url = `${origin}/api/v1/policy/${slug}`;
  let server = null;
  try {
    const r = await requestJson(url, {fetchImpl, maxBytes: 524_288});
    if (r.status === 200) server = normalizeServerPolicy(r.json, url);
  } catch (e) {
    if (!(e instanceof GitBillsError)) throw e;
  }
  const t = await fetchGithubAgentsMd(slug, {githubApi, token, fetchImpl});
  return {...t, server};
}

async function fetchGithubAgentsMd(slug, {githubApi, token, fetchImpl}) {
  const api = `${githubApi}/repos/${slug}/contents/AGENTS.md`;
  const g = await requestJson(api, {fetchImpl, headers: githubHeaders(token), maxBytes: 524_288});
  if (g.status === 404) return {repo: slug, source: `https://github.com/${slug}`, text: null};
  if (g.status !== 200) httpFail(g.status, new URL(api).host, `${slug} AGENTS.md`);
  if (!isObj(g.json) || g.json.type !== 'file' || g.json.encoding !== 'base64' || typeof g.json.content !== 'string') {
    fail('invalid_response', `${slug} AGENTS.md is not a regular file on the default branch.`);
  }
  const bytes = Buffer.from(g.json.content.replace(/\s+/g, ''), 'base64');
  if (bytes.length > 262_144) fail('response_too_large', `${slug} AGENTS.md is over 262144 bytes.`);
  return {repo: slug, source: `https://github.com/${slug}/blob/HEAD/AGENTS.md`, text: decodeUtf8(bytes)};
}

// triage OWNER/REPO
export const TRIAGE_BUCKETS = Object.freeze([
  ['ready_for_review', 'Ready for review'],
  ['needs_vouch', 'Needs vouch'],
  ['batch_or_defer', 'Batch / defer'],
  ['attention_required', 'Attention required'],
]);
const BUCKET_ALIASES = {
  ready_for_review: 'ready_for_review', attention_required: 'attention_required',
  newcomers_awaiting_vouch: 'needs_vouch', needs_vouch_or_bond: 'needs_vouch', needs_vouch: 'needs_vouch',
  batch_triage_bursts_and_vendors: 'batch_or_defer', batch_or_defer: 'batch_or_defer',
};
const aliasOf = id => (typeof id === 'string' && Object.hasOwn(BUCKET_ALIASES, id) ? BUCKET_ALIASES[id] : undefined);
const prNumberOf = v => (Number.isSafeInteger(v) && v > 0 ? v : null);
const loginOf = v => {
  const s = typeof v === 'string' ? v : isObj(v) && typeof v.login === 'string' ? v.login : '';
  return LOGIN_RE.test(s) ? s : null;
};
const codeList = v => (Array.isArray(v) ? v.filter(x => typeof x === 'string' && /^[a-z0-9_]{1,64}$/.test(x)).slice(0, 8) : []);
const shaOf = v => (typeof v === 'string' && SHA_RE.test(v.toLowerCase()) ? v.toLowerCase() : null);
// Where a maintainer reads the exact commit a vouch command names (the head can move after the triage was made).
export const commitUrl = (repo, n, sha) => `https://github.com/${repo}/pull/${n}/commits/${sha}`;
const VOUCH_HINT = 'Read the commit first; gitbills vouch OWNER/REPO#N SHA --post posts only while that commit is still the head.';

/** A triage answer (gitbills.com's buckets and rows) as gitbills-triage/1: four buckets of checked rows. */
export function normalizeTriage(json, repo, sourceUrl) {
  const j = isObj(json) ? json : {};
  const buckets = Object.fromEntries(TRIAGE_BUCKETS.map(([id]) => [id, []]));
  const byNumber = new Map();
  if (isObj(j.buckets)) {
    for (const [id, list] of Object.entries(j.buckets)) {
      const b = aliasOf(id);
      if (b && Array.isArray(list)) for (const n of list) if (prNumberOf(n)) byNumber.set(n, b);
    }
  }
  const rows = Array.isArray(j.prs) ? j.prs : [];
  const seen = new Set();
  for (const row of rows.slice(0, 100)) {
    if (!isObj(row)) continue;
    const number = prNumberOf(row.pr_number ?? row.number);
    if (number === null || seen.has(number)) continue;
    const bucket = aliasOf(row.bucket) ?? byNumber.get(number);
    if (!bucket) continue;
    seen.add(number);
    const head = shaOf(row.head_sha ?? (isObj(row.head) ? row.head.sha : null));
    buckets[bucket].push({
      number,
      title: displayText(typeof row.title === 'string' ? row.title : '', 120),
      author: loginOf(row.author ?? row.user),
      reasons: [...new Set([...codeList(row.bucket_reasons ?? row.reasons ?? row.attention_reasons), ...codeList(row.queue_flags)])],
      head_sha: head,
      vouch_command: bucket === 'needs_vouch' && head ? vouchCommand(head) : null,
      commit_url: head ? commitUrl(repo, number, head) : null,
    });
  }
  for (const [n, b] of byNumber) {
    if (!seen.has(n)) buckets[b].push({number: n, title: '', author: null, reasons: [], head_sha: null, vouch_command: null, commit_url: null});
  }
  const skipped = (Array.isArray(j.skipped_too_large) ? j.skipped_too_large : [])
    .map(s => prNumberOf(isObj(s) ? s.pr_number ?? s.number : s)).filter(n => n !== null).slice(0, 50);
  const summary = isObj(j.summary) ? j.summary : {};
  const scanned = prNumberOf(summary.total_scanned) ?? Object.values(buckets).reduce((n, b) => n + b.length, 0);
  return {protocol: 'gitbills-triage/1', repo, source_url: sourceUrl, scanned, buckets, skipped_too_large: skipped};
}

export async function fetchTriage(repo, {origin = DEFAULT_ORIGIN, limit = 12, fetchImpl} = {}) {
  const slug = cleanRepo(repo);
  const post = `${origin}/pilot/v1/gate/triage-repo`;
  let r = await requestJson(post, {method: 'POST', fetchImpl, timeoutMs: 60_000,
    headers: {'content-type': 'application/json'}, body: JSON.stringify({repo: slug, limit})});
  if (r.status === 404 || r.status === 405) r = await requestJson(`${origin}/${slug}?format=json&limit=${limit}`, {fetchImpl, timeoutMs: 60_000});
  if (r.status !== 200 || !isObj(r.json)) httpFail(r.status === 200 ? 502 : r.status, new URL(origin).host, `the ${slug} triage`);
  expectShape(r.json, /triage/, ['prs', 'buckets'], `triage of ${slug}`);
  // A scan has buckets of numbers and rows; the repository page's descriptor (buckets as a list of labels) is no scan.
  if (!isObj(r.json.buckets) || !Array.isArray(r.json.prs)) fail('not_available', `gitbills.com has no triage of ${slug} yet.`);
  return normalizeTriage(r.json, slug, `${origin}/${slug}`);
}

/** Head commits for the rows in Needs vouch that came without one (GitHub's pull request API, at most `max`). */
export async function fillHeadShas(triage, {githubApi = DEFAULT_GITHUB_API, token = null, fetchImpl, max = 10} = {}) {
  const missing = triage.buckets.needs_vouch.filter(r => !r.head_sha).slice(0, max);
  await Promise.all(missing.map(async row => {
    try {
      row.head_sha = await fetchPrHead(triage.repo, row.number, {githubApi, token, fetchImpl});
      row.vouch_command = vouchCommand(row.head_sha);
      row.commit_url = commitUrl(triage.repo, row.number, row.head_sha);
    } catch { /* left without a command: gitbills receipt names the head */ }
  }));
  return triage;
}

export async function fetchPrHead(repo, number, {githubApi = DEFAULT_GITHUB_API, token = null, fetchImpl} = {}) {
  const url = `${githubApi}/repos/${cleanRepo(repo)}/pulls/${number}`;
  const r = await requestJson(url, {fetchImpl, headers: githubHeaders(token)});
  if (r.status !== 200) httpFail(r.status, new URL(url).host, `${repo}#${number}`);
  const sha = shaOf(isObj(r.json) && isObj(r.json.head) ? r.json.head.sha : null);
  if (!sha) fail('invalid_response', `${repo}#${number} came without a head commit.`);
  return sha;
}

const ghPull = (repo, n) => `https://github.com/${repo}/pull/${n}`;
export function formatTriageTerminal(t) {
  const lines = [`GitBills triage: ${t.repo}, ${t.scanned} open pull request(s) scanned`];
  for (const [id, label] of TRIAGE_BUCKETS) {
    const rows = t.buckets[id];
    lines.push(`  ${label} (${rows.length})`);
    for (const r of rows) {
      const by = r.author ? ` by @${r.author}` : '';
      const why = r.reasons.length ? ` (${r.reasons.join(', ')})` : '';
      lines.push(`    #${r.number}${r.title ? ` ${r.title}` : ''}${by}${why}`);
      if (id === 'needs_vouch') {
        lines.push(r.vouch_command ? `      ${r.vouch_command}  (commit: ${r.commit_url})` : `      gitbills receipt ${t.repo}#${r.number} (names the head commit to vouch for)`);
      }
    }
  }
  if (t.buckets.needs_vouch.some(r => r.vouch_command)) lines.push(`  ${VOUCH_HINT}`);
  if (t.skipped_too_large.length) lines.push(`  Too large to scan: ${t.skipped_too_large.map(n => `#${n}`).join(', ')}`);
  lines.push(`  Live queue: ${t.source_url}`);
  return lines.join('\n');
}

export function formatTriageMarkdown(t) {
  const out = [`### GitBills triage: ${mdCode(t.repo)}`, '', `${t.scanned} open pull request(s) scanned.`, '',
    '| Bucket | Pull requests |', '|---|---|'];
  for (const [id, label] of TRIAGE_BUCKETS) {
    const rows = t.buckets[id];
    out.push(`| ${label} (${rows.length}) | ${rows.map(r => `[#${r.number}](${ghPull(t.repo, r.number)})`).join(', ') || '-'} |`);
  }
  const vouch = t.buckets.needs_vouch.filter(r => r.vouch_command);
  if (vouch.length) {
    out.push('', `Vouch commands (a maintainer comments one after reading that exact commit). ${VOUCH_HINT}`, '');
    for (const r of vouch) out.push(`- [#${r.number}](${ghPull(t.repo, r.number)}) ${mdCode(r.title || '?', 80)}: \`${r.vouch_command}\` ([commit](${r.commit_url}))`);
  }
  const attention = t.buckets.attention_required;
  if (attention.length) {
    out.push('', 'Attention required:', '');
    for (const r of attention) out.push(`- [#${r.number}](${ghPull(t.repo, r.number)}) ${mdCode(r.title || '?', 80)}: ${r.reasons.map(x => mdCode(x)).join(', ') || 'see the receipt'}`);
  }
  if (t.skipped_too_large.length) out.push('', `Too large to scan: ${t.skipped_too_large.map(n => `[#${n}](${ghPull(t.repo, n)})`).join(', ')}`);
  out.push('', `[Live queue on GitBills](${t.source_url})`);
  return out.join('\n');
}

// receipt OWNER/REPO#N
const VERDICT_RE = /^[a-z_]{1,48}$/;
const sameOrigin = (url, origin) => typeof url === 'string' && url.startsWith(`${origin}/`) && /^[A-Za-z0-9:\/._~%?=&-]{1,400}$/.test(url);

/** A receipt answer as gitbills-receipt/1: checked fields only, URLs rebuilt from the repository and number. */
export function normalizeReceipt(json, repo, number, origin) {
  const j = isObj(json) ? json : {};
  const sec = isObj(j.security) ? j.security : {};
  const l1 = isObj(j.layer1) ? j.layer1 : isObj(j.slop) ? j.slop : {};
  const standing = isObj(j.standing) ? j.standing : {};
  const head = shaOf(j.head_sha);
  const verdict = typeof j.verdict === 'string' && VERDICT_RE.test(j.verdict) ? j.verdict : 'unknown';
  const open = j.state === 'open' && j.merged !== true;
  const receiptUrl = `${origin}/${repo}/pull/${number}`;
  return {
    protocol: 'gitbills-receipt/1',
    repo,
    pr_number: number,
    receipt_url: receiptUrl,
    pr_url: ghPull(repo, number),
    verdict,
    verdict_label: displayText(typeof j.verdict_label === 'string' ? j.verdict_label : '', 80),
    reasons: codeList(j.attention_reasons),
    state: j.merged === true ? 'merged' : typeof j.state === 'string' && /^(?:open|closed)$/.test(j.state) ? j.state : 'unknown',
    title: displayText(typeof j.title === 'string' ? j.title : '', 120),
    author: loginOf(j.author),
    head_sha: head,
    risk_grade: typeof sec.risk_grade === 'string' && /^[A-F]$/.test(sec.risk_grade) ? sec.risk_grade : '?',
    signal_count: prNumberOf(sec.signal_count) ?? 0,
    slop_score: Number.isSafeInteger(l1.score) ? l1.score : null,
    standing: displayText(typeof standing.label === 'string' ? standing.label : typeof j.standing === 'string' ? j.standing : '', 60),
    vouch_command: open && head && verdict === 'awaiting_maintainer_vouch' ? vouchCommand(head) : null,
    commit_url: head ? commitUrl(repo, number, head) : null,
    badge_svg_url: `${origin}/og/pr/${repo}/${number}.svg`,
    badge_png_url: sameOrigin(j.og_png_url, origin) ? j.og_png_url
      : sameOrigin(j.badge_png_url, origin) ? j.badge_png_url
      : sameOrigin(j.og_image_url, origin) ? j.og_image_url : null,
  };
}

export async function fetchReceipt(repo, number, {origin = DEFAULT_ORIGIN, fetchImpl} = {}) {
  const slug = cleanRepo(repo);
  const url = `${origin}/${slug}/pull/${number}?format=json`;
  const r = await requestJson(url, {fetchImpl, timeoutMs: 30_000});
  if (r.status !== 200 || !isObj(r.json)) httpFail(r.status === 200 ? 502 : r.status, new URL(origin).host, `${slug}#${number}`);
  expectShape(r.json, /receipt/, ['verdict'], `receipt for ${slug}#${number}`);
  return normalizeReceipt(r.json, slug, number, origin);
}

const badgeMarkdown = r => [`[![GitBills receipt](${r.badge_svg_url})](${r.receipt_url})`,
  ...(r.badge_png_url ? [`[![GitBills receipt](${r.badge_png_url})](${r.receipt_url})`] : [])];
export function formatReceiptTerminal(r) {
  const lines = [`GitBills receipt: ${r.repo}#${r.pr_number} (${r.state})${r.title ? ` ${r.title}` : ''}`,
    `  Verdict: ${r.verdict}${r.verdict_label ? ` (${r.verdict_label})` : ''}${r.reasons.length ? `: ${r.reasons.join(', ')}` : ''}`,
    `  Head commit: ${r.head_sha ?? 'unknown'}${r.author ? `, author @${r.author}` : ''}`,
    `  Security grade ${r.risk_grade} (${r.signal_count} signal(s)); slop ${r.slop_score ?? '?'}/100${r.standing ? `; standing: ${r.standing}` : ''}`];
  if (r.vouch_command) {
    lines.push(`  Vouch (maintainers, after reading ${r.commit_url}): ${r.vouch_command}`,
      `  Or run gitbills vouch ${r.repo}#${r.pr_number} ${r.head_sha} --post: it posts only while that commit is still the head.`);
  }
  lines.push(`  Receipt: ${r.receipt_url}`);
  for (const b of badgeMarkdown(r)) lines.push(`  Badge: ${b}`);
  return lines.join('\n');
}
export function formatReceiptMarkdown(r) {
  const parts = [
    ...(r.head_sha ? [`commit \`${r.head_sha.slice(0, 12)}\``] : []),
    `Security \`${r.risk_grade}\` (${r.signal_count} signal${r.signal_count === 1 ? '' : 's'})`,
    ...(r.slop_score === null ? [] : [`Tripwire \`${r.slop_score}/100\``]),
    ...(r.standing ? [`Standing ${mdCode(r.standing, 60)}`] : []),
    `[${r.repo}#${r.pr_number}](${r.receipt_url})`,
  ];
  return `**GitBills PR Receipt (\`${r.verdict}\`):** ${parts.join(' | ')}`;
}

// standing LOGIN: GitHub's counts, and gitbills.com's gitbills-standing/1 passport (counts of commit-pinned records).
export const STANDING_PROTOCOL = 'gitbills-standing/1';
// gitbills.com's breaker: 3 or more judged avals and over 22% rejected as slop (rejected * 10,000 > judged * 2,200).
export const BREAKER = Object.freeze({threshold_pct: 22, min_judged: 3});
/** The breaker from the counts: {status: tripped | clear | warming_up | unknown, adverse_pct}. */
export function breakerHealth(judged, rejected) {
  if (!Number.isSafeInteger(judged) || !Number.isSafeInteger(rejected) || judged < 0 || rejected < 0 || rejected > judged) {
    return {status: 'unknown', adverse_pct: null};
  }
  const pct = judged ? Math.round((rejected / judged) * 1000) / 10 : 0;
  if (judged < BREAKER.min_judged) return {status: 'warming_up', adverse_pct: pct};
  return {status: rejected * 10_000 > judged * BREAKER.threshold_pct * 100 ? 'tripped' : 'clear', adverse_pct: pct};
}
const count = v => (Number.isSafeInteger(v) && v >= 0 ? v : null);
const rate = v => (typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1 ? v : null);
function recordRef(x) {
  const n = prNumberOf(x.pr_number);
  try { return n && typeof x.repo === 'string' ? `${cleanRepo(x.repo)}#${n}` : null; } catch { return null; }
}

/** A passport as the CLI's gitbills-standing/1 view: checked counts, and the breaker as gitbills.com and the counts see it. */
export function normalizeStanding(json, login, origin) {
  const j = isObj(json) ? json : {};
  const st = isObj(j.stats) ? j.stats : {};
  const cb = isObj(j.circuit_breaker) ? j.circuit_breaker : {};
  const records = k => (Array.isArray(j[k]) ? j[k] : []).filter(isObj);
  const merged = count(st.scouted_merged_prs), rejected = count(st.scouted_rejected_prs);
  const judged = merged !== null && rejected !== null ? merged + rejected : null;
  const local = breakerHealth(judged, rejected);
  return {
    protocol: STANDING_PROTOCOL,
    login,
    profile_url: `${origin}/contributors/${login}`,
    known: typeof j.known === 'boolean' ? j.known : null,
    merged_prs: count(st.merged_prs) ?? records('merge_receipts').length,
    recent_receipts: records('merge_receipts').map(recordRef).filter(Boolean).slice(0, 5),
    scout: {merged, rejected, judged},
    recent_avals: records('scout_avals').map(a => {
      const ref = recordRef(a);
      return ref && typeof a.status === 'string' && /^[a-z_]{1,32}$/.test(a.status) ? `${ref} ${a.status}` : ref;
    }).filter(Boolean).slice(0, 5),
    vouch_line_capacity: count(j.vouch_line_capacity),
    circuit_breaker: {server: typeof cb.tripped === 'boolean' ? (cb.tripped ? 'tripped' : 'clear') : null, local: local.status,
      adverse_rate: rate(st.adverse_rate) ?? rate(cb.adverse_rate), adverse_pct: local.adverse_pct, ...BREAKER},
  };
}

// The CLI's view: pull requests on GitHub outside the login's own repositories, beside the passport.
export const STANDING_VIEW = 'gitbills-standing/2';
/** Merge rate (half up, 4 places; null with none resolved), burst warning and tier from the counts. */
export function standingTier(merged, closedUnmerged, recent7d) {
  const resolved = merged + closedUnmerged;
  const bp = resolved ? Math.floor((merged * 20_000 + resolved) / (resolved * 2)) : null;
  const burst = recent7d >= 15 && (bp === null || bp < 2500);
  return {tier: merged >= 5 && bp >= 7000 && !burst ? 'proven_contributor'
    : burst || (resolved >= 5 && bp < 2500) ? 'high_volume_low_merge'
    : merged >= 1 ? 'emerging_contributor' : 'newcomer',
  external_merge_rate: bp === null ? null : bp / 10_000, burst_warning: burst};
}

/** GitHub's search (`now`, in ms, ends the 7-day window) and the passport (null when there is none). */
export async function fetchStanding(login, {origin = DEFAULT_ORIGIN, githubApi = DEFAULT_GITHUB_API, token = null, fetchImpl,
  now = Date.now()} = {}) {
  const who = cleanLogin(login), ext = `author:${who} -user:${who}`;
  const search = async (q, n = 1) => {
    const url = `${githubApi}/search/issues?q=${encodeURIComponent(`is:pr ${q}`)}&per_page=${n}${n > 1 ? '&sort=created&order=desc' : ''}`;
    const r = await requestJson(url, {fetchImpl, headers: githubHeaders(token), maxBytes: 4_194_304});
    if (r.status === 422) fail('not_found', `@${who} was not found on GitHub.`);
    if (r.status !== 200) httpFail(r.status, new URL(url).host, 'the pull request search');
    if (!isObj(r.json) || count(r.json.total_count) === null) fail('invalid_response', 'GitHub search answered without a total_count.');
    return r.json;
  };
  // Only a passport counts: the same path once answered with the repository page's descriptor, which is no standing.
  const passport = requestJson(`${origin}/contributors/${who}?format=json`, {fetchImpl, timeoutMs: 30_000}).then(r => (r.status === 200
    && isObj(r.json) && r.json.protocol === STANDING_PROTOCOL && isObj(r.json.stats) ? normalizeStanding(r.json, who, origin) : null), () => null);
  const [m, c, w] = (await Promise.allSettled([search(`is:merged ${ext}`, 50), search(`is:closed is:unmerged ${ext}`),
    search(`${ext} created:>=${new Date(now - 604_800_000).toISOString().slice(0, 19)}+00:00`)]))
    .map(r => { if (r.status === 'rejected') throw r.reason; return r.value; });
  const tally = new Map();
  for (const it of (Array.isArray(m.items) ? m.items : []).slice(0, 50)) {
    const u = isObj(it) ? it.repository_url : null;
    try { const r = cleanRepo(typeof u === 'string' ? u.split('/repos/').pop() : ''); tally.set(r, (tally.get(r) ?? 0) + 1); } catch { /* none */ }
  }
  const t = standingTier(m.total_count, c.total_count, w.total_count);
  return {protocol: STANDING_VIEW, login: who, profile_url: `${origin}/contributors/${who}`, tier: t.tier,
    external_merged: m.total_count, external_closed_unmerged: c.total_count, external_merge_rate: t.external_merge_rate,
    recent_7d_prs: w.total_count, burst_warning: t.burst_warning,
    top_repos: [...tally].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, 5).map(([repo, n]) => ({repo, merged: n})),
    incomplete_results: [m, c, w].some(j => j.incomplete_results === true), passport: await passport};
}

const counts = s => `${s.external_merged} pull request(s) merged and ${s.external_closed_unmerged} closed unmerged outside their own `
  + `repositories (${s.external_merge_rate === null ? 'no merge rate yet' : `merge rate ${s.external_merge_rate}`}), ${s.recent_7d_prs} opened in 7 days`;
export function formatStandingTerminal(s) {
  const lines = [`GitBills standing: @${s.login}: ${s.tier}`, `  GitHub: ${counts(s)}`];
  if (s.top_repos.length) lines.push(`  Merged into: ${s.top_repos.map(r => `${r.repo} (${r.merged})`).join(', ')}`);
  if (s.burst_warning) lines.push('  Burst warning: 15 or more in 7 days at a merge rate under 0.25');
  const p = s.passport;
  if (!p) lines.push('  gitbills.com passport: not available yet');
  else {
    const n = v => (v === null ? '?' : String(v));
    const cb = p.circuit_breaker, sc = p.scout;
    const shown = cb.server ?? (cb.local === 'warming_up' ? 'clear' : cb.local);
    const differs = cb.server !== null && cb.local !== 'unknown' && (cb.server === 'tripped') !== (cb.local === 'tripped');
    const recent = list => (list.length ? ` (recent: ${list.join(', ')})` : '');
    lines.push(`  gitbills.com passport${p.known === false ? ' (no record yet: every count starts at 0)' : ''}:`,
      `  Verified merge receipts: ${p.merged_prs}${recent(p.recent_receipts)}`,
      `  Scout avals: ${n(sc.merged)} merged, ${n(sc.rejected)} rejected as slop${recent(p.recent_avals)}; vouch line ${n(p.vouch_line_capacity)}`,
      `  Circuit breaker: ${shown}${cb.server === null ? ' (from the counts)' : ''}${differs ? `; the counts here say ${cb.local}` : ''} (`
        + `${cb.adverse_pct === null ? 'adverse rate unknown' : `${cb.adverse_pct}% of ${n(sc.judged)} judged avals rejected as slop`}; trips above ${cb.threshold_pct}% once ${cb.min_judged} are judged)`);
  }
  lines.push(`  Profile: ${s.profile_url}`);
  return lines.join('\n');
}

/** Two Markdown lines for a pull request description. */
export function formatStandingMarkdown(s) {
  const top = s.top_repos.map(r => `\`${r.repo}\` (${r.merged})`).join(', ');
  return `**GitBills standing:** \`${s.login}\` is \`${s.tier}\`${s.burst_warning ? ' (**burst warning**)' : ''}: ${counts(s)}.\n`
    + `${top ? `Merged into ${top}. ` : ''}From public GitHub data: [Contributor Passport](${s.profile_url})`;
}

// passport LOGIN: gitbills.com Verified Contributor Credibility Passport (GET ${origin}/${login}?format=json).
export const PASSPORT_PROTOCOL = 'gitbills-passport/1';
const safeBadgeUrl = (v, fallback) => (typeof v === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(v) ? v : fallback);

/** Normalize gitbills.com's contributor passport JSON into a stable gitbills-passport/1 object. */
export function normalizePassport(json, login, origin = DEFAULT_ORIGIN) {
  const j = isObj(json) ? json : {};
  const st = isObj(j.stats) ? j.stats : {};
  const records = k => (Array.isArray(j[k]) ? j[k] : []).filter(isObj);
  const passportUrl = `${origin}/${login}`;
  const badgeUrl = safeBadgeUrl(j.passport_badge_url, `${origin}/badge/contributor/${login}.svg`);
  const badgeMd = `[![GitBills Credibility Passport](${badgeUrl})](${passportUrl})`;
  const bound = typeof j.github_bound === 'boolean' ? j.github_bound
    : Boolean(isObj(j.github_binding) && typeof j.github_binding.pubkey === 'string' && j.github_binding.pubkey.length > 0);
  const proofs = count(j.verified_proofs_count) ?? 0;
  const merged = count(st.merged_prs) ?? records('merge_receipts').length;
  return {
    protocol: PASSPORT_PROTOCOL,
    login,
    passport_url: passportUrl,
    json_url: `${passportUrl}?format=json`,
    known: typeof j.known === 'boolean' ? j.known : null,
    github_bound: bound,
    verified_proofs_count: proofs,
    merged_prs: merged,
    passport_badge_url: badgeUrl,
    passport_badge_markdown: badgeMd,
  };
}

/** Fetch a contributor's verified credibility passport from GET ${origin}/${login}?format=json. */
export async function fetchPassport(login, {origin = DEFAULT_ORIGIN, fetchImpl} = {}) {
  const who = cleanLogin(login);
  const base = cleanOrigin(origin);
  const url = `${base}/contributors/${who}?format=json`;
  const r = await requestJson(url, {fetchImpl});
  if (r.status === 404) fail('not_found', `No GitBills passport was found for @${who}.`);
  if (r.status !== 200) httpFail(r.status, new URL(url).host, 'the contributor passport');
  if (!isObj(r.json)) fail('invalid_response', 'gitbills.com answered without a JSON object.');
  return normalizePassport(r.json, who, base);
}

/** Terminal summary for a contributor credibility passport. */
export function formatPassportTerminal(p) {
  return [
    `GitBills passport: @${p.login}`,
    `  GitHub bound: ${p.github_bound ? 'yes' : 'no'}`,
    `  Verified proofs: ${p.verified_proofs_count}`,
    `  Verified merge receipts: ${p.merged_prs}`,
    `  Passport: ${p.passport_url}`,
    `  Badge: ${p.passport_badge_url}`,
  ].join('\n');
}

/** Ready-to-paste README shield Markdown plus bound/proof summary. */
export function formatPassportMarkdown(p) {
  return `${p.passport_badge_markdown}\n`
    + `GitBills Credibility Passport for \`${p.login}\`: GitHub bound (${p.github_bound ? 'yes' : 'no'}), `
    + `${p.verified_proofs_count} verified proof(s), ${p.merged_prs} verified merge receipt(s).`;
}


// self-vouch: zero-capital Suffolk PR vouching (POST ${origin}/pilot/v1/gitbills/self-vouch).
export const SELF_VOUCH_PROTOCOL = 'gitbills-self-vouch/1';

export function cleanClearingTx(v) {
  if (typeof v !== 'string' || !/^[0-9a-f]{8,64}$/.test(v)) {
    fail('invalid_field', 'clearing_tx_id must be 8 to 64 lowercase hexadecimal characters.');
  }
  return v;
}

export function cleanSelfVouchHandle(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$/.test(v)) {
    fail('invalid_field', 'handle must be 2 to 32 ASCII characters (letters, digits, ., _, -).');
  }
  return v;
}

export function normalizeSelfVouch(json, {prRef, txId, login, handle = null, origin = DEFAULT_ORIGIN}) {
  const j = isObj(json) ? json : {};
  const svId = typeof j.self_vouch_id === 'string' && j.self_vouch_id.trim()
    ? j.self_vouch_id.trim()
    : typeof j.id === 'string' && j.id.trim() ? j.id.trim() : '';
  const txUrl = typeof j.tx_url === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(j.tx_url)
    ? j.tx_url
    : `${origin}/clearing/${txId}`;
  const shortTx = typeof j.short_tx === 'string' && /^[0-9a-f]{8,64}$/.test(j.short_tx)
    ? j.short_tx
    : txId.slice(0, 16);
  const commentLine = typeof j.comment_line === 'string' && j.comment_line.trim()
    ? j.comment_line.trim()
    : `GitBills-Clearing-Tx: ${shortTx}`;
  return {
    protocol: SELF_VOUCH_PROTOCOL,
    pr_ref: prRef,
    clearing_tx_id: txId,
    github_login: login,
    handle,
    self_vouch_id: svId,
    tx_url: txUrl,
    short_tx: shortTx,
    comment_line: commentLine,
  };
}

export async function postSelfVouch({prRef, clearingTxId, githubLogin, handle = null, origin = DEFAULT_ORIGIN, fetchImpl} = {}) {
  const parsed = parsePrRef(prRef);
  const canonicalPr = `${parsed.repo}#${parsed.number}`;
  const txId = cleanClearingTx(clearingTxId);
  const login = cleanLogin(githubLogin);
  const cleanH = cleanSelfVouchHandle(handle);
  const base = cleanOrigin(origin);
  const payload = {pr_ref: canonicalPr, clearing_tx_id: txId, github_login: login};
  if (cleanH !== null) payload.handle = cleanH;
  const url = `${base}/pilot/v1/gitbills/self-vouch`;
  const r = await requestJson(url, {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: {'content-type': 'application/json'},
    fetchImpl,
  });
  if (r.status < 200 || r.status >= 300) httpFail(r.status, new URL(url).host, 'self-vouch');
  if (!isObj(r.json)) fail('invalid_response', 'gitbills.com answered without a JSON object.');
  return normalizeSelfVouch(r.json, {prRef: canonicalPr, txId, login, handle: cleanH, origin: base});
}

export function formatSelfVouchTerminal(v) {
  return [
    `GitBills self-vouch: ${v.pr_ref} (@${v.github_login})`,
    `  Self-vouch ID: ${v.self_vouch_id || 'pending'}`,
    `  Tx URL: ${v.tx_url}`,
    `  Comment: ${v.comment_line}`,
  ].join('\n');
}

export const WORK_PROTOCOL = 'gitbills-work/1';

/** Normalize gitbills.com's /work.json response into a stable gitbills-work/1 object. */
export function normalizeWork(json, {repo = null, limit = 25, origin = DEFAULT_ORIGIN, url = null} = {}) {
  const rawList = Array.isArray(json) ? json
    : isObj(json) ? (Array.isArray(json.items) ? json.items : Array.isArray(json.bounties) ? json.bounties
      : Array.isArray(json.work) ? json.work : Array.isArray(json.bills) ? json.bills : []) : [];
  const items = [];
  for (const x of rawList) {
    if (!isObj(x)) continue;
    const itemRepo = typeof x.repo === 'string' && x.repo.trim() ? x.repo.trim().toLowerCase()
      : typeof x.repository === 'string' && x.repository.trim() ? x.repository.trim().toLowerCase() : '';
    const num = count(x.number) ?? count(x.issue_number) ?? count(x.issue) ?? null;
    const ref = typeof x.ref === 'string' && x.ref.trim() ? displayText(x.ref.trim(), 120)
      : itemRepo && num !== null ? `${itemRepo}#${num}` : itemRepo;
    const title = displayText(typeof x.title === 'string' ? x.title : '', 140);
    const credits = count(x.reward_credits);
    const reward = typeof x.reward === 'string' && x.reward.trim() ? displayText(x.reward.trim(), 40)
      : typeof x.reward_text === 'string' && x.reward_text.trim() ? displayText(x.reward_text.trim(), 40)
      : credits !== null ? `${credits} Credits`
      : typeof x.reward_usd === 'number' && Number.isFinite(x.reward_usd) && x.reward_usd >= 0 ? `$${x.reward_usd}` : '';
    const ecosystem = displayText(typeof x.ecosystem === 'string' ? x.ecosystem
      : typeof x.language === 'string' ? x.language : '', 40);
    const fallbackUrl = itemRepo && num !== null ? `https://github.com/${itemRepo}/issues/${num}` : '';
    const itemUrl = safeBadgeUrl(x.url, safeBadgeUrl(x.html_url, fallbackUrl));
    items.push({ref, repo: itemRepo, number: num, title, reward, ecosystem, url: itemUrl});
    if (items.length >= limit) break;
  }
  return {
    protocol: WORK_PROTOCOL,
    origin,
    url: url || `${origin}/work.json`,
    repo,
    limit,
    count: items.length,
    items,
  };
}

/** Fetch open verified work / bounty bills from GET ${origin}/work.json. */
export async function fetchWork({repo = null, limit = 25, origin = DEFAULT_ORIGIN, fetchImpl} = {}) {
  const slug = repo === null || repo === undefined ? null : cleanRepo(repo);
  if (!(Number.isSafeInteger(limit) && limit >= 1 && limit <= 100)) {
    fail('invalid_field', 'limit must be an integer from 1 to 100.');
  }
  const base = cleanOrigin(origin);
  const qs = slug ? `repo=${encodeURIComponent(slug)}&limit=${limit}` : `limit=${limit}`;
  const url = `${base}/work.json?${qs}`;
  const r = await requestJson(url, {fetchImpl});
  if (r.status !== 200) httpFail(r.status, new URL(url).host, 'the work board');
  if (r.json === null || typeof r.json !== 'object') fail('invalid_response', 'gitbills.com answered without JSON.');
  return normalizeWork(r.json, {repo: slug, limit, origin: base, url});
}

/** Terminal listing for open GitBills work bills. */
export function formatWorkTerminal(w) {
  const header = `GitBills work (${w.count} open bill${w.count === 1 ? '' : 's'}${w.repo ? ` for ${w.repo}` : ''})`;
  if (!w.items.length) return `${header}\n  No open bills found.`;
  const lines = [header];
  for (const it of w.items) {
    lines.push(`  ${it.ref || it.repo || '-'} | ${it.reward || '-'} | ${it.ecosystem || '-'} | ${it.title}${it.url ? ` (${it.url})` : ''}`);
  }
  return lines.join('\n');
}

/** Shareable Markdown table for open GitBills work bills. */
export function formatWorkMarkdown(w) {
  if (!w.items.length) return 'No open GitBills work bills found.';
  const esc = s => String(s ?? '').replace(/\|/g, '\\|');
  const lines = [
    '| Bill | Reward | Ecosystem | Title |',
    '| --- | --- | --- | --- |',
  ];
  for (const it of w.items) {
    const label = esc(it.ref || it.repo || '-');
    const bill = it.url ? `[${label}](${it.url})` : label;
    lines.push(`| ${bill} | ${esc(it.reward || '-')} | ${esc(it.ecosystem || '-')} | ${esc(it.title)} |`);
  }
  return lines.join('\n');
}


// post-bounty: permissionless cross-repo Work Bill syndication (POST ${origin}/pilot/v1/gitbills/work/register).
export const POST_BOUNTY_PROTOCOL = 'gitbills-work-bill/1';
export const POST_BOUNTY_ECOSYSTEMS = Object.freeze(['python', 'js', 'ts', 'go', 'rust', 'js+python', 'lua', 'other']);
const ISSUE_URL_RE = /^https:\/\/github\.com\/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))\/([A-Za-z0-9._-]{1,100})\/issues\/([1-9][0-9]{0,9})$/;

export function cleanIssueUrl(v) {
  if (typeof v !== 'string') fail('invalid_field', 'issue_url must match https://github.com/OWNER/REPO/issues/N.');
  const m = ISSUE_URL_RE.exec(v.trim());
  if (!m) fail('invalid_field', 'issue_url must match https://github.com/OWNER/REPO/issues/N.');
  const repo = cleanRepo(`${m[1]}/${m[2]}`);
  const issueNumber = Number(m[3]);
  if (!Number.isSafeInteger(issueNumber) || issueNumber < 1) {
    fail('invalid_field', 'issue_url must include a positive integer issue number.');
  }
  return {issueUrl: `https://github.com/${repo}/issues/${issueNumber}`, repo, issueNumber};
}

export function cleanBountyCredits(v) {
  if (v === null || v === undefined || v === '') return 5;
  if (typeof v === 'boolean') fail('invalid_field', 'credits must be an integer between 1 and 10000.');
  const n = typeof v === 'number' ? v : (typeof v === 'string' && /^[0-9]+$/.test(v.trim()) ? Number(v.trim()) : NaN);
  if (!Number.isSafeInteger(n) || n < 1 || n > 10000) {
    fail('invalid_field', 'credits must be an integer between 1 and 10000.');
  }
  return n;
}

export function cleanBountyEcosystem(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string' || !POST_BOUNTY_ECOSYSTEMS.includes(v)) {
    fail('invalid_field', `ecosystem must be one of: ${POST_BOUNTY_ECOSYSTEMS.join(', ')}.`);
  }
  return v;
}

export function cleanBountyCmd(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string') fail('invalid_field', 'cmd must be a non-empty printable ASCII string (1 to 512 chars).');
  const t = v.trim();
  if (t.length < 1 || t.length > 512 || !/^[\x20-\x7e]+$/.test(t)) {
    fail('invalid_field', 'cmd must be a non-empty printable ASCII string (1 to 512 chars).');
  }
  return t;
}

export function normalizePostedBounty(json, {issueUrl, repo, issueNumber, credits = 5, cmd = null, ecosystem = null, handle = null, origin = DEFAULT_ORIGIN, statusCode = 201}) {
  const j = isObj(json) ? json : {};
  const billId = typeof j.bill_id === 'string' && j.bill_id.trim()
    ? j.bill_id.trim()
    : typeof j.work_bill_id === 'string' && j.work_bill_id.trim()
      ? j.work_bill_id.trim()
      : typeof j.id === 'string' && j.id.trim() ? j.id.trim() : '';
  const st = typeof j.status === 'string' && j.status.trim()
    ? j.status.trim()
    : statusCode === 201 ? 'created' : 'registered';
  const outCredits = Number.isSafeInteger(j.credits) && j.credits >= 1 && j.credits <= 10000 ? j.credits : credits;
  const outEco = typeof j.ecosystem === 'string' && POST_BOUNTY_ECOSYSTEMS.includes(j.ecosystem) ? j.ecosystem : ecosystem;
  const outCmd = typeof j.cmd === 'string' && j.cmd.trim() ? j.cmd.trim() : cmd;
  const workUrl = typeof j.work_url === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(j.work_url)
    ? j.work_url
    : `${origin}/work`;
  const alreadyExists = typeof j.already_exists === 'boolean' ? j.already_exists : statusCode === 200;
  return {
    protocol: POST_BOUNTY_PROTOCOL,
    ok: true,
    status: st,
    bill_id: billId,
    issue_url: issueUrl,
    repo,
    issue_number: issueNumber,
    credits: outCredits,
    ecosystem: outEco,
    cmd: outCmd,
    handle,
    work_url: workUrl,
    already_exists: alreadyExists,
  };
}

export async function postBounty({issueUrl, credits = 5, cmd = null, ecosystem = null, handle = null, origin = DEFAULT_ORIGIN, fetchImpl} = {}) {
  const parsed = cleanIssueUrl(issueUrl);
  const cleanCr = cleanBountyCredits(credits);
  const cleanCmd = cleanBountyCmd(cmd);
  const cleanEco = cleanBountyEcosystem(ecosystem);
  const cleanH = cleanSelfVouchHandle(handle);
  const base = cleanOrigin(origin);
  const payload = {
    issue_url: parsed.issueUrl,
    repo: parsed.repo,
    issue_number: parsed.issueNumber,
    credits: cleanCr,
  };
  if (cleanCmd !== null) payload.cmd = cleanCmd;
  if (cleanEco !== null) payload.ecosystem = cleanEco;
  if (cleanH !== null) payload.handle = cleanH;
  const url = `${base}/pilot/v1/gitbills/work/register`;
  const r = await requestJson(url, {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: {'content-type': 'application/json'},
    fetchImpl,
  });
  if (r.status < 200 || r.status >= 300) httpFail(r.status, new URL(url).host, 'post-bounty');
  if (!isObj(r.json)) fail('invalid_response', 'gitbills.com answered without a JSON object.');
  return normalizePostedBounty(r.json, {
    issueUrl: parsed.issueUrl,
    repo: parsed.repo,
    issueNumber: parsed.issueNumber,
    credits: cleanCr,
    cmd: cleanCmd,
    ecosystem: cleanEco,
    handle: cleanH,
    origin: base,
    statusCode: r.status,
  });
}

export function formatPostedBountyTerminal(b) {
  const lines = [
    `GitBills work bill: ${b.repo}#${b.issue_number} (${b.credits} credits, ${b.status})`,
    `  Bill ID: ${b.bill_id || 'pending'}`,
    `  Issue: ${b.issue_url}`,
    `  Work URL: ${b.work_url}`,
  ];
  if (b.ecosystem) lines.push(`  Ecosystem: ${b.ecosystem}`);
  if (b.cmd) lines.push(`  Verify cmd: ${b.cmd}`);
  if (b.handle) lines.push(`  Handle: ${b.handle}`);
  return lines.join('\n');
}


// submit-work: claim a native or cross-repo /work bill with execution proof (POST ${origin}/pilot/v1/gitbills/work/submit).
export const SUBMIT_WORK_PROTOCOL = 'gitbills-work-claim/1';
const PR_URL_RE = /^https:\/\/github\.com\/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))\/([A-Za-z0-9._-]{1,100})\/pull\/([1-9][0-9]{0,9})$/;
const WORK_BILL_ID_RE = /^gbw_[0-9a-f]{8,64}$/;
const WORK_OBS_ID_RE = /^gbo_[0-9a-f]{8,64}$/;

export function cleanWorkPrRef(v) {
  if (typeof v !== 'string') fail('invalid_field', 'pr must be https://github.com/OWNER/REPO/pull/N or OWNER/REPO#N.');
  const t = v.trim();
  const m = PR_URL_RE.exec(t);
  if (m) {
    const repo = cleanRepo(`${m[1]}/${m[2]}`);
    const prNumber = Number(m[3]);
    if (!Number.isSafeInteger(prNumber) || prNumber < 1) {
      fail('invalid_field', 'pr must include a positive integer pull request number.');
    }
    return {prUrl: `https://github.com/${repo}/pull/${prNumber}`, prRef: `${repo}#${prNumber}`, repo, prNumber};
  }
  let parsed;
  try {
    parsed = parsePrRef(t);
  } catch {
    fail('invalid_field', 'pr must be https://github.com/OWNER/REPO/pull/N or OWNER/REPO#N.');
  }
  return {
    prUrl: `https://github.com/${parsed.repo}/pull/${parsed.number}`,
    prRef: `${parsed.repo}#${parsed.number}`,
    repo: parsed.repo,
    prNumber: parsed.number,
  };
}

export function cleanWorkBillId(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string' || !WORK_BILL_ID_RE.test(v.trim())) {
    fail('invalid_field', 'bill_id must match gbw_<8..64 lowercase hex>.');
  }
  return v.trim();
}

export function cleanWorkObservationId(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string' || !WORK_OBS_ID_RE.test(v.trim())) {
    fail('invalid_field', 'observation_id must match gbo_<8..64 lowercase hex>.');
  }
  return v.trim();
}

export function cleanWorkSummary(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string') fail('invalid_field', 'summary must be a non-empty printable ASCII string (1 to 512 chars).');
  const t = v.trim();
  if (t.length < 1 || t.length > 512 || !/^[\x20-\x7e]+$/.test(t)) {
    fail('invalid_field', 'summary must be a non-empty printable ASCII string (1 to 512 chars).');
  }
  return t;
}

export function normalizeSubmittedWork(json, {prUrl, prRef, repo, prNumber, login, billId = null, issueUrl = null, observationId = null, commitSha = null, summary = null, origin = DEFAULT_ORIGIN, statusCode = 201}) {
  const top = isObj(json) ? json : {};
  const c = isObj(top.claim) ? top.claim : top;
  const pickStr = (k, fallback = null) => (typeof c[k] === 'string' && c[k].trim() ? c[k].trim() : fallback);
  const claimId = pickStr('claim_id', typeof top.claim_id === 'string' && top.claim_id.trim() ? top.claim_id.trim() : '');
  const outBillId = pickStr('bill_id', billId);
  const outIssueUrl = pickStr('issue_url', issueUrl);
  const outObsId = pickStr('observation_id', observationId);
  const outSha = pickStr('commit_sha', commitSha);
  const outSummary = pickStr('summary', summary);
  const status = pickStr('status', statusCode === 200 ? 'proven' : 'proof_pending');
  const verifiedByBwrap = typeof c.verified_by_bwrap === 'boolean' ? c.verified_by_bwrap : status === 'proven';
  const proofUrl = typeof c.proof_url === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(c.proof_url)
    ? c.proof_url
    : (outObsId ? `${origin}/tx/${outObsId}` : `${origin}/work`);
  const passportUrl = typeof c.passport_url === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(c.passport_url)
    ? c.passport_url
    : `${origin}/${login}`;
  const badgeSvgUrl = typeof c.badge_svg_url === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(c.badge_svg_url)
    ? c.badge_svg_url
    : `${origin}/badge/contributor/${login}.svg`;
  const defaultMd = `[![GitBills Verified Proof](${origin}/badge/pr/${repo}/${prNumber}.svg)](${proofUrl})\nAuthor Credibility Passport: [@${login} on GitBills](${passportUrl})`;
  const upstreamMd = typeof c.upstream_pr_markdown === 'string' && c.upstream_pr_markdown.trim()
    ? c.upstream_pr_markdown.trim()
    : (typeof top.upstream_pr_markdown === 'string' && top.upstream_pr_markdown.trim() ? top.upstream_pr_markdown.trim() : defaultMd);
  const upgraded = typeof top.upgraded === 'boolean' ? top.upgraded : statusCode === 200;
  const claim = {
    protocol: SUBMIT_WORK_PROTOCOL,
    claim_id: claimId,
    bill_id: outBillId,
    issue_url: outIssueUrl,
    pr_repo: repo,
    pr_number: prNumber,
    pr_ref: prRef,
    pr_url: prUrl,
    commit_sha: outSha,
    contributor_login: login,
    status,
    verified_by_bwrap: verifiedByBwrap,
    observation_id: outObsId,
    proof_url: proofUrl,
    passport_url: passportUrl,
    badge_svg_url: badgeSvgUrl,
    upstream_pr_markdown: upstreamMd,
    summary: outSummary,
  };
  return {
    protocol: SUBMIT_WORK_PROTOCOL,
    ok: true,
    status,
    upgraded,
    claim_id: claimId,
    bill_id: outBillId,
    issue_url: outIssueUrl,
    pr_repo: repo,
    pr_number: prNumber,
    pr_ref: prRef,
    pr_url: prUrl,
    commit_sha: outSha,
    contributor_login: login,
    verified_by_bwrap: verifiedByBwrap,
    observation_id: outObsId,
    proof_url: proofUrl,
    passport_url: passportUrl,
    badge_svg_url: badgeSvgUrl,
    upstream_pr_markdown: upstreamMd,
    summary: outSummary,
    claim,
  };
}

export async function submitWork({prUrl, login, billId = null, issueUrl = null, observationId = null, commitSha = null, summary = null, origin = DEFAULT_ORIGIN, fetchImpl} = {}) {
  const parsedPr = cleanWorkPrRef(prUrl);
  const cleanUser = cleanLogin(login);
  const cleanBill = cleanWorkBillId(billId);
  const cleanIssue = issueUrl !== null && issueUrl !== undefined ? cleanIssueUrl(issueUrl).issueUrl : null;
  const cleanObs = cleanWorkObservationId(observationId);
  const cleanCommit = commitSha !== null && commitSha !== undefined ? cleanSha(commitSha) : null;
  const cleanSum = cleanWorkSummary(summary);
  const base = cleanOrigin(origin);
  const payload = {
    pr_url: parsedPr.prUrl,
    contributor_login: cleanUser,
  };
  if (cleanBill !== null) payload.bill_id = cleanBill;
  if (cleanIssue !== null) payload.issue_url = cleanIssue;
  if (cleanObs !== null) payload.observation_id = cleanObs;
  if (cleanCommit !== null) payload.commit_sha = cleanCommit;
  if (cleanSum !== null) payload.summary = cleanSum;
  const url = `${base}/pilot/v1/gitbills/work/submit`;
  const r = await requestJson(url, {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: {'content-type': 'application/json'},
    fetchImpl,
  });
  if (r.status < 200 || r.status >= 300) httpFail(r.status, new URL(url).host, 'submit-work');
  if (!isObj(r.json)) fail('invalid_response', 'gitbills.com answered without a JSON object.');
  return normalizeSubmittedWork(r.json, {
    prUrl: parsedPr.prUrl,
    prRef: parsedPr.prRef,
    repo: parsedPr.repo,
    prNumber: parsedPr.prNumber,
    login: cleanUser,
    billId: cleanBill,
    issueUrl: cleanIssue,
    observationId: cleanObs,
    commitSha: cleanCommit,
    summary: cleanSum,
    origin: base,
    statusCode: r.status,
  });
}

export function formatSubmittedWorkTerminal(w) {
  const lines = [
    `GitBills work claim: ${w.pr_ref} (${w.status})`,
    `  Claim ID: ${w.claim_id || 'pending'}`,
    `  Contributor: @${w.contributor_login}`,
    `  PR: ${w.pr_url}`,
    `  Proof URL: ${w.proof_url}`,
    `  Passport: ${w.passport_url}`,
  ];
  if (w.bill_id) lines.push(`  Bill ID: ${w.bill_id}`);
  if (w.observation_id) lines.push(`  Observation: ${w.observation_id}`);
  if (w.commit_sha) lines.push(`  Commit: ${w.commit_sha}`);
  return lines.join('\n');
}

export function formatSubmittedWorkMarkdown(w) {
  return w.claim && typeof w.claim.upstream_pr_markdown === 'string'
    ? w.claim.upstream_pr_markdown
    : (w.upstream_pr_markdown || '');
}

// prove-patch: pre-PR remote counterfactual sandbox patch proving (POST ${origin}/pilot/v1/gitbills/patch-proofs).
export const PATCH_PROOF_PROTOCOL = 'gitbills-patch-proof/1';
export const MAX_PATCH_DIFF_BYTES = 65_536;
const PATCH_BILL_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$/;

export function cleanPatchBillId(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string') fail('invalid_field', 'bill_id must be 2 to 128 ASCII characters (letters, digits, ., _, :, -).');
  const t = v.trim();
  if (!PATCH_BILL_ID_RE.test(t)) {
    fail('invalid_field', 'bill_id must be 2 to 128 ASCII characters (letters, digits, ., _, :, -).');
  }
  return t;
}

export function cleanPatchTestCommand(v) {
  if (v === null || v === undefined) return null;
  if (typeof v !== 'string') fail('invalid_field', 'test_command must be a non-empty printable ASCII string (1 to 512 chars).');
  const t = v.trim();
  if (t.length < 1 || t.length > 512 || !/^[\x20-\x7e]+$/.test(t)) {
    fail('invalid_field', 'test_command must be a non-empty printable ASCII string (1 to 512 chars).');
  }
  return t;
}

export function normalizePatchProof(json, {repo, diff, baseSha = null, testCommand = null, billId = null, waitSeconds = 25, origin = DEFAULT_ORIGIN, statusCode = 200}) {
  const top = isObj(json) ? json : {};
  const p = isObj(top.patch_proof) ? top.patch_proof : isObj(top.proof) ? top.proof : top;
  const pickStr = (k, fallback = null) => (typeof p[k] === 'string' && p[k].trim()
    ? p[k].trim()
    : (typeof top[k] === 'string' && top[k].trim() ? top[k].trim() : fallback));
  const proofId = displayText(pickStr('proof_id', pickStr('patch_proof_id', pickStr('id', ''))) || '', 80);
  const rawVerdict = pickStr('verdict', null);
  const cleanVerdict = rawVerdict && /^[a-z0-9_]{1,48}$/i.test(rawVerdict) ? rawVerdict.toLowerCase() : null;
  const rawStatus = pickStr('status', null);
  const status = rawStatus && /^[a-z0-9_]{1,32}$/i.test(rawStatus)
    ? rawStatus.toLowerCase()
    : (cleanVerdict && cleanVerdict !== 'pending' && cleanVerdict !== 'queued' && cleanVerdict !== 'running'
      ? 'completed'
      : (statusCode === 201 || statusCode === 202 ? 'queued' : 'completed'));
  const verdict = cleanVerdict ?? (status === 'queued' || status === 'running' || status === 'pending' ? 'pending' : 'unknown');
  const outBase = shaOf(p.base_sha ?? top.base_sha) ?? baseSha;
  const rawDiffHash = pickStr('diff_sha256', null);
  const diffSha256 = rawDiffHash && /^[0-9a-f]{64}$/i.test(rawDiffHash)
    ? rawDiffHash.toLowerCase()
    : sha256Hex(diff ?? '');
  const outCmd = pickStr('test_command', testCommand);
  const safeCmd = outCmd !== null ? displayText(outCmd, 512) : null;
  const outBill = pickStr('bill_id', billId);
  const safeBill = outBill !== null ? displayText(outBill, 128) : null;
  const rawSandbox = pickStr('sandbox_mode', null);
  const sandboxMode = rawSandbox !== null ? displayText(rawSandbox, 40) : null;
  const fbExit = Number.isSafeInteger(p.fail_before_exit) ? p.fail_before_exit
    : (isObj(p.fail_before) && Number.isSafeInteger(p.fail_before.exit_code) ? p.fail_before.exit_code : null);
  const paExit = Number.isSafeInteger(p.pass_after_exit) ? p.pass_after_exit
    : (isObj(p.pass_after) && Number.isSafeInteger(p.pass_after.exit_code) ? p.pass_after.exit_code : null);
  const rawObs = pickStr('observation_id', null);
  const obsId = rawObs && /^gbo_[0-9a-f]{8,64}$/.test(rawObs) ? rawObs : null;
  const defaultProofUrl = proofId ? `${origin}/patch-proofs/${encodeURIComponent(proofId)}`
    : (obsId ? `${origin}/tx/${obsId}` : `${origin}/${repo}`);
  const proofUrl = safeBadgeUrl(p.proof_url ?? top.proof_url, defaultProofUrl);
  const defaultPollUrl = proofId ? `${origin}/pilot/v1/gitbills/patch-proofs/${encodeURIComponent(proofId)}` : null;
  const rawPoll = p.poll_url ?? top.poll_url;
  const pollUrl = typeof rawPoll === 'string' && /^https?:\/\/[^\s<>()"']{1,512}$/.test(rawPoll) ? rawPoll : defaultPollUrl;
  const exits = fbExit !== null || paExit !== null
    ? ` | Fail-before \`${fbExit === null ? 'not run' : `exit ${fbExit}`}\` -> Pass-after \`${paExit === null ? 'not run' : `exit ${paExit}`}\``
    : '';
  const baseBit = outBase ? ` on base \`${outBase.slice(0, 12)}\`` : '';
  const idBit = proofId ? ` (\`${proofId}\`)` : '';
  const defaultMd = `**GitBills Patch Proof (\`${PATCH_PROOF_PROTOCOL}\`):** \`${verdict.toUpperCase()}\` for \`${repo}\`${baseBit}${idBit}${exits} | [Proof](${proofUrl})`;
  const serverMd = pickStr('markdown_receipt', null);
  const markdownReceipt = serverMd ?? defaultMd;
  return {
    protocol: PATCH_PROOF_PROTOCOL,
    ok: true,
    proof_id: proofId,
    status,
    verdict,
    repo,
    base_sha: outBase,
    diff_sha256: diffSha256,
    test_command: safeCmd,
    bill_id: safeBill,
    wait_seconds: waitSeconds,
    sandbox_mode: sandboxMode,
    fail_before_exit: fbExit,
    pass_after_exit: paExit,
    observation_id: obsId,
    proof_url: proofUrl,
    poll_url: pollUrl,
    markdown_receipt: markdownReceipt,
  };
}

export async function provePatch({repo, diff, baseSha = null, testCommand = null, billId = null, waitSeconds = 25,
  origin = DEFAULT_ORIGIN, request = requestJson, fetchImpl} = {}) {
  const slug = cleanRepo(repo);
  if (typeof diff !== 'string' || diff.trim() === '' || diff.includes('\0') || hasLoneSurrogate(diff)) {
    fail('invalid_diff', 'diff must be a non-empty unified diff string.');
  }
  if (Buffer.byteLength(diff, 'utf8') > MAX_PATCH_DIFF_BYTES) {
    fail('diff_too_large', `diff must be at most ${MAX_PATCH_DIFF_BYTES} UTF-8 bytes.`);
  }
  const cleanBase = baseSha === null || baseSha === undefined ? null : cleanSha(baseSha);
  const cleanCmd = cleanPatchTestCommand(testCommand);
  const cleanBill = cleanPatchBillId(billId);
  if (typeof waitSeconds === 'boolean' || !Number.isSafeInteger(waitSeconds) || waitSeconds < 0 || waitSeconds > 35) {
    fail('invalid_field', 'wait_seconds must be an integer from 0 to 35.');
  }
  const base = cleanOrigin(origin);
  const payload = {
    repo: slug,
    diff,
    ...(cleanBase !== null ? {base_sha: cleanBase} : {}),
    ...(cleanCmd !== null ? {test_command: cleanCmd} : {}),
    ...(cleanBill !== null ? {bill_id: cleanBill} : {}),
    wait_seconds: waitSeconds,
  };
  const url = `${base}/pilot/v1/gitbills/patch-proofs`;
  const timeoutMs = Math.max(15_000, (waitSeconds + 15) * 1000);
  const r = await request(url, {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: {'content-type': 'application/json'},
    timeoutMs,
    fetchImpl,
  });
  if (r.status < 200 || r.status >= 300) httpFail(r.status, new URL(url).host, 'prove-patch');
  if (!isObj(r.json)) fail('invalid_response', 'gitbills.com answered without a JSON object.');
  return normalizePatchProof(r.json, {
    repo: slug,
    diff,
    baseSha: cleanBase,
    testCommand: cleanCmd,
    billId: cleanBill,
    waitSeconds,
    origin: base,
    statusCode: r.status,
  });
}

export function formatPatchProofTerminal(r) {
  const lines = [
    `GitBills patch proof: ${r.repo} (${r.verdict}, ${r.status})`,
    `  Proof ID: ${r.proof_id || 'pending'}`,
    `  Diff SHA-256: ${r.diff_sha256}`,
  ];
  if (r.base_sha) lines.push(`  Base commit: ${r.base_sha}`);
  if (r.test_command) lines.push(`  Test command: ${r.test_command}`);
  if (r.fail_before_exit !== null || r.pass_after_exit !== null) {
    const fb = r.fail_before_exit === null ? 'not run' : `exit ${r.fail_before_exit}`;
    const pa = r.pass_after_exit === null ? 'not run' : `exit ${r.pass_after_exit}`;
    lines.push(`  Execution: fail-before ${fb} -> pass-after ${pa}`);
  }
  if (r.bill_id) lines.push(`  Bill ID: ${r.bill_id}`);
  if (r.observation_id) lines.push(`  Observation: ${r.observation_id}`);
  lines.push(`  Proof URL: ${r.proof_url}`);
  return lines.join('\n');
}

export function formatPatchProofMarkdown(r) {
  return typeof r.markdown_receipt === 'string' ? r.markdown_receipt : '';
}

/** The online options from GITBILLS_ORIGIN, GITBILLS_GITHUB_API and GITHUB_TOKEN or GH_TOKEN. */
export const remoteOptions = (env, fetchImpl) => ({origin: cleanOrigin(env.GITBILLS_ORIGIN), githubApi: cleanApiBase(env.GITBILLS_GITHUB_API),
  token: env.GITHUB_TOKEN || env.GH_TOKEN || null, fetchImpl});
