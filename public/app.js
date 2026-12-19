import { mountWebviewBanner } from './webview-banner.js';
import { initFeedback, openFeedback, pauseFeedbackTimer, resumeFeedbackTimer } from './feedback.js';

const copy = {
  home: ['Trang đầu', 'Home'],
  badge: ['Bản gọn nhẹ · Việt ⇄ Anh · VSL', 'Streamlined · VI ⇄ EN · VSL'],
  heading: ['Phiên dịch y tế', 'Medical interpreter'],
  viet: ['Việt', 'Vietnamese'],
  eng: ['Anh', 'English'],
  intro: [
    'Cùng MediBot dịch hai chiều Việt – Anh, nhận diện kí hiệu VSL và học cụm từ y tế ngay trên thiết bị.',
    'Translate Vietnamese and English, recognize VSL signs, and practice medical phrases on your device.',
  ],
  try: ['Thử bản web', 'Try the web app'],
  watch: ['Xem demo', 'Watch demo'],
  duration: ['2 phút', '2 min'],
  feedback: ['Góp ý', 'Feedback'],
  tabTranslate: ['Dịch', 'Translate'],
  tabSign: ['Kí hiệu VSL', 'VSL Sign'],
  tabLearn: ['Học', 'Learn'],
  demo: ['Video demo', 'Demo video'],
  demoNote: [
    'Khung góp ý sẽ chỉ hiện sau khi bạn xem xong video.',
    'The feedback popup will only appear after the video finishes.',
  ],
  noVideo: ['Không tải được video. Bạn có thể thử bản web bên dưới.', 'The video could not load. Try the web app below.'],
  privacy: [
    'Bản dịch và VSL chạy trên máy. Micro ưu tiên nhận diện giọng của trình duyệt khi có mạng.',
    'Translation and VSL run on your device. Voice input prefers browser speech recognition when online.',
  ],
  safety: [
    'Bản thử giới hạn cho mục đích trưng bày, không thay thế phiên dịch viên y tế hay chẩn đoán lâm sàng.',
    'Limited demo for exhibition only. It cannot replace a medical interpreter or clinical judgment.',
  ],
};

const LANG_KEY = 'mv.uiLang';
const $ = selector => document.querySelector(selector);
const video = $('video');

function initialLocale() {
  const param = new URLSearchParams(location.search).get('lang');
  if (param === 'en' || param === 'vi') return param;
  try {
    const saved = localStorage.getItem(LANG_KEY);
    if (saved === 'en' || saved === 'vi') return saved;
  } catch {}
  return 'vi';
}

let locale = initialLocale();
let page;
const appUrl = (route = '') => `/app/?lang=${locale}${route}`;
const t = key => copy[key][locale === 'vi' ? 0 : 1];

const banner = mountWebviewBanner({ getLang: () => locale });

function localize() {
  document.documentElement.lang = locale;
  try { localStorage.setItem(LANG_KEY, locale); } catch {}
  document.querySelectorAll('.locale button').forEach(button => {
    button.setAttribute('aria-pressed', String(button.lang === locale));
  });
  document.querySelectorAll('[data-i18n]').forEach(node => {
    node.textContent = t(node.dataset.i18n);
  });
  document.querySelectorAll('[data-label]').forEach(node => {
    node.setAttribute('aria-label', t(node.dataset.label));
  });
  document.querySelectorAll('[data-try]').forEach(link => { link.href = appUrl(); });
  document.querySelectorAll('[data-route]').forEach(link => { link.href = appUrl(link.dataset.route); });
  document.title = 'MediVoice Edge · ' + t(page === 'demo' ? 'demo' : 'heading');
  banner?.updateLang(locale);
}

document.querySelectorAll('.locale button').forEach(button => {
  button.addEventListener('click', () => {
    locale = button.lang === 'en' ? 'en' : 'vi';
    localize();
  });
});

document.querySelectorAll('[data-feedback]').forEach(button => {
  button.addEventListener('click', () => openFeedback({ reason: page === 'demo' ? 'demo-button' : 'landing-button' }));
});

video.addEventListener('error', () => {
  if (page === 'demo' && video.hasAttribute('src')) $('#video-error').hidden = false;
});

video.addEventListener('ended', () => {
  if (page === 'demo') openFeedback({ reason: 'demo-ended' });
});

function navigate(play = false) {
  if (location.hash === '#try') { location.replace(appUrl()); return; }
  const next = location.hash === '#demo' ? 'demo' : 'home';
  if (next === page) return;
  if (page === 'demo') {
    video.pause();
    video.removeAttribute('src');
    video.load();
  }
  const initial = !page;
  page = next;
  document.querySelectorAll('[data-page]').forEach(section => {
    section.hidden = section.dataset.page !== page;
  });
  $('#page-bar').hidden = page === 'home';
  localize();
  if (page === 'demo') {
    pauseFeedbackTimer();
    $('#video-error').hidden = true;
    video.poster = './assets/poster.jpg?v=final2';
    video.src = './assets/demo.mp4?v=final2';
    if (play) video.play().catch(() => { $('#video-error').hidden = !video.error; });
  } else {
    resumeFeedbackTimer();
  }
  if (!initial) {
    window.scrollTo(0, 0);
    $('[data-page]:not([hidden]) [tabindex="-1"]')?.focus({ preventScroll: true });
  }
}

document.querySelectorAll('a[href^="#"]').forEach(link => {
  link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (location.hash !== link.hash) history.pushState(null, '', link.hash);
    navigate(true);
  });
});
window.addEventListener('hashchange', () => navigate());
window.addEventListener('pagehide', () => video.pause());

initFeedback({ mode: 'home', getLang: () => locale });
navigate();

if ('serviceWorker' in navigator && window.isSecureContext) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {
      console.info('Offline shell unavailable');
    });
  }, { once: true });
}
