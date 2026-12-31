"""
영상 후처리 모듈. 일을 1차와 2차로 나눕니다.
하나의 거대한 FFmpeg 명령으로 모든 효과를 한꺼번에 넣지 않습니다.

1차: 컷마다 해상도, 24fps, bt709 색공간, 프리셋 LUT, 비네팅, 필름 입자를 맞춥니다.
     이미 끝난 컷은 project.json 체크포인트를 보고 건너뜁니다.
2차: 음악 마디에 맞춰 xfade로 잇고, 21:9이면 영화 여백을 넣고,
     도입 제목과 마무리 자막을 올립니다.
음향: 배경음악과 효과음을 합친 뒤 loudnorm 으로 -14 LUFS,
     시작과 끝을 페이드합니다. 최종 파일은 output/final.mp4 입니다.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from collections.abc import Callable
from typing import Any

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

from modules.presets import final_canvas, get_preset, output_size, project_aspect
from server.project_store import ROOT_DIR, find_audio, load_project_json, save_project_json

FPS = 24
TARGET_LUFS = -14.0


def _run(cmd: list[str]) -> None:
    """FFmpeg 명령을 실행합니다. 실패하면 이유를 짧게 알립니다."""
    result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-8:]
        raise RuntimeError("FFmpeg 실행이 실패했습니다: " + " | ".join(tail))


def _probe_duration(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(path),
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        return 0.0
    try:
        payload = json.loads(result.stdout or "{}")
        return float(payload.get("format", {}).get("duration") or 0.0)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0.0


def _font(size: int) -> ImageFont.ImageFont:
    for candidate in (
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ):
        path = Path(candidate)
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return ImageFont.load_default()


def _checkpoint_ok(clip_info: dict[str, Any], graded_path: Path, source_path: Path) -> bool:
    """체크포인트가 있고, 결과 파일이 남아 있으면 다시 만들지 않습니다."""
    if not clip_info or not clip_info.get("done"):
        return False
    if not graded_path.is_file() or not source_path.is_file():
        return False
    return True


def pass1_grade_clips(
    project_dir: Path,
    preset_name: str | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """
    1차 후처리: 컷마다 따로 FFmpeg를 실행합니다.
    이미 처리된 컷은 건너뜁니다.
    """
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    video = dict(data.get("video") or {})
    preset = get_preset(preset_name or video.get("preset"))
    aspect = project_aspect(data, preset)
    width, height = output_size(aspect)
    lut_path = Path(preset["lut_path"])
    if not lut_path.is_file():
        raise FileNotFoundError(f"LUT 파일이 없습니다: {lut_path}")

    grain = int(preset.get("grain") or 6)
    vignette = float(preset.get("vignette") or 0.3)
    # vignette 필터는 각도 값이 작을수록 가장자리가 더 어두워집니다.
    angle = max(0.2, 1.2 - vignette)

    clips_dir = project_dir / "clips"
    graded_dir = clips_dir / "graded"
    graded_dir.mkdir(parents=True, exist_ok=True)

    motion_clips = list(video.get("motion_clips") or [])
    if not motion_clips:
        motion_clips = [
            {"file": path.name, "index": i}
            for i, path in enumerate(sorted(clips_dir.glob("clip_*.mp4")))
        ]

    pass1 = dict(video.get("pass1") or {})
    checkpoints = dict(pass1.get("clips") or {})
    skipped = 0
    processed = 0

    lut_escaped = str(lut_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")

    total = len(motion_clips)
    if progress and total:
        progress(0, total, f"{total}장 중 색을 맞출 컷을 준비하는 중입니다")

    for step, item in enumerate(motion_clips, start=1):
        if cancelled and cancelled():
            raise RuntimeError("cancelled")
        name = item.get("file")
        source = clips_dir / str(name)
        graded = graded_dir / str(name)
        previous = checkpoints.get(str(name)) or {}
        if progress:
            progress(step - 1, total, f"{total}장 중 {step}번째 컷의 색을 맞추는 중입니다")
        if _checkpoint_ok(previous, graded, source):
            skipped += 1
            if progress:
                progress(step, total, f"{total}장 중 {step}번째 컷은 이미 색을 맞춰 두었습니다")
            continue
        if not source.is_file():
            continue
        # 컷 하나만 처리하는 짧은 명령입니다.
        look = ""
        if not item.get("look_applied"):
            look = f"vignette=angle={angle:.3f},noise=alls={grain}:allf=t,"
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
            f"fps={FPS},"
            f"lut3d=file='{lut_escaped}',"
            f"{look}"
            f"format=yuv420p"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            str(graded),
        ]
        _run(cmd)
        checkpoints[str(name)] = {
            "done": True,
            "graded": f"clips/graded/{name}",
            "preset": preset["name"],
        }
        processed += 1
        if progress:
            progress(step, total, f"{total}장 중 {step}번째 컷의 색을 맞췄습니다")
        # 컷 하나가 끝날 때마다 저장해, 중간에 멈춰도 이어서 할 수 있습니다.
        pass1["clips"] = checkpoints
        pass1["skipped"] = skipped
        pass1["processed"] = processed
        video["pass1"] = pass1
        data["video"] = video
        save_project_json(project_dir, data)

    pass1["done"] = processed + skipped == len(motion_clips) and len(motion_clips) > 0
    pass1["skipped"] = skipped
    pass1["processed"] = processed
    pass1["clips"] = checkpoints
    pass1["preset"] = preset["name"]
    video["pass1"] = pass1
    video["preset"] = preset["name"]
    data["video"] = video
    # 이미 최종 영상이 있으면 상태를 되돌리지 않습니다.
    if not (video.get("pass2") or {}).get("done"):
        data["status"] = "graded"
    save_project_json(project_dir, data)
    return data


def _make_title_png(path: Path, text: str, width: int, height: int, y_ratio: float) -> None:
    """제목·자막용 투명 그림을 만듭니다. 이 FFmpeg에는 drawtext 필터가 없습니다."""
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font = _font(54 if height >= 1000 else 42)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x = (width - text_w) // 2
    y = int(height * y_ratio) - text_h // 2
    # 읽기 쉽게 어두운 테두리
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2)):
        draw.text((x + dx, y + dy), text, font=font, fill=(0, 0, 0, 180))
    draw.text((x, y), text, font=font, fill=(255, 255, 255, 235))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def _xfade_assemble(graded_files: list[Path], out_path: Path, transition: str, xfade: float) -> float:
    """색보정이 끝난 컷을 xfade로 잇습니다. 영상만 다룹니다."""
    if not graded_files:
        raise RuntimeError("이어 붙일 컷이 없습니다.")
    if len(graded_files) == 1:
        _run(["ffmpeg", "-y", "-i", str(graded_files[0]), "-c", "copy", str(out_path)])
        return _probe_duration(out_path)

    durations = [_probe_duration(path) for path in graded_files]
    cmd: list[str] = ["ffmpeg", "-y"]
    for path in graded_files:
        cmd.extend(["-i", str(path)])

    filters: list[str] = []
    last_label = "[0:v]"
    timeline = durations[0]
    for i in range(1, len(graded_files)):
        offset = max(0.0, timeline - xfade)
        out_label = f"[v{i}]"
        filters.append(
            f"{last_label}[{i}:v]xfade=transition={transition}:duration={xfade:.3f}:offset={offset:.3f}{out_label}"
        )
        last_label = out_label
        timeline = timeline + durations[i] - xfade

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            last_label,
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-r",
            str(FPS),
            str(out_path),
        ]
    )
    _run(cmd)
    return _probe_duration(out_path)


def _apply_titles_and_letterbox(
    src: Path,
    dst: Path,
    title_png: Path,
    outro_png: Path | None,
    aspect: str,
    duration: float,
) -> None:
    """21:9 여백과 도입 제목을 올립니다. 마무리 문구가 있을 때만 끝에 자막을 넣습니다."""
    intro_end = min(3.0, max(1.2, duration * 0.12))
    outro_start = max(0.0, duration - min(3.0, max(1.2, duration * 0.12)))
    filters = []
    canvas_w, canvas_h = final_canvas(aspect)
    if aspect == "21:9":
        # 영화처럼 위아래 검은 여백을 넣어 16:9 화면 안에 21:9를 둡니다.
        base = f"[0:v]pad={canvas_w}:{canvas_h}:0:(oh-ih)/2:black[base]"
    elif aspect == "9:16":
        base = f"[0:v]scale={canvas_w}:{canvas_h}[base]"
    else:
        base = f"[0:v]scale={canvas_w}:{canvas_h}[base]"
    filters.append(base)
    filters.append(
        f"[base][1:v]overlay=0:0:enable='between(t,0,{intro_end:.3f})'[titled]"
    )
    if outro_png is not None:
        filters.append(
            f"[titled][2:v]overlay=0:0:enable='between(t,{outro_start:.3f},{duration:.3f})'[vout]"
        )
    else:
        filters.append("[titled]copy[vout]")
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-i",
        str(title_png),
    ]
    if outro_png is not None:
        cmd.extend(["-i", str(outro_png)])
    cmd.extend([
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        str(dst),
    ])
    _run(cmd)
    _ = canvas_h  # 화면 높이 설명용. 실제 값은 필터 안에 있습니다.


def _mix_audio(project_dir: Path, duration: float, cut_starts: list[float]) -> Path:
    """배경음악과 전환 효과음을 합칩니다."""
    audio_path = find_audio(project_dir)
    work = project_dir / "output"
    work.mkdir(parents=True, exist_ok=True)
    mixed_wav = work / "mixed.wav"
    if audio_path is None:
        # 음악이 없으면 무음으로 길이만 맞춥니다.
        silent = np.zeros((max(1, int(round(duration * 48000))), 2), dtype=np.float32)
        sf.write(str(mixed_wav), silent, 48000)
        return mixed_wav

    bgm, sr = sf.read(str(audio_path), always_2d=True)
    # 모노/스테레오를 스테레오로 맞춥니다.
    if bgm.shape[1] == 1:
        bgm = np.repeat(bgm, 2, axis=1)
    target_len = int(round(duration * sr))
    if len(bgm) < target_len:
        pad = np.zeros((target_len - len(bgm), 2), dtype=bgm.dtype)
        bgm = np.vstack([bgm, pad])
    else:
        bgm = bgm[:target_len]

    sfx_path = ROOT_DIR / "assets" / "sfx" / "transition.wav"
    if sfx_path.is_file():
        sfx, sfx_sr = sf.read(str(sfx_path), always_2d=True)
        if sfx_sr != sr:
            # 효과음 샘플레이트가 다르면 길이를 비율로 맞춥니다.
            ratio = sr / float(sfx_sr)
            new_len = max(1, int(round(len(sfx) * ratio)))
            idx = np.clip((np.arange(new_len) / ratio).astype(int), 0, len(sfx) - 1)
            sfx = sfx[idx]
        if sfx.shape[1] == 1:
            sfx = np.repeat(sfx, 2, axis=1)
        for start in cut_starts[1:]:
            pos = int(round(float(start) * sr))
            end = min(len(bgm), pos + len(sfx))
            if pos < 0 or pos >= len(bgm):
                continue
            bgm[pos:end] += sfx[: end - pos] * 0.55

    peak = float(np.max(np.abs(bgm))) or 1.0
    if peak > 0.98:
        bgm = bgm * (0.98 / peak)
    sf.write(str(mixed_wav), bgm.astype(np.float32), sr)
    return mixed_wav


def _measure_loudnorm(path: Path, prefilter: str) -> dict[str, str]:
    """loudnorm 1차로 현재 소리 크기를 잽니다."""
    af = f"{prefilter},loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:print_format=json"
    result = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", af, "-f", "null", "-"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    text = result.stderr or ""
    start = text.rfind("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return {}
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {}
    return {key: str(value) for key, value in payload.items()}


def _loudnorm_and_fade(src_wav: Path, dst_wav: Path, duration: float) -> None:
    """
    소리 크기를 -14 LUFS로 맞추고, 시작·끝을 부드럽게 줄입니다.
    클릭처럼 순간 피크만 큰 소리는 먼저 피크를 낮춰야 목표 크기에 다가갈 수 있습니다.
    """
    fade_in = 0.8
    fade_out = 1.2
    fade_out_start = max(0.0, duration - fade_out)
    # 피크를 낮추고 전체를 조금 키운 뒤 loudnorm 을 두 번 적용합니다.
    prefilter = "alimiter=limit=0.22:level=false,volume=8dB"
    measured = _measure_loudnorm(src_wav, prefilter)
    if measured.get("input_i"):
        loud = (
            f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:"
            f"measured_I={measured.get('input_i')}:"
            f"measured_TP={measured.get('input_tp')}:"
            f"measured_LRA={measured.get('input_lra')}:"
            f"measured_thresh={measured.get('input_thresh')}:"
            f"offset={measured.get('target_offset')}:"
            f"linear=true"
        )
    else:
        loud = f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11"
    af = (
        f"{prefilter},{loud},"
        f"afade=t=in:st=0:d={fade_in},"
        f"afade=t=out:st={fade_out_start:.3f}:d={fade_out}"
    )
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src_wav),
            "-af",
            af,
            "-ar",
            "48000",
            str(dst_wav),
        ]
    )


def pass2_assemble(project_dir: Path, preset_name: str | None = None) -> dict[str, Any]:
    """
    2차 후처리: xfade 연결, 여백, 제목·자막.
    음향 합치기와 최종 파일 쓰기도 여기서 순서대로 진행합니다.
    각 단계는 별도 FFmpeg 명령입니다.
    """
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    video = dict(data.get("video") or {})
    preset = get_preset(preset_name or video.get("preset"))
    aspect = project_aspect(data, preset)
    canvas_w, canvas_h = final_canvas(aspect)
    xfade = float(video.get("xfade_sec") or preset.get("xfade_sec") or 0.6)
    transition = str(video.get("transition") or preset.get("transition") or "fade")

    graded_dir = project_dir / "clips" / "graded"
    motion_clips = list(video.get("motion_clips") or [])
    graded_files = [graded_dir / str(item.get("file")) for item in motion_clips]
    graded_files = [path for path in graded_files if path.is_file()]
    if not graded_files:
        raise RuntimeError("1차 색보정이 끝난 컷이 없습니다. 먼저 pass1을 실행하세요.")

    output_dir = project_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    assembled = output_dir / "assembled.mp4"
    titled = output_dir / "titled.mp4"

    assembled_duration = _xfade_assemble(graded_files, assembled, transition, xfade)

    # 제목 그림은 최종 화면 크기에 맞춥니다. 21:9는 여백을 포함한 1920x1080입니다.
    title_png = output_dir / "title.png"
    story = data.get("storyboard") or {}
    title_text = str(story.get("intro_title") or data.get("name") or "SmartPIC")
    outro_text = str(story.get("outro_text") or "").strip()
    _make_title_png(title_png, title_text, canvas_w, canvas_h, 0.18)
    outro_png = None
    if outro_text:
        outro_png = output_dir / "outro.png"
        _make_title_png(outro_png, outro_text, canvas_w, canvas_h, 0.82)
    _apply_titles_and_letterbox(assembled, titled, title_png, outro_png, aspect, assembled_duration)

    music_duration = float((data.get("audio") or {}).get("duration_sec") or assembled_duration)
    target_duration = min(assembled_duration, music_duration) if music_duration else assembled_duration
    cut_starts = [float(cut.get("start") or 0.0) for cut in ((data.get("audio") or {}).get("cuts") or [])]
    mixed = _mix_audio(project_dir, target_duration, cut_starts)
    normalized = output_dir / "final_audio.wav"
    if find_audio(project_dir) is None:
        # 음악이 없으면 무음을 그대로 쓰고, 소리 크기 맞추기는 건너뜁니다.
        shutil.copyfile(mixed, normalized)
    else:
        _loudnorm_and_fade(mixed, normalized, target_duration)

    final_path = output_dir / "final.mp4"
    # 영상과 소리를 마지막에 한 번만 합칩니다.
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(titled),
            "-i",
            str(normalized),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(final_path),
        ]
    )

    video["pass2"] = {
        "done": True,
        "assembled": "output/assembled.mp4",
        "final": "output/final.mp4",
        "duration_sec": round(_probe_duration(final_path), 3),
        "transition": transition,
        "aspect": aspect,
    }
    video["final_mp4"] = "output/final.mp4"
    data["video"] = video
    data["status"] = "rendered"
    save_project_json(project_dir, data)
    return data


def render_video(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    cut_mode: str | None = None,
    depth_model: str | None = None,
    inpaint_mode: str = "opencv",
    virtual_focus: bool = False,
) -> dict[str, Any]:
    """움직임 → 1차 색보정 → 2차 연결과 음향까지 진행합니다."""
    from modules.depth_25d import render_project_clips_25d
    from modules.motion_2d import render_project_clips
    from server.project_store import load_project_json, save_project_json

    data = load_project_json(project_dir)
    saved = str((data.get("video") or {}).get("cut_mode") or "2d")
    requested = (cut_mode or "").strip().lower()
    if requested in {"25d", "2.5d", "depth"}:
        mode = "25d"
    elif requested in {"2d"}:
        mode = "2d"
    else:
        mode = "25d" if saved in {"25d", "2.5d"} else "2d"
    video = dict(data.get("video") or {})
    video["cut_mode"] = mode
    data["video"] = video
    save_project_json(project_dir, data)

    if mode == "25d":
        render_project_clips_25d(
            project_dir,
            preset_name=preset_name,
            fit_mode=fit_mode,
            depth_model=depth_model,
            inpaint_mode=inpaint_mode,
            virtual_focus=virtual_focus,
        )
    else:
        render_project_clips(project_dir, preset_name=preset_name, fit_mode=fit_mode)
    pass1_grade_clips(project_dir, preset_name=preset_name)
    return pass2_assemble(project_dir, preset_name=preset_name)
