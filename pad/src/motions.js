/* 폰에서 쓰는 2D 움직임. 맥과 같이 시작 확대 1.25, 3초 보통 컷은 화면의 약 13.5%를 움직입니다. */

export const TECHNIQUES = [
  { id: "dolly", label: "돌리 인/아웃", moves: ["dolly_in", "dolly_out"] },
  { id: "truck", label: "트럭 좌/우", moves: ["truck_left", "truck_right"] },
  { id: "pan", label: "팬", moves: ["pan"] },
  { id: "tilt", label: "틸트", moves: ["tilt"] },
  { id: "glide", label: "대각선 글라이드", moves: ["glide"] },
  { id: "rotate_zoom", label: "미세 회전 줌", moves: ["rotate_zoom"] },
  { id: "perspective", label: "3D 원근 기울기", moves: ["perspective"] },
  { id: "impact_zoom", label: "임팩트 줌", moves: ["impact_zoom"] },
];

export const MOVE_LABELS = {
  dolly_in: "돌리 인",
  dolly_out: "돌리 아웃",
  truck_left: "트럭 왼쪽",
  truck_right: "트럭 오른쪽",
  pan: "팬",
  tilt: "틸트",
  glide: "대각선 글라이드",
  rotate_zoom: "미세 회전 줌",
  perspective: "3D 원근 기울기",
  impact_zoom: "임팩트 줌",
};

export const PACKAGES = [
  { id: "시네마틱 글라이드", speed: "보통", moves: ["glide", "pan", "dolly_in", "tilt", "truck_right", "perspective", "rotate_zoom", "dolly_out"] },
  { id: "다큐멘터리 브레스", speed: "느림", moves: ["dolly_in", "pan", "tilt", "dolly_out", "glide", "pan"] },
  { id: "갤러리 클래식", speed: "느림", moves: ["dolly_in", "pan", "dolly_out", "tilt"] },
  { id: "다이내믹 스토리", speed: "빠름", moves: ["impact_zoom", "truck_left", "glide", "tilt", "truck_right", "impact_zoom"] },
];

export const SPEEDS = ["느림", "보통", "빠름"];
const SPEED_RATE = { 느림: 0.04, 보통: 0.045, 빠름: 0.05 };
const MIN_ZOOM = 1.25;

export function motionLabel(id) {
  return MOVE_LABELS[id] || "돌리 인";
}

export function familyOf(motion) {
  const name = String(motion || "");
  if (name.startsWith("dolly")) return "dolly";
  if (name.startsWith("truck")) return "truck";
  return TECHNIQUES.some((item) => item.id === name) ? name : "dolly";
}

export function packageFor(name) {
  return PACKAGES.find((item) => item.id === name) || PACKAGES[0];
}

export function applyPackage(cards, packageName) {
  const pack = packageFor(packageName);
  return cards.map((card, index) => ({
    ...card,
    motion: pack.moves[index % pack.moves.length],
    speed: pack.speed,
    handheld: pack.id === "다이내믹 스토리" && index % 2 === 1,
    duration: card.duration || 3,
  }));
}

function span(duration, amountAt3s) {
  return amountAt3s * (Math.max(0.8, Number(duration) || 3) / 3);
}

function travelOf(speed, duration) {
  const rate = SPEED_RATE[speed] || SPEED_RATE["보통"];
  return rate * Math.max(0.8, Number(duration) || 3);
}

function edgeSpeed(u, edge, minSpeed) {
  if (u < edge) {
    const x = u / edge;
    const blend = x * x * (3 - 2 * x);
    return minSpeed + (1 - minSpeed) * blend;
  }
  if (u > 1 - edge) {
    const x = (1 - u) / edge;
    const blend = x * x * (3 - 2 * x);
    return minSpeed + (1 - minSpeed) * blend;
  }
  return 1;
}

/* 가운데는 일정한 속도이고, 양 끝만 살짝 느려집니다. 끝에서도 멈추지 않습니다. */
function speedCurve(t) {
  const samples = 120;
  const speeds = [];
  for (let i = 0; i <= samples; i += 1) speeds.push(edgeSpeed(i / samples, 0.1, 0.62));
  let total = 0;
  const acc = [0];
  for (let i = 0; i < samples; i += 1) {
    total += (speeds[i] + speeds[i + 1]) * 0.5 / samples;
    acc.push(total);
  }
  const pos = Math.max(0, Math.min(1, t)) * samples;
  const left = Math.floor(pos);
  const right = Math.min(samples, left + 1);
  const frac = pos - left;
  return (acc[left] * (1 - frac) + acc[right] * frac) / total;
}

function impactProgress(t, duration) {
  const seconds = Math.max(0.8, Number(duration) || 3);
  const hit = Math.min(0.3, seconds * 0.35);
  if (t * seconds <= hit) {
    const u = (t * seconds) / Math.max(hit, 1e-6);
    return 0.42 * (0.18 * u + 0.82 * u * u);
  }
  const u = (t * seconds - hit) / Math.max(seconds - hit, 1e-6);
  const local = 0.22 * u + 0.78 * (1 - (1 - u) ** 1.35);
  return 0.42 + 0.58 * Math.max(0, Math.min(1, local));
}

export function motionProgress(t, card) {
  const x = Math.max(0, Math.min(1, t));
  if ((card?.motion || "") === "impact_zoom") return impactProgress(x, card?.duration || 3);
  return speedCurve(x);
}

export function framePose(card, progress, timeSec = 0) {
  const motion = card?.motion || "dolly_in";
  const speed = card?.speed || "보통";
  const duration = Number(card?.duration) || 3;
  const travel = travelOf(speed, duration);
  const p = Math.max(0, Math.min(1, progress));
  let zoom = MIN_ZOOM;
  let panX = 0;
  let panY = 0;
  let angle = 0;
  let tilt = 0;
  if (motion === "dolly_in") zoom = MIN_ZOOM + Math.max(travel, span(duration, 0.12)) * p;
  else if (motion === "dolly_out") zoom = MIN_ZOOM + Math.max(travel, span(duration, 0.12)) * (1 - p);
  else if (motion === "truck_left") panX = Math.max(travel, span(duration, 0.1)) * (0.5 - p);
  else if (motion === "truck_right") panX = Math.max(travel, span(duration, 0.1)) * (p - 0.5);
  else if (motion === "pan") panX = Math.max(travel, span(duration, 0.1)) * (p - 0.5);
  else if (motion === "tilt") panY = Math.max(travel, span(duration, 0.1)) * (p - 0.5);
  else if (motion === "glide") {
    zoom = MIN_ZOOM + Math.max(travel, span(duration, 0.1)) * p;
    const shift = Math.max(travel * 0.8, span(duration, 0.08));
    panX = shift * (p - 0.5);
    panY = shift * (p - 0.5);
  } else if (motion === "rotate_zoom") {
    zoom = MIN_ZOOM + Math.max(travel, span(duration, 0.12)) * p;
    const rate = SPEED_RATE[speed] || SPEED_RATE["보통"];
    const degrees = 3 + Math.min(1, Math.max(0, (rate - 0.04) / 0.01));
    angle = degrees * (p - 0.5);
  } else if (motion === "perspective") {
    zoom = MIN_ZOOM + Math.max(travel * 0.7, span(duration, 0.08)) * p;
    tilt = 0.045 + 0.02 * p;
    panX = Math.max(travel * 0.45, span(duration, 0.06)) * (p - 0.5);
  } else if (motion === "impact_zoom") {
    zoom = MIN_ZOOM + Math.max(travel, span(duration, 0.12)) * 1.15 * p;
  }
  if (card?.handheld) {
    panX += 0.006 * Math.sin(timeSec * 2.1);
    panY += 0.0045 * Math.cos(timeSec * 1.7);
    angle += 0.18 * Math.sin(timeSec * 1.4);
  }
  return { zoom, panX, panY, angle, tilt };
}

export function drawMotionFrame(ctx, bitmap, width, height, card, progress, filter, timeSec = 0) {
  const pose = framePose(card, progress, timeSec);
  const cover = Math.max(width / bitmap.width, height / bitmap.height) * pose.zoom;
  const drawW = bitmap.width * cover;
  const drawH = bitmap.height * cover;
  ctx.save();
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, width, height);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  if (filter) ctx.filter = filter;
  ctx.translate(width / 2 + pose.panX * width, height / 2 + pose.panY * height);
  ctx.rotate((pose.angle * Math.PI) / 180);
  if (pose.tilt) ctx.transform(1, pose.tilt * 0.35, pose.tilt, 1, 0, 0);
  ctx.drawImage(bitmap, -drawW / 2, -drawH / 2, drawW, drawH);
  ctx.restore();
}
