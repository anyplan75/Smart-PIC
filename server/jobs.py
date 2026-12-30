"""
화면에서 영상 만들기를 시작할 때 진행률을 기록하고, 취소를 받습니다.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from modules.audio_analyzer import analyze_project
from modules.fcpxml_exporter import export_fcpxml
from modules.post_ffmpeg import pass1_grade_clips, pass2_assemble
from modules.preprocessor import preprocess_project
from modules.storyboard_render import JobCancelled, render_storyboard_clips
from server.project_store import load_project_json, save_project_json

_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}


def job_snapshot(project_id: str) -> dict[str, Any]:
    with _LOCK:
        job = dict(_JOBS.get(project_id) or {})
    if not job:
        return {
            "project_id": project_id,
            "status": "idle",
            "stage": "",
            "percent": 0,
            "message": "아직 작업을 시작하지 않았습니다.",
            "cancelled": False,
        }
    job.pop("thread", None)
    return job


def _update(project_id: str, **fields: Any) -> None:
    with _LOCK:
        job = _JOBS.setdefault(project_id, {"project_id": project_id})
        job.update(fields)
        job["updated_at"] = time.time()


def request_cancel(project_id: str) -> dict[str, Any]:
    with _LOCK:
        job = _JOBS.get(project_id)
        if job and job.get("status") == "running":
            job["cancel"] = True
            job["message"] = "취소를 요청했습니다. 지금 하던 컷이 끝나면 멈춥니다."
    return job_snapshot(project_id)


def _cancelled(project_id: str) -> bool:
    with _LOCK:
        job = _JOBS.get(project_id) or {}
        return bool(job.get("cancel"))


def _progress(project_id: str, stage: str, current: int, total: int, message: str) -> None:
    weights = {
        "preprocess": (0, 15),
        "analyze": (15, 25),
        "motion": (25, 70),
        "grade": (70, 85),
        "assemble": (85, 95),
        "fcpxml": (95, 100),
    }
    start, end = weights.get(stage, (0, 100))
    ratio = 0.0 if total <= 0 else max(0.0, min(1.0, current / float(total)))
    percent = int(round(start + (end - start) * ratio))
    _update(project_id, stage=stage, percent=percent, message=message, current=current, total=total)


def _run_job(project_id: str, project_dir: Path) -> None:
    try:
        _update(project_id, status="running", cancel=False, error="", percent=1, message="전처리를 시작합니다")
        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "preprocess", 0, 1, "사진을 정리합니다")
        preprocess_project(project_dir)
        _progress(project_id, "preprocess", 1, 1, "사진 정리가 끝났습니다")

        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "analyze", 0, 1, "음악을 분석합니다")
        analyze_project(project_dir)
        _progress(project_id, "analyze", 1, 1, "음악 분석이 끝났습니다")

        if _cancelled(project_id):
            raise JobCancelled()
        data = load_project_json(project_dir)
        story = data.get("storyboard") or {}
        render_storyboard_clips(
            project_dir,
            preset_name=story.get("preset"),
            fit_mode=str(story.get("fit") or "crop"),
            progress=lambda stage, cur, total, msg: _progress(project_id, stage, cur, total, msg),
            cancelled=lambda: _cancelled(project_id),
        )

        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "grade", 0, 1, "컷마다 색을 맞춥니다")
        pass1_grade_clips(project_dir, preset_name=story.get("preset"))
        _progress(project_id, "grade", 1, 1, "색보정이 끝났습니다")

        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "assemble", 0, 1, "컷을 잇고 최종 영상을 만듭니다")
        pass2_assemble(project_dir, preset_name=story.get("preset"))
        _progress(project_id, "assemble", 1, 1, "최종 영상이 만들어졌습니다")

        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "fcpxml", 0, 1, "Final Cut 타임라인을 만듭니다")
        exported = export_fcpxml(project_dir)
        _progress(project_id, "fcpxml", 1, 1, "Final Cut 타임라인을 저장했습니다")

        data = load_project_json(project_dir)
        _update(
            project_id,
            status="done",
            percent=100,
            stage="done",
            message="영상 만들기가 끝났습니다.",
            final_mp4=str((project_dir / "output" / "final.mp4").resolve()),
            fcpxml=exported.get("path"),
            validation=(exported.get("validation") or {}),
            project=data,
        )
    except JobCancelled:
        data = load_project_json(project_dir)
        data["status"] = "cancelled"
        notes = list(data.get("notes") or [])
        notes.append("사용자가 영상 만들기를 취소했습니다.")
        data["notes"] = notes
        save_project_json(project_dir, data)
        _update(project_id, status="cancelled", message="작업을 취소했습니다.", cancelled=True)
    except Exception as exc:
        _update(
            project_id,
            status="error",
            message=f"작업 중 문제가 생겼습니다: {exc}",
            error=str(exc),
        )


def start_job(project_id: str, project_dir: Path) -> dict[str, Any]:
    with _LOCK:
        current = _JOBS.get(project_id) or {}
        if current.get("status") == "running":
            return job_snapshot(project_id)
        _JOBS[project_id] = {
            "project_id": project_id,
            "status": "running",
            "stage": "queued",
            "percent": 0,
            "message": "작업을 시작합니다",
            "cancel": False,
            "cancelled": False,
        }
    thread = threading.Thread(target=_run_job, args=(project_id, project_dir), daemon=True)
    thread.start()
    return job_snapshot(project_id)
