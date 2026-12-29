"""
검증용 샘플 사진과 짧은 테스트 음원을 만듭니다.

만드는 것:
- samples/generated/photos/  여러 장의 JPEG (촬영 시각, 회전 EXIF, 큰 사진 포함)
- samples/generated/beat.wav  약 24초, 120박 클릭 음원
- samples/generated/short.wav 약 8초 (사진이 많을 때 제약 확인용)
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "generated"
PHOTOS = OUT / "photos"


def _font(size: int) -> ImageFont.ImageFont:
    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    ):
        path = Path(candidate)
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return ImageFont.load_default()


def _base_image(width: int, height: int, color: tuple[int, int, int], label: str) -> Image.Image:
    image = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(image)
    # 가운데에 대비가 큰 원을 그려 피사체처럼 보이게 합니다.
    cx, cy = int(width * 0.62), int(height * 0.40)
    radius = min(width, height) // 6
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(250, 250, 240))
    draw.rectangle((20, 20, width - 20, 70), fill=(20, 20, 20))
    draw.text((32, 32), label, fill=(255, 255, 255), font=_font(28))
    # 위쪽을 알 수 있게 빨간 표시
    draw.polygon([(width // 2, 90), (width // 2 - 18, 120), (width // 2 + 18, 120)], fill=(220, 30, 30))
    return image


def _save_with_exif(
    image: Image.Image,
    path: Path,
    datetime_original: str | None,
    orientation: int | None = None,
) -> None:
    exif = image.getexif()
    if datetime_original:
        # 34665 는 Exif IFD 위치, 36867 은 DateTimeOriginal
        exif[306] = datetime_original  # DateTime
        try:
            exif.get_ifd(0x8769)[36867] = datetime_original
        except Exception:
            exif[36867] = datetime_original
    if orientation:
        exif[274] = orientation
    image.save(path, format="JPEG", quality=92, exif=exif)


def make_photos() -> list[Path]:
    PHOTOS.mkdir(parents=True, exist_ok=True)
    # 이전에 만든 샘플을 지우고 다시 만듭니다.
    for old in PHOTOS.glob("*"):
        if old.is_file():
            old.unlink()

    created: list[Path] = []

    # 파일명 순서와 촬영 시각 순서가 다르게 만듭니다.
    specs = [
        ("c_sunset.jpg", (210, 90, 40), "sunset", "2026:12:30 10:00:03", None, 800, 600),
        ("a_forest.jpg", (30, 110, 50), "forest", "2026:12:30 10:00:01", None, 800, 600),
        ("b_lake.jpg", (40, 80, 160), "lake", "2026:12:30 10:00:02", None, 900, 600),
        ("d_no_exif.jpg", (90, 90, 90), "no-exif", None, None, 640, 480),
        ("e_huge.jpg", (120, 40, 90), "huge", "2026:12:30 10:00:04", None, 3200, 1800),
    ]
    for name, color, label, dt, orient, w, h in specs:
        image = _base_image(w, h, color, label)
        path = PHOTOS / name
        _save_with_exif(image, path, dt, orient)
        created.append(path)

    # 휴대폰을 옆으로 들고 찍은 것처럼: 픽셀은 눕혀 저장하고 Orientation=6
    upright = _base_image(800, 500, (50, 50, 140), "rotated-phone")
    # Orientation 6 은 보여줄 때 시계 방향 90도 회전이 필요하므로,
    # 저장 픽셀은 반시계 방향으로 미리 눕혀 둡니다.
    stored = upright.transpose(Image.Transpose.ROTATE_90)
    rotated_path = PHOTOS / "f_rotated.jpg"
    _save_with_exif(stored, rotated_path, "2026:12:30 10:00:05", orientation=6)
    created.append(rotated_path)

    # 얼굴 검출 확인용: 공개 영역 초상화가 있으면 함께 둡니다.
    portrait = ROOT / "samples" / "portrait.jpg"
    if portrait.is_file():
        dest = PHOTOS / "g_portrait.jpg"
        dest.write_bytes(portrait.read_bytes())
        created.append(dest)

    return created


def _click_track(seconds: float, bpm: float, path: Path) -> None:
    """박마다 짧은 클릭, 마디 첫 박은 더 크게 넣은 시험 음원."""
    sr = 22050
    n = int(seconds * sr)
    y = np.zeros(n, dtype=np.float32)
    beat = 60.0 / bpm
    t = 0.0
    beat_index = 0
    while t < seconds:
        start = int(t * sr)
        # 도입·마무리는 작게, 가운데는 크게. 박자 검출이 되도록 클릭은 충분히 크게 둡니다.
        ratio = t / seconds
        if ratio < 0.2 or ratio > 0.8:
            amp = 0.55
        else:
            amp = 0.95
        if beat_index % 4 == 0:
            amp = min(1.0, amp + 0.2)
            length = int(0.06 * sr)
            freq = 90.0
        else:
            length = int(0.03 * sr)
            freq = 220.0
        end = min(n, start + length)
        ts = np.arange(end - start) / sr
        click = (amp * np.sin(2 * np.pi * freq * ts) * np.linspace(1, 0, end - start)).astype(
            np.float32
        )
        y[start:end] += click
        t += beat
        beat_index += 1
    peak = float(np.max(np.abs(y))) or 1.0
    y = 0.9 * y / peak
    sf.write(str(path), y, sr)


def make_audio() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    _click_track(24.0, 120.0, OUT / "beat.wav")
    _click_track(8.0, 120.0, OUT / "short.wav")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    photos = make_photos()
    make_audio()
    print(f"샘플 사진 {len(photos)}장을 만들었습니다: {PHOTOS}")
    print(f"테스트 음원: {OUT / 'beat.wav'}")
    print(f"짧은 음원: {OUT / 'short.wav'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
