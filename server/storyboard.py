"""
화면에서 고른 사진 순서, 움직임, 제목을 project.json에 저장합니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.ai_bridge import DEFAULT_BUDGET_KRW, ai_status, estimate_storyboard_cost
from modules.audio_analyzer import analyze_project
from modules.camera_moves import (
    apply_card_durations,
    apply_package_to_cards,
    camera_family,
    normalize_camera,
    normalize_motion_style,
    normalize_package,
    normalize_speed,
    pick_auto_camera,
)
from modules.presets import list_preset_names, normalize_aspect
from server.project_store import load_project_json, save_project_json


SECTION_IDS = ("intro", "develop", "climax", "outro")
SECTION_LABELS = {"intro": "도입", "develop": "전개", "climax": "절정", "outro": "마무리"}


def _clean_scenario(raw: Any) -> dict[str, Any]:
    """기승전결 분위기, 전환 속도, 구간 자막을 저장할 모양으로 맞춥니다."""
    source = raw if isinstance(raw, dict) else {}
    sections_in = source.get("sections") if isinstance(source.get("sections"), list) else []
    by_id = {str(item.get("id") or ""): item for item in sections_in if isinstance(item, dict)}
    sections = []
    for section_id in SECTION_IDS:
        item = by_id.get(section_id) or {}
        pace = str(item.get("pace") or "보통")
        if pace not in {"느림", "보통", "빠름"}:
            pace = "보통"
        sections.append(
            {
                "id": section_id,
                "label": SECTION_LABELS[section_id],
                "mood": str(item.get("mood") or "").strip()[:40],
                "pace": pace,
                "caption": str(item.get("caption") or "").strip()[:80],
            }
        )
    return {"sections": sections}


def default_cards(photos: list[dict[str, Any]], auto_camera: bool = True) -> list[dict[str, Any]]:
    cards = []
    for index, photo in enumerate(photos):
        name = photo.get("preprocessed_name") or photo.get("raw_name")
        focus_x = float(photo.get("focus_x") or 0.5)
        focus_y = float(photo.get("focus_y") or 0.5)
        camera = (
            pick_auto_camera(
                index,
                int(photo.get("width") or 1),
                int(photo.get("height") or 1),
                focus_x,
                focus_y,
                str(photo.get("focus_method") or "") == "face",
            )
            if auto_camera
            else "dolly_in"
        )
        cards.append(
            {
                "photo": name,
                "mode": "2d",
                "intensity": "보통",
                "speed": "보통",
                "motion_style": "연속 흐름",
                "camera": camera,
                "handheld": False,
                "duration": 3.0,
            }
        )
    return apply_package_to_cards(cards, "시네마틱 글라이드")


def restore_storyboard_order(project_dir: Path) -> dict[str, Any]:
    """전처리가 사진 순서를 다시 맞춰도, 스토리보드에서 고른 순서를 되돌립니다."""
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    cards = list((data.get("storyboard") or {}).get("cards") or [])
    photos = list(data.get("photos") or [])
    if not cards or not photos:
        return data
    by_name = {str(item.get("preprocessed_name") or item.get("raw_name")): item for item in photos}
    ordered = []
    seen: set[str] = set()
    for card in cards:
        name = str(card.get("photo") or "")
        if name in by_name and name not in seen:
            ordered.append(by_name[name])
            seen.add(name)
    for photo in photos:
        name = str(photo.get("preprocessed_name") or photo.get("raw_name"))
        if name not in seen:
            ordered.append(photo)
    data["photos"] = ordered
    save_project_json(project_dir, data)
    return data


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
        speed = normalize_speed(card.get("speed") or card.get("intensity"))
        intensity = "미세" if speed == "느림" else "보통"
        motion_style = normalize_motion_style(card.get("motion_style"))
        camera = normalize_camera(card.get("camera") or card.get("motion"))
        handheld = bool(card.get("handheld")) or camera == "handheld"
        try:
            duration = float(card.get("duration") if card.get("duration") not in (None, "") else 3.0)
        except (TypeError, ValueError):
            duration = 3.0
        duration = max(0.8, min(12.0, duration))
        try:
            depth_strength = float(card.get("depth_strength") if card.get("depth_strength") not in (None, "") else 50)
        except (TypeError, ValueError):
            depth_strength = 50.0
        try:
            focus_blur = float(card.get("focus_blur") if card.get("focus_blur") not in (None, "") else 0)
        except (TypeError, ValueError):
            focus_blur = 0.0
        saved_card = {
            "photo": name,
            "mode": mode,
            "intensity": intensity,
            "speed": speed,
            "motion_style": motion_style,
            "camera": camera,
            "camera_family": camera_family(camera),
            "handheld": handheld,
            "duration": round(duration, 2),
            "depth_strength": round(max(0.0, min(100.0, depth_strength)), 1),
            "focus_blur": round(max(0.0, min(100.0, focus_blur)), 1),
        }
        recommended_camera = str(card.get("recommended_camera") or "")
        recommended_mode = str(card.get("recommended_mode") or "")
        if recommended_camera:
            saved_card["recommended_camera"] = normalize_camera(recommended_camera)
        if recommended_mode in {"2d", "25d", "ai"}:
            saved_card["recommended_mode"] = recommended_mode
        cards.append(saved_card)
        ordered_photos.append(by_name[name])
        seen.add(name)
    for photo in photos:
        name = str(photo.get("preprocessed_name") or photo.get("raw_name"))
        if name not in seen:
            cards.append(
                {
                    "photo": name,
                    "mode": "2d",
                    "intensity": "보통",
                    "speed": "보통",
                    "motion_style": "연속 흐름",
                    "camera": "dolly_in",
                    "camera_family": "dolly",
                    "handheld": False,
                    "duration": 3.0,
                }
            )
            ordered_photos.append(photo)

    preset = str(payload.get("preset") or (data.get("storyboard") or {}).get("preset") or "따뜻한 필름")
    if preset not in list_preset_names():
        preset = "따뜻한 필름"
    aspect = normalize_aspect(payload.get("aspect") or (data.get("storyboard") or {}).get("aspect"))
    previous = data.get("storyboard") or {}
    intro_title = str(payload.get("intro_title") if payload.get("intro_title") is not None else previous.get("intro_title") or data.get("name") or "")
    # 마무리 문구는 기본값을 비워 둡니다. 사용자가 적었을 때만 저장합니다.
    if payload.get("outro_text") is not None:
        outro_text = str(payload.get("outro_text") or "").strip()
    else:
        outro_text = str(previous.get("outro_text") or "").strip()
    scenario_in = payload.get("scenario") if isinstance(payload.get("scenario"), dict) else previous.get("scenario")
    scenario = _clean_scenario(scenario_in)
    package = normalize_package(payload.get("package") or (data.get("storyboard") or {}).get("package"))
    if payload.get("apply_package"):
        cards = apply_package_to_cards(cards, package)
    fit = str(payload.get("fit") or (data.get("storyboard") or {}).get("fit") or "crop")
    if fit not in {"crop", "blur_pillar"}:
        fit = "crop"
    try:
        budget_krw = int(payload.get("budget_krw") if payload.get("budget_krw") is not None else (data.get("storyboard") or {}).get("budget_krw") or DEFAULT_BUDGET_KRW)
    except (TypeError, ValueError):
        budget_krw = DEFAULT_BUDGET_KRW
    budget_krw = max(0, budget_krw)

    old_order = [str(item.get("preprocessed_name") or item.get("raw_name")) for item in photos]
    new_order = [str(item.get("preprocessed_name") or item.get("raw_name")) for item in ordered_photos]
    data["photos"] = ordered_photos
    data["storyboard"] = {
        "preset": preset,
        "aspect": aspect,
        "fit": fit,
        "package": package,
        "intro_title": intro_title,
        "outro_text": outro_text,
        "scenario": scenario,
        "inpaint": str(payload.get("inpaint") or "opencv"),
        "virtual_focus": bool(payload.get("virtual_focus")),
        "cards": cards,
        "budget_krw": budget_krw,
        "cinematic_auto": bool(payload.get("cinematic_auto") if payload.get("cinematic_auto") is not None else (data.get("storyboard") or {}).get("cinematic_auto")),
        "lock_durations": bool(payload.get("lock_durations") if payload.get("lock_durations") is not None else (data.get("storyboard") or {}).get("lock_durations")),
        "ai": ai_status(),
        "cost": estimate_storyboard_cost(cards, list((data.get("audio") or {}).get("cuts") or [])),
    }
    cost = data["storyboard"]["cost"]
    data["storyboard"]["over_budget"] = int(cost.get("estimated_krw") or 0) > budget_krw
    data["storyboard"]["ai_ready"] = bool((data["storyboard"]["ai"] or {}).get("ready"))
    data["storyboard"]["ai_note"] = str((data["storyboard"]["ai"] or {}).get("note") or "")
    video = dict(data.get("video") or {})
    video["preset"] = preset
    video["aspect"] = aspect
    data["video"] = video
    save_project_json(project_dir, data)

    if old_order != new_order and (data.get("audio") or {}).get("ok"):
        data = analyze_project(project_dir)
    data = load_project_json(project_dir)
    data = apply_card_durations(data)
    save_project_json(project_dir, data)
    data = load_project_json(project_dir)
    story = dict(data.get("storyboard") or {})
    story["cost"] = estimate_storyboard_cost(list(story.get("cards") or []), list((data.get("audio") or {}).get("cuts") or []))
    story["over_budget"] = int(story["cost"].get("estimated_krw") or 0) > int(story.get("budget_krw") or 0)
    data["storyboard"] = story
    save_project_json(project_dir, data)
    return data
