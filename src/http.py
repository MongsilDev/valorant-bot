import httpx

# Riot Cloudflare 게이트는 httpx 기본 TLS 지문으로 통과한다.
_UA = "RiotClient/63.0.9.4909983.4789131 rso-auth (Windows;10;;Professional, x64)"


def new_session():
    return httpx.Client(
        follow_redirects=True,
        timeout=30.0,
        headers={"User-Agent": _UA},
    )
