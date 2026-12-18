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
// A restored page must not reveal a previous visitor's in-memory drafts or open summary.
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
new MutationObserver(updateBar).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
if ("serviceWorker" in navigator && window.isSecureContext) {
  void navigator.serviceWorker.register("/sw.js")
    .then(() => navigator.serviceWorker.ready)
    .then(registration => registration.active?.postMessage("cache-app"))
    .catch(() => {});
}
