import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

import {
  INIT_DEFAULT_ACTION_LABEL,
  INIT_DEFAULT_ACTION_SHA,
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

test('gitbills init: lean 1-file default, --all (5 files), individual flags, skip/force, and private+publish-proof fail-closed', () => {
  assert.equal(INIT_DEFAULT_ACTION_SHA, '98372767e7d187420b70f8f8aafcf1b9fb5c53bb');
  assert.equal(INIT_DEFAULT_ACTION_LABEL, 'v0.17.0');

  assert.deepEqual(buildInitFiles({repo: 'acme/widgets'}).map(f => f.path), [
    '.github/workflows/anti-tautology.yml',
  ]);
  assert.deepEqual(buildInitFiles({repo: 'acme/widgets', mcp: true}).map(f => f.path), [
    '.github/workflows/anti-tautology.yml',
    '.mcp.json',
    '.vscode/mcp.json',
  ]);
  assert.deepEqual(buildInitFiles({repo: 'acme/widgets', agentsMd: true}).map(f => f.path), [
    '.github/workflows/anti-tautology.yml',
    'AGENTS.md',
  ]);
  assert.deepEqual(buildInitFiles({repo: 'acme/widgets', prTemplate: true}).map(f => f.path), [
    '.github/PULL_REQUEST_TEMPLATE.md',
    '.github/workflows/anti-tautology.yml',
  ]);
  assert.deepEqual(buildInitFiles({repo: 'acme/widgets', all: true}).map(f => f.path), [
    '.github/PULL_REQUEST_TEMPLATE.md',
    '.github/workflows/anti-tautology.yml',
    '.mcp.json',
    '.vscode/mcp.json',
    'AGENTS.md',
  ]);

  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-'));
  try {
    fs.mkdirSync(path.join(dir, '.git'), {recursive: true});
    fs.writeFileSync(
      path.join(dir, '.git', 'config'),
      '[remote "origin"]\n\turl = https://github.com/acme/widgets.git\n',
      'utf8',
    );

    // Default dry-run: only anti-tautology.yml
    const dry = initRepository({cwd: dir, write: false});
    assert.equal(dry.protocol, INIT_PROTOCOL);
    assert.equal(dry.version, VERSION);
    assert.equal(dry.repo, 'acme/widgets');
    assert.equal(dry.write, false);
    assert.deepEqual(dry.files.map(f => f.path), ['.github/workflows/anti-tautology.yml']);
    assert.ok(dry.files.every(f => f.status === 'would_create'));
    assert.equal(fs.existsSync(path.join(dir, '.github', 'workflows', 'anti-tautology.yml')), false);

    // Default write: creates only anti-tautology.yml
    const writtenLean = initRepository({cwd: dir, write: true});
    assert.equal(writtenLean.write, true);
    assert.deepEqual(writtenLean.files.map(f => f.path), ['.github/workflows/anti-tautology.yml']);
    assert.equal(writtenLean.files[0].status, 'created');
    assert.equal(fs.existsSync(path.join(dir, '.github', 'workflows', 'anti-tautology.yml')), true);
    assert.equal(fs.existsSync(path.join(dir, '.mcp.json')), false);
    assert.equal(fs.existsSync(path.join(dir, 'AGENTS.md')), false);
    assert.equal(writtenLean.readme_badge_markdown, '[![GitBills](https://gitbills.com/badge/repo/acme/widgets.svg)](https://gitbills.com/acme/widgets)');

    // Second run with all: true skips existing anti-tautology.yml and creates the 4 optional files
    const writtenAll = initRepository({cwd: dir, write: true, all: true});
    assert.equal(writtenAll.files.length, 5);
    assert.equal(writtenAll.files.find(f => f.path === '.github/workflows/anti-tautology.yml').status, 'exists_skipped');
    assert.equal(writtenAll.files.filter(f => f.status === 'created').length, 4);

    const mcp = JSON.parse(fs.readFileSync(path.join(dir, '.mcp.json'), 'utf8'));
    assert.equal(mcp.mcpServers.gitbills.url, 'https://gitbills.com/mcp');
    const vscodeMcp = JSON.parse(fs.readFileSync(path.join(dir, '.vscode', 'mcp.json'), 'utf8'));
    assert.equal(vscodeMcp.servers.gitbills.url, 'https://gitbills.com/mcp');

    const prTpl = fs.readFileSync(path.join(dir, '.github', 'PULL_REQUEST_TEMPLATE.md'), 'utf8');
    const agentsMd = fs.readFileSync(path.join(dir, 'AGENTS.md'), 'utf8');
    assert.ok(!prTpl.includes('GitBills-Clearing-Tx') && !prTpl.includes('self-vouch'));
    assert.ok(!agentsMd.includes('GitBills-Clearing-Tx') && !agentsMd.includes('self-vouch'));

    // With --force overwrites cleanly
    const forced = initRepository({cwd: dir, write: true, force: true, all: true, publishProof: true});
    assert.ok(forced.files.every(f => f.status === 'overwritten'));
    const wf = fs.readFileSync(path.join(dir, '.github', 'workflows', 'anti-tautology.yml'), 'utf8');
    assert.ok(wf.includes('publish-proof: "true"'));
    assert.ok(wf.includes(`fitzss/gitbills@${INIT_DEFAULT_ACTION_SHA} # ${INIT_DEFAULT_ACTION_LABEL}`));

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

test('gitbills init: every generated file scans Grade A (0 findings) under GitBills own 14-rule preflight', () => {
  const specs = buildInitFiles({repo: 'acme/widgets', privateRepo: false, publishProof: false, all: true});
  assert.equal(specs.length, 5);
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

test('gitbills init CLI & gitbills_init MCP match byte-for-byte across Node and Python for default, --all, and individual flags', async () => {
  const tool = MCP_TOOLS.find(t => t.name === 'gitbills_init');
  assert.ok(tool, 'gitbills_init registered in MCP_TOOLS');
  assert.equal(MCP_TOOLS.length, 27);

  const flagCombos = [
    [],
    ['--mcp'],
    ['--agents-md'],
    ['--pr-template'],
    ['--all'],
  ];

  for (const extraFlags of flagCombos) {
    const dirNode = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-node-'));
    const dirPy = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-py-'));
    try {
      const outNode = [];
      const rcNode = await main(['init', '--repo', 'octo/demo', '--cwd', dirNode, ...extraFlags, '--json'], {
        out: s => outNode.push(s),
        err: () => {},
      });
      assert.equal(rcNode, 0);

      const pyJson = runPy(
        'import json, sys; from gitbills.cli import main; out=[]; flags=json.loads(sys.argv[2]); rc=main(["init","--repo","octo/demo","--cwd",sys.argv[1],*flags,"--json"], out=out.append, err=lambda s:None); assert rc==0; print("\\n".join(out))',
        [dirPy, JSON.stringify(extraFlags)],
      ).trim().replace(/\r\n/g, '\n');
      assert.equal(outNode.join('\n').trim(), pyJson, `Node and Python init --json byte parity for ${extraFlags.join(' ') || 'default'}`);

      const parsed = JSON.parse(pyJson);
      for (const item of parsed.files) {
        const a = fs.readFileSync(path.join(dirNode, item.path), 'utf8');
        const b = fs.readFileSync(path.join(dirPy, item.path), 'utf8');
        assert.equal(a, b, `file parity: ${item.path}`);
      }

      if (extraFlags.includes('--all')) {
        const pyFmt = runPy(
          'import json, sys; from gitbills.init_repo import format_init_terminal, format_init_markdown; r=json.loads(sys.argv[1]); print(json.dumps([format_init_terminal(r), format_init_markdown(r)]))',
          [pyJson],
        );
        const [pyTerm, pyMd] = JSON.parse(pyFmt);
        assert.equal(formatInitTerminal(parsed), pyTerm);
        assert.equal(formatInitMarkdown(parsed), pyMd);
      }
    } finally {
      fs.rmSync(dirNode, {recursive: true, force: true});
      fs.rmSync(dirPy, {recursive: true, force: true});
    }
  }

  // MCP gitbills_init dry-run parity across default (1 file), individual flags, and all=true (5 files)
  const dirMcp = fs.mkdtempSync(path.join(os.tmpdir(), 'gb-init-mcp-'));
  try {
    for (const mcpArgs of [
      {cwd: dirMcp, repo: 'octo/demo'},
      {cwd: dirMcp, repo: 'octo/demo', mcp: true},
      {cwd: dirMcp, repo: 'octo/demo', agents_md: true, pr_template: true},
      {cwd: dirMcp, repo: 'octo/demo', all: true},
    ]) {
      const req = {jsonrpc: '2.0', id: 7, method: 'tools/call', params: {name: 'gitbills_init', arguments: mcpArgs}};
      const nodeRes = await handleMcpMessage(req, {env: {}});
      const pyResStr = runPy(
        'import json, sys; from gitbills.mcp import handle_mcp_message; print(json.dumps(handle_mcp_message(json.loads(sys.argv[1]), {})))',
        [JSON.stringify(req)],
      );
      const pyRes = JSON.parse(pyResStr);
      assert.deepEqual(nodeRes.result.structuredContent, pyRes.result.structuredContent);
      assert.equal(nodeRes.result.structuredContent.write, false);
    }
    assert.equal(fs.existsSync(path.join(dirMcp, '.github', 'workflows', 'anti-tautology.yml')), false, 'MCP defaults to safe dry-run');

    // Non-boolean flag rejection parity
    const badReq = {jsonrpc: '2.0', id: 8, method: 'tools/call', params: {name: 'gitbills_init', arguments: {cwd: dirMcp, all: 'yes'}}};
    const badNode = await handleMcpMessage(badReq, {env: {}});
    const badPy = JSON.parse(runPy(
      'import json, sys; from gitbills.mcp import handle_mcp_message; print(json.dumps(handle_mcp_message(json.loads(sys.argv[1]), {})))',
      [JSON.stringify(badReq)],
    ));
    assert.equal(badNode.result.isError, true);
    assert.deepEqual(badNode.result.structuredContent, badPy.result.structuredContent);
  } finally {
    fs.rmSync(dirMcp, {recursive: true, force: true});
  }
});
