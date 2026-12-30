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

from modules.config import gemini_key_present, load_gemini_key, pass_path  # noqa: E402


def main() -> int:
    path = pass_path()
    loaded = load_gemini_key()
    present = gemini_key_present()
    print(f"pass_file_exists: {path.is_file()}")
    print(f"gemini_key_loaded: {loaded}")
    print(f"gemini_key_present: {present}")
    return 0 if loaded and present else 1


if __name__ == "__main__":
    raise SystemExit(main())
