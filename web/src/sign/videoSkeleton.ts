// Live skeleton overlay directly on top of Khôi's recorded reference video using the offline
// MediaPipe LandmarkEngine (hand + upper-body pose). Fails gracefully if MediaPipe assets are absent.

import { LandmarkEngine } from "./engine.ts";
import { drawFrame, fitCanvas } from "./overlay.ts";
import type { FrameObs } from "./types.ts";

let sharedEngine: Promise<LandmarkEngine | null> | null = null;

function getEngine(): Promise<LandmarkEngine | null> {
  sharedEngine ??= LandmarkEngine.create(true, false).catch(() => null);
  return sharedEngine;
}

/** Attaches a MediaPipe skeleton overlay to a playing/paused `<video>` element.
 *  Returns a cleanup function that stops the loop and clears the canvas. */
export function attachVideoSkeleton(
  video: HTMLVideoElement,
  canvas: HTMLCanvasElement,
  getMirror: () => boolean,
): () => void {
  let alive = true;
  let raf = 0;
  let lastTime = -1;
  let lastMirror: boolean | null = null;
  let lastSize = "";
  let lastFrame: FrameObs | null = null;

  const draw = (frame: FrameObs | null, mirror: boolean) => {
    const ctx = fitCanvas(canvas);
    if (!ctx) return;
    drawFrame(ctx, frame, {
      mirror,
      dominant: "R",
      fit: "contain",
      body: true,
      lineScale: 1.05,
    });
  };

  void getEngine().then((engine) => {
    if (!alive || !engine) return;

    const tick = () => {
      if (!alive) return;
      const mirror = getMirror();
      const cw = canvas.clientWidth;
      const ch = canvas.clientHeight;
      const sizeKey = `${cw}x${ch}`;

      if (video.readyState >= 2 && video.videoWidth > 0 && cw >= 24 && ch >= 24) {
        const vt = video.currentTime;
        const needDetect = Math.abs(vt - lastTime) > 0.001 || lastFrame === null;
        if (needDetect) {
          lastTime = vt;
          try {
            const res = engine.detect(video, performance.now());
            // Keep det.persons[0] so drawFrame can inspect visibility and skip off-frame joints.
            if (res) lastFrame = { ...res.frame, pose: res.det.persons[0] ?? null };
          } catch {
            /* ignore transient frame decode glitches */
          }
          draw(lastFrame, mirror);
          lastMirror = mirror;
          lastSize = sizeKey;
        } else if (mirror !== lastMirror || sizeKey !== lastSize) {
          draw(lastFrame, mirror);
          lastMirror = mirror;
          lastSize = sizeKey;
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  });

  return () => {
    alive = false;
    if (raf) cancelAnimationFrame(raf);
    const ctx = canvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
  };
}
