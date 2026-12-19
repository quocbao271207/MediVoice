import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { runInNewContext } from 'node:vm';
import { decompress } from 'fzstd';
import { packs, runtime } from '../public/mt/catalog.js';
import { routeFor } from '../public/mt/client.js';

const read = name => readFileSync(new URL('../public/mt/' + name, import.meta.url));
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const built = existsSync(new URL('../public/mt/weights/' + runtime.file, import.meta.url));
const builtOnly = { skip: built ? false : 'Run node tools/build-app.mjs to materialize model files' };

test('direct VI⇄EN routes only; ZH and KO return empty', () => {
  assert.deepEqual(routeFor('vi', 'vi'), []);
  assert.deepEqual(routeFor('vi', 'xx'), []);
  assert.deepEqual(routeFor('vi', 'zh'), []);
  assert.deepEqual(routeFor('vi', 'ko'), []);
  assert.deepEqual(routeFor('zh', 'en'), []);
  assert.deepEqual(routeFor('ko', 'vi'), []);
  assert.deepEqual(Object.keys(packs).sort(), ['en-vi', 'vi-en']);
  for (const [from, to] of [['vi', 'en'], ['en', 'vi']]) {
    const steps = routeFor(from, to);
    assert.equal(steps.length, 1);
    const types = steps[0].files.map(f => f.type).sort().join(',');
    assert.equal(types, 'lex,model,vocab');
  }
});

test('every packed VI/EN file and decoded buffer matches pinned release', builtOnly, () => {
  assert.equal(digest(read('weights/' + runtime.file)), runtime.sha);
  for (const part of Object.values(packs).flat()) {
    const bytes = read('weights/' + part.file);
    assert.equal(digest(bytes), part.sha);
    const raw = decompress(bytes, new Uint8Array(part.unpacked));
    assert.equal(digest(raw), part.rawSha);
  }
});

test('real WASM inference for both vi-en and en-vi directions', builtOnly, async () => {
  const context = {
    self: { location: { href: 'http://localhost/' } }, importScripts() {}, console,
    performance, WebAssembly, TextEncoder, TextDecoder, queueMicrotask, setTimeout, clearTimeout,
    Uint8Array, ArrayBuffer, URL, WorkerGlobalScope: class {},
  };
  const code = read('bergamot-translator.js') + '\n' + read('bergamot-runtime.js') + '\ncreateBergamot;';
  const create = runInNewContext(code, context);

  const viEnPack = { from: 'vi', to: 'en' };
  for (const part of packs['vi-en']) {
    viEnPack[part.type] = decompress(read('weights/' + part.file), new Uint8Array(part.unpacked));
  }
  const viToEn = await create(read('weights/' + runtime.file), [viEnPack]);
  assert.match(viToEn('Tôi để quên chiếc ô màu xanh trên xe buýt sáng nay.'), /umbrella.*bus/i);

  const enViPack = { from: 'en', to: 'vi' };
  for (const part of packs['en-vi']) {
    enViPack[part.type] = decompress(read('weights/' + part.file), new Uint8Array(part.unpacked));
  }
  const enToVi = await create(read('weights/' + runtime.file), [enViPack]);
  const out = enToVi('Take two tablets after meals.');
  assert.ok(out.length > 0);
});
