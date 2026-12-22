"""Configuration: a YAML file (path in SQUAWK_CONFIG), secrets only from env vars.

Error messages built here only name fields, never the rejected input value, because the
value may be a plaintext password.
"""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from frigate_squawk.backends import BACKENDS
from frigate_squawk.backends.base import Capability


class ConfigError(Exception):
    """The configuration is invalid or a required secret is missing."""


def describe_errors(exc: ValidationError) -> str:
    """One line per problem: "where: what", never the input value."""
    parts = []
    for err in exc.errors(include_url=False, include_context=False, include_input=False):
        where = ".".join(str(p) for p in err["loc"]) or "(root)"
        parts.append(f"{where}: {err['msg']}")
    return "; ".join(parts)


class _Strict(BaseModel):
    # Unknown keys are rejected so a typo, or a plaintext "password:", fails loudly.
    model_config = ConfigDict(extra="forbid", frozen=True)


class MqttConfig(_Strict):
    enabled: bool = True
    host: str = "localhost"
    port: int = Field(default=1883, ge=1, le=65535)
    topic: str = "frigate/reviews"
    username: str | None = None
    password_env: str | None = Field(default=None, min_length=1)

    def password(self) -> str | None:
        """The broker password from the env, or None when none is configured."""
        if not self.password_env:
            return None
        value = os.environ.get(self.password_env)
        if not value:
            raise ConfigError(f"environment variable {self.password_env} is not set or empty")
        return value


class HttpConfig(_Strict):
    enabled: bool = True
    bind: str = "127.0.0.1:8080"
    token_env: str | None = Field(
        default=None,
        min_length=1,
        description="Name of the env var with a shared token; when set, X-Squawk-Token is required",
    )

    @property
    def host_port(self) -> tuple[str, int]:
        host, _, port = self.bind.rpartition(":")
        host = host.strip("[]")  # IPv6 literal such as [::1]:8080
        if not host or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ConfigError(f"http.bind must look like 'host:port', got {self.bind[:64]!r}")
        return host, int(port)

    @property
    def is_loopback(self) -> bool:
        host = self.host_port[0]
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def token(self) -> str | None:
        """The shared token from the env, or None when auth is not configured."""
        if not self.token_env:
            return None
        value = os.environ.get(self.token_env)
        if not value:
            raise ConfigError(f"environment variable {self.token_env} is not set or empty")
        return value


class CameraConfig(_Strict):
    """One camera, keyed in the config by its FRIGATE camera name.

    The base is common to every brand. Everything brand specific (host, credentials, ...)
    lives in "options", which the backend class for "type" validates at load time.
    """

    type: str
    capability: Capability = Capability.SIREN
    zones: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_backend(self) -> Self:
        backend = BACKENDS.get(self.type)
        if backend is None:
            known = ", ".join(sorted(BACKENDS))
            raise ValueError(f"unknown camera type {self.type[:64]!r} (known: {known})")
        if self.capability not in backend.capabilities:
            have = ", ".join(sorted(c.value for c in backend.capabilities))
            raise ValueError(
                f"type {self.type!r} does not support capability "
                f"{self.capability.value!r} (supports: {have})"
            )
        try:
            backend.validate_options(self.options)
        except ValidationError as exc:
            raise ValueError(f"options: {describe_errors(exc)}") from None
        return self

    def secret_envs(self) -> list[str]:
        return BACKENDS[self.type].secret_envs(self.options)


class AppConfig(_Strict):
    mqtt: MqttConfig = Field(default_factory=MqttConfig)
    http: HttpConfig = Field(default_factory=HttpConfig)
    dry_run: bool = True
    cooldown_seconds: float = Field(default=60, ge=1)
    cameras: dict[str, CameraConfig] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not (self.mqtt.enabled or self.http.enabled):
            raise ValueError("enable at least one input: mqtt or http")
        if not self.cameras:
            raise ValueError("define at least one camera")
        if self.http.enabled:
            _ = self.http.host_port  # validate the bind string early
        return self

    def missing_secrets(self) -> list[str]:
        """Env var names that are referenced but unset or empty.

        MQTT and HTTP secrets are always needed (those inputs run even in dry-run);
        camera passwords only when dry_run is off.
        """
        names: set[str] = set()
        if self.mqtt.enabled and self.mqtt.password_env:
            names.add(self.mqtt.password_env)
        if self.http.enabled and self.http.token_env:
            names.add(self.http.token_env)
        if not self.dry_run:
            for camera in self.cameras.values():
                names.update(camera.secret_envs())
        return sorted(n for n in names if not os.environ.get(n))

    def startup_warnings(self) -> list[str]:
        warnings = []
        if self.http.enabled and not self.http.is_loopback and not self.http.token_env:
            warnings.append(
                f"http listens on non-loopback {self.http.bind} without http.token_env: "
                "anyone who can reach this port can ring your cameras"
            )
        return warnings


class _EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SQUAWK_")

    config: Path = Path("config.yml")


def _describe_yaml_error(exc: yaml.YAMLError) -> str:
    # Do not use str(exc): it quotes the offending source line, which may hold a secret.
    if isinstance(exc, yaml.MarkedYAMLError) and exc.problem_mark is not None:
        mark = exc.problem_mark
        return f"{exc.problem} (line {mark.line + 1}, column {mark.column + 1})"
    return "syntax error"


def load_config(path: Path | None = None) -> AppConfig:
    """Load the YAML file at "path", or at SQUAWK_CONFIG when no path is given."""
    path = path or _EnvSettings().config
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise ConfigError(f"cannot read config {path}: {reason}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {_describe_yaml_error(exc)}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must contain a YAML mapping")
    try:
        return AppConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid config {path}: {describe_errors(exc)}") from None
