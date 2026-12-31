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
  { id: "handheld", label: "핸드헬드" },
];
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
  return `추천: ${cameraLabel(camera)} · 2D 움직임`;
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
  const [folderChoices, setFolderChoices] = useState([]);
  const [folderPath, setFolderPath] = useState("");
  const preparing = useRef(false);
  const pendingJoin = useRef(false);

  const serverCards = project?.storyboard?.cards || [];
  const cards = serverCards.length ? serverCards : localCards;
  const current = cards[selected] || null;
  const cutFiles = project?.video?.cut_files || job?.cut_files || [];
  const aiCount = cards.filter((card) => (card.mode || "2d") === "ai").length;
  const estimatedKrw = Number(project?.storyboard?.cost?.estimated_krw || 0);
  const overBudget = aiCount > 0 && estimatedKrw > Number(budgetKrw || 0);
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
    setName(data?.name || "");
    setLocalCards([]);
    setSelected(0);
    if ((data?.video?.cut_files || []).length || data?.video?.final_mp4) setPhase("done");
    else setPhase("form");
    rememberProject(id);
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
        cards: nextCards,
        cinematic_auto: false,
        lock_durations: true,
        budget_krw: budgetKrw,
        intro_title: project?.storyboard?.intro_title,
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
    await apiFetch(`/projects/${projectId}/cancel`, { method: "POST" });
  }

  async function loadGeminiKeyStatus() {
    const response = await apiFetch("/ui/gemini-key");
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setGeminiKeyNote(data.note || "");
    setGeminiKeySaved(Boolean(data.saved));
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
    pendingJoin.current = false;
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
    source.onerror = () => source.close();
    return () => source.close();
  }, [phase, projectId, watchId]);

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
        <div />
      </header>

      <div className="panel">
        {phase === "working" && (
          <>
            <p>{progressText}</p>
            <div className="progress">
              <div style={{ width: `${job?.percent || 0}%` }} />
            </div>
            <p className="meta">{job?.percent || 0}%</p>
            <div className="row">
              <button className="danger" onClick={cancelJob}>
                취소
              </button>
            </div>
          </>
        )}

        {phase !== "working" && (
          <>
            <label>프로젝트 이름</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={folderName || todayName()}
            />
            <p className="note">비우면 {folderName ? `사진 폴더 이름 '${folderName}'` : `오늘 날짜 ${todayName()}`}를 씁니다.</p>
            <label>사진</label>
            <div className="drop compact" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
              <strong>사진을 한 장씩 고르거나, 여러 장을 넣어 사진마다 따로 만듭니다</strong>
              <input
                type="file"
                accept={IMAGE_ACCEPT}
                multiple
                onChange={(e) => addPhotos(e.target.files)}
              />
              <div className="meta">
                {cards.length ? `${cards.length}장 · 사진마다 효과와 설정을 고릅니다.` : "아직 사진이 없습니다."}
              </div>
            </div>
            {recommendNotes.map((note) => (
              <p className={note.includes("한도 초과") ? "error" : "note"} key={note}>{note}</p>
            ))}

            {mode !== "detail" && (
              <div>
                <label>간편 패키지</label>
                <p className="note">하나를 고르면 모든 사진에 같은 속도와 기법 조합이 들어갑니다. 컷은 2D로 움직입니다.</p>
                <div className="chips">
                  {PACKAGES.map((item) => (
                    <button key={item.id} type="button" className={pack === item.id ? "on" : "ghost"} onClick={() => changePackage(item.id)}>
                      {item.id}
                    </button>
                  ))}
                </div>
                <p className="note">{PACKAGES.find((item) => item.id === pack)?.note}</p>
              </div>
            )}

            {mode === "detail" && (
              <div className="save-folder">
                <label>사진 폴더</label>
                <p className="note">폴더를 고른 뒤 필요한 사진만 골라 긴 영상을 만듭니다.</p>
                <p className="meta">{folderPath || "아직 폴더를 고르지 않았습니다."}</p>
                <div className="row tight">
                  <button type="button" className="ghost" onClick={chooseDetailFolder}>사진 폴더 고르기</button>
                </div>
                <input
                  id="detail-folder-input"
                  type="file"
                  accept={IMAGE_ACCEPT}
                  multiple
                  webkitdirectory=""
                  directory=""
                  hidden
                  onChange={(e) => chooseDetailFolderFiles(e.target.files)}
                />
                {folderChoices.length > 0 && (
                  <div className="folder-choices">
                    {folderChoices.map((item) => (
                      <label className="check" key={item.name}>
                        <input
                          type="checkbox"
                          checked={Boolean(item.checked)}
                          onChange={() => toggleFolderChoice(item.name)}
                        />
                        {item.url ? <img src={item.url} alt="" /> : null}
                        {item.name}
                      </label>
                    ))}
                    <div className="row tight">
                      <button type="button" onClick={makeFolderFilm} disabled={busy}>고른 사진으로 긴 영상 만들기</button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {cards.length > 0 && (
              <div className="photo-list">
                {cards.map((card, index) => (
                  <button
                    key={`${card.photo}-${index}`}
                    type="button"
                    className={selected === index ? "photo-pick on" : "photo-pick"}
                    onClick={() => setSelected(index)}
                  >
                    {cardImage(card) ? <img src={cardImage(card)} alt="" /> : <div className="thumb" />}
                    <span>{index + 1}</span>
                    <small>{cameraLabel(card.camera)}{card.speed ? ` · ${card.speed}` : ""}</small>
                  </button>
                ))}
              </div>
            )}

            {renderPhotoSettings(current, selected, mode === "detail")}

            {mode === "detail" && cards.length > 0 && (
              <div className="ai-budget">
                <label>AI 컷</label>
                <p className="meta">AI 컷 {aiCount}장 · 예상 {estimatedKrw.toLocaleString("ko-KR")}원 · 예산 상한 {Number(budgetKrw || 0).toLocaleString("ko-KR")}원</p>
                {project?.storyboard?.intro_title && (
                  <p className="note">도입 제목: {project.storyboard.intro_title}</p>
                )}
                {aiStatus?.note && <p className="note">{aiStatus.note}</p>}
                <label>예산 상한(원)</label>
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
                {overBudget && (
                  <p className="error">예상 비용이 예산 상한을 넘어 촬영 컷 만들기 단추를 잠갔습니다.</p>
                )}
              </div>
            )}
            {mode !== "detail" && project?.storyboard?.intro_title && (
              <p className="note">도입 제목: {project.storyboard.intro_title}</p>
            )}

            <label>프리셋</label>
            <div className="chips">
              {PRESETS.map((item) => (
                <button key={item} type="button" className={preset === item ? "on" : "ghost"} onClick={() => changePreset(item)}>
                  {item}
                </button>
              ))}
            </div>
            <label>비율</label>
            <div className="chips">
              {ASPECTS.map((item) => (
                <button key={item} type="button" className={aspect === item ? "on" : "ghost"} onClick={() => changeAspect(item)}>
                  {item}
                </button>
              ))}
            </div>
            <label>제미나이 키</label>
            <div className="save-folder">
              <p className="note">{geminiKeyNote || "키 값은 저장한 뒤 다시 보여 주지 않습니다."}</p>
              {geminiKeySaved && <p className="meta">앱에 키가 저장되어 있습니다.</p>}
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
            </div>
            <label>저장 폴더</label>
            <div className="save-folder">
              <p className="meta">{saveDir || "동영상 폴더의 Smart PIC"}</p>
              <p className="note">완성된 컷은 이 폴더에 장마다 따로 넣습니다. 기본 위치는 동영상 폴더의 Smart PIC 입니다.</p>
              {saveNeedPermission && (
                <p className="error">동영상 폴더에 쓸 권한이 없습니다. 폴더 고르기를 눌러 동영상 폴더의 Smart PIC을 허락해 주세요.</p>
              )}
              <div className="row tight">
                <button type="button" className="ghost" onClick={chooseSaveFolder}>폴더 고르기</button>
              </div>
            </div>
            <div className="row">
              <button className="ghost" onClick={resetHome}>처음으로</button>
              <button onClick={() => startCuts([selected])} disabled={busy || !serverCards.length || overBudget}>
                이 사진 촬영 컷 만들기
              </button>
              {cards.length > 1 && (
                <button className="ghost" onClick={() => startCuts(null)} disabled={busy || !serverCards.length || overBudget}>
                  추천대로 모두 각각 만들기
                </button>
              )}
              {mode === "detail" && cards.length > 1 && (
                <button type="button" className="ghost" onClick={startJoin} disabled={busy || !serverCards.length || overBudget}>
                  이어 붙여 긴 영상 만들기
                </button>
              )}
            </div>
          </>
        )}

        {phase === "done" && (
          <>
            {project?.video?.final_mp4 ? (
              <>
                <p>컷을 이어 긴 영상을 만들었습니다.</p>
                <video src={apiUrl(`/projects/${projectId}/final.mp4`)} controls />
                {project?.video?.final_saved_path && <p className="note">저장됨: {project.video.final_saved_path}</p>}
              </>
            ) : (
              <p>사진마다 촬영 컷 파일이 따로 있습니다. 한 편으로 합치지 않았습니다.</p>
            )}
            {saveDir && <p className="note">저장 폴더: {saveDir}</p>}
            {saveNeedPermission && (
              <p className="error">사진 폴더에 쓸 권한이 없습니다. 폴더 고르기를 눌러 주세요.</p>
            )}
            {cutFiles.map((clip) => (
              <div className="card" key={clip.file}>
                <video src={apiUrl(clip.url)} controls />
                <div>
                  <strong>{Number(clip.index) + 1}. {clip.photo}</strong>
                  {clip.saved_path && <p className="note">저장됨: {clip.saved_path}</p>}
                  {clip.save_error && <p className="error">{clip.save_error}</p>}
                  <div className="row">
                    <button type="button" onClick={() => saveOneCut(clip)}>이 컷 저장</button>
                  </div>
                </div>
              </div>
            ))}
            <div className="row">
              <button className="ghost" onClick={() => setPhase("form")}>설정으로 돌아가기</button>
              <button className="ghost" onClick={resetHome}>처음으로</button>
            </div>
          </>
        )}

        {saveNote && <p className="note">{saveNote}</p>}
        {error && <p className="error">{error}</p>}
      </div>
    </div>
  );
}
