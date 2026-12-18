import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Camera, CameraOff, Check, ChevronDown, Eraser, Globe, Hand, Send, Siren, SwitchCamera, TriangleAlert, Undo2, Users, Volume2, X } from "lucide-react";
import { LANG_VI, post, type Snapshot, type Turn } from "../api";
import { Dots, SafetyLine, act, toast } from "../ui";
import { useCamera } from "../health/camera";
import { type Token, compose, spell } from "../sign/compose.ts";
import { decodeSigns, phrasePrior } from "../sign/decoder.ts";
import { CONCEPT, CONCEPTS, LANGS, type Lang, type Pack, gloss, packById } from "../sign/lexicon.ts";
import { type LiveView, SignLive } from "../sign/live.ts";
import type { NeuralRecognizer } from "../sign/neural.ts";
import { loadModel, signModelId } from "../sign/models.ts";
import { signStatus, type SignStatus } from "../sign/store.ts";
import { directSignText, route } from "../sign/text.ts";
import { type LiveSign, changed, decodeSentence } from "../sign/stream.ts";
import type { Candidate, FrameObs, Recognition } from "../sign/types.ts";
import "../sign/sign.css";
import { type Practice, PracticeResult, PracticeTopBar, PracticeVideoBox, usePractice } from "./SignPractice";
import { PracticeBlockCatalog } from "./SignPracticeCatalog";
import { SignReverse } from "./SignReverse";
import { RecordBar } from "./SignRecord";
import { RecordCatalog } from "./SignRecordCatalog";
import { RECORD_BUILD } from "../sign/recorder.ts";

/** The two sign languages this screen serves (trained models). */
const SIGN_PACKS = ["vsl", "asl"] as const;
type SignPack = (typeof SIGN_PACKS)[number];
/** Giao tiếp: sign -> text. Nói -> Kí: speech/text -> Khôi's sign video. Tập kí: block selector + practice. */
const SIGN_MODES = ["talk", "reverse", "practice"] as const;
type Mode = (typeof SIGN_MODES)[number];
const LANG_SHORT_VI: Record<Lang, string> = { vi: "Việt", en: "Anh", zh: "Trung", ko: "Hàn" };

type Item = Token & { id: number };

/** One card of the conversation. Pipeline turns are rendered from the live history. */
type FeedEntry =
  | { k: "turn"; id: number; requestId: number }
  | { k: "local"; id: number; time: string; text: string; lang: Lang; source?: string; sourceLang?: Lang; urgent?: boolean; note?: string }
  | { k: "pending"; id: number; text: string; from: Lang; to: Lang };
type NewEntry =
  | { k: "local"; text: string; lang: Lang; source?: string; sourceLang?: Lang; urgent?: boolean; note?: string }
  | { k: "pending"; text: string; from: Lang; to: Lang };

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

function useLiveController(): { live: SignLive; view: LiveView } {
  const ref = useRef<SignLive | null>(null);
  if (!ref.current) ref.current = new SignLive();
  const live = ref.current;
  const [view, setView] = useState<LiveView>(live.view);
  useEffect(() => {
    const id = window.setInterval(() => {
      setView((v) => {
        const n = live.view;
        return v.running === n.running && v.loading === n.loading && v.error === n.error && v.framing === n.framing && v.phase === n.phase && v.engine === n.engine &&
          v.people === n.people && v.locked === n.locked
          ? v
          : { ...n };
      });
    }, 120);
    return () => {
      window.clearInterval(id);
      live.dispose();
    };
  }, [live]);
  return { live, view };
}

export function SignScreen({ snap, history }: { snap: Snapshot; history: Turn[] }) {
  const [packId, setPackId] = useState<SignPack>(() => saved("mv.sign.pack", SIGN_PACKS, "vsl"));
  const pack = packById(packId);
  const [out, setOut] = useState<Lang>(() => saved<Lang>("mv.sign.out", LANGS, "vi"));
  const [camOn, setCamOn] = useState(false);
  const [takeBusy, setTakeBusy] = useState(false);
  const [status, setStatus] = useState<SignStatus | null>(null);
  const [recognizer, setRecognizer] = useState<NeuralRecognizer | null>(null);
  const [modelFailed, setModelFailed] = useState(false);
  const [facing, setFacing] = useState<"user" | "environment">("user");
  const [mirror, setMirror] = useState(true);
  const previousCamera = useRef<{ id?: string; front: boolean } | null>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const cam = useCamera(camOn, facing);
  const { live, view } = useLiveController();
  const spoken = pack.spoken;

  // the Quay kí hiệu build (sign/recorder.ts) is for recording takes: it opens in Tập kí
  const [mode, setMode] = useState<Mode>(() => (RECORD_BUILD ? "practice" : saved("mv.sign.mode", SIGN_MODES, "talk")));
  const [outOpen, setOutOpen] = useState(false);
  const outMenuRef = useRef<HTMLDivElement>(null);
  useEffect(() => remember("mv.sign.pack", packId), [packId]);
  useEffect(() => remember("mv.sign.out", out), [out]);
  useEffect(() => {
    if (!RECORD_BUILD) remember("mv.sign.mode", mode);
  }, [mode]);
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
  useEffect(() => {
    if (!outOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOutOpen(false);
    };
    const onDown = (e: PointerEvent) => {
      if (!outMenuRef.current?.contains(e.target as Node)) setOutOpen(false);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [outOpen]);
  useEffect(() => {
    if (mode !== "talk") setOutOpen(false);
  }, [mode]);
  useEffect(() => {
    void act(signStatus).then((s) => s && setStatus(s));
  }, []);

  const modelId = signModelId(packId);
  const installed = !!status?.models?.includes(modelId);
  const neural = recognizer?.meta.pack === modelId ? recognizer : null;
  useEffect(() => {
    setRecognizer(null);
    setModelFailed(false);
    if (!installed) {
      setCamOn(false);
      return;
    }
    let alive = true;
    loadModel(modelId, spoken)
      .then((m) => {
        if (!alive) return;
        if (!m) throw new Error("Không có dữ liệu mô hình.");
        setRecognizer(m);
      })
      .catch((e) => {
        if (!alive) return;
        setCamOn(false);
        setModelFailed(true);
        toast(`Không nạp được model ${pack.short}: ${e instanceof Error ? e.message : e}`);
      });
    return () => {
      alive = false;
    };
  }, [modelId, installed, spoken, pack.short]);

  useEffect(() => {
    live.canvas = canvasRef.current;
    live.setSource(() => cam.frame());
  });
  useEffect(() => {
    live.mode = "words";
    live.classifier = null;
    live.neural = neural;
    live.resetSegmenter();
  }, [live, neural]);
  // The camera hook stops the previous stream before requesting the next one.
  // A browser can return the same physical camera despite a new facing preference.
  const switchCamera = () => {
    if (cam.board || cam.state !== "on") return;
    const stream = cam.videoRef.current?.srcObject as MediaStream | null;
    previousCamera.current = { id: stream?.getVideoTracks()[0]?.getSettings?.().deviceId, front: mirror };
    live.stop();
    setFacing((current) => current === "user" ? "environment" : "user");
  };
  useEffect(() => {
    const previous = previousCamera.current;
    if (!camOn || cam.state !== "on") {
      live.stop();
      if (!camOn) previousCamera.current = null;
      if (camOn && cam.state === "error" && previous) {
        previousCamera.current = null;
        toast(cam.error);
        setFacing(previous.front ? "user" : "environment");
      }
      return;
    }
    const stream = cam.videoRef.current?.srcObject as MediaStream | null;
    const settings = stream?.getVideoTracks()[0]?.getSettings?.();
    const sameCamera = previous?.id && settings?.deviceId === previous.id;
    const front = cam.board || (sameCamera ? previous.front : (settings?.facingMode || facing) !== "environment");
    if (previous && front === previous.front) toast("Máy chỉ mở được camera hiện tại.");
    previousCamera.current = null;
    live.mirror = front;
    setMirror(front);
    void live.start(true, cam.board);
  }, [camOn, cam.state, cam.error, cam.board, cam.videoRef, live]);
  const practice = usePractice({ active: mode === "practice", pack, neural, cameraActive: cam.state === "on" });
  const practiceLabel = mode === "practice" ? practice.target?.label : undefined;
  const browsingPractice = mode === "practice" && practice.browse;
  // Turn camera off when entering reverse mode or browsing the Tập kí block catalog.
  useEffect(() => {
    if (mode === "reverse" || browsingPractice) setCamOn(false);
  }, [mode, browsingPractice]);
  // A pending classification belongs only to the mode, pack and target that started it.
  useEffect(() => live.resetSegmenter(), [live, mode, packId, practiceLabel]);

  // ------------------------------------------------------------------ conversation
  const [feed, setFeed] = useState<FeedEntry[]>([]);
  const nextId = useRef(1);
  const seen = useRef<number>(history.length ? history[history.length - 1].request_id : 0);
  const push = useCallback((e: NewEntry) => {
    const time = clockNow();
    const id = nextId.current++;
    setFeed((f) => [...f, { ...e, id, time } as FeedEntry].slice(-120));
    return id;
  }, []);

  // Only fulfill requests that originated from a signed draft in this screen.
  useEffect(() => {
    const fresh = history.filter((t) => t.request_id > seen.current);
    if (!fresh.length) return;
    seen.current = fresh[fresh.length - 1].request_id;
    setFeed((f) => {
      let next = f;
      for (const t of fresh) {
        const pending = next.findIndex((e) => e.k === "pending" && e.from === t.source_lang && e.to === t.target_lang && e.text.trim() === t.source_text.trim());
        if (pending < 0) continue;
        const entry: FeedEntry = { k: "turn", id: nextId.current++, requestId: t.request_id };
        next = [...next.slice(0, pending), entry, ...next.slice(pending + 1)];
      }
      return next.slice(-120);
    });
  }, [history]);

  const r = route(pack, out);

  /** Use the local vocabulary first. Only send an unresolved sentence to the translation pipeline. */
  const sendSignedText = useCallback(
    async (textSpoken: string, textOut: string | null, urgent = false) => {
      if (!textSpoken.trim()) return;
      if (r.kind === "speak") {
        push({ k: "local", text: textSpoken, lang: spoken, urgent });
        return;
      }
      if (textOut) {
        push({ k: "local", text: textOut, lang: out, source: textSpoken, sourceLang: spoken, urgent });
        return;
      }
      if (r.kind === "pipeline") {
        const id = push({ k: "pending", text: textSpoken, from: spoken, to: out });
        const submitted = await act(async () => {
          if (snap.pair !== r.pair) await post("/api/translate/pair", { pair: r.pair });
          if (snap.direction !== r.direction) await post("/api/translate/direction", { direction: r.direction });
          return post("/api/translate/text", { text: textSpoken, auto_play: false });
        });
        if (!submitted?.ok) {
          const failed: FeedEntry = { id, k: "local", text: textSpoken, lang: spoken, time: clockNow(), note: "Không dịch được câu này." };
          setFeed((rows) => rows.map((row) => row.id === id && row.k === "pending" ? failed : row));
        }
        return;
      }
      push({ k: "local", text: textSpoken, lang: spoken, note: `chưa dịch được sang tiếng ${LANG_SHORT_VI[out]}` });
    },
    [r, push, spoken, out, snap.pair, snap.direction],
  );

  const pageClass = `page deaf${RECORD_BUILD ? " rc-studio" : ""}${
    mode === "practice"
      ? ` df-practicing${practice.browse ? " df-browsing" : ""}`
      : mode === "reverse"
        ? " df-reversing"
        : ""
  }`;

  return (
    <div className={pageClass}>
      <header className="df-head">
        <div className="df-head-left">
          <h1 className="page-title">{RECORD_BUILD ? "Quay kí hiệu" : "Dịch ngôn ngữ kí hiệu"}</h1>
        </div>

        <div className="segmented segmented-sm df-mode" role="radiogroup" aria-label="Chế độ">
          {(
            [
              ["talk", "Giao tiếp", "Kí trước camera để dịch thành chữ"],
              ["reverse", "Chữ → Kí", "Gõ tiếng Việt, tiếng Anh hoặc nói tiếng Việt để xem kí hiệu"],
              ["practice", "Tập kí", "Chọn kí hiệu theo ô, xem video mẫu và tập kí trước camera"],
            ] as const
          ).map(([m, label, title]) => (
            <button key={m} disabled={takeBusy} role="radio" aria-checked={mode === m} aria-pressed={mode === m} onClick={() => setMode(m)} title={title}>
              {RECORD_BUILD && m === "practice" ? "Quay" : label}
            </button>
          ))}
        </div>

        <div className="df-head-right">
          {RECORD_BUILD && mode === "practice" && (
            <select className="rc-pack" value={pack.id} disabled={takeBusy} aria-label="Ngôn ngữ quay"
              onChange={(e) => setPackId(e.target.value === "asl" ? "asl" : "vsl")}>
              <option value="vsl">VSL · Việt Nam</option>
              <option value="asl">ASL · Mỹ</option>
            </select>
          )}
          {mode === "talk" && (
            <div className="df-out-menu" ref={outMenuRef}>
              <button
                type="button"
                className="df-out-pill"
                aria-haspopup="menu"
                aria-expanded={outOpen}
                aria-label="Ngôn ngữ đầu ra"
                title="Ngôn ngữ đầu ra"
                onClick={() => setOutOpen((open) => !open)}
              >
                <Globe size={15} aria-hidden />
                <span>{LANG_SHORT_VI[out]}</span>
                <ChevronDown size={14} aria-hidden />
              </button>
              {outOpen && (
                <div className="df-popover-menu" role="menu" aria-label="Ngôn ngữ đầu ra">
                  {LANGS.map((l) => (
                    <button
                      key={l}
                      type="button"
                      role="menuitemradio"
                      aria-checked={out === l}
                      className={`df-popover-item${out === l ? " is-active" : ""}`}
                      onClick={() => {
                        setOut(l);
                        setOutOpen(false);
                      }}
                    >
                      <span>{LANG_VI[l]}</span>
                      {out === l && <Check size={14} aria-hidden />}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </header>

      <div className="df-body">
        {mode === "reverse" ? (
          <SignReverse />
        ) : browsingPractice ? (
          <PracticeBlockCatalog p={practice} onEnterStage={() => practice.setBrowse(false)} />
        ) : (
          <>
            {mode === "practice" && (RECORD_BUILD
              ? <RecordCatalog key={pack.id} p={practice} busy={takeBusy} />
              : <PracticeTopBar p={practice} />)}

            <div className={mode === "practice" ? "pr-dual-stage" : "df-top"}>
              {mode === "practice" && <PracticeVideoBox p={practice} />}
              <CameraBox
                pack={pack}
                out={out}
                cam={cam}
                camOn={camOn}
                mirror={mirror}
                switchCamera={switchCamera}
                vocabulary={practice.byConcept}
                startCamera={() => setCamOn(true)}
                stopCamera={() => setCamOn(false)}
                canvasRef={canvasRef}
                view={view}
                live={live}
                modelLoading={installed && !modelFailed && !neural}
                neural={neural}
                sendSignedText={sendSignedText}
                busy={snap.busy || snap.recording.active || snap.continuous.active}
                practice={mode === "practice" ? practice : null}
                setTakeBusy={setTakeBusy}
              />
              {mode === "talk" && <Feed feed={feed} history={history} />}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

// ======================================================================= camera box

function CameraBox({
  pack,
  out,
  cam,
  camOn,
  mirror,
  switchCamera,
  vocabulary,
  startCamera,
  stopCamera,
  canvasRef,
  view,
  live,
  modelLoading,
  neural,
  sendSignedText,
  busy,
  practice,
  setTakeBusy,
}: {
  pack: Pack;
  out: Lang;
  cam: ReturnType<typeof useCamera>;
  camOn: boolean;
  mirror: boolean;
  switchCamera: () => void;
  vocabulary: Practice["byConcept"];
  startCamera: () => void;
  stopCamera: () => void;
  canvasRef: React.RefObject<HTMLCanvasElement | null>;
  view: LiveView;
  live: SignLive;
  modelLoading: boolean;
  /** The loaded recogniser (the record build reads each take with it). */
  neural: NeuralRecognizer | null;
  sendSignedText: (spoken: string, outText: string | null, urgent?: boolean) => Promise<void>;
  busy: boolean;
  /** Tập kí: the camera reads one sign at a time for the practice panel instead of composing. */
  practice: Practice | null;
  setTakeBusy: (busy: boolean) => void;
}) {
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
      live.cb = RECORD_BUILD ? {} : practice.cb;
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

  // Keep committed tokens across a camera switch, never append partial results
  // from the old camera to a new utterance.
  useEffect(() => {
    draftVersion.current++;
    liveSigns.current = [];
    setPending(null);
    setSplitting(false);
  }, [cam.state, practicing, pack.id]);
  useEffect(() => {
    fixedIds.current.clear();
    setItems([]);
  }, [pack.id]);

  const src = compose(items, spoken);
  const clearDraft = () => {
    draftVersion.current++;
    live.resetSegmenter();
    liveSigns.current = [];
    fixedIds.current.clear();
    setItems([]);
    setPending(null);
  };
  const sendSigned = () => {
    const target = directSignText(items, out, vocabulary);
    clearDraft();
    void sendSignedText(src.text, target, src.urgent);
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
  const hint = view.running ? framing[view.framing] : "";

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
        <video className={mirror ? "camera-feed mirror" : "camera-feed"} ref={cam.videoRef} hidden={cam.board || !camOn} muted playsInline aria-label="Hình camera" />
        <img className="camera-feed mirror" ref={cam.imageRef} hidden={!cam.board || !camOn} alt="Hình camera" />
        <canvas ref={canvasRef} className="sg-overlay" aria-hidden />
        {!camOn && (
          <div className="viewport-msg">
            <div>
              <Hand size={44} aria-hidden />
              <p>
                {RECORD_BUILD && practice
                  ? `Bật camera để quay ${pack.short}`
                  : modelLoading
                  ? "Đang nạp model…"
                  : !neural
                  ? `Chưa có model ${pack.short}`
                  : practice
                    ? `Bật camera để tập kí ${pack.short}`
                    : `Kí ${pack.short} trước camera`}
              </p>
              <button className="btn btn-primary btn-lg" onClick={() => void startCamera()}
                disabled={(!neural && !(RECORD_BUILD && practice)) || !!(practice && !practice.target)}>
                <Camera size={20} aria-hidden /> Bật camera
              </button>
            </div>
          </div>
        )}
        {camOn && (cam.state === "starting" || view.loading) && (
          <div className="viewport-msg">
            <div>
              <Dots label="đang mở" />
              <p>{view.loading ? "Đang nạp bộ nhận diện bàn tay…" : "Đang mở camera…"}</p>
            </div>
          </div>
        )}
        {camOn && (cam.state === "error" || view.error) && (
          <div className="viewport-msg">
            <div>
              <TriangleAlert size={30} aria-hidden />
              <p>{view.error || cam.error}</p>
            </div>
          </div>
        )}
        {hint && <div className="df-hint">{hint}</div>}
        {view.running && view.people > 1 && (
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
        {view.running && view.phase !== "idle" && (
          <div className="df-signing" aria-live="polite">
            <i className="rec-dot" aria-hidden /> Đang kí…
          </div>
        )}
        {camOn && !cam.board && cam.state === "on" && (
          <button className="df-camoff df-switch-camera" onClick={(event) => { event.stopPropagation(); switchCamera(); }}
            aria-label={mirror ? "Chuyển sang camera sau" : "Chuyển sang camera trước"} title="Đổi camera">
            <SwitchCamera size={21} aria-hidden />
          </button>
        )}
        {camOn && (
          <button className="df-camoff" onClick={(event) => { event.stopPropagation(); stopCamera(); }} aria-label="Tắt camera" title="Tắt camera">
            <CameraOff size={18} aria-hidden />
          </button>
        )}
      </div>

      {practice ? (
        <>
          {RECORD_BUILD && (
            <RecordBar p={practice} live={live} video={() => cam.videoRef.current} onBusy={setTakeBusy}
              camReady={camOn && cam.state === "on" && view.running && !view.loading && !view.error && !cam.board} neural={neural} />
          )}
          {!RECORD_BUILD && <PracticeResult p={practice} hasModel={!!neural} />}
        </>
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
              <span>Chưa chắc. Có phải:</span>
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
                <button className="btn btn-primary" onClick={sendSigned} disabled={busy || splitting}>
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

// ======================================================================= conversation feed

/** The same cards as the Hội thoại screen: stub (number · time), language tag, source line,
 *  translation in large type. No speaker label. */
function Feed({ feed, history }: { feed: FeedEntry[]; history: Turn[] }) {
  const scroller = useRef<HTMLDivElement>(null);
  const byId = useMemo(() => new Map(history.map((t) => [t.request_id, t])), [history]);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [feed.length, history.length]);
  let n = 0;
  return (
    <section className="panel df-feedbox" aria-label="Bản dịch">
      <div className="conv-feed df-feed" ref={scroller} aria-live="polite">
        {!feed.length ? (
          <div className="conv-empty">
            <strong>Bản dịch hiện ở đây</strong>
          </div>
        ) : (
          <ol className="conv-list">
            {feed.map((e) => {
              if (e.k === "pending") {
                return (
                  <li key={e.id} className="conv-pending">
                    <span className="pending-phase">
                      Đang dịch
                      <Dots />
                    </span>
                    <span className="pending-src">{e.text}</span>
                  </li>
                );
              }
              n += 1;
              if (e.k === "turn") {
                const t = byId.get(e.requestId);
                return t ? <TurnCard key={e.id} t={t} n={n} /> : null;
              }
              return (
                <li key={e.id} className={`conv-card conv-ok is-arriving${e.urgent ? " conv-emergency" : ""}`}>
                  <div className="stub" aria-hidden>
                    <span className="stub-n num">{String(n).padStart(2, "0")}</span>
                    <span className="stub-t">{e.time}</span>
                  </div>
                  <div className="conv-body">
                    <div className="conv-meta">
                      <span className="lang-tag">
                        {e.sourceLang ? `${LANG_VI[e.sourceLang]} → ${LANG_VI[e.lang]}` : LANG_VI[e.lang]}
                        {e.note ? ` · ${e.note}` : ""}
                      </span>
                      {!e.note && <ReadSign text={e.text} lang={e.lang} />}
                      {e.urgent && (
                        <span className="em-chip">
                          <Siren size={13} aria-hidden /> CẤP CỨU
                        </span>
                      )}
                    </div>
                    {e.source && (
                      <p className="conv-src" lang={e.sourceLang}>
                        {e.source}
                      </p>
                    )}
                    <p className="conv-tgt" lang={e.lang}>
                      {e.text}
                    </p>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </section>
  );
}

const TurnCard = memo(function TurnCard({ t, n }: { t: Turn; n: number }) {
  const alert = !!t.emergency && t.emergency.level === "alert";
  return (
    <li className={`conv-card conv-${t.kind} is-arriving${alert ? " conv-emergency" : ""}`}>
      <div className="stub" aria-hidden>
        <span className="stub-n num">{String(n).padStart(2, "0")}</span>
        <span className="stub-t">{t.time.slice(0, 5)}</span>
      </div>
      <div className="conv-body">
        <div className="conv-meta">
          <span className="lang-tag">
            {LANG_VI[t.source_lang] ?? t.source_lang} → {LANG_VI[t.target_lang] ?? t.target_lang} · dịch máy
          </span>
          {t.kind === "ok" && t.translated_text && <ReadSign text={t.translated_text} lang={t.target_lang} />}
          {alert && (
            <span className="em-chip">
              <Siren size={13} aria-hidden /> CẤP CỨU · {t.emergency!.label}
            </span>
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
          <p className="conv-err">Không dịch được câu này.</p>
        ) : (
          <>
            <p className="conv-tgt" lang={t.target_lang}>
              {t.translated_text}
            </p>
            <SafetyLine kind={t.kind} reasons={t.reasons} />
          </>
        )}
      </div>
    </li>
  );
});

function ReadSign({ text, lang }: { text: string; lang: string }) {
  return (
    <button className="btn btn-ghost btn-sm" onClick={() => void act(() => post("/api/learn/speak", { lang, text }))}>
      <Volume2 size={18} aria-hidden /> Đọc
    </button>
  );
}
