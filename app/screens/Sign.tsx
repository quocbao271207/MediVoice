import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { Maximize2, Siren, Volume2, X } from "lucide-react";
import { LANG_VI, type Snapshot, type Turn } from "../api";
import { Dots, toast } from "../ui";
import { useUiLang } from "../i18n";
import { cancelAudio, mtState, releaseMT, speak, subscribeMT, translate } from "../engine.js";
import { PHRASES, type Lang, packById } from "../sign/lexicon.ts";
import { CameraBox } from "../sign/CameraBox";
import { PracticeGuide } from "../sign/PracticeGuide";
import { useSignCamera } from "../sign/useSignCamera";
import { clearSignData } from "../signLocal";
import { PracticeTopBar, usePractice } from "./SignPractice";
import "../sign/sign.css";
import "../sign/booth.css";

const OUT_LANGS = ["vi", "en"] as const;
type OutLang = (typeof OUT_LANGS)[number];
type Mode = "talk" | "reverse" | "practice";
// Chữ → Kí and its video catalogue load only when the visitor opens that mode.
const SignReverse = lazy(() => import("./SignReverse").then((m) => ({ default: m.SignReverse })));
const LANG_SHORT_VI: Record<OutLang, string> = { vi: "Việt", en: "Anh" };
type Entry = { time: string; from: Lang; to: Lang; original: string; result: string | null; urgent: boolean; machine: boolean };
const clockNow = () => new Date().toTimeString().slice(0, 5);
const isAppleTouch = () =>
  typeof navigator !== "undefined" && (
    /iPhone|iPad|iPod/.test(navigator.userAgent || "") ||
    (navigator.platform === "MacIntel" && (navigator.maxTouchPoints ?? 0) > 1)
  );

/** Why a card could not be read aloud, in words the visitor can act on. */
function readFailure(error: unknown, lang: Lang): string {
  if ((error as { code?: string } | null)?.code !== "no-voice") return "Chưa đọc được câu này. Hãy thử lại.";
  if (!globalThis.speechSynthesis) return "Trình duyệt này không có giọng đọc. Hãy mở bằng Chrome hoặc Safari.";
  return lang === "en"
    ? "Máy này chưa có giọng đọc tiếng Anh. Hãy đọc chữ trên màn hình."
    : "Máy này chưa có giọng đọc tiếng Việt. Hãy đọc chữ trên màn hình.";
}

function savedOut(): OutLang {
  try {
    const v = localStorage.getItem("mv.sign.out");
    return v === "en" ? "en" : "vi";
  } catch {
    return "vi";
  }
}

export function SignScreen(_props: { snap: Snapshot; history: Turn[] }) {
  const [session, setSession] = useState(0);
  useEffect(() => {
    const reset = () => setSession(n => n + 1);
    window.addEventListener("booth-reset", reset);
    return () => window.removeEventListener("booth-reset", reset);
  }, []);
  return <SignSession key={session} onReset={() => { clearSignData(); setSession(n => n + 1); }} />;
}

function SignSession({ onReset }: { onReset: () => void }) {
  const [mode, setMode] = useState<Mode>("talk");
  const [entries, setEntries] = useState<Entry[]>([]);
  const [liveDraft, setLiveDraft] = useState("");
  const [translating, setTranslating] = useState<{ from: Lang; to: Lang } | null>(null);
  const busy = !!translating;
  const [large, setLarge] = useState<{ text: string; lang: Lang } | null>(null);
  // The card being read aloud. speak() lasts as long as the sound, so this is the real state.
  const [reading, setReading] = useState<Entry | null>(null);
  const en = useUiLang() === "en";
  const dialog = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const pack = packById("vsl");
  const [out, setOut] = useState<OutLang>(savedOut);
  useEffect(() => {
    releaseMT();
  }, []);
  useEffect(() => {
    try { localStorage.setItem("mv.sign.out", out); } catch {}
  }, [out]);

  const spoken = pack.spoken;
  const camera = useSignCamera(pack);
  const practice = usePractice({
    active: mode === "practice", pack, neural: camera.neural, cameraActive: camera.cam.state === "on",
  });
  const practiceLabel = mode === "practice" ? practice.target?.label : undefined;
  useEffect(() => camera.live.resetSegmenter(), [camera.live, mode, practiceLabel]);
  useEffect(() => {
    if (mode === "practice") setLiveDraft("");
    return () => cancelAudio();
  }, [mode]);
  // Chữ → Kí plays recorded videos: it needs neither the camera nor the translation model.
  const { stopCamera } = camera;
  useEffect(() => {
    if (mode !== "reverse") return;
    stopCamera();
    setLiveDraft("");
    if (!busy) releaseMT();
  }, [mode, stopCamera, busy]);
  useEffect(() => {
    const feed = list.current;
    if (!feed || (!entries.length && !liveDraft)) return;
    feed.scrollTop = feed.scrollHeight;
  }, [entries, liveDraft]);
  useEffect(() => {
    if (large) dialog.current?.showModal();
  }, [large]);

  async function send(original: string, phrase?: string | null, urgent = false) {
    if (!original || busy) return;
    const from = spoken;
    const to = out;
    const time = clockNow();
    // No cancelAudio() here: a new card arriving must not cut the card the visitor asked to hear.
    setTranslating({ from, to });
    try {
      const key = original.normalize("NFC").toLowerCase();
      const match = PHRASES.find(p => p.s[from].toLowerCase() === key);
      const literal = from === to ? original : phrase || match?.s[to];
      const answer = literal ? null : await translate(original, from, to).catch(() => null);
      const result = literal || answer?.text || null;
      const row: Entry = { original, result, from, to, time, urgent, machine: answer?.mode === "device" };
      setEntries(rows => [...rows.slice(-119), row]);
    } finally {
      if (isAppleTouch() && camera.camOn) releaseMT();
      setTranslating(null);
    }
  }

  return (
    <div className={`page deaf${mode === "practice" ? " df-practicing" : mode === "reverse" ? " df-reversing" : ""}`}>
      <header className="df-head">
        <h1 className="page-title">Kí hiệu VSL</h1>
        <div className="df-langs">
          <div className="segmented segmented-sm df-mode" role="radiogroup" aria-label="Chế độ">
            {(
              [
                ["talk", "Giao tiếp", "Kí trước camera để dịch thành chữ"],
                ["reverse", "Chữ → Kí", "Gõ hoặc nói tiếng Việt để xem video kí hiệu"],
                ["practice", "Tập kí", "Chọn một kí hiệu và kí thử trước camera"],
              ] as const
            ).map(([m, label, title]) => (
              <button key={m} role="radio" aria-checked={mode === m} aria-pressed={mode === m} onClick={() => setMode(m)} title={title}>
                {label}
              </button>
            ))}
          </div>
          <div className="df-pick df-pick-out" hidden={mode !== "talk"}>
            <span className="field-label">Đầu ra</span>
            <div className="segmented segmented-sm df-out-seg" role="radiogroup" aria-label="Ngôn ngữ đầu ra">
              {OUT_LANGS.map((l) => (
                <button key={l} role="radio" aria-checked={out === l} aria-pressed={out === l} onClick={() => setOut(l)} title={LANG_VI[l]}>
                  {LANG_SHORT_VI[l]}
                </button>
              ))}
            </div>
          </div>
        </div>
      </header>
      {mode === "practice" && <PracticeTopBar p={practice} />}
      {mode === "reverse" ? (
        <Suspense fallback={<div className="rv-loading"><Dots label="đang tải" /></div>}>
          <SignReverse />
        </Suspense>
      ) : (
      <div className={mode === "practice" ? "pr-dual-stage" : "df-top"}>
        <CameraBox pack={pack} out={out} camera={camera} beforeCamera={() => { cancelAudio(); releaseMT(); }} busy={busy}
          practice={mode === "practice" ? practice : null} onTranslate={send} onDraftChange={setLiveDraft} />
        {mode === "practice" && <PracticeGuide p={practice} />}
        {mode === "talk" && (
          <section className="panel df-feedbox" aria-label="Bản dịch">
            <div className="booth-feed-header"><strong>Bản dịch</strong>
              {!!entries.length && <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => { setLiveDraft(""); onReset(); }}>Xóa lịch sử</button>}
            </div>
            {translating && <TranslationStatus {...translating} />}
            <div className="conv-feed df-feed" ref={list} aria-live="polite">
              {!entries.length && !liveDraft ? (busy ? null : <div className="conv-empty">Bật camera và kí VSL — bản dịch sẽ tự động hiện ngay khi bạn kí xong.</div>) : (
                <ol className="conv-list">
                  {entries.map((row, i) => {
                    const text = row.result || row.original;
                    const lang = row.result ? row.to : row.from;
                    return (
                      <li className={`conv-card conv-ok is-arriving${row.urgent ? " conv-emergency" : ""}`} key={i}>
                        <div className="stub" aria-hidden>
                          <span className="stub-n num">{String(i + 1).padStart(2, "0")}</span>
                          <span className="stub-t">{row.time}</span>
                        </div>
                        <div className="conv-body">
                          <div className="conv-meta booth-sign-actions">
                            <span className="lang-tag">{LANG_VI[row.from]}{lang !== row.from && " → " + LANG_VI[lang]}</span>
                            {row.urgent && <span className="em-chip"><Siren size={13} aria-hidden /> CẤP CỨU</span>}
                            <button className="btn btn-ghost" onClick={() => setLarge({ text, lang })}><Maximize2 size={16} /> Chữ to</button>
                            <button className={`btn btn-ghost df-read${reading === row ? " is-speaking" : ""}`}
                              aria-busy={reading === row} title={reading === row ? "Dừng đọc" : undefined}
                              onClick={() => {
                                if (reading === row) { cancelAudio(); return; }
                                setReading(row);
                                void speak(text, lang).catch(error => {
                                  if (error?.name !== "AbortError") toast(readFailure(error, lang));
                                }).finally(() => setReading(current => (current === row ? null : current)));
                              }}>
                              <Volume2 size={17} aria-hidden /> {reading === row ? (en ? "Reading" : "Đang đọc") : (en ? "Read aloud" : "Đọc")}
                            </button>
                          </div>
                          {lang !== row.from && <p className="conv-src" lang={row.from}>{row.original}</p>}
                          <p className="conv-tgt" lang={lang}>{text}</p>
                          {row.machine && <p className="df-muted">Hãy đối chiếu bản dịch máy với câu gốc trước khi phát.</p>}
                          {!row.result && <p className="df-muted">Máy chưa dịch được câu này. Đang hiển thị nguyên văn.</p>}
                        </div>
                      </li>
                    );
                  })}
                  {liveDraft && (
                    <li className="conv-pending df-live-draft" aria-live="polite">
                      <span className="pending-phase">Đang nhận kí hiệu…</span>
                      <span className="pending-src" lang="vi">{liveDraft}</span>
                    </li>
                  )}
                </ol>
              )}
            </div>
          </section>
        )}
      </div>
      )}
      {mode === "talk" && (
        <dialog className="panel booth-large" ref={dialog} onClose={() => setLarge(null)} aria-label="Thẻ chữ to">
          <button className="btn btn-quiet" onClick={() => dialog.current?.close()}><X size={20} /> Đóng</button>
          <p lang={large?.lang}>{large?.text}</p>
        </dialog>
      )}
    </div>
  );
}

function TranslationStatus({ from, to }: { from: Lang; to: Lang }) {
  const [progress, setProgress] = useState(() => mtState(from, to));
  useEffect(() => subscribeMT(() => setProgress(mtState(from, to))), [from, to]);
  return (
    <p role="status" className="df-muted">
      {progress.status === "loading" ? `Đang tải mô hình dịch · ${Math.round(progress.progress * 100)}%` : "Đang dịch…"}
    </p>
  );
}
