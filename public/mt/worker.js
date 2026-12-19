// Only model files are requested. Input and output travel between this worker and its tab.
'use strict';
importScripts('./fzstd.js', './bergamot-translator.js', './bergamot-runtime.js');
let run;

async function digest(bytes) {
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(hash, v => v.toString(16).padStart(2, '0')).join('');
}

async function fetchVerified(url, expectedBytes, expectedSha, advance) {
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
    const data = new Uint8Array(expectedBytes);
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
    if (offset !== expectedBytes || await digest(data) !== expectedSha) throw Error('integrity');
    return data;
  } finally {
    clearTimeout(timer);
  }
}

async function readRuntime(cache, runtime, advance, bgSaves) {
  const baseUrl = new URL('./weights/' + runtime.file, location.href).href;
  const cacheUrl = baseUrl + '?v=' + runtime.sha;
  if (cache) {
    let matchedUrl = null;
    let cached = await cache.match(cacheUrl).catch(() => null);
    if (cached) {
      matchedUrl = cacheUrl;
    } else {
      cached = await cache.match(baseUrl).catch(() => null);
      if (cached) matchedUrl = baseUrl;
    }
    if (cached) {
      const data = new Uint8Array(await cached.arrayBuffer());
      if (data.length === runtime.bytes) {
        // Fast path for SHA-keyed cache entry; legacy URL entry is verified once then migrated.
        if (matchedUrl === cacheUrl || await digest(data) === runtime.sha) {
          if (matchedUrl !== cacheUrl) {
            bgSaves.push(
              cache.put(cacheUrl, new Response(data))
                .then(() => cache.delete(baseUrl).catch(() => {}))
                .catch(() => {})
            );
          }
          advance(runtime.bytes);
          return data;
        }
      }
      if (matchedUrl) await cache.delete(matchedUrl).catch(() => {});
    }
  }
  const data = await fetchVerified(baseUrl, runtime.bytes, runtime.sha, advance);
  if (cache) {
    bgSaves.push(
      cache.put(cacheUrl, new Response(data))
        .then(() => postMessage({ kind: 'stored', file: runtime.file }))
        .catch(() => {})
    );
  }
  return data;
}

async function readModelPart(cache, part, advance, bgSaves) {
  const baseUrl = new URL('./weights/' + part.file, location.href).href;
  const unpackedUrl = baseUrl + '?unpacked=' + part.rawSha;

  if (cache) {
    // Fast path: already verified & decompressed in CacheStorage (zero zstd, zero re-hash).
    const fast = await cache.match(unpackedUrl).catch(() => null);
    if (fast) {
      const unpacked = new Uint8Array(await fast.arrayBuffer());
      if (unpacked.length === part.unpacked) {
        advance(part.bytes);
        return unpacked;
      }
      await cache.delete(unpackedUrl).catch(() => {});
    }
    // Legacy compressed cache entry: verify, decompress once, migrate to unpacked cache.
    const legacy = await cache.match(baseUrl).catch(() => null);
    if (legacy) {
      const compressed = new Uint8Array(await legacy.arrayBuffer());
      if (compressed.length === part.bytes && await digest(compressed) === part.sha) {
        const unpacked = fzstd.decompress(compressed, new Uint8Array(part.unpacked));
        if (await digest(unpacked) === part.rawSha) {
          advance(part.bytes);
          bgSaves.push(
            cache.put(unpackedUrl, new Response(unpacked))
              .then(() => cache.delete(baseUrl).catch(() => {}))
              .then(() => postMessage({ kind: 'stored', file: part.file }))
              .catch(() => {})
          );
          return unpacked;
        }
      }
      await cache.delete(baseUrl).catch(() => {});
    }
  }

  const compressed = await fetchVerified(baseUrl, part.bytes, part.sha, advance);
  const unpacked = fzstd.decompress(compressed, new Uint8Array(part.unpacked));
  if (await digest(unpacked) !== part.rawSha) throw Error('integrity');
  if (cache) {
    bgSaves.push(
      cache.put(unpackedUrl, new Response(unpacked))
        .then(() => postMessage({ kind: 'stored', file: part.file }))
        .catch(() => {})
    );
  }
  return unpacked;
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
  const bgSaves = [];

  // Download & decompress runtime + all model files in parallel instead of sequentially.
  const [wasm, models] = await Promise.all([
    readRuntime(cache, runtime, advance, bgSaves),
    Promise.all(route.map(async step => {
      const pack = { from: step.from, to: step.to };
      await Promise.all(step.files.map(async part => {
        pack[part.type] = await readModelPart(cache, part, advance, bgSaves);
      }));
      return pack;
    })),
  ]);

  run = await createBergamot(wasm, models);
  // Ensure background cache writes (already running in parallel with createBergamot) commit cleanly.
  await Promise.all(bgSaves);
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
