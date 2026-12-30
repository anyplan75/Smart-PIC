import { useEffect, useRef, useState } from "react";
import { downloadBlob, photoFileToClip } from "./simpleClips";
import { MOTIONS, defaultMotion, motionLabel } from "./motions";
import { ASPECTS, DURATIONS, FITS, PRESETS, TRANSITIONS } from "./looks";
import PreviewStage from "./PreviewStage";

const STEPS = ["1 사진", "2 순서와 움직임", "3 미리보기"];
const PAGE_SIZE = 24;
const IMAGE_ACCEPT = ".jpg,.jpeg,.png,.webp,.heic,.heif,image/jpeg,image/png,image/webp,image/heic";
const AUDIO_ACCEPT = ".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif,audio/mpeg,audio/mp3,audio/wav,audio/mp4,audio/aac";
const IMAGE_NAME = /\.(jpe?g|png|webp|heic|heif|gif|bmp|tiff?)$/i;

async function makeThumb(file) {
  const bitmap = await createImageBitmap(file);
  const portrait = bitmap.height > bitmap.width;
  const scale = Math.min(1, 200 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.7));
  return { thumb: URL.createObjectURL(blob), portrait };
}

export default function App() {
  const [step, setStep] = useState(0);
  const [cards, setCards] = useState([]);
  const [audioUrl, setAudioUrl] = useState("");
  const [audioName, setAudioName] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState([]);
  const [batchIntensity, setBatchIntensity] = useState("보통");
  const [batchMotion, setBatchMotion] = useState("zoom_in");
  const [batchDuration, setBatchDuration] = useState(3);
  const [look, setLook] = useState({
    preset: "따뜻한 필름",
    aspect: "16:9",
    fit: "crop",
    transition: "fade",
    title: "",
  });
  const [page, setPage] = useState(0);
  const [playIndex, setPlayIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [view, setView] = useState("home");
  const [simpleFiles, setSimpleFiles] = useState([]);
  const [note, setNote] = useState("");
  const dragIndex = useRef(null);
  const cardsRef = useRef(cards);
  const audioUrlRef = useRef(audioUrl);
  cardsRef.current = cards;
  audioUrlRef.current = audioUrl;

  useEffect(() => {
    return () => {
      cardsRef.current.forEach((card) => {
        URL.revokeObjectURL(card.thumb);
        URL.revokeObjectURL(card.url);
      });
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    };
  }, []);

  const pageCount = Math.max(1, Math.ceil(cards.length / PAGE_SIZE));
  const pageCards = cards.slice(page * PAGE_SIZE, page * PAGE_SIZE + PAGE_SIZE);
  const current = cards[playIndex];

  useEffect(() => {
    if (!playing || step !== 2 || cards.length === 0 || (view !== "quick" && view !== "details")) return undefined;
    const seconds = Math.max(2, Number(current?.duration) || 3);
    const timer = setTimeout(() => setPlayIndex((now) => (now + 1) % cards.length), seconds * 1000);
    return () => clearTimeout(timer);
  }, [playing, step, cards.length, view, playIndex, current?.duration]);

  async function addPhotos(fileList) {
    const files = [...fileList].filter((file) => file.type.startsWith("image/") || IMAGE_NAME.test(file.name));
    if (!files.length) return;
    setBusy(true);
    try {
      const start = cardsRef.current.length;
      const next = [];
      for (const file of files) {
        const made = await makeThumb(file);
        next.push({
          id: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(16).slice(2)}`,
          name: file.name,
          file,
          url: URL.createObjectURL(file),
          thumb: made.thumb,
          portrait: made.portrait,
          intensity: "보통",
          motion: defaultMotion(start + next.length),
          duration: 3,
        });
      }
      setCards((prev) => [...prev, ...next]);
    } finally {
      setBusy(false);
    }
  }

  function moveCard(from, to) {
    if (to < 0 || to >= cards.length) return;
    const next = [...cards];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    setCards(next);
  }

  function applyBatch(target) {
    const ids = target === "all" ? cards.map((card) => card.id) : selected;
    if (!ids.length) return;
    setCards(
      cards.map((card) =>
        ids.includes(card.id)
          ? { ...card, intensity: batchIntensity, motion: batchMotion, duration: Number(batchDuration) }
          : card
      )
    );
  }

  function startPreview(nextView) {
    setPlayIndex(0);
    setPlaying(true);
    setView(nextView);
    setStep(2);
  }

  async function simpleConvert() {
    if (!cards.length) {
      setNote("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    setBusy(true);
    setNote("사진마다 짧은 영상을 만드는 중입니다.");
    try {
      const made = [];
      for (let i = 0; i < cards.length; i += 1) {
        const clip = await photoFileToClip(
          cards[i].file || (await fetch(cards[i].url).then((r) => r.blob())),
          cards[i].duration || 3
        );
        const filename = `${String(i + 1).padStart(3, "0")}_${cards[i].name.replace(/\.[^.]+$/, "")}.${clip.ext}`;
        downloadBlob(clip.blob, filename);
        made.push(filename);
        await new Promise((resolve) => setTimeout(resolve, 250));
      }
      setSimpleFiles(made);
      setView("simple");
      setNote("음악, 전환, 영화 효과는 넣지 않았습니다. 저장된 파일을 편집 앱에서 가져가면 됩니다.");
    } catch (err) {
      setNote(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app pad-app">
      <h1>Smart-PIC 패드</h1>
      <p className="lead">사진을 넣고 바로 결과를 봅니다. 세부 설정은 필요할 때만 엽니다.</p>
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
            <label>사진 넣기</label>
            <div className="drop">
              사진을 여러 장 한 번에 고를 수 있습니다.
              <div className="row" style={{ justifyContent: "center" }}>
                <input type="file" accept={IMAGE_ACCEPT} multiple onChange={(e) => addPhotos(e.target.files)} />
              </div>
              <div>{cards.length ? `${cards.length}장을 넣었습니다.` : "아직 사진이 없습니다."}</div>
              {busy && <p className="note">작은 미리보기 그림을 만드는 중입니다.</p>}
            </div>
            <label>배경음악 (없어도 됩니다)</label>
            <input
              type="file"
              accept={AUDIO_ACCEPT}
              onChange={(e) => {
                const file = e.target.files[0] || null;
                if (audioUrl) URL.revokeObjectURL(audioUrl);
                setAudioName(file ? file.name : "");
                setAudioUrl(file ? URL.createObjectURL(file) : "");
              }}
            />
            {audioName && <p className="note">고른 음악: {audioName}</p>}
            <div className="row">
              <button onClick={() => startPreview("quick")} disabled={!cards.length || busy}>
                바로 미리보기
              </button>
              <button className="ghost" onClick={simpleConvert} disabled={!cards.length || busy}>
                사진만 짧은 영상으로
              </button>
              <button
                className="ghost"
                onClick={() => {
                  setView("details");
                  setStep(1);
                }}
                disabled={!cards.length || busy}
              >
                세부 설정
              </button>
            </div>
            <p className="note">단순 변환은 사진만 넣으면 됩니다. 이 패드에서는 기기에서 만들 수 있는 짧은 영상 파일로 저장합니다.</p>
            {note && <p className="note">{note}</p>}
          </>
        )}

        {view === "simple" && (
          <>
            <p>사진마다 짧은 영상 파일을 저장했습니다.</p>
            <p className="note">{simpleFiles.join(", ")}</p>
            <p className="note">{note}</p>
            <div className="row">
              <button className="ghost" onClick={() => setView("home")}>
                처음으로
              </button>
            </div>
          </>
        )}

        {view === "quick" && step === 2 && current && (
          <div className="pad-work">
            <div>
              <p>
                지금 움직임: {motionLabel(current.motion)} · {current.duration || 3}초
              </p>
              <PreviewStage card={current} look={look} playIndex={playIndex} showTitle={playIndex === 0} />
              <p>
                {playIndex + 1} / {cards.length} · {current.name}
              </p>
              {audioUrl && <audio src={audioUrl} controls style={{ width: "100%", marginTop: 12 }} />}
              {audioName && <p className="note">음악 {audioName}</p>}
              <div className="row">
                <button className="ghost" onClick={() => setPlaying((now) => !now)}>
                  {playing ? "미리보기 멈춤" : "미리보기 다시 재생"}
                </button>
                <button className="ghost" onClick={() => setView("home")}>
                  처음으로
                </button>
              </div>
            </div>
            <aside className="pad-side">
              {pageCards.map((card) => (
                <button
                  key={card.id}
                  className="ghost"
                  onClick={() => setPlayIndex(cards.findIndex((item) => item.id === card.id))}
                >
                  {card.name}
                </button>
              ))}
            </aside>
          </div>
        )}

        {view === "details" && step === 1 && (
          <div className="pad-work">
            <div>
              <p>넓은 화면에서는 사진을 두 줄로 봅니다. 움직임, 강도, 길이를 여러 장에 한꺼번에 넣을 수 있습니다.</p>
              <div className="batch">
                <strong>여러 장에 한꺼번에 적용</strong>
                <label>2D 움직임</label>
                <select value={batchMotion} onChange={(e) => setBatchMotion(e.target.value)}>
                  {MOTIONS.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <label>2D 움직임 강도</label>
                <select value={batchIntensity} onChange={(e) => setBatchIntensity(e.target.value)}>
                  <option>미세</option>
                  <option>보통</option>
                </select>
                <label>재생 길이(초)</label>
                <select value={batchDuration} onChange={(e) => setBatchDuration(Number(e.target.value))}>
                  {DURATIONS.map((item) => (
                    <option key={item} value={item}>
                      {item}초
                    </option>
                  ))}
                </select>
                <div className="row">
                  <button className="ghost" onClick={() => setSelected(cards.map((card) => card.id))}>
                    모두 고르기
                  </button>
                  <button className="ghost" onClick={() => setSelected([])}>
                    고른 것 지우기
                  </button>
                  <button onClick={() => applyBatch("selected")}>고른 사진에 적용</button>
                  <button onClick={() => applyBatch("all")}>모든 사진에 적용</button>
                </div>
                <p className="note">{selected.length}장을 골랐습니다.</p>
              </div>
              <div className="batch">
                <strong>이 기기에서 되는 화면 설정</strong>
                <label>색감</label>
                <select value={look.preset} onChange={(e) => setLook((now) => ({ ...now, preset: e.target.value }))}>
                  {PRESETS.map((item) => (
                    <option key={item.id}>{item.id}</option>
                  ))}
                </select>
                <label>화면 비율</label>
                <select value={look.aspect} onChange={(e) => setLook((now) => ({ ...now, aspect: e.target.value }))}>
                  {ASPECTS.map((item) => (
                    <option key={item}>{item}</option>
                  ))}
                </select>
                <label>세로 사진 맞춤</label>
                <select value={look.fit} onChange={(e) => setLook((now) => ({ ...now, fit: e.target.value }))}>
                  {FITS.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <label>전환</label>
                <select value={look.transition} onChange={(e) => setLook((now) => ({ ...now, transition: e.target.value }))}>
                  {TRANSITIONS.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <label>제목 문구</label>
                <input
                  type="text"
                  value={look.title}
                  onChange={(e) => setLook((now) => ({ ...now, title: e.target.value }))}
                  placeholder="예: 봄나들이"
                />
              </div>
              <div className="cards">
                {pageCards.map((card) => {
                  const index = cards.findIndex((item) => item.id === card.id);
                  return (
                    <div
                      key={card.id}
                      className={`card ${selected.includes(card.id) ? "picked" : ""}`}
                      draggable
                      onDragStart={() => {
                        dragIndex.current = index;
                      }}
                      onDragOver={(event) => event.preventDefault()}
                      onDrop={(event) => {
                        event.preventDefault();
                        const from = dragIndex.current;
                        dragIndex.current = null;
                        if (from === null || from === index) return;
                        moveCard(from, index);
                      }}
                    >
                      <img loading="lazy" decoding="async" src={card.thumb} alt="" />
                      <div>
                        <label className="pick">
                          <input
                            type="checkbox"
                            checked={selected.includes(card.id)}
                            onChange={() =>
                              setSelected((prev) =>
                                prev.includes(card.id) ? prev.filter((item) => item !== card.id) : [...prev, card.id]
                              )
                            }
                          />
                          고르기
                        </label>
                        <strong>
                          {index + 1}. {card.name}
                        </strong>
                        <label>2D 움직임</label>
                        <select
                          value={card.motion || "zoom_in"}
                          onChange={(e) =>
                            setCards(cards.map((item) => (item.id === card.id ? { ...item, motion: e.target.value } : item)))
                          }
                        >
                          {MOTIONS.map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.label}
                            </option>
                          ))}
                        </select>
                        <label>2D 움직임 강도</label>
                        <select
                          value={card.intensity}
                          onChange={(e) =>
                            setCards(
                              cards.map((item) => (item.id === card.id ? { ...item, intensity: e.target.value } : item))
                            )
                          }
                        >
                          <option>미세</option>
                          <option>보통</option>
                        </select>
                        <label>재생 길이</label>
                        <select
                          value={card.duration || 3}
                          onChange={(e) =>
                            setCards(
                              cards.map((item) => (item.id === card.id ? { ...item, duration: Number(e.target.value) } : item))
                            )
                          }
                        >
                          {DURATIONS.map((item) => (
                            <option key={item} value={item}>
                              {item}초
                            </option>
                          ))}
                        </select>
                        <div className="row">
                          <button className="ghost" onClick={() => moveCard(index, index - 1)} disabled={index === 0}>
                            앞으로
                          </button>
                          <button
                            className="ghost"
                            onClick={() => moveCard(index, index + 1)}
                            disabled={index === cards.length - 1}
                          >
                            뒤로
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
              {cards.length > PAGE_SIZE && (
                <div className="row">
                  <button className="ghost" onClick={() => setPage((now) => Math.max(0, now - 1))} disabled={page === 0}>
                    이전 묶음
                  </button>
                  <span className="note">
                    {page + 1} / {pageCount} 묶음
                  </span>
                  <button
                    className="ghost"
                    onClick={() => setPage((now) => Math.min(pageCount - 1, now + 1))}
                    disabled={page >= pageCount - 1}
                  >
                    다음 묶음
                  </button>
                </div>
              )}
              <div className="row">
                <button className="ghost" onClick={() => setView("home")}>
                  처음으로
                </button>
                <button onClick={() => startPreview("details")}>다음: 미리보기</button>
              </div>
            </div>
            {pageCards[0] && (
              <aside className="pad-side">
                <p>지금 보고 있는 묶음</p>
                <img className="pad-side-thumb" src={pageCards[0].thumb} alt="" />
                <p>
                  {page * PAGE_SIZE + 1}–{Math.min(cards.length, (page + 1) * PAGE_SIZE)} / {cards.length}장
                </p>
              </aside>
            )}
          </div>
        )}

        {view === "details" && step === 2 && current && (
          <div className="pad-work">
            <div>
              <p>
                지금 움직임: {motionLabel(current.motion)} · {look.aspect} · {look.preset}
              </p>
              <PreviewStage card={current} look={look} playIndex={playIndex} showTitle={playIndex === 0} />
              <p>
                {playIndex + 1} / {cards.length} · {current.name}
              </p>
              {audioUrl && <audio src={audioUrl} controls style={{ width: "100%", marginTop: 12 }} />}
              {audioName && <p className="note">음악 {audioName}</p>}
              <p className="note">2.5D, 빈틈 메우기, AI 생성, 최종 영상 파일 만들기는 이 패드 앱에서 하지 않습니다.</p>
              <div className="row">
                <button className="ghost" onClick={() => setPlaying((now) => !now)}>
                  {playing ? "미리보기 멈춤" : "미리보기 다시 재생"}
                </button>
                <button className="ghost" onClick={() => setStep(1)}>
                  이전
                </button>
                <button className="ghost" onClick={() => setView("home")}>
                  처음으로
                </button>
              </div>
            </div>
            <aside className="pad-side">
              {pageCards.map((card) => (
                <button
                  key={card.id}
                  className="ghost"
                  onClick={() => setPlayIndex(cards.findIndex((item) => item.id === card.id))}
                >
                  {card.name}
                </button>
              ))}
            </aside>
          </div>
        )}
      </div>
    </div>
  );
}
