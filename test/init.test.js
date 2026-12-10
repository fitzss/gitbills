import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

import {
  INIT_PROTOCOL,
  buildInitFiles,
  cleanInitRepoSlug,
  formatInitMarkdown,
  formatInitTerminal,
  initRepository,
} from '../src/init.js';
import {evaluatePreflight} from '../src/preflight.js';
import {main} from '../src/cli.js';
import {MCP_TOOLS, handleMcpMessage} from '../src/mcp.js';
import {VERSION} from '../src/version.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PY = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');

function runPy(code, args = []) {
  const r = spawnSync(PY, ['-c', code, ...args], {
    cwd: ROOT,
    env: {...process.env, PYTHONPATH: path.join(ROOT, 'python')},
    encoding: 'utf8',
  });
  assert.equal(r.status, 0, `python failed: ${r.stderr}`);
  return r.stdout;
}

test('W118 gitbills init: dry-run, write, skip existing, force overwrite, and private+publish-proof fail-closed', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-'));
  try {
    fs.mkdirSync(path.join(dir, '.git'), {recursive: true});
    fs.writeFileSync(
      path.join(dir, '.git', 'config'),
      '[remote "origin"]\n\turl = https://github.com/acme/widgets.git\n',
      'utf8',
    );

    const dry = initRepository({cwd: dir, write: false});
    assert.equal(dry.protocol, INIT_PROTOCOL);
    assert.equal(dry.version, VERSION);
    assert.equal(dry.repo, 'acme/widgets');
    assert.equal(dry.write, false);
    assert.equal(dry.files.length, 5);
    assert.ok(dry.files.every(f => f.status === 'would_create'));
    assert.equal(fs.existsSync(path.join(dir, '.mcp.json')), false);

    const written = initRepository({cwd: dir, write: true});
    assert.equal(written.write, true);
    assert.ok(written.files.every(f => f.status === 'created'));
    assert.equal(written.readme_badge_markdown, '[![GitBills](https://gitbills.com/badge/repo/acme/widgets.svg)](https://gitbills.com/acme/widgets)');

    const mcp = JSON.parse(fs.readFileSync(path.join(dir, '.mcp.json'), 'utf8'));
    assert.equal(mcp.mcpServers.gitbills.url, 'https://gitbills.com/mcp');
    const vscodeMcp = JSON.parse(fs.readFileSync(path.join(dir, '.vscode', 'mcp.json'), 'utf8'));
    assert.equal(vscodeMcp.servers.gitbills.url, 'https://gitbills.com/mcp');

    // Second run skips existing without --force
    const skipped = initRepository({cwd: dir, write: true, force: false});
    assert.ok(skipped.files.every(f => f.status === 'exists_skipped'));

    // With --force overwrites cleanly
    const forced = initRepository({cwd: dir, write: true, force: true, publishProof: true});
    assert.ok(forced.files.every(f => f.status === 'overwritten'));
    const wf = fs.readFileSync(path.join(dir, '.github', 'workflows', 'anti-tautology.yml'), 'utf8');
    assert.ok(wf.includes('publish-proof: "true"'));

    // Private + publish-proof MUST fail closed
    assert.throws(
      () => initRepository({cwd: dir, privateRepo: true, publishProof: true, write: false}),
      err => err.code === 'private_publish_forbidden',
    );

    // Validation guards
    assert.throws(() => cleanInitRepoSlug('../evil/repo'), err => err.code === 'invalid_field');
    assert.throws(() => initRepository({cwd: dir, actionSha: 'not-a-sha'}), err => err.code === 'invalid_field');
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
});

test('W118 gitbills init: every generated file scans Grade A (0 findings) under GitBills own 14-rule preflight', () => {
  const specs = buildInitFiles({repo: 'acme/widgets', privateRepo: false, publishProof: false});
  for (const s of specs) {
    assert.match(s.content, /^[\n -~]+$/, `${s.path} is strict LF ASCII`);
    const lines = s.content.replace(/\n$/, '').split('\n');
    const diff = [
      `diff --git a/${s.path} b/${s.path}`,
      'new file mode 100644',
      '--- /dev/null',
      `+++ b/${s.path}`,
      `@@ -0,0 +1,${lines.length} @@`,
      ...lines.map(l => `+${l}`),
      '',
    ].join('\n');
    const rep = evaluatePreflight({diff, title: `chore: add ${s.path}`});
    assert.equal(rep.risk_grade, 'A', `${s.path} security findings: ${JSON.stringify(rep.signals)}`);
  }
});

test('W118 gitbills init CLI & 26th MCP tool gitbills_init match byte-for-byte across Node and Python', async () => {
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_init');
  assert.ok(tool, 'gitbills_init registered in MCP_TOOLS');
  assert.equal(MCP_TOOLS.length, 26);

  const dirNode = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-node-'));
  const dirPy = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-py-'));
  try {
    const outNode = [];
    const rcNode = await main(['init', '--repo', 'octo/demo', '--cwd', dirNode, '--json'], {out: s => outNode.push(s), err: () => {}});
    assert.equal(rcNode, 0);

    const pyJson = runPy(
      'import sys; from gitbills.cli import main; out=[]; rc=main(["init","--repo","octo/demo","--cwd",sys.argv[1],"--json"], out=out.append, err=lambda s:None); assert rc==0; print("\\n".join(out))',
      [dirPy],
    ).trim();
    assert.equal(outNode.join('\n').trim(), pyJson.replace(/\r\n/g, '\n'), 'Node and Python init --json byte parity');

    // Every written file must be byte-for-byte identical between Node and Python
    for (const rel of ['.mcp.json', '.vscode/mcp.json', 'AGENTS.md', '.github/workflows/anti-tautology.yml', '.github/PULL_REQUEST_TEMPLATE.md']) {
      const a = fs.readFileSync(path.join(dirNode, rel), 'utf8');
      const b = fs.readFileSync(path.join(dirPy, rel), 'utf8');
      assert.equal(a, b, `file parity: ${rel}`);
    }

    // Terminal & Markdown formatters match byte-for-byte
    const parsed = JSON.parse(pyJson);
    const pyFmt = runPy(
      'import json, sys; from gitbills.init_repo import format_init_terminal, format_init_markdown; r=json.loads(sys.argv[1]); print(json.dumps([format_init_terminal(r), format_init_markdown(r)]))',
      [pyJson],
    );
    const [pyTerm, pyMd] = JSON.parse(pyFmt);
    assert.equal(formatInitTerminal(parsed), pyTerm);
    assert.equal(formatInitMarkdown(parsed), pyMd);

    // MCP gitbills_init dry-run parity
    const dirMcp = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-mcp-'));
    try {
      const req = {jsonrpc: '2.0', id: 7, method: 'tools/call', params: {name: 'gitbills_init', arguments: {cwd: dirMcp, repo: 'octo/demo'}}};
      const nodeRes = await handleMcpMessage(req, {env: {}});
      const pyResStr = runPy(
        'import json, sys; from gitbills.mcp import handle_mcp_message; print(json.dumps(handle_mcp_message(json.loads(sys.argv[1]), {})))',
        [JSON.stringify(req)],
      );
      const pyRes = JSON.parse(pyResStr);
      assert.deepEqual(nodeRes.result.structuredContent, pyRes.result.structuredContent);
      assert.equal(nodeRes.result.structuredContent.write, false);
      assert.equal(fs.existsSync(path.join(dirMcp, '.mcp.json')), false, 'MCP defaults to safe dry-run');
    } finally {
      fs.rmSync(dirMcp, {recursive: true, force: true});
    }
  } finally {
    fs.rmSync(dirNode, {recursive: true, force: true});
    fs.rmSync(dirPy, {recursive: true, force: true});
  }
});
