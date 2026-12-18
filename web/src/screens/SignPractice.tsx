// Tập kí: practise one sign at a time with BOTH the reference video/animation AND live camera
// always visible at the same time:
// - Vocabulary selector sits at the TOP.
// - Portrait (phone/iPad): reference video ON TOP, camera BELOW (both fit in view).
// - Landscape (phone/iPad/laptop): reference video LEFT, camera RIGHT (split side-by-side).
// The reference is the signer's video for the VSL signs that have one (web/public/ki-hieu-vsl,
// mountRecording in sign/guideDraw.js), otherwise numbered instructions.

import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Bone,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  FlipHorizontal2,
  Gauge,
  Hand,
  LayoutGrid,
  Pause,
  Play,
  PlayCircle,
  X,
} from "lucide-react";
import { Dots } from "../ui";
import { type GuideSign, recordingId, signSteps } from "../sign/guideDraw.js";
import { loadGuideData } from "../sign/guideData.ts";
import { loadRecordingGuide } from "../sign/recordingGuide.ts";
import { type Pack, gloss } from "../sign/lexicon.ts";
import type { LiveCallbacks } from "../sign/live.ts";
import { modelMeta, signModelId } from "../sign/models.ts";
import { type ModelMeta, type NeuralRecognizer, conceptForLabel } from "../sign/neural.ts";
import { type Verdict, practiceSigns, practiceVerdict, step } from "../sign/practice.ts";
import { RECORD_BUILD } from "../sign/recorder.ts";
import type { LiveSign } from "../sign/stream.ts";
import type { Recognition } from "../sign/types.ts";
import { attachVideoSkeleton } from "../sign/videoSkeleton.ts";

const PREFS_KEY = "mv-guide";
const SAVED_KEY = RECORD_BUILD ? "mv.sign.rec.target" : "mv.sign.practice";
const PRACTICED_KEY = "mv.sign.practiced";

const nfc = (s: string) => s.normalize("NFC");

interface GuidePrefs {
  mirror: boolean;
  slow: boolean;
  skeleton: boolean;
}

function readPrefs(): GuidePrefs {
  try {
    const s = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") as Partial<GuidePrefs>;
    return {
      mirror: "mirror" in s ? !!s.mirror : true,
      slow: !!s.slow,
      skeleton: !!s.skeleton,
    };
  } catch {
    return { mirror: true, slow: false, skeleton: false };
  }
}
function savePrefs(p: GuidePrefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(p));
  } catch {
    /* private window */
  }
}
function readSaved(): Record<string, string> {
  try {
    const value = JSON.parse(localStorage.getItem(SAVED_KEY) || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}
function readPracticed(): Record<string, string[]> {
  try {
    const value = JSON.parse(localStorage.getItem(PRACTICED_KEY) || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

export interface Attempt {
  id: number;
  phase: "signing" | "reading" | "done";
  readings: Recognition[];
  pieces: number;
  target: string;
  verdict: Verdict | null;
}

export interface Practice {
  signs: GuideSign[] | null;
  cats: { id: string; vi: string; en: string }[];
  error: string;
  list: GuideSign[];
  target: GuideSign | null;
  index: number;
  pick: (label: string) => void;
  move: (by: number) => void;
  marksOnly: boolean;
  setMarksOnly: (v: boolean) => void;
  markCount: number;
  attempt: Attempt | null;
  tally: { n: number; ok: number };
  practiced: ReadonlySet<string>;
  browse: boolean;
  setBrowse: (v: boolean) => void;
  byConcept: Map<string, GuideSign>;
  cb: LiveCallbacks;
  labelLang: string;
  pack: Pack;
}

export function usePractice({ active, pack, neural, cameraActive }: {
  active: boolean; pack: Pack; neural: NeuralRecognizer | null; cameraActive: boolean;
}): Practice {
  const modelId = signModelId(pack.id);
  const [browse, setBrowse] = useState<boolean>(() => !RECORD_BUILD);
  const [loaded, setLoaded] = useState<{ key: string; signs: GuideSign[] | null; cats: { id: string; vi: string; en: string }[]; meta: ModelMeta | null } | null>(null);
  useEffect(() => {
    if (!active && !neural) return;
    let alive = true;
    // Load the small label file independently so the first sample doesn't wait for ONNX.
    const guidePromise = RECORD_BUILD ? loadRecordingGuide() : loadGuideData();
    void Promise.all([guidePromise.catch(() => null), modelMeta(modelId)]).then(([guide, meta]) => {
      if (alive) {
        setLoaded({
          key: modelId,
          signs: guide?.packs?.[pack.id]?.signs ?? null,
          cats: guide?.cats ?? [],
          meta,
        });
      }
    });
    return () => {
      alive = false;
    };
  }, [active, pack.id, modelId, neural]);

  const meta = neural?.meta.pack === modelId ? neural.meta : loaded?.meta;
  const signs = useMemo(() => {
    if (loaded?.key !== modelId) return null;
    if (RECORD_BUILD) return loaded.signs ?? [];
    if (meta?.pack !== modelId) return [];
    return practiceSigns(loaded.signs, meta.labels).map((s) => {
      const id = !s.mark ? meta?.marks?.signs[s.label] : undefined;
      const m = id ? meta?.marks?.marks[id] : undefined;
      return m ? { ...s, mark: { id: id!, name: m.vi, how: m.how } } : s;
    });
  }, [loaded, modelId, meta]);

  const [marksOnly, setMarksOnlyState] = useState(false);
  const markCount = useMemo(() => signs?.filter((s) => s.mark).length ?? 0, [signs]);
  const list = useMemo(() => (signs ? (marksOnly && markCount ? signs.filter((s) => s.mark) : signs) : []), [signs, marksOnly, markCount]);

  const [saved, setSaved] = useState<Record<string, string>>(readSaved);
  const [practicedMap, setPracticedMap] = useState<Record<string, string[]>>(readPracticed);
  const practiced = useMemo(() => new Set((practicedMap[modelId] ?? []).map(nfc)), [practicedMap, modelId]);
  const target = list.find((s) => s.label === saved[modelId]) ?? list[0] ?? null;
  const index = target ? list.indexOf(target) : -1;

  const pick = useCallback(
    (label: string) => {
      const s = signs?.find((x) => x.label === label);
      if (!s) return;
      if (!s.mark) setMarksOnlyState(false);
      setSaved((m) => {
        const next = { ...m, [modelId]: label };
        try {
          localStorage.setItem(SAVED_KEY, JSON.stringify(next));
        } catch {
          /* private window */
        }
        return next;
      });
    },
    [signs, modelId],
  );
  const move = useCallback(
    (by: number) => {
      if (!list.length) return;
      pick(list[step(Math.max(0, index), by, list.length)].label);
    },
    [list, index, pick],
  );

  const lang = pack.spoken;
  const concept = useCallback((label: string) => conceptForLabel(label, lang), [lang]);
  const byConcept = useMemo(() => {
    // A playback-only label must never replace the meaning of a recognised sign.
    const vocabulary = RECORD_BUILD ? practiceSigns(signs, meta?.labels ?? []) : signs ?? [];
    return new Map(vocabulary.map((s) => [concept(s.label), s]));
  }, [signs, concept, meta]);
  const targetConcept = target ? concept(target.label) : "";

  const [attempt, setAttemptState] = useState<Attempt | null>(null);
  const [tally, setTally] = useState({ target: "", n: 0, ok: 0 });
  const cur = useRef<Attempt | null>(null);
  const pieces = useRef<LiveSign[]>([]);
  const seq = useRef(0);
  const targetRef = useRef(targetConcept);
  const targetLabelRef = useRef(target?.label ?? "");
  targetLabelRef.current = target?.label ?? "";
  const modelIdRef = useRef(modelId);
  modelIdRef.current = modelId;
  const neuralRef = useRef(neural);
  neuralRef.current = neural;
  const setAttempt = (a: Attempt | null) => {
    cur.current = a;
    setAttemptState(a);
  };
  const setAttemptRef = useRef(setAttempt);
  setAttemptRef.current = setAttempt;

  useEffect(() => {
    targetRef.current = targetConcept;
    pieces.current = [];
    setAttemptRef.current(null);
  }, [targetConcept, target?.label, modelId, active, cameraActive, neural]);

  const cb = useMemo<LiveCallbacks>(() => {
    const fresh = (): Attempt => ({ id: ++seq.current, phase: "signing", readings: [], pieces: 0, target: targetRef.current, verdict: null });
    const finish = (id: number, readings: Recognition[]) => {
      const a = cur.current;
      if (!a || a.id !== id) return;
      const verdict = practiceVerdict(readings, a.target);
      setAttemptRef.current({ ...a, phase: "done", readings, verdict });
      if (verdict.kind !== "none" && !verdict.unsure) {
        setTally((t) => {
          const ok = verdict.kind === "right" ? 1 : 0;
          return t.target === a.target ? { target: a.target, n: t.n + 1, ok: t.ok + ok } : { target: a.target, n: 1, ok };
        });
        const label = targetLabelRef.current;
        const mid = modelIdRef.current;
        if (verdict.kind === "right" && label) {
          setPracticedMap((prev) => {
            const curList = prev[mid] ?? [];
            const key = nfc(label);
            if (curList.some((x) => nfc(x) === key)) return prev;
            const next = { ...prev, [mid]: [...curList, key] };
            try {
              localStorage.setItem(PRACTICED_KEY, JSON.stringify(next));
            } catch {
              /* private window */
            }
            return next;
          });
        }
      }
    };
    return {
      onStart: () => {
        const a = cur.current;
        if (!a || a.phase === "done") setAttemptRef.current(fresh());
      },
      onSign: (rec, frames, _body, info) => {
        pieces.current.push({ frames, info, rec });
        const a = cur.current && cur.current.phase !== "done" ? cur.current : fresh();
        setAttemptRef.current({ ...a, readings: [...a.readings, rec], pieces: a.pieces + 1 });
      },
      onUtterance: (frames) => {
        const a = cur.current && cur.current.phase !== "done" ? cur.current : fresh();
        const signs = pieces.current;
        pieces.current = [];
        cur.current = a;
        const nn = neuralRef.current;
        if (signs.length > 1 && nn) {
          setAttemptRef.current({ ...a, phase: "reading" });
          const t0 = signs[0].frames[0].t;
          const t1 = signs[signs.length - 1].frames[signs[signs.length - 1].frames.length - 1].t;
          void nn
            .classify(frames.filter((f) => f.t >= t0 && f.t <= t1))
            .then((r) => finish(a.id, [r]))
            .catch(() => finish(a.id, signs.map((s) => s.rec)));
        } else finish(a.id, signs.map((s) => s.rec));
      },
    };
  }, []);

  return {
    signs,
    cats: loaded?.cats ?? [],
    error: signs && !signs.length
      ? RECORD_BUILD ? "Không đọc được danh mục quay. Hãy kiểm tra huong-dan-quay.json rồi tải lại." : "Không có kí hiệu phù hợp với mô hình."
      : "",
    list,
    target,
    index,
    pick,
    move,
    marksOnly: marksOnly && markCount > 0,
    setMarksOnly: setMarksOnlyState,
    markCount,
    attempt,
    tally: tally.target === targetConcept ? tally : { n: 0, ok: 0 },
    practiced,
    browse,
    setBrowse,
    byConcept,
    cb,
    labelLang: pack.id === "asl" ? "en" : "vi",
    pack,
  };
}

const pct = (p: number) => `${Math.round(p * 100)}%`;

// ======================================================================= TOP vocabulary bar

/** Vocabulary selector bar pinned at the top of the Tập kí practice stage. */
export function PracticeTopBar({ p }: { p: Practice }) {
  return (
    <div className="pr-topbar">
      <button
        type="button"
        className="btn btn-soft btn-sm pr-open-catalog"
        onClick={() => p.setBrowse(true)}
        title="Mở bảng các ô kí hiệu để chọn từ muốn tập"
      >
        <LayoutGrid size={17} aria-hidden />
        <span>Chọn kí hiệu</span>
      </button>
      <div className="pr-stepper" role="group" aria-label="Chuyển kí hiệu">
        <button
          type="button"
          className="btn btn-quiet btn-sm"
          onClick={() => p.move(-1)}
          disabled={p.list.length < 2}
          aria-label="Kí hiệu trước"
          title="Kí hiệu trước"
        >
          <ChevronLeft size={16} aria-hidden />
          <span>Trước</span>
        </button>
        <button
          type="button"
          className="btn btn-quiet btn-sm"
          onClick={() => p.move(1)}
          disabled={p.list.length < 2}
          aria-label="Kí hiệu sau"
          title="Kí hiệu sau"
        >
          <span>Sau</span>
          <ChevronRight size={16} aria-hidden />
        </button>
      </div>
      {p.markCount > 0 && (
        <label className="pr-filter pr-filter-right" title="Động tác thêm">
          <input type="checkbox" checked={p.marksOnly} onChange={(e) => p.setMarksOnly(e.target.checked)} />
          <span className="pr-filter-label">{`Động tác thêm (${p.markCount})`}</span>
          <span className="pr-filter-short" aria-hidden>＋ ({p.markCount})</span>
        </label>
      )}
    </div>
  );
}

// ======================================================================= Reference Video / Guide box (always visible)

/** Reference video / animation box — sits ON TOP in portrait and LEFT in landscape. */
export function PracticeVideoBox({ p }: { p: Practice }) {
  const [prefs, setPrefs] = useState(readPrefs);
  const [showSteps, setShowSteps] = useState(false);
  const [playing, setPlaying] = useState(() => !matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [failed, setFailed] = useState<GuideSign | null>(null);
  const [videoAr, setVideoAr] = useState(16 / 9);
  const videoRef = useRef<HTMLVideoElement>(null);
  const overlayRef = useRef<HTMLCanvasElement>(null);
  const mirrorRef = useRef(prefs.mirror);
  mirrorRef.current = prefs.mirror;
  const s = p.target;
  const forms = s?.forms ?? [];
  const fm = forms[0];
  const recId = s ? recordingId(s) : null;
  const hasVideo = !!s && !!recId && failed !== s;

  useEffect(() => {
    setShowSteps(false);
    setPlaying(!matchMedia("(prefers-reduced-motion: reduce)").matches);
  }, [s]);

  useEffect(() => {
    const v = videoRef.current;
    if (!v || !hasVideo) return;
    const rate = prefs.slow ? 0.5 : 1;
    v.defaultPlaybackRate = rate;
    v.playbackRate = rate;
  }, [hasVideo, recId, prefs.slow]);

  useEffect(() => {
    const v = videoRef.current;
    const cv = overlayRef.current;
    if (!hasVideo || !prefs.skeleton || !v || !cv) return;
    return attachVideoSkeleton(v, cv, () => mirrorRef.current);
  }, [hasVideo, recId, prefs.skeleton]);

  const toggle = (k: keyof GuidePrefs) =>
    setPrefs((v) => {
      const next = { ...v, [k]: !v[k] };
      savePrefs(next);
      return next;
    });

  const st = s && (fm || hasVideo || RECORD_BUILD) ? signSteps(s, fm, hasVideo) : null;
  const other = p.pack.id === "asl" ? "vi" : "en";
  const tr = s ? (p.pack.id === "asl" ? s.vi : s.en) : "";
  const showTr = tr && nfc(tr).toLocaleLowerCase() !== nfc(s!.label).toLocaleLowerCase() ? tr : "";

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      void v.play().catch(() => setPlaying(false));
    } else {
      v.pause();
    }
  };

  return (
    <section className="panel df-box pr-ref-box" aria-label="Video hướng dẫn mẫu">
      <div className="pr-ref-head">
        <div className="pr-ref-title">
          {s && (
            <strong className="pr-ref-name" lang={p.labelLang}>
              {s.label}
            </strong>
          )}
          {showTr && (
            <span className="pr-tr" lang={other}>
              {showTr}
            </span>
          )}
          {s && <span className="pr-count num">{`${p.index + 1}/${p.list.length}`}</span>}
        </div>
        <div className="pr-ref-tools">
          {hasVideo && (
            <>
              <button
                type="button"
                className="btn btn-quiet btn-xs"
                aria-pressed={prefs.mirror}
                onClick={() => toggle("mirror")}
                title="Lật trái phải như nhìn gương, để tập theo"
              >
                <FlipHorizontal2 size={14} aria-hidden />
                <span>Gương</span>
              </button>
              <button
                type="button"
                className="btn btn-quiet btn-xs"
                aria-pressed={prefs.slow}
                onClick={() => toggle("slow")}
                title="Phát chậm một nửa tốc độ để dễ quan sát"
              >
                <Gauge size={14} aria-hidden />
                <span>Chậm 0.5×</span>
              </button>
              {hasVideo && (
                <button
                  type="button"
                  className="btn btn-quiet btn-xs"
                  aria-pressed={prefs.skeleton}
                  onClick={() => toggle("skeleton")}
                  title="Hiện khung xương trên video"
                >
                  <Bone size={14} aria-hidden />
                  <span>Khung xương</span>
                </button>
              )}
              {st && (st.steps.length > 0 || st.mark) && (
                <button
                  type="button"
                  className="btn btn-quiet btn-xs"
                  aria-pressed={showSteps}
                  onClick={() => setShowSteps((v) => !v)}
                  title="Xem mô tả từng bước"
                >
                  <BookOpen size={14} aria-hidden />
                  <span>Hướng dẫn</span>
                </button>
              )}
            </>
          )}
        </div>
      </div>

      <div className="pr-ref-media">
        {!s ? (
          <div className="pr-ref-placeholder">
            {p.error ? <span role="status">{p.error}</span> : <Dots label="đang tải" />}
          </div>
        ) : hasVideo && recId ? (
          <>
            <div className="pr-video-wrap">
              <div className="pr-video-stage">
                <div className="pr-video-frame" style={{ "--vid-ar": String(videoAr) } as CSSProperties}>
                  <video
                    key={recId}
                    ref={videoRef}
                    src={`ki-hieu-vsl/${recId}.mp4`}
                    poster={`ki-hieu-vsl/${recId}-1.jpg`}
                    className={`pr-video-el${prefs.mirror ? " is-mirrored" : ""}`}
                    loop
                    muted
                    playsInline
                    autoPlay={!matchMedia("(prefers-reduced-motion: reduce)").matches}
                    onLoadedMetadata={(e) => {
                      const v = e.currentTarget;
                      if (v.videoWidth > 0 && v.videoHeight > 0) setVideoAr(v.videoWidth / v.videoHeight);
                    }}
                    onPlay={() => setPlaying(true)}
                    onPause={() => setPlaying(false)}
                    onError={() => setFailed(s)}
                    onClick={togglePlay}
                  />
                  {prefs.skeleton && (
                    <canvas ref={overlayRef} className="pr-skel-overlay" aria-hidden />
                  )}
                  <button
                    type="button"
                    className="pr-video-playbtn"
                    onClick={togglePlay}
                    aria-label={`${playing ? "Tạm dừng" : "Phát"} video mẫu ${s.label}`}
                    title={playing ? "Tạm dừng" : "Phát"}
                  >
                    {playing ? <Pause size={15} aria-hidden /> : <Play size={15} aria-hidden />}
                  </button>
                </div>
              </div>
              <div className={`pr-stills-row${prefs.mirror ? " is-mirrored" : ""}`}>
                <figure>
                  <img src={`ki-hieu-vsl/${recId}-1.jpg`} alt={`${s.label} — ① Bắt đầu`} loading="lazy" />
                  <figcaption>① Bắt đầu</figcaption>
                </figure>
                <figure>
                  <img src={`ki-hieu-vsl/${recId}-2.jpg`} alt={`${s.label} — ② Kết thúc`} loading="lazy" />
                  <figcaption>② Kết thúc</figcaption>
                </figure>
              </div>
            </div>
            {showSteps && st && (
              <GuideSheet
                label={s.label}
                labelLang={p.labelLang}
                glossText={showTr}
                otherLang={other}
                st={st}
                recId={recId}
                mirror={prefs.mirror}
                onClose={() => setShowSteps(false)}
              />
            )}
          </>
        ) : st && (st.steps.length || s.note || s.cue) ? (
          <div className="rc-text-guide rc-instructions" tabIndex={0} aria-label={`Cách kí ${s.label}`}>
            <BookOpen size={24} aria-hidden />
            <h3>Hướng dẫn bằng chữ</h3>
            <ol>{(st.steps.length ? st.steps : [s.note || s.cue]).map((line, i) => <li key={i}>{line}</li>)}
              {st.mark && <li>{st.mark}</li>}
            </ol>
            {RECORD_BUILD && <small>Đối chiếu với người kí trước khi quay. Mỗi lượt chỉ làm một động tác.</small>}
          </div>
        ) : (
          <div className="pr-ref-placeholder">
            <PlayCircle size={34} aria-hidden />
            <strong lang={p.labelLang}>{s.label}</strong>
            <span>Chưa có mẫu video offline</span>
          </div>
        )}
      </div>
      {RECORD_BUILD && s && hasVideo && st && (
        <div className="rc-steps" key={s.label} tabIndex={0} aria-label={`Cách kí ${s.label}`}>
          <strong>Theo mẫu video</strong>
          <ol>
            {st.steps.map((line, index) => <li key={index}>{line}</li>)}
            {st.mark && <li>{st.mark}</li>}
          </ol>
        </div>
      )}
    </section>
  );
}

/** Redesigned step-by-step guide sheet anchored cleanly inside the reference panel. */
function GuideSheet({
  label,
  labelLang,
  glossText,
  otherLang,
  st,
  recId,
  mirror,
  onClose,
}: {
  label: string;
  labelLang: string;
  glossText: string;
  otherLang: string;
  st: { steps: string[]; mark: string | null };
  recId: string | null;
  mirror: boolean;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const items = st.steps
    .flatMap((line) => line.split(/(?<=[.!?])\s+/))
    .map((x) => x.trim())
    .filter(Boolean);

  return (
    <div className="pr-guide-backdrop" onClick={onClose}>
      <div className="pr-guide-sheet" role="region" aria-label={`Hướng dẫn kí hiệu ${label}`} onClick={(e) => e.stopPropagation()}>
        <div className="pr-guide-head">
          <div className="pr-guide-titles">
            <h3 lang={labelLang}>{label}</h3>
            {glossText && <span lang={otherLang}>{glossText}</span>}
          </div>
          <button type="button" className="pr-guide-close" onClick={onClose} aria-label="Đóng hướng dẫn" title="Đóng hướng dẫn">
            <X size={18} aria-hidden />
          </button>
        </div>

        <ol className="pr-guide-steps">
          {items.map((text, i) => (
            <li key={i}>
              <span className="pr-guide-step-num num" aria-hidden>{i + 1}</span>
              <span className="pr-guide-step-text" lang="vi">{text}</span>
            </li>
          ))}
        </ol>

        {st.mark && (
          <div className="pr-guide-mark">
            <Hand size={16} aria-hidden />
            <div>
              <strong>Động tác thêm</strong>
              <p lang="vi">{st.mark}</p>
            </div>
          </div>
        )}

        {recId && (
          <div className={`pr-guide-stills${mirror ? " is-mirrored" : ""}`}>
            <figure>
              <img src={`ki-hieu-vsl/${recId}-1.jpg`} alt={`${label} — ① Bắt đầu`} />
              <figcaption>① Bắt đầu</figcaption>
            </figure>
            <figure>
              <img src={`ki-hieu-vsl/${recId}-2.jpg`} alt={`${label} — ② Kết thúc`} />
              <figcaption>② Kết thúc</figcaption>
            </figure>
          </div>
        )}
      </div>
    </div>
  );
}

// ======================================================================= Live result overlay/bar on camera

export function PracticeResult({ p, hasModel }: { p: Practice; hasModel: boolean }) {
  const a = p.attempt;
  const v = a?.phase === "done" ? a.verdict : null;
  const name = (concept: string) => p.byConcept.get(concept)?.label ?? gloss(p.pack, concept);
  const target = p.target;
  if (!hasModel || !a) return null;
  return (
    <div className="pr-result" aria-live="polite">
      {a.phase !== "done" && (
        <p className="df-muted">
          <Dots label="đang đọc" /> {a.phase === "reading" ? "Đang đọc…" : "Đang kí…"}
        </p>
      )}
      {v && v.kind === "none" && <p className="pr-verdict pr-none">Chưa đọc ra kí hiệu</p>}
      {v?.unsure && <p className="pr-verdict pr-none">Chưa chắc chắn. Hãy kí lại.</p>}
      {v && !v.unsure && v.main && target && (
        <div className={`pr-verdict pr-${v.kind}`}>
          {v.kind === "right" ? <CircleCheck size={22} aria-hidden /> : <CircleAlert size={22} aria-hidden />}
          <div className="pr-verdict-text">
            <div className="pr-verdict-line">
              {v.kind === "right" ? (
                <b>Đúng rồi · {pct(v.main.nbest[0].p)}</b>
              ) : (
                <>
                  <b>Đọc thành</b>{" "}
                  <b className="pr-read" lang={p.labelLang}>
                    {name(v.main.nbest[0].concept)}
                  </b>
                </>
              )}
            </div>
          </div>
          {v.kind === "right" && p.list.length > 1 && (
            <button className="btn btn-primary btn-sm pr-next" onClick={() => p.move(1)}>
              Tiếp <ChevronRight size={15} aria-hidden />
            </button>
          )}
        </div>
      )}
    </div>
  );
}
