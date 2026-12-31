import { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, apiUrl } from "./api.js";

const PRESETS = ["따뜻한 필름", "웅장한 회고", "차분한 다큐"];
const ASPECTS = ["21:9", "16:9", "9:16"];
const MODE_LABELS = { "2d": "2D", "25d": "2D", ai: "2D" };
const CAMERAS = [
  { id: "dolly_in", label: "돌리 인" },
  { id: "dolly_out", label: "돌리 아웃" },
  { id: "truck_left", label: "트럭 왼쪽" },
  { id: "truck_right", label: "트럭 오른쪽" },
  { id: "pan", label: "팬" },
  { id: "tilt", label: "틸트" },
  { id: "glide", label: "대각선 글라이드" },
  { id: "rotate_zoom", label: "미세 회전 줌" },
  { id: "perspective", label: "3D 원근 기울기" },
  { id: "impact_zoom", label: "임팩트 줌" },
];
const TECHNIQUES = [
  { id: "dolly", label: "돌리 인/아웃", moves: ["dolly_in", "dolly_out"] },
  { id: "truck", label: "트럭 좌/우", moves: ["truck_left", "truck_right"] },
  { id: "pan", label: "팬", moves: ["pan"] },
  { id: "tilt", label: "틸트", moves: ["tilt"] },
  { id: "glide", label: "대각선 글라이드", moves: ["glide"] },
  { id: "rotate_zoom", label: "미세 회전 줌", moves: ["rotate_zoom"] },
  { id: "perspective", label: "3D 원근 기울기", moves: ["perspective"] },
  { id: "impact_zoom", label: "임팩트 줌", moves: ["impact_zoom"] },
];
const MAKE_MODES = [
  { id: "2d", label: "2D" },
  { id: "25d", label: "2.5D" },
  { id: "ai", label: "AI" },
];
const AUDIO_ACCEPT = ".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif,audio/mpeg,audio/mp3,audio/wav,audio/mp4,audio/aac";
const PACKAGES = [
  { id: "시네마틱 글라이드", note: "보통 속도로 글라이드, 팬, 돌리를 사진마다 나눠 넣습니다." },
  { id: "다큐멘터리 브레스", note: "느린 속도로 돌리와 팬을 잔잔하게 이어 갑니다." },
  { id: "갤러리 클래식", note: "느린 속도로 돌리와 팬만 써서 전시처럼 보여 줍니다." },
  { id: "다이내믹 스토리", note: "빠른 속도로 임팩트 줌과 트럭을 넣고, 일부 컷에 핸드헬드를 켭니다." },
];
const SPEEDS = ["느림", "보통", "빠름"];
const MOTION_STYLES = ["연속 흐름", "부드러운 멈춤"];
const IMAGE_ACCEPT = ".jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp,image/jpeg,image/png,image/webp,image/tiff,image/bmp";
const STORE_KEY = "smartpic.mac.cuts";

function todayName() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

function folderFromFiles(files) {
  for (const file of files) {
    const relative = file.webkitRelativePath || "";
    const parts = relative.split("/").filter(Boolean);
    if (parts.length > 1) return parts[0];
  }
  return "";
}

async function readError(response) {
  try {
    const data = await response.json();
    return data.detail || data.message || "요청이 실패했습니다.";
  } catch {
    return "요청이 실패했습니다.";
  }
}

function readQuery() {
  try {
    return new URLSearchParams(window.location.search);
  } catch {
    return new URLSearchParams();
  }
}

function initialMode() {
  return readQuery().get("mode") === "detail" ? "detail" : "easy";
}

function cameraLabel(id) {
  return CAMERAS.find((item) => item.id === id)?.label || "돌리 인";
}

function familyOf(camera) {
  const name = String(camera || "");
  if (name.startsWith("dolly")) return "dolly";
  if (name.startsWith("truck")) return "truck";
  return TECHNIQUES.some((item) => item.id === name) ? name : "dolly";
}

function estimateSeconds(cards) {
  return cards.reduce((sum, card) => sum + Math.max(0.8, Number(card.duration) || 3), 0);
}

function emptyScenario() {
  return {
    sections: [
      { id: "intro", label: "도입", mood: "", pace: "느림", caption: "" },
      { id: "develop", label: "전개", mood: "", pace: "보통", caption: "" },
      { id: "climax", label: "절정", mood: "", pace: "빠름", caption: "" },
      { id: "outro", label: "마무리", mood: "", pace: "느림", caption: "" },
    ],
  };
}

function modeLabel(id) {
  return MODE_LABELS[id] || "2D";
}

function publicNote(note) {
  const text = String(note || "");
  const lower = text.toLowerCase();
  if (text.includes("429") || lower.includes("resource_exhausted") || (lower.includes("quota") && lower.includes("exceed"))) {
    return "촬영 추천 한도 초과";
  }
  if (text.includes("한도 초과") && text.includes("추천")) return "촬영 추천 한도 초과";
  if (lower.includes("no module named 'google'") || lower.includes('no module named "google"')) {
    return "제미나이 연결 모듈이 없어 촬영 추천을 건너뛰었습니다.";
  }
  if ((text.includes("촬영 추천을 받지 못했습니다") || text.includes("촬영 추천을 건너뛰었습니다")) && (text.includes("{") || lower.includes("permission_denied") || text.includes("403"))) {
    return "촬영 추천을 받지 못했습니다.";
  }
  return text.replace(/AIza[0-9A-Za-z_-]{8,}/g, "").replace(/([?&]key=)[^&\s]+/gi, "$1");
}

function recommendationText(card) {
  if (!card) return "";
  const camera = card.recommended_camera || card.camera || "dolly_in";
  const mode = card.recommended_mode || card.mode || "2d";
  if (!card.recommended_camera && !card.recommended_mode) return "";
  const modeText = mode === "25d" ? "2.5D" : mode === "ai" ? "AI" : "2D";
  return `추천: ${cameraLabel(camera)} · ${modeText}`;
}

function localCard(file, index) {
  return {
    photo: file.name,
    preview: URL.createObjectURL(file),
    mode: "2d",
    camera: index % 2 === 0 ? "pan" : "tilt",
    intensity: "보통",
    speed: "보통",
    motion_style: "연속 흐름",
    duration: 3,
    handheld: false,
    local: true,
  };
}

export default function App() {
  const [mode, setMode] = useState(initialMode);
  const [name, setName] = useState("");
  const [folderName, setFolderName] = useState("");
  const [preset, setPreset] = useState("따뜻한 필름");
  const [pack, setPack] = useState("시네마틱 글라이드");
  const [aspect, setAspect] = useState("16:9");
  const [photos, setPhotos] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [projectId, setProjectId] = useState("");
  const [project, setProject] = useState(null);
  const [job, setJob] = useState(null);
  const [phase, setPhase] = useState("form");
  const [watchId, setWatchId] = useState(0);
  const [localCards, setLocalCards] = useState([]);
  const [selected, setSelected] = useState(0);
  const [saveDir, setSaveDir] = useState("");
  const [saveNote, setSaveNote] = useState("");
  const [saveNeedPermission, setSaveNeedPermission] = useState(false);
  const [budgetKrw, setBudgetKrw] = useState(3000);
  const [aiStatus, setAiStatus] = useState(null);
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [geminiKeyNote, setGeminiKeyNote] = useState("");
  const [geminiKeySaved, setGeminiKeySaved] = useState(false);
  const [geminiUsingPass, setGeminiUsingPass] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get("settings") === "1";
    } catch {
      return false;
    }
  });
  const [folderChoices, setFolderChoices] = useState([]);
  const [folderPath, setFolderPath] = useState("");
  const [audioFile, setAudioFile] = useState(null);
  const [audioName, setAudioName] = useState("");
  const [preview, setPreview] = useState(null);
  const [scenarioOpen, setScenarioOpen] = useState(true);
  const [introTitle, setIntroTitle] = useState("");
  const [outroText, setOutroText] = useState("");
  const [scenario, setScenario] = useState(emptyScenario);
  const preparing = useRef(false);
  const pendingJoin = useRef(false);
  const pendingCuts = useRef(false);
  const dragIndex = useRef(null);
  const photoInput = useRef(null);
  const musicInput = useRef(null);

  const serverCards = project?.storyboard?.cards || [];
  const cards = serverCards.length ? serverCards : localCards;
  const current = cards[selected] || null;
  const cutFiles = project?.video?.cut_files || job?.cut_files || [];
  const aiCount = cards.filter((card) => (card.mode || "2d") === "ai").length;
  const estimatedKrw = Number(project?.storyboard?.cost?.estimated_krw || 0);
  const overBudget = estimatedKrw > Number(budgetKrw || 0);
  const totalSeconds = estimateSeconds(cards);
  const musicCount = audioName || project?.audio_file ? 1 : 0;
  const recommendNotes = (project?.notes || [])
    .map((note) => publicNote(note))
    .filter((note) => /추천|한도|열쇠|모듈/.test(note));

  const progressText = useMemo(() => {
    if (!job) return "사진을 올리는 중";
    if (job.message) return job.message;
    if (job.total) return `${job.current || 0} / ${job.total}장 작업 중`;
    return "작업 중";
  }, [job]);

  function rememberProject(id) {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify({ projectId: id, mode }));
    } catch {
      // 저장이 안 되어도 화면은 계속 씁니다.
    }
  }

  async function loadProject(id) {
    const response = await apiFetch(`/projects/${id}`);
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setProjectId(id);
    setProject(data);
    setPreset(data?.storyboard?.preset || "따뜻한 필름");
    setPack(data?.storyboard?.package || "시네마틱 글라이드");
    setAspect(data?.storyboard?.aspect || "16:9");
    setBudgetKrw(Number(data?.storyboard?.budget_krw ?? 3000));
    setIntroTitle(data?.storyboard?.intro_title || "");
    setOutroText(data?.storyboard?.outro_text || "");
    setScenario(data?.storyboard?.scenario?.sections ? data.storyboard.scenario : emptyScenario());
    if (data?.audio_file) setAudioName(String(data.audio_file).split("/").pop() || "배경음악");
    setName(data?.name || "");
    setLocalCards([]);
    setSelected(0);
    if ((data?.video?.cut_files || []).length || data?.video?.final_mp4) setPhase("done");
    else setPhase("form");
    rememberProject(id);
    loadPreview(id).catch(() => {});
    return data;
  }

  function imageFiles(fileList) {
    return [...fileList].filter((file) => file.type.startsWith("image/") || /\.(jpe?g|png|webp|tiff?|bmp)$/i.test(file.name));
  }

  function addPhotos(fileList) {
    const files = imageFiles(fileList);
    if (!files.length) return;
    const nextPhotos = [...photos, ...files];
    setPhotos(nextPhotos);
    setLocalCards((prev) => [...prev, ...files.map((file, index) => localCard(file, prev.length + index))]);
    const folder = folderFromFiles(files);
    if (folder) setFolderName(folder);
    startPrepare(nextPhotos);
  }

  function chooseDetailFolderFiles(fileList) {
    const files = imageFiles(fileList);
    if (!files.length) {
      setError("이 폴더에는 사진이 없습니다.");
      return;
    }
    const folder = folderFromFiles(files);
    if (folder) setFolderName(folder);
    setFolderPath(folder || "고른 폴더");
    setFolderChoices(files.map((file) => ({
      name: file.name,
      file,
      url: URL.createObjectURL(file),
      checked: true,
    })));
  }

  async function loadServerPhotoFolder() {
    const response = await apiFetch("/ui/photo-folder");
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setFolderPath(data.path || "");
    if (data.name) setFolderName(data.name);
    setFolderChoices((data.photos || []).map((item) => ({
      name: item.name,
      url: apiUrl(item.url),
      checked: true,
      fromServer: true,
    })));
  }

  function chooseDetailFolder() {
    setError("");
    const handler = window.webkit?.messageHandlers?.smartpic;
    if (handler) {
      handler.postMessage({ action: "choosePhotoFolder" });
      return;
    }
    const input = document.getElementById("detail-folder-input");
    if (input) input.click();
  }

  function toggleFolderChoice(name) {
    setFolderChoices((prev) => prev.map((item) => (item.name === name ? { ...item, checked: !item.checked } : item)));
  }

  async function makeFolderFilm() {
    const selectedChoices = folderChoices.filter((item) => item.checked);
    if (!selectedChoices.length) {
      setError("필요한 사진을 한 장 이상 골라 주세요.");
      return;
    }
    pendingJoin.current = true;
    if (selectedChoices.every((item) => item.fromServer)) {
      setError("");
      setBusy(true);
      setPhase("working");
      setJob({ percent: 1, message: "고른 사진으로 영상을 준비합니다" });
      try {
        const response = await apiFetch("/ui/mac-projects-from-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: name.trim(),
            folder_name: folderName || "",
            preset,
            aspect,
            names: selectedChoices.map((item) => item.name),
          }),
        });
        if (!response.ok) throw new Error(await readError(response));
        const created = await response.json();
        setProjectId(created.project_id);
        setProject(created.project);
        rememberProject(created.project_id);
        const prepare = await apiFetch(`/projects/${created.project_id}/prepare`, { method: "POST" });
        if (!prepare.ok) throw new Error(await readError(prepare));
        setJob(await prepare.json());
        setWatchId((n) => n + 1);
      } catch (err) {
        pendingJoin.current = false;
        setError(String(err.message || err));
        setPhase("form");
      } finally {
        setBusy(false);
      }
      return;
    }
    const files = selectedChoices.map((item) => item.file).filter(Boolean);
    setPhotos(files);
    setLocalCards(files.map((file, index) => localCard(file, index)));
    await startPrepare(files);
  }

  function onDrop(event) {
    event.preventDefault();
    addPhotos(event.dataTransfer.files);
  }

  async function createMacProject(fileList = photos) {
    const body = new FormData();
    body.append("name", name.trim());
    body.append("folder_name", folderName || "");
    body.append("preset", preset);
    body.append("aspect", aspect);
    body.append("cinematic_auto", "true");
    fileList.forEach((file) => body.append("photos", file));
    if (audioFile) body.append("audio", audioFile);
    const response = await apiFetch("/ui/mac-projects", { method: "POST", body });
    if (!response.ok) throw new Error(await readError(response));
    return response.json();
  }

  async function startPrepare(fileList = photos) {
    if (preparing.current) return;
    setError("");
    if (!fileList.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    preparing.current = true;
    setBusy(true);
    setPhase("working");
    setJob({ percent: 1, message: "사진을 올리는 중" });
    try {
      const created = await createMacProject(fileList);
      setProjectId(created.project_id);
      setProject(created.project);
      rememberProject(created.project_id);
      const response = await apiFetch(`/projects/${created.project_id}/prepare`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("form");
    } finally {
      preparing.current = false;
      setBusy(false);
    }
  }

  async function saveBoard(nextCards = cards, nextPreset = preset, nextAspect = aspect) {
    const response = await apiFetch(`/projects/${projectId}/storyboard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset: nextPreset,
        aspect: nextAspect,
        cards: mode === "detail" ? nextCards : nextCards.map((card) => ({ ...card, mode: "2d" })),
        cinematic_auto: false,
        lock_durations: true,
        budget_krw: budgetKrw,
        intro_title: introTitle || project?.storyboard?.intro_title,
        outro_text: outroText,
        scenario,
        package: pack,
      }),
    });
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setProject(data.project);
    return data.project;
  }

  async function updateCard(index, patch) {
    const next = cards.map((card, i) => (i === index ? { ...card, ...patch } : card));
    if (serverCards.length) {
      setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
      try {
        await saveBoard(next);
      } catch (err) {
        setError(String(err.message || err));
      }
      return;
    }
    setLocalCards(next);
  }

  async function changePackage(nextPack) {
    setPack(nextPack);
    if (!projectId || !serverCards.length) return;
    try {
      const response = await apiFetch(`/projects/${projectId}/storyboard`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preset,
          aspect,
          cards,
          cinematic_auto: false,
          lock_durations: true,
          budget_krw: budgetKrw,
          intro_title: project?.storyboard?.intro_title,
          package: nextPack,
          apply_package: true,
        }),
      });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setProject(data.project);
    } catch (err) {
      setError(String(err.message || err));
    }
  }

  async function changePreset(nextPreset) {
    setPreset(nextPreset);
    if (projectId && serverCards.length) {
      try {
        await saveBoard(cards, nextPreset, aspect);
      } catch (err) {
        setError(String(err.message || err));
      }
    }
  }

  async function changeAspect(nextAspect) {
    setAspect(nextAspect);
    if (projectId && serverCards.length) {
      try {
        await saveBoard(cards, preset, nextAspect);
      } catch (err) {
        setError(String(err.message || err));
      }
    }
  }

  async function startJoin() {
    setError("");
    if (!serverCards.length) {
      setError("사진을 분석한 뒤에 긴 영상을 만들 수 있습니다.");
      return;
    }
    if (overBudget) {
      setError("예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.");
      return;
    }
    setBusy(true);
    setPhase("working");
    try {
      await saveBoard(cards);
      const response = await apiFetch(`/projects/${projectId}/join`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("form");
    } finally {
      setBusy(false);
    }
  }

  async function moveCardTo(from, to) {
    if (to < 0 || to >= cards.length || from === to) return;
    const next = [...cards];
    const [picked] = next.splice(from, 1);
    next.splice(to, 0, picked);
    setSelected(to);
    if (serverCards.length) {
      setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
      try {
        await saveBoard(next);
      } catch (err) {
        setError(String(err.message || err));
      }
      return;
    }
    setLocalCards(next);
  }

  async function moveCard(index, direction) {
    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= cards.length) return;
    const next = [...cards];
    const [picked] = next.splice(index, 1);
    next.splice(nextIndex, 0, picked);
    setSelected(nextIndex);
    if (serverCards.length) {
      setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
      try {
        await saveBoard(next);
      } catch (err) {
        setError(String(err.message || err));
      }
      return;
    }
    setLocalCards(next);
  }

  async function startCuts(indexes) {
    setError("");
    if (!cards.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    if (!serverCards.length) {
      await startPrepare(photos);
      return;
    }
    if (overBudget) {
      setError("예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.");
      return;
    }
    setBusy(true);
    setPhase("working");
    try {
      await saveBoard(cards);
      const response = await apiFetch(`/projects/${projectId}/cuts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(indexes ? { indexes } : {}),
      });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("form");
    } finally {
      setBusy(false);
    }
  }

  async function cancelJob() {
    if (!projectId) return;
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 4000);
      const response = await apiFetch(`/projects/${projectId}/cancel`, { method: "POST", signal: controller.signal });
      clearTimeout(timer);
      if (!response.ok) throw new Error("취소를 보내지 못했습니다.");
    } catch {
      setError("서버가 응답하지 않아 취소하지 못했습니다. 앱을 다시 열어 주세요.");
      setPhase("form");
    }
  }

  async function loadGeminiKeyStatus() {
    const response = await apiFetch("/ui/gemini-key");
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setGeminiKeyNote(data.note || "");
    setGeminiKeySaved(Boolean(data.saved));
    setGeminiUsingPass(Boolean(data.using_pass));
    return data;
  }

  async function saveGeminiKey() {
    setError("");
    const key = geminiKeyInput.trim();
    if (!key) {
      setError("제미나이 키를 넣어 주세요.");
      return;
    }
    try {
      const response = await apiFetch("/ui/gemini-key", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key }),
      });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setGeminiKeyInput("");
      setGeminiKeyNote(data.note || "제미나이 키를 저장했습니다.");
      setGeminiKeySaved(Boolean(data.saved));
      setGeminiUsingPass(Boolean(data.using_pass));
      const status = await apiFetch("/ai/status");
      if (status.ok) setAiStatus(await status.json());
    } catch (err) {
      setError(String(err.message || err));
    }
  }

  async function loadSaveDir() {
    const response = await apiFetch("/ui/cut-save");
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setSaveDir(data.path || "");
    setSaveNeedPermission(Boolean(data.needs_permission));
    return data;
  }

  async function setSaveFolder(path) {
    const response = await apiFetch("/ui/cut-save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setSaveDir(data.path || "");
    setSaveNeedPermission(Boolean(data.needs_permission));
    setSaveNote(`저장 폴더를 ${data.path} 로 바꿨습니다.`);
    return data;
  }

  async function chooseSaveFolder() {
    setError("");
    setSaveNote("");
    const handler = window.webkit?.messageHandlers?.smartpic;
    if (handler) {
      handler.postMessage({ action: "chooseCutSaveFolder" });
      return;
    }
    const typed = window.prompt("촬영 컷을 넣을 폴더의 전체 경로를 적어 주세요.", saveDir || "");
    if (!typed) return;
    try {
      await setSaveFolder(typed);
    } catch (err) {
      setError(String(err.message || err));
    }
  }

  async function saveOneCut(clip) {
    setError("");
    setSaveNote("");
    try {
      const response = await apiFetch(`/projects/${projectId}/cuts/${encodeURIComponent(clip.file)}/save`, {
        method: "POST",
      });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setSaveNote(`저장했습니다: ${data.saved_path}`);
      await loadProject(projectId);
      setPhase("done");
    } catch (err) {
      setError(String(err.message || err));
    }
  }

  function resetHome() {
    setPhase("form");
    setProjectId("");
    setProject(null);
    setJob(null);
    setError("");
    setPhotos([]);
    setLocalCards([]);
    setSelected(0);
    setFolderChoices([]);
    setFolderPath("");
    setAudioFile(null);
    setAudioName("");
    setPreview(null);
    setIntroTitle("");
    setOutroText("");
    setScenario(emptyScenario());
    pendingJoin.current = false;
    pendingCuts.current = false;
    try {
      sessionStorage.removeItem(STORE_KEY);
    } catch {
      // 저장소를 비우지 못해도 화면은 처음으로 돌아갑니다.
    }
  }

  useEffect(() => {
    const query = readQuery();
    const fromQuery = query.get("project");
    let stored = "";
    try {
      stored = JSON.parse(sessionStorage.getItem(STORE_KEY) || "{}").projectId || "";
    } catch {
      stored = "";
    }
    const id = fromQuery || stored;
    loadSaveDir().catch((err) => setError(String(err.message || err)));
    loadGeminiKeyStatus().catch((err) => setError(String(err.message || err)));
    apiFetch("/ai/status")
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (data) setAiStatus(data);
      })
      .catch(() => {});
    const onFolder = () => {
      loadSaveDir().catch((err) => setError(String(err.message || err)));
    };
    const onPhotoFolder = () => {
      loadServerPhotoFolder().catch((err) => setError(String(err.message || err)));
    };
    window.addEventListener("smartpic-save-folder", onFolder);
    window.addEventListener("smartpic-photo-folder", onPhotoFolder);
    if (!id) {
      return () => {
        window.removeEventListener("smartpic-save-folder", onFolder);
        window.removeEventListener("smartpic-photo-folder", onPhotoFolder);
      };
    }
    loadProject(id).catch((err) => setError(String(err.message || err)));
    return () => {
      window.removeEventListener("smartpic-save-folder", onFolder);
      window.removeEventListener("smartpic-photo-folder", onPhotoFolder);
    };
  }, []);

  useEffect(() => {
    if (phase !== "working" || !projectId) return undefined;
    const source = new EventSource(apiUrl(`/projects/${projectId}/events`));
    source.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setJob(data);
      if (data.status === "prepared") {
        const nextProject = data.project;
        if (nextProject) {
          setProject(nextProject);
          setBudgetKrw(Number(nextProject?.storyboard?.budget_krw ?? 3000));
        } else loadProject(projectId).catch((err) => setError(String(err.message || err)));
        setLocalCards([]);
        setSelected(0);
        rememberProject(projectId);
        source.close();
        if (pendingJoin.current) {
          pendingJoin.current = false;
          startJoin();
          return;
        }
        setPhase("form");
        if (pendingCuts.current) {
          pendingCuts.current = false;
          startCuts(null);
          return;
        }
        loadPreview(projectId).catch(() => {});
      }
      if (data.status === "review") {
        const nextProject = data.project;
        if (nextProject) setProject(nextProject);
        else loadProject(projectId).catch((err) => setError(String(err.message || err)));
        setPhase("review");
        source.close();
      }
      if (data.status === "done") {
        const nextProject = data.project;
        if (nextProject) setProject(nextProject);
        else loadProject(projectId).catch((err) => setError(String(err.message || err)));
        window.webkit?.messageHandlers?.smartpic?.postMessage({ action: "copyCuts", projectId });
        loadSaveDir().catch(() => {});
        setPhase("done");
        source.close();
      }
      if (data.status === "error" || data.status === "cancelled") {
        setError(data.message || "작업이 멈췄습니다.");
        setPhase("form");
        source.close();
      }
    };
    source.onerror = () => {
      source.close();
    };
    let misses = 0;
    const watch = setInterval(() => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 3000);
      fetch(apiUrl(`/projects/${projectId}/job`), { signal: controller.signal })
        .then((response) => (response.ok ? response.json() : Promise.reject(new Error("진행 조회 실패"))))
        .then((data) => {
          misses = 0;
          setJob(data);
          if (data.status === "error" || data.status === "cancelled") {
            setError(data.message || "작업이 멈췄습니다.");
            setPhase("form");
          }
        })
        .catch(() => {
          misses += 1;
          if (misses >= 2) {
            setError("서버가 응답하지 않습니다. 앱을 다시 열어 주세요.");
            setPhase("form");
          }
        })
        .finally(() => clearTimeout(timer));
    }, 2000);
    return () => {
      source.close();
      clearInterval(watch);
    };
  }, [phase, projectId, watchId]);

  async function loadPreview(id = projectId) {
    if (!id) return null;
    const response = await apiFetch(`/projects/${id}/preview`);
    if (!response.ok) return null;
    const data = await response.json();
    setPreview(data);
    return data;
  }

  async function pickMusic(file) {
    if (!file) return;
    setAudioFile(file);
    setAudioName(file.name);
    if (!projectId) return;
    const body = new FormData();
    body.append("audio", file);
    const response = await apiFetch(`/projects/${projectId}/audio`, { method: "POST", body });
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setProject(data.project);
    await loadPreview(projectId);
  }

  async function runScenario() {
    setError("");
    if (!projectId || !serverCards.length) {
      setError("사진을 분석한 뒤에 시나리오를 구성할 수 있습니다.");
      return;
    }
    setBusy(true);
    try {
      const response = await apiFetch(`/projects/${projectId}/scenario`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setProject(data.project);
      setIntroTitle(data.project?.storyboard?.intro_title || "");
      setOutroText(data.project?.storyboard?.outro_text || "");
      setScenario(data.project?.storyboard?.scenario?.sections ? data.project.storyboard.scenario : emptyScenario());
      setScenarioOpen(true);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  async function saveScenario() {
    if (!projectId || !serverCards.length) return;
    await saveBoard(cards);
  }

  async function reviewAction(action, clipIndex) {
    setError("");
    if (overBudget && action === "regenerate") {
      setError("예상 비용이 예산 상한을 넘어 다시 생성할 수 없습니다.");
      return;
    }
    setBusy(true);
    setPhase("working");
    try {
      const response = await apiFetch(`/projects/${projectId}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, clip_index: clipIndex }),
      });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("review");
    } finally {
      setBusy(false);
    }
  }

  function startEasyMake() {
    if (!cards.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    if (!serverCards.length) {
      pendingCuts.current = true;
      startPrepare(photos);
      return;
    }
    startCuts(null);
  }

  function cardImage(card) {
    if (!card) return "";
    if (card.preview) return card.preview;
    if (projectId && card.photo) return apiUrl(`/projects/${projectId}/media/preprocessed/${card.photo}`);
    return "";
  }

  function renderPhotoSettings(card, index, detail) {
    if (!card) return null;
    return (
      <div className="card selected-card">
        {cardImage(card) ? <img src={cardImage(card)} alt="" /> : <div className="thumb" />}
        <div>
          <strong>{index + 1}. {card.photo}</strong>
          <p className="note">{detail ? "이 사진의 기법, 속도, 움직임 방식, 길이를 고릅니다." : "간편 패키지가 사진마다 기법과 속도를 나눠 넣습니다. 이 사진의 기법만 바꿀 수 있습니다."}</p>
          {recommendationText(card) && <p className="note">{recommendationText(card)}. 아래에서 바꿀 수 있습니다.</p>}
          <label>{detail ? "촬영 기법" : "이 사진의 기법"}</label>
          <div className="chips compact">
            {CAMERAS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={(card.camera || "dolly_in") === item.id ? "on" : "ghost"}
                onClick={() => updateCard(index, { camera: item.id, mode: "2d" })}
              >
                {item.label}
              </button>
            ))}
          </div>
          {detail && (
            <>
              <div className="card-grid">
                <div>
                  <label>속도</label>
                  <div className="chips compact">
                    {SPEEDS.map((item) => (
                      <button
                        key={item}
                        type="button"
                        className={(card.speed || "보통") === item ? "on" : "ghost"}
                        onClick={() => updateCard(index, { speed: item })}
                      >
                        {item}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label>재생 길이(초)</label>
                  <input
                    type="number"
                    min="0.8"
                    max="12"
                    step="0.1"
                    value={card.duration ?? 3}
                    onChange={(e) => updateCard(index, { duration: Number(e.target.value) })}
                  />
                </div>
              </div>
              <label>움직임 방식</label>
              <div className="chips compact">
                {MOTION_STYLES.map((item) => (
                  <button
                    key={item}
                    type="button"
                    className={(card.motion_style || "연속 흐름") === item ? "on" : "ghost"}
                    onClick={() => updateCard(index, { motion_style: item })}
                  >
                    {item}
                  </button>
                ))}
              </div>
              <p className="note">연속 흐름은 처음부터 끝까지 움직입니다. 부드러운 멈춤은 양 끝만 더 천천히 움직입니다.</p>
              <label className="check">
                <input
                  type="checkbox"
                  checked={Boolean(card.handheld)}
                  onChange={(e) => updateCard(index, { handheld: e.target.checked })}
                />
                핸드헬드 켜기
              </label>
              <div className="row tight">
                <button type="button" className="ghost" onClick={() => moveCard(index, -1)} disabled={index === 0}>앞으로</button>
                <button type="button" className="ghost" onClick={() => moveCard(index, 1)} disabled={index >= cards.length - 1}>뒤로</button>
              </div>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Smart-PIC</div>
        <div className="modes">
          <button type="button" className={mode === "easy" ? "on" : ""} onClick={() => setMode("easy")}>
            간편 모드
          </button>
          <button type="button" className={mode === "detail" ? "on" : ""} onClick={() => setMode("detail")}>
            세부 모드
          </button>
        </div>
        <div className="top-actions">
          {geminiUsingPass && <span className="gemini-badge">Gemini 연결됨 (.pass)</span>}
          <button type="button" className="ghost" onClick={() => setSettingsOpen(true)}>설정</button>
        </div>
      </header>

      {settingsOpen && (
        <div className="modal-back" onClick={() => setSettingsOpen(false)}>
          <div className="modal" onClick={(event) => event.stopPropagation()}>
            <strong>설정</strong>
            <label>제미나이 키</label>
            <p className="note">{geminiKeyNote || "키 값은 저장한 뒤 다시 보여 주지 않습니다."}</p>
            <input
              type="password"
              autoComplete="off"
              value={geminiKeyInput}
              onChange={(e) => setGeminiKeyInput(e.target.value)}
              placeholder="제미나이 키를 넣어 주세요"
            />
            <div className="row tight">
              <button type="button" className="ghost" onClick={saveGeminiKey}>키 저장</button>
            </div>
            <label>저장 폴더</label>
            <p className="meta">{saveDir || "동영상 폴더의 Smart PIC"}</p>
            {saveNeedPermission && (
              <p className="error">동영상 폴더에 쓸 권한이 없습니다. 폴더 고르기를 눌러 주세요.</p>
            )}
            <div className="row tight">
              <button type="button" className="ghost" onClick={chooseSaveFolder}>폴더 고르기</button>
              <button type="button" onClick={() => setSettingsOpen(false)}>닫기</button>
            </div>
          </div>
        </div>
      )}

      <div className="panel">
        {phase === "working" && (
          <>
            <p>{progressText}</p>
            <div className="progress">
              <div style={{ width: `${job?.percent || 0}%` }} />
            </div>
            <p className="meta">{job?.percent || 0}%</p>
            <div className="row">
              <button className="danger" onClick={cancelJob}>취소</button>
            </div>
          </>
        )}

        {phase === "form" && mode !== "detail" && (
          <>
            <input
              ref={photoInput}
              className="hidden-file"
              type="file"
              accept={IMAGE_ACCEPT}
              multiple
              onChange={(e) => {
                addPhotos(e.target.files);
                e.target.value = "";
              }}
            />
            <input
              ref={musicInput}
              className="hidden-file"
              type="file"
              accept={AUDIO_ACCEPT}
              onChange={(e) => {
                pickMusic(e.target.files[0]).catch((err) => setError(String(err.message || err)));
                e.target.value = "";
              }}
            />
            <div className="easy-picks">
              <button type="button" onClick={() => photoInput.current?.click()}>사진 불러오기</button>
              <button type="button" className="ghost" onClick={() => musicInput.current?.click()}>배경음악 선택</button>
            </div>
            <p className="meta">사진 {cards.length}장 · 배경음악 {musicCount}개 · 예상 길이 {Math.round(totalSeconds)}초</p>
            {cards.length > 0 && (
              <div className="mini-thumbs">
                {cards.map((card, index) => (
                  cardImage(card) ? <img key={`${card.photo}-${index}`} src={cardImage(card)} alt="" /> : null
                ))}
              </div>
            )}
            <label>연출 패키지</label>
            <div className="grid-4">
              {PACKAGES.map((item) => (
                <button key={item.id} type="button" className={pack === item.id ? "choice on" : "choice"} onClick={() => changePackage(item.id)}>
                  {item.id}
                </button>
              ))}
            </div>
            <label>필름 프리셋</label>
            <div className="grid-3">
              {PRESETS.map((item) => (
                <button key={item} type="button" className={preset === item ? "choice on" : "choice"} onClick={() => changePreset(item)}>
                  {item}
                </button>
              ))}
            </div>
            <label>화면 비율</label>
            <div className="grid-3">
              {ASPECTS.map((item) => (
                <button key={item} type="button" className={aspect === item ? "choice on" : "choice"} onClick={() => changeAspect(item)}>
                  {item}
                </button>
              ))}
            </div>
            <div className="row">
              <button className="ghost" onClick={resetHome}>처음으로</button>
              <button onClick={startEasyMake} disabled={busy || !cards.length || overBudget}>
                시네마틱 영상 만들기 · 약 {Math.round(totalSeconds)}초
              </button>
            </div>
          </>
        )}

        {phase === "form" && mode === "detail" && (
          <>
            <div className="detail-stats">
              <span>사진 {cards.length}장</span>
              <span>예상 길이 {Math.round(totalSeconds)}초</span>
              <span>AI 컷 {aiCount}장</span>
              <span>예상 {estimatedKrw.toLocaleString("ko-KR")}원</span>
              <label className="budget-inline">
                예산 상한
                <input
                  type="number"
                  min="0"
                  step="100"
                  value={budgetKrw}
                  onChange={(e) => setBudgetKrw(Number(e.target.value))}
                  onBlur={() => {
                    if (projectId && serverCards.length) saveBoard(cards).catch((err) => setError(String(err.message || err)));
                  }}
                />
                원
              </label>
            </div>
            {overBudget && <p className="error">예상 비용이 예산 상한을 넘어 생성을 잠갔습니다.</p>}
            {aiStatus?.note && <p className="note">{aiStatus.note}</p>}
            {recommendNotes.map((note) => (
              <p className={note.includes("한도 초과") ? "error" : "note"} key={note}>{note}</p>
            ))}

            <input
              ref={photoInput}
              className="hidden-file"
              type="file"
              accept={IMAGE_ACCEPT}
              multiple
              onChange={(e) => {
                addPhotos(e.target.files);
                e.target.value = "";
              }}
            />
            <input
              ref={musicInput}
              className="hidden-file"
              type="file"
              accept={AUDIO_ACCEPT}
              onChange={(e) => {
                pickMusic(e.target.files[0]).catch((err) => setError(String(err.message || err)));
                e.target.value = "";
              }}
            />
            <div className="easy-picks">
              <button type="button" onClick={() => photoInput.current?.click()}>사진 불러오기</button>
              <button type="button" className="ghost" onClick={() => musicInput.current?.click()}>배경음악 선택</button>
              <button type="button" className="ghost" onClick={runScenario} disabled={busy || !serverCards.length}>
                AI 감독 자동 시나리오 구성
              </button>
            </div>

            <button type="button" className="ghost fold" onClick={() => setScenarioOpen((now) => !now)}>
              시나리오 {scenarioOpen ? "접기" : "펼치기"}
            </button>
            {scenarioOpen && (
              <div className="scenario">
                <label>도입 제목</label>
                <input type="text" value={introTitle} onChange={(e) => setIntroTitle(e.target.value)} onBlur={() => saveScenario().catch((err) => setError(String(err.message || err)))} />
                {(scenario.sections || []).map((section, sectionIndex) => (
                  <div className="scenario-row" key={section.id}>
                    <strong>{section.label}</strong>
                    <input
                      type="text"
                      value={section.mood}
                      placeholder="분위기"
                      onChange={(e) => {
                        const next = { sections: scenario.sections.map((item, i) => (i === sectionIndex ? { ...item, mood: e.target.value } : item)) };
                        setScenario(next);
                      }}
                    />
                    <select
                      value={section.pace}
                      onChange={(e) => {
                        const next = { sections: scenario.sections.map((item, i) => (i === sectionIndex ? { ...item, pace: e.target.value } : item)) };
                        setScenario(next);
                      }}
                    >
                      {SPEEDS.map((item) => <option key={item}>{item}</option>)}
                    </select>
                    <input
                      type="text"
                      value={section.caption}
                      placeholder="구간 자막"
                      onChange={(e) => {
                        const next = { sections: scenario.sections.map((item, i) => (i === sectionIndex ? { ...item, caption: e.target.value } : item)) };
                        setScenario(next);
                      }}
                    />
                  </div>
                ))}
                <label>마무리 문구</label>
                <input type="text" value={outroText} placeholder="비워 두면 마무리 문구를 넣지 않습니다" onChange={(e) => setOutroText(e.target.value)} onBlur={() => saveScenario().catch((err) => setError(String(err.message || err)))} />
                <div className="row tight">
                  <button type="button" className="ghost" onClick={() => saveScenario().catch((err) => setError(String(err.message || err)))}>시나리오 저장</button>
                </div>
              </div>
            )}

            <div className="cut-cards">
              {cards.map((card, index) => {
                const family = familyOf(card.camera);
                const technique = TECHNIQUES.find((item) => item.id === family) || TECHNIQUES[0];
                return (
                  <div
                    key={`${card.photo}-${index}`}
                    className="cut-card"
                    draggable
                    onDragStart={() => { dragIndex.current = index; }}
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={(event) => {
                      event.preventDefault();
                      const from = dragIndex.current;
                      dragIndex.current = null;
                      if (from === null || from === index) return;
                      moveCardTo(from, index);
                    }}
                  >
                    {cardImage(card) ? <img src={cardImage(card)} alt="" /> : <div className="thumb" />}
                    <div>
                      <strong>{index + 1}. {card.photo}</strong>
                      {recommendationText(card) && <p className="note">{recommendationText(card)}</p>}
                      <label>생성 방식</label>
                      <div className="grid-3">
                        {MAKE_MODES.map((item) => (
                          <button key={item.id} type="button" className={(card.mode || "2d") === item.id ? "choice on" : "choice"} onClick={() => updateCard(index, { mode: item.id })}>
                            {item.label}
                          </button>
                        ))}
                      </div>
                      <label>촬영 기법</label>
                      <div className="grid-4">
                        {TECHNIQUES.map((item) => (
                          <button key={item.id} type="button" className={family === item.id ? "choice on" : "choice"} onClick={() => updateCard(index, { camera: item.moves[0] })}>
                            {item.label}
                          </button>
                        ))}
                      </div>
                      {technique.moves.length > 1 && (
                        <div className="grid-3">
                          {technique.moves.map((move) => (
                            <button key={move} type="button" className={(card.camera || "dolly_in") === move ? "choice on" : "choice"} onClick={() => updateCard(index, { camera: move })}>
                              {cameraLabel(move)}
                            </button>
                          ))}
                        </div>
                      )}
                      <label>속도</label>
                      <div className="grid-3">
                        {SPEEDS.map((item) => (
                          <button key={item} type="button" className={(card.speed || "보통") === item ? "choice on" : "choice"} onClick={() => updateCard(index, { speed: item })}>
                            {item}
                          </button>
                        ))}
                      </div>
                      <label>움직임 방식</label>
                      <div className="grid-3">
                        {MOTION_STYLES.map((item) => (
                          <button key={item} type="button" className={(card.motion_style || "연속 흐름") === item ? "choice on" : "choice"} onClick={() => updateCard(index, { motion_style: item })}>
                            {item}
                          </button>
                        ))}
                      </div>
                      <label className="check">
                        <input type="checkbox" checked={Boolean(card.handheld)} onChange={(e) => updateCard(index, { handheld: e.target.checked })} />
                        핸드헬드
                      </label>
                      <label>재생 길이(초)</label>
                      <input type="number" min="0.8" max="12" step="0.1" value={card.duration ?? 3} onChange={(e) => updateCard(index, { duration: Number(e.target.value) })} />
                      {(card.mode || "2d") === "25d" && (
                        <div className="card-grid">
                          <div>
                            <label>깊이 강도</label>
                            <input type="range" min="0" max="100" value={card.depth_strength ?? 50} onChange={(e) => updateCard(index, { depth_strength: Number(e.target.value) })} />
                          </div>
                          <div>
                            <label>초점 흐림</label>
                            <input type="range" min="0" max="100" value={card.focus_blur ?? 0} onChange={(e) => updateCard(index, { focus_blur: Number(e.target.value) })} />
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            <label>배경음악과 컷</label>
            <Waveform peaks={preview?.waveform || []} cuts={preview?.cuts || cards} />
            <p className="meta">{preview?.has_audio ? "배경음악 파형" : "배경음악이 없으면 컷 길이만 보여 줍니다."}</p>
            {cutFiles[0] && (
              <video className="preview-low" src={apiUrl(cutFiles[0].url)} controls muted />
            )}
            {!cutFiles.length && cards[0] && cardImage(cards[0]) && (
              <img className="preview-low" src={cardImage(cards[0])} alt="" />
            )}

            <div className="row">
              <button className="ghost" onClick={resetHome}>처음으로</button>
              <button onClick={startJoin} disabled={busy || !serverCards.length || overBudget}>
                영상 만들기 · 약 {Math.round(totalSeconds)}초
              </button>
            </div>
          </>
        )}

        {(phase === "review" || phase === "done") && (
          <>
            {phase === "review" && <p>AI 컷을 확인하세요. 어색하면 그 컷만 다시 만들거나 2.5D로 바꾼 뒤 다시 합칩니다.</p>}
            {phase === "done" && project?.video?.final_mp4 && (
              <>
                <p>완성 영상이 준비됐습니다.</p>
                <video src={apiUrl(`/projects/${projectId}/final.mp4`)} controls />
              </>
            )}
            {phase === "done" && !project?.video?.final_mp4 && (
              <p>사진마다 촬영 컷 파일이 따로 있습니다.</p>
            )}
            {cutFiles.map((clip) => (
              <div className="card" key={clip.file}>
                <video className="preview-low" src={apiUrl(clip.url)} controls />
                <div>
                  <strong>{Number(clip.index) + 1}. {clip.photo}</strong>
                  {clip.mode && <p className="note">방식: {clip.mode === "25d" ? "2.5D" : clip.mode === "ai" ? "AI" : "2D"}</p>}
                  {(phase === "review" || clip.mode === "ai") && (
                    <div className="row tight">
                      <button type="button" className="ghost" onClick={() => reviewAction("regenerate", clip.index)} disabled={busy || overBudget}>이 컷 다시 생성</button>
                      <button type="button" className="ghost" onClick={() => reviewAction("replace25d", clip.index)} disabled={busy}>2.5D로 바꾸기</button>
                    </div>
                  )}
                </div>
              </div>
            ))}
            <div className="row">
              {phase === "review" && (
                <button type="button" onClick={() => reviewAction("finish")} disabled={busy || overBudget}>다시 합치기</button>
              )}
              {project?.video?.final_mp4 && (
                <a className="button-link" href={apiUrl(`/projects/${projectId}/final.mp4`)} download="Smart-PIC.mp4">완성 영상 저장</a>
              )}
              {(project?.video?.final_mp4 || phase === "done") && projectId && (
                <a className="button-link ghost-link" href={apiUrl(`/projects/${projectId}/fcpxml`)} download="timeline.fcpxml">FCPXML 저장</a>
              )}
              <button className="ghost" onClick={() => setPhase("form")}>설정으로 돌아가기</button>
              <button className="ghost" onClick={resetHome}>처음으로</button>
            </div>
          </>
        )}

        <p className="save-line">저장 위치: {saveDir || "동영상 폴더의 Smart PIC"}</p>
        {saveNote && <p className="note">{saveNote}</p>}
        {error && <p className="error">{error}</p>}
      </div>
    </div>
  );
}

function Waveform({ peaks, cuts }) {
  const width = 640;
  const height = 72;
  const bars = peaks.length ? peaks : Array.from({ length: 48 }, () => 0.15);
  return (
    <div className="wave">
      <svg viewBox={`0 0 ${width} ${height}`} width="100%" height="72" aria-hidden="true">
        {bars.map((peak, index) => {
          const x = (index / bars.length) * width;
          const h = Math.max(2, Number(peak) * (height - 8));
          return <rect key={index} x={x} y={(height - h) / 2} width={Math.max(1, width / bars.length - 1)} height={h} fill="#8a8a8a" />;
        })}
      </svg>
      <div className="cut-blocks">
        {(cuts || []).map((cut, index) => (
          <span key={`${cut.photo || index}-${index}`}>{index + 1}</span>
        ))}
      </div>
    </div>
  );
}
