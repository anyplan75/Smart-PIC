"""
사진을 짧은 영상 파일로만 바꿉니다.
음악, 전환, 줌, 색보정은 넣지 않습니다.
편집 프로그램에서 바로 가져갈 수 있게 폴더에 모읍니다.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from server.project_store import PROJECTS_DIR, sanitize_name

CLIP_SECONDS = 3
FPS = 24


def make_simple_clips(photo_paths: list[Path], name: str = "") -> dict[str, Any]:
    if not photo_paths:
        raise ValueError("사진을 한 장 이상 넣어 주세요.")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    label = sanitize_name(name) or "단순변환"
    folder = PROJECTS_DIR / f"{label}_단순변환_{stamp}"
    clips_dir = folder / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    files: list[str] = []
    for index, src in enumerate(photo_paths, start=1):
        dest = clips_dir / f"{index:03d}_{src.stem}.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(src),
            "-t",
            str(CLIP_SECONDS),
            "-r",
            str(FPS),
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            str(dest),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0 or not dest.is_file():
            raise RuntimeError(f"{src.name} 사진을 영상으로 바꾸지 못했습니다.")
        files.append(str(dest.resolve()))

    note = folder / "읽어주세요.txt"
    note.write_text(
        "이 폴더의 clips 안에 사진마다 짧은 영상 파일이 있습니다.\n"
        "Final Cut Pro 같은 편집 프로그램에서 이 파일들을 바로 가져가면 됩니다.\n"
        "음악, 전환, 영화 효과는 넣지 않았습니다.\n",
        encoding="utf-8",
    )
    return {
        "folder": str(folder.resolve()),
        "clips_dir": str(clips_dir.resolve()),
        "files": files,
        "count": len(files),
        "seconds": CLIP_SECONDS,
    }
