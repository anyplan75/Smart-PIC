"""
화면에서 고른 사진 순서, 움직임, 제목을 project.json에 저장합니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.audio_analyzer import analyze_project
from modules.presets import list_preset_names, normalize_aspect
from server.project_store import load_project_json, save_project_json


def default_cards(photos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cards = []
    for photo in photos:
        name = photo.get("preprocessed_name") or photo.get("raw_name")
        cards.append(
            {
                "photo": name,
                "mode": "2d",
                "intensity": "보통",
            }
        )
    return cards


def save_storyboard(project_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """스토리보드를 저장하고, 사진 순서가 바뀌면 컷 시간표를 다시 나눕니다."""
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    photos = list(data.get("photos") or [])
    by_name = {str(item.get("preprocessed_name") or item.get("raw_name")): item for item in photos}

    cards_in = list(payload.get("cards") or [])
    cards: list[dict[str, Any]] = []
    ordered_photos: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in cards_in:
        name = str(card.get("photo") or "")
        if name not in by_name or name in seen:
            continue
        mode = str(card.get("mode") or "2d")
        if mode not in {"2d", "25d", "ai"}:
            mode = "2d"
        intensity = str(card.get("intensity") or "보통")
        if intensity not in {"미세", "보통"}:
            intensity = "보통"
        cards.append({"photo": name, "mode": mode, "intensity": intensity})
        ordered_photos.append(by_name[name])
        seen.add(name)
    for photo in photos:
        name = str(photo.get("preprocessed_name") or photo.get("raw_name"))
        if name not in seen:
            cards.append({"photo": name, "mode": "2d", "intensity": "보통"})
            ordered_photos.append(photo)

    preset = str(payload.get("preset") or (data.get("storyboard") or {}).get("preset") or "따뜻한 필름")
    if preset not in list_preset_names():
        preset = "따뜻한 필름"
    aspect = normalize_aspect(payload.get("aspect") or (data.get("storyboard") or {}).get("aspect"))
    intro_title = str(payload.get("intro_title") if payload.get("intro_title") is not None else (data.get("storyboard") or {}).get("intro_title") or data.get("name") or "")
    outro_text = str(payload.get("outro_text") if payload.get("outro_text") is not None else (data.get("storyboard") or {}).get("outro_text") or "함께해 주셔서 고맙습니다")
    fit = str(payload.get("fit") or (data.get("storyboard") or {}).get("fit") or "crop")
    if fit not in {"crop", "blur_pillar"}:
        fit = "crop"

    old_order = [str(item.get("preprocessed_name") or item.get("raw_name")) for item in photos]
    new_order = [str(item.get("preprocessed_name") or item.get("raw_name")) for item in ordered_photos]
    data["photos"] = ordered_photos
    data["storyboard"] = {
        "preset": preset,
        "aspect": aspect,
        "fit": fit,
        "intro_title": intro_title,
        "outro_text": outro_text,
        "inpaint": str(payload.get("inpaint") or "opencv"),
        "virtual_focus": bool(payload.get("virtual_focus")),
        "cards": cards,
        "ai_ready": False,
        "ai_note": "AI 생성은 아직 준비되지 않았습니다.",
    }
    video = dict(data.get("video") or {})
    video["preset"] = preset
    video["aspect"] = aspect
    data["video"] = video
    save_project_json(project_dir, data)

    if old_order != new_order and (data.get("audio") or {}).get("ok"):
        data = analyze_project(project_dir)
    return load_project_json(project_dir)
