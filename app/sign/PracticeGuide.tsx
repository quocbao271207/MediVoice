import { useEffect, useRef, useState } from "react";
import type { Practice } from "../screens/SignPractice";
import { Dots } from "../ui";
import { type GuideSign, mountRecording, recordingId } from "./guideDraw.js";

const nfc = (s: string) => s.normalize("NFC");

export function PracticeGuide({ p }: { p: Practice }) {
  const target = p.target;
  const [failed, setFailed] = useState<GuideSign | null>(null);
  const sample = useRef<HTMLDivElement>(null);

  const hasVideo = !!target && !!recordingId(target) && failed !== target;

  useEffect(() => {
    setFailed(null);
  }, [target]);

  useEffect(() => {
    if (!hasVideo || !target || !sample.current) return;
    const clip = mountRecording(sample.current, target, () => setFailed(target));
    clip.update(true, false);
    return () => {
      clip.dispose();
    };
  }, [hasVideo, target]);

  const showTr =
    target?.en && nfc(target.en).toLocaleLowerCase() !== nfc(target.label).toLocaleLowerCase()
      ? target.en
      : "";

  return (
    <section className="panel df-box pr-ref-box" aria-label="Hướng dẫn tập kí VSL">
      {hasVideo ? (
        <div className="pr-ref-media pr-ref-media-full" aria-live="polite">
          <div key="video" ref={sample} className="sign-sample pr-sample-fill" />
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
