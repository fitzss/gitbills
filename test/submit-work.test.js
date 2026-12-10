import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {spawn} from 'node:child_process';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {main} from '../src/cli.js';
import {handleMcpMessage} from '../src/mcp.js';
import {
  SUBMIT_WORK_PROTOCOL,
  cleanWorkPrRef,
  cleanWorkBillId,
  cleanWorkObservationId,
  cleanWorkSummary,
  submitWork,
  formatSubmittedWorkTerminal,
  formatSubmittedWorkMarkdown,
} from '../src/remote.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BIN = path.join(ROOT, 'bin', 'gitbills.js');
const PYTHON = process.platform === 'win32' ? 'python' : 'python3';
const SHA40 = '4def1bb218df68790e2ca4bec5605498bb6d51c0';


function spawnAsync(cmd, args, opts = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, {cwd: opts.cwd, env: opts.env, stdio: ['pipe', 'pipe', 'pipe']});
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', d => { stdout += d.toString('utf8'); });
    child.stderr.on('data', d => { stderr += d.toString('utf8'); });
    child.on('error', reject);
    child.on('close', status => resolve({status, stdout, stderr}));
    if (opts.input) child.stdin.write(opts.input);
    child.stdin.end();
  });
}

function runCli(argv, env = {}) {
  let out = '';
  let err = '';
  return main(argv, {
    env: {...process.env, ...env},
    out: s => { out += `${s}\n`; },
    err: s => { err += `${s}\n`; },
  }).then(code => ({code, out: out.trimEnd(), err: err.trimEnd()}));
}

function startMockServer(handler) {
  return new Promise(resolve => {
    const server = http.createServer((req, res) => {
      let body = '';
      req.on('data', chunk => { body += chunk; });
      req.on('end', () => handler(req, res, body));
    });
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({
        origin: `http://127.0.0.1:${addr.port}`,
        close: () => new Promise(r => server.close(r)),
      });
    });
  });
}

test('submit-work offline validators accept canonical PR URL/ref, gbw_, gbo_, sha40 and reject invalid inputs with zero HTTP', async () => {
  assert.deepEqual(cleanWorkPrRef('https://github.com/pallets/flask/pull/42'), {
    prUrl: 'https://github.com/pallets/flask/pull/42',
    prRef: 'pallets/flask#42',
    repo: 'pallets/flask',
    prNumber: 42,
  });
  assert.deepEqual(cleanWorkPrRef('pallets/flask#42'), {
    prUrl: 'https://github.com/pallets/flask/pull/42',
    prRef: 'pallets/flask#42',
    repo: 'pallets/flask',
    prNumber: 42,
  });
  assert.equal(cleanWorkBillId('gbw_e41c60bf4bc93e4a'), 'gbw_e41c60bf4bc93e4a');
  assert.equal(cleanWorkObservationId('gbo_aecb1bebf7ef041b'), 'gbo_aecb1bebf7ef041b');
  assert.equal(cleanWorkSummary('Fixed edge case.'), 'Fixed edge case.');

  let called = 0;
  const noFetch = async () => { called += 1; throw new Error('network must not be called'); };

  await assert.rejects(() => submitWork({prUrl: 'https://gitlab.com/a/b/pull/1', login: 'alice', fetchImpl: noFetch}));
  await assert.rejects(() => submitWork({prUrl: 'owner/repo#1', login: 'bad login!', fetchImpl: noFetch}));
  await assert.rejects(() => submitWork({prUrl: 'owner/repo#1', login: 'alice', billId: 'bad_1234', fetchImpl: noFetch}));
  await assert.rejects(() => submitWork({prUrl: 'owner/repo#1', login: 'alice', observationId: 'gbo_NOTHEX', fetchImpl: noFetch}));
  await assert.rejects(() => submitWork({prUrl: 'owner/repo#1', login: 'alice', commitSha: 'deadbeef', fetchImpl: noFetch}));
  await assert.rejects(() => submitWork({prUrl: 'owner/repo#1', login: 'alice', issueUrl: 'https://example.com/x', fetchImpl: noFetch}));
  assert.equal(called, 0);

  for (const badArgs of [
    ['submit-work', '--pr', 'not-a-pr', '--login', 'alice'],
    ['submit-work', '--pr', 'owner/repo#1', '--login', '-bad'],
    ['submit-work', '--pr', 'owner/repo#1', '--login', 'alice', '--bill-id', 'gbw_ZZZ'],
    ['submit-work', '--pr', 'owner/repo#1', '--login', 'alice', '--obs', 'obs_12345678'],
    ['submit-work', '--pr', 'owner/repo#1', '--login', 'alice', '--sha', '1234'],
    ['submit-work', '--pr', 'owner/repo#1', '--login', 'alice', '--json', '--markdown'],
  ]) {
    const r = await runCli(badArgs, {GITBILLS_ORIGIN: 'http://127.0.0.1:9'});
    assert.equal(r.code, 2, `expected exit 2 for ${badArgs.join(' ')}`);
  }
});

test('submit-work mocked HTTP 201 proof_pending, 200 proven upgrade, 404/409, redirect refusal, --markdown, and Node <-> Python CLI + MCP parity', async () => {
  const srv = await startMockServer((req, res, body) => {
    const parsed = body ? JSON.parse(body) : {};
    if (parsed.summary === 'redirect') {
      res.writeHead(302, {location: 'https://evil.example/steal'});
      res.end();
      return;
    }
    if (parsed.summary === 'not_found') {
      res.writeHead(404, {'content-type': 'application/json'});
      res.end(JSON.stringify({ok: false, error: 'not_found'}));
      return;
    }
    if (parsed.summary === 'conflict') {
      res.writeHead(409, {'content-type': 'application/json'});
      res.end(JSON.stringify({ok: false, error: 'conflict'}));
      return;
    }
    const isProven = Boolean(parsed.observation_id);
    const statusCode = isProven ? 200 : 201;
    const status = isProven ? 'proven' : 'proof_pending';
    const obs = parsed.observation_id || null;
    const md = isProven
      ? `[![GitBills Verified Proof](https://gitbills.com/badge/pr/pallets/flask/42.svg)](https://gitbills.com/tx/${obs}) - Zero-network FAIL->PASS sandbox proof (\`${obs}\`)\nAuthor Credibility Passport: [@foredstudio on GitBills](https://gitbills.com/foredstudio)`
      : `[![GitBills Verified Proof](https://gitbills.com/badge/pr/pallets/flask/42.svg)](https://gitbills.com/work)\nAuthor Credibility Passport: [@foredstudio on GitBills](https://gitbills.com/foredstudio)`;
    res.writeHead(statusCode, {'content-type': 'application/json'});
    res.end(JSON.stringify({
      ok: true,
      upgraded: isProven,
      claim: {
        protocol: SUBMIT_WORK_PROTOCOL,
        claim_id: 'gbwc_7ef7226332fd70a7',
        bill_id: parsed.bill_id || 'gbw_e41c60bf4bc93e4a',
        issue_url: parsed.issue_url || 'https://github.com/pallets/flask/issues/10',
        pr_repo: 'pallets/flask',
        pr_number: 42,
        pr_ref: 'pallets/flask#42',
        pr_url: parsed.pr_url,
        commit_sha: parsed.commit_sha || null,
        contributor_login: parsed.contributor_login,
        status,
        verified_by_bwrap: isProven,
        observation_id: obs,
        proof_url: obs ? `https://gitbills.com/tx/${obs}` : 'https://gitbills.com/work',
        passport_url: 'https://gitbills.com/foredstudio',
        badge_svg_url: 'https://gitbills.com/badge/contributor/foredstudio.svg',
        upstream_pr_markdown: md,
        summary: parsed.summary || null,
      },
    }));
  });

  try {
    const pending = await submitWork({
      prUrl: 'pallets/flask#42',
      login: 'foredstudio',
      billId: 'gbw_e41c60bf4bc93e4a',
      issueUrl: 'https://github.com/pallets/flask/issues/10',
      commitSha: SHA40,
      summary: 'Initial submission',
      origin: srv.origin,
    });
    assert.equal(pending.protocol, SUBMIT_WORK_PROTOCOL);
    assert.equal(pending.status, 'proof_pending');
    assert.equal(pending.upgraded, false);
    assert.equal(pending.verified_by_bwrap, false);
    assert.match(formatSubmittedWorkTerminal(pending), /GitBills work claim: pallets\/flask#42 \(proof_pending\)/);

    const proven = await submitWork({
      prUrl: 'https://github.com/pallets/flask/pull/42',
      login: 'foredstudio',
      billId: 'gbw_e41c60bf4bc93e4a',
      observationId: 'gbo_aecb1bebf7ef041b',
      commitSha: SHA40,
      summary: 'Upgraded with bwrap proof',
      origin: srv.origin,
    });
    assert.equal(proven.status, 'proven');
    assert.equal(proven.upgraded, true);
    assert.equal(proven.verified_by_bwrap, true);
    assert.match(formatSubmittedWorkMarkdown(proven), /gbo_aecb1bebf7ef041b/);

    await assert.rejects(() => submitWork({prUrl: 'pallets/flask#42', login: 'foredstudio', summary: 'not_found', origin: srv.origin}));
    await assert.rejects(() => submitWork({prUrl: 'pallets/flask#42', login: 'foredstudio', summary: 'conflict', origin: srv.origin}));
    await assert.rejects(() => submitWork({prUrl: 'pallets/flask#42', login: 'foredstudio', summary: 'redirect', origin: srv.origin}));

    const baseArgs = [
      'submit-work',
      '--pr', 'pallets/flask#42',
      '--login', 'foredstudio',
      '--bill-id', 'gbw_e41c60bf4bc93e4a',
      '--obs', 'gbo_aecb1bebf7ef041b',
      '--sha', SHA40,
      '--summary', 'Parity check',
      '--origin', srv.origin,
    ];
    for (const extra of [['--json'], ['--markdown'], []]) {
      const nRes = await spawnAsync(process.execPath, [BIN, ...baseArgs, ...extra], {cwd: ROOT, encoding: 'utf8'});
      const pRes = await spawnAsync(PYTHON, ['-m', 'gitbills', ...baseArgs, ...extra], {
        cwd: ROOT,
        env: {...process.env, PYTHONPATH: path.join(ROOT, 'python')},
        encoding: 'utf8',
      });
      assert.equal(nRes.status, 0, nRes.stderr);
      assert.equal(pRes.status, 0, pRes.stderr);
      assert.equal(nRes.stdout, pRes.stdout, `Node vs Python mismatch for ${extra.join(' ') || 'terminal'}`);
    }

    const mcpReq = {
      jsonrpc: '2.0',
      id: 25,
      method: 'tools/call',
      params: {
        name: 'gitbills_submit_work_proof',
        arguments: {
          pr_url: 'pallets/flask#42',
          contributor_login: 'foredstudio',
          bill_id: 'gbw_e41c60bf4bc93e4a',
          observation_id: 'gbo_aecb1bebf7ef041b',
          commit_sha: SHA40,
          summary: 'MCP parity',
          origin: srv.origin,
        },
      },
    };
    const nodeMcp = await handleMcpMessage(mcpReq, {env: {...process.env, GITBILLS_ORIGIN: srv.origin}});
    const pyMcp = await spawnAsync(PYTHON, ['-c', `
import json, sys
from gitbills.mcp import handle_mcp_message
req = json.loads(sys.stdin.read())
print(json.dumps(handle_mcp_message(req), sort_keys=False))
`], {
      cwd: ROOT,
      input: JSON.stringify(mcpReq),
      env: {...process.env, PYTHONPATH: path.join(ROOT, 'python')},
      encoding: 'utf8',
    });
    assert.equal(pyMcp.status, 0, pyMcp.stderr);
    assert.deepEqual(nodeMcp.result.structuredContent, JSON.parse(pyMcp.stdout).result.structuredContent);
    assert.equal(nodeMcp.result.content[0].text, JSON.parse(pyMcp.stdout).result.content[0].text);
  } finally {
    await srv.close();
  }
});
