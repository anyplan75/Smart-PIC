# Smart-PIC

사진과 음악을 받아 움직이는 영상으로 만드는 도구입니다.
1단계는 사진 정리와 컷 시간 나누기, 2단계는 움직임·색보정·최종 `final.mp4` 입니다.
화면(앱)은 아직 없습니다.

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

# 1단계: 생성 → 전처리 → 음악 분석
.venv/bin/python -m server.cli run --name "영상시험" --photos samples/generated/photos --audio samples/generated/beat.wav

# 2단계: 움직임부터 final.mp4까지 (프로젝트 폴더 이름은 실행 결과에 나옵니다)
.venv/bin/python -m server.cli video --project 프로젝트폴더이름 --preset "따뜻한 필름" --fit blur_pillar

# 서버를 켭니다
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8765

# 다른 터미널에서 검증
.venv/bin/python scripts/verify_phase1.py
.venv/bin/python scripts/verify_phase2.py
```

자세한 폴더 설명은 `전체구조안내서.md`를 보세요.
