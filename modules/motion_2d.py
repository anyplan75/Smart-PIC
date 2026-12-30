"""
사진에 움직임을 넣는 모듈.

focus_x, focus_y(초점)를 기준으로
- 줌인
- 줌아웃
- 왼쪽/오른쪽 켄 번즈(천천히 옆으로 이동)
를 만듭니다.

움직임은 처음부터 끝까지 같은 속도(등속)가 아니라,
시작과 끝이 부드러운 ease-in-out 입니다.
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

from modules.presets import get_preset, output_size, project_aspect
from server.project_store import load_project_json, save_project_json

FPS = 24
MOTIONS = ("zoom_in", "zoom_out", "ken_left", "ken_right")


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


def _crop_window(
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
) -> tuple[int, int, int, int]:
    """
    초점을 중심으로 잘라 낼 사각형(x, y, w, h)을 원본 좌표로 계산합니다.
    zoom 이 클수록 더 가까이 보입니다.
    """
    scale = _cover_scale(src_w, src_h, dst_w, dst_h) * zoom
    view_w = dst_w / scale
    view_h = dst_h / scale
    cx = focus_x * src_w + pan_x * src_w
    cy = focus_y * src_h
    x = cx - view_w / 2.0
    y = cy - view_h / 2.0
    x = max(0.0, min(src_w - view_w, x))
    y = max(0.0, min(src_h - view_h, y))
    return int(round(x)), int(round(y)), max(1, int(round(view_w))), max(1, int(round(view_h)))


def _render_crop_frame(
    image: np.ndarray,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
) -> np.ndarray:
    src_h, src_w = image.shape[:2]
    x, y, w, h = _crop_window(src_w, src_h, dst_w, dst_h, focus_x, focus_y, zoom, pan_x)
    x2 = min(src_w, x + w)
    y2 = min(src_h, y + h)
    crop = image[y:y2, x:x2]
    if crop.size == 0:
        crop = image
    return cv2.resize(crop, (dst_w, dst_h), interpolation=cv2.INTER_LINEAR)


def _render_blur_pillar_frame(
    image: np.ndarray,
    dst_w: int,
    dst_h: int,
    focus_x: float,
    focus_y: float,
    zoom: float,
    pan_x: float,
) -> np.ndarray:
    """흐린 배경 위에 세로 사진을 올립니다."""
    src_h, src_w = image.shape[:2]
    # 배경: 화면을 가득 채운 뒤 흐리게
    bg = _render_crop_frame(image, dst_w, dst_h, focus_x, focus_y, zoom=1.05, pan_x=0.0)
    bg = cv2.GaussianBlur(bg, (0, 0), sigmaX=18)

    # 앞쪽 사진: 높이에 맞추고, 움직임은 살짝만
    fit_scale = (dst_h / float(src_h)) * (0.98 + 0.06 * (zoom - 1.0))
    fg_w = max(1, int(round(src_w * fit_scale)))
    fg_h = max(1, int(round(src_h * fit_scale)))
    fg = cv2.resize(image, (fg_w, fg_h), interpolation=cv2.INTER_LINEAR)
    # 좌우로 아주 조금만 이동
    shift = int(round(pan_x * dst_w * 0.25))
    x = (dst_w - fg_w) // 2 + shift
    y = (dst_h - fg_h) // 2
    canvas = bg.copy()
    x1 = max(0, x)
    y1 = max(0, y)
    x2 = min(dst_w, x + fg_w)
    y2 = min(dst_h, y + fg_h)
    fx1 = x1 - x
    fy1 = y1 - y
    canvas[y1:y2, x1:x2] = fg[fy1 : fy1 + (y2 - y1), fx1 : fx1 + (x2 - x1)]
    return canvas


def intensity_scale(intensity: str | None) -> float:
    """미세는 절반, 보통은 기본 움직임입니다."""
    if str(intensity or "").strip() in {"미세", "subtle", "low"}:
        return 0.5
    return 1.0


def _motion_params(kind: str, eased: float, intensity: str | None = None) -> tuple[float, float]:
    """움직임 종류와 진행도(0~1)로 zoom, pan_x 를 정합니다."""
    scale = intensity_scale(intensity)
    if kind == "zoom_in":
        return 1.00 + 0.12 * scale * eased, 0.0
    if kind == "zoom_out":
        return 1.00 + 0.12 * scale - 0.12 * scale * eased, 0.0
    if kind == "ken_left":
        return 1.00 + 0.08 * scale, (0.06 - 0.12 * eased) * scale
    # ken_right
    return 1.00 + 0.08 * scale, (-0.06 + 0.12 * eased) * scale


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
) -> dict[str, Any]:
    """사진 한 장을 움직이는 영상 조각으로 만듭니다."""
    image = _load_bgr(photo_path)
    src_h, src_w = image.shape[:2]
    portrait = src_h > src_w
    use_pillar = fit_mode == "blur_pillar" and portrait
    frame_count = max(2, int(round(duration * FPS)))
    frames: list[np.ndarray] = []
    for i in range(frame_count):
        t = i / float(frame_count - 1)
        eased = float(ease_in_out(t))
        zoom, pan_x = _motion_params(motion, eased, intensity)
        if use_pillar:
            frame = _render_blur_pillar_frame(image, width, height, focus_x, focus_y, zoom, pan_x)
        else:
            frame = _render_crop_frame(image, width, height, focus_x, focus_y, zoom, pan_x)
        frames.append(frame)
    _encode_frames(frames, out_path, width, height)
    return {
        "file": out_path.name,
        "frames": frame_count,
        "duration": round(frame_count / float(FPS), 3),
        "motion": motion,
        "fit_mode": "blur_pillar" if use_pillar else "crop",
        "portrait": portrait,
        "intensity": intensity or "보통",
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
        motion = MOTIONS[index % len(MOTIONS)]
        focus_x = float(cut.get("focus_x") if cut.get("focus_x") is not None else photo_info.get("focus_x") or 0.5)
        focus_y = float(cut.get("focus_y") if cut.get("focus_y") is not None else photo_info.get("focus_y") or 0.5)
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
