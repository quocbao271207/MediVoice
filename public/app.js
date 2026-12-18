const copy = {
  home: ['Trang đầu', 'Home'],
  heading: ['Phiên dịch y tế', 'Medical interpreter'],
  viet: ['Việt', 'Vietnamese'],
  eng: ['Anh', 'English'],
  intro: [
    'Cùng MediBot thử dịch hai chiều với tiếng Anh, Trung hoặc Hàn ngay trên máy bạn.',
    'Try Vietnamese translation with English, Chinese or Korean on your device.',
  ],
  try: ['Thử bản web', 'Try the web app'],
  watch: ['Xem demo', 'Watch demo'],
  demo: ['Video demo', 'Demo video'],
  noVideo: ['Không tải được video. Bạn có thể thử bản web bên dưới.', 'The video could not load. Try the web app below.'],
  privacy: ['Xử lý trên thiết bị. Không lưu hay gửi âm thanh.', 'On-device processing. No audio is saved or sent.'],
  safety: [
    'Bản thử giới hạn, không dùng cho chăm sóc y tế. Không thay thế phiên dịch viên hay đánh giá lâm sàng.',
    'Limited demo for non-clinical use only. It cannot replace an interpreter or clinical judgment.',
  ],
};

const $ = selector => document.querySelector(selector);
const video = $('video');
let locale = new URLSearchParams(location.search).get('lang') === 'en' ? 'en' : 'vi';
let page;
const appUrl = () => '/app/?lang=' + locale;
const t = key => copy[key][locale === 'vi' ? 0 : 1];

function localize() {
  document.documentElement.lang = locale;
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
  document.title = 'MediVoice Edge · ' + t(page === 'demo' ? 'demo' : 'heading');
}

document.querySelectorAll('.locale button').forEach(button => {
  button.addEventListener('click', () => {
    locale = button.lang;
    localize();
  });
});

video.addEventListener('error', () => {
  if (page === 'demo' && video.hasAttribute('src')) $('#video-error').hidden = false;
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
    $('#video-error').hidden = true;
    video.poster = './assets/poster.jpg?v=final2';
    video.src = './assets/demo.mp4?v=final2';
    // Keep the original tap for playback. Native controls remain if autoplay is blocked.
    if (play) video.play().catch(() => { $('#video-error').hidden = !video.error; });
  }
  if (!initial) {
    window.scrollTo(0, 0);
    $('[data-page]:not([hidden]) h1').focus({ preventScroll: true });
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
navigate();

if ('serviceWorker' in navigator && window.isSecureContext) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {
      // Optional: the online experience still works in a private or embedded browser.
      console.info('Offline shell unavailable');
    });
  }, { once: true });
}
