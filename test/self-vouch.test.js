import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {MCP_TOOLS, main} from '../src/index.js';

const ROOT = path.resolve(import.meta.dirname, '..');

function runProc(cmd, args, {input = null, envExtra = {}} = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, {
      cwd: ROOT,
      env: {...process.env, PYTHONPATH: path.join(ROOT, 'python'), ...envExtra},
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    let stdout = '', stderr = '';
    child.stdout.on('data', d => { stdout += d.toString('utf8'); });
    child.stderr.on('data', d => { stderr += d.toString('utf8'); });
    child.on('error', reject);
    child.on('close', code => resolve({
      code: code ?? 1,
      out: stdout.replace(/\r\n/g, '\n').trimEnd(),
      err: stderr.replace(/\r\n/g, '\n').trimEnd(),
    }));
    if (input !== null) child.stdin.write(input);
    child.stdin.end();
  });
}

function runPyCli(args, envExtra = {}) {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  return runProc(py, ['-m', 'gitbills', ...args], {envExtra});
}

async function runJsCli(args, envExtra = {}) {
  const out = [], err = [];
  const code = await main(args, {
    env: {...process.env, ...envExtra},
    out: s => out.push(s),
    err: s => err.push(s),
  });
  return {code, out: out.join('\n').replace(/\r\n/g, '\n').trimEnd(), err: err.join('\n').replace(/\r\n/g, '\n').trimEnd()};
}

async function runPyMcp(lines, envExtra = {}) {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  const r = await runProc(py, ['-m', 'gitbills', 'mcp'], {input: lines.join('\n') + '\n', envExtra});
  assert.equal(r.code, 0, r.err);
  return r.out.trim().split('\n').map(l => JSON.parse(l));
}

async function runJsMcp(lines, envExtra = {}) {
  const r = await runProc(process.execPath, [path.join(ROOT, 'bin', 'gitbills.js'), 'mcp'], {input: lines.join('\n') + '\n', envExtra});
  assert.equal(r.code, 0, r.err);
  return r.out.trim().split('\n').map(l => JSON.parse(l));
}

test('gitbills_self_vouch is registered in MCP_TOOLS with write/openWorld annotations', () => {
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_self_vouch');
  assert.ok(tool, 'gitbills_self_vouch must be in MCP_TOOLS');
  assert.equal(tool.annotations.readOnlyHint, false);
  assert.equal(tool.annotations.destructiveHint, false);
  assert.equal(tool.annotations.openWorldHint, true);
});

test('gitbills self-vouch CLI validates PR ref, hex tx, and login locally with exit 2 and zero network calls', async () => {
  let hits = 0;
  const srv = http.createServer((req, res) => { hits++; res.writeHead(200); res.end('{}'); });
  await new Promise(r => srv.listen(0, '127.0.0.1', r));
  const origin = `http://127.0.0.1:${srv.address().port}`;
  try {
    for (const badArgs of [
      ['self-vouch', 'not-a-pr', '--tx', 'deadbeef1234', '--login', 'octocat', '--origin', origin],
      ['self-vouch', 'fitzss/gitbills#19', '--tx', 'SHORT', '--login', 'octocat', '--origin', origin],
      ['self-vouch', 'fitzss/gitbills#19', '--tx', 'DEADBEEF1234', '--login', 'octocat', '--origin', origin],
      ['self-vouch', 'fitzss/gitbills#19', '--tx', 'deadbeef1234', '--login', '../evil', '--origin', origin],
      ['self-vouch', 'fitzss/gitbills#19', '--tx', 'deadbeef1234', '--origin', origin],
    ]) {
      const js = await runJsCli(badArgs);
      const py = await runPyCli(badArgs);
      assert.equal(js.code, 2, badArgs.join(' '));
      assert.equal(py.code, 2, badArgs.join(' '));
    }
    assert.equal(hits, 0, 'invalid local input must make zero network calls');
  } finally {
    srv.close();
  }
});

test('gitbills self-vouch CLI and gitbills_self_vouch MCP tool match byte-for-byte across Node and Python', async () => {
  const seen = [];
  const srv = http.createServer((req, res) => {
    let body = '';
    req.on('data', d => { body += d.toString('utf8'); });
    req.on('end', () => {
      seen.push({method: req.method, url: req.url, body: JSON.parse(body || '{}')});
      res.writeHead(200, {'Content-Type': 'application/json'});
      res.end(JSON.stringify({
        self_vouch_id: 'sv_0123456789abcdef',
        tx_url: 'https://gitbills.com/clearing/abcdef0123456789abcdef',
        short_tx: 'abcdef0123456789',
        comment_line: 'GitBills-Clearing-Tx: abcdef0123456789',
      }));
    });
  });
  await new Promise(r => srv.listen(0, '127.0.0.1', r));
  const origin = `http://127.0.0.1:${srv.address().port}`;
  try {
    const tx = 'abcdef0123456789abcdef';
    for (const extra of [[], ['--json'], ['--handle', 'foredstudio', '--json']]) {
      const args = ['self-vouch', 'fitzss/gitbills#19', '--tx', tx, '--login', 'foredstudio', '--origin', origin, ...extra];
      const js = await runJsCli(args);
      const py = await runPyCli(args);
      assert.equal(js.code, 0, `${args.join(' ')}: ${js.err}`);
      assert.equal(py.code, 0, `${args.join(' ')}: ${py.err}`);
      assert.equal(js.out, py.out, `CLI output mismatch for ${args.join(' ')}`);
    }
    assert.ok(seen.every(s => s.method === 'POST' && s.url === '/pilot/v1/gitbills/self-vouch'));
    assert.ok(seen.some(s => s.body.handle === 'foredstudio' && s.body.pr_ref === 'fitzss/gitbills#19'));

    const mcpLines = [
      JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'gitbills_self_vouch', arguments: {pr_ref: 'fitzss/gitbills#19', clearing_tx_id: tx, github_login: 'foredstudio', handle: 'foredstudio', origin}}}),
      JSON.stringify({jsonrpc: '2.0', id: 2, method: 'tools/call', params: {name: 'gitbills_self_vouch', arguments: {pr_ref: 'fitzss/gitbills#19', clearing_tx_id: 'BADHEX!', github_login: 'foredstudio', origin}}}),
      JSON.stringify({jsonrpc: '2.0', id: 3, method: 'tools/call', params: {name: 'gitbills_self_vouch', arguments: {pr_ref: 'bad', clearing_tx_id: tx, github_login: 'foredstudio', origin}}}),
    ];
    const [jsMcp, pyMcp] = await Promise.all([runJsMcp(mcpLines), runPyMcp(mcpLines)]);
    assert.deepEqual(jsMcp, pyMcp);
    assert.equal(jsMcp[0].result.structuredContent.self_vouch_id, 'sv_0123456789abcdef');
    assert.equal(jsMcp[0].result.structuredContent.comment_line, 'GitBills-Clearing-Tx: abcdef0123456789');
    assert.equal(jsMcp[1].result.isError, true);
    assert.equal(jsMcp[2].result.isError, true);
  } finally {
    srv.close();
  }
});
