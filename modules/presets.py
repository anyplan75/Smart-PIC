"""
assets/presets.json 을 읽어 영상 프리셋을 고르는 도구입니다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from server.project_store import ROOT_DIR

PRESETS_PATH = ROOT_DIR / "assets" / "presets.json"


def load_presets() -> dict[str, Any]:
    with PRESETS_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def list_preset_names() -> list[str]:
    data = load_presets()
    return list((data.get("presets") or {}).keys())


def get_preset(name: str | None) -> dict[str, Any]:
    """이름으로 프리셋을 찾습니다. 없거나 비면 기본 프리셋을 씁니다."""
    data = load_presets()
    presets = data.get("presets") or {}
    chosen = (name or "").strip() or data.get("default") or "따뜻한 필름"
    if chosen not in presets:
        chosen = data.get("default") or next(iter(presets))
    preset = dict(presets[chosen])
    preset["name"] = chosen
    lut_path = ROOT_DIR / preset["lut"]
    preset["lut_path"] = str(lut_path)
    return preset


ALLOWED_ASPECTS = ("16:9", "21:9", "9:16")


def normalize_aspect(value: str | None, fallback: str = "16:9") -> str:
    """화면 비율 글자를 허용된 값으로 맞춥니다."""
    text = str(value or "").strip()
    if text in ALLOWED_ASPECTS:
        return text
    if fallback in ALLOWED_ASPECTS:
        return fallback
    return "16:9"


def output_size(aspect: str) -> tuple[int, int]:
    """화면 비율에 맞는 가로·세로 픽셀. 21:9는 영화 비율, 9:16은 세로 화면입니다."""
    if aspect == "21:9":
        return 1920, 822
    if aspect == "9:16":
        return 1080, 1920
    return 1920, 1080


def project_aspect(data: dict, preset: dict | None = None) -> str:
    """프로젝트에 저장된 비율을 우선하고, 없으면 프리셋 비율을 씁니다."""
    story = data.get("storyboard") or {}
    video = data.get("video") or {}
    fallback = str((preset or {}).get("aspect") or "16:9")
    return normalize_aspect(story.get("aspect") or video.get("aspect"), fallback)


def final_canvas(aspect: str) -> tuple[int, int]:
    """최종 파일 화면 크기. 21:9만 16:9 안에 영화 여백을 넣습니다."""
    if aspect == "9:16":
        return 1080, 1920
    return 1920, 1080
