import { Suspense, memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeftRight,
  ArrowRight,
  AudioLines,
  BookOpenText,
  Check,
  ChevronDown,
  Copy,
  FileText,
  Maximize2,
  Mic,
  Play,
  RotateCcw,
  ScrollText,
  Square,
  Volume2,
  X,
} from "lucide-react";
import { LANG_NAME, LANG_SHORT, LANG_VI, ms, post, type Outcome, type Pair, type Snapshot, type Turn } from "../api";
import { getMeter, subscribeMeter, type Meter } from "../live";
import { currentPhrases, micLabel, mtFailure, mtProgressText, preloadMT, setDraft, totalPhraseCount } from "../runtime";
import { useUiLang } from "../i18n";
import { Dots, SafetyLine, Stamp, act, lazyScreen, openStage } from "../ui";
import { openSummary, sheetOpen } from "../clinical/bus";
import { EmergencyNote, isAlert } from "../clinical/Emergency";
import { ConversationView } from "./Conversation";
import { SaveTurn } from "../learn/SaveTurnSlot";

export type TranslateMode = "single" | "conversation" | "longform";
export const TRANSLATE_MODES: TranslateMode[] = ["single", "conversation", "longform"];

const LongFormScreen = lazyScreen(() => import("./LongForm").then((m) => m.default));

export function preloadTranslateParts(): Promise<unknown> {
  return LongFormScreen.preload();
}

function LongFormPending() {
  return (
    <div className="conv-empty longform-pending" role="status">
      <Dots label="đang mở" />
      <strong>Đang mở Đoạn dài…</strong>
    </div>
  );
}

const BUSY = new Set(["RECORDING_MIC", "TRANSCRIBING_ASR", "TRANSLATING_MT"]);

function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  return tag === "TEXTAREA" || tag === "INPUT" || tag === "SELECT" || el.isContentEditable;
}

export function TranslateScreen({
  snap,
  history,
  mode,
  setMode,
}: {
  snap: Snapshot;
  history: Turn[];
  mode: TranslateMode;
  setMode: (m: TranslateMode) => void;
}) {
  const contActive = snap.continuous.active;
  const batchRunning = snap.batch?.state === "running";
  const changeMode = useCallback((next: TranslateMode) => {
    if (next !== mode) void post("/api/translate/cancel");
    setMode(next);
  }, [mode, setMode]);

  const record = useCallback(
    (action: "toggle" | "start" | "stop" = "toggle") => act(() => post("/api/translate/record", { action })),
    [],
  );
  const toggleRecord = useCallback(() => void record("toggle"), [record]);
  const translate = () => {
    if (!snap.busy) void act(() => post("/api/translate/text", { text: snap.transcript }));
  };
  const swap = useCallback(() => act(() => post("/api/translate/direction", {})), []);
  const escape = () => {
    if (snap.speaking) void act(() => post("/api/translate/stop_audio"));
    else if (BUSY.has(snap.stage) || snap.models.asr === "LOADING") void act(() => post("/api/translate/cancel"));
  };
  const toggleConversation = async () => {
    const stopping = contActive;
    const run = snap.conv_run;
    const res = await act(() => post(stopping ? "/api/conversation/stop" : "/api/conversation/start"));
    if (stopping && res && run) openSummary({ after: run.after, origin: "conversation" });
    return res;
  };

  // Keyboard: F1/Space speak, F2 swap, F3 or Ctrl+Enter translate, Esc stop/cancel, Ctrl+M mode.
  const keys = useRef<((e: KeyboardEvent) => void) | null>(null);
  useLayoutEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (sheetOpen() || document.querySelector("dialog[open]") || e.isComposing || e.repeat) return;
      const typing = isTypingTarget(e.target);
      const ctrlM = (e.key === "m" || e.key === "M") && e.ctrlKey;
      if (mode === "longform" && e.key !== "Escape" && !ctrlM) return;
      if (e.key === "F1") {
        e.preventDefault();
        if (mode === "conversation") void toggleConversation();
        else void record("toggle");
        return;
      }
      if (e.key === "F2") {
        e.preventDefault();
        if (mode !== "longform" && !contActive) void swap();
        return;
      }
      if (e.key === "F3" || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) {
        e.preventDefault();
        if (mode === "single") translate();
        return;
      }
      if (e.key === "Escape") {
        escape();
        return;
      }
      if (e.key === "F4") {
        e.preventDefault();
        openStage();
        return;
      }
      if (ctrlM) {
        e.preventDefault();
        if (!contActive) changeMode(TRANSLATE_MODES[(TRANSLATE_MODES.indexOf(mode) + 1) % TRANSLATE_MODES.length]);
        return;
      }
      if (e.code === "Space" && !typing && !(e.target instanceof HTMLButtonElement)) {
        e.preventDefault();
        if (mode === "conversation") {
          void toggleConversation();
          return;
        }
        void record("toggle");
      }
    };
    keys.current = down;
  });
  useEffect(() => {
    const down = (e: KeyboardEvent) => keys.current?.(e);
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  }, []);

  const pairLocked = contActive || batchRunning || BUSY_STAGES.has(snap.stage);

  return (
    <div className="translate">
      <style>{`
        .translate .phrase-list button { white-space: normal; overflow-wrap: anywhere; }
        .translate .phrase-list button span + span { font-weight: 400; }
        .translate .target-body .chip { align-self: flex-start; }
        .translate .mt-control { margin-right: auto; display: flex; align-items: center; gap: 6px; }
        .translate .mt-control .btn { color: var(--cobalt-deep); padding-inline: 9px; gap: 6px; }
        .translate .mt-control progress { width: clamp(45px, 10vw, 90px); accent-color: var(--cobalt); }
        .translate .mt-ready { color: var(--green); font-weight: 600; }
        .translate .mt-error, .translate .tgt-help { overflow-wrap: anywhere; }
        .translate .mt-error { color: var(--coral-deep); }
        @media (max-width: 380px) {
          .translate .tx-mode-seg button { font-size: 12px; gap: 4px; padding-inline: 3px; }
          .translate .tx-mode-seg button svg { width: 14px; }
          .translate .mic-pill { font-size: 14px; gap: 7px; }
          .translate .source-top { gap: 3px; }
          .translate .source-top .btn { padding-inline: 7px; }
        }
      `}</style>
      <TxHead
        mode={mode}
        setMode={changeMode}
        contActive={contActive}
        pairs={snap.pairs}
        pairLocked={pairLocked}
      />

      {mode === "single" ? (
        <div className="tx-body">
          <SingleLive
            snap={snap}
            history={history}
            onRecord={toggleRecord}
            onTranslate={translate}
            onSwap={swap}
            pairLocked={pairLocked}
            disabled={batchRunning}
          />
        </div>
      ) : mode === "conversation" ? (
        <ConversationView pairLocked={pairLocked} snap={snap} history={history} onToggle={toggleConversation}
          picker={<PhraseBrowser snap={snap} />} />
      ) : (
        <div className="longform-slot">
          <Suspense fallback={<LongFormPending />}>
            <LongFormScreen snap={snap} />
          </Suspense>
        </div>
      )}
    </div>
  );
}

const BUSY_STAGES = BUSY;

/** Compact pair selector shown in header only for Đoạn dài (Từng câu embeds it in LangBar). */
const PairPick = memo(function PairPick({ pairs, locked }: { pairs: Pair[]; locked: boolean }) {
  const loading = pairs.find((p) => p.active && p.status === "loading");
  const short = (label: string) => label.split(/⇄|↔/)[1]?.trim() || label;
  return (
    <div className="pair-pick">
      <span className="pair-pick-vi" aria-hidden>
        Việt ⇄
      </span>
      <div className="segmented segmented-sm" role="radiogroup" aria-label="Cặp ngôn ngữ (với tiếng Việt)">
        {pairs.map((p) => (
          <button
            key={p.id}
            role="radio"
            aria-checked={p.active}
            aria-pressed={p.active}
            aria-label={p.label}
            title={locked && !p.active ? "Dừng lượt đang chạy rồi mới đổi cặp được" : p.status === "preparing" ? p.note || "Đang chuẩn bị" : p.label}
            disabled={!p.active && (locked || (p.status !== "ready" && p.status !== "loading"))}
            onClick={() => {
              if (!p.active) void act(() => post("/api/translate/pair", { pair: p.id }));
            }}
          >
            {short(p.label)}
          </button>
        ))}
      </div>
      {loading && <span className="chip chip-info">đang nạp</span>}
    </div>
  );
});

export const TranslateTools = memo(function TranslateTools({ contActive, batchRunning }: {
  contActive: boolean;
  batchRunning: boolean;
}) {
  return (
    <div className="tx-tools">
      <button
        className="btn btn-soft btn-sm"
        onClick={openStage}
        aria-keyshortcuts="F4"
        aria-label="Toàn màn hình"
        title="Phụ đề toàn màn hình"
      >
        <Maximize2 size={16} aria-hidden />
        <span className="btn-label">Toàn màn hình</span>
      </button>
      <button
        className="btn btn-ghost btn-sm"
        onClick={() => act(() => post("/api/session/reset"))}
        disabled={batchRunning || contActive}
        aria-label="Phiên mới"
        title="Phiên mới"
      >
        <RotateCcw size={16} aria-hidden />
        <span className="btn-label">Phiên mới</span>
      </button>
    </div>
  );
});

const TxHead = memo(function TxHead({
  mode,
  setMode,
  contActive,
  pairs,
  pairLocked,
}: {
  mode: TranslateMode;
  setMode: (m: TranslateMode) => void;
  contActive: boolean;
  pairs: Pair[];
  pairLocked: boolean;
}) {
  return (
    <header className="tx-head">
      <div className="tx-mode-row">
        <div className="segmented tx-mode-seg" role="group" aria-label="Cách dịch">
          <button
            aria-pressed={mode === "single"}
            disabled={contActive}
            onClick={() => setMode("single")}
            aria-keyshortcuts="Control+M"
          >
            <Mic size={17} aria-hidden />
            Từng câu
          </button>
          <button aria-pressed={mode === "conversation"} onClick={() => setMode("conversation")} aria-keyshortcuts="Control+M">
            <AudioLines size={17} aria-hidden />
            Hội thoại
          </button>
          <button
            aria-pressed={mode === "longform"}
            disabled={contActive}
            onClick={() => setMode("longform")}
            aria-keyshortcuts="Control+M"
          >
            <ScrollText size={17} aria-hidden />
            Đoạn dài
          </button>
        </div>

        {mode === "longform" && pairs.length > 1 && <PairPick pairs={pairs} locked={pairLocked} />}
      </div>
    </header>
  );
});

/** Unified single-line language bar: [ Source ] ⇄ [ Target ].
 *  Whichever side is the non-Vietnamese language lets the user switch between installed pairs. */
function LangBar({
  snap,
  locked,
  onSwap,
}: {
  snap: Snapshot;
  locked: boolean;
  onSwap: () => void;
}) {
  const [swapped, setSwapped] = useState(false);
  const src = snap.source_lang;
  const tgt = snap.target_lang;
  const activePair = snap.pair || "vi-en";
  const loading = snap.pairs.find((p) => p.active && p.status === "loading");
  const usablePairs = snap.pairs.filter((p) => p.active || p.status === "ready" || p.status === "loading");

  const changePair = (pairId: string) => {
    if (pairId !== activePair) void act(() => post("/api/translate/pair", { pair: pairId }));
  };

  const renderSlot = (lang: string, roleLabel: string) => {
    const label = LANG_VI[lang] ?? LANG_NAME[lang] ?? lang;
    if (lang === "vi" || usablePairs.length <= 1) {
      return <span className="lang-slot-fixed">{label}</span>;
    }
    return (
      <div className="lang-select-wrap">
        <span className="lang-select-face" aria-hidden>
          <span>{label}</span>
          <ChevronDown size={15} />
        </span>
        <select
          className="lang-slot-select"
          value={activePair}
          disabled={locked}
          aria-label={roleLabel}
          onChange={(e) => changePair(e.target.value)}
        >
          {usablePairs.map((p) => {
            const code = p.id.split("-")[1] ?? p.id;
            return (
              <option key={p.id} value={p.id}>
                {LANG_VI[code] ?? LANG_NAME[code] ?? p.label}
              </option>
            );
          })}
        </select>
      </div>
    );
  };

  return (
    <div className="lang-bar-wrap">
      <div className="lang-bar" role="group" aria-label="Ngôn ngữ và chiều dịch">
        <div className="lang-slot">{renderSlot(src, "Ngôn ngữ nguồn")}</div>
        <button
          type="button"
          className={`lang-swap${swapped ? " is-flipped" : ""}`}
          disabled={locked}
          onClick={() => {
            setSwapped((s) => !s);
            onSwap();
          }}
          aria-label="Đổi chiều dịch"
          aria-keyshortcuts="F2"
          title="Đổi chiều dịch (F2)"
        >
          <ArrowLeftRight size={18} aria-hidden />
        </button>
        <div className="lang-slot">{renderSlot(tgt, "Ngôn ngữ đích")}</div>
      </div>
      {loading && <span className="chip chip-info">đang nạp</span>}
      {snap.mismatch_warning && <span className="chip chip-warn">{snap.mismatch_warning}</span>}
    </div>
  );
}

function searchable(value: string) {
  return value.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").replaceAll("đ", "d").trim();
}

function PhraseBrowser({ snap }: { snap: Snapshot }) {
  const en = useUiLang() === "en";
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const totalCount = useMemo(() => totalPhraseCount(), []);
  const popular = useMemo(() => currentPhrases(snap.source_lang, snap.target_lang, false), [snap.source_lang, snap.target_lang]);
  const allItems = useMemo(() => currentPhrases(snap.source_lang, snap.target_lang, true), [snap.source_lang, snap.target_lang]);
  const term = searchable(query);
  const pool = term || showAll ? allItems : popular;
  const matches = open ? pool.filter((p) => searchable(p.source + " " + p.target).includes(term)) : [];
  const title = en ? "Examples" : "Câu mẫu";
  useEffect(() => {
    const close = () => dialog.current?.close();
    window.addEventListener("booth-reset", close);
    return () => window.removeEventListener("booth-reset", close);
  }, []);
  return (
    <>
      <button type="button" className="btn btn-quiet btn-sm" aria-haspopup="dialog" aria-label={`${title} (${popular.length})`}
        disabled={snap.busy || snap.continuous.active}
        onClick={() => {
          if (snap.speaking) void post("/api/translate/stop_audio");
          setOpen(true);
          dialog.current?.showModal();
        }}>
        <BookOpenText size={16} aria-hidden /><span>{title} ({popular.length})</span>
      </button>
      <dialog ref={dialog} aria-label={title} onClose={() => { setOpen(false); setQuery(""); setShowAll(false); }}
        style={{ width: "min(94vw, 550px)", maxWidth: "96vw", padding: 16, border: "1px solid var(--line)",
          borderRadius: "var(--radius-l)", color: "var(--ink)", background: "var(--paper)", margin: "auto" }}>
        <div className="source-top">
          <strong>{title} · {matches.length}</strong>
          <button type="button" className="btn btn-ghost" aria-label={en ? "Close" : "Đóng"}
            onClick={() => dialog.current?.close()}><X size={20} /></button>
        </div>
        <p className="muted small" style={{ marginBlock: 8 }}>
          {en ? `Tap an example to translate it. Search across all ${totalCount} medical phrases.`
            : `Chạm để dịch câu mẫu. Ô tìm kiếm tra cứu toàn bộ ${totalCount} cụm từ y tế.`}
        </p>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} autoComplete="off"
          spellCheck={false} placeholder={en ? "Search in Vietnamese or English" : "Tìm bằng tiếng Việt hoặc tiếng Anh"}
          aria-label={en ? "Search phrases" : "Tìm câu mẫu"} className="input" style={{ width: "100%", fontSize: 16 }} />
        <div className="phrase-list" style={{ overflowY: "auto", maxHeight: "55dvh", overscrollBehavior: "contain", marginTop: 10 }}>
          {matches.map(({ source, target }) => (
            <button key={source + target} type="button" className="btn btn-ghost"
              style={{ width: "100%", padding: "12px 8px", flexDirection: "column", alignItems: "stretch",
                textAlign: "left", gap: 5, whiteSpace: "normal", borderBottom: "1px solid var(--line)" }}
              onClick={() => {
                dialog.current?.close();
                void act(() => post("/api/translate/text", { text: source }));
              }}>
              <span lang={snap.source_lang}>{source}</span>
              <span className="muted" lang={snap.target_lang}>{target}</span>
            </button>
          ))}
          {open && !matches.length && <p role="status">{en ? "No matches." : "Không tìm thấy câu phù hợp."}</p>}
        </div>
        {!term && allItems.length > popular.length && (
          <button
            type="button"
            className="btn btn-soft btn-sm"
            style={{ width: "100%", marginTop: 10 }}
            onClick={() => setShowAll((v) => !v)}
          >
            {showAll
              ? (en ? `Show top ${popular.length}` : `Thu gọn (${popular.length} câu phổ biến)`)
              : (en ? `Show all (${allItems.length})` : `Xem tất cả (${allItems.length} câu)`)}
          </button>
        )}
      </dialog>
    </>
  );
}

function ModelControl({ snap }: { snap: Snapshot }) {
  const en = useUiLang() === "en";
  const model = snap.mt;
  if (!model) return null;
  const direction = LANG_SHORT[snap.source_lang] + " → " + LANG_SHORT[snap.target_lang];
  const retry = en ? "Retry AI" : "Thử lại AI";
  const downloadLabel = en ? `Download AI (~${model.sizeMB} MB)` : `Tải AI (~${model.sizeMB} MB)`;
  return (
    <div className="mt-control small" key={direction}>
      {model.status === "loading" ? (
        <>
          <progress aria-label={mtProgressText(model)} value={model.progress} max={1} />
          <span>{mtProgressText(model)}</span>
        </>
      ) : model.status === "ready" ? (
        <span className="mt-ready">{en ? "AI ready" : "AI sẵn sàng"}</span>
      ) : model.status === "idle" ? (
        <button type="button" className="btn btn-quiet btn-sm" title={downloadLabel} aria-label={downloadLabel}
          disabled={snap.busy} onClick={() => void act(preloadMT)}>
          {downloadLabel}
        </button>
      ) : (
        <button type="button" className="btn btn-quiet btn-sm" title={retry + " · " + direction} aria-label={retry + " · " + direction}
          disabled={snap.busy} onClick={() => void act(preloadMT)}>
          <RotateCcw size={14} aria-hidden />
          {retry}
        </button>
      )}
    </div>
  );
}

function SingleLive({
  snap,
  history,
  onRecord,
  onTranslate,
  onSwap,
  pairLocked,
  disabled,
}: {
  snap: Snapshot;
  history: Turn[];
  onRecord: () => void;
  onTranslate: () => void;
  onSwap: () => void;
  pairLocked: boolean;
  disabled: boolean;
}) {
  const draft = snap.transcript;
  const en = useUiLang() === "en";
  const o = snap.outcome;
  const stage = snap.stage;
  const recording = stage === "RECORDING_MIC";
  const working = stage === "TRANSCRIBING_ASR" || stage === "TRANSLATING_MT";
  const text = draft.trim();
  const translated = !!o && o.is_current && o.kind !== "error" && o.source_text.trim() === text;
  const pendingText = text.length > 0 && !translated && !working && !recording;
  const src = snap.source_lang;

  return (
    <div className="single">
      <section className="turn" aria-label="Lượt dịch hiện tại">
        <LangBar snap={snap} locked={pairLocked || recording || working} onSwap={onSwap} />

        <div className="tx-cards">
          <div className={`source-card${recording ? " is-listening" : ""}`}>
            <div className="source-top">
              <label className="field-label" htmlFor="src-text">
                {LANG_VI[src]}
              </label>
              <div className="source-top-actions">
                {draft.length > 0 && !recording && !working && (
                  <button
                    type="button"
                    className="source-clear"
                    onClick={() => setDraft("")}
                    aria-label="Xóa nội dung"
                    title="Xóa"
                  >
                    <X size={16} aria-hidden />
                  </button>
                )}
                <PhraseBrowser snap={snap} />
              </div>
            </div>
            <textarea
              id="src-text"
              className="source-input"
              value={draft}
              placeholder={recording ? "Đang nghe…" : en ? "Type any sentence or tap the mic…" : "Nhập câu bất kỳ hoặc bấm micro…"}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  onTranslate();
                }
              }}
              rows={2}
              maxLength={500}
              disabled={disabled || recording}
              autoComplete="off"
              spellCheck={false}
              enterKeyHint="send"
            />
            <div className="source-foot">
              <ModelControl snap={snap} />
              {snap.asr_confidence !== null && translated && (
                <span className={`chip ${snap.asr_confidence < 0.72 ? "chip-warn" : ""}`}>
                  {Math.round(snap.asr_confidence * 100)}%
                </span>
              )}
              {pendingText && (
                <button
                  className="btn btn-primary btn-sm tx-send-btn"
                  onClick={onTranslate}
                  disabled={!text || working || recording || disabled}
                  aria-keyshortcuts="Enter F3"
                >
                  Dịch
                  <ArrowRight size={15} aria-hidden />
                </button>
              )}
            </div>
            {snap.mt?.status === "error" && o?.kind !== "error" && (
              <p role="alert" className="mt-error small">{mtFailure(snap.mt)}</p>
            )}
          </div>

          <TranslationCard
            outcome={!recording && o && o.source_text.trim() === text ? o : null}
            stage={stage}
            targetLang={snap.target_lang}
            speaking={snap.speaking}
            fake={snap.fake}
            working={working}
            recording={recording}
          />
        </div>

        <RecordDock
          recording={recording}
          busy={working || snap.models.asr === "LOADING"}
          maxS={snap.recording.max_s}
          label={micLabel(snap)}
          onRecord={(working || snap.models.asr === "LOADING") ? () => void post("/api/translate/cancel") : onRecord}
          quiet={pendingText}
          disabled={disabled || (!working && snap.models.asr === "UNAVAILABLE")}
        />
        <p className="muted small tx-disclaimer" style={{ textAlign: "center", margin: "4px 8px 0" }}>
          {en ? "Limited demo for exhibition only — not for clinical use."
            : "Bản thử trưng bày · Không thay thế phiên dịch viên y tế hay chẩn đoán lâm sàng."}
        </p>
      </section>

      <SessionAside history={history} />
    </div>
  );
}

/** The session's turns, newest first (the 80 latest). */
const SessionAside = memo(function SessionAside({ history }: { history: Turn[] }) {
  return (
    <aside className="session" aria-label="Các lượt trong phiên">
      <div className="session-head">
        <h2>Các lượt</h2>
        <span className="chip">{history.length}</span>
        <button
          className="btn btn-quiet btn-sm session-summary"
          onClick={() => openSummary({ after: 0, origin: "session" })}
          disabled={history.length === 0}
          title="Phiếu tóm tắt buổi khám"
          aria-label="Phiếu tóm tắt buổi khám"
        >
          <FileText size={15} aria-hidden />
          Tóm tắt
        </button>
      </div>
      {history.length === 0 ? (
        <div className="empty session-empty">Chưa có lượt nào</div>
      ) : (
        <ol className="session-list">
          {history
            .slice(-80)
            .reverse()
            .map((t) => (
              <MiniTurn key={t.request_id} t={t} />
            ))}
        </ol>
      )}
    </aside>
  );
});

const MiniTurn = memo(function MiniTurn({ t }: { t: Turn }) {
  return (
    <li id={`mini-${t.request_id}`} className={`mini mini-${t.kind} ${isAlert(t.emergency) ? "mini-emergency" : ""}`}>
      <div className="mini-meta">
        <span className="mini-dir">
          {t.source_lang.toUpperCase()} → {t.target_lang.toUpperCase()}
        </span>
        <span>{t.time}</span>
        {isAlert(t.emergency) && <span className="em-chip">CẤP CỨU</span>}
        {t.total_ms !== null ? (
          <span className={`mini-ms ${t.total_ms < 2000 ? "fast" : "slow"}`}>{ms(t.total_ms)}</span>
        ) : (
          <span className="mini-ms">{ms(t.mt_ms)}</span>
        )}
      </div>
      <p className="mini-src">{t.source_text}</p>
      {t.kind === "blocked" ? <p className="mini-blocked">ĐÃ CHẶN · KHÔNG PHÁT</p> :
        <p className="mini-tgt">{t.kind === "error" ? "Không dịch được câu này." : t.translated_text}</p>}
    </li>
  );
});

const TranslationCard = memo(function TranslationCard({
  outcome: o,
  stage,
  targetLang: tgt,
  speaking: playing,
  fake,
  working,
  recording,
}: {
  stage: string;
  targetLang: string;
  speaking: boolean;
  fake: boolean;
  outcome: Outcome | null;
  working: boolean;
  recording: boolean;
}) {
  const en = useUiLang() === "en";
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(copyTimer.current), []);
  const handleCopy = async () => {
    if (!o?.translated_text) return;
    try {
      await navigator.clipboard.writeText(o.translated_text);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = o.translated_text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); } catch {}
      ta.remove();
    }
    setCopied(true);
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied(false), 1800);
  };
  const hasSafetyMismatch = !!o?.codes?.includes("SAFETY_MISMATCH");

  let body: React.ReactNode;
  if (working) {
    body = (
      <div className="tgt-working">
        <span className="tgt-phase">
          {stage === "TRANSCRIBING_ASR" ? "Đang nhận dạng" : "Đang dịch"}
          <Dots />
        </span>
        <div className="skeleton" />
        <div className="skeleton short" />
      </div>
    );
  } else if (!o) {
    body = <p className="tgt-placeholder">{recording ? "Đang nghe…" : "Bản dịch hiện ở đây"}</p>;
  } else if (o.kind === "blocked") {
    body = (
      <>
        <Stamp>ĐÃ CHẶN · KHÔNG PHÁT</Stamp>
        <SafetyLine kind="blocked" reasons={o.reasons} />
      </>
    );
  } else if (o.kind === "error") {
    body = (
      <>
        <Stamp>LỖI DỊCH</Stamp>
        <p className="tgt-help" role="alert">{o.error}</p>
      </>
    );
  } else {
    body = (
      <>
        <p className="tgt-text" lang={tgt}>
          {o.translated_text}
        </p>
        {o.engine === "phrase" && !hasSafetyMismatch ? (
          <span className="chip chip-info">{en ? "Phrasebook" : "Kho câu mẫu"}</span>
        ) : hasSafetyMismatch ? (
          <div className="safety safety-danger" role="alert">
            <span>
              <strong>{en ? "Safety check warning:" : "Cảnh báo an toàn:"}</strong>{" "}
              {o.reasons.join(" · ")}
            </span>
          </div>
        ) : (
          <SafetyLine kind="advisory" reasons={o.reasons} />
        )}
        <EmergencyNote e={o.emergency} />
      </>
    );
  }

  const canPlay = !!o && (o.kind === "ok" || o.kind === "advisory") && o.is_current && !working;
  return (
    <div className={`target-card ${hasSafetyMismatch && !working ? "is-safety-danger" : ""} ${o?.kind === "advisory" && !working ? "is-advisory" : ""} ${o?.kind === "blocked" && !working ? "is-blocked" : ""}`}>
      <div className="target-top">
        <span className="field-label">{LANG_VI[tgt]}</span>
        {canPlay && (
          <div className="target-actions">
            <span className="copy-wrap">
              <button
                type="button"
                className={`btn btn-ghost btn-sm copy-btn${copied ? " is-copied" : ""}`}
                onClick={() => void handleCopy()}
                aria-label={en ? "Copy translation" : "Sao chép bản dịch"}
                title={en ? "Copy" : "Sao chép"}
              >
                {copied ? <Check size={15} aria-hidden /> : <Copy size={15} aria-hidden />}
                <span>{copied ? (en ? "Copied" : "Đã chép") : (en ? "Copy" : "Chép")}</span>
              </button>
              <span className="copy-tip" role="status" aria-live="polite">
                {copied ? (en ? "Copied\u00A0" : "Đã sao chép\u00A0") : ""}
              </span>
            </span>
            <SaveTurn key={o!.request_id} requestId={o!.request_id} />
            {playing ? (
              <>
                <span className="speaking">
                  <span className="bars" aria-hidden>
                    <i />
                    <i />
                    <i />
                    <i />
                  </span>
                  Đang đọc
                </span>
                <button
                  className="btn btn-quiet btn-sm"
                  onClick={() => act(() => post("/api/translate/stop_audio"))}
                  aria-keyshortcuts="Escape"
                >
                  <Square size={13} fill="currentColor" aria-hidden /> Dừng
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="btn btn-quiet btn-sm"
                  title={en ? "Play at 0.75× speed" : "Đọc chậm 0.75×"}
                  onClick={() => act(() => post("/api/translate/replay", { slow: true }))}
                >
                  {en ? "0.75×" : "Chậm"}
                </button>
                {o!.needs_confirm ? (
                  <button className="btn btn-primary btn-sm" onClick={() => act(() => post("/api/translate/confirm"))}>
                    <Volume2 size={16} aria-hidden /> Phát
                  </button>
                ) : (
                  <button className="btn btn-quiet btn-sm" onClick={() => act(() => post("/api/translate/replay"))}>
                    <Play size={15} aria-hidden /> Phát lại
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>
      <div className="target-body">{body}</div>
      {o && !working && <LatencyStrip o={o} simulated={fake} />}
    </div>
  );
});

export function LatencyStrip({ o, simulated }: { o: Pick<Outcome, "asr_ms" | "mt_ms" | "tts_first_ms" | "total_ms" | "kind">; simulated: boolean }) {
  const total = o.total_ms;
  return (
    <dl className="latency" aria-label={simulated ? "Thời gian giả lập" : "Thời gian đo được"}>
      <div>
        <dt>Nhận dạng</dt>
        <dd>{o.asr_ms ? ms(o.asr_ms) : "gõ tay"}</dd>
      </div>
      <div>
        <dt>Dịch</dt>
        <dd>{ms(o.mt_ms)}</dd>
      </div>
      <div>
        <dt>Âm thanh đầu</dt>
        <dd>{o.kind === "blocked" ? "không phát" : ms(o.tts_first_ms)}</dd>
      </div>
      <div className="latency-total">
        <dt>Tổng</dt>
        <dd className={total === null ? "" : total < 2000 ? "fast" : "slow"}>
          {ms(total)}
        </dd>
      </div>
      {simulated && <span className="latency-note">giả lập</span>}
    </dl>
  );
}

/** Integrated centered voice dock: pill-shaped on idle, expands live timer & waveform ring while recording. */
const RecordDock = memo(function RecordDock({
  label,
  recording,
  busy,
  maxS,
  onRecord,
  quiet,
  disabled,
}: {
  label: string;
  recording: boolean;
  busy: boolean;
  maxS: number;
  onRecord: () => void;
  quiet: boolean;
  disabled: boolean;
}) {
  const button = useRef<HTMLButtonElement>(null);
  const elapsed = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const paint = (m: Meter) => {
      button.current?.style.setProperty("--lvl", Math.min(1, m.level * 4).toFixed(3));
      if (elapsed.current) elapsed.current.textContent = `${m.elapsed_s.toFixed(1).replace(".", ",")} s`;
    };
    paint(getMeter());
    return subscribeMeter(paint);
  }, [recording]);
  return (
    <div className="mic-dock">
      <button
        ref={button}
        type="button"
        className={`mic-pill${recording ? " is-live" : ""}${quiet && !recording ? " is-quiet" : ""}`}
        onClick={onRecord}
        disabled={disabled}
        aria-pressed={recording}
        aria-keyshortcuts="F1 Space"
      >
        <span className="mic-pill-orb" aria-hidden>
          <span className="rec-ring" />
          {recording ? <Square size={20} fill="currentColor" /> : <Mic size={24} />}
        </span>
        <span className="mic-pill-label">
          {recording ? (
            <span className="num">
              <span ref={elapsed} /> / {Math.round(maxS)} s · Hủy
            </span>
          ) : busy ? (
            "Hủy"
          ) : (
            label
          )}
        </span>
      </button>
    </div>
  );
});
