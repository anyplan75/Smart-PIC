"""
사진에 움직임을 넣는 모듈.

기본 오버스캔은 1.25배입니다.
돌리는 12~18% 확대하거나 줄이고, 팬·틸트·트럭은 출력 화면의 10~15%를 움직입니다. 로그에는 출력 가로·세로와 이동 비율을 적습니다.
대각선 글라이드는 10% 확대와 가로·세로 각 8% 이동, 미세 회전 줌은 12% 확대와 3~4도 회전입니다.
기본 곡선은 선형이고, 양 끝 5%만 완화합니다.
제미나이 구도 판단이 있으면 그 구도를 남기면서 이 이동량이 보이게 합니다.
4배까지 키워 구도를 없애지 않습니다.
장면은 OpenCV warpAffine / warpPerspective 와 INTER_CUBIC 으로
소수점 위치까지 그려, 정수 반올림 때문에 끊기지 않게 합니다.
FFmpeg zoompan 은 쓰지 않습니다.

결과 조각은 clips/ 에 24fps 영상으로 저장합니다.

세로 사진이 가로 영상에 들어갈 때는
- crop: 피사체 중심으로 잘라 화면을 채움
- blur_pillar: 흐린 배경 위에 세로 사진을 올림
둘 중 하나를 고를 수 있습니다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from modules.camera_moves import (
    CAMERA_MOVES,
    ENGINE_ID,
    MOTION_ZOOM_CAP,
    PAN_AMOUNT,
    frame_pose,
    motion_progress,
    normalize_camera,
    normalize_motion_style,
    normalize_speed,
    pick_auto_camera,
    plan_base_zoom,
)
from modules.framing import allowed_max_zoom, constrain_pose, fallback_framing, framing_of, judge_project_framing
from modules.presets import get_preset, output_size, project_aspect
from server.project_store import load_project_json, save_project_json

FPS = 24
MOTIONS = CAMERA_MOVES


def ease_in_out(t: float) -> float:
    """0~1 값을 부드러운 가속·감속으로 바꿉니다. 가운데가 빠르고 양끝이 느립니다."""
    t = max(0.0, min(1.0, float(t)))
    # 코사인 ease-in-out
    return 0.5 - 0.5 * np.cos(np.pi * t)


def _load_bgr(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        rgb = np.array(image.convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _cover_scale(src_w: int, src_h: int, dst_w: int, dst_h: int) -> float:
    """사진이 화면을 가득 채우도록 하는 최소 배율."""
    return max(dst_w / float(src_w), dst_h / float(src_h))


PAN_MOVES = {"pan", "tilt", "truck_left", "truck_right"}


def _output_shift(
    start_cx: float,
    start_cy: float,
    start_scale: float,
    end_cx: float,
    end_cy: float,
    end_scale: float,
) -> tuple[float, float]:
    """원본 중심 이동을 출력 화면 픽셀로 바꿉니다. 사진이 움직인 거리입니다."""
    scale = (float(start_scale) + float(end_scale)) / 2.0
    return (float(end_cx) - float(start_cx)) * scale, (float(end_cy) - float(start_cy)) * scale


def _travel_ratio(camera: str, dx: float, dy: float, width: int, height: int) -> float:
    """팬·트럭은 가로, 틸트는 세로 기준의 출력 이동 비율입니다."""
    if camera == "tilt":
        return abs(float(dy)) / max(float(height), 1.0)
    return abs(float(dx)) / max(float(width), 1.0)


def _pose_at(
    camera: str,
    progress: float,
    speed_name: str,
    duration: float,
    focus_x: float,
    focus_y: float,
    handheld: bool,
    time_sec: float,
    zoom: float,
    framed: dict[str, Any],
    src_w: int,
    src_h: int,
    width: int,
    height: int,
) -> tuple[dict[str, float], float, float, float]:
    pose = frame_pose(camera, progress, speed_name, duration, focus_x, focus_y, handheld, time_sec, zoom)
    pose = constrain_pose(pose, framed, src_w, src_h, width, height)
    cx, cy, scale = _view_center(
        src_w, src_h, width, height, focus_x, focus_y, pose["zoom"], pose["pan_x"], pose["pan_y"]
    )
    return pose, cx, cy, scale


def _ensure_output_travel_zoom(
    camera: str,
    speed_name: str,
    duration: float,
    focus_x: float,
    focus_y: float,
    handheld: bool,
    style_name: str,
    base_zoom: float,
    max_zoom: float,
    framed: dict[str, Any],
    src_w: int,
    src_h: int,
    width: int,
    height: int,
) -> float:
    """
    팬·틸트·트럭이 출력 화면의 10~15%를 움직이게 합니다.
    가장자리나 확대 상한 때문에 줄면, 4배가 아니라 1.55배 안에서 확대를 올립니다.
    """
    if camera not in PAN_MOVES:
        return float(base_zoom)
    target = float(PAN_AMOUNT[speed_name])
    zoom = float(base_zoom)
    cap = min(float(max_zoom), float(MOTION_ZOOM_CAP))
    start_p = motion_progress(0.0, style_name, camera, duration)
    end_p = motion_progress(1.0, style_name, camera, duration)
    while True:
        _sp, scx, scy, ss = _pose_at(
            camera, start_p, speed_name, duration, focus_x, focus_y, handheld, 0.0, zoom, framed, src_w, src_h, width, height
        )
        _ep, ecx, ecy, es = _pose_at(
            camera,
            end_p,
            speed_name,
            duration,
            focus_x,
            focus_y,
            handheld,
            max(duration, 0.0),
            zoom,
            framed,
            src_w,
            src_h,
            width,
            height,
        )
        dx, dy = _output_shift(scx, scy, ss, ecx, ecy, es)
        if _travel_ratio(camera, dx, dy, width, height) + 0.002 >= target:
            return zoom
        if zoom + 0.01 > cap:
            return zoom
        zoom = min(cap, zoom + 0.01)


def _view_center(
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
    pan_y: float,
) -> tuple[float, float, float]:
    """초점과 이동 비율로, 원본에서 바라볼 중심과 배율을 계산합니다."""
    scale = _cover_scale(src_w, src_h, dst_w, dst_h) * max(1.0, float(zoom))
    # pan 은 출력 화면 비율입니다. 원본 좌표로 바꿀 때 배율로 나눕니다.
    cx = float(focus_x) * src_w + float(pan_x) * dst_w / scale
    cy = float(focus_y) * src_h + float(pan_y) * dst_h / scale
    half_w = (dst_w / scale) / 2.0
    half_h = (dst_h / scale) / 2.0
    cx = min(max(cx, half_w), src_w - half_w)
    cy = min(max(cy, half_h), src_h - half_h)
    return cx, cy, scale


def _render_crop_frame(
    image: np.ndarray,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
    pan_y: float = 0.0,
    angle: float = 0.0,
    tilt: float = 0.0,
) -> np.ndarray:
    """원본을 회전·확대·이동해 출력 화면을 만듭니다. 소수점 위치까지 보간합니다."""
    src_h, src_w = image.shape[:2]
    cx, cy, scale = _view_center(src_w, src_h, dst_w, dst_h, focus_x, focus_y, zoom, pan_x, pan_y)
    if abs(float(tilt)) > 0.0005:
        return _render_perspective_frame(image, dst_w, dst_h, cx, cy, scale, float(tilt))
    matrix = cv2.getRotationMatrix2D((cx, cy), float(angle), float(scale))
    matrix[0, 2] += (dst_w / 2.0) - cx
    matrix[1, 2] += (dst_h / 2.0) - cy
    return cv2.warpAffine(
        image,
        matrix,
        (dst_w, dst_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REFLECT,
    )


def _render_perspective_frame(
    image: np.ndarray,
    dst_w: int,
    dst_h: int,
    cx: float,
    cy: float,
    scale: float,
    tilt: float,
) -> np.ndarray:
    """화면을 살짝 기울여 원근감을 줍니다."""
    half_w = (dst_w / scale) / 2.0
    half_h = (dst_h / scale) / 2.0
    src = np.float32(
        [
            [cx - half_w, cy - half_h],
            [cx + half_w, cy - half_h],
            [cx + half_w, cy + half_h],
            [cx - half_w, cy + half_h],
        ]
    )
    shift = float(tilt) * dst_w
    dst = np.float32(
        [
            [0.0 + shift, 0.0],
            [dst_w - 1.0 - shift * 0.35, 0.0 + abs(shift) * 0.15],
            [dst_w - 1.0, dst_h - 1.0],
            [0.0, dst_h - 1.0 - abs(shift) * 0.15],
        ]
    )
    matrix = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(
        image,
        matrix,
        (dst_w, dst_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REFLECT,
    )


def _render_blur_pillar_frame(
    image: np.ndarray,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
    pan_y: float = 0.0,
    angle: float = 0.0,
) -> np.ndarray:
    """흐린 배경 위에 세로 사진을 올립니다. 앞 사진도 소수점 위치까지 움직입니다."""
    src_h, src_w = image.shape[:2]
    # 배경: 화면을 가득 채운 뒤 흐리게
    bg = _render_crop_frame(image, dst_w, dst_h, focus_x, focus_y, zoom=1.05, pan_x=0.0, pan_y=0.0)
    bg = cv2.GaussianBlur(bg, (0, 0), sigmaX=18)

    # 앞쪽 사진은 정수로 반올림하지 않고, 확대·이동·회전을 소수점까지 그립니다.
    # 처음 확대 1.25를 기준으로, 돌리처럼 확대가 바뀌면 앞 사진도 같은 비율로 커지거나 작아집니다.
    fit_scale = (dst_h / float(src_h)) * 0.88 * (max(1.0, float(zoom)) / 1.25)
    cx = (src_w - 1) / 2.0
    cy = (src_h - 1) / 2.0
    matrix = cv2.getRotationMatrix2D((cx, cy), float(angle), float(fit_scale))
    matrix[0, 2] += (dst_w / 2.0) - cx + float(pan_x) * dst_w
    matrix[1, 2] += (dst_h / 2.0) - cy + float(pan_y) * dst_h
    foreground = cv2.warpAffine(
        image,
        matrix,
        (dst_w, dst_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    mask = cv2.warpAffine(
        np.full((src_h, src_w), 255, dtype=np.uint8),
        matrix,
        (dst_w, dst_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    weight = (mask.astype(np.float32) / 255.0)[:, :, None]
    mixed = foreground.astype(np.float32) * weight + bg.astype(np.float32) * (1.0 - weight)
    return np.clip(mixed, 0, 255).astype(np.uint8)


def intensity_scale(intensity: str | None) -> float:
    """미세는 절반, 보통은 기본 움직임입니다."""
    if str(intensity or "").strip() in {"미세", "subtle", "low"}:
        return 0.5
    return 1.0


def _radial_dolly(frame: np.ndarray, fg_zoom: float, bg_zoom: float) -> np.ndarray:
    """
    돌리 인/아웃 때 가운데(앞쪽)와 가장자리(뒤쪽)의 확대 비율을 다르게 줍니다.
    2D에서도 카메라가 다가가거나 멀어지는 느낌을 냅니다.
    """
    if abs(fg_zoom - bg_zoom) < 0.002:
        return frame
    height, width = frame.shape[:2]
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    cx = (width - 1) / 2.0
    cy = (height - 1) / 2.0
    nx = (xs - cx) / max(cx, 1.0)
    ny = (ys - cy) / max(cy, 1.0)
    radius = np.clip(np.sqrt(nx * nx + ny * ny), 0.0, 1.0)
    local = fg_zoom * (1.0 - radius) + bg_zoom * radius
    map_x = cx + (xs - cx) / np.maximum(local, 0.2)
    map_y = cy + (ys - cy) / np.maximum(local, 0.2)
    return cv2.remap(frame, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def _encode_frames(frames: list[np.ndarray], out_path: Path, width: int, height: int) -> None:
    """OpenCV 장면들을 24fps mp4로 저장합니다."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-x264-params",
        "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for frame in frames:
            if frame.shape[1] != width or frame.shape[0] != height:
                frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_LINEAR)
            proc.stdin.write(np.ascontiguousarray(frame).tobytes())
    finally:
        proc.stdin.close()
        stderr = proc.stderr.read() if proc.stderr else b""
        code = proc.wait()
    if code != 0:
        raise RuntimeError(f"컷 영상을 저장하지 못했습니다: {out_path.name}")


def render_clip(
    photo_path: Path,
    out_path: Path,
    duration: float,
    focus_x: float,
    focus_y: float,
    motion: str,
    width: int,
    height: int,
    fit_mode: str,
    intensity: str = "보통",
    handheld: bool = False,
    speed: str | None = None,
    motion_style: str | None = None,
    framing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """사진 한 장을 움직이는 영상 조각으로 만듭니다. 구도 판단 안에서만 움직입니다."""
    image = _load_bgr(photo_path)
    src_h, src_w = image.shape[:2]
    portrait = src_h > src_w
    use_pillar = fit_mode == "blur_pillar" and portrait
    camera = normalize_camera(motion)
    speed_name = normalize_speed(speed or intensity)
    style_name = normalize_motion_style(motion_style)
    use_handheld = bool(handheld) or camera == "handheld"
    frame_count = max(2, int(round(duration * FPS)))
    framed = framing if isinstance(framing, dict) else fallback_framing("구도 판단 없음")
    focus_x = float(framed.get("focus_x") or focus_x or 0.5)
    focus_y = float(framed.get("focus_y") or focus_y or 0.5)
    max_zoom = allowed_max_zoom(framed, src_w, src_h, width, height)
    base_zoom = min(
        max_zoom,
        plan_base_zoom(
            camera,
            speed_name,
            duration,
            use_handheld,
            src_w,
            src_h,
            width,
            height,
            focus_x,
            focus_y,
            style_name,
        ),
    )
    base_zoom = _ensure_output_travel_zoom(
        camera,
        speed_name,
        duration,
        focus_x,
        focus_y,
        use_handheld,
        style_name,
        base_zoom,
        max_zoom,
        framed,
        src_w,
        src_h,
        width,
        height,
    )
    frames: list[np.ndarray] = []
    start_zoom = base_zoom
    end_zoom = base_zoom
    start_cx = start_cy = end_cx = end_cy = 0.0
    start_scale = end_scale = 1.0
    for i in range(frame_count):
        t = i / float(frame_count - 1)
        progress = motion_progress(t, style_name, camera, duration)
        time_sec = i / float(FPS)
        pose = frame_pose(
            camera,
            progress,
            speed_name,
            duration,
            focus_x,
            focus_y,
            use_handheld,
            time_sec,
            base_zoom,
        )
        pose = constrain_pose(pose, framed, src_w, src_h, width, height)
        max_zoom = float(pose["max_zoom"])
        cx, cy, scale = _view_center(
            src_w, src_h, width, height, focus_x, focus_y, pose["zoom"], pose["pan_x"], pose["pan_y"]
        )
        if i == 0:
            start_zoom = float(pose["zoom"])
            start_cx, start_cy = float(cx), float(cy)
            start_scale = float(scale)
        if i == frame_count - 1:
            end_zoom = float(pose["zoom"])
            end_cx, end_cy = float(cx), float(cy)
            end_scale = float(scale)
        if use_pillar:
            frame = _render_blur_pillar_frame(
                image,
                width,
                height,
                focus_x,
                focus_y,
                pose["zoom"],
                pose["pan_x"],
                pose["pan_y"],
                pose["angle"],
            )
        else:
            frame = _render_crop_frame(
                image,
                width,
                height,
                focus_x,
                focus_y,
                pose["zoom"],
                pose["pan_x"],
                pose["pan_y"],
                pose["angle"],
                pose["tilt"],
            )
        frames.append(frame)
    _encode_frames(frames, out_path, width, height)
    zoom_delta = end_zoom - start_zoom
    center_delta = ((end_cx - start_cx) ** 2 + (end_cy - start_cy) ** 2) ** 0.5
    dx_out, dy_out = _output_shift(start_cx, start_cy, start_scale, end_cx, end_cy, end_scale)
    ratio_x = abs(dx_out) / max(float(width), 1.0)
    ratio_y = abs(dy_out) / max(float(height), 1.0)
    print(
        f"첫 프레임 확대 {start_zoom:.4f} 중심 {start_cx:.2f},{start_cy:.2f} / "
        f"마지막 프레임 확대 {end_zoom:.4f} 중심 {end_cx:.2f},{end_cy:.2f} / "
        f"확대 변화 {zoom_delta:.4f} 중심 이동 {center_delta:.2f} / "
        f"출력 {width}x{height} 가로 이동 {abs(dx_out):.2f}픽셀 {ratio_x * 100:.2f}% "
        f"세로 이동 {abs(dy_out):.2f}픽셀 {ratio_y * 100:.2f}%",
        flush=True,
    )
    return {
        "file": out_path.name,
        "frames": frame_count,
        "duration": round(frame_count / float(FPS), 3),
        "motion": camera,
        "fit_mode": "blur_pillar" if use_pillar else "crop",
        "portrait": portrait,
        "intensity": intensity or "보통",
        "speed": speed_name,
        "motion_style": style_name,
        "handheld": use_handheld,
        "engine": ENGINE_ID,
        "base_zoom": round(base_zoom, 4),
        "max_zoom": round(max_zoom, 4),
        "framing_ok": bool(framed.get("ok")),
        "start_zoom": round(start_zoom, 4),
        "end_zoom": round(end_zoom, 4),
        "start_center": [round(start_cx, 2), round(start_cy, 2)],
        "end_center": [round(end_cx, 2), round(end_cy, 2)],
        "zoom_delta": round(zoom_delta, 4),
        "center_delta": round(center_delta, 2),
        "output_width": int(width),
        "output_height": int(height),
        "output_dx": round(dx_out, 2),
        "output_dy": round(dy_out, 2),
        "travel_ratio_x": round(ratio_x, 4),
        "travel_ratio_y": round(ratio_y, 4),
    }


def render_project_clips(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    reuse: bool = True,
) -> dict[str, Any]:
    """
    project.json 의 컷 시간표와 preprocessed 사진으로 clips/ 조각을 만듭니다.
    xfade 로 겹칠 시간을 감안해, 마지막이 아닌 컷은 조금 더 길게 만듭니다.
    """
    project_dir = Path(project_dir)
    judge_project_framing(project_dir)
    data = load_project_json(project_dir)
    photos = {item.get("preprocessed_name"): item for item in (data.get("photos") or [])}
    cuts = list((data.get("audio") or {}).get("cuts") or [])
    if not cuts:
        data.setdefault("notes", []).append("컷 시간표가 없어 움직임 영상을 만들지 못했습니다.")
        save_project_json(project_dir, data)
        return data

    preset = get_preset(preset_name or (data.get("video") or {}).get("preset"))
    aspect = project_aspect(data, preset)
    width, height = output_size(aspect)
    xfade = float(preset.get("xfade_sec") or 0.6)
    fit_mode = fit_mode if fit_mode in {"crop", "blur_pillar"} else "crop"

    clips_dir = project_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[dict[str, Any]] = []
    previous = {
        item.get("file"): item
        for item in ((data.get("video") or {}).get("motion_clips") or [])
    }
    previous_mode = (data.get("video") or {}).get("cut_mode") or "2d"

    for index, cut in enumerate(cuts):
        photo_name = cut.get("photo")
        photo_info = photos.get(photo_name) or {}
        photo_path = project_dir / "preprocessed" / str(photo_name)
        if not photo_path.is_file():
            data.setdefault("notes", []).append(f"전처리 사진이 없습니다: {photo_name}")
            continue
        duration = float(cut.get("duration") or 3.0)
        # 장면이 겹치는 시간만큼 조각을 더 길게 만들어, 이어 붙인 뒤 음악 길이를 지킵니다.
        if index < len(cuts) - 1:
            duration += xfade
        focus_x = float(cut.get("focus_x") if cut.get("focus_x") is not None else photo_info.get("focus_x") or 0.5)
        focus_y = float(cut.get("focus_y") if cut.get("focus_y") is not None else photo_info.get("focus_y") or 0.5)
        motion = pick_auto_camera(
            index,
            int(photo_info.get("width") or 1),
            int(photo_info.get("height") or 1),
            focus_x,
            focus_y,
            str(photo_info.get("focus_method") or "") == "face",
        )
        out_name = f"clip_{index:03d}.mp4"
        clip_path = clips_dir / out_name
        prev = previous.get(out_name)
        if (
            reuse
            and previous_mode == "2d"
            and clip_path.is_file()
            and prev
            and prev.get("photo") == photo_name
            and prev.get("motion") != "parallax_25d"
            and str(prev.get("motion") or "") == motion
            and str(prev.get("engine") or "") == ENGINE_ID
        ):
            info = dict(prev)
            info["reused"] = True
            rendered.append(info)
            continue
        info = render_clip(
            photo_path,
            clip_path,
            duration,
            focus_x,
            focus_y,
            motion,
            width,
            height,
            fit_mode,
            framing=framing_of(photo_info),
        )
        info["index"] = index
        info["photo"] = photo_name
        info["timeline_start"] = cut.get("start")
        info["timeline_end"] = cut.get("end")
        info["reused"] = False
        rendered.append(info)

    video = dict(data.get("video") or {})
    video["preset"] = preset["name"]
    video["fit_mode"] = fit_mode
    video["cut_mode"] = "2d"
    video["aspect"] = aspect
    video["width"] = width
    video["height"] = height
    video["fps"] = FPS
    video["xfade_sec"] = xfade
    video["transition"] = preset.get("transition")
    video["motion_clips"] = rendered
    # 움직임이 바뀌면 색보정 체크포인트는 다시 해야 합니다.
    video["pass1"] = {"done": False, "clips": {}}
    video["pass2"] = {"done": False}
    data["video"] = video
    data["status"] = "motion"
    save_project_json(project_dir, data)
    return data
