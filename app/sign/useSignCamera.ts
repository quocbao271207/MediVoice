import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "../ui";
import { useCamera } from "../health/camera";
import type { Pack } from "./lexicon.ts";
import { type LiveView, SignLive } from "./live.ts";
import { loadModel, modelMeta, signModelId, SignModelError, useLoadedModels } from "./models.ts";
import type { NeuralRecognizer } from "./neural.ts";

function useLiveController() {
  const [live] = useState(() => new SignLive());
  const [view, setView] = useState<LiveView>(() => ({ ...live.view }));
  useEffect(() => {
    const id = window.setInterval(() => {
      setView((v) => {
        const n = live.view;
        return v.running === n.running && v.loading === n.loading && v.error === n.error && v.framing === n.framing &&
          v.phase === n.phase && v.engine === n.engine && v.people === n.people && v.locked === n.locked
          ? v : { ...n };
      });
    }, 120);
    return () => {
      window.clearInterval(id);
      live.dispose();
    };
  }, [live]);
  return { live, view };
}

export function useSignCamera(pack: Pack) {
  const id = signModelId(pack.id);
  const loaded = useLoadedModels().includes(id);
  const [requested, setRequested] = useState("");
  const [issue, setIssue] = useState("");
  const [localOnly, setLocalOnly] = useState(false);
  const [openingFile, setOpeningFile] = useState(false);
  const [recognizer, setRecognizer] = useState<NeuralRecognizer | null>(null);
  const fileRequest = useRef(0);
  const camOn = requested === id;
  const [facing, setFacing] = useState<"user" | "environment">("user");
  const [switchId, setSwitchId] = useState(0);
  const cam = useCamera(camOn, facing, switchId);
  const neural = recognizer?.meta.pack === id ? recognizer : null;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const { live, view } = useLiveController();

  const stopCamera = useCallback(() => {
    live.stop();
    setRequested("");
  }, [live]);

  useEffect(() => {
    let alive = true;
    setRequested("");
    setIssue("");
    setLocalOnly(false);
    setOpeningFile(false);
    void modelMeta(id).then((meta) => {
      if (!alive) return;
      if (!meta) setIssue("Không đọc được bộ nhãn. Kiểm tra kết nối và thử lại.");
      setLocalOnly(meta?.available === false);
    });
    return () => {
      alive = false;
      fileRequest.current++;
      live.stop();
    };
  }, [id, live]);

  useEffect(() => {
    const isAppleTouch = typeof navigator !== "undefined" && (
      /iPhone|iPad|iPod/.test(navigator.userAgent || "") ||
      (navigator.platform === "MacIntel" && (navigator.maxTouchPoints ?? 0) > 1)
    );
    const suspend = () => {
      if (isAppleTouch) {
        live.dispose();
        setRequested("");
      } else {
        stopCamera();
      }
    };
    const hide = () => { if (document.hidden) suspend(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", suspend);
    window.addEventListener("hashchange", stopCamera);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", suspend);
      window.removeEventListener("hashchange", stopCamera);
    };
  }, [live, stopCamera]);

  useEffect(() => {
    live.mirror = cam.actualFacing === "user";
    live.canvas = canvasRef.current;
    live.setSource(cam.frame);
  });
  useEffect(() => {
    live.mode = "words"; // Both neural packs include fingerspelling and numbers.
    live.neural = neural;
    live.resetSegmenter();
  }, [live, neural]);

  // Wait for camera permission before downloading weights. Never reopen the camera
  // if permission or model initialization finishes after cancellation or a pack change.
  useEffect(() => {
    if (!camOn || cam.state !== "on") {
      live.stop();
      return;
    }
    if (neural) {
      void live.start(true, cam.board);
      return;
    }
    let active = true;
    void loadModel(id, pack.spoken).then((model) => {
      if (active) setRecognizer(model);
    }).catch((error: unknown) => {
      if (!active) return;
      setIssue(error instanceof SignModelError ? error.message : "Không nạp được mô hình. Kiểm tra kết nối và thử lại.");
      stopCamera();
    });
    return () => { active = false; };
  }, [camOn, cam.state, cam.board, neural, id, pack.spoken, live, stopCamera]);

  useEffect(() => {
    if (!camOn) return;
    if (cam.state === "error" || (view.error && live.view.error)) {
      setIssue(cam.error || "Không nạp được bộ nhận diện bàn tay. Kiểm tra kết nối và thử lại.");
      stopCamera();
    } else if (view.running && !view.loading && view.engine && !view.engine.pose) {
      setIssue("Không nạp được mô hình tư thế. Kiểm tra kết nối và thử lại.");
      live.dispose();
      stopCamera();
    }
  }, [camOn, cam.state, cam.error, view.error, view.running, view.engine, live, stopCamera]);

  const openFile = async (file: File) => {
    const current = ++fileRequest.current;
    setIssue("");
    setOpeningFile(true);
    try {
      const model = await loadModel(id, pack.spoken, file);
      if (current === fileRequest.current) setRecognizer(model);
    } catch (error) {
      if (current === fileRequest.current) setIssue(error instanceof SignModelError
        ? error.message : `Không nạp được ${id}.onnx. Kiểm tra tệp v2.1.1 và kết nối.`);
    } finally {
      if (current === fileRequest.current) setOpeningFile(false);
    }
  };
  useEffect(() => {
    if (cam.state === "on" && cam.error) toast(cam.error);
  }, [cam.state, cam.error]);

  function switchCamera() {
    if (!camOn || cam.state !== "on") return;
    live.stop();
    setFacing(cam.actualFacing === "user" ? "environment" : "user");
    setSwitchId(n => n + 1);
  }

  function startCamera() {
    setIssue("");
    setFacing("user");
    setSwitchId(0);
    setRequested(id);
  }

  return { camOn, cam, switchCamera, switchId, neural, canvasRef, live, view, id, loaded, issue, localOnly: localOnly && !loaded,
    openingFile, openFile, startCamera, stopCamera };
}
