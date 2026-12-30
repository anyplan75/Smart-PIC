"""
제미나이 열쇠가 올라왔는지만 확인합니다.

열쇠 값과 `.pass` 내용은 출력하지 않습니다.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.config import (  # noqa: E402
    app_key_path,
    gemini_key_present,
    gemini_key_status,
    load_gemini_key,
    pass_path,
)


def main() -> int:
    path = pass_path()
    loaded = load_gemini_key()
    present = gemini_key_present()
    status = gemini_key_status()
    print(f"pass_file_exists: {path.is_file()}")
    print(f"app_key_file_exists: {app_key_path().is_file()}")
    print(f"using_pass: {status['using_pass']}")
    print(f"app_key_saved: {status['saved']}")
    print(f"gemini_key_loaded: {loaded}")
    print(f"gemini_key_present: {present}")
    return 0 if loaded and present else 1


if __name__ == "__main__":
    raise SystemExit(main())
