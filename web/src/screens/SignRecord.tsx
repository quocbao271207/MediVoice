// Quay kí hiệu (only in the record build, see sign/recorder.ts): under the camera in Tập kí, a
// Quay / Kết thúc button records one take of the sign being practised. The take is saved by the
// server into its own folder as "<sign> - lần N" (video + landmarks) for upload and review; the
// guide pictures on the right never change from it.

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Circle, FolderOpen, PlayCircle, Square, Trash2, X } from "lucide-react";
import { Dots, toast } from "../ui";
import type { SignLive } from "../sign/live.ts";
import type { NeuralRecognizer } from "../sign/neural.ts";
import {
  MAX_TAKE_MS,
  type RecordingsInfo,
  type SavedTake,
  TakeRecorder,
  deleteTake,
  listTakes,
  openFolder,
  recorderMime,
  recordingsInfo,
  saveTake,
  signedSpan,
} from "../sign/recorder.ts";
import type { Practice } from "./SignPractice";

const SIGNER_KEY = "mv.sign.rec.signer";
const fileSize = (bytes: number) =>
  bytes < 1024 ? `${bytes} B` : bytes < 1048576
    ? `${Math.round(bytes / 1024).toLocaleString("vi")} KB`
    : `${(bytes / 1048576).toLocaleString("vi", { maximumFractionDigits: 1 })} MB`;
const clock = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;

export function RecordBar({
  p,
  live,
  video,
  camReady,
  neural,
  onBusy,
}: {
  p: Practice;
  live: SignLive;
  /** The camera's video element (its stream is what gets recorded). */
  video: () => HTMLVideoElement | null;
  camReady: boolean;
  neural: NeuralRecognizer | null;
  onBusy: (busy: boolean) => void;
}) {
  const [info, setInfo] = useState<RecordingsInfo | null>(null);
  const [signer, setSigner] = useState(() => {
    try {
      return localStorage.getItem(SIGNER_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [consent, setConsent] = useState(false);
  const [recording, setRecording] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [handFrames, setHandFrames] = useState(0);
  const [takes, setTakes] = useState<number | null>(null);
  const [folder, setFolder] = useState("");
  const [last, setLast] = useState<(SavedTake & { pack: string; label: string; read: string; p: number; blob: Blob }) | null>(null);
  const [error, setError] = useState("");
  const targetVersion = useRef(0);
  const listVersion = useRef(0);
  const rec = useRef(new TakeRecorder());
  const t0 = useRef(0);
  const target = p.target;
  const label = target?.label ?? "";
  const pack = p.pack.id;
  const inModel = !!neural?.meta.labels.some((l) => l.normalize("NFC") === label.normalize("NFC"));
  const busy = recording || saving || deleting;
  useLayoutEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);

  useEffect(() => {
    let alive = true;
    void recordingsInfo().then((result) => {
      if (alive) setInfo(result);
    });
    return () => {
      alive = false;
    };
  }, []);
  // the live loop hands every frame to the recorder (kept only while a take runs)
  useEffect(() => {
    const r = rec.current;
    live.onFrame = (f) => r.addFrame(f);
    return () => {
      live.onFrame = null;
      r.cancel();
    };
  }, [live]);

  const refresh = useCallback(() => {
    if (!info?.enabled || !label) return;
    const version = ++listVersion.current;
    listTakes(pack, label)
      .then((r) => {
        if (version !== listVersion.current) return;
        setTakes(r.takes.length);
        setFolder(r.folder);
      })
      .catch(() => {
        if (version === listVersion.current) setTakes(null);
      });
  }, [info, pack, label]);
  // Another sign: drop an unfinished take. A save the user already confirmed keeps
  // its original pack and label, but must not replace the new sign's controls.
  useLayoutEffect(() => {
    if (rec.current.recording) {
      rec.current.cancel();
      setRecording(false);
      toast("Đã bỏ lần đang quay vì đổi kí hiệu.");
    }
    setSaving(false);
    setDeleting(false);
    setLast(null);
    setError("");
    setTakes(null);
    setFolder("");
    refresh();
    return () => {
      targetVersion.current++;
      listVersion.current++;
    };
  }, [refresh]);
  useLayoutEffect(() => {
    if (camReady || !rec.current.recording) return;
    rec.current.cancel();
    setRecording(false);
    setError("Camera đã dừng. Lần quay chưa hoàn tất đã được bỏ.");
  }, [camReady]);

  const canStart = !!info?.enabled && camReady && consent && !!label && !saving && !deleting;
  const start = useCallback(() => {
    if (!canStart || rec.current.recording) return;
    setError("");
    const stream = video()?.srcObject;
    if (!(stream instanceof MediaStream) || !stream.getVideoTracks().some((track) => track.readyState === "live")) {
      setError("Camera này không quay được video (cần camera của máy tính).");
      return;
    }
    const mime = recorderMime();
    if (!mime) {
      setError("Trình duyệt này không quay được video.");
      return;
    }
    try {
      rec.current.start(stream, mime);
    } catch (e) {
      setError(`Không quay được (${e instanceof Error ? e.message : e}).`);
      return;
    }
    t0.current = performance.now();
    setElapsed(0);
    setHandFrames(0);
    setLast(null);
    setRecording(true);
  }, [video, canStart]);

  const stop = useCallback(async () => {
    if (!rec.current.recording || !label) return;
    const version = targetVersion.current;
    setRecording(false);
    setSaving(true);
    try {
      const take = await rec.current.stop();
      if (take.ms < 400 || !take.blob.size) {
        if (version === targetVersion.current) setError("Lần quay quá ngắn, chưa lưu.");
        return;
      }
      // what the model reads in the part of the take where a hand is seen
      const span = signedSpan(take.frames);
      const r = inModel && neural && span.length >= 6 ? await neural.classify(span).catch(() => null) : null;
      const name = (c: string) => p.byConcept.get(c)?.label ?? c.replace(/^g:/, "");
      const reading = (r?.nbest ?? []).slice(0, 3).map((c) => ({ label: name(c.concept), p: Math.round(c.p * 1e4) / 1e4 }));
      const saved = await saveTake(take, {
        pack,
        label,
        set: inModel ? "basic" : "reverse", // only the original model labels may be training examples
        signer: signer.trim(),
        consent: true,
        reading,
        model: inModel && neural ? { id: neural.meta.pack, sha: neural.meta.sha ?? "", trained: neural.meta.trained ?? "" } : {},
      });
      if (version !== targetVersion.current) return;
      setLast({ ...saved, pack, label, read: reading[0]?.label ?? "", p: reading[0]?.p ?? 0, blob: take.blob });
      const warnings = [];
      if (!take.frames.some((f) => f.hands.length)) warnings.push("Không thấy tay trong lần quay này (video vẫn được lưu).");
      if (saved.indexed === false) warnings.push("Đã lưu video và khung xương. Đóng tệp CSV nếu đang mở để cập nhật danh sách ở lần quay sau.");
      setError(warnings.join(" "));
      refresh();
    } catch (e) {
      if (version === targetVersion.current) setError(`Không lưu được lần quay (${e instanceof Error ? e.message : e}).`);
    } finally {
      if (version === targetVersion.current) setSaving(false);
    }
  }, [inModel, neural, p.byConcept, pack, refresh, signer, label]);

  // timer, and the automatic Kết thúc after MAX_TAKE_MS
  useEffect(() => {
    if (!recording) return;
    const id = window.setInterval(() => {
      const ms = performance.now() - t0.current;
      setElapsed(ms);
      setHandFrames(rec.current.handFrames);
      if (ms >= MAX_TAKE_MS) void stop();
    }, 250);
    return () => window.clearInterval(id);
  }, [recording, stop]);

  const toggle = useCallback(() => {
    if (rec.current.recording) void stop();
    else if (canStart) start();
  }, [canStart, start, stop]);
  // Space starts / ends a take (not while typing; a focused button already clicks itself)
  useLayoutEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat || document.querySelector("dialog[open]")) return;
      const el = e.target instanceof Element ? e.target : null;
      if (el?.closest("input, textarea, select, button, [contenteditable]")) return;
      e.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle]);

  const dropLast = async () => {
    if (!last || deleting || last.pack !== pack || last.label !== label) return;
    if (!window.confirm(`Xóa video và khung xương của “${last.name}”?`)) return;
    const version = targetVersion.current;
    setDeleting(true);
    try {
      await deleteTake(last.pack, last.label, last.take);
      if (version !== targetVersion.current) return;
      setLast(null);
      setError("");
      refresh();
    } catch (e) {
      if (version === targetVersion.current) setError(`Không xóa được (${e instanceof Error ? e.message : e}).`);
    } finally {
      if (version === targetVersion.current) setDeleting(false);
    }
  };

  if (!info) return null;
  if (!info.enabled) {
    return <p className="rc-bar rc-warn">Máy chủ này chưa bật thư mục lưu video. Mở app bằng Run_MediVoice_Quay_Ki_Hieu.bat.</p>;
  }
  const why = !camReady ? "Bật camera trước" : !consent ? "Đánh dấu ô người kí đồng ý trước" : "";
  return (
    <div className="rc-bar" data-recording={recording || undefined}>
      <div className="rc-row">
        {recording ? (
          <button className="btn rc-stop" onClick={() => void stop()}>
            <Square size={18} aria-hidden /> Kết thúc
          </button>
        ) : (
          <button className="btn rc-start" onClick={start} disabled={!canStart} title={why}>
            <Circle size={18} aria-hidden /> Quay
          </button>
        )}
        <div className="rc-status" aria-live="polite">
          {recording ? (
            <>
              <i className="rec-dot" aria-hidden /> <span className="num">{`Đang quay ${clock(elapsed)}`}</span>{" "}
              <span className="df-muted num">{`· ${handFrames} khung thấy tay`}</span>
            </>
          ) : saving ? (
            <>
              <Dots label="đang lưu" /> Đang lưu…
            </>
          ) : (
            takes !== null && <span>{takes ? `Kí hiệu này đã quay ${takes} lần` : "Kí hiệu này chưa quay lần nào"}</span>
          )}
        </div>
        <span className="rc-key">Space · Quay / Kết thúc</span>
      </div>
      <div className="rc-row rc-who">
        <label className="rc-signer">
          <span>Người kí</span>
          <input
            className="df-input-line"
            value={signer}
            disabled={recording}
            onChange={(e) => {
              setSigner(e.target.value);
              setConsent(false); // another person agrees for themselves
              try {
                localStorage.setItem(SIGNER_KEY, e.target.value);
              } catch {
                /* private window */
              }
            }}
            placeholder="Tên hoặc mã"
            aria-label="Người kí (tên hoặc mã)"
          />
        </label>
        <label className="rc-consent">
          <input type="checkbox" checked={consent} disabled={recording} onChange={(e) => {
            setConsent(e.target.checked);
            if (e.target.checked) e.target.blur();
          }} />
          <span>Người kí đồng ý cho quay và lưu video</span>
        </label>
      </div>
      {!recording && !last && (
        <p className="rc-note">Để mặt, hai vai và hai tay trong khung hình. Giữ yên một nhịp trước và sau khi kí. Video không thu tiếng, tối đa 30 giây.</p>
      )}
      {last && (
        <div className="rc-last">
          <span>Đã lưu</span> <b lang={p.labelLang}>{last.name}</b>{" "}
          <span className="num">{`· ${fileSize(last.bytes)} · ${last.frames} khung`}</span>
          {last.read && (
            <>
              {" "}
              <span>· Máy đọc</span> <span lang={p.labelLang}>{last.read}</span> <span className="num">{`${Math.round(last.p * 100)}%`}</span>
            </>
          )}
          <LatestTakePreview name={last.name} blob={last.blob} />
          <button className="btn btn-ghost btn-sm" onClick={() => void dropLast()} disabled={deleting} title="Xóa video và khung xương của lần này">
            <Trash2 size={15} aria-hidden /> Bỏ lần này
          </button>
        </div>
      )}
      {error && <p className="rc-warn">{error}</p>}
      <div className="rc-row rc-folder">
        <span>Lưu ở</span>
        <code tabIndex={0} title={folder || info.folder || undefined}>{folder || info.folder}</code>
        <button className="btn btn-ghost btn-sm" onClick={() => void openFolder(pack, label || undefined).catch(() => undefined)}>
          <FolderOpen size={15} aria-hidden /> Mở thư mục
        </button>
      </div>
    </div>
  );
}

/** The latest recording stays private. No server route is needed to replay a personal clip. */
function LatestTakePreview({ name, blob }: { name: string; blob: Blob }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const url = URL.createObjectURL(blob);
    if (video.current) video.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  const review = () => {
    dialog.current?.showModal();
    if (video.current) {
      video.current.currentTime = 0;
      void video.current.play().catch(() => { /* native playback controls remain available */ });
    }
  };
  return (
    <>
      <button className="btn btn-ghost btn-sm" onClick={review}>
        <PlayCircle size={16} aria-hidden /> Xem lại
      </button>
      <dialog ref={dialog} className="rc-dialog rc-review" aria-label={name} onClose={() => video.current?.pause()}>
        <div className="rc-title-row">
          <strong>{name}</strong>
          <button className="btn btn-quiet btn-sm" onClick={() => dialog.current?.close()} aria-label="Đóng video">
            <X size={18} aria-hidden />
          </button>
        </div>
        <video ref={video} controls playsInline muted preload="metadata" aria-label="Lần vừa quay" />
      </dialog>
    </>
  );
}
