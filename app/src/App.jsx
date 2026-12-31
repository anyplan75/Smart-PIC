import { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, apiUrl } from "./api.js";

const ASPECTS = ["21:9", "16:9", "9:16"];
const LENGTHS = [3, 4, 5];
const MAKE_MODES = [
  { id: "2d", label: "2D" },
  { id: "25d", label: "2.5D" },
  { id: "ai", label: "AI" },
];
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
const PACKAGES = [
  { id: "시네마틱 글라이드", note: "글라이드, 팬, 돌리를 사진마다 나눠 넣습니다." },
  { id: "다큐멘터리 브레스", note: "느린 돌리와 팬으로 잔잔하게 움직입니다." },
  { id: "갤러리 클래식", note: "느린 돌리와 팬만 씁니다." },
  { id: "다이내믹 스토리", note: "빠른 임팩트 줌과 트럭, 일부 핸드헬드입니다." },
];
const IMAGE_ACCEPT = ".jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp,image/jpeg,image/png,image/webp,image/tiff,image/bmp";
const AI_KRW_PER_SEC = 140;

function todayName() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

async function readError(response) {
  try {
    const data = await response.json();
    return data.detail || data.message || "요청이 실패했습니다.";
  } catch {
    return "요청이 실패했습니다.";
  }
}

function cameraLabel(id) {
  return CAMERAS.find((item) => item.id === id)?.label || "돌리 인";
}

const PACKAGE_MOVES = {
  "시네마틱 글라이드": ["glide", "pan", "dolly_in", "tilt", "truck_right", "perspective", "rotate_zoom", "dolly_out"],
  "다큐멘터리 브레스": ["dolly_in", "pan", "tilt", "dolly_out", "glide", "pan"],
  "갤러리 클래식": ["dolly_in", "pan", "dolly_out", "tilt"],
  "다이내믹 스토리": ["impact_zoom", "truck_left", "glide", "tilt", "truck_right", "impact_zoom"],
};

function packageSpeed(name) {
  if (name === "다이내믹 스토리") return "빠름";
  if (name === "시네마틱 글라이드") return "보통";
  return "느림";
}

function localCard(file, index, mode, duration, pack) {
  const moves = PACKAGE_MOVES[pack] || PACKAGE_MOVES["시네마틱 글라이드"];
  return {
    photo: file.name,
    preview: URL.createObjectURL(file),
    mode,
    camera: moves[index % moves.length],
    speed: packageSpeed(pack),
    duration,
    handheld: pack === "다이내믹 스토리" && index % 2 === 1,
    local: true,
  };
}

export default function App() {
  const photoInput = useRef(null);
  const preparing = useRef(false);
  const [photos, setPhotos] = useState([]);
  const [localCards, setLocalCards] = useState([]);
  const [projectId, setProjectId] = useState("");
  const [project, setProject] = useState(null);
  const [makeMode, setMakeMode] = useState("2d");
  const [pack, setPack] = useState(PACKAGES[0].id);
  const [aspect, setAspect] = useState("16:9");
  const [cutLength, setCutLength] = useState(3);
  const [listOpen, setListOpen] = useState(true);
  const [phase, setPhase] = useState("form");
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState(null);
  const [watchId, setWatchId] = useState(0);
  const [error, setError] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [geminiKeyNote, setGeminiKeyNote] = useState("");
  const [geminiUsingPass, setGeminiUsingPass] = useState(false);
  const [saveDir, setSaveDir] = useState("/Users/anyplan/Movies/Smart PIC");
  const [saveNeedPermission, setSaveNeedPermission] = useState(false);
  const [codec, setCodec] = useState("h264");
  const [dragOver, setDragOver] = useState(false);

  const serverCards = project?.storyboard?.cards || [];
  const cards = serverCards.length ? serverCards : localCards;
  const aiCount = makeMode === "ai" ? cards.length : 0;
  const estimatedKrw = cards.reduce((sum, card) => {
    if (makeMode !== "ai") return sum;
    const seconds = Math.max(4, Math.min(8, Math.round(Number(card.duration) || cutLength)));
    return sum + seconds * AI_KRW_PER_SEC;
  }, 0);
  const progressText = job?.message || "개별 컷을 만드는 중입니다";

  const previewCards = useMemo(() => cards, [cards]);

  useEffect(() => {
    loadGeminiKeyStatus().catch(() => {});
    loadSaveDir().catch(() => {});
    loadCodec().catch(() => {});
  }, []);

  useEffect(() => {
    if (!projectId || !watchId) return undefined;
    let stopped = false;
    const tick = async () => {
      try {
        const response = await apiFetch(`/projects/${projectId}/job`);
        if (!response.ok) return;
        const data = await response.json();
        if (stopped) return;
        setJob(data);
        if (data.project) setProject(data.project);
        if (data.status === "done") {
          setPhase("done");
          setBusy(false);
        }
        if (data.status === "prepared" && !preparing.current) {
          setPhase("form");
          setBusy(false);
        }
        if (data.status === "error" || data.status === "cancelled") {
          setError(data.error || data.message || "작업이 멈췄습니다.");
          setPhase("form");
          setBusy(false);
        }
      } catch {
        if (!stopped) setError("진행 상태를 읽지 못했습니다.");
      }
    };
    tick();
    const timer = setInterval(tick, 800);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [projectId, watchId]);

  async function loadGeminiKeyStatus() {
    const response = await apiFetch("/ui/gemini-key");
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setGeminiKeyNote(data.note || "");
    setGeminiUsingPass(Boolean(data.using_pass));
  }

  async function saveGeminiKey() {
    setError("");
    const response = await apiFetch("/ui/gemini-key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: geminiKeyInput }),
    });
    setGeminiKeyInput("");
    if (!response.ok) throw new Error(await readError(response));
    await loadGeminiKeyStatus();
  }

  async function loadSaveDir() {
    const response = await apiFetch("/ui/cut-save");
    if (!response.ok) return;
    const data = await response.json();
    setSaveDir(data.path || "/Users/anyplan/Movies/Smart PIC");
    setSaveNeedPermission(Boolean(data.needs_permission));
  }

  async function setSaveFolder(path) {
    const response = await apiFetch("/ui/cut-save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    if (!response.ok) throw new Error(await readError(response));
    await loadSaveDir();
  }

  async function chooseSaveFolder() {
    const handler = window.webkit?.messageHandlers?.smartpic;
    if (handler) {
      handler.postMessage({ action: "chooseCutSaveFolder" });
      return;
    }
    const typed = window.prompt("촬영 컷을 넣을 폴더의 전체 경로를 적어 주세요.", saveDir || "");
    if (!typed) return;
    await setSaveFolder(typed);
  }

  async function loadCodec() {
    const response = await apiFetch("/ui/output-codec");
    if (!response.ok) return;
    const data = await response.json();
    setCodec(data.codec === "prores_lt" ? "prores_lt" : "h264");
  }

  async function changeCodec(next) {
    const response = await apiFetch("/ui/output-codec", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ codec: next }),
    });
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setCodec(data.codec === "prores_lt" ? "prores_lt" : "h264");
  }

  async function openSaveFolder() {
    const response = await apiFetch("/ui/open-save-folder", { method: "POST" });
    if (!response.ok) throw new Error(await readError(response));
  }

  function addPhotos(fileList) {
    const files = Array.from(fileList || []).filter((file) => /\.(jpe?g|png|webp|tiff?|bmp)$/i.test(file.name) || String(file.type || "").startsWith("image/"));
    if (!files.length) return;
    setPhotos((prev) => [...prev, ...files]);
    setLocalCards((prev) => [...prev, ...files.map((file, index) => localCard(file, prev.length + index, makeMode, cutLength, pack))]);
    setProject(null);
    setProjectId("");
    setPhase("form");
  }

  function onDrop(event) {
    event.preventDefault();
    setDragOver(false);
    addPhotos(event.dataTransfer.files);
  }

  function updateCard(index, patch) {
    setLocalCards((prev) => prev.map((card, i) => (i === index ? { ...card, ...patch } : card)));
    setProject((prev) => {
      if (!prev?.storyboard?.cards?.length) return prev;
      const nextCards = prev.storyboard.cards.map((card, i) => (i === index ? { ...card, ...patch } : card));
      return { ...prev, storyboard: { ...prev.storyboard, cards: nextCards } };
    });
  }

  function applyPackageLocal(nextPack) {
    setPack(nextPack);
    const applyOne = (card, index) => {
      const moves = PACKAGE_MOVES[nextPack] || PACKAGE_MOVES["시네마틱 글라이드"];
      return {
        ...card,
        camera: moves[index % moves.length],
        speed: packageSpeed(nextPack),
        handheld: nextPack === "다이내믹 스토리" && index % 2 === 1,
      };
    };
    setLocalCards((prev) => prev.map(applyOne));
    setProject((prev) => {
      if (!prev?.storyboard?.cards?.length) return prev;
      return { ...prev, storyboard: { ...prev.storyboard, cards: prev.storyboard.cards.map(applyOne) } };
    });
  }

  async function startBatch() {
    setError("");
    if (!photos.length && !cards.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    if (preparing.current) return;
    preparing.current = true;
    setBusy(true);
    setPhase("working");
    try {
      let id = projectId;
      if (!id) {
        const body = new FormData();
        body.append("name", todayName());
        body.append("preset", "따뜻한 필름");
        body.append("aspect", aspect);
        body.append("cinematic_auto", "false");
        photos.forEach((file) => body.append("photos", file));
        const created = await apiFetch("/ui/mac-projects", { method: "POST", body });
        if (!created.ok) throw new Error(await readError(created));
        const data = await created.json();
        id = data.project_id;
        setProjectId(id);
        setProject(data.project);
      }
      const prepare = await apiFetch(`/projects/${id}/prepare`, { method: "POST" });
      if (!prepare.ok) throw new Error(await readError(prepare));
      setJob(await prepare.json());
      setWatchId((n) => n + 1);
      const started = Date.now();
      while (Date.now() - started < 30 * 60 * 1000) {
        const snap = await apiFetch(`/projects/${id}/job`);
        const state = await snap.json();
        setJob(state);
        if (state.project) setProject(state.project);
        if (state.status === "prepared") break;
        if (state.status === "error" || state.status === "cancelled") throw new Error(state.error || state.message || "사진 준비가 멈췄습니다.");
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      const latest = await apiFetch(`/projects/${id}`);
      const latestData = latest.ok ? await latest.json() : {};
      const serverCardsNow = latestData.storyboard?.cards || [];
      if (latestData.storyboard) setProject(latestData);
      const board = await apiFetch(`/projects/${id}/storyboard`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preset: "따뜻한 필름",
          aspect,
          package: pack,
          apply_package: false,
          lock_durations: true,
          cards: serverCardsNow.map((card, index) => ({
            ...card,
            ...(localCards[index] || {}),
            photo: card.photo,
            mode: makeMode,
            duration: cutLength,
            camera: (localCards[index] && localCards[index].camera) || card.camera,
          })),
        }),
      });
      if (!board.ok) throw new Error(await readError(board));
      const cuts = await apiFetch(`/projects/${id}/cuts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!cuts.ok) throw new Error(await readError(cuts));
      setJob(await cuts.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
      setPhase("form");
      setBusy(false);
    } finally {
      preparing.current = false;
    }
  }

  async function cancelJob() {
    if (!projectId) return;
    try {
      const response = await apiFetch(`/projects/${projectId}/cancel`, { method: "POST" });
      if (!response.ok) throw new Error("취소를 보내지 못했습니다.");
    } catch {
      setError("서버가 응답하지 않아 취소하지 못했습니다. 앱을 다시 열어 주세요.");
      setPhase("form");
    }
  }

  function cardImage(card) {
    if (card.preview) return card.preview;
    if (projectId && card.photo) return apiUrl(`/projects/${projectId}/media/preprocessed/${encodeURIComponent(card.photo)}`);
    return "";
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Smart-PIC</div>
        <div className="top-actions">
          {geminiUsingPass && <span className="gemini-badge">Gemini 연결됨 (.pass)</span>}
          {!geminiUsingPass && geminiKeyNote && <span className="gemini-badge">{geminiKeyNote}</span>}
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
              <button type="button" className="ghost" onClick={() => saveGeminiKey().catch((err) => setError(String(err.message || err)))}>키 저장</button>
            </div>
            <label>저장 폴더</label>
            <p className="meta">{saveDir || "/Users/anyplan/Movies/Smart PIC"}</p>
            {saveNeedPermission && <p className="error">동영상 폴더에 쓸 권한이 없습니다. 폴더 고르기를 눌러 주세요.</p>}
            <div className="row tight">
              <button type="button" className="ghost" onClick={() => chooseSaveFolder().catch((err) => setError(String(err.message || err)))}>폴더 고르기</button>
            </div>
            <label>출력 코덱</label>
            <div className="row tight">
              <button type="button" className={codec === "h264" ? "on" : "ghost"} onClick={() => changeCodec("h264").catch((err) => setError(String(err.message || err)))}>H.264 MP4</button>
              <button type="button" className={codec === "prores_lt" ? "on" : "ghost"} onClick={() => changeCodec("prores_lt").catch((err) => setError(String(err.message || err)))}>ProRes 422 LT MOV</button>
            </div>
            <div className="row tight">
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

        {phase !== "working" && (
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
            <div
              className={dragOver ? "dropzone on" : "dropzone"}
              onDragOver={(event) => {
                event.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={onDrop}
              onClick={() => photoInput.current?.click()}
            >
              사진을 여기에 끌어다 놓거나 눌러서 고르세요
            </div>
            <p className="meta">사진 {cards.length}장</p>

            <label>일괄 방식</label>
            <div className="grid-3">
              {MAKE_MODES.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={makeMode === item.id ? "choice on" : "choice"}
                  onClick={() => {
                    setMakeMode(item.id);
                    setLocalCards((prev) => prev.map((card) => ({ ...card, mode: item.id })));
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <p className="meta">AI 컷 {aiCount}장 · 예상 {estimatedKrw.toLocaleString("ko-KR")}원</p>

            <label>연출 패키지</label>
            <div className="grid-4">
              {PACKAGES.map((item) => (
                <button key={item.id} type="button" className={pack === item.id ? "choice on" : "choice"} onClick={() => applyPackageLocal(item.id)}>
                  {item.id}
                </button>
              ))}
            </div>

            <label>컷 길이</label>
            <div className="grid-3">
              {LENGTHS.map((item) => (
                <button
                  key={item}
                  type="button"
                  className={cutLength === item ? "choice on" : "choice"}
                  onClick={() => {
                    setCutLength(item);
                    setLocalCards((prev) => prev.map((card) => ({ ...card, duration: item })));
                  }}
                >
                  {item}초
                </button>
              ))}
            </div>

            <label>화면 비율</label>
            <div className="grid-3">
              {ASPECTS.map((item) => (
                <button key={item} type="button" className={aspect === item ? "choice on" : "choice"} onClick={() => setAspect(item)}>
                  {item}
                </button>
              ))}
            </div>

            <button type="button" className="ghost fold" onClick={() => setListOpen((now) => !now)}>
              개별 컷 목록 {listOpen ? "접기" : "펼치기"}
            </button>
            {listOpen && previewCards.map((card, index) => (
              <div className="cut-card" key={`${card.photo}-${index}`}>
                {cardImage(card) ? <img src={cardImage(card)} alt="" /> : <div />}
                <div>
                  <strong>{index + 1}. {card.photo}</strong>
                  <p className="note">{cameraLabel(card.camera)} · {(card.mode || makeMode) === "25d" ? "2.5D" : (card.mode || makeMode) === "ai" ? "AI" : "2D"} · {card.duration || cutLength}초</p>
                  <div className="row tight">
                    {CAMERAS.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className={(card.camera || "pan") === item.id ? "on" : "ghost"}
                        onClick={() => updateCard(index, { camera: item.id })}
                      >
                        {item.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ))}

            <div className="row">
              <button onClick={startBatch} disabled={busy || !cards.length}>개별 컷 일괄 생성 시작</button>
              <button type="button" className="ghost" onClick={() => openSaveFolder().catch((err) => setError(String(err.message || err)))}>저장 폴더 열기</button>
            </div>
            {phase === "done" && <p className="note">사진마다 컷 파일이 저장 폴더에 들어갔습니다.</p>}
          </>
        )}

        <p className="save-line">저장 위치: {saveDir || "/Users/anyplan/Movies/Smart PIC"}</p>
        {error && <p className="error">{error}</p>}
      </div>
    </div>
  );
}
