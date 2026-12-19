// Emergency-phrase matcher for the red "Cảnh báo cấp cứu" alert, in the browser.
//
// A port of src/clinical/emergency.py for the hosts that send `emergency: null` on every turn
// (the Android and iOS apps): same phrase list (configs/emergency_terms.json), same rules, and
// matchTurn() returns the object match_turn() returns there. web/tests/emergency.test.ts keeps
// the two equal on web/tests/fixtures/emergency_parity.json, which
// scripts/make_emergency_parity.py writes from the Python reference.
//
// Self-contained: no DOM, no React, no network; the phrase list is the only import. To use the
// module elsewhere, copy this file and the JSON and change the import below.
//
// Levels (as in Python): "alert" = an affirmative mention; "notice" = the phrase negated in its
// clause, asked as a question or stated as a condition.
//
// Where JavaScript differs from Python's `re` and `str`, Python's behaviour is spelled out:
//   \w \b       Unicode letters and numbers in Python, ASCII-only here even with "u": class W.
//   \s strip()  Python's whitespace (no U+FEFF, but U+001C-U+001F and U+0085): class WS.
//   $           also matches before a newline that ends the string: END.
//   .           every character except "\n" (here also not \r, U+2028, U+2029): [^\n].
//   (?i)        only used on case-folded text, where it adds one thing: "i" also matches "ı".
//   casefold()  full case folding ("ß" -> "ss"), not toLowerCase(): casefold() below.
//   offsets     code points in Python, UTF-16 units here; they differ only with astral
//               characters (emoji, rare Han). Matching runs on UTF-16; everything Python counts
//               or reports (window sizes, start/end, the spoken form) is converted.

import TERMS_FILE from "./emergency_terms.json" with { type: "json" };

export const LANGS = ["vi", "en", "zh", "ko"] as const;
export type Lang = (typeof LANGS)[number];
export type Severity = "critical" | "high";
export type Level = "alert" | "notice";
export type Reason = "" | "negated" | "question" | "conditional";

const ALERT_SEVERITIES: readonly string[] = ["critical", "high"];
const NEG_WINDOW_WORDS = 4; // vi/en: cue at most this many words before the phrase
const NEG_WINDOW_CHARS = 4; // zh/ko: cue at most this many characters before the phrase

function isLang(lang: string): lang is Lang {
  return (LANGS as readonly string[]).includes(lang);
}

// ------------------------------------------------------------------ Python-compatible text
/** str.isspace() in Python: what `\s`, split() and strip() mean there. */
const WS = "\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const S = `[${WS}]`;
const NOT_S = `[^${WS}]`;
/** Python's `\w`, for use inside a character class. */
const W = "\\p{L}\\p{N}_";
/** Python's `$`. */
const END = "(?=\\n?$)";

/** For search(): no state between calls. */
const one = (source: string): RegExp => new RegExp(source, "u");
/** For finditer() and sub(): only ever used through matchAll() / replace(), which do not leave
 *  a position behind in the pattern. */
const all = (source: string): RegExp => new RegExp(source, "gu");
/** (?<!\w)(?:a|b)(?!\w); `extra` adds characters that also count as part of a word. */
const words = (alternatives: string, extra = ""): string =>
  `(?<![${W}${extra}])(?:${alternatives})(?![${W}${extra}])`;
/** Python's (?i) on case-folded text: an "i" in the pattern also matches a dotless "ı". */
const ignoreCase = (alternatives: string): string => alternatives.replaceAll("i", "[iı]");

const STRIP = all(`^${S}+|${S}+$`);
const SPLIT = one(`${S}+`);

function pyStrip(text: string): string {
  return text.replace(STRIP, "");
}

function pySplit(text: string): string[] {
  const body = pyStrip(text);
  return body ? body.split(SPLIT) : [];
}

function nfc(text: string): string {
  return (text ?? "").normalize("NFC");
}

const ASCII = /^[\x00-\x7f]*$/;
const CHEROKEE = /^[\u13a0-\u13fd\uab70-\uabbf]$/;

/** str.casefold(). Upper-casing then lower-casing one code point gives the full case folding
 *  for every character except these: "ı" folds to itself, "ẞ" to "ss", and Cherokee folds to
 *  its capital letters. (Checked against Python for every code point.) */
function casefold(text: string): string {
  if (ASCII.test(text)) return text.toLowerCase();
  let out = "";
  for (const ch of text) {
    if (ch === "ı") out += ch;
    else if (ch === "ẞ") out += "ss";
    else if (CHEROKEE.test(ch)) out += ch.toUpperCase();
    else out += ch.toUpperCase().toLowerCase();
  }
  return out;
}

const APOSTROPHES = /[’‘ʼ]/g;

/** NFC + casefold, with typographic apostrophes made ASCII. */
function fold(text: string): string {
  return casefold(nfc(text)).replace(APOSTROPHES, "'");
}

const NONSPACING_MARKS = /\p{Mn}/gu;

export function stripViDiacritics(text: string): string {
  return text.normalize("NFD").replaceAll("đ", "d").replaceAll("Đ", "D").replace(NONSPACING_MARKS, "").normalize("NFC");
}

const VI_MARKS = /[àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ]/iu;

// Code-point offsets (Python) <-> UTF-16 offsets (here). The same number unless the text has
// astral characters.
const SURROGATE = /[\ud800-\udfff]/;

function cpLength(text: string): number {
  return SURROGATE.test(text) ? Array.from(text).length : text.length;
}

/** UTF-16 offset -> code-point offset. */
function cpOffset(text: string, index: number): number {
  return SURROGATE.test(text) ? Array.from(text.slice(0, index)).length : index;
}

/** Code-point offset -> UTF-16 offset (past the end: the length, as a Python slice clamps). */
function unitOffset(text: string, offset: number): number {
  if (!SURROGATE.test(text)) return Math.min(offset, text.length);
  let index = 0;
  let left = offset;
  for (const ch of text) {
    if (left-- <= 0) break;
    index += ch.length;
  }
  return index;
}

/** text[start:end] with code-point offsets. */
function cpSlice(text: string, start: number, end: number): string {
  return SURROGATE.test(text) ? Array.from(text).slice(start, end).join("") : text.slice(start, end);
}

/** The first `count` code points from UTF-16 offset `index`. */
function cpTake(text: string, index: number, count: number): string {
  return Array.from(text.slice(index, index + 2 * count)).slice(0, count).join("");
}

// ------------------------------------------------------------------ cues
const QUESTION_MARK = /[?？]/;
const STATEMENT_END = /[.!]/;

/** Every cue pattern. Compiled on first use, not while the module loads: an engine without
 *  lookbehind (Safari before 16.4) then fails inside findMentions(), where createTurnMatcher()
 *  turns the error into "no result", instead of stopping the page that imports this file. */
function compileCues() {
  // Negation cues that, before the phrase in the same clause, make it a negated mention.
  const NEG_BEFORE: Record<Lang, RegExp> = {
    vi: all(
      words("không còn|không hề bị|không hề|không có|không bị|không thấy|không|chưa|chẳng|chả|đừng|đã hết|hết bị|đỡ|bớt"),
    ),
    en: all(
      words(
        "no|not|never|without|denies|denied|deny|" +
          "don't|doesn't|didn't|isn't|aren't|wasn't|weren't|haven't|hasn't|hadn't|" +
          "do not|does not|did not|is not|are not|was not|has not|have not|" +
          "no longer|free of|no more|negative for|ruled out",
        "'",
      ),
    ),
    zh: all("不|(?<!有)没有|没(?!有)|无|未|否认|并非"), // "有没有" asks, it does not negate
    ko: all(`(?<![가-힣])안(?=${S})|(?<![가-힣])못(?=${S})`),
  };
  // Korean negates after the predicate ("가슴 통증은 없어요", "아프지 않아요").
  const NEG_AFTER_KO = one("^[^.!?。！？,]{0,8}?(?:없|않|아니)");
  const STILL = one(`${words("vẫn|vẫn còn|lại|still|again|but")}|还|仍|又|여전히|아직도`);

  const CONDITIONAL: Record<Lang, RegExp> = {
    vi: one(words("nếu|lỡ|trường hợp|hễ|phòng khi|khi nào thấy|khi nào có")),
    en: one(words("if|in case|should you|whenever|unless", "'")),
    zh: one("如果|要是|万一|假如|若|一旦"),
    ko: one("만약|만일|경우에"),
  };
  // Korean conditional ending right after the phrase ("가슴이 아프면", "숨이 차면").
  const KO_COND_AFTER = one(`^${NOT_S}{0,3}?(?:으면|면|거든)`);

  const QUESTION_END = one(`[?？]${S}*${END}`);
  // "Chị có (bị) khó thở không" without a question mark (ASR may drop it).
  const VI_QUESTION = one(`${words("có")}[^\\n]*(?<![${W}])(?:không|chưa)${S}*${END}`);
  const VI_CO = one(words("có"));
  const EN_QUESTION_START = one(
    `^${S}*(?:${ignoreCase(
      "do|does|did|are|is|was|were|have|has|had|any|can|could|will|would|how|what|when|where|why|who",
    )})(?![${W}'])`,
  );
  const EN_OR_ANY = one(`^${S}*(?:or|any)(?![${W}])`);
  const ZH_QUESTION = one(`(?:吗|么|呢|有没有|是不是|会不会)${S}*[?？。]?${S}*${END}|有没有|是否`);
  const KO_QUESTION = one(`(?:까|나요|가요|세요\\?|어요\\?|니)${S}*[?？]?${S}*${END}`);

  const CLAUSE_SPLIT: Record<Lang, RegExp> = {
    vi: all(`[,;:.!?…\\n]+|${words("nhưng mà|nhưng|tuy nhiên")}`),
    en: all(`[,;:.!?…\\n]+|${words("but|however|although|though", "'")}`),
    zh: all("[，,；;：:。！？!?…\\n]+|但是|可是|不过"),
    ko: all("[,;:.!?…\\n]+|하지만|그런데|그러나"),
  };
  const SENTENCE_SPLIT = all("[.!?。！？\\n]+");
  const STANDALONE_FILLER = one(
    `^(?:${ignoreCase("please|oh|god|someone|somebody|làm ơn|ơi|trời ơi|bác sĩ ơi|ai đó|请|快|医生|선생님|제발")})?${S}*`,
  );
  const STANDALONE_TAIL = all(`${S}*(?:${ignoreCase("ơi|với|please|now|đi")})${END}`);

  return {
    NEG_BEFORE,
    NEG_AFTER_KO,
    STILL,
    CONDITIONAL,
    KO_COND_AFTER,
    QUESTION_END,
    VI_QUESTION,
    VI_CO,
    EN_QUESTION_START,
    EN_OR_ANY,
    ZH_QUESTION,
    KO_QUESTION,
    CLAUSE_SPLIT,
    SENTENCE_SPLIT,
    STANDALONE_FILLER,
    STANDALONE_TAIL,
  };
}

let compiledCues: ReturnType<typeof compileCues> | undefined;

function cues(): ReturnType<typeof compileCues> {
  compiledCues ??= compileCues();
  return compiledCues;
}

// ------------------------------------------------------------------ phrase list
export interface Concept {
  id: string;
  severity: Severity;
  label_vi: string;
  forms: Partial<Record<Lang, string[]>>;
  standalone: Partial<Record<Lang, string[]>>;
  exclude: Partial<Record<Lang, string[]>>;
}

interface PatternRow {
  pattern: RegExp;
  concept: Concept;
  form: string;
}

export interface EmergencyTerms {
  concepts: Concept[];
  rule: string;
  /** Number of phrases (forms and stand-alone forms, all languages). */
  size: number;
  /** Compiled phrases and exclusions by language and "typed without diacritics"; filled on
   *  first use. */
  patterns: Map<string, PatternRow[]>;
}

function canonical(concept: Concept, lang: string): string {
  if (!isLang(lang)) return "";
  return (concept.forms[lang] ?? concept.standalone[lang] ?? [])[0] ?? "";
}

const REGEX_SYNTAX = /[\\^$.*+?()[\]{}|/]/g;

function formRegex(form: string, lang: Lang): RegExp {
  const parts = pySplit(form).map((word) => word.replace(REGEX_SYNTAX, "\\$&"));
  if (lang === "zh") return all(parts.join(`${S}*`));
  const body = parts.join(`${S}+`);
  if (lang === "ko") return all(body);
  return all(`(?<![${W}'])${body}(?![${W}'])`);
}

function patternsFor(
  terms: EmergencyTerms,
  lang: Lang,
  stripped: boolean,
  list: "forms" | "exclude" = "forms",
): PatternRow[] {
  const key = `${list}:${lang}:${stripped}`;
  let rows = terms.patterns.get(key);
  if (rows) return rows;
  rows = [];
  for (const concept of terms.concepts) {
    for (const form of concept[list][lang] ?? []) {
      const surface = stripped ? stripViDiacritics(form) : form;
      rows.push({ pattern: formRegex(fold(surface), lang), concept, form });
    }
  }
  // Longest phrase first; phrases of one length keep the order of the list.
  rows.sort((a, b) => cpLength(b.form) - cpLength(a.form));
  terms.patterns.set(key, rows);
  return rows;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asForms(value: unknown): string[] {
  const list = typeof value === "string" ? [value] : value;
  if (!Array.isArray(list)) return [];
  return list.filter((v): v is string => typeof v === "string" && pyStrip(v) !== "").map((v) => pyStrip(nfc(v)));
}

function formsByLang(source: Record<string, unknown>, suffix = ""): Partial<Record<Lang, string[]>> {
  const out: Partial<Record<Lang, string[]>> = {};
  for (const lang of LANGS) {
    const forms = asForms(source[`${lang}${suffix}`]);
    if (forms.length) out[lang] = forms;
  }
  return out;
}

/** Read the content of configs/emergency_terms.json. Throws on a list it cannot use. */
export function parseTerms(data: unknown): EmergencyTerms {
  if (!isRecord(data) || !Array.isArray(data.terms)) {
    throw new Error("emergency terms: root must be an object with a 'terms' list");
  }
  const concepts: Concept[] = [];
  const seen = new Set<string>();
  for (const raw of data.terms as unknown[]) {
    if (!isRecord(raw) || typeof raw.id !== "string") continue;
    const id = raw.id;
    if (seen.has(id)) throw new Error(`emergency terms: duplicate id ${id}`);
    seen.add(id);
    const severity = "severity" in raw ? String(raw.severity) : "high";
    if (!ALERT_SEVERITIES.includes(severity)) {
      throw new Error(`emergency terms: ${id} has unknown severity ${severity}`);
    }
    concepts.push({
      id,
      severity: severity as Severity,
      label_vi: String(raw.label_vi || id),
      forms: formsByLang(raw),
      standalone: formsByLang(raw, "_standalone"),
      exclude: formsByLang(isRecord(raw.exclude) ? raw.exclude : {}),
    });
  }
  let size = 0;
  for (const concept of concepts) {
    for (const lang of LANGS) size += (concept.forms[lang]?.length ?? 0) + (concept.standalone[lang]?.length ?? 0);
  }
  return { concepts, rule: "rule" in data ? String(data.rule) : "", size, patterns: new Map() };
}

let defaultTerms: EmergencyTerms | null = null;

/** The built-in list, parsed once. */
export function loadTerms(): EmergencyTerms {
  if (!defaultTerms) {
    try {
      defaultTerms = parseTerms(TERMS_FILE);
    } catch (error) {
      // Never break the interpreter over the list; the UI simply shows no alerts.
      console.warn("Emergency terms unavailable:", error);
      defaultTerms = { concepts: [], rule: "", size: 0, patterns: new Map() };
    }
  }
  return defaultTerms;
}

// ------------------------------------------------------------------ matching
export interface Mention {
  concept: Concept;
  lang: Lang;
  /** As written in the text. */
  surface: string;
  /** Code-point offsets in the NFC text, as in Python (UTF-16 offsets unless the text has
   *  astral characters). */
  start: number;
  end: number;
  level: Level;
  reason: Reason;
}

type Span = readonly [number, number];
const NO_SPAN: Span = [0, 0];

function spanAt(spans: Span[], position: number): Span {
  for (const span of spans) {
    if (span[0] <= position && position < span[1]) return span;
  }
  return NO_SPAN;
}

function segments(text: string, splitter: RegExp): Span[] {
  const out: Span[] = [];
  let start = 0;
  for (const m of text.matchAll(splitter)) {
    if (m.index > start) out.push([start, m.index]);
    start = m.index + m[0].length;
  }
  if (start < text.length) out.push([start, text.length]);
  return out.length ? out : [[0, text.length]];
}

/** Is the phrase asked about, not stated? Judged on the phrase's own clause, so
 *  "Tôi khó thở, có sao không?" / "I have chest pain, is it serious?" still alert. */
function isQuestion(text: string, lang: Lang, clause: Span, sentence: Span, start: number): boolean {
  const { QUESTION_END, VI_QUESTION, VI_CO, EN_QUESTION_START, EN_OR_ANY, ZH_QUESTION, KO_QUESTION } = cues();
  const clauseText = pyStrip(text.slice(clause[0], clause[1]));
  if (!clauseText) return false;
  const clauseQ = QUESTION_MARK.test(cpTake(text, clause[1], 2)) || QUESTION_END.test(clauseText);
  const sentenceQ = QUESTION_MARK.test(cpTake(text, sentence[1], 2));
  const before = text.slice(clause[0], start);
  if (lang === "vi") {
    // "Chị có (bị) đau ngực, khó thở không?": "có" before the phrase in its clause.
    const hasCo = VI_CO.test(before);
    return (
      clauseQ ||
      VI_QUESTION.test(clauseText) ||
      (hasCo && (sentenceQ || VI_QUESTION.test(text.slice(sentence[0], sentence[1]))))
    );
  }
  if (lang === "en") {
    const opener = EN_QUESTION_START.test(clauseText) || EN_OR_ANY.test(clauseText);
    return clauseQ || (opener && (sentenceQ || !STATEMENT_END.test(cpTake(text, sentence[1], 1))));
  }
  if (lang === "zh") return clauseQ || ZH_QUESTION.test(clauseText);
  return clauseQ || KO_QUESTION.test(clauseText);
}

function negated(text: string, lang: Lang, clause: Span, start: number, end: number): boolean {
  const { NEG_BEFORE, STILL, NEG_AFTER_KO } = cues();
  const before = text.slice(clause[0], start);
  const found = Array.from(before.matchAll(NEG_BEFORE[lang]));
  if (found.length) {
    const cue = found[found.length - 1];
    const gap = before.slice(cue.index + cue[0].length);
    if (STILL.test(gap)) return false; // "không ngủ được mà vẫn khó thở": still breathless
    if (lang === "zh" || lang === "ko") {
      if (cpLength(gap.replaceAll(" ", "")) <= NEG_WINDOW_CHARS) return true;
    } else if (pySplit(gap).length <= NEG_WINDOW_WORDS) {
      return true;
    }
  }
  return lang === "ko" && NEG_AFTER_KO.test(text.slice(end, clause[1]));
}

function conditional(text: string, lang: Lang, sentence: Span, start: number, end: number): boolean {
  const { CONDITIONAL, KO_COND_AFTER } = cues();
  if (CONDITIONAL[lang].test(text.slice(sentence[0], start))) return true;
  return lang === "ko" && KO_COND_AFTER.test(text.slice(end, sentence[1]));
}

function classify(
  raw: string,
  value: string,
  lang: Lang,
  concept: Concept,
  s: number,
  e: number,
  clauses: Span[],
  sentences: Span[],
): Mention {
  const clause = spanAt(clauses, s);
  const sentence = spanAt(sentences, s);
  let reason: Reason = "";
  if (negated(value, lang, clause, s, e)) reason = "negated";
  else if (conditional(value, lang, sentence, s, e)) reason = "conditional";
  else if (isQuestion(value, lang, clause, sentence, s)) reason = "question";
  const start = cpOffset(value, s);
  const end = cpOffset(value, e);
  return {
    concept,
    lang,
    surface: cpLength(raw) === cpLength(value) ? cpSlice(raw, start, end) : value.slice(s, e),
    start,
    end,
    level: reason ? "notice" : "alert",
    reason,
  };
}

/** Every emergency phrase in `text` (one language), with its level and reason. */
export function findMentions(text: string, lang: string, terms: EmergencyTerms = loadTerms()): Mention[] {
  if (!isLang(lang) || !text || !terms.concepts.length) return [];
  const { CLAUSE_SPLIT, SENTENCE_SPLIT, STANDALONE_FILLER, STANDALONE_TAIL } = cues();
  const raw = nfc(text);
  const folded = fold(raw);
  // Vietnamese typed without any diacritics ("kho tho") is matched on the stripped forms.
  const stripped = lang === "vi" && !VI_MARKS.test(raw);
  const value = stripped ? fold(stripViDiacritics(raw)) : folded;
  // Python finds the clauses on `folded` and uses their code-point offsets on `value`.
  const onValue = (spans: Span[]): Span[] =>
    value === folded
      ? spans
      : spans.map(([a, b]) => [unitOffset(value, cpOffset(folded, a)), unitOffset(value, cpOffset(folded, b))]);
  const clauses = onValue(segments(folded, CLAUSE_SPLIT[lang]));
  const sentences = onValue(segments(folded, SENTENCE_SPLIT));
  const found: Mention[] = [];
  const taken: Span[] = [];
  const overlapsTaken = (s: number, e: number): boolean => taken.some(([ts, te]) => s < te && ts < e);

  // "emergency contact" is not an emergency: a phrase inside one of these is skipped.
  const excluded: Span[] = [];
  for (const { pattern } of patternsFor(terms, lang, stripped, "exclude")) {
    for (const m of value.matchAll(pattern)) excluded.push([m.index, m.index + m[0].length]);
  }
  for (const { pattern, concept } of patternsFor(terms, lang, stripped)) {
    for (const m of value.matchAll(pattern)) {
      const s = m.index;
      const e = s + m[0].length;
      if (overlapsTaken(s, e)) continue;
      if (excluded.some(([xs, xe]) => xs <= s && e <= xe)) continue;
      taken.push([s, e]);
      found.push(classify(raw, value, lang, concept, s, e, clauses, sentences));
    }
  }
  // Stand-alone cries ("Help!", "Cứu với!") only when they are the whole clause.
  for (const concept of terms.concepts) {
    for (const form of concept.standalone[lang] ?? []) {
      const target = fold(stripped ? stripViDiacritics(form) : form);
      for (const [cs, ce] of clauses) {
        const clause = value.slice(cs, ce);
        const clauseText = pyStrip(clause);
        let rest = pyStrip(clauseText.replace(STANDALONE_FILLER, ""));
        rest = pyStrip(rest.replace(STANDALONE_TAIL, "")) || rest;
        if (rest !== target && clauseText !== target) continue;
        const s = cs + clause.indexOf(clauseText);
        const e = s + clauseText.length;
        if (overlapsTaken(s, e)) continue;
        taken.push([s, e]);
        found.push(classify(raw, value, lang, concept, s, e, clauses, sentences));
      }
    }
  }
  return found.sort((a, b) => a.start - b.start);
}

// ------------------------------------------------------------------ one turn
/** What match_turn() returns in Python: the `emergency` object of a turn. */
export interface EmergencyResult {
  level: Level;
  severity: Severity;
  severity_label: string;
  concept: string;
  label: string;
  concepts: string[];
  labels: string[];
  reason: Reason;
  reason_label: string;
  phrase_source: string;
  phrase_target: string;
  phrase_source_from_list: boolean;
  phrase_target_from_list: boolean;
  found_in: string[];
}

const REASON_VI: Record<Reason, string> = {
  "": "",
  negated: "nhắc đến ở dạng phủ định",
  question: "nhắc đến trong câu hỏi",
  conditional: "nhắc đến như một điều kiện (nếu…)",
};
const SEVERITY_VI: Record<Severity, string> = { critical: "Nguy kịch", high: "Khẩn" };
const LEVEL_RANK: Record<Level, number> = { alert: 2, notice: 1 };
const SEVERITY_RANK: Record<Severity, number> = { critical: 2, high: 1 };

/** Emergency result for one turn, or null. `translatedText` may be empty (a blocked turn: only
 *  the spoken sentence is checked, the hidden translation never is). */
export function matchTurn(
  sourceText: string,
  translatedText: string,
  sourceLang: string,
  targetLang: string,
  terms: EmergencyTerms = loadTerms(),
): EmergencyResult | null {
  const src = findMentions(sourceText, sourceLang, terms);
  const tgt = translatedText ? findMentions(translatedText, targetLang, terms) : [];
  const mentions = [...src, ...tgt];
  if (!mentions.length) return null;
  const inTranslation = new Set(tgt.map((m) => m.concept.id));
  const both = new Set(src.map((m) => m.concept.id).filter((id) => inTranslation.has(id)));
  // Highest level, then severity, then a phrase found in both languages, then a specific
  // sign ("khó thở") over the generic cry ("Cứu với"). Of equals, the first.
  const rank = (m: Mention): number[] => [
    LEVEL_RANK[m.level],
    SEVERITY_RANK[m.concept.severity],
    both.has(m.concept.id) ? 1 : 0,
    m.concept.id !== "emergency" ? 1 : 0,
  ];
  let best = mentions[0];
  let bestRank = rank(best);
  for (const m of mentions.slice(1)) {
    const r = rank(m);
    const at = r.findIndex((v, i) => v !== bestRank[i]);
    if (at >= 0 && r[at] > bestRank[at]) {
      best = m;
      bestRank = r;
    }
  }
  const id = best.concept.id;
  const srcM = src.find((m) => m.concept.id === id);
  const tgtM = tgt.find((m) => m.concept.id === id);
  const concepts: string[] = [];
  const labels: string[] = [];
  for (const m of mentions) {
    if (concepts.includes(m.concept.id)) continue;
    concepts.push(m.concept.id);
    labels.push(m.concept.label_vi);
  }
  return {
    level: best.level,
    severity: best.concept.severity,
    severity_label: SEVERITY_VI[best.concept.severity],
    concept: id,
    label: best.concept.label_vi,
    concepts,
    labels,
    reason: best.reason,
    reason_label: REASON_VI[best.reason],
    // The triggering phrase in both languages of the pair: as spoken / as translated when
    // found there, otherwise the reviewed form from configs/emergency_terms.json.
    phrase_source: srcM ? srcM.surface : canonical(best.concept, sourceLang),
    phrase_target: tgtM ? tgtM.surface : canonical(best.concept, targetLang),
    phrase_source_from_list: !srcM,
    phrase_target_from_list: !tgtM,
    found_in: [...(src.length ? ["source"] : []), ...(tgt.length ? ["translation"] : [])],
  };
}

// ------------------------------------------------------------------ for a host that sends none
/** The fields of a turn (or of the current result) that the check reads. */
export interface TurnTexts {
  request_id: number;
  kind: string;
  source_text: string;
  translated_text: string;
  source_lang: string;
  target_lang: string;
}

/** matchTurn() for the turns of a session, as the Python host calls it (src/web/backend.py
 *  _emergency): the translation counts only when it is shown (kind "ok" or "advisory"; a blocked
 *  or failed turn is checked on the spoken sentence alone), results are remembered by request
 *  id + texts, and an error in the matcher gives null instead of breaking the state stream. */
export function createTurnMatcher(terms?: EmergencyTerms): (turn: TurnTexts) => EmergencyResult | null {
  const cache = new Map<string, EmergencyResult | null>();
  return (turn) => {
    const source = turn.source_text || "";
    const translated = turn.kind === "ok" || turn.kind === "advisory" ? turn.translated_text || "" : "";
    const key = `${turn.request_id}\u0000${source}\u0000${translated}`;
    const known = cache.get(key);
    if (known !== undefined) return known;
    let result: EmergencyResult | null;
    try {
      result = matchTurn(source, translated, turn.source_lang, turn.target_lang, terms);
    } catch {
      result = null;
    }
    if (cache.size > 2000) cache.clear();
    cache.set(key, result);
    return result;
  };
}
