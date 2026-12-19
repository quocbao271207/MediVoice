// Sentences the Kí hiệu screen can put on a card, for the recorded-clip pack
// (tools/build_sign_speech.py -> public/assets/sign-vi.mp3, sign-en.mp3, sign-speech.json).
//
// Run `npm run bundle` first: the screen's own functions are loaded from .stage/src, so every
// string is exactly what the Đọc button passes to speak().
//
//   node tools/sign-sentences.mjs            JSON {"vi": [...], "en": [...]} on stdout
//   node tools/sign-sentences.mjs --list     one line per draft, for reading
//
// Covered:
//   1. one sign: each label of the VSL model, as CameraBox turns it into a draft;
//   2. a time word (Hôm nay, Hôm qua, Buổi sáng) before a curated sentence of lexicon.ts;
//   3. a curated symptom sentence followed by "N ngày" for the numbers the model reads.
// Not covered (the device voice reads these, when the device has one): sentences joined word by
// word, fingerspelled names, other sentences with a duration, time word + sentence + duration.
import { readFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';

const site = new URL('../', import.meta.url);
const stage = new URL('.stage/src/sign/', site);
const { compose } = await import(new URL('compose.ts', stage).href);
const { signTranslation } = await import(new URL('signTranslation.ts', stage).href);
const { conceptForLabel } = await import(new URL('neural.ts', stage).href);
const { CONCEPT, PHRASES, TIME_PREFIX } = await import(new URL('lexicon.ts', stage).href);

const PACK = 'vsl';
const SPOKEN = 'vi';
export const LANGS = ['vi', 'en'];

// Same normalisation as key() in public/engine.js. tests/speak.test.mjs reads every sentence of
// the built table through the real engine, so a difference between the two fails the check.
export function key(value) {
  return value.normalize('NFC').trim().toLowerCase().replace(/[’‘]/g, "'")
    .replace(/[.!?…。！？]+$/u, '').replace(/[,，\s]+/gu, ' ').trim();
}

export function modelLabels() {
  return JSON.parse(readFileSync(new URL('public/api/sign/assets/model/vsl_basic.json', site), 'utf8')).labels;
}

const sign = concept => ({ kind: 'sign', concept, alts: [{ concept, p: 1, d: 0 }], uncertain: false });

// app/sign/CameraBox.tsx, onSign: a recognised label becomes a number, a spelled letter or a sign.
function token(label) {
  const concept = conceptForLabel(label, SPOKEN);
  const gloss = concept.startsWith('g:') ? concept.slice(2) : '';
  const number = /^(?:Số )?(\d+)$/i.exec(gloss);
  if (number) return { kind: 'number', n: Number(number[1]) };
  if (gloss && [...gloss].length === 1 && /\p{Lu}/u.test(gloss)) return { kind: 'word', text: gloss };
  return sign(concept);
}

// CameraBox flushDraft() and Sign.tsx send(): the text on the card for each output language.
// English is null when only the translation model could give it.
function card(list) {
  const source = compose(list, SPOKEN);
  if (!source.text || source.text.length > 500) return null;
  const match = PHRASES.find(p => p.s[SPOKEN].toLowerCase() === source.text.normalize('NFC').toLowerCase());
  const en = signTranslation(list, PACK, 'en', compose(list, 'en')) || match?.s.en || null;
  return { vi: source.text, en, method: source.method };
}

export function signSentences(labels = modelLabels()) {
  const tokens = labels.map(token);
  const concepts = new Set(tokens.filter(t => t.kind === 'sign').map(t => t.concept));
  const numbers = tokens.filter(t => t.kind === 'number').sort((a, b) => a.n - b.n);
  const drafts = [];
  const add = (group, list) => {
    const made = card(list);
    if (made) drafts.push({ group, ...made });
    return made;
  };

  labels.forEach((label, i) => add('one sign', [tokens[i]]));

  // One signable order per curated sentence: as written, without the subject, or with it added.
  const curated = [];
  for (const phrase of PHRASES) {
    const orders = phrase.forms.flatMap(form =>
      [form, form[0] === 'TOI' ? form.slice(1) : ['TOI', ...form]]);
    const core = orders.find(order => order.length && order.every(c => concepts.has(c)) &&
      compose(order.map(sign), SPOKEN).phrase === phrase);
    if (core) curated.push({ phrase, core });
  }
  for (const time of Object.keys(TIME_PREFIX)) {
    if (!concepts.has(time)) continue;
    for (const { core } of curated) {
      const made = add('time + sentence', [sign(time), ...core.map(sign)]);
      if (made?.method !== 'phrase') throw new Error('Expected a curated sentence for ' + time + ' ' + core.join(' '));
    }
  }
  for (const unit of ['NGAY', 'TUAN']) {
    if (!concepts.has(unit)) continue;
    for (const { phrase, core } of curated) {
      if (!phrase.forms.flat().some(c => CONCEPT[c]?.cat === 'symptom')) continue;
      for (const number of numbers) {
        const made = add('symptom + duration', [...core.map(sign), number, sign(unit)]);
        if (made?.method !== 'phrase') throw new Error('Expected a curated sentence for ' + core.join(' ') + ' ' + number.n);
      }
    }
  }

  // One clip per sentence and language; the first spelling seen is the one listed.
  const sentences = {};
  for (const lang of LANGS) {
    const seen = new Map();
    for (const draft of drafts) {
      const text = draft[lang];
      if (text && key(text) && !seen.has(key(text))) seen.set(key(text), text);
    }
    sentences[lang] = [...seen.values()];
  }
  return { ...sentences, drafts };
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const { drafts, ...sentences } = signSentences();
  if (process.argv.includes('--list')) {
    for (const draft of drafts) console.log([draft.group, draft.vi, draft.en ?? '(translation model)'].join(' | '));
    console.log(LANGS.map(lang => lang + ': ' + sentences[lang].length + ' sentences').join(', ') +
      ', from ' + drafts.length + ' drafts (' + fileURLToPath(stage) + ')');
  } else {
    process.stdout.write(JSON.stringify(sentences) + '\n');
  }
}
