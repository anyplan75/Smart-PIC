"""
스토리보드에 적힌 사진별 설정으로 컷을 만듭니다.

각 사진마다 2D 또는 2.5D, 움직임 강도(미세/보통)를 따로 고를 수 있습니다.
AI 생성은 아직 실제 호출을 하지 않습니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from modules.depth_25d import DepthEstimator, choose_depth_model, lama_status, render_25d_clip
from modules.motion_2d import FPS, MOTIONS, render_clip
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


def render_storyboard_clips(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    reuse: bool = True,
    progress: ProgressFn | None = None,
    cancelled: CancelFn | None = None,
) -> dict[str, Any]:
    """사진 카드 설정대로 clips/ 조각을 만듭니다."""
    project_dir = Path(project_dir)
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
    inpaint_mode = str(story.get("inpaint") or "opencv")
    virtual_focus = bool(story.get("virtual_focus"))

    previous = {
        item.get("file"): item
        for item in ((data.get("video") or {}).get("motion_clips") or [])
    }
    clips_dir = project_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    need_depth = False
    for cut in cuts:
        card = cards.get(str(cut.get("photo"))) or {}
        if str(card.get("mode") or "2d") == "25d":
            need_depth = True
            break

    estimator: DepthEstimator | None = None
    size = "small"
    size_note = ""
    if need_depth:
        size, size_note = choose_depth_model(str(story.get("depth_model") or "small"))

    rendered: list[dict[str, Any]] = []
    reused_count = 0
    processed_count = 0
    total = len(cuts)

    try:
        for index, cut in enumerate(cuts):
            if cancelled and cancelled():
                raise JobCancelled()
            photo_name = str(cut.get("photo"))
            photo_info = photos.get(photo_name) or {}
            photo_path = project_dir / "preprocessed" / photo_name
            if not photo_path.is_file():
                notes.append(f"전처리 사진이 없습니다: {photo_name}")
                continue
            card = cards.get(photo_name) or {}
            mode = str(card.get("mode") or "2d")
            if mode == "ai":
                notes.append("AI 생성은 아직 준비되지 않아 2D 기본으로 만들었습니다.")
                mode = "2d"
            intensity = str(card.get("intensity") or "보통")
            duration = float(cut.get("duration") or 3.0)
            if index < len(cuts) - 1:
                duration += xfade
            out_name = f"clip_{index:03d}.mp4"
            clip_path = clips_dir / out_name
            prev = previous.get(out_name)
            wanted_motion = "parallax_25d" if mode == "25d" else None
            if (
                reuse
                and clip_path.is_file()
                and prev
                and prev.get("photo") == photo_name
                and str(prev.get("intensity") or "보통") == intensity
                and (
                    (mode == "25d" and prev.get("motion") == "parallax_25d")
                    or (mode != "25d" and prev.get("motion") != "parallax_25d")
                )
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
            if progress:
                label = "2.5D 입체" if mode == "25d" else "2D 기본"
                progress("motion", index, total, f"{index + 1}번째 컷을 {label}으로 만듭니다")

            if mode == "25d":
                if estimator is None:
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
                    inpaint_mode,
                    virtual_focus,
                    intensity,
                )
            else:
                motion = MOTIONS[index % len(MOTIONS)]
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
                    intensity,
                )
            info["index"] = index
            info["photo"] = photo_name
            info["width"] = width
            info["height"] = height
            info["timeline_start"] = cut.get("start")
            info["timeline_end"] = cut.get("end")
            info["mode"] = mode
            info["reused"] = False
            if wanted_motion:
                info["motion"] = wanted_motion
            rendered.append(info)
            processed_count += 1
            if progress:
                progress("motion", index + 1, total, f"{index + 1}번째 컷을 저장했습니다")
    finally:
        if estimator is not None:
            estimator.close()

    video = dict(data.get("video") or {})
    video["preset"] = preset["name"]
    video["fit_mode"] = fit_mode
    modes = {str(item.get("mode") or "2d") for item in rendered}
    video["cut_mode"] = "25d" if modes == {"25d"} else ("mixed" if "25d" in modes else "2d")
    video["aspect"] = aspect
    video["width"] = width
    video["height"] = height
    video["fps"] = FPS
    video["xfade_sec"] = xfade
    video["transition"] = preset.get("transition")
    video["motion_clips"] = rendered
    if need_depth:
        lama_ok, lama_note = lama_status()
        video["depth"] = {
            "model_size": size,
            "model_note": size_note,
            "lama_available": lama_ok,
            "lama_note": lama_note,
            "reused": reused_count,
            "processed": processed_count,
        }
    if processed_count:
        video["pass1"] = {"done": False, "clips": {}}
        video["pass2"] = {"done": False}
    data["video"] = video
    data["status"] = "motion"
    if size_note:
        notes.append(size_note)
    data["notes"] = notes
    save_project_json(project_dir, data)
    return data
