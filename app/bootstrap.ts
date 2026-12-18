import { registerPhrasebook } from "./engine.js";
import book from "./learn/content/phrasebook.json";
import { UI_LANGS, setUiLang, getUiLang } from "./i18n";

registerPhrasebook(book.phrases.map(({ vi, en, zh, ko }) => ({ vi, en, zh, ko })));
const language = new URLSearchParams(location.search).get("lang");
const choice = UI_LANGS.find(item => item.id === language);
if (choice) setUiLang(choice.id);

const labels = {
  vi: ["‹ Trang đầu", "Bản thử · Không dùng khám bệnh", "Demo 2 phút"],
  en: ["‹ Home", "Demo only · Not for clinical use", "Demo 2 min"],
  zh: ["‹ 首页", "仅供演示 · 不用于诊疗", "演示 2分钟"],
  ko: ["‹ 홈", "시연용 · 진료에 사용 금지", "데모 2분"],
};

function updateBar() {
  const lang = getUiLang();
  const prefix = lang === "en" ? "/?lang=en" : "/";
  document.querySelectorAll<HTMLElement>(".booth-return > *").forEach((el, i) => {
    el.textContent = labels[lang][i];
    if (el instanceof HTMLAnchorElement) el.href = prefix + (i === 2 ? "#demo" : "");
  });
}
updateBar();
(function showChromeHintInWebView() {
  const ua = navigator.userAgent || "";
  if (!/Zalo|FBAN|FBAV|FB_IAB|Instagram|Line\/|MicroMessenger|TikTok|BytedanceWebview|;\s*wv\)/i.test(ua)) return;
  const android = /Android/i.test(ua);
  const ios = /iPhone|iPad|iPod/i.test(ua);
  if (!android && !ios) return;
  const target = location.href;
  const chromeHref = android
    ? `intent://${location.host}${location.pathname}${location.search}${location.hash}#Intent;scheme=https;package=com.android.chrome;S.browser_fallback_url=${encodeURIComponent(target)};end`
    : `googlechromes://${location.host}${location.pathname}${location.search}${location.hash}`;
  const bar = document.createElement("div");
  bar.className = "open-chrome-bar";
  bar.setAttribute("role", "region");
  const msg = document.createElement("span");
  msg.textContent = android
    ? "Mở bằng Google Chrome để thu âm chuẩn nhất."
    : "Mở bằng Chrome hoặc ••• → Safari để thu âm chuẩn nhất.";
  const link = document.createElement("a");
  link.className = "open-chrome-btn";
  link.href = chromeHref;
  link.textContent = "Mở bằng Chrome";
  const close = document.createElement("button");
  close.type = "button";
  close.className = "open-chrome-close";
  close.setAttribute("aria-label", "Đóng");
  close.textContent = "✕";
  close.addEventListener("click", () => bar.remove());
  bar.append(msg, link, close);
  document.body.prepend(bar);
})();
// A restored page must not reveal a previous visitor's in-memory drafts or open summary.
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
new MutationObserver(updateBar).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
if ("serviceWorker" in navigator && window.isSecureContext) {
  void navigator.serviceWorker.register("/sw.js")
    .then(() => navigator.serviceWorker.ready)
    .then(registration => registration.active?.postMessage("cache-app"))
    .catch(() => {});
}
