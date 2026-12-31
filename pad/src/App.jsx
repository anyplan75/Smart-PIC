import { useEffect, useRef, useState } from "react";
import { cardsToFilm, downloadBlob } from "./simpleClips";
import { TECHNIQUES, PACKAGES, SPEEDS, applyPackage, familyOf, motionLabel } from "./motions";
import { ASPECTS } from "./looks";
import PreviewStage from "./PreviewStage";

const IMAGE_ACCEPT = ".jpg,.jpeg,.png,.webp,.heic,.heif,image/jpeg,image/png,image/webp,image/heic";
const AUDIO_ACCEPT = ".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif,audio/mpeg,audio/mp3,audio/wav,audio/mp4,audio/aac";
const IMAGE_NAME = /\.(jpe?g|png|webp|heic|heif|gif|bmp|tiff?)$/i;

async function makeThumb(file) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 160 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.7));
  return URL.createObjectURL(blob);
}

function estimateSeconds(cards) {
  return cards.reduce((sum, card) => sum + Math.max(2, Number(card.duration) || 3), 0);
}

export default function App() {
  const [mode, setMode] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get("mode") === "detail" ? "detail" : "easy";
    } catch {
      return "easy";
    }
  });
  const [cards, setCards] = useState([]);
  const [pack, setPack] = useState("시네마틱 글라이드");
  const [aspect, setAspect] = useState("16:9");
  const [audioUrl, setAudioUrl] = useState("");
  const [audioName, setAudioName] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [previewIndex, setPreviewIndex] = useState(-1);
  const photoInput = useRef(null);
  const musicInput = useRef(null);
  const cardsRef = useRef(cards);
  const audioUrlRef = useRef(audioUrl);
  const dragIndex = useRef(null);
  cardsRef.current = cards;
  audioUrlRef.current = audioUrl;

  const look = { preset: "따뜻한 필름", aspect };
  const seconds = estimateSeconds(cards);
  const musicCount = audioName ? 1 : 0;

  useEffect(() => {
    return () => {
      cardsRef.current.forEach((card) => {
        URL.revokeObjectURL(card.thumb);
        URL.revokeObjectURL(card.url);
      });
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    };
  }, []);

  async function addPhotos(fileList) {
    const files = [...fileList].filter((file) => file.type.startsWith("image/") || IMAGE_NAME.test(file.name));
    if (!files.length) return;
    setBusy(true);
    setNote("");
    try {
      const next = [];
      for (const file of files) {
        next.push({
          id: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(16).slice(2)}`,
          name: file.name,
          file,
          url: URL.createObjectURL(file),
          thumb: await makeThumb(file),
          motion: "dolly_in",
          speed: "보통",
          handheld: false,
          duration: 3,
        });
      }
      setCards((prev) => applyPackage([...prev, ...next], pack));
    } finally {
      setBusy(false);
    }
  }

  function choosePackage(nextPack) {
    setPack(nextPack);
    setCards((prev) => applyPackage(prev, nextPack));
  }

  function moveCard(from, to) {
    if (to < 0 || to >= cards.length || from === to) return;
    const next = [...cards];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    setCards(next);
  }

  function updateCard(id, patch) {
    setCards((prev) => prev.map((card) => (card.id === id ? { ...card, ...patch } : card)));
  }

  async function makeFilm() {
    if (!cards.length) {
      setNote("사진을 한 장 이상 넣어 주세요.");
      return;
    }
    setBusy(true);
    setNote("시네마틱 영상을 만드는 중입니다.");
    try {
      const clip = await cardsToFilm(cards, look, audioUrl, (ratio) => {
        setNote(`시네마틱 영상을 만드는 중입니다. ${Math.round(ratio * 100)}%`);
      });
      downloadBlob(clip.blob, `Smart-PIC.${clip.ext}`);
      setNote("시네마틱 영상을 저장했습니다.");
    } catch (err) {
      setNote(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app pad-app">
      <header className="topbar">
        <div className="brand">Smart-PIC</div>
        <div className="modes">
          <button type="button" className={mode === "easy" ? "on" : ""} onClick={() => setMode("easy")}>간편 모드</button>
          <button type="button" className={mode === "detail" ? "on" : ""} onClick={() => setMode("detail")}>세부 모드</button>
        </div>
        <div />
      </header>

      <div className="panel">
        {mode === "easy" && (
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
            <button type="button" className="pick-btn" onClick={() => photoInput.current?.click()} disabled={busy}>
              사진 불러오기
            </button>
            <p className="meta">
              {cards.length ? `사진 ${cards.length}장 · 예상 길이 ${seconds}초` : "아직 사진이 없습니다."}
            </p>
            {cards.length > 0 && (
              <div className="thumbs">
                {cards.map((card) => (
                  <img key={card.id} src={card.thumb} alt="" />
                ))}
              </div>
            )}

            <input
              ref={musicInput}
              className="hidden-file"
              type="file"
              accept={AUDIO_ACCEPT}
              onChange={(e) => {
                const file = e.target.files[0] || null;
                if (audioUrl) URL.revokeObjectURL(audioUrl);
                setAudioName(file ? file.name : "");
                setAudioUrl(file ? URL.createObjectURL(file) : "");
                e.target.value = "";
              }}
            />
            <button type="button" className="pick-btn ghost" onClick={() => musicInput.current?.click()} disabled={busy}>
              배경음악 선택
            </button>
            <p className="meta">{musicCount ? `배경음악 ${musicCount}개 · ${audioName}` : "배경음악 0개"}</p>

            <label>연출 패키지</label>
            <div className="cards-4">
              {PACKAGES.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={pack === item.id ? "choice on" : "choice"}
                  onClick={() => choosePackage(item.id)}
                >
                  {item.id}
                </button>
              ))}
            </div>

            <label>화면 비율</label>
            <div className="cards-3">
              {ASPECTS.map((item) => (
                <button
                  key={item}
                  type="button"
                  className={aspect === item ? "choice on" : "choice"}
                  onClick={() => setAspect(item)}
                >
                  {item}
                </button>
              ))}
            </div>

            {previewIndex >= 0 && cards[previewIndex] && (
              <>
                <PreviewStage card={cards[previewIndex]} look={look} playIndex={previewIndex} />
                <p className="meta">{motionLabel(cards[previewIndex].motion)} · {previewIndex + 1} / {cards.length}</p>
              </>
            )}

            <div className="row">
              <button type="button" onClick={makeFilm} disabled={!cards.length || busy}>
                시네마틱 영상 만들기 · 약 {seconds || 0}초
              </button>
            </div>
            {cards.length > 0 && (
              <div className="row">
                <button type="button" className="ghost" onClick={() => setPreviewIndex(0)} disabled={busy}>
                  미리보기
                </button>
              </div>
            )}
          </>
        )}

        {mode === "detail" && (
          <>
            <p className="meta">
              {cards.length ? `사진 ${cards.length}장 · 예상 길이 ${seconds}초` : "간편 모드에서 사진을 불러오세요."}
            </p>
            {cards.map((card, index) => {
              const family = familyOf(card.motion);
              const technique = TECHNIQUES.find((item) => item.id === family) || TECHNIQUES[0];
              return (
                <div
                  key={card.id}
                  className="detail-card"
                  draggable
                  onDragStart={() => {
                    dragIndex.current = index;
                  }}
                  onDragOver={(event) => event.preventDefault()}
                  onDrop={(event) => {
                    event.preventDefault();
                    const from = dragIndex.current;
                    dragIndex.current = null;
                    if (from === null) return;
                    moveCard(from, index);
                  }}
                >
                  <img src={card.thumb} alt="" />
                  <div>
                    <strong>{index + 1}. {card.name}</strong>
                    <label>촬영 기법</label>
                    <div className="cards-4">
                      {TECHNIQUES.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          className={family === item.id ? "choice on" : "choice"}
                          onClick={() => updateCard(card.id, { motion: item.moves[0] })}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>
                    {technique.moves.length > 1 && (
                      <div className="cards-3">
                        {technique.moves.map((move) => (
                          <button
                            key={move}
                            type="button"
                            className={card.motion === move ? "choice on" : "choice"}
                            onClick={() => updateCard(card.id, { motion: move })}
                          >
                            {motionLabel(move)}
                          </button>
                        ))}
                      </div>
                    )}
                    <label>속도</label>
                    <div className="cards-3">
                      {SPEEDS.map((item) => (
                        <button
                          key={item}
                          type="button"
                          className={(card.speed || "보통") === item ? "choice on" : "choice"}
                          onClick={() => updateCard(card.id, { speed: item })}
                        >
                          {item}
                        </button>
                      ))}
                    </div>
                    <div className="row">
                      <button type="button" className="ghost" onClick={() => moveCard(index, index - 1)} disabled={index === 0}>앞으로</button>
                      <button type="button" className="ghost" onClick={() => moveCard(index, index + 1)} disabled={index === cards.length - 1}>뒤로</button>
                    </div>
                  </div>
                </div>
              );
            })}
            <div className="row">
              <button type="button" onClick={makeFilm} disabled={!cards.length || busy}>
                시네마틱 영상 만들기 · 약 {seconds || 0}초
              </button>
            </div>
          </>
        )}
        {note && <p className="note">{note}</p>}
        {busy && !note && <p className="note">사진을 준비하는 중입니다.</p>}
      </div>
    </div>
  );
}
