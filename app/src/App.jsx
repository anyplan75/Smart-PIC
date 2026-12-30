import { useEffect, useMemo, useRef, useState } from "react";

const STEPS = ["1 입력", "2 스토리보드", "3 미리보기", "4 만들기", "5 완성"];
const PRESETS = ["따뜻한 필름", "웅장한 회고", "차분한 다큐"];
const ASPECTS = ["21:9", "16:9", "9:16"];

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
  const dragIndex = useRef(null);
  const audioRef = useRef(null);
  const [playIndex, setPlayIndex] = useState(0);

  const cards = project?.storyboard?.cards || [];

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
    if (!audio) {
      setError("배경음악을 넣어 주세요.");
      return;
    }
    setBusy(true);
    try {
      const body = new FormData();
      body.append("name", name);
      body.append("preset", preset);
      body.append("aspect", aspect);
      photos.forEach((file) => body.append("photos", file));
      body.append("audio", audio);
      const response = await fetch("/ui/projects", { method: "POST", body });
      if (!response.ok) throw new Error(await readError(response));
      const data = await response.json();
      setProjectId(data.project_id);
      setProject(data.project);
      setIntro(data.project?.storyboard?.intro_title || data.project?.name || "");
      setOutro(data.project?.storyboard?.outro_text || "함께해 주셔서 고맙습니다");
      setStep(1);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  async function saveBoard(nextCards = cards, extra = {}) {
    const response = await fetch(`/projects/${projectId}/storyboard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset,
        aspect,
        cards: nextCards,
        intro_title: extra.intro_title ?? intro,
        outro_text: extra.outro_text ?? outro,
      }),
    });
    if (!response.ok) throw new Error(await readError(response));
    const data = await response.json();
    setProject(data.project);
    return data.project;
  }

  function updateCard(index, patch) {
    const next = cards.map((card, i) => (i === index ? { ...card, ...patch } : card));
    if (patch.mode === "ai") {
      setAiNote("AI 생성은 아직 준비되지 않았습니다.");
    } else {
      setAiNote("");
    }
    setProject({ ...project, storyboard: { ...project.storyboard, cards: next } });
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
    if (cards.some((card) => card.mode === "ai")) {
      setAiNote("AI 생성은 아직 준비되지 않았습니다.");
      setError("AI 생성은 아직 준비되지 않았습니다. 2D 또는 2.5D를 골라 주세요.");
      return;
    }
    setBusy(true);
    try {
      await saveBoard();
      const response = await fetch(`/projects/${projectId}/preview`);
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
    setBusy(true);
    try {
      await saveBoard(cards, { intro_title: intro, outro_text: outro });
      const response = await fetch(`/projects/${projectId}/render`, { method: "POST" });
      if (!response.ok) throw new Error(await readError(response));
      setJob(await response.json());
      setStep(3);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  async function cancelJob() {
    await fetch(`/projects/${projectId}/cancel`, { method: "POST" });
  }

  useEffect(() => {
    if (step !== 3 || !projectId) return undefined;
    const source = new EventSource(`/projects/${projectId}/events`);
    source.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setJob(data);
      if (data.status === "done") {
        setStep(4);
        source.close();
      }
      if (data.status === "error" || data.status === "cancelled") {
        setError(data.message || "작업이 멈췄습니다.");
        source.close();
      }
    };
    source.onerror = () => source.close();
    return () => source.close();
  }, [step, projectId]);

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

  const photoUrl = preview?.photos?.[playIndex]?.url;
  const colors = ["#e0a15a", "#8fbf7a", "#7aa2d3", "#d38b7a", "#c9a0dc"];

  return (
    <div className="app">
      <h1>Smart-PIC</h1>
      <p className="lead">사진과 음악으로 영상을 만듭니다. 아래 다섯 단계만 따라가면 됩니다.</p>
      <div className="steps">
        {STEPS.map((label, index) => (
          <span key={label} className={index === step ? "on" : ""}>
            {label}
          </span>
        ))}
      </div>
      <div className="panel">
        {step === 0 && (
          <>
            <label>프로젝트 이름</label>
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 봄나들이" />
            <label>사진 넣기</label>
            <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
              사진을 여기로 끌어다 놓거나
              <div className="row" style={{ justifyContent: "center" }}>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  onChange={(e) => setPhotos([...e.target.files])}
                />
              </div>
              <div>{photos.length ? `${photos.length}장을 골랐습니다.` : "아직 사진이 없습니다."}</div>
            </div>
            <label>배경음악</label>
            <input type="file" accept="audio/*" onChange={(e) => setAudio(e.target.files[0] || null)} />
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

        {step === 1 && (
          <>
            <p>사진을 끌어 순서를 바꾸고, 사진마다 움직임과 강도를 고르세요.</p>
            <div className="cards">
              {cards.map((card, index) => (
                <div
                  key={card.photo}
                  className="card"
                  draggable
                  onDragStart={(event) => onDragStart(index, event)}
                  onDragOver={(event) => event.preventDefault()}
                  onDrop={(event) => onDropCard(index, event)}
                >
                  <img src={`/projects/${projectId}/media/preprocessed/${card.photo}`} alt="" />
                  <div>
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
              ))}
            </div>
            {aiNote && <p className="note">{aiNote}</p>}
            <div className="row">
              <button className="ghost" onClick={() => setStep(0)}>
                이전
              </button>
              <button onClick={goPreview} disabled={busy}>
                다음: 미리보기
              </button>
            </div>
          </>
        )}

        {step === 2 && preview && (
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
            <audio ref={audioRef} src={preview.audio_url} controls style={{ width: "100%", marginTop: 12 }} />
            <label>도입 제목</label>
            <input type="text" value={intro} onChange={(e) => setIntro(e.target.value)} />
            <label>마무리 문구</label>
            <input type="text" value={outro} onChange={(e) => setOutro(e.target.value)} />
            <div className="row">
              <button className="ghost" onClick={() => setStep(1)}>
                이전
              </button>
              <button onClick={startRender} disabled={busy}>
                다음: 영상 만들기
              </button>
            </div>
          </>
        )}

        {step === 3 && (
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

        {step === 4 && (
          <>
            <p>완성된 영상을 확인하고 저장하세요.</p>
            <video src={`/projects/${projectId}/final.mp4`} controls />
            <div className="row">
              <a href={`/projects/${projectId}/final.mp4`} download="final.mp4">
                <button type="button">완성 영상 저장</button>
              </a>
              <a href={`/projects/${projectId}/fcpxml`} download="timeline.fcpxml">
                <button type="button" className="ghost">
                  FCPXML 저장
                </button>
              </a>
            </div>
          </>
        )}

        {error && <p className="error">{error}</p>}
      </div>
    </div>
  );
}
