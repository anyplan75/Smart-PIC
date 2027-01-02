"""
전처리 사진을 보고 촬영 기법과 방식을 추천합니다.

빠른 Flash 모델만 씁니다. 유료 영상 생성은 여기서 하지 않습니다.
사진마다 촬영 기법 1가지와 짧은 도입 제목을
project.json 에 기록합니다. 추천 방식은 새 2D 움직임으로 맞춥니다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from modules.camera_moves import CAMERA_MOVES, camera_family, normalize_camera
from modules.config import gemini_key_present, load_gemini_key
from server.project_store import load_project_json, save_project_json

FLASH_MODEL = "gemini-3.5-flash-lite"
MAX_AI_CUTS = 2
_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{8,}")
_QUERY_KEY_RE = re.compile(r"([?&]key=)[^&\s]+", re.I)


def public_recommend_note(text: str) -> str:
    """화면에 보여 줄 추천 안내. 한도 초과는 짧게 적고, 열쇠 값은 넣지 않습니다."""
    raw = str(text or "")
    lower = raw.lower()
    if "429" in raw or "resource_exhausted" in lower or ("quota" in lower and "exceed" in lower):
        return "촬영 추천 한도 초과"
    if "한도 초과" in raw and "추천" in raw:
        return "촬영 추천 한도 초과"
    if "no module named 'google'" in lower or "no module named \"google\"" in lower:
        return "제미나이 연결 모듈이 없어 촬영 추천을 건너뛰었습니다."
    if "열쇠가 없어" in raw or "연결 모듈이 없어" in raw:
        return _KEY_RE.sub("", _QUERY_KEY_RE.sub(r"\1", raw))
    if "촬영 추천을 받지 못했습니다" in raw or "촬영 추천을 건너뛰었습니다" in raw:
        if "{" in raw or "permission_denied" in lower or "403" in raw or "http" in lower:
            return "촬영 추천을 받지 못했습니다."
    cleaned = _KEY_RE.sub("", raw)
    cleaned = _QUERY_KEY_RE.sub(r"\1", cleaned)
    return cleaned


def public_recommend_error(exc: BaseException) -> str:
    return public_recommend_note(str(exc))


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
        import google.genai  # noqa: F401
    except ImportError:
        from scripts.ensure_gemini_module import main as ensure_gemini_module

        ensure_gemini_module()
        try:
            import google.genai  # noqa: F401
        except ImportError:
            notes = list(data.get("notes") or [])
            notes.append("제미나이 연결 모듈이 없어 촬영 추천을 건너뛰었습니다. 앱을 다시 열면 모듈을 설치합니다.")
            data["notes"] = notes
            save_project_json(project_dir, data)
            return data

    try:
        advice = _ask_flash(project_dir, photos)
    except Exception as exc:
        notes = list(data.get("notes") or [])
        notes.append(public_recommend_error(exc))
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
            ai_used += 1
            if ai_used > MAX_AI_CUTS:
                mode = "25d"
        next_cards.append(
            {
                **card,
                "photo": name,
                "camera": camera,
                "camera_family": camera_family(camera),
                "mode": mode,
                "recommended_camera": camera,
                "recommended_mode": mode,
                "intensity": card.get("intensity") or "보통",
                "speed": card.get("speed") or "보통",
                "motion_style": card.get("motion_style") or "연속 흐름",
                "duration": card.get("duration") or 3.0,
                "handheld": bool(card.get("handheld")) or camera == "handheld",
            }
        )

    intro = str(advice.get("intro_title") or story.get("intro_title") or data.get("name") or "").strip()
    # 마무리 문구는 모델이 채워도 기본 화면은 비워 두고, 사용자가 고칠 수 있게 추천만 남깁니다.
    scenario = advice.get("scenario") if isinstance(advice.get("scenario"), dict) else story.get("scenario")
    from server.storyboard import save_storyboard

    saved = save_storyboard(
        project_dir,
        {
            "preset": story.get("preset") or "따뜻한 필름",
            "aspect": story.get("aspect") or "16:9",
            "cards": next_cards,
            "intro_title": intro[:40],
            "outro_text": str(story.get("outro_text") or ""),
            "scenario": scenario,
            "budget_krw": story.get("budget_krw"),
            "cinematic_auto": False,
            "lock_durations": True,
            "package": story.get("package") or "시네마틱 글라이드",
        },
    )
    saved_story = dict(saved.get("storyboard") or {})
    saved_story["director"] = {
        "model": FLASH_MODEL,
        "ai_count": min(ai_used, MAX_AI_CUTS),
        "note": "핵심 컷만 AI 생성을 추천했습니다.",
        "outro_suggestion": str(advice.get("outro_text") or "").strip()[:40],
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
            "사진을 보고 기승전결 시나리오를 짜세요. "
            "사진마다 촬영 기법 하나와 방식 하나를 고르세요. "
            "촬영 기법은 dolly_in, dolly_out, truck_left, truck_right, pan, tilt, glide, rotate_zoom, perspective, impact_zoom 중 하나입니다. "
            "방식은 2d, 25d, ai 중 하나입니다. AI는 핵심 컷만 고르세요. "
            "짧은 한국어 도입 제목과 구간 자막을 지으세요. 마무리 문구는 추천만 하고 비워 두어도 됩니다. "
            "JSON만 답하세요. 형식: "
            '{"photos":[{"photo":"파일이름","camera":"pan","mode":"2d"}],'
            '"intro_title":"제목",'
            '"outro_text":"",'
            '"scenario":{"sections":['
            '{"id":"intro","mood":"분위기","pace":"느림","caption":"자막"},'
            '{"id":"develop","mood":"분위기","pace":"보통","caption":"자막"},'
            '{"id":"climax","mood":"분위기","pace":"빠름","caption":"자막"},'
            '{"id":"outro","mood":"분위기","pace":"느림","caption":"자막"}]}}'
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
