import { memo, useLayoutEffect, useMemo, useRef, type CSSProperties } from "react";
import { AudioLines, FileText, Mic, Siren, Square } from "lucide-react";
import { LANG_VI, ms, post, type Snapshot, type Turn } from "../api";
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
}: {
  snap: Snapshot;
  history: Turn[];
  onToggle: () => void;
  pairLocked: boolean;
}) {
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

  const lastId = history[history.length - 1]?.request_id;

  return (
    <div className="conv">
      <div className={`conv-bar ${active ? "is-live" : ""}`}>
        <div className="conv-status">
          {active ? (
            <>
              <span className="conv-live">
                <i className="rec-dot" aria-hidden />
                Đang nghe liên tục
              </span>
              <span className="conv-clock num" aria-label="Thời gian đã nghe">
                <Elapsed since={started} />
              </span>
              <span className="conv-count">{history.length} câu đã dịch</span>
            </>
          ) : (
            <select className="conv-pair" aria-label="Cặp dịch" value={snap.pair || "vi-en"} disabled={pairLocked}
              onChange={e => {
                const pair = e.currentTarget.value;
                if (pair !== snap.pair) void act(() => post("/api/translate/pair", { pair }));
              }}>
              {snap.pairs.map(p => (
                <option key={p.id} value={p.id} disabled={!p.active && !["ready", "loading"].includes(p.status)}>
                  {p.label}{p.status === "loading" ? " · đang nạp" : ""}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="conv-actions">
          {!active && history.length > 0 && (
            <>
              <button
                className="btn btn-quiet btn-lg"
                onClick={() => openSummary({ after: 0, origin: "session" })}
                title="Tóm tắt các câu đã dịch trong phiên thành phiếu song ngữ"
              >
                <FileText size={19} aria-hidden />
                Phiếu tóm tắt
              </button>
            </>
          )}
          <button
            className={`btn btn-lg ${active ? "btn-stop" : "btn-rec"}`}
            onClick={onToggle}
            disabled={batchRunning}
            aria-pressed={active}
            aria-keyshortcuts="F1"
          >
            {active ? <Square size={18} fill="currentColor" aria-hidden /> : <AudioLines size={20} aria-hidden />}
            {active ? "Dừng" : "Bắt đầu nghe"}
          </button>
        </div>
      </div>

      <div className="conv-feed" ref={feed} aria-live="polite">
        {history.length === 0 && inflight.every((s) => s.phase === "listening") ? (
          active ? (
            <ConvListening hearing={segments.some((s) => s.phase === "speaking")} />
          ) : (
            <ConvIntro />
          )
        ) : (
          <ol className="conv-list">
            <ConvCards history={history} speakingId={snap.speaking ? lastId : undefined} />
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
            {LANG_VI[t.source_lang] ?? t.source_lang} → {LANG_VI[t.target_lang] ?? t.target_lang} · dịch máy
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
          <p className="conv-err">Không dịch được câu này.</p>
        ) : (
          <>
            <p className="conv-tgt" lang={t.target_lang}>
              {t.translated_text}
            </p>
            {t.kind === "advisory" && <SafetyLine kind="advisory" reasons={t.reasons} autoPlay />}
          </>
        )}
      </div>
    </li>
  );
});
