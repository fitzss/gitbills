import {createHash} from 'node:crypto';

const HIDDEN_RANGES = [
  [0x00, 0x1f], [0x7f, 0x9f], [0xad, 0xad], [0x34f, 0x34f], [0x61c, 0x61c], [0x115f, 0x1160], [0x17b4, 0x17b5],
  [0x180e, 0x180e], [0x200b, 0x200f], [0x2028, 0x202e], [0x2060, 0x206f], [0x3164, 0x3164], [0xd800, 0xdfff],
  [0xfeff, 0xfeff], [0xffa0, 0xffa0], [0xfff9, 0xfffb], [0xe0000, 0xe007f],
];
const SPACE_LIKE = new Set([0x09, 0x0a, 0x0b, 0x0c, 0x0d]);
export const isHiddenCodePoint = cp => HIDDEN_RANGES.some(([a, b]) => cp >= a && cp <= b);
const uPlus = cp => `[U+${cp.toString(16).toUpperCase().padStart(4, '0')}]`;

export function displayText(value, max = 200) {
  const out = [];
  let n = 0;
  for (const ch of String(value ?? '')) {
    if (n === max) { out.push('...'); break; }
    const cp = ch.codePointAt(0);
    out.push(SPACE_LIKE.has(cp) ? ' ' : isHiddenCodePoint(cp) ? uPlus(cp) : ch);
    n++;
  }
  return out.join('').trim();
}

export function mdCode(value, max = 120) {
  const s = displayText(value, max).replace(/`/g, "'").replace(/\|/g, '/');
  return `\`${s || '?'}\``;
}

export function asciiJson(value, indent = 2) {
  return JSON.stringify(value, null, indent).replace(/[\x7f-\uffff]/g, c => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`);
}

export const sha256Hex = data => createHash('sha256').update(typeof data === 'string' ? Buffer.from(data, 'utf8') : data).digest('hex');

const LONE_SURROGATE_RE = /[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/;
export const hasLoneSurrogate = s => LONE_SURROGATE_RE.test(s);

export const decodeUtf8 = bytes => new TextDecoder('utf-8', {ignoreBOM: true}).decode(bytes);

export function codePointLength(s) {
  let n = 0;
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c >= 0xd800 && c <= 0xdbff && i + 1 < s.length) {
      const d = s.charCodeAt(i + 1);
      if (d >= 0xdc00 && d <= 0xdfff) i++;
    }
    n++;
  }
  return n;
}

export function sliceCodePoints(s, max) {
  if (s.length <= max) return s;
  let n = 0, i = 0;
  while (i < s.length && n < max) {
    const c = s.charCodeAt(i);
    i += c >= 0xd800 && c <= 0xdbff && i + 1 < s.length && (s.charCodeAt(i + 1) & 0xfc00) === 0xdc00 ? 2 : 1;
    n++;
  }
  return s.slice(0, i);
}

export class GitBillsError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'GitBillsError';
    this.code = code;
  }
}
export const fail = (code, message) => { throw new GitBillsError(code, message); };
