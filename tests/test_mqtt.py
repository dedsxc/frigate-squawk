from __future__ import annotations

import json
import logging

import pytest

from frigate_squawk.config import AppConfig, MqttConfig
from frigate_squawk.mqtt import MAX_PAYLOAD_BYTES, handle_message, run_mqtt
from tests.conftest import FakeBackend, make, review


async def test_valid_message_reaches_service(config: AppConfig) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    await handle_message(service, json.dumps(review()).encode())
    await service.drain()
    assert len(backend.alerts) == 1


async def test_garbage_is_ignored(config: AppConfig, caplog: pytest.LogCaptureFixture) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    with caplog.at_level(logging.WARNING):
        await handle_message(service, b"not json")
        await handle_message(service, b"[1]")
    await service.drain()
    assert backend.alerts == []
    assert "ignoring non-JSON MQTT message" in caplog.text
    assert "ignoring MQTT message that is not a JSON object" in caplog.text


async def test_deeply_nested_json_does_not_kill_the_task(
    config: AppConfig, caplog: pytest.LogCaptureFixture
) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    hostile = b"[" * 30000 + b"]" * 30000  # under the size cap, over the recursion limit
    assert len(hostile) < MAX_PAYLOAD_BYTES
    with caplog.at_level(logging.WARNING):
        await handle_message(service, hostile)
        await handle_message(service, json.dumps(review()).encode())  # still alive
    await service.drain()
    assert "ignoring non-JSON MQTT message" in caplog.text
    assert len(backend.alerts) == 1


async def test_oversized_payload_is_dropped(
    config: AppConfig, caplog: pytest.LogCaptureFixture
) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    with caplog.at_level(logging.WARNING):
        padded = b" " * (MAX_PAYLOAD_BYTES + 1) + json.dumps(review()).encode()
        await handle_message(service, padded)
    await service.drain()
    assert backend.alerts == []
    assert "oversized MQTT message" in caplog.text


async def test_empty_password_env_fails_fast(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from frigate_squawk.config import ConfigError

    service, _ = make(config, FakeBackend())
    monkeypatch.setenv("MQ_PW", "")
    with pytest.raises(ConfigError, match="MQ_PW"):
        await run_mqtt(MqttConfig(password_env="MQ_PW"), service)
