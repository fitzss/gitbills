const { spawn } = require('child_process');

class PRNG {
  constructor(seed) { this.seed = seed; }
  next() { this.seed = (this.seed * 9301 + 49297) % 233280; return this.seed / 233280; }
  choice(arr) { return arr[Math.floor(this.next() * arr.length)]; }
  string(len) {
    const chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"\'{}[],.:';
    let res = '';
    for(let i=0; i<len; i++) res += this.choice(chars);
    return res;
  }
}

async function runServer(cmd, args, payloads) {
  return new Promise((resolve, reject) => {
    const proc = spawn(cmd, args);
    let stdout = Buffer.alloc(0);
    let stderr = Buffer.alloc(0);
    proc.stdout.on('data', d => stdout = Buffer.concat([stdout, d]));
    proc.stderr.on('data', d => stderr = Buffer.concat([stderr, d]));
    proc.on('close', code => resolve({ code, stdout, stderr }));
    proc.on('error', reject);
    
    // 批量注入 Payload 到 stdio
    payloads.forEach(p => proc.stdin.write(p + '\n'));
    proc.stdin.end();
  });
}

async function run() {
  const rng = new PRNG(20261209);
  const payloads = [];
  for (let i = 0; i < 1000; i++) {
    const type = rng.next();
    if (type < 0.1) payloads.push(rng.string(Math.floor(rng.next() * 100) + 10)); // 畸形 JSON
    else if (type < 0.3) payloads.push(JSON.stringify({ jsonrpc: "2.0", method: rng.string(10), id: i })); // 非法方法
    else payloads.push(JSON.stringify({ jsonrpc: "2.0", method: "tools/call", params: { name: rng.string(8), arguments: {} }, id: i })); // 未知工具
  }

  console.log('Payloads generated. Running Node server...');
  const nodeRes = await runServer('node', ['bin/gitbills.js', 'mcp'], payloads);
  console.log('Node finished. Running Python server...');
  const pyRes = await runServer('python', ['-m', 'gitbills', 'mcp'], payloads);
  
  console.log('Node stdout bytes:', nodeRes.stdout.length);
  console.log('Python stdout bytes:', pyRes.stdout.length);
  
  if (nodeRes.stdout.equals(pyRes.stdout)) {
    console.log('SUCCESS: 0 byte-level JSON disagreements.');
    process.exit(0);
  } else {
    console.error('MISMATCH DETECTED!');
    console.error('Node snippet:', nodeRes.stdout.slice(0, 300).toString());
    console.error('Python snippet:', pyRes.stdout.slice(0, 300).toString());
    process.exit(1);
  }
}

run().catch(console.error);
