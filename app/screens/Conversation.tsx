import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { AudioLines, FileText, Mic, Siren, Square } from "lucide-react";
import { LANG_NAME, LANG_VI, ms, post, type Snapshot, type Turn } from "../api";
import { micLabel, mtProgressText } from "../runtime";
import { useUiLang } from "../i18n";
import { useMeter } from "../live";
import { Dots, Elapsed, SafetyLine, act, scrollToEnd, useFollowFeed } from "../ui";
import { openSummary } from "../clinical/bus";
import { EmergencyNote, isAlert } from "../clinical/Emergency";
import { SaveTurn } from "../learn/SaveTurnSlot";

const PHASE: Record<string, string> = {
  listening: "Đang nghe",
  queued: "Chờ xử lý",
  transcribing: "Đang nhận dạng",
  translating: "Đang dịch",
};

export function ConversationView({
  snap,
  history,
  onToggle,
  pairLocked,
  picker,
}: {
  snap: Snapshot;
  history: Turn[];
  onToggle: () => void;
  pairLocked: boolean;
  picker?: ReactNode;
}) {
  const en = useUiLang() === "en";
  const [draft, setDraft] = useState("");
  useEffect(() => {
    const result = snap.outcome;
    if (result?.origin === "text" && result.translated_text) {
      setDraft((current) => current.trim() === result.source_text ? "" : current);
    }
  }, [snap.outcome]);
  useEffect(() => {
    const clear = () => setDraft("");
    window.addEventListener("booth-reset", clear);
    return () => window.removeEventListener("booth-reset", clear);
  }, []);
  const active = snap.continuous.active;
  const started = snap.continuous.started_at;
  const segments = snap.continuous.segments;
  const feed = useRef<HTMLDivElement>(null);
  const { pinned, follow } = useFollowFeed(feed, 140);
  const inflight = useMemo(() => {
    // A sentence whose card is already in the feed is finished, whatever phase the
    // controller last wrote on its live segment.
    const done = new Set(history.slice(-8).map((t) => t.source_text.trim()));
    return segments.filter(
      (s) => s.phase !== "speaking" && PHASE[s.phase] && !(s.source_text && done.has(s.source_text.trim())),
    );
  }, [segments, history]);
  const batchRunning = snap.batch?.state === "running";

  // Follow the newest sentence unless the reader scrolled up to read an earlier one.
  useLayoutEffect(() => {
    const el = feed.current;
    if (el && pinned) scrollToEnd(el);
  }, [history.length, inflight.length, inflight[inflight.length - 1]?.source_text, pinned]);

  return (
    <div className="conv">
      <style>{`
        .translate .conv { overflow-y: auto; }
        .translate .conv > :not(.conv-feed) { flex-shrink: 0; }
        .translate .conv-feed { min-height: 150px; }
        .translate .conv-composer, .translate .conv-translation { display: flex; gap: 8px; padding: 8px 12px; background: var(--paper); align-items: center; }
        .translate .conv-translation { justify-content: center; color: var(--cobalt-deep); }
        .translate .conv-translation progress { width: min(25%, 128px); accent-color: var(--cobalt); }
        .translate .conv-err { overflow-wrap: anywhere; }
        .translate .conv-composer input { flex: 1; min-width: 0; font-size: 16px; }
        @media (max-width: 700px), (max-height: 520px) {
          .translate .conv-bar { padding: 6px 12px; gap: 6px; }
          .translate .conv-status { min-width: 0; flex: 0 1 auto; gap: 6px; }
          .translate .conv-actions { width: auto; gap: 6px; }
          .translate .conv-actions .btn { flex: auto; padding-inline: 9px; min-height: 40px; font-size: 13px; }
          .translate .conv-summary span, .translate .conv-composer [aria-haspopup] span { display: none; }
          .translate .conv-composer [aria-haspopup] { width: 42px; min-height: 42px; }
          .translate .conv-card { grid-template-columns: 50px minmax(0, 1fr); }
          .translate .conv-body { padding: 10px; }
          .translate .conv-intro, .translate .conv-listen { margin-top: 6px; }
          .translate .conv-feed { padding: 8px 12px; }
        }
        @media (max-width: 340px) {
          .translate .conv-bar { padding-inline: 8px; }
          .translate .conv-actions .btn { padding-inline: 6px; gap: 4px; }
        }
      `}</style>
      <div className={`conv-bar ${active ? "is-live" : ""}`}>
        <div className="conv-status">
          {active ? (
            <>
              <span className="conv-live">
                <i className="rec-dot" aria-hidden />
                {LANG_VI[snap.source_lang]}
              </span>
              <span className="conv-clock num" aria-label="Thời gian đã nghe">
                <Elapsed since={started} />
              </span>
              <span className="conv-count">{history.filter((t) => !!t.translated_text).length} câu đã dịch</span>
            </>
          ) : (
            <select className="conv-pair" aria-label={en ? "Translation pair" : "Cặp dịch"}
              value={snap.source_lang + "-" + snap.target_lang} disabled={pairLocked || snap.busy}
              onChange={e => {
                const [from, to] = e.currentTarget.value.split("-");
                const pair = "vi-" + (from === "vi" ? to : from);
                void act(() => post("/api/translate/pair", { pair, reverse: from !== "vi" }));
              }}>
              {snap.pairs.flatMap(p => {
                const other = p.id.split("-")[1];
                const languages: Record<string, string> = en
                  ? { vi: "Vietnamese", en: "English", zh: "Chinese", ko: "Korean" } : LANG_NAME;
                return [["vi", other], [other, "vi"]].map(([a, b]) => (
                  <option key={a + b} value={a + "-" + b} disabled={!p.active && !["ready", "loading"].includes(p.status)}>
                    {languages[a]} → {languages[b]}
                  </option>
                ));
              })}
            </select>
          )}
        </div>
        <div className="conv-actions" style={{ flexWrap: "wrap" }}>
          {!active && history.length > 0 && (
            <>
              <button
                className="btn btn-quiet btn-lg conv-summary"
                aria-label="Phiếu tóm tắt"
                onClick={() => openSummary({ after: 0, origin: "session" })}
                title="Tóm tắt các câu đã dịch trong phiên thành phiếu song ngữ"
              >
                <FileText size={19} aria-hidden />
                <span>Phiếu tóm tắt</span>
              </button>
            </>
          )}
          <button
            className={`btn btn-lg ${active ? "btn-stop" : "btn-rec"}`}
            onClick={onToggle}
            disabled={batchRunning || (!active && (snap.busy || snap.models.asr === "LOADING" || snap.models.asr === "UNAVAILABLE"))}
            aria-pressed={active}
            aria-keyshortcuts="F1"
          >
            {active ? <Square size={18} fill="currentColor" aria-hidden /> : <AudioLines size={20} aria-hidden />}
            {active ? "Dừng" : micLabel(snap, true)}
          </button>
        </div>
      </div>

      <div className="conv-feed" ref={feed} aria-live="polite">
        {history.length === 0 && inflight.every((s) => s.phase === "listening") ? (
          active ? (
            <ConvListening hearing={snap.recording.active} />
          ) : (
            <ConvIntro />
          )
        ) : (
          <ol className="conv-list">
            <ConvCards history={history} speakingId={snap.speaking_request_id ?? undefined} />
            {active &&
              inflight.map((s, i) => (
                <li key={`seg-${i}-${s.phase}`} className="conv-pending">
                  <span className="pending-phase">
                    {PHASE[s.phase]}
                    <Dots />
                  </span>
                  {s.source_text && <span className="pending-src">{s.source_text}</span>}
                </li>
              ))}
          </ol>
        )}
      </div>
      {snap.stage === "TRANSLATING_MT" && (
        <div className="conv-translation small">
          {snap.mt?.status === "loading" ? (
            <>
              <progress value={snap.mt.progress} max={1} aria-label={en ? "Preparing AI" : "Đang chuẩn bị AI"} />
              <span>{mtProgressText(snap.mt)}</span>
            </>
          ) : <span role="status">{en ? "Translating…" : "Đang dịch…"}</span>}
          {!active && (
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => act(() => post("/api/translate/cancel"))}>
              {en ? "Cancel" : "Hủy"}
            </button>
          )}
        </div>
      )}
      {!active && (
        <form className="conv-composer"
          onSubmit={(e) => {
            e.preventDefault();
            if (draft.trim() && !snap.busy) {
              void act(() => post("/api/translate/text", { text: draft }));
            }
          }}>
          {picker}
          <input className="input"
            autoComplete="off" spellCheck={false} placeholder={en ? "Type a sentence…" : "Nhập câu bất kỳ…"}
            aria-label={LANG_VI[snap.source_lang]} maxLength={500} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <button type="submit" className="btn btn-primary" disabled={!draft.trim() || snap.busy}>Dịch</button>
        </form>
      )}
      <p className="muted small" style={{ textAlign: "center", margin: "4px 10px 8px" }}>
        {en ? "Listens in the selected direction. Audio stays on your device. Demo only, not for medical care."
          : "Nghe theo chiều đã chọn. Không lưu hay gửi âm thanh. Bản thử, không dùng trong khám chữa bệnh."}
      </p>
      {!pinned && history.length > 0 && (
        <button className="btn btn-quiet btn-sm conv-jump" onClick={follow}>
          Xuống câu mới nhất
        </button>
      )}
    </div>
  );
}

function ConvIntro() {
  return (
    <div className="conv-intro">
      <AudioLines aria-hidden />
      <strong>Hội thoại sẽ hiện ở đây</strong>
    </div>
  );
}

/** Listening, no sentence yet: a microphone ring that follows the real input level. */
function ConvListening({ hearing }: { hearing: boolean }) {
  return (
    <div className={`conv-listen ${hearing ? "is-hearing" : ""}`}>
      <ListenOrb />
      <strong>{hearing ? "Đang nghe…" : "Sẵn sàng nghe"}</strong>
    </div>
  );
}

/** Leaf component: re-renders at meter rate without touching the screen around it. */
function ListenOrb() {
  const m = useMeter();
  const level = Math.min(1, Math.sqrt(Math.max(0, m.level)) * 2.2);
  return (
    <span className="listen-orb" style={{ "--lv": level.toFixed(3) } as CSSProperties} aria-hidden>
      <span className="listen-ring" />
      <span className="listen-core">
        <Mic size={34} />
      </span>
    </span>
  );
}

/** The finished cards. Re-rendered only when the session's turns change or the spoken card
 *  changes; each card re-renders only when its own turn does. */
const ConvCards = memo(function ConvCards({ history, speakingId }: { history: Turn[]; speakingId: number | undefined }) {
  // A card that arrives while you watch slides in. A whole session that appears at once
  // (opening the app mid-session, reconnecting) does not start hundreds of animations:
  // only turns newer than the last bulk load animate.
  const seen = useRef({ count: 0, bulkUpTo: 0 });
  const s = seen.current;
  if (history.length === 0) s.bulkUpTo = 0;
  else if (history.length - s.count > 3) s.bulkUpTo = history[history.length - 1].request_id;
  s.count = history.length;
  return (
    <>
      {history.map((t, i) => (
        <ConvCard
          key={t.request_id}
          t={t}
          n={i + 1}
          speaking={t.request_id === speakingId}
          arriving={t.request_id > s.bulkUpTo}
        />
      ))}
    </>
  );
});

const ConvCard = memo(function ConvCard({
  t,
  n,
  speaking,
  arriving,
}: {
  t: Turn;
  n: number;
  speaking: boolean;
  arriving: boolean;
}) {
  const fromVi = t.source_lang === "vi";
  const alert = isAlert(t.emergency);
  return (
    <li
      id={`turn-${t.request_id}`}
      className={`conv-card conv-${t.kind} ${fromVi ? "from-vi" : "from-en"} ${alert ? "conv-emergency" : ""} ${arriving ? "is-arriving" : ""}`}
    >
      <div className="stub" aria-hidden>
        <span className="stub-n num">{String(n).padStart(2, "0")}</span>
        <span className="stub-t">{t.time.slice(0, 5)}</span>
      </div>
      <div className="conv-body">
        <div className="conv-meta">
          <span className="lang-tag">
            {LANG_VI[t.source_lang] ?? t.source_lang} → {LANG_VI[t.target_lang] ?? t.target_lang}
          </span>
          {alert && (
            <span className="em-chip">
              <Siren size={13} aria-hidden /> CẤP CỨU · {t.emergency!.label}
            </span>
          )}
          <EmergencyNote e={t.emergency} />
          {speaking && (
            <span className="speaking">
              <span className="bars" aria-hidden>
                <i />
                <i />
                <i />
                <i />
              </span>
              Đang đọc
            </span>
          )}
          <span className="conv-ms">
            {t.total_ms !== null ? (
              <span className={t.total_ms < 2000 ? "fast" : "slow"}>{ms(t.total_ms)}</span>
            ) : t.kind === "blocked" ? (
              "không phát"
            ) : (
              `dịch ${ms(t.mt_ms)}`
            )}
          </span>
          {(t.kind === "ok" || t.kind === "advisory") && <SaveTurn requestId={t.request_id} compact />}
          {!!t.translated_text && (t.kind === "ok" || t.kind === "advisory") && (
            <button className="btn btn-quiet btn-sm" onClick={() => act(() => speaking
              ? post("/api/translate/stop_audio") : post("/api/translate/replay", { request_id: t.request_id }))}>
              {speaking ? "Dừng" : "Phát"}
            </button>
          )}
        </div>
        <p className="conv-src" lang={t.source_lang}>
          {t.source_text}
        </p>
        {t.kind === "blocked" ? (
          <div className="conv-blocked-body">
            <span className="stamp stamp-sm">ĐÃ CHẶN · KHÔNG PHÁT</span>
            <SafetyLine kind="blocked" reasons={t.reasons} />
          </div>
        ) : t.kind === "error" ? (
          <p className="conv-err">{t.error || "Không dịch được câu này."}</p>
        ) : (
          <>
            <p className="conv-tgt" lang={t.target_lang}>
              {t.translated_text}
            </p>
            {t.kind === "advisory" && <SafetyLine kind="advisory" reasons={t.reasons} />}
          </>
        )}
      </div>
    </li>
  );
});
