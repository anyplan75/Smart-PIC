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

실행:
  python -m uvicorn server.main:app --host 127.0.0.1 --port 8765
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from modules.presets import list_preset_names, load_presets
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
    ROOT_DIR,
    create_project,
    list_projects,
    load_project_json,
    resolve_project,
)

# 비밀 값이 있으면 secrets/.env 또는 루트 .env 에서만 읽습니다. 코드에는 넣지 않습니다.
load_dotenv(ROOT_DIR / "secrets" / ".env")
load_dotenv(ROOT_DIR / ".env")

app = FastAPI(
    title="Smart-PIC",
    description="사진과 음악으로 영상을 만드는 서버",
    version="0.2.0",
)


def _save_uploads(files: list[UploadFile], dest_dir: Path, allowed: set[str]) -> list[Path]:
    """업로드된 파일을 임시 폴더에 저장합니다."""
    saved: list[Path] = []
    dest_dir.mkdir(parents=True, exist_ok=True)
    for upload in files:
        filename = Path(upload.filename or "upload.bin").name
        suffix = Path(filename).suffix.lower()
        if suffix not in allowed:
            continue
        target = dest_dir / filename
        if target.exists():
            target = dest_dir / f"{Path(filename).stem}_{len(saved) + 1}{suffix}"
        with target.open("wb") as handle:
            shutil.copyfileobj(upload.file, handle)
        saved.append(target)
    return saved


@app.get("/health")
def health() -> dict[str, str]:
    """서버가 살아 있는지 확인합니다."""
    return {"status": "ok", "service": "Smart-PIC"}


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
    return load_project_json(project_dir)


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


def run() -> None:
    """python -m server.main 으로 서버를 켤 때 사용합니다."""
    import uvicorn

    host = os.getenv("SMARTPIC_HOST", "127.0.0.1")
    port = int(os.getenv("SMARTPIC_PORT", "8765"))
    uvicorn.run("server.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    run()
