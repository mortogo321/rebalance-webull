from datetime import datetime
from typing import Any

import httpx2
from pydantic import SecretStr

from app.brokers.webull import WebullKeys, sign

KEYS = WebullKeys(app_key="my-app-key", app_secret=SecretStr("my-app-secret"))


class FakeWebull:
    """Answers like https://developer.webull.co.th/apis/docs says"""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.answers: dict[str, Any] = {
            "/auth/tokens/create": {
                "token": "my-token",
                "expires_at": 1755486723000,
                "status": "NORMAL",
            },
            "/trading/accounts/list": [
                {"account_id": "1090369621183459328", "account_type": "CASH"},
                {"account_id": "another-account", "account_type": "CASH"},
            ],
        }

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        path = request.url.path
        time = datetime.fromisoformat(request.headers["x-timestamp"])
        # Nothing changed the request after it was signed
        headers = sign(request, KEYS, time, request.headers["x-signature-nonce"])
        assert headers.items() <= dict(request.headers).items()
        assert request.headers["x-version"] == "v3"
        assert "my-app-secret" not in f"{request.url} {request.headers.raw} {request.content!r}"
        if path != "/auth/tokens/create":
            assert request.headers["x-access-token"] == "my-token"
        answer = self.answers[path]
        if callable(answer):
            answer = answer(request)
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)


def error(status: int, message: str) -> httpx2.Response:
    return httpx2.Response(status, json={"error_code": "SOME_CODE", "message": message})
