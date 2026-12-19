// Shared in-app browser banner (Zalo / Facebook / Messenger / TikTok / Instagram / Line / WeChat).
// Renders in normal document flow so it never overlaps sticky headers or safe areas.

const DISMISS_KEY = 'mv.webviewBanner.dismissed';
const WEBVIEW_RE = /\b(FBAN|FBAV|FB_IAB|Messenger|Instagram|Zalo|Line|MicroMessenger|TikTok|BytedanceWebview|musical_ly|Snapchat|Twitter|Telegram)\b/i;

function isInAppBrowser(ua) {
  if (WEBVIEW_RE.test(ua)) return true;
  if (/\bAndroid\b/i.test(ua) && /\bwv\b/i.test(ua)) return true;
  if (/\b(iPhone|iPad|iPod)\b/i.test(ua) && /AppleWebKit/i.test(ua) && !/Safari/i.test(ua)) return true;
  return false;
}

function getLang(explicit) {
  const val = explicit || document.documentElement.lang || 'vi';
  return val === 'en' ? 'en' : 'vi';
}

function copyText(lang) {
  return lang === 'en'
    ? {
        msg: 'Open in Chrome or Safari for full microphone, camera and voice playback.',
        openChrome: 'Open in Chrome',
        copy: 'Copy link',
        copied: 'Copied',
        close: 'Dismiss notice',
      }
    : {
        msg: 'Mở bằng Chrome hoặc Safari để dùng mic, camera và giọng đọc ổn định nhất.',
        openChrome: 'Mở bằng Chrome',
        copy: 'Sao chép link',
        copied: 'Đã chép',
        close: 'Ẩn thông báo',
      };
}

function androidChromeIntentUrl() {
  const url = new URL(location.href);
  const scheme = url.protocol === 'http:' ? 'http' : 'https';
  const stripped = url.href.replace(/^https?:\/\//i, '');
  return `intent://${stripped}#Intent;scheme=${scheme};package=com.android.chrome;S.browser_fallback_url=${encodeURIComponent(url.href)};end`;
}

export function mountWebviewBanner(opts = {}) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return null;
  try {
    if (sessionStorage.getItem(DISMISS_KEY) === '1') return null;
  } catch {}
  const ua = navigator.userAgent || '';
  if (!isInAppBrowser(ua)) return null;
  if (document.querySelector('.open-chrome-bar')) return null;

  const isAndroid = /\bAndroid\b/i.test(ua);
  const lang = getLang(opts.lang);
  const t = copyText(lang);

  const bar = document.createElement('div');
  bar.className = 'open-chrome-bar';
  bar.setAttribute('role', 'region');
  bar.setAttribute('aria-label', t.msg);
  bar.setAttribute('translate', 'no');

  const msg = document.createElement('span');
  msg.className = 'open-chrome-msg';
  msg.textContent = t.msg;
  bar.appendChild(msg);

  const actions = document.createElement('span');
  actions.className = 'open-chrome-actions';

  if (isAndroid) {
    const link = document.createElement('a');
    link.className = 'open-chrome-btn';
    link.href = androidChromeIntentUrl();
    link.textContent = t.openChrome;
    actions.appendChild(link);
  }

  const copyBtn = document.createElement('button');
  copyBtn.type = 'button';
  copyBtn.className = isAndroid ? 'open-chrome-link' : 'open-chrome-btn';
  copyBtn.textContent = t.copy;
  const status = document.createElement('span');
  status.className = 'mv-sr-only';
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');

  let resetTimer;
  copyBtn.addEventListener('click', async () => {
    let ok = false;
    try {
      await navigator.clipboard.writeText(location.href);
      ok = true;
    } catch {
      try {
        const ta = document.createElement('textarea');
        ta.value = location.href;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        ta.remove();
      } catch {}
    }
    if (ok) {
      copyBtn.textContent = t.copied;
      status.textContent = t.copied + '\u00A0';
      clearTimeout(resetTimer);
      resetTimer = setTimeout(() => {
        copyBtn.textContent = copyText(getLang(opts.getLang?.() || opts.lang)).copy;
        status.textContent = '';
      }, 2000);
    }
  });
  actions.appendChild(copyBtn);
  actions.appendChild(status);

  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'open-chrome-close';
  close.setAttribute('aria-label', t.close);
  close.textContent = '×';
  close.addEventListener('click', () => {
    try { sessionStorage.setItem(DISMISS_KEY, '1'); } catch {}
    bar.remove();
  });
  actions.appendChild(close);

  bar.appendChild(actions);

  const mountTarget = opts.parent || document.body;
  mountTarget.insertBefore(bar, mountTarget.firstChild);

  return {
    el: bar,
    updateLang(nextLang) {
      const next = copyText(getLang(nextLang));
      bar.setAttribute('aria-label', next.msg);
      msg.textContent = next.msg;
      const chromeLink = actions.querySelector('a.open-chrome-btn');
      if (chromeLink) chromeLink.textContent = next.openChrome;
      copyBtn.textContent = next.copy;
      close.setAttribute('aria-label', next.close);
    },
  };
}
