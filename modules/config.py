"""
제미나이 열쇠를 읽습니다.

열쇠 값은 코드에 넣지 않습니다. ~/Dev/.pass 가 있고 제미나이 키가 있으면
그걸 먼저 읽고, 없으면 앱 설정에 넣은 키를 씁니다.
환경 변수 GEMINI_API_KEY 로만 올립니다. 화면이나 로그에는 보내지 않습니다.
"""

from __future__ import annotations

import os
import pwd
from pathlib import Path

PASS_NAME = "GEMINI API"
ENV_NAME = "GEMINI_API_KEY"
APP_KEY_NAME = "gemini.secret"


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


def app_key_path() -> Path:
    """앱 설정에 넣은 키 파일. git에 올리지 않습니다."""
    return Path(__file__).resolve().parent.parent / "secrets" / APP_KEY_NAME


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


def read_pass_gemini_key() -> str:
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


def read_app_gemini_key() -> str:
    """앱 설정에 저장한 키만 읽습니다. 없으면 빈 글자입니다."""
    path = app_key_path()
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def read_gemini_key() -> str:
    """`.pass`를 먼저 읽고, 쓸 키가 없으면 앱에 넣은 키를 읽습니다."""
    value = read_pass_gemini_key()
    if value:
        return value
    return read_app_gemini_key()


def save_app_gemini_key(value: str) -> None:
    """앱 설정 키를 비밀 파일에만 저장합니다. 값은 돌려주지 않습니다."""
    key = str(value or "").strip()
    if not key:
        raise ValueError("제미나이 키를 넣어 주세요.")
    path = app_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    load_gemini_key()


def gemini_key_status() -> dict[str, bool | str]:
    """화면에 보여 줄 상태만 만듭니다. 키 값은 넣지 않습니다."""
    using_pass = bool(read_pass_gemini_key())
    saved = bool(read_app_gemini_key())
    present = bool(read_gemini_key())
    if using_pass:
        note = "이 맥의 비밀 파일에서 제미나이 키를 읽고 있습니다. 앱에 넣은 키는 그 파일이 없을 때만 씁니다."
    elif saved:
        note = "앱에 넣은 제미나이 키를 쓰고 있습니다. 키 값은 다시 보여 주지 않습니다."
    else:
        note = "제미나이 키가 없습니다. 아래에 키를 넣어 주세요."
    return {
        "present": present,
        "saved": saved,
        "using_pass": using_pass,
        "note": note,
    }


def load_gemini_key() -> bool:
    """시작할 때 쓸 키만 환경 변수로 올립니다. 값은 돌려주지 않습니다."""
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
