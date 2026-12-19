import { useEffect, useRef, useState } from "react";

type Facing = "user" | "environment";
type CameraFrame = HTMLImageElement | HTMLVideoElement;
type CameraState = "off" | "starting" | "on" | "error";

const isAppleTouch = () =>
  typeof navigator !== "undefined" && (
    /iPhone|iPad|iPod/.test(navigator.userAgent || "") ||
    (navigator.platform === "MacIntel" && (navigator.maxTouchPoints ?? 0) > 1)
  );

export function frameSize(frame: CameraFrame) {
  return frame instanceof HTMLVideoElement
    ? { width: frame.videoWidth, height: frame.videoHeight }
    : { width: frame.naturalWidth, height: frame.naturalHeight };
}

function openCamera(
  video: HTMLVideoElement, facing: Facing, switching: boolean, onFacing: (value: Facing) => void,
  setState: (state: CameraState) => void, setError: (error: string) => void,
) {
  let stopped = false;
  let stream: MediaStream | undefined;
  function stop() {
    if (stopped) return;
    stopped = true;
    try { video.pause(); } catch {}
    video.srcObject = null;
    try { video.load(); } catch {}
    stream?.getTracks().forEach((track) => {
      track.onended = null;
      track.stop();
    });
    stream = undefined;
  }
  function fail(message: string) {
    if (stopped) return;
    stop();
    setError(message);
    setState("error");
  }

  setState("starting");
  setError("");
  void (async () => {
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        fail("Trình duyệt này không mở được camera.");
        return;
      }
      let fallback = facing;
      const open = (video: MediaTrackConstraints | boolean) =>
        navigator.mediaDevices.getUserMedia({ video, audio: false });
      const mobile = isAppleTouch();
      const preferred: MediaTrackConstraints = mobile
        ? { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 24, max: 30 } }
        : { width: { ideal: 1280 }, height: { ideal: 720 } };
      try {
        stream = await open({ ...preferred, facingMode: switching ? { exact: facing } : facing });
      } catch (err) {
        const name = (err as DOMException).name;
        if (stopped || !["NotFoundError", "OverconstrainedError", "NotReadableError"].includes(name)) throw err;
        if (switching) {
          fallback = facing === "user" ? "environment" : "user";
          try {
            stream = await open({ ...preferred, facingMode: fallback });
          } catch {
            if (stopped) throw err;
            stream = await open(true);
          }
          if (!stopped) setError("Không mở được camera đã chọn. Đang dùng camera có sẵn.");
        } else {
          // Desktop/USB webcams may reject facingMode or 1280×720 constraints.
          stream = await open(true);
        }
      }
      if (stopped) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      for (const track of stream.getVideoTracks()) {
        track.onended = () => fail("Mất kết nối camera. Kiểm tra camera rồi mở lại.");
      }
      const mode = stream.getVideoTracks()[0]?.getSettings?.().facingMode;
      onFacing(mode === "environment" || mode === "user" ? mode : fallback);
      if (switching && mode && mode !== facing) setError("Máy chỉ mở được một camera.");
      video.srcObject = stream;
      await video.play();
      if (!stopped) setState("on");
    } catch (e) {
      const name = (e as { name?: string }).name;
      fail(
        name === "NotAllowedError"
          ? "Chưa được phép dùng camera. Cho phép camera trong trình duyệt rồi thử lại."
          : name === "NotFoundError"
            ? "Không tìm thấy camera (webcam có thể đang tắt/chưa cắm hoặc bị ẩn trong khung xem trước). Hãy mở bằng Chrome/Edge hoặc thử trên điện thoại."
            : name === "NotReadableError"
              ? "Camera đang được ứng dụng khác dùng. Đóng ứng dụng đó rồi thử lại."
              : `Không mở được camera (${name ?? "lỗi"}).`,
      );
    }
  })();
  return stop;
}

/** Keep a camera session only while this view is enabled and its document is visible. */
export function useCamera(on: boolean, facing: Facing = "user", switchId = 0) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const imageRef = useRef<HTMLImageElement>(null);
  const [actualFacing, setActualFacing] = useState<Facing>(facing);
  const board = false; // Keep the same preview contract for the sign screen.
  const [state, setState] = useState<CameraState>("off");
  const [error, setError] = useState("");

  useEffect(() => {
    const video = videoRef.current;
    if (!on || !video) {
      setState("off");
      return;
    }
    let stop: (() => void) | undefined;
    const suspend = () => {
      stop?.();
      stop = undefined;
      setState("off");
    };
    const sync = () => {
      if (document.hidden) suspend();
      else if (!stop) stop = openCamera(video, facing, switchId > 0, setActualFacing, setState, setError);
    };
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("pagehide", suspend);
    window.addEventListener("pageshow", sync);
    sync();
    return () => {
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("pagehide", suspend);
      window.removeEventListener("pageshow", sync);
      stop?.();
    };
  }, [on, facing, switchId]);

  const frame = () => videoRef.current;
  return { videoRef, imageRef, board, frame, state, error, actualFacing };
}

export function grabFrame(frame: CameraFrame, maxSide = 1600): Promise<Blob | null> {
  const { width, height } = frameSize(frame);
  if (!width || !height) return Promise.resolve(null);
  const scale = Math.min(1, maxSide / Math.max(width, height));
  const c = document.createElement("canvas");
  c.width = Math.round(width * scale);
  c.height = Math.round(height * scale);
  c.getContext("2d")!.drawImage(frame, 0, 0, c.width, c.height);
  return new Promise((res) => c.toBlob((b) => res(b), "image/jpeg", 0.92));
}
