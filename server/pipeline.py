"""
프로젝트 만들기 → 사진 전처리 → 음악 분석을 한 줄로 실행하는 도구입니다.
CLI와 FastAPI가 같은 함수를 씁니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.audio_analyzer import analyze_project
from modules.preprocessor import preprocess_project
from server.project_store import create_project, load_project_json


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


def read_status(project_dir: Path) -> dict[str, Any]:
    return load_project_json(project_dir)
