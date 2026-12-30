"""
전처리 사진을 보고 촬영 기법과 방식을 추천합니다.

빠른 Flash 모델만 씁니다. 유료 영상 생성은 여기서 하지 않습니다.
사진마다 촬영 기법 1가지, 2D/2.5D/AI 중 방식, 짧은 도입 제목과 마무리 문구를
project.json 에 기록합니다. AI 생성은 핵심 컷만 고릅니다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from modules.camera_moves import CAMERA_MOVES, camera_family, normalize_camera
from modules.config import gemini_key_present, load_gemini_key
from server.project_store import load_project_json, save_project_json

FLASH_MODEL = "gemini-3.5-flash-lite"
MAX_AI_CUTS = 2


def _photo_path(project_dir: Path, photo: dict[str, Any]) -> Path | None:
    name = str(photo.get("preprocessed_name") or photo.get("raw_name") or "")
    if not name:
        return None
    path = project_dir / "preprocessed" / name
    if path.is_file():
        return path
    raw = project_dir / "raw" / str(photo.get("raw_name") or name)
    return raw if raw.is_file() else None


def _parse_json(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _safe_mode(value: str) -> str:
    mode = str(value or "2d").strip().lower()
    if mode in {"2.5d", "2.5", "25"}:
        return "25d"
    if mode in {"2d", "25d", "ai"}:
        return mode
    return "2d"


def recommend_project(project_dir: Path) -> dict[str, Any]:
    """사진을 분석해 추천을 project.json 에 적습니다. 실패하면 기존 카드를 유지합니다."""
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    photos = list(data.get("photos") or [])
    story = dict(data.get("storyboard") or {})
    cards = list(story.get("cards") or [])
    if not photos:
        return data
    load_gemini_key()
    if not gemini_key_present():
        notes = list(data.get("notes") or [])
        notes.append("제미나이 열쇠가 없어 촬영 추천을 건너뛰었습니다.")
        data["notes"] = notes
        save_project_json(project_dir, data)
        return data

    try:
        advice = _ask_flash(project_dir, photos)
    except Exception as exc:
        notes = list(data.get("notes") or [])
        notes.append(f"촬영 추천을 받지 못했습니다: {exc}")
        data["notes"] = notes
        save_project_json(project_dir, data)
        return data

    advice_photos = [item for item in list(advice.get("photos") or []) if isinstance(item, dict)]
    by_photo = {str(item.get("photo") or ""): item for item in advice_photos}
    photo_by_pre = {
        str(photo.get("preprocessed_name") or photo.get("raw_name") or ""): photo for photo in photos
    }
    next_cards = []
    ai_used = 0
    source_cards = cards or [{"photo": photo.get("preprocessed_name") or photo.get("raw_name")} for photo in photos]
    for index, card in enumerate(source_cards):
        name = str(card.get("photo") or "")
        photo = photo_by_pre.get(name) or {}
        rec = by_photo.get(name) or by_photo.get(str(photo.get("raw_name") or "")) or {}
        if not rec and index < len(advice_photos):
            rec = advice_photos[index]
        camera = normalize_camera(rec.get("camera") or card.get("camera") or "dolly_in")
        if camera not in CAMERA_MOVES:
            camera = "dolly_in"
        mode = _safe_mode(rec.get("mode") or card.get("mode") or "2d")
        if mode == "ai":
            if ai_used >= MAX_AI_CUTS:
                mode = "25d"
            else:
                ai_used += 1
        next_cards.append(
            {
                **card,
                "photo": name,
                "camera": camera,
                "camera_family": camera_family(camera),
                "mode": mode,
                "intensity": card.get("intensity") or "보통",
                "duration": card.get("duration") or 3.0,
                "handheld": bool(card.get("handheld")),
            }
        )

    intro = str(advice.get("intro_title") or story.get("intro_title") or data.get("name") or "").strip()
    outro = str(advice.get("outro_text") or story.get("outro_text") or "함께해 주셔서 고맙습니다").strip()
    from server.storyboard import save_storyboard

    saved = save_storyboard(
        project_dir,
        {
            "preset": story.get("preset") or "따뜻한 필름",
            "aspect": story.get("aspect") or "16:9",
            "cards": next_cards,
            "intro_title": intro[:40],
            "outro_text": outro[:60],
            "budget_krw": story.get("budget_krw"),
            "cinematic_auto": False,
            "lock_durations": True,
        },
    )
    saved_story = dict(saved.get("storyboard") or {})
    saved_story["director"] = {
        "model": FLASH_MODEL,
        "ai_count": ai_used,
        "note": "핵심 컷만 AI 생성을 추천했습니다.",
    }
    saved["storyboard"] = saved_story
    save_project_json(project_dir, saved)
    return saved


def _ask_flash(project_dir: Path, photos: list[dict[str, Any]]) -> dict[str, Any]:
    """전처리 사진을 Flash 모델에 보내 추천 JSON을 받습니다."""
    from google import genai
    from google.genai import types

    from modules.config import ENV_NAME
    import os

    client = genai.Client(api_key=os.environ[ENV_NAME])
    parts: list[Any] = [
        (
            "사진마다 촬영 기법 하나와 방식 하나를 고르세요. "
            "촬영 기법은 dolly_in, dolly_out, truck_left, truck_right, pan, tilt, arc, crane_up, crane_down 중 하나입니다. "
            "방식은 2d, 25d, ai 중 하나입니다. AI는 가장 중요한 컷만 최대 2장입니다. "
            "짧은 한국어 도입 제목과 마무리 문구도 지으세요. "
            "JSON만 답하세요. 형식: "
            '{"photos":[{"photo":"파일이름","camera":"pan","mode":"2d"}],'
            '"intro_title":"제목","outro_text":"문구"}'
        )
    ]
    for photo in photos:
        path = _photo_path(project_dir, photo)
        name = str(photo.get("preprocessed_name") or photo.get("raw_name") or "")
        if path is None:
            continue
        parts.append(f"사진 파일 이름: {name}")
        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type=mime))
    response = client.models.generate_content(model=FLASH_MODEL, contents=parts)
    return _parse_json(getattr(response, "text", "") or "")
