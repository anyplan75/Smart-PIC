# Smart-PIC — 에이전트 안내

사진과 음악을 받아 프로젝트 폴더를 만들고, 사진을 전처리한 뒤 음악에 맞춰 컷 시간을 나누는 도구입니다.
지금은 Python + FastAPI 백엔드 1단계입니다. 화면(`app/`)과 영상 합성은 아직 없습니다.

## 먼저 읽을 것

- `전체구조안내서.md` — 구조·비밀 이름·다시 실행 순서의 원본. 이 파일과 다르면 안내서가 맞습니다.

## 실행·검사 (Python 3.12, Apple Silicon)

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/make_samples.py
.venv/bin/python -m server.cli run --name "" --photos samples/generated/photos --audio samples/generated/beat.wav
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8765
.venv/bin/python scripts/verify_phase1.py
```

기본 `python3`가 3.15이면 위처럼 `python3.12`로 가상환경을 만듭니다. 과학 계산 묶음이 3.15용으로 아직 없을 수 있습니다.

## 꼭 지킬 것

- 비밀 값은 코드·문서·커밋·로그에 쓰지 않습니다. 이름만 적습니다.
- `.env`, `secrets/.env`를 스테이징·커밋하지 않습니다.
- `projects/` 안의 실행 결과와 `samples/generated/`는 git에 올리지 않습니다.
- `main`에 직접 푸시하지 않습니다. 작업 브랜치에서 PR로 합칩니다.
- EXE, 빌드 산출물, 긴 로그 전체는 읽거나 커밋하지 않습니다.

## 작업 방식

- 시작: 이 파일 → `전체구조안내서.md` → `작업인계.md` → `작업일지.md` 맨 위 2~3개.
- 작업을 마치거나 멈출 때 `작업일지.md` 맨 위에 항목을 넣고, `작업인계.md`를 갱신합니다.
- 구조가 바뀌면 `전체구조안내서.md`도 같이 고칩니다.

## 실행 파일 (EXE 폴더)

- 나중에 설치 파일을 만들면 `EXE/<기기>/`에 둡니다. 지금은 해당 없음.
- `EXE/`는 git에 올리지 않습니다.
