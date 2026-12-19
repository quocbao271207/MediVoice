// Keep the small booth UI usable on a return visit if the venue Wi-Fi drops.
// Only static files and explicit model versions are eligible. Never cache user input or videos:
// the sign videos and their stills are left to the browser's own HTTP cache.
const prefix = 'medivoice-booth-';
const name = prefix + '2.2.0-vi-en-vsl-13';
const shell = [
  '/', '/index.html', '/app.js', '/engine.js', '/phrases.js', '/style.css', '/signal.svg',
  '/webview-banner.js', '/feedback.js', '/feedback.css', '/feedback-config.js',
  '/assets/logo.svg', '/assets/medibot.png', '/assets/icon.png',
  '/app/favicon.svg', '/app/manifest.webmanifest', '/app/vivi.svg',
  '/mt/client.js', '/mt/worker.js', '/mt/catalog.js', '/mt/fzstd.js',
  '/mt/bergamot-runtime.js', '/mt/bergamot-translator.js',
];
// Recorded sentences: kept after their first use, never downloaded ahead of it.
const optional = [
  '/assets/vi.mp3', '/assets/en.mp3', '/assets/speech.json',
  '/assets/sign-vi.mp3', '/assets/sign-en.mp3', '/assets/sign-speech.json',
];
const assetPattern = /^\/app\/assets\/[\w.-]+\.(?:css|js|woff2|svg|png|webp)$/;

// Cache the app after a visitor opens it. Landing on the QR page alone stays lightweight.
self.addEventListener('message', event => {
  if (event.data !== 'cache-app') return;
  event.waitUntil((async () => {
    const cache = await caches.open(name);
    const assets = (await (await fetch('/booth-shell.json', { cache: 'no-cache' })).json())
      .filter(url => assetPattern.test(url));
    const missing = [];
    for (const file of assets) if (!await cache.match(file)) missing.push(file);
    for (let i = 0; i < missing.length; i += 4) {
      await cache.addAll(missing.slice(i, i + 4)).catch(() => {});
    }
    const page = await fetch('/app/');
    if (page.ok) await cache.put('/app/', page);
  })().catch(() => {}));
});

self.addEventListener('install', event => {
  event.waitUntil(caches.open(name).then(cache => cache.addAll(shell)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(prefix) && key !== name) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const {request} = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== location.origin || request.headers.has('range')) return;
  const path = /^\/app(?:\/|\/index\.html)?$/.test(url.pathname) ? '/app/' : url.pathname;
  const asset = assetPattern.test(path);
  const sign = /^\/api\/sign\/assets\/(?:model\/vsl_basic\.(?:onnx|json)|(?:hand_landmarker|pose_landmarker_lite)\.task|wasm\/vision_wasm_internal\.(?:wasm|js)|ort\/ort-wasm-simd-threaded\.(?:mjs|wasm))$/.test(path);
  if (url.search && !(sign && /^\?v=[a-f0-9]{16}$/.test(url.search)) &&
      !((path === '/' || path === '/app/') && /^\?lang=(vi|en)$/.test(url.search))) return;
  if (!asset && !sign && ![...shell, ...optional, '/app/'].includes(path)) return;
  event.respondWith((async () => {
    const cache = await caches.open(name);
    const key = sign ? path + url.search : path;
    const cached = await cache.match(key);
    if ((asset || sign) && cached) return cached;
    try {
      const response = await fetch(request);
      if (response.ok && response.type === 'basic') {
        await cache.put(key, response.clone()).catch(() => {});
      }
      return response;
    } catch {
      return cached || Response.error();
    }
  })());
});
