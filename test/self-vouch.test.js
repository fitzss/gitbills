import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {PassThrough} from 'node:stream';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {main, serveMcp, MCP_TOOLS, SELF_VOUCH_PROTOCOL, postSelfVouch, formatSelfVouchTerminal} from '../src/index.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BIN = path.join(ROOT, 'bin', 'gitbills.js');
const PY_PATH = path.join(ROOT, 'python');
const SAMPLE_TX = 'abcdef0123456789abcdef0123456789';

function startMockServer(handler) {
  return new Promise(resolve => {
    const server = http.createServer(handler);
    server.listen(0, '127.0.0.1', () => {
      const {port} = server.address();
      resolve({server, origin: `http://127.0.0.1:${port}`});
    });
  });
}

function runCmd(cmd, args, {env, input = null} = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, {env, stdio: ['pipe', 'pipe', 'pipe']});
    let stdout = '', stderr = '';
    child.stdout.on('data', d => { stdout += d.toString('utf8'); });
    child.stderr.on('data', d => { stderr += d.toString('utf8'); });
    child.on('error', reject);
    child.on('close', status => resolve({status, stdout, stderr}));
    if (input !== null) child.stdin.write(input);
    child.stdin.end();
  });
}

function runMcp(lines, {env = {}, fetchImpl} = {}) {
  const input = new PassThrough();
  const output = new PassThrough();
  const chunks = [];
  output.on('data', c => chunks.push(c));
  const done = serveMcp({input, output, env, fetchImpl});
  for (const l of lines) input.write(l + '\n');
  input.end();
  return done.then(() => Buffer.concat(chunks).toString('utf8').trim().split('\n').filter(Boolean).map(l => JSON.parse(l)));
}

test('gitbills_self_vouch is registered in MCP_TOOLS with required fields', () => {
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_self_vouch');
  assert.ok(tool, 'gitbills_self_vouch must be in MCP_TOOLS');
  assert.equal(tool.annotations.readOnlyHint, false);
  assert.equal(tool.annotations.openWorldHint, true);
  assert.deepEqual(tool.inputSchema.required, ['pr_ref', 'clearing_tx_id', 'github_login']);
});

test('gitbills self-vouch CLI (terminal, --json) and MCP match Python byte-for-byte', async () => {
  const received = [];
  const {server, origin} = await startMockServer((req, res) => {
    let body = '';
    req.on('data', c => { body += c.toString('utf8'); });
    req.on('end', () => {
      if (req.method === 'POST' && req.url === '/pilot/v1/gitbills/self-vouch') {
        const parsed = JSON.parse(body);
        received.push(parsed);
        res.writeHead(200, {'content-type': 'application/json'});
        res.end(JSON.stringify({
          self_vouch_id: 'sv_0123456789abcdef',
          short_tx: parsed.clearing_tx_id.slice(0, 16),
          tx_url: `https://gitbills.com/tx/${parsed.clearing_tx_id}`,
          comment_line: `GitBills-Clearing-Tx: ${parsed.clearing_tx_id.slice(0, 16)}`,
          status: 'verified',
        }));
        return;
      }
      res.writeHead(404, {'content-type': 'application/json'});
      res.end(JSON.stringify({error: 'not_found'}));
    });
  });
  try {
    const pyBin = process.platform === 'win32' ? 'python' : 'python3';
    const norm = s => s.replace(/\r\n/g, '\n');
    const env = {...process.env, GITBILLS_ORIGIN: origin, PYTHONPATH: PY_PATH};
    for (const flags of [
      ['fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', 'octocat', '--handle', 'octo-agent'],
      ['fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', 'octocat', '--handle', 'octo-agent', '--json'],
      ['fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', 'octocat', '--origin', origin],
    ]) {
      const [js, py] = await Promise.all([
        runCmd(process.execPath, [BIN, 'self-vouch', ...flags], {env}),
        runCmd(pyBin, ['-m', 'gitbills', 'self-vouch', ...flags], {env}),
      ]);
      assert.equal(js.status, 0, js.stderr);
      assert.equal(py.status, 0, py.stderr);
      assert.equal(norm(js.stdout), norm(py.stdout), `CLI parity mismatch for ${flags.join(' ')}`);
    }
    const human = await runCmd(process.execPath, [BIN, 'self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', 'octocat'], {env});
    assert.ok(human.stdout.includes('Self-vouch ID: sv_0123456789abcdef'));
    assert.ok(human.stdout.includes(`Tx URL: https://gitbills.com/tx/${SAMPLE_TX}`));
    assert.ok(human.stdout.includes('GitBills-Clearing-Tx: abcdef0123456789'));

    const reqLines = [
      JSON.stringify({jsonrpc: '2.0', id: 1, method: 'initialize', params: {protocolVersion: '2025-06-18'}}),
      JSON.stringify({jsonrpc: '2.0', id: 2, method: 'tools/call', params: {
        name: 'gitbills_self_vouch',
        arguments: {pr_ref: 'fitzss/gitbills#19', clearing_tx_id: SAMPLE_TX, github_login: 'octocat', handle: 'octo-agent'},
      }}),
      JSON.stringify({jsonrpc: '2.0', id: 3, method: 'tools/call', params: {
        name: 'gitbills_self_vouch',
        arguments: {pr_ref: 'bad-pr', clearing_tx_id: SAMPLE_TX, github_login: 'octocat'},
      }}),
      JSON.stringify({jsonrpc: '2.0', id: 4, method: 'tools/call', params: {
        name: 'gitbills_self_vouch',
        arguments: {pr_ref: 'fitzss/gitbills#19', clearing_tx_id: 'UPPERHEX1234', github_login: 'octocat'},
      }}),
    ].join('\n') + '\n';
    const [jsMcp, pyMcp] = await Promise.all([
      runCmd(process.execPath, [BIN, 'mcp'], {env, input: reqLines}),
      runCmd(pyBin, ['-m', 'gitbills', 'mcp'], {env, input: reqLines}),
    ]);
    assert.equal(jsMcp.status, 0, jsMcp.stderr);
    assert.equal(pyMcp.status, 0, pyMcp.stderr);
    assert.equal(norm(jsMcp.stdout), norm(pyMcp.stdout), 'MCP parity mismatch between Node and Python');
    const parsed = jsMcp.stdout.trim().split('\n').map(l => JSON.parse(l));
    assert.equal(parsed[1].result.isError, false);
    assert.equal(parsed[1].result.structuredContent.protocol, SELF_VOUCH_PROTOCOL);
    assert.equal(parsed[1].result.structuredContent.self_vouch_id, 'sv_0123456789abcdef');
    assert.equal(parsed[1].result.structuredContent.comment_line, 'GitBills-Clearing-Tx: abcdef0123456789');
    assert.equal(parsed[2].result.isError, true);
    assert.equal(parsed[3].result.isError, true);
    assert.ok(received.some(p => p.pr_ref === 'fitzss/gitbills#19' && p.clearing_tx_id === SAMPLE_TX && p.github_login === 'octocat'));
  } finally {
    server.close();
  }
});

test('gitbills self-vouch validates PR ref, --tx, and --login locally with exit 2 and zero network calls', async () => {
  const badCases = [
    ['self-vouch', 'not-a-pr', '--tx', SAMPLE_TX, '--login', 'octocat'],
    ['self-vouch', 'fitzss/gitbills#0', '--tx', SAMPLE_TX, '--login', 'octocat'],
    ['self-vouch', 'fitzss/gitbills#19', '--tx', 'short12', '--login', 'octocat'],
    ['self-vouch', 'fitzss/gitbills#19', '--tx', 'ABCDEF0123456789', '--login', 'octocat'],
    ['self-vouch', 'fitzss/gitbills#19', '--tx', 'zzzzzzzzzz', '--login', 'octocat'],
    ['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', '../etc/passwd'],
    ['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX, '--login', '-bad'],
    ['self-vouch', 'fitzss/gitbills#19', '--login', 'octocat'],
    ['self-vouch', 'fitzss/gitbills#19', '--tx', SAMPLE_TX],
  ];
  for (const argv of badCases) {
    let out = '', err = '';
    const code = await main(argv, {
      out: s => { out += s; }, err: s => { err += s; }, env: {},
      fetchImpl: async () => { throw new Error('network should not be called'); },
    });
    assert.equal(code, 2, `Expected exit 2 for ${argv.join(' ')}, got ${code}`);
    assert.equal(out, '');
    assert.ok(err.length > 0);
  }
  const answers = await runMcp([
    JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'gitbills_self_vouch', arguments: {pr_ref: 'fitzss/gitbills#19', clearing_tx_id: '1234', github_login: 'octocat'}}}),
    JSON.stringify({jsonrpc: '2.0', id: 2, method: 'tools/call', params: {name: 'gitbills_self_vouch', arguments: {pr_ref: 'fitzss/gitbills#19', clearing_tx_id: SAMPLE_TX, github_login: 'bad/login'}}}),
  ], {fetchImpl: async () => { throw new Error('network should not be called'); }});
  assert.equal(answers[0].result.isError, true);
  assert.equal(answers[1].result.isError, true);
});

test('postSelfVouch normalizes fallback tx_url and comment_line when server omits optional fields', async () => {
  const v = await postSelfVouch({
    prRef: 'fitzss/gitbills#19',
    clearingTxId: 'deadbeef01234567',
    githubLogin: '@octocat',
    origin: 'https://gitbills.com',
    fetchImpl: async (url, init) => {
      assert.equal(url, 'https://gitbills.com/pilot/v1/gitbills/self-vouch');
      assert.equal(init.method, 'POST');
      return new Response(JSON.stringify({id: 'sv_fallback'}), {
        status: 201,
        headers: {'content-type': 'application/json'},
      });
    },
  });
  assert.equal(v.self_vouch_id, 'sv_fallback');
  assert.equal(v.tx_url, 'https://gitbills.com/tx/deadbeef01234567');
  assert.equal(v.comment_line, 'GitBills-Clearing-Tx: deadbeef01234567');
  assert.ok(formatSelfVouchTerminal(v).includes('GitBills-Clearing-Tx: deadbeef01234567'));
});
