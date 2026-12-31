import { useEffect, useRef } from "react";
import { drawMotionFrame, motionProgress } from "./motions";
import { aspectClass, presetFilter } from "./looks";

export default function PreviewStage({ card, look, playIndex }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !card?.url) return undefined;
    let stopped = false;
    let frame = 0;
    const started = performance.now();
    const duration = Math.max(2, Number(card.duration) || 3) * 1000;
    const image = new Image();
    image.src = card.url;
    const paint = (now) => {
      if (stopped) return;
      if (!image.complete || !image.naturalWidth) {
        frame = requestAnimationFrame(paint);
        return;
      }
      const width = look.aspect === "9:16" ? 360 : 640;
      const height = look.aspect === "9:16" ? 640 : look.aspect === "21:9" ? 274 : 360;
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      const t = Math.min(1, (now - started) / duration);
      drawMotionFrame(
        canvas.getContext("2d"),
        image,
        width,
        height,
        card,
        motionProgress(t, card),
        presetFilter(look.preset),
        (now - started) / 1000
      );
      if (t < 1) frame = requestAnimationFrame(paint);
    };
    frame = requestAnimationFrame(paint);
    return () => {
      stopped = true;
      cancelAnimationFrame(frame);
    };
  }, [card, look, playIndex]);

  return (
    <div className={`preview-stage ${aspectClass(look.aspect)}`}>
      <canvas ref={canvasRef} className="preview-canvas" />
    </div>
  );
}
