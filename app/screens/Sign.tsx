import { useEffect, useRef, useState } from "react";
import { ChevronDown, Globe, Maximize2, Siren, Volume2, X } from "lucide-react";
import { LANG_VI, type Snapshot, type Turn } from "../api";
import { toast } from "../ui";
import { cancelAudio, mtState, speak, subscribeMT, translate } from "../engine.js";
import { LANGS, PHRASES, type Lang, packById } from "../sign/lexicon.ts";
import { CameraBox } from "../sign/CameraBox";
import { PracticeGuide } from "../sign/PracticeGuide";
import { useSignCamera } from "../sign/useSignCamera";
import { clearSignData } from "../signLocal";
import { PracticeTopBar, usePractice } from "./SignPractice";
import "../sign/sign.css";
import "../sign/booth.css";

const SIGN_PACKS = ["vsl", "asl"] as const;
type SignPack = (typeof SIGN_PACKS)[number];
type Mode = "talk" | "practice";
const LANG_SHORT_VI: Record<Lang, string> = { vi: "Việt", en: "Anh", zh: "Trung", ko: "Hàn" };
type Entry = { time: string; from: Lang; to: Lang; original: string; result: string | null; urgent: boolean; machine: boolean };
const clockNow = () => new Date().toTimeString().slice(0, 5);

function saved<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const v = localStorage.getItem(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  } catch {
    return fallback;
  }
}
function remember(key: string, v: string): void {
  try {
    localStorage.setItem(key, v);
  } catch {
    /* private window */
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
  const [translating, setTranslating] = useState<{ from: Lang; to: Lang } | null>(null);
  const busy = !!translating;
  const [large, setLarge] = useState<{ text: string; lang: Lang } | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [packId, setPackId] = useState<SignPack>(() => saved("mv.sign.pack", SIGN_PACKS, "vsl"));
  const pack = packById(packId);
  const [out, setOut] = useState<Lang>(() => saved<Lang>("mv.sign.out", LANGS, "vi"));
  const [outOpen, setOutOpen] = useState(false);
  useEffect(() => remember("mv.sign.pack", packId), [packId]);
  useEffect(() => remember("mv.sign.out", out), [out]);
  useEffect(() => {
    const onPack = (e: Event) => {
      const next = (e as CustomEvent<SignPack>).detail;
      if (SIGN_PACKS.includes(next)) setPackId(next);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === "mv.sign.pack" && e.newValue && SIGN_PACKS.includes(e.newValue as SignPack)) {
        setPackId(e.newValue as SignPack);
      }
    };
    window.addEventListener("mv-sign-pack", onPack);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("mv-sign-pack", onPack);
      window.removeEventListener("storage", onStorage);
    };
  }, []);
  const spoken = pack.spoken;
  const camera = useSignCamera(pack);
  const practice = usePractice({
    active: mode === "practice", pack, neural: camera.neural, cameraActive: camera.cam.state === "on",
  });
  const practiceLabel = mode === "practice" ? practice.target?.label : undefined;
  useEffect(() => camera.live.resetSegmenter(), [camera.live, mode, packId, practiceLabel]);
  useEffect(() => {
    if (mode === "practice") setOutOpen(false);
    return () => cancelAudio();
  }, [mode]);
  useEffect(() => {
    const feed = list.current;
    if (!feed || !entries.length) return;
    feed.scrollTop = feed.scrollHeight;

  }, [entries]);
  useEffect(() => {
    if (large) dialog.current?.showModal();
  }, [large]);

  async function send(original: string, phrase?: string | null, urgent = false) {
    if (!original || busy) return;
    const from = spoken;
    const to = out;
    const time = clockNow();
    cancelAudio();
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
      setTranslating(null);
    }
  }

  return (
    <div className={`page deaf${mode === "practice" ? " df-practicing" : ""}`}>
      <header className="df-head">
        <h1 className="page-title">Dịch ngôn ngữ kí hiệu</h1>
        <div className="df-langs">
          <div className="segmented segmented-sm df-mode" role="radiogroup" aria-label="Chế độ">
            {(
              [
                ["talk", "Giao tiếp", "Kí trước camera để dịch thành chữ"],
                ["practice", "Tập kí", "Chọn một kí hiệu và kí thử trước camera"],
              ] as const
            ).map(([m, label, title]) => (
              <button key={m} role="radio" aria-checked={mode === m} aria-pressed={mode === m} onClick={() => setMode(m)} title={title}>
                {label}
              </button>
            ))}
          </div>
          <div className="df-pick df-pick-pack">
            <span className="field-label">Bộ kí hiệu</span>
            <div className="segmented segmented-sm" role="radiogroup" aria-label="Bộ kí hiệu">
              {SIGN_PACKS.map((id) => (
                <button key={id} role="radio" aria-checked={packId === id} aria-pressed={packId === id} onClick={() => setPackId(id)} title={packById(id).name}>
                  {id.toUpperCase()}
                </button>
              ))}
            </div>
          </div>
          <div className="df-pick df-pick-out" hidden={mode === "practice"}>
            <span className="field-label">Ngôn ngữ đầu ra</span>
            <div className="segmented segmented-sm df-out-seg" role="radiogroup" aria-label="Ngôn ngữ đầu ra">
              {LANGS.map((l) => (
                <button key={l} role="radio" aria-checked={out === l} aria-pressed={out === l} onClick={() => setOut(l)} title={LANG_VI[l]}>
                  {LANG_SHORT_VI[l]}
                </button>
              ))}
            </div>

            <div className={`df-out-capsule${outOpen ? " is-open" : ""}`}>
              {outOpen && <div className="df-out-scrim" onClick={() => setOutOpen(false)} aria-hidden />}
              {!outOpen ? (
                <button
                  type="button"
                  className="df-out-pill"
                  aria-expanded={false}
                  aria-label="Chọn ngôn ngữ đầu ra"
                  onClick={() => setOutOpen(true)}
                >
                  <Globe size={15} aria-hidden />
                  <span>{LANG_SHORT_VI[out]}</span>
                  <ChevronDown size={14} aria-hidden />
                </button>
              ) : (
                <div className="df-out-expanded" role="radiogroup" aria-label="Ngôn ngữ đầu ra">
                  {LANGS.map((l) => (
                    <button
                      key={l}
                      type="button"
                      role="radio"
                      aria-checked={out === l}
                      aria-pressed={out === l}
                      onClick={() => {
                        setOut(l);
                        setOutOpen(false);
                      }}
                    >
                      {LANG_SHORT_VI[l]}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </header>
      {mode === "practice" && <PracticeTopBar p={practice} />}
      <div className={mode === "practice" ? "pr-dual-stage" : "df-top"}>
        {mode === "practice" && <PracticeGuide p={practice} />}
        <CameraBox pack={pack} out={out} camera={camera} beforeCamera={cancelAudio} busy={busy}
          practice={mode === "practice" ? practice : null} onTranslate={send} />
        {mode === "talk" && (
          <section className="panel df-feedbox" aria-label="Bản dịch">
            <div className="booth-feed-header"><strong>Bản dịch</strong>
              {!!entries.length && <button className="btn btn-ghost btn-sm" disabled={busy} onClick={onReset}>Xóa lịch sử</button>}
            </div>
            {translating && <TranslationStatus {...translating} />}
            <div className="conv-feed df-feed" ref={list} aria-live="polite">
              {!entries.length ? (busy ? null : <div className="conv-empty">Kí trước camera rồi bấm Dịch để xem kết quả.</div>) : (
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
                            {row.result && <button className="btn btn-ghost" onClick={() => {
                              void speak(text, lang).catch(error => {
                                if (error?.name !== "AbortError") toast("Máy chưa có giọng đọc phù hợp.");
                              });
                            }}>
                              <Volume2 size={17} aria-hidden /> Đọc
                            </button>}
                          </div>
                          {lang !== row.from && <p className="conv-src" lang={row.from}>{row.original}</p>}
                          <p className="conv-tgt" lang={lang}>{text}</p>
                          {row.machine && <p className="df-muted">Hãy đối chiếu bản dịch máy với câu gốc trước khi phát.</p>}
                          {!row.result && <p className="df-muted">Máy chưa dịch được câu này. Đang hiển thị nguyên văn.</p>}
                        </div>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          </section>
        )}
      </div>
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
