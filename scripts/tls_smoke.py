import sys
sys.path.insert(0, ".")
from src.http import new_session

s = new_session()
# Cloudflare 뒤 auth 엔드포인트. 200/4xx JSON이면 통과(TLS OK), 403 Cloudflare challenge면 차단.
r = s.post("https://auth.riotgames.com/api/v1/authorization", json={
    "client_id": "play-valorant-web-prod",
    "nonce": "1",
    "redirect_uri": "https://playvalorant.com/opt_in",
    "response_type": "token id_token",
    "scope": "account openid",
})
print("status:", r.status_code)
print("body head:", r.text[:200])
