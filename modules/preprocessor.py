"""
사진 전처리 모듈.

하는 일:
1. EXIF 방향 정보를 보고 사진을 바른 방향(정방향)으로 돌립니다.
2. DateTimeOriginal(촬영 시각) 순으로 정렬합니다. 시각이 없으면 파일명 순입니다.
3. 긴 변이 2560픽셀보다 크면 줄여서 preprocessed/ 에 저장합니다.
4. 얼굴이 있으면 얼굴 중심을, 없으면 주요 피사체(대비·중심)를 찾아
   focus_x, focus_y (0~1, 왼쪽 위가 0)를 project.json에 적습니다.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps, ExifTags

from server.project_store import (
    IMAGE_EXTS,
    ROOT_DIR,
    load_project_json,
    save_project_json,
)

# EXIF 태그 번호
_DATETIME_ORIGINAL = 36867
_ORIENTATION = 274

# YuNet 얼굴 검출 모델 위치
YUNET_MODEL = ROOT_DIR / "models" / "face_detection_yunet_2023mar.onnx"

# 긴 변 최대 길이
MAX_LONG_SIDE = 2560


def _exif_dict(image: Image.Image) -> dict[int, Any]:
    """사진 속 숨은 정보(EXIF)를 번호 → 값 사전으로 바꿉니다."""
    try:
        exif = image.getexif()
    except Exception:
        return {}
    if not exif:
        return {}
    data = dict(exif)
    # DateTimeOriginal 은 IFD 안에 들어 있는 경우가 많습니다.
    try:
        ifd = exif.get_ifd(ExifTags.IFD.Exif)
        if ifd:
            data.update(ifd)
    except Exception:
        pass
    return data


def read_datetime_original(path: Path) -> str | None:
    """촬영 시각 문자열을 읽습니다. 예: '2026:12:30 10:00:01'"""
    try:
        with Image.open(path) as image:
            value = _exif_dict(image).get(_DATETIME_ORIGINAL)
    except Exception:
        return None
    if not value:
        return None
    text = str(value).strip()
    return text or None


def _parse_exif_datetime(text: str) -> datetime | None:
    """EXIF 시각 문자열을 날짜 값으로 바꿉니다."""
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def sort_photo_paths(paths: list[Path]) -> list[tuple[Path, str | None, str]]:
    """
    사진을 정렬합니다.
    - 촬영 시각이 있는 사진: 시각이 빠른 순
    - 촬영 시각이 없는 사진: 그 뒤에 파일명 순
    돌려주는 값: (경로, 촬영시각 또는 None, 정렬에 쓴 방법)
    """
    decorated: list[tuple[int, datetime | str, str, Path, str | None]] = []
    for path in paths:
        dt_text = read_datetime_original(path)
        parsed = _parse_exif_datetime(dt_text) if dt_text else None
        if parsed is not None:
            decorated.append((0, parsed, path.name.lower(), path, dt_text))
        else:
            decorated.append((1, path.name.lower(), path.name.lower(), path, None))
    decorated.sort(key=lambda item: (item[0], item[1], item[2]))
    result: list[tuple[Path, str | None, str]] = []
    for group, _key, _name, path, dt_text in decorated:
        method = "datetime_original" if group == 0 else "filename"
        result.append((path, dt_text, method))
    return result


def _resize_long_side(image: Image.Image, max_long: int) -> tuple[Image.Image, bool]:
    """긴 변이 max_long 보다 크면 비율을 유지한 채 줄입니다. 작은 사진은 그대로 둡니다."""
    width, height = image.size
    long_side = max(width, height)
    if long_side <= max_long:
        return image, False
    scale = max_long / float(long_side)
    new_size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
    resized = image.resize(new_size, Image.Resampling.LANCZOS)
    return resized, True


class FaceFinder:
    """
    얼굴 검출기.
    이 환경에서 YuNet 모델을 열 수 있으면 얼굴을 찾고,
    열 수 없으면 사용 불가로 표시합니다.
    """

    def __init__(self) -> None:
        self.available = False
        self.note = ""
        self._detector = None
        if not YUNET_MODEL.is_file():
            self.note = (
                "얼굴 검출 모델 파일이 없어 주요 피사체(대비·중심)로 초점을 잡습니다."
            )
            return
        try:
            # 입력 크기는 사진마다 다시 맞춥니다.
            self._detector = cv2.FaceDetectorYN.create(
                str(YUNET_MODEL),
                "",
                (320, 320),
                0.7,  # 이 점수보다 낮으면 얼굴로 보지 않음
                0.3,
                5000,
            )
            self.available = True
            self.note = "YuNet 얼굴 검출을 사용합니다."
        except Exception as exc:
            self.available = False
            self.note = (
                "이 환경에서 얼굴 검출을 열 수 없어 주요 피사체(대비·중심)로 대체합니다. "
                f"이유: {type(exc).__name__}"
            )

    def find_focus(self, bgr: np.ndarray) -> tuple[float, float] | None:
        """가장 큰 얼굴의 중심을 0~1 좌표로 돌려줍니다. 없으면 None."""
        if not self.available or self._detector is None:
            return None
        height, width = bgr.shape[:2]
        if width < 10 or height < 10:
            return None
        try:
            self._detector.setInputSize((width, height))
            _ok, faces = self._detector.detect(bgr)
        except Exception:
            return None
        if faces is None or len(faces) == 0:
            return None
        # 각 행: x, y, w, h, ... , score
        best = max(faces, key=lambda row: float(row[2]) * float(row[3]))
        cx = (float(best[0]) + float(best[2]) / 2.0) / float(width)
        cy = (float(best[1]) + float(best[3]) / 2.0) / float(height)
        return (_clamp01(cx), _clamp01(cy))


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def subject_focus(bgr: np.ndarray) -> tuple[float, float]:
    """
    얼굴이 없을 때 쓰는 대체 방법.
    화면에서 대비(밝기 변화)가 큰 곳을 찾고, 가운데에 조금 더 무게를 둡니다.
    """
    height, width = bgr.shape[:2]
    if height < 2 or width < 2:
        return 0.5, 0.5

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    # 밝기가 급하게 바뀌는 정도 = 대비
    grad_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    grad_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    contrast = cv2.magnitude(grad_x, grad_y)

    # 가운데일수록 조금 더 높은 점수
    ys = np.linspace(-1.0, 1.0, height, dtype=np.float32)
    xs = np.linspace(-1.0, 1.0, width, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(xs, ys)
    center_prior = np.exp(-(grid_x**2 + grid_y**2) / 0.75)

    score = contrast * (0.35 + 0.65 * center_prior)
    # 너무 가장자리는 살짝 낮춤
    margin_y = max(1, height // 20)
    margin_x = max(1, width // 20)
    score[:margin_y, :] *= 0.5
    score[-margin_y:, :] *= 0.5
    score[:, :margin_x] *= 0.5
    score[:, -margin_x:] *= 0.5

    if float(np.max(score)) <= 1e-6:
        return 0.5, 0.5

    flat_index = int(np.argmax(score))
    y, x = divmod(flat_index, width)
    return _clamp01(x / float(width)), _clamp01(y / float(height))


def _to_bgr(image: Image.Image) -> np.ndarray:
    """Pillow 사진을 OpenCV가 쓰는 BGR 배열로 바꿉니다."""
    rgb = image.convert("RGB")
    array = np.array(rgb)
    return cv2.cvtColor(array, cv2.COLOR_RGB2BGR)


def _unique_jpeg_name(folder: Path, stem: str, used: set[str]) -> str:
    """preprocessed/ 안에서 겹치지 않는 jpg 이름을 만듭니다."""
    name = f"{stem}.jpg"
    if name not in used and not (folder / name).exists():
        used.add(name)
        return name
    index = 2
    while True:
        name = f"{stem}_{index}.jpg"
        if name not in used and not (folder / name).exists():
            used.add(name)
            return name
        index += 1


def preprocess_project(
    project_dir: Path,
    progress=None,
    cancelled=None,
) -> dict[str, Any]:
    """
    프로젝트 raw/ 사진을 전처리하고 project.json을 갱신합니다.
    사진이 없어도 죽지 않고 안내를 남깁니다.
    progress(현재, 전체, 문구) 와 cancelled() 로 화면 진행률과 취소를 받습니다.
    """
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    raw_dir = project_dir / "raw"
    out_dir = project_dir / "preprocessed"
    out_dir.mkdir(parents=True, exist_ok=True)
    # 다시 전처리할 때 예전 결과 이름을 남겨 두면 _2 이름이 생겨
    # 스토리보드 카드와 컷 이름이 어긋납니다. 생성된 결과만 지우고 원본 raw/ 는 그대로 둡니다.
    for old in out_dir.glob("*.jpg"):
        old.unlink()

    raw_files = [
        path
        for path in raw_dir.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS
    ] if raw_dir.is_dir() else []

    notes: list[str] = list(data.get("notes") or [])
    finder = FaceFinder()
    face_used = 0
    fallback_used = 0

    if not finder.available:
        notes.append(finder.note)

    if not raw_files:
        data["photos"] = []
        data["status"] = "preprocessed"
        data["focus_detection"] = {
            "face_detector": "yunet" if finder.available else "unavailable",
            "face_detector_available": finder.available,
            "note": finder.note,
            "photos_with_face": 0,
            "photos_with_fallback": 0,
        }
        notes.append("raw/ 에 사진이 없어 전처리할 대상이 없습니다.")
        data["notes"] = _unique_notes(notes)
        save_project_json(project_dir, data)
        return data

    ordered = sort_photo_paths(raw_files)
    photos_out: list[dict[str, Any]] = []
    used_names: set[str] = set()
    max_long = int((data.get("settings") or {}).get("max_long_side") or MAX_LONG_SIDE)

    total = len(ordered)
    for index, (path, dt_text, sort_method) in enumerate(ordered, start=1):
        if cancelled and cancelled():
            notes.append("사용자가 사진 분석을 취소했습니다.")
            data["notes"] = _unique_notes(notes)
            save_project_json(project_dir, data)
            raise RuntimeError("cancelled")
        if progress:
            progress(index - 1, total, f"{index - 1} / {total}장 분석 중")
        try:
            with Image.open(path) as original:
                original.load()
                exif = _exif_dict(original)
                orientation = exif.get(_ORIENTATION)
                # EXIF 방향대로 정방향 회전
                upright = ImageOps.exif_transpose(original)
                if upright is None:
                    upright = original
                # 회전 뒤에는 RGB로 맞춰 저장합니다.
                if upright.mode not in ("RGB", "L"):
                    upright = upright.convert("RGB")
                elif upright.mode == "L":
                    upright = upright.convert("RGB")
                else:
                    upright = upright.convert("RGB")

                resized, did_resize = _resize_long_side(upright, max_long)
                bgr = _to_bgr(resized)

                face_xy = finder.find_focus(bgr) if finder.available else None
                if face_xy is not None:
                    focus_x, focus_y = face_xy
                    focus_method = "face"
                    focus_note = "얼굴을 찾아 그 중심을 초점으로 잡았습니다."
                    face_used += 1
                else:
                    focus_x, focus_y = subject_focus(bgr)
                    focus_method = "subject_fallback"
                    if finder.available:
                        focus_note = (
                            "얼굴을 찾지 못해 주요 피사체(대비·중심)로 초점을 잡았습니다."
                        )
                    else:
                        focus_note = (
                            "얼굴 검출을 쓸 수 없어 주요 피사체(대비·중심)로 초점을 잡았습니다."
                        )
                    fallback_used += 1

                out_name = _unique_jpeg_name(out_dir, f"{index:03d}_{path.stem}", used_names)
                save_path = out_dir / out_name
                resized.save(save_path, format="JPEG", quality=90)

                photos_out.append(
                    {
                        "order": index,
                        "raw_name": path.name,
                        "preprocessed_name": out_name,
                        "datetime_original": dt_text,
                        "sort_method": sort_method,
                        "orientation_tag": int(orientation) if orientation else 1,
                        "width": resized.size[0],
                        "height": resized.size[1],
                        "resized": did_resize,
                        "focus_x": round(focus_x, 4),
                        "focus_y": round(focus_y, 4),
                        "focus_method": focus_method,
                        "focus_note": focus_note,
                    }
                )
        except Exception as exc:
            notes.append(f"사진 '{path.name}' 전처리에 실패했습니다: {type(exc).__name__}")
        if progress:
            progress(index, total, f"{index} / {total}장 분석 중")

    if fallback_used and finder.available:
        notes.append(
            f"얼굴이 없는 사진 {fallback_used}장은 주요 피사체(대비·중심)로 초점을 잡았습니다."
        )
    if fallback_used and not finder.available:
        notes.append(
            "얼굴 검출이 이 환경에서 되지 않아 모든 사진의 초점을 주요 피사체(대비·중심)로 대체했습니다."
        )

    data["photos"] = photos_out
    data["status"] = "preprocessed"
    data["focus_detection"] = {
        "face_detector": "yunet" if finder.available else "unavailable",
        "face_detector_available": finder.available,
        "note": finder.note
        if finder.available
        else (
            finder.note
            or "얼굴 검출이 이 환경에서 안 되어 주요 피사체(대비·중심)로 대체했습니다."
        ),
        "photos_with_face": face_used,
        "photos_with_fallback": fallback_used,
    }
    data["notes"] = _unique_notes(notes)
    save_project_json(project_dir, data)
    return data


def _unique_notes(notes: list[str]) -> list[str]:
    """같은 안내 문장이 반복되지 않게 합니다."""
    seen: set[str] = set()
    result: list[str] = []
    for note in notes:
        if note and note not in seen:
            seen.add(note)
            result.append(note)
    return result
