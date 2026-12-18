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
const builtOnly = { skip: built ? false : 'Run npm run bundle to materialize the model files' };

test('direct English routes and two-stage Chinese and Korean routes', () => {
  assert.deepEqual(routeFor('vi', 'vi'), []);
  assert.deepEqual(routeFor('vi', 'xx'), []);
  for (const target of ['en', 'ko', 'zh']) {
    for (const [from, to] of [['vi', target], [target, 'vi']]) {
      const steps = routeFor(from, to);
      assert.equal(steps.length, target === 'en' ? 1 : 2);
      if (steps.length === 2) assert.equal(steps[0].to, steps[1].from);
      for (const step of steps) {
        const types = step.files.map(f => f.type).sort().join(',');
        assert.ok(['lex,model,vocab', 'lex,model,srcvocab,trgvocab'].includes(types));
      }
    }
  }
});

test('every packed file and decoded buffer matches the pinned release', builtOnly, () => {
  assert.equal(digest(read('weights/' + runtime.file)), runtime.sha);
  for (const part of Object.values(packs).flat()) {
    const bytes = read('weights/' + part.file);
    assert.equal(digest(bytes), part.sha);
    const raw = decompress(bytes, new Uint8Array(part.unpacked));
    assert.equal(digest(raw), part.rawSha);
  }
});

test('real WASM inference on an unseen Vietnamese sentence, without a browser translator', builtOnly, async () => {
  const context = {
    self: { location: { href: 'http://localhost/' } }, importScripts() {}, console,
    performance, WebAssembly, TextEncoder, TextDecoder, queueMicrotask, setTimeout, clearTimeout,
    Uint8Array, ArrayBuffer, URL, WorkerGlobalScope: class {},
  };
  const code = read('bergamot-translator.js') + '\n' + read('bergamot-runtime.js') + '\ncreateBergamot;';
  const create = runInNewContext(code, context);
  const pack = { from: 'vi', to: 'en' };
  for (const part of packs['vi-en']) {
    pack[part.type] = decompress(read('weights/' + part.file), new Uint8Array(part.unpacked));
  }
  const translate = await create(read('weights/' + runtime.file), [pack]);
  assert.match(translate('Tôi để quên chiếc ô màu xanh trên xe buýt sáng nay.'), /umbrella.*bus/i);
});
