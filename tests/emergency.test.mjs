import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { findMentions, matchTurn } from '../app/clinical/emergencyMatch.ts';
import { reviewedEmergencyPhrase } from '../app/clinical/emergencyPhrases.ts';

const terms = JSON.parse(readFileSync(new URL('../app/clinical/emergency_terms.json', import.meta.url), 'utf8')).terms;
const table = JSON.parse(readFileSync(new URL('../app/clinical/emergency_translations.json', import.meta.url), 'utf8')).pairs;

test('an emergency sentence raises the alert; a negated, asked or conditional one only a notice', () => {
  const hit = matchTurn('Tôi bị khó thở.', "I'm having difficulty breathing.", 'vi', 'en');
  assert.equal(hit.level, 'alert');
  assert.equal(hit.concept, 'breathing');
  assert.equal(hit.label, 'Khó thở');
  assert.equal(matchTurn('Tôi không khó thở.', 'I have no difficulty breathing.', 'vi', 'en').level, 'notice');
  assert.equal(matchTurn('Chị có đau ngực không?', 'Do you have chest pain?', 'vi', 'en').level, 'notice');
  assert.equal(matchTurn('Come back if you have chest pain.', 'Quay lại nếu bị đau ngực.', 'en', 'vi').level, 'notice');
  assert.equal(matchTurn('Tôi bị đau bụng.', 'I have a stomach ache.', 'vi', 'en'), null);
  // a translation that failed (empty) still alerts on what was said
  assert.equal(matchTurn('My son is having a seizure.', '', 'en', 'vi').level, 'alert');
});

test('every Vietnamese and English spelling of the phrase list alerts and has a reviewed translation', () => {
  let checked = 0;
  for (const term of terms) {
    for (const [lang, target] of [['vi', 'en'], ['en', 'vi']]) {
      for (const [key, end] of [[lang, '.'], [`${lang}_standalone`, '!']]) {
        for (const phrase of term[key] ?? []) {
          const said = phrase[0].toUpperCase() + phrase.slice(1) + end;
          assert.ok(findMentions(said, lang).some(m => m.concept.id === term.id && m.level === 'alert'), said);
          const reviewed = reviewedEmergencyPhrase(said, lang, target);
          assert.equal(reviewed, table[`${lang}_to_${target}`][phrase], said);
          // and the listener's side: the reviewed wording never negates or questions the phrase
          assert.ok(!findMentions(reviewed, target).some(m => m.level === 'notice'), `${said} -> ${reviewed}`);
          checked += 1;
        }
      }
    }
  }
  assert.ok(checked >= 140, String(checked));
});

test('only a whole utterance is replaced, and a question never is', () => {
  assert.equal(reviewedEmergencyPhrase('Lịm đi.', 'vi', 'en'), 'Passed out');
  assert.equal(reviewedEmergencyPhrase('  ÓI   RA MÁU !!', 'vi', 'en'), 'Vomiting blood');
  assert.equal(reviewedEmergencyPhrase('Seizing', 'en', 'vi'), 'Đang co giật');
  assert.equal(reviewedEmergencyPhrase('Mẹ tôi vừa lịm đi trong nhà tắm.', 'vi', 'en'), null);
  assert.equal(reviewedEmergencyPhrase('Khó thở?', 'vi', 'en'), null);
  assert.equal(reviewedEmergencyPhrase('Khó thở.', 'en', 'vi'), null);
  assert.equal(reviewedEmergencyPhrase('', 'vi', 'en'), null);
});
