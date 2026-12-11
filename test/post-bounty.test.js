import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {
  MCP_TOOLS,
  POST_BOUNTY_ECOSYSTEMS,
  POST_BOUNTY_PROTOCOL,
  cleanBountyCmd,
  cleanBountyCredits,
  cleanBountyEcosystem,
  cleanIssueUrl,
  formatPostedBountyTerminal,
  main,
  normalizePostedBounty,
  postBounty,
} from '../src/index.js';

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

test('gitbills_post_bounty is registered as 24th MCP tool with write/openWorld annotations', () => {
  assert.equal(MCP_TOOLS.length, 27);
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_post_bounty');
  assert.ok(tool, 'gitbills_post_bounty must be in MCP_TOOLS');
  assert.equal(tool.annotations.readOnlyHint, false);
  assert.equal(tool.annotations.openWorldHint, true);
  assert.equal(tool.annotations.destructiveHint, false);
  assert.deepEqual(tool.inputSchema.required, ['issue_url']);
  assert.equal(tool.inputSchema.additionalProperties, false);
});

test('offline validation rejects invalid issue URLs, credits, ecosystems, cmd, and handle with exit 2 and zero HTTP calls', async () => {
  let called = false;
  const failFetch = async () => { called = true; throw new Error('network must not be called'); };

  const badUrls = [
    'https://github.com/fitzss/gitbills/pull/33',
    'http://github.com/fitzss/gitbills/issues/33',
    'https://gitlab.com/fitzss/gitbills/issues/33',
    'https://github.com/fitzss/gitbills/issues/0',
    'https://github.com/fitzss/gitbills/issues/33?foo=bar',
    '/private/repo/issues/1',
    'fitzss/gitbills#33',
  ];
  for (const u of badUrls) {
    assert.throws(() => cleanIssueUrl(u), {code: 'invalid_field'});
    const r = await runJsCli(['post-bounty', u]);
    assert.equal(r.code, 2);
  }

  for (const badCr of [0, -5, 10001, 1.5, 'abc', true, false]) {
    assert.throws(() => cleanBountyCredits(badCr), {code: 'invalid_field'});
  }
  assert.equal(cleanBountyCredits(undefined), 5);
  assert.equal(cleanBountyCredits('25'), 25);

  for (const eco of POST_BOUNTY_ECOSYSTEMS) {
    assert.equal(cleanBountyEcosystem(eco), eco);
  }
  assert.throws(() => cleanBountyEcosystem('cobol'), {code: 'invalid_field'});
  assert.throws(() => cleanBountyCmd('   '), {code: 'invalid_field'});
  assert.throws(() => cleanBountyCmd('npm test\nrm -rf /'), {code: 'invalid_field'});

  await assert.rejects(
    postBounty({issueUrl: 'https://github.com/fitzss/gitbills/pull/33', fetchImpl: failFetch}),
    {code: 'invalid_field'},
  );
  await assert.rejects(
    postBounty({issueUrl: 'https://github.com/fitzss/gitbills/issues/33', credits: 0, fetchImpl: failFetch}),
    {code: 'invalid_field'},
  );
  await assert.rejects(
    postBounty({issueUrl: 'https://github.com/fitzss/gitbills/issues/33', ecosystem: 'invalid', fetchImpl: failFetch}),
    {code: 'invalid_field'},
  );
  assert.equal(called, false);
});

test('postBounty handles mocked HTTP 201, 200, 403, and 409 responses cleanly', async () => {
  const mkFetch = (status, body) => async () => new Response(JSON.stringify(body), {
    status,
    headers: {'content-type': 'application/json'},
  });

  const issueUrl = 'https://github.com/fitzss/gitbills/issues/33';
  const r201 = await postBounty({
    issueUrl,
    credits: 5,
    cmd: 'npm test',
    ecosystem: 'js+python',
    handle: 'foredstudio',
    origin: 'https://gitbills.com',
    fetchImpl: mkFetch(201, {bill_id: 'wb_abc123', status: 'created', work_url: 'https://gitbills.com/work/wb_abc123'}),
  });
  assert.equal(r201.protocol, POST_BOUNTY_PROTOCOL);
  assert.equal(r201.status, 'created');
  assert.equal(r201.bill_id, 'wb_abc123');
  assert.equal(r201.already_exists, false);
  assert.match(formatPostedBountyTerminal(r201), /GitBills work bill: fitzss\/gitbills#33 \(5 credits, created\)/);

  const r200 = await postBounty({
    issueUrl,
    credits: 5,
    origin: 'https://gitbills.com',
    fetchImpl: mkFetch(200, {id: 'wb_existing', status: 'registered', already_exists: true}),
  });
  assert.equal(r200.bill_id, 'wb_existing');
  assert.equal(r200.already_exists, true);

  await assert.rejects(
    postBounty({issueUrl, origin: 'https://gitbills.com', fetchImpl: mkFetch(403, {error: 'forbidden'})}),
    {code: 'rate_limited'},
  );
  await assert.rejects(
    postBounty({issueUrl, origin: 'https://gitbills.com', fetchImpl: mkFetch(409, {error: 'conflict'})}),
    {code: 'http_error'},
  );
});

test('gitbills post-bounty CLI and gitbills_post_bounty MCP tool match byte-for-byte across Node and Python', async () => {
  const received = [];
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', chunk => { body += chunk.toString('utf8'); });
    req.on('end', () => {
      received.push({method: req.method, url: req.url, body: JSON.parse(body)});
      const parsed = JSON.parse(body);
      if (parsed.issue_number === 403) {
        res.writeHead(403, {'content-type': 'application/json'});
        res.end(JSON.stringify({error: 'forbidden'}));
        return;
      }
      if (parsed.issue_number === 409) {
        res.writeHead(409, {'content-type': 'application/json'});
        res.end(JSON.stringify({error: 'conflict'}));
        return;
      }
      const status = parsed.issue_number === 200 ? 200 : 201;
      res.writeHead(status, {'content-type': 'application/json'});
      res.end(JSON.stringify({
        bill_id: `wb_issue_${parsed.issue_number}`,
        status: status === 201 ? 'created' : 'registered',
        credits: parsed.credits,
        ecosystem: parsed.ecosystem ?? null,
        cmd: parsed.cmd ?? null,
        work_url: `https://gitbills.com/work/wb_issue_${parsed.issue_number}`,
        already_exists: status === 200,
      }));
    });
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const {port} = server.address();
  const origin = `http://127.0.0.1:${port}`;

  try {
    const issueUrl = 'https://github.com/fitzss/gitbills/issues/33';
    const cliArgsJson = ['post-bounty', issueUrl, '--credits', '5', '--cmd', 'npm test', '--ecosystem', 'js+python', '--handle', 'foredstudio', '--origin', origin, '--json'];
    const jsJson = await runJsCli(cliArgsJson);
    const pyJson = await runPyCli(cliArgsJson);
    assert.equal(jsJson.code, 0, jsJson.err);
    assert.equal(pyJson.code, 0, pyJson.err);
    assert.equal(jsJson.out, pyJson.out, 'CLI --json output must match byte-for-byte');

    const cliArgsTerm = ['post-bounty', issueUrl, '--credits', '5', '--cmd', 'npm test', '--ecosystem', 'js+python', '--handle', 'foredstudio', '--origin', origin];
    const jsTerm = await runJsCli(cliArgsTerm);
    const pyTerm = await runPyCli(cliArgsTerm);
    assert.equal(jsTerm.code, 0, jsTerm.err);
    assert.equal(pyTerm.code, 0, pyTerm.err);
    assert.equal(jsTerm.out, pyTerm.out, 'CLI terminal output must match byte-for-byte');

    const badArgs = ['post-bounty', 'https://github.com/fitzss/gitbills/pull/33', '--origin', origin];
    const jsBad = await runJsCli(badArgs);
    const pyBad = await runPyCli(badArgs);
    assert.equal(jsBad.code, 2);
    assert.equal(pyBad.code, 2);

    const mcpReqLines = [
      JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'gitbills_post_bounty', arguments: {issue_url: issueUrl, credits: 5, cmd: 'npm test', ecosystem: 'js+python', handle: 'foredstudio', origin}}}),
      JSON.stringify({jsonrpc: '2.0', id: 2, method: 'tools/call', params: {name: 'gitbills_post_bounty', arguments: {issue_url: 'https://github.com/fitzss/gitbills/issues/200', origin}}}),
      JSON.stringify({jsonrpc: '2.0', id: 3, method: 'tools/call', params: {name: 'gitbills_post_bounty', arguments: {issue_url: 'https://github.com/fitzss/gitbills/pull/33', origin}}}),
      JSON.stringify({jsonrpc: '2.0', id: 4, method: 'tools/call', params: {name: 'gitbills_post_bounty', arguments: {issue_url: 'https://github.com/fitzss/gitbills/issues/403', origin}}}),
      JSON.stringify({jsonrpc: '2.0', id: 5, method: 'tools/call', params: {name: 'gitbills_post_bounty', arguments: {issue_url: 'https://github.com/fitzss/gitbills/issues/409', origin}}}),
    ];
    const jsMcp = await runJsMcp(mcpReqLines);
    const pyMcp = await runPyMcp(mcpReqLines);
    assert.deepEqual(jsMcp, pyMcp, 'MCP gitbills_post_bounty responses must match byte-for-byte');
    assert.equal(jsMcp[0].result.structuredContent.protocol, POST_BOUNTY_PROTOCOL);
    assert.equal(jsMcp[0].result.structuredContent.status, 'created');
    assert.equal(jsMcp[1].result.structuredContent.already_exists, true);
    assert.equal(jsMcp[2].result.isError, true);
    assert.equal(jsMcp[3].result.isError, true);
    assert.equal(jsMcp[4].result.isError, true);

    assert.ok(received.every(r => r.method === 'POST' && r.url === '/pilot/v1/gitbills/work/register'));
  } finally {
    server.close();
  }
});
