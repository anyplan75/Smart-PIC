"""
스토리보드에 적힌 사진별 설정으로 컷을 만듭니다.

사진마다 촬영 기법, 속도, 움직임 방식, 핸드헬드를 적용합니다.
2D 컷은 새 움직임 엔진으로 만듭니다.
세부 모드에서 2.5D나 AI를 고르면 그 방식으로 만듭니다.
AI 호출이 실패하거나 유료 호출이 꺼져 있으면 2.5D로 바꾸고, 전체 작업은 멈추지 않습니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from modules.ai_bridge import (
    DEFAULT_PROMPT,
    AiBridgeError,
    generate_ai_clip,
)
from modules.camera_moves import (
    ENGINE_ID,
    apply_card_durations,
    normalize_camera,
    normalize_motion_style,
    normalize_speed,
    pick_auto_camera,
)
from modules.depth_25d import DepthEstimator, choose_depth_model, render_25d_clip
from modules.framing import framing_of, judge_project_framing
from modules.motion_2d import FPS, render_clip
from modules.presets import get_preset, output_size, project_aspect
from server.project_store import load_project_json, save_project_json

ProgressFn = Callable[[str, int, int, str], None]
CancelFn = Callable[[], bool]


class JobCancelled(Exception):
    """사용자가 작업을 취소했을 때 올립니다."""


def _card_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    cards = list((data.get("storyboard") or {}).get("cards") or [])
    mapped: dict[str, dict[str, Any]] = {}
    for card in cards:
        name = str(card.get("photo") or "")
        if name:
            mapped[name] = card
    return mapped


def _append_ai_log(project_dir: Path, line: str) -> None:
    """AI 컷 결과를 프로젝트 기록 파일에 남깁니다. 열쇠 값은 적지 않습니다."""
    log_path = project_dir / "ai.log"
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(line.rstrip() + "\n")


def render_storyboard_clips(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    reuse: bool = True,
    progress: ProgressFn | None = None,
    cancelled: CancelFn | None = None,
    only_index: int | None = None,
    force_mode: str | None = None,
    separate_cuts: bool = False,
) -> dict[str, Any]:
    """사진 카드 설정대로 clips/ 조각을 만듭니다."""
    project_dir = Path(project_dir)
    try:
        judge_project_framing(
            project_dir,
            progress=(
                (lambda cur, total, msg: progress("motion", cur, total, msg))
                if progress
                else None
            ),
            cancelled=cancelled,
        )
    except RuntimeError as exc:
        if str(exc) == "cancelled" or (cancelled and cancelled()):
            raise JobCancelled() from exc
        raise
    data = load_project_json(project_dir)
    data = apply_card_durations(data)
    save_project_json(project_dir, data)
    data = load_project_json(project_dir)
    photos = {item.get("preprocessed_name"): item for item in (data.get("photos") or [])}
    cuts = list((data.get("audio") or {}).get("cuts") or [])
    notes: list[str] = list(data.get("notes") or [])
    if not cuts:
        notes.append("컷 시간표가 없어 움직임 영상을 만들지 못했습니다.")
        data["notes"] = notes
        save_project_json(project_dir, data)
        return data

    preset = get_preset(preset_name or (data.get("video") or {}).get("preset") or (data.get("storyboard") or {}).get("preset"))
    aspect = project_aspect(data, preset)
    width, height = output_size(aspect)
    xfade = float(preset.get("xfade_sec") or 0.6)
    cards = _card_map(data)
    story = data.get("storyboard") or {}

    previous = {
        item.get("file"): item
        for item in ((data.get("video") or {}).get("motion_clips") or [])
    }
    clips_dir = project_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    estimator: DepthEstimator | None = None
    rendered: list[dict[str, Any]] = []
    reused_count = 0
    processed_count = 0
    total = len(cuts)
    existing = list((data.get("video") or {}).get("motion_clips") or [])

    for index, cut in enumerate(cuts):
            if cancelled and cancelled():
                raise JobCancelled()
            if only_index is not None and index != only_index:
                for item in existing:
                    item_index = int(item.get("index") if item.get("index") is not None else -1)
                    if item_index == index:
                        rendered.append(dict(item))
                        break
                continue
            photo_name = str(cut.get("photo"))
            photo_info = photos.get(photo_name) or {}
            photo_path = project_dir / "preprocessed" / photo_name
            if not photo_path.is_file():
                notes.append(f"전처리 사진이 없습니다: {photo_name}")
                continue
            card = cards.get(photo_name) or {}
            requested = str(card.get("mode") or "2d")
            mode = str(force_mode or requested)
            intensity = str(card.get("intensity") or "보통")
            speed = normalize_speed(card.get("speed") or intensity)
            motion_style = normalize_motion_style(card.get("motion_style"))
            handheld = bool(card.get("handheld"))
            camera = normalize_camera(
                card.get("camera")
                or pick_auto_camera(
                    index,
                    int(photo_info.get("width") or width),
                    int(photo_info.get("height") or height),
                    float(cut.get("focus_x") if cut.get("focus_x") is not None else photo_info.get("focus_x") or 0.5),
                    float(cut.get("focus_y") if cut.get("focus_y") is not None else photo_info.get("focus_y") or 0.5),
                    str(photo_info.get("focus_method") or "") == "face",
                )
            )
            duration = float(cut.get("duration") or card.get("duration") or 3.0)
            # 한 장 컷은 이어 붙이지 않으므로 전환용 여분 길이를 더하지 않습니다.
            if (not separate_cuts) and index < len(cuts) - 1:
                duration += xfade
            out_name = f"clip_{index:03d}.mp4"
            clip_path = clips_dir / out_name
            prev = previous.get(out_name)
            if (
                reuse
                and only_index is None
                and clip_path.is_file()
                and prev
                and prev.get("photo") == photo_name
                and str(prev.get("intensity") or "보통") == intensity
                and str(prev.get("speed") or prev.get("intensity") or "보통") == speed
                and str(prev.get("motion_style") or "연속 흐름") == motion_style
                and str(prev.get("camera") or camera) == camera
                and bool(prev.get("handheld")) == handheld
                and str(prev.get("mode") or "2d") == mode
                and str(prev.get("engine") or "") == ("parallax_25d" if mode == "25d" else ENGINE_ID)
                and int(prev.get("width") or width) == width
                and int(prev.get("height") or height) == height
            ):
                info = dict(prev)
                info["reused"] = True
                rendered.append(info)
                reused_count += 1
                if progress:
                    progress("motion", index + 1, total, f"{index + 1}번째 컷을 다시 씁니다")
                continue

            focus_x = float(
                cut.get("focus_x") if cut.get("focus_x") is not None else photo_info.get("focus_x") or 0.5
            )
            focus_y = float(
                cut.get("focus_y") if cut.get("focus_y") is not None else photo_info.get("focus_y") or 0.5
            )
            fallback_reason = ""
            if progress:
                label = "AI 생성" if mode == "ai" else "2D 움직임"
                progress("motion", index, total, f"{index + 1}번째 컷을 {label}으로 만듭니다")

            if mode == "ai":
                try:
                    generate_ai_clip(photo_path, clip_path, duration, aspect, width, height)
                    info = {
                        "file": out_name,
                        "motion": "ai_video",
                        "duration": duration,
                    }
                    _append_ai_log(project_dir, f"컷 {index + 1} AI 생성 성공")
                except (AiBridgeError, Exception) as exc:
                    fallback_reason = str(exc) or "AI 생성에 실패했습니다."
                    notes.append(f"{index + 1}번째 컷: {fallback_reason} 2.5D로 바꿨습니다.")
                    _append_ai_log(project_dir, f"컷 {index + 1} AI 실패 → 2.5D 대체")
                    mode = "25d"
                    if progress:
                        progress("motion", index, total, f"{index + 1}번째 컷을 2.5D로 바꿉니다")

            if mode == "25d":
                try:
                    if estimator is None:
                        size, _note = choose_depth_model("small")
                        estimator = DepthEstimator(size)
                    info = render_25d_clip(
                        photo_path,
                        clip_path,
                        duration,
                        focus_x,
                        focus_y,
                        width,
                        height,
                        estimator,
                        "opencv",
                        float(card.get("focus_blur") or 0) > 0,
                        intensity,
                        camera,
                        handheld,
                        depth_strength=float(card.get("depth_strength") if card.get("depth_strength") not in (None, "") else 50),
                        focus_blur=float(card.get("focus_blur") or 0),
                    )
                except Exception as exc:
                    notes.append(f"{index + 1}번째 컷: 2.5D를 만들지 못해 2D로 바꿨습니다.")
                    _append_ai_log(project_dir, f"컷 {index + 1} 2.5D 실패 → 2D")
                    mode = "2d"
                    _ = exc

            if mode == "2d" or (mode != "ai" and mode != "25d"):
                info = render_clip(
                    photo_path,
                    clip_path,
                    duration,
                    focus_x,
                    focus_y,
                    camera,
                    width,
                    height,
                    fit_mode,
                    intensity,
                    handheld,
                    speed=speed,
                    motion_style=motion_style,
                    framing=framing_of(photo_info),
                )
            info["index"] = index
            info["photo"] = photo_name
            info["file"] = out_name
            info["width"] = width
            info["height"] = height
            info["timeline_start"] = cut.get("start")
            info["timeline_end"] = cut.get("end")
            info["requested_mode"] = requested
            info["mode"] = "ai" if requested == "ai" and not fallback_reason else mode
            info["fallback"] = bool(fallback_reason)
            info["fallback_reason"] = fallback_reason
            info["prompt"] = DEFAULT_PROMPT if requested == "ai" else ""
            info["reused"] = False
            info["camera"] = camera
            info["handheld"] = handheld
            info["speed"] = speed
            info["motion_style"] = motion_style
            info["engine"] = "parallax_25d" if mode == "25d" else ENGINE_ID
            rendered.append(info)
            processed_count += 1
            if progress:
                progress("motion", index + 1, total, f"{index + 1}번째 컷을 저장했습니다")

    if estimator is not None:
        estimator.close()

    if only_index is not None:
        merged = {}
        for i, item in enumerate(existing):
            key = int(item.get("index") if item.get("index") is not None else i)
            merged[key] = dict(item)
        for item in rendered:
            key = int(item.get("index") if item.get("index") is not None else 0)
            merged[key] = dict(item)
        rendered = [merged[key] for key in sorted(merged)]

    video = dict(data.get("video") or {})
    video["preset"] = preset["name"]
    video["fit_mode"] = fit_mode
    modes = {str(item.get("mode") or "2d") for item in rendered}
    video["cut_mode"] = "25d" if modes == {"25d"} else ("mixed" if len(modes) > 1 else next(iter(modes), "2d"))
    video["aspect"] = aspect
    video["width"] = width
    video["height"] = height
    video["fps"] = FPS
    video["xfade_sec"] = xfade
    video["transition"] = preset.get("transition")
    video["motion_clips"] = rendered
    if processed_count:
        video["pass1"] = {"done": False, "clips": {}}
        video["pass2"] = {"done": False}
    data["video"] = video
    data["status"] = "motion"
    data["notes"] = notes
    save_project_json(project_dir, data)
    return data
