import { useEffect, useRef, useState } from "react";
import type { Practice } from "../screens/SignPractice";
import { Dots } from "../ui";
import { type GuideSign, recordingId } from "./guideDraw.js";

const nfc = (s: string) => s.normalize("NFC");

export function PracticeGuide({ p }: { p: Practice }) {
  const target = p.target;
  const [failed, setFailed] = useState<GuideSign | null>(null);
  const [playing, setPlaying] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);

  const id = recordingId(target);
  const hasVideo = !!target && !!id && failed !== target;

  useEffect(() => {
    setFailed(null);
    setPlaying(false);
  }, [target]);

  useEffect(() => {
    const v = videoRef.current;
    if (!hasVideo || !v || !id) return;
    if (!v.getAttribute("src")) {
      v.setAttribute("src", `/ki-hieu-vsl/${id}.mp4`);
    }
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      void v.play().catch(() => setPlaying(false));
    }
    return () => {
      try {
        v.pause();
        v.removeAttribute("src");
        v.load();
      } catch {}
    };
  }, [hasVideo, id]);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) void v.play().catch(() => setPlaying(false));
    else v.pause();
  };

  const showTr =
    target?.en && nfc(target.en).toLocaleLowerCase() !== nfc(target.label).toLocaleLowerCase()
      ? target.en
      : "";

  return (
    <section className="panel df-box pr-ref-box" aria-label="Hướng dẫn tập kí VSL">
      {hasVideo ? (
        <div className="pr-ref-media pr-ref-media-full" aria-live="polite">
          <div className="sign-sample pr-sample-fill pr-sample-video-only mirrored">
            <button
              type="button"
              className={playing ? "playing" : undefined}
              onClick={togglePlay}
              aria-label={`${playing ? "Tạm dừng" : "Phát"} video mẫu ${target.label}`}
              title={playing ? "Tạm dừng" : "Phát"}
            >
              <video
                ref={videoRef}
                key={id}
                src={`/ki-hieu-vsl/${id}.mp4`}
                poster={`/ki-hieu-vsl/${id}-1.jpg`}
                preload="metadata"
                loop
                muted
                playsInline
                autoPlay
                onPlay={() => setPlaying(true)}
                onPause={() => setPlaying(false)}
                onError={() => setFailed(target)}
              />
            </button>
          </div>
        </div>
      ) : (
        <div className="pr-ref-media booth-steps" aria-live="polite">
          {!target ? (p.error || <Dots label="đang tải" />) : (
            <>
              <strong lang="vi">{target.label}</strong>
              {showTr && <strong lang="en">{showTr}</strong>}
              <p lang="vi">{target.cue}</p>
              {target.mark && <p className="pr-mark"><b>Động tác thêm</b> · {target.mark.how}</p>}
            </>
          )}
        </div>
      )}
    </section>
  );
}
