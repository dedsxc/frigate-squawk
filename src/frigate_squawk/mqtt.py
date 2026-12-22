"""MQTT input: subscribe to Frigate's review topic and reconnect forever."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiomqtt

from frigate_squawk.config import MqttConfig
from frigate_squawk.service import SquawkService

log = logging.getLogger(__name__)

MAX_BACKOFF = 30.0
MAX_PAYLOAD_BYTES = 64 * 1024


async def handle_message(service: SquawkService, raw: bytes | bytearray | str) -> None:
    """Parse one MQTT payload and hand it to the service. Never raises."""
    if len(raw) > MAX_PAYLOAD_BYTES:
        log.warning("ignoring oversized MQTT message (%d bytes)", len(raw))
        return
    try:
        payload: Any = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: deeply nested JSON
        log.warning("ignoring non-JSON MQTT message")
        return
    if not isinstance(payload, dict):
        log.warning("ignoring MQTT message that is not a JSON object")
        return
    try:
        await service.handle_event(payload)
    except Exception:
        log.warning("unexpected error while handling event", exc_info=True)


async def run_mqtt(config: MqttConfig, service: SquawkService) -> None:
    password = config.password()  # fails fast if password_env is set but the var is empty
    backoff = 1.0
    while True:
        try:
            async with aiomqtt.Client(
                hostname=config.host,
                port=config.port,
                username=config.username,
                password=password,
            ) as client:
                await client.subscribe(config.topic)
                log.info("mqtt connected to %s:%s (%s)", config.host, config.port, config.topic)
                backoff = 1.0
                async for message in client.messages:
                    payload = message.payload
                    if isinstance(payload, bytes | bytearray | str):
                        await handle_message(service, payload)
        except aiomqtt.MqttError as exc:
            log.warning("mqtt connection lost (%s), retrying in %.0fs", exc, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)
