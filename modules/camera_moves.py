"""
시네마틱 촬영 기법 6종과 자동 고르기.

기법:
- 돌리 인/아웃: 앞쪽은 크게, 뒤쪽은 작게 확대 비율을 나눕니다.
- 트럭 좌/우: 화면을 옆으로 밉니다.
- 팬: 가로 풍경을 옆으로 훑습니다.
- 틸트: 세로 인물·건축을 위아래로 훑습니다.
- 얕은 아크: 피사체를 중심으로 살짝 원을 그립니다.
- 크레인 업/다운: 화면을 위아래로 들어 올립니다.

움직임은 시작과 끝이 느린 ease-in-out 입니다.
간편 모드는 사진의 가로세로와 피사체 위치를 보고 6종을 번갈아 씁니다.
"""

from __future__ import annotations

from typing import Any

CAMERA_FAMILIES = ("dolly", "truck", "pan", "tilt", "arc", "crane")
CAMERA_MOVES = (
    "dolly_in",
    "dolly_out",
    "truck_left",
    "truck_right",
    "pan",
    "tilt",
    "arc",
    "crane_up",
    "crane_down",
)
# 예전 줌·켄 번즈 이름은 새 기법으로 바꿉니다.
LEGACY_MAP = {
    "zoom_in": "dolly_in",
    "zoom_out": "dolly_out",
    "ken_left": "truck_left",
    "ken_right": "truck_right",
}
FAMILY_LABELS = {
    "dolly": "돌리 인/아웃",
    "truck": "트럭 좌/우",
    "pan": "팬",
    "tilt": "틸트",
    "arc": "얕은 아크",
    "crane": "크레인 업/다운",
}
MOVE_LABELS = {
    "dolly_in": "돌리 인",
    "dolly_out": "돌리 아웃",
    "truck_left": "트럭 왼쪽",
    "truck_right": "트럭 오른쪽",
    "pan": "팬",
    "tilt": "틸트",
    "arc": "얕은 아크",
    "crane_up": "크레인 업",
    "crane_down": "크레인 다운",
}


def normalize_camera(value: str | None) -> str:
    """카드에 적힌 촬영 기법 이름을 허용된 값으로 맞춥니다."""
    text = str(value or "").strip()
    text = LEGACY_MAP.get(text, text)
    if text in CAMERA_MOVES:
        return text
    if text in CAMERA_FAMILIES:
        return default_move_for_family(text, 0.5, 0.5, True)
    return "dolly_in"


def camera_family(move: str) -> str:
    """세부 기법에서 6종 중 하나를 꺼냅니다."""
    name = normalize_camera(move)
    if name.startswith("dolly"):
        return "dolly"
    if name.startswith("truck"):
        return "truck"
    if name.startswith("crane"):
        return "crane"
    if name in {"pan", "tilt", "arc"}:
        return name
    return "dolly"


def default_move_for_family(family: str, focus_x: float, focus_y: float, landscape: bool) -> str:
    """6종 이름만 있을 때 피사체 위치로 방향을 정합니다."""
    if family == "dolly":
        return "dolly_in"
    if family == "truck":
        return "truck_right" if focus_x <= 0.5 else "truck_left"
    if family == "pan":
        return "pan"
    if family == "tilt":
        return "tilt"
    if family == "arc":
        return "arc"
    if family == "crane":
        return "crane_up" if focus_y >= 0.45 else "crane_down"
    return "pan" if landscape else "tilt"


def pick_auto_camera(
    index: int,
    width: int,
    height: int,
    focus_x: float,
    focus_y: float,
    has_face: bool = False,
) -> str:
    """
    가로세로와 피사체 위치를 보고 6종을 번갈아 고릅니다.
    가로 풍경은 팬을, 세로 인물·건축은 틸트를 먼저 씁니다.
    """
    landscape = int(width or 0) >= int(height or 0)
    portrait = int(height or 0) > int(width or 0)
    fx = max(0.0, min(1.0, float(focus_x)))
    fy = max(0.0, min(1.0, float(focus_y)))

    if landscape:
        order = ["pan", "dolly", "truck", "arc", "crane", "tilt"]
    elif portrait and has_face:
        order = ["tilt", "dolly", "crane", "arc", "truck", "pan"]
    elif portrait:
        order = ["tilt", "crane", "dolly", "arc", "pan", "truck"]
    else:
        order = ["dolly", "pan", "tilt", "truck", "arc", "crane"]

    family = order[int(index) % len(order)]
    if family == "dolly":
        return "dolly_in" if int(index) % 2 == 0 else "dolly_out"
    if family == "truck":
        return "truck_right" if fx <= 0.5 else "truck_left"
    if family == "crane":
        return "crane_up" if fy >= 0.5 else "crane_down"
    if family == "pan":
        return "pan"
    if family == "tilt":
        return "tilt"
    return "arc"


def pan_direction(focus_x: float) -> float:
    """피사체가 왼쪽에 있으면 오른쪽으로, 오른쪽에 있으면 왼쪽으로 훑습니다."""
    return 1.0 if float(focus_x) <= 0.5 else -1.0


def tilt_direction(focus_y: float) -> float:
    """피사체가 위쪽에 있으면 아래로, 아래쪽에 있으면 위로 훑습니다."""
    return 1.0 if float(focus_y) <= 0.5 else -1.0


def motion_state(
    move: str,
    eased: float,
    intensity: str | None = None,
    focus_x: float = 0.5,
    focus_y: float = 0.5,
    handheld: bool = False,
    frame_index: int = 0,
) -> dict[str, float]:
    """
    촬영 기법과 진행도(0~1)로 화면 자르기에 쓸 값을 만듭니다.
    zoom 이 클수록 더 가까이 보입니다.
    pan_x / pan_y 는 원본 가로·세로에 대한 비율입니다.
    fg_zoom / bg_zoom 은 2.5D 돌리에서 앞뒤 확대 비율입니다.
    """
    from modules.motion_2d import intensity_scale

    scale = intensity_scale(intensity)
    t = max(0.0, min(1.0, float(eased)))
    name = normalize_camera(move)
    zoom = 1.08
    pan_x = 0.0
    pan_y = 0.0
    fg_zoom = 1.0
    bg_zoom = 1.0
    fg_dx = 0.0
    fg_dy = 0.0
    bg_dx = 0.0
    bg_dy = 0.0

    if name == "dolly_in":
        zoom = 1.00 + 0.12 * scale * t
        fg_zoom = 1.00 + 0.10 * scale * t
        bg_zoom = 1.00 + 0.04 * scale * t
    elif name == "dolly_out":
        zoom = 1.00 + 0.12 * scale - 0.12 * scale * t
        fg_zoom = 1.00 + 0.10 * scale - 0.10 * scale * t
        bg_zoom = 1.00 + 0.04 * scale - 0.04 * scale * t
    elif name == "truck_left":
        zoom = 1.00 + 0.10 * scale
        pan_x = (0.05 - 0.10 * t) * scale
        fg_dx = (0.5 - t) * 10.0 * scale
        bg_dx = (0.5 - t) * 4.0 * scale
    elif name == "truck_right":
        zoom = 1.00 + 0.10 * scale
        pan_x = (-0.05 + 0.10 * t) * scale
        fg_dx = (t - 0.5) * 10.0 * scale
        bg_dx = (t - 0.5) * 4.0 * scale
    elif name == "pan":
        zoom = 1.00 + 0.08 * scale
        direction = pan_direction(focus_x)
        pan_x = direction * (-0.06 + 0.12 * t) * scale
        fg_dx = direction * (t - 0.5) * 12.0 * scale
        bg_dx = direction * (t - 0.5) * 4.5 * scale
    elif name == "tilt":
        zoom = 1.00 + 0.08 * scale
        direction = tilt_direction(focus_y)
        pan_y = direction * (-0.06 + 0.12 * t) * scale
        fg_dy = direction * (t - 0.5) * 12.0 * scale
        bg_dy = direction * (t - 0.5) * 4.5 * scale
    elif name == "arc":
        import math

        zoom = 1.00 + 0.09 * scale
        angle = (-0.55 + 1.10 * t) * scale
        pan_x = 0.045 * scale * math.sin(angle)
        pan_y = 0.028 * scale * (1.0 - math.cos(angle))
        fg_dx = 8.0 * scale * math.sin(angle)
        fg_dy = 4.0 * scale * (1.0 - math.cos(angle))
        bg_dx = 3.0 * scale * math.sin(angle)
        bg_dy = 1.5 * scale * (1.0 - math.cos(angle))
    elif name == "crane_up":
        zoom = 1.00 + 0.09 * scale
        pan_y = (0.05 - 0.10 * t) * scale
        fg_dy = (0.5 - t) * 10.0 * scale
        bg_dy = (0.5 - t) * 3.5 * scale
        zoom += 0.02 * scale * t
    elif name == "crane_down":
        zoom = 1.00 + 0.11 * scale
        pan_y = (-0.05 + 0.10 * t) * scale
        fg_dy = (t - 0.5) * 10.0 * scale
        bg_dy = (t - 0.5) * 3.5 * scale
        zoom -= 0.02 * scale * t

    if handheld:
        import math

        # 아주 작은 손떨림. 같은 장면이면 같은 흔들림이 나오게 장면 번호만 씁니다.
        shake = 0.35 * scale
        pan_x += shake * 0.006 * math.sin(frame_index * 0.73)
        pan_y += shake * 0.005 * math.cos(frame_index * 0.91)
        fg_dx += shake * 0.8 * math.sin(frame_index * 0.73)
        fg_dy += shake * 0.6 * math.cos(frame_index * 0.91)

    return {
        "zoom": float(zoom),
        "pan_x": float(pan_x),
        "pan_y": float(pan_y),
        "fg_zoom": float(fg_zoom),
        "bg_zoom": float(bg_zoom),
        "fg_dx": float(fg_dx),
        "fg_dy": float(fg_dy),
        "bg_dx": float(bg_dx),
        "bg_dy": float(bg_dy),
        "camera": name,
    }


def apply_card_durations(data: dict[str, Any]) -> dict[str, Any]:
    """세부 모드에서 재생 길이를 잠근 경우에만 컷 시간표를 그 값으로 다시 맞춥니다."""
    story = data.get("storyboard") or {}
    if not story.get("lock_durations"):
        return data
    cards = list(story.get("cards") or [])
    audio = dict(data.get("audio") or {})
    cuts = list(audio.get("cuts") or [])
    if not cards or not cuts:
        return data
    by_photo = {str(card.get("photo") or ""): card for card in cards}
    changed = False
    start = 0.0
    next_cuts: list[dict[str, Any]] = []
    for cut in cuts:
        card = by_photo.get(str(cut.get("photo") or "")) or {}
        duration = cut.get("duration")
        if card.get("duration") not in (None, ""):
            try:
                duration = float(card.get("duration"))
                changed = True
            except (TypeError, ValueError):
                duration = cut.get("duration")
        duration = max(0.8, min(12.0, float(duration or 3.0)))
        end = start + duration
        item = dict(cut)
        item["start"] = round(start, 3)
        item["end"] = round(end, 3)
        item["duration"] = round(duration, 3)
        next_cuts.append(item)
        start = end
    if not changed:
        return data
    audio["cuts"] = next_cuts
    audio["duration_sec"] = round(start, 3)
    data["audio"] = audio
    return data
