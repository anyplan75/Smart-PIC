"""
세부 모드에서 사진 폴더를 고르고, 그 안의 사진을 보여 줍니다.

폴더 경로는 이 맥 안에서만 받습니다. 사진 파일은 고른 폴더 바로 아래만 봅니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from server.project_store import IMAGE_EXTS

_FOLDER: Path | None = None


def _is_image(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTS


def set_photo_folder(raw: str) -> dict[str, Any]:
    """고른 사진 폴더를 기억하고, 바로 아래 사진 목록을 돌려줍니다."""
    global _FOLDER
    path = Path(str(raw or "")).expanduser()
    if not path.is_dir():
        raise ValueError("사진 폴더를 찾지 못했습니다.")
    photos = sorted((item for item in path.iterdir() if _is_image(item)), key=lambda item: item.name.lower())
    if not photos:
        raise ValueError("이 폴더에는 사진이 없습니다.")
    _FOLDER = path.resolve()
    return folder_status()


def folder_status() -> dict[str, Any]:
    if _FOLDER is None or not _FOLDER.is_dir():
        return {"path": "", "photos": []}
    photos = []
    for item in sorted((p for p in _FOLDER.iterdir() if _is_image(p)), key=lambda p: p.name.lower()):
        photos.append(
            {
                "name": item.name,
                "url": f"/ui/photo-folder/preview/{item.name}",
            }
        )
    return {"path": str(_FOLDER), "name": _FOLDER.name, "photos": photos}


def preview_path(filename: str) -> Path:
    if _FOLDER is None:
        raise FileNotFoundError("사진 폴더를 먼저 골라 주세요.")
    name = Path(filename).name
    path = (_FOLDER / name).resolve()
    if path.parent != _FOLDER or not _is_image(path):
        raise FileNotFoundError("그 사진은 고른 폴더에 없습니다.")
    return path


def selected_photo_paths(names: list[str]) -> list[Path]:
    if _FOLDER is None:
        raise ValueError("사진 폴더를 먼저 골라 주세요.")
    chosen: list[Path] = []
    seen: set[str] = set()
    for raw in names:
        name = Path(str(raw or "")).name
        if not name or name in seen:
            continue
        path = preview_path(name)
        chosen.append(path)
        seen.add(name)
    if not chosen:
        raise ValueError("필요한 사진을 한 장 이상 골라 주세요.")
    return chosen
