# Smart-PIC — 에이전트 안내

## 포트

- 원본은 `/Users/anyplan/Dev/포트배정.md` 입니다.
- 이 앱 대역은 **43300–43399** 입니다. 여는 번호: 서버 43300, 화면 43330, 폰 43331, 패드 43332.
- 다른 앱 번호를 쓰지 않습니다.
- 3000·5173·8080·9000처럼 다른 회사 앱이 흔히 쓰는 번호와, 다른 우리 앱 번호는 쓰지 않습니다.

맥 화면은 파이널 컷 프로용 고품질 개별 영상 컷 일괄 생성기입니다. 여러 사진을 각각 효과 있는 MP4 또는 MOV로 바꿔 지정 폴더에 저장하는 일만 합니다. 배경음악, 박자 분석, 전체 영상 합치기, 시나리오·자막은 맥 앱에 없습니다. Python + FastAPI 백엔드가 있습니다. 맥 촬영 컷은 제미나이가 사진마다 남길 구도를 정한 뒤, 기본 오버스캔 1.25배로 움직입니다. 돌리는 12~18% 확대·축소, 팬·틸트·트럭은 10~15% 이동합니다. 확대는 최대 1.55배이고, 4배까지 키워 구도를 없애지 않습니다. 일괄 방식은 2D, 2.5D, AI입니다. AI가 실패하면 그 컷만 2.5D로 바꿉니다. 앱은 맥·폰·패드 세 개이고, 세 앱은 합치지 않습니다. 폰과 패드는 그 기기에서 되는 2D 작업만 합니다.

## 먼저 읽을 것

- `전체구조안내서.md` — 구조·비밀 이름·다시 실행 순서의 원본. 이 파일과 다르면 안내서가 맞습니다.

## 실행·검사 (Python 3.12, Apple Silicon)

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/make_samples.py
.venv/bin/python -m server.cli run --name "영상시험" --photos samples/generated/photos --audio samples/generated/beat.wav
.venv/bin/python -m server.cli video --project 프로젝트폴더이름 --preset "따뜻한 필름" --fit blur_pillar
.venv/bin/python -m server.cli video --project 프로젝트폴더이름 --preset "웅장한 회고" --fit crop
.venv/bin/python -m server.cli motion --project 프로젝트폴더이름 --mode 25d --inpaint opencv --virtual-focus
.venv/bin/python scripts/fetch_lama.py
.venv/bin/python -m server.cli motion --project 프로젝트폴더이름 --mode 25d --inpaint lama --virtual-focus
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 43300
cd app && npm install && npm run dev
.venv/bin/python scripts/verify_phase1.py
.venv/bin/python scripts/verify_phase2.py
.venv/bin/python scripts/verify_25d.py
.venv/bin/python scripts/verify_web.py
.venv/bin/python scripts/verify_ai.py
```

제미나이 열쇠는 `~/Dev/.pass`를 먼저 읽고, 그 파일이 없거나 제미나이 키가 없으면 맥 앱 설정에 넣은 키(`secrets/gemini.secret`)를 씁니다. 키 값은 코드·화면·로그에 넣지 않습니다. Runway를 쓸 때만 `secrets/.env`의 `RUNWAY_API_KEY`를 둡니다. 유료 Veo 호출은 기본으로 꺼져 있습니다.

화면 개발은 서버를 켠 뒤 `http://127.0.0.1:43330`을 엽니다.

맥 앱은 `scripts/build-mac-app.sh`로 만든 뒤 `Smart-PIC.app`을 더블클릭합니다. 폰은 `phone/`, 패드는 `pad/`에서 `npm run build && npx cap sync ios` 뒤에 시뮬레이터로 엽니다. Xcode 명령 앞에는 `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer`를 붙입니다. 예전 합친 앱 내보내기는 `scripts/ios-testflight-upload.sh`를 쓰고, 열쇠는 `~/.appstoreconnect/private_keys`만 읽습니다. 열쇠 값은 출력하지 않습니다.

기본 `python3`가 3.15이면 위처럼 `python3.12`로 가상환경을 만듭니다. 과학 계산 묶음이 3.15용으로 아직 없을 수 있습니다.
영상 만들기는 FFmpeg가 필요합니다.
2.5D는 처음 실행 때 Depth Anything V2 가중치를 `cache/hf`에 받습니다. 이 폴더는 git에 올리지 않습니다.
LaMa 가중치는 `scripts/fetch_lama.py`로 `cache/lama`에 받습니다. 메인 `.venv`의 numpy, pillow, torch 버전은 바꾸지 않습니다.
16GB 맥에서는 소형 모델을 기본으로 씁니다.

## 꼭 지킬 것

- 비밀 값은 코드·문서·커밋·로그에 쓰지 않습니다. 이름만 적습니다.
- `.env`, `secrets/.env`를 스테이징·커밋하지 않습니다.
- `projects/` 안의 실행 결과, `samples/generated/`, `cache/`는 git에 올리지 않습니다.
- `main`에 직접 푸시하지 않습니다. 작업 브랜치에서 PR로 합칩니다.
- EXE, 빌드 산출물, 긴 로그 전체는 읽거나 커밋하지 않습니다.
- 영상 후처리는 1차(컷별 색보정)와 2차(연결·제목·음향)를 한 명령으로 합치지 않습니다.

## 작업 방식

- 시작: 이 파일 → `전체구조안내서.md` → `작업인계.md` → `작업일지.md` 맨 위 2~3개.
- 작업을 마치거나 멈출 때 `작업일지.md` 맨 위에 항목을 넣고, `작업인계.md`를 갱신합니다.
- 구조가 바뀌면 `전체구조안내서.md`도 같이 고칩니다.

## 실행 파일 (EXE 폴더)

- 나중에 설치 파일을 만들면 `EXE/<기기>/`에 둡니다. 지금은 해당 없음.
- `EXE/`는 git에 올리지 않습니다.
