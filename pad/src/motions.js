export const MOTIONS = [
  { id: "zoom_in", label: "줌인" },
  { id: "zoom_out", label: "줌아웃" },
  { id: "ken_left", label: "왼쪽 이동" },
  { id: "ken_right", label: "오른쪽 이동" },
];

export function motionLabel(id) {
  return (MOTIONS.find((item) => item.id === id) || MOTIONS[0]).label;
}

export function defaultMotion(index) {
  return MOTIONS[index % MOTIONS.length].id;
}

export function previewMotionClass(card) {
  const motion = card?.motion || "zoom_in";
  const soft = card?.intensity === "미세" ? " soft" : "";
  return `preview-photo motion-${motion}${soft}`;
}
