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


def output_size(aspect: str) -> tuple[int, int]:
    """화면 비율에 맞는 가로·세로 픽셀. 21:9는 영화 비율의 실제 화면입니다."""
    if aspect == "21:9":
        return 1920, 822
    return 1920, 1080
