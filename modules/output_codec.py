"""
컷 출력 코덱을 기억합니다.

H.264 MP4 또는 ProRes 422 LT MOV 입니다.
설정 파일은 cache/ 에만 두고 git에 올리지 않습니다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from server.project_store import ROOT_DIR

SETTINGS_PATH = ROOT_DIR / "cache" / "output-codec.json"
CODEC_H264 = "h264"
CODEC_PRORES = "prores_lt"


def normalize_codec(value: str | None) -> str:
    text = str(value or "").strip().lower()
    if text in {CODEC_PRORES, "prores", "mov", "prores422lt", "prores_422_lt"}:
        return CODEC_PRORES
    return CODEC_H264


def current_codec() -> str:
    if not SETTINGS_PATH.is_file():
        return CODEC_H264
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return CODEC_H264
    if not isinstance(data, dict):
        return CODEC_H264
    return normalize_codec(str(data.get("codec") or CODEC_H264))


def set_codec(value: str | None) -> dict[str, Any]:
    codec = normalize_codec(value)
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps({"codec": codec}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status()


def status() -> dict[str, Any]:
    codec = current_codec()
    return {
        "codec": codec,
        "label": "ProRes 422 LT MOV" if codec == CODEC_PRORES else "H.264 MP4",
        "extension": ".mov" if codec == CODEC_PRORES else ".mp4",
    }


def graded_name(clip_name: str, codec: str | None = None) -> str:
    stem = Path(clip_name).stem
    chosen = normalize_codec(codec or current_codec())
    return f"{stem}.mov" if chosen == CODEC_PRORES else f"{stem}.mp4"


def ffmpeg_video_args(codec: str | None = None) -> list[str]:
    chosen = normalize_codec(codec or current_codec())
    common = [
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
    ]
    if chosen == CODEC_PRORES:
        return ["-c:v", "prores_ks", "-profile:v", "1", "-pix_fmt", "yuv422p10le", *common]
    return [
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-x264-params",
        "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        *common,
    ]
