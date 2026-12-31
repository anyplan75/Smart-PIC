"""
프로젝트 폴더를 만들고, project.json을 읽고 쓰는 도구입니다.

한 작업(사진 묶음 + 음악)마다 projects/ 아래에
  {이름}_{YYYYMMDD_HHMMSS}/
폴더가 생기고, 그 안에 raw/, preprocessed/, clips/, output/, project.json 이 있습니다.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

# 이 파일(server/project_store.py) 기준으로 저장소 루트를 찾습니다.
ROOT_DIR = Path(__file__).resolve().parent.parent
PROJECTS_DIR = ROOT_DIR / "projects"

# 사진으로 인정할 확장자
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
# 음악으로 인정할 확장자
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif"}

# 폴더 이름에 쓰면 안 되는 글자
_UNSAFE = re.compile(r'[\\/:*?"<>|\s]+')


def now_stamp() -> str:
    """폴더 이름에 붙일 날짜·시각. 예: 20261230_084500"""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def now_iso() -> str:
    """기록용 시각 문자열."""
    return datetime.now().isoformat(timespec="seconds")


def sanitize_name(name: str) -> str:
    """
    사람이 적은 이름을 폴더에 쓸 수 있게 다듬습니다.
    빈 값, '제목없음' 같은 자리표시자는 빈 문자열로 돌려 나중에 기본 이름을 쓰게 합니다.
    """
    text = (name or "").strip()
    if not text:
        return ""
    # 자리표시자 이름은 쓰지 않습니다.
    if text.replace(" ", "") in {"제목없음", "untitled", "Untitled", "UNTITLED"}:
        return ""
    text = _UNSAFE.sub("_", text)
    text = text.strip("._")
    return text[:40]


def default_name_from_photos(photo_paths: list[Path], folder_name: str = "") -> str:
    """
    이름이 비었을 때 쓸 기본 이름.
    사진 폴더 이름이 있으면 그걸 쓰고, 없으면 오늘 날짜를 씁니다.
    """
    folder = sanitize_name(folder_name)
    if folder:
        return folder
    return datetime.now().strftime("%Y-%m-%d")


def unique_project_dir(base_name: str) -> Path:
    """같은 이름이 이미 있으면 뒤에 숫자를 붙여 겹치지 않게 합니다."""
    stamp = now_stamp()
    folder = PROJECTS_DIR / f"{base_name}_{stamp}"
    if not folder.exists():
        return folder
    index = 2
    while True:
        candidate = PROJECTS_DIR / f"{base_name}_{stamp}_{index}"
        if not candidate.exists():
            return candidate
        index += 1


def empty_project_json(project_id: str, display_name: str) -> dict[str, Any]:
    """새 프로젝트의 기본 상태 파일 내용."""
    return {
        "project_id": project_id,
        "name": display_name,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "status": "created",
        "paths": {
            "root": f"projects/{project_id}",
            "raw": "raw",
            "preprocessed": "preprocessed",
            "clips": "clips",
            "output": "output",
            "audio": "audio",
        },
        "settings": {
            "max_long_side": 2560,
            "cut_min_sec": 2.5,
            "cut_max_sec": 6.0,
        },
        "photos": [],
        "focus_detection": {},
        "audio": {},
        "notes": [],
    }


def create_project(
    name: str | None,
    photo_paths: list[Path],
    audio_path: Path | None = None,
    folder_name: str = "",
) -> Path:
    """
    자기완결 프로젝트 폴더를 만듭니다.
    사진과 음악 원본을 복사해 넣고, project.json을 기록합니다.
    """
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)

    cleaned = sanitize_name(name or "")
    display_name = cleaned or default_name_from_photos(photo_paths, folder_name)
    project_dir = unique_project_dir(display_name)
    project_id = project_dir.name

    # 안쪽 폴더를 한 번에 만듭니다.
    for sub in ("raw", "preprocessed", "clips", "output", "audio"):
        (project_dir / sub).mkdir(parents=True, exist_ok=True)

    copied_photos: list[str] = []
    for src in photo_paths:
        if not src.is_file():
            continue
        if src.suffix.lower() not in IMAGE_EXTS:
            continue
        dest = project_dir / "raw" / src.name
        # 같은 파일 이름이 있으면 번호를 붙입니다.
        if dest.exists():
            dest = project_dir / "raw" / f"{src.stem}_{len(copied_photos) + 1}{src.suffix}"
        shutil.copy2(src, dest)
        copied_photos.append(dest.name)

    audio_name = None
    if audio_path and audio_path.is_file() and audio_path.suffix.lower() in AUDIO_EXTS:
        dest_audio = project_dir / "audio" / f"source{audio_path.suffix.lower()}"
        shutil.copy2(audio_path, dest_audio)
        audio_name = dest_audio.name

    data = empty_project_json(project_id, display_name)
    data["photos_input"] = copied_photos
    if audio_name:
        data["audio_file"] = f"audio/{audio_name}"
    if not cleaned:
        data["notes"].append(
            f"이름이 비어 있어 기본 이름 '{display_name}'을 사용했습니다."
        )
    save_project_json(project_dir, data)
    return project_dir


def project_json_path(project_dir: Path) -> Path:
    return project_dir / "project.json"


def _keep_outro_text(data: dict[str, Any]) -> dict[str, Any]:
    """마무리 문구가 없으면 빈 값으로 둡니다. 기본값은 비워 둡니다."""
    story = data.get("storyboard")
    if isinstance(story, dict) and "outro_text" not in story:
        story["outro_text"] = ""
    return data


def load_project_json(project_dir: Path) -> dict[str, Any]:
    path = project_json_path(project_dir)
    with path.open("r", encoding="utf-8") as handle:
        return _keep_outro_text(json.load(handle))


def save_project_json(project_dir: Path, data: dict[str, Any]) -> None:
    data["updated_at"] = now_iso()
    _keep_outro_text(data)
    path = project_json_path(project_dir)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def resolve_project(project_id: str) -> Path:
    """프로젝트 이름(폴더명)으로 경로를 찾습니다. 없으면 예외."""
    # 경로 조작을 막기 위해 폴더 이름만 받습니다.
    safe_id = Path(project_id).name
    path = PROJECTS_DIR / safe_id
    if not path.is_dir() or not project_json_path(path).is_file():
        raise FileNotFoundError(f"프로젝트를 찾을 수 없습니다: {safe_id}")
    return path


def list_projects() -> list[dict[str, Any]]:
    """projects/ 안의 프로젝트 요약 목록."""
    if not PROJECTS_DIR.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for folder in sorted(PROJECTS_DIR.iterdir(), reverse=True):
        json_path = folder / "project.json"
        if not folder.is_dir() or not json_path.is_file():
            continue
        try:
            data = load_project_json(folder)
        except (OSError, json.JSONDecodeError):
            continue
        items.append(
            {
                "project_id": data.get("project_id", folder.name),
                "name": data.get("name", folder.name),
                "status": data.get("status"),
                "created_at": data.get("created_at"),
            }
        )
    return items


def collect_images(folder: Path) -> list[Path]:
    """폴더 안의 사진 파일만 모읍니다."""
    if not folder.is_dir():
        return []
    files = [
        path
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS
    ]
    return sorted(files, key=lambda p: p.name.lower())


def find_audio(project_dir: Path) -> Path | None:
    """프로젝트 audio/ 폴더에서 음악 파일을 찾습니다."""
    audio_dir = project_dir / "audio"
    if not audio_dir.is_dir():
        return None
    for path in sorted(audio_dir.iterdir()):
        if path.is_file() and path.suffix.lower() in AUDIO_EXTS:
            return path
    return None
