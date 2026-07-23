# valorant-bot

VALORANT 오늘의 상점 조회. **Phase 1 = Discord 멀티유저 봇** (httpx + QR/Riot Mobile
로그인 + storefront). 유저별 ssid를 Fernet 암호화 저장하고, 출력은 전부 Discord
Components V2 `LayoutView`(embed 미사용).

## Discord 봇 실행 (Phase 1)

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env    # DISCORD_TOKEN, FERNET_KEY 채우기
.venv/bin/python main_bot.py
```

- `FERNET_KEY` 생성: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- 명령어:
  - `/계정` (본인만) — 연동 상태 + `[로그인]`/`[로그아웃]` 버튼. 로그인은 QR을
    ephemeral로 표시 → **Riot Mobile 앱으로 스캔·승인** → ssid 암호화 저장.
  - `/상점` (채널 공개) — 오늘 상점 4종(한글 스킨명 + VP + 아이콘 + 상대 타임스탬프 갱신시각).

## CLI 실행 (Phase 0, 단일 계정)

```bash
.venv/bin/python main.py
```

- 최초 실행: 터미널에 QR 표시 → **Riot Mobile 앱으로 스캔·승인** → 오늘 상점 출력
- 이후 실행: `.cache/ssid.txt` 캐시로 **무QR 재인증**

## 동작

1. `authenticate.riotgames.com/api/v1/login` (qrcode) → suuid 발급 → 폴링 승인 → login_token
2. `login-token`(204) → `authorization`(200) → access_token + **ssid** 쿠키
3. ssid로 `play-valorant-web-prod` reauth → valorant 토큰
4. entitlements + PUUID + shard(토큰 dat.r) + client_version(valorant-api)
5. `pd.{shard}.a.pvp.net/store/v2/storefront/{puuid}` → SkinsPanelLayout 파싱
6. valorant-api.com으로 스킨 UUID → 이름/가격 해석

## 테스트

```bash
.venv/bin/python -m pytest -v   # store/valapi 파싱
```

## 구조

인증·조회 코어 (`src/`):
- `src/http.py` — httpx 세션(Cloudflare 게이트 통과 실측 확인, 표준 TLS)
- `src/riot_auth.py` — QR 로그인 / reauth / entitlements / puuid / shard / `poll_once`
- `src/store.py` — storefront 조회 + 파싱
- `src/valapi.py` — 스킨 메타 해석(ko-KR) + 언어별 캐시
- `src/models.py` — pydantic 모델

Discord 봇 (`bot/`):
- `bot/store_db.py` — aiosqlite + Fernet ssid 암호화 저장
- `bot/session.py` — async↔sync 브리지(`asyncio.to_thread`), 상점 조회·로그인 플로우
- `bot/views.py` — Components V2 LayoutView(상점·안내·로그인)
- `bot/commands.py` — `/계정`·`/상점` 핸들러
- `bot/client.py` / `main_bot.py` — 클라이언트·엔트리

> 비공식 툴. storefront는 Riot 공개 API 아님. 본인 계정·자기 책임. 멀티유저는 타인
> 세션 custody 책임 — ssid Fernet 암호화·최소 저장·`/계정` 로그아웃 제공.
> 설계: `docs/superpowers/specs/2026-07-23-valorant-discord-store-bot-design.md`
> 플랜: `docs/superpowers/plans/2026-07-23-valorant-discord-store-bot.md`
> QR 플로우: `docs/qr-flow-findings.md`
