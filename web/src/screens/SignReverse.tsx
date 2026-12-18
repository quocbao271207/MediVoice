// Reverse sign playback ("Nói → Kí"): speak, type, or tap letters/numbers/words to play
// Khôi's recorded VSL videos in sequence without needing any ML sign model.

import { type CSSProperties, memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Eraser,
  Film,
  FlipHorizontal2,
  Gauge,
  Mic,
  Pause,
  Play,
  Repeat,
  RotateCcw,
  Search,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { post } from "../api";
import { Dots, toast } from "../ui";
import {
  type ParsedToken,
  type QueueStep,
  SAMPLE_REVERSE_PHRASES,
  type SignVideoCatalog,
  type SignVideoItem,
  loadReverseCatalog,
  normalizeSearch,
  parseTextToSignQueue,
} from "../sign/reverse.ts";

import { readPrefs, savePrefs, SPEEDS, type ReversePrefs } from "../sign/reversePrefs.ts";
import "../sign/reverse.css";

function kindLabel(item: SignVideoItem, via?: QueueStep["via"]): string {
  if (via === "spell") return "Đánh vần";
  if (item.kind === "letter") return "Chữ cái";
  if (item.kind === "number") return "Số";
  return "Từ vựng";
}

interface HistoryEntry {
  text: string;
  count: number;
  time: string;
}

let pickUid = 0;

export function SignReverse() {
  const [language, setLanguage] = useState(() => readPrefs().pack);
  return <ReversePanel key={language} language={language} onChange={setLanguage} />;
}

function ReversePanel({ language, onChange }: {
  language: ReversePrefs["pack"]; onChange: (pack: ReversePrefs["pack"]) => void;
}) {
  const [catalog, setCatalog] = useState<SignVideoCatalog | null>(null);
  const [loadError, setLoadError] = useState("");
  const [prefs, setPrefs] = useState<ReversePrefs>(readPrefs);
  const [text, setText] = useState("");
  const [queue, setQueue] = useState<QueueStep[]>([]);
  const [tokens, setTokens] = useState<ParsedToken[]>([]);
  const [currentIdx, setCurrentIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [listenPhase, setListenPhase] = useState<"idle" | "listening" | "transcribing">("idle");
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [query, setQuery] = useState("");
  const [cat, setCat] = useState("all");
  const [speedOpen, setSpeedOpen] = useState(false);
  const [videoAr, setVideoAr] = useState(16 / 9);

  const videoRef = useRef<HTMLVideoElement>(null);
  const queueRef = useRef<HTMLDivElement>(null);
  const speedMenuRef = useRef<HTMLDivElement>(null);
  const [limit, setLimit] = useState(48);
  const listening = useRef(false);
  const asl = language === "asl";
  const listenAbortedRef = useRef(false);

  useEffect(() => {
    if (!speedOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSpeedOpen(false);
    };
    const onDown = (e: PointerEvent) => {
      if (!speedMenuRef.current?.contains(e.target as Node)) setSpeedOpen(false);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [speedOpen]);

  const updatePrefs = useCallback((patch: Partial<ReversePrefs>) => {
    setPrefs((prev) => {
      const next = { ...prev, ...patch };
      savePrefs(next);
      return next;
    });
  }, []);

  useEffect(() => {
    let alive = true;
    void loadReverseCatalog(language)
      .then((c) => {
        if (alive) {
          setCatalog(c);
          setLoadError("");
        }
      })
      .catch((e: unknown) => {
        if (alive) setLoadError(e instanceof Error ? e.message : "Không tải được danh sách video.");
      });
    return () => {
      alive = false;
      listenAbortedRef.current = true;
      if (listening.current) void post("/api/sign/listen/stop").catch(() => undefined);
    };
  }, [language]);

  const activeStep = queue[currentIdx] ?? null;
  const nextStep = queue[currentIdx + 1] ?? null;

  // Apply playbackRate & auto-play when active clip or playing state changes
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !activeStep) return;
    v.defaultPlaybackRate = prefs.speed;
    v.playbackRate = prefs.speed;
    if (playing) {
      void v.play().catch(() => setPlaying(false));
    } else {
      v.pause();
    }
  }, [activeStep?.uid, playing, prefs.speed]);

  useEffect(() => {
    const el = queueRef.current?.querySelector<HTMLElement>(".rv-q-chip.is-active");
    el?.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
  }, [currentIdx, activeStep?.uid]);

  const runPhrase = useCallback(
    (raw: string, recordHistory = true) => {
      if (!catalog) return;
      const trimmed = raw.trim();
      if (!trimmed) {
        setQueue([]);
        setTokens([]);
        setCurrentIdx(0);
        setPlaying(false);
        return;
      }
      const res = parseTextToSignQueue(trimmed, catalog, { spellUnknown: prefs.spellUnknown });
      setTokens(res.tokens);
      setQueue(res.steps);
      setCurrentIdx(0);
      setPlaying(res.steps.length > 0 && !res.unmatched.length);
      if (!res.steps.length) {
        toast("Chưa thể hiện được nội dung này. Hãy kiểm tra từng từ.");
      } else if (recordHistory) {
        const now = new Date().toTimeString().slice(0, 5);
        setHistory((h) => [{ text: trimmed, count: res.steps.length, time: now }, ...h.filter((x) => x.text !== trimmed)].slice(0, 8));
      }
    },
    [catalog, prefs.spellUnknown],
  );

  // Re-parse automatically if user toggles spellUnknown while a text sentence is active
  const lastParsedTextRef = useRef("");
  const submitText = useCallback(
    (rawText?: string) => {
      const value = rawText ?? text;
      lastParsedTextRef.current = value.trim();
      runPhrase(value, true);
    },
    [text, runPhrase],
  );

  const handleToggleSpell = useCallback(() => {
    const nextSpell = !prefs.spellUnknown;
    updatePrefs({ spellUnknown: nextSpell });
    if (catalog && lastParsedTextRef.current && text.trim() === lastParsedTextRef.current) {
      const res = parseTextToSignQueue(lastParsedTextRef.current, catalog, { spellUnknown: nextSpell });
      setTokens(res.tokens);
      setQueue(res.steps);
      setCurrentIdx(0);
      setPlaying(res.steps.length > 0 && !res.unmatched.length);
    }
  }, [prefs.spellUnknown, updatePrefs, catalog, text]);

  const pickItem = useCallback(
    (item: SignVideoItem) => {
      pickUid += 1;
      const step: QueueStep = { uid: `pick-${pickUid}`, item, matchedText: item.label, via: "pick" };
      lastParsedTextRef.current = "";
      setTokens([]);
      setQueue((prev) => {
        const next = [...prev, step];
        // If idle or at the end of a finished sequence, jump straight to the new clip and play it.
        const atEnd = !prev.length || (!playing && currentIdx >= prev.length - 1);
        if (atEnd) {
          setCurrentIdx(next.length - 1);
          setPlaying(true);
        } else if (!playing) {
          setPlaying(true);
        }
        return next;
      });
    },
    [playing, currentIdx],
  );

  const playFromIndex = useCallback((idx: number) => {
    if (idx < 0 || idx >= queue.length) return;
    setCurrentIdx(idx);
    setPlaying(true);
    const v = videoRef.current;
    if (v && idx === currentIdx) {
      v.currentTime = 0;
      void v.play().catch(() => setPlaying(false));
    }
  }, [queue.length, currentIdx]);

  const removeQueueAt = useCallback(
    (idx: number) => {
      setQueue((prev) => {
        const next = prev.filter((_, i) => i !== idx);
        if (!next.length) {
          setCurrentIdx(0);
          setPlaying(false);
        } else if (idx < currentIdx) {
          setCurrentIdx((c) => Math.max(0, c - 1));
        } else if (idx === currentIdx) {
          setCurrentIdx((c) => Math.min(c, next.length - 1));
        }
        return next;
      });
    },
    [currentIdx],
  );

  const clearQueue = useCallback(() => {
    lastParsedTextRef.current = "";
    setQueue([]);
    setTokens([]);
    setCurrentIdx(0);
    setPlaying(false);
  }, []);

  const handleVideoEnded = useCallback(() => {
    if (currentIdx < queue.length - 1) {
      setCurrentIdx((i) => i + 1);
      setPlaying(true);
      return;
    }
    if (prefs.loop && queue.length > 0) {
      if (queue.length === 1 && videoRef.current) {
        videoRef.current.currentTime = 0;
        void videoRef.current.play().catch(() => setPlaying(false));
      } else {
        setCurrentIdx(0);
        setPlaying(true);
      }
      return;
    }
    setPlaying(false);
  }, [currentIdx, queue.length, prefs.loop]);

  const handleMicClick = useCallback(async () => {
    if (listenPhase === "transcribing") return;
    if (listening.current) {
      setListenPhase("transcribing");
      await post("/api/sign/listen/stop").catch(() => setListenPhase("idle"));
      return;
    }
    listenAbortedRef.current = false;
    listening.current = true;
    setListenPhase("listening");
    try {
      const res = await post<{ ok: boolean; text?: string; message?: string }>("/api/sign/listen", { lang: "vi" });
      if (listenAbortedRef.current) return;
      if (res.ok && res.text?.trim()) {
        const spoken = res.text.trim();
        setText(spoken);
        submitText(spoken);
      } else {
        toast(res.message || "Chưa nhận được lời nói. Bạn có thể nhập chữ.");
      }
    } catch {
      if (!listenAbortedRef.current) toast("Micro trên máy chưa sẵn sàng. Bạn có thể nhập chữ.");
    } finally {
      listening.current = false;
      if (!listenAbortedRef.current) setListenPhase("idle");
    }
  }, [listenPhase, submitText]);

  useEffect(() => {
    setLimit(48);
    const scroller = pickerRef.current;
    if (scroller) scroller.scrollTop = 0;
  }, [cat, query]);
  const pickerRef = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLElement>(null);
  const firstId = queue[0]?.uid;
  useEffect(() => {
    if (firstId && window.matchMedia("(max-width: 960px), (orientation: portrait)").matches) {
      stage.current?.scrollIntoView({ block: "start" });
    }
  }, [firstId]);

  const catCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of catalog?.items ?? []) {
      counts.set(item.cat, (counts.get(item.cat) ?? 0) + 1);
    }
    return counts;
  }, [catalog]);

  const catName = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of catalog?.categories ?? []) map.set(c.id, c.vi);
    return map;
  }, [catalog]);

  const filteredItems = useMemo(() => {
    const items = catalog?.items ?? [];
    const q = normalizeSearch(query);
    return items.filter((item) => {
      if (cat !== "all" && item.cat !== cat) return false;
      if (!q) return true;
      if (normalizeSearch(item.label).includes(q)) return true;
      if (item.meaning && normalizeSearch(item.meaning).includes(q)) return true;
      return item.aliases.some((a) => normalizeSearch(a).includes(q));
    });
  }, [catalog, cat, query]);

  const unmatchedTokens = useMemo(
    () => tokens.filter((t) => t.kind === "unmatched").map((t) => t.text),
    [tokens],
  );

  return (
    <div className="rv-layout">
      {/* LEFT / TOP: Khôi's video player + active caption + sequence timeline */}
      <section ref={stage} className="panel rv-stage-panel" aria-label="Trình phát kí hiệu">
        <div className="rv-player-head">
          <div className="rv-player-title">
            {activeStep ? (
              <>
                <strong className="rv-active-word" lang="vi">{activeStep.item.label}</strong>
                <span className="rv-kind-meta">{kindLabel(activeStep.item, activeStep.via)} · Video</span>
              </>
            ) : (
              <span className="rv-idle-title">Phát kí hiệu</span>
            )}
          </div>
          {queue.length > 0 && (
            <span className="rv-counter num">{`${currentIdx + 1}/${queue.length}`}</span>
          )}
        </div>

        <div className={`rv-viewport${activeStep ? " has-video" : ""}`}>
          {activeStep ? (
            <div className="rv-video-frame" style={{ "--vid-ar": String(videoAr) } as CSSProperties}>
              <video
                key={`${activeStep.uid}:${activeStep.item.videoUrl}`}
                ref={videoRef}
                src={activeStep.item.videoUrl}
                poster={activeStep.item.posterUrl ?? undefined}
                className={`rv-video${prefs.mirror ? " is-mirrored" : ""}`}
                playsInline
                muted
                autoPlay={playing}
                onLoadedMetadata={(e) => {
                  const v = e.currentTarget;
                  if (v.videoWidth > 0 && v.videoHeight > 0) setVideoAr(v.videoWidth / v.videoHeight);
                }}
                onError={() => { setPlaying(false); toast("Không mở được video. Hãy kiểm tra tệp trước khi phát tiếp."); }}
                onEnded={handleVideoEnded}
                onPlay={() => setPlaying(true)}
                onPause={(e) => { if (!e.currentTarget.ended) setPlaying(false); }}
                onClick={() => {
                  const v = videoRef.current;
                  if (!v) return;
                  if (v.paused) {
                    if (v.ended || (v.duration && v.currentTime >= v.duration - 0.05)) v.currentTime = 0;
                    setPlaying(true);
                    void v.play().catch(() => setPlaying(false));
                  } else {
                    setPlaying(false);
                  }
                }}
              />
              {nextStep?.item.videoUrl && (
                <video
                  key={`preload:${nextStep.item.videoUrl}`}
                  src={nextStep.item.videoUrl}
                  preload="auto"
                  muted
                  playsInline
                  className="rv-preload"
                  aria-hidden
                />
              )}
              <div className="rv-caption-overlay">
                <strong lang="vi">{activeStep.item.label}</strong>
                {activeStep.item.cue && <p lang="vi">{activeStep.item.cue}</p>}
              </div>
            </div>
          ) : (
            <div className="rv-empty-stage">
              <Film size={40} aria-hidden />
              <strong>{catalog?.items.length === 0 ? "Đang chờ video ASL" : "Chưa phát kí hiệu nào"}</strong>
              <p>{asl ? "Chọn video kí hiệu Mỹ hoặc chuyển sang Việt → VSL." : "Nhập tiếng Việt hoặc chọn một từ để xem video người thật."}</p>
            </div>
          )}
        </div>

        <div className="rv-controls">
          <div className="rv-ctrl-group">
            <div className="rv-transport" role="group" aria-label="Điều khiển phát">
              <button
                type="button"
                className="btn btn-quiet btn-sm rv-step-btn"
                disabled={!queue.length || currentIdx <= 0}
                onClick={() => playFromIndex(currentIdx - 1)}
                aria-label="Kí hiệu trước"
                title="Kí hiệu trước"
              >
                <ChevronLeft size={18} aria-hidden />
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm rv-play-btn"
                disabled={!activeStep}
                onClick={() => {
                  if (!activeStep) return;
                  if (!playing && currentIdx === queue.length - 1 && videoRef.current?.ended) {
                    videoRef.current.currentTime = 0;
                  }
                  setPlaying((p) => !p);
                }}
              >
                {playing ? <Pause size={17} aria-hidden /> : <Play size={17} aria-hidden />}
                <span>{playing ? "Tạm dừng" : "Phát"}</span>
              </button>
              <button
                type="button"
                className="btn btn-quiet btn-sm rv-step-btn"
                disabled={!queue.length || currentIdx >= queue.length - 1}
                onClick={() => playFromIndex(currentIdx + 1)}
                aria-label="Kí hiệu sau"
                title="Kí hiệu sau"
              >
                <ChevronRight size={18} aria-hidden />
              </button>
            </div>
            <button
              type="button"
              className="btn btn-quiet btn-sm rv-restart-btn"
              disabled={!queue.length}
              onClick={() => {
                if (!queue.length) return;
                setCurrentIdx(0);
                setPlaying(true);
                if (videoRef.current && currentIdx === 0) {
                  videoRef.current.currentTime = 0;
                  void videoRef.current.play().catch(() => setPlaying(false));
                }
              }}
              aria-label="Phát lại từ đầu"
              title="Phát lại từ đầu"
            >
              <RotateCcw size={16} aria-hidden />
            </button>
          </div>

          <div className="rv-ctrl-group">
            <div className="rv-speed-menu" ref={speedMenuRef}>
              <button
                type="button"
                className="btn btn-quiet btn-xs rv-speed-trigger"
                aria-haspopup="menu"
                aria-expanded={speedOpen}
                aria-pressed={prefs.speed !== 1}
                onClick={() => setSpeedOpen((o) => !o)}
                title="Tốc độ phát"
              >
                <Gauge size={14} aria-hidden />
                <span className="num">{`${prefs.speed}×`}</span>
                <ChevronDown size={13} aria-hidden />
              </button>
              {speedOpen && (
                <div className="rv-speed-popover" role="menu" aria-label="Tốc độ phát">
                  {SPEEDS.map((sp) => (
                    <button
                      key={sp.value}
                      type="button"
                      role="menuitemradio"
                      aria-checked={prefs.speed === sp.value}
                      className={`df-popover-item${prefs.speed === sp.value ? " is-active" : ""}`}
                      onClick={() => {
                        updatePrefs({ speed: sp.value });
                        setSpeedOpen(false);
                      }}
                    >
                      <span className="rv-speed-opt">
                        <strong className="num">{`${sp.value}×`}</strong>
                        <small>{sp.note}</small>
                      </span>
                      {prefs.speed === sp.value && <Check size={14} aria-hidden />}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <button
              type="button"
              className="btn btn-quiet btn-xs"
              aria-pressed={prefs.loop}
              onClick={() => updatePrefs({ loop: !prefs.loop })}
              title="Lặp lại chuỗi video"
            >
              <Repeat size={14} aria-hidden />
              <span>Lặp</span>
            </button>
            <button
              type="button"
              className="btn btn-quiet btn-xs"
              aria-pressed={prefs.mirror}
              onClick={() => updatePrefs({ mirror: !prefs.mirror })}
              title="Lật trái phải như nhìn gương"
            >
              <FlipHorizontal2 size={14} aria-hidden />
              <span>Gương</span>
            </button>
          </div>
        </div>

        {/* Queue timeline */}
        {(queue.length > 0 || unmatchedTokens.length > 0) && (
          <div className="rv-queue-box">
            <div className="rv-queue-head">
              <span>{`Chuỗi phát (${queue.length})`}</span>
              {unmatchedTokens.length > 0 && (
                <span className="rv-unmatched-note">{`Còn thiếu phần “${unmatchedTokens.join(", ")}”. Đã tạm dừng.`}</span>
              )}
              <button type="button" className="btn btn-ghost btn-xs" onClick={clearQueue}>
                <Eraser size={14} aria-hidden />
                <span>Xóa</span>
              </button>
            </div>
            <div className="rv-queue" ref={queueRef} role="list" aria-label="Danh sách kí hiệu sẽ phát">
              {queue.map((step, idx) => (
                <div
                  key={step.uid}
                  role="listitem"
                  className={`rv-q-chip${idx === currentIdx ? " is-active" : ""}${step.via === "spell" ? " is-spell" : ""}`}
                >
                  <button
                    type="button"
                    className="rv-q-jump"
                    onClick={() => playFromIndex(idx)}
                    aria-current={idx === currentIdx ? "true" : undefined}
                  >
                    <span className="rv-q-num num">{idx + 1}</span>
                    <span lang="vi">{step.item.label}</span>
                  </button>
                  <button
                    type="button"
                    className="rv-q-del"
                    onClick={() => removeQueueAt(idx)}
                    aria-label={`Bỏ ${step.item.label}`}
                  >
                    <X size={13} aria-hidden />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* RIGHT / BOTTOM: Voice + text composer + quick video blocks */}
      <section className="panel rv-input-panel" aria-label="Nói, nhập hoặc chọn từ kí hiệu">
        <div className="rv-pack-row">
          <div className="segmented segmented-sm" role="group" aria-label="Ngôn ngữ nhập chữ">
            {(["vsl", "asl"] as const).map((id) => (
              <button type="button" key={id} aria-pressed={language === id}
                disabled={listenPhase !== "idle"} onClick={() => {
                  if (language === id) return;
                  savePrefs({ ...prefs, pack: id });
                  onChange(id);
                }}>
                {id === "vsl" ? "Việt → VSL" : "Anh → ASL"}
              </button>
            ))}
          </div>
          {catalog && <span className="muted small num">{catalog.items.length.toLocaleString("vi-VN")} video</span>}
        </div>
        {catalog?.items.length === 0 ? (
          <div className="pr-cat-empty" role="status">
            <strong>Chưa có video người thật cho ASL</strong>
            <p>Camera ASL vẫn hoạt động trong Giao tiếp và Tập kí.</p>
            <button type="button" className="btn btn-primary" onClick={() => {
              savePrefs({ ...prefs, pack: "vsl" });
              onChange("vsl");
            }}>Xem video VSL</button>
          </div>
        ) : <>
        <form
          className="rv-composer"
          onSubmit={(e) => {
            e.preventDefault();
            e.currentTarget.querySelector("input")?.blur();
            submitText();
          }}
        >
          <div className="rv-input-row">
            {!asl && <button
              type="button"
              className={`rv-mic-btn${listenPhase !== "idle" ? " is-live" : ""}`}
              onClick={() => void handleMicClick()}
              disabled={listenPhase === "transcribing" || !catalog}
              aria-label={listenPhase === "listening" ? "Dừng nghe" : "Bấm để nói tiếng Việt"}
              title={listenPhase === "listening" ? "Bấm để dừng nghe" : "Nói tiếng Việt để chạy video kí hiệu"}
            >
              {listenPhase === "listening" ? (
                <Square size={20} aria-hidden />
              ) : (
                <Mic size={22} aria-hidden />
              )}
            </button>}

            <div className="rv-input-box">
              <input
                type="text"
                className="rv-text-input"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={asl ? "Gõ tiếng Anh, số, chữ cái…" : "Nói hoặc gõ câu, số, chữ cái…"} maxLength={500}
                aria-label="Nhập câu, số hoặc chữ cái để chạy video kí hiệu"
              />
              {text && (
                <button
                  type="button"
                  className="pr-search-clear"
                  onClick={() => setText("")}
                  aria-label="Xóa chữ đã nhập"
                >
                  <X size={16} aria-hidden />
                </button>
              )}
            </div>

            <button type="submit" className="btn btn-primary rv-submit-btn" disabled={!catalog || !text.trim()}>
              <Play size={16} aria-hidden />
              <span>Phát kí hiệu</span>
            </button>
          </div>

          {listenPhase !== "idle" && (
            <div className="rv-listen-status" role="status">
              <Dots label="đang nghe" />
              <span>
                {listenPhase === "listening"
                  ? "Đang nghe… nói xong bấm lại micro hoặc đợi tự dừng."
                  : "Đang nhận dạng lời nói…"}
              </span>
            </div>
          )}

          <div className="rv-composer-opts">
            <label className="pr-filter rv-spell-toggle">
              <input type="checkbox" checked={prefs.spellUnknown} onChange={handleToggleSpell} />
              <span>Đánh vần từ chưa có</span>
            </label>
          </div>
        </form>

        {/* Sample quick-test phrases */}
        <div className="rv-samples" aria-label="Câu mẫu thử nhanh">
          <span className="rv-samples-label">
            <Sparkles size={14} aria-hidden />
            <span>Thử nhanh:</span>
          </span>
          <div className="rv-samples-list">
            {(asl ? ["Hello", "Thank you", "Help please", "Doctor", "Water"] : SAMPLE_REVERSE_PHRASES).map((phrase) => (
              <button
                key={phrase}
                type="button"
                className="rv-sample-chip"
                onClick={() => {
                  setText(phrase);
                  lastParsedTextRef.current = phrase;
                  runPhrase(phrase, true);
                }}
              >
                {phrase}
              </button>
            ))}
          </div>
        </div>

        {/* Recent spoken/typed queries */}
        {history.length > 0 && (
          <div className="rv-history">
            <span className="rv-samples-label">Gần đây:</span>
            <div className="rv-samples-list">
              {history.map((h) => (
                <button
                  key={h.text}
                  type="button"
                  className="rv-sample-chip is-history"
                  onClick={() => {
                    setText(h.text);
                    lastParsedTextRef.current = h.text;
                    runPhrase(h.text, false);
                  }}
                >
                  <span>{h.text}</span>
                  <small className="num">{h.count}</small>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Interactive block picker of all available Khôi videos */}
        <div className="rv-picker">
          <div className="rv-picker-head">
            <label className="pr-search rv-picker-search">
              <Search size={17} aria-hidden />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Tìm từ, chữ cái hoặc số…"
                aria-label="Tìm trong kho kí hiệu"
              />
              {query && (
                <button type="button" className="pr-search-clear" onClick={() => setQuery("")} aria-label="Xóa từ khóa">
                  <X size={15} aria-hidden />
                </button>
              )}
            </label>
          </div>

          {catalog && (
            <div className="pr-cat-pills rv-cat-pills" role="tablist" aria-label="Nhóm video">
              <button
                type="button"
                role="tab"
                aria-selected={cat === "all"}
                className="pr-cat-pill"
                onClick={() => setCat("all")}
              >
                <span>Tất cả</span>
                <span className="pr-cat-count num">{catalog.items.length}</span>
              </button>
              {catalog.categories.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  role="tab"
                  aria-selected={cat === c.id}
                  className="pr-cat-pill"
                  onClick={() => setCat(c.id)}
                >
                  <span>{c.vi}</span>
                  <span className="pr-cat-count num">{catCounts.get(c.id) ?? 0}</span>
                </button>
              ))}
            </div>
          )}

          <div className="rv-picker-scroll" ref={pickerRef}>
            {loadError ? (
              <div className="pr-cat-empty">
                <p role="status">{loadError}</p>
              </div>
            ) : !catalog ? (
              <div className="pr-cat-empty">
                <Dots label="đang tải" />
              </div>
            ) : !filteredItems.length ? (
              <div className="pr-cat-empty">
                <strong>Không thấy kí hiệu phù hợp</strong>
                <button
                  type="button"
                  className="btn btn-quiet btn-sm"
                  onClick={() => {
                    setQuery("");
                    setCat("all");
                  }}
                >
                  Xem tất cả
                </button>
              </div>
            ) : (
              <div className="rv-picker-grid">
                {filteredItems.slice(0, limit).map((item) => (
                  <ReversePickCard
                    key={item.id + ":" + item.label}
                    item={item}
                    active={activeStep?.item.label === item.label}
                    catLabel={catName.get(item.cat) ?? ""}
                    onPick={pickItem}
                  />
                ))}
                {limit < filteredItems.length && <button type="button" className="btn btn-quiet rv-more"
                  onClick={() => setLimit((n) => n + 48)}>Xem thêm · còn {filteredItems.length - limit} kí hiệu</button>}
              </div>
            )}
          </div>
        </div>
        </>}
      </section>
    </div>
  );
}

const ReversePickCard = memo(function ReversePickCard({
  item,
  active,
  catLabel,
  onPick,
}: {
  item: SignVideoItem;
  active: boolean;
  catLabel: string;
  onPick: (item: SignVideoItem) => void;
}) {
  const glyph = item.kind === "letter" || item.kind === "number";
  return (
    <button
      type="button"
      className={`rv-pick-card${active ? " is-active" : ""}`}
      onClick={() => onPick(item)}
      title={`Phát kí hiệu ${item.label}${catLabel ? ` (${catLabel})` : ""}`}
    >
      <div className="rv-pick-thumb">
        {item.posterUrl ? (
          <img
            src={item.posterUrl}
            alt={item.label}
            width={240}
            height={135}
            loading="lazy"
            decoding="async"
          />
        ) : (
          <span className="rv-pick-fallback" aria-hidden>{item.label}</span>
        )}
        <span className="rv-pick-play" aria-hidden>
          <Play size={13} />
        </span>
      </div>
      <span className={`rv-pick-label${glyph ? " is-glyph" : ""}`} lang="vi">
        {item.label}
        {item.meaning && item.meaning !== item.label && <small>{item.meaning}</small>}
      </span>
    </button>
  );
});
