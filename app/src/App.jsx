import { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, apiUrl } from "./api.js";

const STEPS = ["1 입력", "2 스토리보드", "3 미리보기", "4 만들기", "5 완성"];
const PRESETS = ["따뜻한 필름", "웅장한 회고", "차분한 다큐"];
const ASPECTS = ["21:9", "16:9", "9:16"];
const IMAGE_ACCEPT = ".jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp,image/jpeg,image/png,image/webp,image/tiff,image/bmp";
const AUDIO_ACCEPT = ".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif,audio/mpeg,audio/mp3,audio/wav,audio/x-wav,audio/mp4,audio/aac,audio/flac,audio/ogg,audio/aiff";

async function readError(response) {
  try {
    const data = await response.json();
    return data.detail || data.message || "요청이 실패했습니다.";
  } catch {
    return "요청이 실패했습니다.";
  }
}

export default function App() {
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const [preset, setPreset] = useState("따뜻한 필름");
  const [aspect, setAspect] = useState("16:9");
  const [photos, setPhotos] = useState([]);
  const [audio, setAudio] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [projectId, setProjectId] = useState("");
  const [project, setProject] = useState(null);
  const [preview, setPreview] = useState(null);
  const [intro, setIntro] = useState("");
  const [outro, setOutro] = useState("함께해 주셔서 고맙습니다");
  const [job, setJob] = useState(null);
  const [aiNote, setAiNote] = useState("");
  const [budget, setBudget] = useState(3000);
  const [review, setReview] = useState(null);
  const [watchId, setWatchId] = useState(0);
  const dragIndex = useRef(null);
  const audioRef = useRef(null);
  const [playIndex, setPlayIndex] = useState(0);
  const [selected, setSelected] = useState([]);
  const [batchMode, setBatchMode] = useState("2d");
  const [batchIntensity, setBatchIntensity] = useState("보통");
  const [page, setPage] = useState(0);
  const pageSize = 24;
  const [view, setView] = useState("home");
  const [simpleResult, setSimpleResult] = useState(null);
  const [audioName, setAudioName] = useState("");

  const cards = project?.storyboard?.cards || [];
  const pageCount = Math.max(1, Math.ceil(cards.length / pageSize));
  const pageCards = cards.slice(page * pageSize, page * pageSize + pageSize);
  const cost = project?.storyboard?.cost || { ai_count: 0, estimated_krw: 0 };
  const overBudget = Boolean(project?.storyboard?.over_budget) || Number(cost.estimated_krw || 0) > Number(budget || 0);

  function onDrop(event) {
    event.preventDefault();
    const files = [...event.dataTransfer.files].filter((file) => file.type.startsWith("image/"));
    if (files.length) setPhotos((prev) => [...prev, ...files]);
  }

  async function createProject() {
    setError("");
    if (!photos.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    setBusy(true);
    try {
      const body = new FormData();
      body.append("name", name);
      body.append("preset", preset);
      body.append("aspect", aspect);
      photos.forEach((file) => body.append("photos", file));
      if (audio) body.append("audio", audio);
      const response = await apiFetch("/ui/projects", { method: "POST", body });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setProjectId(data.project_id);
      setProject(data.project);
      setIntro(data.project?.storyboard?.intro_title || data.project?.name || "");
      setOutro(data.project?.storyboard?.outro_text || "함께해 주셔서 고맙습니다");
      setBudget(data.project?.storyboard?.budget_krw ?? 3000);
      setAiNote(data.project?.storyboard?.ai_note || "");
      setStep(1);
      return data;
    } catch (err) {
      setError(String(err.message || err));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function quickMake() {
    const created = await createProject();
    if (!created) return;
    setView("quick");
    setStep(3);
    try {
      const response = await apiFetch(`/projects/${created.project_id}/render`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setWatchId((n) => n + 1);
    } catch (err) {
      setError(String(err.message || err));
    }
  }

  async function openDetails() {
    if (projectId) {
      setView("details");
      setStep(1);
      return;
    }
    const created = await createProject();
    if (created) {
      setView("details");
      setStep(1);
    }
  }

  async function simpleConvert() {
    setError("");
    if (!photos.length) {
      setError("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    setBusy(true);
    try {
      const body = new FormData();
      body.append("name", name);
      photos.forEach((file) => body.append("photos", file));
      const response = await apiFetch("/ui/simple-clips", { method: "POST", body });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setSimpleResult(data);
      setView("simple");
      try {
        await apiFetch("/ui/open-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: data.clips_dir }),
        });
      } catch {
        // 폴더 열기가 안 되면 화면에 경로만 보여 줍니다.
      }
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  async function saveBoard(nextCards = cards, extra = {}) {
    const response = await apiFetch(`/projects/${projectId}/storyboard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset,
        aspect,
        cards: nextCards,
        intro_title: extra.intro_title ?? intro,
        outro_text: extra.outro_text ?? outro,
        budget_krw: extra.budget_krw ?? budget,
      }),
    });
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setProject(data.project);
    return data.project;
  }

  async function updateCard(index, patch) {
    const next = cards.map((card, i) => (i === index ? { ...card, ...patch } : card));
    setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
    try {
      const saved = await saveBoard(next);
      setAiNote(saved?.storyboard?.ai_note || "");
    } catch (err) {
      setError(String(err.message || err));
    }
  }

  function toggleSelect(photo) {
    setSelected((prev) => (prev.includes(photo) ? prev.filter((item) => item !== photo) : [...prev, photo]));
  }

  async function applyBatch(target) {
    const photosToChange = target === "all" ? cards.map((card) => card.photo) : selected;
    if (!photosToChange.length) {
      setError("먼저 사진을 고르거나 모든 사진에 적용을 누르세요.");
      return;
    }
    const next = cards.map((card) =>
      photosToChange.includes(card.photo) ? { ...card, mode: batchMode, intensity: batchIntensity } : card
    );
    setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
    try {
      const saved = await saveBoard(next);
      setAiNote(saved?.storyboard?.ai_note || "");
      setError("");
    } catch (err) {
      setError(String(err.message || err));
    }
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
    setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
  }

  async function goPreview() {
    setError("");
    if (overBudget) {
      setError("예상 비용이 예산 상한을 넘어 다음으로 갈 수 없습니다.");
      return;
    }
    setBusy(true);
    try {
      await saveBoard();
      const response = await apiFetch(`/projects/${projectId}/preview`);
      if (!response.ok) throw new Error(await readError(response));
      setPreview(await response.json());
      setPlayIndex(0);
      setStep(2);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  async function startRender() {
    setError("");
    if (overBudget) {
      setError("예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.");
      return;
    }
    setBusy(true);
    try {
      await saveBoard(cards, { intro_title: intro, outro_text: outro });
      const response = await apiFetch(`/projects/${projectId}/render`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setReview(null);
      setWatchId((n) => n + 1);
      setStep(3);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  async function cancelJob() {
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
      setStep(3);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (step !== 3 || !projectId) return undefined;
    const source = new EventSource(apiUrl(`/projects/${projectId}/events`));
    source.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setJob(data);
      if (data.status === "done") {
        setStep(4);
        source.close();
      }
      if (data.status === "review") {
        loadReview();
        setView("details");
        source.close();
      }
      if (data.status === "error" || data.status === "cancelled") {
        setError(data.message || "작업이 멈췄습니다.");
        source.close();
      }
    };
    source.onerror = () => source.close();
    return () => source.close();
  }, [step, projectId, watchId]);

  useEffect(() => {
    const player = audioRef.current;
    if (!player || !preview) return undefined;
    const onTime = () => {
      const cuts = preview.cuts || [];
      const now = player.currentTime;
      const index = cuts.findIndex((cut) => now >= cut.start && now < cut.end);
      if (index >= 0) setPlayIndex(index);
    };
    player.addEventListener("timeupdate", onTime);
    return () => player.removeEventListener("timeupdate", onTime);
  }, [preview, step]);

  const wavePath = useMemo(() => {
    const peaks = preview?.waveform || [];
    if (!peaks.length) return "";
    return peaks
      .map((value, index) => {
        const x = (index / Math.max(1, peaks.length - 1)) * 100;
        const y = 45 - value * 40;
        return `${index === 0 ? "M" : "L"} ${x} ${y}`;
      })
      .join(" ");
  }, [preview]);

  const photoUrl = preview?.photos?.[playIndex]?.url ? apiUrl(preview.photos[playIndex].url) : "";
  const colors = ["#e0a15a", "#8fbf7a", "#7aa2d3", "#d38b7a", "#c9a0dc"];
  return (
    <div className="app">
      <h1>Smart-PIC 맥</h1>
      <p className="lead">사진을 넣고 바로 결과를 받습니다. 스토리보드와 세부 설정은 필요할 때만 엽니다.</p>
      {view === "details" && (
        <div className="steps">
          {STEPS.map((label, index) => (
            <span key={label} className={index === step ? "on" : ""}>
              {label}
            </span>
          ))}
        </div>
      )}
      <div className="panel">
        {view === "home" && (
          <>
            <label>프로젝트 이름</label>
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 봄나들이" />
            <label>사진 넣기</label>
            <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
              사진을 여기로 끌어다 놓거나
              <div className="row" style={{ justifyContent: "center" }}>
                <input
                  type="file"
                  accept={IMAGE_ACCEPT}
                  multiple
                  onChange={(e) => setPhotos((prev) => [...prev, ...[...e.target.files]])}
                />
              </div>
              <div>{photos.length ? `${photos.length}장을 골랐습니다.` : "아직 사진이 없습니다."}</div>
            </div>
            <label>배경음악 (없어도 됩니다)</label>
            <input
              type="file"
              accept={AUDIO_ACCEPT}
              onChange={(e) => {
                const file = e.target.files[0] || null;
                setAudio(file);
                setAudioName(file ? file.name : "");
              }}
            />
            {audioName && <p className="note">고른 음악: {audioName}</p>}
            <div className="row">
              <button onClick={quickMake} disabled={busy || !photos.length}>
                {busy ? "준비하는 중..." : "바로 영상 만들기"}
              </button>
              <button className="ghost" onClick={simpleConvert} disabled={busy || !photos.length}>
                사진만 짧은 영상으로
              </button>
              <button className="ghost" onClick={openDetails} disabled={busy || !photos.length}>
                스토리보드와 세부 설정
              </button>
            </div>
            <p className="note">단순 변환은 사진만 넣으면 됩니다. 음악, 전환, 영화 효과는 넣지 않습니다.</p>
          </>
        )}

        {view === "simple" && simpleResult && (
          <>
            <p>사진마다 짧은 영상 파일을 만들었습니다. 편집 프로그램에서 아래 폴더를 열면 됩니다.</p>
            <p className="note">{simpleResult.clips_dir}</p>
            <p>{simpleResult.count}개 파일 · 각 {simpleResult.seconds}초</p>
            <div className="row">
              <button className="ghost" onClick={() => setView("home")}>
                처음으로
              </button>
            </div>
          </>
        )}

        {view === "quick" && (step === 3 || step === 4) && (
          <>
            {step === 3 && (
              <>
                <p>영상을 만드는 중입니다.</p>
                <div className="progress">
                  <div style={{ width: `${job?.percent || 0}%` }} />
                </div>
                <p>{job?.message || "준비 중"}</p>
                <div className="row">
                  <button className="danger" onClick={cancelJob}>
                    작업 취소
                  </button>
                </div>
              </>
            )}
            {step === 4 && (
              <>
                <p>완성된 영상을 확인하고 저장하세요.</p>
                <video src={apiUrl(`/projects/${projectId}/final.mp4`)} controls />
                <div className="row">
                  <a href={apiUrl(`/projects/${projectId}/final.mp4`)} download="final.mp4">
                    <button type="button">완성 영상 저장</button>
                  </a>
                  <button className="ghost" onClick={() => setView("home")}>
                    처음으로
                  </button>
                </div>
              </>
            )}
          </>
        )}

        {view === "details" && step === 0 && (
          <>
            <label>프로젝트 이름</label>
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 봄나들이" />
            <label>사진 넣기</label>
            <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
              사진을 여기로 끌어다 놓거나
              <div className="row" style={{ justifyContent: "center" }}>
                <input
                  type="file"
                  accept={IMAGE_ACCEPT}
                  multiple
                  onChange={(e) => setPhotos((prev) => [...prev, ...[...e.target.files]])}
                />
              </div>
              <div>{photos.length ? `${photos.length}장을 골랐습니다.` : "아직 사진이 없습니다."}</div>
            </div>
            <label>배경음악 (없어도 됩니다)</label>
            <input
              type="file"
              accept={AUDIO_ACCEPT}
              onChange={(e) => {
                const file = e.target.files[0] || null;
                setAudio(file);
                setAudioName(file ? file.name : "");
              }}
            />
            <label>분위기</label>
            <select value={preset} onChange={(e) => setPreset(e.target.value)}>
              {PRESETS.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
            <label>화면 비율</label>
            <select value={aspect} onChange={(e) => setAspect(e.target.value)}>
              {ASPECTS.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
            <div className="row">
              <button onClick={createProject} disabled={busy}>
                {busy ? "사진을 정리하는 중..." : "다음: 스토리보드"}
              </button>
            </div>
          </>
        )}

        {view === "details" && step === 1 && (
          <>
            <p>사진을 끌어 순서를 바꾸고, 사진마다 움직임과 강도를 고르세요. 여러 장에 같은 설정을 한꺼번에 넣을 수도 있습니다.</p>
            <div className="batch">
              <strong>여러 장에 한꺼번에 적용</strong>
              <label>움직임</label>
              <select value={batchMode} onChange={(e) => setBatchMode(e.target.value)}>
                <option value="2d">2D 기본</option>
                <option value="25d">2.5D 입체</option>
                <option value="ai">AI 생성</option>
              </select>
              <label>움직임 강도</label>
              <select value={batchIntensity} onChange={(e) => setBatchIntensity(e.target.value)}>
                <option>미세</option>
                <option>보통</option>
              </select>
              <div className="row">
                <button className="ghost" onClick={() => setSelected(cards.map((card) => card.photo))}>
                  모두 고르기
                </button>
                <button className="ghost" onClick={() => setSelected([])}>
                  고른 것 지우기
                </button>
                <button onClick={() => applyBatch("selected")}>고른 사진에 적용</button>
                <button onClick={() => applyBatch("all")}>모든 사진에 적용</button>
              </div>
              <p className="note">{selected.length}장을 골랐습니다. 화면에는 {pageSize}장씩 보여 버벅임을 줄입니다.</p>
            </div>
            <div className="budget">
              <div>AI 컷 {cost.ai_count || 0}개</div>
              <div>예상 비용 {Number(cost.estimated_krw || 0).toLocaleString("ko-KR")}원</div>
              <label>예산 상한선(원)</label>
              <input
                type="number"
                min="0"
                value={budget}
                onChange={async (e) => {
                  const next = Number(e.target.value || 0);
                  setBudget(next);
                  try {
                    await saveBoard(cards, { budget_krw: next });
                  } catch (err) {
                    setError(String(err.message || err));
                  }
                }}
              />
              {overBudget && <p className="error">예상 비용이 예산 상한을 넘었습니다. 예산을 올리거나 AI 컷을 줄여 주세요.</p>}
            </div>
            <div className="cards">
              {pageCards.map((card) => {
                const index = cards.findIndex((item) => item.photo === card.photo);
                return (
                <div
                  key={card.photo}
                  className={`card ${selected.includes(card.photo) ? "picked" : ""}`}
                  draggable
                  onDragStart={(event) => onDragStart(index, event)}
                  onDragOver={(event) => event.preventDefault()}
                  onDrop={(event) => onDropCard(index, event)}
                >
                  <img loading="lazy" decoding="async" src={apiUrl(`/projects/${projectId}/media/preprocessed/${card.photo}`)} alt="" />
                  <div>
                    <label className="pick">
                      <input
                        type="checkbox"
                        checked={selected.includes(card.photo)}
                        onChange={() => toggleSelect(card.photo)}
                      />
                      고르기
                    </label>
                    <strong>{index + 1}. {card.photo}</strong>
                    <label>움직임</label>
                    <select value={card.mode} onChange={(e) => updateCard(index, { mode: e.target.value })}>
                      <option value="2d">2D 기본</option>
                      <option value="25d">2.5D 입체</option>
                      <option value="ai">AI 생성</option>
                    </select>
                    <label>움직임 강도</label>
                    <select
                      value={card.intensity}
                      onChange={(e) => updateCard(index, { intensity: e.target.value })}
                    >
                      <option>미세</option>
                      <option>보통</option>
                    </select>
                  </div>
                </div>
                );
              })}
            </div>
            {cards.length > pageSize && (
              <div className="row">
                <button className="ghost" onClick={() => setPage((now) => Math.max(0, now - 1))} disabled={page === 0}>
                  이전 묶음
                </button>
                <span className="note">{page + 1} / {pageCount} 묶음</span>
                <button className="ghost" onClick={() => setPage((now) => Math.min(pageCount - 1, now + 1))} disabled={page >= pageCount - 1}>
                  다음 묶음
                </button>
              </div>
            )}
            {aiNote && <p className="note">{aiNote}</p>}
            <div className="row">
              <button className="ghost" onClick={() => { setView("home"); setStep(0); }}>
                처음으로
              </button>
              <button onClick={goPreview} disabled={busy || overBudget}>
                다음: 미리보기
              </button>
            </div>
          </>
        )}

        {view === "details" && step === 2 && preview && (
          <>
            <p>음악을 틀어 사진이 바뀌는 호흡을 확인하세요.</p>
            {photoUrl && <img className="preview-photo" src={photoUrl} alt="" />}
            <svg className="wave" viewBox="0 0 100 90" preserveAspectRatio="none">
              <path d={wavePath} fill="none" stroke="#e0a15a" strokeWidth="0.8" />
            </svg>
            <div className="blocks">
              {(preview.cuts || []).map((cut, index) => (
                <div
                  key={cut.photo + index}
                  style={{
                    width: `${(cut.duration / Math.max(preview.duration_sec, 0.1)) * 100}%`,
                    background: colors[index % colors.length],
                  }}
                >
                  {index + 1}
                </div>
              ))}
            </div>
            {preview.has_audio && preview.audio_url && (
              <audio ref={audioRef} src={apiUrl(preview.audio_url)} controls style={{ width: "100%", marginTop: 12 }} />
            )}
            {!preview.has_audio && <p className="note">음악이 없어 사진마다 3초씩 보여 줍니다.</p>}
            <label>도입 제목</label>
            <input type="text" value={intro} onChange={(e) => setIntro(e.target.value)} />
            <label>마무리 문구</label>
            <input type="text" value={outro} onChange={(e) => setOutro(e.target.value)} />
            <div className="row">
              <button className="ghost" onClick={() => setStep(1)}>
                이전
              </button>
              <button onClick={startRender} disabled={busy || overBudget}>
                다음: 영상 만들기
              </button>
            </div>
          </>
        )}

        {view === "details" && step === 3 && job?.status !== "review" && (
          <>
            <p>{job?.message || "작업을 시작합니다."}</p>
            <div className="progress">
              <div style={{ width: `${job?.percent || 0}%` }} />
            </div>
            <p>{job?.percent || 0}%</p>
            <div className="row">
              <button className="danger" onClick={cancelJob}>
                작업 취소
              </button>
            </div>
          </>
        )}

        {(view === "details" || view === "quick") && step === 3 && job?.status === "review" && (
          <>
            <p>AI 컷을 확인하세요. 마음에 안 들면 다시 만들거나 2.5D로 바꿀 수 있습니다.</p>
            {(review?.clips || []).map((clip) => (
              <div className="card review" key={clip.file}>
                <video src={apiUrl(clip.url)} controls />
                <div>
                  <strong>
                    {Number(clip.index) + 1}번째 컷 · {clip.fallback ? "2.5D로 바꿈" : clip.mode === "25d" ? "2.5D로 교체함" : "AI 생성"}
                  </strong>
                  {clip.fallback_reason && <p className="note">{clip.fallback_reason} 그래서 2.5D로 바꿨습니다.</p>}
                  <div className="row">
                    <button onClick={() => reviewAction("regenerate", clip.index)} disabled={busy}>
                      AI 다시 생성
                    </button>
                    <button className="ghost" onClick={() => reviewAction("replace25d", clip.index)} disabled={busy}>
                      2.5D로 교체
                    </button>
                  </div>
                </div>
              </div>
            ))}
            <div className="row">
              <button onClick={() => reviewAction("finish")} disabled={busy}>
                검수 마치고 영상 합치기
              </button>
            </div>
          </>
        )}

        {view === "details" && step === 4 && (
          <>
            <p>완성된 영상을 확인하고 저장하세요.</p>
            <video src={apiUrl(`/projects/${projectId}/final.mp4`)} controls />
            <div className="row">
              <a href={apiUrl(`/projects/${projectId}/final.mp4`)} download="final.mp4">
                <button type="button">완성 영상 저장</button>
              </a>
              <a href={apiUrl(`/projects/${projectId}/fcpxml`)} download="timeline.fcpxml">
                <button type="button" className="ghost">
                  FCPXML 저장
                </button>
              </a>
              <button className="ghost" onClick={() => { setView("home"); setStep(0); }}>
                처음으로
              </button>
            </div>
          </>
        )}

        {error && <p className="error">{error}</p>}
      </div>
    </div>
  );
}
