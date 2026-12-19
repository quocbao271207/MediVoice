import test from 'node:test';
import assert from 'node:assert/strict';
import { getPairs, registerPhrasebook, pairs, translate } from '../public/engine.js';
import book from '../app/learn/content/phrasebook.json' with { type: 'json' };

test('each phrase matches exactly once in both VI/EN directions', async () => {
  assert.equal(pairs.length, 120);
  for (const { vi, en } of pairs) {
    assert.deepEqual(await translate(vi, 'vi'), { text: en, mode: 'phrase' });
    assert.deepEqual(await translate(en, 'en'), { text: vi, mode: 'phrase' });
  }
});

test('normalizes ASR casing, combining marks and punctuation, preserving meaning', async () => {
  assert.equal((await translate('TÔI  BỊ ĐAU ĐẦU'.normalize('NFD'), 'vi')).text, 'I have a headache.');
  assert.equal((await translate('I don’t have a fever', 'en')).text, 'Tôi không bị sốt.');
  assert.equal((await translate('tôi bị sốt', 'vi')).text, 'I have a fever.');
  assert.equal(await translate('Tôi bị sốt, không phải tôi bị ho.', 'vi'), null);
  assert.equal(await translate('Tôi bị sốt 39,5', 'vi'), null);
  assert.equal(await translate('   ', 'en'), null);
  // Removed languages return null immediately.
  assert.equal(await translate('你好', 'zh', 'vi'), null);
  assert.equal(await translate('안녕하세요', 'ko', 'vi'), null);
});

test('never triggers a language download or network fallback for free text', async t => {
  let created = 0, destroyed = 0;
  const api = {
    availability: async () => 'downloadable',
    async create({ sourceLanguage, targetLanguage }) {
      created++;
      assert.equal(sourceLanguage, 'vi');
      assert.equal(targetLanguage, 'en');
      return { translate: async () => 'Sample', destroy: () => { destroyed++; } };
    }
  };
  globalThis.Translator = api;
  t.after(() => delete globalThis.Translator);
  assert.equal(await translate('Ví dụ mới', 'vi'), null);
  assert.equal(created, 0);
  api.availability = async () => 'available';
  assert.deepEqual(await translate('Ví dụ mới', 'vi'), { text: 'Sample', mode: 'device' });
  assert.equal(created, 1);
  assert.equal(destroyed, 1);
});

test('a browser Translator that never answers does not block translation', async t => {
  let created = 0;
  globalThis.Translator = { availability: () => new Promise(() => {}), create: async () => { created++; } };
  t.after(() => delete globalThis.Translator);
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const flush = () => new Promise(resolve => setImmediate(resolve));
  let result = 'pending';
  void translate('Ví dụ mới', 'vi').then(value => { result = value; });
  await flush();
  assert.equal(result, 'pending');
  t.mock.timers.tick(2000);
  await flush();
  assert.equal(result, null, 'falls through to the bundled model path');
  assert.equal(created, 0);
});

test('the web app resolves VI⇄EN pairs and registered EN phrasebook entries', async () => {
  registerPhrasebook(book.phrases.map(({ vi, en }) => ({ vi, en })));
  const entries = getPairs('en');
  assert.equal(entries.length, 120);
  for (const entry of book.phrases.slice(0, 40)) {
    if (!entry.vi || !entry.en) continue;
    const viRes = await translate(entry.vi, 'vi', 'en');
    assert.equal(viRes?.mode, 'phrase');
    assert.ok(viRes?.text);
  }
});

test('the phrasebook does not guess when a phrase is ambiguous or combined', async () => {
  registerPhrasebook([{ vi: 'Thử', en: 'One' }, { vi: 'Thử', en: 'Two' }]);
  assert.equal(await translate('Thử', 'vi', 'en'), null);
  registerPhrasebook(book.phrases.map(({ vi, en }) => ({ vi, en })));
  for (const words of ['Tôi bị sốt. Tôi không bị sốt.', 'Uống 2 viên, không phải 1 viên.', 'I have a headache. I need a doctor.']) {
    assert.equal(await translate(words, words.startsWith('I') ? 'en' : 'vi'), null);
  }
});
