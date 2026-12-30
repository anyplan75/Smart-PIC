export const PRESETS = [
  { id: "따뜻한 필름", filter: "sepia(0.28) saturate(1.15) contrast(1.05) brightness(1.03)" },
  { id: "웅장한 회고", filter: "contrast(1.18) saturate(0.92) brightness(0.96)" },
  { id: "차분한 다큐", filter: "saturate(0.82) contrast(1.04) brightness(1.02) hue-rotate(-8deg)" },
];

export const ASPECTS = ["16:9", "21:9", "9:16"];
export const FITS = [
  { id: "crop", label: "자르기" },
  { id: "blur_pillar", label: "흐린 배경" },
];
export const TRANSITIONS = [
  { id: "fade", label: "부드럽게" },
  { id: "cut", label: "바로 넘김" },
];
export const DURATIONS = [2, 3, 4, 5, 6];

export function presetFilter(name) {
  return (PRESETS.find((item) => item.id === name) || PRESETS[0]).filter;
}

export function aspectClass(aspect) {
  if (aspect === "9:16") return "aspect-9-16";
  if (aspect === "21:9") return "aspect-21-9";
  return "aspect-16-9";
}
