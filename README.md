# valorant-bot

VALORANT 오늘의 상점을 Discord에서 조회하는 봇입니다.\
Riot 계정을 QR로 연동해 쓰는 비공식 도구이므로 본인 계정에만, 본인 책임으로 씁니다.

## 기능

- `/계정`: Riot Mobile 앱 QR 스캔으로 계정 연동과 해제.\
  응답은 본인에게만 보임
- `/상점`: 오늘의 상점, 야시장, 번들, 장식을 버튼으로 바꿔 가며 조회.\
  위쪽에 VP와 KC 잔액, 초기화까지 남은 시간을 고정해 표시
- `/랭크`: 현재 티어와 RR, 피크 랭크, 이번 액트 승패, 최근 경쟁전 승패와 KD, HS, ADR, ACS, 계정 레벨과 타이틀을 플레이어 카드와 함께 보여 줌.\
  봇에 연동한 유저를 멘션하거나 `이름#태그`를 넣어 다른 사람도 조회 가능
- `/맵추첨`: 맵 무작위 추첨, 다시 뽑기 버튼
- `/팀추첨`: 음성채널 인원을 티어 역할 가중치로 5대5 팀에 배정, 배정 뒤 통화방 이동 버튼
- 스킨 이름, 아이콘, 티어 정보는 valorant-api.com 메타데이터에서 읽고 파일에 캐시

## 동작 방식

QR 로그인으로 받은 인증 쿠키를 Fernet으로 암호화해 SQLite에 보관하고, 조회할 때마다 그 쿠키로 다시 인증해 Riot 비공식 스토어 API에서 상점과 지갑을 읽습니다.\
다시 인증할 때마다 Riot이 새로 내준 쿠키를 저장해 세션을 이어 갑니다.\
야시장, 번들, 장식, 지갑은 따로따로 조회해 하나가 실패해도 나머지는 표시합니다.

## 실행

```bash
pip install -r requirements.txt
cp .env.example .env
python main_bot.py
```

`/팀추첨`을 쓰려면 Discord Developer Portal의 Bot 설정에서 Server Members Intent를 켜야 합니다.

## 설정

| 키 | 설명 |
|---|---|
| DISCORD_TOKEN | Discord 봇 토큰 |
| FERNET_KEY | 인증 쿠키 암호화 키.<br>`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` 로 생성 |
| GUILD_ID | 선택, 지정하면 해당 서버에 슬래시 명령을 바로 동기화 |
| SENTRY_DSN | 선택, 지정하면 오류를 Sentry로 전송 |
