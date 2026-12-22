"""CLI entry point: "frigate-squawk" (config path from the SQUAWK_CONFIG env var)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys

import uvicorn

from frigate_squawk.config import AppConfig, ConfigError, load_config
from frigate_squawk.http import create_app
from frigate_squawk.mqtt import run_mqtt
from frigate_squawk.service import SquawkService

log = logging.getLogger("frigate_squawk")


async def run(config: AppConfig) -> None:
    service = SquawkService(config)
    tasks: list[asyncio.Task[None]] = []
    if config.http.enabled:
        host, port = config.http.host_port
        app = create_app(service, config.http.token())
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_config=None))
        tasks.append(asyncio.create_task(server.serve()))
    if config.mqtt.enabled:
        tasks.append(asyncio.create_task(run_mqtt(config.mqtt, service)))
    try:
        # Return as soon as one input stops (uvicorn does on SIGINT/SIGTERM), then stop the rest.
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await service.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        config = load_config()
        if missing := config.missing_secrets():
            raise ConfigError(f"unset or empty environment variables: {', '.join(missing)}")
    except ConfigError as exc:
        log.error("%s", exc)
        sys.exit(2)
    for warning in config.startup_warnings():
        log.warning("%s", warning)
    log.info(
        "starting: %d camera(s), dry_run=%s, cooldown=%ss",
        len(config.cameras),
        config.dry_run,
        config.cooldown_seconds,
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(config))


if __name__ == "__main__":
    main()
