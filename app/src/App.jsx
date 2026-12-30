import { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, apiUrl } from "./api.js";

const PRESETS = ["따뜻한 필름", "웅장한 회고", "차분한 다큐"];
const ASPECTS = ["21:9", "16:9", "9:16"];
const CAMERAS = [
  { id: "dolly_in", label: "돌리 인" },
  { id: "dolly_out", label: "돌리 아웃" },
  { id: "truck_left", label: "트럭 왼쪽" },
  { id: "truck_right", label: "트럭 오른쪽" },
  { id: "pan", label: "팬" },
  { id: "tilt", label: "틸트" },
  { id: "arc", label: "얕은 아크" },
  { id: "crane_up", label: "크레인 업" },
  { id: "crane_down", label: "크레인 다운" },
];
const IMAGE_ACCEPT = ".jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp,image/jpeg,image/png,image/webp,image/tiff,image/bmp";
const AUDIO_ACCEPT = ".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif,audio/mpeg,audio/mp3,audio/wav,audio/x-wav,audio/mp4,audio/aac,audio/flac,audio/ogg,audio/aiff";
const STORE_KEY = "smartpic.mac.detail";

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

function formatSeconds(value) {
  const total = Math.max(0, Math.round(Number(value) || 0));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  if (minutes <= 0) return `${seconds}초`;
  return `${minutes}분 ${seconds}초`;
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

function localCard(file, index) {
  return {
    photo: file.name,
    preview: URL.createObjectURL(file),
    mode: "2d",
    camera: index % 2 === 0 ? "pan" : "tilt",
    intensity: "보통",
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
  const [aspect, setAspect] = useState("16:9");
  const [photos, setPhotos] = useState([]);
  const [audio, setAudio] = useState(null);
  const [audioName, setAudioName] = useState("");
  const [audioSeconds, setAudioSeconds] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [projectId, setProjectId] = useState("");
  const [project, setProject] = useState(null);
  const [job, setJob] = useState(null);
  const [phase, setPhase] = useState("form");
  const [watchId, setWatchId] = useState(0);
  const [review, setReview] = useState(null);
  const [localCards, setLocalCards] = useState([]);
  const dragIndex = useRef(null);
  const audioProbe = useRef(null);
  const preparing = useRef(false);

  const serverCards = project?.storyboard?.cards || [];
  const cards = serverCards.length ? serverCards : localCards;
  const photoCount = photos.length || cards.length;
  const estimated = audioSeconds > 0 ? audioSeconds : photoCount * 3;

  const progressText = useMemo(() => {
    if (!job) return "사진을 올리는 중";
    if (job.message) return job.message;
    if (job.total) return `${job.current || 0} / ${job.total}장 분석 중`;
    return "작업 중";
  }, [job]);

  function rememberDetail(id) {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify({ projectId: id, mode: "detail" }));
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
    setAspect(data?.storyboard?.aspect || "16:9");
    setName(data?.name || "");
    if ((data?.storyboard?.cards || []).length) {
      setPhase("detail");
      setMode("detail");
      rememberDetail(id);
    }
    return data;
  }

  function addPhotos(fileList) {
    const files = [...fileList].filter((file) => file.type.startsWith("image/") || /\.(jpe?g|png|webp|tiff?|bmp)$/i.test(file.name));
    if (!files.length) return;
    setPhotos((prev) => [...prev, ...files]);
    setLocalCards((prev) => [...prev, ...files.map((file, index) => localCard(file, prev.length + index))]);
    const folder = folderFromFiles(files);
    if (folder) setFolderName(folder);
    if (mode === "detail") {
      startDetailPrepare([...photos, ...files]);
    }
  }

  function onDrop(event) {
    event.preventDefault();
    addPhotos(event.dataTransfer.files);
  }

  function onAudio(file) {
    setAudio(file);
    setAudioName(file ? file.name : "");
    setAudioSeconds(0);
    if (!file) return;
    const url = URL.createObjectURL(file);
    const probe = new Audio();
    audioProbe.current = probe;
    probe.preload = "metadata";
    probe.src = url;
    probe.onloadedmetadata = () => {
      setAudioSeconds(Number(probe.duration) || 0);
      URL.revokeObjectURL(url);
    };
  }

  async function createMacProject(cinematicAuto, fileList = photos) {
    const body = new FormData();
    body.append("name", name.trim());
    body.append("folder_name", folderName || "");
    body.append("preset", preset);
    body.append("aspect", aspect);
    body.append("cinematic_auto", cinematicAuto ? "true" : "false");
    fileList.forEach((file) => body.append("photos", file));
    if (audio) body.append("audio", audio);
    const response = await apiFetch("/ui/mac-projects", { method: "POST", body });
    if (!response.ok) throw new Error(await readError(response));
    return response.json();
  }

  async function startEasy() {
    setError("");
    if (!photos.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    setBusy(true);
    setPhase("working");
    setJob({ percent: 1, message: "사진을 올리는 중" });
    try {
      const created = await createMacProject(true);
      setProjectId(created.project_id);
      setProject(created.project);
      const response = await apiFetch(`/projects/${created.project_id}/render`, { method: "POST" });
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

  async function startDetailPrepare(fileList = photos) {
    if (preparing.current) return;
    setError("");
    if (!fileList.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    preparing.current = true;
    setBusy(true);
    setMode("detail");
    setPhase("working");
    setJob({ percent: 1, message: "사진을 올리는 중" });
    try {
      const created = await createMacProject(false, fileList);
      setProjectId(created.project_id);
      setProject(created.project);
      rememberDetail(created.project_id);
      const response = await apiFetch(`/projects/${created.project_id}/prepare`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("detail");
    } finally {
      preparing.current = false;
      setBusy(false);
    }
  }

  async function saveBoard(nextCards = cards) {
    const response = await apiFetch(`/projects/${projectId}/storyboard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset,
        aspect,
        cards: nextCards,
        cinematic_auto: false,
        lock_durations: true,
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

  function onDragStart(index, event) {
    dragIndex.current = index;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", String(index));
  }

  function onDropCard(index, event) {
    event.preventDefault();
    const from = dragIndex.current;
    dragIndex.current = null;
    if (from === null || from === index) return;
    const next = [...cards];
    const [moved] = next.splice(from, 1);
    next.splice(index, 0, moved);
    if (serverCards.length) {
      setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
      saveBoard(next).catch((err) => setError(String(err.message || err)));
      return;
    }
    setLocalCards(next);
  }

  async function startDetailRender() {
    setError("");
    if (!photos.length && !serverCards.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    if (!serverCards.length) {
      await startDetailPrepare(photos);
      return;
    }
    setBusy(true);
    setPhase("working");
    try {
      await saveBoard(cards);
      const response = await apiFetch(`/projects/${projectId}/render`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("detail");
    } finally {
      setBusy(false);
    }
  }

  async function cancelJob() {
    if (!projectId) return;
    await apiFetch(`/projects/${projectId}/cancel`, { method: "POST" });
  }

  async function loadReview() {
    const response = await apiFetch(`/projects/${projectId}/review`);
    if (response.ok) setReview(await response.json());
  }

  async function reviewAction(action, clipIndex) {
    setError("");
    setBusy(true);
    try {
      const response = await apiFetch(`/projects/${projectId}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, clip_index: clipIndex }),
      });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
      setPhase("working");
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  function resetHome() {
    setPhase("form");
    setProjectId("");
    setProject(null);
    setJob(null);
    setReview(null);
    setError("");
    setLocalCards([]);
    try {
      sessionStorage.removeItem(STORE_KEY);
    } catch {
      // 저장소를 비우지 못해도 화면은 처음으로 돌아갑니다.
    }
  }

  function openEasy() {
    setMode("easy");
    if (phase !== "working" && phase !== "done" && phase !== "review") setPhase("form");
  }

  function openDetail() {
    setMode("detail");
    if (phase === "working" || phase === "done" || phase === "review") return;
    if (serverCards.length) {
      setPhase("detail");
      return;
    }
    setPhase("detail");
    if (photos.length) startDetailPrepare(photos);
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
    const id = fromQuery || (query.get("mode") === "detail" ? stored : "");
    if (!id) return undefined;
    loadProject(id).catch((err) => setError(String(err.message || err)));
    return undefined;
  }, []);

  useEffect(() => {
    if (phase !== "working" || !projectId) return undefined;
    const source = new EventSource(apiUrl(`/projects/${projectId}/events`));
    source.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setJob(data);
      if (data.status === "prepared") {
        const nextProject = data.project;
        if (nextProject) setProject(nextProject);
        else loadProject(projectId).catch((err) => setError(String(err.message || err)));
        setLocalCards([]);
        setPhase("detail");
        setMode("detail");
        rememberDetail(projectId);
        source.close();
      }
      if (data.status === "done") {
        setPhase("done");
        source.close();
      }
      if (data.status === "review") {
        loadReview();
        setPhase("review");
        source.close();
      }
      if (data.status === "error" || data.status === "cancelled") {
        setError(data.message || "작업이 멈췄습니다.");
        setPhase(mode === "detail" ? "detail" : "form");
        source.close();
      }
    };
    source.onerror = () => source.close();
    return () => source.close();
  }, [phase, projectId, watchId]);

  function cardImage(card) {
    if (card.preview) return card.preview;
    if (projectId && card.photo) return apiUrl(`/projects/${projectId}/media/preprocessed/${card.photo}`);
    return "";
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Smart-PIC</div>
        <div className="modes">
          <button type="button" className={mode === "easy" ? "on" : ""} onClick={openEasy}>
            간편 모드
          </button>
          <button type="button" className={mode === "detail" ? "on" : ""} onClick={openDetail}>
            세부 모드
          </button>
        </div>
        <div />
      </header>

      <div className="panel">
        {mode === "easy" && phase === "form" && (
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
            <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
              <strong>사진을 여기로 끌어다 놓으세요</strong>
              <input
                type="file"
                accept={IMAGE_ACCEPT}
                multiple
                onChange={(e) => addPhotos(e.target.files)}
              />
              <div className="meta">
                {photos.length
                  ? `${photos.length}장 · 예상 길이 ${formatSeconds(estimated)}`
                  : "아직 사진이 없습니다."}
              </div>
            </div>
            <label>배경음악</label>
            <input type="file" accept={AUDIO_ACCEPT} onChange={(e) => onAudio(e.target.files[0] || null)} />
            {audioName && <p className="note">고른 음악: {audioName}</p>}
            <label>프리셋</label>
            <div className="chips">
              {PRESETS.map((item) => (
                <button key={item} type="button" className={preset === item ? "on" : "ghost"} onClick={() => setPreset(item)}>
                  {item}
                </button>
              ))}
            </div>
            <label>비율</label>
            <div className="chips">
              {ASPECTS.map((item) => (
                <button key={item} type="button" className={aspect === item ? "on" : "ghost"} onClick={() => setAspect(item)}>
                  {item}
                </button>
              ))}
            </div>
            <div className="row">
              <button onClick={startEasy} disabled={busy || !photos.length}>
                시네마틱 영상 만들기
              </button>
            </div>
          </>
        )}

        {mode === "detail" && phase !== "done" && phase !== "review" && (
          <>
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
            <label>사진</label>
            <div className="drop compact" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
              <strong>사진을 여기로 끌어다 놓으면 카드가 생깁니다</strong>
              <input
                type="file"
                accept={IMAGE_ACCEPT}
                multiple
                onChange={(e) => addPhotos(e.target.files)}
              />
              <div className="meta">
                {photoCount ? `${photoCount}장 · 카드를 끌어 순서를 바꿉니다.` : "아직 사진이 없습니다."}
              </div>
            </div>
            <div className="cards">
              {cards.map((card, index) => (
                <div
                  key={`${card.photo}-${index}`}
                  className="card"
                  draggable
                  onDragStart={(event) => onDragStart(index, event)}
                  onDragOver={(event) => event.preventDefault()}
                  onDrop={(event) => onDropCard(index, event)}
                >
                  {cardImage(card) ? <img src={cardImage(card)} alt="" /> : <div className="thumb" />}
                  <div>
                    <strong>{index + 1}. {card.photo}</strong>
                    <label>움직임</label>
                    <div className="chips compact">
                      {[
                        { id: "2d", label: "2D" },
                        { id: "25d", label: "2.5D" },
                        { id: "ai", label: "AI" },
                      ].map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          className={(card.mode || "2d") === item.id ? "on" : "ghost"}
                          onClick={() => updateCard(index, { mode: item.id })}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>
                    <label>촬영 기법</label>
                    <div className="chips compact">
                      {CAMERAS.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          className={(card.camera || "dolly_in") === item.id ? "on" : "ghost"}
                          onClick={() => updateCard(index, { camera: item.id })}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>
                    <div className="card-grid">
                      <div>
                        <label>강도</label>
                        <div className="chips compact">
                          {["미세", "보통"].map((item) => (
                            <button
                              key={item}
                              type="button"
                              className={(card.intensity || "보통") === item ? "on" : "ghost"}
                              onClick={() => updateCard(index, { intensity: item })}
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
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={Boolean(card.handheld)}
                        onChange={(e) => updateCard(index, { handheld: e.target.checked })}
                      />
                      미세 핸드헬드
                    </label>
                  </div>
                </div>
              ))}
            </div>
            {!cards.length && <p className="note">사진을 넣으면 컷마다 2D / 2.5D / AI, 촬영 기법, 강도, 재생 길이를 고를 수 있습니다.</p>}
            <div className="row">
              <button className="ghost" onClick={resetHome}>처음으로</button>
              <button onClick={startDetailRender} disabled={busy || !cards.length}>시네마틱 영상 만들기</button>
            </div>
          </>
        )}

        {mode === "easy" && phase === "working" && (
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

        {phase === "review" && (
          <>
            <p>AI 컷을 확인하세요. 마음에 안 들면 다시 만들거나 2.5D로 바꿀 수 있습니다.</p>
            {(review?.clips || []).map((clip) => (
              <div className="card" key={clip.file}>
                <video src={apiUrl(clip.url)} controls />
                <div>
                  <strong>{Number(clip.index) + 1}번째 컷</strong>
                  <div className="row">
                    <button onClick={() => reviewAction("regenerate", clip.index)} disabled={busy}>AI 다시 생성</button>
                    <button className="ghost" onClick={() => reviewAction("replace25d", clip.index)} disabled={busy}>2.5D로 교체</button>
                  </div>
                </div>
              </div>
            ))}
            <div className="row">
              <button onClick={() => reviewAction("finish")} disabled={busy}>검수 마치고 영상 합치기</button>
            </div>
          </>
        )}

        {phase === "done" && (
          <>
            <p>완성된 영상을 확인하세요.</p>
            <video src={apiUrl(`/projects/${projectId}/final.mp4`)} controls />
            <div className="row">
              <a href={apiUrl(`/projects/${projectId}/final.mp4`)} download="final.mp4">
                <button type="button">완성 영상 저장</button>
              </a>
              <button className="ghost" onClick={resetHome}>처음으로</button>
            </div>
          </>
        )}

        {error && <p className="error">{error}</p>}
      </div>
    </div>
  );
}
