// Executed in the project's Android tab. Return only timings, counts and status codes.
export async function webMT({ from, to, sentences }) {
  const engine = await import(location.origin + '/engine.js');
  const pre = engine.mtState(from, to);
  const begin = performance.now();
  let loading;
  const unsubscribe = engine.subscribeMT(() => {
    if (engine.mtState(from, to).status === 'loading') loading ??= performance.now();
  });
  let ready;
  try {
    ready = await engine.prepareMT(from, to);
  } finally {
    unsubscribe();
  }
  const end = performance.now();
  const result = { from, to, missingMB: pre.sizeMB, prepareMs: end - begin,
    loadingToReadyMs: ready && loading != null ? end - loading : null, rows: [] };
  if (!ready) return { ...result, error: 'model_not_ready' };
  for (const text of sentences) {
    if (document.hidden) return { ...result, error: 'background' };
    const start = performance.now();
    const answer = await engine.translate(text, from, to);
    const ms = performance.now() - start;
    if (answer?.mode !== 'device' || !answer.text?.trim()) {
      return { ...result, error: answer?.mode === 'phrase' ? 'phrase_hit' : 'no_translation' };
    }
    result.rows.push({ ms, chars: answer.text.length, unchanged: answer.text.trim() === text });
  }
  return result;
}

export async function nativeMT({ cases }) {
  const read = async (path = 'state', body) => {
    const response = await fetch('/api/' + path, body ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    } : { cache: 'no-store' });
    if (!response.ok) throw Error('native_http');
    return response.json();
  };
  const idle = s => !s.busy && !s.recording.active && !s.continuous.active && !s.speaking && !s.practice?.active;
  const pause = () => new Promise(resolve => setTimeout(resolve, 100));
  const initial = await read();
  if (initial.history_count || initial.transcript || initial.outcome || !idle(initial) || initial.pair !== 'vi-en') {
    return { error: 'session_in_use' };
  }
  const results = [];
  let count = 0, last = 0;
  try {
    for (const { from, to, sentences } of cases) {
      const direction = from + '_to_' + to;
      const before = await read();
      if (!idle(before) || before.history_count !== count || document.hidden) return { error: 'interrupted', results };
      if (before.direction !== direction) await read('translate/direction', { direction });
      const rows = [];
      results.push({ from, to, rows });
      for (const text of sentences) {
        const state = await read();
        if (!idle(state) || state.direction !== direction || state.history_count !== count || document.hidden) {
          return { error: 'interrupted', results };
        }
        const start = performance.now();
        await read('translate/text', { text, auto_play: false });
        while (true) {
          await pause();
          const now = await read();
          if (performance.now() - start > 90000 || document.hidden) return { error: 'turn_timeout', results };
          const o = now.outcome;
          if (!o || o.request_id <= last || !idle(now)) continue;
          if (now.history_count !== count + 1 || o.source_text !== text || o.source_lang !== from ||
              o.target_lang !== to || o.kind !== 'ok' || o.engine !== 'hy_mt' ||
              !Number.isFinite(o.mt_ms) || o.mt_ms < 0 || !o.translated_text?.trim()) {
            return { error: 'unexpected_outcome', results };
          }
          last = o.request_id;
          count++;
          rows.push({ ms: o.mt_ms, chars: o.translated_text.length, unchanged: o.translated_text.trim() === text });
          break;
        }
      }
    }
    return { results, autoplay: initial.auto_play };
  } finally {
    const state = await read();
    if (!document.hidden && idle(state) && state.history_count === count && state.direction !== initial.direction) {
      await read('translate/direction', { direction: initial.direction });
    }
  }
}

export async function sign({ native, sampleMs = 6000 }) {
  if (!native) {
    let permission;
    try { permission = (await navigator.permissions.query({ name: 'camera' })).state; }
    catch { return { error: 'camera_permission_unknown' }; }
    if (permission !== 'granted') return { error: 'camera_permission_' + permission };
  }
  const original = location.hash;
  const now = () => performance.now();
  const wait = async (predicate, timeout, code) => {
    const start = now();
    while (!predicate()) {
      if (now() - start > timeout || document.hidden) throw Error(code);
      await new Promise(resolve => setTimeout(resolve, 30));
    }
  };
  const video = () => document.querySelector('.df-cambox video.camera-feed');
  const off = () => document.querySelector('.df-cambox button.df-camoff:not(.booth-flip)[aria-label="Tắt camera"]');
  const on = () => document.querySelector('.df-cambox .viewport-msg button.btn-primary:not(:disabled)');
  const packs = () => [...document.querySelectorAll('.df-pick-pack button[role=radio]')];
  const selected = () => packs().findIndex(el => el.getAttribute('aria-checked') === 'true');
  // Read scalar counters only. No pixels, landmarks, recognised text or stream data leave the device.
  function liveView() {
    const v = video();
    const key = v && Object.keys(v).find(k => k.startsWith('__reactFiber$'));
    for (let f = key && v[key]; f; f = f.return) {
      const p = f.memoizedProps;
      const live = p?.camera?.live ?? p?.live;
      if (live?.view) return live;
    }
    return null;
  }
  const enter = now();
  location.hash = '/ki-hieu';
  await wait(() => packs().length === 2 && video() && selected() >= 0, 30000, 'no_sign_view');
  if (off() || video().srcObject) return { error: 'camera_in_use' };
  const first = selected();
  const rows = [];
  try {
    for (const i of [first, 1 - first]) {
      const pack = ['vsl', 'asl'][i];
      const row = { pack, start: i === first ? 'route' : 'switch' };
      rows.push(row);
      const selectTime = i === first ? enter : now();
      let stream, clicked = false;
      try {
        if (selected() !== i) packs()[i].click();
        const rightPack = () => liveView()?.neural?.meta?.pack === pack + '_basic';
        await wait(() => selected() === i && on() && (!native || rightPack()), 60000, 'pack_unavailable');
        if (document.hidden || !/camera/i.test(on().textContent)) throw Error('no_camera_button');
        const start = now();
        row.beforeClickMs = start - selectTime;
        if (native) row.modelFromSelectMs = row.beforeClickMs;
        clicked = true;
        on().click();
        await wait(() => {
          stream = video()?.srcObject;
          return stream?.getVideoTracks()[0]?.readyState === 'live' && video().videoWidth && video().currentTime > 0;
        }, 15000, 'no_video');
        row.videoMs = now() - start;
        if (stream.getAudioTracks().length) throw Error('unexpected_audio');
        await wait(() => {
          const live = liveView();
          if (live?.view.simulated || live?.view.error || !off()) throw Error('inactive_or_simulated');
          if (rightPack() && row.modelFromSelectMs == null) row.modelFromSelectMs = now() - selectTime;
          return rightPack() && live.view.running && !live.view.loading && live.view.engine?.pose && live.lastTick > 0;
        }, 120000, 'no_pose_or_live_counters');
        const ready = now();
        row.clickToReadyMs = ready - start;
        row.selectToReadyMs = ready - selectTime;
        const live = liveView(), track = stream.getVideoTracks()[0];
        row.labels = live.neural.meta.labels.length;
        const facing = track.getSettings().facingMode;
        row.facing = ['user', 'environment'].includes(facing) ? facing : 'unknown';
        row.width = video().videoWidth;
        row.height = video().videoHeight;
        let tick = live.lastTick, ticks = 0, frames = 0, frameId;
        const countFrame = () => { frames++; frameId = video()?.requestVideoFrameCallback(countFrame); };
        frameId = video().requestVideoFrameCallback?.(countFrame);
        try {
          while (now() - ready < sampleMs) {
            await new Promise(resolve => setTimeout(resolve, 10));
            if (document.hidden || track.readyState !== 'live' || !live.view.running || live.view.simulated ||
                live.view.error || !rightPack()) throw Error('interrupted');
            if (live.lastTick !== tick) { ticks++; tick = live.lastTick; }
          }
        } finally {
          if (frameId != null) video()?.cancelVideoFrameCallback(frameId);
        }
        row.sampleMs = now() - ready;
        row.observedProcessingFps = ticks * 1000 / row.sampleMs;
        row.observedPreviewFps = frameId == null ? null : frames * 1000 / row.sampleMs;
        if (row.labels !== [131, 157][i]) throw Error('unexpected_model');
        if (!ticks || (frameId != null && !frames)) throw Error('stalled');
      } catch (e) {
        row.error = /^[a-z_]+$/.test(e.message ?? '') ? e.message : 'sign_error';
      } finally {
        if (clicked) {
          stream ??= video()?.srcObject;
          off()?.click();
          const ended = () => !off() && !video()?.srcObject && (!stream || stream.getTracks().every(t => t.readyState === 'ended'));
          try { await wait(ended, 3000, 'stop_timeout'); }
          catch { stream?.getTracks().forEach(t => t.stop()); row.error = 'stop_timeout'; }
          row.trackEnded = stream ? stream.getTracks().every(t => t.readyState === 'ended') : null;
        }
      }
      if (off() || document.hidden || location.hash !== '#/ki-hieu') break;
    }
  } finally {
    if (location.hash === '#/ki-hieu' && !off()) {
      if (selected() !== first) packs()[first]?.click();
      await wait(() => selected() === first, 3000, 'pack_restore_failed');
      if (native) location.hash = original;
    }
  }
  return { rows };
}
