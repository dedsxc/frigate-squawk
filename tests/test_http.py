from __future__ import annotations

import httpx
import pytest

from frigate_squawk.config import AppConfig
from frigate_squawk.http import MAX_BODY_BYTES, create_app
from frigate_squawk.service import SquawkService
from tests.conftest import FakeBackend, make, review

TOKEN = "s3cret-token-for-tests"


def client(
    config: AppConfig, backend: FakeBackend, token: str | None = None
) -> tuple[httpx.AsyncClient, SquawkService]:
    service = make(config, backend)[0]
    transport = httpx.ASGITransport(app=create_app(service, token))
    return httpx.AsyncClient(transport=transport, base_url="http://test"), service


async def test_healthz(config: AppConfig) -> None:
    http, _ = client(config, FakeBackend())
    async with http:
        resp = await http.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_webhook_accepts_then_cooldown(config: AppConfig) -> None:
    backend = FakeBackend()
    http, service = client(config, backend)
    async with http:
        first = await http.post("/webhook/frigate", json=review())
        second = await http.post("/webhook/frigate", json=review())
    await service.drain()
    assert first.json() == {"result": "accepted"}
    assert second.json() == {"result": "cooldown"}
    assert len(backend.alerts) == 1


async def test_webhook_ignores_non_alert(config: AppConfig) -> None:
    backend = FakeBackend()
    http, service = client(config, backend)
    async with http:
        resp = await http.post("/webhook/frigate", json=review(severity="detection"))
    await service.drain()
    assert resp.status_code == 200
    assert resp.json() == {"result": "ignored"}
    assert backend.alerts == []


async def test_webhook_rejects_non_object_and_bad_json(config: AppConfig) -> None:
    http, _ = client(config, FakeBackend())
    async with http:
        array = await http.post("/webhook/frigate", json=[1, 2])
        junk = await http.post("/webhook/frigate", content=b"{nope")
        deep = await http.post("/webhook/frigate", content=b"[" * 20000 + b"]" * 20000)
    assert array.status_code == 422
    assert junk.status_code == 422
    assert deep.status_code == 422


async def test_webhook_rejects_oversized_body(config: AppConfig) -> None:
    backend = FakeBackend()
    http, service = client(config, backend)
    big = b'{"pad": "' + b"x" * MAX_BODY_BYTES + b'"}'
    async with http:
        resp = await http.post("/webhook/frigate", content=big)
    await service.drain()
    assert resp.status_code == 413
    assert backend.alerts == []


async def test_webhook_rejects_oversized_chunked_body(config: AppConfig) -> None:
    http, _ = client(config, FakeBackend())

    async def chunks() -> object:
        for _ in range(MAX_BODY_BYTES // 1024 + 2):
            yield b"x" * 1024  # no content-length header: the stream is counted

    async with http:
        resp = await http.post("/webhook/frigate", content=chunks())  # type: ignore[arg-type]
    assert resp.status_code == 413


async def test_webhook_non_ascii_content_length_is_not_a_500(config: AppConfig) -> None:
    backend = FakeBackend()
    http, service = client(config, backend)
    # b"\xb2" is "²": str.isdigit() is True for it but int() raises ValueError
    headers = [(b"content-length", b"\xb2"), (b"content-type", b"application/json")]
    async with http:
        resp = await http.post("/webhook/frigate", content=b"{}", headers=headers)
    await service.drain()
    assert resp.status_code < 500
    assert backend.alerts == []


async def test_token_required_when_configured(config: AppConfig) -> None:
    backend = FakeBackend()
    http, service = client(config, backend, token=TOKEN)
    async with http:
        none = await http.post("/webhook/frigate", json=review())
        wrong = await http.post("/webhook/frigate", json=review(), headers={"X-Squawk-Token": "no"})
        right = await http.post(
            "/webhook/frigate", json=review(), headers={"X-Squawk-Token": TOKEN}
        )
        health = await http.get("/healthz")  # liveness probes carry no token
    await service.drain()
    assert (none.status_code, wrong.status_code) == (401, 401)
    assert right.status_code == 200
    assert right.json() == {"result": "accepted"}
    assert health.status_code == 200
    assert len(backend.alerts) == 1


@pytest.mark.parametrize("header", [None, "anything"])
async def test_no_token_configured_means_open(config: AppConfig, header: str | None) -> None:
    http, _ = client(config, FakeBackend())
    headers = {} if header is None else {"X-Squawk-Token": header}
    async with http:
        resp = await http.post("/webhook/frigate", json=review(), headers=headers)
    assert resp.status_code == 200
