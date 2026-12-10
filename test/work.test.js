import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {PassThrough} from 'node:stream';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {main, serveMcp, MCP_TOOLS, WORK_PROTOCOL, fetchWork, formatWorkMarkdown, formatWorkTerminal} from '../src/index.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BIN = path.join(ROOT, 'bin', 'gitbills.js');
const PY_PATH = path.join(ROOT, 'python');

const SAMPLE_WORK = {
  items: [
    {
      repo: 'fitzss/gitbills',
      number: 20,
      title: 'Add gitbills work CLI & gitbills_list_bounties stdio MCP tool',
      reward: '5 Credits',
      ecosystem: 'Node/Python',
      url: 'https://github.com/fitzss/gitbills/issues/20',
    },
    {
      repo: 'fitzss/gitbills',
      number: 21,
      title: 'Add Rust proof vectors & Node/Python parity tests',
      reward_credits: 5,
      ecosystem: 'Rust',
    },
  ],
};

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

test('gitbills_list_bounties is registered in MCP_TOOLS with readOnlyHint: true', () => {
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_list_bounties');
  assert.ok(tool, 'gitbills_list_bounties must be in MCP_TOOLS');
  assert.equal(tool.annotations.readOnlyHint, true);
  assert.equal(tool.inputSchema.properties.limit.minimum, 1);
  assert.equal(tool.inputSchema.properties.limit.maximum, 100);
});

test('gitbills work CLI (terminal, --json, --markdown) and MCP match Python byte-for-byte', async () => {
  const seen = [];
  const {server, origin} = await startMockServer((req, res) => {
    seen.push(req.url);
    if (req.url.startsWith('/work.json')) {
      res.writeHead(200, {'content-type': 'application/json'});
      res.end(JSON.stringify(SAMPLE_WORK));
      return;
    }
    res.writeHead(404, {'content-type': 'application/json'});
    res.end(JSON.stringify({error: 'not_found'}));
  });
  try {
    const pyBin = process.platform === 'win32' ? 'python' : 'python3';
    const norm = s => s.replace(/\r\n/g, '\n');
    const env = {...process.env, GITBILLS_ORIGIN: origin, PYTHONPATH: PY_PATH};
    for (const flags of [
      ['--repo', 'fitzss/gitbills', '--limit', '10'],
      ['--repo', 'fitzss/gitbills', '--limit', '10', '--json'],
      ['--repo', 'fitzss/gitbills', '--limit', '10', '--markdown'],
      ['--origin', origin, '--limit', '1'],
    ]) {
      const [js, py] = await Promise.all([
        runCmd(process.execPath, [BIN, 'work', ...flags], {env}),
        runCmd(pyBin, ['-m', 'gitbills', 'work', ...flags], {env}),
      ]);
      assert.equal(js.status, 0, js.stderr);
      assert.equal(py.status, 0, py.stderr);
      assert.equal(norm(js.stdout), norm(py.stdout), `CLI parity mismatch for flags ${flags.join(' ')}`);
    }
    const mdRes = await runCmd(process.execPath, [BIN, 'work', '--markdown'], {env});
    assert.ok(mdRes.stdout.includes('| Bill | Reward | Ecosystem | Title |'));
    assert.ok(mdRes.stdout.includes('[fitzss/gitbills#20](https://github.com/fitzss/gitbills/issues/20)'));

    const reqLines = [
      JSON.stringify({jsonrpc: '2.0', id: 1, method: 'initialize', params: {protocolVersion: '2025-06-18'}}),
      JSON.stringify({jsonrpc: '2.0', id: 2, method: 'tools/call', params: {name: 'gitbills_list_bounties', arguments: {repo: 'fitzss/gitbills', limit: 10}}}),
      JSON.stringify({jsonrpc: '2.0', id: 3, method: 'tools/call', params: {name: 'gitbills_list_bounties', arguments: {repo: '../bad'}}}),
      JSON.stringify({jsonrpc: '2.0', id: 4, method: 'tools/call', params: {name: 'gitbills_list_bounties', arguments: {limit: 101}}}),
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
    assert.equal(parsed[1].result.structuredContent.protocol, WORK_PROTOCOL);
    assert.equal(parsed[1].result.structuredContent.count, 2);
    assert.equal(parsed[2].result.isError, true);
    assert.equal(parsed[3].result.isError, true);
    assert.ok(seen.includes('/work.json?repo=fitzss%2Fgitbills&limit=10'));
  } finally {
    server.close();
  }
});

test('gitbills work validates --repo and --limit locally with exit 2 and zero network calls', async () => {
  const badArgs = [
    ['work', '--repo', '../etc/passwd'],
    ['work', '--repo', 'not-a-repo'],
    ['work', '--limit', '0'],
    ['work', '--limit', '101'],
    ['work', '--limit', 'abc'],
    ['work', 'unexpected-positional'],
  ];
  for (const argv of badArgs) {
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
    JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'gitbills_list_bounties', arguments: {repo: 'bad/repo/extra'}}}),
    JSON.stringify({jsonrpc: '2.0', id: 2, method: 'tools/call', params: {name: 'gitbills_list_bounties', arguments: {limit: 0}}}),
  ], {fetchImpl: async () => { throw new Error('network should not be called'); }});
  assert.equal(answers[0].result.isError, true);
  assert.equal(answers[1].result.isError, true);
});

test('fetchWork and formatters handle empty work board cleanly', async () => {
  const w = await fetchWork({
    origin: 'https://gitbills.com',
    limit: 5,
    fetchImpl: async url => {
      assert.equal(url, 'https://gitbills.com/work.json?limit=5');
      return new Response(JSON.stringify({bounties: []}), {
        status: 200,
        headers: {'content-type': 'application/json'},
      });
    },
  });
  assert.equal(w.protocol, WORK_PROTOCOL);
  assert.equal(w.count, 0);
  assert.ok(formatWorkTerminal(w).includes('No open bills found.'));
  assert.equal(formatWorkMarkdown(w), 'No open GitBills work bills found.');
});
