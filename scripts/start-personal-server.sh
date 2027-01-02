#!/bin/zsh
# Smart-PIC 맥 서버를 이 맥 안에서만 켭니다. 비밀 값은 이 파일에 적지 않습니다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  echo "먼저 Python 가상환경을 만들어 주세요."
  echo "python3.12 -m venv .venv"
  echo ".venv/bin/pip install -r requirements.txt"
  exit 1
fi

if ! "$ROOT/.venv/bin/python" "$ROOT/scripts/ensure_gemini_module.py"; then
  echo "제미나이 연결 모듈을 설치하지 못했습니다."
  exit 1
fi

if [[ ! -d "$ROOT/app/node_modules" ]]; then
  echo "화면 파일을 처음 준비합니다."
  (cd "$ROOT/app" && npm install)
fi

echo "맥 편집 화면 파일을 넣습니다."
(cd "$ROOT/app" && npm run build)

PORT="${SMARTPIC_PORT:-43300}"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "이미 ${PORT} 포트에서 서버가 켜져 있습니다."
  open "http://127.0.0.1:${PORT}/"
  exit 0
fi

export SMARTPIC_HOST="127.0.0.1"
export SMARTPIC_PORT="$PORT"
export SMARTPIC_PERSONAL="1"

echo "이 맥에서만 쓰는 서버를 켭니다."
open "http://127.0.0.1:${PORT}/" || true
exec "$ROOT/.venv/bin/python" -m server.main
