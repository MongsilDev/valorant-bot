import os
import re
import sys

import sentry_sdk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# discord.py 로깅을 LoggingIntegration이 자동 수집한다. 재시도되는 네트워크 예외는 제외한다.
_NOISE_EXC_NAMES = (
    "TimeoutException", "ConnectTimeout", "ReadTimeout", "PoolTimeout",
    "ConnectError", "ReadError", "RemoteProtocolError",
    "ConnectionClosed", "ConnectionResetError", "GatewayNotFound",
    "TimeoutError", "WSServerHandshakeError", "ClientConnectorError",
    "ClientConnectorDNSError", "ClientOSError", "ConnectionTimeoutError",
)


def _sentry_before_send(event, hint):
    exc_info = hint.get("exc_info")
    if exc_info and getattr(exc_info[0], "__name__", "") in _NOISE_EXC_NAMES:
        return None
    return event


def _sentry_before_breadcrumb(crumb, hint):
    # 요청 기록 URL의 디스코드 상호작용 토큰과 조회 닉네임 제거
    data = crumb.get("data") or {}
    if "url" in data:
        data["url"] = re.sub(r"(/(?:webhooks|interactions)/\d+/)[^/?#]+", r"\1[token]",
                             data["url"].split("?", 1)[0])
    data.pop("http.query", None)
    return crumb


def _load_env():
    # python-dotenv 없이 쓰는 .env 최소 파서
    if os.path.exists(".env"):
        for line in open(".env"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


# 배포 직후 import 오류도 수집되도록 프로젝트 import보다 먼저 초기화
_load_env()
sentry_sdk.init(
    dsn=os.environ.get("SENTRY_DSN", ""),
    traces_sample_rate=0.1,
    before_send=_sentry_before_send,
    before_breadcrumb=_sentry_before_breadcrumb,
    # 핸들러 지역변수에 복호화된 인증 쿠키가 남아 있다. 기본 스크러버는 안 지운다.
    include_local_variables=False,
)

from bot.client import run  # noqa: E402

if __name__ == "__main__":
    run()
