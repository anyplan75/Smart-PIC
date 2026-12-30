"""
이 맥의 비밀 파일에서 제미나이 열쇠를 읽습니다.

열쇠 값은 코드에 넣지 않습니다. ~/Dev/.pass 만 읽고,
환경 변수 GEMINI_API_KEY 로만 올립니다. 화면이나 로그에는 보내지 않습니다.
"""

from __future__ import annotations

import os
import pwd
from pathlib import Path

PASS_NAME = "GEMINI API"
ENV_NAME = "GEMINI_API_KEY"


def real_home() -> Path:
    """보안 상자 안의 가짜 집이 아니라 실제 사용자 집입니다."""
    env = (os.getenv("SMARTPIC_REAL_HOME") or "").strip()
    if env:
        return Path(env).expanduser()
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return Path.home()


def pass_path() -> Path:
    """열쇠 파일 위치. 값은 여기서 읽기만 합니다."""
    return real_home() / "Dev" / ".pass"


def _value_after_name(line: str, name: str) -> str:
    text = line.strip()
    if not text or text.startswith("#"):
        return ""
    if text.lower().startswith("export "):
        text = text[7:].strip()
    for sep in (":", "="):
        if sep not in text:
            continue
        left, right = text.split(sep, 1)
        if left.strip() == name:
            return right.strip().strip('"').strip("'")
    return ""


def read_gemini_key() -> str:
    """`.pass`에서 제미나이 열쇠만 읽습니다. 없으면 빈 글자입니다."""
    path = pass_path()
    if not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        value = _value_after_name(line, PASS_NAME)
        if value:
            return value
    return ""


def load_gemini_key() -> bool:
    """시작할 때 `.pass`의 열쇠만 환경 변수로 올립니다. 값은 돌려주지 않습니다."""
    value = read_gemini_key()
    if not value:
        os.environ.pop(ENV_NAME, None)
        return False
    os.environ[ENV_NAME] = value
    return True


def gemini_key_present() -> bool:
    """열쇠가 있는지만 확인합니다. 값은 돌려주지 않습니다."""
    if (os.getenv(ENV_NAME) or "").strip():
        return True
    return bool(read_gemini_key())
