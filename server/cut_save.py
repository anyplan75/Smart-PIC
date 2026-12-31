"""
촬영 컷을 사용자가 보는 폴더에 복사합니다.

작업 파일은 projects/ 에 그대로 두고, 완성된 컷만 저장 폴더로 옮깁니다.
기본 위치는 이 맥 사용자의 동영상 폴더 안 Smart PIC 입니다.
보안 상자 안의 가짜 집 경로는 쓰지 않습니다.
고른 폴더 경로는 cache/cut-save.json 에만 적습니다. 이 파일은 git에 올리지 않습니다.
맥 앱이 폴더 권한을 받으면 열린 폴더 번호를 서버에 넘겨, 서버가 그 권한으로 복사합니다.
"""

from __future__ import annotations

import json
import os
import pwd
import shutil
from pathlib import Path
from typing import Any

from server.project_store import ROOT_DIR

SETTINGS_PATH = ROOT_DIR / "cache" / "cut-save.json"
FOLDER_NAME = "Smart PIC"
PERMISSION_NOTE = "동영상 폴더에 쓸 권한이 없습니다. 저장 폴더에서 폴더 고르기를 눌러 주세요."


def real_home() -> Path:
    """보안 상자 안의 가짜 집이 아니라, 이 맥 사용자의 실제 집 폴더입니다."""
    env = (os.getenv("SMARTPIC_REAL_HOME") or "").strip()
    if env:
        return Path(env).expanduser()
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        home = Path.home()
        text = str(home)
        marker = "/Library/Containers/"
        if marker in text:
            return Path("/Users") / home.name
        return home


def is_container_path(path: Path | str) -> bool:
    """앱 보안 상자 안의 경로인지 봅니다."""
    return "/Library/Containers/" in str(path)


def pictures_dir() -> Path:
    """이 맥 사용자의 사진 폴더입니다."""
    return real_home() / "Pictures"


def pictures_smart_pic() -> Path:
    """예전 기본값이던 사진 폴더의 Smart PIC 입니다. 기본 저장 위치로는 쓰지 않습니다."""
    return pictures_dir() / FOLDER_NAME


def movies_smart_pic() -> Path:
    """기본 저장 폴더. 보통 /Users/이름/Movies/Smart PIC 입니다."""
    return real_home() / "Movies" / FOLDER_NAME


def _resolved(path: Path) -> Path:
    try:
        return path.expanduser().resolve()
    except OSError:
        return path.expanduser()


def _is_leftover_pictures_path(path: Path) -> bool:
    """예전에 남은 사진 폴더 경로인지 봅니다. 사진 폴더 자체와 그 안의 Smart PIC 입니다."""
    resolved = _resolved(path)
    return resolved in {_resolved(pictures_dir()), _resolved(pictures_smart_pic())}


def default_save_dir() -> Path:
    """맥 앱이 알려 준 실제 폴더가 있으면 그걸 쓰고, 없으면 동영상 폴더의 Smart PIC 입니다."""
    env = (os.getenv("SMARTPIC_CUT_SAVE_DIR") or "").strip()
    if env and not is_container_path(env):
        chosen = Path(env).expanduser()
        if not _is_leftover_pictures_path(chosen):
            return chosen
    return movies_smart_pic()


def _write_settings(path: Path, user_chose: bool) -> None:
    """고른 저장 폴더를 기억합니다. 이 파일은 git에 올리지 않습니다."""
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps({"path": str(path), "user_chose": bool(user_chose)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _read_settings() -> dict[str, Any]:
    if not SETTINGS_PATH.is_file():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _clean_path(raw: str) -> Path | None:
    text = str(raw or "").strip()
    if not text or is_container_path(text):
        return None
    return Path(text).expanduser()


def current_save_dir() -> Path:
    """지금 쓰는 저장 폴더입니다. 컨테이너 경로는 쓰지 않습니다."""
    settings = _read_settings()
    saved = _clean_path(str(settings.get("path") or ""))
    # 예전에 남은 사진 폴더 경로는 동영상 폴더로 옮깁니다. 직접 고른 다른 폴더는 그대로 둡니다.
    if saved is not None and _is_leftover_pictures_path(saved):
        _write_settings(movies_smart_pic(), user_chose=False)
        return movies_smart_pic()
    if saved is not None:
        return saved
    return default_save_dir()


def save_dir_fd() -> int | None:
    """맥 앱이 넘겨 준, 권한이 열린 저장 폴더 번호입니다."""
    raw = (os.getenv("SMARTPIC_CUT_SAVE_FD") or "").strip()
    if not raw:
        return None
    try:
        fd = int(raw)
    except ValueError:
        return None
    try:
        os.fstat(fd)
    except OSError:
        return None
    return fd


def can_write_save_dir(path: Path | None = None) -> bool:
    """저장 폴더에 실제로 쓸 수 있는지 확인합니다."""
    fd = save_dir_fd()
    if fd is not None:
        probe = f".smartpic-write-{os.getpid()}"
        try:
            out = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644, dir_fd=fd)
            os.close(out)
            os.unlink(probe, dir_fd=fd)
            return True
        except OSError:
            return False
    target = path or current_save_dir()
    if is_container_path(target):
        return False
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / f".smartpic-write-{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def ensure_save_dir(path: Path | None = None) -> Path:
    """저장 폴더가 없으면 만듭니다. 컨테이너 경로는 만들지 않습니다."""
    target = (path or current_save_dir()).expanduser()
    if is_container_path(target):
        raise PermissionError(PERMISSION_NOTE)
    fd = save_dir_fd()
    if fd is not None:
        return target
    target.mkdir(parents=True, exist_ok=True)
    return target


def status() -> dict[str, Any]:
    """화면에 보여 줄 저장 폴더 상태입니다. 컨테이너 경로는 보여 주지 않습니다."""
    path = current_save_dir()
    default = default_save_dir()
    writable = can_write_save_dir(path)
    return {
        "path": str(path),
        "default_path": str(default),
        "movies_path": str(movies_smart_pic()),
        "is_default": str(path) == str(default),
        "exists": path.is_dir() if not is_container_path(path) else False,
        "writable": writable,
        "needs_permission": not writable,
        "note": "" if writable else PERMISSION_NOTE,
    }


def set_save_dir(raw_path: str) -> dict[str, Any]:
    """설정에서 고른 폴더를 저장합니다. 컨테이너 경로는 받지 않습니다."""
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError("저장 폴더를 알려 주세요.")
    if is_container_path(text):
        raise ValueError("앱 안의 임시 폴더가 아니라, 동영상 폴더의 Smart PIC 또는 직접 고른 폴더를 써 주세요.")
    target = Path(text).expanduser()
    if not target.is_absolute():
        raise ValueError("저장 폴더는 전체 경로로 알려 주세요.")
    if _is_leftover_pictures_path(target):
        target = movies_smart_pic()
        try:
            if save_dir_fd() is None:
                target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PermissionError(PERMISSION_NOTE) from exc
        _write_settings(target, user_chose=False)
        return status()
    if target.exists() and not target.is_dir():
        raise ValueError("저장 위치는 폴더여야 합니다.")
    try:
        if save_dir_fd() is None:
            target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PermissionError(PERMISSION_NOTE) from exc
    _write_settings(target, user_chose=True)
    return status()


def _existing_names(folder: Path) -> set[str]:
    fd = save_dir_fd()
    if fd is not None:
        try:
            return set(os.listdir(fd))
        except OSError:
            return set()
    if folder.is_dir():
        return {item.name for item in folder.iterdir()}
    return set()


def dest_for_cut(project_dir: Path, filename: str, existing: Path | None = None) -> Path:
    """저장 폴더 안의 컷 파일 위치입니다. 같은 이름이 있으면 프로젝트 이름을 붙입니다."""
    folder = current_save_dir()
    if existing is not None:
        previous = Path(existing).expanduser()
        if not is_container_path(previous) and previous.parent == folder:
            return previous
    name = Path(filename).name
    dest = folder / name
    if name in _existing_names(folder) and (existing is None or Path(existing).name != name):
        dest = folder / f"{project_dir.name}_{name}"
    return dest


def _copy_with_fd(source: Path, dest_name: str) -> None:
    fd = save_dir_fd()
    if fd is None:
        raise PermissionError(PERMISSION_NOTE)
    with source.open("rb") as src:
        out = os.open(dest_name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644, dir_fd=fd)
        with os.fdopen(out, "wb") as dst:
            shutil.copyfileobj(src, dst)


def copy_cut_file(project_dir: Path, source: Path, existing: Path | None = None) -> Path:
    """컷 파일 하나를 저장 폴더로 복사합니다. 이미 넣은 컷은 같은 파일에 덮어씁니다."""
    if not source.is_file():
        raise FileNotFoundError("복사할 컷 파일이 없습니다.")
    dest = dest_for_cut(project_dir, source.name, existing=existing)
    if is_container_path(dest):
        raise PermissionError(PERMISSION_NOTE)
    try:
        if save_dir_fd() is not None:
            _copy_with_fd(source, dest.name)
        else:
            ensure_save_dir(dest.parent)
            shutil.copy2(source, dest)
    except OSError as exc:
        if getattr(exc, "errno", None) in {1, 13}:
            raise PermissionError(PERMISSION_NOTE) from exc
        raise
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
            next_item["save_error"] = str(exc) or PERMISSION_NOTE
        copied.append(next_item)
    return copied
