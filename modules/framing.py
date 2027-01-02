"""
제미나이가 사진마다 남길 구도와 확대 한도를 정합니다.

남길 구도는 유지합니다. 확대 한도가 1.0에 묶여 움직임이 사라지지 않게 합니다.
4배까지 키워 구도를 없애지는 않습니다.
열쇠 값은 기록하지 않습니다.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable

from modules.config import ENV_NAME, gemini_key_present, load_gemini_key
from server.project_store import load_project_json, save_project_json

FLASH_MODEL = "gemini-3.5-flash-lite"
_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{8,}")
_QUERY_KEY_RE = re.compile(r"([?&]key=)[^&\s]+", re.I)


def public_framing_note(text: str) -> str:
    """화면과 기록에 남길 구도 안내. 열쇠 값은 넣지 않습니다."""
    raw = str(text or "")
    lower = raw.lower()
    if "429" in raw or "resource_exhausted" in lower or ("quota" in lower and "exceed" in lower):
        return "구도 판단 한도 초과"
    if "no module named 'google'" in lower or 'no module named "google"' in lower:
        return "제미나이 연결 모듈이 없어 구도 판단을 건너뛰었습니다."
    cleaned = _KEY_RE.sub("", raw)
    cleaned = _QUERY_KEY_RE.sub(r"\1", cleaned)
    if "{" in cleaned or "http" in lower or "permission_denied" in lower or "403" in cleaned:
        return "구도 판단을 받지 못했습니다."
    return cleaned or "구도 판단을 받지 못했습니다."


def fallback_framing(reason: str) -> dict[str, Any]:
    """판단이 없을 때 씁니다. 확대를 키우지 않고 화면만 채웁니다."""
    return {
        "ok": False,
        "keep_x": 0.0,
        "keep_y": 0.0,
        "keep_w": 1.0,
        "keep_h": 1.0,
        "max_zoom": 1.55,
        "focus_x": 0.5,
        "focus_y": 0.5,
        "focus_from_model": False,
        "reason": public_framing_note(reason),
        "model": "",
    }


def normalize_framing(raw: dict[str, Any] | None, reason: str = "") -> dict[str, Any]:
    """제미나이 답을 0~1 구도와 확대 한도로 맞춥니다. 이상하면 최소 자르기로 되돌립니다."""
    if not isinstance(raw, dict):
        return fallback_framing(reason or "구도 답을 읽지 못했습니다.")
    try:
        keep_x = float(raw.get("keep_x"))
        keep_y = float(raw.get("keep_y"))
        keep_w = float(raw.get("keep_w"))
        keep_h = float(raw.get("keep_h"))
        max_zoom = float(raw.get("max_zoom"))
    except (TypeError, ValueError):
        return fallback_framing(reason or "구도 숫자가 없습니다.")
    if keep_w < 0.2 or keep_h < 0.2:
        return fallback_framing("남길 구도가 너무 작습니다.")
    keep_x = min(max(keep_x, 0.0), 0.95)
    keep_y = min(max(keep_y, 0.0), 0.95)
    keep_w = min(max(keep_w, 0.2), 1.0 - keep_x)
    keep_h = min(max(keep_h, 0.2), 1.0 - keep_y)
    # 구도를 해치지 않는 한도만 받습니다. 4배 같은 큰 값은 받지 않습니다.
    max_zoom = min(max(max_zoom, 1.0), 1.55)
    focus_x = keep_x + keep_w / 2.0
    focus_y = keep_y + keep_h / 2.0
    focus_from_model = False
    try:
        if raw.get("focus_x") is not None and raw.get("focus_y") is not None:
            focus_x = min(max(float(raw.get("focus_x")), 0.0), 1.0)
            focus_y = min(max(float(raw.get("focus_y")), 0.0), 1.0)
            focus_from_model = True
    except (TypeError, ValueError):
        focus_from_model = False
    return {
        "ok": True,
        "keep_x": round(keep_x, 4),
        "keep_y": round(keep_y, 4),
        "keep_w": round(keep_w, 4),
        "keep_h": round(keep_h, 4),
        "max_zoom": round(max_zoom, 4),
        "focus_x": round(focus_x, 4),
        "focus_y": round(focus_y, 4),
        "focus_from_model": focus_from_model,
        "reason": "",
        "model": FLASH_MODEL,
    }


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


def _ask_photo(path: Path) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ[ENV_NAME])
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    prompt = (
        "이 사진을 보고, 영상 컷에 남겨야 할 원래 구도를 정하세요. "
        "주요 장면, 사람, 장소가 잘려 나가면 안 됩니다. "
        "keep_x, keep_y, keep_w, keep_h 는 사진 왼쪽 위를 0, 오른쪽 아래를 1로 본 남길 영역입니다. "
        "사람이나 주요 피사체가 있으면 얼굴, 손, 몸이 그 영역 안에 들어가야 합니다. "
        "사진 전체를 남기라고 적으면 가로 화면으로 자를 때 얼굴이나 손이 빠질 수 있습니다. "
        "주요 장면이 들어가는 영역을 고르세요. "
        "focus_x, focus_y 는 그 주요 장면의 중심입니다. "
        "max_zoom 은 그 구도를 해치지 않는 확대 한도입니다. "
        "화면을 채운 상태를 1.0으로 봅니다. 카메라가 움직이려면 조금 다가가야 합니다. "
        "주요 장면이 남는 한 확대 한도는 보통 1.18에서 1.35 사이입니다. 1.0으로 묶지 마세요. "
        "얼굴이 가장자리에 있어도 4배처럼 크게 확대하지 마세요. "
        "JSON만 답하세요. 형식: "
        '{"keep_x":0.08,"keep_y":0.04,"keep_w":0.84,"keep_h":0.86,"focus_x":0.48,"focus_y":0.32,"max_zoom":1.12}'
    )
    response = client.models.generate_content(
        model=FLASH_MODEL,
        contents=[prompt, types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)],
    )
    return _parse_json(getattr(response, "text", "") or "")


def judge_project_framing(
    project_dir: Path,
    progress: Callable[[int, int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """사진마다 구도를 판단해 project.json 에 적습니다. 실패한 사진은 최소 자르기로 둡니다."""
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    photos = list(data.get("photos") or [])
    if not photos:
        return data

    load_gemini_key()
    ready = gemini_key_present()
    if ready:
        try:
            import google.genai  # noqa: F401
        except ImportError:
            from scripts.ensure_gemini_module import main as ensure_gemini_module

            ensure_gemini_module()
            try:
                import google.genai  # noqa: F401
            except ImportError:
                ready = False

    notes = [note for note in list(data.get("notes") or []) if "구도" not in str(note)]
    failed = 0
    total = len(photos)
    for index, photo in enumerate(photos, start=1):
        if cancelled and cancelled():
            raise RuntimeError("cancelled")
        if progress:
            progress(index - 1, total, f"{total}장 중 {index}번째 사진의 남길 구도를 살펴보는 중입니다")
        cached = photo.get("framing") if isinstance(photo.get("framing"), dict) else None
        if cached and "ok" in cached:
            continue
        path = _photo_path(project_dir, photo)
        if not ready or path is None:
            photo["framing"] = fallback_framing(
                "제미나이 열쇠가 없어 구도 판단을 건너뛰었습니다." if not ready else "사진 파일이 없습니다."
            )
            failed += 1
            continue
        try:
            photo["framing"] = _with_subject_focus(normalize_framing(_ask_photo(path)), photo)
            if not photo["framing"].get("ok"):
                failed += 1
        except Exception as exc:
            photo["framing"] = fallback_framing(public_framing_note(str(exc)))
            failed += 1

    if failed:
        notes.append(
            f"사진 {failed}장은 구도 판단을 받지 못해, 확대를 키우지 않고 화면을 채우는 최소 자르기만 했습니다."
        )
    else:
        notes.append("사진마다 남길 구도와 확대 한도를 정했습니다.")
    data["photos"] = photos
    data["notes"] = notes
    save_project_json(project_dir, data)
    if progress:
        progress(total, total, "사진마다 남길 구도를 정했습니다")
    return data


def _with_subject_focus(framed: dict[str, Any], photo: dict[str, Any]) -> dict[str, Any]:
    """화면을 채울 때 주요 피사체가 빠지지 않도록 초점을 맞춥니다."""
    nearly_full = float(framed.get("keep_w") or 0) >= 0.95 and float(framed.get("keep_h") or 0) >= 0.95
    if framed.get("ok") and framed.get("focus_from_model") and not nearly_full:
        return framed
    try:
        focus_x = float(photo.get("focus_x"))
        focus_y = float(photo.get("focus_y"))
    except (TypeError, ValueError):
        return framed
    framed = dict(framed)
    framed["focus_x"] = round(min(max(focus_x, 0.0), 1.0), 4)
    framed["focus_y"] = round(min(max(focus_y, 0.0), 1.0), 4)
    return framed


def framing_of(photo: dict[str, Any] | None) -> dict[str, Any]:
    raw = (photo or {}).get("framing")
    if isinstance(raw, dict) and raw.get("max_zoom") is not None:
        if raw.get("ok"):
            return _with_subject_focus(normalize_framing(raw), photo or {})
        return _with_subject_focus(fallback_framing(str(raw.get("reason") or "구도 판단 없음")), photo or {})
    return _with_subject_focus(fallback_framing("구도 판단 없음"), photo or {})


def _cover_scale(src_w: int, src_h: int, dst_w: int, dst_h: int) -> float:
    return max(dst_w / float(src_w), dst_h / float(src_h))


def _window(
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
    pan_y: float,
) -> tuple[float, float, float, float]:
    scale = _cover_scale(src_w, src_h, dst_w, dst_h) * max(1.0, float(zoom))
    half_w = (dst_w / scale) / 2.0
    half_h = (dst_h / scale) / 2.0
    cx = float(focus_x) * src_w + float(pan_x) * dst_w / scale
    cy = float(focus_y) * src_h + float(pan_y) * dst_h / scale
    cx = min(max(cx, half_w), src_w - half_w)
    cy = min(max(cy, half_h), src_h - half_h)
    return cx - half_w, cy - half_h, cx + half_w, cy + half_h


def _keep_visible(window: tuple[float, float, float, float], framing: dict[str, Any], src_w: int, src_h: int) -> bool:
    """주요 장면의 중심이 화면에 남으면 됩니다. 화면 비율 때문에 구도 일부가 빠지는 것과, 카메라 이동을 구분합니다."""
    left, top, right, bottom = window
    keep_left = float(framing["keep_x"]) * src_w
    keep_top = float(framing["keep_y"]) * src_h
    keep_right = (float(framing["keep_x"]) + float(framing["keep_w"])) * src_w
    keep_bottom = (float(framing["keep_y"]) + float(framing["keep_h"])) * src_h
    focus_x = float(framing.get("focus_x") or 0.5) * src_w
    focus_y = float(framing.get("focus_y") or 0.5) * src_h
    if not (left - 1 <= focus_x <= right + 1 and top - 1 <= focus_y <= bottom + 1):
        return False
    overlap_w = min(right, keep_right) - max(left, keep_left)
    overlap_h = min(bottom, keep_bottom) - max(top, keep_top)
    return overlap_w > 0 and overlap_h > 0


def fit_zoom_for_keep(framing: dict[str, Any], src_w: int, src_h: int, dst_w: int, dst_h: int) -> float:
    """남길 구도가 화면에 들어가는 가장 큰 확대. 최소 자르기보다 작아지지는 않습니다."""
    if not framing.get("ok"):
        return 1.0
    cover = _cover_scale(src_w, src_h, dst_w, dst_h)
    keep_w = max(1.0, float(framing["keep_w"]) * src_w)
    keep_h = max(1.0, float(framing["keep_h"]) * src_h)
    # 창 크기 = 화면 / (cover * zoom). 구도가 창보다 작거나 같아야 합니다.
    zoom_w = dst_w / (cover * keep_w)
    zoom_h = dst_h / (cover * keep_h)
    fit = min(zoom_w, zoom_h)
    return max(1.0, fit)


def allowed_max_zoom(framing: dict[str, Any], src_w: int, src_h: int, dst_w: int, dst_h: int) -> float:
    """구도는 지키되, 움직임이 사라질 만큼 한도를 1.0에 묶지 않습니다. 4배까지는 올리지 않습니다."""
    from modules.camera_moves import MIN_ZOOM, MOTION_ZOOM_CAP

    # 구도 판단이 있어도 돌리 18%·글라이드 10%가 보이게 1.55배까지는 허용합니다.
    # 4배까지 올려 구도를 없애지는 않습니다.
    _ = (framing, src_w, src_h, dst_w, dst_h, MIN_ZOOM)
    return MOTION_ZOOM_CAP


def constrain_pose(
    pose: dict[str, float],
    framing: dict[str, Any],
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
) -> dict[str, float]:
    """확대와 이동을 구도 판단 안으로 줄입니다. 움직임이 사라질 만큼 확대를 1.0에 묶지 않습니다."""
    from modules.camera_moves import MOTION_ZOOM_CAP

    focus_x = float(framing.get("focus_x") or 0.5)
    focus_y = float(framing.get("focus_y") or 0.5)
    max_zoom = allowed_max_zoom(framing, src_w, src_h, dst_w, dst_h)
    zoom = min(max(1.0, float(pose.get("zoom") or 1.0)), max_zoom, MOTION_ZOOM_CAP)
    pan_x = float(pose.get("pan_x") or 0.0)
    pan_y = float(pose.get("pan_y") or 0.0)
    angle = float(pose.get("angle") or 0.0)
    tilt = float(pose.get("tilt") or 0.0)

    def visible(current_zoom: float, current_pan_x: float, current_pan_y: float) -> bool:
        window = _window(src_w, src_h, dst_w, dst_h, focus_x, focus_y, current_zoom, current_pan_x, current_pan_y)
        if not framing.get("ok"):
            return True
        return _keep_visible(window, framing, src_w, src_h)

    if not visible(zoom, pan_x, pan_y):
        # 구도가 잘리면 확대를 조금씩 올려, 요청한 이동량이 보이게 합니다.
        trial = zoom
        while trial + 0.02 <= max_zoom and not visible(trial, pan_x, pan_y):
            trial = min(max_zoom, trial + 0.02)
        if visible(trial, pan_x, pan_y):
            zoom = trial
        else:
            pan_x *= 0.7
            pan_y *= 0.7
            # 이동을 줄이기 전에 확대를 한 번 더 올려, 출력 화면 이동량이 남게 합니다.
            trial = zoom
            while trial + 0.02 <= max_zoom and not visible(trial, pan_x, pan_y):
                trial = min(max_zoom, trial + 0.02)
            if visible(trial, pan_x, pan_y):
                zoom = trial
            elif not visible(zoom, pan_x, pan_y):
                pan_x *= 0.5
                pan_y *= 0.5
    return {
        "zoom": float(zoom),
        "pan_x": float(pan_x),
        "pan_y": float(pan_y),
        "angle": float(angle),
        "tilt": float(tilt),
        "focus_x": focus_x,
        "focus_y": focus_y,
        "max_zoom": float(max_zoom),
    }


def _focus_keeping_keep(
    framing: dict[str, Any],
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
) -> tuple[float, float]:
    """남길 구도가 화면 창에 들어가면, 그 구도가 잘리지 않게 창을 옮깁니다."""
    if not framing.get("ok"):
        return focus_x, focus_y
    scale = _cover_scale(src_w, src_h, dst_w, dst_h) * max(1.0, float(zoom))
    half_w = (dst_w / scale) / 2.0
    half_h = (dst_h / scale) / 2.0
    keep_left = float(framing["keep_x"]) * src_w
    keep_top = float(framing["keep_y"]) * src_h
    keep_right = (float(framing["keep_x"]) + float(framing["keep_w"])) * src_w
    keep_bottom = (float(framing["keep_y"]) + float(framing["keep_h"])) * src_h
    cx = float(focus_x) * src_w
    cy = float(focus_y) * src_h
    if keep_right - keep_left <= half_w * 2.0 + 1:
        low = keep_right - half_w
        high = keep_left + half_w
        if low <= high:
            cx = min(max(cx, low), high)
    if keep_bottom - keep_top <= half_h * 2.0 + 1:
        low = keep_bottom - half_h
        high = keep_top + half_h
        if low <= high:
            cy = min(max(cy, low), high)
    cx = min(max(cx, half_w), src_w - half_w)
    cy = min(max(cy, half_h), src_h - half_h)
    return cx / float(src_w), cy / float(src_h)
