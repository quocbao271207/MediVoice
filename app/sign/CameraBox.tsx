// Camera and auto-translated token composition for VSL (QR web edition).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Camera, CameraOff, SwitchCamera, Eraser, Hand, TriangleAlert, Undo2, Users, X } from "lucide-react";
import { Dots, toast } from "../ui";
import { type Practice, PracticeResult } from "../screens/SignPractice";
import { type Token, compose, spell } from "./compose.ts";
import { signTranslation } from "./signTranslation";
import { decodeSigns, phrasePrior } from "./decoder.ts";
import { CONCEPT, CONCEPTS, type Lang, type Pack, gloss } from "./lexicon.ts";
import type { LiveView } from "./live.ts";
import { type LiveSign, changed, decodeSentence } from "./stream.ts";
import type { Candidate, FrameObs, Recognition } from "./types.ts";
import type { useSignCamera } from "./useSignCamera.ts";

type Item = Token & { id: number };
const AUTO_FLUSH_MS = 1800;

export function CameraBox({ pack, out, camera, beforeCamera, onTranslate, onDraftChange, busy, practice }: {
  pack: Pack;
  out: Lang;
  camera: ReturnType<typeof useSignCamera>;
  beforeCamera: () => void;
  onTranslate: (spoken: string, outText: string | null, urgent?: boolean) => Promise<void>;
  onDraftChange?: (text: string) => void;
  busy: boolean;
  practice: Practice | null;
}) {
  const { cam, camOn, startCamera, stopCamera, canvasRef, view, live, neural, issue, loaded } = camera;
  const practicing = !!practice;
  const [items, setItems] = useState<Item[]>([]);
  const [pending, setPending] = useState<Recognition | null>(null);
  const [splitting, setSplitting] = useState(false);

  const itemsRef = useRef<Item[]>([]);
  const outRef = useRef(out);
  const busyRef = useRef(busy);
  const onTranslateRef = useRef(onTranslate);
  const onDraftChangeRef = useRef(onDraftChange);
  const splittingRef = useRef(false);
  const autoFlushTimer = useRef<number | undefined>(undefined);

  outRef.current = out;
  busyRef.current = busy;
  onTranslateRef.current = onTranslate;
  onDraftChangeRef.current = onDraftChange;

  const updateItems = useCallback((updater: (prev: Item[]) => Item[]): Item[] => {
    const next = updater(itemsRef.current);
    itemsRef.current = next;
    setItems(next);
    return next;
  }, []);

  const nextId = useRef(1);
  const spellId = useRef(0);
  /** Signs of the open sentence and the token each one produced (null: none, or not a word). */
  const liveSigns = useRef<(LiveSign & { itemId: number | null; plain: boolean })[]>([]);
  /** Tokens the user corrected by hand are never re-decided. */
  const fixedIds = useRef(new Set<number>());
  const draftVersion = useRef(0);
  const prior = useMemo(() => phrasePrior(CONCEPTS.length), []);
  const spoken = pack.spoken;

  const redecode = useCallback(
    (list: Item[]): Item[] => {
      const signs = list.filter((t): t is Item & { kind: "sign" } => t.kind === "sign");
      if (signs.length < 2) return list;
      const best = decodeSigns(signs, prior, fixedIds.current);
      let k = 0;
      return list.map((t) => (t.kind !== "sign" ? t : { ...t, concept: best[k++] || t.concept }));
    },
    [prior],
  );
  const addSign = useCallback(
    (alts: Candidate[], uncertain: boolean, confirmed = false): number => {
      const id = nextId.current++;
      if (confirmed) fixedIds.current.add(id);
      updateItems((p) => redecode([...p, { id, kind: "sign", concept: alts[0].concept, alts, uncertain }]));
      return id;
    },
    [redecode, updateItems],
  );

  const clearTimer = useCallback(() => {
    if (autoFlushTimer.current !== undefined) {
      window.clearTimeout(autoFlushTimer.current);
      autoFlushTimer.current = undefined;
    }
  }, []);

  const clearDraft = useCallback((resetSegmenter = true) => {
    clearTimer();
    draftVersion.current++;
    if (resetSegmenter) live.resetSegmenter();
    liveSigns.current = [];
    fixedIds.current.clear();
    itemsRef.current = [];
    setItems([]);
    setPending(null);
  }, [clearTimer, live]);

  const flushDraftRef = useRef<(candidateItems?: Item[]) => void>(() => {});
  const scheduleAutoFlush = useCallback((delay = AUTO_FLUSH_MS) => {
    clearTimer();
    autoFlushTimer.current = window.setTimeout(() => {
      autoFlushTimer.current = undefined;
      if (!splittingRef.current) flushDraftRef.current();
    }, delay);
  }, [clearTimer]);

  const flushDraft = useCallback((candidateItems?: Item[]) => {
    clearTimer();
    const list = candidateItems ?? itemsRef.current;
    if (!list.length) return;
    if (busyRef.current) {
      autoFlushTimer.current = window.setTimeout(() => {
        autoFlushTimer.current = undefined;
        flushDraftRef.current();
      }, 300);
      return;
    }
    const composedSrc = compose(list, spoken);
    const composedTgt = compose(list, outRef.current);
    if (!composedSrc.text || composedSrc.text.length > 500) return;
    clearDraft(true);
    onDraftChangeRef.current?.("");
    void onTranslateRef.current(
      composedSrc.text,
      signTranslation(list, pack.id, outRef.current, composedTgt),
      composedSrc.urgent,
    );
  }, [clearDraft, clearTimer, pack.id, spoken]);

  flushDraftRef.current = flushDraft;

  useEffect(() => {
    if (practice) {
      live.cb = practice.cb;
      return;
    }
    live.cb = {
      onStart: () => {
        clearTimer();
        setPending(null);
      },
      onSign: (rec, frames, _body, info) => {
        const entry = { frames, info, rec, itemId: null as number | null, plain: true };
        liveSigns.current.push(entry);
        if (!rec.nbest.length || rec.rejected) {
          setPending(rec);
          return;
        }
        setPending(null);
        const g = rec.nbest[0].concept.startsWith("g:") ? rec.nbest[0].concept.slice(2) : "";
        const num = /^(?:Số )?(\d+)$/i.exec(g);
        if (num) {
          entry.plain = false;
          updateItems((p) => [...p, { id: nextId.current++, kind: "number", n: Number(num[1]) }]);
          scheduleAutoFlush();
          return;
        }
        if (g && [...g].length === 1 && /\p{Lu}/u.test(g)) {
          entry.plain = false;
          updateItems((p) => {
            const last = p[p.length - 1];
            if (last && last.kind === "word" && last.id === -spellId.current) return [...p.slice(0, -1), { ...last, text: last.text + g }];
            spellId.current = nextId.current++;
            return [...p, { id: -spellId.current, kind: "word", text: g }];
          });
          scheduleAutoFlush();
          return;
        }
        entry.itemId = addSign(rec.nbest, rec.ambiguous || rec.nbest[0].p < 0.5);
        scheduleAutoFlush();
      },
      onUtterance: (frames: FrameObs[], body) => {
        clearTimer();
        const signs = liveSigns.current;
        liveSigns.current = [];
        const nn = live.neural;
        if (!nn || !signs.length || signs.some((x) => !x.plain || (x.itemId !== null && fixedIds.current.has(x.itemId)))) {
          flushDraft();
          return;
        }
        const version = draftVersion.current;
        splittingRef.current = true;
        setSplitting(true);
        void decodeSentence(frames, signs, (c) => nn.classifyMany(c), "R", body)
          .then((dec) => {
            if (version !== draftVersion.current) return;
            let finalList = itemsRef.current;
            if (changed(signs, dec)) {
              const ids = new Set(signs.map((x) => x.itemId).filter((x): x is number => x !== null));
              const good = dec.filter((d) => d.rec.nbest.length && !d.rec.rejected);
              finalList = updateItems((p) => {
                const present = new Set(p.map((t) => t.id));
                if ([...ids].some((id) => !present.has(id) || fixedIds.current.has(id))) return p;
                let at = p.findIndex((t) => ids.has(t.id));
                if (at < 0) at = p.length;
                const rest = p.filter((t) => !ids.has(t.id));
                const fresh = good.map((d) => ({
                  id: nextId.current++,
                  kind: "sign" as const,
                  concept: d.rec.nbest[0].concept,
                  alts: d.rec.nbest,
                  uncertain: d.rec.ambiguous || d.rec.nbest[0].p < 0.5,
                }));
                return redecode([...rest.slice(0, at), ...fresh, ...rest.slice(at)]);
              });
            }
            flushDraft(finalList);
          })
          .catch(() => {
            if (version === draftVersion.current) flushDraft();
          })
          .finally(() => {
            splittingRef.current = false;
            setSplitting(false);
          });
      },
    };
  });

  useEffect(() => {
    clearTimer();
    draftVersion.current++;
    liveSigns.current = [];
    setPending(null);
    splittingRef.current = false;
    setSplitting(false);
  }, [camOn, practicing, pack.id, camera.switchId, clearTimer]);

  useEffect(() => {
    fixedIds.current.clear();
    itemsRef.current = [];
    setItems([]);
  }, [pack.id]);

  useEffect(() => () => {
    clearTimer();
    onDraftChangeRef.current?.("");
  }, [clearTimer]);

  const src = compose(items, spoken);
  useEffect(() => {
    onDraftChangeRef.current?.(practicing ? "" : src.text);
  }, [practicing, src.text]);

  const setAlt = (id: number, concept: string) => {
    fixedIds.current.add(id);
    updateItems((p) =>
      p.map((t) =>
        t.id === id && t.kind === "sign"
          ? { ...t, concept, uncertain: false, alts: [...t.alts.filter((a) => a.concept === concept), ...t.alts.filter((a) => a.concept !== concept)] }
          : t,
      ),
    );
    scheduleAutoFlush();
  };

  const framing: Record<LiveView["framing"], string> = {
    ok: "",
    off: "",
    "no-hands": "Giơ tay lên ngang ngực để kí",
    "no-body": "Lùi lại để thấy cả đầu và hai vai",
    "too-close": "Hơi gần quá, lùi lại một chút",
    "too-far": "Hơi xa quá, lại gần hơn",
  };
  const hint = camOn && view.running ? framing[view.framing] : "";

  return (
    <section className={`panel df-box df-cambox${camOn ? " df-active" : ""}`} aria-label="Camera kí hiệu">
      <div
        className="viewport df-cam"
        onClick={(e) => {
          if (!view.running || view.people < 2) return;
          const r = e.currentTarget.getBoundingClientRect();
          if (!live.lockAtCanvas(e.clientX - r.left, e.clientY - r.top, r.width, r.height)) toast("Chạm vào người đang kí (thân người, không phải nền).");
        }}
      >
        <video className={cam.actualFacing === "user" ? "camera-feed mirror" : "camera-feed"} ref={cam.videoRef} hidden={!camOn} muted playsInline aria-label="Hình camera" />
        <canvas ref={canvasRef} className="sg-overlay" aria-hidden />
        {!camOn && (
          <div className="viewport-msg">
            <div>
              {issue ? <TriangleAlert size={32} aria-hidden /> : <Hand size={44} aria-hidden />}
              <p role="status">{issue || `${practice ? "Tập kí" : "Kí"} VSL · 131 kí hiệu`}</p>
              <button className="btn btn-primary btn-lg" disabled={!!(practice && !practice.target)}
                onClick={() => { beforeCamera(); startCamera(); }}>
                <Camera size={20} aria-hidden /> {issue ? "Thử bật lại camera" : "Bật camera"}
              </button>
              {!issue && <small>Hình ảnh chỉ xử lý trên máy{!loaded && " · Lần đầu tải khoảng 48 MB"}</small>}
            </div>
          </div>
        )}
        {camOn && (cam.state !== "on" || !neural || view.loading) && (
          <div className="viewport-msg" role="status">
            <div>
              <Dots label="đang mở" />
              <p>{cam.state !== "on" ? "Đang mở camera…" : !neural
                ? `Đang nạp mô hình ${pack.short}…` : "Đang nạp bộ nhận diện tay và tư thế…"}</p>
            </div>
          </div>
        )}
        {hint && <div className="df-hint">{hint}</div>}
        {camOn && view.running && view.people > 1 && (
          <div className="df-crowd" role="status">
            <Users size={16} aria-hidden />
            <span>
              {view.people} người trong hình · {view.locked ? "đang theo người đã chọn" : "đang theo người kí gần, ở giữa"}
              {!view.locked && <small> · chạm vào người kí để chọn</small>}
            </span>
            {view.locked && (
              <button
                className="btn btn-ghost btn-sm"
                onClick={(e) => {
                  e.stopPropagation();
                  live.unlock();
                }}
              >
                Tự chọn lại
              </button>
            )}
          </div>
        )}
        {camOn && view.running && view.phase !== "idle" && (
          <div className="df-signing" aria-live="polite">
            <i className="rec-dot" aria-hidden /> Đang kí…
          </div>
        )}
        {camOn && (
          <>
            <button className="df-camoff booth-flip" disabled={cam.state !== "on"}
              onClick={e => { e.stopPropagation(); camera.switchCamera(); }}
              aria-label={cam.actualFacing === "user" ? "Chuyển sang camera sau" : "Chuyển sang camera trước"}>
              <SwitchCamera size={21} aria-hidden />
            </button>
            <button className="df-camoff" onClick={e => { e.stopPropagation(); stopCamera(); }} aria-label="Tắt camera" title="Tắt camera">
              <CameraOff size={18} aria-hidden />
            </button>
          </>
        )}
      </div>

      {practice ? (
        <PracticeResult p={practice} hasModel={!!neural} />
      ) : (
        <>
          {(items.length > 0 || splitting) && (
            <div className="df-tokens" aria-live="polite">
              {splitting && (
                <span className="df-muted">
                  <Dots label="đang tách" /> Đang tách câu…
                </span>
              )}
              {items.map((t) => (
                <TokenChip key={t.id} t={t} pack={pack} onAlt={setAlt} onRemove={(id) => {
                  const next = updateItems((p) => p.filter((x) => x.id !== id));
                  if (next.length) scheduleAutoFlush();
                  else clearTimer();
                }} />
              ))}
            </div>
          )}
          {pending && pending.nbest.length > 0 && (
            <div className="df-pending">
              <span>Chưa chắc. Chọn từ đúng hoặc kí lại.</span>
              {pending.nbest.slice(0, 3).map((c) => (
                <button key={c.concept} className="btn btn-quiet btn-sm" onClick={() => {
                  draftVersion.current++;
                  const id = addSign([c, ...pending.nbest.filter((x) => x !== c)], false, true);
                  const entry = liveSigns.current.find((s) => s.rec === pending);
                  if (entry) entry.itemId = id;
                  setPending(null);
                  scheduleAutoFlush(1200);
                }}>
                  {gloss(pack, c.concept)}
                </button>
              ))}
              <button className="btn btn-ghost btn-sm" onClick={() => setPending(null)}>
                Kí lại
              </button>
            </div>
          )}
          {src.text.length > 500 && <p role="status">Hãy rút ngắn câu xuống 500 kí tự trước khi dịch.</p>}
          {src.text && (
            <div className="df-compose">
              <div className="df-compose-text" lang={spoken}>
                {src.text}
              </div>
              <div className="df-compose-actions">
                <button className="btn btn-ghost btn-sm" onClick={() => {
                  const next = updateItems((p) => p.slice(0, -1));
                  if (next.length) scheduleAutoFlush();
                  else clearTimer();
                }}>
                  <Undo2 size={16} aria-hidden /> Bỏ cuối
                </button>
                <button className="btn btn-ghost btn-sm" onClick={() => clearDraft(true)}>
                  <Eraser size={16} aria-hidden /> Xóa
                </button>
                <span className="df-auto-hint">Tự dịch khi dừng tay…</span>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function TokenChip({ t, pack, onAlt, onRemove }: { t: Item; pack: Pack; onAlt: (id: number, c: string) => void; onRemove: (id: number) => void }) {
  const [open, setOpen] = useState(false);
  if (t.kind === "sign") {
    const urgent = CONCEPT[t.concept]?.urgent;
    return (
      <span className={`df-token${t.uncertain ? " df-token-unsure" : ""}${urgent ? " df-token-urgent" : ""}`}>
        <button className="df-token-main" onClick={() => setOpen((o) => !o)} aria-expanded={open} title="Chọn kí hiệu khác">
          {gloss(pack, t.concept)}
        </button>
        <button className="df-token-x" onClick={() => onRemove(t.id)} aria-label="Bỏ kí hiệu này">
          <X size={14} aria-hidden />
        </button>
        {open && (
          <span className="df-alts" role="menu">
            {t.alts.slice(0, 5).map((a) => (
              <button key={a.concept} role="menuitem" aria-current={a.concept === t.concept} onClick={() => (onAlt(t.id, a.concept), setOpen(false))}>
                {gloss(pack, a.concept)} <small>{Math.round(a.p * 100)}%</small>
              </button>
            ))}
          </span>
        )}
      </span>
    );
  }
  const text = t.kind === "word" ? spell([...t.text]) : t.kind === "number" ? String(t.n) : `${t.n}/10`;
  return (
    <span className="df-token df-token-plain">
      <span className="df-token-main">{text}</span>
      <button className="df-token-x" onClick={() => onRemove(t.id)} aria-label="Bỏ">
        <X size={14} aria-hidden />
      </button>
    </span>
  );
}
