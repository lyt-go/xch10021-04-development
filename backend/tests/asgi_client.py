"""不依赖 httpx 的 ASGI 调用工具：直接驱动 Starlette 应用收发 JSON。"""
from __future__ import annotations

import json
from typing import Any


class AsgiJsonClient:
    def __init__(self, app):
        self.app = app

    async def _invoke(self, method: str, path: str, body: dict | None):
        raw_path, _, query = path.partition("?")
        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": raw_path,
            "raw_path": raw_path.encode(),
            "query_string": query.encode(),
            "headers": [(b"content-type", b"application/json")],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        payload = json.dumps(body or {}).encode()
        scope["headers"].append((b"content-length", str(len(payload)).encode()))
        chunks = [payload]
        received: list[dict[str, Any]] = []

        async def receive():
            if chunks:
                return {"type": "http.request", "body": chunks.pop(0), "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            received.append(message)

        await self.app(scope, receive, send)
        status = next(m["status"] for m in received if m["type"] == "http.response.start")
        data = b"".join(m.get("body", b"") for m in received if m["type"] == "http.response.body")
        return status, json.loads(data or b"null")

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, Any]:
        import asyncio

        return asyncio.run(self._invoke(method, path, body))

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body: dict | None = None):
        return self.request("POST", path, body)
