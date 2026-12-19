import { Suspense, memo, useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpenText,
  Hand,
  Languages,
  MessageSquareHeart,
  TriangleAlert,
} from "lucide-react";
import { initFeedback, openFeedback } from "./feedback.js";
import type { Snapshot, Turn } from "./api";
import { getUiLang, setUiLang } from "./i18n";
import { useLive } from "./live";
import { isFeedbackBusy } from "./runtime";
import { BrandMark, Elapsed, ScreenBoundary, ScreenLoading, Toaster, lazyScreen, onIdle } from "./ui";
import { TRANSLATE_MODES, TranslateScreen, TranslateTools, preloadTranslateParts, type TranslateMode } from "./screens/Translate";
import { EmergencyAlert } from "./clinical/Emergency";
import { syncAlertSound, type SummaryRequest } from "./clinical/bus";
import { MascotLedges } from "./mascot/MascotLedges";
import { MascotTrack } from "./mascot/MascotTrack";

const LearnScreen = lazyScreen(() => import("./screens/Learn").then((m) => m.LearnScreen));
const SignScreen = lazyScreen(() => import("./screens/Sign").then((m) => m.SignScreen));
const SummarySheet = lazyScreen(() => import("./clinical/Summary").then((m) => m.SummarySheet));
const LiveStage = lazyScreen(() => import("./screens/LiveStage").then((m) => m.LiveStage));
const MascotGallery = lazyScreen(() => import("./mascot/Gallery").then((m) => m.MascotGallery));

const QUERY = new URLSearchParams(window.location.search);
const PORTRAIT_KIOSK = QUERY.get("kiosk") === "portrait";
const STANDALONE_STAGE = QUERY.get("view") === "stage";
const GALLERY = QUERY.get("mascot") === "gallery";

// Match booth.css compact breakpoint so no viewport falls into a dead gap.
const COMPACT = window.matchMedia("(max-width: 700px), (max-height: 520px)");
function usePhoneTabs() {
  const [compact, setCompact] = useState(COMPACT.matches);
  useEffect(() => {
    const update = () => setCompact(COMPACT.matches);
    COMPACT.addEventListener("change", update);
    update();
    return () => COMPACT.removeEventListener("change", update);
  }, []);
  return compact && !PORTRAIT_KIOSK && !document.documentElement.dataset.display;
}

type Route = "dich" | "ki-hieu" | "hoc";
const DOCK_GREET: Record<string, string> = {
  hoc: "Học vài câu mới nào!",
  longform: "Đoạn dài: mình dịch từng câu!",
  "ki-hieu": "Kí đi, mình xem tay bạn nè!",
};
const ROUTES: Route[] = ["dich", "ki-hieu", "hoc"];
const ROUTE_NAME: Record<Route, string> = {
  dich: "Phiên dịch",
  "ki-hieu": "Kí hiệu VSL",
  hoc: "Học câu cơ bản",
};

const NAV_ITEMS: {
  id: Route;
  label: string;
  shortLabel: string;
  Icon: typeof Languages;
  preload?: () => Promise<unknown>;
}[] = [
  { id: "dich", label: "Phiên dịch", shortLabel: "Dịch", Icon: Languages },
  {
    id: "ki-hieu",
    label: "Kí hiệu VSL",
    shortLabel: "Kí hiệu",
    Icon: Hand,
    preload: SignScreen.preload,
  },
  {
    id: "hoc",
    label: "Học câu cơ bản",
    shortLabel: "Học",
    Icon: BookOpenText,
    preload: LearnScreen.preload,
  },
];

function routeFromHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "");
  return ROUTES.includes(h as Route) ? (h as Route) : "dich";
}

export function App() {
  if (GALLERY) {
    return (
      <Suspense fallback={<ScreenLoading />}>
        <MascotGallery />
      </Suspense>
    );
  }
  if (STANDALONE_STAGE) return <StandaloneStage />;
  return <MainApp />;
}

function StandaloneStage() {
  const live = useLive();
  return (
    <Suspense fallback={<ScreenLoading />}>
      <LiveStage snap={live.snap} history={live.history} connected={live.connected} standalone />
    </Suspense>
  );
}

function MainApp() {
  const live = useLive();
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [uiLang, setUiLangState] = useState<"vi" | "en">(() => (getUiLang() === "en" ? "en" : "vi"));
  const phone = usePhoneTabs();
  const [mode, setMode] = useState<TranslateMode>(() => {
    const q = new URLSearchParams(window.location.search).get("mode");
    if (TRANSLATE_MODES.includes(q as TranslateMode)) return q as TranslateMode;
    try {
      const saved = localStorage.getItem("mv.mode") as TranslateMode;
      return TRANSLATE_MODES.includes(saved) ? saved : "single";
    } catch {
      return "single";
    }
  });

  useEffect(() => {
    const syncRoute = () => {
      const h = window.location.hash.replace(/^#\/?/, "");
      const next = routeFromHash();
      if (h && !ROUTES.includes(h as Route)) {
        window.history.replaceState(null, "", "#/dich");
      }
      setRoute(next);
    };
    syncRoute();
    window.addEventListener("hashchange", syncRoute);
    return () => window.removeEventListener("hashchange", syncRoute);
  }, []);

  useEffect(() => {
    const observer = new MutationObserver(() => {
      setUiLangState(getUiLang() === "en" ? "en" : "vi");
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    initFeedback({
      mode: "app",
      getLang: () => (getUiLang() === "en" ? "en" : "vi"),
      isBusy: isFeedbackBusy,
    });
  }, []);

  useEffect(() => {
    try { localStorage.setItem("mv.mode", mode); } catch {}
  }, [mode]);

  const ready = !!live.snap;
  useEffect(() => {
    if (!ready) return;
    onIdle(() => {
      void preloadTranslateParts();
      void LearnScreen.preload();
      void SummarySheet.preload();
      void LiveStage.preload();
    });
  }, [ready]);

  const contActive = !!live.snap?.continuous.active;
  useEffect(() => {
    if (contActive) setMode("conversation");
  }, [contActive]);

  const go = useCallback((r: Route) => {
    window.location.hash = `/${r}`;
    setRoute(r);
  }, []);
  const showTranslate = useCallback(() => go("dich"), [go]);

  const toggleUiLang = useCallback((next: "vi" | "en") => {
    setUiLang(next);
    setUiLangState(next);
    try { localStorage.setItem("mv.uiLang", next); } catch {}
  }, []);

  const workspace = useRef<HTMLElement>(null);
  const dockGreet = DOCK_GREET[route === "dich" ? (mode === "longform" ? "longform" : "") : route] ?? "";

  const snap = live.snap;
  syncAlertSound(snap?.alert_sound);
  const platform = snap?.platform ?? "";
  useEffect(() => {
    document.documentElement.dataset.platform = platform;
  }, [platform]);

  const compactHeader = PORTRAIT_KIOSK || phone;
  const laptop = !compactHeader && platform !== "android" && !document.documentElement.dataset.display;
  const mascot = snap && !laptop && (
    <MascotLedges portrait={compactHeader} snap={snap} history={live.history} connected={live.connected} scope={workspace} greet={dockGreet} />
  );
  const homeHref = uiLang === "en" ? "/?lang=en" : "/";

  return (
    <div className="shell" data-laptop={laptop || undefined} data-mnav={phone ? "phone" : PORTRAIT_KIOSK ? "portrait" : "menu"}>
      <header className="mv-header">
        <a className="mv-wordmark" href={homeHref} aria-label={uiLang === "en" ? "Back to MediVoice home" : "Về trang đầu MediVoice"}>
          <BrandMark /><span>MediVoice</span>
        </a>
        {contActive && (
          <span className="mnav-live-pill" aria-label="Đang nghe">
            <i className="rec-dot" aria-hidden />
            <Elapsed since={snap?.continuous.started_at ?? null} />
          </span>
        )}
        {laptop && snap && (
          <MascotTrack snap={snap} history={live.history} connected={live.connected} size={52} greet={dockGreet} />
        )}
        <div className="mv-actions">
          {route === "dich" && snap && (
            <TranslateTools contActive={contActive} batchRunning={snap.batch?.state === "running"} />
          )}
          <button
            type="button"
            className="mv-fb-btn"
            translate="no"
            onClick={() => openFeedback({ reason: "header-button" })}
            aria-label={uiLang === "en" ? "Send feedback" : "Góp ý"}
          >
            <MessageSquareHeart size={15} aria-hidden />
            <span>{uiLang === "en" ? "Feedback" : "Góp ý"}</span>
          </button>
          <div className="ui-locale" role="group" translate="no" aria-label="Ngôn ngữ giao diện / UI language">
            <button type="button" aria-pressed={uiLang === "vi"} onClick={() => toggleUiLang("vi")}>VI</button>
            <button type="button" aria-pressed={uiLang === "en"} onClick={() => toggleUiLang("en")}>EN</button>
          </div>
        </div>
        {compactHeader && mascot}
      </header>
      <main className="workspace" ref={workspace}>
        {(snap?.fake || snap?.mic_replay) && (
          <div className="fake-flag" role="note">
            <TriangleAlert size={16} aria-hidden />
            <span>{snap.fake ? "CHẾ ĐỘ GIẢ LẬP" : "MICRO GIẢ LẬP"}</span>
          </div>
        )}
        <EmergencyAlert history={live.history} onShow={showTranslate} />
        {!snap ? (
          <div className="page">
            <div className="empty">
              <strong>Đang mở MediVoice Edge…</strong>
              Ứng dụng đang khởi động.
            </div>
          </div>
        ) : (
          <ScreenBoundary key={route} name={ROUTE_NAME[route]}>
            <Suspense fallback={<ScreenLoading />}>
              {route === "dich" ? (
                <TranslateScreen snap={snap} history={live.history} mode={mode} setMode={setMode} />
              ) : route === "hoc" ? (
                <LearnScreen snap={snap} />
              ) : (
                <SignScreen snap={snap} history={live.history} />
              )}
            </Suspense>
          </ScreenBoundary>
        )}
      </main>
      <PhoneTabs route={route} go={go} />
      {!compactHeader && mascot}
      <SummaryHost history={live.history} />
      <StageHost snap={snap} history={live.history} connected={live.connected} />
      <Toaster />
    </div>
  );
}

type Navigation = { route: Route; go: (route: Route) => void };

const PhoneTabs = memo(function PhoneTabs({ route, go }: Navigation) {
  return (
    <nav className="phone-tabs" aria-label="Điều hướng">
      {NAV_ITEMS.map(({ id, Icon, shortLabel, label, preload }) => (
        <button key={id} type="button" aria-current={route === id ? "page" : undefined}
          aria-label={label} onClick={() => go(id)} onPointerEnter={preload}>
          <Icon size={21} aria-hidden />
          <span>{shortLabel}</span>
        </button>
      ))}
    </nav>
  );
});

function StageHost({ snap, history, connected }: { snap: Snapshot | null; history: Turn[]; connected: boolean }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const on = () => setOpen(true);
    window.addEventListener("mv-stage", on);
    return () => window.removeEventListener("mv-stage", on);
  }, []);
  const close = useCallback(() => setOpen(false), []);
  if (!open) return null;
  return (
    <ScreenBoundary name="Phụ đề trực tiếp" quiet resetKey={open}>
      <Suspense fallback={null}>
        <LiveStage snap={snap} history={history} connected={connected} onClose={close} />
      </Suspense>
    </ScreenBoundary>
  );
}

const SummaryHost = memo(function SummaryHost({ history }: { history: Turn[] }) {
  const [request, setRequest] = useState<SummaryRequest | null>(null);
  useEffect(() => {
    const on = (ev: Event) => setRequest({ ...(ev as CustomEvent<SummaryRequest>).detail });
    window.addEventListener("mv-summary", on);
    let timer = 0;
    if (new URLSearchParams(window.location.search).get("summary") === "session") {
      timer = window.setTimeout(() => setRequest({ after: 0, origin: "session" }), 50);
    }
    return () => {
      window.removeEventListener("mv-summary", on);
      window.clearTimeout(timer);
    };
  }, []);
  if (!request) return null;
  return (
    <ScreenBoundary name="Phiếu tóm tắt" quiet resetKey={request}>
      <Suspense fallback={null}>
        <SummarySheet history={history} request={request} />
      </Suspense>
    </ScreenBoundary>
  );
});
