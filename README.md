# valorant-bot

VALORANT 오늘의 상점을 Discord에서 조회하는 봇. Riot 계정을 QR로 연동해 쓰는 비공식 툴이므로 본인 계정만 자기 책임하에 사용해야 한다.

## 기능

- `/계정`: Riot Mobile 앱 QR 스캔으로 계정 연동과 해제. 응답은 본인에게만 보인다
- `/상점`: 오늘의 상점, 야시장, 번들, 장식을 버튼으로 전환 조회. 상단에 VP와 KC 잔액, 초기화까지 남은 시간 고정
- `/랭크`: 랭크 프로필 조회. 현재 티어와 RR, 피크 랭크, 시즌 전적, 계정 레벨, 최근 RR 변동, 모스트 요원을 플레이어 카드와 함께 보여준다. 멘션(봇에 연동한 유저)이나 `이름#태그`로 다른 사람 조회 가능
- `/맵추첨`: 맵 랜덤 추첨, 다시 뽑기 버튼
- `/팀추첨`: 음성채널 인원을 티어 역할 가중치로 5대5 팀에 배정, 배정 후 통화방 이동 버튼
- 스킨 이름, 아이콘, 티어 정보는 valorant-api.com 메타데이터로 해석하고 파일에 캐시한다

## 동작 방식

QR 로그인으로 받은 인증 쿠키를 Fernet으로 암호화해 SQLite에 보관하고, 조회할 때마다 쿠키로 재인증해 Riot 비공식 스토어 API에서 스토어프론트와 지갑을 읽는다. 재인증할 때마다 Riot이 재발급한 쿠키를 다시 저장해 세션을 계속 연장한다. 야시장, 번들, 장식, 지갑 조회는 각각 독립적으로 처리해 하나가 실패해도 나머지는 표시한다.

## 실행

```bash
pip install -r requirements.txt
cp .env.example .env
python main_bot.py
```

봇 없이 터미널에서 본인 상점만 확인하려면 `python main.py`를 실행한다.

## 설정

| 키 | 설명 |
|---|---|
| DISCORD_TOKEN | Discord 봇 토큰 |
| FERNET_KEY | 인증 쿠키 암호화 키. `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` 로 생성 |
| GUILD_ID | 선택. 지정하면 해당 서버에 슬래시 명령을 즉시 동기화 |
| SENTRY_DSN | 선택. 지정하면 오류를 Sentry로 전송 |
