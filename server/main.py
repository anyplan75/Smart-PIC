"""
Smart-PIC FastAPI 서버.

브라우저나 다른 프로그램이 아래 주소로 기능을 시험할 수 있습니다.
  GET  /health
  GET  /presets
  GET  /projects
  POST /projects              사진·음악을 올려 프로젝트 생성
  POST /projects/{id}/preprocess
  POST /projects/{id}/analyze
  POST /projects/{id}/motion     2d 또는 25d 움직임 컷
  POST /projects/{id}/grade     1차 색보정. 체크포인트가 있으면 건너뜀
  POST /projects/{id}/assemble  2차 연결과 final.mp4
  POST /projects/{id}/video     움직임부터 최종 영상까지
  POST /pipeline              생성부터 분석까지 한 번에
  GET  /projects/{id}

화면용:
  POST /ui/projects
  POST /ui/simple-clips
  POST /ui/open-folder
  GET  /ui/cut-save
  POST /ui/cut-save
  GET  /ui/gemini-key
  POST /ui/gemini-key
  POST /projects/{id}/storyboard
  GET  /projects/{id}/preview
  POST /projects/{id}/render
  GET  /projects/{id}/events
  POST /projects/{id}/cancel
  GET  /projects/{id}/final.mp4
  GET  /projects/{id}/fcpxml

실행:
  python -m uvicorn server.main:app --host 127.0.0.1 --port 43300
개인용으로 폰·패드가 붙게 하려면:
  서버켜기.command 를 더블클릭하거나
  zsh scripts/start-personal-server.sh
"""

from __future__ import annotations

import asyncio
import threading
import time
import json
import mimetypes
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from modules.ai_bridge import ai_status, estimate_storyboard_cost
from modules.config import gemini_key_status, load_gemini_key, save_app_gemini_key
from modules.audio_analyzer import analyze_project
from modules.fcpxml_exporter import export_fcpxml
from modules.presets import list_preset_names, load_presets
from modules.preprocessor import preprocess_project
from server.cut_save import copy_cut_file, set_save_dir, status as cut_save_status
from server.jobs import job_snapshot, request_cancel, start_cut_job, start_job, start_join_job, start_prepare, start_review_action
from server.photo_folder import folder_status, preview_path, selected_photo_paths, set_photo_folder
from server.review import review_payload
from server.pipeline import (
    run_analyze,
    run_assemble,
    run_full_pipeline,
    run_grade,
    run_motion,
    run_preprocess,
    run_video,
)
from server.project_store import (
    AUDIO_EXTS,
    IMAGE_EXTS,
    PROJECTS_DIR,
    ROOT_DIR,
    create_project,
    find_audio,
    list_projects,
    load_project_json,
    resolve_project,
    save_project_json,
)
from server.connect_auth import (
    HEADER_NAME,
    codes_match,
    is_loopback,
    mac_status,
    prepare_connect_code,
    write_status,
)
from server.storyboard import default_cards, save_storyboard

# 비밀 값이 있으면 secrets/.env 또는 루트 .env 에서만 읽습니다. 코드에는 넣지 않습니다.
load_dotenv(ROOT_DIR / "secrets" / ".env")
load_dotenv(ROOT_DIR / ".env")
# 제미나이 열쇠는 .pass를 먼저 읽고, 없으면 앱 설정 키를 씁니다. 화면에는 보내지 않습니다.
load_gemini_key()


def prepare_sandbox_mimetypes() -> None:
    """샌드박스 안에서는 맥 시스템 MIME 목록을 읽지 못할 수 있어, 기본 형식만 직접 넣습니다."""
    # init(files=[]) 는 빈 목록이어도 시스템 파일을 다시 붙입니다. 그래서 목록 자체를 비웁니다.
    mimetypes.knownfiles = []
    mimetypes.init()
    for ext, mime in {
        ".html": "text/html",
        ".htm": "text/html",
        ".css": "text/css",
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".ico": "image/x-icon",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
        ".map": "application/json",
        ".mp3": "audio/mpeg",
        ".mp4": "video/mp4",
        ".wasm": "application/wasm",
        ".txt": "text/plain",
    }.items():
        mimetypes.add_type(mime, ext)


prepare_sandbox_mimetypes()

PORT = int(os.getenv("SMARTPIC_PORT", "43300"))
prepare_connect_code()
write_status(PORT)

app = FastAPI(
    title="Smart-PIC",
    description="사진과 음악으로 영상을 만드는 서버",
    version="0.3.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:43330",
        "http://localhost:43330",
        "http://127.0.0.1:43331",
        "http://localhost:43331",
        "http://127.0.0.1:43332",
        "http://localhost:43332",
        "capacitor://localhost",
        "ionic://localhost",
        "http://localhost",
        "https://localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 이벤트 루프가 멈추면 서버가 스스로 끝나, 앱을 다시 열 때 새 서버를 켤 수 있습니다.
_LOOP_BEAT = time.monotonic()
_WATCHDOG_STARTED = False


def _start_loop_watchdog() -> None:
    global _WATCHDOG_STARTED
    if _WATCHDOG_STARTED:
        return
    _WATCHDOG_STARTED = True

    def watch() -> None:
        time.sleep(20)
        while True:
            if time.monotonic() - _LOOP_BEAT > 12:
                os._exit(1)
            time.sleep(2)

    threading.Thread(target=watch, name="smartpic-watchdog", daemon=True).start()


@app.on_event("startup")
async def _watch_event_loop() -> None:
    global _LOOP_BEAT
    _LOOP_BEAT = time.monotonic()
    _start_loop_watchdog()

    async def beat() -> None:
        global _LOOP_BEAT
        while True:
            _LOOP_BEAT = time.monotonic()
            await asyncio.sleep(1)

    asyncio.create_task(beat())


def _request_code(request: Request) -> str:
    header = request.headers.get(HEADER_NAME) or request.headers.get("X-SmartPIC-Code") or ""
    query = request.query_params.get("code") or ""
    return (header or query).strip()


def _is_public_path(path: str) -> bool:
    if path in {"/health", "/pair", "/mac", "/mac/status", "/favicon.ico"}:
        return True
    if path.startswith("/assets/"):
        return True
    if path in {"/", "/index.html"}:
        return True
    return False


@app.middleware("http")
async def connect_guard(request: Request, call_next):
    """같은 와이파이의 다른 기기는 연결 암호가 있어야 기능을 씁니다."""
    path = request.url.path
    client = request.client.host if request.client else ""
    if path in {"/mac", "/mac/status"} and not is_loopback(client):
        return JSONResponse({"detail": "맥 안내 화면은 이 맥에서만 볼 수 있습니다."}, status_code=403)
    if request.method == "OPTIONS" or _is_public_path(path) or is_loopback(client):
        return await call_next(request)
    if codes_match(_request_code(request)):
        return await call_next(request)
    return JSONResponse({"detail": "연결 암호가 없거나 맞지 않습니다."}, status_code=401)


_TYPE_SUFFIX = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/flac": ".flac",
    "audio/ogg": ".ogg",
    "audio/aiff": ".aiff",
    "audio/x-aiff": ".aiff",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/tiff": ".tif",
    "image/bmp": ".bmp",
}


def _suffix_from_type(content_type: str | None, allowed: set[str]) -> str:
    guessed = _TYPE_SUFFIX.get((content_type or "").split(";")[0].strip().lower(), "")
    return guessed if guessed in allowed else ""


def _save_uploads(files: list[UploadFile], dest_dir: Path, allowed: set[str]) -> list[Path]:
    """업로드된 파일을 임시 폴더에 저장합니다."""
    saved: list[Path] = []
    dest_dir.mkdir(parents=True, exist_ok=True)
    for upload in files:
        filename = Path(upload.filename or "upload.bin").name
        suffix = Path(filename).suffix.lower()
        if suffix not in allowed:
            guessed = _suffix_from_type(upload.content_type, allowed)
            if guessed:
                filename = f"{Path(filename).stem or 'upload'}{guessed}"
                suffix = guessed
            else:
                continue
        target = dest_dir / filename
        if target.exists():
            target = dest_dir / f"{Path(filename).stem}_{len(saved) + 1}{suffix}"
        with target.open("wb") as handle:
            shutil.copyfileobj(upload.file, handle)
        saved.append(target)
    return saved


def _prepare_ui_project(project_dir: Path, preset: str, aspect: str) -> dict[str, Any]:
    from modules.camera_moves import apply_card_durations

    preprocess_project(project_dir)
    data = load_project_json(project_dir)
    data = save_storyboard(
        project_dir,
        {
            "preset": preset,
            "aspect": aspect,
            "cards": default_cards(list(data.get("photos") or [])),
            "lock_durations": True,
            "intro_title": data.get("name") or "",
        },
    )
    data = apply_card_durations(data)
    save_project_json(project_dir, data)
    return load_project_json(project_dir)


def _waveform_peaks(audio_path: Path, buckets: int = 240) -> list[float]:
    """브라우저 미리보기용으로 음악 파형을 작은 숫자 목록으로 줄입니다."""
    data, _sr = sf.read(str(audio_path), always_2d=True)
    mono = np.mean(np.abs(data), axis=1)
    if mono.size == 0:
        return [0.0] * buckets
    size = max(1, int(np.ceil(mono.size / float(buckets))))
    peaks = []
    for i in range(buckets):
        chunk = mono[i * size : (i + 1) * size]
        peaks.append(float(chunk.max()) if chunk.size else 0.0)
    top = max(peaks) or 1.0
    return [round(value / top, 4) for value in peaks]


@app.get("/health")
async def health() -> dict[str, str | bool]:
    """서버가 살아 있는지 확인합니다. 암호 값은 넣지 않습니다."""
    return {"status": "ok", "service": "Smart-PIC", "needs_code": True}


@app.post("/pair")
async def pair(request: Request) -> dict[str, str | bool]:
    """아이폰·아이패드가 주소와 연결 암호를 확인할 때 씁니다."""
    given = _request_code(request)
    if not given:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        given = str((payload or {}).get("code") or "").strip()
    if not codes_match(given):
        raise HTTPException(status_code=401, detail="연결 암호가 맞지 않습니다.")
    return {"ok": True, "message": "맥 서버에 연결됐습니다."}


@app.get("/mac", response_class=HTMLResponse)
def mac_page(request: Request) -> HTMLResponse:
    """맥에서 주소와 연결 암호를 보여 주는 안내 화면입니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="맥 안내 화면은 이 맥에서만 볼 수 있습니다.")
    html = (Path(__file__).resolve().parent / "mac_page.html").read_text(encoding="utf-8")
    return HTMLResponse(html)


@app.get("/mac/status")
def mac_page_status(request: Request) -> dict:
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="맥 안내 화면은 이 맥에서만 볼 수 있습니다.")
    return mac_status(PORT)


@app.get("/presets")
def api_presets() -> dict[str, Any]:
    data = load_presets()
    return {"default": data.get("default"), "names": list_preset_names(), "presets": data.get("presets")}


@app.get("/projects")
def api_list_projects() -> dict[str, Any]:
    return {"projects": list_projects()}


@app.get("/projects/{project_id}")
def api_get_project(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = load_project_json(project_dir)
    from modules.ai_director import public_recommend_note

    notes = [public_recommend_note(note) for note in list(data.get("notes") or [])]
    if notes != list(data.get("notes") or []):
        data["notes"] = notes
    save_project_json(project_dir, data)
    return data


@app.post("/projects")
async def api_create_project(
    name: str = Form(""),
    photos: list[UploadFile] = File(default=[]),
    audio: UploadFile | None = File(default=None),
) -> JSONResponse:
    """사진과 음악을 받아 프로젝트 폴더를 만듭니다."""
    with tempfile.TemporaryDirectory(prefix="smartpic_") as tmp:
        tmp_dir = Path(tmp)
        photo_paths = _save_uploads(photos or [], tmp_dir / "photos", IMAGE_EXTS)
        audio_path = None
        if audio is not None and audio.filename:
            saved = _save_uploads([audio], tmp_dir / "audio", AUDIO_EXTS)
            audio_path = saved[0] if saved else None
        project_dir = create_project(name, photo_paths, audio_path)
    data = load_project_json(project_dir)
    return JSONResponse({"project_id": project_dir.name, "project": data})


@app.post("/ui/mac-projects")
async def api_ui_mac_projects(
    name: str = Form(""),
    folder_name: str = Form(""),
    preset: str = Form("따뜻한 필름"),
    aspect: str = Form("16:9"),
    cinematic_auto: str = Form("true"),
    photos: list[UploadFile] = File(default=[]),
    audio: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    """맥 화면: 사진만 저장하고, 분석은 뒤에서 진행률과 함께 합니다."""
    from server.storyboard import save_storyboard

    with tempfile.TemporaryDirectory(prefix="smartpic_") as tmp:
        tmp_dir = Path(tmp)
        photo_paths = _save_uploads(photos or [], tmp_dir / "photos", IMAGE_EXTS)
        if not photo_paths:
            raise HTTPException(status_code=400, detail="사진을 한 장 이상 넣어 주세요.")
        project_dir = create_project(name, photo_paths, None, folder_name=folder_name)
    save_storyboard(
        project_dir,
        {
            "preset": preset,
            "aspect": aspect,
            "cards": [],
            "cinematic_auto": False,
            "lock_durations": True,
            "intro_title": name or "",
        },
    )
    data = load_project_json(project_dir)
    return {"project_id": project_dir.name, "project": data}


@app.post("/ui/projects")
async def api_ui_create_project(
    name: str = Form(""),
    preset: str = Form("따뜻한 필름"),
    aspect: str = Form("16:9"),
    photos: list[UploadFile] = File(default=[]),
    audio: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    """화면 1단계: 프로젝트를 만들고 사진·음악 분석을 끝냅니다."""
    with tempfile.TemporaryDirectory(prefix="smartpic_") as tmp:
        tmp_dir = Path(tmp)
        photo_paths = _save_uploads(photos or [], tmp_dir / "photos", IMAGE_EXTS)
        if not photo_paths:
            raise HTTPException(status_code=400, detail="사진을 한 장 이상 넣어 주세요.")
        audio_path = None
        if audio is not None and audio.filename:
            saved = _save_uploads([audio], tmp_dir / "audio", AUDIO_EXTS)
            audio_path = saved[0] if saved else None
            if audio_path is None:
                raise HTTPException(status_code=400, detail="이 음악 파일은 받을 수 없습니다. mp3, wav, m4a 같은 음악 파일을 넣어 주세요.")
        project_dir = create_project(name, photo_paths, audio_path)
    data = _prepare_ui_project(project_dir, preset, aspect)
    return {"project_id": project_dir.name, "project": data}


@app.post("/ui/simple-clips")
async def api_ui_simple_clips(
    name: str = Form(""),
    photos: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    """사진을 짧은 영상 파일로만 바꿔 폴더에 모읍니다."""
    from modules.simple_clips import make_simple_clips

    with tempfile.TemporaryDirectory(prefix="smartpic_simple_") as tmp:
        tmp_dir = Path(tmp)
        photo_paths = _save_uploads(photos or [], tmp_dir / "photos", IMAGE_EXTS)
        if not photo_paths:
            raise HTTPException(status_code=400, detail="사진을 한 장 이상 넣어 주세요.")
        try:
            return make_simple_clips(photo_paths, name)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/ui/output-codec")
def api_output_codec_status(request: Request) -> dict[str, Any]:
    """지금 컷 출력 코덱을 알려 줍니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 출력 코덱을 볼 수 있습니다.")
    from modules.output_codec import status as codec_status

    return codec_status()


@app.post("/ui/output-codec")
def api_output_codec_set(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """설정에서 고른 출력 코덱을 기억합니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 출력 코덱을 바꿀 수 있습니다.")
    from modules.output_codec import set_codec

    return set_codec(str(payload.get("codec") or "h264"))


@app.post("/ui/open-save-folder")
def api_ui_open_save_folder(request: Request) -> dict[str, Any]:
    """촬영 컷이 저장된 폴더를 Finder로 엽니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 폴더를 열 수 있습니다.")
    from server.cut_save import current_save_dir, ensure_save_dir

    target = ensure_save_dir(current_save_dir())
    subprocess.run(["open", str(target)], check=False)
    return {"ok": True, "path": str(target)}


@app.post("/ui/open-folder")
def api_ui_open_folder(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """맥에서만, 결과 폴더를 Finder로 엽니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 폴더를 열 수 있습니다.")
    target = Path(str(payload.get("path") or "")).resolve()
    try:
        target.relative_to(PROJECTS_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="결과 폴더만 열 수 있습니다.") from exc
    if not target.exists():
        raise HTTPException(status_code=404, detail="결과 폴더가 없습니다.")
    subprocess.run(["open", str(target)], check=False)
    return {"ok": True, "path": str(target)}


@app.get("/ui/cut-save")
def api_cut_save_status(request: Request) -> dict[str, Any]:
    """지금 촬영 컷을 넣는 폴더를 알려 줍니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 저장 폴더를 볼 수 있습니다.")
    return cut_save_status()


@app.post("/ui/cut-save")
def api_cut_save_set(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """설정에서 고른 폴더를 촬영 컷 저장 위치로 기억합니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 저장 폴더를 바꿀 수 있습니다.")
    try:
        return set_save_dir(str(payload.get("path") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"저장 폴더를 만들지 못했습니다: {exc}") from exc


@app.post("/projects/{project_id}/cuts/{filename}/save")
def api_cut_save_one(project_id: str, filename: str, request: Request) -> dict[str, Any]:
    """이 컷 저장. 지정한 폴더에 같은 파일을 다시 넣습니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 컷을 저장할 수 있습니다.")
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    name = Path(filename).name
    source = project_dir / "output" / "cuts" / name
    if not source.is_file():
        raise HTTPException(status_code=404, detail="촬영 컷 영상이 없습니다.")
    previous = None
    data = load_project_json(project_dir)
    for item in list((data.get("video") or {}).get("cut_files") or []):
        if str(item.get("file")) == name and item.get("saved_path"):
            previous = Path(str(item.get("saved_path")))
            break
    try:
        saved = copy_cut_file(project_dir, source, existing=previous)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"컷을 저장하지 못했습니다: {exc}") from exc
    data = load_project_json(project_dir)
    video = dict(data.get("video") or {})
    files = []
    for item in list(video.get("cut_files") or []):
        next_item = dict(item)
        if str(next_item.get("file")) == name:
            next_item["saved_path"] = str(saved)
        files.append(next_item)
    video["cut_files"] = files
    data["video"] = video
    save_project_json(project_dir, data)
    return {"ok": True, "file": name, "saved_path": str(saved), "save_dir": cut_save_status()["path"]}


@app.post("/projects/{project_id}/audio")
async def api_project_audio(project_id: str, audio: UploadFile = File(...)) -> dict[str, Any]:
    """세부 모드에서 고른 배경음악을 프로젝트에 넣습니다."""
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="이 음악 파일은 받을 수 없습니다.")
    audio_dir = project_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    for old in audio_dir.iterdir():
        if old.is_file():
            old.unlink()
    dest = audio_dir / f"source{suffix}"
    dest.write_bytes(await audio.read())
    data = load_project_json(project_dir)
    data["audio_file"] = f"audio/{dest.name}"
    save_project_json(project_dir, data)
    analyze_project(project_dir)
    return {"project_id": project_id, "project": load_project_json(project_dir)}


@app.post("/projects/{project_id}/scenario")
def api_scenario(project_id: str) -> dict[str, Any]:
    """세부 모드: 제미나이가 사진을 보고 시나리오와 컷 추천을 채웁니다. 열쇠 값은 돌려주지 않습니다."""
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    from modules.ai_director import public_recommend_error, recommend_project

    try:
        data = recommend_project(project_dir)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=public_recommend_error(exc)) from exc
    return {"project_id": project_id, "project": data}


@app.post("/projects/{project_id}/storyboard")
def api_storyboard(project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = save_storyboard(project_dir, payload)
    return {"project_id": project_id, "project": data}


@app.get("/projects/{project_id}/preview")
def api_preview(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = load_project_json(project_dir)
    audio_path = find_audio(project_dir)
    peaks = _waveform_peaks(audio_path) if audio_path else []
    photos = []
    for photo in data.get("photos") or []:
        name = photo.get("preprocessed_name") or photo.get("raw_name")
        photos.append(
            {
                "photo": name,
                "url": f"/projects/{project_id}/media/preprocessed/{name}",
                "focus_x": photo.get("focus_x"),
                "focus_y": photo.get("focus_y"),
            }
        )
    return {
        "project_id": project_id,
        "name": data.get("name"),
        "storyboard": data.get("storyboard") or {},
        "photos": photos,
        "cuts": (data.get("audio") or {}).get("cuts") or [],
        "duration_sec": (data.get("audio") or {}).get("duration_sec") or 0,
        "waveform": peaks,
        "audio_url": f"/projects/{project_id}/media/audio" if audio_path else "",
        "has_audio": audio_path is not None,
    }


@app.get("/projects/{project_id}/media/preprocessed/{filename}")
def api_preprocessed_photo(project_id: str, filename: str) -> FileResponse:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = project_dir / "preprocessed" / Path(filename).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="사진이 없습니다.")
    return FileResponse(path)


@app.get("/projects/{project_id}/media/audio")
def api_audio(project_id: str) -> FileResponse:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = find_audio(project_dir)
    if path is None:
        raise HTTPException(status_code=404, detail="음악이 없습니다.")
    return FileResponse(path)


@app.post("/projects/{project_id}/prepare")
def api_prepare(project_id: str) -> dict[str, Any]:
    """세부 모드: 사진·음악 분석을 뒤에서 하고 카드를 준비합니다."""
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return start_prepare(project_id, project_dir)


@app.post("/projects/{project_id}/cuts")
async def api_cuts(project_id: str, request: Request) -> dict[str, Any]:
    """사진마다 촬영 컷 영상을 하나씩 만듭니다. 이어 붙이지 않습니다."""
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    indexes = None
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if isinstance(payload, dict) and payload.get("indexes") is not None:
        indexes = [int(item) for item in list(payload.get("indexes") or [])]
    try:
        return start_cut_job(project_id, project_dir, indexes)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/projects/{project_id}/cuts")
def api_cut_list(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = load_project_json(project_dir)
    files = list((data.get("video") or {}).get("cut_files") or [])
    return {"project_id": project_id, "cuts": files}


@app.get("/projects/{project_id}/cuts/{filename}")
def api_cut_file(project_id: str, filename: str) -> FileResponse:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    name = Path(filename).name
    path = project_dir / "output" / "cuts" / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="촬영 컷 영상이 없습니다.")
    media = "video/quicktime" if path.suffix.lower() == ".mov" else "video/mp4"
    return FileResponse(path, media_type=media, filename=name)


@app.get("/ui/photo-folder")
def api_photo_folder_status(request: Request) -> dict[str, Any]:
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 사진 폴더를 볼 수 있습니다.")
    return folder_status()


@app.post("/ui/photo-folder")
def api_photo_folder_set(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 사진 폴더를 고를 수 있습니다.")
    try:
        return set_photo_folder(str(payload.get("path") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/ui/photo-folder/preview/{filename}")
def api_photo_folder_preview(filename: str, request: Request) -> FileResponse:
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 사진 폴더를 볼 수 있습니다.")
    try:
        path = preview_path(filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path)


@app.post("/ui/mac-projects-from-folder")
def api_mac_projects_from_folder(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """세부 모드: 고른 폴더에서 필요한 사진만 프로젝트로 만듭니다."""
    from server.storyboard import save_storyboard

    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 사진 폴더를 쓸 수 있습니다.")
    try:
        photo_paths = selected_photo_paths(list(payload.get("names") or []))
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    folder_name = str(payload.get("folder_name") or folder_status().get("name") or "")
    name = str(payload.get("name") or "")
    preset = str(payload.get("preset") or "따뜻한 필름")
    aspect = str(payload.get("aspect") or "16:9")
    project_dir = create_project(name, photo_paths, None, folder_name=folder_name)
    save_storyboard(
        project_dir,
        {
            "preset": preset,
            "aspect": aspect,
            "cards": [],
            "cinematic_auto": True,
            "intro_title": name or "",
        },
    )
    data = load_project_json(project_dir)
    return {"project_id": project_dir.name, "project": data}


@app.post("/projects/{project_id}/join")
def api_join(project_id: str) -> dict[str, Any]:
    """세부 모드: 사진별 컷을 이어 긴 영상을 만듭니다."""
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        return start_join_job(project_id, project_dir)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/projects/{project_id}/render")
def api_render(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = load_project_json(project_dir)
    story = data.get("storyboard") or {}
    cost = estimate_storyboard_cost(list(story.get("cards") or []), list((data.get("audio") or {}).get("cuts") or []))
    budget = int(story.get("budget_krw") or 0)
    if int(cost.get("estimated_krw") or 0) > budget:
        raise HTTPException(status_code=400, detail="예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.")
    try:
        return start_job(project_id, project_dir)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/projects/{project_id}/job")
def api_job(project_id: str) -> dict[str, Any]:
    return job_snapshot(project_id)


@app.get("/projects/{project_id}/events")
async def api_events(project_id: str) -> StreamingResponse:
    """작업 진행률을 브라우저로 계속 보냅니다."""

    async def generate():
        while True:
            snap = await asyncio.to_thread(job_snapshot, project_id)
            yield f"data: {json.dumps(snap, ensure_ascii=False)}\n\n"
            if snap.get("status") in {"done", "review", "error", "cancelled", "idle", "prepared"}:
                break
            await asyncio.sleep(0.4)

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/projects/{project_id}/cancel")
def api_cancel(project_id: str) -> dict[str, Any]:
    return request_cancel(project_id)


@app.get("/projects/{project_id}/final.mp4")
def api_final(project_id: str) -> FileResponse:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = project_dir / "output" / "final.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="완성 영상이 아직 없습니다.")
    return FileResponse(path, media_type="video/mp4", filename="final.mp4")


@app.get("/ui/gemini-key")
def api_gemini_key_status(request: Request) -> dict[str, Any]:
    """제미나이 키가 있는지만 알려 줍니다. 키 값은 넣지 않습니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 제미나이 키 설정을 볼 수 있습니다.")
    load_gemini_key()
    return gemini_key_status()


@app.post("/ui/gemini-key")
def api_gemini_key_save(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """설정에서 넣은 제미나이 키를 비밀 파일에 저장합니다. 키 값은 응답에 넣지 않습니다."""
    client = request.client.host if request.client else ""
    if not is_loopback(client):
        raise HTTPException(status_code=403, detail="이 맥에서만 제미나이 키를 넣을 수 있습니다.")
    try:
        save_app_gemini_key(str(payload.get("key") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="제미나이 키를 저장하지 못했습니다.") from exc
    return gemini_key_status()


@app.get("/ai/status")
def api_ai_status() -> dict[str, Any]:
    """열쇠 값은 빼고, AI 연결이 준비됐는지만 알려 줍니다."""
    load_gemini_key()
    return ai_status()


@app.get("/projects/{project_id}/ai-estimate")
def api_ai_estimate(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = load_project_json(project_dir)
    story = data.get("storyboard") or {}
    cost = estimate_storyboard_cost(list(story.get("cards") or []), list((data.get("audio") or {}).get("cuts") or []))
    budget = int(story.get("budget_krw") or 0)
    return {
        "project_id": project_id,
        "budget_krw": budget,
        "over_budget": int(cost.get("estimated_krw") or 0) > budget,
        "cost": cost,
        "ai": ai_status(),
    }


@app.get("/projects/{project_id}/media/clips/{filename}")
def api_clip_media(project_id: str, filename: str) -> FileResponse:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    name = Path(filename).name
    graded = project_dir / "clips" / "graded" / name
    raw = project_dir / "clips" / name
    path = graded if graded.is_file() else raw
    if not path.is_file():
        raise HTTPException(status_code=404, detail="컷 영상이 없습니다.")
    return FileResponse(path, media_type="video/mp4")


@app.get("/projects/{project_id}/review")
def api_review(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return review_payload(project_id, project_dir)


@app.post("/projects/{project_id}/review")
def api_review_action(project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    action = str(payload.get("action") or "")
    if action not in {"regenerate", "replace25d", "finish"}:
        raise HTTPException(status_code=400, detail="검수 작업이 올바르지 않습니다.")
    clip_index = payload.get("clip_index")
    return start_review_action(project_id, project_dir, action, None if clip_index is None else int(clip_index))


@app.get("/projects/{project_id}/fcpxml")
def api_fcpxml(project_id: str) -> FileResponse:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = project_dir / "output" / "timeline.fcpxml"
    if not path.is_file():
        export_fcpxml(project_dir)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="FCPXML이 아직 없습니다.")
    return FileResponse(path, media_type="application/xml", filename="timeline.fcpxml")


@app.post("/projects/{project_id}/preprocess")
def api_preprocess(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run_preprocess(project_dir)


@app.post("/projects/{project_id}/analyze")
def api_analyze(project_id: str) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run_analyze(project_dir)


@app.post("/projects/{project_id}/motion")
def api_motion(
    project_id: str,
    preset: str = Form("따뜻한 필름"),
    fit: str = Form("crop"),
    mode: str = Form(""),
    depth_model: str = Form("small"),
    inpaint: str = Form("opencv"),
    virtual_focus: str = Form("false"),
) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run_motion(
        project_dir,
        preset_name=preset,
        fit_mode=fit,
        cut_mode=mode,
        depth_model=depth_model,
        inpaint_mode=inpaint,
        virtual_focus=str(virtual_focus).lower() in {"1", "true", "yes", "on"},
    )


@app.post("/projects/{project_id}/grade")
def api_grade(project_id: str, preset: str = Form("")) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run_grade(project_dir, preset_name=preset or None)


@app.post("/projects/{project_id}/assemble")
def api_assemble(project_id: str, preset: str = Form("")) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run_assemble(project_dir, preset_name=preset or None)


@app.post("/projects/{project_id}/video")
def api_video(
    project_id: str,
    preset: str = Form("따뜻한 필름"),
    fit: str = Form("crop"),
    mode: str = Form(""),
    depth_model: str = Form("small"),
    inpaint: str = Form("opencv"),
    virtual_focus: str = Form("false"),
) -> dict[str, Any]:
    try:
        project_dir = resolve_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = run_video(
        project_dir,
        preset_name=preset,
        fit_mode=fit,
        cut_mode=mode,
        depth_model=depth_model,
        inpaint_mode=inpaint,
        virtual_focus=str(virtual_focus).lower() in {"1", "true", "yes", "on"},
    )
    data["final_mp4"] = str(project_dir / "output" / "final.mp4")
    return data


@app.post("/pipeline")
async def api_pipeline(
    name: str = Form(""),
    photos: list[UploadFile] = File(default=[]),
    audio: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    """생성, 전처리, 분석을 한 번에 실행합니다."""
    with tempfile.TemporaryDirectory(prefix="smartpic_") as tmp:
        tmp_dir = Path(tmp)
        photo_paths = _save_uploads(photos or [], tmp_dir / "photos", IMAGE_EXTS)
        audio_path = None
        if audio is not None and audio.filename:
            saved = _save_uploads([audio], tmp_dir / "audio", AUDIO_EXTS)
            audio_path = saved[0] if saved else None
        data = run_full_pipeline(name, photo_paths, audio_path)
    return data


DIST_DIR = ROOT_DIR / "app" / "dist"
if DIST_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="ui")


def run() -> None:
    """python -m server.main 으로 서버를 켤 때 사용합니다."""
    import uvicorn

    from scripts.ensure_gemini_module import main as ensure_gemini_module

    # 모듈이 없어도 화면은 켭니다. 앱을 다시 열 때 설치를 시도합니다.
    ensure_gemini_module()

    personal = os.getenv("SMARTPIC_PERSONAL", "").strip() in {"1", "true", "yes", "on"}
    default_host = "0.0.0.0" if personal else "127.0.0.1"
    host = os.getenv("SMARTPIC_HOST", default_host)
    port = int(os.getenv("SMARTPIC_PORT", "43300"))
    write_status(port)
    uvicorn.run("server.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    run()
