import test from 'node:test';
import assert from 'node:assert/strict';
import { getPairs, registerPhrasebook, pairs, translate } from '../public/engine.js';
import book from '../app/learn/content/phrasebook.json' with { type: 'json' };

test('each phrase matches exactly once in both directions', async () => {
  assert.equal(pairs.length, 120);
  for (const {vi, en} of pairs) {
    assert.deepEqual(await translate(vi, 'vi'), {text: en, mode: 'phrase'});
    assert.deepEqual(await translate(en, 'en'), {text: vi, mode: 'phrase'});
  }
});

test('normalizes ASR casing, combining marks and punctuation, preserving meaning', async () => {
  assert.equal((await translate('TÔI  BỊ ĐAU ĐẦU'.normalize('NFD'), 'vi')).text, 'I have a headache.');
  assert.equal((await translate('I don’t have a fever', 'en')).text, 'Tôi không bị sốt.');
  assert.equal((await translate('tôi bị sốt', 'vi')).text, 'I have a fever.');
  assert.equal(await translate('Tôi bị sốt, không phải tôi bị ho.', 'vi'), null);
  assert.equal(await translate('Tôi bị sốt 39,5', 'vi'), null);
  assert.equal(await translate('   ', 'en'), null);
});

test('never triggers a language download or network fallback for free text', async t => {
  let created = 0, destroyed = 0;
  const api = {
    availability: async () => 'downloadable',
    async create({sourceLanguage, targetLanguage}) {
      created++;
      assert.equal(sourceLanguage, 'vi');
      assert.equal(targetLanguage, 'en');
      return {translate: async () => 'Sample', destroy: () => { destroyed++; }};
    }
  };
  globalThis.Translator = api;
  t.after(() => delete globalThis.Translator);
  assert.equal(await translate('Ví dụ mới', 'vi'), null);
  assert.equal(created, 0);
  api.availability = async () => 'available';
  assert.deepEqual(await translate('Ví dụ mới', 'vi'), {text:'Sample', mode:'device'});
  assert.equal(created, 1);
  assert.equal(destroyed, 1);
});

test('the web app resolves every selectable phrase in all six directions', async () => {
  registerPhrasebook(book.phrases);
  for (const lang of ['en', 'zh', 'ko']) {
    const entries = getPairs(lang);
    assert.equal(entries.length, lang === 'en' ? 120 : 234);
    for (const entry of entries) {
      for (const [from, to] of [['vi', lang], [lang, 'vi']]) {
        assert.deepEqual(await translate(entry[from], from, to), { text: entry[to], mode: 'phrase' });
      }
    }
  }
});

test('the phrasebook does not guess when a phrase is ambiguous or combined', async () => {
  registerPhrasebook([{vi: 'Thử', zh: '甲'}, {vi: 'Thử', zh: '乙'}]);
  assert.equal(await translate('Thử', 'vi', 'zh'), null);
  registerPhrasebook(book.phrases);
  for (const words of ['Tôi bị sốt. Tôi không bị sốt.', 'Uống 2 viên, không phải 1 viên.', 'I have a headache. I need a doctor.']) {
    assert.equal(await translate(words, words.startsWith('I') ? 'en' : 'vi'), null);
  }
});
