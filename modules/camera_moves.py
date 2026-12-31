"""
시네마틱 촬영 기법과 간편 모드 패키지.

새 2D 기법:
- 돌리 인/아웃: 천천히 다가가거나 멀어집니다.
- 트럭 좌/우: 화면을 옆으로 밉니다.
- 팬/틸트: 가로 또는 세로로 훑습니다.
- 대각선 글라이드: 천천히 확대하며 대각선으로 움직입니다.
- 미세 회전 줌: 천천히 확대하며 3~4도 돌립니다.
- 3D 원근 기울기: 화면을 살짝 기울여 깊이감을 줍니다.
- 임팩트 줌: 처음 0.3초는 빠르게 다가간 뒤 천천히 이어집니다.
- 핸드헬드: 낮은 주파수의 작은 흔들림입니다. 다른 기법과 같이 켤 수 있습니다.

예전 이름(얕은 아크, 크레인)은 새 기법으로 바꿉니다.
2.5D 모듈이 아직 예전 계산을 쓰므로, 아래 motion_state는 그 경로를 위해 남겨 둡니다.
맥 촬영 컷의 기본 움직임은 새 2D 엔진입니다.
"""

from __future__ import annotations

import math
from typing import Any

# 화면에서 고르는 8기법. 돌리·트럭은 방향을 따로 고릅니다.
CAMERA_FAMILIES = (
    "dolly",
    "truck",
    "pan",
    "tilt",
    "glide",
    "rotate_zoom",
    "perspective",
    "impact_zoom",
    "handheld",
)
CAMERA_MOVES = (
    "dolly_in",
    "dolly_out",
    "truck_left",
    "truck_right",
    "pan",
    "tilt",
    "glide",
    "rotate_zoom",
    "perspective",
    "impact_zoom",
    "handheld",
)
# 예전 줌·켄 번즈·아크·크레인 이름은 새 기법으로 바꿉니다.
LEGACY_MAP = {
    "zoom_in": "dolly_in",
    "zoom_out": "dolly_out",
    "ken_left": "truck_left",
    "ken_right": "truck_right",
    "arc": "glide",
    "crane_up": "tilt",
    "crane_down": "tilt",
    "crane": "tilt",
}
FAMILY_LABELS = {
    "dolly": "돌리 인/아웃",
    "truck": "트럭 좌/우",
    "pan": "팬",
    "tilt": "틸트",
    "glide": "대각선 글라이드",
    "rotate_zoom": "미세 회전 줌",
    "perspective": "3D 원근 기울기",
    "impact_zoom": "임팩트 줌",
    "handheld": "핸드헬드",
}
MOVE_LABELS = {
    "dolly_in": "돌리 인",
    "dolly_out": "돌리 아웃",
    "truck_left": "트럭 왼쪽",
    "truck_right": "트럭 오른쪽",
    "pan": "팬",
    "tilt": "틸트",
    "glide": "대각선 글라이드",
    "rotate_zoom": "미세 회전 줌",
    "perspective": "3D 원근 기울기",
    "impact_zoom": "임팩트 줌",
    "handheld": "핸드헬드",
}

SPEEDS = ("느림", "보통", "빠름")
# 초당 화면 비율. 이 값에 컷 길이(초)를 곱해 전체 이동량을 만듭니다.
# 3초 보통 컷이면 0.045 * 3 = 13.5% 입니다.
SPEED_RATE = {
    "느림": 0.040,
    "보통": 0.045,
    "빠름": 0.050,
    "미세": 0.040,
    "subtle": 0.040,
    "low": 0.040,
}
MOTION_STYLES = ("연속 흐름", "부드러운 멈춤")
PACKAGES = (
    "시네마틱 글라이드",
    "다큐멘터리 브레스",
    "갤러리 클래식",
    "다이내믹 스토리",
)
PACKAGE_NOTES = {
    "시네마틱 글라이드": "보통 속도로 글라이드, 팬, 돌리를 사진마다 나눠 넣습니다.",
    "다큐멘터리 브레스": "느린 속도로 돌리와 팬을 잔잔하게 이어 갑니다.",
    "갤러리 클래식": "느린 속도로 돌리와 팬만 써서 전시처럼 보여 줍니다.",
    "다이내믹 스토리": "빠른 속도로 임팩트 줌과 트럭을 넣고, 일부 컷에 핸드헬드를 켭니다.",
}
PACKAGE_SPEED = {
    "시네마틱 글라이드": "보통",
    "다큐멘터리 브레스": "느림",
    "갤러리 클래식": "느림",
    "다이내믹 스토리": "빠름",
}
PACKAGE_MOVES = {
    "시네마틱 글라이드": ("glide", "pan", "dolly_in", "tilt", "truck_right", "perspective", "rotate_zoom", "dolly_out"),
    "다큐멘터리 브레스": ("dolly_in", "pan", "tilt", "dolly_out", "glide", "pan"),
    "갤러리 클래식": ("dolly_in", "pan", "dolly_out", "tilt"),
    "다이내믹 스토리": ("impact_zoom", "truck_left", "glide", "tilt", "truck_right", "impact_zoom"),
}
MIN_ZOOM = 1.25
ENGINE_ID = "2d-output-travel"
MOTION_ZOOM_CAP = 1.55
DOLLY_AMOUNT = {"느림": 0.12, "보통": 0.15, "빠름": 0.18}
PAN_AMOUNT = {"느림": 0.10, "보통": 0.125, "빠름": 0.15}


def normalize_speed(value: str | None) -> str:
    """속도 이름을 느림/보통/빠름으로 맞춥니다. 예전 미세는 느림입니다."""
    text = str(value or "").strip()
    if text in {"느림", "slow", "미세", "subtle", "low"}:
        return "느림"
    if text in {"빠름", "fast", "high"}:
        return "빠름"
    return "보통"


def speed_rate(value: str | None) -> float:
    """초당 화면 비율을 돌려줍니다."""
    return float(SPEED_RATE[normalize_speed(value)])


def clip_travel(speed: str | None, duration: float) -> float:
    """
    컷 전체 이동량입니다.
    초당 비율에 길이를 곱합니다. 3초를 한 번에 더하지 않습니다.
    """
    return speed_rate(speed) * max(0.8, float(duration))


def _span(duration: float, amount_at_3s: float) -> float:
    """3초 컷 기준 최소량을 컷 길이에 맞춰 늘리거나 줄입니다."""
    return float(amount_at_3s) * (max(0.8, float(duration)) / 3.0)


def normalize_motion_style(value: str | None) -> str:
    """움직임 방식을 연속 흐름 또는 부드러운 멈춤으로 맞춥니다."""
    text = str(value or "").strip()
    if text in {"부드러운 멈춤", "soft", "soft_stop", "ease"}:
        return "부드러운 멈춤"
    return "연속 흐름"


def normalize_package(value: str | None) -> str:
    """간편 패키지 이름을 허용된 값으로 맞춥니다."""
    text = str(value or "").strip()
    if text in PACKAGES:
        return text
    return "시네마틱 글라이드"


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
    """세부 기법에서 기법 묶음 이름을 꺼냅니다."""
    name = normalize_camera(move)
    if name.startswith("dolly"):
        return "dolly"
    if name.startswith("truck"):
        return "truck"
    if name in CAMERA_FAMILIES:
        return name
    return "dolly"


def default_move_for_family(family: str, focus_x: float, focus_y: float, landscape: bool) -> str:
    """묶음 이름만 있을 때 방향을 정합니다."""
    if family == "dolly":
        return "dolly_in"
    if family == "truck":
        return "truck_right" if focus_x <= 0.5 else "truck_left"
    if family == "pan":
        return "pan"
    if family == "tilt":
        return "tilt"
    if family in {"glide", "rotate_zoom", "perspective", "impact_zoom", "handheld"}:
        return family
    return "pan" if landscape else "tilt"


def package_move(package: str, index: int, handheld_slot: bool = False) -> tuple[str, bool]:
    """패키지와 사진 번호로 기법과 핸드헬드 여부를 고릅니다."""
    name = normalize_package(package)
    moves = PACKAGE_MOVES[name]
    camera = moves[int(index) % len(moves)]
    handheld = bool(handheld_slot) or (name == "다이내믹 스토리" and int(index) % 2 == 1)
    if camera == "handheld":
        handheld = True
        camera = "glide"
    return camera, handheld


def apply_package_to_cards(cards: list[dict[str, Any]], package: str) -> list[dict[str, Any]]:
    """간편 패키지를 모든 사진에 같은 속도와 나눈 기법으로 넣습니다."""
    name = normalize_package(package)
    speed = PACKAGE_SPEED[name]
    next_cards = []
    for index, card in enumerate(cards):
        camera, handheld = package_move(name, index)
        item = dict(card)
        item["camera"] = camera
        item["camera_family"] = camera_family(camera)
        item["speed"] = speed
        item["intensity"] = "미세" if speed == "느림" else "보통"
        item["motion_style"] = "연속 흐름"
        item["handheld"] = handheld
        if str(item.get("mode") or "") not in {"2d", "25d", "ai"}:
            item["mode"] = "2d"
        next_cards.append(item)
    return next_cards


def pick_auto_camera(
    index: int,
    width: int,
    height: int,
    focus_x: float,
    focus_y: float,
    has_face: bool = False,
) -> str:
    """사진 순서에 맞춰 새 기법을 나눕니다. 가로 사진은 팬, 세로 사진은 틸트를 먼저 봅니다."""
    landscape = int(width or 0) >= int(height or 0)
    portrait = int(height or 0) > int(width or 0)
    if landscape:
        order = ["pan", "glide", "dolly_in", "truck_right", "tilt", "rotate_zoom"]
    elif portrait and has_face:
        order = ["tilt", "dolly_in", "glide", "perspective", "pan", "rotate_zoom"]
    elif portrait:
        order = ["tilt", "dolly_in", "glide", "pan", "perspective", "truck_left"]
    else:
        order = ["dolly_in", "pan", "tilt", "glide", "truck_right", "impact_zoom"]
    move = order[int(index) % len(order)]
    if move == "truck_right" and float(focus_x) > 0.5:
        return "truck_left"
    if move == "dolly_in" and int(index) % 2 == 1:
        return "dolly_out"
    return move


def pan_direction(focus_x: float) -> float:
    """피사체가 왼쪽에 있으면 오른쪽으로, 오른쪽에 있으면 왼쪽으로 훑습니다."""
    return 1.0 if float(focus_x) <= 0.5 else -1.0


def tilt_direction(focus_y: float) -> float:
    """피사체가 위쪽에 있으면 아래로, 아래쪽에 있으면 위로 훑습니다."""
    return 1.0 if float(focus_y) <= 0.5 else -1.0


def motion_progress(t: float, style: str, move: str, duration: float) -> float:
    """
    0~1 진행도를 움직임 곡선으로 바꿉니다.
    기본은 선형이고, 양 끝 5%만 살짝 완화합니다.
    """
    t = max(0.0, min(1.0, float(t)))
    name = normalize_camera(move)
    if name == "impact_zoom":
        return _impact_progress(t, duration)
    if normalize_motion_style(style) == "부드러운 멈춤":
        return _speed_curve(t, edge=0.22, min_speed=0.38)
    edge = 0.05
    if t < edge:
        u = t / edge
        return edge * (u * u * (3.0 - 2.0 * u))
    if t > 1.0 - edge:
        u = (1.0 - t) / edge
        return 1.0 - edge * (u * u * (3.0 - 2.0 * u))
    return t


def _speed_curve(t: float, edge: float, min_speed: float) -> float:
    """양 끝만 속도를 낮추고, 전체 이동량은 1이 되게 맞춥니다."""
    samples = 240
    speeds = []
    for i in range(samples + 1):
        u = i / float(samples)
        speeds.append(_edge_speed(u, edge, min_speed))
    total = 0.0
    acc = [0.0]
    for i in range(samples):
        total += (speeds[i] + speeds[i + 1]) * 0.5 / float(samples)
        acc.append(total)
    if total <= 1e-9:
        return t
    pos = t * samples
    left = int(pos)
    right = min(samples, left + 1)
    frac = pos - left
    value = acc[left] * (1.0 - frac) + acc[right] * frac
    return max(0.0, min(1.0, value / total))


def _edge_speed(u: float, edge: float, min_speed: float) -> float:
    """구간 안의 순간 속도. 끝에서도 min_speed 아래로 내려가지 않습니다."""
    edge = max(0.02, min(0.45, float(edge)))
    min_speed = max(0.2, min(0.95, float(min_speed)))
    if u < edge:
        x = u / edge
        blend = x * x * (3.0 - 2.0 * x)
        return min_speed + (1.0 - min_speed) * blend
    if u > 1.0 - edge:
        x = (1.0 - u) / edge
        blend = x * x * (3.0 - 2.0 * x)
        return min_speed + (1.0 - min_speed) * blend
    return 1.0


def _impact_progress(t: float, duration: float) -> float:
    """처음 0.3초는 빠르게 가속하고, 그 뒤에도 끝까지 천천히 움직입니다."""
    duration = max(0.8, float(duration))
    hit = min(0.3, duration * 0.35)
    # 전체의 42%를 앞 구간에 쓰고, 나머지는 끝까지 이어 갑니다.
    if t * duration <= hit:
        u = (t * duration) / max(hit, 1e-6)
        # 가속: 처음에도 조금 움직입니다.
        local = 0.18 * u + 0.82 * (u * u)
        return 0.42 * local
    u = (t * duration - hit) / max(duration - hit, 1e-6)
    # 감속하되 끝 속도는 남깁니다.
    local = 1.0 - (1.0 - u) ** 1.35
    local = 0.22 * u + 0.78 * local
    return 0.42 + 0.58 * max(0.0, min(1.0, local))


def _cover_scale(src_w: int, src_h: int, dst_w: int, dst_h: int) -> float:
    """사진이 화면을 가득 채우도록 하는 최소 배율."""
    return max(dst_w / float(src_w), dst_h / float(src_h))


def _path_stays_inside(
    move: str,
    speed: str,
    duration: float,
    handheld: bool,
    focus_x: float,
    focus_y: float,
    base_zoom: float,
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
    motion_style: str,
) -> bool:
    """계획한 이동이 사진 밖으로 나가 가장자리에 붙는지 봅니다."""
    cover = _cover_scale(src_w, src_h, dst_w, dst_h)
    frame_count = max(2, int(round(max(0.8, float(duration)) * 24)))
    # 가장자리에 1픽셀 여유를 남겨, 잘린 채 멈추지 않게 합니다.
    pad = 1.0
    for index in range(frame_count):
        t = index / float(frame_count - 1)
        progress = motion_progress(t, motion_style, move, duration)
        pose = frame_pose(
            move,
            progress,
            speed,
            duration,
            focus_x,
            focus_y,
            handheld,
            index / 24.0,
            base_zoom,
        )
        scale = cover * max(1.0, float(pose["zoom"]))
        half_w = (dst_w / scale) / 2.0
        half_h = (dst_h / scale) / 2.0
        angle = abs(math.radians(float(pose["angle"])))
        cosine = abs(math.cos(angle))
        sine = abs(math.sin(angle))
        # 회전하면 화면 모서리가 사진 밖으로 나가지 않게 여유를 더 봅니다.
        ext_x = half_w * cosine + half_h * sine + pad
        ext_y = half_w * sine + half_h * cosine + pad
        if abs(float(pose["tilt"])) > 0.0005:
            ext_x *= 1.06
            ext_y *= 1.06
        cx = float(focus_x) * src_w + float(pose["pan_x"]) * dst_w / scale
        cy = float(focus_y) * src_h + float(pose["pan_y"]) * dst_h / scale
        if cx < ext_x or cx > src_w - ext_x or cy < ext_y or cy > src_h - ext_y:
            return False
    return True


def plan_base_zoom(
    move: str,
    speed: str,
    duration: float,
    handheld: bool,
    src_w: int = 0,
    src_h: int = 0,
    dst_w: int = 1920,
    dst_h: int = 1080,
    focus_x: float = 0.5,
    focus_y: float = 0.5,
    motion_style: str = "연속 흐름",
) -> float:
    """
    카메라가 움직일 여유만 두고 시작합니다.
    4배까지 올려 구도를 없애지는 않습니다.
    """
    name = normalize_camera(move)
    _ = (duration, handheld, src_w, src_h, dst_w, dst_h, focus_x, focus_y, motion_style)
    amount = DOLLY_AMOUNT[normalize_speed(speed)]
    if name == "dolly_out":
        return min(MOTION_ZOOM_CAP, MIN_ZOOM * (1.0 + amount))
    return MIN_ZOOM


def frame_pose(
    move: str,
    progress: float,
    speed: str,
    duration: float,
    focus_x: float,
    focus_y: float,
    handheld: bool,
    time_sec: float,
    base_zoom: float,
) -> dict[str, float]:
    """
    한 장면의 확대, 이동, 회전, 원근 값을 만듭니다.
    pan_x / pan_y 는 출력 화면 가로·세로에 대한 비율입니다.
    """
    name = normalize_camera(move)
    speed_name = normalize_speed(speed)
    rate = speed_rate(speed_name)
    travel = clip_travel(speed_name, duration)
    seconds = max(0.8, float(duration))
    p = max(0.0, min(1.0, float(progress)))
    zoom = float(base_zoom)
    pan_x = 0.0
    pan_y = 0.0
    angle = 0.0
    tilt = 0.0
    dolly = DOLLY_AMOUNT[speed_name]
    pan_amount = PAN_AMOUNT[speed_name]

    if name == "dolly_in":
        zoom = base_zoom * (1.0 + dolly * p)
    elif name == "dolly_out":
        zoom = base_zoom * (1.0 - dolly * p / (1.0 + dolly))
    elif name == "truck_left":
        pan_x = pan_amount * (0.5 - p)
    elif name == "truck_right":
        pan_x = pan_amount * (p - 0.5)
    elif name == "pan":
        pan_x = pan_direction(focus_x) * pan_amount * (p - 0.5)
    elif name == "tilt":
        pan_y = tilt_direction(focus_y) * pan_amount * (p - 0.5)
    elif name == "glide":
        zoom = base_zoom * (1.0 + 0.10 * p)
        pan_x = 0.08 * (p - 0.5)
        pan_y = 0.08 * (p - 0.5) * (-1.0 if focus_y > 0.5 else 1.0)
    elif name == "rotate_zoom":
        zoom = base_zoom * (1.0 + 0.12 * p)
        degrees = 3.0 if speed_name == "느림" else (4.0 if speed_name == "빠름" else 3.5)
        angle = degrees * (p - 0.5)
    elif name == "perspective":
        zoom = base_zoom + max(travel * 0.70, _span(seconds, 0.08)) * p
        tilt = (0.045 + 0.02 * p) * (1.0 if focus_x <= 0.5 else -1.0)
        pan_x = max(travel * 0.45, _span(seconds, 0.06)) * (p - 0.5)
    elif name == "impact_zoom":
        zoom = base_zoom + max(travel, _span(seconds, 0.12)) * 1.15 * p
    elif name == "handheld":
        zoom = base_zoom + max(travel * 0.45, _span(seconds, 0.06)) * p
        pan_x = max(travel * 0.55, _span(seconds, 0.06)) * (p - 0.5)
        pan_y = max(travel * 0.35, _span(seconds, 0.04)) * (0.5 - p)

    if handheld or name == "handheld":
        import math

        # 낮은 주파수. 같은 장면이면 같은 흔들림이 나오게 시간만 씁니다.
        pan_x += 0.006 * math.sin(time_sec * 2.1)
        pan_y += 0.0045 * math.cos(time_sec * 1.7)
        angle += 0.18 * math.sin(time_sec * 1.4)

    return {
        "zoom": float(zoom),
        "pan_x": float(pan_x),
        "pan_y": float(pan_y),
        "angle": float(angle),
        "tilt": float(tilt),
        "camera": name,
    }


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
    2.5D 모듈이 아직 쓰는 예전 계산입니다.
    맥 촬영 컷의 새 2D 엔진은 frame_pose 를 씁니다.
    """
    from modules.motion_2d import intensity_scale

    scale = intensity_scale(intensity)
    t = max(0.0, min(1.0, float(eased)))
    name = normalize_camera(move)
    # 2.5D는 예전 이동 값을 쓰되, 새 이름은 가까운 예전 움직임으로 바꿉니다.
    legacy = {
        "glide": "pan",
        "rotate_zoom": "dolly_in",
        "perspective": "pan",
        "impact_zoom": "dolly_in",
        "handheld": "pan",
    }.get(name, name)
    zoom = 1.08
    pan_x = 0.0
    pan_y = 0.0
    fg_zoom = 1.0
    bg_zoom = 1.0
    fg_dx = 0.0
    fg_dy = 0.0
    bg_dx = 0.0
    bg_dy = 0.0

    if legacy == "dolly_in":
        zoom = 1.00 + 0.12 * scale * t
        fg_zoom = 1.00 + 0.10 * scale * t
        bg_zoom = 1.00 + 0.04 * scale * t
    elif legacy == "dolly_out":
        zoom = 1.00 + 0.12 * scale - 0.12 * scale * t
        fg_zoom = 1.00 + 0.10 * scale - 0.10 * scale * t
        bg_zoom = 1.00 + 0.04 * scale - 0.04 * scale * t
    elif legacy == "truck_left":
        zoom = 1.00 + 0.10 * scale
        pan_x = (0.05 - 0.10 * t) * scale
        fg_dx = (0.5 - t) * 10.0 * scale
        bg_dx = (0.5 - t) * 4.0 * scale
    elif legacy == "truck_right":
        zoom = 1.00 + 0.10 * scale
        pan_x = (-0.05 + 0.10 * t) * scale
        fg_dx = (t - 0.5) * 10.0 * scale
        bg_dx = (t - 0.5) * 4.0 * scale
    elif legacy == "pan":
        zoom = 1.00 + 0.08 * scale
        direction = pan_direction(focus_x)
        pan_x = direction * (-0.06 + 0.12 * t) * scale
        fg_dx = direction * (t - 0.5) * 12.0 * scale
        bg_dx = direction * (t - 0.5) * 4.5 * scale
    elif legacy == "tilt":
        zoom = 1.00 + 0.08 * scale
        direction = tilt_direction(focus_y)
        pan_y = direction * (-0.06 + 0.12 * t) * scale
        fg_dy = direction * (t - 0.5) * 12.0 * scale
        bg_dy = direction * (t - 0.5) * 4.5 * scale

    if handheld:
        import math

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


def snap_cut_duration(value: Any) -> float:
    """컷 길이를 3초, 4초, 5초 중 가까운 값으로 맞춥니다."""
    try:
        duration = float(value)
    except (TypeError, ValueError):
        duration = 3.0
    if duration in (3.0, 4.0, 5.0):
        return duration
    if duration < 3.5:
        return 3.0
    if duration < 4.5:
        return 4.0
    return 5.0


def apply_card_durations(data: dict[str, Any]) -> dict[str, Any]:
    """카드에 적은 3·4·5초로 컷 시간표를 만듭니다. 음악 분석은 쓰지 않습니다."""
    story = data.get("storyboard") or {}
    cards = list(story.get("cards") or [])
    photos = list(data.get("photos") or [])
    if not cards and not photos:
        return data
    by_card = {str(card.get("photo") or ""): card for card in cards}
    names = [str(card.get("photo") or "") for card in cards if card.get("photo")]
    photo_by_name = {str(photo.get("preprocessed_name") or photo.get("raw_name") or ""): photo for photo in photos}
    if not names:
        names = [str(photo.get("preprocessed_name") or photo.get("raw_name") or "") for photo in photos]
    start = 0.0
    built = []
    for name in names:
        card = by_card.get(name) or {}
        photo = photo_by_name.get(name) or {}
        duration = snap_cut_duration(card.get("duration") if card.get("duration") not in (None, "") else 3.0)
        end = start + duration
        built.append(
            {
                "photo": name,
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(duration, 3),
                "focus_x": photo.get("focus_x"),
                "focus_y": photo.get("focus_y"),
            }
        )
        start = end
    audio = dict(data.get("audio") or {})
    audio["cuts"] = built
    audio["duration_sec"] = round(start, 3)
    audio["ok"] = True
    data["audio"] = audio
    return data
