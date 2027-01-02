# Smart-PIC

사진과 음악을 받아 움직이는 영상으로 만드는 도구입니다.
1단계는 사진 정리와 컷 시간 나누기, 2단계는 움직임·색보정·최종 `final.mp4`,
이어서 깊이 지도로 앞뒤가 다른 속도로 움직이는 2.5D 컷을 만듭니다.
화면의 기본 흐름은 짧습니다. 사진을 넣고, 필요하면 배경음악을 고르고, 바로 결과를 받습니다. 스토리보드와 세부 설정은 필요할 때만 엽니다. 사진만 짧은 영상으로 바꾸는 단순 변환도 있습니다. 맥에서는 완성 영상과 Final Cut용 `timeline.fcpxml`을 저장합니다.
AI 컷은 Runway로 만들 수 있고, 열쇠가 없으면 그 컷만 2.5D로 바꿉니다.
앱은 맥·폰·패드 세 개입니다. 화면 스타일은 같고, 사진을 여러 장 한꺼번에 다룰 수 있습니다. 영상은 맥 앱에서만 만듭니다. 폰과 패드는 그 기기에서 되는 2D 미리보기와 짧은 영상을 만듭니다. 세부 설정에서 움직임, 길이, 화면 비율, 세로 사진 맞춤, 색감, 전환, 제목을 고를 수 있습니다.
맥에서는 `/Users/anyplan/Dev/Smart-PIC/Smart-PIC.app`을 더블클릭합니다. 자세한 설치는 `맥설치안내.md`를 보세요.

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

# 2.5D: 앞은 빠르게, 뒤는 천천히 움직이는 컷
.venv/bin/python -m server.cli motion --project 프로젝트폴더이름 --mode 25d --inpaint opencv --virtual-focus

# 고품질 빈틈 메우기(LaMa). 메인 numpy/pillow/torch 는 바꾸지 않습니다.
.venv/bin/python scripts/fetch_lama.py
.venv/bin/python -m server.cli motion --project 프로젝트폴더이름 --mode 25d --inpaint lama --virtual-focus

# 서버를 켭니다
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 43300

# 다른 터미널에서 화면
cd app && npm install && npm run dev
# 브라우저에서 http://127.0.0.1:43330

# 아이폰 앱 화면 파일을 다시 넣을 때
cd app && npm run build && npx cap sync ios

# 검증
.venv/bin/python scripts/verify_phase1.py
.venv/bin/python scripts/verify_phase2.py
.venv/bin/python scripts/verify_25d.py
.venv/bin/python scripts/verify_web.py
.venv/bin/python scripts/verify_ai.py
```

2.5D는 16GB 맥에서 소형 깊이 모델을 기본으로 씁니다.
이미 만든 컷은 다시 만들지 않습니다.
LaMa 가중치가 있으면 `--inpaint lama`로 빈틈을 메웁니다.
가중치가 없거나 실행이 실패하면 앱이 멈추지 않고 OpenCV로 되돌립니다.

자세한 폴더 설명은 `전체구조안내서.md`를 보세요.
