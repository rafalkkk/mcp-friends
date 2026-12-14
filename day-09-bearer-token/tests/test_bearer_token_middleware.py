import asyncio
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from main import (
    DATABASE_PERM,
    RANDOM_QUOTES_PERM,
    BearerToken,
    BearerTokenMiddleware,
    load_bearer_tokens,
)


class BearerTokenMiddlewareTests(unittest.TestCase):
    def setUp(self) -> None:
        today = date.today()
        self.token = BearerToken(
            value="abc123XY",
            valid_from=today - timedelta(days=1),
            valid_until=today + timedelta(days=1),
            permissions=frozenset({RANDOM_QUOTES_PERM}),
        )
        self.downstream_called = False

        async def downstream(_scope: Any, _receive: Any, send: Any) -> None:
            self.downstream_called = True
            await send(
                {"type": "http.response.start", "status": 204, "headers": []}
            )
            await send(
                {"type": "http.response.body", "body": b"", "more_body": False}
            )

        self.middleware = BearerTokenMiddleware(downstream, (self.token,))

    def request(
        self, path: str = "/random_quotes/mcp", authorization: str | None = None
    ) -> tuple[int, dict[str, Any] | None, dict[bytes, bytes]]:
        headers = (
            [(b"authorization", authorization.encode("ascii"))]
            if authorization is not None
            else []
        )
        messages: list[dict[str, Any]] = []
        scope: dict[str, Any] = {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": headers,
        }

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        asyncio.run(self.middleware(scope, receive, send))
        start = next(
            message
            for message in messages
            if message["type"] == "http.response.start"
        )
        body = next(
            message
            for message in messages
            if message["type"] == "http.response.body"
        )
        payload = json.loads(body["body"]) if body["body"] else None
        return (
            start["status"],
            payload if isinstance(payload, dict) else None,
            dict(start["headers"]),
        )

    def test_missing_token_is_unauthorized(self) -> None:
        status, body, headers = self.request()

        self.assertEqual(status, 401)
        self.assertEqual(body, {"detail": "missing bearer token"})
        self.assertNotIn(b"www-authenticate", headers)
        self.assertFalse(self.downstream_called)

    def test_expired_token_is_unauthorized(self) -> None:
        self.middleware.tokens = (
            BearerToken(
                value=self.token.value,
                valid_from=self.token.valid_from - timedelta(days=10),
                valid_until=date.today() - timedelta(days=1),
                permissions=self.token.permissions,
            ),
        )

        status, body, _headers = self.request(
            authorization=f"Bearer {self.token.value}"
        )

        self.assertEqual(status, 401)
        self.assertEqual(body, {"detail": "bearer token expired"})

    def test_future_token_is_unauthorized(self) -> None:
        self.middleware.tokens = (
            BearerToken(
                value=self.token.value,
                valid_from=date.today() + timedelta(days=1),
                valid_until=date.today() + timedelta(days=10),
                permissions=self.token.permissions,
            ),
        )

        status, body, _headers = self.request(
            authorization=f"Bearer {self.token.value}"
        )

        self.assertEqual(status, 401)
        self.assertEqual(body, {"detail": "bearer token is not yet valid"})

    def test_missing_permission_is_unauthorized(self) -> None:
        status, body, _headers = self.request(
            path="/database/mcp", authorization=f"Bearer {self.token.value}"
        )

        self.assertEqual(status, 401)
        self.assertEqual(body, {"detail": "bearer token does not have permission"})
        self.assertFalse(self.downstream_called)

    def test_valid_token_with_permission_is_allowed(self) -> None:
        status, body, _headers = self.request(
            authorization=f"Bearer {self.token.value}"
        )

        self.assertEqual(status, 204)
        self.assertIsNone(body)
        self.assertTrue(self.downstream_called)

    def test_unknown_token_is_unauthorized(self) -> None:
        status, body, _headers = self.request(authorization="Bearer unknown1")

        self.assertEqual(status, 401)
        self.assertEqual(body, {"detail": "invalid bearer token"})

    def test_loader_rejects_invalid_permission(self) -> None:
        token_data = {
            "tokens": [
                {
                    "token": "abc123XY",
                    "valid_from": "2026-01-01",
                    "valid_until": "2026-12-31",
                    "permissions": [DATABASE_PERM, "UNKNOWN_PERMISSION"],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tokens.json"
            path.write_text(json.dumps(token_data), encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "valid permissions"):
                load_bearer_tokens(path)


if __name__ == "__main__":
    unittest.main()
