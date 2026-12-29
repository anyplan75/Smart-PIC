"""
프리셋용 3D LUT(.cube) 파일과 짧은 전환 효과음을 만듭니다.
유료 프로그램 없이 숫자 계산만으로 색을 바꿉니다.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
LUT_DIR = ROOT / "assets" / "luts"
SFX_DIR = ROOT / "assets" / "sfx"
SIZE = 17  # 한 축을 17칸으로 나눈 작은 LUT. 파일이 가볍고 충분합니다.


def _clamp01(value: np.ndarray) -> np.ndarray:
    return np.clip(value, 0.0, 1.0)


def _write_cube(path: Path, title: str, transform) -> None:
    """LUT_3D_SIZE 크기의 .cube 파일을 씁니다."""
    lines = [
        f'TITLE "{title}"',
        f"LUT_3D_SIZE {SIZE}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
        "",
    ]
    # .cube 는 빨강이 가장 빨리 변하는 순서입니다.
    for b in range(SIZE):
        for g in range(SIZE):
            for r in range(SIZE):
                rgb = np.array(
                    [r / (SIZE - 1), g / (SIZE - 1), b / (SIZE - 1)], dtype=np.float64
                )
                out = _clamp01(transform(rgb))
                lines.append(f"{out[0]:.6f} {out[1]:.6f} {out[2]:.6f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def warm_film(rgb: np.ndarray) -> np.ndarray:
    """따뜻한 필름: 붉은빛과 노란빛을 살짝 올리고 그림자를 부드럽게."""
    r, g, b = rgb
    r = r * 1.06 + 0.03
    g = g * 1.01 + 0.015
    b = b * 0.90 + 0.01
    # 중간톤 대비를 조금 살립니다.
    mid = np.array([r, g, b])
    mid = 0.5 + (mid - 0.5) * 1.08
    return mid


def epic_memory(rgb: np.ndarray) -> np.ndarray:
    """웅장한 회고: 청록 그림자, 따뜻한 하이라이트, 살짝 바랜 느낌."""
    r, g, b = rgb
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    r = r * 0.92 + luma * 0.10 + 0.02
    g = g * 0.96 + 0.01
    b = b * 1.08 + 0.03
    # 밝은 곳은 따뜻하게
    warm = max(0.0, luma - 0.55) * 0.18
    r += warm
    b -= warm * 0.4
    faded = np.array([r, g, b]) * 0.96 + 0.03
    return faded


def calm_docu(rgb: np.ndarray) -> np.ndarray:
    """차분한 다큐: 채도를 낮추고 대비를 부드럽게."""
    r, g, b = rgb
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    mix = 0.72
    r = luma * (1 - mix) + r * mix
    g = luma * (1 - mix) + g * mix
    b = luma * (1 - mix) + b * mix
    out = np.array([r, g, b])
    out = 0.5 + (out - 0.5) * 0.94
    out = out * 0.98 + 0.01
    return out


def make_sfx(path: Path) -> None:
    """장면이 바뀔 때 쓸 짧은 '휙' 효과음."""
    sr = 22050
    seconds = 0.28
    n = int(sr * seconds)
    t = np.arange(n) / sr
    # 높은 소리에서 낮은 소리로 떨어지는 바람 소리
    freq = 1400 * np.exp(-t * 9.0) + 180
    wave = 0.22 * np.sin(2 * np.pi * freq * t)
    noise = 0.08 * np.random.default_rng(7).standard_normal(n)
    env = np.linspace(1.0, 0.0, n) ** 1.4
    y = ((wave + noise) * env).astype(np.float32)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), y, sr)


def main() -> int:
    LUT_DIR.mkdir(parents=True, exist_ok=True)
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    _write_cube(LUT_DIR / "warm_film.cube", "Warm Film", warm_film)
    _write_cube(LUT_DIR / "epic_memory.cube", "Epic Memory", epic_memory)
    _write_cube(LUT_DIR / "calm_docu.cube", "Calm Documentary", calm_docu)
    make_sfx(SFX_DIR / "transition.wav")
    print(f"LUT 3개와 효과음을 만들었습니다: {LUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
