import { Suspense, memo, useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpenText,
  Hand,
  HeartPulse,
  Languages,
  Settings,
  TriangleAlert,
} from "lucide-react";
import type { Snapshot, Turn } from "./api";
import { useLive } from "./live";
import { BrandMark, Elapsed, ScreenBoundary, ScreenLoading, Toaster, lazyScreen, onIdle } from "./ui";
import { TRANSLATE_MODES, TranslateScreen, TranslateTools, preloadTranslateParts, type TranslateMode } from "./screens/Translate";
import { EmergencyAlert } from "./clinical/Emergency";
import { syncAlertSound, type SummaryRequest } from "./clinical/bus";
import { MascotLedges } from "./mascot/MascotLedges";
import { MascotTrack } from "./mascot/MascotTrack";

// Supporting screens are fetched on demand (each is its own chunk) and preloaded when the
// browser is idle, so the translation screen starts with less code and navigation stays instant.
const HealthScreen = lazyScreen(() => import("./screens/Health").then((m) => m.HealthScreen));
const LearnScreen = lazyScreen(() => import("./screens/Learn").then((m) => m.LearnScreen));
const SignScreen = lazyScreen(() => import("./screens/Sign").then((m) => m.SignScreen));
const SettingsScreen = lazyScreen(() => import("./screens/Settings").then((m) => m.SettingsScreen));
const SummarySheet = lazyScreen(() => import("./clinical/Summary").then((m) => m.SummarySheet));
const LiveStage = lazyScreen(() => import("./screens/LiveStage").then((m) => m.LiveStage));
const MascotGallery = lazyScreen(() => import("./mascot/Gallery").then((m) => m.MascotGallery));

// ?view=stage: this window is only the full-screen subtitles (a second, big display).
// ?mascot=gallery: MediBot's whole pose set (booth sheet, design review).
const QUERY = new URLSearchParams(window.location.search);
const PORTRAIT_KIOSK = QUERY.get("kiosk") === "portrait";
const STANDALONE_STAGE = QUERY.get("view") === "stage";
const GALLERY = QUERY.get("mascot") === "gallery";

// Weston reports a phone-sized CSS viewport at 1.7× on the 7-inch kiosk.
const COMPACT = window.matchMedia("(max-width: 700px), (max-height: 520px) and (max-width: 1000px)");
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

type Route = "dich" | "ki-hieu" | "suc-khoe" | "hoc" | "cai-dat";
/** MediBot's greeting on entering a screen. */
const DOCK_GREET: Record<string, string> = {
  "suc-khoe": "Cùng theo dõi sức khỏe nhé!",
  hoc: "Học vài câu mới nào!",
  "cai-dat": "Cài đặt ở đây nè!",
  longform: "Đoạn dài: mình dịch từng câu!",
  "ki-hieu": "Kí đi, mình xem tay bạn nè!",
};
const ROUTES: Route[] = ["dich", "ki-hieu", "suc-khoe", "hoc", "cai-dat"];
const ROUTE_NAME: Record<Route, string> = {
  dich: "Phiên dịch",
  "ki-hieu": "Giao tiếp với người Điếc",
  "suc-khoe": "Sức khỏe · Trạm Xa",
  hoc: "Học câu cơ bản",
  "cai-dat": "Cài đặt",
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
    label: "Người Điếc",
    shortLabel: "Kí hiệu",
    Icon: Hand,
    preload: SignScreen.preload,
  },
  {
    id: "suc-khoe",
    label: "Sức khỏe · Trạm Xa",
    shortLabel: "Sức khỏe",
    Icon: HeartPulse,
    preload: HealthScreen.preload,
  },
  {
    id: "hoc",
    label: "Học câu cơ bản",
    shortLabel: "Học",
    Icon: BookOpenText,
    preload: LearnScreen.preload,
  },
  {
    id: "cai-dat",
    label: "Cài đặt",
    shortLabel: "Cài đặt",
    Icon: Settings,
    preload: SettingsScreen.preload,
  },
];

function routeFromHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "");
  if (h === "he-thong") return "cai-dat"; // old link: Hệ thống is now part of Cài đặt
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
    const on = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem("mv.mode", mode);
    } catch {
      /* private window: keep in memory */
    }
  }, [mode]);

  // Fetch the other screens' code once the first screen is up (after the first snapshot, so
  // these downloads never compete with it).
  const ready = !!live.snap;
  useEffect(() => {
    if (!ready) return;
    onIdle(() => {
      void preloadTranslateParts();
      void SettingsScreen.preload();
      void HealthScreen.preload();
      void LearnScreen.preload();
      void SummarySheet.preload();
      void LiveStage.preload();
    });
  }, [ready]);

  // A running conversation always brings its mode back.
  const contActive = !!live.snap?.continuous.active;
  useEffect(() => {
    if (contActive) setMode("conversation");
  }, [contActive]);

  const go = useCallback((r: Route) => {
    window.location.hash = `/${r}`;
    setRoute(r);
  }, []);
  const showTranslate = useCallback(() => go("dich"), [go]);
  const workspace = useRef<HTMLElement>(null);
  const dockGreet = DOCK_GREET[route === "dich" ? (mode === "longform" ? "longform" : "") : route] ?? "";

  const snap = live.snap;
  syncAlertSound(snap?.alert_sound);
  // Tablet build: hide what only the laptop back end serves (styles/base.css: [data-laptop-only]).
  const platform = snap?.platform ?? "";
  useEffect(() => {
    document.documentElement.dataset.platform = platform;
  }, [platform]);

  const compactHeader = PORTRAIT_KIOSK || phone;
  // The laptop header stays put even while a screen loads, scrolls or changes size.
  const laptop = !compactHeader && platform !== "android" && !document.documentElement.dataset.display;
  const mascot = snap && !laptop && (
    <MascotLedges portrait={compactHeader} snap={snap} history={live.history} connected={live.connected} scope={workspace} greet={dockGreet} />
  );
  return (
    <div className="shell" data-laptop={laptop || undefined} data-mnav={phone ? "phone" : PORTRAIT_KIOSK ? "portrait" : "menu"}>
      <header className="mv-header">
        <div className="mv-wordmark"><BrandMark />MediVoice</div>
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
              Máy chủ cục bộ đang khởi động.
            </div>
          </div>
        ) : (
          <ScreenBoundary key={route} name={ROUTE_NAME[route]}>
            <Suspense fallback={<ScreenLoading />}>
              {route === "dich" ? (
                <TranslateScreen snap={snap} history={live.history} mode={mode} setMode={setMode} />
              ) : route === "suc-khoe" ? (
                <HealthScreen snap={snap} />
              ) : route === "hoc" ? (
                <LearnScreen snap={snap} />
              ) : route === "ki-hieu" ? (
                <SignScreen snap={snap} history={live.history} />
              ) : (
                <SettingsScreen snap={snap} />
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

/** Mounts the full-screen subtitles when asked (openStage). */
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

/** Listens for "open the visit summary" (Hội thoại → Dừng, the Tóm tắt buttons, ?summary=session
 *  for screenshots) and mounts the sheet, whose code is fetched on first use or on idle. */
const SummaryHost = memo(function SummaryHost({ history }: { history: Turn[] }) {
  const [request, setRequest] = useState<SummaryRequest | null>(null);
  useEffect(() => {
    const on = (ev: Event) => setRequest({ ...(ev as CustomEvent<SummaryRequest>).detail });
    window.addEventListener("mv-summary", on);
    let timer = 0;
    if (new URLSearchParams(window.location.search).get("summary") === "session") {
      // ?summary=session opens the sheet on load (screenshots, web/tools/capture_clinical.py).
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
