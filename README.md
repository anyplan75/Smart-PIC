# Smart-PIC

사진과 음악을 받아, 나중에 영상으로 이어 붙일 수 있게 **사진을 정리하고 컷 시간을 나누는** 도구입니다.
지금 저장소에는 1단계(백엔드)만 있습니다. 화면(앱)과 실제 영상 합성은 아직 없습니다.

## 처음 한 번

맥(Apple Silicon)에서 Python 3.12를 씁니다. 기본 `python3`가 3.15이면 아래처럼 3.12로 가상환경을 만듭니다.

```bash
cd /Users/anyplan/Dev/Smart-PIC
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## 바로 시험하기

```bash
# 샘플 사진과 짧은 시험 음원을 만듭니다
.venv/bin/python scripts/make_samples.py

# 명령줄에서 생성 → 전처리 → 음악 분석을 한 번에
.venv/bin/python -m server.cli run --name "" --photos samples/generated/photos --audio samples/generated/beat.wav

# 서버를 켭니다
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8765

# 다른 터미널에서 전체 검증
.venv/bin/python scripts/verify_phase1.py
```

자세한 폴더 설명은 `전체구조안내서.md`를 보세요.
