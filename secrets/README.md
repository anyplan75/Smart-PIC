# 비밀 파일 자리

실제 비밀 값은 `secrets/.env`에만 둡니다. 이 폴더의 `.env`는 git에 올라가지 않습니다.
Runway 열쇠 이름은 `RUNWAY_API_KEY` 입니다. 값은 여기에 적지 않습니다. 예시 항목 이름은 `.env.example`을 보세요.
맥 서버는 이 맥 안에서만 켭니다. 서버를 켤 때 만들어질 수 있는 상태 파일 `secrets/connect-status.json`도 git에 올리지 않습니다.
