// MediVoice Edge — Bilingual voice-enabled Feedback Popup & local export view.
// Stores responses in localStorage (mv.feedback.items) and optionally POSTs to
// window.MEDIVOICE_FEEDBACK_CONFIG.webhookUrl (Google Apps Script / Formspree).

const KEYS = {
  dismissed: 'mv.feedback.dismissed',
  snoozeUntil: 'mv.feedback.snoozeUntil',
  submitted: 'mv.feedback.submitted',
  items: 'mv.feedback.items',
};

const TEXT = {
  vi: {
    title: 'Góp ý nhanh cho MediVoice',
    subtitle: 'Chỉ mất 20 giây — giúp đội thi làm sản phẩm tốt hơn nhé!',
    close: 'Đóng hộp góp ý',
    q1: '1. Nếu chấm sao, bạn cho MediVoice mấy sao? ⭐',
    notRated: 'Chưa chấm sao',
    starUnit: '/ 5 sao',
    reactions: {
      0: 'Kéo hoặc chạm vào sao để chấm nhé!',
      0.5: 'Hic, tụi mình sẽ cố gắng gấp 10! 🥲',
      1: 'Chưa ưng rồi, chỉ tụi mình cách sửa nha!',
      1.5: 'Cần nâng cấp thêm nhiều lắm đây!',
      2: 'Tạm tạm thôi, góp ý giúp mình với!',
      2.5: 'Được nửa đường rồi, còn gì chưa ổn?',
      3: 'Ổn áp! Thêm chút nữa là xịn!',
      3.5: 'Khá ngon rồi nè, tụi mình nghe bạn!',
      4: 'Quá đã! Rất vui vì bạn thích MediVoice!',
      4.5: 'Gần tuyệt đối rồi, cảm ơn bạn nhiều!',
      5: '5 sao trọn vẹn! Đội thi nhảy cẫng lên luôn! 🎉',
    },
    q2: '2. MediVoice có thể cải thiện điều gì?',
    q2Placeholder: 'Ví dụ: tốc độ dịch, nhận diện giọng nói, giao diện điện thoại… (hoặc bấm mic để nói)',
    chips: ['Tốc độ dịch', 'Nhận diện giọng', 'Giao diện', 'Kí hiệu VSL', 'Tính năng học'],
    micIdle: 'Nói để nhập góp ý',
    micStop: 'Dừng ghi âm',
    micListening: 'Đang nghe… nói góp ý của bạn nhé.',
    micLoading: 'Đang mở micro…',
    micDenied: 'Không có quyền micro. Hãy gõ trực tiếp hoặc mở bằng Chrome/Safari.',
    micError: 'Chưa nghe rõ, bạn thử lại hoặc gõ trực tiếp nhé.',
    micUnsupported: 'Trình duyệt này chưa hỗ trợ ghi âm trực tiếp.',
    q3: '3. Bạn có muốn nhắn nhủ gì cho đội thi không?',
    q3Placeholder: 'Một lời động viên, ý tưởng mới hay góp ý nhỏ đều rất quý!',
    submit: 'Gửi góp ý ngay',
    sending: 'Đang gửi…',
    skip: 'Bỏ qua',
    snooze: 'Hiện lại sau 5 phút',
    needInput: 'Hãy chọn số sao hoặc nhập ít nhất một góp ý nhé!',
    thanksTitle: 'Cảm ơn bạn rất nhiều!',
    thanksBody: 'Góp ý của bạn đã được ghi nhận và là động lực cực lớn để đội thi MediVoice hoàn thiện sản phẩm.',
    done: 'Quay lại trải nghiệm',
    exportTitle: 'Danh sách góp ý đã lưu',
    exportEmpty: 'Chưa có góp ý nào được lưu trên trình duyệt này.',
    exportCsv: 'Tải CSV (Excel)',
    exportJson: 'Tải JSON',
    exportClear: 'Xoá toàn bộ',
    exportClearConfirm: 'Bấm lại để xoá',
    exportCount: n => `${n} góp ý đã lưu`,
  },
  en: {
    title: 'Quick MediVoice Feedback',
    subtitle: 'Takes 20 seconds — help the team make MediVoice even better!',
    close: 'Close feedback dialog',
    q1: '1. How many stars does MediVoice earn today? ⭐',
    notRated: 'Not rated',
    starUnit: '/ 5 stars',
    reactions: {
      0: 'Drag or tap the stars to rate!',
      0.5: 'Oof — we will work 10× harder! 🥲',
      1: 'Not great yet. Tell us how to fix it!',
      1.5: 'Needs quite a bit of polish!',
      2: 'Getting there — your tips help a lot!',
      2.5: 'Halfway there! What felt off?',
      3: 'Solid! A bit more polish will shine!',
      3.5: 'Pretty good! We are all ears!',
      4: 'Awesome! Glad you liked MediVoice!',
      4.5: 'Nearly perfect — thank you so much!',
      5: 'Full 5 stars! The team is cheering! 🎉',
    },
    q2: '2. What could MediVoice improve?',
    q2Placeholder: 'E.g. translation speed, voice recognition, mobile layout… (or tap mic to dictate)',
    chips: ['Speed', 'Voice recognition', 'UI layout', 'VSL signs', 'Learn tab'],
    micIdle: 'Dictate feedback with mic',
    micStop: 'Stop recording',
    micListening: 'Listening… speak your feedback.',
    micLoading: 'Opening microphone…',
    micDenied: 'Microphone blocked. Type below or open in Chrome/Safari.',
    micError: 'Could not catch that. Try again or type below.',
    micUnsupported: 'Direct dictation is not supported in this browser.',
    q3: '3. Any note or encouragement for the team?',
    q3Placeholder: 'A kind word, wild idea, or tiny tip means a lot!',
    submit: 'Send feedback',
    sending: 'Sending…',
    skip: 'Skip',
    snooze: 'Remind me in 5 min',
    needInput: 'Please pick a star rating or write a quick note!',
    thanksTitle: 'Thank you so much!',
    thanksBody: 'Your feedback has been saved and gives the MediVoice team huge energy to keep improving.',
    done: 'Back to MediVoice',
    exportTitle: 'Saved feedback entries',
    exportEmpty: 'No feedback entries stored in this browser yet.',
    exportCsv: 'Download CSV (Excel)',
    exportJson: 'Download JSON',
    exportClear: 'Clear all',
    exportClearConfirm: 'Tap again to clear',
    exportCount: n => `${n} saved entries`,
  },
};

const CONFETTI_COLORS = ['#0ea5e9', '#14b8a6', '#f59e0b', '#e11d48', '#8b5cf6', '#10b981'];

let state = {
  initialized: false,
  mode: 'home',
  getLang: () => (document.documentElement.lang === 'en' ? 'en' : 'vi'),
  isBusy: () => false,
  dialog: null,
  exportDialog: null,
  timer: null,
  paused: false,
  engineModule: null,
  recording: false,
  lastAction: 'closed',
};

function cfg() {
  const raw = globalThis.MEDIVOICE_FEEDBACK_CONFIG || {};
  return {
    webhookUrl: typeof raw.webhookUrl === 'string' ? raw.webhookUrl.trim() : '',
    autoDelayMs: Number(raw.autoDelayMs) > 0 ? Number(raw.autoDelayMs) : 60_000,
    snoozeMs: Number(raw.snoozeMs) > 0 ? Number(raw.snoozeMs) : 5 * 60_000,
  };
}

function getLang() {
  const l = state.getLang?.() || document.documentElement.lang || 'vi';
  return l === 'en' ? 'en' : 'vi';
}

function readItems() {
  try {
    const parsed = JSON.parse(localStorage.getItem(KEYS.items) || '[]');
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveItems(list) {
  try {
    localStorage.setItem(KEYS.items, JSON.stringify(list));
  } catch {}
}

function getFlag(key) {
  try {
    return localStorage.getItem(key) || '';
  } catch {
    return '';
  }
}

function setFlag(key, value) {
  try {
    localStorage.setItem(key, String(value));
  } catch {}
}

function isSilenced() {
  return getFlag(KEYS.dismissed) === '1' || getFlag(KEYS.submitted) === '1';
}

function anotherModalOpen(exceptEl) {
  return Array.from(document.querySelectorAll('dialog[open]')).some(el => el !== exceptEl);
}

// Safari/Firefox exit transition helper (where allow-discrete / overlay may not keep dialog rendered).
function closeTopLayer(dialog, returnValue = '') {
  if (!dialog?.open) return;
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const supportsDiscrete = globalThis.CSS?.supports?.('transition-behavior', 'allow-discrete')
    && globalThis.CSS?.supports?.('overlay', 'auto');
  if (reduced || supportsDiscrete) {
    dialog.close(returnValue);
    return;
  }
  if (dialog.hasAttribute('data-closing')) return;
  dialog.setAttribute('data-closing', '');
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    dialog.removeAttribute('data-closing');
    if (dialog.open) dialog.close(returnValue);
  };
  dialog.addEventListener('transitionend', e => {
    if (e.target === dialog) finish();
  }, { once: true });
  setTimeout(finish, 320);
}

function clearTimer() {
  if (state.timer) {
    clearTimeout(state.timer);
    state.timer = null;
  }
}

function scheduleAuto(delayMs) {
  clearTimer();
  if (state.mode !== 'app' || state.paused || isSilenced()) return;
  const wait = Math.max(0, delayMs);
  state.timer = setTimeout(() => {
    state.timer = null;
    if (state.mode !== 'app' || state.paused || isSilenced()) return;
    if (document.hidden || state.dialog?.open || anotherModalOpen(state.dialog) || state.isBusy?.()) {
      scheduleAuto(10_000);
      return;
    }
    openFeedback({ reason: 'auto-60s' });
  }, wait);
}

export function pauseFeedbackTimer() {
  state.paused = true;
  clearTimer();
}

export function resumeFeedbackTimer() {
  state.paused = false;
  if (state.mode !== 'app' || isSilenced()) return;
  const snooze = Number(getFlag(KEYS.snoozeUntil) || 0);
  const remaining = snooze > Date.now() ? snooze - Date.now() : cfg().autoDelayMs;
  scheduleAuto(remaining);
}

function stopMic() {
  if (state.recording && state.engineModule?.cancelAudio) {
    try { state.engineModule.cancelAudio(); } catch {}
  }
  state.recording = false;
}

function buildConfetti(container) {
  container.innerHTML = '';
  for (let i = 0; i < 18; i++) {
    const piece = document.createElement('i');
    const angle = (Math.PI * 2 * i) / 18 + (Math.random() - 0.5) * 0.25;
    const dist = 70 + Math.random() * 90;
    const tx = `${Math.round(Math.cos(angle) * dist)}px`;
    const ty = `${Math.round(Math.sin(angle) * dist - 40)}px`;
    piece.style.setProperty('--tx', tx);
    piece.style.setProperty('--ty', ty);
    piece.style.setProperty('--rot', `${Math.round((Math.random() - 0.5) * 520)}deg`);
    piece.style.setProperty('--d', `${(i % 5) * 35}ms`);
    piece.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
    container.appendChild(piece);
  }
}

function ensureDialog() {
  if (state.dialog) return state.dialog;
  const dialog = document.createElement('dialog');
  dialog.id = 'mv-feedback-dialog';
  dialog.className = 'mv-fb-dialog';
  dialog.setAttribute('aria-labelledby', 'mv-fb-title');
  dialog.setAttribute('closedby', 'any');
  dialog.setAttribute('translate', 'no');

  // Light-dismiss fallback for browsers without <dialog closedby> (Safari).
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    const outside = e => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    dialog.addEventListener('pointerdown', e => { pressedOutside = outside(e); });
    dialog.addEventListener('pointerup', e => {
      if (pressedOutside && outside(e)) closeTopLayer(dialog, 'dismiss');
    });
  }

  dialog.addEventListener('close', () => {
    stopMic();
    const val = dialog.returnValue || '';
    dialog.returnValue = '';
    if (val === 'skip') {
      setFlag(KEYS.dismissed, '1');
      clearTimer();
    } else if (val !== 'submitted') {
      // "Remind me later", the × button, Esc and a tap outside all mean "not now". Remember each
      // of them like a snooze, or the form returns after every tab switch and every reload.
      const until = Date.now() + cfg().snoozeMs;
      setFlag(KEYS.snoozeUntil, until);
      if (state.mode === 'app' && !state.paused && !isSilenced()) {
        scheduleAuto(cfg().snoozeMs);
      }
    }
  });

  document.body.appendChild(dialog);
  state.dialog = dialog;
  return dialog;
}

function renderFeedbackForm(dialog, reason) {
  const lang = getLang();
  const t = TEXT[lang];
  const selectedChips = new Set();

  dialog.innerHTML = `
    <div class="mv-fb-card">
      <div class="mv-fb-head">
        <div class="mv-fb-avatar" aria-hidden="true">
          <img src="/assets/medibot.png" alt="" width="42" height="42">
        </div>
        <div class="mv-fb-title-wrap">
          <h1 id="mv-fb-title" class="mv-fb-title"></h1>
          <p class="mv-fb-sub"></p>
        </div>
        <button type="button" class="mv-fb-close" data-action="close" aria-label="${t.close}">×</button>
      </div>

      <form class="mv-fb-form" novalidate>
        <div class="mv-fb-field">
          <label class="mv-fb-label" for="mv-fb-rating">${t.q1}</label>
          <div class="mv-fb-stars-box">
            <input
              id="mv-fb-rating"
              class="rating"
              type="range"
              min="0"
              max="5"
              step="0.5"
              value="0"
              aria-valuetext="${t.notRated}"
            >
            <output class="mv-fb-reaction" for="mv-fb-rating" data-score="0" aria-hidden="true"></output>
          </div>
        </div>

        <div class="mv-fb-field">
          <div class="mv-fb-label-row">
            <label class="mv-fb-label" for="mv-fb-improve">${t.q2}</label>
          </div>
          <div class="mv-fb-chips" role="group" aria-label="${t.q2}"></div>
          <div class="mv-fb-ta-wrap">
            <textarea id="mv-fb-improve" class="mv-fb-textarea has-mic" rows="3" maxlength="1000" placeholder="${t.q2Placeholder}"></textarea>
            <button type="button" class="mv-fb-mic" data-action="mic" aria-label="${t.micIdle}" aria-pressed="false" title="${t.micIdle}">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <rect x="9" y="2.5" width="6" height="11" rx="3"></rect>
                <path d="M5 10.5a7 7 0 0 0 14 0M12 17.5V21M9 21h6"></path>
              </svg>
            </button>
          </div>
          <div class="mv-fb-mic-status" aria-live="polite"></div>
        </div>

        <div class="mv-fb-field">
          <label class="mv-fb-label" for="mv-fb-note">${t.q3}</label>
          <textarea id="mv-fb-note" class="mv-fb-textarea" rows="2" maxlength="1000" placeholder="${t.q3Placeholder}"></textarea>
        </div>

        <p class="mv-fb-error" hidden role="alert"></p>

        <div class="mv-fb-submit-wrap">
          <button type="submit" class="mv-fb-submit">
            <span>${t.submit}</span>
            <svg class="mv-fb-plane" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M22 2 11 13M22 2l-7 20-4-9-9-4Z"></path>
            </svg>
          </button>
        </div>

        <div class="mv-fb-footer">
          <button type="button" class="mv-fb-ghost" data-action="skip">${t.skip}</button>
          <button type="button" class="mv-fb-ghost" data-action="snooze">${t.snooze}</button>
        </div>
      </form>
    </div>
  `;

  dialog.querySelector('#mv-fb-title').textContent = t.title;
  dialog.querySelector('.mv-fb-sub').textContent = t.subtitle;

  const range = dialog.querySelector('#mv-fb-rating');
  const reaction = dialog.querySelector('.mv-fb-reaction');
  const improve = dialog.querySelector('#mv-fb-improve');
  const note = dialog.querySelector('#mv-fb-note');
  const chipsWrap = dialog.querySelector('.mv-fb-chips');
  const micBtn = dialog.querySelector('[data-action="mic"]');
  const micStatus = dialog.querySelector('.mv-fb-mic-status');
  const errEl = dialog.querySelector('.mv-fb-error');
  const form = dialog.querySelector('form');
  const submitBtn = dialog.querySelector('.mv-fb-submit');

  const syncRating = () => {
    const val = Number(range.value) || 0;
    range.style.setProperty('--control-value', String(val));
    range.setAttribute('aria-valuetext', val > 0 ? `${val} ${t.starUnit}` : t.notRated);
    reaction.dataset.score = String(val);
    reaction.textContent = val > 0
      ? `${val} ★ · ${t.reactions[val] || ''}`
      : t.reactions[0];
    if (val > 0) errEl.hidden = true;
  };
  syncRating();
  range.addEventListener('input', syncRating);

  const clearPreview = () => range.style.removeProperty('--pointer-x');
  range.addEventListener('pointermove', event => {
    if (event.pointerType === 'touch' || range.disabled) return;
    const { left, right, width } = range.getBoundingClientRect();
    const x = getComputedStyle(range).direction === 'rtl' ? right - event.clientX : event.clientX - left;
    const norm = Math.min(1, Math.max(0, x / (width || 1)));
    range.style.setProperty('--pointer-x', String(norm));
  });
  for (const ev of ['pointerleave', 'pointercancel', 'blur', 'input']) {
    range.addEventListener(ev, clearPreview);
  }

  for (const label of t.chips) {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'mv-fb-chip';
    chip.textContent = label;
    chip.setAttribute('aria-pressed', 'false');
    chip.addEventListener('click', () => {
      const active = selectedChips.has(label);
      if (active) {
        selectedChips.delete(label);
        chip.setAttribute('aria-pressed', 'false');
      } else {
        selectedChips.add(label);
        chip.setAttribute('aria-pressed', 'true');
        const current = improve.value.trim();
        if (!current.toLowerCase().includes(label.toLowerCase())) {
          improve.value = current ? `${current}; ${label}` : `${label}: `;
          improve.focus();
        }
        errEl.hidden = true;
      }
    });
    chipsWrap.appendChild(chip);
  }

  improve.addEventListener('input', () => { if (improve.value.trim()) errEl.hidden = true; });
  note.addEventListener('input', () => { if (note.value.trim()) errEl.hidden = true; });

  // Dictation using MediVoice's own ./engine.js (lazy-loaded).
  let baseDraft = '';
  micBtn.addEventListener('click', async () => {
    if (state.recording) {
      stopMic();
      micBtn.classList.remove('is-recording');
      micBtn.setAttribute('aria-pressed', 'false');
      micBtn.setAttribute('aria-label', t.micIdle);
      micStatus.className = 'mv-fb-mic-status';
      micStatus.textContent = '';
      return;
    }
    micBtn.classList.add('is-recording');
    micBtn.setAttribute('aria-pressed', 'true');
    micBtn.setAttribute('aria-label', t.micStop);
    micStatus.className = 'mv-fb-mic-status is-live';
    micStatus.textContent = t.micLoading;
    state.recording = true;
    baseDraft = improve.value.trim();

    try {
      if (!state.engineModule) {
        state.engineModule = await import('/engine.js');
        const ok = await state.engineModule.canListen(lang);
        if (!ok) throw Object.assign(new Error('unsupported'), { code: 'unsupported' });
      }
      const transcript = await state.engineModule.listen(
        lang,
        () => {
          if (state.recording) micStatus.textContent = t.micListening;
        },
        interim => {
          if (state.recording && interim) {
            improve.value = baseDraft ? `${baseDraft} ${interim}` : interim;
          }
        },
      );
      if (transcript) {
        improve.value = baseDraft ? `${baseDraft} ${transcript}` : transcript;
        errEl.hidden = true;
      }
      micStatus.className = 'mv-fb-mic-status';
      micStatus.textContent = '';
    } catch (err) {
      const code = err?.code || '';
      if (err?.name !== 'AbortError' && code !== 'aborted') {
        micStatus.className = 'mv-fb-mic-status is-error';
        micStatus.textContent = code === 'not-allowed'
          ? t.micDenied
          : code === 'unsupported'
            ? t.micUnsupported
            : t.micError;
      } else {
        micStatus.className = 'mv-fb-mic-status';
        micStatus.textContent = '';
      }
    } finally {
      state.recording = false;
      micBtn.classList.remove('is-recording');
      micBtn.setAttribute('aria-pressed', 'false');
      micBtn.setAttribute('aria-label', t.micIdle);
    }
  });

  dialog.querySelector('[data-action="close"]').addEventListener('click', () => {
    closeTopLayer(dialog, 'dismiss');
  });
  dialog.querySelector('[data-action="skip"]').addEventListener('click', () => {
    closeTopLayer(dialog, 'skip');
  });
  dialog.querySelector('[data-action="snooze"]').addEventListener('click', () => {
    closeTopLayer(dialog, 'snooze');
  });

  form.addEventListener('submit', async e => {
    e.preventDefault();
    stopMic();
    const rating = Number(range.value) || 0;
    const improvements = improve.value.trim();
    const message = note.value.trim();
    if (rating === 0 && !improvements && !message) {
      errEl.textContent = t.needInput;
      errEl.hidden = false;
      range.focus();
      return;
    }
    errEl.hidden = true;
    submitBtn.disabled = true;
    submitBtn.querySelector('span').textContent = t.sending;

    const entry = {
      id: `fb-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      timestamp: new Date().toISOString(),
      lang,
      source: state.mode,
      reason: reason || 'manual',
      rating,
      tags: Array.from(selectedChips),
      improvements,
      note: message,
      route: location.pathname + location.hash,
      ua: navigator.userAgent.slice(0, 140),
    };

    const items = readItems();
    items.unshift(entry);
    saveItems(items);
    setFlag(KEYS.submitted, '1');
    clearTimer();

    const { webhookUrl } = cfg();
    if (webhookUrl) {
      try {
        await fetch(webhookUrl, {
          method: 'POST',
          mode: 'no-cors',
          headers: { 'Content-Type': 'text/plain;charset=utf-8' },
          body: JSON.stringify(entry),
        });
      } catch {
        // Local copy is already saved safely.
      }
    }

    renderThankYou(dialog, t);
  });
}

function renderThankYou(dialog, t) {
  dialog.innerHTML = `
    <div class="mv-fb-card">
      <div class="mv-fb-thanks">
        <div class="mv-fb-confetti" aria-hidden="true"></div>
        <div class="mv-fb-thanks-icon" aria-hidden="true">✓</div>
        <h1 id="mv-fb-title" class="mv-fb-title">${t.thanksTitle}</h1>
        <p>${t.thanksBody}</p>
        <button type="button" class="mv-fb-submit" data-action="done" style="margin-top:8px;">
          <span>${t.done}</span>
        </button>
      </div>
    </div>
  `;
  const confetti = dialog.querySelector('.mv-fb-confetti');
  buildConfetti(confetti);
  requestAnimationFrame(() => confetti.classList.add('is-bursting'));
  const doneBtn = dialog.querySelector('[data-action="done"]');
  doneBtn.focus();
  doneBtn.addEventListener('click', () => closeTopLayer(dialog, 'submitted'));
}

export function openFeedback(opts = {}) {
  const reason = opts.reason || 'manual';
  if (reason === 'demo-ended' && isSilenced()) return;
  const dialog = ensureDialog();
  if (dialog.open) return;
  renderFeedbackForm(dialog, reason);
  dialog.showModal();
  // Prefetch speech module while the visitor reads the dialog so tapping Mic keeps the iOS user gesture.
  if (!state.engineModule) {
    import('/engine.js')
      .then(m => {
        state.engineModule = m;
        return m.canListen(getLang());
      })
      .catch(() => {});
  }
  const focusEl = dialog.querySelector('#mv-fb-rating');
  focusEl?.focus();
}

function csvCell(v) {
  const str = String(v ?? '').replace(/"/g, '""');
  return `"${str}"`;
}

function downloadFile(name, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function openFeedbackExport() {
  const t = TEXT[getLang()];
  if (!state.exportDialog) {
    const d = document.createElement('dialog');
    d.id = 'mv-feedback-export-dialog';
    d.className = 'mv-fb-export-dialog';
    d.setAttribute('aria-labelledby', 'mv-fb-export-title');
    d.setAttribute('closedby', 'any');
    d.setAttribute('translate', 'no');
    d.addEventListener('close', () => { d.returnValue = ''; });
    document.body.appendChild(d);
    state.exportDialog = d;
  }
  const dialog = state.exportDialog;
  const items = readItems();

  dialog.innerHTML = `
    <div class="mv-fb-card">
      <div class="mv-fb-head">
        <div class="mv-fb-title-wrap">
          <h1 id="mv-fb-export-title" class="mv-fb-title">${t.exportTitle}</h1>
          <p class="mv-fb-sub">${t.exportCount(items.length)}</p>
        </div>
        <button type="button" class="mv-fb-close" data-action="close" aria-label="${t.close}">×</button>
      </div>
      <div class="mv-fb-export-actions">
        <button type="button" class="mv-fb-export-btn primary" data-action="csv" ${items.length ? '' : 'disabled'}>${t.exportCsv}</button>
        <button type="button" class="mv-fb-export-btn" data-action="json" ${items.length ? '' : 'disabled'}>${t.exportJson}</button>
        <button type="button" class="mv-fb-export-btn danger" data-action="clear" ${items.length ? '' : 'disabled'}>${t.exportClear}</button>
      </div>
      <div class="mv-fb-export-list"></div>
    </div>
  `;

  const listEl = dialog.querySelector('.mv-fb-export-list');
  if (!items.length) {
    const empty = document.createElement('p');
    empty.className = 'mv-fb-sub';
    empty.textContent = t.exportEmpty;
    listEl.appendChild(empty);
  } else {
    for (const item of items) {
      const card = document.createElement('div');
      card.className = 'mv-fb-export-item';
      const meta = document.createElement('div');
      meta.className = 'mv-fb-export-meta';
      const score = document.createElement('span');
      score.textContent = `${item.rating || 0} ★ · ${item.source || ''}/${item.reason || ''}`;
      const time = document.createElement('span');
      time.textContent = new Date(item.timestamp).toLocaleString(getLang() === 'vi' ? 'vi-VN' : 'en-US');
      meta.append(score, time);
      card.appendChild(meta);
      if (item.improvements) {
        const p = document.createElement('div');
        p.textContent = item.improvements;
        card.appendChild(p);
      }
      if (item.note) {
        const p = document.createElement('div');
        p.style.color = '#51677a';
        p.textContent = `“${item.note}”`;
        card.appendChild(p);
      }
      listEl.appendChild(card);
    }
  }

  dialog.querySelector('[data-action="close"]').addEventListener('click', () => closeTopLayer(dialog));
  dialog.querySelector('[data-action="csv"]').addEventListener('click', () => {
    const header = ['id', 'timestamp', 'lang', 'source', 'reason', 'rating', 'tags', 'improvements', 'note', 'route'];
    const rows = items.map(it => header.map(k => csvCell(Array.isArray(it[k]) ? it[k].join('; ') : it[k])).join(','));
    const csv = '\uFEFF' + [header.join(','), ...rows].join('\r\n');
    downloadFile('medivoice-feedback.csv', csv, 'text/csv;charset=utf-8');
  });
  dialog.querySelector('[data-action="json"]').addEventListener('click', () => {
    downloadFile('medivoice-feedback.json', JSON.stringify(items, null, 2), 'application/json;charset=utf-8');
  });
  const clearBtn = dialog.querySelector('[data-action="clear"]');
  let armTimer;
  clearBtn.addEventListener('click', () => {
    if (clearBtn.dataset.armed !== '1') {
      clearBtn.dataset.armed = '1';
      clearBtn.textContent = t.exportClearConfirm;
      clearTimeout(armTimer);
      armTimer = setTimeout(() => {
        delete clearBtn.dataset.armed;
        clearBtn.textContent = t.exportClear;
      }, 4000);
      return;
    }
    clearTimeout(armTimer);
    saveItems([]);
    openFeedbackExport();
  });

  if (!dialog.open) dialog.showModal();
}

export function initFeedback(opts = {}) {
  state.mode = opts.mode || 'home';
  if (typeof opts.getLang === 'function') state.getLang = opts.getLang;
  if (typeof opts.isBusy === 'function') state.isBusy = opts.isBusy;
  state.paused = false;

  globalThis.mvOpenFeedback = openFeedback;
  globalThis.mvExportFeedback = openFeedbackExport;

  if (!state.initialized) {
    state.initialized = true;
    if (typeof document !== 'undefined') {
      const styleCheck = document.querySelector('link[href*="feedback.css"]');
      if (!styleCheck) {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = '/feedback.css';
        document.head.appendChild(link);
      }
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden && state.mode === 'app' && !state.paused && !isSilenced() && !state.timer &&
            !state.dialog?.open) {
          const snooze = Number(getFlag(KEYS.snoozeUntil) || 0);
          scheduleAuto(snooze > Date.now() ? snooze - Date.now() : 5_000);
        }
      });
    }
  }

  // Handle ?feedback=export query shortcut.
  try {
    if (new URLSearchParams(location.search).get('feedback') === 'export') {
      setTimeout(() => openFeedbackExport(), 150);
    }
  } catch {}

  if (state.mode === 'app') {
    const snooze = Number(getFlag(KEYS.snoozeUntil) || 0);
    const remaining = snooze > Date.now() ? snooze - Date.now() : cfg().autoDelayMs;
    scheduleAuto(remaining);
  } else {
    clearTimer();
  }
}
