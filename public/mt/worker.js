// Only model files are requested. Input and output travel between this worker and its tab.
'use strict';
importScripts('./fzstd.js', './bergamot-translator.js', './bergamot-runtime.js');
let run;

async function digest(bytes) {
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(hash, v => v.toString(16).padStart(2, '0')).join('');
}

async function readPart(cache, part, advance) {
  const url = new URL('./weights/' + part.file, location.href).href;
  const cached = await cache?.match(url).catch(() => null);
  if (cached) {
    const data = new Uint8Array(await cached.arrayBuffer());
    if (data.length === part.bytes && await digest(data) === part.sha) {
      advance(data.length);
      return data;
    }
    await cache.delete(url).catch(() => {});
  }
  const controller = new AbortController();
  // A weak booth Wi-Fi connection may deliver a large pack slowly. Time out stalls only.
  let timer;
  function resetTimeout() {
    clearTimeout(timer);
    timer = setTimeout(() => controller.abort(), 90000);
  }
  resetTimeout();
  try {
    const res = await fetch(url, { credentials: 'omit', redirect: 'error', signal: controller.signal });
    if (!res.ok || !res.body) throw Error('download');
    const reader = res.body.getReader();
    const data = new Uint8Array(part.bytes);
    let offset = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      resetTimeout();
      if (offset + value.byteLength > data.length) throw Error('integrity');
      data.set(value, offset);
      offset += value.byteLength;
      advance(value.byteLength);
    }
    if (offset !== part.bytes || await digest(data) !== part.sha) throw Error('integrity');
    if (cache) {
      try {
        await cache.put(url, new Response(data));
        postMessage({ kind: 'stored', file: part.file });
      } catch { /* Private browsing or quota limits. The current model can still run. */ }
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

async function initialize({ runtime, route, cacheName }) {
  const cache = await self.caches?.open(cacheName).catch(() => null);
  const total = route.flatMap(step => step.files).reduce((n, p) => n + p.bytes, runtime.bytes);
  let done = 0, previous = -1;
  const advance = n => {
    done += n;
    const percent = Math.floor(100 * done / total);
    if (percent !== previous) postMessage({ kind: 'progress', progress: percent / 100 });
    previous = percent;
  };
  const wasm = await readPart(cache, runtime, advance);
  const models = [];
  for (const step of route) {
    const pack = { from: step.from, to: step.to };
    for (const part of step.files) {
      const bytes = await readPart(cache, part, advance);
      const data = fzstd.decompress(bytes, new Uint8Array(part.unpacked));
      if (await digest(data) !== part.rawSha) throw Error('integrity');
      pack[part.type] = data;
    }
    models.push(pack);
  }
  run = await createBergamot(wasm, models);
}

self.onmessage = async ({ data }) => {
  try {
    if (data.kind === 'load') {
      await initialize(data);
      postMessage({ kind: 'ready' });
    } else if (data.kind === 'translate' && run) {
      const result = run(data.text);
      postMessage({ kind: 'translation', id: data.id, result });
    }
  } catch (error) {
    postMessage({ kind: 'failed', reason: error?.message === 'integrity' ? 'integrity' : 'unavailable' });
  }
};
