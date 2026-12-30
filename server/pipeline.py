"""
프로젝트 만들기 → 사진 전처리 → 음악 분석 → 영상 만들기를 실행하는 도구입니다.
CLI와 FastAPI가 같은 함수를 씁니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.audio_analyzer import analyze_project
from modules.depth_25d import render_project_clips_25d
from modules.motion_2d import render_project_clips
from modules.post_ffmpeg import pass1_grade_clips, pass2_assemble, render_video
from modules.preprocessor import preprocess_project
from server.project_store import create_project, load_project_json, save_project_json


def run_full_pipeline(
    name: str | None,
    photo_paths: list[Path],
    audio_path: Path | None,
) -> dict[str, Any]:
    """새 프로젝트를 만들고 전처리와 오디오 분석까지 진행합니다."""
    project_dir = create_project(name, photo_paths, audio_path)
    preprocess_project(project_dir)
    data = analyze_project(project_dir)
    data["project_dir"] = str(project_dir)
    return data


def run_preprocess(project_dir: Path) -> dict[str, Any]:
    return preprocess_project(project_dir)


def run_analyze(project_dir: Path) -> dict[str, Any]:
    return analyze_project(project_dir)


def _normalize_cut_mode(cut_mode: str | None, project_dir: Path) -> str:
    text = (cut_mode or "").strip().lower()
    if text in {"25d", "2.5d", "depth"}:
        return "25d"
    if text in {"2d"}:
        return "2d"
    data = load_project_json(project_dir)
    saved = str((data.get("video") or {}).get("cut_mode") or "2d").lower()
    return "25d" if saved in {"25d", "2.5d"} else "2d"


def run_motion(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    cut_mode: str | None = None,
    depth_model: str | None = None,
    inpaint_mode: str = "opencv",
    virtual_focus: bool = False,
    reuse: bool = True,
) -> dict[str, Any]:
    """컷 모드가 2d 이면 기존 움직임, 25d 이면 깊이 기반 움직임을 만듭니다."""
    mode = _normalize_cut_mode(cut_mode, project_dir)
    data = load_project_json(project_dir)
    video = dict(data.get("video") or {})
    video["cut_mode"] = mode
    data["video"] = video
    save_project_json(project_dir, data)

    if mode == "25d":
        return render_project_clips_25d(
            project_dir,
            preset_name=preset_name,
            fit_mode=fit_mode,
            depth_model=depth_model,
            inpaint_mode=inpaint_mode,
            virtual_focus=virtual_focus,
            reuse=reuse,
        )
    return render_project_clips(
        project_dir, preset_name=preset_name, fit_mode=fit_mode, reuse=reuse
    )


def run_grade(project_dir: Path, preset_name: str | None = None) -> dict[str, Any]:
    return pass1_grade_clips(project_dir, preset_name=preset_name)


def run_assemble(project_dir: Path, preset_name: str | None = None) -> dict[str, Any]:
    return pass2_assemble(project_dir, preset_name=preset_name)


def run_video(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    cut_mode: str | None = None,
    depth_model: str | None = None,
    inpaint_mode: str = "opencv",
    virtual_focus: bool = False,
) -> dict[str, Any]:
    data = render_video(
        project_dir,
        preset_name=preset_name,
        fit_mode=fit_mode,
        cut_mode=cut_mode,
        depth_model=depth_model,
        inpaint_mode=inpaint_mode,
        virtual_focus=virtual_focus,
    )
    data["project_dir"] = str(project_dir)
    return data


def read_status(project_dir: Path) -> dict[str, Any]:
    return load_project_json(project_dir)
