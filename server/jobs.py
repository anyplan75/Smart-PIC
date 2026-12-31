"""
화면에서 영상 만들기를 시작할 때 진행률을 기록하고, 취소를 받습니다.
AI 컷이 있으면 최종 합치기 전에 검수 단계에서 멈춥니다.
"""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import Any

from modules.ai_bridge import estimate_storyboard_cost
from modules.camera_moves import apply_card_durations
from modules.fcpxml_exporter import export_fcpxml
from modules.post_ffmpeg import pass1_grade_clips, pass2_assemble
from modules.preprocessor import preprocess_project
from modules.storyboard_render import JobCancelled, render_storyboard_clips
from server.cut_save import copy_cut_file, copy_exported_cuts, current_save_dir
from server.project_store import load_project_json, save_project_json
from server.storyboard import default_cards, restore_storyboard_order, save_storyboard

_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}


def _snapshot_unlocked(project_id: str) -> dict[str, Any]:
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


def job_snapshot(project_id: str) -> dict[str, Any]:
    with _LOCK:
        return _snapshot_unlocked(project_id)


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
        "preprocess": (0, 28),
        "analyze": (28, 36),
        "motion": (36, 74),
        "grade": (74, 86),
        "assemble": (86, 95),
        "fcpxml": (95, 100),
    }
    start, end = weights.get(stage, (0, 100))
    ratio = 0.0 if total <= 0 else max(0.0, min(1.0, current / float(total)))
    percent = int(round(start + (end - start) * ratio))
    _update(project_id, stage=stage, percent=percent, message=message, current=current, total=total)


def _grade_clips(project_id: str, project_dir: Path, preset_name: str | None) -> None:
    """컷마다 색을 맞추고, 몇 번째 컷인지 화면에 알립니다."""
    try:
        pass1_grade_clips(
            project_dir,
            preset_name=preset_name,
            progress=lambda current, total, message: _progress(project_id, "grade", current, total, message),
            cancelled=lambda: _cancelled(project_id),
        )
    except RuntimeError as exc:
        if str(exc) == "cancelled" or _cancelled(project_id):
            raise JobCancelled() from exc
        raise
    if _cancelled(project_id):
        raise JobCancelled()


def _needs_review(project_dir: Path) -> bool:
    data = load_project_json(project_dir)
    cards = list((data.get("storyboard") or {}).get("cards") or [])
    return any(str(card.get("mode")) == "ai" for card in cards)


def _finish_outputs(project_id: str, project_dir: Path, preset_name: str | None) -> None:
    _progress(project_id, "assemble", 0, 1, "컷을 잇고 최종 영상을 만듭니다")
    pass2_assemble(project_dir, preset_name=preset_name)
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


def _ensure_cards(project_dir: Path) -> dict[str, Any]:
    """스토리보드 카드가 없으면 사진 정보로 기본 카드를 만듭니다."""
    data = load_project_json(project_dir)
    story = dict(data.get("storyboard") or {})
    photos = list(data.get("photos") or [])
    if story.get("cards"):
        return data
    return save_storyboard(
        project_dir,
        {
            "preset": story.get("preset") or "따뜻한 필름",
            "aspect": story.get("aspect") or "16:9",
            "cards": default_cards(photos, auto_camera=True),
            "cinematic_auto": False,
            "lock_durations": True,
            "intro_title": story.get("intro_title") or data.get("name") or "",
        },
    )


def _run_prepare(project_id: str, project_dir: Path) -> None:
    """세부 모드용: 사진 분석과 음악 분석만 하고 카드를 준비합니다."""
    try:
        _update(project_id, status="running", cancel=False, error="", percent=1, message="사진을 분석합니다")
        if _cancelled(project_id):
            raise JobCancelled()
        try:
            preprocess_project(
                project_dir,
                progress=lambda cur, total, msg: _progress(project_id, "preprocess", cur, total, msg),
                cancelled=lambda: _cancelled(project_id),
            )
        except RuntimeError as exc:
            if str(exc) == "cancelled" or _cancelled(project_id):
                raise JobCancelled() from exc
            raise
        restore_storyboard_order(project_dir)
        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "analyze", 0, 1, "사진마다 컷 길이를 맞춥니다")
        data = _ensure_cards(project_dir)
        data = apply_card_durations(data)
        save_project_json(project_dir, data)
        _progress(project_id, "analyze", 1, 1, "사진 카드가 준비됐습니다")
        _update(
            project_id,
            status="prepared",
            percent=36,
            stage="prepared",
            message="사진 카드가 준비됐습니다.",
            project=data,
        )
    except JobCancelled:
        data = load_project_json(project_dir)
        data["status"] = "cancelled"
        notes = list(data.get("notes") or [])
        notes.append("사용자가 사진 분석을 취소했습니다.")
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


def _run_job(project_id: str, project_dir: Path) -> None:
    try:
        _update(project_id, status="running", cancel=False, error="", percent=1, message="사진을 분석합니다")
        if _cancelled(project_id):
            raise JobCancelled()
        try:
            preprocess_project(
                project_dir,
                progress=lambda cur, total, msg: _progress(project_id, "preprocess", cur, total, msg),
                cancelled=lambda: _cancelled(project_id),
            )
        except RuntimeError as exc:
            if str(exc) == "cancelled" or _cancelled(project_id):
                raise JobCancelled() from exc
            raise
        restore_storyboard_order(project_dir)
        _progress(project_id, "preprocess", 1, 1, "사진 분석이 끝났습니다")

        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "analyze", 0, 1, "사진마다 컷 길이를 맞춥니다")
        data = _ensure_cards(project_dir)
        data = apply_card_durations(data)
        save_project_json(project_dir, data)
        _progress(project_id, "analyze", 1, 1, "사진 카드가 준비됐습니다")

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
        _grade_clips(project_id, project_dir, story.get("preset"))
        _progress(project_id, "grade", 1, 1, "색보정이 끝났습니다")

        if _needs_review(project_dir):
            data = load_project_json(project_dir)
            _update(
                project_id,
                status="review",
                percent=85,
                stage="review",
                message="AI 컷을 확인한 뒤 영상을 합쳐 주세요.",
                project=data,
            )
            return

        if _cancelled(project_id):
            raise JobCancelled()
        _finish_outputs(project_id, project_dir, story.get("preset"))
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


def _run_review_action(project_id: str, project_dir: Path, action: str, clip_index: int | None) -> None:
    try:
        data = load_project_json(project_dir)
        story = data.get("storyboard") or {}
        if action in {"regenerate", "replace25d"}:
            if clip_index is None:
                raise RuntimeError("바꿀 컷 번호가 없습니다.")
            force_mode = "ai" if action == "regenerate" else "25d"
            _update(project_id, status="running", percent=40, message="고른 컷을 다시 만듭니다")
            render_storyboard_clips(
                project_dir,
                preset_name=story.get("preset"),
                fit_mode=str(story.get("fit") or "crop"),
                reuse=False,
                only_index=int(clip_index),
                force_mode=force_mode,
                progress=lambda stage, cur, total, msg: _progress(project_id, stage, cur, total, msg),
                cancelled=lambda: _cancelled(project_id),
            )
            _grade_clips(project_id, project_dir, story.get("preset"))
            data = load_project_json(project_dir)
            _update(
                project_id,
                status="review",
                percent=85,
                stage="review",
                message="컷을 다시 만들었습니다. 확인한 뒤 영상을 합쳐 주세요.",
                project=data,
            )
            return
        if action == "finish":
            _update(project_id, status="running", cancel=False, percent=85, message="검수가 끝나 영상을 합칩니다")
            _finish_outputs(project_id, project_dir, story.get("preset"))
            final_path = project_dir / "output" / "final.mp4"
            if final_path.is_file():
                try:
                    copy_cut_file(project_dir, final_path)
                except OSError:
                    pass
            return
        raise RuntimeError("알 수 없는 검수 작업입니다.")
    except JobCancelled:
        _update(project_id, status="cancelled", message="작업을 취소했습니다.", cancelled=True)
    except Exception as exc:
        _update(
            project_id,
            status="error",
            message=f"검수 중 문제가 생겼습니다: {exc}",
            error=str(exc),
        )


def start_prepare(project_id: str, project_dir: Path) -> dict[str, Any]:
    with _LOCK:
        current = _JOBS.get(project_id) or {}
        if current.get("status") == "running":
            return _snapshot_unlocked(project_id)
        _JOBS[project_id] = {
            "project_id": project_id,
            "status": "running",
            "stage": "queued",
            "percent": 0,
            "message": "사진 분석을 시작합니다",
            "cancel": False,
            "cancelled": False,
        }
    thread = threading.Thread(target=_run_prepare, args=(project_id, project_dir), daemon=True)
    thread.start()
    return job_snapshot(project_id)


def start_job(project_id: str, project_dir: Path) -> dict[str, Any]:
    data = load_project_json(project_dir)
    story = data.get("storyboard") or {}
    cards = list(story.get("cards") or [])
    if cards:
        cost = estimate_storyboard_cost(cards, list((data.get("audio") or {}).get("cuts") or []))
        budget = int(story.get("budget_krw") or 0)
        if int(cost.get("estimated_krw") or 0) > budget:
            raise RuntimeError("예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.")
    with _LOCK:
        current = _JOBS.get(project_id) or {}
        if current.get("status") == "running":
            return _snapshot_unlocked(project_id)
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


def _cut_indexes(project_dir: Path, indexes: list[int] | None) -> list[int]:
    data = load_project_json(project_dir)
    cards = list((data.get("storyboard") or {}).get("cards") or [])
    photos = list(data.get("photos") or [])
    total = len(cards) or len(photos)
    if not indexes:
        return list(range(total))
    chosen: list[int] = []
    for item in indexes:
        index = int(item)
        if 0 <= index < total and index not in chosen:
            chosen.append(index)
    return chosen


def _export_cut_files(project_dir: Path, indexes: list[int]) -> list[dict[str, Any]]:
    """색보정까지 끝난 컷을 장마다 따로 복사합니다. 한 파일로 합치지 않습니다."""
    data = load_project_json(project_dir)
    cards = list((data.get("storyboard") or {}).get("cards") or [])
    motion_list = list((data.get("video") or {}).get("motion_clips") or [])
    motion = {}
    by_photo = {}
    for i, item in enumerate(motion_list):
        key = int(item.get("index") if item.get("index") is not None else i)
        motion[key] = item
        photo_name = str(item.get("photo") or "")
        if photo_name:
            by_photo[photo_name] = item
    cuts_dir = project_dir / "output" / "cuts"
    cuts_dir.mkdir(parents=True, exist_ok=True)
    exported: list[dict[str, Any]] = []
    previous = {
        str(item.get("file")): item
        for item in ((data.get("video") or {}).get("cut_files") or [])
    }
    kept = dict(previous)
    for index in indexes:
        photo_guess = str((cards[index] if index < len(cards) else {}).get("photo") or "")
        clip = motion.get(index) or by_photo.get(photo_guess) or {}
        source_name = str(clip.get("file") or f"clip_{index:03d}.mp4")
        from modules.output_codec import graded_name, status as codec_status

        graded = project_dir / "clips" / "graded" / graded_name(source_name)
        raw = project_dir / "clips" / source_name
        source = graded if graded.is_file() else raw
        ext = str(codec_status().get("extension") or ".mp4")
        if not source.is_file():
            continue
        photo = str((cards[index] if index < len(cards) else {}).get("photo") or clip.get("photo") or f"photo_{index + 1}")
        stem = Path(photo).stem
        dest_name = f"{index + 1:03d}_{stem}{ext}"
        dest = cuts_dir / dest_name
        shutil.copy2(source, dest)
        item = {
            "index": index,
            "photo": photo,
            "file": dest_name,
            "path": f"output/cuts/{dest_name}",
            "url": f"/projects/{project_dir.name}/cuts/{dest_name}",
            "duration": clip.get("duration"),
            "camera": clip.get("camera"),
            "mode": clip.get("mode"),
        }
        kept[dest_name] = item
        exported.append(item)
    exported = copy_exported_cuts(project_dir, exported)
    for item in exported:
        kept[str(item.get("file"))] = item
    files = [kept[name] for name in sorted(kept)]
    video = dict(data.get("video") or {})
    video["cut_files"] = files
    video["save_dir"] = str(current_save_dir())
    data["video"] = video
    data["status"] = "cuts"
    save_project_json(project_dir, data)
    return files


def _run_cut_job(project_id: str, project_dir: Path, indexes: list[int] | None) -> None:
    """사진마다 촬영 컷 영상 하나씩만 만듭니다. 이어 붙이지 않습니다."""
    try:
        _update(project_id, status="running", cancel=False, error="", percent=1, message="사진을 분석합니다")
        if _cancelled(project_id):
            raise JobCancelled()
        try:
            preprocess_project(
                project_dir,
                progress=lambda cur, total, msg: _progress(project_id, "preprocess", cur, total, msg),
                cancelled=lambda: _cancelled(project_id),
            )
        except RuntimeError as exc:
            if str(exc) == "cancelled" or _cancelled(project_id):
                raise JobCancelled() from exc
            raise
        restore_storyboard_order(project_dir)
        data = _ensure_cards(project_dir)
        data = apply_card_durations(data)
        save_project_json(project_dir, data)
        data = load_project_json(project_dir)
        story = dict(data.get("storyboard") or {})
        photos = list(data.get("photos") or [])
        cards = list(story.get("cards") or [])
        if not cards:
            raise RuntimeError("사진을 분석한 뒤에 촬영 컷을 만들 수 있습니다.")
        data = save_storyboard(
            project_dir,
            {
                "preset": story.get("preset") or "따뜻한 필름",
                "aspect": story.get("aspect") or "16:9",
                "cards": cards,
                "cinematic_auto": False,
                "lock_durations": True,
            },
        )
        data = apply_card_durations(data)
        save_project_json(project_dir, data)
        chosen = _cut_indexes(project_dir, indexes)
        if not chosen:
            raise RuntimeError("만들 사진이 없습니다.")
        data = load_project_json(project_dir)
        story = data.get("storyboard") or {}
        total = len(chosen)
        for step, index in enumerate(chosen, start=1):
            if _cancelled(project_id):
                raise JobCancelled()
            _progress(project_id, "motion", step - 1, total, f"{step} / {total}장 촬영 컷을 만듭니다")
            render_storyboard_clips(
                project_dir,
                preset_name=story.get("preset"),
                fit_mode=str(story.get("fit") or "crop"),
                reuse=True,
                only_index=index,
                separate_cuts=True,
                progress=lambda stage, cur, tot, msg: _progress(project_id, stage, cur, tot, msg),
                cancelled=lambda: _cancelled(project_id),
            )
        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "grade", 0, 1, "컷마다 색을 맞춥니다")
        _grade_clips(project_id, project_dir, story.get("preset"))
        _progress(project_id, "grade", 1, 1, "색보정이 끝났습니다")
        files = _export_cut_files(project_dir, chosen)
        data = load_project_json(project_dir)
        _update(
            project_id,
            status="done",
            percent=100,
            stage="done",
            message="사진마다 촬영 컷이 만들어졌습니다.",
            cut_files=files,
            project=data,
        )
    except JobCancelled:
        data = load_project_json(project_dir)
        data["status"] = "cancelled"
        notes = list(data.get("notes") or [])
        notes.append("사용자가 촬영 컷 만들기를 취소했습니다.")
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


def _run_join_job(project_id: str, project_dir: Path) -> None:
    """사진별 컷을 이어서 긴 영상 하나를 만듭니다. 마무리 문구는 사용자가 적었을 때만 넣습니다."""
    try:
        _update(project_id, status="running", cancel=False, error="", percent=1, message="긴 영상을 준비합니다")
        data = load_project_json(project_dir)
        story = dict(data.get("storyboard") or {})
        cards = list(story.get("cards") or [])
        if not cards:
            raise RuntimeError("사진을 분석한 뒤에 긴 영상을 만들 수 있습니다.")
        motion = list((data.get("video") or {}).get("motion_clips") or [])
        if len(motion) < len(cards):
            _progress(project_id, "motion", 0, len(cards), "사진마다 촬영 컷을 만듭니다")
            render_storyboard_clips(
                project_dir,
                preset_name=story.get("preset"),
                fit_mode=str(story.get("fit") or "crop"),
                reuse=True,
                separate_cuts=True,
                progress=lambda stage, cur, tot, msg: _progress(project_id, stage, cur, tot, msg),
                cancelled=lambda: _cancelled(project_id),
            )
        if _cancelled(project_id):
            raise JobCancelled()
        _progress(project_id, "grade", 0, 1, "컷마다 색을 맞춥니다")
        _grade_clips(project_id, project_dir, story.get("preset"))
        _progress(project_id, "grade", 1, 1, "색보정이 끝났습니다")
        _export_cut_files(project_dir, list(range(len(cards))))
        if _needs_review(project_dir):
            data = load_project_json(project_dir)
            _update(
                project_id,
                status="review",
                percent=85,
                stage="review",
                message="AI 컷을 확인한 뒤 긴 영상을 이어 주세요.",
                project=data,
            )
            return
        _finish_outputs(project_id, project_dir, story.get("preset"))
        final_path = project_dir / "output" / "final.mp4"
        saved_path = ""
        save_error = ""
        if final_path.is_file():
            try:
                saved_path = str(copy_cut_file(project_dir, final_path))
            except OSError as exc:
                save_error = str(exc)
        data = load_project_json(project_dir)
        video = dict(data.get("video") or {})
        video["final_saved_path"] = saved_path
        if save_error:
            video["final_save_error"] = save_error
        data["video"] = video
        save_project_json(project_dir, data)
        _update(
            project_id,
            status="done",
            percent=100,
            stage="done",
            message="컷을 이어 긴 영상을 만들었습니다.",
            final_mp4=str(final_path.resolve()) if final_path.is_file() else "",
            project=data,
        )
    except JobCancelled:
        data = load_project_json(project_dir)
        data["status"] = "cancelled"
        notes = list(data.get("notes") or [])
        notes.append("사용자가 긴 영상 만들기를 취소했습니다.")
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


def start_join_job(project_id: str, project_dir: Path) -> dict[str, Any]:
    data = load_project_json(project_dir)
    story = data.get("storyboard") or {}
    cards = list(story.get("cards") or [])
    if not cards:
        raise RuntimeError("사진을 분석한 뒤에 긴 영상을 만들 수 있습니다.")
    cost = estimate_storyboard_cost(cards, list((data.get("audio") or {}).get("cuts") or []))
    budget = int(story.get("budget_krw") or 0)
    if int(cost.get("estimated_krw") or 0) > budget:
        raise RuntimeError("예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.")
    with _LOCK:
        current = _JOBS.get(project_id) or {}
        if current.get("status") == "running":
            return _snapshot_unlocked(project_id)
        _JOBS[project_id] = {
            "project_id": project_id,
            "status": "running",
            "stage": "queued",
            "percent": 0,
            "message": "긴 영상 만들기를 시작합니다",
            "cancel": False,
            "cancelled": False,
        }
    thread = threading.Thread(target=_run_join_job, args=(project_id, project_dir), daemon=True)
    thread.start()
    return job_snapshot(project_id)


def start_cut_job(project_id: str, project_dir: Path, indexes: list[int] | None = None) -> dict[str, Any]:
    data = load_project_json(project_dir)
    story = data.get("storyboard") or {}
    cards = list(story.get("cards") or [])
    if not cards:
        raise RuntimeError("사진을 분석한 뒤에 촬영 컷을 만들 수 있습니다.")
    chosen_cards = cards
    if indexes is not None:
        chosen_cards = [cards[i] for i in indexes if 0 <= i < len(cards)]
    if chosen_cards:
        cost = estimate_storyboard_cost(chosen_cards, list((data.get("audio") or {}).get("cuts") or []))
        budget = int(story.get("budget_krw") or 0)
        if int(cost.get("estimated_krw") or 0) > budget:
            raise RuntimeError("예상 비용이 예산 상한을 넘어 영상을 만들 수 없습니다.")
    with _LOCK:
        current = _JOBS.get(project_id) or {}
        if current.get("status") == "running":
            return _snapshot_unlocked(project_id)
        _JOBS[project_id] = {
            "project_id": project_id,
            "status": "running",
            "stage": "queued",
            "percent": 0,
            "message": "촬영 컷 만들기를 시작합니다",
            "cancel": False,
            "cancelled": False,
        }
    thread = threading.Thread(target=_run_cut_job, args=(project_id, project_dir, indexes), daemon=True)
    thread.start()
    return job_snapshot(project_id)


def start_review_action(project_id: str, project_dir: Path, action: str, clip_index: int | None = None) -> dict[str, Any]:
    with _LOCK:
        current = _JOBS.get(project_id) or {}
        if current.get("status") == "running":
            return _snapshot_unlocked(project_id)
        _JOBS[project_id] = {
            "project_id": project_id,
            "status": "running",
            "stage": "review",
            "percent": 85,
            "message": "검수 작업을 시작합니다",
            "cancel": False,
            "cancelled": False,
        }
    thread = threading.Thread(
        target=_run_review_action,
        args=(project_id, project_dir, action, clip_index),
        daemon=True,
    )
    thread.start()
    return job_snapshot(project_id)
