// MediaPipe landmark runtime for the sign screen (browser only).
//
// Hand landmarker on every frame, pose landmarker (upper body) every other frame: the body moves
// slowly and is only the reference frame. The RB3 uses the CPU directly. Other cameras try
// the GPU first. The runtime and models are served offline by the local server (/api/sign/assets/*,
// from models/mediapipe/).
//
// Several people can stand in the picture (a ward, a waiting room): the engine finds up to
// MAX_PEOPLE bodies and 2 hands per body, and target.ts picks the signer and their hands. With one
// person in the picture the cost is the same as before (the landmark models run per detection).

import type { HandLandmarker, PoseLandmarker } from "@mediapipe/tasks-vision";
import { type FrameObs, type HandObs, POSE_KEEP } from "./types.ts";
import type { Detections } from "./target.ts";

export const MAX_PEOPLE = 3;

const BASE = "/api/sign/assets";

/** A hand frame slower than this on the GPU means the GPU path is not worth it. Measured 16/12/2026
 *  in WebKitGTK on the RB3 Gen 2 (the board's kiosk): WebGL works but a hand frame takes ~1.56 s
 *  on the GPU against ~94 ms on its CPU (same landmarks); a laptop GPU takes a few ms. */
const GPU_TOO_SLOW_MS = 250;

export interface EngineInfo {
  delegate: "GPU" | "CPU";
  pose: boolean;
  loadMs: number;
  /** Median of 3 GPU frames, or null if skipped or unavailable. */
  gpuProbeMs: number | null;
}

/** Hand-landmark time on a plain 320×240 frame (median of 3), to compare the GPU with the budget. */
function probeMs(hand: HandLandmarker): number {
  const c = document.createElement("canvas");
  c.width = 320;
  c.height = 240;
  const g = c.getContext("2d");
  if (g) {
    g.fillStyle = "#808080";
    g.fillRect(0, 0, c.width, c.height);
  }
  const ms: number[] = [];
  for (let i = 1; i <= 3; i++) {
    const t = performance.now();
    hand.detectForVideo(c, i);
    ms.push(performance.now() - t);
  }
  return ms.sort((a, b) => a - b)[1];
}

export interface FrameTiming {
  handMs: number;
  poseMs: number;
}

type Source = HTMLVideoElement | HTMLImageElement;

function sizeOf(src: Source): { w: number; h: number } {
  return src instanceof HTMLVideoElement ? { w: src.videoWidth, h: src.videoHeight } : { w: src.naturalWidth, h: src.naturalHeight };
}

export class LandmarkEngine {
  info: EngineInfo;
  private hand: HandLandmarker;
  private pose: PoseLandmarker | null;
  private lastPersons: number[][][] = [];
  private frameNo = 0;
  private lastTs = 0;
  private boardCanvas: HTMLCanvasElement | null = null;

  private constructor(hand: HandLandmarker, pose: PoseLandmarker | null, info: EngineInfo) {
    this.hand = hand;
    this.pose = pose;
    this.info = info;
  }

  static async create(withPose: boolean, boardCamera = false): Promise<LandmarkEngine> {
    const t0 = performance.now();
    const vision = await import("@mediapipe/tasks-vision");
    const files = await vision.FilesetResolver.forVisionTasks(`${BASE}/wasm`);
    // Each landmarker gets its own page canvas for its WebGL work. Left to itself MediaPipe asks for
    // an OffscreenCanvas context, which WebKitGTK (the RB3 kiosk) does not give: then the GPU path
    // fails and the CPU path throws "GLctx.activeTexture" on every frame (kiosk log, 14/12/2026).
    const make = async (delegate: "GPU" | "CPU") => {
      const hand = await vision.HandLandmarker.createFromOptions(files, {
        baseOptions: { modelAssetPath: `${BASE}/hand_landmarker.task`, delegate },
        canvas: document.createElement("canvas"),
        runningMode: "VIDEO",
        numHands: 2 * MAX_PEOPLE,
        minHandDetectionConfidence: 0.5,
        minHandPresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      });
      let pose: PoseLandmarker | null = null;
      if (withPose) {
        try {
          pose = await vision.PoseLandmarker.createFromOptions(files, {
            baseOptions: { modelAssetPath: `${BASE}/pose_landmarker_lite.task`, delegate },
            canvas: document.createElement("canvas"),
            runningMode: "VIDEO",
            numPoses: MAX_PEOPLE,
          });
        } catch {
          pose = null; // hands alone still work (location then comes from the palm size)
        }
      }
      return { hand, pose };
    };
    // WebKitGTK on the RB3 can block the preview for tens of seconds just opening
    // and closing both WebGL graphs. The portrait kiosk has no display query flag.
    let made: Awaited<ReturnType<typeof make>> | null = null;
    let gpuProbeMs: number | null = null;
    if (!boardCamera) {
      try {
        made = await make("GPU");
        if (withPose && !made.pose) throw new Error("GPU pose unavailable");
        gpuProbeMs = probeMs(made.hand);
        if (gpuProbeMs > GPU_TOO_SLOW_MS) throw new Error(`GPU hand frame ${gpuProbeMs.toFixed(0)} ms`);
      } catch {
        made?.hand.close();
        made?.pose?.close();
        made = null;
      }
    }
    const delegate = made ? "GPU" : "CPU";
    made ??= await make("CPU");
    return new LandmarkEngine(made.hand, made.pose, {
      delegate,
      pose: !!made.pose,
      loadMs: performance.now() - t0,
      gpuProbeMs,
    });
  }

  /** Landmarks of one frame: every person and hand found (target.ts picks the signer). `frame`
   *  is the unfiltered view (first person, all hands). Timestamps must increase; equal ones are
   *  nudged. */
  detect(src: Source, now: number): { frame: FrameObs; det: Detections; timing: FrameTiming } | null {
    let { w, h } = sizeOf(src);
    if (!w || !h) return null;
    const ts = Math.max(now, this.lastTs + 1);
    this.lastTs = ts;
    const t0 = performance.now();
    // The 7-inch portrait preview shows only the centre of the 16:9 JPEG (object-fit:
    // cover). Keep at least 4:3 for shoulders and use the same frame for hand, pose,
    // overlay and tap coordinates. Do not discard any visible part of a wider preview.
    let input: Source | HTMLCanvasElement = src;
    if (src instanceof HTMLImageElement && src.clientHeight && src.clientWidth &&
        src.clientWidth * 3 <= src.clientHeight * 4 && w * 3 > h * 4 && h >= 480) {
      if (!this.boardCanvas) {
        this.boardCanvas = document.createElement("canvas");
        this.boardCanvas.width = 640;
        this.boardCanvas.height = 480;
      }
      const context = this.boardCanvas.getContext("2d");
      if (context) {
        const width = h * 4 / 3;
        context.drawImage(src, (w - width) / 2, 0, width, h, 0, 0, 640, 480);
        input = this.boardCanvas;
        w = input.width;
        h = input.height;
      }
    }
    const res = this.hand.detectForVideo(input, ts);
    const t1 = performance.now();
    let poseMs = 0;
    if (this.pose && this.frameNo % 2 === 0) {
      const p = this.pose.detectForVideo(input, ts);
      poseMs = performance.now() - t1;
      // [x, y, visibility] per kept point; target.ts uses the visibility, FrameObs gets [x, y]
      this.lastPersons = (p.landmarks ?? []).map((lm) => POSE_KEEP.map((i) => [lm[i].x, lm[i].y, lm[i].visibility ?? 1]));
    }
    this.frameNo++;
    const hands: HandObs[] = (res.landmarks ?? []).map((lm, i) => ({
      side: (res.handedness?.[i]?.[0]?.categoryName === "Left" ? "L" : "R") as "L" | "R",
      score: res.handedness?.[i]?.[0]?.score ?? 0,
      lm: lm.map((p) => [p.x, p.y, p.z]),
    }));
    const first = this.lastPersons[0];
    return {
      frame: { t: now, w, h, hands, pose: first ? first.map((q) => [q[0], q[1]]) : null },
      det: { t: now, w, h, hands, persons: this.lastPersons },
      timing: { handMs: t1 - t0, poseMs },
    };
  }

  close(): void {
    try {
      this.hand.close();
      this.pose?.close();
    } catch {
      /* already closed */
    }
  }
}
