"""
촬영 컷을 사용자가 보는 폴더에 복사합니다.

작업 파일은 projects/ 에 그대로 두고, 완성된 컷만 저장 폴더로 옮깁니다.
기본 위치는 이 맥의 사진 폴더 안 Smart PIC 입니다.
고른 폴더 경로는 cache/cut-save.json 에만 적습니다. 이 파일은 git에 올리지 않습니다.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from server.project_store import ROOT_DIR

SETTINGS_PATH = ROOT_DIR / "cache" / "cut-save.json"
FOLDER_NAME = "Smart PIC"


def pictures_smart_pic() -> Path:
    """기본 저장 폴더. 보통 ~/Pictures/Smart PIC 입니다."""
    return Path.home() / "Pictures" / FOLDER_NAME


def default_save_dir() -> Path:
    """맥 앱이 알려 준 폴더가 있으면 그걸 쓰고, 없으면 사진 폴더의 Smart PIC 입니다."""
    env = (os.getenv("SMARTPIC_CUT_SAVE_DIR") or "").strip()
    if env:
        return Path(env).expanduser()
    return pictures_smart_pic()


def _read_settings() -> dict[str, Any]:
    if not SETTINGS_PATH.is_file():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def current_save_dir() -> Path:
    """지금 쓰는 저장 폴더입니다."""
    raw = str(_read_settings().get("path") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return default_save_dir()


def ensure_save_dir(path: Path | None = None) -> Path:
    """저장 폴더가 없으면 만듭니다."""
    target = (path or current_save_dir()).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    return target.resolve()


def status() -> dict[str, Any]:
    """화면에 보여 줄 저장 폴더 상태입니다."""
    path = current_save_dir()
    default = default_save_dir()
    return {
        "path": str(path),
        "default_path": str(default),
        "pictures_path": str(pictures_smart_pic()),
        "is_default": path.resolve() == default.resolve() if path.exists() or default.exists() else str(path) == str(default),
        "exists": path.is_dir(),
    }


def set_save_dir(raw_path: str) -> dict[str, Any]:
    """설정에서 고른 폴더를 저장합니다. 없으면 만듭니다."""
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError("저장 폴더를 알려 주세요.")
    target = Path(text).expanduser()
    if not target.is_absolute():
        raise ValueError("저장 폴더는 전체 경로로 알려 주세요.")
    if target.exists() and not target.is_dir():
        raise ValueError("저장 위치는 폴더여야 합니다.")
    target.mkdir(parents=True, exist_ok=True)
    resolved = target.resolve()
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps({"path": str(resolved)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return status()


def dest_for_cut(project_dir: Path, filename: str, existing: Path | None = None) -> Path:
    """저장 폴더 안의 컷 파일 위치입니다. 같은 이름이 있으면 프로젝트 이름을 붙입니다."""
    folder = ensure_save_dir()
    if existing is not None:
        previous = Path(existing).expanduser()
        try:
            previous.resolve().relative_to(folder.resolve())
            return previous
        except ValueError:
            pass
    name = Path(filename).name
    dest = folder / name
    if dest.exists():
        dest = folder / f"{project_dir.name}_{name}"
    return dest


def copy_cut_file(project_dir: Path, source: Path, existing: Path | None = None) -> Path:
    """컷 파일 하나를 저장 폴더로 복사합니다. 이미 넣은 컷은 같은 파일에 덮어씁니다."""
    if not source.is_file():
        raise FileNotFoundError("복사할 컷 파일이 없습니다.")
    dest = dest_for_cut(project_dir, source.name, existing=existing)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return dest


def copy_exported_cuts(project_dir: Path, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """이번에 만든 컷을 저장 폴더로 복사하고, 저장된 위치를 적어 둡니다."""
    from server.project_store import load_project_json

    previous = {
        str(item.get("file")): item
        for item in ((load_project_json(project_dir).get("video") or {}).get("cut_files") or [])
    }
    copied: list[dict[str, Any]] = []
    for item in items:
        next_item = dict(item)
        source = project_dir / "output" / "cuts" / str(item.get("file") or "")
        old = previous.get(str(item.get("file")) or "") or {}
        existing = Path(str(old.get("saved_path"))) if old.get("saved_path") else None
        try:
            saved = copy_cut_file(project_dir, source, existing=existing)
            next_item["saved_path"] = str(saved)
            next_item.pop("save_error", None)
        except OSError as exc:
            next_item["save_error"] = str(exc)
        copied.append(next_item)
    return copied
