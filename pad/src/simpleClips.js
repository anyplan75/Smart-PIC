const CLIP_SECONDS = 3;

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function photoFileToClip(file, seconds = CLIP_SECONDS) {
  const bitmap = await createImageBitmap(file);
  const maxSide = 1280;
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(2, Math.round((bitmap.width * scale) / 2) * 2);
  const height = Math.max(2, Math.round((bitmap.height * scale) / 2) * 2);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const draw = () => {
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0, width, height);
  };
  draw();
  const stream = canvas.captureStream(24);
  const mime = ["video/mp4", "video/webm;codecs=vp8", "video/webm"].find((type) =>
    window.MediaRecorder && MediaRecorder.isTypeSupported(type)
  );
  if (!window.MediaRecorder) {
    bitmap.close();
    throw new Error("이 기기에서는 사진만으로 영상 파일을 만들 수 없습니다.");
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
  const started = Date.now();
  while (Date.now() - started < seconds * 1000) {
    draw();
    await wait(40);
  }
  recorder.stop();
  await stopped;
  stream.getTracks().forEach((track) => track.stop());
  bitmap.close();
  const type = recorder.mimeType || mime || "video/mp4";
  const ext = type.includes("mp4") ? "mp4" : "webm";
  return { blob: new Blob(chunks, { type }), ext };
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
