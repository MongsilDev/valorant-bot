import httpx

# Riot Cloudflare 게이트는 httpx 기본 TLS 지문으로 통과한다 — curl_cffi 불필요.
# → curl_cffi TLS 지문 우회 불필요. 공유 python 컨테이너에 httpx 사전설치되어 배포 블로커 소멸.
# (curl_cffi는 향후 Cloudflare TLS 검사 강화 시 대비책으로만 가치 있음.)
_UA = "RiotClient/63.0.9.4909983.4789131 rso-auth (Windows;10;;Professional, x64)"


def new_session():
    return httpx.Client(
        follow_redirects=True,
        timeout=30.0,
        headers={"User-Agent": _UA},
    )
