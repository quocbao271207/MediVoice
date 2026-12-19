import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  AudioLines,
  Copy,
  Download,
  Trash2,
  Siren,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { LANG_NAME, LANG_VI, clock, ms, post, type Snapshot } from "../api";
import { Dots, SafetyLine, act, scrollToEnd, toast, useFollowFeed } from "../ui";
import { EmergencyNote, isAlert } from "../clinical/Emergency";
import { secs, useLongForm, type LFSentence, type LFState } from "../longform/api";
import { longFormText } from "../longformLocal";
import { useUiLang } from "../i18n";
import "../longform/longform.css";

type Props = { snap: Snapshot };
function useCopy() {
  const ui = useUiLang();
  return (vi: string, en: string) => ui === "vi" ? vi : en;
}

export default function LongFormScreen({ snap }: Props) {
  const copy = useCopy();
  const pair = snap.pair || "vi-en";
  const lf = useLongForm(pair);
  const [source, setLang] = useState(snap.source_lang);
  const lang = pair.split("-").includes(source) ? source : snap.source_lang;
  const feed = useRef<HTMLDivElement>(null);
  const { pinned, follow } = useFollowFeed(feed, 160);
  const [busy, setBusy] = useState(false);

  const active = !!lf?.active;
  const sentences = lf.sentences;
  const finals = useMemo(() => sentences.filter((s) => s.status === "final").length, [sentences]);
  const target = pair.split("-").find((l) => l !== lang) ?? "en";
  const shownLang = active || sentences.length ? lf?.lang ?? lang : lang;
  const shownTarget = active || sentences.length ? lf?.target ?? target : target;
  const otherBusy = !active && (snap.busy || snap.continuous.active || snap.batch?.state === "running" || (!!snap.guard && snap.guard !== "đoạn dài"));

  const start = async () => {
    setBusy(true);
    await act(() => post("/api/longform/start", { lang }));
    setBusy(false);
  };
  const stop = () => act(() => post("/api/longform/stop"));
  const toggle = () => (active || lf?.phase === "loading" ? void stop() : void start());

  // F1 = start / stop (this screen owns F1 in Đoạn dài); Esc also stops reading aloud.
  // One window listener for the screen's life; it calls the handler of the latest render.
  const onKey = useRef<(e: KeyboardEvent) => void>(undefined);
  useLayoutEffect(() => {
    onKey.current = (e: KeyboardEvent) => {
      if (e.key === "F1") {
        e.preventDefault();
        if (!otherBusy && !busy && lf?.phase !== "finishing") toggle();
      } else if (e.key === "Escape" && lf?.reading.active) {
        void post("/api/longform/stop_audio");
      }
    };
  });
  useEffect(() => {
    const on = (e: KeyboardEvent) => onKey.current?.(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  // Follow the newest sentence unless the reader scrolled up.
  useLayoutEffect(() => {
    const el = feed.current;
    if (el && pinned) scrollToEnd(el);
  }, [sentences.length, lf?.tail, pinned, sentences[sentences.length - 1]?.translation]);

  const paragraphs = useMemo(() => {
    const out: LFSentence[][] = [];
    for (const s of sentences) {
      if (!out.length || out[out.length - 1][0].paragraph !== s.paragraph) out.push([]);
      out[out.length - 1].push(s);
    }
    return out;
  }, [sentences]);

  const alerts = useMemo(() => sentences.filter((s) => isAlert(s.emergency)), [sentences]);
  const langs = pair.split("-");
  const readingId = lf?.reading.active ? lf.reading.sentence_id : null;

  return (
    <div className="lf">
      <div className={`conv-bar lf-bar ${active ? "is-live" : ""}`}>
        <div className="conv-status">
          {active ? (
            <LiveStatus lf={lf!} />
          ) : (
            <div className="lf-idle">
              <div className="segmented segmented-sm" role="radiogroup" aria-label="Người nói dùng tiếng">
                {langs.map((l) => (
                  <button
                    key={l}
                    role="radio"
                    aria-checked={lang === l}
                    aria-pressed={lang === l}
                    onClick={() => setLang(l)}
                  >
                    {copy(`Nói tiếng ${LANG_NAME[l] ?? l}`, `Speak ${l === "vi" ? "Vietnamese" : "English"}`)}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
        <div className="conv-actions">
          <button
            className={`btn btn-lg ${(active || lf?.phase === "loading") ? "btn-stop" : "btn-rec"}`}
            onClick={toggle}
            disabled={(otherBusy && !active) || busy || lf?.phase === "finishing"}
            aria-pressed={active}
            aria-keyshortcuts="F1"
          >
            {(active || lf?.phase === "loading") ? <Square size={18} fill="currentColor" aria-hidden /> : <AudioLines size={20} aria-hidden />}
            {active ? (lf?.source === "file" ? "Dừng file" : "Dừng") : lf?.phase === "loading" ? "Hủy" : "Bắt đầu nghe"}
          </button>
        </div>
      </div>

      {otherBusy && !active && (
        <div className="lf-note" role="status">
          Đang bận với chế độ khác (hội thoại, loạt file hoặc luyện nói). Dừng nó trước khi nghe đoạn dài.
        </div>
      )}
      {lf?.warning && (
        <div className="lf-note lf-note-warn" role="status">
          {lf.warning}
        </div>
      )}
      {lf?.error && (
        <div className="lf-note lf-note-bad" role="alert">
          {copy(`Lỗi: ${lf.error}`, `Error: ${lf.error}`)}
        </div>
      )}
      {alerts.length > 0 && (
        <div className="lf-alert" role="alert">
          <Siren size={20} aria-hidden />
          <span>
            <strong>{copy("Cảnh báo cấp cứu:", "Emergency alert:")}</strong> {alerts[alerts.length - 1].emergency!.label} · {copy(`câu ${alerts[alerts.length - 1].no}`, `sentence ${alerts[alerts.length - 1].no}`)}
          </span>
        </div>
      )}

      <div className="lf-feed" ref={feed} aria-live="polite">
        {sentences.length === 0 && !lf?.tail ? (
          <div className="conv-empty">
            <strong>
              {lf?.phase === "loading"
                ? "Đang nạp nhận dạng giọng nói…"
                : active
                  ? "Đang nghe… hãy nói từng câu ngắn"
                  : "Chưa có đoạn nào"}
            </strong>
            <span className="muted">
              {copy("Nói từng câu ngắn, chờ bản dịch hiện rồi nói tiếp. Bản web chỉ phát khi bạn bấm đọc.",
                "Speak one short sentence at a time. Wait for its translation before continuing. Tap Read to play.")}
            </span>
          </div>
        ) : (
          <div className="lf-doc">
            <div className="lf-head" aria-hidden>
              <span />
              <span>{copy(`${LANG_VI[shownLang] ?? shownLang} · câu gốc (nhận dạng)`, `${shownLang === "vi" ? "Vietnamese" : "English"} · original (recognized)`)}</span>
              <span>{copy(`${LANG_VI[shownTarget] ?? shownTarget} · bản dịch máy`, `${shownTarget === "vi" ? "Vietnamese" : "English"} · machine translation`)}</span>
            </div>
            {paragraphs.map((p, k) => (
              <section className="lf-para" key={`p-${k}`} aria-label={`Đoạn ${k + 1}`}>
                {p.map((s) => (
                  <Row key={s.id} s={s} lang={lf!.lang} target={lf!.target} reading={readingId === s.id} />
                ))}
              </section>
            ))}
            {lf?.tail && (
              <div className="lf-row lf-tail">
                <span className="lf-no" aria-hidden />
                <p className="lf-src" lang={shownLang}>
                  <span className="lf-tag">đang dịch</span> {lf.tail}
                </p>
                <p className="lf-tgt lf-wait">
                  <Dots label="đang dịch" />
                </p>
              </div>
            )}
          </div>
        )}
      </div>
      {!pinned && sentences.length > 0 && (
        <button className="btn btn-quiet btn-sm conv-jump" onClick={follow}>
          Xuống câu mới nhất
        </button>
      )}

      <Footer lf={lf} finals={finals} />
    </div>
  );
}

function LiveStatus({ lf }: { lf: LFState }) {
  const copy = useCopy();
  if (lf.phase === "loading") return <span className="conv-live">Đang nạp nhận dạng giọng nói…</span>;
  const label = lf.tail ? copy("Đang dịch", "Translating") : "Đang nghe đoạn dài";
  return (
    <>
      <span className="conv-live">
        <i className="rec-dot" aria-hidden />
        {label}
      </span>
      <span className="conv-clock num" aria-label="Thời gian đã nghe">
        {clock(lf.elapsed_s)}
        {lf.total_s ? <small className="lf-total"> / {clock(lf.total_s)}</small> : null}
      </span>
      <span className="conv-count">
        {copy(
          `${lf.stats.sentences} câu · ${LANG_NAME[lf.lang] ?? lf.lang} → ${LANG_NAME[lf.target] ?? lf.target}`,
          `${lf.stats.sentences} sentences · ${lf.lang === "vi" ? "Vietnamese" : "English"} → ${lf.target === "vi" ? "Vietnamese" : "English"}`,
        )}
        {lf.file_name ? ` · ${lf.file_name}` : ""}
      </span>
    </>
  );
}

/** One sentence. Re-rendered only when that sentence changes (unchanged sentences keep their
 *  identity between stream events) or starts/stops being read aloud. */
const Row = memo(function Row({
  s,
  lang,
  target,
  reading,
}: {
  s: LFSentence;
  lang: string;
  target: string;
  reading: boolean;
}) {
  const alert = isAlert(s.emergency);
  const cls = [
    "lf-row",
    `lf-${s.status}`,
    `lf-k-${s.kind}`,
    reading ? "is-reading" : "",
    alert ? "lf-emergency" : "",
  ].join(" ");
  return (
    <div className={cls} id={`lf-${s.id}`}>
      <span className="lf-no num" aria-label={`Câu ${s.no}`}>
        {String(s.no).padStart(2, "0")}
      </span>
      <div className="lf-src-wrap">
        <p className="lf-src" lang={lang}>
          {s.status === "open" && <span className="lf-tag">đang nghe tiếp</span>} {s.text}
        </p>
        <div className="lf-meta">
          {s.status === "provisional" && (
            <span className="chip chip-info" title="Dịch ở chỗ ngừng; nếu người nói nói tiếp câu này, câu được sửa một lần">
              tạm
            </span>
          )}
          {s.revision > 0 && s.status !== "open" && (
            <span className="chip" title="Câu đã được nhận dạng lại với phần nói tiếp và dịch lại">
              đã sửa
            </span>
          )}
          {alert && (
            <span className="em-chip">
              <Siren size={13} aria-hidden /> CẤP CỨU · {s.emergency!.label}
            </span>
          )}
          <EmergencyNote e={s.emergency} />
          {s.lag_s !== null && s.status === "final" && (
            <span className="lf-lag num" title="Từ lúc hết câu trong âm thanh tới khi bản dịch hiện">
              trễ {secs(s.lag_s)}
            </span>
          )}
        </div>
      </div>
      <div className="lf-tgt-wrap">
        {s.kind === "pending" ? (
          <p className="lf-tgt lf-wait">
            {s.translation ? <span className="lf-old">{s.translation}</span> : null}
            <Dots label="đang dịch" />
          </p>
        ) : s.kind === "blocked" ? (
          <div className="conv-blocked-body">
            <span className="stamp stamp-sm">ĐÃ CHẶN · KHÔNG PHÁT</span>
            <SafetyLine kind="blocked" reasons={s.reasons} />
          </div>
        ) : s.kind === "error" ? (
          <p className="conv-err">Không dịch được câu này.</p>
        ) : (
          <>
            <p className={`lf-tgt ${s.status !== "final" ? "lf-soft" : ""}`} lang={target}>
              {reading && <Volume2 size={18} aria-label="Đang đọc" className="lf-reading-icon" />}
              {s.translation}
            </p>
            {s.kind === "advisory" && <SafetyLine kind="advisory" reasons={s.reasons} />}
          </>
        )}
      </div>
    </div>
  );
});

function Footer({ lf, finals }: { lf: LFState; finals: number }) {
  const label = useCopy();
  const st = lf.stats;
  const complete = finals > 0 && lf.sentences.every((s) => s.translation && (s.kind === "ok" || s.kind === "advisory"));
  const done = !lf.active && complete;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(longFormText(lf));
      toast("Đã sao chép đoạn song ngữ.");
    } catch {
      toast("Không sao chép được (trình duyệt chặn). Dùng Tải TXT.");
    }
  };
  const download = () => {
    const file = new Blob(["\ufeff", longFormText(lf)], { type: "text/plain;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "MediVoice.txt";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  return (
    <div className="lf-foot">
      <div className="lf-stats" aria-label="Số đo phiên này">
        {finals > 0 && (
          <>
            <span>{label("Thời gian", "Elapsed")} <b className="num">{clock(lf.elapsed_s)}</b></span>
            {st.mt_p50_ms !== null && <span>Dịch p50 <b className="num">{ms(st.mt_p50_ms)}</b></span>}
            <span>{label(`${st.sentences} câu`, `${st.sentences} sentences`)}</span>
            {!complete && <span>{label("Chưa dịch đủ câu để đọc.", "Playback requires a complete translation.")}</span>}
          </>
        )}
      </div>
      <div className="lf-out">
        {finals > 0 && (
          <button className="btn btn-ghost" disabled={lf.active} onClick={() => void act(() => post("/api/longform/clear"))}>
            <Trash2 size={17} aria-hidden /> {label("Xóa", "Clear")}
          </button>
        )}
        <button className="btn btn-quiet" disabled={!finals} onClick={() => void copy()}>
          <Copy size={17} aria-hidden />
          Sao chép
        </button>
        <button className="btn btn-quiet" disabled={!finals} onClick={download}>
          <Download size={17} aria-hidden />
          Tải TXT
        </button>
        {lf.reading.active ? (
          <button className="btn btn-stop" onClick={() => void act(() => post("/api/longform/stop_audio"))}>
            <VolumeX size={18} aria-hidden />
            Dừng đọc
          </button>
        ) : (
          <button
            className={`btn ${done ? "btn-primary" : "btn-quiet"}`}
            disabled={!done}
            onClick={() => void act(() => post("/api/longform/read", {}))}
          >
            <Volume2 size={18} aria-hidden />
            Đọc bản dịch
          </button>
        )}
      </div>
    </div>
  );
}
