// Loaded on demand only after the visitor requests an offline language pack.
let current;
let pending;

export const ready = lang => current?.lang === lang && current.model.ready;

async function loadModel(lang, url) {
  await import('./asr/vosk.js');
  // Keep one model in memory on phones. Vosk caches the pack, not the recording.
  current?.model.terminate();
  current = undefined;
  const model = new globalThis.Vosk.Model(url, -2);
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Language pack timed out')), 120000);
      const failed = () => { clearTimeout(timer); reject(new Error('Language pack failed')); };
      model.on('error', failed);
      model.on('load', event => {
        clearTimeout(timer);
        if (event.result) resolve();
        else failed();
      });
    });
    current = { lang, model };
  } catch (error) {
    model.terminate();
    throw error;
  }
}

export async function prepare(lang, url) {
  if (pending) await pending;
  if (ready(lang)) return;
  pending = loadModel(lang, url);
  try { await pending; } finally { pending = undefined; }
}

export async function capture(lang, signal) {
  if (!ready(lang)) throw new Error('Language unavailable');
  const { model } = current;
  const context = new AudioContext();
  let stream, source, mic, recognizer, endTimer, finalTimer, abort;
  const stopMic = () => {
    stream?.getTracks().forEach(track => track.stop());
    source?.disconnect();
    mic?.disconnect();
    if (mic) mic.port.onmessage = null;
  };
  try {
    await context.resume();
    signal.throwIfAborted();
    await context.audioWorklet.addModule(new URL('./mic-worklet.js', import.meta.url));
    signal.throwIfAborted();
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false,
    });
    signal.throwIfAborted();
    source = context.createMediaStreamSource(stream);
    mic = new AudioWorkletNode(context, 'medivoice-mic');
    recognizer = new model.KaldiRecognizer(context.sampleRate);
    return await new Promise((resolve, reject) => {
      const fail = () => reject(new Error('No speech detected'));
      abort = () => reject(signal.reason);
      signal.addEventListener('abort', abort, { once: true });
      recognizer.on('error', fail);
      recognizer.on('result', event => {
        const text = event.result?.text?.trim();
        if (text) resolve(text);
        else if (finalTimer) fail();
      });
      mic.port.onmessage = event => {
        try { recognizer.acceptWaveformFloat(event.data, context.sampleRate); }
        catch (err) { reject(err); }
      };
      source.connect(mic);
      mic.connect(context.destination);
      endTimer = setTimeout(() => {
        stopMic();
        recognizer.retrieveFinalResult();
        finalTimer = setTimeout(fail, 3000);
      }, 8000);
    });
  } finally {
    if (abort) signal.removeEventListener('abort', abort);
    clearTimeout(endTimer);
    clearTimeout(finalTimer);
    stopMic();
    recognizer?.remove();
    await context.close();
  }
}
