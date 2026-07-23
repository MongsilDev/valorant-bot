from curl_cffi import requests

IMPERSONATE = "chrome"


def new_session():
    s = requests.Session(impersonate=IMPERSONATE)
    s.headers.update({
        "User-Agent": "RiotClient/63.0.9.4909983.4789131 rso-auth (Windows;10;;Professional, x64)",
    })
    return s
