/* 사진을 2D로 움직이는 영상으로 만듭니다. 캔버스는 소수점 위치까지 그립니다. */

import { Capacitor, registerPlugin } from "@capacitor/core";
import { drawMotionFrame, motionProgress } from "./motions";
import { presetFilter } from "./looks";

const PhotosSave = registerPlugin("PhotosSave");

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function sizeFor(aspect) {
  if (aspect === "9:16") return { width: 720, height: 1280 };
  if (aspect === "21:9") return { width: 1260, height: 540 };
  return { width: 1280, height: 720 };
}

function recorderMime() {
  return ["video/mp4", "video/webm;codecs=vp8", "video/webm"].find((type) =>
    window.MediaRecorder && MediaRecorder.isTypeSupported(type)
  );
}

async function loadBitmap(card) {
  const file = card.file || (await fetch(card.url).then((response) => response.blob()));
  return createImageBitmap(file);
}

async function recordCanvas(canvas, drawFrame, frameCount, audioUrl) {
  const mime = recorderMime();
  if (!window.MediaRecorder) throw new Error("이 기기에서는 영상 파일을 만들 수 없습니다.");
  const stream = canvas.captureStream(24);
  let audioContext = null;
  let audioEl = null;
  if (audioUrl) {
    try {
      audioEl = new Audio(audioUrl);
      audioEl.crossOrigin = "anonymous";
      audioContext = new AudioContext();
      const source = audioContext.createMediaElementSource(audioEl);
      const dest = audioContext.createMediaStreamDestination();
      source.connect(dest);
      dest.stream.getAudioTracks().forEach((track) => stream.addTrack(track));
      await audioEl.play();
    } catch {
      audioEl = null;
    }
  }
  const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  recorder.ondataavailable = (event) => {
    if (event.data && event.data.size) chunks.push(event.data);
  };
  const stopped = new Promise((resolve) => {
    recorder.onstop = resolve;
  });
  recorder.start();
  for (let index = 0; index < frameCount; index += 1) {
    drawFrame(index);
    await wait(1000 / 24);
  }
  recorder.stop();
  await stopped;
  stream.getTracks().forEach((track) => track.stop());
  if (audioEl) audioEl.pause();
  if (audioContext) audioContext.close();
  const type = recorder.mimeType || mime || "video/mp4";
  const ext = type.includes("mp4") ? "mp4" : "webm";
  return { blob: new Blob(chunks, { type }), ext };
}

export async function cardsToFilm(cards, look, audioUrl, onProgress) {
  const { width, height } = sizeFor(look?.aspect || "16:9");
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const filter = presetFilter(look?.preset || "따뜻한 필름");
  const bitmaps = [];
  for (const card of cards) bitmaps.push(await loadBitmap(card));
  const plan = cards.map((card, index) => {
    const seconds = Math.max(2, Number(card.duration) || 3);
    return { card, bitmap: bitmaps[index], frames: Math.max(2, Math.round(seconds * 24)) };
  });
  const frameCount = plan.reduce((sum, item) => sum + item.frames, 0);
  let cursor = 0;
  const drawFrame = () => {
    let seen = 0;
    for (const item of plan) {
      if (cursor < seen + item.frames) {
        const local = cursor - seen;
        const t = item.frames <= 1 ? 1 : local / (item.frames - 1);
        const timeSec = local / 24;
        drawMotionFrame(ctx, item.bitmap, width, height, item.card, motionProgress(t, item.card), filter, timeSec);
        break;
      }
      seen += item.frames;
    }
    cursor += 1;
    if (onProgress) onProgress(Math.min(1, cursor / frameCount));
  };
  drawFrame();
  cursor = 0;
  try {
    return await recordCanvas(canvas, drawFrame, frameCount, audioUrl);
  } finally {
    bitmaps.forEach((bitmap) => bitmap.close());
  }
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || "");
      const comma = text.indexOf(",");
      resolve(comma >= 0 ? text.slice(comma + 1) : text);
    };
    reader.onerror = () => reject(new Error("영상 자료를 읽지 못했습니다."));
    reader.readAsDataURL(blob);
  });
}

/** 패드 앱에서는 사진 앱에 넣고, 브라우저 미리보기에서만 파일로 받습니다. */
export async function saveFilm(blob, filename) {
  if (Capacitor.isNativePlatform()) {
    if (!String(filename).toLowerCase().endsWith(".mp4") && !String(filename).toLowerCase().endsWith(".mov")) {
      throw new Error("사진 앱에는 mp4 영상만 저장할 수 있습니다.");
    }
    const data = await blobToBase64(blob);
    await PhotosSave.saveVideo({ data, filename });
    return "사진 앱에 저장했습니다.";
  }
  downloadBlob(blob, filename);
  return "미리보기에서는 파일로 내려받았습니다. 패드 앱에서는 사진 앱에 저장합니다.";
}
