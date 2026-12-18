// Camera and editable token composition from the v2.1.1 Sign screen.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Camera, CameraOff, SwitchCamera, Eraser, Hand, Send, TriangleAlert, Undo2, Users, X } from "lucide-react";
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

export function CameraBox({ pack, out, camera, beforeCamera, onTranslate, busy, practice }: {
  pack: Pack;
  out: Lang;
  camera: ReturnType<typeof useSignCamera>;
  beforeCamera: () => void;
  onTranslate: (spoken: string, outText: string | null, urgent?: boolean) => Promise<void>;
  busy: boolean;
  practice: Practice | null;
}) {
  const { cam, camOn, startCamera, stopCamera, canvasRef, view, live, neural, issue, loaded, id, localOnly, openingFile, openFile } = camera;
  const picker = useRef<HTMLInputElement>(null);
  const practicing = !!practice;
  const [items, setItems] = useState<Item[]>([]);
  const [pending, setPending] = useState<Recognition | null>(null);
  const [splitting, setSplitting] = useState(false);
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
      setItems((p) => redecode([...p, { id, kind: "sign", concept: alts[0].concept, alts, uncertain }]));
      return id;
    },
    [redecode],
  );

  useEffect(() => {
    if (practice) {
      live.cb = practice.cb;
      return;
    }
    live.cb = {
      onStart: () => {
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
          setItems((p) => [...p, { id: nextId.current++, kind: "number", n: Number(num[1]) }]);
          return;
        }
        if (g && [...g].length === 1 && /\p{Lu}/u.test(g)) {
          entry.plain = false;
          setItems((p) => {
            const last = p[p.length - 1];
            if (last && last.kind === "word" && last.id === -spellId.current) return [...p.slice(0, -1), { ...last, text: last.text + g }];
            spellId.current = nextId.current++;
            return [...p, { id: -spellId.current, kind: "word", text: g }];
          });
          return;
        }
        entry.itemId = addSign(rec.nbest, rec.ambiguous || rec.nbest[0].p < 0.5);
      },
      onUtterance: (frames: FrameObs[], body) => {
        const signs = liveSigns.current;
        liveSigns.current = [];
        const nn = live.neural;
        // The sentence is decided again as a whole (stream.ts): signs split by a pause inside
        // them are joined, a long sign that hid two is cut, a stray movement is dropped.
        if (!nn || !signs.length || signs.some((x) => !x.plain || (x.itemId !== null && fixedIds.current.has(x.itemId)))) return;
        const version = draftVersion.current;
        setSplitting(true);
        void decodeSentence(frames, signs, (c) => nn.classifyMany(c), "R", body)
          .then((dec) => {
            if (version !== draftVersion.current || !changed(signs, dec)) return;
            const ids = new Set(signs.map((x) => x.itemId).filter((x): x is number => x !== null));
            const good = dec.filter((d) => d.rec.nbest.length && !d.rec.rejected);
            setItems((p) => {
              // the user corrected, removed or cleared one of these words meanwhile: keep theirs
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
          })
          .catch(() => undefined)
          .finally(() => setSplitting(false));
      },
    };
  });

  useEffect(() => {
    // Results from an earlier signer, vocabulary or camera session cannot edit a new draft.
    draftVersion.current++;
    liveSigns.current = [];
    setPending(null);
    setSplitting(false);
  }, [camOn, practicing, pack.id, camera.switchId]);
  useEffect(() => {
    fixedIds.current.clear();
    setItems([]);
  }, [pack.id]);

  const src = compose(items, spoken);
  const tgt = compose(items, out);
  const clearDraft = () => {
    draftVersion.current++;
    live.resetSegmenter();
    liveSigns.current = [];
    fixedIds.current.clear();
    setItems([]);
    setPending(null);
  };
  const sendSigned = () => {
    clearDraft();
    void onTranslate(src.text, signTranslation(items, pack.id, out, tgt), src.urgent);
  };
  const setAlt = (id: number, concept: string) => {
    fixedIds.current.add(id);
    setItems((p) =>
      p.map((t) =>
        t.id === id && t.kind === "sign"
          ? { ...t, concept, uncertain: false, alts: [...t.alts.filter((a) => a.concept === concept), ...t.alts.filter((a) => a.concept !== concept)] }
          : t,
      ),
    );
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
          // several people in the picture: a tap on someone makes them the signer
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
              <p role="status">{openingFile ? "Đang mở mô hình…" : issue || (localOnly
                ? `Web chưa có mô hình ${pack.short}. Chọn ${id}.onnx trong models/sign của bản cài v2.1.1.`
                : `${practice ? "Tập kí" : "Kí"} ${pack.short} · ${pack.id === "vsl" ? 131 : 157} kí hiệu`)}</p>
              {!localOnly && (
                <button className="btn btn-primary btn-lg" disabled={openingFile || !!(practice && !practice.target)}
                  onClick={() => { beforeCamera(); startCamera(); }}>
                  <Camera size={20} aria-hidden /> Bật camera
                </button>
              )}
              {!loaded && (localOnly || issue) && (
                <button className="btn btn-primary" disabled={openingFile} onClick={() => picker.current?.click()}>
                  Chọn tệp {id}.onnx
                </button>
              )}
              <input ref={picker} type="file" accept=".onnx" hidden onChange={e => {
                const file = e.currentTarget.files?.[0];
                e.currentTarget.value = "";
                if (file) void openFile(file);
              }} />
              {!issue && <small>Hình ảnh chỉ xử lý trên máy{!loaded && !localOnly && " · Lần đầu tải khoảng 48 MB"}</small>}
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
                <TokenChip key={t.id} t={t} pack={pack} onAlt={setAlt} onRemove={(id) => setItems((p) => p.filter((x) => x.id !== id))} />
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
                <button className="btn btn-ghost btn-sm" onClick={() => setItems((p) => p.slice(0, -1))}>
                  <Undo2 size={16} aria-hidden /> Bỏ cuối
                </button>
                <button className="btn btn-ghost btn-sm" onClick={clearDraft}>
                  <Eraser size={16} aria-hidden /> Xóa
                </button>
                <button className="btn btn-primary" onClick={sendSigned} disabled={busy || splitting || src.text.length > 500}>
                  <Send size={18} aria-hidden /> Dịch
                </button>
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
