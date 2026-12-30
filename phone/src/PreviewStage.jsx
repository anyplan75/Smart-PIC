import { previewMotionClass } from "./motions";
import { aspectClass, presetFilter } from "./looks";

export default function PreviewStage({ card, look, playIndex, showTitle }) {
  const blur = look.fit === "blur_pillar" && Boolean(card.portrait);
  const duration = `${Math.max(2, Number(card.duration) || 3)}s`;
  const color = presetFilter(look.preset);
  return (
    <div
      className={`preview-stage ${aspectClass(look.aspect)} ${blur ? "fit-blur" : "fit-crop"} trans-${
        look.transition || "fade"
      }`}
    >
      <div className="preview-frame" key={`${card.id}-${playIndex}`}>
        {blur && (
          <img
            className="preview-bg"
            src={card.url}
            alt=""
            style={{ filter: `${color} blur(18px) brightness(0.72)` }}
          />
        )}
        <img
          className={`${previewMotionClass(card)} ${blur ? "contain" : "cover"}`}
          src={card.url}
          alt=""
          style={{ filter: color, animationDuration: duration }}
        />
        {showTitle && look.title ? <div className="preview-title">{look.title}</div> : null}
      </div>
    </div>
  );
}
