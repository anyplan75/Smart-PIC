"""
제미나이 연결 모듈이 이 가상환경에 있는지 확인하고, 없으면 설치합니다.

열쇠 값은 읽거나 출력하지 않습니다.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "google-genai==3.12.0"


def module_ready() -> bool:
    try:
        import google.genai  # noqa: F401
    except ImportError:
        return False
    return True


def main() -> int:
    if module_ready():
        print("google_genai_ready: True")
        return 0
    print("google_genai_ready: False")
    pip = Path(sys.executable).with_name("pip")
    command = [str(pip if pip.exists() else sys.executable), "install", PACKAGE]
    if not pip.exists():
        command = [sys.executable, "-m", "pip", "install", PACKAGE]
    result = subprocess.run(command, cwd=str(ROOT), check=False)
    if result.returncode != 0 or not module_ready():
        print("google_genai_ready: False")
        return 1
    print("google_genai_ready: True")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
