import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Camera, CameraOff, SwitchCamera, TriangleAlert, Users, Hand } from "lucide-react";
import "@app/styles/base.css";
import "@app/styles/health.css";
import "@app/sign/sign.css";
import { useCamera } from "./camera";
import { Dots, toast, Toaster } from "./ui";
import { packById } from "@app/sign/lexicon.ts";
import { type LiveView, SignLive } from "@app/sign/live.ts";
import { type NeuralRecognizer } from "@app/sign/neural.ts";
import { loadModel, signModelId } from "@app/sign/models.ts";
import { PracticeVideoBox, usePractice } from "@app/screens/SignPractice.tsx";
import { RecordBar } from "@app/screens/SignRecord.tsx";
import { RecordCatalog } from "@app/screens/SignRecordCatalog.tsx";
import "./portable.css";

function Studio() {
  const [packId, setPackId] = useState<"vsl" | "asl">(() => {
    try { return localStorage.getItem("mv.sign.rec.pack") === "asl" ? "asl" : "vsl"; }
    catch { return "vsl"; }
  });
  const pack = packById(packId);
  const [camOn, setCamOn] = useState(false);
  const [takeBusy, setTakeBusy] = useState(false);
  const [recognizer, setRecognizer] = useState<NeuralRecognizer | null>(null);
  const [facing, setFacing] = useState<"user" | "environment">("user");
  const [mirror, setMirror] = useState(true);
  const previousCamera = useRef<{ id?: string; front: boolean } | null>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const cam = useCamera(camOn, facing);
  const { live, view } = useLiveController();
  const modelId = signModelId(packId);
  const neural = recognizer?.meta.pack === modelId ? recognizer : null;
  useEffect(() => {
    let active = true;
    try { localStorage.setItem("mv.sign.rec.pack", packId); } catch { /* private mode */ }
    setRecognizer(null);
    // The model is used only when reviewing a take of a supported label.
    loadModel(modelId,pack.spoken).then(m => {
      if (active) setRecognizer(m);
    }).catch(() => {
      if (active) toast("Có thể ghi video, chưa nạp được bộ đọc kí hiệu cơ bản.");
    });
    return () => {active = false};
  }, [modelId,packId,pack.spoken]);
  const practice = usePractice({active:true,pack,neural,cameraActive:cam.state === "on"});
  const startCamera = () => setCamOn(true);
  const stopCamera = () => setCamOn(false);
  useEffect(() => {
    live.canvas = canvasRef.current;
    live.setSource(() => cam.frame());
  });
  useEffect(() => live.resetSegmenter(), [live, packId, practice.target?.label]);

  /* CAMERA_SWITCH */

  /* FRAMING */
  return (
    <main className="page deaf rc-studio df-practicing">
      <header className="df-head">
        <div className="df-head-left">
          <img src="/favicon.svg" width="32" height="32" alt="" />
          <h1 className="page-title"><span className="rc-product">MediVoice · </span>Quay kí hiệu</h1>
        </div>
        <div className="df-head-right">
          <label htmlFor="sign-pack">Ngôn ngữ kí hiệu</label>
          <select id="sign-pack" className="rc-pack" value={pack.id} disabled={takeBusy} aria-label="Ngôn ngữ quay"
            onChange={e => setPackId(e.target.value === "asl" ? "asl" : "vsl")}>
            <option value="vsl">VSL · Việt Nam</option>
            <option value="asl">ASL · Mỹ</option>
          </select>
        </div>
      </header>
      <div className="df-body">
        <RecordCatalog key={pack.id} p={practice} busy={takeBusy} />
        <div className="pr-dual-stage">
          <PracticeVideoBox p={practice} />
          {/* CAMERA_PANEL */}
            <RecordBar p={practice} live={live} video={() => cam.videoRef.current} onBusy={setTakeBusy}
              camReady={camOn && cam.state === "on" && view.running && !view.loading && !view.error} neural={neural} />
          </section>
        </div>
      </div>
      <Toaster />
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Studio />);
