# valorant-bot

VALORANT 오늘의 상점을 Discord에서 조회하는 봇. Riot 계정을 QR로 연동하면 `/상점`으로 오늘의 스킨·야시장·번들·장식과 잔액(VP/KC)을 바로 확인한다. 소규모 지인 서버용(다인).

## 주요 기능

- `/계정` — Riot Mobile QR로 계정 연동/해제(본인만, 비공개 응답)
- `/상점` — 오늘의 상점·야시장·번들·장식을 버튼으로 전환 조회, 상단에 잔액(VP/KC) 고정
- 아이템 티어별 대표색, 상점별 남은시간·초기화 시각 표시
- 스킨·아이템 이름/아이콘, 티어 정보는 valorant-api.com 메타데이터로 해석(파일 캐시)

## 동작 방식

Riot Sign-On QR 로그인으로 받은 ssid를 Fernet으로 암호화해 SQLite에 보관하고, 조회 시 ssid로 재인증(reauth)해 스토어프론트·지갑을 읽는다. 인증·조회는 스레드로 병렬화하고, 선택 상점(야시장·번들·장식·지갑)은 개별 best-effort로 처리해 하나가 실패해도 나머지는 표시한다. 응답은 discord.py 임베드로 렌더한다.

## 기술 스택

Python, discord.py, httpx, pydantic, aiosqlite, cryptography(Fernet). 데이터 소스는 Riot 비공식 스토어 API·valorant-api.com. NAS(PMC) 상시 구동.

## 제약

비공식 툴 — 본인 계정만, 자기 책임하에 이용. ssid는 계정 접근 자격이라 암호화 보관하며 저장소·전송 대상에서 제외한다.
