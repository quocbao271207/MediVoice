import { registerPhrasebook } from "./engine.js";
import { mountWebviewBanner } from "./webview-banner.js";
import book from "./learn/content/phrasebook.json";
import { setUiLang, getUiLang } from "./i18n";

registerPhrasebook(book.phrases.map(({ vi, en }) => ({ vi, en })));

const LANG_KEY = "mv.uiLang";
const paramLang = new URLSearchParams(location.search).get("lang");
let savedLang: string | null = null;
try { savedLang = localStorage.getItem(LANG_KEY); } catch {}
const initialLang = paramLang === "en" || paramLang === "vi"
  ? paramLang
  : savedLang === "en" || savedLang === "vi"
    ? savedLang
    : getUiLang() === "en" ? "en" : "vi";
setUiLang(initialLang);

const labels = {
  vi: ["‹ Trang đầu", "Bản thử Việt ⇄ Anh · Không dùng khám bệnh", "Demo 2 phút"],
  en: ["‹ Home", "VI ⇄ EN demo · Not for clinical use", "Demo 2 min"],
};

const banner = mountWebviewBanner({
  getLang: () => (getUiLang() === "en" ? "en" : "vi"),
});

function updateBar() {
  const lang = getUiLang() === "en" ? "en" : "vi";
  try { localStorage.setItem(LANG_KEY, lang); } catch {}
  const prefix = lang === "en" ? "/?lang=en" : "/";
  document.querySelectorAll<HTMLElement>(".booth-return > *").forEach((el, i) => {
    el.textContent = labels[lang][i];
    if (el instanceof HTMLAnchorElement) el.href = prefix + (i === 2 ? "#demo" : "");
  });
  banner?.updateLang(lang);
}
updateBar();

// A restored page must not reveal a previous visitor's in-memory drafts or open summary.
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
new MutationObserver(updateBar).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

if ("serviceWorker" in navigator && window.isSecureContext) {
  void navigator.serviceWorker.register("/sw.js")
    .then(() => navigator.serviceWorker.ready)
    .then(registration => registration.active?.postMessage("cache-app"))
    .catch(() => {});
}
