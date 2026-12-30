"""
음악 분석 모듈.

하는 일:
1. librosa로 길이, BPM, 강한 마디(다운비트) 시점, 에너지 곡선을 구합니다.
2. 사진 수와 음악 길이에 맞춰 컷 길이를 나눕니다. 기본은 컷당 2.5초~6.0초입니다.
3. 장면이 바뀌는 지점을 가장 가까운 강한 마디에 맞춥니다.
4. 도입(느림) → 절정(빠름) → 마무리(느림)에 따라 컷 길이를 가감합니다.
5. 사진이 너무 많아 2.5~6초와 음악 길이를 동시에 지킬 수 없으면
   가능한 범위와 이유를 project.json에 적고, 프로그램은 멈추지 않습니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import librosa
import numpy as np

from server.project_store import find_audio, load_project_json, save_project_json

CUT_MIN = 2.5
CUT_MAX = 6.0


def _as_float(value: Any) -> float:
    """librosa가 배열로 돌려주는 BPM을 숫자 하나로 바꿉니다."""
    array = np.atleast_1d(value)
    if array.size == 0:
        return 0.0
    return float(array[0])


def _energy_curve(y: np.ndarray, sr: int, points: int = 40) -> list[dict[str, float]]:
    """음악을 여러 칸으로 나눠 각 칸의 에너지(소리 크기)를 기록합니다."""
    if y.size == 0:
        return []
    rms = librosa.feature.rms(y=y)[0]
    if rms.size == 0:
        return []
    times = librosa.times_like(rms, sr=sr)
    duration = float(times[-1]) if times.size else 0.0
    if duration <= 0:
        duration = float(len(y) / float(sr))
    curve: list[dict[str, float]] = []
    for i in range(points):
        t = duration * (i / max(1, points - 1))
        # 가장 가까운 칸의 에너지
        idx = int(np.argmin(np.abs(times - t))) if times.size else 0
        energy = float(rms[idx]) if rms.size else 0.0
        curve.append({"t": round(t, 3), "energy": round(energy, 5)})
    # 0~1로 보기 쉽게 한 번 더 정규화한 값도 같이 둡니다.
    peak = max((item["energy"] for item in curve), default=0.0) or 1.0
    for item in curve:
        item["energy_norm"] = round(item["energy"] / peak, 4)
    return curve


def _estimate_downbeats(
    y: np.ndarray, sr: int, beat_times: np.ndarray, onset_env: np.ndarray
) -> list[float]:
    """
    강한 마디(다운비트)를 추정합니다.
    보통 4박이 한 마디이므로, 박자 중 4개마다 하나를 고르되
    소리의 시작이 가장 센 박을 마디의 첫 박으로 봅니다.
    """
    if beat_times.size == 0:
        # 박자를 못 찾으면 소리 시작이 센 지점을 마디로 씁니다.
        peaks = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, units="time")
        return [round(float(t), 3) for t in peaks]

    hop = 512
    beat_frames = librosa.time_to_frames(beat_times, sr=sr, hop_length=hop)
    strengths = []
    for frame in beat_frames:
        frame = int(frame)
        if 0 <= frame < len(onset_env):
            strengths.append(float(onset_env[frame]))
        else:
            strengths.append(0.0)
    strengths_arr = np.array(strengths, dtype=np.float32)

    best_phase = 0
    best_score = -1.0
    for phase in range(4):
        chosen = strengths_arr[phase::4]
        score = float(np.mean(chosen)) if chosen.size else 0.0
        if score > best_score:
            best_score = score
            best_phase = phase

    downbeats = [float(t) for t in beat_times[best_phase::4]]
    # 박자 검출이 도입부를 놓쳐도, 마디 간격으로 앞뒤를 채워 전환점을 맞출 수 있게 합니다.
    filled = _fill_downbeat_grid(downbeats, beat_times, float(len(y) / float(sr)))
    return [round(t, 3) for t in filled]


def _fill_downbeat_grid(
    downbeats: list[float], beat_times: np.ndarray, duration: float
) -> list[float]:
    """찾은 다운비트를 일정한 마디 간격의 격자로 앞뒤까지 늘립니다."""
    if duration <= 0:
        return downbeats
    bar = None
    if len(downbeats) >= 2:
        gaps = np.diff(np.array(downbeats, dtype=np.float64))
        bar = float(np.median(gaps))
    elif beat_times.size >= 2:
        bar = float(np.median(np.diff(beat_times))) * 4.0
    if not bar or bar < 0.4:
        return downbeats

    phase = downbeats[0] if downbeats else 0.0
    # 첫 마디가 너무 뒤에 있으면 같은 간격으로 0초 근처까지 되돌립니다.
    while phase - bar >= -0.02:
        phase -= bar
    if phase < 0:
        phase = 0.0

    grid: list[float] = []
    t = phase
    while t <= duration + 0.02:
        grid.append(float(t))
        t += bar
    return grid or downbeats


def _section_for_time(t: float, duration: float) -> str:
    """시각이 도입/절정/마무리 중 어디인지 나눕니다."""
    if duration <= 0:
        return "climax"
    ratio = t / duration
    if ratio < 0.20:
        return "intro"
    if ratio > 0.80:
        return "outro"
    return "climax"


def _section_weight(section: str) -> float:
    """느린 구간은 컷을 길게, 빠른 구간은 컷을 짧게 하기 위한 가중치."""
    if section == "intro":
        return 1.25
    if section == "outro":
        return 1.20
    return 0.80


def _energy_at(curve: list[dict[str, float]], t: float) -> float:
    if not curve:
        return 0.5
    nearest = min(curve, key=lambda item: abs(item["t"] - t))
    return float(nearest.get("energy_norm", 0.5))


def _feasible_bounds(
    photo_count: int,
    duration: float,
    cut_min: float = CUT_MIN,
    cut_max: float = CUT_MAX,
) -> dict[str, Any]:
    """
    사진 수와 음악 길이로 2.5~6초 규칙을 지킬 수 있는지 계산합니다.
    """
    if photo_count <= 0:
        return {
            "feasible": False,
            "reason": "사진이 없어 컷을 나눌 수 없습니다.",
            "possible_min_cut": 0.0,
            "possible_max_cut": 0.0,
            "equal_cut": 0.0,
        }
    equal = duration / float(photo_count)
    min_needed = photo_count * cut_min
    max_needed = photo_count * cut_max
    if duration + 1e-6 < min_needed:
        return {
            "feasible": False,
            "reason": (
                f"사진 {photo_count}장을 컷당 최소 {cut_min}초로 보여 주려면 "
                f"음악이 최소 {min_needed:.1f}초 필요하지만, 실제 길이는 {duration:.1f}초입니다. "
                f"그래서 컷을 {equal:.2f}초 근처로 줄여 음악 길이에 맞춥니다."
            ),
            "possible_min_cut": round(max(0.2, duration / photo_count * 0.85), 3),
            "possible_max_cut": round(min(cut_max, duration), 3),
            "equal_cut": round(equal, 3),
        }
    if duration - 1e-6 > max_needed:
        return {
            "feasible": False,
            "reason": (
                f"사진 {photo_count}장을 컷당 최대 {cut_max}초로만 보여 주면 "
                f"음악 {max_needed:.1f}초까지만 채울 수 있는데, 실제 길이는 {duration:.1f}초입니다. "
                f"그래서 컷을 {equal:.2f}초 근처로 늘려 음악 전체를 채웁니다."
            ),
            "possible_min_cut": round(cut_min, 3),
            "possible_max_cut": round(equal * 1.15, 3),
            "equal_cut": round(equal, 3),
        }
    return {
        "feasible": True,
        "reason": f"사진 수와 음악 길이가 컷당 {cut_min}~{cut_max}초 규칙 안에 들어갑니다.",
        "possible_min_cut": cut_min,
        "possible_max_cut": cut_max,
        "equal_cut": round(equal, 3),
    }


def _allocate_durations(
    photo_count: int,
    duration: float,
    curve: list[dict[str, float]],
    bounds: dict[str, Any],
) -> list[float]:
    """도입은 길게, 절정은 짧게, 마무리는 다시 길게 컷 길이를 나눕니다."""
    if photo_count <= 0 or duration <= 0:
        return []

    equal = duration / float(photo_count)
    weights: list[float] = []
    for i in range(photo_count):
        # 이 사진이 놓일 대략의 시각
        mid = (i + 0.5) * equal
        section = _section_for_time(mid, duration)
        weight = _section_weight(section)
        energy = _energy_at(curve, mid)
        # 절정 구간에서는 에너지가 클수록 더 짧게
        if section == "climax":
            weight *= 1.05 - 0.25 * energy
        weights.append(max(0.15, weight))

    total_w = sum(weights) or 1.0
    raw = [duration * (w / total_w) for w in weights]

    lo = float(bounds["possible_min_cut"])
    hi = float(bounds["possible_max_cut"])
    # 가능한 범위 안으로 한 번 자른 뒤, 합이 음악 길이가 되도록 다시 맞춥니다.
    clipped = [min(hi, max(lo, value)) for value in raw]
    scale = duration / (sum(clipped) or 1.0)
    adjusted = [value * scale for value in clipped]

    # 마지막 컷에서 반올림 오차를 흡수합니다.
    drift = duration - sum(adjusted)
    adjusted[-1] = max(0.05, adjusted[-1] + drift)
    return adjusted


def _snap_boundaries(
    durations: list[float],
    duration: float,
    downbeats: list[float],
    bounds: dict[str, Any],
) -> list[float]:
    """장면이 바뀌는 시각을 가장 가까운 강한 마디로 옮깁니다."""
    if not durations:
        return [0.0, duration]

    lo = float(bounds["possible_min_cut"])
    # 마디에 붙일 때 너무 짧아지지 않도록, 가능한 최소의 80%는 지킵니다.
    min_keep = max(0.15, lo * 0.8)

    cuts = [0.0]
    elapsed = 0.0
    remaining_photos = len(durations)
    for index, cut_len in enumerate(durations[:-1]):
        elapsed += cut_len
        remaining_photos -= 1
        target = elapsed
        chosen = target
        if downbeats:
            nearest = min(downbeats, key=lambda beat: abs(beat - target))
            # 너무 먼 마디로는 옮기지 않습니다.
            if abs(nearest - target) <= 0.85:
                prev = cuts[-1]
                # 남은 사진들이 최소 길이를 가질 자리
                latest = duration - remaining_photos * min_keep
                earliest = prev + min_keep
                if earliest <= nearest <= latest:
                    chosen = nearest
        # 항상 앞으로만 가게 합니다.
        if chosen <= cuts[-1] + 0.05:
            chosen = min(duration - remaining_photos * min_keep, cuts[-1] + max(min_keep, cut_len))
        cuts.append(float(chosen))
        elapsed = chosen

    cuts.append(float(duration))
    return cuts


def analyze_project(project_dir: Path) -> dict[str, Any]:
    """
    프로젝트 음악을 분석하고, 사진별 컷 시간을 project.json과 output/timeline.json에 적습니다.
    음악이나 사진이 없어도 죽지 않고 이유를 남깁니다.
    """
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    notes: list[str] = list(data.get("notes") or [])
    photos = list(data.get("photos") or [])
    audio_path = find_audio(project_dir)

    settings = data.get("settings") or {}
    cut_min = float(settings.get("cut_min_sec") or CUT_MIN)
    cut_max = float(settings.get("cut_max_sec") or CUT_MAX)

    if audio_path is None:
        cuts: list[dict[str, Any]] = []
        start = 0.0
        for index, photo in enumerate(photos):
            end = start + 3.0
            cuts.append(
                {
                    "index": index,
                    "photo": photo.get("preprocessed_name") or photo.get("raw_name"),
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "duration": 3.0,
                    "section": "body",
                    "focus_x": photo.get("focus_x"),
                    "focus_y": photo.get("focus_y"),
                }
            )
            start = end
        data["audio"] = {
            "ok": False,
            "reason": "audio/ 폴더에 음악 파일이 없습니다.",
            "duration_sec": round(start, 3),
            "cuts": cuts,
        }
        notes.append("음악이 없어 사진마다 3초씩 보여 줍니다.")
        data["notes"] = _unique_notes(notes)
        data["status"] = data.get("status") or "preprocessed"
        save_project_json(project_dir, data)
        output_dir = project_dir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
        import json

        with (output_dir / "timeline.json").open("w", encoding="utf-8") as handle:
            json.dump(
                {
                    "project_id": data.get("project_id"),
                    "duration_sec": data["audio"]["duration_sec"],
                    "bpm": 0,
                    "cuts": cuts,
                    "timing_constraints": {"reason": "음악 없음"},
                },
                handle,
                ensure_ascii=False,
                indent=2,
            )
        return data

    try:
        y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
    except Exception as exc:
        data["audio"] = {
            "ok": False,
            "reason": f"음악 파일을 읽지 못했습니다: {type(exc).__name__}",
            "file": str(audio_path.name),
        }
        notes.append(data["audio"]["reason"])
        data["notes"] = _unique_notes(notes)
        save_project_json(project_dir, data)
        return data

    duration = float(librosa.get_duration(y=y, sr=sr))
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, onset_envelope=onset_env)
    bpm = _as_float(tempo)
    beat_times = librosa.frames_to_time(beat_frames, sr=sr)
    downbeats = _estimate_downbeats(y, sr, np.asarray(beat_times), onset_env)
    curve = _energy_curve(y, sr)

    photo_count = len(photos)
    bounds = _feasible_bounds(photo_count, duration, cut_min, cut_max)
    durations = _allocate_durations(photo_count, duration, curve, bounds)
    boundaries = _snap_boundaries(durations, duration, downbeats, bounds)

    cuts: list[dict[str, Any]] = []
    for i, photo in enumerate(photos):
        start = boundaries[i] if i < len(boundaries) else 0.0
        end = boundaries[i + 1] if i + 1 < len(boundaries) else duration
        if end < start:
            end = start
        mid = (start + end) / 2.0
        cuts.append(
            {
                "index": i,
                "photo": photo.get("preprocessed_name") or photo.get("raw_name"),
                "start": round(float(start), 3),
                "end": round(float(end), 3),
                "duration": round(float(end - start), 3),
                "section": _section_for_time(mid, duration),
                "focus_x": photo.get("focus_x"),
                "focus_y": photo.get("focus_y"),
            }
        )

    if not bounds["feasible"]:
        notes.append(bounds["reason"])

    audio_info = {
        "ok": True,
        "file": f"audio/{audio_path.name}",
        "duration_sec": round(duration, 3),
        "sample_rate": int(sr),
        "bpm": round(bpm, 2),
        "beat_count": int(len(beat_times)),
        "downbeats_sec": downbeats,
        "energy_curve": curve,
        "cuts": cuts,
        "timing_constraints": {
            "requested_min": cut_min,
            "requested_max": cut_max,
            "feasible": bounds["feasible"],
            "reason": bounds["reason"],
            "possible_range": {
                "min_cut": bounds["possible_min_cut"],
                "max_cut": bounds["possible_max_cut"],
            },
            "equal_cut_sec": bounds["equal_cut"],
            "photo_count": photo_count,
        },
    }
    data["audio"] = audio_info
    data["status"] = "analyzed"
    data["notes"] = _unique_notes(notes)
    save_project_json(project_dir, data)

    # 최종 결과물 폴더에 타임라인 초안을 남깁니다. (영상 합성은 다음 단계)
    output_dir = project_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    timeline_path = output_dir / "timeline.json"
    import json

    with timeline_path.open("w", encoding="utf-8") as handle:
        json.dump(
            {
                "project_id": data.get("project_id"),
                "duration_sec": audio_info["duration_sec"],
                "bpm": audio_info["bpm"],
                "cuts": cuts,
                "timing_constraints": audio_info["timing_constraints"],
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )
    return data


def _unique_notes(notes: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for note in notes:
        if note and note not in seen:
            seen.add(note)
            result.append(note)
    return result
