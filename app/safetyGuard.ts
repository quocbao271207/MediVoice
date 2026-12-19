// Pure client-side VI⇄EN safety guard ported from MediVoice-public's safety_guard.py.
// Validates numbers/word-numbers, dose units, negations, meal/sleep timing, and drug names,
// and fixes common Vietnamese/English phonetic drug spellings from ASR.

import { ASR_PROTECTED, DRUG_ENTRIES } from './drugLexicon.ts';

export type SafetyIssue = {
  kind: 'number' | 'unit' | 'negation' | 'timing' | 'drug';
  message: string;
};

const BRIEF: Record<SafetyIssue['kind'], [string, string]> = {
  number: ['con số', 'numbers'],
  unit: ['đơn vị liều', 'dose unit'],
  negation: ['ý phủ định', 'negation'],
  timing: ['thời điểm uống', 'timing'],
  drug: ['tên thuốc', 'drug name'],
};

/** A few words per issue for the small note under the translation ("con số", "ý phủ định"). */
export function briefIssues(issues: SafetyIssue[], en = false): string[] {
  return [...new Set(issues.map(i => BRIEF[i.kind][en ? 1 : 0]))];
}

export interface SafetyResult {
  passed: boolean;
  issues: SafetyIssue[];
  warnings: string[];
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function stripDiacritics(s: string): string {
  return s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D');
}

// Replace phonetically transcribed drug names ("pa ra xê ta môn" -> "paracetamol").
export function correctAsrDrugs(text: string, lang: 'vi' | 'en'): string {
  if (!text || !text.trim()) return text;
  // Protect scientific terms that share roots with drug names.
  const protectedRanges: Array<[number, number]> = [];
  for (const term of ASR_PROTECTED) {
    const re = new RegExp(escapeRe(term), 'gi');
    let m: RegExpExecArray | null;
    while ((m = re.exec(text))) {
      protectedRanges.push([m.index, m.index + m[0].length]);
    }
  }
  const overlapsProtected = (start: number, end: number) =>
    protectedRanges.some(([ps, pe]) => start < pe && end > ps);

  let out = text;
  const candidates: Array<{ spoken: string; canonical: string }> = [];
  for (const entry of DRUG_ENTRIES) {
    const canonical = (lang === 'en' ? entry.en[0] : entry.vi[0]) || entry.id;
    const spoken = lang === 'en' ? entry.en_spoken : entry.vi_spoken;
    for (const s of spoken) {
      if (s.trim().length >= 4) candidates.push({ spoken: s.trim(), canonical });
    }
  }
  // Longer phrases first to avoid partial replacements.
  candidates.sort((a, b) => b.spoken.length - a.spoken.length);

  for (const { spoken, canonical } of candidates) {
    const re = new RegExp(`(?<![\\p{L}\\p{N}])${escapeRe(spoken)}(?![\\p{L}\\p{N}])`, 'giu');
    out = out.replace(re, (match, offset: number) => {
      if (overlapsProtected(offset, offset + match.length)) return match;
      return canonical;
    });
  }
  return out;
}

function normNum(raw: string): string {
  const n = Number(raw.replace(',', '.'));
  return Number.isFinite(n) ? String(n) : raw;
}

function extractNumbers(text: string, lang: 'vi' | 'en'): string[] {
  const nums = new Set<string>();
  const lower = text.toLowerCase();

  for (const m of lower.matchAll(/\d+(?:[.,]\d+)?/g)) {
    nums.add(normNum(m[0]));
  }

  if (lang === 'en') {
    if (/\b(once)\b/.test(lower)) nums.add('1');
    if (/\b(twice)\b/.test(lower)) nums.add('2');
    if (/\b(half)\b/.test(lower)) nums.add('0.5');
    const enWords: Record<string, string> = {
      one: '1', two: '2', three: '3', four: '4', five: '5',
      six: '6', seven: '7', eight: '8', nine: '9', ten: '10',
      twelve: '12', fifteen: '15', twenty: '20', thirty: '30',
    };
    for (const [w, d] of Object.entries(enWords)) {
      if (new RegExp(`\\b${w}\\b`).test(lower)) nums.add(d);
    }
  } else {
    if (/(?<![\p{L}])một\s+nửa|nửa\s+(viên|gói|thìa|muỗng|giờ|tiếng)/iu.test(lower)) nums.add('0.5');
    const viWords: Array<[RegExp, string]> = [
      [/(?<![\p{L}])(một|mốt)(?![\p{L}])/iu, '1'],
      [/(?<![\p{L}])hai(?![\p{L}])/iu, '2'],
      [/(?<![\p{L}])ba(?![\p{L}])/iu, '3'],
      [/(?<![\p{L}])(bốn|tư)(?![\p{L}])/iu, '4'],
      [/(?<![\p{L}])năm(?![\p{L}])/iu, '5'],
      [/(?<![\p{L}])sáu(?![\p{L}])/iu, '6'],
      [/(?<![\p{L}])bảy(?![\p{L}])/iu, '7'],
      [/(?<![\p{L}])tám(?![\p{L}])/iu, '8'],
      [/(?<![\p{L}])chín(?![\p{L}])/iu, '9'],
      [/(?<![\p{L}])mười(?![\p{L}])/iu, '10'],
    ];
    for (const [re, d] of viWords) {
      if (re.test(lower)) {
        // Ignore "năm" when it means year ("một năm", "năm nay", "năm ngoái") unless paired with dose/count.
        if (d === '5' && /\b(năm nay|năm ngoái|năm sau|hàng năm|mỗi năm|\d+\s+năm)\b/iu.test(lower)) continue;
        // Ignore "một chút/một ít" (a little) from triggering strict dose mismatch.
        if (d === '1' && /\b(một chút|một ít|một lát|một xíu)\b/iu.test(lower) && !/\b(một\s+(viên|lần|gói|giọt|ống|ngày|tuần|tháng|giờ|tiếng))\b/iu.test(lower)) continue;
        nums.add(d);
      }
    }
  }
  return Array.from(nums).sort();
}

const UNIT_GROUPS: Array<[string, RegExp]> = [
  ['mg', /\b(?:mg|miligam|milligrams?)\b/iu],
  ['g', /\b(?:gram|grams?|gam)\b|\d+\s*g\b/iu],
  ['mcg', /\b(?:mcg|µg|ug|micrograms?)\b/iu],
  ['ml', /\b(?:ml|mililít|milliliters?|millilitres?)\b/iu],
  ['tablet', /\b(?:viên|tablets?|pills?|capsules?|caps?)\b/iu],
  ['sachet', /\b(?:gói|sachets?|packets?)\b/iu],
  ['drop', /\b(?:giọt|drops?)\b/iu],
  ['unit_iu', /\b(?:iu|ui|đơn vị quốc tế)\b/iu],
  ['pct', /%|\b(?:phần trăm|percent)\b/iu],
];

function extractUnits(text: string): string[] {
  const found: string[] = [];
  for (const [id, re] of UNIT_GROUPS) {
    if (re.test(text)) found.push(id);
  }
  return found;
}

function hasNegation(text: string, lang: 'vi' | 'en'): boolean {
  const lower = text.trim().toLowerCase();
  if (lang === 'en') {
    // Every contraction counts ("couldn't", "hasn't", "isn't"), with a straight or a curly apostrophe.
    const plain = lower.replace(/[\u2018\u2019\u02bc]/g, "'");
    return /\b(?:no|not|never|none|neither|nor|without|cannot|unable|avoid|stop taking)\b/i.test(plain)
      || /\b[a-z]+n't\b/i.test(plain)
      || /\b(?:allergy|allergic)\s+to\s+nothing\b/i.test(plain);
  }
  // Ignore Vietnamese sentence-final question particle ("...không?" / "...chưa?").
  let cleaned = lower
    .replace(/\b(không|chưa|phải không|đúng không)\s*[?？!.]*$/iu, '')
    .replace(/\b(không sao|không có chi|không vấn đề gì|đừng ngại)\b/iu, '')
    .replace(/\b(có\s+[^\s?]{1,20}\s+không)\b/iu, '');
  return /(?<![\p{L}])(không|chưa|chẳng|đừng|chớ|tránh|cấm|tuyệt đối không|ngừng|không được)(?![\p{L}])/iu.test(cleaned);
}

const TIMING_RULES: Array<[string, RegExp, RegExp]> = [
  ['before_meal', /\b(trước\s+(?:khi\s+)?ăn|trước\s+bữa|lúc\s+đói|bụng\s+đói)\b/iu, /\b(before\s+(?:meals?|eating|food)|empty\s+stomach)\b/i],
  ['after_meal', /\b(sau\s+(?:khi\s+)?ăn|sau\s+bữa|khi\s+no|bụng\s+no)\b/iu, /\b(after\s+(?:meals?|eating|food)|with\s+food|on\s+a\s+full\s+stomach)\b/i],
  ['bedtime', /\b(trước\s+khi\s+ngủ|lúc\s+đi\s+ngủ|ban\s+đêm|buổi\s+tối)\b/iu, /\b(before\s+bed|at\s+bedtime|at\s+night|in\s+the\s+evening)\b/i],
  ['morning', /\b(buổi\s+sáng|mỗi\s+sáng|sáng\s+sớm)\b/iu, /\b(in\s+the\s+morning|every\s+morning|each\s+morning)\b/i],
];

function extractTiming(text: string, lang: 'vi' | 'en'): string[] {
  const res: string[] = [];
  for (const [id, viRe, enRe] of TIMING_RULES) {
    if ((lang === 'vi' ? viRe : enRe).test(text)) res.push(id);
  }
  return res;
}

function extractDrugs(text: string): string[] {
  const lower = stripDiacritics(text.toLowerCase());
  const found: string[] = [];
  for (const entry of DRUG_ENTRIES) {
    const spellings = [...entry.vi, ...entry.en];
    const hit = spellings.some(sp => {
      const norm = stripDiacritics(sp.toLowerCase());
      if (norm.length < 4) return false;
      return new RegExp(`(?<![a-z0-9])${escapeRe(norm)}(?![a-z0-9])`, 'i').test(lower);
    });
    if (hit) found.push(entry.id);
  }
  return found;
}

export function validateTranslation(
  source: string,
  target: string,
  from: 'vi' | 'en',
  to: 'vi' | 'en',
): SafetyResult {
  const issues: SafetyIssue[] = [];
  if (!source?.trim() || !target?.trim()) {
    return { passed: true, issues: [], warnings: [] };
  }

  // 1. Numbers & word numbers (critical for dosage/frequency).
  const srcNums = extractNumbers(source, from);
  const dstNums = extractNumbers(target, to);
  const missingNums = srcNums.filter(n => !dstNums.includes(n));
  const extraNums = dstNums.filter(n => !srcNums.includes(n));
  if (missingNums.length || extraNums.length) {
    const parts: string[] = [];
    if (missingNums.length) parts.push(`thiếu số ${missingNums.join(', ')}`);
    if (extraNums.length) parts.push(`dư số ${extraNums.join(', ')}`);
    issues.push({
      kind: 'number',
      message: `Con số/liều dùng không khớp (${parts.join('; ')}).`,
    });
  }

  // 2. Units.
  const srcUnits = extractUnits(source);
  const dstUnits = extractUnits(target);
  const missingUnits = srcUnits.filter(u => !dstUnits.includes(u));
  if (missingUnits.length) {
    issues.push({
      kind: 'unit',
      message: `Đơn vị liều dùng có thể bị rơi mất (${missingUnits.join(', ')}).`,
    });
  }

  // 3. Negation preservation.
  const srcNeg = hasNegation(source, from);
  const dstNeg = hasNegation(target, to);
  if (srcNeg !== dstNeg) {
    issues.push({
      kind: 'negation',
      message: srcNeg
        ? 'Câu gốc có phủ định ("không/đừng/chưa") nhưng bản dịch có thể đã làm mất ý phủ định.'
        : 'Bản dịch xuất hiện ý phủ định nhưng câu gốc không có.',
    });
  }

  // 4. Meal/sleep timing.
  const srcTiming = extractTiming(source, from);
  const dstTiming = extractTiming(target, to);
  if (srcTiming.includes('before_meal') && dstTiming.includes('after_meal') && !srcTiming.includes('after_meal')) {
    issues.push({ kind: 'timing', message: 'Cảnh báo đảo ngược thời điểm uống thuốc (trước ăn ↔ sau ăn).' });
  } else if (srcTiming.includes('after_meal') && dstTiming.includes('before_meal') && !srcTiming.includes('before_meal')) {
    issues.push({ kind: 'timing', message: 'Cảnh báo đảo ngược thời điểm uống thuốc (sau ăn ↔ trước ăn).' });
  } else if (srcTiming.includes('morning') && dstTiming.includes('bedtime') && !srcTiming.includes('bedtime')) {
    issues.push({ kind: 'timing', message: 'Cảnh báo lệch buổi uống thuốc (sáng ↔ tối/trước ngủ).' });
  } else if (srcTiming.includes('bedtime') && dstTiming.includes('morning') && !srcTiming.includes('morning')) {
    issues.push({ kind: 'timing', message: 'Cảnh báo lệch buổi uống thuốc (tối/trước ngủ ↔ sáng).' });
  }

  // 5. Drug names.
  const srcDrugs = extractDrugs(source);
  const dstDrugs = extractDrugs(target);
  const missingDrugs = srcDrugs.filter(d => !dstDrugs.includes(d));
  if (missingDrugs.length) {
    issues.push({
      kind: 'drug',
      message: `Tên thuốc có thể bị biến đổi hoặc rơi mất (${missingDrugs.join(', ')}).`,
    });
  }

  return {
    passed: issues.length === 0,
    issues,
    warnings: issues.map(i => i.message),
  };
}
