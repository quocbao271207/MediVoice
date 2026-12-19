// "Học câu cơ bản": the shell of the learning module. It owns the language being learned, the
// active learner's overview and the running session; every view is its own chunk, fetched when
// first opened (Hôm nay comes with the shell, the player is fetched ahead on idle).
import { Component, Suspense, lazy, memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import type { Snapshot } from "../api";
import { onIdle } from "../ui";
import { errText, lget } from "../learn/api";
import {
  Note,
  Problem,
  Skeleton,
  SkipSwitches,
  TARGETS,
  meaningLangOf,
  placeUnder,
  store,
  stored,
  storedSkip,
  usePipelineHold,
  type Foreign,
  type Lang,
  type Overview,
  type SessionRequest,
  type SkipKind,
} from "../learn/common";
import { Ctx, type LearnCtx, type ViewId } from "../learn/context";
import { Home } from "../learn/Home";
import "../learn/learn.css";

const loadPlayer = () => import("../learn/Player");
const Player = lazy(() => loadPlayer().then((m) => ({ default: m.Player })));
const PathView = lazy(() => import("../learn/PathView").then((m) => ({ default: m.PathView })));
const Vocab = lazy(() => import("../learn/Vocab").then((m) => ({ default: m.Vocab })));
const Dialogues = lazy(() => import("../learn/Dialogues").then((m) => ({ default: m.Dialogues })));
const Primer = lazy(() => import("../learn/Primer").then((m) => ({ default: m.Primer })));
const MyPhrases = lazy(() => import("../learn/MyPhrases").then((m) => ({ default: m.MyPhrases })));
const Phrasebook = lazy(() => import("../learn/Phrasebook").then((m) => ({ default: m.Phrasebook })));
const Progress = lazy(() => import("../learn/Progress").then((m) => ({ default: m.Progress })));
const People = lazy(() => import("../learn/People").then((m) => ({ default: m.People })));

const TABS: { id: ViewId; label: string }[] = [
  { id: "home", label: "Hôm nay" },
  { id: "path", label: "Lộ trình" },
  { id: "vocab", label: "Từ vựng" },
  { id: "dialogues", label: "Hội thoại" },
  { id: "sounds", label: "Phát âm" },
  { id: "my", label: "Câu của tôi" },
  { id: "book", label: "Sổ tay" },
  { id: "progress", label: "Tiến độ" },
];
const VIEW_IDS: readonly ViewId[] = [...TABS.map((t) => t.id), "people"];

function initialView(): ViewId {
  // ?learn=<view> opens a view directly (screenshots, web/tools/capture_learn_screens.py).
  const q = new URLSearchParams(window.location.search).get("learn") as ViewId | null;
  return q && VIEW_IDS.includes(q) ? q : "home";
}

/** App.tsx hands every screen the live snapshot; the learning module subscribes to the few
 *  facts it needs instead (learn/common.tsx), so a snapshot does not re-render it. */
export function LearnScreen(_props: { snap: Snapshot }) {
  const [visit, setVisit] = useState(0);
  useEffect(() => {
    const reset = () => setVisit(n => n + 1);
    window.addEventListener("booth-reset", reset);
    return () => window.removeEventListener("booth-reset", reset);
  }, []);
  return <LearnModule key={visit} />;
}

const ALLOWED_TARGETS = ["en", "vi"] as const;
const LEARN_TARGETS = TARGETS.filter((t) => t.id === "en" || t.id === "vi");

const LearnModule = memo(function LearnModule() {
  const [lang, setLang] = useState<Lang>(() => stored("mv.learn.lang", ALLOWED_TARGETS, "en"));
  const meaningLang: Foreign = "en";
  const [skip, setSkip] = useState<SkipKind[]>(storedSkip);
  const [view, setView] = useState<ViewId>(initialView);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [epoch, setEpoch] = useState(0);
  const [tick, setTick] = useState(0);
  const [run, setRun] = useState<{ req: SessionRequest; n: number } | null>(null);
  const runs = useRef(0);
  const hold = usePipelineHold();

  useEffect(() => store("mv.learn.lang", lang), [lang]);
  useEffect(() => store("mv.learn.meaning", "en"), []);
  useEffect(() => store("mv.learn.skip", JSON.stringify(skip)), [skip]);

  useEffect(() => {
    let live = true;
    lget<Overview>(`/api/learn/overview?lang=${lang}`).then(
      (o) => {
        if (!live) return;
        setOverview(o);
        setOverviewError("");
      },
      (e) => live && setOverviewError(errText(e)),
    );
    return () => {
      live = false;
    };
  }, [lang, epoch, tick]);

  // The player is the next thing a learner opens: fetch its code once the shell is up.
  useEffect(() => onIdle(() => void loadPlayer().catch(() => undefined)), []);

  const refresh = useCallback(() => setTick((n) => n + 1), []);
  const bump = useCallback(() => setEpoch((n) => n + 1), []);
  const start = useCallback((req: SessionRequest) => setRun({ req, n: (runs.current += 1) }), []);
  const go = useCallback((v: ViewId) => {
    setRun(null);
    setView(v);
  }, []);
  const exit = useCallback(() => {
    setRun(null);
    setTick((n) => n + 1);
    setEpoch((n) => n + 1); // the views re-read what the session changed
  }, []);

  const fresh = overview?.lang === lang ? overview : null;
  const ctx = useMemo<LearnCtx>(
    () => ({
      lang,
      meaningLang,
      ownLang: meaningLangOf(lang, meaningLang),
      status: overview?.status ?? null,
      langStatus: overview?.status?.[lang],
      overview: fresh,
      overviewError,
      skip,
      setSkip,
      hold,
      epoch,
      refresh,
      bump,
      start,
      go,
    }),
    [lang, meaningLang, overview, fresh, overviewError, skip, hold, epoch, refresh, bump, start, go],
  );

  if (run) {
    return (
      <Ctx.Provider value={ctx}>
        <Suspense fallback={<div className="page learn"><Skeleton rows={5} label="Đang mở buổi học…" /></div>}>
          <Player key={run.n} request={run.req} onExit={exit} />
        </Suspense>
      </Ctx.Provider>
    );
  }

  const storage = overview?.storage;
  return (
    <Ctx.Provider value={ctx}>
      <div className="page learn">
        <header className="lx-head">
          <h1 className="page-title">Học câu cơ bản</h1>
          <div className="lx-head-tools">
            <div className="lx-lang">
              <div className="segmented lx-lang-seg" role="group" aria-label="Ngôn ngữ đang học">
                {LEARN_TARGETS.map((t) => {
                  const st = overview?.status?.[t.id];
                  const preparing = !!st && !st.speak && !st.listen;
                  return (
                    <button key={t.id} type="button" aria-pressed={lang === t.id} onClick={() => setLang(t.id)}>
                      <span>{t.label}</span>
                      {t.sub ? <small>{t.sub}</small> : preparing ? <small>{st.note || "đang chuẩn bị"}</small> : null}
                    </button>
                  );
                })}
              </div>
            </div>
            <StudyMode skip={skip} setSkip={setSkip} />
          </div>
        </header>

        <nav className="lx-tabs" aria-label="Các phần của Học câu">
          {TABS.map((t) => (
            <button key={t.id} type="button" aria-current={view === t.id ? "page" : undefined} onClick={() => setView(t.id)}>
              {t.label}
              {t.id === "my" && fresh && fresh.my.total > 0 ? <span className="lx-tab-n num">{fresh.my.total}</span> : null}
            </button>
          ))}
        </nav>

        {storage?.recovered && (
          <Note tone="info">
            Tệp tiến độ cũ không đọc được ({storage.recovered.reason}) nên đã được để riêng thành «{storage.recovered.file}». Tiến độ bắt đầu
            lại; tệp cũ vẫn còn trên máy.
          </Note>
        )}
        {overview && overview.content.warnings.length > 0 && (
          <Note tone="info">Một tệp nội dung học không hợp lệ nên máy giữ bản đọc được gần nhất: {overview.content.warnings.join("; ")}</Note>
        )}

        <ViewBoundary key={`${view}:${lang}`}>
          <Suspense fallback={<Skeleton rows={6} />}>
            {view === "home" && <Home />}
            {view === "path" && <PathView />}
            {view === "vocab" && <Vocab />}
            {view === "dialogues" && <Dialogues />}
            {view === "sounds" && <Primer />}
            {view === "my" && <MyPhrases />}
            {view === "book" && <Phrasebook />}
            {view === "progress" && <Progress />}
            {view === "people" && <People />}
          </Suspense>
        </ViewBoundary>
      </div>
    </Ctx.Provider>
  );
});

/** A view whose code could not be fetched (server stopped) says so and offers to retry. */
class ViewBoundary extends Component<{ children: ReactNode }, { error: string }> {
  state = { error: "" };
  static getDerivedStateFromError(e: unknown): { error: string } {
    return { error: errText(e) };
  }
  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <Problem title="Chưa mở được phần này" message="Máy chủ cục bộ có thể đang khởi động lại. Các phần khác vẫn dùng được." onRetry={() => this.setState({ error: "" })} />
    );
  }
}

/** "Cách học lúc này": leave out speaking, listening or typing exercises (a quiet room, no
 *  loudspeaker, no keyboard for the script). Applies to sessions started from now on. */
function StudyMode({ skip, setSkip }: { skip: SkipKind[]; setSkip: (s: SkipKind[]) => void }) {
  const btn = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={btn} type="button" className="btn btn-quiet lx-mode-btn" popoverTarget="lx-study-mode">
        <SlidersHorizontal size={17} aria-hidden />
        Cách học
        {skip.length > 0 && <span className="chip chip-warn">{`bớt ${skip.length}`}</span>}
      </button>
      <div
        id="lx-study-mode"
        className="lx-pop"
        popover="auto"
        role="dialog"
        aria-label="Cách học lúc này"
        onBeforeToggle={(e) => {
          if (e.newState === "open") placeUnder(e.currentTarget, btn.current);
        }}
      >
        <h2>Cách học lúc này</h2>
        <p className="lx-pop-lede">Tắt loại bài chưa làm được ở chỗ đang ngồi. Áp dụng cho các buổi học bắt đầu từ bây giờ.</p>
        <SkipSwitches skip={skip} onChange={setSkip} />
      </div>
    </>
  );
}

