import httpx

# 2026-07-13 실측: 순수 httpx로 Cloudflare 게이트(auth/authenticate.riotgames.com) 200 통과 확인.
# → curl_cffi TLS 지문 우회 불필요. 공유 python 컨테이너에 httpx 사전설치되어 배포 블로커 소멸.
# (curl_cffi는 향후 Cloudflare TLS 검사 강화 시 대비책으로만 가치 있음.)
_UA = "RiotClient/63.0.9.4909983.4789131 rso-auth (Windows;10;;Professional, x64)"


def new_session():
    # curl_cffi/requests는 기본 redirect 추종 → httpx 기본은 미추종이므로 follow_redirects=True로 맞춘다.
    # (reauth의 GET /authorize만 Location 헤더를 읽으려고 호출별로 follow_redirects=False로 끈다.)
    return httpx.Client(
        follow_redirects=True,
        timeout=30.0,
        headers={"User-Agent": _UA},
    )
