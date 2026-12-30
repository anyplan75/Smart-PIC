"""
LaMa 가중치만 cache/lama/big-lama.pt 에 받습니다.

메인 가상환경의 numpy, pillow, torch 는 바꾸지 않습니다.
simple-lama-inpainting 묶음은 설치하지 않습니다.
이미 같은 크기 파일이 있으면 다시 받지 않습니다.
"""

from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "cache" / "lama" / "big-lama.pt"
URL = "https://github.com/enesmsahin/simple-lama-inpainting/releases/download/v0.1.0/big-lama.pt"
EXPECTED_SIZE = 205803670
# 모델 약 196MB + 여유 80MB
NEED_BYTES = EXPECTED_SIZE + 80 * 1024 * 1024


def _free_bytes() -> int:
    usage = shutil.disk_usage(ROOT)
    return int(usage.free)


def main() -> int:
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.is_file() and DEST.stat().st_size == EXPECTED_SIZE:
        print(f"이미 있습니다: {DEST}")
        return 0

    free = _free_bytes()
    if free < NEED_BYTES:
        need_mb = NEED_BYTES / (1024 * 1024)
        free_mb = free / (1024 * 1024)
        print(
            f"디스크 여유가 부족해 LaMa 가중치를 받지 않습니다. "
            f"필요 약 {need_mb:.0f}MB, 지금 여유 약 {free_mb:.0f}MB."
        )
        return 1

    tmp = DEST.with_suffix(".pt.part")
    print(f"받는 중: {URL}")
    try:
        urllib.request.urlretrieve(URL, tmp)
        if tmp.stat().st_size != EXPECTED_SIZE:
            tmp.unlink(missing_ok=True)
            print(f"받은 파일 크기가 다릅니다: {tmp}")
            return 1
        tmp.replace(DEST)
    except Exception as exc:
        if tmp.exists():
            tmp.unlink()
        print(f"LaMa 가중치를 받지 못했습니다: {type(exc).__name__}")
        return 1

    print(f"저장했습니다: {DEST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
