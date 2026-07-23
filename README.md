# valorant-bot

VALORANT 오늘의 상점 조회. **Phase 0 = 로컬 CLI 인증 프로토타입** (curl_cffi TLS 우회 +
QR/Riot Mobile 로그인 + storefront). 이후 Phase 1에서 Discord 멀티유저 봇으로 Synology 이관.

## 실행

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python main.py
```

- 최초 실행: 터미널에 QR 표시 → **Riot Mobile 앱으로 스캔·승인** → 오늘 상점 출력
- 이후 실행: `.cache/ssid.txt` 캐시로 **무QR 재인증**

QR을 폰에서 직접 열려면 `.cache/login_qr.png` 또는 출력된 `qrlogin.riotgames.com/...` URL 사용.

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

- `src/http.py` — curl_cffi 세션(impersonate=chrome, Cloudflare TLS 우회)
- `src/riot_auth.py` — QR 로그인 / reauth / entitlements / puuid / shard
- `src/store.py` — storefront 조회 + 파싱
- `src/valapi.py` — 스킨 메타 해석 + 캐시
- `src/models.py` — pydantic 모델

> 비공식 툴. storefront는 Riot 공개 API 아님. 본인 계정·자기 책임.
> 설계: `docs/superpowers/specs/2026-07-13-valorant-store-qr-auth-design.md`
> QR 플로우: `docs/qr-flow-findings.md`
