
function stripIllegalXmlChars(s) {
  let out = '';
  for (let i = 0; i < s.length; i++) {
    const code = s.charCodeAt(i);
    if (code === 0x09 || code === 0x0A || code === 0x0D) { out += s[i]; continue; }
    if (code < 0x20) continue; // the remaining C0 control characters
    if (code >= 0xD800 && code <= 0xDBFF && i + 1 < s.length) {
      const next = s.charCodeAt(i + 1);
      if (next >= 0xDC00 && next <= 0xDFFF) { out += s[i] + s[i + 1]; i++; continue; }
      continue; // lone high surrogate
    }
    if (code >= 0xDC00 && code <= 0xDFFF) continue; // lone low surrogate
    out += s[i];
  }
  return out;
}

function escapeXml(value) {
  return stripIllegalXmlChars(String(value))
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function collectFindings(report) {
  const findings = [];
  for (const s of report.signals ?? []) {
    findings.push({name: s.rule, type: s.severity, message: `${s.rule}: ${s.detail}`});
  }
  for (const reason of report.slop_reasons ?? []) {
    findings.push({name: 'slop', type: 'slop', message: reason});
  }
  for (const violation of report.policy?.violations ?? []) {
    findings.push({name: violation, type: 'policy', message: violation});
  }
  return findings;
}

export function formatPreflightJunit(report) {
  const findings = collectFindings(report);
  const tests = findings.length > 0 ? findings.length : 1;
  const failures = findings.length;
  const lines = [];
  lines.push('<?xml version="1.0" encoding="UTF-8"?>');
  lines.push(`<testsuites name="gitbills-preflight" tests="${tests}" failures="${failures}">`);
  lines.push(`  <testsuite name="gitbills-preflight" tests="${tests}" failures="${failures}">`);
  if (findings.length === 0) {
    lines.push('    <testcase name="gitbills.preflight" classname="gitbills"/>');
  } else {
    for (const f of findings) {
      lines.push(`    <testcase name="${escapeXml(f.name)}" classname="gitbills.preflight">`);
      lines.push(`      <failure type="${escapeXml(f.type)}" message="${escapeXml(f.message)}"/>`);
      lines.push('    </testcase>');
    }
  }
  lines.push('  </testsuite>');
  lines.push('</testsuites>');
  return lines.join('\n') + '\n';
}
