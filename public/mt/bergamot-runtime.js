/* SPDX-License-Identifier: MPL-2.0
 * MediVoice web adapter for Mozilla's Bergamot v0.6.0 engine.
 * See toolkit/components/translations/content/translations-engine.worker.js.
 * One dedicated classic worker owns a single route (one model or two via English).
 * All assets are checked by the caller; the engine never requests a resource.
 */
function isMobileBrowser() {
  const nav = typeof navigator !== 'undefined' ? navigator : null;
  if (!nav) return false;
  return /iPhone|iPad|iPod|Android/i.test(nav.userAgent || '') ||
    (nav.platform === 'MacIntel' && (nav.maxTouchPoints || 0) > 1);
}

function makeTranslator(B, models, service) {
  return function translate(text) {
    if (!text.trim()) return '';
    const messages = new B.VectorString();
    const options = new B.VectorResponseOptions();
    let responses, first;
    try {
      messages.push_back(text);
      options.push_back({ qualityScores: false, alignment: true, html: false });
      responses = models.length === 1
        ? service.translate(models[0], messages, options)
        : service.translateViaPivoting(models[0], models[1], messages, options);
      first = responses.get(0);
      return first.getTranslatedText().trim();
    } finally {
      first?.delete();
      responses?.delete();
      options.delete();
      messages.delete();
    }
  };
}

async function createBergamot(wasm, route) {
  if (!Array.isArray(route) || route.length < 1 || route.length > 2 ||
      (route.length === 2 && route[0].to !== route[1].from)) {
    throw new Error('Invalid translation route');
  }
  const B = await new Promise((resolve, reject) => {
    const instance = loadBergamot({
      INITIAL_MEMORY: 41943040,
      wasmBinary: wasm,
      print() {},
      printErr() {},
      onAbort() { reject(new Error('Failed to initialize translation engine')); },
      onRuntimeInitialized() { queueMicrotask(() => resolve(instance)); }
    });
  });
  wasm = null;
  const aligned = (buffer, alignment = 64) => {
    const array = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
    if (!array.byteLength) throw new Error('Missing translation data');
    const memory = new B.AlignedMemory(array.byteLength, alignment);
    memory.getByteArrayView().set(array);
    return memory;
  };
  const workspace = isMobileBrowser() ? 32 : 64;
  const config = [
    'beam-size: 1', 'normalize: 1.0', 'word-penalty: 0', 'max-length-break: 128',
    'mini-batch-words: 1024', 'workspace: ' + workspace, 'max-length-factor: 2.0',
    'skip-cost: true', 'cpu-threads: 0', 'quiet: true', 'quiet-translation: true',
    'gemm-precision: int8shiftAlphaAll', 'alignment: soft'
  ].join('\n') + '\n';
  const models = route.map(pack => {
    const words = new B.AlignedMemoryList();
    for (const buf of pack.vocab ? [pack.vocab] : [pack.srcvocab, pack.trgvocab]) {
      words.push_back(aligned(buf));
    }
    const modelMem = aligned(pack.model, 256);
    const lexMem = aligned(pack.lex);
    // Drop JS TypedArray references right after copying into WASM so mobile GC reclaims them before init finishes.
    pack.model = null;
    pack.lex = null;
    pack.vocab = null;
    pack.srcvocab = null;
    pack.trgvocab = null;
    return new B.TranslationModel(pack.from, pack.to, config, modelMem, lexMem, words, null);
  });
  const service = new B.BlockingService({ cacheSize: 0 });
  return makeTranslator(B, models, service);
}
